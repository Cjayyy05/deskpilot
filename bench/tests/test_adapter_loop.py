"""The adapter's turn loop, with a stub core and with the real `Agent` on a fake model."""

from __future__ import annotations

from typing import Any

import pytest
from tau2.data_model.message import (
    AssistantMessage,
    MultiToolMessage,
    ToolMessage,
    UserMessage,
)
from tau2.registry import Registry
from tau2.runner import build_environment

from agent.core.types import Message, ModelResponse, ToolCall, ToolSpec, Usage
from tau2_adapter import (
    AGENT_NAME,
    INSTRUCTIONS,
    DeskPilotTau2Agent,
    create_deskpilot_agent,
    register,
)


class StubAgent:
    """Same constructor and `step` signature as `agent.core.agent.Agent`; replies from a script."""

    instances: list[StubAgent] = []

    def __init__(
        self, *, policy: str, tools: list[ToolSpec], model: Any, instructions: str = ""
    ) -> None:
        self.policy = policy
        self.tools = tools
        self.model = model
        self.instructions = instructions
        self.seen: list[list[Message]] = []
        StubAgent.instances.append(self)

    def step(self, messages: list[Message]) -> ModelResponse:
        self.seen.append(list(messages))
        return self.model.next_response()


class ScriptedModel:
    """Not a real `ModelClient`: the stub core pulls replies from it directly."""

    name = "stub/scripted"

    def __init__(self, replies: list[Message]) -> None:
        self.replies = list(replies)

    def next_response(self) -> ModelResponse:
        return ModelResponse(
            message=self.replies.pop(0),
            usage=Usage(input_tokens=10, output_tokens=2, cost_usd=0.0),
            model=self.name,
        )


@pytest.fixture(scope="module")
def retail():
    env = build_environment("retail")
    return env.get_tools(), env.get_policy()


def _calls(*pairs: tuple[str, str, dict]) -> Message:
    return Message(
        role="assistant",
        tool_calls=[ToolCall(id=i, name=n, arguments=a) for i, n, a in pairs],
    )


# --- With a stub core ----------------------------------------------------------------


def test_core_gets_the_policy_tools_and_instructions(retail):
    tools, policy = retail
    agent = DeskPilotTau2Agent(tools, policy, model=ScriptedModel([]), core_factory=StubAgent)
    core = agent.core
    assert isinstance(core, StubAgent)
    assert core.policy == policy
    assert [t.name for t in core.tools] == [t.name for t in tools]
    assert core.instructions == INSTRUCTIONS
    assert agent.get_init_state().messages == []


def test_loop_with_one_tool_call_then_text(retail):
    tools, policy = retail
    model = ScriptedModel(
        [
            _calls(("c1", "find_user_id_by_email", {"email": "a@example.com"})),
            Message(role="assistant", content="Found you."),
        ]
    )
    agent = DeskPilotTau2Agent(tools, policy, model=model, core_factory=StubAgent)
    state = agent.get_init_state()

    reply, state = agent.generate_next_message(
        UserMessage(role="user", content="My email is a@example.com"), state
    )
    assert [tc.name for tc in reply.tool_calls] == ["find_user_id_by_email"]
    assert reply.tool_calls[0].id == "c1"

    reply, state = agent.generate_next_message(
        ToolMessage(id="c1", role="tool", content="user_a"), state
    )
    assert reply.content == "Found you."
    assert reply.tool_calls is None

    seen = agent.core.seen
    assert [m.role for m in seen[0]] == ["user"]
    assert [m.role for m in seen[1]] == ["user", "assistant", "tool"]
    assert seen[1][2].tool_call_id == "c1"
    assert [m.role for m in state.messages] == ["user", "assistant", "tool", "assistant"]


def test_several_tool_results_arrive_together(retail):
    tools, policy = retail
    model = ScriptedModel(
        [
            _calls(
                ("p1", "get_product_details", {"product_id": "1"}),
                ("p2", "get_product_details", {"product_id": "2"}),
            ),
            Message(role="assistant", content="Both are in stock."),
        ]
    )
    agent = DeskPilotTau2Agent(tools, policy, model=model, core_factory=StubAgent)
    state = agent.get_init_state()
    reply, state = agent.generate_next_message(UserMessage(role="user", content="?"), state)
    assert [tc.id for tc in reply.tool_calls] == ["p1", "p2"]

    results = MultiToolMessage(
        role="tool",
        tool_messages=[
            ToolMessage(id="p1", role="tool", content="product 1"),
            ToolMessage(id="p2", role="tool", content="product 2"),
        ],
    )
    reply, state = agent.generate_next_message(results, state)
    assert reply.content == "Both are in stock."
    last_seen = agent.core.seen[-1]
    assert [(m.role, m.tool_call_id) for m in last_seen] == [
        ("user", None),
        ("assistant", None),
        ("tool", "p1"),
        ("tool", "p2"),
    ]


def test_state_keeps_the_exact_message_objects_the_core_returned(retail):
    tools, policy = retail
    first = Message(role="assistant", content="Hello")
    agent = DeskPilotTau2Agent(tools, policy, model=ScriptedModel([first]), core_factory=StubAgent)
    _, state = agent.generate_next_message(
        UserMessage(role="user", content="hi"), agent.get_init_state()
    )
    assert state.messages[-1] is first


def test_initial_history_is_given_to_the_core(retail):
    tools, policy = retail
    model = ScriptedModel([Message(role="assistant", content="Sure.")])
    agent = DeskPilotTau2Agent(tools, policy, model=model, core_factory=StubAgent)
    state = agent.get_init_state(
        [
            AssistantMessage(role="assistant", content="Hi! How can I help you today?"),
            UserMessage(role="user", content="I want to return something."),
        ]
    )
    agent.generate_next_message(UserMessage(role="user", content="Order #W1."), state)
    assert [m.content for m in agent.core.seen[0]] == [
        "Hi! How can I help you today?",
        "I want to return something.",
        "Order #W1.",
    ]


# --- Construction, seed and registration -----------------------------------------------


def test_exactly_one_of_model_or_builder(retail):
    tools, policy = retail
    with pytest.raises(ValueError, match="exactly one"):
        DeskPilotTau2Agent(tools, policy, core_factory=StubAgent)
    with pytest.raises(ValueError, match="exactly one"):
        DeskPilotTau2Agent(
            tools,
            policy,
            model=ScriptedModel([]),
            model_builder=lambda args: ScriptedModel([]),
            core_factory=StubAgent,
        )


def test_set_seed_rebuilds_the_model_with_the_seed(retail):
    tools, policy = retail
    built: list[dict] = []

    def builder(args: dict) -> ScriptedModel:
        built.append(args)
        return ScriptedModel([])

    agent = DeskPilotTau2Agent(
        tools,
        policy,
        model_builder=builder,
        model_args={"temperature": 0.0},
        core_factory=StubAgent,
    )
    first_core = agent.core
    agent.set_seed(300)
    assert built == [{"temperature": 0.0}, {"temperature": 0.0, "seed": 300}]
    assert agent.core is not first_core
    assert agent.core.model is agent.model


def test_set_seed_with_an_injected_model_keeps_it(retail):
    tools, policy = retail
    model = ScriptedModel([])
    agent = DeskPilotTau2Agent(tools, policy, model=model, core_factory=StubAgent)
    agent.set_seed(7)
    assert agent.model is model
    assert agent.model_args == {"seed": 7}


def test_factory_builds_a_litellm_client_from_tau2_arguments(retail):
    from agent.core.models import LiteLLMClient

    tools, policy = retail
    agent = create_deskpilot_agent(
        tools,
        policy,
        llm="deepseek/deepseek-flash",
        llm_args={"temperature": 0.0},
        task=None,
        audio_native_config=None,
        audio_taps_dir=None,
        core_factory=StubAgent,
    )
    assert isinstance(agent.model, LiteLLMClient)
    assert agent.model.name == "deepseek/deepseek-flash"
    assert agent.model.completion_kwargs == {"temperature": 0.0}


@pytest.mark.parametrize("llm", [None, "", "gpt-4.1-2025-04-14"])
def test_factory_needs_a_provider_prefixed_model(retail, llm):
    tools, policy = retail
    with pytest.raises(ValueError, match="LiteLLM string"):
        create_deskpilot_agent(tools, policy, llm=llm, llm_args=None, core_factory=StubAgent)


def test_factory_refuses_voice(retail):
    tools, policy = retail
    with pytest.raises(ValueError, match="text agent"):
        create_deskpilot_agent(tools, policy, llm="openai/gpt-5.5", audio_native_config=object())


def test_register_is_idempotent():
    registry = Registry()
    register(registry)
    register(registry)
    assert registry.get_agents() == [AGENT_NAME]
    assert registry.get_agent_factory(AGENT_NAME) is create_deskpilot_agent


# --- With the real agent core and its fake model ----------------------------------------


def test_real_agent_core_with_fake_model(retail):
    core_agent = pytest.importorskip("agent.core.agent")
    models = pytest.importorskip("agent.core.models")
    tools, policy = retail

    fake = models.FakeModel(
        [
            models.calls(
                ("get_user_details", {"user_id": "u1"}),
                ("get_order_details", {"order_id": "#W1"}),
                ids=["k1", "k2"],
            ),
            models.text("Your order #W1 is pending."),
        ],
        usage=Usage(input_tokens=50, output_tokens=5, cost_usd=0.0001),
    )
    agent = create_deskpilot_agent(tools, policy, llm=None, model=fake)
    assert isinstance(agent.core, core_agent.Agent)

    state = agent.get_init_state()
    reply, state = agent.generate_next_message(
        UserMessage(role="user", content="Status of #W1?"), state
    )
    assert [(tc.id, tc.name) for tc in reply.tool_calls] == [
        ("k1", "get_user_details"),
        ("k2", "get_order_details"),
    ]
    assert reply.cost == pytest.approx(0.0001)
    assert reply.usage == {"prompt_tokens": 50, "completion_tokens": 5}

    reply, state = agent.generate_next_message(
        MultiToolMessage(
            role="tool",
            tool_messages=[
                ToolMessage(id="k1", role="tool", content='{"user_id": "u1"}'),
                ToolMessage(id="k2", role="tool", content='{"status": "pending"}'),
            ],
        ),
        state,
    )
    assert reply.content == "Your order #W1 is pending."

    first, second = fake.calls
    assert INSTRUCTIONS in first["system"]
    assert policy.strip() in first["system"]
    assert [t.name for t in first["tools"]] == [t.name for t in tools]
    assert [m.role for m in second["messages"]] == ["user", "assistant", "tool", "tool"]
    assert [m.tool_call_id for m in second["messages"][2:]] == ["k1", "k2"]

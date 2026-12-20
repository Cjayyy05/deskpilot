"""The agent core: one model call per step, no tool execution, policy and tools as data."""

import pytest

from agent.core.agent import POLICY_HEADING, Agent, build_system_prompt
from agent.core.models import FakeModel, call, text
from agent.core.types import Message, ModelClient, ModelResponse, ToolSpec

TOOL = ToolSpec(
    name="lookup",
    description="Look something up.",
    parameters={"type": "object", "properties": {"q": {"type": "string"}}, "required": ["q"]},
)


def user(content: str) -> Message:
    return Message(role="user", content=content)


def test_fake_model_satisfies_model_client():
    assert isinstance(FakeModel([]), ModelClient)


def test_step_makes_exactly_one_model_call_and_returns_its_message():
    model = FakeModel([call("lookup", {"q": "x"}, call_id="c1"), text("unused")])
    agent = Agent(policy="Be kind.", tools=[TOOL], model=model, instructions="You help.")

    response = agent.step([user("hello")])

    assert len(model.calls) == 1
    assert isinstance(response, ModelResponse)
    assert response.message.tool_calls[0].name == "lookup"
    assert response.message.tool_calls[0].id == "c1"


def test_step_does_not_run_tools_or_change_the_conversation():
    model = FakeModel([call("lookup", {"q": "x"})])
    agent = Agent(policy="", tools=[TOOL], model=model)
    conversation = [user("hello")]

    agent.step(conversation)

    assert conversation == [user("hello")]  # no tool message appended, nothing executed


def test_policy_instructions_and_tools_are_passed_as_data():
    model = FakeModel([text("ok")])
    agent = Agent(policy="Refunds take 5 days.", tools=[TOOL], model=model, instructions="Rules.")

    agent.step([user("hi")])

    sent = model.calls[0]
    assert sent["system"] == f"Rules.\n\n{POLICY_HEADING}\n\nRefunds take 5 days."
    assert sent["tools"] == [TOOL]
    assert sent["messages"] == [user("hi")]


def test_system_prompt_without_instructions_is_just_the_policy():
    assert build_system_prompt(instructions="", policy="P") == f"{POLICY_HEADING}\n\nP"
    assert build_system_prompt(instructions="I", policy="") == "I"


def test_step_normalises_a_non_assistant_role():
    model = FakeModel([Message(role="user", content="confused model")])
    agent = Agent(policy="", tools=[], model=model)

    assert agent.step([user("hi")]).message.role == "assistant"


def test_step_needs_a_message():
    with pytest.raises(ValueError):
        Agent(policy="", tools=[], model=FakeModel([text("x")])).step([])


def test_core_imports_nothing_from_adapters():
    import agent.core.agent as core_agent
    import agent.core.models as core_models

    for module in (core_agent, core_models):
        source = open(module.__file__, encoding="utf-8").read()
        for banned in ("n8n", "google", "tau2", "agent.domains", "fastapi"):
            assert f"import {banned}" not in source
            assert f"from {banned}" not in source

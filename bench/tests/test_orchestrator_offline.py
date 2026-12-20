"""A real tau2 retail task, run end to end through tau2's orchestrator and evaluator, offline.

The agent is the real DeskPilot core behind the adapter, on a scripted fake model that performs
the task's reference actions. The customer is a scripted user. Retail task 6 has no
natural-language assertions, so tau2's full evaluation needs no judge model: the reward comes
from replaying the conversation against the database. No model is called (see conftest.py).
"""

from __future__ import annotations

import pytest
from tau2.data_model.message import UserMessage
from tau2.evaluator.evaluator import EvaluationType
from tau2.orchestrator.orchestrator import Orchestrator
from tau2.runner import build_environment, get_tasks, run_simulation
from tau2.user.user_simulator_base import STOP, HalfDuplexUser, UserState

from agent.core.types import Usage
from tau2_adapter import create_deskpilot_agent

models = pytest.importorskip("agent.core.models")
pytest.importorskip("agent.core.agent")


class ScriptedUser(HalfDuplexUser[UserState]):
    """Says its lines in order, then stops. Costs nothing."""

    def __init__(self, lines: list[str]) -> None:
        super().__init__()
        self.lines = list(lines)

    def get_init_state(self, message_history=None) -> UserState:
        return UserState(system_messages=[], messages=list(message_history or []))

    def set_seed(self, seed: int) -> None:
        pass

    def generate_next_message(self, message, state):
        reply = UserMessage(
            role="user",
            content=self.lines.pop(0),
            cost=0.0,
            usage={"prompt_tokens": 0, "completion_tokens": 0},
        )
        state.messages.append(reply)
        return reply, state


def _task(task_id: str):
    return next(t for t in get_tasks("retail") if t.id == task_id)


def _run(task_id: str, script: list, user_lines: list[str]):
    task = _task(task_id)
    env = build_environment("retail")
    fake = models.FakeModel(script, usage=Usage(input_tokens=100, output_tokens=10, cost_usd=0.0))
    agent = create_deskpilot_agent(env.get_tools(), env.get_policy(), llm=None, model=fake)
    orchestrator = Orchestrator(
        domain="retail",
        agent=agent,
        user=ScriptedUser(user_lines),
        environment=env,
        task=task,
        max_steps=50,
        max_errors=5,
        seed=300,
    )
    result = run_simulation(orchestrator, evaluation_type=EvaluationType.ALL)
    return task, fake, result


def _reference_script(task) -> list:
    """The task's reference actions. The two product lookups go in one turn, to exercise
    tau2's MultiToolMessage path; the rest go one per turn."""
    actions = task.evaluation_criteria.actions
    products = [a for a in actions if a.name == "get_product_details"]
    script: list = []
    for action in actions:
        if action.name == "get_product_details":
            if action is products[0]:
                script.append(
                    models.calls(
                        *[(a.name, dict(a.arguments)) for a in products],
                        ids=[f"prod_{i}" for i in range(len(products))],
                    )
                )
            continue
        script.append(models.call(action.name, dict(action.arguments)))
    script.append(models.text("Done: your exchange has been placed."))
    return script


def test_task_6_reference_actions_pass_through_the_adapter():
    task = _task("6")
    assert not task.evaluation_criteria.nl_assertions  # so no judge model is needed
    _, fake, result = _run(
        "6",
        _reference_script(task),
        user_lines=["I want to exchange an item. I'm Mei Kovacs, zip 28236.", STOP],
    )

    assert result.reward_info.reward == pytest.approx(1.0), result.reward_info
    assert result.termination_reason.value == "user_stop"
    assert result.agent_cost == pytest.approx(0.0)

    # tau2 opens with its greeting through get_init_state(message_history=[greeting]).
    first = fake.calls[0]["messages"]
    assert [m.role for m in first] == ["assistant", "user"]
    assert first[0].content == "Hi! How can I help you today?"

    # Every tool call reached tau2's environment and came back as a tool result.
    tool_results = [m for m in result.messages if m.role == "tool"]
    assert len(tool_results) == len(task.evaluation_criteria.actions)
    assert not any(m.error for m in tool_results)

    # The product lookups were one assistant turn with two calls, answered together.
    multi_turn = fake.calls[4]["messages"]
    assert [m.role for m in multi_turn[-3:]] == ["assistant", "tool", "tool"]
    assert [m.tool_call_id for m in multi_turn[-2:]] == ["prod_0", "prod_1"]


def test_task_6_wrong_exchange_fails_the_database_check():
    task = _task("6")
    script = _reference_script(task)
    # Swap in a different new item than the task expects.
    wrong = dict(task.evaluation_criteria.actions[-1].arguments)
    wrong["new_item_ids"] = ["9083642334"]
    script[-2] = models.call("exchange_delivered_order_items", wrong)

    _, _, result = _run("6", script, user_lines=["Exchange please.", STOP])
    assert result.reward_info.reward == pytest.approx(0.0)


def test_tool_error_is_shown_to_the_core_as_a_tool_result():
    _, fake, result = _run(
        "6",
        [
            models.call("get_order_details", {"order_id": "#NOPE"}, call_id="bad"),
            models.text("I could not find that order."),
        ],
        user_lines=["Where is order #NOPE?", STOP],
    )
    errors = [m for m in result.messages if m.role == "tool" and m.error]
    assert len(errors) == 1
    seen = fake.calls[1]["messages"][-1]
    assert seen.role == "tool"
    assert seen.tool_call_id == "bad"
    assert "not found" in (seen.content or "").lower()

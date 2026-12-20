"""The agent core: one model call per step, with the policy and tools passed in as data.

The core knows nothing about any shop or benchmark. A caller that owns the tools (the shop
pipeline, or tau-bench through its adapter) runs the tool calls the model asks for, appends
the results to the conversation, and calls `step` again.
"""

from __future__ import annotations

from agent.core.types import Message, ModelClient, ModelResponse, ToolSpec

POLICY_HEADING = "# Policy"


class Agent:
    """Turns a conversation into the next assistant message, using one model call."""

    def __init__(
        self, *, policy: str, tools: list[ToolSpec], model: ModelClient, instructions: str = ""
    ) -> None:
        self.policy = policy
        self.tools = list(tools)
        self.model = model
        self.instructions = instructions
        self.system_prompt = build_system_prompt(instructions=instructions, policy=policy)

    def step(self, messages: list[Message]) -> ModelResponse:
        """One model call. Returns the next assistant message: text or tool calls."""
        if not messages:
            raise ValueError("step needs at least one message")
        response = self.model.complete(
            system=self.system_prompt, messages=list(messages), tools=self.tools
        )
        if response.message.role != "assistant":
            # A model client must answer as the assistant. Normalise rather than pass on
            # a message the caller would misread as coming from the customer or a tool.
            response = response.model_copy(
                update={"message": response.message.model_copy(update={"role": "assistant"})}
            )
        return response


def build_system_prompt(*, instructions: str, policy: str) -> str:
    """Instructions first, then the policy under its own heading."""
    parts = [instructions.strip()] if instructions.strip() else []
    if policy.strip():
        parts.append(f"{POLICY_HEADING}\n\n{policy.strip()}")
    return "\n\n".join(parts)

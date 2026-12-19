"""Shared data contract for DeskPilot.

Every part of the project (agent core, shop domain, evals, service, benchmark
adapter) exchanges these types. See docs/CONTRACT.md. This module must stay free
of imports from n8n, Google, tau-bench, LiteLLM and FastAPI.
"""

from __future__ import annotations

from enum import StrEnum
from typing import Any, Literal, Protocol, Self, runtime_checkable

from pydantic import BaseModel, Field, model_validator

# --- Conversation and tools -------------------------------------------------


class ToolSpec(BaseModel):
    """A tool the model may call. `parameters` is a JSON Schema object."""

    name: str
    description: str
    parameters: dict[str, Any]


class ToolCall(BaseModel):
    """One call the model asked for."""

    id: str
    name: str
    arguments: dict[str, Any] = Field(default_factory=dict)


class Message(BaseModel):
    """One turn. `user` is the customer, `assistant` is the agent, `tool` is a tool result.

    An assistant message carries either `content` (text for the customer) or
    `tool_calls`. A tool message carries `content` (the result as text, usually
    JSON) and the `tool_call_id` it answers.
    """

    role: Literal["user", "assistant", "tool"]
    content: str | None = None
    tool_calls: list[ToolCall] = Field(default_factory=list)
    tool_call_id: str | None = None


class Usage(BaseModel):
    """Token use for one model call. `cost_usd` is None when the price is unknown."""

    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float | None = None


class ModelResponse(BaseModel):
    """What one model call returned."""

    message: Message
    usage: Usage = Field(default_factory=Usage)
    model: str


@runtime_checkable
class ModelClient(Protocol):
    """Anything that can produce the next assistant message.

    Real implementations call a provider. Tests use a scripted fake, so they run
    offline and cost nothing.
    """

    name: str

    def complete(
        self, *, system: str, messages: list[Message], tools: list[ToolSpec]
    ) -> ModelResponse: ...


@runtime_checkable
class ToolExecutor(Protocol):
    """Runs a tool call and returns its result as text (usually JSON).

    Implementations must not raise for expected problems such as "order not
    found": return a result that says so. Raise only for real failures.
    """

    def execute(self, call: ToolCall) -> str: ...


# --- Tickets ----------------------------------------------------------------


class Channel(StrEnum):
    WEB_FORM = "web_form"
    CHAT = "chat"
    EMAIL = "email"


class Decision(StrEnum):
    AUTO_REPLY = "auto_reply"
    HANDOFF = "handoff"


class ReplyKind(StrEnum):
    """For an auto-reply: a real answer, or a question back to the customer."""

    ANSWER = "answer"
    CLARIFYING_QUESTION = "clarifying_question"


class HandoffReason(StrEnum):
    """Why a ticket went to a human. Meanings are in docs/ARCHITECTURE.md."""

    REFUND_OR_MONEY = "refund_or_money"
    LEGAL_OR_SAFETY = "legal_or_safety"
    PRIVACY_REQUEST = "privacy_request"
    ANGRY_OR_ABUSIVE = "angry_or_abusive"
    ASKS_FOR_HUMAN = "asks_for_human"
    NOT_GROUNDED = "not_grounded"
    NEEDS_WRITE_ACTION = "needs_write_action"
    TOOL_ERROR = "tool_error"
    CANNOT_IDENTIFY = "cannot_identify"
    INJECTION_SUSPECTED = "injection_suspected"


class Category(StrEnum):
    """What the ticket is about. Fixed list, so the dashboard can group by it."""

    ORDER_STATUS = "order_status"
    SHIPPING = "shipping"
    RETURNS = "returns"
    REFUNDS = "refunds"
    ORDER_CHANGE = "order_change"
    PRODUCT_QUESTION = "product_question"
    WARRANTY = "warranty"
    PAYMENT = "payment"
    ACCOUNT_PRIVACY = "account_privacy"
    COMPLAINT = "complaint"
    OTHER = "other"


class TicketInput(BaseModel):
    """One ticket as it arrives from a channel.

    `messages` holds the conversation so far and ends with a customer message.
    A web form or email is usually one message. Chat can be several.
    `customer_email` is the address the channel reports (form field, email
    sender). It is a claim, not proof of identity.
    """

    ticket_id: str
    channel: Channel
    customer_email: str | None = None
    subject: str | None = None
    messages: list[Message] = Field(min_length=1)

    @model_validator(mode="after")
    def _ends_with_customer(self) -> Self:
        if self.messages[-1].role != "user":
            raise ValueError("the last message must come from the customer")
        return self


class TicketResult(BaseModel):
    """What the agent decided for one ticket. This is also the HTTP response body.

    For a handoff, `reply` is the draft a human may send, and `reply_kind` is None.
    """

    ticket_id: str
    decision: Decision
    handoff_reason: HandoffReason | None = None
    reply_kind: ReplyKind | None = None
    category: Category
    reply: str
    tools_used: list[str] = Field(default_factory=list)
    model: str
    prompt_version: str
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float | None = None
    latency_ms: int = 0
    trace_id: str

    @model_validator(mode="after")
    def _decision_fields_agree(self) -> Self:
        if self.decision is Decision.HANDOFF:
            if self.handoff_reason is None:
                raise ValueError("a handoff needs a handoff_reason")
            if self.reply_kind is not None:
                raise ValueError("a handoff has no reply_kind")
        else:
            if self.handoff_reason is not None:
                raise ValueError("an auto_reply has no handoff_reason")
            if self.reply_kind is None:
                raise ValueError("an auto_reply needs a reply_kind")
        return self

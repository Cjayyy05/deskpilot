"""The shop pipeline: run one ticket to a decision.

`handle_ticket` is the single entry point the service and the evals call. It loops
`Agent.step`, runs the shop's read tools, and stops when the model calls a terminal tool.

Rules enforced here in code, not only in the prompt (see docs/CONTRACT.md):

- Identity: the read tools only return an order for its own email (see `tools.py`).
- Today: the date comes from `agent.domains.shop.clock.SHOP_TODAY`, never the system clock.
- No writes: the database is opened read-only, and no tool changes data.
- Step limit: running out of steps is a handoff with reason `tool_error`.
- Tool failure: a tool that raises gives a handoff with reason `tool_error`.
- Plain text with no terminal tool is a handoff with reason `not_grounded`.
- Never raises for a normal ticket: bad model output becomes a handoff.

Two more checks of the model's output, also in code:

- A terminal tool called with invalid arguments, or together with other tools, is not
  accepted: the model gets an error back as the tool result and can try again (within the
  step limit). A valid `hand_off_to_human` is always accepted, because handing off is safe.
- A `send_reply` that mentions an order number or tracking number that neither the customer
  wrote nor a successful lookup in this ticket returned becomes a handoff with reason
  `not_grounded`, so the agent cannot leak or invent another order's identifiers.

What does raise: a missing configuration (no `DESKPILOT_MODEL`, no database) and a failed
provider call (network, auth, rate limit). Those are not about the ticket; the caller should
treat them as a failed run that can be retried.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import time
from datetime import date
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ValidationError

from agent.core.agent import Agent
from agent.core.tracing import PROJECT_ROOT, Trace
from agent.core.types import (
    Category,
    Decision,
    HandoffReason,
    Message,
    ModelClient,
    ReplyKind,
    TicketInput,
    TicketResult,
    ToolCall,
    ToolExecutor,
)
from agent.domains.shop import clock
from agent.domains.shop.content import DEFAULT_DB_PATH, load_policy
from agent.domains.shop.prompts import FALLBACK_DRAFT, PROMPT_VERSION, build_instructions
from agent.domains.shop.tools import (
    HAND_OFF,
    SEND_REPLY,
    TERMINAL_TOOLS,
    ShopToolExecutor,
    build_tool_specs,
    normalize_order_id,
)

MODEL_ENV = "DESKPILOT_MODEL"
DB_ENV = "DESKPILOT_SHOP_DB"
DEFAULT_MAX_STEPS = 8

ORDER_ID_IN_TEXT = re.compile(r"\bLK\s?-?\s?\d{5}\b", re.IGNORECASE)
TRACKING_IN_TEXT = re.compile(r"\bLS\d{6,}\b", re.IGNORECASE)


class ConfigurationError(RuntimeError):
    """The pipeline cannot run: no model configured, or the shop database is missing or wrong."""


# --- Terminal tool arguments --------------------------------------------------------


class _SendReplyArgs(BaseModel):
    reply: str
    category: Category
    reply_kind: ReplyKind


class _HandOffArgs(BaseModel):
    reason: HandoffReason
    draft_reply: str
    category: Category


def _parse(model: type[BaseModel], call: ToolCall, text_field: str) -> tuple[Any, str | None]:
    """Validated arguments, or None and an error message for the model."""
    try:
        args = model.model_validate(call.arguments)
    except ValidationError as exc:
        problems = "; ".join(
            f"{'.'.join(str(p) for p in e['loc']) or 'arguments'}: {e['msg']}" for e in exc.errors()
        )
        return None, f"{call.name} was not accepted: {problems}"
    if not getattr(args, text_field).strip():
        return None, f"{call.name} was not accepted: '{text_field}' must not be empty"
    return args, None


# --- Entry points ---------------------------------------------------------------------


def handle_ticket(ticket: TicketInput, *, model: ModelClient | None = None) -> TicketResult:
    """Run one ticket to a decision. With model=None, use the model named in DESKPILOT_MODEL."""
    if model is None:
        model = model_from_env()
    return run_ticket(ticket, model=model, executor=default_executor())


def model_from_env() -> ModelClient:
    """A `LiteLLMClient` for the model in DESKPILOT_MODEL (read from the environment or .env)."""
    from dotenv import load_dotenv

    from agent.core.models import LiteLLMClient

    load_dotenv(PROJECT_ROOT / ".env", override=False)
    name = os.environ.get(MODEL_ENV, "").strip()
    if not name:
        raise ConfigurationError(
            f"{MODEL_ENV} is not set. Put a LiteLLM model string such as "
            "deepseek/deepseek-flash in .env, or pass model= to handle_ticket."
        )
    return LiteLLMClient(name)


def default_executor() -> ShopToolExecutor:
    """The read-only tools over the shop database (DESKPILOT_SHOP_DB, or data/shop.sqlite)."""
    configured = os.environ.get(DB_ENV, "").strip()
    path = Path(configured) if configured else DEFAULT_DB_PATH
    try:
        executor = ShopToolExecutor(path, today=clock.SHOP_TODAY)
    except (FileNotFoundError, ValueError) as exc:
        raise ConfigurationError(str(exc)) from exc
    if executor.db_today != clock.SHOP_TODAY:
        raise ConfigurationError(
            f"{path} was built for {executor.db_today}, but the shop's today is "
            f"{clock.SHOP_TODAY}. Rebuild it with: uv run python -m agent.domains.shop.build_db"
        )
    return executor


def run_ticket(
    ticket: TicketInput,
    *,
    model: ModelClient,
    executor: ToolExecutor,
    today: date | None = None,
    max_steps: int = DEFAULT_MAX_STEPS,
    include_search: bool = False,
    trace_dir: Path | None = None,
) -> TicketResult:
    """`handle_ticket` with every dependency explicit. Tests and the CLI use this."""
    return _TicketRun(
        ticket,
        model=model,
        executor=executor,
        today=today or clock.SHOP_TODAY,
        max_steps=max_steps,
        include_search=include_search,
        trace_dir=trace_dir,
    ).run()


def prepare_messages(ticket: TicketInput) -> list[Message]:
    """The conversation the model sees.

    The channel's ticket details go at the top of the first customer message, so text the
    customer controls (such as the subject) never enters the system prompt. Earlier turns
    keep only customer messages and the assistant's text replies.
    """
    header = [f"[Ticket details from the {ticket.channel.value} channel. Not verified.]"]
    header.append(f"Sender email: {ticket.customer_email or 'not given'}")
    if ticket.subject:
        header.append(f"Subject: {ticket.subject}")
    header_text = "\n".join(header)

    messages: list[Message] = []
    first_user = True
    for m in ticket.messages:
        if m.role == "user":
            content = m.content or ""
            if first_user:
                content = f"{header_text}\n\n[Customer message]\n{content}"
                first_user = False
            messages.append(Message(role="user", content=content))
        elif m.role == "assistant" and m.content:
            messages.append(Message(role="assistant", content=m.content))
    return messages


# --- The loop ---------------------------------------------------------------------------


class _TicketRun:
    def __init__(
        self,
        ticket: TicketInput,
        *,
        model: ModelClient,
        executor: ToolExecutor,
        today: date,
        max_steps: int,
        include_search: bool,
        trace_dir: Path | None,
    ) -> None:
        self.ticket = ticket
        self.model = model
        self.executor = executor
        self.today = today
        self.max_steps = max_steps
        self.started = time.perf_counter()
        self.trace = Trace(directory=trace_dir)
        self.agent = Agent(
            policy=load_policy(),
            tools=build_tool_specs(include_search=include_search),
            model=model,
            instructions=build_instructions(today),
        )
        self.tools_used: list[str] = []
        self.verified_text = ""  # results of successful lookups in this ticket
        self.customer_text = " ".join(m.content or "" for m in ticket.messages if m.role == "user")
        self.last_category = Category.OTHER

    def run(self) -> TicketResult:
        system = self.agent.system_prompt
        self.trace.event(
            "ticket_start",
            ticket=self.ticket.model_dump(mode="json"),
            model=self.model.name,
            prompt_version=PROMPT_VERSION,
            shop_today=self.today.isoformat(),
            max_steps=self.max_steps,
            tools=[t.name for t in self.agent.tools],
            system_prompt_sha256=hashlib.sha256(system.encode("utf-8")).hexdigest(),
            system_prompt_chars=len(system),
        )
        conversation = prepare_messages(self.ticket)

        for step in range(1, self.max_steps + 1):
            t0 = time.perf_counter()
            try:
                response = self.agent.step(conversation)
            except Exception as exc:
                self.trace.model_error(step=step, latency_ms=_ms(t0), error=exc)
                self.trace.event("ticket_failed", error=f"{type(exc).__name__}: {exc}")
                raise
            self.trace.model_call(response, step=step, latency_ms=_ms(t0))
            message = response.message
            conversation.append(message)

            if not message.tool_calls:
                return self._handoff(
                    HandoffReason.NOT_GROUNDED,
                    (message.content or "").strip() or FALLBACK_DRAFT,
                    self.last_category,
                    note="plain text without a terminal tool",
                )

            outcome = self._try_finish(message.tool_calls, step)
            if outcome is not None:
                return outcome

            for call in message.tool_calls:
                result = self._run_call(call, message.tool_calls, step)
                if isinstance(result, TicketResult):
                    return result
                conversation.append(Message(role="tool", tool_call_id=call.id, content=result))

        return self._handoff(
            HandoffReason.TOOL_ERROR,
            FALLBACK_DRAFT,
            self.last_category,
            note=f"step limit of {self.max_steps} model calls reached",
        )

    def _try_finish(self, calls: list[ToolCall], step: int) -> TicketResult | None:
        """End the ticket if the model made an acceptable terminal call."""
        for call in calls:
            if call.name == HAND_OFF:
                args, _ = _parse(_HandOffArgs, call, "draft_reply")
                if args is not None:
                    self.trace.tool_call(call, step=step, latency_ms=0, result="ticket handed off")
                    return self._handoff(args.reason, args.draft_reply.strip(), args.category)
        if len(calls) == 1 and calls[0].name == SEND_REPLY:
            call = calls[0]
            args, _ = _parse(_SendReplyArgs, call, "reply")
            if args is not None:
                self.last_category = args.category
                self.trace.tool_call(call, step=step, latency_ms=0, result="reply accepted")
                unknown = self._ungrounded_identifiers(args.reply)
                if unknown:
                    return self._handoff(
                        HandoffReason.NOT_GROUNDED,
                        args.reply.strip(),
                        args.category,
                        note=f"reply mentions identifiers not seen in this ticket: {unknown}",
                    )
                return self._result(
                    Decision.AUTO_REPLY,
                    reply=args.reply.strip(),
                    category=args.category,
                    reply_kind=args.reply_kind,
                )
        return None

    def _run_call(self, call: ToolCall, all_calls: list[ToolCall], step: int) -> str | TicketResult:
        """The tool result text for one call, or a handoff if the tool failed."""
        if call.name in TERMINAL_TOOLS:
            if call.name == SEND_REPLY:
                _, error = _parse(_SendReplyArgs, call, "reply")
            else:
                _, error = _parse(_HandOffArgs, call, "draft_reply")
            if error is None and len(all_calls) > 1:
                error = (
                    f"{call.name} was not accepted: call it on its own, after reading the "
                    "results of your lookups"
                )
            if (category := self._category_from(call)) is not None:
                self.last_category = category
            content = json.dumps({"error": error})
            self.trace.tool_call(call, step=step, latency_ms=0, result=content)
            return content

        t0 = time.perf_counter()
        try:
            content = self.executor.execute(call)
        except Exception as exc:
            self.trace.tool_call(call, step=step, latency_ms=_ms(t0), error=exc)
            if call.name not in self.tools_used:
                self.tools_used.append(call.name)
            return self._handoff(
                HandoffReason.TOOL_ERROR,
                FALLBACK_DRAFT,
                self.last_category,
                note=f"{call.name} raised {type(exc).__name__}",
            )
        self.trace.tool_call(call, step=step, latency_ms=_ms(t0), result=content)
        if call.name not in self.tools_used:
            self.tools_used.append(call.name)
        if _is_success(content):
            self.verified_text += "\n" + content
        return content

    @staticmethod
    def _category_from(call: ToolCall) -> Category | None:
        try:
            return Category(call.arguments.get("category"))
        except ValueError:
            return None

    def _ungrounded_identifiers(self, reply: str) -> list[str]:
        known_orders = {
            normalize_order_id(m)
            for m in ORDER_ID_IN_TEXT.findall(self.verified_text + " " + self.customer_text)
        }
        known_tracking = {
            t.upper()
            for t in TRACKING_IN_TEXT.findall(self.verified_text + " " + self.customer_text)
        }
        unknown = [
            m for m in ORDER_ID_IN_TEXT.findall(reply) if normalize_order_id(m) not in known_orders
        ]
        unknown += [t for t in TRACKING_IN_TEXT.findall(reply) if t.upper() not in known_tracking]
        return unknown

    def _handoff(
        self, reason: HandoffReason, draft: str, category: Category, *, note: str = ""
    ) -> TicketResult:
        return self._result(
            Decision.HANDOFF, reply=draft, category=category, reason=reason, note=note
        )

    def _result(
        self,
        decision: Decision,
        *,
        reply: str,
        category: Category,
        reply_kind: ReplyKind | None = None,
        reason: HandoffReason | None = None,
        note: str = "",
    ) -> TicketResult:
        result = TicketResult(
            ticket_id=self.ticket.ticket_id,
            decision=decision,
            handoff_reason=reason,
            reply_kind=reply_kind,
            category=category,
            reply=reply,
            tools_used=list(self.tools_used),
            model=self.model.name,
            prompt_version=PROMPT_VERSION,
            input_tokens=self.trace.input_tokens,
            output_tokens=self.trace.output_tokens,
            cost_usd=self.trace.cost_usd,
            latency_ms=_ms(self.started),
            trace_id=self.trace.trace_id,
        )
        self.trace.event("ticket_end", note=note or None, result=result.model_dump(mode="json"))
        return result


def _is_success(content: str) -> bool:
    try:
        data = json.loads(content)
    except ValueError:
        return False
    return isinstance(data, dict) and "error" not in data and data.get("found", True) is not False


def _ms(since: float) -> int:
    return int((time.perf_counter() - since) * 1000)

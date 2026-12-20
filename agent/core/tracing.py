"""Traces: every model call and tool call for one ticket, written to a local JSON Lines file.

One file per trace: ``<trace dir>/<trace_id>.jsonl``. Each line is one event with a UTC
timestamp, the milliseconds since the trace started, a ``kind`` and its data. The trace folder
is ``traces/`` in the project folder (ignored by git), or ``DESKPILOT_TRACE_DIR`` if set.

Timestamps here are real wall-clock times, for debugging. They are not the shop's "today".

Writing a trace never breaks a ticket: if the file cannot be written, the trace keeps its
totals in memory, logs one warning, and stops writing.
"""

from __future__ import annotations

import json
import logging
import os
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from agent.core.types import ModelResponse, ToolCall

log = logging.getLogger(__name__)

PROJECT_ROOT = Path(__file__).resolve().parents[2]
TRACE_DIR_ENV = "DESKPILOT_TRACE_DIR"


def default_trace_dir() -> Path:
    configured = os.environ.get(TRACE_DIR_ENV, "").strip()
    return Path(configured) if configured else PROJECT_ROOT / "traces"


def new_trace_id() -> str:
    return uuid.uuid4().hex


class Trace:
    """Collects events and totals for one ticket and appends them to its file."""

    def __init__(self, trace_id: str | None = None, *, directory: Path | None = None) -> None:
        self.trace_id = trace_id or new_trace_id()
        self.directory = directory if directory is not None else default_trace_dir()
        self.path: Path | None = self.directory / f"{self.trace_id}.jsonl"
        self._start = time.perf_counter()
        self.input_tokens = 0
        self.output_tokens = 0
        self._cost: float = 0.0
        self._cost_known = True
        self.model_calls = 0
        self.tool_calls = 0

    @property
    def cost_usd(self) -> float | None:
        """Total cost, or None if any model call had no known price."""
        return round(self._cost, 8) if self._cost_known else None

    def elapsed_ms(self) -> int:
        return int((time.perf_counter() - self._start) * 1000)

    def event(self, kind: str, **data: Any) -> None:
        record = {
            "trace_id": self.trace_id,
            "ts": datetime.now(UTC).isoformat(timespec="milliseconds"),
            "elapsed_ms": self.elapsed_ms(),
            "kind": kind,
            **data,
        }
        if self.path is None:
            return
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(record, ensure_ascii=False, default=str) + "\n")
        except OSError as exc:
            log.warning(
                "trace %s: cannot write %s (%s); continuing without a file",
                self.trace_id,
                self.path,
                exc,
            )
            self.path = None

    def model_call(self, response: ModelResponse, *, step: int, latency_ms: int) -> None:
        self.model_calls += 1
        usage = response.usage
        self.input_tokens += usage.input_tokens
        self.output_tokens += usage.output_tokens
        if usage.cost_usd is None:
            self._cost_known = False
        else:
            self._cost += usage.cost_usd
        self.event(
            "model_call",
            step=step,
            model=response.model,
            latency_ms=latency_ms,
            input_tokens=usage.input_tokens,
            output_tokens=usage.output_tokens,
            cost_usd=usage.cost_usd,
            message=response.message.model_dump(),
        )

    def model_error(self, *, step: int, latency_ms: int, error: BaseException) -> None:
        self.event(
            "model_error",
            step=step,
            latency_ms=latency_ms,
            error=f"{type(error).__name__}: {error}",
        )

    def tool_call(
        self,
        call: ToolCall,
        *,
        step: int,
        latency_ms: int,
        result: str | None = None,
        error: BaseException | None = None,
    ) -> None:
        self.tool_calls += 1
        self.event(
            "tool_call",
            step=step,
            tool=call.name,
            call_id=call.id,
            arguments=call.arguments,
            latency_ms=latency_ms,
            result=result,
            error=None if error is None else f"{type(error).__name__}: {error}",
        )


def read_trace(path: Path) -> list[dict[str, Any]]:
    """Every event in a trace file, in order."""
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]

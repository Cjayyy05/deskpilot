"""Traces: one JSON Lines file per trace_id, with totals; never breaks a ticket."""

from agent.core.models import text
from agent.core.tracing import TRACE_DIR_ENV, Trace, default_trace_dir, read_trace
from agent.core.types import ModelResponse, ToolCall, Usage


def response(input_tokens, output_tokens, cost):
    return ModelResponse(
        message=text("hi"),
        usage=Usage(input_tokens=input_tokens, output_tokens=output_tokens, cost_usd=cost),
        model="m/x",
    )


def test_trace_writes_events_to_a_file_named_by_trace_id(tmp_path):
    trace = Trace(directory=tmp_path)
    trace.event("ticket_start", ticket_id="T-1")
    trace.model_call(response(100, 10, 0.001), step=1, latency_ms=12)
    trace.tool_call(ToolCall(id="c1", name="get_order"), step=1, latency_ms=3, result="{}")
    trace.tool_call(ToolCall(id="c2", name="x"), step=2, latency_ms=1, error=OSError("disk"))

    path = tmp_path / f"{trace.trace_id}.jsonl"
    events = read_trace(path)
    assert [e["kind"] for e in events] == ["ticket_start", "model_call", "tool_call", "tool_call"]
    assert all(e["trace_id"] == trace.trace_id for e in events)
    assert events[1]["input_tokens"] == 100 and events[1]["latency_ms"] == 12
    assert events[2]["tool"] == "get_order" and events[2]["result"] == "{}"
    assert events[3]["error"] == "OSError: disk"
    assert "ts" in events[0] and "elapsed_ms" in events[0]


def test_totals_add_up_and_cost_is_none_if_any_call_is_unpriced(tmp_path):
    trace = Trace(directory=tmp_path)
    trace.model_call(response(100, 10, 0.001), step=1, latency_ms=1)
    trace.model_call(response(50, 5, 0.002), step=2, latency_ms=1)
    assert (trace.input_tokens, trace.output_tokens, trace.model_calls) == (150, 15, 2)
    assert abs(trace.cost_usd - 0.003) < 1e-12

    trace.model_call(response(1, 1, None), step=3, latency_ms=1)
    assert trace.cost_usd is None


def test_unwritable_trace_folder_does_not_raise(tmp_path):
    blocker = tmp_path / "not-a-folder"
    blocker.write_text("x")
    trace = Trace(directory=blocker)
    trace.event("ticket_start")  # cannot create a folder where a file is
    trace.model_call(response(1, 1, 0.0), step=1, latency_ms=1)
    assert trace.path is None
    assert trace.input_tokens == 1


def test_trace_dir_comes_from_environment(monkeypatch, tmp_path):
    monkeypatch.setenv(TRACE_DIR_ENV, str(tmp_path))
    assert default_trace_dir() == tmp_path
    monkeypatch.delenv(TRACE_DIR_ENV)
    assert default_trace_dir().name == "traces"

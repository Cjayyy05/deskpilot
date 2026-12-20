"""The FastAPI app. It wraps a ticket handler; it knows nothing about the shop.

The handler is injected (``create_app(handler)``), so tests pass a fake and the real
pipeline is wired up in ``agent.service.main``. See docs/CONTRACT.md, "The HTTP service".
"""

from __future__ import annotations

import hmac
import logging
from collections.abc import Callable
from typing import Annotated

import anyio
import anyio.to_thread
from fastapi import Depends, FastAPI, HTTPException, status
from fastapi.responses import JSONResponse
from fastapi.security import APIKeyHeader

from agent.core.types import TicketInput, TicketResult

TicketHandler = Callable[[TicketInput], TicketResult]

KEY_HEADER = "X-DeskPilot-Key"
DEFAULT_MAX_CONCURRENT_TICKETS = 4

logger = logging.getLogger("deskpilot.service")

_key_header = APIKeyHeader(
    name=KEY_HEADER,
    auto_error=False,
    description="Shared secret. Must match DESKPILOT_SERVICE_KEY on the service.",
)


def create_app(
    handler: TicketHandler | None,
    *,
    service_key: str | None,
    unavailable_reason: str | None = None,
    max_concurrent_tickets: int = DEFAULT_MAX_CONCURRENT_TICKETS,
) -> FastAPI:
    """Build the HTTP app around ``handler``.

    - ``handler`` is called once per ticket, in a worker thread. ``None`` means the
      pipeline could not be loaded: ``/tickets`` then answers 503 with
      ``unavailable_reason``, while ``/health`` keeps answering.
    - ``service_key`` is the shared secret callers must send in ``X-DeskPilot-Key``.
      ``None`` or empty means no key is configured, and every ticket request gets 401.
    - ``max_concurrent_tickets`` caps how many tickets run at once. Extra requests wait.
    """
    if handler is None and not unavailable_reason:
        unavailable_reason = "no ticket handler was given to the service"
    expected_key = service_key or ""
    if not expected_key:
        logger.warning("DESKPILOT_SERVICE_KEY is not set: every /tickets request will get 401")
    if handler is None:
        logger.warning("ticket pipeline unavailable: %s", unavailable_reason)

    limiter = anyio.CapacityLimiter(max_concurrent_tickets)

    def require_key(key: Annotated[str | None, Depends(_key_header)]) -> None:
        if not expected_key:
            raise HTTPException(
                status.HTTP_401_UNAUTHORIZED,
                detail="the service has no DESKPILOT_SERVICE_KEY set, so it accepts no tickets",
            )
        if key is None or not hmac.compare_digest(key.encode(), expected_key.encode()):
            raise HTTPException(
                status.HTTP_401_UNAUTHORIZED, detail=f"missing or wrong {KEY_HEADER} header"
            )

    app = FastAPI(
        title="DeskPilot agent service",
        summary="Decides what to do with one support ticket: auto-reply or hand off.",
        version="0.1.0",
    )

    @app.get("/health")
    async def health() -> dict[str, str]:
        """Liveness. Runs on the event loop, so it answers while tickets are busy."""
        return {"status": "ok"}

    @app.post(
        "/tickets",
        response_model=TicketResult,
        dependencies=[Depends(require_key)],
        responses={
            401: {"description": f"Missing or wrong {KEY_HEADER}"},
            500: {"description": 'The pipeline failed: {"error": "...", "ticket_id": "..."}'},
            503: {"description": 'The pipeline is not loaded: {"error": "...", "ticket_id": ...}'},
        },
    )
    async def tickets(ticket: TicketInput) -> TicketResult | JSONResponse:
        if handler is None:
            return _error(
                status.HTTP_503_SERVICE_UNAVAILABLE,
                f"ticket pipeline unavailable: {unavailable_reason}",
                ticket.ticket_id,
            )
        try:
            # The handler is blocking (model calls). Run it in a worker thread so the
            # event loop, and with it /health, stays free.
            result = await anyio.to_thread.run_sync(handler, ticket, limiter=limiter)
        except Exception as exc:
            logger.exception("ticket %s: handler raised", ticket.ticket_id)
            return _error(
                status.HTTP_500_INTERNAL_SERVER_ERROR,
                f"the ticket pipeline failed ({type(exc).__name__}); see the service log",
                ticket.ticket_id,
            )
        if not isinstance(result, TicketResult):
            logger.error("ticket %s: handler returned %r", ticket.ticket_id, type(result))
            return _error(
                status.HTTP_500_INTERNAL_SERVER_ERROR,
                f"the ticket pipeline returned {type(result).__name__}, not a TicketResult",
                ticket.ticket_id,
            )
        if result.ticket_id != ticket.ticket_id:
            logger.error(
                "ticket %s: handler returned a result for %s", ticket.ticket_id, result.ticket_id
            )
            return _error(
                status.HTTP_500_INTERNAL_SERVER_ERROR,
                "the ticket pipeline returned a result for a different ticket",
                ticket.ticket_id,
            )
        return result

    return app


def _error(code: int, message: str, ticket_id: str) -> JSONResponse:
    return JSONResponse(status_code=code, content={"error": message, "ticket_id": ticket_id})

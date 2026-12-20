"""HTTP API around the ticket pipeline (Phase 5).

``create_app(handler, service_key=...)`` builds the app around any
``Callable[[TicketInput], TicketResult]``. ``agent.service.main.create_default_app``
wires in the real shop pipeline.
"""

from agent.service.app import KEY_HEADER, TicketHandler, create_app

__all__ = ["KEY_HEADER", "TicketHandler", "create_app"]

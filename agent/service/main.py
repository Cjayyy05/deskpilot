"""Wire the real shop pipeline into the HTTP app.

Run it with:

    uv run uvicorn --factory agent.service.main:create_default_app --port 8000

Startup never fails because of the pipeline. If the pipeline cannot be loaded (the module
is missing or broken, or no model is configured), the service still starts and answers
``/health``, and every ``/tickets`` request gets 503 with the reason. The reason is also
logged once at startup.
"""

from __future__ import annotations

import importlib
import logging
import os
from collections.abc import Mapping

from dotenv import load_dotenv
from fastapi import FastAPI

from agent.service.app import TicketHandler, create_app

PIPELINE_MODULE = "agent.domains.shop.pipeline"

logger = logging.getLogger("deskpilot.service")


def load_pipeline(
    env: Mapping[str, str], module_name: str = PIPELINE_MODULE
) -> tuple[TicketHandler | None, str | None]:
    """Return ``(handle_ticket, None)``, or ``(None, reason)`` when it cannot be used.

    Imports the pipeline but calls nothing, so this never contacts a model provider.
    """
    if not env.get("DESKPILOT_MODEL", "").strip():
        return None, "DESKPILOT_MODEL is not set, so there is no model to answer tickets"
    try:
        module = importlib.import_module(module_name)
    except Exception as exc:  # any import-time failure means "unavailable", not a crash
        return None, f"could not import {module_name} ({type(exc).__name__}: {exc})"
    handler = getattr(module, "handle_ticket", None)
    if not callable(handler):
        return None, f"{module_name} has no callable handle_ticket"
    return handler, None


def create_default_app() -> FastAPI:
    """App factory for uvicorn: reads settings from the environment and ``.env``."""
    load_dotenv()  # does not override variables that are already set
    logging.basicConfig(level=logging.INFO)
    handler, reason = load_pipeline(os.environ)
    if handler is not None:
        logger.info("ticket pipeline loaded from %s", PIPELINE_MODULE)
    return create_app(
        handler,
        service_key=os.environ.get("DESKPILOT_SERVICE_KEY", "").strip() or None,
        unavailable_reason=reason,
    )

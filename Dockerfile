# syntax=docker/dockerfile:1
# DeskPilot agent service: FastAPI on port 8000.
#
# Build:  docker compose build agent      (or: docker build -t deskpilot-agent .)
#
# Base images are pinned by tag and digest, checked 2026-12-20. Change them deliberately.
# The shop database is built inside the image from build_db.py with its fixed seed, so the
# image never contains whatever shop.sqlite happens to be on the build machine.

ARG UV_IMAGE=ghcr.io/astral-sh/uv:0.14.0@sha256:63f073253f2826c7776cfd6072c08003422c4ada0ed87c7edc734ad2358f2c7f
ARG PYTHON_IMAGE=python:3.13.18-slim-trixie@sha256:608ead88b4be5e5f73e861b3fc7cc07076c9565a907051140a252e4d7be36534

FROM ${UV_IMAGE} AS uv

# --- Build stage: install locked dependencies, then build the shop database -------------
FROM ${PYTHON_IMAGE} AS build
COPY --from=uv /uv /bin/uv

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    UV_PROJECT_ENVIRONMENT=/app/.venv

WORKDIR /app

# Dependencies first, so code changes do not reinstall them. --locked fails if uv.lock is
# out of date with pyproject.toml. --no-dev leaves out pytest, ruff and httpx.
COPY pyproject.toml uv.lock .python-version ./
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --locked --no-dev --no-install-project

COPY agent ./agent
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --locked --no-dev

# Reproducible: fixed seed and fixed shop "today". The command prints the content digest,
# which should match the one printed by the same command on any other machine.
RUN /app/.venv/bin/python -m agent.domains.shop.build_db

# --- Runtime stage: no uv, no build tools, non-root -------------------------------------
FROM ${PYTHON_IMAGE} AS runtime

RUN groupadd --system --gid 10001 deskpilot \
    && useradd --system --uid 10001 --gid deskpilot --create-home --home-dir /home/deskpilot deskpilot

WORKDIR /app
COPY --from=build /app/.venv /app/.venv
COPY --from=build /app/agent /app/agent

# Code and data stay owned by root (read-only for the service). Only traces/ is writable.
RUN mkdir -p /app/traces && chown deskpilot:deskpilot /app/traces

ENV PATH="/app/.venv/bin:${PATH}" \
    PYTHONPATH=/app \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1

USER deskpilot
EXPOSE 8000

CMD ["uvicorn", "--factory", "agent.service.main:create_default_app", "--host", "0.0.0.0", "--port", "8000"]

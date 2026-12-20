"""Shared test setup. Every test here runs offline: any attempt to call a model fails it."""

from __future__ import annotations

import pytest


class ModelCallAttempted(AssertionError):
    """A test tried to call a real model."""


def _refuse(*args, **kwargs):
    raise ModelCallAttempted(f"a test tried to call a model: model={kwargs.get('model')!r}")


@pytest.fixture(autouse=True)
def no_model_calls(monkeypatch):
    """Block LiteLLM everywhere it is reachable from tau2 and the agent core."""
    import litellm
    import tau2.utils.llm_utils as tau2_llm

    monkeypatch.setattr(litellm, "completion", _refuse)
    monkeypatch.setattr(litellm, "acompletion", _refuse)
    monkeypatch.setattr(tau2_llm, "completion", _refuse)
    yield

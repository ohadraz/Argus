"""Who answers every model call: the worker's agents and judges, and the Intent
Reader's two calls.

Which of the provider's models answers whom is read off its settings, by the root
that built them: the port says nothing of models, so nothing reads one off a
provider.
"""

from __future__ import annotations

from contextlib import AbstractContextManager

from agent_runtime import ModelProvider
from llm_anthropic import AnthropicSettings as ModelSettings
from llm_anthropic import a_provider_at, context_window_of

__all__ = [
    "ModelSettings",
    "the_context_window_of",
    "the_model_provider_at"
]


def the_model_provider_at(settings: ModelSettings) -> AbstractContextManager[ModelProvider]:
    """The model provider, reached where `settings` say, for as long as the block
    runs - and what it holds open closed with it."""
    return a_provider_at(settings)


def the_context_window_of(model: str) -> int:
    """How many tokens `model`, one of this provider's, reads in one request.
    Raises `ValueError` for one Argus knows no window for."""
    return context_window_of(model)

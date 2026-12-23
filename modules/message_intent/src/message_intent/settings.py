"""How hard the Intent Reader's two model calls think, and how often it looks.

Declared here because the Intent Reader is the one reader, and its process
installs this package. Which model answers each call is the provider's to name;
how much effort each earns is Argus's.
"""

from __future__ import annotations

from agent_runtime import Reasoning
from core import DeclaredSettings
from pydantic import Field


class IntentSettings(DeclaredSettings):
    """The effort of classifying a message and of answering a question, and the
    pause between looks for something new."""

    # How hard the model classifying what a person wrote in an incident's
    # thread thinks, and the one answering what they asked; and how often the
    # intent reader looks for something new. Classifying is one short question
    # with five answers, measured at `low` (the intent eval, twelve of twelve);
    # answering, measured at `medium` (the answering eval, every case at its
    # bar); the pause is the delay between a person writing and Argus offering
    # to resolve, paid only when there was nothing new.
    classifying_effort: Reasoning = Field(default=Reasoning.LOW)
    answering_effort: Reasoning = Field(default=Reasoning.MEDIUM)
    intent_poll_seconds: float = Field(default=2.0, gt=0.0)

"""A card in words, for the postmortem as text."""

from __future__ import annotations

from postmortem_rendering.impact import Card


def card_said(card: Card) -> str:
    """A figure, what it is, and what supports it where anything does."""
    note = f" ({card.note})" if card.note else ""

    return f"{card.value} - {card.label}{note}"

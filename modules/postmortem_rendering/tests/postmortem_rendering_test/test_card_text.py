"""A card in words, as the postmortem as text says it."""

from __future__ import annotations

import pytest
from argus_testkit import Scenario, the_answer_was
from postmortem_rendering.card_text import card_said
from postmortem_rendering.impact import Card

from postmortem_rendering_test.framework.synopses import A_DURATION_CARD


@pytest.mark.unit
def test_a_figure_is_said_before_what_it_is() -> None:
    Scenario() \
        .when(
            lambda: card_said(A_DURATION_CARD)
        ) \
        .then(
            the_answer_was(f"{A_DURATION_CARD.value} - {A_DURATION_CARD.label}")
        )


@pytest.mark.unit
def test_what_supports_a_figure_is_said_after_it() -> None:
    a_card_with_a_note = Card(value="7m 12s", label="onset until back to normal",
                              note="read off the error rate")

    Scenario() \
        .given(
            a_card_with_a_note
        ) \
        .when(
            lambda: card_said(a_card_with_a_note)
        ) \
        .then(
            the_answer_was(f"{a_card_with_a_note.value} - {a_card_with_a_note.label} "
                           f"({a_card_with_a_note.note})")
        )

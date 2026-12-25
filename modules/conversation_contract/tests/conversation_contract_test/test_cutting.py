"""How much of a person's message an agent is handed: all of what a person
types, and the two ends of what they paste.

The words are the person's and the account of the cut is Argus's, so the two are
asserted apart: an agent puts the first in a fence and the second before it.
"""

from __future__ import annotations

import pytest
from argus_testkit import Assertion, Scenario, all_of
from conversation_contract import (
    KEPT_OF_EACH_END,
    LONGEST_KEPT_WHOLE,
    CutMessage,
    cut_to_fit,
)


@pytest.mark.unit
def test_a_message_as_long_as_is_handed_whole_is_handed_whole() -> None:
    # Character for character, with nothing said of a cut: what a model reads of
    # an ordinary message is what the person wrote.
    the_longest_whole = "x" * LONGEST_KEPT_WHOLE

    Scenario() \
        .given(the_longest_whole) \
        .when(lambda: cut_to_fit(the_longest_whole)) \
        .then(all_of(
            _the_words_are(the_longest_whole),
            _nothing_is_said_of_a_cut()
        ))


@pytest.mark.unit
def test_a_longer_message_is_handed_as_its_start_and_its_end() -> None:
    # What a person says of a log they paste is before it or after it, so both
    # ends are kept, and what goes is the middle.
    some_missing = 36_000
    the_start, the_end = "s" * KEPT_OF_EACH_END, "e" * KEPT_OF_EACH_END
    a_pasted_log = f"{the_start}{'m' * some_missing}{the_end}"

    Scenario() \
        .given(a_pasted_log) \
        .when(lambda: cut_to_fit(a_pasted_log)) \
        .then(all_of(
            _the_words_are(
                f"{the_start}\n[... {some_missing:,} characters not shown ...]\n{the_end}"
            ),
            _the_cut_is_said_to_be(f"{len(a_pasted_log):,}", f"{KEPT_OF_EACH_END:,}",
                                   f"{some_missing:,}")
        ))


def _the_words_are(expected: str) -> Assertion[CutMessage]:
    def assertion(fitted: CutMessage) -> bool:
        if fitted.words != expected:
            raise AssertionError(
                f"Expected the words handed over to be {len(expected)} characters, "
                f"[{_the_ends_of(expected)}], and they were {len(fitted.words)}, "
                f"[{_the_ends_of(fitted.words)}]."
            )

        return True

    return assertion


def _nothing_is_said_of_a_cut() -> Assertion[CutMessage]:
    def assertion(fitted: CutMessage) -> bool:
        if fitted.cut:
            raise AssertionError(
                f"Expected nothing said of a cut in a message handed whole, got [{fitted.cut}]."
            )

        return True

    return assertion


def _the_cut_is_said_to_be(*figures: str) -> Assertion[CutMessage]:
    """How long the message was, how much of each end is shown, and how much is not."""
    def assertion(fitted: CutMessage) -> bool:
        unsaid = [figure for figure in figures if figure not in fitted.cut]
        if unsaid:
            raise AssertionError(
                f"Expected the account of the cut to say {unsaid}, got [{fitted.cut}]."
            )

        return True

    return assertion


def _the_ends_of(words: str) -> str:
    """Enough of a message to tell it by, in a failure message."""
    return f"{words[:20]!r} to {words[-20:]!r}"

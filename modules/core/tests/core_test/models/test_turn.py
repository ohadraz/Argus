"""What a turn's token counts may say together.

`input_tokens` is every token the model read, cached or not, and the two cache
counts are parts of it: what was served from the cache and what was written to
it. So a turn whose cache counts add up to more than its input reports a prompt
smaller than its own parts, which no provider can report - and is exactly the
turn a builder still writing the uncached remainder as `input_tokens` makes,
which every sum over it would then charge at a fraction of what was read.
"""

from __future__ import annotations

import pytest
from argus_testkit import (
    Assertion,
    Scenario,
    all_of,
    an_error_was_raised,
    attempting,
    the_error_mentioned,
)
from core.models.turn import Turn
from pydantic import ValidationError

DONT_CARE_TEXT = "dont care what it said"
DONT_CARE_OUTPUT_TOKENS = 308


@pytest.mark.unit
def test_a_turn_whose_cache_counts_exceed_its_input_is_rejected() -> None:
    # The shape a turn has when `input_tokens` was written as Anthropic's
    # uncached remainder: a handful of tokens against thousands cached.
    some_uncached_remainder = 22
    some_cache_read_tokens = 9_479

    Scenario() \
        .when(
            attempting(
                lambda: Turn(
                    text=DONT_CARE_TEXT,
                    tool_calls=[],
                    input_tokens=some_uncached_remainder,
                    output_tokens=DONT_CARE_OUTPUT_TOKENS,
                    cache_read_tokens=some_cache_read_tokens
                )
            )
        ) \
        .then(
            all_of(
                an_error_was_raised(ValidationError),
                the_error_mentioned("cache")
            )
        )


@pytest.mark.unit
def test_a_turn_whose_cache_writes_exceed_its_input_is_rejected() -> None:
    # The other part, apart: a check that summed only the reads would pass the
    # turn that paid to fill the cache.
    some_uncached_remainder = 4
    some_cache_write_tokens = 30_422

    Scenario() \
        .when(
            attempting(
                lambda: Turn(
                    text=DONT_CARE_TEXT,
                    tool_calls=[],
                    input_tokens=some_uncached_remainder,
                    output_tokens=DONT_CARE_OUTPUT_TOKENS,
                    cache_write_tokens=some_cache_write_tokens
                )
            )
        ) \
        .then(
            all_of(
                an_error_was_raised(ValidationError),
                the_error_mentioned("cache")
            )
        )


@pytest.mark.unit
def test_a_turn_whose_whole_prompt_came_through_the_cache_is_accepted() -> None:
    # The edge, and a real one: a prompt can be served and written by the cache
    # entirely, with nothing left uncached.
    some_cache_read_tokens = 9_479
    some_cache_write_tokens = 1_204
    every_token_it_read = some_cache_read_tokens + some_cache_write_tokens

    Scenario() \
        .when(
            lambda: Turn(
                text=DONT_CARE_TEXT,
                tool_calls=[],
                input_tokens=every_token_it_read,
                output_tokens=DONT_CARE_OUTPUT_TOKENS,
                cache_read_tokens=some_cache_read_tokens,
                cache_write_tokens=some_cache_write_tokens
            )
        ) \
        .then(
            _its_input_was(every_token_it_read)
        )


@pytest.mark.unit
def test_a_turn_that_used_no_cache_is_accepted() -> None:
    # Every turn of a run against a model or a double that does not cache.
    some_input_tokens = 1_200

    Scenario() \
        .when(
            lambda: Turn(
                text=DONT_CARE_TEXT,
                tool_calls=[],
                input_tokens=some_input_tokens,
                output_tokens=DONT_CARE_OUTPUT_TOKENS
            )
        ) \
        .then(
            _its_input_was(some_input_tokens)
        )


def _its_input_was(expected: int) -> Assertion[Turn]:
    def assertion(turn: Turn) -> bool:
        if turn.input_tokens != expected:
            raise AssertionError(
                f"Expected a turn that read [{expected}] tokens, got [{turn.input_tokens}]."
            )

        return True

    return assertion

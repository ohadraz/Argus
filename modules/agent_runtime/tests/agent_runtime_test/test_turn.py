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
from agent_runtime import ToolCall, Turn, Verbatim
from argus_testkit import (
    Assertion,
    Scenario,
    all_of,
    an_error_was_raised,
    attempting,
    the_answer_was,
    the_error_mentioned,
)
from pydantic import JsonValue, ValidationError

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


@pytest.mark.unit
def test_a_turn_holding_nothing_verbatim_is_written_as_turns_always_were() -> None:
    # Every turn a client that sends no thinking back reads, and every stored
    # record and recording of one: a key written for nothing would change them
    # all.
    some_input_tokens = 1_200
    every_key_a_turn_was_written_with = {"text", "reasoning", "tool_calls", "input_tokens",
                                         "output_tokens", "cache_read_tokens",
                                         "cache_write_tokens"}

    Scenario() \
        .given(
            some_turn := Turn(text=DONT_CARE_TEXT, tool_calls=[], input_tokens=some_input_tokens,
                              output_tokens=DONT_CARE_OUTPUT_TOKENS)
        ) \
        .when(
            lambda: set(some_turn.model_dump(mode="json"))
        ) \
        .then(
            _written_with_exactly(every_key_a_turn_was_written_with)
        )


@pytest.mark.unit
def test_a_turn_after_a_failed_attempt_reads_back_as_it_was_written() -> None:
    # Left out where there was none, as the case above pins, and kept where
    # there was: a turn written down keeps the count.
    some_input_tokens = 1_200
    some_failed_attempt_tokens = 4_004

    Scenario() \
        .given(
            some_turn := Turn(text=DONT_CARE_TEXT, tool_calls=[], input_tokens=some_input_tokens,
                              output_tokens=DONT_CARE_OUTPUT_TOKENS,
                              failed_attempt_tokens=some_failed_attempt_tokens)
        ) \
        .when(
            lambda: Turn.model_validate(some_turn.model_dump(mode="json"))
        ) \
        .then(
            the_answer_was(some_turn)
        )


@pytest.mark.unit
def test_a_turn_holding_its_blocks_verbatim_reads_back_as_it_was_written() -> None:
    # Stored and restored as any field is: a resumed walk sends back what the
    # model sent, not a copy that lost a block or reordered one.
    some_input_tokens = 1_200
    some_blocks: tuple[dict[str, JsonValue], ...] = (
        {"type": "thinking", "thinking": "the flag first", "signature": "sig"},
        {"type": "text", "text": "the flag switched"})
    some_binding = "some-binding"
    some_thoughts_dropped = 1

    Scenario() \
        .given(
            some_turn := Turn(text=DONT_CARE_TEXT, tool_calls=[], input_tokens=some_input_tokens,
                              output_tokens=DONT_CARE_OUTPUT_TOKENS,
                              verbatim=Verbatim(blocks=some_blocks, bound_to=some_binding,
                                                dropped=some_thoughts_dropped))
        ) \
        .when(
            lambda: Turn.model_validate(some_turn.model_dump(mode="json"))
        ) \
        .then(
            the_answer_was(some_turn)
        )


@pytest.mark.unit
def test_a_call_read_as_it_came_is_written_as_calls_always_were() -> None:
    # Every receipt and every recording of a call holds these keys and no other.
    every_key_a_call_was_written_with = {"id", "name", "arguments"}

    Scenario() \
        .given(
            some_call := ToolCall(id="call-1", name="submit_fix", arguments={"files": []})
        ) \
        .when(
            lambda: set(some_call.model_dump(mode="json"))
        ) \
        .then(
            _written_with_exactly(every_key_a_call_was_written_with)
        )


@pytest.mark.unit
def test_a_call_read_from_text_reads_back_as_it_was_written() -> None:
    # Both halves of it: what the agent was handed, and what goes back to the
    # model.
    Scenario() \
        .given(
            some_call := ToolCall(id="call-1", name="submit_fix", arguments={"files": []},
                                  as_written={"files": "[]"})
        ) \
        .when(
            lambda: ToolCall.model_validate(some_call.model_dump(mode="json"))
        ) \
        .then(
            the_answer_was(some_call)
        )


def _written_with_exactly(expected: set[str]) -> Assertion[set[str]]:
    def assertion(written: set[str]) -> bool:
        if written != expected:
            raise AssertionError(
                f"Expected it written with the keys {sorted(expected)}, got "
                f"{sorted(written)}."
            )

        return True

    return assertion


def _its_input_was(expected: int) -> Assertion[Turn]:
    def assertion(turn: Turn) -> bool:
        if turn.input_tokens != expected:
            raise AssertionError(
                f"Expected a turn that read [{expected}] tokens, got [{turn.input_tokens}]."
            )

        return True

    return assertion

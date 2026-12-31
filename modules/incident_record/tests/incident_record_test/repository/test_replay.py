"""Where a call Argus made out of its own process is written down (spec §11.1).

The subscriber's counterpart for the replay log: `core.replay` says what
an entry is and how it is handed over, and this is the only thing that knows
it ends up in Postgres.

It writes here and touches nothing else, which is what leaves spec §7.1's
single-writer rule intact as this table arrives - the four domain tables keep
the one writer they had, the account has its own, and this has a third.

What is under test is the round trip and the order. Both matter more here than
in most tables: an entry exists to stand in for a call that will not be made
again, so a payload that came back reshaped is a call that cannot be replayed,
and two calls read back in the wrong order are a conversation that no longer
makes sense.
"""

from __future__ import annotations

from collections.abc import Callable
from functools import partial
from typing import Any

import psycopg
import pytest
from argus_testkit import (
    Assertion,
    Scenario,
    all_of,
    an_error_was_raised,
    attempting,
    calling,
    the_answer_was,
)
from core import utc_now
from core.models import Alert
from core.replay import CallType, ReplayEntry
from core.stored import NewerShape, Shapes, Stored
from incident_record.repository import incidents, replay
from incident_record.repository.shapes import RECORD_SHAPES, RECORDED_CALL
from postgres import connect_from_env
from pydantic import JsonValue

from incident_record_test.framework import no_column_is_empty, written_and_rolled_back
from incident_record_test.framework.builders import an_incident_created_for

SOME_MODEL = "claude-opus-5"
SOME_INPUT_TOKENS = 9_501
SOME_OUTPUT_TOKENS = 308

# What a step of a later release makes of a call's answer.
WHAT_A_STEP_WROTE = "as a later release words it"


@pytest.mark.integration
def test_a_recorded_call_comes_back_with_both_payloads_whole() -> None:
    # The whole point of the table. Both sides cross the boundary as JSON, so
    # both are what can come back a string that merely looks like a mapping -
    # and an entry that lost either is an entry that replays nothing.
    some_request = {
        "transcript": [{"text": "what caused the error rate to climb at 22:15?"}],
        "tools": [{"name": "get_logs"}]
    }
    some_response = {
        "text": "checking what changed before it",
        "tool_calls": [{"id": "toolu_01ABC", "name": "get_logs", "arguments": {}}],
        "input_tokens": 9501,
        "output_tokens": 308,
        "cache_read_tokens": 9479,
        "cache_write_tokens": 0
    }

    with connect_from_env() as conn:
        incident_id = an_incident_created_for(conn, _an_alert())
        an_entry = _an_entry_for(incident_id, request=some_request, response=some_response)
        the_recorded_calls_are = partial(_the_recorded_calls_are, conn, incident_id)

        Scenario() \
            .when(
                lambda: replay.record(conn, an_entry)
            ) \
            .then(
                the_recorded_calls_are([an_entry])
            )


@pytest.mark.integration
def test_the_calls_of_an_incident_come_back_in_the_order_they_were_made() -> None:
    # By `seq` rather than by `at`, and the two are not interchangeable: a loop
    # takes several turns inside one second, and a conversation read back in
    # whichever order two identical timestamps happened to sort is not a
    # conversation.
    with connect_from_env() as conn:
        incident_id = an_incident_created_for(conn, _an_alert())
        the_first_call = _an_entry_for(incident_id, request={"turn": 1})
        the_second_call = _an_entry_for(incident_id, request={"turn": 2})
        a_call_was_recorded = partial(_a_call_was_recorded, conn)
        the_recorded_calls_are = partial(_the_recorded_calls_are, conn, incident_id)

        Scenario() \
            .given(
                calling(a_call_was_recorded(the_first_call))
            ) \
            .when(
                lambda: replay.record(conn, the_second_call)
            ) \
            .then(
                the_recorded_calls_are([the_first_call, the_second_call])
            )


@pytest.mark.integration
def test_calls_made_for_another_incident_are_not_this_incidents() -> None:
    # A benchmark run drives many incidents through one database, and a metric
    # computed over a run that mixed two of them is wrong in a way no assertion
    # downstream would catch.
    with connect_from_env() as conn:
        incident_id = an_incident_created_for(conn, _an_alert())
        another_incident_id = an_incident_created_for(conn, _an_alert())
        this_incidents_call = _an_entry_for(incident_id)
        a_call_was_recorded = partial(_a_call_was_recorded, conn)
        the_recorded_calls_are = partial(_the_recorded_calls_are, conn, incident_id)

        Scenario() \
            .given(
                calling(a_call_was_recorded(_an_entry_for(another_incident_id)))
            ) \
            .when(
                lambda: replay.record(conn, this_incidents_call)
            ) \
            .then(
                all_of(
                    the_recorded_calls_are([this_incidents_call])
                )
            )


@pytest.mark.integration
def test_an_incident_that_made_no_calls_reads_as_empty_rather_than_missing() -> None:
    # An incident escalated on retrieval alone never reaches a model, and that
    # is a real path. Nothing recorded is a fact about the run, not a lookup
    # that failed.
    with connect_from_env() as conn:
        Scenario() \
            .given(
                an_incident_that_never_called_anything := an_incident_created_for(conn, _an_alert())
            ) \
            .when(
                lambda: replay.get_by_incident(
                    conn, an_incident_that_never_called_anything
                )
            ) \
            .then(
                _no_calls_were_recorded()
            )


@pytest.mark.integration
def test_what_an_incident_spent_is_what_its_model_calls_read_and_wrote() -> None:
    # `input_tokens` and `output_tokens`, and the cache counts not again.
    # `input_tokens` is the whole prompt, of which the cache read and the
    # cache write are parts, so a total adding them on top would report a
    # cached investigation at up to twice what it read - and the more of it
    # was cached, the more wrong the figure.
    some_uncached_tokens = 22
    some_cache_read_tokens = 9_479
    some_cache_write_tokens = 1_204
    some_input_tokens = some_uncached_tokens + some_cache_read_tokens + some_cache_write_tokens
    some_output_tokens = 308

    with connect_from_env() as conn:
        incident_id = incidents.create(conn, Alert(service="io-shop", alert_name="HighErrorRate"),
                                       at=utc_now())

        Scenario() \
            .given(
                calling(lambda: replay.record(conn, _a_model_call(
                    incident_id,
                    input_tokens=some_input_tokens,
                    output_tokens=some_output_tokens,
                    cache_read_tokens=some_cache_read_tokens,
                    cache_write_tokens=some_cache_write_tokens
                )))
            ) \
            .when(
                lambda: replay.get_tokens_spent(conn, incident_id)
            ) \
            .then(
                _what_was_spent_was(some_input_tokens + some_output_tokens)
            )


@pytest.mark.integration
def test_what_an_incident_spent_does_not_rest_on_what_its_stored_answers_call_it() -> None:
    # An older release's calls name the counts as it named them. Summed out of the
    # answers, every one of them would count for nothing and the total would say so
    # with confidence.
    with connect_from_env() as conn:
        incident_id = an_incident_created_for(conn, _an_alert())
        an_entry_naming_no_count = _an_entry_for(incident_id, response={"text": "kukibuki"})

        Scenario() \
            .given(
                calling(lambda: replay.record(conn, an_entry_naming_no_count))
            ) \
            .when(
                lambda: replay.get_tokens_spent(conn, incident_id)
            ) \
            .then(
                _what_was_spent_was(SOME_INPUT_TOKENS + SOME_OUTPUT_TOKENS)
            )


@pytest.mark.integration
def test_a_call_written_in_an_older_shape_is_brought_up_before_it_is_read() -> None:
    # Read with the shapes of a release one step on.
    one_step_on = Shapes(upcasters={
        RECORDED_CALL: [*RECORD_SHAPES.steps_of(RECORDED_CALL), _a_step_rewording_the_answer]
    })

    with connect_from_env() as conn:
        incident_id = an_incident_created_for(conn, _an_alert())
        an_entry = _an_entry_for(incident_id)

        Scenario() \
            .given(
                calling(lambda: replay.record(conn, an_entry))
            ) \
            .when(
                lambda: replay.get_by_incident(conn, incident_id, one_step_on)
            ) \
            .then(
                the_answer_was([
                    an_entry.model_copy(update={"response": {"said": WHAT_A_STEP_WROTE}})
                ])
            )


@pytest.mark.integration
def test_a_call_a_newer_release_wrote_is_refused_as_one() -> None:
    a_later_shape = RECORD_SHAPES.current(RECORDED_CALL) + 1

    with connect_from_env() as conn:
        incident_id = an_incident_created_for(conn, _an_alert())

        Scenario() \
            .given(
                calling(lambda: replay.record(conn, _an_entry_for(incident_id))),
                calling(lambda: _every_call_marked_as_in(conn, a_later_shape))
            ) \
            .when(
                attempting(lambda: replay.get_by_incident(conn, incident_id))
            ) \
            .then(
                an_error_was_raised(NewerShape)
            )


@pytest.mark.integration
def test_what_an_incident_spent_counts_nothing_for_the_tools_it_called() -> None:
    # A retrieval is a call out of the process and costs no tokens. Counted
    # here it would inflate every incident by however many windows it read,
    # and most by more than the model.
    dont_care_tool = "get_log_lines"
    dont_care_request: dict[str, JsonValue] = {}
    dont_care_response: dict[str, JsonValue] = {"lines": []}

    with connect_from_env() as conn:
        incident_id = incidents.create(conn, Alert(service="io-shop", alert_name="HighErrorRate"),
                                       at=utc_now())

        Scenario() \
            .given(
                calling(lambda: replay.record(conn, ReplayEntry(
                    incident_id=incident_id,
                    call_type=CallType.MCP,
                    target=dont_care_tool,
                    request=dont_care_request,
                    response=dont_care_response
                )))
            ) \
            .when(
                lambda: replay.get_tokens_spent(conn, incident_id)
            ) \
            .then(
                _what_was_spent_was(0)
            )


@pytest.mark.integration
def test_an_incident_that_called_no_model_spent_nothing_rather_than_nothing_known() -> None:
    # A real path: escalating on retrieval alone never reaches a model. Zero
    # is the measurement, and the postmortem is entitled to print it.
    with connect_from_env() as conn:
        Scenario() \
            .given(
                an_incident_that_never_reached_a_model := incidents.create(
                    conn, Alert(service="io-shop", alert_name="HighErrorRate"),
                    at=utc_now()
                )
            ) \
            .when(
                lambda: replay.get_tokens_spent(
                    conn, an_incident_that_never_reached_a_model
                )
            ) \
            .then(
                _what_was_spent_was(0)
            )


def _a_step_rewording_the_answer(raw: Stored) -> Stored:
    return ({**raw, "response": {"said": WHAT_A_STEP_WROTE}} if isinstance(raw, dict)
            else raw)


def _every_call_marked_as_in(conn: psycopg.Connection, shape: int) -> None:
    conn.execute("UPDATE replay_log SET shape = %s", (shape,))


def _an_alert() -> Alert:
    return Alert(service="io-shop", alert_name="HighErrorRate")


def _no_calls_were_recorded() -> Assertion[list[ReplayEntry]]:
    """That the log answered with an empty run rather than a failed lookup.

    The distinction the test above is named for: an incident escalated on
    retrieval alone never reaches a model, so nothing recorded is a fact about
    that run. A reader that could not tell it from a missing incident would
    report a real run as an error.
    """
    def assertion(recorded: list[ReplayEntry]) -> bool:
        if recorded != []:
            raise AssertionError(f"Expected no calls to have been recorded, got {recorded}.")

        return True

    return assertion


def _what_was_spent_was(expected: int) -> Assertion[int]:
    """The incident's token total, as a figure.

    Zero is a measurement here rather than an absence, which is why it is
    asserted the same way as any other total: the postmortem prints what this
    returns, and "nothing was spent" is a thing it is entitled to print.
    """
    def assertion(spent: int) -> bool:
        if spent != expected:
            raise AssertionError(f"Expected [{expected}] tokens spent, got [{spent}].")

        return True

    return assertion


@pytest.mark.integration
def test_a_recorded_call_leaves_no_column_of_its_row_empty() -> None:
    # Every field of an entry is a column here rather than a payload with an
    # index lifted out of it, so every column is a fact a harness aggregates
    # over. One that arrived empty would not fail a query - it would quietly
    # leave a call out of the sum.
    with connect_from_env() as conn:
        incident_id = an_incident_created_for(conn, _an_alert())

        Scenario() \
            .when(
                lambda: replay.record(conn, _an_entry_for(incident_id))
            ) \
            .then(
                no_column_is_empty(conn, "replay_log", "incident_id", incident_id)
            )


@pytest.mark.integration
def test_a_call_rolled_back_by_its_caller_leaves_none_recorded() -> None:
    # Committing is the caller's. A call that committed on its own would stand
    # after its caller rolled back, and the incident's spending would count a
    # call its caller rolled back.
    with connect_from_env() as conn:
        incident_id = an_incident_created_for(conn, _an_alert())

        Scenario() \
            .given(
                calling(written_and_rolled_back(
                    conn, lambda: replay.record(conn, _an_entry_for(incident_id))
                ))
            ) \
            .when(
                lambda: replay.get_by_incident(conn, incident_id)
            ) \
            .then(
                _no_calls_were_recorded()
            )


def _an_entry_for(incident_id: str,
                  request: dict[str, Any] | None = None,
                  response: dict[str, Any] | None = None) -> ReplayEntry:
    return ReplayEntry(
        incident_id=incident_id,
        call_type=CallType.LLM,
        target=SOME_MODEL,
        request=request if request is not None else {"dont": "care"},
        response=response if response is not None else {"dont": "care"},
        input_tokens=SOME_INPUT_TOKENS,
        output_tokens=SOME_OUTPUT_TOKENS
    )


def _a_call_was_recorded(
    conn: psycopg.Connection, entry: ReplayEntry
) -> Callable[[], None]:
    def step() -> None:
        replay.record(conn, entry)

    return step


def _the_recorded_calls_are(conn: psycopg.Connection,
                            incident_id: str,
                            expected: list[ReplayEntry]) -> Assertion[Any]:
    """Every call recorded for this incident, in the order it was made.

    Compared as whole entries rather than field by field: what the table has to
    give back is the entry that went in, and an assertion that checked three
    fields would pass on a row that lost the other four.
    """
    def assertion(_result: Any) -> bool:
        stored = replay.get_by_incident(conn, incident_id)

        if stored != expected:
            raise AssertionError(f"Expected {expected!r}, got {stored!r}.")

        return True

    return assertion


def _a_model_call(incident_id: str,
                  input_tokens: int,
                  output_tokens: int,
                  cache_read_tokens: int,
                  cache_write_tokens: int) -> ReplayEntry:
    """One recorded model call, whose response is a turn as one is stored."""
    dont_care_request: dict[str, JsonValue] = {"transcript": []}
    dont_care_text = "kukibuki"
    dont_care_tool_calls: list[JsonValue] = []

    return ReplayEntry(
        incident_id=incident_id,
        call_type=CallType.LLM,
        target=SOME_MODEL,
        request=dont_care_request,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        response={
            "text": dont_care_text,
            "tool_calls": dont_care_tool_calls,
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
            "cache_read_tokens": cache_read_tokens,
            "cache_write_tokens": cache_write_tokens
        }
    )

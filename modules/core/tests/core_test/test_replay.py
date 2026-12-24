"""Every external call, written down well enough to replay (spec §4 principle 6).

The incident tables record what Argus concluded and the event stream records
what it did. This records the calls it made to find out: one row per call to a
model or a tool server, carrying the request that was sent and the answer that
came back.

It exists so a benchmark run does not have to re-spend tokens or re-hit a real
system to be re-examined - which means the entry has to be complete enough to
stand in for the call, not merely to describe it.

What a call cost is deliberately absent. No API returns a price, so a cost here
could only come from a rate card copied into this repo, correct until the
vendor moves it and silently wrong after. The token counts inside the recorded
response are the durable fact; pricing them is the reader's job, at whatever
the rate is when they ask.

This file is the seam - that an entry is built, reaches a recorder, and cannot
take the call down with it, but for a run that was lost - and the receipt kept
around a tool call
(`receipted`): each call that returns leaves one row under the tier's name for
it, its arguments by the names the tier asks them by and its answer as it came
back, all as JSON, and one that raised leaves none. What a wrapped model client
actually puts in one is `llm/test_recorded_client.py`.
"""

from __future__ import annotations

import logging
from typing import Any
from unittest.mock import create_autospec

import pytest
from argus_testkit import (
    Assertion,
    Kept,
    Scenario,
    all_of,
    an_error_was_raised,
    attempting,
    nothing_was_collected,
    one_record_was_logged,
    the_answer_was,
    the_error_mentioned,
    the_same_error_reached_the_caller,
)
from core import RunLost
from core.replay import (
    ADDED_KEY,
    CONTINUES_KEY,
    TRANSCRIPT_KEY,
    CallType,
    Recorder,
    Replay,
    ReplayEntry,
    receipted,
    the_transcript_of,
)
from core.telemetry import ARGUS_INCIDENT_ID
from pydantic import BaseModel, JsonValue, ValidationError

from core_test.framework.replay import (
    a_recorder_that_keeps_what_it_is_given,
    the_entry_was_recorded_for,
)

SOME_INCIDENT_ID = "3cd00c42-6c21-4209-9d22-8f2f89455386"
SOME_MODEL = "claude-opus-5"
SOME_TOOL = "read_repository_file"
# What a call names its arguments by, as the tier asks them.
SOME_PATH_NAME = "path"
SOME_REF_NAME = "ref"
SOME_PATH = "src/io_shop/spend_summary.py"
SOME_REF = "main"
SOME_SOURCE = "def average_spend_per_item_this_month(account):\n    ...\n"
DONT_CARE_REASON = "dont care why"
# Exchanges as a request holds them - their JSON - and the rows they are in.
SOME_EXCHANGE: JsonValue = {"text": "what caused the error rate to climb at 22:15?"}
SOME_OTHER_EXCHANGE: JsonValue = {"text": "checking the logs first"}
A_THIRD_EXCHANGE: JsonValue = {"text": "22:14 flag switched"}
SOME_ENTRY_ID = "6f1c2a3b-0d4e-4f5a-8b6c-7d8e9f0a1b2c"
SOME_OTHER_ENTRY_ID = "1a2b3c4d-5e6f-4a7b-8c9d-0e1f2a3b4c5d"



class _AnAnswer(BaseModel):
    """What a tool may answer with or be handed that is no plain value: a model
    of the package that owns it, which nothing here knows."""

    found: dict[str, list[str]]


@pytest.mark.unit
def test_a_recorded_call_names_the_incident_it_was_made_for() -> None:
    # The incident is bound into the recorder rather than passed at each call.
    # A model client's business is talking to a model; an incident id in its
    # signature would be Argus's domain leaking into an adapter, and one call
    # site forgetting to pass it would orphan a row nothing can join back.
    Scenario() \
        .given(
            recorded := a_recorder_that_keeps_what_it_is_given()
        ) \
        .when(
            lambda: Replay(SOME_INCIDENT_ID, recorded.take).record(
                call_type=CallType.LLM,
                target=SOME_MODEL,
                request={"dont": "care"},
                response={"dont": "care"}
            )
        ) \
        .then(
            the_entry_was_recorded_for(recorded, SOME_INCIDENT_ID)
        )


@pytest.mark.unit
def test_a_recorder_that_fails_does_not_fail_the_call_it_was_recording() -> None:
    # The one exception this codebase swallows, for the same reason `publish`
    # swallows one: an incident that would have resolved must resolve even when
    # nothing could write down what it did. A replay log is evidence about the
    # work, never a participant in it.
    Scenario() \
        .given(
            a_recorder_that_raises := _a_recorder_that_cannot_write()
        ) \
        .when(
            lambda: Replay(SOME_INCIDENT_ID, a_recorder_that_raises.take).record(
                call_type=CallType.LLM,
                target=SOME_MODEL,
                request={"dont": "care"},
                response={"dont": "care"}
            )
        ) \
        .then(
            _nothing_was_raised()
        )


@pytest.mark.unit
def test_a_recorder_that_fails_is_logged_as_a_warning(caplog: pytest.LogCaptureFixture) -> None:
    # Swallowed so the call goes on, and said so a replay log that has stopped
    # recording is found before an eval run is planned around rows that are
    # not there.
    Scenario() \
        .given(
            a_recorder_that_raises := _a_recorder_that_cannot_write()
        ) \
        .when(
            lambda: Replay(SOME_INCIDENT_ID, a_recorder_that_raises.take).record(
                call_type=CallType.LLM,
                target=SOME_MODEL,
                request={"dont": "care"},
                response={"dont": "care"}
            )
        ) \
        .then(
            one_record_was_logged(caplog, "core.replay", logging.WARNING,
                                  "call could not be recorded",
                                  values={"call_type": CallType.LLM,
                                          "target": SOME_MODEL,
                                          ARGUS_INCIDENT_ID: SOME_INCIDENT_ID},
                                  failure=RuntimeError)
        )


@pytest.mark.unit
def test_a_call_that_returns_leaves_one_receipt_naming_what_it_asked_and_what_came_back(
) -> None:
    receipts: Kept[ReplayEntry] = Kept()

    Scenario() \
        .given(
            a_reading := receipted(Replay(SOME_INCIDENT_ID, receipts.take), SOME_TOOL,
                                   _answering(SOME_SOURCE), SOME_PATH_NAME, SOME_REF_NAME)
        ) \
        .when(
            lambda: a_reading(SOME_PATH, SOME_REF)
        ) \
        .then(
            all_of(
                the_answer_was(SOME_SOURCE),
                _one_receipt(receipts, target=SOME_TOOL,
                             request={"arguments": {SOME_PATH_NAME: SOME_PATH,
                                                    SOME_REF_NAME: SOME_REF}},
                             response={"answer": SOME_SOURCE})
            )
        )


@pytest.mark.unit
def test_a_call_made_by_keyword_files_that_argument_by_its_keyword() -> None:
    # A call made by keyword would otherwise file the argument under no name at
    # all. Named for the first argument alone, so the second's name can only
    # come from its keyword.
    receipts: Kept[ReplayEntry] = Kept()

    Scenario() \
        .given(
            a_reading := receipted(Replay(SOME_INCIDENT_ID, receipts.take), SOME_TOOL,
                                   _answering(SOME_SOURCE), SOME_PATH_NAME)
        ) \
        .when(
            lambda: a_reading(SOME_PATH, ref=SOME_REF)
        ) \
        .then(
            _one_receipt(receipts, target=SOME_TOOL,
                         request={"arguments": {SOME_PATH_NAME: SOME_PATH,
                                                SOME_REF_NAME: SOME_REF}},
                         response={"answer": SOME_SOURCE})
        )


@pytest.mark.unit
def test_a_call_answering_with_a_model_is_kept_as_its_json() -> None:
    # The log holds JSON: a model kept as itself is a row nothing can write.
    some_answer = _AnAnswer(found={SOME_PATH: ["average_spend"]})
    receipts: Kept[ReplayEntry] = Kept()

    Scenario() \
        .given(
            a_reading := receipted(Replay(SOME_INCIDENT_ID, receipts.take), SOME_TOOL,
                                   _answering(some_answer), SOME_REF_NAME)
        ) \
        .when(
            lambda: a_reading(SOME_REF)
        ) \
        .then(
            _one_receipt(receipts, target=SOME_TOOL,
                         request={"arguments": {SOME_REF_NAME: SOME_REF}},
                         response={"answer": some_answer.model_dump(mode="json")})
        )


@pytest.mark.unit
def test_a_call_answering_with_a_list_of_models_is_kept_as_their_json() -> None:
    # A metrics read answers with minutes, each a model: kept as a list of
    # models, the row is one the log cannot write, and the receipt is lost to
    # a warning nobody reads.
    some_answer = [_AnAnswer(found={SOME_PATH: ["average_spend"]}),
                   _AnAnswer(found={SOME_PATH: ["spend_summary"]})]
    receipts: Kept[ReplayEntry] = Kept()

    Scenario() \
        .given(
            a_reading := receipted(Replay(SOME_INCIDENT_ID, receipts.take), SOME_TOOL,
                                   _answering(some_answer), SOME_REF_NAME)
        ) \
        .when(
            lambda: a_reading(SOME_REF)
        ) \
        .then(
            _one_receipt(receipts, target=SOME_TOOL,
                         request={"arguments": {SOME_REF_NAME: SOME_REF}},
                         response={"answer": [one.model_dump(mode="json")
                                              for one in some_answer]})
        )


@pytest.mark.unit
def test_a_call_handed_a_model_files_that_argument_as_its_json() -> None:
    # A write is handed the plan its claim carries, which is a model: filed as
    # itself, the request is one the log cannot write either.
    some_argument = _AnAnswer(found={SOME_PATH: ["average_spend"]})
    receipts: Kept[ReplayEntry] = Kept()

    Scenario() \
        .given(
            a_writing := receipted(Replay(SOME_INCIDENT_ID, receipts.take), SOME_TOOL,
                                   _answering(SOME_SOURCE), SOME_PATH_NAME)
        ) \
        .when(
            lambda: a_writing(some_argument)
        ) \
        .then(
            _one_receipt(receipts, target=SOME_TOOL,
                         request={"arguments": {
                             SOME_PATH_NAME: some_argument.model_dump(mode="json")
                         }},
                         response={"answer": SOME_SOURCE})
        )


@pytest.mark.unit
def test_a_call_that_raised_leaves_no_receipt_and_its_error_reaches_the_caller() -> None:
    # Nothing was answered, so there is nothing to keep a receipt for - and the
    # caller decides what a failed call comes to, as it did before.
    some_failure = RuntimeError(DONT_CARE_REASON)
    receipts: Kept[ReplayEntry] = Kept()

    Scenario() \
        .given(
            a_reading := receipted(Replay(SOME_INCIDENT_ID, receipts.take), SOME_TOOL,
                                   _raising(some_failure), SOME_REF_NAME)
        ) \
        .when(
            attempting(lambda: a_reading(SOME_REF))
        ) \
        .then(
            all_of(
                the_same_error_reached_the_caller(some_failure),
                nothing_was_collected(receipts)
            )
        )


@pytest.mark.unit
def test_a_recorder_that_cannot_write_costs_the_call_nothing() -> None:
    # A receipt is never part of the work: a call that returned is answered
    # whether or not the log could keep it.
    Scenario() \
        .given(
            a_reading := receipted(Replay(SOME_INCIDENT_ID, _a_recorder_that_fails),
                                   SOME_TOOL, _answering(SOME_SOURCE), SOME_REF_NAME)
        ) \
        .when(
            lambda: a_reading(SOME_REF)
        ) \
        .then(
            the_answer_was(SOME_SOURCE)
        )


@pytest.mark.unit
def test_a_receipt_refused_because_the_run_was_lost_stops_the_call() -> None:
    # Not a log having a bad day: another claim walks this incident now, and a
    # walk that went on would pay for answers that one is paying for too.
    the_run_lost = RunLost(DONT_CARE_REASON)

    Scenario() \
        .given(
            a_reading := receipted(Replay(SOME_INCIDENT_ID, _a_recorder_refused_for(the_run_lost)),
                                   SOME_TOOL, _answering(SOME_SOURCE), SOME_REF_NAME)
        ) \
        .when(
            attempting(lambda: a_reading(SOME_REF), even=RunLost)
        ) \
        .then(
            the_same_error_reached_the_caller(the_run_lost)
        )


@pytest.mark.unit
def test_a_recorded_call_is_answered_with_its_entrys_id() -> None:
    # What a later call names when it continues this one, so a reader can
    # rebuild the conversation from the rows alone.
    Scenario() \
        .given(
            recorded := a_recorder_that_keeps_what_it_is_given()
        ) \
        .when(
            lambda: Replay(SOME_INCIDENT_ID, recorded.take).record(
                call_type=CallType.LLM,
                target=SOME_MODEL,
                request={"dont": "care"},
                response={"dont": "care"}
            )
        ) \
        .then(
            _the_id_of_the_one_kept(recorded)
        )


@pytest.mark.unit
def test_a_call_the_recorder_refused_is_answered_with_no_id() -> None:
    # A row that was never written is one no later call may continue.
    Scenario() \
        .when(
            lambda: Replay(SOME_INCIDENT_ID, _a_recorder_that_fails).record(
                call_type=CallType.LLM,
                target=SOME_MODEL,
                request={"dont": "care"},
                response={"dont": "care"}
            )
        ) \
        .then(
            the_answer_was(None)
        )


@pytest.mark.unit
def test_a_call_that_is_not_json_is_answered_with_no_id_and_reaches_no_recorder() -> None:
    # The log holds nothing else, so the entry cannot hold it - and the receipt
    # still cannot fail the call.
    some_value_that_is_not_json: Any = object()

    Scenario() \
        .given(
            recorded := a_recorder_that_keeps_what_it_is_given()
        ) \
        .when(
            lambda: Replay(SOME_INCIDENT_ID, recorded.take).record(
                call_type=CallType.MCP,
                target=SOME_TOOL,
                request={"arguments": some_value_that_is_not_json},
                response={"dont": "care"}
            )
        ) \
        .then(
            all_of(
                the_answer_was(None),
                nothing_was_collected(recorded)
            )
        )


@pytest.mark.unit
def test_a_call_that_is_not_json_is_logged_as_a_warning(caplog: pytest.LogCaptureFixture) -> None:
    some_value_that_is_not_json: Any = object()
    dont_care_recorder = create_autospec(Recorder, instance=True)

    Scenario() \
        .when(
            lambda: Replay(SOME_INCIDENT_ID, dont_care_recorder).record(
                call_type=CallType.MCP,
                target=SOME_TOOL,
                request={"dont": "care"},
                response={"answer": some_value_that_is_not_json}
            )
        ) \
        .then(
            one_record_was_logged(caplog, "core.replay", logging.WARNING,
                                  "call could not be recorded",
                                  values={"call_type": CallType.MCP,
                                          "target": SOME_TOOL,
                                          ARGUS_INCIDENT_ID: SOME_INCIDENT_ID},
                                  failure=ValidationError)
        )


@pytest.mark.unit
def test_a_transcript_recorded_whole_is_read_as_it_was_recorded() -> None:
    Scenario() \
        .when(
            lambda: the_transcript_of({TRANSCRIPT_KEY: [SOME_EXCHANGE]}, {})
        ) \
        .then(
            the_answer_was([SOME_EXCHANGE])
        )


@pytest.mark.unit
def test_a_transcript_continuing_another_is_read_as_that_one_and_what_it_added() -> None:
    first: dict[str, JsonValue] = {TRANSCRIPT_KEY: [SOME_EXCHANGE]}
    second: dict[str, JsonValue] = {CONTINUES_KEY: SOME_ENTRY_ID, ADDED_KEY: [SOME_OTHER_EXCHANGE]}

    Scenario() \
        .when(
            lambda: the_transcript_of(second, {SOME_ENTRY_ID: first})
        ) \
        .then(
            the_answer_was([SOME_EXCHANGE, SOME_OTHER_EXCHANGE])
        )


@pytest.mark.unit
def test_a_transcript_continuing_a_continuation_is_read_back_to_where_it_began() -> None:
    first: dict[str, JsonValue] = {TRANSCRIPT_KEY: [SOME_EXCHANGE]}
    second: dict[str, JsonValue] = {CONTINUES_KEY: SOME_ENTRY_ID, ADDED_KEY: [SOME_OTHER_EXCHANGE]}
    third: dict[str, JsonValue] = {CONTINUES_KEY: SOME_OTHER_ENTRY_ID,
                                   ADDED_KEY: [A_THIRD_EXCHANGE]}

    Scenario() \
        .when(
            lambda: the_transcript_of(third, {SOME_ENTRY_ID: first,
                                              SOME_OTHER_ENTRY_ID: second})
        ) \
        .then(
            the_answer_was([SOME_EXCHANGE, SOME_OTHER_EXCHANGE, A_THIRD_EXCHANGE])
        )


@pytest.mark.unit
def test_a_transcript_continuing_an_entry_not_given_is_refused_naming_it() -> None:
    # A transcript read short would be a question nobody asked.
    continuing: dict[str, JsonValue] = {CONTINUES_KEY: SOME_ENTRY_ID,
                                        ADDED_KEY: [SOME_OTHER_EXCHANGE]}

    Scenario() \
        .when(
            attempting(lambda: the_transcript_of(continuing, {}))
        ) \
        .then(
            all_of(an_error_was_raised(ValueError),
                   the_error_mentioned(SOME_ENTRY_ID))
        )


@pytest.mark.unit
def test_a_transcript_recorded_as_anything_but_a_list_is_refused_naming_its_key() -> None:
    # Read as a list regardless, a mapping is its keys: a conversation nobody had.
    Scenario() \
        .when(
            attempting(lambda: the_transcript_of({TRANSCRIPT_KEY: SOME_EXCHANGE}, {}))
        ) \
        .then(
            all_of(an_error_was_raised(ValueError),
                   the_error_mentioned(TRANSCRIPT_KEY))
        )


@pytest.mark.unit
def test_what_a_call_added_as_anything_but_a_list_is_refused_naming_its_key() -> None:
    first: dict[str, JsonValue] = {TRANSCRIPT_KEY: [SOME_EXCHANGE]}
    second: dict[str, JsonValue] = {CONTINUES_KEY: SOME_ENTRY_ID, ADDED_KEY: SOME_OTHER_EXCHANGE}

    Scenario() \
        .when(
            attempting(lambda: the_transcript_of(second, {SOME_ENTRY_ID: first}))
        ) \
        .then(
            all_of(an_error_was_raised(ValueError),
                   the_error_mentioned(ADDED_KEY))
        )


@pytest.mark.unit
def test_a_call_continuing_anything_but_an_id_is_refused_naming_what_it_continues() -> None:
    continuing: dict[str, JsonValue] = {CONTINUES_KEY: [SOME_ENTRY_ID],
                                        ADDED_KEY: [SOME_OTHER_EXCHANGE]}

    Scenario() \
        .when(
            attempting(lambda: the_transcript_of(continuing, {}))
        ) \
        .then(
            all_of(an_error_was_raised(ValueError),
                   the_error_mentioned(SOME_ENTRY_ID))
        )


def _the_id_of_the_one_kept(recorded: Kept[ReplayEntry]) -> Assertion[str | None]:
    def assertion(answered: str | None) -> bool:
        if answered != recorded.only().id:
            raise AssertionError(f"Expected the entry's id [{recorded.only().id}], got "
                                 f"[{answered}].")

        return True

    return assertion


class _UnwritableLog:
    """A recorder that cannot write.

    Local to this file, unlike the collector: only the seam has a reason to be
    handed a recorder that fails, because only the seam promises to survive one.

    An object rather than a bare function because `Scenario.given` runs a
    callable step - handed the function itself, it would call the recorder
    instead of arranging it.
    """

    def take(self, entry: ReplayEntry) -> None:
        raise RuntimeError("the replay log is unreachable")


def _a_recorder_that_cannot_write() -> _UnwritableLog:
    return _UnwritableLog()


def _a_recorder_that_fails(dont_care_entry: ReplayEntry) -> None:
    raise RuntimeError(DONT_CARE_REASON)


def _a_recorder_refused_for(lost: RunLost) -> Recorder:
    """A recorder whose store refuses the entry because the run was taken back."""
    def recorder(dont_care_entry: ReplayEntry) -> None:
        raise lost

    return recorder


def _nothing_was_raised() -> Assertion[Any]:
    """Reached only if `record` returned, which is the whole assertion."""
    def assertion(_result: Any) -> bool:
        return True

    return assertion


def _answering[T](answer: T) -> _Call[T]:
    return _Call(answer=answer, failure=None)


def _raising(failure: Exception) -> _Call[str]:
    return _Call(answer="", failure=failure)


class _Call[T]:
    """A call answering with `answer`, or raising `failure` where there is one."""

    def __init__(self, *, answer: T, failure: Exception | None) -> None:
        self._answer = answer
        self._failure = failure

    def __call__(self, *dont_care_arguments: object, **dont_care_keywords: object) -> T:
        if self._failure is not None:
            raise self._failure

        return self._answer


def _one_receipt(receipts: Kept[ReplayEntry], *, target: str, request: dict[str, object],
                 response: dict[str, object]) -> Assertion[object]:
    """That exactly one receipt was kept: a tool call against this incident, for
    `target`, with `request` and `response`."""
    def assertion(_: object) -> bool:
        kept = receipts.only()
        wanted = (SOME_INCIDENT_ID, CallType.MCP, target, request, response)
        got = (kept.incident_id, kept.call_type, kept.target, kept.request, kept.response)
        if got != wanted:
            raise AssertionError(f"Expected the receipt {wanted}, got {got}.")

        return True

    return assertion

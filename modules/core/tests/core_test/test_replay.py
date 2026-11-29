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
take the call down with it - and the receipt kept around a tool call
(`receipted`): each call that returns leaves one row under the tier's name for
it, its arguments by the names the tier asks them by and its answer as it came
back, all as JSON, and one that raised leaves none. What a wrapped model client
actually puts in one is `llm/test_recorded_client.py`.
"""

from __future__ import annotations

import logging
from typing import Any

import pytest
from argus_testkit import (
    Assertion,
    Kept,
    Scenario,
    all_of,
    attempting,
    nothing_was_collected,
    one_record_was_logged,
    the_answer_was,
    the_same_error_reached_the_caller,
)
from core.models import CodeOutsideThePatch
from core.replay import CallType, Replay, ReplayEntry, receipted
from core.telemetry import ARGUS_INCIDENT_ID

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
    some_answer = CodeOutsideThePatch(uses=[], defined={SOME_PATH: ["average_spend"]})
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
    some_answer = [CodeOutsideThePatch(uses=[], defined={SOME_PATH: ["average_spend"]}),
                   CodeOutsideThePatch(uses=[], defined={SOME_PATH: ["spend_summary"]})]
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
    some_argument = CodeOutsideThePatch(uses=[], defined={SOME_PATH: ["average_spend"]})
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

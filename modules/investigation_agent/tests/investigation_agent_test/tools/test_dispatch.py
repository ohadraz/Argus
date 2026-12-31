"""What is true of a call whichever channel ends up serving it, and what is said of it.

Four things, and none of them is about evidence: a result answers exactly the
call it was made for, a call nothing can serve still comes back, a window that
was already read is not read twice, and a call says what the model was shown of
it, once that is settled. The first two failing leaves the model waiting on a
reply it will never recognise, which is a silence rather than an error; the
third is what keeps a model that has run out of ideas from spending the whole
budget re-reading what it has.
"""
from __future__ import annotations

import logging
from typing import Any
from unittest.mock import Mock, create_autospec

import pytest
from agent_runtime import ToolResult
from argus_testkit import (
    Assertion,
    Scenario,
    all_of,
    calling,
    one_record_was_logged,
    the_answer_was,
)
from core import parse_iso
from evidence_contract import DatedEntry, DeploymentChanges, FileRead, FileStatus, Side
from incident_events import (
    IncidentEvent,
    LogsRetrieved,
    Narrator,
    ResultWithheld,
    RetrievalRequested,
)
from investigation_agent.retrieval import DeploymentDiffFetcher, LogFetcher, MetricsFetcher
from investigation_agent.tools import DEPLOYMENT_DIFF_TOOL, LOGS_TOOL, METRICS_TOOL, Dispatcher
from investigation_contract import MinutesSinceTheOnset, RetrievalChannel

from investigation_agent_test.framework.assertions.tool_results import (
    the_result_answers,
    the_result_failed,
)
from investigation_agent_test.framework.builders.dispatcher import (
    AN_ONSET,
    a_call_to,
    a_dispatcher,
)
from investigation_agent_test.framework.builders.incident import a_steady_window
from investigation_agent_test.framework.builders.logs import a_log_reader_returning
from investigation_agent_test.framework.failures import ChannelFailed

SOME_INCIDENT_ID = "3cd00c42-6c21-4209-9d22-8f2f89455386"
SOME_ENTRY = DatedEntry(at=parse_iso("2026-08-29T22:15:00Z"),
                        text="ERROR checkout: request failed")
NOTHING_WITHHELD: list[str] = []
A_METRICS_CALL_ID = "toolu_metrics"


@pytest.mark.unit
def test_a_result_answers_the_call_it_was_made_for() -> None:
    # Without the id the result answers nothing. True of every result, which
    # is why it is tested once rather than in each channel's own file.
    some_call_id = "toolu_01ABC"

    Scenario() \
        .given(
            some_dispatcher := a_dispatcher()
        ) \
        .when(
            lambda: some_dispatcher.hold(a_call_to(METRICS_TOOL, call_id=some_call_id))
        ) \
        .then(
            the_result_answers(some_call_id)
        )


@pytest.mark.unit
def test_what_each_deployment_changed_is_kept_under_its_revision() -> None:
    # What the investigation hands the walk, which answers a candidate blaming
    # a file by the deploy whose diff names it.
    some_revision = "26f1d7e2c82ce2abff8f9b6424dc226f4f37fed2"
    some_path = "src/io_shop/purchase_ledger.py"
    some_status = FileStatus.MODIFIED
    some_changes = DeploymentChanges(
        sides=[Side(files=[FileRead(path=some_path, status=some_status)])],
        lists_every_file=True)
    some_dispatcher = a_dispatcher(reads_a_deployment=create_autospec(
        DeploymentDiffFetcher, instance=True, return_value=some_changes))

    Scenario() \
        .given(
            calling(lambda: some_dispatcher.hold(
                a_call_to(DEPLOYMENT_DIFF_TOOL, revision=some_revision))),
            calling(lambda: some_dispatcher.settle(NOTHING_WITHHELD))
        ) \
        .when(
            lambda: some_dispatcher.deployment_changes
        ) \
        .then(
            the_answer_was({some_revision: some_changes})
        )


@pytest.mark.unit
def test_a_tool_the_investigator_does_not_offer_comes_back_as_something_to_fix() -> None:
    # A model that invented a tool name has misunderstood something, and the
    # correction is cheap - but only if it is told. Silently ignoring the call
    # would leave it waiting on a result that never comes.
    a_tool_that_is_not_offered = "delete_everything"

    Scenario() \
        .given(
            some_dispatcher := a_dispatcher()
        ) \
        .when(
            lambda: some_dispatcher.hold(a_call_to(a_tool_that_is_not_offered))
        ) \
        .then(
            the_result_failed()
        )


@pytest.mark.unit
def test_a_window_that_was_already_read_is_not_read_again() -> None:
    # Serving it a second time would spend a retrieval and a turn's worth of
    # tokens to hand the model back what is already in front of it. Said out
    # loud rather than answered with the same lines, because the useful reply
    # to "read this again" is that there is nothing further there - which is a
    # reason to widen the window or to answer.
    some_window_start = "2026-08-29T21:50:00Z"
    some_window_end = "2026-08-29T22:05:00Z"
    some_fetch_logs = a_log_reader_returning()

    def the_same_window_again() -> ToolResult:
        return some_dispatcher.hold(
            a_call_to(LOGS_TOOL,
                      window_start=some_window_start,
                      window_end=some_window_end)
        )

    Scenario() \
        .given(
            some_dispatcher := a_dispatcher(reads_logs=some_fetch_logs),
            calling(the_same_window_again)
        ) \
        .when(
            the_same_window_again
        ) \
        .then(
            all_of(
                the_result_failed(),
                _the_channel_was_read_once(some_fetch_logs),
                _the_result_says_it_was_already_read()
            )
        )


@pytest.mark.unit
def test_a_call_held_says_nothing_until_it_is_settled() -> None:
    # Whether the model is shown an answer is decided after every call of the
    # turn is served, and every reader of a read's account takes it as what the
    # model saw - so until then there is no account.
    some_call_id = "toolu_held"
    published: list[IncidentEvent] = []
    some_dispatcher = _a_dispatcher_saying_into(
        published,
        reads_logs=a_log_reader_returning([SOME_ENTRY])
    )

    Scenario() \
        .when(lambda: some_dispatcher.hold(a_call_to(LOGS_TOOL, call_id=some_call_id))) \
        .then(_the_kinds_published_were(published, []))


@pytest.mark.unit
def test_a_call_settled_as_sent_is_said_and_counted_as_read() -> None:
    some_call_id = "toolu_sent"
    published: list[IncidentEvent] = []
    some_dispatcher = _a_dispatcher_saying_into(
        published,
        reads_logs=a_log_reader_returning([SOME_ENTRY])
    )

    Scenario() \
        .given(calling(lambda: some_dispatcher.hold(a_call_to(LOGS_TOOL, call_id=some_call_id)))) \
        .when(lambda: some_dispatcher.settle(NOTHING_WITHHELD)) \
        .then(all_of(
            _the_kinds_published_were(published, [RetrievalRequested, LogsRetrieved]),
            _the_channels_read_were(some_dispatcher, [RetrievalChannel.LOGS])
        ))


@pytest.mark.unit
def test_a_call_withheld_leaves_one_line_saying_so_and_nothing_read() -> None:
    # Its lines would be taken as what the model saw, and its reading would
    # refuse the model's next ask for that window as a repeat of one it never
    # saw - so neither is kept, and one line says the answer was not shown.
    some_call_id = "toolu_withheld"
    published: list[IncidentEvent] = []
    some_dispatcher = _a_dispatcher_saying_into(
        published,
        reads_logs=a_log_reader_returning([SOME_ENTRY])
    )

    Scenario() \
        .given(calling(lambda: some_dispatcher.hold(a_call_to(LOGS_TOOL, call_id=some_call_id)))) \
        .when(lambda: some_dispatcher.settle([some_call_id])) \
        .then(all_of(
            _the_kinds_published_were(published, [ResultWithheld]),
            _the_channels_read_were(some_dispatcher, [])
        ))


@pytest.mark.unit
@pytest.mark.parametrize(("withheld", "known"), [
    ([], MinutesSinceTheOnset.READ),
    ([A_METRICS_CALL_ID], MinutesSinceTheOnset.NOT_READ)
], ids=["sent", "withheld"])
def test_a_later_metrics_read_says_what_is_known_of_the_minutes_only_where_it_is_sent(
    withheld: list[str], known: MinutesSinceTheOnset
) -> None:
    # A read too large to send is in no account and can be asked for again, so nothing
    # is decided from it: the minutes stay as unread as the first read left them.
    a_minute_of_the_incident = a_steady_window()[0].model_copy(update={"bucket_id": AN_ONSET})
    some_dispatcher = a_dispatcher(
        reads_metrics=create_autospec(MetricsFetcher, instance=True,
                                      return_value=[a_minute_of_the_incident]),
        minutes_since_the_onset=MinutesSinceTheOnset.NOT_READ
    )

    Scenario() \
        .given(
            calling(lambda: some_dispatcher.hold(
                a_call_to(METRICS_TOOL, call_id=A_METRICS_CALL_ID))),
            calling(lambda: some_dispatcher.settle(withheld))
        ) \
        .when(
            lambda: some_dispatcher.minutes_since_the_onset
        ) \
        .then(
            the_answer_was(known)
        )


@pytest.mark.unit
def test_a_channel_that_would_not_answer_is_logged_as_a_warning(
    caplog: pytest.LogCaptureFixture
) -> None:
    # The gap is on the timeline already. This is the line that says it to
    # whoever is looking after the read tier, which is where it gets repaired.
    Scenario() \
        .given(
            some_dispatcher := a_dispatcher(reads_logs=create_autospec(
                LogFetcher, instance=True,
                side_effect=ChannelFailed("MCP tool call [get_logs] failed: timed out")
            ))
        ) \
        .when(
            lambda: some_dispatcher.hold(a_call_to(LOGS_TOOL))
        ) \
        .then(
            one_record_was_logged(caplog, "investigation_agent.tools.dispatch", logging.WARNING,
                                  "channel did not answer",
                                  values={"what_was_asked": "the service's log lines"},
                                  failure=ChannelFailed)
        )


@pytest.mark.unit
def test_a_tool_the_investigator_does_not_offer_is_logged_as_a_warning(
    caplog: pytest.LogCaptureFixture
) -> None:
    # Corrected on the model's next turn, and so invisible on the timeline -
    # which is why a tool list the model keeps misreading would go unnoticed.
    a_tool_that_is_not_offered = "delete_everything"

    Scenario() \
        .given(
            some_dispatcher := a_dispatcher()
        ) \
        .when(
            lambda: some_dispatcher.hold(a_call_to(a_tool_that_is_not_offered))
        ) \
        .then(
            one_record_was_logged(caplog, "investigation_agent.tools.dispatch", logging.WARNING,
                                  "unknown tool called",
                                  values={"tool": a_tool_that_is_not_offered})
        )


def _the_channel_was_read_once(reader: Mock) -> Assertion[ToolResult]:
    """The second ask cost nothing: the first read is the only one."""
    def assertion(dont_care_result: ToolResult) -> bool:
        if reader.call_count != 1:
            raise AssertionError(
                f"Expected the window to have been read once, and it was read "
                f"{reader.call_count} time(s)."
            )

        return True

    return assertion


def _the_result_says_it_was_already_read() -> Assertion[ToolResult]:
    """A refusal the model cannot act on is a turn wasted."""
    def assertion(result: ToolResult) -> bool:
        if "already read" not in result.content.lower():
            raise AssertionError(
                f"Expected the result to say the window was already read, "
                f"got [{result.content}]."
            )

        return True

    return assertion


def _the_kinds_published_were(published: list[IncidentEvent],
                              kinds: list[type[IncidentEvent]]) -> Assertion[Any]:
    """What the dispatcher said, by kind and in order."""
    def assertion(_result: Any) -> bool:
        said = [type(event) for event in published]

        if said != kinds:
            raise AssertionError(
                f"Expected {[kind.__name__ for kind in kinds]} said, got "
                f"{[kind.__name__ for kind in said]}."
            )

        return True

    return assertion


def _the_channels_read_were(dispatcher: Dispatcher,
                            channels: list[RetrievalChannel]) -> Assertion[Any]:
    """Which channels the dispatcher counts as read - what a repeat is refused
    against, and what a later round is told was read."""
    def assertion(_result: Any) -> bool:
        read = [reading.channel for reading in dispatcher.readings]

        if read != channels:
            raise AssertionError(f"Expected {channels} read, got {read}.")

        return True

    return assertion


def _a_dispatcher_saying_into(published: list[IncidentEvent], reads_logs: Any) -> Dispatcher:
    """A dispatcher whose account of what it read reaches `published`."""
    return a_dispatcher(reads_logs=reads_logs,
                        narrator=Narrator(SOME_INCIDENT_ID, published.append))

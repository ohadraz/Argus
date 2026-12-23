"""What is true of a call whichever channel ends up serving it, and what it leaves behind.

Four things, and none of them is about evidence: a result answers exactly the
call it was made for, a call nothing can serve still comes back, a window that
was already read is not read twice, and a retrieval that was served is written
down. The first two failing leaves the model waiting on a reply it will never
recognise, which is a silence rather than an error; the third is what keeps a
model that has run out of ideas from spending the whole budget re-reading what
it has.

The recording is here rather than in each channel because the dispatcher is the
one place every call passes through: three channels each keeping their own
receipt would be three chances to forget, and a fourth added later would arrive
silent. Only a call that was actually served is written down - a tool name that
is no channel, a window that ends before it starts, a window already read, none
of those reached a server, so a row for them would be a receipt for a call
nobody made, and an eval counting retrievals would count Argus talking to
itself.
"""
from __future__ import annotations

import logging
from typing import Any
from unittest.mock import Mock, create_autospec

import pytest
from agent_runtime import ToolResult
from argus_testkit import (
    Assertion,
    Kept,
    Scenario,
    all_of,
    calling,
    one_record_was_logged,
    the_answer_was,
)
from core.replay import CallType, Replay, ReplayEntry
from evidence_contract import DeploymentChanges, FileRead, Side
from incident_events import (
    IncidentEvent,
    LogsRetrieved,
    Narrator,
    ResultWithheld,
    RetrievalRequested,
    nobody,
)
from investigation_agent.retrieval import (
    ChangeFetcher,
    DependencyFetcher,
    DeploymentDiffFetcher,
    LogFetcher,
    MetricsFetcher,
    RolloutFetcher,
)
from investigation_agent.tools import DEPLOYMENT_DIFF_TOOL, LOGS_TOOL, METRICS_TOOL, Dispatcher
from investigation_contract import RetrievalChannel

from investigation_agent_test.framework.assertions.tool_results import (
    the_result_answers,
    the_result_failed,
)
from investigation_agent_test.framework.builders.configuration import (
    some_evidence_windows,
    some_investigation_settings,
)
from investigation_agent_test.framework.builders.dispatcher import (
    A_SERVICE,
    AN_ALERT_TIME,
    AN_ONSET,
    a_call_to,
    a_dispatcher,
)
from investigation_agent_test.framework.failures import ChannelFailed
from investigation_agent_test.framework.recording import a_recorder_that_keeps_what_it_is_given

SOME_INCIDENT_ID = "3cd00c42-6c21-4209-9d22-8f2f89455386"
SOME_LINE = "2026-08-29T22:15:00Z ERROR checkout: request failed"
NOTHING_WITHHELD: list[str] = []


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
    some_status = "modified"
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
    some_fetch_logs = create_autospec(LogFetcher, instance=True, return_value=[])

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
def test_a_retrieval_that_was_served_is_written_down() -> None:
    # Everything needed to stand in for the call: which channel answered, the
    # window it was asked about, and what came back. An entry missing the last
    # of those satisfies a count and replays nothing.
    some_line = "2026-08-29T22:15:00Z ERROR checkout: request failed"
    some_window_start = "2026-08-29T21:50:00Z"
    some_window_end = "2026-08-29T22:05:00Z"

    Scenario() \
        .given(
            recorded := a_recorder_that_keeps_what_it_is_given()
        ) \
        .when(
            lambda: _a_dispatcher_recording_to(
                recorded,
                reads_logs=create_autospec(
                    LogFetcher, instance=True, return_value=[some_line]
                )
            ).hold(
                a_call_to(LOGS_TOOL,
                          window_start=some_window_start,
                          window_end=some_window_end)
            )
        ) \
        .then(
            all_of(
                _the_entry_was_recorded_for(recorded, SOME_INCIDENT_ID),
                _the_entry_was_a_call_to(recorded, LOGS_TOOL),
                _the_entry_asked_about(recorded, some_window_start, some_window_end),
                _the_entry_carries(recorded, some_line)
            )
        )


@pytest.mark.unit
def test_a_call_nothing_could_serve_is_not_written_down() -> None:
    # Nothing left the process, so there is nothing to keep a receipt for. A row
    # here would make a model's typo look like a retrieval that happened, and
    # the count of what an investigation read is exactly what an eval reads this
    # table for.
    a_tool_that_is_not_offered = "delete_everything"

    Scenario() \
        .given(
            recorded := a_recorder_that_keeps_what_it_is_given()
        ) \
        .when(
            lambda: _a_dispatcher_recording_to(recorded).hold(
                a_call_to(a_tool_that_is_not_offered)
            )
        ) \
        .then(
            _nothing_was_recorded(recorded)
        )


@pytest.mark.unit
def test_a_window_asked_for_twice_is_written_down_once() -> None:
    # The refusal is not a retrieval. The second call is answered from what the
    # dispatcher already knows, without reaching the read tier at all, and a
    # second row would report a read that never happened - against precisely the
    # model behaviour this refusal exists to stop.
    dont_care_window_start = "2026-08-29T21:50:00Z"
    dont_care_window_end = "2026-08-29T22:05:00Z"
    some_dispatcher = _a_dispatcher_recording_to(
        recorded := a_recorder_that_keeps_what_it_is_given()
    )

    def the_same_window_again() -> ToolResult:
        return some_dispatcher.hold(
            a_call_to(LOGS_TOOL,
                      window_start=dont_care_window_start,
                      window_end=dont_care_window_end)
        )

    Scenario() \
        .given(
            calling(the_same_window_again)
        ) \
        .when(
            the_same_window_again
        ) \
        .then(
            _exactly_one_entry_was_recorded(recorded)
        )


@pytest.mark.unit
def test_a_call_held_says_nothing_until_it_is_settled_and_is_written_down_at_once() -> None:
    # Whether the model is shown an answer is decided after every call of the
    # turn is served, and every reader of a read's account takes it as what the
    # model saw - so until then there is no account. The receipt is another
    # matter: it records a call Argus made, and this one has been made.
    some_call_id = "toolu_held"
    published: list[IncidentEvent] = []
    some_dispatcher = _a_dispatcher_recording_to(
        recorded := a_recorder_that_keeps_what_it_is_given(),
        reads_logs=create_autospec(LogFetcher, instance=True, return_value=[SOME_LINE]),
        published=published
    )

    Scenario() \
        .given(recorded) \
        .when(lambda: some_dispatcher.hold(a_call_to(LOGS_TOOL, call_id=some_call_id))) \
        .then(all_of(
            _exactly_one_entry_was_recorded(recorded),
            _the_kinds_published_were(published, [])
        ))


@pytest.mark.unit
def test_a_call_settled_as_sent_is_said_and_written_down_as_read() -> None:
    some_call_id = "toolu_sent"
    published: list[IncidentEvent] = []
    some_dispatcher = _a_dispatcher_recording_to(
        recorded := a_recorder_that_keeps_what_it_is_given(),
        reads_logs=create_autospec(LogFetcher, instance=True, return_value=[SOME_LINE]),
        published=published
    )

    Scenario() \
        .given(calling(lambda: some_dispatcher.hold(a_call_to(LOGS_TOOL, call_id=some_call_id)))) \
        .when(lambda: some_dispatcher.settle(NOTHING_WITHHELD)) \
        .then(all_of(
            _exactly_one_entry_was_recorded(recorded),
            _the_kinds_published_were(published, [RetrievalRequested, LogsRetrieved]),
            _the_channels_read_were(some_dispatcher, [RetrievalChannel.LOGS])
        ))


@pytest.mark.unit
def test_a_call_withheld_leaves_one_line_saying_so_and_nothing_read() -> None:
    # Its lines would be taken as what the model saw, and its reading would
    # refuse the model's next ask for that window as a repeat of one it never
    # saw - so neither is kept, and one line says the answer was not shown. Its
    # receipt stays: the call was made, whatever the model was shown of it.
    some_call_id = "toolu_withheld"
    published: list[IncidentEvent] = []
    some_dispatcher = _a_dispatcher_recording_to(
        recorded := a_recorder_that_keeps_what_it_is_given(),
        reads_logs=create_autospec(LogFetcher, instance=True, return_value=[SOME_LINE]),
        published=published
    )

    Scenario() \
        .given(calling(lambda: some_dispatcher.hold(a_call_to(LOGS_TOOL, call_id=some_call_id)))) \
        .when(lambda: some_dispatcher.settle([some_call_id])) \
        .then(all_of(
            _exactly_one_entry_was_recorded(recorded),
            _the_kinds_published_were(published, [ResultWithheld]),
            _the_channels_read_were(some_dispatcher, [])
        ))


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


def _a_dispatcher_recording_to(recorded: Kept[ReplayEntry],
                               reads_logs: Any = None,
                               published: list[IncidentEvent] | None = None) -> Dispatcher:
    """A dispatcher whose retrievals reach this test's recorder, and whose
    account reaches `published` where a test keeps one.

    Built here rather than through the shared builder because the recorder is
    what these tests are about; every other channel answers with nothing, so a
    test that meant to read logs cannot pass on somebody else's evidence.
    """
    return Dispatcher(
        service=A_SERVICE,
        onset=AN_ONSET,
        alert_time=AN_ALERT_TIME,
        settings=some_investigation_settings(),
        windows=some_evidence_windows(),
        fetch_metrics=create_autospec(MetricsFetcher, instance=True, return_value=[]),
        fetch_logs=reads_logs or create_autospec(
            LogFetcher, instance=True, return_value=[]
        ),
        fetch_change_events=create_autospec(
            ChangeFetcher, instance=True, return_value=[]
        ),
        fetch_dependencies=create_autospec(
            DependencyFetcher, instance=True, return_value=[]
        ),
        fetch_what_a_deployment_changed=create_autospec(
            DeploymentDiffFetcher, instance=True, return_value=[]
        ),
        fetch_rollout=create_autospec(RolloutFetcher, instance=True, return_value=[]),
        narrator=Narrator(SOME_INCIDENT_ID,
                          published.append if published is not None else nobody),
        replay=Replay(SOME_INCIDENT_ID, recorded.take)
    )


def _the_entry_was_recorded_for(recorded: Kept[ReplayEntry],
                                incident_id: str) -> Assertion[Any]:
    def assertion(_result: Any) -> bool:
        entry = recorded.only()

        if entry.incident_id != incident_id:
            raise AssertionError(
                f"Expected the entry recorded for [{incident_id}], got [{entry.incident_id}]."
            )

        return True

    return assertion


def _the_entry_was_a_call_to(recorded: Kept[ReplayEntry], target: str) -> Assertion[Any]:
    """Which channel answered, and that it is filed as a tool call.

    The type as well as the target, because the two failures are different: a
    retrieval filed as a model call inflates what a run is thought to have spent
    on the model, where a wrong target loses which channel was read at all.
    """
    def assertion(_result: Any) -> bool:
        entry = recorded.only()

        if entry.call_type is not CallType.MCP:
            raise AssertionError(
                f"Expected a [{CallType.MCP}] entry, got [{entry.call_type}]."
            )

        if entry.target != target:
            raise AssertionError(f"Expected a call to [{target}], got [{entry.target}].")

        return True

    return assertion


def _the_entry_asked_about(recorded: Kept[ReplayEntry],
                           window_start: str,
                           window_end: str) -> Assertion[Any]:
    """The window that was actually read, not merely the arguments sent.

    They differ whenever a default was supplied or a clamp applied, and the one
    worth keeping is the window the read tier was given - an entry naming the
    other stands in for a call that was never made.
    """
    def assertion(_result: Any) -> bool:
        asked = recorded.only().request
        actual = (asked.get("window_start"), asked.get("window_end"))

        if actual != (window_start, window_end):
            raise AssertionError(
                f"Expected the entry to ask about [{window_start}] to [{window_end}], "
                f"got {actual}."
            )

        return True

    return assertion


def _the_entry_carries(recorded: Kept[ReplayEntry], said: str) -> Assertion[Any]:
    def assertion(_result: Any) -> bool:
        answered = recorded.only().response

        if said not in str(answered):
            raise AssertionError(f"Expected the entry to carry [{said}], got {answered}.")

        return True

    return assertion


def _nothing_was_recorded(recorded: Kept[ReplayEntry]) -> Assertion[Any]:
    def assertion(_result: Any) -> bool:
        if recorded.taken:
            raise AssertionError(f"Expected nothing recorded, got {recorded.taken}.")

        return True

    return assertion


def _exactly_one_entry_was_recorded(recorded: Kept[ReplayEntry]) -> Assertion[Any]:
    def assertion(_result: Any) -> bool:
        if len(recorded.taken) != 1:
            raise AssertionError(
                f"Expected exactly one entry recorded, got {len(recorded.taken)}."
            )

        return True

    return assertion

"""What is said of the incident's own course, as its lines read.

Asked through `build_narration`: what a context answers is not yet a line. The
minute, the address, the aside and what a read rules out are laid beside it
elsewhere, and are the subjects of `test_laying_out` and `test_ruling_out`.
"""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from argus_testkit import Scenario, all_of
from conversation_contract import Report, ReportChannel
from core import new_id
from core.models import IncidentStatus
from incident_events import AlertAcknowledged, NobodyHasStarted, StatusChanged, StepRunAgain
from narration.narrating import build_narration

from narration_test.framework.assertions import (
    the_lines_are_credited_to,
    the_only_line_does_not_say,
    the_only_line_marks,
    the_only_line_mentions,
    the_only_line_reads,
    the_only_line_says,
)
from narration_test.framework.builders import an_alert
from narration_test.framework.values import (
    ARGUS,
    SOME_ALERT_NAME,
    SOME_PERSON,
    SOME_SERVICE,
    THE_CHAT_PLATFORM,
)

# The on-call platform's name, as its adapter gives it.
THE_ON_CALL_PLATFORM = "PagerDuty"


@pytest.mark.unit
def test_the_alert_line_names_the_alert_first() -> None:
    # The first line in the channel, read in a busy one: what fired and where
    # comes first, in the alert's own name, rather than behind "Received the
    # alert".
    some_event = AlertAcknowledged(incident_id=new_id(), alert=an_alert())

    Scenario() \
        .given(some_event) \
        .when(lambda: build_narration([some_event])) \
        .then(the_only_line_mentions(f"Received {SOME_ALERT_NAME} on {SOME_SERVICE}"))


@pytest.mark.unit
def test_the_move_to_mitigating_names_no_candidate() -> None:
    # Made once a round, as the walk first reaches for a candidate, and not
    # again as it passes over one it has no action for - so the leading
    # candidate it used to name was, as often as not, one nobody acted on.
    a_move_to_mitigating = StatusChanged(incident_id=new_id(),
                                         to_status=IncidentStatus.MITIGATING)

    Scenario() \
        .given(a_move_to_mitigating) \
        .when(lambda: build_narration([a_move_to_mitigating])) \
        .then(
            the_only_line_reads("Moved the incident to MITIGATING to act on a candidate")
        )


@pytest.mark.unit
def test_a_status_change_marks_the_status_it_moved_to() -> None:
    # The word a reader scanning from across a room finds first. Split into
    # three plain strings rather than marked up here: a view that returned HTML
    # would be a view that could inject it.
    some_move = StatusChanged(incident_id=new_id(), to_status=IncidentStatus.MITIGATING)

    Scenario() \
        .given(some_move) \
        .when(lambda: build_narration([some_move])) \
        .then(the_only_line_marks(str(IncidentStatus.MITIGATING).upper()))


@pytest.mark.unit
@pytest.mark.parametrize("ending", [IncidentStatus.RESOLVED, IncidentStatus.WITHDRAWN])
def test_a_status_change_a_person_reported_is_said_in_their_name(ending: IncidentStatus) -> None:
    # The one move Argus did not make. Credited to Argus, the account would
    # say Argus decided the incident was over - and the person, the door they
    # came through and what they added are the whole of what a reader of this
    # line is owed.
    some_note = "rolled the flag back by hand"
    some_report = StatusChanged(
        incident_id=new_id(),
        to_status=ending,
        reported=Report(by=SOME_PERSON, channel=ReportChannel.ARGUS_UI, note=some_note)
    )

    Scenario() \
        .given(some_report) \
        .when(lambda: build_narration([some_report])) \
        .then(all_of(
            the_lines_are_credited_to([SOME_PERSON]),
            the_only_line_marks(str(ending).upper()),
            the_only_line_says("the Argus UI", some_note)
        ))


@pytest.mark.unit
def test_a_resolution_from_the_paging_tool_names_that_tool() -> None:
    # Whoever reads the account and wants a word with the resolver goes to the
    # tool they resolved it in - so the line names that tool, as the place it
    # happened.
    some_report = StatusChanged(
        incident_id=new_id(),
        to_status=IncidentStatus.RESOLVED,
        reported=Report(by=SOME_PERSON, channel=ReportChannel.ON_CALL_PLATFORM,
                        platform=THE_ON_CALL_PLATFORM)
    )

    Scenario() \
        .given(some_report) \
        .when(lambda: build_narration([some_report])) \
        .then(the_only_line_says("from PagerDuty"))


@pytest.mark.unit
def test_a_resolution_from_the_slack_thread_names_slack() -> None:
    # The thread is where the person said it, and where a reader goes to ask
    # them what they meant.
    some_report = StatusChanged(
        incident_id=new_id(),
        to_status=IncidentStatus.RESOLVED,
        reported=Report(by=SOME_PERSON, channel=ReportChannel.CHAT_PLATFORM,
                        platform=THE_CHAT_PLATFORM)
    )

    Scenario() \
        .given(some_report) \
        .when(lambda: build_narration([some_report])) \
        .then(the_only_line_says("from Slack"))


@pytest.mark.unit
def test_a_report_without_a_note_says_nothing_in_its_place() -> None:
    # Most people press the button and type nothing. A line that printed the
    # absence, or left a dash hanging where the note would go, would read as
    # something lost.
    some_report = StatusChanged(
        incident_id=new_id(),
        to_status=IncidentStatus.RESOLVED,
        reported=Report(by=SOME_PERSON, channel=ReportChannel.ARGUS_UI)
    )

    Scenario() \
        .given(some_report) \
        .when(lambda: build_narration([some_report])) \
        .then(the_only_line_does_not_say("None", " - "))


@pytest.mark.unit
def test_a_step_run_again_says_which_step_and_that_only_what_is_said_again_replaces() -> None:
    # For whoever already heard the interrupted step: a channel carried its
    # lines, and some of the lines after this one say the same again. The step
    # as the walk names it, in words rather than as an identifier.
    # The facts a reader is given, rather than the prose around them: which
    # step, that it was interrupted, and that what is said again replaces what
    # was said - what is not, a change made or a look taken, stands.
    the_step_as_the_walk_names_it = "mitigation_proposal"
    the_step_in_words = "mitigation proposal"
    that_it_was_interrupted = "interrupted"
    that_what_is_said_again_replaces = "anything said again below replaces"
    that_it_starts_over = "from its start"

    a_step_run_again = StepRunAgain(incident_id=new_id(), step=the_step_as_the_walk_names_it)

    Scenario() \
        .given(a_step_run_again) \
        .when(lambda: build_narration([a_step_run_again])) \
        .then(all_of(
            the_only_line_marks(the_step_in_words),
            the_only_line_says(that_it_was_interrupted, that_what_is_said_again_replaces),
            the_only_line_does_not_say(that_it_starts_over),
            the_lines_are_credited_to([ARGUS])))


@pytest.mark.unit
def test_an_incident_nobody_has_started_on_is_said_with_how_long_it_has_waited() -> None:
    the_moment_it_got_in_line = datetime(2026, 8, 30, 10, 14, tzinfo=UTC)
    nobody_has_started = NobodyHasStarted(incident_id=new_id(), since=the_moment_it_got_in_line)

    Scenario() \
        .given(nobody_has_started) \
        .when(lambda: build_narration([nobody_has_started])) \
        .then(all_of(
            the_only_line_marks("Nobody has started"),
            the_only_line_says("waited for a worker since 10:14"),
            the_lines_are_credited_to([ARGUS])))

"""What is said of the incident's own course, as its lines read.

Asked through `build_narration`: what a context answers is not yet a line. The
minute, the address, the aside and what a read rules out are laid beside it
elsewhere, and are the subjects of `test_laying_out` and `test_ruling_out`.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import pytest
from argus_testkit import Scenario, all_of
from conversation_contract import Report, ReportChannel
from core import new_id
from core.models import IncidentStatus
from core.stored import NOT_RECORDED, NotRecorded
from incident_events import (
    AlertAcknowledged,
    AlertJoined,
    JoinedAlertOutcome,
    JoinedAlertSettled,
    NobodyHasStarted,
    StatusChanged,
    StepRunAgain,
)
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

SOME_RULE = "some-rule"
SOME_REASON = "the alerting platform did not answer"
THE_INCIDENT_THAT_GOES_ON = "0193a5c2-7e11-7b6e-9f0a-3f2d1c4b5a69"
# As a sentence names an incident: its first characters.
SAID_SHORT = THE_INCIDENT_THAT_GOES_ON[:8]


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
def test_an_alert_of_another_rule_is_said_to_be_part_of_the_incident() -> None:
    # Its page went off and opened nothing: this is where a person finds out why.
    some_event = AlertJoined(incident_id=new_id(), alert=an_alert())

    Scenario() \
        .given(some_event) \
        .when(lambda: build_narration([some_event])) \
        .then(all_of(
            the_only_line_says(SOME_SERVICE, "another rule", "part of this incident"),
            the_only_line_marks(SOME_ALERT_NAME)
        ))


@pytest.mark.unit
@pytest.mark.parametrize(("became", "said"), [
    ({"became": JoinedAlertOutcome.STOPPED}, ("stopped firing",)),
    ({"became": JoinedAlertOutcome.STILL_FIRING, "taken_up_by": THE_INCIDENT_THAT_GOES_ON},
     ("still fires", SAID_SHORT)),
    ({"became": JoinedAlertOutcome.COULD_NOT_BE_ASKED, "because": SOME_REASON,
      "taken_up_by": THE_INCIDENT_THAT_GOES_ON},
     ("could not be asked", SOME_REASON, SAID_SHORT)),
    ({"became": JoinedAlertOutcome.FIRED_SINCE_IT_WAS_ASKED,
      "taken_up_by": THE_INCIDENT_THAT_GOES_ON},
     ("as this incident was being closed", SAID_SHORT)),
    ({"became": JoinedAlertOutcome.LEFT_WITH_THE_PERSON},
     ("whoever has this incident in hand",))
], ids=lambda value: str(value["became"]) if isinstance(value, dict) else "")
def test_what_became_of_a_joined_alert_says_who_goes_on_with_it_if_anybody(
        became: dict[str, Any], said: tuple[str, ...]) -> None:
    settled = JoinedAlertSettled(incident_id=new_id(), rule=SOME_RULE,
                                 alert_name=SOME_ALERT_NAME, **became)

    Scenario() \
        .given(settled) \
        .when(lambda: build_narration([settled])) \
        .then(all_of(
            the_only_line_says(*said),
            the_only_line_marks(SOME_ALERT_NAME)
        ))


@pytest.mark.unit
def test_a_joined_alert_nobody_could_read_is_said_by_its_rule_and_not_to_be_followed_up(
) -> None:
    settled = JoinedAlertSettled(incident_id=new_id(), rule=SOME_RULE, alert_name=None,
                                 became=JoinedAlertOutcome.COULD_NOT_BE_READ,
                                 because=SOME_REASON)

    Scenario() \
        .given(settled) \
        .when(lambda: build_narration([settled])) \
        .then(the_only_line_says(SOME_RULE, "not followed up", SOME_REASON))


@pytest.mark.unit
@pytest.mark.parametrize("nobody", [None, NOT_RECORDED], ids=["nobody", "not-recorded"])
def test_the_move_to_mitigating_names_no_candidate(nobody: NotRecorded | None) -> None:
    # Made once a round, as the walk first reaches for a candidate, and not
    # again as it passes over one it has no action for - so the leading
    # candidate it used to name was, as often as not, one nobody acted on. A move
    # nobody recorded a reporter of is told as Argus's own.
    a_move_to_mitigating = StatusChanged(incident_id=new_id(),
                                         to_status=IncidentStatus.MITIGATING,
                                         reported=nobody)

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
    some_move = StatusChanged(incident_id=new_id(), to_status=IncidentStatus.MITIGATING,
                              reported=None)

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

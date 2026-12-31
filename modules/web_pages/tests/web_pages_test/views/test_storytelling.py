"""One incident's whole account of itself, arranged for one screen.

The evidence is gathered here rather than left under the retrievals that
returned it, because an investigation that widens reads the same minutes
several times - and a reader scanning for the minute the errors started should
find one table with that minute in it, not the fourth of six fragments that
each contain a copy.

So most of these are about identity: what counts as the same minute, the same
line, the same change. A bucket is its minute and a log line is its text, kept
as often as any one read holds it; a change - a flag's move among them - is
what was changed, which way and at which instant, because the flag that moved
twice - tried and then put back - is exactly the one whose second move a reader
must not lose.

The rest are about the header: how long the incident has been running, when its
last step was, and the version the page polls against. That version has to
change when the content does and not otherwise, or the page either never updates
or updates constantly.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime, timedelta

import pytest
from argus_testkit import Assertion, Scenario, all_of, the_answer_was
from conversation_contract import Meaning
from core import new_id, parse_iso, to_iso
from core.models import Alert, IncidentStatus, Reference
from core.stored import NOT_RECORDED
from evidence_contract import (
    AudienceChange,
    ChangeEvent,
    ChangeKind,
    DatedEntry,
    FlagChange,
    MetricBucket,
    RecordedFlagChange,
    RevisionPages,
    RevisionSource,
    as_a_change,
)
from fix_contract import FixOutcome, OpenedPullRequest
from incident_events import (
    ActionTaken,
    AlertAcknowledged,
    ChangesRetrieved,
    FixAttempted,
    FlagChangesRetrieved,
    IncidentEvent,
    LogsRetrieved,
    MessageUnderstood,
    MetricsRetrieved,
    OnsetDetected,
    PersonWrote,
    PostmortemWritten,
    RecoveryChecked,
    StatusChanged,
)
from incident_record import Incident
from mitigation_contract import REVERT_FEATURE_FLAG
from narration import NOT_READ_YET
from postmortem_rendering import Role, Run
from web_pages.views.storytelling import LiveIncident, Story, build_live_incident, build_story
from wording import short_form

_OPENED_AT = datetime(2026, 8, 30, 10, 15, tzinfo=UTC)

SOME_MINUTE = "2026-08-30T10:14:00Z"
# The minute before SOME_MINUTE, for a reading or a change that came first.
AN_EARLIER_MINUTE = to_iso(datetime.fromisoformat(SOME_MINUTE) - timedelta(minutes=1))
# The earlier minute as a moment, for a line read at some moment after it.
AN_EARLIER_MOMENT = datetime.fromisoformat(AN_EARLIER_MINUTE)
# A read of it a little later the same day, and one a day on.
A_READ_THE_SAME_DAY = AN_EARLIER_MOMENT + timedelta(minutes=2)
A_READ_A_DAY_ON = AN_EARLIER_MOMENT + timedelta(days=1)
# The minute after SOME_MINUTE, for a change made after one made then.
A_LATER_MINUTE = to_iso(datetime.fromisoformat(SOME_MINUTE) + timedelta(minutes=1))
SOME_FLAG = "some-ramped-flag"
SOME_REVISION = "26f1d7e2c82ce2abff8f9b6424dc226f4f37fed2"
# As the page says it: short, the one revision the incident read.
SOME_REVISION_SAID_SHORT = short_form(SOME_REVISION, frozenset({SOME_REVISION}))
SOME_REPOSITORY_NAME = "acme/shop"
SOME_REPOSITORY = f"https://github.invalid/{SOME_REPOSITORY_NAME}"
SOME_PULL_REQUEST_NUMBER = 7
SOME_PULL_REQUEST = f"{SOME_REPOSITORY}/pull/{SOME_PULL_REQUEST_NUMBER}"
DONT_CARE_BRANCH = "argus/fix-abc"
SOME_SERVICE = "io-shop"
SOME_FAILURE = "account page request failed"
SOME_PAGE_SERVED = "account page rendered"

SOME_ERROR_RATE = 0.5
DONT_CARE_ERROR_RATE = 0.5
DONT_CARE_STARTED_AT = 1_756_000_000.0
SOME_PROCESS_STARTED_AT = 1_756_000_000.0
# Its replacement, begun a minute and a half on: any later moment would do.
A_REPLACEMENT_STARTED_AT = SOME_PROCESS_STARTED_AT + 90

# The rest of an alert, a minute, a change and a fix that no test here reads.
DONT_CARE_SERVICE = "dont-care-service"
DONT_CARE_ALERT_NAME = "DontCareAlert"
DONT_CARE_P50_MS = 120
DONT_CARE_P95_MS = 240
DONT_CARE_P99_MS = 420
DONT_CARE_REQUEST_VOLUME = 200
DONT_CARE_MEMORY_USED_BYTES = 440 * 1024**2
DONT_CARE_CPU_USED = 0.77
DONT_CARE_CPU_CAPACITY = 3.0
DONT_CARE_SUMMARY = "dont care"
DONT_CARE_DETAIL = "dont care"
DONT_CARE_MESSAGE = Reference(source="dont-care", kind="dont-care", value="dont-care")
DONT_CARE_PERSON_ID = "dont-care-person-id"
DONT_CARE_WORDS = "dont care what they wrote"
DONT_CARE_WHETHER_AT_WORK = False


@pytest.mark.unit
def test_a_running_incident_counts_the_time_since_it_opened() -> None:
    # The header's whole job while an incident runs: how long has this been
    # going on.
    some_time_running = timedelta(minutes=1)
    a_moment_later = _OPENED_AT + some_time_running

    Scenario() \
        .given(a_running_incident := _an_incident(IncidentStatus.INVESTIGATING)) \
        .when(lambda: build_live_incident(
            a_running_incident, _a_stream_with_nothing_published(), now=lambda: a_moment_later,
            still_at_work=DONT_CARE_WHETHER_AT_WORK
        )) \
        .then(_it_has_been_running_for(int(some_time_running.total_seconds())))


@pytest.mark.unit
def test_a_finished_incident_stops_counting_at_the_moment_it_finished() -> None:
    # An elapsed time that kept climbing after the incident ended would report
    # the age of the record rather than the length of the incident.
    some_time_it_lasted = timedelta(minutes=2)
    some_while_after_it_ended = timedelta(hours=3)
    it_ended_at = _OPENED_AT + some_time_it_lasted
    long_afterwards = it_ended_at + some_while_after_it_ended

    Scenario() \
        .given(
            a_finished_incident := _an_incident(IncidentStatus.RESOLVED, ended_at=it_ended_at)
        ) \
        .when(lambda: build_live_incident(
            a_finished_incident, _a_stream_with_nothing_published(), now=lambda: long_afterwards,
            still_at_work=DONT_CARE_WHETHER_AT_WORK
        )) \
        .then(_it_has_been_running_for(int(some_time_it_lasted.total_seconds())))


@pytest.mark.unit
def test_the_last_step_is_the_last_thing_the_walk_did() -> None:
    # What the page counts from to say a run has gone quiet.
    the_walk_s_last_step = _OPENED_AT + timedelta(minutes=2)

    Scenario() \
        .given(
            a_walk_of_two_steps := list[IncidentEvent]([
                _a_step_at(_OPENED_AT),
                _a_step_at(the_walk_s_last_step)
            ])
        ) \
        .when(lambda: build_story(a_walk_of_two_steps)) \
        .then(_the_last_step_was_at(the_walk_s_last_step))


@pytest.mark.unit
def test_receiving_the_alert_is_the_first_step() -> None:
    # A worker that was down from the start records nothing at all, and the
    # alert being received is then the one thing there is to count from.
    Scenario() \
        .given(
            an_alert_nobody_took_up := list[IncidentEvent]([
                AlertAcknowledged(incident_id=new_id(), at=_OPENED_AT, alert=_an_alert())
            ])
        ) \
        .when(lambda: build_story(an_alert_nobody_took_up)) \
        .then(_the_last_step_was_at(_OPENED_AT))


@pytest.mark.unit
def test_a_step_recorded_late_does_not_set_the_count_back() -> None:
    # A walk taken up again records the change it had made at the moment it
    # made it, after steps that came later.
    the_latest_step = _OPENED_AT + timedelta(minutes=2)

    Scenario() \
        .given(
            a_walk_taken_up_again := list[IncidentEvent]([
                _a_step_at(the_latest_step),
                _a_step_at(the_latest_step - timedelta(minutes=1))
            ])
        ) \
        .when(lambda: build_story(a_walk_taken_up_again)) \
        .then(_the_last_step_was_at(the_latest_step))


@pytest.mark.unit
def test_a_person_writing_is_no_step_of_the_walk() -> None:
    # People go on writing in the thread while the worker is down. Counted, a
    # message would have the page say Argus has just done something.
    the_walk_s_last_step = _OPENED_AT + timedelta(minutes=2)
    some_time_later = the_walk_s_last_step + timedelta(minutes=3)

    Scenario() \
        .given(
            a_walk_somebody_wrote_after := list[IncidentEvent]([
                _a_step_at(the_walk_s_last_step),
                _a_person_writing_at(some_time_later)
            ])
        ) \
        .when(lambda: build_story(a_walk_somebody_wrote_after)) \
        .then(_the_last_step_was_at(the_walk_s_last_step))


@pytest.mark.unit
def test_a_look_that_found_the_same_as_the_last_is_a_step_of_its_own() -> None:
    # The page shows the two as one line, at the first look's time. Counted
    # from there, a long wait for recovery would read as a run that stopped.
    the_first_look = _OPENED_AT + timedelta(minutes=2)
    the_look_after_it = the_first_look + timedelta(seconds=5)

    Scenario() \
        .given(
            two_looks_alike := list[IncidentEvent]([
                _a_look_that_found_it_failing_at(the_first_look),
                _a_look_that_found_it_failing_at(the_look_after_it)
            ])
        ) \
        .when(lambda: build_story(two_looks_alike)) \
        .then(_the_last_step_was_at(the_look_after_it))


@pytest.mark.unit
@pytest.mark.parametrize("recorded", [
    pytest.param([], id="nothing-recorded"),
    pytest.param([PersonWrote(incident_id=new_id(), message=DONT_CARE_MESSAGE,
                              person_id=DONT_CARE_PERSON_ID, text=DONT_CARE_WORDS)],
                 id="only-a-person-writing")
])
def test_an_incident_with_no_step_recorded_has_no_last_step(recorded: list[IncidentEvent]) -> None:
    Scenario() \
        .given(recorded) \
        .when(lambda: build_story(recorded)) \
        .then(_the_last_step_was_at(None))


@pytest.mark.unit
def test_a_live_incident_is_shown_with_the_alert_it_opened_on() -> None:
    # The header names what fired and where. The row stores the alert as the
    # JSON it was normalized into; a reader gets the alert back.
    some_service = "some-service"
    some_alert_name = "SomeAlert"
    some_severity = "critical"
    an_alert = _an_alert(service=some_service, alert_name=some_alert_name,
                         severity=some_severity)

    Scenario() \
        .given(
            an_incident_opened_on_it := _an_incident(
                IncidentStatus.INVESTIGATING, alert=an_alert
            )
        ) \
        .when(lambda: build_live_incident(
            an_incident_opened_on_it, _a_stream_with_nothing_published(), now=lambda: _OPENED_AT,
            still_at_work=DONT_CARE_WHETHER_AT_WORK
        )) \
        .then(_it_opened_on(an_alert))


@pytest.mark.unit
def test_a_minute_read_twice_is_shown_once_as_the_later_read_saw_it() -> None:
    # A widening investigation reads overlapping windows. The later read wins
    # because it is the later read that Argus acted on - and a table holding
    # both would show one minute disagreeing with itself.
    what_the_first_read_saw = 0.01
    what_the_second_read_saw = 0.99

    Scenario() \
        .given(
            a_minute_read_twice := [
                _a_metrics_read_showing(SOME_MINUTE, what_the_first_read_saw),
                _a_metrics_read_showing(SOME_MINUTE, what_the_second_read_saw)
            ]
        ) \
        .when(lambda: build_story(a_minute_read_twice)) \
        .then(_the_minutes_shown_are([(SOME_MINUTE, what_the_second_read_saw)]))


@pytest.mark.unit
def test_the_minutes_are_shown_in_the_order_they_happened() -> None:
    # They arrive in whatever order the retrievals returned them, and a metrics
    # table out of order is not a metrics table.
    Scenario() \
        .given(
            a_later_minute_read_first := [
                _a_metrics_read_showing(SOME_MINUTE, SOME_ERROR_RATE),
                _a_metrics_read_showing(AN_EARLIER_MINUTE, SOME_ERROR_RATE)
            ]
        ) \
        .when(lambda: build_story(a_later_minute_read_first)) \
        .then(_the_minutes_shown_are([
            (AN_EARLIER_MINUTE, SOME_ERROR_RATE), (SOME_MINUTE, SOME_ERROR_RATE)
        ]))


@pytest.mark.unit
def test_a_restart_between_two_reads_is_marked_where_their_minutes_meet() -> None:
    # Each read alone holds one process: the restart is seen only once the
    # minutes the reads returned are one table, so it is looked for there and
    # not in any read.
    Scenario() \
        .given(
            a_replaced_process_read_first := [
                _a_metrics_read_showing(SOME_MINUTE, DONT_CARE_ERROR_RATE,
                                        process_started_at=A_REPLACEMENT_STARTED_AT),
                _a_metrics_read_showing(AN_EARLIER_MINUTE, DONT_CARE_ERROR_RATE,
                                        process_started_at=SOME_PROCESS_STARTED_AT)
            ]
        ) \
        .when(lambda: build_story(a_replaced_process_read_first)) \
        .then(_the_restarts_shown_are([(AN_EARLIER_MINUTE, False), (SOME_MINUTE, True)]))


@pytest.mark.unit
def test_the_same_log_line_read_twice_is_shown_once() -> None:
    # A log line is its time and its text: the same line returned by two
    # overlapping windows is one thing the service said, not two.
    some_entry = DatedEntry(at=parse_iso(SOME_MINUTE),
                            text=f"INFO {SOME_SERVICE}: {SOME_PAGE_SERVED}")

    Scenario() \
        .given(
            a_line_read_twice := [_a_logs_read_showing(some_entry),
                                  _a_logs_read_showing(some_entry)]
        ) \
        .when(lambda: build_story(a_line_read_twice)) \
        .then(_the_lines_shown_are([str(some_entry)]))


@pytest.mark.unit
def test_a_line_written_twice_in_one_read_is_shown_twice() -> None:
    # One read holding a line twice is a service that wrote it twice - two
    # replicas failing in the same minute are two failures. Shown once, the page
    # held fewer lines than the line above it said were read back.
    some_entry = DatedEntry(at=parse_iso(SOME_MINUTE), text=f"ERROR {SOME_SERVICE}: {SOME_FAILURE}")

    Scenario() \
        .given(a_line_written_twice := [_a_logs_read_showing(some_entry, some_entry)]) \
        .when(lambda: build_story(a_line_written_twice)) \
        .then(_the_lines_shown_are([str(some_entry), str(some_entry)]))


@pytest.mark.unit
def test_a_line_written_twice_and_read_again_is_shown_as_often_as_one_read_held_it() -> None:
    # The two rules together: a later read of the same minutes adds nothing,
    # whichever of the two held the line more often.
    some_entry = DatedEntry(at=parse_iso(SOME_MINUTE), text=f"ERROR {SOME_SERVICE}: {SOME_FAILURE}")

    Scenario() \
        .given(
            a_line_written_twice_and_read_again := [
                _a_logs_read_showing(some_entry),
                _a_logs_read_showing(some_entry, some_entry),
                _a_logs_read_showing(some_entry)
            ]
        ) \
        .when(lambda: build_story(a_line_written_twice_and_read_again)) \
        .then(_the_lines_shown_are([str(some_entry), str(some_entry)]))


@pytest.mark.unit
def test_a_flag_that_moved_twice_keeps_both_of_its_moves() -> None:
    # Keyed by the change each move is - its flag, which way and when - so a
    # flag Argus tried and then put back keeps both moves, and the second is
    # the one saying production was left as it was found.
    Scenario() \
        .given(
            a_flag_tried_and_put_back := [_a_flag_history([
                FlagChange(flag=SOME_FLAG, enabled=True, occurred_at=parse_iso(AN_EARLIER_MINUTE)),
                FlagChange(flag=SOME_FLAG, enabled=False, occurred_at=parse_iso(SOME_MINUTE))
            ])]
        ) \
        .when(lambda: build_story(a_flag_tried_and_put_back)) \
        .then(_the_flag_moves_shown_are([("OFF", "ON"), ("ON", "OFF")]))


@pytest.mark.unit
@pytest.mark.parametrize(("read_at", "said"), [
    (A_READ_THE_SAME_DAY, "10:13"),
    (A_READ_A_DAY_ON, "Aug 30 10:13")
], ids=["on-the-day-it-was-read", "a-day-before-it-was-read"])
def test_when_a_flag_was_moved_is_said_as_a_change_read_is(read_at: datetime,
                                                           said: str) -> None:
    # Read against the line that read it, as a deploy is, so a flag switched
    # on a week before the alert does not read as switched at its minute.
    Scenario() \
        .given(
            a_flag_move_read := [_a_flag_history([
                FlagChange(flag=SOME_FLAG, enabled=True, occurred_at=parse_iso(AN_EARLIER_MINUTE))
            ]).model_copy(update={"at": read_at})]
        ) \
        .when(lambda: build_story(a_flag_move_read)) \
        .then(_the_flag_moves_were_made([said]))


@pytest.mark.unit
def test_the_onset_leads_to_its_minute_where_the_metrics_table_holds_it() -> None:
    # The lines are told what the page holds by the story that gathered it:
    # the minutes of its metrics table.
    Scenario() \
        .given(
            an_onset_inside_the_metrics := list[IncidentEvent]([
                _a_metrics_read_showing(SOME_MINUTE, DONT_CARE_ERROR_RATE),
                OnsetDetected(incident_id=new_id(), onset=SOME_MINUTE)])
        ) \
        .when(lambda: build_story(an_onset_inside_the_metrics)) \
        .then(_a_line_shown_points_at(f"#minute-{SOME_MINUTE}"))


@pytest.mark.unit
def test_who_gets_a_flag_is_shown_beside_its_switches_in_the_order_they_were_made() -> None:
    Scenario() \
        .given(
            a_flag_switched_on_and_widened := [_a_flag_history([
                AudienceChange(flag=SOME_FLAG, before="5% of users", after="everybody",
                               occurred_at=parse_iso(SOME_MINUTE)),
                FlagChange(flag=SOME_FLAG, enabled=True, occurred_at=parse_iso(AN_EARLIER_MINUTE))
            ])]
        ) \
        .when(lambda: build_story(a_flag_switched_on_and_widened)) \
        .then(_the_flag_moves_shown_are([("OFF", "ON"), ("5% of users", "everybody")]))


@pytest.mark.unit
def test_an_action_leads_to_no_row_where_the_history_holds_no_switch_of_its_flag() -> None:
    # The row an action leads to is of the switch it undid.
    Scenario() \
        .given(
            an_action_on_a_flag_only_widened := list[IncidentEvent]([
                _a_flag_history([
                    AudienceChange(flag=SOME_FLAG, before="5% of users", after="everybody",
                                   occurred_at=parse_iso(AN_EARLIER_MINUTE))
                ]),
                ActionTaken(incident_id=new_id(), hypothesis_id=new_id(),
                            action_type=REVERT_FEATURE_FLAG, subject=SOME_FLAG,
                            enabled=False, candidate_number=None)])
        ) \
        .when(lambda: [line.link_target
                       for line in build_story(an_action_on_a_flag_only_widened).narration
                       if line.link_target.startswith("#flag-")]) \
        .then(the_answer_was([]))


@pytest.mark.unit
def test_an_action_leads_to_its_flag_where_the_flag_history_holds_it() -> None:
    # And the flags of its flag history, where the action's own row is.
    Scenario() \
        .given(
            an_action_on_a_flag_in_the_history := list[IncidentEvent]([
                _a_flag_history([
                    FlagChange(flag=SOME_FLAG, enabled=True,
                               occurred_at=parse_iso(AN_EARLIER_MINUTE))
                ]),
                ActionTaken(incident_id=new_id(), hypothesis_id=new_id(),
                            action_type=REVERT_FEATURE_FLAG, subject=SOME_FLAG,
                            enabled=False,
                            candidate_number=None)])
        ) \
        .when(lambda: build_story(an_action_on_a_flag_in_the_history)) \
        .then(_a_line_shown_points_at(f"#flag-{SOME_FLAG}"))


@pytest.mark.unit
def test_a_change_channel_that_answered_nothing_still_counts_as_read() -> None:
    # An empty answer from the change channel is a finding - it is what rules a
    # deploy out - and a table that simply did not appear would leave that
    # finding unsaid.
    Scenario() \
        .given(a_change_read_that_had_nothing := [_a_changes_read_showing_nothing()]) \
        .when(lambda: build_story(a_change_read_that_had_nothing)) \
        .then(_the_changes_were_read(expected=True))


@pytest.mark.unit
def test_a_change_channel_nobody_asked_is_not_reported_as_read() -> None:
    # The distinction the flag exists for: a channel nobody asked leaves the
    # same gap as one that was read and had nothing in it, and a reader who
    # cannot tell them apart cannot tell an incomplete investigation from an
    # inconclusive one.
    Scenario() \
        .given(
            a_story_with_no_change_read := [
                _a_metrics_read_showing(SOME_MINUTE, DONT_CARE_ERROR_RATE)
            ]
        ) \
        .when(lambda: build_story(a_story_with_no_change_read)) \
        .then(_the_changes_were_read(expected=False))


@pytest.mark.unit
def test_a_name_the_walk_quoted_is_shown_as_code() -> None:
    # The brackets mark a name off for a model reading the record, and a reader
    # of the page needs it marked off too. The marked word is shown alike.
    some_setting = "categoriser.model"
    some_old_value = "v1"
    some_new_value = "v2"
    the_cause_shown = f"`{some_setting}` went from `{some_old_value}` to `{some_new_value}`"

    Scenario() \
        .given(
            a_postmortem_quoting_names := [_a_postmortem_written(
                f"[{some_setting}] went from [{some_old_value}] to [{some_new_value}]"
            )]
        ) \
        .when(lambda: build_story(a_postmortem_quoting_names)) \
        .then(_the_narration_shown_is([
            (f"Wrote the postmortem - {the_cause_shown}", the_cause_shown)
        ]))


@pytest.mark.unit
def test_a_revision_the_incident_read_is_shown_short() -> None:
    # Said whole in the record; forty characters on the page read as noise.
    # Short as the postmortem says it, and only where the line is shown.
    some_effect = "made every page slow"

    Scenario() \
        .given(
            a_postmortem_naming_a_revision := [
                _a_changes_read_showing_a_deploy_of(SOME_REVISION),
                _a_postmortem_written(f"[{SOME_REVISION}] {some_effect}")]
        ) \
        .when(lambda: build_story(a_postmortem_naming_a_revision)) \
        .then(_a_line_shown_reads(f"Wrote the postmortem - {SOME_REVISION_SAID_SHORT} "
                                  f"{some_effect}",
                                  f"{SOME_REVISION_SAID_SHORT} {some_effect}"))


@pytest.mark.unit
def test_a_revision_a_line_names_opens_its_commit() -> None:
    # Short, it is a name a reader cannot look up by hand.
    dont_care_what_it_did = "made every page slow"

    Scenario() \
        .given(
            a_postmortem_naming_a_revision := [
                _a_changes_read_showing_a_deploy_of(SOME_REVISION),
                _a_postmortem_written(f"[{SOME_REVISION}] {dont_care_what_it_did}")]
        ) \
        .when(lambda: build_story(a_postmortem_naming_a_revision)) \
        .then(_a_line_shown_links({SOME_REVISION_SAID_SHORT: _the_commit_of(SOME_REVISION)}))


@pytest.mark.unit
def test_a_pull_request_a_line_names_is_shown_by_its_name_and_opens_it() -> None:
    # Said by its address in the record. On the page, by the name Argus gives
    # it everywhere - the escalation it left the incident in too.
    some_reason = "a draft pull request is open at"
    a_pull_request = OpenedPullRequest(number=SOME_PULL_REQUEST_NUMBER, url=SOME_PULL_REQUEST,
                                       branch=DONT_CARE_BRANCH)

    Scenario() \
        .given(
            a_proposal_and_its_escalation := [
                _a_fix_proposed_as(a_pull_request),
                _an_escalation_with(f"{some_reason} {a_pull_request.url}")]
        ) \
        .when(lambda: build_story(a_proposal_and_its_escalation)) \
        .then(all_of(
            _a_line_shown_reads(f"Moved the incident to ESCALATED - {some_reason} "
                                f"{a_pull_request.name}", "ESCALATED"),
            _a_line_shown_links({a_pull_request.name: a_pull_request.url})))


@pytest.mark.unit
def test_a_change_read_is_named_as_the_postmortem_s_row_names_it() -> None:
    # Short, and opening where it was committed: the page and the postmortem
    # name one revision one way.
    Scenario() \
        .given(
            a_deploy_read := [_a_changes_read_showing_a_deploy_of(SOME_REVISION)]
        ) \
        .when(lambda: build_story(a_deploy_read)) \
        .then(_the_changes_are_named([
            Run(text=SOME_REVISION_SAID_SHORT, role=Role.LINK,
                address=_the_commit_of(SOME_REVISION))
        ]))


@pytest.mark.unit
def test_a_change_with_nowhere_to_open_is_named_as_a_name() -> None:
    Scenario() \
        .given(
            a_flag_move_read := [_a_changes_read_showing_a_flag_toggle_of(SOME_FLAG)]
        ) \
        .when(lambda: build_story(a_flag_move_read)) \
        .then(_the_changes_are_named([Run(text=SOME_FLAG, role=Role.CODE)]))


@pytest.mark.unit
def test_a_flag_switched_on_off_and_on_again_keeps_all_three_of_its_changes() -> None:
    # Not keyed by reference alone: a flag toggle's reference is its flag, so
    # one flag switched three times is three changes under one reference - and
    # the first of them can be the very switch that began the incident.
    a_switch_on = _a_flag_toggle_of(SOME_FLAG, occurred_at=AN_EARLIER_MINUTE)
    a_switch_off = _a_flag_toggle_of(SOME_FLAG, occurred_at=SOME_MINUTE, enabled=False)
    a_switch_back_on = _a_flag_toggle_of(SOME_FLAG, occurred_at=A_LATER_MINUTE)

    Scenario() \
        .given(
            a_flag_switched_three_times := [_a_changes_read_showing(a_switch_on, a_switch_off,
                                                                    a_switch_back_on)]
        ) \
        .when(lambda: build_story(a_flag_switched_three_times)) \
        .then(_the_changes_shown_are([a_switch_on, a_switch_off, a_switch_back_on]))


@pytest.mark.unit
def test_a_flag_switched_on_and_off_at_one_instant_keeps_both_moves() -> None:
    # A move is read to the second, so a flag switched on and back off inside
    # one second comes back as two moves at one instant: two changes to the
    # postmortem, told apart only by which way each went, and so two rows in
    # the changes table and two in the flag history.
    a_switch_on = FlagChange(flag=SOME_FLAG, enabled=True, occurred_at=parse_iso(SOME_MINUTE))
    a_switch_off = FlagChange(flag=SOME_FLAG, enabled=False, occurred_at=parse_iso(SOME_MINUTE))

    Scenario() \
        .given(
            a_flag_switched_on_and_off_at_once := [
                _a_changes_read_showing(as_a_change(a_switch_on), as_a_change(a_switch_off)),
                _a_flag_history([a_switch_on, a_switch_off])
            ]
        ) \
        .when(lambda: build_story(a_flag_switched_on_and_off_at_once)) \
        .then(all_of(
            _the_changes_shown_are([as_a_change(a_switch_on), as_a_change(a_switch_off)]),
            _the_flag_moves_shown_are([("OFF", "ON"), ("ON", "OFF")])
        ))


@pytest.mark.unit
def test_a_change_two_reads_both_returned_is_shown_once() -> None:
    # A widening investigation reads overlapping windows, so one change comes
    # back in each of them - and it is one change, made once.
    a_switch = _a_flag_toggle_of(SOME_FLAG, occurred_at=AN_EARLIER_MINUTE)

    Scenario() \
        .given(
            a_change_read_twice := [_a_changes_read_showing(a_switch),
                                    _a_changes_read_showing(a_switch)]
        ) \
        .when(lambda: build_story(a_change_read_twice)) \
        .then(_the_changes_shown_are([a_switch]))


@pytest.mark.unit
@pytest.mark.parametrize(("read_at", "said"), [
    (A_READ_THE_SAME_DAY, "10:13"),
    (A_READ_A_DAY_ON, "Aug 30 10:13")
], ids=["on-the-day-it-was-read", "a-day-before-it-was-read"])
def test_when_a_change_was_made_is_said_as_the_timeline_says_it(read_at: datetime,
                                                                said: str) -> None:
    # Beside the metrics' minutes and the timeline's clock, a wire-format
    # instant reads as another kind of fact. Read against the line that read
    # it, so a change made on another day keeps its date.
    Scenario() \
        .given(
            a_deploy_read := [_a_changes_read_showing_a_deploy_of(SOME_REVISION).model_copy(
                update={"at": read_at})]
        ) \
        .when(lambda: build_story(a_deploy_read)) \
        .then(_the_changes_were_made([said]))


@pytest.mark.unit
def test_what_a_deploy_did_says_where_it_came_from_and_opens_it() -> None:
    # In the words the postmortem's row says it in: where it was synced from,
    # the repository opening where it is. Not its revision again - the row's
    # reference already names it.
    some_summary = f"deployed revision {SOME_REVISION} from the {SOME_REPOSITORY_NAME} repository"

    Scenario() \
        .given(
            a_deploy_read := [_a_changes_read_showing_a_deploy_of(SOME_REVISION,
                                                                  summary=some_summary)]
        ) \
        .when(lambda: build_story(a_deploy_read)) \
        .then(_what_the_changes_did_opens([[(SOME_REPOSITORY_NAME, SOME_REPOSITORY)]]))


@pytest.mark.unit
@pytest.mark.parametrize("status", [IncidentStatus.INVESTIGATING, IncidentStatus.ESCALATED,
                                    IncidentStatus.RESOLVED])
def test_a_message_nobody_has_read_for_two_minutes_says_so(status: IncidentStatus) -> None:
    # The intent reader is down, and its silence looks like a slow one's. Said
    # beside the words themselves, where whoever wrote them is looking - in an
    # incident that is over as well: a person can still report an escalated one
    # resolved, and a question is answered whenever it is asked.
    two_minutes_on = _OPENED_AT + timedelta(minutes=2)

    Scenario() \
        .given(a_message_left_unread := [_a_person_writing_at(_OPENED_AT)]) \
        .when(lambda: build_live_incident(
            _an_incident(status), a_message_left_unread,
            now=lambda: two_minutes_on, still_at_work=DONT_CARE_WHETHER_AT_WORK
        )) \
        .then(_its_lines_say_of_being_read([NOT_READ_YET]))


@pytest.mark.unit
@pytest.mark.parametrize(("read_as", "waited"), [
    pytest.param(None, timedelta(seconds=30), id="written-half-a-minute-ago"),
    pytest.param(Meaning.INFORMATION, timedelta(minutes=2), id="read")
])
def test_a_message_says_nothing_of_being_read_where_nobody_is_kept_waiting(
        read_as: Meaning | None, waited: timedelta) -> None:
    # A message just sent is on its way, and one that was read has a line saying
    # what it was read as.
    the_reading = ([] if read_as is None
                   else [MessageUnderstood(incident_id=new_id(), at=_OPENED_AT,
                                           message=DONT_CARE_MESSAGE, meaning=read_as)])
    account = list[IncidentEvent]([_a_person_writing_at(_OPENED_AT), *the_reading])

    Scenario() \
        .given(account) \
        .when(lambda: build_live_incident(
            _an_incident(IncidentStatus.INVESTIGATING), account,
            now=lambda: _OPENED_AT + waited, still_at_work=DONT_CARE_WHETHER_AT_WORK
        )) \
        .then(_its_lines_say_of_being_read(["" for _ in account]))


@pytest.mark.unit
def test_a_message_left_unread_too_long_is_a_new_version() -> None:
    # Nothing was published between the two polls, and the page has something new
    # to say all the same. Unchanged, the poll would swap nothing in.
    an_incident = _an_incident(IncidentStatus.INVESTIGATING)
    a_message_left_unread = [_a_person_writing_at(_OPENED_AT)]

    Scenario() \
        .given(
            as_it_was_written := build_live_incident(
                an_incident, a_message_left_unread, now=lambda: _OPENED_AT,
                still_at_work=DONT_CARE_WHETHER_AT_WORK
            )
        ) \
        .when(lambda: build_live_incident(
            an_incident, a_message_left_unread, now=lambda: _OPENED_AT + timedelta(minutes=2),
            still_at_work=DONT_CARE_WHETHER_AT_WORK
        )) \
        .then(_it_is_a_different_version_from(as_it_was_written))


@pytest.mark.unit
def test_two_polls_showing_the_same_thing_carry_the_same_version() -> None:
    # The page polls every two seconds and almost every poll returns what is
    # already on screen. Re-rendering it anyway destroys everything the reader
    # is doing inside it, so the version has to be steady while the content is
    # - including across the seconds that pass between polls, which is why the
    # elapsed time is not in it.
    an_incident = _an_incident(IncidentStatus.INVESTIGATING)
    a_stream_both_polls_read = [_a_metrics_read_showing(SOME_MINUTE, DONT_CARE_ERROR_RATE)]
    a_poll_later = _OPENED_AT + timedelta(seconds=2)

    Scenario() \
        .given(
            what_the_first_poll_showed := build_live_incident(
                an_incident, a_stream_both_polls_read, now=lambda: _OPENED_AT,
                still_at_work=DONT_CARE_WHETHER_AT_WORK
            )
        ) \
        .when(lambda: build_live_incident(
            an_incident, a_stream_both_polls_read, now=lambda: a_poll_later,
            still_at_work=DONT_CARE_WHETHER_AT_WORK
        )) \
        .then(_it_is_the_same_version_as(what_the_first_poll_showed))


@pytest.mark.unit
def test_a_poll_that_has_something_new_to_show_carries_a_new_version() -> None:
    # The other half: a version that never changed would be the same as having
    # none at all, and the page would never update.
    an_incident = _an_incident(IncidentStatus.INVESTIGATING)
    a_stream_first_polled = [_a_metrics_read_showing(AN_EARLIER_MINUTE, DONT_CARE_ERROR_RATE)]
    a_stream_with_a_minute_more = [*a_stream_first_polled,
                                   _a_metrics_read_showing(SOME_MINUTE, DONT_CARE_ERROR_RATE)]

    Scenario() \
        .given(
            what_the_first_poll_showed := build_live_incident(
                an_incident, a_stream_first_polled, now=lambda: _OPENED_AT,
                still_at_work=DONT_CARE_WHETHER_AT_WORK
            )
        ) \
        .when(lambda: build_live_incident(
            an_incident, a_stream_with_a_minute_more, now=lambda: _OPENED_AT,
            still_at_work=DONT_CARE_WHETHER_AT_WORK
        )) \
        .then(_it_is_a_different_version_from(what_the_first_poll_showed))


@pytest.mark.unit
def test_argus_being_done_with_an_incident_is_a_new_version() -> None:
    # Nothing else changes with it, so without it in the version the page would
    # go on saying that Argus is finishing up.
    an_incident = _an_incident(IncidentStatus.RESOLVED, ended_at=_OPENED_AT)

    Scenario() \
        .given(
            while_argus_was_at_work := build_live_incident(
                an_incident, _a_stream_with_nothing_published(), still_at_work=True
            )
        ) \
        .when(lambda: build_live_incident(
            an_incident, _a_stream_with_nothing_published(), still_at_work=False
        )) \
        .then(_it_is_a_different_version_from(while_argus_was_at_work))


def _a_stream_with_nothing_published() -> list[IncidentEvent]:
    """An incident whose stream is empty - a walk that has not started yet."""
    return []


def _an_incident(status: IncidentStatus,
                 alert: Alert | None = None,
                 ended_at: datetime | None = None) -> Incident:
    return Incident(
        id=new_id(),
        alert=alert or _an_alert(),
        status=status,
        created_at=_OPENED_AT,
        ended_at=ended_at
    )


def _an_alert(service: str = DONT_CARE_SERVICE,
              alert_name: str = DONT_CARE_ALERT_NAME,
              severity: str | None = None) -> Alert:
    return Alert(service=service, alert_name=alert_name, severity=severity)


def _a_step_at(moment: datetime) -> IncidentEvent:
    """Something the walk did: any event it records itself would do."""
    return OnsetDetected(incident_id=new_id(), at=moment, onset=SOME_MINUTE)


def _a_look_that_found_it_failing_at(moment: datetime) -> IncidentEvent:
    return RecoveryChecked(incident_id=new_id(), at=moment, minute=SOME_MINUTE, recovered=False)


def _a_person_writing_at(moment: datetime) -> IncidentEvent:
    return PersonWrote(incident_id=new_id(), at=moment, message=DONT_CARE_MESSAGE,
                       person_id=DONT_CARE_PERSON_ID, text=DONT_CARE_WORDS)


def _a_metrics_read_showing(minute: str,
                            error_rate: float,
                            process_started_at: float = DONT_CARE_STARTED_AT) -> MetricsRetrieved:
    """One metrics read that came back with a single minute in it."""
    return MetricsRetrieved(
        incident_id=new_id(),
        window_start=minute,
        window_end=minute,
        buckets=[MetricBucket(
            bucket_id=parse_iso(minute),
            error_rate=error_rate,
            p50_ms=DONT_CARE_P50_MS,
            p95_ms=DONT_CARE_P95_MS,
            p99_ms=DONT_CARE_P99_MS,
            request_volume=DONT_CARE_REQUEST_VOLUME,
            memory_used_bytes=DONT_CARE_MEMORY_USED_BYTES,
            process_start_time_seconds=process_started_at,
            cpu_used_cores=DONT_CARE_CPU_USED,
            cpu_limit_cores=DONT_CARE_CPU_CAPACITY
        )]
    )


def _a_logs_read_showing(*entries: DatedEntry) -> LogsRetrieved:
    """One logs read that came back with `entries`, in that order."""
    return LogsRetrieved(
        incident_id=new_id(),
        window_start=AN_EARLIER_MINUTE,
        window_end=SOME_MINUTE,
        entries=list(entries)
    )


def _a_changes_read_showing_nothing() -> ChangesRetrieved:
    return ChangesRetrieved(
        incident_id=new_id(),
        window_start=AN_EARLIER_MINUTE,
        window_end=SOME_MINUTE,
        changes=[]
    )


def _a_flag_history(changes: Sequence[RecordedFlagChange]) -> FlagChangesRetrieved:
    return FlagChangesRetrieved(incident_id=new_id(), changes=list(changes),
                                window_start=NOT_RECORDED,
                                window_end=NOT_RECORDED)


def _a_changes_read_showing_a_deploy_of(revision: str,
                                        summary: str = DONT_CARE_SUMMARY) -> IncidentEvent:
    """A deploy of `revision` read, which can be opened where its repository is."""
    return ChangesRetrieved(
        incident_id=new_id(),
        window_start=AN_EARLIER_MINUTE,
        window_end=SOME_MINUTE,
        changes=[ChangeEvent(kind=ChangeKind.DEPLOY, occurred_at=parse_iso(AN_EARLIER_MINUTE),
                             reference=revision, summary=summary,
                             revision_source=RevisionSource(
                                 repository=SOME_REPOSITORY_NAME,
                                 pages=RevisionPages(
                                     repository_address=SOME_REPOSITORY,
                                     revision_address=_the_commit_of(revision))))]
    )


def _a_changes_read_showing_a_flag_toggle_of(flag: str) -> IncidentEvent:
    """A flag's move read, which has nowhere to be opened."""
    return _a_changes_read_showing(_a_flag_toggle_of(flag, occurred_at=AN_EARLIER_MINUTE))


def _a_changes_read_showing(*changes: ChangeEvent) -> IncidentEvent:
    """A read of the change channel whose window runs from the first of
    `changes` to the last, returning them."""
    return ChangesRetrieved(
        incident_id=new_id(),
        window_start=to_iso(changes[0].occurred_at),
        window_end=to_iso(changes[-1].occurred_at),
        changes=list(changes)
    )


def _a_flag_toggle_of(flag: str, occurred_at: str, *, enabled: bool = True) -> ChangeEvent:
    """`flag` switched on - or off, where `enabled` is false - at
    `occurred_at`, as the change channel reports a move."""
    return as_a_change(FlagChange(flag=flag, enabled=enabled, occurred_at=parse_iso(occurred_at)))


def _the_commit_of(revision: str) -> str:
    return f"{SOME_REPOSITORY}/commit/{revision}"


def _a_line_shown_reads(text: str, emphasis: str) -> Assertion[Story]:
    """Some line as the page shows it: the whole of it, and the word it marks."""
    def assertion(story: Story) -> bool:
        shown = [(line.text, line.emphasis) for line in story.narration]

        if (text, emphasis) not in shown:
            raise AssertionError(f"Expected a line reading [{(text, emphasis)}], got [{shown}].")

        return True

    return assertion


def _a_line_shown_points_at(target: str) -> Assertion[Story]:
    """Some line as the page shows it has a link beside it to `target`."""
    def assertion(story: Story) -> bool:
        pointed = [line.link_target for line in story.narration]

        if target not in pointed:
            raise AssertionError(f"Expected a line pointing at [{target}], got [{pointed}].")

        return True

    return assertion


def _a_line_shown_links(expected: dict[str, str]) -> Assertion[Story]:
    """Some line as the page shows it leads exactly where `expected` says."""
    def assertion(story: Story) -> bool:
        linked = [line.links for line in story.narration]

        if expected not in linked:
            raise AssertionError(f"Expected a line linking [{expected}], got [{linked}].")

        return True

    return assertion


def _the_changes_shown_are(expected: list[ChangeEvent]) -> Assertion[Story]:
    """The changes the table holds, each once, in the order they were made."""
    def assertion(story: Story) -> bool:
        shown = [row.change for row in story.changes]

        if shown != expected:
            raise AssertionError(f"Expected the changes shown to be [{expected}], got [{shown}].")

        return True

    return assertion


def _the_changes_are_named(expected: list[Run]) -> Assertion[Story]:
    def assertion(story: Story) -> bool:
        named = [change.reference for change in story.changes]

        if named != expected:
            raise AssertionError(f"Expected the changes named [{expected}], got [{named}].")

        return True

    return assertion


def _the_changes_were_made(expected: list[str]) -> Assertion[Story]:
    def assertion(story: Story) -> bool:
        made = [change.when for change in story.changes]

        if made != expected:
            raise AssertionError(f"Expected the changes said made at [{expected}], got [{made}].")

        return True

    return assertion


def _what_the_changes_did_opens(expected: list[list[tuple[str, str | None]]]) -> Assertion[Story]:
    """Each change's words that open somewhere, and where."""
    def assertion(story: Story) -> bool:
        opened = [[(run.text, run.address) for run in change.summary if run.role is Role.LINK]
                  for change in story.changes]

        if opened != expected:
            raise AssertionError(f"Expected what the changes did to open [{expected}], "
                                 f"got [{opened}].")

        return True

    return assertion


def _a_fix_proposed_as(pull_request: OpenedPullRequest) -> IncidentEvent:
    """Code-Fix's proposal, opened as `pull_request`."""
    return FixAttempted(incident_id=new_id(), outcome=FixOutcome.PROPOSED,
                        pull_request=pull_request, detail=DONT_CARE_DETAIL)


def _an_escalation_with(detail: str) -> IncidentEvent:
    return StatusChanged(incident_id=new_id(), to_status=IncidentStatus.ESCALATED, detail=detail,
                         reported=None)


def _a_postmortem_written(cause: str) -> PostmortemWritten:
    """A write-up whose cause - the part its line marks - is `cause`."""
    return PostmortemWritten(incident_id=new_id(), executive_summary=cause,
                             cause_in_plain_words=cause)


def _it_has_been_running_for(expected: int) -> Assertion[LiveIncident]:
    def assertion(live: LiveIncident) -> bool:
        if live.elapsed_seconds != expected:
            raise AssertionError(
                f"Expected [{expected}] seconds elapsed, got [{live.elapsed_seconds}]."
            )

        return True

    return assertion


def _the_last_step_was_at(expected: datetime | None) -> Assertion[Story]:
    def assertion(story: Story) -> bool:
        if story.last_step_at != expected:
            raise AssertionError(
                f"Expected the last step at [{expected}], got [{story.last_step_at}]."
            )

        return True

    return assertion


def _its_lines_say_of_being_read(expected: list[str]) -> Assertion[LiveIncident]:
    def assertion(live: LiveIncident) -> bool:
        said = [line.not_read_yet for line in live.story.narration]

        if said != expected:
            raise AssertionError(
                f"Expected the lines to say {expected} of being read, got {said}."
            )

        return True

    return assertion


def _it_opened_on(expected: Alert) -> Assertion[LiveIncident]:
    def assertion(live: LiveIncident) -> bool:
        if live.alert != expected:
            raise AssertionError(f"Expected the alert [{expected}], got [{live.alert}].")

        return True

    return assertion


def _the_minutes_shown_are(expected: list[tuple[str, float]]) -> Assertion[Story]:
    """The metrics table, whole - each minute with what it showed.

    Asserted as a list rather than a count, because two of the three rules here
    are about order and about which read won, and neither survives being
    checked one row at a time.
    """
    def assertion(story: Story) -> bool:
        shown = [(bucket.bucket_id, bucket.error_rate) for bucket in story.metrics]

        if shown != expected:
            raise AssertionError(f"Expected the minutes [{expected}], got [{shown}].")

        return True

    return assertion


def _the_restarts_shown_are(expected: list[tuple[str, bool]]) -> Assertion[Story]:
    """The metrics table, whole - each minute with whether it is marked as the
    one a new process served first."""
    def assertion(story: Story) -> bool:
        shown = [(bucket.bucket_id, bucket.restarted) for bucket in story.metrics]

        if shown != expected:
            raise AssertionError(f"Expected the minutes marked [{expected}], got [{shown}].")

        return True

    return assertion


def _the_lines_shown_are(expected: list[str]) -> Assertion[Story]:
    def assertion(story: Story) -> bool:
        shown = [log.text for log in story.logs]

        if shown != expected:
            raise AssertionError(f"Expected the lines [{expected}], got [{shown}].")

        return True

    return assertion


def _the_flag_moves_shown_are(expected: list[tuple[str, str]]) -> Assertion[Story]:
    def assertion(story: Story) -> bool:
        shown = [(row.was, row.now) for row in story.flag_changes]

        if shown != expected:
            raise AssertionError(f"Expected the moves [{expected}], got [{shown}].")

        return True

    return assertion


def _the_flag_moves_were_made(expected: list[str]) -> Assertion[Story]:
    def assertion(story: Story) -> bool:
        made = [row.when for row in story.flag_changes]

        if made != expected:
            raise AssertionError(
                f"Expected the flag moves said made at [{expected}], got [{made}]."
            )

        return True

    return assertion


def _the_changes_were_read(*, expected: bool) -> Assertion[Story]:
    def assertion(story: Story) -> bool:
        if story.read_changes is not expected:
            raise AssertionError(
                f"Expected the change channel to be reported as "
                f"[{'read' if expected else 'unread'}], it was not."
            )

        return True

    return assertion


def _the_narration_shown_is(expected: list[tuple[str, str]]) -> Assertion[Story]:
    """Each line as the page shows it: the whole of it, and the word it marks."""
    def assertion(story: Story) -> bool:
        shown = [(line.text, line.emphasis) for line in story.narration]

        if shown != expected:
            raise AssertionError(f"Expected the narration [{expected}], got [{shown}].")

        return True

    return assertion


def _it_is_the_same_version_as(earlier: LiveIncident) -> Assertion[LiveIncident]:
    def assertion(live: LiveIncident) -> bool:
        if live.version != earlier.version:
            raise AssertionError(
                f"Expected the page to be unchanged at version [{earlier.version}], "
                f"got [{live.version}]."
            )

        return True

    return assertion


def _it_is_a_different_version_from(earlier: LiveIncident) -> Assertion[LiveIncident]:
    def assertion(live: LiveIncident) -> bool:
        if live.version == earlier.version:
            raise AssertionError(
                f"Expected a new version, the page still reads [{live.version}]."
            )

        return True

    return assertion

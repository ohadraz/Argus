"""The account of an incident, written down and read back.

This is the only writer the event stream has, and it writes nothing else. What
it stores has to come back as what went in - the same type, the same payload,
in the same order - because the narration is not re-derivable from anything
else: if a line is lost here it is lost.

It is read two ways. A page asks for one incident's account whole; a relay asks
what has been published since it last looked, across every incident at once,
and carries the place it got to so that a restart resumes rather than repeats.
"""

from __future__ import annotations

from collections.abc import Callable
from contextlib import ExitStack
from datetime import UTC, datetime, timedelta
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
from core import Fence, new_id, utc_now
from core.models import Alert
from core.stored import NewerShape, RowUnreadable, Shapes, Stored
from evidence_contract import DatedEntry
from incident_events import (
    EVENT_SHAPES,
    ActionRefused,
    ActionTaken,
    Actor,
    AgentInvoked,
    AwaitingRecovery,
    IncidentEvent,
    LogsRetrieved,
    OnsetDetected,
    PlatformUnavailable,
    RecoveryChecked,
    RetrievalRequested,
    RetrievalUnanswered,
    UnreadableEvent,
    VerdictReached,
)
from incident_record import within_step
from incident_record.repository import events, incidents, runs
from investigation_contract import RetrievalChannel
from mitigation_contract import (
    DEPLOYMENT_PLATFORM,
    REVERT_FEATURE_FLAG,
    Refusal,
    Verdict,
    the_actions_through,
)
from postgres import connect_from_env

from incident_record_test.framework import (
    autocommitting,
    no_column_is_empty,
    written_and_rolled_back,
)

# Bigger than anything published in these tests. What is under test where this
# appears is which events come back, not how many of them fit in one batch.
A_GENEROUS_BATCH = 100

# Who holds a run, and for how long: a claim is needed for a run to be held for
# a change, and nothing here reads who made it or until when.
DONT_CARE_WORKER = "worker-walking-it"
DONT_CARE_LEASE = timedelta(minutes=5)

# The candidate an attempt's lines are about, and the minute it looks from.
DONT_CARE_CANDIDATE = new_id()
DONT_CARE_MINUTE = "2026-08-30T10:02:00Z"

# How a batch's entry that could not be read is listed among the kinds of the
# ones that could: one nobody can read, and one a newer release wrote.
CANNOT_BE_READ = "<cannot be read>"
NEWER = "<newer>"

SOME_LOG_ENTRY = DatedEntry(at=datetime(2026, 8, 30, 10, 3, tzinfo=UTC), text="some log entry")
# When the incidents here began, as an onset line says it.
SOME_ONSET = "2026-08-30T10:03:00Z"
# A step of a walk, and the one after it. Which steps they are is not what
# any case here turns on - only that they are two.
SOME_STEP = 3
THE_STEP_AFTER = SOME_STEP + 1
# What a step from an event's shape to the next one adds, where no release has
# shipped a step: an entry no event here is published with, so an event carrying
# it was brought up through the step and not read as it was stored.
AN_ENTRY_A_STEP_WROTE = DatedEntry(at=SOME_LOG_ENTRY.at,
                                   text="written by the step to the next shape")
# A kind of event no release of this one publishes.
SOME_KIND_YET_TO_COME = "some-kind-of-event-yet-to-come"


@pytest.mark.integration
def test_a_recorded_event_comes_back_as_the_kind_it_was_published_as() -> None:
    # A reader holding a dictionary has to match on strings to work out what it
    # is looking at, which is the reader doing the discriminating that the
    # publisher already did.
    some_alert = Alert(service="io-shop", alert_name="HighErrorRate")

    with connect_from_env() as conn:
        Scenario() \
            .given(
                incident_id := incidents.create(conn, some_alert, at=utc_now()),
                calling(lambda: _record(
                    conn,
                    OnsetDetected(incident_id=incident_id,
                                  onset=SOME_ONSET)
                ))
            ) \
            .when(lambda: events.get_by_incident(conn, incident_id)) \
            .then(all_of(
                _they_came_back_as(["OnsetDetected"]),
                _the_onset_placed_at(SOME_ONSET)
            ))


@pytest.mark.integration
def test_events_come_back_in_the_order_they_were_published() -> None:
    # The narration is a sequence, and out of order it describes a different
    # investigation - one that read the logs before deciding where to look.
    some_alert = Alert(service="io-shop", alert_name="HighErrorRate")

    with connect_from_env() as conn:
        Scenario() \
            .given(
                incident_id := incidents.create(conn, some_alert, at=utc_now()),
                calling(lambda: _record(conn,
                                        *_an_investigation_in_three_steps(incident_id)))
            ) \
            .when(lambda: events.get_by_incident(conn, incident_id)) \
            .then(_the_account_reads(["agent-invoked",
                                      "retrieval-requested",
                                      "logs-retrieved"]))


@pytest.mark.integration
def test_events_come_back_as_published_whatever_their_moments_and_wherever_their_rows_lie(
) -> None:
    # Publishing is what puts a line in its place. An event's own moment is only
    # what the line says: two can share one, and a clock can be set back between
    # them. And where its row lies is the database's business. The first line's is
    # written anew here under a later step, so that it lies after the others in the
    # table and in the index an incident's lines are found by - and read in either
    # order, the account would begin at its second line.
    some_alert = Alert(service="io-shop", alert_name="HighErrorRate")
    some_moment = utc_now()

    with connect_from_env() as conn:
        incident_id = incidents.create(conn, some_alert, at=some_moment)
        dated_backwards = [
            event.model_copy(update={"at": some_moment - timedelta(minutes=minutes_back)})
            for minutes_back, event in enumerate(_an_investigation_in_three_steps(incident_id))
        ]

        Scenario() \
            .given(
                calling(lambda: _said_within(conn, SOME_STEP, *dated_backwards)),
                calling(lambda: _rewritten(conn, dated_backwards[0],
                                           f"walk_step = {THE_STEP_AFTER}"))
            ) \
            .when(lambda: events.get_by_incident(conn, incident_id)) \
            .then(the_answer_was(dated_backwards))


@pytest.mark.integration
def test_a_payload_comes_back_whole() -> None:
    # The reason the payload is stored at all: the page shows what Argus read,
    # and an entry dropped on the way in is one nobody can ever show.
    some_alert = Alert(service="io-shop", alert_name="HighErrorRate")
    some_minute = datetime(2026, 8, 30, 10, 3, tzinfo=UTC)
    the_entries_it_read = [
        DatedEntry(at=some_minute, text="ERROR io-shop: division by zero"),
        DatedEntry(at=some_minute, text="WARN io-shop: retrying")
    ]

    with connect_from_env() as conn:
        Scenario() \
            .given(
                incident_id := incidents.create(conn, some_alert, at=utc_now()),
                calling(lambda: _record(conn, LogsRetrieved(
                    incident_id=incident_id,
                    window_start="2026-08-30T10:02:00Z",
                    window_end="2026-08-30T10:12:00Z",
                    entries=the_entries_it_read
                )))
            ) \
            .when(lambda: events.get_by_incident(conn, incident_id)) \
            .then(all_of(
                _they_came_back_as(["LogsRetrieved"]),
                _the_entries_read_back_are(the_entries_it_read)
            ))


@pytest.mark.integration
def test_an_incident_that_published_nothing_reads_as_empty() -> None:
    # An incident whose components never published is a real incident with no
    # story, which is not an error and not a missing incident.
    some_alert = Alert(service="io-shop", alert_name="HighErrorRate")

    with connect_from_env() as conn:
        Scenario() \
            .given(
                incident_id := incidents.create(conn, some_alert, at=utc_now())
            ) \
            .when(lambda: events.get_by_incident(conn, incident_id)) \
            .then(_the_account_reads([]))


@pytest.mark.integration
def test_only_one_incident_s_events_come_back() -> None:
    # Two incidents can run against one database, and a narration that mixed
    # them would read as one investigation contradicting itself.
    some_alert = Alert(service="io-shop", alert_name="HighErrorRate")

    with connect_from_env() as conn:
        Scenario() \
            .given(
                incident_id := incidents.create(conn, some_alert, at=utc_now()),
                another_incident_id := incidents.create(conn, some_alert, at=utc_now()),
                calling(lambda: _record(
                    conn,
                    AgentInvoked(incident_id=incident_id, agent=Actor.INVESTIGATOR),
                    AgentInvoked(incident_id=another_incident_id,
                                 agent=Actor.MITIGATION)
                ))
            ) \
            .when(lambda: events.get_by_incident(conn, incident_id)) \
            .then(_they_all_belong_to(incident_id))


@pytest.mark.integration
def test_an_incident_s_first_place_in_the_log_is_where_its_own_account_begins() -> None:
    # What a reader is asked whether it has reached: this incident's first line,
    # not the first of whatever another incident published before it.
    some_alert = Alert(service="io-shop", alert_name="HighErrorRate")

    with connect_from_env() as conn:
        Scenario() \
            .given(
                an_earlier_incident_id := incidents.create(conn, some_alert, at=utc_now()),
                incident_id := incidents.create(conn, some_alert, at=utc_now()),
                calling(lambda: _record(
                    conn,
                    AgentInvoked(incident_id=an_earlier_incident_id,
                                 agent=Actor.INVESTIGATOR),
                    AgentInvoked(incident_id=incident_id, agent=Actor.INVESTIGATOR),
                    AgentInvoked(incident_id=incident_id, agent=Actor.MITIGATION)
                ))
            ) \
            .when(lambda: events.get_first_seq_of(conn, incident_id)) \
            .then(_the_place_of_the_first_line_of(conn, incident_id))


@pytest.mark.integration
def test_an_incident_that_published_nothing_has_no_first_place_in_the_log() -> None:
    some_alert = Alert(service="io-shop", alert_name="HighErrorRate")

    with connect_from_env() as conn:
        Scenario() \
            .given(
                incident_id := incidents.create(conn, some_alert, at=utc_now())
            ) \
            .when(lambda: events.get_first_seq_of(conn, incident_id)) \
            .then(the_answer_was(None))


@pytest.mark.integration
def test_recording_an_event_writes_nothing_else() -> None:
    # The single-writer rule (spec §7.1) survives this table's arrival: the
    # subscriber writes events, and the incident's own state keeps the one
    # writer it already had.
    some_alert = Alert(service="io-shop", alert_name="HighErrorRate")

    with connect_from_env() as conn:
        Scenario() \
            .given(
                incident_id := incidents.create(conn, some_alert, at=utc_now()),
                before := _row_counts(conn)
            ) \
            .when(lambda: events.record(
                conn,
                AgentInvoked(incident_id=incident_id, agent=Actor.INVESTIGATOR)
            )) \
            .then(_no_other_table_was_written(conn, before))


@pytest.mark.integration
def test_only_what_was_published_after_the_cursor_comes_back() -> None:
    # What makes a relay a relay: it asks what has happened since it last
    # looked. An event it has already delivered coming back again is a line a
    # human reads twice.
    some_alert = Alert(service="io-shop", alert_name="HighErrorRate")

    with connect_from_env() as conn:
        incident_id = incidents.create(conn, some_alert, at=utc_now())
        _record(conn, AgentInvoked(incident_id=incident_id,
                                   agent=Actor.INVESTIGATOR))

        Scenario() \
            .given(
                already_delivered := _the_end_of_the_log(conn),
                calling(lambda: _record(
                    conn,
                    OnsetDetected(incident_id=incident_id,
                                  onset=SOME_ONSET)
                ))
            ) \
            .when(lambda: events.get_since(conn, already_delivered, A_GENEROUS_BATCH)) \
            .then(_the_batch_reads(["onset-detected"]))


@pytest.mark.integration
def test_every_incident_s_events_come_back_in_the_one_order_they_happened() -> None:
    # Where `get_by_incident` answers a page about one incident, this answers a
    # relay about the whole log. Two incidents running at once are delivered
    # interleaved as they were published, because that is the order they
    # happened in and nothing downstream can reconstruct it.
    some_alert = Alert(service="io-shop", alert_name="HighErrorRate")

    with connect_from_env() as conn:
        incident_id = incidents.create(conn, some_alert, at=utc_now())
        another_incident_id = incidents.create(conn, some_alert, at=utc_now())

        Scenario() \
            .given(
                the_start_of_the_log := _the_end_of_the_log(conn),
                calling(lambda: _record(
                    conn,
                    AgentInvoked(incident_id=incident_id, agent=Actor.INVESTIGATOR),
                    AgentInvoked(incident_id=another_incident_id,
                                 agent=Actor.MITIGATION),
                    OnsetDetected(incident_id=incident_id,
                                  onset=SOME_ONSET)
                ))
            ) \
            .when(lambda: events.get_since(conn,
                                           the_start_of_the_log,
                                           A_GENEROUS_BATCH)) \
            .then(_the_batch_belongs_to([incident_id,
                                         another_incident_id,
                                         incident_id]))


@pytest.mark.integration
def test_an_event_comes_back_with_the_place_in_the_log_it_was_written_at() -> None:
    # The cursor a relay keeps is the place of the last event it delivered, so
    # reading on from that place has to return what follows it and never it
    # again. Without the place on the event there is nothing to keep.
    some_alert = Alert(service="io-shop", alert_name="HighErrorRate")

    with connect_from_env() as conn:
        incident_id = incidents.create(conn, some_alert, at=utc_now())

        Scenario() \
            .given(
                the_start_of_the_log := _the_end_of_the_log(conn),
                calling(lambda: _record(conn,
                                        *_an_investigation_in_three_steps(incident_id)))
            ) \
            .when(lambda: events.get_since(conn,
                                           the_start_of_the_log,
                                           A_GENEROUS_BATCH)) \
            .then(all_of(
                _their_places_climb(),
                _reading_on_from_each_place_returns_what_follows(conn)
            ))


@pytest.mark.integration
def test_a_batch_stops_at_the_limit_it_was_given_and_starts_at_the_oldest() -> None:
    # A relay that was down for an hour must not read an hour of events into
    # memory to catch up. It reads a batch at a time, and the batch starts at
    # the oldest thing it has not delivered - the other end would deliver the
    # newest line first and lose the ones behind it.
    some_alert = Alert(service="io-shop", alert_name="HighErrorRate")
    room_for_two = 2

    with connect_from_env() as conn:
        incident_id = incidents.create(conn, some_alert, at=utc_now())

        Scenario() \
            .given(
                the_start_of_the_log := _the_end_of_the_log(conn),
                calling(lambda: _record(conn,
                                        *_an_investigation_in_three_steps(incident_id)))
            ) \
            .when(lambda: events.get_since(conn, the_start_of_the_log, room_for_two)) \
            .then(_the_batch_reads(["agent-invoked", "retrieval-requested"]))


@pytest.mark.integration
def test_a_cursor_at_the_end_of_the_log_reads_as_empty() -> None:
    # The state a relay is in almost all the time: caught up, with nothing new
    # to say. Nothing is not an error and not a reason to start again from the
    # beginning.
    some_alert = Alert(service="io-shop", alert_name="HighErrorRate")

    with connect_from_env() as conn:
        incident_id = incidents.create(conn, some_alert, at=utc_now())
        _record(conn, AgentInvoked(incident_id=incident_id,
                                   agent=Actor.INVESTIGATOR))

        Scenario() \
            .given(
                caught_up := _the_end_of_the_log(conn)
            ) \
            .when(lambda: events.get_since(conn, caught_up, A_GENEROUS_BATCH)) \
            .then(_the_batch_reads([]))


@pytest.mark.integration
def test_an_event_still_being_written_holds_back_the_ones_behind_it() -> None:
    # `seq` is handed out when a row is inserted and the row becomes visible
    # when its transaction commits, and those are not the same moment. A walk
    # publishing inside its decision's transaction can hold the earlier place
    # while the intake endpoint commits a later one on its own connection - and
    # a reader that delivered the later event would move its cursor past a line
    # that nobody ever sees.
    some_alert = Alert(service="io-shop", alert_name="HighErrorRate")

    with connect_from_env() as conn, connect_from_env() as an_unfinished_walk:
        incident_id = incidents.create(conn, some_alert, at=utc_now())
        conn.commit()

        Scenario() \
            .given(
                the_start_of_the_log := _the_end_of_the_log(conn),
                calling(lambda: events.record(
                    an_unfinished_walk,
                    AgentInvoked(incident_id=incident_id, agent=Actor.INVESTIGATOR)
                )),
                calling(lambda: _record(
                    conn,
                    OnsetDetected(incident_id=incident_id,
                                  onset=SOME_ONSET)
                ))
            ) \
            .when(lambda: events.get_since(conn,
                                           the_start_of_the_log,
                                           A_GENEROUS_BATCH)) \
            .then(_the_batch_reads([]))


@pytest.mark.integration
def test_a_held_back_event_is_delivered_once_its_transaction_lands() -> None:
    # Held back, not dropped. The reader waits for the walk to commit and then
    # delivers both in the order they were published - which is the order the
    # places were handed out, not the order the transactions finished.
    some_alert = Alert(service="io-shop", alert_name="HighErrorRate")

    with connect_from_env() as conn, connect_from_env() as an_unfinished_walk:
        incident_id = incidents.create(conn, some_alert, at=utc_now())
        conn.commit()

        Scenario() \
            .given(
                the_start_of_the_log := _the_end_of_the_log(conn),
                calling(lambda: events.record(
                    an_unfinished_walk,
                    AgentInvoked(incident_id=incident_id, agent=Actor.INVESTIGATOR)
                )),
                calling(lambda: _record(
                    conn,
                    OnsetDetected(incident_id=incident_id,
                                  onset=SOME_ONSET)
                )),
                calling(an_unfinished_walk.commit)
            ) \
            .when(lambda: events.get_since(conn,
                                           the_start_of_the_log,
                                           A_GENEROUS_BATCH)) \
            .then(_the_batch_reads(["agent-invoked", "onset-detected"]))


@pytest.mark.integration
def test_an_event_published_while_a_run_is_held_for_a_change_is_not_held_back() -> None:
    # The write tier holds a run for as long as its change takes, and a restart
    # takes minutes. Were the hold a transaction, it would be the oldest one in
    # flight for all that time, and every incident's account would stop at it
    # until the change was done. So the hold is no transaction, and what lands
    # meanwhile is delivered.
    some_alert = Alert(service="io-shop", alert_name="HighErrorRate")

    with (
        connect_from_env() as conn,
        autocommitting(connect_from_env()) as the_tiers_conn,
        ExitStack() as the_change
    ):
        Scenario() \
            .given(
                incident_id := incidents.create(conn, some_alert, at=utc_now()),
                held := _a_claim_on_a_run_for(conn, incident_id),
                the_start_of_the_log := _the_end_of_the_log(conn),
                still_held := the_change.enter_context(
                    runs.hold_for_a_change(the_tiers_conn, held)
                ),
                some_event := AgentInvoked(incident_id=incident_id, agent=Actor.MITIGATION),
                calling(lambda: _record(conn, some_event))
            ) \
            .when(lambda: events.get_since(conn,
                                           the_start_of_the_log,
                                           A_GENEROUS_BATCH)) \
            .then(all_of(
                _the_run_was_held_for_the_change(still_held=still_held),
                _the_batch_reads([some_event.kind])
            ))


@pytest.mark.integration
def test_an_event_said_within_a_step_carries_that_step() -> None:
    # What a step run again from its checkpoint finds the lines its interrupted
    # attempt said by, before it says them again.
    some_alert = Alert(service="io-shop", alert_name="HighErrorRate")

    with connect_from_env() as conn:
        incident_id = incidents.create(conn, some_alert, at=utc_now())
        some_line = AgentInvoked(incident_id=incident_id, agent=Actor.INVESTIGATOR)

        def it_is_said_within_the_step() -> None:
            with within_step(SOME_STEP):
                events.record(conn, some_line)

        Scenario() \
            .when(it_is_said_within_the_step) \
            .then(_the_steps_said_are(conn, incident_id, [SOME_STEP]))


@pytest.mark.integration
def test_an_event_said_outside_any_step_carries_none() -> None:
    # Intake, a person's words and endings, the worker escalating a walk that
    # stopped: lines no step said, which no step run again may take back.
    some_alert = Alert(service="io-shop", alert_name="HighErrorRate")

    with connect_from_env() as conn:
        incident_id = incidents.create(conn, some_alert, at=utc_now())

        Scenario() \
            .when(lambda: events.record(
                conn, AgentInvoked(incident_id=incident_id, agent=Actor.INVESTIGATOR)
            )) \
            .then(_the_steps_said_are(conn, incident_id, [None]))


@pytest.mark.integration
def test_taking_a_step_back_takes_back_only_what_that_step_of_that_incident_said() -> None:
    # The step after it, the lines no step said, and another incident's step of
    # the same number are all somebody else's account, and stay.
    some_alert = Alert(service="io-shop", alert_name="HighErrorRate")

    with connect_from_env() as conn:
        incident_id = incidents.create(conn, some_alert, at=utc_now())
        another_incident_id = incidents.create(conn, some_alert, at=utc_now())
        what_the_step_said = _an_investigation_in_three_steps(incident_id)

        Scenario() \
            .given(
                calling(lambda: _said_within(conn, SOME_STEP, *what_the_step_said)),
                calling(lambda: _said_within(
                    conn, THE_STEP_AFTER,
                    AgentInvoked(incident_id=incident_id, agent=Actor.MITIGATION)
                )),
                calling(lambda: _record(
                    conn,
                    OnsetDetected(incident_id=incident_id, onset=SOME_ONSET)
                )),
                calling(lambda: _said_within(
                    conn, SOME_STEP,
                    AgentInvoked(incident_id=another_incident_id, agent=Actor.INVESTIGATOR)
                ))
            ) \
            .when(lambda: events.delete_by_step(conn, incident_id, SOME_STEP)) \
            .then(all_of(
                the_answer_was(len(what_the_step_said)),
                _the_steps_said_are(conn, incident_id, [THE_STEP_AFTER, None]),
                _the_steps_said_are(conn, another_incident_id, [SOME_STEP])
            ))


def _called_in(incident_id: str) -> IncidentEvent:
    return AgentInvoked(incident_id=incident_id, agent=Actor.MITIGATION)


def _an_action(incident_id: str) -> IncidentEvent:
    return ActionTaken(incident_id=incident_id, hypothesis_id=DONT_CARE_CANDIDATE,
                       action_type=REVERT_FEATURE_FLAG, subject="kuki-flag")


def _waiting(incident_id: str) -> IncidentEvent:
    return AwaitingRecovery(incident_id=incident_id, from_minute=DONT_CARE_MINUTE,
                            seconds_allowed=60.0)


def _a_look(incident_id: str) -> IncidentEvent:
    return RecoveryChecked(incident_id=incident_id, minute=DONT_CARE_MINUTE, recovered=False)


def _a_look_unanswered(incident_id: str) -> IncidentEvent:
    return RetrievalUnanswered(incident_id=incident_id, what_was_asked="the service's metrics",
                               minute=DONT_CARE_MINUTE)


def _a_read_unanswered(incident_id: str) -> IncidentEvent:
    """What an investigation asked for and was not told: no verdict is judged on
    it, so it names no minute."""
    return RetrievalUnanswered(incident_id=incident_id, what_was_asked="the service's logs")


def _a_verdict(incident_id: str) -> IncidentEvent:
    return VerdictReached(incident_id=incident_id, hypothesis_id=DONT_CARE_CANDIDATE,
                          outcome=Verdict.PLATFORM_UNREACHABLE)


def _a_platform_gone(incident_id: str) -> IncidentEvent:
    return PlatformUnavailable(incident_id=incident_id, platform=DEPLOYMENT_PLATFORM,
                               actions_unavailable=the_actions_through(DEPLOYMENT_PLATFORM))


def _a_refusal(incident_id: str) -> IncidentEvent:
    return ActionRefused(incident_id=incident_id, hypothesis_id=DONT_CARE_CANDIDATE,
                         refusal=Refusal.SUBJECT_ALREADY_OPEN)


@pytest.mark.integration
@pytest.mark.parametrize(("kept", "taken_back"), [
    pytest.param([_called_in, _an_action, _waiting, _a_look, _a_verdict], [_a_platform_gone],
                 id="up-to-the-verdict"),
    pytest.param([_called_in, _an_action, _waiting, _a_look, _a_look], [_waiting],
                 id="up-to-the-last-look"),
    pytest.param([_called_in, _an_action, _waiting, _a_look_unanswered], [_waiting],
                 id="up-to-the-last-look-though-it-went-unanswered"),
    pytest.param([_called_in, _an_action], [_waiting], id="up-to-the-action"),
    pytest.param([_called_in, _an_action, _a_look], [], id="nothing-after-the-last-look"),
    pytest.param([], [_called_in, _a_refusal], id="whole-with-none-of-them"),
    pytest.param([], [_called_in, _a_read_unanswered], id="whole-with-a-read-unanswered")
])
def test_taking_a_step_back_keeps_what_an_attempt_did_saw_and_reached(
    kept: list[Callable[[str], IncidentEvent]],
    taken_back: list[Callable[[str], IncidentEvent]]
) -> None:
    # An attempt is picked up from its claim, so the change it made, the looks
    # it took, answered or not, and the verdict it reached are not said again -
    # and what led up to them stands with them. What came after is said again.
    some_alert = Alert(service="io-shop", alert_name="HighErrorRate")

    with connect_from_env() as conn:
        incident_id = incidents.create(conn, some_alert, at=utc_now())
        what_stands = [said(incident_id) for said in kept]
        what_is_said_again = [said(incident_id) for said in taken_back]

        Scenario() \
            .given(
                calling(lambda: _said_within(conn, SOME_STEP, *what_stands,
                                             *what_is_said_again))
            ) \
            .when(lambda: events.delete_by_step(conn, incident_id, SOME_STEP)) \
            .then(all_of(
                the_answer_was(len(what_is_said_again)),
                _the_lines_left_are(conn, incident_id, what_stands)
            ))


@pytest.mark.integration
def test_a_verdict_of_another_step_or_incident_keeps_none_of_a_step_s_lines() -> None:
    some_alert = Alert(service="io-shop", alert_name="HighErrorRate")

    with connect_from_env() as conn:
        incident_id = incidents.create(conn, some_alert, at=utc_now())
        another_incident_id = incidents.create(conn, some_alert, at=utc_now())
        what_the_step_said = _an_investigation_in_three_steps(incident_id)
        another_step_s_verdict = _a_verdict(incident_id)

        Scenario() \
            .given(
                calling(lambda: _said_within(conn, SOME_STEP, *what_the_step_said)),
                calling(lambda: _said_within(conn, THE_STEP_AFTER, another_step_s_verdict)),
                calling(lambda: _said_within(conn, SOME_STEP, _a_verdict(another_incident_id)))
            ) \
            .when(lambda: events.delete_by_step(conn, incident_id, SOME_STEP)) \
            .then(all_of(
                the_answer_was(len(what_the_step_said)),
                _the_lines_left_are(conn, incident_id, [another_step_s_verdict])
            ))


@pytest.mark.integration
def test_a_step_s_lines_are_counted_apart_from_another_step_s_and_incident_s() -> None:
    some_alert = Alert(service="io-shop", alert_name="HighErrorRate")

    with connect_from_env() as conn:
        incident_id = incidents.create(conn, some_alert, at=utc_now())
        another_incident_id = incidents.create(conn, some_alert, at=utc_now())
        what_the_step_said = _an_investigation_in_three_steps(incident_id)

        Scenario() \
            .given(
                calling(lambda: _said_within(conn, SOME_STEP, *what_the_step_said)),
                calling(lambda: _said_within(conn, THE_STEP_AFTER, _a_look(incident_id))),
                calling(lambda: _said_within(conn, SOME_STEP, _a_look(another_incident_id)))
            ) \
            .when(lambda: events.count_by_step(conn, incident_id, SOME_STEP)) \
            .then(the_answer_was(len(what_the_step_said)))


@pytest.mark.integration
def test_a_step_that_said_nothing_takes_nothing_back() -> None:
    # The first attempt at every step, which is nearly every step: the answer
    # is what says whether there was an interrupted step to speak of.
    some_alert = Alert(service="io-shop", alert_name="HighErrorRate")
    nothing = 0

    with connect_from_env() as conn:
        incident_id = incidents.create(conn, some_alert, at=utc_now())

        Scenario() \
            .given(
                calling(lambda: _said_within(
                    conn, THE_STEP_AFTER,
                    AgentInvoked(incident_id=incident_id, agent=Actor.MITIGATION)
                ))
            ) \
            .when(lambda: events.delete_by_step(conn, incident_id, SOME_STEP)) \
            .then(all_of(
                the_answer_was(nothing),
                _the_steps_said_are(conn, incident_id, [THE_STEP_AFTER])
            ))


@pytest.mark.integration
def test_a_step_taken_back_and_rolled_back_by_its_caller_leaves_what_it_said() -> None:
    # Committing is the caller's: the walk's discard and the line saying the
    # step is run again are one write, and a discard that committed on its own
    # would stand without the line.
    some_alert = Alert(service="io-shop", alert_name="HighErrorRate")

    with connect_from_env() as conn:
        incident_id = incidents.create(conn, some_alert, at=utc_now())

        Scenario() \
            .given(
                calling(lambda: _said_within(
                    conn, SOME_STEP,
                    AgentInvoked(incident_id=incident_id, agent=Actor.INVESTIGATOR)
                )),
                calling(written_and_rolled_back(
                    conn, lambda: events.delete_by_step(conn, incident_id, SOME_STEP)
                ))
            ) \
            .when(lambda: events.get_by_incident(conn, incident_id)) \
            .then(_the_account_reads(["agent-invoked"]))


@pytest.mark.integration
def test_a_recorded_event_leaves_no_column_of_its_row_empty() -> None:
    # `payload` is the record and the columns beside it are what the table is
    # read by - which means an empty one is not a missing detail but a line of
    # the account that no reader's query will reach. Said within a step, as a
    # walk's lines are: one said outside any carries no step, as asserted above.
    some_alert = Alert(service="io-shop", alert_name="HighErrorRate")

    with connect_from_env() as conn:
        incident_id = incidents.create(conn, some_alert, at=utc_now())

        def it_is_said_within_a_step() -> None:
            with within_step(SOME_STEP):
                events.record(conn, AgentInvoked(
                    incident_id=incident_id, agent=Actor.INVESTIGATOR
                ))

        Scenario() \
            .when(
                it_is_said_within_a_step
            ) \
            .then(
                no_column_is_empty(conn, "incident_event", "incident_id", incident_id)
            )


@pytest.mark.integration
def test_an_event_that_cannot_be_read_comes_back_in_its_place_as_what_stopped_it() -> None:
    # Raised instead, one bad row would fail every batch that reached it, and
    # the relay would say nothing more about any incident for good.
    some_alert = Alert(service="io-shop", alert_name="HighErrorRate")

    with connect_from_env() as conn:
        incident_id = incidents.create(conn, some_alert, at=utc_now())
        the_start = _the_end_of_the_log(conn)
        first, middle, last = _an_investigation_in_three_steps(incident_id)

        Scenario() \
            .given(
                calling(lambda: _record(conn, first, middle, last)),
                calling(lambda: _rewritten(conn, middle, "payload = '{}'"))
            ) \
            .when(lambda: events.get_since(conn, the_start, A_GENEROUS_BATCH)) \
            .then(_the_batch_holds([first.kind, CANNOT_BE_READ, last.kind]))


@pytest.mark.integration
def test_an_event_a_newer_release_wrote_comes_back_in_its_place_as_newer() -> None:
    # Told apart from one nobody can read, because a reader waits for it: the
    # release that knows its shape will read it.
    some_alert = Alert(service="io-shop", alert_name="HighErrorRate")

    with connect_from_env() as conn:
        incident_id = incidents.create(conn, some_alert, at=utc_now())
        the_start = _the_end_of_the_log(conn)
        first, middle, last = _an_investigation_in_three_steps(incident_id)

        Scenario() \
            .given(
                calling(lambda: _record(conn, first, middle, last)),
                calling(lambda: _rewritten(
                    conn, middle, f"shape = {EVENT_SHAPES.current(middle.kind) + 1}"
                ))
            ) \
            .when(lambda: events.get_since(conn, the_start, A_GENEROUS_BATCH)) \
            .then(_the_batch_holds([first.kind, NEWER, last.kind]))


@pytest.mark.integration
def test_an_event_of_a_kind_this_release_does_not_publish_comes_back_as_newer() -> None:
    # A release adding a kind of event is the commonest way one writes what an
    # older reader cannot read.
    some_alert = Alert(service="io-shop", alert_name="HighErrorRate")

    with connect_from_env() as conn:
        incident_id = incidents.create(conn, some_alert, at=utc_now())
        the_start = _the_end_of_the_log(conn)
        first, middle, last = _an_investigation_in_three_steps(incident_id)

        Scenario() \
            .given(
                calling(lambda: _record(conn, first, middle, last)),
                calling(lambda: _rewritten(conn, middle, f"kind = '{SOME_KIND_YET_TO_COME}'"))
            ) \
            .when(lambda: events.get_since(conn, the_start, A_GENEROUS_BATCH)) \
            .then(_the_batch_holds([first.kind, NEWER, last.kind]))


@pytest.mark.integration
def test_an_account_written_in_an_older_shape_is_brought_up_before_it_is_read() -> None:
    # Read with the shapes of a release one step on: the row is at the shape
    # this release writes, which that release reads as one step behind.
    some_alert = Alert(service="io-shop", alert_name="HighErrorRate")

    with connect_from_env() as conn:
        incident_id = incidents.create(conn, some_alert, at=utc_now())
        some_logs = LogsRetrieved(incident_id=incident_id,
                                  window_start="2026-08-30T10:02:00Z",
                                  window_end="2026-08-30T10:12:00Z",
                                  entries=[SOME_LOG_ENTRY])
        one_step_on = Shapes(upcasters={
            some_logs.kind: [*EVENT_SHAPES.steps_of(some_logs.kind), _a_step_adding_an_entry]
        })

        Scenario() \
            .given(
                calling(lambda: _record(conn, some_logs))
            ) \
            .when(lambda: events.get_by_incident(conn, incident_id, one_step_on)) \
            .then(_the_entries_read_back_are([SOME_LOG_ENTRY, AN_ENTRY_A_STEP_WROTE]))


@pytest.mark.integration
@pytest.mark.parametrize("what_stops_it", [
    "payload = '{}'",
    f"kind = '{SOME_KIND_YET_TO_COME}'"
], ids=["nobody-can-read-it", "a-newer-release-wrote-it"])
def test_what_can_be_read_of_an_account_leaves_out_the_line_that_cannot(
    what_stops_it: str
) -> None:
    # For a reader looking a name up in the account, which a line it cannot
    # read must not stop.
    some_alert = Alert(service="io-shop", alert_name="HighErrorRate")

    with connect_from_env() as conn:
        incident_id = incidents.create(conn, some_alert, at=utc_now())
        first, middle, last = _an_investigation_in_three_steps(incident_id)

        Scenario() \
            .given(
                calling(lambda: _record(conn, first, middle, last)),
                calling(lambda: _rewritten(conn, middle, what_stops_it))
            ) \
            .when(lambda: events.get_readable_by_incident(conn, incident_id)) \
            .then(the_answer_was([first, last]))


@pytest.mark.integration
@pytest.mark.parametrize(("what_stops_it", "raised"), [
    ("payload = '{}'", RowUnreadable),
    (f"kind = '{SOME_KIND_YET_TO_COME}'", NewerShape)
], ids=["nobody-can-read-it", "a-newer-release-wrote-it"])
def test_an_account_with_a_line_that_cannot_be_read_is_not_read_in_part(
    what_stops_it: str, raised: type[RowUnreadable]
) -> None:
    # Told without the line, the account would be told wrong - and said to be a
    # line that cannot be read, so a page can say so of this incident alone.
    some_alert = Alert(service="io-shop", alert_name="HighErrorRate")

    with connect_from_env() as conn:
        incident_id = incidents.create(conn, some_alert, at=utc_now())
        first, middle, last = _an_investigation_in_three_steps(incident_id)

        Scenario() \
            .given(
                calling(lambda: _record(conn, first, middle, last)),
                calling(lambda: _rewritten(conn, middle, what_stops_it))
            ) \
            .when(attempting(lambda: events.get_by_incident(conn, incident_id))) \
            .then(_exactly_this_was_raised(raised))


@pytest.mark.integration
@pytest.mark.parametrize(("rewritten", "told_of"), [
    ("payload = '{}'", False),
    ("payload = payload - 'action_type'", True)
], ids=["the-candidate-is-gone", "something-else-is-gone"])
def test_a_damaged_announcement_is_found_while_it_still_names_its_candidate(
    rewritten: str, *, told_of: bool
) -> None:
    # Not found, a change is announced a second time - so a line that nobody can
    # read is still an announcement for as long as it says of what.
    dont_care_alert = Alert(service="io-shop", alert_name="HighErrorRate")

    with connect_from_env() as conn:
        incident_id = incidents.create(conn, dont_care_alert, at=utc_now())
        an_announcement = _an_action(incident_id)

        Scenario() \
            .given(
                calling(lambda: _record(conn, an_announcement)),
                calling(lambda: _rewritten(conn, an_announcement, rewritten))
            ) \
            .when(lambda: events.is_an_action_told_of(conn, incident_id, DONT_CARE_CANDIDATE)) \
            .then(the_answer_was(told_of))


@pytest.mark.integration
def test_only_the_announcement_of_an_action_tells_of_one() -> None:
    # A verdict names the candidate too, and is reached for an attempt that was
    # refused before it changed anything.
    dont_care_alert = Alert(service="io-shop", alert_name="HighErrorRate")

    with connect_from_env() as conn:
        incident_id = incidents.create(conn, dont_care_alert, at=utc_now())
        a_verdict = VerdictReached(incident_id=incident_id, hypothesis_id=DONT_CARE_CANDIDATE,
                                   outcome=Verdict.REFUTED)

        Scenario() \
            .given(calling(lambda: _record(conn, a_verdict))) \
            .when(lambda: events.is_an_action_told_of(conn, incident_id, DONT_CARE_CANDIDATE)) \
            .then(the_answer_was(expected=False))


def _exactly_this_was_raised(expected: type[RowUnreadable]) -> Assertion[Exception | None]:
    """That very class, since a row a newer release wrote is a kind of
    unreadable row and the two are acted on differently."""
    def assertion(error: Exception | None) -> bool:
        an_error_was_raised(expected)(error)

        if type(error) is not expected:
            raise AssertionError(
                f"Expected exactly [{expected.__name__}], got [{type(error).__name__}]."
            )

        return True

    return assertion


def _an_investigation_in_three_steps(incident_id: str) -> list[IncidentEvent]:
    return [
        AgentInvoked(incident_id=incident_id, agent=Actor.INVESTIGATOR),
        RetrievalRequested(
            incident_id=incident_id,
            channel=RetrievalChannel.LOGS,
            window_start="2026-08-30T10:02:00Z",
            window_end="2026-08-30T10:12:00Z"
        ),
        LogsRetrieved(
            incident_id=incident_id,
            window_start="2026-08-30T10:02:00Z",
            window_end="2026-08-30T10:12:00Z",
            entries=[SOME_LOG_ENTRY]
        )
    ]


def _record(conn: psycopg.Connection, *published: IncidentEvent) -> None:
    """Publishes events and lets them land, which is what a publisher does.

    Committed rather than left open, because every real publisher commits: a
    walk with the decision its event is written beside, the intake endpoint on
    its own. A reader following the log sees what has landed, so a test that
    left its setup open would be asking the reader about a world no reader can
    see.
    """
    for event in published:
        events.record(conn, event)

    conn.commit()


def _said_within(conn: psycopg.Connection, step: int, *published: IncidentEvent) -> None:
    """Publishes events as one step of a walk says them, and lets them land."""
    with within_step(step):
        _record(conn, *published)


def _the_steps_said_are(conn: psycopg.Connection,
                        incident_id: str,
                        expected: list[int | None]) -> Assertion[Any]:
    """The step each of the incident's lines carries, in the order said - read
    with SQL of its own, since no reader of the account reads the column."""
    def assertion(_result: Any) -> bool:
        with conn.cursor() as cursor:
            cursor.execute(
                "SELECT walk_step FROM incident_event WHERE incident_id = %s ORDER BY seq",
                (incident_id,)
            )
            said = [row[0] for row in cursor.fetchall()]

        if said != expected:
            raise AssertionError(
                f"Expected the lines of [{incident_id}] to carry the steps {expected}, "
                f"they carried {said}."
            )

        return True

    return assertion


def _rewritten(conn: psycopg.Connection, event: IncidentEvent, assignment: str) -> None:
    """The event's row with one column set by hand, and committed - standing in
    for a row an older release, a newer one or a step gone wrong left behind,
    which the repository itself never writes."""
    conn.execute(f"UPDATE incident_event SET {assignment} WHERE id = %s", (event.id,))
    conn.commit()


def _a_step_adding_an_entry(raw: Stored) -> Stored:
    """Passes on anything it cannot add an entry to, as a shipped step does."""
    if not isinstance(raw, dict) or not isinstance(entries := raw["entries"], list):
        return raw

    return {**raw, "entries": [*entries, AN_ENTRY_A_STEP_WROTE.model_dump(mode="json")]}


def _the_place_of_the_first_line_of(conn: psycopg.Connection,
                                    incident_id: str) -> Assertion[int | None]:
    """That the place answered is the incident's first line's, asked of the
    database in SQL of its own, for `_the_end_of_the_log`'s reason."""
    def assertion(answered: int | None) -> bool:
        with conn.cursor() as cursor:
            cursor.execute("SELECT min(seq) FROM incident_event WHERE incident_id = %s",
                           (incident_id,))
            row = cursor.fetchone()
            assert row is not None

        if answered != row[0]:
            raise AssertionError(
                f"Expected incident [{incident_id}]'s first line at place [{row[0]}], "
                f"and it was answered at [{answered}]."
            )

        return True

    return assertion


def _the_end_of_the_log(conn: psycopg.Connection) -> int:
    """Where the log ends now, asked of the database rather than of the reader.

    In SQL of its own so that a test setting up a cursor does not set it up
    with the function under test: a `get_since` that answered every question
    with the same wrong place would otherwise agree with itself.
    """
    with conn.cursor() as cursor:
        cursor.execute("SELECT coalesce(max(seq), 0) FROM incident_event")
        row = cursor.fetchone()
        assert row is not None

        return int(row[0])


def _a_claim_on_a_run_for(conn: psycopg.Connection, incident_id: str) -> Fence:
    """The claim a worker holds on a run for the incident, as a call to the
    write tier names it - committed, as a worker commits its claim the moment
    it makes it."""
    runs.enqueue(conn, incident_id)
    claimed = runs.claim(conn, DONT_CARE_WORKER, DONT_CARE_LEASE)
    assert claimed is not None
    conn.commit()

    return Fence(run_id=claimed.id, epoch=claimed.epoch)


def _the_run_was_held_for_the_change(*, still_held: bool) -> Assertion[Any]:
    """The hold was had - without it, nothing was held and an event delivered
    says nothing about a hold."""
    def assertion(_delivered: Any) -> bool:
        if still_held is not True:
            raise AssertionError(
                f"Expected the run held for the change, and the hold said [{still_held}]."
            )

        return True

    return assertion


def _row_counts(conn: psycopg.Connection) -> dict[str, int]:
    counted = {}
    with conn.cursor() as cursor:
        for table in ("incident", "hypothesis", "action"):
            cursor.execute(f"SELECT count(*) FROM {table}")  # the names are fixed above
            row = cursor.fetchone()
            assert row is not None
            counted[table] = row[0]

    return counted


def _they_came_back_as(expected: list[str]) -> Assertion[list[IncidentEvent]]:
    """The types the events were read back as, named as the classes they are.

    By name rather than by `isinstance`, so that a reader is told what came
    back instead of that something did not match - and so that an event read
    back as a plain payload fails here rather than three lines later.
    """
    def assertion(recorded: list[IncidentEvent]) -> bool:
        types = [type(event).__name__ for event in recorded]
        if types != expected:
            raise AssertionError(f"Expected {expected} to come back, got {types}.")

        return True

    return assertion


def _the_onset_placed_at(expected: str) -> Assertion[list[IncidentEvent]]:
    def assertion(recorded: list[IncidentEvent]) -> bool:
        placed = [event.onset for event in recorded if isinstance(event, OnsetDetected)]
        if placed != [expected]:
            raise AssertionError(f"Expected the onset [{expected}], got {placed}.")

        return True

    return assertion


def _the_entries_read_back_are(expected: list[DatedEntry]) -> Assertion[list[IncidentEvent]]:
    def assertion(recorded: list[IncidentEvent]) -> bool:
        entries = [event.entries for event in recorded if isinstance(event, LogsRetrieved)]
        if entries != [expected]:
            raise AssertionError(f"Expected the entries {expected}, got {entries}.")

        return True

    return assertion


def _the_lines_left_are(conn: psycopg.Connection,
                        incident_id: str,
                        expected: list[IncidentEvent]) -> Assertion[Any]:
    """The very lines, by id, rather than lines of the same kind."""
    def assertion(_result: Any) -> bool:
        left = [(event.kind, event.id) for event in events.get_by_incident(conn, incident_id)]
        wanted = [(event.kind, event.id) for event in expected]

        if left != wanted:
            raise AssertionError(f"Expected the lines left to be {wanted}, got {left}.")

        return True

    return assertion


def _the_account_reads(expected: list[str]) -> Assertion[list[IncidentEvent]]:
    def assertion(recorded: list[IncidentEvent]) -> bool:
        kinds = [event.kind for event in recorded]
        if kinds != expected:
            raise AssertionError(f"Expected the kinds {expected}, got {kinds}.")

        return True

    return assertion


def _they_all_belong_to(expected: str) -> Assertion[list[IncidentEvent]]:
    def assertion(recorded: list[IncidentEvent]) -> bool:
        incident_ids = [event.incident_id for event in recorded]
        if incident_ids != [expected]:
            raise AssertionError(
                f"Expected the events of [{expected}] alone, got {incident_ids}."
            )

        return True

    return assertion


def _no_other_table_was_written(conn: psycopg.Connection,
                                before: dict[str, int]) -> Assertion[None]:
    def assertion(_: None) -> bool:
        after = _row_counts(conn)
        if after != before:
            raise AssertionError(
                f"Expected the other tables to be untouched at {before}, got {after}."
            )

        return True

    return assertion


type _Batch = list[events.RecordedEvent | UnreadableEvent]


def _the_batch_reads(expected: list[str]) -> Assertion[_Batch]:
    def assertion(delivered: _Batch) -> bool:
        kinds = [event.kind for event in _the_events_in(delivered)]
        if kinds != expected:
            raise AssertionError(f"Expected the kinds {expected}, got {kinds}.")

        return True

    return assertion


def _the_batch_holds(expected: list[str]) -> Assertion[_Batch]:
    """Each entry's kind, or `CANNOT_BE_READ` or `NEWER` where it could not be
    read, in the order the log holds them."""
    def assertion(delivered: _Batch) -> bool:
        held = [
            (NEWER if entry.unreadable.newer else CANNOT_BE_READ)
            if isinstance(entry, UnreadableEvent) else entry.event.kind
            for entry in delivered
        ]
        if held != expected:
            raise AssertionError(f"Expected the batch to hold {expected}, it held {held}.")

        return True

    return assertion


def _the_events_in(delivered: _Batch) -> list[IncidentEvent]:
    unreadable = [entry for entry in delivered if isinstance(entry, UnreadableEvent)]
    if unreadable:
        raise AssertionError(f"Expected every event to be read, these were not: {unreadable}.")

    return [entry.event for entry in delivered if not isinstance(entry, UnreadableEvent)]


def _the_batch_belongs_to(expected: list[str]) -> Assertion[_Batch]:
    def assertion(delivered: _Batch) -> bool:
        incident_ids = [event.incident_id for event in _the_events_in(delivered)]
        if incident_ids != expected:
            raise AssertionError(
                f"Expected the events of {expected}, in that order, "
                f"got {incident_ids}."
            )

        return True

    return assertion


def _their_places_climb() -> Assertion[_Batch]:
    def assertion(delivered: _Batch) -> bool:
        places = [entry.seq for entry in delivered]
        if places != sorted(set(places)):
            raise AssertionError(
                f"Expected each event to sit after the one before it, got {places}."
            )

        return True

    return assertion


def _reading_on_from_each_place_returns_what_follows(
        conn: psycopg.Connection) -> Assertion[_Batch]:
    def assertion(delivered: _Batch) -> bool:
        for position, entry in enumerate(delivered):
            following = events.get_since(conn, entry.seq, A_GENEROUS_BATCH)
            expected = [each.seq for each in delivered[position + 1:]]
            if [each.seq for each in following] != expected:
                raise AssertionError(
                    f"Reading on from {entry.seq} should have returned "
                    f"{expected}, it returned {[each.seq for each in following]}."
                )

        return True

    return assertion

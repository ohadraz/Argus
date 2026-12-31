"""A change judged by the service's own minutes: against the calm before the incident, by whether
a service nobody could see is read again, or by the change's own receipt.
"""

from __future__ import annotations

import logging
from datetime import timedelta
from typing import Unpack
from unittest.mock import MagicMock, create_autospec

import pytest
from argus_testkit import Assertion, Scenario, all_of, one_record_was_logged
from core import the_minute, to_iso
from evidence_contract import MetricBucket, RuleReading
from incident_events import AwaitingRecovery, IncidentEvent, RecoveryChecked
from investigation_contract import EstablishedOnset, HowTheMinuteIsKnown
from mitigation import Action, Verdict
from mitigation.arriving import an_action_in_force_at_once
from mitigation.watching import Settled, what_watching_the_service_settled

from mitigation_test.framework.builders import (
    ACTION_TIME,
    CALM_MEMORY_BYTES,
    CALM_MINUTES,
    CALM_RATE,
    FAILING_MINUTES,
    FAILING_RATE,
    THE_ONSET,
    a_clock_frozen_at,
    a_clock_reading_at,
    a_clock_that_runs_out_after_one_look,
    a_recovered_window,
    a_still_failing_window,
    a_window_of_minutes,
    a_window_recovered_before_the_action,
    a_window_that_keeps_flapping,
    a_window_that_never_departed,
    a_window_that_stops_at_the_onset,
    a_window_where_memory_never_fell,
    a_window_where_memory_was_reclaimed,
    a_window_whose_readings_return_at,
)
from mitigation_test.framework.watching import (
    A_DEPENDENCY_RESTARTED,
    A_DISCARD,
    A_FLAG_REVERT,
    A_LITTLE_SLOW,
    A_MINUTE,
    A_MINUTE_IN_SECONDS,
    A_MINUTE_LATE,
    A_RESTART,
    A_ROLLBACK,
    A_SHORT_WAIT_IN_SECONDS,
    ACTED_IN_THE_INCIDENTS_LAST_MINUTE,
    CALM,
    CLAIMED_AT,
    DONT_CARE_READ_FAILURE,
    FAILING,
    FAILING_AND_HEAVY,
    FAILING_AND_VERY_SLOW,
    FROM_THE_ACTION_ON,
    HEAVY,
    MOST_REQUESTS_FAIL,
    SLOW,
    SLOW_AND_FAILING,
    THE_ACTIONS_MINUTE,
    THE_FIRST_WHOLE_MINUTE,
    THE_INCIDENTS_FIRST_MINUTE,
    THE_LONGEST_WINDOW,
    TOO_FEW_TO_TELL_IN_A_MINUTE,
    ALongIncident,
    AReadThatFailed,
    AServiceAsItRuns,
    Handed,
    Instead,
    Reads,
    ReadsThatTakeAnHour,
    ReadTheService,
    Stretch,
    a_page_listening,
    a_read_that_never_answers,
    a_watch_as_it_runs,
    a_window_that_flapped_before_the_incident,
    dated_from,
    each_look_reported,
    metrics_reading,
    metrics_recovering_only_after_the_action,
    metrics_whose_readings_return_on_the_second_look,
    metrics_whose_rows_return_in_the_actions_own_minute,
    some_mitigation_settings,
    some_thresholds,
    the_first_calm_minute_after_the_failure,
    the_looks_published_number,
    the_looks_saw_no_minute,
    the_reason_does_not_mention,
    the_reason_is,
    the_reason_mentions,
    the_recovery_was_recorded_at,
    the_service_read_in_turn,
    the_service_was_looked_at,
    the_verdict_is,
    the_wait_allowed,
    the_wait_was_announced,
    watched_with,
)

# A call that straddles a minute: claimed late in the minute ACTION_TIME falls
# inside, and the write's answer back early in the next. The service restores
# its rows from the minute it acted in, which is the claim's.
_CLAIMED_LATE_IN_A_MINUTE = THE_ACTIONS_MINUTE + timedelta(seconds=58)
_EARLY_IN_THE_MINUTE_AFTER_THE_CLAIM_S = THE_FIRST_WHOLE_MINUTE + timedelta(seconds=1)

# Where the wait on `a_still_failing_window` ends, in seconds from the action:
# the one clear minute that window asks for is the first whole minute after the
# action, and it has ended a minute after it began.
_THE_STILL_FAILING_WINDOWS_DEADLINE_IN_SECONDS = (
    THE_FIRST_WHOLE_MINUTE + A_MINUTE - ACTION_TIME
).total_seconds()


@pytest.mark.unit
def test_a_service_that_returns_to_baseline_confirms_the_hypothesis() -> None:
    Scenario() \
        .given(
            the_service_recovers := a_recovered_window()
        ) \
        .when(
            lambda: what_watching_the_service_settled(*watched_with(
                metrics_reading(the_service_recovers),
                an_action_in_force_at_once,
                now=a_clock_frozen_at(ACTION_TIME)
            ))
        ) \
        .then(
            the_verdict_is(Verdict.CONFIRMED)
        )


@pytest.mark.unit
def test_a_service_still_departing_when_the_time_allowed_runs_out_is_refuted() -> None:
    # An expired verification is refuted rather than an error: the action was
    # taken and the service was still at the incident's level when the wait
    # ran out, which is exactly what refuted means. Said as that, rather than
    # as a service that "did not recover": the brief carries the sentence, and
    # a refutation that does not say what was judged is no evidence a reader
    # can weigh.
    Scenario() \
        .given(
            the_service_never_recovers := a_still_failing_window()
        ) \
        .when(
            lambda: what_watching_the_service_settled(*watched_with(
                metrics_reading(the_service_never_recovers),
                an_action_in_force_at_once,
                now=a_clock_that_runs_out_after_one_look(ACTION_TIME)
            ))
        ) \
        .then(all_of(
            the_verdict_is(Verdict.REFUTED),
            the_reason_mentions("the service was still at the incident's level when the "
                                "verification wait ran out"),
            the_reason_does_not_mention("did not recover")
        ))


@pytest.mark.unit
def test_the_verdict_waits_for_a_minute_that_began_after_the_action() -> None:
    # The newest bucket covers the minute in progress, aggregated over the
    # seconds elapsed so far - mostly pre-action seconds. A verdict read off
    # that minute describes the incident, not the mitigation.
    Scenario() \
        .given(
            fetch_metrics := metrics_recovering_only_after_the_action()
        ) \
        .when(
            lambda: what_watching_the_service_settled(*watched_with(
                fetch_metrics,
                an_action_in_force_at_once,
                now=a_clock_frozen_at(ACTION_TIME)
            ))
        ) \
        .then(all_of(
            the_service_was_looked_at(fetch_metrics, times=2),
            the_verdict_is(Verdict.CONFIRMED)
        ))


@pytest.mark.unit
def test_a_look_with_no_minute_since_the_action_says_it_saw_none() -> None:
    # Nothing has answered yet, so the look has no level to report - "still at
    # the incident's level" said there states what nothing measured.
    Scenario() \
        .given(
            published := a_page_listening()
        ) \
        .when(
            lambda: what_watching_the_service_settled(*watched_with(
                metrics_recovering_only_after_the_action(),
                an_action_in_force_at_once,
                publisher=published.append,
                now=a_clock_frozen_at(ACTION_TIME)
            ))
        ) \
        .then(
            the_looks_saw_no_minute(published, expected=(True, False))
        )


@pytest.mark.unit
def test_a_wait_that_never_read_the_service_reaches_no_verdict() -> None:
    # A verdict is a measurement, and here there is none. Every read failing is
    # not a rare shape: the load that makes the read tier time out is the
    # polling that feeds this loop, so it lasts as long as the window does, and
    # the window can run out with not one reading taken in it.
    #
    # Not `REFUTED`, and not only because the word is wrong. `REFUTED` marks the
    # hypothesis tested, puts the change back and hands the walk to the next
    # candidate - so a mitigation that worked is undone, the shop is broken
    # again, and the explanation that was right is struck off, all on nothing
    # anybody measured. Both times this was seen against the real stack the
    # service had in fact recovered.
    #
    # `ESCALATED` already means what happened: no verdict was reached at all,
    # and what to do about a service nobody could read is a person's decision.
    Scenario() \
        .when(
            lambda: what_watching_the_service_settled(*watched_with(
                a_read_that_never_answers(),
                an_action_in_force_at_once,
                now=a_clock_that_runs_out_after_one_look(ACTION_TIME)
            ))
        ) \
        .then(
            the_verdict_is(Verdict.ESCALATED)
        )


@pytest.mark.unit
def test_the_wait_lasts_as_long_as_the_recovery_it_waits_for_must_hold() -> None:
    # How long to watch was the one figure in the recovery path that was picked
    # rather than measured, and a constant is wrong in the direction that costs
    # most: a service failing one minute in five has to hold five clear minutes
    # before anybody may say it recovered, and three minutes of watching cannot
    # see them. The wait ran out first every time, so the verdict was reached
    # before the evidence that would decide it could exist.
    #
    # So the wait ends where the rule it is waiting on says it may: the moment
    # the last minute a recovery could be shown in has finished. This window's
    # rhythm asks for five clear minutes from 11:11, which ends at 11:16, where
    # the configured three minutes ended at 11:13:30.
    #
    # The claim is the second look. Its reading is taken at 11:14 - past the
    # constant, inside what the rhythm asks for - and a wait still bounded by the
    # setting would have refuted before taking it. The service never does
    # recover, so the verdict is the same word either way; what changed is when
    # it was reached, which is the whole of the defect.
    Scenario() \
        .given(
            published := a_page_listening(),
            the_service_keeps_flapping := a_window_that_keeps_flapping(),
            past_the_configured_wait := A_SHORT_WAIT_IN_SECONDS + 30,
            past_the_wait_its_rhythm_asks_for := A_SHORT_WAIT_IN_SECONDS * 4,
            # 11:10:30 to 11:11 is thirty seconds, and the five clear minutes
            # this window asks for end at 11:16.
            the_wait_the_flap_earns := 30 + 5 * 60
        ) \
        .when(
            lambda: what_watching_the_service_settled(*watched_with(
                metrics_reading(the_service_keeps_flapping),
                an_action_in_force_at_once,
                settings=some_mitigation_settings(),
                publisher=published.append,
                now=a_clock_reading_at(
                    ACTION_TIME,
                    past_the_configured_wait,
                    past_the_wait_its_rhythm_asks_for
                )
            ))
        ) \
        .then(all_of(
            the_verdict_is(Verdict.REFUTED),
            the_looks_published_number(published, 2),
            the_wait_allowed(published, the_wait_the_flap_earns)
        ))


@pytest.mark.unit
def test_an_incident_with_no_rhythm_is_given_the_one_clear_minute_it_needs() -> None:
    # The same derivation in the other direction, and the one nearly every
    # incident takes: a departure that persisted and was acted on asks for a
    # single clear minute, so the wait ends when that minute has finished -
    # ninety seconds from an action at 11:10:30, where the constant said a
    # hundred and eighty.
    #
    # Worth a test of its own because it is the half that pays for itself. Every
    # refuted candidate in every walk waited out the whole constant, and the
    # ordinary case is now bounded by the minute the verdict is read off rather
    # than by a figure sized for the worst case anybody imagined.
    Scenario() \
        .given(
            published := a_page_listening(),
            the_service_never_recovers := a_still_failing_window(),
            # 11:10:30 to 11:11 is thirty seconds, and the one clear minute this
            # window asks for ends at 11:12.
            the_wait_a_step_incident_earns := 30 + 60
        ) \
        .when(
            lambda: what_watching_the_service_settled(*watched_with(
                metrics_reading(the_service_never_recovers),
                an_action_in_force_at_once,
                settings=some_mitigation_settings(),
                publisher=published.append,
                now=a_clock_that_runs_out_after_one_look(ACTION_TIME)
            ))
        ) \
        .then(all_of(
            the_verdict_is(Verdict.REFUTED),
            the_wait_allowed(published, the_wait_a_step_incident_earns)
        ))


@pytest.mark.unit
def test_a_source_that_reports_a_minute_late_is_waited_for_a_minute_longer() -> None:
    # A source that reports a minute only once it has ended - Prometheus, read
    # at the end of each minute - hands over the minute a recovery shows in a
    # minute after it happened. A wait ending as that minute ends would end
    # before the reading that decides it could arrive, and refute the action
    # that worked: which is what the first run against such a source did to a
    # rollback. So the wait allows the lag on top of what the recovery needs.
    Scenario() \
        .given(
            published := a_page_listening(),
            the_service_never_recovers := a_still_failing_window(),
            a_source_a_minute_late := 1,
            # 11:10:30 to 11:11 is thirty seconds, the one clear minute ends at
            # 11:12, and its reading arrives a minute after that.
            the_wait_a_late_reading_earns := 30 + 60 + 60
        ) \
        .when(
            lambda: what_watching_the_service_settled(*watched_with(
                metrics_reading(the_service_never_recovers),
                an_action_in_force_at_once,
                reporting_lag_minutes=a_source_a_minute_late,
                publisher=published.append,
                now=a_clock_that_runs_out_after_one_look(ACTION_TIME)
            ))
        ) \
        .then(all_of(
            the_verdict_is(Verdict.REFUTED),
            the_wait_allowed(published, the_wait_a_late_reading_earns)
        ))


@pytest.mark.unit
def test_a_service_that_has_not_recovered_yet_is_published_as_not_recovered() -> None:
    # "Checked, and it is still bad" is the ordinary case for most of a wait,
    # and reporting only recovery would make a refuted action's whole
    # verification invisible.
    Scenario() \
        .given(
            published := a_page_listening()
        ) \
        .when(
            lambda: what_watching_the_service_settled(*watched_with(
                metrics_reading(a_still_failing_window()),
                an_action_in_force_at_once,
                publisher=published.append,
                now=a_clock_that_runs_out_after_one_look(ACTION_TIME)
            ))
        ) \
        .then(
            each_look_reported(published, recoveries=(False,))
        )


@pytest.mark.unit
def test_a_service_that_came_back_before_the_action_is_recorded_at_that_minute() -> None:
    # The minute recorded is a fact about the service, so it is neither the
    # minute Argus acted in nor the minute it stopped watching. Here the shop
    # came back at 11:08 on its own and the action followed at 11:10:30, so a
    # record reading 11:11 would credit the action with a recovery that preceded
    # it - the false attribution nothing in the account can show today.
    the_minute_it_came_back = the_first_calm_minute_after_the_failure(
        a_window_recovered_before_the_action()
    )

    Scenario() \
        .given(
            published := a_page_listening()
        ) \
        .when(
            lambda: what_watching_the_service_settled(*watched_with(
                metrics_reading(a_window_recovered_before_the_action()),
                an_action_in_force_at_once,
                publisher=published.append,
                now=a_clock_frozen_at(ACTION_TIME)
            ))
        ) \
        .then(all_of(
            the_verdict_is(Verdict.CONFIRMED),
            the_recovery_was_recorded_at(published, the_minute_it_came_back)
        ))


@pytest.mark.unit
def test_a_recovery_is_recorded_after_the_minute_the_incident_began() -> None:
    # On a service that flapped before this incident, the first persisted run in
    # the window is the earlier episode, and its end is a recovery from an
    # incident that had not yet begun - credited to an action taken minutes
    # later. Where the incident began was decided by the investigation, and the
    # recovery is looked for after it.
    window = a_window_that_flapped_before_the_incident()
    the_incident_began = dated_from(window[THE_INCIDENTS_FIRST_MINUTE])
    the_minute_it_came_back = to_iso(
        window[THE_INCIDENTS_FIRST_MINUTE + 3].bucket_id
    )

    Scenario() \
        .given(
            published := a_page_listening()
        ) \
        .when(
            lambda: what_watching_the_service_settled(*watched_with(
                metrics_reading(window),
                an_action_in_force_at_once,
                publisher=published.append,
                incident_began=the_incident_began,
                now=a_clock_frozen_at(ACTED_IN_THE_INCIDENTS_LAST_MINUTE)
            ))
        ) \
        .then(all_of(
            the_verdict_is(Verdict.CONFIRMED),
            the_recovery_was_recorded_at(published, the_minute_it_came_back)
        ))


@pytest.mark.unit
def test_a_service_whose_memory_was_reclaimed_confirms_the_restart() -> None:
    # Both halves of the answer. Either alone is ambiguous: traffic moving on
    # eases the symptoms of a service nothing was done to, and a heap that fell
    # says only that a process restarted, not that the incident is over.
    Scenario() \
        .given(
            the_heap_came_back_down := a_window_where_memory_was_reclaimed()
        ) \
        .when(
            lambda: what_watching_the_service_settled(*watched_with(
                metrics_reading(the_heap_came_back_down),
                an_action_in_force_at_once,
                action=A_RESTART,
                now=a_clock_frozen_at(ACTION_TIME)
            ))
        ) \
        .then(
            the_verdict_is(Verdict.CONFIRMED)
        )


@pytest.mark.unit
def test_a_restart_whose_memory_never_fell_is_refuted_though_the_symptoms_eased() -> None:
    # The case the recovery check grew a third signal for. On latency and
    # errors alone this confirms the moment the failing traffic moves on - with
    # the heap still where the leak left it, and the process that has been
    # accumulating since before the incident still the one serving.
    Scenario() \
        .given(
            the_heap_stayed_up := a_window_where_memory_never_fell()
        ) \
        .when(
            lambda: what_watching_the_service_settled(*watched_with(
                metrics_reading(the_heap_stayed_up),
                an_action_in_force_at_once,
                action=A_RESTART,
                now=a_clock_that_runs_out_after_one_look(ACTION_TIME)
            ))
        ) \
        .then(
            the_verdict_is(Verdict.REFUTED)
        )


@pytest.mark.unit
def test_a_deployment_that_recovered_after_a_rollback_confirms_it() -> None:
    Scenario() \
        .when(
            lambda: what_watching_the_service_settled(*watched_with(
                metrics_reading(a_recovered_window()),
                an_action_in_force_at_once,
                action=A_ROLLBACK,
                now=a_clock_that_runs_out_after_one_look(ACTION_TIME)
            ))
        ) \
        .then(
            the_verdict_is(Verdict.CONFIRMED)
        )


@pytest.mark.unit
def test_a_service_nobody_could_see_is_refuted_when_the_readings_never_return() -> None:
    # Nothing was seen between the onset and the action, and nothing is seen after
    # it either. The action did not restore the sight, which is what it was for, so
    # it is refuted on a measurement rather than on silence: the window was read
    # every pass and carried no minute of the incident at all.
    Scenario() \
        .given(
            the_readings_never_come_back := a_window_that_stops_at_the_onset()
        ) \
        .when(
            lambda: what_watching_the_service_settled(*watched_with(
                metrics_reading(the_readings_never_come_back),
                an_action_in_force_at_once,
                action=A_FLAG_REVERT, onset=THE_ONSET,
                now=a_clock_that_runs_out_after_one_look(ACTION_TIME)
            ))
        ) \
        .then(
            the_verdict_is(Verdict.REFUTED)
        )


@pytest.mark.unit
def test_a_blind_spot_is_not_refuted_before_the_readings_have_had_a_chance() -> None:
    # The first pass of every blind spot, and the one the suite never covered.
    # The minute a verdict is read from is the minute *after* the change arrived,
    # and on the first look that minute has not finished - so the rule that
    # confirms a restored sight cannot answer yet, whatever the action achieved.
    #
    # What must not happen is that the wait settles anyway. A departure is a fact
    # about levels, and this window has none to be about: its minutes are absent
    # rather than calm, which is the whole of what the mode is. Refuting here
    # undoes the revert, blinds the shop again, and strikes off the one cause
    # that was right - on the strength of a window that could not have shown
    # anything yet.
    #
    # Asserted three ways, because the verdict alone would not say which rule
    # reached it. The service is looked at twice, so the loop went round rather
    # than settling; the detail names the sight returning; and it does not name
    # the departure rule, which is the one that must not have decided this.
    Scenario() \
        .given(
            the_readings_come_back_late := (
                metrics_whose_readings_return_on_the_second_look()
            )
        ) \
        .when(
            lambda: what_watching_the_service_settled(*watched_with(
                the_readings_come_back_late,
                an_action_in_force_at_once,
                action=A_FLAG_REVERT, onset=THE_ONSET,
                now=a_clock_frozen_at(ACTION_TIME)
            ))
        ) \
        .then(all_of(
            the_verdict_is(Verdict.CONFIRMED),
            the_service_was_looked_at(the_readings_come_back_late, times=2),
            the_reason_mentions("could be read again"),
            the_reason_does_not_mention("ever departed")
        ))


@pytest.mark.unit
def test_a_look_answering_after_the_deadline_it_was_asked_before_is_not_the_last() -> None:
    # What CI met on a monitoring blind spot. The shop was slow to answer the
    # first look after the rollback, and the answer came back past the deadline.
    # The window it carried was the shop as it stood when it was asked, before
    # the minute a verdict is read from had begun - so judged by when it
    # arrived, the rollback was refuted on a window that could not yet have
    # shown it working, and put back.
    Scenario() \
        .given(
            the_reads := ReadsThatTakeAnHour(ACTION_TIME),
            the_readings_come_back_slowly := the_reads.reading_the_service(
                a_window_that_stops_at_the_onset(),
                a_window_whose_readings_return_at(CALM_RATE)
            )
        ) \
        .when(
            lambda: what_watching_the_service_settled(*watched_with(
                the_readings_come_back_slowly,
                an_action_in_force_at_once,
                action=A_ROLLBACK, onset=THE_ONSET,
                now=the_reads.now
            ))
        ) \
        .then(all_of(
            the_verdict_is(Verdict.CONFIRMED),
            the_service_was_looked_at(the_readings_come_back_slowly, times=2)
        ))


@pytest.mark.unit
def test_a_read_failing_after_the_deadline_it_was_asked_before_is_not_the_last_look() -> None:
    # A failed read costs its pass and nothing more, and a pass asked in time is
    # one the wait was owed. Judged by when the failure came back, a read that
    # timed out across the deadline ended the wait, and the look after it was
    # never taken.
    dont_care_failure = "the service could not be read"

    Scenario() \
        .given(
            the_reads := ReadsThatTakeAnHour(ACTION_TIME),
            the_first_read_fails_slowly := the_reads.reading_the_service(
                AReadThatFailed(dont_care_failure),
                a_recovered_window()
            )
        ) \
        .when(
            lambda: what_watching_the_service_settled(*watched_with(
                the_first_read_fails_slowly,
                an_action_in_force_at_once,
                now=the_reads.now
            ))
        ) \
        .then(all_of(
            the_verdict_is(Verdict.CONFIRMED),
            the_service_was_looked_at(the_first_read_fails_slowly, times=2)
        ))


@pytest.mark.unit
def test_a_look_failing_at_the_deadline_is_taken_again_and_the_one_that_lands_decides() -> None:
    # The deadline is where the minutes a recovery would show in have all been
    # reported, so a look before it that finds the service still failing is too
    # early to rule a recovery out. A look that timed out at the deadline left
    # only those, and the wait refuted on the last of them - putting back a
    # change whose recovery the next look read. A look at the deadline is owed,
    # and one that fails is taken again.
    some_seconds_in = 10
    the_deadline = _THE_STILL_FAILING_WINDOWS_DEADLINE_IN_SECONDS

    Scenario() \
        .given(
            the_reads := the_service_read_in_turn(
                a_still_failing_window(),
                AReadThatFailed(DONT_CARE_READ_FAILURE),
                a_recovered_window()
            )
        ) \
        .when(
            lambda: what_watching_the_service_settled(*watched_with(
                the_reads,
                an_action_in_force_at_once,
                settings=some_mitigation_settings(),
                now=a_clock_reading_at(ACTION_TIME, some_seconds_in, the_deadline,
                                       the_deadline + some_seconds_in)
            ))
        ) \
        .then(all_of(
            the_verdict_is(Verdict.CONFIRMED),
            the_service_was_looked_at(the_reads, times=3)
        ))


@pytest.mark.unit
def test_a_service_unread_from_its_deadline_as_long_as_a_read_may_wait_is_not_refuted() -> None:
    # The look owed at the deadline never landed, so nothing measured the
    # minutes a recovery would show in - and the looks before it were too early
    # to rule one out. Refuting puts back a change that may have worked on a
    # measurement nobody took, so this is no verdict, as a wait that never read
    # the service at all is. How long a read may go unanswered is the
    # configured wait, the one bound there is for a service that will not answer.
    some_seconds_in = 10
    the_deadline = _THE_STILL_FAILING_WINDOWS_DEADLINE_IN_SECONDS

    Scenario() \
        .when(
            lambda: what_watching_the_service_settled(*watched_with(
                the_service_read_in_turn(
                    a_still_failing_window(),
                    AReadThatFailed(DONT_CARE_READ_FAILURE)
                ),
                an_action_in_force_at_once,
                settings=some_mitigation_settings(),
                now=a_clock_reading_at(ACTION_TIME, some_seconds_in, the_deadline,
                                       the_deadline + A_SHORT_WAIT_IN_SECONDS)
            ))
        ) \
        .then(all_of(
            the_verdict_is(Verdict.ESCALATED),
            the_reason_mentions("could not be read once the time allowed had run out")
        ))


@pytest.mark.unit
def test_the_minute_the_action_fell_inside_is_not_evidence_the_sight_was_there() -> None:
    # Whether this incident's own minutes were ever published is measured over
    # the span from the onset to the action, and this is the case that says where
    # the span ends. The rollback restores the reporting, so the minute it landed
    # in is the first to carry a row again - and that row exists *because* the
    # action worked. Counted as evidence the sight was never absent, it overturns
    # the measurement with the action's own effect and the incident is then judged
    # on levels it does not have.
    #
    # Asserted as which rule answered rather than as the verdict alone, because
    # the verdict here is reachable two ways: the rows come back calm, so a window
    # read a minute later would also confirm on levels. A case that asserted
    # `CONFIRMED` and nothing else would go green down that road while the span
    # was still measured wrongly, which is how this survived an e2e suite.
    Scenario() \
        .given(
            the_rows_return_as_the_action_lands := (
                metrics_whose_rows_return_in_the_actions_own_minute()
            )
        ) \
        .when(
            lambda: what_watching_the_service_settled(*watched_with(
                the_rows_return_as_the_action_lands,
                an_action_in_force_at_once,
                action=A_ROLLBACK,
                acted_from=CLAIMED_AT,
                onset=THE_ONSET,
                now=a_clock_frozen_at(ACTION_TIME)
            ))
        ) \
        .then(all_of(
            the_verdict_is(Verdict.CONFIRMED),
            the_service_was_looked_at(the_rows_return_as_the_action_lands, times=2),
            the_reason_mentions("could be read again"),
            the_reason_does_not_mention("ever departed"),
            the_reason_does_not_mention("no longer at the incident's level")
        ))


@pytest.mark.unit
def test_rows_restored_in_the_minute_before_the_write_answered_are_not_evidence_the_sight_was_there(
) -> None:
    # What CI met. The action was claimed in the minute the shop then rolled back
    # in, and the shop restarts its rows from that minute - but the write's
    # answer came back in the next one. Dated by the answer, the restored minute
    # sat before the action, read as the sight being there, and the rollback was
    # refuted on its first look for a window that never departed. Dated from the
    # claim, written before the write was sent, it is the action's own.
    the_rows_return_from_the_claim_s_minute = _metrics_whose_rows_return_from_the_claim_s_minute()

    Scenario() \
        .given(
            the_rows_return_from_the_claim_s_minute
        ) \
        .when(
            lambda: what_watching_the_service_settled(*watched_with(
                the_rows_return_from_the_claim_s_minute,
                an_action_in_force_at_once,
                action=A_ROLLBACK,
                acted_from=_CLAIMED_LATE_IN_A_MINUTE,
                onset=THE_ONSET,
                now=a_clock_frozen_at(_EARLY_IN_THE_MINUTE_AFTER_THE_CLAIM_S)
            ))
        ) \
        .then(all_of(
            the_verdict_is(Verdict.CONFIRMED),
            the_service_was_looked_at(the_rows_return_from_the_claim_s_minute, times=2),
            the_reason_mentions("could be read again"),
            the_reason_does_not_mention("ever departed")
        ))


@pytest.mark.unit
def test_rows_between_the_onset_and_the_minute_the_action_is_dated_from_are_the_sight_there(
) -> None:
    # The other side of the line above: dating the action from its claim moves
    # where the span ends, not whether it is asked. A row inside it is the
    # incident being watched, so a window that never departed is refuted on its
    # first look, as it always was.
    the_sight_was_there = _metrics_read_after_the_onset_and_before_the_claim_s_minute()

    Scenario() \
        .given(
            the_sight_was_there
        ) \
        .when(
            lambda: what_watching_the_service_settled(*watched_with(
                the_sight_was_there,
                an_action_in_force_at_once,
                action=A_FLAG_REVERT,
                acted_from=_CLAIMED_LATE_IN_A_MINUTE,
                onset=THE_ONSET,
                # One look and no more: a wait that took this window for a blind
                # spot would otherwise wait on it for ever.
                now=a_clock_that_runs_out_after_one_look(_EARLY_IN_THE_MINUTE_AFTER_THE_CLAIM_S)
            ))
        ) \
        .then(all_of(
            the_verdict_is(Verdict.REFUTED),
            the_service_was_looked_at(the_sight_was_there, times=1),
            the_reason_mentions("ever departed")
        ))


@pytest.mark.unit
def test_the_look_that_sees_a_blind_spot_read_again_is_said_with_when_its_rows_resumed() -> None:
    # The look that confirmed was the one look never said: the page went from
    # "no new minute read yet" straight to the verdict, and nothing recorded which
    # minute came back - though the rows coming back are this incident's recovery.
    # Dated by the first row after the onset, which is 11:10, the minute the
    # rollback fell inside, and not 11:11, the minute the verdict is read from:
    # when the rows returned is a fact about the service.
    the_minute_the_rows_resumed = to_iso(the_minute(ACTION_TIME))

    Scenario() \
        .given(
            published := a_page_listening()
        ) \
        .when(
            lambda: what_watching_the_service_settled(*watched_with(
                metrics_whose_rows_return_in_the_actions_own_minute(),
                an_action_in_force_at_once,
                action=A_ROLLBACK,
                acted_from=CLAIMED_AT,
                publisher=published.append,
                onset=THE_ONSET,
                now=a_clock_frozen_at(ACTION_TIME)
            ))
        ) \
        .then(all_of(
            the_verdict_is(Verdict.CONFIRMED),
            each_look_reported(published, recoveries=(False, True)),
            _the_last_look_saw_the_rows_back_at(published, the_minute_the_rows_resumed)
        ))


@pytest.mark.unit
def test_the_wait_on_a_blind_spot_waits_for_its_metrics_to_be_read_again() -> None:
    # No level was read while its minutes were missing, so none is left to be
    # still at: said as one, the wait promised a reading nobody took, and the
    # look that settles it asks whether the metrics can be read again.
    Scenario() \
        .given(
            published := a_page_listening()
        ) \
        .when(
            lambda: what_watching_the_service_settled(*watched_with(
                metrics_whose_rows_return_in_the_actions_own_minute(),
                an_action_in_force_at_once,
                action=A_FLAG_REVERT,
                acted_from=CLAIMED_AT,
                publisher=published.append,
                onset=THE_ONSET,
                now=a_clock_frozen_at(ACTION_TIME)
            ))
        ) \
        .then(
            _the_wait_waits_for_its_metrics_to_be_read_again(published, expected=True)
        )


@pytest.mark.unit
def test_the_wait_on_a_service_that_was_watched_waits_for_a_level() -> None:
    Scenario() \
        .given(
            published := a_page_listening()
        ) \
        .when(
            lambda: what_watching_the_service_settled(*watched_with(
                metrics_reading(a_recovered_window()),
                an_action_in_force_at_once,
                publisher=published.append,
                now=a_clock_frozen_at(ACTION_TIME)
            ))
        ) \
        .then(
            _the_wait_waits_for_its_metrics_to_be_read_again(published, expected=False)
        )


@pytest.mark.unit
def test_readings_returning_confirms_the_action_that_restored_them() -> None:
    # The sight came back, which is the whole of what the action was for. Confirmed
    # on the minutes existing rather than on their levels - they happen to be calm
    # here, and the next case is the one that proves the levels are not what
    # decided it. Calm, they are no finding, and none is reported.
    no_departure_is_reported = "depart from the service's baseline"

    Scenario() \
        .given(
            the_readings_come_back := a_window_whose_readings_return_at(CALM_RATE)
        ) \
        .when(
            lambda: what_watching_the_service_settled(*watched_with(
                metrics_reading(the_readings_come_back),
                an_action_in_force_at_once,
                acted_from=CLAIMED_AT, onset=THE_ONSET,
                now=a_clock_frozen_at(ACTION_TIME)
            ))
        ) \
        .then(all_of(
            the_verdict_is(Verdict.CONFIRMED),
            the_reason_does_not_mention(no_departure_is_reported)
        ))


@pytest.mark.unit
def test_readings_that_return_unwell_still_confirm_the_sight_was_restored() -> None:
    # The case the levels rule gets wrong. The minutes came back departed - the
    # shop is unwell for some reason nobody could have seen until now, because
    # until now nobody could see anything. Judged on levels this refutes, which
    # undoes the revert, blinds the shop again, and strikes off the one cause that
    # was right. What was mitigated was the blindness, and the blindness is over.
    #
    # Confirmed, and the departure said beside it rather than swallowed: the
    # first anybody has seen of those minutes is this walk, so a verdict that
    # stayed silent about them would close the incident on a shop still unwell.
    the_departure_is_reported = "depart from the service's baseline"

    Scenario() \
        .given(
            the_readings_come_back_bad := a_window_whose_readings_return_at(
                FAILING_RATE
            )
        ) \
        .when(
            lambda: what_watching_the_service_settled(*watched_with(
                metrics_reading(the_readings_come_back_bad),
                an_action_in_force_at_once,
                acted_from=CLAIMED_AT, onset=THE_ONSET,
                now=a_clock_frozen_at(ACTION_TIME)
            ))
        ) \
        .then(all_of(
            the_verdict_is(Verdict.CONFIRMED),
            the_reason_mentions(the_departure_is_reported)
        ))


@pytest.mark.unit
def test_a_departure_from_before_the_blind_spot_is_not_reported_as_what_the_sight_came_back_to(
) -> None:
    # The service wobbled for two minutes long before the blind spot began, and
    # came back calm. The only departure in the window is that old one, and it
    # says nothing about the minutes the sight returned to - so the verdict
    # carries no finding about them.
    no_departure_is_reported = "depart from the service's baseline"
    a_wobble_begins = 2
    a_wobble_lasts = some_thresholds().persistence_minutes
    returned = CALM_MINUTES + FAILING_MINUTES
    the_calm_minutes_before = {minute: CALM_RATE for minute in range(CALM_MINUTES)}
    the_wobble = {minute: FAILING_RATE
                  for minute in range(a_wobble_begins, a_wobble_begins + a_wobble_lasts)}

    Scenario() \
        .given(
            the_readings_come_back_calm := a_window_of_minutes(
                the_calm_minutes_before | the_wobble
                | {returned: CALM_RATE, returned + 1: CALM_RATE}
            )
        ) \
        .when(
            lambda: what_watching_the_service_settled(*watched_with(
                metrics_reading(the_readings_come_back_calm),
                an_action_in_force_at_once,
                thresholds=some_thresholds(),
                acted_from=CLAIMED_AT,
                onset=THE_ONSET,
                now=a_clock_frozen_at(ACTION_TIME)
            ))
        ) \
        .then(all_of(
            the_verdict_is(Verdict.CONFIRMED),
            the_reason_does_not_mention(no_departure_is_reported)
        ))


@pytest.mark.unit
def test_an_onset_whose_minutes_were_all_read_is_judged_on_the_levels_as_before() -> None:
    # The guard that keeps the rule vacuous everywhere else. An incident may carry
    # a stated onset and still have been watched throughout - silent data
    # corruption is exactly that, a window with every minute present and flat - and
    # such an incident is judged on its levels as it always was. What selects the
    # new rule is the minutes being missing, never the onset being stated.
    Scenario() \
        .given(
            the_service_never_recovers := a_still_failing_window()
        ) \
        .when(
            lambda: what_watching_the_service_settled(*watched_with(
                metrics_reading(the_service_never_recovers),
                an_action_in_force_at_once,
                acted_from=CLAIMED_AT, onset=THE_ONSET,
                now=a_clock_that_runs_out_after_one_look(ACTION_TIME)
            ))
        ) \
        .then(
            the_verdict_is(Verdict.REFUTED)
        )


def _metrics_whose_rows_return_from_the_claim_s_minute() -> MagicMock:
    """A blind spot whose rows come back from the minute the action was claimed
    in, though the write answered in the next.

    The first look carries the claim's minute and nothing after it: whatever it
    holds, the minute a verdict is read from - the first that wholly followed
    the answer - is not there yet. The second carries the answer's minute and
    that one.
    """
    the_blind_minutes = {minute: CALM_RATE for minute in range(CALM_MINUTES)}
    # Offsets rather than instants, derived from the window's shape so they move
    # with it: the minute ACTION_TIME falls inside, which is the claim's, the one
    # the answer came back in, and the first that wholly followed the answer.
    claimed_in = CALM_MINUTES + FAILING_MINUTES - 1
    answered_in = claimed_in + 1
    first_whole = answered_in + 1

    fetch_metrics: MagicMock = create_autospec(ReadTheService, instance=True)
    fetch_metrics.side_effect = [
        a_window_of_minutes(the_blind_minutes | {claimed_in: CALM_RATE}),
        a_window_of_minutes(the_blind_minutes | {claimed_in: CALM_RATE,
                                                 answered_in: CALM_RATE,
                                                 first_whole: CALM_RATE})
    ]

    return fetch_metrics


def _metrics_read_after_the_onset_and_before_the_claim_s_minute() -> MagicMock:
    """A window the incident was watched through, never departing: a calm row
    after the onset and before the minute the action was claimed in, and the
    claim's minute itself."""
    the_calm_minutes = {minute: CALM_RATE for minute in range(CALM_MINUTES)}
    # The minute after the onset's, and the claim's.
    watched_in = CALM_MINUTES + 1
    claimed_in = CALM_MINUTES + FAILING_MINUTES - 1

    fetch_metrics: MagicMock = create_autospec(ReadTheService, instance=True)
    fetch_metrics.side_effect = [
        a_window_of_minutes(the_calm_minutes | {watched_in: CALM_RATE, claimed_in: CALM_RATE})
    ]

    return fetch_metrics


@pytest.mark.unit
def test_a_discard_is_confirmed_by_its_receipt_where_no_series_ever_moved() -> None:
    # The third way an attempt is settled, and the only one available here. No
    # series departed, so there is nothing to have recovered from and nothing a
    # level could show coming back down - and the store's own count is a
    # statement about the world rather than a platform's acknowledgement.
    #
    # The clock is frozen on purpose: a receipt is in hand the moment the action
    # returns, so a verdict that needed the wait to run out would be waiting on a
    # window that can never answer.
    Scenario() \
        .when(
            lambda: what_watching_the_service_settled(*watched_with(
                metrics_reading(a_window_that_never_departed()),
                an_action_in_force_at_once,
                action=A_DISCARD,
                now=a_clock_frozen_at(ACTION_TIME)
            ))
        ) \
        .then(all_of(
            the_verdict_is(Verdict.CONFIRMED),
            the_reason_does_not_mention("no longer at the incident's level")
        ))


@pytest.mark.unit
def test_a_discard_is_confirmed_by_its_receipt_where_nothing_is_published() -> None:
    # The case above asked this of a window whose series were flat. This asks it
    # of the window a service in this state actually serves: none at all. An
    # incident that moves no series is an incident nothing publishes minutes
    # about, and a window with no minutes in it is not a window that disagrees -
    # it is a window with nothing to say.
    #
    # Read as disagreement, it refuted the one kind of action whose own answer
    # settles it. The slice from the onset up to the action is empty, so the
    # sight read as absent for a service that is fully observed, and the receipt
    # sat behind that measurement and was never reached. The onset is stated
    # because stating it is what makes the slice askable at all: an undated
    # incident takes the other path, which is why five discard cases and a green
    # suite never saw this.
    Scenario() \
        .when(
            lambda: what_watching_the_service_settled(*watched_with(
                metrics_reading([]),
                an_action_in_force_at_once,
                action=A_DISCARD, onset=THE_ONSET,
                now=a_clock_that_runs_out_after_one_look(ACTION_TIME)
            ))
        ) \
        .then(all_of(
            the_verdict_is(Verdict.CONFIRMED),
            # What confirmed it, and not merely that something did. Every minute
            # of a window holding no departure counts as recovered, so the
            # recovery rule reaches CONFIRMED here too - a case asserting the
            # verdict alone would stay green with the receipt still gated, which
            # is the hole this closes rather than the one it reports.
            the_reason_mentions("the store reported what it removed"),
            the_reason_does_not_mention("no longer at the incident's level")
        ))


@pytest.mark.unit
def test_a_restart_is_not_confirmed_by_a_window_nobody_published() -> None:
    # The guard on the case above, and why its rule still asks about the
    # departure instead of dropping the question. A restart reports that a
    # request was taken and nothing about what changed, so an empty window owes
    # it nothing: there is no receipt to settle it and no level to settle it
    # with, and confirming it would close an incident on no evidence at all.
    #
    # Asserted as "not confirmed" rather than as a verdict of its own, because
    # which of the other two it should be is a separate question about a window
    # that answered and said nothing - and pinning one here would make this case
    # fail when that question is answered.
    Scenario() \
        .when(
            lambda: what_watching_the_service_settled(*watched_with(
                metrics_reading([]),
                an_action_in_force_at_once,
                action=A_RESTART, onset=THE_ONSET,
                now=a_clock_that_runs_out_after_one_look(ACTION_TIME)
            ))
        ) \
        .then(all_of(
            _the_verdict_is_not(Verdict.CONFIRMED),
            the_reason_does_not_mention("the store reported what it removed")
        ))


@pytest.mark.unit
def test_a_restart_is_not_confirmed_by_a_window_that_never_departed() -> None:
    # The hole this whole change exists to close, and the one outcome worse than
    # escalating. A walk that read this incident as a leak restarts the shop,
    # reads a window that never departed, and - because every minute of such a
    # window counts as recovered - closes it `MITIGATED` with every page still
    # wrong. The restart reports nothing about what it changed, so there is no
    # receipt to settle it either, and the honest answer is that nothing here
    # confirms anything.
    Scenario() \
        .when(
            lambda: what_watching_the_service_settled(*watched_with(
                metrics_reading(a_window_that_never_departed()),
                an_action_in_force_at_once,
                action=A_RESTART,
                now=a_clock_that_runs_out_after_one_look(ACTION_TIME)
            ))
        ) \
        .then(all_of(
            _the_verdict_is_not(Verdict.CONFIRMED),
            the_reason_does_not_mention("no longer at the incident's level"),
            the_reason_does_not_mention("answer")
        ))


@pytest.mark.unit
def test_nothing_having_departed_is_not_said_of_a_memory_nobody_read() -> None:
    # Read by the next round of the investigation: told that nothing departed, it takes a
    # leak for ruled out.
    a_window = [bucket.model_copy(update={"memory_used_bytes": None})
                for bucket in a_window_that_never_departed()]

    Scenario() \
        .given(a_window) \
        .when(
            lambda: what_watching_the_service_settled(*watched_with(
                metrics_reading(a_window), an_action_in_force_at_once,
                action=A_RESTART,
                now=a_clock_that_runs_out_after_one_look(ACTION_TIME)
            ))
        ) \
        .then(all_of(
            the_verdict_is(Verdict.REFUTED),
            the_reason_mentions("no improvement for it to show - the memory in use was not "
                                "reported in every minute")
        ))


@pytest.mark.unit
def test_a_verdict_reached_on_the_actions_own_receipt_announces_no_wait() -> None:
    # The receipt settles the action on the first window that comes back, and
    # reads no minute to do it. Announced, the page said it was waiting "from
    # 15:04 - up to 104s" and gave the verdict 44 ms later, judged from no minute
    # at all.
    Scenario() \
        .given(
            published := a_page_listening()
        ) \
        .when(
            lambda: what_watching_the_service_settled(*watched_with(
                metrics_reading([]),
                an_action_in_force_at_once,
                action=A_DISCARD,
                publisher=published.append,
                onset=THE_ONSET,
                now=a_clock_that_runs_out_after_one_look(ACTION_TIME)
            ))
        ) \
        .then(all_of(
            the_verdict_is(Verdict.CONFIRMED),
            the_wait_was_announced(published, times=0)
        ))


@pytest.mark.unit
def test_a_verdict_on_a_window_that_never_departed_announces_no_wait() -> None:
    # The other verdict that reads no minute since the action: nothing departed,
    # so nothing could come back, and no wait was ever under way.
    Scenario() \
        .given(
            published := a_page_listening()
        ) \
        .when(
            lambda: what_watching_the_service_settled(*watched_with(
                metrics_reading(a_window_that_never_departed()),
                an_action_in_force_at_once,
                action=A_RESTART,
                publisher=published.append,
                now=a_clock_that_runs_out_after_one_look(ACTION_TIME)
            ))
        ) \
        .then(all_of(
            the_verdict_is(Verdict.REFUTED),
            the_wait_was_announced(published, times=0)
        ))


@pytest.mark.unit
def test_a_measured_onset_is_still_judged_on_the_levels_it_always_was() -> None:
    # The half that must not move. Everything above is about a window with no
    # departure in it; this is a window with one, and asking whether it holds a
    # departure changes nothing about how it is judged - the service left its
    # baseline, came back, and the verdict is read off that as it always was.
    Scenario() \
        .when(
            lambda: what_watching_the_service_settled(*watched_with(
                metrics_reading(a_recovered_window()),
                an_action_in_force_at_once,
                action=A_RESTART,
                now=a_clock_frozen_at(ACTION_TIME)
            ))
        ) \
        .then(all_of(
            the_verdict_is(Verdict.CONFIRMED),
            the_reason_mentions("the service was no longer at the incident's level"),
            the_reason_does_not_mention("baseline"),
            the_reason_is("the service was no longer at the incident's level")
        ))


def _an_older_episode(ended_ago: int) -> tuple[Stretch, ...]:
    """An hour of failing that ended `ended_ago` minutes before this incident."""
    an_hour = 60

    return (an_hour, FAILING), (ended_ago, CALM)


def _a_watch_of(incident: ALongIncident,
                *,
                reading: list[MetricBucket] | None = None,
                **instead: Unpack[Instead]) -> Handed:
    """What the watch is handed to judge `incident` at the look its deadline is
    owed, for an incident its metrics dated unless a case says otherwise. `reading` is what
    was read of its minutes, left out where all of them were."""
    window = reading if reading is not None else incident.minutes()
    acted_at = incident.the_action_was_at()
    known = Instead(acted_from=acted_at,
                    incident_began=dated_from(window[incident.its_first_minute()]))
    known.update(instead)

    return watched_with(metrics_reading(window), an_action_in_force_at_once,
                        now=a_clock_that_runs_out_after_one_look(acted_at), **known)


@pytest.mark.unit
@pytest.mark.parametrize("incident", [
    pytest.param(ALongIncident([(185, FAILING)], since=FAILING), id="failing for 185 minutes"),
    pytest.param(ALongIncident([(240, FAILING)], since=FAILING), id="failing for 240 minutes"),
    pytest.param(ALongIncident([(300, FAILING)], since=FAILING), id="failing for 300 minutes"),
    pytest.param(ALongIncident([(5, SLOW_AND_FAILING), (180, SLOW)], since=SLOW),
                 id="slow for 185 minutes, failing in the first five"),
    pytest.param(ALongIncident([(5, SLOW_AND_FAILING), (235, SLOW)], since=SLOW),
                 id="slow for 240 minutes, failing in the first five"),
    pytest.param(ALongIncident([(120, FAILING)], since=FAILING, before=_an_older_episode(50)),
                 id="failing for 120 minutes, and for an hour before that"),
    pytest.param(ALongIncident([(200, FAILING)], since=FAILING, before=_an_older_episode(50)),
                 id="failing for 200 minutes, and for an hour before that"),
    pytest.param(ALongIncident([(8, FAILING)], since=FAILING, window=26),
                 id="failing for 8 minutes of a short window")
])
def test_an_action_that_did_nothing_is_refuted_however_long_the_incident(
    incident: ALongIncident
) -> None:
    # Once an incident has held for about half the window, the window's quietest
    # half is minutes of the incident. Measured from that, nothing departed, every
    # minute read as recovered, and an action that did nothing was confirmed.
    Scenario() \
        .given(incident) \
        .when(lambda: what_watching_the_service_settled(*_a_watch_of(incident))) \
        .then(all_of(
            the_verdict_is(Verdict.REFUTED),
            the_reason_mentions("still at the incident's level")
        ))


@pytest.mark.unit
@pytest.mark.parametrize("incident", [
    pytest.param(ALongIncident([(330, FAILING)], since=CALM), id="failing for 330 minutes"),
    pytest.param(ALongIncident([(185, SLOW)], since=CALM), id="slow for 185 minutes"),
    pytest.param(ALongIncident([(240, SLOW)], since=CALM), id="slow for 240 minutes"),
    pytest.param(ALongIncident([(200, A_LITTLE_SLOW)], since=CALM),
                 id="a little slow for 200 minutes"),
    pytest.param(ALongIncident([(270, FAILING)], since=CALM, before=_an_older_episode(50)),
                 id="failing for 270 minutes, and for an hour before that"),
    pytest.param(ALongIncident([(8, FAILING)], since=CALM, window=26),
                 id="failing for 8 minutes of a short window")
])
def test_an_action_that_worked_is_confirmed_however_long_the_incident(
    incident: ALongIncident
) -> None:
    # The same blindness from the other side: in a window the incident fills, the
    # onset's own rule finds no departure at all, and an action that had ended the
    # incident was refuted for a service that "never departed" and put back.
    Scenario() \
        .given(incident) \
        .when(lambda: what_watching_the_service_settled(*_a_watch_of(incident))) \
        .then(the_verdict_is(Verdict.CONFIRMED))


@pytest.mark.unit
@pytest.mark.parametrize(("incident", "because"), [
    pytest.param(ALongIncident([(345, FAILING)], since=FAILING),
                 "too few minutes from before the incident", id="345 minutes, did nothing"),
    pytest.param(ALongIncident([(345, FAILING)], since=CALM),
                 "too few minutes from before the incident", id="345 minutes, worked"),
    pytest.param(ALongIncident([(20, FAILING)], since=FAILING, window=30),
                 "too few minutes from before the incident", id="a young service, did nothing"),
    pytest.param(ALongIncident([(20, FAILING)], since=CALM, window=30),
                 "too few minutes from before the incident", id="a young service, worked"),
    pytest.param(ALongIncident([(260, FAILING)], since=FAILING, before=_an_older_episode(15)),
                 "nothing in the minutes read now stands out",
                 id="260 minutes just after another incident, did nothing"),
    pytest.param(ALongIncident([(260, FAILING)], since=CALM, before=_an_older_episode(15)),
                 "nothing in the minutes read now stands out",
                 id="260 minutes just after another incident, worked"),
    pytest.param(ALongIncident([(240, FAILING)], since=FAILING, before=_an_older_episode(5)),
                 "as unsettled in the minutes before the incident",
                 id="240 minutes straight after another incident, did nothing"),
    pytest.param(ALongIncident([(240, FAILING)], since=CALM, before=_an_older_episode(5)),
                 "as unsettled in the minutes before the incident",
                 id="240 minutes straight after another incident, worked"),
    pytest.param(ALongIncident([(200, FAILING), (40, FAILING_AND_VERY_SLOW)], since=FAILING),
                 "part of what was wrong cleared",
                 id="a late slowness cleared and the errors did not"),
    pytest.param(ALongIncident([(170, HEAVY), (30, FAILING_AND_HEAVY)], since=HEAVY),
                 "part of what was wrong cleared",
                 id="the errors cleared and the memory did not"),
    pytest.param(ALongIncident([(45, HEAVY), (15, FAILING_AND_HEAVY)], since=HEAVY),
                 "part of what was wrong cleared",
                 id="the errors cleared and the memory, up for an hour, did not"),
    pytest.param(ALongIncident([(100, FAILING), (100, FAILING_AND_HEAVY)], since=HEAVY),
                 "part of what was wrong cleared",
                 id="errors for most of the window cleared, and the memory did not")
])
def test_a_window_that_cannot_say_whether_the_action_helped_is_handed_to_a_person(
    incident: ALongIncident, because: str
) -> None:
    # A verdict either way here is a guess: confirmed closes an incident that may
    # be going on, and refuted puts back a change that may have ended it. The
    # person it goes to is told what could not be told.
    Scenario() \
        .given(incident) \
        .when(lambda: what_watching_the_service_settled(*_a_watch_of(incident))) \
        .then(all_of(
            the_verdict_is(Verdict.ESCALATED),
            the_reason_mentions(because),
            the_reason_mentions("could not be told")
        ))


# A calm the onset leaves enough minutes of, and too few that say what the figure read in
# half of them is usually at.
_CALM_ENOUGH_READ_WHOLE = 38


@pytest.mark.unit
@pytest.mark.parametrize("rule_over_the_cpu", [
    pytest.param(False, id="the memory"),
    pytest.param(True, id="the CPU a rule pages over")
])
def test_an_incident_in_a_figure_seldom_read_before_it_is_not_said_to_be_as_it_was_before(
    *, rule_over_the_cpu: bool
) -> None:
    # The service was calm. What its figure usually is was read in nineteen minutes, so it
    # is drawn from minutes of the incident as well, and nothing rises above that.
    incident = ALongIncident([(60, HEAVY)], since=HEAVY,
                             window=_CALM_ENOUGH_READ_WHOLE + 60 + FROM_THE_ACTION_ON)
    a_window = _read_in_every_other_minute_of(_CALM_ENOUGH_READ_WHOLE, (
        _with_its_memory_as_a_rules_cpu(incident.minutes()) if rule_over_the_cpu
        else incident.minutes()
    ))

    Scenario() \
        .given(a_window) \
        .when(lambda: what_watching_the_service_settled(*_a_watch_of(
            incident, reading=a_window
        ))) \
        .then(all_of(
            the_verdict_is(Verdict.ESCALATED),
            the_reason_mentions("too few minutes from before the incident")
        ))


@pytest.mark.unit
def test_errors_unsettled_before_are_said_to_be_however_little_of_the_memory_was_read() -> None:
    # The errors are the incident, and every minute of them was read.
    incident = ALongIncident([(240, FAILING)], since=FAILING, before=_an_older_episode(5))
    a_window = _read_in_every_other_minute_of(
        _CALM_ENOUGH_READ_WHOLE, _with_no_memory_until(incident.its_first_minute()
                                                       - _CALM_ENOUGH_READ_WHOLE,
                                                       incident.minutes()),
        starting_at=incident.its_first_minute() - _CALM_ENOUGH_READ_WHOLE
    )

    Scenario() \
        .given(a_window) \
        .when(lambda: what_watching_the_service_settled(*_a_watch_of(
            incident, reading=a_window
        ))) \
        .then(all_of(
            the_verdict_is(Verdict.ESCALATED),
            the_reason_mentions("as unsettled in the minutes before the incident")
        ))


def _with_its_memory_as_a_rules_cpu(minutes: list[MetricBucket]) -> list[MetricBucket]:
    """These minutes with the memory's shape in the CPU, which the paging rule is over, and
    the memory itself calm."""
    def cores(bucket: MetricBucket) -> float:
        return 0.3 * (bucket.memory_used_bytes or 0) / CALM_MEMORY_BYTES

    return [bucket.model_copy(update={
        "memory_used_bytes": CALM_MEMORY_BYTES,
        "cpu_used_cores": cores(bucket),
        "rule_reading": RuleReading(value=cores(bucket), worse_when="above", line=None)
    }) for bucket in minutes]


def _read_in_every_other_minute_of(calm_minutes: int,
                                   minutes: list[MetricBucket],
                                   *,
                                   starting_at: int = 0) -> list[MetricBucket]:
    """`minutes` with the figures that can go unreported missing from every other one of
    these."""
    unread = range(starting_at, starting_at + calm_minutes, 2)
    the_figures = (["cpu_used_cores", "rule_reading"] if minutes[-1].rule_reading is not None
                   else ["memory_used_bytes"])

    return [bucket.model_copy(update=dict.fromkeys(the_figures)) if index in unread else bucket
            for index, bucket in enumerate(minutes)]


def _with_no_memory_until(minute: int, minutes: list[MetricBucket]) -> list[MetricBucket]:
    return [bucket.model_copy(update={"memory_used_bytes": None}) if index < minute else bucket
            for index, bucket in enumerate(minutes)]


@pytest.mark.unit
@pytest.mark.parametrize(("action", "a_new_process", "verdict", "because"), [
    pytest.param(A_RESTART, False, Verdict.REFUTED, "still at the incident's level",
                 id="a restart that restarted nothing"),
    pytest.param(A_RESTART, True, Verdict.ESCALATED, "part of what was wrong cleared",
                 id="a restart"),
    pytest.param(A_RESTART, None, Verdict.ESCALATED, "part of what was wrong cleared",
                 id="a restart of a service that reports no start"),
    pytest.param(A_FLAG_REVERT, False, Verdict.ESCALATED, "part of what was wrong cleared",
                 id="a flag, which starts no process")
])
def test_what_came_back_is_not_put_down_to_a_restart_that_never_happened(
    action: Action, verdict: Verdict, because: str, *, a_new_process: bool | None
) -> None:
    # The errors ended and the memory is as high as it was. Of a restart after which the
    # same process serves, they ended by themselves.
    service = AServiceAsItRuns([(45, HEAVY), (15, FAILING_AND_HEAVY)], since=[HEAVY],
                               a_new_process=a_new_process)

    Scenario() \
        .given(service) \
        .when(lambda: what_watching_the_service_settled(*a_watch_as_it_runs(
            service, action=action
        ))) \
        .then(all_of(
            the_verdict_is(verdict),
            the_reason_mentions(because)
        ))


@pytest.mark.unit
@pytest.mark.parametrize(("since", "verdict", "because"), [
    pytest.param([SLOW], Verdict.ESCALATED, "part of what was wrong cleared",
                 id="the errors ended and it is as slow as it was"),
    pytest.param([MOST_REQUESTS_FAIL] * 3 + [CALM], Verdict.CONFIRMED,
                 "no longer at the incident's level",
                 id="most requests failed for three minutes as it started"),
    pytest.param([MOST_REQUESTS_FAIL], Verdict.REFUTED, "more of the service's requests",
                 id="most requests fail and go on failing")
])
def test_the_same_minutes_say_the_same_of_a_restart_whichever_of_the_two_was_restarted(
    since: list[Reads], verdict: Verdict, because: str
) -> None:
    # The process these minutes name is the paged service's own. A dependency restarted
    # leaves it as it was, which was taken for a restart that restarted nothing.
    its_own = AServiceAsItRuns([(45, SLOW), (15, SLOW_AND_FAILING)], since=since,
                               a_new_process=True)
    its_dependency_s = AServiceAsItRuns([(45, SLOW), (15, SLOW_AND_FAILING)], since=since,
                                        a_new_process=False)

    Scenario() \
        .given(its_own, its_dependency_s) \
        .when(lambda: [
            what_watching_the_service_settled(*a_watch_as_it_runs(
                its_own, action=A_RESTART)),
            what_watching_the_service_settled(*a_watch_as_it_runs(
                its_dependency_s, action=A_DEPENDENCY_RESTARTED))
        ]) \
        .then(_both_settled_as(verdict, because))


def _both_settled_as(verdict: Verdict, because: str) -> Assertion[list[Settled]]:
    def assertion(both: list[Settled]) -> bool:
        if any(each.verdict != verdict or because not in each.because for each in both):
            raise AssertionError(
                f"Expected both restarts [{verdict}] for [{because}], got {both}."
            )

        return True

    return assertion


@pytest.mark.unit
@pytest.mark.parametrize("service", [
    pytest.param(AServiceAsItRuns(
        [(45, HEAVY), (15, FAILING_AND_HEAVY)], a_new_process=True,
        since=[HEAVY._replace(error_rate=FAILING_RATE * 2)] * 3 + [HEAVY]
    ), id="failing more for three minutes as a new process started"),
    pytest.param(AServiceAsItRuns(
        [(45, HEAVY), (15, FAILING_AND_HEAVY)], since=[HEAVY], rolls_out_for=2
    ), id="while the change rolled out for two")
])
def test_errors_that_ended_as_the_change_came_into_force_are_still_part_of_what_did(
    service: AServiceAsItRuns
) -> None:
    Scenario() \
        .given(service) \
        .when(lambda: what_watching_the_service_settled(*a_watch_as_it_runs(service))) \
        .then(all_of(
            the_verdict_is(Verdict.ESCALATED),
            the_reason_mentions("part of what was wrong cleared")
        ))


# A service of few requests: when nothing fails, when one does, and in an incident
# failing two in ten - none of which fail in one minute of every nine.
_THIN_AND_CALM = Reads(error_rate=0.0, request_volume=TOO_FEW_TO_TELL_IN_A_MINUTE)
_THIN_WITH_A_FAILURE = _THIN_AND_CALM._replace(error_rate=1 / TOO_FEW_TO_TELL_IN_A_MINUTE)
_THIN_AND_FAILING = _THIN_AND_CALM._replace(error_rate=2 / TOO_FEW_TO_TELL_IN_A_MINUTE)
_THIN_ALL_THROUGH: tuple[Stretch, ...] = ((THE_LONGEST_WINDOW, _THIN_AND_CALM),)


@pytest.mark.unit
@pytest.mark.parametrize(("since", "verdict", "because"), [
    pytest.param(_THIN_AND_CALM, Verdict.ESCALATED, "too few of them to tell a recovery from luck",
                 id="clear in both minutes since"),
    pytest.param(_THIN_AND_FAILING, Verdict.REFUTED, "still at the incident's level",
                 id="failing in both")
])
def test_a_service_clear_for_too_few_minutes_to_rule_out_luck_is_handed_to_a_person(
    since: Reads, verdict: Verdict, because: str
) -> None:
    # An incident still going on so few requests reads clear in one minute of nine, so
    # the first clear one was taken for the recovery and an action that did nothing was
    # confirmed. Refuted instead, an action that worked would be put back on a service
    # that has not failed once since.
    incident = ALongIncident([(20, _THIN_AND_FAILING)], since=since, before=_THIN_ALL_THROUGH)

    Scenario() \
        .given(incident) \
        .when(lambda: what_watching_the_service_settled(*_a_watch_of(incident))) \
        .then(all_of(
            the_verdict_is(verdict),
            the_reason_mentions(because)
        ))


@pytest.mark.unit
def test_the_wait_to_tell_a_recovery_from_luck_is_never_longer_than_ten_minutes() -> None:
    # Two failing minutes and four clear ones, of four requests each: a recovery from
    # it would have to hold for twelve minutes to be told from the incident's own luck.
    four_requests = 4
    failing = _THIN_AND_CALM._replace(error_rate=1 / four_requests, request_volume=four_requests)
    clear = failing._replace(error_rate=0.0)
    # From half way through the action's minute to the end of the tenth after it.
    ten_minutes_of_evidence = 30 + 10 * A_MINUTE_IN_SECONDS

    Scenario() \
        .given(
            published := a_page_listening(),
            incident := ALongIncident([(2, failing), (4, clear)] * 6 + [(2, failing)],
                                      since=failing, before=((THE_LONGEST_WINDOW, clear),))
        ) \
        .when(lambda: what_watching_the_service_settled(
            *_a_watch_of(incident, publisher=published.append)
        )) \
        .then(the_wait_allowed(published, ten_minutes_of_evidence))


@pytest.mark.unit
def test_how_a_new_process_started_is_not_held_against_too_few_clear_minutes() -> None:
    # The service above, whose ten clear minutes rule out no luck. What its new process
    # failed as it started is no sign of the incident, so they still leave it to a person.
    four_requests = 4
    failing = _THIN_AND_CALM._replace(error_rate=1 / four_requests, request_volume=four_requests)
    clear = failing._replace(error_rate=0.0)
    failing_more = failing._replace(error_rate=2 / four_requests)
    service = AServiceAsItRuns(
        [(2, failing), (4, clear)] * 12 + [(2, failing)], since=[failing_more] * 3 + [clear],
        before=((THE_LONGEST_WINDOW, clear),), a_new_process=True
    )

    Scenario() \
        .given(service) \
        .when(lambda: what_watching_the_service_settled(*a_watch_as_it_runs(service))) \
        .then(all_of(
            the_verdict_is(Verdict.ESCALATED),
            the_reason_mentions("too few of them to tell a recovery from luck")
        ))


@pytest.mark.unit
def test_an_action_on_a_service_too_thin_to_show_an_incident_is_handed_to_a_person() -> None:
    # One failed request every ten minutes, and nothing departs. On a service that
    # answers more that refutes the action; here an incident would look the same.
    failing_now_and_then = ((9, _THIN_AND_CALM), (1, _THIN_WITH_A_FAILURE)) * 36
    a_window = ALongIncident([(1, _THIN_AND_CALM)], since=_THIN_AND_CALM,
                             before=failing_now_and_then)
    the_alarms_minute = EstablishedOnset(
        minute=the_minute(a_window.the_action_was_at()),
        how_known=HowTheMinuteIsKnown.NOTHING_DATES_IT
    )

    Scenario() \
        .given(a_window) \
        .when(lambda: what_watching_the_service_settled(
            *_a_watch_of(a_window, incident_began=the_alarms_minute)
        )) \
        .then(all_of(
            the_verdict_is(Verdict.ESCALATED),
            the_reason_mentions("error rate moves too far by itself"),
            the_reason_mentions("could not be told")
        ))


def _p95s(*each: int) -> list[Stretch]:
    """A minute of each of these p95s, and everything else as usual."""
    return [(1, Reads(p95_ms=p95_ms)) for p95_ms in each]


# A service judged slow above 260 ms, where it usually is, and one that stands about as
# high as that line: two minutes of three pass it and none is back where it was.
_USUALLY_FAST = tuple(_p95s(200, 200, 200, 200, 220) * 72)
_ABOUT_AS_SLOW_AS_THE_LINE = _p95s(265, 275, 245) * 8
_AS_SLOW_SINCE = [Reads(p95_ms=p95_ms) for p95_ms in (245, 240, 265)] * 8
_FAILING_TOO_IN_ITS_SLOW_MINUTES = [
    (minutes, reads._replace(error_rate=FAILING_RATE) if reads.p95_ms > 260 else reads)
    for minutes, reads in _ABOUT_AS_SLOW_AS_THE_LINE
]


@pytest.mark.unit
@pytest.mark.parametrize(("during", "since", "verdict", "because"), [
    pytest.param(_ABOUT_AS_SLOW_AS_THE_LINE, _AS_SLOW_SINCE, Verdict.REFUTED,
                 "still at the incident's level", id="it did nothing"),
    pytest.param(_ABOUT_AS_SLOW_AS_THE_LINE, [CALM], Verdict.CONFIRMED,
                 "no longer at the incident's level", id="it ended the slowdown"),
    pytest.param(_FAILING_TOO_IN_ITS_SLOW_MINUTES, _AS_SLOW_SINCE, Verdict.ESCALATED,
                 "part of what was wrong cleared", id="it ended the errors and not the slowdown")
])
def test_an_action_on_a_small_slowdown_is_judged_by_whether_the_service_is_back(
    during: list[Stretch], since: list[Reads], verdict: Verdict, because: str
) -> None:
    # Half of a small slowdown's own minutes read clear, and the first two after an
    # action that did nothing confirmed it.
    service = AServiceAsItRuns(during, since=since, before=_USUALLY_FAST)
    # From half way through the action's minute to the end of the tenth after it, and the
    # minute the service's metrics come late by.
    ten_minutes_of_evidence = 30 + (10 + A_MINUTE_LATE) * A_MINUTE_IN_SECONDS

    Scenario() \
        .given(service, published := a_page_listening()) \
        .when(lambda: what_watching_the_service_settled(*a_watch_as_it_runs(
            service, publisher=published.append
        ))) \
        .then(all_of(
            the_verdict_is(verdict),
            the_reason_mentions(because),
            the_wait_allowed(published, ten_minutes_of_evidence)
        ))


@pytest.mark.unit
def test_the_calm_leaving_the_window_while_the_wait_goes_on_ends_it() -> None:
    # The window slides as the wait goes on, and the calm is what it slides off.
    # Asked only at the first look, a wait begun with just enough calm would be
    # settled on a window that no longer held it.
    the_longest_the_calm_outlasts = THE_LONGEST_WINDOW - FROM_THE_ACTION_ON - 20
    incident = ALongIncident([(the_longest_the_calm_outlasts, FAILING)], since=FAILING)
    window = incident.minutes()
    a_look_before_the_deadline = 10

    Scenario() \
        .given(
            fetch_metrics := the_service_read_in_turn(window, window[1:])
        ) \
        .when(
            lambda: what_watching_the_service_settled(*watched_with(
                fetch_metrics,
                an_action_in_force_at_once,
                acted_from=incident.the_action_was_at(),
                incident_began=dated_from(window[incident.its_first_minute()]),
                now=a_clock_reading_at(incident.the_action_was_at(), 0, a_look_before_the_deadline)
            ))
        ) \
        .then(all_of(
            the_verdict_is(Verdict.ESCALATED),
            the_reason_mentions("too few minutes from before the incident"),
            the_service_was_looked_at(fetch_metrics, times=2)
        ))


@pytest.mark.unit
def test_the_wait_on_a_long_flap_lasts_as_long_as_its_rhythm_asks() -> None:
    # The deadline is read by the bar the verdict is. Against the window's own
    # quietest half this flap has no rhythm, and the wait ended a minute before a
    # recovery from it could have shown.
    four_broken_and_one_clear = [(4, FAILING), (1, CALM)]
    # From half way through the action's minute to the end of the two clear ones
    # that are one more than its pause.
    the_wait_its_rhythm_earns = 30 + 2 * A_MINUTE_IN_SECONDS

    Scenario() \
        .given(
            published := a_page_listening(),
            incident := ALongIncident(four_broken_and_one_clear * 60, since=FAILING)
        ) \
        .when(lambda: what_watching_the_service_settled(
            *_a_watch_of(incident, publisher=published.append)
        )) \
        .then(the_wait_allowed(published, the_wait_its_rhythm_earns))


@pytest.mark.unit
@pytest.mark.parametrize(("how_known", "verdict"), [
    pytest.param(HowTheMinuteIsKnown.STATED_BY_THE_ALERT, Verdict.CONFIRMED,
                 id="an onset the alert stated"),
    pytest.param(HowTheMinuteIsKnown.NOTHING_DATES_IT, Verdict.CONFIRMED,
                 id="an onset nothing dates"),
    pytest.param(HowTheMinuteIsKnown.MEASURED, Verdict.ESCALATED,
                 id="an onset the metrics showed"),
    pytest.param(HowTheMinuteIsKnown.MEASURED_BY_THE_RULES_LINE, Verdict.ESCALATED,
                 id="an onset the rule's line showed")
])
def test_a_receipt_settles_only_an_incident_whose_metrics_never_moved(
    how_known: HowTheMinuteIsKnown, verdict: Verdict
) -> None:
    # What the store removed is the whole of what was wrong only where nothing
    # else was. A measured onset says a level moved, and the count says nothing
    # about whether it came back - so a window that no longer shows the move
    # leaves that unanswered.
    a_flat_window = ALongIncident([(30, CALM)], since=CALM)

    Scenario() \
        .given(
            the_onset := dated_from(a_flat_window.minutes()[a_flat_window.its_first_minute()],
                                    how_known)
        ) \
        .when(lambda: what_watching_the_service_settled(
            *_a_watch_of(a_flat_window, action=A_DISCARD,
                          incident_began=the_onset)
        )) \
        .then(the_verdict_is(verdict))


@pytest.mark.unit
def test_a_receipt_does_not_settle_an_incident_still_above_its_calm() -> None:
    # The alert dated this one, and its metrics fail for most of the window and
    # failed earlier in it too, which the onset's own rule cannot see. The receipt
    # was taken for the whole of what was wrong with the service still failing.
    incident = ALongIncident([(270, FAILING)], since=FAILING, before=_an_older_episode(50))

    Scenario() \
        .given(
            the_onset := dated_from(incident.minutes()[incident.its_first_minute()],
                                    HowTheMinuteIsKnown.STATED_BY_THE_ALERT)
        ) \
        .when(lambda: what_watching_the_service_settled(
            *_a_watch_of(incident, action=A_DISCARD, incident_began=the_onset)
        )) \
        .then(the_verdict_is(Verdict.REFUTED))


@pytest.mark.unit
def test_a_blind_spot_is_waited_on_though_its_window_holds_no_calm() -> None:
    # Nothing was published, so there is no calm in the window and none is owed:
    # what answers a blind spot is its rows returning, at whatever level.
    an_onset_the_alert_stated = EstablishedOnset(
        minute=the_minute(THE_ONSET), how_known=HowTheMinuteIsKnown.STATED_BY_THE_ALERT
    )
    nothing_published: list[MetricBucket] = []

    Scenario() \
        .given(
            fetch_metrics := the_service_read_in_turn(
                nothing_published, a_window_whose_readings_return_at(CALM_RATE)
            )
        ) \
        .when(
            lambda: what_watching_the_service_settled(*watched_with(
                fetch_metrics,
                an_action_in_force_at_once,
                onset=THE_ONSET, incident_began=an_onset_the_alert_stated,
                now=a_clock_frozen_at(ACTION_TIME)
            ))
        ) \
        .then(all_of(
            the_verdict_is(Verdict.CONFIRMED),
            the_reason_mentions("the service could be read again")
        ))


def _the_wait_waits_for_its_metrics_to_be_read_again(published: list[IncidentEvent],
                                                     *, expected: bool) -> Assertion[Settled]:
    def assertion(_settled: Settled) -> bool:
        announced = next(
            event for event in published if isinstance(event, AwaitingRecovery)
        )
        if announced.until_read_again != expected:
            raise AssertionError(
                f"Expected the wait to wait for the metrics to be read again to be "
                f"[{expected}], got [{announced.until_read_again}]."
            )

        return True

    return assertion


def _the_last_look_saw_the_rows_back_at(published: list[IncidentEvent],
                                        minute: str) -> Assertion[Settled]:
    """The last look found a blind spot's minutes published again, dated by the
    first of them."""
    def assertion(_settled: Settled) -> bool:
        looks = [event for event in published if isinstance(event, RecoveryChecked)]

        if not looks or not looks[-1].read_again:
            raise AssertionError(
                f"Expected the last look to find the rows back, got {looks}."
            )

        if looks[-1].recovered_minute != minute:
            raise AssertionError(
                f"Expected the rows to be found back at [{minute}], got "
                f"[{looks[-1].recovered_minute}]."
            )

        return True

    return assertion


def _the_verdict_is_not(forbidden: Verdict) -> Assertion[Settled]:
    """Any verdict but this one.

    Written as a refusal rather than as the verdict expected, because what is
    being claimed is that one answer may not be reached - and naming a
    replacement would turn a test about an unsafe confirmation into a test about
    which safe answer was chosen instead, which is a different decision and not
    this one's to pin.
    """
    def assertion(settled: Settled) -> bool:
        if settled.verdict is forbidden:
            raise AssertionError(
                f"Expected any verdict but [{forbidden}], and the watch settled on "
                f"it anyway: [{settled.because}]."
            )

        return True

    return assertion


# Where the judge by the window logs from. The verdict is the Orchestrator's line; these
# are the things that went wrong on the way to one.
THE_JUDGE_BY_THE_WINDOW = "mitigation.watching.by_the_window"


@pytest.mark.unit
def test_a_wait_that_never_read_the_service_is_logged_as_a_warning(
    caplog: pytest.LogCaptureFixture
) -> None:
    # The change is left where it is with nobody knowing whether it helped,
    # which is what this line is there to say - and which read went missing,
    # which is where whoever reads it has to look.
    Scenario() \
        .given(
            reads := a_read_that_never_answers()
        ) \
        .when(
            lambda: what_watching_the_service_settled(*watched_with(
                reads,
                an_action_in_force_at_once,
                now=a_clock_that_runs_out_after_one_look(ACTION_TIME)
            ))
        ) \
        .then(
            one_record_was_logged(caplog, THE_JUDGE_BY_THE_WINDOW, logging.WARNING,
                                  "nothing was measured before the deadline",
                                  values={"missing": "metrics"})
        )


@pytest.mark.unit
def test_a_service_unread_from_its_deadline_is_logged_as_a_warning(
    caplog: pytest.LogCaptureFixture
) -> None:
    # The change is left where it is with nobody knowing whether it helped, as
    # it is where the service was never read - but this wait did read it, and
    # the line says where the measurement went missing.
    some_seconds_in = 10
    the_deadline = _THE_STILL_FAILING_WINDOWS_DEADLINE_IN_SECONDS

    Scenario() \
        .given(
            reads := the_service_read_in_turn(a_still_failing_window(),
                                              AReadThatFailed(DONT_CARE_READ_FAILURE))
        ) \
        .when(
            lambda: what_watching_the_service_settled(*watched_with(
                reads,
                an_action_in_force_at_once,
                settings=some_mitigation_settings(),
                now=a_clock_reading_at(ACTION_TIME, some_seconds_in, the_deadline,
                                       the_deadline + A_SHORT_WAIT_IN_SECONDS)
            ))
        ) \
        .then(
            one_record_was_logged(caplog, THE_JUDGE_BY_THE_WINDOW, logging.WARNING,
                                  "nothing was measured after the deadline",
                                  values={"missing": "metrics"})
        )

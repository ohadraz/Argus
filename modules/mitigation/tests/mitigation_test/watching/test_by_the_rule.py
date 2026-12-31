"""A change judged by the rule that paged: what it settles as by what the rule last measured, and
for how long the rule is waited on.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

import pytest
from argus_testkit import Assertion, Scenario, all_of, one_record_was_logged
from core import to_iso
from evidence_contract import AlertRuleStanding, MetricBucket, ServiceUnderRule
from incident_events import IncidentEvent, RecoveryChecked, RetrievalUnanswered
from mitigation import Verdict
from mitigation.arriving import an_action_in_force_at_once
from mitigation.watching import (
    LONGEST_WATCHED_BY_A_RULE,
    Settled,
    what_watching_the_service_settled,
)

from mitigation_test.framework.builders import (
    ACTION_TIME,
    CALM_MINUTES,
    CALM_RATE,
    FAILING_MINUTES,
    FAILING_RATE,
    a_clock_frozen_at,
    a_clock_reading_at,
    a_clock_that_runs_out_after_one_look,
    a_recovered_window,
    a_still_failing_window,
    a_window_of,
    a_window_recovered_before_the_action,
    a_window_that_never_departed,
)
from mitigation_test.framework.watching import (
    A_MINUTE,
    A_MINUTE_IN_SECONDS,
    A_SHORT_WAIT_IN_SECONDS,
    ACTED_IN_THE_INCIDENTS_LAST_MINUTE,
    AN_EVALUATION_OVER_THE_ACTIONS_MINUTE,
    AN_EVALUATION_SINCE_THE_CHANGE,
    AN_HOUR_IN_SECONDS,
    CALM,
    DONT_CARE_READ_FAILURE,
    DONT_CARE_RULE_FAILURE,
    SLOW,
    SOME_REASON_NOTHING_WAS_MEASURED,
    SOME_RULE,
    THE_ACTIONS_MINUTE,
    THE_EVALUATION_AFTER_THAT,
    THE_FIRST_WHOLE_MINUTE,
    THE_INCIDENTS_FIRST_MINUTE,
    AReadThatFailed,
    AServiceAsItRuns,
    ReadsThatTakeAnHour,
    ReadTheService,
    a_page_listening,
    a_read_that_never_answers,
    a_rule_nobody_can_read,
    a_rule_reading,
    a_rule_reading_in_turn,
    a_rule_standing,
    a_rule_that_measured_nothing,
    a_watch_as_it_runs,
    a_window_that_flapped_before_the_incident,
    dated_from,
    each_look_reported,
    it_was_watched_for_less_than,
    metrics_reading,
    some_mitigation_settings,
    the_first_calm_minute_after_the_failure,
    the_looks_saw_no_minute,
    the_reason_does_not_mention,
    the_reason_is,
    the_reason_mentions,
    the_recovery_was_recorded_at,
    the_service_read_in_turn,
    the_verdict_is,
    the_wait_allowed,
    watched_with,
)

# One over the time since the change alone, a second before its first whole minute is over.
_AN_EVALUATION_BEFORE_A_MINUTE_IS_OVER = AN_EVALUATION_SINCE_THE_CHANGE - timedelta(seconds=1)

# A look past the configured wait and inside the one a rule asks for. Twenty
# seconds past is not a relation: any moment between the two would do.
_A_LOOK_PAST_THE_CONFIGURED_WAIT = A_SHORT_WAIT_IN_SECONDS + 20

# Where the wait on the rule `a_rule_standing` reads ends, in seconds from the
# action: its range and one interval after the action, carried to the
# evaluation after that.
_THE_RULES_DEADLINE_IN_SECONDS = (THE_EVALUATION_AFTER_THAT - ACTION_TIME).total_seconds()


@pytest.mark.unit
def test_a_recovery_the_rule_confirmed_is_recorded_after_the_minute_the_incident_began() -> None:
    # Where the rule that paged is what confirms the action, the minute recorded
    # is still read off the metrics, and still after the incident began.
    window = a_window_that_flapped_before_the_incident()
    the_incident_began = dated_from(window[THE_INCIDENTS_FIRST_MINUTE])
    the_minute_it_came_back = to_iso(
        window[THE_INCIDENTS_FIRST_MINUTE + 3].bucket_id
    )
    # Any span long enough for a one-minute evaluation to follow the change.
    some_time_later = 3 * A_MINUTE
    the_rule_was_normal_at = ACTED_IN_THE_INCIDENTS_LAST_MINUTE + some_time_later

    Scenario() \
        .given(
            published := a_page_listening()
        ) \
        .when(
            lambda: what_watching_the_service_settled(*watched_with(
                metrics_reading(window),
                an_action_in_force_at_once,
                publisher=published.append,
                read_the_rule=a_rule_reading(
                    a_rule_standing(service_is=ServiceUnderRule.NORMAL,
                                    evaluated_at=the_rule_was_normal_at)
                ),
                incident_began=the_incident_began,
                now=a_clock_frozen_at(ACTED_IN_THE_INCIDENTS_LAST_MINUTE)
            ))
        ) \
        .then(all_of(
            the_verdict_is(Verdict.CONFIRMED),
            the_recovery_was_recorded_at(published, the_minute_it_came_back)
        ))


_AN_HOUR = 60
_THE_LEVELS_JUDGED = "judged by the service's own metrics"


@pytest.mark.unit
@pytest.mark.parametrize(("looks_back", "keeps_firing"), [
    pytest.param(3 * 24 * _AN_HOUR, 0, id="a rule over three days"),
    pytest.param(_AN_HOUR, 0, id="a rule over an hour"),
    pytest.param(5, 24 * _AN_HOUR, id="a rule that keeps firing for a day once it clears")
])
def test_a_change_that_did_not_help_is_put_back_long_before_a_rule_over_days_says_so(
    looks_back: int, keeps_firing: int
) -> None:
    # It stays in production until something refutes it, with nothing else tried and no
    # other incident walked, and the service's own minutes had said so for a while.
    service = AServiceAsItRuns([(20, SLOW)], since=[SLOW],
                               its_rule_looks_back=looks_back,
                               its_rule_keeps_firing=keeps_firing)

    Scenario() \
        .given(service) \
        .when(lambda: what_watching_the_service_settled(*a_watch_as_it_runs(
            service, read_the_rule=service.its_rule
        ))) \
        .then(all_of(
            the_verdict_is(Verdict.REFUTED),
            the_reason_mentions("the service was still at the incident's level"),
            the_reason_mentions(_THE_LEVELS_JUDGED),
            it_was_watched_for_less_than(service, LONGEST_WATCHED_BY_A_RULE + A_MINUTE)
        ))


@pytest.mark.unit
def test_a_change_that_helped_is_confirmed_by_the_levels_where_its_rule_needs_longer() -> None:
    service = AServiceAsItRuns([(20, SLOW)], since=[CALM], its_rule_looks_back=_AN_HOUR)

    Scenario() \
        .given(service) \
        .when(lambda: what_watching_the_service_settled(*a_watch_as_it_runs(
            service, read_the_rule=service.its_rule
        ))) \
        .then(all_of(
            the_verdict_is(Verdict.CONFIRMED),
            the_reason_mentions(_THE_LEVELS_JUDGED)
        ))


@pytest.mark.unit
def test_a_rule_that_would_have_its_time_is_the_only_judge() -> None:
    # A quarter of an hour back, a minute between evaluations and a minute's lag.
    service = AServiceAsItRuns([(20, SLOW)], since=[SLOW], its_rule_looks_back=15)

    Scenario() \
        .given(service) \
        .when(lambda: what_watching_the_service_settled(*a_watch_as_it_runs(
            service, read_the_rule=service.its_rule
        ))) \
        .then(all_of(
            the_verdict_is(Verdict.REFUTED),
            the_reason_is("the rule that fired was still firing when the time it allows ran out")
        ))


@pytest.mark.unit
def test_a_rule_that_needs_longer_is_still_taken_at_its_word_where_it_stops_firing_first() -> None:
    # It may go on firing for a day once it clears, and need not.
    service = AServiceAsItRuns([(20, SLOW)], since=[CALM],
                               its_rule_keeps_firing=24 * _AN_HOUR)

    Scenario() \
        .given(service) \
        .when(lambda: what_watching_the_service_settled(*a_watch_as_it_runs(
            service, read_the_rule=service.its_rule
        ))) \
        .then(all_of(
            the_verdict_is(Verdict.CONFIRMED),
            the_reason_is("the rule that fired stopped firing"),
            it_was_watched_for_less_than(service, LONGEST_WATCHED_BY_A_RULE)
        ))


@pytest.mark.unit
def test_a_service_unread_as_the_levels_take_over_is_not_refuted_on_a_rule_still_firing() -> None:
    # Neither had its say: the rule is still over minutes from before the change, and no
    # minute since could be read.
    service = AServiceAsItRuns([(20, SLOW)], since=[SLOW], its_rule_looks_back=_AN_HOUR,
                               unread_for=2 * _AN_HOUR)

    Scenario() \
        .given(service) \
        .when(lambda: what_watching_the_service_settled(*a_watch_as_it_runs(
            service, read_the_rule=service.its_rule
        ))) \
        .then(all_of(
            the_verdict_is(Verdict.ESCALATED),
            the_reason_mentions("the service could not be read once")
        ))


@pytest.mark.unit
def test_a_look_that_finds_the_rule_still_firing_names_no_minute_of_recovery() -> None:
    # The metrics are calm from the change on, and the rule fires for as long as its range
    # reaches back into the slowdown. The postmortem ends the incident at the last minute any
    # look carried, so one carried by a look that found no recovery would date it.
    service = AServiceAsItRuns([(20, SLOW)], since=[CALM])

    Scenario() \
        .given(
            published := a_page_listening()
        ) \
        .when(lambda: what_watching_the_service_settled(*a_watch_as_it_runs(
            service, publisher=published.append,
            read_the_rule=service.its_rule
        ))) \
        .then(_only_the_look_that_found_it_recovered_says_since_when(published))


def _only_the_look_that_found_it_recovered_says_since_when(
    published: list[IncidentEvent]
) -> Assertion[Settled]:
    def assertion(_settled: Settled) -> bool:
        looks = [event for event in published if isinstance(event, RecoveryChecked)]
        still_firing = [look for look in looks if not look.recovered]

        if not still_firing or not looks[-1].recovered:
            raise AssertionError(
                f"Expected looks that found the rule firing and then one that found it "
                f"quiet, got {looks}."
            )

        if (any(look.recovered_minute is not None for look in still_firing)
                or looks[-1].recovered_minute is None):
            raise AssertionError(
                f"Expected a minute of recovery on the last look alone, got "
                f"{[look.recovered_minute for look in looks]}."
            )

        return True

    return assertion


# The two ways the rule can say nothing of the service: its read fails, or it was
# read and measured nothing of it. A wait can tell a person which, and judges both
# alike.
_THE_RULE_SAYS_NOTHING = pytest.mark.parametrize("nothing", [
    pytest.param(AReadThatFailed(DONT_CARE_RULE_FAILURE), id="unreadable"),
    pytest.param(a_rule_that_measured_nothing(), id="not-measured")
])


@pytest.mark.unit
def test_a_rule_that_stopped_firing_after_the_action_confirms_it() -> None:
    # Confirmed on the rule even where the metrics window still reads the
    # incident: whether the service is acceptable again is the rule's to say.
    Scenario() \
        .given(
            the_rule_resolved := a_rule_reading(a_rule_standing(
                service_is=ServiceUnderRule.NORMAL, evaluated_at=AN_EVALUATION_SINCE_THE_CHANGE
            ))
        ) \
        .when(
            lambda: what_watching_the_service_settled(*watched_with(
                metrics_reading(a_still_failing_window()),
                an_action_in_force_at_once,
                read_the_rule=the_rule_resolved,
                now=a_clock_frozen_at(ACTION_TIME)
            ))
        ) \
        .then(
            all_of(
                # A rule fires; a person is paged - one word for each.
                the_verdict_is(Verdict.CONFIRMED),
                the_reason_mentions("the rule that fired stopped firing")
            )
        )


@pytest.mark.unit
def test_a_rule_still_firing_when_the_time_runs_out_refutes_the_action() -> None:
    # The defect this closes: a flap with no rhythm hands the metrics a clear
    # minute and they confirm on it. A rule watching long enough to see the flap
    # goes on firing, and that is what refutes.
    Scenario() \
        .given(
            the_rule_still_fires := a_rule_reading(a_rule_standing(
                service_is=ServiceUnderRule.NOT_NORMAL, evaluated_at=THE_EVALUATION_AFTER_THAT
            ))
        ) \
        .when(
            lambda: what_watching_the_service_settled(*watched_with(
                metrics_reading(a_recovered_window()),
                an_action_in_force_at_once,
                read_the_rule=the_rule_still_fires,
                now=a_clock_that_runs_out_after_one_look(ACTION_TIME)
            ))
        ) \
        .then(all_of(
            the_verdict_is(Verdict.REFUTED),
            the_reason_mentions("the rule that fired was still firing"),
            the_reason_does_not_mention("did not recover"),
            the_reason_is("the rule that fired was still firing when the time it allows ran out")
        ))


@pytest.mark.unit
@pytest.mark.parametrize("service_is", [ServiceUnderRule.NOT_NORMAL, ServiceUnderRule.NORMAL],
                         ids=["firing", "quiet"])
def test_a_rule_evaluated_only_over_minutes_before_the_action_reaches_no_verdict(
        service_is: ServiceUnderRule) -> None:
    # An evaluation whose range began before the action says nothing about the
    # action. A quiet one may have gone quiet in a lull the action had no part
    # in, and a firing one may be firing on minutes the action never touched. A
    # wait that read nothing else measured nothing, and refuting on it put back
    # a revert that had worked.
    Scenario() \
        .given(
            the_rule_judged_nothing_since := a_rule_reading(a_rule_standing(
                service_is=service_is, evaluated_at=AN_EVALUATION_OVER_THE_ACTIONS_MINUTE
            ))
        ) \
        .when(
            lambda: what_watching_the_service_settled(*watched_with(
                metrics_reading(a_recovered_window()),
                an_action_in_force_at_once,
                read_the_rule=the_rule_judged_nothing_since,
                now=a_clock_that_runs_out_after_one_look(ACTION_TIME)
            ))
        ) \
        .then(all_of(
            the_verdict_is(Verdict.ESCALATED),
            the_reason_mentions("no evaluation of the rule that fired")
        ))


@pytest.mark.unit
def test_the_wait_is_read_off_the_rule() -> None:
    # The rule's range, plus one evaluation of its group, plus how long it keeps
    # firing, plus the metrics source's lag - two and a half minutes, one, one and
    # one - takes an action at 11:10:30 to 11:16:00, itself an evaluation, so the
    # wait runs to the next one, 390 seconds. Watched that long rather than for the
    # configured wait - still firing at 200 seconds is looked at again, and refuted
    # at 390.
    some_range_seconds = 5 * A_MINUTE_IN_SECONDS // 2
    some_keep_firing_for_seconds = A_MINUTE_IN_SECONDS
    some_lag_minutes = 1
    # The four terms land on 11:16:00, which is itself an evaluation, so the wait
    # runs to the one after it.
    the_terms_end_at = ACTION_TIME + timedelta(
        seconds=some_range_seconds + A_MINUTE_IN_SECONDS + some_keep_firing_for_seconds,
        minutes=some_lag_minutes
    )
    the_wait = (the_terms_end_at + A_MINUTE - ACTION_TIME).total_seconds()

    Scenario() \
        .given(
            published := a_page_listening(),
            the_rule_still_fires := a_rule_reading_in_turn(*(
                a_rule_standing(
                    service_is=ServiceUnderRule.NOT_NORMAL,
                    evaluated_at=evaluated_at,
                    range_seconds=some_range_seconds,
                    interval_seconds=A_MINUTE_IN_SECONDS,
                    keep_firing_for_seconds=some_keep_firing_for_seconds
                ) for evaluated_at in (THE_EVALUATION_AFTER_THAT, _so_long_after(the_wait))
            ))
        ) \
        .when(
            lambda: what_watching_the_service_settled(*watched_with(
                metrics_reading(a_still_failing_window()),
                an_action_in_force_at_once,
                reporting_lag_minutes=some_lag_minutes,
                publisher=published.append,
                read_the_rule=the_rule_still_fires,
                now=a_clock_reading_at(ACTION_TIME, _A_LOOK_PAST_THE_CONFIGURED_WAIT, the_wait)
            ))
        ) \
        .then(all_of(
            the_verdict_is(Verdict.REFUTED),
            the_wait_allowed(published, the_wait),
            each_look_reported(published, recoveries=(False, False))
        ))


@pytest.mark.unit
def test_the_wait_ends_at_the_rules_next_evaluation_after_it() -> None:
    # The range and one evaluation take an action at 11:10:30 to 11:13:30, and the
    # rule evaluates on whole minutes - so the wait runs to 11:14:00, 210 seconds.
    # Still firing at 200 seconds is looked at again, and refuted at 210.
    some_range_seconds = 2 * A_MINUTE_IN_SECONDS
    # The range and one evaluation end half way through a minute, so the wait
    # runs to the whole minute after.
    the_terms_end_at = ACTION_TIME + timedelta(seconds=some_range_seconds + A_MINUTE_IN_SECONDS)
    the_wait = (the_terms_end_at.replace(second=0) + A_MINUTE - ACTION_TIME).total_seconds()

    Scenario() \
        .given(
            published := a_page_listening(),
            the_rule_still_fires := a_rule_reading_in_turn(*(
                a_rule_standing(
                    service_is=ServiceUnderRule.NOT_NORMAL,
                    evaluated_at=evaluated_at,
                    range_seconds=some_range_seconds
                ) for evaluated_at in (THE_EVALUATION_AFTER_THAT, _so_long_after(the_wait))
            ))
        ) \
        .when(
            lambda: what_watching_the_service_settled(*watched_with(
                metrics_reading(a_still_failing_window()),
                an_action_in_force_at_once,
                settings=some_mitigation_settings(),
                publisher=published.append,
                read_the_rule=the_rule_still_fires,
                now=a_clock_reading_at(ACTION_TIME, _A_LOOK_PAST_THE_CONFIGURED_WAIT, the_wait)
            ))
        ) \
        .then(all_of(
            the_verdict_is(Verdict.REFUTED),
            the_wait_allowed(published, the_wait)
        ))


@pytest.mark.unit
def test_a_rule_with_no_interval_is_waited_on_without_being_carried_to_an_evaluation() -> None:
    # Nothing to carry the wait to, and no evaluation to add or to count in: the range,
    # as long as it may say what it last measured of a service gone, and as long as it
    # keeps firing, each as it is - 120 seconds, 40 and 20.
    some_range_seconds = 2 * A_MINUTE_IN_SECONDS
    some_held_over_for_seconds = 40
    some_keep_firing_for_seconds = 20
    the_wait = some_range_seconds + some_held_over_for_seconds + some_keep_firing_for_seconds
    no_interval = 0
    # Evaluated as it is asked, which is after the look began.
    a_moment_later = 1

    Scenario() \
        .given(
            published := a_page_listening(),
            the_rule_still_fires := a_rule_reading(a_rule_standing(
                service_is=ServiceUnderRule.NOT_NORMAL,
                evaluated_at=_so_long_after(the_wait + a_moment_later),
                range_seconds=some_range_seconds,
                interval_seconds=no_interval,
                keep_firing_for_seconds=some_keep_firing_for_seconds,
                held_over_for_seconds=some_held_over_for_seconds
            ))
        ) \
        .when(
            lambda: what_watching_the_service_settled(*watched_with(
                metrics_reading(a_still_failing_window()),
                an_action_in_force_at_once,
                settings=some_mitigation_settings(),
                publisher=published.append,
                read_the_rule=the_rule_still_fires,
                now=a_clock_reading_at(ACTION_TIME, the_wait)
            ))
        ) \
        .then(all_of(
            the_verdict_is(Verdict.REFUTED),
            the_wait_allowed(published, the_wait)
        ))


@pytest.mark.unit
def test_a_rule_that_keeps_firing_part_way_to_an_evaluation_is_waited_on_to_that_one() -> None:
    # A rule stops firing only at an evaluation. Told to keep firing for a minute and
    # twenty seconds, it does for two evaluations - so a wait that counted the minute
    # and twenty seconds would end an evaluation early, and put back a fix that worked.
    some_keep_firing_for_seconds = 4 * A_MINUTE_IN_SECONDS // 3
    the_evaluations_it_keeps_firing_through = 2
    the_wait = (_THE_RULES_DEADLINE_IN_SECONDS
                + the_evaluations_it_keeps_firing_through * A_MINUTE_IN_SECONDS)
    an_evaluation_early = the_wait - A_MINUTE_IN_SECONDS

    Scenario() \
        .given(
            published := a_page_listening(),
            the_rule_still_fires := a_rule_reading_in_turn(*(
                a_rule_standing(
                    service_is=ServiceUnderRule.NOT_NORMAL,
                    evaluated_at=_so_long_after(at_this_look),
                    keep_firing_for_seconds=some_keep_firing_for_seconds
                ) for at_this_look in (an_evaluation_early, the_wait)
            ))
        ) \
        .when(
            lambda: what_watching_the_service_settled(*watched_with(
                metrics_reading(a_still_failing_window()),
                an_action_in_force_at_once,
                publisher=published.append,
                read_the_rule=the_rule_still_fires,
                now=a_clock_reading_at(ACTION_TIME, an_evaluation_early, the_wait)
            ))
        ) \
        .then(all_of(
            the_verdict_is(Verdict.REFUTED),
            the_wait_allowed(published, the_wait),
            each_look_reported(published, recoveries=(False, False))
        ))


@pytest.mark.unit
@pytest.mark.parametrize(("held_over_for_seconds", "longer_than_an_evaluation_by"), [
    pytest.param(A_MINUTE_IN_SECONDS, 0, id="for-one-evaluation"),
    pytest.param(4 * A_MINUTE_IN_SECONDS, 3 * A_MINUTE_IN_SECONDS, id="for-four")
])
def test_a_rule_still_firing_refutes_once_it_would_have_dropped_a_service_gone(
    held_over_for_seconds: int, longer_than_an_evaluation_by: int
) -> None:
    # Firing may be what the rule last measured of a failing series the change took
    # away. One evaluation is waited for either way, and is not waited for twice.
    some_seconds_short = 10
    the_wait = _THE_RULES_DEADLINE_IN_SECONDS + longer_than_an_evaluation_by

    Scenario() \
        .given(
            published := a_page_listening(),
            the_rule_still_fires := a_rule_reading_in_turn(*(
                a_rule_standing(
                    service_is=ServiceUnderRule.NOT_NORMAL,
                    evaluated_at=evaluated_at,
                    held_over_for_seconds=held_over_for_seconds
                ) for evaluated_at in (AN_EVALUATION_SINCE_THE_CHANGE, _so_long_after(the_wait))
            ))
        ) \
        .when(
            lambda: what_watching_the_service_settled(*watched_with(
                metrics_reading(a_still_failing_window()),
                an_action_in_force_at_once,
                publisher=published.append,
                read_the_rule=the_rule_still_fires,
                now=a_clock_reading_at(ACTION_TIME, the_wait - some_seconds_short, the_wait)
            ))
        ) \
        .then(all_of(
            the_verdict_is(Verdict.REFUTED),
            the_wait_allowed(published, the_wait),
            each_look_reported(published, recoveries=(False, False))
        ))


@pytest.mark.unit
def test_a_rule_that_stops_firing_as_it_drops_the_service_confirms_the_change() -> None:
    # The change worked and took the failing series with it, and the rule went on
    # firing until it dropped the service. Judged after the one evaluation every rule is
    # given, a good change was put back.
    some_evaluations_it_is_held_over_for = 4
    held_over_for_seconds = some_evaluations_it_is_held_over_for * A_MINUTE_IN_SECONDS
    after_one_evaluation = _THE_RULES_DEADLINE_IN_SECONDS
    once_it_is_dropped = after_one_evaluation + held_over_for_seconds - A_MINUTE_IN_SECONDS

    Scenario() \
        .given(
            the_rule_drops_the_service := a_rule_reading_in_turn(
                a_rule_standing(
                    service_is=ServiceUnderRule.NOT_NORMAL,
                    evaluated_at=THE_EVALUATION_AFTER_THAT,
                    held_over_for_seconds=held_over_for_seconds
                ),
                a_rule_standing(
                    service_is=ServiceUnderRule.NORMAL_FOR_WANT_OF_DATA,
                    evaluated_at=_so_long_after(once_it_is_dropped),
                    held_over_for_seconds=held_over_for_seconds
                )
            )
        ) \
        .when(
            lambda: what_watching_the_service_settled(*watched_with(
                metrics_reading(_a_window_of_a_service_back_since_the_change()),
                an_action_in_force_at_once,
                read_the_rule=the_rule_drops_the_service,
                now=a_clock_reading_at(ACTION_TIME, after_one_evaluation, once_it_is_dropped)
            ))
        ) \
        .then(
            the_verdict_is(Verdict.CONFIRMED)
        )


@pytest.mark.unit
def test_a_rule_whose_deadline_s_evaluation_is_not_read_yet_is_read_again() -> None:
    # Evaluated every five minutes and dropping a service gone at the second without it,
    # as a rule that does not say does. The look at the deadline lands before that
    # evaluation can be read, and reads the one before it: still firing, on a series the
    # change took away. Refuted on it, a good change was put back.
    every_five_minutes = 5 * A_MINUTE_IN_SECONDS
    the_evaluation_before = AN_EVALUATION_SINCE_THE_CHANGE + A_MINUTE
    the_one_that_drops_it = the_evaluation_before + timedelta(seconds=every_five_minutes)
    the_deadline = (the_one_that_drops_it - ACTION_TIME).total_seconds()
    some_seconds_between_looks = 10

    Scenario() \
        .given(
            published := a_page_listening(),
            the_rule_is_read_before_it_drops_the_service := a_rule_reading_in_turn(
                *2 * [a_rule_standing(
                    service_is=ServiceUnderRule.NOT_NORMAL,
                    evaluated_at=the_evaluation_before,
                    interval_seconds=every_five_minutes,
                    held_over_for_seconds=every_five_minutes
                )],
                a_rule_standing(
                    service_is=ServiceUnderRule.NORMAL_FOR_WANT_OF_DATA,
                    evaluated_at=the_one_that_drops_it,
                    interval_seconds=every_five_minutes,
                    held_over_for_seconds=every_five_minutes
                )
            )
        ) \
        .when(
            lambda: what_watching_the_service_settled(*watched_with(
                metrics_reading(_a_window_of_a_service_back_since_the_change()),
                an_action_in_force_at_once,
                publisher=published.append,
                read_the_rule=the_rule_is_read_before_it_drops_the_service,
                now=a_clock_reading_at(ACTION_TIME, the_deadline - some_seconds_between_looks,
                                       the_deadline, the_deadline + some_seconds_between_looks)
            ))
        ) \
        .then(all_of(
            the_verdict_is(Verdict.CONFIRMED),
            the_wait_allowed(published, the_deadline),
            each_look_reported(published, recoveries=(False, False, True))
        ))


@pytest.mark.unit
def test_a_rule_whose_first_evaluation_since_the_change_is_read_past_its_deadline_is_judged(
) -> None:
    # Evaluated every ten seconds, it is first evaluated over the time since the change
    # just as the deadline comes. The look at the deadline reads one from before that,
    # which is no reason to say there was none.
    some_interval_seconds = 10
    the_deadline = A_MINUTE_IN_SECONDS + 2 * some_interval_seconds
    over_minutes_before_the_change = A_MINUTE_IN_SECONDS - some_interval_seconds

    Scenario() \
        .given(
            published := a_page_listening(),
            the_rule_is_read_late := a_rule_reading_in_turn(*(
                a_rule_standing(
                    service_is=service_is,
                    evaluated_at=_so_long_after(evaluated),
                    interval_seconds=some_interval_seconds,
                    held_over_for_seconds=some_interval_seconds
                ) for service_is, evaluated in (
                    (ServiceUnderRule.NOT_NORMAL, over_minutes_before_the_change),
                    (ServiceUnderRule.NORMAL, the_deadline)
                )
            ))
        ) \
        .when(
            lambda: what_watching_the_service_settled(*watched_with(
                metrics_reading(a_recovered_window()),
                an_action_in_force_at_once,
                publisher=published.append,
                read_the_rule=the_rule_is_read_late,
                now=a_clock_reading_at(ACTION_TIME, the_deadline,
                                       the_deadline + some_interval_seconds)
            ))
        ) \
        .then(all_of(
            the_verdict_is(Verdict.CONFIRMED),
            the_wait_allowed(published, the_deadline)
        ))


@pytest.mark.unit
def test_a_rule_never_evaluated_again_by_its_deadline_reaches_no_verdict() -> None:
    # Looked at again for as long as a read may go unanswered, and then a person's. What it
    # still says was too early to rule its stopping out, so refuting on it could put back a
    # change that worked.
    the_deadline = _THE_RULES_DEADLINE_IN_SECONDS
    the_grace_ends = the_deadline + A_SHORT_WAIT_IN_SECONDS
    some_seconds_short = 10

    Scenario() \
        .given(
            published := a_page_listening(),
            the_rule_is_evaluated_no_more := a_rule_reading(a_rule_standing(
                service_is=ServiceUnderRule.NOT_NORMAL, evaluated_at=AN_EVALUATION_SINCE_THE_CHANGE
            ))
        ) \
        .when(
            lambda: what_watching_the_service_settled(*watched_with(
                metrics_reading(a_still_failing_window()),
                an_action_in_force_at_once,
                publisher=published.append,
                read_the_rule=the_rule_is_evaluated_no_more,
                now=a_clock_reading_at(ACTION_TIME, the_deadline,
                                       the_grace_ends - some_seconds_short, the_grace_ends)
            ))
        ) \
        .then(all_of(
            the_verdict_is(Verdict.ESCALATED),
            the_reason_mentions("was not evaluated again by the end of the time it allows"),
            each_look_reported(published, recoveries=(False, False, False))
        ))


@pytest.mark.unit
def test_a_rule_confirming_the_action_still_records_the_minute_the_metrics_date() -> None:
    # The rule decides the verdict, not the minute. When the service came back is
    # a fact the metrics hold, and the write-up reads it.
    the_minute_it_came_back = the_first_calm_minute_after_the_failure(
        a_window_recovered_before_the_action()
    )

    Scenario() \
        .given(
            published := a_page_listening(),
            the_rule_resolved := a_rule_reading(a_rule_standing(
                service_is=ServiceUnderRule.NORMAL, evaluated_at=AN_EVALUATION_SINCE_THE_CHANGE
            ))
        ) \
        .when(
            lambda: what_watching_the_service_settled(*watched_with(
                metrics_reading(a_window_recovered_before_the_action()),
                an_action_in_force_at_once,
                publisher=published.append,
                read_the_rule=the_rule_resolved,
                now=a_clock_frozen_at(ACTION_TIME)
            ))
        ) \
        .then(all_of(
            the_verdict_is(Verdict.CONFIRMED),
            the_recovery_was_recorded_at(published, the_minute_it_came_back)
        ))


@pytest.mark.unit
def test_a_rule_that_could_never_be_read_reaches_no_verdict() -> None:
    # Not refuted: nothing said the rule was still firing. Refuting would put a
    # change back on a measurement nobody took.
    Scenario() \
        .given(
            nobody_can_read_the_rule := a_rule_nobody_can_read()
        ) \
        .when(
            lambda: what_watching_the_service_settled(*watched_with(
                metrics_reading(a_recovered_window()),
                an_action_in_force_at_once,
                read_the_rule=nobody_can_read_the_rule,
                now=a_clock_that_runs_out_after_one_look(ACTION_TIME)
            ))
        ) \
        .then(
            all_of(
                the_verdict_is(Verdict.ESCALATED),
                the_reason_mentions("the rule that fired could not be read")
            )
        )


@pytest.mark.unit
def test_a_window_that_never_departed_does_not_refute_an_action_the_rule_judges() -> None:
    # The metrics get no verdict of their own on an action the rule judges. A
    # window with nothing departed in it says nothing the rule has not, and
    # refuting on it would put back a change the rule found had worked.
    Scenario() \
        .given(
            the_rule_resolved := a_rule_reading(a_rule_standing(
                service_is=ServiceUnderRule.NORMAL, evaluated_at=AN_EVALUATION_SINCE_THE_CHANGE
            ))
        ) \
        .when(
            lambda: what_watching_the_service_settled(*watched_with(
                metrics_reading(a_window_that_never_departed()),
                an_action_in_force_at_once,
                read_the_rule=the_rule_resolved,
                now=a_clock_frozen_at(ACTION_TIME)
            ))
        ) \
        .then(
            the_verdict_is(Verdict.CONFIRMED)
        )


@pytest.mark.unit
def test_metrics_that_cannot_be_read_do_not_keep_the_rule_from_judging() -> None:
    # On the rule's path the window is read only to date the recovery, so a
    # window that cannot be read costs that date and nothing more: the rule
    # still says whether the action held.
    Scenario() \
        .given(
            the_rule_resolved := a_rule_reading(a_rule_standing(
                service_is=ServiceUnderRule.NORMAL, evaluated_at=AN_EVALUATION_SINCE_THE_CHANGE
            ))
        ) \
        .when(
            lambda: what_watching_the_service_settled(*watched_with(
                a_read_that_never_answers(),
                an_action_in_force_at_once,
                read_the_rule=the_rule_resolved,
                now=a_clock_that_runs_out_after_one_look(ACTION_TIME)
            ))
        ) \
        .then(
            the_verdict_is(Verdict.CONFIRMED)
        )


@pytest.mark.unit
def test_a_rule_that_measured_the_service_normal_confirms_with_no_minute_reported() -> None:
    # The rule measured the service since the change, which is all its minutes could
    # have said.
    Scenario() \
        .given(
            published := a_page_listening(),
            the_rule_resolved := a_rule_reading(a_rule_standing(
                service_is=ServiceUnderRule.NORMAL, evaluated_at=AN_EVALUATION_SINCE_THE_CHANGE
            ))
        ) \
        .when(
            lambda: what_watching_the_service_settled(*watched_with(
                metrics_reading(_a_window_ending_before_the_change()),
                an_action_in_force_at_once,
                publisher=published.append,
                read_the_rule=the_rule_resolved,
                now=a_clock_that_runs_out_after_one_look(ACTION_TIME)
            ))
        ) \
        .then(all_of(
            the_verdict_is(Verdict.CONFIRMED),
            the_looks_saw_no_minute(published, expected=(False,))
        ))


# What a person is told of a rule that found no data over a service not known to be still
# reporting: where it was firing again by its deadline, and where it never was.
_FIRED_AGAIN_AFTER_FINDING_NO_DATA = (
    "the rule that fired found no data after the change and then fired again, and whether "
    "the service was still reporting when it found none could not be told - so neither "
    "could whether the change helped"
)
_FOUND_NO_DATA_TO_THE_END = (
    "the rule that fired found no data after the change, and whether the service was still "
    "reporting when it was last evaluated could not be told - so neither could whether it "
    "had recovered"
)

_NOT_EVALUATED_AGAIN = (
    "the rule that fired was not evaluated again by the end of the time it allows, and every "
    "evaluation before then was too early to rule its stopping out - so nothing was measured "
    "either way"
)
_NO_MINUTE_READ_WHILE_QUIET = (
    "the rule that fired stopped firing, but no minute of the service could be read since the "
    "change - so whether it recovered or only stopped reporting could not be told"
)

# The two ways no minute of the service since the change is read.
_NO_MINUTE_IS_READ = pytest.mark.parametrize("the_service_unread", [
    pytest.param(lambda: metrics_reading(_a_window_ending_before_the_change()),
                 id="no-minute-since-the-change"),
    pytest.param(lambda: a_read_that_never_answers(), id="metrics-unreadable")
])


@pytest.mark.unit
@_NO_MINUTE_IS_READ
def test_a_rule_normal_on_what_may_be_from_before_the_change_is_read_again(
    the_service_unread: Callable[[], ReadTheService]
) -> None:
    # A rule held normal over a service gone since is as normal as one that measured
    # it. An evaluation later what it says was measured since the change, minute or none.
    Scenario() \
        .given(
            published := a_page_listening(),
            the_rule_stays_normal := a_rule_reading_in_turn(
                a_rule_standing(service_is=ServiceUnderRule.NORMAL,
                                evaluated_at=AN_EVALUATION_SINCE_THE_CHANGE,
                                held_over_for_seconds=A_MINUTE_IN_SECONDS),
                a_rule_standing(service_is=ServiceUnderRule.NORMAL,
                                evaluated_at=THE_EVALUATION_AFTER_THAT,
                                held_over_for_seconds=A_MINUTE_IN_SECONDS)
            )
        ) \
        .when(
            lambda: what_watching_the_service_settled(*watched_with(
                the_service_unread(),
                an_action_in_force_at_once,
                publisher=published.append,
                read_the_rule=the_rule_stays_normal,
                now=a_clock_frozen_at(ACTION_TIME)
            ))
        ) \
        .then(all_of(
            the_verdict_is(Verdict.CONFIRMED),
            each_look_reported(published, recoveries=(False, True)),
            the_looks_saw_no_minute(published, expected=(True, False))
        ))


@pytest.mark.unit
@pytest.mark.parametrize(("too_early_by", "verdict", "because"), [
    pytest.param(timedelta(), Verdict.CONFIRMED, "the rule that fired stopped firing",
                 id="as-the-change-arrived"),
    pytest.param(timedelta(seconds=1), Verdict.ESCALATED,
                 "no minute of the service could be read since the change",
                 id="a-second-before-it")
])
def test_a_normal_that_could_not_have_been_measured_before_the_change_needs_no_minute(
    too_early_by: timedelta, verdict: Verdict, because: str
) -> None:
    # The boundary: the oldest evaluation the rule could still be repeating looked back
    # to the very instant the change was in force, or to just before it.
    some_range = timedelta(seconds=90)
    some_time_held_over = timedelta(minutes=2)

    Scenario() \
        .given(
            the_rule_is_normal := a_rule_reading(a_rule_standing(
                service_is=ServiceUnderRule.NORMAL,
                evaluated_at=ACTION_TIME + some_range + some_time_held_over - too_early_by,
                range_seconds=int(some_range.total_seconds()),
                held_over_for_seconds=int(some_time_held_over.total_seconds())
            ))
        ) \
        .when(
            lambda: what_watching_the_service_settled(*watched_with(
                metrics_reading(_a_window_ending_before_the_change()),
                an_action_in_force_at_once,
                read_the_rule=the_rule_is_normal,
                now=a_clock_that_runs_out_after_one_look(ACTION_TIME)
            ))
        ) \
        .then(all_of(
            the_verdict_is(verdict),
            the_reason_mentions(because)
        ))


@pytest.mark.unit
def test_a_normal_no_minute_confirmed_keeps_a_rule_firing_again_from_refuting_the_change() -> None:
    # The change may have worked and another fault come after it: with a minute read
    # while the rule was quiet, the change would have been confirmed there and then.
    Scenario() \
        .given(
            the_rule_fires_again := a_rule_reading_in_turn(
                a_rule_standing(service_is=ServiceUnderRule.NORMAL,
                                evaluated_at=AN_EVALUATION_SINCE_THE_CHANGE,
                                held_over_for_seconds=A_MINUTE_IN_SECONDS),
                a_rule_standing(service_is=ServiceUnderRule.NOT_NORMAL,
                                evaluated_at=THE_EVALUATION_AFTER_THAT,
                                held_over_for_seconds=A_MINUTE_IN_SECONDS)
            )
        ) \
        .when(
            lambda: what_watching_the_service_settled(*watched_with(
                metrics_reading(_a_window_ending_before_the_change()),
                an_action_in_force_at_once,
                read_the_rule=the_rule_fires_again,
                now=a_clock_reading_at(ACTION_TIME,
                                       _seconds_to(AN_EVALUATION_SINCE_THE_CHANGE),
                                       _THE_RULES_DEADLINE_IN_SECONDS)
            ))
        ) \
        .then(all_of(
            the_verdict_is(Verdict.ESCALATED),
            the_reason_is(
                "the rule that fired stopped firing after the change and then fired again, "
                "and no minute of the service could be read while it was quiet - so whether "
                "the change helped could not be told"
            )
        ))


@pytest.mark.unit
@pytest.mark.parametrize(("service_was", "evaluated_at"), [
    # It measured nothing then, so firing is its first measurement since the change.
    pytest.param(ServiceUnderRule.NORMAL_FOR_WANT_OF_DATA, AN_EVALUATION_SINCE_THE_CHANGE,
                 id="for-want-of-data"),
    # A lull the change had no part in.
    pytest.param(ServiceUnderRule.NORMAL, AN_EVALUATION_OVER_THE_ACTIONS_MINUTE,
                 id="over-minutes-from-before-the-change")
])
def test_a_normal_not_measured_since_the_change_keeps_no_firing_rule_from_refuting_it(
    service_was: ServiceUnderRule, evaluated_at: datetime
) -> None:
    Scenario() \
        .given(
            the_rule_fires_again := a_rule_reading_in_turn(
                a_rule_standing(service_is=service_was, evaluated_at=evaluated_at,
                                held_over_for_seconds=A_MINUTE_IN_SECONDS),
                a_rule_standing(service_is=ServiceUnderRule.NOT_NORMAL,
                                evaluated_at=THE_EVALUATION_AFTER_THAT,
                                held_over_for_seconds=A_MINUTE_IN_SECONDS)
            )
        ) \
        .when(
            lambda: what_watching_the_service_settled(*watched_with(
                metrics_reading(_a_window_ending_before_the_change()),
                an_action_in_force_at_once,
                read_the_rule=the_rule_fires_again,
                now=a_clock_reading_at(ACTION_TIME, _seconds_to(evaluated_at),
                                       _THE_RULES_DEADLINE_IN_SECONDS)
            ))
        ) \
        .then(
            the_verdict_is(Verdict.REFUTED)
        )


@pytest.mark.unit
def test_a_service_that_died_with_the_change_is_not_confirmed_on_what_the_rule_said_before(
) -> None:
    # The rule goes on saying normal of it for an evaluation, and then has nothing of it.
    some_seconds_in = 10

    Scenario() \
        .given(
            the_rule_drops_the_service := a_rule_reading_in_turn(
                a_rule_standing(service_is=ServiceUnderRule.NORMAL,
                                evaluated_at=AN_EVALUATION_SINCE_THE_CHANGE,
                                held_over_for_seconds=A_MINUTE_IN_SECONDS),
                a_rule_that_measured_nothing(evaluated_at=THE_EVALUATION_AFTER_THAT)
            )
        ) \
        .when(
            lambda: what_watching_the_service_settled(*watched_with(
                metrics_reading(_a_window_ending_before_the_change()),
                an_action_in_force_at_once,
                read_the_rule=the_rule_drops_the_service,
                now=a_clock_reading_at(ACTION_TIME, some_seconds_in, AN_HOUR_IN_SECONDS)
            ))
        ) \
        .then(all_of(
            the_verdict_is(Verdict.ESCALATED),
            the_reason_mentions("measured nothing of the service")
        ))


@pytest.mark.unit
def test_a_normal_that_may_be_from_before_the_change_confirms_beside_a_minute_since() -> None:
    # Any minute since will do, not the last by the evaluation. It takes a rule already
    # quiet as the change arrived, whose word is taken whatever the service does.
    Scenario() \
        .given(
            published := a_page_listening(),
            the_rule_is_normal := a_rule_reading(a_rule_standing(
                service_is=ServiceUnderRule.NORMAL,
                evaluated_at=_AN_EVALUATION_BEFORE_A_MINUTE_IS_OVER,
                held_over_for_seconds=A_MINUTE_IN_SECONDS
            ))
        ) \
        .when(
            lambda: what_watching_the_service_settled(*watched_with(
                metrics_reading(a_recovered_window()),
                an_action_in_force_at_once,
                publisher=published.append,
                read_the_rule=the_rule_is_normal,
                now=a_clock_that_runs_out_after_one_look(ACTION_TIME)
            ))
        ) \
        .then(all_of(
            the_verdict_is(Verdict.CONFIRMED),
            each_look_reported(published, recoveries=(True,))
        ))


@pytest.mark.unit
@_NO_MINUTE_IS_READ
def test_a_rule_gone_quiet_over_a_service_that_reports_nothing_reaches_no_verdict(
    the_service_unread: Callable[[], ReadTheService]
) -> None:
    # A rule quiet for want of data is as quiet over a service that stopped
    # reporting as over one that came back. Confirmed, the change that stopped it
    # reporting would stand as what fixed it; refuted, one that worked is put back.
    Scenario() \
        .given(
            published := a_page_listening(),
            the_rule_resolved := a_rule_reading(a_rule_standing(
                service_is=ServiceUnderRule.NORMAL_FOR_WANT_OF_DATA,
                evaluated_at=AN_EVALUATION_SINCE_THE_CHANGE
            ))
        ) \
        .when(
            lambda: what_watching_the_service_settled(*watched_with(
                the_service_unread(),
                an_action_in_force_at_once,
                publisher=published.append,
                read_the_rule=the_rule_resolved,
                now=a_clock_that_runs_out_after_one_look(ACTION_TIME)
            ))
        ) \
        .then(all_of(
            the_verdict_is(Verdict.ESCALATED),
            the_reason_mentions("no minute of the service could be read since the change"),
            each_look_reported(published, recoveries=(False,)),
            the_looks_saw_no_minute(published, expected=(True,))
        ))


@pytest.mark.unit
@pytest.mark.parametrize("reporting_lag_minutes", [
    pytest.param(0, id="over"),
    pytest.param(1, id="over-and-reported")
])
def test_a_rule_that_found_no_data_confirms_beside_a_minute_it_could_have_read(
    reporting_lag_minutes: int
) -> None:
    Scenario() \
        .given(
            the_rule_found_no_data := a_rule_reading(a_rule_standing(
                service_is=ServiceUnderRule.NORMAL_FOR_WANT_OF_DATA,
                evaluated_at=_when_the_first_whole_minute_is_reported(reporting_lag_minutes)
            ))
        ) \
        .when(
            lambda: what_watching_the_service_settled(*watched_with(
                metrics_reading(a_recovered_window()),
                an_action_in_force_at_once,
                reporting_lag_minutes=reporting_lag_minutes,
                read_the_rule=the_rule_found_no_data,
                now=a_clock_that_runs_out_after_one_look(ACTION_TIME)
            ))
        ) \
        .then(
            the_verdict_is(Verdict.CONFIRMED)
        )


@pytest.mark.unit
@pytest.mark.parametrize("reporting_lag_minutes", [
    pytest.param(0, id="not-over"),
    pytest.param(1, id="over-and-not-reported")
])
def test_a_rule_that_found_no_data_confirms_nothing_beside_a_minute_it_could_not_have_read(
    reporting_lag_minutes: int
) -> None:
    # The service may have been away while the rule found none of it, and come back failing
    # in the minute read: confirmed on that minute, a change that did nothing stood.
    Scenario() \
        .given(
            published := a_page_listening(),
            the_rule_found_no_data := a_rule_reading(a_rule_standing(
                service_is=ServiceUnderRule.NORMAL_FOR_WANT_OF_DATA,
                evaluated_at=(_when_the_first_whole_minute_is_reported(reporting_lag_minutes)
                              - timedelta(seconds=1))
            ))
        ) \
        .when(
            lambda: what_watching_the_service_settled(*watched_with(
                metrics_reading(a_still_failing_window()),
                an_action_in_force_at_once,
                reporting_lag_minutes=reporting_lag_minutes,
                publisher=published.append,
                read_the_rule=the_rule_found_no_data,
                now=a_clock_that_runs_out_after_one_look(ACTION_TIME)
            ))
        ) \
        .then(all_of(
            the_verdict_is(Verdict.ESCALATED),
            the_reason_is(_FOUND_NO_DATA_TO_THE_END),
            each_look_reported(published, recoveries=(False,))
        ))


@pytest.mark.unit
@pytest.mark.parametrize(("minutes_it_reported", "range_seconds", "found_no_data_at"), [
    pytest.param(1, A_MINUTE_IN_SECONDS, AN_EVALUATION_SINCE_THE_CHANGE + A_MINUTE,
                 id="long-before-the-minute-the-rule-looked-at"),
    pytest.param(2, 5 * A_MINUTE_IN_SECONDS, AN_EVALUATION_SINCE_THE_CHANGE + 4 * A_MINUTE,
                 id="within-the-range-the-rule-declares")
])
def test_a_rule_that_found_no_data_confirms_nothing_over_a_service_that_stopped_reporting(
    minutes_it_reported: int, range_seconds: int, found_no_data_at: datetime
) -> None:
    # The change did nothing, and the service went for good a minute or two later. What it
    # reported before that says nothing of when the rule found no data.
    Scenario() \
        .given(
            the_service_goes := metrics_reading(a_window_of(
                [CALM_RATE] * CALM_MINUTES
                + [FAILING_RATE] * (FAILING_MINUTES + minutes_it_reported)
            )),
            the_rule_found_no_data := a_rule_reading(a_rule_standing(
                service_is=ServiceUnderRule.NORMAL_FOR_WANT_OF_DATA,
                evaluated_at=found_no_data_at,
                range_seconds=range_seconds
            ))
        ) \
        .when(
            lambda: what_watching_the_service_settled(*watched_with(
                the_service_goes,
                an_action_in_force_at_once,
                read_the_rule=the_rule_found_no_data,
                now=a_clock_that_runs_out_after_one_look(ACTION_TIME)
            ))
        ) \
        .then(all_of(
            the_verdict_is(Verdict.ESCALATED),
            the_reason_is(_FOUND_NO_DATA_TO_THE_END)
        ))


@pytest.mark.unit
def test_no_data_beside_a_minute_not_over_keeps_a_rule_firing_again_from_refuting_the_change(
) -> None:
    # The change may have taken away what the rule counts, and another fault come before
    # the rule was next evaluated.
    Scenario() \
        .given(
            the_rule_fires_again := a_rule_reading_in_turn(
                a_rule_standing(service_is=ServiceUnderRule.NORMAL_FOR_WANT_OF_DATA,
                                evaluated_at=_AN_EVALUATION_BEFORE_A_MINUTE_IS_OVER),
                a_rule_standing(service_is=ServiceUnderRule.NOT_NORMAL,
                                evaluated_at=_AN_EVALUATION_BEFORE_A_MINUTE_IS_OVER + A_MINUTE)
            )
        ) \
        .when(
            lambda: what_watching_the_service_settled(*watched_with(
                metrics_reading(a_still_failing_window()),
                an_action_in_force_at_once,
                read_the_rule=the_rule_fires_again,
                now=a_clock_reading_at(
                    ACTION_TIME,
                    _seconds_to(_AN_EVALUATION_BEFORE_A_MINUTE_IS_OVER),
                    _seconds_to(_AN_EVALUATION_BEFORE_A_MINUTE_IS_OVER + A_MINUTE)
                )
            ))
        ) \
        .then(all_of(
            the_verdict_is(Verdict.ESCALATED),
            the_reason_is(_FIRED_AGAIN_AFTER_FINDING_NO_DATA)
        ))


@pytest.mark.unit
def test_no_data_over_minutes_from_before_the_change_keeps_no_firing_rule_from_refuting_it(
) -> None:
    # A lull the change had no part in, whatever minute was read since.
    Scenario() \
        .given(
            the_rule_fires_again := a_rule_reading_in_turn(
                a_rule_standing(service_is=ServiceUnderRule.NORMAL_FOR_WANT_OF_DATA,
                                evaluated_at=AN_EVALUATION_OVER_THE_ACTIONS_MINUTE),
                a_rule_standing(service_is=ServiceUnderRule.NOT_NORMAL,
                                evaluated_at=THE_EVALUATION_AFTER_THAT)
            )
        ) \
        .when(
            lambda: what_watching_the_service_settled(*watched_with(
                metrics_reading(a_still_failing_window()),
                an_action_in_force_at_once,
                read_the_rule=the_rule_fires_again,
                now=a_clock_reading_at(ACTION_TIME,
                                       _seconds_to(AN_EVALUATION_OVER_THE_ACTIONS_MINUTE),
                                       _THE_RULES_DEADLINE_IN_SECONDS)
            ))
        ) \
        .then(
            the_verdict_is(Verdict.REFUTED)
        )


@pytest.mark.unit
def test_a_rule_quiet_both_ways_and_firing_again_is_not_said_to_have_had_no_minute_read() -> None:
    # Normal with no minute read, and then no data beside a minute not reported yet.
    some_reporting_lag_minutes = 1
    normal_at = ACTION_TIME + A_MINUTE
    found_no_data_at = normal_at + A_MINUTE
    the_deadline = found_no_data_at + 2 * A_MINUTE

    Scenario() \
        .given(
            its_minute_comes_late := the_service_read_in_turn(
                _a_window_ending_before_the_change(), a_still_failing_window()
            ),
            the_rule_fires_again := a_rule_reading_in_turn(
                a_rule_standing(service_is=ServiceUnderRule.NORMAL,
                                evaluated_at=normal_at,
                                held_over_for_seconds=A_MINUTE_IN_SECONDS),
                a_rule_standing(service_is=ServiceUnderRule.NORMAL_FOR_WANT_OF_DATA,
                                evaluated_at=found_no_data_at,
                                held_over_for_seconds=A_MINUTE_IN_SECONDS),
                a_rule_standing(service_is=ServiceUnderRule.NOT_NORMAL,
                                evaluated_at=the_deadline,
                                held_over_for_seconds=A_MINUTE_IN_SECONDS)
            )
        ) \
        .when(
            lambda: what_watching_the_service_settled(*watched_with(
                its_minute_comes_late,
                an_action_in_force_at_once,
                reporting_lag_minutes=some_reporting_lag_minutes,
                read_the_rule=the_rule_fires_again,
                now=a_clock_reading_at(ACTION_TIME, _seconds_to(normal_at),
                                       _seconds_to(found_no_data_at), _seconds_to(the_deadline))
            ))
        ) \
        .then(all_of(
            the_verdict_is(Verdict.ESCALATED),
            the_reason_is(_FIRED_AGAIN_AFTER_FINDING_NO_DATA)
        ))


@pytest.mark.unit
@pytest.mark.parametrize(("quiet_as", "the_service"), [
    pytest.param(ServiceUnderRule.NORMAL, lambda: _a_window_ending_before_the_change(),
                 id="normal-with-no-minute-read"),
    pytest.param(ServiceUnderRule.NORMAL_FOR_WANT_OF_DATA, lambda: a_still_failing_window(),
                 id="no-data-beside-a-minute-not-over")
])
def test_a_rule_quiet_then_firing_and_never_evaluated_again_is_said_to_be_that(
    quiet_as: ServiceUnderRule, the_service: Callable[[], list[MetricBucket]]
) -> None:
    # The evaluation the deadline waited for never came, which a person can look into.
    some_time_held_over = 2 * A_MINUTE
    fired_again_at = _AN_EVALUATION_BEFORE_A_MINUTE_IS_OVER + A_MINUTE
    the_deadline = _seconds_to(fired_again_at + A_MINUTE)

    Scenario() \
        .given(
            the_rule_is_evaluated_no_more := a_rule_reading_in_turn(*(
                a_rule_standing(
                    service_is=service_is,
                    evaluated_at=evaluated_at,
                    held_over_for_seconds=int(some_time_held_over.total_seconds())
                ) for service_is, evaluated_at in (
                    (quiet_as, _AN_EVALUATION_BEFORE_A_MINUTE_IS_OVER),
                    (ServiceUnderRule.NOT_NORMAL, fired_again_at)
                )
            ))
        ) \
        .when(
            lambda: what_watching_the_service_settled(*watched_with(
                metrics_reading(the_service()),
                an_action_in_force_at_once,
                read_the_rule=the_rule_is_evaluated_no_more,
                now=a_clock_reading_at(ACTION_TIME,
                                       _seconds_to(_AN_EVALUATION_BEFORE_A_MINUTE_IS_OVER),
                                       the_deadline, the_deadline + A_SHORT_WAIT_IN_SECONDS)
            ))
        ) \
        .then(all_of(
            the_verdict_is(Verdict.ESCALATED),
            the_reason_mentions("was not evaluated again by the end of the time it allows")
        ))


@pytest.mark.unit
def test_a_rule_gone_quiet_confirms_at_the_look_that_finds_the_service_reporting() -> None:
    # A rule with no data for the service says nothing of when the next minute of it
    # is published, so a look with none is one more to wait for.
    Scenario() \
        .given(
            published := a_page_listening(),
            its_minute_comes_late := the_service_read_in_turn(
                _a_window_ending_before_the_change(), a_recovered_window()
            ),
            the_rule_resolved := a_rule_reading(a_rule_standing(
                service_is=ServiceUnderRule.NORMAL_FOR_WANT_OF_DATA,
                evaluated_at=AN_EVALUATION_SINCE_THE_CHANGE
            ))
        ) \
        .when(
            lambda: what_watching_the_service_settled(*watched_with(
                its_minute_comes_late,
                an_action_in_force_at_once,
                publisher=published.append,
                read_the_rule=the_rule_resolved,
                now=a_clock_frozen_at(ACTION_TIME)
            ))
        ) \
        .then(all_of(
            the_verdict_is(Verdict.CONFIRMED),
            each_look_reported(published, recoveries=(False, True)),
            the_looks_saw_no_minute(published, expected=(True, False))
        ))


@pytest.mark.unit
def test_a_service_first_seen_reporting_just_past_the_rules_deadline_still_confirms() -> None:
    # The look owed at the deadline is owed until it lands, as a failed read's is.
    some_seconds_in = 10
    the_deadline = _THE_RULES_DEADLINE_IN_SECONDS

    Scenario() \
        .given(
            its_minute_comes_late := the_service_read_in_turn(
                _a_window_ending_before_the_change(), _a_window_ending_before_the_change(),
                a_recovered_window()
            ),
            the_rule_resolved := a_rule_reading(a_rule_standing(
                service_is=ServiceUnderRule.NORMAL_FOR_WANT_OF_DATA,
                evaluated_at=AN_EVALUATION_SINCE_THE_CHANGE
            ))
        ) \
        .when(
            lambda: what_watching_the_service_settled(*watched_with(
                its_minute_comes_late,
                an_action_in_force_at_once,
                settings=some_mitigation_settings(),
                read_the_rule=the_rule_resolved,
                now=a_clock_reading_at(ACTION_TIME, some_seconds_in, the_deadline,
                                       the_deadline + some_seconds_in)
            ))
        ) \
        .then(
            the_verdict_is(Verdict.CONFIRMED)
        )


@pytest.mark.unit
def test_a_minute_read_at_an_earlier_look_is_the_service_reporting_all_the_same() -> None:
    # It was reported since the change, whichever look read it - so metrics that
    # cannot be read once the rule stops cost the recovery its date and no more.
    some_seconds_between_looks = 10

    Scenario() \
        .given(
            its_metrics_go_quiet := the_service_read_in_turn(
                a_still_failing_window(), AReadThatFailed(DONT_CARE_READ_FAILURE)
            ),
            the_rule_stops_firing := a_rule_reading_in_turn(
                a_rule_standing(
                    service_is=ServiceUnderRule.NOT_NORMAL,
                    evaluated_at=AN_EVALUATION_SINCE_THE_CHANGE
                ),
                a_rule_standing(service_is=ServiceUnderRule.NORMAL_FOR_WANT_OF_DATA,
                                evaluated_at=THE_EVALUATION_AFTER_THAT)
            )
        ) \
        .when(
            lambda: what_watching_the_service_settled(*watched_with(
                its_metrics_go_quiet,
                an_action_in_force_at_once,
                read_the_rule=the_rule_stops_firing,
                now=a_clock_reading_at(ACTION_TIME, some_seconds_between_looks,
                                       2 * some_seconds_between_looks, AN_HOUR_IN_SECONDS)
            ))
        ) \
        .then(
            the_verdict_is(Verdict.CONFIRMED)
        )


@pytest.mark.unit
def test_a_rule_still_firing_refutes_though_the_service_reported_no_minute() -> None:
    # Firing is a measurement of the service whatever its metrics say.
    Scenario() \
        .given(
            the_rule_still_fires := a_rule_reading(a_rule_standing(
                service_is=ServiceUnderRule.NOT_NORMAL, evaluated_at=THE_EVALUATION_AFTER_THAT
            ))
        ) \
        .when(
            lambda: what_watching_the_service_settled(*watched_with(
                metrics_reading(_a_window_ending_before_the_change()),
                an_action_in_force_at_once,
                read_the_rule=the_rule_still_fires,
                now=a_clock_that_runs_out_after_one_look(ACTION_TIME)
            ))
        ) \
        .then(
            the_verdict_is(Verdict.REFUTED)
        )


@pytest.mark.unit
def test_a_rule_still_firing_is_read_again_until_it_stops() -> None:
    # Polled, not read once: a rule firing inside its deadline is asked again,
    # and the evaluation that reads it normal confirms.
    Scenario() \
        .given(
            published := a_page_listening(),
            the_rule_stops_firing := a_rule_reading_in_turn(
                a_rule_standing(
                    service_is=ServiceUnderRule.NOT_NORMAL,
                    evaluated_at=AN_EVALUATION_SINCE_THE_CHANGE
                ),
                a_rule_standing(service_is=ServiceUnderRule.NORMAL,
                                evaluated_at=THE_EVALUATION_AFTER_THAT)
            )
        ) \
        .when(
            lambda: what_watching_the_service_settled(*watched_with(
                metrics_reading(a_still_failing_window()),
                an_action_in_force_at_once,
                publisher=published.append,
                read_the_rule=the_rule_stops_firing,
                now=a_clock_reading_at(ACTION_TIME, A_MINUTE_IN_SECONDS,
                                       2 * A_MINUTE_IN_SECONDS)
            ))
        ) \
        .then(all_of(
            the_verdict_is(Verdict.CONFIRMED),
            each_look_reported(published, recoveries=(False, True))
        ))


@pytest.mark.unit
@pytest.mark.parametrize("service_is", [ServiceUnderRule.NOT_NORMAL, ServiceUnderRule.NORMAL],
                         ids=["firing", "quiet"])
def test_a_rule_evaluated_over_minutes_before_the_change_is_said_to_have_read_none_since(
        service_is: ServiceUnderRule) -> None:
    # A look a second after a revert said the service was "still at the
    # incident's level", and write-ups read it as a verdict reached too soon.
    # The rule's evaluation still spanned minutes from before the change, so it
    # judged nothing the change did - firing or quiet.
    Scenario() \
        .given(
            published := a_page_listening(),
            the_rule_stops_firing := a_rule_reading_in_turn(
                a_rule_standing(
                    service_is=service_is, evaluated_at=AN_EVALUATION_OVER_THE_ACTIONS_MINUTE
                ),
                a_rule_standing(
                    service_is=ServiceUnderRule.NORMAL, evaluated_at=AN_EVALUATION_SINCE_THE_CHANGE
                )
            )
        ) \
        .when(
            lambda: what_watching_the_service_settled(*watched_with(
                metrics_reading(a_still_failing_window()),
                an_action_in_force_at_once,
                publisher=published.append,
                read_the_rule=the_rule_stops_firing,
                now=a_clock_reading_at(ACTION_TIME, A_MINUTE_IN_SECONDS,
                                       2 * A_MINUTE_IN_SECONDS)
            ))
        ) \
        .then(
            the_looks_saw_no_minute(published, expected=(True, False))
        )


@pytest.mark.unit
def test_an_evaluation_whose_range_begins_as_the_change_arrived_confirms_it() -> None:
    # The boundary: a range that starts at the very instant the change was in
    # force covers no minute before it.
    some_range_seconds = 60

    Scenario() \
        .given(
            the_rule_resolved := a_rule_reading(a_rule_standing(
                service_is=ServiceUnderRule.NORMAL,
                evaluated_at=ACTION_TIME + timedelta(seconds=some_range_seconds),
                range_seconds=some_range_seconds
            ))
        ) \
        .when(
            lambda: what_watching_the_service_settled(*watched_with(
                metrics_reading(a_still_failing_window()),
                an_action_in_force_at_once,
                read_the_rule=the_rule_resolved,
                now=a_clock_frozen_at(ACTION_TIME)
            ))
        ) \
        .then(
            the_verdict_is(Verdict.CONFIRMED)
        )


@pytest.mark.unit
def test_a_change_arriving_as_a_minute_turns_is_watched_past_the_first_evaluation_of_it() -> None:
    # The rule judges a change only by an evaluation whose whole range followed
    # it, and it evaluates on its own interval - so a change arriving a tenth of
    # a second after a minute turned is first judged a whole interval after its
    # range has passed. A wait ending there left its looks a tenth of a second to
    # read that evaluation, the one look left read the evaluation before, and a
    # revert that had worked was put back.
    a_tenth_of_a_second = timedelta(milliseconds=100)
    just_after_a_minute = THE_ACTIONS_MINUTE + a_tenth_of_a_second
    some_range_seconds = 2 * A_MINUTE_IN_SECONDS
    # The evaluation whose range began a tenth of a second too early, and the
    # first whose whole range followed the change - one interval later.
    the_evaluation_that_just_misses_it = THE_ACTIONS_MINUTE + timedelta(seconds=some_range_seconds)
    the_first_evaluation_of_it = the_evaluation_that_just_misses_it + A_MINUTE
    # The first look lands two tenths after the range and one interval have
    # passed since the change - the moment a wait ending there would have
    # ended; two tenths is not a relation, only "just after".
    a_look_just_after_the_old_deadline = (
        some_range_seconds + A_MINUTE_IN_SECONDS + 2 * a_tenth_of_a_second.total_seconds()
    )

    Scenario() \
        .given(
            the_rule_judges_it_late := a_rule_reading_in_turn(
                a_rule_standing(
                    service_is=ServiceUnderRule.NOT_NORMAL,
                    evaluated_at=the_evaluation_that_just_misses_it,
                    range_seconds=some_range_seconds
                ),
                a_rule_standing(
                    service_is=ServiceUnderRule.NORMAL,
                    evaluated_at=the_first_evaluation_of_it,
                    range_seconds=some_range_seconds
                )
            )
        ) \
        .when(
            lambda: what_watching_the_service_settled(*watched_with(
                metrics_reading(a_still_failing_window()),
                an_action_in_force_at_once,
                settings=some_mitigation_settings(),
                read_the_rule=the_rule_judges_it_late,
                now=a_clock_reading_at(just_after_a_minute, a_look_just_after_the_old_deadline,
                                       _A_LOOK_PAST_THE_CONFIGURED_WAIT)
            ))
        ) \
        .then(
            the_verdict_is(Verdict.CONFIRMED)
        )


@pytest.mark.unit
@_THE_RULE_SAYS_NOTHING
def test_a_rule_unreadable_at_first_is_judged_once_it_can_be_read(
    nothing: AlertRuleStanding | Exception
) -> None:
    # Two looks well inside the wait, the second reading the rule again.
    some_seconds_between_looks = 10

    Scenario() \
        .given(
            the_rule_answers_late := a_rule_reading_in_turn(
                nothing,
                a_rule_standing(service_is=ServiceUnderRule.NORMAL,
                                evaluated_at=AN_EVALUATION_SINCE_THE_CHANGE)
            )
        ) \
        .when(
            lambda: what_watching_the_service_settled(*watched_with(
                metrics_reading(a_still_failing_window()),
                an_action_in_force_at_once,
                read_the_rule=the_rule_answers_late,
                now=a_clock_reading_at(
                    ACTION_TIME, some_seconds_between_looks, 2 * some_seconds_between_looks
                )
            ))
        ) \
        .then(
            the_verdict_is(Verdict.CONFIRMED)
        )


@pytest.mark.unit
@_THE_RULE_SAYS_NOTHING
def test_a_rule_read_firing_and_unreadable_at_its_deadline_is_read_again(
    nothing: AlertRuleStanding | Exception
) -> None:
    # The levels' defect on the rule's path. The deadline is the evaluation from
    # which a rule still firing rules its stopping out, so an evaluation read
    # before it firing was too early to rule that out - and refuted on it, a
    # revert whose rule stopped at the deadline was put back.
    some_seconds_in = 10
    the_deadline = _THE_RULES_DEADLINE_IN_SECONDS

    Scenario() \
        .given(
            the_rule_stops_after_a_failed_read := a_rule_reading_in_turn(
                a_rule_standing(service_is=ServiceUnderRule.NOT_NORMAL,
                                evaluated_at=AN_EVALUATION_SINCE_THE_CHANGE),
                nothing,
                a_rule_standing(service_is=ServiceUnderRule.NORMAL,
                                evaluated_at=THE_EVALUATION_AFTER_THAT)
            )
        ) \
        .when(
            lambda: what_watching_the_service_settled(*watched_with(
                metrics_reading(a_still_failing_window()),
                an_action_in_force_at_once,
                settings=some_mitigation_settings(),
                read_the_rule=the_rule_stops_after_a_failed_read,
                now=a_clock_reading_at(ACTION_TIME, some_seconds_in, the_deadline,
                                       the_deadline + some_seconds_in)
            ))
        ) \
        .then(
            the_verdict_is(Verdict.CONFIRMED)
        )


@pytest.mark.unit
def test_a_rule_read_firing_and_unreadable_past_its_deadline_reaches_no_verdict() -> None:
    # Unlike a rule never read, its last word was that it was firing - but
    # said too early to rule its stopping out, and nothing from the deadline on
    # was ever read.
    # Nothing measured it, as nothing measures a service unread past its
    # deadline, so no verdict is reached.
    some_seconds_in = 10

    Scenario() \
        .given(
            the_rule_goes_quiet_firing := a_rule_reading_in_turn(
                a_rule_standing(service_is=ServiceUnderRule.NOT_NORMAL,
                                evaluated_at=AN_EVALUATION_SINCE_THE_CHANGE),
                AReadThatFailed(DONT_CARE_RULE_FAILURE)
            )
        ) \
        .when(
            lambda: what_watching_the_service_settled(*watched_with(
                metrics_reading(a_still_failing_window()),
                an_action_in_force_at_once,
                read_the_rule=the_rule_goes_quiet_firing,
                now=a_clock_reading_at(ACTION_TIME, some_seconds_in, AN_HOUR_IN_SECONDS)
            ))
        ) \
        .then(all_of(
            the_verdict_is(Verdict.ESCALATED),
            the_reason_mentions("could not be read once the time it allows had run out")
        ))


@pytest.mark.unit
def test_a_rule_unreadable_at_its_deadline_and_never_read_since_the_change_escalates() -> None:
    # Unlike a rule read firing since the change: the last thing it said was
    # about minutes from before it, so it never said the change had not helped.
    some_seconds_in = 10

    Scenario() \
        .given(
            the_rule_goes_quiet_unjudged := a_rule_reading_in_turn(
                a_rule_standing(
                    service_is=ServiceUnderRule.NOT_NORMAL,
                    evaluated_at=AN_EVALUATION_OVER_THE_ACTIONS_MINUTE
                ),
                AReadThatFailed(DONT_CARE_RULE_FAILURE)
            )
        ) \
        .when(
            lambda: what_watching_the_service_settled(*watched_with(
                metrics_reading(a_still_failing_window()),
                an_action_in_force_at_once,
                read_the_rule=the_rule_goes_quiet_unjudged,
                now=a_clock_reading_at(ACTION_TIME, some_seconds_in, AN_HOUR_IN_SECONDS)
            ))
        ) \
        .then(all_of(
            the_verdict_is(Verdict.ESCALATED),
            the_reason_mentions("no evaluation of the rule that fired")
        ))


@pytest.mark.unit
def test_a_rule_read_answering_after_the_deadline_it_was_asked_before_is_read_again() -> None:
    # The rule's path has the levels' defect: its evaluation is the rule as it
    # stood when it was asked, so a read asked in time is a look the wait was
    # owed however late it answers.
    Scenario() \
        .given(
            the_reads := ReadsThatTakeAnHour(ACTION_TIME),
            the_rule_answers_slowly := the_reads.reading_the_rule(
                a_rule_standing(
                    service_is=ServiceUnderRule.NOT_NORMAL,
                    evaluated_at=AN_EVALUATION_SINCE_THE_CHANGE
                ),
                a_rule_standing(service_is=ServiceUnderRule.NORMAL,
                                evaluated_at=THE_EVALUATION_AFTER_THAT)
            )
        ) \
        .when(
            lambda: what_watching_the_service_settled(*watched_with(
                metrics_reading(a_still_failing_window()),
                an_action_in_force_at_once,
                read_the_rule=the_rule_answers_slowly,
                now=the_reads.now
            ))
        ) \
        .then(
            the_verdict_is(Verdict.CONFIRMED)
        )


@pytest.mark.unit
def test_a_rule_read_failing_after_the_deadline_it_was_asked_before_is_not_the_last_look() -> None:
    Scenario() \
        .given(
            the_reads := ReadsThatTakeAnHour(ACTION_TIME),
            the_rule_fails_slowly := the_reads.reading_the_rule(
                AReadThatFailed(DONT_CARE_RULE_FAILURE),
                a_rule_standing(service_is=ServiceUnderRule.NORMAL,
                                evaluated_at=AN_EVALUATION_SINCE_THE_CHANGE)
            )
        ) \
        .when(
            lambda: what_watching_the_service_settled(*watched_with(
                metrics_reading(a_still_failing_window()),
                an_action_in_force_at_once,
                read_the_rule=the_rule_fails_slowly,
                now=the_reads.now
            ))
        ) \
        .then(
            the_verdict_is(Verdict.CONFIRMED)
        )


@pytest.mark.unit
def test_a_rule_that_cannot_be_read_is_said_to_have_gone_unanswered() -> None:
    Scenario() \
        .given(
            published := a_page_listening(),
            nobody_can_read_the_rule := a_rule_nobody_can_read()
        ) \
        .when(
            lambda: what_watching_the_service_settled(*watched_with(
                metrics_reading(a_recovered_window()),
                an_action_in_force_at_once,
                publisher=published.append,
                read_the_rule=nobody_can_read_the_rule,
                now=a_clock_that_runs_out_after_one_look(ACTION_TIME)
            ))
        ) \
        .then(
            _the_rule_read_was_said_unanswered(published)
        )


@pytest.mark.unit
def test_a_rule_that_measured_nothing_is_said_to_have_gone_unanswered_and_why() -> None:
    # The reason is the platform's, and the half a person acts on: a rule whose
    # query fails and one with nothing of the service are looked at in two places.
    Scenario() \
        .given(
            published := a_page_listening(),
            the_rule_measured_nothing := a_rule_reading(a_rule_that_measured_nothing())
        ) \
        .when(
            lambda: what_watching_the_service_settled(*watched_with(
                metrics_reading(a_recovered_window()),
                an_action_in_force_at_once,
                publisher=published.append,
                read_the_rule=the_rule_measured_nothing,
                now=a_clock_that_runs_out_after_one_look(ACTION_TIME)
            ))
        ) \
        .then(all_of(
            _the_rule_read_was_said_unanswered(
                published, what_was_asked="what the alert rule that fired says of the service",
                because=SOME_REASON_NOTHING_WAS_MEASURED
            ),
            each_look_reported(published, recoveries=())
        ))


@pytest.mark.unit
@pytest.mark.parametrize("answers", [
    pytest.param((a_rule_that_measured_nothing(),), id="at-every-look"),
    pytest.param((a_rule_that_measured_nothing(), AReadThatFailed(DONT_CARE_RULE_FAILURE)),
                 id="and-could-not-be-read-again")
])
def test_a_rule_that_only_ever_measured_nothing_reaches_no_verdict_and_is_said_to_have(
    answers: tuple[AlertRuleStanding | Exception, ...]
) -> None:
    # Not confirmed: that is not the rule having stopped. And not said to be unreadable:
    # that and a rule with nothing of the service are looked at in two places.
    some_seconds_in = 10

    Scenario() \
        .given(
            the_rule_tells_nothing := a_rule_reading_in_turn(*answers)
        ) \
        .when(
            lambda: what_watching_the_service_settled(*watched_with(
                metrics_reading(a_recovered_window()),
                an_action_in_force_at_once,
                read_the_rule=the_rule_tells_nothing,
                now=a_clock_reading_at(ACTION_TIME, some_seconds_in, AN_HOUR_IN_SECONDS)
            ))
        ) \
        .then(all_of(
            the_verdict_is(Verdict.ESCALATED),
            the_reason_mentions("measured nothing of the service since the change")
        ))


@pytest.mark.unit
@pytest.mark.parametrize("then", [
    pytest.param((a_rule_that_measured_nothing(),), id="until-the-end"),
    pytest.param((a_rule_that_measured_nothing(), AReadThatFailed(DONT_CARE_RULE_FAILURE)),
                 id="and-could-not-be-read-again")
])
def test_a_rule_that_measured_the_service_only_before_the_change_is_said_to_have_nothing_since(
    then: tuple[AlertRuleStanding | Exception, ...]
) -> None:
    # The commonest way to find no data: a look straight after the change reads the
    # incident still firing, and then there is nothing. Said to have had no evaluation
    # over the time since, it had one, which found nothing.
    some_seconds_in = 10

    Scenario() \
        .given(
            the_rule_fired_and_then_found_nothing := a_rule_reading_in_turn(
                a_rule_standing(
                    service_is=ServiceUnderRule.NOT_NORMAL,
                    evaluated_at=AN_EVALUATION_OVER_THE_ACTIONS_MINUTE
                ),
                *then
            )
        ) \
        .when(
            lambda: what_watching_the_service_settled(*watched_with(
                metrics_reading(a_still_failing_window()),
                an_action_in_force_at_once,
                read_the_rule=the_rule_fired_and_then_found_nothing,
                now=a_clock_reading_at(ACTION_TIME, some_seconds_in, *(
                    2 * some_seconds_in for _ in then[1:]
                ), AN_HOUR_IN_SECONDS)
            ))
        ) \
        .then(all_of(
            the_verdict_is(Verdict.ESCALATED),
            the_reason_mentions("measured nothing of the service since the change")
        ))


@pytest.mark.unit
@pytest.mark.parametrize(("since", "said"), [
    pytest.param((a_rule_that_measured_nothing(),),
                 "measured nothing of the service once the time it allows had run out",
                 id="not-measured"),
    pytest.param((a_rule_that_measured_nothing(), AReadThatFailed(DONT_CARE_RULE_FAILURE)),
                 "could not be read once the time it allows had run out",
                 id="not-measured-before-it-and-not-read-since")
])
def test_a_rule_that_told_nothing_since_its_deadline_says_whether_it_was_read_then(
    since: tuple[AlertRuleStanding | Exception, ...], said: str
) -> None:
    some_seconds_in = 10

    Scenario() \
        .given(
            the_rule_goes_quiet_firing := a_rule_reading_in_turn(
                a_rule_standing(service_is=ServiceUnderRule.NOT_NORMAL,
                                evaluated_at=AN_EVALUATION_SINCE_THE_CHANGE),
                *since
            )
        ) \
        .when(
            lambda: what_watching_the_service_settled(*watched_with(
                metrics_reading(a_still_failing_window()),
                an_action_in_force_at_once,
                read_the_rule=the_rule_goes_quiet_firing,
                now=a_clock_reading_at(ACTION_TIME, some_seconds_in, *(
                    2 * some_seconds_in for _ in since[1:]
                ), AN_HOUR_IN_SECONDS)
            ))
        ) \
        .then(all_of(
            the_verdict_is(Verdict.ESCALATED),
            the_reason_mentions(said)
        ))


@pytest.mark.unit
def test_a_rule_not_evaluated_since_it_was_changed_reaches_no_verdict() -> None:
    # Its platform dates it at the first instant there is, before which no range can
    # be looked back over.
    the_first_instant_there_is = datetime.min.replace(tzinfo=UTC)

    Scenario() \
        .given(
            the_rule_was_never_evaluated := a_rule_reading(
                a_rule_that_measured_nothing(evaluated_at=the_first_instant_there_is)
            )
        ) \
        .when(
            lambda: what_watching_the_service_settled(*watched_with(
                metrics_reading(a_recovered_window()),
                an_action_in_force_at_once,
                read_the_rule=the_rule_was_never_evaluated,
                now=a_clock_that_runs_out_after_one_look(ACTION_TIME)
            ))
        ) \
        .then(
            the_verdict_is(Verdict.ESCALATED)
        )


@pytest.mark.unit
@pytest.mark.parametrize(("minutes_since_the_change", "the_rule_went_quiet", "said"), [
    pytest.param(0, lambda: _a_rule_finding_no_data_at_its_deadline(),
                 _NO_MINUTE_READ_WHILE_QUIET, id="no-data-and-no-minute-since-the-change"),
    pytest.param(0, lambda: _a_rule_normal_on_what_it_held_over(),
                 _NO_MINUTE_READ_WHILE_QUIET, id="normal-and-no-minute-since-the-change"),
    pytest.param(1, lambda: _a_rule_finding_no_data_at_its_deadline(),
                 _FOUND_NO_DATA_TO_THE_END, id="no-data-and-gone-a-minute-after-the-change")
])
def test_a_service_gone_is_what_was_missing_though_the_rules_last_read_failed(
    caplog: pytest.LogCaptureFixture,
    minutes_since_the_change: int, the_rule_went_quiet: Callable[[], AlertRuleStanding], said: str
) -> None:
    # The rule was read since its deadline and had gone quiet. Said as a rule nobody could
    # read, a person would look at the rule, and it is the service that is not reporting.
    a_look_since_the_deadline = _seconds_to(THE_EVALUATION_AFTER_THAT + A_MINUTE)

    Scenario() \
        .given(
            the_service_goes := metrics_reading(
                _a_window_of_a_service_gone(after_minutes=minutes_since_the_change)
            ),
            its_last_read_fails := a_rule_reading_in_turn(
                the_rule_went_quiet(), AReadThatFailed(DONT_CARE_RULE_FAILURE)
            )
        ) \
        .when(
            lambda: what_watching_the_service_settled(*watched_with(
                the_service_goes,
                an_action_in_force_at_once,
                read_the_rule=its_last_read_fails,
                now=a_clock_reading_at(ACTION_TIME, a_look_since_the_deadline,
                                       a_look_since_the_deadline + A_SHORT_WAIT_IN_SECONDS)
            ))
        ) \
        .then(all_of(
            the_verdict_is(Verdict.ESCALATED),
            the_reason_is(said),
            one_record_was_logged(caplog, THE_JUDGE_BY_THE_RULE, logging.WARNING,
                                  "nothing was measured after the deadline",
                                  values={"missing": "metrics"})
        ))


@pytest.mark.unit
def test_a_rule_quiet_after_measuring_nothing_is_said_by_its_last_answer(
    caplog: pytest.LogCaptureFixture
) -> None:
    # Both answered since the deadline. The later one is what the rule says now.
    the_deadline = _THE_RULES_DEADLINE_IN_SECONDS
    some_seconds_past = 10

    Scenario() \
        .given(
            its_last_read_fails := a_rule_reading_in_turn(
                a_rule_standing(service_is=ServiceUnderRule.NOT_NORMAL,
                                evaluated_at=AN_EVALUATION_SINCE_THE_CHANGE),
                a_rule_that_measured_nothing(),
                _a_rule_finding_no_data_at_its_deadline(),
                AReadThatFailed(DONT_CARE_RULE_FAILURE)
            )
        ) \
        .when(
            lambda: what_watching_the_service_settled(*watched_with(
                metrics_reading(_a_window_ending_before_the_change()),
                an_action_in_force_at_once,
                read_the_rule=its_last_read_fails,
                now=a_clock_reading_at(ACTION_TIME, _seconds_to(AN_EVALUATION_SINCE_THE_CHANGE),
                                       the_deadline, the_deadline + some_seconds_past,
                                       the_deadline + A_SHORT_WAIT_IN_SECONDS)
            ))
        ) \
        .then(all_of(
            the_verdict_is(Verdict.ESCALATED),
            the_reason_is(_NO_MINUTE_READ_WHILE_QUIET),
            one_record_was_logged(caplog, THE_JUDGE_BY_THE_RULE, logging.WARNING,
                                  "nothing was measured after the deadline",
                                  values={"missing": "metrics"})
        ))


@pytest.mark.unit
@pytest.mark.parametrize(("the_service", "answered", "read_at"), [
    pytest.param(lambda: metrics_reading(_a_window_ending_before_the_change()),
                 lambda: a_rule_standing(service_is=ServiceUnderRule.NORMAL_FOR_WANT_OF_DATA,
                                         evaluated_at=AN_EVALUATION_SINCE_THE_CHANGE),
                 AN_EVALUATION_SINCE_THE_CHANGE, id="last-answered-before-its-deadline"),
    pytest.param(lambda: the_service_read_in_turn(
                     _a_window_ending_before_the_change(),
                     _a_window_of_a_service_back_since_the_change()),
                 lambda: _a_rule_finding_no_data_at_its_deadline(),
                 THE_EVALUATION_AFTER_THAT, id="the-minute-it-owed-was-read-at-the-last-look"),
    pytest.param(lambda: the_service_read_in_turn(
                     _a_window_ending_before_the_change(),
                     _a_window_of_a_service_back_since_the_change()),
                 lambda: a_rule_standing(service_is=ServiceUnderRule.NORMAL_FOR_WANT_OF_DATA,
                                         evaluated_at=AN_EVALUATION_SINCE_THE_CHANGE),
                 THE_EVALUATION_AFTER_THAT,
                 id="that-minute-was-read-and-the-rule-is-evaluated-no-more"),
    pytest.param(lambda: the_service_read_in_turn(
                     _a_window_whose_last_minute_fails_more_than_the_incident(),
                     AReadThatFailed(DONT_CARE_READ_FAILURE)),
                 lambda: a_rule_standing(service_is=ServiceUnderRule.NOT_NORMAL,
                                         evaluated_at=THE_EVALUATION_AFTER_THAT),
                 THE_EVALUATION_AFTER_THAT,
                 id="still-firing-by-the-evaluation-it-waits-for-as-more-requests-fail")
])
def test_a_rule_whose_last_read_failed_is_said_unread_where_its_last_answer_settles_nothing(
    caplog: pytest.LogCaptureFixture,
    the_service: Callable[[], ReadTheService], answered: Callable[[], AlertRuleStanding],
    read_at: datetime
) -> None:
    Scenario() \
        .given(
            its_last_read_fails := a_rule_reading_in_turn(
                answered(), AReadThatFailed(DONT_CARE_RULE_FAILURE)
            )
        ) \
        .when(
            lambda: what_watching_the_service_settled(*watched_with(
                the_service(),
                an_action_in_force_at_once,
                read_the_rule=its_last_read_fails,
                now=a_clock_reading_at(ACTION_TIME, _seconds_to(read_at),
                                       _THE_RULES_DEADLINE_IN_SECONDS + A_SHORT_WAIT_IN_SECONDS)
            ))
        ) \
        .then(all_of(
            the_verdict_is(Verdict.ESCALATED),
            the_reason_mentions("could not be read once the time it allows had run out"),
            one_record_was_logged(caplog, THE_JUDGE_BY_THE_RULE, logging.WARNING,
                                  "nothing was measured after the deadline",
                                  values={"missing": "rule"})
        ))


@pytest.mark.unit
@pytest.mark.parametrize(("still_says", "evaluated_at", "said"), [
    pytest.param(ServiceUnderRule.NORMAL_FOR_WANT_OF_DATA, _AN_EVALUATION_BEFORE_A_MINUTE_IS_OVER,
                 _FOUND_NO_DATA_TO_THE_END, id="quiet-and-unconfirmed"),
    pytest.param(ServiceUnderRule.NOT_NORMAL, AN_EVALUATION_SINCE_THE_CHANGE,
                 _NOT_EVALUATED_AGAIN, id="still-firing")
])
def test_a_rule_evaluated_no_more_is_said_to_be_that_though_its_last_read_failed(
    caplog: pytest.LogCaptureFixture,
    still_says: ServiceUnderRule, evaluated_at: datetime, said: str
) -> None:
    # The metrics answer every look and the rule answered at its deadline, by an evaluation
    # from before the one it waits for. Said as a rule nobody could read, a person would look
    # at why it does not answer, and it is why it is not evaluated that is to be found.
    the_deadline = _THE_RULES_DEADLINE_IN_SECONDS

    Scenario() \
        .given(
            its_last_read_fails := a_rule_reading_in_turn(
                a_rule_standing(service_is=still_says, evaluated_at=evaluated_at),
                AReadThatFailed(DONT_CARE_RULE_FAILURE)
            )
        ) \
        .when(
            lambda: what_watching_the_service_settled(*watched_with(
                metrics_reading(a_still_failing_window()),
                an_action_in_force_at_once,
                read_the_rule=its_last_read_fails,
                now=a_clock_reading_at(ACTION_TIME, the_deadline,
                                       the_deadline + A_SHORT_WAIT_IN_SECONDS)
            ))
        ) \
        .then(all_of(
            the_verdict_is(Verdict.ESCALATED),
            the_reason_is(said),
            one_record_was_logged(caplog, THE_JUDGE_BY_THE_RULE, logging.WARNING,
                                  "nothing was measured after the deadline",
                                  values={"missing": "rule"})
        ))


@pytest.mark.unit
def test_a_rule_not_evaluated_since_the_change_is_said_to_be_that_though_its_last_read_failed(
    caplog: pytest.LogCaptureFixture
) -> None:
    the_deadline = _THE_RULES_DEADLINE_IN_SECONDS

    Scenario() \
        .given(
            its_last_read_fails := a_rule_reading_in_turn(
                a_rule_standing(service_is=ServiceUnderRule.NOT_NORMAL,
                                evaluated_at=AN_EVALUATION_OVER_THE_ACTIONS_MINUTE),
                AReadThatFailed(DONT_CARE_RULE_FAILURE)
            )
        ) \
        .when(
            lambda: what_watching_the_service_settled(*watched_with(
                metrics_reading(a_still_failing_window()),
                an_action_in_force_at_once,
                read_the_rule=its_last_read_fails,
                now=a_clock_reading_at(ACTION_TIME, the_deadline,
                                       the_deadline + A_SHORT_WAIT_IN_SECONDS)
            ))
        ) \
        .then(all_of(
            the_verdict_is(Verdict.ESCALATED),
            the_reason_mentions("no evaluation of the rule that fired covered only the time since "
                                "the change"),
            one_record_was_logged(caplog, THE_JUDGE_BY_THE_RULE, logging.WARNING,
                                  "nothing was measured after the deadline",
                                  values={"missing": "rule"})
        ))


@pytest.mark.unit
def test_a_rule_that_measured_nothing_after_going_quiet_is_said_by_its_last_answer(
    caplog: pytest.LogCaptureFixture
) -> None:
    the_deadline = _THE_RULES_DEADLINE_IN_SECONDS
    some_seconds_past = 10

    Scenario() \
        .given(
            its_last_read_fails := a_rule_reading_in_turn(
                _a_rule_finding_no_data_at_its_deadline(),
                a_rule_that_measured_nothing(),
                AReadThatFailed(DONT_CARE_RULE_FAILURE)
            )
        ) \
        .when(
            lambda: what_watching_the_service_settled(*watched_with(
                metrics_reading(_a_window_ending_before_the_change()),
                an_action_in_force_at_once,
                read_the_rule=its_last_read_fails,
                now=a_clock_reading_at(ACTION_TIME, the_deadline, the_deadline + some_seconds_past,
                                       the_deadline + A_SHORT_WAIT_IN_SECONDS)
            ))
        ) \
        .then(all_of(
            the_verdict_is(Verdict.ESCALATED),
            the_reason_mentions("measured nothing of the service once the time it allows had run "
                                "out"),
            one_record_was_logged(caplog, THE_JUDGE_BY_THE_RULE, logging.WARNING,
                                  "nothing was measured after the deadline",
                                  values={"missing": "rule"})
        ))


def _a_rule_finding_no_data_at_its_deadline() -> AlertRuleStanding:
    return a_rule_standing(service_is=ServiceUnderRule.NORMAL_FOR_WANT_OF_DATA,
                           evaluated_at=THE_EVALUATION_AFTER_THAT)


def _a_rule_normal_on_what_it_held_over() -> AlertRuleStanding:
    """Normal by an evaluation that may be saying what it measured before the change."""
    return a_rule_standing(service_is=ServiceUnderRule.NORMAL,
                           evaluated_at=THE_EVALUATION_AFTER_THAT,
                           held_over_for_seconds=2 * A_MINUTE_IN_SECONDS)


def _a_window_whose_last_minute_fails_more_than_the_incident() -> list[MetricBucket]:
    """Clear for the first minute since the change, and then one failing more than the
    incident's did: too short to be a state yet."""
    return a_window_of(
        [CALM_RATE] * CALM_MINUTES + [FAILING_RATE] * FAILING_MINUTES
        + [CALM_RATE, 2 * FAILING_RATE]
    )


def _a_window_of_a_service_gone(after_minutes: int) -> list[MetricBucket]:
    """The incident's minutes, and so many more since the change before the service went."""
    return a_window_of(
        [CALM_RATE] * CALM_MINUTES + [FAILING_RATE] * (FAILING_MINUTES + after_minutes)
    )


@pytest.mark.unit
def test_the_rules_deadline_is_read_off_its_first_reading() -> None:
    # Read once, as the levels' deadline is: a rule whose range a later read
    # reported wider does not move the time the action was given.
    some_seconds_in = 10
    # Past the 150 seconds the first reading allows and inside what the wider
    # one would; forty seconds past is not a relation, only "past it".
    a_look_past_the_first_readings_deadline = 190
    long_after_either_deadline = 2 * AN_HOUR_IN_SECONDS

    Scenario() \
        .given(
            published := a_page_listening(),
            the_rule_widens := a_rule_reading_in_turn(
                a_rule_standing(
                    service_is=ServiceUnderRule.NOT_NORMAL,
                    evaluated_at=AN_EVALUATION_SINCE_THE_CHANGE,
                    range_seconds=A_MINUTE_IN_SECONDS
                ),
                a_rule_standing(
                    service_is=ServiceUnderRule.NOT_NORMAL,
                    evaluated_at=THE_EVALUATION_AFTER_THAT,
                    range_seconds=AN_HOUR_IN_SECONDS
                )
            )
        ) \
        .when(
            lambda: what_watching_the_service_settled(*watched_with(
                metrics_reading(a_still_failing_window()),
                an_action_in_force_at_once,
                settings=some_mitigation_settings(),
                publisher=published.append,
                read_the_rule=the_rule_widens,
                now=a_clock_reading_at(ACTION_TIME, some_seconds_in,
                                       a_look_past_the_first_readings_deadline,
                                       long_after_either_deadline)
            ))
        ) \
        .then(all_of(
            the_verdict_is(Verdict.REFUTED),
            each_look_reported(published, recoveries=(False, False))
        ))


def _so_long_after(seconds: float) -> datetime:
    """The moment that many seconds after the action, as the clocks here count."""
    return ACTION_TIME + timedelta(seconds=seconds)


def _when_the_first_whole_minute_is_reported(reporting_lag_minutes: int) -> datetime:
    """The moment the first minute wholly after the action is over and its source has
    reported it."""
    return THE_FIRST_WHOLE_MINUTE + A_MINUTE + timedelta(minutes=reporting_lag_minutes)


def _seconds_to(moment: datetime) -> float:
    """How long after the action a moment is, as the clocks here count."""
    return (moment - ACTION_TIME).total_seconds()


def _a_window_of_a_service_back_since_the_change() -> list[MetricBucket]:
    """The incident's minutes, and more calm ones since than any rule here is watched for."""
    return a_window_of(
        [CALM_RATE] * CALM_MINUTES + [FAILING_RATE] * FAILING_MINUTES + [CALM_RATE] * 8
    )


def _a_window_ending_before_the_change() -> list[MetricBucket]:
    """The incident's minutes and none since: the last is the action's own."""
    return a_window_of([CALM_RATE] * CALM_MINUTES + [FAILING_RATE] * FAILING_MINUTES)


def _the_rule_read_was_said_unanswered(
    published: list[IncidentEvent],
    what_was_asked: str = "the alert rule that fired",
    because: str | None = None
) -> Assertion[Settled]:
    """Said in these words, and for this reason where one is given."""
    def assertion(_settled: Settled) -> bool:
        why = {
            event.what_was_asked: event.because for event in published
            if isinstance(event, RetrievalUnanswered)
        }

        if what_was_asked not in why:
            raise AssertionError(
                f"Expected a read of [{what_was_asked}] to be said to have gone "
                f"unanswered, and the unanswered reads were {list(why)}."
            )

        if because is not None and why[what_was_asked] != because:
            raise AssertionError(
                f"Expected [{what_was_asked}] to be said to have gone unanswered "
                f"because [{because}], got [{why[what_was_asked]}]."
            )

        return True

    return assertion


# Where the judge by the rule logs from. The verdict is the Orchestrator's line; these are
# the things that went wrong on the way to one.
THE_JUDGE_BY_THE_RULE = "mitigation.watching.by_the_rule"


@pytest.mark.unit
def test_a_rule_gone_quiet_with_no_minute_read_is_logged_as_missing_the_metrics(
    caplog: pytest.LogCaptureFixture
) -> None:
    # The rule was read and had stopped firing: what was missing is a minute of the
    # service to confirm it with, so the rule is not where to look.
    Scenario() \
        .given(
            the_rule_resolved := a_rule_reading(a_rule_standing(
                service_is=ServiceUnderRule.NORMAL_FOR_WANT_OF_DATA,
                evaluated_at=AN_EVALUATION_SINCE_THE_CHANGE
            ))
        ) \
        .when(
            lambda: what_watching_the_service_settled(*watched_with(
                metrics_reading(_a_window_ending_before_the_change()),
                an_action_in_force_at_once,
                read_the_rule=the_rule_resolved,
                now=a_clock_that_runs_out_after_one_look(ACTION_TIME)
            ))
        ) \
        .then(
            one_record_was_logged(caplog, THE_JUDGE_BY_THE_RULE, logging.WARNING,
                                  "nothing was measured after the deadline",
                                  values={"missing": "metrics"})
        )


@pytest.mark.unit
def test_a_rule_that_found_no_data_and_is_evaluated_no_more_is_logged_as_missing_the_rule(
    caplog: pytest.LogCaptureFixture
) -> None:
    # The metrics answer every look, with minutes from since the change: what would
    # have settled it is the rule's next evaluation.
    the_deadline = _THE_RULES_DEADLINE_IN_SECONDS

    Scenario() \
        .given(
            the_rule_is_evaluated_no_more := a_rule_reading(a_rule_standing(
                service_is=ServiceUnderRule.NORMAL_FOR_WANT_OF_DATA,
                evaluated_at=_AN_EVALUATION_BEFORE_A_MINUTE_IS_OVER
            ))
        ) \
        .when(
            lambda: what_watching_the_service_settled(*watched_with(
                metrics_reading(a_still_failing_window()),
                an_action_in_force_at_once,
                read_the_rule=the_rule_is_evaluated_no_more,
                now=a_clock_reading_at(ACTION_TIME, the_deadline,
                                       the_deadline + A_SHORT_WAIT_IN_SECONDS)
            ))
        ) \
        .then(
            one_record_was_logged(caplog, THE_JUDGE_BY_THE_RULE, logging.WARNING,
                                  "nothing was measured after the deadline",
                                  values={"missing": "rule"})
        )


@pytest.mark.unit
def test_a_service_gone_when_its_rule_was_last_evaluated_is_logged_as_missing_the_metrics(
    caplog: pytest.LogCaptureFixture
) -> None:
    # The rule was evaluated as late as its deadline waits for. What is missing is the
    # minute that would say whether the service was still there.
    Scenario() \
        .given(
            the_service_goes := metrics_reading(a_window_of(
                [CALM_RATE] * CALM_MINUTES + [FAILING_RATE] * (FAILING_MINUTES + 1)
            )),
            the_rule_found_no_data := a_rule_reading(a_rule_standing(
                service_is=ServiceUnderRule.NORMAL_FOR_WANT_OF_DATA,
                evaluated_at=THE_EVALUATION_AFTER_THAT
            ))
        ) \
        .when(
            lambda: what_watching_the_service_settled(*watched_with(
                the_service_goes,
                an_action_in_force_at_once,
                read_the_rule=the_rule_found_no_data,
                now=a_clock_that_runs_out_after_one_look(ACTION_TIME)
            ))
        ) \
        .then(
            one_record_was_logged(caplog, THE_JUDGE_BY_THE_RULE, logging.WARNING,
                                  "nothing was measured after the deadline",
                                  values={"missing": "metrics"})
        )


@pytest.mark.unit
def test_a_rule_not_evaluated_since_the_change_is_logged_as_missing_the_rule(
    caplog: pytest.LogCaptureFixture
) -> None:
    Scenario() \
        .given(
            the_rule_is_evaluated_no_more := a_rule_reading(a_rule_standing(
                service_is=ServiceUnderRule.NOT_NORMAL,
                evaluated_at=AN_EVALUATION_OVER_THE_ACTIONS_MINUTE
            ))
        ) \
        .when(
            lambda: what_watching_the_service_settled(*watched_with(
                metrics_reading(a_still_failing_window()),
                an_action_in_force_at_once,
                read_the_rule=the_rule_is_evaluated_no_more,
                now=a_clock_that_runs_out_after_one_look(ACTION_TIME)
            ))
        ) \
        .then(
            one_record_was_logged(caplog, THE_JUDGE_BY_THE_RULE, logging.WARNING,
                                  "nothing was measured before the deadline",
                                  values={"missing": "rule"})
        )


@pytest.mark.unit
def test_a_rule_still_firing_and_not_evaluated_by_its_deadline_is_logged_as_missing_the_rule(
    caplog: pytest.LogCaptureFixture
) -> None:
    Scenario() \
        .given(
            the_rule_is_evaluated_no_more := a_rule_reading(a_rule_standing(
                service_is=ServiceUnderRule.NOT_NORMAL,
                evaluated_at=AN_EVALUATION_SINCE_THE_CHANGE
            ))
        ) \
        .when(
            lambda: what_watching_the_service_settled(*watched_with(
                metrics_reading(a_still_failing_window()),
                an_action_in_force_at_once,
                read_the_rule=the_rule_is_evaluated_no_more,
                now=a_clock_that_runs_out_after_one_look(ACTION_TIME)
            ))
        ) \
        .then(
            one_record_was_logged(caplog, THE_JUDGE_BY_THE_RULE, logging.WARNING,
                                  "nothing was measured after the deadline",
                                  values={"missing": "rule"})
        )


@pytest.mark.unit
def test_a_rule_unread_from_its_deadline_is_logged_as_missing_the_rule(
    caplog: pytest.LogCaptureFixture
) -> None:
    # Read once before the deadline, and never since.
    some_seconds_in = _seconds_to(AN_EVALUATION_SINCE_THE_CHANGE)
    the_deadline = _THE_RULES_DEADLINE_IN_SECONDS

    Scenario() \
        .given(
            the_rule_goes_unread := a_rule_reading_in_turn(
                a_rule_standing(service_is=ServiceUnderRule.NOT_NORMAL,
                                evaluated_at=AN_EVALUATION_SINCE_THE_CHANGE),
                AReadThatFailed(DONT_CARE_RULE_FAILURE)
            )
        ) \
        .when(
            lambda: what_watching_the_service_settled(*watched_with(
                metrics_reading(a_still_failing_window()),
                an_action_in_force_at_once,
                read_the_rule=the_rule_goes_unread,
                now=a_clock_reading_at(ACTION_TIME, some_seconds_in, the_deadline,
                                       the_deadline + A_SHORT_WAIT_IN_SECONDS)
            ))
        ) \
        .then(
            one_record_was_logged(caplog, THE_JUDGE_BY_THE_RULE, logging.WARNING,
                                  "nothing was measured after the deadline",
                                  values={"missing": "rule"})
        )


@pytest.mark.unit
def test_a_rule_that_could_not_be_read_is_logged_as_a_warning(
    caplog: pytest.LogCaptureFixture
) -> None:
    Scenario() \
        .given(
            nobody_can_read_the_rule := a_rule_nobody_can_read()
        ) \
        .when(
            lambda: what_watching_the_service_settled(*watched_with(
                metrics_reading(a_recovered_window()),
                an_action_in_force_at_once,
                read_the_rule=nobody_can_read_the_rule,
                now=a_clock_that_runs_out_after_one_look(ACTION_TIME)
            ))
        ) \
        .then(
            one_record_was_logged(caplog, THE_JUDGE_BY_THE_RULE, logging.WARNING,
                                  "alert rule could not be read", failure=AReadThatFailed)
        )


@pytest.mark.unit
def test_a_rule_that_measured_nothing_of_the_service_is_logged_as_a_warning(
    caplog: pytest.LogCaptureFixture
) -> None:
    Scenario() \
        .given(
            the_rule_measured_nothing := a_rule_reading(a_rule_that_measured_nothing())
        ) \
        .when(
            lambda: what_watching_the_service_settled(*watched_with(
                metrics_reading(a_recovered_window()),
                an_action_in_force_at_once,
                read_the_rule=the_rule_measured_nothing,
                now=a_clock_that_runs_out_after_one_look(ACTION_TIME)
            ))
        ) \
        .then(
            one_record_was_logged(caplog, THE_JUDGE_BY_THE_RULE, logging.WARNING,
                                  "alert rule measured nothing of the service",
                                  values={"rule": SOME_RULE})
        )


@pytest.mark.unit
def test_a_rule_that_could_never_be_read_is_logged_as_nothing_measured(
    caplog: pytest.LogCaptureFixture
) -> None:
    # The rule's path to the ending a service never read has, and logged the
    # same way because it is the same fact about the change left in place.
    Scenario() \
        .given(
            nobody_can_read_the_rule := a_rule_nobody_can_read()
        ) \
        .when(
            lambda: what_watching_the_service_settled(*watched_with(
                metrics_reading(a_recovered_window()),
                an_action_in_force_at_once,
                read_the_rule=nobody_can_read_the_rule,
                now=a_clock_that_runs_out_after_one_look(ACTION_TIME)
            ))
        ) \
        .then(
            one_record_was_logged(caplog, THE_JUDGE_BY_THE_RULE, logging.WARNING,
                                  "nothing was measured before the deadline",
                                  values={"missing": "rule"})
        )

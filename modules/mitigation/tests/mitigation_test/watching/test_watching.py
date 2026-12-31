"""The wait for a change to show in the service: the change arriving, the incident withdrawn,
what is read and said at each look, and what refutes a change whichever way it is judged.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from unittest.mock import MagicMock, call, create_autospec

import pytest
from argus_testkit import (
    Assertion,
    Kept,
    Scenario,
    all_of,
    it_waited,
    one_record_was_logged,
    the_answer_was,
)
from core import the_minute, to_iso
from core.still_wanted import StillWanted
from evidence_contract import AlertRuleStanding, MetricBucket, ServiceUnderRule
from incident_events import AwaitingRecovery, IncidentEvent, RecoveryChecked, RetrievalUnanswered
from mitigation import Verdict
from mitigation.arriving import Arrival, an_action_in_force_at_once
from mitigation.tier_ports import MetricsFetcher, RuleReader
from mitigation.watching import Settled, what_watching_the_service_settled

from mitigation_test.framework.builders import (
    ACTION_TIME,
    CALM_RATE,
    THE_ONSET,
    AClockSleptOn,
    a_clock_frozen_at,
    a_clock_reading_at,
    a_clock_that_runs_out_after_one_look,
    a_recovered_window,
    a_still_failing_window,
    a_window_that_never_departed,
    a_window_whose_readings_return_at,
    an_arrival_answering,
)
from mitigation_test.framework.watching import (
    A_DISCARD,
    A_FLAG_REVERT,
    A_MINUTE,
    A_MINUTE_LATE,
    A_RESTART,
    A_ROLLBACK,
    A_TENTH_FAILS,
    AN_EVALUATION_SINCE_THE_CHANGE,
    CALM,
    CLAIMED_AT,
    DONT_CARE_ARRIVAL_FAILURE,
    DONT_CARE_READ_FAILURE,
    DONT_CARE_RULE_FAILURE,
    MOST_REQUESTS_FAIL,
    SLOW,
    SOME_INCIDENT_ID,
    SOME_RULE,
    SOME_SERVICE,
    THE_FIRST_WHOLE_MINUTE_AFTER,
    AReadThatFailed,
    AServiceAsItRuns,
    Handed,
    Reads,
    ReadTheRule,
    ReadTheService,
    a_page_listening,
    a_read_that_never_answers,
    a_rule_nobody_can_read,
    a_rule_reading,
    a_rule_reading_in_turn,
    a_rule_standing,
    a_rule_that_measured_nothing,
    a_watch_as_it_runs,
    each_look_reported,
    it_was_watched_for_less_than,
    metrics_reading,
    metrics_recovering_only_after_the_action,
    metrics_whose_readings_return_on_the_second_look,
    metrics_whose_rows_return_in_the_actions_own_minute,
    the_looks_published_number,
    the_reason_does_not_mention,
    the_reason_mentions,
    the_recovery_was_recorded_at,
    the_service_was_looked_at,
    the_verdict_is,
    the_wait_was_announced,
    watched_with,
)


@pytest.mark.unit
def test_the_service_the_incident_is_on_is_read_for_the_rule_that_paged() -> None:
    # On the rule's path the window dates the recovery, and the minute it should
    # date is the one the rule's own series came back in. Read without the rule,
    # the window carries the five fixed series alone, and on an incident only
    # that series departed in the minute recorded is one nothing was wrong in -
    # so the read is for the rule. And of the service the alert is about, which is
    # not always the one acted on: a dependency restarted for this incident is
    # judged by whether this service came back.
    fetch_metrics: MagicMock = create_autospec(
        MetricsFetcher, instance=True, return_value=a_recovered_window()
    )

    Scenario() \
        .given(
            handed := _handed_reading_through(fetch_metrics, _reading_the_rule_stopped(),
                                              rule=SOME_RULE)
        ) \
        .when(
            lambda: what_watching_the_service_settled(*handed)
        ) \
        .then(
            _the_service_was_read_for(fetch_metrics, SOME_SERVICE, SOME_RULE)
        )


@pytest.mark.unit
def test_the_rule_that_paged_is_read_by_its_name() -> None:
    # The process holds one way to read rules for every incident, and which rule
    # this one is about is the alert's.
    read_rule = _reading_the_rule_stopped()

    Scenario() \
        .given(
            handed := _handed_reading_through(_metrics_of_a_service_that_recovered(), read_rule,
                                              rule=SOME_RULE)
        ) \
        .when(
            lambda: what_watching_the_service_settled(*handed)
        ) \
        .then(
            _the_rule_read_was(read_rule, SOME_RULE, SOME_SERVICE)
        )


@pytest.mark.unit
def test_an_alert_naming_no_rule_has_no_rule_read() -> None:
    # The process holds a way to read rules for every incident; an alert that named
    # none is judged without one.
    read_rule = _reading_the_rule_stopped()

    Scenario() \
        .given(
            handed := _handed_reading_through(_metrics_of_a_service_that_recovered(), read_rule,
                                              rule=None)
        ) \
        .when(
            lambda: what_watching_the_service_settled(*handed)
        ) \
        .then(
            _the_rule_was_never_read(read_rule)
        )


@pytest.mark.unit
def test_what_the_watch_says_is_published_for_the_incident_it_waits_on() -> None:
    published = a_page_listening()

    Scenario() \
        .when(
            lambda: what_watching_the_service_settled(*watched_with(
                metrics_reading(a_recovered_window()),
                an_action_in_force_at_once,
                publisher=published.append,
                now=a_clock_frozen_at(ACTION_TIME)
            ))
        ) \
        .then(
            _every_line_was_of(published, SOME_INCIDENT_ID)
        )


def _handed_reading_through(fetch_metrics: MagicMock,
                            read_rule: MagicMock,
                            *,
                            rule: str | None) -> Handed:
    """What the watch is handed for an alert that named `rule`, reading the service and
    its rule through these two, so a case can say what each was asked for."""
    watched, using = watched_with(_metrics_nobody_reads, an_action_in_force_at_once,
                                  now=a_clock_frozen_at(ACTION_TIME))

    return (replace(watched, waiting_on=replace(watched.waiting_on, rule=rule)),
            replace(using, fetch_metrics=fetch_metrics, read_rule=read_rule))


def _metrics_of_a_service_that_recovered() -> MagicMock:
    fetch_metrics: MagicMock = create_autospec(MetricsFetcher, instance=True,
                                               return_value=a_recovered_window())

    return fetch_metrics


def _reading_the_rule_stopped() -> MagicMock:
    """A read of a rule that stopped firing over the time since the change."""
    read_rule: MagicMock = create_autospec(
        RuleReader, instance=True,
        return_value=a_rule_standing(service_is=ServiceUnderRule.NORMAL,
                                     evaluated_at=AN_EVALUATION_SINCE_THE_CHANGE)
    )

    return read_rule


def _the_service_was_read_for(fetch_metrics: MagicMock,
                              service: str,
                              rule: str) -> Assertion[Settled]:
    """That every read of the metrics was of this service, for this rule."""
    def assertion(dont_care_answer: Settled) -> bool:
        expected = {"service": service, "rule": rule}
        asked = [read.kwargs for read in fetch_metrics.call_args_list]
        if not asked or any(keywords != expected for keywords in asked):
            raise AssertionError(
                f"Expected every read of the metrics to be made as {expected}, got {asked}."
            )

        return True

    return assertion


def _the_rule_read_was(read_rule: MagicMock, expected: str,
                       service: str) -> Assertion[Settled]:
    """The rule's standing read once, by the rule's name and for the service the
    incident is on - `call_args_list` compared directly, since a mock's own
    `assert_*` says less of what it got."""
    def assertion(dont_care_answer: Settled) -> bool:
        if read_rule.call_args_list != [call(expected, service=service)]:
            raise AssertionError(
                f"Expected the standing of rule [{expected}] read once for [{service}], got "
                f"{read_rule.call_args_list}."
            )

        return True

    return assertion


def _the_rule_was_never_read(read_rule: MagicMock) -> Assertion[Settled]:
    def assertion(dont_care_answer: Settled) -> bool:
        if read_rule.call_count:
            raise AssertionError(
                f"Expected no rule to be read for an alert that named none, and "
                f"one was read {read_rule.call_count} times."
            )

        return True

    return assertion


def _every_line_was_of(published: list[IncidentEvent], incident_id: str) -> Assertion[Settled]:
    def assertion(dont_care_answer: Settled) -> bool:
        told_of = {event.incident_id for event in published}

        if told_of != {incident_id}:
            raise AssertionError(
                f"Expected what the watch says published for the incident [{incident_id}] "
                f"alone, got it published for {told_of or 'nobody'}."
            )

        return True

    return assertion


@pytest.mark.unit
def test_an_action_withdrawn_mid_wait_reaches_no_verdict() -> None:
    # Withdrawn is not refuted. The action was taken and then abandoned, so
    # nothing was measured about it - and calling that "refuted" would record
    # evidence against a hypothesis that was never tested.
    Scenario() \
        .when(
            lambda: what_watching_the_service_settled(*watched_with(
                metrics_reading(a_still_failing_window()),
                an_action_in_force_at_once,
                still_wanted=_ended_before_the_first_look(),
                now=a_clock_frozen_at(ACTION_TIME)
            ))
        ) \
        .then(all_of(
            the_verdict_is(Verdict.STOPPED),
            the_reason_mentions("a person ended the incident before the verification wait "
                                "reached a verdict"),
            the_reason_does_not_mention("withdrawn")
        ))


@pytest.mark.unit
def test_a_withdrawn_wait_ends_at_its_next_look_rather_than_at_the_deadline() -> None:
    # The window is minutes long and this loop wakes every ten seconds anyway,
    # so the check costs nothing and the wait ends within one interval of the
    # withdrawal instead of at the end of a window nobody is waiting for.
    Scenario() \
        .given(
            fetch_metrics := _metrics_that_never_recover()
        ) \
        .when(
            lambda: what_watching_the_service_settled(*watched_with(
                fetch_metrics,
                an_action_in_force_at_once,
                still_wanted=_ended_during_the_first_look(),
                now=a_clock_frozen_at(ACTION_TIME)
            ))
        ) \
        .then(
            the_service_was_looked_at(fetch_metrics, times=1)
        )


@pytest.mark.unit
def test_a_wait_withdrawn_before_its_first_look_announces_nothing_and_looks_at_nothing() -> None:
    # The person who said stop has been answered. A wait announced after that,
    # and posted to Slack, tells them Argus is still at it.
    Scenario() \
        .given(
            fetch_metrics := _metrics_that_never_recover(),
            published := a_page_listening()
        ) \
        .when(
            lambda: what_watching_the_service_settled(*watched_with(
                fetch_metrics,
                an_action_in_force_at_once,
                still_wanted=_ended_before_the_first_look(),
                publisher=published.append,
                now=a_clock_frozen_at(ACTION_TIME)
            ))
        ) \
        .then(all_of(
            the_verdict_is(Verdict.STOPPED),
            the_service_was_looked_at(fetch_metrics, times=0),
            the_wait_was_announced(published, times=0)
        ))


@pytest.mark.unit
def test_a_wait_withdrawn_while_the_service_is_being_read_says_nothing_about_the_wait() -> None:
    # A read on a fast clock is long enough for the stop to land inside it, and
    # asked only before the read, the wait was announced and its first look
    # said after the person who stopped it had been answered.
    Scenario() \
        .given(
            the_stop := _AStopDuringALook(),
            published := a_page_listening()
        ) \
        .when(
            lambda: what_watching_the_service_settled(*watched_with(
                the_stop.while_reading_the_service(a_still_failing_window()),
                an_action_in_force_at_once,
                still_wanted=the_stop.still_wanted,
                publisher=published.append,
                now=a_clock_frozen_at(ACTION_TIME)
            ))
        ) \
        .then(all_of(
            the_verdict_is(Verdict.STOPPED),
            _nothing_about_the_wait_was_said(published)
        ))


@pytest.mark.unit
def test_a_wait_withdrawn_while_the_rule_is_being_read_says_nothing_about_the_wait() -> None:
    # The rule is read after the service, so a stop can land in it with the
    # service's read already back.
    Scenario() \
        .given(
            the_stop := _AStopDuringALook(),
            published := a_page_listening()
        ) \
        .when(
            lambda: what_watching_the_service_settled(*watched_with(
                metrics_reading(a_still_failing_window()),
                an_action_in_force_at_once,
                still_wanted=the_stop.still_wanted,
                publisher=published.append,
                read_the_rule=the_stop.while_reading_the_rule(a_rule_standing(
                    service_is=ServiceUnderRule.NOT_NORMAL,
                    evaluated_at=ACTION_TIME + A_MINUTE
                )),
                now=a_clock_frozen_at(ACTION_TIME)
            ))
        ) \
        .then(all_of(
            the_verdict_is(Verdict.STOPPED),
            _nothing_about_the_wait_was_said(published)
        ))


@pytest.mark.unit
def test_a_wait_withdrawn_while_a_rule_that_measured_nothing_is_read_says_no_more() -> None:
    # The same stop, on the look that learns nothing from the rule: that the look
    # failed is not said either.
    Scenario() \
        .given(
            the_stop := _AStopDuringALook(),
            published := a_page_listening()
        ) \
        .when(
            lambda: what_watching_the_service_settled(*watched_with(
                metrics_reading(a_still_failing_window()),
                an_action_in_force_at_once,
                still_wanted=the_stop.still_wanted,
                publisher=published.append,
                read_the_rule=the_stop.while_reading_the_rule(
                    a_rule_that_measured_nothing()
                ),
                now=a_clock_frozen_at(ACTION_TIME)
            ))
        ) \
        .then(all_of(
            the_verdict_is(Verdict.STOPPED),
            _nothing_was_said(published)
        ))


@pytest.mark.unit
def test_a_change_still_arriving_when_a_person_ends_the_incident_is_stopped() -> None:
    # The wait for the change made, over the same looks: no minute is read, and nothing is
    # said of a change that never had its chance.
    clock = AClockSleptOn(ACTION_TIME)

    Scenario() \
        .given(has_arrived := an_arrival_answering([Arrival.STILL_ARRIVING])) \
        .when(lambda: what_watching_the_service_settled(*watched_with(
            _metrics_nobody_reads, has_arrived, now=clock.now,
            sleep=clock.sleep, still_wanted=lambda: False,
            action=A_ROLLBACK, acted_from=ACTION_TIME
        ))) \
        .then(the_answer_was(Settled(
            Verdict.STOPPED,
            "a person ended the incident before the verification wait reached a verdict"
        )))


@pytest.mark.unit
def test_the_wait_is_announced_before_a_verdict_is_reached() -> None:
    # Production is in its new state by this point and nothing further is
    # decided until a whole minute has passed and been judged. A page that said
    # nothing until the verdict arrived would leave a reader unable to tell a
    # slow verification from a stuck one. Said on the first reading, which is
    # the earliest the figure it carries is known - the other side of that is
    # `test_the_wait_is_announced_once_the_service_has_been_read`.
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
            the_wait_was_announced(published, times=1)
        )


@pytest.mark.unit
def test_the_wait_says_which_minute_it_will_judge_from() -> None:
    # Not the minute the action fell inside: that one is aggregated over
    # seconds either side of the change and can only blur the two states
    # together. Saying which minute counts is what makes the wait checkable.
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
            _the_wait_will_judge_from(published, THE_FIRST_WHOLE_MINUTE_AFTER)
        )


@pytest.mark.unit
def test_each_look_at_the_service_is_published_with_what_it_saw() -> None:
    # The narration of a wait is the looking, not the waiting - a line per
    # check is what turns a blank two minutes into a page that is visibly
    # working.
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
            each_look_reported(published, recoveries=(True,))
        )


@dataclass(frozen=True)
class _Said:
    """One line of a wait's narration, kept as far as its order needs: which
    line it was, and what tells two lines of one kind apart."""

    kind: type[object]
    until_read_again: bool = False
    read_again: bool = False
    what_was_asked: str | None = None


# The lines a wait can say. A wait for a level and a wait for readings to
# return are one kind of line, told apart by what it waits for; so are a look
# and the look that saw a blind spot's rows back. What an unanswered read was
# asked for is quoted in the watch's own words, since it is what tells the
# service's read from the rule's.
_THE_WAIT = _Said(AwaitingRecovery)
_THE_WAIT_FOR_ITS_READINGS = _Said(AwaitingRecovery, until_read_again=True)
_A_LOOK = _Said(RecoveryChecked)
_THE_LOOK_THAT_READ_IT_AGAIN = _Said(RecoveryChecked, read_again=True)
_THE_METRICS_UNANSWERED = _Said(RetrievalUnanswered, what_was_asked="the service's metrics")
_THE_RULE_UNANSWERED = _Said(RetrievalUnanswered, what_was_asked="the alert rule that fired")
_NOTHING_SAID: tuple[_Said, ...] = ()

# Somewhere the narration lands, and one action watched with it.
type _Publish = Callable[[IncidentEvent], None]
type _Watched = Callable[[_Publish], Settled]


def _a_flag_reverted(publish: _Publish,
                     fetch_metrics: ReadTheService,
                     onset: datetime | None = None,
                     read_the_rule: ReadTheRule | None = None) -> Settled:
    """One flag revert on the incident, watched on a clock that never runs
    out - so the looks the metrics and the rule allow are the looks taken -
    and judged by the rule that paged where `read_the_rule` is given."""
    return what_watching_the_service_settled(*watched_with(
        fetch_metrics,
        an_action_in_force_at_once,
        action=A_FLAG_REVERT,
        acted_from=CLAIMED_AT,
        publisher=publish,
        onset=onset,
        read_the_rule=read_the_rule,
        now=a_clock_frozen_at(ACTION_TIME)
    ))


def _judged_on_its_levels(publish: _Publish) -> Settled:
    """A first look with no minute since the action, and a second that has
    one and finds the service recovered."""
    return _a_flag_reverted(publish, metrics_recovering_only_after_the_action())


def _judged_on_its_sight(publish: _Publish) -> Settled:
    """A blind spot whose rows come back in the action's own minute, and are
    read again on the second look."""
    return _a_flag_reverted(publish, metrics_whose_rows_return_in_the_actions_own_minute(),
                            onset=THE_ONSET)


def _judged_on_its_sight_at_the_first_look(publish: _Publish) -> Settled:
    """A blind spot whose rows are back by the first look, so the look the wait
    is announced on is the one that settles it."""
    return _a_flag_reverted(publish, metrics_reading(a_window_whose_readings_return_at(CALM_RATE)),
                            onset=THE_ONSET)


def _judged_on_its_receipt(publish: _Publish) -> Settled:
    """A discard on a service that publishes nothing, settled by what the
    store says it removed."""
    return what_watching_the_service_settled(*watched_with(
        metrics_reading([]),
        an_action_in_force_at_once,
        action=A_DISCARD,
        publisher=publish,
        onset=THE_ONSET,
        now=a_clock_that_runs_out_after_one_look(ACTION_TIME)
    ))


def _refuted_for_never_departing(publish: _Publish) -> Settled:
    """A restart on a service whose window never departed."""
    return what_watching_the_service_settled(*watched_with(
        metrics_reading(a_window_that_never_departed()),
        an_action_in_force_at_once,
        action=A_RESTART, publisher=publish,
        now=a_clock_that_runs_out_after_one_look(ACTION_TIME)
    ))


def _the_rule_stopped_firing() -> ReadTheRule:
    return a_rule_reading(a_rule_standing(service_is=ServiceUnderRule.NORMAL,
                                          evaluated_at=AN_EVALUATION_SINCE_THE_CHANGE))


def _judged_by_the_rule(publish: _Publish) -> Settled:
    """The rule read once, stopped firing over minutes since the change."""
    return _a_flag_reverted(publish, metrics_reading(a_recovered_window()),
                            read_the_rule=_the_rule_stopped_firing())


def _read_again_after_its_metrics_went_unanswered(publish: _Publish) -> Settled:
    """The service's read failing once, and answering recovered on the next."""
    return _a_flag_reverted(publish, _a_read_that_fails_once_then_answers(a_recovered_window()))


def _judged_by_the_rule_after_it_went_unanswered(publish: _Publish) -> Settled:
    """The rule's read failing once, and answering stopped on the next."""
    stopped = a_rule_standing(service_is=ServiceUnderRule.NORMAL,
                              evaluated_at=AN_EVALUATION_SINCE_THE_CHANGE)

    return _a_flag_reverted(publish, metrics_reading(a_recovered_window()),
                            read_the_rule=a_rule_reading_in_turn(
                                AReadThatFailed(DONT_CARE_RULE_FAILURE), stopped))


def _judged_by_the_rule_with_its_metrics_unanswered(publish: _Publish) -> Settled:
    """The service never read, and the rule stopped on the first pass - which
    the rule's path judges all the same, the window only dating the recovery."""
    return _a_flag_reverted(publish, a_read_that_never_answers(),
                            read_the_rule=_the_rule_stopped_firing())


@pytest.mark.unit
@pytest.mark.parametrize(("watched", "said"), [
    (_judged_on_its_levels, (_THE_WAIT, _A_LOOK, _A_LOOK)),
    (_judged_on_its_sight, (_THE_WAIT_FOR_ITS_READINGS, _A_LOOK, _THE_LOOK_THAT_READ_IT_AGAIN)),
    (_judged_on_its_sight_at_the_first_look,
     (_THE_WAIT_FOR_ITS_READINGS, _THE_LOOK_THAT_READ_IT_AGAIN)),
    (_judged_on_its_receipt, _NOTHING_SAID),
    (_refuted_for_never_departing, _NOTHING_SAID),
    (_judged_by_the_rule, (_THE_WAIT, _A_LOOK)),
    (_read_again_after_its_metrics_went_unanswered, (_THE_METRICS_UNANSWERED, _THE_WAIT, _A_LOOK)),
    (_judged_by_the_rule_after_it_went_unanswered, (_THE_RULE_UNANSWERED, _THE_WAIT, _A_LOOK)),
    (_judged_by_the_rule_with_its_metrics_unanswered,
     (_THE_METRICS_UNANSWERED, _THE_WAIT, _A_LOOK))
], ids=["levels", "sight", "sight-at-the-first-look", "receipt", "never-departed", "rule",
        "metrics-unanswered", "rule-unanswered", "rule-with-its-metrics-unanswered"])
def test_each_way_a_wait_is_judged_says_its_lines_in_order(watched: _Watched,
                                                           said: tuple[_Said, ...]) -> None:
    # The page and the Slack thread show these lines as they come, and the
    # postmortem numbers them, so their order is part of what a wait says - a
    # wait announced after the look that settled it read as Argus announcing
    # a verdict it had already reached. The cases beside this one count each
    # kind; this holds the order, for every way a wait can be judged.
    Scenario() \
        .given(
            published := a_page_listening()
        ) \
        .when(
            lambda: watched(published.append)
        ) \
        .then(
            _the_wait_said(published, said)
        )


@pytest.mark.unit
def test_a_read_that_could_not_be_answered_costs_one_pass_and_not_the_incident() -> None:
    # The verification loop is a poll with a deadline, and a read that raises
    # inside it used to end the incident rather than the pass: nothing catches
    # it, so the wait never returns, no verdict is recorded, and the walk
    # leaves the incident wherever it was. Twice observed against the real
    # stack, both times a metrics read timing out seconds after a flag was
    # reverted, and both times the shop had in fact recovered - so the incident
    # that was stranded was one whose mitigation had worked.
    #
    # Two claims, and they belong together because either alone is the wrong
    # behaviour. The pass is *said*, so a person reading the incident can see
    # why the verdict took longer than the window; and the loop carries on, so
    # the reading it could not take costs one pass of a poll that already has a
    # deadline. Carrying on silently would be the same incident with a gap
    # nobody can account for.
    #
    # Deliberately not a verdict of its own. The action here worked - the next
    # read finds the service recovered - and a loop that gave up on the first
    # unreadable pass would report a working mitigation as refuted, which is
    # worse than the stranding it replaced.
    Scenario() \
        .given(
            published := a_page_listening()
        ) \
        .when(
            lambda: what_watching_the_service_settled(*watched_with(
                _a_read_that_fails_once_then_answers(
                    a_recovered_window()
                ),
                an_action_in_force_at_once,
                publisher=published.append,
                now=a_clock_frozen_at(ACTION_TIME)
            ))
        ) \
        .then(all_of(
            the_verdict_is(Verdict.CONFIRMED),
            _the_unanswered_read_was_said(
                published, THE_FIRST_WHOLE_MINUTE_AFTER
            ),
            each_look_reported(published, recoveries=(True,))
        ))


@pytest.mark.unit
def test_a_change_the_platform_stopped_applying_reaches_no_verdict() -> None:
    # Not the ending of a service that could not be read, which reaches no verdict
    # either: here it was readable throughout and the *change*
    # never landed - a rolling update the platform is holding, so the revision the
    # action asked for never reached a replica.
    #
    # Why that is not a refutation. Every minute since the action is a minute the
    # old code was serving, so nothing about this hypothesis was tested at all.
    # `REFUTED` would mark it tested, put the change back and strike the
    # explanation off, which is three wrong things done on no measurement - and
    # the explanation may well have been right, since it never had its chance.
    #
    # Why it does not wait for the window to run out either. Nothing is going to
    # change: the platform has stopped converging this deployment, which is a
    # state it reports rather than a duration anybody has to judge. Polling to the
    # deadline would spend the whole verification window learning what the first
    # look already said.
    Scenario() \
        .when(
            lambda: what_watching_the_service_settled(*watched_with(
                metrics_reading(a_still_failing_window()),
                _a_platform_that_has_stopped_applying_it(),
                now=a_clock_frozen_at(ACTION_TIME)
            ))
        ) \
        .then(all_of(
            the_verdict_is(Verdict.ESCALATED),
            the_reason_mentions("never applied"),
            _it_is_said_taken_back(expected=False)
        ))


@pytest.mark.unit
def test_a_change_taken_back_before_it_was_in_force_is_handed_to_a_person(
    caplog: pytest.LogCaptureFixture
) -> None:
    # The candidate was never tested, so it is not refuted; and the platform stopped
    # nothing, so the reason is not the one above. The first look says it.
    Scenario() \
        .when(
            lambda: what_watching_the_service_settled(*watched_with(
                metrics_reading(a_still_failing_window()),
                lambda: Arrival.TAKEN_BACK,
                now=a_clock_frozen_at(ACTION_TIME)
            ))
        ) \
        .then(all_of(
            the_verdict_is(Verdict.ESCALATED),
            the_reason_mentions("the number of replicas asked for was taken back before they "
                                "were all serving, so nothing about the change was measured"),
            _it_is_said_taken_back(expected=True),
            one_record_was_logged(caplog, THE_WATCHING, logging.WARNING, "change taken back")
        ))


@pytest.mark.unit
def test_a_change_still_arriving_is_not_judged_until_it_has() -> None:
    # The wait this introduces, and the reason the escalation above is reachable
    # at all. A rollback is accepted long before every replica is running the
    # revision it returned to, so the minutes in between describe the code being
    # replaced - and a verdict read off them is a verdict about the wrong
    # deployment, which is how a mitigation that worked gets refuted.
    #
    # So nothing is judged while the change is still arriving: no look is
    # published, and the recovered window below is not consulted until the
    # platform says every replica has it. The clock is frozen, so what is being
    # claimed here is the ordering and not any duration.
    #
    # Two passes of still-arriving rather than one, because one would be satisfied
    # by a loop that happened to check arrival before its first read and never
    # again.
    Scenario() \
        .given(
            published := a_page_listening()
        ) \
        .when(
            lambda: what_watching_the_service_settled(*watched_with(
                metrics_reading(a_recovered_window()),
                _a_platform_that_takes_two_passes_to_apply_it(),
                publisher=published.append,
                now=a_clock_frozen_at(ACTION_TIME)
            ))
        ) \
        .then(all_of(
            the_verdict_is(Verdict.CONFIRMED),
            the_looks_published_number(published, 1)
        ))


@pytest.mark.unit
def test_a_change_still_arriving_is_asked_about_again_only_after_a_wait() -> None:
    # Two answers that it is still arriving, so two waits. With none, the
    # platform would be asked as fast as it answers until the time allowed ran out.
    waits = Kept[float]()

    Scenario() \
        .when(
            lambda: what_watching_the_service_settled(*watched_with(
                metrics_reading(a_recovered_window()),
                _a_platform_that_takes_two_passes_to_apply_it(),
                sleep=waits.take,
                now=a_clock_frozen_at(ACTION_TIME)
            ))
        ) \
        .then(it_waited(waits, times=2))


@pytest.mark.unit
def test_a_service_not_settled_at_one_look_is_looked_at_again_only_after_a_wait() -> None:
    # The change is in force at once and the second look settles it, so the one
    # wait is the one between the two looks.
    waits = Kept[float]()

    Scenario() \
        .when(
            lambda: what_watching_the_service_settled(*watched_with(
                metrics_whose_readings_return_on_the_second_look(),
                an_action_in_force_at_once,
                sleep=waits.take, action=A_FLAG_REVERT, onset=THE_ONSET,
                now=a_clock_frozen_at(ACTION_TIME)
            ))
        ) \
        .then(it_waited(waits, times=1))


@pytest.mark.unit
def test_the_minute_a_verdict_is_read_from_follows_the_change_arriving() -> None:
    # Which minute the verdict is read off is the action's own question, and the
    # action is not in force when the tier acknowledges it. A rollback is
    # accepted long before every replica carries the revision, so the minute
    # after the *acknowledgement* can be a minute the old code was serving -
    # which is the wrong deployment, judged.
    #
    # So the minute is taken from the arrival rather than from the call. The
    # change lands here at 11:11:10, ten seconds into the minute after the
    # action's own, and the first minute it was wholly in force for is therefore
    # 11:12 - one minute later than the acknowledgement would have said.
    Scenario() \
        .given(
            published := a_page_listening(),
            the_change_lands_in_the_minute_after := 40
        ) \
        .when(
            lambda: what_watching_the_service_settled(*watched_with(
                metrics_reading(a_recovered_window()),
                _a_platform_that_takes_two_passes_to_apply_it(),
                publisher=published.append,
                now=a_clock_reading_at(
                    ACTION_TIME, the_change_lands_in_the_minute_after
                )
            ))
        ) \
        .then(all_of(
            the_verdict_is(Verdict.CONFIRMED),
            _the_wait_will_judge_from(published, to_iso(the_minute(
                ACTION_TIME + timedelta(seconds=the_change_lands_in_the_minute_after) + A_MINUTE
            )))
        ))


@pytest.mark.unit
def test_the_wait_is_announced_once_the_service_has_been_read() -> None:
    # The figure the announcement carries is measured off the service's own
    # window, so it cannot be said before the window has been read: said first
    # it is a guess, and the page would carry a number the wait does not keep.
    #
    # A wait whose reads never answer therefore announces nothing, and that is
    # the shape this asserts because it is the only one where the ordering shows.
    # The page does not go quiet: the unanswered reads are said instead, each one
    # a line, which is what the announcement was there to prevent. An
    # announcement with no reading behind it would be the one line on the page
    # nothing measured.
    Scenario() \
        .given(
            published := a_page_listening()
        ) \
        .when(
            lambda: what_watching_the_service_settled(*watched_with(
                a_read_that_never_answers(),
                an_action_in_force_at_once,
                publisher=published.append,
                now=a_clock_that_runs_out_after_one_look(ACTION_TIME)
            ))
        ) \
        .then(all_of(
            the_verdict_is(Verdict.ESCALATED),
            the_wait_was_announced(published, times=0)
        ))


@pytest.mark.unit
def test_the_verdict_is_the_same_whether_or_not_anybody_is_listening() -> None:
    # The account is never part of the work, here as everywhere else.
    Scenario() \
        .given(
            unheard := what_watching_the_service_settled(*watched_with(
                metrics_reading(a_recovered_window()),
                an_action_in_force_at_once,
                now=a_clock_frozen_at(ACTION_TIME)
            ))
        ) \
        .when(
            lambda: what_watching_the_service_settled(*watched_with(
                metrics_reading(a_recovered_window()),
                an_action_in_force_at_once,
                publisher=a_page_listening().append,
                now=a_clock_frozen_at(ACTION_TIME)
            ))
        ) \
        .then(all_of(
            the_verdict_is(Verdict.CONFIRMED),
            _the_verdict_matches(unheard)
        ))


@pytest.mark.unit
def test_a_change_whose_arrival_cannot_be_read_is_asked_about_again() -> None:
    # A read of the platform that timed out while a rollback was arriving
    # ended the walk: nothing caught it, the run failed mid-action, and the
    # worker put the change back and handed the incident to a person - a
    # rollback undone on no measurement. It costs its pass, as a read of the
    # service does.
    Scenario() \
        .when(
            lambda: what_watching_the_service_settled(*watched_with(
                metrics_reading(a_recovered_window()),
                _a_platform_unreadable_once_then_applying_it(),
                now=a_clock_frozen_at(ACTION_TIME)
            ))
        ) \
        .then(
            the_verdict_is(Verdict.CONFIRMED)
        )


@pytest.mark.unit
def test_a_change_whose_arrival_could_not_be_read_by_the_deadline_reaches_no_verdict() -> None:
    # Not a change that had not arrived: nobody could say whether it had. No
    # verdict either way.
    Scenario() \
        .when(
            lambda: what_watching_the_service_settled(*watched_with(
                metrics_reading(a_recovered_window()),
                _a_platform_nobody_can_read(),
                now=a_clock_that_runs_out_after_one_look(ACTION_TIME)
            ))
        ) \
        .then(all_of(
            the_verdict_is(Verdict.ESCALATED),
            the_reason_mentions("whether the change had reached the service could not be read")
        ))


def _a_platform_that_has_stopped_applying_it() -> Callable[[], Arrival]:
    """A platform reporting, every time it is asked, that it is not converging
    this change.

    Every time rather than once, because the claim is that the loop stops on the
    answer rather than that it happened to be asked at the right moment.
    """
    return lambda: Arrival.WILL_NOT_ARRIVE


def _a_platform_that_takes_two_passes_to_apply_it() -> Callable[[], Arrival]:
    """Still arriving, still arriving, then arrived - and arrived from then on."""
    answers = iter([Arrival.STILL_ARRIVING, Arrival.STILL_ARRIVING])

    return lambda: next(answers, Arrival.ARRIVED)


def _a_platform_unreadable_once_then_applying_it() -> Callable[[], Arrival]:
    """A read of the rollout that fails once - the read tier timing out on the
    platform - and answers arrived from then on."""
    failures = iter([AReadThatFailed(DONT_CARE_ARRIVAL_FAILURE)])

    def arrival() -> Arrival:
        failure = next(failures, None)

        if failure is not None:
            raise failure

        return Arrival.ARRIVED

    return arrival


def _a_platform_nobody_can_read() -> Callable[[], Arrival]:
    """A read of the rollout that fails every time it is asked."""
    def arrival() -> Arrival:
        raise AReadThatFailed(DONT_CARE_ARRIVAL_FAILURE)

    return arrival


def _metrics_that_never_recover() -> MagicMock:
    """A reader that would go on answering "still failing" for as long as it
    is asked - so what a test measures is how many times it was asked."""
    fetch_metrics: MagicMock = create_autospec(ReadTheService, instance=True)
    fetch_metrics.side_effect = [a_still_failing_window(), a_still_failing_window()]

    return fetch_metrics


def _the_verdict_matches(other: Settled) -> Assertion[Settled]:
    def assertion(settled: Settled) -> bool:
        if settled.verdict is not other.verdict:
            raise AssertionError(
                f"Expected the same verdict either way, got [{settled.verdict}] "
                f"with a listener and [{other.verdict}] without."
            )

        return True

    return assertion


# Minutes of an incident that leaves its window just enough calm to judge by when the
# change is made, and too little one look later.
_SLOW_UNTIL_THE_CALM_RUNS_OUT = 337

_BY_ITS_RULE_AND_BY_THE_LEVELS = pytest.mark.parametrize("by_its_rule", [
    pytest.param(True, id="by its rule"),
    pytest.param(False, id="by the levels")
])


@pytest.mark.unit
@_BY_ITS_RULE_AND_BY_THE_LEVELS
@pytest.mark.parametrize(("since", "a_new_process", "minutes_failing"), [
    pytest.param([MOST_REQUESTS_FAIL], False, 2, id="the same process, for two minutes"),
    pytest.param([MOST_REQUESTS_FAIL], True, 5, id="a new process, for five"),
    pytest.param([A_TENTH_FAILS], True, 5, id="a new process, a tenth of them for five")
])
def test_a_change_that_ended_one_problem_and_began_another_is_refuted(
    since: list[Reads], minutes_failing: int, *, a_new_process: bool, by_its_rule: bool
) -> None:
    # A slowdown went with the change, and requests that had not failed before it began
    # to. Failing had no level in this incident to be still at, and the rule that paged
    # watches latency, so either confirmed the change and the incident was closed.
    service = AServiceAsItRuns([(20, SLOW)], since=since, a_new_process=a_new_process)

    Scenario() \
        .given(service) \
        .when(lambda: what_watching_the_service_settled(*a_watch_as_it_runs(
            service, read_the_rule=service.its_rule if by_its_rule else None
        ))) \
        .then(all_of(
            the_verdict_is(Verdict.REFUTED),
            the_reason_mentions("more of the service's requests have been failing since"),
            _it_was_settled_once_reported(service, whole_minutes=minutes_failing)
        ))


@pytest.mark.unit
@_BY_ITS_RULE_AND_BY_THE_LEVELS
@pytest.mark.parametrize(("since", "a_new_process", "recovered_after"), [
    pytest.param([MOST_REQUESTS_FAIL, CALM], False, 0, id="one minute"),
    pytest.param([A_TENTH_FAILS] * 3 + [CALM], True, 3, id="three, as a new process started")
])
def test_a_change_after_which_more_failed_only_briefly_is_confirmed(
    since: list[Reads], recovered_after: int, *, a_new_process: bool, by_its_rule: bool
) -> None:
    service = AServiceAsItRuns([(20, SLOW)], since=since, a_new_process=a_new_process)

    Scenario() \
        .given(
            service,
            published := a_page_listening()
        ) \
        .when(lambda: what_watching_the_service_settled(*a_watch_as_it_runs(
            service, publisher=published.append,
            read_the_rule=service.its_rule if by_its_rule else None
        ))) \
        .then(all_of(
            the_verdict_is(Verdict.CONFIRMED),
            the_recovery_was_recorded_at(
                published,
                to_iso(the_minute(service.first_whole_minute + recovered_after * A_MINUTE))
            )
        ))


@pytest.mark.unit
def test_one_bad_minute_late_in_a_long_wait_does_not_put_the_change_back() -> None:
    # Two minutes from the change were long over when it came. Counted from there alone,
    # the first noisy minute after them is enough to refute a change that worked.
    service = AServiceAsItRuns(
        [(20, SLOW)], since=[CALM] * 3 + [MOST_REQUESTS_FAIL] + [CALM]
    )

    Scenario() \
        .given(service) \
        .when(lambda: what_watching_the_service_settled(*a_watch_as_it_runs(
            service, read_the_rule=service.its_rule
        ))) \
        .then(the_verdict_is(Verdict.CONFIRMED))


@pytest.mark.unit
def test_a_change_after_which_most_requests_fail_is_refuted_though_its_rule_cannot_be_read(
) -> None:
    # What the rule would say is about its own series, and is not waited for.
    service = AServiceAsItRuns([(20, SLOW)], since=[MOST_REQUESTS_FAIL])

    Scenario() \
        .given(service) \
        .when(lambda: what_watching_the_service_settled(*a_watch_as_it_runs(
            service, read_the_rule=a_rule_nobody_can_read()
        ))) \
        .then(all_of(
            the_verdict_is(Verdict.REFUTED),
            the_reason_mentions("more of the service's requests have been failing since")
        ))


@pytest.mark.unit
def test_a_change_after_which_most_requests_fail_is_refuted_though_the_calm_has_left_the_window(
) -> None:
    # Whether it helped cannot be told of so long an incident. That it did harm can: the
    # minutes just before the change are all that asks.
    service = AServiceAsItRuns([(_SLOW_UNTIL_THE_CALM_RUNS_OUT, SLOW)],
                               since=[MOST_REQUESTS_FAIL])

    Scenario() \
        .given(service) \
        .when(lambda: what_watching_the_service_settled(*a_watch_as_it_runs(service))) \
        .then(all_of(
            the_verdict_is(Verdict.REFUTED),
            the_reason_mentions("more of the service's requests have been failing since")
        ))


@pytest.mark.unit
def test_how_a_new_process_started_takes_nothing_off_the_wait_for_a_recovery() -> None:
    # Slow for two minutes of every three, so a recovery has to hold for two. The first
    # three minutes of the new process are none of it, and the wait begins after them:
    # ended where it would have without them, it had one clear minute to judge by.
    slow_and_clear_by_turns = [(2, SLOW), (1, CALM)] * 5 + [(2, SLOW)]
    service = AServiceAsItRuns(slow_and_clear_by_turns, a_new_process=True,
                               since=[A_TENTH_FAILS] * 3 + [CALM])

    Scenario() \
        .given(service) \
        .when(lambda: what_watching_the_service_settled(*a_watch_as_it_runs(service))) \
        .then(the_verdict_is(Verdict.CONFIRMED))


@pytest.mark.unit
def test_a_new_process_that_goes_on_failing_on_and_off_is_judged_once_its_start_is_over() -> None:
    # Each of its bad minutes moved the deadline once, so it was watched for as long as it
    # had them, and every other incident waited behind it.
    slow_and_clear_by_turns = [(2, SLOW), (1, CALM)] * 5 + [(2, SLOW)]
    bad_and_good_by_turns = [A_TENTH_FAILS, CALM] * 10 + [CALM]
    service = AServiceAsItRuns(slow_and_clear_by_turns, a_new_process=True,
                               since=bad_and_good_by_turns)

    Scenario() \
        .given(service) \
        .when(lambda: what_watching_the_service_settled(*a_watch_as_it_runs(service))) \
        .then(all_of(
            the_verdict_is(Verdict.CONFIRMED),
            it_was_watched_for_less_than(service, timedelta(minutes=10))
        ))


@pytest.mark.unit
@_BY_ITS_RULE_AND_BY_THE_LEVELS
def test_a_look_that_finds_more_requests_failing_says_so(*, by_its_rule: bool) -> None:
    # The slowdown is over, so "still at the incident's level" is not what it found.
    service = AServiceAsItRuns([(20, SLOW)], since=[MOST_REQUESTS_FAIL])

    Scenario() \
        .given(
            service,
            published := a_page_listening()
        ) \
        .when(lambda: what_watching_the_service_settled(*a_watch_as_it_runs(
            service, publisher=published.append,
            read_the_rule=service.its_rule if by_its_rule else None
        ))) \
        .then(_the_last_look_found_more_failing(published))


@pytest.mark.unit
def test_the_wait_is_announced_though_its_first_answered_look_finds_more_failing() -> None:
    # The wait is said at the first look answered, and this one has a verdict to come of
    # its own: said by that alone, the page went from the change to the verdict.
    service = AServiceAsItRuns([(20, SLOW)], since=[MOST_REQUESTS_FAIL],
                               unread_for=A_MINUTE_LATE + 1)

    Scenario() \
        .given(
            service,
            published := a_page_listening()
        ) \
        .when(lambda: what_watching_the_service_settled(*a_watch_as_it_runs(
            service, publisher=published.append
        ))) \
        .then(the_wait_was_announced(published, times=1))


@pytest.mark.unit
@_BY_ITS_RULE_AND_BY_THE_LEVELS
def test_a_change_a_person_stopped_the_wait_on_is_not_refuted_by_what_fails_since(
    *, by_its_rule: bool
) -> None:
    # They read that more requests are failing and end the incident, on the very look that
    # would have put the change back.
    service = AServiceAsItRuns([(20, SLOW)], since=[MOST_REQUESTS_FAIL])

    Scenario() \
        .given(
            the_person := _APersonWhoStopsOnReadingALook(
                service, not_before=service.first_whole_minute + (2 + A_MINUTE_LATE) * A_MINUTE
            )
        ) \
        .when(lambda: what_watching_the_service_settled(*a_watch_as_it_runs(
            service, publisher=the_person.reads,
            still_wanted=the_person.still_wants_it,
            read_the_rule=service.its_rule if by_its_rule else None
        ))) \
        .then(the_verdict_is(Verdict.STOPPED))


class _APersonWhoStopsOnReadingALook:
    """Ends the incident on the first look said at `not_before` or later."""

    def __init__(self, service: AServiceAsItRuns, *, not_before: datetime) -> None:
        self._service = service
        self._not_before = not_before
        self._has_stopped = False

    def reads(self, event: IncidentEvent) -> None:
        if isinstance(event, RecoveryChecked) and self._service.now() >= self._not_before:
            self._has_stopped = True

    def still_wants_it(self) -> bool:
        return not self._has_stopped


@pytest.mark.unit
@_BY_ITS_RULE_AND_BY_THE_LEVELS
def test_a_change_a_person_stopped_the_wait_on_is_not_confirmed_by_that_same_look(
    *, by_its_rule: bool
) -> None:
    # The slowdown is over, and they end the incident on the very look that finds it so.
    # Confirmed, it would credit Argus with an ending that was theirs.
    service = AServiceAsItRuns([(20, SLOW)], since=[CALM])

    Scenario() \
        .given(
            the_person := _APersonWhoStopsOnReadingThatItRecovered()
        ) \
        .when(lambda: what_watching_the_service_settled(*a_watch_as_it_runs(
            service, publisher=the_person.reads,
            still_wanted=the_person.still_wants_it,
            read_the_rule=service.its_rule if by_its_rule else None
        ))) \
        .then(the_verdict_is(Verdict.STOPPED))


class _APersonWhoStopsOnReadingThatItRecovered:
    """Ends the incident on the first look said to find the service recovered."""

    def __init__(self) -> None:
        self._has_stopped = False

    def reads(self, event: IncidentEvent) -> None:
        if isinstance(event, RecoveryChecked) and event.recovered:
            self._has_stopped = True

    def still_wants_it(self) -> bool:
        return not self._has_stopped


def _it_was_settled_once_reported(service: AServiceAsItRuns,
                                  *, whole_minutes: int) -> Assertion[Settled]:
    """The verdict came with the look that could first read so many whole minutes
    since the action, and with none before it."""
    expected = service.first_whole_minute + (whole_minutes + A_MINUTE_LATE) * A_MINUTE

    def assertion(_settled: Settled) -> bool:
        if service.now() != expected:
            raise AssertionError(
                f"Expected the watch to settle at [{expected}], got [{service.now()}]."
            )

        return True

    return assertion


def _the_last_look_found_more_failing(published: list[IncidentEvent]) -> Assertion[Settled]:
    def assertion(_settled: Settled) -> bool:
        looks = [event for event in published if isinstance(event, RecoveryChecked)]

        if not looks or looks[-1].recovered or not looks[-1].fails_more:
            raise AssertionError(
                f"Expected the last look to find more requests failing, got {looks[-1:]}."
            )

        return True

    return assertion


class _AStopDuringALook:
    """A person stopping the walk while one of its looks is being taken -
    wanted until the read given here begins, and withdrawn from then on."""

    def __init__(self) -> None:
        self._landed = False

    def still_wanted(self) -> bool:
        return not self._landed

    def while_reading_the_service(self, window: list[MetricBucket]) -> ReadTheService:
        def read() -> list[MetricBucket]:
            self._landed = True
            return window

        return read

    def while_reading_the_rule(self, standing: AlertRuleStanding) -> ReadTheRule:
        def read() -> AlertRuleStanding:
            self._landed = True
            return standing

        return read


def _nothing_was_said(published: list[IncidentEvent]) -> Assertion[Settled]:
    """Nothing at all, a look that failed included."""
    def assertion(_settled: Settled) -> bool:
        if published:
            raise AssertionError(
                f"Expected nothing said once the wait was withdrawn, and it said {published}."
            )

        return True

    return assertion


def _nothing_about_the_wait_was_said(published: list[IncidentEvent]) -> Assertion[Settled]:
    """No announcement of the wait and no look's finding - what the page and
    the thread are told while a wait is under way."""
    def assertion(_settled: Settled) -> bool:
        said = [type(event).__name__ for event in published
                if isinstance(event, AwaitingRecovery | RecoveryChecked)]

        if said:
            raise AssertionError(
                f"Expected nothing said about the wait once it was withdrawn, and "
                f"it said {said}."
            )

        return True

    return assertion


def _the_wait_will_judge_from(published: list[IncidentEvent],
                              minute: str) -> Assertion[Settled]:
    def assertion(_settled: Settled) -> bool:
        announced = next(
            event for event in published if isinstance(event, AwaitingRecovery)
        )
        if announced.from_minute != minute:
            raise AssertionError(
                f"Expected the wait to judge from [{minute}], "
                f"got [{announced.from_minute}]."
            )

        return True

    return assertion


def _said_of(event: IncidentEvent) -> _Said | None:
    """The line `event` is in a wait's narration, or `None` for an event that
    is not one."""
    match event:
        case AwaitingRecovery():
            return _Said(AwaitingRecovery, until_read_again=event.until_read_again)
        case RecoveryChecked():
            return _Said(RecoveryChecked, read_again=event.read_again)
        case RetrievalUnanswered():
            return _Said(RetrievalUnanswered, what_was_asked=event.what_was_asked)
        case _:
            return None


def _the_wait_said(published: list[IncidentEvent],
                   expected: tuple[_Said, ...]) -> Assertion[Settled]:
    def assertion(_settled: Settled) -> bool:
        said = tuple(line for line in (_said_of(event) for event in published)
                     if line is not None)

        if said != expected:
            raise AssertionError(
                f"Expected the wait to say {expected}, in that order, and it said {said}"
            )

        return True

    return assertion


def _a_read_that_fails_once_then_answers(
    window: list[MetricBucket]
) -> ReadTheService:
    """A metrics read that raises the first time and answers after.

    The real failure this stands for is a read that was asked and timed out.
    Raised as a class of this suite's own (`AReadThatFailed`) so the test fails
    if the loop is narrowed to catch any class it could name.
    """
    answered = False

    def read() -> list[MetricBucket]:
        nonlocal answered

        if answered:
            return window

        answered = True
        raise AReadThatFailed(DONT_CARE_READ_FAILURE)

    return read


def _the_unanswered_read_was_said(published: list[IncidentEvent],
                                  minute: str) -> Assertion[Settled]:
    """One line saying the shop could not be read, for the minute being judged.

    The minute is the point of it. "A read failed" is a fact about Argus's
    plumbing; "the shop could not be read for the minute this action is being
    judged on" is a fact about the verdict, and it is the second that tells a
    person why a confirmation took longer than the window it was measured over.

    Exactly one, because the pass that failed is one pass. A loop that said it
    every pass after the first would report a single unreadable minute as a
    service nobody could read at all.
    """
    def assertion(_settled: Settled) -> bool:
        said = [
            event for event in published
            if isinstance(event, RetrievalUnanswered)
        ]

        if len(said) != 1:
            raise AssertionError(
                f"Expected one line about a read that went unanswered, and "
                f"{len(said)} were published - so either the failed pass is "
                f"invisible, or every later pass is repeating it."
            )

        if said[0].minute != minute:
            raise AssertionError(
                f"Expected the unanswered read to name minute [{minute}], the "
                f"one this action is being judged on, and it names "
                f"[{said[0].minute}]."
            )

        return True

    return assertion


@pytest.mark.unit
def test_an_incident_withdrawn_while_its_rule_is_watched_is_withdrawn() -> None:
    Scenario() \
        .given(
            the_rule_still_fires := a_rule_reading(a_rule_standing(
                service_is=ServiceUnderRule.NOT_NORMAL, evaluated_at=AN_EVALUATION_SINCE_THE_CHANGE
            ))
        ) \
        .when(
            lambda: what_watching_the_service_settled(*watched_with(
                metrics_reading(a_still_failing_window()),
                an_action_in_force_at_once,
                still_wanted=_ended_before_the_first_look(),
                read_the_rule=the_rule_still_fires,
                now=a_clock_frozen_at(ACTION_TIME)
            ))
        ) \
        .then(
            the_verdict_is(Verdict.STOPPED)
        )


# Where the wait logs from. The verdict is the Orchestrator's line; these are
# the things that went wrong on the way to one.
THE_WATCHING = "mitigation.watching.watching"


@pytest.mark.unit
def test_a_read_that_could_not_be_answered_is_logged_as_a_warning(
    caplog: pytest.LogCaptureFixture
) -> None:
    Scenario() \
        .given(
            reads := _a_read_that_fails_once_then_answers(a_recovered_window())
        ) \
        .when(
            lambda: what_watching_the_service_settled(*watched_with(
                reads,
                an_action_in_force_at_once,
                now=a_clock_frozen_at(ACTION_TIME)
            ))
        ) \
        .then(
            one_record_was_logged(caplog, THE_WATCHING, logging.WARNING,
                                  "metrics could not be read", failure=AReadThatFailed)
        )


@pytest.mark.unit
def test_an_arrival_that_could_never_be_read_is_logged_as_missing(
    caplog: pytest.LogCaptureFixture
) -> None:
    # The service and its rule may both be answering: what nobody could read is
    # whether the change had reached it, which is the platform's to say.
    Scenario() \
        .when(
            lambda: what_watching_the_service_settled(*watched_with(
                metrics_reading(a_recovered_window()),
                _a_platform_nobody_can_read(),
                now=a_clock_that_runs_out_after_one_look(ACTION_TIME)
            ))
        ) \
        .then(
            one_record_was_logged(caplog, THE_WATCHING, logging.WARNING,
                                  "nothing was measured before the deadline",
                                  values={"missing": "arrival"})
        )


@pytest.mark.unit
def test_a_change_the_platform_stopped_applying_is_logged_as_a_warning(
    caplog: pytest.LogCaptureFixture
) -> None:
    # Something a person can act on today: the platform has given up on a
    # rollout, and it will not pick it up again by itself.
    Scenario() \
        .when(
            lambda: what_watching_the_service_settled(*watched_with(
                metrics_reading(a_still_failing_window()),
                _a_platform_that_has_stopped_applying_it(),
                now=a_clock_frozen_at(ACTION_TIME)
            ))
        ) \
        .then(
            one_record_was_logged(caplog, THE_WATCHING, logging.WARNING,
                                  "change will not arrive")
        )


@pytest.mark.unit
def test_a_change_that_had_not_arrived_by_the_deadline_is_logged_as_a_warning(
    caplog: pytest.LogCaptureFixture
) -> None:
    # Unlike the one above, this may still converge - which is why it is its
    # own line rather than that one's.
    Scenario() \
        .when(
            lambda: what_watching_the_service_settled(*watched_with(
                metrics_reading(a_recovered_window()),
                lambda: Arrival.STILL_ARRIVING,
                now=a_clock_that_runs_out_after_one_look(ACTION_TIME)
            ))
        ) \
        .then(
            one_record_was_logged(caplog, THE_WATCHING, logging.WARNING,
                                  "change did not arrive in time")
        )


@pytest.mark.unit
def test_an_arrival_that_could_not_be_read_is_logged_as_a_warning(
    caplog: pytest.LogCaptureFixture
) -> None:
    Scenario() \
        .when(
            lambda: what_watching_the_service_settled(*watched_with(
                metrics_reading(a_recovered_window()),
                _a_platform_unreadable_once_then_applying_it(),
                now=a_clock_frozen_at(ACTION_TIME)
            ))
        ) \
        .then(
            one_record_was_logged(caplog, "mitigation.arriving", logging.WARNING,
                                  "arrival could not be read", failure=AReadThatFailed)
        )


def _metrics_nobody_reads() -> list[MetricBucket]:
    raise AssertionError("Expected no minute of the service to be read, and one was.")


def _ended_during_the_first_look() -> StillWanted:
    """A walk somebody stopped while the wait's first look at the service was
    being taken - wanted as that look began, and withdrawn from then on."""
    asked: list[bool] = []

    def still_wanted() -> bool:
        wanted = not asked
        asked.append(wanted)
        return wanted

    return still_wanted


def _ended_before_the_first_look() -> StillWanted:
    """A walk somebody stopped before the wait first looked at the service."""
    def still_wanted() -> bool:
        return False

    return still_wanted


def _it_is_said_taken_back(*, expected: bool) -> Assertion[Settled]:
    def assertion(settled: Settled) -> bool:
        if settled.taken_back is not expected:
            raise AssertionError(
                f"Expected the change said taken back [{expected}], got [{settled.taken_back}]."
            )

        return True

    return assertion

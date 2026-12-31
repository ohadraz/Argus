from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from typing import NamedTuple, Protocol, TypedDict, Unpack, cast
from unittest.mock import MagicMock, call, create_autospec

import pytest
from anomaly import AnomalyThresholds
from argus_testkit import (
    Assertion,
    Kept,
    Scenario,
    all_of,
    as_handed,
    dont_care_sleep,
    it_waited,
    one_record_was_logged,
    the_answer_was,
)
from core import Now, Sleep, new_id, the_minute, to_iso
from core.still_wanted import StillWanted
from evidence_contract import AlertRuleStanding, MetricBucket, RuleReading, ServiceUnderRule
from incident_events import (
    AwaitingRecovery,
    IncidentEvent,
    Publisher,
    RecoveryChecked,
    RetrievalUnanswered,
)
from investigation_contract import EstablishedOnset, HowTheMinuteIsKnown
from mitigation import Action, IncidentWaitedOn, Verdict
from mitigation.arriving import Arrival, HasArrived, an_action_in_force_at_once
from mitigation.settings import MitigationSettings
from mitigation.tier_ports import MetricsFetcher, RuleReader
from mitigation.waiting import Watched, WatchingWith
from mitigation.watching import (
    LONGEST_WATCHED_BY_A_RULE,
    Settled,
    what_watching_the_service_settled,
)
from mitigation_contract import DiscardCacheEntries, RollBackDeployment

from mitigation_test.framework.builders import (
    ACTION_TIME,
    CALM_MEMORY_BYTES,
    CALM_MINUTES,
    CALM_P95_MS,
    CALM_P99_MS,
    CALM_RATE,
    FAILING_MINUTES,
    FAILING_RATE,
    THE_ONSET,
    WINDOW_START,
    AClockSleptOn,
    a_clock_frozen_at,
    a_clock_reading_at,
    a_clock_that_runs_out_after_one_look,
    a_recovered_window,
    a_still_failing_window,
    a_window_ending_at_the_action,
    a_window_of,
    a_window_of_minutes,
    a_window_recovered_before_the_action,
    a_window_that_keeps_flapping,
    a_window_that_never_departed,
    a_window_that_stops_at_the_onset,
    a_window_where_memory_never_fell,
    a_window_where_memory_was_reclaimed,
    a_window_whose_readings_return_at,
    an_action_restarting,
    an_action_setting,
    an_arrival_answering,
    wanted_all_along,
)

_SOME_INCIDENT_ID = new_id()

_A_MINUTE = timedelta(minutes=1)
_A_MINUTE_IN_SECONDS = int(_A_MINUTE.total_seconds())
# An hour, in seconds.
_AN_HOUR_IN_SECONDS = int(timedelta(hours=1).total_seconds())
# The minute ACTION_TIME falls inside, and the first that wholly follows it - the
# earliest one a verdict may be read off.
_THE_ACTIONS_MINUTE = ACTION_TIME.replace(second=0)
_THE_FIRST_WHOLE_MINUTE = _THE_ACTIONS_MINUTE + _A_MINUTE
_THE_FIRST_WHOLE_MINUTE_AFTER = to_iso(the_minute(_THE_FIRST_WHOLE_MINUTE))
# A call that straddles a minute: claimed late in the minute ACTION_TIME falls
# inside, and the write's answer back early in the next. The service restores
# its rows from the minute it acted in, which is the claim's.
_CLAIMED_LATE_IN_A_MINUTE = _THE_ACTIONS_MINUTE + timedelta(seconds=58)
_EARLY_IN_THE_MINUTE_AFTER_THE_CLAIM_S = _THE_FIRST_WHOLE_MINUTE + timedelta(seconds=1)
# Where a rule evaluation ends, for the cases that read one. The rule ticks on
# whole minutes, and over the one-minute range those cases read, an evaluation
# ending as the first whole minute begins covers the minute the action fell
# inside, one ending a minute later covers the first minute wholly after the
# change, and the one after that the minute after it.
_AN_EVALUATION_OVER_THE_ACTIONS_MINUTE = _THE_FIRST_WHOLE_MINUTE
_AN_EVALUATION_SINCE_THE_CHANGE = _AN_EVALUATION_OVER_THE_ACTIONS_MINUTE + _A_MINUTE
_THE_EVALUATION_AFTER_THAT = _AN_EVALUATION_SINCE_THE_CHANGE + _A_MINUTE
# One over the time since the change alone, a second before its first whole minute is over.
_AN_EVALUATION_BEFORE_A_MINUTE_IS_OVER = _AN_EVALUATION_SINCE_THE_CHANGE - timedelta(seconds=1)

DONT_CARE_READ_FAILURE = "the service could not be read"
DONT_CARE_RULE_FAILURE = "the rule could not be read"
DONT_CARE_ARRIVAL_FAILURE = "the rollout could not be read"

# What every action here is dated from: when its claim was written, before the
# write, and in the minute ACTION_TIME falls inside - so the minute a case's
# window is built around is the action's own, whatever plan it was taken on.
_CLAIMED_AT = ACTION_TIME - timedelta(seconds=1)

# Where the incident's own minutes begin in
# `_a_window_that_flapped_before_the_incident` - after the calm, the earlier
# episode's three and four calm again - and the action, taken in its last minute.
_THE_INCIDENTS_FIRST_MINUTE = CALM_MINUTES + 3 + 4
_ACTED_IN_THE_INCIDENTS_LAST_MINUTE = WINDOW_START + timedelta(
    minutes=_THE_INCIDENTS_FIRST_MINUTE + 2, seconds=30
)

# How long the verification waits. Short, because every test here would
# otherwise sit through it - the clock and the sleeper are injected, so what
# this bounds is the arithmetic rather than any real wait.
A_SHORT_WAIT_IN_SECONDS = 180.0
# A look past the configured wait and inside the one a rule asks for. Twenty
# seconds past is not a relation: any moment between the two would do.
_A_LOOK_PAST_THE_CONFIGURED_WAIT = A_SHORT_WAIT_IN_SECONDS + 20
# Where the wait on `a_still_failing_window` ends, in seconds from the action:
# the one clear minute that window asks for is the first whole minute after the
# action, and it has ended a minute after it began.
_THE_STILL_FAILING_WINDOWS_DEADLINE_IN_SECONDS = (
    _THE_FIRST_WHOLE_MINUTE + _A_MINUTE - ACTION_TIME
).total_seconds()
# Where the wait on the rule `_a_rule_standing` reads ends, in seconds from the
# action: its range and one interval after the action, carried to the
# evaluation after that.
_THE_RULES_DEADLINE_IN_SECONDS = (_THE_EVALUATION_AFTER_THAT - ACTION_TIME).total_seconds()

# The rule that paged, for an alert about a series. What an action on one is
# judged by: the rule defines what "acceptable" is for the service, as it would
# for a responder - so whether the rule stopped firing is the verdict, and the
# metrics are read only to date the recovery and, where the rule stopped for want of
# data, to see that the service still reports.
SOME_RULE = "some-rule"

# Why a rule that was read measured nothing of the service, in the platform's words.
SOME_REASON_NOTHING_WAS_MEASURED = "the rule has no instance for the service"


class _AReadThatFailed(Exception):
    """A read of the service, its rule or its rollout that could not be answered.

    Declared here, straight on `Exception`: what the watching is handed promises
    that a read which failed raises, and nothing of the class. Nothing that ships
    can name this one, so a handler narrowed to any class fails every case that
    raises it.
    """


# A source that reports the minute in progress, which is what a case reads unless it
# names another.
_NOT_LATE = 0


# The service the incident is on, and what was done for it: one action of each kind that a
# case here is about, and the same restart made of another service than that one.
_SOME_SERVICE = "some-service"
_A_FLAG_REVERT = an_action_setting("some-flag", enabled=False)
_A_ROLLBACK = RollBackDeployment(service=_SOME_SERVICE)
_A_RESTART = an_action_restarting(_SOME_SERVICE)
_A_DEPENDENCY_RESTARTED = an_action_restarting("a-dependency-of-it")
_A_DISCARD = DiscardCacheEntries(service=_SOME_SERVICE, keys=("some-key",))


class _Instead(TypedDict, total=False):
    """Any of what a case watches with, beside its readings, the action's arrival and
    the clock it reads by, named by a case that watches with it instead."""

    sleep: Sleep
    still_wanted: StillWanted
    settings: MitigationSettings
    reporting_lag_minutes: int
    thresholds: AnomalyThresholds
    action: Action
    acted_from: datetime
    publisher: Publisher
    onset: datetime | None
    read_the_rule: _ReadTheRule | None
    incident_began: EstablishedOnset | None


# What the watch is handed: what it watches, and what it watches it with.
type _Handed = tuple[Watched, WatchingWith]


def _watched_with(fetch_metrics: _ReadTheService,
                  has_arrived: HasArrived,
                  *,
                  now: Now,
                  sleep: Sleep = dont_care_sleep,
                  still_wanted: StillWanted | None = None,
                  settings: MitigationSettings | None = None,
                  reporting_lag_minutes: int = _NOT_LATE,
                  thresholds: AnomalyThresholds | None = None,
                  action: Action = _A_FLAG_REVERT,
                  acted_from: datetime = _CLAIMED_AT,
                  publisher: Publisher | None = None,
                  onset: datetime | None = None,
                  read_the_rule: _ReadTheRule | None = None,
                  incident_began: EstablishedOnset | None = None) -> _Handed:
    """What the watch is handed, as a case about something else needs it: a
    sleeper that takes no time, an incident wanted throughout, this suite's
    settings and thresholds, a flag revert, the claim's moment `_CLAIMED_AT`,
    a publisher nobody listens to, and an incident whose alert stated no onset
    and named no rule and which nothing dated. A case names what it watches
    with instead.

    `fetch_metrics` and `read_the_rule` answer whichever service and rule they are
    asked for; the alert names a rule where one is given to read."""
    return (
        Watched(
            action=action,
            acted_from=acted_from,
            waiting_on=IncidentWaitedOn(
                incident_id=_SOME_INCIDENT_ID,
                service=_SOME_SERVICE,
                still_wanted=still_wanted or wanted_all_along(),
                onset=onset,
                incident_began=incident_began,
                rule=SOME_RULE if read_the_rule is not None else None
            )
        ),
        WatchingWith(
            fetch_metrics=lambda *, service, rule: fetch_metrics(),
            read_rule=_the_rule_read_by(read_the_rule),
            has_arrived=has_arrived,
            publisher=publisher or create_autospec(Publisher, instance=True),
            settings=settings or _some_mitigation_settings(),
            reporting_lag_minutes=reporting_lag_minutes,
            thresholds=thresholds or _some_thresholds(),
            now=now,
            sleep=sleep
        )
    )


def _the_rule_read_by(read_the_rule: _ReadTheRule | None) -> RuleReader:
    """A read of whichever rule it is asked for, answered by `read_the_rule` - or, with
    none, one that fails the case that asks it."""
    if read_the_rule is None:
        return cast(RuleReader, create_autospec(
            RuleReader, instance=True,
            side_effect=AssertionError("Expected no rule to be read, and one was.")
        ))

    return lambda rule, /, *, service: read_the_rule()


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
            _the_service_was_read_for(fetch_metrics, _SOME_SERVICE, SOME_RULE)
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
            _the_rule_read_was(read_rule, SOME_RULE, _SOME_SERVICE)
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
    published = _a_page_listening()

    Scenario() \
        .when(
            lambda: what_watching_the_service_settled(*_watched_with(
                _metrics_reading(a_recovered_window()),
                an_action_in_force_at_once,
                publisher=published.append,
                now=a_clock_frozen_at(ACTION_TIME)
            ))
        ) \
        .then(
            _every_line_was_of(published, _SOME_INCIDENT_ID)
        )


def _handed_reading_through(fetch_metrics: MagicMock,
                            read_rule: MagicMock,
                            *,
                            rule: str | None) -> _Handed:
    """What the watch is handed for an alert that named `rule`, reading the service and
    its rule through these two, so a case can say what each was asked for."""
    watched, using = _watched_with(_metrics_nobody_reads, an_action_in_force_at_once,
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
        return_value=_a_rule_standing(service_is=ServiceUnderRule.NORMAL,
                                      evaluated_at=_AN_EVALUATION_SINCE_THE_CHANGE)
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
def test_a_service_that_returns_to_baseline_confirms_the_hypothesis() -> None:
    Scenario() \
        .given(
            the_service_recovers := a_recovered_window()
        ) \
        .when(
            lambda: what_watching_the_service_settled(*_watched_with(
                _metrics_reading(the_service_recovers),
                an_action_in_force_at_once,
                now=a_clock_frozen_at(ACTION_TIME)
            ))
        ) \
        .then(
            _the_verdict_is(Verdict.CONFIRMED)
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
            lambda: what_watching_the_service_settled(*_watched_with(
                _metrics_reading(the_service_never_recovers),
                an_action_in_force_at_once,
                now=a_clock_that_runs_out_after_one_look(ACTION_TIME)
            ))
        ) \
        .then(all_of(
            _the_verdict_is(Verdict.REFUTED),
            _the_reason_mentions("the service was still at the incident's level when the "
                                 "verification wait ran out"),
            _the_reason_does_not_mention("did not recover")
        ))


@pytest.mark.unit
def test_an_action_withdrawn_mid_wait_reaches_no_verdict() -> None:
    # Withdrawn is not refuted. The action was taken and then abandoned, so
    # nothing was measured about it - and calling that "refuted" would record
    # evidence against a hypothesis that was never tested.
    Scenario() \
        .when(
            lambda: what_watching_the_service_settled(*_watched_with(
                _metrics_reading(a_still_failing_window()),
                an_action_in_force_at_once,
                still_wanted=_ended_before_the_first_look(),
                now=a_clock_frozen_at(ACTION_TIME)
            ))
        ) \
        .then(all_of(
            _the_verdict_is(Verdict.STOPPED),
            _the_reason_mentions("a person ended the incident before the verification wait "
                                 "reached a verdict"),
            _the_reason_does_not_mention("withdrawn")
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
            lambda: what_watching_the_service_settled(*_watched_with(
                fetch_metrics,
                an_action_in_force_at_once,
                still_wanted=_ended_during_the_first_look(),
                now=a_clock_frozen_at(ACTION_TIME)
            ))
        ) \
        .then(
            _the_service_was_looked_at(fetch_metrics, times=1)
        )


@pytest.mark.unit
def test_a_wait_withdrawn_before_its_first_look_announces_nothing_and_looks_at_nothing() -> None:
    # The person who said stop has been answered. A wait announced after that,
    # and posted to Slack, tells them Argus is still at it.
    Scenario() \
        .given(
            fetch_metrics := _metrics_that_never_recover(),
            published := _a_page_listening()
        ) \
        .when(
            lambda: what_watching_the_service_settled(*_watched_with(
                fetch_metrics,
                an_action_in_force_at_once,
                still_wanted=_ended_before_the_first_look(),
                publisher=published.append,
                now=a_clock_frozen_at(ACTION_TIME)
            ))
        ) \
        .then(all_of(
            _the_verdict_is(Verdict.STOPPED),
            _the_service_was_looked_at(fetch_metrics, times=0),
            _the_wait_was_announced(published, times=0)
        ))


@pytest.mark.unit
def test_a_wait_withdrawn_while_the_service_is_being_read_says_nothing_about_the_wait() -> None:
    # A read on a fast clock is long enough for the stop to land inside it, and
    # asked only before the read, the wait was announced and its first look
    # said after the person who stopped it had been answered.
    Scenario() \
        .given(
            the_stop := _AStopDuringALook(),
            published := _a_page_listening()
        ) \
        .when(
            lambda: what_watching_the_service_settled(*_watched_with(
                the_stop.while_reading_the_service(a_still_failing_window()),
                an_action_in_force_at_once,
                still_wanted=the_stop.still_wanted,
                publisher=published.append,
                now=a_clock_frozen_at(ACTION_TIME)
            ))
        ) \
        .then(all_of(
            _the_verdict_is(Verdict.STOPPED),
            _nothing_about_the_wait_was_said(published)
        ))


@pytest.mark.unit
def test_a_wait_withdrawn_while_the_rule_is_being_read_says_nothing_about_the_wait() -> None:
    # The rule is read after the service, so a stop can land in it with the
    # service's read already back.
    Scenario() \
        .given(
            the_stop := _AStopDuringALook(),
            published := _a_page_listening()
        ) \
        .when(
            lambda: what_watching_the_service_settled(*_watched_with(
                _metrics_reading(a_still_failing_window()),
                an_action_in_force_at_once,
                still_wanted=the_stop.still_wanted,
                publisher=published.append,
                read_the_rule=the_stop.while_reading_the_rule(_a_rule_standing(
                    service_is=ServiceUnderRule.NOT_NORMAL,
                    evaluated_at=ACTION_TIME + _A_MINUTE
                )),
                now=a_clock_frozen_at(ACTION_TIME)
            ))
        ) \
        .then(all_of(
            _the_verdict_is(Verdict.STOPPED),
            _nothing_about_the_wait_was_said(published)
        ))


@pytest.mark.unit
def test_a_wait_withdrawn_while_a_rule_that_measured_nothing_is_read_says_no_more() -> None:
    # The same stop, on the look that learns nothing from the rule: that the look
    # failed is not said either.
    Scenario() \
        .given(
            the_stop := _AStopDuringALook(),
            published := _a_page_listening()
        ) \
        .when(
            lambda: what_watching_the_service_settled(*_watched_with(
                _metrics_reading(a_still_failing_window()),
                an_action_in_force_at_once,
                still_wanted=the_stop.still_wanted,
                publisher=published.append,
                read_the_rule=the_stop.while_reading_the_rule(
                    _a_rule_that_measured_nothing()
                ),
                now=a_clock_frozen_at(ACTION_TIME)
            ))
        ) \
        .then(all_of(
            _the_verdict_is(Verdict.STOPPED),
            _nothing_was_said(published)
        ))


@pytest.mark.unit
def test_a_change_still_arriving_when_a_person_ends_the_incident_is_stopped() -> None:
    # The wait for the change made, over the same looks: no minute is read, and nothing is
    # said of a change that never had its chance.
    clock = AClockSleptOn(ACTION_TIME)

    Scenario() \
        .given(has_arrived := an_arrival_answering([Arrival.STILL_ARRIVING])) \
        .when(lambda: what_watching_the_service_settled(*_watched_with(
            _metrics_nobody_reads, has_arrived, now=clock.now,
            sleep=clock.sleep, still_wanted=lambda: False,
            action=_A_ROLLBACK, acted_from=ACTION_TIME
        ))) \
        .then(the_answer_was(Settled(
            Verdict.STOPPED,
            "a person ended the incident before the verification wait reached a verdict"
        )))


@pytest.mark.unit
def test_the_verdict_waits_for_a_minute_that_began_after_the_action() -> None:
    # The newest bucket covers the minute in progress, aggregated over the
    # seconds elapsed so far - mostly pre-action seconds. A verdict read off
    # that minute describes the incident, not the mitigation.
    Scenario() \
        .given(
            fetch_metrics := _metrics_recovering_only_after_the_action()
        ) \
        .when(
            lambda: what_watching_the_service_settled(*_watched_with(
                fetch_metrics,
                an_action_in_force_at_once,
                now=a_clock_frozen_at(ACTION_TIME)
            ))
        ) \
        .then(all_of(
            _the_service_was_looked_at(fetch_metrics, times=2),
            _the_verdict_is(Verdict.CONFIRMED)
        ))


@pytest.mark.unit
def test_a_look_with_no_minute_since_the_action_says_it_saw_none() -> None:
    # Nothing has answered yet, so the look has no level to report - "still at
    # the incident's level" said there states what nothing measured.
    Scenario() \
        .given(
            published := _a_page_listening()
        ) \
        .when(
            lambda: what_watching_the_service_settled(*_watched_with(
                _metrics_recovering_only_after_the_action(),
                an_action_in_force_at_once,
                publisher=published.append,
                now=a_clock_frozen_at(ACTION_TIME)
            ))
        ) \
        .then(
            _the_looks_saw_no_minute(published, expected=(True, False))
        )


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
            published := _a_page_listening()
        ) \
        .when(
            lambda: what_watching_the_service_settled(*_watched_with(
                _metrics_reading(a_recovered_window()),
                an_action_in_force_at_once,
                publisher=published.append,
                now=a_clock_frozen_at(ACTION_TIME)
            ))
        ) \
        .then(
            _the_wait_was_announced(published, times=1)
        )


@pytest.mark.unit
def test_the_wait_says_which_minute_it_will_judge_from() -> None:
    # Not the minute the action fell inside: that one is aggregated over
    # seconds either side of the change and can only blur the two states
    # together. Saying which minute counts is what makes the wait checkable.
    Scenario() \
        .given(
            published := _a_page_listening()
        ) \
        .when(
            lambda: what_watching_the_service_settled(*_watched_with(
                _metrics_reading(a_recovered_window()),
                an_action_in_force_at_once,
                publisher=published.append,
                now=a_clock_frozen_at(ACTION_TIME)
            ))
        ) \
        .then(
            _the_wait_will_judge_from(published, _THE_FIRST_WHOLE_MINUTE_AFTER)
        )


@pytest.mark.unit
def test_each_look_at_the_service_is_published_with_what_it_saw() -> None:
    # The narration of a wait is the looking, not the waiting - a line per
    # check is what turns a blank two minutes into a page that is visibly
    # working.
    Scenario() \
        .given(
            published := _a_page_listening()
        ) \
        .when(
            lambda: what_watching_the_service_settled(*_watched_with(
                _metrics_reading(a_recovered_window()),
                an_action_in_force_at_once,
                publisher=published.append,
                now=a_clock_frozen_at(ACTION_TIME)
            ))
        ) \
        .then(
            _each_look_reported(published, recoveries=(True,))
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
                     fetch_metrics: _ReadTheService,
                     onset: datetime | None = None,
                     read_the_rule: _ReadTheRule | None = None) -> Settled:
    """One flag revert on the incident, watched on a clock that never runs
    out - so the looks the metrics and the rule allow are the looks taken -
    and judged by the rule that paged where `read_the_rule` is given."""
    return what_watching_the_service_settled(*_watched_with(
        fetch_metrics,
        an_action_in_force_at_once,
        action=_A_FLAG_REVERT,
        acted_from=_CLAIMED_AT,
        publisher=publish,
        onset=onset,
        read_the_rule=read_the_rule,
        now=a_clock_frozen_at(ACTION_TIME)
    ))


def _judged_on_its_levels(publish: _Publish) -> Settled:
    """A first look with no minute since the action, and a second that has
    one and finds the service recovered."""
    return _a_flag_reverted(publish, _metrics_recovering_only_after_the_action())


def _judged_on_its_sight(publish: _Publish) -> Settled:
    """A blind spot whose rows come back in the action's own minute, and are
    read again on the second look."""
    return _a_flag_reverted(publish, _metrics_whose_rows_return_in_the_actions_own_minute(),
                            onset=THE_ONSET)


def _judged_on_its_sight_at_the_first_look(publish: _Publish) -> Settled:
    """A blind spot whose rows are back by the first look, so the look the wait
    is announced on is the one that settles it."""
    return _a_flag_reverted(publish, _metrics_reading(a_window_whose_readings_return_at(CALM_RATE)),
                            onset=THE_ONSET)


def _judged_on_its_receipt(publish: _Publish) -> Settled:
    """A discard on a service that publishes nothing, settled by what the
    store says it removed."""
    return what_watching_the_service_settled(*_watched_with(
        _metrics_reading([]),
        an_action_in_force_at_once,
        action=_A_DISCARD,
        publisher=publish,
        onset=THE_ONSET,
        now=a_clock_that_runs_out_after_one_look(ACTION_TIME)
    ))


def _refuted_for_never_departing(publish: _Publish) -> Settled:
    """A restart on a service whose window never departed."""
    return what_watching_the_service_settled(*_watched_with(
        _metrics_reading(a_window_that_never_departed()),
        an_action_in_force_at_once,
        action=_A_RESTART, publisher=publish,
        now=a_clock_that_runs_out_after_one_look(ACTION_TIME)
    ))


def _the_rule_stopped_firing() -> _ReadTheRule:
    return _a_rule_reading(_a_rule_standing(service_is=ServiceUnderRule.NORMAL,
                                            evaluated_at=_AN_EVALUATION_SINCE_THE_CHANGE))


def _judged_by_the_rule(publish: _Publish) -> Settled:
    """The rule read once, stopped firing over minutes since the change."""
    return _a_flag_reverted(publish, _metrics_reading(a_recovered_window()),
                            read_the_rule=_the_rule_stopped_firing())


def _read_again_after_its_metrics_went_unanswered(publish: _Publish) -> Settled:
    """The service's read failing once, and answering recovered on the next."""
    return _a_flag_reverted(publish, _a_read_that_fails_once_then_answers(a_recovered_window()))


def _judged_by_the_rule_after_it_went_unanswered(publish: _Publish) -> Settled:
    """The rule's read failing once, and answering stopped on the next."""
    stopped = _a_rule_standing(service_is=ServiceUnderRule.NORMAL,
                               evaluated_at=_AN_EVALUATION_SINCE_THE_CHANGE)

    return _a_flag_reverted(publish, _metrics_reading(a_recovered_window()),
                            read_the_rule=_a_rule_reading_in_turn(
                                _AReadThatFailed(DONT_CARE_RULE_FAILURE), stopped))


def _judged_by_the_rule_with_its_metrics_unanswered(publish: _Publish) -> Settled:
    """The service never read, and the rule stopped on the first pass - which
    the rule's path judges all the same, the window only dating the recovery."""
    return _a_flag_reverted(publish, _a_read_that_never_answers(),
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
            published := _a_page_listening()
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
            published := _a_page_listening()
        ) \
        .when(
            lambda: what_watching_the_service_settled(*_watched_with(
                _a_read_that_fails_once_then_answers(
                    a_recovered_window()
                ),
                an_action_in_force_at_once,
                publisher=published.append,
                now=a_clock_frozen_at(ACTION_TIME)
            ))
        ) \
        .then(all_of(
            _the_verdict_is(Verdict.CONFIRMED),
            _the_unanswered_read_was_said(
                published, _THE_FIRST_WHOLE_MINUTE_AFTER
            ),
            _each_look_reported(published, recoveries=(True,))
        ))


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
            lambda: what_watching_the_service_settled(*_watched_with(
                _a_read_that_never_answers(),
                an_action_in_force_at_once,
                now=a_clock_that_runs_out_after_one_look(ACTION_TIME)
            ))
        ) \
        .then(
            _the_verdict_is(Verdict.ESCALATED)
        )


@pytest.mark.unit
def test_a_change_the_platform_stopped_applying_reaches_no_verdict() -> None:
    # The other way no verdict is reached, and it is not the one above. There the
    # service could not be read; here it was readable throughout and the *change*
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
            lambda: what_watching_the_service_settled(*_watched_with(
                _metrics_reading(a_still_failing_window()),
                _a_platform_that_has_stopped_applying_it(),
                now=a_clock_frozen_at(ACTION_TIME)
            ))
        ) \
        .then(all_of(
            _the_verdict_is(Verdict.ESCALATED),
            _the_reason_mentions("never applied"),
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
            lambda: what_watching_the_service_settled(*_watched_with(
                _metrics_reading(a_still_failing_window()),
                lambda: Arrival.TAKEN_BACK,
                now=a_clock_frozen_at(ACTION_TIME)
            ))
        ) \
        .then(all_of(
            _the_verdict_is(Verdict.ESCALATED),
            _the_reason_mentions("the number of replicas asked for was taken back before they "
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
            published := _a_page_listening()
        ) \
        .when(
            lambda: what_watching_the_service_settled(*_watched_with(
                _metrics_reading(a_recovered_window()),
                _a_platform_that_takes_two_passes_to_apply_it(),
                publisher=published.append,
                now=a_clock_frozen_at(ACTION_TIME)
            ))
        ) \
        .then(all_of(
            _the_verdict_is(Verdict.CONFIRMED),
            _the_looks_published_number(published, 1)
        ))


@pytest.mark.unit
def test_a_change_still_arriving_is_asked_about_again_only_after_a_wait() -> None:
    # Two answers that it is still arriving, so two waits. With none, the
    # platform would be asked as fast as it answers until the time allowed ran out.
    waits = Kept[float]()

    Scenario() \
        .when(
            lambda: what_watching_the_service_settled(*_watched_with(
                _metrics_reading(a_recovered_window()),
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
            lambda: what_watching_the_service_settled(*_watched_with(
                _metrics_whose_readings_return_on_the_second_look(),
                an_action_in_force_at_once,
                sleep=waits.take, action=_A_FLAG_REVERT, onset=THE_ONSET,
                now=a_clock_frozen_at(ACTION_TIME)
            ))
        ) \
        .then(it_waited(waits, times=1))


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
            published := _a_page_listening(),
            the_service_keeps_flapping := a_window_that_keeps_flapping(),
            past_the_configured_wait := A_SHORT_WAIT_IN_SECONDS + 30,
            past_the_wait_its_rhythm_asks_for := A_SHORT_WAIT_IN_SECONDS * 4,
            # 11:10:30 to 11:11 is thirty seconds, and the five clear minutes
            # this window asks for end at 11:16.
            the_wait_the_flap_earns := 30 + 5 * 60
        ) \
        .when(
            lambda: what_watching_the_service_settled(*_watched_with(
                _metrics_reading(the_service_keeps_flapping),
                an_action_in_force_at_once,
                settings=_some_mitigation_settings(),
                publisher=published.append,
                now=a_clock_reading_at(
                    ACTION_TIME,
                    past_the_configured_wait,
                    past_the_wait_its_rhythm_asks_for
                )
            ))
        ) \
        .then(all_of(
            _the_verdict_is(Verdict.REFUTED),
            _the_looks_published_number(published, 2),
            _the_wait_allowed(published, the_wait_the_flap_earns)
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
            published := _a_page_listening(),
            the_service_never_recovers := a_still_failing_window(),
            # 11:10:30 to 11:11 is thirty seconds, and the one clear minute this
            # window asks for ends at 11:12.
            the_wait_a_step_incident_earns := 30 + 60
        ) \
        .when(
            lambda: what_watching_the_service_settled(*_watched_with(
                _metrics_reading(the_service_never_recovers),
                an_action_in_force_at_once,
                settings=_some_mitigation_settings(),
                publisher=published.append,
                now=a_clock_that_runs_out_after_one_look(ACTION_TIME)
            ))
        ) \
        .then(all_of(
            _the_verdict_is(Verdict.REFUTED),
            _the_wait_allowed(published, the_wait_a_step_incident_earns)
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
            published := _a_page_listening(),
            the_service_never_recovers := a_still_failing_window(),
            a_source_a_minute_late := 1,
            # 11:10:30 to 11:11 is thirty seconds, the one clear minute ends at
            # 11:12, and its reading arrives a minute after that.
            the_wait_a_late_reading_earns := 30 + 60 + 60
        ) \
        .when(
            lambda: what_watching_the_service_settled(*_watched_with(
                _metrics_reading(the_service_never_recovers),
                an_action_in_force_at_once,
                reporting_lag_minutes=a_source_a_minute_late,
                publisher=published.append,
                now=a_clock_that_runs_out_after_one_look(ACTION_TIME)
            ))
        ) \
        .then(all_of(
            _the_verdict_is(Verdict.REFUTED),
            _the_wait_allowed(published, the_wait_a_late_reading_earns)
        ))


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
            published := _a_page_listening(),
            the_change_lands_in_the_minute_after := 40
        ) \
        .when(
            lambda: what_watching_the_service_settled(*_watched_with(
                _metrics_reading(a_recovered_window()),
                _a_platform_that_takes_two_passes_to_apply_it(),
                publisher=published.append,
                now=a_clock_reading_at(
                    ACTION_TIME, the_change_lands_in_the_minute_after
                )
            ))
        ) \
        .then(all_of(
            _the_verdict_is(Verdict.CONFIRMED),
            _the_wait_will_judge_from(published, to_iso(the_minute(
                ACTION_TIME + timedelta(seconds=the_change_lands_in_the_minute_after) + _A_MINUTE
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
            published := _a_page_listening()
        ) \
        .when(
            lambda: what_watching_the_service_settled(*_watched_with(
                _a_read_that_never_answers(),
                an_action_in_force_at_once,
                publisher=published.append,
                now=a_clock_that_runs_out_after_one_look(ACTION_TIME)
            ))
        ) \
        .then(all_of(
            _the_verdict_is(Verdict.ESCALATED),
            _the_wait_was_announced(published, times=0)
        ))


@pytest.mark.unit
def test_a_service_that_has_not_recovered_yet_is_published_as_not_recovered() -> None:
    # "Checked, and it is still bad" is the ordinary case for most of a wait,
    # and reporting only recovery would make a refuted action's whole
    # verification invisible.
    Scenario() \
        .given(
            published := _a_page_listening()
        ) \
        .when(
            lambda: what_watching_the_service_settled(*_watched_with(
                _metrics_reading(a_still_failing_window()),
                an_action_in_force_at_once,
                publisher=published.append,
                now=a_clock_that_runs_out_after_one_look(ACTION_TIME)
            ))
        ) \
        .then(
            _each_look_reported(published, recoveries=(False,))
        )


@pytest.mark.unit
def test_a_service_that_came_back_before_the_action_is_recorded_at_that_minute() -> None:
    # The minute recorded is a fact about the service, so it is neither the
    # minute Argus acted in nor the minute it stopped watching. Here the shop
    # came back at 11:08 on its own and the action followed at 11:10:30, so a
    # record reading 11:11 would credit the action with a recovery that preceded
    # it - the false attribution nothing in the account can show today.
    the_minute_it_came_back = _the_first_calm_minute_after_the_failure(
        a_window_recovered_before_the_action()
    )

    Scenario() \
        .given(
            published := _a_page_listening()
        ) \
        .when(
            lambda: what_watching_the_service_settled(*_watched_with(
                _metrics_reading(a_window_recovered_before_the_action()),
                an_action_in_force_at_once,
                publisher=published.append,
                now=a_clock_frozen_at(ACTION_TIME)
            ))
        ) \
        .then(all_of(
            _the_verdict_is(Verdict.CONFIRMED),
            _the_recovery_was_recorded_at(published, the_minute_it_came_back)
        ))


@pytest.mark.unit
def test_a_recovery_is_recorded_after_the_minute_the_incident_began() -> None:
    # On a service that flapped before this incident, the first persisted run in
    # the window is the earlier episode, and its end is a recovery from an
    # incident that had not yet begun - credited to an action taken minutes
    # later. Where the incident began was decided by the investigation, and the
    # recovery is looked for after it.
    window = _a_window_that_flapped_before_the_incident()
    the_incident_began = _dated_from(window[_THE_INCIDENTS_FIRST_MINUTE])
    the_minute_it_came_back = to_iso(
        window[_THE_INCIDENTS_FIRST_MINUTE + 3].bucket_id
    )

    Scenario() \
        .given(
            published := _a_page_listening()
        ) \
        .when(
            lambda: what_watching_the_service_settled(*_watched_with(
                _metrics_reading(window),
                an_action_in_force_at_once,
                publisher=published.append,
                incident_began=the_incident_began,
                now=a_clock_frozen_at(_ACTED_IN_THE_INCIDENTS_LAST_MINUTE)
            ))
        ) \
        .then(all_of(
            _the_verdict_is(Verdict.CONFIRMED),
            _the_recovery_was_recorded_at(published, the_minute_it_came_back)
        ))


@pytest.mark.unit
def test_a_recovery_the_rule_confirmed_is_recorded_after_the_minute_the_incident_began() -> None:
    # The same where the rule that paged is what confirms the action: the minute
    # recorded is still read off the metrics, and still after the incident began.
    window = _a_window_that_flapped_before_the_incident()
    the_incident_began = _dated_from(window[_THE_INCIDENTS_FIRST_MINUTE])
    the_minute_it_came_back = to_iso(
        window[_THE_INCIDENTS_FIRST_MINUTE + 3].bucket_id
    )
    # Any span long enough for a one-minute evaluation to follow the change.
    some_time_later = 3 * _A_MINUTE
    the_rule_was_normal_at = _ACTED_IN_THE_INCIDENTS_LAST_MINUTE + some_time_later

    Scenario() \
        .given(
            published := _a_page_listening()
        ) \
        .when(
            lambda: what_watching_the_service_settled(*_watched_with(
                _metrics_reading(window),
                an_action_in_force_at_once,
                publisher=published.append,
                read_the_rule=_a_rule_reading(
                    _a_rule_standing(service_is=ServiceUnderRule.NORMAL,
                                     evaluated_at=the_rule_was_normal_at)
                ),
                incident_began=the_incident_began,
                now=a_clock_frozen_at(_ACTED_IN_THE_INCIDENTS_LAST_MINUTE)
            ))
        ) \
        .then(all_of(
            _the_verdict_is(Verdict.CONFIRMED),
            _the_recovery_was_recorded_at(published, the_minute_it_came_back)
        ))


def _dated_from(minute: MetricBucket,
                how_known: HowTheMinuteIsKnown = HowTheMinuteIsKnown.MEASURED
                ) -> EstablishedOnset:
    """An incident dated from `minute`, by its metrics unless a case says how
    else."""
    return EstablishedOnset(minute=minute.bucket_id, how_known=how_known)


def _the_first_calm_minute_after_the_failure(window: list[MetricBucket]) -> str:
    """The minute a window's service came back: the first back at the calm rate
    once it had left it."""
    failing_from = next(
        offset for offset, bucket in enumerate(window) if bucket.error_rate != CALM_RATE
    )

    return to_iso(next(
        bucket.bucket_id for bucket in window[failing_from:] if bucket.error_rate == CALM_RATE
    ))


def _a_window_that_flapped_before_the_incident() -> list[MetricBucket]:
    """Calm, an earlier episode - higher than this incident, and over - calm
    again, then the incident, then calm from the action on."""
    return a_window_of(
        [CALM_RATE] * CALM_MINUTES
        + [CALM_RATE * 9, CALM_RATE * 18, CALM_RATE * 18]
        + [CALM_RATE] * 4
        + [CALM_RATE * 4] * 3
        + [CALM_RATE] * 6
    )


@pytest.mark.unit
def test_the_verdict_is_the_same_whether_or_not_anybody_is_listening() -> None:
    # The account is never part of the work, here as everywhere else.
    Scenario() \
        .given(
            unheard := what_watching_the_service_settled(*_watched_with(
                _metrics_reading(a_recovered_window()),
                an_action_in_force_at_once,
                now=a_clock_frozen_at(ACTION_TIME)
            ))
        ) \
        .when(
            lambda: what_watching_the_service_settled(*_watched_with(
                _metrics_reading(a_recovered_window()),
                an_action_in_force_at_once,
                publisher=_a_page_listening().append,
                now=a_clock_frozen_at(ACTION_TIME)
            ))
        ) \
        .then(all_of(
            _the_verdict_is(Verdict.CONFIRMED),
            _the_verdict_matches(unheard)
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
            lambda: what_watching_the_service_settled(*_watched_with(
                _metrics_reading(the_heap_came_back_down),
                an_action_in_force_at_once,
                action=_A_RESTART,
                now=a_clock_frozen_at(ACTION_TIME)
            ))
        ) \
        .then(
            _the_verdict_is(Verdict.CONFIRMED)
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
            lambda: what_watching_the_service_settled(*_watched_with(
                _metrics_reading(the_heap_stayed_up),
                an_action_in_force_at_once,
                action=_A_RESTART,
                now=a_clock_that_runs_out_after_one_look(ACTION_TIME)
            ))
        ) \
        .then(
            _the_verdict_is(Verdict.REFUTED)
        )


@pytest.mark.unit
def test_a_deployment_that_recovered_after_a_rollback_confirms_it() -> None:
    Scenario() \
        .when(
            lambda: what_watching_the_service_settled(*_watched_with(
                _metrics_reading(a_recovered_window()),
                an_action_in_force_at_once,
                action=_A_ROLLBACK,
                now=a_clock_that_runs_out_after_one_look(ACTION_TIME)
            ))
        ) \
        .then(
            _the_verdict_is(Verdict.CONFIRMED)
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
            lambda: what_watching_the_service_settled(*_watched_with(
                _metrics_reading(the_readings_never_come_back),
                an_action_in_force_at_once,
                action=_A_FLAG_REVERT, onset=THE_ONSET,
                now=a_clock_that_runs_out_after_one_look(ACTION_TIME)
            ))
        ) \
        .then(
            _the_verdict_is(Verdict.REFUTED)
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
                _metrics_whose_readings_return_on_the_second_look()
            )
        ) \
        .when(
            lambda: what_watching_the_service_settled(*_watched_with(
                the_readings_come_back_late,
                an_action_in_force_at_once,
                action=_A_FLAG_REVERT, onset=THE_ONSET,
                now=a_clock_frozen_at(ACTION_TIME)
            ))
        ) \
        .then(all_of(
            _the_verdict_is(Verdict.CONFIRMED),
            _the_service_was_looked_at(the_readings_come_back_late, times=2),
            _the_reason_mentions("could be read again"),
            _the_reason_does_not_mention("ever departed")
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
            the_reads := _ReadsThatTakeAnHour(ACTION_TIME),
            the_readings_come_back_slowly := the_reads.reading_the_service(
                a_window_that_stops_at_the_onset(),
                a_window_whose_readings_return_at(CALM_RATE)
            )
        ) \
        .when(
            lambda: what_watching_the_service_settled(*_watched_with(
                the_readings_come_back_slowly,
                an_action_in_force_at_once,
                action=_A_ROLLBACK, onset=THE_ONSET,
                now=the_reads.now
            ))
        ) \
        .then(all_of(
            _the_verdict_is(Verdict.CONFIRMED),
            _the_service_was_looked_at(the_readings_come_back_slowly, times=2)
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
            the_reads := _ReadsThatTakeAnHour(ACTION_TIME),
            the_first_read_fails_slowly := the_reads.reading_the_service(
                _AReadThatFailed(dont_care_failure),
                a_recovered_window()
            )
        ) \
        .when(
            lambda: what_watching_the_service_settled(*_watched_with(
                the_first_read_fails_slowly,
                an_action_in_force_at_once,
                now=the_reads.now
            ))
        ) \
        .then(all_of(
            _the_verdict_is(Verdict.CONFIRMED),
            _the_service_was_looked_at(the_first_read_fails_slowly, times=2)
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
            the_reads := _the_service_read_in_turn(
                a_still_failing_window(),
                _AReadThatFailed(DONT_CARE_READ_FAILURE),
                a_recovered_window()
            )
        ) \
        .when(
            lambda: what_watching_the_service_settled(*_watched_with(
                the_reads,
                an_action_in_force_at_once,
                settings=_some_mitigation_settings(),
                now=a_clock_reading_at(ACTION_TIME, some_seconds_in, the_deadline,
                                       the_deadline + some_seconds_in)
            ))
        ) \
        .then(all_of(
            _the_verdict_is(Verdict.CONFIRMED),
            _the_service_was_looked_at(the_reads, times=3)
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
            lambda: what_watching_the_service_settled(*_watched_with(
                _the_service_read_in_turn(
                    a_still_failing_window(),
                    _AReadThatFailed(DONT_CARE_READ_FAILURE)
                ),
                an_action_in_force_at_once,
                settings=_some_mitigation_settings(),
                now=a_clock_reading_at(ACTION_TIME, some_seconds_in, the_deadline,
                                       the_deadline + A_SHORT_WAIT_IN_SECONDS)
            ))
        ) \
        .then(all_of(
            _the_verdict_is(Verdict.ESCALATED),
            _the_reason_mentions("could not be read once the time allowed had run out")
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
            lambda: what_watching_the_service_settled(*_watched_with(
                _metrics_reading(a_recovered_window()),
                _a_platform_unreadable_once_then_applying_it(),
                now=a_clock_frozen_at(ACTION_TIME)
            ))
        ) \
        .then(
            _the_verdict_is(Verdict.CONFIRMED)
        )


@pytest.mark.unit
def test_a_change_whose_arrival_could_not_be_read_by_the_deadline_reaches_no_verdict() -> None:
    # Not a change that had not arrived: nobody could say whether it had. No
    # verdict either way.
    Scenario() \
        .when(
            lambda: what_watching_the_service_settled(*_watched_with(
                _metrics_reading(a_recovered_window()),
                _a_platform_nobody_can_read(),
                now=a_clock_that_runs_out_after_one_look(ACTION_TIME)
            ))
        ) \
        .then(all_of(
            _the_verdict_is(Verdict.ESCALATED),
            _the_reason_mentions("whether the change had reached the service could not be read")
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
                _metrics_whose_rows_return_in_the_actions_own_minute()
            )
        ) \
        .when(
            lambda: what_watching_the_service_settled(*_watched_with(
                the_rows_return_as_the_action_lands,
                an_action_in_force_at_once,
                action=_A_ROLLBACK,
                acted_from=_CLAIMED_AT,
                onset=THE_ONSET,
                now=a_clock_frozen_at(ACTION_TIME)
            ))
        ) \
        .then(all_of(
            _the_verdict_is(Verdict.CONFIRMED),
            _the_service_was_looked_at(the_rows_return_as_the_action_lands, times=2),
            _the_reason_mentions("could be read again"),
            _the_reason_does_not_mention("ever departed"),
            _the_reason_does_not_mention("no longer at the incident's level")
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
            lambda: what_watching_the_service_settled(*_watched_with(
                the_rows_return_from_the_claim_s_minute,
                an_action_in_force_at_once,
                action=_A_ROLLBACK,
                acted_from=_CLAIMED_LATE_IN_A_MINUTE,
                onset=THE_ONSET,
                now=a_clock_frozen_at(_EARLY_IN_THE_MINUTE_AFTER_THE_CLAIM_S)
            ))
        ) \
        .then(all_of(
            _the_verdict_is(Verdict.CONFIRMED),
            _the_service_was_looked_at(the_rows_return_from_the_claim_s_minute, times=2),
            _the_reason_mentions("could be read again"),
            _the_reason_does_not_mention("ever departed")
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
            lambda: what_watching_the_service_settled(*_watched_with(
                the_sight_was_there,
                an_action_in_force_at_once,
                action=_A_FLAG_REVERT,
                acted_from=_CLAIMED_LATE_IN_A_MINUTE,
                onset=THE_ONSET,
                # One look and no more: a wait that took this window for a blind
                # spot would otherwise wait on it for ever.
                now=a_clock_that_runs_out_after_one_look(_EARLY_IN_THE_MINUTE_AFTER_THE_CLAIM_S)
            ))
        ) \
        .then(all_of(
            _the_verdict_is(Verdict.REFUTED),
            _the_service_was_looked_at(the_sight_was_there, times=1),
            _the_reason_mentions("ever departed")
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
            published := _a_page_listening()
        ) \
        .when(
            lambda: what_watching_the_service_settled(*_watched_with(
                _metrics_whose_rows_return_in_the_actions_own_minute(),
                an_action_in_force_at_once,
                action=_A_ROLLBACK,
                acted_from=_CLAIMED_AT,
                publisher=published.append,
                onset=THE_ONSET,
                now=a_clock_frozen_at(ACTION_TIME)
            ))
        ) \
        .then(all_of(
            _the_verdict_is(Verdict.CONFIRMED),
            _each_look_reported(published, recoveries=(False, True)),
            _the_last_look_saw_the_rows_back_at(published, the_minute_the_rows_resumed)
        ))


@pytest.mark.unit
def test_the_wait_on_a_blind_spot_waits_for_its_metrics_to_be_read_again() -> None:
    # No level was read while its minutes were missing, so none is left to be
    # still at: said as one, the wait promised a reading nobody took, and the
    # look that settles it asks whether the metrics can be read again.
    Scenario() \
        .given(
            published := _a_page_listening()
        ) \
        .when(
            lambda: what_watching_the_service_settled(*_watched_with(
                _metrics_whose_rows_return_in_the_actions_own_minute(),
                an_action_in_force_at_once,
                action=_A_FLAG_REVERT,
                acted_from=_CLAIMED_AT,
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
            published := _a_page_listening()
        ) \
        .when(
            lambda: what_watching_the_service_settled(*_watched_with(
                _metrics_reading(a_recovered_window()),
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
            lambda: what_watching_the_service_settled(*_watched_with(
                _metrics_reading(the_readings_come_back),
                an_action_in_force_at_once,
                acted_from=_CLAIMED_AT, onset=THE_ONSET,
                now=a_clock_frozen_at(ACTION_TIME)
            ))
        ) \
        .then(all_of(
            _the_verdict_is(Verdict.CONFIRMED),
            _the_reason_does_not_mention(no_departure_is_reported)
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
            lambda: what_watching_the_service_settled(*_watched_with(
                _metrics_reading(the_readings_come_back_bad),
                an_action_in_force_at_once,
                acted_from=_CLAIMED_AT, onset=THE_ONSET,
                now=a_clock_frozen_at(ACTION_TIME)
            ))
        ) \
        .then(all_of(
            _the_verdict_is(Verdict.CONFIRMED),
            _the_reason_mentions(the_departure_is_reported)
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
    a_wobble_lasts = _some_thresholds().persistence_minutes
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
            lambda: what_watching_the_service_settled(*_watched_with(
                _metrics_reading(the_readings_come_back_calm),
                an_action_in_force_at_once,
                thresholds=_some_thresholds(),
                acted_from=_CLAIMED_AT,
                onset=THE_ONSET,
                now=a_clock_frozen_at(ACTION_TIME)
            ))
        ) \
        .then(all_of(
            _the_verdict_is(Verdict.CONFIRMED),
            _the_reason_does_not_mention(no_departure_is_reported)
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
            lambda: what_watching_the_service_settled(*_watched_with(
                _metrics_reading(the_service_never_recovers),
                an_action_in_force_at_once,
                acted_from=_CLAIMED_AT, onset=THE_ONSET,
                now=a_clock_that_runs_out_after_one_look(ACTION_TIME)
            ))
        ) \
        .then(
            _the_verdict_is(Verdict.REFUTED)
        )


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
    failures = iter([_AReadThatFailed(DONT_CARE_ARRIVAL_FAILURE)])

    def arrival() -> Arrival:
        failure = next(failures, None)

        if failure is not None:
            raise failure

        return Arrival.ARRIVED

    return arrival


def _a_platform_nobody_can_read() -> Callable[[], Arrival]:
    """A read of the rollout that fails every time it is asked."""
    def arrival() -> Arrival:
        raise _AReadThatFailed(DONT_CARE_ARRIVAL_FAILURE)

    return arrival


def _the_service_read_in_turn(*answers: list[MetricBucket] | Exception) -> MagicMock:
    """The service read once per answer, in order, sticking at the last - as the
    clocks here stick - and raising an answer that is a failure."""
    remaining = list(answers)

    def read() -> list[MetricBucket]:
        answer = remaining.pop(0) if len(remaining) > 1 else remaining[0]

        if isinstance(answer, Exception):
            raise answer

        return answer

    fetch_metrics: MagicMock = create_autospec(_ReadTheService, instance=True, side_effect=read)

    return fetch_metrics


def _the_looks_published_number(published: list[IncidentEvent],
                                expected: int) -> Assertion[Settled]:
    """That exactly this many looks at the service were published.

    The ordering assertion, counted rather than inspected: a loop that judged
    while the change was still arriving would publish a look per pass, so the
    count is what says the passes before arrival took none.
    """
    def assertion(_settled: Settled) -> bool:
        looks = [event for event in published if isinstance(event, RecoveryChecked)]
        if len(looks) != expected:
            raise AssertionError(
                f"Expected [{expected}] looks at the service, got [{len(looks)}]."
            )

        return True

    return assertion


def _metrics_that_never_recover() -> MagicMock:
    """A reader that would go on answering "still failing" for as long as it
    is asked - so what a test measures is how many times it was asked."""
    fetch_metrics: MagicMock = create_autospec(_ReadTheService, instance=True)
    fetch_metrics.side_effect = [a_still_failing_window(), a_still_failing_window()]

    return fetch_metrics


def _metrics_whose_rows_return_in_the_actions_own_minute() -> MagicMock:
    """The one window the existing blind-spot cases cannot express.

    `a_window_whose_readings_return_at` restores its rows at the first whole
    minute and the one after it, so the minute the action fell inside stays
    absent and the span that measures whether anything was ever seen never
    contains it. Here it does: the rollback lands mid-minute and that minute is
    the first to carry a row again, which is what actually happens when the thing
    being restored is the reporting itself.

    Two looks, because the first cannot settle anything. A row in the action's own
    minute is aggregated over seconds either side of the change, so it is evidence
    about neither state and the wait has to go round again - and the second look
    is where the first whole minute finally exists.
    """
    the_blind_minutes = {minute: CALM_RATE for minute in range(CALM_MINUTES)}
    # Offsets rather than instants, and these two are the whole of the case. 10 is
    # the minute `ACTION_TIME` falls inside, 11 is the first that wholly follows
    # it. Derived from the window's own shape so they move with it.
    acted_in = CALM_MINUTES + FAILING_MINUTES - 1
    first_whole = acted_in + 1

    fetch_metrics: MagicMock = create_autospec(_ReadTheService, instance=True)
    fetch_metrics.side_effect = [
        a_window_of_minutes(the_blind_minutes | {acted_in: CALM_RATE}),
        a_window_of_minutes(
            the_blind_minutes | {acted_in: CALM_RATE, first_whole: CALM_RATE}
        )
    ]

    return fetch_metrics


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

    fetch_metrics: MagicMock = create_autospec(_ReadTheService, instance=True)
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

    fetch_metrics: MagicMock = create_autospec(_ReadTheService, instance=True)
    fetch_metrics.side_effect = [
        a_window_of_minutes(the_calm_minutes | {watched_in: CALM_RATE, claimed_in: CALM_RATE})
    ]

    return fetch_metrics


def _metrics_recovering_only_after_the_action() -> MagicMock:
    """The first look ends at the action, so no whole minute has followed it
    yet; the second carries one, and only then can a verdict be read."""
    fetch_metrics: MagicMock = create_autospec(_ReadTheService, instance=True)
    fetch_metrics.side_effect = [a_window_ending_at_the_action(), a_recovered_window()]

    return fetch_metrics


def _metrics_whose_readings_return_on_the_second_look() -> MagicMock:
    """A blind spot on its first pass, and the rows back on its second.

    The first look carries nothing from the onset onwards, the action included,
    so the minute a verdict would be read from does not exist yet - which is
    every blind spot's first pass and not an edge of one. The second carries the
    minutes that returned.

    Two looks rather than one, because what the case is about is the pass in
    between: the wait has to still be waiting after the first. A single-window
    reader cannot tell a loop that kept watching from one that settled, since
    both would answer the same thing however many times they were asked.
    """
    fetch_metrics: MagicMock = create_autospec(_ReadTheService, instance=True)
    fetch_metrics.side_effect = [
        a_window_that_stops_at_the_onset(),
        a_window_whose_readings_return_at(CALM_RATE)
    ]

    return fetch_metrics


def _a_page_listening() -> list[IncidentEvent]:
    """Somewhere for the narration to land, so a test can read it back."""
    return []


def _the_verdict_matches(other: Settled) -> Assertion[Settled]:
    def assertion(settled: Settled) -> bool:
        if settled.verdict is not other.verdict:
            raise AssertionError(
                f"Expected the same verdict either way, got [{settled.verdict}] "
                f"with a listener and [{other.verdict}] without."
            )

        return True

    return assertion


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
            lambda: what_watching_the_service_settled(*_watched_with(
                _metrics_reading(a_window_that_never_departed()),
                an_action_in_force_at_once,
                action=_A_DISCARD,
                now=a_clock_frozen_at(ACTION_TIME)
            ))
        ) \
        .then(all_of(
            _the_verdict_is(Verdict.CONFIRMED),
            _the_reason_does_not_mention("no longer at the incident's level")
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
            lambda: what_watching_the_service_settled(*_watched_with(
                _metrics_reading([]),
                an_action_in_force_at_once,
                action=_A_DISCARD, onset=THE_ONSET,
                now=a_clock_that_runs_out_after_one_look(ACTION_TIME)
            ))
        ) \
        .then(all_of(
            _the_verdict_is(Verdict.CONFIRMED),
            # What confirmed it, and not merely that something did. Every minute
            # of a window holding no departure counts as recovered, so the
            # recovery rule reaches CONFIRMED here too - a case asserting the
            # verdict alone would stay green with the receipt still gated, which
            # is the hole this closes rather than the one it reports.
            _the_reason_mentions("the store reported what it removed"),
            _the_reason_does_not_mention("no longer at the incident's level")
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
            lambda: what_watching_the_service_settled(*_watched_with(
                _metrics_reading([]),
                an_action_in_force_at_once,
                action=_A_RESTART, onset=THE_ONSET,
                now=a_clock_that_runs_out_after_one_look(ACTION_TIME)
            ))
        ) \
        .then(all_of(
            _the_verdict_is_not(Verdict.CONFIRMED),
            _the_reason_does_not_mention("the store reported what it removed")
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
            lambda: what_watching_the_service_settled(*_watched_with(
                _metrics_reading(a_window_that_never_departed()),
                an_action_in_force_at_once,
                action=_A_RESTART,
                now=a_clock_that_runs_out_after_one_look(ACTION_TIME)
            ))
        ) \
        .then(all_of(
            _the_verdict_is_not(Verdict.CONFIRMED),
            _the_reason_does_not_mention("no longer at the incident's level"),
            _the_reason_does_not_mention("answer")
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
            lambda: what_watching_the_service_settled(*_watched_with(
                _metrics_reading(a_window), an_action_in_force_at_once,
                action=_A_RESTART,
                now=a_clock_that_runs_out_after_one_look(ACTION_TIME)
            ))
        ) \
        .then(all_of(
            _the_verdict_is(Verdict.REFUTED),
            _the_reason_mentions("no improvement for it to show - the memory in use was not "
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
            published := _a_page_listening()
        ) \
        .when(
            lambda: what_watching_the_service_settled(*_watched_with(
                _metrics_reading([]),
                an_action_in_force_at_once,
                action=_A_DISCARD,
                publisher=published.append,
                onset=THE_ONSET,
                now=a_clock_that_runs_out_after_one_look(ACTION_TIME)
            ))
        ) \
        .then(all_of(
            _the_verdict_is(Verdict.CONFIRMED),
            _the_wait_was_announced(published, times=0)
        ))


@pytest.mark.unit
def test_a_verdict_on_a_window_that_never_departed_announces_no_wait() -> None:
    # The other verdict that reads no minute since the action: nothing departed,
    # so nothing could come back, and no wait was ever under way.
    Scenario() \
        .given(
            published := _a_page_listening()
        ) \
        .when(
            lambda: what_watching_the_service_settled(*_watched_with(
                _metrics_reading(a_window_that_never_departed()),
                an_action_in_force_at_once,
                action=_A_RESTART,
                publisher=published.append,
                now=a_clock_that_runs_out_after_one_look(ACTION_TIME)
            ))
        ) \
        .then(all_of(
            _the_verdict_is(Verdict.REFUTED),
            _the_wait_was_announced(published, times=0)
        ))


@pytest.mark.unit
def test_a_measured_onset_is_still_judged_on_the_levels_it_always_was() -> None:
    # The half that must not move. Everything above is about a window with no
    # departure in it; this is a window with one, and asking whether it holds a
    # departure changes nothing about how it is judged - the service left its
    # baseline, came back, and the verdict is read off that as it always was.
    Scenario() \
        .when(
            lambda: what_watching_the_service_settled(*_watched_with(
                _metrics_reading(a_recovered_window()),
                an_action_in_force_at_once,
                action=_A_RESTART,
                now=a_clock_frozen_at(ACTION_TIME)
            ))
        ) \
        .then(all_of(
            _the_verdict_is(Verdict.CONFIRMED),
            _the_reason_mentions("the service was no longer at the incident's level"),
            _the_reason_does_not_mention("baseline"),
            _the_reason_is("the service was no longer at the incident's level")
        ))


# How many minutes of metrics are kept, and so the most a window ever holds.
_THE_LONGEST_WINDOW = 360
# The minutes every window below ends on: the one the action fell inside, and
# the two after it.
_FROM_THE_ACTION_ON = 3


# How many requests a minute a service answers where the errors of an incident are
# plain in every minute, and where one failed request is a tenth of a minute.
_ENOUGH_REQUESTS_TO_SHOW_A_FAULT = 1000
_TOO_FEW_TO_TELL_IN_A_MINUTE = 10


class _Reads(NamedTuple):
    """What the service reads in a minute of one of the windows below: where it
    runs when nothing is wrong, unless a case says otherwise."""

    error_rate: float = CALM_RATE
    p95_ms: int = CALM_P95_MS
    p99_ms: int = CALM_P99_MS
    memory_used_bytes: int = CALM_MEMORY_BYTES
    request_volume: int = _ENOUGH_REQUESTS_TO_SHOW_A_FAULT


_CALM = _Reads()
_FAILING = _Reads(error_rate=FAILING_RATE)
_SLOW = _Reads(p95_ms=CALM_P95_MS * 9 // 5, p99_ms=CALM_P99_MS * 9 // 5)
_SLOW_AND_FAILING = _SLOW._replace(error_rate=FAILING_RATE / 2)
_A_LITTLE_SLOW = _Reads(p95_ms=CALM_P95_MS * 3 // 2)
_FAILING_AND_VERY_SLOW = _FAILING._replace(p95_ms=CALM_P95_MS * 4)
_HEAVY = _Reads(memory_used_bytes=CALM_MEMORY_BYTES * 5 // 2)
_FAILING_AND_HEAVY = _HEAVY._replace(error_rate=FAILING_RATE)

# So many minutes reading so.
type _Stretch = tuple[int, _Reads]


class _ALongIncident(NamedTuple):
    """A window an incident is judged in: `during` the incident up to its
    action, `before` it, and `since` the action. Calm fills whatever is left of
    `window` ahead of them, and what does not fit has left it."""

    during: list[_Stretch]
    since: _Reads
    before: tuple[_Stretch, ...] = ()
    window: int = _THE_LONGEST_WINDOW

    def its_first_minute(self) -> int:
        return self.window - _FROM_THE_ACTION_ON - sum(minutes for minutes, _ in self.during)

    def the_action_was_at(self) -> datetime:
        return WINDOW_START + timedelta(minutes=self.window - _FROM_THE_ACTION_ON, seconds=30)

    def minutes(self) -> list[MetricBucket]:
        _, as_the_action_came = self.during[-1]
        each_minute = [
            reads for minutes, reads in [
                (self.window, _CALM), *self.before, *self.during,
                (1, as_the_action_came), (_FROM_THE_ACTION_ON - 1, self.since)
            ]
            for _ in range(minutes)
        ][-self.window:]

        return [bucket.model_copy(update=reads._asdict()) for bucket, reads in
                zip(a_window_of([CALM_RATE] * self.window), each_minute, strict=True)]


def _an_older_episode(ended_ago: int) -> tuple[_Stretch, ...]:
    """An hour of failing that ended `ended_ago` minutes before this incident."""
    an_hour = 60

    return (an_hour, _FAILING), (ended_ago, _CALM)


def _a_watch_of(incident: _ALongIncident,
                *,
                reading: list[MetricBucket] | None = None,
                **instead: Unpack[_Instead]) -> _Handed:
    """What the watch is handed to judge `incident` at the look its deadline is
    owed, for an incident its metrics dated unless a case says otherwise. `reading` is what
    was read of its minutes, left out where all of them were."""
    window = reading if reading is not None else incident.minutes()
    acted_at = incident.the_action_was_at()
    known = _Instead(acted_from=acted_at,
                     incident_began=_dated_from(window[incident.its_first_minute()]))
    known.update(instead)

    return _watched_with(_metrics_reading(window), an_action_in_force_at_once,
                         now=a_clock_that_runs_out_after_one_look(acted_at), **known)


@pytest.mark.unit
@pytest.mark.parametrize("incident", [
    pytest.param(_ALongIncident([(185, _FAILING)], since=_FAILING), id="failing for 185 minutes"),
    pytest.param(_ALongIncident([(240, _FAILING)], since=_FAILING), id="failing for 240 minutes"),
    pytest.param(_ALongIncident([(300, _FAILING)], since=_FAILING), id="failing for 300 minutes"),
    pytest.param(_ALongIncident([(5, _SLOW_AND_FAILING), (180, _SLOW)], since=_SLOW),
                 id="slow for 185 minutes, failing in the first five"),
    pytest.param(_ALongIncident([(5, _SLOW_AND_FAILING), (235, _SLOW)], since=_SLOW),
                 id="slow for 240 minutes, failing in the first five"),
    pytest.param(_ALongIncident([(120, _FAILING)], since=_FAILING, before=_an_older_episode(50)),
                 id="failing for 120 minutes, and for an hour before that"),
    pytest.param(_ALongIncident([(200, _FAILING)], since=_FAILING, before=_an_older_episode(50)),
                 id="failing for 200 minutes, and for an hour before that"),
    pytest.param(_ALongIncident([(8, _FAILING)], since=_FAILING, window=26),
                 id="failing for 8 minutes of a short window")
])
def test_an_action_that_did_nothing_is_refuted_however_long_the_incident(
    incident: _ALongIncident
) -> None:
    # Once an incident has held for about half the window, the window's quietest
    # half is minutes of the incident. Measured from that, nothing departed, every
    # minute read as recovered, and an action that did nothing was confirmed.
    Scenario() \
        .given(incident) \
        .when(lambda: what_watching_the_service_settled(*_a_watch_of(incident))) \
        .then(all_of(
            _the_verdict_is(Verdict.REFUTED),
            _the_reason_mentions("still at the incident's level")
        ))


@pytest.mark.unit
@pytest.mark.parametrize("incident", [
    pytest.param(_ALongIncident([(330, _FAILING)], since=_CALM), id="failing for 330 minutes"),
    pytest.param(_ALongIncident([(185, _SLOW)], since=_CALM), id="slow for 185 minutes"),
    pytest.param(_ALongIncident([(240, _SLOW)], since=_CALM), id="slow for 240 minutes"),
    pytest.param(_ALongIncident([(200, _A_LITTLE_SLOW)], since=_CALM),
                 id="a little slow for 200 minutes"),
    pytest.param(_ALongIncident([(270, _FAILING)], since=_CALM, before=_an_older_episode(50)),
                 id="failing for 270 minutes, and for an hour before that"),
    pytest.param(_ALongIncident([(8, _FAILING)], since=_CALM, window=26),
                 id="failing for 8 minutes of a short window")
])
def test_an_action_that_worked_is_confirmed_however_long_the_incident(
    incident: _ALongIncident
) -> None:
    # The same blindness from the other side: in a window the incident fills, the
    # onset's own rule finds no departure at all, and an action that had ended the
    # incident was refuted for a service that "never departed" and put back.
    Scenario() \
        .given(incident) \
        .when(lambda: what_watching_the_service_settled(*_a_watch_of(incident))) \
        .then(_the_verdict_is(Verdict.CONFIRMED))


@pytest.mark.unit
@pytest.mark.parametrize(("incident", "because"), [
    pytest.param(_ALongIncident([(345, _FAILING)], since=_FAILING),
                 "too few minutes from before the incident", id="345 minutes, did nothing"),
    pytest.param(_ALongIncident([(345, _FAILING)], since=_CALM),
                 "too few minutes from before the incident", id="345 minutes, worked"),
    pytest.param(_ALongIncident([(20, _FAILING)], since=_FAILING, window=30),
                 "too few minutes from before the incident", id="a young service, did nothing"),
    pytest.param(_ALongIncident([(20, _FAILING)], since=_CALM, window=30),
                 "too few minutes from before the incident", id="a young service, worked"),
    pytest.param(_ALongIncident([(260, _FAILING)], since=_FAILING, before=_an_older_episode(15)),
                 "nothing in the minutes read now stands out",
                 id="260 minutes just after another incident, did nothing"),
    pytest.param(_ALongIncident([(260, _FAILING)], since=_CALM, before=_an_older_episode(15)),
                 "nothing in the minutes read now stands out",
                 id="260 minutes just after another incident, worked"),
    pytest.param(_ALongIncident([(240, _FAILING)], since=_FAILING, before=_an_older_episode(5)),
                 "as unsettled in the minutes before the incident",
                 id="240 minutes straight after another incident, did nothing"),
    pytest.param(_ALongIncident([(240, _FAILING)], since=_CALM, before=_an_older_episode(5)),
                 "as unsettled in the minutes before the incident",
                 id="240 minutes straight after another incident, worked"),
    pytest.param(_ALongIncident([(200, _FAILING), (40, _FAILING_AND_VERY_SLOW)], since=_FAILING),
                 "part of what was wrong cleared",
                 id="a late slowness cleared and the errors did not"),
    pytest.param(_ALongIncident([(170, _HEAVY), (30, _FAILING_AND_HEAVY)], since=_HEAVY),
                 "part of what was wrong cleared",
                 id="the errors cleared and the memory did not"),
    pytest.param(_ALongIncident([(45, _HEAVY), (15, _FAILING_AND_HEAVY)], since=_HEAVY),
                 "part of what was wrong cleared",
                 id="the errors cleared and the memory, up for an hour, did not"),
    pytest.param(_ALongIncident([(100, _FAILING), (100, _FAILING_AND_HEAVY)], since=_HEAVY),
                 "part of what was wrong cleared",
                 id="errors for most of the window cleared, and the memory did not")
])
def test_a_window_that_cannot_say_whether_the_action_helped_is_handed_to_a_person(
    incident: _ALongIncident, because: str
) -> None:
    # A verdict either way here is a guess: confirmed closes an incident that may
    # be going on, and refuted puts back a change that may have ended it. The
    # person it goes to is told what could not be told.
    Scenario() \
        .given(incident) \
        .when(lambda: what_watching_the_service_settled(*_a_watch_of(incident))) \
        .then(all_of(
            _the_verdict_is(Verdict.ESCALATED),
            _the_reason_mentions(because),
            _the_reason_mentions("could not be told")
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
    incident = _ALongIncident([(60, _HEAVY)], since=_HEAVY,
                              window=_CALM_ENOUGH_READ_WHOLE + 60 + _FROM_THE_ACTION_ON)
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
            _the_verdict_is(Verdict.ESCALATED),
            _the_reason_mentions("too few minutes from before the incident")
        ))


@pytest.mark.unit
def test_errors_unsettled_before_are_said_to_be_however_little_of_the_memory_was_read() -> None:
    # The errors are the incident, and every minute of them was read.
    incident = _ALongIncident([(240, _FAILING)], since=_FAILING, before=_an_older_episode(5))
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
            _the_verdict_is(Verdict.ESCALATED),
            _the_reason_mentions("as unsettled in the minutes before the incident")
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


_MOST_REQUESTS_FAIL = _Reads(error_rate=0.6)
_A_TENTH_FAILS = _Reads(error_rate=0.1)
_ANOTHER_PROCESS_STARTED_AT = WINDOW_START.timestamp() + _AN_HOUR_IN_SECONDS


# Minutes of an incident that leaves its window just enough calm to judge by when the
# change is made, and too little one look later.
_SLOW_UNTIL_THE_CALM_RUNS_OUT = 337

# How late the service below reports its minutes, in minutes.
_A_MINUTE_LATE = 1


class _AServiceAsItRuns:
    """A service read as time passes: `during` its incident, and then a minute of
    `since` at a time from the first whole one after the action, the last of them for
    good. The clock and the sleeper move it on, its metrics come a minute late, the
    first `unread_for` minutes of asking for them go unanswered, and the change is in
    force once `rolls_out_for` whole minutes have passed. Where `a_new_process` is
    `None`, nobody reports when its process began. Its rule looks back over
    `its_rule_looks_back` minutes, and says it goes on firing for
    `its_rule_keeps_firing` more once it clears."""

    def __init__(self, during: list[_Stretch], since: list[_Reads],
                 before: tuple[_Stretch, ...] = (),
                 *, a_new_process: bool | None = False, unread_for: int = 0,
                 rolls_out_for: int = 0, its_rule_looks_back: int = 5,
                 its_rule_keeps_firing: int = 0) -> None:
        self._incident = _ALongIncident(during, since=_CALM, before=before)
        self._since = since
        self._a_new_process = a_new_process
        self._unread_for = unread_for
        self._rolls_out_for = rolls_out_for
        self._its_rule_looks_back = its_rule_looks_back
        self._its_rule_keeps_firing = its_rule_keeps_firing
        self.acted_at = self._incident.the_action_was_at()
        self.first_whole_minute = self.acted_at.replace(second=0) + _A_MINUTE
        self.began = _dated_from(self._incident.minutes()[self._incident.its_first_minute()])
        self._now = self.acted_at

    def now(self) -> datetime:
        return self._now

    def sleep(self, seconds: float) -> None:
        self._now += timedelta(seconds=seconds)

    def has_arrived(self) -> Arrival:
        in_force_at = self.first_whole_minute + self._rolls_out_for * _A_MINUTE
        is_in_force = not self._rolls_out_for or self._now >= in_force_at

        return Arrival.ARRIVED if is_in_force else Arrival.STILL_ARRIVING

    def metrics(self) -> list[MetricBucket]:
        if self._now < self.first_whole_minute + self._unread_for * _A_MINUTE:
            raise ConnectionError("the metrics source is not answering")

        before = self._incident.minutes()[:-(_FROM_THE_ACTION_ON - 1)]
        over = (self._now - self.first_whole_minute) // _A_MINUTE - _A_MINUTE_LATE

        minutes = before + [self._read_in(minute) for minute in range(over)]

        return minutes if self._a_new_process is not None else [
            bucket.model_copy(update={"process_start_time_seconds": None}) for bucket in minutes
        ]

    def its_rule(self) -> AlertRuleStanding:
        """The rule on its latency, evaluated each minute: normal once none of the
        minutes it looks back over was slow, as every one before the action was."""
        range_minutes = self._its_rule_looks_back
        evaluated_at = self._now.replace(second=0)
        over = (evaluated_at - self.first_whole_minute) // _A_MINUTE

        resolved = all(minute >= 0 and self._reads_in(minute).p95_ms == CALM_P95_MS
                       for minute in range(over - range_minutes, over))

        return _a_rule_standing(
            service_is=ServiceUnderRule.NORMAL if resolved else ServiceUnderRule.NOT_NORMAL,
            evaluated_at=evaluated_at,
            range_seconds=range_minutes * _A_MINUTE_IN_SECONDS,
            keep_firing_for_seconds=self._its_rule_keeps_firing * _A_MINUTE_IN_SECONDS
        )

    def _reads_in(self, minute: int) -> _Reads:
        return self._since[min(minute, len(self._since) - 1)]

    def _read_in(self, minute: int) -> MetricBucket:
        [bucket] = a_window_of([CALM_RATE])
        started = {"process_start_time_seconds": _ANOTHER_PROCESS_STARTED_AT}

        return bucket.model_copy(update={
            "bucket_id": self.first_whole_minute + minute * _A_MINUTE,
            **self._reads_in(minute)._asdict(),
            **(started if self._a_new_process else {})
        })


def _a_watch_as_it_runs(service: _AServiceAsItRuns, **instead: Unpack[_Instead]) -> _Handed:
    """What the watch is handed to judge `service` for as long as it takes."""
    known = _Instead(sleep=service.sleep, acted_from=service.acted_at,
                     incident_began=service.began, reporting_lag_minutes=_A_MINUTE_LATE)
    known.update(instead)

    return _watched_with(service.metrics, service.has_arrived, now=service.now, **known)


_BY_ITS_RULE_AND_BY_THE_LEVELS = pytest.mark.parametrize("by_its_rule", [
    pytest.param(True, id="by its rule"),
    pytest.param(False, id="by the levels")
])


@pytest.mark.unit
@_BY_ITS_RULE_AND_BY_THE_LEVELS
@pytest.mark.parametrize(("since", "a_new_process", "minutes_failing"), [
    pytest.param([_MOST_REQUESTS_FAIL], False, 2, id="the same process, for two minutes"),
    pytest.param([_MOST_REQUESTS_FAIL], True, 5, id="a new process, for five"),
    pytest.param([_A_TENTH_FAILS], True, 5, id="a new process, a tenth of them for five")
])
def test_a_change_that_ended_one_problem_and_began_another_is_refuted(
    since: list[_Reads], minutes_failing: int, *, a_new_process: bool, by_its_rule: bool
) -> None:
    # A slowdown went with the change, and requests that had not failed before it began
    # to. Failing had no level in this incident to be still at, and the rule that paged
    # watches latency, so either confirmed the change and the incident was closed.
    service = _AServiceAsItRuns([(20, _SLOW)], since=since, a_new_process=a_new_process)

    Scenario() \
        .given(service) \
        .when(lambda: what_watching_the_service_settled(*_a_watch_as_it_runs(
            service, read_the_rule=service.its_rule if by_its_rule else None
        ))) \
        .then(all_of(
            _the_verdict_is(Verdict.REFUTED),
            _the_reason_mentions("more of the service's requests have been failing since"),
            _it_was_settled_once_reported(service, whole_minutes=minutes_failing)
        ))


@pytest.mark.unit
@_BY_ITS_RULE_AND_BY_THE_LEVELS
@pytest.mark.parametrize(("since", "a_new_process", "recovered_after"), [
    pytest.param([_MOST_REQUESTS_FAIL, _CALM], False, 0, id="one minute"),
    pytest.param([_A_TENTH_FAILS] * 3 + [_CALM], True, 3, id="three, as a new process started")
])
def test_a_change_after_which_more_failed_only_briefly_is_confirmed(
    since: list[_Reads], recovered_after: int, *, a_new_process: bool, by_its_rule: bool
) -> None:
    service = _AServiceAsItRuns([(20, _SLOW)], since=since, a_new_process=a_new_process)

    Scenario() \
        .given(
            service,
            published := _a_page_listening()
        ) \
        .when(lambda: what_watching_the_service_settled(*_a_watch_as_it_runs(
            service, publisher=published.append,
            read_the_rule=service.its_rule if by_its_rule else None
        ))) \
        .then(all_of(
            _the_verdict_is(Verdict.CONFIRMED),
            _the_recovery_was_recorded_at(
                published,
                to_iso(the_minute(service.first_whole_minute + recovered_after * _A_MINUTE))
            )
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
    service = _AServiceAsItRuns([(20, _SLOW)], since=[_SLOW],
                                its_rule_looks_back=looks_back,
                                its_rule_keeps_firing=keeps_firing)

    Scenario() \
        .given(service) \
        .when(lambda: what_watching_the_service_settled(*_a_watch_as_it_runs(
            service, read_the_rule=service.its_rule
        ))) \
        .then(all_of(
            _the_verdict_is(Verdict.REFUTED),
            _the_reason_mentions("the service was still at the incident's level"),
            _the_reason_mentions(_THE_LEVELS_JUDGED),
            _it_was_watched_for_less_than(service, LONGEST_WATCHED_BY_A_RULE + _A_MINUTE)
        ))


@pytest.mark.unit
def test_a_change_that_helped_is_confirmed_by_the_levels_where_its_rule_needs_longer() -> None:
    service = _AServiceAsItRuns([(20, _SLOW)], since=[_CALM], its_rule_looks_back=_AN_HOUR)

    Scenario() \
        .given(service) \
        .when(lambda: what_watching_the_service_settled(*_a_watch_as_it_runs(
            service, read_the_rule=service.its_rule
        ))) \
        .then(all_of(
            _the_verdict_is(Verdict.CONFIRMED),
            _the_reason_mentions(_THE_LEVELS_JUDGED)
        ))


@pytest.mark.unit
def test_a_rule_that_would_have_its_time_is_the_only_judge() -> None:
    # A quarter of an hour back, a minute between evaluations and a minute's lag.
    service = _AServiceAsItRuns([(20, _SLOW)], since=[_SLOW], its_rule_looks_back=15)

    Scenario() \
        .given(service) \
        .when(lambda: what_watching_the_service_settled(*_a_watch_as_it_runs(
            service, read_the_rule=service.its_rule
        ))) \
        .then(all_of(
            _the_verdict_is(Verdict.REFUTED),
            _the_reason_is("the rule that fired was still firing when the time it allows ran out")
        ))


@pytest.mark.unit
def test_a_rule_that_needs_longer_is_still_taken_at_its_word_where_it_stops_firing_first() -> None:
    # It may go on firing for a day once it clears, and need not.
    service = _AServiceAsItRuns([(20, _SLOW)], since=[_CALM],
                                its_rule_keeps_firing=24 * _AN_HOUR)

    Scenario() \
        .given(service) \
        .when(lambda: what_watching_the_service_settled(*_a_watch_as_it_runs(
            service, read_the_rule=service.its_rule
        ))) \
        .then(all_of(
            _the_verdict_is(Verdict.CONFIRMED),
            _the_reason_is("the rule that fired stopped firing"),
            _it_was_watched_for_less_than(service, LONGEST_WATCHED_BY_A_RULE)
        ))


@pytest.mark.unit
def test_a_service_unread_as_the_levels_take_over_is_not_refuted_on_a_rule_still_firing() -> None:
    # Neither had its say: the rule is still over minutes from before the change, and no
    # minute since could be read.
    service = _AServiceAsItRuns([(20, _SLOW)], since=[_SLOW], its_rule_looks_back=_AN_HOUR,
                                unread_for=2 * _AN_HOUR)

    Scenario() \
        .given(service) \
        .when(lambda: what_watching_the_service_settled(*_a_watch_as_it_runs(
            service, read_the_rule=service.its_rule
        ))) \
        .then(all_of(
            _the_verdict_is(Verdict.ESCALATED),
            _the_reason_mentions("the service could not be read once")
        ))


@pytest.mark.unit
def test_one_bad_minute_late_in_a_long_wait_does_not_put_the_change_back() -> None:
    # Two minutes from the change were long over when it came. Counted from there alone,
    # the first noisy minute after them is enough to refute a change that worked.
    service = _AServiceAsItRuns(
        [(20, _SLOW)], since=[_CALM] * 3 + [_MOST_REQUESTS_FAIL] + [_CALM]
    )

    Scenario() \
        .given(service) \
        .when(lambda: what_watching_the_service_settled(*_a_watch_as_it_runs(
            service, read_the_rule=service.its_rule
        ))) \
        .then(_the_verdict_is(Verdict.CONFIRMED))


@pytest.mark.unit
def test_a_change_after_which_most_requests_fail_is_refuted_though_its_rule_cannot_be_read(
) -> None:
    # What the rule would say is about its own series, and is not waited for.
    service = _AServiceAsItRuns([(20, _SLOW)], since=[_MOST_REQUESTS_FAIL])

    Scenario() \
        .given(service) \
        .when(lambda: what_watching_the_service_settled(*_a_watch_as_it_runs(
            service, read_the_rule=_a_rule_nobody_can_read()
        ))) \
        .then(all_of(
            _the_verdict_is(Verdict.REFUTED),
            _the_reason_mentions("more of the service's requests have been failing since")
        ))


@pytest.mark.unit
def test_a_change_after_which_most_requests_fail_is_refuted_though_the_calm_has_left_the_window(
) -> None:
    # Whether it helped cannot be told of so long an incident. That it did harm can: the
    # minutes just before the change are all that asks.
    service = _AServiceAsItRuns([(_SLOW_UNTIL_THE_CALM_RUNS_OUT, _SLOW)],
                                since=[_MOST_REQUESTS_FAIL])

    Scenario() \
        .given(service) \
        .when(lambda: what_watching_the_service_settled(*_a_watch_as_it_runs(service))) \
        .then(all_of(
            _the_verdict_is(Verdict.REFUTED),
            _the_reason_mentions("more of the service's requests have been failing since")
        ))


@pytest.mark.unit
def test_how_a_new_process_started_takes_nothing_off_the_wait_for_a_recovery() -> None:
    # Slow for two minutes of every three, so a recovery has to hold for two. The first
    # three minutes of the new process are none of it, and the wait begins after them:
    # ended where it would have without them, it had one clear minute to judge by.
    slow_and_clear_by_turns = [(2, _SLOW), (1, _CALM)] * 5 + [(2, _SLOW)]
    service = _AServiceAsItRuns(slow_and_clear_by_turns, a_new_process=True,
                                since=[_A_TENTH_FAILS] * 3 + [_CALM])

    Scenario() \
        .given(service) \
        .when(lambda: what_watching_the_service_settled(*_a_watch_as_it_runs(service))) \
        .then(_the_verdict_is(Verdict.CONFIRMED))


@pytest.mark.unit
def test_a_new_process_that_goes_on_failing_on_and_off_is_judged_once_its_start_is_over() -> None:
    # Each of its bad minutes moved the deadline once, so it was watched for as long as it
    # had them, and every other incident waited behind it.
    slow_and_clear_by_turns = [(2, _SLOW), (1, _CALM)] * 5 + [(2, _SLOW)]
    bad_and_good_by_turns = [_A_TENTH_FAILS, _CALM] * 10 + [_CALM]
    service = _AServiceAsItRuns(slow_and_clear_by_turns, a_new_process=True,
                                since=bad_and_good_by_turns)

    Scenario() \
        .given(service) \
        .when(lambda: what_watching_the_service_settled(*_a_watch_as_it_runs(service))) \
        .then(all_of(
            _the_verdict_is(Verdict.CONFIRMED),
            _it_was_watched_for_less_than(service, timedelta(minutes=10))
        ))


@pytest.mark.unit
@_BY_ITS_RULE_AND_BY_THE_LEVELS
def test_a_look_that_finds_more_requests_failing_says_so(*, by_its_rule: bool) -> None:
    # The slowdown is over, so "still at the incident's level" is not what it found.
    service = _AServiceAsItRuns([(20, _SLOW)], since=[_MOST_REQUESTS_FAIL])

    Scenario() \
        .given(
            service,
            published := _a_page_listening()
        ) \
        .when(lambda: what_watching_the_service_settled(*_a_watch_as_it_runs(
            service, publisher=published.append,
            read_the_rule=service.its_rule if by_its_rule else None
        ))) \
        .then(_the_last_look_found_more_failing(published))


@pytest.mark.unit
def test_the_wait_is_announced_though_its_first_answered_look_finds_more_failing() -> None:
    # The wait is said at the first look answered, and this one has a verdict to come of
    # its own: said by that alone, the page went from the change to the verdict.
    service = _AServiceAsItRuns([(20, _SLOW)], since=[_MOST_REQUESTS_FAIL],
                                unread_for=_A_MINUTE_LATE + 1)

    Scenario() \
        .given(
            service,
            published := _a_page_listening()
        ) \
        .when(lambda: what_watching_the_service_settled(*_a_watch_as_it_runs(
            service, publisher=published.append
        ))) \
        .then(_the_wait_was_announced(published, times=1))


@pytest.mark.unit
@_BY_ITS_RULE_AND_BY_THE_LEVELS
def test_a_change_a_person_stopped_the_wait_on_is_not_refuted_by_what_fails_since(
    *, by_its_rule: bool
) -> None:
    # They read that more requests are failing and end the incident, on the very look that
    # would have put the change back.
    service = _AServiceAsItRuns([(20, _SLOW)], since=[_MOST_REQUESTS_FAIL])

    Scenario() \
        .given(
            the_person := _APersonWhoStopsOnReadingALook(
                service, not_before=service.first_whole_minute + (2 + _A_MINUTE_LATE) * _A_MINUTE
            )
        ) \
        .when(lambda: what_watching_the_service_settled(*_a_watch_as_it_runs(
            service, publisher=the_person.reads,
            still_wanted=the_person.still_wants_it,
            read_the_rule=service.its_rule if by_its_rule else None
        ))) \
        .then(_the_verdict_is(Verdict.STOPPED))


class _APersonWhoStopsOnReadingALook:
    """Ends the incident on the first look said at `not_before` or later."""

    def __init__(self, service: _AServiceAsItRuns, *, not_before: datetime) -> None:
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
    service = _AServiceAsItRuns([(20, _SLOW)], since=[_CALM])

    Scenario() \
        .given(
            the_person := _APersonWhoStopsOnReadingThatItRecovered()
        ) \
        .when(lambda: what_watching_the_service_settled(*_a_watch_as_it_runs(
            service, publisher=the_person.reads,
            still_wanted=the_person.still_wants_it,
            read_the_rule=service.its_rule if by_its_rule else None
        ))) \
        .then(_the_verdict_is(Verdict.STOPPED))


class _APersonWhoStopsOnReadingThatItRecovered:
    """Ends the incident on the first look said to find the service recovered."""

    def __init__(self) -> None:
        self._has_stopped = False

    def reads(self, event: IncidentEvent) -> None:
        if isinstance(event, RecoveryChecked) and event.recovered:
            self._has_stopped = True

    def still_wants_it(self) -> bool:
        return not self._has_stopped


@pytest.mark.unit
def test_a_look_that_finds_the_rule_still_firing_names_no_minute_of_recovery() -> None:
    # The metrics are calm from the change on, and the rule fires for as long as its range
    # reaches back into the slowdown. The postmortem ends the incident at the last minute any
    # look carried, so one carried by a look that found no recovery would date it.
    service = _AServiceAsItRuns([(20, _SLOW)], since=[_CALM])

    Scenario() \
        .given(
            published := _a_page_listening()
        ) \
        .when(lambda: what_watching_the_service_settled(*_a_watch_as_it_runs(
            service, publisher=published.append,
            read_the_rule=service.its_rule
        ))) \
        .then(_only_the_look_that_found_it_recovered_says_since_when(published))


@pytest.mark.unit
@pytest.mark.parametrize(("action", "a_new_process", "verdict", "because"), [
    pytest.param(_A_RESTART, False, Verdict.REFUTED, "still at the incident's level",
                 id="a restart that restarted nothing"),
    pytest.param(_A_RESTART, True, Verdict.ESCALATED, "part of what was wrong cleared",
                 id="a restart"),
    pytest.param(_A_RESTART, None, Verdict.ESCALATED, "part of what was wrong cleared",
                 id="a restart of a service that reports no start"),
    pytest.param(_A_FLAG_REVERT, False, Verdict.ESCALATED, "part of what was wrong cleared",
                 id="a flag, which starts no process")
])
def test_what_came_back_is_not_put_down_to_a_restart_that_never_happened(
    action: Action, verdict: Verdict, because: str, *, a_new_process: bool | None
) -> None:
    # The errors ended and the memory is as high as it was. Of a restart after which the
    # same process serves, they ended by themselves.
    service = _AServiceAsItRuns([(45, _HEAVY), (15, _FAILING_AND_HEAVY)], since=[_HEAVY],
                                a_new_process=a_new_process)

    Scenario() \
        .given(service) \
        .when(lambda: what_watching_the_service_settled(*_a_watch_as_it_runs(
            service, action=action
        ))) \
        .then(all_of(
            _the_verdict_is(verdict),
            _the_reason_mentions(because)
        ))


@pytest.mark.unit
@pytest.mark.parametrize(("since", "verdict", "because"), [
    pytest.param([_SLOW], Verdict.ESCALATED, "part of what was wrong cleared",
                 id="the errors ended and it is as slow as it was"),
    pytest.param([_MOST_REQUESTS_FAIL] * 3 + [_CALM], Verdict.CONFIRMED,
                 "no longer at the incident's level",
                 id="most requests failed for three minutes as it started"),
    pytest.param([_MOST_REQUESTS_FAIL], Verdict.REFUTED, "more of the service's requests",
                 id="most requests fail and go on failing")
])
def test_the_same_minutes_say_the_same_of_a_restart_whichever_of_the_two_was_restarted(
    since: list[_Reads], verdict: Verdict, because: str
) -> None:
    # The process these minutes name is the paged service's own. A dependency restarted
    # leaves it as it was, which was taken for a restart that restarted nothing.
    its_own = _AServiceAsItRuns([(45, _SLOW), (15, _SLOW_AND_FAILING)], since=since,
                                a_new_process=True)
    its_dependency_s = _AServiceAsItRuns([(45, _SLOW), (15, _SLOW_AND_FAILING)], since=since,
                                         a_new_process=False)

    Scenario() \
        .given(its_own, its_dependency_s) \
        .when(lambda: [
            what_watching_the_service_settled(*_a_watch_as_it_runs(
                its_own, action=_A_RESTART)),
            what_watching_the_service_settled(*_a_watch_as_it_runs(
                its_dependency_s, action=_A_DEPENDENCY_RESTARTED))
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
    pytest.param(_AServiceAsItRuns(
        [(45, _HEAVY), (15, _FAILING_AND_HEAVY)], a_new_process=True,
        since=[_HEAVY._replace(error_rate=FAILING_RATE * 2)] * 3 + [_HEAVY]
    ), id="failing more for three minutes as a new process started"),
    pytest.param(_AServiceAsItRuns(
        [(45, _HEAVY), (15, _FAILING_AND_HEAVY)], since=[_HEAVY], rolls_out_for=2
    ), id="while the change rolled out for two")
])
def test_errors_that_ended_as_the_change_came_into_force_are_still_part_of_what_did(
    service: _AServiceAsItRuns
) -> None:
    Scenario() \
        .given(service) \
        .when(lambda: what_watching_the_service_settled(*_a_watch_as_it_runs(service))) \
        .then(all_of(
            _the_verdict_is(Verdict.ESCALATED),
            _the_reason_mentions("part of what was wrong cleared")
        ))


def _it_was_settled_once_reported(service: _AServiceAsItRuns,
                                  *, whole_minutes: int) -> Assertion[Settled]:
    """The verdict came with the look that could first read so many whole minutes
    since the action, and with none before it."""
    expected = service.first_whole_minute + (whole_minutes + _A_MINUTE_LATE) * _A_MINUTE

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


# A service of few requests: when nothing fails, when one does, and in an incident
# failing two in ten - none of which fail in one minute of every nine.
_THIN_AND_CALM = _Reads(error_rate=0.0, request_volume=_TOO_FEW_TO_TELL_IN_A_MINUTE)
_THIN_WITH_A_FAILURE = _THIN_AND_CALM._replace(error_rate=1 / _TOO_FEW_TO_TELL_IN_A_MINUTE)
_THIN_AND_FAILING = _THIN_AND_CALM._replace(error_rate=2 / _TOO_FEW_TO_TELL_IN_A_MINUTE)
_THIN_ALL_THROUGH: tuple[_Stretch, ...] = ((_THE_LONGEST_WINDOW, _THIN_AND_CALM),)


@pytest.mark.unit
@pytest.mark.parametrize(("since", "verdict", "because"), [
    pytest.param(_THIN_AND_CALM, Verdict.ESCALATED, "too few of them to tell a recovery from luck",
                 id="clear in both minutes since"),
    pytest.param(_THIN_AND_FAILING, Verdict.REFUTED, "still at the incident's level",
                 id="failing in both")
])
def test_a_service_clear_for_too_few_minutes_to_rule_out_luck_is_handed_to_a_person(
    since: _Reads, verdict: Verdict, because: str
) -> None:
    # An incident still going on so few requests reads clear in one minute of nine, so
    # the first clear one was taken for the recovery and an action that did nothing was
    # confirmed. Refuted instead, an action that worked would be put back on a service
    # that has not failed once since.
    incident = _ALongIncident([(20, _THIN_AND_FAILING)], since=since, before=_THIN_ALL_THROUGH)

    Scenario() \
        .given(incident) \
        .when(lambda: what_watching_the_service_settled(*_a_watch_of(incident))) \
        .then(all_of(
            _the_verdict_is(verdict),
            _the_reason_mentions(because)
        ))


@pytest.mark.unit
def test_the_wait_to_tell_a_recovery_from_luck_is_never_longer_than_ten_minutes() -> None:
    # Two failing minutes and four clear ones, of four requests each: a recovery from
    # it would have to hold for twelve minutes to be told from the incident's own luck.
    four_requests = 4
    failing = _THIN_AND_CALM._replace(error_rate=1 / four_requests, request_volume=four_requests)
    clear = failing._replace(error_rate=0.0)
    # From half way through the action's minute to the end of the tenth after it.
    ten_minutes_of_evidence = 30 + 10 * _A_MINUTE_IN_SECONDS

    Scenario() \
        .given(
            published := _a_page_listening(),
            incident := _ALongIncident([(2, failing), (4, clear)] * 6 + [(2, failing)],
                                       since=failing, before=((_THE_LONGEST_WINDOW, clear),))
        ) \
        .when(lambda: what_watching_the_service_settled(
            *_a_watch_of(incident, publisher=published.append)
        )) \
        .then(_the_wait_allowed(published, ten_minutes_of_evidence))


@pytest.mark.unit
def test_how_a_new_process_started_is_not_held_against_too_few_clear_minutes() -> None:
    # The service above, whose ten clear minutes rule out no luck. What its new process
    # failed as it started is no sign of the incident, so they still leave it to a person.
    four_requests = 4
    failing = _THIN_AND_CALM._replace(error_rate=1 / four_requests, request_volume=four_requests)
    clear = failing._replace(error_rate=0.0)
    failing_more = failing._replace(error_rate=2 / four_requests)
    service = _AServiceAsItRuns(
        [(2, failing), (4, clear)] * 12 + [(2, failing)], since=[failing_more] * 3 + [clear],
        before=((_THE_LONGEST_WINDOW, clear),), a_new_process=True
    )

    Scenario() \
        .given(service) \
        .when(lambda: what_watching_the_service_settled(*_a_watch_as_it_runs(service))) \
        .then(all_of(
            _the_verdict_is(Verdict.ESCALATED),
            _the_reason_mentions("too few of them to tell a recovery from luck")
        ))


@pytest.mark.unit
def test_an_action_on_a_service_too_thin_to_show_an_incident_is_handed_to_a_person() -> None:
    # One failed request every ten minutes, and nothing departs. On a service that
    # answers more that refutes the action; here an incident would look the same.
    failing_now_and_then = ((9, _THIN_AND_CALM), (1, _THIN_WITH_A_FAILURE)) * 36
    a_window = _ALongIncident([(1, _THIN_AND_CALM)], since=_THIN_AND_CALM,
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
            _the_verdict_is(Verdict.ESCALATED),
            _the_reason_mentions("error rate moves too far by itself"),
            _the_reason_mentions("could not be told")
        ))


def _p95s(*each: int) -> list[_Stretch]:
    """A minute of each of these p95s, and everything else as usual."""
    return [(1, _Reads(p95_ms=p95_ms)) for p95_ms in each]


# A service judged slow above 260 ms, where it usually is, and one that stands about as
# high as that line: two minutes of three pass it and none is back where it was.
_USUALLY_FAST = tuple(_p95s(200, 200, 200, 200, 220) * 72)
_ABOUT_AS_SLOW_AS_THE_LINE = _p95s(265, 275, 245) * 8
_AS_SLOW_SINCE = [_Reads(p95_ms=p95_ms) for p95_ms in (245, 240, 265)] * 8
_FAILING_TOO_IN_ITS_SLOW_MINUTES = [
    (minutes, reads._replace(error_rate=FAILING_RATE) if reads.p95_ms > 260 else reads)
    for minutes, reads in _ABOUT_AS_SLOW_AS_THE_LINE
]


@pytest.mark.unit
@pytest.mark.parametrize(("during", "since", "verdict", "because"), [
    pytest.param(_ABOUT_AS_SLOW_AS_THE_LINE, _AS_SLOW_SINCE, Verdict.REFUTED,
                 "still at the incident's level", id="it did nothing"),
    pytest.param(_ABOUT_AS_SLOW_AS_THE_LINE, [_CALM], Verdict.CONFIRMED,
                 "no longer at the incident's level", id="it ended the slowdown"),
    pytest.param(_FAILING_TOO_IN_ITS_SLOW_MINUTES, _AS_SLOW_SINCE, Verdict.ESCALATED,
                 "part of what was wrong cleared", id="it ended the errors and not the slowdown")
])
def test_an_action_on_a_small_slowdown_is_judged_by_whether_the_service_is_back(
    during: list[_Stretch], since: list[_Reads], verdict: Verdict, because: str
) -> None:
    # Half of a small slowdown's own minutes read clear, and the first two after an
    # action that did nothing confirmed it.
    service = _AServiceAsItRuns(during, since=since, before=_USUALLY_FAST)
    # From half way through the action's minute to the end of the tenth after it, and the
    # minute the service's metrics come late by.
    ten_minutes_of_evidence = 30 + (10 + _A_MINUTE_LATE) * _A_MINUTE_IN_SECONDS

    Scenario() \
        .given(service, published := _a_page_listening()) \
        .when(lambda: what_watching_the_service_settled(*_a_watch_as_it_runs(
            service, publisher=published.append
        ))) \
        .then(all_of(
            _the_verdict_is(verdict),
            _the_reason_mentions(because),
            _the_wait_allowed(published, ten_minutes_of_evidence)
        ))


@pytest.mark.unit
def test_the_calm_leaving_the_window_while_the_wait_goes_on_ends_it() -> None:
    # The window slides as the wait goes on, and the calm is what it slides off.
    # Asked only at the first look, a wait begun with just enough calm would be
    # settled on a window that no longer held it.
    the_longest_the_calm_outlasts = _THE_LONGEST_WINDOW - _FROM_THE_ACTION_ON - 20
    incident = _ALongIncident([(the_longest_the_calm_outlasts, _FAILING)], since=_FAILING)
    window = incident.minutes()
    a_look_before_the_deadline = 10

    Scenario() \
        .given(
            fetch_metrics := _the_service_read_in_turn(window, window[1:])
        ) \
        .when(
            lambda: what_watching_the_service_settled(*_watched_with(
                fetch_metrics,
                an_action_in_force_at_once,
                acted_from=incident.the_action_was_at(),
                incident_began=_dated_from(window[incident.its_first_minute()]),
                now=a_clock_reading_at(incident.the_action_was_at(), 0, a_look_before_the_deadline)
            ))
        ) \
        .then(all_of(
            _the_verdict_is(Verdict.ESCALATED),
            _the_reason_mentions("too few minutes from before the incident"),
            _the_service_was_looked_at(fetch_metrics, times=2)
        ))


@pytest.mark.unit
def test_the_wait_on_a_long_flap_lasts_as_long_as_its_rhythm_asks() -> None:
    # The deadline is read by the bar the verdict is. Against the window's own
    # quietest half this flap has no rhythm, and the wait ended a minute before a
    # recovery from it could have shown.
    four_broken_and_one_clear = [(4, _FAILING), (1, _CALM)]
    # From half way through the action's minute to the end of the two clear ones
    # that are one more than its pause.
    the_wait_its_rhythm_earns = 30 + 2 * _A_MINUTE_IN_SECONDS

    Scenario() \
        .given(
            published := _a_page_listening(),
            incident := _ALongIncident(four_broken_and_one_clear * 60, since=_FAILING)
        ) \
        .when(lambda: what_watching_the_service_settled(
            *_a_watch_of(incident, publisher=published.append)
        )) \
        .then(_the_wait_allowed(published, the_wait_its_rhythm_earns))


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
    a_flat_window = _ALongIncident([(30, _CALM)], since=_CALM)

    Scenario() \
        .given(
            the_onset := _dated_from(a_flat_window.minutes()[a_flat_window.its_first_minute()],
                                     how_known)
        ) \
        .when(lambda: what_watching_the_service_settled(
            *_a_watch_of(a_flat_window, action=_A_DISCARD,
                          incident_began=the_onset)
        )) \
        .then(_the_verdict_is(verdict))


@pytest.mark.unit
def test_a_receipt_does_not_settle_an_incident_still_above_its_calm() -> None:
    # The alert dated this one, and its metrics fail for most of the window and
    # failed earlier in it too, which the onset's own rule cannot see. The receipt
    # was taken for the whole of what was wrong with the service still failing.
    incident = _ALongIncident([(270, _FAILING)], since=_FAILING, before=_an_older_episode(50))

    Scenario() \
        .given(
            the_onset := _dated_from(incident.minutes()[incident.its_first_minute()],
                                     HowTheMinuteIsKnown.STATED_BY_THE_ALERT)
        ) \
        .when(lambda: what_watching_the_service_settled(
            *_a_watch_of(incident, action=_A_DISCARD, incident_began=the_onset)
        )) \
        .then(_the_verdict_is(Verdict.REFUTED))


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
            fetch_metrics := _the_service_read_in_turn(
                nothing_published, a_window_whose_readings_return_at(CALM_RATE)
            )
        ) \
        .when(
            lambda: what_watching_the_service_settled(*_watched_with(
                fetch_metrics,
                an_action_in_force_at_once,
                onset=THE_ONSET, incident_began=an_onset_the_alert_stated,
                now=a_clock_frozen_at(ACTION_TIME)
            ))
        ) \
        .then(all_of(
            _the_verdict_is(Verdict.CONFIRMED),
            _the_reason_mentions("the service could be read again")
        ))


def _the_reason_is(expected: str) -> Assertion[Settled]:
    """The sentence the watch settled on, whole - what a later round is told,
    and what the account of the attempt closes with."""
    def assertion(settled: Settled) -> bool:
        if settled.because != expected:
            raise AssertionError(
                f"Expected the watch to settle because [{expected}], "
                f"got [{settled.because}]."
            )

        return True

    return assertion


def _the_service_was_looked_at(fetch_metrics: MagicMock, times: int) -> Assertion[Settled]:
    def assertion(_settled: Settled) -> bool:
        if fetch_metrics.call_count != times:
            raise AssertionError(
                f"Expected the service to be looked at [{times}] times, "
                f"got [{fetch_metrics.call_count}]."
            )

        return True

    return assertion


def _the_wait_was_announced(published: list[IncidentEvent], times: int) -> Assertion[Settled]:
    def assertion(_settled: Settled) -> bool:
        announced = [event for event in published if isinstance(event, AwaitingRecovery)]
        if len(announced) != times:
            raise AssertionError(
                f"Expected [{times}] announcements of the wait, got [{len(announced)}]."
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

    def while_reading_the_service(self, window: list[MetricBucket]) -> _ReadTheService:
        def read() -> list[MetricBucket]:
            self._landed = True
            return window

        return read

    def while_reading_the_rule(self, standing: AlertRuleStanding) -> _ReadTheRule:
        def read() -> AlertRuleStanding:
            self._landed = True
            return standing

        return read


class _ReadsThatTakeAnHour:
    """A clock that moves only while the service or its rule is being read, and
    an hour each time - past any deadline a sane configuration allows.

    What the clocks above cannot say. A clock read in turn answers the same
    whether the wait read it before a look or after one, and that difference is
    the whole of the cases using this: a look asked before the deadline and
    answered after it was asked in time.
    """

    def __init__(self, start: datetime) -> None:
        self._moment = start

    def now(self) -> datetime:
        return self._moment

    def reading_the_service(self, *answers: list[MetricBucket] | Exception) -> MagicMock:
        """The service read once per answer, in order, sticking at the last."""
        remaining = list(answers)

        def read() -> list[MetricBucket]:
            self._moment += timedelta(hours=1)
            answer = remaining.pop(0) if len(remaining) > 1 else remaining[0]

            if isinstance(answer, Exception):
                raise answer

            return answer

        fetch_metrics: MagicMock = create_autospec(
            _ReadTheService, instance=True, side_effect=read
        )

        return fetch_metrics

    def reading_the_rule(self, *answers: AlertRuleStanding | Exception) -> _ReadTheRule:
        """The rule read once per answer, in order, sticking at the last."""
        remaining = list(answers)

        def read() -> AlertRuleStanding:
            self._moment += timedelta(hours=1)
            answer = remaining.pop(0) if len(remaining) > 1 else remaining[0]

            if isinstance(answer, Exception):
                raise answer

            return answer

        return cast(_ReadTheRule, create_autospec(_ReadTheRule, instance=True, side_effect=read))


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


def _the_wait_allowed(published: list[IncidentEvent],
                      seconds: float) -> Assertion[Settled]:
    def assertion(_settled: Settled) -> bool:
        announced = next(
            event for event in published if isinstance(event, AwaitingRecovery)
        )
        if announced.seconds_allowed != seconds:
            raise AssertionError(
                f"Expected the wait to allow [{seconds}]s, "
                f"got [{announced.seconds_allowed}]s."
            )

        return True

    return assertion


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


def _each_look_reported(published: list[IncidentEvent],
                        *, recoveries: tuple[bool, ...]) -> Assertion[Settled]:
    def assertion(_settled: Settled) -> bool:
        checked = [event for event in published if isinstance(event, RecoveryChecked)]
        reported = tuple(event.recovered for event in checked)

        if reported != recoveries:
            raise AssertionError(
                f"Expected the looks to report {recoveries}, got {reported}."
            )

        return True

    return assertion


def _the_looks_saw_no_minute(published: list[IncidentEvent],
                             *, expected: tuple[bool, ...]) -> Assertion[Settled]:
    def assertion(_settled: Settled) -> bool:
        saw = tuple(event.saw_no_minute for event in published
                    if isinstance(event, RecoveryChecked))

        if saw != expected:
            raise AssertionError(
                f"Expected each look's having seen no minute to be {expected}, got {saw}."
            )

        return True

    return assertion


def _the_recovery_was_recorded_at(published: list[IncidentEvent],
                                  minute: str) -> Assertion[Settled]:
    """The look that confirmed carries the minute the metrics say the service
    came back at.

    Asked of that look rather than of all of them, because it is the only one
    with a minute to carry: a look that found the service still failing has
    nothing to date, and one that answers a minute anyway is answering about a
    recovery it did not see.
    """
    def assertion(_settled: Settled) -> bool:
        confirmed = [
            event
            for event in published
            if isinstance(event, RecoveryChecked) and event.recovered
        ]

        if not confirmed:
            raise AssertionError(
                f"Expected a look reporting recovery at [{minute}], and no look "
                f"reported any."
            )

        if confirmed[-1].recovered_minute != minute:
            raise AssertionError(
                f"Expected the recovery to be recorded at [{minute}], got "
                f"[{confirmed[-1].recovered_minute}]."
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


def _some_mitigation_settings() -> MitigationSettings:
    """How Mitigation behaves, as this suite sets it.

    The wait is named because the expiry tests turn on it.
    """
    return as_handed(MitigationSettings)(
        mitigation_verification_timeout_seconds=A_SHORT_WAIT_IN_SECONDS
    )


def _some_thresholds() -> AnomalyThresholds:
    """Where recovery is judged from - the defaults, stated rather than read."""
    return AnomalyThresholds(
        deviations_from_baseline=3.0,
        persistence_minutes=2,
        recovery_fraction_of_the_rise=0.8
    )


def _a_read_that_fails_once_then_answers(
    window: list[MetricBucket]
) -> _ReadTheService:
    """A metrics read that raises the first time and answers after.

    The real failure this stands for is a read that was asked and timed out.
    Raised as a class of this suite's own (`_AReadThatFailed`) so the test fails
    if the loop is narrowed to catch any class it could name.
    """
    answered = False

    def read() -> list[MetricBucket]:
        nonlocal answered

        if answered:
            return window

        answered = True
        raise _AReadThatFailed(DONT_CARE_READ_FAILURE)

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


def _a_read_that_never_answers() -> _ReadTheService:
    """A metrics read that fails every time it is asked.

    The shape of the failure, and what makes it a different case from the one
    above: a read tier under the load the polling itself creates does not
    recover between passes, so a window bought to measure recovery can run out
    with not one reading in it.
    """
    def read() -> list[MetricBucket]:
        raise _AReadThatFailed(DONT_CARE_READ_FAILURE)

    return read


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


def _a_rule_that_measured_nothing(
    evaluated_at: datetime = _AN_EVALUATION_SINCE_THE_CHANGE
) -> AlertRuleStanding:
    """The rule read, over minutes since the change, with nothing of the service in
    it - here rather than among the builders below, since the cases' parameters are
    built from it."""
    return AlertRuleStanding(
        rule=SOME_RULE,
        service_is=ServiceUnderRule.NOT_MEASURED,
        unmeasured_because=SOME_REASON_NOTHING_WAS_MEASURED,
        evaluated_at=evaluated_at,
        range_seconds=_A_MINUTE_IN_SECONDS,
        interval_seconds=_A_MINUTE_IN_SECONDS,
        keep_firing_for_seconds=0,
        pending_seconds=0
    )


# The two ways the rule can say nothing of the service: its read fails, or it was
# read and measured nothing of it. A wait can tell a person which, and judges both
# alike.
_THE_RULE_SAYS_NOTHING = pytest.mark.parametrize("nothing", [
    pytest.param(_AReadThatFailed(DONT_CARE_RULE_FAILURE), id="unreadable"),
    pytest.param(_a_rule_that_measured_nothing(), id="not-measured")
])


@pytest.mark.unit
def test_a_rule_that_stopped_firing_after_the_action_confirms_it() -> None:
    # Confirmed on the rule even where the metrics window still reads the
    # incident: whether the service is acceptable again is the rule's to say.
    Scenario() \
        .given(
            the_rule_resolved := _a_rule_reading(_a_rule_standing(
                service_is=ServiceUnderRule.NORMAL, evaluated_at=_AN_EVALUATION_SINCE_THE_CHANGE
            ))
        ) \
        .when(
            lambda: what_watching_the_service_settled(*_watched_with(
                _metrics_reading(a_still_failing_window()),
                an_action_in_force_at_once,
                read_the_rule=the_rule_resolved,
                now=a_clock_frozen_at(ACTION_TIME)
            ))
        ) \
        .then(
            all_of(
                # A rule fires; a person is paged - one word for each.
                _the_verdict_is(Verdict.CONFIRMED),
                _the_reason_mentions("the rule that fired stopped firing")
            )
        )


@pytest.mark.unit
def test_a_rule_still_firing_when_the_time_runs_out_refutes_the_action() -> None:
    # The defect this closes: a flap with no rhythm hands the metrics a clear
    # minute and they confirm on it. A rule watching long enough to see the flap
    # goes on firing, and that is what refutes.
    Scenario() \
        .given(
            the_rule_still_fires := _a_rule_reading(_a_rule_standing(
                service_is=ServiceUnderRule.NOT_NORMAL, evaluated_at=_THE_EVALUATION_AFTER_THAT
            ))
        ) \
        .when(
            lambda: what_watching_the_service_settled(*_watched_with(
                _metrics_reading(a_recovered_window()),
                an_action_in_force_at_once,
                read_the_rule=the_rule_still_fires,
                now=a_clock_that_runs_out_after_one_look(ACTION_TIME)
            ))
        ) \
        .then(all_of(
            _the_verdict_is(Verdict.REFUTED),
            _the_reason_mentions("the rule that fired was still firing"),
            _the_reason_does_not_mention("did not recover"),
            _the_reason_is("the rule that fired was still firing when the time it allows ran out")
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
            the_rule_judged_nothing_since := _a_rule_reading(_a_rule_standing(
                service_is=service_is, evaluated_at=_AN_EVALUATION_OVER_THE_ACTIONS_MINUTE
            ))
        ) \
        .when(
            lambda: what_watching_the_service_settled(*_watched_with(
                _metrics_reading(a_recovered_window()),
                an_action_in_force_at_once,
                read_the_rule=the_rule_judged_nothing_since,
                now=a_clock_that_runs_out_after_one_look(ACTION_TIME)
            ))
        ) \
        .then(all_of(
            _the_verdict_is(Verdict.ESCALATED),
            _the_reason_mentions("no evaluation of the rule that fired")
        ))


@pytest.mark.unit
def test_the_wait_is_read_off_the_rule() -> None:
    # The rule's range, plus one evaluation of its group, plus how long it keeps
    # firing, plus the metrics source's lag - two and a half minutes, one, one and
    # one - takes an action at 11:10:30 to 11:16:00, itself an evaluation, so the
    # wait runs to the next one, 390 seconds. Watched that long rather than for the
    # configured wait - still firing at 200 seconds is looked at again, and refuted
    # at 390.
    some_range_seconds = 5 * _A_MINUTE_IN_SECONDS // 2
    some_keep_firing_for_seconds = _A_MINUTE_IN_SECONDS
    some_lag_minutes = 1
    # The four terms land on 11:16:00, which is itself an evaluation, so the wait
    # runs to the one after it.
    the_terms_end_at = ACTION_TIME + timedelta(
        seconds=some_range_seconds + _A_MINUTE_IN_SECONDS + some_keep_firing_for_seconds,
        minutes=some_lag_minutes
    )
    the_wait = (the_terms_end_at + _A_MINUTE - ACTION_TIME).total_seconds()

    Scenario() \
        .given(
            published := _a_page_listening(),
            the_rule_still_fires := _a_rule_reading_in_turn(*(
                _a_rule_standing(
                    service_is=ServiceUnderRule.NOT_NORMAL,
                    evaluated_at=evaluated_at,
                    range_seconds=some_range_seconds,
                    interval_seconds=_A_MINUTE_IN_SECONDS,
                    keep_firing_for_seconds=some_keep_firing_for_seconds
                ) for evaluated_at in (_THE_EVALUATION_AFTER_THAT, _so_long_after(the_wait))
            ))
        ) \
        .when(
            lambda: what_watching_the_service_settled(*_watched_with(
                _metrics_reading(a_still_failing_window()),
                an_action_in_force_at_once,
                reporting_lag_minutes=some_lag_minutes,
                publisher=published.append,
                read_the_rule=the_rule_still_fires,
                now=a_clock_reading_at(ACTION_TIME, _A_LOOK_PAST_THE_CONFIGURED_WAIT, the_wait)
            ))
        ) \
        .then(all_of(
            _the_verdict_is(Verdict.REFUTED),
            _the_wait_allowed(published, the_wait),
            _each_look_reported(published, recoveries=(False, False))
        ))


@pytest.mark.unit
def test_the_wait_ends_at_the_rules_next_evaluation_after_it() -> None:
    # The range and one evaluation take an action at 11:10:30 to 11:13:30, and the
    # rule evaluates on whole minutes - so the wait runs to 11:14:00, 210 seconds.
    # Still firing at 200 seconds is looked at again, and refuted at 210.
    some_range_seconds = 2 * _A_MINUTE_IN_SECONDS
    # The range and one evaluation end half way through a minute, so the wait
    # runs to the whole minute after.
    the_terms_end_at = ACTION_TIME + timedelta(seconds=some_range_seconds + _A_MINUTE_IN_SECONDS)
    the_wait = (the_terms_end_at.replace(second=0) + _A_MINUTE - ACTION_TIME).total_seconds()

    Scenario() \
        .given(
            published := _a_page_listening(),
            the_rule_still_fires := _a_rule_reading_in_turn(*(
                _a_rule_standing(
                    service_is=ServiceUnderRule.NOT_NORMAL,
                    evaluated_at=evaluated_at,
                    range_seconds=some_range_seconds
                ) for evaluated_at in (_THE_EVALUATION_AFTER_THAT, _so_long_after(the_wait))
            ))
        ) \
        .when(
            lambda: what_watching_the_service_settled(*_watched_with(
                _metrics_reading(a_still_failing_window()),
                an_action_in_force_at_once,
                settings=_some_mitigation_settings(),
                publisher=published.append,
                read_the_rule=the_rule_still_fires,
                now=a_clock_reading_at(ACTION_TIME, _A_LOOK_PAST_THE_CONFIGURED_WAIT, the_wait)
            ))
        ) \
        .then(all_of(
            _the_verdict_is(Verdict.REFUTED),
            _the_wait_allowed(published, the_wait)
        ))


@pytest.mark.unit
def test_a_rule_with_no_interval_is_waited_on_without_being_carried_to_an_evaluation() -> None:
    # Nothing to carry the wait to, and no evaluation to add or to count in: the range,
    # as long as it may say what it last measured of a service gone, and as long as it
    # keeps firing, each as it is - 120 seconds, 40 and 20.
    some_range_seconds = 2 * _A_MINUTE_IN_SECONDS
    some_held_over_for_seconds = 40
    some_keep_firing_for_seconds = 20
    the_wait = some_range_seconds + some_held_over_for_seconds + some_keep_firing_for_seconds
    no_interval = 0
    # Evaluated as it is asked, which is after the look began.
    a_moment_later = 1

    Scenario() \
        .given(
            published := _a_page_listening(),
            the_rule_still_fires := _a_rule_reading(_a_rule_standing(
                service_is=ServiceUnderRule.NOT_NORMAL,
                evaluated_at=_so_long_after(the_wait + a_moment_later),
                range_seconds=some_range_seconds,
                interval_seconds=no_interval,
                keep_firing_for_seconds=some_keep_firing_for_seconds,
                held_over_for_seconds=some_held_over_for_seconds
            ))
        ) \
        .when(
            lambda: what_watching_the_service_settled(*_watched_with(
                _metrics_reading(a_still_failing_window()),
                an_action_in_force_at_once,
                settings=_some_mitigation_settings(),
                publisher=published.append,
                read_the_rule=the_rule_still_fires,
                now=a_clock_reading_at(ACTION_TIME, the_wait)
            ))
        ) \
        .then(all_of(
            _the_verdict_is(Verdict.REFUTED),
            _the_wait_allowed(published, the_wait)
        ))


@pytest.mark.unit
def test_a_rule_that_keeps_firing_part_way_to_an_evaluation_is_waited_on_to_that_one() -> None:
    # A rule stops firing only at an evaluation. Told to keep firing for a minute and
    # twenty seconds, it does for two evaluations - so a wait that counted the minute
    # and twenty seconds would end an evaluation early, and put back a fix that worked.
    some_keep_firing_for_seconds = 4 * _A_MINUTE_IN_SECONDS // 3
    the_evaluations_it_keeps_firing_through = 2
    the_wait = (_THE_RULES_DEADLINE_IN_SECONDS
                + the_evaluations_it_keeps_firing_through * _A_MINUTE_IN_SECONDS)
    an_evaluation_early = the_wait - _A_MINUTE_IN_SECONDS

    Scenario() \
        .given(
            published := _a_page_listening(),
            the_rule_still_fires := _a_rule_reading_in_turn(*(
                _a_rule_standing(
                    service_is=ServiceUnderRule.NOT_NORMAL,
                    evaluated_at=_so_long_after(at_this_look),
                    keep_firing_for_seconds=some_keep_firing_for_seconds
                ) for at_this_look in (an_evaluation_early, the_wait)
            ))
        ) \
        .when(
            lambda: what_watching_the_service_settled(*_watched_with(
                _metrics_reading(a_still_failing_window()),
                an_action_in_force_at_once,
                publisher=published.append,
                read_the_rule=the_rule_still_fires,
                now=a_clock_reading_at(ACTION_TIME, an_evaluation_early, the_wait)
            ))
        ) \
        .then(all_of(
            _the_verdict_is(Verdict.REFUTED),
            _the_wait_allowed(published, the_wait),
            _each_look_reported(published, recoveries=(False, False))
        ))


@pytest.mark.unit
@pytest.mark.parametrize(("held_over_for_seconds", "longer_than_an_evaluation_by"), [
    pytest.param(_A_MINUTE_IN_SECONDS, 0, id="for-one-evaluation"),
    pytest.param(4 * _A_MINUTE_IN_SECONDS, 3 * _A_MINUTE_IN_SECONDS, id="for-four")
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
            published := _a_page_listening(),
            the_rule_still_fires := _a_rule_reading_in_turn(*(
                _a_rule_standing(
                    service_is=ServiceUnderRule.NOT_NORMAL,
                    evaluated_at=evaluated_at,
                    held_over_for_seconds=held_over_for_seconds
                ) for evaluated_at in (_AN_EVALUATION_SINCE_THE_CHANGE, _so_long_after(the_wait))
            ))
        ) \
        .when(
            lambda: what_watching_the_service_settled(*_watched_with(
                _metrics_reading(a_still_failing_window()),
                an_action_in_force_at_once,
                publisher=published.append,
                read_the_rule=the_rule_still_fires,
                now=a_clock_reading_at(ACTION_TIME, the_wait - some_seconds_short, the_wait)
            ))
        ) \
        .then(all_of(
            _the_verdict_is(Verdict.REFUTED),
            _the_wait_allowed(published, the_wait),
            _each_look_reported(published, recoveries=(False, False))
        ))


@pytest.mark.unit
def test_a_rule_that_stops_firing_as_it_drops_the_service_confirms_the_change() -> None:
    # The change worked and took the failing series with it, and the rule went on
    # firing until it dropped the service. Judged after the one evaluation every rule is
    # given, a good change was put back.
    some_evaluations_it_is_held_over_for = 4
    held_over_for_seconds = some_evaluations_it_is_held_over_for * _A_MINUTE_IN_SECONDS
    after_one_evaluation = _THE_RULES_DEADLINE_IN_SECONDS
    once_it_is_dropped = after_one_evaluation + held_over_for_seconds - _A_MINUTE_IN_SECONDS

    Scenario() \
        .given(
            the_rule_drops_the_service := _a_rule_reading_in_turn(
                _a_rule_standing(
                    service_is=ServiceUnderRule.NOT_NORMAL,
                    evaluated_at=_THE_EVALUATION_AFTER_THAT,
                    held_over_for_seconds=held_over_for_seconds
                ),
                _a_rule_standing(
                    service_is=ServiceUnderRule.NORMAL_FOR_WANT_OF_DATA,
                    evaluated_at=_so_long_after(once_it_is_dropped),
                    held_over_for_seconds=held_over_for_seconds
                )
            )
        ) \
        .when(
            lambda: what_watching_the_service_settled(*_watched_with(
                _metrics_reading(_a_window_of_a_service_back_since_the_change()),
                an_action_in_force_at_once,
                read_the_rule=the_rule_drops_the_service,
                now=a_clock_reading_at(ACTION_TIME, after_one_evaluation, once_it_is_dropped)
            ))
        ) \
        .then(
            _the_verdict_is(Verdict.CONFIRMED)
        )


@pytest.mark.unit
def test_a_rule_whose_deadline_s_evaluation_is_not_read_yet_is_read_again() -> None:
    # Evaluated every five minutes and dropping a service gone at the second without it,
    # as a rule that does not say does. The look at the deadline lands before that
    # evaluation can be read, and reads the one before it: still firing, on a series the
    # change took away. Refuted on it, a good change was put back.
    every_five_minutes = 5 * _A_MINUTE_IN_SECONDS
    the_evaluation_before = _AN_EVALUATION_SINCE_THE_CHANGE + _A_MINUTE
    the_one_that_drops_it = the_evaluation_before + timedelta(seconds=every_five_minutes)
    the_deadline = (the_one_that_drops_it - ACTION_TIME).total_seconds()
    some_seconds_between_looks = 10

    Scenario() \
        .given(
            published := _a_page_listening(),
            the_rule_is_read_before_it_drops_the_service := _a_rule_reading_in_turn(
                *2 * [_a_rule_standing(
                    service_is=ServiceUnderRule.NOT_NORMAL,
                    evaluated_at=the_evaluation_before,
                    interval_seconds=every_five_minutes,
                    held_over_for_seconds=every_five_minutes
                )],
                _a_rule_standing(
                    service_is=ServiceUnderRule.NORMAL_FOR_WANT_OF_DATA,
                    evaluated_at=the_one_that_drops_it,
                    interval_seconds=every_five_minutes,
                    held_over_for_seconds=every_five_minutes
                )
            )
        ) \
        .when(
            lambda: what_watching_the_service_settled(*_watched_with(
                _metrics_reading(_a_window_of_a_service_back_since_the_change()),
                an_action_in_force_at_once,
                publisher=published.append,
                read_the_rule=the_rule_is_read_before_it_drops_the_service,
                now=a_clock_reading_at(ACTION_TIME, the_deadline - some_seconds_between_looks,
                                       the_deadline, the_deadline + some_seconds_between_looks)
            ))
        ) \
        .then(all_of(
            _the_verdict_is(Verdict.CONFIRMED),
            _the_wait_allowed(published, the_deadline),
            _each_look_reported(published, recoveries=(False, False, True))
        ))


@pytest.mark.unit
def test_a_rule_whose_first_evaluation_since_the_change_is_read_past_its_deadline_is_judged(
) -> None:
    # Evaluated every ten seconds, it is first evaluated over the time since the change
    # just as the deadline comes. The look at the deadline reads one from before that,
    # which is no reason to say there was none.
    some_interval_seconds = 10
    the_deadline = _A_MINUTE_IN_SECONDS + 2 * some_interval_seconds
    over_minutes_before_the_change = _A_MINUTE_IN_SECONDS - some_interval_seconds

    Scenario() \
        .given(
            published := _a_page_listening(),
            the_rule_is_read_late := _a_rule_reading_in_turn(*(
                _a_rule_standing(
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
            lambda: what_watching_the_service_settled(*_watched_with(
                _metrics_reading(a_recovered_window()),
                an_action_in_force_at_once,
                publisher=published.append,
                read_the_rule=the_rule_is_read_late,
                now=a_clock_reading_at(ACTION_TIME, the_deadline,
                                       the_deadline + some_interval_seconds)
            ))
        ) \
        .then(all_of(
            _the_verdict_is(Verdict.CONFIRMED),
            _the_wait_allowed(published, the_deadline)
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
            published := _a_page_listening(),
            the_rule_is_evaluated_no_more := _a_rule_reading(_a_rule_standing(
                service_is=ServiceUnderRule.NOT_NORMAL, evaluated_at=_AN_EVALUATION_SINCE_THE_CHANGE
            ))
        ) \
        .when(
            lambda: what_watching_the_service_settled(*_watched_with(
                _metrics_reading(a_still_failing_window()),
                an_action_in_force_at_once,
                publisher=published.append,
                read_the_rule=the_rule_is_evaluated_no_more,
                now=a_clock_reading_at(ACTION_TIME, the_deadline,
                                       the_grace_ends - some_seconds_short, the_grace_ends)
            ))
        ) \
        .then(all_of(
            _the_verdict_is(Verdict.ESCALATED),
            _the_reason_mentions("was not evaluated again by the end of the time it allows"),
            _each_look_reported(published, recoveries=(False, False, False))
        ))


@pytest.mark.unit
def test_a_rule_confirming_the_action_still_records_the_minute_the_metrics_date() -> None:
    # The rule decides the verdict, not the minute. When the service came back is
    # a fact the metrics hold, and the write-up reads it.
    the_minute_it_came_back = _the_first_calm_minute_after_the_failure(
        a_window_recovered_before_the_action()
    )

    Scenario() \
        .given(
            published := _a_page_listening(),
            the_rule_resolved := _a_rule_reading(_a_rule_standing(
                service_is=ServiceUnderRule.NORMAL, evaluated_at=_AN_EVALUATION_SINCE_THE_CHANGE
            ))
        ) \
        .when(
            lambda: what_watching_the_service_settled(*_watched_with(
                _metrics_reading(a_window_recovered_before_the_action()),
                an_action_in_force_at_once,
                publisher=published.append,
                read_the_rule=the_rule_resolved,
                now=a_clock_frozen_at(ACTION_TIME)
            ))
        ) \
        .then(all_of(
            _the_verdict_is(Verdict.CONFIRMED),
            _the_recovery_was_recorded_at(published, the_minute_it_came_back)
        ))


@pytest.mark.unit
def test_a_rule_that_could_never_be_read_reaches_no_verdict() -> None:
    # Not refuted: nothing said the rule was still firing. Refuting would put a
    # change back on a measurement nobody took.
    Scenario() \
        .given(
            nobody_can_read_the_rule := _a_rule_nobody_can_read()
        ) \
        .when(
            lambda: what_watching_the_service_settled(*_watched_with(
                _metrics_reading(a_recovered_window()),
                an_action_in_force_at_once,
                read_the_rule=nobody_can_read_the_rule,
                now=a_clock_that_runs_out_after_one_look(ACTION_TIME)
            ))
        ) \
        .then(
            all_of(
                _the_verdict_is(Verdict.ESCALATED),
                _the_reason_mentions("the rule that fired could not be read")
            )
        )


@pytest.mark.unit
def test_a_window_that_never_departed_does_not_refute_an_action_the_rule_judges() -> None:
    # The metrics get no verdict of their own on an action the rule judges. A
    # window with nothing departed in it says nothing the rule has not, and
    # refuting on it would put back a change the rule found had worked.
    Scenario() \
        .given(
            the_rule_resolved := _a_rule_reading(_a_rule_standing(
                service_is=ServiceUnderRule.NORMAL, evaluated_at=_AN_EVALUATION_SINCE_THE_CHANGE
            ))
        ) \
        .when(
            lambda: what_watching_the_service_settled(*_watched_with(
                _metrics_reading(a_window_that_never_departed()),
                an_action_in_force_at_once,
                read_the_rule=the_rule_resolved,
                now=a_clock_frozen_at(ACTION_TIME)
            ))
        ) \
        .then(
            _the_verdict_is(Verdict.CONFIRMED)
        )


@pytest.mark.unit
def test_metrics_that_cannot_be_read_do_not_keep_the_rule_from_judging() -> None:
    # On the rule's path the window is read only to date the recovery, so a
    # window that cannot be read costs that date and nothing more: the rule
    # still says whether the action held.
    Scenario() \
        .given(
            the_rule_resolved := _a_rule_reading(_a_rule_standing(
                service_is=ServiceUnderRule.NORMAL, evaluated_at=_AN_EVALUATION_SINCE_THE_CHANGE
            ))
        ) \
        .when(
            lambda: what_watching_the_service_settled(*_watched_with(
                _a_read_that_never_answers(),
                an_action_in_force_at_once,
                read_the_rule=the_rule_resolved,
                now=a_clock_that_runs_out_after_one_look(ACTION_TIME)
            ))
        ) \
        .then(
            _the_verdict_is(Verdict.CONFIRMED)
        )


@pytest.mark.unit
def test_a_rule_that_measured_the_service_normal_confirms_with_no_minute_reported() -> None:
    # The rule measured the service since the change, which is all its minutes could
    # have said.
    Scenario() \
        .given(
            published := _a_page_listening(),
            the_rule_resolved := _a_rule_reading(_a_rule_standing(
                service_is=ServiceUnderRule.NORMAL, evaluated_at=_AN_EVALUATION_SINCE_THE_CHANGE
            ))
        ) \
        .when(
            lambda: what_watching_the_service_settled(*_watched_with(
                _metrics_reading(_a_window_ending_before_the_change()),
                an_action_in_force_at_once,
                publisher=published.append,
                read_the_rule=the_rule_resolved,
                now=a_clock_that_runs_out_after_one_look(ACTION_TIME)
            ))
        ) \
        .then(all_of(
            _the_verdict_is(Verdict.CONFIRMED),
            _the_looks_saw_no_minute(published, expected=(False,))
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
    pytest.param(lambda: _metrics_reading(_a_window_ending_before_the_change()),
                 id="no-minute-since-the-change"),
    pytest.param(lambda: _a_read_that_never_answers(), id="metrics-unreadable")
])


@pytest.mark.unit
@_NO_MINUTE_IS_READ
def test_a_rule_normal_on_what_may_be_from_before_the_change_is_read_again(
    the_service_unread: Callable[[], _ReadTheService]
) -> None:
    # A rule held normal over a service gone since is as normal as one that measured
    # it. An evaluation later what it says was measured since the change, minute or none.
    Scenario() \
        .given(
            published := _a_page_listening(),
            the_rule_stays_normal := _a_rule_reading_in_turn(
                _a_rule_standing(service_is=ServiceUnderRule.NORMAL,
                                 evaluated_at=_AN_EVALUATION_SINCE_THE_CHANGE,
                                 held_over_for_seconds=_A_MINUTE_IN_SECONDS),
                _a_rule_standing(service_is=ServiceUnderRule.NORMAL,
                                 evaluated_at=_THE_EVALUATION_AFTER_THAT,
                                 held_over_for_seconds=_A_MINUTE_IN_SECONDS)
            )
        ) \
        .when(
            lambda: what_watching_the_service_settled(*_watched_with(
                the_service_unread(),
                an_action_in_force_at_once,
                publisher=published.append,
                read_the_rule=the_rule_stays_normal,
                now=a_clock_frozen_at(ACTION_TIME)
            ))
        ) \
        .then(all_of(
            _the_verdict_is(Verdict.CONFIRMED),
            _each_look_reported(published, recoveries=(False, True)),
            _the_looks_saw_no_minute(published, expected=(True, False))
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
            the_rule_is_normal := _a_rule_reading(_a_rule_standing(
                service_is=ServiceUnderRule.NORMAL,
                evaluated_at=ACTION_TIME + some_range + some_time_held_over - too_early_by,
                range_seconds=int(some_range.total_seconds()),
                held_over_for_seconds=int(some_time_held_over.total_seconds())
            ))
        ) \
        .when(
            lambda: what_watching_the_service_settled(*_watched_with(
                _metrics_reading(_a_window_ending_before_the_change()),
                an_action_in_force_at_once,
                read_the_rule=the_rule_is_normal,
                now=a_clock_that_runs_out_after_one_look(ACTION_TIME)
            ))
        ) \
        .then(all_of(
            _the_verdict_is(verdict),
            _the_reason_mentions(because)
        ))


@pytest.mark.unit
def test_a_normal_no_minute_confirmed_keeps_a_rule_firing_again_from_refuting_the_change() -> None:
    # The change may have worked and another fault come after it: with a minute read
    # while the rule was quiet, the change would have been confirmed there and then.
    Scenario() \
        .given(
            the_rule_fires_again := _a_rule_reading_in_turn(
                _a_rule_standing(service_is=ServiceUnderRule.NORMAL,
                                 evaluated_at=_AN_EVALUATION_SINCE_THE_CHANGE,
                                 held_over_for_seconds=_A_MINUTE_IN_SECONDS),
                _a_rule_standing(service_is=ServiceUnderRule.NOT_NORMAL,
                                 evaluated_at=_THE_EVALUATION_AFTER_THAT,
                                 held_over_for_seconds=_A_MINUTE_IN_SECONDS)
            )
        ) \
        .when(
            lambda: what_watching_the_service_settled(*_watched_with(
                _metrics_reading(_a_window_ending_before_the_change()),
                an_action_in_force_at_once,
                read_the_rule=the_rule_fires_again,
                now=a_clock_reading_at(ACTION_TIME,
                                       _seconds_to(_AN_EVALUATION_SINCE_THE_CHANGE),
                                       _THE_RULES_DEADLINE_IN_SECONDS)
            ))
        ) \
        .then(all_of(
            _the_verdict_is(Verdict.ESCALATED),
            _the_reason_is(
                "the rule that fired stopped firing after the change and then fired again, "
                "and no minute of the service could be read while it was quiet - so whether "
                "the change helped could not be told"
            )
        ))


@pytest.mark.unit
@pytest.mark.parametrize(("service_was", "evaluated_at"), [
    # It measured nothing then, so firing is its first measurement since the change.
    pytest.param(ServiceUnderRule.NORMAL_FOR_WANT_OF_DATA, _AN_EVALUATION_SINCE_THE_CHANGE,
                 id="for-want-of-data"),
    # A lull the change had no part in.
    pytest.param(ServiceUnderRule.NORMAL, _AN_EVALUATION_OVER_THE_ACTIONS_MINUTE,
                 id="over-minutes-from-before-the-change")
])
def test_a_normal_not_measured_since_the_change_keeps_no_firing_rule_from_refuting_it(
    service_was: ServiceUnderRule, evaluated_at: datetime
) -> None:
    Scenario() \
        .given(
            the_rule_fires_again := _a_rule_reading_in_turn(
                _a_rule_standing(service_is=service_was, evaluated_at=evaluated_at,
                                 held_over_for_seconds=_A_MINUTE_IN_SECONDS),
                _a_rule_standing(service_is=ServiceUnderRule.NOT_NORMAL,
                                 evaluated_at=_THE_EVALUATION_AFTER_THAT,
                                 held_over_for_seconds=_A_MINUTE_IN_SECONDS)
            )
        ) \
        .when(
            lambda: what_watching_the_service_settled(*_watched_with(
                _metrics_reading(_a_window_ending_before_the_change()),
                an_action_in_force_at_once,
                read_the_rule=the_rule_fires_again,
                now=a_clock_reading_at(ACTION_TIME, _seconds_to(evaluated_at),
                                       _THE_RULES_DEADLINE_IN_SECONDS)
            ))
        ) \
        .then(
            _the_verdict_is(Verdict.REFUTED)
        )


@pytest.mark.unit
def test_a_service_that_died_with_the_change_is_not_confirmed_on_what_the_rule_said_before(
) -> None:
    # The rule goes on saying normal of it for an evaluation, and then has nothing of it.
    some_seconds_in = 10

    Scenario() \
        .given(
            the_rule_drops_the_service := _a_rule_reading_in_turn(
                _a_rule_standing(service_is=ServiceUnderRule.NORMAL,
                                 evaluated_at=_AN_EVALUATION_SINCE_THE_CHANGE,
                                 held_over_for_seconds=_A_MINUTE_IN_SECONDS),
                _a_rule_that_measured_nothing(evaluated_at=_THE_EVALUATION_AFTER_THAT)
            )
        ) \
        .when(
            lambda: what_watching_the_service_settled(*_watched_with(
                _metrics_reading(_a_window_ending_before_the_change()),
                an_action_in_force_at_once,
                read_the_rule=the_rule_drops_the_service,
                now=a_clock_reading_at(ACTION_TIME, some_seconds_in, _AN_HOUR_IN_SECONDS)
            ))
        ) \
        .then(all_of(
            _the_verdict_is(Verdict.ESCALATED),
            _the_reason_mentions("measured nothing of the service")
        ))


@pytest.mark.unit
def test_a_normal_that_may_be_from_before_the_change_confirms_beside_a_minute_since() -> None:
    # Any minute since will do, not the last by the evaluation. It takes a rule already
    # quiet as the change arrived, whose word is taken whatever the service does.
    Scenario() \
        .given(
            published := _a_page_listening(),
            the_rule_is_normal := _a_rule_reading(_a_rule_standing(
                service_is=ServiceUnderRule.NORMAL,
                evaluated_at=_AN_EVALUATION_BEFORE_A_MINUTE_IS_OVER,
                held_over_for_seconds=_A_MINUTE_IN_SECONDS
            ))
        ) \
        .when(
            lambda: what_watching_the_service_settled(*_watched_with(
                _metrics_reading(a_recovered_window()),
                an_action_in_force_at_once,
                publisher=published.append,
                read_the_rule=the_rule_is_normal,
                now=a_clock_that_runs_out_after_one_look(ACTION_TIME)
            ))
        ) \
        .then(all_of(
            _the_verdict_is(Verdict.CONFIRMED),
            _each_look_reported(published, recoveries=(True,))
        ))


@pytest.mark.unit
@_NO_MINUTE_IS_READ
def test_a_rule_gone_quiet_over_a_service_that_reports_nothing_reaches_no_verdict(
    the_service_unread: Callable[[], _ReadTheService]
) -> None:
    # A rule quiet for want of data is as quiet over a service that stopped
    # reporting as over one that came back. Confirmed, the change that stopped it
    # reporting would stand as what fixed it; refuted, one that worked is put back.
    Scenario() \
        .given(
            published := _a_page_listening(),
            the_rule_resolved := _a_rule_reading(_a_rule_standing(
                service_is=ServiceUnderRule.NORMAL_FOR_WANT_OF_DATA,
                evaluated_at=_AN_EVALUATION_SINCE_THE_CHANGE
            ))
        ) \
        .when(
            lambda: what_watching_the_service_settled(*_watched_with(
                the_service_unread(),
                an_action_in_force_at_once,
                publisher=published.append,
                read_the_rule=the_rule_resolved,
                now=a_clock_that_runs_out_after_one_look(ACTION_TIME)
            ))
        ) \
        .then(all_of(
            _the_verdict_is(Verdict.ESCALATED),
            _the_reason_mentions("no minute of the service could be read since the change"),
            _each_look_reported(published, recoveries=(False,)),
            _the_looks_saw_no_minute(published, expected=(True,))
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
            the_rule_found_no_data := _a_rule_reading(_a_rule_standing(
                service_is=ServiceUnderRule.NORMAL_FOR_WANT_OF_DATA,
                evaluated_at=_when_the_first_whole_minute_is_reported(reporting_lag_minutes)
            ))
        ) \
        .when(
            lambda: what_watching_the_service_settled(*_watched_with(
                _metrics_reading(a_recovered_window()),
                an_action_in_force_at_once,
                reporting_lag_minutes=reporting_lag_minutes,
                read_the_rule=the_rule_found_no_data,
                now=a_clock_that_runs_out_after_one_look(ACTION_TIME)
            ))
        ) \
        .then(
            _the_verdict_is(Verdict.CONFIRMED)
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
            published := _a_page_listening(),
            the_rule_found_no_data := _a_rule_reading(_a_rule_standing(
                service_is=ServiceUnderRule.NORMAL_FOR_WANT_OF_DATA,
                evaluated_at=(_when_the_first_whole_minute_is_reported(reporting_lag_minutes)
                              - timedelta(seconds=1))
            ))
        ) \
        .when(
            lambda: what_watching_the_service_settled(*_watched_with(
                _metrics_reading(a_still_failing_window()),
                an_action_in_force_at_once,
                reporting_lag_minutes=reporting_lag_minutes,
                publisher=published.append,
                read_the_rule=the_rule_found_no_data,
                now=a_clock_that_runs_out_after_one_look(ACTION_TIME)
            ))
        ) \
        .then(all_of(
            _the_verdict_is(Verdict.ESCALATED),
            _the_reason_is(_FOUND_NO_DATA_TO_THE_END),
            _each_look_reported(published, recoveries=(False,))
        ))


@pytest.mark.unit
@pytest.mark.parametrize(("minutes_it_reported", "range_seconds", "found_no_data_at"), [
    pytest.param(1, _A_MINUTE_IN_SECONDS, _AN_EVALUATION_SINCE_THE_CHANGE + _A_MINUTE,
                 id="long-before-the-minute-the-rule-looked-at"),
    pytest.param(2, 5 * _A_MINUTE_IN_SECONDS, _AN_EVALUATION_SINCE_THE_CHANGE + 4 * _A_MINUTE,
                 id="within-the-range-the-rule-declares")
])
def test_a_rule_that_found_no_data_confirms_nothing_over_a_service_that_stopped_reporting(
    minutes_it_reported: int, range_seconds: int, found_no_data_at: datetime
) -> None:
    # The change did nothing, and the service went for good a minute or two later. What it
    # reported before that says nothing of when the rule found no data.
    Scenario() \
        .given(
            the_service_goes := _metrics_reading(a_window_of(
                [CALM_RATE] * CALM_MINUTES
                + [FAILING_RATE] * (FAILING_MINUTES + minutes_it_reported)
            )),
            the_rule_found_no_data := _a_rule_reading(_a_rule_standing(
                service_is=ServiceUnderRule.NORMAL_FOR_WANT_OF_DATA,
                evaluated_at=found_no_data_at,
                range_seconds=range_seconds
            ))
        ) \
        .when(
            lambda: what_watching_the_service_settled(*_watched_with(
                the_service_goes,
                an_action_in_force_at_once,
                read_the_rule=the_rule_found_no_data,
                now=a_clock_that_runs_out_after_one_look(ACTION_TIME)
            ))
        ) \
        .then(all_of(
            _the_verdict_is(Verdict.ESCALATED),
            _the_reason_is(_FOUND_NO_DATA_TO_THE_END)
        ))


@pytest.mark.unit
def test_no_data_beside_a_minute_not_over_keeps_a_rule_firing_again_from_refuting_the_change(
) -> None:
    # The change may have taken away what the rule counts, and another fault come before
    # the rule was next evaluated.
    Scenario() \
        .given(
            the_rule_fires_again := _a_rule_reading_in_turn(
                _a_rule_standing(service_is=ServiceUnderRule.NORMAL_FOR_WANT_OF_DATA,
                                 evaluated_at=_AN_EVALUATION_BEFORE_A_MINUTE_IS_OVER),
                _a_rule_standing(service_is=ServiceUnderRule.NOT_NORMAL,
                                 evaluated_at=_AN_EVALUATION_BEFORE_A_MINUTE_IS_OVER + _A_MINUTE)
            )
        ) \
        .when(
            lambda: what_watching_the_service_settled(*_watched_with(
                _metrics_reading(a_still_failing_window()),
                an_action_in_force_at_once,
                read_the_rule=the_rule_fires_again,
                now=a_clock_reading_at(
                    ACTION_TIME,
                    _seconds_to(_AN_EVALUATION_BEFORE_A_MINUTE_IS_OVER),
                    _seconds_to(_AN_EVALUATION_BEFORE_A_MINUTE_IS_OVER + _A_MINUTE)
                )
            ))
        ) \
        .then(all_of(
            _the_verdict_is(Verdict.ESCALATED),
            _the_reason_is(_FIRED_AGAIN_AFTER_FINDING_NO_DATA)
        ))


@pytest.mark.unit
def test_no_data_over_minutes_from_before_the_change_keeps_no_firing_rule_from_refuting_it(
) -> None:
    # A lull the change had no part in, whatever minute was read since.
    Scenario() \
        .given(
            the_rule_fires_again := _a_rule_reading_in_turn(
                _a_rule_standing(service_is=ServiceUnderRule.NORMAL_FOR_WANT_OF_DATA,
                                 evaluated_at=_AN_EVALUATION_OVER_THE_ACTIONS_MINUTE),
                _a_rule_standing(service_is=ServiceUnderRule.NOT_NORMAL,
                                 evaluated_at=_THE_EVALUATION_AFTER_THAT)
            )
        ) \
        .when(
            lambda: what_watching_the_service_settled(*_watched_with(
                _metrics_reading(a_still_failing_window()),
                an_action_in_force_at_once,
                read_the_rule=the_rule_fires_again,
                now=a_clock_reading_at(ACTION_TIME,
                                       _seconds_to(_AN_EVALUATION_OVER_THE_ACTIONS_MINUTE),
                                       _THE_RULES_DEADLINE_IN_SECONDS)
            ))
        ) \
        .then(
            _the_verdict_is(Verdict.REFUTED)
        )


@pytest.mark.unit
def test_a_rule_quiet_both_ways_and_firing_again_is_not_said_to_have_had_no_minute_read() -> None:
    # Normal with no minute read, and then no data beside a minute not reported yet.
    some_reporting_lag_minutes = 1
    normal_at = ACTION_TIME + _A_MINUTE
    found_no_data_at = normal_at + _A_MINUTE
    the_deadline = found_no_data_at + 2 * _A_MINUTE

    Scenario() \
        .given(
            its_minute_comes_late := _the_service_read_in_turn(
                _a_window_ending_before_the_change(), a_still_failing_window()
            ),
            the_rule_fires_again := _a_rule_reading_in_turn(
                _a_rule_standing(service_is=ServiceUnderRule.NORMAL,
                                 evaluated_at=normal_at,
                                 held_over_for_seconds=_A_MINUTE_IN_SECONDS),
                _a_rule_standing(service_is=ServiceUnderRule.NORMAL_FOR_WANT_OF_DATA,
                                 evaluated_at=found_no_data_at,
                                 held_over_for_seconds=_A_MINUTE_IN_SECONDS),
                _a_rule_standing(service_is=ServiceUnderRule.NOT_NORMAL,
                                 evaluated_at=the_deadline,
                                 held_over_for_seconds=_A_MINUTE_IN_SECONDS)
            )
        ) \
        .when(
            lambda: what_watching_the_service_settled(*_watched_with(
                its_minute_comes_late,
                an_action_in_force_at_once,
                reporting_lag_minutes=some_reporting_lag_minutes,
                read_the_rule=the_rule_fires_again,
                now=a_clock_reading_at(ACTION_TIME, _seconds_to(normal_at),
                                       _seconds_to(found_no_data_at), _seconds_to(the_deadline))
            ))
        ) \
        .then(all_of(
            _the_verdict_is(Verdict.ESCALATED),
            _the_reason_is(_FIRED_AGAIN_AFTER_FINDING_NO_DATA)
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
    some_time_held_over = 2 * _A_MINUTE
    fired_again_at = _AN_EVALUATION_BEFORE_A_MINUTE_IS_OVER + _A_MINUTE
    the_deadline = _seconds_to(fired_again_at + _A_MINUTE)

    Scenario() \
        .given(
            the_rule_is_evaluated_no_more := _a_rule_reading_in_turn(*(
                _a_rule_standing(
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
            lambda: what_watching_the_service_settled(*_watched_with(
                _metrics_reading(the_service()),
                an_action_in_force_at_once,
                read_the_rule=the_rule_is_evaluated_no_more,
                now=a_clock_reading_at(ACTION_TIME,
                                       _seconds_to(_AN_EVALUATION_BEFORE_A_MINUTE_IS_OVER),
                                       the_deadline, the_deadline + A_SHORT_WAIT_IN_SECONDS)
            ))
        ) \
        .then(all_of(
            _the_verdict_is(Verdict.ESCALATED),
            _the_reason_mentions("was not evaluated again by the end of the time it allows")
        ))


@pytest.mark.unit
def test_a_rule_gone_quiet_confirms_at_the_look_that_finds_the_service_reporting() -> None:
    # A rule with no data for the service says nothing of when the next minute of it
    # is published, so a look with none is one more to wait for.
    Scenario() \
        .given(
            published := _a_page_listening(),
            its_minute_comes_late := _the_service_read_in_turn(
                _a_window_ending_before_the_change(), a_recovered_window()
            ),
            the_rule_resolved := _a_rule_reading(_a_rule_standing(
                service_is=ServiceUnderRule.NORMAL_FOR_WANT_OF_DATA,
                evaluated_at=_AN_EVALUATION_SINCE_THE_CHANGE
            ))
        ) \
        .when(
            lambda: what_watching_the_service_settled(*_watched_with(
                its_minute_comes_late,
                an_action_in_force_at_once,
                publisher=published.append,
                read_the_rule=the_rule_resolved,
                now=a_clock_frozen_at(ACTION_TIME)
            ))
        ) \
        .then(all_of(
            _the_verdict_is(Verdict.CONFIRMED),
            _each_look_reported(published, recoveries=(False, True)),
            _the_looks_saw_no_minute(published, expected=(True, False))
        ))


@pytest.mark.unit
def test_a_service_first_seen_reporting_just_past_the_rules_deadline_still_confirms() -> None:
    # The look owed at the deadline is owed until it lands, as a failed read's is.
    some_seconds_in = 10
    the_deadline = _THE_RULES_DEADLINE_IN_SECONDS

    Scenario() \
        .given(
            its_minute_comes_late := _the_service_read_in_turn(
                _a_window_ending_before_the_change(), _a_window_ending_before_the_change(),
                a_recovered_window()
            ),
            the_rule_resolved := _a_rule_reading(_a_rule_standing(
                service_is=ServiceUnderRule.NORMAL_FOR_WANT_OF_DATA,
                evaluated_at=_AN_EVALUATION_SINCE_THE_CHANGE
            ))
        ) \
        .when(
            lambda: what_watching_the_service_settled(*_watched_with(
                its_minute_comes_late,
                an_action_in_force_at_once,
                settings=_some_mitigation_settings(),
                read_the_rule=the_rule_resolved,
                now=a_clock_reading_at(ACTION_TIME, some_seconds_in, the_deadline,
                                       the_deadline + some_seconds_in)
            ))
        ) \
        .then(
            _the_verdict_is(Verdict.CONFIRMED)
        )


@pytest.mark.unit
def test_a_minute_read_at_an_earlier_look_is_the_service_reporting_all_the_same() -> None:
    # It was reported since the change, whichever look read it - so metrics that
    # cannot be read once the rule stops cost the recovery its date and no more.
    some_seconds_between_looks = 10

    Scenario() \
        .given(
            its_metrics_go_quiet := _the_service_read_in_turn(
                a_still_failing_window(), _AReadThatFailed(DONT_CARE_READ_FAILURE)
            ),
            the_rule_stops_firing := _a_rule_reading_in_turn(
                _a_rule_standing(
                    service_is=ServiceUnderRule.NOT_NORMAL,
                    evaluated_at=_AN_EVALUATION_SINCE_THE_CHANGE
                ),
                _a_rule_standing(service_is=ServiceUnderRule.NORMAL_FOR_WANT_OF_DATA,
                                 evaluated_at=_THE_EVALUATION_AFTER_THAT)
            )
        ) \
        .when(
            lambda: what_watching_the_service_settled(*_watched_with(
                its_metrics_go_quiet,
                an_action_in_force_at_once,
                read_the_rule=the_rule_stops_firing,
                now=a_clock_reading_at(ACTION_TIME, some_seconds_between_looks,
                                       2 * some_seconds_between_looks, _AN_HOUR_IN_SECONDS)
            ))
        ) \
        .then(
            _the_verdict_is(Verdict.CONFIRMED)
        )


@pytest.mark.unit
def test_a_rule_still_firing_refutes_though_the_service_reported_no_minute() -> None:
    # Firing is a measurement of the service whatever its metrics say.
    Scenario() \
        .given(
            the_rule_still_fires := _a_rule_reading(_a_rule_standing(
                service_is=ServiceUnderRule.NOT_NORMAL, evaluated_at=_THE_EVALUATION_AFTER_THAT
            ))
        ) \
        .when(
            lambda: what_watching_the_service_settled(*_watched_with(
                _metrics_reading(_a_window_ending_before_the_change()),
                an_action_in_force_at_once,
                read_the_rule=the_rule_still_fires,
                now=a_clock_that_runs_out_after_one_look(ACTION_TIME)
            ))
        ) \
        .then(
            _the_verdict_is(Verdict.REFUTED)
        )


@pytest.mark.unit
def test_a_rule_still_firing_is_read_again_until_it_stops() -> None:
    # Polled, not read once: a rule firing inside its deadline is asked again,
    # and the evaluation that reads it normal confirms.
    Scenario() \
        .given(
            published := _a_page_listening(),
            the_rule_stops_firing := _a_rule_reading_in_turn(
                _a_rule_standing(
                    service_is=ServiceUnderRule.NOT_NORMAL,
                    evaluated_at=_AN_EVALUATION_SINCE_THE_CHANGE
                ),
                _a_rule_standing(service_is=ServiceUnderRule.NORMAL,
                                 evaluated_at=_THE_EVALUATION_AFTER_THAT)
            )
        ) \
        .when(
            lambda: what_watching_the_service_settled(*_watched_with(
                _metrics_reading(a_still_failing_window()),
                an_action_in_force_at_once,
                publisher=published.append,
                read_the_rule=the_rule_stops_firing,
                now=a_clock_reading_at(ACTION_TIME, _A_MINUTE_IN_SECONDS,
                                       2 * _A_MINUTE_IN_SECONDS)
            ))
        ) \
        .then(all_of(
            _the_verdict_is(Verdict.CONFIRMED),
            _each_look_reported(published, recoveries=(False, True))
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
            published := _a_page_listening(),
            the_rule_stops_firing := _a_rule_reading_in_turn(
                _a_rule_standing(
                    service_is=service_is, evaluated_at=_AN_EVALUATION_OVER_THE_ACTIONS_MINUTE
                ),
                _a_rule_standing(
                    service_is=ServiceUnderRule.NORMAL, evaluated_at=_AN_EVALUATION_SINCE_THE_CHANGE
                )
            )
        ) \
        .when(
            lambda: what_watching_the_service_settled(*_watched_with(
                _metrics_reading(a_still_failing_window()),
                an_action_in_force_at_once,
                publisher=published.append,
                read_the_rule=the_rule_stops_firing,
                now=a_clock_reading_at(ACTION_TIME, _A_MINUTE_IN_SECONDS,
                                       2 * _A_MINUTE_IN_SECONDS)
            ))
        ) \
        .then(
            _the_looks_saw_no_minute(published, expected=(True, False))
        )


@pytest.mark.unit
def test_an_evaluation_whose_range_begins_as_the_change_arrived_confirms_it() -> None:
    # The boundary: a range that starts at the very instant the change was in
    # force covers no minute before it.
    some_range_seconds = 60

    Scenario() \
        .given(
            the_rule_resolved := _a_rule_reading(_a_rule_standing(
                service_is=ServiceUnderRule.NORMAL,
                evaluated_at=ACTION_TIME + timedelta(seconds=some_range_seconds),
                range_seconds=some_range_seconds
            ))
        ) \
        .when(
            lambda: what_watching_the_service_settled(*_watched_with(
                _metrics_reading(a_still_failing_window()),
                an_action_in_force_at_once,
                read_the_rule=the_rule_resolved,
                now=a_clock_frozen_at(ACTION_TIME)
            ))
        ) \
        .then(
            _the_verdict_is(Verdict.CONFIRMED)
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
    just_after_a_minute = _THE_ACTIONS_MINUTE + a_tenth_of_a_second
    some_range_seconds = 2 * _A_MINUTE_IN_SECONDS
    # The evaluation whose range began a tenth of a second too early, and the
    # first whose whole range followed the change - one interval later.
    the_evaluation_that_just_misses_it = _THE_ACTIONS_MINUTE + timedelta(seconds=some_range_seconds)
    the_first_evaluation_of_it = the_evaluation_that_just_misses_it + _A_MINUTE
    # The first look lands two tenths after the range and one interval have
    # passed since the change - the moment a wait ending there would have
    # ended; two tenths is not a relation, only "just after".
    a_look_just_after_the_old_deadline = (
        some_range_seconds + _A_MINUTE_IN_SECONDS + 2 * a_tenth_of_a_second.total_seconds()
    )

    Scenario() \
        .given(
            the_rule_judges_it_late := _a_rule_reading_in_turn(
                _a_rule_standing(
                    service_is=ServiceUnderRule.NOT_NORMAL,
                    evaluated_at=the_evaluation_that_just_misses_it,
                    range_seconds=some_range_seconds
                ),
                _a_rule_standing(
                    service_is=ServiceUnderRule.NORMAL,
                    evaluated_at=the_first_evaluation_of_it,
                    range_seconds=some_range_seconds
                )
            )
        ) \
        .when(
            lambda: what_watching_the_service_settled(*_watched_with(
                _metrics_reading(a_still_failing_window()),
                an_action_in_force_at_once,
                settings=_some_mitigation_settings(),
                read_the_rule=the_rule_judges_it_late,
                now=a_clock_reading_at(just_after_a_minute, a_look_just_after_the_old_deadline,
                                       _A_LOOK_PAST_THE_CONFIGURED_WAIT)
            ))
        ) \
        .then(
            _the_verdict_is(Verdict.CONFIRMED)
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
            the_rule_answers_late := _a_rule_reading_in_turn(
                nothing,
                _a_rule_standing(service_is=ServiceUnderRule.NORMAL,
                                 evaluated_at=_AN_EVALUATION_SINCE_THE_CHANGE)
            )
        ) \
        .when(
            lambda: what_watching_the_service_settled(*_watched_with(
                _metrics_reading(a_still_failing_window()),
                an_action_in_force_at_once,
                read_the_rule=the_rule_answers_late,
                now=a_clock_reading_at(
                    ACTION_TIME, some_seconds_between_looks, 2 * some_seconds_between_looks
                )
            ))
        ) \
        .then(
            _the_verdict_is(Verdict.CONFIRMED)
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
            the_rule_stops_after_a_failed_read := _a_rule_reading_in_turn(
                _a_rule_standing(service_is=ServiceUnderRule.NOT_NORMAL,
                                 evaluated_at=_AN_EVALUATION_SINCE_THE_CHANGE),
                nothing,
                _a_rule_standing(service_is=ServiceUnderRule.NORMAL,
                                 evaluated_at=_THE_EVALUATION_AFTER_THAT)
            )
        ) \
        .when(
            lambda: what_watching_the_service_settled(*_watched_with(
                _metrics_reading(a_still_failing_window()),
                an_action_in_force_at_once,
                settings=_some_mitigation_settings(),
                read_the_rule=the_rule_stops_after_a_failed_read,
                now=a_clock_reading_at(ACTION_TIME, some_seconds_in, the_deadline,
                                       the_deadline + some_seconds_in)
            ))
        ) \
        .then(
            _the_verdict_is(Verdict.CONFIRMED)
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
            the_rule_goes_quiet_firing := _a_rule_reading_in_turn(
                _a_rule_standing(service_is=ServiceUnderRule.NOT_NORMAL,
                                 evaluated_at=_AN_EVALUATION_SINCE_THE_CHANGE),
                _AReadThatFailed(DONT_CARE_RULE_FAILURE)
            )
        ) \
        .when(
            lambda: what_watching_the_service_settled(*_watched_with(
                _metrics_reading(a_still_failing_window()),
                an_action_in_force_at_once,
                read_the_rule=the_rule_goes_quiet_firing,
                now=a_clock_reading_at(ACTION_TIME, some_seconds_in, _AN_HOUR_IN_SECONDS)
            ))
        ) \
        .then(all_of(
            _the_verdict_is(Verdict.ESCALATED),
            _the_reason_mentions("could not be read once the time it allows had run out")
        ))


@pytest.mark.unit
def test_a_rule_unreadable_at_its_deadline_and_never_read_since_the_change_escalates() -> None:
    # Unlike a rule read firing since the change: the last thing it said was
    # about minutes from before it, so it never said the change had not helped.
    some_seconds_in = 10

    Scenario() \
        .given(
            the_rule_goes_quiet_unjudged := _a_rule_reading_in_turn(
                _a_rule_standing(
                    service_is=ServiceUnderRule.NOT_NORMAL,
                    evaluated_at=_AN_EVALUATION_OVER_THE_ACTIONS_MINUTE
                ),
                _AReadThatFailed(DONT_CARE_RULE_FAILURE)
            )
        ) \
        .when(
            lambda: what_watching_the_service_settled(*_watched_with(
                _metrics_reading(a_still_failing_window()),
                an_action_in_force_at_once,
                read_the_rule=the_rule_goes_quiet_unjudged,
                now=a_clock_reading_at(ACTION_TIME, some_seconds_in, _AN_HOUR_IN_SECONDS)
            ))
        ) \
        .then(all_of(
            _the_verdict_is(Verdict.ESCALATED),
            _the_reason_mentions("no evaluation of the rule that fired")
        ))


@pytest.mark.unit
def test_a_rule_read_answering_after_the_deadline_it_was_asked_before_is_read_again() -> None:
    # The rule's path has the levels' defect: its evaluation is the rule as it
    # stood when it was asked, so a read asked in time is a look the wait was
    # owed however late it answers.
    Scenario() \
        .given(
            the_reads := _ReadsThatTakeAnHour(ACTION_TIME),
            the_rule_answers_slowly := the_reads.reading_the_rule(
                _a_rule_standing(
                    service_is=ServiceUnderRule.NOT_NORMAL,
                    evaluated_at=_AN_EVALUATION_SINCE_THE_CHANGE
                ),
                _a_rule_standing(service_is=ServiceUnderRule.NORMAL,
                                 evaluated_at=_THE_EVALUATION_AFTER_THAT)
            )
        ) \
        .when(
            lambda: what_watching_the_service_settled(*_watched_with(
                _metrics_reading(a_still_failing_window()),
                an_action_in_force_at_once,
                read_the_rule=the_rule_answers_slowly,
                now=the_reads.now
            ))
        ) \
        .then(
            _the_verdict_is(Verdict.CONFIRMED)
        )


@pytest.mark.unit
def test_a_rule_read_failing_after_the_deadline_it_was_asked_before_is_not_the_last_look() -> None:
    Scenario() \
        .given(
            the_reads := _ReadsThatTakeAnHour(ACTION_TIME),
            the_rule_fails_slowly := the_reads.reading_the_rule(
                _AReadThatFailed(DONT_CARE_RULE_FAILURE),
                _a_rule_standing(service_is=ServiceUnderRule.NORMAL,
                                 evaluated_at=_AN_EVALUATION_SINCE_THE_CHANGE)
            )
        ) \
        .when(
            lambda: what_watching_the_service_settled(*_watched_with(
                _metrics_reading(a_still_failing_window()),
                an_action_in_force_at_once,
                read_the_rule=the_rule_fails_slowly,
                now=the_reads.now
            ))
        ) \
        .then(
            _the_verdict_is(Verdict.CONFIRMED)
        )


@pytest.mark.unit
def test_a_rule_that_cannot_be_read_is_said_to_have_gone_unanswered() -> None:
    Scenario() \
        .given(
            published := _a_page_listening(),
            nobody_can_read_the_rule := _a_rule_nobody_can_read()
        ) \
        .when(
            lambda: what_watching_the_service_settled(*_watched_with(
                _metrics_reading(a_recovered_window()),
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
            published := _a_page_listening(),
            the_rule_measured_nothing := _a_rule_reading(_a_rule_that_measured_nothing())
        ) \
        .when(
            lambda: what_watching_the_service_settled(*_watched_with(
                _metrics_reading(a_recovered_window()),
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
            _each_look_reported(published, recoveries=())
        ))


@pytest.mark.unit
@pytest.mark.parametrize("answers", [
    pytest.param((_a_rule_that_measured_nothing(),), id="at-every-look"),
    pytest.param((_a_rule_that_measured_nothing(), _AReadThatFailed(DONT_CARE_RULE_FAILURE)),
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
            the_rule_tells_nothing := _a_rule_reading_in_turn(*answers)
        ) \
        .when(
            lambda: what_watching_the_service_settled(*_watched_with(
                _metrics_reading(a_recovered_window()),
                an_action_in_force_at_once,
                read_the_rule=the_rule_tells_nothing,
                now=a_clock_reading_at(ACTION_TIME, some_seconds_in, _AN_HOUR_IN_SECONDS)
            ))
        ) \
        .then(all_of(
            _the_verdict_is(Verdict.ESCALATED),
            _the_reason_mentions("measured nothing of the service since the change")
        ))


@pytest.mark.unit
@pytest.mark.parametrize("then", [
    pytest.param((_a_rule_that_measured_nothing(),), id="until-the-end"),
    pytest.param((_a_rule_that_measured_nothing(), _AReadThatFailed(DONT_CARE_RULE_FAILURE)),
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
            the_rule_fired_and_then_found_nothing := _a_rule_reading_in_turn(
                _a_rule_standing(
                    service_is=ServiceUnderRule.NOT_NORMAL,
                    evaluated_at=_AN_EVALUATION_OVER_THE_ACTIONS_MINUTE
                ),
                *then
            )
        ) \
        .when(
            lambda: what_watching_the_service_settled(*_watched_with(
                _metrics_reading(a_still_failing_window()),
                an_action_in_force_at_once,
                read_the_rule=the_rule_fired_and_then_found_nothing,
                now=a_clock_reading_at(ACTION_TIME, some_seconds_in, *(
                    2 * some_seconds_in for _ in then[1:]
                ), _AN_HOUR_IN_SECONDS)
            ))
        ) \
        .then(all_of(
            _the_verdict_is(Verdict.ESCALATED),
            _the_reason_mentions("measured nothing of the service since the change")
        ))


@pytest.mark.unit
@pytest.mark.parametrize(("since", "said"), [
    pytest.param((_a_rule_that_measured_nothing(),),
                 "measured nothing of the service once the time it allows had run out",
                 id="not-measured"),
    pytest.param((_a_rule_that_measured_nothing(), _AReadThatFailed(DONT_CARE_RULE_FAILURE)),
                 "could not be read once the time it allows had run out",
                 id="not-measured-before-it-and-not-read-since")
])
def test_a_rule_that_told_nothing_since_its_deadline_says_whether_it_was_read_then(
    since: tuple[AlertRuleStanding | Exception, ...], said: str
) -> None:
    some_seconds_in = 10

    Scenario() \
        .given(
            the_rule_goes_quiet_firing := _a_rule_reading_in_turn(
                _a_rule_standing(service_is=ServiceUnderRule.NOT_NORMAL,
                                 evaluated_at=_AN_EVALUATION_SINCE_THE_CHANGE),
                *since
            )
        ) \
        .when(
            lambda: what_watching_the_service_settled(*_watched_with(
                _metrics_reading(a_still_failing_window()),
                an_action_in_force_at_once,
                read_the_rule=the_rule_goes_quiet_firing,
                now=a_clock_reading_at(ACTION_TIME, some_seconds_in, *(
                    2 * some_seconds_in for _ in since[1:]
                ), _AN_HOUR_IN_SECONDS)
            ))
        ) \
        .then(all_of(
            _the_verdict_is(Verdict.ESCALATED),
            _the_reason_mentions(said)
        ))


@pytest.mark.unit
def test_a_rule_not_evaluated_since_it_was_changed_reaches_no_verdict() -> None:
    # Its platform dates it at the first instant there is, before which no range can
    # be looked back over.
    the_first_instant_there_is = datetime.min.replace(tzinfo=UTC)

    Scenario() \
        .given(
            the_rule_was_never_evaluated := _a_rule_reading(
                _a_rule_that_measured_nothing(evaluated_at=the_first_instant_there_is)
            )
        ) \
        .when(
            lambda: what_watching_the_service_settled(*_watched_with(
                _metrics_reading(a_recovered_window()),
                an_action_in_force_at_once,
                read_the_rule=the_rule_was_never_evaluated,
                now=a_clock_that_runs_out_after_one_look(ACTION_TIME)
            ))
        ) \
        .then(
            _the_verdict_is(Verdict.ESCALATED)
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
    a_look_since_the_deadline = _seconds_to(_THE_EVALUATION_AFTER_THAT + _A_MINUTE)

    Scenario() \
        .given(
            the_service_goes := _metrics_reading(
                _a_window_of_a_service_gone(after_minutes=minutes_since_the_change)
            ),
            its_last_read_fails := _a_rule_reading_in_turn(
                the_rule_went_quiet(), _AReadThatFailed(DONT_CARE_RULE_FAILURE)
            )
        ) \
        .when(
            lambda: what_watching_the_service_settled(*_watched_with(
                the_service_goes,
                an_action_in_force_at_once,
                read_the_rule=its_last_read_fails,
                now=a_clock_reading_at(ACTION_TIME, a_look_since_the_deadline,
                                       a_look_since_the_deadline + A_SHORT_WAIT_IN_SECONDS)
            ))
        ) \
        .then(all_of(
            _the_verdict_is(Verdict.ESCALATED),
            _the_reason_is(said),
            one_record_was_logged(caplog, THE_WATCHING, logging.WARNING,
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
            its_last_read_fails := _a_rule_reading_in_turn(
                _a_rule_standing(service_is=ServiceUnderRule.NOT_NORMAL,
                                 evaluated_at=_AN_EVALUATION_SINCE_THE_CHANGE),
                _a_rule_that_measured_nothing(),
                _a_rule_finding_no_data_at_its_deadline(),
                _AReadThatFailed(DONT_CARE_RULE_FAILURE)
            )
        ) \
        .when(
            lambda: what_watching_the_service_settled(*_watched_with(
                _metrics_reading(_a_window_ending_before_the_change()),
                an_action_in_force_at_once,
                read_the_rule=its_last_read_fails,
                now=a_clock_reading_at(ACTION_TIME, _seconds_to(_AN_EVALUATION_SINCE_THE_CHANGE),
                                       the_deadline, the_deadline + some_seconds_past,
                                       the_deadline + A_SHORT_WAIT_IN_SECONDS)
            ))
        ) \
        .then(all_of(
            _the_verdict_is(Verdict.ESCALATED),
            _the_reason_is(_NO_MINUTE_READ_WHILE_QUIET),
            one_record_was_logged(caplog, THE_WATCHING, logging.WARNING,
                                  "nothing was measured after the deadline",
                                  values={"missing": "metrics"})
        ))


@pytest.mark.unit
@pytest.mark.parametrize(("the_service", "answered", "read_at"), [
    pytest.param(lambda: _metrics_reading(_a_window_ending_before_the_change()),
                 lambda: _a_rule_standing(service_is=ServiceUnderRule.NORMAL_FOR_WANT_OF_DATA,
                                          evaluated_at=_AN_EVALUATION_SINCE_THE_CHANGE),
                 _AN_EVALUATION_SINCE_THE_CHANGE, id="last-answered-before-its-deadline"),
    pytest.param(lambda: _the_service_read_in_turn(
                     _a_window_ending_before_the_change(),
                     _a_window_of_a_service_back_since_the_change()),
                 lambda: _a_rule_finding_no_data_at_its_deadline(),
                 _THE_EVALUATION_AFTER_THAT, id="the-minute-it-owed-was-read-at-the-last-look"),
    pytest.param(lambda: _the_service_read_in_turn(
                     _a_window_ending_before_the_change(),
                     _a_window_of_a_service_back_since_the_change()),
                 lambda: _a_rule_standing(service_is=ServiceUnderRule.NORMAL_FOR_WANT_OF_DATA,
                                          evaluated_at=_AN_EVALUATION_SINCE_THE_CHANGE),
                 _THE_EVALUATION_AFTER_THAT,
                 id="that-minute-was-read-and-the-rule-is-evaluated-no-more"),
    pytest.param(lambda: _the_service_read_in_turn(
                     _a_window_whose_last_minute_fails_more_than_the_incident(),
                     _AReadThatFailed(DONT_CARE_READ_FAILURE)),
                 lambda: _a_rule_standing(service_is=ServiceUnderRule.NOT_NORMAL,
                                          evaluated_at=_THE_EVALUATION_AFTER_THAT),
                 _THE_EVALUATION_AFTER_THAT,
                 id="still-firing-by-the-evaluation-it-waits-for-as-more-requests-fail")
])
def test_a_rule_whose_last_read_failed_is_said_unread_where_its_last_answer_settles_nothing(
    caplog: pytest.LogCaptureFixture,
    the_service: Callable[[], _ReadTheService], answered: Callable[[], AlertRuleStanding],
    read_at: datetime
) -> None:
    Scenario() \
        .given(
            its_last_read_fails := _a_rule_reading_in_turn(
                answered(), _AReadThatFailed(DONT_CARE_RULE_FAILURE)
            )
        ) \
        .when(
            lambda: what_watching_the_service_settled(*_watched_with(
                the_service(),
                an_action_in_force_at_once,
                read_the_rule=its_last_read_fails,
                now=a_clock_reading_at(ACTION_TIME, _seconds_to(read_at),
                                       _THE_RULES_DEADLINE_IN_SECONDS + A_SHORT_WAIT_IN_SECONDS)
            ))
        ) \
        .then(all_of(
            _the_verdict_is(Verdict.ESCALATED),
            _the_reason_mentions("could not be read once the time it allows had run out"),
            one_record_was_logged(caplog, THE_WATCHING, logging.WARNING,
                                  "nothing was measured after the deadline",
                                  values={"missing": "rule"})
        ))


@pytest.mark.unit
@pytest.mark.parametrize(("still_says", "evaluated_at", "said"), [
    pytest.param(ServiceUnderRule.NORMAL_FOR_WANT_OF_DATA, _AN_EVALUATION_BEFORE_A_MINUTE_IS_OVER,
                 _FOUND_NO_DATA_TO_THE_END, id="quiet-and-unconfirmed"),
    pytest.param(ServiceUnderRule.NOT_NORMAL, _AN_EVALUATION_SINCE_THE_CHANGE,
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
            its_last_read_fails := _a_rule_reading_in_turn(
                _a_rule_standing(service_is=still_says, evaluated_at=evaluated_at),
                _AReadThatFailed(DONT_CARE_RULE_FAILURE)
            )
        ) \
        .when(
            lambda: what_watching_the_service_settled(*_watched_with(
                _metrics_reading(a_still_failing_window()),
                an_action_in_force_at_once,
                read_the_rule=its_last_read_fails,
                now=a_clock_reading_at(ACTION_TIME, the_deadline,
                                       the_deadline + A_SHORT_WAIT_IN_SECONDS)
            ))
        ) \
        .then(all_of(
            _the_verdict_is(Verdict.ESCALATED),
            _the_reason_is(said),
            one_record_was_logged(caplog, THE_WATCHING, logging.WARNING,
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
            its_last_read_fails := _a_rule_reading_in_turn(
                _a_rule_standing(service_is=ServiceUnderRule.NOT_NORMAL,
                                 evaluated_at=_AN_EVALUATION_OVER_THE_ACTIONS_MINUTE),
                _AReadThatFailed(DONT_CARE_RULE_FAILURE)
            )
        ) \
        .when(
            lambda: what_watching_the_service_settled(*_watched_with(
                _metrics_reading(a_still_failing_window()),
                an_action_in_force_at_once,
                read_the_rule=its_last_read_fails,
                now=a_clock_reading_at(ACTION_TIME, the_deadline,
                                       the_deadline + A_SHORT_WAIT_IN_SECONDS)
            ))
        ) \
        .then(all_of(
            _the_verdict_is(Verdict.ESCALATED),
            _the_reason_mentions("no evaluation of the rule that fired covered only the time since "
                                 "the change"),
            one_record_was_logged(caplog, THE_WATCHING, logging.WARNING,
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
            its_last_read_fails := _a_rule_reading_in_turn(
                _a_rule_finding_no_data_at_its_deadline(),
                _a_rule_that_measured_nothing(),
                _AReadThatFailed(DONT_CARE_RULE_FAILURE)
            )
        ) \
        .when(
            lambda: what_watching_the_service_settled(*_watched_with(
                _metrics_reading(_a_window_ending_before_the_change()),
                an_action_in_force_at_once,
                read_the_rule=its_last_read_fails,
                now=a_clock_reading_at(ACTION_TIME, the_deadline, the_deadline + some_seconds_past,
                                       the_deadline + A_SHORT_WAIT_IN_SECONDS)
            ))
        ) \
        .then(all_of(
            _the_verdict_is(Verdict.ESCALATED),
            _the_reason_mentions("measured nothing of the service once the time it allows had run "
                                 "out"),
            one_record_was_logged(caplog, THE_WATCHING, logging.WARNING,
                                  "nothing was measured after the deadline",
                                  values={"missing": "rule"})
        ))


def _a_rule_finding_no_data_at_its_deadline() -> AlertRuleStanding:
    return _a_rule_standing(service_is=ServiceUnderRule.NORMAL_FOR_WANT_OF_DATA,
                            evaluated_at=_THE_EVALUATION_AFTER_THAT)


def _a_rule_normal_on_what_it_held_over() -> AlertRuleStanding:
    """Normal by an evaluation that may be saying what it measured before the change."""
    return _a_rule_standing(service_is=ServiceUnderRule.NORMAL,
                            evaluated_at=_THE_EVALUATION_AFTER_THAT,
                            held_over_for_seconds=2 * _A_MINUTE_IN_SECONDS)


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
def test_an_incident_withdrawn_while_its_rule_is_watched_is_withdrawn() -> None:
    Scenario() \
        .given(
            the_rule_still_fires := _a_rule_reading(_a_rule_standing(
                service_is=ServiceUnderRule.NOT_NORMAL, evaluated_at=_AN_EVALUATION_SINCE_THE_CHANGE
            ))
        ) \
        .when(
            lambda: what_watching_the_service_settled(*_watched_with(
                _metrics_reading(a_still_failing_window()),
                an_action_in_force_at_once,
                still_wanted=_ended_before_the_first_look(),
                read_the_rule=the_rule_still_fires,
                now=a_clock_frozen_at(ACTION_TIME)
            ))
        ) \
        .then(
            _the_verdict_is(Verdict.STOPPED)
        )


@pytest.mark.unit
def test_the_rules_deadline_is_read_off_its_first_reading() -> None:
    # Read once, as the levels' deadline is: a rule whose range a later read
    # reported wider does not move the time the action was given.
    some_seconds_in = 10
    # Past the 150 seconds the first reading allows and inside what the wider
    # one would; forty seconds past is not a relation, only "past it".
    a_look_past_the_first_readings_deadline = 190
    long_after_either_deadline = 2 * _AN_HOUR_IN_SECONDS

    Scenario() \
        .given(
            published := _a_page_listening(),
            the_rule_widens := _a_rule_reading_in_turn(
                _a_rule_standing(
                    service_is=ServiceUnderRule.NOT_NORMAL,
                    evaluated_at=_AN_EVALUATION_SINCE_THE_CHANGE,
                    range_seconds=_A_MINUTE_IN_SECONDS
                ),
                _a_rule_standing(
                    service_is=ServiceUnderRule.NOT_NORMAL,
                    evaluated_at=_THE_EVALUATION_AFTER_THAT,
                    range_seconds=_AN_HOUR_IN_SECONDS
                )
            )
        ) \
        .when(
            lambda: what_watching_the_service_settled(*_watched_with(
                _metrics_reading(a_still_failing_window()),
                an_action_in_force_at_once,
                settings=_some_mitigation_settings(),
                publisher=published.append,
                read_the_rule=the_rule_widens,
                now=a_clock_reading_at(ACTION_TIME, some_seconds_in,
                                       a_look_past_the_first_readings_deadline,
                                       long_after_either_deadline)
            ))
        ) \
        .then(all_of(
            _the_verdict_is(Verdict.REFUTED),
            _each_look_reported(published, recoveries=(False, False))
        ))


def _a_rule_standing(*, service_is: ServiceUnderRule,
                     evaluated_at: datetime,
                     range_seconds: int = _A_MINUTE_IN_SECONDS,
                     interval_seconds: int = _A_MINUTE_IN_SECONDS,
                     keep_firing_for_seconds: int = 0,
                     held_over_for_seconds: int = 0) -> AlertRuleStanding:
    return AlertRuleStanding(
        rule=SOME_RULE,
        service_is=service_is,
        evaluated_at=evaluated_at,
        range_seconds=range_seconds,
        interval_seconds=interval_seconds,
        keep_firing_for_seconds=keep_firing_for_seconds,
        pending_seconds=0,
        held_over_for_seconds=held_over_for_seconds
    )


def _so_long_after(seconds: float) -> datetime:
    """The moment that many seconds after the action, as the clocks here count."""
    return ACTION_TIME + timedelta(seconds=seconds)


def _when_the_first_whole_minute_is_reported(reporting_lag_minutes: int) -> datetime:
    """The moment the first minute wholly after the action is over and its source has
    reported it."""
    return _THE_FIRST_WHOLE_MINUTE + _A_MINUTE + timedelta(minutes=reporting_lag_minutes)


def _seconds_to(moment: datetime) -> float:
    """How long after the action a moment is, as the clocks here count."""
    return (moment - ACTION_TIME).total_seconds()


def _a_rule_reading(standing: AlertRuleStanding) -> _ReadTheRule:
    read = create_autospec(_ReadTheRule, instance=True)
    read.return_value = standing

    return cast(_ReadTheRule, read)


def _a_window_of_a_service_back_since_the_change() -> list[MetricBucket]:
    """The incident's minutes, and more calm ones since than any rule here is watched for."""
    return a_window_of(
        [CALM_RATE] * CALM_MINUTES + [FAILING_RATE] * FAILING_MINUTES + [CALM_RATE] * 8
    )


def _a_window_ending_before_the_change() -> list[MetricBucket]:
    """The incident's minutes and none since: the last is the action's own."""
    return a_window_of([CALM_RATE] * CALM_MINUTES + [FAILING_RATE] * FAILING_MINUTES)


def _a_rule_nobody_can_read() -> _ReadTheRule:
    read = create_autospec(_ReadTheRule, instance=True)
    read.side_effect = _AReadThatFailed(DONT_CARE_RULE_FAILURE)

    return cast(_ReadTheRule, read)


def _a_rule_reading_in_turn(*answers: AlertRuleStanding | Exception) -> _ReadTheRule:
    """A rule read once per answer, in order, sticking at the last - as the
    clocks here stick - so a loop that asks once more than expected is answered
    rather than handed a `StopIteration`."""
    remaining = list(answers)

    def read() -> AlertRuleStanding:
        answer = remaining.pop(0) if len(remaining) > 1 else remaining[0]

        if isinstance(answer, Exception):
            raise answer

        return answer

    return cast(_ReadTheRule, create_autospec(_ReadTheRule, instance=True, side_effect=read))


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


# ---- what it logs ----

# Where the wait logs from. The verdict is the Orchestrator's line; these are
# the things that went wrong on the way to one.
THE_WATCHING = "mitigation.watching"


@pytest.mark.unit
def test_a_read_that_could_not_be_answered_is_logged_as_a_warning(
    caplog: pytest.LogCaptureFixture
) -> None:
    Scenario() \
        .given(
            reads := _a_read_that_fails_once_then_answers(a_recovered_window())
        ) \
        .when(
            lambda: what_watching_the_service_settled(*_watched_with(
                reads,
                an_action_in_force_at_once,
                now=a_clock_frozen_at(ACTION_TIME)
            ))
        ) \
        .then(
            one_record_was_logged(caplog, THE_WATCHING, logging.WARNING,
                                  "metrics could not be read", failure=_AReadThatFailed)
        )


@pytest.mark.unit
def test_a_wait_that_never_read_the_service_is_logged_as_a_warning(
    caplog: pytest.LogCaptureFixture
) -> None:
    # The change is left where it is with nobody knowing whether it helped,
    # which is what this line is there to say - and which read went missing,
    # which is where whoever reads it has to look.
    Scenario() \
        .given(
            reads := _a_read_that_never_answers()
        ) \
        .when(
            lambda: what_watching_the_service_settled(*_watched_with(
                reads,
                an_action_in_force_at_once,
                now=a_clock_that_runs_out_after_one_look(ACTION_TIME)
            ))
        ) \
        .then(
            one_record_was_logged(caplog, THE_WATCHING, logging.WARNING,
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
            reads := _the_service_read_in_turn(a_still_failing_window(),
                                               _AReadThatFailed(DONT_CARE_READ_FAILURE))
        ) \
        .when(
            lambda: what_watching_the_service_settled(*_watched_with(
                reads,
                an_action_in_force_at_once,
                settings=_some_mitigation_settings(),
                now=a_clock_reading_at(ACTION_TIME, some_seconds_in, the_deadline,
                                       the_deadline + A_SHORT_WAIT_IN_SECONDS)
            ))
        ) \
        .then(
            one_record_was_logged(caplog, THE_WATCHING, logging.WARNING,
                                  "nothing was measured after the deadline",
                                  values={"missing": "metrics"})
        )


@pytest.mark.unit
def test_a_rule_gone_quiet_with_no_minute_read_is_logged_as_missing_the_metrics(
    caplog: pytest.LogCaptureFixture
) -> None:
    # The rule was read and had stopped firing: what was missing is a minute of the
    # service to confirm it with, so the rule is not where to look.
    Scenario() \
        .given(
            the_rule_resolved := _a_rule_reading(_a_rule_standing(
                service_is=ServiceUnderRule.NORMAL_FOR_WANT_OF_DATA,
                evaluated_at=_AN_EVALUATION_SINCE_THE_CHANGE
            ))
        ) \
        .when(
            lambda: what_watching_the_service_settled(*_watched_with(
                _metrics_reading(_a_window_ending_before_the_change()),
                an_action_in_force_at_once,
                read_the_rule=the_rule_resolved,
                now=a_clock_that_runs_out_after_one_look(ACTION_TIME)
            ))
        ) \
        .then(
            one_record_was_logged(caplog, THE_WATCHING, logging.WARNING,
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
            the_rule_is_evaluated_no_more := _a_rule_reading(_a_rule_standing(
                service_is=ServiceUnderRule.NORMAL_FOR_WANT_OF_DATA,
                evaluated_at=_AN_EVALUATION_BEFORE_A_MINUTE_IS_OVER
            ))
        ) \
        .when(
            lambda: what_watching_the_service_settled(*_watched_with(
                _metrics_reading(a_still_failing_window()),
                an_action_in_force_at_once,
                read_the_rule=the_rule_is_evaluated_no_more,
                now=a_clock_reading_at(ACTION_TIME, the_deadline,
                                       the_deadline + A_SHORT_WAIT_IN_SECONDS)
            ))
        ) \
        .then(
            one_record_was_logged(caplog, THE_WATCHING, logging.WARNING,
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
            the_service_goes := _metrics_reading(a_window_of(
                [CALM_RATE] * CALM_MINUTES + [FAILING_RATE] * (FAILING_MINUTES + 1)
            )),
            the_rule_found_no_data := _a_rule_reading(_a_rule_standing(
                service_is=ServiceUnderRule.NORMAL_FOR_WANT_OF_DATA,
                evaluated_at=_THE_EVALUATION_AFTER_THAT
            ))
        ) \
        .when(
            lambda: what_watching_the_service_settled(*_watched_with(
                the_service_goes,
                an_action_in_force_at_once,
                read_the_rule=the_rule_found_no_data,
                now=a_clock_that_runs_out_after_one_look(ACTION_TIME)
            ))
        ) \
        .then(
            one_record_was_logged(caplog, THE_WATCHING, logging.WARNING,
                                  "nothing was measured after the deadline",
                                  values={"missing": "metrics"})
        )


@pytest.mark.unit
def test_a_rule_not_evaluated_since_the_change_is_logged_as_missing_the_rule(
    caplog: pytest.LogCaptureFixture
) -> None:
    Scenario() \
        .given(
            the_rule_is_evaluated_no_more := _a_rule_reading(_a_rule_standing(
                service_is=ServiceUnderRule.NOT_NORMAL,
                evaluated_at=_AN_EVALUATION_OVER_THE_ACTIONS_MINUTE
            ))
        ) \
        .when(
            lambda: what_watching_the_service_settled(*_watched_with(
                _metrics_reading(a_still_failing_window()),
                an_action_in_force_at_once,
                read_the_rule=the_rule_is_evaluated_no_more,
                now=a_clock_that_runs_out_after_one_look(ACTION_TIME)
            ))
        ) \
        .then(
            one_record_was_logged(caplog, THE_WATCHING, logging.WARNING,
                                  "nothing was measured before the deadline",
                                  values={"missing": "rule"})
        )


@pytest.mark.unit
def test_a_rule_still_firing_and_not_evaluated_by_its_deadline_is_logged_as_missing_the_rule(
    caplog: pytest.LogCaptureFixture
) -> None:
    Scenario() \
        .given(
            the_rule_is_evaluated_no_more := _a_rule_reading(_a_rule_standing(
                service_is=ServiceUnderRule.NOT_NORMAL,
                evaluated_at=_AN_EVALUATION_SINCE_THE_CHANGE
            ))
        ) \
        .when(
            lambda: what_watching_the_service_settled(*_watched_with(
                _metrics_reading(a_still_failing_window()),
                an_action_in_force_at_once,
                read_the_rule=the_rule_is_evaluated_no_more,
                now=a_clock_that_runs_out_after_one_look(ACTION_TIME)
            ))
        ) \
        .then(
            one_record_was_logged(caplog, THE_WATCHING, logging.WARNING,
                                  "nothing was measured after the deadline",
                                  values={"missing": "rule"})
        )


@pytest.mark.unit
def test_a_rule_unread_from_its_deadline_is_logged_as_missing_the_rule(
    caplog: pytest.LogCaptureFixture
) -> None:
    # Read once before the deadline, and never since.
    some_seconds_in = _seconds_to(_AN_EVALUATION_SINCE_THE_CHANGE)
    the_deadline = _THE_RULES_DEADLINE_IN_SECONDS

    Scenario() \
        .given(
            the_rule_goes_unread := _a_rule_reading_in_turn(
                _a_rule_standing(service_is=ServiceUnderRule.NOT_NORMAL,
                                 evaluated_at=_AN_EVALUATION_SINCE_THE_CHANGE),
                _AReadThatFailed(DONT_CARE_RULE_FAILURE)
            )
        ) \
        .when(
            lambda: what_watching_the_service_settled(*_watched_with(
                _metrics_reading(a_still_failing_window()),
                an_action_in_force_at_once,
                read_the_rule=the_rule_goes_unread,
                now=a_clock_reading_at(ACTION_TIME, some_seconds_in, the_deadline,
                                       the_deadline + A_SHORT_WAIT_IN_SECONDS)
            ))
        ) \
        .then(
            one_record_was_logged(caplog, THE_WATCHING, logging.WARNING,
                                  "nothing was measured after the deadline",
                                  values={"missing": "rule"})
        )


@pytest.mark.unit
def test_a_rule_that_could_not_be_read_is_logged_as_a_warning(
    caplog: pytest.LogCaptureFixture
) -> None:
    Scenario() \
        .given(
            nobody_can_read_the_rule := _a_rule_nobody_can_read()
        ) \
        .when(
            lambda: what_watching_the_service_settled(*_watched_with(
                _metrics_reading(a_recovered_window()),
                an_action_in_force_at_once,
                read_the_rule=nobody_can_read_the_rule,
                now=a_clock_that_runs_out_after_one_look(ACTION_TIME)
            ))
        ) \
        .then(
            one_record_was_logged(caplog, THE_WATCHING, logging.WARNING,
                                  "alert rule could not be read", failure=_AReadThatFailed)
        )


@pytest.mark.unit
def test_a_rule_that_measured_nothing_of_the_service_is_logged_as_a_warning(
    caplog: pytest.LogCaptureFixture
) -> None:
    Scenario() \
        .given(
            the_rule_measured_nothing := _a_rule_reading(_a_rule_that_measured_nothing())
        ) \
        .when(
            lambda: what_watching_the_service_settled(*_watched_with(
                _metrics_reading(a_recovered_window()),
                an_action_in_force_at_once,
                read_the_rule=the_rule_measured_nothing,
                now=a_clock_that_runs_out_after_one_look(ACTION_TIME)
            ))
        ) \
        .then(
            one_record_was_logged(caplog, THE_WATCHING, logging.WARNING,
                                  "alert rule measured nothing of the service",
                                  values={"rule": SOME_RULE})
        )


@pytest.mark.unit
def test_a_rule_that_could_never_be_read_is_logged_as_nothing_measured(
    caplog: pytest.LogCaptureFixture
) -> None:
    # The rule's path to the same ending as the metrics' above, and logged the
    # same way because it is the same fact about the change left in place.
    Scenario() \
        .given(
            nobody_can_read_the_rule := _a_rule_nobody_can_read()
        ) \
        .when(
            lambda: what_watching_the_service_settled(*_watched_with(
                _metrics_reading(a_recovered_window()),
                an_action_in_force_at_once,
                read_the_rule=nobody_can_read_the_rule,
                now=a_clock_that_runs_out_after_one_look(ACTION_TIME)
            ))
        ) \
        .then(
            one_record_was_logged(caplog, THE_WATCHING, logging.WARNING,
                                  "nothing was measured before the deadline",
                                  values={"missing": "rule"})
        )


@pytest.mark.unit
def test_an_arrival_that_could_never_be_read_is_logged_as_missing(
    caplog: pytest.LogCaptureFixture
) -> None:
    # The service and its rule may both be answering: what nobody could read is
    # whether the change had reached it, which is the platform's to say.
    Scenario() \
        .when(
            lambda: what_watching_the_service_settled(*_watched_with(
                _metrics_reading(a_recovered_window()),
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
            lambda: what_watching_the_service_settled(*_watched_with(
                _metrics_reading(a_still_failing_window()),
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
            lambda: what_watching_the_service_settled(*_watched_with(
                _metrics_reading(a_recovered_window()),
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
            lambda: what_watching_the_service_settled(*_watched_with(
                _metrics_reading(a_recovered_window()),
                _a_platform_unreadable_once_then_applying_it(),
                now=a_clock_frozen_at(ACTION_TIME)
            ))
        ) \
        .then(
            one_record_was_logged(caplog, "mitigation.arriving", logging.WARNING,
                                  "arrival could not be read", failure=_AReadThatFailed)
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


class _ReadTheRule(Protocol):
    """What a case has the rule that paged answer, whichever it is asked for by
    (`_watched_with`)."""

    def __call__(self) -> AlertRuleStanding: ...


def _ended_before_the_first_look() -> StillWanted:
    """A walk somebody stopped before the wait first looked at the service."""
    def still_wanted() -> bool:
        return False

    return still_wanted


def _metrics_reading(window: list[MetricBucket]) -> _ReadTheService:
    """A read of the service answering with one window however often it is
    asked."""
    def read() -> list[MetricBucket]:
        return window

    return read


def _it_is_said_taken_back(*, expected: bool) -> Assertion[Settled]:
    def assertion(settled: Settled) -> bool:
        if settled.taken_back is not expected:
            raise AssertionError(
                f"Expected the change said taken back [{expected}], got [{settled.taken_back}]."
            )

        return True

    return assertion


def _the_reason_mentions(expected: str) -> Assertion[Settled]:
    def assertion(settled: Settled) -> bool:
        if expected not in settled.because:
            raise AssertionError(
                f"Expected the watch's reason to mention [{expected}], "
                f"got [{settled.because}]."
            )

        return True

    return assertion


def _the_reason_does_not_mention(forbidden: str) -> Assertion[Settled]:
    """What a reader must not be shown, asserted rather than assumed.

    The reason closes the detail of the attempt, which reaches a timeline, a
    postmortem and a Slack line, and words there saying what the watch did not
    find are read by a person as having happened.
    """
    def assertion(settled: Settled) -> bool:
        if forbidden in settled.because:
            raise AssertionError(
                f"Expected the watch's reason not to mention [{forbidden}], "
                f"got [{settled.because}]."
            )

        return True

    return assertion


def _it_was_watched_for_less_than(service: _AServiceAsItRuns,
                                  limit: timedelta) -> Assertion[Settled]:
    def assertion(settled: Settled) -> bool:
        watched_for = service.now() - service.acted_at

        if watched_for >= limit:
            raise AssertionError(
                f"Expected a verdict within [{limit}] of the change, and it took "
                f"[{watched_for}]: [{settled.because}]."
            )

        return True

    return assertion


def _the_verdict_is(expected: Verdict) -> Assertion[Settled]:
    def assertion(settled: Settled) -> bool:
        if settled.verdict is not expected:
            raise AssertionError(
                f"Expected the watch to settle on [{expected}], got [{settled.verdict}] "
                f"because [{settled.because}]."
            )

        return True

    return assertion


class _ReadTheService(Protocol):
    """What a case has the service's metrics answer, whichever service and rule they are
    asked for by (`_watched_with`)."""

    def __call__(self) -> list[MetricBucket]: ...

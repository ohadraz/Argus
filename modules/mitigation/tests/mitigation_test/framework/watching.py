"""What the suites of the wait share: a service, its rule and its rollout as a case has them
answer, the watch of one action on them, and what is asserted of its verdict and its lines.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import NamedTuple, Protocol, TypedDict, Unpack, cast
from unittest.mock import MagicMock, create_autospec

from anomaly import AnomalyThresholds
from argus_testkit import Assertion, as_handed, dont_care_sleep
from core import Now, Sleep, new_id, the_minute, to_iso
from core.still_wanted import StillWanted
from evidence_contract import AlertRuleStanding, MetricBucket, ServiceUnderRule
from incident_events import AwaitingRecovery, IncidentEvent, Publisher, RecoveryChecked
from investigation_contract import EstablishedOnset, HowTheMinuteIsKnown
from mitigation import Action, IncidentWaitedOn, Verdict
from mitigation.arriving import Arrival, HasArrived
from mitigation.settings import MitigationSettings
from mitigation.tier_ports import RuleReader
from mitigation.watching import Settled, Watched, WatchingWith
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
    WINDOW_START,
    a_recovered_window,
    a_window_ending_at_the_action,
    a_window_of,
    a_window_of_minutes,
    a_window_that_stops_at_the_onset,
    a_window_whose_readings_return_at,
    an_action_restarting,
    an_action_setting,
    wanted_all_along,
)

SOME_INCIDENT_ID = new_id()

A_MINUTE = timedelta(minutes=1)
A_MINUTE_IN_SECONDS = int(A_MINUTE.total_seconds())
# An hour, in seconds.
AN_HOUR_IN_SECONDS = int(timedelta(hours=1).total_seconds())
# The minute ACTION_TIME falls inside, and the first that wholly follows it - the
# earliest one a verdict may be read off.
THE_ACTIONS_MINUTE = ACTION_TIME.replace(second=0)
THE_FIRST_WHOLE_MINUTE = THE_ACTIONS_MINUTE + A_MINUTE
THE_FIRST_WHOLE_MINUTE_AFTER = to_iso(the_minute(THE_FIRST_WHOLE_MINUTE))

# Where a rule evaluation ends, for the cases that read one. The rule ticks on
# whole minutes, and over the one-minute range those cases read, an evaluation
# ending as the first whole minute begins covers the minute the action fell
# inside, one ending a minute later covers the first minute wholly after the
# change, and the one after that the minute after it.
AN_EVALUATION_OVER_THE_ACTIONS_MINUTE = THE_FIRST_WHOLE_MINUTE
AN_EVALUATION_SINCE_THE_CHANGE = AN_EVALUATION_OVER_THE_ACTIONS_MINUTE + A_MINUTE
THE_EVALUATION_AFTER_THAT = AN_EVALUATION_SINCE_THE_CHANGE + A_MINUTE

DONT_CARE_READ_FAILURE = "the service could not be read"
DONT_CARE_RULE_FAILURE = "the rule could not be read"
DONT_CARE_ARRIVAL_FAILURE = "the rollout could not be read"

# What every action here is dated from: when its claim was written, before the
# write, and in the minute ACTION_TIME falls inside - so the minute a case's
# window is built around is the action's own, whatever plan it was taken on.
CLAIMED_AT = ACTION_TIME - timedelta(seconds=1)

# Where the incident's own minutes begin in
# `a_window_that_flapped_before_the_incident` - after the calm, the earlier
# episode's three and four calm again - and the action, taken in its last minute.
THE_INCIDENTS_FIRST_MINUTE = CALM_MINUTES + 3 + 4
ACTED_IN_THE_INCIDENTS_LAST_MINUTE = WINDOW_START + timedelta(
    minutes=THE_INCIDENTS_FIRST_MINUTE + 2, seconds=30
)

# How long the verification waits. Short, because every test here would
# otherwise sit through it - the clock and the sleeper are injected, so what
# this bounds is the arithmetic rather than any real wait.
A_SHORT_WAIT_IN_SECONDS = 180.0

# The rule that paged, for an alert about a series. What an action on one is
# judged by: the rule defines what "acceptable" is for the service, as it would
# for a responder - so whether the rule stopped firing is the verdict, and the
# metrics are read only to date the recovery and, where the rule stopped for want of
# data, to see that the service still reports.
SOME_RULE = "some-rule"

# Why a rule that was read measured nothing of the service, in the platform's words.
SOME_REASON_NOTHING_WAS_MEASURED = "the rule has no instance for the service"


class AReadThatFailed(Exception):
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
SOME_SERVICE = "some-service"
A_FLAG_REVERT = an_action_setting("some-flag", enabled=False)
A_ROLLBACK = RollBackDeployment(service=SOME_SERVICE)
A_RESTART = an_action_restarting(SOME_SERVICE)
A_DEPENDENCY_RESTARTED = an_action_restarting("a-dependency-of-it")
A_DISCARD = DiscardCacheEntries(service=SOME_SERVICE, keys=("some-key",))


class Instead(TypedDict, total=False):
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
    read_the_rule: ReadTheRule | None
    incident_began: EstablishedOnset | None


# What the watch is handed: what it watches, and what it watches it with.
type Handed = tuple[Watched, WatchingWith]


def watched_with(fetch_metrics: ReadTheService,
                 has_arrived: HasArrived,
                 *,
                 now: Now,
                 sleep: Sleep = dont_care_sleep,
                 still_wanted: StillWanted | None = None,
                 settings: MitigationSettings | None = None,
                 reporting_lag_minutes: int = _NOT_LATE,
                 thresholds: AnomalyThresholds | None = None,
                 action: Action = A_FLAG_REVERT,
                 acted_from: datetime = CLAIMED_AT,
                 publisher: Publisher | None = None,
                 onset: datetime | None = None,
                 read_the_rule: ReadTheRule | None = None,
                 incident_began: EstablishedOnset | None = None) -> Handed:
    """What the watch is handed, as a case about something else needs it: a
    sleeper that takes no time, an incident wanted throughout, this suite's
    settings and thresholds, a flag revert, the claim's moment `CLAIMED_AT`,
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
                incident_id=SOME_INCIDENT_ID,
                service=SOME_SERVICE,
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
            settings=settings or some_mitigation_settings(),
            reporting_lag_minutes=reporting_lag_minutes,
            thresholds=thresholds or some_thresholds(),
            now=now,
            sleep=sleep
        )
    )


def _the_rule_read_by(read_the_rule: ReadTheRule | None) -> RuleReader:
    """A read of whichever rule it is asked for, answered by `read_the_rule` - or, with
    none, one that fails the case that asks it."""
    if read_the_rule is None:
        return cast(RuleReader, create_autospec(
            RuleReader, instance=True,
            side_effect=AssertionError("Expected no rule to be read, and one was.")
        ))

    return lambda rule, /, *, service: read_the_rule()


def dated_from(minute: MetricBucket,
               how_known: HowTheMinuteIsKnown = HowTheMinuteIsKnown.MEASURED
               ) -> EstablishedOnset:
    """An incident dated from `minute`, by its metrics unless a case says how
    else."""
    return EstablishedOnset(minute=minute.bucket_id, how_known=how_known)


def the_first_calm_minute_after_the_failure(window: list[MetricBucket]) -> str:
    """The minute a window's service came back: the first back at the calm rate
    once it had left it."""
    failing_from = next(
        offset for offset, bucket in enumerate(window) if bucket.error_rate != CALM_RATE
    )

    return to_iso(next(
        bucket.bucket_id for bucket in window[failing_from:] if bucket.error_rate == CALM_RATE
    ))


def a_window_that_flapped_before_the_incident() -> list[MetricBucket]:
    """Calm, an earlier episode - higher than this incident, and over - calm
    again, then the incident, then calm from the action on."""
    return a_window_of(
        [CALM_RATE] * CALM_MINUTES
        + [CALM_RATE * 9, CALM_RATE * 18, CALM_RATE * 18]
        + [CALM_RATE] * 4
        + [CALM_RATE * 4] * 3
        + [CALM_RATE] * 6
    )


def the_service_read_in_turn(*answers: list[MetricBucket] | Exception) -> MagicMock:
    """The service read once per answer, in order, sticking at the last - as the
    clocks here stick - and raising an answer that is a failure."""
    remaining = list(answers)

    def read() -> list[MetricBucket]:
        answer = remaining.pop(0) if len(remaining) > 1 else remaining[0]

        if isinstance(answer, Exception):
            raise answer

        return answer

    fetch_metrics: MagicMock = create_autospec(ReadTheService, instance=True, side_effect=read)

    return fetch_metrics


def the_looks_published_number(published: list[IncidentEvent],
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


def metrics_whose_rows_return_in_the_actions_own_minute() -> MagicMock:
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

    fetch_metrics: MagicMock = create_autospec(ReadTheService, instance=True)
    fetch_metrics.side_effect = [
        a_window_of_minutes(the_blind_minutes | {acted_in: CALM_RATE}),
        a_window_of_minutes(
            the_blind_minutes | {acted_in: CALM_RATE, first_whole: CALM_RATE}
        )
    ]

    return fetch_metrics


def metrics_recovering_only_after_the_action() -> MagicMock:
    """The first look ends at the action, so no whole minute has followed it
    yet; the second carries one, and only then can a verdict be read."""
    fetch_metrics: MagicMock = create_autospec(ReadTheService, instance=True)
    fetch_metrics.side_effect = [a_window_ending_at_the_action(), a_recovered_window()]

    return fetch_metrics


def metrics_whose_readings_return_on_the_second_look() -> MagicMock:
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
    fetch_metrics: MagicMock = create_autospec(ReadTheService, instance=True)
    fetch_metrics.side_effect = [
        a_window_that_stops_at_the_onset(),
        a_window_whose_readings_return_at(CALM_RATE)
    ]

    return fetch_metrics


def a_page_listening() -> list[IncidentEvent]:
    """Somewhere for the narration to land, so a test can read it back."""
    return []


# How many minutes of metrics are kept, and so the most a window ever holds.
THE_LONGEST_WINDOW = 360
# The minutes every window below ends on: the one the action fell inside, and
# the two after it.
FROM_THE_ACTION_ON = 3


# How many requests a minute a service answers where the errors of an incident are
# plain in every minute, and where one failed request is a tenth of a minute.
_ENOUGH_REQUESTS_TO_SHOW_A_FAULT = 1000
TOO_FEW_TO_TELL_IN_A_MINUTE = 10


class Reads(NamedTuple):
    """What the service reads in a minute of one of the windows below: where it
    runs when nothing is wrong, unless a case says otherwise."""

    error_rate: float = CALM_RATE
    p95_ms: int = CALM_P95_MS
    p99_ms: int = CALM_P99_MS
    memory_used_bytes: int = CALM_MEMORY_BYTES
    request_volume: int = _ENOUGH_REQUESTS_TO_SHOW_A_FAULT


CALM = Reads()
FAILING = Reads(error_rate=FAILING_RATE)
SLOW = Reads(p95_ms=CALM_P95_MS * 9 // 5, p99_ms=CALM_P99_MS * 9 // 5)
SLOW_AND_FAILING = SLOW._replace(error_rate=FAILING_RATE / 2)
A_LITTLE_SLOW = Reads(p95_ms=CALM_P95_MS * 3 // 2)
FAILING_AND_VERY_SLOW = FAILING._replace(p95_ms=CALM_P95_MS * 4)
HEAVY = Reads(memory_used_bytes=CALM_MEMORY_BYTES * 5 // 2)
FAILING_AND_HEAVY = HEAVY._replace(error_rate=FAILING_RATE)

# So many minutes reading so.
type Stretch = tuple[int, Reads]


class ALongIncident(NamedTuple):
    """A window an incident is judged in: `during` the incident up to its
    action, `before` it, and `since` the action. Calm fills whatever is left of
    `window` ahead of them, and what does not fit has left it."""

    during: list[Stretch]
    since: Reads
    before: tuple[Stretch, ...] = ()
    window: int = THE_LONGEST_WINDOW

    def its_first_minute(self) -> int:
        return self.window - FROM_THE_ACTION_ON - sum(minutes for minutes, _ in self.during)

    def the_action_was_at(self) -> datetime:
        return WINDOW_START + timedelta(minutes=self.window - FROM_THE_ACTION_ON, seconds=30)

    def minutes(self) -> list[MetricBucket]:
        _, as_the_action_came = self.during[-1]
        each_minute = [
            reads for minutes, reads in [
                (self.window, CALM), *self.before, *self.during,
                (1, as_the_action_came), (FROM_THE_ACTION_ON - 1, self.since)
            ]
            for _ in range(minutes)
        ][-self.window:]

        return [bucket.model_copy(update=reads._asdict()) for bucket, reads in
                zip(a_window_of([CALM_RATE] * self.window), each_minute, strict=True)]


MOST_REQUESTS_FAIL = Reads(error_rate=0.6)
A_TENTH_FAILS = Reads(error_rate=0.1)
_ANOTHER_PROCESS_STARTED_AT = WINDOW_START.timestamp() + AN_HOUR_IN_SECONDS

# How late the service below reports its minutes, in minutes.
A_MINUTE_LATE = 1


class AServiceAsItRuns:
    """A service read as time passes: `during` its incident, and then a minute of
    `since` at a time from the first whole one after the action, the last of them for
    good. The clock and the sleeper move it on, its metrics come a minute late, the
    first `unread_for` minutes of asking for them go unanswered, and the change is in
    force once `rolls_out_for` whole minutes have passed. Where `a_new_process` is
    `None`, nobody reports when its process began. Its rule looks back over
    `its_rule_looks_back` minutes, and says it goes on firing for
    `its_rule_keeps_firing` more once it clears."""

    def __init__(self, during: list[Stretch], since: list[Reads],
                 before: tuple[Stretch, ...] = (),
                 *, a_new_process: bool | None = False, unread_for: int = 0,
                 rolls_out_for: int = 0, its_rule_looks_back: int = 5,
                 its_rule_keeps_firing: int = 0) -> None:
        self._incident = ALongIncident(during, since=CALM, before=before)
        self._since = since
        self._a_new_process = a_new_process
        self._unread_for = unread_for
        self._rolls_out_for = rolls_out_for
        self._its_rule_looks_back = its_rule_looks_back
        self._its_rule_keeps_firing = its_rule_keeps_firing
        self.acted_at = self._incident.the_action_was_at()
        self.first_whole_minute = self.acted_at.replace(second=0) + A_MINUTE
        self.began = dated_from(self._incident.minutes()[self._incident.its_first_minute()])
        self._now = self.acted_at

    def now(self) -> datetime:
        return self._now

    def sleep(self, seconds: float) -> None:
        self._now += timedelta(seconds=seconds)

    def has_arrived(self) -> Arrival:
        in_force_at = self.first_whole_minute + self._rolls_out_for * A_MINUTE
        is_in_force = not self._rolls_out_for or self._now >= in_force_at

        return Arrival.ARRIVED if is_in_force else Arrival.STILL_ARRIVING

    def metrics(self) -> list[MetricBucket]:
        if self._now < self.first_whole_minute + self._unread_for * A_MINUTE:
            raise ConnectionError("the metrics source is not answering")

        before = self._incident.minutes()[:-(FROM_THE_ACTION_ON - 1)]
        over = (self._now - self.first_whole_minute) // A_MINUTE - A_MINUTE_LATE

        minutes = before + [self._read_in(minute) for minute in range(over)]

        return minutes if self._a_new_process is not None else [
            bucket.model_copy(update={"process_start_time_seconds": None}) for bucket in minutes
        ]

    def its_rule(self) -> AlertRuleStanding:
        """The rule on its latency, evaluated each minute: normal once none of the
        minutes it looks back over was slow, as every one before the action was."""
        range_minutes = self._its_rule_looks_back
        evaluated_at = self._now.replace(second=0)
        over = (evaluated_at - self.first_whole_minute) // A_MINUTE

        resolved = all(minute >= 0 and self._reads_in(minute).p95_ms == CALM_P95_MS
                       for minute in range(over - range_minutes, over))

        return a_rule_standing(
            service_is=ServiceUnderRule.NORMAL if resolved else ServiceUnderRule.NOT_NORMAL,
            evaluated_at=evaluated_at,
            range_seconds=range_minutes * A_MINUTE_IN_SECONDS,
            keep_firing_for_seconds=self._its_rule_keeps_firing * A_MINUTE_IN_SECONDS
        )

    def _reads_in(self, minute: int) -> Reads:
        return self._since[min(minute, len(self._since) - 1)]

    def _read_in(self, minute: int) -> MetricBucket:
        [bucket] = a_window_of([CALM_RATE])
        started = {"process_start_time_seconds": _ANOTHER_PROCESS_STARTED_AT}

        return bucket.model_copy(update={
            "bucket_id": self.first_whole_minute + minute * A_MINUTE,
            **self._reads_in(minute)._asdict(),
            **(started if self._a_new_process else {})
        })


def a_watch_as_it_runs(service: AServiceAsItRuns, **instead: Unpack[Instead]) -> Handed:
    """What the watch is handed to judge `service` for as long as it takes."""
    known = Instead(sleep=service.sleep, acted_from=service.acted_at,
                    incident_began=service.began, reporting_lag_minutes=A_MINUTE_LATE)
    known.update(instead)

    return watched_with(service.metrics, service.has_arrived, now=service.now, **known)


def the_reason_is(expected: str) -> Assertion[Settled]:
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


def the_service_was_looked_at(fetch_metrics: MagicMock, times: int) -> Assertion[Settled]:
    def assertion(_settled: Settled) -> bool:
        if fetch_metrics.call_count != times:
            raise AssertionError(
                f"Expected the service to be looked at [{times}] times, "
                f"got [{fetch_metrics.call_count}]."
            )

        return True

    return assertion


def the_wait_was_announced(published: list[IncidentEvent], times: int) -> Assertion[Settled]:
    def assertion(_settled: Settled) -> bool:
        announced = [event for event in published if isinstance(event, AwaitingRecovery)]
        if len(announced) != times:
            raise AssertionError(
                f"Expected [{times}] announcements of the wait, got [{len(announced)}]."
            )

        return True

    return assertion


class ReadsThatTakeAnHour:
    """A clock that moves only while the service or its rule is being read, and
    an hour each time - past any deadline a sane configuration allows.

    What the other clocks cannot say. A clock read in turn answers the same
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
            ReadTheService, instance=True, side_effect=read
        )

        return fetch_metrics

    def reading_the_rule(self, *answers: AlertRuleStanding | Exception) -> ReadTheRule:
        """The rule read once per answer, in order, sticking at the last."""
        remaining = list(answers)

        def read() -> AlertRuleStanding:
            self._moment += timedelta(hours=1)
            answer = remaining.pop(0) if len(remaining) > 1 else remaining[0]

            if isinstance(answer, Exception):
                raise answer

            return answer

        return cast(ReadTheRule, create_autospec(ReadTheRule, instance=True, side_effect=read))


def the_wait_allowed(published: list[IncidentEvent],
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


def each_look_reported(published: list[IncidentEvent],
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


def the_looks_saw_no_minute(published: list[IncidentEvent],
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


def the_recovery_was_recorded_at(published: list[IncidentEvent],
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


def some_mitigation_settings() -> MitigationSettings:
    """How Mitigation behaves, as this suite sets it.

    The wait is named because the expiry tests turn on it.
    """
    return as_handed(MitigationSettings)(
        mitigation_verification_timeout_seconds=A_SHORT_WAIT_IN_SECONDS
    )


def some_thresholds() -> AnomalyThresholds:
    """Where recovery is judged from - the defaults, stated rather than read."""
    return AnomalyThresholds(
        deviations_from_baseline=3.0,
        persistence_minutes=2,
        recovery_fraction_of_the_rise=0.8
    )


def a_read_that_never_answers() -> ReadTheService:
    """A metrics read that fails every time it is asked.

    The shape of the failure, and what makes it a different case from a read that
    fails once: a read tier under the load the polling itself creates does not
    recover between passes, so a window bought to measure recovery can run out
    with not one reading in it.
    """
    def read() -> list[MetricBucket]:
        raise AReadThatFailed(DONT_CARE_READ_FAILURE)

    return read


def a_rule_that_measured_nothing(
    evaluated_at: datetime = AN_EVALUATION_SINCE_THE_CHANGE
) -> AlertRuleStanding:
    """The rule read, over minutes since the change, with nothing of the service in
    it."""
    return AlertRuleStanding(
        rule=SOME_RULE,
        service_is=ServiceUnderRule.NOT_MEASURED,
        unmeasured_because=SOME_REASON_NOTHING_WAS_MEASURED,
        evaluated_at=evaluated_at,
        range_seconds=A_MINUTE_IN_SECONDS,
        interval_seconds=A_MINUTE_IN_SECONDS,
        keep_firing_for_seconds=0,
        pending_seconds=0
    )


def a_rule_standing(*, service_is: ServiceUnderRule,
                    evaluated_at: datetime,
                    range_seconds: int = A_MINUTE_IN_SECONDS,
                    interval_seconds: int = A_MINUTE_IN_SECONDS,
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


def a_rule_reading(standing: AlertRuleStanding) -> ReadTheRule:
    read = create_autospec(ReadTheRule, instance=True)
    read.return_value = standing

    return cast(ReadTheRule, read)


def a_rule_nobody_can_read() -> ReadTheRule:
    read = create_autospec(ReadTheRule, instance=True)
    read.side_effect = AReadThatFailed(DONT_CARE_RULE_FAILURE)

    return cast(ReadTheRule, read)


def a_rule_reading_in_turn(*answers: AlertRuleStanding | Exception) -> ReadTheRule:
    """A rule read once per answer, in order, sticking at the last - as the
    clocks here stick - so a loop that asks once more than expected is answered
    rather than handed a `StopIteration`."""
    remaining = list(answers)

    def read() -> AlertRuleStanding:
        answer = remaining.pop(0) if len(remaining) > 1 else remaining[0]

        if isinstance(answer, Exception):
            raise answer

        return answer

    return cast(ReadTheRule, create_autospec(ReadTheRule, instance=True, side_effect=read))


class ReadTheRule(Protocol):
    """What a case has the rule that paged answer, whichever it is asked for by
    (`watched_with`)."""

    def __call__(self) -> AlertRuleStanding: ...


def metrics_reading(window: list[MetricBucket]) -> ReadTheService:
    """A read of the service answering with one window however often it is
    asked."""
    def read() -> list[MetricBucket]:
        return window

    return read


def the_reason_mentions(expected: str) -> Assertion[Settled]:
    def assertion(settled: Settled) -> bool:
        if expected not in settled.because:
            raise AssertionError(
                f"Expected the watch's reason to mention [{expected}], "
                f"got [{settled.because}]."
            )

        return True

    return assertion


def the_reason_does_not_mention(forbidden: str) -> Assertion[Settled]:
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


def it_was_watched_for_less_than(service: AServiceAsItRuns,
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


def the_verdict_is(expected: Verdict) -> Assertion[Settled]:
    def assertion(settled: Settled) -> bool:
        if settled.verdict is not expected:
            raise AssertionError(
                f"Expected the watch to settle on [{expected}], got [{settled.verdict}] "
                f"because [{settled.because}]."
            )

        return True

    return assertion


class ReadTheService(Protocol):
    """What a case has the service's metrics answer, whichever service and rule they are
    asked for by (`watched_with`)."""

    def __call__(self) -> list[MetricBucket]: ...

from __future__ import annotations

from collections.abc import Callable, Sequence
from datetime import UTC, datetime, timedelta
from functools import partial
from typing import Any, cast
from unittest.mock import MagicMock, create_autospec

import pytest
from core import parse_iso
from evidence_contract import AudienceChange, ChangeEvent, ChangeKind, FlagChange, MetricBucket
from investigation_contract import FailureMode, Hypothesis
from mitigation import Action, RevertFeatureFlag, StillWanted, UndoAttempt
from mitigation.arriving import Arrival, HasArrived
from mitigation.autonomy import Admitted, admit
from mitigation.kinds import undo_change
from mitigation.tier_ports import MetricsFetcher, PerformingWrites, PuttingBack
from mitigation.trying import UndoChange
from mitigation_contract import (
    FLAG_CHANGES,
    CacheEntriesDiscarded,
    ChangeFound,
    FlagUndo,
    OnAFlag,
    Planned,
    Refusal,
    RestartService,
    Undone,
)
from mitigation_contract import ChangeKind as KindsRow

DONT_CARE_FLAG = "dont-care-flag"
DONT_CARE_INCIDENT_ID = "3f0c6a8e-6f1e-4a9a-8c3d-2b7f9d1e5a44"
DONT_CARE_ACTOR = "dont-care-actor"
# The service that alerted, for an action that names none - a flag - and so is
# within reach whichever service it is.
DONT_CARE_ALERTING_SERVICE = "dont-care-service"

WINDOW_START = datetime(2026, 8, 20, 11, 0, tzinfo=UTC)
CALM_MINUTES = 6
FAILING_MINUTES = 5
ACTION_TIME = WINDOW_START + timedelta(minutes=CALM_MINUTES + FAILING_MINUTES - 1, seconds=30)
# When the state a plan was worked out from was read: before the claim, and so
# before the action. Seconds rather than a relation anything turns on - only
# that it comes first.
PLANNED_AT = ACTION_TIME - timedelta(seconds=2)

EARLIER_IN_THE_WINDOW = "2026-08-20T11:02:00Z"
LATER_IN_THE_WINDOW = "2026-08-20T11:05:00Z"

CALM_RATE = 0.01
# The minute a blind spot began: the first one that carries no reading, which is
# the minute after the last one that does. Stated by the alert rather than
# measured, because the minutes that would carry a departure are the missing ones.
THE_ONSET = WINDOW_START + timedelta(minutes=CALM_MINUTES)
FAILING_RATE = CALM_RATE * 30
CALM_P50_MS = 80
CALM_P95_MS = 200
CALM_P99_MS = 350

# What the shop's heap sits at when nothing is accumulating, and where a leak
# has taken it by the time the incident is visible. Three times rather than a
# few percent: the departure rule works in units of the baseline's own spread,
# and a climb that has to be argued about is a different test from this one.
CALM_MEMORY_BYTES = 440 * 1024**2
LEAKING_MEMORY_BYTES = CALM_MEMORY_BYTES * 3

# What the write tier says of a service's flag asked about from a moment on: somebody
# but Argus changed it, nobody did, or - `None` - nobody can say.
type WhetherOthersChangedIt = Callable[[str | None, str, datetime], bool | None]


def an_undo_descriptor_for(flag: str,
                           *, was_enabled: bool = True,
                           written_at: datetime = ACTION_TIME,
                           service: str | None = None) -> FlagUndo:
    return FlagUndo(
        flag=flag,
        service=service,
        was_enabled=was_enabled,
        environment="production",
        written_at=written_at
    )


def a_plan_of[D](descriptor: D, since: datetime = PLANNED_AT) -> Planned[D]:
    """The change a write is to make, as the write tier worked it out before
    the claim - `descriptor` - and when it read the state it worked it out
    from."""
    return Planned(descriptor=descriptor, since=since)


def a_hypothesis_blaming(failure_mode: FailureMode,
                         subject: str | None = None,
                         faulting_service: str | None = None,
                         *, from_state: str | None = None,
                         to_state: str | None = None) -> Hypothesis:
    return Hypothesis(
        incident_id=DONT_CARE_INCIDENT_ID,
        summary=f"dont care - {failure_mode}",
        failure_mode=failure_mode,
        confidence=0.9,
        supporting_evidence=[],
        subject=subject,
        faulting_service=faulting_service,
        from_state=from_state,
        to_state=to_state
    )


def an_undetermined_hypothesis() -> Hypothesis:
    return Hypothesis(
        incident_id=DONT_CARE_INCIDENT_ID,
        summary="no cause determined",
        failure_mode=None,
        confidence=None,
        supporting_evidence=[]
    )


def an_enabling_of(flag: str, at: str = LATER_IN_THE_WINDOW) -> FlagChange:
    return FlagChange(flag=flag, enabled=True, occurred_at=parse_iso(at), actor=DONT_CARE_ACTOR)


def a_disabling_of(flag: str, at: str = LATER_IN_THE_WINDOW) -> FlagChange:
    return FlagChange(flag=flag, enabled=False, occurred_at=parse_iso(at), actor=DONT_CARE_ACTOR)


def a_change_of_who_gets(flag: str, at: str = LATER_IN_THE_WINDOW,
                         *, before: str = "5% of users",
                         after: str = "everybody") -> AudienceChange:
    return AudienceChange(flag=flag, before=before, after=after, occurred_at=parse_iso(at),
                          actor=DONT_CARE_ACTOR)


def a_deployment() -> ChangeEvent:
    """A revision the platform recorded going out.

    Nothing that reads it here asks which revision, when or who asked for it -
    only that one is there, and that the one reported is the one that came back.
    """
    return ChangeEvent(
        kind=ChangeKind.DEPLOY,
        occurred_at=parse_iso(LATER_IN_THE_WINDOW),
        reference="26f1d7e2c82ce2abff8f9b6424dc226f4f37fed2",
        summary="dont-care-summary"
    )


def an_action_setting(flag: str, *, enabled: bool,
                      service: str | None = None) -> RevertFeatureFlag:
    return RevertFeatureFlag(
        flag=flag,
        service=service,
        enabled=enabled,
        undo_descriptor=FlagUndo(flag=flag, service=service, was_enabled=not enabled)
    )


def an_action_restarting(service: str) -> RestartService:
    """The other kind, which carries no way back and has no field for one."""
    return RestartService(service=service)


def an_admission_of[A: Action](action: A) -> Admitted[A]:
    """`action` as the autonomy policy admits it, for the service it is aimed at.

    What `Mitigator.take` is handed, and made the one way one can be: by asking
    `admit`. The service the action is addressed to is taken as the one that
    alerted, which is always within reach - so every kind Argus has is admitted
    this way, and a case about what the Mitigator does with an admitted action
    is not also a case about the register. A flag nobody said whose it is is
    addressed to nothing, and any alerting service admits it.
    """
    admission = admit(
        action,
        alerting_service=action.service_addressed or DONT_CARE_ALERTING_SERVICE,
        dependencies=[]
    )

    if isinstance(admission, Refusal):
        raise AssertionError(f"Expected [{action}] to be admitted, it was refused: [{admission}].")

    return admission


def a_clock_frozen_at(moment: datetime) -> Callable[[], datetime]:
    """A clock that never reaches any deadline, so a test decides how many
    looks the verification gets by what the metrics say, not by time."""
    return lambda: moment


def a_clock_that_runs_out_after_one_look(moment: datetime) -> Callable[[], datetime]:
    """Reads the action's own instant first, then an hour later - past any
    verification timeout a sane configuration allows."""
    readings = iter([moment])

    def clock() -> datetime:
        return next(readings, moment + timedelta(hours=1))

    return clock


def a_clock_reading_at(start: datetime,
                       *seconds_later: float) -> Callable[[], datetime]:
    """A clock reading `start` first, then each moment that many seconds after
    it, and sticking at the last.

    How a test says when each pass of a wait happened. Offsets rather than
    instants because what the cases here are about is the distance from the
    action - "past the configured wait, inside the one the service's own rhythm
    asks for" is the claim, and written as two timestamps it is a claim the reader
    has to do the arithmetic to see.

    Sticking rather than running out, so a loop that asks once more than the test
    expected gets an answer rather than a `StopIteration` raised three frames
    inside the thing under test.
    """
    moments = [start] + [
        start + timedelta(seconds=offset) for offset in seconds_later
    ]
    readings = iter(moments)

    def clock() -> datetime:
        return next(readings, moments[-1])

    return clock


class AClockSleptOn:
    """A clock that moves only as it is slept on, noting each sleep."""

    def __init__(self, moment: datetime, happened: list[str] | None = None) -> None:
        self._now = moment
        self._happened = happened if happened is not None else []
        self.slept: list[float] = []

    def now(self) -> datetime:
        return self._now

    def sleep(self, seconds: float) -> None:
        self._now += timedelta(seconds=seconds)
        self.slept.append(seconds)
        self._happened.append("slept")


def an_arrival_answering(answers: Sequence[Arrival | None],
                         happened: list[str] | None = None) -> HasArrived:
    """An arrival answering each look in turn, `None` a read that failed - and one asked
    more often than that is a wait that went on too long."""
    left = list(answers)

    def looked() -> Arrival:
        if happened is not None:
            happened.append("looked")

        if not left:
            raise AssertionError("Expected no further look at the change, got one.")

        answer = left.pop(0)

        if answer is None:
            raise ConnectionError("the platform did not answer")

        return answer

    return looked


def metrics_reading(window: list[MetricBucket]) -> MetricsFetcher:
    """A read of the service answering with one window, whichever service and
    rule it was read for - the rule decides which series the read tier adds, and
    the window a test hands in already says which it carries. Both are named
    because the seam is asked for them by name."""
    def read(*, service: str, rule: str | None) -> list[MetricBucket]:
        return window

    return read


def a_window_ending_at_the_action() -> list[MetricBucket]:
    """Calm, then failing, and nothing after the action - the minute it fell
    inside is still in progress."""
    return a_window_of([CALM_RATE] * CALM_MINUTES + [FAILING_RATE] * FAILING_MINUTES)


def a_window_that_never_departed() -> list[MetricBucket]:
    """Calm throughout, with no departure anywhere in it.

    What a stated-onset incident looks like to a rule watching a series: the
    shop is serving, the figures are wrong, and nothing in any of the five
    signals moved. There is no onset in here to find and no recovery to measure
    - which is the whole difficulty, because a window with nothing in it reads
    as a window with nothing wrong.
    """
    return a_window_of([CALM_RATE] * (CALM_MINUTES + FAILING_MINUTES + 2))


def a_recovered_window() -> list[MetricBucket]:
    return a_window_of(
        [CALM_RATE] * CALM_MINUTES + [FAILING_RATE] * FAILING_MINUTES + [CALM_RATE] * 2
    )


def a_window_recovered_before_the_action() -> list[MetricBucket]:
    """Calm, a departure just long enough to be a state, and calm again from
    well before the action.

    A service that came back on its own. The failing minutes end at 11:07 and
    the action's first whole minute is 11:11, so the minute the metrics date the
    recovery at sits three minutes before the minute the verdict is read from -
    which is the only shape that tells the two apart. `a_recovered_window` cannot:
    it comes back at 11:11, the action's own minute, so both answers are the same
    string and a test on it would pass against either rule.
    """
    minutes_it_failed_for = 2
    minutes_well_again = 5

    return a_window_of(
        [CALM_RATE] * CALM_MINUTES
        + [FAILING_RATE] * minutes_it_failed_for
        + [CALM_RATE] * minutes_well_again
    )


def a_still_failing_window() -> list[MetricBucket]:
    return a_window_of(
        [CALM_RATE] * CALM_MINUTES + [FAILING_RATE] * (FAILING_MINUTES + 2)
    )


def a_window_that_keeps_flapping() -> list[MetricBucket]:
    """A service departing one minute in five and never persisting.

    The window no picked wait can be right about. Every departure here is a
    single minute, so nothing in it stays departed long enough to give the
    incident a level, and the four clear minutes between departures occur twice -
    which is what makes them a rhythm rather than a recovery. One clear minute
    proves nothing about this service: it has twice been exactly that well and
    gone back.

    Two whole cycles and then a third departure, because a gap has to recur
    before it may be read at all. One cycle is a window asking for a single clear
    minute, which is this shape with the flap taken out of it.
    """
    return a_window_of(
        [CALM_RATE] * CALM_MINUTES
        + [FAILING_RATE, CALM_RATE, CALM_RATE, CALM_RATE, CALM_RATE] * 2
        + [FAILING_RATE]
    )


def a_window_where_memory_was_reclaimed() -> list[MetricBucket]:
    """A leak, and then a restart that actually happened.

    The heap climbed with the incident and is back at the baseline after the
    action, which is what a new process looks like from the outside.
    """
    return a_window_of(
        error_rates=[CALM_RATE] * CALM_MINUTES
        + [FAILING_RATE] * FAILING_MINUTES
        + [CALM_RATE] * 2,
        memory_bytes=[CALM_MEMORY_BYTES] * CALM_MINUTES
        + [LEAKING_MEMORY_BYTES] * FAILING_MINUTES
        + [CALM_MEMORY_BYTES] * 2
    )


def a_window_where_memory_never_fell() -> list[MetricBucket]:
    """A leak whose symptoms eased and whose heap did not.

    The window a restart that was accepted and never happened produces: the
    traffic that was failing has moved on, so errors and latency read healthy
    again, while the process that has been accumulating since before the
    incident is still the process serving. Judged on symptoms alone this
    confirms; judged on all three signals it does not.
    """
    return a_window_of(
        error_rates=[CALM_RATE] * CALM_MINUTES
        + [FAILING_RATE] * FAILING_MINUTES
        + [CALM_RATE] * 2,
        memory_bytes=[CALM_MEMORY_BYTES] * CALM_MINUTES
        + [LEAKING_MEMORY_BYTES] * (FAILING_MINUTES + 2)
    )


def a_window_of(error_rates: list[float],
                memory_bytes: list[int] | None = None) -> list[MetricBucket]:
    """A window whose minutes read as the rates given, one minute each.

    Memory is flat at the baseline unless a caller says otherwise, because most
    windows here are flag scenarios: the fault moves the error rate and leaves
    the shop's heap where it was. A leak is the case that has to say otherwise,
    and it says so by handing a reading per minute.
    """
    dont_care_volume = 1000
    dont_care_started_at = WINDOW_START.timestamp()
    memory = memory_bytes or [CALM_MEMORY_BYTES] * len(error_rates)

    return [
        MetricBucket(
            bucket_id=WINDOW_START + timedelta(minutes=offset),
            error_rate=error_rate,
            p50_ms=CALM_P50_MS,
            p95_ms=CALM_P95_MS,
            p99_ms=CALM_P99_MS,
            request_volume=dont_care_volume,
            memory_used_bytes=memory_used,
            process_start_time_seconds=dont_care_started_at,
            cpu_used_cores=0.77,
            cpu_limit_cores=3.0
        )
        for offset, (error_rate, memory_used) in enumerate(
            zip(error_rates, memory, strict=True)
        )
    ]


def a_window_of_minutes(readings: dict[int, float]) -> list[MetricBucket]:
    """A window with only the minutes named in it, keyed by offset from the start.

    The other window builders take a rate per consecutive minute, which cannot
    express a window with a hole in it - and a hole is the whole of what a
    monitoring blind spot looks like from here. So the minutes are given by offset
    and the ones left out are genuinely absent, rather than present at zero.
    """
    return [
        bucket
        for offset, bucket in enumerate(
            a_window_of([readings.get(minute, 0.0) for minute in range(max(readings) + 1)])
        )
        if offset in readings
    ]


def a_window_that_stops_at_the_onset() -> list[MetricBucket]:
    """Calm minutes, and then nothing at all - the rows simply stop.

    Every minute from the onset onwards is missing, the action included, so
    nothing in this window says anything about the service after the onset. It is
    not a service that was watched and stayed bad; it is a service nobody saw.
    """
    return a_window_of_minutes({minute: CALM_RATE for minute in range(CALM_MINUTES)})


def a_window_whose_readings_return_at(rate: float) -> list[MetricBucket]:
    """Calm minutes, a dark stretch over the incident, and readings again after.

    The two minutes at the end are the first anybody has seen since the onset,
    which is what a restored telemetry pipeline looks like from the outside. The
    rate they carry is the caller's, because the whole question is whether the
    verdict turns on it.
    """
    returned = CALM_MINUTES + FAILING_MINUTES
    return a_window_of_minutes(
        {minute: CALM_RATE for minute in range(CALM_MINUTES)}
        | {returned: rate, returned + 1: rate}
    )


def wanted_all_along() -> StillWanted:
    """A walk nobody stops, however often it is asked."""
    still_wanted: MagicMock = create_autospec(StillWanted, instance=True, return_value=True)

    return still_wanted


def nobody_wants_it_any_more() -> StillWanted:
    """A walk somebody stopped while it was waiting - wanted when its action
    was taken, and withdrawn from the first look at the service onwards."""
    asked: list[bool] = []

    def still_wanted() -> bool:
        wanted = not asked
        asked.append(wanted)
        return wanted

    return still_wanted


def nobody_wanted_it_before_it_was_taken() -> StillWanted:
    """A walk somebody stopped between choosing its action and taking it."""
    def still_wanted() -> bool:
        return False

    return still_wanted


def nobody_changed_it() -> WhetherOthersChangedIt:
    """The provider's record shows nothing after Argus's own write."""
    def changed_from_outside(_service: str | None, _flag: str, _since: datetime) -> bool | None:
        return False

    return changed_from_outside


def somebody_changed_it() -> WhetherOthersChangedIt:
    """Somebody other than Argus is recorded as having changed the flag since.

    What the flag currently reads is deliberately not part of this: it may well
    still read as what Argus wrote, because the provider evaluates from a cache
    and the change that matters is the newest thing there is.
    """
    def changed_from_outside(_service: str | None, _flag: str, _since: datetime) -> bool | None:
        return True

    return changed_from_outside


def nobody_can_say() -> WhetherOthersChangedIt:
    """The provider could not be asked, so neither answer is available."""
    def changed_from_outside(_service: str | None, _flag: str, _since: datetime) -> bool | None:
        return None

    return changed_from_outside


def the_writes(**calls: Callable[..., Any]) -> MagicMock:
    """The write tier as what performs a mitigation, each call named answered by
    the stand-in handed over for it.

    The port itself autospecced, so a call it does not have cannot be named and
    one asked with the wrong number of things fails. What is not named here is a
    spy nobody wired. The calls every kind shares are told apart by the kind's row
    they are asked with, so a stand-in for one is built for a row
    (`a_call_answering`), and refuses to be asked through any other: a case that
    quietly performed the wrong kind of action fails on that call.

    Whether a change still stands is the one question answered though nobody named
    it, as still Argus's: it is asked before every verdict, and that answer is the
    one under which the verdict is drawn, so a case about a verdict need not name it.
    """
    still_stands = ChangeFound(still_argus_s=True)
    answered_though_nobody_named_them: dict[str, Callable[..., Any]] = {
        "still_argus_s": create_autospec(PerformingWrites, instance=True).still_argus_s,
        "flag_still_argus_s": create_autospec(PerformingWrites, instance=True).flag_still_argus_s
    }
    for asked in answered_though_nobody_named_them.values():
        cast(MagicMock, asked).return_value = still_stands

    return _asked_through(create_autospec(PerformingWrites, instance=True),
                          answered_though_nobody_named_them | calls)


def the_way_back(**calls: Callable[..., Any]) -> MagicMock:
    """The write tier as what puts a change back: `the_writes`, for the other
    moment.

    Two calls answer though nobody named them, each a question rather than a
    write. `was_flag_changed_by_others_since`: a spy's answer is a truthy mock,
    which reads as somebody having changed the flag. Unnamed, it answers that
    nobody did - the one answer under which a flag's undo goes on to write, so a
    case about that write need not name the question it is not about. And `plan`,
    whose plan the write is handed: unnamed, it plans the flag it is asked about
    (`a_flag_planner`), so a case about the write reads the flag it wrote off the
    plan it was handed.
    """
    answered_though_nobody_named_them: dict[str, Callable[..., Any]] = {
        "plan": a_flag_planner(),
        "was_flag_changed_by_others_since": nobody_changed_it()
    }

    return _asked_through(create_autospec(PuttingBack, instance=True),
                          answered_though_nobody_named_them | calls)


def _asked_through(tier: MagicMock, calls: dict[str, Callable[..., Any]]) -> MagicMock:
    for name, answered_by in calls.items():
        if not hasattr(tier, name):
            raise AssertionError(f"Expected one of the tier's calls, got [{name}].")

        setattr(tier, name, answered_by)

    return tier


def a_call_answering(its: KindsRow[Any, Any], answer: object) -> MagicMock:
    """One of the write tier's calls over a kind's row, answering `answer` for the
    kind whose row is `its`."""
    def answering(asked_through: KindsRow[Any, Any], dont_care_handed: object, /) -> object:
        _refuse_another_kind_s(asked_through, its)

        return answer

    return _a_call_over_a_row(answering)


def a_call_raising(its: KindsRow[Any, Any], failure: BaseException) -> MagicMock:
    """One of the write tier's calls over a kind's row, raising `failure` for the
    kind whose row is `its`."""
    def raising(asked_through: KindsRow[Any, Any], dont_care_handed: object, /) -> object:
        _refuse_another_kind_s(asked_through, its)

        raise failure

    return _a_call_over_a_row(raising)


def _a_call_over_a_row(asked: Callable[..., object]) -> MagicMock:
    """A stand-in for any of the calls handed a kind's row and one thing beside
    it: they are asked alike, so one of them is the spec for all."""
    call: MagicMock = create_autospec(PuttingBack, instance=True).make
    call.side_effect = asked

    return call


def _refuse_another_kind_s(asked_through: KindsRow[Any, Any],
                           its: KindsRow[Any, Any]) -> None:
    """Fails the case itself rather than raising to whoever asked: an undo reads
    whatever a call of the tier's raises as a put-back that failed."""
    if asked_through is not its:
        pytest.fail(
            f"Expected the tier asked through the row of [{its.make.name}], got the row of "
            f"[{asked_through.make.name}]."
        )


def a_flag_planner() -> MagicMock:
    """The write tier planning whichever flag it is asked to put in a state: the
    flag held in the other state, read at `PLANNED_AT`."""
    def planning(its: KindsRow[Any, Any], asked: OnAFlag, /) -> Planned[FlagUndo]:
        _refuse_another_kind_s(its, FLAG_CHANGES)

        return a_plan_of(FlagUndo(flag=asked.flag, service=asked.service,
                                  was_enabled=not asked.enabled))

    return _a_call_over_a_row(planning)


def a_discard_removing(entries: int) -> MagicMock:
    """A store answering that this many of the keys it was named existed.

    The figure is the store's and not the caller's, which is the whole reason a
    discard can be confirmed from its own answer. A stand-in echoing back the
    number of keys asked for would make every discard look complete, including
    the one that removed nothing.
    """
    discarding: MagicMock = create_autospec(PerformingWrites, instance=True).discard_cache_entries
    discarding.return_value = CacheEntriesDiscarded(discarded=entries)

    return discarding


def an_undo_nobody_calls() -> MagicMock:
    """The way back, wired but not exercised.

    For the cases about an action that was confirmed, withdrawn, or never taken at
    all - none of which put anything back. Required rather than defaulted on the
    `Mitigator`, because the root that builds one always has one: the binding its
    withdrawal path shares, and a default composed here would be a second assembly
    of an undo for a case to exercise instead of the one that runs.
    """
    undo: MagicMock = create_autospec(UndoChange, instance=True)

    return undo


def an_undo_that_put_it_back(subject: str = DONT_CARE_FLAG) -> MagicMock:
    """The way back, wired and answering as the real one does.

    For a case whose action is refuted rather than confirmed. There the walk
    does put the change back, so the undo is called and its answer is read -
    which `an_undo_nobody_calls` cannot serve, whatever its name suggests: an
    autospec with no answer configured returns a `MagicMock`, and until the
    outcome was matched exhaustively that mock reached the restore's own
    sentence and was narrated as a change written back.

    `RESTORED` because these cases are about what the watching saw, not about
    what the undo found. A case that is about the undo builds the real one.
    """
    undo: MagicMock = create_autospec(UndoChange, instance=True)
    undo.return_value = UndoAttempt(
        subject=subject,
        outcome=Undone.RESTORED,
        detail=f"flag [{subject}] was put back"
    )

    return undo


def an_undo_putting_flags_back(
    set_state: MagicMock,
    changed_from_outside: WhetherOthersChangedIt
) -> UndoChange:
    """The undo a flag's case needs: the real one, over the setter under test.

    `undo_change` itself rather than a mock of it, because what these cases are
    about is the conditional write it performs - that a flag nobody touched is put
    back and one somebody changed is left as found. A stand-in would assert only
    that something was called.

    The deployment platform's put-back is a spy: no flag case reaches one.
    """
    return partial(
        undo_change,
        putting_back=the_way_back(
            make=set_state, was_flag_changed_by_others_since=changed_from_outside
        )
    )

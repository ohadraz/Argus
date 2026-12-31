"""That a restart is judged by the minutes its new pods served, asked of the Mitigator
whole: a service whose pods are replaced one at a time and are slow to start, its
metrics and its rollout read as they stand on a clock that moves only as it is slept on."""

from __future__ import annotations

from datetime import datetime, timedelta
from unittest.mock import create_autospec

import pytest
from anomaly import AnomalyThresholds
from argus_testkit import Scenario, as_handed
from core import new_id, the_minute
from evidence_contract import MetricBucket, RolloutProgress
from incident_events import Publisher
from mitigation import IncidentWaitedOn, Mitigator, Verdict, arrival_of
from mitigation.settings import MitigationSettings
from mitigation.tier_ports import RuleReader
from mitigation_contract import RestartedService, UndoDescriptor

from mitigation_test.framework.assertions import the_verdict_is
from mitigation_test.framework.attempts import a_measured_onset
from mitigation_test.framework.builders import (
    CALM_RATE,
    FAILING_RATE,
    WINDOW_START,
    AClockSleptOn,
    a_window_of,
    an_action_restarting,
    an_admission_of,
    an_undo_nobody_calls,
    the_writes,
    wanted_all_along,
)

_SOME_SERVICE = "kukibuki-service"
_A_MINUTE = timedelta(minutes=1)
# Calm for longer than the incident lasts, the wait for the pods included: what is usual
# for the service is read off it.
_THE_ONSET = WINDOW_START + timedelta(minutes=30)
_RESTARTED_AT = _THE_ONSET + timedelta(minutes=4, seconds=30)
_THE_MINUTE_IN_PROGRESS_IS_REPORTED = 0
_LONGER_THAN_THE_PODS_TAKE = timedelta(minutes=10)


class _AServiceSlowToStart:
    """A service failing on every pod made before its restart, and on none made since.

    Its pods are replaced one at a time: the next is made once the last one serves, and
    each serves `seconds_to_serve` after it is made. The first is made as the restart is
    asked for, which is when the write tier answers."""

    def __init__(self, clock: AClockSleptOn, *, pods: int, seconds_to_serve: int) -> None:
        self._clock = clock
        self._pods = pods
        self._each_serves_after = timedelta(seconds=seconds_to_serve)
        self._restarted_at: datetime | None = None

    def restart(self, service: str) -> RestartedService:
        self._restarted_at = self._clock.now()

        return RestartedService(service=service,
                                process_start_time_seconds=self._restarted_at.timestamp())

    def rollout(self, service: str, /) -> RolloutProgress:
        new = self._new_pods_serving_at(self._clock.now())
        being_made = 1 if new < self._pods else 0

        return RolloutProgress(replicas_wanted=self._pods,
                               replicas_serving=self._pods + being_made,
                               replicas_updated=new + being_made,
                               replicas_unavailable=being_made)

    def metrics(self, *, service: str, rule: str | None) -> list[MetricBucket]:
        minutes = (the_minute(self._clock.now()) - WINDOW_START) // _A_MINUTE

        return a_window_of([self._failing_in(WINDOW_START + minute * _A_MINUTE)
                            for minute in range(minutes)])

    def _failing_in(self, minute: datetime) -> float:
        """The share of a minute's requests that failed, by the pods serving as it began."""
        if minute < _THE_ONSET:
            return CALM_RATE

        still_old = 1 - self._new_pods_serving_at(minute) / self._pods

        return CALM_RATE + (FAILING_RATE - CALM_RATE) * still_old

    def _new_pods_serving_at(self, moment: datetime) -> int:
        if self._restarted_at is None or moment < self._restarted_at:
            return 0

        return min(self._pods, (moment - self._restarted_at) // self._each_serves_after)


@pytest.mark.component
def test_a_restart_that_works_is_confirmed_however_long_its_pods_take_to_serve() -> None:
    # Three minutes until the last pod is replaced. Judged from the first one made, the
    # service is still failing when the verdict falls due, and the restart that ends the
    # incident is refuted.
    clock = AClockSleptOn(_RESTARTED_AT)
    waiting_on = IncidentWaitedOn(incident_id=new_id(), service=_SOME_SERVICE,
                                  still_wanted=wanted_all_along(), onset=_THE_ONSET,
                                  incident_began=a_measured_onset(_THE_ONSET), rule=None)

    Scenario() \
        .given(
            service := _AServiceSlowToStart(clock, pods=3, seconds_to_serve=60),
            mitigator := Mitigator(
                settings=as_handed(MitigationSettings)(
                    mitigation_verification_timeout_seconds=(
                        _LONGER_THAN_THE_PODS_TAKE.total_seconds()
                    )
                ),
                metrics_reporting_lag_minutes=_THE_MINUTE_IN_PROGRESS_IS_REPORTED,
                thresholds=AnomalyThresholds(deviations_from_baseline=3.0,
                                             persistence_minutes=2,
                                             recovery_fraction_of_the_rise=0.8),
                fetch_metrics=service.metrics,
                read_rule=create_autospec(RuleReader, instance=True),
                arrivals=lambda action, /: arrival_of(action, rollouts=service.rollout),
                writes=the_writes(restart_service=service.restart),
                undo=an_undo_nobody_calls(),
                publisher=create_autospec(Publisher, instance=True),
                now=clock.now,
                sleep=clock.sleep
            )
        ) \
        .when(
            lambda: mitigator.take(
                an_admission_of(an_action_restarting(_SOME_SERVICE)),
                plan=None,
                acted_from=_RESTARTED_AT,
                waiting_on=waiting_on,
                change_made=_dont_care_change_made,
                put_back_owed=_dont_care_put_back_owed
            )
        ) \
        .then(
            the_verdict_is(Verdict.CONFIRMED)
        )


def _dont_care_change_made(dont_care_way_back: UndoDescriptor | None) -> None:
    """Told of a change made, which this case is not about."""


def _dont_care_put_back_owed(dont_care_finding: str) -> None:
    """Told of a put-back owed, which a restart never leaves."""

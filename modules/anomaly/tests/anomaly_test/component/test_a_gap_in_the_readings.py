"""That minutes nobody read change no answer of the package's, asked of every judgement it
makes of a window: read whole, and with a gap inside the incident in the readings of the
one figure it is seen in - the CPU a rule pages on, or the memory in use."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from datetime import datetime
from typing import NamedTuple

import pytest
from anomaly import (
    find_back_to_normal,
    find_onset,
    find_recovery,
    has_a_departure_in_it,
    has_been_clear_since,
    has_recovered_in_part_since,
    has_recovered_since,
    minutes_a_recovery_must_hold,
    minutes_to_wait_for_a_recovery,
    persists_above_its_calm,
    rises_above_its_calm,
    where_the_level_was_left,
    where_the_rules_line_was_passed,
)
from argus_testkit import Scenario, the_answer_was
from evidence_contract import MetricBucket, RuleLine

from anomaly_test.framework.anomaly import (
    CALM_ERROR_RATE,
    DEFAULT_THRESHOLDS,
    a_window_of,
    a_window_paged_on_the_cpu,
)

_THE_RULES_LINE = RuleLine(at=0.8, fires_on_it=False)
_CALM = 0.3
_UP = 0.95
_A_FLAP = [_UP, _UP, _CALM]
_MINUTES_OF_A_GAP = 25
_A_GIGABYTE = 1024**3


class _AnIncident(NamedTuple):
    """One figure of a window, an incident in it, and an action taken in its last minutes."""

    calm: list[float]
    before_the_action: list[float]
    since: list[float]
    # Where in the minutes before the action the gap begins.
    unread_from: int
    # The window that reads these of the figure the incident is seen in.
    a_window_reading: Callable[[Sequence[float | None]], list[MetricBucket]]

    def whole(self) -> list[MetricBucket]:
        return self.a_window_reading(self._readings())

    def with_a_gap(self) -> list[MetricBucket]:
        begins = len(self.calm) + self.unread_from
        gap = range(begins, begins + _MINUTES_OF_A_GAP)

        return self.a_window_reading(
            [None if minute in gap else used for minute, used in enumerate(self._readings())]
        )

    def _readings(self) -> list[float]:
        return [*self.calm, *self.before_the_action, *self.since]

    def judged(self, window: Sequence[MetricBucket]) -> dict[str, datetime | bool | int | None]:
        """Every judgement the package makes of `window`, by name."""
        lines = DEFAULT_THRESHOLDS
        began = window[len(self.calm)].bucket_id
        acted_in = len(self.calm) + len(self.before_the_action) - 1
        the_action, since = window[acted_in].bucket_id, window[acted_in + 1].bucket_id

        return {
            "onset": find_onset(window, lines),
            "the level left": where_the_level_was_left(window, lines),
            "the line passed": where_the_rules_line_was_passed(window, lines),
            "a departure": has_a_departure_in_it(window, lines),
            "persists": persists_above_its_calm(window, lines, onset=began),
            "rises": rises_above_its_calm(window, lines, onset=began),
            "to hold": minutes_a_recovery_must_hold(window, lines, onset=began),
            "to wait": minutes_to_wait_for_a_recovery(window, lines, onset=began),
            "recovered": has_recovered_since(window, since, lines, onset=began),
            "recovered in part": has_recovered_in_part_since(window, since, lines, onset=began,
                                                             acted_in=the_action),
            "clear": has_been_clear_since(window, since, lines, onset=began),
            "over from": find_recovery(window, lines, since=began),
            "back to normal": find_back_to_normal(window, lines, since=since, onset=began)
        }


def _paged_on_the_cpu(readings: Sequence[float | None]) -> list[MetricBucket]:
    return a_window_paged_on_the_cpu(readings, _THE_RULES_LINE)


def _seen_in_the_memory_alone(readings: Sequence[float | None]) -> list[MetricBucket]:
    return [
        bucket.model_copy(update={
            "memory_used_bytes": int(reading * _A_GIGABYTE) if reading is not None else None
        })
        for bucket, reading in zip(a_window_of([CALM_ERROR_RATE] * len(readings)), readings,
                                   strict=True)
    ]


@pytest.mark.component
@pytest.mark.parametrize("a_window_reading", [
    pytest.param(_paged_on_the_cpu, id="in-the-cpu-a-rule-pages-on"),
    pytest.param(_seen_in_the_memory_alone, id="in-the-memory")
])
@pytest.mark.parametrize("since", [
    pytest.param(_A_FLAP * 6, id="and-it-goes-on"), pytest.param([_CALM] * 18, id="and-it-ends")
])
@pytest.mark.parametrize(("calm", "before_the_action", "unread_from"), [
    pytest.param([_CALM] * 200, _A_FLAP * 40, 60, id="a-flap-unread-after-a-good-minute"),
    pytest.param([_CALM] * 200, _A_FLAP * 40, 59, id="a-flap-unread-after-a-bad-minute"),
    pytest.param([_CALM] * 200, [_UP] * 120, 60, id="up-throughout"),
    pytest.param([_CALM] * 60, [_UP] * 240, 90, id="up-for-most-of-the-window")
])
def test_a_gap_in_the_readings_changes_no_judgement(
    calm: list[float], before_the_action: list[float], unread_from: int, since: list[float],
    a_window_reading: Callable[[Sequence[float | None]], list[MetricBucket]]
) -> None:
    an_incident = _AnIncident(calm, before_the_action, since, unread_from, a_window_reading)

    Scenario() \
        .given(an_incident) \
        .when(lambda: an_incident.judged(an_incident.with_a_gap())) \
        .then(the_answer_was(an_incident.judged(an_incident.whole())))

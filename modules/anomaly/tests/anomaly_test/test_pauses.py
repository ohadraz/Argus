from __future__ import annotations

import pytest
from anomaly.pauses import clear_minutes_a_recovery_has_to_show
from argus_testkit import Scenario, the_answer_was

from anomaly_test.framework.anomaly import DEFAULT_THRESHOLDS

# A window's minutes as they are read off it: a hash departed, and a dot is clear.
_DEPARTED = "#"


@pytest.mark.unit
@pytest.mark.parametrize(("minutes", "clear_minutes"), [
    pytest.param("....######", 1, id="it-never-paused"),
    pytest.param("....##...##", 1, id="a-pause-taken-once"),
    pytest.param("....##...##...##", 4, id="a-pause-taken-twice"),
    pytest.param("....##.##.##...##...##", 4, id="the-longest-of-those-taken-twice"),
    pytest.param("....#..#..#", 3, id="single-minutes-alone"),
    pytest.param("#......#......#" + "." * 20 + "######", 1, id="strays-of-the-calm-before-it")
])
def test_a_recovery_has_to_outlast_the_longest_pause_the_incident_took_twice(
    minutes: str, clear_minutes: int
) -> None:
    departures = [minute == _DEPARTED for minute in minutes]
    the_last_minute = len(departures) - 1

    Scenario() \
        .given(departures) \
        .when(lambda: clear_minutes_a_recovery_has_to_show(departures, DEFAULT_THRESHOLDS,
                                                           began=the_last_minute)) \
        .then(the_answer_was(clear_minutes))

"""How far the log entries read reach into a stretch the metrics did not cover."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from argus_testkit import Scenario, the_answer_was
from postmortem_writing.log_reach import the_last_minute_logged_inside

from postmortem_writing_test.framework.builders import a_log_of

SOME_ERROR = "ERROR io-shop: account page request failed - ZeroDivisionError at spend_summary.py:47"
SOME_RATE = "WARN io-shop: account page error rate at {}% over the last minute"


@pytest.mark.unit
def test_the_last_minute_logged_inside_a_stretch_is_its_latest_stamp() -> None:
    # How far the logs reach into a stretch, which naming what reached in does
    # not say: told only which, a model wrote that the logs ran up to the alert
    # and that nothing was known after the onset. The latest stamp rather than
    # the last line, since lines are not read in the order they were logged;
    # and the minute, not the second, since a line is stamped with the whole
    # of its minute.
    some_lines = [f"2026-10-11T23:37:00Z {SOME_RATE.format('1.50')}",
                  f"2026-10-11T23:43:30Z {SOME_ERROR}",
                  f"2026-10-11T23:41:00Z {SOME_RATE.format('24.00')}"]

    Scenario() \
        .given(
            the_stretch_began := datetime(2026, 10, 11, 23, 40, tzinfo=UTC)
        ) \
        .when(
            lambda: the_last_minute_logged_inside(a_log_of(*some_lines), the_stretch_began)
        ) \
        .then(
            the_answer_was(datetime(2026, 10, 11, 23, 43, tzinfo=UTC))
        )


@pytest.mark.unit
def test_a_stretch_no_line_was_logged_inside_has_no_last_minute() -> None:
    Scenario() \
        .given(
            some_lines := [f"2026-10-11T23:37:00Z {SOME_ERROR}"]
        ) \
        .when(
            lambda: the_last_minute_logged_inside(a_log_of(*some_lines),
                                                  datetime(2026, 10, 11, 23, 40, tzinfo=UTC))
        ) \
        .then(
            the_answer_was(None)
        )


@pytest.mark.unit
def test_a_line_logged_at_or_after_where_a_stretch_ended_is_not_inside_it() -> None:
    # A stretch the metrics did not cover ends where they resumed, and a line
    # logged once they had is the service measured again, not seen through its
    # logs alone. By the instant its stamp names: the minute they resumed in
    # holds lines from either side of it.
    some_lines = [f"2026-10-11T23:41:00Z {SOME_RATE.format('1.50')}",
                  f"2026-10-11T23:43:00Z {SOME_ERROR}",
                  f"2026-10-11T23:43:30Z {SOME_RATE.format('24.00')}",
                  f"2026-10-11T23:45:00Z {SOME_ERROR}"]

    Scenario() \
        .given(
            the_stretch_ended := datetime(2026, 10, 11, 23, 43, 20, tzinfo=UTC)
        ) \
        .when(
            lambda: the_last_minute_logged_inside(a_log_of(*some_lines),
                                                  datetime(2026, 10, 11, 23, 40, tzinfo=UTC),
                                                  the_stretch_ended)
        ) \
        .then(
            the_answer_was(datetime(2026, 10, 11, 23, 43, tzinfo=UTC))
        )

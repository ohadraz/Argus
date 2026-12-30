"""What the windows evidence is read over must agree about.

The windows that have to admit each other are checked in one place, because no
individual field can check a relationship: the log ceiling admits the window the
read tier derives for itself, and the metrics and the changes are looked for
further back than any log. And what is served of a log window wider than its
ceiling, which the read tier and the Investigator go by alike.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from argus_testkit import (
    Assertion,
    Scenario,
    all_of,
    an_error_was_raised,
    as_handed,
    attempting,
    the_answer_was,
    the_error_mentioned,
)
from evidence_contract import EvidenceWindows, Window
from pydantic import ValidationError

# The change lookback's bound as `EvidenceWindows` declares it, mirrored rather
# than read off the field: where the line is drawn is the claim.
THE_CHANGE_LOOKBACK_FLOOR = 0  # change_lookback_minutes: gt
THE_REPORTING_LAG_FLOOR = 0  # metrics_reporting_lag_minutes: ge


@pytest.mark.unit
def test_a_max_log_window_narrower_than_the_derived_window_is_rejected() -> None:
    # The ceiling has to admit the window the server derives for itself, or
    # `get_log_lines` hands out a 40-minute derived window while refusing a
    # 40-minute explicit one.
    Scenario() \
        .given(
            some_lookback_minutes := 30,
            some_lookahead_minutes := 10,
            too_narrow_max_window := 30 + 10 - 1,
            dont_care_metrics_window_minutes := 360
        ) \
        .when(
            attempting(
                lambda: as_handed(EvidenceWindows)(
                    log_initial_lookback_minutes=some_lookback_minutes,
                    log_initial_lookahead_minutes=some_lookahead_minutes,
                    log_max_window_minutes=too_narrow_max_window,
                    metrics_window_minutes=dont_care_metrics_window_minutes
                )
            )
        ) \
        .then(
            all_of(
                an_error_was_raised(ValidationError),
                the_error_mentioned("log_max_window_minutes")
            )
        )


@pytest.mark.unit
def test_a_metrics_window_narrower_than_the_max_log_window_is_rejected() -> None:
    # Metrics exist to locate an onset the log budget may not reach. A metrics
    # window no wider than the logs' can only confirm what the logs showed.
    Scenario() \
        .given(
            some_max_log_window_minutes := 180,
            some_lookback_minutes := 30,
            some_lookahead_minutes := 10,
            too_narrow_metrics_window := 180 - 1
        ) \
        .when(
            attempting(
                lambda: as_handed(EvidenceWindows)(
                    log_initial_lookback_minutes=some_lookback_minutes,
                    log_initial_lookahead_minutes=some_lookahead_minutes,
                    log_max_window_minutes=some_max_log_window_minutes,
                    metrics_window_minutes=too_narrow_metrics_window
                )
            )
        ) \
        .then(
            all_of(
                an_error_was_raised(ValidationError),
                the_error_mentioned("metrics_window_minutes")
            )
        )


@pytest.mark.unit
def test_a_max_log_window_exactly_matching_the_derived_window_is_accepted() -> None:
    # The boundary the rejection above is drawn at. Equal is admitted: the
    # derived window fits, exactly, and nothing was withheld.
    Scenario() \
        .given(
            some_lookback_minutes := 30,
            some_lookahead_minutes := 10,
            max_window_exactly_the_derived_window := 30 + 10,
            dont_care_metrics_window_minutes := 360
        ) \
        .when(
            lambda: as_handed(EvidenceWindows)(
                log_initial_lookback_minutes=some_lookback_minutes,
                log_initial_lookahead_minutes=some_lookahead_minutes,
                log_max_window_minutes=max_window_exactly_the_derived_window,
                metrics_window_minutes=dont_care_metrics_window_minutes
            )
        ) \
        .then(
            _it_kept("log_max_window_minutes",
                     max_window_exactly_the_derived_window)
        )


@pytest.mark.unit
def test_a_non_positive_change_lookback_is_rejected() -> None:
    # A zero-length change window can contain no change, so the channel could
    # only ever report "nothing changed" - the answer it exists to stop Argus
    # giving for the wrong reason.
    Scenario() \
        .given(
            a_change_lookback_that_can_hold_nothing := THE_CHANGE_LOOKBACK_FLOOR
        ) \
        .when(
            attempting(
                lambda: as_handed(EvidenceWindows)(
                    change_lookback_minutes=a_change_lookback_that_can_hold_nothing
                )
            )
        ) \
        .then(
            all_of(
                an_error_was_raised(ValidationError),
                the_error_mentioned("change_lookback_minutes")
            )
        )


@pytest.mark.unit
def test_a_change_lookback_of_one_minute_is_accepted() -> None:
    # The boundary the rejection above is drawn at, from the side a deployment
    # may choose. Only a log ceiling narrower than it lets a one-minute
    # lookback be wider than the ceiling, so every window is nothing - the one
    # configuration in which the field's own bound is the only one that
    # binds.
    Scenario() \
        .given(
            windows_of_nothing := THE_CHANGE_LOOKBACK_FLOOR,
            a_metrics_window_wider_than_them := THE_CHANGE_LOOKBACK_FLOOR + 1,
            a_change_lookback_of_one_minute := THE_CHANGE_LOOKBACK_FLOOR + 1
        ) \
        .when(
            lambda: as_handed(EvidenceWindows)(
                log_initial_lookback_minutes=windows_of_nothing,
                log_initial_lookahead_minutes=windows_of_nothing,
                log_max_window_minutes=windows_of_nothing,
                metrics_window_minutes=a_metrics_window_wider_than_them,
                change_lookback_minutes=a_change_lookback_of_one_minute
            )
        ) \
        .then(
            _it_kept("change_lookback_minutes", a_change_lookback_of_one_minute)
        )


@pytest.mark.unit
def test_a_change_lookback_no_wider_than_the_log_ceiling_is_rejected() -> None:
    # Change events exist to surface a cause the logs cannot reach. A change
    # window no wider than the log ceiling can only ever repeat what the log
    # window already showed.
    Scenario() \
        .given(
            some_max_log_window_minutes := 180,
            some_lookback_minutes := 30,
            some_lookahead_minutes := 10,
            dont_care_metrics_window_minutes := 360,
            too_narrow_change_lookback := 180
        ) \
        .when(
            attempting(
                lambda: as_handed(EvidenceWindows)(
                    log_initial_lookback_minutes=some_lookback_minutes,
                    log_initial_lookahead_minutes=some_lookahead_minutes,
                    log_max_window_minutes=some_max_log_window_minutes,
                    metrics_window_minutes=dont_care_metrics_window_minutes,
                    change_lookback_minutes=too_narrow_change_lookback
                )
            )
        ) \
        .then(
            all_of(
                an_error_was_raised(ValidationError),
                the_error_mentioned("change_lookback_minutes")
            )
        )


@pytest.mark.unit
def test_a_source_that_reports_a_minute_before_it_ends_is_refused() -> None:
    # It would report a minute that has not happened.
    below_nothing = THE_REPORTING_LAG_FLOOR - 1

    Scenario() \
        .given(
            below_nothing
        ) \
        .when(
            attempting(
                lambda: as_handed(EvidenceWindows)(metrics_reporting_lag_minutes=below_nothing)
            )
        ) \
        .then(
            all_of(
                an_error_was_raised(ValidationError),
                the_error_mentioned("metrics_reporting_lag_minutes")
            )
        )


@pytest.mark.unit
def test_a_source_that_reports_the_minute_in_progress_is_kept() -> None:
    # As the Target Environment's stand-in does.
    Scenario() \
        .given(
            THE_REPORTING_LAG_FLOOR
        ) \
        .when(
            lambda: as_handed(EvidenceWindows)(
                metrics_reporting_lag_minutes=THE_REPORTING_LAG_FLOOR
            )
        ) \
        .then(
            _it_kept("metrics_reporting_lag_minutes", THE_REPORTING_LAG_FLOOR)
        )


@pytest.mark.unit
def test_a_log_window_wider_than_the_ceiling_is_served_its_end() -> None:
    # The end is the half certainly inside the incident, so what is not served is
    # what was asked for before it.
    some_windows = as_handed(EvidenceWindows)(log_max_window_minutes=180)
    some_end = datetime(2026, 8, 29, 22, 15, tzinfo=UTC)
    the_widest_served = timedelta(minutes=some_windows.log_max_window_minutes)

    Scenario() \
        .given(
            a_start_a_minute_too_early := some_end - the_widest_served - timedelta(minutes=1)
        ) \
        .when(
            lambda: some_windows.the_log_window_served(
                Window(start=a_start_a_minute_too_early, end=some_end)
            )
        ) \
        .then(
            the_answer_was(Window(start=some_end - the_widest_served, end=some_end))
        )


@pytest.mark.unit
def test_a_log_window_no_wider_than_the_ceiling_is_served_whole() -> None:
    some_windows = as_handed(EvidenceWindows)(log_max_window_minutes=180)
    some_end = datetime(2026, 8, 29, 22, 15, tzinfo=UTC)

    Scenario() \
        .given(
            a_window_on_the_ceiling := Window(
                start=some_end - timedelta(minutes=some_windows.log_max_window_minutes),
                end=some_end
            )
        ) \
        .when(
            lambda: some_windows.the_log_window_served(a_window_on_the_ceiling)
        ) \
        .then(
            the_answer_was(a_window_on_the_ceiling)
        )


def _it_kept(field: str, expected: object) -> Assertion[EvidenceWindows]:
    """That a setting came back as it was given.

    What an acceptance test asserts. "It did not raise" is already what `when`
    returning at all says; what is worth pinning is that the value survived the
    validator rather than being quietly adjusted into range.
    """
    def kept(settings: EvidenceWindows) -> bool:
        actual = getattr(settings, field)
        if actual != expected:
            raise AssertionError(
                f"Expected [{field}] to have been kept as [{expected}], "
                f"and it came back [{actual}]."
            )

        return True

    return kept

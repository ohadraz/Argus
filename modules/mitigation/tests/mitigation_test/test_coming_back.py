"""Whether a service came back before anything was done for it, and every reading that says
it did not or that nobody knows.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import datetime, timedelta
from unittest.mock import MagicMock, create_autospec

import pytest
from anomaly import AnomalyThresholds
from argus_testkit import (
    Assertion,
    Scenario,
    all_of,
    calling,
    one_record_was_logged,
    raising,
    the_answer_was,
)
from core.models import AlarmClaim, Alert
from evidence_contract import AlertRuleStanding, MetricBucket, ServiceUnderRule
from investigation_contract import EstablishedOnset, HowTheMinuteIsKnown
from mitigation.coming_back import has_come_back, the_rule_that_judges
from mitigation.tier_ports import MetricsFetcher, RuleReader

from mitigation_test.framework.builders import (
    CALM_MINUTES,
    CALM_RATE,
    FAILING_MINUTES,
    FAILING_RATE,
    THE_ONSET,
    a_clock_frozen_at,
    a_still_failing_window,
    a_window_of,
    a_window_that_keeps_flapping,
    a_window_that_never_departed,
)

SOME_SERVICE = "kuki-service"
SOME_RULE = "kuki-rule"
ONE_MINUTE_LATE = 1  # how late the metrics source reports a minute, in minutes
_MEASURED_AT_THE_ONSET = EstablishedOnset(minute=THE_ONSET,
                                          how_known=HowTheMinuteIsKnown.MEASURED)


@pytest.mark.unit
@pytest.mark.parametrize("says", [ServiceUnderRule.NORMAL,
                                  ServiceUnderRule.NORMAL_FOR_WANT_OF_DATA])
def test_a_service_back_at_its_level_and_normal_by_its_rule_has_come_back(
        says: ServiceUnderRule) -> None:
    # Failing for a while, and clear since long before anything was done for it.
    Scenario() \
        .given(a_window := _a_window_over_before_anything_was_done()) \
        .when(lambda: _asked(_an_alert_of_a_rule(), a_window, _a_rule_that(says))) \
        .then(_it_has_come_back())


@pytest.mark.unit
def test_a_service_back_at_its_level_has_come_back_where_no_rule_judges_it() -> None:
    a_rule_nobody_reads = create_autospec(RuleReader)

    Scenario() \
        .given(a_window := _a_window_over_before_anything_was_done()) \
        .when(lambda: _asked(_an_alert_of_no_rule(), a_window, a_rule_nobody_reads)) \
        .then(all_of(_it_has_come_back(), _it_was_never_asked(a_rule_nobody_reads)))


@pytest.mark.unit
@pytest.mark.parametrize("a_window_of_its", [
    pytest.param(a_still_failing_window, id="still-failing"),
    pytest.param(a_window_that_keeps_flapping, id="coming-and-going"),
    pytest.param(a_window_that_never_departed, id="never-departed"),
    pytest.param(lambda: [], id="no-minute-read")
])
def test_a_service_that_did_not_leave_the_incident_has_not_come_back(
        a_window_of_its: Callable[[], list[MetricBucket]]) -> None:
    # Coming and going is not over: the next clear minute is followed by a failing one.
    # The rule is normal in each, as it is between two of them.
    Scenario() \
        .given(a_window := a_window_of_its()) \
        .when(lambda: _asked(_an_alert_of_a_rule(), a_window,
                             _a_rule_that(ServiceUnderRule.NORMAL))) \
        .then(_it_has_not_come_back())


@pytest.mark.unit
@pytest.mark.parametrize("says", [ServiceUnderRule.NOT_NORMAL, ServiceUnderRule.NOT_MEASURED])
def test_a_service_whose_rule_is_not_known_to_be_normal_has_not_come_back(
        says: ServiceUnderRule) -> None:
    # The rule is what defined acceptable for it, and may look further back than the levels.
    Scenario() \
        .given(a_window := _a_window_over_before_anything_was_done()) \
        .when(lambda: _asked(_an_alert_of_a_rule(), a_window, _a_rule_that(says))) \
        .then(_it_has_not_come_back())


@pytest.mark.unit
@pytest.mark.parametrize(("minutes_since_the_newest", "came_back"), [
    # The newest minute due began two before now with a source a minute late, and may
    # itself be on its way.
    pytest.param(2, True, id="reporting"),
    pytest.param(3, True, id="its-newest-minute-on-its-way"),
    pytest.param(5, False, id="gone")
])
def test_a_service_that_stopped_reporting_since_it_was_clear_has_not_come_back(
        minutes_since_the_newest: int, *, came_back: bool) -> None:
    # A service that dies a few clear minutes after it failed logs no failure either, and a
    # rule counting them calls that normal.
    a_window = _a_window_over_before_anything_was_done()

    Scenario() \
        .given(
            asked_at := a_window[-1].bucket_id + timedelta(minutes=minutes_since_the_newest)
        ) \
        .when(lambda: _asked(_an_alert_of_a_rule(), a_window,
                             _a_rule_that(ServiceUnderRule.NORMAL_FOR_WANT_OF_DATA),
                             at=asked_at)) \
        .then(_it_has_come_back() if came_back else _it_has_not_come_back())


@pytest.mark.unit
@pytest.mark.parametrize("onset", [
    None,
    EstablishedOnset(minute=THE_ONSET, how_known=HowTheMinuteIsKnown.STATED_BY_THE_ALERT),
    EstablishedOnset(minute=THE_ONSET, how_known=HowTheMinuteIsKnown.NOTHING_DATES_IT)
], ids=["no-onset", "stated-by-the-alert", "the-alarm-s-own-minute"])
def test_an_incident_the_metrics_did_not_date_is_not_said_to_be_over(
        onset: EstablishedOnset | None) -> None:
    # Wrong figures go on being wrong while every series is at its level: with no level
    # moved in the incident, none coming back says anything of it.
    Scenario() \
        .given(a_window := _a_window_over_before_anything_was_done()) \
        .when(lambda: _asked(_an_alert_of_no_rule(), a_window,
                             _a_rule_that(ServiceUnderRule.NORMAL), onset=onset)) \
        .then(_it_has_not_come_back())


@pytest.mark.unit
def test_metrics_that_could_not_be_read_do_not_say_the_service_came_back(
        caplog: pytest.LogCaptureFixture) -> None:
    fetch: MagicMock = create_autospec(MetricsFetcher)

    Scenario() \
        .given(calling(raising(fetch, RuntimeError("the metrics could not be reached")))) \
        .when(lambda: has_come_back(
            _an_alert_of_a_rule(), _MEASURED_AT_THE_ONSET,
            fetch_metrics=fetch, read_rule=_a_rule_that(ServiceUnderRule.NORMAL),
            thresholds=_some_thresholds(), reporting_lag_minutes=ONE_MINUTE_LATE,
            now=a_clock_frozen_at(THE_ONSET)
        )) \
        .then(all_of(
            _it_has_not_come_back(),
            one_record_was_logged(caplog, "mitigation.coming_back", logging.WARNING,
                                  "whether the service came back could not be read")
        ))


@pytest.mark.unit
def test_a_rule_that_could_not_be_read_does_not_say_the_service_came_back(
        caplog: pytest.LogCaptureFixture) -> None:
    read_rule: MagicMock = create_autospec(RuleReader)
    a_window = _a_window_over_before_anything_was_done()

    Scenario() \
        .given(calling(raising(read_rule, RuntimeError("the rule could not be reached")))) \
        .when(lambda: _asked(_an_alert_of_a_rule(), a_window, read_rule)) \
        .then(all_of(
            _it_has_not_come_back(),
            one_record_was_logged(caplog, "mitigation.coming_back", logging.WARNING,
                                  "whether the service came back could not be read")
        ))


@pytest.mark.unit
@pytest.mark.parametrize(("claim", "judged_by"), [
    (AlarmClaim.A_SERIES_CONDITION, SOME_RULE),
    (AlarmClaim.ITS_OWN_FINDING, None)
], ids=["a-rule-over-a-series", "a-check-s-finding"])
def test_a_rule_judges_only_the_series_it_watches(claim: AlarmClaim,
                                                  judged_by: str | None) -> None:
    Scenario() \
        .given(alert := Alert(service=SOME_SERVICE, alert_name="KukiIsHigh", rule=SOME_RULE,
                              claim=claim)) \
        .when(lambda: the_rule_that_judges(alert)) \
        .then(the_answer_was(judged_by))


def _asked(alert: Alert,
           window: list[MetricBucket],
           read_rule: RuleReader,
           *,
           onset: EstablishedOnset | None = _MEASURED_AT_THE_ONSET,
           at: datetime | None = None) -> bool:
    """Asked as the newest minute of `window` is reported, unless a case says when."""
    fetch: MagicMock = create_autospec(MetricsFetcher, return_value=window)
    asked_at = at or (window[-1].bucket_id if window else THE_ONSET) + timedelta(minutes=2)

    return has_come_back(alert, onset, fetch_metrics=fetch, read_rule=read_rule,
                         thresholds=_some_thresholds(), reporting_lag_minutes=ONE_MINUTE_LATE,
                         now=a_clock_frozen_at(asked_at))


def _some_thresholds() -> AnomalyThresholds:
    """Where recovery is judged from - the defaults, stated rather than read."""
    return AnomalyThresholds(
        deviations_from_baseline=3.0,
        persistence_minutes=2,
        recovery_fraction_of_the_rise=0.8
    )


def _an_alert_of_a_rule() -> Alert:
    return Alert(service=SOME_SERVICE, alert_name="KukiIsHigh", rule=SOME_RULE,
                 claim=AlarmClaim.A_SERIES_CONDITION)


def _an_alert_of_no_rule() -> Alert:
    return Alert(service=SOME_SERVICE, alert_name="KukiIsHigh", rule=None,
                 claim=AlarmClaim.A_SERIES_CONDITION)


def _a_window_over_before_anything_was_done() -> list[MetricBucket]:
    return a_window_of([CALM_RATE] * CALM_MINUTES + [FAILING_RATE] * FAILING_MINUTES
                       + [CALM_RATE] * 20)


def _a_rule_that(says: ServiceUnderRule) -> MagicMock:
    read_rule: MagicMock = create_autospec(RuleReader)
    read_rule.return_value = AlertRuleStanding(
        rule=SOME_RULE, service_is=says, evaluated_at=THE_ONSET, range_seconds=60,
        interval_seconds=60, keep_firing_for_seconds=0, pending_seconds=0,
        unmeasured_because=("it could not be evaluated"
                            if says is ServiceUnderRule.NOT_MEASURED else "")
    )

    return read_rule


def _it_has_come_back() -> Assertion[object]:
    def assertion(came_back: object) -> bool:
        if came_back is not True:
            raise AssertionError("Expected the service to have come back, and it had not.")

        return True

    return assertion


def _it_has_not_come_back() -> Assertion[object]:
    def assertion(came_back: object) -> bool:
        if came_back is not False:
            raise AssertionError("Expected the service not to have come back, and it had.")

        return True

    return assertion


def _it_was_never_asked(read_rule: MagicMock) -> Assertion[object]:
    def assertion(_answer: object) -> bool:
        if read_rule.called:
            raise AssertionError(
                f"Expected no rule to be read, and one was: {read_rule.call_args}."
            )

        return True

    return assertion

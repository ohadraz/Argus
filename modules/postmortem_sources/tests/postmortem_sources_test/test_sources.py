"""The ports a postmortem reads, each answered by this deployment's provider.

The two reads of the service - its metrics between two moments, and the paging
rule as it is defined - are ports of this package's own, so what is asked of each
can be watched without anything being reached. The HR source is asked only
what is logged when it cannot be read; which vendor answers it, and how that
vendor refuses, is the adapter's suite's.

What the money is stated in is declared beside the sources, and how a
configured currency is held is asked here too, with the working year's bound
from both sides: a year of no hours is refused, and the shortest year above it
kept as it was given. Settings are read from what a case hands over alone,
never from the environment the suite runs in or a developer's `.env`.
"""

from __future__ import annotations

import logging
import math
from collections.abc import Callable, Generator, Sequence
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any, NoReturn
from unittest.mock import Mock, call, create_autospec

import psycopg
import pytest
from anomaly import AnomalyThresholds
from argus_testkit import (
    Assertion,
    Scenario,
    all_of,
    an_error_was_raised,
    as_handed,
    attempting,
    one_record_was_logged,
    the_answer_was,
    the_error_mentioned,
)
from core import the_minute
from evidence_contract import (
    AlertRuleStanding,
    MetricBucket,
    MetricsRead,
    SeriesQuery,
    ServiceUnderRule,
    Window,
)
from pay_band_source import PayBandsByTitle, PayBandSourceUnavailable
from postgres import Connections
from postmortem_sources.sources import (
    CostSettings,
    MetricsBetween,
    RuleAsDefined,
    the_real_sources,
)
from postmortem_writing import Sources
from pydantic import ValidationError
from revenue_source import Charge, RevenueSource

DONT_CARE_START = datetime(2026, 9, 2, 11, 0, tzinfo=UTC)
DONT_CARE_END = datetime(2026, 9, 2, 12, 30, tzinfo=UTC)
DONT_CARE_WINDOW = Window(start=DONT_CARE_START, end=DONT_CARE_END)
DONT_CARE_RULE = "dont-care-rule"
SOME_SERVICE = "kukibuki-service"
# What a read that failed says, which nothing here reads.
SOME_FAILURE = "some failure"

# The most of a window that whoever answers for the metrics serves at once. Theirs
# alone: nothing here is told it, and a case says it in what is answered.
SOME_SERVED_SPAN = timedelta(hours=6)
# How long after a minute ends the metrics source reports it. Carried on
# `Sources`, and read by nothing here.
DONT_CARE_REPORTING_LAG_IN_MINUTES = 2

# Unread by the metrics port, but `Sources` carries them and has no default.
DONT_CARE_THRESHOLDS = AnomalyThresholds(
    deviations_from_baseline=3.0,
    persistence_minutes=2,
    recovery_fraction_of_the_rise=0.8
)

# The working year's bound as `CostSettings` declares it, mirrored rather than
# read off the field: where the line is drawn is the claim.
THE_WORKING_YEAR_FLOOR = 0.0  # working_hours_a_year: gt


class _NobodyAnswered(Exception):
    """A read that failed, by a class nothing that ships can name: a source that
    outlives it outlives whatever the party answering raises."""


@pytest.mark.unit
def test_the_postmortems_metrics_are_read_for_the_rule_that_paged() -> None:
    # The rule travels with the question, because whoever answers is who resolves
    # it into a query. A source that dropped it would come back with the five
    # fixed series, and the document would report nothing of the series that paged.
    some_rule = "kuki-rule"

    Scenario() \
        .given(
            read := _metrics_answering_nothing()
        ) \
        .when(
            lambda: _the_sources_over(metrics_between=read).metrics(
                SOME_SERVICE, DONT_CARE_WINDOW, some_rule
            )
        ) \
        .then(
            _the_rules_asked_for_were(read, [some_rule])
        )


@pytest.mark.unit
def test_an_incident_longer_than_one_window_serves_is_read_whole_in_turns() -> None:
    # Whoever answers cuts a window wider than its own ceiling down to it, from the
    # start - it bounds what a model is handed. The postmortem is code, not a model,
    # and a week-long incident read as its first six hours is one whose recovery, and
    # most of whose failing, was never seen. So it asks for all that is left, from
    # where the answer says it stopped - and knows no ceiling of its own, since one
    # that differed from the answerer's would leave holes that nothing tells of.
    some_start = DONT_CARE_START
    some_end = some_start + 2 * SOME_SERVED_SPAN + timedelta(minutes=30)

    Scenario() \
        .given(
            read := _metrics_answering_nothing()
        ) \
        .when(
            lambda: _the_sources_over(metrics_between=read).metrics(
                SOME_SERVICE, Window(start=some_start, end=some_end), None
            )
        ) \
        .then(
            _the_windows_asked_for_were(read, [
                Window(start=some_start, end=some_end),
                Window(start=some_start + SOME_SERVED_SPAN, end=some_end),
                Window(start=some_start + 2 * SOME_SERVED_SPAN, end=some_end)
            ])
        )


@pytest.mark.unit
def test_the_minute_two_windows_share_is_read_once() -> None:
    # A range read answers for both its ends, so the minute where one window
    # stops and the next starts comes back from each. Read twice, it would
    # weigh double in every level the document reports.
    the_shared_minute = DONT_CARE_START + SOME_SERVED_SPAN
    the_last_minute = DONT_CARE_START + 2 * SOME_SERVED_SPAN

    Scenario() \
        .given(
            read := _metrics_answering(
                [_a_minute(DONT_CARE_START), _a_minute(the_shared_minute)],
                [_a_minute(the_shared_minute), _a_minute(the_last_minute)])
        ) \
        .when(
            lambda: [bucket.bucket_id
                     for bucket in _the_sources_over(metrics_between=read).metrics(
                         SOME_SERVICE, Window(start=DONT_CARE_START, end=the_last_minute), None
                     )]
        ) \
        .then(
            the_answer_was([_a_minute(DONT_CARE_START).bucket_id,
                            _a_minute(the_shared_minute).bucket_id,
                            _a_minute(the_last_minute).bucket_id])
        )


@pytest.mark.unit
def test_metrics_that_cannot_be_read_are_answered_as_none_read(
    caplog: pytest.LogCaptureFixture
) -> None:
    # Nothing read, which the document already says in its own words: no minute
    # of the service's metrics could be read. Raised instead, a read of the shop
    # that timed out failed the run of an incident already mitigated, and no
    # postmortem was written for it.
    Scenario() \
        .given(read := _metrics_answering(_NobodyAnswered())) \
        .when(lambda: _the_sources_over(metrics_between=read).metrics(
            SOME_SERVICE, DONT_CARE_WINDOW, DONT_CARE_RULE
        )) \
        .then(
            all_of(
                the_answer_was([]),
                one_record_was_logged(caplog, "postmortem_sources.sources", logging.WARNING,
                                      "metrics could not be read",
                                      failure=_NobodyAnswered)
            )
        )


@pytest.mark.unit
def test_metrics_one_window_of_which_cannot_be_read_are_none_read() -> None:
    # Never the windows that answered alone. A read whose rows stop where the
    # failed window begins is what a metrics outage looks like, and the document
    # would say the service's metrics stopped where only the read did.
    some_end = DONT_CARE_START + 2 * SOME_SERVED_SPAN

    Scenario() \
        .given(
            read := _metrics_answering([_a_minute(DONT_CARE_START)], _NobodyAnswered())
        ) \
        .when(
            lambda: _the_sources_over(metrics_between=read).metrics(
                SOME_SERVICE, Window(start=DONT_CARE_START, end=some_end), None
            )
        ) \
        .then(
            the_answer_was([])
        )


@pytest.mark.unit
def test_metrics_served_none_of_what_was_asked_for_are_none_read(
    caplog: pytest.LogCaptureFixture
) -> None:
    # An answer whose window ends where the question began says nothing of the rest,
    # and asking again would be asking for ever.
    Scenario() \
        .given(read := _metrics_serving_at_once(timedelta(0))) \
        .when(lambda: _the_sources_over(metrics_between=read).metrics(
            SOME_SERVICE, DONT_CARE_WINDOW, DONT_CARE_RULE
        )) \
        .then(
            all_of(
                the_answer_was([]),
                one_record_was_logged(caplog, "postmortem_sources.sources", logging.WARNING,
                                      "metrics could not be read", failure=ValueError)
            )
        )


@pytest.mark.unit
def test_the_takings_are_the_ones_of_the_service_asked_about() -> None:
    some_amount = Decimal("40.50")
    charges = create_autospec(RevenueSource, instance=True, return_value=[
        Charge(succeeded=True, currency="usd", amount=some_amount, refunded=Decimal(0))
    ])

    Scenario() \
        .given(sources := _the_sources_over(charges=charges)) \
        .when(lambda: sources.money.revenue(SOME_SERVICE, DONT_CARE_START, DONT_CARE_END)) \
        .then(all_of(
            the_answer_was({"usd": some_amount}),
            _the_charges_were_asked_for(charges, SOME_SERVICE, DONT_CARE_START, DONT_CARE_END)
        ))


@pytest.mark.unit
def test_pay_bands_that_cannot_be_read_are_logged_as_a_warning(
    caplog: pytest.LogCaptureFixture
) -> None:
    Scenario() \
        .given(sources := _the_sources_whose_bands_cannot_be_read()) \
        .when(lambda: sources.money.bands()) \
        .then(
            one_record_was_logged(caplog, "postmortem_sources.sources", logging.WARNING,
                                  "pay bands could not be read",
                                  failure=PayBandSourceUnavailable)
        )


@pytest.mark.unit
def test_the_paging_rule_is_answered_as_it_is_defined() -> None:
    # Its standing whole, which says how long it waits and what series it watches.
    some_rule = "kuki-rule"
    some_standing = AlertRuleStanding(rule=some_rule,
                                      service_is=ServiceUnderRule.NORMAL,
                                      evaluated_at=DONT_CARE_END,
                                      range_seconds=60,
                                      interval_seconds=60,
                                      keep_firing_for_seconds=0,
                                      pending_seconds=300,
                                      series_query=SeriesQuery("avg(some_confident_ratio)"))

    Scenario() \
        .given(
            read := _a_rule_read_as(some_standing)
        ) \
        .when(
            lambda: _the_sources_over(rule_as_defined=read).alert_rule(
                some_rule, service=SOME_SERVICE
            )
        ) \
        .then(
            all_of(
                the_answer_was(some_standing),
                _the_rule_asked_about_was(read, some_rule)
            )
        )


@pytest.mark.unit
def test_a_rule_that_cannot_be_read_is_answered_as_unread(
    caplog: pytest.LogCaptureFixture
) -> None:
    # `None`, never a standing made up: a rule that fires at once and one nobody
    # could read are told to the model differently. Raised instead, it loses the
    # postmortem.
    Scenario() \
        .given(read := _a_rule_nobody_can_read()) \
        .when(lambda: _the_sources_over(rule_as_defined=read).alert_rule(
            DONT_CARE_RULE, service=SOME_SERVICE
        )) \
        .then(
            all_of(
                the_answer_was(None),
                one_record_was_logged(caplog, "postmortem_sources.sources", logging.WARNING,
                                      "alert rule could not be read",
                                      failure=_NobodyAnswered)
            )
        )


@pytest.mark.unit
def test_a_reporting_currency_is_held_as_argus_spells_a_currency() -> None:
    # Configured "USD", it would be compared with the revenue source's and the
    # rate table's "usd" and match neither: on a day the rates could not be
    # read, the takings in it would be stated as nothing.
    some_currency = "usd"

    Scenario() \
        .given(
            some_currency_configured_upper_case := some_currency.upper()
        ) \
        .when(
            lambda: as_handed(CostSettings)(
                reporting_currency=some_currency_configured_upper_case
            ).reporting_currency
        ) \
        .then(
            the_answer_was(some_currency)
        )


@pytest.mark.unit
def test_a_working_year_of_no_hours_is_refused() -> None:
    # A salary quoted against no hours costs every minute of it without end,
    # and a divisor of nothing states no figure at all.
    Scenario() \
        .given(
            a_year_of_no_hours := THE_WORKING_YEAR_FLOOR
        ) \
        .when(
            attempting(
                lambda: as_handed(CostSettings)(working_hours_a_year=a_year_of_no_hours)
            )
        ) \
        .then(
            all_of(
                an_error_was_raised(ValidationError),
                the_error_mentioned("working_hours_a_year")
            )
        )


@pytest.mark.unit
def test_the_shortest_working_year_above_none_is_kept() -> None:
    # The boundary the refusal above is drawn at, from the side a deployment
    # may choose: the nearest value above it. What is pinned is that the value
    # survived the validator rather than being quietly adjusted into range.
    Scenario() \
        .given(
            the_shortest_year := math.nextafter(THE_WORKING_YEAR_FLOOR, math.inf)
        ) \
        .when(
            lambda: as_handed(CostSettings)(working_hours_a_year=the_shortest_year
                                            ).working_hours_a_year
        ) \
        .then(
            the_answer_was(the_shortest_year)
        )


def _the_sources_over(*,
                      metrics_between: MetricsBetween | None = None,
                      rule_as_defined: RuleAsDefined | None = None,
                      charges: RevenueSource | None = None) -> Sources:
    """Every source, over the one read of the service a case is about, and every
    other read one that must not be made."""
    return the_real_sources(
        as_handed(CostSettings)(), _connections_that_must_not_be_opened(), DONT_CARE_THRESHOLDS,
        metrics_between=metrics_between or _never_read("the service's metrics"),
        rule_as_defined=rule_as_defined or _never_read("the alert rule's definition"),
        metrics_reporting_lag_minutes=DONT_CARE_REPORTING_LAG_IN_MINUTES,
        oncall=None,
        charges=charges or _never_read("the payment provider"),
        published=_never_read("the rate provider"),
        bands=_never_read("the HR source")
    )


def _the_sources_whose_bands_cannot_be_read() -> Sources:
    """Every source, the HR source among them refusing as an unreadable one does."""
    def unreadable() -> PayBandsByTitle:
        raise PayBandSourceUnavailable(SOME_FAILURE)

    return the_real_sources(
        as_handed(CostSettings)(),
        _connections_that_must_not_be_opened(),
        DONT_CARE_THRESHOLDS,
        metrics_between=_never_read("the service's metrics"),
        rule_as_defined=_never_read("the alert rule's definition"),
        metrics_reporting_lag_minutes=DONT_CARE_REPORTING_LAG_IN_MINUTES,
        oncall=None,
        charges=_never_read("the payment provider"),
        published=_never_read("the rate provider"),
        bands=unreadable
    )


def _never_read(source: str) -> Callable[..., NoReturn]:
    def read(*dont_care_args: object, **dont_care_keywords: object) -> NoReturn:
        raise AssertionError(f"Expected nothing to be read from {source}.")

    return read


def _the_charges_were_asked_for(charges: Mock, *expected: object) -> Assertion[object]:
    def assertion(dont_care_takings: object) -> bool:
        if charges.call_args_list != [call(*expected)]:
            raise AssertionError(f"Expected the charges asked for once, with {expected}, and "
                                 f"they were asked for {charges.call_args_list}.")

        return True

    return assertion


def _metrics_answering_nothing() -> Mock:
    """The metrics, holding no minute of any window they are asked for."""
    return _metrics_serving_at_once(SOME_SERVED_SPAN)


def _metrics_serving_at_once(span: timedelta,
                             holding: Sequence[list[MetricBucket] | Exception] = ()) -> Mock:
    """The metrics, served no more than `span` of at once, from the start of what is asked
    for. Each read is answered with the next of `holding`, or raises it where it is a
    failure, and with no minute once there are no more."""
    left = list(holding)

    def served(*, service: str, window: Window, rule: str | None) -> MetricsRead:
        held = left.pop(0) if left else []

        if isinstance(held, Exception):
            raise held

        return MetricsRead(
            window=Window(start=window.start, end=min(window.end, window.start + span)),
            buckets=held
        )

    read: Mock = create_autospec(MetricsBetween, instance=True)
    read.side_effect = served

    return read


def _connections_that_must_not_be_opened() -> Connections:
    @contextmanager
    def no_connections() -> Generator[psycopg.Connection]:
        raise AssertionError("Reading the metrics must not open a connection.")
        yield  # unreachable, and what makes this a generator

    return no_connections


def _the_rules_asked_for_were(read: Mock, rules: list[str]) -> Assertion[Any]:
    """Which rule each read of the metrics named."""
    def assertion(dont_care_result: Any) -> bool:
        asked = [each.kwargs["rule"] for each in read.call_args_list]

        if asked != rules:
            raise AssertionError(
                f"Expected the metrics to be read for the rules {rules}, got {asked}."
            )

        return True

    return assertion


def _the_rule_asked_about_was(read: Mock, rule: str) -> Assertion[Any]:
    """That one definition was read, for the service asked about, and that it was
    this rule's."""
    def assertion(dont_care_result: Any) -> bool:
        if read.call_args_list != [call(rule, service=SOME_SERVICE)]:
            raise AssertionError(
                f"Expected the definition of [{rule}] read once for [{SOME_SERVICE}], got "
                f"{read.call_args_list}."
            )

        return True

    return assertion


def _the_windows_asked_for_were(read: Mock, windows: list[Window]) -> Assertion[Any]:
    """Which window each read of the service's metrics named, in the order asked."""
    def assertion(dont_care_result: Any) -> bool:
        asked = [(each.kwargs["service"], each.kwargs["window"]) for each in read.call_args_list]
        expected = [(SOME_SERVICE, window) for window in windows]

        if asked != expected:
            raise AssertionError(
                f"Expected the metrics to be read over the windows {expected}, got {asked}."
            )

        return True

    return assertion


def _metrics_answering(*answers: list[MetricBucket] | Exception) -> Mock:
    """The metrics, answering each read with the next of `answers`, in turn - or
    raising it, where it is a failure."""
    return _metrics_serving_at_once(SOME_SERVED_SPAN, holding=answers)


def _a_rule_read_as(standing: AlertRuleStanding) -> Mock:
    """A rule whose definition reads as this standing."""
    read: Mock = create_autospec(RuleAsDefined, instance=True)
    read.return_value = standing

    return read


def _a_rule_nobody_can_read() -> Mock:
    read: Mock = create_autospec(RuleAsDefined, instance=True)
    read.side_effect = _NobodyAnswered()

    return read


def _a_minute(at: datetime) -> MetricBucket:
    """One minute of metrics, every reading in it arbitrary but its minute."""
    return MetricBucket(
        bucket_id=the_minute(at),
        error_rate=0.02,
        p50_ms=20,
        p95_ms=40,
        p99_ms=90,
        request_volume=1_000,
        memory_used_bytes=440 * 1024**2,
        process_start_time_seconds=1_756_000_000.0,
        cpu_used_cores=0.77,
        cpu_limit_cores=3.0
    )

"""What the read tier hands back, once the window has been applied to it.

The window arithmetic is `window.py`'s and is asserted there. What is asserted
here is the other half: that each source is asked for the window that was
resolved, and what of its answer is handed on - including what is deliberately
left out, and said to be.

Every channel carries one claim: a source that could not be reached must not
arrive looking like one that was read and found nothing. "No change explains
this" is a conclusion something acts on, and so is a service gone quiet.

The source is a seam in every test. What these functions do with an answer is
the subject; where the answer came from is not.
"""
from __future__ import annotations

import random
from datetime import UTC, datetime, timedelta
from functools import partial
from typing import Any, cast
from unittest.mock import create_autospec

import pytest
from argus_testkit import (
    Assertion,
    Scenario,
    all_of,
    an_error_was_raised,
    as_handed,
    attempting,
    calling,
    raising,
    returning,
)
from core import parse_iso, to_iso
from evidence_contract import (
    ChangeEvent,
    ChangeKind,
    EvidenceWindows,
    LogEntry,
    MetricBucket,
    RuleSeries,
    SeriesQuery,
)
from log_source import LogSource, LogSourceUnavailable
from metrics_source import MetricsSource, MetricsSourceUnavailable
from read_mcp_server.change_source import ChangeSource, ChangeSourceUnavailable
from read_mcp_server.retrieval import (
    SeriesTheRuleWatches,
    get_change_events,
    get_log_lines,
    get_metrics_summary,
)

from read_mcp_server_test.framework.timestamps import an_iso_minute

MINUTES_IN_A_DAY = 24 * 60
MINUTES_IN_A_MONTH = 30 * MINUTES_IN_A_DAY

# Where the instants a test is given are drawn from: how far back an alert
# sits. Named rather than left to the process, so a failure is the same
# distance back on every run. The minute itself still moves with the clock, and
# no outcome here depends on it: a day or more back, no window reaches now.
SOME_SEED = 1

SOME_SERVICE = "kukibuki-service"
A_CHANGE_MINUTE = "2026-08-20T11:05:00Z"
# The file an error's traceback names, which the line announcing it does not.
SOME_FAULTING_FILE = "/app/pricing_service.py"
A_WHILE = timedelta(hours=1)

# How the read tier says it could not afford the window it was asked for. Spelt
# here as the caller reads it rather than imported: a model is told this in
# prose, and a test sharing the constant would pass on a message that had
# stopped being a sentence.
A_CLAMP_WARNING = "WARN argus-read-mcp: requested window exceeded"

# The windows these retrievals run against, stated rather than read from
# the environment. The clamp tests are arithmetic on the ceiling, and a
# test taking it from the same configuration the code reads would agree
# with itself whatever either said.
CONFIGURED_WINDOWS = as_handed(EvidenceWindows)(
    log_initial_lookback_minutes=30,
    log_initial_lookahead_minutes=10,
    log_max_window_minutes=180,
    metrics_window_minutes=360
)


@pytest.mark.unit
def test_get_log_lines_asks_the_source_for_the_services_window_around_the_alert() -> None:
    # The window is the source's to honour, not this function's to filter: a
    # source holding a day of a service's log would otherwise be read whole for
    # every question.
    some_alert_time = _an_alert_time(seed=SOME_SEED)
    log_source = _a_mock_log_source()

    Scenario() \
        .given(
            calling(returning(log_source, []))
        ) \
        .when(
            lambda: get_log_lines(
                SOME_SERVICE,
                alert_time=an_iso_minute(some_alert_time),
                fetch=log_source,
                settings=CONFIGURED_WINDOWS
            )
        ) \
        .then(
            _the_log_source_was_asked_for(
                log_source,
                SOME_SERVICE,
                started_at=some_alert_time - timedelta(
                    minutes=CONFIGURED_WINDOWS.log_initial_lookback_minutes),
                ended_at=some_alert_time + timedelta(
                    minutes=CONFIGURED_WINDOWS.log_initial_lookahead_minutes)
            )
        )


@pytest.mark.unit
def test_get_log_lines_explicit_window_overrides_the_alert_time() -> None:
    some_alert_time = _an_alert_time(seed=SOME_SEED)
    some_window_start = some_alert_time - timedelta(days=1)
    some_window_end = some_window_start + timedelta(minutes=2)
    log_source = _a_mock_log_source()

    Scenario() \
        .given(
            calling(returning(log_source, []))
        ) \
        .when(
            lambda: get_log_lines(
                SOME_SERVICE,
                alert_time=an_iso_minute(some_alert_time),
                window_start=an_iso_minute(some_window_start),
                window_end=an_iso_minute(some_window_end),
                fetch=log_source,
                settings=CONFIGURED_WINDOWS
            )
        ) \
        .then(
            _the_log_source_was_asked_for(log_source, SOME_SERVICE,
                                          started_at=some_window_start,
                                          ended_at=some_window_end)
        )


@pytest.mark.unit
def test_get_log_lines_without_a_window_asks_for_the_widest_span_up_to_now() -> None:
    some_now = datetime.now(UTC).replace(microsecond=0)
    log_source = _a_mock_log_source()

    Scenario() \
        .given(
            calling(returning(log_source, []))
        ) \
        .when(
            lambda: get_log_lines(
                SOME_SERVICE,
                fetch=log_source,
                settings=CONFIGURED_WINDOWS,
                now=lambda: some_now
            )
        ) \
        .then(
            _the_log_source_was_asked_for(
                log_source,
                SOME_SERVICE,
                started_at=some_now - timedelta(
                    minutes=CONFIGURED_WINDOWS.log_max_window_minutes),
                ended_at=some_now
            )
        )


@pytest.mark.unit
def test_get_log_lines_returns_each_entry_the_source_gives_in_its_order() -> None:
    # An entry of several lines is one item: chosen or split line by line, an
    # error would come back without its traceback.
    some_minute = _an_alert_time(seed=SOME_SEED)
    some_entries = [_an_error_with_a_traceback(some_minute),
                    _an_entry(some_minute - timedelta(minutes=1))]

    Scenario() \
        .when(
            lambda: get_log_lines(
                SOME_SERVICE,
                alert_time=an_iso_minute(some_minute),
                fetch=_a_log_source_holding(some_entries),
                settings=CONFIGURED_WINDOWS
            )
        ) \
        .then(
            _the_lines_are([entry.text for entry in some_entries])
        )


@pytest.mark.unit
def test_get_log_lines_clamps_an_over_span_window_and_reports_it() -> None:
    some_window_start = _an_alert_time(seed=SOME_SEED)
    the_widest_a_read_may_be = timedelta(minutes=CONFIGURED_WINDOWS.log_max_window_minutes)
    an_over_span_window_end = some_window_start + the_widest_a_read_may_be + timedelta(minutes=1)
    some_entry = _an_entry(some_window_start)
    log_source = _a_log_source_holding([some_entry])

    Scenario() \
        .given(
            some_window_start, an_over_span_window_end
        ) \
        .when(
            lambda: get_log_lines(
                SOME_SERVICE,
                window_start=an_iso_minute(some_window_start),
                window_end=an_iso_minute(an_over_span_window_end),
                fetch=log_source,
                settings=CONFIGURED_WINDOWS
            )
        ) \
        .then(all_of(
            _the_log_source_was_asked_for(
                log_source,
                SOME_SERVICE,
                started_at=some_window_start,
                ended_at=some_window_start + the_widest_a_read_may_be
            ),
            _the_clamp_was_reported_first(),
            # Saying so costs the caller none of the evidence.
            _the_lines_after_the_warning_are([some_entry.text])
        ))


@pytest.mark.unit
def test_get_log_lines_leaves_out_entries_nothing_dates_and_says_how_many() -> None:
    # Nothing says when they were written, so no window can hold them - and a
    # reader told nothing of them would take the log for whole.
    some_minute = _an_alert_time(seed=SOME_SEED)
    some_entry = _an_entry(some_minute)

    Scenario() \
        .when(
            lambda: get_log_lines(
                SOME_SERVICE,
                alert_time=an_iso_minute(some_minute),
                fetch=_a_log_source_holding([
                    _an_undated_entry("    return total / count"),
                    _an_undated_entry("ZeroDivisionError: division by zero"),
                    some_entry
                ]),
                settings=CONFIGURED_WINDOWS
            )
        ) \
        .then(
            _the_lines_are([
                "WARN argus-read-mcp: 2 log lines have no timestamp and no line above them "
                "that has one, so nothing says when they were written and they are not shown",
                some_entry.text
            ])
        )


@pytest.mark.unit
def test_get_log_lines_counts_only_the_undated_entries_the_read_asked_for() -> None:
    # Narrowed, the read is about the entries holding a text. How many others
    # have no time is nothing its reader asked.
    some_minute = _an_alert_time(seed=SOME_SEED)
    some_error = "ZeroDivisionError"

    Scenario() \
        .when(
            lambda: get_log_lines(
                SOME_SERVICE,
                alert_time=an_iso_minute(some_minute),
                containing=some_error,
                fetch=_a_log_source_holding([
                    _an_undated_entry("    return total / count"),
                    _an_undated_entry(f"{some_error}: division by zero"),
                    _an_entry(some_minute)
                ]),
                settings=CONFIGURED_WINDOWS
            )
        ) \
        .then(
            _the_lines_are([
                f'WARN argus-read-mcp: 1 log line containing "{some_error}" has no timestamp and '
                f"no line above it that has one, so nothing says when it was written and it is "
                f"not shown"
            ])
        )


@pytest.mark.unit
def test_get_log_lines_narrowed_to_a_text_in_a_traceback_returns_the_whole_entry() -> None:
    # The name of the file at fault is in the traceback and never in the line
    # that announced it. Returned alone, the line that matched says nothing of
    # when, or of what failed.
    some_minute = _an_alert_time(seed=SOME_SEED)
    some_error = _an_error_with_a_traceback(some_minute)
    a_text_only_the_traceback_holds = SOME_FAULTING_FILE

    Scenario() \
        .when(
            lambda: get_log_lines(
                SOME_SERVICE,
                alert_time=an_iso_minute(some_minute),
                containing=a_text_only_the_traceback_holds,
                fetch=_a_log_source_holding([some_error, _an_entry(some_minute)]),
                settings=CONFIGURED_WINDOWS
            )
        ) \
        .then(
            _the_lines_are([some_error.text])
        )


@pytest.mark.unit
def test_get_log_lines_keeps_the_entries_containing_the_text_in_any_case() -> None:
    # The text is asked in a case no entry is written in, so a match that minded
    # case would keep nothing.
    some_minute = _an_alert_time(seed=SOME_SEED)
    some_error = "OutOfStockError"
    an_entry_saying_it = _an_entry(some_minute, saying=some_error)
    an_entry_shouting_it = _an_entry(some_minute, saying=some_error.upper())

    Scenario() \
        .when(
            lambda: get_log_lines(
                SOME_SERVICE,
                alert_time=an_iso_minute(some_minute),
                containing=some_error.swapcase(),
                fetch=_a_log_source_holding([an_entry_saying_it, _an_entry(some_minute),
                                             an_entry_shouting_it]),
                settings=CONFIGURED_WINDOWS
            )
        ) \
        .then(
            _the_lines_are([an_entry_saying_it.text, an_entry_shouting_it.text])
        )


@pytest.mark.unit
def test_get_log_lines_reports_the_clamp_where_no_entry_contains_the_text() -> None:
    # The notice is the read tier's own word about the window, not a line of
    # the service's, so narrowing never drops it - least of all where nothing
    # matched, since a narrowed read of a shortened window that came back empty
    # is exactly the absence a caller would otherwise take for evidence.
    some_window_start = _an_alert_time(seed=SOME_SEED)
    some_text_no_entry_says = "OutOfStockError"
    an_over_span_window_end = some_window_start + timedelta(
        minutes=CONFIGURED_WINDOWS.log_max_window_minutes + 1
    )

    Scenario() \
        .given(
            some_window_start, some_text_no_entry_says, an_over_span_window_end
        ) \
        .when(
            lambda: get_log_lines(
                SOME_SERVICE,
                window_start=an_iso_minute(some_window_start),
                window_end=an_iso_minute(an_over_span_window_end),
                containing=some_text_no_entry_says,
                fetch=_a_log_source_holding([_an_entry(some_window_start)]),
                settings=CONFIGURED_WINDOWS
            )
        ) \
        .then(all_of(
            _the_clamp_was_reported_first(),
            _the_lines_after_the_warning_are([])
        ))


@pytest.mark.unit
def test_an_unreadable_log_source_surfaces_as_a_failure() -> None:
    # "Could not ask" must not reach the caller as a service that logged nothing.
    log_source = _a_mock_log_source()

    Scenario() \
        .given(
            calling(raising(log_source, LogSourceUnavailable("could not read the log")))
        ) \
        .when(
            attempting(
                lambda: get_log_lines(
                    SOME_SERVICE,
                    alert_time=an_iso_minute(_an_alert_time(seed=SOME_SEED)),
                    fetch=log_source,
                    settings=CONFIGURED_WINDOWS
                )
            )
        ) \
        .then(
            an_error_was_raised(LogSourceUnavailable)
        )


@pytest.mark.unit
def test_get_metrics_summary_returns_what_the_source_reports() -> None:
    some_alert_time = _an_alert_time(seed=SOME_SEED)
    some_buckets = [_a_bucket(some_alert_time), _a_bucket(some_alert_time + timedelta(minutes=1))]
    metrics_source = _a_mock_metrics_source()

    Scenario() \
        .given(
            calling(returning(metrics_source, some_buckets))
        ) \
        .when(
            lambda: get_metrics_summary(
                SOME_SERVICE,
                alert_time=an_iso_minute(some_alert_time),
                settings=CONFIGURED_WINDOWS,
                source=metrics_source,
                series_of=_a_platform_following_nothing()
            )
        ) \
        .then(
            _the_buckets_are(some_buckets)
        )


@pytest.mark.unit
def test_get_metrics_summary_asks_the_source_for_the_window_around_the_alert() -> None:
    # The window is the source's to honour, not this function's to filter:
    # Prometheus answers for a window, and asking it for everything to throw
    # most of it away would be six hours of series per question.
    some_alert_time = _an_alert_time(seed=SOME_SEED)
    the_metrics_window = timedelta(minutes=CONFIGURED_WINDOWS.metrics_window_minutes)
    metrics_source = _a_mock_metrics_source()

    Scenario() \
        .given(
            calling(returning(metrics_source, []))
        ) \
        .when(
            lambda: get_metrics_summary(
                SOME_SERVICE,
                alert_time=an_iso_minute(some_alert_time),
                settings=CONFIGURED_WINDOWS,
                source=metrics_source,
                series_of=_a_platform_following_nothing()
            )
        ) \
        .then(
            _the_metrics_source_was_asked_for(
                metrics_source,
                SOME_SERVICE,
                started_at=some_alert_time - the_metrics_window,
                ended_at=some_alert_time + the_metrics_window
            )
        )


@pytest.mark.unit
def test_get_metrics_summary_for_a_live_incident_asks_for_the_window_up_to_now() -> None:
    some_alert_time = _an_alert_time(seed=SOME_SEED)
    the_metrics_window = timedelta(minutes=CONFIGURED_WINDOWS.metrics_window_minutes)
    now_before_the_window_ends = some_alert_time + the_metrics_window - timedelta(minutes=1)
    metrics_source = _a_mock_metrics_source()

    Scenario() \
        .given(
            calling(returning(metrics_source, []))
        ) \
        .when(
            lambda: get_metrics_summary(
                SOME_SERVICE,
                alert_time=an_iso_minute(some_alert_time),
                settings=CONFIGURED_WINDOWS,
                source=metrics_source,
                series_of=_a_platform_following_nothing(),
                now=lambda: now_before_the_window_ends
            )
        ) \
        .then(
            _the_metrics_source_was_asked_for(
                metrics_source,
                SOME_SERVICE,
                started_at=some_alert_time - the_metrics_window,
                ended_at=now_before_the_window_ends
            )
        )


@pytest.mark.unit
def test_get_metrics_summary_without_a_window_asks_for_the_span_up_to_now() -> None:
    # A source answers for a window, so "no window" has to become one. The
    # configured span up to now is what an unanchored reader - mitigation,
    # judging whether a recovery holds - has always been handed.
    some_now = datetime.now(UTC).replace(microsecond=0)
    the_metrics_window = timedelta(minutes=CONFIGURED_WINDOWS.metrics_window_minutes)
    metrics_source = _a_mock_metrics_source()

    Scenario() \
        .given(
            calling(returning(metrics_source, []))
        ) \
        .when(
            lambda: get_metrics_summary(
                SOME_SERVICE,
                settings=CONFIGURED_WINDOWS,
                source=metrics_source,
                series_of=_a_platform_following_nothing(),
                now=lambda: some_now
            )
        ) \
        .then(
            _the_metrics_source_was_asked_for(
                metrics_source,
                SOME_SERVICE,
                started_at=some_now - the_metrics_window,
                ended_at=some_now
            )
        )


@pytest.mark.unit
def test_an_unreadable_metrics_source_surfaces_as_a_failure() -> None:
    # The same claim the change channel makes: "could not ask" must not reach
    # the caller as an empty summary, which reads as a service nobody is
    # hearing from.
    metrics_source = _a_mock_metrics_source()

    Scenario() \
        .given(
            calling(raising(metrics_source, MetricsSourceUnavailable("could not read metrics")))
        ) \
        .when(
            attempting(
                lambda: get_metrics_summary(
                    SOME_SERVICE,
                    alert_time=an_iso_minute(_an_alert_time(seed=SOME_SEED)),
                    settings=CONFIGURED_WINDOWS,
                    source=metrics_source,
                    series_of=_a_platform_following_nothing()
                )
            )
        ) \
        .then(
            an_error_was_raised(MetricsSourceUnavailable)
        )


@pytest.mark.unit
def test_get_metrics_summary_for_a_rule_asks_the_source_for_the_rules_series() -> None:
    # The alert named the rule that paged, and the window is read with that
    # rule's own series beside the five - so a rule paging on something none of
    # them can show is judged on what it fired on.
    some_rule = "some-rule"
    some_series = RuleSeries(query=SeriesQuery("avg(some_confident_ratio)"), worse_when="below")
    metrics_source = _a_mock_metrics_source()

    Scenario() \
        .given(
            calling(returning(metrics_source, []))
        ) \
        .when(
            lambda: get_metrics_summary(
                SOME_SERVICE,
                alert_time=an_iso_minute(_an_alert_time(seed=SOME_SEED)),
                rule=some_rule,
                settings=CONFIGURED_WINDOWS,
                source=metrics_source,
                series_of=_a_platform_following(some_rule, to=some_series)
            )
        ) \
        .then(
            _the_metrics_source_was_asked_for_the_rules_series(metrics_source, some_series)
        )


@pytest.mark.unit
def test_get_metrics_summary_without_a_window_still_asks_for_the_rules_series() -> None:
    # The unanchored read is Mitigation's, watching whether a recovery holds -
    # and on an incident only the rule's series showed, that series coming back
    # is the recovery. Read without it, five series that never moved would say
    # the service recovered the moment anything was done.
    some_rule = "some-rule"
    some_series = RuleSeries(query=SeriesQuery("avg(some_confident_ratio)"), worse_when="below")
    metrics_source = _a_mock_metrics_source()

    Scenario() \
        .given(
            calling(returning(metrics_source, []))
        ) \
        .when(
            lambda: get_metrics_summary(
                SOME_SERVICE,
                rule=some_rule,
                settings=CONFIGURED_WINDOWS,
                source=metrics_source,
                series_of=_a_platform_following(some_rule, to=some_series)
            )
        ) \
        .then(
            _the_metrics_source_was_asked_for_the_rules_series(metrics_source, some_series)
        )


@pytest.mark.unit
def test_get_metrics_summary_for_no_rule_asks_for_no_rules_series() -> None:
    metrics_source = _a_mock_metrics_source()

    Scenario() \
        .given(
            calling(returning(metrics_source, []))
        ) \
        .when(
            lambda: get_metrics_summary(
                SOME_SERVICE,
                alert_time=an_iso_minute(_an_alert_time(seed=SOME_SEED)),
                settings=CONFIGURED_WINDOWS,
                source=metrics_source,
                series_of=_a_platform_following_nothing()
            )
        ) \
        .then(
            _the_metrics_source_was_asked_for_the_rules_series(metrics_source, None)
        )


@pytest.mark.unit
def test_a_rule_whose_series_cannot_be_followed_reads_the_window_without_it() -> None:
    # The window is still served; it simply has no sixth series in it - which
    # is what lets nothing downstream disprove an alarm it could not read.
    some_rule = "some-rule"
    metrics_source = _a_mock_metrics_source()

    Scenario() \
        .given(
            calling(returning(metrics_source, []))
        ) \
        .when(
            lambda: get_metrics_summary(
                SOME_SERVICE,
                alert_time=an_iso_minute(_an_alert_time(seed=SOME_SEED)),
                rule=some_rule,
                settings=CONFIGURED_WINDOWS,
                source=metrics_source,
                series_of=_a_platform_following(some_rule, to=None)
            )
        ) \
        .then(
            _the_metrics_source_was_asked_for_the_rules_series(metrics_source, None)
        )


@pytest.mark.unit
def test_the_changes_the_source_reports_are_returned() -> None:
    some_revision = "kuki"
    change_source = _a_mock_change_source()
    the_change_source_reported = partial(returning, change_source)

    Scenario() \
        .given(
            calling(the_change_source_reported(
                [_a_deploy_of(some_revision, at=A_CHANGE_MINUTE)]
            ))
        ) \
        .when(
            lambda: get_change_events(
                SOME_SERVICE,
                window_start=_a_while_before(A_CHANGE_MINUTE),
                window_end=_a_while_after(A_CHANGE_MINUTE),
                source=change_source
            )
        ) \
        .then(all_of(
            _the_changes_are(some_revision),
            _every_change_is_of_kind(ChangeKind.DEPLOY)
        ))


@pytest.mark.unit
def test_a_window_containing_no_change_is_not_an_error() -> None:
    # Nothing changed is a real answer, and the one the Investigator most needs
    # to be able to trust - it is what makes "no change explains this" sayable.
    change_source = _a_mock_change_source()
    the_change_source_reported = partial(returning, change_source)

    Scenario() \
        .given(
            calling(the_change_source_reported([]))
        ) \
        .when(
            lambda: get_change_events(
                SOME_SERVICE,
                window_start=_a_while_before(A_CHANGE_MINUTE),
                window_end=_a_while_after(A_CHANGE_MINUTE),
                source=change_source
            )
        ) \
        .then(
            _no_changes_were_returned()
        )


@pytest.mark.unit
def test_the_service_and_window_asked_about_are_the_ones_passed_on() -> None:
    some_window_start = _a_while_before(A_CHANGE_MINUTE)
    some_window_end = _a_while_after(A_CHANGE_MINUTE)
    change_source = _a_mock_change_source()
    the_change_source_reported = partial(returning, change_source)
    the_source_was_asked_about = partial(_the_source_was_asked_about, change_source)

    Scenario() \
        .given(
            calling(the_change_source_reported([]))
        ) \
        .when(
            lambda: get_change_events(
                SOME_SERVICE,
                window_start=some_window_start,
                window_end=some_window_end,
                source=change_source
            )
        ) \
        .then(
            the_source_was_asked_about(
                SOME_SERVICE, window_start=some_window_start, window_end=some_window_end
            )
        )


@pytest.mark.unit
@pytest.mark.parametrize("excluding", [True, False])
def test_whether_argus_s_own_changes_are_left_out_is_passed_on(*, excluding: bool) -> None:
    # Which changes are Argus's is the source's adapter's to say, so the tool
    # decides nothing about it: it passes the caller's question on as asked.
    change_source = _a_mock_change_source()
    the_change_source_reported = partial(returning, change_source)

    Scenario() \
        .given(
            calling(the_change_source_reported([]))
        ) \
        .when(
            lambda: get_change_events(
                SOME_SERVICE,
                window_start=_a_while_before(A_CHANGE_MINUTE),
                window_end=_a_while_after(A_CHANGE_MINUTE),
                source=change_source,
                excluding_argus_s_own=excluding
            )
        ) \
        .then(
            _the_source_was_asked_to_leave_argus_s_own_out(change_source, expected=excluding)
        )


@pytest.mark.unit
def test_an_unreachable_source_surfaces_as_a_failure() -> None:
    # The tool must not turn "could not ask" into "nothing changed" on its way
    # back up - that is the whole reason the source raises rather than
    # returning an empty list.
    change_source = _a_mock_change_source()
    the_change_source_was_unreachable = partial(raising, change_source)

    Scenario() \
        .given(
            calling(the_change_source_was_unreachable(
                ChangeSourceUnavailable("could not read deploy history")
            ))
        ) \
        .when(
            attempting(
                lambda: get_change_events(
                    SOME_SERVICE,
                    window_start=_a_while_before(A_CHANGE_MINUTE),
                    window_end=_a_while_after(A_CHANGE_MINUTE),
                    source=change_source
                )
            )
        ) \
        .then(
            an_error_was_raised(ChangeSourceUnavailable)
        )


def _the_lines_are(expected: list[str]) -> Assertion[list[str]]:
    """Exactly these lines, in this order.

    Order matters because a reader takes log lines as a sequence of events, and
    exactness because the lines deliberately left out are half of what each of
    these tests is about.
    """
    def assertion(served: list[str]) -> bool:
        if served != expected:
            raise AssertionError(f"Expected lines {expected}, got {served}.")

        return True

    return assertion


def _the_clamp_was_reported_first() -> Assertion[list[str]]:
    """That the caller is told before it is shown anything.

    First rather than anywhere, because a model that asked for three hours,
    silently got one, and found nothing would read the absence of evidence as
    evidence of absence - and a warning after the lines is one it has already
    drawn a conclusion past.
    """
    def assertion(served: list[str]) -> bool:
        if not served:
            raise AssertionError("Expected a clamp warning, got nothing at all.")

        if not served[0].startswith(A_CLAMP_WARNING):
            raise AssertionError(f"Expected a clamp warning first, got [{served[0]}].")

        return True

    return assertion


def _the_lines_after_the_warning_are(expected: list[str]) -> Assertion[list[str]]:
    def assertion(served: list[str]) -> bool:
        if served[1:] != expected:
            raise AssertionError(f"Expected lines {expected} after it, got {served[1:]}.")

        return True

    return assertion


def _the_buckets_are(expected: list[MetricBucket]) -> Assertion[list[MetricBucket]]:
    def assertion(served: list[MetricBucket]) -> bool:
        if served != expected:
            raise AssertionError(
                f"Expected the buckets {[to_iso(bucket.bucket_id) for bucket in expected]}, "
                f"got {[to_iso(bucket.bucket_id) for bucket in served]}."
            )

        return True

    return assertion


def _an_alert_time(*, seed: int) -> datetime:
    """A minute-aligned instant drawn from `seed`, safely in the past.

    Old enough that a window around it cannot be confused with one around now -
    anywhere between a day and a month ago.
    """
    minutes_ago_way_back = random.Random(seed).randint(MINUTES_IN_A_DAY, MINUTES_IN_A_MONTH)
    old_time = datetime.now(UTC) - timedelta(minutes=minutes_ago_way_back)

    return old_time.replace(second=0, microsecond=0)


def _an_entry(at: datetime, saying: str = "some log line") -> LogEntry:
    return LogEntry(at=at, text=f"{an_iso_minute(at)} INFO target-service: {saying}")


def _an_undated_entry(text: str) -> LogEntry:
    return LogEntry(at=None, text=text)


def _an_error_with_a_traceback(at: datetime) -> LogEntry:
    """One error as a service logs it: a stamped line, and a traceback whose
    lines carry no time of their own."""
    return LogEntry(at=at, text="\n".join((
        f"{an_iso_minute(at)} ERROR target-service: request failed",
        "Traceback (most recent call last):",
        f'  File "{SOME_FAULTING_FILE}", line 41, in average',
        "ZeroDivisionError: division by zero"
    )))


def _a_bucket(minute: datetime, error_rate: float = 0.01) -> MetricBucket:
    return MetricBucket(
        bucket_id=minute,
        error_rate=error_rate,
        p50_ms=40,
        p95_ms=200,
        p99_ms=340,
        request_volume=1000,
        memory_used_bytes=440 * 1024**2,
        process_start_time_seconds=1_756_000_000.0,
        cpu_used_cores=0.77,
        cpu_limit_cores=3.0
    )


def _a_while_before(moment: str) -> str:
    return to_iso(parse_iso(moment) - A_WHILE)


def _a_while_after(moment: str) -> str:
    return to_iso(parse_iso(moment) + A_WHILE)


def _a_mock_log_source() -> Any:
    """A stand-in for the log channel, spec'd against the port rather than
    against any adapter."""
    return create_autospec(LogSource, instance=True)


def _a_log_source_holding(entries: list[LogEntry]) -> Any:
    """A log channel answering every window with `entries`: which of them a
    window holds is the source's own suite's."""
    log_source = _a_mock_log_source()
    log_source.return_value = entries

    return log_source


def _the_log_source_was_asked_for(log_source: Any,
                                  service: str,
                                  started_at: datetime,
                                  ended_at: datetime) -> Assertion[Any]:
    def assertion(_result: Any) -> bool:
        expected = (service, started_at, ended_at)
        asked = tuple(log_source.call_args.args)

        if asked != expected:
            raise AssertionError(f"Expected the log source to be asked for [{expected}], "
                                 f"got [{asked}].")

        return True

    return assertion


def _a_mock_metrics_source() -> Any:
    """A stand-in for the metrics channel, spec'd against the port rather than
    against any adapter."""
    return create_autospec(MetricsSource, instance=True)


def _the_metrics_source_was_asked_for(metrics_source: Any,
                                      service: str,
                                      started_at: datetime,
                                      ended_at: datetime) -> Assertion[Any]:
    def assertion(_result: Any) -> bool:
        expected = (service, started_at, ended_at)
        asked = tuple(metrics_source.call_args.args)

        if asked != expected:
            raise AssertionError(f"Expected the metrics source to be asked for [{expected}], "
                                 f"got [{asked}].")

        return True

    return assertion


def _a_platform_following(rule: str, to: RuleSeries | None) -> SeriesTheRuleWatches:
    """A rule follower that knows one rule, and follows it to `to`."""
    def follow(asked: str) -> RuleSeries | None:
        if asked != rule:
            raise AssertionError(f"Expected the rule [{rule}] to be followed, not [{asked}].")

        return to

    follower = create_autospec(SeriesTheRuleWatches, instance=True)
    follower.side_effect = follow

    return cast(SeriesTheRuleWatches, follower)


def _a_platform_following_nothing() -> SeriesTheRuleWatches:
    """A rule follower that fails the test if it is asked anything."""
    def follow(asked: str) -> RuleSeries | None:
        raise AssertionError(f"No rule was named, and [{asked}] was followed anyway.")

    follower = create_autospec(SeriesTheRuleWatches, instance=True)
    follower.side_effect = follow

    return cast(SeriesTheRuleWatches, follower)


def _the_metrics_source_was_asked_for_the_rules_series(
        metrics_source: Any, expected: RuleSeries | None) -> Assertion[Any]:
    def assertion(_result: Any) -> bool:
        asked = metrics_source.call_args.kwargs.get("rule_series")

        if asked != expected:
            raise AssertionError(
                f"Expected the metrics source to be asked for the rule's series "
                f"[{expected}], but it was asked for [{asked}]."
            )

        return True

    return assertion


def _a_mock_change_source() -> Any:
    """A stand-in for the change channel, spec'd against the port.

    Not against `fetch_deploys`, which takes the reader it asks through:
    what `get_change_events` is handed names a service and a window and
    nothing else.
    """
    return create_autospec(ChangeSource, instance=True)


def _a_deploy_of(revision: str, at: str) -> ChangeEvent:
    some_summary = f"deployed revision {revision}"
    some_actor = "kukibuki"

    return ChangeEvent(
        kind=ChangeKind.DEPLOY,
        occurred_at=parse_iso(at),
        reference=revision,
        summary=some_summary,
        actor=some_actor
    )


def _the_changes_are(*expected_references: str) -> Assertion[list[ChangeEvent]]:
    def assertion(changes: list[ChangeEvent]) -> bool:
        found = [change.reference for change in changes]

        if found != list(expected_references):
            raise AssertionError(
                f"Expected changes {list(expected_references)}, got {found}."
            )

        return True

    return assertion


def _no_changes_were_returned() -> Assertion[list[ChangeEvent]]:
    def assertion(changes: list[ChangeEvent]) -> bool:
        if changes:
            raise AssertionError(f"Expected no changes, got {len(changes)}.")

        return True

    return assertion


def _every_change_is_of_kind(expected_kind: ChangeKind) -> Assertion[list[ChangeEvent]]:
    def assertion(changes: list[ChangeEvent]) -> bool:
        kinds = {change.kind for change in changes}

        if kinds != {expected_kind}:
            raise AssertionError(f"Expected only [{expected_kind}], got {kinds}.")

        return True

    return assertion


def _the_source_was_asked_to_leave_argus_s_own_out(change_source: Any,
                                                   *, expected: bool) -> Assertion[Any]:
    def assertion(_result: Any) -> bool:
        asked = change_source.call_args.kwargs.get("excluding_argus_s_own")

        if asked is not expected:
            raise AssertionError(
                f"Expected the source asked to leave Argus's own changes out: "
                f"[{expected}], got [{asked}]."
            )

        return True

    return assertion


def _the_source_was_asked_about(change_source: Any,
                                service: str,
                                window_start: str,
                                window_end: str) -> Assertion[Any]:
    """That the delegation passed on exactly what it was given.

    The tool is a delegation, and what is worth pinning is that it does not
    quietly widen, narrow or re-anchor the window its caller asked for.
    """
    def assertion(_result: Any) -> bool:
        asked_service = change_source.call_args.args[0]
        asked_window = change_source.call_args.kwargs

        if asked_service != service:
            raise AssertionError(
                f"Expected the source to be asked about [{service}], got [{asked_service}]."
            )

        if asked_window["window_start"] != window_start:
            raise AssertionError(
                f"Expected the window to start at [{window_start}], "
                f"got [{asked_window['window_start']}]."
            )

        if asked_window["window_end"] != window_end:
            raise AssertionError(
                f"Expected the window to end at [{window_end}], "
                f"got [{asked_window['window_end']}]."
            )

        return True

    return assertion

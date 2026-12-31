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
    the_answer_was,
)
from core import parse_iso, to_iso
from evidence_contract import (
    ChangeEvent,
    ChangeKind,
    DatedEntry,
    EvidenceWindows,
    LogEntry,
    LogsRead,
    MetricBucket,
    RuleSeries,
    SeriesQuery,
    Window,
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
A_WINDOW_AROUND_THE_CHANGE = Window(start=parse_iso(A_CHANGE_MINUTE) - A_WHILE,
                                    end=parse_iso(A_CHANGE_MINUTE) + A_WHILE)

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

# The most of a window of metrics served at once, as configured above.
THE_METRICS_SPAN = timedelta(minutes=360)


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
                alert_time=some_alert_time,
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
                alert_time=some_alert_time,
                window_start=some_window_start,
                window_end=some_window_end,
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
def test_get_log_lines_returns_each_entry_with_its_time_in_the_source_s_order() -> None:
    # An entry of several lines is one item: chosen or split line by line, an
    # error would come back without its traceback. And two of one second are in
    # the order they were logged, which nothing in them says.
    some_minute = _an_alert_time(seed=SOME_SEED)
    some_entries = [_an_error_with_a_traceback(some_minute),
                    _an_entry(some_minute, saying="the first of one second"),
                    _an_entry(some_minute, saying="the second of it"),
                    _an_entry(some_minute - timedelta(minutes=1))]

    Scenario() \
        .when(
            lambda: get_log_lines(
                SOME_SERVICE,
                alert_time=some_minute,
                fetch=_a_log_source_holding(some_entries),
                settings=CONFIGURED_WINDOWS
            )
        ) \
        .then(
            _the_entries_are(some_entries)
        )


@pytest.mark.unit
def test_get_log_lines_says_the_window_it_served() -> None:
    some_window_end = _an_alert_time(seed=SOME_SEED)
    the_widest_a_read_may_be = timedelta(minutes=CONFIGURED_WINDOWS.log_max_window_minutes)
    the_start_served = some_window_end - the_widest_a_read_may_be
    an_over_span_window_start = the_start_served - timedelta(minutes=1)
    some_entry = _an_entry(some_window_end)
    log_source = _a_log_source_holding([some_entry])

    # In the window and not in words of the tier's own: whoever asked knows what it
    # asked for, and says what it was not served.
    Scenario() \
        .given(
            an_over_span_window_start, some_window_end
        ) \
        .when(
            lambda: get_log_lines(
                SOME_SERVICE,
                window_start=an_over_span_window_start,
                window_end=some_window_end,
                fetch=log_source,
                settings=CONFIGURED_WINDOWS
            )
        ) \
        .then(all_of(
            _the_log_source_was_asked_for(
                log_source,
                SOME_SERVICE,
                started_at=the_start_served,
                ended_at=some_window_end
            ),
            _the_window_served_was(Window(start=the_start_served, end=some_window_end)),
            _the_remarks_are([]),
            _the_entries_are([some_entry])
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
                alert_time=some_minute,
                fetch=_a_log_source_holding([
                    _an_undated_entry("    return total / count"),
                    _an_undated_entry("ZeroDivisionError: division by zero"),
                    some_entry
                ]),
                settings=CONFIGURED_WINDOWS
            )
        ) \
        .then(all_of(
            _the_remarks_are([
                "2 log lines have no timestamp and no line above them that has one, so "
                "nothing says when they were written and they are not shown."
            ]),
            _the_entries_are([some_entry])
        ))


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
                alert_time=some_minute,
                containing=some_error,
                fetch=_a_log_source_holding([
                    _an_undated_entry("    return total / count"),
                    _an_undated_entry(f"{some_error}: division by zero"),
                    _an_entry(some_minute)
                ]),
                settings=CONFIGURED_WINDOWS
            )
        ) \
        .then(all_of(
            _the_remarks_are([
                f'1 log line containing "{some_error}" has no timestamp and no line above it '
                f"that has one, so nothing says when it was written and it is not shown."
            ]),
            _the_entries_are([])
        ))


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
                alert_time=some_minute,
                containing=a_text_only_the_traceback_holds,
                fetch=_a_log_source_holding([some_error, _an_entry(some_minute)]),
                settings=CONFIGURED_WINDOWS
            )
        ) \
        .then(
            _the_entries_are([some_error])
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
                alert_time=some_minute,
                containing=some_error.swapcase(),
                fetch=_a_log_source_holding([an_entry_saying_it, _an_entry(some_minute),
                                             an_entry_shouting_it]),
                settings=CONFIGURED_WINDOWS
            )
        ) \
        .then(
            _the_entries_are([an_entry_saying_it, an_entry_shouting_it])
        )


@pytest.mark.unit
def test_get_log_lines_narrowed_to_a_time_keeps_the_entries_of_that_time() -> None:
    # Whoever asks was shown each entry with its time first, and narrows by what it
    # saw. Matched against the service's words alone, a minute would name nothing.
    some_minute = _an_alert_time(seed=SOME_SEED)
    an_entry_of_that_minute = _an_entry(some_minute)
    that_minute_s_hour_and_minute = f"T{some_minute:%H:%M}"

    Scenario() \
        .when(
            lambda: get_log_lines(
                SOME_SERVICE,
                alert_time=some_minute,
                containing=that_minute_s_hour_and_minute,
                fetch=_a_log_source_holding([
                    _an_entry(some_minute - timedelta(minutes=1)),
                    an_entry_of_that_minute
                ]),
                settings=CONFIGURED_WINDOWS
            )
        ) \
        .then(
            _the_entries_are([an_entry_of_that_minute])
        )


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
                    alert_time=_an_alert_time(seed=SOME_SEED),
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
                alert_time=some_alert_time,
                settings=CONFIGURED_WINDOWS,
                source=metrics_source,
                series_of=_a_platform_following_nothing()
            ).buckets
        ) \
        .then(
            _the_buckets_are(some_buckets)
        )


@pytest.mark.unit
@pytest.mark.parametrize(("asked_for", "served"), [
    pytest.param(THE_METRICS_SPAN, THE_METRICS_SPAN, id="all-of-it"),
    pytest.param(THE_METRICS_SPAN + timedelta(minutes=1), THE_METRICS_SPAN, id="a-minute-over")
])
def test_a_metrics_read_says_which_window_it_served(
    asked_for: timedelta, served: timedelta
) -> None:
    # Cut and not said, a caller takes the part for the whole: a twelve-hour incident
    # came back with two hours missing from its middle and nothing after the tenth.
    some_start = datetime.now(UTC).replace(microsecond=0) - 2 * THE_METRICS_SPAN
    metrics_source = _a_mock_metrics_source()

    Scenario() \
        .given(
            calling(returning(metrics_source, []))
        ) \
        .when(
            lambda: get_metrics_summary(
                SOME_SERVICE,
                window_start=some_start,
                window_end=some_start + asked_for,
                settings=CONFIGURED_WINDOWS,
                source=metrics_source,
                series_of=_a_platform_following_nothing()
            ).window
        ) \
        .then(
            the_answer_was(Window(start=some_start, end=some_start + served))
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
                alert_time=some_alert_time,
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
                alert_time=some_alert_time,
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
                    alert_time=_an_alert_time(seed=SOME_SEED),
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
                alert_time=_an_alert_time(seed=SOME_SEED),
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
                alert_time=_an_alert_time(seed=SOME_SEED),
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
                alert_time=_an_alert_time(seed=SOME_SEED),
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
                window=A_WINDOW_AROUND_THE_CHANGE,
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
                window=A_WINDOW_AROUND_THE_CHANGE,
                source=change_source
            )
        ) \
        .then(
            _no_changes_were_returned()
        )


@pytest.mark.unit
def test_the_service_and_window_asked_about_are_the_ones_passed_on() -> None:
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
                window=A_WINDOW_AROUND_THE_CHANGE,
                source=change_source
            )
        ) \
        .then(
            the_source_was_asked_about(SOME_SERVICE, A_WINDOW_AROUND_THE_CHANGE)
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
                window=A_WINDOW_AROUND_THE_CHANGE,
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
                    window=A_WINDOW_AROUND_THE_CHANGE,
                    source=change_source
                )
            )
        ) \
        .then(
            an_error_was_raised(ChangeSourceUnavailable)
        )


def _the_entries_are(expected: list[LogEntry]) -> Assertion[LogsRead]:
    """Exactly what the source handed over, in this order, each with its time.

    Order matters because a reader takes a log as a sequence of events, and
    exactness because the entries deliberately left out are half of what each of
    these tests is about.
    """
    def assertion(served: LogsRead) -> bool:
        wanted = [DatedEntry(at=entry.at, text=entry.text)
                  for entry in expected if entry.at is not None]

        if served.entries != wanted:
            raise AssertionError(f"Expected the entries {[str(entry) for entry in wanted]}, got "
                                 f"{[str(entry) for entry in served.entries]}")

        return True

    return assertion


def _the_remarks_are(expected: list[str]) -> Assertion[LogsRead]:
    """What the tier says of the read, apart from what the service said."""
    def assertion(served: LogsRead) -> bool:
        if served.remarks != expected:
            raise AssertionError(f"Expected the remarks {expected}, got {served.remarks}")

        return True

    return assertion


def _the_window_served_was(window: Window) -> Assertion[LogsRead]:
    """The minutes the answer says it is about: told of more, a reader takes the
    ones it was not served for minutes the service said nothing in."""
    def assertion(served: LogsRead) -> bool:
        if served.window != window:
            raise AssertionError(
                f"Expected the window [{window}] served, got [{served.window}]."
            )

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
    return LogEntry(at=at, text=f"INFO target-service: {saying}")


def _an_undated_entry(text: str) -> LogEntry:
    return LogEntry(at=None, text=text)


def _an_error_with_a_traceback(at: datetime) -> LogEntry:
    """One error as a service logs it: the line announcing it, and its traceback."""
    return LogEntry(at=at, text="\n".join((
        "ERROR target-service: request failed",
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
                                window: Window) -> Assertion[Any]:
    """That the delegation passed on exactly what it was given.

    The tool is a delegation, and what is worth pinning is that it does not
    quietly widen, narrow or re-anchor the window its caller asked for.
    """
    def assertion(_result: Any) -> bool:
        asked_service = change_source.call_args.args[0]
        asked_window = change_source.call_args.kwargs["window"]

        if asked_service != service:
            raise AssertionError(
                f"Expected the source to be asked about [{service}], got [{asked_service}]."
            )

        if asked_window != window:
            raise AssertionError(
                f"Expected the source to be asked for the window [{window}], "
                f"got [{asked_window}]."
            )

        return True

    return assertion

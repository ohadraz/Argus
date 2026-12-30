from __future__ import annotations

import logging
from datetime import datetime, timedelta

from core import Now, to_iso, utc_now
from evidence_contract import EvidenceWindows, Window

logger = logging.getLogger(__name__)


def _resolve_window(alert_time: datetime | None,
                    window_start: datetime | None,
                    window_end: datetime | None,
                    lookback_minutes: int,
                    lookahead_minutes: int,
                    max_span_minutes: int,
                    now: Now) -> Window:
    """Works out which time window a retrieval call should run against.

    An explicit `window_start`/`window_end` wins; otherwise an `alert_time`
    `T0` derives `[T0 - lookback, min(now, T0 + lookahead)]`. The upper bound
    tracks "now" so that a live incident's newly elapsed minutes come into
    range without the caller asking for them (spec §16). An explicit window is
    cut to `max_span_minutes` from its start, and one with a single end is that
    long, from the end it names. Neither an alert time nor a window is
    `max_span_minutes` up to now.

    For an alert dated so far ahead of this clock that the upper bound falls
    before the start, the window is empty, at its start, and a warning is logged:
    nothing has been written that late, and whoever dates the alert is who has to
    know.

    Always both ends, since a source answers for a window and never for all it
    holds. Raises `ValueError` for an explicit window whose ends are the wrong way
    round: read as an empty one, it would say that nothing happened.
    """
    max_span = timedelta(minutes=max_span_minutes)

    if window_start is not None and window_end is not None:
        return Window(start=window_start, end=min(window_end, window_start + max_span))

    if window_start is not None:
        return Window(start=window_start, end=window_start + max_span)

    if window_end is not None:
        return Window(start=window_end - max_span, end=window_end)

    if alert_time is None:
        until = now()

        return Window(start=until - max_span, end=until)

    start = alert_time - timedelta(minutes=lookback_minutes)
    end = min(now(), alert_time + timedelta(minutes=lookahead_minutes))

    if end < start:
        logger.warning("an alert is dated ahead of the clock, so its window is empty",
                       extra={"alert_time": to_iso(alert_time)})

        return Window(start=start, end=start)

    return Window(start=start, end=end)


def resolve_log_window(alert_time: datetime | None = None,
                       window_start: datetime | None = None,
                       window_end: datetime | None = None,
                       *,
                       settings: EvidenceWindows,
                       now: Now = utc_now) -> Window:
    """The window a `get_log_lines` call runs against.

    Log lines are the expensive phase, so the configured lookback/lookahead
    are deliberately narrow and apply to the *first* iteration only - a
    reasoning caller that has seen the metrics summary supplies its own window
    thereafter, bounded by `log_max_window_minutes` (spec §16, §9). One wider than
    that keeps its end (`EvidenceWindows.the_log_window_served`), so the hour
    nearest the alarm is never the one left out.
    """
    if window_start is not None and window_end is not None:
        return settings.the_log_window_served(Window(start=window_start, end=window_end))

    return _resolve_window(
        alert_time,
        window_start,
        window_end,
        lookback_minutes=settings.log_initial_lookback_minutes,
        lookahead_minutes=settings.log_initial_lookahead_minutes,
        max_span_minutes=settings.log_max_window_minutes,
        now=now
    )


def resolve_metrics_window(alert_time: datetime | None = None,
                           window_start: datetime | None = None,
                           window_end: datetime | None = None,
                           *,
                           settings: EvidenceWindows,
                           now: Now = utc_now) -> Window:
    """The window a `get_metrics_summary` call runs against.

    One fixed, wide span rather than something that narrows and widens:
    metrics are what locate the onset, so a narrow metrics window can hide the
    very thing the loop is looking for, and at one row a minute there is
    no reason to be stingy (spec §16). Its ceiling is its own span, not the
    log ceiling - a span the log phase would refuse is ordinary here. An explicit
    metrics window wider than it is cut anchored at the start: the earliest minutes
    are the ones that explain onset, so it loses its tail rather than its head.
    """
    return _resolve_window(
        alert_time,
        window_start,
        window_end,
        lookback_minutes=settings.metrics_window_minutes,
        lookahead_minutes=settings.metrics_window_minutes,
        max_span_minutes=settings.metrics_window_minutes,
        now=now
    )

from __future__ import annotations

from datetime import datetime
from typing import Protocol

from core import Now, utc_now
from evidence_contract import (
    ChangeEvent,
    DatedEntry,
    EvidenceWindows,
    LogsRead,
    MetricsRead,
    RuleSeries,
    Window,
)
from log_source import LogSource
from metrics_source import MetricsSource

from read_mcp_server.change_source import ChangeSource
from read_mcp_server.window import resolve_log_window, resolve_metrics_window


class SeriesTheRuleWatches(Protocol):
    """How the metrics read learns which series a rule is evaluated over.

    A `Protocol` so a test stands it in with `create_autospec`; bound where the
    process starts to the alerting platform this deployment reads its rules
    from. `None` where the rule's series cannot be followed.
    """

    def __call__(self, rule: str, /) -> RuleSeries | None: ...


def _the_undated_said(count: int, containing: str | None) -> str:
    holding = f' containing "{containing}"' if containing is not None else ""

    return (f"1 log line{holding} has no timestamp and no line above it that has one, "
            f"so nothing says when it was written and it is not shown." if count == 1 else
            f"{count} log lines{holding} have no timestamp and no line above them that has "
            f"one, so nothing says when they were written and they are not shown.")


def _holds(entry: str, containing: str | None) -> bool:
    """Whether `entry` holds `containing`, whatever the case of either - and
    every entry does where nothing narrows the read."""
    return containing is None or containing.casefold() in entry.casefold()


def get_log_lines(service: str,
                  alert_time: datetime | None = None,
                  window_start: datetime | None = None,
                  window_end: datetime | None = None,
                  containing: str | None = None,
                  *,
                  settings: EvidenceWindows,
                  fetch: LogSource,
                  now: Now = utc_now) -> LogsRead:
    """Returns what `service` logged over one window of an incident, each entry
    with its time and all of its lines.

    Phase two of spec §16's two-phase retrieval: the metrics summary locates
    onset, and the caller asks for a window anchored on it. Windowing follows
    `resolve_log_window`, and the window that was served is in the answer, so one
    cut to the ceiling says so. The window is settled before the read and is the
    source's to honour, since a source asked for everything would hand over all it
    holds for every question.
    A source that cannot be read raises `LogSourceUnavailable`, which propagates:
    "could not ask" must never arrive as a service that logged nothing.

    Retrieval is by time window only, never by minute. Scoping to the minutes
    a metrics summary flagged as anomalous would structurally exclude the
    cause: a flag toggle or a deploy lands in a minute that still looks
    healthy, because the error rate reacts to it only afterwards. Anomalous
    minutes hold symptoms; the window has to reach back past them.

    This is the public seam the `@mcp.tool()` wrapper in `server.py`
    delegates to. It lives here rather than on the decorated function because
    a `Callable`-typed default parameter - the `fetch` injection point - breaks
    the MCP SDK's JSON-schema generation.

    An entry rather than a line is what a window and a text select, because only
    an entry's first line is stamped: picked line by line, a traceback came back
    as its first line alone, with nothing saying the rest had been there.

    `containing` narrows the window to the entries holding that text anywhere in
    them, matched without regard to case - the narrowing a person does with
    grep - and matched against the entry with its time first, as whoever asked was
    shown it. What the tier says of a read is in `remarks`, apart from what the
    service said, so it is never narrowed away.

    An entry with no time cannot be shown to fall inside the window, so it is left
    out rather than guessed at, and how many were is said.
    """
    window = resolve_log_window(
        alert_time, window_start, window_end, settings=settings, now=now
    )
    logged = fetch(service, window.start, window.end)
    dated = [DatedEntry(at=entry.at, text=entry.text) for entry in logged if entry.at is not None]
    undated = sum(1 for entry in logged if entry.at is None and _holds(entry.text, containing))

    return LogsRead(
        window=window,
        entries=[entry for entry in dated if _holds(str(entry), containing)],
        remarks=[_the_undated_said(undated, containing)] if undated else []
    )


def get_metrics_summary(service: str,
                        alert_time: datetime | None = None,
                        window_start: datetime | None = None,
                        window_end: datetime | None = None,
                        rule: str | None = None,
                        *,
                        settings: EvidenceWindows,
                        source: MetricsSource,
                        series_of: SeriesTheRuleWatches,
                        now: Now = utc_now) -> MetricsRead:
    """Returns `service`'s per-minute aggregated metrics for one window of an
    incident, and the window that was served.

    Phase one of spec §16's two-phase retrieval: cheap enough to read whole,
    it shows the incident's shape - which minutes are anomalous, and whether
    error rate or latency moved - so a caller can locate the onset and anchor
    a log window on it. Windowing follows `resolve_metrics_window`, and the window
    that was served is in the answer, so one cut to the ceiling says so. The
    window is the source's to honour rather than this function's to filter: a
    metrics source answers for a window, and asking it for everything to throw
    most of it away would be the whole retention per question.

    No window at all becomes the configured span up to now, since a source has
    to be asked for one - and that span is what an unanchored reader has
    always been handed. A source that cannot be read, or cannot tell `service`'s
    metrics from another's, raises `MetricsSourceUnavailable`, which propagates:
    "could not ask" must never arrive as an empty summary.

    `rule` is the uid of the rule that paged, where the alert named one. Its
    series is read beside the fixed ones, so each minute carries what the rule
    fired on; a rule whose series cannot be followed adds nothing, and the
    window is read as it would be for no rule at all.
    """
    window = resolve_metrics_window(
        alert_time, window_start, window_end, settings=settings, now=now
    )
    rule_series = series_of(rule) if rule is not None else None

    return MetricsRead(
        window=window,
        buckets=source(service, window.start, window.end, rule_series=rule_series)
    )


def get_change_events(service: str,
                      window: Window,
                      *,
                      source: ChangeSource,
                      excluding_argus_s_own: bool = False) -> list[ChangeEvent]:
    """Returns what changed on a service within one window (spec §16).

    The change channel, beside logs and metrics. Metrics say when an
    incident started and logs say what the service said about it; this says
    what *changed* - which is what a cause actually is. Its window is the
    caller's and is passed on untouched: this tool decides nothing about which
    minutes matter.

    The window is explicit rather than derived from an alert time, unlike the
    other two tools. A change lookback is not a property of retrieval - it is
    the caller's judgement about how far a cause may precede its symptoms, and
    the lag between the two is unbounded.

    `source` is the change-source seam: Argo CD's deploy history, or a flag
    provider's audit log. A source that cannot be reached
    raises `ChangeSourceUnavailable` and that propagates - "could not ask" must
    never arrive at a caller as "nothing changed".

    `excluding_argus_s_own` is for a caller deciding what to undo, which must
    not read Argus's own rollback as somebody else's change: the source leaves
    out what it says Argus made.
    """
    return source(service, window=window, excluding_argus_s_own=excluding_argus_s_own)

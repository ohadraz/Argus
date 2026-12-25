from __future__ import annotations

from collections.abc import Callable, Sequence
from datetime import datetime, timedelta
from typing import NamedTuple, Protocol

from core import parse_iso, to_iso, utc_now
from evidence_contract import (
    READ_TIER_NOTICE,
    ChangeEvent,
    EvidenceWindows,
    MetricBucket,
    RuleSeries,
)
from log_source import LogSource
from metrics_source import MetricsSource

from read_mcp_server.change_source import ChangeSource
from read_mcp_server.window import (
    ResolvedWindow,
    resolve_log_window,
    resolve_metrics_window,
)


class SeriesTheRuleWatches(Protocol):
    """How the metrics read learns which series a rule is evaluated over.

    A `Protocol` so a test stands it in with `create_autospec`; bound where the
    process starts to the alerting platform this deployment reads its rules
    from. `None` where the rule's series cannot be followed.
    """

    def __call__(self, rule: str, /) -> RuleSeries | None: ...


def _parse_log_timestamp(line: str) -> datetime | None:
    """Extracts a log line's leading ISO-8601 timestamp, or `None` if it has none.
    """
    head, _, _rest = line.partition(" ")
    try:
        return parse_iso(head)
    except ValueError:
        return None


class _LogEntry(NamedTuple):
    """One thing the service logged: when, and every line it took to say it.

    `at` is `None` for a line with no time of its own and no entry above it to
    take one from.
    """

    at: datetime | None
    text: str


def _the_entries_in(lines: Sequence[str]) -> list[_LogEntry]:
    """The log as the entries it was written in.

    A service stamps what it logs once, at the start, and an error's traceback
    runs on for as many lines as it needs. So a line with no timestamp belongs
    to the entry above it. Ahead of the first timestamp there is no such entry -
    a log whose oldest lines were rotated away can begin halfway through one -
    and each line is an entry with no time.
    """
    entries: list[tuple[datetime | None, list[str]]] = []

    for line in lines:
        at = _parse_log_timestamp(line)

        if at is None and entries and entries[-1][0] is not None:
            entries[-1][1].append(line)
        else:
            entries.append((at, [line]))

    return [_LogEntry(at, "\n".join(held)) for at, held in entries]


def _format_bound(moment: datetime | None) -> str:
    return to_iso(moment) if moment is not None else "unbounded"


def _clamp_notice(window: ResolvedWindow, settings: EvidenceWindows) -> str:
    return (
        f"{READ_TIER_NOTICE}requested window exceeded the configured maximum of "
        f"{settings.log_max_window_minutes} minutes - clamped to "
        f"{_format_bound(window.start)}..{_format_bound(window.end)}"
    )


def _undated_notice(count: int, containing: str | None) -> str:
    holding = f' containing "{containing}"' if containing is not None else ""
    counted = (f"1 log line{holding} has no timestamp and no line above it that has one, "
               f"so nothing says when it was written and it is not shown" if count == 1 else
               f"{count} log lines{holding} have no timestamp and no line above them that has "
               f"one, so nothing says when they were written and they are not shown")

    return f"{READ_TIER_NOTICE}{counted}"


def _in_window(moment: datetime, window: ResolvedWindow) -> bool:
    """Whether `moment` falls inside `window`, both bounds inclusive."""
    if window.start is not None and moment < window.start:
        return False
    return not (window.end is not None and moment > window.end)


def _holds(entry: str, containing: str | None) -> bool:
    """Whether `entry` holds `containing`, whatever the case of either - and
    every entry does where nothing narrows the read."""
    return containing is None or containing.casefold() in entry.casefold()


def get_log_lines(alert_time: str | None = None,
                  window_start: str | None = None,
                  window_end: str | None = None,
                  containing: str | None = None,
                  *,
                  settings: EvidenceWindows,
                  fetch: LogSource) -> list[str]:
    """Returns what the Target Service logged over one window of an incident,
    one item for each entry with all of its lines inside it.

    Phase two of spec §16's two-phase retrieval: the metrics summary locates
    onset, and the caller asks for a window anchored on it. Windowing follows
    `resolve_log_window`, and a clamped window is announced in a leading
    notice line rather than silently returning less than was asked for.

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
    grep. What the tier says of a read is its own word and not the service's, so
    it is never narrowed away, and opens with `READ_TIER_NOTICE`.

    An entry with no time cannot be shown to fall inside a window, so a windowed
    call leaves it out rather than guessing, and says how many it left out.
    """
    entries = [entry for entry in _the_entries_in(fetch()) if _holds(entry.text, containing)]
    window = resolve_log_window(
        alert_time, window_start, window_end, settings=settings
    )

    if window.start is None and window.end is None:
        return [entry.text for entry in entries]

    undated = sum(1 for entry in entries if entry.at is None)

    return [
        *([_clamp_notice(window, settings)] if window.clamped else []),
        *([_undated_notice(undated, containing)] if undated else []),
        *(entry.text for entry in entries
          if entry.at is not None and _in_window(entry.at, window))
    ]


def get_metrics_summary(alert_time: str | None = None,
                        window_start: str | None = None,
                        window_end: str | None = None,
                        rule: str | None = None,
                        *,
                        settings: EvidenceWindows,
                        source: MetricsSource,
                        series_of: SeriesTheRuleWatches,
                        now: Callable[[], datetime] = utc_now) -> list[MetricBucket]:
    """Returns per-minute aggregated metrics for one window of an incident.

    Phase one of spec §16's two-phase retrieval: cheap enough to read whole,
    it shows the incident's shape - which minutes are anomalous, and whether
    error rate or latency moved - so a caller can locate the onset and anchor
    a log window on it. Windowing follows `resolve_metrics_window`, and the
    window is the source's to honour rather than this function's to filter: a
    metrics source answers for a window, and asking it for everything to throw
    most of it away would be the whole retention per question.

    No window at all becomes the configured span up to now, since a source has
    to be asked for one - and that span is what an unanchored reader has
    always been handed. A source that cannot be read raises
    `MetricsSourceUnavailable`, which propagates: "could not ask" must never arrive
    as an empty summary.

    `rule` is the uid of the rule that paged, where the alert named one. Its
    series is read beside the fixed ones, so each minute carries what the rule
    fired on; a rule whose series cannot be followed adds nothing, and the
    window is read as it would be for no rule at all.
    """
    window = resolve_metrics_window(
        alert_time, window_start, window_end, settings=settings, now=now
    )
    rule_series = series_of(rule) if rule is not None else None

    if window.start is None or window.end is None:
        until = now()

        return source(
            until - timedelta(minutes=settings.metrics_window_minutes),
            until,
            rule_series=rule_series
        )

    return source(window.start, window.end, rule_series=rule_series)


def get_change_events(service: str,
                      window_start: str,
                      window_end: str,
                      *,
                      source: ChangeSource,
                      excluding_argus_s_own: bool = False) -> list[ChangeEvent]:
    """Returns what changed on a service within one window (spec §16).

    The third retrieval channel, beside logs and metrics. Metrics say when an
    incident started and logs say what the service said about it; this says
    what *changed* - which is what a cause actually is. Its window is the
    caller's and is passed on untouched: this tool decides nothing about which
    minutes matter.

    The window is explicit rather than derived from an alert time, unlike the
    other two tools. A change lookback is not a property of retrieval - it is
    the caller's judgement about how far a cause may precede its symptoms, and
    the lag between the two is unbounded.

    `source` is the change-source seam: Argo CD's deploy history today, a flag
    provider's audit log when that exists. A source that cannot be reached
    raises `ChangeSourceUnavailable` and that propagates - "could not ask" must
    never arrive at a caller as "nothing changed".

    `excluding_argus_s_own` is for a caller deciding what to undo, which must
    not read Argus's own rollback as somebody else's change: the source leaves
    out what it says Argus made.
    """
    return source(service, window_start=window_start, window_end=window_end,
                  excluding_argus_s_own=excluding_argus_s_own)

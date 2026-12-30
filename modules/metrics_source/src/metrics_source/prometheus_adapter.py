"""The one place Prometheus is known by name.

Read through its range-query API - `GET /api/v1/query_range` - one PromQL
expression per bucket field, at a minute's step. Nothing above this module sees
PromQL, Prometheus's envelope, or its errors - and nothing above it reads a
rule's query either: what one measures, and the unit it is in, are said here.
"""

from __future__ import annotations

import json
import logging
import math
import re
from collections import defaultdict
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Final

import httpx2
from core import UNREADABLE, said_in_its_words, said_with_its_type, to_iso, utc_now
from evidence_contract import RULE_READING_FIELD, MetricBucket, RuleReading, RuleSeries, SeriesQuery
from http_applying import REQUEST_FAILED

from metrics_source.port import (
    Measure,
    MetricsSourceUnavailable,
    SeriesKind,
)
from metrics_source.prometheus_settings import (
    THE_SERVICES_MATCHER,
    DeclaredQueries,
    PrometheusSettings,
)
from metrics_source.prometheus_units import the_unit_its_name_carries

logger = logging.getLogger(__name__)

# How a request is sent. Injected rather than called outright so that a test
# can see the question asked and write the answer, without a network and
# without monkeypatching a name this module imported.
type Get = Callable[..., httpx2.Response]

# Prometheus's range-query endpoint, after whatever base URL it is reached at.
RANGE_QUERY_PATH: Final = "/api/v1/query_range"

# The parameters it takes. `step` is a minute, because a minute is what a bucket
# is.
QUERY: Final = "query"
START: Final = "start"
END: Final = "end"
STEP: Final = "step"
A_MINUTE_STEP: Final = "60s"

_TIMEOUT_SECONDS: Final = 10.0

# What is said of an address in its place, where it may hold a password.
_AN_ADDRESS_NOT_SAID: Final = "what PROMETHEUS_BASE_URL says"

# Where the samples are in Prometheus's answer: `data.result[*].values`, each a
# `[unix_seconds, "value"]` pair.
DATA: Final = "data"
RESULT: Final = "result"
VALUES: Final = "values"

# Where a refusal says why.
ERROR_TYPE: Final = "errorType"
ERROR: Final = "error"

# What reading one of its answers in another shape raises, and an `OSError`, which
# `datetime.fromtimestamp` refuses a time past the C library's calendar with. Each is
# `MetricsSourceUnavailable`: raw, a rule's query read so would cost the whole window
# rather than its own series.
_A_SHAPE_THIS_CANNOT_READ: Final = (*UNREADABLE, OSError)

_A_MINUTE: Final = timedelta(minutes=1)

# How far back a figure the window has no reading of is looked for, from the window's
# end and, where that day has none of them, from now. Longer than an incident goes
# unnoticed, so that a service that is down, or whose metrics a deploy renamed, is
# still told from one asked about by the wrong name.
_A_DAY: Final = timedelta(days=1)

# The bucket fields counted in whole numbers. Prometheus answers every value as
# a float, so these are rounded on the way in.
_WHOLE_NUMBERS: Final = frozenset({
    "p50_ms", "p95_ms", "p99_ms", "request_volume",
    "memory_used_bytes", "memory_limit_bytes"
})

# The variable a deployment declares its services in, named in a refusal because it
# is what whoever reads one has to correct.
THE_SERVICES_DECLARED_IN: Final = "TARGET_REPOSITORIES"

# The variables a deployment says in what each figure is asked for by, and which
# service it is of: what to look at where nothing at all is answered.
THE_NAMES_ARE_SET_IN: Final = ("PROMETHEUS_QUERIES", "PROMETHEUS_SERVICE_LABEL")


@dataclass(frozen=True)
class _Queries:
    """What Prometheus is asked for one service's window.

    `by_field` is the expression each field of a bucket is read by, in the order
    they are asked. `answered_without_failing` is the requests the service answered
    without failing, where it counts them by the `code` the error rate is read by,
    asked only for a window with a minute that served requests and has no error rate
    (`_the_minutes_nothing_failed_in`).
    """

    by_field: Mapping[str, str]
    answered_without_failing: str


# The key of the one query below that fills no field of a bucket.
_ANSWERED_WITHOUT_FAILING: Final = "answered_without_failing"

# What each figure is asked for by where a deployment declares no query of its own,
# with the place of the service's matcher marked. Idiomatic PromQL over the series a
# service conventionally exposes; each answers one value per minute, labelled with the
# end of the minute it describes.
#
# In the order they are asked, a declared one in its figure's own place. The requests
# come before the error rate: a minute whose requests were read by then can be read for
# its error rate too, so one that comes back without it has not failed. The other way
# round, a minute that ended between the two would be read as one that failed nothing.
_BY_DEFAULT: Final[Mapping[str, str]] = {
    "request_volume": "sum(increase(http_requests_total{<service>}[1m]))",
    "error_rate": (
        'sum(rate(http_requests_total{code=~"5..",<service>}[1m]))'
        " / sum(rate(http_requests_total{<service>}[1m]))"
    ),
    "p50_ms": 'max(http_request_duration_seconds{quantile="0.5",<service>}) * 1000',
    "p95_ms": 'max(http_request_duration_seconds{quantile="0.95",<service>}) * 1000',
    "p99_ms": 'max(http_request_duration_seconds{quantile="0.99",<service>}) * 1000',
    "memory_used_bytes": "max(max_over_time(process_resident_memory_bytes{<service>}[1m]))",
    "memory_limit_bytes": "max(container_spec_memory_limit_bytes{<service>})",
    "process_start_time_seconds": "max(process_start_time_seconds{<service>})",
    "cpu_used_cores": "sum(rate(container_cpu_usage_seconds_total{<service>}[1m]))",
    "cpu_limit_cores": 'sum(kube_pod_container_resource_limits{resource="cpu",<service>})',
    "cache_hit_ratio": "avg(cache_hit_ratio{<service>})",
    _ANSWERED_WITHOUT_FAILING: 'sum(increase(http_requests_total{code=~"[1-4]..",<service>}[1m]))'
}


def _the_queries_over(whose: str, declared: DeclaredQueries) -> _Queries:
    """The queries over the series `whose` matches - a label matcher, or nothing for
    every series there is - each figure's as `declared`, or as it is by default."""
    asked = {figure: _narrowed(query, whose)
             for figure, query in {**_BY_DEFAULT, **declared.as_declared()}.items()}
    answered_without_failing = asked.pop(_ANSWERED_WITHOUT_FAILING)

    return _Queries(by_field=asked, answered_without_failing=answered_without_failing)


# The mark with nothing beside it in its braces, and with one of the commas beside it.
_THE_MARK_ALONE: Final = re.compile(rf"\{{\s*{THE_SERVICES_MATCHER}\s*\}}")
_THE_MARK_AND_A_COMMA: Final = re.compile(
    rf"\s*,\s*{THE_SERVICES_MATCHER}|{THE_SERVICES_MATCHER}\s*,\s*"
)


def _narrowed(query: str, whose: str) -> str:
    """`query` with the matcher `whose` wherever it marks the service.

    Where there is no matcher the mark goes with a comma beside it, since a selector
    that opens with one is no PromQL, and with the braces it leaves empty. The matcher
    is put in as it is and never as a pattern's replacement: a name's escapes would be
    read as that pattern's own.
    """
    if whose:
        return query.replace(THE_SERVICES_MATCHER, whose)

    bare = _THE_MARK_AND_A_COMMA.sub("", _THE_MARK_ALONE.sub("", query))

    return bare.replace(THE_SERVICES_MATCHER, "")


def _the_queries_for(service: str, settings: PrometheusSettings) -> _Queries:
    """What `service` is read by: its own series, where a label tells them from
    another's, and every series where none does.

    The name is written as a JSON string, whose escapes PromQL's double-quoted
    strings all read: unescaped, a quote in it would end the matcher early.
    """
    label = settings.prometheus_service_label
    whose = f"{label}={json.dumps(service, ensure_ascii=False)}" if label else ""

    return _the_queries_over(whose, settings.prometheus_queries)


# What is asked where no label tells the services apart and no query is declared.
# Public because a stand-in for Prometheus has to answer exactly these;
# `answered_without_failing` is asked only where one of them went unanswered.
QUERIES: Final[Mapping[str, str]] = _the_queries_over("", DeclaredQueries()).by_field

# The one figure every service has that another reports: the platform's exporter, as it
# does the limits, and not the service. A platform that runs none leaves it out for good,
# and nothing else a minute says of the service is worth less for that.
_THE_PLATFORM_REPORTS: Final = "cpu_used_cores"

# The limit that is reported as nought where none is set: cAdvisor says so of a container
# with no limit on its memory. Kept, it is a limit of nothing, which every use is over.
_NOUGHT_WHERE_NONE_IS_SET: Final = "memory_limit_bytes"

# The fields a bucket cannot be without. Of the others, the two limits and the hit
# ratio are absent from a service that sets no limit or keeps no cache, and the CPU in
# use from one whose platform does not report it. Absent is what `None` says about each.
_EVERY_BUCKET_NEEDS: Final = frozenset(QUERIES) - {
    "memory_limit_bytes", "cpu_limit_cores", "cache_hit_ratio", _THE_PLATFORM_REPORTS
}

# The figures that were there at some time, whatever became of the service, where each
# is asked for by the right name. The error rate is not one: a service that has never
# failed has no series for it, so `_the_minutes_nothing_failed_in` asks after it beside
# what did not fail. The CPU in use is one, though a bucket does without it: every
# service uses some, so none in a whole day is worth saying, and any is a sign that the
# service is heard from.
_EVERY_SERVICE_HAS_HAD: Final = (_EVERY_BUCKET_NEEDS - {"error_rate"}) | {_THE_PLATFORM_REPORTS}


def what_the_series_is(service: str,
                       query: SeriesQuery,
                       settings: PrometheusSettings) -> SeriesKind:
    """What a rule's series measures of `service`, and the unit its metric's name
    carries.

    The error rate where `query` is the one that service's error rate is read by,
    and a latency where it is one its latency is read by, however either is laid out
    (`_as_promql_reads_it`). A paging rule over either watches a figure every reader
    of the incident is already given, and whoever says what the rule watched would
    otherwise say it twice. A rule over every service's errors together is neither:
    where a label tells the services apart, that is another number.

    The unit is the name's, followed only through what keeps it
    (`prometheus_units`)."""
    return SeriesKind(measures=_what_it_measures(query, _the_queries_for(service, settings)),
                      unit=the_unit_its_name_carries(query))


# The fields whose queries are a latency: how long requests took, at a quantile.
_LATENCIES: Final = ("p50_ms", "p95_ms", "p99_ms")


def _what_it_measures(query: str, queries: _Queries) -> Measure:
    field = _the_field_read_by(query, queries)

    if field == "error_rate":
        return Measure.ERROR_RATE

    if field in _LATENCIES:
        return Measure.LATENCY

    return Measure.OTHER


def _the_field_read_by(query: str, queries: _Queries) -> str | None:
    """The bucket field `query` is the one to read, however it is laid out, or
    `None` where it reads none of them."""
    laid_out = _as_promql_reads_it(query)

    return next((field for field, its_query in queries.by_field.items()
                 if _as_promql_reads_it(its_query) == laid_out), None)


# A string in PromQL, in whichever of its three quotes.
_A_STRING: Final = r""""(?:[^"\\]|\\.)*"|'(?:[^'\\]|\\.)*'|`[^`]*`"""
_A_STRING_OR_WHITESPACE: Final = re.compile(rf"({_A_STRING})|\s+")
_A_SELECTORS_MATCHERS: Final = re.compile(rf"\{{((?:{_A_STRING}|[^{{}}\"'`])*)\}}")
_A_MATCHER: Final = re.compile(rf"(?:{_A_STRING}|[^,\"'`])+")


def _as_promql_reads_it(query: str) -> str:
    """`query` without what PromQL reads nothing into: whitespace outside a string,
    and the order of the matchers in a selector."""
    closed_up = _A_STRING_OR_WHITESPACE.sub(lambda found: found[1] or "", query)

    return _A_SELECTORS_MATCHERS.sub(
        lambda selector: f"{{{','.join(sorted(_A_MATCHER.findall(selector[1])))}}}", closed_up
    )


def buckets_between(service: str,
                    started_at: datetime,
                    ended_at: datetime,
                    settings: PrometheusSettings,
                    get: Get = httpx2.get,
                    *,
                    rule_series: RuleSeries | None,
                    reported_by: str | None,
                    now: Callable[[], datetime] = utc_now) -> list[MetricBucket]:
    """The minute buckets of `service` between two instants, as Prometheus
    reports them.

    Its own series alone, where the settings name the label that tells one
    service's from another's and every declared query carries it. Where they do not,
    series are read whoever's they are, and
    `reported_by` is the service they are all said to be of - or `None` where the
    deployment has not said, and then they are read as those of whichever service is
    asked about. Asked about any other, this refuses, and Prometheus is asked
    nothing: the minutes would come back in the shape of a right answer and be
    another service's.

    One query per field, and the answers joined by minute: a sample at `t`
    describes the minute that ended at `t`, so it fills the bucket that began a
    minute earlier. The window is asked for by the ends of its minutes, up to
    the end of the minute it ends in, finished or not - asking is what lets a
    source that can report that minute do so.

    A window with no whole minute in it holds no minute, and is answered so
    without asking: asked, its first minute's end is after its last's, a range
    Prometheus refuses, and the refusal would read as a source nobody could
    reach.

    A minute with no reading of the CPU in use is served without it: the platform
    reports that figure and not the service, and one that reports none leaves
    everything else the minute says to be read.

    A figure every service has had and the window has no reading of is asked for
    once more, over the day the window ends (`_refuse_figures_that_never_were`). The
    CPU in use, where it alone is not there either, is warned of. Any other that is
    not, beside some that are, is `MetricsSourceUnavailable`, naming its query: each
    of the window's minutes lacks it, and dropped for that they would say that
    nobody heard from a service that is up. Where that day has none of them, they
    are looked for in the day up to `now`, and those missing there beside others
    that are not are named in the same way. Where neither day has any, nobody heard
    from the service: the window is empty, and a warning says where its names are
    set, since one whose names are all wrong looks the same.

    `rule_series` is one more query, the paging rule's own, asked the same way
    and set on each minute it answers for - or, where it is a query a field was
    just read by, that field's readings. Where Prometheus refuses it, answers
    it in a shape this cannot read, or answers nothing, the window is served
    without it: the rule's query is whatever somebody wrote into the rule, and
    a query Argus could not read costs the window its sixth series rather than
    the five every other judgement rests on.
    """
    if reported_by is not None and service != reported_by:
        read_as_one = settings.why_it_tells_no_services_apart((reported_by, service))

        if read_as_one is not None:
            raise MetricsSourceUnavailable(
                f"the metrics at [{_without_a_password(settings.prometheus_base_url)}] are "
                f"[{reported_by}]'s, and [{service}] is not in {THE_SERVICES_DECLARED_IN}: "
                f"{read_as_one}"
            )

    first = _the_first_minute_in(started_at)
    last = _the_minute_of(ended_at)

    if last < first:
        return []

    url = f"{settings.prometheus_base_url}{RANGE_QUERY_PATH}"
    window = {
        START: str((first + _A_MINUTE).timestamp()),
        END: str((last + _A_MINUTE).timestamp()),
        STEP: A_MINUTE_STEP
    }
    queries = _the_queries_for(service, settings)
    readings: dict[datetime, dict[str, float]] = defaultdict(dict)

    for field, query in queries.by_field.items():
        for minute, value in _samples_in(_asked(get, url, {QUERY: query, **window})):
            if value or field != _NOUGHT_WHERE_NONE_IS_SET:
                readings[minute][field] = value

    _refuse_figures_that_never_were(get, url, last + _A_MINUTE, readings, queries, service,
                                    settings, now)

    # Before the rule's readings, which are these fields' own where the rule's
    # query is one of theirs.
    for minute in _the_minutes_nothing_failed_in(get, url, window, readings, queries,
                                                 last + _A_MINUTE, service):
        readings[minute]["error_rate"] = 0.0

    rule_readings = (
        _the_rules_readings(get, url, window, rule_series, readings, queries)
        if rule_series is not None
        else {}
    )

    return [
        MetricBucket.model_validate(
            {
                "bucket_id": minute,
                **_as_fields(readings[minute]),
                RULE_READING_FIELD: rule_readings.get(minute)
            }
        )
        for minute in sorted(readings)
        # A minute missing a reading every bucket needs is not reported at all,
        # rather than reported as zero: a bucket of zeros describes a service
        # serving nothing, which is a different incident from one nobody heard
        # about.
        if readings[minute].keys() >= _EVERY_BUCKET_NEEDS
    ]


def _refuse_figures_that_never_were(get: Get,
                                    url: str,
                                    until: datetime,
                                    fields: Mapping[datetime, Mapping[str, float]],
                                    queries: _Queries,
                                    service: str,
                                    settings: PrometheusSettings,
                                    now: Callable[[], datetime]) -> None:
    """Raises `MetricsSourceUnavailable` where a figure every service has had is in
    none of the minutes read nor in the day before `until`, and another of them is - or,
    where none is, where the day up to `now` has another and not it.

    The CPU in use, missing alone, is logged as a warning and not raised: the minutes
    are served without it, and either the platform reports none or it goes by another
    name, which only whoever set the names can tell. Missing beside others, it is named
    with them.

    A figure is said to be named wrong only beside one that is named right. Where
    neither day has any, nobody heard from the service, and that is logged as a warning
    and not raised: it is down, or new, or its names are all wrong, and nothing
    Prometheus answers tells these apart.

    The window alone does not say which it is. An idle service answers its latency
    with `NaN`, which is no reading; one that is down answers nothing; and one whose
    metrics a deploy renamed has stopped answering under the old name. Each is asked
    for by the right name, had its series that day, and is left for the window to say.

    A day with none of them says nothing of their names: its samples aged out, or were
    never taken. Today's are asked for then, in a range of their own, since one from
    `until` to now may hold more points than Prometheus answers with. A window that
    ends in the present asks nothing more: its day is today. An incident whose figures
    were all renamed since, read once its samples are gone, is therefore answered with
    an empty window, and with no warning where today's names are the ones asked by.

    Asked by the figure's own query, so that what is tried is what was read by. A
    latency is therefore looked for at its quantile, which a histogram has none of.
    """
    never_there = {
        field: query
        for field, query in queries.by_field.items()
        if field in _EVERY_SERVICE_HAS_HAD
        and not any(field in reading for reading in fields.values())
        and not _it_was_there(get, url, query, until)
    }
    days_to = [until]
    today = _the_minute_of(now())

    if never_there.keys() == _EVERY_SERVICE_HAS_HAD and until < today:
        days_to.append(today)
        never_there = {field: query for field, query in never_there.items()
                       if not _it_was_there(get, url, query, today)}

    if never_there.keys() == _EVERY_SERVICE_HAS_HAD:
        logger.warning(
            "no metrics of the service, which is down, new or asked for by the wrong names",
            extra={
                "service": service,
                "address": _without_a_password(settings.prometheus_base_url),
                "looked_in_the_days_to": [to_iso(day_to) for day_to in days_to],
                "names_are_set_in": list(THE_NAMES_ARE_SET_IN)
            }
        )
    elif never_there.keys() == {_THE_PLATFORM_REPORTS}:
        logger.warning(
            "no CPU use of the service, which nothing reports, is asked for by the wrong "
            "name or is scraped too seldom for its query's range",
            extra={
                "service": service,
                "query": never_there[_THE_PLATFORM_REPORTS],
                "looked_in_the_days_to": [to_iso(day_to) for day_to in days_to],
                "names_are_set_in": list(THE_NAMES_ARE_SET_IN)
            }
        )
    elif never_there:
        raise _nothing_under(never_there, service, *days_to)


def _without_a_password(address: str) -> str:
    """`address` without the user and password it may carry, for a log or a refusal to
    say, or where it is set, for one they cannot be told from the rest of.

    An `@` left in it is such a one: a password with a slash in it ends the host early,
    and one with no scheme before it has no host at all.
    """
    try:
        said = str(httpx2.URL(address).copy_with(userinfo=b""))
    except httpx2.InvalidURL:
        return _AN_ADDRESS_NOT_SAID

    return _AN_ADDRESS_NOT_SAID if "@" in said else said


def _nothing_under(queries: Mapping[str, str],
                   service: str,
                   *days_to: datetime) -> MetricsSourceUnavailable:
    """What is said of figures nothing answered in the day before each of `days_to`,
    each with the query it was asked for by: that is what has to be corrected."""
    days = " nor in ".join(f"the day to [{to_iso(until)}]" for until in days_to)
    asked = "; ".join(f"{figure}, asked for by [{query}]" for figure, query in queries.items())

    return MetricsSourceUnavailable(
        f"Prometheus had nothing for [{service}] in {days} under: "
        f"{asked}. It is named otherwise there, nothing reports it or has yet, or it is "
        f"scraped too seldom for the range its query reads"
    )


def _it_was_there(get: Get, url: str, query: str, until: datetime) -> bool:
    """Whether `query` was answered with anything in the day before `until`, a value
    that is no number among it: a series says `NaN` only where there is a series."""
    answer = _asked(get, url, {
        QUERY: query,
        START: str((until - _A_DAY).timestamp()),
        END: str(until.timestamp()),
        STEP: A_MINUTE_STEP
    })

    with _in_a_shape_this_reads():
        return any(series[VALUES] for series in answer[DATA][RESULT])


def _the_minutes_nothing_failed_in(get: Get,
                                   url: str,
                                   window: Mapping[str, str],
                                   fields: Mapping[datetime, Mapping[str, float]],
                                   queries: _Queries,
                                   until: datetime,
                                   service: str) -> list[datetime]:
    """The minutes with no error rate because the service has not failed yet.

    A client library exports a labelled counter from its first count on, so a
    service that has not answered a 5xx since it started has no 5xx series, and
    the error rate of a minute it served well is answered with nothing. Read as a
    minute nobody heard about, every calm minute before a first failure goes, and
    an incident is judged on its own minutes alone.

    A minute that answered requests under a `code` that is no failure, where the
    failures would have been counted beside them. One whose requests are counted
    under another label is no such minute: its failures are out of this query's
    sight, and nothing says there were none. Asked once for the window, and only
    where some minute with requests lacks the reading - so a window that reads
    whole asks nothing it did not ask before.

    `MetricsSourceUnavailable` where requests were served and nothing counts them by
    such a `code` at all: no minute of the window has an error rate, none answered
    without failing, and neither query had an answer in the day before `until`. A
    service named so would otherwise lose every minute, in silence.
    """
    unread = {minute for minute, reading in fields.items()
              if "error_rate" not in reading and reading.get("request_volume", 0) > 0}

    if not unread:
        return []

    answered = _samples_in(_asked(get, url, {QUERY: queries.answered_without_failing,
                                         **window}))

    if not answered and not any("error_rate" in reading for reading in fields.values()):
        both = {"error_rate": queries.by_field["error_rate"],
                _ANSWERED_WITHOUT_FAILING: queries.answered_without_failing}

        if not any(_it_was_there(get, url, query, until) for query in both.values()):
            raise _nothing_under(both, service, until)

    return [minute for minute, requests in answered if minute in unread and requests > 0]


def _the_rules_readings(get: Get,
                        url: str,
                        window: Mapping[str, str],
                        rule_series: RuleSeries,
                        fields: Mapping[datetime, Mapping[str, float]],
                        queries: _Queries
                        ) -> dict[datetime, RuleReading]:
    """The rule's series by minute, or nothing where Prometheus would not
    answer it, or answered in a shape this cannot read.

    Taken from `fields`, the readings the window's own fields were just given,
    where the rule's query is one of theirs. Asked again, a minute still moving
    answers a second figure, and whoever reads the bucket is then told one
    measurement as two.

    Nothing too where it answers with more than one series. An unaggregated
    query is answered once for every instance it matches, and which of them
    paged is the rule's own reduction to decide - read as one, the series
    would be whichever the answer happened to list last.
    """
    field = _the_field_read_by(rule_series.query, queries)

    if field is not None:
        return {
            minute: RuleReading(value=reading[field], worse_when=rule_series.worse_when,
                                line=rule_series.line)
            for minute, reading in fields.items()
            if field in reading
        }

    try:
        answer = _asked(get, url, {QUERY: rule_series.query, **window})

        with _in_a_shape_this_reads():
            series = len(answer[DATA][RESULT])

        samples = _samples_in(answer)
    except MetricsSourceUnavailable:
        logger.warning("rule query unanswered", exc_info=True,
                       extra={"query": rule_series.query})
        return {}

    if series > 1:
        logger.warning("rule query matched several series",
                       extra={"query": rule_series.query, "series": series})
        return {}

    return {
        minute: RuleReading(value=value, worse_when=rule_series.worse_when,
                            line=rule_series.line)
        for minute, value in samples
    }


def _samples_in(answer: Any) -> list[tuple[datetime, float]]:
    """Every sample in one answer that is a number, each against the minute it
    describes - the minute that ended at the sample's own time.

    One that is no number is no reading. Prometheus's arithmetic is IEEE 754's,
    so a ratio over a minute with no requests answers `NaN`, and a summary
    nothing was observed by exports `NaN` for every quantile. Kept, it failed
    the whole window's read where a latency is rounded to a whole number, and
    was judged where it was not: `NaN` compares false with every line, so a
    minute of it was clear of a rule firing above its line and past one firing
    below. Left out, it is a minute missing that reading, which is dropped
    where every bucket needs it and absent where not.

    A sample that is no pair, or a value that does not read as a number at all,
    is not a reading Prometheus withheld but an answer this cannot read, and
    `MetricsSourceUnavailable`.
    """
    with _in_a_shape_this_reads():
        return [
            (datetime.fromtimestamp(float(at), UTC) - _A_MINUTE, reading)
            for series in answer[DATA][RESULT]
            for at, value in series[VALUES]
            if math.isfinite(reading := float(value))
        ]


def _asked(get: Get, url: str, params: Mapping[str, str]) -> Any:
    """One query's answer, or `MetricsSourceUnavailable` saying why there is none.

    Prometheus refuses a query with a status and an envelope naming the fault;
    its reason travels on in the error, since it is the one thing a reader can
    act on. The transport's own errors stop here too, so nothing above this
    module learns which library asked.
    """
    try:
        response = get(url, params=params, timeout=_TIMEOUT_SECONDS)
    except httpx2.InvalidURL as error:
        # By its type, and with nothing behind it to be logged: its words quote the part
        # of the address it could not read, which may be part of a password.
        raise MetricsSourceUnavailable(
            f"Prometheus could not be asked, which takes an address in PROMETHEUS_BASE_URL: "
            f"{type(error).__name__}"
        ) from None
    except REQUEST_FAILED as error:
        raise MetricsSourceUnavailable(
            f"Prometheus could not be reached: {said_in_its_words(error)}"
        ) from error

    if response.is_error:
        raise MetricsSourceUnavailable(
            f"Prometheus refused the query with {response.status_code}: "
            f"{_the_reason_in(response)}"
        )

    with _in_a_shape_this_reads():
        return response.json()


@contextmanager
def _in_a_shape_this_reads() -> Iterator[None]:
    """Reading an answer Prometheus gave, or `MetricsSourceUnavailable` where the
    answer is in a shape this cannot read.

    Around the reading alone, never the asking: a Prometheus that would not
    answer is said in its own words. What failed here is said with its type as
    well, since a `KeyError`'s own words are only the key it missed.
    """
    try:
        yield
    except _A_SHAPE_THIS_CANNOT_READ as error:
        raise MetricsSourceUnavailable(
            f"Prometheus answered in a shape this cannot read: {said_with_its_type(error)}"
        ) from error


def _the_reason_in(response: httpx2.Response) -> str:
    """Prometheus's own account of a refusal - its `errorType` and `error` - or
    the body as it came, where the body is not its envelope."""
    try:
        envelope = response.json()

        return f"{envelope[ERROR_TYPE]}: {envelope[ERROR]}"
    except UNREADABLE:
        return response.text


def _the_minute_of(moment: datetime) -> datetime:
    return moment.replace(second=0, microsecond=0)


def _the_first_minute_in(moment: datetime) -> datetime:
    """The first minute to begin at or after `moment` - one that began before
    it is not in a window starting there."""
    minute = _the_minute_of(moment)

    return minute if minute == moment else minute + _A_MINUTE


def _as_fields(reading: Mapping[str, float]) -> dict[str, float | int]:
    """One minute's readings, the whole-number fields rounded.

    Rounded rather than truncated: `* 1000` on a float answers
    119.99999999999999 for a latency measured as 120.
    """
    return {
        field: round(value) if field in _WHOLE_NUMBERS else value
        for field, value in reading.items()
    }

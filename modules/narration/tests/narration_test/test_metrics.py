"""One minute of the service's metrics, as a row on the page.

Nothing here judges the incident. `elevated` is the mark a reader's eye lands
on and nothing more - the judgement of which minutes departed from the baseline
was made by `anomaly` while the investigation ran, and is already in
the narration as the onset.

The threshold is stated here rather than imported, deliberately. It is the same
figure the Target Service's own console reddens a row at, copied rather than
shared: the two screens sit side by side during a demo, and one that marked a
different set of minutes than the other would make a reader translate between
them. A test that read the figure out of the code could not notice the day the
two stopped agreeing.

The memory column is the one figure here that is rendered rather than reported.
A working set is nine digits changing in their middle, which is a column nobody
can see a climb in, and it means nothing without the ceiling it is approaching -
so the row says both, in the units a dashboard says them in.

A restart is the one thing here no single minute can say. A minute carries when
the process serving it began, and a process that began again is seen only as a
start later than the minute before's - so the mark is made once the minutes are
in order, not as each row is built.
"""

from __future__ import annotations

from datetime import datetime
from typing import Final

import pytest
from argus_testkit import Assertion, Scenario, all_of, the_answer_was
from core import parse_iso
from evidence_contract import MetricBucket, RuleReading
from narration.metrics import BucketRow, a_bucket_row, in_minute_order

THE_RATE_A_MINUTE_IS_MARKED_AT = 0.05
# How far either side of the mark a rate is put to fall clearly on that side.
SOME_MARGIN = 0.01
SOME_ERROR_RATE = 0.31
DONT_CARE_ERROR_RATE = 0.01

AN_EARLIER_MINUTE = "2026-08-30T10:13:00Z"
SOME_MINUTE = "2026-08-30T10:14:00Z"
A_LATER_MINUTE = "2026-08-30T10:15:00Z"

A_MEGABYTE = 1024**2
A_GIGABYTE = 1024**3

# What the service is allowed, some use well inside it, and a working set past
# a gigabyte and short of the limit.
SOME_MEMORY_LIMIT = 2 * A_GIGABYTE
SOME_MEMORY_USED = 440 * A_MEGABYTE
A_WORKING_SET_PAST_A_GIGABYTE = 1946 * A_MEGABYTE

# What the service had between its replicas, and some use well inside it; a
# saturated minute uses the capacity itself.
SOME_CPU_CAPACITY = 3.0
SOME_CPU_USED = 0.77

# A cache answering none of the lookups - a reading, not the blank of a service
# with no cache.
NO_HITS = 0.0

DONT_CARE_STARTED_AT = 1_756_000_000.0
SOME_PROCESS_STARTED_AT = 1_756_000_000.0
# Its replacement, begun a minute and a half on: any later moment would do.
A_REPLACEMENT_STARTED_AT = SOME_PROCESS_STARTED_AT + 90
# A process begun a minute and a half before it, still serving beside it: what
# the start time falls back to once the newest replicas go, as a scale-out put
# back leaves it. Any earlier moment would do.
AN_OLDER_PROCESS_STARTED_AT = SOME_PROCESS_STARTED_AT - 90

# Which way the paging rule's series gets worse: the row shows the value alike
# either way.
DONT_CARE_DIRECTION: Final = "above"

# The latencies and volume of a minute, which no test here sets.
DONT_CARE_P50_MS = 120
DONT_CARE_P95_MS = 240
DONT_CARE_P99_MS = 420
DONT_CARE_REQUEST_VOLUME = 200


@pytest.mark.unit
def test_a_minute_over_the_threshold_is_marked() -> None:
    # The mark a reader scanning ninety rows actually navigates by.
    a_rate_over_the_threshold = THE_RATE_A_MINUTE_IS_MARKED_AT + SOME_MARGIN

    Scenario() \
        .given(a_bad_minute := _a_bucket(error_rate=a_rate_over_the_threshold)) \
        .when(lambda: a_bucket_row(a_bad_minute)) \
        .then(_it_is_marked(expected=True))


@pytest.mark.unit
def test_a_minute_under_the_threshold_is_not_marked() -> None:
    # Most of the window is this. A page that marked ordinary trade would be a
    # page with nothing to find.
    a_rate_under_the_threshold = THE_RATE_A_MINUTE_IS_MARKED_AT - SOME_MARGIN

    Scenario() \
        .given(a_quiet_minute := _a_bucket(error_rate=a_rate_under_the_threshold)) \
        .when(lambda: a_bucket_row(a_quiet_minute)) \
        .then(_it_is_marked(expected=False))


@pytest.mark.unit
def test_a_minute_exactly_at_the_threshold_is_marked() -> None:
    # Which side of the line the line itself falls on. The shop's console
    # reddens at the figure rather than past it, and a page disagreeing by one
    # row is a page a reader has to reconcile.
    Scenario() \
        .given(
            a_minute_right_on_the_line := _a_bucket(
                error_rate=THE_RATE_A_MINUTE_IS_MARKED_AT
            )
        ) \
        .when(lambda: a_bucket_row(a_minute_right_on_the_line)) \
        .then(_it_is_marked(expected=True))


@pytest.mark.unit
def test_a_minute_keeps_its_own_identity_and_gains_a_clock_time() -> None:
    # `bucket_id` is what the row is keyed and linked by - a finding's link
    # lands on it - so it stays exactly as it arrived. `when` is that same
    # identity said out loud, for a reader beside a wall clock.
    the_clock_time_it_reads_as = datetime.fromisoformat(SOME_MINUTE).strftime("%H:%M")

    Scenario() \
        .given(a_minute := _a_bucket(minute=SOME_MINUTE)) \
        .when(lambda: a_bucket_row(a_minute)) \
        .then(all_of(_it_is_keyed_by(SOME_MINUTE), _it_reads_as(the_clock_time_it_reads_as)))


@pytest.mark.unit
def test_a_minutes_numbers_are_the_ones_that_were_measured() -> None:
    # Nothing here is rounded, scaled or recomputed. The row is the reading,
    # arranged - and a page that quietly adjusted a latency would be reporting
    # a service nobody ran.
    Scenario() \
        .given(
            a_measured_minute := _a_bucket(
                error_rate=SOME_ERROR_RATE,
                process_start_time_seconds=SOME_PROCESS_STARTED_AT
            )
        ) \
        .when(lambda: a_bucket_row(a_measured_minute)) \
        .then(_it_reports_what_was_measured(a_measured_minute))


@pytest.mark.unit
def test_memory_is_said_against_the_limit_it_is_measured_against() -> None:
    # A working set on its own answers nothing. The only question a reader asks
    # of this column is how near the ceiling the service has got, so the row
    # carries both ends of that comparison.
    Scenario() \
        .given(
            a_minute_using_a_fifth_of_its_limit := _a_bucket(
                memory_used_bytes=SOME_MEMORY_USED,
                memory_limit_bytes=SOME_MEMORY_LIMIT
            )
        ) \
        .when(lambda: a_bucket_row(a_minute_using_a_fifth_of_its_limit)) \
        .then(_it_says_the_memory_is("440 MB of 2.0 GB"))


@pytest.mark.unit
def test_a_working_set_past_a_gigabyte_is_said_in_gigabytes() -> None:
    # The unit follows the figure, the way every dashboard a reader has seen
    # does it. `1946 MB of 2.0 GB` is one fact in two units, and the comparison
    # is the only reason both are on the row.
    Scenario() \
        .given(
            a_minute_near_its_limit := _a_bucket(
                memory_used_bytes=A_WORKING_SET_PAST_A_GIGABYTE,
                memory_limit_bytes=SOME_MEMORY_LIMIT
            )
        ) \
        .when(lambda: a_bucket_row(a_minute_near_its_limit)) \
        .then(_it_says_the_memory_is("1.9 GB of 2.0 GB"))


@pytest.mark.unit
def test_a_service_with_no_limit_says_what_it_used_and_nothing_more() -> None:
    # A deployment that imposes no limit is ordinary, and it has no ceiling to
    # be near. Saying `of 0 MB` would read as a service already over one.
    Scenario() \
        .given(
            a_minute_with_no_ceiling := _a_bucket(
                memory_used_bytes=SOME_MEMORY_USED, memory_limit_bytes=None
            )
        ) \
        .when(lambda: a_bucket_row(a_minute_with_no_ceiling)) \
        .then(_it_says_the_memory_is("440 MB"))


@pytest.mark.unit
def test_cpu_is_said_against_the_capacity_it_is_measured_against() -> None:
    # A figure in cores means nothing alone: 0.8 is a quiet afternoon across three
    # replicas and an emergency on one.
    Scenario() \
        .given(a_minute_with_headroom := _a_bucket(
            cpu_used_cores=SOME_CPU_USED, cpu_limit_cores=SOME_CPU_CAPACITY
        )) \
        .when(lambda: a_bucket_row(a_minute_with_headroom)) \
        .then(_it_says_the_cpu_is("0.8 of 3.0 cores"))


@pytest.mark.unit
def test_a_minute_at_its_capacity_is_said_to_be_saturated() -> None:
    # The one reading a reader must not have to divide. Usage clamps at capacity,
    # so two equal figures are the whole signal - and a reader scanning a column
    # of pairs is being asked to spot equality rather than read a word.
    Scenario() \
        .given(a_saturated_minute := _a_bucket(
            cpu_used_cores=SOME_CPU_CAPACITY, cpu_limit_cores=SOME_CPU_CAPACITY
        )) \
        .when(lambda: a_bucket_row(a_saturated_minute)) \
        .then(_it_says_the_cpu_is("3.0 of 3.0 cores, saturated"))


@pytest.mark.unit
def test_a_deployment_with_no_cpu_limit_says_what_it_used_and_nothing_more() -> None:
    # The memory column's rule, for the other resource: a deployment that imposes
    # no limit has no ceiling to be near, and `of 0.0 cores` would read as a
    # service already over one.
    Scenario() \
        .given(a_minute_with_no_ceiling := _a_bucket(
            cpu_used_cores=SOME_CPU_USED, cpu_limit_cores=None
        )) \
        .when(lambda: a_bucket_row(a_minute_with_no_ceiling)) \
        .then(_it_says_the_cpu_is("0.8 cores"))


@pytest.mark.unit
@pytest.mark.parametrize(("capacity", "said"), [
    # Still said beside the capacity, which shows a deployment being resized.
    pytest.param(SOME_CPU_CAPACITY, "not reported, of 3.0 cores", id="with-a-capacity"),
    pytest.param(None, None, id="with-none")
])
def test_cpu_nobody_reported_is_never_said_as_a_use_of_none(capacity: float | None,
                                                            said: str | None) -> None:
    Scenario() \
        .given(a_minute_nobody_reported_it_for := _a_bucket(
            cpu_used_cores=None, cpu_limit_cores=capacity
        )) \
        .when(lambda: a_bucket_row(a_minute_nobody_reported_it_for)) \
        .then(_it_says_the_cpu_is(said))


@pytest.mark.unit
def test_a_minute_carrying_the_rules_reading_shows_its_value() -> None:
    # The series the paging rule evaluates, and on an incident in what the
    # service answers the only column that moved. The value alone: which way the
    # rule calls worse is the same on every minute and is not a reading. To three
    # figures, because a backend's average arrives with sixteen and nobody reads
    # past the third.
    some_share = 0.8823529411764706

    Scenario() \
        .given(a_minute_read_for_a_rule := _a_bucket(
            rule_reading=RuleReading(value=some_share, worse_when=DONT_CARE_DIRECTION)
        )) \
        .when(lambda: a_bucket_row(a_minute_read_for_a_rule)) \
        .then(_it_shows_the_rules_reading("0.882"))


@pytest.mark.unit
def test_a_reading_in_the_thousands_is_shown_whole() -> None:
    # A latency series reads in the thousands of milliseconds on a slow minute,
    # beside the p95 column showing the same minute in full. Three figures there
    # was `1.7e+03`: an exponent nobody reads a table in, rounding away digits
    # the column beside it keeps.
    some_latency = 1696.4285714285713

    Scenario() \
        .given(a_slow_minute := _a_bucket(
            rule_reading=RuleReading(value=some_latency, worse_when=DONT_CARE_DIRECTION)
        )) \
        .when(lambda: a_bucket_row(a_slow_minute)) \
        .then(_it_shows_the_rules_reading("1696"))


@pytest.mark.unit
def test_a_small_fraction_keeps_three_figures_without_an_exponent() -> None:
    # The other end of the same rule: a share far below one keeps its three
    # figures, written out in zeros rather than as `1.53e-05`.
    some_small_share = 0.000015342

    Scenario() \
        .given(a_minute_read_for_a_rare_event := _a_bucket(
            rule_reading=RuleReading(value=some_small_share, worse_when=DONT_CARE_DIRECTION)
        )) \
        .when(lambda: a_bucket_row(a_minute_read_for_a_rare_event)) \
        .then(_it_shows_the_rules_reading("0.0000153"))


@pytest.mark.unit
def test_a_reading_that_is_no_number_is_shown_as_prometheus_wrote_it() -> None:
    # A ratio over nothing but its numerator answers +Inf, and the page shows
    # the minute rather than failing on it.
    what_prometheus_answers = float("inf")

    Scenario() \
        .given(a_minute_read_as_no_number := _a_bucket(
            rule_reading=RuleReading(value=what_prometheus_answers,
                                     worse_when=DONT_CARE_DIRECTION)
        )) \
        .when(lambda: a_bucket_row(a_minute_read_as_no_number)) \
        .then(_it_shows_the_rules_reading("+Inf"))


@pytest.mark.unit
def test_a_minute_carrying_no_rules_reading_shows_none() -> None:
    # A minute read for no rule has no such reading, and none is not a reading
    # of zero.
    Scenario() \
        .given(a_minute_read_for_no_rule := _a_bucket(rule_reading=None)) \
        .when(lambda: a_bucket_row(a_minute_read_for_no_rule)) \
        .then(_it_shows_the_rules_reading(None))


@pytest.mark.unit
def test_a_minute_carrying_a_cache_hit_ratio_shows_it_as_a_share() -> None:
    # The share of the work the cache carried, said as the error rate beside it
    # is - one figure is never written two ways on one page.
    some_hit_ratio = 0.87

    Scenario() \
        .given(a_minute_of_a_cached_service := _a_bucket(cache_hit_ratio=some_hit_ratio)) \
        .when(lambda: a_bucket_row(a_minute_of_a_cached_service)) \
        .then(_it_shows_the_hit_ratio("87.0%"))


@pytest.mark.unit
def test_a_cache_answering_nothing_shows_a_hit_ratio_of_nothing() -> None:
    # A fast path that has gone is the whole finding of a cache misconfigured,
    # and zero is a reading - not the blank of a service with no cache at all.
    Scenario() \
        .given(a_minute_the_cache_answered_none_of := _a_bucket(cache_hit_ratio=NO_HITS)) \
        .when(lambda: a_bucket_row(a_minute_the_cache_answered_none_of)) \
        .then(_it_shows_the_hit_ratio("0.0%"))


@pytest.mark.unit
def test_a_minute_of_a_service_consulting_no_cache_shows_no_hit_ratio() -> None:
    # A deployment without a fast path has no hit ratio, and none is not a
    # ratio of zero.
    Scenario() \
        .given(a_minute_of_an_uncached_service := _a_bucket(cache_hit_ratio=None)) \
        .when(lambda: a_bucket_row(a_minute_of_an_uncached_service)) \
        .then(_it_shows_the_hit_ratio(None))


@pytest.mark.unit
def test_the_minute_a_new_process_served_is_marked_restarted() -> None:
    # The start time moving on is the restart, and the minute it moves in is the
    # one a reader looks for: a resource leak is cleared there, and a crash
    # begins there. Only that minute: the one after it is served by the
    # replacement still, and marked too it would read as a second restart.
    Scenario() \
        .given(
            a_window_across_a_restart := [
                a_bucket_row(_a_bucket(minute=AN_EARLIER_MINUTE,
                                       process_start_time_seconds=SOME_PROCESS_STARTED_AT)),
                a_bucket_row(_a_bucket(minute=SOME_MINUTE,
                                       process_start_time_seconds=A_REPLACEMENT_STARTED_AT)),
                a_bucket_row(_a_bucket(minute=A_LATER_MINUTE,
                                       process_start_time_seconds=A_REPLACEMENT_STARTED_AT))
            ]
        ) \
        .when(lambda: in_minute_order(a_window_across_a_restart)) \
        .then(_the_restarts_marked_are([
            (AN_EARLIER_MINUTE, False), (SOME_MINUTE, True), (A_LATER_MINUTE, False)
        ]))


@pytest.mark.unit
def test_a_minute_whose_process_began_earlier_than_the_one_above_is_not_marked() -> None:
    # A restart only moves the start time later. One that moves earlier is the
    # newest replicas going - Argus putting back its own scale-out - with every
    # process left serving one that was serving already, and a page calling
    # that minute a restart would send a reader looking for a crash.
    Scenario() \
        .given(
            a_window_across_a_scale_in := [
                a_bucket_row(_a_bucket(minute=AN_EARLIER_MINUTE,
                                       process_start_time_seconds=SOME_PROCESS_STARTED_AT)),
                a_bucket_row(_a_bucket(minute=SOME_MINUTE,
                                       process_start_time_seconds=AN_OLDER_PROCESS_STARTED_AT))
            ]
        ) \
        .when(lambda: in_minute_order(a_window_across_a_scale_in)) \
        .then(_the_restarts_marked_are([(AN_EARLIER_MINUTE, False), (SOME_MINUTE, False)]))


@pytest.mark.unit
def test_a_restart_is_looked_for_once_the_minutes_are_in_order() -> None:
    # The minutes arrive in whatever order the reads returned them, and the
    # minute before a minute is the one on the clock before it, not the one
    # handed over before it.
    Scenario() \
        .given(
            a_replaced_process_read_first := [
                a_bucket_row(_a_bucket(minute=A_LATER_MINUTE,
                                       process_start_time_seconds=A_REPLACEMENT_STARTED_AT)),
                a_bucket_row(_a_bucket(minute=AN_EARLIER_MINUTE,
                                       process_start_time_seconds=SOME_PROCESS_STARTED_AT)),
                a_bucket_row(_a_bucket(minute=SOME_MINUTE,
                                       process_start_time_seconds=SOME_PROCESS_STARTED_AT))
            ]
        ) \
        .when(lambda: in_minute_order(a_replaced_process_read_first)) \
        .then(_the_restarts_marked_are([
            (AN_EARLIER_MINUTE, False), (SOME_MINUTE, False), (A_LATER_MINUTE, True)
        ]))


@pytest.mark.unit
@pytest.mark.parametrize(("limit", "said"), [
    pytest.param(SOME_MEMORY_LIMIT, "not reported, of 2.0 GB", id="beside-a-limit"),
    pytest.param(None, None, id="with-no-limit-either")
])
def test_a_memory_nobody_reported_is_said_to_be_that(limit: int | None, said: str | None) -> None:
    Scenario() \
        .given(a_minute := _a_bucket(memory_used_bytes=None, memory_limit_bytes=limit)) \
        .when(lambda: a_bucket_row(a_minute).memory) \
        .then(the_answer_was(said))


@pytest.mark.unit
@pytest.mark.parametrize(("began_later", "marked"), [
    pytest.param(A_REPLACEMENT_STARTED_AT, True, id="another-process"),
    pytest.param(SOME_PROCESS_STARTED_AT, False, id="the-same-process")
])
def test_a_restart_is_marked_on_the_first_minute_that_says_when_its_process_began(
    began_later: float, *, marked: bool
) -> None:
    # The minute between says nothing of its process: marked, it would claim a restart
    # nobody saw, and taken for the one above it the restart would be lost.
    Scenario() \
        .given(
            rows := [
                a_bucket_row(_a_bucket(minute=AN_EARLIER_MINUTE,
                                       process_start_time_seconds=SOME_PROCESS_STARTED_AT)),
                a_bucket_row(_a_bucket(minute=SOME_MINUTE, process_start_time_seconds=None)),
                a_bucket_row(_a_bucket(minute=A_LATER_MINUTE,
                                       process_start_time_seconds=began_later))
            ]
        ) \
        .when(lambda: in_minute_order(rows)) \
        .then(_the_restarts_marked_are([
            (AN_EARLIER_MINUTE, False), (SOME_MINUTE, False), (A_LATER_MINUTE, marked)
        ]))


@pytest.mark.unit
def test_the_first_minute_shown_is_never_marked_restarted() -> None:
    # Nothing came before it on the page for its start time to have moved
    # from, and a process that began before the window began before anything
    # the page shows.
    Scenario() \
        .given(
            a_lone_minute := [
                a_bucket_row(_a_bucket(minute=SOME_MINUTE,
                                       process_start_time_seconds=A_REPLACEMENT_STARTED_AT))
            ]
        ) \
        .when(lambda: in_minute_order(a_lone_minute)) \
        .then(_the_restarts_marked_are([(SOME_MINUTE, False)]))


def _a_bucket(error_rate: float = DONT_CARE_ERROR_RATE,
              minute: str = SOME_MINUTE,
              memory_used_bytes: int | None = SOME_MEMORY_USED,
              memory_limit_bytes: int | None = SOME_MEMORY_LIMIT,
              cpu_used_cores: float | None = SOME_CPU_USED,
              cpu_limit_cores: float | None = SOME_CPU_CAPACITY,
              cache_hit_ratio: float | None = None,
              process_start_time_seconds: float | None = DONT_CARE_STARTED_AT,
              rule_reading: RuleReading | None = None) -> MetricBucket:
    """One minute of metrics, with latencies and a volume no test here sets."""
    return MetricBucket(
        bucket_id=parse_iso(minute),
        error_rate=error_rate,
        p50_ms=DONT_CARE_P50_MS,
        p95_ms=DONT_CARE_P95_MS,
        p99_ms=DONT_CARE_P99_MS,
        request_volume=DONT_CARE_REQUEST_VOLUME,
        memory_used_bytes=memory_used_bytes,
        memory_limit_bytes=memory_limit_bytes,
        process_start_time_seconds=process_start_time_seconds,
        cpu_used_cores=cpu_used_cores,
        cpu_limit_cores=cpu_limit_cores,
        cache_hit_ratio=cache_hit_ratio,
        rule_reading=rule_reading
    )


def _it_is_marked(*, expected: bool) -> Assertion[BucketRow]:
    def assertion(row: BucketRow) -> bool:
        if row.elevated is not expected:
            raise AssertionError(
                f"Expected a minute at [{row.error_rate}] to be "
                f"[{'marked' if expected else 'left unmarked'}], it was not."
            )

        return True

    return assertion


def _it_is_keyed_by(expected: str) -> Assertion[BucketRow]:
    def assertion(row: BucketRow) -> bool:
        if row.bucket_id != expected:
            raise AssertionError(
                f"Expected the row keyed by [{expected}], got [{row.bucket_id}]."
            )

        return True

    return assertion


def _it_reads_as(expected: str) -> Assertion[BucketRow]:
    def assertion(row: BucketRow) -> bool:
        if row.when != expected:
            raise AssertionError(
                f"Expected the row's time to read as [{expected}], got [{row.when}]."
            )

        return True

    return assertion


def _it_says_the_memory_is(expected: str) -> Assertion[BucketRow]:
    def assertion(row: BucketRow) -> bool:
        if row.memory != expected:
            raise AssertionError(
                f"Expected the memory said as [{expected}], got [{row.memory}]."
            )

        return True

    return assertion


def _it_reports_what_was_measured(measured: MetricBucket) -> Assertion[BucketRow]:
    """Every figure the reading carried, checked against the reading itself.

    The numbers the row repeats rather than renders - memory, CPU and the hit
    ratio are said in a reader's units and have tests of their own above. The
    start time among them: carried for the comparison that finds a restart,
    which a rounded one could miss - two starts rounded alike read as one
    process. Asserted together rather than one test each: they are one claim -
    that the row is the measurement arranged and not a second opinion about it -
    and a failure naming only the first figure to differ would send a reader
    looking for the wrong mistake.
    """
    def assertion(row: BucketRow) -> bool:
        reported = (row.error_rate, row.p50_ms, row.p95_ms, row.p99_ms,
                    row.request_volume, row.process_start_time_seconds)
        expected = (
            measured.error_rate, measured.p50_ms, measured.p95_ms, measured.p99_ms,
            measured.request_volume, measured.process_start_time_seconds
        )

        if reported != expected:
            raise AssertionError(
                f"Expected the figures [{expected}] as measured, got [{reported}]."
            )

        return True

    return assertion


def _it_shows_the_rules_reading(expected: str | None) -> Assertion[BucketRow]:
    def assertion(row: BucketRow) -> bool:
        if row.rule_reading != expected:
            raise AssertionError(
                f"Expected the rule's reading shown as [{expected}], "
                f"got [{row.rule_reading}]."
            )

        return True

    return assertion


def _it_says_the_cpu_is(expected: str | None) -> Assertion[BucketRow]:
    def assertion(row: BucketRow) -> bool:
        if row.cpu != expected:
            raise AssertionError(
                f"Expected the CPU said as [{expected}], got [{row.cpu}]."
            )

        return True

    return assertion


def _it_shows_the_hit_ratio(expected: str | None) -> Assertion[BucketRow]:
    def assertion(row: BucketRow) -> bool:
        if row.cache_hit_ratio != expected:
            raise AssertionError(
                f"Expected the cache hit ratio shown as [{expected}], "
                f"got [{row.cache_hit_ratio}]."
            )

        return True

    return assertion


def _the_restarts_marked_are(expected: list[tuple[str, bool]]) -> Assertion[list[BucketRow]]:
    """The minutes in the order they are shown, each with whether it is marked
    as the one a new process served first.

    Asserted as a list rather than a row at a time, because the claim is about
    order as much as about marks: a restart marked on the right row of a table
    in the wrong order is a restart a reader finds in the wrong place.
    """
    def assertion(rows: list[BucketRow]) -> bool:
        marked = [(row.bucket_id, row.restarted) for row in rows]

        if marked != expected:
            raise AssertionError(f"Expected the minutes marked [{expected}], got [{marked}].")

        return True

    return assertion

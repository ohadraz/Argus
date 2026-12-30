"""The metrics channel: the minutes the onset was measured from.

The channel with nothing to get wrong, and that is the design rather than an
accident - the span belongs to the metrics source, so the model is not offered
a window it could narrow past the onset it was handed. What is left to test is
that the anchor is the alert, that the buckets actually reach the model, and
that an alert with no start time still gets read.
"""

from __future__ import annotations

from datetime import timedelta
from unittest.mock import Mock, call, create_autospec

import pytest
from agent_runtime import RETRIEVED_TAG, ToolDefinition, ToolResult
from argus_testkit import Assertion, Scenario, all_of, the_answer_was
from core import parse_iso, the_second, to_iso
from evidence_contract import MetricBucket, RuleReading
from investigation_agent.minutes import (
    HOW_THE_ROWS_ARE_LAID_OUT,
    WHAT_AN_EMPTY_CELL_IS,
    the_minutes_as_rows,
    what_an_empty_cell_is,
    what_no_minute_means,
)
from investigation_agent.retrieval import MetricsFetcher
from investigation_agent.tools import METRICS_TOOL
from investigation_agent.tools.metrics import metrics_tool, the_metrics_read_around
from investigation_contract import Reading, RetrievalChannel

from investigation_agent_test.framework.assertions.tool_results import the_result_failed
from investigation_agent_test.framework.builders.dispatcher import (
    A_SERVICE,
    AN_ALERT_MOMENT,
    AN_ALERT_TIME,
    a_call_to,
    a_dispatcher,
)

# The column the paging rule's own series is carried under, restated rather than
# imported: it is the name the model reads, and a test that imported it would
# agree with whatever it was renamed to.
THE_RULES_COLUMN = "rule_reading"


@pytest.mark.unit
def test_a_metrics_call_reads_the_span_around_the_alert() -> None:
    # The alert is the anchor because it is the one moment Argus knows the
    # service was unhealthy. The onset is inferred from these very buckets, so
    # anchoring on it would be reading the answer back into the question.
    some_fetch_metrics = create_autospec(MetricsFetcher, instance=True, return_value=[])

    Scenario() \
        .given(
            some_dispatcher := a_dispatcher(reads_metrics=some_fetch_metrics)
        ) \
        .when(
            lambda: some_dispatcher.hold(a_call_to(METRICS_TOOL))
        ) \
        .then(
            _the_metrics_read_were_anchored_on(some_fetch_metrics, AN_ALERT_TIME)
        )


@pytest.mark.unit
def test_a_metrics_call_reads_the_series_the_rule_watches() -> None:
    # The model's own re-read is the read the loop made before its first turn,
    # and has to come back with the same minutes. Read for no rule, it would come
    # back without the one column a quality incident departs in - and a model
    # comparing the two would watch that series vanish.
    some_rule = "kuki-rule"
    some_fetch_metrics = create_autospec(MetricsFetcher, instance=True, return_value=[])

    Scenario() \
        .given(
            some_dispatcher := a_dispatcher(reads_metrics=some_fetch_metrics, rule=some_rule)
        ) \
        .when(
            lambda: some_dispatcher.hold(a_call_to(METRICS_TOOL))
        ) \
        .then(
            _the_metrics_read_were_anchored_on(some_fetch_metrics, AN_ALERT_TIME, some_rule)
        )


@pytest.mark.unit
def test_the_buckets_that_came_back_are_what_the_model_is_shown() -> None:
    # A channel that reads correctly and reports nothing is the failure this
    # catches: the model would see an empty result and conclude the minutes
    # were unremarkable, which is not what was retrieved.
    a_bucket_that_came_back = _a_bucket(minute="2026-08-29T22:16:00Z", error_rate=0.42)
    some_fetch_metrics = create_autospec(
        MetricsFetcher, instance=True, return_value=[a_bucket_that_came_back]
    )

    Scenario() \
        .given(
            some_dispatcher := a_dispatcher(reads_metrics=some_fetch_metrics)
        ) \
        .when(
            lambda: some_dispatcher.hold(a_call_to(METRICS_TOOL))
        ) \
        .then(
            _the_result_shows(a_bucket_that_came_back)
        )


@pytest.mark.unit
def test_the_minutes_are_shown_as_the_opening_shows_them_with_what_the_rows_leave_unsaid(
) -> None:
    # An object each is over three times the size, and too large to send cannot be
    # asked for any narrower. What Argus says of the rows is Argus's own, so it
    # stands before what was retrieved and never inside it.
    some_minutes = [
        _a_bucket(minute="2026-08-29T22:16:00Z", error_rate=0.02),
        _a_bucket(minute="2026-08-29T22:17:00Z", error_rate=0.42)
    ]
    some_fetch_metrics = create_autospec(MetricsFetcher, instance=True,
                                         return_value=some_minutes)

    Scenario() \
        .given(
            some_dispatcher := a_dispatcher(reads_metrics=some_fetch_metrics)
        ) \
        .when(
            lambda: some_dispatcher.hold(a_call_to(METRICS_TOOL))
        ) \
        .then(
            all_of(
                _it_was_retrieved(the_minutes_as_rows(some_minutes)),
                _argus_says_first(HOW_THE_ROWS_ARE_LAID_OUT),
                _argus_says_first(WHAT_AN_EMPTY_CELL_IS)
            )
        )


@pytest.mark.unit
def test_cpu_nobody_reported_is_told_as_that_before_the_rows() -> None:
    some_minutes = [
        _a_bucket(minute="2026-08-29T22:16:00Z", error_rate=0.02).model_copy(
            update={"cpu_used_cores": None})
    ]
    some_fetch_metrics = create_autospec(MetricsFetcher, instance=True,
                                         return_value=some_minutes)

    Scenario() \
        .given(
            some_dispatcher := a_dispatcher(reads_metrics=some_fetch_metrics)
        ) \
        .when(
            lambda: some_dispatcher.hold(a_call_to(METRICS_TOOL))
        ) \
        .then(
            _argus_says_first(what_an_empty_cell_is(some_minutes))
        )


@pytest.mark.unit
def test_the_rules_column_is_explained_before_the_rows_that_carry_it() -> None:
    some_rule = "kuki-rule"
    some_fetch_metrics = create_autospec(MetricsFetcher, instance=True, return_value=[
        _a_bucket(minute="2026-08-29T22:16:00Z", error_rate=0.02).model_copy(
            update={THE_RULES_COLUMN: RuleReading(value=0.4, worse_when="below")})
    ])

    Scenario() \
        .given(
            some_dispatcher := a_dispatcher(reads_metrics=some_fetch_metrics, rule=some_rule)
        ) \
        .when(
            lambda: some_dispatcher.hold(a_call_to(METRICS_TOOL))
        ) \
        .then(
            all_of(
                _argus_says_first(f"the rule that fired ({some_rule})"),
                _argus_says_first("worse when below")
            )
        )


@pytest.mark.unit
def test_a_source_that_answered_with_no_minute_is_said_to_have() -> None:
    # A read that worked and says nothing of the service, in the words the opening
    # has for it: taken for a fact about the service, it reads as one that is well.
    some_fetch_metrics = create_autospec(MetricsFetcher, instance=True, return_value=[])

    Scenario() \
        .given(
            some_dispatcher := a_dispatcher(reads_metrics=some_fetch_metrics)
        ) \
        .when(
            lambda: some_dispatcher.hold(a_call_to(METRICS_TOOL))
        ) \
        .then(
            _the_result_is(what_no_minute_means([], metrics_answered=True))
        )


@pytest.mark.unit
def test_an_alert_with_no_start_time_still_reads_the_metrics() -> None:
    # An alert that never said when it started is not a reason to skip the
    # channel the onset came from. The metrics source has its own idea of
    # where to look when it is given no anchor, and that is the honest thing
    # to pass on rather than an anchor invented here.
    some_fetch_metrics = create_autospec(MetricsFetcher, instance=True, return_value=[])

    Scenario() \
        .given(
            some_dispatcher := a_dispatcher(reads_metrics=some_fetch_metrics, alert_time=None)
        ) \
        .when(
            lambda: some_dispatcher.hold(a_call_to(METRICS_TOOL))
        ) \
        .then(
            _the_metrics_read_were_anchored_on(some_fetch_metrics, None)
        )


@pytest.mark.unit
def test_the_metrics_read_around_a_moment_with_a_fraction_are_the_ones_a_walk_saved() -> None:
    # A walk is saved with every moment to the second. A reading that kept the
    # fraction would be unequal to the one a resumed walk hands back, and the
    # same minutes would be read twice.
    an_alert_time_with_a_fraction = AN_ALERT_MOMENT + timedelta(seconds=7, milliseconds=250)

    Scenario() \
        .given(
            as_the_walk_saved_it := Reading(
                RetrievalChannel.METRICS,
                window_start=the_second(an_alert_time_with_a_fraction)
            )
        ) \
        .when(
            lambda: the_metrics_read_around(an_alert_time_with_a_fraction)
        ) \
        .then(
            the_answer_was(as_the_walk_saved_it)
        )


@pytest.mark.unit
def test_the_metrics_tool_offers_no_window_to_narrow() -> None:
    # The span is the metrics source's own and is already wider than any log
    # window. Offering bounds here would invite the model to narrow the one
    # view that can show it an onset earlier than the one it was given.
    Scenario() \
        .when(
            lambda: metrics_tool()
        ) \
        .then(
            _the_tool_takes_no_arguments()
        )


@pytest.mark.unit
def test_the_metrics_tool_says_what_the_rules_column_is() -> None:
    # A column the model is not told about is a number it has to guess the
    # meaning of, and this is the one reading whose direction its name does not
    # give away: a share of confident answers is worse falling.
    Scenario() \
        .when(
            lambda: metrics_tool()
        ) \
        .then(
            _the_tool_description_names(THE_RULES_COLUMN)
        )


@pytest.mark.unit
def test_the_metrics_tool_says_the_rule_fired_not_that_it_paged() -> None:
    # A rule fires; a person is paged - one word for each.
    Scenario() \
        .when(
            lambda: metrics_tool()
        ) \
        .then(
            all_of(
                _the_tool_description_names("the alert rule that fired"),
                _the_tool_description_avoids("paged")
            )
        )


def _the_tool_description_avoids(word: str) -> Assertion[ToolDefinition]:
    """That the offer never says one word to the model."""
    def assertion(tool: ToolDefinition) -> bool:
        if word in tool.description:
            raise AssertionError(
                f"Expected {tool.name}'s description never to say [{word}], "
                f"got [{tool.description}]."
            )

        return True

    return assertion


@pytest.mark.unit
def test_a_metrics_tier_that_would_not_answer_costs_one_channel_not_the_walk() -> None:
    # The one channel whose reader lets a failure out. Logs, changes and
    # dependencies each catch what their fetch raises and come back as a result
    # the model can read and recover from; metrics does not, so a read tier that
    # will not answer leaves `hold` by exception, leaves `investigate` with
    # it, and ends the run - with every minute already retrieved thrown away and
    # the incident stranded mid-walk, no verdict and nothing said about why.
    #
    # The same read failing *before* the conversation is already handled: it
    # comes back as an investigation with one candidate and no turn bought. So
    # this is the identical failure treated two ways depending on when it lands,
    # and the later one is the expensive way round.
    #
    # `logs.py` gives the reason in as many words: a tier that would not answer
    # is the least of the reasons to throw an investigation away, because it says
    # nothing about the incident at all. Measured on the stack, this ended 2 of 3
    # walks.
    some_fetch_metrics = create_autospec(
        MetricsFetcher,
        instance=True,
        side_effect=TimeoutError("the read tier did not answer in time")
    )

    Scenario() \
        .given(
            some_dispatcher := a_dispatcher(reads_metrics=some_fetch_metrics)
        ) \
        .when(
            lambda: some_dispatcher.hold(a_call_to(METRICS_TOOL))
        ) \
        .then(
            the_result_failed()
        )


def _the_metrics_read_were_anchored_on(reader: Mock,
                                       alert_time: str | None,
                                       rule: str | None = None) -> Assertion[ToolResult]:
    """What the investigated service's metrics were anchored on, and for which rule.

    Compared against `call_args` rather than through `assert_called_once_with`,
    which does not survive a spec built from a `Protocol`: `self` is left on the
    signature, so every comparison fails while printing identically.
    """
    def assertion(dont_care_result: ToolResult) -> bool:
        asked_for = call(service=A_SERVICE, alert_time=alert_time, rule=rule)

        if reader.call_count != 1 or reader.call_args != asked_for:
            raise AssertionError(
                f"Expected the metrics of [{A_SERVICE}] to be read once anchored on "
                f"[{alert_time}] for the rule [{rule}], and they were read {reader.call_count} "
                f"time(s) as {reader.call_args}."
            )

        return True

    return assertion


def _the_result_shows(bucket: MetricBucket) -> Assertion[ToolResult]:
    """The minute, and what it looked like, both legible to the model."""
    def assertion(result: ToolResult) -> bool:
        missing = [
            said for said in (to_iso(bucket.bucket_id), str(bucket.error_rate))
            if said not in result.content
        ]
        if missing:
            raise AssertionError(
                f"Expected the result to show {missing}, got [{result.content}]."
            )

        return True

    return assertion


def _it_was_retrieved(expected: str) -> Assertion[ToolResult]:
    """`expected` is in the result whole, inside the fence what was retrieved is in."""
    def assertion(result: ToolResult) -> bool:
        said_first, _, retrieved = result.content.partition(f"<{RETRIEVED_TAG}")

        if expected not in retrieved:
            raise AssertionError(
                f"Expected [{expected}] among what was retrieved, got [{retrieved}] "
                f"after [{said_first}]."
            )

        return True

    return assertion


def _argus_says_first(expected: str) -> Assertion[ToolResult]:
    """`expected` is said before the fence, as Argus's own words."""
    def assertion(result: ToolResult) -> bool:
        said_first, _, _ = result.content.partition(f"<{RETRIEVED_TAG}")

        if expected not in said_first:
            raise AssertionError(
                f"Expected [{expected}] said before what was retrieved, got [{said_first}]."
            )

        return True

    return assertion


def _the_result_is(expected: str | None) -> Assertion[ToolResult]:
    """All a result says, and that it says it of a read that worked."""
    def assertion(result: ToolResult) -> bool:
        if result.content != expected or result.failed:
            raise AssertionError(
                f"Expected the result [{expected}], and no failure, got [{result.content}], "
                f"failed=[{result.failed}]."
            )

        return True

    return assertion


def _the_tool_description_names(column: str) -> Assertion[ToolDefinition]:
    """That the offer tells the model about one column by its name."""
    def assertion(tool: ToolDefinition) -> bool:
        if column not in tool.description:
            raise AssertionError(
                f"Expected {tool.name}'s description to name [{column}], "
                f"got [{tool.description}]."
            )

        return True

    return assertion


def _the_tool_takes_no_arguments() -> Assertion[ToolDefinition]:
    """Nothing to name is what makes this channel's span reproducible."""
    def assertion(tool: ToolDefinition) -> bool:
        if tool.properties or tool.required:
            raise AssertionError(
                f"Expected {tool.name} to take no arguments, but it offers "
                f"{sorted(tool.properties)} and requires {tool.required}."
            )

        return True

    return assertion


def _a_bucket(minute: str, error_rate: float) -> MetricBucket:
    """One minute of metrics, with only the two numbers a test names.

    The rest are required by the model and irrelevant to every test here, so
    they are fixed rather than parameterised.
    """
    return MetricBucket(
        bucket_id=parse_iso(minute),
        error_rate=error_rate,
        p50_ms=40,
        p95_ms=120,
        p99_ms=220,
        request_volume=500,
        memory_used_bytes=440 * 1024**2,
        process_start_time_seconds=1_756_000_000.0,
        cpu_used_cores=0.77,
        cpu_limit_cores=3.0
    )

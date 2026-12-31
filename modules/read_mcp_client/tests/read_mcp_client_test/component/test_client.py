"""The read tier asked through its client, over the real tier and a real MCP session.

What each question is asked of the port with, and what the port answers back to whoever
asked - whole, in the domain's own types. The ports are stood in for
(`framework.a_served_tier`), so what is held is what crosses the wire between the client
and the tier; what a tool makes of an answer is `read_mcp_server`'s suite's, and how a
platform is asked is its adapter's.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from typing import NamedTuple
from unittest.mock import Mock

import pytest
from argus_testkit.assertions import (
    Assertion,
    all_of,
    an_error_was_raised,
    the_answer_was,
    the_error_mentioned,
)
from argus_testkit.doubles import raising, returning
from argus_testkit.scenario import Scenario, attempting, calling
from deployment_platform import Applied, DeploymentRecord
from evidence_contract import (
    ChangeEvent,
    EvidenceWindows,
    LogEntry,
    LogsRead,
    MetricBucket,
    PodPlacement,
    RuleLine,
    RuleReading,
    RuleSeries,
    SeriesQuery,
    Window,
)
from fix_contract import CodeOutsideThePatch, CodeUse
from log_source import LogSourceUnavailable
from mcp_transport import McpToolError
from read_mcp_client import ReadTier

from read_mcp_client_test.framework.a_served_tier import (
    SOME_REPOSITORY,
    AServedTier,
    a_served_tier,
)
from read_mcp_client_test.framework.builders import (
    a_cause_at,
    a_failure_at,
    a_metric_at,
    a_success_at,
)

SOME_BRANCH = "main"
SOME_SERVICE = "kukibuki-service"
SOME_REVISION = "53f02e9f6cb774f7f5869637bcc879941dcbc82d"
SOME_HEAD = "544cef36a8eaf45c5b030c3d5c21473d8176cef3"
SOME_MINUTE = datetime(2026, 8, 20, 11, 45, tzinfo=UTC)


@pytest.fixture(scope="module")
def a_tier_for_every_test() -> Iterator[AServedTier]:
    """One tier served for the whole module: it keeps nothing between calls, so ports
    forgetting what a test said of them is the whole of putting it back to its start."""
    with a_served_tier() as tier:
        yield tier


@pytest.fixture
def the_tier(a_tier_for_every_test: AServedTier) -> Iterator[AServedTier]:
    """The real read tier, over ports nobody has said the answers of."""
    yield a_tier_for_every_test

    a_tier_for_every_test.forgets()


@pytest.mark.component
def test_a_service_s_log_is_the_source_s_over_the_window_asked_for(the_tier: AServedTier) -> None:
    some_window = _a_window_around(SOME_MINUTE)
    some_logs = [a_success_at(SOME_MINUTE), a_failure_at(SOME_MINUTE)]

    Scenario() \
        .given(calling(returning(the_tier.logs, some_logs))) \
        .when(the_tier.asked(lambda tier: tier.get_log_lines(service=SOME_SERVICE,
                                                             window=some_window))) \
        .then(all_of(
            _the_entries_are(some_logs),
            _the_window_served_was(some_window),
            _it_was_asked_once(the_tier.logs, SOME_SERVICE, some_window.start, some_window.end)
        ))


@pytest.mark.component
def test_a_log_read_narrowed_to_a_text_comes_back_narrowed(the_tier: AServedTier) -> None:
    # The text crosses the protocol under the name the tool takes it by: under any other,
    # the tier would hand over the whole log and the caller would take every line for one
    # that said what it asked about.
    some_text_only_the_failure_says = "request failed"

    Scenario() \
        .given(calling(returning(the_tier.logs, [
            a_success_at(SOME_MINUTE), a_failure_at(SOME_MINUTE), a_cause_at(SOME_MINUTE)
        ]))) \
        .when(the_tier.asked(lambda tier: tier.get_log_lines(
            service=SOME_SERVICE,
            window=_a_window_around(SOME_MINUTE),
            containing=some_text_only_the_failure_says
        ))) \
        .then(_the_entries_are([a_failure_at(SOME_MINUTE)]))


@pytest.mark.component
def test_a_source_that_did_not_answer_is_said_so_in_its_own_words(the_tier: AServedTier) -> None:
    # Never a log with nothing in it: an outage read as silence is a fact about the
    # service that nobody established.
    some_words = "the log is another service's"

    Scenario() \
        .given(calling(raising(the_tier.logs, LogSourceUnavailable(some_words)))) \
        .when(attempting(the_tier.asked(lambda tier: tier.get_log_lines(
            service=SOME_SERVICE, window=_a_window_around(SOME_MINUTE))))) \
        .then(all_of(
            an_error_was_raised(McpToolError),
            the_error_mentioned(some_words)
        ))


@pytest.mark.component
def test_both_retrieval_phases_drive_each_other_through_the_client(the_tier: AServedTier) -> None:
    # The summary's minute is what the log is then asked for, so it has to come back the
    # minute it was. The cause sits in one the summary called healthy: a window anchored on
    # the onset reaches back past it, and scoping to the anomalous minutes never could.
    when_the_error_appeared = SOME_MINUTE + timedelta(minutes=1)
    some_error_rate_threshold, some_anomalous_error_rate = 0.1, 0.41
    windows = EvidenceWindows()

    Scenario() \
        .given(
            calling(returning(the_tier.metrics, [
                a_metric_at(SOME_MINUTE),
                a_metric_at(when_the_error_appeared, error_rate=some_anomalous_error_rate)
            ])),
            calling(returning(the_tier.logs, [
                a_cause_at(SOME_MINUTE), a_failure_at(when_the_error_appeared)
            ]))
        ) \
        .when(the_tier.asked(_drilling_down_to_the_first_minute(
            lambda bucket: bucket.error_rate > some_error_rate_threshold,
            reaching_back=timedelta(minutes=windows.log_initial_lookback_minutes),
            and_forward=timedelta(minutes=windows.log_initial_lookahead_minutes)
        ))) \
        .then(all_of(
            _the_entries_are([a_cause_at(SOME_MINUTE), a_failure_at(when_the_error_appeared)]),
            _it_was_asked_once(
                the_tier.logs,
                SOME_SERVICE,
                when_the_error_appeared - timedelta(minutes=windows.log_initial_lookback_minutes),
                when_the_error_appeared + timedelta(minutes=windows.log_initial_lookahead_minutes)
            )
        ))


@pytest.mark.component
@pytest.mark.parametrize(("excluding_argus_s_own", "expected"), [
    pytest.param(False, ["a1a1a1a1", "b2b2b2b2"], id="every-deployment"),
    pytest.param(True, ["b2b2b2b2"], id="but-argus-s-own")
])
def test_what_changed_is_the_platform_s_history_with_argus_s_own_or_without(
    the_tier: AServedTier, expected: list[str], *, excluding_argus_s_own: bool
) -> None:
    # The whole of how Mitigation stops reading its own rollback as somebody else's
    # change: the client asks, and the tier passes the question on.
    argus_s_rollback, somebody_else_s = "a1a1a1a1", "b2b2b2b2"

    Scenario() \
        .given(calling(returning(the_tier.platform.deployments_of, [
            _a_deploy_of(argus_s_rollback, made_by_argus=True),
            _a_deploy_of(somebody_else_s, made_by_argus=False)
        ]))) \
        .when(the_tier.asked(lambda tier: tier.get_change_events(
            SOME_SERVICE,
            _a_window_around(SOME_MINUTE),
            excluding_argus_s_own=excluding_argus_s_own
        ))) \
        .then(_the_changes_reference(expected))


@pytest.mark.component
def test_one_session_serves_every_call_made_over_it(the_tier: AServedTier) -> None:
    # Three tools over one client, which is the whole point of holding one. What it rules
    # out is a second call over a held session raising rather than answering.
    Scenario() \
        .given(
            calling(returning(the_tier.metrics, [a_metric_at(SOME_MINUTE)])),
            calling(returning(the_tier.logs, [a_success_at(SOME_MINUTE)])),
            calling(returning(the_tier.platform.deployments_of,
                              [_a_deploy_of(SOME_REVISION, made_by_argus=False)]))
        ) \
        .when(the_tier.asked(_every_channel_in_turn)) \
        .then(_every_call_was_answered())


@pytest.mark.component
def test_the_paging_rule_s_series_reaches_the_caller_direction_and_all(
    the_tier: AServedTier
) -> None:
    # The rule's uid crosses the protocol one way and its readings cross it back. A nested
    # reading that did not survive the round trip would arrive as no reading, and a window
    # with none disproves nothing.
    some_rule = "some-rule"
    some_series = RuleSeries(query=SeriesQuery("avg(some_confident_ratio)"), worse_when="below",
                             line=RuleLine(at=0.8, fires_on_it=False))
    some_reading = RuleReading(value=0.41, worse_when="below",
                               line=RuleLine(at=0.8, fires_on_it=False))

    Scenario() \
        .given(
            calling(returning(the_tier.rules.series_of, some_series)),
            calling(returning(the_tier.metrics,
                              [a_metric_at(SOME_MINUTE, rule_reading=some_reading)]))
        ) \
        .when(the_tier.asked(lambda tier: tier.get_metrics_summary(
            service=SOME_SERVICE,
            window=Window(start=SOME_MINUTE, end=SOME_MINUTE + timedelta(minutes=1)),
            rule=some_rule
        ).buckets)) \
        .then(all_of(
            _every_bucket_carried(some_reading),
            _it_was_asked_once(the_tier.rules.series_of, some_rule)
        ))


@pytest.mark.component
def test_where_the_replicas_run_comes_back_with_the_moment_each_started(
    the_tier: AServedTier
) -> None:
    # A start time crosses the protocol as text and has to come back the moment it was,
    # zone and all: one that arrived naive could not be put either side of an onset, and
    # that comparison is all it is read for.
    some_placements = [PodPlacement(pod="io-shop-a", node="gpu-a100-0",
                                    accelerator="NVIDIA-A100-SXM4-40GB",
                                    started_at=datetime(2026, 10, 7, 21, 40, 30, tzinfo=UTC))]

    Scenario() \
        .given(calling(returning(the_tier.platform.placements_of, some_placements))) \
        .when(the_tier.asked(lambda tier: tier.get_placements(SOME_SERVICE))) \
        .then(all_of(
            the_answer_was(some_placements),
            _it_was_asked_once(the_tier.platform.placements_of, SOME_SERVICE)
        ))


@pytest.mark.component
@pytest.mark.parametrize("contained", [
    pytest.param(True, id="it-does"), pytest.param(False, id="it-does-not")
])
def test_whether_the_branch_contains_a_revision_is_the_code_host_s_answer(
    the_tier: AServedTier, *, contained: bool
) -> None:
    Scenario() \
        .given(calling(returning(the_tier.code.contains, contained))) \
        .when(the_tier.asked(lambda tier: tier.branch_contains_revision(
            SOME_BRANCH, SOME_REVISION, service=SOME_SERVICE))) \
        .then(all_of(
            the_answer_was(contained),
            _it_was_asked_of_the_repository(the_tier.code.contains, SOME_BRANCH, SOME_REVISION)
        ))


@pytest.mark.component
def test_where_a_branch_points_is_the_code_host_s_answer(the_tier: AServedTier) -> None:
    Scenario() \
        .given(calling(returning(the_tier.code.head_of, SOME_HEAD))) \
        .when(the_tier.asked(lambda tier: tier.get_branch_head(SOME_BRANCH,
                                                               service=SOME_SERVICE))) \
        .then(all_of(
            the_answer_was(SOME_HEAD),
            _it_was_asked_of_the_repository(the_tier.code.head_of, SOME_BRANCH)
        ))


@pytest.mark.component
def test_the_code_outside_a_patch_comes_back_whole(the_tier: AServedTier) -> None:
    # The patch crosses the protocol one way, whole files keyed by path, and the rows and
    # the map of names to files cross it back: a row lost on the way is a use of what
    # changed that nobody hears of, and a name lost is code a patch deletes unseen.
    some_ledger, some_summary = "src/io_shop/ledger.py", "src/io_shop/summary.py"

    Scenario() \
        .given(calling(returning(the_tier.code.source_at, {
            some_ledger: "def record(account, price):\n"
                         "    return replace(account, total=account.total + price)\n\n\n"
                         "def refund(account): ...\n",
            some_summary: "def average(account, count):\n"
                          "    return account.month // count\n"
        }))) \
        .when(the_tier.asked(lambda tier: tier.get_code_outside_the_patch(
            {some_ledger: "def record(account, price):\n"
                          "    return replace(account, total=account.total + price, "
                          "month=account.month + price)\n"},
            SOME_BRANCH,
            service=SOME_SERVICE
        ))) \
        .then(the_answer_was(CodeOutsideThePatch(
            uses=[CodeUse(name="month", path=some_summary, line=2, function="average",
                          does="divides with it: account.month // count")],
            defined={"average": [some_summary]},
            gone={some_ledger: ["refund"]},
            unread=[]
        )))


class _ThreeAnswers(NamedTuple):
    """What each of three tools said, over one session."""

    read: LogsRead
    buckets: list[MetricBucket]
    changes: list[ChangeEvent]


def _every_channel_in_turn(tier: ReadTier) -> _ThreeAnswers:
    over = _a_window_around(SOME_MINUTE)

    return _ThreeAnswers(
        read=tier.get_log_lines(service=SOME_SERVICE, window=over),
        buckets=tier.get_metrics_summary(service=SOME_SERVICE).buckets,
        changes=tier.get_change_events(SOME_SERVICE, over)
    )


def _drilling_down_to_the_first_minute(
    anomalous: Callable[[MetricBucket], bool],
    *,
    reaching_back: timedelta,
    and_forward: timedelta
) -> Callable[[ReadTier], LogsRead]:
    """The log around the first minute of the summary that is `anomalous`, as an
    investigation asks for it: over the session the summary was asked over."""
    def both_phases(tier: ReadTier) -> LogsRead:
        buckets = tier.get_metrics_summary(service=SOME_SERVICE, alert_time=SOME_MINUTE).buckets
        onset = next(bucket.bucket_id for bucket in buckets if anomalous(bucket))

        return tier.get_log_lines(service=SOME_SERVICE,
                                  window=Window(start=onset - reaching_back,
                                                end=onset + and_forward))

    return both_phases


def _a_window_around(moment: datetime) -> Window:
    return Window(start=moment - timedelta(hours=1), end=moment + timedelta(hours=1))


def _a_deploy_of(revision: str, *, made_by_argus: bool) -> DeploymentRecord:
    """A deployment that landed inside every window here, from nowhere the platform says."""
    return DeploymentRecord(revision=revision, deployed_at=SOME_MINUTE,
                            applied=Applied(revision=revision, source="dont-care-source"),
                            repo_url=None, path=None, initiated_by=None,
                            made_by_argus=made_by_argus)


def _the_entries_are(expected: list[LogEntry]) -> Assertion[LogsRead]:
    def assertion(read: LogsRead) -> bool:
        entries = [LogEntry(at=entry.at, text=entry.text) for entry in read.entries]

        if entries != expected:
            raise AssertionError(f"Expected the entries {expected}, got {entries}.")

        return True

    return assertion


def _the_window_served_was(expected: Window) -> Assertion[LogsRead]:
    def assertion(read: LogsRead) -> bool:
        if read.window != expected:
            raise AssertionError(f"Expected the window served to be [{expected}], got "
                                 f"[{read.window}].")

        return True

    return assertion


def _the_changes_reference(expected: list[str]) -> Assertion[list[ChangeEvent]]:
    def assertion(changes: list[ChangeEvent]) -> bool:
        references = [change.reference for change in changes]

        if references != expected:
            raise AssertionError(f"Expected changes {expected}, got {references}.")

        return True

    return assertion


def _every_call_was_answered() -> Assertion[_ThreeAnswers]:
    def assertion(answers: _ThreeAnswers) -> bool:
        unanswered = [asked for asked, answer in (("the log", answers.read.entries),
                                                  ("the metrics", answers.buckets),
                                                  ("the changes", answers.changes)) if not answer]

        if unanswered:
            raise AssertionError(f"Expected every call over the session answered, and "
                                 f"{unanswered} came back empty.")

        return True

    return assertion


def _every_bucket_carried(expected: RuleReading) -> Assertion[list[MetricBucket]]:
    def assertion(buckets: list[MetricBucket]) -> bool:
        carried = [bucket.rule_reading for bucket in buckets]

        if not buckets or any(reading != expected for reading in carried):
            raise AssertionError(f"Expected every bucket to carry the rule reading [{expected}], "
                                 f"and they carried {carried}.")

        return True

    return assertion


def _it_was_asked_once(question: Mock, *expected: object) -> Assertion[object]:
    """Read off `call_args_list` rather than through `assert_called_once_with`, which
    does not survive a spec built from a `Protocol`: `self` is left on the signature."""
    def assertion(_: object) -> bool:
        asked = [each.args for each in question.call_args_list]

        if asked != [expected]:
            raise AssertionError(f"Expected the port asked once with {expected}, got {asked}.")

        return True

    return assertion


def _it_was_asked_of_the_repository(question: Mock, *expected: object) -> Assertion[object]:
    """Asked once, of the repository the tier says holds the service."""
    def assertion(_: object) -> bool:
        asked = [(each.args, each.kwargs) for each in question.call_args_list]

        if asked != [(expected, {"repository": SOME_REPOSITORY.name})]:
            raise AssertionError(f"Expected the code host asked once for {expected} of "
                                 f"[{SOME_REPOSITORY.name}], got {asked}.")

        return True

    return assertion

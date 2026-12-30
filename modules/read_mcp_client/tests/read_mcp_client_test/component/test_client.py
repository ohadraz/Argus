"""The read tier asked through its client, against the read server as its process
starts it - in front of a fake Target Service and a deployment platform served in
turn.
"""
from __future__ import annotations

import json
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from functools import partial
from pathlib import Path
from typing import Any, NamedTuple
from unittest.mock import create_autospec

import pytest
from alerting_platform.grafana import (
    CONDITION,
    CONDITIONS,
    DATA,
    DATASOURCE_UID,
    EVALUATOR,
    EXPR,
    EXPRESSION,
    EXPRESSION_DATASOURCE,
    LT,
    MODEL,
    PARAMS,
    REDUCE,
    REF_ID,
    THRESHOLD,
    TYPE,
)
from argocd_double import (
    Application,
    Container,
    Deployed,
    HeldByArgoCd,
    Host,
    Pod,
    Source,
)
from argus_testkit.assertions import (
    Assertion,
    all_of,
    an_error_was_raised,
    eventually,
    the_answer_was,
    the_error_mentioned,
)
from argus_testkit.scenario import Scenario, attempting, calling
from core import the_minute, to_iso
from core.replay import Receipts
from evidence_contract import (
    ChangeEvent,
    EvidenceWindows,
    LogsRead,
    MetricBucket,
    PodPlacement,
    RuleLine,
    RuleReading,
)
from fix_contract import CodeOutsideThePatch, CodeUse
from mcp_transport import McpToolError, ReadMcpEndpoint
from read_mcp_client import ReadTier, read_mcp

from read_mcp_client_test.conftest import (
    A_SERVICE_DEPLOYED_UNDER_ANOTHER_NAME,
    ARGUS_S_ACCOUNT,
    THE_NAME_IT_IS_DEPLOYED_UNDER,
    FakeTargetServiceHandler,
    RunningReadServer,
)
from read_mcp_client_test.framework.builders import (
    a_cause_line_at,
    a_failure_line_at,
    a_metric_at,
    a_success_line_at,
    an_iso_minute,
)

SOME_BRANCH = "main"
SOME_SERVICE = "kukibuki-service"
SOME_REVISION = "53f02e9f6cb774f7f5869637bcc879941dcbc82d"
SOME_HEAD = "544cef36a8eaf45c5b030c3d5c21473d8176cef3"

# What a server says of the services it is told are deployed and has no repository for,
# and how long it has to be on disk: its records are written once a second.
THE_UNDECLARED_WARNING = "services deployed with no repository declared"
LONG_PAST_ANY_FLUSH_SECONDS = 10.0


@pytest.mark.component
def test_get_log_lines_reaches_the_real_read_mcp_server(
    running_read_mcp: type[FakeTargetServiceHandler],
    the_server_s_endpoint: ReadMcpEndpoint
) -> None:
    some_minute = datetime(2026, 8, 20, 11, 45, 0, tzinfo=UTC)
    some_logs = [a_success_line_at(some_minute), a_failure_line_at(some_minute)]
    the_target_service_has_logs = partial(_the_target_service_has, running_read_mcp)

    Scenario() \
        .given(
            calling(the_target_service_has_logs(some_logs))
        ) \
        .when(
            _asking_the_server(the_server_s_endpoint, lambda read: read.get_log_lines(
                service=SOME_SERVICE, alert_time=an_iso_minute(some_minute)
            ))
        ) \
        .then(all_of(
            _the_returned_lines_are(some_logs),
            _the_window_served_was(
                some_minute - timedelta(minutes=EvidenceWindows().log_initial_lookback_minutes),
                some_minute + timedelta(minutes=EvidenceWindows().log_initial_lookahead_minutes)
            )
        ))


@pytest.mark.component
def test_a_log_is_never_read_as_the_log_of_a_service_the_deployment_does_not_declare(
    running_read_mcp: type[FakeTargetServiceHandler],
    the_server_s_endpoint: ReadMcpEndpoint
) -> None:
    # The process declares one service, so the one log it reads is that one's -
    # which only its root can tell the source. An alert on any other is told
    # whose log there is, and which declaration has no entry for it.
    some_minute = datetime(2026, 8, 20, 11, 45, 0, tzinfo=UTC)
    a_service_nobody_declared = "shuki-service"
    the_target_service_has_logs = partial(_the_target_service_has, running_read_mcp)

    Scenario() \
        .given(
            calling(the_target_service_has_logs([a_failure_line_at(some_minute)]))
        ) \
        .when(
            attempting(_asking_the_server(the_server_s_endpoint, lambda read: read.get_log_lines(
                service=a_service_nobody_declared, alert_time=an_iso_minute(some_minute)
            )))
        ) \
        .then(all_of(
            an_error_was_raised(McpToolError),
            the_error_mentioned(f"are [{SOME_SERVICE}]'s"),
            the_error_mentioned(f"[{a_service_nobody_declared}] is not in TARGET_REPOSITORIES")
        ))


@pytest.mark.component
@pytest.mark.usefixtures("running_read_mcp")
def test_metrics_are_never_read_as_those_of_a_service_the_deployment_does_not_declare(
    the_server_s_endpoint: ReadMcpEndpoint
) -> None:
    # No label tells this Prometheus's services apart and one service is declared,
    # so every series is that one's - which only the process's root can say.
    a_service_nobody_declared = "shuki-service"

    Scenario() \
        .when(
            attempting(_asking_the_server(
                the_server_s_endpoint,
                lambda read: read.get_metrics_summary(service=a_service_nobody_declared)
            ))
        ) \
        .then(all_of(
            an_error_was_raised(McpToolError),
            the_error_mentioned(f"are [{SOME_SERVICE}]'s"),
            the_error_mentioned(f"[{a_service_nobody_declared}] is not in TARGET_REPOSITORIES")
        ))


@pytest.mark.component
def test_a_log_read_narrowed_to_a_text_reaches_the_real_read_mcp_server_narrowed(
    running_read_mcp: type[FakeTargetServiceHandler],
    the_server_s_endpoint: ReadMcpEndpoint
) -> None:
    # The text crosses the protocol under the name the tool takes it by: under
    # any other, the tier would read the whole log and the caller would take
    # every line for one that said what it asked about.
    some_minute = datetime(2026, 8, 20, 11, 45, 0, tzinfo=UTC)
    some_text_only_the_failure_says = "request failed"
    the_target_service_has_logs = partial(_the_target_service_has, running_read_mcp)

    Scenario() \
        .given(
            calling(the_target_service_has_logs([
                a_success_line_at(some_minute),
                a_failure_line_at(some_minute),
                a_cause_line_at(some_minute)
            ]))
        ) \
        .when(
            _asking_the_server(the_server_s_endpoint, lambda read: read.get_log_lines(
                service=SOME_SERVICE,
                alert_time=an_iso_minute(some_minute),
                containing=some_text_only_the_failure_says
            ))
        ) \
        .then(
            _the_returned_lines_are([a_failure_line_at(some_minute)])
        )


@pytest.mark.component
def test_both_retrieval_phases_drive_each_other_through_the_client(
    running_read_mcp: type[FakeTargetServiceHandler],
    the_server_s_endpoint: ReadMcpEndpoint
) -> None:
    some_time_the_cause_happened = datetime(2026, 8, 20, 11, 45, 0, tzinfo=UTC)
    some_time_the_error_appeared = some_time_the_cause_happened + timedelta(minutes=1)
    some_alert_time = _an_alert_time_within_window_after(some_time_the_error_appeared)
    some_error_rate_threshold = 0.1
    some_anomalous_error_rate = 0.41
    the_target_service_has = partial(_the_target_service_has, running_read_mcp)

    Scenario() \
        .given(
            calling(the_target_service_has(
                metrics=[
                    a_metric_at(some_time_the_cause_happened),
                    a_metric_at(
                        some_time_the_error_appeared, error_rate=some_anomalous_error_rate
                    )
                ],
                logs=[
                    a_cause_line_at(some_time_the_cause_happened),
                    a_failure_line_at(some_time_the_error_appeared)
                ]
            ))
        ) \
        .when(
            _drilling_down_from_metrics_to_logs(
                the_server_s_endpoint, some_alert_time,
                into=_error_rate_above(some_error_rate_threshold)
            )
        ) \
        .then(all_of(
            _the_onset_is(an_iso_minute(some_time_the_error_appeared)),
            # The cause line sits in a minute the summary called healthy. A
            # window anchored on onset reaches back past it; scoping to the
            # anomalous minutes never could.
            _the_retrieved_lines_are([
                a_cause_line_at(some_time_the_cause_happened),
                a_failure_line_at(some_time_the_error_appeared)
            ])
        ))


@pytest.mark.component
@pytest.mark.usefixtures("running_read_mcp")
def test_get_change_events_reaches_the_real_read_mcp_server(
    argo_cd: HeldByArgoCd,
    the_server_s_endpoint: ReadMcpEndpoint
) -> None:
    # The whole path, in one call: the typed client, a real MCP round trip, the
    # tool, the port, the Argo CD adapter, and an HTTP response in Argo CD's own
    # shape - with only the server at the far end faked.
    some_deploy_time = datetime(2026, 8, 20, 11, 45, 0, tzinfo=UTC)
    some_revision = "9f4c1e7b2a3d5c8e"

    Scenario() \
        .given(
            calling(_the_platform_deployed(argo_cd, [
                _a_deploy_at(some_deploy_time, revision=some_revision)
            ]))
        ) \
        .when(
            _asking_the_server(the_server_s_endpoint, lambda read: read.get_change_events(
                SOME_SERVICE,
                window_start=an_iso_minute(some_deploy_time - timedelta(hours=1)),
                window_end=an_iso_minute(some_deploy_time + timedelta(hours=1))
            ))
        ) \
        .then(
            _the_changes_reference(some_revision)
        )


@pytest.mark.component
@pytest.mark.usefixtures("running_read_mcp")
def test_argus_s_own_deployments_are_left_out_over_the_real_read_mcp_server(
    argo_cd: HeldByArgoCd,
    the_server_s_endpoint: ReadMcpEndpoint
) -> None:
    # The whole of how Mitigation stops reading its own rollback as somebody
    # else's change: the client asks, the tier passes the question on, and the
    # Argo CD adapter is what knows which account is Argus's.
    some_deploy_time = datetime(2026, 8, 20, 11, 45, 0, tzinfo=UTC)
    argus_s_rollback = "a1a1a1a1"
    somebody_else_s = "b2b2b2b2"

    Scenario() \
        .given(
            calling(_the_platform_deployed(argo_cd, [
                _a_deploy_at(some_deploy_time, revision=argus_s_rollback, history_id=12,
                             started_by=ARGUS_S_ACCOUNT),
                _a_deploy_at(some_deploy_time, revision=somebody_else_s, history_id=13)
            ]))
        ) \
        .when(
            _asking_the_server(the_server_s_endpoint, lambda read: read.get_change_events(
                SOME_SERVICE,
                window_start=an_iso_minute(some_deploy_time - timedelta(hours=1)),
                window_end=an_iso_minute(some_deploy_time + timedelta(hours=1)),
                excluding_argus_s_own=True
            ))
        ) \
        .then(
            _the_changes_reference(somebody_else_s)
        )


@pytest.mark.component
def test_one_session_serves_every_call_made_over_it(
    running_read_mcp: type[FakeTargetServiceHandler],
    argo_cd: HeldByArgoCd,
    the_server_s_endpoint: ReadMcpEndpoint
) -> None:
    """Three tools over one client, which is the whole point of holding one.

    Asserted as three answers rather than by counting connections, because what
    a caller is promised is that a client is good for more than one question -
    and a session that had silently been rebuilt between them would answer these
    identically. What it rules out is the failure that matters: a second call
    over a held session raising rather than answering.
    """
    # Recent enough to be inside the window each read takes up to now.
    some_recent_minute = the_minute(datetime.now(UTC)) - timedelta(minutes=5)
    the_target_service_has = partial(_the_target_service_has, running_read_mcp)

    Scenario() \
        .given(
            calling(the_target_service_has(
                metrics=[a_metric_at(some_recent_minute)],
                logs=[a_success_line_at(some_recent_minute)]
            )),
            calling(_the_platform_deployed(argo_cd, []))
        ) \
        .when(
            _asking_the_server(the_server_s_endpoint, _every_channel_in_turn)
        ) \
        .then(
            _every_call_was_answered()
        )


@pytest.mark.component
def test_the_paging_rules_series_reaches_the_caller_through_the_client(
    running_read_mcp: type[FakeTargetServiceHandler],
    the_server_s_endpoint: ReadMcpEndpoint
) -> None:
    # The rule's uid crosses the protocol one way and its readings cross it
    # back, direction and all - which is the half no unit test reaches: a
    # nested reading that did not survive the round trip would arrive as no
    # reading, and a window with none disproves nothing.
    some_minute = datetime(2026, 8, 20, 11, 45, 0, tzinfo=UTC)
    some_rule = "some-rule"
    some_rule_query = "avg(some_confident_ratio)"

    Scenario() \
        .given(
            calling(_the_target_service_watches(
                running_read_mcp, some_rule, some_rule_query,
                metrics=[{**a_metric_at(some_minute), "some_confident_ratio": 0.41}]
            ))
        ) \
        .when(
            _asking_the_server(the_server_s_endpoint, lambda read: read.get_metrics_summary(
                service=SOME_SERVICE,
                window_start=an_iso_minute(some_minute),
                window_end=an_iso_minute(some_minute + timedelta(minutes=1)),
                rule=some_rule
            ))
        ) \
        .then(
            _every_bucket_carried(RuleReading(value=0.41, worse_when="below",
                                              line=RuleLine(at=0.8, fires_on_it=False)))
        )


@pytest.mark.component
@pytest.mark.usefixtures("running_read_mcp")
def test_where_the_replicas_run_reaches_the_caller_through_the_client(
    argo_cd: HeldByArgoCd,
    the_server_s_endpoint: ReadMcpEndpoint
) -> None:
    # A start time crosses the protocol as text and has to come back the moment
    # it was, zone and all: a placement whose start arrived naive could not be
    # put either side of an onset, and that comparison is all it is read for.
    some_pod, some_node, some_card = "io-shop-a", "gpu-a100-0", "NVIDIA-A100-SXM4-40GB"
    some_start = datetime(2026, 10, 7, 21, 40, 30, tzinfo=UTC)

    Scenario() \
        .given(
            calling(lambda: argo_cd.hold(
                Application(SOME_SERVICE,
                            pods=[Pod(name=some_pod, node=some_node, created_at=some_start)]),
                Host(name=some_node, labels={"nvidia.com/gpu.product": some_card})
            ))
        ) \
        .when(
            _asking_the_server(
                the_server_s_endpoint,
                lambda read: read.get_placements(SOME_SERVICE)
            )
        ) \
        .then(
            _the_placements_are([PodPlacement(
                pod=some_pod, node=some_node, accelerator=some_card, started_at=some_start
            )])
        )


@pytest.mark.component
def test_the_server_names_a_service_deployed_with_no_repository_as_it_starts(
    a_read_server_for_every_test: RunningReadServer
) -> None:
    # Only the process's root can ask for it: what is deployed and what has a
    # repository are two settings, and nothing else reads both. The service named is
    # the one this suite deploys under another name, which no repository is declared
    # for.
    Scenario() \
        .given(server := a_read_server_for_every_test) \
        .when(lambda: server.telemetry) \
        .then(eventually(
            _one_warning_named_as_undeclared([A_SERVICE_DEPLOYED_UNDER_ANOTHER_NAME]),
            timeout=LONG_PAST_ANY_FLUSH_SECONDS
        ))


@pytest.mark.component
@pytest.mark.usefixtures("running_read_mcp")
def test_the_server_reads_a_service_under_the_name_its_deployment_declares(
    argo_cd: HeldByArgoCd,
    the_server_s_endpoint: ReadMcpEndpoint
) -> None:
    # Only the process's root can tell the adapter what the deployment declares: one
    # that handed on no declaration would ask for the service by its own name, which
    # this platform holds nothing under.
    some_pod, some_node, some_card = "prod-shuki-a", "gpu-a100-0", "NVIDIA-A100-SXM4-40GB"
    some_start = datetime(2026, 10, 7, 21, 40, 30, tzinfo=UTC)

    Scenario() \
        .given(
            calling(lambda: argo_cd.hold(
                Application(THE_NAME_IT_IS_DEPLOYED_UNDER,
                            pods=[Pod(name=some_pod, node=some_node, created_at=some_start)]),
                Host(name=some_node, labels={"nvidia.com/gpu.product": some_card})
            ))
        ) \
        .when(
            _asking_the_server(
                the_server_s_endpoint,
                lambda read: read.get_placements(A_SERVICE_DEPLOYED_UNDER_ANOTHER_NAME)
            )
        ) \
        .then(
            _the_placements_are([PodPlacement(
                pod=some_pod, node=some_node, accelerator=some_card, started_at=some_start
            )])
        )


@pytest.mark.component
def test_whether_the_branch_contains_a_revision_reaches_the_caller_through_the_client(
    running_read_mcp: type[FakeTargetServiceHandler],
    the_server_s_endpoint: ReadMcpEndpoint
) -> None:
    # Held, rather than the `False` a lost answer would read as: Code-Fix is
    # told the files it reads are not the files that ran only when they are not.
    Scenario() \
        .given(
            calling(_github_compares(running_read_mcp, {
                f"{SOME_REVISION}...{SOME_BRANCH}": "ahead"
            }))
        ) \
        .when(
            _asking_the_server(the_server_s_endpoint, lambda read: read.branch_contains_revision(
                SOME_BRANCH, SOME_REVISION, service=SOME_SERVICE
            ))
        ) \
        .then(
            _the_branch_contains_it()
        )


@pytest.mark.component
def test_where_a_branch_points_reaches_the_caller_through_the_client(
    running_read_mcp: type[FakeTargetServiceHandler],
    the_server_s_endpoint: ReadMcpEndpoint
) -> None:
    Scenario() \
        .given(
            calling(_github_s_heads_are(running_read_mcp, {SOME_BRANCH: SOME_HEAD}))
        ) \
        .when(
            _asking_the_server(
                the_server_s_endpoint,
                lambda read: read.get_branch_head(SOME_BRANCH, service=SOME_SERVICE)
            )
        ) \
        .then(
            the_answer_was(SOME_HEAD)
        )


@pytest.mark.component
def test_the_code_outside_a_patch_reaches_the_caller_through_the_client(
    running_read_mcp: type[FakeTargetServiceHandler],
    the_server_s_endpoint: ReadMcpEndpoint
) -> None:
    # The patch crosses the protocol one way, whole files keyed by path, and the
    # rows and the map of names to files cross it back - the half no unit test
    # reaches: a row lost on the way is a use of what changed that nobody hears of,
    # and a name lost is code a patch deletes unseen.
    some_ledger = "src/io_shop/ledger.py"
    some_summary = "src/io_shop/summary.py"

    Scenario() \
        .given(
            calling(_github_archives(running_read_mcp, {
                some_ledger: "def record(account, price):\n"
                             "    return replace(account, total=account.total + price)\n\n\n"
                             "def refund(account): ...\n",
                some_summary: "def average(account, count):\n"
                              "    return account.month // count\n"
            }))
        ) \
        .when(
            _asking_the_server(the_server_s_endpoint, lambda read: read.get_code_outside_the_patch(
                {some_ledger: "def record(account, price):\n"
                              "    return replace(account, total=account.total + price, "
                              "month=account.month + price)\n"},
                SOME_BRANCH,
                service=SOME_SERVICE
            ))
        ) \
        .then(
            the_answer_was(CodeOutsideThePatch(
                uses=[CodeUse(name="month", path=some_summary, line=2, function="average",
                              does="divides with it: account.month // count")],
                defined={"average": [some_summary]},
                gone={some_ledger: ["refund"]},
                unread=[]
            ))
        )


def _github_archives(handler: type[FakeTargetServiceHandler],
                     files: dict[str, str]) -> Callable[[], None]:
    def step() -> None:
        handler.archive = files

    return step


def _github_compares(handler: type[FakeTargetServiceHandler],
                     comparisons: dict[str, str]) -> Callable[[], None]:
    def step() -> None:
        handler.comparisons = comparisons

    return step


def _github_s_heads_are(handler: type[FakeTargetServiceHandler],
                        heads: dict[str, str]) -> Callable[[], None]:
    def step() -> None:
        handler.heads = heads

    return step


def _the_branch_contains_it() -> Assertion[bool]:
    def assertion(contained: object) -> bool:
        if contained is not True:
            raise AssertionError(
                f"Expected the branch to contain the revision, and the caller got {contained}."
            )

        return True

    return assertion


def _one_warning_named_as_undeclared(expected: list[str]) -> Assertion[Path]:
    """That the server whose telemetry is under this directory warned once of services
    deployed with no repository, and named these."""
    def assertion(telemetry: Path) -> bool:
        warned_of = [
            _the_strings_of(record, "services")
            for record in _the_records_under(telemetry)
            if record["body"]["stringValue"] == THE_UNDECLARED_WARNING
            and record["severityText"].startswith("WARN")
        ]

        if warned_of != [expected]:
            raise AssertionError(
                f"Expected one warning saying [{THE_UNDECLARED_WARNING}] and naming "
                f"{expected}, and the server's warnings of it named {warned_of}."
            )

        return True

    return assertion


def _the_records_under(telemetry: Path) -> list[dict[str, Any]]:
    """Every log record written so far, a line still being written left for later."""
    return [
        record
        for logs in telemetry.rglob("logs.jsonl")
        for line in logs.read_text(encoding="utf-8").split("\n")[:-1]
        for resource in json.loads(line)["resourceLogs"]
        for scope in resource["scopeLogs"]
        for record in scope["logRecords"]
    ]


def _the_strings_of(record: dict[str, Any], name: str) -> list[str]:
    """The list of strings a record was logged with under `name`, as OTLP writes one."""
    values = {attribute["key"]: attribute["value"] for attribute in record["attributes"]}

    return [value["stringValue"] for value in values[name]["arrayValue"]["values"]]


def _the_placements_are(expected: list[PodPlacement]) -> Assertion[list[PodPlacement]]:
    def assertion(placements: list[PodPlacement]) -> bool:
        if placements != expected:
            raise AssertionError(
                f"Expected the placements {expected}, and the caller got "
                f"{placements}."
            )

        return True

    return assertion


class _ThreeAnswers(NamedTuple):
    """What each of three tools said, over one session."""

    read: LogsRead
    buckets: list[MetricBucket]
    changes: list[ChangeEvent]


def _every_channel_in_turn(read: ReadTier) -> _ThreeAnswers:
    some_window = datetime(2026, 8, 20, 11, 45, 0, tzinfo=UTC)

    return _ThreeAnswers(
        read=read.get_log_lines(service=SOME_SERVICE),
        buckets=read.get_metrics_summary(service=SOME_SERVICE),
        changes=read.get_change_events(
            SOME_SERVICE,
            window_start=an_iso_minute(some_window - timedelta(hours=1)),
            window_end=an_iso_minute(some_window + timedelta(hours=1))
        )
    )


def _every_call_was_answered() -> Assertion[_ThreeAnswers]:
    def assertion(answers: _ThreeAnswers) -> bool:
        if not answers.read.entries:
            raise AssertionError(
                f"Expected the first call over the session to return entries, "
                f"got [{answers.read}]."
            )

        if not answers.buckets:
            raise AssertionError(
                f"Expected the second call over the session to return buckets, "
                f"got {answers.buckets}."
            )

        return True

    return assertion


def _the_platform_deployed(argo_cd: HeldByArgoCd,
                           deploys: list[Deployed]) -> Callable[[], None]:
    """`SOME_SERVICE` held by the platform, deployed as `deploys` say - and never
    deployed, where there are none."""
    def step() -> None:
        argo_cd.hold(Application(
            SOME_SERVICE,
            history=deploys,
            renderings={deploy.revision: [Container(name=SOME_SERVICE, image=deploy.revision)]
                        for deploy in deploys}
        ))

    return step


def _a_deploy_at(moment: datetime,
                 revision: str,
                 history_id: int = 12,
                 started_by: str = "kuki") -> Deployed:
    return Deployed(
        id=history_id,
        revision=revision,
        deployed_at=moment,
        started_at=moment - timedelta(minutes=1),
        source=Source(repo_url="https://github.com/kuki/k8s-configs",
                      path="apps/target-service/production",
                      target_revision="main"),
        by=started_by
    )


def _the_changes_reference(*expected_references: str) -> Assertion[list[ChangeEvent]]:
    def assertion(changes: list[ChangeEvent]) -> bool:
        actual = [change.reference for change in changes]
        assert actual == list(expected_references), (
            f"Expected changes {list(expected_references)}, got {actual}."
        )
        return True

    return assertion


def _the_target_service_watches(handler: type[FakeTargetServiceHandler],
                                rule: str,
                                query: str,
                                metrics: list[dict[str, object]]) -> Callable[[], None]:
    """A service whose rule fires below its line on `query`, which is answered
    from each row's `some_confident_ratio`."""
    def step() -> None:
        handler.metrics = metrics
        handler.rules = {rule: _a_rule_firing_below_its_line_on(query)}
        handler.rule_queries = {query: "some_confident_ratio"}

    return step


def _a_rule_firing_below_its_line_on(query: str) -> dict[str, object]:
    """A rule in Grafana's provisioning shape: a query, a reduce, a threshold."""
    return {
        CONDITION: "C",
        DATA: [
            {REF_ID: "A", DATASOURCE_UID: "some-prometheus",
             MODEL: {REF_ID: "A", EXPR: query}},
            {REF_ID: "B", DATASOURCE_UID: EXPRESSION_DATASOURCE,
             MODEL: {REF_ID: "B", TYPE: REDUCE, EXPRESSION: "A"}},
            {REF_ID: "C", DATASOURCE_UID: EXPRESSION_DATASOURCE,
             MODEL: {REF_ID: "C", TYPE: THRESHOLD, EXPRESSION: "B",
                     CONDITIONS: [{EVALUATOR: {TYPE: LT, PARAMS: [0.8]}}]}}
        ]
    }


def _every_bucket_carried(expected: RuleReading) -> Assertion[list[MetricBucket]]:
    def assertion(buckets: list[MetricBucket]) -> bool:
        carried = [bucket.rule_reading for bucket in buckets]

        if not buckets or any(reading != expected for reading in carried):
            raise AssertionError(
                f"Expected every bucket to carry the rule reading [{expected}], "
                f"and they carried {carried}."
            )

        return True

    return assertion


class _DrillDown(NamedTuple):
    """Both phases' output, so `then` can assert on each.

    Phase one's onset is as much the behavior under test as the lines phase
    two returns - asserting only on the lines would pass even if the summary
    had flagged the wrong minute.
    """

    onset: str | None
    lines: list[str]


def _asking_the_server[T](endpoint: ReadMcpEndpoint,
                          ask: Callable[[ReadTier], T]) -> Callable[[], T]:
    """The read tier the fixture started, held for one `when` over a client
    pointed at `endpoint`: where the fixture started it, handed over rather than
    left in this process's environment for the client to find.

    Closed on the way out, so a test leaves no session and no thread behind it.
    """
    def step() -> T:
        with read_mcp(endpoint, receipts=create_autospec(Receipts, instance=True)) as read:
            return ask(read)

    return step


def _drilling_down_from_metrics_to_logs(endpoint: ReadMcpEndpoint,
                                        alert_time: str,
                                        into: Callable[[MetricBucket], bool]
) -> Callable[[], _DrillDown]:
    def both_phases(read: ReadTier) -> _DrillDown:
        buckets = read.get_metrics_summary(service=SOME_SERVICE, alert_time=alert_time)
        anomalous = [bucket for bucket in buckets if into(bucket)]
        onset = anomalous[0].bucket_id if anomalous else None

        if onset is None:
            return _DrillDown(onset=None, lines=[])

        window_start, window_end = _a_window_anchored_on(onset)

        return _DrillDown(
            onset=to_iso(onset),
            lines=_the_lines_of(read.get_log_lines(
                service=SOME_SERVICE,
                window_start=window_start,
                window_end=window_end
            ))
        )

    return _asking_the_server(endpoint, both_phases)


def _a_window_anchored_on(onset: datetime) -> tuple[str, str]:
    """The log window §16 anchors on onset rather than on the alert time.

    Back by the configured lookback, which is what has to contain the cause;
    forward by the lookahead, which contains the symptoms already seen.
    """
    settings = EvidenceWindows()

    return (
        an_iso_minute(onset - timedelta(minutes=settings.log_initial_lookback_minutes)),
        an_iso_minute(onset + timedelta(minutes=settings.log_initial_lookahead_minutes))
    )


def _error_rate_above(threshold: float) -> Callable[[MetricBucket], bool]:
    def is_anomalous(bucket: MetricBucket) -> bool:
        return bucket.error_rate > threshold

    return is_anomalous


def _an_alert_time_within_window_after(onset: datetime) -> str:
    settings = EvidenceWindows()

    return an_iso_minute(onset + timedelta(minutes=settings.log_initial_lookback_minutes // 2))


def _the_target_service_has(handler: type[FakeTargetServiceHandler],
                            logs: list[str],
                            metrics: list[dict[str, object]] | None = None) -> Callable[[], None]:
    def step() -> None:
        handler.logs = logs
        handler.metrics = metrics or []

    return step


def _the_onset_is(expected: str) -> Assertion[_DrillDown]:
    def assertion(drill_down: _DrillDown) -> bool:
        if drill_down.onset != expected:
            raise AssertionError(f"Expected onset {expected}, got {drill_down.onset}.")

        return True

    return assertion


def _the_lines_of(read: LogsRead) -> list[str]:
    """Each entry as it is said, its time first: for this service, the line it
    logged."""
    return [str(entry) for entry in read.entries]


def _the_returned_lines_are(expected: list[str]) -> Assertion[LogsRead]:
    def assertion(read: LogsRead) -> bool:
        return _lines_match(_the_lines_of(read), expected)

    return assertion


def _the_window_served_was(since: datetime, until: datetime) -> Assertion[LogsRead]:
    def assertion(read: LogsRead) -> bool:
        if (read.since, read.until) != (since, until):
            raise AssertionError(f"Expected the window served to be [{since}..{until}], got "
                                 f"[{read.since}..{read.until}].")

        return True

    return assertion


def _the_retrieved_lines_are(expected: list[str]) -> Assertion[_DrillDown]:
    def assertion(drill_down: _DrillDown) -> bool:
        return _lines_match(drill_down.lines, expected)

    return assertion


def _lines_match(actual: list[str], expected: list[str]) -> bool:
    if actual != expected:
        raise AssertionError(f"Expected lines {expected}, got {actual}.")

    return True

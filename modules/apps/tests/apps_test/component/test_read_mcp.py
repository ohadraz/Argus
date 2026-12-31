"""The read tier as its process starts it: `apps.read_mcp`, with every adapter it builds,
in front of the deployment platform's stand-in.

Only what the root alone can be wrong about: which settings reach which adapter, and what
it says as it starts. What the tier's tools do with a port, and what each crosses the wire
as, are asked where neither has a vendor in it (`read_mcp_server_test`,
`read_mcp_client_test`), and how a platform is asked is its adapter's.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path
from unittest.mock import create_autospec

import pytest
from argocd_double import serving
from argus_testkit import (
    Assertion,
    Scenario,
    a_free_port,
    all_of,
    an_error_was_raised,
    as_handed,
    attempting,
    eventually,
    the_answer_was,
    the_error_mentioned,
)
from core.replay import Receipts
from evidence_contract import ChangeEvent, PodPlacement, Window
from mcp_transport import McpToolError, ReadMcpEndpoint
from read_mcp_client import ReadTier, read_mcp
from serving_testkit import LOOPBACK, served

from apps_test.framework.a_deployed_service import (
    A_SERVICE_DEPLOYED_UNDER_ANOTHER_NAME,
    SOME_CARD,
    SOME_NODE,
    THE_NAME_IT_IS_DEPLOYED_UNDER,
    THE_PLATFORM_S_TIME,
    THE_REVISION_RUNNING_NOW,
    WHEN_THE_LAST_ONE_WAS_DEPLOYED,
    a_platform_as_it_starts,
    what_tells_a_tier_of_it,
)
from apps_test.framework.a_tier_s_process import (
    LONG_PAST_ANY_FLUSH_SECONDS,
    a_tier_s_process,
    one_warning_named_as_undeclared,
)

THE_ROOT = "apps.read_mcp"
THE_READ_TIER = "argus-read-mcp"

# The one service a repository is declared for, whose data is therefore all that the
# sources serving one service's can hold.
THE_SERVICE_DECLARED = "kukibuki-service"
# Everything both deployments the platform holds landed in.
SOME_WINDOW = Window(start=THE_PLATFORM_S_TIME - timedelta(hours=6), end=THE_PLATFORM_S_TIME)
# Every other source, which a case here asks nothing of: a port nobody listens on.
NOWHERE = f"http://{LOOPBACK}:9"

# The two sources that hold one service's data and have no name to tell another's by.
EVERY_SOURCE_OF_ONE_SERVICE_S = [
    pytest.param(lambda tier, service: tier.get_log_lines(service=service, window=SOME_WINDOW),
                 id="logs"),
    pytest.param(lambda tier, service: tier.get_metrics_summary(service=service), id="metrics")
]


@dataclass(frozen=True)
class ARunningTier:
    """The process, and the directory its telemetry is written under."""

    endpoint: ReadMcpEndpoint
    telemetry: Path


@pytest.fixture(scope="module")
def the_tier(postgres: None) -> Iterator[ARunningTier]:
    """One process for the module: a start is seconds, no test here is about one, and a
    read changes nothing on the platform behind it. The database is real, since the
    process refuses to start without one, and nothing here writes a row."""
    with served(serving(a_platform_as_it_starts())) as platform_url:
        endpoint = as_handed(ReadMcpEndpoint)(read_mcp_host=LOOPBACK, read_mcp_port=a_free_port())

        with a_tier_s_process(
            THE_ROOT,
            called=THE_READ_TIER,
            served_at=endpoint.read_mcp_url,
            told=what_tells_a_tier_of_it(platform_url) | {
                "READ_MCP_HOST": endpoint.read_mcp_host,
                "READ_MCP_PORT": str(endpoint.read_mcp_port),
                "TARGET_SERVICE_URL": NOWHERE,
                "SERVICE_REGISTRY_BASE_URL": NOWHERE,
                "PROMETHEUS_BASE_URL": NOWHERE,
                "GRAFANA_BASE_URL": NOWHERE,
                "GITHUB_API_URL": NOWHERE,
                "TARGET_REPOSITORIES": json.dumps([{
                    "service": THE_SERVICE_DECLARED,
                    "repository": "some-owner/some-repository",
                    "deployed_branch": "main",
                    "source_paths": [],
                    "test_files": ["test_*.py"]
                }])
            }
        ) as telemetry:
            yield ARunningTier(endpoint=endpoint, telemetry=telemetry)


@pytest.mark.component
def test_the_tier_names_a_service_deployed_with_no_repository_as_it_starts(
    the_tier: ARunningTier
) -> None:
    # What is deployed and what has a repository are two settings, and only the root
    # reads both.
    Scenario() \
        .when(lambda: the_tier.telemetry) \
        .then(eventually(
            one_warning_named_as_undeclared([A_SERVICE_DEPLOYED_UNDER_ANOTHER_NAME]),
            timeout=LONG_PAST_ANY_FLUSH_SECONDS
        ))


@pytest.mark.component
def test_the_tier_reads_a_service_under_the_name_its_deployment_declares(
    the_tier: ARunningTier
) -> None:
    # A root that handed on no declaration would ask for the service by its own name,
    # which this platform holds nothing under.
    Scenario() \
        .when(_asked(the_tier, lambda tier: tier.get_placements(
            A_SERVICE_DEPLOYED_UNDER_ANOTHER_NAME))) \
        .then(the_answer_was([PodPlacement(
            pod=f"{THE_NAME_IT_IS_DEPLOYED_UNDER}-7d4f9c", node=SOME_NODE, accelerator=SOME_CARD,
            started_at=WHEN_THE_LAST_ONE_WAS_DEPLOYED
        )]))


@pytest.mark.component
def test_argus_s_own_deployments_are_told_by_the_account_the_tier_was_given(
    the_tier: ARunningTier
) -> None:
    # The platform records who asked, and only the settings say which of them is Argus: a
    # root that lost it would have Mitigation read its own rollback as somebody's change.
    Scenario() \
        .when(_asked(the_tier, lambda tier: tier.get_change_events(
            A_SERVICE_DEPLOYED_UNDER_ANOTHER_NAME, SOME_WINDOW, excluding_argus_s_own=True))) \
        .then(_the_changes_reference([THE_REVISION_RUNNING_NOW]))


@pytest.mark.component
@pytest.mark.parametrize("read", EVERY_SOURCE_OF_ONE_SERVICE_S)
def test_what_one_service_reports_is_never_read_as_another_s(
    the_tier: ARunningTier, read: Callable[[ReadTier, str], object]
) -> None:
    # One service is declared, so what each of these sources holds is that one's - which
    # only the root can tell it. An alert on any other is told whose it is, and which
    # declaration has no entry for it.
    a_service_nobody_declared = "buki-service"

    Scenario() \
        .when(attempting(_asked(the_tier, lambda tier: read(tier, a_service_nobody_declared)))) \
        .then(all_of(
            an_error_was_raised(McpToolError),
            the_error_mentioned(f"are [{THE_SERVICE_DECLARED}]'s"),
            the_error_mentioned(f"[{a_service_nobody_declared}] is not in TARGET_REPOSITORIES")
        ))


def _asked[T](running: ARunningTier, ask: Callable[[ReadTier], T]) -> Callable[[], T]:
    def step() -> T:
        with read_mcp(running.endpoint, receipts=create_autospec(Receipts, instance=True)) as tier:
            return ask(tier)

    return step


def _the_changes_reference(expected: list[str]) -> Assertion[list[ChangeEvent]]:
    def assertion(changes: list[ChangeEvent]) -> bool:
        references = [change.reference for change in changes]

        if references != expected:
            raise AssertionError(f"Expected changes {expected}, got {references}.")

        return True

    return assertion

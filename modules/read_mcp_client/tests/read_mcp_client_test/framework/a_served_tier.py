"""The real read tier, served over ports a case says the answers of.

Its tools and its wire are the tier's own, and what its tools read through is stood in
for at Argus's own ports - so nothing here names a vendor, and a deployment that changes
one leaves this suite as it is. What each adapter does with what a port asks of it is
that adapter's suite's to say, and what the process puts behind the ports its root's
(`apps_test.component.test_read_mcp`).
"""

from __future__ import annotations

from collections.abc import Callable, Generator
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any, Final
from unittest.mock import Mock, create_autospec

from alerting_platform import AlertingPlatform
from argus_testkit import as_handed
from code_host import CodeHostReads
from core.embedding import Embedder
from core.replay import Receipts
from deployment_platform import DeploymentPlatformReads
from evidence_contract import EvidenceWindows
from log_source import LogSource
from mcp_transport import ReadMcpEndpoint
from metrics_source import MetricsSource, SeriesClassifier
from postgres import Connections
from read_mcp_client import ReadTier, read_mcp
from read_mcp_server import build_server
from repository_index import IndexSettings
from service_register import ServiceRegister
from serving_testkit import LOOPBACK, served
from target_repository import (
    PYTEST_COLLECTS,
    CodeSearch,
    RepositoryOf,
    SuiteNaming,
    TargetRepository,
)

# The repository the tier says holds whichever service it is asked about.
SOME_REPOSITORY: Final = TargetRepository(name="some-owner/some-repository",
                                          deployed_branch="main",
                                          source_paths=(),
                                          suite_naming=SuiteNaming(PYTEST_COLLECTS))

# Where a server is built to be served, which `served` says instead.
_DONT_CARE_PORT: Final = 8198


@dataclass(frozen=True)
class AServedTier:
    """The tier, and the ports its cases stand in for, each answering nothing until a
    case says what."""

    endpoint: ReadMcpEndpoint
    logs: Mock
    metrics: Mock
    platform: Mock
    code: Mock
    rules: Mock

    def forgets(self) -> None:
        """Every port as it started: answering nothing, and never asked."""
        for port in (self.logs, self.metrics, self.platform, self.code, self.rules):
            port.reset_mock(return_value=True, side_effect=True)

    def asked[T](self, ask: Callable[[ReadTier], T]) -> Callable[[], T]:
        """`ask` put to the tier over a session of its own, closed on the way out, so a
        test leaves no session and no thread behind it."""
        def step() -> T:
            with read_mcp(self.endpoint,
                          receipts=create_autospec(Receipts, instance=True)) as tier:
                return ask(tier)

        return step


@contextmanager
def a_served_tier() -> Generator[AServedTier]:
    """The read tier over ports nobody has said the answers of, served on a port of its
    own for as long as the block runs. It searches code by grep alone: no store and no
    model is behind it."""
    logs = create_autospec(LogSource, instance=True)
    metrics = create_autospec(MetricsSource, instance=True)
    platform = create_autospec(DeploymentPlatformReads, instance=True)
    code = create_autospec(CodeHostReads, instance=True)
    rules = create_autospec(AlertingPlatform, instance=True)
    kept: list[Any] = []
    build_server(
        as_handed(ReadMcpEndpoint)(read_mcp_host=LOOPBACK, read_mcp_port=_DONT_CARE_PORT),
        as_handed(EvidenceWindows)(),
        logs,
        metrics,
        platform,
        code,
        create_autospec(ServiceRegister, instance=True),
        create_autospec(RepositoryOf, instance=True, return_value=SOME_REPOSITORY),
        CodeSearch.GREP,
        create_autospec(IndexSettings, instance=True),
        Mock(),
        create_autospec(Embedder, instance=True),
        rules,
        create_autospec(SeriesClassifier, instance=True),
        create_autospec(Connections, instance=True),
        told={}
    ).serve(run=lambda app, **_: kept.append(app))

    with served(kept[0]) as base_url:
        yield AServedTier(
            endpoint=as_handed(ReadMcpEndpoint)(read_mcp_host=LOOPBACK,
                                                read_mcp_port=_the_port_in(base_url)),
            logs=logs,
            metrics=metrics,
            platform=platform,
            code=code,
            rules=rules
        )


def _the_port_in(base_url: str) -> int:
    return int(base_url.rsplit(":", maxsplit=1)[1])

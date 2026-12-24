"""The read tier's tools as it declares them, for a suite that offers them to a
model with no read tier running.

An agent offers the read tier's reads as the server lists them (MCP,
`tools/list`), so a suite that drives an agent needs that list - and a copy
written here would be a second definition of every tool, the thing the server
owning them exists to end. So the server is built in-process and asked: listing
calls no tool, and nothing it is configured to reach is reached.

Built for one way of finding source, since that decides which repository tools
it serves. The search by meaning is served only where an index is kept; a tier
built to serve it is handed its embedder, here a stand-in that loads no model.
"""

from __future__ import annotations

import asyncio
from collections.abc import Collection, Mapping
from unittest.mock import create_autospec

from agent_runtime import ToolDefinition
from alerting_platform import AlertingPlatform
from argus_testkit import as_handed
from code_host import CodeHostReads
from core.embedding import Embedder
from core.vector_store import VectorSearch
from deployment_platform import DeploymentPlatformReads
from evidence_contract import EvidenceWindows
from flag_provider import FlagProviderReads
from log_source import LogSource
from mcp.server.mcpserver import MCPServer
from mcp_transport import ReadMcpEndpoint
from metrics_source import MetricsSource, SeriesClassifier
from postgres import Connections
from read_mcp_client import offered
from read_mcp_server import build_server
from repository_index import IndexSettings
from service_register import ServiceRegister
from target_repository import PYTEST_COLLECTS, CodeSearch, SuiteNaming, TargetRepository

SEARCHING_BY_GREP_ALONE = CodeSearch.GREP

# What the index a read tier searches is built with: required by the settings,
# and read by nothing here, since no case opens a store.
DONT_CARE_COLLECTION = "dont-care-collection"
DONT_CARE_EMBEDDING_MODEL = "dont-care-model"
DONT_CARE_MAX_LINES = 60
DONT_CARE_OVERLAP = 10
DONT_CARE_SCOPE = ("src",)


def what_the_read_tier_offers(held: Mapping[str, Collection[str]],
                              mode: CodeSearch = SEARCHING_BY_GREP_ALONE
                              ) -> list[ToolDefinition]:
    """The tools `held` names, as one deployment's read tier declares them -
    offered as an agent offers them, by the read client's own `offered`."""
    # `asyncio.run` rather than an async helper: listing is the only
    # asynchronous thing here, and no suite in the workspace is async.
    listed = asyncio.run(_a_read_tier(mode).list_tools())

    return offered(held, listed)


def every_tool_the_read_tier_lists(mode: CodeSearch = SEARCHING_BY_GREP_ALONE) -> list[str]:
    """Every tool one deployment's read tier lists, by name - offered to a
    model or asked only by code."""
    return [tool.name for tool in asyncio.run(_a_read_tier(mode).list_tools())]


def _a_read_tier(mode: CodeSearch) -> MCPServer:
    """One deployment's read tier, reaching nothing."""
    # Windows that agree with each other, as the settings refuse any that do
    # not: the metrics span wider than the log ceiling.
    windows = as_handed(EvidenceWindows)(log_initial_lookback_minutes=5,
                                         log_initial_lookahead_minutes=5,
                                         log_max_window_minutes=60,
                                         metrics_window_minutes=120)

    return build_server(
        as_handed(ReadMcpEndpoint)(read_mcp_host="127.0.0.1",
                                   read_mcp_port=8090),
        windows,
        create_autospec(LogSource, instance=True),
        create_autospec(MetricsSource, instance=True),
        create_autospec(FlagProviderReads, instance=True),
        create_autospec(DeploymentPlatformReads, instance=True),
        create_autospec(CodeHostReads, instance=True),
        create_autospec(ServiceRegister, instance=True),
        lambda dont_care_service: TargetRepository(name="dont-care/repository",
                                                   deployed_branch="dont-care-branch",
                                                   source_paths=DONT_CARE_SCOPE,
                                                   suite_naming=SuiteNaming(PYTEST_COLLECTS)),
        mode,
        as_handed(IndexSettings)(repository_index_collection=DONT_CARE_COLLECTION,
                                 repository_index_embedding_model=DONT_CARE_EMBEDDING_MODEL,
                                 repository_index_max_lines=DONT_CARE_MAX_LINES,
                                 repository_index_chunk_overlap=DONT_CARE_OVERLAP),
        lambda dont_care_repository: create_autospec(VectorSearch, instance=True),
        create_autospec(Embedder, instance=True),
        create_autospec(AlertingPlatform, instance=True),
        create_autospec(SeriesClassifier, instance=True),
        create_autospec(Connections, instance=True)
    )

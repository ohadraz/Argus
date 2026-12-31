"""Which tools a deployment's read tier actually offers.

Every other file here is about what one tool answers. This is about the list
itself, which is a decision `build_server` makes and no other test reads: a
tool registered in the wrong half of that function is offered by one deployment
and missing from another, and every case about what it answers goes on passing.

The half below the index guard is the one that is allowed to vary. A retrieval
by meaning backed by no index answers nothing for every description, which a
model reads as a fact about the code - so where a deployment keeps no store
the tool is not offered at all. Everything above that line is offered by every
deployment, and the register is one of those: whose a dependency is has nothing
to do with how anybody finds source.

And which repository a tool reads, which is settled here and nowhere below: a
caller names the service its incident is on, and this tier looks up the
repository that holds it. Whose log and whose metrics are read is the same
question, and each source is handed the name as it was asked.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any, Final
from unittest.mock import Mock, create_autospec

import pytest
from alerting_platform import AlertingPlatform, AlertRuleUnreadable, RuleEvaluation
from argus_testkit import (
    Assertion,
    Scenario,
    all_of,
    as_handed,
    calling,
    one_record_was_logged,
    the_answer_was,
)
from code_host import CodeHostReads, RepositoryUnreadable
from core.embedding import Embedder
from core.vector_store import VectorSearch, VectorStoreUnreachable
from deployment_platform import (
    Applied,
    DeploymentPlatformReads,
    DeploymentPlatformUnavailable,
    DeploymentRecord,
)
from evidence_contract import (
    READ_TIER_CONTRACT,
    EvidenceWindows,
    LogEntry,
    Measure,
    RuleSeries,
    SeriesQuery,
    ServiceUnderRule,
)
from log_source import LogSource, LogSourceUnavailable
from mcp.client import Client
from mcp.server.mcpserver import MCPServer
from mcp.types import CallToolResult, TextContent, Tool
from mcp_transport import ReadMcpEndpoint
from metrics_source import (
    MetricsSource,
    MetricsSourceUnavailable,
    SeriesClassifier,
    SeriesKind,
)
from postgres import Connections
from read_mcp_server.change_source import ChangeSourceUnavailable
from read_mcp_server.meaning import IndexUnreachable, PassagesOf
from read_mcp_server.placements import PlacementUnreadable
from read_mcp_server.rollouts import RolloutUnreadable
from read_mcp_server.scaling import ScalingUnreadable
from read_mcp_server.server import build_server
from repository_index import IndexSettings
from service_register import ServiceRegister, ServiceRegisterUnavailable
from target_repository import CodeSearch, NoRepositoryDeclared, RepositoryOf

from read_mcp_server_test.framework.builders import a_repository

SEARCHING_BY_GREP_ALONE = CodeSearch.GREP
SEARCHING_BOTH_WAYS = CodeSearch.BOTH

# What the index a read tier searches is built with: required by the settings,
# and read by nothing here, since no case opens a store.
DONT_CARE_COLLECTION = "dont-care-collection"
DONT_CARE_EMBEDDING_MODEL = "dont-care-model"
DONT_CARE_MAX_LINES = 60
DONT_CARE_OVERLAP = 10
DONT_CARE_SIMILARITY_FLOOR = 0.0
SOME_SIMILARITY_FLOOR = 0.42

# How the SDK's client is told to open a session by the `initialize` handshake,
# as the tier's own client opens one - its default speaks to a server in the
# same process without one.
LEGACY_HANDSHAKE: Final = "legacy"

THE_LOGS = "get_log_lines"
THE_METRICS = "get_metrics_summary"
THE_CHANGES = "get_change_events"
THE_REGISTER = "get_service_dependencies"
# The rollout channel's two answers, named because the test below is about both
# being offered. One is read by a model and one by a caller, so a deployment that
# dropped either would still look complete from the other's side.
THE_ROLLOUT_COUNTS = "get_rollout_progress"
THE_ROLLOUT_IN_WORDS = "get_rollout_state"
# How far a service may be scaled out, which the gate asks before it lets one through.
THE_SCALING = "get_service_scaling"
RETRIEVAL_BY_MEANING = "search_repository_by_meaning"
# Where the rule that paged stands, which is what a mitigation on a series alert
# is judged by.
THE_ALERT_RULE = "get_alert_rule"
# Where each replica runs, which the Investigator reads on every incident before
# its model is asked anything.
THE_PLACEMENT = "get_placements"
# A text a search of the source is asked for.
SOME_FLAG = "monthly-spend-feature"
# Whether the commit Code-Fix reads contains the revision that ran, which Code-Fix
# is told before it reads anything.
THE_BRANCH_CONTAINING = "branch_contains_revision"
# Where a branch points, which Code-Fix keeps with a patch before it writes it.
THE_BRANCH_HEAD = "get_branch_head"
THE_FILE_READER = "read_repository_file"
# A file read at a commit, and a revision asked after on a branch.
SOME_PATH = "src/io_shop/spend_summary.py"
SOME_REF = "9abaec7"
SOME_SOURCE = "def average(account): ...\n"
SOME_BRANCH = "release"
SOME_REVISION = "7c3ca00c7528df68d533f6e87acd4f23a55ab342"
SOME_HEAD = "544cef36a8eaf45c5b030c3d5c21473d8176cef3"
# How the code a patch does not change uses what it changes, which Code-Fix's
# submission is held to before it is asked anything.
THE_CODE_OUTSIDE_A_PATCH = "get_code_outside_the_patch"

# Two services, each held in a repository of its own.
SOME_SERVICE = "checkout"
SOME_REPOSITORY = "some-owner/checkout"
SOME_OTHER_SERVICE = "payments"
SOME_OTHER_REPOSITORY = "some-owner/payments"
# What the search by meaning says of its index, asked for without searching.
THE_INDEX_FRESHNESS = "get_repository_index_freshness"
# What a deployment changed, the one of them that needs no repository to answer.
WHAT_A_DEPLOYMENT_CHANGED = "get_what_a_deployment_changed"
# Where a person says which repository holds a service, which a refusal ends in.
THE_DECLARATION = "TARGET_REPOSITORIES"

# Every tool that reads the repository holding a service through the code host, what it
# is asked beside the service, and the read it makes there. What a deployment changed is
# none of them: it is compared where the deployment came from.
EVERY_READ_OF_A_REPOSITORY = [
    pytest.param("search_repository", {"query": SOME_FLAG, "ref": SOME_REF}, "source_at",
                 id="search_repository"),
    pytest.param("list_repository_files", {"ref": SOME_REF}, "files_at",
                 id="list_repository_files"),
    pytest.param(THE_FILE_READER, {"path": SOME_PATH, "ref": SOME_REF}, "file_at",
                 id=THE_FILE_READER),
    pytest.param(THE_CODE_OUTSIDE_A_PATCH, {"files": {SOME_PATH: SOME_SOURCE}, "ref": SOME_REF},
                 "source_at", id=THE_CODE_OUTSIDE_A_PATCH),
    pytest.param(THE_BRANCH_CONTAINING, {"ref": SOME_REF, "revision": SOME_REVISION},
                 "contains", id=THE_BRANCH_CONTAINING),
    pytest.param(THE_BRANCH_HEAD, {"branch": SOME_BRANCH}, "head_of", id=THE_BRANCH_HEAD)
]

# What a failing port says, which every foreseen failure's answer ends in.
SOME_PORT_WORDS = "the port did not answer"
# What a tool reaching a failing port is asked about: read by nothing here but
# the tool's own arguments.
DONT_CARE_SERVICE = "io-shop"
DONT_CARE_RULE = "io-shop-error-rate"
DONT_CARE_DESCRIPTION = "where the month's spend is averaged"
DONT_CARE_WINDOW_START = "2026-09-04T22:00:00Z"
DONT_CARE_WINDOW_END = "2026-09-04T23:00:00Z"
# What the embedder answers any description with: a vector the failing store
# never reads.
DONT_CARE_VECTOR = [0.1, 0.2]

# Each failure the tier declares foreseen, the tool it reaches a caller
# through, what that tool is asked with, and a tier whose port fails so that
# the tool raises it.
EVERY_FORESEEN_FAILURE = [
    pytest.param(THE_LOGS, {"service": DONT_CARE_SERVICE}, LogSourceUnavailable,
                 lambda: _a_read_tier(SEARCHING_BOTH_WAYS, logs=_failing(
                     LogSource, LogSourceUnavailable(SOME_PORT_WORDS))),
                 id="logs"),
    pytest.param(THE_METRICS, {"service": DONT_CARE_SERVICE}, MetricsSourceUnavailable,
                 lambda: _a_read_tier(SEARCHING_BOTH_WAYS, metrics=_failing(
                     MetricsSource, MetricsSourceUnavailable(SOME_PORT_WORDS))),
                 id="metrics"),
    pytest.param(THE_CHANGES,
                 {"service": DONT_CARE_SERVICE, "window_start": DONT_CARE_WINDOW_START,
                  "window_end": DONT_CARE_WINDOW_END},
                 ChangeSourceUnavailable,
                 lambda: _a_read_tier(SEARCHING_BOTH_WAYS, platform=_failing(
                     DeploymentPlatformReads, DeploymentPlatformUnavailable(SOME_PORT_WORDS),
                     at="deployments_of")),
                 id="changes"),
    pytest.param(THE_FILE_READER,
                 {"service": DONT_CARE_SERVICE, "path": SOME_PATH, "ref": SOME_REF},
                 RepositoryUnreadable,
                 lambda: _a_read_tier(SEARCHING_BOTH_WAYS, code=_failing(
                     CodeHostReads, RepositoryUnreadable(SOME_PORT_WORDS),
                     at="file_at")),
                 id="repository"),
    pytest.param(THE_ROLLOUT_COUNTS, {"service": DONT_CARE_SERVICE}, RolloutUnreadable,
                 lambda: _a_read_tier(SEARCHING_BOTH_WAYS, platform=_failing(
                     DeploymentPlatformReads, DeploymentPlatformUnavailable(SOME_PORT_WORDS),
                     at="rollout_of")),
                 id="rollout"),
    pytest.param(THE_SCALING, {"service": DONT_CARE_SERVICE}, ScalingUnreadable,
                 lambda: _a_read_tier(SEARCHING_BOTH_WAYS, platform=_failing(
                     DeploymentPlatformReads, DeploymentPlatformUnavailable(SOME_PORT_WORDS),
                     at="scaling_of")),
                 id="scaling"),
    pytest.param(THE_ALERT_RULE, {"service": DONT_CARE_SERVICE, "rule": DONT_CARE_RULE},
                 AlertRuleUnreadable,
                 lambda: _a_read_tier(SEARCHING_BOTH_WAYS, rules=_failing(
                     AlertingPlatform, AlertRuleUnreadable(SOME_PORT_WORDS),
                     at="evaluation_of")),
                 id="alert-rule"),
    pytest.param(THE_REGISTER, {"service": DONT_CARE_SERVICE}, ServiceRegisterUnavailable,
                 lambda: _a_read_tier(SEARCHING_BOTH_WAYS, register=_failing(
                     ServiceRegister, ServiceRegisterUnavailable(SOME_PORT_WORDS),
                     at="dependencies_of")),
                 id="register"),
    pytest.param(THE_PLACEMENT, {"service": DONT_CARE_SERVICE}, PlacementUnreadable,
                 lambda: _a_read_tier(SEARCHING_BOTH_WAYS, platform=_failing(
                     DeploymentPlatformReads, DeploymentPlatformUnavailable(SOME_PORT_WORDS),
                     at="placements_of")),
                 id="placements"),
    pytest.param(RETRIEVAL_BY_MEANING,
                 {"service": DONT_CARE_SERVICE, "description": DONT_CARE_DESCRIPTION,
                  "ref": SOME_REF},
                 IndexUnreachable,
                 lambda: _a_read_tier(SEARCHING_BOTH_WAYS,
                                      passages=_failing(
                                          VectorSearch,
                                          VectorStoreUnreachable(SOME_PORT_WORDS),
                                          at="nearest"),
                                      embed=_an_embedder()),
                 id="index")
]

# The tools a model is offered as this tier declares them (MCP, `tools/list`),
# each with the arguments its caller fills in itself rather than asking the
# model for. The search by meaning is one of them, and absent here only because
# the tier these cases build searches by grep alone.
OFFERED_TO_A_MODEL = {
    "get_service_dependencies": {"service"},
    "get_what_a_deployment_changed": {"service"},
    "get_rollout_state": {"service"},
    "search_repository": {"service", "ref"},
    "list_repository_files": {"service", "ref"},
    "read_repository_file": {"service", "ref"}
}

# Anthropic's floor for a tool's description ("Define tools": at least three
# to four sentences, more for a complex tool).
FEWEST_SENTENCES = 3


@pytest.mark.unit
def test_a_deployment_with_no_index_still_offers_the_service_register() -> None:
    # The failure this exists for, and it cost a whole stack run to find: the
    # register was registered below the guard that skips the index tools, so
    # under `grep` the read tier answered "unknown tool" - the walk's own read
    # of the estate failed, the gate found nothing within reach, and a restart
    # aimed at a dependency was refused for a reason nothing in the incident
    # was wrong about.
    #
    # Whose a dependency is has nothing to do with how anybody finds source,
    # which is exactly why putting the two together looked harmless.
    Scenario() \
        .given(a_deployment_that_keeps_no_index := _a_read_tier_searching(
            SEARCHING_BY_GREP_ALONE
        )) \
        .when(lambda: _the_tools_offered_by(a_deployment_that_keeps_no_index)) \
        .then(all_of(
            _the_tools_include(THE_REGISTER),
            _the_tools_exclude(RETRIEVAL_BY_MEANING)))


@pytest.mark.unit
def test_every_deployment_offers_the_rollout_counts_a_mitigation_waits_on() -> None:
    # Above the index guard, like the register and for a related reason. What a
    # deployment keeps no store for is how anybody finds source; whether a
    # rollback has reached every replica is not a search, and a tier that offered
    # it under one search mode and not the other would leave Mitigation unable to
    # tell that its own change had landed - on half the deployments, and only
    # under a mode no unit test exercises.
    #
    # Asserted alongside the prose channel rather than instead of it. Both are
    # offered: `get_rollout_state` answers an Investigator's model in sentences,
    # and this answers a caller in counts, and dropping either to add the other is
    # the mistake the pair exists to prevent.
    Scenario() \
        .given(a_deployment_that_keeps_no_index := _a_read_tier_searching(
            SEARCHING_BY_GREP_ALONE
        )) \
        .when(lambda: _the_tools_offered_by(a_deployment_that_keeps_no_index)) \
        .then(all_of(
            _the_tools_include(THE_ROLLOUT_COUNTS),
            _the_tools_include(THE_ROLLOUT_IN_WORDS)))


@pytest.mark.unit
def test_every_deployment_offers_what_scales_a_service() -> None:
    # Above the index guard for the rollout counts' reason: without it a scale-out at its
    # ceiling is taken on half the deployments and refused on the others.
    Scenario() \
        .given(a_deployment_that_keeps_no_index := _a_read_tier_searching(
            SEARCHING_BY_GREP_ALONE
        )) \
        .when(lambda: _the_tools_offered_by(a_deployment_that_keeps_no_index)) \
        .then(_the_tools_include(THE_SCALING))


@pytest.mark.unit
def test_every_deployment_offers_the_alert_rule_a_mitigation_is_judged_by() -> None:
    # Above the index guard for the rollout counts' reason: whether the rule
    # that paged has stopped firing is not a search, and a tier offering it
    # under one search mode only would leave Mitigation unable to judge its own
    # action on half the deployments.
    Scenario() \
        .given(a_deployment_that_keeps_no_index := _a_read_tier_searching(
            SEARCHING_BY_GREP_ALONE
        )) \
        .when(lambda: _the_tools_offered_by(a_deployment_that_keeps_no_index)) \
        .then(_the_tools_include(THE_ALERT_RULE))


@pytest.mark.unit
def test_every_deployment_offers_where_the_replicas_run() -> None:
    # Above the index guard for the rollout counts' reason: where a pod runs is
    # not a search, and a tier offering it under one mode only would leave the
    # Investigator's every round without the one reading a moved replica shows in.
    Scenario() \
        .given(a_deployment_that_keeps_no_index := _a_read_tier_searching(
            SEARCHING_BY_GREP_ALONE
        )) \
        .when(lambda: _the_tools_offered_by(a_deployment_that_keeps_no_index)) \
        .then(_the_tools_include(THE_PLACEMENT))


@pytest.mark.unit
def test_every_deployment_offers_whether_the_branch_read_contains_what_ran() -> None:
    # Above the index guard for the rollout counts' reason: whether a revision
    # is on the branch Code-Fix reads is not a search, and a tier offering it
    # under one mode only would leave Code-Fix told on half the deployments and
    # silent on the rest.
    Scenario() \
        .given(a_deployment_that_keeps_no_index := _a_read_tier_searching(
            SEARCHING_BY_GREP_ALONE
        )) \
        .when(lambda: _the_tools_offered_by(a_deployment_that_keeps_no_index)) \
        .then(_the_tools_include(THE_BRANCH_CONTAINING))


@pytest.mark.unit
def test_every_deployment_offers_where_a_branch_points() -> None:
    # Above the index guard for the rollout counts' reason: where a branch
    # points is not a search, and a tier offering it under one mode only would
    # leave Code-Fix with no commit to cut a fix from on half the deployments.
    Scenario() \
        .given(a_deployment_that_keeps_no_index := _a_read_tier_searching(
            SEARCHING_BY_GREP_ALONE
        )) \
        .when(lambda: _the_tools_offered_by(a_deployment_that_keeps_no_index)) \
        .then(_the_tools_include(THE_BRANCH_HEAD))


@pytest.mark.unit
def test_every_deployment_offers_what_the_code_outside_a_patch_does_with_it() -> None:
    # Above the index guard for the rollout counts' reason: what the code a
    # patch does not change does with what it changes is read off the syntax
    # tree, not searched, and Code-Fix is held to it on every deployment.
    Scenario() \
        .given(a_deployment_that_keeps_no_index := _a_read_tier_searching(
            SEARCHING_BY_GREP_ALONE
        )) \
        .when(lambda: _the_tools_offered_by(a_deployment_that_keeps_no_index)) \
        .then(_the_tools_include(THE_CODE_OUTSIDE_A_PATCH))


@pytest.mark.unit
def test_a_deployment_with_no_index_says_so_when_it_starts(
    caplog: pytest.LogCaptureFixture
) -> None:
    # Which of the two read tiers this is decides what Code-Fix is offered, and
    # is otherwise visible only in a tool list nobody reads.
    Scenario() \
        .given(
            calling(lambda: caplog.set_level(logging.INFO)),
            a_deployment_that_keeps_no_index := _a_read_tier_searching(
                SEARCHING_BY_GREP_ALONE
            )
        ) \
        .when(lambda: _the_tools_offered_by(a_deployment_that_keeps_no_index)) \
        .then(
            one_record_was_logged(caplog, "read_mcp_server.server", logging.INFO,
                                  "search by meaning not offered",
                                  values={"code_search": SEARCHING_BY_GREP_ALONE})
        )


@pytest.mark.unit
@pytest.mark.parametrize("tool", sorted(OFFERED_TO_A_MODEL))
def test_a_tool_a_model_is_offered_describes_each_argument_the_model_is_asked_for(
    tool: str
) -> None:
    # What an argument means, and what it changes, is said beside it rather
    # than in the tool's prose - which is also what keeps the prose from
    # describing an argument the model is never shown.
    Scenario() \
        .when(lambda: _the_tool_listed(SEARCHING_BY_GREP_ALONE, tool)) \
        .then(_every_argument_but(OFFERED_TO_A_MODEL[tool]).is_described())


@pytest.mark.unit
@pytest.mark.parametrize("tool", sorted(OFFERED_TO_A_MODEL))
def test_a_tool_a_model_is_offered_is_described_for_the_model(tool: str) -> None:
    # The description a tool is listed with is the one a model reads. A
    # docstring written for whoever maintains the server - where the behaviour
    # lives, what is not acted on yet - would reach every prompt as it stands,
    # and an argument its caller fills in has no place in it.
    Scenario() \
        .when(lambda: _the_tool_listed(SEARCHING_BY_GREP_ALONE, tool)) \
        .then(all_of(
            _it_is_described_in_at_least(FEWEST_SENTENCES),
            _its_description_does_not_say("registration only"),
            *(_its_description_does_not_say(f"`{argument}`")
              for argument in OFFERED_TO_A_MODEL[tool])))


@pytest.mark.unit
def test_the_file_reader_tells_a_model_to_read_several_files_in_one_turn() -> None:
    # Measured over Code-Fix's recorded corpus rather than supposed: the model
    # asked for exactly one file in 59 of 88 turns, and its widest turn was two
    # in most walks and four in two of them. Nothing in its loop was holding it
    # to one - every parallel call is answered in a single reply - so what did
    # was this tool's own first sentence, "Read one file's entire contents",
    # which reads as a limit where a unit was meant.
    #
    # Worth correcting because turns are what the resend is quadratic in, and
    # said in the tool rather than in a brief, because the sentence that reads
    # as the constraint is the sentence that has to stop reading that way.
    Scenario() \
        .when(lambda: _the_tool_listed(SEARCHING_BY_GREP_ALONE, THE_FILE_READER)) \
        .then(_its_description_says("several files"))


@pytest.mark.unit
def test_a_file_is_read_by_the_code_host_at_the_path_and_ref_asked_for() -> None:
    # Two strings handed on by position: swapped, the host is asked for a file
    # named like a commit at a commit named like a path.
    code = _a_code_host()
    code.file_at.return_value = SOME_SOURCE

    Scenario() \
        .given(read_tier := _a_read_tier(SEARCHING_BY_GREP_ALONE, code=code)) \
        .when(lambda: _asked(read_tier, THE_FILE_READER,
                             path=SOME_PATH, ref=SOME_REF,
                             service=DONT_CARE_SERVICE).structured_content) \
        .then(all_of(
            the_answer_was({"result": SOME_SOURCE}),
            lambda _: _the_code_host_was_asked(code.file_at, (SOME_PATH, SOME_REF))
        ))


@pytest.mark.unit
def test_whether_a_commit_holds_a_revision_is_asked_of_the_code_host_as_named() -> None:
    # Asked at the commit Code-Fix reads every file at, which is a ref like
    # any other. Swapped, the host is asked whether the revision holds that
    # commit, and Code-Fix is told what ran is not in what it reads - or that it is.
    code = _a_code_host()
    code.contains.return_value = True

    Scenario() \
        .given(read_tier := _a_read_tier(SEARCHING_BY_GREP_ALONE, code=code)) \
        .when(lambda: _asked(read_tier, THE_BRANCH_CONTAINING,
                             ref=SOME_HEAD, revision=SOME_REVISION,
                             service=DONT_CARE_SERVICE).structured_content) \
        .then(all_of(
            the_answer_was({"result": True}),
            lambda _: _the_code_host_was_asked(code.contains, (SOME_HEAD, SOME_REVISION))
        ))


@pytest.mark.unit
def test_where_a_branch_points_is_asked_of_the_code_host_for_the_branch_named() -> None:
    code = _a_code_host()
    code.head_of.return_value = SOME_HEAD

    Scenario() \
        .given(read_tier := _a_read_tier(SEARCHING_BY_GREP_ALONE, code=code)) \
        .when(lambda: _asked(read_tier, THE_BRANCH_HEAD,
                             branch=SOME_BRANCH, service=DONT_CARE_SERVICE).structured_content) \
        .then(all_of(
            the_answer_was({"result": SOME_HEAD}),
            lambda _: _the_code_host_was_asked(code.head_of, (SOME_BRANCH,))
        ))


@pytest.mark.unit
def test_the_log_is_read_of_the_service_it_is_asked_about() -> None:
    # Registered without it, the tool would answer an incident on one service
    # from whatever log there is, in exactly the shape a right answer has.
    some_entry = LogEntry(at=None, text="dont-care")
    logs: Mock = create_autospec(LogSource, instance=True, return_value=[some_entry])

    Scenario() \
        .given(read_tier := _a_read_tier(SEARCHING_BY_GREP_ALONE, logs=logs)) \
        .when(lambda: _asked(read_tier, THE_LOGS, service=SOME_SERVICE)) \
        .then(lambda _: _the_one_service_read_was(logs, SOME_SERVICE))


@pytest.mark.unit
def test_the_metrics_are_read_of_the_service_they_are_asked_about() -> None:
    metrics: Mock = create_autospec(MetricsSource, instance=True, return_value=[])

    Scenario() \
        .given(read_tier := _a_read_tier(SEARCHING_BY_GREP_ALONE, metrics=metrics)) \
        .when(lambda: _asked(read_tier, THE_METRICS, service=SOME_SERVICE)) \
        .then(lambda _: _the_one_service_read_was(metrics, SOME_SERVICE))


@pytest.mark.unit
def test_what_the_rules_series_measures_is_said_of_the_service_it_is_asked_about() -> None:
    # A rule watches one service's series, and whether that is the figure Argus
    # reads is a question about that service.
    some_rule = "some-rule"
    rules: Mock = create_autospec(AlertingPlatform, instance=True)
    rules.evaluation_of.return_value = RuleEvaluation(
        rule=some_rule, service_is=ServiceUnderRule.NORMAL,
        evaluated_at=datetime(2026, 9, 4, 22, 0, tzinfo=UTC),
        range_seconds=60, interval_seconds=60, keep_firing_for_seconds=0, pending_seconds=0,
        held_over_for_seconds=0,
        series=RuleSeries(query=SeriesQuery("dont_care"), worse_when="above")
    )
    classify: Mock = create_autospec(
        SeriesClassifier, instance=True,
        return_value=SeriesKind(measures=Measure.OTHER, unit=None)
    )

    Scenario() \
        .given(read_tier := _a_read_tier(SEARCHING_BY_GREP_ALONE, rules=rules,
                                         classify=classify)) \
        .when(lambda: _asked(read_tier, THE_ALERT_RULE, service=SOME_SERVICE, rule=some_rule)) \
        .then(lambda _: _the_one_service_read_was(classify, SOME_SERVICE))


@pytest.mark.unit
@pytest.mark.parametrize(("tool", "arguments", "read"), EVERY_READ_OF_A_REPOSITORY)
def test_a_tool_reads_the_repository_that_holds_the_service_it_is_asked_about(
    tool: str, arguments: dict[str, object], read: str
) -> None:
    # A tool that took the service and read one repository whatever it said
    # would answer an incident on one service from the source of another, in
    # exactly the shape a right answer has.
    code = _a_code_host()

    Scenario() \
        .given(read_tier := _a_read_tier(
            SEARCHING_BY_GREP_ALONE, code=code,
            repository_of=_each_held_in({SOME_SERVICE: SOME_REPOSITORY,
                                         SOME_OTHER_SERVICE: SOME_OTHER_REPOSITORY})
        )) \
        .when(lambda: _asked(read_tier, tool, service=SOME_OTHER_SERVICE, **arguments)) \
        .then(lambda _: _the_one_repository_asked_was(getattr(code, read),
                                                      SOME_OTHER_REPOSITORY))


@pytest.mark.unit
@pytest.mark.parametrize(("tool", "arguments"), [
    pytest.param(THE_INDEX_FRESHNESS, {"ref": SOME_REF}, id=THE_INDEX_FRESHNESS),
    pytest.param(RETRIEVAL_BY_MEANING, {"description": DONT_CARE_DESCRIPTION, "ref": SOME_REF},
                 id=RETRIEVAL_BY_MEANING)
])
def test_a_tool_over_the_index_looks_up_the_repository_of_the_service_it_is_asked_about(
    tool: str, arguments: dict[str, object]
) -> None:
    # What is recorded of the index is kept by repository, and read from a
    # database no case here has - so held to the lookup alone.
    repository_of = _each_held_in({SOME_SERVICE: SOME_REPOSITORY,
                                   SOME_OTHER_SERVICE: SOME_OTHER_REPOSITORY})

    Scenario() \
        .given(read_tier := _a_read_tier(SEARCHING_BOTH_WAYS, embed=_an_embedder(),
                                         repository_of=repository_of)) \
        .when(lambda: _asked(read_tier, tool, service=SOME_OTHER_SERVICE, **arguments)) \
        .then(lambda _: _the_one_service_looked_up_was(repository_of, SOME_OTHER_SERVICE))


@pytest.mark.unit
@pytest.mark.parametrize(("tool", "arguments"), [
    pytest.param("search_repository", {"query": SOME_FLAG, "ref": SOME_REF},
                 id="search_repository"),
    pytest.param("list_repository_files", {"ref": SOME_REF}, id="list_repository_files"),
    pytest.param(THE_FILE_READER, {"path": SOME_PATH, "ref": SOME_REF}, id=THE_FILE_READER),
    pytest.param(THE_CODE_OUTSIDE_A_PATCH, {"files": {SOME_PATH: SOME_SOURCE}, "ref": SOME_REF},
                 id=THE_CODE_OUTSIDE_A_PATCH),
    pytest.param(THE_BRANCH_CONTAINING, {"ref": SOME_REF, "revision": SOME_REVISION},
                 id=THE_BRANCH_CONTAINING),
    pytest.param(THE_BRANCH_HEAD, {"branch": SOME_BRANCH}, id=THE_BRANCH_HEAD),
    pytest.param(THE_INDEX_FRESHNESS, {"ref": SOME_REF}, id=THE_INDEX_FRESHNESS),
    pytest.param(RETRIEVAL_BY_MEANING, {"description": DONT_CARE_DESCRIPTION, "ref": SOME_REF},
                 id=RETRIEVAL_BY_MEANING)
])
def test_a_tool_that_reads_code_refuses_a_service_this_tier_has_no_repository_for(
    tool: str, arguments: dict[str, object]
) -> None:
    # Refused and not answered emptily, which would say the code is not there - and
    # never answered from the repository of another service.
    code = _a_code_host()

    Scenario() \
        .given(read_tier := _a_read_tier(SEARCHING_BOTH_WAYS, code=code, embed=_an_embedder(),
                                         repository_of=_held_in_none())) \
        .when(lambda: _asked(read_tier, tool, service=SOME_SERVICE, **arguments)) \
        .then(all_of(
            _it_failed_in_its_words_alone(NoRepositoryDeclared, THE_DECLARATION),
            lambda _: _the_code_host_was_asked_nothing(code)
        ))


@pytest.mark.unit
def test_what_a_deployment_changed_is_answered_for_a_service_with_no_repository() -> None:
    # Nobody looks first whether there is a repository, and that there is none is a
    # fact about the deployment asked after: it cannot be compared.
    code = _a_code_host()

    Scenario() \
        .given(read_tier := _a_read_tier(
            SEARCHING_BY_GREP_ALONE, code=code,
            platform=_a_platform_that_deployed(SOME_HEAD, SOME_REVISION),
            repository_of=_held_in_none()
        )) \
        .when(lambda: _asked(read_tier, WHAT_A_DEPLOYMENT_CHANGED, service=SOME_SERVICE,
                             revision=SOME_REVISION).is_error) \
        .then(all_of(
            the_answer_was(expected=False),
            lambda _: _the_code_host_was_asked_nothing(code)
        ))


@pytest.mark.unit
@pytest.mark.parametrize(("tool", "arguments", "foreseen", "a_read_tier_failing"),
                         EVERY_FORESEEN_FAILURE)
def test_a_failure_the_tier_foresaw_is_said_in_its_own_words(
    tool: str,
    arguments: dict[str, object],
    foreseen: type[Exception],
    a_read_tier_failing: Callable[[], MCPServer]
) -> None:
    # Each was raised to be read, and its words say what failed. One the tier
    # left undeclared would be said as a failure nobody foresaw, its type in
    # front of its words - in an escalation's reason and the timeline - for a
    # failure the tier was written to report.
    Scenario() \
        .given(read_tier := a_read_tier_failing()) \
        .when(lambda: _asked(read_tier, tool, **arguments)) \
        .then(_it_failed_in_its_words_alone(foreseen, SOME_PORT_WORDS))


@pytest.mark.unit
@pytest.mark.parametrize("tool", [THE_LOGS, THE_METRICS, THE_CHANGES])
def test_a_window_whose_ends_are_the_wrong_way_round_is_refused(tool: str) -> None:
    # Answered as a read of nothing, it would say that nothing happened.
    some_start = DONT_CARE_WINDOW_START
    some_end = DONT_CARE_WINDOW_END

    Scenario() \
        .given(read_tier := _a_read_tier(SEARCHING_BY_GREP_ALONE)) \
        .when(lambda: _asked(read_tier, tool, service=DONT_CARE_SERVICE,
                             window_start=some_end, window_end=some_start)) \
        .then(_it_was_refused_saying("ends before it starts"))


def _a_code_host() -> Mock:
    code: Mock = create_autospec(CodeHostReads, instance=True)

    return code


def _a_platform_that_deployed(*revisions: str) -> Mock:
    """A deployment platform whose history of any service is these revisions,
    oldest first."""
    platform: Mock = create_autospec(DeploymentPlatformReads, instance=True)
    platform.deployments_of.return_value = [
        DeploymentRecord(revision=revision,
                         deployed_at=datetime(2026, 9, 4, hour, tzinfo=UTC),
                         applied=Applied(revision=revision, source="the one source"),
                         repo_url=None, path=None, initiated_by=None)
        for hour, revision in enumerate(revisions, start=10)
    ]

    return platform


def _each_held_in(repositories: dict[str, str]) -> Mock:
    """The lookup a root hands this tier, over these services and no other."""
    repository_of: Mock = create_autospec(
        RepositoryOf, instance=True,
        side_effect=lambda service, /: a_repository(repositories[service])
    )

    return repository_of


def _held_in_none() -> Mock:
    """The lookup of a tier whose declaration holds no service it is asked about."""
    repository_of: Mock = create_autospec(RepositoryOf, instance=True, return_value=None)

    return repository_of


def _the_code_host_was_asked_nothing(code: Mock) -> bool:
    if code.method_calls:
        raise AssertionError(f"Expected the code host asked nothing, got {code.method_calls}.")

    return True


def _the_one_repository_asked_was(asked: Mock, repository: str) -> bool:
    made = [each.kwargs["repository"] for each in asked.call_args_list]

    if made != [repository]:
        raise AssertionError(
            f"Expected the code host asked once, about [{repository}], and it was asked "
            f"about {made}."
        )

    return True


def _the_one_service_looked_up_was(repository_of: Mock, service: str) -> bool:
    made = [each.args for each in repository_of.call_args_list]

    if made != [(service,)]:
        raise AssertionError(
            f"Expected one repository looked up, [{service}]'s, and those looked up "
            f"were {made}."
        )

    return True


def _the_one_service_read_was(source: Mock, service: str) -> bool:
    """That a source was asked once, and first of all about `service`."""
    made = [each.args[0] for each in source.call_args_list]

    if made != [service]:
        raise AssertionError(f"Expected one read, of [{service}], got {made}.")

    return True


def _the_code_host_was_asked(asked: Mock, expected: tuple[object, ...]) -> bool:
    made = [each.args for each in asked.call_args_list]

    if made != [expected]:
        raise AssertionError(
            f"Expected the code host asked once with {expected}, and it was asked {made}"
        )

    return True


@pytest.mark.unit
def test_the_search_by_meaning_searches_the_passages_of_the_repository_it_answers_for() -> None:
    # Each repository's passages are a collection of their own. Handed another's,
    # the search answers from source that is not the service's, in exactly the
    # shape a right answer has.
    passages_of = _passages_searched_in(create_autospec(VectorSearch, instance=True))

    Scenario() \
        .given(read_tier := _a_read_tier(SEARCHING_BOTH_WAYS, embed=_an_embedder(),
                                         passages_of=passages_of,
                                         repository_of=_each_held_in({
                                             SOME_SERVICE: SOME_REPOSITORY,
                                             SOME_OTHER_SERVICE: SOME_OTHER_REPOSITORY}))) \
        .when(lambda: _asked(read_tier, RETRIEVAL_BY_MEANING, description=DONT_CARE_DESCRIPTION,
                             ref=SOME_REF, service=SOME_OTHER_SERVICE)) \
        .then(lambda _: _the_passages_asked_for_were_those_of(passages_of, SOME_OTHER_REPOSITORY))


@pytest.mark.unit
def test_the_search_by_meaning_answers_above_the_floor_configured_beside_its_model() -> None:
    # The floor is one embedding model's figure. Held anywhere but beside the
    # model's own setting, naming another model leaves its hits judged by the
    # first one's.
    some_search = create_autospec(VectorSearch, instance=True)
    some_search.nearest.return_value = []

    Scenario() \
        .given(read_tier := _a_read_tier(SEARCHING_BOTH_WAYS, embed=_an_embedder(),
                                         passages=some_search,
                                         similarity_floor=SOME_SIMILARITY_FLOOR)) \
        .when(lambda: _asked(read_tier, RETRIEVAL_BY_MEANING, description=DONT_CARE_DESCRIPTION,
                             ref=SOME_REF, service=SOME_SERVICE)) \
        .then(lambda _: _the_passages_were_searched_above(some_search, SOME_SIMILARITY_FLOOR))


def _the_passages_were_searched_above(search: Mock, floor: float) -> bool:
    asked = [each.kwargs.get("floor") for each in search.nearest.call_args_list]

    if asked != [floor]:
        raise AssertionError(
            f"Expected the passages to be searched once above [{floor}], and the floors "
            f"asked for were {asked}."
        )

    return True


def _the_passages_asked_for_were_those_of(passages_of: Mock, repository: str) -> bool:
    asked = [each.args[0].name for each in passages_of.call_args_list]

    if asked != [repository]:
        raise AssertionError(
            f"Expected the passages of [{repository}] alone to be searched, and those "
            f"asked for were {asked}."
        )

    return True


def _asked(server: MCPServer, tool: str, **arguments: object) -> CallToolResult:
    """One call over a real MCP session held in memory, opened by the handshake
    the tier's own client opens one with."""
    async def over_a_session() -> CallToolResult:
        async with Client(server, mode=LEGACY_HANDSHAKE) as session:
            return await session.call_tool(tool, dict(arguments))

    return asyncio.run(over_a_session())


def _the_tool_listed(mode: CodeSearch, name: str) -> Tool:
    """One tool as one deployment's read tier lists it."""
    found = [tool for tool in asyncio.run(_a_read_tier(mode).list_tools())
             if tool.name == name]

    if len(found) != 1:
        raise AssertionError(f"Expected one tool listed as [{name}], got {len(found)}.")

    return found[0]


def _every_argument_but(bound: set[str]) -> _Arguments:
    return _Arguments(bound)


class _Arguments:
    """The arguments of a listed tool its caller does not fill in."""

    def __init__(self, bound: set[str]) -> None:
        self._bound = bound

    def is_described(self) -> Assertion[Tool]:
        def assertion(tool: Tool) -> bool:
            undescribed = [
                argument
                for argument, schema in tool.input_schema.get("properties", {}).items()
                if argument not in self._bound and not schema.get("description")
            ]

            if undescribed:
                raise AssertionError(
                    f"Expected every argument [{tool.name}] asks a model for to be "
                    f"described, and {undescribed} are not."
                )

            return True

        return assertion


def _it_is_described_in_at_least(sentences: int) -> Assertion[Tool]:
    def assertion(tool: Tool) -> bool:
        said = (tool.description or "").strip()
        counted = said.count(". ") + (1 if said.endswith(".") else 0)

        if counted < sentences:
            raise AssertionError(
                f"Expected [{tool.name}] described in at least {sentences} sentences, "
                f"and it is described in {counted}: [{said}]."
            )

        return True

    return assertion


def _its_description_says(wanted: str) -> Assertion[Tool]:
    def assertion(tool: Tool) -> bool:
        said = tool.description or ""

        if wanted not in said:
            raise AssertionError(
                f"Expected [{tool.name}]'s description to say [{wanted}], and it says "
                f"[{said}]."
            )

        return True

    return assertion


def _its_description_does_not_say(unwanted: str) -> Assertion[Tool]:
    def assertion(tool: Tool) -> bool:
        said = tool.description or ""

        if unwanted in said:
            raise AssertionError(
                f"Expected [{tool.name}]'s description not to say [{unwanted}], and it "
                f"says [{said}]."
            )

        return True

    return assertion


def _the_tools_offered_by(mode: CodeSearch) -> list[str]:
    """Every tool one deployment's read tier registers, by name.

    Built rather than asserted against a list written here. What the server
    offers is the thing under test, and a second copy of the list would be a
    second place to forget a tool.
    """
    # `asyncio.run` rather than an async test. Listing what a server offers is
    # the only asynchronous thing this file touches, nothing else in the
    # workspace is an async test, and `asyncio_mode` is unconfigured - so a
    # coroutine here would be a new convention bought for one call.
    return [tool.name for tool in asyncio.run(_a_read_tier(mode).list_tools())]


def _a_read_tier(mode: CodeSearch,
                 code: Mock | None = None,
                 *,
                 logs: Mock | None = None,
                 metrics: Mock | None = None,
                 platform: Mock | None = None,
                 register: Mock | None = None,
                 passages: Mock | None = None,
                 passages_of: Mock | None = None,
                 embed: Mock | None = None,
                 rules: Mock | None = None,
                 classify: Mock | None = None,
                 repository_of: Mock | None = None,
                 similarity_floor: float = DONT_CARE_SIMILARITY_FLOOR) -> MCPServer:
    """One deployment's read tier, reaching nothing - each port answered by
    the stand-in a case gives for it, and by one told nothing where it gives
    none."""
    return build_server(
        as_handed(ReadMcpEndpoint)(read_mcp_host="127.0.0.1",
                                   read_mcp_port=8090),
        as_handed(EvidenceWindows)(log_initial_lookback_minutes=5,
                                   log_initial_lookahead_minutes=5,
                                   log_max_window_minutes=60,
                                   metrics_window_minutes=120),
        logs if logs is not None else create_autospec(LogSource, instance=True),
        metrics if metrics is not None else create_autospec(MetricsSource, instance=True),
        platform if platform is not None else create_autospec(DeploymentPlatformReads,
                                                              instance=True),
        code if code is not None else _a_code_host(),
        register if register is not None else create_autospec(ServiceRegister,
                                                              instance=True),
        repository_of if repository_of is not None else create_autospec(
            RepositoryOf, instance=True, return_value=a_repository(source_paths=("src",))
        ),
        mode,
        as_handed(IndexSettings)(repository_index_collection=DONT_CARE_COLLECTION,
                                 repository_index_embedding_model=DONT_CARE_EMBEDDING_MODEL,
                                 repository_index_max_lines=DONT_CARE_MAX_LINES,
                                 repository_index_chunk_overlap=DONT_CARE_OVERLAP,
                                 repository_index_similarity_floor=similarity_floor),
        passages_of if passages_of is not None else _passages_searched_in(
            passages if passages is not None else create_autospec(VectorSearch, instance=True)
        ),
        embed if embed is not None else create_autospec(Embedder, instance=True),
        rules if rules is not None else create_autospec(AlertingPlatform, instance=True),
        classify if classify is not None else create_autospec(SeriesClassifier, instance=True),
        create_autospec(Connections, instance=True),
        told={}
    )


def _a_read_tier_searching(mode: CodeSearch) -> CodeSearch:
    return mode


def _passages_searched_in(passages: Mock) -> Mock:
    """Where every repository's passages are searched, for a case that is not
    about whose they are."""
    passages_of: Mock = create_autospec(PassagesOf, instance=True, return_value=passages)

    return passages_of


def _failing(port: object, failure: Exception, at: str | None = None) -> Mock:
    """`port`, raising `failure` when it is called - or, where `at` names one
    of its methods, when that is asked of it."""
    failing: Mock = create_autospec(port, instance=True)
    (failing if at is None else getattr(failing, at)).side_effect = failure

    return failing


def _an_embedder() -> Mock:
    """An embedder answering any one description with `DONT_CARE_VECTOR`."""
    embed: Mock = create_autospec(Embedder, instance=True)
    embed.question.return_value = DONT_CARE_VECTOR

    return embed


def _it_failed_in_its_words_alone(foreseen: type[Exception],
                                  words: str) -> Assertion[CallToolResult]:
    """An error ending in `words` - the port's, which `foreseen` says itself or
    after its own - and said without `foreseen` named as its type."""
    def assertion(result: CallToolResult) -> bool:
        said = " ".join(block.text for block in result.content
                        if isinstance(block, TextContent))

        if not result.is_error or not said.endswith(words) or f"{foreseen.__name__}:" in said:
            raise AssertionError(
                f"Expected an error said in the words of the {foreseen.__name__} "
                f"raised, ending [{words}], and it answered is_error=[{result.is_error}] "
                f"saying [{said}]."
            )

        return True

    return assertion


def _it_was_refused_saying(words: str) -> Assertion[CallToolResult]:
    """That the call answered as a failure, with `words` in what it said."""
    def assertion(result: CallToolResult) -> bool:
        said = "\n".join(block.text for block in result.content
                         if isinstance(block, TextContent))

        if not result.is_error or words not in said:
            raise AssertionError(
                f"Expected a refusal saying [{words}], and it answered "
                f"is_error=[{result.is_error}] saying [{said}]."
            )

        return True

    return assertion


def _the_tools_include(expected: str) -> Assertion[list[str]]:
    def assertion(offered: list[str]) -> bool:
        if expected not in offered:
            raise AssertionError(
                f"Expected [{expected}] to be offered, and this deployment "
                f"offers {sorted(offered)}."
            )

        return True

    return assertion


def _the_tools_exclude(unwanted: str) -> Assertion[list[str]]:
    def assertion(offered: list[str]) -> bool:
        if unwanted in offered:
            raise AssertionError(
                f"Expected [{unwanted}] not to be offered where there is no "
                f"index, and this deployment offers {sorted(offered)} - a tool "
                f"that is offered will be called, and one backed by no index "
                f"answers nothing for every description."
            )

        return True

    return assertion


# What the shapes of the contract's present number come to (`_the_shapes_of`). Pinned
# beside it, so that a shape changed without the number is noticed here and not by a
# worker of another release reading it wrong.
THE_SHAPES_OF = {8: "909445d24def8d16"}


@pytest.mark.unit
def test_the_shapes_of_the_tier_s_tools_are_those_of_the_contract_it_says_it_speaks() -> None:
    Scenario() \
        .when(lambda: _the_shapes_of(_a_read_tier(CodeSearch.BOTH))) \
        .then(_they_are_those_of_contract(READ_TIER_CONTRACT))


def _the_shapes_of(server: MCPServer) -> str:
    """Every tool the tier serves with what it takes and what it answers, as one digest.
    Less the words around them, which are for a model and a reader to go by."""
    shapes = {tool.name: [_less_its_words(tool.input_schema), _less_its_words(tool.output_schema)]
              for tool in asyncio.run(server.list_tools())}

    return hashlib.sha256(json.dumps(shapes, sort_keys=True).encode()).hexdigest()[:16]


def _less_its_words(schema: Any) -> Any:
    """A JSON schema without its titles and descriptions. A property that happens to be
    named so is a shape of its own, and stays."""
    if isinstance(schema, dict):
        return {key: _less_its_words(value) for key, value in schema.items()
                if not (key in ("title", "description") and isinstance(value, str))}

    return [_less_its_words(each) for each in schema] if isinstance(schema, list) else schema


def _they_are_those_of_contract(contract: int) -> Assertion[str]:
    def assertion(shapes: str) -> bool:
        if THE_SHAPES_OF.get(contract) != shapes:
            raise AssertionError(
                f"Expected the shapes [{THE_SHAPES_OF.get(contract)}] of contract [{contract}], "
                f"got [{shapes}]: raise the contract's number, and pin these beside it."
            )

        return True

    return assertion

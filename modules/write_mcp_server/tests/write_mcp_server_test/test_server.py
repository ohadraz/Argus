"""Which of the write tier's tools are changes, which are marked, what each
takes, and what its reads answer.

The one thing about the assembled server its own tools' suites cannot see: a
tool not registered as a change changes the world for any walk at all, a stale
one included, and nothing about the tool itself would say so. And the same of a
platform write not registered as marked: it is made for a call naming no action,
and lands on the platform as nobody's.

Its plans are reads. Each works a change out before it is made and changes
nothing, so it is asked holding no run - the walk plans before it claims - and
what is asserted is that each answers the plan its port or module worked out,
over the wire. The writes then take the plan back whole and nothing they could
work out again: the plan is what the claim recorded, and a write that
re-derived it would compare the estate with something nobody wrote down.

Every change to the deployment platform that leaves something to put back is
the port's intent, and the tool's whole part in it is what crosses the wire:
the plan or the record handed over as it came, under the mark of the action the
call names, and the port's answer handed back as itself. How the platform is
asked is the adapter's, and pinned in its own suite.

And the provider's history, and the one question asked of it about one flag,
which are registration and nothing else - so what is asserted is that each is
answered by the port it was handed, from the moment it was asked about, and
that "nobody can say" crosses the wire as itself.

And the reads a resumed walk asks before it watches a change an earlier worker
made: whether each kind's change was made, and whether it is still as Argus
left it. Reads, so a walk asks them holding no run; each is handed the change
the row recorded and nothing it could work out again, and those whose change
carries a claim's mark are asked of the port under the claim the call's `_meta`
names - the claim is the whole of whose a mark is, so a call naming none is
answered without asking.

And which repository a fix is written to: a caller names the service its incident
is on, and the repository that holds it is this tier's to look up.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
from collections.abc import Callable, Generator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from typing import Any, Final
from unittest.mock import Mock, create_autospec

import pytest
from argus_testkit import Assertion, Scenario, all_of, as_handed, attempting, the_answer_was
from cache_store import CacheStore
from code_host import BranchNotWritten, CodeHostWrites, PullRequestNotOpened
from core import Fence, to_iso
from core.stored import NOT_RECORDED
from deployment_platform import DeploymentPlatformWrites, ToldByItsMark, ToldByTheAccount
from evidence_contract import FlagChange
from fix_contract import OpenedPullRequest
from flag_provider import FlagProviderUnavailable, FlagProviderWrites
from mcp.client import Client
from mcp.types import CallToolResult, RequestParamsMeta, TextContent
from mcp_transport import ACTION_META_KEY, FENCE_META_KEY, REFUSAL_KEY, WriteMcpEndpoint
from mitigation_contract import (
    WRITE_TIER_CONTRACT,
    AcceleratorPinRestored,
    AcceleratorPinUndo,
    AutoscalerUndo,
    AutoscalingRestored,
    CapacityRestored,
    ChangeFound,
    ChangeRefusal,
    ChangeRefusalKind,
    ChangeRefused,
    DeploymentRef,
    DeploymentRestored,
    DeploymentRollbackUndo,
    FlagState,
    FlagUndo,
    Made,
    NotMade,
    OnAService,
    OnAServicesCard,
    Planned,
    ReplicaUndo,
    a_change_made_since,
)
from pydantic import BaseModel, TypeAdapter
from target_repository import (
    PYTEST_COLLECTS,
    NoRepositoryDeclared,
    RepositoryOf,
    SuiteNaming,
    TargetRepository,
)
from write_mcp_server.changing import refuse_a_table_not_served
from write_mcp_server.fencing import FencedMCPServer, HoldForAChange
from write_mcp_server.server import build_server

from write_mcp_server_test.framework.marks import ANOTHER_CLAIM, marked_are

# How the SDK's client is told to open a session by the `initialize` handshake,
# as the tier's own client opens one - its default speaks to a server in the
# same process without one.
LEGACY_HANDSHAKE: Final = "legacy"
# A call's `_meta` as the SDK types it, built from the map a case writes, as the
# transport builds it: validated rather than cast.
_AS_REQUEST_META: Final = TypeAdapter(RequestParamsMeta)

# Every tool that changes something outside the tier: the seven mitigations,
# the four restores that put them back, and the branch and pull request a fix
# is proposed on.
EVERY_CHANGE = {
    "set_feature_flag", "restart_service", "roll_back_deployment", "restore_deployment",
    "scale_out", "restore_replica_count", "pin_autoscaler", "discard_cache_entries",
    "restore_autoscaler_floor", "pin_to_accelerator", "restore_accelerator_pin",
    "commit_to_new_branch", "open_pull_request"
}

# Every change that writes to the deployment platform an object that can carry
# Argus's mark: the four actions and the four restores that put them back. Not
# the restart, whose write is the platform's own action and has nowhere to put
# one; and not the flag, the cache, the branch or the pull request, which are
# not the platform's.
EVERY_MARKED = {
    "roll_back_deployment", "restore_deployment", "scale_out", "restore_replica_count",
    "pin_autoscaler", "restore_autoscaler_floor", "pin_to_accelerator",
    "restore_accelerator_pin"
}

# The service a fix is for, and another, each held in a repository of its own.
SOME_FIXED_SERVICE = "payments"
TWO_SERVICES = {SOME_FIXED_SERVICE: "some-owner/payments", "checkout": "some-owner/checkout"}

THE_HISTORY = "get_recent_flag_changes"
WHETHER_ANYBODY_ELSE_CHANGED_IT = "was_flag_changed_by_others_since"
PLAN_ROLLBACK = "plan_rollback"
PLAN_SCALE_OUT = "plan_scale_out"
PLAN_AUTOSCALER_PIN = "plan_autoscaler_pin"
PLAN_ACCELERATOR_PIN = "plan_accelerator_pin"
PLAN_FLAG = "plan_flag"
# One plan for every write that leaves something to put back.
EVERY_PLAN = {PLAN_ROLLBACK, PLAN_SCALE_OUT, PLAN_AUTOSCALER_PIN, PLAN_ACCELERATOR_PIN,
              PLAN_FLAG}
# One check for every write that leaves something to put back: whether its
# change is still as Argus left it.
FLAG_STILL_ARGUS_S = "flag_still_argus_s"
ROLLBACK_STILL_ARGUS_S = "rollback_still_argus_s"
SCALE_OUT_STILL_ARGUS_S = "scale_out_still_argus_s"
AUTOSCALER_PIN_STILL_ARGUS_S = "autoscaler_pin_still_argus_s"
ACCELERATOR_PIN_STILL_ARGUS_S = "accelerator_pin_still_argus_s"
EVERY_STILL_ARGUS_S = {FLAG_STILL_ARGUS_S, ROLLBACK_STILL_ARGUS_S, SCALE_OUT_STILL_ARGUS_S,
                       AUTOSCALER_PIN_STILL_ARGUS_S, ACCELERATOR_PIN_STILL_ARGUS_S}
# And one read for each of the same five: whether a claim's change was made.
WHETHER_FLAG_WAS_MADE = "whether_flag_was_made"
WHETHER_ROLLBACK_WAS_MADE = "whether_rollback_was_made"
WHETHER_SCALE_OUT_WAS_MADE = "whether_scale_out_was_made"
WHETHER_AUTOSCALER_PIN_WAS_MADE = "whether_autoscaler_pin_was_made"
WHETHER_ACCELERATOR_PIN_WAS_MADE = "whether_accelerator_pin_was_made"
EVERY_WHETHER_IT_WAS_MADE = {WHETHER_FLAG_WAS_MADE, WHETHER_ROLLBACK_WAS_MADE,
                             WHETHER_SCALE_OUT_WAS_MADE, WHETHER_AUTOSCALER_PIN_WAS_MADE,
                             WHETHER_ACCELERATOR_PIN_WAS_MADE}

# The reads, which a stale walk gets nothing wrong by asking.
EVERY_READ = {THE_HISTORY, WHETHER_ANYBODY_ELSE_CHANGED_IT, *EVERY_PLAN,
              *EVERY_STILL_ARGUS_S, *EVERY_WHETHER_IT_WAS_MADE}

# What each plan is asked with - only what the caller holds and the tier cannot
# work out - and what its write is then asked with: the plan back, whole, and
# for the flag the state asked for.
EVERY_PLANNED_TOOL_AND_WHAT_IT_TAKES = [
    pytest.param(PLAN_ROLLBACK, {"application"}, id="plan_rollback"),
    pytest.param(PLAN_SCALE_OUT, {"application"}, id="plan_scale_out"),
    pytest.param(PLAN_AUTOSCALER_PIN, {"application"}, id="plan_autoscaler_pin"),
    pytest.param(PLAN_ACCELERATOR_PIN, {"application", "accelerator"},
                 id="plan_accelerator_pin"),
    pytest.param(PLAN_FLAG, {"service", "flag", "enabled"}, id="plan_flag"),
    pytest.param("roll_back_deployment", {"planned"}, id="roll_back_deployment"),
    pytest.param("scale_out", {"planned"}, id="scale_out"),
    pytest.param("pin_autoscaler", {"planned"}, id="pin_autoscaler"),
    pytest.param("pin_to_accelerator", {"planned"}, id="pin_to_accelerator"),
    pytest.param("set_feature_flag", {"planned", "enabled"}, id="set_feature_flag")
]

# What the platform's port is asked behind each tool of a change to it: the
# member that is the kind of change, and the question. Written out rather than
# read off the table the tools are registered from, so that a kind served by
# another's member, or a tool by another's question, is one these cases find.
THE_PORT_S_QUESTION_BEHIND: Final = {
    PLAN_ROLLBACK: ("rollbacks", "plan"),
    "roll_back_deployment": ("rollbacks", "make"),
    WHETHER_ROLLBACK_WAS_MADE: ("rollbacks", "was_made"),
    ROLLBACK_STILL_ARGUS_S: ("rollbacks", "still_argus_s"),
    "restore_deployment": ("rollbacks", "put_back"),
    PLAN_SCALE_OUT: ("scale_outs", "plan"),
    "scale_out": ("scale_outs", "make"),
    WHETHER_SCALE_OUT_WAS_MADE: ("scale_outs", "was_made"),
    SCALE_OUT_STILL_ARGUS_S: ("scale_outs", "still_argus_s"),
    "restore_replica_count": ("scale_outs", "put_back"),
    PLAN_AUTOSCALER_PIN: ("autoscaler_pins", "plan"),
    "pin_autoscaler": ("autoscaler_pins", "make"),
    WHETHER_AUTOSCALER_PIN_WAS_MADE: ("autoscaler_pins", "was_made"),
    AUTOSCALER_PIN_STILL_ARGUS_S: ("autoscaler_pins", "still_argus_s"),
    "restore_autoscaler_floor": ("autoscaler_pins", "put_back"),
    PLAN_ACCELERATOR_PIN: ("accelerator_pins", "plan"),
    "pin_to_accelerator": ("accelerator_pins", "make"),
    WHETHER_ACCELERATOR_PIN_WAS_MADE: ("accelerator_pins", "was_made"),
    ACCELERATOR_PIN_STILL_ARGUS_S: ("accelerator_pins", "still_argus_s"),
    "restore_accelerator_pin": ("accelerator_pins", "put_back")
}

# Every write the platform's port has, as a stand-in for it records one asked:
# the one behind each marked change, and the restart. A plan, and every read,
# asks none of them.
EVERY_PLATFORM_WRITE = {".".join(THE_PORT_S_QUESTION_BEHIND[tool]) for tool in EVERY_MARKED} | {
    "restart"
}

SOME_SERVICE = "monthly-spend"
SOME_CACHE_KEYS = ("io-shop:summary:shopper-7", "io-shop:summary:shopper-2")
SOME_FLAG = "monthly-spend-feature"
SOME_MOMENT = datetime(2026, 9, 4, 22, 15, tzinfo=UTC)
# Who the provider says made a change to a flag: somebody, and Argus.
SOME_FLAG_ACTOR = "admin"
SOME_ARGUS_FLAG_ACTOR = "argus"
SOME_CHANGE = FlagChange(
    flag=SOME_FLAG,
    enabled=False,
    occurred_at=SOME_MOMENT,
    actor=SOME_FLAG_ACTOR,
    made_by_argus=False
)
# What the provider says when it cannot give its history: whatever it says, the
# read answers an error.
DONT_CARE_PROVIDER_WORDS = "the provider did not answer"
# When the provider dated its answer to Argus's flip of `SOME_FLAG`, by its own
# clock - after `SOME_MOMENT`, the plan's read, which the flip's history is read
# from.
THE_MOMENT_THE_FLIP_WAS_ANSWERED = SOME_MOMENT + timedelta(seconds=2)
# Argus's flip of `SOME_FLAG`, as the row records it - what puts it back - and as
# the provider's history records it.
ARGUS_S_FLIP = FlagUndo(flag=SOME_FLAG, service=SOME_SERVICE, was_enabled=True,
                        written_at=THE_MOMENT_THE_FLIP_WAS_ANSWERED)
ARGUS_S_FLIP_IN_THE_HISTORY = FlagChange(
    flag=SOME_FLAG,
    enabled=not ARGUS_S_FLIP.was_enabled,
    occurred_at=THE_MOMENT_THE_FLIP_WAS_ANSWERED,
    actor=SOME_ARGUS_FLAG_ACTOR,
    made_by_argus=True
)

SOME_FENCE = Fence(run_id="6f1c1d2e-0000-4000-8000-000000000001", epoch=3)
SOME_ACTION_ID = "6f1c1d2e-0000-4000-8000-0000000000a1"
SOME_OTHER_SERVICE = "io-shop"
SOME_CARD = "Tesla-V100-SXM2-16GB"

# The platform's own clock when a plan reads it - a plan's `since` - and a
# moment after it, when the platform says a change was made.
SOME_PLATFORM_TIME = datetime(2026, 10, 7, 9, 0, tzinfo=UTC)
AFTER_THE_PLAN = SOME_PLATFORM_TIME + timedelta(minutes=1)

# The history entry a rollback was on, and the one it returns to.
THE_ENTRY_IT_WAS_ON = 41
THE_ENTRY_ROLLED_BACK_TO = THE_ENTRY_IT_WAS_ON - 1
THE_REVISION_IT_WAS_ON = "0f1e2d3"
THE_REVISION_ROLLED_BACK_TO = "a7b8c9d"

# A deployment's count, and its autoscaler's bounds with room between them.
SOME_COUNT = 3
SOME_FLOOR = 2
SOME_CEILING = 8

# What the platform says it found where it left a change as somebody set it -
# whatever it says, it crosses the wire as itself.
SOME_FINDING = "the deployment runs a revision somebody synced since"

# A fix as Code-Fix proposes it: the branch it is put on, the commit it is cut
# from, the branch it is proposed onto, each file's whole new content, and its
# words.
SOME_FIX_BRANCH = "argus/fix-monthly-spend"
SOME_BASE_COMMIT = "544cef36a8eaf45c5b030c3d5c21473d8176cef3"
SOME_BASE_BRANCH = "main"
SOME_PATCH = {"src/io_shop/spend_summary.py": "def average(account): ...\n"}
SOME_MESSAGE = "Average spend over the items bought this month"
SOME_BODY = "The month's items, not the account's."
SOME_PROPOSAL = OpenedPullRequest(number=7, url="https://code.invalid/pulls/7",
                                  branch=SOME_FIX_BRANCH)


@pytest.mark.unit
def test_every_tool_the_tier_serves_but_its_reads_is_a_change() -> None:
    Scenario() \
        .given(
            a_server := _a_server()
        ) \
        .when(
            lambda: _what_it_serves(a_server)
        ) \
        .then(
            _changes_are(a_server, EVERY_CHANGE, reads=EVERY_READ)
        )


@pytest.mark.unit
def test_every_change_the_table_names_is_served_as_its_row_says() -> None:
    # The lists written out here say what the tier serves, so a kind added to the
    # table and registered nowhere would leave them all true.
    Scenario() \
        .given(a_server := _a_server()) \
        .when(attempting(lambda: refuse_a_table_not_served(a_server))) \
        .then(the_answer_was(None))


@pytest.mark.unit
def test_every_change_that_writes_to_the_platform_is_marked() -> None:
    # The writes a plan precedes stay marked: a plan is handed to them, and the
    # mark is still what says a landed change was this claim's.
    Scenario() \
        .given(
            a_server := _a_server()
        ) \
        .when(
            lambda: a_server.marked
        ) \
        .then(
            marked_are(EVERY_MARKED)
        )


@pytest.mark.unit
@pytest.mark.parametrize(("tool", "takes"), EVERY_PLANNED_TOOL_AND_WHAT_IT_TAKES)
def test_a_plan_takes_what_its_caller_holds_and_its_write_takes_the_plan(
    tool: str, takes: set[str]
) -> None:
    # A plan is asked with what the caller holds and the tier cannot work out;
    # its write is asked with the plan, and with nothing it could work out
    # again - an application beside the plan would be a second statement of the
    # change, free to disagree with the first.
    Scenario() \
        .given(
            a_server := _a_server()
        ) \
        .when(
            lambda: _the_arguments_of(a_server, tool)
        ) \
        .then(
            _the_arguments_are(tool, takes)
        )


@pytest.mark.unit
@pytest.mark.parametrize(
    ("tool", "asked_for", "a_plan", "planned_as"),
    [
        pytest.param(PLAN_ROLLBACK, OnAService(service=SOME_OTHER_SERVICE),
                     lambda: _a_rollback_plan(),
                     Planned[DeploymentRollbackUndo], id="rollback"),
        pytest.param(PLAN_SCALE_OUT, OnAService(service=SOME_OTHER_SERVICE),
                     lambda: _a_plan_of(_a_scale_out()),
                     Planned[ReplicaUndo], id="scale-out"),
        pytest.param(PLAN_AUTOSCALER_PIN, OnAService(service=SOME_OTHER_SERVICE),
                     lambda: _a_plan_of(_an_autoscaler_pin()),
                     Planned[AutoscalerUndo], id="autoscaler-pin"),
        pytest.param(PLAN_ACCELERATOR_PIN,
                     OnAServicesCard(service=SOME_OTHER_SERVICE, accelerator=SOME_CARD),
                     lambda: _a_plan_of(_an_accelerator_pin()),
                     Planned[AcceleratorPinUndo], id="accelerator-pin")
    ]
)
def test_a_platform_plan_is_the_port_s_read_holding_no_run_and_changes_nothing(
    tool: str,
    asked_for: BaseModel,
    a_plan: Callable[[], BaseModel],
    planned_as: type[BaseModel]
) -> None:
    # Asked with no run held - the server's hold refuses to be asked - because
    # the walk plans before it claims. The port is asked with what the call
    # named, as the value its kind is asked for with, and its plan crosses the
    # wire whole, dated as the port dated it; nothing was asked to change.
    a_platform = _a_platform()
    _the_question_behind(tool, a_platform).return_value = a_plan()

    Scenario() \
        .given(
            a_server := _a_server(platform=a_platform)
        ) \
        .when(
            lambda: _the_plan_answered(a_server, tool, planned_as, **asked_for.model_dump())
        ) \
        .then(all_of(
            the_answer_was(a_plan()),
            lambda _: _the_port_was_asked(_the_question_behind(tool, a_platform), (asked_for,)),
            lambda _: _nothing_was_written_to(a_platform)
        ))


@pytest.mark.unit
def test_a_flag_plan_is_read_holding_no_run_dated_by_the_provider_and_changes_nothing() -> None:
    a_provider = _a_provider()
    a_provider.state_of.return_value = FlagState(enabled=True, read_at=SOME_MOMENT)

    Scenario() \
        .given(
            a_server := _a_server(a_provider)
        ) \
        .when(
            lambda: _the_plan_answered(a_server, PLAN_FLAG, Planned[FlagUndo],
                                       service=SOME_SERVICE, flag=SOME_FLAG, enabled=False)
        ) \
        .then(all_of(
            _it_is_dated(SOME_MOMENT),
            lambda _: _the_provider_was_asked(a_provider.state_of, (SOME_SERVICE, SOME_FLAG)),
            lambda _: _the_flag_was_never_set(a_provider)
        ))


@pytest.mark.unit
@pytest.mark.parametrize(
    ("tool", "argument", "handed", "answered", "answered_as"),
    [
        pytest.param("roll_back_deployment", "planned", lambda: _a_rollback_plan(),
                     lambda: _a_rollback(), DeploymentRollbackUndo, id="roll_back_deployment"),
        pytest.param("restore_deployment", "descriptor", lambda: _a_rollback(),
                     lambda: DeploymentRestored(revision_put_back=True,
                                                reconciliation_put_back=True),
                     DeploymentRestored, id="restore_deployment"),
        pytest.param("scale_out", "planned", lambda: _a_plan_of(_a_scale_out()),
                     lambda: _a_scale_out(), ReplicaUndo, id="scale_out"),
        pytest.param("restore_replica_count", "descriptor", lambda: _a_scale_out(),
                     lambda: CapacityRestored(count_put_back=True,
                                              reconciliation_put_back=True),
                     CapacityRestored, id="restore_replica_count"),
        # Stored before either was kept, and put back since: it crosses saying so.
        pytest.param("restore_replica_count", "descriptor",
                     lambda: _a_scale_out().model_copy(update={
                         "deployed_as": NOT_RECORDED, "replicas_asked_for": NOT_RECORDED
                     }),
                     lambda: CapacityRestored(count_put_back=False,
                                              reconciliation_put_back=False),
                     CapacityRestored, id="restore_replica_count-recorded-without-it"),
        pytest.param("pin_autoscaler", "planned", lambda: _a_plan_of(_an_autoscaler_pin()),
                     lambda: _an_autoscaler_pin(), AutoscalerUndo, id="pin_autoscaler"),
        pytest.param("restore_autoscaler_floor", "descriptor", lambda: _an_autoscaler_pin(),
                     lambda: AutoscalingRestored(floor_put_back=True,
                                                 reconciliation_put_back=True),
                     AutoscalingRestored, id="restore_autoscaler_floor"),
        pytest.param("pin_to_accelerator", "planned", lambda: _a_plan_of(_an_accelerator_pin()),
                     lambda: _an_accelerator_pin(), AcceleratorPinUndo, id="pin_to_accelerator"),
        pytest.param("restore_accelerator_pin", "descriptor", lambda: _an_accelerator_pin(),
                     lambda: AcceleratorPinRestored(pin_put_back=True,
                                                    reconciliation_put_back=True),
                     AcceleratorPinRestored, id="restore_accelerator_pin")
    ]
)
def test_a_marked_tool_hands_the_port_what_it_was_handed_under_the_action_its_call_named(
    tool: str,
    argument: str,
    handed: Callable[[], BaseModel],
    answered: Callable[[], BaseModel],
    answered_as: type[BaseModel]
) -> None:
    # The tool's half of the mark: the action id travels in the call's `_meta`,
    # and has to reach the port's write. The plan or the record crosses the wire
    # whole and is what the port acts on - a write that re-derived it would
    # compare the estate with something nobody wrote down - and the port's
    # answer crosses back as itself.
    a_platform = _a_platform()
    _the_question_behind(tool, a_platform).return_value = answered()

    Scenario() \
        .given(
            a_server := _a_server(platform=a_platform, hold=_a_hold_answering_held)
        ) \
        .when(
            lambda: _the_change_answered(a_server, tool, answered_as, _acting_for(SOME_ACTION_ID),
                                         **{argument: handed().model_dump(mode="json")})
        ) \
        .then(all_of(
            the_answer_was(answered()),
            lambda _: _the_port_was_handed(_the_question_behind(tool, a_platform), handed(),
                                           SOME_ACTION_ID)
        ))


@pytest.mark.unit
@pytest.mark.parametrize("enabled", [False, True], ids=["off", "on"])
def test_a_flag_is_set_from_its_plan_to_the_state_asked_for(*, enabled: bool) -> None:
    # The plan and the state cross the wire, and the provider is asked for the
    # flag the plan names in the state the call asked for.
    a_provider = _a_provider_nobody_changed_anything_on()

    Scenario() \
        .given(
            a_server := _a_server(a_provider, hold=_a_hold_answering_held)
        ) \
        .when(
            lambda: _asked(a_server, "set_feature_flag", _acting_for(SOME_ACTION_ID),
                           planned=_a_flag_plan(was_enabled=not enabled).model_dump(mode="json"),
                           enabled=enabled)
        ) \
        .then(
            _the_flag_was_set(a_provider, SOME_FLAG, enabled=enabled)
        )


@pytest.mark.unit
def test_entries_are_discarded_from_the_cache_of_the_service_named() -> None:
    a_store = create_autospec(CacheStore, instance=True)
    a_store.discard.return_value = len(SOME_CACHE_KEYS)

    Scenario() \
        .given(a_server := _a_server(store=a_store, hold=_a_hold_answering_held)) \
        .when(lambda: _asked(a_server, "discard_cache_entries", _acting_for(SOME_ACTION_ID),
                             service=SOME_SERVICE, keys=list(SOME_CACHE_KEYS))) \
        .then(lambda _: _the_store_was_asked_once(a_store, SOME_SERVICE, SOME_CACHE_KEYS))


@pytest.mark.unit
def test_a_fix_is_put_on_its_branch_by_the_code_host_as_the_call_named_it() -> None:
    # Positional on the port, so the order is the whole of which is the branch
    # written and which the commit it is cut from: swapped, a fix would be cut
    # from a branch name read as a commit, onto a ref named for a sha. And in the
    # repository of the service it is for: a tier that took the service and wrote
    # to one repository whatever it said would push one service's fix to another.
    code = create_autospec(CodeHostWrites, instance=True)
    code.commit_to_new_branch.return_value = SOME_FIX_BRANCH

    Scenario() \
        .given(a_server := _a_server(code=code, hold=_a_hold_answering_held,
                                     repository_of=_each_held_in(TWO_SERVICES))) \
        .when(lambda: _asked(a_server, "commit_to_new_branch", _acting_for(SOME_ACTION_ID),
                             branch=SOME_FIX_BRANCH, base_commit=SOME_BASE_COMMIT,
                             files=SOME_PATCH, message=SOME_MESSAGE,
                             service=SOME_FIXED_SERVICE).structured_content) \
        .then(all_of(
            the_answer_was({"result": SOME_FIX_BRANCH}),
            lambda _: _the_code_host_was_asked(
                code.commit_to_new_branch,
                (SOME_FIX_BRANCH, SOME_BASE_COMMIT, SOME_PATCH, SOME_MESSAGE),
                repository=TWO_SERVICES[SOME_FIXED_SERVICE]
            )
        ))


@pytest.mark.unit
def test_a_fix_is_proposed_by_the_code_host_as_the_call_named_it() -> None:
    code = create_autospec(CodeHostWrites, instance=True)
    code.propose.return_value = SOME_PROPOSAL

    Scenario() \
        .given(a_server := _a_server(code=code, hold=_a_hold_answering_held,
                                     repository_of=_each_held_in(TWO_SERVICES))) \
        .when(lambda: OpenedPullRequest.model_validate(
            _asked(a_server, "open_pull_request", _acting_for(SOME_ACTION_ID),
                   head_branch=SOME_FIX_BRANCH, base_branch=SOME_BASE_BRANCH,
                   title=SOME_MESSAGE, body=SOME_BODY,
                   service=SOME_FIXED_SERVICE).structured_content
        )) \
        .then(all_of(
            the_answer_was(SOME_PROPOSAL),
            lambda _: _the_code_host_was_asked(
                code.propose, (SOME_FIX_BRANCH, SOME_BASE_BRANCH, SOME_MESSAGE, SOME_BODY),
                repository=TWO_SERVICES[SOME_FIXED_SERVICE]
            )
        ))


@pytest.mark.unit
@pytest.mark.parametrize(("tool", "arguments"), [
    pytest.param("commit_to_new_branch",
                 {"branch": SOME_FIX_BRANCH, "base_commit": SOME_BASE_COMMIT,
                  "files": SOME_PATCH, "message": SOME_MESSAGE},
                 id="branch"),
    pytest.param("open_pull_request",
                 {"head_branch": SOME_FIX_BRANCH, "base_branch": SOME_BASE_BRANCH,
                  "title": SOME_MESSAGE, "body": SOME_BODY},
                 id="pull-request")
])
def test_a_fix_for_a_service_this_tier_has_no_repository_for_is_written_nowhere(
    tool: str, arguments: dict[str, object]
) -> None:
    # Each tier reads a declaration of its own, so this one may lack what Code-Fix
    # was told. Written to the only repository there is, one service's fix would be
    # on another's.
    where_a_person_corrects_it = "TARGET_REPOSITORIES"
    code = create_autospec(CodeHostWrites, instance=True)

    Scenario() \
        .given(a_server := _a_server(code=code, hold=_a_hold_answering_held,
                                     repository_of=_held_in_none())) \
        .when(lambda: _asked(a_server, tool, _acting_for(SOME_ACTION_ID),
                             service=SOME_FIXED_SERVICE, **arguments)) \
        .then(all_of(
            _it_failed_in_its_words_alone(NoRepositoryDeclared, where_a_person_corrects_it),
            lambda _: _the_code_host_wrote_nothing(code)
        ))


@pytest.mark.unit
def test_the_history_is_the_providers_from_the_moment_asked() -> None:
    a_provider = _a_provider()
    a_provider.changes_since.return_value = [SOME_CHANGE]

    Scenario() \
        .given(a_server := _a_server(a_provider)) \
        .when(lambda: [
            FlagChange.model_validate(each)
            for each in _the_answer_to(a_server, THE_HISTORY, service=SOME_SERVICE,
                                       since=to_iso(SOME_MOMENT))
        ]) \
        .then(all_of(
            the_answer_was([SOME_CHANGE]),
            lambda _: _the_provider_was_asked(a_provider.changes_since,
                                              (SOME_SERVICE, SOME_MOMENT))
        ))


@pytest.mark.unit
def test_a_history_the_provider_could_not_give_is_an_error_rather_than_empty() -> None:
    # "Nothing changed" is a conclusion Mitigation escalates on.
    a_provider = _a_provider()
    a_provider.changes_since.side_effect = FlagProviderUnavailable(DONT_CARE_PROVIDER_WORDS)

    Scenario() \
        .given(a_server := _a_server(a_provider)) \
        .when(lambda: _asked(a_server, THE_HISTORY, None, service=SOME_SERVICE,
                             since=to_iso(SOME_MOMENT)).is_error) \
        .then(the_answer_was(expected=True))


@pytest.mark.unit
@pytest.mark.parametrize("answer", [True, False, None], ids=["yes", "no", "nobody can say"])
def test_whether_anybody_else_changed_a_flag_is_the_providers_answer(
    *, answer: bool | None
) -> None:
    # And here `None` told as `False` is an undo overwriting a person's change.
    a_provider = _a_provider()
    a_provider.others_changed_since.return_value = answer

    Scenario() \
        .given(a_server := _a_server(a_provider)) \
        .when(lambda: _the_answer_to(a_server, WHETHER_ANYBODY_ELSE_CHANGED_IT,
                                     service=SOME_SERVICE, flag=SOME_FLAG,
                                     since=to_iso(SOME_MOMENT))) \
        .then(all_of(
            _it_answered(expected=answer),
            lambda _: _the_provider_was_asked(a_provider.others_changed_since,
                                              (SOME_SERVICE, SOME_FLAG, SOME_MOMENT))
        ))


def _a_provider() -> Mock:
    flags: Mock = create_autospec(FlagProviderWrites, instance=True)

    return flags


def _a_provider_nobody_changed_anything_on() -> Mock:
    """A provider whose history since any plan holds no change to any flag,
    asked either way it can be."""
    flags = _a_provider()
    flags.changes_since.return_value = []
    flags.set.return_value = FlagUndo(flag=SOME_FLAG, service=SOME_SERVICE, was_enabled=True)

    return flags


def _a_platform() -> Mock:
    """The platform's port, answering nothing until a case says what.

    Its four kinds of change are given to it one by one, each a stand-in for the
    member's own type: the port declares them and holds none, so one built from
    the port alone has no such member to ask."""
    platform: Mock = create_autospec(DeploymentPlatformWrites, instance=True)
    platform.rollbacks = create_autospec(ToldByTheAccount, instance=True)
    platform.scale_outs = create_autospec(ToldByItsMark, instance=True)
    platform.autoscaler_pins = create_autospec(ToldByItsMark, instance=True)
    platform.accelerator_pins = create_autospec(ToldByItsMark, instance=True)

    return platform


def _the_question_behind(tool: str, platform: Mock) -> Mock:
    """What `tool` asks of `platform`, as `THE_PORT_S_QUESTION_BEHIND` says."""
    member, question = THE_PORT_S_QUESTION_BEHIND[tool]
    asked: Mock = getattr(getattr(platform, member), question)

    return asked


def _a_flag_plan(*, was_enabled: bool) -> Planned[FlagUndo]:
    return Planned[FlagUndo](
        descriptor=FlagUndo(flag=SOME_FLAG, service=SOME_SERVICE, was_enabled=was_enabled),
        since=SOME_MOMENT
    )


def _a_plan_of[D: BaseModel](descriptor: D) -> Planned[D]:
    """`descriptor` planned at the platform's `SOME_PLATFORM_TIME`."""
    return Planned[D](descriptor=descriptor, since=SOME_PLATFORM_TIME)


def _a_rollback() -> DeploymentRollbackUndo:
    """A rollback from the entry it was on to the one before, that suspended
    reconciliation."""
    return DeploymentRollbackUndo(
        service=SOME_OTHER_SERVICE,
        was_on=DeploymentRef(id=str(THE_ENTRY_IT_WAS_ON), revision=THE_REVISION_IT_WAS_ON),
        rolled_back_to=DeploymentRef(id=str(THE_ENTRY_ROLLED_BACK_TO),
                                     revision=THE_REVISION_ROLLED_BACK_TO),
        was_reconciling_itself=True,
        deployed_as=None
    )


def _a_rollback_plan() -> Planned[DeploymentRollbackUndo]:
    return _a_plan_of(_a_rollback())


def _a_scale_out() -> ReplicaUndo:
    """A scale-out of `SOME_COUNT` to one doubling of it, that suspended sync."""
    return ReplicaUndo(service=SOME_OTHER_SERVICE, was_replicas=SOME_COUNT,
                       replicas_asked_for=2 * SOME_COUNT, was_reconciling_itself=True,
                       deployed_as=None)


def _an_autoscaler_pin() -> AutoscalerUndo:
    """A pin of `SOME_FLOOR` to `SOME_CEILING`, that suspended sync."""
    return AutoscalerUndo(service=SOME_OTHER_SERVICE, was_min_replicas=SOME_FLOOR,
                          min_replicas_asked_for=SOME_CEILING, was_reconciling_itself=True,
                          deployed_as=None)


def _an_accelerator_pin() -> AcceleratorPinUndo:
    """A pin to `SOME_CARD` of pods held to none, that suspended sync."""
    return AcceleratorPinUndo(service=SOME_OTHER_SERVICE, was_pinned_to=None,
                              pinned_to=SOME_CARD, was_reconciling_itself=True,
                              deployed_as=None)


def _a_server(flags: Mock | None = None,
              platform: Mock | None = None,
              hold: HoldForAChange | None = None,
              code: Mock | None = None,
              repository_of: Mock | None = None,
              store: Mock | None = None) -> FencedMCPServer:
    return build_server(
        as_handed(WriteMcpEndpoint)(write_mcp_host="127.0.0.1", write_mcp_port=8199),
        flags if flags is not None else _a_provider(),
        code if code is not None else create_autospec(CodeHostWrites, instance=True),
        repository_of if repository_of is not None else create_autospec(
            RepositoryOf, instance=True, return_value=_a_repository()
        ),
        platform if platform is not None else _a_platform(),
        store if store is not None else create_autospec(CacheStore, instance=True),
        hold if hold is not None else _a_hold_never_asked,
        told={}
    )


def _acting_for(action_id: str) -> dict[str, Any]:
    """The `_meta` of a call a walk makes holding `SOME_FENCE`, for `action_id`."""
    return {FENCE_META_KEY: SOME_FENCE.spoken(), ACTION_META_KEY: action_id}


def _each_held_in(repositories: dict[str, str]) -> Mock:
    """The lookup a root hands this tier, over these services and no other."""
    repository_of: Mock = create_autospec(
        RepositoryOf, instance=True,
        side_effect=lambda service, /: _a_repository(repositories[service])
    )

    return repository_of


def _held_in_none() -> Mock:
    """The lookup of a tier whose declaration holds no service it is asked about."""
    repository_of: Mock = create_autospec(RepositoryOf, instance=True, return_value=None)

    return repository_of


def _the_store_was_asked_once(store: Mock, service: str, keys: tuple[str, ...]) -> bool:
    asked = [each.args for each in store.discard.call_args_list]

    if asked != [(service, keys)]:
        raise AssertionError(f"Expected the store asked once for {keys} of [{service}], and it "
                             f"was asked {asked}.")

    return True


def _the_code_host_wrote_nothing(code: Mock) -> bool:
    if code.method_calls:
        raise AssertionError(f"Expected nothing written, got {code.method_calls}.")

    return True


def _a_repository(name: str = "dont-care/repository") -> TargetRepository:
    """The repository a service is held in, of which a write takes the name alone."""
    return TargetRepository(name=name,
                            deployed_branch="dont-care-branch",
                            source_paths=(),
                            suite_naming=SuiteNaming(PYTEST_COLLECTS))


def _the_code_host_was_asked(asked: Mock,
                             expected: tuple[object, ...],
                             *,
                             repository: str) -> bool:
    made = [(each.args, each.kwargs) for each in asked.call_args_list]

    if made != [(expected, {"repository": repository})]:
        raise AssertionError(
            f"Expected the code host asked once with [{expected}] of [{repository}], and it "
            f"was asked [{made}]."
        )

    return True


@contextmanager
def _a_hold_never_asked(dont_care_fence: Fence) -> Generator[bool]:
    raise AssertionError("Expected the run never asked after for a read, and it was.")


@contextmanager
def _a_hold_answering_held(dont_care_fence: Fence) -> Generator[bool]:
    yield True


def _what_it_serves(server: FencedMCPServer) -> set[str]:
    return {tool.name for tool in asyncio.run(server.list_tools())}


def _the_arguments_of(server: FencedMCPServer, tool: str) -> set[str] | None:
    """The arguments `tool` declares to a caller, or `None` where it is not
    served at all."""
    declared = {each.name: each for each in asyncio.run(server.list_tools())}

    if tool not in declared:
        return None

    return set(declared[tool].input_schema.get("properties", {}))


def _asked(server: FencedMCPServer,
           tool: str,
           meta: dict[str, Any] | None,
           **arguments: object) -> CallToolResult:
    """One call over a real MCP session held in memory, opened by the handshake
    the tier's own client opens one with, carrying `meta` - none, for a read."""
    async def over_a_session() -> CallToolResult:
        async with Client(server, mode=LEGACY_HANDSHAKE) as session:
            return await session.call_tool(
                tool, dict(arguments),
                meta=_AS_REQUEST_META.validate_python(meta) if meta is not None else None
            )

    return asyncio.run(over_a_session())


def _the_answer_to(server: FencedMCPServer, tool: str, **arguments: object) -> Any:
    """What the tool answered, as the transport reads a structured answer."""
    return _the_answer_in(tool, _asked(server, tool, None, **arguments))


def _the_answer_in(tool: str, result: CallToolResult) -> Any:
    if result.is_error or result.structured_content is None:
        raise AssertionError(f"Expected [{tool}] to answer, and it said [{result.content}].")

    return result.structured_content.get("result", result.structured_content)


def _the_plan_answered[P: BaseModel](server: FencedMCPServer,
                                     tool: str,
                                     planned_as: type[P],
                                     **arguments: object) -> P:
    """What a plan answered, read as the plan of the kind its action makes -
    which refuses a plan of any other kind."""
    return TypeAdapter(planned_as).validate_python(_the_answer_to(server, tool, **arguments))


def _the_change_answered[A: BaseModel](server: FencedMCPServer,
                                       tool: str,
                                       answered_as: type[A],
                                       meta: dict[str, Any],
                                       **arguments: object) -> A:
    """What a change answered over the wire, carrying `meta`, read as the kind
    it answers with."""
    return answered_as.model_validate(_the_answer_in(tool, _asked(server, tool, meta,
                                                                  **arguments)))


def _the_words_of(result: CallToolResult) -> str:
    return " ".join(block.text for block in result.content if isinstance(block, TextContent))


def _refused_as_changed_since(result: CallToolResult) -> bool:
    """Whether the result is a refusal of the changed-since kind, read off the
    refusal it carries beside its words."""
    carried = (result.structured_content or {}).get(REFUSAL_KEY)
    refusal = ChangeRefusal.model_validate(carried) if carried is not None else None

    return (result.is_error and refusal is not None
            and refusal.kind is ChangeRefusalKind.CHANGED_SINCE)


def _it_is_dated(expected: datetime) -> Assertion[Any]:
    def assertion(planned: Any) -> bool:
        if planned.since != expected:
            raise AssertionError(
                f"Expected the plan dated [{expected}], the clock of the port it was read "
                f"through, got [{planned.since}]."
            )

        return True

    return assertion


def _nothing_was_written_to(platform: Mock) -> bool:
    written = [
        (name, call_args) for name, call_args, _ in platform.method_calls
        if name in EVERY_PLATFORM_WRITE
    ]

    if written:
        raise AssertionError(
            f"Expected nothing written to the platform, and it was asked [{written}]."
        )

    return True


def _the_port_was_asked(question: Mock, expected: tuple[object, ...]) -> bool:
    """Read off `call_args` for the reason `_the_provider_was_asked` gives."""
    asked = [call.args for call in question.call_args_list]

    if asked != [expected]:
        raise AssertionError(f"Expected the port asked once with [{expected}], got [{asked}].")

    return True


def _the_port_was_handed(write: Mock, expected: BaseModel, action_id: str) -> bool:
    """`write` was asked once, with `expected` as it was sent and a mark naming
    `action_id` - the moment the mark carries being the tier's own clock's,
    which no test can name."""
    asked = [call.args for call in write.call_args_list]
    handed = [(args[0], getattr(args[-1], "action_id", None)) for args in asked]

    if handed != [(expected, action_id)]:
        raise AssertionError(
            f"Expected the port asked once with [{expected!r}] under the action "
            f"[{action_id}], and it was asked [{asked}]."
        )

    return True


def _the_flag_was_never_set(flags: Mock) -> bool:
    written = [(call.args, call.kwargs) for call in flags.set.call_args_list]

    if written:
        raise AssertionError(f"Expected no flag set, and the provider was asked [{written}].")

    return True


def _the_flag_was_set(flags: Mock, flag: str, *, enabled: bool) -> Assertion[CallToolResult]:
    def assertion(result: CallToolResult) -> bool:
        asked = [(call.args, call.kwargs) for call in flags.set.call_args_list]

        if asked != [((SOME_SERVICE, flag), {"enabled": enabled})]:
            raise AssertionError(
                f"Expected the provider asked once to set [{SOME_SERVICE}]'s [{flag}] to "
                f"[{enabled}], and it was asked [{asked}] (the call answered "
                f"[{result.content}])."
            )

        return True

    return assertion


def _it_answered(*, expected: bool | None) -> Assertion[Any]:
    """`is` rather than `==`: `None` and `False` are the whole distinction here."""
    def assertion(answered: Any) -> bool:
        if answered is not expected:
            raise AssertionError(f"Expected the answer [{expected}], got [{answered}].")

        return True

    return assertion


def _the_provider_was_asked(question: Mock, expected: tuple[object, ...]) -> bool:
    """Read off `call_args` rather than through `assert_called_with`, which does
    not survive a spec built from a `Protocol`: `self` is left on the signature."""
    asked = [call.args for call in question.call_args_list]

    if asked != [expected]:
        raise AssertionError(f"Expected the provider asked once with [{expected}], got [{asked}].")

    return True


def _the_arguments_are(tool: str, expected: set[str]) -> Assertion[set[str] | None]:
    def assertion(declared: set[str] | None) -> bool:
        if declared is None:
            raise AssertionError(
                f"Expected [{tool}] served taking [{sorted(expected)}], and it is not served."
            )

        if declared != expected:
            raise AssertionError(
                f"Expected [{tool}] to take [{sorted(expected)}], and it takes "
                f"[{sorted(declared)}]."
            )

        return True

    return assertion


def _changes_are(server: FencedMCPServer,
                 expected: set[str],
                 reads: set[str]) -> Assertion[set[str]]:
    def assertion(served: set[str]) -> bool:
        if set(server.changes) != expected or served - set(server.changes) != reads:
            raise AssertionError(
                f"Expected [{sorted(expected)}] registered as changes and only "
                f"[{sorted(reads)}] served as reads; the changes were "
                f"[{sorted(server.changes)}] and the rest "
                f"[{sorted(served - set(server.changes))}]."
            )

        return True

    return assertion


# Every platform kind's check, the change it is handed, and whether the port
# is asked it under the call's claim - every kind but the rollback, whose
# check is against the account Argus signs in as, which is the adapter's.
EVERY_PLATFORM_CHECK = [
    pytest.param(ROLLBACK_STILL_ARGUS_S, lambda: _a_rollback(), False, id="rollback"),
    pytest.param(SCALE_OUT_STILL_ARGUS_S, lambda: _a_scale_out(), True, id="scale-out"),
    pytest.param(AUTOSCALER_PIN_STILL_ARGUS_S, lambda: _an_autoscaler_pin(), True,
                 id="autoscaler-pin"),
    pytest.param(ACCELERATOR_PIN_STILL_ARGUS_S, lambda: _an_accelerator_pin(), True,
                 id="accelerator-pin")
]

# The three of those whose check is asked under a claim.
EVERY_MARKED_CHECK = [each for each in EVERY_PLATFORM_CHECK if each.values[2]]


@pytest.mark.unit
@pytest.mark.parametrize(
    ("tool", "takes"),
    [
        pytest.param(FLAG_STILL_ARGUS_S, {"planned", "descriptor"}, id="flag"),
        pytest.param(ROLLBACK_STILL_ARGUS_S, {"descriptor"}, id="rollback"),
        pytest.param(SCALE_OUT_STILL_ARGUS_S, {"descriptor"}, id="scale-out"),
        pytest.param(AUTOSCALER_PIN_STILL_ARGUS_S, {"descriptor"}, id="autoscaler-pin"),
        pytest.param(ACCELERATOR_PIN_STILL_ARGUS_S, {"descriptor"}, id="accelerator-pin")
    ]
)
def test_a_check_on_a_change_takes_what_the_row_recorded_and_nothing_else(
    tool: str, takes: set[str]
) -> None:
    # The change the row recorded - and, for a flag, the plan the claim carries,
    # whose read the provider's history is asked from, as the write asks it. Not
    # the claim: that travels in `_meta`, which a model is never offered as an
    # argument - and never anything the check could work out from the estate.
    Scenario() \
        .given(
            a_server := _a_server()
        ) \
        .when(
            lambda: _the_arguments_of(a_server, tool)
        ) \
        .then(
            _the_arguments_are(tool, takes)
        )


@pytest.mark.unit
@pytest.mark.parametrize(("tool", "a_change_argus_made", "under_the_claim"),
                         EVERY_PLATFORM_CHECK)
@pytest.mark.parametrize(
    "found",
    [
        pytest.param(ChangeFound(still_argus_s=True), id="still-argus-s"),
        pytest.param(ChangeFound(still_argus_s=False, found=SOME_FINDING), id="changed-since"),
        pytest.param(ChangeFound(still_argus_s=None, found=SOME_FINDING), id="nobody-can-say")
    ]
)
def test_a_check_on_a_platform_change_is_the_port_s_holding_no_run_and_writing_nothing(
    tool: str,
    a_change_argus_made: Callable[[], BaseModel],
    found: ChangeFound,
    *, under_the_claim: bool
) -> None:
    # Asked with no run held - the server's hold refuses to be asked - because
    # a read gets nothing wrong for a stale walk. The port is handed the change
    # the row recorded, under the call's claim where its check reads a mark, and
    # what it found crosses the wire as itself: `None` never becoming `False`.
    a_platform = _a_platform()
    _the_question_behind(tool, a_platform).return_value = found
    a_change = a_change_argus_made()

    Scenario() \
        .given(
            a_server := _a_server(platform=a_platform)
        ) \
        .when(
            lambda: _what_it_found(a_server, tool, _acting_for(SOME_ACTION_ID),
                                   descriptor=a_change.model_dump(mode="json"))
        ) \
        .then(all_of(
            the_answer_was(found),
            lambda _: _the_port_was_asked(
                _the_question_behind(tool, a_platform),
                (a_change, SOME_ACTION_ID) if under_the_claim else (a_change,)
            ),
            lambda _: _nothing_was_written_to(a_platform)
        ))


@pytest.mark.unit
def test_a_flag_as_argus_left_it_is_found_so_from_the_plans_read() -> None:
    # The provider's history, from the plan's read - the write's own - with
    # Argus's flip in it, and nobody else's. The plan crosses the wire beside
    # the change.
    a_provider = _a_provider()
    a_provider.changes_since.return_value = [ARGUS_S_FLIP_IN_THE_HISTORY]

    Scenario() \
        .given(
            a_server := _a_server(a_provider)
        ) \
        .when(
            lambda: _what_it_found(
                a_server, FLAG_STILL_ARGUS_S, None,
                planned=_a_flag_plan(was_enabled=ARGUS_S_FLIP.was_enabled).model_dump(
                    mode="json"),
                descriptor=ARGUS_S_FLIP.model_dump(mode="json")
            )
        ) \
        .then(all_of(
            _it_found_it_still_argus_s(expected=True),
            lambda _: _the_provider_was_asked(a_provider.changes_since,
                                              (SOME_SERVICE, SOME_MOMENT)),
            lambda _: _the_flag_was_never_set(a_provider)
        ))


@pytest.mark.unit
@pytest.mark.parametrize(("tool", "a_change_argus_made", "dont_care_under_the_claim"),
                         EVERY_MARKED_CHECK)
@pytest.mark.parametrize("claim", [SOME_ACTION_ID, ANOTHER_CLAIM],
                         ids=["the-claim-that-marked-it", "another-claim"])
def test_a_check_on_a_marked_change_asks_the_port_under_the_claim_its_call_names(
    tool: str,
    a_change_argus_made: Callable[[], BaseModel],
    claim: str,
    *, dont_care_under_the_claim: bool
) -> None:
    # The claim travels in `_meta`, as a marked write's does, and reaches the
    # port as it was named: whose mark the change carries is the port's to
    # compare with it.
    a_platform = _a_platform()
    _the_question_behind(tool, a_platform).return_value = ChangeFound(still_argus_s=True)
    a_change = a_change_argus_made()

    Scenario() \
        .given(
            a_server := _a_server(platform=a_platform)
        ) \
        .when(
            lambda: _what_it_found(a_server, tool, _acting_for(claim),
                                   descriptor=a_change.model_dump(mode="json"))
        ) \
        .then(
            lambda _: _the_port_was_asked(_the_question_behind(tool, a_platform),
                                          (a_change, claim))
        )


@pytest.mark.unit
@pytest.mark.parametrize(("tool", "a_change_argus_made", "dont_care_under_the_claim"),
                         EVERY_MARKED_CHECK)
def test_a_check_on_a_marked_change_naming_no_claim_is_nobody_can_say_without_asking(
    tool: str,
    a_change_argus_made: Callable[[], BaseModel],
    *, dont_care_under_the_claim: bool
) -> None:
    # The claim is the whole of whose a mark is, so a call naming none has
    # nothing to put to the platform: nobody can say, saying the `_meta` key it
    # found no claim under, and never `False` - a question nobody could ask is
    # no evidence anybody acted.
    a_platform = _a_platform()

    Scenario() \
        .given(
            a_server := _a_server(platform=a_platform)
        ) \
        .when(
            lambda: _what_it_found(a_server, tool, None,
                                   descriptor=a_change_argus_made().model_dump(mode="json"))
        ) \
        .then(all_of(
            _it_found_it_still_argus_s(expected=None),
            _what_was_found_says(ACTION_META_KEY),
            lambda _: _the_platform_was_never_asked(a_platform)
        ))


@pytest.mark.unit
@pytest.mark.parametrize(
    ("tool", "arguments", "the_change"),
    [
        pytest.param(WHETHER_ROLLBACK_WAS_MADE, lambda: {"planned": _a_rollback_plan()},
                     f"the rollback of [{SOME_OTHER_SERVICE}]", id="rollback-made"),
        pytest.param(WHETHER_SCALE_OUT_WAS_MADE, lambda: {"planned": _a_plan_of(_a_scale_out())},
                     f"the scale-out of [{SOME_OTHER_SERVICE}]", id="scale-out-made"),
        pytest.param(WHETHER_AUTOSCALER_PIN_WAS_MADE,
                     lambda: {"planned": _a_plan_of(_an_autoscaler_pin())},
                     f"the pin of [{SOME_OTHER_SERVICE}]'s autoscaler", id="autoscaler-pin-made"),
        pytest.param(WHETHER_ACCELERATOR_PIN_WAS_MADE,
                     lambda: {"planned": _a_plan_of(_an_accelerator_pin())},
                     f"the pin of [{SOME_OTHER_SERVICE}] to a card", id="accelerator-pin-made"),
        pytest.param(SCALE_OUT_STILL_ARGUS_S, lambda: {"descriptor": _a_scale_out()},
                     f"the scale-out of [{SOME_OTHER_SERVICE}]", id="scale-out-still"),
        pytest.param(AUTOSCALER_PIN_STILL_ARGUS_S, lambda: {"descriptor": _an_autoscaler_pin()},
                     f"the pin of [{SOME_OTHER_SERVICE}]'s autoscaler", id="autoscaler-pin-still"),
        pytest.param(ACCELERATOR_PIN_STILL_ARGUS_S, lambda: {"descriptor": _an_accelerator_pin()},
                     f"the pin of [{SOME_OTHER_SERVICE}] to a card", id="accelerator-pin-still")
    ]
)
def test_a_read_naming_no_claim_says_which_change_nobody_could_be_asked_about(
    tool: str,
    arguments: Callable[[], dict[str, BaseModel]],
    the_change: str
) -> None:
    # Two kinds of change to one deployment are two different things to look
    # into, and these words are all a person is left with of which it was.
    Scenario() \
        .given(
            a_server := _a_server()
        ) \
        .when(
            lambda: _the_words_of(_asked(a_server, tool, None, **{
                name: value.model_dump(mode="json") for name, value in arguments().items()
            }))
        ) \
        .then(
            _the_words_name(the_change)
        )


def _the_words_name(the_change: str) -> Assertion[str]:
    def assertion(words: str) -> bool:
        if the_change not in words:
            raise AssertionError(f"Expected the answer to name [{the_change}], got [{words}].")

        return True

    return assertion


@pytest.mark.unit
def test_the_rollback_s_check_naming_no_claim_asks_the_port_with_the_change_alone() -> None:
    # Its check is against the account Argus signs in as, which is the
    # adapter's, and reads no mark - so a call naming no claim still asks the
    # port, handed the change alone, and what it found crosses the wire as
    # itself rather than as nobody can say.
    found = ChangeFound(still_argus_s=False, found=SOME_FINDING)
    a_platform = _a_platform()
    a_platform.rollbacks.still_argus_s.return_value = found
    a_change = _a_rollback()

    Scenario() \
        .given(
            a_server := _a_server(platform=a_platform)
        ) \
        .when(
            lambda: _what_it_found(a_server, ROLLBACK_STILL_ARGUS_S, None,
                                   descriptor=a_change.model_dump(mode="json"))
        ) \
        .then(all_of(
            the_answer_was(found),
            lambda _: _the_port_was_asked(a_platform.rollbacks.still_argus_s, (a_change,)),
            lambda _: _nothing_was_written_to(a_platform)
        ))


def _what_it_found(server: FencedMCPServer,
                   tool: str,
                   meta: dict[str, Any] | None,
                   **arguments: object) -> ChangeFound:
    """What a check answered over the wire, carrying `meta`, read as what it
    found."""
    return ChangeFound.model_validate(_the_answer_in(tool, _asked(server, tool, meta,
                                                                  **arguments)))


def _it_found_it_still_argus_s(*, expected: bool | None) -> Assertion[ChangeFound]:
    """`is` rather than `==`: `None` and `False` are the whole distinction here."""
    def assertion(found: ChangeFound) -> bool:
        if found.still_argus_s is not expected:
            raise AssertionError(
                f"Expected the change found still Argus's [{expected}], got "
                f"[{found.still_argus_s}] finding [{found.found}]."
            )

        return True

    return assertion


def _what_was_found_says(expected: str) -> Assertion[ChangeFound]:
    def assertion(found: ChangeFound) -> bool:
        if found.found is None or expected not in found.found:
            raise AssertionError(
                f"Expected what was found to say [{expected}], got [{found.found}]."
            )

        return True

    return assertion


def _the_platform_was_never_asked(platform: Mock) -> bool:
    if platform.method_calls:
        raise AssertionError(
            f"Expected the platform never asked, and it was asked [{platform.method_calls}]."
        )

    return True


# How a call to one of the reads asking whether a claim's change was made comes
# back: made, nothing landed, refused as changed since, or refused with nobody
# able to say.
MADE = "made"
NOTHING_LANDED = "nothing landed"
CHANGED_SINCE = "changed since"
NOBODY_CAN_SAY = "nobody can say"

# Every platform kind's read of whether a claim's change was made, as a plan of
# it and the change that plan made.
EVERY_PLATFORM_KIND_MADE = [
    pytest.param(WHETHER_ROLLBACK_WAS_MADE, lambda: _a_rollback_plan(), id="rollback"),
    pytest.param(WHETHER_SCALE_OUT_WAS_MADE, lambda: _a_plan_of(_a_scale_out()),
                 id="scale-out"),
    pytest.param(WHETHER_AUTOSCALER_PIN_WAS_MADE, lambda: _a_plan_of(_an_autoscaler_pin()),
                 id="autoscaler-pin"),
    pytest.param(WHETHER_ACCELERATOR_PIN_WAS_MADE, lambda: _a_plan_of(_an_accelerator_pin()),
                 id="accelerator-pin")
]


@pytest.mark.unit
@pytest.mark.parametrize("tool", sorted(EVERY_WHETHER_IT_WAS_MADE))
def test_whether_a_change_was_made_takes_the_claim_s_plan_and_nothing_else(tool: str) -> None:
    Scenario() \
        .given(
            a_server := _a_server()
        ) \
        .when(
            lambda: _the_arguments_of(a_server, tool)
        ) \
        .then(
            _the_arguments_are(tool, {"planned"})
        )


@pytest.mark.unit
@pytest.mark.parametrize(("tool", "a_plan"), EVERY_PLATFORM_KIND_MADE)
def test_a_platform_change_made_is_found_made_and_dated_holding_no_run_and_writing_nothing(
    tool: str,
    a_plan: Callable[[], Planned[Any]]
) -> None:
    # Asked with no run held - the server's hold refuses to be asked - and the
    # moment the port says it was made crosses the wire as itself.
    a_platform = _a_platform()
    _the_question_behind(tool, a_platform).return_value = Made[Any](
        descriptor=a_plan().descriptor, made_at=AFTER_THE_PLAN
    )

    Scenario() \
        .given(
            a_server := _a_server(platform=a_platform)
        ) \
        .when(
            lambda: _asked(a_server, tool, _acting_for(SOME_ACTION_ID),
                           planned=a_plan().model_dump(mode="json"))
        ) \
        .then(all_of(
            _it_came_back(MADE),
            _it_was_made_at(AFTER_THE_PLAN),
            lambda _: _nothing_was_written_to(a_platform)
        ))


@pytest.mark.unit
@pytest.mark.parametrize(("tool", "a_plan"), EVERY_PLATFORM_KIND_MADE)
@pytest.mark.parametrize("claim", [SOME_ACTION_ID, ANOTHER_CLAIM],
                         ids=["the-claim-that-marked-it", "another-claim"])
def test_whether_a_platform_change_was_made_asks_the_port_under_the_claim_its_call_names(
    tool: str,
    a_plan: Callable[[], Planned[Any]],
    claim: str
) -> None:
    # The claim travels in `_meta` and reaches the port as it was named, beside
    # the plan whole: the write's compare is the port's, and reads the claim's
    # marks.
    a_platform = _a_platform()
    _the_question_behind(tool, a_platform).return_value = NotMade[Any](left_behind=None)

    Scenario() \
        .given(
            a_server := _a_server(platform=a_platform)
        ) \
        .when(
            lambda: _asked(a_server, tool, _acting_for(claim),
                           planned=a_plan().model_dump(mode="json"))
        ) \
        .then(
            lambda _: _the_port_was_asked(_the_question_behind(tool, a_platform),
                                          (a_plan(), claim))
        )


@pytest.mark.unit
@pytest.mark.parametrize(("tool", "a_plan"), EVERY_PLATFORM_KIND_MADE)
def test_whether_a_platform_change_was_made_naming_no_claim_is_refused_without_asking(
    tool: str,
    a_plan: Callable[[], Planned[Any]]
) -> None:
    # Refused saying the `_meta` key it found no claim under, as a marked write
    # refused for the same is - and not as a change made since: a question
    # nobody could ask is no evidence anybody acted.
    a_platform = _a_platform()

    Scenario() \
        .given(
            a_server := _a_server(platform=a_platform)
        ) \
        .when(
            lambda: _asked(a_server, tool, None, planned=a_plan().model_dump(mode="json"))
        ) \
        .then(all_of(
            _it_came_back(NOBODY_CAN_SAY, saying=ACTION_META_KEY),
            lambda _: _the_platform_was_never_asked(a_platform)
        ))


@pytest.mark.unit
@pytest.mark.parametrize(("tool", "a_plan"), EVERY_PLATFORM_KIND_MADE)
def test_whether_a_platform_change_was_made_refused_by_the_port_comes_back_refused_as_it_was(
    tool: str,
    a_plan: Callable[[], Planned[Any]]
) -> None:
    # The port refuses where the write would - somebody's change since - and
    # the refusal crosses the wire of its own kind, which is what the walk
    # escalates on.
    a_platform = _a_platform()
    _the_question_behind(tool, a_platform).side_effect = ChangeRefused(
        a_change_made_since(SOME_FINDING, left_behind=None, performed=False)
    )

    Scenario() \
        .given(
            a_server := _a_server(platform=a_platform)
        ) \
        .when(
            lambda: _asked(a_server, tool, _acting_for(SOME_ACTION_ID),
                           planned=a_plan().model_dump(mode="json"))
        ) \
        .then(
            _it_came_back(CHANGED_SINCE, saying=SOME_FINDING)
        )


@pytest.mark.unit
@pytest.mark.parametrize("left_behind", [None, _a_scale_out()],
                         ids=["nothing", "its-suspension"])
def test_a_change_found_not_landed_carries_what_it_left_across_the_wire(
    left_behind: ReplicaUndo | None
) -> None:
    # Nothing landed, carrying the plan whole where the claim's suspension
    # stands - what a walk stopped before it writes puts the suspension back
    # with - and nothing where nothing of the claim's is out there. A scale-out
    # stands for the four.
    a_platform = _a_platform()
    a_platform.scale_outs.was_made.return_value = NotMade[ReplicaUndo](
        left_behind=left_behind
    )

    Scenario() \
        .given(
            a_server := _a_server(platform=a_platform)
        ) \
        .when(
            lambda: _asked(a_server, WHETHER_SCALE_OUT_WAS_MADE, _acting_for(SOME_ACTION_ID),
                           planned=_a_plan_of(_a_scale_out()).model_dump(mode="json"))
        ) \
        .then(all_of(
            _it_came_back(NOTHING_LANDED),
            _it_left_behind_across_the_wire(left_behind),
            lambda _: _nothing_was_written_to(a_platform)
        ))


def _it_left_behind_across_the_wire(expected: ReplicaUndo | None) -> Assertion[CallToolResult]:
    """Nothing landed, carrying `expected` - read back as the kind it is."""
    def assertion(result: CallToolResult) -> bool:
        answered = (result.structured_content or {}).get("result", result.structured_content)
        carried = answered.get("left_behind") if isinstance(answered, dict) else None
        left = None if carried is None else TypeAdapter(ReplicaUndo).validate_python(carried)

        if left != expected:
            raise AssertionError(
                f"Expected nothing landed carrying [{expected!r}] across the wire, got "
                f"[{answered}]."
            )

        return True

    return assertion


@pytest.mark.unit
@pytest.mark.parametrize(
    ("history", "came_back"),
    [
        pytest.param([ARGUS_S_FLIP_IN_THE_HISTORY], MADE, id="argus-s-flip"),
        pytest.param([], NOTHING_LANDED, id="nothing"),
        pytest.param([SOME_CHANGE], CHANGED_SINCE, id="somebody-else-s")
    ]
)
def test_whether_a_flip_was_made_is_the_provider_s_history_since_the_plan(
    history: list[FlagChange], came_back: str
) -> None:
    a_provider = _a_provider()
    a_provider.changes_since.return_value = history

    Scenario() \
        .given(
            a_server := _a_server(a_provider)
        ) \
        .when(
            lambda: _asked(a_server, WHETHER_FLAG_WAS_MADE, None,
                           planned=_a_flag_plan(
                               was_enabled=ARGUS_S_FLIP.was_enabled).model_dump(mode="json"))
        ) \
        .then(all_of(
            _it_came_back(came_back),
            lambda _: _the_provider_was_asked(a_provider.changes_since,
                                              (SOME_SERVICE, SOME_MOMENT)),
            lambda _: _the_flag_was_never_set(a_provider)
        ))


def _it_came_back(expected: str, saying: str | None = None) -> Assertion[CallToolResult]:
    """Which of the four ways the read came back - and, for a refusal, in its own
    words: a changed-since refusal is of that kind, and one nobody can answer for
    says why, in `saying`, and is of another."""
    def assertion(result: CallToolResult) -> bool:
        words = _the_words_of(result)

        answered = (result.structured_content or {}).get("result", result.structured_content)

        if result.is_error:
            came_back = CHANGED_SINCE if _refused_as_changed_since(result) else NOBODY_CAN_SAY
        elif isinstance(answered, dict) and "made_at" in answered:
            came_back = MADE
        elif isinstance(answered, dict) and "left_behind" in answered:
            came_back = NOTHING_LANDED
        else:
            came_back = f"neither made nor nothing landed, [{answered}]"

        if came_back != expected:
            raise AssertionError(
                f"Expected the read to come back [{expected}], got [{came_back}] saying "
                f"[{result.content}]."
            )

        if saying is not None and saying not in words:
            raise AssertionError(
                f"Expected the refusal to say [{saying}], got [{words}]."
            )

        return True

    return assertion


def _it_was_made_at(expected: datetime) -> Assertion[CallToolResult]:
    def assertion(result: CallToolResult) -> bool:
        answered = (result.structured_content or {}).get("result", result.structured_content)
        made_at = None if answered is None else answered.get("made_at")

        if made_at is None or datetime.fromisoformat(made_at) != expected:
            raise AssertionError(
                f"Expected the change found made at [{expected}], got [{made_at}]."
            )

        return True

    return assertion


# What a failing port says, which every foreseen failure's answer ends in.
SOME_PORT_WORDS = "the port did not answer"

# Each failure the tier declares foreseen, the tool it reaches a caller
# through, what that tool is asked with - a change holding `SOME_FENCE`, a read
# holding nothing - and a tier whose port raises it.
EVERY_FORESEEN_FAILURE = [
    pytest.param(THE_HISTORY, None, {"service": SOME_SERVICE, "since": to_iso(SOME_MOMENT)},
                 FlagProviderUnavailable,
                 lambda: _a_server(_failing(
                     FlagProviderWrites, FlagProviderUnavailable(SOME_PORT_WORDS),
                     at="changes_since")),
                 id="flag-history"),
    pytest.param("commit_to_new_branch", _acting_for(SOME_ACTION_ID),
                 {"service": SOME_FIXED_SERVICE, "branch": SOME_FIX_BRANCH,
                  "base_commit": SOME_BASE_COMMIT, "files": SOME_PATCH,
                  "message": SOME_MESSAGE},
                 BranchNotWritten,
                 lambda: _a_server(code=_failing(
                     CodeHostWrites, BranchNotWritten(SOME_PORT_WORDS),
                     at="commit_to_new_branch"), hold=_a_hold_answering_held),
                 id="branch"),
    pytest.param("open_pull_request", _acting_for(SOME_ACTION_ID),
                 {"service": SOME_FIXED_SERVICE, "head_branch": SOME_FIX_BRANCH,
                  "base_branch": SOME_BASE_BRANCH, "title": SOME_MESSAGE, "body": SOME_BODY},
                 PullRequestNotOpened,
                 lambda: _a_server(code=_failing(
                     CodeHostWrites, PullRequestNotOpened(SOME_PORT_WORDS),
                     at="propose"), hold=_a_hold_answering_held),
                 id="pull-request")
]


@pytest.mark.unit
@pytest.mark.parametrize(("tool", "meta", "arguments", "foreseen", "a_server_failing"),
                         EVERY_FORESEEN_FAILURE)
def test_a_failure_the_tier_foresaw_is_said_in_its_own_words(
    tool: str,
    meta: dict[str, Any] | None,
    arguments: dict[str, object],
    foreseen: type[Exception],
    a_server_failing: Callable[[], FencedMCPServer]
) -> None:
    # Each was raised to be read, and its words say what failed. One the tier
    # left undeclared would be said as a failure nobody foresaw, its type in
    # front of its words - in an escalation's reason and the timeline - for a
    # failure the tier was written to report.
    Scenario() \
        .given(a_server := a_server_failing()) \
        .when(lambda: _asked(a_server, tool, meta, **arguments)) \
        .then(_it_failed_in_its_words_alone(foreseen, SOME_PORT_WORDS))


def _failing(port: object, failure: Exception, at: str) -> Mock:
    """`port`, raising `failure` when `at` is asked of it."""
    failing: Mock = create_autospec(port, instance=True)
    getattr(failing, at).side_effect = failure

    return failing


def _it_failed_in_its_words_alone(foreseen: type[Exception],
                                  words: str) -> Assertion[CallToolResult]:
    """An error ending in `words` - the port's, which `foreseen` says itself or
    after its own - and said without `foreseen` named as its type."""
    def assertion(result: CallToolResult) -> bool:
        said = _the_words_of(result)

        if not result.is_error or not said.endswith(words) or f"{foreseen.__name__}:" in said:
            raise AssertionError(
                f"Expected an error said in the words of the [{foreseen.__name__}] "
                f"raised, ending [{words}], and it answered is_error=[{result.is_error}] "
                f"saying [{said}]."
            )

        return True

    return assertion


# What the shapes of the contract's present number come to (`_the_shapes_of`). Pinned
# beside it, so that a shape changed without the number is noticed here and not by a
# worker of another release reading it wrong.
THE_SHAPES_OF = {4: "b378e8e47035cfd2"}


@pytest.mark.unit
def test_the_shapes_of_the_tier_s_tools_are_those_of_the_contract_it_says_it_speaks() -> None:
    Scenario() \
        .when(lambda: _the_shapes_of(_a_server())) \
        .then(_they_are_those_of_contract(WRITE_TIER_CONTRACT))


def _the_shapes_of(server: FencedMCPServer) -> str:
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

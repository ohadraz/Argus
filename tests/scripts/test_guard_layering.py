"""The layering guard's own rules that import-linter cannot hold, asked of
graphs and sources built here.

Thirty-four rules. No package that walks an incident may reach a store the fence cannot
reach - a vector store, a chat platform's SDK - except recall's one read. No
module but a vendor's adapter may import that vendor's SDK. No module but the
database's own, the incident record's and the repositories that write
long-term memory's rows, the index's and the exchange rates kept may import the
database's driver, nor the database package's module that hands the driver back
from a unit of work.
All three are about third parties, which import-linter sees only with a setting
that is global and turns every other contract against the standard library. No
module but the package that reads code's may import Python's parser, which is the
standard library's and unseen for the same reason. No
module but a vendor's adapter, a process's root and the debts listed may name
that vendor in code, which is no import at all. No module outside the walk, the
worker's root and the policy itself may make an admission: the Mitigator's
write names the policy's type for what it accepts, and import-linter cannot allow
the type and forbid `admit` beside it. No module but a vendor's adapter and the
write tier's root may name that adapter's write side - the class that writes and
the settings holding the credential that does - since the read side is written
in the same module and import-linter sees modules, not names. No module but the
replay log's own may name the type a tool call is filed as, since each tier's
client files every call it had answered. No port declares a
type, nor does an adapter import one from outside the adapters, two or more of
whose names - its fields, its enum members, the strings of its `Literal`s - an
adapter of that vendor puts on its wire, unless a reason lists those names - a
vendor's shape is no name at all, so the lexical rule cannot see it. What an
adapter says only to its log, and the words listed as Argus's, are not its wire;
an f-string is one string. No module outside a process's root may read the
environment - a connection to the database the environment names, `os.environ`, or
any settings class built on `BaseSettings`, whatever it is handed - which is a
name, not an import. No suite may import the autonomy policy unless its module
may: import-linter never sees a suite, which is not in `root_packages`. No
environment variable may be declared by two settings classes - refused, with a
name the guard cannot work out - since which one a deployment sets is then a
guess. No variable the configuration a deployment is written from names may go
undeclared by every settings class, unless listed with what reads it instead,
since a misspelt one is silently ignored. No file may name another package's
module by its path unless the module is listed as a door, nor may a door stand
that nobody goes through, which import-linter would hold wrongly, reading a
function a package offers by its module's name as the module. No package may
lack an entry in the workspace map, nor an entry its package. No module but the
worker may catch a lost run by name, none may catch everything and keep it
unless it is listed with who raises it instead, and none may catch every failure
inside a block that holds a connection, since each is a walk going on for a run
another claim holds. No module may keep a process's loop inside such a block,
itself or by a function of its own that does, since an outage there is counted
as a fault. No parameter may default to a function that does nothing, nor be
given a default by a port unless it is listed with what takes its place, since
each is something a caller forgets with nothing said. Nor may a root, or what
chooses its adapters, make a `functools.partial`, since mypy says nothing of an
argument missing inside one. No process's root may import a workspace package
its process does not install, which is an extra of `apps` - something
import-linter cannot read at all. And five that keep a vendor one adapter and
one line that chooses it: no process may run, through what roots share
(`apps.adapters` and `apps.starting`, which are no process), a package it does
not install; no two vendors may be chosen for one port, but for one listed as
heard from several; no adapter may be named for a vendor the guard does not
list, but for those that read the watched service; no root may name a vendor but
those listed as its alone to build; and nothing roots share may read the
environment. And no process may reach the database without the shared wait for
one out of reach as it starts, but for the job that runs once. And five keep a
vendor's client with its adapter: a process that runs an adapter names the extra
its package keeps the client in; no other module of that package imports the
client; the extra names nothing the package installs without it, nor anything
the adapter does not import; each of the package's own dependencies, the kernel
aside, is imported behind its front door; and a package that holds an adapter,
and is not named for its vendor, keeps a port. The first four hold a package that
keeps no port and declares an extra as well, and two more hold every library: it
names each extra of another package's that it reaches, which no root's imports
show; and no module outside an extra loads one inside it, as a front would for
everybody who imports the package. And no contract that forbids an
import, and relaxes nothing, may be kept by what its sources write and broken by
what importing them runs, a package's front among it. And no package may be in no
layer, nor depend on itself through others, which the contract that says the layers
passes both times. Their failure is silent, like
every guard's: a rule that stopped matching passes every build while the import
it was written against comes back. So each case builds the graph or the source
it is about, and asks the rule what it makes of it.

Built by hand rather than read from the workspace, because the cases are about
imports the workspace must not have.
"""

from __future__ import annotations

from collections.abc import Mapping
from itertools import pairwise
from pathlib import PurePosixPath
from typing import Any

import pytest
from argus_testkit import Assertion, Scenario, the_answer_was
from grimp import ImportGraph

from scripts.layering.adapters import (
    the_adapters_of_no_listed_vendor,
    the_ports_answered_by_several_vendors,
    the_stale_adapters_of_no_vendor,
    the_stale_ports_of_several_vendors,
    the_vendors_named_by_a_root,
)
from scripts.layering.configured import (
    the_env_files_loaded_by,
    the_stale_configured_allowances,
    the_variables_configured,
    the_variables_nothing_declares,
)
from scripts.layering.defaults import (
    the_defaults_a_port_gives,
    the_defaults_that_do_nothing,
    the_partials_made_in_a_root,
    the_stale_port_defaults,
)
from scripts.layering.doors import (
    the_doors_nobody_uses,
    the_entries_without_a_package,
    the_modules_reached_past_their_doors,
    the_packages_without_an_entry,
)
from scripts.layering.environment import (
    the_environment_read_outside_a_root,
    the_environment_read_where_roots_share,
    the_stale_readers,
)
from scripts.layering.filing import the_tool_calls_filed_outside_the_log
from scripts.layering.importing import what_a_front_runs_past_its_contract
from scripts.layering.installs import (
    the_adapters_run_without_their_extra,
    the_clients_imported_past_their_adapter,
    the_clients_installed_with_the_port,
    the_extras_each_process_installs,
    the_extras_loaded_by_their_own_package,
    the_extras_passed_where_roots_share,
    the_extras_reached_without_being_named,
    the_packages_holding_an_adapter_and_no_port,
    the_processes_reaching_past_their_extra,
    the_stale_import_names,
    the_stale_imports_when_called,
    the_stale_packages_without_a_port,
    the_workspace_packages_named_by,
    what_a_process_installs_and_does_not_run,
    what_an_extra_does_not_hold_back,
    what_each_process_installs,
)
from scripts.layering.layers import a_circle_among, the_packages_in_no_layer
from scripts.layering.settings import (
    the_variable_names_not_worked_out,
    the_variables_declared_twice,
)
from scripts.layering.shapes import (
    the_port_types_shaped_like_their_vendor,
    the_stale_justifications,
    the_stale_own_words,
)
from scripts.layering.starting import (
    the_processes_not_waiting_for_the_database,
    the_roots_reading_the_clock_late,
    the_stale_waits_for_none,
)
from scripts.layering.suites import the_suites_reaching_past
from scripts.layering.third_parties import (
    the_chains_to_a_store_the_fence_cannot_reach,
    the_driver_spoken_past_the_store,
    the_kernel_s_dependencies_past_its_own,
    the_kernel_s_imports_past_its_third_parties,
    the_source_read_past_its_reader,
    the_vendors_spoken_past_their_adapter,
)
from scripts.layering.tiers import (
    the_admissions_made_outside_the_walk,
    the_stale_write_sides,
    the_write_sides_named_outside_the_write_tier,
    the_write_sides_on_no_list,
)
from scripts.layering.transactions import (
    the_failures_caught_holding_a_connection,
    the_loops_inside_a_connection,
    the_lost_runs_caught_outside_the_worker,
    the_stale_hand_overs,
    what_catches_everything_and_keeps_it,
)
from scripts.layering.vendors import the_stale_allowances, the_vendors_named_outside_their_adapter
from scripts.layering.workspace import the_module_named_by

# The packages that walk an incident, the worker's root among them: it builds
# what the walk is handed, the store it searches included.
THE_WALK = {"apps.worker", "orchestrator"}

# The packages that are somebody else's, which the rules are about reaching - and
# one of the standard library's, which a graph built with externals may hold too.
THIRD_PARTIES = {"qdrant_client", "prometheus_client", "slack_sdk", "psycopg", "psycopg_pool",
                 "pydantic", "opentelemetry", "alembic", "fpdf", "json", "ast", "tokenize"}


@pytest.mark.unit
def test_a_walk_module_importing_the_vector_store_is_refused() -> None:
    # The import the rule exists for: the walk writing to the store itself,
    # where a write for a run another claim holds is one nothing refuses.
    Scenario() \
        .given(a_graph := _a_graph_with(("apps.worker.assembling", "qdrant_client"))) \
        .when(lambda: the_chains_to_a_store_the_fence_cannot_reach(a_graph, THE_WALK)) \
        .then(_these_are_refused([("apps.worker.assembling", "qdrant_client")]))


@pytest.mark.unit
def test_a_walk_module_reaching_the_vector_store_through_the_writing_side_is_refused() -> None:
    # Indirectly is no better: a walk that builds the writing side of the
    # adapter writes to the store as surely as one that holds the client.
    Scenario() \
        .given(a_graph := _a_graph_with(
            ("apps.worker.assembling", "vector_store_qdrant.indexing"),
            ("vector_store_qdrant.indexing", "qdrant_client")
        )) \
        .when(lambda: the_chains_to_a_store_the_fence_cannot_reach(a_graph, THE_WALK)) \
        .then(_these_are_refused([
            ("apps.worker.assembling", "vector_store_qdrant.indexing", "qdrant_client")
        ]))


@pytest.mark.unit
def test_a_walk_module_recalling_through_the_reading_side_passes() -> None:
    # Recall is a read, and a read for a lost run changes nothing anybody else
    # holds - which is why the worker's root may build the adapter's reading side.
    Scenario() \
        .given(a_graph := _a_graph_with(
            ("apps.worker.assembling", "vector_store_qdrant.searching"),
            ("vector_store_qdrant.searching", "qdrant_client")
        )) \
        .when(lambda: the_chains_to_a_store_the_fence_cannot_reach(a_graph, THE_WALK)) \
        .then(_these_are_refused([]))


@pytest.mark.unit
def test_a_way_to_the_writing_side_through_the_reading_side_is_refused() -> None:
    # The exemption is recall's own read of the store, and nothing more. A
    # reading side that came to import the writer would hand the walk the
    # writer through the one door it is allowed - and a rule that waved through
    # every chain passing the reading side would never say so.
    Scenario() \
        .given(a_graph := _a_graph_with(
            ("apps.worker.assembling", "vector_store_qdrant.searching"),
            ("vector_store_qdrant.searching", "vector_store_qdrant.indexing"),
            ("vector_store_qdrant.indexing", "qdrant_client")
        )) \
        .when(lambda: the_chains_to_a_store_the_fence_cannot_reach(a_graph, THE_WALK)) \
        .then(_these_are_refused([
            ("apps.worker.assembling", "vector_store_qdrant.searching",
             "vector_store_qdrant.indexing", "qdrant_client")
        ]))


@pytest.mark.unit
def test_a_walk_module_importing_the_chat_platforms_sdk_is_refused() -> None:
    # A message posted is a change nothing can undo, and the walk tells
    # people through the event log the relay reads - never by posting itself.
    Scenario() \
        .given(a_graph := _a_graph_with(("orchestrator.walk.mitigating", "slack_sdk"))) \
        .when(lambda: the_chains_to_a_store_the_fence_cannot_reach(a_graph, THE_WALK)) \
        .then(_these_are_refused([("orchestrator.walk.mitigating", "slack_sdk")]))


@pytest.mark.unit
def test_a_module_that_walks_nothing_may_import_the_vector_store() -> None:
    # The deliverer is the store's writer by design: it writes outside any run,
    # from rows the fence has already let through.
    Scenario() \
        .given(a_graph := _a_graph_with(
            ("apps.deliverer", "vector_store_qdrant.indexing"),
            ("vector_store_qdrant.indexing", "qdrant_client")
        )) \
        .when(lambda: the_chains_to_a_store_the_fence_cannot_reach(a_graph, THE_WALK)) \
        .then(_these_are_refused([]))


@pytest.mark.unit
def test_a_module_importing_a_vendors_sdk_past_its_adapter_is_refused() -> None:
    # Typing a store by the vendor's client again, which is how the port came
    # to be missing in the first place.
    Scenario() \
        .given(a_graph := _a_graph_with(("repository_index.store", "qdrant_client"))) \
        .when(lambda: the_vendors_spoken_past_their_adapter(a_graph)) \
        .then(_these_are_refused([("repository_index.store", "qdrant_client")]))


@pytest.mark.unit
def test_the_vendors_adapter_importing_its_sdk_passes() -> None:
    # The adapter is the one place the vendor is spoken: both of its sides.
    Scenario() \
        .given(a_graph := _a_graph_with(
            ("vector_store_qdrant.searching", "qdrant_client"),
            ("vector_store_qdrant.indexing", "qdrant_client")
        )) \
        .when(lambda: the_vendors_spoken_past_their_adapter(a_graph)) \
        .then(_these_are_refused([]))


@pytest.mark.unit
def test_a_module_reaching_a_vendors_sdk_through_its_adapter_passes() -> None:
    # A process's root builds the adapter, and the adapter speaks the vendor:
    # that is the port working, not reached past.
    Scenario() \
        .given(a_graph := _a_graph_with(
            ("apps.deliverer", "vector_store_qdrant.indexing"),
            ("vector_store_qdrant.indexing", "qdrant_client")
        )) \
        .when(lambda: the_vendors_spoken_past_their_adapter(a_graph)) \
        .then(_these_are_refused([]))


@pytest.mark.unit
def test_a_package_named_like_the_adapter_is_not_the_adapter() -> None:
    # The allowance is the adapter's package and what is inside it, never a
    # package whose name merely begins the same way.
    Scenario() \
        .given(a_graph := _a_graph_with(("vector_store_qdrant_tools.export", "qdrant_client"))) \
        .when(lambda: the_vendors_spoken_past_their_adapter(a_graph)) \
        .then(_these_are_refused([("vector_store_qdrant_tools.export", "qdrant_client")]))


@pytest.mark.unit
def test_the_model_vendors_sdk_named_past_its_adapter_is_refused() -> None:
    # How the port came to be missing: the factory named the SDK's client in
    # its own signature, so every caller of it held Anthropic's type.
    Scenario() \
        .given(a_graph := _a_graph_with(("agent_runtime.building", "anthropic"))) \
        .when(lambda: the_vendors_spoken_past_their_adapter(a_graph)) \
        .then(_these_are_refused([("agent_runtime.building", "anthropic")]))


@pytest.mark.unit
def test_the_model_vendors_adapter_importing_its_sdk_passes() -> None:
    # A module of the adapter's package, the one place Anthropic is spoken.
    Scenario() \
        .given(a_graph := _a_graph_with(("llm_anthropic.adapter", "anthropic"))) \
        .when(lambda: the_vendors_spoken_past_their_adapter(a_graph)) \
        .then(_these_are_refused([]))


@pytest.mark.unit
def test_the_embedding_model_s_library_named_past_its_adapter_is_refused() -> None:
    # The model is an adapter like any other: a corpus that loaded it itself
    # would be a library choosing its vendor, which only a root may do.
    Scenario() \
        .given(a_graph := _a_graph_with(("repository_index.indexing", "fastembed"))) \
        .when(lambda: the_vendors_spoken_past_their_adapter(a_graph)) \
        .then(_these_are_refused([("repository_index.indexing", "fastembed")]))


@pytest.mark.unit
def test_the_embedding_model_s_adapter_importing_its_library_passes() -> None:
    Scenario() \
        .given(a_graph := _a_graph_with(("embedding_fastembed.embedding", "fastembed"))) \
        .when(lambda: the_vendors_spoken_past_their_adapter(a_graph)) \
        .then(_these_are_refused([]))


@pytest.mark.unit
@pytest.mark.parametrize("parser", ["ast", "tokenize"])
def test_a_module_parsing_source_past_the_package_that_reads_code_is_said(parser: str) -> None:
    # Four modules parsed a file for themselves, and three of them could not read one
    # the fourth could.
    Scenario() \
        .given(a_graph := _a_graph_with(("repository_index.chunking", parser))) \
        .when(lambda: the_source_read_past_its_reader(a_graph)) \
        .then(_these_are_refused([("repository_index.chunking", parser)]))


@pytest.mark.unit
def test_the_package_that_reads_code_parsing_it_passes() -> None:
    Scenario() \
        .given(a_graph := _a_graph_with(("code_reading.python.reading", "ast"),
                                        ("code_reading.python.lost", "tokenize"))) \
        .when(lambda: the_source_read_past_its_reader(a_graph)) \
        .then(_these_are_refused([]))


@pytest.mark.unit
def test_a_module_asking_the_package_that_reads_code_passes() -> None:
    # Asking what a file says is what the package is for, not a second reading of it.
    Scenario() \
        .given(a_graph := _a_graph_with(("repository_index.chunking", "code_reading"),
                                        ("code_reading.python.reading", "ast"))) \
        .when(lambda: the_source_read_past_its_reader(a_graph)) \
        .then(_these_are_refused([]))


@pytest.mark.unit
def test_a_package_named_like_the_one_that_reads_code_is_not_it() -> None:
    Scenario() \
        .given(a_graph := _a_graph_with(("code_reading_tools.export", "ast"))) \
        .when(lambda: the_source_read_past_its_reader(a_graph)) \
        .then(_these_are_refused([("code_reading_tools.export", "ast")]))


@pytest.mark.unit
def test_a_module_importing_the_database_driver_past_the_store_is_refused() -> None:
    # A caller typed by the driver it happens to sit on: catching its errors by
    # name, where the store says a failure in words of its own.
    Scenario() \
        .given(a_graph := _a_graph_with(("orchestrator.worker", "psycopg"))) \
        .when(lambda: the_driver_spoken_past_the_store(a_graph)) \
        .then(_these_are_refused([("orchestrator.worker", "psycopg")]))


@pytest.mark.unit
def test_the_driver_s_pool_imported_past_the_store_is_refused() -> None:
    # The pool is the driver's as much as the connection is: how a checkpointer
    # came to be built on one outside the store.
    Scenario() \
        .given(a_graph := _a_graph_with(("orchestrator.entrypoint", "psycopg_pool"))) \
        .when(lambda: the_driver_spoken_past_the_store(a_graph)) \
        .then(_these_are_refused([("orchestrator.entrypoint", "psycopg_pool")]))


@pytest.mark.unit
def test_the_store_the_record_and_the_repositories_importing_the_driver_pass() -> None:
    # Where the driver is spoken: the database's own package, the record behind
    # its facades, and the repositories of long-term memory's rows, the index and
    # the exchange rates kept.
    Scenario() \
        .given(a_graph := _a_graph_with(
            ("postgres.db", "psycopg_pool"),
            ("incident_record.repository.runs", "psycopg"),
            ("incident_memory.filing", "psycopg"),
            ("repository_index.records", "psycopg"),
            ("postmortem_sources.exchange_rates", "psycopg")
        )) \
        .when(lambda: the_driver_spoken_past_the_store(a_graph)) \
        .then(_these_are_refused([]))


@pytest.mark.unit
def test_a_module_beside_a_repository_that_speaks_to_the_driver_is_refused() -> None:
    # The allowance is the repository, not its package: the deliverer beside
    # it holds a unit of work like any other caller.
    Scenario() \
        .given(a_graph := _a_graph_with(("incident_memory.delivering", "psycopg"))) \
        .when(lambda: the_driver_spoken_past_the_store(a_graph)) \
        .then(_these_are_refused([("incident_memory.delivering", "psycopg")]))


@pytest.mark.unit
def test_a_module_taking_the_driver_back_from_a_unit_of_work_past_the_store_is_refused() -> None:
    # The driver's connection handed back from a unit of work is the driver,
    # though nothing of the driver's own is imported: how a caller would come
    # to make statements on it.
    Scenario() \
        .given(a_graph := _a_graph_with(("web_pages.reads", "postgres.driver"))) \
        .when(lambda: the_driver_spoken_past_the_store(a_graph)) \
        .then(_these_are_refused([("web_pages.reads", "postgres.driver")]))


@pytest.mark.unit
def test_the_record_and_a_repository_taking_the_driver_back_from_a_unit_of_work_pass() -> None:
    Scenario() \
        .given(a_graph := _a_graph_with(
            ("incident_record.intake", "postgres.driver"),
            ("incident_memory.filing", "postgres.driver"),
            ("repository_index.records", "postgres.driver"),
            ("postmortem_sources.rates_cache", "postgres.driver")
        )) \
        .when(lambda: the_driver_spoken_past_the_store(a_graph)) \
        .then(_these_are_refused([]))


@pytest.mark.unit
def test_a_module_reaching_the_driver_through_the_store_passes() -> None:
    # Holding what the store hands out is the boundary working, not reached past.
    Scenario() \
        .given(a_graph := _a_graph_with(
            ("web_pages.reads", "postgres.db"),
            ("postgres.db", "psycopg")
        )) \
        .when(lambda: the_driver_spoken_past_the_store(a_graph)) \
        .then(_these_are_refused([]))


# An agent's module, which asks a tool server and leaves the filing to its client.
AN_AGENT_S_LOOP = "investigation_agent.investigation"


@pytest.mark.unit
@pytest.mark.parametrize("naming", [
    pytest.param(["from core.replay import CallType", "CallType.MCP"], id="named"),
    pytest.param(["from core.replay import CallType as Kind", "Kind.MCP"], id="renamed"),
    pytest.param(["import core.replay", "core.replay.CallType.MCP"], id="by-path"),
    pytest.param(["from core import replay", "replay.CallType.MCP"], id="through-its-module"),
    pytest.param(["from core.replay import CallType", 'CallType["MCP"]'], id="by-its-name"),
    pytest.param(["from core.replay import CallType", 'CallType("mcp")'], id="as-it-is-stored"),
    pytest.param(["from core.replay import Receipts"], id="what-files-it"),
    pytest.param(["from core.replay import Receipts as Kept"], id="what-files-it-renamed"),
    pytest.param(["import core.replay", "core.replay.Receipts(run, rows)"],
                 id="what-files-it-by-path"),
    pytest.param(["from core import replay", "replay.Receipts(run, rows)"],
                 id="what-files-it-through-its-module")
])
def test_a_tool_call_filed_outside_the_log_is_reported(naming: list[str]) -> None:
    Scenario() \
        .given(sources := {AN_AGENT_S_LOOP: _a_module_reading(*naming)}) \
        .when(lambda: the_tool_calls_filed_outside_the_log(sources)) \
        .then(_these_tool_calls_are_reported([(AN_AGENT_S_LOOP, len(naming))]))


@pytest.mark.unit
@pytest.mark.parametrize("naming", [
    pytest.param(["from core.replay import CallType", "CallType.LLM"], id="a-model-call"),
    pytest.param(["from core.replay import CallType", "CallType(stored)"], id="a-row-read-back"),
    pytest.param(["from core.replay import CallType", "Tier.MCP"], id="another-type-s-member"),
    pytest.param(["from core.replay import CallType", "row.call_type is CallType.MCP"],
                 id="a-row-compared-with-it"),
    pytest.param(["from core.replay import CallType", "row.call_type in (CallType.MCP, other)"],
                 id="a-row-looked-for-among-some"),
    pytest.param(["from core.replay import CallType",
                  "match row.call_type:\n    case CallType.MCP: ..."], id="a-row-matched-with-it"),
    pytest.param(["from checkout import Receipts"], id="another-package-s-receipts")
])
def test_naming_no_tool_call_s_type_is_not_reported(naming: list[str]) -> None:
    Scenario() \
        .given(sources := {AN_AGENT_S_LOOP: _a_module_reading(*naming)}) \
        .when(lambda: the_tool_calls_filed_outside_the_log(sources)) \
        .then(_these_tool_calls_are_reported([]))


@pytest.mark.unit
def test_the_log_filing_a_tool_call_is_not_reported() -> None:
    Scenario() \
        .given(sources := {"core.replay": _a_module_reading("CallType.MCP")}) \
        .when(lambda: the_tool_calls_filed_outside_the_log(sources)) \
        .then(_these_tool_calls_are_reported([]))


@pytest.mark.unit
@pytest.mark.parametrize("module", [
    "core.replay", "mcp_transport.client", "read_mcp_client.client", "write_mcp_client.client",
    "apps.worker.process"
])
def test_what_files_a_tool_call_may_be_named_by_who_hands_it_to_a_client(module: str) -> None:
    Scenario() \
        .given(sources := {module: _a_module_reading("from core.replay import Receipts")}) \
        .when(lambda: the_tool_calls_filed_outside_the_log(sources)) \
        .then(_these_tool_calls_are_reported([]))


@pytest.mark.unit
def test_a_client_naming_a_tool_call_s_type_is_reported() -> None:
    # It may hand on what files a call, and never files one itself.
    some_client = "read_mcp_client.client"

    Scenario() \
        .given(sources := {some_client: _a_module_reading("CallType.MCP")}) \
        .when(lambda: the_tool_calls_filed_outside_the_log(sources)) \
        .then(_these_tool_calls_are_reported([(some_client, 1)]))


# The Mitigator's write, which accepts an admission and must never make one.
THE_MITIGATOR_S_WRITE = "mitigation.trying"


@pytest.mark.unit
def test_the_mitigator_naming_the_admission_it_accepts_passes() -> None:
    # The import the autonomy contract allows the Mitigator: the write names the
    # type it accepts, which is what makes an action nobody admitted a type error.
    Scenario() \
        .given(sources := {THE_MITIGATOR_S_WRITE: _a_module_reading(
            "from mitigation.autonomy import Admitted")}) \
        .when(lambda: the_admissions_made_outside_the_walk(sources)) \
        .then(_these_admissions_are_refused([]))


@pytest.mark.unit
@pytest.mark.parametrize("reaching", [
    pytest.param(["from mitigation.autonomy import admit"], id="imported"),
    pytest.param(["from mitigation.autonomy import Admitted, admit as allowed"], id="renamed"),
    pytest.param(["from mitigation.autonomy import *"], id="everything"),
    pytest.param(["from mitigation.autonomy import _ADMISSION"], id="the-key"),
    pytest.param(["def taking() -> None:", "    from mitigation.autonomy import admit"],
                 id="deferred"),
    # The policy sits inside the Mitigator's own package, so a relative import
    # reaches it from beside it.
    pytest.param(["from .autonomy import admit"], id="relatively"),
    pytest.param(["from .autonomy import _ADMISSION"], id="the-key-relatively")
])
def test_the_mitigator_importing_what_makes_an_admission_is_refused(reaching: list[str]) -> None:
    # `admit` takes the reach it judges by from its caller, so a Mitigator that
    # could call it would admit any declared kind wherever its action was
    # aimed. Refused however it is spelled, and at the line that spells it.
    Scenario() \
        .given(sources := {THE_MITIGATOR_S_WRITE: _a_module_reading(*reaching)}) \
        .when(lambda: the_admissions_made_outside_the_walk(sources)) \
        .then(_these_admissions_are_refused([(THE_MITIGATOR_S_WRITE, len(reaching))]))


@pytest.mark.unit
@pytest.mark.parametrize("binding", [
    pytest.param(("import mitigation.autonomy", "mitigation.autonomy"), id="by-path"),
    pytest.param(("import mitigation.autonomy as policy", "policy"), id="aliased"),
    pytest.param(("from mitigation import autonomy", "autonomy"), id="from-the-package"),
    pytest.param(("import mitigation", "mitigation.autonomy"), id="through-the-package"),
    # Any `import mitigation.<x>` binds `mitigation` itself, and the policy is
    # reachable through it once anything has loaded it - which the worker
    # always has.
    pytest.param(("import mitigation.kinds", "mitigation.autonomy"),
                 id="through-another-module"),
    pytest.param(("from . import autonomy", "autonomy"), id="from-the-package-relatively")
])
def test_the_mitigator_referring_to_admit_on_the_policy_module_is_refused(
    binding: tuple[str, str]
) -> None:
    # The import alone names no `admit`; a reference to it does, on the line
    # after it - called or not, since a reference is what a call is made with.
    imported, referred_to_as = binding
    lines = [imported, f"{referred_to_as}.admit"]

    Scenario() \
        .given(sources := {THE_MITIGATOR_S_WRITE: _a_module_reading(*lines)}) \
        .when(lambda: the_admissions_made_outside_the_walk(sources)) \
        .then(_these_admissions_are_refused([(THE_MITIGATOR_S_WRITE, len(lines))]))


@pytest.mark.unit
def test_the_policy_reached_two_dots_up_from_a_subpackage_is_refused() -> None:
    # Each leading dot climbs one package, so two from a module of a subpackage
    # land on the policy's package as surely as one does from beside it.
    deeper = "mitigation.kinds.flags"

    Scenario() \
        .given(sources := {deeper: _a_module_reading("from ..autonomy import admit")}) \
        .when(lambda: the_admissions_made_outside_the_walk(sources)) \
        .then(_these_admissions_are_refused([(deeper, 1)]))


@pytest.mark.unit
@pytest.mark.parametrize("module", ["orchestrator.walk.mitigating", "apps.worker.assembling",
                                    "mitigation.autonomy"])
def test_the_walk_its_root_and_the_policy_may_make_an_admission(module: str) -> None:
    # The walk asks the policy, at the gate and again as the action is taken;
    # the worker's root binds it into what the walk is handed; the policy is
    # where `admit` is written.
    Scenario() \
        .given(sources := {module: _a_module_reading("from mitigation.autonomy import admit")}) \
        .when(lambda: the_admissions_made_outside_the_walk(sources)) \
        .then(_these_admissions_are_refused([]))


@pytest.mark.unit
@pytest.mark.parametrize("module", ["apps.web", "apps.workers"])
def test_another_root_may_not_make_an_admission(module: str) -> None:
    # The worker's root, and nothing else of `apps`: the web process admitting
    # an action would be a change made outside any walk. A root named like the
    # worker's is not the worker's.
    Scenario() \
        .given(sources := {module: _a_module_reading("from mitigation.autonomy import admit")}) \
        .when(lambda: the_admissions_made_outside_the_walk(sources)) \
        .then(_these_admissions_are_refused([(module, 1)]))


# The autonomy contract, mirroring the one the root `pyproject.toml` declares:
# the walk, the Mitigator and the worker's root may reach the policy, and
# nobody else.
AN_AUTONOMY_CONTRACT = {
    "name": "only the walk, the worker's root and the Mitigator reach the autonomy policy",
    "type": "forbidden",
    "source_modules": ["*"],
    "forbidden_modules": ["mitigation.autonomy"],
    "ignore_imports": ["orchestrator.** -> mitigation.autonomy",
                       "mitigation.** -> mitigation.autonomy",
                       "apps.worker.** -> mitigation.autonomy"]
}
# The policy the contract forbids, and a suite importing a type from it.
THE_AUTONOMY_POLICY = "mitigation.autonomy"
IMPORTING_THE_POLICY = "from mitigation.autonomy import Admitted"
# A suite of a module the contract does not allow the policy.
A_SUITE_OF_THE_PAGES = "web_pages_test.test_pages"


@pytest.mark.unit
@pytest.mark.parametrize("suite", ["orchestrator_test.walk.test_gating",
                                   "mitigation_test.test_autonomy",
                                   "apps_test.worker.test_assembling"])
def test_a_suite_of_a_module_the_contract_allows_may_import_the_policy(suite: str) -> None:
    # A test of a module does what that module may: the walk's suite asks the
    # policy, the Mitigator's tests it, and the worker's root's binds it.
    Scenario() \
        .given(suites := {suite: _a_module_reading(IMPORTING_THE_POLICY)}) \
        .when(lambda: the_suites_reaching_past(AN_AUTONOMY_CONTRACT, suites)) \
        .then(_these_suite_imports_are_refused([]))


@pytest.mark.unit
@pytest.mark.parametrize("reaching", [
    pytest.param([IMPORTING_THE_POLICY], id="a-name-from-it"),
    pytest.param(["import mitigation.autonomy"], id="by-path"),
    pytest.param(["from mitigation import autonomy"], id="from-the-package"),
    pytest.param(["def testing() -> None:", f"    {IMPORTING_THE_POLICY}"], id="deferred")
])
def test_a_suite_of_a_module_the_contract_does_not_allow_importing_the_policy_is_refused(
    reaching: list[str]
) -> None:
    # import-linter never sees a suite, which is in no `root_packages`, so a web
    # page's test could lean on the policy with every contract green. Refused
    # however it is spelled, and at the line that spells it.
    Scenario() \
        .given(suites := {A_SUITE_OF_THE_PAGES: _a_module_reading(*reaching)}) \
        .when(lambda: the_suites_reaching_past(AN_AUTONOMY_CONTRACT, suites)) \
        .then(_these_suite_imports_are_refused(
            [(A_SUITE_OF_THE_PAGES, len(reaching), THE_AUTONOMY_POLICY)]))


@pytest.mark.unit
@pytest.mark.parametrize("suite", ["tests.e2e.test_withdrawing_an_incident",
                                   "scripts.record_incident",
                                   "apps_test.test_schema"])
def test_a_suite_of_no_module_or_of_another_root_is_refused(suite: str) -> None:
    # The root suites and the scripts test no module, so they are allowed
    # nothing; and of `apps`, the worker's root alone may reach the policy.
    Scenario() \
        .given(suites := {suite: _a_module_reading(IMPORTING_THE_POLICY)}) \
        .when(lambda: the_suites_reaching_past(AN_AUTONOMY_CONTRACT, suites)) \
        .then(_these_suite_imports_are_refused([(suite, 1, THE_AUTONOMY_POLICY)]))


@pytest.mark.unit
def test_a_suite_of_a_module_only_named_like_an_allowed_one_is_refused() -> None:
    # The allowance is the module and what is beneath it, never one whose name
    # merely begins the same way.
    named_like_the_mitigator_s = "mitigation_contract_test.test_action"

    Scenario() \
        .given(suites := {named_like_the_mitigator_s: _a_module_reading(IMPORTING_THE_POLICY)}) \
        .when(lambda: the_suites_reaching_past(AN_AUTONOMY_CONTRACT, suites)) \
        .then(_these_suite_imports_are_refused(
            [(named_like_the_mitigator_s, 1, THE_AUTONOMY_POLICY)]))


@pytest.mark.unit
def test_a_relative_import_in_a_suite_resolves_within_the_suite_s_own_package() -> None:
    # One dot from a web page's test is a module beside it, whatever it is
    # called - not the Mitigator's policy.
    Scenario() \
        .given(suites := {A_SUITE_OF_THE_PAGES: _a_module_reading(
            "from .autonomy import Admitted")}) \
        .when(lambda: the_suites_reaching_past(AN_AUTONOMY_CONTRACT, suites)) \
        .then(_these_suite_imports_are_refused([]))


@pytest.mark.unit
def test_the_mitigator_s_front_door_is_not_the_policy() -> None:
    # The contract forbids the policy, not the package it sits in: any suite
    # may name an action by the Mitigator's front door.
    Scenario() \
        .given(suites := {A_SUITE_OF_THE_PAGES: _a_module_reading(
            "from mitigation import Action")}) \
        .when(lambda: the_suites_reaching_past(AN_AUTONOMY_CONTRACT, suites)) \
        .then(_these_suite_imports_are_refused([]))


@pytest.mark.unit
def test_an_allowance_naming_a_module_bare_allows_nothing_beneath_it() -> None:
    # import-linter reads a bare importer as that module alone, so a suite -
    # always a file beneath its module - is allowed nothing by it.
    a_contract = {**AN_AUTONOMY_CONTRACT,
                  "ignore_imports": [f"orchestrator -> {THE_AUTONOMY_POLICY}"]}
    a_suite_of_the_walk = "orchestrator_test.test_walking"

    Scenario() \
        .given(suites := {a_suite_of_the_walk: _a_module_reading(IMPORTING_THE_POLICY)}) \
        .when(lambda: the_suites_reaching_past(a_contract, suites)) \
        .then(_these_suite_imports_are_refused(
            [(a_suite_of_the_walk, 1, THE_AUTONOMY_POLICY)]))


# An allowance of one name beneath the walk's package, as import-linter reads
# `*`, against `**`'s any number.
AN_ALLOWANCE_ONE_NAME_DOWN = {**AN_AUTONOMY_CONTRACT,
                              "ignore_imports": [f"orchestrator.* -> {THE_AUTONOMY_POLICY}"]}


@pytest.mark.unit
def test_an_allowance_with_one_star_allows_a_suite_one_name_beneath_its_module() -> None:
    # `*` stands for one name, so a test beside the walk's modules is inside it.
    one_name_down = "orchestrator_test.test_walking"

    Scenario() \
        .given(suites := {one_name_down: _a_module_reading(IMPORTING_THE_POLICY)}) \
        .when(lambda: the_suites_reaching_past(AN_ALLOWANCE_ONE_NAME_DOWN, suites)) \
        .then(_these_suite_imports_are_refused([]))


@pytest.mark.unit
def test_an_allowance_with_one_star_refuses_a_suite_two_names_beneath_its_module() -> None:
    # One name and no more: a suite two packages down is outside `orchestrator.*`.
    two_names_down = "orchestrator_test.walk.test_gating"

    Scenario() \
        .given(suites := {two_names_down: _a_module_reading(IMPORTING_THE_POLICY)}) \
        .when(lambda: the_suites_reaching_past(AN_ALLOWANCE_ONE_NAME_DOWN, suites)) \
        .then(_these_suite_imports_are_refused(
            [(two_names_down, 1, THE_AUTONOMY_POLICY)]))


@pytest.mark.unit
def test_a_double_importing_the_policy_is_refused() -> None:
    # A double is in no `root_packages` either, and stands in for a vendor, not
    # for the walk: nothing it does needs an admission.
    a_double_s_module = "slack_double.serving"

    Scenario() \
        .given(sources := {a_double_s_module: _a_module_reading(IMPORTING_THE_POLICY)}) \
        .when(lambda: the_suites_reaching_past(AN_AUTONOMY_CONTRACT, sources)) \
        .then(_these_suite_imports_are_refused([(a_double_s_module, 1, THE_AUTONOMY_POLICY)]))


@pytest.mark.unit
@pytest.mark.parametrize(("path", "module"), [
    pytest.param("modules/orchestrator/tests/orchestrator_test/walk/test_gating.py",
                 "orchestrator_test.walk.test_gating", id="a-module-s-suite"),
    pytest.param("test_support/slack_double/src/slack_double/serving.py",
                 "slack_double.serving", id="a-double-s-code"),
    pytest.param("test_support/argus_testkit/src/argus_testkit/__init__.py",
                 "argus_testkit.__init__", id="a-testkit-s-export-list"),
    pytest.param("tests/e2e/test_withdrawing_an_incident.py",
                 "tests.e2e.test_withdrawing_an_incident", id="the-root-suites"),
    pytest.param("scripts/record_incident.py", "scripts.record_incident", id="a-script")
])
def test_a_file_is_named_as_it_is_imported(path: str, module: str) -> None:
    # The name says whose file it is and what a relative import in it means, so
    # it is counted from the package's own root - a suite's under `tests/`, a
    # double's under `src/` - and from the repository's for the rest.
    Scenario() \
        .given(a_path := PurePosixPath(path)) \
        .when(lambda: the_module_named_by(a_path)) \
        .then(the_answer_was(module))


# A workspace of three packages: one that offers a function by the name of the
# module holding it, a port with its adapter in a package of its own, and a
# record with a package of tables beneath it.
A_WORKSPACE = {
    "incident_cost.__init__": "from incident_cost.responder_cost import responder_cost\n",
    "incident_cost.responder_cost": "def responder_cost() -> None: ...\n",
    "incident_cost.estimating": "",
    "code_host.__init__": "from code_host.port import CodeHostReads\n",
    "code_host.port": "class CodeHostReads: ...\n",
    "code_host.github.__init__": "from code_host.github.reading import GitHubReads\n",
    "code_host.github.reading": "class GitHubReads: ...\n",
    "incident_record.__init__": "",
    "incident_record.repository.__init__": "",
    "incident_record.repository.runs": "",
    "incident_record.repository.rows.__init__": "",
    "incident_record.repository.rows.reading": ""
}
# The adapter, and any one module of the tables.
THE_ADAPTER = "code_host.github"
EVERY_TABLE = "incident_record.repository.*"
SOME_DOORS = {THE_ADAPTER, EVERY_TABLE}
# A module of the first package that is no door, and the packages that name it.
NO_DOOR = "incident_cost.estimating"
A_SHIPPED_MODULE = "web_pages.pages"
A_SUITE = "web_pages_test.test_pages"


@pytest.mark.unit
@pytest.mark.parametrize("reaching", [
    pytest.param(["from incident_cost.estimating import estimate_loss"], id="a-name-from-it"),
    pytest.param(["import incident_cost.estimating"], id="by-path"),
    pytest.param(["import incident_cost.estimating as estimating"], id="under-another-name"),
    pytest.param(["from incident_cost import estimating"], id="from-the-package"),
    pytest.param(["def costing() -> None:", "    from incident_cost import estimating"],
                 id="deferred")
])
def test_a_shipped_module_naming_another_package_s_module_is_reported(
    reaching: list[str]
) -> None:
    # The import the rule exists for, however it is spelled and at the line that
    # spells it: the module is its package's own, with no line written to say so.
    Scenario() \
        .given(shipped := {**A_WORKSPACE, A_SHIPPED_MODULE: _a_module_reading(*reaching)}) \
        .when(lambda: the_modules_reached_past_their_doors(shipped, {}, SOME_DOORS)) \
        .then(_these_are_reported_past_a_door([(A_SHIPPED_MODULE, len(reaching), NO_DOOR)]))


@pytest.mark.unit
@pytest.mark.parametrize("importer", [
    pytest.param(A_SUITE, id="another-package-s-suite"),
    pytest.param("tests.integration.test_costing", id="the-root-suites"),
    pytest.param("revenue_source_double.serving", id="a-double"),
    pytest.param("scripts.record_incident", id="a-script")
])
def test_a_file_that_does_not_ship_is_held_to_the_doors_too(importer: str) -> None:
    # import-linter sees none of these, so the rule reads them itself.
    Scenario() \
        .given(suites := {importer: _a_module_reading("from incident_cost import estimating")}) \
        .when(lambda: the_modules_reached_past_their_doors(A_WORKSPACE, suites, SOME_DOORS)) \
        .then(_these_are_reported_past_a_door([(importer, 1, NO_DOOR)]))


@pytest.mark.unit
@pytest.mark.parametrize("importer", [
    pytest.param("incident_cost.pricing", id="its-own-module"),
    pytest.param("incident_cost_test.test_estimating", id="its-own-suite")
])
def test_a_package_and_its_own_suite_may_name_its_modules(importer: str) -> None:
    Scenario() \
        .given(suites := {importer: _a_module_reading("from incident_cost import estimating")}) \
        .when(lambda: the_modules_reached_past_their_doors(A_WORKSPACE, suites, SOME_DOORS)) \
        .then(_these_are_reported_past_a_door([]))


@pytest.mark.unit
def test_what_a_package_offers_by_the_name_of_its_module_is_not_the_module() -> None:
    # `incident_cost` binds the name to a function, which is what an importer
    # gets; import-linter reads the same line as importing the module.
    Scenario() \
        .given(suites := {A_SUITE: _a_module_reading(
            "from incident_cost import responder_cost")}) \
        .when(lambda: the_modules_reached_past_their_doors(A_WORKSPACE, suites, SOME_DOORS)) \
        .then(_these_are_reported_past_a_door([]))


@pytest.mark.unit
@pytest.mark.parametrize("reaching", [
    pytest.param("from code_host import CodeHostReads", id="the-package-itself"),
    pytest.param("from code_host.github import GitHubReads", id="a-door"),
    pytest.param("from code_host import github", id="a-door-from-its-package"),
    pytest.param("from incident_record.repository import runs", id="any-one-module-under-one"),
    pytest.param("from argus_testkit.assertions import all_of", id="a-package-that-is-not-held"),
    pytest.param("from collections.abc import Mapping", id="the-standard-library")
])
def test_a_package_reached_through_its_front_or_a_door_passes(reaching: str) -> None:
    Scenario() \
        .given(suites := {A_SUITE: _a_module_reading(reaching)}) \
        .when(lambda: the_modules_reached_past_their_doors(A_WORKSPACE, suites, SOME_DOORS)) \
        .then(_these_are_reported_past_a_door([]))


@pytest.mark.unit
@pytest.mark.parametrize(("reaching", "reached"), [
    pytest.param("from code_host.github.reading import GitHubReads",
                 "code_host.github.reading", id="beneath-a-door"),
    pytest.param("from incident_record.repository.rows import reading",
                 "incident_record.repository.rows.reading", id="two-names-under-a-starred-one"),
    pytest.param("import incident_record.repository",
                 "incident_record.repository", id="the-package-a-star-is-under")
])
def test_a_door_opens_no_module_but_its_own(reaching: str, reached: str) -> None:
    # A door is that module alone, and a starred one any one module directly
    # under its package - neither what is beneath nor the package above.
    Scenario() \
        .given(suites := {A_SUITE: _a_module_reading(reaching)}) \
        .when(lambda: the_modules_reached_past_their_doors(A_WORKSPACE, suites, SOME_DOORS)) \
        .then(_these_are_reported_past_a_door([(A_SUITE, 1, reached)]))


@pytest.mark.unit
@pytest.mark.parametrize(("importer", "unused"), [
    pytest.param(A_SHIPPED_MODULE, [EVERY_TABLE], id="named-by-another-package"),
    pytest.param(A_SUITE, [EVERY_TABLE], id="named-by-another-package-s-suite"),
    pytest.param("code_host_test.test_github", [THE_ADAPTER, EVERY_TABLE],
                 id="named-by-its-own-suite-alone")
])
def test_a_door_nobody_outside_its_package_goes_through_is_reported(
    importer: str, unused: list[str]
) -> None:
    # A door says another package needs the module; its own suite never needed
    # one.
    Scenario() \
        .given(suites := {importer: _a_module_reading(
            "from code_host.github import GitHubReads")}) \
        .when(lambda: the_doors_nobody_uses(A_WORKSPACE, suites, SOME_DOORS)) \
        .then(the_answer_was(unused))


@pytest.mark.unit
def test_a_starred_door_is_used_by_whoever_names_one_module_under_it() -> None:
    Scenario() \
        .given(suites := {A_SUITE: _a_module_reading(
            "from incident_record.repository import runs")}) \
        .when(lambda: the_doors_nobody_uses(A_WORKSPACE, suites, {EVERY_TABLE})) \
        .then(the_answer_was([]))


# A map as the workspace's is written: a bullet about one package, one about two,
# an indented one about a double, and one about neither that names a package.
A_MAP = """# Workspace map

- `modules/<name>/` - each is an independent package.
- `modules/anomaly/` - reads what `modules/core/` holds.
- `modules/log_source/` and `modules/cache_store/` - two ports.
- `tests/` - beside `modules/mitigation/`.
  - `test_support/slack_double/` - a stand-in.
"""
ENTERED = ["modules/anomaly", "modules/cache_store", "modules/log_source",
           "test_support/slack_double"]


@pytest.mark.unit
def test_every_package_a_bullet_begins_with_has_an_entry() -> None:
    Scenario() \
        .given(packages := ENTERED) \
        .when(lambda: the_packages_without_an_entry(packages, A_MAP)) \
        .then(the_answer_was([]))


@pytest.mark.unit
@pytest.mark.parametrize("package", [
    pytest.param("modules/narration", id="named-nowhere"),
    pytest.param("modules/core", id="spoken-of-in-another-s-entry"),
    pytest.param("modules/mitigation", id="spoken-of-in-a-bullet-about-no-package")
])
def test_a_package_no_bullet_begins_with_has_no_entry(package: str) -> None:
    # A mention is not an entry: nobody reading it learns what the package is for.
    Scenario() \
        .given(packages := [*ENTERED, package]) \
        .when(lambda: the_packages_without_an_entry(packages, A_MAP)) \
        .then(the_answer_was([package]))


@pytest.mark.unit
def test_an_entry_whose_package_is_gone_is_reported() -> None:
    gone, *still_there = ENTERED

    Scenario() \
        .given(packages := still_there) \
        .when(lambda: the_entries_without_a_package(packages, A_MAP)) \
        .then(the_answer_was([gone]))


@pytest.mark.unit
def test_an_entry_whose_package_is_there_is_not_reported() -> None:
    Scenario() \
        .given(packages := ENTERED) \
        .when(lambda: the_entries_without_a_package(packages, A_MAP)) \
        .then(the_answer_was([]))


# The layers as the contract writes them, from the highest down: one package alone,
# two that may import one another, and two that may not.
SOME_LAYERS = ["apps", "narration : postmortem_rendering", "code_host | log_source", "core"]
EVERY_PACKAGE_PLACED = ["apps", "code_host", "core", "log_source", "narration",
                        "postmortem_rendering"]


@pytest.mark.unit
def test_every_package_a_layer_names_is_in_one() -> None:
    Scenario() \
        .given(packages := EVERY_PACKAGE_PLACED) \
        .when(lambda: the_packages_in_no_layer(SOME_LAYERS, packages)) \
        .then(the_answer_was([]))


@pytest.mark.unit
def test_a_package_no_layer_names_is_reported() -> None:
    # The contract says nothing of a package it does not name, so one left out may
    # import anything, and nothing says so.
    a_new_package = "pay_band_source"

    Scenario() \
        .given(packages := [*EVERY_PACKAGE_PLACED, a_new_package]) \
        .when(lambda: the_packages_in_no_layer(SOME_LAYERS, packages)) \
        .then(the_answer_was([a_new_package]))


@pytest.mark.unit
def test_packages_that_depend_on_one_another_in_a_circle_are_reported() -> None:
    # Three of one layer, where each may import another. The circle is none of
    # their imports alone, so the layers pass it.
    Scenario() \
        .given(dependencies := {"narration": {"postmortem_rendering", "core"},
                                "postmortem_rendering": {"grounded_writing"},
                                "grounded_writing": {"narration"},
                                "core": set()}) \
        .when(lambda: a_circle_among(dependencies)) \
        .then(_it_goes_round(dependencies))


@pytest.mark.unit
def test_packages_that_depend_on_one_another_in_one_direction_are_not_a_circle() -> None:
    # Two ways down to one package are not a way round.
    Scenario() \
        .given(dependencies := {"apps": {"narration", "postmortem_rendering"},
                                "postmortem_rendering": {"narration"},
                                "narration": set[str]()}) \
        .when(lambda: a_circle_among(dependencies)) \
        .then(the_answer_was([]))


# The read tier's root, which builds every adapter's read side, and a shipped
# library standing where one that built a write side for itself would be.
THE_READ_TIER_S_ROOT = "apps.read_mcp"
A_LIBRARY_OF_THE_READ_TIER = "read_mcp_server.deployments"
# Each adapter's write side as its own module spells it, and the read side
# written beside it.
EVERY_WRITE_SIDE = [
    pytest.param("deployment_platform.argocd", "ArgoCd", id="argo-cd"),
    pytest.param("deployment_platform.argocd", "ArgoCdSettings", id="argo-cd-settings"),
    pytest.param("flag_provider.unleash", "Unleash", id="unleash"),
    pytest.param("flag_provider.unleash", "UnleashSettings", id="unleash-settings"),
    pytest.param("code_host.github", "GitHub", id="github"),
    pytest.param("code_host.github", "GitHubSettings", id="github-settings"),
    pytest.param("code_host.github.settings", "GitHubSettings", id="github-settings-at-home")
]
EVERY_READ_SIDE = [
    pytest.param("deployment_platform.argocd", "ArgoCdReads", id="argo-cd"),
    pytest.param("deployment_platform.argocd", "ArgoCdReadSettings", id="argo-cd-settings"),
    pytest.param("code_host.github", "GitHubReads", id="github"),
    pytest.param("code_host.github", "GitHubReadSettings", id="github-settings")
]


@pytest.mark.unit
@pytest.mark.parametrize(("home", "write_side"), EVERY_WRITE_SIDE)
@pytest.mark.parametrize("module", [THE_READ_TIER_S_ROOT, A_LIBRARY_OF_THE_READ_TIER])
def test_a_write_side_named_outside_the_write_tier_is_refused(
    module: str, home: str, write_side: str
) -> None:
    # The read tier holding a class that writes, or the credential that does,
    # is the one line between it and a rollback - whatever its port is typed as.
    Scenario() \
        .given(sources := {module: _a_module_reading(f"from {home} import {write_side}")}) \
        .when(lambda: the_write_sides_named_outside_the_write_tier(sources)) \
        .then(_these_write_sides_are_refused([(module, 1)]))


@pytest.mark.unit
@pytest.mark.parametrize("reaching", [
    pytest.param(["from deployment_platform.argocd import ArgoCdReads, ArgoCd as Platform"],
                 id="renamed"),
    pytest.param(["from deployment_platform.argocd import *"], id="everything"),
    pytest.param(["def building() -> None:", "    from deployment_platform.argocd import ArgoCd"],
                 id="deferred")
])
def test_a_write_side_imported_under_any_spelling_is_refused(reaching: list[str]) -> None:
    # Refused however it is spelled, and at the line that spells it.
    Scenario() \
        .given(sources := {THE_READ_TIER_S_ROOT: _a_module_reading(*reaching)}) \
        .when(lambda: the_write_sides_named_outside_the_write_tier(sources)) \
        .then(_these_write_sides_are_refused([(THE_READ_TIER_S_ROOT, len(reaching))]))


@pytest.mark.unit
@pytest.mark.parametrize(("imported", "referred_to"), [
    pytest.param("import deployment_platform.argocd", "deployment_platform.argocd.ArgoCd",
                 id="by-path"),
    pytest.param("import deployment_platform.argocd as argo", "argo.ArgoCd", id="aliased"),
    pytest.param("from deployment_platform import argocd", "argocd.ArgoCd",
                 id="from-the-package"),
    pytest.param("import deployment_platform", "deployment_platform.argocd.ArgoCd",
                 id="through-the-package"),
    pytest.param("import code_host.github.hosting", "code_host.github.hosting.GitHub",
                 id="through-a-module-of-the-adapter"),
    pytest.param("from code_host.github import hosting", "hosting.GitHub",
                 id="from-the-adapter")
])
def test_a_write_side_referred_to_on_its_module_is_refused(imported: str,
                                                           referred_to: str) -> None:
    # The import alone names no write side; a reference to it does, on the
    # line after it.
    lines = [imported, referred_to]

    Scenario() \
        .given(sources := {THE_READ_TIER_S_ROOT: _a_module_reading(*lines)}) \
        .when(lambda: the_write_sides_named_outside_the_write_tier(sources)) \
        .then(_these_write_sides_are_refused([(THE_READ_TIER_S_ROOT, len(lines))]))


# A module beside an adapter in its own package, which is not the adapter.
A_SIBLING_OF_THE_ADAPTER = "deployment_platform.reading"


@pytest.mark.unit
@pytest.mark.parametrize("reaching", [
    pytest.param(["from .argocd import ArgoCd"], id="imported"),
    pytest.param(["from . import argocd", "argocd.ArgoCd"], id="referred-to-on-its-module")
])
def test_a_write_side_reached_relatively_from_beside_its_adapter_is_refused(
    reaching: list[str]
) -> None:
    # A relative import resolves against the module that writes it, so a
    # sibling of the adapter reaches the write side with one dot.
    Scenario() \
        .given(sources := {A_SIBLING_OF_THE_ADAPTER: _a_module_reading(*reaching)}) \
        .when(lambda: the_write_sides_named_outside_the_write_tier(sources)) \
        .then(_these_write_sides_are_refused([(A_SIBLING_OF_THE_ADAPTER, len(reaching))]))


@pytest.mark.unit
@pytest.mark.parametrize(("home", "read_side"), EVERY_READ_SIDE)
def test_the_read_tier_naming_a_read_side_passes(home: str, read_side: str) -> None:
    # The read side is what the read tier's root is there to build.
    Scenario() \
        .given(sources := {THE_READ_TIER_S_ROOT: _a_module_reading(
            f"from {home} import {read_side}")}) \
        .when(lambda: the_write_sides_named_outside_the_write_tier(sources)) \
        .then(_these_write_sides_are_refused([]))


@pytest.mark.unit
@pytest.mark.parametrize(("home", "write_side"), EVERY_WRITE_SIDE)
def test_the_write_tier_s_root_may_name_every_write_side(home: str, write_side: str) -> None:
    # The write tier's root builds every adapter's write side.
    Scenario() \
        .given(sources := {"apps.write_mcp": _a_module_reading(
            f"from {home} import {write_side}")}) \
        .when(lambda: the_write_sides_named_outside_the_write_tier(sources)) \
        .then(_these_write_sides_are_refused([]))


@pytest.mark.unit
@pytest.mark.parametrize(("module", "home", "write_side"), [
    pytest.param("deployment_platform.argocd", "deployment_platform.argocd", "ArgoCd",
                 id="argo-cd"),
    pytest.param("flag_provider.unleash", "flag_provider.unleash", "UnleashSettings",
                 id="unleash"),
    # A module of the adapter's package that is not where the write side is
    # written: the branch a fix is committed to is made under the token that
    # pushes.
    pytest.param("code_host.github.branching", "code_host.github.settings", "GitHubSettings",
                 id="github")
])
def test_an_adapter_may_name_its_own_write_side(module: str, home: str, write_side: str) -> None:
    Scenario() \
        .given(sources := {module: _a_module_reading(f"from {home} import {write_side}")}) \
        .when(lambda: the_write_sides_named_outside_the_write_tier(sources)) \
        .then(_these_write_sides_are_refused([]))


@pytest.mark.unit
@pytest.mark.parametrize("module", ["apps.write_mcp_tools", "deployment_platform.argocd_tools"])
def test_a_module_named_like_an_allowed_one_is_not_it(module: str) -> None:
    # The allowance is the module and what is beneath it, never one whose name
    # merely begins the same way.
    Scenario() \
        .given(sources := {module: _a_module_reading(
            "from deployment_platform.argocd import ArgoCd")}) \
        .when(lambda: the_write_sides_named_outside_the_write_tier(sources)) \
        .then(_these_write_sides_are_refused([(module, 1)]))


# A port that holds a write side built on its read side, an adapter answering each,
# and the list that names the write one.
A_PLATFORM_S_PORT = """
class PlatformReads(Protocol):
    def history(self, service: str) -> str: ...

class PlatformWrites(PlatformReads, Protocol):
    def make(self, change: str) -> str: ...
"""
AN_ADAPTER_OF_BOTH_SIDES = """
class FluxReads:
    def history(self, service: str) -> str: ...

class Flux(FluxReads):
    def make(self, change: str) -> str: ...
"""
A_PLATFORM_WITH_ITS_ADAPTER = {"platform.port": A_PLATFORM_S_PORT,
                               "platform.flux.hosting": AN_ADAPTER_OF_BOTH_SIDES}
THE_WRITE_PORT = "platform.PlatformWrites"
NOTHING_LISTED: dict[str, frozenset[str]] = {}
NO_PORT_LEFT_OUT: frozenset[str] = frozenset()


@pytest.mark.unit
def test_an_adapter_answering_a_write_port_and_on_no_list_is_reported() -> None:
    # By the methods it has, one of them from what it is built on: it names no port,
    # and the read side beside it is refused nowhere.
    Scenario() \
        .given(sources := A_PLATFORM_WITH_ITS_ADAPTER) \
        .when(lambda: the_write_sides_on_no_list(sources, NOTHING_LISTED, NO_PORT_LEFT_OUT)) \
        .then(the_answer_was([("platform.flux.hosting", "Flux", THE_WRITE_PORT)]))


@pytest.mark.unit
@pytest.mark.parametrize(("listed", "left_out"), [
    pytest.param({"platform.flux": frozenset({"Flux"})}, NO_PORT_LEFT_OUT, id="it-is-listed"),
    pytest.param(NOTHING_LISTED, frozenset({THE_WRITE_PORT}), id="no-tier-holds-its-port")
])
def test_an_adapter_answering_a_write_port_is_accepted_where_somebody_said_so(
    listed: dict[str, frozenset[str]], left_out: frozenset[str]
) -> None:
    Scenario() \
        .given(sources := A_PLATFORM_WITH_ITS_ADAPTER) \
        .when(lambda: the_write_sides_on_no_list(sources, listed, left_out)) \
        .then(the_answer_was([]))


@pytest.mark.unit
def test_a_listed_write_side_that_is_gone_is_reported() -> None:
    # The adapter was replaced: the old name refuses nothing, and the one that took
    # its place is held by nothing.
    a_port_no_adapter_answers = "platform.QueueWrites"

    Scenario() \
        .given(sources := A_PLATFORM_WITH_ITS_ADAPTER) \
        .when(lambda: the_stale_write_sides(
            sources,
            {"platform.flux": frozenset({"Flux"}), "platform.argocd": frozenset({"ArgoCd"})},
            frozenset({THE_WRITE_PORT, a_port_no_adapter_answers})
        )) \
        .then(the_answer_was(["platform.QueueWrites", "platform.argocd.ArgoCd"]))


# A library the walk runs, standing where a module reading the environment for
# itself would be one.
A_LIBRARY = "orchestrator.worker"

# A vendor's adapter declaring its settings on the kernel's base for an
# adapter's, as every adapter does - which is how the rule learns the class
# reads the environment.
SLACK_S_ADAPTER = "chat_platform.slack"
SLACK_S_SETTINGS = (
    "from core import AdapterSettings",
    "class SlackSettings(AdapterSettings):",
    "    slack_bot_token: str = ''"
)

# The kernel's base itself, declared on `BaseSettings`.
THE_KERNEL_S_BASE = ("from pydantic_settings import BaseSettings",
                     "class DeclaredSettings(BaseSettings): ...",
                     "class AdapterSettings(DeclaredSettings): ...")


@pytest.mark.unit
@pytest.mark.parametrize(("reading", "refused_on"), [
    pytest.param(("from postgres import connect_from_env",
                  "holding = connect_from_env()"), [1, 2],
                 id="a-connection-opened"),
    pytest.param(("from postgres import Connections, connect_from_env",
                  "def take(connections: Connections = connect_from_env) -> None: ..."), [1, 2],
                 id="a-connection-as-a-default"),
    pytest.param(("import os",
                  "clock = os.environ.get('SOME_CLOCK')"), [2],
                 id="the-environment-itself"),
    pytest.param(("from os import getenv",
                  "clock = getenv('SOME_CLOCK')"), [1, 2],
                 id="one-variable"),
    pytest.param(("import os",
                  "clock = os.environb.get(b'SOME_CLOCK')"), [2],
                 id="the-environment-as-bytes"),
    pytest.param(("from os import getenvb",
                  "clock = getenvb(b'SOME_CLOCK')"), [1, 2],
                 id="one-variable-as-bytes"),
    pytest.param(("from chat_platform.slack import SlackSettings",
                  "slack = SlackSettings()"), [2],
                 id="a-vendor-s-settings-from-nothing"),
    pytest.param(("from chat_platform.slack import SlackSettings",
                  "slack = SlackSettings(slack_bot_token=token)"), [2],
                 id="a-vendor-s-settings-from-some-values"),
    pytest.param(("from chat_platform.slack import SlackSettings",
                  "slack: SlackSettings = Field(default_factory=SlackSettings)"), [2],
                 id="a-vendor-s-settings-as-a-default-factory"),
    pytest.param(("from chat_platform.slack import SlackSettings",
                  "slack: Annotated[SlackSettings, Field(default_factory=SlackSettings)]"), [2],
                 id="a-default-factory-inside-an-annotation"),
    pytest.param(("from chat_platform.slack import SlackSettings",
                  "def route(slack: Annotated[SlackSettings, Depends(SlackSettings)])"
                  " -> None: ..."),
                 [2],
                 id="a-dependency-inside-an-annotation"),
    pytest.param(("from chat_platform.slack import SlackSettings as Chat",
                  "slack = Chat()"), [2],
                 id="a-vendor-s-settings-under-another-name"),
    pytest.param(("from chat_platform import slack",
                  "settings = slack.SlackSettings()"), [2],
                 id="a-vendor-s-settings-through-its-module")
])
def test_a_library_reading_the_environment_is_refused(reading: tuple[str, ...],
                                                      refused_on: list[int]) -> None:
    # A service locator, whichever way it is reached: what the library read is
    # invisible to the root that started the process, and a test that wants
    # another value has to change the environment to say so. A settings class
    # handed some of its fields reads every other one from there.
    Scenario() \
        .given(sources := {A_LIBRARY: _a_module_reading(*reading),
                           SLACK_S_ADAPTER: _a_module_reading(*SLACK_S_SETTINGS),
                           "core.config": _a_module_reading(*THE_KERNEL_S_BASE)}) \
        .when(lambda: the_environment_read_outside_a_root(sources)) \
        .then(_the_reads_refused_are_on_lines(refused_on))


@pytest.mark.unit
def test_settings_declared_on_another_settings_class_are_found_however_far_down() -> None:
    # Both tiers' settings sit on the code host's, which sit on the kernel's
    # base: each is read from the environment as surely as the base is.
    Scenario() \
        .given(sources := {
            "core.config": _a_module_reading(*THE_KERNEL_S_BASE),
            "code_host.github.settings": _a_module_reading(
                "from core import AdapterSettings",
                "class GitHubApiSettings(AdapterSettings): ...",
                "class GitHubSettings(GitHubApiSettings): ..."),
            A_LIBRARY: _a_module_reading(
                "from code_host.github import GitHubSettings",
                "github = GitHubSettings(github_token=token)")
        }) \
        .when(lambda: the_environment_read_outside_a_root(sources)) \
        .then(_the_reads_refused_are_on_lines([2]))


@pytest.mark.unit
@pytest.mark.parametrize("declaring", [
    pytest.param(("import core", "class GitHubSettings(core.AdapterSettings): ..."),
                 id="its-base-through-its-module"),
    pytest.param(("from core import AdapterSettings as Base", "class GitHubSettings(Base): ..."),
                 id="its-base-under-another-name")
])
def test_a_settings_class_is_found_however_its_base_is_named(declaring: tuple[str, str]) -> None:
    Scenario() \
        .given(sources := {
            "core.config": _a_module_reading(*THE_KERNEL_S_BASE),
            "code_host.github.settings": _a_module_reading(*declaring),
            A_LIBRARY: _a_module_reading(
                "from code_host.github import GitHubSettings",
                "github = GitHubSettings()")
        }) \
        .when(lambda: the_environment_read_outside_a_root(sources)) \
        .then(_the_reads_refused_are_on_lines([2]))


@pytest.mark.unit
def test_a_settings_class_named_to_say_what_something_is_passes() -> None:
    # An adapter is handed its settings and names their type; a class declared
    # on another names it as its base, a generic one as the bound or the
    # default of what it is handed, and an alias as what it stands for. None of
    # them reads anything.
    Scenario() \
        .given(sources := {
            SLACK_S_ADAPTER: _a_module_reading(
                *SLACK_S_SETTINGS,
                "class SlackDeliverySettings(SlackSettings): ...",
                "def slack_from(settings: SlackSettings) -> SlackSettings | None: ...",
                "held: SlackSettings | None = None",
                "def route(slack: Annotated[SlackSettings, 'some metadata']) -> None: ...",
                "class SlackClient[S: SlackSettings]: ...",
                "def posting[S: (SlackSettings, SlackDeliverySettings)](settings: S) -> S: ...",
                "class SlackPoster[S: SlackSettings = SlackDeliverySettings]: ...",
                "def calling[**P = [SlackSettings]]() -> None: ...",
                "class SlackBatch[*Ts = *tuple[SlackSettings, ...]]: ...",
                "type EitherSlack = SlackSettings | SlackDeliverySettings"),
            "core.config": _a_module_reading(*THE_KERNEL_S_BASE)
        }) \
        .when(lambda: the_environment_read_outside_a_root(sources)) \
        .then(_the_reads_refused_are_on_lines([]))


@pytest.mark.unit
def test_a_library_building_a_value_from_settings_it_was_handed_passes() -> None:
    # A value that is not a settings class is read from nowhere: what it holds
    # came from whoever called, and the root is where that was read.
    Scenario() \
        .given(sources := {
            "core.config": _a_module_reading(*THE_KERNEL_S_BASE),
            "web_deliveries.pushes": _a_module_reading(
                "from dataclasses import dataclass",
                "@dataclass(frozen=True)",
                "class WatchedRepository: ..."),
            A_LIBRARY: _a_module_reading(
                "from web_deliveries.pushes import WatchedRepository",
                "watched = WatchedRepository(repository=repository, target=target)")
        }) \
        .when(lambda: the_environment_read_outside_a_root(sources)) \
        .then(_the_reads_refused_are_on_lines([]))


@pytest.mark.unit
@pytest.mark.parametrize("module", ["apps.web", "apps.worker.process"])
def test_a_root_may_read_the_environment(module: str) -> None:
    Scenario() \
        .given(sources := {
            module: _a_module_reading(
                "from postgres import connect_from_env",
                "from chat_platform.slack import SlackSettings",
                "connection, slack = connect_from_env(), SlackSettings()"),
            SLACK_S_ADAPTER: _a_module_reading(*SLACK_S_SETTINGS),
            "core.config": _a_module_reading(*THE_KERNEL_S_BASE)
        }) \
        .when(lambda: the_environment_read_outside_a_root(sources)) \
        .then(_the_reads_refused_are_on_lines([]))


@pytest.mark.unit
@pytest.mark.parametrize("module", ["postgres.__init__", "postgres.db", "postgres.migrations.env"])
def test_where_a_reader_is_defined_it_may_name_itself(module: str) -> None:
    # The database defines the one reader there is and exports it, and nothing
    # hands Alembic's own entry script a parameter.
    Scenario() \
        .given(sources := {module: _a_module_reading(
            "from postgres.db import connect_from_env",
            "connection = connect_from_env()")}) \
        .when(lambda: the_environment_read_outside_a_root(sources)) \
        .then(_the_reads_refused_are_on_lines([]))


@pytest.mark.unit
def test_the_clock_the_stack_runs_on_may_be_named_by_the_environment() -> None:
    # Named once, on first use: every module's timestamps read it, and the root
    # asking for it first thing is what makes that use the process's start.
    Scenario() \
        .given(sources := {"core.timestamps": _a_module_reading(
            "import os",
            "def the_clock() -> Clock:",
            "    return the_clock_named_by(os.environ)")}) \
        .when(lambda: the_environment_read_outside_a_root(sources)) \
        .then(_the_reads_refused_are_on_lines([]))


@pytest.mark.unit
def test_a_module_named_like_a_root_is_not_one() -> None:
    # `apps` and beneath it, and not a package whose name merely begins so.
    Scenario() \
        .given(sources := {"appsy.web": _a_module_reading(
            "from postgres import connect_from_env")}) \
        .when(lambda: the_environment_read_outside_a_root(sources)) \
        .then(_the_reads_refused_are_on_lines([1]))


# The kernel's bases, as every module's settings and every adapter's are declared
# on them, and its front door, which they are imported through.
THE_KERNEL_S_BASES = ("from pydantic_settings import BaseSettings",
                      "class DeclaredSettings(BaseSettings): ...",
                      "class AdapterSettings(DeclaredSettings): ...")
THE_KERNEL_S_FRONT_DOOR = "from core.config import AdapterSettings, DeclaredSettings"

# A module's own settings, declaring one variable of Argus's own.
A_MODULE_S_SETTINGS = "orchestrator.worker"
RUN_SETTINGS = ("from core import DeclaredSettings",
                "class RunSettings(DeclaredSettings):",
                "    run_attempts: int = 3")

# The module the second declaration is in, for the cases where there is one.
ANOTHER_MODULE = "mitigation.settings"

# The variable both declare, and the first declaration of it.
RUN_ATTEMPTS = "RUN_ATTEMPTS"
THE_RUN_S_DECLARATION = (A_MODULE_S_SETTINGS, 3, "RunSettings.run_attempts")


@pytest.mark.unit
@pytest.mark.parametrize(("declaring", "declared_on", "field"), [
    pytest.param(("from core import DeclaredSettings",
                  "class RetrySettings(DeclaredSettings):",
                  "    run_attempts: int = 3"), 3, "RetrySettings.run_attempts",
                 id="the-same-field"),
    # A vendor's setting another package declares too, which the kernel's
    # settings repeating an adapter's field is one case of.
    pytest.param(("from core import AdapterSettings",
                  "class QueueSettings(AdapterSettings):",
                  "    run_attempts: int = 3"), 3, "QueueSettings.run_attempts",
                 id="an-adapter-s-field-another-package-declares"),
    pytest.param(("from core import AdapterSettings",
                  "class QueueSettings(AdapterSettings):",
                  "    model_config = SettingsConfigDict(env_prefix='RUN_')",
                  "    attempts: int = 3"), 4, "QueueSettings.attempts",
                 id="behind-its-class-s-prefix"),
    pytest.param(("from core import AdapterSettings",
                  "PREFIX: Final = 'RUN_'",
                  "class QueueSettings(AdapterSettings):",
                  "    model_config = SettingsConfigDict(env_prefix=PREFIX)",
                  "    attempts: int = 3"), 5, "QueueSettings.attempts",
                 id="behind-a-prefix-its-module-names"),
    pytest.param(("from core import AdapterSettings",
                  "class QueueSettings(AdapterSettings):",
                  "    model_config = {'env_prefix': 'RUN_'}",
                  "    attempts: int = 3"), 4, "QueueSettings.attempts",
                 id="behind-a-prefix-in-a-dict"),
    pytest.param(("from core import AdapterSettings",
                  "class QueueSettings(AdapterSettings, env_prefix='RUN_'):",
                  "    attempts: int = 3"), 3, "QueueSettings.attempts",
                 id="behind-a-prefix-as-a-class-keyword"),
    pytest.param(("from core import AdapterSettings",
                  "class QueueSettings(AdapterSettings):",
                  "    model_config = SettingsConfigDict(env_prefix='RUN_')",
                  "class QueueWriteSettings(QueueSettings):",
                  "    attempts: int = 3"), 5, "QueueWriteSettings.attempts",
                 id="behind-a-base-s-prefix"),
    # pydantic merges its bases' configurations in order, the later over the
    # earlier, and a base saying no prefix says `BaseSettings`' own.
    pytest.param(("from core import AdapterSettings",
                  "class QueueSettings(AdapterSettings):",
                  "    model_config = SettingsConfigDict(env_prefix='RUN_')",
                  "class RetrySettings(AdapterSettings): ...",
                  "class RetryQueueSettings(RetrySettings, QueueSettings):",
                  "    attempts: int = 3"), 6, "RetryQueueSettings.attempts",
                 id="behind-the-later-base-s-prefix"),
    pytest.param(("from core import AdapterSettings",
                  "class QueueSettings(AdapterSettings):",
                  "    attempts: int = 3",
                  "class RunQueueSettings(QueueSettings):",
                  "    model_config = SettingsConfigDict(env_prefix='RUN_')"),
                 3, "RunQueueSettings.attempts",
                 id="inherited-behind-a-prefix-of-its-own"),
    pytest.param(("from core import DeclaredSettings",
                  "class RetrySettings(DeclaredSettings):",
                  "    tries: int = Field(default=3, validation_alias='RUN_ATTEMPTS')"),
                 3, "RetrySettings.tries",
                 id="by-a-name-of-its-own"),
    pytest.param(("from core import DeclaredSettings",
                  "ATTEMPTS: Final = 'run_attempts'",
                  "class RetrySettings(DeclaredSettings):",
                  "    tries: int = Field(default=3, alias=ATTEMPTS)"), 4, "RetrySettings.tries",
                 id="by-a-name-its-module-names-in-another-case"),
    pytest.param(("from core import DeclaredSettings",
                  "class RetrySettings(DeclaredSettings):",
                  "    tries: int = Field(default=3, alias='RETRY_TRIES',"
                  " validation_alias='RUN_ATTEMPTS')"), 3, "RetrySettings.tries",
                 id="by-its-validation-alias-over-its-alias"),
    pytest.param(("from core import DeclaredSettings",
                  "class RetrySettings(DeclaredSettings):",
                  "    tries: int = Field(default=3,"
                  " validation_alias=AliasChoices('RETRY_TRIES', 'RUN_ATTEMPTS'))"),
                 3, "RetrySettings.tries",
                 id="by-any-of-its-alias-choices"),
    pytest.param(("from core import DeclaredSettings",
                  "class RetrySettings(DeclaredSettings):",
                  "    tries: int = Field(default=3,"
                  " validation_alias=AliasChoices('RETRY_TRIES', AliasPath('RUN_ATTEMPTS', 0)))"),
                 3, "RetrySettings.tries",
                 id="by-the-first-step-of-an-alias-path-among-its-choices"),
    # A lone path is read by each of its strings, not by its first alone.
    pytest.param(("from core import DeclaredSettings",
                  "class RetrySettings(DeclaredSettings):",
                  "    tries: int = Field(default=3,"
                  " validation_alias=AliasPath('RETRY', 'RUN_ATTEMPTS', 0))"),
                 3, "RetrySettings.tries",
                 id="by-any-step-of-a-lone-alias-path"),
    pytest.param(("from core import DeclaredSettings",
                  "class RetrySettings(DeclaredSettings):",
                  "    tries: Annotated[int, Field(alias='RUN_ATTEMPTS')] = 3"),
                 3, "RetrySettings.tries",
                 id="by-an-alias-in-its-annotation"),
    pytest.param(("from core import DeclaredSettings",
                  "class RetrySettings(DeclaredSettings):",
                  "    model_config = SettingsConfigDict(env_prefix='RETRY_')",
                  "    tries: int = Field(default=3, alias='RUN_ATTEMPTS')"),
                 4, "RetrySettings.tries",
                 id="by-an-alias-read-bare-behind-a-prefix"),
    pytest.param(("from core import DeclaredSettings",
                  "from mitigation.names import PREFIX",
                  "class RetrySettings(DeclaredSettings):",
                  "    model_config = SettingsConfigDict(env_prefix=PREFIX)",
                  "    tries: int = Field(default=3, alias='RUN_ATTEMPTS')"),
                 5, "RetrySettings.tries",
                 id="by-an-alias-whatever-a-prefix-it-cannot-read"),
    pytest.param(("from core import DeclaredSettings",
                  "class RetrySettings(DeclaredSettings):",
                  "    model_config = SettingsConfigDict(env_prefix='RUN_',"
                  " env_prefix_target='all')",
                  "    tries: int = Field(default=3, alias='ATTEMPTS')"),
                 4, "RetrySettings.tries",
                 id="by-an-alias-behind-the-prefix-its-target-puts-there"),
    pytest.param(("from core import DeclaredSettings",
                  "class RetrySettings(DeclaredSettings):",
                  "    model_config = SettingsConfigDict(populate_by_name=True)",
                  "    run_attempts: int = Field(default=3, alias='RETRY_TRIES')"),
                 4, "RetrySettings.run_attempts",
                 id="by-its-field-s-name-too-where-populated-by-name")
])
def test_a_variable_two_settings_classes_declare_is_reported(
    declaring: tuple[str, ...], declared_on: int, field: str
) -> None:
    # One variable, two declarations: two places to default it, constrain it
    # and describe it, and nothing saying which one a process read. Compared
    # by the name pydantic-settings reads, whatever its case.
    Scenario() \
        .given(sources := _a_workspace_declaring(*declaring)) \
        .when(lambda: the_variables_declared_twice(sources)) \
        .then(the_answer_was({RUN_ATTEMPTS: [(ANOTHER_MODULE, declared_on, field),
                                             THE_RUN_S_DECLARATION]}))


@pytest.mark.unit
@pytest.mark.parametrize("declaring", [
    pytest.param(("from core import DeclaredSettings",
                  "class RetrySettings(DeclaredSettings):",
                  "    model_config = SettingsConfigDict(env_prefix='MITIGATION_')",
                  "    run_attempts: int = 3"),
                 id="the-same-field-behind-another-prefix"),
    pytest.param(("from core import AdapterSettings",
                  "class QueueSettings(AdapterSettings):",
                  "    model_config = SettingsConfigDict(env_prefix='RUN_')",
                  "class RetrySettings(AdapterSettings): ...",
                  "class QueueRetrySettings(QueueSettings, RetrySettings):",
                  "    attempts: int = 3"),
                 id="not-behind-an-earlier-base-s-prefix"),
    pytest.param(("from orchestrator.worker import RunSettings",
                  "class RetrySettings(RunSettings):",
                  "    tries: int = 3"),
                 id="a-field-it-inherits"),
    pytest.param(("from core import DeclaredSettings",
                  "class RetrySettings(DeclaredSettings):",
                  "    run_attempts: int = Field(default=3, alias='RETRY_TRIES')"),
                 id="not-by-its-field-s-name-once-it-names-its-own"),
    pytest.param(("from core import DeclaredSettings",
                  "class RetrySettings(DeclaredSettings):",
                  "    tries: int = Field(default=3, alias='RUN_ATTEMPTS',"
                  " validation_alias='RETRY_TRIES')"),
                 id="not-by-an-alias-its-validation-alias-overrides"),
    pytest.param(("from core import DeclaredSettings",
                  "class RetrySettings(DeclaredSettings):",
                  "    _run_attempts: int = 3",
                  "    run_attempts_seen: ClassVar[int] = 3",
                  "    model_config = SettingsConfigDict(env_file='.env')"),
                 id="nothing-that-is-a-field"),
    pytest.param(("from pydantic import BaseModel",
                  "class Retry(BaseModel):",
                  "    run_attempts: int = 3"),
                 id="a-class-read-from-nowhere")
])
def test_a_variable_declared_once_is_not_reported(declaring: tuple[str, ...]) -> None:
    # A field inherited by its base's name is the base's one declaration, and
    # a name pydantic-settings does not read is no variable.
    Scenario() \
        .given(sources := _a_workspace_declaring(*declaring)) \
        .when(lambda: the_variables_declared_twice(sources)) \
        .then(the_answer_was({}))


@pytest.mark.unit
def test_settings_classes_of_one_name_are_told_apart_by_their_module() -> None:
    # A class named like another in another module is another class: its
    # prefix is not the other's, whichever module is read last.
    Scenario() \
        .given(sources := {
            **_a_workspace_declaring("from core import DeclaredSettings",
                                     "class RetrySettings(DeclaredSettings): ...",
                                     "class SlackRetrySettings(RetrySettings):",
                                     "    run_attempts: int = 3"),
            "web_pages.retrying": _a_module_reading(
                "from core import DeclaredSettings",
                "class RetrySettings(DeclaredSettings):",
                "    model_config = SettingsConfigDict(env_prefix='WEB_')")
        }) \
        .when(lambda: the_variables_declared_twice(sources)) \
        .then(the_answer_was({RUN_ATTEMPTS: [(ANOTHER_MODULE, 4, "SlackRetrySettings.run_attempts"),
                                             THE_RUN_S_DECLARATION]}))


@pytest.mark.unit
@pytest.mark.parametrize(("declaring", "unread"), [
    pytest.param(("from core import DeclaredSettings",
                  "from mitigation.names import ATTEMPTS",
                  "class RetrySettings(DeclaredSettings):",
                  "    run_attempts: int = Field(default=3, validation_alias=ATTEMPTS)"),
                 (4, "RetrySettings.run_attempts: validation_alias=ATTEMPTS"),
                 id="an-alias-another-module-names"),
    pytest.param(("from core import DeclaredSettings",
                  "class RetrySettings(DeclaredSettings):",
                  "    run_attempts: int = Field(default=3, alias='RETRY_' + 'TRIES')"),
                 (3, "RetrySettings.run_attempts: alias='RETRY_' + 'TRIES'"),
                 id="an-alias-worked-out"),
    pytest.param(("from core import DeclaredSettings",
                  "from mitigation.names import ATTEMPTS",
                  "class RetrySettings(DeclaredSettings):",
                  "    run_attempts: int = Field(default=3,"
                  " validation_alias=AliasChoices('RETRY_TRIES', ATTEMPTS))"),
                 (4, "RetrySettings.run_attempts:"
                     " validation_alias=AliasChoices('RETRY_TRIES', ATTEMPTS)"),
                 id="an-alias-choice-another-module-names"),
    pytest.param(("from core import DeclaredSettings",
                  "class RetrySettings(DeclaredSettings):",
                  "    run_attempts: int = Field(default=3, **ALIASED)"),
                 (3, "RetrySettings.run_attempts: **ALIASED"),
                 id="a-field-spreading-what-it-is-told"),
    pytest.param(("from core import DeclaredSettings",
                  "from mitigation.names import PREFIX",
                  "class RetrySettings(DeclaredSettings):",
                  "    model_config = SettingsConfigDict(env_prefix=PREFIX)",
                  "    run_attempts: int = 3"),
                 (4, "RetrySettings.model_config: SettingsConfigDict(env_prefix=PREFIX)"),
                 id="a-prefix-another-module-names"),
    pytest.param(("from core import DeclaredSettings",
                  "from mitigation.names import PREFIX",
                  "class RetrySettings(DeclaredSettings, env_prefix=PREFIX):",
                  "    run_attempts: int = 3"),
                 (3, "RetrySettings(env_prefix=PREFIX)"),
                 id="a-prefix-as-a-class-keyword-another-module-names"),
    pytest.param(("from core import DeclaredSettings",
                  "class RetrySettings(DeclaredSettings):",
                  "    model_config = RETRY_CONFIGURATION",
                  "    run_attempts: int = 3"),
                 (3, "RetrySettings.model_config: RETRY_CONFIGURATION"),
                 id="a-configuration-held-elsewhere"),
    pytest.param(("from core import DeclaredSettings",
                  "class RetrySettings(DeclaredSettings):",
                  "    model_config = {**RETRY_CONFIGURATION}",
                  "    run_attempts: int = 3"),
                 (3, "RetrySettings.model_config: {**RETRY_CONFIGURATION}"),
                 id="a-configuration-spreading-another"),
    pytest.param(("from core import DeclaredSettings",
                  "class RetrySettings(DeclaredSettings):",
                  "    model_config = SettingsConfigDict(alias_generator=str.upper)",
                  "    run_attempts: int = 3"),
                 (3, "RetrySettings.model_config: SettingsConfigDict(alias_generator=str.upper)"),
                 id="an-alias-generator"),
    pytest.param(("from core import DeclaredSettings",
                  "class RetrySettings(RunSettings):",
                  "    run_attempts: int = 3"),
                 (2, "RetrySettings(RunSettings)"),
                 id="a-base-it-never-imported")
])
def test_a_name_that_cannot_be_worked_out_is_reported_and_never_guessed(
    declaring: tuple[str, ...], unread: tuple[int, str]
) -> None:
    # Each field is the run's: guessed by its field's name and no prefix, it
    # would be reported as declared twice, and with any other guess it could as
    # surely be missed.
    Scenario() \
        .given(sources := _a_workspace_declaring(*declaring)) \
        .when(lambda: (the_variables_declared_twice(sources),
                       the_variable_names_not_worked_out(sources))) \
        .then(the_answer_was(({}, [(ANOTHER_MODULE, *unread)])))


# A variable no settings class declares - `RUN_ATTEMPTS` misspelt - and where
# a configuration names it.
A_MISSPELT_VARIABLE = "RUN_ATEMPTS"
SOME_ENV_FILE = "compose/some.env"
SOME_COMPOSE_FILE = "docker-compose.some.yml"

# A variable no settings class declares that something else reads, as an
# allowance names it.
READ_BY_ANOTHER = "POSTGRES_USER"


@pytest.mark.unit
@pytest.mark.parametrize(("path", "configuring", "named_on"), [
    pytest.param(SOME_ENV_FILE, ("RUN_ATEMPTS=3",), 1,
                 id="assigned-in-an-env-file"),
    pytest.param(SOME_ENV_FILE, ("# How often a run is tried.", "#RUN_ATEMPTS=3"), 2,
                 id="commented-out-in-an-env-file"),
    pytest.param(SOME_ENV_FILE, ("# RUN_ATEMPTS=3",), 1,
                 id="commented-out-behind-a-space"),
    pytest.param(SOME_COMPOSE_FILE, ("services:",
                                     "  worker:",
                                     "    environment:",
                                     "      RUN_ATEMPTS: '3'"), 4,
                 id="in-a-container-s-environment"),
    pytest.param(SOME_COMPOSE_FILE, ("services:",
                                     "  worker:",
                                     "    environment:",
                                     "      - RUN_ATEMPTS=3"), 4,
                 id="in-an-environment-written-as-a-list"),
    pytest.param(SOME_COMPOSE_FILE, ("x-runs: &runs",
                                     "  RUN_ATEMPTS: '3'",
                                     "services:",
                                     "  worker:",
                                     "    environment: *runs"), 2,
                 id="in-an-anchor-an-environment-is"),
    pytest.param(SOME_COMPOSE_FILE, ("x-runs: &runs",
                                     "  RUN_ATEMPTS: '3'",
                                     "x-declared: &declared",
                                     "  RUN_ATTEMPTS: '3'",
                                     "services:",
                                     "  worker:",
                                     "    environment:",
                                     "      <<: [*declared, *runs]"), 2,
                 id="in-an-anchor-an-environment-merges")
])
def test_a_variable_the_configuration_names_and_nothing_declares_is_reported(
    path: str, configuring: tuple[str, ...], named_on: int
) -> None:
    # pydantic-settings ignores a variable no class declares, so a misspelt one
    # is a setting a deployment believes it made, silently left at its default.
    Scenario() \
        .given(sources := _a_workspace_declaring(),
               configured := {path: _a_module_reading(*configuring)}) \
        .when(lambda: the_variables_nothing_declares(sources, configured, frozenset())) \
        .then(the_answer_was([(path, named_on, A_MISSPELT_VARIABLE)]))


@pytest.mark.unit
def test_a_compose_file_is_read_by_its_suffix_and_any_other_as_an_env_file() -> None:
    # The same line means different things in each: an assignment in an env
    # file, and nothing at all in a compose file outside a container's
    # environment.
    Scenario() \
        .given(configured := {
            SOME_ENV_FILE: _a_module_reading("RUN_ATTEMPTS=3"),
            SOME_COMPOSE_FILE: _a_module_reading("# RUN_ATTEMPTS=3",
                                                 "services:",
                                                 "  worker:",
                                                 "    environment:",
                                                 "      RUN_ATTEMPTS: '3'")
        }) \
        .when(lambda: the_variables_configured(configured)) \
        .then(the_answer_was([(SOME_ENV_FILE, 1, RUN_ATTEMPTS),
                              (SOME_COMPOSE_FILE, 5, RUN_ATTEMPTS)]))


@pytest.mark.unit
@pytest.mark.parametrize(("path", "configuring"), [
    pytest.param(SOME_ENV_FILE, ("RUN_ATTEMPTS=3",),
                 id="a-declared-variable"),
    pytest.param(SOME_ENV_FILE, ("run_attempts=3",),
                 id="a-declared-variable-in-another-case"),
    pytest.param(SOME_ENV_FILE, ("POSTGRES_USER=argus",),
                 id="a-variable-another-reads"),
    pytest.param(SOME_ENV_FILE, ("# Say how often a run is tried, as RUN_ATEMPTS says.",),
                 id="prose-naming-a-variable"),
    pytest.param(SOME_COMPOSE_FILE, ("services:",
                                     "  worker:",
                                     "    image: argus/worker",
                                     "    build:",
                                     "      args:",
                                     "        RUN_ATEMPTS: '3'",
                                     "    environment:",
                                     "      - POSTGRES_USER=http://somewhere:5432"),
                 id="a-key-outside-an-environment"),
    pytest.param(SOME_COMPOSE_FILE, ("x-runs: &runs",
                                     "  RUN_ATEMPTS: '3'",
                                     "services:",
                                     "  worker:",
                                     "    <<: *runs"),
                 id="an-anchor-no-environment-is")
])
def test_what_a_settings_class_declares_another_reads_or_is_no_variable_is_not_reported(
    path: str, configuring: tuple[str, ...]
) -> None:
    # Declared by the name pydantic-settings reads, whatever its case; read by
    # something that is no settings class, and said so; or never a variable.
    Scenario() \
        .given(sources := _a_workspace_declaring(),
               configured := {path: _a_module_reading(*configuring)}) \
        .when(lambda: the_variables_nothing_declares(sources, configured,
                                                     frozenset({READ_BY_ANOTHER}))) \
        .then(the_answer_was([]))


@pytest.mark.unit
@pytest.mark.parametrize(("configuring", "loaded"), [
    pytest.param(("services:", "  worker:", "    env_file: compose/stack.env"),
                 ["compose/stack.env"], id="one-path"),
    pytest.param(("services:", "  worker:", "    env_file: [.env, compose/stack.env]"),
                 [".env", "compose/stack.env"], id="a-list-in-a-line"),
    pytest.param(("services:", "  worker:", "    env_file:", "      - .env",
                  "      - compose/stack.env"),
                 [".env", "compose/stack.env"], id="a-list"),
    pytest.param(("services:", "  worker:", "    env_file:", "      - path: compose/stack.env",
                  "        required: false"),
                 ["compose/stack.env"], id="a-list-of-paths"),
    pytest.param(("include:", "  - path:", "      - docker-compose.yml",
                  "    env_file: compose/stack.env"),
                 ["compose/stack.env"], id="beside-an-include")
])
def test_each_env_file_a_compose_file_loads_is_found(configuring: tuple[str, ...],
                                                     loaded: list[str]) -> None:
    # What an env file a stack loads names is configured as surely as what its
    # compose file names, so each is read beside it.
    Scenario() \
        .given(compose := _a_module_reading(*configuring)) \
        .when(lambda: the_env_files_loaded_by(compose)) \
        .then(the_answer_was(loaded))


@pytest.mark.unit
@pytest.mark.parametrize(("configuring", "declaring", "stale"), [
    pytest.param(("POSTGRES_USER=argus",), (), [],
                 id="still-named"),
    pytest.param(("RUN_ATTEMPTS=3",), (), [READ_BY_ANOTHER],
                 id="named-by-nothing"),
    pytest.param(("POSTGRES_USER=argus",),
                 ("from core import AdapterSettings",
                  "class PostgresSettings(AdapterSettings):",
                  "    postgres_user: str = 'argus'"), [READ_BY_ANOTHER],
                 id="declared-by-a-settings-class")
])
def test_an_allowance_for_a_variable_nothing_needs_is_stale(
    configuring: tuple[str, ...], declaring: tuple[str, ...], stale: list[str]
) -> None:
    # An allowance outliving its reason would let a misspelling of the variable
    # it names pass unsaid - or say a declared variable is read by another.
    Scenario() \
        .given(sources := _a_workspace_declaring(*declaring),
               configured := {SOME_ENV_FILE: _a_module_reading(*configuring)}) \
        .when(lambda: the_stale_configured_allowances(sources, configured,
                                                      frozenset({READ_BY_ANOTHER}))) \
        .then(the_answer_was(stale))


# A module allowed to read the environment, as the database's connection is.
AN_ALLOWED_READER = "postgres.db"


@pytest.mark.unit
@pytest.mark.parametrize(("sources", "stale"), [
    pytest.param({AN_ALLOWED_READER: "def connect_from_env() -> None: ..."}, [],
                 id="still-reading"),
    pytest.param({AN_ALLOWED_READER: "def connect(url: str) -> None: ..."}, [AN_ALLOWED_READER],
                 id="reading-nothing"),
    pytest.param({}, [AN_ALLOWED_READER],
                 id="not-there")
])
def test_an_allowance_to_read_that_nothing_uses_is_stale(sources: dict[str, str],
                                                         stale: list[str]) -> None:
    # Each allowance covers its whole module, so one outliving its reason would
    # let a read back in there without anybody deciding it should.
    Scenario() \
        .given(sources) \
        .when(lambda: the_stale_readers(sources, {AN_ALLOWED_READER})) \
        .then(the_answer_was(stale))


# The chat platform as a module of `apps.adapters` chooses it, its settings given
# their port's name where they are imported, and a second module that may take
# them from there.
THE_CHAT_S_CHOICE = "apps.adapters.chat"
THE_SETTINGS_RENAMED = "from chat_platform.slack import SlackSettings as ChatSettings"
ANOTHER_S_CHOICE = "apps.adapters.oncall"

# What several processes wait for as they start, which chooses no vendor and is no
# root either.
A_SHARED_START = "apps.starting.database"


@pytest.mark.unit
@pytest.mark.parametrize(("choosing", "reported_on"), [
    pytest.param((THE_SETTINGS_RENAMED, "chosen = slack_from(ChatSettings())"), [2],
                 id="settings-built"),
    pytest.param((THE_SETTINGS_RENAMED, "def chosen(build=ChatSettings): ..."), [2],
                 id="settings-left-to-be-built"),
    # An assignment is a use, which is why the import is what renames them.
    pytest.param(("from chat_platform.slack import SlackSettings",
                  "ChatSettings = SlackSettings"), [2], id="settings-renamed-by-assignment"),
    pytest.param(("import os", "url = os.environ['SLACK_BASE_URL']"), [2],
                 id="the-environment-itself"),
    pytest.param(("from postgres import connect_from_env", "held = connect_from_env()"), [1, 2],
                 id="a-connection")
])
def test_the_environment_read_where_roots_share_is_reported(
    choosing: tuple[str, ...], reported_on: list[int]
) -> None:
    # Beneath `apps`, and no root: what it read, nobody reading the root that
    # runs it would find.
    Scenario() \
        .given(sources := _a_choice_of_the_chat_platform(*choosing)) \
        .when(lambda: the_environment_read_where_roots_share(sources)) \
        .then(_the_reads_refused_are_on_lines(reported_on))


@pytest.mark.unit
def test_the_environment_read_where_starts_are_shared_is_reported() -> None:
    Scenario() \
        .given(sources := {A_SHARED_START: _a_module_reading(
            "import os", "pause = os.environ['POLL_SECONDS']")}) \
        .when(lambda: the_environment_read_where_roots_share(sources)) \
        .then(_the_reads_refused_are_on_lines([2]))


@pytest.mark.unit
def test_settings_one_choice_takes_from_another_are_known_by_the_name_it_gave_them() -> None:
    Scenario() \
        .given(sources := {**_a_choice_of_the_chat_platform(THE_SETTINGS_RENAMED),
                           ANOTHER_S_CHOICE: _a_module_reading(
                               f"from {THE_CHAT_S_CHOICE} import ChatSettings",
                               "settings = ChatSettings()")}) \
        .when(lambda: the_environment_read_where_roots_share(sources)) \
        .then(the_answer_was([(ANOTHER_S_CHOICE, 2, "ChatSettings")]))


@pytest.mark.unit
def test_a_choice_handed_its_settings_passes() -> None:
    # Named, exported and handed on: each says what the settings are, and the root
    # beside it is the one that reads them.
    Scenario() \
        .given(sources := {**_a_choice_of_the_chat_platform(
                               "from chat_platform import ChatPlatformReads",
                               THE_SETTINGS_RENAMED,
                               "__all__ = ['ChatSettings', 'the_platform']",
                               "def the_platform(settings: ChatSettings) -> ChatPlatformReads:",
                               "    return slack_from(settings)"),
                           "apps.web": _a_module_reading(
                               f"from {THE_CHAT_S_CHOICE} import ChatSettings, the_platform",
                               "chat = the_platform(ChatSettings())")}) \
        .when(lambda: the_environment_read_where_roots_share(sources)) \
        .then(_the_reads_refused_are_on_lines([]))


# The workspace's packages, as `root_packages` would name them for these cases.
THE_WORKSPACE = frozenset({"apps", "communication", "core", "orchestrator", "telemetry",
                           "web_deliveries", "web_pages", "web_serving"})

# The roots' own configuration, cut down to what a case is about: two base
# dependencies every root takes, and two processes' extras.
ROOTS = {
    "project": {
        "dependencies": ["argus-core", "argus-telemetry"],
        "optional-dependencies": {
            "web": ["argus-web_pages", "uvicorn[standard]>=0.30"],
            "worker": ["argus-core", "argus-orchestrator", "psycopg-pool>=3.2"]
        }
    }
}


@pytest.mark.unit
def test_a_process_installs_its_extra_the_base_and_the_roots() -> None:
    # Workspace packages by import name, and third parties left out: a
    # distribution's name is not its import name.
    Scenario() \
        .when(lambda: what_each_process_installs(ROOTS)) \
        .then(the_answer_was({"web": {"apps", "core", "telemetry", "web_pages"},
                              "worker": {"apps", "core", "telemetry", "orchestrator"}}))


@pytest.mark.unit
@pytest.mark.parametrize("requirement", ["argus-core", "argus-core[mcp,migrations]",
                                         "argus-core>=0.1", "argus-core ; python_version>'3'"])
def test_a_workspace_package_is_named_whatever_its_extras_and_version(requirement: str) -> None:
    Scenario() \
        .when(lambda: the_workspace_packages_named_by([requirement])) \
        .then(the_answer_was({"core"}))


@pytest.mark.unit
def test_a_root_importing_what_its_process_installs_passes() -> None:
    Scenario() \
        .given(a_graph := _a_graph_with(
            ("apps.web", "web_pages.pages"),
            ("apps.web", "telemetry"),
            ("apps.worker.process", "apps.worker.assembling"),
            ("apps.worker.assembling", "orchestrator.sources")
        )) \
        .when(lambda: the_processes_reaching_past_their_extra(
            a_graph, what_each_process_installs(ROOTS), THE_WORKSPACE)) \
        .then(_these_are_refused([]))


@pytest.mark.unit
def test_a_root_importing_what_another_process_installs_is_refused() -> None:
    # The failure the extras exist to prevent: the web process installing an
    # agent because its root reached for the walk.
    Scenario() \
        .given(a_graph := _a_graph_with(
            ("apps.web", "web_pages.pages"),
            ("apps.web", "orchestrator.entrypoint")
        )) \
        .when(lambda: the_processes_reaching_past_their_extra(
            a_graph, what_each_process_installs(ROOTS), THE_WORKSPACE)) \
        .then(_these_are_refused([("apps.web", "orchestrator")]))


@pytest.mark.unit
def test_a_root_whose_process_has_no_extra_is_refused_everything() -> None:
    # A process nobody can install: whatever it imports, nothing says it is
    # there.
    Scenario() \
        .given(a_graph := _a_graph_with(("apps.relay", "core"))) \
        .when(lambda: the_processes_reaching_past_their_extra(
            a_graph, what_each_process_installs(ROOTS), THE_WORKSPACE)) \
        .then(_these_are_refused([("apps.relay", "core")]))


@pytest.mark.unit
def test_a_root_importing_a_third_party_is_not_held_to_its_extra() -> None:
    # A distribution's name is not its import name, so the rule holds the
    # workspace's packages alone - which `root_packages` names, not the graph.
    Scenario() \
        .given(a_graph := _a_graph_with(("apps.web", "web_pages.pages"), ("apps.web", "uvicorn"))) \
        .when(lambda: the_processes_reaching_past_their_extra(
            a_graph, what_each_process_installs(ROOTS), THE_WORKSPACE)) \
        .then(_these_are_refused([]))


# Where the adapters several roots build are chosen, and two modules there: one that
# hands out what the walk alone installs, and one that every root may take.
A_CHOICE_OF_THE_WALK_S = "apps.adapters.walking"
ANOTHER_CHOICE = "apps.adapters.chat"


@pytest.mark.unit
@pytest.mark.parametrize("reaching", [
    pytest.param([("apps.web", A_CHOICE_OF_THE_WALK_S)], id="directly"),
    pytest.param([("apps.web", ANOTHER_CHOICE), (ANOTHER_CHOICE, A_CHOICE_OF_THE_WALK_S)],
                 id="through-another-choice"),
    pytest.param([("apps.web", ANOTHER_CHOICE), (ANOTHER_CHOICE, A_CHOICE_OF_THE_WALK_S),
                  (A_CHOICE_OF_THE_WALK_S, ANOTHER_CHOICE)],
                 id="through-two-that-import-each-other"),
    pytest.param([("apps.web", ANOTHER_CHOICE), ("apps.adapters", A_CHOICE_OF_THE_WALK_S)],
                 id="through-the-front-door-above-them"),
    pytest.param([("apps.web", f"{ANOTHER_CHOICE}.posting"),
                  (ANOTHER_CHOICE, A_CHOICE_OF_THE_WALK_S)],
                 id="through-a-front-door-further-down")
])
def test_a_process_running_a_choice_it_does_not_install_is_reported(
    reaching: list[tuple[str, str]]
) -> None:
    # The web process would start in the workspace, where everything is
    # installed, and fail in its image on an import its extra does not name.
    Scenario() \
        .given(a_graph := _a_graph_with(*reaching, (A_CHOICE_OF_THE_WALK_S, "orchestrator"))) \
        .when(lambda: the_extras_passed_where_roots_share(
            a_graph, what_each_process_installs(ROOTS), THE_WORKSPACE)) \
        .then(the_answer_was([("apps.web", A_CHOICE_OF_THE_WALK_S, "orchestrator")]))


@pytest.mark.unit
@pytest.mark.parametrize(("imports", "reported"), [
    pytest.param([("apps.web", A_SHARED_START), (A_SHARED_START, "orchestrator")],
                 ("apps.web", A_SHARED_START, "orchestrator"), id="itself"),
    pytest.param([("apps.web", A_SHARED_START), (A_SHARED_START, A_CHOICE_OF_THE_WALK_S),
                  (A_CHOICE_OF_THE_WALK_S, "orchestrator")],
                 ("apps.web", A_CHOICE_OF_THE_WALK_S, "orchestrator"),
                 id="through-the-choice-it-takes")
])
def test_a_process_sharing_a_start_it_does_not_install_is_reported(
    imports: list[tuple[str, str]], reported: tuple[str, str, str]
) -> None:
    Scenario() \
        .given(a_graph := _a_graph_with(*imports)) \
        .when(lambda: the_extras_passed_where_roots_share(
            a_graph, what_each_process_installs(ROOTS), THE_WORKSPACE)) \
        .then(the_answer_was([reported]))


@pytest.mark.unit
def test_a_root_with_no_extra_is_reported_for_everything_a_choice_imports() -> None:
    Scenario() \
        .given(a_graph := _a_graph_with(("apps.relay", ANOTHER_CHOICE), (ANOTHER_CHOICE, "core"))) \
        .when(lambda: the_extras_passed_where_roots_share(
            a_graph, what_each_process_installs(ROOTS), THE_WORKSPACE)) \
        .then(the_answer_was([("apps.relay", ANOTHER_CHOICE, "core")]))


@pytest.mark.unit
@pytest.mark.parametrize("imports", [
    pytest.param([("apps.worker.assembling", A_CHOICE_OF_THE_WALK_S),
                  (A_CHOICE_OF_THE_WALK_S, "orchestrator")], id="its-extra-installs-it"),
    pytest.param([("apps.web", ANOTHER_CHOICE), (ANOTHER_CHOICE, "telemetry")],
                 id="every-process-installs-it"),
    pytest.param([("apps.web", ANOTHER_CHOICE), (A_CHOICE_OF_THE_WALK_S, "orchestrator")],
                 id="a-choice-it-does-not-reach"),
    pytest.param([("apps.web", ANOTHER_CHOICE), (ANOTHER_CHOICE, "slack_sdk")],
                 id="a-third-party"),
    # Its own import, which the rule over the roots' own refuses already.
    pytest.param([("apps.web", "orchestrator")], id="no-choice-between")
])
def test_a_process_installing_every_choice_it_runs_passes(imports: list[tuple[str, str]]) -> None:
    Scenario() \
        .given(a_graph := _a_graph_with(*imports)) \
        .when(lambda: the_extras_passed_where_roots_share(
            a_graph, what_each_process_installs(ROOTS), THE_WORKSPACE)) \
        .then(the_answer_was([]))


@pytest.mark.unit
@pytest.mark.parametrize(("module", "refused"), [
    pytest.param("apps.adapters", [], id="where-adapters-are-chosen"),
    pytest.param(A_CHOICE_OF_THE_WALK_S, [], id="a-choice"),
    pytest.param("apps.starting", [], id="where-starts-are-shared"),
    pytest.param(A_SHARED_START, [], id="a-shared-start"),
    pytest.param("apps.adapters_of_ours", [("apps.adapters_of_ours", "orchestrator")],
                 id="a-root-only-named-like-one")
])
def test_what_roots_share_is_no_process(module: str, refused: list[tuple[str, ...]]) -> None:
    # It has no extra and never will: what it imports is held to each process
    # that runs it instead.
    Scenario() \
        .given(a_graph := _a_graph_with((module, "orchestrator"))) \
        .when(lambda: the_processes_reaching_past_their_extra(
            a_graph, what_each_process_installs(ROOTS), THE_WORKSPACE)) \
        .then(_these_are_refused(refused))


# A port's package, its one adapter, and the extra that installs the adapter's
# client, named for the vendor as the adapter is.
A_PORT_S_PACKAGE = "chat_platform"
ITS_ADAPTER = f"{A_PORT_S_PACKAGE}.slack"
ITS_ADAPTER_S_EXTRA = ("chat_platform", "slack")
THAT_EXTRA = "chat_platform[slack]"
THE_CLIENT = "slack_sdk"
THE_CLIENT_S_DISTRIBUTION = "slack-sdk>=3.27"


@pytest.mark.unit
@pytest.mark.parametrize(("requirement", "extras"), [
    pytest.param("argus-chat_platform[slack]", {("chat_platform", "slack")}, id="one"),
    pytest.param("argus-chat_platform[slack, teams]>=0.1",
                 {("chat_platform", "slack"), ("chat_platform", "teams")}, id="two"),
    pytest.param("argus-log_source[target-service]", {("log_source", "target_service")},
                 id="spelled-as-a-distribution-is"),
    pytest.param("argus-chat_platform", set(), id="none"),
    pytest.param("argus-chat_platform ; extra == 'x[y]'", set(), id="only-in-its-marker"),
    pytest.param("uvicorn[standard]>=0.30", set(), id="a-third-party-s")
])
def test_a_process_installs_the_extras_its_requirements_name(
    requirement: str, extras: set[tuple[str, str]]
) -> None:
    Scenario() \
        .given(roots := {"project": {"optional-dependencies": {"web": [requirement]}}}) \
        .when(lambda: the_extras_each_process_installs(roots)) \
        .then(the_answer_was({"web": extras}))


@pytest.mark.unit
def test_an_extra_every_root_takes_is_every_process_s() -> None:
    Scenario() \
        .given(roots := {"project": {"dependencies": ["argus-chat_platform[slack]"],
                                     "optional-dependencies": {"web": [], "worker": []}}}) \
        .when(lambda: the_extras_each_process_installs(roots)) \
        .then(the_answer_was({"web": {ITS_ADAPTER_S_EXTRA}, "worker": {ITS_ADAPTER_S_EXTRA}}))


@pytest.mark.unit
@pytest.mark.parametrize(("imports", "reported"), [
    pytest.param([("apps.web", ITS_ADAPTER)], ("apps.web", "apps.web", THAT_EXTRA),
                 id="its-root-builds-it"),
    pytest.param([("apps.web", ANOTHER_CHOICE), (ANOTHER_CHOICE, ITS_ADAPTER)],
                 ("apps.web", ANOTHER_CHOICE, THAT_EXTRA), id="a-choice-builds-it"),
    pytest.param([("apps.web", f"{ITS_ADAPTER}_settings")], ("apps.web", "apps.web", THAT_EXTRA),
                 id="another-module-of-the-adapter-s"),
    pytest.param([("apps.worker.assembling", ITS_ADAPTER)],
                 ("apps.worker.assembling", "apps.worker.assembling", THAT_EXTRA),
                 id="a-module-of-its-root-builds-it"),
    pytest.param([("apps.relay", ITS_ADAPTER)], ("apps.relay", "apps.relay", THAT_EXTRA),
                 id="a-process-that-installs-nothing")
])
def test_a_process_running_an_adapter_without_its_extra_is_reported(
    imports: list[tuple[str, str]], reported: tuple[str, str, str]
) -> None:
    # It would start in the workspace, where another process's extra installs the
    # client, and fail in its own image.
    Scenario() \
        .given(a_graph := _a_graph_with(*imports)) \
        .when(lambda: the_adapters_run_without_their_extra(
            a_graph, {"web": set(), "worker": set()}, _a_port_s_package())) \
        .then(the_answer_was([reported]))


@pytest.mark.unit
@pytest.mark.parametrize(("imports", "installed"), [
    pytest.param([("apps.web", ITS_ADAPTER)], {ITS_ADAPTER_S_EXTRA}, id="its-extra-is-named"),
    pytest.param([("apps.web", ANOTHER_CHOICE), (ANOTHER_CHOICE, ITS_ADAPTER)],
                 {ITS_ADAPTER_S_EXTRA}, id="its-extra-is-named-for-a-choice"),
    pytest.param([("apps.web", A_PORT_S_PACKAGE)], set(), id="the-port-alone"),
    pytest.param([("apps.web", "alert_source.grafana")], set(), id="an-adapter-with-no-client"),
    pytest.param([("apps.web", "core"), (ANOTHER_CHOICE, ITS_ADAPTER)], set(),
                 id="a-choice-it-does-not-reach")
])
def test_a_process_installing_the_client_of_every_adapter_it_runs_passes(
    imports: list[tuple[str, str]], installed: set[tuple[str, str]]
) -> None:
    Scenario() \
        .given(a_graph := _a_graph_with(*imports)) \
        .when(lambda: the_adapters_run_without_their_extra(
            a_graph, {"web": installed}, {**_a_port_s_package(), "alert_source": {}})) \
        .then(the_answer_was([]))


@pytest.mark.unit
@pytest.mark.parametrize("module", [
    pytest.param(f"{A_PORT_S_PACKAGE}.port", id="the-port"),
    pytest.param(A_PORT_S_PACKAGE, id="the-front-door"),
    pytest.param(f"{ITS_ADAPTER}ening", id="a-module-only-named-like-the-adapter"),
    pytest.param(f"{A_PORT_S_PACKAGE}.teams", id="another-adapter")
])
def test_a_module_importing_a_client_that_is_not_its_adapter_s_is_reported(module: str) -> None:
    # Whoever installs the port alone would fail on it, and nobody here would: the
    # workspace installs every extra.
    Scenario() \
        .given(a_graph := _a_graph_with((module, THE_CLIENT))) \
        .when(lambda: the_clients_imported_past_their_adapter(
            a_graph, _a_port_s_package(teams=("teams-sdk",)))) \
        .then(the_answer_was([(module, THE_CLIENT)]))


@pytest.mark.unit
@pytest.mark.parametrize(("module", "imported"), [
    pytest.param(ITS_ADAPTER, THE_CLIENT, id="the-adapter"),
    pytest.param(f"{ITS_ADAPTER}_posting", THE_CLIENT, id="a-module-of-the-adapter-s"),
    pytest.param(f"{ITS_ADAPTER}.posting", THE_CLIENT, id="a-module-beneath-the-adapter"),
    pytest.param(f"{A_PORT_S_PACKAGE}.port", "pydantic", id="what-the-port-is-written-in"),
    pytest.param("orchestrator", THE_CLIENT, id="a-module-of-another-package")
])
def test_a_client_imported_by_its_adapter_alone_passes(module: str, imported: str) -> None:
    Scenario() \
        .given(a_graph := _a_graph_with((module, imported))) \
        .when(lambda: the_clients_imported_past_their_adapter(a_graph, _a_port_s_package())) \
        .then(the_answer_was([]))


@pytest.mark.unit
def test_two_adapters_written_in_one_client_each_pass() -> None:
    Scenario() \
        .given(a_graph := _a_graph_with((ITS_ADAPTER, THE_CLIENT),
                                        (f"{A_PORT_S_PACKAGE}.teams", THE_CLIENT))) \
        .when(lambda: the_clients_imported_past_their_adapter(
            a_graph, _a_port_s_package(teams=(THE_CLIENT_S_DISTRIBUTION,)))) \
        .then(the_answer_was([]))


@pytest.mark.unit
def test_an_extra_naming_what_the_package_installs_anyway_is_reported() -> None:
    # Named in both, the client is installed with the port, and the extra holds
    # nothing back.
    Scenario() \
        .given(a_graph := _a_graph_with((ITS_ADAPTER, THE_CLIENT))) \
        .when(lambda: what_an_extra_does_not_hold_back(
            a_graph, _a_port_s_package(dependencies=(THE_CLIENT_S_DISTRIBUTION,)))) \
        .then(the_answer_was([(THAT_EXTRA, THE_CLIENT)]))


@pytest.mark.unit
def test_an_extra_naming_a_package_the_port_installs_with_an_extra_of_its_own_passes() -> None:
    # The port installs the package, and only the adapter what that extra brings.
    Scenario() \
        .given(a_graph := _a_graph_with((f"{A_PORT_S_PACKAGE}.teams", "http_applying"))) \
        .when(lambda: what_an_extra_does_not_hold_back(
            a_graph, _a_package(A_PORT_S_PACKAGE, dependencies=["argus-http_applying"],
                                extras={"teams": ["argus-http_applying[retrying]"]}))) \
        .then(the_answer_was([]))


@pytest.mark.unit
@pytest.mark.parametrize("importer", [
    pytest.param(f"{A_PORT_S_PACKAGE}.port", id="only-the-port-does"),
    pytest.param("orchestrator", id="only-another-package-does")
])
def test_an_extra_naming_what_its_adapter_does_not_import_is_reported(importer: str) -> None:
    Scenario() \
        .given(a_graph := _a_graph_with((ITS_ADAPTER, "core"), (importer, THE_CLIENT))) \
        .when(lambda: what_an_extra_does_not_hold_back(a_graph, _a_port_s_package())) \
        .then(the_answer_was([(THAT_EXTRA, THE_CLIENT)]))


@pytest.mark.unit
@pytest.mark.parametrize("importer", [
    pytest.param(ITS_ADAPTER, id="the-adapter"),
    pytest.param(f"{ITS_ADAPTER}_posting", id="a-module-of-the-adapter-s")
])
def test_an_extra_naming_what_its_adapter_alone_imports_passes(importer: str) -> None:
    Scenario() \
        .given(a_graph := _a_graph_with((importer, THE_CLIENT))) \
        .when(lambda: what_an_extra_does_not_hold_back(a_graph, _a_port_s_package())) \
        .then(the_answer_was([]))


@pytest.mark.unit
def test_a_package_of_the_workspace_s_in_an_extra_is_held_as_a_third_party_is() -> None:
    # What two adapters share is a package of its own, and as much a client as a
    # vendor's: a port that imported it would install an HTTP client.
    Scenario() \
        .given(a_graph := _a_graph_with((f"{A_PORT_S_PACKAGE}.port", "http_applying"))) \
        .when(lambda: the_clients_imported_past_their_adapter(
            a_graph, _a_port_s_package(teams=("argus-http_applying",)))) \
        .then(the_answer_was([(f"{A_PORT_S_PACKAGE}.port", "http_applying")]))


@pytest.mark.unit
@pytest.mark.parametrize("imports", [
    pytest.param([(ITS_ADAPTER, THE_CLIENT)], id="its-adapter-does"),
    pytest.param([(ITS_ADAPTER, f"{A_PORT_S_PACKAGE}.deliveries"),
                  (f"{A_PORT_S_PACKAGE}.deliveries", THE_CLIENT)],
                 id="a-module-only-its-adapter-reaches-does"),
    pytest.param([(f"{A_PORT_S_PACKAGE}.port", "core"), ("core", THE_CLIENT)],
                 id="another-package-the-port-imports-does"),
    pytest.param([], id="nothing-does")
])
def test_a_client_installed_with_a_port_that_does_not_import_it_is_reported(
    imports: list[tuple[str, str]]
) -> None:
    # Left out of its adapter's extra, a client is installed by whoever wants the
    # port alone, and no rule over the extras has anything to compare it with.
    Scenario() \
        .given(a_graph := _a_graph_with((A_PORT_S_PACKAGE, f"{A_PORT_S_PACKAGE}.port"),
                                        (f"{A_PORT_S_PACKAGE}.port", "pydantic"), *imports)) \
        .when(lambda: the_clients_installed_with_the_port(
            a_graph, _a_port_s_package(dependencies=(THE_CLIENT_S_DISTRIBUTION,)))) \
        .then(the_answer_was([(A_PORT_S_PACKAGE, THE_CLIENT)]))


@pytest.mark.unit
@pytest.mark.parametrize(("door", "reported"), [
    pytest.param(f"{A_PORT_S_PACKAGE}.words", [], id="a-door-beside-the-front"),
    pytest.param(f"{A_PORT_S_PACKAGE}.teams", [(A_PORT_S_PACKAGE, THE_CLIENT)],
                 id="a-door-that-is-an-adapter-with-an-extra")
])
def test_a_client_only_a_door_beside_the_front_imports_is_installed_for_it(
    door: str, reported: list[tuple[str, str]]
) -> None:
    Scenario() \
        .given(a_graph := _a_graph_with((A_PORT_S_PACKAGE, "pydantic"), (door, THE_CLIENT))) \
        .when(lambda: the_clients_installed_with_the_port(
            a_graph, _a_port_s_package(dependencies=(THE_CLIENT_S_DISTRIBUTION,),
                                       teams=("teams-sdk",)), [door])) \
        .then(the_answer_was(reported))


@pytest.mark.unit
def test_a_client_only_an_adapter_with_no_extra_imports_is_reported_whatever_its_doors() -> None:
    # The client nobody put in an extra, which is what the rule is for.
    Scenario() \
        .given(a_graph := _a_graph_with((A_PORT_S_PACKAGE, "pydantic"),
                                        (ITS_ADAPTER, THE_CLIENT))) \
        .when(lambda: the_clients_installed_with_the_port(
            a_graph, _a_package(A_PORT_S_PACKAGE, dependencies=["pydantic>=2.0",
                                                                THE_CLIENT_S_DISTRIBUTION]),
            [ITS_ADAPTER])) \
        .then(the_answer_was([(A_PORT_S_PACKAGE, THE_CLIENT)]))


@pytest.mark.unit
def test_a_package_of_the_workspace_s_installed_with_a_port_is_held_as_a_third_party_is() -> None:
    # It installs what it is written in: an HTTP client would come with the port
    # again, under a name of Argus's own.
    Scenario() \
        .given(a_graph := _a_graph_with((A_PORT_S_PACKAGE, "pydantic"),
                                        (ITS_ADAPTER, "http_applying"))) \
        .when(lambda: the_clients_installed_with_the_port(
            a_graph, _a_port_s_package(dependencies=("argus-http_applying",)))) \
        .then(the_answer_was([(A_PORT_S_PACKAGE, "http_applying")]))


@pytest.mark.unit
@pytest.mark.parametrize("imports", [
    pytest.param([(A_PORT_S_PACKAGE, "pydantic")], id="the-front-door"),
    pytest.param([(A_PORT_S_PACKAGE, f"{A_PORT_S_PACKAGE}.port"),
                  (f"{A_PORT_S_PACKAGE}.port", "pydantic")], id="the-port"),
    pytest.param([(A_PORT_S_PACKAGE, f"{A_PORT_S_PACKAGE}.port"),
                  (f"{A_PORT_S_PACKAGE}.port", f"{A_PORT_S_PACKAGE}.reading"),
                  (f"{A_PORT_S_PACKAGE}.reading", "pydantic")], id="a-module-the-port-is-made-of"),
    pytest.param([(A_PORT_S_PACKAGE, f"{A_PORT_S_PACKAGE}.reading.lines"),
                  (f"{A_PORT_S_PACKAGE}.reading", "pydantic")],
                 id="a-package-that-runs-before-a-module-in-it")
])
def test_what_a_port_is_written_in_is_installed_with_it(imports: list[tuple[str, str]]) -> None:
    # The kernel is among the package's own dependencies too, and imported by
    # nothing here: every package has it, and what it installs is held by a rule of
    # its own.
    Scenario() \
        .given(a_graph := _a_graph_with(*imports)) \
        .when(lambda: the_clients_installed_with_the_port(a_graph, _a_port_s_package())) \
        .then(the_answer_was([]))


def _a_port_s_package(dependencies: tuple[str, ...] = (),
                      teams: tuple[str, ...] = ()) -> dict[str, dict[str, Any]]:
    """A port's package as its `pyproject.toml` declares it, by its name: a port
    written in pydantic and an adapter written in the client - with more of its
    own `dependencies`, and with a second adapter's extra where `teams` names
    what that one is written in."""
    extras = {"slack": [THE_CLIENT_S_DISTRIBUTION], **({"teams": [*teams]} if teams else {})}

    return {
        A_PORT_S_PACKAGE: {
            "project": {
                "dependencies": ["argus-core", "pydantic>=2.0", *dependencies],
                "optional-dependencies": extras
            }
        }
    }


# A package that keeps no port and declares an extra, the module the extra is for and
# what it is drawn with, which is imported under a name that is not its distribution's.
A_WORDED_PACKAGE = "postmortem_rendering"
ITS_PRINTER = f"{A_WORDED_PACKAGE}.pdf"
THE_PRINTER_S_EXTRA = f"{A_WORDED_PACKAGE}[pdf]"
A_DISTRIBUTION_IMPORTED_AS_ANOTHER = "fpdf2"
WHAT_IT_IS_IMPORTED_AS = "fpdf"

# The library that serves what the extra prints.
WHO_SERVES_IT = "web_pages"


@pytest.mark.unit
@pytest.mark.parametrize(("reaching", "requirement", "extras"), [
    pytest.param(ITS_PRINTER, f"argus-{A_WORDED_PACKAGE}", {}, id="its-package-alone-is-named"),
    pytest.param(f"{ITS_PRINTER}.look", f"argus-{A_WORDED_PACKAGE}", {},
                 id="a-module-beneath-the-extra-s"),
    pytest.param(ITS_PRINTER, f"argus-{A_WORDED_PACKAGE}[fonts]", {}, id="another-extra-is-named"),
    pytest.param(ITS_PRINTER, "pydantic>=2.0", {}, id="its-package-is-not-named"),
    pytest.param(ITS_PRINTER, f"argus-{A_WORDED_PACKAGE}",
                 {"printing": [f"argus-{THE_PRINTER_S_EXTRA}"]}, id="only-its-own-extra-names-it")
])
def test_a_library_reaching_an_extra_it_does_not_name_is_reported(
    reaching: str, requirement: str, extras: dict[str, list[str]]
) -> None:
    # A root that imports the library imports nothing of the extra, so no rule over
    # the roots says it, and the process fails in its own image.
    Scenario() \
        .given(a_graph := _a_graph_with((f"{WHO_SERVES_IT}.pages", reaching))) \
        .when(lambda: the_extras_reached_without_being_named(
            a_graph, {**_a_worded_package(),
                      **_a_package(WHO_SERVES_IT, dependencies=[requirement], extras=extras)})) \
        .then(the_answer_was([(f"{WHO_SERVES_IT}.pages", THE_PRINTER_S_EXTRA)]))


@pytest.mark.unit
@pytest.mark.parametrize(("importer", "reaching", "requirement", "extras"), [
    pytest.param(f"{WHO_SERVES_IT}.pages", ITS_PRINTER, f"argus-{THE_PRINTER_S_EXTRA}", {},
                 id="the-extra-is-named"),
    pytest.param(f"{WHO_SERVES_IT}.pages", f"{A_WORDED_PACKAGE}.text",
                 f"argus-{A_WORDED_PACKAGE}", {}, id="the-words-alone-are-reached"),
    pytest.param(f"{WHO_SERVES_IT}.printing", ITS_PRINTER, f"argus-{A_WORDED_PACKAGE}",
                 {"printing": [f"argus-{THE_PRINTER_S_EXTRA}"]},
                 id="the-extra-the-module-is-in-names-it"),
    pytest.param(f"{A_WORDED_PACKAGE}.sheets", ITS_PRINTER, f"argus-{A_WORDED_PACKAGE}", {},
                 id="its-own-package-does"),
    pytest.param("apps.web", ITS_PRINTER, f"argus-{A_WORDED_PACKAGE}", {}, id="a-root-does")
])
def test_a_library_naming_each_extra_it_reaches_passes(
    importer: str, reaching: str, requirement: str, extras: dict[str, list[str]]
) -> None:
    Scenario() \
        .given(a_graph := _a_graph_with((importer, reaching))) \
        .when(lambda: the_extras_reached_without_being_named(
            a_graph, {**_a_worded_package(),
                      **_a_package(WHO_SERVES_IT, dependencies=[requirement], extras=extras)})) \
        .then(the_answer_was([]))


@pytest.mark.unit
@pytest.mark.parametrize(("importer", "extras"), [
    pytest.param(A_WORDED_PACKAGE, {}, id="its-front"),
    pytest.param(f"{A_WORDED_PACKAGE}.text", {}, id="a-module-beside-it"),
    pytest.param(f"{A_WORDED_PACKAGE}.html", {"html": ["jinja2>=3.1"]}, id="another-extra-s-module")
])
def test_a_module_outside_an_extra_that_loads_it_is_reported(
    importer: str, extras: dict[str, list[str]]
) -> None:
    # Whoever imports the package would load the extra's code, and fail where only
    # the words are installed.
    Scenario() \
        .given(a_graph := _a_graph_with((importer, ITS_PRINTER))) \
        .when(lambda: the_extras_loaded_by_their_own_package(
            a_graph, _a_worded_package(extras=extras))) \
        .then(the_answer_was([(importer, ITS_PRINTER)]))


@pytest.mark.unit
@pytest.mark.parametrize(("importer", "imported"), [
    pytest.param(f"{ITS_PRINTER}.sheet", f"{ITS_PRINTER}.look", id="the-extra-s-own-modules"),
    pytest.param(ITS_PRINTER, f"{A_WORDED_PACKAGE}.text", id="the-extra-reading-the-words"),
    pytest.param(A_WORDED_PACKAGE, f"{A_WORDED_PACKAGE}.text", id="the-front-offering-the-words"),
    pytest.param(f"{WHO_SERVES_IT}.pages", ITS_PRINTER, id="another-package")
])
def test_an_extra_loaded_by_itself_and_by_who_names_it_passes(importer: str,
                                                              imported: str) -> None:
    Scenario() \
        .given(a_graph := _a_graph_with((importer, imported))) \
        .when(lambda: the_extras_loaded_by_their_own_package(
            a_graph, {**_a_worded_package(), **_a_package(WHO_SERVES_IT)})) \
        .then(the_answer_was([]))


@pytest.mark.unit
def test_an_extra_loaded_by_its_own_package_only_when_called_passes_and_is_not_stale() -> None:
    some_module = f"{A_WORDED_PACKAGE}.text"
    allowed = [(some_module, ITS_PRINTER)]

    Scenario() \
        .given(a_graph := _a_graph_with((some_module, ITS_PRINTER))) \
        .when(lambda: (
            the_extras_loaded_by_their_own_package(a_graph, _a_worded_package(), allowed),
            the_stale_imports_when_called(a_graph, _a_worded_package(), allowed)
        )) \
        .then(the_answer_was(([], [])))


# A process that serves the words, and the root of it.
A_PROCESS = "web"
ITS_ROOT = f"apps.{A_PROCESS}"


@pytest.mark.unit
@pytest.mark.parametrize(("named", "imports", "idle"), [
    pytest.param("argus-postmortem_rendering", [(ITS_ROOT, "core")], ["postmortem_rendering"],
                 id="a-package-its-root-does-not-import"),
    pytest.param("argus-postmortem_rendering",
                 [("apps.webhooks", A_WORDED_PACKAGE), (ITS_ROOT, "core")],
                 ["postmortem_rendering"], id="a-package-another-root-imports"),
    pytest.param("argus-postmortem_rendering[pdf]", [(ITS_ROOT, A_WORDED_PACKAGE)],
                 ["postmortem_rendering[pdf]"], id="an-extra-its-root-does-not-import"),
    pytest.param("argus-postmortem_rendering", [(ITS_ROOT, A_WORDED_PACKAGE)], [],
                 id="a-package-its-root-imports"),
    pytest.param("argus-postmortem_rendering", [(f"{ITS_ROOT}.serving", A_WORDED_PACKAGE)], [],
                 id="a-package-a-module-of-its-root-imports"),
    pytest.param("argus-postmortem_rendering[pdf]", [(ITS_ROOT, ITS_PRINTER)], [],
                 id="an-extra-its-root-imports"),
    pytest.param("argus-postmortem_rendering[pdf]",
                 [(ITS_ROOT, "apps.adapters.printing"), ("apps.adapters.printing", ITS_PRINTER)],
                 [], id="an-extra-it-reaches-where-roots-share"),
    pytest.param("uvicorn[standard]>=0.30", [(ITS_ROOT, "core")], [], id="a-third-party")
])
def test_what_a_process_installs_and_its_root_does_not_import_is_reported(
    named: str, imports: list[tuple[str, str]], idle: list[str]
) -> None:
    # It would be in the process's image, and nothing there would run it.
    Scenario() \
        .given(a_graph := _a_graph_with(*imports)) \
        .when(lambda: what_a_process_installs_and_does_not_run(
            a_graph, {"project": {"optional-dependencies": {A_PROCESS: [named]}}},
            _a_worded_package())) \
        .then(the_answer_was([(A_PROCESS, each) for each in idle]))


@pytest.mark.unit
def test_an_extra_a_module_imports_when_called_is_never_said_not_to_run() -> None:
    # Which process calls it is nothing an import says.
    Scenario() \
        .given(a_graph := _a_graph_with(("apps.schema", "postgres.schema"),
                                        ("postgres.schema", "alembic"))) \
        .when(lambda: what_a_process_installs_and_does_not_run(
            a_graph,
            {"project": {"optional-dependencies": {"schema": ["argus-postgres[migrations]"]}}},
            _the_database_s(), [("postgres.schema", "alembic")])) \
        .then(the_answer_was([]))


@pytest.mark.unit
def test_an_extra_is_held_by_the_name_its_distribution_is_imported_under() -> None:
    # Taken for its distribution's own name it would be an extra nothing imports.
    Scenario() \
        .given(a_graph := _a_graph_with((ITS_PRINTER, WHAT_IT_IS_IMPORTED_AS))) \
        .when(lambda: what_an_extra_does_not_hold_back(a_graph, _a_worded_package())) \
        .then(the_answer_was([]))


@pytest.mark.unit
def test_a_stray_import_is_found_by_the_name_its_distribution_is_imported_under() -> None:
    Scenario() \
        .given(a_graph := _a_graph_with((f"{A_WORDED_PACKAGE}.text", WHAT_IT_IS_IMPORTED_AS))) \
        .when(lambda: the_clients_imported_past_their_adapter(a_graph, _a_worded_package())) \
        .then(the_answer_was([(f"{A_WORDED_PACKAGE}.text", WHAT_IT_IS_IMPORTED_AS)]))


@pytest.mark.unit
@pytest.mark.parametrize(("packages", "stale"), [
    pytest.param({"dependencies": ["fpdf2>=2.8"]}, [], id="a-package-s-own"),
    pytest.param({"extras": {"pdf": ["fpdf2>=2.8"]}}, [], id="an-extra-s"),
    pytest.param({"dependencies": ["fpdf>=2.8"]}, [A_DISTRIBUTION_IMPORTED_AS_ANOTHER],
                 id="nobody-s")
])
def test_a_distribution_listed_with_another_name_that_nobody_depends_on_is_stale(
    packages: dict[str, Any], stale: list[str]
) -> None:
    Scenario() \
        .given(those_packages := _a_package(A_WORDED_PACKAGE, **packages)) \
        .when(lambda: the_stale_import_names(those_packages,
                                             {A_DISTRIBUTION_IMPORTED_AS_ANOTHER})) \
        .then(the_answer_was(stale))


# The one module that may import what an extra of its package installs, and what.
WHO_MIGRATES = "postgres.schema"
THE_MIGRATION_TOOL = "alembic"


@pytest.mark.unit
def test_the_schema_s_module_may_import_the_migrations_tool() -> None:
    Scenario() \
        .given(a_graph := _a_graph_with((WHO_MIGRATES, THE_MIGRATION_TOOL))) \
        .when(lambda: [*the_clients_imported_past_their_adapter(a_graph, _the_database_s()),
                       *what_an_extra_does_not_hold_back(a_graph, _the_database_s())]) \
        .then(the_answer_was([]))


@pytest.mark.unit
def test_no_other_module_of_the_database_s_may() -> None:
    # Every service imports it, and none installs the tool.
    Scenario() \
        .given(a_graph := _a_graph_with((WHO_MIGRATES, THE_MIGRATION_TOOL),
                                        ("postgres.db", THE_MIGRATION_TOOL))) \
        .when(lambda: the_clients_imported_past_their_adapter(a_graph, _the_database_s())) \
        .then(the_answer_was([("postgres.db", THE_MIGRATION_TOOL)]))


@pytest.mark.unit
@pytest.mark.parametrize(("imported", "dependencies", "stale"), [
    pytest.param(THE_MIGRATION_TOOL, [], [], id="still-needed"),
    pytest.param("psycopg", [], [(WHO_MIGRATES, THE_MIGRATION_TOOL)], id="imported-no-more"),
    pytest.param(THE_MIGRATION_TOOL, ["alembic>=1.20.0"], [(WHO_MIGRATES, THE_MIGRATION_TOOL)],
                 id="installed-by-the-package-itself")
])
def test_an_import_when_called_that_needs_no_line_is_reported_stale(
    imported: str, dependencies: list[str], stale: list[tuple[str, str]]
) -> None:
    Scenario() \
        .given(a_graph := _a_graph_with((WHO_MIGRATES, imported))) \
        .when(lambda: the_stale_imports_when_called(
            a_graph, _the_database_s(dependencies), {(WHO_MIGRATES, THE_MIGRATION_TOOL)})) \
        .then(the_answer_was(stale))


def _a_worded_package(extras: Mapping[str, list[str]] | None = None) -> dict[str, dict[str, Any]]:
    """The package whose extra is its printer, with more `extras` of its own."""
    return _a_package(A_WORDED_PACKAGE, dependencies=["argus-core"],
                      extras={"pdf": [f"{A_DISTRIBUTION_IMPORTED_AS_ANOTHER}>=2.8"],
                              **(extras or {})})


def _the_database_s(dependencies: list[str] | None = None) -> dict[str, dict[str, Any]]:
    """The database's package, whose extra is the tool its migrations run on, with
    more `dependencies` of its own."""
    return _a_package("postgres", dependencies=["psycopg[binary]>=3.1", *(dependencies or [])],
                      extras={"migrations": ["alembic>=1.20.0"]})


def _a_package(name: str,
               dependencies: list[str] | None = None,
               extras: Mapping[str, list[str]] | None = None) -> dict[str, dict[str, Any]]:
    """A package as its `pyproject.toml` declares it, by its name."""
    return {name: {"project": {"dependencies": dependencies or [],
                               "optional-dependencies": extras or {}}}}


@pytest.mark.unit
@pytest.mark.parametrize("imports", [
    pytest.param([("apps.relay", "postgres")], id="no-wait"),
    pytest.param([("apps.relay", "postgres.schema")], id="a-module-of-the-database-s"),
    pytest.param([("apps.relay", "postgres"), ("apps.relay", "apps.starting.embedding")],
                 id="a-wait-for-something-else"),
    pytest.param([("apps.relay", "postgres"), ("apps.web", "postgres"),
                  ("apps.web", A_SHARED_START)], id="the-wait-is-another-process-s")
])
def test_a_process_that_does_not_wait_for_the_database_is_reported(
    imports: list[tuple[str, str]]
) -> None:
    # It would end as it starts whenever the database is out of reach, and use up
    # the few starts it is given on an outage nobody has to mend.
    Scenario() \
        .given(a_graph := _a_graph_with(*imports)) \
        .when(lambda: the_processes_not_waiting_for_the_database(a_graph, waiting_for_none=())) \
        .then(the_answer_was(["relay"]))


@pytest.mark.unit
@pytest.mark.parametrize("imports", [
    pytest.param([("apps.relay", "postgres"), ("apps.relay", A_SHARED_START)], id="it-waits"),
    pytest.param([("apps.worker.process", "postgres"), ("apps.worker.assembling", "postgres"),
                  ("apps.worker.assembling", A_SHARED_START)],
                 id="one-module-of-its-root-waits-for-all"),
    pytest.param([("apps.relay", "core")], id="it-reaches-no-database"),
    # The wait itself names the database's failure, and is no process.
    pytest.param([(A_SHARED_START, "postgres")], id="the-shared-wait"),
    pytest.param([("web_pages.pages", "postgres")], id="a-library")
])
def test_a_process_that_waits_or_has_nothing_to_wait_for_passes(
    imports: list[tuple[str, str]]
) -> None:
    Scenario() \
        .given(a_graph := _a_graph_with(*imports)) \
        .when(lambda: the_processes_not_waiting_for_the_database(a_graph, waiting_for_none=())) \
        .then(the_answer_was([]))


@pytest.mark.unit
def test_a_process_listed_as_waiting_for_none_is_not_reported() -> None:
    Scenario() \
        .given(a_graph := _a_graph_with(("apps.schema", "postgres"))) \
        .when(lambda: the_processes_not_waiting_for_the_database(
            a_graph, waiting_for_none={"schema"})) \
        .then(the_answer_was([]))


@pytest.mark.unit
@pytest.mark.parametrize(("imports", "stale"), [
    pytest.param([("apps.schema", "postgres")], [], id="still-needed"),
    pytest.param([("apps.schema", "postgres"), ("apps.schema", A_SHARED_START)], ["schema"],
                 id="it-waits-now"),
    pytest.param([("apps.schema", "core")], ["schema"], id="it-reaches-no-database"),
    pytest.param([("apps.web", "core")], ["schema"], id="it-is-not-there")
])
def test_a_process_listed_as_waiting_for_none_that_needs_no_line_is_reported_stale(
    imports: list[tuple[str, str]], stale: list[str]
) -> None:
    Scenario() \
        .given(a_graph := _a_graph_with(*imports)) \
        .when(lambda: the_stale_waits_for_none(a_graph, waiting_for_none={"schema"})) \
        .then(the_answer_was(stale))


# The two tiers' roots, which choose one platform's two sides apart, and that
# platform's port.
THE_READING_TIER = "apps.read_mcp"
THE_WRITING_TIER = "apps.write_mcp"
THE_PLATFORM_S_PORT = "deployment_platform"


@pytest.mark.unit
@pytest.mark.parametrize(("chosen", "reported"), [
    pytest.param([(THE_READING_TIER, "deployment_platform.argocd"),
                  (THE_WRITING_TIER, "deployment_platform.github")],
                 [(THE_PLATFORM_S_PORT, "argocd", THE_READING_TIER),
                  (THE_PLATFORM_S_PORT, "github", THE_WRITING_TIER)],
                 id="a-swap-in-one-tier-alone"),
    pytest.param([(THE_READING_TIER, "deployment_platform_argo_cd.client"),
                  (THE_WRITING_TIER, "deployment_platform.github")],
                 [(THE_PLATFORM_S_PORT, "argocd", THE_READING_TIER),
                  (THE_PLATFORM_S_PORT, "github", THE_WRITING_TIER)],
                 id="a-package-named-for-its-vendor"),
    pytest.param([("apps.adapters.vector_search", "vector_store_qdrant"),
                  ("apps.adapters.vector_index", "vector_store_github.indexing")],
                 [("vector_store", "github", "apps.adapters.vector_index"),
                  ("vector_store", "qdrant", "apps.adapters.vector_search")],
                 id="two-choices-side-by-side"),
    # A question's vector held against another model's: nothing fails, and
    # what is found is wrong.
    pytest.param([("apps.deliverer", "embedding_fastembed"),
                  ("apps.worker.assembling", "embedding_anthropic")],
                 [("embedding", "anthropic", "apps.worker.assembling"),
                  ("embedding", "fastembed", "apps.deliverer")],
                 id="two-embedders")
])
def test_a_port_two_vendors_answer_is_reported(chosen: list[tuple[str, str]],
                                               reported: list[tuple[str, str, str]]) -> None:
    # Argus would read one platform and change another, with each side of it
    # working as it should.
    Scenario() \
        .given(a_graph := _a_graph_with(*chosen)) \
        .when(lambda: the_ports_answered_by_several_vendors(a_graph, ())) \
        .then(the_answer_was(reported))


@pytest.mark.unit
@pytest.mark.parametrize("chosen", [
    pytest.param([(THE_READING_TIER, "deployment_platform.argocd"),
                  (THE_WRITING_TIER, "deployment_platform.argocd")], id="one-vendor-twice"),
    pytest.param([("apps.adapters.vector_search", "vector_store_qdrant"),
                  ("apps.adapters.vector_index", "vector_store_qdrant.indexing")],
                 id="one-vendor-s-two-sides"),
    pytest.param([("apps.web", "chat_platform.slack"), ("apps.web", "push_source.github")],
                 id="a-vendor-for-each-port"),
    pytest.param([(THE_READING_TIER, "deployment_platform.argocd"),
                  ("read_mcp_server.deployments", "deployment_platform.github")],
                 id="named-by-no-root"),
    # Each would be a port called `client`, were a third party an adapter.
    pytest.param([("apps.web", "qdrant_client"), ("apps.web", "prometheus_client")],
                 id="third-parties-named-for-their-vendors"),
    pytest.param([("apps.web", "apps.adapters.slack"), ("apps.web", "apps.adapters.github")],
                 id="choices-named-for-their-vendors")
])
def test_a_port_one_vendor_answers_passes(chosen: list[tuple[str, str]]) -> None:
    Scenario() \
        .given(a_graph := _a_graph_with(*chosen)) \
        .when(lambda: the_ports_answered_by_several_vendors(a_graph, ())) \
        .then(the_answer_was([]))


@pytest.mark.unit
def test_no_port_may_be_answered_by_several_vendors() -> None:
    # Asked with the allowances the guard ships. A second sender of alerts is no
    # exception: its rules would be looked up on the platform of the first.
    Scenario() \
        .given(a_graph := _a_graph_with(("apps.web", "alert_source.grafana"),
                                        ("apps.web", "alert_source.prometheus"))) \
        .when(lambda: the_ports_answered_by_several_vendors(a_graph)) \
        .then(the_answer_was([("alert_source", "grafana", "apps.web"),
                              ("alert_source", "prometheus", "apps.web")]))


@pytest.mark.unit
def test_a_port_allowed_several_vendors_excuses_no_other() -> None:
    Scenario() \
        .given(a_graph := _a_graph_with(("apps.web", "alert_source.grafana"),
                                        ("apps.web", "alert_source.prometheus"),
                                        ("apps.web", "push_source.github"),
                                        ("apps.web", "push_source.slack"))) \
        .when(lambda: the_ports_answered_by_several_vendors(a_graph, {"alert_source"})) \
        .then(the_answer_was([("push_source", "github", "apps.web"),
                              ("push_source", "slack", "apps.web")]))


@pytest.mark.unit
@pytest.mark.parametrize(("chosen", "stale"), [
    # One sender is no reason to drop it: it is there so that a second may come.
    pytest.param([("apps.web", "alert_source.grafana")], [], id="one-sender-so-far"),
    pytest.param([("apps.web", "alert_source")], ["alert_source"], id="no-adapter-chosen"),
    pytest.param([("apps.web", "web_pages")], ["alert_source"], id="gone"),
    pytest.param([("alert_source_test", "alert_source.grafana")], ["alert_source"],
                 id="chosen-by-no-root")
])
def test_an_allowance_for_a_port_no_root_chooses_an_adapter_of_is_stale(
    chosen: list[tuple[str, str]], stale: list[str]
) -> None:
    Scenario() \
        .given(a_graph := _a_graph_with(*chosen)) \
        .when(lambda: the_stale_ports_of_several_vendors(a_graph, {"alert_source"})) \
        .then(_these_allowances_are_stale(stale))


# A second deployment platform, under a vendor the guard does not list, and the
# class each adapter declares its settings on.
AN_UNLISTED_ADAPTER = "deployment_platform.spinnaker"
AN_ADAPTER_S_SETTINGS = ("from core import AdapterSettings",
                         "class ServerSettings(AdapterSettings): ...")
# An adapter with no settings: what says it is one is the SDK that it alone may
# import.
AN_SDK_S_ADAPTER = "embedding_cohere"


@pytest.mark.unit
@pytest.mark.parametrize("declaring", [
    pytest.param(AN_ADAPTER_S_SETTINGS, id="its-settings"),
    pytest.param(("import core", "class ServerSettings(core.AdapterSettings): ..."),
                 id="their-base-through-its-module"),
    pytest.param(("from core import AdapterSettings as Base", "class ServerSettings(Base): ..."),
                 id="their-base-under-another-name"),
    pytest.param(("from deployment_platform.argocd import ArgoCdServerSettings",
                  "class ReadSettings(ArgoCdServerSettings): ..."),
                 id="settings-declared-on-another-adapter-s")
])
def test_a_second_deployment_platform_of_a_vendor_nobody_listed_is_reported(
    declaring: tuple[str, ...]
) -> None:
    # The rule over ports would see one vendor there, the listed one, while the
    # two tiers read and changed different platforms.
    Scenario() \
        .given(sources := {"core.config": _a_module_reading(*THE_KERNEL_S_BASE),
                           "deployment_platform.argocd": _a_module_reading(
                               "from core import AdapterSettings",
                               "class ArgoCdServerSettings(AdapterSettings): ..."),
                           AN_UNLISTED_ADAPTER: _a_module_reading(*declaring)}) \
        .when(lambda: the_adapters_of_no_listed_vendor(sources, (), ())) \
        .then(the_answer_was([AN_UNLISTED_ADAPTER]))


@pytest.mark.unit
def test_an_adapter_that_is_a_package_is_reported_by_the_package_s_name() -> None:
    Scenario() \
        .given(sources := {f"{AN_UNLISTED_ADAPTER}.__init__": _a_module_reading(
            *AN_ADAPTER_S_SETTINGS)}) \
        .when(lambda: the_adapters_of_no_listed_vendor(sources, (), ())) \
        .then(the_answer_was([AN_UNLISTED_ADAPTER]))


@pytest.mark.unit
def test_the_only_module_that_may_import_an_sdk_is_an_adapter_without_settings() -> None:
    Scenario() \
        .given(spoken := {AN_SDK_S_ADAPTER, "embedding_fastembed"}) \
        .when(lambda: the_adapters_of_no_listed_vendor({}, (), spoken)) \
        .then(the_answer_was([AN_SDK_S_ADAPTER]))


@pytest.mark.unit
@pytest.mark.parametrize(("module", "declaring"), [
    pytest.param("cache_store.redis", AN_ADAPTER_S_SETTINGS, id="named-for-a-listed-vendor"),
    pytest.param("vector_store_qdrant.settings", AN_ADAPTER_S_SETTINGS,
                 id="in-a-package-named-for-one"),
    pytest.param(A_LIBRARY, ("from core import DeclaredSettings",
                             "class RunSettings(DeclaredSettings): ..."),
                 id="a-module-s-own-settings"),
    pytest.param(A_LIBRARY, ("from core import AdapterSettings",
                             "def reached(settings: AdapterSettings) -> None: ..."),
                 id="naming-the-base-and-declaring-nothing-on-it")
])
def test_an_adapter_of_a_listed_vendor_and_what_is_no_adapter_pass(
    module: str, declaring: tuple[str, ...]
) -> None:
    Scenario() \
        .given(sources := {"core.config": _a_module_reading(*THE_KERNEL_S_BASE),
                           module: _a_module_reading(*declaring)}) \
        .when(lambda: the_adapters_of_no_listed_vendor(sources, (), ())) \
        .then(the_answer_was([]))


@pytest.mark.unit
def test_what_reads_the_watched_service_may_name_no_vendor_and_nothing_beside_it_may() -> None:
    # Asked with what the guard ships: the service's own logs and register are no
    # vendor's, and every package that may import an SDK is named for one.
    Scenario() \
        .given(sources := {module: _a_module_reading(*AN_ADAPTER_S_SETTINGS)
                           for module in ("log_source.target_service",
                                          "log_source.loki",
                                          "service_register.target_service.settings")}) \
        .when(lambda: the_adapters_of_no_listed_vendor(sources)) \
        .then(the_answer_was(["log_source.loki"]))


@pytest.mark.unit
@pytest.mark.parametrize(("allowed", "declaring", "stale"), [
    pytest.param(AN_UNLISTED_ADAPTER, AN_ADAPTER_S_SETTINGS, [], id="still-an-adapter-of-none"),
    pytest.param("deployment_platform", AN_ADAPTER_S_SETTINGS, [], id="one-beneath-it-is"),
    pytest.param(AN_UNLISTED_ADAPTER, ("class ServerSettings: ...",), [AN_UNLISTED_ADAPTER],
                 id="an-adapter-no-more"),
    pytest.param("deployment_platform.argocd", AN_ADAPTER_S_SETTINGS,
                 ["deployment_platform.argocd"], id="named-for-a-listed-vendor"),
    pytest.param("deployment_platform.nomad", AN_ADAPTER_S_SETTINGS,
                 ["deployment_platform.nomad"], id="not-there")
])
def test_an_allowance_for_an_adapter_of_no_vendor_that_nothing_needs_is_stale(
    allowed: str, declaring: tuple[str, ...], stale: list[str]
) -> None:
    Scenario() \
        .given(sources := {AN_UNLISTED_ADAPTER: _a_module_reading(*declaring),
                           "deployment_platform.argocd": _a_module_reading(*declaring)}) \
        .when(lambda: the_stale_adapters_of_no_vendor(sources, {allowed}, ())) \
        .then(_these_allowances_are_stale(stale))


@pytest.mark.unit
@pytest.mark.parametrize(("module", "declaring", "package"), [
    pytest.param(AN_UNLISTED_ADAPTER, AN_ADAPTER_S_SETTINGS, "deployment_platform",
                 id="known-by-its-settings"),
    pytest.param("alert_source.grafana", (), "alert_source", id="known-by-its-vendor-s-name"),
    pytest.param("code_host.github.reading", (), "code_host", id="a-module-beneath-an-adapter"),
    pytest.param("llm_anthropic.qdrant", (), "llm_anthropic",
                 id="in-a-package-named-for-another-vendor"),
    pytest.param("chat_platform.slack.port", (), "chat_platform",
                 id="its-only-port-is-beneath-the-adapter")
])
def test_a_package_holding_an_adapter_and_no_port_is_reported(
    module: str, declaring: tuple[str, ...], package: str
) -> None:
    # Every rule over a client finds a port's package by that module: without it the
    # package could install anything, and nothing would say so.
    Scenario() \
        .given(sources := {module: _a_module_reading(*declaring)}) \
        .when(lambda: the_packages_holding_an_adapter_and_no_port(sources, (), ())) \
        .then(the_answer_was([package]))


@pytest.mark.unit
def test_the_only_module_that_may_import_an_sdk_needs_a_port_beside_it() -> None:
    Scenario() \
        .given(spoken := {"cache_store.redis", "embedding_fastembed"}) \
        .when(lambda: the_packages_holding_an_adapter_and_no_port({}, (), spoken)) \
        .then(the_answer_was(["cache_store"]))


@pytest.mark.unit
@pytest.mark.parametrize(("modules", "declaring"), [
    pytest.param((AN_UNLISTED_ADAPTER, "deployment_platform.port"), AN_ADAPTER_S_SETTINGS,
                 id="it-keeps-a-port"),
    pytest.param(("vector_store_qdrant.settings",), AN_ADAPTER_S_SETTINGS,
                 id="it-is-named-for-its-vendor"),
    pytest.param((A_LIBRARY,), ("from core import DeclaredSettings",
                                "class RunSettings(DeclaredSettings): ..."),
                 id="it-holds-no-adapter")
])
def test_a_package_that_keeps_a_port_or_needs_none_passes(
    modules: tuple[str, ...], declaring: tuple[str, ...]
) -> None:
    Scenario() \
        .given(sources := {module: _a_module_reading(*declaring) for module in modules}) \
        .when(lambda: the_packages_holding_an_adapter_and_no_port(sources, (), ())) \
        .then(the_answer_was([]))


@pytest.mark.unit
def test_where_traces_are_sent_needs_no_port_of_argus_s() -> None:
    # Asked with what the guard ships: instrumented code speaks OpenTelemetry's API.
    Scenario() \
        .given(sources := {"telemetry.langfuse": _a_module_reading(*AN_ADAPTER_S_SETTINGS)}) \
        .when(lambda: the_packages_holding_an_adapter_and_no_port(sources, spoken=())) \
        .then(the_answer_was([]))


@pytest.mark.unit
@pytest.mark.parametrize(("allowed", "modules", "stale"), [
    pytest.param("telemetry", ("telemetry.langfuse",), [], id="still-an-adapter-and-no-port"),
    pytest.param("telemetry", ("telemetry.langfuse", "telemetry.port"), ["telemetry"],
                 id="it-keeps-a-port"),
    pytest.param("telemetry", ("telemetry.levels",), ["telemetry"], id="it-holds-no-adapter"),
    pytest.param("vector_store_qdrant", ("vector_store_qdrant.settings",),
                 ["vector_store_qdrant"], id="it-is-named-for-its-vendor"),
    pytest.param("telemetry", (), ["telemetry"], id="not-there")
])
def test_an_allowance_for_a_package_without_a_port_that_nothing_needs_is_stale(
    allowed: str, modules: tuple[str, ...], stale: list[str]
) -> None:
    Scenario() \
        .given(sources := {module: _a_module_reading() for module in modules}) \
        .when(lambda: the_stale_packages_without_a_port(sources, {allowed}, ())) \
        .then(_these_allowances_are_stale(stale))


# A port, which names what Argus needs and no vendor that answers it.
THE_CHAT_PORT = "chat_platform.port"
# The chat platform's adapter, named for its vendor.
THE_CHAT_ADAPTER = "chat_platform.slack_posting"
# A process's root, which builds every adapter it hands out.
THE_WEB_WIRING = "apps.web"
# The alerting platform's adapter, whose own vendor's wire names another vendor.
THE_ALERTING_ADAPTER = "alerting_platform.grafana"
# A module with a debt to pay: it names a vendor until the item named for it lands.
A_DEBTOR = "core.config"
# Nobody allowed to name any vendor, for the cases about who is.
NOBODY: frozenset[str] = frozenset()
# No module allowed a vendor beside its own, for the cases about other allowances.
NO_ALLOWANCES: dict[str, frozenset[str]] = {}


@pytest.mark.unit
@pytest.mark.parametrize(("naming", "named"), [
    # A port declaring the vendor's settings: swapping the adapter would mean
    # editing the port.
    pytest.param("class ChatSettings:\n    slack_bot_token: str", "slack_bot_token",
                 id="a-field"),
    pytest.param("def post_to_slack() -> None: ...", "post_to_slack", id="a-function"),
    pytest.param("async def post_to_slack() -> None: ...", "post_to_slack",
                 id="an-async-function"),
    pytest.param("class SlackThread:\n    pass", "SlackThread", id="a-class"),
    pytest.param("def post(slack_channel: str) -> None: ...", "slack_channel",
                 id="an-argument"),
    pytest.param("from chat_platform.slack import ChatSettings", "chat_platform.slack",
                 id="an-import"),
    pytest.param("import chat_platform.slack_posting", "chat_platform.slack_posting",
                 id="a-module-imported"),
    pytest.param("from chat_platform import Line as SlackLine", "SlackLine",
                 id="an-import-renamed"),
    pytest.param("SIGNED_BY = b'x-slack-signature'", "x-slack-signature", id="bytes"),
    pytest.param("built = settings.slack_base_url", "slack_base_url", id="an-attribute"),
    pytest.param("build(slack_channel='C1')", "slack_channel", id="a-keyword"),
    # A kernel enum's member stored with every report: adding a vendor would
    # mean editing the kernel and migrating what was stored.
    pytest.param("SLACK = 'chat'", "SLACK", id="an-enum-member"),
    pytest.param("CHANNEL = 'slack'", "slack", id="a-stored-value")
])
def test_a_port_naming_a_vendor_in_code_is_refused(naming: str, named: str) -> None:
    Scenario() \
        .given(sources := {THE_CHAT_PORT: _a_module_reading(naming)}) \
        .when(lambda: the_vendors_named_outside_their_adapter(sources, NOBODY)) \
        .then(_these_vendor_names_are_refused([(THE_CHAT_PORT, "slack", named)]))


@pytest.mark.unit
@pytest.mark.parametrize("spelled", ["'Argo CD'", "'argo_cd'", "'ArgoCD'", "'argo-cd'"])
def test_a_vendor_is_known_by_every_spelling_it_is_given(spelled: str) -> None:
    # Words may stand apart, or be joined by an underscore, a hyphen or a
    # change of case: each is the same vendor.
    Scenario() \
        .given(sources := {THE_CHAT_PORT: _a_module_reading(f"WHO = {spelled}")}) \
        .when(lambda: the_vendors_named_outside_their_adapter(sources, NOBODY)) \
        .then(_these_vendor_names_are_refused([(THE_CHAT_PORT, "argocd", spelled.strip("'"))]))


@pytest.mark.unit
@pytest.mark.parametrize(("said", "vendor"), [
    pytest.param("claude-opus-5-5", "anthropic", id="a-model"),
    pytest.param("rate(x[5m]) as PromQL says it", "prometheus", id="a-query-language"),
    pytest.param("BambooHR", "bamboohr", id="a-vendor-spelled-in-two-words")
])
def test_a_vendor_is_known_by_what_it_sells_as_well_as_by_its_name(said: str,
                                                                   vendor: str) -> None:
    Scenario() \
        .given(sources := {THE_CHAT_PORT: _a_module_reading(f"WHAT = {said!r}")}) \
        .when(lambda: the_vendors_named_outside_their_adapter(sources, NOBODY)) \
        .then(_these_vendor_names_are_refused([(THE_CHAT_PORT, vendor, said)]))


@pytest.mark.unit
def test_a_long_string_is_refused_at_the_line_that_names_the_vendor() -> None:
    # A query or a schema is one string over many lines, and the line to go to
    # is the one naming the vendor, not the one the string opens on.
    the_line_naming_it = "-- told in Slack"

    Scenario() \
        .given(sources := {THE_CHAT_PORT: _a_module_reading(
            'SCHEMA = """', "CREATE TABLE thread (id TEXT);", the_line_naming_it, '"""')}) \
        .when(lambda: the_vendors_named_outside_their_adapter(sources, NOBODY)) \
        .then(_these_vendor_names_are_refused_at([(THE_CHAT_PORT, 3, "slack",
                                                   the_line_naming_it)]))


@pytest.mark.unit
@pytest.mark.parametrize("naming", [
    pytest.param("unleashed = 1", id="an-identifier"),
    pytest.param("PATTERN = 'striped'", id="a-string"),
    pytest.param("Slackline = 1", id="a-capitalised-word")
])
def test_a_vendor_s_name_inside_another_word_passes(naming: str) -> None:
    # A vendor is named by whole words: `unleashed` is not Unleash, `striped`
    # is not Stripe, and `Slackline` is one word, not Slack and a line.
    Scenario() \
        .given(sources := {THE_CHAT_PORT: _a_module_reading(naming)}) \
        .when(lambda: the_vendors_named_outside_their_adapter(sources, NOBODY)) \
        .then(_these_vendor_names_are_refused([]))


@pytest.mark.unit
def test_a_module_that_does_not_parse_is_left_to_the_tools_that_say_so() -> None:
    # Ruff and mypy each refuse it first, and in words about the syntax; this
    # guard saying so too would bury theirs under a traceback of its own.
    Scenario() \
        .given(sources := {THE_CHAT_PORT: _a_module_reading("def slack(:")}) \
        .when(lambda: the_vendors_named_outside_their_adapter(sources, NOBODY)) \
        .then(_these_vendor_names_are_refused([]))


@pytest.mark.unit
@pytest.mark.parametrize("prose", [
    pytest.param('"""Slack is one platform a deployment may talk in."""', id="a-docstring"),
    pytest.param("# Slack is one platform a deployment may talk in.", id="a-comment"),
    pytest.param('def f() -> None:\n    "Slack, said to a reader."', id="a-bare-string")
])
def test_prose_naming_a_vendor_passes(prose: str) -> None:
    # An explanation of what an adapter does is not a coupling to it: the module
    # still speaks Argus's words.
    Scenario() \
        .given(sources := {THE_CHAT_PORT: _a_module_reading(prose)}) \
        .when(lambda: the_vendors_named_outside_their_adapter(sources, NOBODY)) \
        .then(_these_vendor_names_are_refused([]))


@pytest.mark.unit
def test_an_adapter_naming_its_own_vendor_passes() -> None:
    # The one place the vendor is spoken: a module named for it.
    Scenario() \
        .given(sources := {THE_CHAT_ADAPTER: _a_module_reading(
            "SLACK = 'Slack'", "def as_slack_says_it() -> None: ...")}) \
        .when(lambda: the_vendors_named_outside_their_adapter(sources, NOBODY)) \
        .then(_these_vendor_names_are_refused([]))


@pytest.mark.unit
def test_an_adapter_naming_another_vendor_is_refused() -> None:
    # An adapter is named for one vendor, and is that vendor's alone.
    Scenario() \
        .given(sources := {THE_CHAT_ADAPTER: _a_module_reading("PAGED_BY = 'PagerDuty'")}) \
        .when(lambda: the_vendors_named_outside_their_adapter(sources, NOBODY)) \
        .then(_these_vendor_names_are_refused([(THE_CHAT_ADAPTER, "pagerduty", "PagerDuty")]))


@pytest.mark.unit
def test_a_module_under_an_allowed_package_may_name_any_vendor() -> None:
    # The roots are a package, and a root may be a package too: the worker's
    # binds the walk's vendors in a module of its own.
    Scenario() \
        .given(sources := {"apps.worker.assembling": _a_module_reading(
            "from revenue_source.stripe_adapter import charges_between")}) \
        .when(lambda: the_vendors_named_outside_their_adapter(sources, {"apps"})) \
        .then(_these_vendor_names_are_refused([]))


@pytest.mark.unit
def test_an_allowed_module_may_name_any_vendor() -> None:
    # A process's root builds each adapter by its name, which is its job.
    Scenario() \
        .given(sources := {THE_WEB_WIRING: _a_module_reading(
            "from chat_platform.slack import slack_from",
            "from oncall_source.pagerduty_adapter import pagerduty_from")}) \
        .when(lambda: the_vendors_named_outside_their_adapter(sources, {THE_WEB_WIRING})) \
        .then(_these_vendor_names_are_refused([]))


@pytest.mark.unit
def test_an_adapter_may_say_another_vendor_s_name_its_own_vendor_s_wire_says() -> None:
    # A route of the alerting platform's is named for the metrics API it
    # serves: the adapter speaks its own vendor's wire, which happens to name
    # another vendor - and that vendor alone.
    Scenario() \
        .given(sources := {THE_ALERTING_ADAPTER: _a_module_reading(
            "STATE = '/api/prometheus/grafana/api/v1/rules'",
            "PAGED_BY = 'PagerDuty'")}) \
        .when(lambda: the_vendors_named_outside_their_adapter(
            sources, NOBODY, {THE_ALERTING_ADAPTER: frozenset({"prometheus"})})) \
        .then(_these_vendor_names_are_refused([(THE_ALERTING_ADAPTER, "pagerduty",
                                                "PagerDuty")]))


@pytest.mark.unit
def test_a_debt_covers_the_vendors_it_lists_and_no_other() -> None:
    # A module allowed one vendor until its item lands has not been allowed
    # the next one it starts naming.
    Scenario() \
        .given(sources := {A_DEBTOR: _a_module_reading(
            "slack_bot_token = ''", "pagerduty_api_key = ''")}) \
        .when(lambda: the_vendors_named_outside_their_adapter(
            sources, NOBODY, {A_DEBTOR: frozenset({"slack"})})) \
        .then(_these_vendor_names_are_refused([(A_DEBTOR, "pagerduty", "pagerduty_api_key")]))


@pytest.mark.unit
def test_an_allowance_naming_no_vendor_is_stale() -> None:
    # An allowance outliving its reason lets the next vendor in with nobody
    # having decided it should.
    Scenario() \
        .given(sources := {THE_WEB_WIRING: _a_module_reading("from chat_platform import Line")}) \
        .when(lambda: the_stale_allowances(sources, {THE_WEB_WIRING}, NO_ALLOWANCES)) \
        .then(_these_allowances_are_stale([THE_WEB_WIRING]))


@pytest.mark.unit
def test_an_allowance_for_a_module_that_is_not_there_is_stale() -> None:
    # A module renamed or removed takes its reason with it.
    Scenario() \
        .given(sources := {THE_CHAT_PORT: _a_module_reading("WHO = 'Slack'")}) \
        .when(lambda: the_stale_allowances(sources, {THE_WEB_WIRING}, NO_ALLOWANCES)) \
        .then(_these_allowances_are_stale([THE_WEB_WIRING]))


@pytest.mark.unit
def test_an_allowance_still_naming_a_vendor_is_not_stale() -> None:
    Scenario() \
        .given(sources := {THE_WEB_WIRING: _a_module_reading(
            "from chat_platform.slack import slack_from")}) \
        .when(lambda: the_stale_allowances(sources, {THE_WEB_WIRING}, NO_ALLOWANCES)) \
        .then(_these_allowances_are_stale([]))


@pytest.mark.unit
def test_a_debt_s_vendor_no_longer_named_is_stale() -> None:
    # Paid off in part: the vendor the module stopped naming goes from its
    # list, or it could come back with nobody deciding it should.
    Scenario() \
        .given(sources := {A_DEBTOR: _a_module_reading("slack_bot_token = ''")}) \
        .when(lambda: the_stale_allowances(
            sources, NOBODY, {A_DEBTOR: frozenset({"pagerduty", "slack"})})) \
        .then(_these_allowances_are_stale([f"{A_DEBTOR}: pagerduty"]))


@pytest.mark.unit
def test_another_vendor_s_name_an_adapter_no_longer_says_is_stale() -> None:
    # Its vendor's wire stopped naming the other vendor; the allowance would
    # otherwise let that vendor back into the adapter unnoticed.
    Scenario() \
        .given(sources := {THE_ALERTING_ADAPTER: _a_module_reading(
            "STATE = '/api/v1/rules'")}) \
        .when(lambda: the_stale_allowances(
            sources, NOBODY, {THE_ALERTING_ADAPTER: frozenset({"prometheus"})})) \
        .then(_these_allowances_are_stale([f"{THE_ALERTING_ADAPTER}: prometheus"]))


# A root's own module that builds what no other root does, and what it may name
# for that.
THE_COST_S_WIRING = "apps.worker.assembling"
BUILT_THERE_ALONE = {THE_COST_S_WIRING: frozenset({"stripe"})}


@pytest.mark.unit
@pytest.mark.parametrize(("module", "naming", "vendor", "named"), [
    pytest.param("apps.relay", "from chat_platform.slack import build", "slack",
                 "chat_platform.slack", id="building-it"),
    # Imports nothing of the vendor's, and a swap would edit it all the same.
    pytest.param("apps.relay", "channel = settings.slack_war_room_channel", "slack",
                 "slack_war_room_channel", id="reading-its-setting"),
    pytest.param(THE_COST_S_WIRING, "from telemetry.langfuse import build", "langfuse",
                 "telemetry.langfuse", id="beside-one-it-builds-alone"),
    pytest.param("apps.worker.process", "from revenue_source.stripe_adapter import build",
                 "stripe", "revenue_source.stripe_adapter", id="beside-the-module-that-may"),
    # What roots share, and chooses no vendor.
    pytest.param(A_SHARED_START, "from chat_platform.slack import build", "slack",
                 "chat_platform.slack", id="where-starts-are-shared")
])
def test_a_root_naming_a_vendor_it_does_not_build_alone_is_reported(
    module: str, naming: str, vendor: str, named: str
) -> None:
    Scenario() \
        .given(sources := {module: _a_module_reading(naming)}) \
        .when(lambda: the_vendors_named_by_a_root(sources, BUILT_THERE_ALONE)) \
        .then(_these_vendor_names_are_refused([(module, vendor, named)]))


@pytest.mark.unit
@pytest.mark.parametrize(("module", "naming"), [
    pytest.param(THE_COST_S_WIRING, "from revenue_source.stripe_adapter import build",
                 id="one-it-builds-alone"),
    pytest.param("apps.adapters.chat", "from chat_platform.slack import build",
                 id="where-adapters-are-chosen"),
    # Refused already, by the rule over everything that ships.
    pytest.param("web_pages.pages", "from chat_platform.slack import build", id="no-root")
])
def test_a_root_naming_no_vendor_but_those_it_builds_alone_passes(module: str,
                                                                  naming: str) -> None:
    Scenario() \
        .given(sources := {module: _a_module_reading(naming)}) \
        .when(lambda: the_vendors_named_by_a_root(sources, BUILT_THERE_ALONE)) \
        .then(_these_vendor_names_are_refused([]))


@pytest.mark.unit
@pytest.mark.parametrize(("sources", "stale"), [
    pytest.param({THE_COST_S_WIRING: "from revenue_source.stripe_adapter import build"}, [],
                 id="still-built"),
    pytest.param({THE_COST_S_WIRING: "from revenue_source import Takings"},
                 [f"{THE_COST_S_WIRING}: stripe"], id="named-no-more"),
    pytest.param({"apps.worker.process": "from revenue_source.stripe_adapter import build"},
                 [f"{THE_COST_S_WIRING}: stripe"], id="the-module-gone")
])
def test_a_root_s_vendor_it_no_longer_builds_is_stale(sources: dict[str, str],
                                                      stale: list[str]) -> None:
    Scenario() \
        .given(sources) \
        .when(lambda: the_stale_allowances(sources, NOBODY, BUILT_THERE_ALONE)) \
        .then(_these_allowances_are_stale(stale))


# A port, and the adapter beside it that speaks its vendor's wire.
THE_DEPLOYMENT_PORT = "deployment_platform.port"
THE_DEPLOYMENT_ADAPTER = "deployment_platform.argocd.client"
# A record whose fields are the vendor's own keys, said by its adapter.
A_RECORD_OF_THE_VENDOR_S_KEYS = ("class DeploymentRecord:",
                                 "    deployed_at: str",
                                 "    initiated_by: str")
AN_ADAPTER_SAYING_THEM = ("DEPLOYED_AT = 'deployedAt'",
                          "INITIATED_BY = 'initiatedBy'")
# The names of the record its adapter says, as the record spells them.
THE_VENDOR_S_KEYS = ["deployed_at", "initiated_by"]
# No port type allowed its vendor's shape, for the cases about which are found.
NOTHING_JUSTIFIED: dict[str, dict[str, tuple[frozenset[str], str]]] = {}
# Why a reason or an allowance is given, which no case reads.
DONT_CARE_WHY = "a reason the rule never reads"
# No word of an adapter's taken as Argus's own, for the same cases.
NOTHING_ARGUS_S: dict[str, tuple[frozenset[str], str]] = {}
# A reason covering the record's two names.
BOTH_NAMES_JUSTIFIED = {THE_DEPLOYMENT_PORT: {
    "DeploymentRecord": (frozenset(THE_VENDOR_S_KEYS), DONT_CARE_WHY)}}
# The evidence contract's front door, the module of it behind that, and an adapter
# of another package that imports a type through the door.
THE_EVIDENCE_S_DOOR = "evidence_contract.__init__"
THE_EVIDENCE_S_METRICS = "evidence_contract.metrics"
THE_METRICS_ADAPTER = "metrics_source.prometheus_adapter"
# An evidence record whose fields that adapter keys its own tables by.
AN_EVIDENCE_RECORD = ("class MetricBucket:",
                      "    error_rate: float",
                      "    p95_ms: float")
AN_ADAPTER_KEYING_ITS_TABLES_BY_THEM = ("from evidence_contract import MetricBucket",
                                        "QUERIES = {'error_rate': 'rate(x[1m])',",
                                        "           'p95_ms': 'quantile(y)'}")
THE_EVIDENCE_RECORD_S_FIELDS = ["error_rate", "p95_ms"]
# Argo CD's operation phases, as a `Literal` carries them.
THE_VENDOR_S_PHASES = "Literal['Running', 'Succeeded']"
AN_ADAPTER_SAYING_THE_PHASES = ("RUNNING = 'Running'",
                                "SUCCEEDED = 'Succeeded'")


@pytest.mark.unit
def test_a_port_record_whose_fields_its_adapter_says_on_the_wire_is_reported() -> None:
    # Two names of the vendor's in one type is the vendor's shape: swapping
    # the adapter would leave the port describing the old vendor's API. The
    # report names them, so a reader sees what matched.
    Scenario() \
        .given(sources := {THE_DEPLOYMENT_PORT: _a_module_reading(*A_RECORD_OF_THE_VENDOR_S_KEYS),
                           THE_DEPLOYMENT_ADAPTER: _a_module_reading(*AN_ADAPTER_SAYING_THEM)}) \
        .when(lambda: the_port_types_shaped_like_their_vendor(
            sources, NOTHING_JUSTIFIED, NOTHING_ARGUS_S)) \
        .then(_these_types_are_reported(
            [(THE_DEPLOYMENT_PORT, "DeploymentRecord", "argocd", THE_VENDOR_S_KEYS)]))


@pytest.mark.unit
@pytest.mark.parametrize("member", [
    pytest.param(("    AHEAD = 'ahead'", "    BEHIND = 'behind'"), id="by-value"),
    pytest.param(("    AHEAD = auto()", "    BEHIND = auto()"), id="by-name")
])
def test_a_port_enum_whose_members_its_adapter_says_on_the_wire_is_reported(
    member: tuple[str, str]
) -> None:
    # An enum with a member per value of the vendor's is the vendor's set,
    # whichever of its name or its value repeats it.
    Scenario() \
        .given(sources := {
            "code_host.port": _a_module_reading("class Relation(Enum):", *member),
            "code_host.github": _a_module_reading("STATUSES = ('ahead', 'behind')")
        }) \
        .when(lambda: the_port_types_shaped_like_their_vendor(
            sources, NOTHING_JUSTIFIED, NOTHING_ARGUS_S)) \
        .then(_these_types_are_reported(
            [("code_host.port", "Relation", "github", ["AHEAD", "BEHIND"])]))


@pytest.mark.unit
@pytest.mark.parametrize("annotation", [
    pytest.param(THE_VENDOR_S_PHASES, id="bare"),
    pytest.param(f"{THE_VENDOR_S_PHASES} | None", id="or-none"),
    pytest.param(f"Optional[{THE_VENDOR_S_PHASES}]", id="optional"),
    pytest.param(f"Annotated[{THE_VENDOR_S_PHASES}, Field(min_length=1)]", id="annotated")
])
def test_a_port_field_typed_as_the_vendor_s_literal_values_is_reported(annotation: str) -> None:
    # A `Literal` is a set of the vendor's values as much as an enum is,
    # wherever in the annotation it stands.
    Scenario() \
        .given(sources := {
            THE_DEPLOYMENT_PORT: _a_module_reading("class Operation:", f"    state: {annotation}"),
            THE_DEPLOYMENT_ADAPTER: _a_module_reading(*AN_ADAPTER_SAYING_THE_PHASES)
        }) \
        .when(lambda: the_port_types_shaped_like_their_vendor(
            sources, NOTHING_JUSTIFIED, NOTHING_ARGUS_S)) \
        .then(_these_types_are_reported(
            [(THE_DEPLOYMENT_PORT, "Operation", "argocd", ["Running", "Succeeded"])]))


@pytest.mark.unit
@pytest.mark.parametrize("alias", [
    pytest.param(f"type Phase = {THE_VENDOR_S_PHASES}", id="type-statement"),
    pytest.param(f"Phase: TypeAlias = {THE_VENDOR_S_PHASES}", id="annotated-type-alias"),
    pytest.param(f"Phase = {THE_VENDOR_S_PHASES}", id="bare-assignment")
])
def test_a_port_alias_of_the_vendor_s_literal_values_is_reported(alias: str) -> None:
    # An alias is a type of its own, its names the values it stands for.
    Scenario() \
        .given(sources := {THE_DEPLOYMENT_PORT: _a_module_reading(alias),
                           THE_DEPLOYMENT_ADAPTER: _a_module_reading(
                               *AN_ADAPTER_SAYING_THE_PHASES)}) \
        .when(lambda: the_port_types_shaped_like_their_vendor(
            sources, NOTHING_JUSTIFIED, NOTHING_ARGUS_S)) \
        .then(_these_types_are_reported(
            [(THE_DEPLOYMENT_PORT, "Phase", "argocd", ["Running", "Succeeded"])]))


@pytest.mark.unit
def test_a_module_level_constant_that_is_no_literal_is_no_type() -> None:
    # A tuple of the vendor's strings in a port is a value, not a type
    # declared to carry them.
    Scenario() \
        .given(sources := {
            THE_DEPLOYMENT_PORT: _a_module_reading("PHASES = ('Running', 'Succeeded')"),
            THE_DEPLOYMENT_ADAPTER: _a_module_reading(*AN_ADAPTER_SAYING_THE_PHASES)
        }) \
        .when(lambda: the_port_types_shaped_like_their_vendor(
            sources, NOTHING_JUSTIFIED, NOTHING_ARGUS_S)) \
        .then(_these_types_are_reported([]))


@pytest.mark.unit
@pytest.mark.parametrize(("door", "re_export", "the_adapter_s_import"), [
    pytest.param(THE_EVIDENCE_S_DOOR,
                 ("from evidence_contract.metrics import MetricBucket as MetricBucket",),
                 ("from evidence_contract import MetricBucket",),
                 id="another-package-s-front-door"),
    pytest.param(THE_EVIDENCE_S_DOOR,
                 ("from .metrics import MetricBucket as MetricBucket",),
                 ("from evidence_contract import MetricBucket",),
                 id="a-front-door-importing-relatively"),
    pytest.param(THE_EVIDENCE_S_DOOR,
                 ("from evidence_contract.metrics import MetricBucket as MetricBucket",),
                 ("def read() -> None:", "    from evidence_contract import MetricBucket"),
                 id="an-import-inside-a-function"),
    pytest.param("metrics_source.prometheus_units",
                 ("from evidence_contract.metrics import MetricBucket as MetricBucket",),
                 ("from metrics_source.prometheus_units import MetricBucket",),
                 id="a-sibling-adapter-s-module")
])
def test_a_type_an_adapter_imports_through_a_re_export_is_held_where_it_is_declared(
    door: str, re_export: tuple[str, ...], the_adapter_s_import: tuple[str, ...]
) -> None:
    # What an adapter builds its vendor's answers into crosses out of it,
    # whichever module declares it, whichever it is imported through, and
    # wherever in the adapter: the re-export is followed to the declaration.
    Scenario() \
        .given(sources := {
            door: _a_module_reading(*re_export),
            THE_EVIDENCE_S_METRICS: _a_module_reading(*AN_EVIDENCE_RECORD),
            THE_METRICS_ADAPTER: _a_module_reading(*the_adapter_s_import,
                                                   *AN_ADAPTER_KEYING_ITS_TABLES_BY_THEM[1:])
        }) \
        .when(lambda: the_port_types_shaped_like_their_vendor(
            sources, NOTHING_JUSTIFIED, NOTHING_ARGUS_S)) \
        .then(_these_types_are_reported(
            [(THE_EVIDENCE_S_METRICS, "MetricBucket", "prometheus", THE_EVIDENCE_RECORD_S_FIELDS)]))


@pytest.mark.unit
@pytest.mark.parametrize(("saying_them", "reported"), [
    pytest.param("metrics_source.prometheus_units",
                 [(THE_EVIDENCE_S_METRICS, "MetricBucket", "prometheus",
                   THE_EVIDENCE_RECORD_S_FIELDS)],
                 id="a-sibling-of-the-vendor-s-in-its-package"),
    pytest.param("alerting_platform.prometheus_rules", [],
                 id="a-module-of-the-vendor-s-in-another-package")
])
def test_a_type_an_adapter_imports_is_held_to_its_vendor_s_wire_across_its_package(
    saying_them: str, reported: list[tuple[str, str, str, list[str]]]
) -> None:
    # The module that builds the record is seldom the one that says the keys:
    # the vendor's wire is everything its modules in the package say, and no
    # more.
    Scenario() \
        .given(sources := {
            THE_EVIDENCE_S_METRICS: _a_module_reading(*AN_EVIDENCE_RECORD),
            THE_METRICS_ADAPTER: _a_module_reading(
                "from evidence_contract.metrics import MetricBucket"),
            saying_them: _a_module_reading(*AN_ADAPTER_KEYING_ITS_TABLES_BY_THEM[1:])
        }) \
        .when(lambda: the_port_types_shaped_like_their_vendor(
            sources, NOTHING_JUSTIFIED, NOTHING_ARGUS_S)) \
        .then(_these_types_are_reported(reported))


@pytest.mark.unit
@pytest.mark.parametrize("imported_from", [
    pytest.param("deployment_platform.argocd.history", id="from-the-adapter-itself"),
    pytest.param("deployment_platform", id="through-a-front-door")
])
def test_a_type_an_adapter_declares_is_not_held(imported_from: str) -> None:
    # Inside its vendor's modules an adapter's own records may mirror its wire,
    # whichever door another of them imports one through.
    Scenario() \
        .given(sources := {
            "deployment_platform.__init__": _a_module_reading(
                "from deployment_platform.argocd.history import DeploymentRecord"),
            "deployment_platform.argocd.history": _a_module_reading(
                *A_RECORD_OF_THE_VENDOR_S_KEYS),
            THE_DEPLOYMENT_ADAPTER: _a_module_reading(
                f"from {imported_from} import DeploymentRecord",
                *AN_ADAPTER_SAYING_THEM)
        }) \
        .when(lambda: the_port_types_shaped_like_their_vendor(
            sources, NOTHING_JUSTIFIED, NOTHING_ARGUS_S)) \
        .then(_these_types_are_reported([]))


@pytest.mark.unit
def test_a_type_no_adapter_imports_outside_a_port_is_not_held() -> None:
    # An evidence record that no adapter reads nor builds carries no
    # vendor's answers, whatever its words.
    Scenario() \
        .given(sources := {
            THE_EVIDENCE_S_METRICS: _a_module_reading(*AN_EVIDENCE_RECORD),
            THE_METRICS_ADAPTER: _a_module_reading(*AN_ADAPTER_KEYING_ITS_TABLES_BY_THEM[1:])
        }) \
        .when(lambda: the_port_types_shaped_like_their_vendor(
            sources, NOTHING_JUSTIFIED, NOTHING_ARGUS_S)) \
        .then(_these_types_are_reported([]))


@pytest.mark.unit
def test_words_an_adapter_lists_as_argus_s_own_pass() -> None:
    # The adapter's own tables keyed by the record's fields send no key to
    # the vendor; listed, they are not its wire.
    Scenario() \
        .given(sources := {
            THE_EVIDENCE_S_METRICS: _a_module_reading(*AN_EVIDENCE_RECORD),
            THE_METRICS_ADAPTER: _a_module_reading(
                "from evidence_contract.metrics import MetricBucket",
                *AN_ADAPTER_KEYING_ITS_TABLES_BY_THEM[1:])
        }) \
        .when(lambda: the_port_types_shaped_like_their_vendor(
            sources, NOTHING_JUSTIFIED,
            {THE_METRICS_ADAPTER: (frozenset(THE_EVIDENCE_RECORD_S_FIELDS), DONT_CARE_WHY)})) \
        .then(_these_types_are_reported([]))


@pytest.mark.unit
@pytest.mark.parametrize("adapter", [
    pytest.param(("logger = logging.getLogger(__name__)",
                  "logger.info('deployedAt', extra={'initiatedBy': 1})"), id="a-logging-call"),
    pytest.param(("_logger: Logger = getLogger(__name__)",
                  "_logger.warning('x', extra={'deployedAt': 1, 'initiatedBy': 2})"),
                 id="an-annotated-logger"),
    pytest.param(("def tell(log: logging.Logger) -> None:",
                  "    log.error('deployedAt', extra={'initiatedBy': 1})"),
                 id="a-logger-handed-in"),
    pytest.param(("logger = logging.getLogger(__name__)",
                  "def tell() -> None:",
                  "    logger.info('deployedAt', extra={'initiatedBy': 1})"),
                 id="the-module-s-logger-in-a-function"),
    pytest.param(("def tell(log: Logger) -> None:",
                  "    def inner() -> None:",
                  "        log.info('deployedAt', extra={'initiatedBy': 1})"),
                 id="a-logger-handed-in-seen-by-a-function-inside")
])
def test_names_an_adapter_says_only_to_its_log_pass(adapter: tuple[str, ...]) -> None:
    # A logging call's message and the keys of its `extra` reach no vendor.
    Scenario() \
        .given(sources := {THE_DEPLOYMENT_PORT: _a_module_reading(*A_RECORD_OF_THE_VENDOR_S_KEYS),
                           THE_DEPLOYMENT_ADAPTER: _a_module_reading(*adapter)}) \
        .when(lambda: the_port_types_shaped_like_their_vendor(
            sources, NOTHING_JUSTIFIED, NOTHING_ARGUS_S)) \
        .then(_these_types_are_reported([]))


@pytest.mark.unit
@pytest.mark.parametrize("adapter", [
    pytest.param(("logger = logging.getLogger(__name__)",
                  "logger.info('%s', 'deployedAt', extra={'x': 'initiatedBy'})"),
                 id="its-other-arguments-and-extra-s-values"),
    pytest.param(("logger = logging.getLogger(__name__)",
                  "logger.info('x', extra={'y': answer['deployedAt'],",
                  "                        'z': answer['initiatedBy']})"),
                 id="the-vendor-s-answer-read-as-it-is-logged")
])
def test_what_a_logging_call_hands_over_as_code_is_on_the_wire(adapter: tuple[str, ...]) -> None:
    # Past its message and the keys of its `extra`, a logging call is handed
    # code - which may read the vendor's answer on the way in.
    Scenario() \
        .given(sources := {THE_DEPLOYMENT_PORT: _a_module_reading(*A_RECORD_OF_THE_VENDOR_S_KEYS),
                           THE_DEPLOYMENT_ADAPTER: _a_module_reading(*adapter)}) \
        .when(lambda: the_port_types_shaped_like_their_vendor(
            sources, NOTHING_JUSTIFIED, NOTHING_ARGUS_S)) \
        .then(_these_types_are_reported(
            [(THE_DEPLOYMENT_PORT, "DeploymentRecord", "argocd", THE_VENDOR_S_KEYS)]))


@pytest.mark.unit
@pytest.mark.parametrize("adapter", [
    pytest.param(("def tell(log: Logger) -> None:",
                  "    log.info('x')",
                  "def read(log: Answer) -> None:",
                  "    log.get('deployedAt'), log.get('initiatedBy')"),
                 id="another-function-s-parameter-of-the-name"),
    pytest.param(("logger = logging.getLogger(__name__)",
                  "def read(answer: Answer) -> None:",
                  "    logger = answer",
                  "    logger.get('deployedAt'), logger.get('initiatedBy')"),
                 id="the-module-s-logger-rebound-in-a-function"),
    pytest.param(("class Reader:",
                  "    log = logging.getLogger(__name__)",
                  "    def read(self) -> None:",
                  "        log.get('deployedAt'), log.get('initiatedBy')"),
                 id="a-class-s-logger-unseen-by-its-methods")
])
def test_a_call_on_a_name_that_is_no_logger_where_it_is_called_is_on_the_wire(
    adapter: tuple[str, ...]
) -> None:
    # A name is a logger where Python binds it to one, scope by scope - not
    # wherever it is spelled the same.
    Scenario() \
        .given(sources := {THE_DEPLOYMENT_PORT: _a_module_reading(*A_RECORD_OF_THE_VENDOR_S_KEYS),
                           THE_DEPLOYMENT_ADAPTER: _a_module_reading(*adapter)}) \
        .when(lambda: the_port_types_shaped_like_their_vendor(
            sources, NOTHING_JUSTIFIED, NOTHING_ARGUS_S)) \
        .then(_these_types_are_reported(
            [(THE_DEPLOYMENT_PORT, "DeploymentRecord", "argocd", THE_VENDOR_S_KEYS)]))


@pytest.mark.unit
def test_the_fields_a_model_s_copy_updates_are_on_the_wire() -> None:
    # The keys of a copy's update are the copied model's own fields - the
    # vendor's, where the model is its SDK's: nothing tells the two apart.
    Scenario() \
        .given(sources := {
            THE_DEPLOYMENT_PORT: _a_module_reading(*A_RECORD_OF_THE_VENDOR_S_KEYS),
            THE_DEPLOYMENT_ADAPTER: _a_module_reading(
                "entry = entry.model_copy(update={'deployedAt': 1, 'initiatedBy': 2})")
        }) \
        .when(lambda: the_port_types_shaped_like_their_vendor(
            sources, NOTHING_JUSTIFIED, NOTHING_ARGUS_S)) \
        .then(_these_types_are_reported(
            [(THE_DEPLOYMENT_PORT, "DeploymentRecord", "argocd", THE_VENDOR_S_KEYS)]))


@pytest.mark.unit
def test_an_f_string_s_literal_parts_are_read_as_one_string() -> None:
    # A sentence handed to an exception is one string; a part of it that
    # happens to read as a key is not the vendor's key.
    Scenario() \
        .given(sources := {
            THE_DEPLOYMENT_PORT: _a_module_reading(*A_RECORD_OF_THE_VENDOR_S_KEYS),
            THE_DEPLOYMENT_ADAPTER: _a_module_reading(
                "raise ValueError(f'deployedAt [{when}] initiatedBy [{who}]')")
        }) \
        .when(lambda: the_port_types_shaped_like_their_vendor(
            sources, NOTHING_JUSTIFIED, NOTHING_ARGUS_S)) \
        .then(_these_types_are_reported([]))


@pytest.mark.unit
@pytest.mark.parametrize("adapter", [
    pytest.param(("KEYS = (f'{PREFIX}deployedAt', f'{PREFIX}initiatedBy')",),
                 id="an-f-string-that-is-the-key"),
    pytest.param(("said = f\"{answer['deployedAt']} by {answer['initiatedBy']}\"",),
                 id="a-key-read-inside-a-placeholder")
])
def test_the_vendor_s_keys_an_f_string_says_are_on_the_wire(adapter: tuple[str, ...]) -> None:
    # Joined, an f-string is still the key where that is all it says - and
    # the code inside its placeholders is read as any code is.
    Scenario() \
        .given(sources := {THE_DEPLOYMENT_PORT: _a_module_reading(*A_RECORD_OF_THE_VENDOR_S_KEYS),
                           THE_DEPLOYMENT_ADAPTER: _a_module_reading(*adapter)}) \
        .when(lambda: the_port_types_shaped_like_their_vendor(
            sources, NOTHING_JUSTIFIED, NOTHING_ARGUS_S)) \
        .then(_these_types_are_reported(
            [(THE_DEPLOYMENT_PORT, "DeploymentRecord", "argocd", THE_VENDOR_S_KEYS)]))


@pytest.mark.unit
def test_a_call_on_a_name_that_is_no_logger_is_on_the_wire() -> None:
    # A request is a call too: only the module's loggers keep what they are
    # handed.
    Scenario() \
        .given(sources := {
            THE_DEPLOYMENT_PORT: _a_module_reading(*A_RECORD_OF_THE_VENDOR_S_KEYS),
            THE_DEPLOYMENT_ADAPTER: _a_module_reading(
                "client = httpx.Client()",
                "client.post('/x', json={'deployedAt': 1, 'initiatedBy': 2})")
        }) \
        .when(lambda: the_port_types_shaped_like_their_vendor(
            sources, NOTHING_JUSTIFIED, NOTHING_ARGUS_S)) \
        .then(_these_types_are_reported(
            [(THE_DEPLOYMENT_PORT, "DeploymentRecord", "argocd", THE_VENDOR_S_KEYS)]))


@pytest.mark.unit
def test_one_name_in_common_with_the_vendor_s_wire_passes() -> None:
    # A single word the vendor also says is shared vocabulary, not its shape.
    Scenario() \
        .given(sources := {
            THE_DEPLOYMENT_PORT: _a_module_reading("class DeploymentRecord:",
                                                   "    deployed_at: str",
                                                   "    started_by: str"),
            THE_DEPLOYMENT_ADAPTER: _a_module_reading(*AN_ADAPTER_SAYING_THEM)
        }) \
        .when(lambda: the_port_types_shaped_like_their_vendor(
            sources, NOTHING_JUSTIFIED, NOTHING_ARGUS_S)) \
        .then(_these_types_are_reported([]))


@pytest.mark.unit
def test_names_an_adapter_says_only_in_prose_pass() -> None:
    # An adapter explaining its vendor's keys is not putting them on the wire.
    Scenario() \
        .given(sources := {
            THE_DEPLOYMENT_PORT: _a_module_reading(*A_RECORD_OF_THE_VENDOR_S_KEYS),
            THE_DEPLOYMENT_ADAPTER: _a_module_reading(
                '"""Each entry says deployedAt and initiatedBy."""')
        }) \
        .when(lambda: the_port_types_shaped_like_their_vendor(
            sources, NOTHING_JUSTIFIED, NOTHING_ARGUS_S)) \
        .then(_these_types_are_reported([]))


@pytest.mark.unit
def test_names_another_port_s_adapter_says_pass() -> None:
    # A port is held to its own adapters' wire; another vendor saying the same
    # words is about another port.
    Scenario() \
        .given(sources := {
            THE_DEPLOYMENT_PORT: _a_module_reading(*A_RECORD_OF_THE_VENDOR_S_KEYS),
            "code_host.github": _a_module_reading(*AN_ADAPTER_SAYING_THEM)
        }) \
        .when(lambda: the_port_types_shaped_like_their_vendor(
            sources, NOTHING_JUSTIFIED, NOTHING_ARGUS_S)) \
        .then(_these_types_are_reported([]))


@pytest.mark.unit
def test_a_module_that_is_not_a_port_is_not_held_to_its_vendor_s_shape() -> None:
    # Inside its package an adapter's own records may mirror its wire; only
    # the port is what every other module reads.
    Scenario() \
        .given(sources := {
            "deployment_platform.argocd.history": _a_module_reading(
                *A_RECORD_OF_THE_VENDOR_S_KEYS),
            THE_DEPLOYMENT_ADAPTER: _a_module_reading(*AN_ADAPTER_SAYING_THEM)
        }) \
        .when(lambda: the_port_types_shaped_like_their_vendor(
            sources, NOTHING_JUSTIFIED, NOTHING_ARGUS_S)) \
        .then(_these_types_are_reported([]))


@pytest.mark.unit
def test_a_port_type_whose_every_matched_name_is_covered_passes() -> None:
    Scenario() \
        .given(sources := {THE_DEPLOYMENT_PORT: _a_module_reading(*A_RECORD_OF_THE_VENDOR_S_KEYS),
                           THE_DEPLOYMENT_ADAPTER: _a_module_reading(*AN_ADAPTER_SAYING_THEM)}) \
        .when(lambda: the_port_types_shaped_like_their_vendor(
            sources, BOTH_NAMES_JUSTIFIED, NOTHING_ARGUS_S)) \
        .then(_these_types_are_reported([]))


@pytest.mark.unit
def test_a_matched_name_the_reason_does_not_cover_is_reported() -> None:
    # A reason written for two names says nothing of a third: the vendor's
    # sync policy arriving beside them is reported, and only it.
    Scenario() \
        .given(sources := {
            THE_DEPLOYMENT_PORT: _a_module_reading(*A_RECORD_OF_THE_VENDOR_S_KEYS,
                                                   "    sync_policy: str"),
            THE_DEPLOYMENT_ADAPTER: _a_module_reading(*AN_ADAPTER_SAYING_THEM,
                                                      "SYNC_POLICY = 'syncPolicy'")
        }) \
        .when(lambda: the_port_types_shaped_like_their_vendor(
            sources, BOTH_NAMES_JUSTIFIED, NOTHING_ARGUS_S)) \
        .then(_these_types_are_reported(
            [(THE_DEPLOYMENT_PORT, "DeploymentRecord", "argocd", ["sync_policy"])]))


@pytest.mark.unit
@pytest.mark.parametrize(("adapter", "stale"), [
    pytest.param(("DEPLOYED_AT = 'deployedAt'",), THE_VENDOR_S_KEYS,
                 id="no-longer-shaped-like-it"),
    pytest.param((), THE_VENDOR_S_KEYS, id="no-adapter-says-anything")
])
def test_a_justification_for_a_type_no_longer_shaped_like_its_vendor_is_stale(
    adapter: tuple[str, ...], stale: list[str]
) -> None:
    # A reason outliving its type would let the vendor's shape back in with
    # nobody having decided it should.
    Scenario() \
        .given(sources := {THE_DEPLOYMENT_PORT: _a_module_reading(*A_RECORD_OF_THE_VENDOR_S_KEYS),
                           THE_DEPLOYMENT_ADAPTER: _a_module_reading(*adapter)}) \
        .when(lambda: the_stale_justifications(sources, BOTH_NAMES_JUSTIFIED, NOTHING_ARGUS_S)) \
        .then(_these_allowances_are_stale(
            [f"{THE_DEPLOYMENT_PORT}.DeploymentRecord: {name}" for name in stale]))


@pytest.mark.unit
def test_a_covered_name_that_no_longer_matches_is_stale() -> None:
    # The type still the vendor's shape, by two other names: the reason's
    # third name would let that field back in unseen.
    Scenario() \
        .given(sources := {THE_DEPLOYMENT_PORT: _a_module_reading(*A_RECORD_OF_THE_VENDOR_S_KEYS),
                           THE_DEPLOYMENT_ADAPTER: _a_module_reading(*AN_ADAPTER_SAYING_THEM)}) \
        .when(lambda: the_stale_justifications(
            sources,
            {THE_DEPLOYMENT_PORT: {"DeploymentRecord": (
                frozenset({*THE_VENDOR_S_KEYS, "repo_url"}), DONT_CARE_WHY)}},
            NOTHING_ARGUS_S)) \
        .then(_these_allowances_are_stale([f"{THE_DEPLOYMENT_PORT}.DeploymentRecord: repo_url"]))


@pytest.mark.unit
def test_a_justification_for_a_type_that_is_not_there_is_stale() -> None:
    Scenario() \
        .given(sources := {THE_DEPLOYMENT_PORT: _a_module_reading("class Mark:", "    by: str"),
                           THE_DEPLOYMENT_ADAPTER: _a_module_reading(*AN_ADAPTER_SAYING_THEM)}) \
        .when(lambda: the_stale_justifications(sources, BOTH_NAMES_JUSTIFIED, NOTHING_ARGUS_S)) \
        .then(_these_allowances_are_stale(
            [f"{THE_DEPLOYMENT_PORT}.DeploymentRecord: {name}" for name in THE_VENDOR_S_KEYS]))


@pytest.mark.unit
def test_a_justification_still_needed_is_not_stale() -> None:
    Scenario() \
        .given(sources := {THE_DEPLOYMENT_PORT: _a_module_reading(*A_RECORD_OF_THE_VENDOR_S_KEYS),
                           THE_DEPLOYMENT_ADAPTER: _a_module_reading(*AN_ADAPTER_SAYING_THEM)}) \
        .when(lambda: the_stale_justifications(sources, BOTH_NAMES_JUSTIFIED, NOTHING_ARGUS_S)) \
        .then(_these_allowances_are_stale([]))


@pytest.mark.unit
def test_words_listed_as_argus_s_for_an_adapter_s_package_pass_in_each_of_its_modules() -> None:
    Scenario() \
        .given(sources := {
            THE_DEPLOYMENT_PORT: _a_module_reading(*A_RECORD_OF_THE_VENDOR_S_KEYS),
            THE_DEPLOYMENT_ADAPTER: _a_module_reading(AN_ADAPTER_SAYING_THEM[0]),
            "deployment_platform.argocd.history": _a_module_reading(AN_ADAPTER_SAYING_THEM[1])
        }) \
        .when(lambda: the_port_types_shaped_like_their_vendor(
            sources, NOTHING_JUSTIFIED,
            {"deployment_platform.argocd": (frozenset(THE_VENDOR_S_KEYS), DONT_CARE_WHY)})) \
        .then(_these_types_are_reported([]))


@pytest.mark.unit
@pytest.mark.parametrize(("adapter", "stale"), [
    pytest.param(AN_ADAPTER_SAYING_THEM[:1], ["initiated_by"], id="said-by-none-of-its-modules"),
    pytest.param(AN_ADAPTER_SAYING_THEM, [], id="said-by-one-of-them")
])
def test_a_word_listed_for_an_adapter_s_package_is_stale_once_none_of_its_modules_says_it(
    adapter: tuple[str, ...], stale: list[str]
) -> None:
    Scenario() \
        .given(sources := {"deployment_platform.argocd.history": _a_module_reading("X = 1"),
                           THE_DEPLOYMENT_ADAPTER: _a_module_reading(*adapter)}) \
        .when(lambda: the_stale_own_words(
            sources,
            {"deployment_platform.argocd": (frozenset(THE_VENDOR_S_KEYS), DONT_CARE_WHY)})) \
        .then(_these_allowances_are_stale(
            [f"deployment_platform.argocd: {word}" for word in stale]))


@pytest.mark.unit
@pytest.mark.parametrize("adapter", [
    pytest.param(AN_ADAPTER_KEYING_ITS_TABLES_BY_THEM[:1], id="no-longer-said"),
    pytest.param(("logger = logging.getLogger(__name__)",
                  "logger.info('x', extra={'error_rate': 1, 'p95_ms': 2})"),
                 id="said-only-in-a-log")
])
def test_a_word_listed_as_argus_s_that_its_adapter_no_longer_hands_to_code_is_stale(
    adapter: tuple[str, ...]
) -> None:
    # An allowance outliving its word would let the vendor's own word back in
    # with nobody having decided it should.
    Scenario() \
        .given(sources := {THE_METRICS_ADAPTER: _a_module_reading(*adapter)}) \
        .when(lambda: the_stale_own_words(
            sources,
            {THE_METRICS_ADAPTER: (frozenset(THE_EVIDENCE_RECORD_S_FIELDS), DONT_CARE_WHY)})) \
        .then(_these_allowances_are_stale(
            [f"{THE_METRICS_ADAPTER}: {word}" for word in THE_EVIDENCE_RECORD_S_FIELDS]))


@pytest.mark.unit
def test_a_word_listed_as_argus_s_for_an_adapter_that_is_not_there_is_stale() -> None:
    Scenario() \
        .given(sources := {THE_EVIDENCE_S_METRICS: _a_module_reading(*AN_EVIDENCE_RECORD)}) \
        .when(lambda: the_stale_own_words(
            sources, {THE_METRICS_ADAPTER: (frozenset({"error_rate"}), DONT_CARE_WHY)})) \
        .then(_these_allowances_are_stale([f"{THE_METRICS_ADAPTER}: error_rate"]))


@pytest.mark.unit
def test_a_word_listed_as_argus_s_its_adapter_still_says_is_not_stale() -> None:
    Scenario() \
        .given(sources := {THE_METRICS_ADAPTER: _a_module_reading(
            *AN_ADAPTER_KEYING_ITS_TABLES_BY_THEM)}) \
        .when(lambda: the_stale_own_words(
            sources,
            {THE_METRICS_ADAPTER: (frozenset(THE_EVIDENCE_RECORD_S_FIELDS), DONT_CARE_WHY)})) \
        .then(_these_allowances_are_stale([]))


def _it_goes_round(dependencies: Mapping[str, set[str]]) -> Assertion[list[str]]:
    """The packages reported are a way round these dependencies: each depends on the
    one after it, and the last is the first."""
    def assertion(circle: list[str]) -> bool:
        goes_round = (len(circle) > 1 and circle[0] == circle[-1]
                      and all(following in dependencies[package]
                              for package, following in pairwise(circle)))

        if not goes_round:
            raise AssertionError(
                f"Expected a way round the dependencies {dict(dependencies)}, got {circle}."
            )

        return True

    return assertion


def _these_types_are_reported(
    expected: list[tuple[str, str, str, list[str]]]
) -> Assertion[list[tuple[str, int, str, str, list[str]]]]:
    """Exactly these, as the module declaring the type, the type, the vendor
    whose shape it has and the names that matched past any reason - the line
    being whichever the source put it on."""
    def assertion(reported: list[tuple[str, int, str, str, list[str]]]) -> bool:
        shaped = [(module, type_name, vendor, names)
                  for module, _, type_name, vendor, names in reported]

        if shaped != expected:
            raise AssertionError(f"Expected {expected} reported, got {shaped}.")

        return True

    return assertion


def _these_vendor_names_are_refused(
    expected: list[tuple[str, str, str]]
) -> Assertion[list[tuple[str, int, str, str]]]:
    """Exactly these, as the module, the vendor and what named it - the line
    being whichever the one-line source put it on."""
    def assertion(refused: list[tuple[str, int, str, str]]) -> bool:
        named = [(module, vendor, said) for module, _, vendor, said in refused]

        if named != expected:
            raise AssertionError(f"Expected {expected} refused, got {named}.")

        return True

    return assertion


def _these_vendor_names_are_refused_at(
    expected: list[tuple[str, int, str, str]]
) -> Assertion[list[tuple[str, int, str, str]]]:
    """Exactly these, line included."""
    def assertion(refused: list[tuple[str, int, str, str]]) -> bool:
        if refused != expected:
            raise AssertionError(f"Expected {expected} refused, got {refused}.")

        return True

    return assertion


def _these_allowances_are_stale(expected: list[str]) -> Assertion[list[str]]:
    def assertion(stale: list[str]) -> bool:
        if stale != expected:
            raise AssertionError(f"Expected the allowances {expected} stale, got {stale}.")

        return True

    return assertion


def _the_reads_refused_are_on_lines(expected: list[int]
                                    ) -> Assertion[list[tuple[str, int, str]]]:
    """Exactly these lines refused, in whichever module the source was."""
    def assertion(refused: list[tuple[str, int, str]]) -> bool:
        lines = sorted({line for _, line, _ in refused})

        if lines != expected:
            raise AssertionError(
                f"Expected the environment read on lines {expected} refused, got {refused}."
            )

        return True

    return assertion


def _a_module_reading(*lines: str) -> str:
    return "\n".join(lines) + "\n"


def _a_choice_of_the_chat_platform(*choosing: str) -> dict[str, str]:
    """The module of `apps.adapters` that chooses the chat platform, reading so, with
    the settings it names declared as they are."""
    return {THE_CHAT_S_CHOICE: _a_module_reading(*choosing),
            SLACK_S_ADAPTER: _a_module_reading(*SLACK_S_SETTINGS),
            "core.config": _a_module_reading(*THE_KERNEL_S_BASE)}


def _a_workspace_declaring(*declaring: str) -> dict[str, str]:
    return {"core.config": _a_module_reading(*THE_KERNEL_S_BASES),
            "core.__init__": _a_module_reading(THE_KERNEL_S_FRONT_DOOR),
            A_MODULE_S_SETTINGS: _a_module_reading(*RUN_SETTINGS),
            ANOTHER_MODULE: _a_module_reading(*declaring)}


def _these_write_sides_are_refused(expected: list[tuple[str, int]]
                                   ) -> Assertion[list[tuple[str, int]]]:
    def assertion(refused: list[tuple[str, int]]) -> bool:
        if refused != expected:
            raise AssertionError(
                f"Expected the write sides named at {expected} refused, got {refused}."
            )

        return True

    return assertion


def _these_tool_calls_are_reported(expected: list[tuple[str, int]]
                                   ) -> Assertion[list[tuple[str, int]]]:
    def assertion(reported: list[tuple[str, int]]) -> bool:
        if reported != expected:
            raise AssertionError(
                f"Expected the tool calls filed at {expected} reported, got {reported}."
            )

        return True

    return assertion


def _these_admissions_are_refused(expected: list[tuple[str, int]]
                                  ) -> Assertion[list[tuple[str, int]]]:
    def assertion(refused: list[tuple[str, int]]) -> bool:
        if refused != expected:
            raise AssertionError(
                f"Expected the admissions at {expected} refused, got {refused}."
            )

        return True

    return assertion


def _these_are_reported_past_a_door(expected: list[tuple[str, int, str]]
                                    ) -> Assertion[list[tuple[str, int, str]]]:
    def assertion(reported: list[tuple[str, int, str]]) -> bool:
        if reported != expected:
            raise AssertionError(
                f"Expected the modules reached past a door to be {expected}, got {reported}."
            )

        return True

    return assertion


def _these_suite_imports_are_refused(expected: list[tuple[str, int, str]]
                                     ) -> Assertion[list[tuple[str, int, str]]]:
    def assertion(refused: list[tuple[str, int, str]]) -> bool:
        if refused != expected:
            raise AssertionError(
                f"Expected the suite imports at {expected} refused, got {refused}."
            )

        return True

    return assertion


@pytest.mark.unit
def test_the_kernel_importing_a_third_party_beyond_its_own_is_refused() -> None:
    # The kernel is installed by every module, so a driver it imported would be
    # in every process - the web page as much as the walk.
    Scenario() \
        .given(a_graph := _a_graph_with(("core.stored", "psycopg"))) \
        .when(lambda: the_kernel_s_imports_past_its_third_parties(a_graph)) \
        .then(_these_are_refused([("core.stored", "psycopg")]))


@pytest.mark.unit
def test_the_kernel_importing_its_own_third_parties_and_the_standard_library_passes() -> None:
    Scenario() \
        .given(a_graph := _a_graph_with(("core.config", "pydantic"), ("core.clock", "json"))) \
        .when(lambda: the_kernel_s_imports_past_its_third_parties(a_graph)) \
        .then(_these_are_refused([]))


@pytest.mark.unit
def test_a_third_party_imported_outside_the_kernel_is_not_the_kernel_s() -> None:
    # The package that speaks the driver is where the driver belongs.
    Scenario() \
        .given(a_graph := _a_graph_with(("postgres.db", "psycopg"))) \
        .when(lambda: the_kernel_s_imports_past_its_third_parties(a_graph)) \
        .then(_these_are_refused([]))


@pytest.mark.unit
def test_the_kernel_importing_opentelemetry_is_refused() -> None:
    # Even its API: a module that opens spans takes the API itself, and the
    # kernel naming it would install it into every module - the web page's
    # renderer as much as the walk.
    Scenario() \
        .given(a_graph := _a_graph_with(("core.telemetry", "opentelemetry"))) \
        .when(lambda: the_kernel_s_imports_past_its_third_parties(a_graph)) \
        .then(_these_are_refused([("core.telemetry", "opentelemetry")]))


# The kernel's configuration, declaring its own two and nothing else.
THE_KERNEL_S_OWN = ["pydantic>=2.0", "pydantic-settings>=2.0"]


@pytest.mark.unit
@pytest.mark.parametrize(("configuration", "refused"), [
    pytest.param({"project": {"dependencies": THE_KERNEL_S_OWN}}, [],
                 id="its-own-two"),
    pytest.param({"project": {"dependencies": [*THE_KERNEL_S_OWN, "opentelemetry-api>=1.45"]}},
                 ["opentelemetry-api"],
                 id="the-telemetry-api-beside-them"),
    pytest.param({"project": {"dependencies": [*THE_KERNEL_S_OWN, "psycopg[binary]>=3.1"]}},
                 ["psycopg"],
                 id="a-driver-beside-them"),
    pytest.param({"project": {"dependencies": THE_KERNEL_S_OWN,
                              "optional-dependencies": {"migrations": ["alembic>=1.20.0"]}}},
                 ["alembic"],
                 id="an-extra")
])
def test_the_kernel_declaring_a_third_party_beyond_its_own_is_refused(
    configuration: dict[str, object], refused: list[str]
) -> None:
    # A dependency nothing imports is installed all the same, and an extra is
    # one an importer opts into: the kernel has neither to offer.
    Scenario() \
        .when(lambda: the_kernel_s_dependencies_past_its_own(configuration)) \
        .then(the_answer_was(refused))


@pytest.mark.unit
@pytest.mark.parametrize(("root", "late"), [
    pytest.param(("def main() -> None:",
                  "    the_clock()",
                  "    serve()"), [],
                 id="the-clock-first"),
    pytest.param(("def main() -> None:",
                  "    \"\"\"The process.\"\"\"",
                  "    the_clock()",
                  "    serve()"), [],
                 id="the-clock-first-after-the-docstring"),
    pytest.param(("def main() -> None:",
                  "    settings = RunSettings()",
                  "    the_clock()"), ["apps.web"],
                 id="something-before-the-clock"),
    pytest.param(("def main() -> None:",
                  "    serve()"), ["apps.web"],
                 id="no-clock-at-all")
])
def test_a_root_does_nothing_before_it_asks_for_the_clock(root: tuple[str, ...],
                                                          late: list[str]) -> None:
    # A stack configured by half is refused when the clock is first asked for,
    # so asking first is what makes the refusal the process's first word.
    Scenario() \
        .given(sources := {"apps.web": _a_module_reading(*root)}) \
        .when(lambda: the_roots_reading_the_clock_late(sources)) \
        .then(the_answer_was(late))


@pytest.mark.unit
def test_a_main_outside_the_roots_is_not_held_to_the_clock() -> None:
    # A script's or a library's `main` is no process's start.
    Scenario() \
        .given(sources := {"orchestrator.worker": _a_module_reading(
            "def main() -> None:",
            "    serve()")}) \
        .when(lambda: the_roots_reading_the_clock_late(sources)) \
        .then(the_answer_was([]))


# A step of the walk, and the worker, which takes the runs.
A_STEP = "orchestrator.walk.fixing"
THE_WORKER = "orchestrator.worker"


@pytest.mark.unit
@pytest.mark.parametrize("catching", [
    pytest.param(("from core import RunLost",
                  "try: walk()",
                  "except RunLost: pass"), id="by-name"),
    pytest.param(("from core import RunLost as Gone",
                  "try: walk()",
                  "except Gone: pass"), id="under-another-name"),
    pytest.param(("import core",
                  "try: walk()",
                  "except core.RunLost: pass"), id="by-path"),
    pytest.param(("from core import RunLost",
                  "try: walk()",
                  "except (ValueError, RunLost): raise"), id="in-a-tuple-and-raised-again"),
    pytest.param(("from core import RunLost",
                  "from contextlib import suppress",
                  "with suppress(RunLost): walk()"), id="suppressed")
])
def test_a_lost_run_caught_outside_the_worker_is_reported(catching: tuple[str, ...]) -> None:
    # A second place that answers a lost run is a walk that goes on for a run
    # another claim holds.
    Scenario() \
        .given(sources := {A_STEP: _a_module_reading(*catching)}) \
        .when(lambda: the_lost_runs_caught_outside_the_worker(sources)) \
        .then(the_answer_was([(A_STEP, len(catching))]))


@pytest.mark.unit
@pytest.mark.parametrize(("module", "caught"), [
    pytest.param(THE_WORKER, "RunLost", id="the-worker"),
    pytest.param(A_STEP, "Exception", id="every-failure")
])
def test_a_lost_run_caught_by_the_worker_or_let_by_passes(module: str, caught: str) -> None:
    # The worker is the one that answers it, and what catches every failure does
    # not catch it at all.
    Scenario() \
        .given(sources := {module: _a_module_reading("from core import RunLost",
                                                     "try: walk()",
                                                     f"except {caught}: pass")}) \
        .when(lambda: the_lost_runs_caught_outside_the_worker(sources)) \
        .then(the_answer_was([]))


@pytest.mark.unit
@pytest.mark.parametrize("catching", [
    pytest.param(("    try: walk()",
                  "    except BaseException as stopped: log(stopped)"), id="by-its-base"),
    pytest.param(("    try: walk()",
                  "    except: pass"), id="bare"),
    pytest.param(("    try: walk()",
                  "    except* BaseExceptionGroup: pass"), id="a-group"),
    pytest.param(("    try: walk()",
                  "    except BaseException as stopped: raise Failed() from stopped"),
                 id="raised-as-something-else"),
    pytest.param(("    # whatever it is",
                  "    with suppress(BaseException): walk()"), id="suppressed")
])
def test_what_catches_everything_and_keeps_it_is_reported(catching: tuple[str, ...]) -> None:
    # A lost run and a Ctrl-C both stop a process, and neither is this module's
    # to answer.
    Scenario() \
        .given(sources := {A_STEP: _a_module_reading("def stepping() -> None:", *catching)}) \
        .when(lambda: what_catches_everything_and_keeps_it(sources, ())) \
        .then(the_answer_was([(A_STEP, 1 + len(catching), "stepping")]))


@pytest.mark.unit
@pytest.mark.parametrize("catching", [
    pytest.param(("try: walk()",
                  "except BaseException as stopped:",
                  "    log(stopped)",
                  "    raise"), id="everything-raised-again"),
    pytest.param(("try: walk()",
                  "except Exception: pass"), id="every-failure-kept")
])
def test_what_raises_everything_again_or_catches_failures_alone_passes(
    catching: tuple[str, ...]
) -> None:
    Scenario() \
        .given(sources := {A_STEP: _a_module_reading(*catching)}) \
        .when(lambda: what_catches_everything_and_keeps_it(sources, ())) \
        .then(the_answer_was([]))


# A function that hands whatever stopped it to the thread that waits, inside the
# one that waits, and what an allowance calls it.
A_HAND_OVER = ("def waiting() -> None:",
               "    def run() -> None:",
               "        try: walk()",
               "        except BaseException as stopped: handed.put(stopped)")
THE_HAND_OVER = f"{A_STEP}.waiting.run"


@pytest.mark.unit
def test_a_function_listed_with_who_raises_it_instead_may_keep_everything() -> None:
    Scenario() \
        .given(sources := {A_STEP: _a_module_reading(*A_HAND_OVER)}) \
        .when(lambda: what_catches_everything_and_keeps_it(sources, {THE_HAND_OVER})) \
        .then(the_answer_was([]))


@pytest.mark.unit
@pytest.mark.parametrize(("source", "stale"), [
    pytest.param(A_HAND_OVER, [], id="still-keeping-it"),
    pytest.param(("def waiting() -> None:",
                  "    def run() -> None:",
                  "        try: walk()",
                  "        except Exception as failed: handed.put(failed)"), [THE_HAND_OVER],
                 id="catching-failures-alone-now"),
    pytest.param(("def waiting() -> None: ...",), [THE_HAND_OVER], id="gone")
])
def test_an_allowance_to_keep_everything_that_nothing_needs_is_stale(
    source: tuple[str, ...], stale: list[str]
) -> None:
    Scenario() \
        .given(sources := {A_STEP: _a_module_reading(*source)}) \
        .when(lambda: the_stale_hand_overs(sources, {THE_HAND_OVER})) \
        .then(_these_allowances_are_stale(stale))


@pytest.mark.unit
@pytest.mark.parametrize("holding", [
    pytest.param("unit_of_work(connections)", id="a-transaction"),
    pytest.param("self._connections()", id="a-pool-s-connection"),
    pytest.param("atomic(work)", id="one-inside-another"),
    pytest.param("psycopg.connect(url)", id="one-of-its-own"),
    pytest.param("conn.cursor()", id="one-it-was-handed")
])
@pytest.mark.parametrize("caught", [
    pytest.param("Exception", id="every-failure"),
    pytest.param("(ValueError, Exception)", id="in-a-tuple"),
    pytest.param("psycopg.Error", id="the-driver-s-base"),
    pytest.param("psycopg.OperationalError", id="what-a-pipeline-cut-short-is")
])
def test_a_failure_caught_where_a_connection_is_held_is_reported(holding: str,
                                                                 caught: str) -> None:
    # Inside the block the database's refusal of a lost run is still the
    # driver's error, an ordinary failure to whoever catches those.
    Scenario() \
        .given(sources := {A_STEP: _a_module_reading("import psycopg",
                                                     f"with {holding} as work:",
                                                     "    try: write(work)",
                                                     f"    except {caught}: pass")}) \
        .when(lambda: the_failures_caught_holding_a_connection(sources)) \
        .then(the_answer_was([(A_STEP, 4)]))


@pytest.mark.unit
@pytest.mark.parametrize("catching", [
    pytest.param(("try:",
                  "    with unit_of_work(connections) as work: write(work)",
                  "except Exception: pass"), id="round-the-whole-block"),
    pytest.param(("with unit_of_work(connections) as work:",
                  "    try: write(work)",
                  "    except UniqueViolation: pass"), id="the-failure-that-is-meant"),
    pytest.param(("with unit_of_work(connections) as work:",
                  "    try: write(work)",
                  "    except Exception:",
                  "        log()",
                  "        raise"), id="raised-again"),
    pytest.param(("with unit_of_work(connections) as work:",
                  "    def later() -> None:",
                  "        try: walk()",
                  "        except Exception: pass"), id="in-a-function-defined-there"),
    pytest.param(("with open(path) as file:",
                  "    try: read(file)",
                  "    except Exception: pass"), id="where-something-else-is-held")
])
def test_a_failure_caught_where_no_refusal_is_the_driver_s_passes(
    catching: tuple[str, ...]
) -> None:
    Scenario() \
        .given(sources := {A_STEP: _a_module_reading(*catching)}) \
        .when(lambda: the_failures_caught_holding_a_connection(sources)) \
        .then(the_answer_was([]))


@pytest.mark.unit
@pytest.mark.parametrize("holding", [
    pytest.param("connections()", id="a-pool-s-connection"),
    pytest.param("pool.connection()", id="the-pool-s-own"),
    pytest.param("unit_of_work(connections)", id="a-transaction"),
    pytest.param("connect_from_env()", id="one-of-its-own")
])
@pytest.mark.parametrize(("imported", "repeating"), [
    pytest.param("from background_loop import pass_forever",
                 "pass_forever(lambda: take(work), pause=1.0)", id="there"),
    pytest.param("import background_loop",
                 "background_loop.pass_forever(lambda: take(work), pause=1.0)",
                 id="by-its-package"),
    pytest.param("from background_loop import pass_forever as repeat",
                 "repeat(lambda: take(work), pause=1.0)", id="under-another-name"),
    pytest.param("from background_loop import pass_forever, side_by_side",
                 "side_by_side(lambda: pass_forever(lambda: take(work), pause=1.0))",
                 id="in-a-lambda-handed-on")
])
def test_a_pass_repeated_where_a_connection_is_held_is_reported(holding: str, imported: str,
                                                                repeating: str) -> None:
    # Every pass would fail as the driver says it: an outage would be counted as a
    # fault, and a run taken back tried again.
    Scenario() \
        .given(sources := {A_ROOT: _a_module_reading(imported,
                                                     f"with {holding} as work:",
                                                     f"    {repeating}")}) \
        .when(lambda: the_loops_inside_a_connection(sources)) \
        .then(the_answer_was([(A_ROOT, 3)]))


# A root's own loop, as each root keeps one, in three lines: what a case writes under
# it starts on the fourth.
A_LOOP_OF_ITS_OWN = ("from background_loop import pass_forever, side_by_side",
                     "def keep_looking(look) -> NoReturn:",
                     "    pass_forever(look, pause=1.0)")


@pytest.mark.unit
@pytest.mark.parametrize(("asking", "reported_on"), [
    pytest.param(("with connections() as work:",
                  "    keep_looking(take)"), [5], id="there"),
    pytest.param(("def start() -> NoReturn:",
                  "    keep_looking(take)",
                  "with connections() as work:",
                  "    start()"), [7], id="through-another-of-its-own"),
    pytest.param(("def begin() -> NoReturn: start()",
                  "def start() -> NoReturn: keep_looking(take)",
                  "with connections() as work:",
                  "    begin()"), [7], id="through-one-written-below-its-caller"),
    pytest.param(("with connections() as work:",
                  "    side_by_side(lambda: keep_looking(understand),",
                  "                 lambda: keep_looking(answer))"), [5, 6],
                 id="in-lambdas-handed-on"),
    pytest.param(("with connections() as work:",
                  "    side_by_side(keep_looking)"), [5], id="handed-on-itself"),
    pytest.param(("class Reader:",
                  "    def keep(self) -> NoReturn: keep_looking(self.look)",
                  "    def start(self) -> NoReturn:",
                  "        with connections() as work: self.keep()"), [7],
                 id="a-method-of-its-own")
])
def test_a_loop_of_the_module_s_own_kept_where_a_connection_is_held_is_reported(
    asking: tuple[str, ...], reported_on: list[int]
) -> None:
    # Every root keeps its loop in a function of its own, so a rule that knew
    # `pass_forever` alone could be broken in none of them.
    Scenario() \
        .given(sources := {A_ROOT: _a_module_reading(*A_LOOP_OF_ITS_OWN, *asking)}) \
        .when(lambda: the_loops_inside_a_connection(sources)) \
        .then(the_answer_was([(A_ROOT, line) for line in reported_on]))


@pytest.mark.unit
@pytest.mark.parametrize("asking", [
    pytest.param(("def look() -> bool:",
                  "    with connections() as work: return take(work)",
                  "keep_looking(look)"), id="over-a-pass-that-takes-its-own"),
    pytest.param(("with connections() as work:",
                  "    read(work)",
                  "keep_looking(take)"), id="after-the-block"),
    pytest.param(("with connections() as work:",
                  "    mirror.keep_looking(work)"), id="another-s-of-the-same-name")
])
def test_a_loop_of_the_module_s_own_kept_where_no_connection_is_held_is_not_reported(
    asking: tuple[str, ...]
) -> None:
    Scenario() \
        .given(sources := {A_ROOT: _a_module_reading(*A_LOOP_OF_ITS_OWN, *asking)}) \
        .when(lambda: the_loops_inside_a_connection(sources)) \
        .then(the_answer_was([]))


@pytest.mark.unit
@pytest.mark.parametrize("repeating", [
    pytest.param(("def take_a_run() -> bool:",
                  "    with connections() as work:",
                  "        return take(work)",
                  "pass_forever(take_a_run, pause=1.0)"), id="over-a-pass-that-takes-its-own"),
    pytest.param(("with open_pool(settings, holding=None) as pool:",
                  "    pass_forever(relay.say_what_is_new, pause=1.0)"), id="where-a-pool-is-held"),
    pytest.param(("with connections() as work:",
                  "    read(work)",
                  "pass_forever(relay.say_what_is_new, pause=1.0)"), id="after-the-block")
])
def test_a_pass_repeated_where_no_connection_is_held_is_not_reported(
        repeating: tuple[str, ...]) -> None:
    Scenario() \
        .given(sources := {A_ROOT: _a_module_reading(
            "from background_loop import pass_forever", *repeating)}) \
        .when(lambda: the_loops_inside_a_connection(sources)) \
        .then(the_answer_was([]))


# A package offering a publisher that reaches nobody at its front door, and the
# module that defines it.
THE_EVENTS = "incident_events.publishing"
A_PUBLISHER_THAT_DOES_NOTHING = ("def nobody(event) -> None:",
                                 '    """The default: reaching no one."""')
THE_EVENTS_FRONT_DOOR = "from incident_events.publishing import nobody"


@pytest.mark.unit
@pytest.mark.parametrize(("source", "reported"), [
    pytest.param(("from incident_events import nobody",
                  "def step(state, publisher=nobody): ..."),
                 (2, "step(publisher=nobody)"), id="through-a-front-door"),
    pytest.param(("from incident_events.publishing import nobody as quiet",
                  "def step(state, *, publisher=quiet): ..."),
                 (2, "step(publisher=quiet)"), id="under-another-name"),
    pytest.param(("from incident_events import publishing",
                  "def step(state, publisher=publishing.nobody): ..."),
                 (2, "step(publisher=publishing.nobody)"), id="through-its-module"),
    pytest.param(("def _wanted() -> bool: return True",
                  "def step(state, still_wanted=_wanted): ..."),
                 (2, "step(still_wanted=_wanted)"), id="answering-a-constant"),
    pytest.param(("def _no_leads(incident_id) -> tuple: return ()",
                  "def step(state, leads=_no_leads): ..."),
                 (2, "step(leads=_no_leads)"), id="answering-an-empty-value"),
    pytest.param(("def _untold(change) -> None: pass",
                  "def step(state, told=_untold): ..."),
                 (2, "step(told=_untold)"), id="a-pass"),
    pytest.param(("def step(state, last_try=lambda: False): ...",),
                 (1, "step(last_try=lambda: False)"), id="a-lambda"),
    pytest.param(("from incident_events import nobody",
                  "class Agent:",
                  "    publisher: Publisher = nobody"),
                 (3, "Agent(publisher=nobody)"), id="a-field"),
    pytest.param(("from incident_events import nobody",
                  "class Agent:",
                  "    publisher: Publisher = field(default=nobody, repr=False)"),
                 (3, "Agent(publisher=nobody)"), id="a-field-described")
])
def test_a_default_that_does_nothing_is_reported(source: tuple[str, ...],
                                                 reported: tuple[int, str]) -> None:
    # A collaborator a caller can forget, and neither mypy nor the run says so.
    Scenario() \
        .given(sources := {THE_EVENTS: _a_module_reading(*A_PUBLISHER_THAT_DOES_NOTHING),
                           "incident_events.__init__": _a_module_reading(THE_EVENTS_FRONT_DOOR),
                           A_STEP: _a_module_reading(*source)}) \
        .when(lambda: the_defaults_that_do_nothing(sources)) \
        .then(the_answer_was([(A_STEP, *reported)]))


@pytest.mark.unit
@pytest.mark.parametrize("source", [
    pytest.param(("from core import utc_now",
                  "def step(state, now=utc_now): ..."), id="the-real-thing"),
    pytest.param(("from time import sleep",
                  "def step(state, sleep=sleep): ..."), id="from-outside-the-workspace"),
    pytest.param(("def step(state, key=lambda each: each.at): ...",), id="a-lambda-that-reads"),
    pytest.param(("def step(state, limit=3, leads=()): ...",), id="a-value"),
    pytest.param(("from incident_events import nobody",
                  "def step(state, publisher): publisher(nobody)"), id="named-and-no-default"),
    pytest.param(("class Agent:",
                  "    leads: list = field(default_factory=list)"), id="a-field-s-factory")
])
def test_a_default_that_does_something_passes(source: tuple[str, ...]) -> None:
    Scenario() \
        .given(sources := {"core.__init__": _a_module_reading("def utc_now():",
                                                              "    return datetime.now(UTC)"),
                           THE_EVENTS: _a_module_reading(*A_PUBLISHER_THAT_DOES_NOTHING),
                           "incident_events.__init__": _a_module_reading(THE_EVENTS_FRONT_DOOR),
                           A_STEP: _a_module_reading(*source)}) \
        .when(lambda: the_defaults_that_do_nothing(sources)) \
        .then(the_answer_was([]))


# A module of ports, and the one parameter there that an allowance names.
THE_PORTS = "orchestrator.walk.ports"
A_PORT_S_BOUND = f"{THE_PORTS}.Asking.converse.within"


@pytest.mark.unit
@pytest.mark.parametrize("declared", [
    pytest.param("Protocol", id="a-protocol"),
    pytest.param("typing.Protocol", id="by-its-module"),
    pytest.param("Protocol[Answer]", id="a-generic-one")
])
@pytest.mark.parametrize("taking", [
    pytest.param("self, said, within=None", id="none"),
    pytest.param("self, said, within=...", id="left-to-the-adapter"),
    pytest.param("self, said, *, within=30", id="a-value-by-keyword")
])
def test_a_default_a_port_gives_is_reported(declared: str, taking: str) -> None:
    # Left out by a caller, it is left out with nobody told: the port is what
    # mypy holds the call to.
    Scenario() \
        .given(sources := {THE_PORTS: _a_module_reading(f"class Asking({declared}):",
                                                        f"    def converse({taking}): ...")}) \
        .when(lambda: the_defaults_a_port_gives(sources, ())) \
        .then(the_answer_was([(THE_PORTS, 2, "Asking.converse.within")]))


@pytest.mark.unit
@pytest.mark.parametrize("source", [
    pytest.param(("class Asking(Protocol):",
                  "    def converse(self, said, within): ..."), id="a-port-requiring-it"),
    pytest.param(("class Asks(Client):",
                  "    def converse(self, said, within=None): ..."), id="an-adapter"),
    pytest.param(("def converse(said, within=None): ...",), id="a-function")
])
def test_a_port_that_requires_everything_and_what_is_no_port_pass(
    source: tuple[str, ...]
) -> None:
    Scenario() \
        .given(sources := {THE_PORTS: _a_module_reading(*source)}) \
        .when(lambda: the_defaults_a_port_gives(sources, ())) \
        .then(the_answer_was([]))


@pytest.mark.unit
def test_a_default_listed_with_what_takes_its_place_passes() -> None:
    # That one parameter alone, and not the method it is of.
    Scenario() \
        .given(sources := {THE_PORTS: _a_module_reading(
            "class Asking(Protocol):",
            "    def converse(self, said, within=None, judge=None): ...")}) \
        .when(lambda: the_defaults_a_port_gives(sources, {A_PORT_S_BOUND})) \
        .then(the_answer_was([(THE_PORTS, 2, "Asking.converse.judge")]))


@pytest.mark.unit
@pytest.mark.parametrize(("source", "stale"), [
    pytest.param(("class Asking(Protocol):",
                  "    def converse(self, said, within=None): ..."), [], id="still-defaulted"),
    pytest.param(("class Asking(Protocol):",
                  "    def converse(self, said, within): ..."), [A_PORT_S_BOUND],
                 id="required-now"),
    pytest.param(("class Asking(Protocol): ...",), [A_PORT_S_BOUND], id="gone")
])
def test_an_allowance_for_a_default_no_port_gives_is_stale(source: tuple[str, ...],
                                                           stale: list[str]) -> None:
    Scenario() \
        .given(sources := {THE_PORTS: _a_module_reading(*source)}) \
        .when(lambda: the_stale_port_defaults(sources, {A_PORT_S_BOUND})) \
        .then(_these_allowances_are_stale(stale))


# A root and a module where adapters are chosen, and a library neither of them is.
A_ROOT = "apps.worker.assembling"
A_MODULE_OF_THE_WALK = "orchestrator.walk.graph"


@pytest.mark.unit
@pytest.mark.parametrize(("source", "reported"), [
    pytest.param(("from functools import partial",
                  "investigate = partial(investigating, tier)"),
                 (2, "partial"), id="by-its-name"),
    pytest.param(("from functools import partial as bound",
                  "investigate = bound(investigating, tier)"),
                 (2, "bound"), id="under-another-name"),
    pytest.param(("import functools",
                  "investigate = functools.partial(investigating, tier)"),
                 (2, "functools.partial"), id="through-its-module"),
    pytest.param(("import functools as tools",
                  "investigate = tools.partial(investigating, tier)"),
                 (2, "tools.partial"), id="through-its-module-under-another-name"),
    pytest.param(("from functools import *",
                  "investigate = partial(investigating, tier)"),
                 (2, "partial"), id="by-a-star"),
    pytest.param(("def assembled(tier):",
                  "    from functools import partial",
                  "    return partial(investigating, tier)"),
                 (3, "partial"), id="imported-where-it-is-used"),
    pytest.param(("from functools import partial",
                  "bound = partial"),
                 (2, "partial"), id="given-another-name-by-assignment"),
    pytest.param(("from functools import partial",
                  "each = map(partial, steps)"),
                 (2, "partial"), id="passed-on-to-be-called")
])
def test_a_partial_made_in_a_root_is_reported(source: tuple[str, ...],
                                              reported: tuple[int, str]) -> None:
    # A port forgotten inside one is a call that fails in the middle of an
    # incident, and mypy, which would refuse the same call in a lambda, passes it.
    Scenario() \
        .given(sources := {A_ROOT: _a_module_reading(*source)}) \
        .when(lambda: the_partials_made_in_a_root(sources)) \
        .then(the_answer_was([(A_ROOT, *reported)]))


@pytest.mark.unit
def test_a_partial_made_where_adapters_are_chosen_is_reported() -> None:
    # No root, and what it makes is handed to one.
    Scenario() \
        .given(sources := {THE_CHAT_S_CHOICE: _a_module_reading(
            "from functools import partial",
            "chosen = partial(slack_from, settings)")}) \
        .when(lambda: the_partials_made_in_a_root(sources)) \
        .then(the_answer_was([(THE_CHAT_S_CHOICE, 2, "partial")]))


@pytest.mark.unit
def test_a_partial_made_in_a_library_passes() -> None:
    Scenario() \
        .given(sources := {A_MODULE_OF_THE_WALK: _a_module_reading(
            "from functools import partial",
            "step = partial(investigating, tier)")}) \
        .when(lambda: the_partials_made_in_a_root(sources)) \
        .then(the_answer_was([]))


@pytest.mark.unit
@pytest.mark.parametrize("source", [
    pytest.param(("from functools import cache",
                  "investigate = cache(investigating)"), id="another-of-functools"),
    pytest.param(("from reports import partial",
                  "report = partial(incident)"), id="another-s-of-the-same-name"),
    pytest.param(("from functools import partial",
                  "def run(step: partial[None]) -> None: step()"), id="named-as-a-type")
])
def test_a_root_that_makes_no_partial_passes(source: tuple[str, ...]) -> None:
    Scenario() \
        .given(sources := {A_ROOT: _a_module_reading(*source)}) \
        .when(lambda: the_partials_made_in_a_root(sources)) \
        .then(the_answer_was([]))


THE_FORBIDDING_CONTRACT: Mapping[str, Any] = {
    "name": "the webhooks load no page",
    "type": "forbidden",
    "source_modules": ["web_deliveries.webhooks"],
    "forbidden_modules": ["web_pages"]
}


@pytest.mark.unit
@pytest.mark.parametrize(("imports", "chain"), [
    pytest.param([("web_deliveries", "web_pages"), ("web_deliveries.webhooks", "core")],
                 "web_deliveries.webhooks -> web_deliveries -> web_pages", id="its-own-package-s"),
    pytest.param([("web_deliveries", "web_pages"),
                  ("web_deliveries.webhooks", "web_deliveries.chat")],
                 "web_deliveries.webhooks -> web_deliveries -> web_pages",
                 id="beside-a-sibling-it-imports"),
    pytest.param([("web_deliveries.webhooks", "web_serving.alerts"), ("web_serving", "web_pages")],
                 "web_deliveries.webhooks -> web_serving -> web_pages", id="another-package-s")
])
def test_a_forbidden_module_a_front_brings_is_reported_with_its_chain(
    imports: list[tuple[str, str]], chain: str
) -> None:
    # Nothing the source writes names the page, so import-linter finds the contract
    # kept while the process that imports the source loads it.
    Scenario() \
        .given(a_graph := _a_graph_with(*imports)) \
        .when(lambda: what_a_front_runs_past_its_contract(
            a_graph, [THE_FORBIDDING_CONTRACT], THE_WORKSPACE)) \
        .then(the_answer_was([(THE_FORBIDDING_CONTRACT["name"], chain)]))


@pytest.mark.unit
def test_a_front_that_imports_nothing_passes() -> None:
    Scenario() \
        .given(a_graph := _a_graph_with(("web_deliveries.webhooks", "web_serving"),
                                        ("web_pages", "web_serving"))) \
        .when(lambda: what_a_front_runs_past_its_contract(
            a_graph, [THE_FORBIDDING_CONTRACT], THE_WORKSPACE)) \
        .then(the_answer_was([]))


@pytest.mark.unit
@pytest.mark.parametrize("relaxed", [
    pytest.param({"ignore_imports": ["web_serving -> web_pages"]}, id="ignores-an-import"),
    pytest.param({"allow_indirect_imports": True}, id="allows-an-indirect-one")
])
def test_a_contract_that_relaxes_something_is_not_held_to_what_a_front_runs(
    relaxed: Mapping[str, Any]
) -> None:
    # It has said already that its sources may run more than they name.
    Scenario() \
        .given(a_graph := _a_graph_with(("web_deliveries", "web_pages"),
                                        ("web_deliveries.webhooks", "web_serving"))) \
        .when(lambda: what_a_front_runs_past_its_contract(
            a_graph, [{**THE_FORBIDDING_CONTRACT, **relaxed}], THE_WORKSPACE)) \
        .then(the_answer_was([]))


@pytest.mark.unit
def test_a_contract_that_forbids_every_package_leaves_its_source_its_own() -> None:
    # The kernel's own contract: nothing of this workspace, which its own modules are.
    a_kernel_contract = {"name": "the kernel depends on nothing here", "type": "forbidden",
                         "source_modules": ["core"], "forbidden_modules": ["*"]}

    Scenario() \
        .given(a_graph := _a_graph_with(("core", "core.models"), ("core.models", "telemetry"))) \
        .when(lambda: what_a_front_runs_past_its_contract(
            a_graph, [a_kernel_contract], THE_WORKSPACE)) \
        .then(_the_chains_end_at("telemetry"))


@pytest.mark.unit
def test_a_contract_about_every_package_is_read_as_each_package_there_is() -> None:
    a_contract_about_all = {**THE_FORBIDDING_CONTRACT, "source_modules": ["*"]}

    Scenario() \
        .given(a_graph := _a_graph_with(("telemetry", "web_pages"),
                                        ("web_deliveries.webhooks", "core"))) \
        .when(lambda: what_a_front_runs_past_its_contract(
            a_graph, [a_contract_about_all], THE_WORKSPACE)) \
        .then(the_answer_was([(THE_FORBIDDING_CONTRACT["name"], "telemetry -> web_pages")]))


def _a_graph_with(*imports: tuple[str, str]) -> ImportGraph:
    """A graph holding these imports and the packages around them, with the
    third parties in it as grimp builds them with externals: one squashed
    module per package."""
    graph = ImportGraph()

    for importer, imported in imports:
        for module in (importer, imported):
            for package in _the_packages_down_to(module):
                if package not in graph.modules:
                    graph.add_module(package, is_squashed=package in THIRD_PARTIES)

        graph.add_import(importer=importer, imported=imported)

    return graph


def _the_chains_end_at(*expected: str) -> Assertion[list[tuple[str, str]]]:
    """What a contract's sources run past it is these modules and no others,
    whichever source each chain starts from."""
    def assertion(reported: list[tuple[str, str]]) -> bool:
        found = {chain.rpartition(" -> ")[2] for _, chain in reported}

        if found != set(expected):
            raise AssertionError(
                f"Expected the chains to end at {sorted(expected)}, got {sorted(found)} "
                f"from {reported}."
            )

        return True

    return assertion


def _the_packages_down_to(module: str) -> list[str]:
    """`a`, `a.b` and `a.b.c` for `a.b.c`: a module is in a graph with every
    package it sits in, which is what lets a rule ask about a package whole."""
    parts = module.split(".")

    return [".".join(parts[:depth]) for depth in range(1, len(parts) + 1)]


def _these_are_refused(expected: list[tuple[str, ...]]) -> Assertion[list[tuple[str, ...]]]:
    def assertion(refused: list[tuple[str, ...]]) -> bool:
        if refused != expected:
            raise AssertionError(f"Expected the chains {expected} refused, got {refused}.")

        return True

    return assertion

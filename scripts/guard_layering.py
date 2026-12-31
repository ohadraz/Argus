#!/usr/bin/env python3
"""
Fails if a module imports something its layer is not allowed to know about, or
if anything reaches into another package past its doors.

Runs the import-linter contracts declared in the root `pyproject.toml` -
`core` depends on nothing in this workspace, `incident_record` knows only
the kernel, the events, the contracts, the rates and the database, and `web_pages`
serves HTML without installing an agent. The contracts are the check on a claim
`CLAUDE.md` has made since before it was true.

First it checks the contracts can see every module. `root_packages` is the one
list import-linter takes no wildcard for, so a module missing from it is not
analyzed at all - and a package no contract can see is a package no contract can
be broken by. That is the failure this whole file exists to prevent, arriving
through the file that prevents it.

Then it checks the suites, which the contracts cannot. import-linter analyzes
the packages named in `root_packages`, and a test package is not one of them -
which let one agent's suite build a double out of another agent's code while the
independence contract held, so that rule is carried over the suites here. It
reads its membership from the contract that argues it rather than restating it:
two lists of one thing is one of them going stale.

And it holds the walk to the half of its own contract that import-linter cannot
see: no package that walks an incident reaches a vendor's SDK for a store the
fence cannot reach. And it holds every module to a vendor's SDK being imported
by that vendor's adapter alone. import-linter sees a third party only with
`include_external_packages`, which is global, and turns every `["*"]` contract
against the standard library - so the graph with third parties in it is built
here, once, for every rule that reads it.

And it refuses a module that parses source for itself, which only `code_reading`
may: two readers would say two things of one file.

And it holds every vendor's *name* to its adapter, which is not an import at all:
a port declaring the vendor's settings, a kernel enum with a member per vendor,
a stored value spelled for one, an agent reading the vendor's setting. Nothing
shipped names a vendor in code - an identifier or a string, prose aside - but
the module named for it, each process's root (`apps`), and the debts listed
with what clears each.

And it holds every port to Argus's shape, which no vendor's name gives away: a
type a port declares whose fields or enum members are two or more of the
strings its own adapter puts on its vendor's wire is that vendor's API arriving
under neutral names, and is refused unless it is listed with why.

And it holds who may make an admission, which import-linter cannot say either.
The Mitigator's write names the autonomy policy (`mitigation.autonomy`)
because it accepts only an `Admitted`, and import-linter allows a module or
forbids it - it cannot allow the type and forbid `admit` beside it. A Mitigator
that could call `admit` could hand it any reach it liked, and admit any
declared kind anywhere; so outside the walk, the worker's root that binds the
walk, and the policy itself, nothing names `admit`, imports everything from the
policy, or reaches a private name of it.

And it holds the read tier to its reads, for the same reason. Each adapter with
two tiers writes its read side and its write side - the class that writes, and
the settings holding the credential that does - in one module, so import-linter
can only allow both or forbid both. Outside each adapter and the write tier's
root, nothing names a write side, imports everything from its module, or reaches
it as an attribute: a read tier built with one would hold a rollback, whatever
its port is typed as. The write sides are named in a list, so a class that answers
a write port and is not on it is refused too, and so is a name on it that is gone:
the adapter that replaced Argo CD's would otherwise be held by nothing.

And it asks who files a call to a tool server in the replay log. Each tier's
client files every call it had answered, through `core.replay.Receipts`, so
anything else that ships and names `CallType.MCP`, other than to compare with it, or
names `Receipts` and hands it to no client, is a second row for one call.

And it holds a contract that forbids an import, and relaxes nothing, to what
importing its sources runs. Importing any module of a package runs the package's
`__init__` first, which no import written in the module says, so a contract
import-linter finds kept can still have its process load what it forbids.

And it holds each process's root to what its process installs. The roots are
one package, `apps`, with one extra per process (`argus-apps[web]`, ...), so
that installing the web process installs no agent - and import-linter cannot
read an extra. So every module under `apps.<process>` imports only the
workspace packages that extra, or the package's own dependencies, name.

And it refuses a vendor's client installed past its adapter. A port's package
installs none: what an adapter is written in is an extra of that package, named
for the vendor as the adapter is (`argus-code_host[github]`). A process that
builds an adapter, or runs the module that chooses it, names that extra - one that
names the package alone starts in the workspace, where another process's extra
brings the client, and fails in its own image. And what such an extra installs is
imported by its adapter, by no other module of the package, and is not among the
package's own dependencies too. Nor is a client left there with no extra to hold
it: each of its own dependencies, the kernel aside, is imported by something its
front door reaches. All of it is asked of the packages that keep a module `port`,
so a package that holds an adapter and is not named for its vendor keeps one.

And it asks the same of every other package that declares an extra - the
database's migrations, the postmortem's PDF - and of every library whether it names
an extra it reaches: the PDF is reached through one, and a root's own imports say
nothing of it. Nor may a module outside an extra load one inside it, as a package's
front would for everybody who imports the package. A distribution imported under
another name than its own is in `IMPORTED_AS`, and a module that imports what an
extra installs only when it is called is in `IMPORTED_WHEN_CALLED`. Nor does a
process's extra name a package, or an extra of one, that its root does not import:
its image would hold what nothing in it runs.

And it holds that a vendor is one adapter and one line that chooses it. An
adapter that several roots build is chosen in `apps.adapters`, which is no
process and has no extra: what a module there imports, every process that
reaches it must install. A root names no vendor itself but those whose adapter
it alone builds, listed with what for. The roots and that place choose one
vendor for each port, or a swap made in one tier alone would have Argus read
one platform and change another - and every adapter is named for a vendor
`VENDORS` lists, since one that is not is a vendor none of these rules can see.
And that place is handed its settings, never reading them, so a root still
shows every setting its process reads. What several processes do alike as they
start is once in `apps.starting`, held the same two ways: no process and no
extra, and nothing read there.

And it refuses a process that reaches the database and does not wait for one out
of reach as it starts: its root imports `postgres` and not the shared wait,
`apps.starting.database`. An allowance for one that nothing needs is refused too.
No suite can say it, since what waits is the `main` that none of them runs.

And it holds that only a process's root reads the environment, which is a name
rather than an import: a connection to the database the environment names,
`os.environ` and its kin, and any class built on `BaseSettings` - found by
following class bases across the workspace - used anywhere that ships outside
`apps`, with or without arguments, or handed on to be called. A library that
read for itself would read what the root that started its process cannot see,
and a test wanting another value would have to change the environment to say
so. Where each reader is defined is allowed, with its reason, and an allowance
that no longer reads anything is reported. And no environment variable is
declared by two settings classes, by the name pydantic-settings reads it under
- a vendor's setting a module's settings declare too as much as two modules'
own - since which one a deployment set is then a guess: each is declared once,
by the package that owns it. A name it cannot work out is refused too, rather
than guessed, since a check passing what it cannot read would pass anything.
And it refuses each variable that the configuration a deployment is written
from names and no settings class declares - `.env.example`, the compose files'
`environment:` and each env file they load - unless it is listed with what
reads it instead: pydantic-settings ignores a variable nobody declares, so a
misspelt one is a setting silently left at its default.

And it refuses each module of another package that a source file, a suite, a
double or a script names by its path, where that is not one of the doors
`THE_DOORS` lists with why: a package is reached through what its `__init__`
offers. The packages held are those under `modules/`, the kernel with them. What
`test_support/` holds is left out, since the testkits and the doubles offer
their modules by path and always have, and so is `.claude/skills/`, whose
judging scripts read into the prompts on purpose. A script rather than a
contract, because import-linter reads `from incident_cost import responder_cost`
as the module of that name where the package binds a function to it. A door
nobody goes through is refused too, and so is a package with no entry in
`docs/workspace-map.md`, and an entry whose package is gone.

And it holds that nothing takes a lost run for a failure (spec §7.1). `RunLost`
is a `BaseException`, so that a handler of failures lets it by; what is left,
and refused, is a handler written for it anywhere but in the worker, which
alone answers it; one that catches everything and does not raise it again; and
one that catches every failure inside a block holding a connection, where the
refusal is still the driver's own error and an ordinary one. For the same reason
a process's loop (`background_loop.pass_forever`, or a function of the module's
own that reaches it) is refused inside such a block.

And it refuses what a caller can forget to hand over with nothing said: a
parameter or a field that defaults to a function which does nothing, a
parameter that a port gives any default, and a `functools.partial` made in a
process's root or where its adapters are chosen, whose missing argument mypy
says nothing of. An option may default only where something real takes its
place when it is left out, and `LEFT_TO_THE_PORT` says what that is.

And it holds the kernel to the two third parties it is written in - pydantic
and its settings - both in what it imports and in what its configuration
declares, since a dependency nothing imports is installed into every module
all the same. And every process's root asks for the clock first
thing in `main`, so that a stack configured by half fails as the process starts.

And it refuses a package in no layer, which the contract that says the layers says
nothing of, and packages that depend on one another in a circle, which two of one
layer could.

The rules are in `layering/` beside this file, a module for each family of them,
and the lists they are told - `THE_DOORS`, `VENDORS`, who may do what and every
allowance - are in `scripts/layering/lists.py`.

A script rather than the `lint-imports` shim, for the reason every other tool
here is invoked as a module: going through the interpreter avoids the
locally-generated `.exe` stubs in `.venv/Scripts/`, which Windows Smart App
Control has blocked before. See the `smart-app-control-blocks` skill.
"""
import sys
from io import TextIOWrapper

from importlinter.cli import lint_imports_command

from scripts.layering.adapters import an_adapter_is_chosen_in_one_place
from scripts.layering.configured import every_configured_variable_is_declared
from scripts.layering.contracts import (
    CONFIGURATION,
    every_module_is_analyzed,
    every_package_is_this_checkouts,
    the_independent_modules,
    the_walk,
    the_whole_graph,
)
from scripts.layering.defaults import nothing_needed_can_be_left_out
from scripts.layering.doors import (
    every_package_has_an_entry,
    every_package_is_reached_through_its_doors,
)
from scripts.layering.environment import only_a_root_reads_the_environment
from scripts.layering.filing import only_the_log_files_a_tool_call
from scripts.layering.importing import no_contract_is_passed_by_a_front
from scripts.layering.installs import (
    each_client_is_installed_with_its_adapter,
    every_extra_is_named_by_who_reaches_it,
    every_root_imports_what_its_process_installs,
)
from scripts.layering.layers import every_package_is_in_a_layer, no_package_depends_on_itself
from scripts.layering.settings import every_variable_is_declared_once
from scripts.layering.shapes import no_port_carries_its_vendor_s_shape
from scripts.layering.starting import (
    every_process_waits_for_the_database,
    every_root_reads_the_clock_first,
)
from scripts.layering.suites import (
    the_suites_keep_the_agents_apart,
    the_suites_keep_to_the_autonomy_contract,
)
from scripts.layering.third_parties import (
    every_vendor_is_spoken_by_its_adapter_alone,
    source_is_read_by_its_reader_alone,
    the_driver_is_spoken_to_by_the_store_alone,
    the_kernel_installs_its_own_alone,
    the_walk_reaches_no_store_the_fence_cannot_reach,
)
from scripts.layering.tiers import only_the_walk_admits, only_the_write_tier_writes
from scripts.layering.transactions import (
    no_repository_commits,
    nothing_takes_a_lost_run_for_a_failure,
)
from scripts.layering.vendors import every_vendor_is_named_by_its_adapter_alone


def _say_it_in_utf8() -> None:
    """Makes the output encodable wherever it is being sent.

    import-linter draws its progress through `rich`, whose spinner carries an
    emoji. On Windows `rich` takes a legacy-console path that encodes with the
    machine's codepage rather than UTF-8, and a codepage that cannot represent
    the emoji - cp1255 here - raises `UnicodeEncodeError` mid-render. The
    process then exits 1 having checked every contract and found nothing wrong.

    Which is the worst shape a guard can fail in: it depends on where the
    output is going, so it passes when a person runs it and fails when a script
    redirects it, and the failure names an encoding rather than a contract. A
    reader who believed it would go looking for an import that was never there.

    Asked whether each stream is a real one rather than cast to one. `stdout`
    is a `TextIOWrapper` when it is attached to a console or a file and
    something else entirely when it is captured - and a cast would trade a
    check that mypy can make for an `AttributeError` raised by the very line
    that exists to stop this guard failing on its output.
    """
    for stream in (sys.stdout, sys.stderr):
        if isinstance(stream, TextIOWrapper):
            stream.reconfigure(encoding="utf-8", errors="replace")


def main() -> None:
    """Checks the graph is whole, every package has its entry in the map and is
    reached through its doors, the suites behave, no repository commits, every
    vendor's SDK is spoken by its adapter alone and its name named by it alone,
    the database's driver by the store alone, no source is parsed past the package
    that reads code, no port carries its vendor's shape unexplained, the kernel
    installs its own two third parties alone, the walk reaches no unfenced store,
    only the walk admits, only the write tier writes, only the replay log files a
    tool call, every root imports what its process
    installs, each vendor's client is installed with its adapter alone and each
    package that holds an adapter keeps its port, every other extra is named by
    whoever reaches it, no package's front runs what a
    contract forbids the modules under it, only a root reads the environment
    and every environment variable is declared by one settings class alone, by a name
    it can work out, nothing takes a lost run for a failure, every variable the
    configuration names is declared by a settings class, no caller can forget what it
    should hand over, each adapter is chosen in one place, every process that reaches
    the database waits for it and every root asks for the clock first, every
    package is in a layer and none depends on itself through others - then runs every
    contract.

    Those are checked before import-linter rather than after, because
    import-linter exits the process with its own status and anything after it
    would never run.

    import-linter's report goes to stdout as it writes it - the whole value of a
    broken contract is the chain of imports it prints, and a wrapper that
    summarised that would be a wrapper hiding the answer.
    """
    _say_it_in_utf8()
    every_package_is_this_checkouts()
    every_module_is_analyzed()
    every_package_has_an_entry()
    every_package_is_reached_through_its_doors()
    the_suites_keep_the_agents_apart(the_independent_modules())
    the_suites_keep_to_the_autonomy_contract()
    no_repository_commits()
    # Built once: it is the whole workspace with every third party in it, and
    # most of the rules below read it.
    whole = the_whole_graph()
    every_vendor_is_spoken_by_its_adapter_alone(whole)
    the_driver_is_spoken_to_by_the_store_alone(whole)
    source_is_read_by_its_reader_alone(whole)
    every_vendor_is_named_by_its_adapter_alone()
    no_port_carries_its_vendor_s_shape()
    the_kernel_installs_its_own_alone(whole)
    the_walk_reaches_no_store_the_fence_cannot_reach(whole, the_walk())
    only_the_walk_admits()
    only_the_write_tier_writes()
    only_the_log_files_a_tool_call()
    every_root_imports_what_its_process_installs(whole)
    each_client_is_installed_with_its_adapter(whole)
    every_extra_is_named_by_who_reaches_it(whole)
    no_contract_is_passed_by_a_front(whole)
    only_a_root_reads_the_environment()
    every_variable_is_declared_once()
    nothing_takes_a_lost_run_for_a_failure()
    every_configured_variable_is_declared()
    nothing_needed_can_be_left_out()
    an_adapter_is_chosen_in_one_place(whole)
    every_process_waits_for_the_database(whole)
    every_root_reads_the_clock_first()
    every_package_is_in_a_layer()
    no_package_depends_on_itself()
    # This repository's contracts by path: left to find its own, import-linter
    # reads the working directory's. With the packages already shown to be this
    # checkout's, the code and the contracts are then one checkout's.
    sys.exit(lint_imports_command.main(args=["--config", str(CONFIGURATION),
                                             *sys.argv[1:]]))


if __name__ == "__main__":
    main()

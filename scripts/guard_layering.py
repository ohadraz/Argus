#!/usr/bin/env python3
"""
Fails if a module imports something its layer is not allowed to know about, or
if anything reaches into another package past its doors.

Runs the import-linter contracts declared in the root `pyproject.toml` -
`core` depends on nothing in this workspace, `incident_record` knows only
the kernel, the events, the contracts, the rates and the database, and `web_app`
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
here, for these two rules alone.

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
its port is typed as.

And it holds each process's root to what its process installs. The roots are
one package, `apps`, with one extra per process (`argus-apps[web]`, ...), so
that installing the web process installs no agent - and import-linter cannot
read an extra. So every module under `apps.<process>` imports only the
workspace packages that extra, or the package's own dependencies, name.

And it reports, and does not yet refuse, a vendor's client installed past its
adapter. A port's package installs none: what an adapter is written in is an
extra of that package, named for the vendor as the adapter is
(`argus-code_host[github]`). A process that builds an adapter, or runs the module
that chooses it, names that extra - one that names the package alone starts in the
workspace, where another process's extra brings the client, and fails in its own
image. And what such an extra installs is imported by its adapter, by no other
module of the package, and is not among the package's own dependencies too. Nor
is a client left there with no extra to hold it: each of its own dependencies,
the kernel aside, is imported by something its front door reaches. All of it is
asked of the packages that keep a module `port`, so a package that holds an
adapter and is not named for its vendor keeps one.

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

A script rather than the `lint-imports` shim, for the reason every other tool
here is invoked as a module: going through the interpreter avoids the
locally-generated `.exe` stubs in `.venv/Scripts/`, which Windows Smart App
Control has blocked before. See the `smart-app-control-blocks` skill.
"""
import ast
import copy
import re
import sys
import tomllib
from collections.abc import Collection, Iterable, Iterator, Mapping
from dataclasses import dataclass
from importlib import util
from io import TextIOWrapper
from pathlib import Path, PurePath
from typing import Any

import grimp
from grimp import ImportGraph
from importlinter.cli import lint_imports_command

REPOSITORY = Path(__file__).resolve().parent.parent
MODULES = REPOSITORY / "modules"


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


CONFIGURATION = REPOSITORY / "pyproject.toml"

KERNEL = "core"
KERNEL_CONFIGURATION = MODULES / KERNEL / "pyproject.toml"
INDEPENDENCE_CONTRACT = "an agent knows the kernel and its own sources, never another agent"
WALK_CONTRACT = "the walk writes to no store the fence cannot reach"
AUTONOMY_CONTRACT = "only the walk, the worker's root and the Mitigator reach the autonomy policy"

# What a module's suite package is named after it: `orchestrator_test` is
# `orchestrator`'s.
SUITE_SUFFIX = "_test"

# The vendors' SDKs a walk may not reach: the vector store long-term memory is
# searched in, and the chat platform people are told in. Neither has a fence, so
# a write through either from a walk whose run was taken back is a write nothing
# refuses. Named here rather than in the contract, which would see a third party
# only with `include_external_packages` - a setting that is global.
STORES_THE_FENCE_CANNOT_REACH = ("qdrant_client", "slack_sdk")

# The one way a walk reaches one of them, and why it may: recall reads, and a
# read made for a run since taken back changes nothing anybody else holds. The
# reading side of the store's adapter is what the worker's root builds, and
# nothing beyond it - the writing side reaches the same SDK, and is the
# contract's to forbid.
THE_WAY_RECALL_READS = ("vector_store_qdrant.searching", "qdrant_client")

# Each vendor's SDK, by the one package allowed to import it: the adapter named
# for that vendor. Anything else importing the SDK is reaching past the port -
# typing a store by the vendor's client again, which is how the port came to be
# missing in the first place. Held here rather than by a contract for the reason
# the walk's SDK rule is: import-linter sees a third party only with
# `include_external_packages`, which is global (see the docstring above).
SPOKEN_ONLY_BY_ITS_ADAPTER = {
    "qdrant_client": "vector_store_qdrant",
    "anthropic": "llm_anthropic",
    "fastembed": "embedding_fastembed",
    "redis": "cache_store.redis"
}

# The database's driver and its pool, the database package's module that hands
# the driver's connection back from a unit of work (`postgres.driver`, which the
# front door does not re-export), and the only packages that may import them:
# the database's own, the incident record behind its facades, and the two
# repositories that write long-term memory's rows and the index's. Everything
# else holds a `postgres.UnitOfWork` and says a failure as the store does
# (`postgres.StoreError`), so a caller is never typed by the driver it happens
# to sit on, and makes no statement on it. Several speakers rather than one
# adapter, so held apart from `SPOKEN_ONLY_BY_ITS_ADAPTER`.
THE_DRIVER = ("psycopg", "psycopg_pool", "postgres.driver")
SPOKEN_TO_THE_DRIVER_BY = ("postgres", "incident_record", "incident_memory.filing",
                           "repository_index.records")

# What the kernel may import beyond the standard library, and so all it may
# install: the library its models and settings are written in. `pydantic_core`
# is pydantic's own, which pydantic pins and a custom type's schema is written
# in. A driver, an SDK, a server, even an instrumentation API is the package
# that speaks it - and a kernel that imported one would install it into every
# module in the workspace.
THE_KERNEL_S_THIRD_PARTIES = frozenset({"pydantic", "pydantic_core", "pydantic_settings"})

# The same two as the kernel's configuration declares them, by distribution.
# Held apart from the imports because a dependency nothing imports is still
# installed: what the kernel declares is what every module gets.
THE_KERNEL_S_DEPENDENCIES = frozenset({"pydantic", "pydantic-settings"})

# The autonomy policy, and the one name in it that makes an admission.
AUTONOMY = "mitigation.autonomy"
ADMIT = "admit"

# Who may make one: the walk, whose gate and mitigation node ask the policy; the
# worker's root, which binds the policy into what the walk is handed; and the
# policy, where it is written. Each is a module and everything under it.
# Everybody else may name `Admitted` - the Mitigator's write accepts nothing
# else - and never `admit`, since `admit` takes the reach it judges by from its
# caller: a Mitigator that called it with the address its own action names
# would admit that action wherever it was aimed.
WHO_MAY_ADMIT = frozenset({"orchestrator", "apps.worker", AUTONOMY})

# Each adapter's write side - the class that writes, and the settings holding the
# credential that does - by the module it is spelled from. Written beside the
# read side in the same module, which is why import-linter, seeing modules, cannot
# hold the line, and why a name is what is refused. The read tier is held to its
# reads by its root building the read side alone: a root that built a write side
# would hand the read server a rollback, whatever its port is typed as.
THE_WRITE_SIDES = {
    "deployment_platform.argocd": frozenset({"ArgoCd", "ArgoCdClient", "ArgoCdSettings"}),
    "flag_provider.unleash": frozenset({"Unleash", "UnleashSettings"}),
    "code_host.github": frozenset({"GitHub", "GitHubSettings"})
}
# Who may name one besides its own adapter: the write tier's root, which builds
# every one. An allow-list rather than the read tier's modules forbidden, so a
# root added later, or a library, is held with no list to keep.
WHO_MAY_WRITE = frozenset({"apps.write_mcp"})

# The package every process's root lives in, its configuration, and how a
# workspace package is named as a distribution.
APPS = "apps"
APPS_CONFIGURATION = MODULES / APPS / "pyproject.toml"
WORKSPACE_DISTRIBUTION = "argus-"

# Where the adapter that several roots build is chosen, once for all of them. In
# the roots' package and no root: it is no process, has no extra, and runs in
# whichever process imports it.
WHERE_ADAPTERS_ARE_CHOSEN = f"{APPS}.adapters"

# Where what several processes do alike as they start is, once for all of them. No
# root either, for the same reasons, and it chooses no vendor.
WHERE_STARTS_ARE_SHARED = f"{APPS}.starting"

# The two of them: what is beneath `apps` and is no process's root.
WHERE_ROOTS_SHARE = frozenset({WHERE_ADAPTERS_ARE_CHOSEN, WHERE_STARTS_ARE_SHARED})

# The database's package, and where a root waits for a database that is out of reach
# as it starts.
THE_DATABASE = "postgres"
THE_WAIT_FOR_THE_DATABASE = f"{WHERE_STARTS_ARE_SHARED}.database"

# The processes that reach the database and wait for none, each with why. Reported
# stale the day it waits, or no longer reaches one.
WAIT_FOR_NO_DATABASE: Mapping[str, str] = {
    "schema": "a job that runs once and is started again by nothing: it fails with its "
              "failure, and whoever ran it is told"
}

# What a run taken back is raised as, and the one module that catches it.
RUN_LOST = "RunLost"
WHERE_A_LOST_RUN_IS_CAUGHT = "orchestrator.worker"

# What catches a lost run without naming it, and every other thing that stops a
# process. A bare `except` is read as the first.
EVERYTHING = frozenset({"BaseException", "BaseExceptionGroup"})

# The functions that catch everything and do not raise it again, each by its
# module and its name there, and why. Reported stale the day it no longer does.
HANDED_ON: Mapping[str, str] = {
    "background_loop.running.side_by_side.until_it_stops": "hands it to the thread that waits, "
                                                           "which raises it",
    "llm_anthropic.bounding.within_the_time.run": "hands it to the thread that waits, which "
                                                  "raises it"
}

# What a block takes a connection by, or works on one it was handed by - a
# pool's, a process's own, a transaction or a cursor on one - as the last name
# of the call, a leading underscore aside.
HOLDS_A_CONNECTION = frozenset({"at_one_moment", "atomic", "connect", "connect_from_env",
                                "connection", "connections", "cursor", "pipeline",
                                "transaction", "unit_of_work"})

# What repeats a pass for as long as a process lives. Called inside such a block,
# every pass fails as the driver says it: an outage is counted as a fault, and a
# run taken back is tried again.
REPEATS_A_PASS = "pass_forever"

# What catches the driver's refusal of a write whose run was taken back, inside
# such a block: every failure, or a class of the driver's it arrives as. The
# database's own state is in no class Postgres defines, so the driver raises it
# as a plain `DatabaseError`; a pipeline cut short by it raises
# `PipelineAborted`, an `OperationalError`, over it.
EVERY_FAILURE = EVERYTHING | {"Exception", "ExceptionGroup"}
THE_REFUSAL_ARRIVES_AS = frozenset({"psycopg.Error", "psycopg.DatabaseError",
                                    "psycopg.OperationalError", "psycopg.errors.Error",
                                    "psycopg.errors.DatabaseError",
                                    "psycopg.errors.OperationalError",
                                    "psycopg.errors.PipelineAborted"})

# The parameters a port may give a default, each by its module and its name there,
# and what takes its place when a caller leaves it out. Reported stale the day it
# has none.
LEFT_TO_THE_PORT: Mapping[str, str] = {
    "agent_runtime.client.Conversation.__call__.within": "the provider's own bound",
    "agent_runtime.client.LLMClient.converse.max_tokens": "the provider's own policy",
    "agent_runtime.client.LLMClient.converse.within": "the provider's own bound"
}

# What binds some of a call's arguments and leaves the rest unchecked: mypy says
# nothing of one it was never given.
PARTIAL = "functools.partial"

# Every module besides a package's `__init__` that another package may name, and
# why. A door is that module alone, and `.*` any one module directly under it;
# a module of `modules/` that is not here is its package's own, with no line
# written to make it so. The list says what may be named and never by whom: who
# may go through one is another rule's - a contract's, `WHO_MAY_ADMIT`'s,
# `SPOKEN_TO_THE_DRIVER_BY`'s. A door still runs its package's `__init__`, so
# none is here for what it keeps from being loaded.
#
# The adapters are doors because a package that offered its own at its front
# door would name the vendor there, outside the adapter.
THE_DOORS: Mapping[str, str] = {
    # The kernel's.
    "core.embedding": "the embedder's port, which names no third party",
    "core.models": "the four types every context names",
    "core.replay": "what a run's requests to the model and to the tiers are recorded through",
    "core.still_wanted": "whether anybody still wants an incident worked on, asked by the "
                         "agents' loops and by the Mitigator, which installs no agent runtime",
    "core.stored": "how a stored row is brought up to the shape it is read in",
    "core.telemetry": "the names telemetry is spelled in",
    "core.vector_store": "the vector store's ports, which name no third party",
    # The vendors' adapters, their settings and the words of their wires.
    "alert_source.grafana": "Grafana's adapter",
    "alerting_platform.grafana": "Grafana's adapter",
    "cache_store.redis": "Redis's adapter",
    "chat_platform.slack": "Slack's adapter",
    "chat_platform.slack_deliveries": "the words of Slack's deliveries, which the suites "
                                      "that write one name rather than restate",
    "chat_platform.slack_posting": "the words of Slack's posts, which the suites that read "
                                   "one name rather than restate",
    "code_host.github": "GitHub's adapter",
    "deployment_platform.argocd": "Argo CD's adapter",
    "exchange_rate_source.frankfurter": "Frankfurter's adapter",
    "flag_provider.unleash": "Unleash's adapter",
    "log_source.target_service": "the Target Service's adapter",
    "metrics_source.prometheus_adapter": "Prometheus's adapter",
    "metrics_source.prometheus_settings": "the settings of Prometheus's adapter",
    "oncall_source.pagerduty_adapter": "PagerDuty's adapter",
    "oncall_source.pagerduty_settings": "the settings of PagerDuty's adapter",
    "oncall_source.pagerduty_webhooks": "the words of PagerDuty's deliveries, which the "
                                        "suites that write one name rather than restate",
    "pay_band_source.bamboohr_adapter": "BambooHR's adapter",
    "pay_band_source.bamboohr_settings": "the settings of BambooHR's adapter",
    "push_source.github": "GitHub's adapter",
    "revenue_source.stripe_adapter": "Stripe's adapter",
    "revenue_source.stripe_settings": "the settings of Stripe's adapter",
    "service_register.target_service": "the Target Service's adapter",
    "telemetry.langfuse": "Langfuse's part of the telemetry a root starts",
    # The modules a rule tells apart from their package, which it could not once
    # the package offered what they hold.
    "incident_memory.delivering": "the deliverer's, which the walk's contract forbids the walk",
    "incident_memory.keeping": "writes the store, which the walk's contract forbids the walk",
    "mitigation.autonomy": "the autonomy policy, which a contract leaves to the walk, the "
                           "worker's root and the Mitigator",
    "postgres.driver": "hands back the database's driver, which `SPOKEN_TO_THE_DRIVER_BY` "
                       "leaves to the packages that make statements",
    "repository_index.records": "the index's rows, the one part of the package a contract "
                                "leaves to the web application, and which speaks to the "
                                "driver",
    "vector_store_qdrant.indexing": "the store's writing side, which a contract leaves to "
                                    "the deliverer's and the index's roots",
    # What a process is started by, and what a suite arranges.
    "apps.*": "each process's root, started by its module path",
    "incident_record.repository.*": "the rows a suite arranges that no role writes; a "
                                    "contract keeps everything that ships outside the "
                                    "package from them"
}
# How a door names any one module directly under a package.
ANY_ONE = ".*"

# Where each package's entry is, what holds the packages that have one, and an
# entry's start: a bullet naming the packages it is about by their directories,
# before the dash its text begins after.
THE_MAP = REPOSITORY / "docs" / "workspace-map.md"
THE_PACKAGES_HOMES = ("modules", "test_support")
A_MAP_ENTRY = re.compile(r"^\s*- (`(?:modules|test_support)/[a-z0-9_]+/`.*?) - ", re.MULTILINE)
A_MAP_ENTRY_S_PACKAGE = re.compile(r"`((?:modules|test_support)/[a-z0-9_]+)/`")

# Every vendor Argus speaks to, by each spelling code gives it, as the words it
# is made of. Code and strings alike are read as words - split at an underscore,
# a hyphen, a space or a change of case, so `ArgoCd`, `argo_cd`, `"argo-cd"` and
# `"Argo CD"` are each `argo cd` - and a spelling is found only as whole words in
# a row: `unleashed` and `striped` name nobody. PromQL is Prometheus's language
# and Claude is Anthropic's models, each named for its vendor. A vendor is
# spoken by its adapter, and an adapter is a module named for it - so a name or
# a string carrying one anywhere else is the vendor leaking past its port. An
# embedder's library is one too, though it is no service: a question's vector
# held against passages another embedder read finds the wrong ones, and nothing
# fails.
VENDORS = {
    "anthropic": ("anthropic", "claude"),
    "argocd": ("argocd", "argo cd"),
    "bamboohr": ("bamboohr", "bamboo hr"),
    "fastembed": ("fastembed", "fast embed"),
    "frankfurter": ("frankfurter",),
    "github": ("github", "git hub"),
    "grafana": ("grafana",),
    "langfuse": ("langfuse",),
    "pagerduty": ("pagerduty", "pager duty"),
    "prometheus": ("prometheus", "promql", "prom ql"),
    "qdrant": ("qdrant",),
    "redis": ("redis",),
    "slack": ("slack",),
    "stripe": ("stripe",),
    "unleash": ("unleash",)
}

# A word, as `VENDORS` reads one: a run of capitals not starting a capitalised
# word (`CD` in `ArgoCD`), a word with or without its capital, or a number.
WORD = re.compile(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+|[0-9]+")

# What reads the environment by name: a connection to the database the
# environment names, and the environment itself. A process's root reads them,
# once, and hands each library the part it reads; anywhere else one is a service
# locator, reached through a default argument as often as through a call. A
# settings class reads it too, and is found by its bases (below).
READS_THE_ENVIRONMENT = frozenset({"connect_from_env",
                                   "environ", "environb", "getenv", "getenvb"})

# What every class that reads its fields from the environment is built on,
# directly or through another such class - the base every module declares its
# settings on (`core.DeclaredSettings`), the base for an adapter's
# (`core.AdapterSettings`), the kernel's own (`core.TelemetrySettings`) and
# every module's and adapter's own. Using one is reading the environment
# whatever it is handed: each field it is not handed comes from there.
READS_ITS_FIELDS_FROM_THE_ENVIRONMENT = "BaseSettings"

# The kernel's base for an adapter's settings, which is how a module says it is an
# adapter: where a vendor is reached is a setting.
AN_ADAPTER_S_SETTINGS = "AdapterSettings"

# What a deployment's environment is written from, beside the code: the example
# every `.env` is copied from, and the compose files the stacks are stood up
# with - whose containers' `environment:` and each env file they load
# (`env_file:`) name variables too. Each by its path from the repository's root.
THE_EXAMPLE_ENVIRONMENT = ".env.example"
COMPOSE_FILES = ("docker-compose*.yml", "compose/*.yml")
ENVIRONMENT = "environment"
ENV_FILE = "env_file"
ENV_FILE_PATH = "path"
MERGE = "<<"
COMPOSE_SUFFIXES = (".yml", ".yaml")

# An env file a compose file loads that is no file of this checkout's, and why.
NOT_CHECKED_IN = {
    ".env": "each developer's own, copied from `.env.example`, which is read in its place"
}

# A variable the configuration names that no settings class declares, and what
# reads it instead. Each is reported stale the day nothing names it any more or a
# settings class declares it.
READ_BY_ANOTHER = {
    "ARGOCD_ACCOUNTS": "the Target Service's Argo CD stand-in, which says which account "
                       "each token is; the Target Environment's compose file hands it on",
    "FAKETIME_DONT_FAKE_MONOTONIC": "libfaketime, which puts the stack's postgres on the "
                                    "stack's clock",
    "FAKETIME_NO_CACHE": "libfaketime, which puts the stack's postgres on the stack's clock",
    "FAKETIME_TIMESTAMP_FILE": "libfaketime, which puts the stack's postgres on the stack's "
                               "clock",
    "LD_PRELOAD": "the dynamic loader, which loads libfaketime into the stack's postgres",
    "POSTGRES_DB": "the postgres image's entrypoint, which creates the database",
    "POSTGRES_PASSWORD": "the postgres image's entrypoint, which creates its first login",
    "POSTGRES_USER": "the postgres image's entrypoint, which creates its first login",
    "PROMETHEUS_REPORTING_LAG_MINUTES": "the Target Service's Prometheus stand-in, which "
                                        "reports each minute that late - held equal to "
                                        "METRICS_REPORTING_LAG_MINUTES by `noxfile.py`",
    "PYTHONPATH": "the interpreter in the Target Service's container, under replay",
    "SIM_CLOCK_SPEED": "the clock the stack runs on, read by name as each process starts "
                       "(`core.clock`), and the Target Environment's clock and stand-ins",
    "TARGET_SERVICE_DOUBLE": "the e2e suite's driver (`tests/e2e/framework/argus.py`), "
                             "which stages its anchor through the shop's stand-in"
}

# How pydantic-settings (2.15, `PydanticBaseEnvSettingsSource._extract_field_info`)
# is told the variables a field is read from. By the field's name behind its
# class's prefix, unless the field names variables of its own - its
# `validation_alias`, or else its `alias`: a string, each choice of an
# `AliasChoices` (an `AliasPath` among them by its first element), or every
# string of a lone `AliasPath` - which are read bare. `env_prefix_target` says
# which of the two the prefix goes in front of, and a field naming its own is
# read by its field's name as well where the class populates by name; an
# alias generator names whatever field names none. A class's configuration is
# its bases', the later base's over the earlier and `BaseSettings`' own saying
# no prefix, under its `model_config` - a call or a dict literal - under its
# class keywords. Private attributes, `ClassVar`s and the configuration itself
# are no field.
SETTINGS_CONFIGURATION = "model_config"
ENV_PREFIX = "env_prefix"
ENV_PREFIX_TARGET = "env_prefix_target"
BY_NAME = ("populate_by_name", "validate_by_name")
ALIAS_GENERATOR = "alias_generator"
NAMING_SETTINGS = (ENV_PREFIX, ENV_PREFIX_TARGET, *BY_NAME, ALIAS_GENERATOR)
THE_SETTINGS_DEFAULTS = {ENV_PREFIX: "", ENV_PREFIX_TARGET: "variable"}
# Whether each target puts the prefix in front of the field's name, and of an alias.
PREFIXED = {"variable": (True, False), "alias": (False, True), "all": (True, True)}
FIELD = "Field"
VALIDATION_ALIAS = "validation_alias"
ALIAS = "alias"
ALIAS_CHOICES = "AliasChoices"
ALIAS_PATH = "AliasPath"
CLASS_VARIABLE = "ClassVar"

# The one annotation whose arguments are not all types: the first is, and what
# follows it is metadata - often a call, which builds something.
ANNOTATED = "Annotated"

# Where the environment is read outside a root, and why each may. Each covers its
# whole module, so one that no longer reads anything is reported as stale.
READ_WHERE_DEFINED = {
    "core.timestamps": "the clock the stack runs on, named once, on first use - which "
                       "each process's root makes first thing in `main`",
    "postgres.__init__": "the database's export list, which names `connect_from_env`",
    "postgres.db": "defines `connect_from_env`, the suites' and the scripts' connection - "
                   "named by no shipped module but this one and the database's export list",
    "postgres.migrations.env": "Alembic's own entry script, which nothing hands a parameter: "
                               "`alembic revision` runs it with "
                               "no root at all, and under the schema job it reads the database's "
                               "settings from the environment `apps.schema` read them from"
}

# What each process's root asks for first thing in its entry point: the clock the
# stack runs on, so that a stack configured by half is refused as the process
# starts rather than at the first timestamp a walk writes.
THE_CLOCK = "the_clock"
ENTRY_POINT = "main"

# Each process's root, and everything beneath it: where adapters are built and
# handed out as their ports, which is the one job that has to name every vendor
# it builds. The same package the composition-root contract lets import every
# adapter.
WIRING = frozenset({APPS})

# What still names a vendor outside its adapter: which vendors, and what takes
# them away. An allowance is a debt with a name on it, and covers the vendors it
# lists and no other - a module allowed GitHub that starts naming Slack is
# refused - and each vendor the module stops naming is reported as stale and
# must go from the list. Empty: every debt is paid.
NOT_YET: dict[str, tuple[frozenset[str], str]] = {}

# Another vendor's name an adapter has to say because its own vendor's wire
# says it, by adapter: a route of Grafana's is named for the Prometheus-
# compatible API it serves. The adapter may say that vendor's name and no other;
# reported stale the day it no longer does.
SAID_ON_ITS_VENDOR_S_WIRE = {
    "alerting_platform.grafana": frozenset({"prometheus"})
}

# Every vendor a module may name beside its own, by module: the debts and the
# words an adapter's wire says, held to the same rule.
ALLOWED_BESIDE_ITS_OWN: dict[str, frozenset[str]] = {
    module: (NOT_YET[module][0] if module in NOT_YET else frozenset())
    | SAID_ON_ITS_VENDOR_S_WIRE.get(module, frozenset())
    for module in NOT_YET.keys() | SAID_ON_ITS_VENDOR_S_WIRE.keys()
}

# The vendors a root may name itself, by the module that names them, and what it
# builds each for: a side of a port that no other root builds, so the root is the
# one place it is chosen already. Each is reported stale the day the module names
# it no more. The code host is not the read tier's: the index's root reads it too.
BUILT_BY_ONE_ROOT: dict[str, tuple[frozenset[str], str]] = {
    "apps.read_mcp": (frozenset({"argocd", "grafana", "prometheus", "unleash"}),
                      "the reading sides of the deployment platform and the flags, and the "
                      "alert rules and the metrics, which the read tier alone serves"),
    "apps.web": (frozenset({"github", "grafana"}),
                 "the senders of pushes and of alerts, whose deliveries the web process "
                 "alone hears"),
    "apps.worker.assembling": (frozenset({"bamboohr", "frankfurter", "stripe"}),
                               "the pay bands, the rates and the revenue an incident's cost "
                               "is worked out from, which the walk alone reads"),
    "apps.write_mcp": (frozenset({"argocd", "github", "redis", "unleash"}),
                       "the writing sides of the deployment platform, the code host and the "
                       "flags, which `WHO_MAY_WRITE` leaves to the write tier, and the cache "
                       "whose entries it discards")
}
VENDORS_OF_ONE_ROOT: dict[str, frozenset[str]] = {
    module: vendors for module, (vendors, _) in BUILT_BY_ONE_ROOT.items()
}

# The ports several vendors may answer at once, and why that is no swap left half
# made. Reported stale the day no root chooses an adapter of one.
ANSWERED_BY_SEVERAL: Mapping[str, str] = {
    "alert_source": "hears as many senders as are registered, each at an address of its own "
                    "- which is what registering them is for"
}

# The adapters named for no vendor, and why there is none to name. Each covers a
# module and everything beneath it, and is reported stale the day no adapter there
# is named for none.
OF_NO_VENDOR: Mapping[str, str] = {
    "log_source.target_service": "reads the logs of the service Argus watches, which is no "
                                 "vendor",
    "service_register.target_service": "reads the register of the service Argus watches, "
                                       "which is no vendor"
}

# The packages that hold an adapter, are not named for its vendor and keep no port,
# and what the adapter answers instead. Reported stale the day one keeps a port, or
# holds no adapter.
WITHOUT_A_PORT: Mapping[str, str] = {
    "telemetry": "answers OpenTelemetry's own API, which instrumented code speaks: a backend "
                 "is where the exporters send, and brings no client of its own"
}

# The last part of a port's dotted name - `deployment_platform.port` - which is
# what every module outside its package reads, and so where a vendor's shape
# would travel past the adapter without any vendor's name to give it away.
PORT = "port"

# What an enum is declared on, by the name its base is spelled with.
ENUM_BASES = frozenset({"Enum", "StrEnum", "IntEnum", "Flag", "IntFlag"})

# How many of a type's names its own adapter has to say on its vendor's wire for
# the type to be the vendor's shape: one name in common is shared vocabulary.
A_SHAPE = 2

# What a type annotation names a set of strings with, and what a module-level
# name is declared a type alias with.
LITERAL = "Literal"
TYPE_ALIAS = "TypeAlias"

# What a module binds its logger with: a logging call's message and its `extra`
# stay in the process, and reach no vendor.
GET_LOGGER = frozenset({"logging.getLogger", "getLogger"})
LOGGER = frozenset({"logging.Logger", "Logger"})

# What opens a scope of its own, whose names the scope around it does not see.
SCOPES = (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.ClassDef)

# The keyword a logging call is handed its structured fields under, whose keys
# are the log's and nobody else's.
EXTRA = "extra"

# What a package's own module is called, which a front door's import names by
# the package alone.
INIT = "__init__"

# Port types shaped like their vendor's wire that may be, by the module that
# declares each and the type: the names of it the reason covers, and why. A name
# that matches and is not covered is reported, and a covered name that no longer
# matches is reported stale.
SHAPED_LIKE_ITS_VENDOR: dict[str, dict[str, tuple[frozenset[str], str]]] = {
    "agent_runtime.tool_definition": {
        "ToolDefinition": (frozenset({"name", "description", "properties", "required"}),
                           "a tool as every model API and MCP describe one: a name, a "
                           "description, and JSON Schema's properties and required")
    },
    "agent_runtime.turn": {
        "ToolCall": (frozenset({"id", "name"}),
                     "a call as every tool-calling API names one; its third field is "
                     "Argus's `arguments`, not the vendor's `input`")
    },
    "chat_platform.port": {
        "Written": (frozenset({"message", "text"}),
                    "every chat platform's two words for what a person wrote: the message, "
                    "and its text")
    },
    "code_host.port": {
        "Relation": (frozenset({"ahead", "behind", "diverged", "identical"}),
                     "how git says two commits stand: one ahead of, behind, diverged from or "
                     "identical to the other"),
        "ChangedFile": (frozenset({"path", "status", "patch"}),
                        "a unified diff's own words for a file in it: its path, its status "
                        "and its patch"),
        "SourceDifference": (frozenset({"base", "head", "files"}),
                             "git's words for a comparison: a base, a head and the files "
                             "between")
    },
    "agent_runtime.model_policy": {
        "Reasoning": (frozenset({"low", "medium", "high"}),
                      "a five-step scale of Argus's own, mapped member by member onto the "
                      "model's effort; its lowest three are the plain words the vendor's "
                      "effort uses too")
    },
    "evidence_contract.placement": {
        "PodPlacement": (frozenset({"pod", "node", "started_at"}),
                         "Kubernetes's nouns for where a workload runs - the pod, its node "
                         "and when it was created - which Argo CD only relays")
    },
    "mitigation_contract.undo_descriptor": {
        "DeploymentRef": (frozenset({"id", "revision"}),
                          "the platform's own id for a deployment, opaque past its adapter, "
                          "and the revision it applied - what any deployment platform names "
                          "one by")
    },
    "evidence_contract.unit": {
        "Unit": (frozenset({"bytes", "percent", "seconds"}),
                 "units of measure, which every metrics platform spells as everybody does")
    },
    "deployment_platform.port": {
        "DeploymentRecord": (frozenset({"repo_url", "path", "revision", "deployed_at",
                                        "initiated_by"}),
                             "git's own address for a set of manifests - the repository, the "
                             "path in it and the revision - and what any deployment is "
                             "asked: when it landed and who started it")
    },
    "push_source.port": {
        "Pushed": (frozenset({"repository", "ref", "after"}),
                   "what git's own update hook is handed for a push: the repository, the "
                   "ref and the commit it now points to")
    },
    "revenue_source.port": {
        "Charge": (frozenset({"amount", "currency", "succeeded"}),
                   "money as any payment processor reports it: an amount in a currency, and "
                   "whether the payment went through - a boolean of Argus's where the "
                   "vendor's is a status")
    }
}

# Strings an adapter hands to code that are Argus's own words, not its vendor's
# wire, by adapter - a module, or a package of the adapter's to cover each of its
# modules: the words, and why. Each is reported stale the day no module there
# says it any more.
ARGUS_S_OWN_ON_THE_WIRE: dict[str, tuple[frozenset[str], str]] = {
    "alert_source.grafana": (
        frozenset({"service", "severity", "summary", "claim", "stale_entry_keys",
                   "stale_entries_found"}),
        "the labels and annotations a rule in the estate writes for the adapter to read; "
        "Grafana's own words there are the fingerprint, when it started, the generator's URL "
        "and whether it resolved"
    ),
    "alerting_platform.grafana": (
        frozenset({"above", "below"}),
        "`WorseWhen`'s values, which the adapter's own table translates Grafana's "
        "comparisons into"
    ),
    "deployment_platform.argocd": (
        frozenset({"written_at", "was_replicas", "replicas_asked_for"}),
        "the undo descriptors' own fields, named to the copy of a descriptor the adapter "
        "dates or completes - never sent to Argo CD"
    ),
    "deployment_platform.argocd.server": (
        frozenset({"application"}),
        "`MarkedObject`'s value for the thing a mark sits on, which the adapter's own "
        "server is asked by; Argo CD's wire says it only as its routes' `applications`"
    ),
    "metrics_source.prometheus_adapter": (
        frozenset({"bucket_id", "cache_hit_ratio", "cpu_limit_cores", "cpu_used_cores",
                   "error_rate", "memory_limit_bytes", "memory_used_bytes", "p50_ms", "p95_ms",
                   "p99_ms", "process_start_time_seconds", "request_volume"}),
        "the adapter keys its own tables by `MetricBucket`'s fields - each mapped to the "
        "query that fills it, the whole numbers among them, the ones every bucket needs and "
        "the latencies - and none of those keys is sent to Prometheus: the queries are"
    )
}


def _the_modules_on_disk() -> set[str]:
    """Every package under `modules/` that a contract could have an opinion about.

    `modules/` alone: what lives in `test_support/` - the testkit and the doubles -
    is never imported by anything that ships, and a contract naming it would be a
    contract about the suites.
    """
    return {
        directory.name
        for directory in MODULES.iterdir()
        if directory.is_dir() and (directory / "pyproject.toml").exists()
    }


def _the_contracts() -> list[dict[str, object]]:
    """The contracts as `pyproject.toml` declares them."""
    with CONFIGURATION.open("rb") as configuration:
        contracts = tomllib.load(configuration)["tool"]["importlinter"]["contracts"]

        return list(contracts)


def _the_modules_the_contracts_see() -> set[str]:
    """What `root_packages` names - the whole of what import-linter will analyze."""
    with CONFIGURATION.open("rb") as configuration:
        return set(tomllib.load(configuration)["tool"]["importlinter"]["root_packages"])


def _the_independent_modules() -> set[str]:
    """The packages the independence contract says know nothing of each other.

    Read from the contract because the contract is where the membership is
    argued, and a second list here is the one that goes stale the day a sixth
    agent is written.
    """
    for contract in _the_contracts():
        if contract.get("name") != INDEPENDENCE_CONTRACT:
            continue

        modules = contract.get("modules", [])

        if isinstance(modules, list):
            return {str(module) for module in modules}

        break

    print(
        f"no contract named [{INDEPENDENCE_CONTRACT}] in pyproject.toml, so the "
        "agents cannot be read and their suites cannot be held apart.",
        file=sys.stderr
    )
    sys.exit(1)


def _the_autonomy_contract() -> Mapping[str, Any]:
    """The autonomy contract as `pyproject.toml` declares it.

    Read whole rather than restated here, for the reason the agents are:
    who may reach the policy is argued in the contract, and the suites are held
    to that one list of allowances.
    """
    for contract in _the_contracts():
        if contract.get("name") == AUTONOMY_CONTRACT:
            return contract

    print(
        f"no contract named [{AUTONOMY_CONTRACT}] in pyproject.toml, so who may "
        "reach the autonomy policy cannot be read and the suites cannot be held to it.",
        file=sys.stderr
    )
    sys.exit(1)


def _the_walk() -> set[str]:
    """The packages that walk an incident, as the walk's contract names them.

    Read from the contract for the reason the agents are: the contract is where
    the membership is argued, and the rule over the SDKs is the same rule's
    other half.
    """
    for contract in _the_contracts():
        if contract.get("name") != WALK_CONTRACT:
            continue

        modules = contract.get("source_modules", [])

        if isinstance(modules, list):
            return {str(module) for module in modules}

        break

    print(
        f"no contract named [{WALK_CONTRACT}] in pyproject.toml, so the packages "
        "that walk an incident cannot be read and held to it.",
        file=sys.stderr
    )
    sys.exit(1)


def the_chains_to_a_store_the_fence_cannot_reach(
    graph: ImportGraph, walk: Iterable[str]
) -> list[tuple[str, ...]]:
    """Every way a package that walks an incident reaches a store with no fence.

    Each chain begins in one of `walk` and ends at one of the SDKs, directly or
    through anything in between - a walk calling the store's writer writes as
    surely as one holding the client. Recall's one read is taken out of `graph`
    first, so a chain that ends in it is no chain; `graph` is changed by that,
    and is the caller's to have built for this.

    Empty where the walk holds to the rule, which is the whole of what passing
    means.
    """
    reader, read = THE_WAY_RECALL_READS

    if reader in graph.modules and graph.direct_import_exists(importer=reader, imported=read):
        graph.remove_import(importer=reader, imported=read)

    return sorted(
        chain
        for package in sorted(walk) if package in graph.modules
        for store in STORES_THE_FENCE_CANNOT_REACH if store in graph.modules
        for chain in graph.find_shortest_chains(importer=package, imported=store)
    )


def the_vendors_spoken_past_their_adapter(graph: ImportGraph) -> list[tuple[str, str]]:
    """Every module that imports a vendor's SDK without being its adapter, with
    the SDK it imports.

    Direct imports only: a module reaching the SDK through its adapter is using
    the port's other side, which is what the adapter is for. Empty where every
    SDK is spoken by its adapter alone.
    """
    return sorted(
        (importer, vendor)
        for vendor, adapter in SPOKEN_ONLY_BY_ITS_ADAPTER.items() if vendor in graph.modules
        for importer in graph.find_modules_that_directly_import(vendor)
        if importer != adapter and not importer.startswith(f"{adapter}.")
    )


def the_driver_spoken_past_the_store(graph: ImportGraph) -> list[tuple[str, str]]:
    """Every module that imports the database's driver without being one of
    `SPOKEN_TO_THE_DRIVER_BY` or inside one, with the part of the driver it
    imports.

    Direct imports only, as for a vendor's SDK: a module reaching the driver
    through `postgres` holds what `postgres` hands it. Empty where the driver
    is spoken to by those alone.
    """
    return sorted(
        (importer, driver)
        for driver in THE_DRIVER if driver in graph.modules
        for importer in graph.find_modules_that_directly_import(driver)
        if not any(importer == speaker or importer.startswith(f"{speaker}.")
                   for speaker in SPOKEN_TO_THE_DRIVER_BY)
    )


def _the_driver_is_spoken_to_by_the_store_alone(graph: ImportGraph) -> None:
    """Refuses a module that imports the database's driver past the store."""
    spoken = the_driver_spoken_past_the_store(graph)

    if spoken:
        print(
            "these import the database's driver, which only "
            + ", ".join(SPOKEN_TO_THE_DRIVER_BY) + " may:\n"
            + "\n".join(f"  {importer} -> {driver}" for importer, driver in spoken)
            + "\nHold a `postgres.UnitOfWork`, and catch `postgres.StoreError`.",
            file=sys.stderr
        )
        sys.exit(1)


def _the_whole_graph() -> ImportGraph:
    """The workspace's import graph with the third parties in it - built here
    and nowhere else, because import-linter's would then hold every one of its
    contracts against them too."""
    return grimp.build_graph(
        *sorted(_the_modules_the_contracts_see()),
        include_external_packages=True,
        cache_dir=None
    )


def _every_vendor_is_spoken_by_its_adapter_alone(graph: ImportGraph) -> None:
    """Refuses a module that reaches a vendor's SDK past the port."""
    spoken = the_vendors_spoken_past_their_adapter(graph)

    if spoken:
        print(
            "these import a vendor's SDK that only its adapter may:\n"
            + "\n".join(
                f"  {importer} -> {vendor}\n      only {SPOKEN_ONLY_BY_ITS_ADAPTER[vendor]} may"
                for importer, vendor in spoken
            )
            + "\nHold the port, and let the process's root build the adapter.",
            file=sys.stderr
        )
        sys.exit(1)


def the_kernel_s_imports_past_its_third_parties(graph: ImportGraph) -> list[tuple[str, str]]:
    """Every module of the kernel that imports a third party beyond its own, with
    the third party.

    A third party is what a graph built with externals squashes, and the
    standard library is none. Direct imports only: a third party reached through
    one of the kernel's own is that one's dependency. Empty where the kernel
    imports nothing but its own.
    """
    kernel = {KERNEL} | (graph.find_descendants(KERNEL) if KERNEL in graph.modules else set())

    return sorted(
        (importer, imported)
        for imported in graph.modules
        if graph.is_module_squashed(imported)
        and imported not in THE_KERNEL_S_THIRD_PARTIES
        and imported not in sys.stdlib_module_names
        for importer in graph.find_modules_that_directly_import(imported)
        if importer in kernel
    )


def the_kernel_s_dependencies_past_its_own(configuration: Mapping[str, Any]) -> list[str]:
    """Every distribution the kernel's configuration installs beyond its own
    two - a dependency, or one an extra adds - read from its `pyproject.toml`,
    as `configuration`.

    An extra counts: it is a dependency an importer opts into, and the kernel
    has none to offer - each is the package that speaks it.
    """
    project = configuration.get("project", {})
    requirements = [
        *project.get("dependencies", []),
        *(requirement for extra in project.get("optional-dependencies", {}).values()
          for requirement in extra)
    ]

    return sorted({_the_distribution_named_by(requirement) for requirement in requirements}
                  - THE_KERNEL_S_DEPENDENCIES)


def _the_kernel_installs_its_own_alone(graph: ImportGraph) -> None:
    """Refuses a kernel that imports or declares a third party beyond its own."""
    imported = the_kernel_s_imports_past_its_third_parties(graph)

    with KERNEL_CONFIGURATION.open("rb") as configuration:
        declared = the_kernel_s_dependencies_past_its_own(tomllib.load(configuration))

    if imported or declared:
        declared_in = KERNEL_CONFIGURATION.relative_to(REPOSITORY).as_posix()

        print(
            "the kernel reaches past its own third parties:\n"
            + "".join(f"  {importer} -> {third_party}\n" for importer, third_party in imported)
            + "".join(f"  {declared_in} declares {distribution}\n" for distribution in declared)
            + f"The kernel installs {', '.join(sorted(THE_KERNEL_S_DEPENDENCIES))} and "
              "nothing else; move what needs more into a package of its own.",
            file=sys.stderr
        )
        sys.exit(1)


def _the_walk_reaches_no_store_the_fence_cannot_reach(graph: ImportGraph,
                                                      walk: set[str]) -> None:
    """Refuses a walk that can write somewhere the fence cannot stop it, over the
    graph of the whole workspace with the third parties in it - a copy, since
    the rule takes recall's one read out of the graph it is handed."""
    reached = the_chains_to_a_store_the_fence_cannot_reach(copy.deepcopy(graph), walk)

    if reached:
        print(
            "these reach a store the fence cannot reach, from a package that walks "
            "an incident:\n"
            + "\n".join(f"  {' -> '.join(chain)}" for chain in reached)
            + "\nThe walk files what it means to keep as a row, and tells people "
              "through the event log.",
            file=sys.stderr
        )
        sys.exit(1)


def _the_packages_named_by(path: Path) -> list[tuple[int, str]]:
    """The top-level package of everything this file imports, however it does it.

    Both spellings, because both reach: `import investigation_agent` and
    `from investigation_agent.reasoning import ...` are the same edge, and the
    one that actually appeared in this workspace was the second.
    """
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"))
    except SyntaxError:
        return []  # not this guard's complaint; ruff and mypy both say so first

    named: list[tuple[int, str]] = []

    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module is not None and not node.level:
            named.append((node.lineno, node.module.partition(".")[0]))
        elif isinstance(node, ast.Import):
            named.extend((node.lineno, alias.name.partition(".")[0])
                         for alias in node.names)

    return named


def _the_suites_keep_the_agents_apart(independent: set[str]) -> None:
    """Refuses a suite that borrows from an agent its module does not know.

    The other half of the independence contract, applied where the contract
    cannot see. import-linter analyzes `root_packages`, and a test package is
    not one - so an agent's suite could build its doubles out of a sibling
    agent's code and the contract would hold while the double modelled a shape
    the real collaborator does not have. That is not hypothetical: it is how
    this rule came to be written.

    Only the suites of the independent modules are walked, so `orchestrator`'s
    - which imports four agents legitimately, because delegating to them is
    what it does - is outside this by construction rather than by exemption.
    """
    borrowed = [
        (path, lineno, named, whose)
        for whose in sorted(independent)
        for path in sorted((MODULES / whose / "tests").rglob("*.py"))
        for lineno, named in _the_packages_named_by(path)
        if named in independent - {whose}
    ]

    if borrowed:
        print(
            "these suites reach into an agent their own module does not know:\n"
            + "\n".join(
                f"  {path.relative_to(REPOSITORY).as_posix()}:{lineno} -> {named}"
                f"\n      {whose} is independent of it"
                for path, lineno, named, whose in borrowed
            )
            + "\nWhat two agents both need belongs in the narrowest package"
            " that names its purpose.",
            file=sys.stderr
        )
        sys.exit(1)


def the_module_named_by(path: PurePath) -> str:
    """The dotted name a file the suite rules read is imported as, by its path
    from the repository's root: from its package's root under `<module>/tests/`
    or `test_support/<module>/src/`, and from the repository's for the root
    `tests/` and `scripts/`."""
    whose = _whose_file(path)
    parts = path.parts if whose is None else whose[1]

    return ".".join([*parts[:-1], PurePath(parts[-1]).stem])


def _whose_file(path: PurePath) -> tuple[str, tuple[str, ...]] | None:
    """The module a file belongs to and its path beneath that module's package
    root, or `None` for a file of no module's."""
    parts = path.parts

    if len(parts) > 3 and (parts[0], parts[2]) in (("modules", "tests"),
                                                    ("test_support", "tests"),
                                                    ("test_support", "src")):
        return parts[1], parts[3:]

    return None


def _every_module_is_analyzed() -> None:
    """Refuses to report on a graph that does not contain the whole workspace.

    Reported as a failure rather than added silently, because which layer a new
    module belongs to is a decision somebody has to make: adding it here would
    mean guessing, and guessing it into the analysis is how a module ends up
    quietly allowed to import anything.
    """
    unseen = _the_modules_on_disk() - _the_modules_the_contracts_see()

    if unseen:
        print(
            "these modules are not named in `root_packages`, so no contract can "
            "see them:\n"
            + "\n".join(f"  {module}" for module in sorted(unseen))
            + "\nAdd them to `[tool.importlinter] root_packages` in pyproject.toml.",
            file=sys.stderr
        )
        sys.exit(1)


def _every_package_is_this_checkouts() -> None:
    """Refuses to report on code from another checkout than the contracts'.

    Both graphs import the packages from whichever interpreter runs this, and
    each checkout's environment finds them in its own `modules/` - so this
    script run with another checkout's interpreter would hold that checkout's
    code to these contracts, while the rules that read files read these. A
    verdict about a mix can pass when neither checkout would.
    """
    elsewhere: dict[str, Path | None] = {}

    for package in sorted(_the_modules_the_contracts_see()):
        spec = util.find_spec(package)
        origin = None if spec is None or spec.origin is None else Path(spec.origin).resolve()

        if origin is None or not origin.is_relative_to(MODULES.resolve()):
            elsewhere[package] = origin

    if elsewhere:
        print(
            f"these packages are not imported from this checkout's `{MODULES}`, so "
            "the graphs would be of other code than the contracts and files read here:\n"
            + "\n".join(f"  {package}: {origin or 'not importable'}"
                        for package, origin in elsewhere.items())
            + "\nRun this with this checkout's own interpreter (`uv run` from its root).",
            file=sys.stderr
        )
        sys.exit(1)


def _every_suite_file() -> list[Path]:
    """Every file that does not ship and is held to the packages' doors.

    `scripts/` and the doubles' and testkits' own code in `test_support/` are
    here too. Neither is a suite, but both are trees import-linter never sees -
    `root_packages` names no package of `test_support/` - and a rule that held
    everywhere except where nothing checks is the rule already described in
    `CLAUDE.md` and not enforced.
    """
    return [
        path
        for path in [
            *sorted((REPOSITORY / "tests").rglob("*.py")),
            *sorted((REPOSITORY / "scripts").rglob("*.py")),
            *sorted(REPOSITORY.glob("modules/*/tests/**/*.py")),
            *sorted(REPOSITORY.glob("test_support/*/tests/**/*.py")),
            *sorted(REPOSITORY.glob("test_support/*/src/**/*.py"))
        ]
    ]


def the_modules_reached_past_their_doors(
    shipped: Mapping[str, str], suites: Mapping[str, str],
    doors: Collection[str] = frozenset(THE_DOORS)
) -> list[tuple[str, int, str]]:
    """Every place a file names a module of another package that is no door, as
    the file's dotted name, the line and the module.

    `shipped` is each module that ships and `suites` each file that does not -
    a suite, a double, a script - by its dotted name and source. The packages
    held are `shipped`'s; a package may name its own modules, and so may its own
    suite, `orchestrator_test` being `orchestrator`'s. A door is a module's
    dotted name, or a package's with `.*` for any one module directly under it.

    `from p import x` names `p`, unless `x` is a module of `p` that `p` does not
    itself bind to something: a package may offer a function by the name of the
    module that holds it. Deferred imports are read as any other.

    Empty where every package is reached through its `__init__` or a door.
    """
    return sorted({
        (importer, lineno, module)
        for importer, lineno, module in _the_modules_named_across(shipped, suites)
        if not any(_is_the_door(door, module) for door in doors)
    })


def the_doors_nobody_uses(
    shipped: Mapping[str, str], suites: Mapping[str, str],
    doors: Collection[str] = frozenset(THE_DOORS)
) -> list[str]:
    """Every door that no file outside its package names, given as
    `the_modules_reached_past_their_doors` is: a module its package could keep
    to itself, or one that is not there any more."""
    reached = {module for _, _, module in _the_modules_named_across(shipped, suites)}

    return sorted(door for door in doors
                  if not any(_is_the_door(door, module) for module in reached))


def _is_the_door(door: str, module: str) -> bool:
    """Whether `door` is the one `module` is reached by: its own name, or its
    package's with `.*`."""
    return module == door or f"{module.rpartition('.')[0]}{ANY_ONE}" == door


def _the_modules_named_across(
    shipped: Mapping[str, str], suites: Mapping[str, str]
) -> Iterator[tuple[str, int, str]]:
    """Every module beneath a shipped package that a file of another package
    names, as the file's dotted name, the line and the module."""
    modules = {module.removesuffix(f".{INIT}") for module in shipped}
    packages = {module.partition(".")[0] for module in modules}
    bound = {module.removesuffix(f".{INIT}"): _the_names_bound_in(source)
             for module, source in shipped.items() if module.endswith(f".{INIT}")}

    for importer, source in [*shipped.items(), *suites.items()]:
        whose = _the_module_tested_by(importer).partition(".")[0]

        for lineno, module in _the_modules_imported_in(source, importer, modules, bound):
            package, dot, _ = module.partition(".")

            if dot and package in packages and package != whose:
                yield importer, lineno, module


def _the_modules_imported_in(
    source: str, importer: str, modules: Collection[str], bound: Mapping[str, set[str]]
) -> Iterator[tuple[int, str]]:
    """Each module this source imports, as the line and its dotted name, with
    `from p import x` read as `p.x` where that is one of `modules` and `x` is
    not among the names `bound` says `p` binds, and as `p` where it is not."""
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return  # not this guard's complaint; ruff and mypy both say so first

    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            package = _the_module_imported_by(node, importer)

            for alias in node.names:
                named = f"{package}.{alias.name}"
                is_a_module = named in modules and alias.name not in bound.get(package, set())
                yield node.lineno, named if is_a_module else package
        elif isinstance(node, ast.Import):
            yield from ((node.lineno, alias.name) for alias in node.names)


def _the_names_bound_in(source: str) -> set[str]:
    """Every name a module binds at its top: what it imports, defines and
    assigns."""
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return set()  # not this guard's complaint; ruff and mypy both say so first

    names: set[str] = set()

    for statement in tree.body:
        match statement:
            case ast.Import(names=aliases) | ast.ImportFrom(names=aliases):
                names.update(alias.asname or alias.name.partition(".")[0] for alias in aliases)
            case ast.FunctionDef(name=name) | ast.AsyncFunctionDef(name=name) | ast.ClassDef(
                    name=name):
                names.add(name)
            case ast.Assign(targets=targets):
                names.update(*(_the_names_stored_in(target) for target in targets))
            case ast.AnnAssign(target=target):
                names.update(_the_names_stored_in(target))

    return names


def _every_package_is_reached_through_its_doors() -> None:
    """Refuses a file that names another package's module by its path where that
    is no door, and a door nobody goes through."""
    paths = _the_shipped_modules()
    suites = {the_module_named_by(path.relative_to(REPOSITORY)): path
              for path in _every_suite_file()}
    shipped_sources = {module: path.read_text(encoding="utf-8") for module, path in paths.items()}
    suite_sources = {suite: path.read_text(encoding="utf-8") for suite, path in suites.items()}
    reached = the_modules_reached_past_their_doors(shipped_sources, suite_sources)
    unused = the_doors_nobody_uses(shipped_sources, suite_sources)
    paths.update(suites)

    if reached:
        print(
            "these name another package's module by its path, which is no door:\n"
            + "\n".join(
                f"  {paths[importer].relative_to(REPOSITORY).as_posix()}:{lineno} -> {module}"
                for importer, lineno, module in reached
            )
            + "\nTake the name from the package itself, which offers it in its `__init__`, or "
              "say why the module is a door in `THE_DOORS` in scripts/guard_layering.py.",
            file=sys.stderr
        )

    if unused:
        print(
            "nothing outside their package goes through these doors:\n"
            + "\n".join(f"  {door}" for door in unused)
            + "\nTake them out of `THE_DOORS` in scripts/guard_layering.py.",
            file=sys.stderr
        )

    if reached or unused:
        sys.exit(1)


def the_packages_without_an_entry(packages: Collection[str], the_map: str) -> list[str]:
    """Every one of `packages` - each by its directory, `modules/anomaly` - that
    `the_map` has no entry for. An entry is a bullet that begins with the
    directory, and one bullet may name several before the dash its text begins
    after; a package only spoken of in another's entry has none."""
    return sorted(set(packages) - _the_packages_entered_in(the_map))


def the_entries_without_a_package(packages: Collection[str], the_map: str) -> list[str]:
    """Every directory `the_map` has an entry for that is not one of `packages`."""
    return sorted(_the_packages_entered_in(the_map) - set(packages))


def _the_packages_entered_in(the_map: str) -> set[str]:
    """Every package's directory the map's entries are about."""
    return {package
            for about in A_MAP_ENTRY.findall(the_map)
            for package in A_MAP_ENTRY_S_PACKAGE.findall(about)}


def _every_package_has_an_entry() -> None:
    """Refuses a package the workspace map has no entry for, and an entry whose
    package is gone."""
    packages = {
        f"{home}/{directory.name}"
        for home in THE_PACKAGES_HOMES
        for directory in (REPOSITORY / home).iterdir()
        if (directory / "pyproject.toml").exists()
    }
    the_map = THE_MAP.read_text(encoding="utf-8")
    named = THE_MAP.relative_to(REPOSITORY).as_posix()
    without_an_entry = the_packages_without_an_entry(packages, the_map)
    without_a_package = the_entries_without_a_package(packages, the_map)

    if without_an_entry:
        print(
            f"these packages have no entry in {named}:\n"
            + "\n".join(f"  {package}" for package in without_an_entry)
            + "\nSay what each is for, what it holds and what it depends on, in a bullet "
              "beginning with its directory.",
            file=sys.stderr
        )

    if without_a_package:
        print(
            f"{named} has an entry for these, and there is no such package:\n"
            + "\n".join(f"  {package}" for package in without_a_package),
            file=sys.stderr
        )

    if without_an_entry or without_a_package:
        sys.exit(1)


def the_suites_reaching_past(contract: Mapping[str, Any],
                             suites: Mapping[str, str]) -> list[tuple[str, int, str]]:
    """Every place a suite imports what a `forbidden` contract forbids it, as
    the suite, the line and the forbidden module.

    `contract` is the contract as `pyproject.toml` declares it, and `suites` each
    suite file's source keyed by its dotted name (`orchestrator_test.walk.test_gating`).
    A suite is held to its own module's allowance, as the rule of the doors holds
    it: `orchestrator_test` to `orchestrator`'s, `apps_test.worker` to
    `apps.worker`'s, since a test of a module does what that module may. A suite
    of no module - the root `tests/`, `scripts/` - has no allowance at all. An
    allowance is an `ignore_imports` line naming the forbidden module, its
    importer read as import-linter reads it: a name is that module alone, `*`
    any one name and `**` any one or more.

    Importing is what import-linter counts as one: `import m`, `from m import x`
    and `from <package of m> import <m's own name>`, of the forbidden module or
    anything beneath it, deferred imports included. A relative spelling is
    resolved against the suite's own name, which is how one is read in the
    source tree too.

    Empty where every suite keeps to the contract.
    """
    forbidden = [str(module) for module in contract.get("forbidden_modules", [])]
    allowed: dict[str, list[re.Pattern[str]]] = {module: [] for module in forbidden}

    for allowance in contract.get("ignore_imports", []):
        importer, _, imported = str(allowance).partition("->")

        if imported.strip() in allowed:
            allowed[imported.strip()].append(_the_importers_matched_by(importer.strip()))

    return sorted({
        (suite, lineno, module)
        for suite, source in suites.items()
        for lineno, named in _the_modules_named_in(source, suite)
        for module in forbidden
        if _is_within(named, [module])
        and not any(importers.fullmatch(_the_module_tested_by(suite))
                    for importers in allowed[module])
    })


def _the_importers_matched_by(importer: str) -> re.Pattern[str]:
    """An `ignore_imports` importer as import-linter matches it: a name is that
    module alone, `*` stands for any one name and `**` for any one or more."""
    one = r"[^.]+"

    return re.compile(r"\.".join(
        rf"{one}(?:\.{one})*" if part == "**" else one if part == "*" else re.escape(part)
        for part in importer.split(".")
    ))


def _the_modules_named_in(source: str, importer: str) -> list[tuple[int, str]]:
    """Every module this source imports, as the line and the dotted name.

    `from p import x` names both `p` and `p.x`, since `x` may be a module of `p`
    - the spelling import-linter reads as importing it. `importer` is the
    source's dotted name, against which a relative import is resolved.
    """
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return []  # not this guard's complaint; ruff and mypy both say so first

    named: list[tuple[int, str]] = []

    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            imported = _the_module_imported_by(node, importer)
            named.append((node.lineno, imported))
            named.extend((node.lineno, f"{imported}.{alias.name}") for alias in node.names)
        elif isinstance(node, ast.Import):
            named.extend((node.lineno, alias.name) for alias in node.names)

    return named


def _the_module_tested_by(suite: str) -> str:
    """The module a suite file stands beside: `apps_test.worker.test_assembling`
    for `apps.worker.test_assembling`, and a file of no module's suite as itself."""
    package, dot, rest = suite.partition(".")

    return f"{package.removesuffix(SUITE_SUFFIX)}{dot}{rest}"


def _the_suites_keep_to_the_autonomy_contract() -> None:
    """Refuses a suite that imports the autonomy policy its module may not.

    The contract's other half, applied where it cannot see: import-linter
    analyzes `root_packages`, and neither a test package nor a double is in it -
    so without this a suite of the web app, or a double, could import
    `mitigation.autonomy` with every contract green. The files are those held to
    the packages' doors.
    """
    paths = {the_module_named_by(path.relative_to(REPOSITORY)): path
             for path in _every_suite_file()}
    reached = the_suites_reaching_past(
        _the_autonomy_contract(),
        {suite: path.read_text(encoding="utf-8") for suite, path in paths.items()}
    )

    if reached:
        print(
            "these suites import the autonomy policy, which their module may not:\n"
            + "\n".join(
                f"  {paths[suite].relative_to(REPOSITORY).as_posix()}:{lineno} -> {module}"
                for suite, lineno, module in reached
            )
            + f"\nWho may is the contract's [{AUTONOMY_CONTRACT}] allowances.",
            file=sys.stderr
        )
        sys.exit(1)


def _the_commits_in(path: Path) -> list[int]:
    """The line of every `.commit(` call in this file."""
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"))
    except SyntaxError:
        return []  # not this guard's complaint; ruff and mypy both say so first

    return [
        node.lineno
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "commit"
    ]


def _no_repository_commits() -> None:
    """Refuses a repository function that commits.

    A transaction belongs to whoever opened it (`postgres.unit_of_work`). A
    repository that commits ends its caller's unit part-way through, so a
    failure after it undoes only the half that came later - and inside a
    transaction block the commit is refused outright, so the function can
    never be part of a larger operation at all.
    """
    commits = [
        (path, lineno)
        for path in sorted(MODULES.glob("*/src/**/repository/**/*.py"))
        for lineno in _the_commits_in(path)
    ]

    if commits:
        print(
            "these repository functions commit, which is their caller's to do:\n"
            + "\n".join(
                f"  {path.relative_to(REPOSITORY).as_posix()}:{lineno}"
                for path, lineno in commits
            ),
            file=sys.stderr
        )
        sys.exit(1)


def the_admissions_made_outside_the_walk(sources: Mapping[str, str]) -> list[tuple[str, int]]:
    """Every place a module outside the walk, the worker's root and the policy
    reaches `admit`, as the module and the line.

    `sources` is each module's source, keyed by its dotted name - which is what
    says whose it is. Reaching is any spelling that gets `admit` called: importing
    it from the policy under any name, importing everything from it, or naming it
    as an attribute of the policy however the policy was bound - `import
    mitigation.autonomy`, `import mitigation.autonomy as x`, `from mitigation
    import autonomy`. A
    private name of the policy counts too, since the key is how an admission is
    built without `admit`. Every import is walked, deferred ones included, as
    the rule of the packages' doors walks them.

    Empty where only the walk admits, which is the whole of what passing means.
    """
    return sorted(
        (module, lineno)
        for module, source in sources.items()
        if not _is_within(module, WHO_MAY_ADMIT)
        for lineno in _the_admissions_in(source, module)
    )


def _is_within(module: str, packages: Iterable[str]) -> bool:
    """Whether `module` is one of `packages` or anything beneath one."""
    return any(module == package or module.startswith(f"{package}.") for package in packages)


def _makes_an_admission(name: str) -> bool:
    """Whether naming `name` of the policy reaches what makes an admission."""
    return name in (ADMIT, "*") or name.startswith("_")


def _the_dotted_name_of(node: ast.expr) -> str | None:
    """`a.b.c` for the expression `a.b.c`, and `None` for anything that is not a
    plain chain of names."""
    if isinstance(node, ast.Name):
        return node.id

    if isinstance(node, ast.Attribute):
        within = _the_dotted_name_of(node.value)

        return f"{within}.{node.attr}" if within is not None else None

    return None


def _the_admissions_in(source: str, importer: str) -> list[int]:
    """The line of every place this source reaches `admit`.

    `importer` is the source's dotted name, against which a relative import is
    resolved: the policy lives inside the one package this rule exists to stop,
    so `from .autonomy import admit` reaches it as surely as the absolute
    spelling does."""
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return []  # not this guard's complaint; ruff and mypy both say so first

    package, _, policy = AUTONOMY.rpartition(".")
    # The names the policy module itself is bound to here.
    bound: set[str] = set()
    lines: list[int] = []

    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            imported = _the_module_imported_by(node, importer)

            if imported == AUTONOMY:
                lines.extend(node.lineno for alias in node.names
                             if _makes_an_admission(alias.name))
            elif imported == package:
                bound.update(alias.asname or alias.name for alias in node.names
                             if alias.name == policy)
        elif isinstance(node, ast.Import):
            for alias in node.names:
                if alias.asname is not None:
                    # `import mitigation.autonomy as x` binds the policy to
                    # `x`, and `import mitigation as x` its package; `import
                    # mitigation.kinds as x` binds neither.
                    if alias.name == AUTONOMY:
                        bound.add(alias.asname)
                    elif alias.name == package:
                        bound.add(f"{alias.asname}.{policy}")
                elif alias.name == package or alias.name.startswith(f"{package}."):
                    # Any `import mitigation...` without `as` binds `mitigation`
                    # itself, so the policy is reachable through it - `import
                    # mitigation.kinds` included, once anything has loaded it.
                    bound.add(AUTONOMY)

    lines.extend(
        node.lineno
        for node in ast.walk(tree)
        if isinstance(node, ast.Attribute)
        and _makes_an_admission(node.attr)
        and _the_dotted_name_of(node.value) in bound
    )

    return sorted(lines)


def the_write_sides_named_outside_the_write_tier(
    sources: Mapping[str, str]
) -> list[tuple[str, int]]:
    """Every place a module other than an adapter and the write tier's root
    reaches that adapter's write side, as the module and the line.

    `sources` is each module's source, keyed by its dotted name. Reaching is any
    spelling that gets the name used: importing it from the adapter or a module
    of it, under any name; importing everything from one; or naming it as an
    attribute of the adapter's module however that was bound. Every import is
    walked, deferred ones included, as `admit`'s rule walks them.

    Empty where only the write tier names a write side.
    """
    return sorted(
        (module, lineno)
        for module, source in sources.items()
        for home, write_side in THE_WRITE_SIDES.items()
        if not _is_within(module, WHO_MAY_WRITE | {home})
        for lineno in _the_names_reached_in(source, module, home, write_side)
    )


def _the_names_reached_in(source: str, importer: str, home: str,
                          names: frozenset[str]) -> list[int]:
    """The line of every place this source reaches one of `names` of `home`,
    or of a module beneath it.

    `importer` is the source's dotted name, against which a relative import is
    resolved: a sibling of the adapter in its own package reaches the write side
    with `from .github import GitHub` as surely as with the absolute spelling."""
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return []  # not this guard's complaint; ruff and mypy both say so first

    # The names `home`, or a module beneath it, is bound to here - and its
    # package, which an `import` of any of the package's modules binds by name.
    bound: set[str] = set()
    package = home.split(".")[0]
    lines: list[int] = []

    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            imported = _the_module_imported_by(node, importer)

            if _is_within(imported, [home]):
                for alias in node.names:
                    if alias.name in names or alias.name == "*":
                        lines.append(node.lineno)
                    else:
                        # `from code_host.github import hosting`: a module of
                        # the adapter, or a name no write side is reached through.
                        bound.add(alias.asname or alias.name)
            else:
                bound.update(alias.asname or alias.name for alias in node.names
                             if _is_within(f"{imported}.{alias.name}", [home]))
        elif isinstance(node, ast.Import):
            for alias in node.names:
                if alias.asname is not None:
                    if _is_within(alias.name, [home]):
                        bound.add(alias.asname)
                    elif _is_within(home, [alias.name]):
                        # `import deployment_platform as x` binds the package:
                        # the adapter is `x.argocd`.
                        bound.add(alias.asname + home[len(alias.name):])
                elif alias.name.split(".")[0] == package:
                    # Any `import deployment_platform...` without `as` binds the
                    # package itself, and the adapter is reachable through it.
                    bound.add(home)

    lines.extend(
        node.lineno
        for node in ast.walk(tree)
        if isinstance(node, ast.Attribute)
        and node.attr in names
        and (within := _the_dotted_name_of(node.value)) is not None
        and _is_within(within, bound)
    )

    return sorted(lines)


def _the_shipped_modules() -> dict[str, Path]:
    """Every module that ships, by its dotted name: the source trees under
    `modules/`, and not their suites - a suite builds admissions to hand the
    code it tests, and ships nothing."""
    return {
        ".".join(path.relative_to(MODULES / path.relative_to(MODULES).parts[0] / "src")
                 .with_suffix("").parts): path
        for path in sorted(MODULES.glob("*/src/**/*.py"))
    }


def _only_the_walk_admits() -> None:
    """Refuses a module outside the walk, the worker's root and the policy that
    can make an admission."""
    modules = _the_shipped_modules()
    reached = the_admissions_made_outside_the_walk(
        {module: path.read_text(encoding="utf-8") for module, path in modules.items()}
    )

    if reached:
        print(
            "these make an admission outside the walk:\n"
            + "\n".join(
                f"  {modules[module].relative_to(REPOSITORY).as_posix()}:{lineno}"
                for module, lineno in reached
            )
            + f"\nOnly {', '.join(sorted(WHO_MAY_ADMIT))} name `{AUTONOMY}.{ADMIT}`; "
              f"everybody else may name `Admitted` and nothing more of it.",
            file=sys.stderr
        )
        sys.exit(1)


def _only_the_write_tier_writes() -> None:
    """Refuses a module other than an adapter and the write tier's root that
    names the adapter's write side."""
    modules = _the_shipped_modules()
    reached = the_write_sides_named_outside_the_write_tier(
        {module: path.read_text(encoding="utf-8") for module, path in modules.items()}
    )

    if reached:
        print(
            "these name a write side outside the write tier:\n"
            + "\n".join(
                f"  {modules[module].relative_to(REPOSITORY).as_posix()}:{lineno}"
                for module, lineno in reached
            )
            + f"\nOnly each adapter and {', '.join(sorted(WHO_MAY_WRITE))} name "
              f"{', '.join(sorted(name for names in THE_WRITE_SIDES.values() for name in names))}; "
              f"the read tier builds each adapter's read side.",
            file=sys.stderr
        )
        sys.exit(1)


def _the_vendors_in(text: str) -> set[str]:
    """Every vendor `text` names: a spelling of it found as whole words in a
    row among the words `text` is made of."""
    words = [word.lower() for word in WORD.findall(text)]

    return {
        vendor
        for vendor, spellings in VENDORS.items()
        for spelling in spellings
        if _in_a_row(spelling.split(), words)
    }


def _in_a_row(spelling: list[str], words: list[str]) -> bool:
    """Whether `spelling`'s words appear in `words` one after another."""
    return any(words[start:start + len(spelling)] == spelling
               for start in range(len(words) - len(spelling) + 1))


def _the_prose_in(tree: ast.AST) -> set[int]:
    """The string constants that are prose rather than code: a docstring, or
    any string standing alone as a statement - said to a reader, and passed to
    nothing."""
    return {
        id(node.value)
        for node in ast.walk(tree)
        if isinstance(node, ast.Expr)
        and isinstance(node.value, ast.Constant)
        and isinstance(node.value.value, str)
    }


def _the_names_in(node: ast.AST) -> list[str]:
    """What `node` names, where it names anything: a definition, an argument,
    a name or an attribute read or bound, a keyword passed, a module imported
    and what is imported from it."""
    match node:
        case ast.FunctionDef(name=name) | ast.AsyncFunctionDef(name=name) | ast.ClassDef(name=name):
            return [name]
        case ast.Name(id=name) | ast.Attribute(attr=name) | ast.arg(arg=name):
            return [name]
        case ast.keyword(arg=str(name)):
            return [name]
        case ast.alias(name=name, asname=asname):
            return [name] if asname is None else [name, asname]
        case ast.ImportFrom(module=str(module)):
            return [module]

    return []


def _what_names_a_vendor(source: str) -> list[tuple[int, str, str]]:
    """Each line of `source` that names a vendor in code, with the vendor and
    what named it - once per line, vendor and name."""
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return []  # not this guard's complaint; ruff and mypy both say so first

    prose = _the_prose_in(tree)
    named: set[tuple[int, str, str]] = set()

    for node in ast.walk(tree):
        line = getattr(node, "lineno", 0)

        for name in _the_names_in(node):
            named.update((line, vendor, name) for vendor in _the_vendors_in(name))

        if isinstance(node, ast.Constant) and id(node) not in prose:
            # A header or a signature is as often bytes as it is text.
            text = (node.value.decode("utf-8", "replace") if isinstance(node.value, bytes)
                    else node.value if isinstance(node.value, str) else "")
            # Line by line, so a long string - a query, a schema - is reported at
            # the line that names the vendor, quoting that line.
            named.update(
                (line + offset, vendor, said.strip())
                for offset, said in enumerate(text.splitlines() or [text])
                for vendor in _the_vendors_in(said)
            )

    return sorted(named)


def _whose_adapter(module: str) -> set[str]:
    """The vendors a module is the adapter of: those a part of its dotted name
    is named for - `chat_platform.slack_posting`, `vector_store_qdrant.indexing`."""
    return _the_vendors_in(module)


def the_vendors_named_outside_their_adapter(
    sources: Mapping[str, str],
    wiring: Collection[str] = WIRING,
    allowed: Mapping[str, frozenset[str]] = ALLOWED_BESIDE_ITS_OWN
) -> list[tuple[str, int, str, str]]:
    """Every place a shipped module names a vendor it is not the adapter of, as
    the module, the line, the vendor and what named it.

    `sources` is each module's source by its dotted name, which is what says
    whose adapter it is. Named in code - an identifier, an import, a keyword, a
    string a function is handed - and not in prose: a docstring saying what Argo
    CD does is an explanation, and the module it is in still speaks Argus's
    words. `wiring` is the modules that may name any vendor, and `allowed` the
    vendors each other module may name beside its own - the debts `NOT_YET`
    lists, and the vendors an adapter's own vendor's wire names.

    Empty where every vendor is named by its adapter alone.
    """
    return [
        (module, line, vendor, said)
        for module, source in sorted(sources.items())
        if not _is_within(module, wiring)
        for line, vendor, said in _what_names_a_vendor(source)
        if vendor not in _whose_adapter(module) | allowed.get(module, frozenset())
    ]


def the_stale_allowances(sources: Mapping[str, str],
                         wiring: Collection[str] = WIRING,
                         allowed: Mapping[str, frozenset[str]] = ALLOWED_BESIDE_ITS_OWN
                         ) -> list[str]:
    """Every wiring package nothing under which names a vendor, or that is not
    there at all, and every vendor a module is allowed that it no longer names -
    an allowance outliving its reason, which would let that vendor back in
    without anybody deciding it should."""
    return sorted(
        [package for package in wiring
         if not any(_is_within(module, {package}) and _what_names_a_vendor(source)
                    for module, source in sources.items())]
        + [f"{module}: {vendor}" for module, vendors in allowed.items()
           for vendor in sorted(vendors)
           if module not in sources
           or vendor not in {named for _, named, _ in _what_names_a_vendor(sources[module])}]
    )


def _every_vendor_is_named_by_its_adapter_alone() -> None:
    """Refuses a shipped module naming a vendor past its port, and an allowance
    nothing uses any more."""
    modules = _the_shipped_modules()
    sources = {module: path.read_text(encoding="utf-8") for module, path in modules.items()}
    named = the_vendors_named_outside_their_adapter(sources)
    stale = the_stale_allowances(sources)

    if named:
        print(
            "these name a vendor outside its adapter:\n"
            + "\n".join(
                f"  {modules[module].relative_to(REPOSITORY).as_posix()}:{line} -> "
                f"{said!r} names {vendor}"
                for module, line, vendor, said in named
            )
            + "\nSay it in Argus's words, and let the adapter - a module named for the "
              "vendor - be the one place the vendor is named.",
            file=sys.stderr
        )
        sys.exit(1)

    if stale:
        print(
            "these allowances outlive their reason - wiring naming no vendor, a vendor "
            "the module no longer names, or a module that is not there:\n"
            + "\n".join(f"  {module}" for module in stale)
            + "\nTake them out of `WIRING`, `NOT_YET` or `SAID_ON_ITS_VENDOR_S_WIRE` in "
              "scripts/guard_layering.py.",
            file=sys.stderr
        )
        sys.exit(1)


def _the_words_of(text: str) -> tuple[str, ...]:
    """`text` as the words `VENDORS` reads, lower-cased: `deployedAt`,
    `deployed_at` and `"deployed-at"` are each `deployed at`."""
    return tuple(word.lower() for word in WORD.findall(text))


def _the_nodes_of_scope(scope: ast.AST) -> Iterator[ast.AST]:
    """Every node `scope` evaluates itself: its body, not that of a function,
    lambda or class defined in it - which is yielded, as a name it binds, and
    not entered."""
    match scope:
        case ast.FunctionDef(body=body) | ast.AsyncFunctionDef(body=body) | ast.ClassDef(
                body=body) | ast.Module(body=body):
            pending: list[ast.AST] = list(body)
        case ast.Lambda(body=body):
            pending = [body]
        case _:
            pending = []

    while pending:
        node = pending.pop()
        yield node

        if not isinstance(node, SCOPES):
            pending.extend(ast.iter_child_nodes(node))


def _is_a_logger_made(value: ast.expr | None) -> bool:
    """Whether `value` is `logging.getLogger(...)`."""
    return isinstance(value, ast.Call) and _the_dotted_name_of(value.func) in GET_LOGGER


def _the_names_stored_in(target: ast.expr) -> set[str]:
    """Every name an assignment's target binds: itself, or those it unpacks to."""
    return {node.id for node in ast.walk(target) if isinstance(node, ast.Name)}


def _the_loggers_of_scope(scope: ast.AST, inherited: frozenset[str]) -> frozenset[str]:
    """The names that are loggers inside `scope`: one its own parameter declares
    a `Logger` or its own binding makes `logging.getLogger(...)`, and one it
    inherits from an enclosing scope - the module's among them - and does not
    bind to anything else. A name bound both ways is no logger: which binding
    holds at a call is not read."""
    made: set[str] = set()
    otherwise: set[str] = set()

    if isinstance(scope, ast.FunctionDef | ast.AsyncFunctionDef | ast.Lambda):
        arguments = scope.args
        for argument in [*arguments.posonlyargs, *arguments.args, *arguments.kwonlyargs,
                         *([arguments.vararg] if arguments.vararg else []),
                         *([arguments.kwarg] if arguments.kwarg else [])]:
            is_a_logger = (argument.annotation is not None
                           and _the_dotted_name_of(argument.annotation) in LOGGER)
            (made if is_a_logger else otherwise).add(argument.arg)

    for node in _the_nodes_of_scope(scope):
        match node:
            case ast.Assign(targets=targets, value=value):
                for target in targets:
                    (made if _is_a_logger_made(value) and isinstance(target, ast.Name)
                     else otherwise).update(_the_names_stored_in(target))
            case ast.AnnAssign(target=target, value=ast.expr() as value):
                (made if _is_a_logger_made(value) and isinstance(target, ast.Name)
                 else otherwise).update(_the_names_stored_in(target))
            case ast.AugAssign(target=target) | ast.NamedExpr(target=target) | ast.For(
                    target=target) | ast.AsyncFor(target=target) | ast.comprehension(
                    target=target) | ast.withitem(optional_vars=ast.expr() as target):
                otherwise.update(_the_names_stored_in(target))
            case ast.FunctionDef(name=name) | ast.AsyncFunctionDef(name=name) | ast.ClassDef(
                    name=name) | ast.ExceptHandler(name=str(name)) | ast.MatchAs(
                    name=str(name)) | ast.MatchStar(name=str(name)):
                otherwise.add(name)
            case ast.alias(name=imported, asname=asname):
                otherwise.add(asname or imported.partition(".")[0])

    return frozenset((inherited | made) - otherwise)


def _the_logged_in(tree: ast.Module) -> set[int]:
    """What a call on a logger says to the process's own log alone: its
    message, the first argument, and the keys of its `extra`. Its other
    arguments and the values of `extra` are code, which may read the vendor's
    answer as they are handed over. A name is a logger where Python binds it to
    one: scope by scope, a class's names unseen by the functions inside it."""
    logged: set[int] = set()
    pending: list[tuple[ast.AST, frozenset[str]]] = [(tree, frozenset())]

    while pending:
        scope, inherited = pending.pop()
        loggers = _the_loggers_of_scope(scope, inherited)
        # What a function inside a class inherits skips the class's own names.
        passed_on = inherited if isinstance(scope, ast.ClassDef) else loggers

        for node in _the_nodes_of_scope(scope):
            if isinstance(node, SCOPES) and node is not scope:
                pending.append((node, passed_on))
            elif (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                    and isinstance(node.func.value, ast.Name)
                    and node.func.value.id in loggers):
                logged.update(id(message) for message in node.args[:1])
                logged.update(
                    id(key)
                    for keyword in node.keywords
                    if keyword.arg == EXTRA and isinstance(keyword.value, ast.Dict)
                    for key in keyword.value.keys
                    if key is not None
                )

    return logged


def _the_strings_in(tree: ast.Module) -> Iterator[tuple[ast.expr, str]]:
    """Every string `tree` holds, with its text: a constant, and an f-string as
    one string - its literal parts joined, a space where each value stood -
    never part by part, since it is handed to code whole. A format spec is no
    string of its own."""
    f_strings = [node for node in ast.walk(tree) if isinstance(node, ast.JoinedStr)]
    specs = {id(value.format_spec)
             for node in f_strings for value in node.values
             if isinstance(value, ast.FormattedValue) and value.format_spec is not None}
    parts = {id(value) for node in f_strings for value in node.values}

    for f_string in f_strings:
        if id(f_string) not in specs:
            yield f_string, "".join(
                value.value if isinstance(value, ast.Constant) and isinstance(value.value, str)
                else " "
                for value in f_string.values
            )

    for node in ast.walk(tree):
        if (isinstance(node, ast.Constant) and isinstance(node.value, str)
                and id(node) not in parts):
            yield node, node.value


def _what_goes_on_the_wire(source: str, own: Collection[str] = frozenset()
                           ) -> set[tuple[str, ...]]:
    """Every string `source` hands to code, as its words - prose left out, since
    a docstring explaining the vendor's keys puts none of them on its wire, and
    so are what it says only to its log, and the words `own` lists as Argus's."""
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return set()  # not this guard's complaint; ruff and mypy both say so first

    left_out = _the_prose_in(tree) | _the_logged_in(tree)
    argus_s = {_the_words_of(word) for word in own}

    return {
        words
        for node, text in _the_strings_in(tree)
        if id(node) not in left_out
        and (words := _the_words_of(text))
        and words not in argus_s
    }


def _the_literal_strings_in(annotation: ast.expr) -> list[str]:
    """The strings each `Literal` in `annotation` names, through `X | None`,
    `Optional` and the type an `Annotated` carries."""
    return [
        element.value
        for node in _the_types_in(annotation)
        if isinstance(node, ast.Subscript) and _the_name_referred_to(node.value) == LITERAL
        for element in (node.slice.elts if isinstance(node.slice, ast.Tuple) else [node.slice])
        if isinstance(element, ast.Constant) and isinstance(element.value, str)
    ]


def _the_names_a_class_declares(declared: ast.ClassDef) -> list[str]:
    """What a class declares at its top: each field's name and the strings of a
    `Literal` it is typed as, and for an enum each member's name and its value
    where the value is a string."""
    is_an_enum = any(
        (base.id if isinstance(base, ast.Name) else base.attr
         if isinstance(base, ast.Attribute) else None) in ENUM_BASES
        for base in declared.bases
    )
    names: list[str] = []

    for statement in declared.body:
        match statement:
            case ast.AnnAssign(target=ast.Name(id=name), annotation=annotation):
                names.extend([name, *_the_literal_strings_in(annotation)])
            case ast.Assign(targets=[ast.Name(id=name)], value=value) if is_an_enum:
                names.append(name)

                if isinstance(value, ast.Constant) and isinstance(value.value, str):
                    names.append(value.value)

    return names


def _the_types_declared_in(tree: ast.Module) -> dict[str, tuple[int, list[str]]]:
    """Each type a module declares at its top, by its name, with its line and its
    names: a class's, and a type alias's - `type X = ...`, `X: TypeAlias = ...`
    or `X = Literal[...]` - which are the strings of the `Literal` it stands for."""
    declared: dict[str, tuple[int, list[str]]] = {}

    for statement in tree.body:
        match statement:
            case ast.ClassDef(name=name, lineno=line):
                declared[name] = (line, _the_names_a_class_declares(statement))
            case ast.TypeAlias(name=ast.Name(id=name), value=value, lineno=line):
                declared[name] = (line, _the_literal_strings_in(value))
            case ast.AnnAssign(target=ast.Name(id=name), annotation=annotation,
                               value=ast.expr() as value, lineno=line) if (
                    _the_name_referred_to(annotation) == TYPE_ALIAS):
                declared[name] = (line, _the_literal_strings_in(value))
            case ast.Assign(targets=[ast.Name(id=name)], value=ast.Subscript() as value,
                            lineno=line) if _the_name_referred_to(value.value) == LITERAL:
                declared[name] = (line, _the_literal_strings_in(value))

    return declared


def _the_module_at(name: str, trees: Mapping[str, ast.Module]) -> str | None:
    """The module `name` imports, as `trees` holds it: itself, or its package's
    `__init__` - or `None` where it is no module of the workspace."""
    return next((module for module in (name, f"{name}.{INIT}") if module in trees), None)


def _the_module_imported_by(node: ast.ImportFrom, importer: str) -> str:
    """The dotted name `node` imports from, its dots resolved against `importer`."""
    if not node.level:
        return node.module or ""

    package = (importer.removesuffix(f".{INIT}") if importer.endswith(f".{INIT}")
               else importer.rpartition(".")[0]).split(".")
    base = package[:len(package) - node.level + 1]

    return ".".join([*base, *([node.module] if node.module else [])])


def _where_declared(name: str, offered_by: str, trees: Mapping[str, ast.Module],
                    seen: frozenset[str] = frozenset()) -> str | None:
    """The module that declares the type `name`, starting from the module
    offering it - itself, or the module it imported `name` from, followed to
    where it is declared - or `None` where `name` is no type of the workspace."""
    if offered_by in seen:
        return None

    tree = trees[offered_by]

    if name in _the_types_declared_in(tree):
        return offered_by

    for node in tree.body:
        if isinstance(node, ast.ImportFrom):
            for alias in node.names:
                if (alias.asname or alias.name) == name:
                    source = _the_module_at(_the_module_imported_by(node, offered_by), trees)

                    return (None if source is None
                            else _where_declared(alias.name, source, trees, seen | {offered_by}))

    return None


def _the_held_types(trees: Mapping[str, ast.Module]) -> dict[tuple[str, str], set[tuple[str, str]]]:
    """Each type held to a vendor's shape, by the module declaring it and its
    name, with each package and vendor whose wire there it is held to.

    A port's every type, to each vendor with an adapter in the port's package.
    And every type an adapter imports by name that a module of the workspace
    declares and no adapter does - followed through whatever re-exports it, a
    front door or a sibling adapter's module - to that adapter's vendors in the
    adapter's own package: what it builds or reads its vendor's answers into is
    what crosses out of it."""
    held: dict[tuple[str, str], set[tuple[str, str]]] = {}

    for port in _the_ports_in(trees):
        package = port.rpartition(".")[0]
        vendors = {vendor for module in trees if _is_within(module, {package}) and module != port
                   for vendor in _whose_adapter(module)}

        for type_name in _the_types_declared_in(trees[port]):
            held.setdefault((port, type_name), set()).update(
                (package, vendor) for vendor in vendors)

    for adapter, tree in trees.items():
        vendors = _whose_adapter(adapter)
        package = adapter.partition(".")[0]

        for node in ast.walk(tree) if vendors else ():
            if not isinstance(node, ast.ImportFrom):
                continue

            source = _the_module_at(_the_module_imported_by(node, adapter), trees)

            if source is None:
                continue

            for alias in node.names:
                declared_in = _where_declared(alias.name, source, trees)

                if declared_in is not None and not _whose_adapter(declared_in):
                    held.setdefault((declared_in, alias.name), set()).update(
                        (package, vendor) for vendor in vendors)

    return held


def _argus_s_words_in(module: str, own: Mapping[str, tuple[frozenset[str], str]]
                      ) -> set[str]:
    """The words `own` lists as Argus's in `module`: its own entry's, and that
    of any package of the adapter's it sits in."""
    return {word for listed, (words, _) in own.items() if _is_within(module, {listed})
            for word in words}


def _the_names_matched(
    sources: Mapping[str, str],
    own: Mapping[str, tuple[frozenset[str], str]] = ARGUS_S_OWN_ON_THE_WIRE
) -> list[tuple[str, int, str, str, dict[tuple[str, ...], str]]]:
    """Each held type in a vendor's shape, as the module declaring it, its line,
    its name, the vendor, and the names of it that vendor's wire says - by their
    words, each as the type first spells it: two or more of them is the shape."""
    trees: dict[str, ast.Module] = {}

    for module, source in sources.items():
        try:
            trees[module] = ast.parse(source)
        except SyntaxError:
            continue  # not this guard's complaint; ruff and mypy both say so first

    wires = {
        module: (vendors, _what_goes_on_the_wire(source, _argus_s_words_in(module, own)))
        for module, source in sources.items()
        if (vendors := _whose_adapter(module))
    }

    shaped = []

    for (declared_in, type_name), held_to in sorted(_the_held_types(trees).items()):
        line, names = _the_types_declared_in(trees[declared_in])[type_name]

        for package, vendor in sorted(held_to):
            wire = {words for module, (vendors, said) in wires.items()
                    if vendor in vendors and _is_within(module, {package}) for words in said}
            matched: dict[tuple[str, ...], str] = {}

            for name in names:
                if (words := _the_words_of(name)) in wire:
                    matched.setdefault(words, name)

            if len(matched) >= A_SHAPE:
                shaped.append((declared_in, line, type_name, vendor, matched))

    return shaped


def _the_ports_in(sources: Mapping[str, Any]) -> list[str]:
    """Every port among `sources`, by its dotted name."""
    return sorted(module for module in sources if module.rpartition(".")[2] == PORT)


def the_port_types_shaped_like_their_vendor(
    sources: Mapping[str, str],
    justified: Mapping[str, Mapping[str, tuple[frozenset[str], str]]] = SHAPED_LIKE_ITS_VENDOR,
    own: Mapping[str, tuple[frozenset[str], str]] = ARGUS_S_OWN_ON_THE_WIRE
) -> list[tuple[str, int, str, str, list[str]]]:
    """Every type held to its vendor's shape and in it, as the module declaring
    it, the line, the type, the vendor and the names of it that matched that
    `justified` does not cover.

    Held are a port's types - a port is a module named `port`, and its adapters
    the modules of its package named for a vendor - and every type an adapter
    imports by name that no adapter declares. A type is
    in a vendor's shape where two or more of its names - a field, the strings of
    a `Literal` it is typed as, an enum member's name or value, or the strings
    of the `Literal` an alias stands for - are a string an adapter of that
    vendor in its package hands to code: the vendor's keys and values, which is
    how its API arrives in a port carrying no vendor's name at all. What an
    adapter says only to its log is not handed to its vendor, nor are the words
    `own` lists as Argus's. One name in common is shared vocabulary, and passes.

    The wire is the strings an adapter says, so a vendor spoken through its
    SDK's typed calls - keyword names, attributes of its objects - is seen only
    as far as its strings: `vector_store_qdrant` speaks its wire almost wholly
    as keywords, and a clean report on `core.vector_store` proves little.

    Empty where no type carries its vendor's shape past what is covered.
    """
    reported = []

    for declared_in, line, type_name, vendor, matched in _the_names_matched(sources, own):
        covered = {_the_words_of(name)
                   for name in justified.get(declared_in, {}).get(type_name, (frozenset(), ""))[0]}

        if uncovered := sorted(name for words, name in matched.items() if words not in covered):
            reported.append((declared_in, line, type_name, vendor, uncovered))

    return reported


def the_stale_justifications(
    sources: Mapping[str, str],
    justified: Mapping[str, Mapping[str, tuple[frozenset[str], str]]] = SHAPED_LIKE_ITS_VENDOR,
    own: Mapping[str, tuple[frozenset[str], str]] = ARGUS_S_OWN_ON_THE_WIRE
) -> list[str]:
    """Every name `justified` covers that no longer matches - its type out of its
    vendor's shape, the name gone from it or from the wire, or the type not
    there at all - as `module.Type: name`: a reason outliving what it covers,
    which would let the shape back in with nobody deciding it should."""
    matched: dict[tuple[str, str], set[tuple[str, ...]]] = {}

    for declared_in, _, type_name, _, names in _the_names_matched(sources, own):
        matched.setdefault((declared_in, type_name), set()).update(names)

    return sorted(
        f"{declared_in}.{type_name}: {name}"
        for declared_in, types in justified.items()
        for type_name, (names, _) in types.items()
        for name in names
        if _the_words_of(name) not in matched.get((declared_in, type_name), set())
    )


def the_stale_own_words(
    sources: Mapping[str, str],
    own: Mapping[str, tuple[frozenset[str], str]] = ARGUS_S_OWN_ON_THE_WIRE
) -> list[str]:
    """Every word `own` lists as Argus's that no module of its adapter - the
    module it names, or the modules of the package it names - hands to code any
    more, or whose adapter is not there, as `adapter: word`: an allowance
    outliving its word, which would let the vendor's own back in unseen."""
    said: dict[str, set[tuple[str, ...]]] = {
        listed: {words for module, source in sources.items() if _is_within(module, {listed})
                 for words in _what_goes_on_the_wire(source)}
        for listed in own
    }

    return sorted(
        f"{listed}: {word}"
        for listed, (words, _) in own.items()
        for word in words
        if _the_words_of(word) not in said[listed]
    )


def _no_port_carries_its_vendor_s_shape() -> None:
    """Refuses a type held to its vendor's shape and in it past what a reason
    covers, a reason covering what no longer matches, and a word listed as
    Argus's that its adapter no longer says."""
    modules = _the_shipped_modules()
    sources = {module: path.read_text(encoding="utf-8") for module, path in modules.items()}
    shaped = the_port_types_shaped_like_their_vendor(sources)
    stale = the_stale_justifications(sources)
    stale_own = the_stale_own_words(sources)

    if shaped:
        print(
            "these types are their vendor's shape:\n"
            + "\n".join(
                f"  {modules[module].relative_to(REPOSITORY).as_posix()}:{line} -> "
                f"{type_name} is {vendor}'s: {', '.join(names)}"
                for module, line, type_name, vendor, names in shaped
            )
            + "\nSay it in Argus's words, or list the type with the names and why in "
              "`SHAPED_LIKE_ITS_VENDOR` in scripts/guard_layering.py.",
            file=sys.stderr
        )

    if stale:
        print(
            "these reasons cover names that no longer match, or a type not there:\n"
            + "\n".join(f"  {justification}" for justification in stale)
            + "\nTake them out of `SHAPED_LIKE_ITS_VENDOR` in scripts/guard_layering.py.",
            file=sys.stderr
        )

    if stale_own:
        print(
            "these words listed as Argus's are no longer said by their adapter:\n"
            + "\n".join(f"  {word}" for word in stale_own)
            + "\nTake them out of `ARGUS_S_OWN_ON_THE_WIRE` in scripts/guard_layering.py.",
            file=sys.stderr
        )

    if shaped or stale or stale_own:
        sys.exit(1)


def the_workspace_packages_named_by(requirements: Iterable[str]) -> set[str]:
    """The workspace packages these requirements install, by import name.

    A workspace package is distributed as `argus-<package>`, so the name is the
    distribution's without the prefix and without its extras or version. Third
    parties are left out: a distribution's name is not its import name.
    """
    named: set[str] = set()

    for requirement in requirements:
        distribution = _the_distribution_named_by(requirement)

        if distribution.startswith(WORKSPACE_DISTRIBUTION):
            named.add(distribution.removeprefix(WORKSPACE_DISTRIBUTION))

    return named


def _the_distribution_named_by(requirement: str) -> str:
    """The distribution a requirement installs, without its extras, version or
    marker."""
    return re.split(r"[\[<>=!~;\s]", requirement.strip(), maxsplit=1)[0]


def what_each_process_installs(configuration: Mapping[str, Any]) -> dict[str, set[str]]:
    """The workspace packages each process's root may import, by process: its
    own extra's, the base dependencies every root takes, and the roots' own
    package - read from the roots' `pyproject.toml`, as `configuration`."""
    project = configuration.get("project", {})
    base = the_workspace_packages_named_by(project.get("dependencies", []))

    return {
        process: base | the_workspace_packages_named_by(requirements) | {APPS}
        for process, requirements in project.get("optional-dependencies", {}).items()
    }


def the_extras_each_process_installs(configuration: Mapping[str, Any]
                                     ) -> dict[str, set[tuple[str, str]]]:
    """The extras of workspace packages each process installs, by process, each
    as the package and the extra: its own extra's and the base dependencies' -
    read from the roots' `pyproject.toml`, as `configuration`."""
    project = configuration.get("project", {})
    base = project.get("dependencies", [])

    return {
        process: {(package, extra)
                  for requirement in [*base, *requirements]
                  for package in the_workspace_packages_named_by([requirement])
                  for extra in _the_extras_named_by(requirement)}
        for process, requirements in project.get("optional-dependencies", {}).items()
    }


def _the_extras_named_by(requirement: str) -> set[str]:
    """The extras a requirement asks for, spelled as a module is: a
    distribution's `target-service` and `target_service` are one extra."""
    asked = re.search(r"\[([^\]]*)\]", requirement.partition(";")[0])
    named = asked[1].split(",") if asked else []

    return {_as_a_module(extra) for extra in named if extra.strip()}


def _as_a_module(name: str) -> str:
    """A distribution's or an extra's name, spelled as the module it names is."""
    return name.strip().replace("-", "_")


def the_adapters_run_without_their_extra(
    graph: ImportGraph,
    installed: Mapping[str, set[tuple[str, str]]],
    ports: Mapping[str, Mapping[str, Any]]
) -> list[tuple[str, str, str]]:
    """Every adapter a root's process runs and does not install the client of, as
    the root's module, the module that imports the adapter - itself, or one that
    roots share - and the extra the process should name.

    `ports` is each port package's `pyproject.toml`, and an adapter whose package
    declares no extra for it brings no client. Without this a root would pass
    wherever another process's extra installs the same client, and fail in its own
    image. Empty where every process names the extra of every adapter it runs.
    """
    declared = {package: set(_what_each_extra_installs(configuration))
                for package, configuration in ports.items()}

    return sorted({
        (module, importer, f"{package}[{extra}]")
        for module in _the_roots_in(graph)
        for importer in {module, *_what_importing_runs(module, graph, within=WHERE_ROOTS_SHARE)}
        for imported in graph.find_modules_directly_imported_by(importer)
        for package in [imported.partition(".")[0]]
        for extra in [_the_extra_of(imported, declared.get(package, set()))]
        if extra is not None and (package, extra) not in installed.get(module.split(".")[1], set())
    })


def the_clients_imported_past_their_adapter(
    graph: ImportGraph,
    ports: Mapping[str, Mapping[str, Any]]
) -> list[tuple[str, str]]:
    """Every module of a port's package that imports what an extra installs and
    is not that extra's adapter, as the module and what it imports.

    What the package's own dependencies install too is not one: it is there for
    whoever imports it, and `what_an_extra_does_not_hold_back` says it is named
    twice. Empty where each client is its adapter's alone.
    """
    past = set()

    for package, configuration in ports.items():
        extras = _what_each_extra_installs(configuration)
        held_back = set().union(*extras.values()) - _what_the_base_installs(configuration)

        for module in _the_modules_of_the_package(package, graph):
            its_own = extras.get(_the_extra_of(module, extras) or "", set())
            past |= {(module, client)
                     for client in (_the_packages_imported_by(module, graph) & held_back) - its_own}

    return sorted(past)


def what_an_extra_does_not_hold_back(
    graph: ImportGraph,
    ports: Mapping[str, Mapping[str, Any]]
) -> list[tuple[str, str]]:
    """Everything a port's package names in an adapter's extra to no purpose, as
    the extra and what it names: what the package's own dependencies install
    already, and what the adapter does not import.

    The second is also how a distribution imported under another name than its own
    is said, since no rule here could follow it: it is reported, never passed.
    """
    idle = set()

    for package, configuration in ports.items():
        base = _what_the_base_installs(configuration)
        extras = _what_each_extra_installs(configuration)

        for extra, clients in extras.items():
            imported = {name for module in _the_modules_of_the_package(package, graph)
                        if _the_extra_of(module, extras) == extra
                        for name in _the_packages_imported_by(module, graph)}
            idle |= {(f"{package}[{extra}]", client)
                     for client in clients if client in base or client not in imported}

    return sorted(idle)


def the_clients_installed_with_the_port(
    graph: ImportGraph,
    ports: Mapping[str, Mapping[str, Any]]
) -> list[tuple[str, str]]:
    """Each of a port's package's own dependencies, the kernel aside, that nothing its
    front door reaches inside the package imports, as the package and what it is
    imported as.

    Only an adapter could want it, and whoever installs the port alone would
    install it: a client nobody put in an extra, which no rule over the extras can
    see. A package of the workspace's is one as much as a vendor's is, since it
    installs what it is written in - `http_applying` brings an HTTP client. A
    distribution imported under another name than its own is reported too, never
    passed. Empty where each is what the port is written in.
    """
    # The kernel is left out by name: every package has it, whether its port says a
    # type of it or its adapter alone does, and what it may install is held by a rule
    # of its own.
    return sorted(
        (package, client)
        for package, configuration in ports.items()
        for reached in [{package, *_what_importing_runs(package, graph, within={package})}]
        for client in _what_the_base_installs(configuration) - {KERNEL}
        if not any(client in _the_packages_imported_by(module, graph) for module in reached)
    )


def the_packages_holding_an_adapter_and_no_port(
    sources: Mapping[str, str],
    allowed: Collection[str] = frozenset(WITHOUT_A_PORT),
    spoken: Collection[str] = frozenset(SPOKEN_ONLY_BY_ITS_ADAPTER.values())
) -> list[str]:
    """Every package that holds an adapter, is not named for its vendor and keeps no
    module `port`, `allowed` aside.

    An adapter is what `the_adapters_of_no_listed_vendor` takes for one, and a
    module named for a vendor. The rules over a vendor's client know a port's
    package by that module, so one without it could install anything and nothing
    would say so. A package named for its vendor is the adapter whole, and whoever
    installs it wants the client.
    """
    adapters = (_the_adapters_in(sources) | set(spoken)
                | {module for module in sources if _whose_adapter(module)})

    return sorted({
        package
        for adapter in adapters
        for package in [adapter.partition(".")[0]]
        if package not in allowed and f"{package}.{PORT}" not in sources
        and not (_whose_adapter(package) and _whose_adapter(package) == _whose_adapter(adapter))
    })


def the_stale_packages_without_a_port(
    sources: Mapping[str, str],
    allowed: Collection[str] = frozenset(WITHOUT_A_PORT),
    spoken: Collection[str] = frozenset(SPOKEN_ONLY_BY_ITS_ADAPTER.values())
) -> list[str]:
    """Every package allowed to hold an adapter and no port that is not there, keeps
    a port, holds no adapter or is named for its vendor."""
    return sorted(set(allowed)
                  - set(the_packages_holding_an_adapter_and_no_port(sources, (), spoken)))


def _the_extra_of(module: str, extras: Collection[str]) -> str | None:
    """Which of a package's extras is for the adapter `module` is part of: the one
    the module is named for, as `stripe`'s are `stripe_adapter` and
    `stripe_settings`, or `None` for a module of no adapter."""
    parts = module.split(".")

    return next((extra for extra in sorted(extras, key=len, reverse=True)
                 if len(parts) > 1 and (parts[1] == extra or parts[1].startswith(f"{extra}_"))),
                None)


def _what_each_extra_installs(configuration: Mapping[str, Any]) -> dict[str, set[str]]:
    """What each extra a package declares names, by extra, as it is imported."""
    declared = configuration.get("project", {}).get("optional-dependencies", {})

    return {_as_a_module(extra): _the_names_imported_from(requirements)
            for extra, requirements in declared.items()}


def _what_the_base_installs(configuration: Mapping[str, Any]) -> set[str]:
    """What a package's own dependencies name, as it is imported."""
    return _the_names_imported_from(configuration.get("project", {}).get("dependencies", []))


def _the_names_imported_from(requirements: Iterable[str]) -> set[str]:
    """What each requirement is imported as, taken to be its distribution's own
    name - which holds of every client an adapter here is written in."""
    return {
        _as_a_module(_the_distribution_named_by(requirement).removeprefix(WORKSPACE_DISTRIBUTION))
        for requirement in requirements
    }


def _the_modules_of_the_package(package: str, graph: ImportGraph) -> set[str]:
    """Every module of `package`, its front door with them."""
    return {package, *graph.find_descendants(package)} if package in graph.modules else set()


def the_processes_reaching_past_their_extra(
    graph: ImportGraph,
    installs: Mapping[str, set[str]],
    workspace: Collection[str]
) -> list[tuple[str, str]]:
    """Every workspace package a root imports that its process does not install,
    as the importing module and the package.

    A module's process is the name under `apps` it sits in: `apps.web`, or
    `apps.worker.assembling`. A root whose process has no extra is a process
    nobody can install, and everything it imports is refused. Direct imports
    only: what a package imports in turn is that package's own dependencies'
    to install, and what a root reaches through a place roots share, which is no
    process, is `the_extras_passed_where_roots_share`'s to say. Only
    `workspace`'s packages are held to it - the packages `root_packages` names; a
    third party's distribution name is not its import name. Empty where every
    root imports what its process installs.
    """
    return sorted(
        (module, package)
        for module in _the_roots_in(graph)
        for package in _the_packages_imported_by(module, graph)
        if package in workspace and package not in _installed_by_the_process_of(module, installs)
    )


def the_extras_passed_where_roots_share(
    graph: ImportGraph,
    installs: Mapping[str, set[str]],
    workspace: Collection[str]
) -> list[tuple[str, str, str]]:
    """Every workspace package a root's process runs through what roots share -
    `apps.adapters` or `apps.starting` - and does not install, as the root's module,
    the module there that imports the package, and the package.

    A module there has no extra to be held to, so each process that reaches it
    is: through as many of them as it takes, and through the `__init__` of every
    package they sit in, which importing one runs. Without this a root would pass
    here and fail in its own image, on an import its extra does not name. Only
    `workspace`'s packages, as for what a root imports itself. Empty where every
    process installs what it reaches there.
    """
    return sorted(
        (module, shared, package)
        for module in _the_roots_in(graph)
        for shared in _what_importing_runs(module, graph, within=WHERE_ROOTS_SHARE)
        for package in _the_packages_imported_by(shared, graph)
        if package in workspace and package not in _installed_by_the_process_of(module, installs)
    )


def _the_roots_in(graph: ImportGraph) -> set[str]:
    """Every module of a process's root: those beneath `apps`, but for what roots
    share, which is no process."""
    beneath = graph.find_descendants(APPS) if APPS in graph.modules else set()

    return {module for module in beneath
            if not _is_within(module, WHERE_ROOTS_SHARE)}


def _the_packages_imported_by(module: str, graph: ImportGraph) -> set[str]:
    """The top-level package of everything `module` imports itself."""
    return {imported.partition(".")[0]
            for imported in graph.find_modules_directly_imported_by(module)}


def _installed_by_the_process_of(module: str, installs: Mapping[str, set[str]]) -> set[str]:
    """What the process a root's module is of installs, and the roots' own package
    alone for one that has no extra."""
    return installs.get(module.split(".")[1], {APPS})


def _what_importing_runs(module: str, graph: ImportGraph, *,
                         within: Collection[str]) -> set[str]:
    """Every module of the packages `within` that importing `module` runs, however
    many of them away, and each package one sits in, which runs before it. What is
    reached only through a module outside them is not followed."""
    ran: set[str] = set()
    waiting = [module]

    while waiting:
        for imported in graph.find_modules_directly_imported_by(waiting.pop()):
            parts = imported.split(".")
            ran_by_it = {".".join(parts[:depth]) for depth in range(1, len(parts) + 1)}
            new = {each for each in ran_by_it
                   if _is_within(each, within)} - ran
            ran |= new
            waiting.extend(new)

    return ran


def the_ports_answered_by_several_vendors(
    graph: ImportGraph, allowed: Collection[str] = frozenset(ANSWERED_BY_SEVERAL)
) -> list[tuple[str, str, str]]:
    """Every adapter chosen for a port that more than one vendor answers, as the
    port, the vendor and the module of `apps` that chooses it, `allowed` aside.

    A port is an adapter's package less its vendor's name: `vector_store` for
    `vector_store_qdrant`, which a second store's package would be too, and
    `code_host` for `code_host.github`. Chosen is imported directly, by a root or
    in `apps.adapters`. Two vendors for one port are a swap made in one place and
    missed in another - a tier reading one platform while the other changes the
    other.

    A vendor is one `VENDORS` lists, which `the_adapters_of_no_listed_vendor` holds
    every adapter to that has settings or an SDK of its own. One with neither it
    cannot see: `alert_source.grafana` alone, whose port several vendors may answer
    in any case. A third party named for a vendor is no adapter. Empty where each
    port has one vendor.
    """
    chosen = _the_adapters_chosen(graph)
    vendors_of: dict[str, set[str]] = {}

    for port, vendor, _ in chosen:
        vendors_of.setdefault(port, set()).add(vendor)

    return sorted((port, vendor, module) for port, vendor, module in chosen
                  if len(vendors_of[port]) > 1 and port not in allowed)


def the_stale_ports_of_several_vendors(
    graph: ImportGraph, allowed: Collection[str] = frozenset(ANSWERED_BY_SEVERAL)
) -> list[str]:
    """Every port several vendors may answer that no root chooses an adapter of:
    renamed or gone, with an allowance left for whatever takes its name next. One
    vendor is no reason to call it stale, since the allowance is there so that a
    second may come."""
    return sorted(set(allowed) - {port for port, _, _ in _the_adapters_chosen(graph)})


def _the_adapters_chosen(graph: ImportGraph) -> set[tuple[str, str, str]]:
    """Every adapter a module of `apps` imports, as its port, its vendor and that
    module."""
    choosing = graph.find_descendants(APPS) if APPS in graph.modules else set()

    return {
        (_the_port_of(adapter, vendor), vendor, module)
        for module in choosing
        for adapter in graph.find_modules_directly_imported_by(module)
        if not graph.is_module_squashed(adapter) and not _is_within(adapter, {APPS})
        for vendor in _whose_adapter(adapter)
    }


def _the_port_of(adapter: str, vendor: str) -> str:
    """The package an adapter is in, less its vendor's name where that is part of
    the package's own."""
    package = adapter.partition(".")[0]
    port = f"_{package}_"

    for spelling in VENDORS[vendor]:
        port = port.replace(f"_{spelling.replace(' ', '_')}_", "_")

    return port.strip("_") or package


def the_adapters_of_no_listed_vendor(
    sources: Mapping[str, str],
    allowed: Collection[str] = frozenset(OF_NO_VENDOR),
    spoken: Collection[str] = frozenset(SPOKEN_ONLY_BY_ITS_ADAPTER.values())
) -> list[str]:
    """Every adapter named for no vendor `VENDORS` lists, by module, `allowed` and
    what is beneath it aside.

    An adapter is a module that declares settings on `AdapterSettings` - directly,
    or on another such class - or one of `spoken`, the only packages that may import
    a vendor's SDK. The rules over vendors know the listed ones alone, so an adapter
    for another could be named anywhere, or answer a port beside the vendor it was
    to replace, and nothing would say so. Empty where each is named for one.
    """
    return sorted(adapter for adapter in _the_adapters_in(sources) | set(spoken)
                  if not _whose_adapter(adapter) and not _is_within(adapter, allowed))


def the_stale_adapters_of_no_vendor(
    sources: Mapping[str, str],
    allowed: Collection[str] = frozenset(OF_NO_VENDOR),
    spoken: Collection[str] = frozenset(SPOKEN_ONLY_BY_ITS_ADAPTER.values())
) -> list[str]:
    """Every module allowed to be an adapter of no vendor that is not there, is no
    adapter, or is named for a vendor after all."""
    unnamed = the_adapters_of_no_listed_vendor(sources, (), spoken)

    return sorted(each for each in allowed
                  if not any(_is_within(adapter, {each}) for adapter in unnamed))


def _the_adapters_in(sources: Mapping[str, str]) -> set[str]:
    """Every module that declares a class on `AdapterSettings`, directly or on
    another such class, however its base is named."""
    trees = _the_trees_of(sources)
    bases = {AN_ADAPTER_S_SETTINGS} | _the_classes_built_on(trees.values(), AN_ADAPTER_S_SETTINGS)
    declaring: set[str] = set()

    for module, tree in trees.items():
        imported_as = _the_names_imported_as(tree)

        if any(imported_as.get(name, name) in bases
               for node in ast.walk(tree) if isinstance(node, ast.ClassDef)
               for base in node.bases
               if (name := _the_name_referred_to(base)) is not None):
            declaring.add(module.removesuffix(f".{INIT}"))

    return declaring


def the_vendors_named_by_a_root(
    sources: Mapping[str, str], allowed: Mapping[str, frozenset[str]] = VENDORS_OF_ONE_ROOT
) -> list[tuple[str, int, str, str]]:
    """Every place a process's root names a vendor, as
    `the_vendors_named_outside_their_adapter` says it, but for the vendors
    `allowed` leaves to the module as its alone to build.

    An adapter that several roots build is chosen in `apps.adapters` and taken
    from there under its port's name, so that swapping the vendor edits its
    adapter and that place. Named is more than imported: a root reading a setting
    by its vendor's name is one the swap would have to edit too. Empty where no
    root names a vendor it does not build alone.
    """
    return the_vendors_named_outside_their_adapter(
        {module: source for module, source in sources.items() if _is_within(module, {APPS})},
        wiring={WHERE_ADAPTERS_ARE_CHOSEN},
        allowed=allowed
    )


def the_processes_not_waiting_for_the_database(
    graph: ImportGraph,
    waiting_for_none: Collection[str] = frozenset(WAIT_FOR_NO_DATABASE)
) -> list[str]:
    """Every process whose root imports the database's package and not the shared
    wait for it, by the process's name, but for those `waiting_for_none`.

    One left out ends as it starts whenever the database is out of reach, and uses
    up a start that is only given so many times. By process and not by module: the
    worker's root is several, and one of them opens the pools for all.

    What it does not see: whether the wait is called, and over everything the
    process opens. An import nothing uses is `ruff`'s to refuse. Empty where every
    process that reaches the database waits for it.
    """
    return sorted(_the_processes_importing(THE_DATABASE, graph)
                  - _the_processes_importing(THE_WAIT_FOR_THE_DATABASE, graph)
                  - set(waiting_for_none))


def the_stale_waits_for_none(
    graph: ImportGraph,
    waiting_for_none: Collection[str] = frozenset(WAIT_FOR_NO_DATABASE)
) -> list[str]:
    """Every process allowed to wait for no database that waits for one, reaches
    none, or is not there."""
    return sorted(set(waiting_for_none)
                  - set(the_processes_not_waiting_for_the_database(graph, waiting_for_none=())))


def _the_processes_importing(imported: str, graph: ImportGraph) -> set[str]:
    """Every process a module of whose root imports `imported` itself, or a module
    beneath it."""
    return {module.split(".")[1]
            for module in _the_roots_in(graph)
            if any(_is_within(each, {imported})
                   for each in graph.find_modules_directly_imported_by(module))}


def _every_process_waits_for_the_database(graph: ImportGraph) -> None:
    """Refuses a process that does not wait for a database out of reach as it starts,
    and an allowance nothing needs any more."""
    ending = the_processes_not_waiting_for_the_database(graph)
    stale = the_stale_waits_for_none(graph)

    if ending:
        print(
            "these processes reach the database and do not wait for one out of reach as "
            "they start:\n"
            + "\n".join(f"  {APPS}.{process}" for process in ending)
            + f"\nOpen it through `{THE_WAIT_FOR_THE_DATABASE}`, or say in "
              "`WAIT_FOR_NO_DATABASE` in scripts/guard_layering.py why it is not waited for.",
            file=sys.stderr
        )

    if stale:
        print(
            "these processes may wait for no database, and wait for one or reach none:\n"
            + "\n".join(f"  {APPS}.{process}" for process in stale)
            + "\nTake them out of `WAIT_FOR_NO_DATABASE` in scripts/guard_layering.py.",
            file=sys.stderr
        )

    if ending or stale:
        sys.exit(1)


def _every_root_imports_what_its_process_installs(graph: ImportGraph) -> None:
    """Refuses a root that imports a workspace package its extra does not name,
    over the graph of the whole workspace - its third parties are in it, and
    the rule reads only the workspace's packages."""
    reaching = the_processes_reaching_past_their_extra(
        graph, _what_the_processes_install(), _the_modules_the_contracts_see()
    )

    if reaching:
        declared_in = APPS_CONFIGURATION.relative_to(REPOSITORY).as_posix()

        print(
            "these roots import a workspace package their process does not install:\n"
            + "\n".join(
                f"  {module} -> {package}\n"
                f"      add {WORKSPACE_DISTRIBUTION}{package} to the "
                f"[{module.split('.')[1]}] extra in {declared_in}"
                for module, package in reaching
            ),
            file=sys.stderr
        )
        sys.exit(1)


def _each_client_is_installed_with_its_adapter(graph: ImportGraph) -> None:
    """Reports, and does not yet refuse, a vendor's client installed past its
    adapter: a process that runs an adapter and does not name its extra, a module
    of a port's package that imports another adapter's client, an extra naming
    what its package installs anyway or its adapter does not import, and a client
    among the package's own dependencies. And a package that holds an adapter and
    keeps no port, which none of those would see, and an allowance for one that
    nothing needs any more."""
    with APPS_CONFIGURATION.open("rb") as configuration:
        installed = the_extras_each_process_installs(tomllib.load(configuration))

    ports = _the_port_packages()
    without = the_adapters_run_without_their_extra(graph, installed, ports)
    past = the_clients_imported_past_their_adapter(graph, ports)
    idle = what_an_extra_does_not_hold_back(graph, ports)
    with_the_port = the_clients_installed_with_the_port(graph, ports)

    sources = {module: path.read_text(encoding="utf-8")
               for module, path in _the_shipped_modules().items()}
    portless = the_packages_holding_an_adapter_and_no_port(sources)
    portless_stale = the_stale_packages_without_a_port(sources)

    if without:
        print(
            "reported, not yet refused - these processes run an adapter and do not "
            "install its client:\n"
            + "\n".join(f"  {root} -> {importer} -> {WORKSPACE_DISTRIBUTION}{extra}"
                        for root, importer, extra in without)
            + f"\nName the package with that extra in the process's own, in "
              f"{APPS_CONFIGURATION.relative_to(REPOSITORY).as_posix()}.",
            file=sys.stderr
        )

    if past:
        print(
            "reported, not yet refused - these import a client that only another "
            "module's extra installs:\n"
            + "\n".join(f"  {module} -> {client}" for module, client in past)
            + "\nMove what needs the client into its adapter, or name it in the package's "
              "own dependencies if the port itself is written in it.",
            file=sys.stderr
        )

    if idle:
        print(
            "reported, not yet refused - these extras name what their package installs "
            "without them, or what their adapter does not import:\n"
            + "\n".join(f"  {extra} -> {client}" for extra, client in idle)
            + "\nName it once: in the extra where the adapter alone imports it, in the "
              "package's dependencies where another module does.",
            file=sys.stderr
        )

    if with_the_port:
        print(
            "reported, not yet refused - these packages install with their port what "
            "nothing their front door reaches imports:\n"
            + "\n".join(f"  {package} -> {client}" for package, client in with_the_port)
            + "\nMove it into the extra named for the adapter that imports it, or take it out "
              "where nothing does.",
            file=sys.stderr
        )

    if portless:
        print(
            "reported, not yet refused - these packages hold an adapter, are not named for "
            f"its vendor and keep no module `{PORT}`:\n"
            + "\n".join(f"  {package}" for package in portless)
            + f"\nKeep the port the adapter answers in `<package>.{PORT}`, or say in "
              "`WITHOUT_A_PORT` in scripts/guard_layering.py what it answers instead.",
            file=sys.stderr
        )

    if portless_stale:
        print(
            "reported, not yet refused - these packages may hold an adapter and no port, and "
            "need not:\n"
            + "\n".join(f"  {package}" for package in portless_stale)
            + "\nTake them out of `WITHOUT_A_PORT` in scripts/guard_layering.py.",
            file=sys.stderr
        )


def _the_port_packages() -> dict[str, dict[str, Any]]:
    """The `pyproject.toml` of each package that keeps a port, by package."""
    return {
        port.partition(".")[0]: tomllib.loads(
            (MODULES / port.partition(".")[0] / "pyproject.toml").read_text(encoding="utf-8")
        )
        for port in _the_shipped_modules() if port.count(".") == 1 and port.endswith(f".{PORT}")
    }


def _what_the_processes_install() -> dict[str, set[str]]:
    """What each process installs, as the roots' `pyproject.toml` declares it."""
    with APPS_CONFIGURATION.open("rb") as configuration:
        return what_each_process_installs(tomllib.load(configuration))


def _an_adapter_is_chosen_in_one_place(graph: ImportGraph) -> None:
    """Refuses what keeps a vendor from being one adapter and one line that chooses
    it: a process reaching through what roots share past what it installs, a port
    two vendors answer, an adapter of a vendor nobody listed, a root naming a vendor
    it does not build alone, the environment read in what roots share, and an
    allowance nothing needs any more. Every one of them is said before the build
    fails.
    """
    modules = _the_shipped_modules()
    sources = {module: path.read_text(encoding="utf-8") for module, path in modules.items()}

    def where(module: str) -> str:
        return modules[module].relative_to(REPOSITORY).as_posix()

    passed = the_extras_passed_where_roots_share(
        graph, _what_the_processes_install(), _the_modules_the_contracts_see()
    )
    several = the_ports_answered_by_several_vendors(graph)
    several_stale = the_stale_ports_of_several_vendors(graph)
    unlisted = the_adapters_of_no_listed_vendor(sources)
    unlisted_stale = the_stale_adapters_of_no_vendor(sources)
    named = the_vendors_named_by_a_root(sources)
    # The roots' allowances alone: that place names whatever vendors it chooses.
    named_stale = the_stale_allowances(sources, wiring=(), allowed=VENDORS_OF_ONE_ROOT)
    read = the_environment_read_where_roots_share(sources)

    if passed:
        print(
            "these processes run, through the module between, a workspace package "
            "they do not install:\n"
            + "\n".join(f"  {root} -> {shared} -> {package}"
                        for root, shared, package in passed)
            + f"\nAdd the package to the process's extra in "
              f"{APPS_CONFIGURATION.relative_to(REPOSITORY).as_posix()}, or put what needs it "
              "in a module the process does not reach.",
            file=sys.stderr
        )

    if several:
        print(
            "more than one vendor answers these ports:\n"
            + "\n".join(f"  {port}: {vendor}, chosen by {module}"
                        for port, vendor, module in several)
            + "\nChoose one vendor everywhere, or say in `ANSWERED_BY_SEVERAL` in "
              "scripts/guard_layering.py why several may answer it.",
            file=sys.stderr
        )

    if several_stale:
        print(
            "several vendors may answer these ports, and no root chooses an "
            "adapter of them:\n"
            + "\n".join(f"  {port}" for port in several_stale)
            + "\nTake them out of `ANSWERED_BY_SEVERAL` in scripts/guard_layering.py.",
            file=sys.stderr
        )

    if unlisted:
        print(
            "these adapters are named for no vendor in `VENDORS`:\n"
            + "\n".join(f"  {adapter}" for adapter in unlisted)
            + "\nName the module for its vendor and list the vendor there, or say in "
              "`OF_NO_VENDOR` in scripts/guard_layering.py why there is none.",
            file=sys.stderr
        )

    if unlisted_stale:
        print(
            "these may be adapters of no vendor, and are not, or are not there:\n"
            + "\n".join(f"  {adapter}" for adapter in unlisted_stale)
            + "\nTake them out of `OF_NO_VENDOR` in scripts/guard_layering.py.",
            file=sys.stderr
        )

    if named:
        lines: dict[tuple[str, str], list[int]] = {}

        for module, line, vendor, _ in named:
            if line not in (on := lines.setdefault((module, vendor), [])):
                on.append(line)

        print(
            f"these {len(lines)} name a vendor in a root that does not build it "
            "alone:\n"
            + "\n".join(f"  {where(module)} -> {vendor}, on {', '.join(map(str, on))}"
                        for (module, vendor), on in lines.items())
            + f"\nChoose the adapter in `{WHERE_ADAPTERS_ARE_CHOSEN}` and take it from there under "
              "its port's name, or say in `BUILT_BY_ONE_ROOT` in scripts/guard_layering.py what "
              "that root alone builds it for.",
            file=sys.stderr
        )

    if named_stale:
        print(
            "these roots may name a vendor they name no more, or are not there:\n"
            + "\n".join(f"  {allowance}" for allowance in named_stale)
            + "\nTake them out of `BUILT_BY_ONE_ROOT` in scripts/guard_layering.py.",
            file=sys.stderr
        )

    if read:
        print(
            "these read the environment beneath `apps` and in no root:\n"
            + "\n".join(f"  {where(module)}:{line} -> {said}" for module, line, said in read)
            + "\nLet the root build the settings and hand them over. A class given its port's "
              "name is renamed where it is imported (`import ... as ...`): an assignment uses it.",
            file=sys.stderr
        )

    if any((passed, several, several_stale, unlisted, unlisted_stale, named, named_stale, read)):
        sys.exit(1)


def the_settings_classes_in(trees: Iterable[ast.AST]) -> set[str]:
    """Every class these modules declare on `BaseSettings`, by name - directly,
    or on another such class, however many classes down, whether the base is
    named bare, through its module or under another name it was imported as."""
    return _the_classes_built_on(trees, READS_ITS_FIELDS_FROM_THE_ENVIRONMENT)


def the_variables_declared_twice(
    sources: Mapping[str, str]
) -> dict[str, list[tuple[str, int, str]]]:
    """Every environment variable that more than one settings class declares, by
    the name pydantic-settings reads it under - upper case, since it reads one
    whatever its case - with each declaration as its module, its line and the
    class's field. Empty where every variable is declared once.

    A class reads every field it has, its bases' as much as its own, by the
    names its own configuration gives them (`SETTINGS_CONFIGURATION` says how).
    A field is declared on the line declaring it: a subclass reading an
    inherited field by its base's name declares nothing more, and one reading
    it behind a prefix of its own declares the variable that makes - said as
    the subclass's field, on its base's line. A class is told from another of
    its name by the module declaring it. A name this cannot work out is left
    out, and said by `the_variable_names_not_worked_out` - never guessed.
    """
    declared, _ = _the_variables_declared(sources)

    return {variable: sorted((module, line, field) for (module, line), field in where.items())
            for variable, where in sorted(declared.items()) if len(where) > 1}


def the_variable_names_not_worked_out(sources: Mapping[str, str]) -> list[tuple[str, int, str]]:
    """Every name a settings class gives a variable that `the_variables_declared_twice`
    cannot work out, as its module, its line and what is said there. An alias or
    a configuration's setting spelled other than as a string or a string its
    module names at its top, a configuration that is neither a call nor a dict
    literal or that spreads another, an alias generator naming a field that
    names none, and a base it cannot follow to where it is declared. Empty where
    every name is worked out."""
    _, unread = _the_variables_declared(sources)

    return sorted(unread)


class _UnfollowedBaseError(Exception):
    """A class's base that cannot be followed to where it is declared, as its
    module, its line and what is said there."""

    def __init__(self, unread: tuple[str, int, str]) -> None:
        super().__init__(unread)
        self.unread = unread


def _the_variables_declared(
    sources: Mapping[str, str]
) -> tuple[dict[str, dict[tuple[str, int], str]], set[tuple[str, int, str]]]:
    """Each variable a settings class reads, upper case, with each line that
    declares it - by its module and line, as the field of the class reading it -
    and each name a class gives a variable that cannot be worked out, as its
    module, its line and what is said there."""
    trees = {module: tree for module, tree in _the_trees_of(sources).items()
             if isinstance(tree, ast.Module)}
    named_like_settings = the_settings_classes_in(trees.values())
    classes = {(module, node.name): node for module, tree in trees.items()
               for node in ast.walk(tree) if isinstance(node, ast.ClassDef)}
    declared: dict[str, dict[tuple[str, int], str]] = {}
    unread: set[tuple[str, int, str]] = set()

    for key in sorted(key for key in classes if key[1] in named_like_settings):
        try:
            if not _reads_the_environment(key, trees, classes):
                continue

            configuration = _the_configuration_of(key, trees, classes)
            fields = _the_fields_held_by(key, trees, classes)
        except _UnfollowedBaseError as error:
            unread.add(error.unread)
            continue

        for field, (module, line, declarer, names) in fields.items():
            variables, cannot = _the_variables_named(field, names, configuration)
            unread.update(cannot)

            for variable in variables if not cannot else []:
                where = declared.setdefault(variable.upper(), {})

                # The class declaring the field is the one to say it by.
                if (module, declarer) == key or (module, line) not in where:
                    where[(module, line)] = f"{key[1]}.{field}"

    return declared, unread


def _reads_the_environment(key: tuple[str, str],
                           trees: Mapping[str, ast.Module],
                           classes: Mapping[tuple[str, str], ast.ClassDef],
                           seen: frozenset[tuple[str, str]] = frozenset()) -> bool:
    """Whether a class is built on `BaseSettings`, however many classes down."""
    for base in _the_bases_of(key, trees, classes):
        if base in classes:
            if base not in seen and _reads_the_environment(base, trees, classes, seen | {key}):
                return True
        elif base[1] == READS_ITS_FIELDS_FROM_THE_ENVIRONMENT:
            return True

    return False


def _the_bases_of(key: tuple[str, str],
                  trees: Mapping[str, ast.Module],
                  classes: Mapping[tuple[str, str], ast.ClassDef]) -> list[tuple[str, str]]:
    """Each base of a class, as the module declaring it and its name - one from
    outside the workspace as the module it is imported from.

    Raises `_UnfollowedBaseError` for a base that cannot be followed there: what a
    class's configuration and fields are depends on every base it has.
    """
    module, name = key
    node = classes[key]
    bases: list[tuple[str, str]] = []

    for base in node.bases:
        held = _the_class_named(base, module, trees, classes)

        if held is None:
            raise _UnfollowedBaseError((module, node.lineno, f"{name}({ast.unparse(base)})"))

        bases.append(held)

    return bases


def _the_class_named(expression: ast.expr, module: str,
                     trees: Mapping[str, ast.Module],
                     classes: Mapping[tuple[str, str], ast.ClassDef]) -> tuple[str, str] | None:
    """The class an expression in `module` names, as the module declaring it and
    its name: declared there, imported by name, or reached through a module it
    imported - a generic one by what it is subscripted on - or `None` where it
    cannot be followed there."""
    if isinstance(expression, ast.Subscript):
        return _the_class_named(expression.value, module, trees, classes)

    dotted = _the_dotted_name_of(expression)

    if dotted is None:
        return None

    head, _, rest = dotted.partition(".")

    if not rest and (module, head) in classes:
        return module, head

    for node in trees[module].body:
        for alias in node.names if isinstance(node, ast.Import | ast.ImportFrom) else []:
            bound = alias.asname or alias.name.partition(".")[0]

            if bound != head:
                continue

            if isinstance(node, ast.ImportFrom):
                imported = f"{_the_module_imported_by(node, module)}.{alias.name}"
            else:
                imported = alias.name if alias.asname is not None else head

            return _the_class_at(f"{imported}.{rest}" if rest else imported, trees)

    return None


def _the_class_at(dotted: str, trees: Mapping[str, ast.Module]) -> tuple[str, str] | None:
    """The class a dotted name names, as the module declaring it and its name -
    followed through whatever re-exports it - or as the module it names and its
    name where that is outside the workspace. `None` where it is a package of the
    workspace that has no such module, or no such class."""
    path, _, name = dotted.rpartition(".")
    offered_by = _the_module_at(path, trees)

    if offered_by is None:
        workspace = {module.partition(".")[0] for module in trees}

        return None if path.partition(".")[0] in workspace else (path, name)

    declared_in = _where_declared(name, offered_by, trees)

    return None if declared_in is None else (declared_in, name)


def _the_configuration_of(
    key: tuple[str, str],
    trees: Mapping[str, ast.Module],
    classes: Mapping[tuple[str, str], ast.ClassDef],
    seen: frozenset[tuple[str, str]] = frozenset()
) -> dict[str, str | bool | tuple[str, int, str]]:
    """What a class's configuration says of the names its variables go by: its
    bases', the later base's over the earlier, under what its own `model_config`
    says, under what its class keywords say. A setting that cannot be read is
    held as where it is said, and what is said there."""
    configuration: dict[str, str | bool | tuple[str, int, str]] = {}

    for base in _the_bases_of(key, trees, classes):
        if base in classes:
            if base not in seen:
                configuration.update(_the_configuration_of(base, trees, classes, seen | {key}))
        elif base[1] == READS_ITS_FIELDS_FROM_THE_ENVIRONMENT:
            configuration.update(THE_SETTINGS_DEFAULTS)

    module, name = key
    node = classes[key]
    constants = _the_strings_named_in(trees[module])

    for statement in node.body:
        match statement:
            case (ast.Assign(targets=[ast.Name(id=target)], value=value)
                  | ast.AnnAssign(target=ast.Name(id=target), value=ast.expr() as value)) if (
                    target == SETTINGS_CONFIGURATION):
                configuration.update(_the_naming_settings_in(
                    _the_settings_said_by(value), constants,
                    (module, statement.lineno, f"{name}.{target}: {ast.unparse(value)}")
                ))

    for keyword in node.keywords:
        configuration.update(_the_naming_settings_in(
            None if keyword.arg is None else [(keyword.arg, keyword.value)], constants,
            (module, node.lineno, f"{name}({ast.unparse(keyword)})")
        ))

    return configuration


def _the_settings_said_by(value: ast.expr) -> list[tuple[str, ast.expr]] | None:
    """Each setting a `model_config` says, by its name - a call's keywords or a
    dict literal's entries - or `None` where it is neither, or spreads another."""
    said: list[tuple[object, ast.expr]]

    match value:
        case ast.Call(args=[], keywords=keywords):
            said = [(keyword.arg, keyword.value) for keyword in keywords]
        case ast.Dict(keys=keys, values=values):
            said = [(key.value if isinstance(key, ast.Constant) else None, value)
                    for key, value in zip(keys, values, strict=True)]
        case _:
            return None

    if not all(isinstance(setting, str) for setting, _ in said):
        return None

    return [(setting, value) for setting, value in said if isinstance(setting, str)]


def _the_naming_settings_in(
    said: list[tuple[str, ast.expr]] | None,
    constants: Mapping[str, str],
    where: tuple[str, int, str]
) -> dict[str, str | bool | tuple[str, int, str]]:
    """What these settings say of the names variables go by, each that cannot be
    read held as `where` - and every one of them so where the settings
    themselves cannot be read."""
    if said is None:
        return dict.fromkeys(NAMING_SETTINGS, where)

    naming: dict[str, str | bool | tuple[str, int, str]] = {}

    for setting, value in said:
        if setting in NAMING_SETTINGS:
            read = _the_naming_setting(setting, value, constants)
            naming[setting] = where if read is None else read

    return naming


def _the_naming_setting(setting: str, value: ast.expr,
                        constants: Mapping[str, str]) -> str | bool | None:
    """What one setting says: a prefix or a target as a string, populating by
    name as a flag, and an alias generator as `False` where it is none - `None`
    where it cannot be read, as any alias generator cannot."""
    if setting in BY_NAME:
        return (value.value if isinstance(value, ast.Constant) and isinstance(value.value, bool)
                else None)

    if setting == ALIAS_GENERATOR:
        return False if isinstance(value, ast.Constant) and value.value is None else None

    string = _the_string_in(value, constants)

    return None if setting == ENV_PREFIX_TARGET and string not in PREFIXED else string


def _the_string_in(value: ast.expr, constants: Mapping[str, str]) -> str | None:
    """The string an expression is - spelled out, or named at its module's top -
    or `None` where it is not one this can read."""
    match value:
        case ast.Constant(value=str() as string):
            return string
        case ast.Name(id=name) if name in constants:
            return constants[name]

    return None


def _the_strings_named_in(tree: ast.AST) -> dict[str, str]:
    """Each string a module names at its top, by the name it gives it."""
    named: dict[str, str] = {}

    for statement in getattr(tree, "body", []):
        match statement:
            case (ast.Assign(targets=[ast.Name(id=name)],
                             value=ast.Constant(value=str() as value))
                  | ast.AnnAssign(target=ast.Name(id=name),
                                  value=ast.Constant(value=str() as value))):
                named[name] = value

    return named


def _the_fields_held_by(
    key: tuple[str, str],
    trees: Mapping[str, ast.Module],
    classes: Mapping[tuple[str, str], ast.ClassDef],
    seen: frozenset[tuple[str, str]] = frozenset()
) -> dict[str, tuple[str, int, str, list[str] | tuple[str, int, str] | None]]:
    """Each field a class has, by its name - its bases', the earlier base's over
    the later, under its own - with where it is declared, as the module, the
    line and the class, and the variables it names for itself."""
    fields: dict[str, tuple[str, int, str, list[str] | tuple[str, int, str] | None]] = {}

    for base in reversed(_the_bases_of(key, trees, classes)):
        if base in classes and base not in seen:
            fields.update(_the_fields_held_by(base, trees, classes, seen | {key}))

    module, name = key
    constants = _the_strings_named_in(trees[module])

    for field, line, names in _the_settings_fields_of(classes[key], module, constants):
        fields[field] = (module, line, name, names)

    return fields


def _the_settings_fields_of(
    cls: ast.ClassDef, module: str, constants: Mapping[str, str]
) -> list[tuple[str, int, list[str] | tuple[str, int, str] | None]]:
    """Each field a settings class declares in its own body, its line, and the
    variables it names for itself - `None` where it names none, and where it
    names them some way that cannot be read, its module, its line and what is
    said there."""
    fields: list[tuple[str, int, list[str] | tuple[str, int, str] | None]] = []

    for statement in cls.body:
        if not (isinstance(statement, ast.AnnAssign) and isinstance(statement.target, ast.Name)):
            continue

        field = statement.target.id
        annotation = statement.annotation
        held = annotation.value if isinstance(annotation, ast.Subscript) else annotation

        if (field == SETTINGS_CONFIGURATION or field.startswith("_")
                or _the_name_referred_to(held) == CLASS_VARIABLE):
            continue

        named = _the_alias_said_by(statement)

        if named is None:
            fields.append((field, statement.lineno, None))
            continue

        names = None if named.arg is None else _the_aliases_in(named.value, constants)
        fields.append((field, statement.lineno,
                       (module, statement.lineno, f"{cls.name}.{field}: {ast.unparse(named)}")
                       if names is None else names))

    return fields


def _the_alias_said_by(statement: ast.AnnAssign) -> ast.keyword | None:
    """The keyword a field's `Field(...)` names its variables by - its
    `validation_alias`, or else its `alias`, the last `Field` saying one winning,
    as pydantic merges an `Annotated`'s with the default's - or a `**` spread
    that may say one; `None` where none does."""
    annotation = statement.annotation
    metadata = (annotation.slice.elts[1:]
                if isinstance(annotation, ast.Subscript) and isinstance(annotation.slice, ast.Tuple)
                and _the_name_referred_to(annotation.value) == ANNOTATED else [])
    named: ast.keyword | None = None

    for call in [*metadata, statement.value]:
        if not (isinstance(call, ast.Call) and _the_name_referred_to(call.func) == FIELD):
            continue

        said = {keyword.arg: keyword for keyword in call.keywords
                if not (isinstance(keyword.value, ast.Constant) and keyword.value.value is None)}
        named = said.get(None) or said.get(VALIDATION_ALIAS) or said.get(ALIAS) or named

    return named


def _the_aliases_in(value: ast.expr, constants: Mapping[str, str]) -> list[str] | None:
    """The variables an alias names: a string's one, none for an empty string,
    each choice's of an `AliasChoices` - an `AliasPath` among them by its first
    element - and every string of a lone `AliasPath`. `None` where any of it
    cannot be read."""
    match value:
        case ast.Call(func=func, args=[*choices], keywords=[]) if (
                _the_name_referred_to(func) == ALIAS_CHOICES):
            read = [_the_string_in(choice.args[0], constants)
                    if isinstance(choice, ast.Call) and choice.args and not choice.keywords
                    and _the_name_referred_to(choice.func) == ALIAS_PATH
                    else _the_string_in(choice, constants)
                    for choice in choices]
            strings = [string for string in read if string is not None]

            return strings if choices and len(strings) == len(read) else None
        case ast.Call(func=func, args=[*steps], keywords=[]) if (
                _the_name_referred_to(func) == ALIAS_PATH):
            path = [step for step in steps
                    if not (isinstance(step, ast.Constant) and isinstance(step.value, int))]
            strings = [string for step in path if (string := _the_string_in(step, constants))]

            return strings if steps and len(strings) == len(path) else None

    string = _the_string_in(value, constants)

    return None if string is None else [string] if string else []


def _the_variables_named(
    field: str,
    names: list[str] | tuple[str, int, str] | None,
    configuration: Mapping[str, str | bool | tuple[str, int, str]]
) -> tuple[list[str], set[tuple[str, int, str]]]:
    """The variables a class reads a field from: the names it gives itself,
    behind the class's prefix where its target puts it there, and its field's
    name, behind the prefix where its target puts it there, where it names none
    or the class populates by name. With each part of the class's configuration
    that could not be read and was needed, in place of any variable."""
    if isinstance(names, tuple):
        return [], {names}

    needed = [ENV_PREFIX_TARGET, *(BY_NAME if names else [ALIAS_GENERATOR])]
    cannot = {said for setting in needed
              if isinstance(said := configuration.get(setting), tuple)}

    if cannot:
        return [], cannot

    target = configuration.get(ENV_PREFIX_TARGET, THE_SETTINGS_DEFAULTS[ENV_PREFIX_TARGET])
    by_its_name = not names or any(configuration.get(setting) is True for setting in BY_NAME)
    before_the_name, before_an_alias = PREFIXED[str(target)]
    prefix = configuration.get(ENV_PREFIX, THE_SETTINGS_DEFAULTS[ENV_PREFIX])

    if isinstance(prefix, tuple) and ((by_its_name and before_the_name)
                                      or (names and before_an_alias)):
        return [], {prefix}

    return [
        *(f"{prefix if before_an_alias else ''}{name}" for name in names or []),
        *([f"{prefix if before_the_name else ''}{field}"] if by_its_name else [])
    ], set()


def _the_classes_built_on(trees: Iterable[ast.AST], base: str) -> set[str]:
    """Every class these modules declare on `base`, by name - directly, or on
    another such class, however many classes down, whether a base is named
    bare, through its module or under another name it was imported as."""
    bases_of: dict[str, set[str]] = {}

    for tree in trees:
        imported_as = _the_names_imported_as(tree)

        for node in ast.walk(tree):
            if isinstance(node, ast.ClassDef):
                bases_of.setdefault(node.name, set()).update(
                    imported_as.get(name, name) for base in node.bases
                    if (name := _the_name_referred_to(base)) is not None
                )

    found = {base}
    grown = True

    while grown:
        grown = False

        for name, bases in bases_of.items():
            if name not in found and bases & found:
                found.add(name)
                grown = True

    return found - {base}


def the_environment_read_outside_a_root(
    sources: Mapping[str, str],
    allowed: Collection[str] = frozenset(READ_WHERE_DEFINED)
) -> list[tuple[str, int, str]]:
    """Every place a shipped module outside a process's root reads the
    environment, as the module, the line and what read it.

    Read means one of `READS_THE_ENVIRONMENT` named - called, passed as a
    default, imported, an attribute of `os` - or a settings class used at all:
    called with or without arguments, or passed on to be called, as a
    `default_factory` or FastAPI's `Depends` is - inside an annotation too.
    Only a type position says what something is and reads nothing: an
    annotation's types, a class's bases, an import. Which classes those are is
    read from `sources` themselves, so a class declared on another settings
    class is found however far down it sits, and under whatever name a module
    imported it as. `allowed` is where the readers are defined. What is under
    `apps` and no root, `the_environment_read_where_roots_share` holds.
    Empty where only roots read it.
    """
    trees = _the_trees_of(sources)

    return _the_environment_read_in(
        {module: tree for module, tree in trees.items()
         if not _is_within(module, {APPS}) and module not in allowed},
        the_settings_classes_in(trees.values())
    )


def the_environment_read_where_roots_share(
    sources: Mapping[str, str]
) -> list[tuple[str, int, str]]:
    """Every place a module roots share reads the environment, as
    `the_environment_read_outside_a_root` says it.

    What is there is handed its settings by the root that runs it, so that
    a process's variables are found by reading its root, and a suite may hand its
    own. An assignment is a use, so a settings class is given its port's name where
    it is imported - and is known by that name in every module there, so one that
    takes it from another is held as well. Empty where nothing there reads it.
    """
    trees = _the_trees_of(sources)
    settings_classes = the_settings_classes_in(trees.values())
    shared = {module: tree for module, tree in trees.items()
              if _is_within(module, WHERE_ROOTS_SHARE)}
    renamed = {asname
               for tree in shared.values()
               for asname, name in _the_names_imported_as(tree).items()
               if name in settings_classes}

    return _the_environment_read_in(shared, settings_classes | renamed)


def _the_environment_read_in(trees: Mapping[str, ast.AST],
                             settings_classes: Collection[str]) -> list[tuple[str, int, str]]:
    """Every place these modules read the environment, by `READS_THE_ENVIRONMENT`
    or by one of `settings_classes`."""
    found: set[tuple[str, int, str]] = set()

    for module, tree in sorted(trees.items()):
        known_here = set(settings_classes) | {
            asname for asname, name in _the_names_imported_as(tree).items()
            if name in settings_classes
        }
        saying_what_it_is = _the_type_positions_in(tree)

        for node in ast.walk(tree):
            line = getattr(node, "lineno", 0)
            found.update((module, line, name) for name in _the_names_in(node)
                         if name in READS_THE_ENVIRONMENT)

            if (isinstance(node, ast.Name | ast.Attribute)
                    and isinstance(node.ctx, ast.Load)
                    and id(node) not in saying_what_it_is
                    and (used := _the_name_referred_to(node)) in known_here):
                found.add((module, line, used))

    return sorted(found)


def the_stale_readers(sources: Mapping[str, str],
                      allowed: Collection[str] = frozenset(READ_WHERE_DEFINED)) -> list[str]:
    """Every module allowed to read the environment that is not there, or that
    the rule, allowing nothing, finds reading nothing - an allowance covering a
    whole module outliving its reason, which would let a read back in there
    without anybody deciding it should."""
    reading = {module for module, _, _ in the_environment_read_outside_a_root(sources, ())}

    return sorted(module for module in allowed if module not in reading)


def _the_trees_of(sources: Mapping[str, str]) -> dict[str, ast.AST]:
    """Each module's syntax tree, by its dotted name - but a module that does
    not parse, which is not this guard's complaint: ruff and mypy both say so
    first."""
    trees: dict[str, ast.AST] = {}

    for module, source in sources.items():
        try:
            trees[module] = ast.parse(source)
        except SyntaxError:
            continue

    return trees


def _the_names_imported_as(tree: ast.AST) -> dict[str, str]:
    """Each name a module imported something under another name as, and what
    it imported: `Chat` for `from chat_platform.slack import SlackSettings as
    Chat`."""
    return {
        alias.asname: alias.name.rpartition(".")[2]
        for node in ast.walk(tree)
        if isinstance(node, ast.Import | ast.ImportFrom)
        for alias in node.names
        if alias.asname is not None
    }


def _the_type_positions_in(tree: ast.AST) -> set[int]:
    """Every node standing where a type is named - an annotation's types, a
    class's bases, a type parameter's bound, constraints or default, and what a
    type alias stands for - which says what something is and reads nothing. A
    call is
    never a type position, wherever it sits: `Field(default_factory=...)` or
    `Depends(...)` inside an `Annotated` builds, and the metadata `Annotated`
    carries after its type is not a type either."""
    saying: list[ast.expr] = []

    for node in ast.walk(tree):
        match node:
            case ast.arg(annotation=ast.expr() as annotation):
                saying.append(annotation)
            case ast.FunctionDef(returns=ast.expr() as returns) | ast.AsyncFunctionDef(
                    returns=ast.expr() as returns):
                saying.append(returns)
            case ast.AnnAssign(annotation=annotation):
                saying.append(annotation)
            case ast.ClassDef(bases=bases):
                saying.extend(bases)
            case ast.TypeVar(bound=ast.expr() as bound):
                # `[S: A]` bounds `S` by `A`, and `[S: (A, B)]` constrains it to
                # either: the tuple is the constraints' spelling, not a value.
                saying.extend(bound.elts if isinstance(bound, ast.Tuple) else [bound])
            case ast.TypeAlias(value=value):
                saying.append(value)

        # `[S = A]` defaults `S` to `A`, as `[*Ts = ...]` and `[**P = ...]` do theirs.
        match node:
            case ast.TypeVar(default_value=ast.expr() as default) | ast.ParamSpec(
                    default_value=ast.expr() as default) | ast.TypeVarTuple(
                    default_value=ast.expr() as default):
                saying.append(default)

    return {id(inner) for outer in saying for inner in _the_types_in(outer)}


def _the_types_in(annotation: ast.expr) -> Iterator[ast.expr]:
    """The nodes of `annotation` that name a type, stopping at a call, and
    reading only the first argument of an `Annotated`."""
    match annotation:
        case ast.Call():
            return
        case ast.Subscript(value=value, slice=ast.Tuple(elts=[first, *_])) if (
                _the_name_referred_to(value) == ANNOTATED):
            yield annotation
            yield from _the_types_in(value)
            yield from _the_types_in(first)
            return

    yield annotation

    for child in ast.iter_child_nodes(annotation):
        if isinstance(child, ast.expr):
            yield from _the_types_in(child)


def _the_name_referred_to(node: ast.expr) -> str | None:
    """The name an expression refers to something by - `Settings` in `Settings`
    and in `config.Settings` - or `None` where it is not a name."""
    match node:
        case ast.Name(id=name) | ast.Attribute(attr=name):
            return name

    return None


def _every_variable_is_declared_once() -> None:
    """Refuses each environment variable more than one settings class declares -
    a vendor's setting a module's settings declare too among them - and each
    name a settings class gives a variable that cannot be worked out, since a
    check passing what it cannot read would pass anything."""
    modules = _the_shipped_modules()
    sources = {module: path.read_text(encoding="utf-8") for module, path in modules.items()}
    twice = the_variables_declared_twice(sources)
    unread = the_variable_names_not_worked_out(sources)

    if unread:
        print(
            "these settings name a variable some way the check on variables declared "
            "twice cannot work out:\n"
            + "\n".join(
                f"  {modules[module].relative_to(REPOSITORY).as_posix()}:{line} -> {said}"
                for module, line, said in unread
            )
            + "\nSpell it as a string, or a string the module names at its top, on a base "
              "the module declares or imports by name.",
            file=sys.stderr
        )
        sys.exit(1)

    if twice:
        print(
            "these environment variables are declared by more than one settings class:\n"
            + "\n".join(
                f"  {variable}\n"
                + "\n".join(
                    f"      {modules[module].relative_to(REPOSITORY).as_posix()}:{line} -> {field}"
                    for module, line, field in where
                )
                for variable, where in twice.items()
            )
            + "\nEach variable is declared once, by the package that owns it; whoever else "
              "reads it is handed it as a parameter.",
            file=sys.stderr
        )
        sys.exit(1)


def _every_configured_variable_is_declared() -> None:
    """Says each variable the configuration a deployment is written from names
    and no settings class declares, unless `READ_BY_ANOTHER` says what reads it,
    each env file a compose file loads that is not in the checkout, unless
    `NOT_CHECKED_IN` says why, and each allowance nothing needs any more.
    Every one of them is said before the build fails.
    """
    sources = {module: path.read_text(encoding="utf-8")
               for module, path in _the_shipped_modules().items()}
    configured, missing = _the_configuration()
    undeclared = the_variables_nothing_declares(sources, configured)
    stale = the_stale_configured_allowances(sources, configured)

    if undeclared:
        print(
            "the configuration names these variables, and no settings class "
            "declares them:\n"
            + "\n".join(f"  {path}:{line} -> {variable}" for path, line, variable in undeclared)
            + "\npydantic-settings ignores a variable nobody declares: correct the name, "
              "or say what reads it in `READ_BY_ANOTHER` in scripts/guard_layering.py.",
            file=sys.stderr
        )

    if missing:
        print(
            "compose files load these env files, which are not in the "
            "checkout:\n"
            + "\n".join(f"  {path}" for path in missing)
            + "\nSay why in `NOT_CHECKED_IN` in scripts/guard_layering.py.",
            file=sys.stderr
        )

    if stale:
        print(
            "these variables are named by no configuration any more, or "
            "are declared by a settings class:\n"
            + "\n".join(f"  {variable}" for variable in stale)
            + "\nTake them out of `READ_BY_ANOTHER` in scripts/guard_layering.py.",
            file=sys.stderr
        )

    if undeclared or missing or stale:
        sys.exit(1)


def the_variables_configured(configured: Mapping[str, str]) -> list[tuple[str, int, str]]:
    """Each variable these configuration files name, as the file's path, the line
    and the variable as written - a compose file, by its suffix, by what its
    containers' `environment:` sets, and any other as an env file, by each
    assignment in it, commented out or not: a line a deployment uncomments is
    one it configures."""
    return sorted(
        (path, line, variable)
        for path, text in configured.items()
        for line, variable in (_the_variables_composed(text)[0]
                               if path.endswith(COMPOSE_SUFFIXES)
                               else _the_variables_assigned(text))
    )


def the_env_files_loaded_by(compose: str) -> list[str]:
    """Each env file a compose file loads into a container (`env_file:`), as it
    is written there."""
    return _the_variables_composed(compose)[1]


def the_variables_nothing_declares(
    sources: Mapping[str, str], configured: Mapping[str, str],
    allowed: Collection[str] = frozenset(READ_BY_ANOTHER)
) -> list[tuple[str, int, str]]:
    """Each variable these configuration files name that no settings class in
    these modules declares, by the name pydantic-settings reads it under, and
    that is not `allowed` - as the file's path, the line and the variable."""
    declared, _ = _the_variables_declared(sources)

    return [(path, line, variable)
            for path, line, variable in the_variables_configured(configured)
            if variable.upper() not in declared and variable.upper() not in allowed]


def the_stale_configured_allowances(
    sources: Mapping[str, str], configured: Mapping[str, str],
    allowed: Collection[str] = frozenset(READ_BY_ANOTHER)
) -> list[str]:
    """Each variable `allowed` that none of these configuration files names any
    more, or that a settings class in these modules now declares - an allowance
    outliving its reason, which would let a misspelling of it pass unsaid."""
    declared, _ = _the_variables_declared(sources)
    named = {variable.upper() for _, _, variable in the_variables_configured(configured)}

    return sorted(variable for variable in allowed
                  if variable not in named or variable in declared)


def _the_configuration() -> tuple[dict[str, str], list[str]]:
    """Every configuration file of this checkout's, by its path from the root -
    the example environment, the compose files and each env file one of them
    loads - and each env file a compose file loads that is not in the checkout. One
    in `NOT_CHECKED_IN` is passed over whether or not it is there, so that this
    says the same in every checkout."""
    configured = {THE_EXAMPLE_ENVIRONMENT:
                  (REPOSITORY / THE_EXAMPLE_ENVIRONMENT).read_text(encoding="utf-8")}
    missing: set[str] = set()

    for compose in sorted({path for pattern in COMPOSE_FILES
                           for path in REPOSITORY.glob(pattern)}):
        text = compose.read_text(encoding="utf-8")
        configured[compose.relative_to(REPOSITORY).as_posix()] = text

        for loaded in the_env_files_loaded_by(text):
            if loaded in NOT_CHECKED_IN:
                continue

            # Compose reads a path from the directory the project was started
            # in, which is the root for every stack here, or else from the file's.
            found = next((candidate for candidate in (REPOSITORY / loaded, compose.parent / loaded)
                          if candidate.is_file()), None)

            if found is not None:
                configured[found.resolve().relative_to(REPOSITORY).as_posix()] = \
                    found.read_text(encoding="utf-8")
            else:
                missing.add(loaded)

    return configured, sorted(missing)


# An assignment in an env file - `NAME=value`, commented out with a `#` and at
# most one space, or not.
ASSIGNMENT = re.compile(r"^(?:#\s?)?(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)=")

# A key of a YAML block mapping: one word, quoted or not, then a colon ending the
# line or followed by a space - so `NAME=http://somewhere` is no key.
YAML_KEY = re.compile(r"""^("[^"]*"|'[^']*'|[^\s"'#][^\s:]*):(?:\s+(.*))?$""")
YAML_ALIAS = re.compile(r"\*([^\s,\]]+)")
YAML_ANCHOR = re.compile(r"^&(\S+)$")


def _the_variables_assigned(text: str) -> list[tuple[int, str]]:
    """Each variable an env file assigns, as its line and name."""
    return [(number, match.group(1)) for number, line in enumerate(text.splitlines(), 1)
            if (match := ASSIGNMENT.match(line))]


def _the_variables_composed(text: str) -> tuple[list[tuple[int, str]], list[str]]:
    """Each variable a compose file sets in a container's environment, as its
    line and name, and each env file it loads, as written.

    Read as the block YAML compose files are written in, by indentation - no
    YAML library is a dependency of this workspace. A container's
    `environment:` is a mapping or a list of `NAME=value`, written out or
    merged in from an anchor (`environment: *addresses`, `<<: *addresses`); a
    variable an anchor holds is said on the anchor's line. `env_file:` is a
    path, a list of paths or a list of `path:` entries.
    """
    # Each open key, as its indentation, its name and the anchor it defines.
    open_keys: list[tuple[int, str, str | None]] = []
    variables: set[tuple[int, str]] = set()
    anchored: dict[str, list[tuple[int, str]]] = {}
    merged: list[str] = []
    loaded: list[str] = []

    for number, line in enumerate(text.splitlines(), 1):
        said = line.strip()

        if not said or said.startswith("#"):
            continue

        indent = len(line) - len(line.lstrip(" "))
        item = said == "-" or said.startswith("- ")

        while open_keys and (open_keys[-1][0] > indent
                             or (open_keys[-1][0] == indent and not item)):
            open_keys.pop()

        parent, anchor = (open_keys[-1][1], open_keys[-1][2]) if open_keys else ("", None)
        content = said[1:].strip() if item else said
        key = YAML_KEY.match(content)
        name = key.group(1).strip("'\"") if key else None
        value = (key.group(2) or "").strip() if key else content

        variable: str | None = None

        if item and key is None:
            variable = content.split("=", 1)[0].strip("'\" ")
        elif not item and name is not None and name != MERGE:
            variable = name

        if variable and parent == ENVIRONMENT:
            variables.add((number, variable))

        if variable and anchor is not None:
            anchored.setdefault(anchor, []).append((number, variable))

        if (parent == ENVIRONMENT and name == MERGE) or name == ENVIRONMENT:
            merged.extend(YAML_ALIAS.findall(value))

        if parent == ENV_FILE and item:
            loaded.append(value if name == ENV_FILE_PATH else content.strip("'\" "))
        elif name == ENV_FILE and value:
            loaded.extend(path.strip("'\" ") for path in value.strip("[]").split(",")
                          if path.strip())

        if key is not None:
            defined = YAML_ANCHOR.match(value)
            open_keys.append((indent + 2 if item else indent, name or "",
                              defined.group(1) if defined else None))

    for alias in merged:
        variables.update(anchored.get(alias, []))

    return sorted(variables), loaded



def _only_a_root_reads_the_environment() -> None:
    """Refuses a shipped module outside `apps` that reads the environment, and an
    allowance to read the environment that nothing uses any more."""
    modules = _the_shipped_modules()
    sources = {module: path.read_text(encoding="utf-8") for module, path in modules.items()}
    read = the_environment_read_outside_a_root(sources)
    stale = the_stale_readers(sources)

    if read:
        print(
            "these read the environment outside a process's root:\n"
            + "\n".join(
                f"  {modules[module].relative_to(REPOSITORY).as_posix()}:{line} -> {said}"
                for module, line, said in read
            )
            + f"\nOnly a root, in `{APPS}`, reads the environment; take what it read as "
              "a parameter, and let the root hand it over.",
            file=sys.stderr
        )
        sys.exit(1)

    if stale:
        print(
            "these may read the environment and no longer do, or are not there:\n"
            + "\n".join(f"  {module}" for module in stale)
            + "\nTake them out of `READ_WHERE_DEFINED` in scripts/guard_layering.py.",
            file=sys.stderr
        )
        sys.exit(1)


@dataclass(frozen=True)
class _Catch:
    """One `except`, or one `suppress`: what it catches, by dotted name as far as
    the module's imports say it, and where it stands."""

    line: int
    caught: frozenset[str]
    raises_again: bool
    function: str
    holding_a_connection: bool

    def catches(self, names: Collection[str]) -> bool:
        """Whether it catches one of `names`, given by its last name."""
        return any(caught.rpartition(".")[2] in names for caught in self.caught)


def the_lost_runs_caught_outside_the_worker(sources: Mapping[str, str]) -> list[tuple[str, int]]:
    """Every place a module but the worker catches `RunLost` by name - alone, in
    a tuple, under another name or in a `suppress` - as the module and the line.

    A run taken back is answered once, by writing nothing more, and a second
    place that caught it would be a walk going on for a run another claim holds.
    """
    return sorted(
        (module, each.line)
        for module, each in _the_catches_in(sources)
        if module != WHERE_A_LOST_RUN_IS_CAUGHT and each.catches({RUN_LOST})
    )


def what_catches_everything_and_keeps_it(
    sources: Mapping[str, str], allowed: Collection[str] = frozenset(HANDED_ON)
) -> list[tuple[str, int, str]]:
    """Every place that catches everything and does not raise it again, as the
    module, the line and the function, `allowed` aside - each named by its
    module and its name there.

    Everything is `BaseException`, `BaseExceptionGroup` or a bare `except`, and
    raising again is ending in a bare `raise`: a handler that returned before
    reaching it is not seen. Nor is a `return` in a `finally`, which drops
    whatever was on its way through.
    """
    return sorted(
        (module, each.line, each.function)
        for module, each in _the_catches_in(sources)
        if each.catches(EVERYTHING) and not each.raises_again
        and f"{module}.{each.function}" not in allowed
    )


def the_stale_hand_overs(sources: Mapping[str, str],
                         allowed: Collection[str] = frozenset(HANDED_ON)) -> list[str]:
    """Every function allowed to keep what it caught that is not there, or no
    longer catches everything."""
    keeping = {f"{module}.{function}"
               for module, _, function in what_catches_everything_and_keeps_it(sources, ())}

    return sorted(set(allowed) - keeping)


def the_failures_caught_holding_a_connection(
    sources: Mapping[str, str]
) -> list[tuple[str, int]]:
    """Every place that catches every failure, or the driver's refusal by a class
    it arrives as, inside a block that holds a connection, as the module and the
    line - unless it raises it again.

    The refusal becomes `RunLost` as it leaves the block, so a handler inside
    one meets the driver's own error, which is an `Exception`: it would take a
    lost run for a failure and go on. A handler round the whole block is no such
    thing.

    Reads what is written in the block. What is called from there, and catches
    for itself, it does not see.
    """
    return sorted(
        (module, each.line)
        for module, each in _the_catches_in(sources)
        if each.holding_a_connection and not each.raises_again
        and (each.catches(EVERY_FAILURE) or each.caught & THE_REFUSAL_ARRIVES_AS)
    )


def the_loops_inside_a_connection(sources: Mapping[str, str]) -> list[tuple[str, int]]:
    """Every place that repeats a pass inside a block that holds a connection, as
    the module and the line.

    What repeats a pass is `pass_forever`, and every function of the module that
    reaches it, itself or through another of them - which is how each root keeps its
    loop. Named in the block counts, called there or handed on to be: a function's
    body or a lambda's is in the block it is written in.

    What it does not see is a loop that another module keeps in a function of its
    own, a method reached through anything but `self` or `cls`, or a loop given
    another name by an assignment.
    """
    return sorted({
        (module, line)
        for module, tree in _the_trees_of(sources).items()
        for line in _the_loops_beneath(tree, _what_repeats_a_pass_in(tree), holding=False)
    })


def _what_repeats_a_pass_in(tree: ast.AST) -> frozenset[str]:
    """The names `tree`'s module repeats a pass by: `pass_forever` under whatever
    name it was imported, and each function there that reaches it."""
    functions = [node for node in ast.walk(tree)
                 if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef)]
    repeating = frozenset({REPEATS_A_PASS}) | {
        name for name, origin in _where_each_name_is_from(tree).items()
        if origin.rpartition(".")[2] == REPEATS_A_PASS
    }

    while True:
        reaching = repeating | {
            function.name for function in functions
            if any(_repeats_a_pass(node, repeating) for node in ast.walk(function))
        }

        if reaching == repeating:
            return repeating

        repeating = reaching


def _repeats_a_pass(node: ast.AST, repeating: Collection[str]) -> bool:
    """Whether `node` names something that repeats a pass: `pass_forever` on
    anything it is reached through, one of `repeating` by itself, or a method of
    them on the object it is a method of."""
    match node:
        case ast.Attribute(value=ast.Name(id="self" | "cls"), attr=name):
            return name in repeating
        case ast.Attribute(attr=name):
            return name == REPEATS_A_PASS
        case ast.Name(id=name):
            return name in repeating

    return False


def _the_loops_beneath(node: ast.AST, repeating: Collection[str], *,
                       holding: bool) -> Iterator[int]:
    """The lines in `node` that name one of `repeating` where a connection is held,
    which it is from the start where `holding`."""
    for child in ast.iter_child_nodes(node):
        held = holding

        if isinstance(child, ast.With | ast.AsyncWith):
            held = holding or any(_takes_a_connection(item.context_expr) for item in child.items)
        elif holding and isinstance(child, ast.expr) and _repeats_a_pass(child, repeating):
            yield child.lineno

        yield from _the_loops_beneath(child, repeating, holding=held)


def _the_catches_in(sources: Mapping[str, str]) -> Iterator[tuple[str, _Catch]]:
    """Every `except` and every `suppress` in these modules, with its module."""
    for module, tree in _the_trees_of(sources).items():
        imported = _where_each_name_is_from(tree)

        for each in _the_catches_beneath(tree, imported, function="", holding=False):
            yield module, each


def _the_catches_beneath(node: ast.AST, imported: Mapping[str, str], function: str,
                         *, holding: bool) -> Iterator[_Catch]:
    """The catches in `node`, which stands in `function` and, where `holding`,
    in a block that holds a connection. A function defined in such a block runs
    whenever it is called, so it starts holding none."""
    for child in ast.iter_child_nodes(node):
        within, held = function, holding

        if isinstance(child, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
            within, held = f"{function}.{child.name}".lstrip("."), False
        elif isinstance(child, ast.Lambda):
            held = False
        elif isinstance(child, ast.With | ast.AsyncWith):
            suppressed = [_the_classes_named(argument, imported)
                          for item in child.items
                          for argument in _what_it_suppresses(item.context_expr)]

            if suppressed:
                yield _Catch(line=child.lineno, caught=frozenset().union(*suppressed),
                             raises_again=False, function=function,
                             holding_a_connection=holding)

            held = holding or any(_takes_a_connection(item.context_expr) for item in child.items)
        elif isinstance(child, ast.ExceptHandler):
            last = child.body[-1]
            yield _Catch(line=child.lineno, caught=_the_classes_named(child.type, imported),
                         raises_again=isinstance(last, ast.Raise) and last.exc is None,
                         function=function, holding_a_connection=holding)

        yield from _the_catches_beneath(child, imported, within, holding=held)


def _what_it_suppresses(entered: ast.expr) -> list[ast.expr]:
    """The classes a `suppress(...)` is given, and none for any other block."""
    return (entered.args if isinstance(entered, ast.Call)
            and _the_name_referred_to(entered.func) == "suppress" else [])


def _takes_a_connection(entered: ast.expr) -> bool:
    """Whether entering this takes a connection or works on one, by the name of
    what is called."""
    if not isinstance(entered, ast.Call):
        return False

    called = _the_name_referred_to(entered.func)

    return called is not None and called.lstrip("_") in HOLDS_A_CONNECTION


def _the_classes_named(caught: ast.expr | None, imported: Mapping[str, str]) -> frozenset[str]:
    """The classes an `except` names, each from where the module imported it; a
    bare one names `BaseException`."""
    if caught is None:
        return frozenset({"BaseException"})

    if isinstance(caught, ast.Tuple):
        return frozenset().union(*(_the_classes_named(each, imported) for each in caught.elts))

    named = _the_dotted_name_of(caught)

    if named is None:
        return frozenset()

    first, dot, rest = named.partition(".")

    return frozenset({f"{imported.get(first, first)}{dot}{rest}"})


def _where_each_name_is_from(tree: ast.AST) -> dict[str, str]:
    """What each name a module imports stands for, as its dotted name: `core.RunLost`
    for `from core import RunLost`, whatever name it was given."""
    return {
        alias.asname or alias.name: (f"{node.module}.{alias.name}"
                                     if isinstance(node, ast.ImportFrom) else alias.name)
        for node in ast.walk(tree)
        if isinstance(node, ast.Import | ast.ImportFrom)
        for alias in node.names
        if isinstance(node, ast.ImportFrom) or alias.asname is not None
    }


def _nothing_takes_a_lost_run_for_a_failure() -> None:
    """Refuses each place that could: a second catch of `RunLost`, a catch of
    everything that keeps it, one of every failure where a connection is held, a
    loop that repeats a pass there, and an allowance nothing needs any more. Every
    one of them is said before the build fails.
    """
    modules = _the_shipped_modules()
    sources = {module: path.read_text(encoding="utf-8") for module, path in modules.items()}

    def where(module: str, line: int) -> str:
        return f"  {modules[module].relative_to(REPOSITORY).as_posix()}:{line}"

    caught = the_lost_runs_caught_outside_the_worker(sources)
    kept = what_catches_everything_and_keeps_it(sources)
    stale = the_stale_hand_overs(sources)
    holding = the_failures_caught_holding_a_connection(sources)
    repeated = the_loops_inside_a_connection(sources)

    if caught:
        print(
            f"these catch `{RUN_LOST}`, which `{WHERE_A_LOST_RUN_IS_CAUGHT}` alone answers:\n"
            + "\n".join(where(module, line) for module, line in caught)
            + "\nLet it by: it is no failure, and nothing is written after it.",
            file=sys.stderr
        )

    if kept:
        print(
            "these catch everything and do not raise it again:\n"
            + "\n".join(f"{where(module, line)} in {function or 'the module'}"
                        for module, line, function in kept)
            + "\nCatch `Exception`, end in a bare `raise`, or say in `HANDED_ON` in "
              "scripts/guard_layering.py who raises it instead.",
            file=sys.stderr
        )

    if stale:
        print(
            "these may keep what they catch, and catch everything no more:\n"
            + "\n".join(f"  {function}" for function in stale)
            + "\nTake them out of `HANDED_ON` in scripts/guard_layering.py.",
            file=sys.stderr
        )

    if holding:
        print(
            "these catch the database's refusal of a lost run as a failure, inside a block "
            "that holds a connection:\n"
            + "\n".join(where(module, line) for module, line in holding)
            + "\nCatch it round the block, where it is already `RunLost`, or name the "
              "failure that is meant.",
            file=sys.stderr
        )

    if repeated:
        print(
            "these repeat a pass inside a block that holds a connection, where an outage and a "
            "lost run are both the driver's error:\n"
            + "\n".join(where(module, line) for module, line in repeated)
            + "\nLet the pass take its own connection, and repeat it outside the block.",
            file=sys.stderr
        )

    if caught or kept or stale or holding or repeated:
        sys.exit(1)


def the_defaults_that_do_nothing(sources: Mapping[str, str]) -> list[tuple[str, int, str]]:
    """Every parameter, and every field of a class, that defaults to a function
    which does nothing, as the module, the line and what is defaulted.

    Such a default is a collaborator that can be forgotten with nothing said: a
    publisher nobody hears, a recorder that records nothing. It does nothing if
    its whole body is a constant, an empty value or no statement at all - a
    lambda's, or that of a function of the workspace, followed through whatever
    re-exports it.

    What it does not see: a function that hands its argument back, a class whose
    every method does nothing, and a `None` that the body then takes for one.
    """
    trees = _the_modules_of(sources)

    return sorted(
        (module, line, f"{of}({named}={ast.unparse(default)})")
        for module, tree in trees.items()
        for of, named, line, default in _the_defaults_in(tree)
        if _does_nothing(default if isinstance(default, ast.Lambda)
                         else _the_function_named(default, module, trees))
    )


def the_defaults_a_port_gives(
    sources: Mapping[str, str], allowed: Collection[str] = frozenset(LEFT_TO_THE_PORT)
) -> list[tuple[str, int, str]]:
    """Every parameter a port's method gives a default, as the module, the line
    and the parameter, `allowed` aside - each named by its module and its name
    there.

    A port is a class built on `Protocol`. What it defaults, a caller can leave
    out with neither mypy nor the adapter saying so, `None` as much as a
    function that does nothing.

    What it does not see: a default on a constructor or a plain function, which
    is no port's.
    """
    return sorted(
        (module, line, f"{of}.{named}")
        for module, tree in _the_modules_of(sources).items()
        for port in ast.walk(tree)
        if isinstance(port, ast.ClassDef) and _is_a_protocol(port)
        for method in port.body
        if isinstance(method, ast.FunctionDef | ast.AsyncFunctionDef)
        for of, named, line, _ in _the_parameters_defaulted_by(method, f"{port.name}.{method.name}")
        if f"{module}.{of}.{named}" not in allowed
    )


def the_stale_port_defaults(sources: Mapping[str, str],
                            allowed: Collection[str] = frozenset(LEFT_TO_THE_PORT)) -> list[str]:
    """Every parameter a port may default that is not there, or has no default."""
    defaulted = {f"{module}.{named}"
                 for module, _, named in the_defaults_a_port_gives(sources, ())}

    return sorted(set(allowed) - defaulted)


def the_partials_made_in_a_root(sources: Mapping[str, str]) -> list[tuple[str, int, str]]:
    """Every place a module of `apps` uses `functools.partial`, as the module, the
    line and how it is spelled there.

    mypy says nothing of an argument missing inside a `partial`, and does check the
    call a lambda makes. A root is where every collaborator is handed over, so a port
    forgotten in a `partial` there is a `TypeError` in the middle of an incident, when
    the call is at last made. Used is called, given another name or passed on to be
    called - whatever name it, or `functools`, was imported under - and not named to
    say what something is, in an annotation.

    A `partial` inside a library is not this rule's business: what one binds there is
    the library's own, and no process is put together by it.

    What it does not see: one taken from a module that hands `functools`' on as its
    own. Empty where no module of `apps` uses one.
    """
    found: set[tuple[str, int, str]] = set()

    for module, tree in _the_modules_of(sources).items():
        if not _is_within(module, {APPS}):
            continue

        imported = _where_each_name_is_from(tree)
        saying_what_it_is = _the_type_positions_in(tree)
        offered_by, _, itself = PARTIAL.rpartition(".")

        if _takes_everything_from(offered_by, tree):
            imported[itself] = PARTIAL

        for node in ast.walk(tree):
            if (isinstance(node, ast.Name | ast.Attribute)
                    and id(node) not in saying_what_it_is
                    and (spelled := _the_dotted_name_of(node)) is not None):
                head, dot, rest = spelled.partition(".")

                if f"{imported.get(head, head)}{dot}{rest}" == PARTIAL:
                    found.add((module, node.lineno, spelled))

    return sorted(found)


def _takes_everything_from(module: str, tree: ast.AST) -> bool:
    """Whether a module imports every name `module` offers, by a star."""
    return any(isinstance(node, ast.ImportFrom) and node.module == module
               and any(alias.name == "*" for alias in node.names)
               for node in ast.walk(tree))


def _the_modules_of(sources: Mapping[str, str]) -> dict[str, ast.Module]:
    """Each module's syntax tree, but one that does not parse."""
    return {module: tree for module, tree in _the_trees_of(sources).items()
            if isinstance(tree, ast.Module)}


def _the_defaults_in(tree: ast.Module) -> Iterator[tuple[str, str, int, ast.expr]]:
    """Every default in a module: what it is of, the parameter or the field, the
    line and the value - a field's written as it is or handed to `field`."""
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            yield from _the_parameters_defaulted_by(node, node.name)
        elif isinstance(node, ast.ClassDef):
            for each in node.body:
                if (isinstance(each, ast.AnnAssign) and isinstance(each.target, ast.Name)
                        and each.value is not None):
                    yield (node.name, each.target.id, each.lineno,
                           _the_default_a_field_is_given(each.value))


def _the_parameters_defaulted_by(
    function: ast.FunctionDef | ast.AsyncFunctionDef, of: str
) -> Iterator[tuple[str, str, int, ast.expr]]:
    """Each parameter of `function` with a default, as `_the_defaults_in` says it."""
    taken = function.args
    by_position = [*taken.posonlyargs, *taken.args]
    defaulted = by_position[len(by_position) - len(taken.defaults):]

    for parameter, default in (*zip(defaulted, taken.defaults, strict=True),
                               *zip(taken.kwonlyargs, taken.kw_defaults, strict=True)):
        if default is not None:
            yield of, parameter.arg, parameter.lineno, default


def _the_default_a_field_is_given(value: ast.expr) -> ast.expr:
    """`heard` for `field(default=heard)`, and any other value as it is."""
    if isinstance(value, ast.Call) and _the_name_referred_to(value.func) in {"field", "Field"}:
        return next((said.value for said in value.keywords if said.arg == "default"), value)

    return value


def _the_function_named(expression: ast.expr, module: str, trees: Mapping[str, ast.Module],
                        seen: frozenset[tuple[str, str]] = frozenset()
                        ) -> ast.FunctionDef | None:
    """The function of the workspace an expression in `module` names - defined at
    the top of it, or imported there, followed to where it is defined - or `None`
    where it names no such thing."""
    dotted = _the_dotted_name_of(expression)

    if dotted is None or (module, dotted) in seen:
        return None

    tree = trees[module]
    defined = next((node for node in tree.body
                    if isinstance(node, ast.FunctionDef) and node.name == dotted), None)

    if defined is not None:
        return defined

    head, dot, rest = dotted.partition(".")
    path, _, name = f"{_where_each_name_is_from(tree).get(head, head)}{dot}{rest}".rpartition(".")
    offered_by = _the_module_at(path, trees)

    return (None if offered_by is None
            else _the_function_named(ast.Name(name), offered_by, trees, seen | {(module, dotted)}))


def _does_nothing(function: ast.FunctionDef | ast.Lambda | None) -> bool:
    """Whether a function's whole body is a constant, an empty value or nothing."""
    if function is None:
        return False

    if isinstance(function, ast.Lambda):
        return _is_empty(function.body)

    return all(
        isinstance(statement, ast.Pass)
        or (isinstance(statement, ast.Expr) and isinstance(statement.value, ast.Constant))
        or (isinstance(statement, ast.Return)
            and (statement.value is None or _is_empty(statement.value)))
        for statement in function.body
    )


def _is_empty(value: ast.expr) -> bool:
    """Whether a value is a constant, or a collection of nothing."""
    match value:
        case ast.Constant():
            return True
        case ast.Tuple(elts=[]) | ast.List(elts=[]) | ast.Dict(keys=[]):
            return True
        case ast.Call(func=ast.Name(id="tuple" | "list" | "dict" | "set" | "frozenset"),
                      args=[], keywords=[]):
            return True
        case _:
            return False


def _is_a_protocol(declared: ast.ClassDef) -> bool:
    """Whether a class is built on `Protocol`, subscripted or not."""
    return any(
        _the_name_referred_to(base.value if isinstance(base, ast.Subscript) else base)
        == "Protocol"
        for base in declared.bases
    )


def _nothing_needed_can_be_left_out() -> None:
    """Refuses what lets a caller forget what it should hand over: a default that does
    nothing, one a port gives, an allowance for a port's that nothing needs any
    more, and a `partial` made in a root. Every one of them is said before the build
    fails.
    """
    modules = _the_shipped_modules()
    sources = {module: path.read_text(encoding="utf-8") for module, path in modules.items()}

    def where(found: list[tuple[str, int, str]]) -> str:
        return "\n".join(f"  {modules[module].relative_to(REPOSITORY).as_posix()}:{line} {said}"
                         for module, line, said in found)

    idle = the_defaults_that_do_nothing(sources)
    given = the_defaults_a_port_gives(sources)
    stale = the_stale_port_defaults(sources)
    unchecked = the_partials_made_in_a_root(sources)

    if idle:
        print(f"these {len(idle)} default to a function that does nothing:\n"
              f"{where(idle)}\n"
              "Require it, and let the caller that means nothing say so.",
              file=sys.stderr)

    if given:
        print(f"these {len(given)} are given a default by a port:\n"
              f"{where(given)}\n"
              "Require it, or say in `LEFT_TO_THE_PORT` in scripts/guard_layering.py what "
              "takes its place when it is left out.",
              file=sys.stderr)

    if stale:
        print("these may be given a default by a port, and are given none:\n"
              + "\n".join(f"  {parameter}" for parameter in stale)
              + "\nTake them out of `LEFT_TO_THE_PORT` in scripts/guard_layering.py.",
              file=sys.stderr)

    if unchecked:
        print(f"these {len(unchecked)} make a `partial` in a root:\n"
              f"{where(unchecked)}\n"
              "Write a lambda: mypy checks the call it makes, and says nothing of an argument "
              "a `partial` leaves out.",
              file=sys.stderr)

    if idle or given or stale or unchecked:
        sys.exit(1)


def the_roots_reading_the_clock_late(sources: Mapping[str, str]) -> list[str]:
    """Every root whose entry point does anything before it asks for the clock,
    by module.

    A root is a module under `apps` that defines `main`; its docstring aside,
    the first thing `main` does is call `the_clock`. Empty where every root asks
    first.
    """
    late: list[str] = []

    for module, tree in _the_trees_of(
        {module: source for module, source in sources.items() if _is_within(module, {APPS})}
    ).items():
        for node in getattr(tree, "body", []):
            if not (isinstance(node, ast.FunctionDef) and node.name == ENTRY_POINT):
                continue

            body = node.body[1:] if ast.get_docstring(node) is not None else node.body
            first = body[0] if body else None

            if not (isinstance(first, ast.Expr) and isinstance(first.value, ast.Call)
                    and _the_name_referred_to(first.value.func) == THE_CLOCK):
                late.append(module)

    return sorted(late)


def _every_root_reads_the_clock_first() -> None:
    """Refuses a root whose `main` does anything before it asks for the clock."""
    modules = _the_shipped_modules()
    late = the_roots_reading_the_clock_late(
        {module: path.read_text(encoding="utf-8")
         for module, path in modules.items() if _is_within(module, {APPS})}
    )

    if late:
        print(
            "these roots do something before they ask for the clock:\n"
            + "\n".join(f"  {modules[module].relative_to(REPOSITORY).as_posix()}"
                        for module in late)
            + f"\nCall `{THE_CLOCK}()` first thing in `{ENTRY_POINT}`.",
            file=sys.stderr
        )
        sys.exit(1)


def main() -> None:
    """Checks the graph is whole, every package has its entry in the map and is
    reached through its doors, the suites behave, no repository commits, every
    vendor's SDK is spoken by its adapter alone and its name named by it alone,
    the database's driver by the store alone,
    no port carries its vendor's shape unexplained, the kernel installs its own
    two third parties alone, the walk reaches no unfenced store, only the walk
    admits, only the write tier writes, every root imports what its process
    installs, each vendor's client is installed with its adapter alone and each
    package that holds an adapter keeps its port - reported, not yet refused -
    only a root reads the environment and every environment variable
    is declared by one settings class alone, by a name it can work out, nothing
    takes a lost run for a failure, every variable the configuration names is
    declared by a settings class, no caller can forget what it should hand over,
    each adapter is chosen in one place, every process that reaches the database
    waits for it and every root asks for the clock first - then runs every contract.

    Those are checked before import-linter rather than after, because
    import-linter exits the process with its own status and anything after it
    would never run.

    import-linter's report goes to stdout as it writes it - the whole value of a
    broken contract is the chain of imports it prints, and a wrapper that
    summarised that would be a wrapper hiding the answer.
    """
    _say_it_in_utf8()
    _every_package_is_this_checkouts()
    _every_module_is_analyzed()
    _every_package_has_an_entry()
    _every_package_is_reached_through_its_doors()
    _the_suites_keep_the_agents_apart(_the_independent_modules())
    _the_suites_keep_to_the_autonomy_contract()
    _no_repository_commits()
    # Built once: it is the whole workspace with every third party in it, and
    # nine rules read it.
    whole = _the_whole_graph()
    _every_vendor_is_spoken_by_its_adapter_alone(whole)
    _the_driver_is_spoken_to_by_the_store_alone(whole)
    _every_vendor_is_named_by_its_adapter_alone()
    _no_port_carries_its_vendor_s_shape()
    _the_kernel_installs_its_own_alone(whole)
    _the_walk_reaches_no_store_the_fence_cannot_reach(whole, _the_walk())
    _only_the_walk_admits()
    _only_the_write_tier_writes()
    _every_root_imports_what_its_process_installs(whole)
    _each_client_is_installed_with_its_adapter(whole)
    _only_a_root_reads_the_environment()
    _every_variable_is_declared_once()
    _nothing_takes_a_lost_run_for_a_failure()
    _every_configured_variable_is_declared()
    _nothing_needed_can_be_left_out()
    _an_adapter_is_chosen_in_one_place(whole)
    _every_process_waits_for_the_database(whole)
    _every_root_reads_the_clock_first()
    # This repository's contracts by path: left to find its own, import-linter
    # reads the working directory's. With the packages already shown to be this
    # checkout's, the code and the contracts are then one checkout's.
    sys.exit(lint_imports_command.main(args=["--config", str(CONFIGURATION),
                                             *sys.argv[1:]]))


if __name__ == "__main__":
    main()

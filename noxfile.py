import argparse
import contextlib
import ctypes
import enum
import functools
import hashlib
import json
import os
import random
import signal
import socket
import ssl
import subprocess
import sys
import tempfile
import time
import tomllib
import urllib.error
import urllib.parse
import urllib.request
import uuid
from collections.abc import Callable, Collection, Mapping
from dataclasses import dataclass
from pathlib import Path
from types import FrameType
from typing import IO, Any, Final, Protocol

import nox
from packaging.requirements import Requirement
from packaging.utils import canonicalize_name

# fixes warning message:
#    warning: `VIRTUAL_ENV=.nox/e2e` does not match the project environment
#    path `.venv` and will be ignored
#
# every session dispatches real work `uv run ...`, which manages its own
# environment (the project's `.venv`) - nox's own per-session venv is never
# used, so skip creating it entirely.
nox.options.default_venv_backend = "none"


def _a_session(name: str | None = None) -> Callable[[Callable[..., None]], object]:
    """`nox.session`, for a session that leaves the environment as it found it.

    Every session in one invocation runs in one process, and a session sets its
    stack's settings on that process's environment so that what it starts
    inherits them. Left there, they are the next session's: `integration`
    followed by `e2e_replay` started the replay's model double on the port
    `integration` had chosen for its own, and brought the replay's containers up
    under `integration`'s project. So whatever a session changed is put back
    when it ends, however it ends.

    Every session is declared through this rather than `nox.session`, so a
    session added later cannot forget to. Applied above `nox.parametrize`, whose
    parameters the wrapper carries through.
    """
    def register(run: Callable[..., None]) -> object:
        @functools.wraps(run)
        def leaving_the_environment_as_it_found_it(*args: Any, **kwargs: Any) -> None:
            found = dict(os.environ)
            try:
                run(*args, **kwargs)
            finally:
                os.environ.clear()
                os.environ.update(found)

        return nox.session(name=name)(leaving_the_environment_as_it_found_it)

    return register


# The two trees the workspace's members live in: what ships, and what the
# suites run on.
_WORKSPACE_TREES: Final = ("modules", "test_support")


def _discover_suites() -> dict[str, str]:
    """
    Every workspace member with a suite of its own, by name, and where its suite is.

    A member is a subdirectory of `modules/` or `test_support/` holding a
    `pyproject.toml`, and it has a suite when it holds a `tests/` directory too.
    Every member of `modules/` does, and no member of `test_support/` does
    today: a double is held by its contract against the party it stands in
    for, not by a suite of its own. One without a `tests/` is left out by that
    alone - which pytest needs, since a `tests/` path that does not exist is a
    non-zero exit.
    """
    return {
        member.name: f"{member.parent.name}/{member.name}/tests"
        for member in _member_directories()
        if (member / "tests").is_dir()
    }


def _member_directories() -> list[Path]:
    """Every workspace member's directory: a subdirectory of `modules/` or
    `test_support/` holding a `pyproject.toml`."""
    root = Path(__file__).parent

    return [
        member
        for tree in _WORKSPACE_TREES
        if (root / tree).is_dir()
        for member in (root / tree).iterdir()
        if (member / "pyproject.toml").exists()
    ]


_SUITES: Final = _discover_suites()
MODULES: list[str] = sorted(_SUITES)

# The `pyproject.toml` keys a member's name and requirements are read from:
# PEP 621's table and lists, and PEP 735's groups.
_PROJECT_TABLE: Final = "project"
_NAME_KEY: Final = "name"
_DEPENDENCIES_KEY: Final = "dependencies"
_OPTIONAL_DEPENDENCIES_KEY: Final = "optional-dependencies"
_DEPENDENCY_GROUPS_TABLE: Final = "dependency-groups"


def _members() -> dict[str, dict[str, Any]]:
    """Every workspace member's `pyproject.toml`, by the member's directory name."""
    return {
        member.name: tomllib.loads((member / "pyproject.toml").read_text(encoding="utf-8"))
        for member in _member_directories()
    }


def _named(requirement: str) -> tuple[str, list[str]]:
    """A requirement's canonical distribution name and the extras it asks for,
    as uv compares them (PEP 503, PEP 685) - `argus-apps [read_mcp]>=1` is
    `("argus-apps", ["read-mcp"])`. PEP 508 is read by packaging, the parser
    pip vendors, not by hand: its grammar has forms a split on stops misreads."""
    parsed = Requirement(requirement)

    extras: list[str] = sorted(canonicalize_name(extra) for extra in parsed.extras)

    return canonicalize_name(parsed.name), extras


def with_dependents(changed: Collection[str]) -> list[str]:
    """
    The modules with a suite whose result a change to `changed` can move: the
    changed ones, and every one that depends on one of them, however far down.

    A suite runs against every member it installs - its runtime dependencies,
    each extra it asks for, and its dependency groups, which is where a
    client's suite installs the server it drives - so each of those is an
    edge, followed through the extras a requirement names. Testing only the
    modules a push touches would let a change to shared code break a suite
    that runs on it, on a push whose CI is green.
    """
    members = _members()
    by_distribution: dict[str, str] = {
        canonicalize_name(project[_PROJECT_TABLE][_NAME_KEY]): name
        for name, project in members.items()
    }

    def followed(requirements: list[str], found: set[tuple[str, str]]) -> None:
        """Adds each member `requirements` reach, with each extra it is
        installed with, to `found` - a member is followed once per extra, so
        a cycle through an extra ends."""
        for requirement in requirements:
            distribution, wanted = _named(requirement)
            if distribution not in by_distribution:
                continue
            member = by_distribution[distribution]
            project = members[member][_PROJECT_TABLE]
            optional: dict[str, list[str]] = {
                canonicalize_name(extra): listed
                for extra, listed in project.get(_OPTIONAL_DEPENDENCIES_KEY, {}).items()
            }
            for extra in ["", *wanted]:
                if (member, extra) in found:
                    continue
                found.add((member, extra))
                followed(project.get(_DEPENDENCIES_KEY, []) if not extra
                         else optional.get(extra, []), found)

    def everything_a_suite_installs(member: str) -> set[str]:
        """Every member `member`'s suite runs against: what it depends on, and
        what each of its dependency groups does, however far down."""
        project = members[member]
        groups = project.get(_DEPENDENCY_GROUPS_TABLE, {})
        found: set[tuple[str, str]] = set()
        followed([*project[_PROJECT_TABLE].get(_DEPENDENCIES_KEY, []),
                  *(r for group in groups.values() for r in group if isinstance(r, str))],
                 found)
        return {reached for reached, _ in found}

    touched = set(changed)

    return [module for module in MODULES
            if module in touched or everything_a_suite_installs(module) & touched]


# Every value `CODE_SEARCH` takes - `target_repository.CodeSearch`, spelled out
# rather than imported. This file is read before anything is installed, and a
# task runner that cannot list its own sessions until the workspace resolves is
# the one thing that cannot be used to fix a workspace that does not.
#
# The order is the order a sweep of all three runs in, and it is deliberate:
# `grep` is the cheapest stack to bring up - no store, no model to load - so a
# mode-independent breakage is reported minutes before the other two have
# embedded anything.
_SEARCHING_BY_GREP_ALONE: Final = "grep"
# The mode a deployment runs, and so the one a push runs. Named because two
# sessions decide what to collect by comparing against it, and a mode spelled
# twice is a mode that will one day be spelled differently.
_SEARCHING_BOTH_WAYS: Final = "both"
# Retrieval by meaning and nothing else. Named for the reason the two beside it
# are: something decides what to collect by comparing against it now, and a mode
# spelled twice is a mode that will one day be spelled differently.
_SEARCHING_BY_MEANING_ALONE: Final = "meaning"
_CODE_SEARCH_MODES: Final[tuple[str, ...]] = (
    _SEARCHING_BY_GREP_ALONE, _SEARCHING_BY_MEANING_ALONE, _SEARCHING_BOTH_WAYS
)


@_a_session()
def lint(session: nox.Session) -> None:
    """
    Registers `lint` as a nox session, i.e., runnable via `uv run python -m nox -s lint`.
    Runs ruff linter on the entire workspace. A `noqa` is not honoured: a rule is
    switched off in the root pyproject.toml, where every one of them is read together,
    or not at all.
    """
    session.run("uv", "run", "python", "-m", "ruff", "check", "--ignore-noqa", ".", external=True)


@_a_session()
def typecheck(session: nox.Session) -> None:
    """
    Registers `typecheck` as a nox session, i.e., runnable via `uv run python -m nox -s typecheck`.
    Runs mypy --strict (via pyproject.toml's `[tool.mypy]`) on the entire modules/
    directory and on the cross-module suites in tests/. Both, because a test is
    code: the assertions a suite makes about a type are worth as much as the
    type, and a helper that quietly stopped matching what it stands in for is a
    test passing for the wrong reason. And on the paid recorder, the one script
    whose matches over its modes only mypy holds to naming every one of them,
    and on the layering guard's entry point, which its own suite does not import.
    Each module ships a `py.typed`, which is
    what lets a suite outside `modules/` see its types rather than an opaque
    `Any`. Skips gracefully if no modules exist yet. Uses `--all-packages` so
    every workspace member's dependencies are installed regardless of what a prior
    plain `uv sync`/`uv run` happened to resolve (without it, mypy can spuriously
    report "Cannot find implementation or library stub" for a dependency that's
    declared but wasn't actually installed into the shared venv yet).

    Then runs the suite of the mypy plugin `[tool.mypy]` loads
    (`scripts/mypy_model_copy.py`). Here rather than anywhere else because what
    it proves is that this session's check is still a check: a plugin whose hook
    stopped firing leaves mypy green and every `model_copy` update unchecked, and
    only running mypy over a known-bad line says so. The plugin's suite alone:
    the other guards' suites beside it are run by those guards' own sessions,
    for the same reason.
    """
    if not MODULES:
        session.skip("no modules/ yet - nothing to type-check")
    session.run(
        "uv", "run", "--all-packages", "python", "-m", "mypy", "modules",
        "test_support", "tests", "scripts/record_incident.py",
        "scripts/guard_layering.py",
        external=True
    )
    session.run(
        "uv", "run", "--all-packages", "python", "-m", "pytest",
        "tests/scripts/test_mypy_model_copy.py",
        external=True
    )


@_a_session()
@nox.parametrize("module", MODULES)
def test_module(session: nox.Session, module: str) -> None:
    """
    Registers `test_module` as a nox session, parametrized once per discovered module,
    i.e., runnable via `uv run python -m nox -s "test_module(module='<name>')"`
    for one module, or `-s test_module` for all of them. The parametrization
    has to be named: a trailing `-- <name>` becomes `session.posargs`, which
    this session never reads, so it would silently run every module.
    Runs that module's `unit`, `component` and `integration` tests, asking for its own
    declared dependencies and no others (via `uv run --package`). That refuses an
    import the module never declared only where nothing else is installed, as in CI:
    uv removes nothing a developer's `.venv` already holds, so there it passes.
    `component` is in the filter rather than left to `test_all`: a marker a session
    does not select is a marker whose tests quietly never run.

    Runs against a database, a vector store and a cache store of this module's
    own - in this checkout, at ports drawn for this run (`_the_places_for`)
    - so it can run beside `e2e_replay`, beside another module's suite, or
    beside this same suite in another checkout, rather than stop the database
    any of them is using or lose the bind to a store any of them is talking
    to. The fixtures that bring postgres and the stores up inherit this
    environment; none of them is handed one. A server a suite runs itself - a
    double, a fake, an MCP tier - takes a port the operating system hands it,
    and is given none here.
    """
    os.environ.update(_the_places_for(module))
    session.run(
        # Its own declared dependencies, and deliberately not `--all-extras`.
        # Installing every optional dependency would make this pass for the one
        # reason it must not: the extras exist so that a caller who does not
        # reach the store does not install an ONNX runtime, and a suite that
        # takes the lot can no longer tell a module that declared what it
        # imports from one that never did. What a module's tests need, that
        # module's `dev` group names.
        "uv", "run", "--package", f"argus-{module}",
        "python", "-m", "pytest", _SUITES[module],
        "-m", "unit or component or integration", "-v",
        external=True
    )


@_a_session()
def unit(session: nox.Session) -> None:
    """
    Registers `unit` as a nox session, i.e., runnable via `uv run python -m nox -s unit`.
    Runs every `unit` test under `modules/` and `tests/scripts/`, each suite in
    a pytest process of its own - the longest in `_ITS_PARTS` of them - and
    `_UNIT_SUITES_AT_ONCE` processes at a time: the fast answer while working,
    with no container brought up. A suite's output is printed whole as it ends,
    and a failure stops none of the others, so one run says everything that
    broke. Every workspace member's dependencies are installed, so a module that
    imports what it never declared passes here.
    CI's `test_module` is what refuses it, with nothing else installed.
    """
    # Before any suite starts, because none of them installs anything: each is
    # started on the venv's own interpreter.
    session.run("uv", "sync", "--all-packages", external=True, silent=True)
    _every_suite_passed(session, _UNIT, _UNIT_SUITES_AT_ONCE, stop_at_first_failure=False)


@_a_session()
def test_all(session: nox.Session) -> None:
    """
    Registers `test_all` as a nox session, i.e., runnable via
    `uv run python -m nox -s test_all` (fail-fast, default), or with
    `-- --ci` / `-- --aggregate` appended to continue past failures and
    report every failure at the end. `-- --workers N` runs at most N suites at
    once; the default is the machine's CPU count.
    Runs every discovered module's full test suite, each in a process of its
    own and up to `--workers` of them at once. A suite's output is held until
    it finishes and then printed whole, under one line naming the module,
    whether it passed and how many seconds it took, so two suites never
    interleave; one summary line closes the run. Fail-fast starts nothing new
    once a suite fails, stops the ones still running, removes the containers
    they would have stopped themselves, and fails naming the module - fast
    local feedback. --ci mode runs every module regardless of earlier
    failures, then fails the session listing every module that failed -
    full-picture visibility, intended for CI.

    Concurrent because no two suites share anything: each runs under the
    compose project `test_module` gives that module, with its database and
    stores on ports no suite still running was handed, and every server it runs
    itself on a port the operating system hands it, so none binds another's
    port or stops another's containers. `test_all` and `test_module` for the
    same module cannot run at once: they are the same suite under one project,
    and the first to finish stops the other's containers.
    """
    options = _test_all_options(session.posargs)
    _every_suite_passed(session, _TEST_ALL, options.workers,
                        stop_at_first_failure=not options.keep_going)


# The flags `test_all` reads after `--`. Named because the docstring, the
# parser and anyone scripting a CI step all spell them. The two that mean the
# same thing are both kept because the session has always taken both, and the
# nightly spells it `--ci`.
_WORKERS_FLAG: Final = "--workers"
_CI_FLAG: Final = "--ci"
_AGGREGATE_FLAG: Final = "--aggregate"

# How often `test_all` looks at the suites it is running. Short, because a
# finished suite is a free worker standing idle until it is noticed.
_SECONDS_BETWEEN_SUITE_LOOKS: Final = 0.5


class _Verdict(enum.Enum):
    """What became of one module's suite in a `test_all` run, as its header says it."""

    PASSED = "passed"
    FAILED = "failed"
    # Stopped by a failure elsewhere before it finished: no verdict of its own,
    # and a log ending mid-run must not be read as a second failure.
    STOPPED = "stopped without a verdict"


@dataclass(frozen=True)
class _TestAllOptions:
    """What `test_all` was asked for after `--`."""

    workers: int
    keep_going: bool


@dataclass(frozen=True)
class _RunningSuite:
    """One suite in flight: its process, where its output is going, when it
    started, and the ports its database and stores were handed - none, for a
    suite that starts no container."""

    suite: str
    process: subprocess.Popen[bytes]
    output: IO[bytes]
    started: float
    ports: frozenset[str]


class _StartsASuite(Protocol):
    """Starts one suite by name, its output captured to `output` and its ports
    none of `besides`."""

    def __call__(self, suite: str, output: IO[bytes], besides: Collection[str], /
                 ) -> _RunningSuite: ...


@dataclass(frozen=True)
class _Suites:
    """The suites one session runs side by side, and how it starts one."""

    session: str
    names: list[str]
    start: _StartsASuite


def _a_positive_count(text: str) -> int:
    """`--workers`' value, refused unless it is a whole number of at least one -
    zero workers is a run that waits forever on nothing."""
    try:
        count = int(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"not a whole number: {text}") from None

    if count < 1:
        raise argparse.ArgumentTypeError(f"needs at least one worker, not {count}")

    return count


def _test_all_options(posargs: list[str]) -> _TestAllOptions:
    """Reads `test_all`'s flags. An unknown one is refused rather than ignored:
    a misspelled `--aggregate` would otherwise be a fail-fast run that looked
    like a full one."""
    parser = argparse.ArgumentParser(prog="nox -s test_all --")
    parser.add_argument(_WORKERS_FLAG, type=_a_positive_count, default=os.cpu_count() or 1)
    parser.add_argument(_CI_FLAG, action="store_true")
    parser.add_argument(_AGGREGATE_FLAG, action="store_true")
    parsed = parser.parse_args(posargs)

    return _TestAllOptions(workers=parsed.workers, keep_going=parsed.ci or parsed.aggregate)


def _start_suite(module: str, output: IO[bytes], besides: Collection[str]) -> _RunningSuite:
    """Starts one module's suite, its output captured to `output`.

    The command is the one a serial run made: the module's own declared
    dependencies (`uv run --package`) and every marker its suite holds. The
    environment is `test_module`'s for that module, its ports none of
    `besides` - the ones the suites already running were handed. A file rather
    than a pipe, because a pipe nobody reads until the end fills, and a suite
    blocked writing to it never ends.
    """
    places = _the_places_for(module, besides)
    process = _start_process(
        ["uv", "run", "--package", f"argus-{module}",
         "python", "-m", "pytest", _SUITES[module], "-v"],
        env=places,
        output=output
    )
    return _RunningSuite(
        module, process, output, time.monotonic(),
        frozenset({places["ARGUS_POSTGRES_PORT"], places["ARGUS_QDRANT_PORT"],
                   places["ARGUS_REDIS_PORT"]})
    )


def _start_unit_suite(suite: str,
                      output: IO[bytes],
                      dont_care_besides: Collection[str]) -> _RunningSuite:
    """Starts the `unit` tests of one module, of one part of the longest
    (`_THE_LONGEST_IN_PARTS`), or of `tests/scripts`, their output captured to
    `output`. They bring no container up, so they are handed no port."""
    part = _THE_LONGEST_IN_PARTS.get(suite)
    whole = suite if part is None else _THE_LONGEST_UNIT_SUITE
    its_share = [] if part is None else ["--splits", str(_ITS_PARTS), "--group", str(part),
                                         "--splitting-algorithm", "least_duration"]
    process = _start_process(
        [_venv_python_binary(), "-m", "pytest", _SUITES.get(whole, whole), "-m", "unit", "-q",
         *its_share],
        output=output
    )

    return _RunningSuite(suite, process, output, time.monotonic(), frozenset())


def _report(suite: _RunningSuite, verdict: _Verdict) -> None:
    """Prints one suite's header and, unless it was stopped, its output whole.

    The bytes as the suite wrote them, straight to stdout's buffer: they are
    UTF-8 already, and decoding them only to encode them again is one more
    place a character can fail to survive.
    """
    print(f"===== {suite.suite}: {verdict.value} in "
          f"{time.monotonic() - suite.started:.1f}s =====", flush=True)

    if verdict is not _Verdict.STOPPED:
        suite.output.seek(0)
        sys.stdout.buffer.write(suite.output.read())
        sys.stdout.buffer.flush()


def _the_finished(running: list[_RunningSuite]) -> list[_RunningSuite]:
    """The suites that have exited, taken out of `running`."""
    finished = [suite for suite in running if suite.process.poll() is not None]

    for suite in finished:
        running.remove(suite)

    return finished


def _every_suite_passed(session: nox.Session,
                        suites: _Suites,
                        workers: int,
                        *, stop_at_first_failure: bool) -> None:
    """Runs `suites`, prints the line that closes the run, and fails the session
    naming each one that failed."""
    started = time.monotonic()
    verdicts = _run_every_suite(suites, workers, stop_at_first_failure=stop_at_first_failure)
    print(_the_summary(suites, verdicts, time.monotonic() - started), flush=True)
    failed = [suite for suite, verdict in verdicts.items() if verdict is _Verdict.FAILED]

    if failed:
        session.error(f"Failed modules: {', '.join(failed)}")


def _run_every_suite(suites: _Suites,
                     workers: int,
                     *, stop_at_first_failure: bool) -> dict[str, _Verdict]:
    """Runs every one of `suites`, at most `workers` at once, and says what
    became of each one that started.

    Stopping on a failure starts nothing further and stops what is running. A
    stopped suite never reaches its own teardown, so the containers it brought
    up are removed here - `down -v`, for `_clean_up_after`'s reason. In a
    `finally`, so an interrupted run does the same. Each suite's output file
    lives until the run ends, closed with the rest whichever way it ends.
    """
    waiting = list(suites.names)
    running: list[_RunningSuite] = []
    verdicts: dict[str, _Verdict] = {}

    with contextlib.ExitStack() as outputs:
        try:
            while waiting or running:
                while waiting and len(running) < workers:
                    output = outputs.enter_context(tempfile.TemporaryFile())
                    handed_out = {port for each in running for port in each.ports}
                    suite = suites.start(waiting.pop(0), output, handed_out)
                    running.append(suite)
                    # Said as it starts, so a suite that never ends is one a
                    # reader can name while the rest are still finishing.
                    print(f"----- {suite.suite}: started -----", flush=True)

                for suite in _the_finished(running):
                    passed = suite.process.returncode == 0
                    verdict = _Verdict.PASSED if passed else _Verdict.FAILED
                    verdicts[suite.suite] = verdict
                    _report(suite, verdict)

                if stop_at_first_failure and _Verdict.FAILED in verdicts.values():
                    return verdicts

                time.sleep(_SECONDS_BETWEEN_SUITE_LOOKS)

            return verdicts
        finally:
            for suite in running:
                _stop_service(suite.process)
                if suite.ports:
                    _remove_the_containers_of(_the_project_of(suite.suite))
                verdicts[suite.suite] = _Verdict.STOPPED
                _report(suite, _Verdict.STOPPED)


def _the_summary(suites: _Suites, verdicts: dict[str, _Verdict], seconds: float) -> str:
    """One line: how many suites came to each verdict, which failed, how many
    never started, and how long the run took."""
    parts = []

    for verdict in _Verdict:
        modules = [module for module, found in verdicts.items() if found is verdict]

        if modules:
            named = f" ({', '.join(modules)})" if verdict is _Verdict.FAILED else ""
            parts.append(f"{len(modules)} {verdict.value}{named}")

    never_started = len(suites.names) - len(verdicts)

    if never_started:
        parts.append(f"{never_started} not started")

    return f"===== {suites.session}: {', '.join(parts)} in {seconds:.1f}s ====="


# The repository's own scripts' tests, the one suite outside `modules/` that is
# all `unit`.
_THE_SCRIPTS_SUITE: Final = "tests/scripts"

_TEST_ALL: Final = _Suites("test_all", MODULES, _start_suite)

# The suite that decides how long `unit` takes, since nearly every case of its
# PDF's prints one. Started first and in parts: whole, or in its place among the
# others, it runs on alone once they are done.
_THE_LONGEST_UNIT_SUITE: Final = "postmortem_rendering"
_ITS_PARTS: Final = 3
_THE_LONGEST_IN_PARTS: Final = {
    f"{_THE_LONGEST_UNIT_SUITE} ({part} of {_ITS_PARTS})": part
    for part in range(1, _ITS_PARTS + 1)
}
_UNIT: Final = _Suites(
    "unit",
    [*_THE_LONGEST_IN_PARTS,
     *(module for module in MODULES if module != _THE_LONGEST_UNIT_SUITE),
     _THE_SCRIPTS_SUITE],
    _start_unit_suite
)

# How many processes `unit` runs at once. Not the machine's CPU count, as
# `test_all` takes: each is another interpreter with the workspace imported.
_UNIT_SUITES_AT_ONCE: Final = 6


@_a_session()
def sweep(session: nox.Session) -> None:
    """
    Registers `sweep` as a nox session, i.e., runnable via
    `uv run python -m nox -s sweep`.
    Runs every free suite at once - `lint`, `typecheck`, the guards,
    `test_all`, `integration` and `e2e_replay` - each in its own process, and
    stops the lot the moment one of them fails.

    They can share a machine because none of them shares infrastructure: each
    brings up a database under a compose project of its own, the databases and
    stores they publish bind ports drawn for them (`integration`'s, and
    `_the_places_for` per module), and every server a suite starts itself
    listens on a port the operating system hands it. A project is not
    enough on its own - it decides whose container a container is, and the
    published port is still the host's
    one address - which is what a vector store on the default 6333 in both
    `test_all` and `e2e_replay` cost before either had a port here.
    Sequentially it would take as long as all of them added together, and
    `e2e_replay` alone is almost all of that, waiting on walks.

    Stopping the rest on the first failure is the point rather than a
    convenience. The answer to "is this branch good" is already known once one
    suite says no, and the rest of `e2e_replay`'s output - most of the sweep's
    time - would bury the thing that actually broke.
    """
    running = {name: _start_service(["-m", "nox", "-s", name, *_SWEEP_ARGUMENTS.get(name, [])])
               for name in _SWEEP}

    try:
        broke = _the_first_to_fail(running)
    finally:
        stopped = _stop_the_rest(running)
        _clean_up_after(stopped)

    if broke is not None:
        session.error(
            f"{broke} failed"
            + (f"; {', '.join(stopped)} stopped without a verdict" if stopped else "")
        )


# The replayed e2e run a push makes, by the id nox generates for it. Spelled
# once because two places have to name the same parametrized session - what a
# sweep starts, and which compose project it has to clean up after - and a
# parametrization named differently in either is a session nox cannot find or a
# stack nothing removes.
_E2E_REPLAY_IN_PRODUCTION_MODE: Final[str] = "e2e_replay(mode='both')"

# What a sweep runs. Every suite that costs nothing and needs no key, as CI runs
# them on a push - which is what makes a green sweep mean something before the
# push rather than after it. `grade_fixes` alone is left out: the push hook
# runs it.
#
# One mode of `e2e_replay`, not three: a sweep answers "is this branch good"
# before a push, and a push runs `both`. The other two modes are the nightly's,
# where three stacks in sequence cost an hour nobody is waiting through.
_SWEEP = ["lint", "typecheck", "guard_layering", "guard_e2e_boundary",
          "guard_module_docstrings", "guard_exports", "guard_written_columns",
          "guard_recordings", "test_all", "integration",
          _E2E_REPLAY_IN_PRODUCTION_MODE]

# How many module suites `test_all` runs at once inside a sweep. Few, because
# `e2e_replay` beside it is the sweep's long pole by ten times and has
# wall-clock waits of its own that load could push past - and `test_all` still
# ends long before it at this width.
_TEST_ALL_WORKERS_IN_A_SWEEP: Final = 4

# What a sweep hands each session after `--`, where it hands anything.
_SWEEP_ARGUMENTS: Final[dict[str, list[str]]] = {
    "test_all": ["--", _WORKERS_FLAG, str(_TEST_ALL_WORKERS_IN_A_SWEEP)]
}

# How often a sweep looks at its children. Long enough that watching is free,
# short enough that a failure stops the others while they still have most of
# their work ahead of them.
_SECONDS_BETWEEN_SWEEP_LOOKS = 2.0


def _the_first_to_fail(running: dict[str, subprocess.Popen[bytes]]) -> str | None:
    """The name of the first suite to exit non-zero, or `None` if all passed.

    Removes each suite from `running` as it finishes, so what is left when this
    returns is exactly what still has to be stopped - and a suite that finished
    on its own is never signalled, which would otherwise report a passing suite
    as killed.
    """
    while running:
        for name, process in list(running.items()):
            if process.poll() is None:
                continue

            del running[name]

            if process.returncode != 0:
                return name

        time.sleep(_SECONDS_BETWEEN_SWEEP_LOOKS)

    return None


def _stop_the_rest(running: dict[str, subprocess.Popen[bytes]]) -> list[str]:
    """Stops whatever is still going, and says what it stopped.

    Named rather than counted, because the distinction matters in the report: a
    suite that was stopped has no verdict, and a log ending mid-run must not be
    read as a second failure.
    """
    for process in running.values():
        _stop_service(process)

    return list(running)


def _clean_up_after(suites: list[str]) -> None:
    """Removes the containers the killed suites never got to remove themselves.

    The other half of the job object, and not something it can do: a job holds
    processes, and a compose container is a child of the docker daemon rather
    than of anything here. Killing the suite that started one leaves it running
    with nothing left that knows about it.

    Only the suites that were stopped. One that finished on its own ran its own
    teardown, and tearing down again would be this function guessing at a state
    it was not there for.

    `down -v` rather than the `stop` a healthy run ends with, because the
    leftovers of a killed run are of unknown state - a schema half-applied, a
    fixture interrupted between two writes - and the next run brings its own
    database up anyway. Failures are reported and not raised: this already runs
    on the way out of a failing sweep, and a cleanup that turned into the
    reported failure would bury the suite that actually broke.
    """
    for suite in suites:
        for project in _SWEEP_PROJECTS.get(suite, ()):
            _remove_the_containers_of(project)


def _remove_the_containers_of(project: str) -> None:
    """`docker compose down -v` for one compose project, complaining rather
    than raising if it fails - see `_clean_up_after` for why. A project with
    nothing in it is removed as quietly as one with something."""
    removed = subprocess.run(
        ["docker", "compose", "-p", project, "down", "-v"],
        capture_output=True, check=False
    )

    if removed.returncode != 0:
        print(f"could not remove the containers [{project}] left behind: "
              f"{removed.stderr.decode(errors='replace').strip()}")


# How a development stack has the schema job apply the schema: by dropping it
# first, which the job refuses unless the environment says the schema may be
# destroyed. Said on each run that asks for it rather than in a `.env`, because
# CI has none - and because a setting a developer's `.env` carried would carry
# into whatever else that `.env` is pointed at.
_DESTROYING_THE_SCHEMA: Final = ("--destroy",)
_THE_SCHEMA_MAY_BE_DESTROYED: Final = {"SCHEMA_MAY_BE_DESTROYED": "true"}


@_a_session()
def schema(session: nox.Session) -> None:
    """
    Registers `schema` as a nox session, i.e., runnable via
    `uv run python -m nox -s schema`.
    Applies Argus's database schema to whatever database the environment names,
    by throwing away what is there and running Alembic's chain to head from
    nothing: the job told to destroy (`--destroy`), with the setting that lets
    it. Destructive, and for a development database alone: while revision `001`
    is the whole chain it is edited in place, so an edit to it reaches a
    database only by replacing it. The drop goes when the first `002` lands. A
    deployment that keeps its data runs the job bare, which drops nothing.

    A wrapper around `python -m apps.schema` rather than the job itself.
    The e2e stack applies the schema too, as does anyone with a bare checkout
    and a postgres container, and only some of those are nox.
    """
    session.run("uv", "run", "python", "-m", "apps.schema", *_DESTROYING_THE_SCHEMA,
                env=_THE_SCHEMA_MAY_BE_DESTROYED, external=True)


@_a_session()
def index(session: nox.Session) -> None:
    """
    Registers `index` as a nox session, i.e., runnable via
    `uv run python -m nox -s index`.
    Runs the loop that keeps the index of the Target Service's source
    describing what is deployed: every pass compares the commit the stored
    passages were built from with the commit the repository is at, and closes
    the gap. It runs until killed, and most of its passes find nothing to do.

    Needs postgres and Qdrant up, and reaches GitHub. The first pass on an
    empty store is the backfill and is the slow one - it reads the repository
    whole and embeds every passage; the passes after it embed only what
    changed, because a passage's id is derived from where it is and what it
    embeds.

    A session rather than only a compose service, because an index is the one
    piece of Argus somebody wants to build against a local checkout without
    bringing a stack up.
    """
    session.run(
        "uv", "run", "python", "-m", "apps.indexer", external=True
    )


@_a_session()
def guard_layering(session: nox.Session) -> None:
    """
    Registers `guard_layering` as a nox session, i.e., runnable via
    `uv run python -m nox -s guard_layering`.
    Fails if a module imports something its layer may not know about, or a
    package's modules import one another in a circle, per the import-linter
    contracts in the root `pyproject.toml`: no cycle among the siblings inside
    any package, the kernel depends on nothing here, each contract package knows
    the kernel and the contracts it is made of and nothing else, the chat
    platform and telemetry know only the kernel, the incident record knows only
    the kernel, the events, the contracts, the rates and the database, long-term
    memory holds records rather than reading the incident record, the
    postmortem's rendering
    works from values it is handed, the pages and the webhooks are served
    without installing an agent, the webhooks without a page or the PDF,
    `apps` is the only importer of an adapter, of a tier's client or
    server, of telemetry and of a root, only what carries a call to a tier
    imports the transport, the vector store's writing side is chosen in one module and given to
    two roots alone, no root reaches another, the walk writes to no store the fence cannot
    reach, and no agent knows another agent.

    It also holds the suites to the last of those, which the contracts cannot:
    import-linter analyzes the packages named in `root_packages`, and a test
    package is not one of them - which is how one agent's suite came to build
    a double out of another agent's code while every contract held. And it
    holds source and suites alike to each package's doors - its `__init__` and
    the modules `THE_DOORS` lists with why - and every package to an entry in
    `docs/workspace-map.md`. And it
    holds the walk to the SDK half of its own contract: no package that walks
    an incident reaches a vendor's store the fence cannot reach. And it holds
    every module to a vendor's SDK being imported by that vendor's adapter
    alone - a contract would see a third party only with a setting that is
    global. And it holds who makes an admission - the walk, the worker's root
    and the policy itself, and nobody else - and each process's root to the workspace
    packages its own extra of `apps` installs, which no contract can read. And it
    holds a vendor's client to the extra its adapter's package keeps it in, named
    by every process that runs the adapter - and a package that holds an adapter to
    keeping its port, which is how that rule knows it - and every other package's
    extras to the same.

    A guard rather than a note in `CLAUDE.md`, because the note was there while
    `incident_record` depended on an agent - a documented invariant nothing
    checks is one nobody finds out about.

    Then runs the guard's own suite, which builds the import graphs the SDK
    rules are about and asks it what it makes of them. Here, because what it
    proves is that this session's check is still a check: a rule that stopped
    matching passes every build while the import it was written against comes
    back.
    """
    session.run("uv", "run", "python", "-m", "scripts.guard_layering", external=True)
    session.run(
        "uv", "run", "python", "-m", "pytest", "tests/scripts/test_guard_layering.py",
        external=True
    )


@_a_session()
def guard_e2e_boundary(session: nox.Session) -> None:
    """
    Registers `guard_e2e_boundary` as a nox session, i.e., runnable via
    `uv run python -m nox -s guard_e2e_boundary`.
    Fails if any test under modules/*/tests/ carries the `e2e` pytest marker -
    those need the docker-compose stack that only `uv run python -m nox -s e2e`
    brings up, and only for root tests/e2e/. Fails too on a test anywhere in the
    repository that does not carry exactly one tier's marker: `test_module`
    selects by tier, and a test with none is one it passes over.
    """
    session.run("uv", "run", "python", "scripts/guard_e2e_boundary.py", external=True)


@_a_session()
def guard_recordings(session: nox.Session) -> None:
    """
    Registers `guard_recordings` as a nox session, i.e., runnable via
    `uv run python -m nox -s guard_recordings`.
    Fails if a committed recording is of a walk that gave up partway - one that
    never wrote its postmortem, or that started Code-Fix and never finished it.

    Free, and that is the point: what it guards costs a real investigation to
    capture, and the failure it catches is otherwise found by a replayed suite
    running the answers dry in whatever stage happened to be next. That reads
    as an agent bug in a module nobody touched, days later. This reads the JSON
    and says which corpus and which bound, in under a second, on the push that
    committed it.
    """
    session.run("uv", "run", "python", "scripts/guard_recordings.py", external=True)


@_a_session()
def guard_module_docstrings(session: nox.Session) -> None:
    """
    Registers `guard_module_docstrings` as a nox session, i.e., runnable via
    `uv run python -m nox -s guard_module_docstrings`.
    Fails if a module's prose sits below its imports, where it is a no-op
    expression rather than a docstring: `__doc__` stays `None`, and `help()`,
    pydoc and every editor hover show a module that says nothing about itself.

    It asks only that prose already written is readable, never that a module
    write some. Ruff's `D100` is the other question and the wrong one here -
    most modules are a type or two whose own docstrings say everything, and
    demanding a header on each would buy filler.
    """
    session.run("uv", "run", "python", "scripts/guard_module_docstrings.py", external=True)


@_a_session()
def guard_written_columns(session: nox.Session) -> None:
    """
    Registers `guard_written_columns` as a nox session, i.e., runnable via
    `uv run python -m nox -s guard_written_columns`.
    Fails if a column the migration chain declares is set by no INSERT, no
    UPDATE and no DEFAULT anywhere in `modules/*/src`. A column only readers
    know about is always NULL, and nothing in the system can tell that from a
    value that happens to be missing - which is what `action.subject` did for
    the whole of its life, while every test passed on builders that populated
    what production never wrote.

    The static half of a two-part rule. This says a writer exists; the
    per-table tests say a writer ran and the value came back. It has no
    exemption list on purpose, and a statement whose columns it cannot resolve
    fails rather than passes - a guard that waves through what it cannot read
    rebuilds the hole it was written to close.

    Then runs the guard's own suite, over a schema and a source tree it builds:
    the one table it does not look for writers of - a dependency's, as the
    revision names it - is the half of it that could quietly wave through a
    column of Argus's.
    """
    session.run("uv", "run", "python", "scripts/guard_written_columns.py", external=True)
    session.run(
        "uv", "run", "python", "-m", "pytest", "tests/scripts/test_guard_written_columns.py",
        external=True
    )


@_a_session()
def guard_exports(session: nox.Session) -> None:
    """
    Registers `guard_exports` as a nox session, i.e., runnable via
    `uv run python -m nox -s guard_exports`.
    Fails if a package's `__all__` offers a name nothing outside that package
    imports or names in an annotation. A door wider than anyone walks through
    is a door nobody can read: every spare name is a promise somebody may be
    keeping, and the surface a caller actually has becomes unfindable inside
    the list that declares it.

    Annotations count, which is the whole care of it. A type alias or a
    parameter's type is part of the surface by being nameable rather than by
    being called, and a sweep that looked for calls once reported nine names of
    which five were right as they were. A name kept for a caller who has not
    arrived is kept in the script's own list, with the reason beside it.
    """
    session.run("uv", "run", "python", "scripts/guard_exports.py", external=True)


@_a_session()
def guard_compose_demo(session: nox.Session) -> None:
    """
    Registers `guard_compose_demo` as a nox session, i.e., runnable via
    `uv run python -m nox -s guard_compose_demo`.
    Fails if the compose demos have fallen out of step with the stack this file
    runs on the host: a process `_LOCAL_SERVICES` starts that `compose/demo.yml`
    has no service for, a setting whose default, or whose value in `.env.example`,
    is an address on `localhost` that the containers are not given by service name,
    or a process that is not started again, so many times and no more, when it ends
    of a fault.

    The second is the one that cost a walk. On the host every party is
    published on `localhost`, so a default there is right and nothing notices
    it; in a container `localhost` is the container. The read tier's Grafana
    address was such a default, and every alert-rule read was refused while
    the demo came up healthy and walked, wrongly, to the end.
    """
    session.run("uv", "run", "python", "scripts/guard_compose_demo.py", external=True)


@_a_session()
def guard_compose_roles(session: nox.Session) -> None:
    """
    Registers `guard_compose_roles` as a nox session, i.e., runnable via
    `uv run python -m nox -s guard_compose_roles`.
    Fails if a process in the compose demos logs in as anything but its own
    database role: a service of `compose/demo.yml` that runs a process and
    does not say `DATABASE_USER: argus_<process>`, or does not take its password
    from `<PROCESS>_DATABASE_PASSWORD`, or a process the schema job is handed
    no password for under `x-database-logins`.

    Each role is granted only what its process's code does, so a container
    left on the owner's login - the `.env` default every service once shared -
    would run with every grant there is and nothing would refuse it. The schema
    job is the one service that runs as the owner, and the one handed every
    password.
    """
    session.run("uv", "run", "python", "scripts/guard_compose_roles.py", external=True)


@_a_session()
def guard_spec_diagram(session: nox.Session) -> None:
    """
    Registers `guard_spec_diagram` as a nox session, i.e., runnable via
    `uv run python -m nox -s guard_spec_diagram`.
    Fails if a box of Argus in the spec's architecture diagram (section 6) is
    not something the workspace has: a box the table under the diagram names
    nothing for, a package that table names that `modules/` does not have, a
    process `apps` does not start, or a row for a box no longer drawn.

    Prose cannot fail, so a box drawn inside Argus with nothing behind it goes
    unnoticed until somebody reads the drawing against the tree. Only the Argus
    subgraph is held to this: the systems around it, and the production design
    this course project does not build, are not Argus's to have.
    """
    session.run("uv", "run", "python", "scripts/guard_spec_diagram.py", external=True)


@_a_session()
def contract(session: nox.Session) -> None:
    """
    Registers `contract` as a nox session, i.e., runnable via `uv run python -m nox -s contract`.
    Runs the free contract tests: that the Slack double still answers as a real
    workspace does, that the GitHub double still compares two commits and answers
    Argus's other reads as GitHub does, that the Unleash double still answers as
    the shop's own Unleash does, that the PagerDuty, Argo CD, BambooHR and
    Grafana doubles still answer in the shapes each publishes for its API - and the Target
    Service's stand-in at `/bamboohr` beside BambooHR's - and that the Target Service's
    stand-ins at `/prometheus`, `/stripe` and `/frankfurter` still answer the
    adapters as a real Prometheus, a Stripe sandbox and Frankfurter itself do, and
    that `target_service_double` still draws the world the shop itself draws.
    Brings up the Slack and GitHub doubles, the shop's Unleash, and the Target
    Service with a real Prometheus scraping it - one half of each comparison is
    the stand-in. The shop's stand-in is compared in the shop's own environment,
    so that half needs the shop checked out beside this repository, as
    `grade_fixes` does.

    Free, which is the line between this and `paid_contract`. The Slack half
    posts messages somebody can see and skips itself without `SLACK_BOT_TOKEN`
    and a channel; the GitHub half only reads, and skips itself without
    `GITHUB_READ_TOKEN` and `TARGET_REPOSITORIES`; the PagerDuty, Argo CD,
    BambooHR and Grafana halves need no account, only each vendor's published schema - and the Argo
    CD half Kubernetes' too, for the manifests it answers with; the Stripe
    half takes a charge in a sandbox and skips itself without `STRIPE_API_KEY`;
    the Unleash half needs nothing but Docker; the Prometheus half needs nothing
    but Docker either, and waits up to a minute and a half for Prometheus to
    watch a minute end - a rate over a minute needs a minute watched.
    """
    _contract_against(
        session, [_SLACK_DOUBLE, _GITHUB_DOUBLE],
        ["tests/contract/slack", "tests/contract/github", "tests/contract/unleash",
         "tests/contract/pagerduty", "tests/contract/argocd", "tests/contract/bamboohr",
         "tests/contract/grafana",
         "tests/contract/prometheus", "tests/contract/stripe", "tests/contract/frankfurter",
         "tests/contract/target_service"],
        compose_services=("target-service", "prometheus", "unleash")
    )


@_a_session()
def paid_contract(session: nox.Session) -> None:
    """
    Registers `paid_contract` as a nox session, i.e., runnable via
    `uv run python -m nox -s paid_contract`.
    Runs the Anthropic contract tests, which check that the real API still
    behaves as Argus's adapter assumes, and that the Anthropic double still
    answers as that API does. Brings up the double, because one comparison
    sends it a request of its own. Every case asks the real API, and skips
    itself when no key is configured.

    Apart from `contract` because it spends tokens: a run that wanted the free
    parties checked should not have to pay for the model's.
    """
    _contract_against(session, [_ANTHROPIC_DOUBLE], ["tests/contract/anthropic"])


# Its own compose project, so that its teardown takes only what it started. The
# Target Service publishes fixed ports, so a stack already up under the default
# project makes this one fail on the bind - rather than adopting that stack and
# taking it down at the end.
_CONTRACT_PROJECT: Final = ("-p", "argus-contract")


def _by_default(*paths: str) -> list[str]:
    """`paths` as what pytest collects when nothing after `--` names a path -
    a file, or one test in it by node id - and set aside, by pytest, when
    something does.

    Pytest decides, because only pytest knows its own grammar: which argument
    is an option's value (`--deselect x.py::y`, `--splits 2`, `-k fallback`)
    and which a path. Passed as paths, the defaults ran beside the one case
    asked for - the whole suite at its wall clock, and under `eval` at its
    price. A guess here at which argument names a case read an option's value
    as one, dropped the defaults, and left pytest collecting from the
    repository root: every module's suite, and `tests/integration`, which
    empties the stack's own database. A path named outright is never
    `--ignore`d either, so an `--ignore` beside these leaves out only what the
    defaults would have collected.
    """
    return ["-o", f"testpaths={' '.join(paths)}"]


def _contract_against(session: nox.Session,
                      doubles: list[tuple[str, list[str], str]],
                      tests: list[str],
                      compose_services: tuple[str, ...] = ()) -> None:
    """Brings the doubles up, and any containers the real party runs in, then
    runs the tests that compare the stand-ins with the real thing.

    Shared by the two contract sessions so the only difference between them is
    which parties are being checked. `compose_services` is for a real party
    that runs here rather than across the internet. Anything after `--` goes to
    pytest, as everywhere else here.

    Each double listens on a port drawn for this run (`_free_ports`) rather
    than on the one the stack gives it, which is the port a stack already up -
    or another copy of this session, a second checkout's or a WSL run's - is
    listening on. Told to the double and to the
    tests through the setting both read it from (`_PORT_SETTING_OF_DOUBLE`).
    And each is started with a token of its own, so it counts as up only once
    it answers with that token rather than once anything answers there.
    """
    ports = _free_ports(len(doubles))
    where_the_doubles_are = {
        _PORT_SETTING_OF_DOUBLE[name]: port
        for (name, _, _), port in zip(doubles, ports, strict=True)
    }
    started = [_started_with_a_token(where_the_doubles_are) for _ in doubles]
    double_processes = [
        _start_service(module_args, env=env)
        for (_, module_args, _), (env, _) in zip(doubles, started, strict=True)
    ]
    try:
        # Asked by address, as the tests address it (the double's
        # `DEFAULT_BASE_URL`): the port was found free on that address alone.
        for (name, _, _), port, (_, token), double_process in zip(
                doubles, ports, started, double_processes, strict=True):
            _wait_for_http(name, f"http://{_LOOPBACK}:{port}/health", double_process,
                           token=token)
        if compose_services:
            session.run(
                "docker", "compose", *_CONTRACT_PROJECT, "up", "-d", "--wait", "--build",
                *compose_services, external=True
            )
        session.run(
            "uv", "run", "python", "-m", "pytest", *_by_default(*tests), "-v",
            *session.posargs, external=True,
            env={**_THE_TARGET_ENVIRONMENTS_ADDRESSES, **where_the_doubles_are}
        )
    finally:
        for double_process in double_processes:
            _stop_service(double_process)
        if compose_services:
            session.run(
                "docker", "compose", *_CONTRACT_PROJECT, "down", "-v", external=True
            )


# The write tier refuses to start until it is told where the flags and the platform
# are, and the suite asks the tier started for it about neither: a case that does
# starts one of its own. Addresses nothing can answer at, so none of it reaches a
# stack that is up beside the suite.
_NO_PROVIDER_AND_NO_PLATFORM: Final = {
    "UNLEASH_BASE_URL": "http://no-flag-provider.invalid",
    "UNLEASH_FRONTEND_TOKEN": "nothing-reads-this",
    "ARGOCD_BASE_URL": "http://no-deployment-platform.invalid"
}


@_a_session()
def integration(session: nox.Session) -> None:
    """
    Registers `integration` as a nox session, i.e., runnable via
    `uv run python -m nox -s integration`.
    Runs the cross-module tests in root `tests/integration/`, with the Anthropic
    double up so the real LLM adapter is exercised end to end against recorded
    responses. Postgres comes up too, with its schema, before the write tier
    below: the tier is an Argus process, and refuses to start on a database
    nobody prepared. The suite's own `conftest.py` adopts it and resets it on
    the way in, as it would one it had started itself.

    Free and keyless by design, which is why it is separate from `e2e` rather
    than a step inside it: every answer is replayed from a stored recording, so
    this runs on every push without a key and without spending a token.

    The GitHub double and the write MCP server come up beside the Anthropic
    double, for the case that follows a fix onto a branch: the write tier is
    a process in production, so a suite that called its functions in-process
    would be skipping the transport the fix travels over. Both are pointed at
    each other here and at nothing real - a pull request opened against GitHub
    is numbered out of a counter that never goes back.

    Its database is its own - this checkout's compose project
    (`_INTEGRATION_PROJECT`) - and it, its doubles and its write tier listen
    on ports drawn for this run (`_free_ports`), so this can
    run beside an `e2e` or `e2e_replay` session rather than behind it - and
    beside another copy of itself, a second checkout's or a WSL run's, without
    either suite reaching the other's servers or resetting the other's
    database. Set on this process's environment rather than passed to each
    call, because the fixture that starts postgres, and the doubles' own
    modules that the tests read their addresses from, cannot be handed an
    environment of their own - they inherit this one.
    """
    anthropic_double_port, github_double_port, write_mcp_port, postgres_port = _free_ports(4)
    anthropic_double_at = f"http://{_LOOPBACK}:{anthropic_double_port}"
    github_double_at = f"http://{_LOOPBACK}:{github_double_port}"
    os.environ.update(_a_suites_database(_INTEGRATION_PROJECT, postgres_port) | {
        "ANTHROPIC_DOUBLE_PORT": anthropic_double_port,
        # By address, as every port here is addressed: found free on it, and a
        # name resolving to IPv6 first would reach whatever holds the number on
        # `[::1]` before it reached the tier.
        "WRITE_MCP_HOST": _LOOPBACK,
        "WRITE_MCP_PORT": write_mcp_port,
        "GITHUB_DOUBLE_PORT": github_double_port
    })
    github_at_the_double = _GITHUB_AT_THE_DOUBLE | {"GITHUB_API_URL": github_double_at}
    # Started in order and stopped in reverse, every one of them whatever the
    # suite did: a host process outliving its run holds its port.
    services: list[subprocess.Popen[bytes]] = []
    try:
        name, _, _ = _ANTHROPIC_DOUBLE
        env, token = _started_with_a_token()
        services.append(_start_service(
            ["-m", "uvicorn", "anthropic_double.server:app",
             "--port", anthropic_double_port], env=env))
        _wait_for_http(name, f"{anthropic_double_at}/health", services[-1], token=token)

        name, module_args, _ = _GITHUB_DOUBLE
        env, token = _started_with_a_token()
        services.append(_start_service(module_args, env=env))
        _wait_for_http(name, f"{github_double_at}/health", services[-1], token=token)

        # The database and its schema before the write tier, which checks for
        # the schema as it starts - the stack's own order, for the stack's
        # reason. The job runs on the interpreter the tier is started with, so
        # the two cannot find different installs.
        session.run("docker", "compose", "up", "-d", "--wait", "postgres", external=True)
        session.run(_venv_python_binary(), "-m", "apps.schema", *_DESTROYING_THE_SCHEMA,
                    env=_THE_SCHEMA_MAY_BE_DESTROYED, external=True)

        services.append(_start_service(["-m", "apps.write_mcp"],
                                       env=_NO_PROVIDER_AND_NO_PLATFORM | github_at_the_double))
        _wait_for_http("write_mcp", f"http://{_LOOPBACK}:{write_mcp_port}/mcp", services[-1])

        session.run(
            "uv", "run", "python", "-m", "pytest", "tests/integration", "-v",
            external=True,
            # Said here rather than left to a developer's `.env`, which is what
            # "keyless by design" has to mean: a machine holding neither
            # variable would otherwise build a client against the real API and
            # fail on a 401, and one holding a real key would *succeed* against
            # it - a suite that spends tokens on a push, silently.
            #
            # The key is a placeholder the double never reads; the SDK simply
            # refuses to construct a client without one. GitHub's settings are
            # the write server's own, so a case reading the branch back
            # addresses the repository the fix was written to.
            env={
                "ANTHROPIC_BASE_URL": anthropic_double_at,
                "ANTHROPIC_API_KEY": "the-double-never-reads-this",
                **github_at_the_double
            }
        )
    finally:
        for service in reversed(services):
            _stop_service(service)

        # Taken down here as well as by the suite, which takes it down only once
        # it ran: a tier that failed to start never reaches it. What postgres
        # depends on is named too, or it outlives the run.
        subprocess.run(["docker", "compose", "down", "postgres", "sim-clock"], check=False)


# The one eval that costs nothing, named here because nothing else tells it
# apart. It lives in `tests/eval` with the paid ones - it scores the model's
# answers, which is what makes it an eval - but the answers are already
# recorded, so it calls no API. A marker of its own would say this more neatly
# and is not worth the drift: the marker list is fixed and every suite in the
# repo is tagged from it.
_THE_FREE_EVAL = "tests/eval/test_recorded_fixes_hold_up.py"


@_a_session()
def grade_fixes(session: nox.Session) -> None:
    """
    Registers `grade_fixes` as a nox session, i.e., runnable via
    `uv run python -m nox -s grade_fixes`.
    Grades the fixes in the recorded corpus by applying each to the Target
    Service and running that service's own tests: the patch's tests alone must
    not pass, and the whole patch must leave `tests/io_shop` green. Code-Fix
    proposes statically and never learns whether its patch works - this is where
    that is found out.

    Free, deterministic and modelless, which is why it is not `eval`. It reads
    recordings that are committed and a repository that is committed, so it runs
    against any past commit and needs no API key. It does need the Target
    Service checked out beside this one, though not clean: each patch is
    graded side by side in a throwaway worktree of the shop's HEAD, so
    nothing the shop tracks, and no uncommitted work in it, is written.
    """
    session.run(
        "uv", "run", "python", "-m", "pytest", *_by_default(_THE_FREE_EVAL), "-v",
        *session.posargs, external=True
    )


@_a_session()
def rehearse_evals(session: nox.Session) -> None:
    """
    Registers `rehearse_evals` as a nox session, i.e., runnable via
    `uv run python -m nox -s rehearse_evals`.
    Runs every case `eval` pays for once against the Anthropic double, each file
    on one prepared answer, and fails where a case ends in anything but a
    verdict - an error, a skip, or a file none of whose cases hold. Says that the
    evals still run, and nothing about the model: whether a case held on a
    prepared answer means nothing.

    Free and keyless, with no container. It runs from a throwaway copy of the
    suites, so no prepared answer joins the samples that were paid for
    (`scripts/rehearse_evals.py`).
    """
    session.run("uv", "run", "python", "scripts/rehearse_evals.py", external=True)


@_a_session(name="eval")
def eval_(session: nox.Session) -> None:
    """
    Registers `eval` as a nox session, i.e., runnable via `uv run python -m nox -s eval`.
    Runs the evals that spend money: fixed evidence against the real model,
    scored as a pass rate over what it concludes and what it chose to read to
    conclude it. These judge the *model*, not Argus's plumbing, so they need a
    real `ANTHROPIC_API_KEY` and spend tokens on every run - a whole tool-use
    investigation per sample - which is why they are their own session and
    never part of `test_all`.

    The free eval in that directory is deselected: it has a session of its own
    (`grade_fixes`), and running it here would bill nobody while making this
    session look slower than it is.

    The function is `eval_` because `eval` is a Python builtin. nox does not
    strip the underscore, so the session name is set explicitly on the
    decorator - otherwise `uv run python -m nox -s eval` would not find it.
    """
    # Anything after `--` goes to pytest, so a batch can cover one case rather
    # than all of them - `-- -k flag_toggled_on` is one case's samples instead
    # of every case's, and batches pool. Without this the argument was silently
    # dropped and the session billed for the whole suite while reporting itself
    # as the case that was asked for, which it did once, at five times the
    # intended price. How many samples a case takes is `EVAL_RUNS_PER_CASE`,
    # read from the environment the session passes through.
    session.run(
        "uv", "run", "python", "-m", "pytest", *_by_default("tests/eval"),
        # No limit on how long a case may run before its stack is printed: one
        # case is several whole investigations by the real model.
        "-o", "faulthandler_timeout=0",
        f"--ignore={_THE_FREE_EVAL}", "-v", *session.posargs, external=True
    )


@_a_session()
def measure_retrieval(session: nox.Session) -> None:
    """
    Registers `measure_retrieval` as a nox session, i.e., runnable via
    `uv run python -m nox -s measure_retrieval`.
    Scores every meaning search in the committed recordings against the live
    index, alongside descriptions this repository has no code for at all, and
    appends what each candidate floor would keep and refuse to
    `measurements/what_a_description_scores.tsv` - with the number of indexed
    passages on every row, that being what changes when more is indexed.

    Free: the embedder runs in this process and Qdrant is local. Needs Qdrant up
    and the index built (`nox -s index -- --once`), and reads its questions out
    of the corpus rather than from a list, so a re-recorded corpus re-measures
    itself.
    """
    session.run(
        "uv", "run", "python", "-m", "scripts.measure_what_a_description_scores",
        *session.posargs, external=True
    )


def _venv_python_binary() -> str:
    """Path to the workspace venv's own Python interpreter - uvicorn is run
    via `-m uvicorn` (not the `uvicorn` console-script entry point, and not
    `uv run uvicorn ...`) so the process this session starts *is* the
    interpreter running uvicorn, not a wrapper that spawns it as a child.
    That wrapper hop is what breaks signal delivery on shutdown (§ below) -
    it also avoids Windows Smart App Control blocking the locally generated,
    unsigned `uvicorn.exe` console-script stub (the interpreter binary itself
    is signed and doesn't get flagged)."""
    venv_bin = "Scripts" if sys.platform == "win32" else "bin"
    exe = "python.exe" if sys.platform == "win32" else "python"
    return str(Path(".venv") / venv_bin / exe)


# A Windows job object's flag for "kill everything in here when the last handle
# to it closes", and the information class that carries it. Spelled out rather
# than imported because Python exposes no job-object API at all - `ctypes` is
# the whole of the binding, and these two numbers are the header file's.
_KILL_ON_JOB_CLOSE: Final = 0x2000
_EXTENDED_LIMIT_INFORMATION: Final = 9

# What is needed to put a process into a job and, having failed, to be able to
# stop it anyway.
_PROCESS_SET_QUOTA: Final = 0x0100
_PROCESS_TERMINATE: Final = 0x0001
# `OpenProcess`'s `bInheritHandle`: no process this one starts is handed a copy
# of the handle.
_NOT_INHERITED: Final = False


class _BasicLimits(ctypes.Structure):
    """`JOBOBJECT_BASIC_LIMIT_INFORMATION`, of which one field is wanted.

    `c_uint32` rather than `wintypes.DWORD` so this module still imports on
    POSIX: `ctypes.wintypes` raises on any other platform, and a noxfile that
    cannot be imported is a repo with no sessions at all.
    """

    _fields_ = [
        ("PerProcessUserTimeLimit", ctypes.c_int64),
        ("PerJobUserTimeLimit", ctypes.c_int64),
        ("LimitFlags", ctypes.c_uint32),
        ("MinimumWorkingSetSize", ctypes.c_size_t),
        ("MaximumWorkingSetSize", ctypes.c_size_t),
        ("ActiveProcessLimit", ctypes.c_uint32),
        ("Affinity", ctypes.c_size_t),
        ("PriorityClass", ctypes.c_uint32),
        ("SchedulingClass", ctypes.c_uint32)
    ]


class _IoCounters(ctypes.Structure):
    """`IO_COUNTERS`, which nothing here reads - it is declared because it sits
    between the two halves of the extended struct that does get written."""

    _fields_ = [
        (name, ctypes.c_uint64)
        for name in (
            "ReadOperationCount", "WriteOperationCount", "OtherOperationCount",
            "ReadTransferCount", "WriteTransferCount", "OtherTransferCount"
        )
    ]


class _ExtendedLimits(ctypes.Structure):
    """`JOBOBJECT_EXTENDED_LIMIT_INFORMATION` - the shape the kill flag is set
    through, whole, because the call is checked against its size."""

    _fields_ = [
        ("BasicLimitInformation", _BasicLimits),
        ("IoInfo", _IoCounters),
        ("ProcessMemoryLimit", ctypes.c_size_t),
        ("JobMemoryLimit", ctypes.c_size_t),
        ("PeakProcessMemoryUsed", ctypes.c_size_t),
        ("PeakJobMemoryUsed", ctypes.c_size_t)
    ]


def _kernel32() -> ctypes.CDLL:
    """`kernel32`, with the calls made here typed and their errors kept.

    Its own instance rather than the shared `ctypes.windll.kernel32`. `restype`
    is set on the library object, so the shared one carries whatever every
    other caller in the process has set on it - and `use_last_error`, which is
    what lets a failure below say more than that it failed, cannot be turned on
    for it at all.

    Both handle-returning calls are typed because the default `restype` is a C
    `int`, which truncates a 64-bit handle. That does not fail where it
    happens: it fails later, as a job or a process that does not exist.
    """
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateJobObjectW.restype = ctypes.c_void_p
    kernel32.OpenProcess.restype = ctypes.c_void_p

    return kernel32


def _nothing_will_stop_them_because(complaint: str) -> None:
    """Says the kill-with-the-parent arrangement failed, and carries on anyway.

    Said rather than raised: this is a guarantee about the abnormal paths, and
    a run refusing to start because it could not arrange its own cleanup would
    have traded a leak for an outage. The ordinary teardown still runs.

    Said at all, though, because this is the one failure with no symptom. A job
    that never took its kill flag, a service that never joined one, a reaper
    that never heard about it - each behaves exactly like the working version
    right up until the run that is killed, and then leaks the whole stack,
    having reported nothing at the point where it could still have been
    understood.
    """
    print(f"[teardown] {complaint}. Services started by this run may outlive "
          "it if it is killed outright.")


def _the_last_windows_error() -> str:
    """What the Win32 call that just failed had to say for itself."""
    return str(ctypes.WinError(ctypes.get_last_error()))


def _a_job_that_kills_what_it_holds() -> int | None:
    """A job object every service this process starts is put into, or `None`
    where there is no such thing.

    Teardown that has to survive a kill cannot live in the process being
    killed. A `finally` runs on the paths Python is still alive for and on no
    others - and the paths that leak are exactly the others: a sweep stopping a
    failing run's siblings, a closed terminal, a second Ctrl+C. A job's handles
    close when the process holding them ends *however* it ends, so the children
    go with it without anything having to run.

    Signals cannot do this job. `CTRL_BREAK_EVENT` reaches a process group, and
    a service started in a group of its own - which is how it is startable at
    all here - is in a different one; a child that installs no handler for it
    dies at `0xC000013A` with no `finally` of its own. A job is not delivered
    to and not handled, so neither applies.

    Windows only, and deliberately not emulated elsewhere: POSIX has no
    primitive a grandchild calling `setsid` cannot leave, and the one caller
    that needs this - `sweep` - is a local tool that CI never runs.
    """
    if sys.platform != "win32":
        return None

    kernel32 = _kernel32()
    job = kernel32.CreateJobObjectW(None, None)

    if not job:
        _nothing_will_stop_them_because(
            f"no job object could be created: {_the_last_windows_error()}"
        )
        return None

    limits = _ExtendedLimits()
    limits.BasicLimitInformation.LimitFlags = _KILL_ON_JOB_CLOSE

    # A job that would not take the flag is not the thing this returns. It
    # would hold every service faithfully and let them all go on living, which
    # is the failure this whole file is about wearing the look of the fix.
    if not kernel32.SetInformationJobObject(
        ctypes.c_void_p(job),
        _EXTENDED_LIMIT_INFORMATION,
        ctypes.byref(limits),
        ctypes.sizeof(limits)
    ):
        _nothing_will_stop_them_because(
            "the job object would not take its kill-on-close flag: "
            f"{_the_last_windows_error()}"
        )
        kernel32.CloseHandle(ctypes.c_void_p(job))
        return None

    return int(job)


# One per nox process, created on import so that it is already there before
# anything is started. Held for the process's lifetime and never closed by
# hand: closing it is what kills the children, so the close that matters is the
# one the operating system does when this process ends.
_CHILD_JOB = _a_job_that_kills_what_it_holds()


def _held_by_this_process(pid: int) -> None:
    """Puts one started service into this process's job, if there is one.

    Complains rather than raises where it cannot - see
    `_nothing_will_stop_them_because` for which way that trade runs, and why
    saying nothing is not the same as not raising.

    Opened by pid rather than through `Popen`'s own handle, which is private to
    it. The two rights asked for are the least that lets a process be adopted
    and, failing that, stopped.
    """
    if _CHILD_JOB is None or sys.platform != "win32":
        return

    kernel32 = _kernel32()
    handle = kernel32.OpenProcess(
        _PROCESS_SET_QUOTA | _PROCESS_TERMINATE, _NOT_INHERITED, pid
    )

    if not handle:
        _nothing_will_stop_them_because(
            f"process [{pid}] could not be opened: {_the_last_windows_error()}"
        )
        return

    try:
        if not kernel32.AssignProcessToJobObject(
            ctypes.c_void_p(_CHILD_JOB), ctypes.c_void_p(handle)
        ):
            _nothing_will_stop_them_because(
                f"process [{pid}] could not be put into the job: "
                f"{_the_last_windows_error()}"
            )
    finally:
        kernel32.CloseHandle(ctypes.c_void_p(handle))


# Where POSIX's half of this lives, and the one thing the reaper needs to be:
# a process this one does not take with it. Started in a session of its own for
# exactly that reason - a signal aimed at this run's process group must not
# reach the thing whose job is to outlive it.
_REAPER_SCRIPT: Final = "scripts/reap_orphans.py"

_REAPER: subprocess.Popen[bytes] | None = None

# Whether starting one has been attempted at all, which is not the same as
# having one. A reaper that could not be started is a complaint worth making
# once; asked again per service, it would be five identical lines burying
# whatever the run was actually doing.
_REAPER_ATTEMPTED = False


def _the_reaper() -> subprocess.Popen[bytes] | None:
    """The process that stops this run's services when this run cannot.

    POSIX's answer to the job object, and the same guarantee: it holds the read
    end of a pipe whose only writer is this process, so it learns that this
    process has ended - however it ended - by reading EOF. See
    `scripts/reap_orphans.py` for why a pipe rather than `PR_SET_PDEATHSIG`,
    which is Linux's alone and would leave a repo with contributors on macOS
    holding a guarantee that quietly does not apply to them.

    One per run, started on first use rather than on import: most sessions
    (`lint`, `typecheck`, `guard_e2e_boundary`) start no service at all, and a
    process spawned to watch nothing is a process to explain.

    `None` on Windows, which has the better mechanism, and `None` again if the
    reaper cannot be started - the complaint is made once, where it can still
    be read, rather than at every service after it.
    """
    global _REAPER, _REAPER_ATTEMPTED

    if sys.platform == "win32" or _REAPER_ATTEMPTED:
        return _REAPER

    _REAPER_ATTEMPTED = True

    try:
        _REAPER = subprocess.Popen(
            [_venv_python_binary(), _REAPER_SCRIPT],
            stdin=subprocess.PIPE,
            start_new_session=True
        )
    except OSError as error:
        _nothing_will_stop_them_because(f"no reaper could be started: {error}")

    return _REAPER


def _told_the_reaper(entry: str) -> None:
    """Passes one line to the reaper, if there is one listening.

    `+<pid>` when a service starts and `-<pid>` when it stops, so that what the
    reaper is left holding at EOF is exactly what this run did not get to stop.
    Flushed on every line: a pipe this run never gets to close is also a pipe
    whose buffer nobody flushes, and a service recorded only in that buffer is
    one the reaper never hears about.
    """
    reaper = _the_reaper()

    if reaper is None or reaper.stdin is None:
        return

    try:
        reaper.stdin.write(f"{entry}\n".encode())
        reaper.stdin.flush()
    except OSError as error:
        _nothing_will_stop_them_because(f"the reaper would not take [{entry}]: {error}")


def _kept_from_outliving_this_process(pid: int) -> None:
    """Arranges for one just-started service to end when this run does.

    Two mechanisms, one per platform family, because the platforms genuinely
    differ: Windows has a job object that kills its members when the last
    handle closes, and POSIX has no such thing but does have a pipe, which
    reaches EOF on exactly the same event. Both are arranged from outside the
    service and need nothing of it.
    """
    if sys.platform == "win32":
        _held_by_this_process(pid)
    else:
        _told_the_reaper(f"+{pid}")


def _start_service(
    module_args: list[str], env: Mapping[str, str | None] | None = None
) -> subprocess.Popen[bytes]:
    """Starts one local service as a child of this session, via the venv's Python.

    How it is started - its process group, its UTF-8, its dying with this run,
    `env` - is `_start_process`'s.
    """
    return _start_process([_venv_python_binary(), *module_args], env)


def _start_process(
    command: list[str],
    env: Mapping[str, str | None] | None = None,
    output: IO[bytes] | None = None
) -> subprocess.Popen[bytes]:
    """Starts one command as a child of this session, stoppable by `_stop_service`.

    `output`, when given, takes the child's stdout and stderr together, in the
    order it wrote them; otherwise the child writes to this session's own.

    CREATE_NEW_PROCESS_GROUP is required on Windows for CTRL_BREAK_EVENT (the
    graceful-shutdown signal `_stop_service` sends) to be deliverable to the
    child at all.

    The child is arranged to die with this process as soon as it exists - into
    a job object on Windows, onto the reaper's list on POSIX - so that it is
    stopped by this run ending even where nothing here gets to stop it. See
    `_kept_from_outliving_this_process`. Arranged after the spawn rather than
    before, because holding it suspended to close that window would be a
    second, larger piece of the same binding; what fits in the gap is the few
    microseconds before a Python interpreter has finished starting.

    `env` overrides settings for *this* service only, which is how one process
    in the stack can be pointed somewhere the others are not - `e2e_replay`
    uses it to aim the worker at the Anthropic double. It is merged into a
    copy of the session's own environment rather than replacing it: a child
    started with only the overrides would lose `PATH`, `SYSTEMROOT` and the
    database URL, and would fail in ways that look nothing like the cause. A
    setting given as `None` is taken away instead, as `session.run` takes it:
    how one process reads `.env` for something the session's environment says
    otherwise.

    Every service writes UTF-8 whatever the machine's codepage is. Argus
    narrates an incident in the model's own words, and a model writes arrows,
    dashes and quotation marks that a Windows ANSI codepage has no encoding
    for - on a Hebrew-locale machine that is `cp1255`. Those words reach a
    stream: the relay logs every line it delivers, and a walk logs what each
    agent concluded. A log call that raises `UnicodeEncodeError` takes down
    whatever was mid-sentence, and it does so on the incidents worth reading.
    The narration is not the place to negotiate with the console: the console
    is set to accept what Argus says.
    """
    creationflags = subprocess.CREATE_NEW_PROCESS_GROUP if sys.platform == "win32" else 0

    process = subprocess.Popen(
        command,
        stdout=output,
        stderr=subprocess.STDOUT if output is not None else None,
        creationflags=creationflags,
        # The POSIX half of the same idea, and the reason both are set here
        # rather than at one call site: a child of its own gets signalled
        # together with everything it spawned. A child that is itself a runner
        # - a nox session driving pytest and docker - survives a signal aimed
        # at it alone, and its grandchildren carry on holding the ports the
        # next run needs.
        start_new_session=sys.platform != "win32",
        # Unbuffered for the same reason it is UTF-8: a child's stdout here is
        # whatever the session inherited, and a redirected session is a file
        # rather than a console - which Python block-buffers at 8KB. A suite
        # that prints a few lines a minute then says nothing for twenty, and a
        # run killed before it flushed says nothing at all.
        env={setting: value
             for setting, value in {**os.environ,
                                    "PYTHONIOENCODING": "utf-8",
                                    "PYTHONUNBUFFERED": "1",
                                    **(env or {})}.items()
             if value is not None}
    )
    _kept_from_outliving_this_process(process.pid)

    return process


def _stop_service(process: subprocess.Popen[bytes], timeout: float = 10.0) -> None:
    """Graceful shutdown via the signal uvicorn's own asyncio server already
    handles - SIGTERM on POSIX, `CTRL_BREAK_EVENT` on Windows (Windows has no
    deliverable SIGTERM equivalent for an arbitrary child process). Falls
    back to a hard kill only if the process hasn't exited within `timeout`.

    Retires the pid from the reaper's list on the way out, which is the half of
    that arrangement without which it would be dangerous. A pid is only unique
    while its process lives; an e2e run lasts twenty minutes, and a reaper still
    holding the number of a service stopped in its first minute would, at the
    end, kill whatever had since been given that number.
    """
    _told_the_reaper(f"-{process.pid}")

    if sys.platform == "win32":
        process.send_signal(signal.CTRL_BREAK_EVENT)
    else:
        # The whole group, not the one process. `terminate()` would reach the
        # child alone, and a child that spawned its own - pytest, docker - would
        # leave them running with nothing left to stop them by.
        os.killpg(os.getpgid(process.pid), signal.SIGTERM)

    try:
        process.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        if sys.platform == "win32":
            process.kill()
        else:
            os.killpg(os.getpgid(process.pid), signal.SIGKILL)

        process.wait()


# The check that a paid run's Target Service is the one Code-Fix will read - a
# script, because the paid compose demo runs it too, from a container.
_THE_UNPUSHED_SHOP_CHECK: Final = Path(__file__).parent / "scripts" / "refuse_an_unpushed_shop.py"


def _refuse_a_target_service_the_model_cannot_see() -> None:
    """Refuses a paid run whose Target Service is not the one Code-Fix will read
    (`scripts/refuse_an_unpushed_shop.py` says why), with the script's reason.

    Only for runs against the real repository. Under the double the repository
    is a fixture the double holds, and nothing about this checkout reaches it.
    """
    checked = subprocess.run(
        [sys.executable, str(_THE_UNPUSHED_SHOP_CHECK)], capture_output=True, text=True
    )

    if checked.returncode != 0:
        raise RuntimeError(checked.stderr.strip() or checked.stdout.strip())


def _refuse_a_stack_that_is_already_up() -> None:
    """Fails before anything is started if a previous stack still holds a port.

    A leaked service is the worst kind of leftover, because nothing downstream
    notices it. `_start_service` launches the replacement, uvicorn dies on the
    bind, and `_wait_for_http` then finds the *old* process listening and calls
    it ready - so the suite runs against code from another checkout and a
    database that has since been dropped and recreated underneath it. Every
    failure that produces points somewhere other than the cause.

    The teardown stops whatever this session started, so this can only trigger
    after a run that was killed outright - a second Ctrl+C, a closed terminal -
    which is exactly when nobody is left to remember it happened.
    """
    for name, _, ready_url in _LOCAL_SERVICES:
        # A service holding no port cannot be found this way. The worker is the
        # one of those, and a leaked one is far less dangerous than a leaked
        # server: it competes for runs through the same claim any second worker
        # does, rather than answering as though it were this run's.
        if ready_url is None:
            continue

        port = urllib.parse.urlparse(ready_url).port
        if port is None:
            raise ValueError(f"[{name}] is ready at {ready_url}, which names no port "
                             f"to check before starting it")

        with socket.socket() as probe:
            probe.settimeout(1.0)
            if probe.connect_ex(("127.0.0.1", port)) != 0:
                continue

        raise RuntimeError(
            f"port {port} is already in use, so [{name}] cannot start - a stack "
            f"from an earlier run is still up. Stop it first: "
            f"{_how_to_free(port)}"
        )


def _how_to_free(port: int) -> str:
    """The command that stops whatever is listening, for the shell the reader
    is actually in.

    Named separately because the refusal above is the one message a contributor
    meets before anything else works, and a Windows one-liner offered to
    somebody on macOS reads as a repo that was never run there.
    """
    if sys.platform == "win32":
        return (f"Get-NetTCPConnection -State Listen -LocalPort {port} | "
                f"ForEach-Object {{ Stop-Process -Id $_.OwningProcess -Force }}")

    return f"lsof -ti tcp:{port} | xargs kill -9"


def _wait_for_http(name: str,
                   url: str,
                   process: subprocess.Popen[bytes],
                   timeout: float = 30.0,
                   token: str | None = None) -> None:
    """Blocks until `url` answers - as the process holding `token`, where one
    is given - or `timeout` elapses.

    `process` is the service waited for. One that has ended will never answer, so
    that is said at once, with its exit code, and whatever answers in its place
    is somebody else.

    With a token, only an answer carrying it counts: a double started with one
    (`_DOUBLE_TOKEN_SETTING`) says it on `/health`, and any other answer on the
    port is somebody else's - another run's double, a WSL run's that
    `wslrelay.exe` forwards to this machine's loopback, or one a killed run left
    behind - while this one may have died on the bind.

    Without one, any HTTP response counts as ready, including an error one -
    `read_mcp`'s `/mcp` rejects a bare GET, and that rejection is itself proof
    the server is listening. Only a connection-level failure means "not up yet".

    A certificate is not checked. The one service answering TLS is the
    PagerDuty double, whose certificate is minted at startup and trusted by
    nothing - and a check here would read every attempt as "not up yet" until
    the timeout said the double never started.
    """
    unverified = ssl.create_default_context()
    unverified.check_hostname = False
    unverified.verify_mode = ssl.CERT_NONE
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        ended_with = process.poll()
        if ended_with is not None:
            raise RuntimeError(
                f"[{name}] ended with exit code [{ended_with}] before it was ready. "
                f"What it said is above."
            )
        try:
            with urllib.request.urlopen(url, timeout=1.0, context=unverified) as answered:
                said = answered.read()
            if token is None or _the_token_in(said) == token:
                return
        except urllib.error.HTTPError:
            if token is None:
                return
        except (urllib.error.URLError, ConnectionError, TimeoutError):
            pass
        time.sleep(0.5)
    raise TimeoutError(f"{name} did not become ready within the timeout")


def _the_token_in(said: bytes) -> str | None:
    """The token a double's `/health` answer carries, or `None` where the
    answer is not one."""
    try:
        answer = json.loads(said)
    except ValueError:
        return None

    token = answer.get(_HEALTH_TOKEN_FIELD) if isinstance(answer, dict) else None

    return token if isinstance(token, str) else None


def _started_with_a_token(
    env: Mapping[str, str | None] | None = None
) -> tuple[dict[str, str | None], str]:
    """`env` with a token of this start's own added under the setting a double
    answers `/health` with, and the token - for `_wait_for_http` to wait for."""
    token = uuid.uuid4().hex

    return {**(env or {}), _DOUBLE_TOKEN_SETTING: token}, token


def _free_ports(how_many: int, besides: Collection[str] = frozenset()) -> list[str]:
    """`how_many` ports nothing was listening on a moment ago, no two
    the same and none of them in `besides`, for services a session starts that
    no stack shares.

    Drawn rather than written here. A written port is shared by every copy of
    a session running at once - a second checkout's, or a WSL run's, whose
    listeners `wslrelay.exe` forwards to this machine's loopback - and
    `_wait_for_http`, which takes any answer as ready, then hands one copy's
    suite the other's server while its own died on the bind. `random.sample`
    draws no port twice, and each is bound here to see that nothing holds it -
    one that cannot be bound is drawn again - and let go at once, so the
    services can bind it.

    Bound on every address a holder may be on (`_HELD_ON`), one after the
    other. On Windows a bind of one address succeeds while another process
    listens on the other, and Docker Desktop publishes a port on all of them -
    so a probe of loopback alone reads another session's published database
    as free. Never both at once: on Linux and macOS the two conflict even in
    one process, and there the wildcard alone already sees both.

    Drawn from `_DRAWN_FROM` rather than asked of the operating system, whose
    answer here is one of its own ephemeral ports. Docker Desktop binds a
    published port inside its Linux VM, whose own outgoing connections take
    ports from 32768 to 60999 - so a port this machine found free can be held
    in the VM, and the service fails to bind it there.

    `besides` is the ports this process has already handed out and whose
    services may not have bound them yet - `test_all`'s, for the suites it
    is running. Nothing is listening on such a port, so it binds here as free,
    and the second suite to bind it would die at setup. A draw that repeats one
    is drawn again.

    Written here rather than imported from the testkit's `a_free_port`, which
    is not necessarily installed when this file is read.
    """
    while True:
        drawn = [str(port) for port in random.sample(_DRAWN_FROM, how_many)]
        if any(port in besides for port in drawn):
            continue

        if all(_nothing_holds(int(port), address)
               for port in drawn for address in _HELD_ON):
            return drawn


def _nothing_holds(port: int, address: str) -> bool:
    """Whether `port` binds on `address` - let go at once."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as asking:
        try:
            asking.bind((address, port))
        except OSError:
            return False

    return True


# Where `_free_ports` draws from: below the 32768-60999 that Docker Desktop's
# Linux VM takes its own outgoing ports from, and above the ports services are
# commonly configured on.
_DRAWN_FROM: Final = range(20_000, 32_768)


# Where a port from `_free_ports` is found free, and so where it is addressed:
# by address rather than by `localhost`, which resolves to IPv6 first and would
# reach a listener holding the same number on `[::1]` before this run's own.
_LOOPBACK: Final = "127.0.0.1"

# Every address a port `_free_ports` draws may already be held on: all of them,
# where Docker Desktop publishes, and loopback, where a double listens.
_HELD_ON: Final = ("0.0.0.0", _LOOPBACK)

# Where a server that containers and this host both ask listens: on every
# interface, IPv6's as well as IPv4's, which is what no host at all says to
# uvicorn. `0.0.0.0` is IPv4's alone, and a client that tries `[::1]` first may
# then wait two seconds on each connection to `localhost` before it tries
# `127.0.0.1` (measured 2026-12-30): twenty on the replay's clock.
_EVERY_INTERFACE: Final = ""


# The services `e2e` runs locally rather than in docker-compose (design.md's
# decision), in start order: name, how to launch it, and the URL that proves
# it is listening. Torn down in reverse.
#
# `anthropic_double` is here for the *integration* tests, which run in the same
# session: they exercise the real adapter against a recorded response, with no
# API key. The e2e tests in the same run still talk to the real Anthropic API -
# nothing points a process of the stack at the double.
# Kept in step with `anthropic_double.server.DEFAULT_BASE_URL` by hand rather
# than imported: this file is read by nox before anything is necessarily
# installed, and a noxfile that fails to import takes every session with it.
# Every double is addressed by `_LOOPBACK`, as each double's own
# `DEFAULT_BASE_URL` addresses it.
_ANTHROPIC_DOUBLE_PORT = "8091"
_ANTHROPIC_DOUBLE_BASE_URL = f"http://{_LOOPBACK}:{_ANTHROPIC_DOUBLE_PORT}"
_SLACK_DOUBLE_PORT = "8094"
_SLACK_DOUBLE_BASE_URL = f"http://{_LOOPBACK}:{_SLACK_DOUBLE_PORT}"
_GITHUB_DOUBLE_PORT = "8096"
_GITHUB_DOUBLE_BASE_URL = f"http://{_LOOPBACK}:{_GITHUB_DOUBLE_PORT}"
# HTTPS, the one double that is: PagerDuty's SDK refuses any other scheme. Its
# certificate names the address as well as `localhost`.
_PAGERDUTY_DOUBLE_PORT = "8097"
_PAGERDUTY_DOUBLE_BASE_URL = f"https://{_LOOPBACK}:{_PAGERDUTY_DOUBLE_PORT}"
# The two tiers, the stack's database and its vector store, at the ports the
# stack states for them (`_THE_STACKS_OWN_PLACES`).
_READ_MCP_PORT = "8090"
_WRITE_MCP_PORT = "8092"
_STACK_POSTGRES_PORT = "5432"
_STACK_QDRANT_PORT = "6333"
# The intent reader's own model double, beside the walk's. A second process rather
# than a second queue in the first: that double answers in the order it was
# seeded, and a person's message classified between two of a walk's turns would hand
# the walk the intent reader's answer and the intent reader the walk's.
_INTENT_ANTHROPIC_DOUBLE_PORT = "8098"
_INTENT_ANTHROPIC_DOUBLE_BASE_URL = f"http://{_LOOPBACK}:{_INTENT_ANTHROPIC_DOUBLE_PORT}"
# The grounding judge's model double, for the intent reader's reason: the judge
# reads each write-up between the writer's own calls, and one queue serving
# both would hand each the other's answers.
_GROUNDING_JUDGE_ANTHROPIC_DOUBLE_PORT = "8088"
_GROUNDING_JUDGE_ANTHROPIC_DOUBLE_BASE_URL = (
    f"http://{_LOOPBACK}:{_GROUNDING_JUDGE_ANTHROPIC_DOUBLE_PORT}"
)

# How many hex digits of `_this_checkouts_mark` a suite's compose project
# carries: enough that two checkouts on one machine never draw the same, short
# enough that a container's name still reads as the suite's.
_CHECKOUT_MARK_LENGTH: Final = 8


def _this_checkouts_mark() -> str:
    """What tells this checkout's suites apart from another's on the same Docker:
    a digest of where the checkout is.

    A suite's containers belong to its compose project, and a project is found
    by name alone - wherever the command naming it was run from. Named only for
    the suite, every checkout of this repository - a second clone, a worktree,
    a WSL clone talking to Docker Desktop's daemon - named the same project:
    `up` adopted the other checkout's running database, the schema reset emptied
    it under the other suite, and the teardown stopped it. Free ports could not
    help, because the project, not the port, is what decides whose container it is.

    The path rather than a name drawn per run, because the project has to be
    found again by a *different* process - the sweep that removes what a
    killed suite left (`_SWEEP_PROJECTS`) - and because a suite ends with `stop`
    rather than `down`, so a name drawn per run would leave a stopped
    container behind per run. Two runs of one suite in one checkout still
    share a project, as they always have: they are the same suite under one
    project (see `test_all`).

    Case-folded where the platform's paths are, so a drive letter spelled
    either way is one checkout.
    """
    where = os.path.normcase(str(Path(__file__).resolve().parent))

    return hashlib.sha256(where.encode()).hexdigest()[:_CHECKOUT_MARK_LENGTH]


_THIS_CHECKOUT: Final = _this_checkouts_mark()


def _a_database_of_its_own(project: str, port: str) -> dict[str, str]:
    """The environment that puts one session's postgres beside the others'.

    A compose project as well as a port, because a project is what owns a
    container: `docker compose up postgres` under the default name adopts - or
    restarts, or stops - whichever database is already running under it rather
    than starting a second one. That is how a module suite finishing its run
    stops the database an `e2e_replay` is halfway through using.

    Both halves of the port, said once. Compose reads `ARGUS_POSTGRES_PORT` for
    the host side of its mapping and `postgres.DatabaseSettings` reads
    `DATABASE_PORT` for where to connect, and a session where those two
    disagree comes up healthy and connects to nothing.
    """
    return {
        "COMPOSE_PROJECT_NAME": project,
        "ARGUS_POSTGRES_PORT": port,
        "DATABASE_PORT": port
    }


# The compose files a suite's `docker compose` reads - a module suite's and
# `integration`'s: the stack's, and the one that puts the suite's database on
# tmpfs. A suite stopped its database with the shutdown checkpoint still
# flushing to a volume, Docker killed it at ten seconds, and the next start's
# crash recovery outlasted `up --wait`. Nothing a suite writes outlives its run
# - each applies the schema afresh on the way in - so there is nothing to flush
# and nothing to recover. Joined as `e2e_replay`'s pair is, for the reason
# given there.
_SUITE_COMPOSE_FILES: Final = os.pathsep.join(["docker-compose.yml", "docker-compose.suites.yml"])


def _a_suites_database(project: str, port: str) -> dict[str, str]:
    """A suite's database - a module suite's or `integration`'s: its own
    project and port, held in memory (`_SUITE_COMPOSE_FILES`)."""
    return _a_database_of_its_own(project, port) | {"COMPOSE_FILE": _SUITE_COMPOSE_FILES}


# `integration`'s compose project: the suite's, in this checkout
# (`_this_checkouts_mark`).
_INTEGRATION_PROJECT: Final = f"argus-integration-{_THIS_CHECKOUT}"

# Where the stack `e2e`, `e2e_replay`, `record` and `stack` bring up lives: its
# compose project, its database, its store, and the port of every process of it
# that reads one from the environment. Stated rather than defaulted, the way
# the other stacks above state theirs - a party left on its default listens
# wherever the environment it inherited says, and that is not only this
# stack's to say. The grounding judge's and the intent reader's doubles are
# given their ports on the command line instead, which is why they are not here.
_THE_STACKS_OWN_PLACES: Final = _a_database_of_its_own("argus", _STACK_POSTGRES_PORT) | {
    "ARGUS_QDRANT_PORT": _STACK_QDRANT_PORT,
    "QDRANT_URL": f"http://localhost:{_STACK_QDRANT_PORT}",
    "READ_MCP_PORT": _READ_MCP_PORT,
    "WRITE_MCP_PORT": _WRITE_MCP_PORT,
    "ANTHROPIC_DOUBLE_PORT": _ANTHROPIC_DOUBLE_PORT,
    "SLACK_DOUBLE_PORT": _SLACK_DOUBLE_PORT,
    "GITHUB_DOUBLE_PORT": _GITHUB_DOUBLE_PORT,
    "PAGERDUTY_DOUBLE_PORT": _PAGERDUTY_DOUBLE_PORT
}


def _the_project_of(module: str) -> str:
    """The compose project one module's suite brings its containers up under:
    the module's, in this checkout (`_this_checkouts_mark`).

    A module rather than the session, because `test_module` is parametrized
    and `test_all` runs every module at once: two suites in flight are two
    processes each bringing postgres up and each stopping it afterwards, and
    under one project the one that finishes first stops the other's.
    """
    return f"argus-module-{module}-{_THIS_CHECKOUT}"


def _the_places_for(module: str, besides: Collection[str] = frozenset()) -> dict[str, str]:
    """One module's own database, vector store and cache store, for one run of
    its suite: its project, and ports drawn for this run (`_free_ports`),
    none of them in `besides` - the ports `test_all` has handed the suites it
    is running.

    Ports drawn rather than written, for `_free_ports`' reason: a written port
    is every checkout's at once, and a WSL run's too through `wslrelay.exe`, so
    the second suite to bind dies on it. With the project this checkout's own,
    a port drawn for two containers is a bind that fails loudly, never a suite
    talking to another's database. A port a process holds on 127.0.0.1 is not
    refused on Windows: the container comes up beside it, and each is still reached
    by its own, because a suite asks `localhost`, which is ::1 first, and a double
    listens on 127.0.0.1 alone and is asked there. One that listened on `localhost`
    would hold ::1 too, and answer a suite in its store's place. Publishing the
    stores on 127.0.0.1 alone would refuse the port, and is not done, because every
    connection to `localhost` then takes two seconds (measured 2026-12-24). Drawn
    when the suite starts rather than once for a whole `test_all`, so the moments
    between finding a port free and docker binding it are a suite's start rather
    than a queue's wait.

    The stores' ports set for every module rather than for the few that open
    one, because which modules those are is a fact about their conftests rather
    than about this file, and a port nobody binds costs nothing. The port
    alone: every conftest that wants a store derives its URL from it and falls
    back to the compose file's default, so a port published here and not read
    there would move the container and leave the client talking to whatever
    else holds the default.
    """
    database_port, store_port, cache_port = _free_ports(3, besides)

    return _a_suites_database(_the_project_of(module), database_port) | {
        "ARGUS_QDRANT_PORT": store_port,
        "ARGUS_REDIS_PORT": cache_port
    }


# The compose projects each swept suite's containers can be under, for the
# three that have any - `test_all` every module's, since it runs them all at
# once and any of them may have been mid-run when it was killed. Read only when
# a suite had to be killed: it is what lets the sweep finish a teardown that
# never ran, and the reason a suite's projects have to be stated somewhere a
# *different* process can find them - which is why they are named for the
# checkout rather than for the run.
_SWEEP_PROJECTS: Final[dict[str, tuple[str, ...]]] = {
    "test_all": tuple(_the_project_of(module) for module in MODULES),
    "integration": (_INTEGRATION_PROJECT,),
    _E2E_REPLAY_IN_PRODUCTION_MODE: (_THE_STACKS_OWN_PLACES["COMPOSE_PROJECT_NAME"],)
}

# The settings every process of a stack shares that are not addresses, in the
# file Docker Compose loads for the same stacks - what each one is for is said
# beside it there.
_THE_STACKS_SHARED_SETTINGS: Final = Path(__file__).parent / "compose" / "stack.env"


def _read_the_stacks_shared_settings(where: Path) -> dict[str, str]:
    """Read the settings file every stack shares, as Docker Compose reads it.

    Plain `KEY=value` lines, blank lines and `#` comments - the subset of the
    env-file format whose meaning Compose and this parser cannot differ on. A
    line outside it is refused with its number rather than guessed at: a quoted
    value, one Compose would trim (surrounding spaces, a ` #` comment), and one
    built from another - Compose fills `${...}` from the shell and `.env` before
    the file, so the noxfile could only ever disagree with it.
    Read by hand rather than through a dotenv library, so the noxfile imports
    nothing that could fail before a session starts.
    """
    settings: dict[str, str] = {}
    for number, line in enumerate(where.read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip() or line.startswith("#"):
            continue
        name, equals, value = line.partition("=")
        quoted = value[:1] in {"'", '"'}
        trimmed_by_compose = value != value.strip() or " #" in value
        if not equals or not name.isidentifier() or quoted or trimmed_by_compose or "${" in value:
            raise ValueError(
                f"{where}:{number} is not a plain KEY=value line, the only kind both "
                f"Docker Compose and the noxfile read the same way: {line!r}."
            )
        settings[name] = value
    return settings


_STACK_SETTINGS: Final = _read_the_stacks_shared_settings(_THE_STACKS_SHARED_SETTINGS)

# The three Argo CD settings are one fact said three ways, and the file can only
# write them out separately - so they are held to agreeing here, where a
# disagreement stops every session before a stack is up rather than showing as
# a rollback refused for a token nobody issued.
if json.loads(_STACK_SETTINGS["ARGOCD_ACCOUNTS"]) != {
    _STACK_SETTINGS["ARGOCD_AUTH_TOKEN"]: _STACK_SETTINGS["ARGOCD_ACTOR"]
}:
    raise ValueError(
        f"{_THE_STACKS_SHARED_SETTINGS}: ARGOCD_ACCOUNTS must map ARGOCD_AUTH_TOKEN to "
        f"ARGOCD_ACTOR and nothing else, and says {_STACK_SETTINGS['ARGOCD_ACCOUNTS']}."
    )

# The same for the reporting lag, which the stand-in and the walk each read
# under a name of their own.
_THE_WALKS_LAG, _THE_STAND_INS_LAG = (
    _STACK_SETTINGS["METRICS_REPORTING_LAG_MINUTES"],
    _STACK_SETTINGS["PROMETHEUS_REPORTING_LAG_MINUTES"]
)
if _THE_WALKS_LAG != _THE_STAND_INS_LAG:
    raise ValueError(
        f"{_THE_STACKS_SHARED_SETTINGS}: METRICS_REPORTING_LAG_MINUTES and "
        "PROMETHEUS_REPORTING_LAG_MINUTES must be equal."
    )

# The file's lag, unless this process was handed one: the nightly passes 1.
_THE_REPORTING_LAG: Final = os.environ.get("METRICS_REPORTING_LAG_MINUTES", _THE_WALKS_LAG)

# How much faster than real time a replayed stack runs. Most of a replayed case
# is waiting for minutes to pass - the next whole one, the clear ones a recovery
# has to show - and on this clock each costs a tenth of itself.
#
# Ten rather than more, because real work costs this many times its length in
# simulated time: a window build of a second and a bit is thirteen simulated
# seconds here, against a ten-second re-read, and at sixty it would be a minute.
# And `e2e_replay` alone: a real model's answer takes tens of real seconds, which
# at this speed ages a staged change out of the window Argus looks back over.
_THE_SIMULATED_SPEED: Final = "10"

# How long one replayed case may run, its teardown included, before the suite
# prints where every thread of it is. Five times the slowest case's minute and a
# quarter, measured on CI on 2026-12-21: a case past it is waiting on something,
# and the shard it hangs in is killed by its timeout before pytest says what.
_A_REPLAYED_CASE_HAS_STALLED_AFTER_SECONDS: Final = 375
# Where each party the Target Environment stands in for answers, for a process on
# this host. No adapter defaults to any of them, so whatever starts one is told -
# and `compose/demo.yml` says the same by the service's name, for a container.
_THE_TARGET_ENVIRONMENTS_ADDRESSES: Final = {
    "TARGET_SERVICE_URL": "http://localhost:8080",
    # Where the service's metrics are read from: the Target Service's own
    # Prometheus stand-in, at Prometheus's paths under the shop's prefix.
    "PROMETHEUS_BASE_URL": "http://localhost:8080/prometheus",
    "GRAFANA_BASE_URL": "http://localhost:8080/grafana",
    "ARGOCD_BASE_URL": "http://localhost:8080",
    "SERVICE_REGISTRY_BASE_URL": "http://localhost:8080",
    # What a responder's title is worth, read from the Target Service's own
    # HR-shaped endpoint on the same terms as Stripe's.
    "HR_BASE_URL": "http://localhost:8080/bamboohr",
    "UNLEASH_BASE_URL": "http://localhost:4242"
}

# What every process of a stack started here shares - the services and the
# pytest process asserting on them: the settings in `compose/stack.env`, and the
# addresses, which are this world's and not compose's.
_E2E_SETTINGS = {
    **_STACK_SETTINGS,
    **_THE_TARGET_ENVIRONMENTS_ADDRESSES,
    "METRICS_REPORTING_LAG_MINUTES": _THE_REPORTING_LAG,
    "PROMETHEUS_REPORTING_LAG_MINUTES": _THE_REPORTING_LAG,
    # What the shop took, read from the Target Service's own Stripe-shaped
    # endpoint instead of from Stripe - the arrangement `e2e_replay` has with
    # the Anthropic double.
    "STRIPE_BASE_URL": "http://localhost:8080/stripe",
    # What a currency is worth, read from the Target Service's own
    # Frankfurter-shaped endpoint. The last source that was still reaching a
    # live third party over the internet, and the only one that could fail a
    # run for weather: the first case of a shard has no rates held to fall back
    # on, so one hiccup there is one red run. No key, because the provider
    # needs none and the stand-in asks for none.
    "EXCHANGE_RATE_BASE_URL": "http://localhost:8080/frankfurter",
    # Where Argus answers, which is what a message in a channel links back to.
    # Set for every stack rather than only the suites: a demo whose postmortem
    # linked nowhere would be a demo of the one thing a reader in a channel
    # actually wants to click.
    "ARGUS_BASE_URL": "http://localhost:8000"
}

# Where the relay posts when a suite is running, and where "Slack" is. The
# double stands in for the workspace for the reason it does everywhere else: no
# credential, no workspace to clutter, and the real adapter, the real client
# and the real argument encoding still run. `e2e` shares this with
# `e2e_replay` - what separates those two is which answers the *model* gives,
# and Slack has nothing to do with that.
#
# Not shared with `stack`, which is a demo somebody is watching: that one posts
# wherever `.env` says, because a demo of an incident reaching a human is not a
# demo if the human is a test double.
_SLACK_AT_THE_DOUBLE = {
    # The channel is a fixture id the double accepts as it accepts any. What
    # matters is that it is set, and shaped as Slack's are: a relay with nowhere
    # to post does not start, an empty channel would make the whole stack silent
    # by configuration, and a name is refused before anything starts.
    "SLACK_BASE_URL": _SLACK_DOUBLE_BASE_URL,
    "SLACK_WAR_ROOM_CHANNEL": "C0ARGUSWARROOM",
    # Who the executive synopsis is sent to: a member, as a direct message, and
    # a channel - one of each, because they are the two shapes the setting
    # takes, and a case can then see both posts and that neither is the war
    # room. Fixture ids the double accepts as it accepts any.
    "EXECUTIVE_SYNOPSIS_SLACK_TO": "U0ARGUSEXEC,C0ARGUSBOARD",
    # A placeholder the double never reads; the SDK refuses to build a client
    # without one.
    "SLACK_BOT_TOKEN": "xoxb-the-double-never-reads-this",
    # What a delivery from Slack must be signed with to be believed. A fixture
    # secret, and the suite signs with this one, for GitHub's reason: the
    # endpoints are open to the internet, and a press nobody signed resolves
    # nothing. Here rather than in `_E2E_SETTINGS`, so a demo keeps the secret
    # its own Slack app signs with.
    "SLACK_SIGNING_SECRET": "the-suite-signs-its-deliveries-with-this",
    # Short, because an e2e test waits on what a person would see: the pause is
    # paid on every pass that found nothing, and a suite spending two seconds
    # per look is a suite that reports a message as missing before it was sent.
    "SLACK_RELAY_POLL_SECONDS": "0.5"
}

# Where both tiers find "GitHub" when a suite is running. The one double
# standing in for a service Argus writes to, which is why this is not a
# convenience: a pull request opened by a suite is a real pull request, numbered
# out of a counter that never goes back, and `e2e_replay` runs on every push.
#
# Not shared with `stack`, for the reason Slack is not: a demo of Argus handing
# work to a person is not a demo if the pull request it hands over is a fixture.
_GITHUB_AT_THE_DOUBLE = {
    "GITHUB_API_URL": _GITHUB_DOUBLE_BASE_URL,
    # The shop's repository under a fixture name, which the double accepts as it
    # accepts any, with the same scoping a deployment sets - so the suite exercises
    # the filter rather than a repository that happens to hold only service files.
    "TARGET_REPOSITORIES": json.dumps([{
        "service": "io-shop",
        "repository": "ohadraz/repository",
        "deployed_branch": "main",
        "source_paths": ["src/io_shop", "tests/io_shop", "deploy"],
        "test_files": ["test_*.py", "*_test.py"]
    }]),
    # Placeholders the double never reads, one per tier - the split is the point
    # of two tokens (spec §12.1) and a suite that collapsed them would stop
    # noticing if the read tier were handed the credential that can write.
    "GITHUB_TOKEN": "the-double-never-reads-this",
    "GITHUB_READ_TOKEN": "the-double-never-reads-this-either",
    # What a push must be signed with to be believed. A fixture secret, and the
    # suite signs with this one - which is the whole of what the case proves:
    # the endpoint is open to the internet, and a delivery nobody signed moves
    # nothing. Set here rather than in `_E2E_SETTINGS` so a demo keeps the
    # secret its own webhook is configured with, and real deliveries still
    # verify.
    "GITHUB_WEBHOOK_SECRET": "the-suite-signs-its-pushes-with-this"
}

# The same settings taken away, for the one process of a stack that writes to
# the repository `.env` names while the rest read the double: `stack_replay`'s
# write tier, so the pull request a replayed walk opens is one a person can
# open. Taken away rather than given, so the write tier is configured exactly
# as `stack` configures it, and no credential is spelled out here.
_GITHUB_AS_CONFIGURED: Final[dict[str, str | None]] = dict.fromkeys(_GITHUB_AT_THE_DOUBLE)

# The write tier's name among `_LOCAL_SERVICES`.
_THE_WRITE_TIER: Final = "write_mcp"

# Where both the webhook process and the worker find "PagerDuty" when a suite is
# running. Not for the reason GitHub's double exists - Argus never writes to
# PagerDuty - but because a suite has no account to read, and what an incident
# there holds is something each case has to say for itself.
#
# Not shared with `stack`, for the reason Slack is not: a demo of a person
# resolving an incident in PagerDuty is not a demo if PagerDuty is a fixture.
_PAGERDUTY_AT_THE_DOUBLE = {
    # A placeholder the double never reads. Set rather than left empty, because
    # an empty key builds no on-call platform at all - the webhook answers 404
    # and every postmortem says nobody was paged, by configuration.
    "PAGERDUTY_API_KEY": "the-double-never-reads-this",
    "PAGERDUTY_BASE_URL": _PAGERDUTY_DOUBLE_BASE_URL,
    # Unverified, and only here: the double's certificate is minted at startup
    # and nothing has any reason to trust it.
    "PAGERDUTY_VERIFY_TLS": "false",
    # What a delivery must be signed with to be believed. A fixture secret the
    # suite signs with, for the reason GitHub's is: the endpoint is open to the
    # internet, and a resolution nobody signed ends nothing.
    "PAGERDUTY_WEBHOOK_SECRET": "the-suite-signs-its-resolutions-with-this"
}

# The shop served through `target_service_double`, which re-keys its draws by
# how far this run sits from the recording's anchor - so a replayed answer
# citing a log group, a figure or a timeline line finds the one it was recorded
# citing.
#
# `COMPOSE_FILE` rather than `-f` on the one `up`, because every `docker
# compose` here has to see the same project: `down`, `logs` and `ps` given the
# base file alone would describe a different stack from the one that came up.
# Joined with the platform's own separator, which is what compose splits on.
#
# `TARGET_SERVICE_DOUBLE` is for the suite, which stages an anchor before it
# seeds only when something is there to take one.
_THE_SHOP_AT_ITS_STAND_IN: Final = {
    "COMPOSE_FILE": os.pathsep.join(["docker-compose.yml", "docker-compose.replay.yml"]),
    "TARGET_SERVICE_DOUBLE": "1"
}

_ANTHROPIC_DOUBLE: tuple[str, list[str], str] = (
    "anthropic_double",
    ["-m", "anthropic_double.server"],
    f"{_ANTHROPIC_DOUBLE_BASE_URL}/health"
)

_INTENT_ANTHROPIC_DOUBLE: tuple[str, list[str], str] = (
    "intent_anthropic_double",
    ["-m", "uvicorn", "anthropic_double.server:app",
     "--port", _INTENT_ANTHROPIC_DOUBLE_PORT],
    f"{_INTENT_ANTHROPIC_DOUBLE_BASE_URL}/health"
)

_GROUNDING_JUDGE_ANTHROPIC_DOUBLE: tuple[str, list[str], str] = (
    "grounding_judge_anthropic_double",
    ["-m", "uvicorn", "anthropic_double.server:app",
     "--port", _GROUNDING_JUDGE_ANTHROPIC_DOUBLE_PORT],
    f"{_GROUNDING_JUDGE_ANTHROPIC_DOUBLE_BASE_URL}/health"
)

_SLACK_DOUBLE: tuple[str, list[str], str] = (
    "slack_double",
    ["-m", "slack_double.server"],
    f"{_SLACK_DOUBLE_BASE_URL}/health"
)

_GITHUB_DOUBLE: tuple[str, list[str], str] = (
    "github_double",
    ["-m", "github_double.server"],
    f"{_GITHUB_DOUBLE_BASE_URL}/health"
)

# The setting each double a contract session starts reads its port from - on
# import, in the double's own process and in every suite that addresses it by
# the double's `DEFAULT_BASE_URL` - so a session that moves a double off the
# stack's port moves both ends with one value.
_PORT_SETTING_OF_DOUBLE: Final = {
    "anthropic_double": "ANTHROPIC_DOUBLE_PORT",
    "slack_double": "SLACK_DOUBLE_PORT",
    "github_double": "GITHUB_DOUBLE_PORT"
}

# The setting every double reads the token it answers `/health` with from, and
# the field of that answer it is said in - spelled as each double's `server`
# spells them, rather than imported, for the reason the ports are: this file is
# read before anything is necessarily installed. A token of each start's own
# (`_started_with_a_token`) is what lets `_wait_for_http` tell the double it
# started from anything else answering on the port.
_DOUBLE_TOKEN_SETTING: Final = "DOUBLE_TOKEN"
_HEALTH_TOKEN_FIELD: Final = "token"

_PAGERDUTY_DOUBLE: tuple[str, list[str], str] = (
    "pagerduty_double",
    ["-m", "pagerduty_double.server"],
    f"{_PAGERDUTY_DOUBLE_BASE_URL}/health"
)

_LOCAL_SERVICES: list[tuple[str, list[str], str | None]] = [
    ("read_mcp", ["-m", "apps.read_mcp"], f"http://localhost:{_READ_MCP_PORT}/mcp"),
    # Its own process, not a second module inside `read_mcp`: the tier split
    # (spec §12.1, §13) is what makes "read-only" a property of a running
    # process rather than a convention, and a stack that started only one of
    # them would be testing the convention.
    (_THE_WRITE_TIER, ["-m", "apps.write_mcp"], f"http://localhost:{_WRITE_MCP_PORT}/mcp"),
    _ANTHROPIC_DOUBLE,
    _INTENT_ANTHROPIC_DOUBLE,
    _GROUNDING_JUDGE_ANTHROPIC_DOUBLE,
    # Slack, for a stack that has no workspace and wants none. Up before the
    # relay, which posts to it from its first pass.
    _SLACK_DOUBLE,
    # GitHub, for a stack that has no repository and must not touch one. The
    # only double here standing in for a service Argus *writes* to, which is
    # what makes it necessary rather than tidy: without it a free, keyless,
    # offline suite opened a real draft pull request on every run, and a pull
    # request number, once spent, is spent for good.
    _GITHUB_DOUBLE,
    # PagerDuty, for a stack that has no account. Up before the webhook process,
    # which reads it the moment a resolution is delivered.
    _PAGERDUTY_DOUBLE,
    (
        # Bound to every interface, not just loopback: the Target Environment's
        # monitoring posts its alerts from inside a container, and a server
        # listening only on `127.0.0.1` is not reachable from there however the
        # container spells the host.
        "web",
        ["-m", "apps.web", "--host", _EVERY_INTERFACE, "--port", "8000"],
        "http://localhost:8000/openapi.json"
    ),
    (
        # What the vendors deliver to (spec §19). On every interface, as the pages are:
        # who may reach either is knowingly left aside (spec §14).
        "webhooks",
        ["-m", "apps.webhooks", "--host", _EVERY_INTERFACE, "--port", "8001"],
        "http://localhost:8001/health"
    ),
    (
        # What actually walks an incident. The web process only writes the run down
        # and answers the alert, so a stack without this accepts every alert and
        # investigates none - and the suite's first assertion about a status
        # would be the thing that reported it.
        #
        # Started last, so that the queue it reads is served by processes that
        # are already up: a run claimed before the MCP servers answer fails for
        # a reason that has nothing to do with the incident.
        #
        # No readiness URL: it listens on nothing. What it is ready for is
        # visible only in the queue, and a run appearing there is the suite's
        # own first step rather than something to wait for here.
        "worker",
        ["-m", "apps.worker"],
        None
    ),
    (
        # What fills long-term memory. The walk only files what an incident
        # tried, as a row the fence can refuse; this carries the rows into the
        # store a later walk searches. A stack without it remembers every
        # incident and recalls none of them.
        #
        # No readiness URL: it listens on nothing. What it is ready for is a
        # record arriving in the store, which is what a case about memory asks
        # for - and waits for, since it comes a pass after the walk filed it.
        "memory",
        ["-m", "apps.deliverer"],
        None
    ),
    (
        # What keeps the index describing what is deployed. The stack has
        # already made one pass to completion before any service started, so
        # this is only ever catching up with what happens during the run - a
        # push the suite makes, or a fix branch nobody deployed and it
        # correctly ignores.
        #
        # No readiness URL: it listens on nothing, and what it is ready for is
        # a row in the database rather than a port. The pass that mattered was
        # the one before the services.
        "index-catch-up",
        ["-m", "apps.indexer"],
        None
    ),
    (
        # What tells a human anything. It follows the event log rather than
        # being called by the walk, so a stack without it walks incidents that
        # nobody outside the dashboard ever hears about.
        #
        # No readiness URL: it listens on nothing either. What it is ready for
        # shows up in Slack, and a message arriving there is what a suite is
        # asserting in the first place.
        "relay",
        ["-m", "apps.relay"],
        None
    ),
    (
        # What understands what a person wrote in an incident's thread, and
        # offers to resolve it when that is what they said. Its own process
        # rather than the worker's: a message is not a run, and understanding
        # one must not wait behind a walk. The webhook process has already ingested
        # the message, so a stack without this takes people's words in and never
        # answers them.
        #
        # No readiness URL, for the relay's reason: what it is ready for shows
        # up in Slack, as an offer.
        "intent",
        ["-m", "apps.intent_reader"],
        None
    )
]

# The database role each Argus process logs in as, by its name above (spec
# §14), with the development stack's password for it: the role's own name, as
# the compose demos' is where `.env` sets none (`compose/demo.yml`). Each process
# is handed its own role and password and no other; the schema job, which runs as
# the owner, is handed every password, to let each role in. Spelled out rather
# than read from `postgres.roles`, because this file is read before anything is
# necessarily installed.
_THE_ROLE_OF_EACH_PROCESS: Final = {
    "read_mcp": "argus_read_mcp",
    _THE_WRITE_TIER: "argus_write_mcp",
    "web": "argus_web",
    "webhooks": "argus_webhooks",
    "worker": "argus_worker",
    "memory": "argus_deliverer",
    "index-catch-up": "argus_indexer",
    "relay": "argus_relay",
    "intent": "argus_intent_reader"
}
_THE_INDEXERS_ROLE: Final = _THE_ROLE_OF_EACH_PROCESS["index-catch-up"]
_EVERY_ROLES_LOGIN: Final = {
    f"{role.removeprefix('argus_').upper()}_DATABASE_PASSWORD": role
    for role in _THE_ROLE_OF_EACH_PROCESS.values()
}


def _logged_in_as(role: str) -> dict[str, str]:
    """The settings a process logs in to the database with, as `role`."""
    return {"DATABASE_USER": role, "DATABASE_PASSWORD": role}


# Where each process that asks a model anything is pointed, when the model is a
# double: the walk at one, its grounding judge at another, the intent reader at
# its own. A map rather than entries written out at each session, so that the
# sessions which replay and the one that records cannot come to point a process
# at different places.
_THE_MODEL_AT_ITS_DOUBLES: Final = {
    "worker": {"ANTHROPIC_BASE_URL": _ANTHROPIC_DOUBLE_BASE_URL,
               "GROUNDING_JUDGE_ANTHROPIC_BASE_URL":
                   _GROUNDING_JUDGE_ANTHROPIC_DOUBLE_BASE_URL},
    "intent": {"ANTHROPIC_BASE_URL": _INTENT_ANTHROPIC_DOUBLE_BASE_URL}
}


def _the_services_for(*, slack_stands_in: bool,
                      github_stands_in: bool,
                      pagerduty_stands_in: bool,
                      model_stands_in: bool) -> list[tuple[str, list[str], str | None]]:
    """The local services to start, minus the ones this run has no use for.

    Three doubles of services Argus calls, and they do not move together. Slack's answers one
    question - is there a workspace to clutter - and every run but a demo says
    no. GitHub's answers a different one, and the answer turns on whether the
    model is real: a replayed walk proposes whatever it was recorded proposing,
    so the repository it proposes to may as well be a fixture, and `e2e_replay`
    runs on every push against a pull-request counter that never goes back.
    PagerDuty's answers the first question again, about an account: every run
    but a demo stages its incidents there, and none can stage a real one.

    A run that reaches the real model is the opposite case. What Code-Fix does
    there is decided by the source in front of it, and a four-file stand-in was
    how two incidents came to be recorded as unfixable: the modules their
    faults live in were not in it, so the agent searched for code that was not
    there. The fixture is the shop now, copied in by
    `scripts/snapshot_the_shop.py`, which makes that failure less likely and
    not impossible - a snapshot is only as current as its last run. A paid run
    reads the repository itself.

    Starting an unwanted double is not harmless. It leaves a process on a port
    nobody talks to, which is the kind of leftover somebody later mistakes for
    the thing under test.
    """
    unwanted = [
        *([] if slack_stands_in else [_SLACK_DOUBLE]),
        *([] if github_stands_in else [_GITHUB_DOUBLE]),
        *([] if pagerduty_stands_in else [_PAGERDUTY_DOUBLE]),
        # The model's doubles are wanted by whoever points the worker and the
        # intent reader at them, and by nobody else. A run that reaches the real API
        # started them, never addressed them, and left them listening - which
        # is the leftover this function exists to avoid, and the most
        # misleading kind: a process answering `/v1/messages` on a port, beside
        # a suite whose whole claim is that it spent real tokens.
        *([] if model_stands_in else [_ANTHROPIC_DOUBLE, _INTENT_ANTHROPIC_DOUBLE,
                                      _GROUNDING_JUDGE_ANTHROPIC_DOUBLE])
    ]

    return [service for service in _LOCAL_SERVICES if service not in unwanted]


# The processes that stand in for somebody else's service. They come up before
# anything of Argus's does, and before the index is built: what they stand in
# for is exactly what the rest of the stack reads.
_THE_STAND_INS: Final = (
    _ANTHROPIC_DOUBLE, _INTENT_ANTHROPIC_DOUBLE, _GROUNDING_JUDGE_ANTHROPIC_DOUBLE,
    _SLACK_DOUBLE, _GITHUB_DOUBLE, _PAGERDUTY_DOUBLE
)


# Where the suite finds the worker, for a case that has to keep the walk from
# starting (`tests/e2e/framework/worker.py`). A pid rather than a seam in the
# worker, because pausing a walk is something only a case wants, and a process
# can be suspended from outside without Argus knowing it can be.
_THE_WORKER_PID_VARIABLE: Final = "ARGUS_E2E_WORKER_PID"


# One local service of a stack that is up: its name among `_LOCAL_SERVICES`, and
# its process.
type _Started = tuple[str, subprocess.Popen[bytes]]


def _start_each_of(services: list[tuple[str, list[str], str | None]],
                   service_env: Mapping[str, Mapping[str, str | None]],
                   started: list[_Started]) -> None:
    """Starts these services, waits for the ones that listen, records them, and
    tells the suite which one is the worker.

    Appends to the caller's list rather than answering with its own, because
    what has to be torn down is everything started so far - including the half
    that was up when the next one failed.

    A stand-in (`_THE_STAND_INS`) is started with a token of its own, and
    counts as up only once its `/health` says it.
    """
    stand_ins = {name for name, _, _ in _THE_STAND_INS}
    for name, module_args, ready_url in services:
        role = _THE_ROLE_OF_EACH_PROCESS.get(name)
        env: Mapping[str, str | None] | None = {
            **(_logged_in_as(role) if role is not None else {}),
            **(service_env.get(name) or {})
        } or None
        token: str | None = None
        if name in stand_ins:
            env, token = _started_with_a_token(env)
        process = _start_service(module_args, env=env)
        started.append((name, process))
        # On the session's environment, so the pytest process started after it
        # inherits it, as it inherits the settings.
        if name == "worker":
            os.environ[_THE_WORKER_PID_VARIABLE] = str(process.pid)
        # A service that listens on nothing is waited for by nothing: the
        # worker's readiness shows up in the queue it drains, not on a port.
        if ready_url is not None:
            _wait_for_http(name, ready_url, process, token=token)


def _those_that_died(started: list[_Started]) -> list[str]:
    """Each service that has ended of a fault, by name and exit code - asked while
    the stack is still up, since stopping it ends them all.

    Every one of them runs until it is stopped, so one that has ended ended by
    itself. One that ended with nothing wrong is not named: the relay does, where
    no channel is configured.
    """
    ended = [(name, process.poll()) for name, process in started]

    return [f"{name} (exit code {code})" for name, code in ended if code]


def _who_died(session: nox.Session, started: list[_Started]) -> list[str]:
    """The services that ended of a fault while the stack was up, said as they are
    found, or said to be none.

    Nothing else would say it: no service of a stack is started again, and one that
    ends after the last case that needed it leaves every case passing. Answered
    rather than refused here, since the stack is still to be taken down.
    """
    died = _those_that_died(started)

    if died:
        session.warn(
            f"DIED WHILE THE STACK WAS UP: {', '.join(died)}. What each said last is above."
        )
    else:
        session.log(f"No process of the stack died: {len(started)} looked at.")

    return died


# Given after `--` to `e2e` or `e2e_replay`, holds each case's world open once
# the case is done and before it is put back - `scripts/hold_the_stack.py` says
# how it is let go - so what the case left can be looked at. Told to the suite
# through the variable, which `tests/e2e/conftest.py` names too.
_HOLD: Final = "--hold"
_THE_HOLD_VARIABLE: Final = "ARGUS_E2E_HOLD"


def _run_against_the_stack(
    session: nox.Session,
    test_paths: list[str],
    service_env: Mapping[str, Mapping[str, str | None]] | None = None,
    command: list[str] | None = None,
    *, slack_stands_in: bool = True,
    github_stands_in: bool = True,
    github_writes_stand_in: bool = True,
    pagerduty_stands_in: bool = True,
    model_stands_in: bool = False,
    shop_stands_in: bool = False,
    on_a_simulated_clock: bool = False,
    stalled_after_seconds: int | None = None
) -> None:
    """Brings the whole stack up, runs `test_paths` against it, tears it down.

    `stalled_after_seconds` has the suite print every thread's stack once a
    case, its setup and teardown with it, has run that long - and go on. A
    case stalled that long is waiting on something, and a CI job its timeout
    kills says nothing else about what: pytest's own report comes at the end,
    which a killed run never reaches. It stands in place of the workspace's own
    limit, and left out there is none: a case that asks the real model runs for
    as long as its answers take.

    `on_a_simulated_clock` runs every process of the stack - Argus's, the
    containers', and the pytest process - on one clock `_THE_SIMULATED_SPEED`
    times faster than the real one, counted from now. See `core.clock`.

    `shop_stands_in` serves the Target Service through its stand-in
    (`_THE_SHOP_AT_ITS_STAND_IN`).

    `github_writes_stand_in`, cleared where `github_stands_in` holds, points the
    write tier alone at the repository `.env` names (`_GITHUB_AS_CONFIGURED`):
    every read is the double's, every pull request a real one, and teardown
    puts the real repository back as it does for a run that reads it too.

    The stack's own places - its compose project, its database, its store and
    every port a process of it listens on - are stated rather than left to each
    party's default (`_THE_STACKS_OWN_PLACES`). A default is whatever the
    environment does not say otherwise, and the environment is not this
    function's alone to say.

    Shared by `e2e` and `e2e_replay` so the two cannot drift on anything except
    the one difference that distinguishes them - which service, if any, is
    started pointed somewhere else. `service_env` maps a name in
    `_LOCAL_SERVICES` to the settings that service alone should see.

    Brings up docker-compose's `postgres` service plus the whole Target
    Environment - the Target Service, the feature-flag provider and that
    provider's database, `include`d from the sibling repo's own compose file -
    and every local process in `_LOCAL_SERVICES` that this run has a use for
    (none containerized - design.md's decision). Everything, which is why no service
    is named: this is the one caller that wants the lot. A suite needing only
    the database names it instead - see `docker-compose.yml`. Teardown runs even
    if the tests fail, so nothing is left running.

    The schema is applied here, once the database answers and before the first
    service starts. No Argus process applies it, so the order the services come
    up in stops being something this function has to get right.

    Teardown passes `-v` so Postgres's volume goes with the container. Not for
    the schema's sake - the job replaces that on every run either way - but
    because an e2e run should start from no rows as well as no tables, and a
    volume nothing removes is a volume nothing ever collects.
    """
    service_env = service_env or {}
    writes_to_the_real_repository = not github_stands_in or not github_writes_stand_in
    # What a process reaching the real repository is started with, where the
    # session's own environment points at the double.
    the_real_repository = _GITHUB_AS_CONFIGURED if github_stands_in else {}
    if writes_to_the_real_repository:
        service_env = {
            **service_env,
            _THE_WRITE_TIER: {**service_env.get(_THE_WRITE_TIER, {}), **the_real_repository}
        }
    # Before docker, before anything: a stack left running by a killed run does
    # not announce itself, and every symptom it causes points elsewhere.
    _refuse_a_stack_that_is_already_up()

    # And before anything that costs money: what Code-Fix reads has to be what
    # the scenario stages. Only where the real repository answers - against the
    # double there is nothing to be behind.
    if not github_stands_in:
        _refuse_a_target_service_the_model_cannot_see()
    started: list[_Started] = []
    died: list[str] = []
    # Set on the session's own environment rather than passed to each call:
    # every child here inherits it - the services that do the waiting and the
    # pytest process that times them - which is the only way the two cannot
    # disagree about how long Argus waits.
    os.environ.update(_THE_STACKS_OWN_PLACES)
    os.environ.update(_E2E_SETTINGS)
    # A suite posts at the doubles; a demo posts wherever `.env` says. Set here
    # rather than defaulted into `_E2E_SETTINGS`, so that a stack somebody is
    # watching cannot be silently pointed away from the workspace - or the
    # repository - they are watching it in.
    if slack_stands_in:
        os.environ.update(_SLACK_AT_THE_DOUBLE)
    if github_stands_in:
        os.environ.update(_GITHUB_AT_THE_DOUBLE)
    if pagerduty_stands_in:
        os.environ.update(_PAGERDUTY_AT_THE_DOUBLE)
    # Before the first `docker compose`, which is what reads it.
    if shop_stands_in:
        os.environ.update(_THE_SHOP_AT_ITS_STAND_IN)
    # Before docker, because the clock writer reads both as it starts, and on the
    # session's environment for the reason the settings above are: a process that
    # was not handed them runs on the real clock, minutes adrift of the rest.
    if on_a_simulated_clock:
        os.environ.update({
            "SIM_CLOCK_EPOCH": str(time.time()),
            "SIM_CLOCK_SPEED": _THE_SIMULATED_SPEED
        })
    _a_polite_stop_is_an_interrupt()
    try:
        # `--build` because the Target Service image is built from a sibling
        # working copy, not pulled: without it Compose reuses whatever was
        # built last, and a scenario edited in that repo ships stale to the
        # one suite whose whole job is to exercise the real thing. That failure
        # is silent in the worst way - the run goes green against yesterday's
        # fixture, or 404s on an endpoint the source plainly has.
        session.run(
            "docker", "compose", "up", "-d", "--wait", "--build", external=True
        )
        # Before the first service and after the database is answering, which is
        # the whole of why it is a step of its own: no Argus process applies the
        # schema, so none of them can be the one that has to start first.
        session.run(
            "uv", "run", "python", "-m", "apps.schema", *_DESTROYING_THE_SCHEMA,
            env=_THE_SCHEMA_MAY_BE_DESTROYED | _EVERY_ROLES_LOGIN, external=True
        )
        services = _the_services_for(
            slack_stands_in=slack_stands_in, github_stands_in=github_stands_in,
            pagerduty_stands_in=pagerduty_stands_in, model_stands_in=model_stands_in
        )
        # The stand-ins before the index, because the index reads a repository
        # and for a suite the repository is the GitHub double. A pass made
        # before it answers fails on a refused connection - the stack's own
        # ordering, reported as a repository that could not be read.
        _start_each_of(
            [service for service in services if service in _THE_STAND_INS],
            service_env,
            started
        )
        # And the index, in the schema's slot and for the same reason. Code-Fix
        # searches the repository by meaning from its first turn, so a stack
        # that started Argus and let the loop catch up in its own time
        # would have the first run of a suite race the first pass - and
        # whichever won would decide what the model was handed. One pass to
        # completion here; the loop among the services keeps it current after
        # that.
        session.run(
            "uv", "run", "python", "-m", "apps.indexer", "--once",
            env=_logged_in_as(_THE_INDEXERS_ROLE), external=True
        )
        _start_each_of(
            [service for service in services if service not in _THE_STAND_INS],
            service_env,
            started
        )
        # Anything after `--` goes to pytest, so a single failing case can be
        # re-run against the stack (`-- -k fallback`) instead of the whole
        # suite. Bringing the stack up is the slow part of a green run and the
        # cheap part of a debugging one. All but `--hold`, which is this
        # function's own and not pytest's: it is told to the suite instead,
        # which holds each case before putting its world back - after pytest
        # exits, the case's tables are already empty. In its place pytest is
        # given `-s`, because the holder's banner saying how to let the stack go
        # is otherwise captured until the case ends, which is after it is let go.
        # A command of its own - the recording script - is no suite: it takes
        # `--hold` itself, and given `-s` in its place it refused to start.
        holds_the_suite = command is None and _HOLD in session.posargs
        if holds_the_suite:
            os.environ[_THE_HOLD_VARIABLE] = "1"
        session.run(
            *(command or ["uv", "run", "python", "-m", "pytest", *test_paths, "-v",
                          "-o", f"faulthandler_timeout={stalled_after_seconds or 0}"]),
            *("-s" if holds_the_suite and given == _HOLD else given for given in session.posargs),
            external=True
        )
    except Exception:
        # What the containers said, and only when something went wrong. The
        # local services write to this session's own output and are therefore
        # already in the log; the Target Service and the flag provider write
        # into Docker, where a torn-down stack takes them with it. A failure
        # explained by what the shop was serving is otherwise reconstructed by
        # simulation, which is how a fixture bug spent a day looking like an
        # agent bug.
        #
        # Before the teardown below, because `down -v` is what destroys them.
        _the_containers_said_this(session)
        raise
    finally:
        # First, while a service that has ended can only have ended by itself.
        died = _who_died(session, started)
        # Before the services stop, because the cleanup talks to the repository
        # over the network and not to anything in this stack - but after the
        # work, so a demo is cleaned up only once it is over.
        #
        # Only where a proposal reached the real repository, and that is its own
        # question rather than the Slack flag's: a paid suite and a recording run both
        # propose to the real repository while still posting at the Slack
        # double. A run that proposes to the GitHub double needs none of this -
        # that whole repository goes when its process does, and calling this
        # against it would be a request to a port that is about to close.
        if writes_to_the_real_repository:
            _put_the_repository_back(session, the_real_repository)
        for _, process in reversed(started):
            _stop_service(process)
        _the_stack_was_torn_down(session)

    # Last, so that it skips no cleanup, and reached only where nothing else failed:
    # a case that failed of a process that died says more than that it died.
    if died:
        session.error(f"Died while the stack was up: {', '.join(died)}.")


def _a_polite_stop_is_an_interrupt() -> None:
    """Has a stop asked of this run be a stop it cleans up after.

    Ctrl+C already reaches a `finally` as `KeyboardInterrupt`; the other polite
    stops - Ctrl+Break, a plain `kill <pid>` - end the process without it unless
    they are turned into the same thing. A stop that asks nothing (a forced
    kill, a machine going down) leaves the stack to whoever did that.
    """
    if sys.platform == "win32":
        signal.signal(signal.SIGBREAK, _an_interrupt)
    else:
        signal.signal(signal.SIGTERM, _an_interrupt)


def _an_interrupt(signum: int, frame: FrameType | None) -> None:
    """Turns a polite stop into the `KeyboardInterrupt` Ctrl+C already is, so
    the stack's teardown runs for it too."""
    raise KeyboardInterrupt(f"stopped by signal [{signum}]")


# How long a teardown waits for the Docker engine to answer again once a
# `down` has failed, and how often it asks. A bound rather than a measurement:
# long enough for Docker Desktop to bring its engine back, short enough that a
# stack nobody can take down is said within minutes rather than found by the
# next run.
_THE_ENGINE_RETURNS_SECONDS: Final = 300
_THE_ENGINE_POLL_SECONDS: Final = 5


def _the_stack_was_torn_down(session: nox.Session) -> None:
    """Takes the stack down, volumes and all, and fails loudly if any of it
    is left.

    The run that brought the stack up is the one that leaves the world clean -
    and a run that could not is the one that says so, so the next one is never
    started against a store still holding the last one's incidents. That is
    what happened when Docker Desktop's engine dropped partway through a
    `down`: the containers and Qdrant's volume outlived the run, the next run's
    `up` adopted them, and its first walk recalled an incident no row of its
    own names.

    A failed `down` is tried again once the engine answers, and either way
    what is left of the project is asked of Docker afterwards rather than
    assumed from an exit code.
    """
    try:
        session.run("docker", "compose", "down", "-v", external=True)
    except nox.command.CommandFailed:
        _the_engine_answers()
        session.run("docker", "compose", "down", "-v", external=True, success_codes=[0, 1])

    project = os.environ["COMPOSE_PROJECT_NAME"]
    finish_it = f"Take them down before anything else runs: docker compose -p {project} down -v"
    listings = [
        subprocess.run(
            ["docker", *listing, "-q", "--filter", f"label=com.docker.compose.project={project}"],
            capture_output=True, text=True, check=False
        )
        for listing in (["ps", "-a"], ["volume", "ls"])
    ]

    # A listing Docker could not answer is not an empty one: an engine still
    # down answers both with nothing, and whatever the `down` did not reach is
    # still there.
    if any(listing.returncode != 0 for listing in listings):
        session.error(
            f"THE STACK MAY NOT BE TORN DOWN: Docker did not answer whether compose "
            f"project [{project}] is gone. {finish_it}"
        )

    containers, volumes = (listing.stdout.split() for listing in listings)

    if containers or volumes:
        session.error(
            f"THE STACK WAS NOT TORN DOWN: compose project [{project}] still has "
            f"[{len(containers)}] container(s) and [{len(volumes)}] volume(s). The next "
            f"run would adopt them, Qdrant's incidents included. {finish_it}"
        )


def _the_engine_answers() -> None:
    """Waits until the Docker engine answers again, up to
    `_THE_ENGINE_RETURNS_SECONDS`. Returns either way: whether the stack went
    is asked of Docker afterwards, and a run Docker cannot answer for fails."""
    deadline = time.monotonic() + _THE_ENGINE_RETURNS_SECONDS

    while time.monotonic() < deadline:
        if subprocess.run(["docker", "info"], capture_output=True, check=False).returncode == 0:
            return

        time.sleep(_THE_ENGINE_POLL_SECONDS)


def _put_the_repository_back(session: nox.Session,
                             env: Mapping[str, str | None]) -> None:
    """Closes the pull requests the run opened and deletes the branches under them.

    `env` is what the cleanup is started with on top of the session's own: what
    takes the double's settings away, for a run whose write tier alone reached
    the real repository.

    The half of the reset that is not in the Target Environment: the shop puts
    its own scenario back, and what Argus left on somebody's repository is left
    until this runs. A rehearsal is otherwise a dozen open proposals, and the
    demo everybody watches opens number thirteen.

    Never fails the session. This is a teardown, where the interesting failure
    is the one that already happened - and a demo that went perfectly is not
    made worse by a branch that outlived it.
    """
    with contextlib.suppress(Exception):
        session.run(
            "uv", "run", "python", "-m", "scripts.clean_the_repository",
            env=env, external=True, success_codes=[0, 1]
        )


def _the_containers_said_this(session: nox.Session) -> None:
    """Dumps the stack's own logs, and never fails the session by trying.

    Every line each container has, rather than a tail: this prints only where
    something already failed, and a cap is a guess about which minute explains
    it. The Target Service alone logs a health probe every two seconds, so any
    round number is a truncation that hides the cause and looks like the whole
    story.

    A teardown that raised while explaining a failure would replace the failure
    with itself - so a `docker` that cannot answer here is passed over in
    silence, having nothing to add.
    """
    with contextlib.suppress(Exception):
        session.run(
            "docker", "compose", "logs", "--no-color", "--tail", "all",
            external=True, success_codes=[0, 1]
        )
        # How each container ended, which its log cannot say: one killed from
        # outside stops mid-line, and only its exit code and the kernel's
        # out-of-memory mark tell a kill apart from a crash.
        containers = session.run(
            "docker", "compose", "ps", "--all", "--quiet",
            external=True, silent=True, success_codes=[0, 1]
        )
        if containers:
            session.run(
                "docker", "inspect", "--format",
                "{{.Name}} {{.State.Status}} exit={{.State.ExitCode}} "
                "oom={{.State.OOMKilled}} restarts={{.RestartCount}}",
                *containers.split(),
                external=True, success_codes=[0, 1]
            )


@_a_session()
def e2e(session: nox.Session) -> None:
    """
    Registers `e2e` as a nox session, i.e., runnable via `uv run python -m nox -s e2e`.
    Runs the end-to-end suite against the full local stack, with the worker
    talking to the **real Anthropic API**.

    This is the paid, manual run: it needs `ANTHROPIC_API_KEY` and spends
    tokens on every incident it drives. It is the only suite in which a real
    model reads real retrieved evidence and reaches a conclusion end to end,
    which is what makes it worth the money after a change to the investigation
    path.

    `tests/integration` used to run here too, in the same pytest process. It
    does not any more, and the reason is the database: that suite brings
    postgres up, empties it between cases and stops it at the end, and under
    this session it was doing all of that to the stack's own database with the
    worker still attached. The visible symptom was a worker dying in a
    traceback after everything had passed; the invisible one would have been a
    truncate landing mid-walk. It costs nothing and needs no key, so it runs in
    `sweep` and in CI on a compose project of its own.

    For the free counterpart that checks the same pipeline with every model
    answer replayed from a recording, see `e2e_replay` - that is the one CI
    runs on every push.

    A subset of the suite is run against the real API by naming it -
    `nox -s e2e -- tests/e2e/<case>.py`.
    """
    # Against the real repository, because this is the run that reaches the
    # real model. What Code-Fix proposes is decided by the source in front of
    # it, so a paid run reading a fixture is paying to watch the agent work on
    # a stand-in - and the pull request it opens, which is the deliverable a
    # person is handed (spec §13), would be one nobody can open. Cleaned up on
    # the way down by `_put_the_repository_back`.
    _run_against_the_stack(
        session,
        _by_default("tests/e2e"),
        # Both real, because both are the deliverable. This run exists to show
        # the whole thing working against the real world, and an incident that
        # reached a person is half of what it has to show - a message posted at
        # a double reaches nobody, and proves only that the relay can post.
        # PagerDuty stays at its double: what an incident there holds is
        # something each case stages, and no case can stage a real account.
        slack_stands_in=False,
        github_stands_in=False
    )


# The scale-out case, left to `both` because its claim does not vary by which
# tool found a file, rather than for the index cases' reason: this stack has the
# mechanism. What it proves is a mode reaching the
# scale-out, the gate admitting it, the tier reading what is running before
# it doubles it, and the shop answering for the capacity - none of which a search
# tool touches.
#
# The cost of not excluding it is recurring, which is what decides this. A corpus
# goes stale whenever the prompt moves, so a recording per mode is a walk per mode
# on every re-record, for ever. Measured once: a `grep` capture of this scenario
# read to its token bound and never answered, so it bought nothing at all.
_THE_SCALE_OUT_CASE: Final = "tests/e2e/test_a_saturated_deployment_is_scaled_out.py"

# The pin case, left to `both` for the scale-out's reason and with one addition of
# its own: its walk is the dearest in the suite. The near-miss it exists to
# demonstrate is a whole mitigation attempt - scale out, wait the verification
# timeout, be refuted, put it back, try again - so a capture bills for two
# attempts where every other case bills for one. Nothing in "a controller re-derives
# a count Argus set" varies by which tool found a file.
_THE_PIN_CASE: Final = "tests/e2e/test_a_flapping_autoscaler.py"

# The unreachable-platform case, left to `both` for the scale-out's reason. What
# it proves is a walk narrowing itself to the one platform still answering - the
# rollback reached for and refused, any other candidate of that platform's passed
# over, the flag revert taken - and none of that is touched by which tool the
# model found a file with.
#
# Not for the pin's second reason, and the difference is worth stating because it
# is the opposite of what the shape suggests: a refused rollback costs nothing to
# capture. The platform refuses the action, so the walk moves to the next
# candidate without asking the model anything - one investigation, not two. What
# this scenario bills for is the investigation and the fix, exactly as the
# cheapest case here does.
_THE_UNREACHABLE_PLATFORM_CASE: Final = (
    "tests/e2e/test_an_unreachable_platform_is_narrowed_around.py"
)


@_a_session()
@nox.parametrize("mode", _CODE_SEARCH_MODES)
def e2e_replay(session: nox.Session, mode: str) -> None:
    """
    Registers `e2e_replay` as a nox session, parametrized once per way of
    finding code, i.e., runnable via
    `uv run python -m nox -s "e2e_replay(mode='both')"` for one mode, or
    `-s e2e_replay` for all three. The parametrization has to be named, as
    `test_module`'s does: a trailing `-- <mode>` becomes `session.posargs`,
    which this session hands to pytest.
    Runs the end-to-end suite against the full local stack with each
    process that asks a model pointed at the Anthropic double, so **every model
    answer is replayed from a recording committed to this repo**. No API key, no tokens,
    no cost - which is exactly why this is the version CI runs on every push.

    `mode` is `CODE_SEARCH`, and it decides far more than which tools the model
    is offered: under `grep` the read tier registers no retrieval-by-meaning
    tool and opens no store, and the stack's index pass exits before building
    anything. So each mode is a different stack, walking a different graph, and
    each answers from **its own recordings** - stored under names this mode
    prefixes (`grep-feature-flag-toggle`, `both-feature-flag-toggle`). The
    double is a queue seeded by name and never inspects the request, so a
    `both` sequence replayed under `grep` would hand the model a call to a tool
    it was never offered, and the failure would read as an agent bug.

    `both` is what a push runs, being what a deployment runs. The other two are
    the benchmark's arrangement (§21) and run in the nightly, where an hour is
    cheap.

    What a green run proves: the pipeline works. An alert reaches the webhook,
    the orchestrator's graph drives it, all three retrieval channels answer
    over MCP, the Argo CD adapter maps a real vendor response, the real
    Anthropic adapter parses a real Anthropic body, and the incident lands in
    a terminal status with its hypothesis persisted.

    What it does **not** prove: that the model reaches the right conclusion.
    The answer was decided when the recording was made. Judgement is measured
    by `nox -s eval`, against thresholds derived from fifty samples per case -
    never from one replayed answer here.

    Under `both`, a green run also proves the recordings are current: once the
    suite is done, `scripts/check_instructions_held.py` fails the session for
    any recording served under other instructions - model, settings, system
    prompt or tools - than the question it answered, and for any served with no
    question beside it. It fails too where Code-Fix or the Investigator was
    shown another conversation, since those two are shown the same evidence on
    every run. Everybody else's conversation is left to the report: it differs
    from run to run by timing alone.

    The stack runs on a simulated clock, `_THE_SIMULATED_SPEED` times real time,
    because a replayed case is mostly waiting for minutes to pass and a recorded
    answer takes no time to give. `e2e` stays on the real clock: a real model's
    answer takes real seconds, and at this speed those are minutes.

    Selecting the double is one setting (`anthropic_base_url`), passed to the
    two processes that talk to a model and to nobody else: the **worker**, which
    walks the graph, and the **intent reader**, which understands what a person wrote -
    each at a double of its own (`_THE_MODEL_AT_ITS_DOUBLES`), so that neither
    is handed the other's answers. The web process receives alerts and makes no
    model call, so aiming it at a double aims nothing: the walk would reach the
    real API, spend real tokens, and still report itself as a replayed run.
    Nothing in the production path knows this session exists: a pipeline that
    behaves differently when observed is not the pipeline.
    """
    # On the session's own environment, for the reason `_run_against_the_stack`
    # sets the rest there: the index pass, the read tier, the worker and the
    # pytest process that seeds the double all have to agree about which mode
    # this run is, and only an inherited setting cannot disagree.
    os.environ["CODE_SEARCH"] = mode

    _run_against_the_stack(
        session,
        _the_cases_for(mode),
        service_env=_THE_MODEL_AT_ITS_DOUBLES,
        model_stands_in=True,
        # A recorded answer cites the world it was recorded in, so the shop
        # has to draw that world again.
        shop_stands_in=True,
        on_a_simulated_clock=True,
        stalled_after_seconds=_A_REPLAYED_CASE_HAS_STALLED_AFTER_SECONDS
    )

    # Every recording served is checked for being asked what it answered: a
    # recording asked under other instructions answers a request Argus no
    # longer sends, one shown other evidence answers a question nobody put to
    # it, and a green replay of either proves a pipeline that no longer
    # exists. Under `both` alone, the mode every re-record captures: the other
    # two are left stale by decision, and failing them for it would hold the
    # nightly red for a reason everybody already knows.
    if mode == _SEARCHING_BOTH_WAYS:
        session.run(
            "uv", "run", "python", "scripts/check_instructions_held.py",
            str(_THE_DIVERGENCE_REPORTS / f"divergence-{mode}.jsonl"),
            external=True
        )


# The free demo's stack with the suite in place of its driver: the demo's own
# file, and the one that points the last three parties at their doubles. A
# compose project of its own, so its teardown takes only what it brought up.
_THE_STACK_IN_CONTAINERS: Final = {
    "COMPOSE_FILE": os.pathsep.join(
        ["docker-compose.demo-free.yml", "docker-compose.e2e-in-containers.yml"]
    ),
    "COMPOSE_PROJECT_NAME": "argus-e2e-in-containers"
}

# Where a failed run of it leaves what every container said, for the nightly to
# upload: the containers go with the teardown.
_WHAT_THE_CONTAINERS_SAID: Final = Path(__file__).parent / ".e2e-reports" / "containers.log"


@_a_session()
def e2e_replay_in_containers(session: nox.Session) -> None:
    """
    Registers `e2e_replay_in_containers` as a nox session, i.e., runnable via
    `uv run python -m nox -s e2e_replay_in_containers`; what follows `--` goes to
    pytest. `--hold` is refused, since a case is held for a person to look at the
    host's stack.
    Runs what `e2e_replay(mode='both')` runs, against Argus in containers rather
    than on the host: the free demo's own compose file, with the suite in place
    of its driver and every party it leaves real at a double
    (`docker-compose.e2e-in-containers.yml`). Free and keyless, on the same
    recordings.

    What it adds is the packaging: that each image holds what its process needs,
    and that the settings, the volumes and the start order the demos are brought
    up with are ones Argus works under. A run red here beside a green
    `e2e_replay` points at the containers, and one red in both does not - which
    is why the nightly runs the two.

    The suite runs in a container too, beside the doubles it seeds. That image
    holds no `.git`, so no divergence report is begun there and the recordings
    are not checked for being current: both are `e2e_replay`'s.

    A process of the demo is started again when it ends of a fault, so one that
    died and came back can leave its cases passing. The worker cannot: the suite
    lives in its process namespace and is killed with it, with no word from
    pytest. So which containers ended of a fault is said however the suite ended,
    and fails the session where nothing else did.
    """
    if _HOLD in session.posargs:
        session.error(f"{_HOLD} is `e2e_replay`'s: run the case there to look at its stack.")

    _refuse_a_stack_that_is_already_up()
    # What the suite and Argus must agree on, for the compose file to fill in. The
    # addresses among these are the host's, and the file names none of them.
    os.environ.update(
        _SLACK_AT_THE_DOUBLE | _GITHUB_AT_THE_DOUBLE | _PAGERDUTY_AT_THE_DOUBLE
    )
    os.environ["ARGUS_BASE_URL"] = _E2E_SETTINGS["ARGUS_BASE_URL"]
    os.environ.update(_THE_STACK_IN_CONTAINERS)
    _a_polite_stop_is_an_interrupt()
    ended: list[str] = []
    the_suite_passed = False

    try:
        session.run("docker", "compose", "up", "-d", "--wait", "--build", external=True)
        # `--no-deps`: what the suite needs is up. Every stand-in builds the one image
        # they share, so its tag may have moved past what one was started from, and
        # `run` would start that one again - the one whose network the rest are in.
        session.run(
            "docker", "compose", "run", "--rm", "--no-deps", "--no-TTY", "suite",
            "python", "-m", "pytest", *_the_cases_for(_SEARCHING_BOTH_WAYS), "-v",
            "-p", "no:cacheprovider",
            "-o", f"faulthandler_timeout={_A_REPLAYED_CASE_HAS_STALLED_AFTER_SECONDS}",
            *session.posargs,
            external=True
        )
        the_suite_passed = True
    finally:
        # Before the teardown, which ends every container - and on every way out,
        # a run cut off at its time limit among them.
        ended = _the_containers_that_ended_of_a_fault()

        if ended:
            session.warn(f"ENDED OF A FAULT WHILE THE STACK WAS UP: {', '.join(ended)}.")
        if ended or not the_suite_passed:
            _what_the_containers_said_was_kept(session)

        _the_stack_was_torn_down(session)

    if ended:
        session.error(f"Ended of a fault while the stack was up: {', '.join(ended)}.")


def _the_containers_that_ended_of_a_fault() -> list[str]:
    """Each container of the stack that ended of a fault, by name - asked while the
    stack is still up, since stopping it ends them all.

    One that is up again after ending counts: nothing else would say it had. One
    that did its work and ended does not, however many tries it took: the index's
    first pass is tried again while its store is still starting.

    None where Docker does not answer, or no container was made: this is asked on
    the way to the teardown, and never stands in its way.
    """
    containers = subprocess.run(
        ["docker", "compose", "ps", "--all", "--quiet"],
        capture_output=True, text=True, check=False
    ).stdout.split()

    if not containers:
        return []

    told = subprocess.run(
        ["docker", "inspect", "--format",
         "{{.Name}} {{.State.Running}} {{.State.ExitCode}} {{.RestartCount}}", *containers],
        capture_output=True, text=True, check=False
    ).stdout.splitlines()
    ended = [line.split() for line in told]

    return [f"{name.removeprefix('/')} (exit code {code}, started again {again} times)"
            for name, running, code, again in ended
            if code != "0" or (running == "true" and again != "0")]


def _what_the_containers_said_was_kept(session: nox.Session) -> None:
    """Writes every line of every container to `_WHAT_THE_CONTAINERS_SAID`, and
    never fails the session by trying: the run has already failed, of something
    that matters more."""
    with contextlib.suppress(Exception):
        _WHAT_THE_CONTAINERS_SAID.parent.mkdir(exist_ok=True)

        with _WHAT_THE_CONTAINERS_SAID.open("wb") as kept:
            subprocess.run(["docker", "compose", "logs", "--no-color", "--timestamps"],
                           stdout=kept, stderr=subprocess.STDOUT, check=False)

        session.warn(f"What every container said is in {_WHAT_THE_CONTAINERS_SAID}.")


# Where the e2e teardown writes each mode's divergence report - every recording
# the model doubles served in each case, and the parts of what they were asked
# that differed from the question each one answered. Spelled as the suite's
# conftest spells it, since the noxfile is imported by nothing.
_THE_DIVERGENCE_REPORTS: Final = Path(__file__).parent / ".e2e-reports"


# The cases about the index and the push that moves its watermark. Named here
# because the session, not the suite, is what knows which mode is running.
_CASES_ABOUT_THE_INDEX: Final = "tests/e2e/test_the_index_follows_the_repository.py"

# The stale-cache failover with nobody recording when it happened. A decision
# like the `both`-only cases further up: what it claims - that a finding with no
# date is walked from the minute it paged - does not vary by which tool found a
# file.
_THE_UNDATED_FINDING_CASE: Final = "tests/e2e/test_an_undated_finding_is_investigated.py"

# The categoriser upgrade, a decision for the same reason: that a walk dates and
# judges an incident on the rule's own series does not vary by which tool found a
# file.
_THE_CATEGORISER_CASE: Final = "tests/e2e/test_a_categoriser_upgrade_is_rolled_back.py"

# The rescheduled scorer, a decision for the categoriser's reason: that a walk
# pins a deployment to the card its record says the fleet ran on does not vary by
# which tool found a file.
_THE_RESCHEDULED_SCORER_CASE: Final = "tests/e2e/test_a_rescheduled_scorer_is_pinned_back.py"

# The two endings reached without a cause: a window with no minute in it,
# investigated and escalated, and a flat one, disproven. A decision, and a
# stronger one than the categoriser's - before its write-up the disproven walk
# asks nothing, and the other asks only the Investigator, whose tools carry no
# code search, so no mode's tool list can reach either. One file, since the
# pair is written to be read together.
_THE_ENDINGS_WITHOUT_A_CAUSE_CASES: Final = "tests/e2e/test_incident_lifecycle.py"

# A person reporting the incident over, from its page, the on-call platform and
# its thread. A decision: that a resolution leaves Argus's changes in place and
# is written up does not vary by which tool found a file.
_THE_RESOLUTION_CASES: Final = "tests/e2e/test_resolving_an_incident.py"

# Who the executive synopsis reaches. A decision: that the response cost is said
# only to the ids configured for it does not vary by which tool found a file.
_THE_SYNOPSIS_CASE: Final = "tests/e2e/test_the_executive_synopsis.py"


def _the_cases_for(mode: str) -> list[str]:
    """The suite, less what this mode has no index for and less what was decided
    is not worth recording in it.

    Left uncollected rather than skipped inside the case. A skip is a result,
    and a run that reports the same two every time teaches a reader to read past
    the line that will one day say something else. Under `grep` there is no
    store, no watermark and no push to move one - those cases are not pending
    against this stack, they are about a mechanism it does not have.

    The scale-out, pin, unreachable-platform, undated-finding, categoriser and
    rescheduled-scorer cases, the two endings reached without a cause, the
    three resolutions and the synopsis case, are left out of the other two modes for a different
    reason, and it is a decision rather than an absence. One claims that a mode
    reaches the scale-out and the platform answers for the capacity;
    another that a controller re-derives a count Argus set, and that the
    autoscaler's pin is what holds; the third that a walk narrows itself to the one
    platform still answering; the fourth that a finding nobody can date is walked
    from the minute it paged; the fifth that a walk dates and judges an incident
    on the rule's own series; the sixth that a walk pins a deployment to the card
    its record says the fleet ran on; the next two that a window with no minute
    in it escalates and a flat one is disproven, neither offering the model a
    tool that searches code; the next three that a person reporting the incident over
    leaves Argus's changes in place and is written up; the last that the response
    cost is said only to the ids the synopsis is configured for.
    Nothing in any of those varies by which tool the model found a file with, and
    the walks that do
    differ per mode are covered by their siblings - so recording them three times
    would buy three recordings of one assertion, at a real investigation each, on
    every re-record for ever. The pin's is the dearest: its near-miss is a whole
    mitigation attempt, answered by the model and then refuted, so one capture
    bills for two. The unreachable platform's is not, though it looks it - a
    platform that refuses an action ends that attempt without the model being asked
    anything, so its walk is one investigation like any other.
    """
    left_out = [f"--ignore={case}" for case in _the_cases_left_out_of(mode)]

    return [*_by_default("tests/e2e"), *left_out]


def _the_cases_left_out_of(mode: str) -> list[str]:
    """The case files `mode` does not run, for the reasons `_the_cases_for` gives.

    A list of its own because two sessions read it: the replay leaves these
    cases uncollected, and the recorder leaves out what only they replay, so
    that `record -- all` captures exactly the sets the mode's replay reads.
    """
    left_out = []

    if mode != _SEARCHING_BOTH_WAYS:
        left_out += [
            _THE_SCALE_OUT_CASE,
            _THE_PIN_CASE,
            _THE_UNREACHABLE_PLATFORM_CASE,
            _THE_UNDATED_FINDING_CASE,
            _THE_CATEGORISER_CASE,
            _THE_RESCHEDULED_SCORER_CASE,
            _THE_ENDINGS_WITHOUT_A_CAUSE_CASES,
            _THE_RESOLUTION_CASES,
            _THE_SYNOPSIS_CASE
        ]

    if mode == _SEARCHING_BY_GREP_ALONE:
        left_out.append(_CASES_ABOUT_THE_INDEX)

    return left_out


# The recorder's flag for a write-up captured over a walk already on disk.
# Spelled here as `scripts/record_incident.py` spells it, rather than imported:
# a noxfile that fails to import takes every session with it.
_RE_RECORDING_THE_WRITE_UP_ALONE: Final = "--postmortem-only"
# And for the executive synopsis captured over a walk and write-up on disk.
_RE_RECORDING_THE_SYNOPSIS_ALONE: Final = "--synopsis-only"
# And for the grounding judge's readings captured over a whole walk on disk.
_RE_RECORDING_THE_GROUNDING_JUDGE_ALONE: Final = "--grounding-judge-only"


@_a_session()
@nox.parametrize("mode", _CODE_SEARCH_MODES)
def record(session: nox.Session, mode: str) -> None:
    """
    Registers `record` as a nox session, parametrized once per way of finding
    code, i.e., runnable via
    `uv run python -m nox -s "record(mode='both')" -- <name> [<name> ...]` -
    for example `-- flag-toggle-red-herring`, or `-- all` for every recording
    that mode's replay reads - and with no mode named, `-s record -- all` does
    that for each mode in turn.
    Brings the same stack up as `e2e_replay`, but instead of running tests it
    drives **a real incident per name** through the Anthropic double in record
    mode, so the model's actual answers are stored as replayable recordings.

    Names alone: what each recording stages and which alert it fires is a
    mapping inside the script, because the world a recording was captured in
    has to be the world the case replaying it arranges. However many names are
    given, the stack is built, brought up and torn down **once** - it is the
    slow part of a run, and nothing about it differs per recording.

    Paid, and deliberately manual: it needs `ANTHROPIC_API_KEY`, spends tokens
    on one investigation per name, and overwrites the recordings it names. It
    exists because a recording is the one piece of evidence the offline suites
    rest on, and a recording captured by hand is one whose request nobody can
    prove matched what the adapter sends.

    The worker is pointed at the double exactly as in `e2e_replay` - which is
    what puts the double in the path at all - and the double forwards the call
    upstream because it was told to record rather than seeded. The intent reader is
    pointed at its own, as there, which nothing here records into:
    `scripts/record_classification.py` is what captures a classification.

    Parametrized by mode for the reason `e2e_replay` is: a recording is a queue
    of answers to a walk that was offered a particular set of tools, so a mode
    is not a label on the recording - it is the world it was captured in. The
    stack this brings up is the stack that mode runs, and the script stores
    what it captures under that mode's names. `grep` needs no run of its own
    unless its recordings are being refreshed: what is stored there is the walk
    Code-Fix took before retrieval by meaning existed.
    """
    os.environ["CODE_SEARCH"] = mode
    _run_against_the_stack(
        session,
        test_paths=[],
        service_env=_THE_MODEL_AT_ITS_DOUBLES,
        # `-m`, not the path: the script reuses the e2e suite's own world-reset
        # rather than keeping a second copy of it, and only the module form puts
        # the repo root on the path for `tests.` to resolve.
        command=["uv", "run", "python", "-m", "scripts.record_incident",
                 *(f"--leaving-out={case}" for case in _the_cases_left_out_of(mode))],
        # The double is the whole mechanism here: it forwards each call
        # upstream and saves what comes back, so a recording run needs it up
        # and pointed at even though every answer is the real model's.
        model_stands_in=True,
        # The stand-in, so a write-up re-recorded over an existing walk sees the
        # world that walk saw. With no anchor staged it is the shop unchanged.
        shop_stands_in=True,
        # A write-up, a synopsis or the grounding judge's readings re-recorded
        # alone run on the replay's clock, because everything before them is a replay:
        # the walk they follow was recorded against the world a replay draws,
        # and the paid calls take their seconds whatever the clock says. A
        # fresh capture stays on the real clock, where a real model's answer
        # takes the time it takes - and so does a walk recorded from one of its
        # answers on (`--from-answer`), though the answers before it replay. Its
        # paid calls are inside the walk, where the replay's faster clock would
        # age a staged change out of the window the walk looks back over while
        # the model thinks; and the arrivals it keeps are at a whole capture's
        # pace, which is what a replay's moves for a late question are built
        # against.
        on_a_simulated_clock=any(flag in session.posargs
                                 for flag in (_RE_RECORDING_THE_WRITE_UP_ALONE,
                                              _RE_RECORDING_THE_SYNOPSIS_ALONE,
                                              _RE_RECORDING_THE_GROUNDING_JUDGE_ALONE)),
        # The real repository, for the reason `e2e` uses it and one more. A
        # recording is a walk captured in a particular world, and the world a
        # code fix is decided by is the source Code-Fix reads - so a recording
        # captured against a fixture is only ever replayable against that same
        # fixture, and the day it drifts the corpus is of a walk through a
        # repository that no longer exists.
        github_stands_in=False
    )


@_a_session()
def stack(session: nox.Session) -> None:
    """
    Registers `stack` as a nox session, i.e., runnable via
    `uv run python -m nox -s stack`.
    Brings the same stack up as `e2e` and then holds it open instead of running
    tests, so the shop's console and Argus's own page can be watched side by
    side. Enter brings it down, and teardown is the same one the suites use -
    nothing is left running.

    Talks to the **real Anthropic API**, so it needs `ANTHROPIC_API_KEY` and
    spends tokens on every incident staged from the console. That is the point:
    a replayed answer was decided before anyone was watching, so a demo running
    on recordings shows the pipeline moving and proves nothing about the
    reasoning it is being watched for.
    """
    _run_against_the_stack(
        session,
        test_paths=[],
        command=["uv", "run", "python", "scripts/hold_the_stack.py"],
        # Slack, GitHub and PagerDuty as configured, which for a demo means the
        # real workspace, repository and account: the thing being demonstrated
        # is an incident reaching a person, a fix that person can open, and that
        # person ending it - and none of that reaches anybody at a double.
        slack_stands_in=False,
        github_stands_in=False,
        pagerduty_stands_in=False
    )


@_a_session()
def stack_replay(session: nox.Session) -> None:
    """
    Registers `stack_replay` as a nox session, i.e., runnable via
    `uv run python -m nox -s stack_replay`.
    Brings the same stack up as `e2e_replay` and holds it open, as `stack`
    does, for a scenario staged on the shop's console to be walked on the
    model's recorded answers - free, no model key, and every party a double but the
    shop's own world, which its stand-in draws as the recording saw it, and
    Slack, PagerDuty and the repository's writes, which are as `.env`
    configures them for `stack`'s reason: a walk reaches a person. Enter brings
    it down, through the teardown the suites use.

    The console drives it and `scripts/replay_the_stack.py` answers: which
    scenarios it can replay, and how each is loaded before the walk asks its
    first question, is said there. A replayed walk shows the pipeline moving and
    nothing about the reasoning, for `stack`'s reason - watch a judgement on
    `stack`, which pays for it.

    `both`, for `e2e_replay`'s reason: it is what a deployment runs and the only
    mode every recording is current in.

    The write tier proposes to the repository `.env` names, while every read is
    the double's: a walk's pull request is one a person can open, and the
    script points the double's `main` at the real commit the fixture was taken
    at, so the fix is committed onto a commit that repository holds. What the
    stack proposed is closed and its branches deleted on the way down.
    """
    os.environ["CODE_SEARCH"] = _SEARCHING_BOTH_WAYS

    _run_against_the_stack(
        session,
        test_paths=[],
        # `-m`, for `record`'s reason: the script loads each recording as the
        # e2e suite's own steps load it, and only the module form puts the repo
        # root on the path for `tests.` to resolve.
        command=["uv", "run", "python", "-m", "scripts.replay_the_stack"],
        service_env=_THE_MODEL_AT_ITS_DOUBLES,
        slack_stands_in=False,
        github_writes_stand_in=False,
        pagerduty_stands_in=False,
        model_stands_in=True,
        shop_stands_in=True,
        on_a_simulated_clock=True
    )

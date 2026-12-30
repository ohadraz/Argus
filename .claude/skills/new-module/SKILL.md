---
name: new-module
description: Scaffold a new module under `modules/` in the Argus uv workspace. Use when the user asks to add a new agent, service, or module to the project.
---

A module's directory, its package and its distribution share one name, with
underscores: `modules/log_source/`, `src/log_source/`, `argus-log_source`. Read a
small one beside this - `modules/log_source/` is a port and one adapter.

## Create

1. `modules/<name>/pyproject.toml`:
   - `[project]` with `name = "argus-<name>"`, `version = "0.1.0"`,
     `requires-python = ">=3.14"` and `dependencies` - the workspace packages its code
     imports, `argus-core` among them only if it imports the kernel, and every
     third party it imports itself. An adapter's client is not among them: it is an
     extra of the port's package, named for the vendor as the adapter's module is
     (`github = ["httpx2"]` under `[project.optional-dependencies]`), and each
     process that runs the adapter names that extra (`argus-code_host[github]`) in
     `modules/apps/pyproject.toml` - only a package named for its vendor lists the
     client in its own `dependencies`.
   - `[dependency-groups] dev` with `argus-argus_testkit` and whatever else its
     suite imports, each by name: CI installs one module at a time and refuses an
     import the module never declared, which a local run lets through.
   - `[tool.uv.sources]` with `{ workspace = true }` for every `argus-` package
     named in either.
   - `[build-system]` on hatchling, and `[tool.hatch.build.targets.wheel]
     packages = ["src/<name>"]`.
2. `modules/<name>/src/<name>/__init__.py` - the package's front door: a docstring
   saying what the package is for and what it offers, the imports, and `__all__`.
   Never code (`package-init-is-exports-only`).
3. `modules/<name>/src/<name>/py.typed` - empty.

Its suite goes in `modules/<name>/tests/<name>_test/`, with an `__init__.py` from
there down and none in `tests/`. Everything under `tests/` is off-limits to Claude:
propose each file in chat, whole (`tdd-new-behavior`).

## Join it to the workspace

1. `[tool.importlinter] root_packages` in the root `pyproject.toml`. A package that
   is not there is one no contract can be broken by; `nox -s guard_layering` fails
   until it is.
2. The layers, in the same file: the package goes in the lowest layer that has
   everything it imports beside it or beneath it. One that is in none may import
   anything; `nox -s guard_layering` names it.
3. The contracts, beside them: what it may know of the packages beneath it. Ask
   where that is not plain. An adapter joins the composition-root contract, which
   lets only a root in `apps` build it.
4. `docs/workspace-map.md`: a bullet beginning `` `modules/<name>/` `` that says what
   the module is for, what it offers, which rule holds its boundary and what it
   depends on. `nox -s guard_layering` fails on a package with no entry.
5. `modules/apps/pyproject.toml`, where a process runs it: the package in that
   process's extra, and in `[tool.uv.sources]`.

Other modules reach it through its `__init__`. A module of it that another package
has to name by path - an adapter, or one a rule tells apart from its package - is a
line in `THE_DOORS` in `scripts/layering/lists.py`, with why.

Do NOT edit `noxfile.py`: `_discover_suites()` finds every member of `modules/` or
`test_support/` with a `tests/` directory.

## Check

- `uv sync --all-packages` - never a bare `uv sync`, which leaves members'
  dependencies out. Report a resolution error rather than working round it.
- `uv run python -m nox --list` shows `test_module(module='<name>')` once the
  module has a suite.
- `uv run python -m nox -s guard_layering`, `lint` and `typecheck`.

## Test support

A new double, or a testkit, goes under `test_support/<name>/` instead. The hook
keeps everything there off-limits to Claude: propose it in chat. It gets a map entry
too, and needs no suite of its own - a double is held by the contract test or the
port's suite that runs it beside the real thing - so it stays out of discovery.

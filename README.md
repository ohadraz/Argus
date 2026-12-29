<p align="center">
  <img src="argus.png" alt="Argus - Incident Response Agent" width="320">
</p>

<h1 align="center">Argus</h1>
<p align="center"><em>An autonomous incident-response agent.</em></p>

---

## Problem

Production systems generate more alerts than humans can triage. Today an on-call engineer reads the alert, correlates it with recent changes (deploys, flags, config), forms a hypothesis, mitigates, finds root cause, fixes it, and documents it - slow and inconsistent across engineers.

## What Argus is

Argus receives an alert via webhook and runs that workflow autonomously: investigate, mitigate reversible causes, propose a code fix, report status live, and produce a postmortem once resolved - escalating to a human when it can name no cause or has nothing left it may try. It's not "a chatbot with tools": it reasons under uncertainty, takes real (reversible) actions, tracks its own hypothesis history to avoid repeating failed attempts, and knows when to stop and hand off.

Argus is a **multi-agent system**: an orchestrator delegates to specialized parts (the Investigator and Code-Fix agents, the Mitigator, the Communicator and the Postmortem Writer) that investigate alerts, take reversible mitigation actions, propose code fixes via PR, and write postmortems - against a self-contained Target Service and Target Environment it builds and controls, not real infrastructure.

This project is the team course project for [The AI Institute](https://www.theinstituteai.org.il/en/the-institute-and-ben-gurion-university/)'s program (in partnership with Ben-Gurion University), taught by Tamar - built around the course's three pillars: software engineering methodologies (spec-driven and test-driven development), practical AI tooling (the Claude ecosystem, agent frameworks), and the theory needed to reason about what's actually being built.

## Development conventions: TDD

This project follows strict test-driven development: **tests are a human-owned contract, and AI coding agents may not write them.** No agent creates, edits, or deletes files under any `tests/` directory (root `tests/` and every `modules/*/tests/`) or anywhere under `test_support/` - the testkits and every test double, since an agent able to reshape an assertion helper or a double could turn a suite green without the code being right. For Claude Code this is enforced mechanically by a hook (`.claude/hooks/block_test_writes.py`), not just by convention. An agent proposes a test as text in conversation; a human adds it by hand; only then does the agent implement against it.

See [`AGENTS.md`](AGENTS.md) for the full, tool-agnostic policy and its rationale, and [`CLAUDE.md`](CLAUDE.md) for Claude-Code-specific project conventions.

## Architecture at a glance

Argus runs as several processes, each started by its own composition root in `modules/apps` (`python -m apps.<process>`):

- **`webhooks`** - what other systems deliver to: receives signed alerts (`/webhooks/alerts/<sender>`), code pushes and chat and on-call deliveries, and records them; an alert becomes an incident with a run queued for it.
- **`web`** - serves Argus's own incident pages and postmortems, and receives alerts too, unsigned.
- **`worker`** - claims queued runs and walks each incident through the **`orchestrator`**: a LangGraph `StateGraph`, checkpointed in Postgres, that moves an incident from `acknowledged` through `investigating` and `mitigating` to an ending (`mitigated`, `resolved`, `recommended`, `escalated`, `disproven` or `withdrawn`), with a `fixing` step for Code-Fix.
- **`read_mcp` and `write_mcp`** - the two MCP servers the agents' tools are served from, split by autonomy tier rather than by integration: reads on one, writes on the other.
- **`relay`**, **`intent_reader`**, **`deliverer`**, **`indexer`** and **`schema`** - posting to the chat, understanding what people reply, carrying what each incident tried into long-term memory, keeping the index of the Target Service's source current, and applying the database schema.

The packages those processes are built from, by role:

- **The agents and delegates** - `investigation_agent`, `codefix_agent`, `mitigation`, `communication`, `postmortem_writing`, plus `message_intent` (the Intent Reader) and `executive_synopsis`.
- **The tool tiers** - `read_mcp_server`/`read_mcp_client`, `write_mcp_server`/`write_mcp_client`, sharing `mcp_transport`.
- **Ports, each named for its role with adapters named for the vendor** - `deployment_platform` (Argo CD), `flag_provider` (Unleash), `code_host` (GitHub), `chat_platform` (Slack), `oncall_source` (PagerDuty), `alert_source` and `alerting_platform` (Grafana), `push_source` (GitHub), `metrics_source` (Prometheus), `revenue_source` (Stripe), `exchange_rate_source` (Frankfurter), `pay_band_source` (BambooHR), `cache_store` (Redis), `log_source`, `service_register`, and the model, vector-store and embedding adapters `llm_anthropic`, `vector_store_qdrant`, `embedding_fastembed`.
- **Records and memory** - `postgres` (connections and the Alembic schema), `incident_record`, `incident_memory`, `repository_index`.
- **Saying and costing** - `wording`, `narration`, `grounded_writing`, `postmortem_rendering`, `postmortem_sources` (what a postmortem asks of the world), `incident_cost`.
- **The kernel and shared plumbing** - `core` (the primitives every module needs, the vector-store and embedding ports, the base settings are declared on), `code_reading` (which language a source file is in, and what that language says of it), `background_loop`, `http_applying`, `signed_delivery`, `telemetry`.
- **Contracts, each what one context's readers share** - `evidence_contract`, `investigation_contract`, `mitigation_contract`, `fix_contract`, `conversation_contract`, `postmortem_contract`, `incident_events`, and `target_repository`, the service's repository.

What every module and test double is for, and the rule each boundary holds, is in [`docs/workspace-map.md`](docs/workspace-map.md). Component-by-component detail, the data model, the tool-integration strategy, and every locked-in design decision are in [`docs/spec-and-architecture.md`](docs/spec-and-architecture.md).

## Repository structure

This is a [`uv` workspace](https://docs.astral.sh/uv/concepts/workspaces/) - each member under `modules/` and `test_support/` is an independently versioned package with its own `pyproject.toml`, resolved together by one `uv.lock`:

```
modules/                        # Argus itself: the packages above, each with its own tests/
test_support/                   # the testkits and every test double - dev dependencies only

tests/
├── e2e/                        # full stack via docker-compose
├── integration/                # cross-module, against postgres and the doubles
├── contract/                   # each double against the party it stands in for
├── eval/                       # the model's answers judged, the recorded fixes graded
└── scripts/                    # the suites of the scripts under scripts/

docs/spec-and-architecture.md   # the spec - source of truth
docs/workspace-map.md           # every module, port, adapter and boundary
docs/failure-modes.md           # which kinds of incident Argus handles, and which to build next
openspec/                       # change proposals, design docs, delta specs
scripts/                        # guards and stack helpers the nox sessions run
noxfile.py                      # every task: lint, typecheck, guards, suites, stacks
```

## Getting started

**Prerequisites:** Python 3.14, [`uv`](https://docs.astral.sh/uv/), Docker, and Google Chrome for `web_pages`'s own tests. The stack and several suites also need the demo Target Service, [`Argus-Demo-Target-App`](https://github.com/ohadraz/Argus-Demo-Target-App), checked out beside this repository (`../Argus-Demo-Target-App`).

```bash
uv sync --all-packages
cp .env.example .env    # then fill in the secrets at its top
```

Run the end-to-end suite for free - the whole docker-compose stack, including the Target Environment, with every model answer replayed from a committed recording (what CI runs on every push):

```bash
uv run python -m nox -s "e2e_replay(mode='both')"
```

### Watch Argus work

Two demos, each runnable two ways. Either way, stage a scenario on the shop's console at http://localhost:8080 and follow Argus walking it at http://localhost:8000.

- **Free** - every model answer replayed from a committed recording, so no model key and nothing spent. Slack, PagerDuty and the pull requests are real: a walk reaches a person.
- **Paid** - the real Anthropic API, so a walk is a real judgement and spends tokens on every incident staged.

With nox, Argus runs on the host, beside the Target Environment's containers. Enter brings it down:

```bash
uv run python -m nox -s stack_replay   # free
uv run python -m nox -s stack          # paid
```

With Docker Compose alone, every process runs in a container, and nothing is needed on the host but Docker and the two checkouts:

```bash
docker compose -f docker-compose.demo-free.yml up --build    # free
docker compose -f docker-compose.demo-paid.yml up --build    # paid
docker compose -f docker-compose.demo-free.yml down -v       # the same -f file to stop it
```

`down -v` is how a compose demo ends: it closes the pull requests the demo opened, deletes their branches and empties its volumes. Bring it up again only from there - the free demo's doubles keep nothing across a restart, while its database would. The first build takes about a minute and a half, and a rebuild with nothing changed about twenty seconds.

What `.env` needs:

- **Both:** `GITHUB_TOKEN`, and your fork's name as the `repository` in `TARGET_REPOSITORIES`, for the pull requests; `SLACK_BOT_TOKEN`, `SLACK_WAR_ROOM_CHANNEL` and `SLACK_SIGNING_SECRET`, for the war room. `PAGERDUTY_API_KEY` and `PAGERDUTY_WEBHOOK_SECRET` page someone too; left empty, nobody is paged.
- **Paid only:** `ANTHROPIC_API_KEY`, and `GITHUB_READ_TOKEN` past GitHub's 60 unauthenticated reads an hour. The paid demo refuses to start while `../Argus-Demo-Target-App` has a commit GitHub does not, because Code-Fix reads the repository from GitHub.

A reply in Slack, a press of a button there and a resolution in PagerDuty reach Argus as webhooks, on port 8001. For those to arrive, point a tunnel at it (`cloudflared tunnel --url http://localhost:8001`, or `ngrok http 8001`), and give the tunnel's address to the Slack app and the PagerDuty webhook. The pages are on port 8000, and a link to one in a Slack message opens on this machine. For links that open anywhere, point a second tunnel at port 8000 and set `ARGUS_BASE_URL` to its address. Without a tunnel, the demos still walk; nothing from outside reaches them.

**Security is knowingly left aside.** This is a course project about the agent, so Argus has no login and no identity provider, and both its ports may be opened to anybody. Whoever reaches the pages can read every incident and end any of them. That is a decision, not an oversight (`docs/spec-and-architecture.md` §14).

Other useful sessions - `uv run python -m nox --list` shows the full set:

```bash
uv run python -m nox -s unit                # every unit test, suites side by side, no containers
uv run python -m nox -s "test_module(module='<name>')"  # one module's unit, component and integration tests
uv run python -m nox -s test_all            # every module's full suite
uv run python -m nox -s lint                # ruff, whole repo
uv run python -m nox -s typecheck           # mypy (strict), modules/, test_support/ and tests/
uv run python -m nox -s guard_layering      # module boundaries: import-linter plus the repo's own checks
uv run python -m nox -s guard_e2e_boundary  # enforces e2e-test placement rules
uv run python -m nox -s schema              # applies the schema to a development database - drops it first
```

`nox -s e2e` runs the same suite against the **real** Anthropic API: it needs the key in `.env` and spends tokens on every case.

## Configuration

Every setting Argus reads is listed in [`.env.example`](.env.example), each commented out with its default, or set to the demo's value where it has none; copy it to `.env` (gitignored) and fill in the secrets at the top. What each setting means is written beside its declaration, in the settings class of the package that reads it. The database defaults (`argus`/`argus` at `localhost:5432`) match the local `docker-compose.yml` Postgres service. Nothing sensitive is ever hardcoded.

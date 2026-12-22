## Context

`noxfile.py` builds every stack in `_run_against_the_stack`. Postgres, Qdrant and the Target Environment run in Docker (`docker-compose.yml`, which `include`s the shop's compose file, plus `docker-compose.replay.yml` when the shop is served through its stand-in). Every Argus process and every double runs as a local Python process on the host (`_LOCAL_SERVICES`). Settings are handed to each process through the session's environment: the shared ones in `_E2E_SETTINGS`, the per-world ones in `_SLACK_AT_THE_DOUBLE`, `_GITHUB_AT_THE_DOUBLE`, `_PAGERDUTY_AT_THE_DOUBLE` and `_THE_MODEL_AT_ITS_DOUBLES`. Every address is `localhost`.

`stack` (paid) and `stack_replay` (free) are two callers of that function. `stack_replay` also runs `scripts/replay_the_stack.py`, which imports `tests.e2e.framework` and the doubles' packages, and addresses the stack at hard-coded `localhost`/`127.0.0.1` ports. Those modules are under `tests/` and `test_support/`, which Claude may not edit.

The suites keep running Argus as local processes: `tests/e2e` suspends the worker by pid and points single processes elsewhere, neither of which a container gives for free.

## Goals / Non-Goals

**Goals:**
- `docker compose -f docker-compose.demo-paid.yml up --build` and `docker compose -f docker-compose.demo-free.yml up --build`, each a whole demo, with `down -v` taking it all away.
- `nox -s stack` and `nox -s stack_replay` keep working, so either demo comes up either way.
- The same world as `stack` and `stack_replay`: the same settings, the same order of startup, the same reset between walks (free) and none (paid), and the same repository cleanup.
- No edit to any module, to `tests/` or `test_support/`, or to the Target Service's repo.

**Non-Goals:**
- Deploying to a cloud host (spec's item 11, "Railway or similar"). Images built here are the first half of that, but no registry, ingress or host is chosen.
- Containerizing the suites (`e2e`, `e2e_replay`, `record`).
- A public address for inbound webhooks (Slack interactivity, GitHub push, PagerDuty resolution). That stays the deployment's to provide (spec §13), and the README says how to point a tunnel at port 8000, as now.
- Running both demos at once. Both publish 8000 and 8080, so the second `up` fails on the bind.

## Decisions

### One Dockerfile for every Argus process, one image per process
`images/argus/Dockerfile` takes a build argument `PROCESS` (`web`, `worker`, `read_mcp`, `write_mcp`, `deliverer`, `indexer`, `relay`, `intent_reader`, `schema`) and runs `uv sync --frozen --no-dev --no-editable --package argus-apps --extra $PROCESS`, then `CMD ["python", "-m", "apps.$PROCESS"]`. The base is `python:3.14-slim`, with `uv` copied from its official image. A process that embeds (`worker`, `read_mcp`, `deliverer`, `indexer`) downloads its fastembed model at build time, so a demo does not wait on that download at boot or fail offline.

- *Alternative, one image with every extra:* rejected. Spec §20.1 says installing a process installs what it runs, and the web process installs no agent and no LangGraph. One image would say otherwise in the place a deployment reads it.
- *Alternative, a Dockerfile per process:* rejected. Nine files that differ by one word would drift.

### Every demo-only file sits beside the base compose file, and each demo is one file a person names
- `compose/demo.yml` holds what both demos run: the Argus services, the schema job, the index pass and the janitor (below).
- `docker-compose.demo-paid.yml` sets `name: argus-demo-paid` and `include`s `[docker-compose.yml, compose/demo.yml, compose/demo-paid-overrides.yml]`. The preflight, and `index`'s wait on it, are in the overrides file: only a later file in the list can add to an included service.
- `docker-compose.demo-free.yml` sets `name: argus-demo-free`, `include`s `[docker-compose.yml, docker-compose.replay.yml, compose/demo.yml, compose/demo-free-overrides.yml]`, and adds the stand-ins, the driver and the clock epoch.

An `include` whose `path` is a list merges its files the way `-f` does. That is the only way to override an included service, since a service named both in a file and in what it includes is a conflict. So every change the free demo makes to a shared service (the worker's and intent reader's model address, the read tier's GitHub address, the clock) lives in `compose/demo-free-overrides.yml`. `docker-compose.yml` and `docker-compose.replay.yml` are used unchanged, so the suites and the demos describe the Target Environment from one source.

The `name:` keys give each demo a compose project of its own, apart from every project the noxfile names.

### Argus services address each other by service name, set in compose
Each Argus service gets `env_file: .env` for secrets and vendor settings. Its `environment:` sets the addresses, which take precedence over `.env`: `DATABASE_HOST=postgres`, `QDRANT_URL=http://qdrant:6333`, `TARGET_SERVICE_URL=http://target-service:8000`, the tiers' URLs, `PROMETHEUS_BASE_URL=http://target-service:8000/prometheus`, and so on. `ARGUS_BASE_URL` is `http://localhost:8000` unless `.env` names a tunnel, because a link in Slack is opened by a person's browser, and Slack and PagerDuty deliver to the same address.

Every setting whose default is an address on `localhost` has to be set here: in a container `localhost` is the container. `nox -s guard_compose_demo` fails on one that is not, and on a process `_LOCAL_SERVICES` starts that `compose/demo.yml` lacks.

The settings that are not addresses (verification timeout, reporting lag, the Argo CD stand-in's token and accounts, the index interval, intent poll, memory on, the fixture keys for the shop's Stripe-, HR- and Frankfurter-shaped endpoints) are what `_E2E_SETTINGS` says today. They move to `compose/stack.env`, which compose loads as an `env_file` and the noxfile parses into `_E2E_SETTINGS`, so the suites and the demos cannot disagree about them. Addresses stay per world, because they are what differs.

### The free demo's stand-ins share one network namespace, as on the host
`replay_the_stack.py` and the framework it imports reach the doubles at `127.0.0.1`, the shop at `localhost:8080`, Argus's page at `localhost:8000` and the flag provider's database at `localhost:5433`. These addresses are in `tests/` and `test_support/`.

So the free demo runs them the way the host does: in one network namespace. A `stand-ins` service holds the namespace and publishes nothing. The model double, its grounding-judge and intent siblings, the repository double and the driver each run as a service with `network_mode: service:stand-ins`, all from one image (`images/argus-demo-stand-ins/Dockerfile`: the whole workspace with its dev group, `scripts/` and the committed recordings, plus `socat` and the `git` the repository double diffs a file's two versions with).

The free demo needs no model key: the worker and the intent reader are given a placeholder, so the doubles answer and `.env`'s key can never be spent.

The doubles run under `uvicorn <module>:app --host 0.0.0.0 --port <their port>`, so Argus's containers can reach them at `stand-ins:<port>`, while the driver still reaches them on loopback. A `socat` forwarder in the same namespace forwards each other `localhost` port the driver reaches (8000 to `web`, 8080 to `target-service`, 5433 to the flag provider's database, and the flag provider's API) to its service. That list is taken from what the driver's imports actually address, not guessed.

- *Alternative, make those addresses configurable:* this is the cleaner end state, but it edits `tests/e2e/framework` and four doubles, all hand-applied. It stays open as a follow-up; nothing here depends on it.
- *Alternative, `network_mode: host`:* rejected. On Docker Desktop it is a beta setting a person has to turn on, and it is unavailable on older versions.

### The free demo's clock epoch is written once and read by every party
The free demo runs at `SIM_CLOCK_SPEED=10`, as `stack_replay` does and was measured to walk its recordings correctly. Every party has to agree on one `SIM_CLOCK_EPOCH`, and compose cannot compute a value at `up`.

So an `epoch` one-shot service writes `time.time()` to `/clock-epoch/epoch`, on a volume of its own (`/clock` is the shop's `sim-clock` volume, which the Target Environment's compose file owns). It writes only when the file is not there: a second `up` leaves the parties it does not recreate on the instant they read at their start, so a new one would split the clocks. `down -v` starts the clock again. Every other service that reads the clock depends on it and reads that file:
- Argus's image runs a small entrypoint that exports `SIM_CLOCK_EPOCH` from the file, when it is there, before `exec`-ing the process. The stand-ins image uses the same entrypoint, so the doubles need nothing more.
- The shop's `sim-clock` and `target-service` get an `entrypoint` doing the same in `compose/demo-free-overrides.yml`.
- Postgres and the shop's other faked containers already read `sim-clock`'s offset file.

The paid demo mounts no epoch, so the entrypoint exports nothing and every party reads the real clock, as `stack` does.

- *Alternative, run the free demo on the real clock:* rejected. It is unmeasured against the recordings, and walks take ten times longer.
- *Alternative, a launcher script that computes the epoch:* rejected. It brings back the host-side tool this change removes.

### Schema, index, then services, by `depends_on`
`schema` (`python -m apps.schema`, no `--destroy`, since a fresh volume is empty anyway) runs once postgres is healthy. `index` (`python -m apps.indexer --once`) runs once the schema job has completed. In the free demo it also waits for the repository double, and in the paid demo for the preflight. Every Argus service waits on `index` completing successfully, which also waits on the schema. Qdrant has no healthcheck (distroless), so `index` gets `restart: on-failure` with a bounded retry count for the seconds between Qdrant running and Qdrant ready.

### A janitor cleans the real repository on the way up and on the way down
A `janitor` service, from the write tier's image plus `scripts/`, runs `scripts/clean_the_repository.py` when it starts and reports healthy afterwards. On SIGTERM it runs the script again and exits, with `stop_grace_period: 60s`. `write_mcp` depends on it being healthy, so no walk can propose before leftovers are gone. `down`, and Ctrl+C on a foreground `up`, both send SIGTERM, so either way the cleanup runs while the network is still up.

The janitor reads only `.env`, so in the free demo it cleans the real repository, which is the one the write tier proposed to.

- *Alternative, document a cleanup command to run before `down`:* rejected. It is the step people skip, and a skipped step is what the next demo's audience sees.

### The paid demo's preflight is a script both nox and compose run
`_refuse_a_target_service_the_model_cannot_see` moves from the noxfile to `scripts/refuse_an_unpushed_shop.py`, and `e2e` and `record` call it from there. The paid demo runs it as a one-shot `preflight` service with the sibling checkout mounted read-only. It asks the remote over HTTPS, so no SSH key is needed in the container, and it runs git with `safe.directory` set for the mount. `index` depends on it completing successfully.

### `nox -s stack` and `nox -s stack_replay` stay beside the compose files
Either demo can be brought up both ways: through nox, with Argus as local processes, or through compose, with Argus in containers. What could drift between the two ways is shared rather than written twice:
- The non-address settings come from `compose/stack.env`.
- The free demo's per-walk reset is `scripts/replay_the_stack.py`, the same in both.
- The repository cleanup is `scripts/clean_the_repository.py`.
- The preflight is `scripts/refuse_an_unpushed_shop.py`.

What stays written twice is the process list and each world's addresses (`_LOCAL_SERVICES` and the `_..._AT_THE_DOUBLE` maps against the compose services), because a local process and a container are addressed differently.

`scripts/replay_the_stack.py` keeps its wait for Enter and the release file, which nox uses. It also turns SIGTERM into the same stop, which is how compose ends it.

## Risks / Trade-offs

- [The non-address settings drift between `compose/demo.yml` and the noxfile] → Both read `compose/stack.env`. Only addresses are written twice, and those are what each world sets differently.
- [A process added to `_LOCAL_SERVICES` is never added to `compose/demo.yml`, so the compose demos silently lack it] → A guard compares the two process lists and fails, naming the missing process. It lands report-only until it has gone green once.
- [The forwarder's port list misses an address the driver reaches] → The list is built by reading the driver's imports, and the acceptance walk (tasks) exercises every reset step after a walk, which is where every such address is reached.
- [A list-path `include` that overrides a service the base file itself `include`s from the shop's repo behaves differently from `COMPOSE_FILE`] → This is the first thing built, checked with `docker compose config` against what the nox stack's `COMPOSE_FILE` yields for `target-service`.
- [Images go stale after a code change or a re-record] → Every documented command is `up --build`. The build cache makes an unchanged rebuild take seconds.
- [Windows line endings break the entrypoint script inside the image] → `.gitattributes` pins `*.sh` to LF.
- [A first build is slow (nine images, fastembed models)] → The images share the `uv sync` cache mount and the model layer. This is measured once in tasks and stated in the README, not guessed.
- [The janitor's SIGTERM cleanup is cut off when Docker kills it at the grace period] → 60s against a cleanup that takes a few seconds for a handful of pull requests, and the next `up` cleans whatever is left anyway.

## Migration Plan

Local only, with nothing deployed. The nox sessions keep working as they do now, and the README, `CLAUDE.md` and `docs/workspace-map.md` add the compose way beside them. Rolling back is reverting the change.

## Open Questions

- None blocking. A follow-up worth having: make the driver's and doubles' addresses configurable (hand-applied test edits), which would let the stand-ins drop the shared namespace and the forwarder.

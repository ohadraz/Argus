## 1. Compose groundwork

- [x] 1.1 Prove a list-path `include` of `[docker-compose.yml, docker-compose.replay.yml]` yields the same `target-service` as today's `COMPOSE_FILE`: diff the two `docker compose config` outputs
- [x] 1.2 Move `_E2E_SETTINGS`' non-address values to `compose/stack.env`, and have the noxfile parse that file into `_E2E_SETTINGS`. Addresses stay in the noxfile
- [x] 1.3 Add `.dockerignore` (`.venv`, `.git`, `.claude`, `__pycache__`, `.e2e-reports`, `measurements`) and pin `*.sh` to LF in `.gitattributes`

## 2. Argus images

- [x] 2.1 Write `images/argus/Dockerfile` with a `PROCESS` build arg: `uv sync --frozen --no-dev --no-editable --package argus-apps --extra $PROCESS`, the fastembed model baked in for the processes that embed, and `scripts/` copied
- [x] 2.2 Write `images/argus/entrypoint.sh`: export `SIM_CLOCK_EPOCH` from the epoch file when it exists, then `exec` the process
- [x] 2.3 Build all nine images, and record the cold and warm build times for the README
  - Measured 2026-12-22, all nine in parallel on a fresh builder: cold (no cache, no base images) 90s, warm (nothing changed) 21s. Sizes 257MB (relay) to 901MB (worker).

## 3. Shared demo services (`compose/demo.yml`)

- [x] 3.1 Add `schema`, `index` (`--once`, bounded `restart: on-failure`) and the eight long-running Argus services, each with `env_file: .env` and `compose/stack.env`, addresses set by service name, and `depends_on` ordering schema → index → services
- [x] 3.2 Add `janitor`: runs `scripts/clean_the_repository.py` on start, reports healthy afterwards, runs it again on SIGTERM; `stop_grace_period: 60s`; `write_mcp` waits for it to be healthy
- [x] 3.3 Publish only `web` on 8000. Check the shop's alert webhook (`host.docker.internal:8000`) reaches it

## 4. Paid demo

- [x] 4.1 Move `_refuse_a_target_service_the_model_cannot_see` to `scripts/refuse_an_unpushed_shop.py` (asking the remote over HTTPS, with `safe.directory` set for a mounted checkout), and have `e2e` and `record` call it
- [x] 4.2 Write `docker-compose.demo-paid.yml`: `name: argus-demo-paid`, the include list, and a `preflight` one-shot with the sibling checkout mounted read-only, which `index` waits on
  - The preflight and `index`'s wait on it are in `compose/demo-paid-overrides.yml`, last in the include list: only a later file in the list can add to an included service. The include's `env_file: compose/stack.env` fills what the shop's compose file interpolates (`ARGOCD_ACCOUNTS`, the reporting lag), nested include included.
- [x] 4.3 Check the preflight refuses: with an unpushed commit in the shop's checkout, `up` stops before any Argus service and names the commit
  - An unpushed commit in a clone is refused naming it; a dirty checkout stops `up` with every Argus service "not started". A clean Windows checkout first read as 72 files changed in the container (Git for Windows' CRLF): the script compares with `core.autocrlf=input`.

## 5. Free demo

- [x] 5.1 List every `localhost`/`127.0.0.1` address `scripts/replay_the_stack.py` reaches, by reading it and its imports
  - Fixed in code, so served in the namespace: the model double `127.0.0.1:8091`, the grounding judge's `:8088`, the intent reader's `:8098`, the repository double `:8096` (the doubles themselves), and forwarded by `socat`: Argus's page `localhost:8000` → `web:8000`, the shop `localhost:8080` → `target-service:8000`, the flag provider's database `localhost:5433` → `unleash-db:5432`.
  - Read from settings, so set by service name in the driver's environment: Argus's database, Qdrant, the flag provider's API (`UNLEASH_BASE_URL`), and the repository's reads (`GITHUB_API_URL`, the double on loopback).
- [x] 5.2 Write `images/argus-demo-stand-ins/Dockerfile`: the workspace with its dev group, `scripts/`, the recordings and `socat`
- [x] 5.3 Make `scripts/replay_the_stack.py` also stop on SIGTERM, keeping Enter and the release file for nox
- [x] 5.4 Write `compose/demo-free-overrides.yml`: the model addresses for `worker` and `intent_reader`, the repository double for every reader of GitHub but `write_mcp` and `janitor`, `SIM_CLOCK_SPEED=10`, and epoch-reading command wrappers for `sim-clock`, `target-service` and the doubles
  - The epoch is on a volume of its own, `clock-epoch` at `/clock-epoch`: `/clock` is the shop's `sim-clock` volume, which the Target Environment's compose file owns. The doubles get no wrapper: they run from the stand-ins image, whose entrypoint is Argus's. The worker and intent reader get a placeholder model key, so the free demo needs none and cannot spend `.env`'s.
- [x] 5.5 Write `docker-compose.demo-free.yml`: `name: argus-demo-free`, the include list, `epoch`, `stand-ins` (the namespace), the four doubles under `uvicorn --host 0.0.0.0` and the driver on `network_mode: service:stand-ins`, and the `socat` forwarder for the addresses from 5.1
- [x] 5.6 Check every party reads one clock: compare Argus's, a double's, the shop's and Postgres's simulated time on a running demo
  - Measured 2026-12-22: each party's simulated time, read by `docker exec`, fell inside the window the shared formula gives for the instants the read started and ended (4-13 simulated seconds wide at speed 10) - the worker, the model double, the shop's stand-in and Postgres alike.

## 6. Acceptance: walk both demos as a person would

- [x] 6.1 Free demo, walks of fft, bad-deployment and monitoring-configuration-drift through the browser driver: each walks as its case asserts, each pull request answers 200, postmortem links and PDFs answer, 0 recalls, and model-input divergence is at or below the `stack_replay` baseline (1–2 parts)
  - Walked 2026-12-22 on a fresh stack: fft mitigated by the flag's revert, bad-deployment by a rollback, mcd escalated with a draft pull request; every recorded answer asked for; divergence 1, 2 and 0 parts; every pull request, page, PDF and GitHub link answered 200; no recall.
  - What the first walks found, fixed: `GRAFANA_BASE_URL` and `SERVICE_REGISTRY_BASE_URL` were missing from the containers' addresses, so the read tier asked `localhost:8080` for the alert rule and the investigation lost the rule's series; the stand-ins image lacked `git`, which the repository double diffs a file's two versions with, so every comparison naming a changed file answered 500.
- [x] 6.2 Free demo, the same scenario twice in a row: the second walk follows its recording and opens a pull request of its own
  - Walked 2026-12-22: fft twice; both mitigated by the flag's revert with every recorded answer asked for and 1 part diverged, the second opening pull request #724 beside the first's #723.
- [x] 6.3 Free demo, `down -v`: no open Argus pull request, no `argus/*` branch, no container or volume of the project. A suite's project left running beside it is untouched
  - Checked 2026-12-22, after seven walks: `down -v` exited 0 and closed all five open pull requests (#720-#724); no `argus/*` branch, and no container, volume or network of `argus-demo-free`. A module suite's postgres and clock, up under their own project as `test_module` brings them, kept running with their volume.
- [x] 6.4 Free demo, killed with `docker kill` and brought up again: the janitor closes what was left before the first walk
  - Checked 2026-12-22: fft walked to mitigated and opened #726; after `docker kill` and `up`, the index pass caught up from the commit the forgotten repository double no longer held (considering everything, as code_host now answers a comparison naming an unheld commit) instead of failing, the janitor closed #726 and deleted its branch before the driver staged anything, and fft walked again to mitigated with all 12 recordings asked, opening #727.
- [x] 6.5 Paid demo, without a walk: every service is up, the preflight passes, the index pass read the real repository, the worker's container has the key from `.env` and reaches the API (a free `GET /v1/models`), and `down -v` leaves no container or volume
  - Checked 2026-12-22: every long-running service up, the five one-shots (preflight, schema, index, both flag seeds) exited 0; the index built at the real `main`, f42e787, from `https://api.github.com`; the worker's key hashes as `.env`'s, with no model address set, and `GET /v1/models` answered 200 from inside it; `down -v` exited 0 and left no container, volume or network.

## 7. Keep both ways in step, and document

- [x] 7.1 Check `nox -s stack_replay` still walks after the shared changes (stack.env, the SIGTERM stop, the preflight's move): one walk of fft, with its pull request answering 200 and `down` cleaning the repository. Add a guard that fails when `_LOCAL_SERVICES` names a process `compose/demo.yml` lacks, report-only until it has gone green once
  - Walked 2026-12-22: fft mitigated by the flag's revert, every recorded answer asked for, 1 part diverged, pull request #725 answering 200; the release file ended the session, which closed #725 and left no `argus/*` branch.
  - `nox -s guard_compose_demo` (`scripts/guard_compose_demo.py`) also fails on a setting whose default is on `localhost` and that `x-argus-addresses` does not set - the class of 6.1's Grafana miss. A report-only step in CI's `guards` job until a run has gone green.
- [x] 7.2 README: both demos' commands both ways (nox and compose), what `.env` needs for each, build times from 2.3, and how to point a tunnel at 8000 for inbound webhooks
- [x] 7.3 `CLAUDE.md`, `docs/workspace-map.md`: the compose files and images beside the nox sessions
- [x] 7.4 `docs/spec-and-architecture.md` §19 and §20: which processes ship an image and how the demos come up, written as the design rather than as a change (`spec-doc-style`)
- [x] 7.5 CI: a job that builds every image, report-only until it has gone green once
  - Green on a02c16e0's run 2026-12-22, as was `guard_compose_demo`'s step: both enforce from then, the guard among the `guards` job's sessions.
- [x] 7.6 `nox -s lint`, `typecheck`, `guard_layering`, then `test_all` (the noxfile and shared settings changed), with `e2e_replay` left to push CI
  - Ran 2026-12-22: lint, typecheck, guard_layering and guard_compose_demo green; `test_all` 43 of 43 after code_host's change to a comparison naming an unheld commit, and repository_index's suite again after its warning was reworded to match.

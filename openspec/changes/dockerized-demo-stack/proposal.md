## Why

The two demo stacks, `nox -s stack` (paid, real model) and `nox -s stack_replay` (free, recorded answers), exist only as nox sessions. They start nine Argus processes and up to four doubles as local Python processes, so running a demo needs `uv`, the workspace's virtualenv and this repo's task runner. A demo should come up from Docker alone, with one command per demo, the way a reader of the README would expect.

## What Changes

- An image for every Argus process (`web`, `worker`, `read_mcp`, `write_mcp`, `deliverer`, `indexer`, `relay`, `intent_reader`, and the `schema` job). They are built from one Dockerfile, and each installs only its own process's extra of `apps`.
- An image for the free demo's stand-ins: the three model doubles, the repository double and the replay driver (`scripts/replay_the_stack.py`), with the committed recordings.
- Two compose files at the repo root, one per demo, each brought up with one `docker compose -f <file> up` and taken down with one `docker compose -f <file> down -v`:
  - **paid**: the real model, with Slack, GitHub and PagerDuty as `.env` configures them. This is `stack`'s world.
  - **free**: every model answer is replayed and every repository read comes from the double, while Slack, PagerDuty and pull requests are real. This is `stack_replay`'s world: the replay overlay for the shop, the simulated clock, and the reset between walks.
- The schema job and one indexing pass run as one-shot services that every Argus service waits on, as the nox stack orders them now.
- Taking a demo down closes the pull requests it opened and deletes their branches. Bringing one up first cleans anything a killed demo left behind.
- The paid demo refuses to start while the Target Service's checkout has commits GitHub does not, as `stack` does now.
- `nox -s stack` and `nox -s stack_replay` stay, so either demo can be brought up through nox or through compose. Both ways read one file for the settings that are not addresses, and share the replay driver, the repository cleanup and the preflight, so they cannot drift apart on any of those. The suites (`e2e`, `e2e_replay`, `record`) keep running Argus as local processes, unchanged.
- The spec's deployment and repository-structure sections (§19, §20) say which processes ship an image and how the two demos are brought up.

## Capabilities

### New Capabilities
- `demo-stack`: bringing either demo up and down with Docker alone, covering what each demo reaches for real, what each cleans between walks and when it goes down, and how it stays apart from a suite's stack.

### Modified Capabilities
<!-- None: `e2e-replay` and `simulated-clock` keep their requirements; the suites are untouched. -->

## Impact

- New: `images/argus/Dockerfile`, `images/argus-demo-stand-ins/Dockerfile`, `docker-compose.demo-paid.yml`, `docker-compose.demo-free.yml`, a `.dockerignore`, and a small entrypoint for the shared clock epoch.
- Changed: `noxfile.py` reads its non-address settings from `compose/stack.env` and calls the preflight from `scripts/`. `scripts/replay_the_stack.py` also runs inside a container, stopping on SIGTERM as well as on Enter or the release file. `scripts/clean_the_repository.py` also runs on a compose demo's way down and way up. `README.md`, `CLAUDE.md`, `docs/workspace-map.md` and `docs/spec-and-architecture.md` are updated.
- Unchanged: every module's code, `docker-compose.yml` and `docker-compose.replay.yml` (which the free demo layers on), the Target Service's repo, `tests/` and `test_support/`.
- CI gains a job that builds every image, report-only until it has gone green once.

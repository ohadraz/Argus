# demo-stack

## Purpose

Covers the two demos a person brings up to watch Argus work: the paid one,
reaching the model, Slack, GitHub and PagerDuty for real, and the free one,
replaying the model and the repository's reads from committed recordings -
each from Docker alone or through nox, cleaning the real repository as it
goes down and as it comes up.
## Requirements
### Requirement: Either demo comes up from Docker alone
Each demo SHALL be brought up by one `docker compose -f <its file> up` and taken down by one `docker compose -f <its file> down -v`, with nothing on the host but Docker, this repo's `.env` and the Target Service's checkout beside this repo. Neither SHALL need `uv`, nox or a Python interpreter on the host.

#### Scenario: The paid demo comes up
- **WHEN** a person with Docker, a filled `.env` and the sibling checkout runs `docker compose -f docker-compose.demo-paid.yml up`
- **THEN** the shop's console answers on port 8080, Argus's page on port 8000, and an alert the console fires is walked to a terminal status

#### Scenario: The free demo comes up
- **WHEN** the same person runs `docker compose -f docker-compose.demo-free.yml up` with no `ANTHROPIC_API_KEY` set
- **THEN** the same two pages answer, and a recorded scenario staged on the console is walked to the status its e2e case asserts

### Requirement: Either demo also comes up through nox, in the same world
`nox -s stack` and `nox -s stack_replay` SHALL keep bringing up the paid and the free demo. Each SHALL give its processes the same non-address settings as its compose counterpart, read from one file, and run the same replay driver, repository cleanup and preflight.

#### Scenario: Both ways read one settings file
- **WHEN** a non-address setting in `compose/stack.env` is changed
- **THEN** both the nox stack and the compose demo start their processes with the changed value

#### Scenario: The free demo walks through nox
- **WHEN** a person runs `nox -s stack_replay` and stages a recorded scenario
- **THEN** it is walked from its recording, and stopping the session closes its pull request, as the compose free demo does

### Requirement: Every Argus service waits for the schema and the first index pass
Each demo SHALL apply the database schema and complete one repository indexing pass before any Argus service starts. A failed schema job or index pass SHALL stop the demo from coming up, rather than leaving services running against no schema or an empty index.

#### Scenario: Services start after the schema and the index
- **WHEN** either demo comes up on an empty database
- **THEN** the schema job and the index pass have both exited successfully before `web`, `worker` or either MCP tier starts

#### Scenario: A failed schema job stops the demo
- **WHEN** the schema job exits non-zero
- **THEN** no Argus service starts, and `up` reports the schema job's failure

### Requirement: The paid demo reaches every party for real
The paid demo SHALL point the model, Slack, GitHub (reads and writes) and PagerDuty at what `.env` configures, and start no double.

#### Scenario: No double runs in the paid demo
- **WHEN** the paid demo is up
- **THEN** no model, repository, Slack or PagerDuty double is running, and the shop is served by its own image, not its stand-in

#### Scenario: The paid demo refuses a shop GitHub has not seen
- **WHEN** the Target Service's checkout has commits its GitHub remote does not hold
- **THEN** the paid demo does not start its Argus services, and says which commits are unpushed

### Requirement: The free demo replays the model and the repository's reads
The free demo SHALL answer every model call from the committed recordings and every repository read from the repository double, while posting to Slack, reading PagerDuty and opening pull requests as `.env` configures them. It SHALL serve the shop through its stand-in and run on the simulated clock, with one clock epoch shared by every party.

#### Scenario: A recorded scenario is walked from its recording
- **WHEN** a scenario the replay driver has a recording for is staged on the console
- **THEN** the walk is answered from that recording, and its pull request is opened on the real repository and answers 200 at its URL

#### Scenario: A scenario with no recording is refused
- **WHEN** a scenario with no recording is staged on the console
- **THEN** its walk is refused and the driver says so, rather than being answered from another recording

#### Scenario: Every party reads one clock
- **WHEN** the free demo is up
- **THEN** every Argus service, every double, the shop and the database read the same simulated time, within one simulated second

### Requirement: The free demo puts its world back after every walk
After each walk stops, the free demo SHALL resolve every incident the walk left open, empty the model and repository doubles, forget long-term memory, put the Target Environment back as the demo booted it, and point the repository double's `main` at the snapshotted commit again. Argus's record of the walks already made SHALL stay on its page.

#### Scenario: A second walk of the same scenario starts clean
- **WHEN** a scenario is walked, and then staged and walked again
- **THEN** the second walk follows its recording as the first did, recalls nothing, and opens a pull request of its own

### Requirement: The paid demo leaves its walks in place
Between walks the paid demo SHALL resolve nothing, empty nothing and forget nothing. Incidents stay open until a person resolves them, and long-term memory keeps every walk.

#### Scenario: The next walk can recall the last
- **WHEN** a second scenario is walked after a first in the paid demo
- **THEN** the first incident stays as its walk left it, and its record is in long-term memory for the second walk to recall

### Requirement: A demo cleans the real repository when it goes down and when it comes up
Taking either demo down SHALL close every pull request it opened on the real repository and delete their branches before its containers stop. Bringing either demo up SHALL first do the same for anything a demo left behind, so a demo killed without `down` leaves nothing for the next one.

#### Scenario: Down closes the demo's pull requests
- **WHEN** a demo that opened pull requests is taken down with `down -v`
- **THEN** none of those pull requests is open, none of their branches exists, and no container or volume of the demo remains

#### Scenario: Up cleans what a killed demo left
- **WHEN** a demo is brought up while the repository holds an open Argus pull request from an earlier demo
- **THEN** that pull request is closed and its branch deleted before the first walk can start

### Requirement: A demo stays apart from a suite's stack
Each demo SHALL run under a compose project of its own, so `down -v` on a demo never touches a suite's containers or volumes, and a suite's teardown never touches a demo's.

#### Scenario: A demo's down leaves a suite's stack alone
- **WHEN** a demo is taken down while containers of a suite's compose project exist
- **THEN** every container and volume of that suite's project still exists

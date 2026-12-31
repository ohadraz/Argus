# incident-lifecycle

## Purpose

TBD - covers the end-to-end lifecycle of an incident: alert ingestion via webhook,
Orchestrator invocation, the FSM's status transitions, timeline auditing, and state
persistence across the sub-agent graph (Investigator, Mitigation, Code-Fix,
Postmortem) and the tier-gate node.
## Requirements
### Requirement: The Web Application receives the alert webhook and queues the incident for a worker
The system SHALL expose an alert webhook endpoint on the Web Application (spec §7.9)
that validates the incoming payload and hands it to the incident record's intake
(spec §7.1), which creates a new `Incident` row and enqueues the run of the graph
for it. The endpoint SHALL answer as soon as the incident exists,
carrying its id, and SHALL NOT wait for the graph. The web process SHALL NOT
invoke the graph at all: an incident is walked by a worker, so an investigation
outlives the request that asked for it and the connection that delivered the
alert cannot be what a run depends on.

A webhook carrying only `resolved` alerts SHALL NOT open an incident, and one carrying
both SHALL be read by its alerts still firing: one for each rule failing on each service,
the first of them. The answer SHALL carry the id of each incident once. A firing alert whose rule identity and
service match the alert of an incident still open SHALL NOT open a new one, and the endpoint
SHALL answer with that incident's id. A firing an earlier incident for the same
service already holds SHALL join the newest such incident however it ended, unless
it ended `mitigated`: an alarm still going after a mitigation contradicts it, and is
a new incident. An alert that belongs to none of these, and names its rule, SHALL join the
newest incident still open for its service, whichever rule opened that.

An incident SHALL be open to an alert while it has not ended and its run is queued or being
walked. One that has not ended and has no run left - its run failed, and its escalation
could not be written - SHALL take in no alert, by its rule, its firing or its service. An
alert that finds it the newest holding its firing SHALL NOT join an older one by that firing.

Every sender of alerts SHALL name, on each alert, the firing it is about, alike in every
reminder of it and otherwise in any other firing; and where the sender also pages, the
key its page carries. An alert that names no firing SHALL open its incident all the same
and SHALL be warned of in the log, since its reminders cannot be told from new alerts.

#### Scenario: Webhook call starts a new incident
- **GIVEN** the Web Application's alert webhook endpoint is running
- **WHEN** a webhook call is received with a valid alert payload
- **THEN** the Web Application validates the payload and calls the Orchestrator's
  entrypoint in-process, which creates a new `Incident` row with
  `status = acknowledged` and enqueues a run for that incident

#### Scenario: The alert is answered before the investigation is over
- **GIVEN** an alert whose investigation takes longer than a moment
- **WHEN** the webhook call is received
- **THEN** it is answered with the incident's id while the graph has not
  finished, and the answer does not depend on the graph finishing

#### Scenario: A resolved alert opens nothing
- **WHEN** a webhook call carries only `resolved` alerts
- **THEN** no incident is created and no run is enqueued

#### Scenario: A resolved alert ahead of a firing one is passed over
- **WHEN** a webhook call carries a `resolved` alert followed by a firing one
- **THEN** the incident is opened from the firing alert

#### Scenario: A re-firing joins the open incident
- **GIVEN** an open incident opened by a rule
- **WHEN** the same rule fires again
- **THEN** no new incident is created, and the answer is the open one's id

#### Scenario: An open incident nobody is on takes in nothing
- **GIVEN** an incident that has not ended and whose run has failed
- **WHEN** its rule fires again, or a delivery carries a firing it holds, or another rule
  fires for its service
- **THEN** a new incident is created with its run queued

#### Scenario: A new firing after the incident closed is a new incident
- **GIVEN** an incident opened by a rule and since closed
- **WHEN** the same rule fires again, in a firing that incident does not hold
- **THEN** a new incident is created

#### Scenario: A firing an ended incident holds joins it
- **GIVEN** an incident that holds a firing and ended other than `mitigated`
- **WHEN** a delivery carries that same firing
- **THEN** no new incident is created, and the answer is that incident's id

#### Scenario: A firing a mitigated incident holds is a new incident
- **GIVEN** an incident that holds a firing and ended `mitigated`
- **WHEN** a delivery carries that same firing
- **THEN** a new incident is created

#### Scenario: An alert that names no firing is warned of
- **WHEN** a delivery carries an alert that names no firing
- **THEN** an incident is opened for it, and a warning says that a reminder of it can
  open another

#### Scenario: The same rule firing for another service is a new incident
- **GIVEN** an open incident opened by a rule for one service
- **WHEN** the same rule fires for another service
- **THEN** a new incident is created for that service

### Requirement: An incident is walked by a worker, not by the request
The system SHALL run each incident's graph in a process separate from the one
receiving alerts, taking the run from a queue the alert endpoint wrote to. A
queued run SHALL be claimed by exactly one worker, so that two workers running
at once cannot walk the same incident twice.

#### Scenario: A queued run is picked up and walked
- **GIVEN** an incident whose run has been enqueued
- **WHEN** a worker is running
- **THEN** the graph is invoked for that incident, and the incident reaches a
  terminal status without any further request being made

#### Scenario: One run is claimed once
- **GIVEN** a queued run and two workers competing for it
- **WHEN** both attempt to claim it
- **THEN** exactly one of them walks it

### Requirement: One fault several rules see is one incident until its rules say otherwise
An alert of another rule that fires for a service with an incident open, its run queued or being walked, SHALL be kept with that incident, one for each rule and the newest of it, and SHALL queue no walk. The incident's account and its conversation SHALL say once that the rule fired too. The names the alert carries SHALL NOT become the incident's, so that a person who resolves another rule's page does not end it. An alert that names no rule SHALL NOT join an incident another rule opened, since nothing could be asked, at the end, whether it still fires.

A rule whose alert is kept with an incident that has ended, and whose run has not settled, SHALL be kept there when it fires again, and SHALL open nothing.

Before the incident's run settles, however it settles, the worker SHALL ask each of those rules whether it still fires. Where the incident ended with the service well again, `mitigated` or `resolved`, a rule still firing SHALL be given the time it would have taken to stop, counted from the incident's end and never longer than a rule is given to confirm a mitigation; the run SHALL wait for it in the queue, held by no worker, and the wait SHALL be neither a try nor a claim taken back. A rule that does not answer SHALL be asked again for a minute, and is then one that could not be asked.

The alert of a rule that stopped SHALL end with the incident. Any other - its rule still fires, or could not be asked, or it fired after its rule was asked - SHALL be taken up in the transaction that settles the run: by an incident already open for the service, or by one opened for it with its walk queued. After a withdrawal no rule SHALL be asked and nothing SHALL be opened: the alerts are left with whoever withdrew the incident, and a reminder of one joins the withdrawn incident. What became of each SHALL be said on the incident's account, with the incident that goes on with it.

#### Scenario: Two rules see one fault
- **GIVEN** an open incident opened by a rule for a service
- **WHEN** another rule fires for that service
- **THEN** no new incident is created and no run is queued, and the answer is the open one's id

#### Scenario: The second rule stops with the first
- **GIVEN** an incident another rule's alert joined, ended `mitigated`
- **WHEN** that rule has stopped firing by the time it would have
- **THEN** the run settles, the account says that the rule stopped, and nothing is opened

#### Scenario: The second rule was another fault
- **GIVEN** an incident another rule's alert joined, ended `mitigated`
- **WHEN** that rule still fires past the time it would have taken to stop
- **THEN** an incident is opened for its alert with its run queued, and the first one's account names it

#### Scenario: Nothing was repaired
- **GIVEN** an incident another rule's alert joined, ended `escalated`
- **WHEN** that rule still fires as the run comes to settle
- **THEN** the run waits for nothing, and an incident is opened for its alert

#### Scenario: Neither rule stopped
- **GIVEN** an incident two other rules' alerts joined, and both still fire at its end
- **WHEN** its run settles
- **THEN** one incident is opened for the first, and the second's alert is kept with that one

#### Scenario: The incident was withdrawn
- **GIVEN** an incident another rule's alert joined, withdrawn by a person
- **WHEN** its run settles
- **THEN** nothing is opened, and the account says that the alert is left with whoever has the incident in hand

### Requirement: The most urgent incident waiting is walked first
A worker SHALL claim the run of the most urgent incident that may be taken, and of two as urgent the one queued first. How urgent an alert is SHALL be read once, from the severity it arrived with, by the adapter of whatever sent it: critical first, a warning or less last, and an alert that names no severity, or a word the adapter does not know, between the two. An incident SHALL be as urgent as the most urgent alert in it, its own and those of other rules that joined it. The queue SHALL compare no sender's words.

#### Scenario: A critical incident behind a warning
- **GIVEN** a warning's incident queued first, and a critical one queued after it
- **WHEN** a worker claims a run
- **THEN** it is the critical incident's

#### Scenario: A critical alert joins a warning's incident
- **GIVEN** a warning's incident waiting to be walked
- **WHEN** a critical alert of another rule joins it
- **THEN** the incident is taken as a critical one is

#### Scenario: Two as urgent
- **GIVEN** two critical incidents
- **WHEN** a worker claims a run
- **THEN** it is the one queued first

### Requirement: People are told that nobody has started on an incident
Where no worker has taken an incident up within the configured time of its being queued, two minutes unless set, the system SHALL announce once, in the channel its alert was acknowledged in, that nobody has started on it and since when it has waited. A process other than the worker SHALL say it, and SHALL NOT say why the incident waits. Nothing SHALL be said of an incident a worker has taken up once, though it waits to be tried again, nor of one a person has ended.

#### Scenario: No worker is up
- **GIVEN** an incident acknowledged in the channel, and no worker running
- **WHEN** two minutes have passed
- **THEN** the channel is told once that nobody has started on it, and since when it has waited

#### Scenario: A worker takes it up in time
- **GIVEN** an incident a worker claims within the configured time
- **WHEN** the relay looks
- **THEN** nothing is said

### Requirement: A run abandoned mid-walk is resumed rather than restarted
The system SHALL make an unfinished run reclaimable once the worker holding it
is no longer alive, and SHALL resume it against the state already recorded for
that incident rather than beginning it again. A worker still walking a run
SHALL NOT have it taken from it.

#### Scenario: A worker that died leaves a resumable run
- **GIVEN** a run claimed by a worker that died mid-walk
- **WHEN** a worker takes it up again
- **THEN** the incident continues from the point its recorded state reached,
  rather than from the alert

#### Scenario: A worker told to stop gives its run back
- **GIVEN** a run being walked, and no change being made for it
- **WHEN** its worker is told to stop
- **THEN** another worker can claim it at once, and that stop does not count
  towards handing the incident to a person

#### Scenario: A worker told to stop while a change is being made
- **GIVEN** a run being walked, and a change being made for it
- **WHEN** its worker is told to stop
- **THEN** no other worker claims the run until its lease has ended and the change
  is done

#### Scenario: A run in progress is not taken
- **GIVEN** a run claimed by a worker that is still walking it
- **WHEN** another worker looks for work
- **THEN** it does not claim that run

### Requirement: An incident is acknowledged before anyone is on it
The system SHALL record an accepted alert as `acknowledged`: Argus holds the
alert and has committed to handling it, and no investigation has begun. The
incident SHALL become `investigating` when a worker takes its run, and not
before. `acknowledged` SHALL NOT be terminal - an incident sitting there is one
still waiting to be worked, and anything polling it must keep polling.

#### Scenario: An accepted alert is acknowledged, not investigated
- **WHEN** an alert is accepted
- **THEN** the incident's status is `acknowledged`, and its timeline records
  that and nothing further

#### Scenario: The investigation begins when a worker takes the run
- **GIVEN** an incident whose run is queued
- **WHEN** a worker claims it
- **THEN** the incident becomes `investigating`, recorded on the timeline
  before the graph runs

#### Scenario: A queued incident is not treated as finished
- **GIVEN** an incident that has been acknowledged and not yet claimed
- **WHEN** anything asks whether it has ended
- **THEN** it is reported as still running

### Requirement: A failed run is recorded against its incident
The system SHALL record a run that failed, with the reason it failed. A run that
failed for want of a model, on any try but its last, SHALL instead be queued to
be tried again. A run that failed before the walk reached an ending SHALL move
the incident to `escalated` and put back what the walk changed; one that failed
after the walk's own ending SHALL leave the incident at that ending. An incident
a person withdrew SHALL have what the walk changed put back and SHALL NOT be
escalated, and one a person resolved SHALL be neither. A run taken back by
another claim SHALL be left to that claim, with nothing written about it. A
failure SHALL NOT be reported as a completed incident, and SHALL NOT be
discoverable only as a log line.

#### Scenario: A run that raised is recorded as failed
- **GIVEN** an incident whose graph raises before the walk reaches an ending
- **WHEN** the run ends
- **THEN** the run is recorded as failed with its reason, the incident is
  `escalated`, and what the walk changed is put back

### Requirement: FSM completes the investigating → mitigating → mitigated happy path
The system SHALL transition an incident through `investigating` → `mitigating` →
`mitigated` (spec §10) with no manual intervention. The Investigator performs
real cause detection via the bounded ReAct loop (spec §9) - onset-anchored
retrieval and an LLM verdict - for at least the `feature-flag-toggle` scenario.
Mitigation performs a real reversible action and returns a verdict measured from
re-queried metrics: `mitigated` SHALL follow only from a `confirmed` verdict, so
an incident is never marked mitigated while the condition that caused it is
still in effect. A mitigated incident goes on to Code-Fix and then to the
Postmortem Writer with its status unchanged. The walk SHALL NOT derive
`resolved`: only a person resolves an incident. When no cause is determined,
the Investigator reports a candidate that names no cause, nothing is tried for
it, and the incident routes to `escalated` rather than continuing the happy
path.

`mitigating` SHALL be re-enterable, and a refuted action SHALL self-loop on it.
The incident stays in `mitigating` for the next candidate rather than passing
through any other status on the way. It leaves `mitigating` for `mitigated` on
a confirmed action; for `recommended` on an action the tier gate refused because
nothing could confirm it, because the metrics could not be read, so nothing
says whether anything could, because the service came back before it was
taken, or because it was a scale-out of a service at its autoscaler's ceiling; for `fixing` when no mitigation answers the mode, or
when the walk has run out of candidates and no further investigation round is
bought; for `investigating` when a further round is bought; and for `escalated`
on an action that settled nothing Argus can go on from - its outcome could not
be measured, or its change may or may not stand, or nobody can account for it -
or when the candidates are spent and a platform an action needed did not
answer, or nothing was tried and every one that names a cause was refused for a
record nobody could read. An incident also ends `escalated` once Code-Fix has run with no action
confirmed and none recommended, and when a round finds nothing worth trying.

#### Scenario: No scenario seeded escalates rather than resolving
- **GIVEN** a new `Incident` in `investigating` status, and no scenario active on the Target Service
- **WHEN** the graph runs to completion
- **THEN** the Investigator determines no cause, and the incident's final status is `escalated`

#### Scenario: Happy path mitigates an incident with a real diagnosed cause
- **GIVEN** a new `Incident` in `investigating` status, and the `feature-flag-toggle` scenario active on the Target Service
- **WHEN** the graph runs to completion
- **THEN** the Investigator determines `failure_mode = "feature-flag-toggle"`,
  Mitigation turns the flag off and confirms recovery from
  the metrics, and the incident's final status is `mitigated`

#### Scenario: A mitigated incident leaves the condition ended
- **GIVEN** an incident that reached `mitigated`
- **WHEN** the flag provider is asked for the flag's state
- **THEN** the flag is off

#### Scenario: An action that does not resolve the symptom is followed by the next candidate
- **GIVEN** an incident whose mitigation was taken and whose metrics still depart
  from baseline afterwards, and an untried candidate that names a cause
- **WHEN** the graph runs
- **THEN** the recorded outcome for that candidate is `refuted` and the incident
  remains in `mitigating` for the next candidate rather than leaving for `fixing`

#### Scenario: A walk with nothing left routes onward from mitigating
- **GIVEN** an incident whose candidates are all refuted and for which no
  further investigation round is bought
- **WHEN** the graph runs to completion
- **THEN** the incident leaves `mitigating` for `fixing`, Code-Fix runs, and
  the final status is `escalated`

#### Scenario: A refuted incident leaves the environment as it was found
- **GIVEN** an incident whose mitigation was refuted
- **WHEN** the graph has run to completion
- **THEN** the state the action changed has been restored, and the incident's
  timeline records both the action and its undo

### Requirement: A status is written only when the incident enters it

The system SHALL write an `Incident.status` transition only for a status the
incident actually occupies. A status that is set and immediately overwritten by
the next node SHALL NOT be written at all, because the timeline and the event
stream are read as the account of where the incident has been, and a status it
passed through in name only is a claim about the incident that is not true.

#### Scenario: A refuted action does not pass through a status it never occupies

- **GIVEN** an incident whose mitigation was refuted and which has an untried
  candidate that names a cause
- **WHEN** the graph runs
- **THEN** the incident's timeline records no transition to `fixing`, and no
  `StatusChanged` event carrying `fixing` is published

### Requirement: `fixing` is the status of an incident a permanent fix is being sought for

The system SHALL use `fixing` for, and only for, an incident that has reached
Code-Fix - the point at which no reversible mitigation is left to try and the
remaining move is a code change. `fixing` SHALL NOT be terminal, because
Code-Fix is still working when it is set. `escalated` SHALL be reached only
once Argus has no move left at all, so that a human reading a status can tell
"Argus is still working on this" from "this is now yours".

#### Scenario: Reaching Code-Fix is recorded as fixing

- **GIVEN** an incident whose candidates are all refuted and for which no
  further investigation round is bought
- **WHEN** the graph hands the incident to Code-Fix
- **THEN** the incident's status is `fixing`, and `fixing` reports itself as
  non-terminal

#### Scenario: A mid-walk refutation is not recorded as fixing

- **GIVEN** an incident whose mitigation was refuted and which has an untried
  candidate that names a cause
- **WHEN** the graph runs
- **THEN** the incident's status is `mitigating`, not `fixing`

### Requirement: Every FSM transition is accounted for by a published event
The system SHALL publish a `StatusChanged` event (spec §11.1) for every
`Incident.status` transition, written on the same connection as the status
update, per the Orchestrator's single-writer rule.

Work that is worth recording and did not move the incident SHALL be published
by the node that did it, as the event that says what it was - an action refused
at the tier gate, the walk moving on to the next candidate, a change put back
by a withdrawal. Such an event SHALL NOT touch `Incident.status`, and SHALL NOT
be a status change reporting the status the incident is already in.

There SHALL be one account of an incident. Nothing writes a second record of
the same work in columns beside it, and every consumer - the page, the Slack
relay, the postmortem - reads that one account through the same renderer.

#### Scenario: Transition is accounted for
- **GIVEN** an incident currently in `investigating` status
- **WHEN** the graph transitions it to `mitigating`
- **THEN** a `StatusChanged` event to `mitigating` is published for that incident

#### Scenario: Work that settles nothing is published without a transition
- **GIVEN** an incident in `mitigating` status whose proposed action is refused
  at the tier gate
- **WHEN** the gate refuses the action
- **THEN** an `ActionRefused` event naming the candidate and the refusal is
  published, and `Incident.status` is unchanged

### Requirement: IncidentState persists via LangGraph checkpointing
The system SHALL persist `IncidentState` (spec §11.1) to Postgres via LangGraph's built-in
checkpointing (spec §7.1).

#### Scenario: State survives a process restart mid-incident
- **GIVEN** an incident that has reached `mitigating` status
- **WHEN** the Orchestrator process restarts
- **THEN** the graph resumes the incident from its last checkpointed state, without
  re-running already-completed steps

### Requirement: All sub-agent nodes and the tier-gate node exist in the graph
The system SHALL include a node for every sub-agent the walk runs
(Investigator, Mitigation, Code-Fix, Postmortem) and the tier-gate node
(spec §13) in the `StateGraph`. The tier-gate node SHALL stand between a
proposed action and the call that performs it, and SHALL refuse a candidate for
which no action was proposed, and an action whose kind is not in the declared
set of generic mitigations, that is addressed to a service outside the estate
Argus may touch, whose result nothing could confirm, or whose incident is over - so
that the guarantee does not rest on the agent that performs the write also policing itself.

#### Scenario: Graph shape matches the full FSM
- **GIVEN** the assembled `StateGraph`
- **WHEN** its nodes and edges are inspected
- **THEN** a node exists for each of the four sub-agents and the tier-gate node, and edges
  exist for every transition in spec §10's state diagram, including `fixing` and
  `escalated`

#### Scenario: An action the gate refuses never reaches its call
- **GIVEN** a proposed action whose kind is not in the declared set of generic
  mitigations
- **WHEN** the graph runs
- **THEN** no state-changing call is made for it, and an `ActionRefused` event
  naming the refusal is published

### Requirement: An action row records what it did and how to undo it
The system SHALL persist, for every action taken, its type, its outcome, and the
undo descriptor returned with it, so that the record of an incident says what was
changed and what would restore it.

#### Scenario: A flag revert is recorded with its undo descriptor
- **GIVEN** an incident in which a flag was reverted
- **WHEN** the incident's action rows are read
- **THEN** the row for that action carries its outcome and an undo descriptor
  naming the flag and the state it had been in

### Requirement: Escalation on insufficient evidence is distinguishable from a confident outcome
The system SHALL record, on an incident that escalated because investigation
reached its tool-call, token or time bound before naming a cause, that the
escalation was for insufficient evidence, and which bound ended it - so a human
picking it up can tell "Argus could not determine the cause" from "Argus was
confident and something else failed".

#### Scenario: An exhausted investigation is recorded as insufficient evidence
- **GIVEN** an incident whose investigation reached one of its bounds with no
  hypothesis naming a cause
- **WHEN** the incident transitions to `escalated`
- **THEN** the timeline records that the escalation was for insufficient evidence

### Requirement: A human is kept informed during a walk and told at its end
The system SHALL post, where the incident is followed, each attempt as the walk makes it - the action taken, its verdict, an action refused at the tier gate, and the next candidate selected. It SHALL announce to the channel each terminal status the incident enters: whichever ending the walk reaches, `mitigated` included, a person's withdrawal, and a person's resolution, of a running incident or of an ending Argus reached. A line SHALL reach the channel at least once, and MAY reach it twice where a delivery's landing went unrecorded. Argus SHALL NOT raise a page: the on-call platform is read, never written.

#### Scenario: Refutations mid-walk inform rather than announce
- **GIVEN** an incident with three candidates
- **WHEN** the first two are refuted
- **THEN** each attempt's action and verdict are posted where the incident is
  followed, nothing is announced to the channel, and no page is raised

#### Scenario: The end of a walk is announced
- **GIVEN** an incident whose walk has exhausted its candidates and for which
  no further investigation round is bought
- **WHEN** the walk ends
- **THEN** its terminal status is announced to the channel, the walk's statuses
  before it are not, and no page is raised

### Requirement: An incident records when it ended
The system SHALL record the time an incident ended, at the transition that ends
it, whatever ended it - resolved, escalated or withdrawn. How long an incident
lasted is a figure Argus reports, so it SHALL be recorded rather than inferred
from whichever row happened to be written last - an inference that would change
silently the moment anything is logged late, and which for a withdrawn incident
would keep counting while its undo steps were still being written.

#### Scenario: A terminal transition stamps the end
- **WHEN** an incident with no end transitions into a terminal status
- **THEN** the incident records the time of that transition as its end

#### Scenario: Resolving an incident Argus already ended keeps its end
- **GIVEN** an incident Argus ended, as `escalated` or another of its endings
- **WHEN** a person resolves it
- **THEN** its end stays the moment Argus ended it

#### Scenario: A running incident has no end
- **WHEN** an incident has not reached a terminal status
- **THEN** it records no end time

#### Scenario: A withdrawn incident ends when it was withdrawn
- **WHEN** an incident is withdrawn and its actions are then undone
- **THEN** its end is the moment of the withdrawal, not the moment the last undo
  was written

### Requirement: An incident can end because a human took it back

The system SHALL provide `withdrawn` as a terminal status, reachable from every
non-terminal status and from none of the terminal ones. It SHALL be set from
outside the walk rather than derived from the walk's own state, because the fact
it records - that a human took the incident back - is not something the walk can
observe.

#### Scenario: Withdrawal is reachable from anywhere live

- **GIVEN** an incident in any of `acknowledged`, `investigating`, `mitigating`
  or `fixing`
- **WHEN** it is withdrawn
- **THEN** its status becomes `withdrawn` and the transition is recorded on the
  timeline

#### Scenario: Withdrawal is not reachable from a terminal status

- **GIVEN** an incident in `resolved`, `escalated` or `withdrawn`
- **WHEN** it is withdrawn
- **THEN** its status does not change

### Requirement: `disproven` is the ending of an alarm the metrics contradicted

The system SHALL end an incident as `disproven` where the investigation
established that the alarm's own claim was not in the window it read, and SHALL
reach that ending from `investigating` without passing through `mitigating`.

It is a fourth ending beside `mitigated`, `escalated` and `recommended`, and it
is the only one that reports the absence of an incident. The transition SHALL be
published as every other transition is, so that a dashboard and a timeline
account for it without a special case.

#### Scenario: A disproven alarm goes straight from investigating to disproven
- **GIVEN** an incident whose alert reported a series condition and whose window
  held no departure
- **WHEN** the walk runs to its end
- **THEN** the incident's statuses are `investigating` then `disproven`, and it
  never entered `mitigating`

#### Scenario: The transition is published
- **WHEN** an incident enters `disproven`
- **THEN** an event is published for that transition, as for every other

### Requirement: A disproven alarm records what was judged and over what span

The system SHALL record, on an incident that ended `disproven`, which signals
were judged and over what window - so that a responder can tell a disproof from
a claim, and so that one made over too narrow a window can be recognised later
as the mistake it was.

#### Scenario: The record carries the span and the signals
- **WHEN** an incident ends `disproven`
- **THEN** its timeline records the signals judged and the window judged over


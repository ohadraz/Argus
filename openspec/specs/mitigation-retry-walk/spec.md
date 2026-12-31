# mitigation-retry-walk Specification

## Purpose
TBD - created by archiving change ranked-hypotheses-retry. Update Purpose after archive.
## Requirements
### Requirement: A refuted candidate is followed by the next candidate
When a mitigation is refuted and an untried candidate that names a cause remains, the system SHALL propose and take an action for that next candidate rather than ending the incident. Each candidate SHALL pass through the tier gate on its own.

#### Scenario: The second candidate is tried after the first is refuted
- **GIVEN** an incident with two candidates that each name a cause
- **WHEN** the action for the first is taken and the service does not return to baseline
- **THEN** an action is proposed and taken for the second candidate

#### Scenario: A confirmed candidate ends the mitigation phase
- **GIVEN** an incident mid-walk
- **WHEN** an action is confirmed by the service returning to baseline
- **THEN** no further candidate is tried, the incident is mitigated, and the walk goes on to Code-Fix

### Requirement: The undo is confirmed before the next attempt begins
Before taking an action for the next candidate, the system SHALL verify that the refuted action's undo actually took effect, by reading the changed state back from the provider that holds it. An undo whose subject's state cannot be established, or that leaves standing a reconciliation Argus suspended because somebody else has since changed the subject, SHALL escalate the incident at once, and no further action SHALL be taken. A subject found, by the undo itself, to have been changed by somebody else since the attempt was refuted SHALL be left as found - it is no longer Argus's to restore, whatever it holds now - and the attempt SHALL stand refuted, with the walk going on.

#### Scenario: A confirmed undo lets the walk continue
- **GIVEN** a refuted action whose flag has been put back
- **WHEN** the provider is asked for that flag's state and reports the original value
- **THEN** the walk proceeds to the next candidate

#### Scenario: An unconfirmed undo stops the walk
- **GIVEN** a refuted action whose undo did not take effect
- **WHEN** the provider cannot say what the subject holds
- **THEN** the incident escalates, the timeline records that the undo could not be confirmed, and no action is taken for any further candidate

#### Scenario: A subject somebody else changed is left as found
- **GIVEN** a refuted action whose subject was changed by somebody else after the attempt was refuted
- **WHEN** the undo asks and the provider reports that change
- **THEN** the subject is left as found, the attempt stands refuted, and the walk proceeds to the next candidate

### Requirement: A verdict is drawn only on a change that stood through the wait
Before an attempt is confirmed or refuted, the system SHALL ask the write tier whether the change is still as Argus left it, by the rule a resumed walk asks it by, and whether or not the walk was interrupted. Where the change has been changed since, or nobody can say whether it still stands, the minutes read are not that change's alone to answer for: the attempt SHALL be left without a verdict, nothing SHALL be put back, and the incident SHALL escalate at once, saying which of the two it was, what was found, and what the service was doing when the wait ended. An action that leaves nothing to put back leaves nothing to ask after, and SHALL be judged on the wait alone.

#### Scenario: A flag a person switched back during the wait
- **GIVEN** a flag Argus changed, which a person switched back while the service was watched
- **WHEN** the wait ends with the service recovered, or with it still failing
- **THEN** the attempt is neither confirmed nor refuted, the flag is left as the person set it, no further candidate is tried, and the incident escalates saying that it was changed since, with what was found

#### Scenario: Nobody can say whether the change still stands
- **GIVEN** a change that was watched, and a provider that does not answer when asked whether it still stands
- **WHEN** the wait ends
- **THEN** the attempt is left without a verdict, nothing is put back, and the incident escalates saying that nothing can say whether the change still stands

#### Scenario: The same change on a walk that was interrupted
- **GIVEN** a change made by a worker that stopped during the wait, and changed by a person since
- **WHEN** another worker resumes the attempt, or finishes watching it
- **THEN** the incident escalates on the same terms

### Requirement: A recovery is put down to an action only where nobody else changed anything during the wait
Where the wait finds that the service came back, the system SHALL read, before the attempt is confirmed, the flag changes and the deployments recorded since the action's claim, of the service that was watched and of the one the action was taken on where that is another. Argus's own changes SHALL be left out, and so SHALL a change to the action's own subject, which was asked after already. Where another change is there, the service recovered and the cause is not established: the attempt SHALL be left without a verdict, Argus's change SHALL be left in place with its way back, no fix SHALL be asked for the candidate, long-term memory SHALL NOT hold the action as one that worked, and the incident SHALL escalate at once, naming both changes. A history that cannot be read SHALL be said beside the verdict and SHALL NOT change it. Where the service did not come back, nothing is asked.

#### Scenario: A person's rollback a minute into the wait
- **GIVEN** a flag Argus switched off, and a deployment that a person rolled back a minute later
- **WHEN** the service recovers inside the wait
- **THEN** the attempt is not confirmed, the flag is left as Argus set it, and the incident escalates naming the flag's change and the person's rollback, with when it was made and by whom

#### Scenario: The deploy history cannot be read
- **GIVEN** a service that recovered inside the wait, and a deployment platform that does not answer
- **WHEN** the attempt is judged
- **THEN** it is confirmed, and its account says that whether anything else was changed is not known, and why

#### Scenario: A dependency was restarted
- **GIVEN** an action on a dependency of the service that was paged
- **WHEN** the paged service recovers
- **THEN** the changes of both services are read

### Requirement: A rejected candidate is skipped, not fatal
When the tier gate rejects the action proposed for a candidate - because no action was proposed, or because its kind is not one of the generic mitigations or it is addressed to a service outside the estate Argus may touch - the system SHALL record the rejection, post it for a human, and continue to the next candidate. Where no candidate remains, the walk SHALL escalate, with no further round and no Code-Fix, if a platform an action needed did not answer; it SHALL otherwise investigate again if an attempt was refuted since the latest round began and rounds remain; it SHALL otherwise escalate, with no Code-Fix, if nothing was tried and every candidate that names a cause was refused for a record nobody could read; and SHALL otherwise go on to Code-Fix, the incident escalating once Code-Fix has run. Six refusals SHALL end the mitigation phase whatever candidates remain: the two that say no mitigation answers the candidate's mode, below, and the four that leave a recommendation and go on to Code-Fix - the one that says nothing could confirm any action on the incident, the one that says the metrics could not be read, so nothing says whether anything could, the one that says the service came back before the action was taken, and the one that says a scale-out would go over the autoscaler's ceiling.

#### Scenario: A rejected action does not end a walk with candidates left
- **GIVEN** an incident whose second candidate yields an action addressed to a service outside the estate Argus may touch, and a third candidate
- **WHEN** the gate rejects it
- **THEN** the rejection is recorded and posted, and the third candidate is tried

#### Scenario: A rejected action on the last candidate goes on to Code-Fix
- **GIVEN** an incident whose final candidate's action is rejected by the gate, no attempt refuted since the latest round began, every platform its actions needed answering, and at least one candidate refused for something other than a record nobody could read
- **WHEN** no candidate remains
- **THEN** no further round is opened, the walk goes on to Code-Fix, and the incident escalates once Code-Fix has run

#### Scenario: A rejected action after a refutation buys another round
- **GIVEN** an incident with rounds remaining, an attempt refuted since the latest round began, every platform its actions needed answering, and a final candidate whose action the gate rejects
- **WHEN** no candidate remains
- **THEN** the Investigator is asked again

#### Scenario: An action nothing could confirm ends the mitigation phase
- **GIVEN** an incident with candidates left, whose current action the gate rejects because nothing could confirm it
- **WHEN** the gate rejects it
- **THEN** no further candidate is tried, a recommendation is left, and the walk goes on to Code-Fix

### Requirement: An action that failed at its tier escalates the incident at once
An outcome of `escalated` - the action failed at its tier, or the attempt otherwise settled nothing Argus can go on from - SHALL escalate the incident at once, without trying a further candidate. The state of the world is unknown, and a further experiment would be run against a world Argus cannot describe. Two actions not taken SHALL NOT escalate it: one the tier answered as having nowhere left to go (`not-attempted`, a bound already reached), and one whose platform did not answer (`platform-unreachable`), which passes over the candidates acting through that platform. Each leaves the walk to its next candidate.

The write tier itself being out of reach before anything was asked of it SHALL be no outcome of the attempt: the run SHALL be tried again as it is where the model or the database is out of reach, on all but its last try. That holds of the plan, made before the action is claimed; of the write of a planned action, whose claim holds the plan a later try asks with; of the question whether a change Argus made still stands, or was made at all; and of putting a change back, on a withdrawn incident too. An action with nothing to plan - a restart or a cache discard - SHALL be claimed only once the write tier has answered. Where the write tier goes between that answer and the write, the attempt SHALL escalate, recorded as having left nothing behind. On a run's last try, a put-back that finds the write tier away SHALL leave the run claimed, for the claim after it to put its changes back. A write that was sent and not answered SHALL be recorded as one nobody can say was made, whatever the reason.

#### Scenario: The write server is away as an action is planned
- **GIVEN** an incident mid-walk, and a write server being replaced
- **WHEN** the next action is planned, and no session to the server can be had
- **THEN** nothing is claimed, no outcome is recorded, and the run is tried again later, planning the same action

#### Scenario: The write server is away as an action with nothing to plan is to be taken
- **GIVEN** an incident mid-walk whose next action is a restart, and a write server being replaced
- **WHEN** the action is about to be claimed, and no session to the server can be had
- **THEN** nothing is claimed, no outcome is recorded, and the run is tried again later, taking the restart

#### Scenario: The write server is away as a planned action is written
- **GIVEN** an incident mid-walk whose next action is planned and claimed, and a write server being replaced
- **WHEN** the action is written, and no session to the server can be had
- **THEN** no outcome is recorded, the run is tried again later, and the later try asks whether the change was made and takes the action where it was not

#### Scenario: The write server is away as a withdrawn incident's changes are put back
- **GIVEN** a withdrawn incident with a change to put back, and a write server being replaced
- **WHEN** the change is put back, and no session to the server can be had
- **THEN** no outcome of the put-back is recorded, the run waits to be tried again though the incident is withdrawn, and the next claim puts the change back

#### Scenario: An action that fails at its tier escalates the incident
- **GIVEN** an incident mid-walk whose next action fails at its tier
- **WHEN** the action returns an escalated outcome
- **THEN** the incident escalates and no further candidate is tried

#### Scenario: An action with nowhere left to go does not escalate the incident
- **GIVEN** an incident mid-walk whose next action the tier answers as already at its bound, and a further candidate
- **WHEN** the action returns a not-attempted outcome
- **THEN** an action is proposed for the further candidate

### Requirement: Each attempt is recorded against its own candidate
Every attempt SHALL record what the attempt did, and an attempt whose action was taken and watched to a verdict SHALL mark its candidate as tested. An attempt that reached no verdict, was stopped, or whose action was not performed SHALL leave its candidate untested, keeping the reason an action was not performed on the candidate's row. The action recorded for an attempt SHALL name the hypothesis it was taken for, so the association between a decision and the act carried out for it is stored rather than inferred. The incident's timeline SHALL show which candidates were tried, in what order, and with what result.

#### Scenario: The timeline reads as an ordered set of attempts
- **GIVEN** an incident where two candidates were tried and refuted and a third confirmed
- **WHEN** the incident is read back
- **THEN** three candidates are marked tested, each with its own result, in the order they were attempted

#### Scenario: An action names the candidate it was taken for
- **GIVEN** an attempt on a ranked candidate
- **WHEN** the action taken for it is recorded
- **THEN** the action row names that hypothesis, and a reader follows that reference rather than matching on the subject the two happen to share

#### Scenario: Two candidates naming the same subject
- **GIVEN** two candidates in one incident that name the same flag
- **WHEN** an action is taken for each
- **THEN** each action is still attributable to its own candidate, because the association does not depend on the subject being unique

### Requirement: A withdrawal ends the walk

Where an incident is withdrawn mid-walk, the system SHALL stop the walk without
trying any remaining candidate and without opening a further investigation
round. The walk SHALL NOT treat the withdrawal as a refutation: nothing was
measured, so no candidate is marked tested and no verdict is recorded for the
attempt in progress.

#### Scenario: Candidates left are not tried

- **GIVEN** an incident mid-walk with two untried candidates that each
  name a cause
- **WHEN** it is withdrawn
- **THEN** no action is proposed or taken for either, and the walk ends

#### Scenario: The attempt in progress is not scored

- **GIVEN** an incident withdrawn while an action's verification window is open
- **WHEN** the walk ends
- **THEN** the candidate is not marked tested and no verdict is recorded for it

#### Scenario: No further round is opened

- **GIVEN** an incident withdrawn with investigation rounds remaining
- **WHEN** the walk ends
- **THEN** no further investigation is started

### Requirement: Candidate order is informed by what was tried before

Before the first action of each investigation round is proposed, the system SHALL search long-term memory for records of similar past incidents, and SHALL
demote any candidate whose action - its kind, its subject and, for a rollback, the
revision it took away, or, for a flag's revert, the way it switched the flag - was taken in
one of them and refuted. A rollback whose revision is not known, and a revert whose direction
is not, in the record or of the candidate, SHALL match no other. Where several of them judged the same action, the most
similar one SHALL decide. Candidates not demoted SHALL keep the model's ranking
among themselves, and so SHALL the demoted ones.

The search happens once per round, before the order is fixed, rather than being
offered as something to ask for. A past refutation is not a hypothesis and the
walk does not reason about it - it is an ordering fact, and the walk that
consults it every time is the only one whose behaviour with memory and without
it can be compared.

#### Scenario: An action refuted on a similar incident is tried later

- **GIVEN** an incident with two candidates, the model's first answered by
  reverting a flag that a similar past incident reverted the same way and was refuted on
- **WHEN** the candidate order is fixed
- **THEN** the other candidate is tried first

#### Scenario: An action confirmed on a similar incident keeps its place

- **GIVEN** a candidate answered by reverting a flag that a similar past incident
  reverted and was confirmed on
- **WHEN** the candidate order is fixed
- **THEN** it is not demoted

#### Scenario: Another deployment's rollback keeps its place

- **GIVEN** a candidate answered by rolling a service back, and a similar past
  incident on which rolling it back took another revision away and was refuted
- **WHEN** the candidate order is fixed
- **THEN** it is not demoted

#### Scenario: A rollback recorded with no revision demotes nothing

- **GIVEN** a candidate answered by rolling a service back, and a similar past
  incident whose record says that rolling it back was refuted and not which
  revision that took away
- **WHEN** the candidate order is fixed
- **THEN** it is not demoted

#### Scenario: A flag switched the other way keeps its place

- **GIVEN** a candidate answered by switching a flag on, and a similar past incident on
  which switching the same flag off was refuted
- **WHEN** the candidate order is fixed
- **THEN** it is not demoted

#### Scenario: A revert recorded with no direction demotes nothing

- **GIVEN** a candidate answered by reverting a flag, and a similar past incident whose
  record says that reverting it was refuted and not which way that switched the flag
- **WHEN** the candidate order is fixed
- **THEN** it is not demoted

#### Scenario: The most similar incident that judged an action decides

- **GIVEN** a candidate answered by an action that one past incident confirmed,
  and that a less similar one refuted
- **WHEN** the candidate order is fixed
- **THEN** it is not demoted

#### Scenario: Candidates untouched by memory keep the model's ranking

- **GIVEN** three candidates, none matched by any past record
- **WHEN** the candidate order is fixed
- **THEN** they are tried in the order the model ranked them, as they would be
  with no memory at all

### Requirement: Memory demotes a candidate but never removes it

A past refutation SHALL NOT mark a candidate tested, exclude it from the walk, or
prevent it from being tried when every candidate above it has been refuted. Where
memory demotes every candidate, the walk SHALL try them all, in the order memory
gave.

No candidate SHALL be moved past one the gate ends the trying at, and that one
SHALL keep its place: a mode Argus takes no mitigation for, or an action whose
result nothing could confirm, or whose metrics could not be read to say whether
anything could, or a scale-out of a service at its autoscaler's ceiling. The walk goes
no further than such a candidate, so one moved behind it would have been removed.

Whether a scale-out is one of those SHALL be asked of the deployment platform where the
order is fixed, once, and only where memory recalled an incident and a candidate is
answered by a scale-out. Where the platform does not say, the scale-out SHALL keep its
place too.

A past incident is evidence about a past incident. The same flag can break the
service twice, and a walk that refused to try the only candidate it had - on the
strength of a different incident's result - would end with an escalation it had
the means to avoid.

#### Scenario: A demoted candidate is still tried in its turn

- **GIVEN** two candidates where memory demoted the first
- **WHEN** the second is tried and refuted
- **THEN** the demoted candidate is tried next

#### Scenario: A demoted candidate stays ahead of one that ends the trying

- **GIVEN** a candidate whose action a similar past incident refuted, ranked
  above one whose mode Argus takes no mitigation for
- **WHEN** the candidate order is fixed
- **THEN** the refuted candidate is still tried first

#### Scenario: A demoted candidate stays ahead of a scale-out with no room

- **GIVEN** a candidate whose action a similar past incident refuted, ranked
  above one answered by a scale-out, on a service at its autoscaler's ceiling
- **WHEN** the candidate order is fixed
- **THEN** the refuted candidate is still tried first

#### Scenario: Every candidate demoted still yields a walk

- **GIVEN** an incident whose every candidate was refuted on similar past
  incidents
- **WHEN** the candidate order is fixed
- **THEN** the walk proceeds and the first of them is tried

### Requirement: The order memory produced is recorded

The incident's timeline SHALL record that memory changed the order candidates
would otherwise have been tried in, naming the past incident whose record caused
the change and an action whose place really changed.

A walk that tried its second-best candidate first, with nothing saying why, is a
walk a human reading the incident back cannot account for.

#### Scenario: A reordering is accounted for

- **GIVEN** an incident where memory demoted the model's first candidate
- **WHEN** the incident is read back
- **THEN** the timeline says the order was changed, and names the past incident
  it was changed on the strength of

#### Scenario: An unchanged order says nothing

- **GIVEN** an incident where memory named none of the candidates, or named one
  that had nowhere to move
- **WHEN** the incident is read back
- **THEN** the timeline records no reordering

### Requirement: A candidate may be passed over for a platform rather than judged

The walk SHALL treat a candidate whose action acts through a platform already
found unreachable as passed over: no action SHALL be proposed for it, no attempt
SHALL be recorded against it, and the walk SHALL continue to the next candidate.

This is a third thing, and the two it is not are what makes it worth stating. It
is not a refusal at the gate: the gate judges an action it is shown, and no
action is shown here. It is not a refuted attempt either: nothing was attempted,
so nothing was tested, and a record saying a candidate was refuted would have the
postmortem report that the evidence ruled a cause out when nothing ruled it out.

#### Scenario: A passed-over candidate leaves no attempt behind
- **GIVEN** a walk in which the platform has been found unreachable
- **WHEN** the next candidate acts through that platform
- **THEN** no action is proposed for it and no attempt is recorded against it

#### Scenario: A passed-over candidate is not recorded as refuted
- **GIVEN** a candidate passed over for an unreachable platform
- **WHEN** the incident's record is read
- **THEN** that candidate's hypothesis is not marked refuted

#### Scenario: The walk continues past it
- **GIVEN** a candidate passed over for an unreachable platform, and a further
  candidate on a reachable platform
- **WHEN** the walk continues
- **THEN** an action is proposed and taken for that further candidate

### Requirement: The recovery wait allows for the metrics source's reporting lag
The system SHALL extend the deadline by which an action's recovery must have
shown by `metrics_reporting_lag_minutes` (default 1), so that a metrics source
which reports a minute only once it has ended is not read as showing no
recovery before the minutes that would carry it can have been reported. For an
incident whose alert reports a series and names the rule that paged, the
deadline extended is the one read off that rule; for every other incident, it
is the one measured off the incident.

#### Scenario: A lagging source does not refute a recovery
- **GIVEN** a reporting lag of 1 and a source that reports each minute only
  after it ends
- **WHEN** an action ends the incident and the following minutes are clear
- **THEN** the wait lasts until those minutes are reported, and the action is
  confirmed rather than refuted

#### Scenario: A lag of 0 leaves the deadline where it was
- **GIVEN** a reporting lag of 0
- **WHEN** the recovery deadline is worked out for an action
- **THEN** it is the same instant it would be with no lag allowed for

### Requirement: A mode nothing answers ends the mitigation phase

The walk SHALL go on to Code-Fix when the gate refuses a candidate because no
mitigation answers its mode. It SHALL NOT pass to the next candidate and SHALL
NOT spend its remaining investigation rounds.

A candidate reached in the walk is the most likely explanation still standing.
Where that explanation says no mitigation applies, a lower-ranked one that does
admit a mitigation is a less likely reading of the same evidence, and acting on
it is acting against the diagnosis. Further rounds would re-read the same
evidence and arrive at the same mode.

#### Scenario: A refused mode is not followed by the next candidate
- **GIVEN** an incident whose leading candidate is a mode no strategy answers,
  and whose second candidate is one a rollback answers
- **WHEN** the gate refuses the leading candidate
- **THEN** no action is proposed for the second candidate, and the walk goes to
  Code-Fix

#### Scenario: No further round is spent
- **GIVEN** an incident with rounds remaining
- **WHEN** the gate refuses a candidate because nothing answers its mode
- **THEN** the Investigator is not asked again


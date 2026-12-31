# scale-out-mitigation Specification

## Purpose
Answering load that outgrew the capacity a deployment was sized for by
adding capacity it never had: the failure mode that calls for it, the tool
that performs it through the platform's own scaling operation rather than by
writing to a repository, the bound on how far one attempt may go, and what
such a change leaves behind for a withdrawal to put back. It is the one
generic mitigation that restores nothing, and it mitigates without resolving:
the repository still asks for the size that was too small, and the load is
still arriving.
## Requirements

### Requirement: Demand saturation is a failure mode of its own
The system SHALL carry a failure mode for a resource that was sized correctly
meeting load that has since grown, distinct from a resource leak. The two are
the halves of resource exhaustion and they are separated by what the correct
response is: a leak is answered by reclaiming what accumulated, and this is
answered by adding capacity the deployment never had. Since what dispatches on a
mode is the choice of mitigation, they are two modes.

The meaning that travels with the mode into the tool schema SHALL say what
separates it from its nearest neighbours - from a leak, that the consumption
moved *with* the traffic rather than independently of it; and from a bad
deployment and from a dependency's failure, that nothing changed and the time is
spent in the service's own work rather than waiting on somebody else's.

#### Scenario: The mode maps to the scale-out strategy
- **GIVEN** a hypothesis determining demand saturation
- **WHEN** a mitigation is proposed for it
- **THEN** a scale-out is proposed

#### Scenario: A leak and a saturated service reach different mitigations
- **GIVEN** two hypotheses, one determining a resource leak and one determining
  demand saturation
- **WHEN** a mitigation is proposed for each
- **THEN** the first proposes a restart and the second a scale-out

### Requirement: Scaling out is a mitigation Argus can take
The system SHALL offer, on the write tier, a tool that raises a deployment's
replica count, performed through the deployment platform's own scaling operation
rather than by writing to the configuration repository. It SHALL belong to the
declared set of generic mitigations, so it is taken without approval - on the
same ground the other six are, that it is a routine, well-understood procedure
applied before the cause is fully understood.

It SHALL be the first mitigation that adds something rather than restoring
something, and the set's criterion SHALL be unchanged by that: what admits an
action is membership of the set, never whether the change could be put back.

The system SHALL NOT offer the reverse. Capacity is never reduced autonomously,
because being wrong about scaling out costs money and being wrong about scaling
in costs an outage.

#### Scenario: A scale-out proceeds without approval
- **GIVEN** a proposed scale-out of the alerting service's deployment
- **WHEN** the gate is asked whether it may proceed
- **THEN** it proceeds, and the action is announced and recorded

#### Scenario: Scaling is performed through the platform, not the repository
- **WHEN** a scale-out is performed
- **THEN** the deployment platform's own scaling operation is called, and no
  commit, branch or pull request is written

### Requirement: The replica count to scale to is the tier's to resolve
The system SHALL NOT carry a target replica count on the proposed action. The
action SHALL name the service alone, and the tier that performs it SHALL
read the count that is running, derive the target from it, and report both back.

A target count is meaningless without the count it replaces; the count it
replaces is live state that only the write tier can read; and an agent naming an
absolute count would be asserting what the deployment is running now - a fact no
evidence in front of it carries, and one that is wrong the moment anybody has
scaled anything.

The count SHALL be read from the platform's live resource rather than from the
repository's configuration. What the repository holds is what the platform is
asked to converge on, which is a different number from the one in force as soon
as one scale-out has happened.

#### Scenario: The action carries no number
- **WHEN** a scale-out is proposed
- **THEN** it names the service and carries no replica count

#### Scenario: Both counts are reported back
- **GIVEN** a deployment running three replicas
- **WHEN** a scale-out is performed
- **THEN** the result says which count was running and which count is running
  now

#### Scenario: A second scale-out doubles what is running, not what git holds
- **GIVEN** a deployment whose repository says three replicas and which a
  previous scale-out left running six
- **WHEN** a scale-out is performed again
- **THEN** the count it replaces is six

### Requirement: Automated sync is suspended for the scale and restored by the undo
The system SHALL suspend the platform's automated reconciliation of the
application before scaling it, and SHALL record whether reconciliation was in
force as it was found. A GitOps controller reverts a live replica count at its
next sync, back to what the repository holds - so a scale-out taken under
automated sync is a mitigation with a timer on it, and the service would return
to saturation at a moment nothing in the record explains.

**Reconciliation is one instance of a general rule and not the rule itself.**
Anything that re-derives the state a mitigation just set has to be suspended or
changed before it is set, and a repository is only one such thing: a live
autoscaler owns the replica count too, and re-derives it from its own metric
within a sync period. So a scale-out is not the mitigation for a deployment whose
count an autoscaler is moving, and the system SHALL NOT suspend an autoscaler in
order to make one fit. That is a different mode with a different answer - the
controller is patched rather than worked around - and a scale-out that reached for
it would be one action silently becoming two.

The system SHALL therefore leave a live autoscaler alone. A scale-out of a service
with room below its autoscaler's ceiling is taken like any other action, for as many
replicas as that ceiling leaves room for, and one whose count the controller takes back is
not judged by the minutes that follow.

Where a count was taken back before it was in force, the system SHALL put back what is left
of the change before it hands the incident to a person: the count left to its autoscaler,
or as somebody set it, and the reconciliation Argus suspended resumed - unless a person set
the count, when it stays suspended and that is said, since resuming it would overwrite what
they set. The action's row SHALL say which. Nothing SHALL be put back where a person has
ended the incident by then: the change is carried for a withdrawal to put back.

The undo SHALL restore two things: the replica count that was running, and the
reconciliation setting as it was found. The setting SHALL never be restored to a
default - an application somebody had already stopped reconciling is left
stopped, because Argus does not turn on a thing it did not turn off.

The undo SHALL read the live count before writing anything, and SHALL put back
only what is still Argus's. A live count still the one Argus asked for, under
this action's mark, SHALL be set back to the count recorded; one already back
where Argus found it SHALL need no write and count as put back. Any other count,
the one Argus asked for without that mark among them, is somebody's change since:
the undo SHALL write nothing, SHALL leave automated sync suspended, and SHALL say what
it found - writing over it would decide that somebody else's change should not
stand. Where an autoscaler owns the count, the undo SHALL write no count, since a
count a controller re-derives is a count Argus is no longer responsible for, and
SHALL still resume the reconciliation Argus suspended.

#### Scenario: A scale-out suspends reconciliation first
- **GIVEN** an application the platform reconciles itself
- **WHEN** a scale-out is performed
- **THEN** automated sync is suspended before the count is changed, and the
  undo descriptor records that it had been in force

#### Scenario: An application already not reconciling is left that way
- **GIVEN** an application whose automated sync a human had already suspended
- **WHEN** a scale-out is performed and later undone
- **THEN** the count is put back and automated sync is left suspended

#### Scenario: The undo puts the count back
- **GIVEN** a scale-out that was refuted or an incident that was withdrawn, and
  a live count still the one Argus asked for, under this action's mark
- **WHEN** the undo runs
- **THEN** the replica count recorded on the descriptor is set again

#### Scenario: Somebody's change since is left standing
- **GIVEN** a scale-out whose live count somebody has since set to neither the
  count Argus found nor the count it asked for
- **WHEN** the undo runs
- **THEN** no count is written, automated sync stays suspended, and the answer
  says what was found

#### Scenario: A live autoscaler is not suspended by a scale-out
- **GIVEN** an application whose replica count an autoscaler is moving
- **WHEN** a scale-out is performed
- **THEN** only automated reconciliation is suspended, the autoscaler is left as
  it was found, and the undo descriptor records nothing about it

#### Scenario: A scale-out the controller undoes is not judged
- **GIVEN** a scale-out that asked for ten replicas, of an application whose autoscaler
  writes five back before the ten are serving
- **WHEN** the wait for the change finds five asked for, and all five available
- **THEN** the change has not arrived: the wait ends at once, the hypothesis is not
  refuted, no count is written back - the count is left to its autoscaler - the
  reconciliation Argus suspended is resumed, and the incident is handed to a person with
  that said

#### Scenario: A count a person set in place of the one Argus asked for
- **GIVEN** a scale-out of an application no autoscaler sizes, whose count a person lowers
  before its replicas are all serving
- **WHEN** the wait for the change finds fewer asked for than Argus asked for
- **THEN** their count is left as they set it, the reconciliation Argus suspended is still
  suspended, and the incident is handed to a person with both said

### Requirement: A scale-out at an autoscaler's ceiling is refused, and raising the ceiling is recommended
The system SHALL refuse a scale-out of a service whose deployment is asked to run as
many replicas as its autoscaler may ask for, or more, and SHALL recommend that a person
raise that ceiling, naming the service and the ceiling. The gate SHALL ask this on a read
made as it asks, last, and only of a scale-out nothing else refused.

The autoscaler is the one whose target is the service's own deployment: an application
may hold a worker with an autoscaler of its own, whose ceiling says nothing of the
service.

Every replica added over the ceiling is taken back, so the change would be gone before
anything about it was measured. The ceiling is somebody's limit on what the service may
use, so raising it is theirs, and it is what is recommended: a person told to scale out
would lose the replicas as Argus would.

This refusal SHALL end the mitigation phase, and the incident goes on to Code-Fix. A less
likely candidate behind the refused one is not tried: the likeliest explanation still
stands and what answers it is known, so acting on a less likely one would be acting
against it.

Where what scales the service could not be read, the system SHALL say so in the
incident's account and SHALL take the scale-out. Most services have room. The tier that
performs it reads the ceiling again, as it plans the change and as it writes it, and where
there is no room SHALL refuse it as one for a person, naming the ceiling, and never as one
that has gone as far as Argus may take it, which would move the walk on to a less likely
candidate.

#### Scenario: A service at its autoscaler's ceiling
- **GIVEN** a service asked to run five replicas, whose autoscaler may ask for five
- **WHEN** a scale-out of it reaches the gate
- **THEN** it is not performed, the refusal says the ceiling is five, raising it is what
  is recommended, and the incident ends as `RECOMMENDED`

#### Scenario: A service with room, or with no autoscaler
- **GIVEN** a service below its autoscaler's ceiling, or one no autoscaler sizes
- **WHEN** a scale-out of it reaches the gate
- **THEN** it is performed, and nothing is said of an autoscaler

#### Scenario: What scales the service cannot be read
- **GIVEN** a deployment platform that does not answer the gate
- **WHEN** a scale-out reaches it
- **THEN** the account says what scales the service could not be read, and the scale-out
  is performed

#### Scenario: The ceiling is reached between the gate and the change
- **GIVEN** a scale-out the gate let through, of a service whose autoscaler has since taken
  it to its ceiling
- **WHEN** the change is planned or written
- **THEN** nothing is changed, the refusal names the ceiling, and the incident is handed to
  a person

#### Scenario: No candidate is tried after the refused one
- **GIVEN** a scale-out refused at the ceiling, with a less likely candidate behind it
- **WHEN** the walk goes on
- **THEN** it goes to Code-Fix, and the other candidate's action is not attempted

### Requirement: A scale-out is bounded by how far it may go
The system SHALL bound the replica count a scale-out may reach, and SHALL refuse
to exceed it. The bound SHALL be held by the tier that performs the action, for
the reason the mapping from a service to a workload is held there: it is a fact
about the estate rather than about the incident.

Where an autoscaler sizes the deployment, the count SHALL stop at that autoscaler's ceiling
too, as it reads when the count is worked out and again when it is written. A count over it
is taken back whole, so asking for it would leave a change that worked unjudged. A ceiling
raised after the plan refuses nothing: the plan asks for no more than may be asked for now,
and is written as it asked. One lowered under what the plan asks for refuses it.

It is a second bound and not the cap. The cap bounds how many times a repeatable
mitigation may be attempted within one incident; this bounds how large any one
attempt may make the deployment. Either alone leaves the other's failure
available - a cap of two with no ceiling permits an unbounded second attempt,
and a ceiling with no cap permits attempts without end below it.

#### Scenario: A scale-out that would exceed the ceiling is clamped
- **GIVEN** a deployment running a count whose double exceeds the ceiling
- **WHEN** a scale-out is performed
- **THEN** the count is raised to the ceiling and the result says so

#### Scenario: A scale-out stops at the autoscaler's ceiling
- **GIVEN** a deployment asked to run four replicas, whose autoscaler may ask for five
- **WHEN** a scale-out is performed
- **THEN** five are asked for

#### Scenario: A scale-out at the ceiling is refused rather than repeated
- **GIVEN** a deployment already running the ceiling's count
- **WHEN** a scale-out is proposed
- **THEN** it is refused, the refusal names the bound, and the walk moves on to
  another candidate or escalates

### Requirement: A scale-out mitigates without resolving
The system SHALL treat a confirmed scale-out as a mitigation and never as a
resolution. The repository still holds the count the deployment was sized with,
the platform's reconciliation is suspended so that nothing re-applies it, and
the load that outgrew the capacity is still arriving. A withdrawal puts the first
two back, which returns the service to saturation.

No patch closes a shortfall of capacity, and the system SHALL NOT claim
otherwise on the model's behalf. The code tier is asked as it is for every other
mode - "I read the code and found nothing" and "nobody looked" reach the same
human and only one of them would be true - and whatever it answers is recorded
as the answer it is. What the system SHALL NOT do is treat a patch as the
resolution: the incident is mitigated by capacity or it is not mitigated at all,
and a proposal against the service's source neither ends this incident nor
resolves it.

Requiring the agent to *decline* would be a requirement on a model's reading
rather than on this system. An agent aimed by a conclusion that names no file
reads the repository at large, and any repository worth patching has something
in it to patch - so a rule saying "no patch for capacity" fails on the reading
rather than on the behaviour it meant to constrain.

#### Scenario: The incident is reported as mitigated
- **GIVEN** a scale-out whose subsequent minutes show the service well
- **WHEN** the outcome is recorded
- **THEN** the hypothesis is confirmed, the incident is mitigated, and it is not
  reported as resolved

#### Scenario: Withdrawing returns the deployment to where it was found
- **GIVEN** a mitigated incident that a human then withdraws
- **WHEN** the undo runs
- **THEN** the replica count and the reconciliation setting are both put back

#### Scenario: A patch is not what ended the incident
- **GIVEN** an incident whose mode is demand saturation and whose scale-out was
  confirmed
- **WHEN** the code tier is reached and answers, whether with a patch or with
  nothing to change
- **THEN** the answer is recorded as what it is, and the incident stays
  mitigated rather than resolved

# deployment-rollback-mitigation Specification

## Purpose
Returning a deployment to the revision it was running before: the failure modes
that call for it, the tool that performs it through the platform's own rollback
rather than by writing to a repository, and what such a change leaves behind for
a withdrawal to put back. One revision carries the code and the configuration it
shipped with, so one action answers a bad deployment and a configuration changed
into a broken state alike. It mitigates and does not resolve - the repository
still holds what caused the incident.
## Requirements
### Requirement: A config-induced failure is a failure mode of its own
The system SHALL carry a failure mode for a deployment's configuration having
been changed into a broken state, distinct from a bad deployment and from a
feature flag being toggled. What distinguishes it is what a reader of the
incident is being told: nothing in the code changed and nothing the configuration
points at is unwell, which is a different account of the incident from new code
having shipped, and a different fix afterwards - a values file rather than the
service's source.

The mapping from modes to mitigations SHALL be many-to-one. A mode is a
classification of what broke, and the strategy registry is a lookup over it, so
two modes MAY be answered by the same action where the same action is what helps:
a bad deployment and a broken configuration are both mitigated by returning the
deployment to the revision it ran before. The choice of mitigation SHALL NOT be
the test of whether a mode may exist.

#### Scenario: The mode maps to the rollback strategy
- **GIVEN** a hypothesis determining a config-induced failure
- **WHEN** a mitigation is proposed for it
- **THEN** a deployment rollback is proposed

#### Scenario: A bad deployment maps to the same strategy
- **GIVEN** a hypothesis determining a bad deployment
- **WHEN** a mitigation is proposed for it
- **THEN** a deployment rollback is proposed, the same action the config-induced
  failure is answered by

#### Scenario: A mode nothing answers is still refused in its own words
- **GIVEN** a hypothesis determining a mode no strategy answers
- **WHEN** the gate is asked
- **THEN** it refuses on the grounds that nothing in the set answers the mode,
  unchanged by this mode's arrival

### Requirement: Rolling a deployment back is a mitigation Argus can take
The system SHALL offer, on the write tier, a tool that rolls a deployment back
to a previously-deployed revision, performed through the deployment platform's
own rollback operation rather than by writing to the configuration repository.
The revision rolled back to SHALL be one the platform already deployed, so that
the change Argus makes is the replaying of a reviewed revision and never the
authoring of a new one. Committing to, merging into or otherwise writing the
configuration repository SHALL NOT be part of this mitigation.

The action, the tool and the undo descriptor SHALL be named for the deployment
they return rather than for the configuration, because one revision carries both
the code and the configuration it was deployed with, and the same call answers a
bad deployment and a broken configuration alike. A name saying "configuration"
would make the sentence a human reads about a rolled-back code deploy false.

#### Scenario: The rollback is performed through the platform's own operation
- **GIVEN** a proposed deployment rollback
- **WHEN** it is performed
- **THEN** the platform's own rollback operation is called, rather than the
  configuration repository being written to

#### Scenario: What is said names the deployment
- **GIVEN** a performed rollback, whatever mode it answered
- **WHEN** the action is narrated
- **THEN** it is said as the deployment having been returned to the revision it
  ran before, and never as a configuration having been rolled back

#### Scenario: No commit is written
- **WHEN** a deployment rollback is performed
- **THEN** no branch, commit or pull request is created in the configuration
  repository

#### Scenario: An application with no earlier entry cannot be rolled back
- **GIVEN** an application whose deployment history holds only the revision it
  is running
- **WHEN** a rollback is attempted
- **THEN** it is refused before anything is changed, and no mitigation is
  recorded as taken

### Requirement: Nothing is rolled back where the newest deployment is not the one blamed
The platform returns to the deployment before the newest. Where the newest is not the
revision the incident is put down to, a rollback would take somebody's other change away,
which may be the repair, and leave the blamed one in place. The system SHALL then propose
no action, for any mode a rollback answers, and SHALL record why.

The revision an incident is put down to SHALL be, in this order:
- the newest recorded deployment the candidate names, whole or by the start of its commit
  that no other deployed commit shares, whenever it was made;
- where it names none, the deployments whose own diff carried the setting or the file it
  blames: those made by the end of the onset, and every one where nothing dates the
  incident or the readings stop at its onset;
- where none did, and a revision was deployed after the onset, the newest that ran by the
  end of it. Not where the readings stop there, since what ended them may have come after
  that minute.

A run of deployments of one revision SHALL count once, by its first.

Where the newest deployment changed the platform's settings alone, the platform returns to
the same revision under its older settings. The system SHALL then propose no rollback for a
candidate that blames a setting or a file that revision's own diff carried, and SHALL name
no pair of revisions, since both would be the same one. A candidate that names the revision
SHALL be answered as it otherwise is.

The refusal SHALL name both revisions, so that a person chooses between going back past
both and going forward. It SHALL say that a rollback would return the service to the one
blamed only where the newest was deployed after the onset, the revision before it is the
one blamed, and the platform is known to go back to that one: the newest was deployed once,
or what its last deployment changed was read and is not the platform's settings alone.
Otherwise it SHALL say that a rollback would take another change away and leave the blamed
one in place. Where several deployments carried what is blamed and the newest is none
of them, it SHALL say that several did, and name neither as the one blamed.

Where the deployments could not be read, or nothing says which revision the incident is put
down to, the rollback SHALL be proposed as it otherwise is.

#### Scenario: Somebody deployed again in the middle of the incident
- **GIVEN** a revision R2 deployed before the onset and blamed, and R3 deployed after it
- **WHEN** a rollback would answer the candidate
- **THEN** nothing is rolled back, and the refusal says that R2 is blamed and R3 is running

#### Scenario: Two more were deployed before anybody noticed
- **GIVEN** R1, R2, R3 and R4 deployed before the onset in that order, and a candidate that
  names R2, or blames the setting that R2's diff alone moved
- **WHEN** a rollback would answer the candidate
- **THEN** nothing is rolled back, and the refusal says that the newest is not the one
  blamed, that R2 is, and that R4 is running

#### Scenario: Several carried it and the newest did not
- **GIVEN** R2 and R3 each moving the setting blamed, and R4 deployed after them without it
- **WHEN** a rollback would answer the candidate
- **THEN** nothing is rolled back, and the refusal says that several deployments made the
  change and nothing says which to undo

#### Scenario: What took the metrics away came after the last reading
- **GIVEN** a service whose readings stop at the onset, a candidate that blames a file, R2
  that changed it a day before, and R3 that changed it after the last reading
- **WHEN** a rollback answers the candidate
- **THEN** it is proposed

#### Scenario: The blamed revision was deployed again
- **GIVEN** a revision deployed before the onset, and the same revision again after it
- **WHEN** a rollback answers the candidate
- **THEN** it is proposed

#### Scenario: Only the platform's settings changed since
- **GIVEN** R2 whose diff moved the setting blamed, and R2 deployed again with other
  settings of the platform's
- **WHEN** a rollback would answer the candidate
- **THEN** nothing is rolled back, and the refusal says that a rollback would take another
  change away and leave the one blamed in place, and names no revision

### Requirement: The revision to return to is the platform's to resolve
The system SHALL name only the service when proposing a rollback, and the
tier performing it SHALL resolve which revision to return to - the deployment
before the running one, a run of history entries of one revision under one source being
one deployment. Where the running revision appears earlier in the history, the
rollback SHALL be refused as having nothing earlier to return to, since the
newest run is itself a return. The walk does carry the deploy history, as
vendor-neutral change events, and both the rollback and the corruption strategy read
it - but only to ask whether the candidate names a recorded deployment and whether
the newest is the one blamed, never which entry to return to (`corruption-mitigation-choice`). The platform's history entries, and
which of them precedes the running one, are read only in the tier, so an action
naming a revision would be naming one nothing above the tier could resolve. A
commit found in a diff is not necessarily a revision this application ever ran,
and rolling onto one would be shipping an untested state under the name of a
rollback.

#### Scenario: A proposed rollback names the service and nothing else
- **WHEN** a rollback is proposed for either deployment mode
- **THEN** it carries the service, and carries no revision, history entry
  or undo descriptor

#### Scenario: The entry returned to is the one before the running one
- **GIVEN** an application whose history holds two deployments
- **WHEN** a rollback is performed
- **THEN** the platform is asked to return to the earlier of the two

### Requirement: The tier reads the application's history and sync policy itself
The system SHALL read, in the tier performing the rollback, both which entry
the application is currently running and whether the platform is reconciling
the application on its own. Neither belongs above the write tier: a change
event is vendor-neutral by construction, and a history identifier and a sync
policy are one platform's vocabulary. A consumer holding them would be a
consumer that had learned which platform answered.

#### Scenario: The running entry and revision are recorded from what was read
- **WHEN** a rollback is performed
- **THEN** the descriptor it returns carries the history entry and the commit
  that were running before it acted

#### Scenario: An application with no sync policy is treated as not reconciling
- **GIVEN** an application whose state declares no automated sync
- **WHEN** a rollback is performed
- **THEN** the sync policy is left untouched, and the descriptor records that
  reconciliation was already off

### Requirement: Automated sync is suspended for the rollback and restored by the undo
The system SHALL suspend the application's automated sync before rolling back,
because a platform that reconciles continuously refuses a rollback while
automated sync is enabled and would re-apply the broken revision as soon as it
resumed. The suspension SHALL be recorded as part of the change, so that undoing
the mitigation can restore both the revision the application was on and the
sync setting it had.

The undo SHALL put back only what is still Argus's, and both together where it
is. Where somebody has changed
the deployment since - a revision they deployed, or images they set without a
deployment - the undo SHALL write nothing, SHALL leave the automated sync Argus
suspended suspended, and SHALL say what it found: putting the revision back
would overwrite them, and so would resuming sync.

#### Scenario: Sync is suspended before the rollback is attempted
- **GIVEN** an application whose automated sync is enabled
- **WHEN** a rollback is performed
- **THEN** automated sync is suspended first, and the rollback follows

#### Scenario: The undo restores the revision and the sync setting together
- **GIVEN** a performed rollback that is later withdrawn or refuted, and a
  deployment still as Argus left it
- **WHEN** it is undone
- **THEN** the application is returned to the revision it was on and its
  automated sync is restored to the state it had

#### Scenario: A deployment somebody changed since is left as they set it
- **GIVEN** a performed rollback, and a deployment somebody changed after it
- **WHEN** it is undone
- **THEN** the deployment is left as found, the automated sync Argus suspended
  stays suspended, and the undo says so

#### Scenario: An application already not auto-syncing is left as it is
- **GIVEN** an application whose automated sync is already disabled
- **WHEN** a rollback is performed and later undone
- **THEN** the undo leaves automated sync disabled rather than enabling it

### Requirement: A rollback mitigates without resolving
The system SHALL treat a confirmed deployment rollback as having mitigated the
incident and not as having resolved it. The repository still holds the change
that caused the incident, so the incident SHALL remain open for a fix, and what
the rollback bought is the service being well while somebody makes one.

What the remaining fix changes SHALL follow from the mode rather than from the
action: a config-induced failure is fixed in the deployment's values file, and a
bad deployment in the service's source. This is the distinction the two modes
carry now that one action answers both.

#### Scenario: A confirmed rollback does not resolve the incident
- **GIVEN** a rollback whose verdict is confirmed
- **WHEN** the incident's status is derived
- **THEN** it is mitigated rather than resolved

#### Scenario: The remaining fix for a configuration fault is a values change
- **GIVEN** a mitigated config-induced failure
- **WHEN** a fix is proposed
- **THEN** it changes the deployment's values file rather than the service's
  source

#### Scenario: The remaining fix for a bad deployment is a source change
- **GIVEN** a mitigated bad deployment
- **WHEN** a fix is proposed
- **THEN** it changes the service's source

### Requirement: A rollback answers a rollout that never converged
The system SHALL map an in-flight compatibility break to the same deployment
rollback that answers a bad deployment and a config-induced failure, and SHALL
add no action, no undo descriptor and no member of the pre-authorised set to do
it.

What the action achieves here differs from what it achieves for the other two,
and the difference SHALL be what the mitigation is said to have done. For a bad
deployment and a broken configuration, going back removes the thing that was
wrong. Here nothing that was deployed is wrong: going back **converges the
fleet**, and it is one version serving rather than the older version serving that
ends the incident.

It follows that the mitigation is indifferent to direction in principle and not
in practice. Converging forward would end the incident equally, and the system
SHALL NOT do so, because completing a rollout cannot be put back - there is no
returning a fleet to half-deployed - and an action that cannot be undone is not
one Argus takes unasked.

#### Scenario: The third mode reaches the rollback
- **GIVEN** an incident determined as an in-flight compatibility break
- **WHEN** a mitigation is selected
- **THEN** the deployment rollback is proposed, by the same strategy that answers
  a bad deployment

The narration SHALL go on saying the action and not the reason. One line serves
all three modes - the deployment was returned to the revision it ran before -
because that is what happened in every one of them, and a line that varied with
the diagnosis would be the record asserting a verdict the action itself does not
carry. Where the three differ is the account the incident gives, which is the
hypothesis's own words and the postmortem's, and that is where the difference
belongs.

#### Scenario: What is said names the action and not a verdict on the revision
- **GIVEN** a rollback performed against an in-flight compatibility break
- **WHEN** the action is narrated
- **THEN** it is said as the deployment having been returned, in the same words a
  rollback against either other mode is said in, and says nothing about a
  revision having been faulty

#### Scenario: Converging forward is not offered
- **GIVEN** an incident determined as an in-flight compatibility break
- **WHEN** the mitigations available for it are enumerated
- **THEN** completing the rollout is not among them

### Requirement: Rolling back answers output-quality degradation
The strategy registry SHALL map `output-quality-degradation` to the deployment
rollback, as it maps a bad deployment and a config-induced failure: a revision
that made the answers worse is undone by returning to the one that answered well.

#### Scenario: The mode maps to the rollback strategy
- **GIVEN** a hypothesis determining output-quality degradation
- **WHEN** a mitigation is proposed for it
- **THEN** a deployment rollback is proposed


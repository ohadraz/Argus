# flag-revert-mitigation Specification

## Purpose
What the Mitigator does once a cause has been named: choose a reversible
action deterministically, identify the flag to put back from what the provider
recorded as changing, take the action, and measure the verdict from re-queried
metrics - undoing the action when that verdict refutes it.
## Requirements
### Requirement: A generic mitigation is chosen from the cause, in code
The Mitigator SHALL derive the action to take from the hypothesis's
`failure_mode` and the subject it names, deterministically and without asking a
model. A cause with no mapped generic mitigation SHALL yield no action rather
than an approximate one.

The action's admissibility SHALL be decided by whether its kind belongs to the
declared set of generic mitigations, not by whether it can be undone. The two
coincided while reverting a flag was the only mitigation implemented, and they
part company for the first mitigation that changes no persistent state: such an
action has nothing to put back, so a rule written as "must be undoable" would
refuse it, while the rule both industry frames actually use - a closed,
pre-authorised set of routine responses - admits it.

Reading the Investigator's conclusion is not a second investigation: choosing an
action stays a pure function of the hypothesis and the recorded changes handed
to it, with no retrieval of its own and no judgement about what caused the
incident.

#### Scenario: A flag-toggle cause yields a flag revert
- **GIVEN** a hypothesis whose cause is a feature-flag toggle
- **WHEN** an action is proposed for it
- **THEN** the proposed action is to put the flag back to the state it held
  before the change

#### Scenario: A resource-leak failure mode yields a restart
- **GIVEN** a hypothesis whose failure mode is a resource leak, naming a service
- **WHEN** an action is proposed for it
- **THEN** the proposed action is to restart that service

#### Scenario: A cause with no generic mitigation yields none
- **GIVEN** a hypothesis whose cause has no generic mitigation mapped to it
- **WHEN** an action is proposed for it
- **THEN** no action is proposed, and the walk goes to Code-Fix, after which the
  incident is escalated

#### Scenario: An action that changes nothing to put back is still admitted
- **GIVEN** a proposed action whose kind is a declared generic mitigation and
  which records no undo descriptor
- **WHEN** the gate is asked whether it may proceed
- **THEN** it proceeds, and the absence of an undo descriptor is recorded as
  there being nothing to put back rather than as a missing value

#### Scenario: Choosing an action reaches no model
- **WHEN** an action is proposed for any hypothesis
- **THEN** no model call is made

### Requirement: The flag to revert is identified from the provider's change history
The Mitigator SHALL revert the flag the hypothesis names, confirmed
against the flag changes the provider recorded in the environment from the
change lookback before the incident's onset up to now - the lookback the
Investigator's own reads take, so a change the investigation could blame is one
Mitigation reads. Where nothing dates the incident, the lookback SHALL be counted
back from now. The deploy history SHALL be read over the same window. The
hypothesis says *which* flag; the provider's history says whether it
really changed and in which direction, and that history remains the only
authority for the direction of the revert.

Where the hypothesis names a flag the provider recorded as changing, that is the
flag. Where it names one the provider recorded no change for, the agent SHALL
take no action, and the gate SHALL refuse the candidate as naming a change
nothing recorded - the Investigator named something the environment does not
corroborate, which is a disagreement a human resolves rather than a write Argus
should guess at.

Where the hypothesis names no flag, the agent SHALL take no action, however many
flags the provider recorded as changing - even exactly one - and the gate SHALL
refuse the candidate as having no mitigation proposed. Its one change can be a
flag the Investigator never weighed: reverting it would be acting on a cause
nobody blamed.

A refused candidate ends that attempt, not the incident: the walk SHALL move on
to the next candidate.

Where a flag changed more than once, the change undone SHALL be the one the
incident began with: the latest made by the end of the onset, and the latest of
all where nothing dates the incident. That is the latest of either kind, a switch or a
change to who gets the flag. Where the flag now stands the other way
than that change left it, somebody has put it back, and the agent SHALL take no
action: the gate SHALL refuse the candidate as naming a flag already put back,
because undoing that would bring the fault back. Where every change of it the provider recorded came after the incident
began, none of them is what the incident began with, and the agent SHALL take no
action: the gate SHALL refuse the candidate as naming a flag that changed only
since, and a person decides. A flag somebody switched off to stop an incident is
one of these, and switching it back on would restore the fault. Where the
service published none of the incident's minutes, the minute the incident is
dated from is only the first that nothing was heard in, which a series read less
often than every minute reaches before the change that ended it - so where none
of the flag's changes came by then, the earliest since is the one undone.

Argus switches a flag on or off and never changes who gets it. Where the change the incident
began with is to who gets the flag, the agent SHALL undo the switch that turned the flag on
before it, where the provider recorded one in the window: off is a state the service ran in.
Where it recorded none, the agent SHALL take no action, and the gate SHALL refuse the
candidate as naming a change to who gets the flag, saying who got it before and who gets it
since, for a person to put back. Where the flag was switched off since, or is given again to
those who got it before, it is a flag already put back.

Current state alone SHALL NOT be used to identify the flag: a flag
switched off into an incident is indistinguishable by evaluation from one that
has been off all along. The flag name SHALL NOT come from Argus's own
configuration, which would hardcode one environment's answer into the agent.

#### Scenario: The flag the hypothesis names is the one reverted
- **GIVEN** a flag-toggle hypothesis naming a flag, and a history in which that
  flag and one other both changed
- **WHEN** mitigation runs
- **THEN** the named flag is the one changed back, and the other is left alone

#### Scenario: A named flag the provider never recorded is refused
- **GIVEN** a flag-toggle hypothesis naming a flag the provider recorded no
  change for
- **WHEN** mitigation runs
- **THEN** no flag is changed, the gate refuses the candidate as naming a
  change nothing recorded, and the walk moves on to the next candidate

#### Scenario: The direction comes from the history, not from the hypothesis
- **GIVEN** a flag-toggle hypothesis naming a flag the provider recorded as
  having been switched off
- **WHEN** mitigation runs
- **THEN** the flag is switched on, whatever direction the hypothesis's prose
  described

#### Scenario: A lone changed flag is not reverted unless the hypothesis names it
- **GIVEN** exactly one flag changed in the window and a flag-toggle hypothesis
  naming no flag
- **WHEN** mitigation runs
- **THEN** no flag is changed, the gate refuses the candidate as having no
  mitigation proposed, and the walk moves on to the next candidate

#### Scenario: A flag given to more users is left to a person
- **GIVEN** a flag-toggle hypothesis naming a flag that was on throughout the window, and who
  gets it changed at the onset
- **WHEN** mitigation runs
- **THEN** no flag is changed, the gate refuses the candidate naming who got the flag and who
  gets it, and the walk moves on to the next candidate

#### Scenario: A flag switched on and then given to more users is switched off
- **GIVEN** a flag switched on in the window and given to more users by the end of the onset
- **WHEN** mitigation runs
- **THEN** the flag is switched off

#### Scenario: A flag toggled more than once is put back to its state before the change it began with
- **GIVEN** a flag was toggled twice by the end of the onset and a flag-toggle
  hypothesis naming it
- **WHEN** mitigation runs
- **THEN** the flag is set to the state it held before the later of the two
  changes

#### Scenario: A change made hours before the onset is found
- **GIVEN** a flag switched on at 09:00, a service failing from 14:00 as its load
  rose, and a flag-toggle hypothesis naming that flag
- **WHEN** mitigation runs at 14:10
- **THEN** the flag is switched off

#### Scenario: A flag somebody has put back is left as they put it
- **GIVEN** a flag switched on at 09:00, a service failing from 14:00, and a
  person who switched the flag off at 14:08
- **WHEN** mitigation runs at 14:10 for a flag-toggle hypothesis naming it
- **THEN** no flag is changed, the gate refuses the candidate as naming a flag
  already put back, and the walk moves on to the next candidate

#### Scenario: A flag that changed only since the incident began is left as it is
- **GIVEN** a service failing from a known minute, and a flag-toggle hypothesis
  naming a flag whose every recorded change came after that minute
- **WHEN** mitigation runs
- **THEN** no flag is changed, the gate refuses the candidate as naming a flag
  that changed only since the incident began, and the walk moves on to the next
  candidate

#### Scenario: A flag changed as the readings stopped is put back
- **GIVEN** a service that published none of the incident's minutes, and a
  flag-toggle hypothesis naming a flag whose only recorded change came just
  after the first silent one
- **WHEN** mitigation runs
- **THEN** the flag is changed back

#### Scenario: An ambiguous environment is refused rather than guessed at
- **GIVEN** more than one flag changed in the window and a flag-toggle
  hypothesis naming no flag
- **WHEN** mitigation runs
- **THEN** no flag is changed, the gate refuses the candidate as having no
  mitigation proposed, and the walk moves on to the next candidate

#### Scenario: Nothing changed is refused rather than acted on
- **GIVEN** no flag changed in the window and a flag-toggle hypothesis naming
  no flag
- **WHEN** mitigation runs
- **THEN** no flag is changed, the gate refuses the candidate as having no
  mitigation proposed, and the walk moves on to the next candidate

### Requirement: A flag is reverted in whichever direction it was changed
The Mitigator SHALL undo a flag change in either direction: a flag that
was switched on SHALL be switched off, and a flag that was switched off SHALL be
switched on. An incident caused by a flag being withdrawn is as real as one
caused by a flag being introduced, and an agent that can only turn flags off
cannot mitigate the first at all.

The write SHALL be confirmed before it is reported as made. Where nobody is left out of the
flag, by what the service would be told of it. Where the flag is given to some users alone,
that answer depends on who is asking, so the write SHALL be confirmed by the state the
provider holds.

#### Scenario: A flag that was switched on is switched off
- **GIVEN** the flag's latest recorded change enabled it
- **WHEN** the action is taken
- **THEN** the flag is off afterwards, as the provider reports it

#### Scenario: A flag that was switched off is switched on
- **GIVEN** the flag's latest recorded change disabled it
- **WHEN** the action is taken
- **THEN** the flag is on afterwards, as the provider reports it

#### Scenario: The undo descriptor records the state the flag was actually in
- **GIVEN** an action undoing a change that had switched a flag off
- **WHEN** the action's undo descriptor is read
- **THEN** it records the flag as having been off, not as having been on

### Requirement: The verdict is measured from re-queried metrics
After taking an action, the Mitigator SHALL re-query the same metrics
channel the Investigator read and SHALL return `confirmed` only where the
service's minutes after the action no longer depart from its baseline. The
judgement of whether a minute departs SHALL be the same one used to locate an
onset, so that the two agents cannot disagree about whether the same minute was
healthy.

Where the minutes after the action are **absent** rather than elevated, this
requirement does not apply and `unreadable-service-recovery` decides. A minute
with no reading has no level to judge, and a window with no departure in it is not
thereby a service that recovered - which is the one case in which reading levels
gives a confident answer to a question nobody asked.

#### Scenario: A recovered service confirms the hypothesis
- **GIVEN** an action has been taken and the minutes after it sit at the
  service's baseline
- **WHEN** the verdict is formed
- **THEN** it is `confirmed`

#### Scenario: A service still failing refutes it
- **GIVEN** an action has been taken and the minutes after it still depart from
  the baseline
- **WHEN** the verdict is formed
- **THEN** it is `refuted`

#### Scenario: The verdict is not read from the minute in progress
- **GIVEN** an action taken partway through a minute
- **WHEN** the verdict is formed
- **THEN** it rests on a minute that began after the action, not on the minute
  the action fell inside

#### Scenario: No recovery within the allowed time is refuted, not an error
- **GIVEN** an action has been taken and the service has not returned to
  baseline within the configured time
- **WHEN** the verdict is formed
- **THEN** it is `refuted`

#### Scenario: Absent minutes are judged by the other rule
- **GIVEN** an action has been taken and no minute at or after it carries a
  reading at all
- **WHEN** the verdict is formed
- **THEN** it is decided by whether the readings return, not by whether anything
  departs

### Requirement: A refuted action is undone

Where an action's verdict is `refuted`, the system SHALL restore the state
recorded in that action's undo descriptor before the incident proceeds, and
SHALL do so only where nothing has changed the flag since Argus wrote it, judged
from the provider's record of changes rather than from the flag's current value.
An action that did not resolve the symptom was taken on a hypothesis the evidence
has not borne out, and leaving its change in place would mean production state
was altered for a cause that was not the cause, with no one told - but a flag
somebody has changed since is no longer Argus's to put back, and overwriting it
would replace a deliberate human change with a state nobody chose.

The refuted path is where this matters most quietly. A withdrawal has a person
watching; a refutation happens in the middle of a walk with nobody looking, and
an undo that overwrote somebody there would be discovered later or not at all.

#### Scenario: A refuted flag revert puts the flag back
- **GIVEN** a flag was changed and the service's minutes after it still depart
  from the baseline
- **WHEN** the verdict is formed
- **THEN** the flag holds the state named in the undo descriptor again, as the
  provider reports it

#### Scenario: A confirmed action is left in place
- **GIVEN** a flag was changed and the service recovered, with the flag still as
  Argus set it
- **WHEN** the verdict is formed
- **THEN** the flag keeps the state the action put it in

#### Scenario: A flag changed from outside is not overwritten by the undo
- **GIVEN** a refuted action whose flag somebody changed after Argus wrote it
- **WHEN** the undo runs
- **THEN** the flag is left as found, and the incident records that it was
  changed from outside rather than put back

#### Scenario: A flag changed from outside a moment ago is still not overwritten
- **GIVEN** a refuted action whose flag was changed from outside so recently
  that the provider still evaluates the value Argus wrote
- **WHEN** the undo runs
- **THEN** the flag is left as found, because the change is in the provider's
  record whether or not its evaluation has caught up

#### Scenario: A failed restore escalates rather than passing quietly
- **GIVEN** a refuted action whose recorded state cannot be restored
- **WHEN** the restore is attempted
- **THEN** the incident escalates, carrying both the action taken and the failure
  to restore it

### Requirement: One action per candidate, enforced by the database
The system SHALL record an action before taking it, and SHALL permit at most
one action per incident and candidate. The record SHALL be what claims the
right to act: a walk that cannot write it SHALL NOT take the action, and SHALL
NOT announce one. The system SHALL NOT decide this by reading first and acting
after, because two walks reading at the same moment would both find nothing and
both act.

#### Scenario: A resumed walk does not act a second time
- **GIVEN** an incident whose action for a candidate is already recorded
- **WHEN** the mitigation node runs again for that same candidate
- **THEN** no action is taken, no second attempt is announced, and the answer
  is the outcome already recorded

#### Scenario: The walk that claims the action is the one that takes it
- **GIVEN** an incident with no action yet recorded for a candidate
- **WHEN** the mitigation node runs for it
- **THEN** the action is taken and its outcome recorded against the claim

### Requirement: An action claimed but never answered for is settled by its platform's record
The system SHALL treat a recorded action carrying no outcome as unresolved
rather than as taken or as untaken. For an action that goes through the flag
provider, the system SHALL ask the provider's own record whether the change
reached it. Where the provider records the change, the system SHALL record the
action as made and ask whether the change still stands - no second action is
taken. Where it stands, the system SHALL watch the service for its verdict, as
it would have had the worker lived; where somebody has changed it since, or
nobody can say, the incident SHALL escalate. Where the provider records no such
change, the system SHALL take the action. Either way, where the metrics kept no
longer reach back to when the incident began, nothing could judge the change:
the system SHALL neither watch nor take it, and the incident SHALL escalate.
Where the provider cannot say - unreachable, or attributing nothing to Argus
because it shares a credential with its operators - the incident SHALL escalate
rather than act on the guess.

For an action through any other platform - a rollback, a scale-out, a pin - the
system SHALL NOT ask the flag provider, whose record knows nothing of it and
would answer "no such change" for a change that was made. It SHALL ask that
action's own platform whether the change landed, and settle it on the same
terms. A restart or a cache discard has no plan and no record of whether it
ran, and is never done twice on a guess: the incident SHALL escalate as an
action nothing can account for.

#### Scenario: A change that landed but was never measured is carried on
- **GIVEN** an action recorded with no outcome, whose change the provider
  records as made and still standing
- **WHEN** the walk resumes
- **THEN** no second action is taken, the action is recorded as made, and the
  service is watched for its verdict

#### Scenario: A change made too long ago to judge is handed over
- **GIVEN** an action recorded with no outcome, whose change the provider
  records as made and still standing, and metrics kept that no longer reach
  back to when the incident began
- **WHEN** the walk resumes
- **THEN** no second action is taken, the service is not watched, and the
  incident escalates

#### Scenario: A change that never landed is taken now
- **GIVEN** an action recorded with no outcome, and a provider recording no
  such change
- **WHEN** the walk resumes
- **THEN** the action is taken and its outcome recorded

#### Scenario: A provider that cannot say is not read as nothing having happened
- **GIVEN** an action recorded with no outcome, and a provider that cannot
  answer whether the change was made
- **WHEN** the walk resumes
- **THEN** the incident escalates rather than acting again

#### Scenario: A deployment action is settled by its own platform
- **GIVEN** a rollback, a scale-out or a pin recorded with no outcome
- **WHEN** the walk resumes
- **THEN** the flag provider is not asked, and the platform that action goes
  through is asked whether the change landed

#### Scenario: A restart is not settled on a guess
- **GIVEN** a restart or a cache discard recorded with no outcome
- **WHEN** the walk resumes
- **THEN** no platform is asked, no second action is taken, and the incident
  escalates

### Requirement: Argus can recognise its own change in the provider's record
The system SHALL be able to determine whether a recorded flag change was made
by Argus itself, from the author the provider attributes it to. A deployment
that cannot make that distinction SHALL report that it cannot, and SHALL NOT
report that no such change was made.

#### Scenario: Argus's own change is recognised as its own
- **GIVEN** a flag Argus changed through its own credential
- **WHEN** the provider's record is asked about that flag
- **THEN** the change is recognised as Argus's

#### Scenario: Somebody else's change to the same flag is not Argus's
- **GIVEN** a flag changed by a person rather than by Argus
- **WHEN** the provider's record is asked about that flag
- **THEN** the change is not reported as Argus's

#### Scenario: A deployment that cannot attribute says so
- **GIVEN** a deployment whose credential the provider attributes to nobody in
  particular
- **WHEN** the provider's record is asked whether Argus made a change
- **THEN** the answer is that it cannot be known, distinguishably from no
  change having been made


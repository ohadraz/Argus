# conditional-action-undo

## Purpose
Putting back what Argus changed, but only where nobody else has changed it since. Every
reversible mitigation owes an undo, and an undo run blindly is a second
unrequested write - it overwrites whatever a person did to the subject after
Argus acted, which is exactly what they were doing when they withdrew the
incident. So for a flag the question is asked of the provider's record of who
changed what and when, never by comparing the flag's current value against the
value Argus wrote: a provider serving current state from its own cache reports an
empty room for as long as that cache is stale, and the change at risk of being
overwritten in that window is a deliberate human one. For a change on the
deployment platform it is asked of what the platform holds, read by the write
tier before it writes. Where the subject was touched, the
undo declines and says it was overridden from outside, which is a different fact
from an undo that was attempted and failed.

## Requirements

### Requirement: An undo is conditional on nobody else having changed what Argus left

The system SHALL restore the state named in an action's undo descriptor only
where nothing has changed the subject since Argus wrote it. Where anything has,
the system SHALL leave it alone and record that it was overridden from outside.

For a flag, the question SHALL be answered from the provider's record of changes
- who changed what, and when - and SHALL NOT be answered by comparing the flag's
current value against the value Argus wrote. A provider serves current state
from a cache it refreshes on its own schedule, so a comparison of values reports
that nobody has been in there for as long as that cache is stale. Nobody in
production waits for a cache, and the change being overwritten in that window is
a deliberate human one.

For a change on the deployment platform - a rollback, a scale-out, an autoscaler
pin or an accelerator pin - the write tier SHALL answer it from what the platform
holds, read before anything is written and compared with what the action's undo
descriptor records it found and set. The marks on the platform's objects SHALL
NOT decide it alone, since a person's edit leaves them in place. A replica count,
an autoscaler's floor or a node selector still the one Argus asked for SHALL count
as Argus's only where its object carries this action's mark, since the value alone
says only that somebody set it.

A subject still as Argus left it SHALL be put back; one already back where Argus
found it SHALL count as put back with nothing written; a replica count an
autoscaler now owns SHALL be left to it, with no count written and the
reconciliation Argus suspended resumed; and a rollback whose platform is in the
middle of a sync of its own, or whose rollback has not yet finished, SHALL be
reported as not established, with nothing written. Anything else is somebody's
change since, and SHALL be left as they set it, with the reconciliation Argus
suspended left suspended.

A blind restore would overwrite a deliberate change made by a human after
Argus acted - and where the undo is being run because that human withdrew the
incident, overwriting them is precisely the thing being withdrawn from.

#### Scenario: An untouched flag is put back

- **GIVEN** an action whose flag nothing has changed since Argus wrote it
- **WHEN** the action is undone
- **THEN** the flag is restored to the state named in the undo descriptor

#### Scenario: A flag somebody else changed is left alone

- **GIVEN** an action whose flag somebody other than Argus changed after Argus
  wrote it
- **WHEN** the action is undone
- **THEN** the flag is not written, and the outcome records that it was changed
  from outside

#### Scenario: A change that was made and taken back is still a change

- **GIVEN** an action whose flag somebody switched and then switched back, so
  that it now holds exactly what Argus wrote
- **WHEN** the action is undone
- **THEN** the flag is left as found, because somebody has been in there since
  Argus wrote it

#### Scenario: A history that cannot be read is not written over

- **GIVEN** an action whose flag's change history cannot be read
- **WHEN** the action is undone
- **THEN** nothing is written, and the outcome records that the state could not
  be established

### Requirement: Every undone action reports which of the five it was

Undoing an action SHALL yield, for each action, one of: restored; left as found
because it was changed from outside; left standing, changed from outside with
the reconciliation Argus suspended still in place; not established; or no undo
was owed, for an action that owes none. An undo SHALL NOT report success where
nothing was written, save for a subject already back where Argus found it and a
replica count left to its autoscaler. An undo that finds Argus's own write tier
out of reach SHALL yield none of the five: it is tried again, as
`mitigation-retry-walk` says.

#### Scenario: A run of actions each report their own outcome

- **GIVEN** an incident with three actions, one still as Argus left it, one
  changed from outside, one unreadable
- **WHEN** they are undone
- **THEN** three outcomes are recorded, one of each, and the incident carries
  all three

### Requirement: The record is asked from the moment Argus wrote

The undo SHALL ask the provider what changed from the moment Argus's own write
was recorded, using the time the provider recorded it rather than a time Argus
took from its own clock. The undo descriptor SHALL carry that moment, written
into it by the call that made the change, since that call is the only thing that
knows when the provider recorded it.

An undo descriptor that carries no such moment SHALL report that the state could
not be established. Guessing from the current value is the failure this
requirement exists to remove, and a descriptor written before this rule existed
is not evidence that nobody has been in there.

Changes the provider attributes to Argus itself SHALL NOT count as somebody
else's. Where no actor is configured for Argus, the provider's record cannot tell
Argus's changes from anybody's, and the undo SHALL write nothing and report that
the state could not be established rather than act on an attribution it does not
have.

#### Scenario: Only changes after Argus's write are considered

- **GIVEN** a flag somebody changed before Argus wrote to it and nobody has
  changed since
- **WHEN** the action is undone
- **THEN** the flag is restored, because the earlier change is not evidence of
  anybody being in there after Argus

#### Scenario: Argus's own write is not read as somebody else's

- **GIVEN** an action whose only recorded change since Argus wrote is Argus's
  own write
- **WHEN** the action is undone
- **THEN** the flag is restored

#### Scenario: A descriptor with no recorded moment is not acted on

- **GIVEN** an action whose undo descriptor does not say when Argus wrote
- **WHEN** the action is undone
- **THEN** nothing is written, and the outcome records that the state could not
  be established

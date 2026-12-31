# corruption-mitigation-choice

## Purpose
Choosing the action that answers silent data corruption. Every other mode names
its action, because the mode itself says what kind of thing went wrong; this one
says only that the data is wrong, and a flag, a deployment, a migration or a
person at a console can each have made it so. So the mode chooses the family of
answers - undo the change - and the change the candidate names, confirmed against
the record, chooses which: a recorded flag change is answered by putting the flag
back, a recorded deployment by returning it. Where the candidate names no recorded
change, nothing is proposed - the gate refuses the candidate and the walk moves on
to the next - because a recommendation is read and acted on by a person, and a
rollback recommended for a change nobody weighed sends somebody to undo work that
may not have caused the fault. The choice is made from the flag and deploy
histories read once at the top of the round, so the candidate chosen and the
action proposed are reasoned from one account of what changed.

## Requirements

### Requirement: Silent data corruption is answered by undoing the change the candidate names

The system SHALL choose the mitigation for silent data corruption from the change
the candidate names, as the record holds it: a recorded flag the candidate names
is answered by putting the flag back, and a recorded revision it names, or a file
or a setting in one that exactly one recorded revision changed - among those
deployed by the end of the onset where there is one and the readings do not stop at
it, and a revision deployed twice counting once - by returning the deployment, where
that deployment is the newest. Where it is not, returning the newest would leave it in
place, and the system SHALL propose nothing and say so (`deployment-rollback-mitigation`).
Where the candidate names no recorded change, the system SHALL propose nothing, even with
a change in the record.

Every other mode determines its action, because the mode is itself a statement
about what kind of thing went wrong. This one does not: it says the data is
wrong, and a flag, a deployment, a migration or a person at a console can each
have made it so. So the mode chooses the family of answers - undo the change -
and the candidate's subject, confirmed against the record, chooses which.

Nothing rather than a guess where the candidate names no recorded change, because
a recommendation is still read and acted on by a person. A change in the
histories can be one the Investigator never weighed, and a rollback recommended
for it sends somebody to undo a week of somebody else's work for a fault it may
not have caused.

#### Scenario: A flag change at the onset is answered by the flag revert
- **GIVEN** a candidate naming silent data corruption, and a flag history holding
  the change the candidate names
- **WHEN** Mitigation proposes an action
- **THEN** it is the flag revert, exactly as before this choice existed

#### Scenario: A recorded deployment the candidate names is answered by the rollback
- **GIVEN** a candidate naming silent data corruption and a deployment's revision,
  an empty flag history, and a deploy history whose newest is that deployment
- **WHEN** Mitigation proposes an action
- **THEN** it is the rollback of the alerting service's deployment

#### Scenario: A deployment the candidate names under a newer one proposes nothing
- **GIVEN** a candidate naming silent data corruption and a deployment's revision, and
  a deploy history holding that deployment and a newer one of another revision
- **WHEN** Mitigation proposes an action
- **THEN** it proposes none, because the newest deployment is not the one blamed

#### Scenario: A change the candidate does not name proposes nothing
- **GIVEN** a candidate naming silent data corruption and no recorded change, and
  a deploy history holding a deployment
- **WHEN** Mitigation proposes an action
- **THEN** it proposes none

#### Scenario: Neither change recorded proposes nothing
- **GIVEN** a candidate naming silent data corruption, and empty flag and deploy
  histories
- **WHEN** Mitigation proposes an action
- **THEN** it proposes none

#### Scenario: A flag the candidate names wins over a deployment beside it
- **GIVEN** a candidate naming silent data corruption and a flag, and histories
  holding both that flag's change and a deployment
- **WHEN** Mitigation proposes an action
- **THEN** it is the flag revert

### Requirement: The deploy history is read once per round, beside the flag history

The system SHALL read the deploy history at the top of each round, anchored on
the same minute as the flag history, and SHALL hand both to every caller that
asks which action answers a candidate.

The flag history is read there for a reason that holds for this one too: the
candidate chosen and the action proposed must be reasoned from one account of
what changed. A deploy history that could not be read SHALL be kept as unread in
the walk's state and SHALL reach Mitigation as unread: a candidate naming no
change that was read is then refused for the record nobody could read, and no
other mode SHALL be refused because of it: a rollback asks the history only whether
the newest deployment is the one blamed, and unread it is as far as anybody knows.

#### Scenario: Both callers see the same deployments
- **GIVEN** a round whose deploy history holds a deployment
- **WHEN** the candidates are ranked and an action is later proposed
- **THEN** both were asked with that same deployment

#### Scenario: An unread deploy history proposes no rollback for corruption
- **GIVEN** a candidate naming silent data corruption and a revision, an empty flag
  history, and a deploy history that could not be read
- **WHEN** Mitigation proposes an action
- **THEN** it proposes none, because the history of the deploys could not be read

#### Scenario: A recorded deployment is returned though the flags were not read
- **GIVEN** a candidate naming silent data corruption and a revision, a deploy
  history holding it, and a flag history that could not be read
- **WHEN** Mitigation proposes an action
- **THEN** it is the rollback of the alerting service's deployment

#### Scenario: Neither history could be read
- **GIVEN** a candidate naming silent data corruption and a change no diff that was
  read holds, and neither history read
- **WHEN** Mitigation proposes an action
- **THEN** it proposes none, because neither the history of the flags nor the
  history of the deploys could be read

#### Scenario: Other modes are answered though the deploy history was not read
- **GIVEN** a candidate naming any mode other than silent data corruption that a
  mitigation answers
- **WHEN** Mitigation proposes an action and the deploy history could not be read
- **THEN** it proposes what it would with no deployment recorded

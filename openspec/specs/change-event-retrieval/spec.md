# change-event-retrieval Specification

## Purpose
The third retrieval channel: what changed on a service, read as structured records over a window far wider than the log window, because a cause is an event and the lag between it and its symptoms is unbounded.
## Requirements

### Requirement: Change events are retrievable for a time window
The system SHALL expose a read-only tool that returns the changes made to a
named service within a given time window, as structured records rather than as log
text. The tool SHALL be part of the read-only MCP surface, alongside log and
metric retrieval, so that no agent holds a vendor integration of its own.

#### Scenario: Changes inside the window are returned
- **GIVEN** a change source reporting changes at several times
- **WHEN** change events are requested for a window covering some of them
- **THEN** exactly the changes that occurred within that window are returned

#### Scenario: A window with no changes returns nothing
- **GIVEN** a change source reporting no change within the requested window
- **WHEN** change events are requested
- **THEN** an empty result is returned, and it is not an error

### Requirement: A change event is vendor-neutral
The system SHALL represent every retrieved change in one model that names the
kind of change, when it took effect, and what it referred to - independent of
which system reported it. Nothing above the retrieval boundary SHALL depend on
the reporting system's own response shape.

#### Scenario: A deploy is represented as a change event
- **GIVEN** a change source reporting a completed deploy
- **WHEN** it is retrieved
- **THEN** the result names the change kind as a deploy, carries the time it
  took effect and the revision it deployed, and carries no field belonging to
  the reporting system's wire format

#### Scenario: The kind distinguishes one change from another
- **GIVEN** change events of more than one kind
- **WHEN** they are examined
- **THEN** each carries the kind of change it represents, so that a deploy and
  a configuration change are distinguishable without reading their text

### Requirement: An unreachable change source is an error, not an empty answer
The system SHALL fail loudly when any change source cannot be reached or answers with an
error, and SHALL NOT report "no changes" in that case. Silence and absence are opposite
facts, and reporting one as the other would let an outage become evidence that nothing
changed. This SHALL hold for every source the channel reads, so that adding one cannot
quietly turn a failure into an empty history.

#### Scenario: An unreachable source raises rather than returning nothing
- **GIVEN** a change source that cannot be reached
- **WHEN** change events are requested
- **THEN** the request fails with an error naming the unreachable source, and
  no empty result is produced

#### Scenario: An error response is not mistaken for an empty history
- **GIVEN** a change source answering with an error status
- **WHEN** change events are requested
- **THEN** the request fails, and the failure is distinguishable from a window
  that genuinely contained no changes

#### Scenario: The flag history cannot be read
- **GIVEN** a flag provider that cannot be reached
- **WHEN** the change channel is read
- **THEN** the failure reaches the caller rather than an empty history

### Requirement: The change window is wider than the log window and read on request
The system SHALL offer change events to the Investigator's model as a tool it
calls, `get_changes`, over a window the model may name. Where it names none, the
window SHALL reach back a configured lookback, independent of and wider than the
log window, and end at the end of the onset's minute - at the onset itself where
it is dated to its second. Where the metrics answered and hold no reading of the
incident's own minutes, and the alert says when it fired, it SHALL end at the alert
instead. Where the metrics could not be read it SHALL end with the onset. A window
already read in the investigation SHALL be refused rather than read again. Changes are
sparse, so a wide window is affordable where the same width in logs is not.

#### Scenario: The change lookback is configured independently
- **GIVEN** a configured change lookback
- **WHEN** the model asks for change events naming no window
- **THEN** the window read starts that lookback before the onset and ends at the
  end of the onset's minute, regardless of the log window's current width

#### Scenario: A window already read is not read again
- **GIVEN** an investigation that has read the changes for a window
- **WHEN** the model asks for the changes over that window again
- **THEN** the call is refused, and the change source is not asked

### Requirement: The change channel reads every system that records a change

The system SHALL offer the Investigator one change history per window, assembled from
every system that records a change to what the service does - a deploy history and the
flag provider's audit log. Each change SHALL carry the kind of change it was, so that a
deploy, a flag toggle and a change to who gets a flag remain distinguishable to the model
weighing one against another.

A flag that is on is given to whoever its rules let through, so a rule changed changes what
the service does though nothing was switched. The system SHALL offer such a change as one of
its own kind, and SHALL leave out one that moved nobody: of a flag that was off, of a rule
beside another that serves everybody, or the rule a switch itself added or took away. Where
the provider cannot be asked what a change needs to be judged by, the system SHALL report the
history as unread rather than offer it short.

Where a provider serves its history only to a credential that can also write, the system
SHALL read that history through the write tier rather than granting the read tier such a
credential. The read process SHALL hold no credential that can change state.

#### Scenario: A flag toggle is offered as a change
- **GIVEN** a flag the provider recorded as switched inside the window
- **WHEN** the change channel is read
- **THEN** a change of kind flag-toggle is offered, naming the flag verbatim

#### Scenario: A flag given to more users is offered as a change
- **GIVEN** a flag that was on for a share of users and, inside the window, was given to all
- **WHEN** the change channel is read
- **THEN** a change of kind flag-audience is offered, naming the flag verbatim

#### Scenario: A change to a flag that is off is not offered
- **GIVEN** a flag that was off when who gets it was changed
- **WHEN** the change channel is read
- **THEN** no change is offered for it

#### Scenario: A deploy is still offered when nothing was toggled
- **GIVEN** a deploy inside the window and no recorded flag change
- **WHEN** the change channel is read
- **THEN** the deploy is offered unchanged

#### Scenario: Both histories arrive as one
- **GIVEN** a deploy and a flag toggle recorded at different moments in the window
- **WHEN** the change channel is read
- **THEN** both are offered in the order they occurred

### Requirement: A change is stated in terms the model and the mitigation can both act on

A flag toggle SHALL state which flag changed and in which direction it moved, and SHALL
carry the actor the provider attributed it to when the provider names one. The direction
SHALL be stated in words rather than left implicit, since a flag is put back by moving it
the other way and the two directions are both ordinary. A change to who gets a flag SHALL
state who got it before the change and who gets it since, and SHALL NOT state a direction.

#### Scenario: The direction is stated
- **GIVEN** a flag the provider recorded as switched off
- **WHEN** the change is offered
- **THEN** its summary says the flag was switched off

#### Scenario: Who got the flag and who gets it are stated
- **GIVEN** a flag given to 5% of users and then to everybody
- **WHEN** the change is offered
- **THEN** its summary says that who gets the flag was changed from 5% of users to everybody

#### Scenario: The actor survives
- **GIVEN** a flag change the provider attributes to a named actor
- **WHEN** the change is offered
- **THEN** it carries that actor, so an action Argus took is distinguishable from a human's

### Requirement: The window bounds every source

The system SHALL apply both ends of the requested window to every change source,
including one whose provider accepts only a lower bound. A change recorded after the
window closes SHALL NOT be offered.

#### Scenario: A toggle after the window closes is not offered
- **GIVEN** a flag toggle recorded after the window's end
- **WHEN** the change channel is read
- **THEN** it is not among the changes offered

#### Scenario: The flag history is asked about the window it was given
- **GIVEN** a window starting at a named instant
- **WHEN** the change channel is read
- **THEN** the flag history is asked for changes since that instant

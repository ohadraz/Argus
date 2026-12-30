# mitigation-circumstances Specification

## Purpose
What a mitigation strategy is handed: the candidate it answers, and one value
carrying everything the round established that an action can be worked out
from - built in one place, with a record nobody could read carried as absent.
## Requirements
### Requirement: A strategy is handed the candidate and the round's circumstances
The system SHALL hand every mitigation strategy two things: the candidate it is
asked about, and one value carrying everything the round established that an
action can be worked out from. That value holds:
- the alerting service;
- the recorded flag changes;
- the stale entry keys the evidence named;
- the recorded deployments;
- the recorded placement, with the onset it was recorded against;
- what each deployment the investigation looked into changed, by its revision;
- the minute the incident is dated from, or none where the round had no minute.

A new kind of input SHALL arrive as part of that value, never as a further
parameter.

#### Scenario: Every per-round input reaches the strategy through one value
- **GIVEN** a round with an alerting service, flag changes, stale entry keys,
  deployments, a recorded placement, the changes a deployment made and an onset
- **WHEN** an action is proposed for a candidate
- **THEN** the strategy receives the candidate and a single value holding all
  seven

### Requirement: An unread history is carried as absent and stops only what needs it
The system SHALL build the round's circumstances in one place, whatever could be
read. A flag history or a deploy history that could not be read SHALL be carried
as absent, and never as an empty history, which says that nothing changed. An
alert that mentions no cache SHALL be carried as naming no entries.

A strategy SHALL refuse a candidate for an absent record only where its action is
worked out from that record. A record that was read can show that what the
candidate names is no flag, and an absent flag history SHALL then stop nothing. A
flag toggle SHALL be refused so for the flag history alone. A silent data
corruption that names no flag read as changing SHALL be refused for an absent
deploy history even where a diff that was read holds what it names. The refusal
SHALL say which record could not be read.

#### Scenario: A mode that reads no history is answered though none was read
- **GIVEN** a round whose flag and deploy histories are both unreadable, and a
  candidate naming a resource leak
- **WHEN** an action is proposed for it
- **THEN** it is the restart of the alerting service

#### Scenario: A flag's candidate is refused for the flag history
- **GIVEN** a round whose flag history is unreadable, and a candidate naming a
  feature flag toggle and a flag
- **WHEN** an action is proposed for it
- **THEN** it is refused, because the history of the flags could not be read

#### Scenario: A flag toggle is not stopped by the deploy history
- **GIVEN** a round whose flag history was read and holds no change to the flag a
  feature flag toggle names, and whose deploy history is unreadable
- **WHEN** an action is proposed for it
- **THEN** it is refused as a named change the record does not hold

#### Scenario: A corruption is stopped by the deploy history though a diff names its file
- **GIVEN** a round whose deploy history is unreadable, and a silent data
  corruption naming a file that a diff which was read changed
- **WHEN** an action is proposed for it
- **THEN** it is refused, because the history of the deploys could not be read

#### Scenario: Absent keys are empty and an unread platform history is absent
- **GIVEN** an alert naming no stale entry keys and a platform history that was
  not read
- **WHEN** the circumstances are built
- **THEN** they carry no keys, and a deploy history that was not read

### Requirement: An unread placement is carried as absent
The system SHALL carry a placement that was not read, or could not be read, as
absent in the circumstances, and never as an empty placement. The mitigation that
is worked out from it SHALL then be refused as a placement that could not be read,
apart from one that was read and names no one card.

#### Scenario: The placement could not be read
- **GIVEN** a round whose placement read went unanswered
- **WHEN** the circumstances are built
- **THEN** they carry no placement


# slack-thread-question Specification

## Purpose
TBD - created by archiving change slack-thread-question. Update Purpose after archive.
## Requirements
### Requirement: A question is answered in its thread

The system SHALL answer each message classified as a question, and SHALL post
the answer as a reply in the incident's thread and on its timeline. A question
SHALL be answered whatever the incident's status, including after it has
ended. Answering SHALL NOT change the incident, the walk or any offer.

#### Scenario: A question asked during an incident

- **GIVEN** an incident with a walk under way
- **WHEN** a person asks a question in its thread
- **THEN** an answer is posted as a reply in that thread, and is on the
  incident's timeline

#### Scenario: A question asked after the incident ended

- **GIVEN** a resolved incident
- **WHEN** a person asks a question in its thread
- **THEN** an answer is posted in that thread, and the incident stays resolved

### Requirement: An answer comes from the incident's record

The system SHALL answer a question from the incident's recorded timeline as it
stood when the question was understood - every event recorded before the line
saying the question was understood, or every recorded event where the timeline
holds no such line, said as the timeline says it - and the question. It
SHALL read nothing else to answer, and SHALL say so plainly when the timeline
does not hold the answer rather than give one it does not support. An answer
SHALL NOT promise or describe an action as one Argus will take.

#### Scenario: The record holds the answer

- **GIVEN** an incident whose timeline records that a flag was reverted
- **WHEN** a person asks what Argus did
- **THEN** the answer is given from the timeline

#### Scenario: The record does not hold the answer

- **WHEN** a person asks something the timeline says nothing about
- **THEN** the answer says the record does not hold it

### Requirement: A question that cannot be answered is still acknowledged

The system SHALL ask the model about a question at most twice each time it is
tried where its answer cannot be used, and SHALL NOT ask again in that try where
the model declined to answer or its answer was cut short. A question given no
usable answer after that SHALL be answered with a line saying Argus could not
answer it, with a warning. A question whose answering fails - the model unreachable or the
request rejected, or anything else - SHALL be tried again 30 seconds later, and
SHALL be given up on a day after its first failure, or after five failures that
were neither the model's nor a row a newer Argus wrote; a question given up on
SHALL be answered with the line saying Argus could not answer it, with a
warning. When a question is next due SHALL be written before the model is asked,
and where that write is refused the model SHALL NOT be asked.

#### Scenario: Nothing can be written

- **GIVEN** a question, and a record that refuses every write
- **WHEN** the question is found
- **THEN** no model is asked, however often it is found

#### Scenario: The model gives no usable answer

- **GIVEN** a model whose answer cannot be used, twice
- **WHEN** a question is answered
- **THEN** the thread is told Argus could not answer it, and a warning is
  logged

#### Scenario: The model declines a question

- **GIVEN** a model that declines to answer
- **WHEN** a question is answered
- **THEN** the model is asked once, the thread is told Argus could not answer
  it, and a warning is logged

#### Scenario: The model cannot be reached

- **GIVEN** a model that cannot be reached
- **WHEN** a question is answered
- **THEN** it is tried again 30 seconds after each failure
- **AND** a day after its first failure the thread is told Argus could not
  answer it, and a warning is logged

#### Scenario: The incident holds an event a newer Argus wrote

- **GIVEN** an incident whose account holds an event of a newer release, as it
  can during an upgrade
- **WHEN** a question about it is answered by an older one
- **THEN** it is tried again 30 seconds after each failure, with no model asked
- **AND** it is answered once an intent reader that knows the event finds it


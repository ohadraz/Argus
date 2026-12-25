# investigation-budget Specification

## Purpose
TBD - created by archiving change agentic-investigator. Update Purpose after archive.
## Requirements
### Requirement: The loop bounds the investigation in three independent dimensions

The system SHALL bound every investigation by a configured maximum number of tool calls,
a configured maximum cumulative token spend, and a configured maximum wall-clock
duration. Each SHALL be checked by the loop between turns, and whichever binds first
SHALL end the investigation. The wall-clock bound SHALL also hold inside a turn: each
call to the model SHALL be given the time left, retries included, and SHALL end by it.
No single bound SHALL be relied on to imply the others: a wide window is cheap in calls
and expensive in tokens, and a narrow one is the reverse.

A call weighing a person's lead SHALL NOT be counted among the tool calls, so that how
much people write never brings an answer to the bound, past which its checks are not
made. Its turn's tokens and time SHALL be charged as any other's.

#### Scenario: Weighing leads does not reach the tool-call bound
- **GIVEN** an investigation two tool calls short of its configured maximum, shown more
  leads than that
- **WHEN** a turn weighs every lead and answers
- **THEN** the turn counts as one call, and the answer is checked as any answer before
  the last turn is

#### Scenario: A model that only weighs is still stopped
- **GIVEN** a model that weighs a lead on every turn and never answers
- **WHEN** its tokens or its time reach the configured maximum
- **THEN** the investigation ends

#### Scenario: The tool-call bound ends the investigation
- **GIVEN** a configured maximum of three tool calls
- **WHEN** a turn without an answer brings the calls the model has made to three
  or more
- **THEN** that turn's calls are served and recorded for replay, the model is
  shown none of their results, and the investigation ends

#### Scenario: The token bound ends the investigation
- **GIVEN** an investigation whose cumulative token usage passes the configured maximum
- **WHEN** the loop checks between turns
- **THEN** the investigation ends, even though tool calls and wall-clock remain

#### Scenario: The wall-clock bound ends the investigation
- **GIVEN** an investigation running past its configured maximum duration
- **WHEN** the loop checks between turns
- **THEN** the investigation ends, even though tool calls and tokens remain

#### Scenario: The wall-clock bound ends a call still running
- **GIVEN** a call to the model given the time left
- **WHEN** the time runs out while the call is still running, or an attempt fails and its
  retry could only be waited for past the time left
- **THEN** the call ends - at the deadline, or at once rather than wait past it - and the
  investigation ends as having run out of time, named once, whether or not the budget has
  reached its bound by then

### Requirement: The budget is enforced by the loop and is not the model's to extend

The system SHALL enforce every bound in code, outside the model's reach. No tool SHALL
allow the model to request more budget, and no instruction to the model SHALL be the
mechanism by which a bound holds. A model that ignores every hint SHALL still be stopped
at the bound.

#### Scenario: A model that never answers is still stopped
- **GIVEN** a model that calls a retrieval tool on every turn and never calls
  `final_answer`
- **WHEN** the investigation runs
- **THEN** it ends on the turn that reaches the first bound, and the model is shown
  no result from that turn - a turn asking several calls at once can take the count
  past the configured maximum, and every call it asked is served

### Requirement: Metrics are read before the model's first turn

The system SHALL read the metrics summary itself, before opening the conversation, and
SHALL locate the onset from that read. The model SHALL NOT be able to skip it. The model
names no window for the metrics: its metrics tool reads the same fixed span, and SHALL be
refused as already read once that span has been read in the investigation - by the read
before the conversation where that read was answered, or by the model's own. A call to it
is an ordinary tool call and is counted against the budget like any other.

#### Scenario: Metrics are read even when the model asks for logs first
- **GIVEN** a model whose first turn calls the log tool
- **WHEN** the investigation runs
- **THEN** the metrics summary was already retrieved and an onset located before that
  first turn

#### Scenario: A flat window that reaches the alarm disproves it before the model is asked
- **GIVEN** a metrics summary in which no departure from the baseline persists,
  that reaches the minute the alarm fired in and carries the series the rule
  watches, and an alert reporting a series condition and stating no onset
- **WHEN** the investigation runs
- **THEN** it reports the alarm disproven, and the conversation with the model is
  never opened

#### Scenario: A window that cannot contradict the alarm is anchored on it
- **GIVEN** a metrics summary that dates nothing and either holds no minutes or
  cannot contradict the alarm, and an alert stating no onset but saying when it
  fired
- **WHEN** the investigation runs
- **THEN** it is anchored on the minute the alarm fired in, and the model is asked

#### Scenario: Nothing to work from ends the investigation before the model is asked
- **GIVEN** a metrics summary that dates nothing, and an alert stating no onset
  and not saying when it fired
- **WHEN** the investigation runs
- **THEN** it reports no determined cause, and the conversation with the model is
  never opened

### Requirement: A spent budget reports which bound was reached

The system SHALL report an investigation that ended on a bound as having no determined
cause and no confidence, distinguishable from a confident answer, and SHALL name which
bound ended it. Running out of time and reading everything without finding a cause call
for different human responses and SHALL NOT be reported alike.

#### Scenario: Exhaustion names the bound
- **GIVEN** an investigation that ends because its wall-clock bound was reached
- **WHEN** its result is examined
- **THEN** it carries no cause type and no confidence, and its summary says the time
  bound ended it

#### Scenario: A bound is not a crash
- **GIVEN** an investigation that ends on any bound
- **WHEN** its result is returned
- **THEN** it is an ordinary result the caller can act on, not a raised error

### Requirement: The model is warned before a bound binds

The system SHALL tell the model, in the tool result of the last turn before a bound
would bind, that it has one turn left. The tool-call bound's last turn is known exactly;
the token bound's is judged from the dearest turn so far, so that warning can come a turn
early, and a next turn that reaches no bound is shown its results and the investigation
goes on. This SHALL be a hint only: the loop SHALL cut at the bound regardless of what the
model does with the warning.

#### Scenario: The last turn carries a warning
- **GIVEN** an investigation one tool call short of its configured maximum
- **WHEN** that call's result is returned to the model
- **THEN** the result says this is the final turn available

#### Scenario: Ignoring the warning does not extend the budget
- **GIVEN** a model warned with one tool call left that calls a retrieval tool
  anyway
- **WHEN** the loop receives that call
- **THEN** the call is served, the model is shown none of its result, and the
  investigation ends

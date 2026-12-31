# investigator-react-loop Specification

## Purpose
Covers the `investigating` phase as spec §9's bounded loop: deterministic onset
detection from the metrics summary, the retrieval the model asks for over the
windows it names, and the exit conditions - including the honest "insufficient
evidence" outcome.

## Requirements
### Requirement: The investigating phase runs a bounded iterative loop
The system SHALL run investigation as a bounded multi-turn exchange with the model
rather than a single pass. Each turn SHALL let the model call a retrieval tool or answer,
and the exchange SHALL end when the model produces a typed answer or when a configured
bound is reached, whichever comes first. How many turns an investigation takes SHALL NOT
be fixed in advance: an incident whose cause is evident from one channel SHALL be
answerable without reading the others.

#### Scenario: A confident answer from one channel ends the investigation
- **GIVEN** an incident whose change events plainly account for the departure
- **WHEN** the model reads them and answers
- **THEN** the investigation returns that answer and performs no further retrieval

#### Scenario: The investigation stops at the first bound reached
- **GIVEN** an incident on which the model never produces an answer
- **WHEN** the investigation runs
- **THEN** it ends at the first configured bound reached and makes no further tool calls

### Requirement: The metrics summary is read before the loop
The system SHALL read the metrics summary before the conversation with the model is
opened, anchored on the alert over the read tier's configured metrics span
(`metrics_window_minutes`), and SHALL locate the onset from it. Where the window stops
short of the minute the alarm fired in and would otherwise disprove the alarm - no onset
was handed down from an earlier round, the window holds minutes and measures no onset,
the alert states none and does not report a finding of its own, and the rule's series was
read wherever the alert names a rule - the system SHALL read it again at the configured
interval until it reaches that minute, the configured wait runs out, or a read fails or
comes back empty, which ends the wait with the window read before it, since only a window
reaching that minute can call the alarm false. Where the window measures no onset, an
onset the alert states SHALL be used.

A window that holds minutes, reaches the alarm's minute, carries whatever series the
rule that paged watches, and measures no onset - no departure in it persisted, a lone
departed minute being none - for an alert reporting a series condition and stating no
onset, SHALL end the investigation without opening the conversation, and the
investigation SHALL report that the alarm was disproven rather than that no cause was
determined. Where nothing dates the incident and the window cannot contradict the alarm -
the alert reports a finding of its own, the rule's own series was not read, the window
stops before the alarm's minute, or the window is empty or could not be read - the
investigation SHALL go on anchored on the minute the alarm fired in, which is where to
look from rather than an onset. Only where the alert does not say when it fired either
SHALL it end there with no determined cause. The model SHALL NOT name a window
for the metrics: its metrics tool reads the same fixed span, and SHALL be refused
as already read once that span has been read in the investigation - by the read
before the conversation where that read was answered, or by the model's own.

#### Scenario: No anomalous bucket means no onset and no model call
- **GIVEN** a metrics summary reaching the alarm's minute in which no bucket is
  anomalous, for an alert reporting a series condition
- **WHEN** the Investigator investigates
- **THEN** it does not report a determined cause, does not fabricate an onset,
  and does not ask the model

#### Scenario: A flat window short of the alarm's minute is read again
- **GIVEN** a metrics summary in which no bucket is anomalous and whose last minute
  comes before the minute the alarm fired in
- **WHEN** the Investigator investigates
- **THEN** it reads the metrics again until the window reaches that minute, the
  configured wait runs out, or a read fails or comes back empty, before deciding
  whether the alarm was disproven

#### Scenario: A read of the metrics that failed is asked again
- **GIVEN** a metrics source that does not answer the first read
- **WHEN** the Investigator investigates
- **THEN** it reads the metrics again at the same interval and within the same wait,
  which one that failed and one short of the alarm's minute share, and which ends by
  the clock however long each read takes; an answer with no minutes in it is an answer

#### Scenario: Metrics that never answer are said once
- **GIVEN** a metrics source that answers no read before the configured wait runs out
- **WHEN** the Investigator investigates
- **THEN** the incident's account says once that the metrics went unanswered, in the
  words of the last failure, and the investigation goes on from the minute it has

#### Scenario: A later round dates an incident whose metrics had gone unread
- **GIVEN** a round that worked from the alarm's own minute because no read of the
  metrics was answered
- **WHEN** a later round's read is answered, and shows a departure no later than that
  minute
- **THEN** the incident is dated from the departure, and the account says when it began;
  a departure after the alarm's minute may be what Argus's own action left behind, and
  does not date it
- **AND** a minute the metrics measured, one the alert stated, and the alarm's own where
  the metrics answered and dated nothing each stand for the whole incident

#### Scenario: No anomalous bucket under a series alarm reports a disproof
- **GIVEN** a metrics summary in which no bucket is anomalous, for an alert reporting a
  series condition and stating no onset
- **WHEN** the Investigator investigates
- **THEN** it reports that the alarm was disproven, which is a different finding from
  having read every channel and been unable to name a cause

#### Scenario: No anomalous bucket under a finding-carrying alarm still asks the model
- **GIVEN** a metrics summary in which no bucket is anomalous, for an alert reporting a
  finding of its own and stating no onset
- **WHEN** the Investigator investigates
- **THEN** the conversation is opened and the investigation proceeds with no onset,
  anchored on the minute the alarm fired in

### Requirement: A minute is anomalous relative to the window's own baseline
The system SHALL classify a metric bucket by comparing it against the calm
stretch of the same window, not against an absolute configured value. A bucket
SHALL be anomalous when its `error_rate`, its `p50_ms`, its `p95_ms`, its
`p99_ms`, its `memory_used_bytes` or - where the window carries it - the paging
rule's own series sits further from that baseline than the configured number
of the baseline's own deviations. The baseline's spread SHALL be measured
against the calm stretch's own worst minutes rather than its average deviation,
which reads as zero whenever a metric takes few distinct values - a sampled
error rate is quantised into steps, so most quiet minutes report the identical
figure however much the rate moves, and a spread derived from their average
collapses the threshold onto the baseline.

The calm stretch SHALL be identified two ways, and a bucket SHALL be anomalous
under either. Ordered by value, the window's lowest half is the calm stretch -
which is what keeps an older, already-resolved departure in the same window from
being mistaken for the current one. Ordered by time, the window's earliest
minutes are the calm stretch - which is what makes a gradual climb detectable at
all, since a value-ordered calm half of a ramp is the early ramp, and a spread
derived from it is the slope rather than the noise.

The classification SHALL be made in code rather than by asking the model, and
the same buckets SHALL yield the same classification on every run.

#### Scenario: A minute that leaves the baseline is anomalous
- **GIVEN** a window whose buckets sit at a steady error rate before rising
- **WHEN** the buckets are classified
- **THEN** the earliest bucket that departs from the steady rate is anomalous,
  and the steady ones before it are not

#### Scenario: A quiet stretch whose minutes read alike still has a spread
- **GIVEN** a window whose calm minutes report only a couple of distinct values,
  most of them identical, and which later carries a real departure
- **WHEN** the buckets are classified
- **THEN** the calm minutes are not anomalous, and the departure is

#### Scenario: A gradual climb departs from the window's earliest minutes
- **GIVEN** a window whose first third is steady and whose remaining minutes
  climb continuously, no one of them far above the minute before it
- **WHEN** the buckets are classified
- **THEN** the minutes from the start of the climb onwards are anomalous

#### Scenario: Climbing memory alone marks a bucket anomalous
- **GIVEN** a window whose `memory_used_bytes` departs from its baseline while
  its `error_rate` and `p95_ms` stay steady
- **WHEN** the buckets are classified
- **THEN** the departing bucket is anomalous

### Requirement: An onset is a departure that persisted
The system SHALL take as the onset the first minute of the latest run of
consecutive anomalous minutes lasting at least the configured number of
minutes, rather than any single anomalous minute. An incident is a state the
service remains in, so it is still present the minute after it began, where a
measurement that departs alone has already recovered by then - and anchoring
retrieval on one of those aims every window at a minute in which nothing
happened. A run still in progress when the window ends SHALL count as an onset
however short it is, since an incident that began a minute ago has not failed
to persist.

The latest run rather than the first, because a departure the service recovered
from is an incident that is over. The system SHALL reach that run back across
every earlier pause shorter than the clear stretch a recovery would have to
show, joining only runs that themselves persisted: a pause the service keeps
taking is no recovery, and a service broken two minutes in three entered its
state where the flapping began.

Where the two calm stretches disagree about when the run began, the system SHALL
report the earlier of the two onsets. A ramp is dated from where the climb
started, not from the minute the value happened to become extreme, because every
window derived from the onset - the logs read, the changes considered, the money
counted - is otherwise aimed after the fault began.

#### Scenario: A lone departed minute is not an onset
- **GIVEN** a window in which one minute departs from the baseline and the
  minutes around it do not
- **WHEN** the onset is located
- **THEN** no onset is reported

#### Scenario: A departure still going at the window's end is an onset
- **GIVEN** a window whose final minute departs from the baseline, with no later
  minute yet recorded
- **WHEN** the onset is located
- **THEN** that minute is reported as the onset

#### Scenario: The same shape is anomalous at any scale
- **GIVEN** two windows with the same shape of departure, one around a low
  steady error rate and one around a high steady error rate
- **WHEN** the buckets of each are classified
- **THEN** the departing bucket is anomalous in both

#### Scenario: Elevated latency alone marks a bucket anomalous
- **GIVEN** a window whose `p95_ms` departs from its baseline while its
  `error_rate` stays steady
- **WHEN** the buckets are classified
- **THEN** the departing bucket is anomalous

#### Scenario: A window with no calm stretch has no visible baseline
- **GIVEN** a window whose earliest bucket is already elevated
- **WHEN** the buckets are classified
- **THEN** the earliest bucket is anomalous, indicating the incident began
  before the window and the onset found in it is only a lower bound

#### Scenario: A ramp is dated at its start rather than near its peak
- **GIVEN** a window that is steady for its first third and then climbs
  continuously to several times the steady value
- **WHEN** the onset is located
- **THEN** the onset is at the start of the climb, not in the last part of the
  window

#### Scenario: A window filled entirely by a climb has no visible start
- **GIVEN** a window in which every minute is higher than the one before it,
  from the first to the last
- **WHEN** the buckets are classified
- **THEN** the earliest bucket is anomalous, so the onset is a lower bound and
  the opening message says so

### Requirement: A confident answer from a window with no visible start is not trusted on sight
The system SHALL state to the model, as a fact in the opening message, that the onset it
is given is only a lower bound whenever the earliest bucket in the metrics window is
anomalous - because the incident began before anything retrievable and a confident answer
from that evidence is least trustworthy and least detectable. This determination SHALL be
made from the metrics summary in code, never from the model's own account of its
certainty. The system SHALL NOT withhold the model's answer on this ground, since the
model names its own windows and is told why it might need to reach further back.

#### Scenario: A lower-bound onset is stated as such
- **GIVEN** a metrics window whose earliest bucket is anomalous
- **WHEN** the conversation is opened
- **THEN** the opening message says the onset is a lower bound and that the incident
  began before the retrievable window

#### Scenario: A visible start is not qualified
- **GIVEN** a metrics window with a calm stretch before its onset
- **WHEN** the conversation is opened
- **THEN** the opening message states the onset without that qualification

### Requirement: Exhaustion reports insufficient evidence rather than a guess
The system SHALL exit investigation with no determined cause and no confidence when a
configured bound is reached without the model having answered, when the window disproves
the alarm, or when nothing gives a minute to look from - the window measures no onset,
the alert states none, and the alert does not say when it fired. It SHALL NOT return a
hypothesis manufactured to fill the field, and the outcome SHALL be distinguishable from
a confident answer. The reported
reason SHALL say which ending it was: the configured bounds that ran out, each named; the
model's turn cut short before it finished; the model declining to answer; the model's
answer coming back in a form that could not be used; the investigation stopped because
the incident is no longer wanted; no departure from the baseline lasting long enough to
be an onset, or no metrics retrieved; or metrics that could not be read. That an onset
is only a lower bound SHALL be said in the opening message, not as a reason.

#### Scenario: A spent budget escalates
- **GIVEN** an incident where a configured bound is reached with no answer from the model
- **WHEN** the loop finishes
- **THEN** it reports no determined cause and no confidence, says which bound ended it,
  and the incident routes to `escalated`

#### Scenario: A turn cut short is told apart from a spent budget
- **GIVEN** a model whose turn is cut short before it finishes
- **WHEN** the loop finishes
- **THEN** it reports no determined cause and says the turn was cut short, rather than
  that a bound was reached

#### Scenario: A turn that ended in no known way is not read as an answer
- **GIVEN** a model whose turn ends for a reason Argus has no name for
- **WHEN** the loop finishes
- **THEN** it reports no determined cause and says the answer could not be used, and
  nothing that came with the turn is acted on

### Requirement: The loop retrieves change events as a third input
The system SHALL offer change-event retrieval to the model as one of its tools, over a
window the model names, so that a change preceding the onset is reachable. The system
SHALL NOT retrieve change events on the model's behalf before it is asked, and SHALL NOT
require that they be read: an incident answerable from logs alone SHALL be answerable
without paying for them.

The default change window offered to the model SHALL end at the end of the onset's
minute - at the onset itself where it is dated to its second - and reach back from the
onset by the configured lookback. A change made after the incident began did not begin
it, and offering it as a candidate invites attribution by mere proximity; a change a few
seconds into the onset's minute is what broke that minute. Where the metrics answered and
hold no reading of the incident's own minutes, and the alert says when it fired, the
default window SHALL end at the alert instead, since an onset dated off readings that stop
only bounds the incident from below and the change that stopped them lies after it. Where
the metrics could not be read it SHALL end with the onset, since nothing is known to have
stopped.

#### Scenario: The default change window ends with the onset's minute
- **GIVEN** a model that calls the change-events tool without naming a window
- **WHEN** the call is dispatched
- **THEN** the window requested ends at the end of the onset's minute and starts the
  configured change lookback before the onset

#### Scenario: Metrics that could not be read leave the window at the onset
- **GIVEN** an alert that states an onset, and metrics that could not be read
- **WHEN** the model calls the change-events tool without naming a window
- **THEN** the window requested ends with the onset and not at the alert

#### Scenario: Change events reach the model as a tool result
- **GIVEN** a change source reporting a change before the incident's onset
- **WHEN** the model calls the change-events tool
- **THEN** that change event is in the result it receives

#### Scenario: A cause older than any log window is still reachable
- **GIVEN** a change that occurred further before the onset than the maximum log span
- **WHEN** the model calls the change-events tool over the change lookback
- **THEN** that change is in the result it receives

### Requirement: A failed change retrieval is reported rather than read as empty
The system SHALL return a change-source failure to the model as a failed tool result
saying the window could not be read and that this is not the same as nothing having
changed, and the investigation SHALL go on. It SHALL NOT present the change evidence as
though it had been seen and found empty. This SHALL apply when the model calls the tool
and it fails; it SHALL NOT apply when the model chose not to call it at all.

#### Scenario: An unreachable change source does not read as an empty one
- **GIVEN** a change source that cannot be reached
- **WHEN** the model calls the change-events tool
- **THEN** it receives a failed result saying the changes could not be read and that
  this is not that nothing changed, and the investigation continues

#### Scenario: Not asking for changes is not a failure
- **GIVEN** an investigation the model answered from logs and metrics alone
- **WHEN** the investigation finishes
- **THEN** it returns that answer, and the unread change channel is not an error

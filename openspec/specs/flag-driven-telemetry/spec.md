# flag-driven-telemetry Specification

## Purpose
TBD - created by archiving change reactive-target-service. Update Purpose after archive.
## Requirements
### Requirement: An account-page code path fails while the flag is on
The Target Service SHALL contain an account-page code path - the monthly-spend
feature, average spend per item this month - guarded by a live evaluation of the
`monthly-spend-feature` flag, whose flag-on branch contains a real defect that
raises at runtime for the requests routed to it whose account bought nothing
this month. The defect SHALL be a genuine programming error in ordinary-looking
code, not a deliberate raise, so that a correct patch is a change to the logic
rather than the removal of a marker. The flag SHALL be rolled out as a canary,
to 40% of account pages.

#### Scenario: The flag-on branch raises
- **GIVEN** the flag evaluates true
- **WHEN** an account page whose account bought nothing this month is served
  through the flag-on branch
- **THEN** the branch raises, and the page reports that failure rather than a
  figure

#### Scenario: The flag-off branch succeeds
- **GIVEN** the flag evaluates false
- **WHEN** an account page is served
- **THEN** it returns a result and raises nothing

#### Scenario: Only part of the traffic takes the new branch
- **GIVEN** the flag evaluates true
- **WHEN** a minute's worth of account pages is served
- **THEN** a fixed minority of them are routed to the flag-on branch and the
  remainder succeed, so the service reads as degraded rather than as wholly down

### Requirement: Metrics and logs are computed from live flag state at request time
The Target Service SHALL derive `GET /scenario/metrics` and `GET /logs` from the current
flag state and the record of when that state changed, computed when the request
arrives, by exercising the real account-page code path. No background task, timer,
or self-directed request traffic SHALL be required for the derived content to
stay current.

#### Scenario: Minutes during which the flag was on read as degraded
- **GIVEN** the flag has been on for several minutes
- **WHEN** `GET /scenario/metrics` is requested
- **THEN** the buckets covering those minutes carry an elevated error rate

#### Scenario: Minutes after the flag went off read as healthy
- **GIVEN** the flag was on and has since been turned off
- **WHEN** `GET /scenario/metrics` is requested after a further minute has elapsed
- **THEN** the bucket covering that minute carries an error rate at the
  service's healthy baseline

#### Scenario: Recovery needs no re-seeding
- **GIVEN** an incident is in progress
- **WHEN** the flag is turned off and nothing else is done
- **THEN** subsequent reads show recovery, with no call to scenario control and
  no restart

#### Scenario: The failure's own words reach the log
- **GIVEN** the flag is on
- **WHEN** `GET /logs` is requested for a minute in which the flag was on
- **THEN** the returned lines include the error the account-page path actually
  raised

#### Scenario: Log volume stays bounded
- **GIVEN** the flag has been on across many minutes
- **WHEN** `GET /logs` is requested
- **THEN** the number of lines returned per minute is bounded, rather than one
  line per failed request

### Requirement: The logs record the flag value each minute was served under
The Target Service SHALL emit, for every minute it reports, a line naming the
flag and the value it evaluated to over that minute's traffic. This is an
observation, not a conclusion: a service routing on a flag records the value it
routed on, exactly as it records the errors that followed. It SHALL NOT state
that the flag was toggled, or that the flag explains anything - the inference
belongs to whoever reads the value change alongside the error rate that changed
with it.

#### Scenario: A minute the flag was off says so
- **GIVEN** the flag was off for a whole minute
- **WHEN** `GET /logs` is requested for that minute
- **THEN** the returned lines include one naming the flag as evaluating off

#### Scenario: A minute the flag was on says so
- **GIVEN** the flag was on for a whole minute
- **WHEN** `GET /logs` is requested for that minute
- **THEN** the returned lines include one naming the flag as evaluating on

#### Scenario: A minute the flag changed within reports both values
- **GIVEN** the flag was turned on or off partway through a minute
- **WHEN** `GET /logs` is requested for that minute
- **THEN** the line for that minute reports both values, and how much of the
  minute's traffic each was served under

### Requirement: The error rate rises while latency stays flat
The Target Service SHALL keep the flag-caused failure mode distinguishable from
a deployment-caused one and from a resource-caused one: while the flag is on,
the error rate SHALL depart from baseline, and the latency percentiles and the
resource fields SHALL NOT. Three failure modes that moved the same metrics
would be three scenarios a reader can only tell apart by being told which is
staged.

#### Scenario: The three failure modes stay distinguishable
- **GIVEN** the flag has been on for several minutes
- **WHEN** `GET /scenario/metrics` is requested
- **THEN** the affected buckets show an elevated error rate, with latency
  percentiles and memory within their normal ranges

### Requirement: Every generated bucket reports resource usage
The Target Service SHALL report `memory_used_bytes`, `memory_limit_bytes` and
`process_start_time_seconds` on every metric bucket it generates, whatever
scenario is staged. A field that appears only during the scenario that needs it
would be a field a reader learns to treat as a signal by its presence rather
than by its value, and a baseline nobody can see is not a baseline. With no
scenario staged, `GET /scenario/metrics` and `GET /logs` SHALL return empty
lists: there is no bucket to report on.

#### Scenario: A calm minute reports steady resource usage
- **GIVEN** a scenario is staged, and a minute in which its failure is not
  showing
- **WHEN** `GET /scenario/metrics` is requested
- **THEN** that minute's bucket reports memory near a steady baseline, well
  under its limit, and the start time of the process serving it

#### Scenario: Nothing staged reports nothing
- **GIVEN** no scenario is staged
- **WHEN** `GET /scenario/metrics` or `GET /logs` is requested
- **THEN** an empty list is returned

#### Scenario: The flag scenario's resource usage stays flat
- **GIVEN** the flag has been on for several minutes
- **WHEN** `GET /scenario/metrics` is requested
- **THEN** the affected buckets show an elevated error rate and memory within
  its normal range

### Requirement: The most recent bucket covers the minute in progress
The Target Service SHALL include the minute currently in progress as the newest
metric bucket, aggregated over the seconds elapsed within it so far, so that a
change in flag state is reflected in the reported error rate before the minute
completes.

#### Scenario: The in-progress bucket reflects a mid-minute revert
- **GIVEN** the flag was on and is turned off part-way through the current
  minute
- **WHEN** `GET /scenario/metrics` is requested repeatedly during the remainder of that
  minute
- **THEN** the newest bucket's error rate falls with each read

#### Scenario: The in-progress bucket is present from the first second
- **GIVEN** the current minute has only just begun
- **WHEN** `GET /scenario/metrics` is requested
- **THEN** a bucket for the minute in progress is returned

### Requirement: Completed minutes read the same every time
The Target Service SHALL return identical values for any minute that has already
completed, however many times it is read, so that two reads of the same past
minute can be compared. Only the minute in progress SHALL change between reads.

#### Scenario: A past minute is stable across reads
- **GIVEN** `GET /scenario/metrics` has been requested
- **WHEN** it is requested again later without any flag change
- **THEN** every bucket for a minute that had already completed carries the same
  values as before

### Requirement: Logs and metrics agree with each other
The Target Service SHALL derive the log lines and the metric buckets for a given
minute from the same generated outcomes, so the two channels cannot disagree
about what happened in that minute.

#### Scenario: A degraded minute appears in both channels
- **GIVEN** a minute during which the flag was on
- **WHEN** both `GET /logs` and `GET /scenario/metrics` are requested
- **THEN** that minute carries an elevated error rate in the metrics and failure
  lines in the log, under the same minute identifier

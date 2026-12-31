# two-phase-retrieval Specification

## Purpose
Windowed, aggregated-then-scoped retrieval of metrics and logs: a cheap
per-minute metrics summary locates the anomalous stretch of an incident, and
raw log retrieval is then scoped to those minutes rather than dumping the
full log (spec §16).
## Requirements
### Requirement: argus-read-mcp exposes get_metrics_summary
The system SHALL provide a
`get_metrics_summary(alert_time, window_start, window_end, rule)` tool on
`argus-read-mcp` returning the window it served and per-minute pre-aggregated
buckets - each
carrying its bucket id, error rate, p50, p95 and p99 latency, request volume,
memory and CPU use with their limits, the process's start time and the cache
hit ratio - for the Target Service, read through the configured metrics source
and asked of it for the resolved window rather than fetched whole and filtered.
`rule` is the uid of the rule that paged, where the alert named one: its series
is read beside the fixed ones, so each bucket also carries the rule's reading
for that minute where the series has a sample for it, and a rule whose series
cannot be followed adds nothing.

#### Scenario: A call with no window returns the configured span up to now
- **GIVEN** a scenario is active on the Target Service
- **WHEN** `get_metrics_summary` is called with no window
- **THEN** it returns the buckets of the last `metrics_window_minutes` up to
  now

#### Scenario: Buckets outside the window are excluded
- **GIVEN** a scenario is active whose buckets span several minutes
- **WHEN** `get_metrics_summary` is called with a window covering only some of
  those minutes
- **THEN** only the buckets whose minute falls inside the window are returned

#### Scenario: No active scenario yields no buckets
- **GIVEN** the Target Service has no active scenario
- **WHEN** `get_metrics_summary` is called
- **THEN** it returns no bucket, and the window it read

#### Scenario: An unreadable metrics source is not an empty summary
- **GIVEN** the metrics source cannot be read
- **WHEN** `get_metrics_summary` is called
- **THEN** the call fails, rather than returning no bucket

### Requirement: The metrics summary identifies anomalous minutes
The system SHALL return bucket values that distinguish anomalous minutes from
baseline ones for each pre-seeded scenario, so a caller can select which
buckets to drill into. Every bucket SHALL carry the resource fields alongside
the rate and latency ones, so that a fault whose first signal is resource use
is visible in the same summary as one whose first signal is errors.

#### Scenario: The feature-flag-toggle scenario shows an error-rate spike
- **GIVEN** the `feature-flag-toggle` scenario is active
- **WHEN** `get_metrics_summary` is called
- **THEN** the buckets after the flag is toggled report a materially higher
  error rate than those before it

#### Scenario: The bad-deployment scenario shows a latency spike
- **GIVEN** the `bad-deployment` scenario is active
- **WHEN** `get_metrics_summary` is called
- **THEN** the buckets after the deploy report a materially higher p95 latency
  than those before it

#### Scenario: The resource-leak scenario shows a climb rather than a step
- **GIVEN** the `resource-leak` scenario is active
- **WHEN** `get_metrics_summary` is called
- **THEN** the buckets before the leak begins report `memory_used_bytes` at the
  baseline, wobbling within 12 MiB of it; from the leak's start until the heap
  reaches its limit each bucket reports higher `memory_used_bytes` than the one
  before it, and no single bucket is far above its predecessor; and once the
  limit is reached the buckets stay within that wobble below it, never above

#### Scenario: Every bucket carries resource usage whatever the scenario
- **GIVEN** any active scenario
- **WHEN** `get_metrics_summary` is called
- **THEN** every bucket carries `memory_used_bytes` and
  `process_start_time_seconds` alongside its rate and latency fields

### Requirement: Each phase derives its own window from the alert time
The system SHALL derive each phase's window from a supplied alert time `T0`,
using bounds configured separately per phase, so that a caller need only say
which incident it is asking about.

The log window SHALL be `[T0 - initial_lookback, min(now, T0 +
initial_lookahead)]`, both bounds configurable, so a live incident's newly
elapsed minutes come into range without the caller asking for them. The metrics
window SHALL be `[T0 - span, min(now, T0 + span)]` for one fixed configurable
span, wider than the log window and never narrowed: the summary is what
locates the incident's onset, so a narrow metrics window can hide the very
thing the caller is looking for, and per-minute aggregates are cheap enough
that there is no reason to narrow it.

For an alert dated so far ahead of the server's clock that its window would end
before it starts, the window SHALL be empty, at its start, and the server SHALL
log a warning. The read answers with nothing in it and is not refused, and the
answer carries no remark on it.

#### Scenario: An alert dated ahead of the clock is read over an empty window
- **GIVEN** an alert time later than now by more than the phase's lookback
- **WHEN** either tool is called with it and no explicit window
- **THEN** the call succeeds with nothing in it, and a warning is logged

#### Scenario: The log window is derived from the alert time and configured bounds
- **GIVEN** the configured log lookback and lookahead
- **WHEN** `get_log_lines` is called with an alert time and no explicit window
- **THEN** only entries falling between the lookback before that alert time
  and the lookahead after it are returned

#### Scenario: The metrics window reaches further back than the log window
- **GIVEN** a bucket older than the configured log lookback but inside the
  configured metrics span
- **WHEN** `get_metrics_summary` is called with that alert time
- **THEN** that bucket is returned, even though a log entry of the same minute
  would fall outside `get_log_lines`' derived window

#### Scenario: Changing the configured bounds changes the derived window
- **GIVEN** a log lookback configured wider than a previously configured one
- **WHEN** the same call is made with the same alert time
- **THEN** the returned entries extend correspondingly further before the
  alert time

### Requirement: An explicit window overrides the derived one, clamped to a maximum span
The system SHALL let a caller supply an explicit `window_start`/`window_end`
in place of the derived window, and SHALL clamp any such window to that
phase's configured maximum span rather than raising, so that widening a window
cannot degenerate into retrieving the full log. `get_log_lines` SHALL keep the
window's end and `get_metrics_summary` its start, and each SHALL answer with the
window it served.

The maximum is the read tier's to know. A caller that wants the metrics of a window
of any width SHALL ask for what is left of it, again from where each answer's window
ends, until none is left; and an answer that serves none of what was asked for SHALL
be taken for a read that failed.

#### Scenario: A metrics window wider than the maximum is cut, and the answer says where
- **GIVEN** an explicit window wider than the configured metrics span
- **WHEN** `get_metrics_summary` is called with it
- **THEN** the window in the answer starts where the one asked for does and is as wide
  as the span

#### Scenario: A postmortem reads an incident of any length whole
- **GIVEN** an incident longer than the configured metrics span
- **WHEN** its postmortem reads the metrics
- **THEN** every minute of it is read once, whatever the span is

#### Scenario: An explicit window takes precedence over the alert time
- **GIVEN** an alert time and an explicit window that differ
- **WHEN** `get_log_lines` is called with both
- **THEN** the entries returned are those inside the explicit window

#### Scenario: An over-span window is served its end
- **GIVEN** an explicit window whose span exceeds the configured maximum
- **WHEN** `get_log_lines` is called
- **THEN** it returns the entries of the window's end, as much of it as the
  maximum allows, and the answer names that window as the one served

### Requirement: Log retrieval is windowed, by time only
The system SHALL apply time windowing inside `argus-read-mcp` when returning
log lines, rather than returning the Target Service's full log. Log retrieval
SHALL NOT be scoped to a set of named minutes: a cause is a point-in-time
event whose effect on the metrics appears only afterwards, so the minutes a
metrics summary flags as anomalous hold symptoms, and filtering to them would
structurally exclude the line that explains the incident.

What a window, and a text the read is narrowed to, select SHALL be a whole log
entry: the line carrying its timestamp and every line without one that follows
it. Each entry SHALL be answered with its time, apart from its text. A line with
no timestamp and no entry above it SHALL be left out of a windowed read, and the
read SHALL say how many were in its remarks, apart from the entries.

#### Scenario: Lines outside the window are excluded
- **GIVEN** a scenario is active whose log entries span several minutes
- **WHEN** `get_log_lines` is called with a window covering only some of those
  minutes
- **THEN** only the entries timestamped inside the window are returned

#### Scenario: A window anchored on onset reaches the cause
- **GIVEN** a scenario whose causal log entry precedes its first anomalous
  metric bucket
- **WHEN** `get_log_lines` is called with a window starting before that onset
- **THEN** the causal entry is returned, not only the entries in the anomalous
  minutes

#### Scenario: A traceback is returned with the line that announced it
- **GIVEN** an error logged inside the window, whose traceback runs over lines
  with no timestamp of their own
- **WHEN** `get_log_lines` is called, whole or narrowed to a text only the
  traceback holds
- **THEN** the error is returned as one entry, with every line of it

#### Scenario: Lines nothing dates are counted
- **GIVEN** a log that begins with lines carrying no timestamp
- **WHEN** `get_log_lines` is called with a window
- **THEN** they are not returned, and the read says how many were left out

#### Scenario: Omitting every time argument preserves unwindowed retrieval
- **GIVEN** a scenario is active
- **WHEN** `get_log_lines` is called with no alert time and no window
- **THEN** it returns the scenario's entries as before

### Requirement: The typed read client exposes both retrieval phases
The system SHALL expose `get_metrics_summary` and the extended
`get_log_lines` as typed methods of `read_mcp_client`'s `ReadTier`, callable
without constructing raw MCP tool arguments. `get_log_lines` SHALL take a window,
and `get_metrics_summary` a window or the alert's time: a window as one value
(`Window`) and a time as a moment, neither as text.

#### Scenario: Both phases are callable through the typed client
- **GIVEN** the `argus-read-mcp` server is running with an active scenario
- **WHEN** `ReadTier.get_metrics_summary(service=..., alert_time=...)` is
  called, and then `ReadTier.get_log_lines(service=..., window=...)` with a
  window anchored on the onset taken from its result
- **THEN** both calls succeed and the log lines returned fall within that
  window


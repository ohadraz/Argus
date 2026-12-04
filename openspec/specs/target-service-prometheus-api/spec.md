# target-service-prometheus-api Specification

## Purpose
The Target Service's stand-in for Prometheus: the range-query API Argus reads
its metrics through, answered from the shop's own minutes value for value, and
the text exposition a real Prometheus would scrape - so the adapter that reads
a real Prometheus is the one the stack exercises.
## Requirements
### Requirement: The Target Service stands in for Prometheus's range-query API
The Target Service SHALL serve `GET /prometheus/api/v1/query_range`, taking
`query`, `start` and `end` as Prometheus does and `step` at 60 seconds alone -
read in seconds or as a duration such as `1m`, and truncated to whole seconds
before it is checked, so that `60.5` or `1.01m` is served as 60 - answering any
other step, or an `end` before `start`, as `bad_data`, and answering in
Prometheus's envelope (`status`, `data.resultType` of `matrix`, `data.result`)
from the same minutes `GET /scenario/metrics` reports, value for value. It
SHALL answer the fixed set of queries Argus's adapter sends and every query a
rule definition names, and nothing more.

#### Scenario: A known query is answered as a matrix
- **GIVEN** a scenario is active
- **WHEN** `GET /prometheus/api/v1/query_range` is requested with one of
  Argus's queries and a window over minutes the scenario covers
- **THEN** it answers `"status": "success"` with a `matrix` whose samples are
  that field's values for those minutes, as `[unix_seconds, "value"]` pairs

#### Scenario: Values are those of the per-minute rows
- **GIVEN** a scenario is active
- **WHEN** each of Argus's queries is requested over the same window as
  `GET /scenario/metrics`
- **THEN** every sample equals the corresponding field of the corresponding
  row

#### Scenario: A rule's query is answered
- **GIVEN** a scenario is active
- **WHEN** a query a rule definition names is requested
- **THEN** it answers with the series the rule is evaluated over

#### Scenario: An unpublished minute has no sample
- **GIVEN** a scenario whose minute is unpublished, as in the blind-spot
  scenario
- **WHEN** a query covering that minute is requested
- **THEN** no series carries a sample for that minute

#### Scenario: An unknown query is Prometheus's bad_data
- **GIVEN** any state
- **WHEN** a query that is neither one of Argus's nor one a rule definition names
  is requested
- **THEN** it answers 400 with `"status": "error"` and `"errorType":
  "bad_data"`

#### Scenario: A step other than 60 seconds is Prometheus's bad_data
- **GIVEN** any state
- **WHEN** one of Argus's queries is requested with a `step` that is not 60
  seconds once truncated to whole seconds
- **THEN** it answers 400 with `"status": "error"` and `"errorType":
  "bad_data"`

#### Scenario: No active scenario is an empty matrix
- **GIVEN** no scenario is active
- **WHEN** any of Argus's queries is requested
- **THEN** it answers `"status": "success"` with an empty `result`

### Requirement: The stand-in's reporting lag is configurable
The stand-in SHALL take a reporting lag in minutes, 0 or 1. At 0 it SHALL
serve the unfinished minute, at the step that minute ends on; at 1 it SHALL
serve only minutes that have ended, as a source that reports a minute once it
is over.

#### Scenario: At lag 0 the unfinished minute is served
- **GIVEN** the reporting lag is 0 and a scenario is active
- **WHEN** a query is requested whose `end` is the end of the current minute
- **THEN** the result carries a sample for the current, unfinished minute

#### Scenario: At lag 1 the unfinished minute is withheld
- **GIVEN** the reporting lag is 1 and a scenario is active
- **WHEN** a query is requested whose `end` is the end of the current minute
- **THEN** the result carries no sample for the current, unfinished minute

### Requirement: The Target Service exposes its metrics in Prometheus text format
The Target Service SHALL serve `GET /metrics` as Prometheus text exposition
format (`Content-Type: text/plain; version=0.0.4`), carrying `# HELP` and
`# TYPE` lines and the current values of the series Argus's queries name. The
memory limit, the CPU resource limit, `cache_hit_ratio`,
`categoriser_confident_ratio` and `fraud_held_for_review_ratio` SHALL be written
only where the newest minute carries that field, so a deployment with no cache
SHALL carry no `cache_hit_ratio`.

#### Scenario: The scrape endpoint is text exposition
- **GIVEN** a scenario is active
- **WHEN** `GET /metrics` is requested
- **THEN** it answers `text/plain; version=0.0.4` with a `# TYPE` line for
  every series Argus's queries name that the newest minute carries

#### Scenario: A series the newest minute does not carry is left out
- **GIVEN** a scenario whose deployment configured no cache
- **WHEN** `GET /metrics` is requested
- **THEN** it carries no `cache_hit_ratio` line


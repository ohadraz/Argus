# metrics-source Specification

## Purpose
How Argus reads a service's per-minute metrics: through a port in its own
vocabulary, with the monitoring vendor - Prometheus, read over its range-query
API - confined to one adapter aimed by a base-URL setting, so that "nobody
could say" never arrives looking like a quiet window.
## Requirements
### Requirement: Metrics are read through a port, in Argus's own vocabulary
The system SHALL read a service's per-minute metrics through a `MetricsSource`
protocol that takes a window's two instants and returns `MetricBucket`s,
chronological, one per minute. No vendor's object, field name or error SHALL
reach anything above the adapter that implements it.

#### Scenario: A window's minutes come back as buckets
- **GIVEN** a source that holds minutes inside and outside a window
- **WHEN** the source is asked for that window
- **THEN** it returns one `MetricBucket` per minute inside the window, in
  chronological order, and none outside it

#### Scenario: An unreadable source is not an empty window
- **GIVEN** a source whose backend cannot be reached or answers with an error
- **WHEN** the source is asked for a window
- **THEN** it raises `MetricsSourceUnavailable` rather than returning an empty list

#### Scenario: A minute missing a figure a bucket requires is not reported
- **GIVEN** a source with no reading at some minute of a figure a bucket requires
- **WHEN** the source is asked for a window containing that minute
- **THEN** no bucket is returned for that minute, rather than one reporting
  zero

#### Scenario: A figure that was never there beside others that were is an error
- **GIVEN** a source that has some figures of a service and never had another
  that every service has
- **WHEN** the source is asked for a window
- **THEN** it raises `MetricsSourceUnavailable` naming that figure

### Requirement: Prometheus is read through its range-query API
The system SHALL provide a Prometheus adapter implementing `MetricsSource`
that sends `GET {prometheus_base_url}/api/v1/query_range` with `query`,
`start`, `end` and a `step` of one minute, one PromQL query per bucket field,
and SHALL translate the `matrix` results into `MetricBucket`s.
`prometheus_base_url` SHALL be a setting, so that the path after it is always
Prometheus's own.

The service's requests SHALL be asked for first, and every other query of a window,
an additional one among them, together once those are answered. A minute whose
requests were read and whose error rate was not has therefore not failed, rather
than ended between the two questions.

#### Scenario: The request is Prometheus's
- **GIVEN** `prometheus_base_url` is `http://host:8080/prometheus`
- **WHEN** the adapter is asked for a window
- **THEN** every request it sends is `GET` to
  `http://host:8080/prometheus/api/v1/query_range` with `query`, `start`,
  `end` and `step=60s`

#### Scenario: The other figures are asked for together, after the requests
- **GIVEN** a Prometheus that answers no other query until all of them were sent
- **WHEN** the adapter is asked for a window
- **THEN** it returns the window

#### Scenario: Nothing is asked where the requests cannot be read
- **GIVEN** a Prometheus that refuses the query for the requests
- **WHEN** the adapter is asked for a window
- **THEN** it raises `MetricsSourceUnavailable` and sends no other query

#### Scenario: The unfinished minute is asked for
- **GIVEN** a window whose end falls inside a minute
- **WHEN** the adapter is asked for that window
- **THEN** the `end` it sends is the end of that minute

#### Scenario: A matrix answer becomes buckets
- **GIVEN** Prometheus answers each query with a `matrix` whose samples cover
  the same minutes
- **WHEN** the adapter is asked for that window
- **THEN** each minute becomes one `MetricBucket` whose fields carry the
  sample values of the matching queries

#### Scenario: An optional series that is absent becomes None
- **GIVEN** Prometheus answers an empty result for a series a bucket holds as
  optional, such as the memory in use or its limit
- **WHEN** the adapter is asked for a window
- **THEN** the buckets carry `None` for that field

#### Scenario: Prometheus's refusal is unavailability
- **GIVEN** Prometheus answers an error status, 4xx or 5xx
- **WHEN** the adapter is asked for a window
- **THEN** it raises `MetricsSourceUnavailable` carrying the status and Prometheus's
  `errorType` and `error`, or the body as it came where the body is not that
  envelope

### Requirement: A window may carry one more query's values
The Prometheus adapter SHALL accept one additional PromQL query beside its fixed ones and, when
given one, SHALL carry its value for each minute on that minute's bucket. A minute the additional
query has no value for SHALL still be returned with its fixed fields, and an additional query
Prometheus refuses SHALL leave every minute without it rather than failing the window.

#### Scenario: The additional query's values ride on the buckets
- **GIVEN** an additional query Prometheus answers for every minute of a window
- **WHEN** the adapter is asked for that window with it
- **THEN** every bucket carries the query's value for its minute

#### Scenario: A refused additional query does not cost the window
- **GIVEN** an additional query Prometheus answers with `bad_data`
- **WHEN** the adapter is asked for a window with it
- **THEN** the buckets are returned with their fixed fields and no additional value


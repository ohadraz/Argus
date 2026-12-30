# resource-metrics Specification

## Purpose
What a metric bucket says about the resources a service is consuming: the
memory it was using, the limit that usage is measured against, and the
instant its serving process began - each named as ordinary monitoring names
it, and each aggregated into a minute by a rule the bucket states.
## Requirements

### Requirement: A metric bucket reports resource usage against its limit
The system SHALL carry, on every metric bucket, the memory the service was using
and the limit it is measured against, as `memory_used_bytes` and
`memory_limit_bytes`. Both SHALL be absolute byte counts rather than a ratio: a
ratio is derivable from the pair, where the pair is not derivable from a ratio,
and forecasting when usage will reach the limit needs both. The names SHALL be
those of metrics that already exist in ordinary monitoring - the process's
resident memory (`process_resident_memory_bytes`), taken at its peak over the
minute, and a configured limit - rather than names invented for this system.

Both SHALL be nullable. Every service uses memory, so an absent `memory_used_bytes`
SHALL mean that nobody reported it and never that the memory held still: a minute
without it SHALL be served with everything else it carries, and what is concluded
from such minutes SHALL say that the memory was not read in all of them.

#### Scenario: Usage and limit both reach the model
- **WHEN** a metrics summary is retrieved for a window
- **THEN** every bucket in it carries `memory_used_bytes` and
  `memory_limit_bytes`, each absent where nobody reported it

#### Scenario: A service with no configured limit still reports usage
- **GIVEN** a deployment that imposes no memory limit
- **WHEN** a metrics summary is retrieved
- **THEN** every bucket carries `memory_used_bytes`, and `memory_limit_bytes` is
  absent rather than reported as zero

#### Scenario: A service nobody reports the memory of is still read
- **GIVEN** a service whose memory no series reports
- **WHEN** a metrics summary is retrieved
- **THEN** every bucket carries its other figures, and `memory_used_bytes` is absent

### Requirement: A restart is visible in the metrics as a change of start time
The system SHALL carry `process_start_time_seconds` on every metric bucket - the
instant the serving process began, as a gauge. A restart SHALL be recognised as
a change in that value between two buckets, rather than by a counter of
restarts. A counter of restarts is a Kubernetes-specific metric; a process start
time is a client library's to expose, on every orchestrator and on none, and this
system SHALL NOT assume which one is running it.

It SHALL be nullable. An absent start SHALL be read as one nobody reported, so that
no restart showing in such minutes is no evidence that there was none.

#### Scenario: Memory falling after a restart is distinguishable from load falling
- **GIVEN** two windows in which `memory_used_bytes` drops sharply, one where
  the process start time changed at that minute and one where it did not
- **WHEN** each is read
- **THEN** the first is recognisable as a restart and the second is not

#### Scenario: A window with no restart reports one unchanging start time
- **GIVEN** a window over a service that has not restarted
- **WHEN** the buckets are read
- **THEN** every bucket that reports a `process_start_time_seconds` reports the same one

### Requirement: A gauge is aggregated per minute by a stated rule
The system SHALL state, for each resource field, how a minute's single value is
derived from the instants within it, because these are gauges sampled at points
in time where the existing fields are rates and quantiles over the whole minute.
`memory_used_bytes` SHALL be the minute's maximum, because what matters about
memory is the peak that could have breached the limit. `memory_limit_bytes` and
`process_start_time_seconds` SHALL be the minute's last observed value, because
each describes a configuration in force rather than a quantity accumulated.

#### Scenario: A minute containing a spike reports the spike
- **GIVEN** a minute in which memory peaked and then fell back
- **WHEN** the bucket for that minute is produced
- **THEN** `memory_used_bytes` reports the peak, not the average or the final
  reading

#### Scenario: A minute containing a restart reports the new process
- **GIVEN** a minute during which the service restarted
- **WHEN** the bucket for that minute is produced
- **THEN** `process_start_time_seconds` reports the new process's start time

### Requirement: A metric bucket reports how much of its work the cache served
The system SHALL carry, on every metric bucket, the share of lookups served from
cache over that minute, as `cache_hit_ratio`. It SHALL be a ratio rather than a
pair of counts, because unlike memory against its limit there is no threshold to
forecast a crossing of - what a reader asks of it is how much of the work the
cache is carrying, and the ratio answers that directly. It SHALL be reported on
every bucket, whether or not the service is under a cache condition, for the
reason the memory fields are: a field that appears when it matters is a signal
by its presence.

#### Scenario: The hit ratio reaches the model
- **WHEN** a metrics summary is retrieved for a window
- **THEN** every bucket in it carries `cache_hit_ratio`

#### Scenario: A service with no cache reports its absence rather than zero
- **GIVEN** a deployment whose service consults no cache
- **WHEN** a metrics summary is retrieved
- **THEN** `cache_hit_ratio` is absent, rather than reported as zero - which
  would be indistinguishable from a cache that is answering nothing

### Requirement: The hit ratio is aggregated per minute as a share of that minute
The system SHALL derive a minute's `cache_hit_ratio` as the share of that
minute's lookups that were served from cache, rather than as the last observed
value or the mean of finer-grained ratios. It is a rate over the minute, as
`error_rate` is, and averaging ratios computed over unequal numbers of lookups
would weight a quiet instant as heavily as a busy one.

#### Scenario: A minute in which the cache became unreachable partway
- **GIVEN** a minute whose first half was served from cache and whose second
  half was not
- **WHEN** the bucket for that minute is produced
- **THEN** `cache_hit_ratio` reports the share over the whole minute rather than
  the value at its end

### Requirement: A metric bucket reports the tail as well as the median and the p95
The system SHALL carry `p99_ms` on every metric bucket, beside `p50_ms` and
`p95_ms`. It SHALL be reported on every bucket whether or not a scenario is
about the tail, for the reason the memory fields and the hit ratio are: a field
that appears when it matters is a signal by its presence, and a quantile with no
visible baseline is one nothing can be said to have departed from.

Unlike `cache_hit_ratio` it SHALL NOT be nullable. A deployment consulting no
cache genuinely has no hit ratio, where no deployment lacks a 99th percentile of
what it served - so an absent tail would be a missing measurement rather than a
meaningful one, and nothing should be invited to read it as a fact about the
service.

#### Scenario: The tail reaches the model
- **WHEN** a metrics summary is retrieved for a window
- **THEN** every bucket in it carries `p99_ms`

#### Scenario: A service under no tail condition still reports a tail
- **GIVEN** a window over a service whose slow requests are the ordinary ones
- **WHEN** the buckets are read
- **THEN** every bucket carries `p99_ms`, at a level that wobbles around a
  baseline rather than being absent or zero

### Requirement: The tail is a percentile of the minute it describes
The system SHALL derive a minute's `p99_ms` as the 99th percentile of the
requests that minute served, by the same rule its `p50_ms` and `p95_ms` are
derived by - not as a multiple of the p95 and not as the maximum. A tail
computed from another quantile cannot move independently of it, and the whole
reason to report a tail is that it can.

#### Scenario: A minute in which a small share of requests were slow
- **GIVEN** a minute in which three requests in a hundred took twenty times as
  long as the rest
- **WHEN** the bucket for that minute is produced
- **THEN** `p99_ms` describes one of the slow requests while `p50_ms` and
  `p95_ms` describe the others

### Requirement: A metric bucket reports CPU usage against the capacity it has
The system SHALL carry, on every metric bucket, the CPU the service was using and
the capacity that usage is measured against, as `cpu_used_cores` and
`cpu_limit_cores`. Both SHALL be absolute figures in cores rather than a
utilisation ratio, for the reason memory is a pair: the ratio is derivable from
the pair and the pair is not derivable from the ratio.

`cpu_limit_cores` SHALL be the capacity of the *deployment* - the sum across the
replicas serving it - rather than one replica's limit. That is the level every
other field on the bucket is already at, and it is what makes the pair say what
this signal exists to say: capacity that changes when the deployment is scaled,
so the incident and its mitigation are both visible in the same series.

Both SHALL be nullable. A deployment imposing no CPU limit is ordinary, and zero
would be indistinguishable from having no CPU at all. Every process uses CPU, so an
absent `cpu_used_cores` SHALL mean that nobody reported it and never that the
service was idle: the platform's exporter measures it and not the service, and a
minute without it SHALL be served with everything else it carries.

#### Scenario: Usage and capacity both reach the model
- **WHEN** a metrics summary is retrieved for a window
- **THEN** every bucket in it carries `cpu_used_cores` and `cpu_limit_cores`, each
  absent where nobody reported it

#### Scenario: A service under no capacity condition still reports usage
- **GIVEN** a window over a service with ample headroom
- **WHEN** the buckets are read
- **THEN** every bucket carries `cpu_used_cores`, at a level that wobbles around
  a baseline rather than being absent or zero

#### Scenario: A deployment with no CPU limit reports its absence rather than zero
- **GIVEN** a deployment that imposes no CPU limit
- **WHEN** a metrics summary is retrieved
- **THEN** every bucket carries `cpu_used_cores`, and `cpu_limit_cores` is absent
  rather than reported as zero

#### Scenario: Scaling the deployment moves the capacity it reports
- **GIVEN** a deployment whose replica count is raised
- **WHEN** the buckets for the following minutes are read
- **THEN** `cpu_limit_cores` reports the larger capacity

### Requirement: CPU is aggregated as the minute's mean, where memory is its peak
The system SHALL derive a minute's `cpu_used_cores` as the mean over that minute,
and SHALL state that this differs deliberately from `memory_used_bytes`, which is
the minute's maximum. A heap's peak is what breaches a limit, and a breach is not
undone by the heap falling back afterwards; a second at full CPU is absorbed by
requests queueing and is what an ordinary busy service does all day. A maximum
here would report every minute as saturated and make saturation undetectable by
making everything look saturated.

`cpu_limit_cores` SHALL be the minute's last observed value, as the memory limit
is, because it describes a capacity in force rather than a quantity accumulated -
so a minute during which the deployment was scaled reports the capacity it ended
with.

#### Scenario: A minute with a brief spike is not reported as saturated
- **GIVEN** a minute in which CPU touched its capacity for a few seconds and sat
  well below it otherwise
- **WHEN** the bucket for that minute is produced
- **THEN** `cpu_used_cores` reports the mean, which is below `cpu_limit_cores`

#### Scenario: A minute containing a scale-out reports the new capacity
- **GIVEN** a minute during which the deployment's replica count was raised
- **WHEN** the bucket for that minute is produced
- **THEN** `cpu_limit_cores` reports the capacity after the change

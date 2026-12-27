# responder-cost

## Purpose

Covers what an incident's response cost: the minutes each responder spent,
priced at the pay band of the title they held, and the range that figure
carries because a band is a range.
## Requirements
### Requirement: The response has a cost, computed from minutes and bands
The system SHALL compute what an incident's response cost from the minutes each
responder spent and the pay band of that responder's title. The headline figure
SHALL come from the band's midpoint, and the system SHALL store the minimum
and maximum the same minutes come to at the bottom and top of those bands. The
postmortem SHALL show no cost at all: with the minutes and titles beside it, any
figure gives a rate of pay away. The executive synopsis SHALL show the cost - the
midpoint and the range - for each title and, beneath more than one, in total.

#### Scenario: One responder's minutes are priced at their title's band
- **GIVEN** an incident with one responder whose title has a band
- **WHEN** the cost is computed
- **THEN** it is that responder's minutes at the band's midpoint rate, and the
  stored range is the same minutes at the band's minimum and maximum

#### Scenario: Responders on different bands are priced separately
- **GIVEN** an incident with two responders whose titles sit on different levels
- **WHEN** the cost is computed
- **THEN** each is priced at their own band, and the figures are their sums

#### Scenario: An incident nobody engaged with is not priced
- **GIVEN** an incident no person responded to
- **WHEN** the cost is computed
- **THEN** nothing is priced and no cost figure is shown, and the synopsis says
  instead that nobody was paged, or that nobody acknowledged the page

#### Scenario: The postmortem shows no cost
- **GIVEN** a priced response
- **WHEN** the postmortem is shown
- **THEN** neither the cost nor its minimum and maximum appears, and the
  executive synopsis shows each title's midpoint and range

### Requirement: An unpriced title leaves the whole figure absent
The system SHALL report no responder cost for an incident where any responder's
title has no band, and SHALL say which title. A figure covering the responders
who happened to match SHALL NOT be reported: a cost missing a person is not a
smaller cost, it is a wrong one.

#### Scenario: One unpriced title suppresses the figure
- **GIVEN** an incident with two responders, one of whose titles has no band
- **WHEN** the cost is computed
- **THEN** no figure is reported, and what is written down names that title

#### Scenario: An unreadable source is distinguishable from nobody responding
- **GIVEN** one incident nobody responded to and one whose HR source could not
  be read
- **WHEN** both are reported
- **THEN** neither reports a figure, the first saying nobody was paged or
  nobody acknowledged the page, and the second that the pay band source could
  not be read

### Requirement: An annual band becomes a per-minute rate through a recorded year
The system SHALL convert an annual band into a rate per minute using a
configured number of working hours in a year, and SHALL store that number with
the figure. A figure derived from a divisor is reproducible only where the
divisor is recorded.

#### Scenario: The working year is stored with the figure
- **GIVEN** a computed responder cost
- **WHEN** it is recorded
- **THEN** the basis stored beside it states the working hours a year it was
  derived with, and the postmortem's assumptions do not

#### Scenario: A different working year gives a different rate
- **GIVEN** two deployments configured with different working years
- **WHEN** the same minutes at the same annual band are priced
- **THEN** the figures differ, each stating its own divisor

#### Scenario: An hourly band costs the same whatever the working year
- **GIVEN** two deployments configured with different working years
- **WHEN** the same minutes at the same band stated by the hour are priced
- **THEN** both figures are those minutes at the source's own hourly figure


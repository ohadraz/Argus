# responder-rate-source

## Purpose

Covers the adapter behind the Postmortem's pay-band port: that a title's
worth comes from a compensation level's band rather than from anybody's
salary, and that the HR system's vocabulary and credential stop at it.

## Requirements

### Requirement: A job title's worth comes from a pay band, never from a person
The system SHALL obtain what a responder's time is worth from the HR source's
published pay bands, never from a draft of them - a range attached to a compensation level that job titles are
assigned to - and SHALL NOT read any individual's compensation. The credential
the deployment uses SHALL NOT require access to employee pay.

#### Scenario: A title resolves to the band of the level it is assigned to
- **GIVEN** an HR source whose levels carry bands and job-title assignments
- **WHEN** a title is asked about
- **THEN** the band of the level that title is assigned to is returned, with
  its minimum, midpoint, maximum and currency

#### Scenario: No individual's pay is read
- **WHEN** the rate for any title is obtained
- **THEN** no employee's compensation is requested from the source

### Requirement: A title the bands do not cover is unpriced, not free
The system SHALL report a title absent from the bands as having no rate, and
SHALL NOT substitute another level's band, an average, or zero.

#### Scenario: An unassigned title has no rate
- **GIVEN** a title no level lists
- **WHEN** it is asked about
- **THEN** no rate is returned, and the title is reported as unpriced

#### Scenario: A level nobody filled in leaves only its own titles unpriced
- **GIVEN** a level with a figure or its currency missing, and another that
  states its whole band
- **WHEN** a title on each is asked about
- **THEN** the title on the first is reported as unpriced, and the title on the
  second has its band

### Requirement: Every band is said for a year
The system SHALL answer every band as what a year is worth. A level the HR
source states by the hour SHALL be turned into a year's worth by the working
year a response is priced with, so that an hour of its titles' time costs what
the source states. A level stated by any other measure SHALL be reported as a
source that could not be read, and SHALL NOT be read as a year's worth.

#### Scenario: An hourly band is worth the hours of a working year
- **GIVEN** a level the HR source states by the hour
- **WHEN** a title on it is asked about
- **THEN** each figure of its band is the source's own, times the configured
  working hours a year

#### Scenario: A band stated by an unknown measure is not guessed at
- **GIVEN** a level stated by neither a salary nor the hour
- **WHEN** rates are asked for
- **THEN** the answer says the source could not be read

### Requirement: A source that cannot be read says so
The system SHALL distinguish an HR source that could not be reached or refused
the request from one that answered with no band for a title. A failure to read
SHALL NOT be reported as an absence of bands.

#### Scenario: An unreachable source is not read as an empty one
- **GIVEN** an HR source that cannot be reached
- **WHEN** rates are asked for
- **THEN** the answer says the source could not be read, distinguishably from
  the source having no band for a title

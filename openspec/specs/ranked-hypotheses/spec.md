# ranked-hypotheses Specification

## Purpose
TBD - created by archiving change ranked-hypotheses-retry. Update Purpose after archive.
## Requirements
### Requirement: An investigation yields candidates in the model's order
The Investigator SHALL return an ordered list of candidate hypotheses rather than a single hypothesis. The order SHALL be the model's own, most likely first; the system SHALL NOT re-sort it by confidence. Every candidate SHALL be a complete hypothesis in its own right - summary, cause type, confidence, supporting evidence, and subject where the cause names one.

#### Scenario: Several explanations are returned best-first
- **WHEN** the model answers with a cause it ranks first and an alternative it ranks second
- **THEN** the investigation returns two candidates, in that order

#### Scenario: An answer of one explanation yields one candidate
- **WHEN** the model answers with one explanation
- **THEN** the investigation returns exactly one candidate, and nothing about the consuming path differs from a single-hypothesis investigation

### Requirement: An answer keeps no more explanations than the walk tries
An answer naming more explanations than `investigation_max_candidates` SHALL keep the first that many, in the model's order, and the rest SHALL NOT be formed: not returned, published, numbered or recorded. The walk tries no more than that many and sizes its step budget from the same number, so an explanation past it is one nothing could reach. The answer SHALL be kept as it stands rather than sent back, and the explanations past the ceiling SHALL NOT be read, so one that could not be read is no reason to refuse the answer.

#### Scenario: An answer longer than the ceiling keeps its first
- **GIVEN** a ceiling of two candidates
- **WHEN** the model answers with three explanations
- **THEN** the investigation returns the first two, in that order, publishes only those two, and does not ask the model again

#### Scenario: An unreadable explanation past the ceiling costs nothing
- **GIVEN** a ceiling of two candidates
- **WHEN** the model answers with two sound explanations and a third that could not be read
- **THEN** the investigation returns the first two and does not ask the model again

### Requirement: Every candidate is recorded, and every one naming a cause is worth trying
The system SHALL persist every candidate as its own `hypothesis` row carrying its rank. Every candidate that names a cause SHALL be eligible for mitigation, at any confidence; a candidate that names none SHALL be recorded and left untried, so a human reading the incident sees what was considered as well as what was attempted.

#### Scenario: A doubtful candidate is still tried
- **GIVEN** an investigation returning two candidates that each name a cause, the second at a low confidence
- **WHEN** the first is refuted
- **THEN** both candidates are on the incident, and the second has an action taken for it

#### Scenario: No candidate naming a cause escalates
- **GIVEN** an investigation whose every candidate names no cause
- **WHEN** the graph runs
- **THEN** no action is taken and the incident escalates

### Requirement: An investigation always reports what it concluded
The answer tool SHALL ask for a candidate list that is never empty: an investigation that identified no cause reports that as its one candidate, carrying the reason nothing was found. Whether anything on the list is worth acting on SHALL be decided by whether it names a cause, not by the list's length.

"Nothing to try" is therefore expressed as a candidate that names no cause rather than by an absence. An empty list would leave the reason nothing was found without a place to live.

#### Scenario: No cause determined
- **WHEN** the evidence identifies no cause
- **THEN** the investigation reports one candidate naming no cause and carrying the reason, no action is taken, and the incident escalates

#### Scenario: A walk never begins on an unactionable list
- **GIVEN** an investigation whose only candidate names no cause
- **WHEN** the walk decides what to try
- **THEN** it finds no candidate naming a cause and tries nothing

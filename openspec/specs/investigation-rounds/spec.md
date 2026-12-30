# investigation-rounds Specification

## Purpose
TBD - created by archiving change ranked-hypotheses-retry. Update Purpose after archive.
## Requirements
### Requirement: A spent round buys a wider look, not a repeat
When every candidate that names a cause has been tried and refuted, and the walk has not exhausted its configured rounds, the system SHALL investigate again. The next round SHALL be given what the previous rounds read and what their attempts did, so that it is asking a different question rather than paying again for the same one. The Investigator SHALL NOT be told which window to use: what makes the round new is the refutations it carries, not a scheduled position it resumes from.

#### Scenario: The second round is told what the first one read
- **GIVEN** a first round that answered from a log window around the onset
- **WHEN** every candidate it named is refuted
- **THEN** the next round's opening message names the windows already read and the
  attempts that failed

#### Scenario: Candidates from the first round are all tried before investigating again
- **GIVEN** a first round naming two candidates that each name a cause
- **WHEN** the first is refuted
- **THEN** the second is tried before any further investigation is run

### Requirement: Refutations are carried into the next round as evidence
A resumed investigation SHALL be given what was already tried and what it did, as part of the evidence the model reasons over. It SHALL be stated as fact - the change made, when, and that the service did not return to baseline - rather than as an instruction about what to avoid.

#### Scenario: The next round is told what failed
- **GIVEN** a refuted attempt that set a named flag off
- **WHEN** the next round's evidence is built
- **THEN** it names that flag, the state it was set to, and that the service did not recover

#### Scenario: A round that only repeats a refuted candidate yields nothing new
- **GIVEN** a resumed round whose every candidate has already been tried and refuted
- **WHEN** the candidates are filtered against what was tried
- **THEN** no untried candidate remains for that round

### Requirement: The walk terminates when nothing new is available
The walk SHALL leave its search for a mitigation when no untried candidate that names a cause is left **and** no further round is bought. A further round SHALL be bought only by a refutation made since the latest round began, and only while the configured round budget is not spent. A spent round with a refutation and rounds remaining SHALL investigate again; a spent list with no refutation since the latest round began - every action refused at the gate, or one the tier could not take - SHALL NOT, and where nothing was tried and every candidate that names a cause was refused for a record nobody could read, the incident SHALL escalate rather than go to Code-Fix; and a spent round budget that still names something untried SHALL try it. A round naming only candidates already tried SHALL go to Code-Fix, and a round naming nothing worth trying SHALL escalate.

#### Scenario: A refutation with rounds remaining investigates again rather than ending
- **GIVEN** a spent round whose candidate was refuted, and a round budget not yet
  exhausted
- **WHEN** the walk decides what to do next
- **THEN** it investigates again rather than escalating

#### Scenario: A spent list with no refutation does not buy a round
- **GIVEN** a spent round whose every action was refused at the tier gate, not all
  of them for a record nobody could read, and a round budget not yet exhausted
- **WHEN** the walk decides what to do next
- **THEN** it does not investigate again, and goes to Code-Fix

#### Scenario: The round budget is spent and nothing is untried, so the walk ends
- **GIVEN** a final round naming only candidates already refuted
- **WHEN** the walk decides what to do next
- **THEN** the incident goes to `fixing`, Code-Fix runs, and the incident
  ends `escalated`; no page is raised

#### Scenario: The round budget is spent but a new candidate appears
- **GIVEN** a final round naming one candidate never tried
- **WHEN** the walk decides what to do next
- **THEN** that candidate is tried

### Requirement: The walk has no overall attempt cap
The system SHALL NOT limit the number of attempts across an incident by a configured count. The candidate set is bounded by the evidence and the number of rounds is bounded by the configured round budget, so the walk is finite by construction. What SHALL be capped is how often one incident applies one kind of mitigation to one subject (`mitigation_attempts_per_subject`, one by default): an action past that cap is refused at the tier gate.

#### Scenario: A long walk is not cut short
- **GIVEN** an incident whose rounds keep naming untried candidates within the round budget
- **WHEN** the walk runs
- **THEN** every such candidate is tried, and the walk ends only on the terminus above

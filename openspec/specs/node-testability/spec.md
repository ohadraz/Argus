# node-testability Specification

## Purpose
TBD - created by archiving change test-coverage-hardening. Update Purpose after archive.
## Requirements
### Requirement: The repository layer has integration test coverage
The system SHALL have integration test coverage for `incident_record/repository`'s core read/write paths - creating an incident and transitioning its status - verified against a real Postgres connection. The event that accounts for each is published by the caller on the same connection, not by the repository.

#### Scenario: Creating an incident writes it acknowledged
- **GIVEN** an alert
- **WHEN** `incidents.create` is called with it
- **THEN** the resulting incident is in `acknowledged` status, since no worker has taken its walk yet

#### Scenario: Transitioning an incident updates its status
- **GIVEN** an incident that was created
- **WHEN** `incidents.transition` moves it to `mitigating`
- **THEN** the incident's status is `mitigating`, and the transition says it took effect

### Requirement: investigator_node's investigate dependency is injectable
The system SHALL have `investigator_node` take its `investigate` callable as an argument, bound by the worker's root, so its own logic can be tested independently of a live Target Service.

#### Scenario: A stub investigate can be injected for testing
- **GIVEN** a stub `investigate` callable returning known candidates
- **WHEN** `investigator_node` runs with that stub injected
- **THEN** it uses the stub's candidates to report which one to try and to record each candidate, without calling the real Target Service

### Requirement: investigator_node's routing and persistence logic is directly tested
The system SHALL have direct (non-e2e) test coverage confirming `investigator_node` offers a candidate that names a cause as the one to try, whatever its confidence, reports a round that named no cause as one with nothing to try, and records every candidate it was given.

#### Scenario: A named cause is offered as the one to try, however doubtful
- **GIVEN** an injected `investigate` stub returning a candidate that names a cause, at a low confidence
- **WHEN** `investigator_node` runs
- **THEN** it offers that candidate as the one to try, reports no ending, and records the candidate via the repository layer with the stub's values

#### Scenario: A round that named no cause has nothing to try
- **GIVEN** an injected `investigate` stub returning only a candidate that names no cause
- **WHEN** `investigator_node` runs
- **THEN** it offers nothing to try and reports the round as having found nothing worth trying, and the incident's status derived from that is `escalated`

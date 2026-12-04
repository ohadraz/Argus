# target-service-demo-console Specification

## Purpose
TBD - created by archiving change reactive-target-service. Update Purpose after archive.
## Requirements
### Requirement: The scenario catalog is available over the control API
The Target Service SHALL expose, under its scenario-control route prefix, a
catalog of the scenarios it can run - each with its id and a human-readable
description of the incident it stages - so that a UI can offer them without
hardcoding the registry.

#### Scenario: The catalog lists every scenario offered in the console
- **WHEN** the scenario catalog is requested
- **THEN** it returns every scenario in the registry that is offered in the
  console, each with its id and a description
- **AND** a scenario not offered in the console is left out, and is still
  seedable by its id

#### Scenario: The catalog reports which scenario is active
- **GIVEN** a scenario is active
- **WHEN** the scenario catalog is requested
- **THEN** the response identifies which scenario is currently active

### Requirement: The Target Service serves an operator console
The Target Service SHALL serve a page showing the scenario catalog, a control to
apply a chosen scenario, and the service's own current metric buckets and log
lines. The page SHALL refresh what it displays without a manual reload, so an
incident can be watched as it develops and recovers.

#### Scenario: A scenario can be applied from the page
- **GIVEN** the console is open and no scenario is active
- **WHEN** a scenario is chosen and applied
- **THEN** that scenario becomes active, as the scenario status reports

#### Scenario: The page shows the incident developing
- **GIVEN** the `feature-flag-toggle` scenario has been applied from the console
- **WHEN** the page refreshes its data
- **THEN** the displayed metrics show the elevated error rate and the displayed
  log lines show the failures

#### Scenario: The page shows recovery
- **GIVEN** an incident is being displayed and the flag is then turned off
- **WHEN** the page refreshes its data
- **THEN** the displayed error rate falls, without the page being reloaded

#### Scenario: Current flag state is visible
- **WHEN** the console is open
- **THEN** it shows whether the flag is currently on, so a scenario left running
  from an earlier session is visible rather than mysterious

### Requirement: The Target Service does not depend on Argus
The Target Service's server SHALL import no Argus code, and SHALL reach Argus
only as its monitoring reaches whatever listens for its alerts. Where the
console triggers an alert, the page SHALL post to the Target Service's own
`POST /monitoring/alert`, and the Target Service SHALL send the alert the staged
scenario raises, from the server, to the webhook URL its monitoring settings
configure (`MONITORING_ALERT_WEBHOOK_URL`), which defaults to Argus's
`/webhooks/alerts` on the host. An alert the webhook does not accept SHALL be
answered 502, not reported as raised.

#### Scenario: Alerting Argus is a server-side action
- **GIVEN** the console offers to trigger an alert for the applied scenario
- **WHEN** that alert is triggered
- **THEN** the page posts to the Target Service's `/monitoring/alert`, and the
  Target Service posts the alert to its configured webhook URL

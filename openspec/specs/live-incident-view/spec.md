# live-incident-view Specification

## Purpose
Argus's front door - the incident happening now, narrated as it happens, with the evidence it read shown as the values that were recorded (§7.7).
## Requirements

### Requirement: The front door is what is happening now

`web_pages` SHALL serve, as its front page, the incident currently running - not a list of past ones. Somebody who opens Argus during an incident is looking for the incident, and a list is one click of indirection in front of the only thing they came for.

#### Scenario: Nothing is happening

- **WHEN** the front page is opened and no incident is running
- **THEN** it says so plainly, and waits

#### Scenario: An alert arrives while the page is open

- **WHEN** an incident opens while somebody is looking at the front page
- **THEN** the incident appears without a manual refresh

### Requirement: A running incident is headed by what it is and how long it has been going

The live view SHALL show the alert, the service it fired on, when it started, the incident's current status and the time elapsed since it opened. While the incident is being worked on the status SHALL be visibly live rather than static, and it SHALL stop being so once the incident finishes. An incident no worker has taken yet SHALL be said to be waiting to be started, and not to be live. While Argus is still at work on an incident that has finished, the header SHALL say that it is finishing up.

#### Scenario: An incident that has just opened

- **WHEN** an incident is shown moments after its alert arrived
- **THEN** the header names the alert and service, shows the status as acknowledged, says that it is waiting to be started, and counts the elapsed time upward

#### Scenario: An incident that has finished

- **WHEN** the incident shown has reached a terminal status and its run is over
- **THEN** the header stops indicating activity and the elapsed time stops advancing

#### Scenario: Argus works on past the ending

- **WHEN** the incident shown has reached a terminal status and its run is not over
- **THEN** the header says that Argus is finishing up, and the elapsed time stops advancing

### Requirement: The view narrates what Argus did, in the order it did it

The live view SHALL render the incident's recorded events as an ordered narration, each line carrying the time it happened, with the day where that is not the one the incident opened on, and what happened - the alert acknowledged, an agent invoked, a retrieval made over a named window, an onset detected, a hypothesis formed, an action taken and its verdict.

#### Scenario: An investigation in progress

- **WHEN** an incident is shown while the Investigator is working
- **THEN** the narration names each retrieval it has made and the window each covered, in order, ending at the most recent

#### Scenario: The narration and the walk agree

- **WHEN** a hypothesis appears in the narration
- **THEN** it is the hypothesis that was recorded, not one restated or re-derived by the view

### Requirement: Retrieved evidence is shown as it was retrieved

Where an event carries evidence Argus read - metric buckets, log lines, recorded flag changes, production changes - the view SHALL render that evidence as the values that were recorded, never re-fetched at render time. The evidence SHALL be gathered into a table per channel below the narration, each row shown once however many retrievals returned it. Metrics SHALL be shown as the table of buckets they are, with each minute whose error rate is at or above a fixed presentation threshold (0.05, the figure the Target Service's own console marks a row at) marked - a mark for the reader's eye, not the judgement of which minutes departed from the baseline, which is made while the investigation runs and is in the narration as the onset; log lines SHALL be shown with their level distinguished.

#### Scenario: A metrics retrieval

- **WHEN** a metrics retrieval has been made
- **THEN** the buckets it returned are shown as a table, and the ones whose error rate is at or above the presentation threshold are marked

#### Scenario: A log retrieval

- **WHEN** a log retrieval has been made
- **THEN** its lines are shown with warnings and errors distinguishable from ordinary lines at a glance

#### Scenario: An investigation that widened

- **WHEN** two retrievals on the same channel returned overlapping windows
- **THEN** each minute and each log line appears once, not once per retrieval

### Requirement: A narration line points at the evidence it names

Where a narration line is about one row of the evidence, the view SHALL link to that row. Where what a line refers to cannot be identified without guessing, the view SHALL offer no link rather than a link to a row it inferred.

#### Scenario: The onset

- **WHEN** the narration says where the incident started
- **THEN** the line links to that minute's row in the metrics table

#### Scenario: A claim that names no row that exists

- **WHEN** a recorded claim cites a time that nothing on the page holds evidence for
- **THEN** the claim is shown with no link

### Requirement: The view is navigable

The view SHALL offer navigation between what is happening now, the history of past incidents, and any incident's detail. A reader SHALL be able to reach the history without knowing a URL.

#### Scenario: Reaching the history

- **WHEN** a reader on the live page wants an older incident
- **THEN** navigation on the page takes them to the history, and an incident there opens its detail

#### Scenario: Reaching the postmortem

- **WHEN** the incident on the live page has ended, other than by being withdrawn
- **THEN** the page links to its postmortem

### Requirement: The live view changes nothing

Nothing the live view exposes SHALL stage, mitigate, approve or delete
anything, and it SHALL hold no incident-domain logic - it renders recorded
events and never decides what they mean.

A person's two endings are the exceptions, and are ones because each is the
human's own act rather than Argus's. Withdrawal stops the response and puts
back what the response changed, and it is refused - not merely hidden - for an
incident that has already ended. Resolution records that a person reports the
incident over, with an optional note saying what ended it; it is offered on the
live page and on the incident page wherever the incident accepts one, and
refused for an incident withdrawn, disproven or already resolved. The view
SHALL carry none of the logic of either; it names the incident and the incident
record decides everything else.

#### Scenario: A request to the live view

- **WHEN** any route the live view serves is called, other than the withdrawal
  and the resolution
- **THEN** no incident, hypothesis, action, timeline or event row is created,
  modified or deleted

#### Scenario: Resolution decides nothing on the page

- **WHEN** the resolution is invoked from the page
- **THEN** the page passes on which incident it is and the note, and whether the
  resolution is accepted is decided where the incident lives

#### Scenario: The page shows another incident while a note is half typed

- **WHEN** the front page shows another incident than the one whose note is half typed, because
  it moved there by itself or was reloaded or gone back to
- **THEN** the other incident's note is empty
- **AND** the first incident's note is as it was left wherever the same tab shows that incident
  again, until the tab is closed

#### Scenario: Withdrawal decides nothing on the page

- **WHEN** the withdrawal is invoked from the page
- **THEN** the page passes on which incident it is and no more, and whether the
  withdrawal is permitted is decided where the incident lives

### Requirement: A live incident can be withdrawn from its page

The view SHALL offer, on a non-terminal incident, a way to withdraw it, and
SHALL NOT offer one on a terminal incident. Withdrawing SHALL require a
deliberate confirmation, because it stops an autonomous response and puts back
what that response changed.

A withdrawn incident SHALL read as withdrawn on the page - distinguishable at a
glance from one a person resolved and one Argus escalated - and SHALL show what
was undone and what was left as found.

#### Scenario: Withdrawing an incident in progress

- **WHEN** somebody withdraws the incident shown on the page
- **THEN** the incident stops being walked, and the page shows it as withdrawn
  without a manual refresh

#### Scenario: A finished incident offers no withdrawal

- **WHEN** the incident shown has reached a terminal status
- **THEN** the page offers no way to withdraw it

#### Scenario: What was left behind is on the page

- **GIVEN** a withdrawn incident in which one flag was put back and one was
  found changed from outside
- **WHEN** the incident is read
- **THEN** the page says which was which

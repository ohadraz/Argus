# incident-dashboard Specification

## Purpose
Argus's own screen - what it saw about an incident, and what it did about it. Served by the Web Application (§7.7, §7.9), so a walk is legible to somebody who was not watching it happen, and a running incident can be watched beside the Target Service's own console.
## Requirements
### Requirement: Argus has a view of its own reasoning

`web_pages` SHALL serve a server-rendered page showing what Argus did about an incident. It is Argus's screen, not the shop's: the Target Service's console shows the incident from outside, and this shows it from inside.

#### Scenario: Opening an incident

- **WHEN** an incident is opened in the browser
- **THEN** its alert, its status, the candidates it ranked, and what it did about each are shown on one page

#### Scenario: No build step

- **WHEN** the page is served
- **THEN** it renders from templates and assets shipped with the module, with no compiled frontend bundle

### Requirement: The page reads through the repositories and owns no domain logic

The view SHALL obtain everything it shows by calling the repositories that own the incident tables, and SHALL NOT write SQL of its own against Postgres. It decides how something is displayed, never what it means.

#### Scenario: No second opinion about an incident

- **WHEN** the page shows a verdict, a status or a confidence
- **THEN** the value shown is the one recorded when it was decided, not one the page derived at render time

### Requirement: The view changes nothing but a person's own ending

Nothing the view exposes SHALL stage, mitigate, approve or delete anything. Looking at what Argus did must not be able to alter it, and an irreversible action requires human approval in the code path - a button is not that.

The one exception is a person ending the incident themselves. The incident page SHALL offer a withdrawal (`POST /incidents/{id}/withdraw`) while the incident has not reached a terminal status, which stops the walk and has it put back what Argus changed, and a resolution (`POST /incidents/{id}/resolve`) while the incident accepts one, which records that a person reports the incident over. Each is the human's own act, recorded with who made it and through which channel; each is decided by the incident record, and a refusal is answered `409`.

#### Scenario: A request to read the view

- **WHEN** any route the view serves to read an incident is called
- **THEN** no incident, hypothesis, action or timeline row is created, modified or deleted

#### Scenario: A person is asked to confirm an ending

- **WHEN** a person presses the withdraw button or the resolved button
- **THEN** the page asks them to confirm first, naming the alert, the service and the incident it would end

#### Scenario: A person ends the incident from the page

- **GIVEN** a live incident shown on its page
- **WHEN** the person withdraws it or reports it resolved
- **THEN** its status records that ending, with "demo user" from the Argus UI as who made it

### Requirement: An incident that does not exist says so

A request for an incident the database does not hold SHALL be answered as not found. An empty page shaped like an incident reads as an incident that did nothing, which is a different and worse claim than "there is no such incident".

#### Scenario: An unknown incident id

- **WHEN** a page is opened for an incident id that never existed
- **THEN** the response is 404, and not an empty incident

#### Scenario: What is asked for is not an incident id

- **WHEN** an incident's page, its downloads or one of its controls is asked for by text no id could be, such as the eight characters a page shows of one
- **THEN** the response is the same 404

#### Scenario: A browser is refused a page

- **WHEN** a browser opens an address the application refuses or does not know
- **THEN** it is shown a page that says so, with the navigation on it, under the same status code any other caller is answered with in JSON

#### Scenario: A page fails for a reason nobody foresaw

- **WHEN** a browser opens an address and the application fails to answer it for a reason it has no words for, such as a database that does not answer
- **THEN** it is shown a page that says Argus could not show it, and names no cause, with the navigation on it, under status 500
- **AND** a poll, a press or a webhook that fails so is answered 500 in plain text, and the failure is logged whoever asked

### Requirement: Every open incident can be reached from the front page

The front page shows one incident: the newest being worked on, or, where none is, the newest waiting to be started. It SHALL name every other that is open and that Argus can read, say where each stands, and link to its page, and SHALL do so where the incident it would show cannot be read as well. It SHALL name in the same way, and apart from those, every other incident that has ended while Argus is still at work on it.

#### Scenario: One notification opened several incidents

- **WHEN** the front page is open and more than one incident is
- **THEN** it shows the newest of those being worked on, or the newest of them all where none is yet, and names and links to each of the others

#### Scenario: Another incident ends

- **WHEN** an incident the front page names beside the one it shows ends
- **THEN** the page no longer names it among the open ones, and names it with how it ended for as long as Argus is still at work on it, without a manual refresh

#### Scenario: The incident shown ends while another is open

- **WHEN** the incident the front page shows ends, another is open, and Argus is still at work on the first
- **THEN** the page shows the one that is open, and names the first with how it ended and a link to its page

### Requirement: An incident that cannot be read does not take the front page down

Where the row of the incident the front page would show, any event of its account, or the state of its run cannot be read, the page SHALL say that there is an incident Argus cannot read, and which, link to the history, and go on polling. It SHALL NOT show another incident in its place, or say that nothing is happening. The failure is logged. Any other failure to read SHALL stay a failure.

#### Scenario: The row of the incident to show cannot be read

- **WHEN** the front page is opened and the row of the incident it would show cannot be read
- **THEN** the response is 200 and says that there is an incident Argus cannot read

#### Scenario: An event of the incident to show cannot be read

- **WHEN** the front page is opened and an event of the incident it would show cannot be read
- **THEN** the response is 200 and says that there is an incident Argus cannot read

### Requirement: An incident's own pages say when its record cannot be read

Where the record of an incident cannot be read, its page, its walk, its postmortem and its downloads SHALL answer 500 saying that the record of that incident cannot be read, and, where a newer Argus wrote it, that this is why. The failure is logged. A database that does not answer SHALL NOT be said to be a record that cannot be read.

#### Scenario: A newer Argus wrote part of the record

- **WHEN** an incident's page is opened and an event or an action of it was written by a newer Argus
- **THEN** the response is 500 and says that a newer Argus wrote the record of that incident

#### Scenario: Nobody can read part of the record

- **WHEN** an incident's page is opened and an event of it can be read by no release
- **THEN** the response is 500 and says that the record of that incident cannot be read

#### Scenario: The page is already open

- **WHEN** the page of an incident is open, and Argus answers its poll that there is no such incident, or that its record cannot be read
- **THEN** the page goes on showing what it has, and says that reason and since when, rather than that it has had no answer

#### Scenario: The database does not answer

- **WHEN** an incident's page is opened and the database does not answer
- **THEN** the response does not say that the record of the incident cannot be read

### Requirement: A live incident updates while it runs

While an incident is still running, the page SHALL keep itself current by polling, so a walk can be watched as it happens rather than read afterwards. It SHALL go on polling, more slowly, after the incident ends, because Argus works on past the ending: putting a change back, the code fix and the postmortem all come after it. It stops once the incident's run is over and 30 minutes have passed since the ending.

#### Scenario: A candidate is refuted while being watched

- **WHEN** an action is refuted and undone during an incident the page is showing
- **THEN** the page reflects that refutation and the move to the next candidate without a manual refresh

#### Scenario: Something new is said while the page is being read

- **WHEN** a poll brings a new step of the incident the page is showing
- **THEN** only what differs is redrawn, and each table stays scrolled as far down and across as the reader left it, or at its newest row where that is where they were
- **AND** words selected in what is still there stay selected, a press under way still counts, and a note being typed stays as it was and can still be undone

#### Scenario: Nothing has happened for a while

- **WHEN** Argus is still at work on an incident and its last step, the alert being received counting as one, was more than 30 seconds ago
- **THEN** the page says how long ago that was, whatever people have written in the chat since

#### Scenario: An incident that has just ended

- **WHEN** the incident being shown reached a terminal status less than 30 minutes ago
- **THEN** the page goes on polling, more slowly than while it ran

#### Scenario: Argus is still at work long after the ending

- **WHEN** the incident being shown reached a terminal status 30 minutes ago or more and its run is not over
- **THEN** the page goes on polling, and says that Argus is finishing up

#### Scenario: An incident that ended long ago

- **WHEN** the incident being shown reached a terminal status 30 minutes ago or more and its run is over
- **THEN** the page stops polling

### Requirement: The walk is shown as a walk

The page SHALL show every ranked candidate, in rank order, distinguishing one that was tried from one that was never reached, and showing for each tried candidate the action taken, the verdict, and whether its change still stands. An action attributed to no candidate SHALL be shown with the same. Showing only the successful attempt would present a lucky guess.

#### Scenario: An incident that was wrong before it was right

- **WHEN** an incident whose first candidate was refuted is shown
- **THEN** the refuted candidate, its action, and its undo are visible alongside the candidate that mitigated the incident

#### Scenario: A change nobody judged is still in place

- **WHEN** an incident that ended before the verdict on an action whose change was not put back is shown
- **THEN** the page says that the change is still in place

#### Scenario: An escalated incident

- **WHEN** an incident that ran out of candidates is shown
- **THEN** every candidate it tried is visible, and the page says it escalated rather than showing nothing

### Requirement: Evidence is shown against the claim it supports

Log lines and metric departures SHALL be displayed with the hypothesis that cited them. A reader must not have to match evidence to a claim by reading timestamps.

#### Scenario: Inspecting why a candidate was proposed

- **WHEN** a candidate is examined on the page
- **THEN** the evidence recorded for that candidate is shown with it

#### Scenario: A page opened at a row of the evidence

- **WHEN** a page is opened at the address of a row of its evidence, or reloaded there
- **THEN** that row is in view

### Requirement: Past incidents remain readable

The view SHALL offer a history of incidents and their outcomes, and the postmortem where one exists, reached through the view's navigation rather than as its front page - what is happening now is what somebody opening Argus during an incident came for. A demo that can only show the incident currently running cannot show what the system has learned.

#### Scenario: Opening a past incident

- **WHEN** an incident from an earlier run is opened from the history
- **THEN** its walk and its postmortem render the same way a current incident's do

#### Scenario: Reading the story of an incident that is over

- **WHEN** the page of an incident that is over, and that Argus is done with, is opened
- **THEN** what Argus did is shown from its first line, where a running incident's is shown at its newest

#### Scenario: An incident with no postmortem

- **WHEN** an incident that has no postmortem is shown
- **THEN** the page says there is none, and does not fail

#### Scenario: A postmortem that may still come

- **WHEN** the postmortem page is opened with none written while Argus is still at work on the incident, other than one that was withdrawn
- **THEN** the page says that none has been written yet, rather than that there is none

#### Scenario: Reaching the history

- **WHEN** a reader opens Argus and wants an earlier incident
- **THEN** the history is reachable through the view's navigation, without knowing a URL

#### Scenario: More incidents than a page shows

- **WHEN** there are more past incidents than the history shows at once
- **THEN** it shows the newest and links to the older ones, a page at a time, and every incident that can be read is on exactly one page

#### Scenario: Reading older incidents while a new one opens

- **WHEN** a page of older incidents is open and a new incident opens
- **THEN** the page stays as it is, where the page of the newest shows the new one

### Requirement: Argus is identifiable

The page SHALL carry Argus's own identity - its favicon and name - so a browser tab showing Argus is distinguishable at a glance from one showing the shop it is watching. On a page that follows one incident the title SHALL begin with how the incident stands, name it with the start of its id, and end with Argus's name, and SHALL follow the incident as it moves on, without a manual refresh.

#### Scenario: Two tabs open during a demo

- **WHEN** the shop's console and Argus's page are open side by side
- **THEN** the two tabs are distinguishable by their icons alone

### Requirement: A page can be followed without seeing it

Every page SHALL hold its content in one main region under one first-level heading of its own, so that a screen reader can go straight to it and say which page it is. While an incident runs, a change of its status SHALL be announced, and only that: the timeline read out in full on every change would leave no time to act on it.

#### Scenario: Reaching the content

- **WHEN** a reader opens any page with a keyboard or a screen reader
- **THEN** one link takes them past the navigation to the content, and the heading there names the incident, the document or the list the page shows

#### Scenario: The page changes under the keyboard

- **WHEN** a poll redraws the page while a link, a control or a table on it has the keyboard's focus
- **THEN** the focus stays on it for as long as it is there, and on a row of the history stays on the same incident

#### Scenario: What had the keyboard is gone

- **WHEN** a press or a redraw takes away what had the focus, or the front page moves to another incident while the focus is on what it says of the old one
- **THEN** the focus goes to the page's heading

#### Scenario: Something went wrong while the page is read with the keyboard

- **WHEN** the page says at the foot of the window that it cannot update, or that a press was not done
- **THEN** whatever the keyboard reaches is in sight, and the last link of the page can be scrolled clear of those lines

#### Scenario: The status changes while being listened to

- **WHEN** the status of the incident on the page changes
- **THEN** a screen reader is told the incident and its new status, and nothing else

### Requirement: The evidence shows the paging rule's series
The page's metrics evidence SHALL show the paging rule's series as a column of its
own beside the fixed signals, where an incident's metrics carry it, and the
narration of the metrics SHALL include it. Where they carry none, no such column
SHALL be shown.

#### Scenario: A quality incident's evidence shows the quality series
- **GIVEN** an incident whose metrics carry the rule's series
- **WHEN** its evidence is viewed
- **THEN** each minute shows the rule's series beside its error rate and
  latencies


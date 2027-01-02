# postmortem-template Specification

## Purpose
What a postmortem says and in what order: Google's example postmortem, with
every fact computed from the incident's record by code and only the prose
written by the model, so a reader can trust each figure without checking it.
## Requirements
### Requirement: The document has one shape

A postmortem SHALL open with a header carrying the incident's full ID, its
title, and labelled rows in this order: **Incident**, the alert and the service
it fired on; **Date**, the window from onset to recovery; **Status**, draft or
final, with how many action items are done; **Written by**, the author and when
the document was composed; **First told**, where and when Argus first posted
about the incident, only where a post was accepted; and **Ended by**, who ended
the incident. The PDF SHALL group them instead: Incident, Date and Written by
under the title, and Status, First told and Ended by below the rule beneath it.
Its sections SHALL follow Google's example postmortem in this
order: Summary, Impact, Root cause and contributing factors, Hypotheses
considered, Trigger, Resolution, Detection, Action items, Lessons learned,
Timeline, What people told Argus,
Response effort, Supporting information, Review checklist. A section with
nothing to say SHALL say so rather than be left out, except What people told
Argus, which an incident nobody wrote in has none of.

#### Scenario: The header tells the two times apart
- **WHEN** a postmortem is shown
- **THEN** its header names the incident's ID, and labels the incident's window
  (Date) and the document's writing time (Written by) separately

#### Scenario: The sections arrive in order
- **WHEN** a postmortem is shown
- **THEN** its sections appear in the order above

### Requirement: Facts are written by code, prose by the model

The system SHALL compute from the incident's record, and never ask the model
for: every figure, the timeline, detection, trigger, hypotheses considered,
resolution, the action items the record implies, every action item's number,
the links, and the review checks. The model SHALL write only: the symptom the
title opens with; the two sentences of the summary only it can write - the
cause in plain words and what is still at risk - code writing the rest of the
summary from the record; the root cause; the causal chain, with what each step
ruled out; the contributing factors, each with what it would have changed had it
been otherwise; the action items it proposes and, where it is asked for them,
the item that stops the harm and the item to find out why a change put back did
not help; the assumptions it states; what each lead changed; the lessons
learned; and its yes-or-no answers to whether the chain reaches a cause beyond
the change that set the incident off, whether that cause rests on a reading of
the source nothing ran, and, where asked, whether the logs show the service
serving as before.

#### Scenario: A computed section is unchanged by the answer
- **GIVEN** an incident's record
- **WHEN** two different answers are submitted for it
- **THEN** both documents carry the same timeline, detection, trigger,
  hypotheses, resolution and figures

### Requirement: Impact is measured

Impact SHALL report the duration from onset to recovery, the peak error rate
and the customer loss estimate, each as the measurement already computed for
the postmortem, and each absent with its reason where it could not be measured.

#### Scenario: Impact reads the measurements
- **WHEN** a postmortem is written for an incident with a recorded onset and
  recovery
- **THEN** Impact's duration, peak error rate and loss are the measured ones

### Requirement: Detection says how long the alert took

Detection SHALL state the onset, when the alert fired, which rule fired, and
the gap between the two. Where no onset was recorded it SHALL say so and state
no gap.

#### Scenario: A measured gap
- **GIVEN** an onset at 14:03:00 and an alert at 14:05:40
- **WHEN** the postmortem is written
- **THEN** Detection says the alert fired 2 minutes 40 seconds later

#### Scenario: No onset, no gap
- **GIVEN** an incident with no recorded onset
- **WHEN** the postmortem is written
- **THEN** Detection says the onset is unknown and states no gap

### Requirement: The trigger is the change the confirmed cause blamed

Trigger SHALL name the change the confirmed candidate blamed - its subject,
the transition where one was recorded, and when the change was made where the
retrieved changes date it. Where nothing was confirmed and the leading
candidate was never tested, whatever kept it so - its action only recommended,
refused or never taken, none Argus can take answering it, or one taken and
watched to no verdict - and a change read made what it blames, Trigger SHALL
name that change, opening "Suspected, not confirmed:".
Where a confirmed candidate came to no change - none read to it or carrying it,
and no transition recorded - Trigger SHALL say why no change was matched to it:
from what was read or went unread, or from what it blames where that is the
reason. Otherwise Trigger SHALL say no trigger was
established. A revision synced again while it ran SHALL count once, and is dated by
the deployment that put it out: the sync after it changed nothing.
Where a confirmed rollback took away a deploy that made what the candidate
blames, Trigger SHALL name that deploy, whenever it was made and whichever
others made it too. Otherwise a deploy counts where it was made by the onset -
and, where the service's metrics stopped, where it was made by the alert: the
onset is then their last reading, which the deploy that stopped them came after,
and nothing made after the alert began what it reports. Where more than one that counts changed the file or the setting
blamed, Trigger SHALL name none of them as what set it off.

#### Scenario: The blamed revision was synced again before the onset
- **GIVEN** a confirmed candidate blaming a revision, or a file its diff changed, and
  that revision deployed by one person and synced again by another, both before the onset
- **WHEN** the postmortem is written
- **THEN** Trigger is dated by the first of the two, and names who made it

#### Scenario: A confirmed rollback says which deploy it was
- **GIVEN** a confirmed candidate blaming a file that two deploys changed, one
  before the onset and one after it, and a rollback that took the second away
- **WHEN** the postmortem is written
- **THEN** Trigger names the second

#### Scenario: The metrics stopped, and a deploy came after their last reading
- **GIVEN** metrics that stopped, a leading candidate never tested that blames a
  file, and one deploy that changed the file, made after the last reading and
  before the alert
- **WHEN** the postmortem is written
- **THEN** Trigger names that deploy, opening "Suspected, not confirmed:"

#### Scenario: The metrics stopped, and deploys before and after changed the file
- **GIVEN** metrics that stopped, and a confirmed candidate blaming a file that
  one deploy changed before the last reading and another between it and the
  alert, neither rolled back
- **WHEN** the postmortem is written
- **THEN** Trigger names neither as what set it off, and says both changed it

#### Scenario: The metrics stopped, and a person's fix came after the alert
- **GIVEN** metrics that stopped, a deploy made before the alert that changed the
  file blamed, and another made after the alert that changed it back
- **WHEN** the postmortem is written
- **THEN** Trigger names the first

#### Scenario: A confirmed flag change
- **GIVEN** a confirmed candidate blaming a flag that went from off to on
- **WHEN** the postmortem is written
- **THEN** Trigger names the flag, the transition, and the time the change was
  made

#### Scenario: An untested leader's change is suspected
- **GIVEN** an incident where nothing was confirmed, the leading candidate's
  test was only recommended, and a change read made what it blames
- **WHEN** the postmortem is written
- **THEN** Trigger names that change, opening "Suspected, not confirmed:"

#### Scenario: A confirmed cause that names no change
- **GIVEN** a confirmed candidate no change read could be matched to, and which
  records no transition
- **WHEN** the postmortem is written
- **THEN** Trigger says why no change was matched, and not that no trigger was
  established

#### Scenario: Nothing confirmed
- **GIVEN** an incident whose candidates were all refuted
- **WHEN** the postmortem is written
- **THEN** Trigger says no trigger was established

### Requirement: Resolution lists what was done, by whom

Resolution SHALL list every action taken, in order, with its time, the action
in the narration's words, who took it, whether it can be undone, and what it
came to, including whether it still stands - and, in its place among them,
every refusal to act, in the narration's words, with nothing to put back, as
not taken, and under no label, since no prose cites it as an action. A
refusal SHALL NOT be what the document says ended the incident: nothing was
done in it. A person's resolution SHALL appear
with their name, channel, time and note, read from the record when the
document is shown, since it can arrive after the document was written.

#### Scenario: An action Argus took
- **WHEN** Argus turned a flag off and the recovery was confirmed
- **THEN** Resolution lists it as Argus's, reversible, recovered and still in
  place

#### Scenario: A refusal to act
- **WHEN** the gate refused the one action that would answer the cause, since
  it would undo a change made on purpose
- **THEN** Resolution lists the refusal in its place among the actions, as not
  taken, and the head does not say it ended the incident

#### Scenario: A person resolved it afterwards
- **GIVEN** an escalated incident whose postmortem is written
- **WHEN** a person resolves it and the postmortem is shown
- **THEN** Resolution shows the person's resolution

### Requirement: Every step of the causal chain cites evidence

The prompt SHALL label each piece of evidence it hands the model (`E1`, `E2`,
...). Each step of the causal chain SHALL cite at least one label, and every
label cited SHALL be one the prompt gave. A step that does neither SHALL be a
fault put back to the model. The document SHALL store each step with the
evidence it cited, as the evidence read.

#### Scenario: A step citing nothing
- **WHEN** the model submits a chain step citing no evidence
- **THEN** the submission is refused, naming the step

#### Scenario: A step citing a label never given
- **WHEN** the model cites `E40` and the prompt gave thirty labels
- **THEN** the submission is refused, naming the label

### Requirement: Every contributing factor is answered by an action item

Each contributing factor SHALL name at least one action item by its number,
and every number named SHALL be an action item in the document. A factor that
does neither SHALL be a fault put back to the model.

#### Scenario: A factor nothing answers
- **WHEN** the model submits a contributing factor naming no action item
- **THEN** the submission is refused, naming the factor

### Requirement: Action items are numbered by code and never edited

Action items SHALL be numbered `AI-1`, `AI-2`, ... in this order: the items
the record implies - each action that brought recovery (mitigate, done, owned
by Argus); the proposed fix (open, tracked by its pull request); writing again a
fix that was written and not kept (open); opening as a pull request a fix
written and proposed nowhere, from the branch it is on, or writing it again
where it is on none (open); turning automatic sync back on, once for each
application an action left it off for (mitigate, open); seeing whether automatic
sync is off, once for each application an action may have left it off for and
nobody can say, and none is known to have (mitigate, open); asking whoever runs a
failed third-party service to restore it (mitigate, open); the action Argus
recommended and did not take (mitigate, open) - then the model's proposals,
then, where the model was asked for them, the item that stops the harm and the
item to find out why the change put back did not help - and after that one, a
process item of the document's own: that the Mitigator confirm from the
service's own logs that a change it made reached the service before judging
it. Each fix item SHALL be
typed prevent where the service is known back to normal, and mitigate where it
is not. Each SHALL carry a type from mitigate, prevent, detect and process.
An open item SHALL have no owner and no due date. Nothing in Argus edits an
action item after the document is written.

#### Scenario: The record's items come first
- **GIVEN** an incident with a confirmed flag revert, a draft pull request and
  two proposed items
- **WHEN** the postmortem is written
- **THEN** `AI-1` is the revert, done, owned by Argus; `AI-2` is reviewing the
  pull request, open; `AI-3` and `AI-4` are the proposals, open and unowned

### Requirement: Hypotheses considered come from the record

Hypotheses considered SHALL list every candidate the Investigator ranked, with
its confidence and whether it was confirmed, refuted or never tried, from the
record.

#### Scenario: A refuted candidate is listed
- **GIVEN** an incident with one confirmed and two refuted candidates
- **WHEN** the postmortem is written
- **THEN** all three are listed, each with its result

### Requirement: Lessons are learned in three lists

Lessons learned SHALL be three lists written by the model: what went well,
what went wrong, and where the incident got lucky. Each MAY be empty; each
SHALL be present.

#### Scenario: Nothing lucky
- **WHEN** the model submits an empty list for where the incident got lucky
- **THEN** the submission is accepted

### Requirement: The timeline is the narration with four markers

Timeline SHALL be the incident's narration, in order, in UTC, with four
markers placed by code: IMPACT BEGINS at the onset - METRICS STOP there
instead, where the metrics carry no minute from the onset on, since the onset
then dates the metrics stopping and not the service being hurt - DETECTED at the
alert, MITIGATION APPLIED on the line that took the first action whose recovery
was confirmed, and IMPACT ENDS where the service was back to normal - or, where
a person reported the end, on the line of their report. A marker whose time is
unknown SHALL be left out.

#### Scenario: All four markers
- **WHEN** a postmortem is written for an incident Argus mitigated
- **THEN** its timeline carries the four markers at those times

#### Scenario: An escalated incident has no MITIGATION APPLIED
- **WHEN** a postmortem is written for an incident nothing mitigated
- **THEN** its timeline carries no MITIGATION APPLIED marker

#### Scenario: Metrics that stop at the onset are marked as stopping
- **WHEN** a postmortem is written for an incident whose metrics carry no minute
  from the onset on
- **THEN** its timeline carries METRICS STOP at the onset, and no IMPACT BEGINS

### Requirement: Supporting information holds the links and the evidence

Supporting information SHALL be the document's last section before the review
checklist. It SHALL hold every link Argus records for the incident - its page,
its walk, the proposed fix - each with its full address; a count of the
evidence read; every change to production and every log message the model was
shown, each under the label it was shown by; and the assumptions.

#### Scenario: A proposed fix is linked
- **GIVEN** an incident with a draft pull request
- **WHEN** the postmortem is shown
- **THEN** Supporting information links it with its full address

#### Scenario: The changes and log messages read are listed
- **GIVEN** an incident whose walk read two changes to production and one log
  message
- **WHEN** the postmortem is shown
- **THEN** Supporting information lists `P1` and `P2` with what each change
  was, and the log message under its `G` label

### Requirement: Every label the prose may cite has a row

The document SHALL have a row for every label the model is shown and may
cite - a line of the narration, a change to production, a log message, a
candidate, an action, an action item and a lead - so that a citation of it in
the prose leads to that row, on the page and in the PDF.

#### Scenario: A change cited in the root cause
- **GIVEN** a postmortem whose root cause says "the deploy P2"
- **WHEN** the postmortem is shown
- **THEN** `P2` is a link to the row in Supporting information saying what
  that change was

#### Scenario: A lead cited in the lessons
- **GIVEN** a postmortem whose lessons cite `L1`
- **WHEN** the postmortem is shown
- **THEN** `L1` is a link to the first lead under What people told Argus

### Requirement: The review checklist separates what Argus checks from what people do

The review checklist SHALL hold Google's five review criteria. Three SHALL be
checked by code and shown as met or not: key incident data collected (a
timeline, and evidence cited at every chain step), impact assessed (duration
and loss, each measured or explained), and the root-cause analysis complete
(a chain of more than one step, every factor answered, a cause an action
confirmed, and the answer saying its chain reaches a cause beyond the change
that set the incident off). Each of the three SHALL instead be left for a
person, with the reason, where what is left is a person's next step: key data
where all it lacks is a window of metrics that came back empty; impact where
the loss is measured and the end nothing could measure; and the analysis where
its cause rests on a reading of the source nothing ran, or where nothing was
confirmed only because the leading candidate's test was refused at a boundary
of Argus's. Two - every action item owned and dated, and reviewed and shared -
SHALL be shown as left for a person, never as met or failed.

#### Scenario: A complete answer
- **WHEN** the answer passed every check, says its chain reaches a cause beyond
  the change that set the incident off, an action confirmed a cause, and every
  figure was measured
- **THEN** the three checks are met and the two are shown as left for a person

#### Scenario: A chain that stops at the change
- **WHEN** the answer says its chain does not reach beyond the change that set
  the incident off
- **THEN** the root-cause analysis is shown as not complete

#### Scenario: A cause resting on a reading nothing ran
- **WHEN** an answer otherwise complete says its cause rests on a reading of the
  source nothing ran
- **THEN** the root-cause analysis is shown as left for a person, with the
  reason, rather than as met

### Requirement: Money is shown to two decimal places

Every amount SHALL be shown to two decimal places with its currency, and SHALL
be stored at the precision it was computed to.

#### Scenario: A long decimal is rounded for show
- **GIVEN** a loss of 1736.68485900091116011163646 USD
- **WHEN** the postmortem is shown
- **THEN** it reads 1,736.68 USD

### Requirement: No pay-band figure appears in the document

No figure from which a pay band can be read SHALL appear in the document:
neither a band's endpoints nor any cost of the response. The postmortem SHALL
store no price of the response at all: the executive synopsis prices it, and
how - the working year and the band's midpoint - is stored there beside the
cost, never among the document's assumptions.

#### Scenario: A priced response
- **GIVEN** a responder priced at a band of 190000 to 250000 USD a year
- **WHEN** the postmortem is written and shown
- **THEN** neither endpoint, nor the range of the cost, nor how it was priced,
  appears in it


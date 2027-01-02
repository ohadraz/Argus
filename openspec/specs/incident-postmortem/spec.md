# incident-postmortem

## Purpose

Covers what the Postmortem Writer produces on a terminal transition: which
figures are measured, which are estimated and disclosed as such, that the
model supplies prose and never a number, and that the agent terminates even
when the document is incomplete.
## Requirements
### Requirement: A postmortem is written once, when the incident ends
The system SHALL write exactly one postmortem for an incident: on the transition
that ends it, for every ending the walk derives (mitigated, recommended,
escalated or disproven), and for a resolution a person reported while the walk
was still running or before it began. An incident that ends without a cause
SHALL still get a postmortem, because what was ruled out is what the next
responder needs. An incident whose alarm was disproven SHALL get one too: there,
what was ruled out is the alarm itself.

A resolution reported after the postmortem was written SHALL NOT produce a
second one.

A withdrawn incident is the exception and the only one. The walk does not
derive that ending. It leaves the graph at the next node boundary instead of
routing onwards, and the person who took the incident back is not waiting to be
told what Argus made of it.

#### Scenario: A resolved incident is written up
- **WHEN** an incident reaches its terminal transition having identified a
  cause
- **THEN** one postmortem row is written for that incident

#### Scenario: An escalated incident is written up
- **WHEN** an incident reaches its terminal transition without identifying a
  cause
- **THEN** one postmortem row is written, recording that no cause was
  identified rather than omitting the document

#### Scenario: A disproven incident is written up
- **WHEN** an incident reaches its terminal transition with its alarm disproven
- **THEN** one postmortem row is written, recording the condition the rule
  reported, what the judged signals held instead, and that the rule rather than
  the service is what to look at

#### Scenario: An incident a person resolved mid-walk is written up
- **WHEN** a person resolves an incident while its walk is running
- **THEN** one postmortem row is written for that incident

#### Scenario: A resolution after the write-up writes nothing more
- **GIVEN** an incident whose postmortem is written
- **WHEN** a person resolves it
- **THEN** no second postmortem row is written

### Requirement: Every reported figure is computed, never taken from the model
The system SHALL compute `engineer_minutes`, `tokens_spent` and
`customer_loss_estimate` from recorded data and
SHALL store those computed values. A number appearing in the model's prose
SHALL never be parsed back out and stored, even when the two disagree.

`engineer_minutes` SHALL be person-minutes as the on-call source reports them -
each responder's own acknowledgement to the end of the incident, summed -
rather than the incident's own length. An incident's length charges to a person
the time it spent waiting for one, and charges to one person the time two of
them spent.

The postmortem SHALL store those same minutes by title, in the order each title
first responded, and SHALL NOT price them: the executive synopsis prices them,
since the postmortem is read by the people it would price.

#### Scenario: Prose disagreeing with the computation does not change it
- **GIVEN** a computed loss estimate
- **WHEN** the model's summary states a different figure
- **THEN** the stored estimate is the computed one

#### Scenario: Tokens are counted from the replay log
- **WHEN** a postmortem is written for an incident
- **THEN** `tokens_spent` is the sum of the token usage reported by that
  incident's own recorded model calls

#### Scenario: The minutes are person-minutes from each acknowledgement
- **GIVEN** an incident two people acknowledged, some time after it began
- **WHEN** the postmortem is written
- **THEN** `engineer_minutes` is both of their spans added together, and not
  the incident's whole length

#### Scenario: The minutes are kept by title and never priced
- **GIVEN** an incident two people holding different titles responded to
- **WHEN** the postmortem is written
- **THEN** it stores each title's people and minutes, reads no pay band, and
  carries no cost

### Requirement: The loss estimate is measured revenue, not a modelled one
The system SHALL estimate customer loss as the revenue a calm period before the
incident predicts for a window of the incident's length, less the revenue
actually taken during the incident. Both terms SHALL be revenue the payment
provider reported over a window. No term of the estimate SHALL be supplied by
the model, and the estimate SHALL be stored alongside the assumptions it rests
on.

The incident SHALL be dated from its onset rather than from the alert that
announced it, so that minutes in which the service was already failing do not
enter the calm baseline. An incident with no recorded onset SHALL leave the
estimate absent with that reason recorded, rather than dated from the alert.

The estimate SHALL NOT be negative: a window in which more was taken than the
calm period predicted SHALL be reported as no measurable loss.

The estimate SHALL name the currency it is stated in. Where takings in another
currency were converted to reach it, the rate used and the date that rate was
fixed SHALL be recorded among the assumptions, and takings in a currency no
rate covered SHALL be excluded with that exclusion recorded - never converted
at a rate nothing published.

#### Scenario: A shop that took less than its calm period predicted has lost the difference
- **GIVEN** an incident during which the shop took less than the period before
  its onset predicts for a window of that length
- **WHEN** the estimate is computed
- **THEN** the estimate is the difference between the two

#### Scenario: A shop that took more lost nothing measurable
- **GIVEN** an incident during which the shop took more than the calm period
  predicted
- **WHEN** the estimate is computed
- **THEN** the estimate is zero rather than a negative amount

#### Scenario: An incident with no recorded onset is not dated from its alert
- **GIVEN** an incident for which no onset was recorded
- **WHEN** the estimate would be computed
- **THEN** no estimate is published, and the absence of an onset is recorded as
  the reason

#### Scenario: The assumptions are stored with the figure
- **WHEN** a loss estimate is stored
- **THEN** the assumptions it rests on are stored with it, naming at least the
  windows compared

#### Scenario: A converted figure discloses the rate it rests on
- **GIVEN** an incident during which the service was paid in a currency other
  than the one reported in
- **WHEN** the estimate is stored
- **THEN** the assumptions name the rate used and the date it was fixed

#### Scenario: A currency no rate covers is excluded rather than guessed at
- **GIVEN** takings in a currency the rate source publishes nothing for
- **WHEN** the estimate is computed
- **THEN** those takings are left out of it and the exclusion is recorded with
  the figure

### Requirement: An unavailable source leaves its figure absent, never zero
The system SHALL leave a figure absent when the data it needs could not be
read, and SHALL record why in the document's assumptions. An unreadable source
SHALL NOT be reported as a measured zero. An incident that nobody attended,
answered as such by a source that could be read, SHALL be reported as no
engagement rather than as an absence.

#### Scenario: No responder data means no engineer minutes
- **GIVEN** no source can say when a person engaged
- **WHEN** the postmortem is written
- **THEN** `engineer_minutes` is absent, and the assumptions say why

#### Scenario: An unattended incident reports no engagement rather than nothing
- **GIVEN** an on-call source that answers that nobody acknowledged the
  incident
- **WHEN** the postmortem is written
- **THEN** `engineer_minutes` is zero, and it is not recorded as an unreadable
  source

#### Scenario: An unreachable revenue source is not zero revenue
- **GIVEN** the revenue source cannot be read
- **WHEN** the postmortem is written
- **THEN** the loss estimate is absent rather than zero

### Requirement: Published prose may not name a figure the system did not compute
The system SHALL check every prose field of the answer - the summary, the root
cause, each chain step, each contributing factor, each proposed action item,
each lesson and each lead's effect - for figures it writes itself, and SHALL
treat each as a fault however it is written: in digits, in a run of number
words, or in one word that measures something ("twenty minutes", "tripled", "a
third"). Every figure the model is shown SHALL carry a name in braces after it,
and the prose SHALL state a figure by naming it, code writing the figure in as
the run measured it. A figure the incident never gave as one SHALL be named as
a working of two it did (`{back_to_normal - began}`), which code SHALL work out from
the two figures as the model was shown them, by their kinds. A working of kinds
that do not combine, one coming out below nothing, one dividing by nothing, and
a name the incident never gave SHALL be faults. A size said with no number in
it, a count of things, and a word mixing letters and digits SHALL NOT be. Prose
is published as written, so a written figure - repeated, rounded, or invented,
which the sentence cannot tell apart - would otherwise reach the reader least
able to check it.

#### Scenario: A summary writing an amount is challenged
- **GIVEN** an answer whose executive summary says the outage cost $1,200,000
- **WHEN** the document is assembled
- **THEN** the model is asked once more, and the amount is named as the reason

#### Scenario: A figure said in one word is challenged
- **WHEN** a summary says the service was broken for twenty minutes
- **THEN** the model is asked once more, and "twenty minutes" is named as the
  reason

#### Scenario: A figure named is written in as the run measured it
- **WHEN** a summary says the service was broken for `{duration}`
- **THEN** it is accepted without being sent back, and the published summary
  states the duration this run measured

#### Scenario: A working is worked out from the figures as shown
- **GIVEN** error rates shown as 1.2% before and 33.9% while broken
- **WHEN** a summary says they rose by `{errors_while_broken - errors_before}`
- **THEN** the published summary says they rose by 32.7 percentage points

#### Scenario: A working that makes no sense is challenged
- **WHEN** a summary asks for `{began + closed}`
- **THEN** the model is asked once more, naming the working and why two
  instants add to nothing

### Requirement: The metrics window covers the whole incident
The system SHALL read metrics for a window spanning the incident's own start
and end, rather than reusing what the investigation happened to read. The
investigation stops reading once it has a cause, so the recovery between the
mitigation and the end of the incident is not in what it stored.

#### Scenario: The window reaches the end of the incident
- **WHEN** the postmortem reads metrics
- **THEN** the window it requests ends no earlier than the incident's end

### Requirement: The document is checked, each fault sent back once, and then handed off regardless
An answer short of a field its tool requires SHALL be sent back once, saying
which, before any check reads it. The system SHALL check its own document for
leads the answer says nothing about, for chain steps that cite no evidence or a
label never given, for contributing factors no action item answers, and for
figures the prose may not name, and a turn that submitted no answer SHALL have
that for its one fault; an answer those checks pass SHALL be read by the grounding
judge, whose flags count as faults.
Where any are found it SHALL ask the model once more, naming them. Where the
second answer has faults the first was never told of - a fault being a check at
the place it names, so the same check at another step is a fault of its own -
it SHALL ask a third time, naming those; each fault is sent back once, save
that where the second answer made no call the third ask starts again from the
opening and names the first answer's faults again beside the new ones. There
SHALL be no further attempt. Whatever is kept SHALL be written, with the review
checklist recording what the checks found it fell short of; the grounding
judge's flags on the answer kept SHALL be logged, and said in the review as
doubts for a person to settle, never as faults the checks found. Where the judge
was asked to read the answer kept and did not answer, the review SHALL say so and
SHALL NOT mark the analysis complete. Where the answer kept still has faults the
checks found, the judge is never asked to read it, and the review SHALL say so.
Where the asking stopped short after the
judge flagged the answer kept, the review SHALL name each claim it flagged. A kept
answer whose causal chain has four or more steps SHALL be put to the model once
more for the order of its steps, and nothing else - save where
the asking stopped short, the model not answering, out of reach or its request
rejected, where the chain is kept as written. The document SHALL then be handed
to the Communicator for delivery: the Postmortem Writer SHALL produce the
document and SHALL NOT send it anywhere, so that what a postmortem says and
where it is read stay separate concerns.

#### Scenario: A complete document is written without a second attempt
- **WHEN** the first answer passes every check, and the judge flags nothing
- **THEN** the document is written with the review checks met, and the model
  is not asked for a second answer

#### Scenario: A judge that did not answer leaves the analysis to a person
- **GIVEN** an answer every check passes, and an analysis otherwise complete
- **WHEN** the grounding judge asked to read it does not answer
- **THEN** the document is written, the analysis is left for a person rather
  than marked complete, and the review says the judge did not answer

#### Scenario: An answer kept with faults says no judge read it
- **GIVEN** an answer the checks still find a fault in, kept as the last
- **WHEN** the review of the document is written
- **THEN** the analysis is not met, and the review says the judge was not asked
  to read an answer with faults

#### Scenario: A flagged claim never corrected is named where the asking stopped
- **GIVEN** an answer the grounding judge flagged a claim of
- **WHEN** the claim is sent back and the model does not answer, is out of reach
  or its request is rejected
- **THEN** the flagged answer is written, and the review says why the asking
  stopped and names the claim

#### Scenario: A second faulty answer is still written
- **GIVEN** a first answer with a chain step citing nothing
- **WHEN** the second answer still has one, at the same step
- **THEN** the document is written with what is present, and the review
  checklist shows the root-cause analysis as not complete, with no third
  attempt

#### Scenario: A fault the second answer introduced is sent back once
- **GIVEN** a first answer with a chain step citing nothing
- **WHEN** the second answer fixes it and says nothing about a lead the first
  answered
- **THEN** the model is asked a third time, naming the lead, and the third answer
  is written whatever it holds

#### Scenario: A turn that submits nothing is told that and no more
- **GIVEN** an incident people wrote about
- **WHEN** the first turn answers in prose, submitting no document
- **THEN** the model is asked again and told it submitted nothing, and no field
  or lead is named as missing

#### Scenario: The written document is handed over for delivery
- **GIVEN** a written postmortem
- **WHEN** the incident ends
- **THEN** the Communicator delivers that document, and the Postmortem Writer
  makes no call to any destination

### Requirement: A disproven incident's document reports no impact rather than an absent one

The system SHALL report every computed figure on a disproven incident's
postmortem as the measurement it is, and SHALL NOT leave a figure absent on the
ground that nothing happened. A window with no departure has a loss estimate of
zero because it was measured at zero, and a document that omitted it would read
as one whose source was unavailable.

#### Scenario: A measured zero is stated as zero
- **WHEN** a postmortem is written for a disproven incident
- **THEN** its loss estimate is the figure computed from a window with no
  departure, and is not omitted

### Requirement: An incident closed with its metrics still missing says so

The document SHALL say, where the metrics carry no minute at or after the
incident's onset when the postmortem is written, that the metrics stop at the
onset and had not resumed by the close, from which minute, and that the duration
is how long they had been missing by then - not a stretch the service is known
to have spent broken, since its logs and its takings may cover it. The money is
measured by the party that took it and is unaffected. It SHALL NOT present the
collected window as the incident's duration.

#### Scenario: An incident whose metrics never resumed is written up as such
- **GIVEN** an incident whose metrics stop at the onset and have not resumed when
  it ends
- **WHEN** the postmortem is written
- **THEN** it states that the metrics had not resumed by the close and names the
  minute they stopped

#### Scenario: A restored incident carries no such statement
- **GIVEN** an incident whose metrics resumed before it ended
- **WHEN** the postmortem is written
- **THEN** no statement of an unrestored sight appears

### Requirement: The paging rule's series is reported beside the error rate
Where the incident's metrics carry the paging rule's series, the postmortem SHALL
report that series' level before the onset, its mean while broken and its worst
in the direction its rule calls worse, computed from the metrics as every other
figure is, beside the error rate. Where they carry none, no such figure SHALL be
reported, rather than one of zero.

#### Scenario: A quality incident reports the quality series
- **GIVEN** an incident whose rule's series fell from about 0.95 to about 0.4
  while the error rate never moved
- **WHEN** the postmortem is written
- **THEN** it reports the series' baseline, its mean while broken and its lowest
  value, and the error rate as it was

#### Scenario: An incident with no rule's series reports none
- **GIVEN** an incident whose alert named no rule
- **WHEN** the postmortem is written
- **THEN** no rule-series figure appears in it

### Requirement: The document says what people told Argus

The system SHALL report, for every lead written in the incident's thread, who
wrote it - by the name the chat platform gives them, or by its id for them
where it gives none - their words, the standing the Investigator gave it and its reason, or
that it was never weighed, all taken from the incident record. The model SHALL
say, for each lead, in one sentence, whether it changed what was done. A
submission that leaves a lead without that sentence SHALL be refused, as a
missing field is. An incident with no leads SHALL report none, and the model
SHALL be asked for nothing about them.

#### Scenario: A lead that was acted on

- **GIVEN** an incident whose first action was on a change a lead named, the
  lead weighed supported
- **WHEN** the postmortem is written
- **THEN** it names the person, quotes the lead, gives its standing and reason,
  and says whether the lead changed what was done

#### Scenario: A lead left out

- **GIVEN** an incident with two leads
- **WHEN** the model submits a document that says what one of them changed
- **THEN** the submission is refused, naming the lead left out

#### Scenario: No leads

- **GIVEN** an incident nobody wrote a lead in
- **WHEN** the postmortem is written
- **THEN** the document has no leads, and the submission is not refused for
  having none


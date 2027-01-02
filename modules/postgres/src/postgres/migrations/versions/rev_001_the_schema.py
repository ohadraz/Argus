"""The schema, as one statement of what the database holds.

Every table Argus has, created from nothing. There is no revision before this
one and, until a column has to be added to a database somebody minds losing,
there is none after it either: a development stack applies it by dropping the
schema first (`python -m apps.schema --destroy`), so this is what a database
is. A change to the shape is a change to *this* file, written as though the
schema had always said it - which is a licence that lasts exactly as long as no
deployment outlives a restart. A deployment that keeps its data applies the
chain without the drop, and an edit to this file made after that database
reached `001` never reaches it: the licence ends at the first such deployment.

The alters, when they come, come as 002. Editing a revision that has run
somewhere it cannot be dropped is how a history stops describing any real
database.

The words the code also spells - how far an action got, what putting it back
did, which names an incident shares, which statuses end one, which run state a write needs, what a
worker's connection is called and where its fence is said, the code a lost run
is refused with - are spliced in from the code's own constants rather than
written out again, so the two cannot drift apart while this file is the whole
chain. That is a convenience of the licence above and ends with it: the change
that adds `002` writes this file's spliced values back as the literals they
render to, because a revision that has run somewhere must keep saying what it
said, whatever the code's constants come to say. A value that changes after
that gets a revision of its own.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from typing import Final

from alembic import op
from core.models import (
    ALERT_FIRING,
    CHAT_THREAD,
    NOTIFICATION_KEY,
    ON_CALL_INCIDENT,
    IncidentStatus,
)
from postgres.fencing import A_WORKER, THE_FENCE
from postgres.roles import ProcessRole
from postgres.run_state import RunState
from postgres.store import RUN_LOST_SQLSTATE

revision: str = "001"
down_revision: str | None = None
branch_labels: None = None
depends_on: None = None

_DDL_AS_WRITTEN: Final = """
CREATE TABLE IF NOT EXISTS incident (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    -- The alert the incident was opened for, as its model dumps it, and the
    -- shape it was dumped in (core.stored): a reader brings an older one up
    -- before it reads it, and waits for a newer one rather than guess at it.
    -- No default, so every writer says which shape it wrote.
    alert_payload JSONB NOT NULL,
    shape SMALLINT NOT NULL,
    -- The two things about the alert an incident is looked up by, in columns
    -- of their own: no statement names a field of a model's dump, which a
    -- shape changing would leave the statement matching nothing.
    alert_rule TEXT,
    alert_service TEXT NOT NULL,
    -- How soon the incident is walked against the others waiting, the lowest
    -- first, in a column of its own for the same reason: the queue orders by it.
    -- Defaulted to what an alert that names no severity is (core.models.Urgency).
    urgency SMALLINT NOT NULL DEFAULT 2,
    status TEXT NOT NULL,
    -- The newest shape a worker has walked the incident in: the one its
    -- release saves a walk's state in (the orchestrator's WALK_STATE_SHAPE).
    -- Raised before the walk does anything and never lowered, so a worker of
    -- an older release leaves the walk be from the moment a newer one took it
    -- up, whether or not that one got as far as saving it. Defaulted: an
    -- incident nobody has walked is any release's to walk.
    walk_shape SMALLINT NOT NULL DEFAULT 1,
    -- The moment of the event that opens the incident's account, and no
    -- default: stamped by the database's own clock, the row and the account
    -- would disagree about when the incident began.
    created_at TIMESTAMPTZ NOT NULL,
    -- When the incident stopped being one, stamped on the transition that
    -- ended it. Null while it is still being worked - which `fixing` is,
    -- however terminal it reads. How long an incident lasted is reported
    -- rather than derived, because deriving it from the last row written
    -- would make it an accident of what happened to be logged last.
    ended_at TIMESTAMPTZ,
    -- The trace the alert arrived in, as the propagator wrote it (W3C
    -- `traceparent` and its company). Every walk, unwind and withdrawal of
    -- the incident continues it, so the incident is one trace from the alert
    -- on. Empty where the incident was started outside any trace.
    trace_context JSONB NOT NULL DEFAULT '{}'
);

-- What the history asks for, every two seconds a screen shows it: the newest
-- page. By id where two opened in one moment, as the pages are cut.
CREATE INDEX IF NOT EXISTS incident_newest_first_idx ON incident (created_at DESC, id DESC);

-- The few incidents that are not over, among all there have been: what a live page asks
-- for every two seconds, and what an alert that arrives looks for to join.
CREATE INDEX IF NOT EXISTS incident_unfinished_idx ON incident (alert_service, created_at DESC)
    WHERE status NOT IN (@@STATUSES_THAT_END_AN_INCIDENT@@);

-- An alert of another rule that fired for an incident's service while the incident
-- was going on. One fault is often seen by several rules, and each alert opening an
-- incident of its own would be the one fault investigated several times. Kept with the
-- incident until the incident's run settles, which is when its rule is asked: the alert
-- of a rule that stopped goes with the incident, and one that still fires is taken up by
-- another.
CREATE TABLE IF NOT EXISTS joined_alert (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    incident_id UUID NOT NULL REFERENCES incident(id),
    -- In a column of its own for the reason an incident's rule is, and because the
    -- rule can then be named where the alert cannot be read. Never null: an alert
    -- naming no rule has nothing to be asked by, and opens its own incident.
    alert_rule TEXT NOT NULL,
    -- The rule's newest alert, and the shape it was written in (core.stored): one that
    -- fires again takes the place of the one kept.
    alert_payload JSONB NOT NULL,
    shape SMALLINT NOT NULL,
    -- When the rule first joined, and when the alert now kept arrived - which is what
    -- tells one that came after its rule was asked from the one that was asked about.
    joined_at TIMESTAMPTZ NOT NULL,
    received_at TIMESTAMPTZ NOT NULL,
    -- When what became of it was decided, with the incident's run. NULL until then,
    -- however the incident stands: while it is, the rule firing again is kept here.
    settled_at TIMESTAMPTZ,
    -- The incident that goes on with it, NULL where none does.
    taken_up_by UUID REFERENCES incident(id),
    CONSTRAINT joined_alert_taken_up_once_settled CHECK (
        taken_up_by IS NULL OR settled_at IS NOT NULL
    )
);

-- One alert kept for a rule at a time, which is what an alert that arrives looks for
-- and what a settling reads.
CREATE UNIQUE INDEX IF NOT EXISTS joined_alert_unsettled_idx
    ON joined_alert (incident_id, alert_rule)
    WHERE settled_at IS NULL;

-- `id` keeps its default for hand-written rows, but the application supplies
-- one: identity belongs to the entity, not to the table (core.ids).
CREATE TABLE IF NOT EXISTS hypothesis (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    incident_id UUID NOT NULL REFERENCES incident(id),
    failure_mode TEXT,
    -- Required, because a candidate with no sentence saying what it is
    -- cannot be read by anybody: the page lists it, the write-up quotes
    -- it, and the model that formed it always says one. Every writer sets
    -- it today - this is the database agreeing rather than hoping.
    summary TEXT NOT NULL,
    supporting_evidence JSONB NOT NULL DEFAULT '[]'::jsonb,
    -- The shape `supporting_evidence` was written in (core.stored). No
    -- default, so every writer says which shape it wrote.
    shape SMALLINT NOT NULL,
    tested BOOLEAN NOT NULL DEFAULT false,
    result TEXT,
    confidence FLOAT,
    -- What the named cause is about - for a flag toggle, the flag itself.
    -- Nullable: not every cause names something this system can identify.
    subject TEXT,
    -- The two ends of the change blamed on that subject - `off` and `on` for a
    -- flag, two versions for a deployment. Both null together: not every cause
    -- is a move from one state to another, and half a transition is a position.
    from_state TEXT,
    to_state TEXT,
    -- The service the fault is in, where that is not the service the alert
    -- named. An address rather than a description, which is exactly why it is
    -- not `subject`: a mitigation is addressed to this. Nullable, and null for
    -- every cause that is about the alerting service itself.
    faulting_service TEXT,
    -- Where this hypothesis came in its investigation's ordering, best first.
    -- Defaulted rather than nullable: every hypothesis has a rank, and a row
    -- that does not say otherwise is first.
    rank INTEGER NOT NULL DEFAULT 1,
    -- Which candidate of the incident this is, counted across its rounds in
    -- the order they were formed - the number every telling says it by.
    -- Defaulted as the rank is: a row that does not say otherwise is first.
    number INTEGER NOT NULL DEFAULT 1,
    -- The step of the walk that formed it (`IncidentState.steps`): a step run
    -- again from its checkpoint discards by it the candidates the interrupted
    -- step formed. The walk's writer refuses a candidate with none; NULL here
    -- is a row written outside a walk.
    walk_step INTEGER,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS hypothesis_walk_step_idx ON hypothesis (incident_id, walk_step);

-- One row per action, written before the action is taken rather than after:
-- the insert is what claims the right to take it. The unique index below is
-- therefore the guard against a resumed walk acting twice - a second insert
-- for the same candidate writes nothing, and writing nothing is how the walk
-- that lost learns the action is already somebody's.
CREATE TABLE IF NOT EXISTS action (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    incident_id UUID NOT NULL REFERENCES incident(id),
    -- The candidate this action was taken for. Nullable because not every
    -- action need have one, never because the association is optional where it
    -- exists: an action taken on a hypothesis and not naming it leaves a reader
    -- to guess which candidate it belonged to by matching the flag the two
    -- happen to mention - which is only ever right because the walk refuses to
    -- take one action on one subject twice, a rule about retrying rather than
    -- about identity.
    hypothesis_id UUID REFERENCES hypothesis(id),
    -- Required for the same reason: the claim is written by a caller
    -- holding an action it is about to take, so the kind is never in
    -- doubt. `subject` below is the opposite case and stays nullable - a
    -- candidate naming no subject is a real candidate.
    type TEXT NOT NULL,
    subject TEXT,
    -- What the subject is a name in (the kind's `platform`): a flag and an
    -- application can be called alike, and only a change in the same realm is
    -- a change to the same thing. NULL exactly where `subject` is, which the
    -- check below holds.
    realm TEXT,
    -- Whose the subject is, where its name alone does not say: a provider keeps
    -- each service's flags apart, so two services may each have one of a name.
    -- NULL where the name says all there is.
    subject_of TEXT,
    -- Whether an action of this kind leaves a change behind that could be
    -- put back. Not what admitted it: that is membership of the closed set
    -- of generic mitigations (§13), which is decided before the row exists
    -- and is a property of the kind the `type` column already names. This is
    -- what tells a NULL `undo_descriptor` below apart from a change nobody
    -- accounted for - a restart leaves nothing to restore, and a flag revert
    -- that recorded nothing is a write whose fate is unknown. Written from
    -- the kind by the claim alone (`leaves_something_to_put_back`), and the
    -- one place every reader asks: a kind whose answer changes ships a
    -- revision that rewrites it for that kind's rows.
    has_a_way_back BOOLEAN NOT NULL,
    -- The change the claim was taken to make (`UndoDescriptor`'s shape),
    -- worked out before it: what the write compares the estate with, and what
    -- a resumed walk asks the estate about. Written with the claim and by
    -- nothing after, and never into `undo_descriptor` below, which says
    -- something of Argus's is out there. NULL for a kind that plans nothing.
    plan JSONB,
    -- The shape `plan` was written in (core.stored), written with it - by the
    -- claim, or by the resumed walk that plans a claim written with none.
    -- NULL exactly where `plan` is.
    plan_shape SMALLINT,
    -- When the platform said what `plan` was worked out from, on the
    -- platform's own clock - what a resumed walk asks its record whether
    -- anything landed after. NULL exactly where `plan` is, which the check
    -- below holds.
    since TIMESTAMPTZ,
    undo_descriptor JSONB,
    -- The shape `undo_descriptor` was written in, written with it. Its own
    -- rather than `plan_shape`, because the two are written at different
    -- moments, and during an upgrade by different releases. NULL exactly where
    -- `undo_descriptor` is.
    undo_shape SMALLINT,
    outcome TEXT,
    -- How far the action got (`ActionProgress`): `claimed` from the claim on;
    -- `performed` the moment the change is made, before the wait and so
    -- before any verdict, with `undo_descriptor` and `performed_at` written
    -- beside it; `putting-back` once the wait has refuted a change that left
    -- something to put back, with `put_back_because` written beside it, before
    -- the walk's own put-back is attempted - a completed row still here is one
    -- whose put-back never ran; `not-performed` where the attempt ended
    -- before the action itself was done - a platform that did not answer, an
    -- action with nowhere left to go, an incident a person ended first, a
    -- write that raised - though it may have changed something on the way,
    -- which `undo_descriptor` carries where Argus knows what was left;
    -- `unknown` for a claim no walk will ever answer. The candidate the row
    -- names was tried only where this is `performed` or `putting-back`, and
    -- no verdict says it: a stop is the word for an ending before the write
    -- and for one during the wait.
    progress TEXT NOT NULL,
    -- When the walk recorded the change made, on the walk's clock: what a
    -- resumed walk dates the action by where the walk that announced it is
    -- gone. NULL until then, and where a resumed walk only learnt it landed.
    performed_at TIMESTAMPTZ,
    -- What the wait found that left the change owing its put-back, in the
    -- wait's own words. Written with `putting-back`, never cleared.
    put_back_because TEXT,
    -- Whether `undo_descriptor` is the whole of what the attempt left behind -
    -- nothing, where it is NULL. False from the claim, since a worker that
    -- stopped after it may have made the change; true for a change made, and
    -- for every ending before any change was asked for. What tells a refusal
    -- that changed nothing from one whose change request's answer was lost:
    -- both are `not-performed`, both may carry no descriptor, and only the first
    -- may be written up as having changed nothing.
    left_behind_known BOOLEAN NOT NULL DEFAULT false,
    -- What putting the change back did (`Undone`) - the walk's own undo after
    -- a refutation, or the cleanup after the incident: `restored`;
    -- `left-as-found` where the subject was changed since Argus set it - or,
    -- for a change nobody can account for, since Argus planned it, and by whom
    -- is not always known; `left-standing` where it was and the reconciliation
    -- Argus suspended still stands, since resuming it would overwrite what was
    -- found;
    -- `not-established` where what it holds could not be read; `no-undo-was-owed`
    -- for a change nothing puts back, and for one asked after and not there -
    -- a flag's may have been made and put back before it was asked after. NULL
    -- where nothing attempted an undo. The cleanup puts back NULL and
    -- `not-established`, passes over the rest, and writes here what it did.
    undone TEXT,
    -- Whether that putting back left the reconciliation Argus suspended as
    -- Argus found it, true also where reconciliation was off and left off.
    -- Beside `undone` because `not-established` is either half of a put-back
    -- failing, and only this says which remains. NULL where nobody answered:
    -- nothing put back, a kind that suspends no reconciliation, an undo that
    -- raised - read as a reconciliation Argus stopped still stopped. A true is
    -- never taken back: no put-back suspends reconciliation, so a later false
    -- says only that that pass resumed nothing.
    reconciliation_put_back BOOLEAN,
    -- When the claim was written, on the walk's clock: no default, because the
    -- database's is a clock nothing else in the incident is dated by. Before
    -- the action, not at it - a reader dating the action reads its
    -- announcement, and this only where there is none.
    taken_at TIMESTAMPTZ NOT NULL,
    -- When the change stopped being open on its subject for a reason its own
    -- columns cannot show: its run settled with nothing of a kind with no way
    -- back still in flight, its incident was withdrawn and its run settled
    -- after the unwind, or a person resolved its incident. NULL until then.
    open_until TIMESTAMPTZ,
    -- Whether the change may still stand on its subject - in flight, made,
    -- owed back, unaccounted for, confirmed and left in place, left beside
    -- somebody's change, or never performed, unless known to have left
    -- nothing. Not where it was put back, left as found, owed nothing back, or
    -- never performed and known to have left nothing; and a kind with no way
    -- back (a restart, a discard) leaves nothing standing, so it is open only
    -- while in flight. One open change per subject is what keeps two
    -- incidents from undoing each other (the index below). The spellings are
    -- `Undone`'s and `ActionProgress`'s.
    open_on_subject BOOLEAN GENERATED ALWAYS AS (
        open_until IS NULL
        AND CASE
            WHEN NOT has_a_way_back
                THEN outcome IS NULL AND progress IN (@@CHANGE_IN_FLIGHT@@)
            ELSE COALESCE(undone NOT IN (@@NO_LONGER_STANDING@@),
                          true)
                 AND NOT (progress = @@NOT_PERFORMED@@ AND left_behind_known
                          AND undo_descriptor IS NULL)
        END
    ) STORED,
    -- A subject is a name in a realm: one without the other names nothing.
    CONSTRAINT action_subject_has_a_realm CHECK ((subject IS NULL) = (realm IS NULL)),
    -- A plan and the moment it was read at are one fact in two columns: a
    -- plan nobody can date cannot be asked whether anything landed after it,
    -- and a moment with no plan dates nothing.
    CONSTRAINT action_plan_is_dated CHECK ((plan IS NULL) = (since IS NULL)),
    -- A dump with no shape cannot be brought up to date, and a shape with no
    -- dump describes nothing.
    CONSTRAINT action_plan_has_a_shape CHECK ((plan IS NULL) = (plan_shape IS NULL)),
    CONSTRAINT action_undo_has_a_shape CHECK (
        (undo_descriptor IS NULL) = (undo_shape IS NULL)
    ),
    -- A change owed back says why, and what puts it back: one with neither is
    -- a row nothing could resume the put-back from.
    CONSTRAINT action_owed_back_says_why CHECK (
        progress <> @@PUTTING_BACK@@
        OR (put_back_because IS NOT NULL AND undo_descriptor IS NOT NULL)
    )
);

-- What makes one action one action. A partial index rather than a table
-- constraint, because the insert that claims a candidate names the same
-- predicate in its `ON CONFLICT ... WHERE hypothesis_id IS NOT NULL` arbiter,
-- and that only infers a partial index. It says the same thing either way:
-- two actions belonging to no candidate are two actions, where two claiming
-- the same candidate are one attempt written twice.
CREATE UNIQUE INDEX IF NOT EXISTS action_once_per_candidate_idx
    ON action (incident_id, hypothesis_id)
    WHERE hypothesis_id IS NOT NULL;

-- One open change per subject, across incidents. Two changes open on one
-- subject undo each other: one's put-back takes the other's away, and one's
-- wait measures the other's change. So the claim that would open a second is
-- refused here, by the database, as a second claim on one candidate is above.
-- A NULL subject names nothing, and never conflicts. Whose the subject is counts as
-- part of it, and none said is as good as one said: two changes that both name
-- nobody are to one thing.
CREATE UNIQUE INDEX IF NOT EXISTS action_open_once_per_subject_idx
    ON action (realm, subject, COALESCE(subject_of, ''))
    WHERE open_on_subject;

-- What Argus did, as it did it (spec §4 principle 8) - the account beside the
-- conclusions the other tables hold, and the only one there is. Append-only: a
-- line of the story is never amended, because an account that can be edited
-- afterwards is not one.
--
-- `seq` orders it rather than `at`. Two events can share a moment to the
-- microsecond, and "the order they were published in" is a promise the
-- narration rests on, so it is kept by the sequence the rows were written in
-- rather than by a clock that can tie.
--
-- The event is stored whole in `payload`, and `kind` beside it is what a
-- reader discriminates on. The columns are not a second copy to keep in step -
-- they are what the table is queried by.
--
-- One exception to append-only, and it is not an amendment: a step of the
-- walk run again from its checkpoint discards, by `walk_step`, what it is about
-- to say again. A change an attempt made, the looks it took and the verdict it
-- reached are not said again, and stand.
CREATE TABLE IF NOT EXISTS incident_event (
    seq BIGSERIAL PRIMARY KEY,
    id UUID NOT NULL UNIQUE,
    incident_id UUID NOT NULL REFERENCES incident(id),
    kind TEXT NOT NULL,
    at TIMESTAMPTZ NOT NULL,
    -- The shape `payload` was written in, as its kind was then (core.stored).
    -- No default, so every writer says which shape it wrote.
    shape SMALLINT NOT NULL,
    payload JSONB NOT NULL,
    -- The minute of a verdict an unanswered look was taken for, in a column of
    -- its own for the reason an incident's rule is: a step run again keeps such
    -- a line, and finds it by this. NULL for every other.
    minute_judged TEXT,
    -- The step of the walk that said it (`IncidentState.steps`). NULL for a
    -- line said outside any step - intake, a person's words and endings, the
    -- worker escalating a walk that stopped - which no step run again takes
    -- back.
    walk_step INTEGER
);

CREATE INDEX IF NOT EXISTS incident_event_walk_step_idx
    ON incident_event (incident_id, walk_step);

-- Every call Argus made out of its own process, kept so a run can be
-- re-examined without making them again (spec §4 principle 6, §11.1).
--
-- Not incident state and not narration. The domain tables hold what Argus
-- concluded and `incident_event` holds the account a human reads; this holds
-- the calls themselves, at a granularity nobody reads for pleasure - one row
-- per model completion, tool call or lookup of a source, with both payloads
-- whole but for a lookup's answer, which may be summed. That is what lets the
-- eval harness re-score a benchmark run offline instead of paying for it twice.
--
-- `seq` for the same reason `incident_event` has one: two calls can share a
-- timestamp to the microsecond, and the order they were made in is the only
-- thing that makes a conversation readable back.
--
-- Written by the process that made the call, never by an MCP server - the
-- servers stay pure, as spec §13's boundary requires.
--
-- No cost column. No API returns a price, so any figure here would come from a
-- rate card copied into this repo: right until the vendor moves it, silently
-- wrong after, and wrong in a column somebody would later sum with confidence.
-- The token counts are inside `response`, where they are what the model
-- actually reported, and pricing them is the reader's job at the rate of the
-- day they ask.
--
-- No duration column either. A replay stands in for a call rather than
-- re-timing it; how long a call took is telemetry, carried by its span.
CREATE TABLE IF NOT EXISTS replay_log (
    seq BIGSERIAL PRIMARY KEY,
    id UUID NOT NULL UNIQUE,
    incident_id UUID NOT NULL REFERENCES incident(id),
    call_type TEXT NOT NULL,
    target TEXT NOT NULL,
    -- The shape both payloads were written in (core.stored). No default, so
    -- every writer says which shape it wrote.
    shape SMALLINT NOT NULL,
    request JSONB NOT NULL,
    response JSONB NOT NULL,
    -- What a model read and wrote for this call, in columns of their own for the
    -- reason an incident's rule is: what an incident spent is summed over them.
    -- NULL for a call to anything else, and for one that failed before the model
    -- could say.
    input_tokens BIGINT,
    output_tokens BIGINT,
    at TIMESTAMPTZ NOT NULL
);

-- One incident's calls, out of every call there has been.
CREATE INDEX IF NOT EXISTS replay_log_incident_idx ON replay_log (incident_id);

CREATE TABLE IF NOT EXISTS postmortem (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    -- One write-up per incident: a postmortem step run again writes over the
    -- interrupted one's rather than beside it.
    incident_id UUID NOT NULL UNIQUE REFERENCES incident(id),
    -- The shape the document's columns were written in (core.stored), all of
    -- them together: a step from one shape to the next may move a field from
    -- one column to another. No default, so every writer says which shape it
    -- wrote.
    shape SMALLINT NOT NULL,
    root_cause TEXT,
    cause_in_plain_words TEXT,
    symptom TEXT,
    -- Three figures rather than one blob, and three rather than two: what the
    -- incident cost the business, what it cost the humans, and what it cost
    -- Argus are different quantities in different units, measured by different
    -- means. The first two are estimates and carry their assumptions; the
    -- minutes and the tokens are measurements (spec §21.3).
    --
    -- Columns because the eval tier aggregates them - tokens across a
    -- benchmark run, minutes across a quarter - and a JSON blob would mean
    -- re-deriving that at query time, which is the same reason the tables
    -- beside this one are structured.
    --
    -- All nullable: a postmortem written before anyone recorded how long they
    -- spent is still a postmortem, and a zero would claim nobody spent
    -- anything.
    customer_loss_estimate NUMERIC,
    -- The currency that figure is in, stored beside it rather than read from
    -- configuration. The reporting currency is a setting, and a page that
    -- looked it up when it rendered would relabel every figure ever written
    -- the day somebody changed it.
    estimate_currency TEXT,
    -- Person-minutes, and the people they were spread across. Both, because
    -- one number cannot say the difference between a night one engineer lost
    -- and an hour four of them lost together - and because the eval tier
    -- (spec §21) will aggregate responders as readily as it aggregates
    -- minutes.
    engineer_minutes INTEGER,
    responders INTEGER,
    -- Whether a page went out at all, null where nobody could say: no
    -- responders is both a page nobody acknowledged and no page.
    paged BOOLEAN,
    -- How many other incidents that page was also about, whose minutes these
    -- are as well.
    shared_with INTEGER NOT NULL DEFAULT 0,
    -- What those responders were called by their profession, never who they
    -- were. A list rather than a column apiece: it is read whole, by a page
    -- that prints it, and nothing aggregates across titles.
    --
    -- Never null. An empty list says the question was answered and the answer
    -- was none - that the source could say how many responded and not what any
    -- of them was called - which is a different fact from not having asked, and
    -- null would collapse the two.
    responder_titles JSONB NOT NULL DEFAULT '[]'::jsonb,
    -- The same response held by title - how many held each and their minutes -
    -- in the order each title first responded, for the executive synopsis to
    -- price: a band prices a title, and a total across titles cannot be
    -- priced. Never priced here, because the postmortem says nothing of pay -
    -- its readers are the people it would price. Never null, for the reason
    -- `responder_titles` is not.
    minutes_by_title JSONB NOT NULL DEFAULT '[]'::jsonb,
    tokens_spent INTEGER,
    -- Never null, for the reason `responder_titles` is not: a document that
    -- rested on nothing worth disclosing discloses nothing, and that is an
    -- answer. Every absent figure above is explained by a line in here, so a
    -- null list would be the one place the explanations could go missing
    -- without the figures doing so.
    assumptions JSONB NOT NULL DEFAULT '[]'::jsonb,
    -- Where the permanent fix can be read, for the incidents that produced
    -- one. Stored rather than left to the summary's prose: the address is what
    -- a reader of this document goes on to open, and a well-written summary is
    -- free not to mention it.
    --
    -- Whole rather than a URL column, because a pull request is read as one
    -- thing - the number names it in conversation, the address opens it - and
    -- splitting it here would let a row carry half of one.
    --
    -- Null for the ordinary ending, where a flag went back and there was
    -- nothing in the code to change: an empty object would read as a proposal
    -- whose address went missing.
    pull_request JSONB,
    -- What Argus worked out to do, declined to do, and is handing to a person.
    -- Stored for the reason the proposal above is, and with more at stake: a
    -- document that loses a link still describes an incident somebody can act
    -- on, where one that loses this describes an incident as over while the
    -- cause is still live.
    --
    -- Text rather than the action's own shape, because what is kept is the
    -- sentence a reader acts on. The action itself is already in the account as
    -- the event that recommended it; this is the one rendering of it that has
    -- to survive beside the document quoting it.
    --
    -- Null for every ending Argus reached itself, where the action was taken
    -- and watched: a sentence here would send somebody to repeat a change
    -- already made.
    recommended_action TEXT,
    -- When Argus closed the incident as disproven - there was no incident to
    -- measure - and null on every other ending. Stored rather than read off the
    -- incident's status when shown, because the document's own sections were
    -- written from it: the impact, the summary and the review say what they
    -- say of a disproven alarm, and a page reading the ending elsewhere could
    -- disagree with the document it shows.
    disproven_at TIMESTAMPTZ,
    -- What people told the incident in its thread, each with what the
    -- investigation made of it and the one sentence on whether it changed what
    -- was done. Copied out of `thread_message` rather than joined to it: the
    -- document says what was true when it was written, and a standing weighed
    -- again later would otherwise rewrite a postmortem already read.
    --
    -- Never null, for the reason `responder_titles` is not: an incident nobody
    -- wrote about is a question answered with none.
    leads JSONB NOT NULL DEFAULT '[]'::jsonb,
    -- The template's sections (`postmortem_contract.sections`). JSONB
    -- rather than tables of their own: each is read whole, by a renderer that
    -- shows it, and nothing queries across incidents by a chain step or a
    -- lesson. Null where a section is one value nothing wrote; an empty list
    -- where it is many and there were none, for the reason `leads` is.
    impact JSONB,
    detection JSONB,
    trigger JSONB,
    no_trigger JSONB,
    resolution JSONB NOT NULL DEFAULT '[]'::jsonb,
    causal_chain JSONB NOT NULL DEFAULT '[]'::jsonb,
    contributing_factors JSONB NOT NULL DEFAULT '[]'::jsonb,
    hypotheses JSONB NOT NULL DEFAULT '[]'::jsonb,
    action_items JSONB NOT NULL DEFAULT '[]'::jsonb,
    lessons JSONB,
    -- How soon the alert came against what its rule spends before it can
    -- fire, written by code. Null where the gap cannot be weighed.
    detection_lesson JSONB,
    timeline JSONB NOT NULL DEFAULT '[]'::jsonb,
    -- The changes to production, the log messages and what each deployment
    -- looked into changed, what Code-Fix read in the source and the files it
    -- names as they ran, as the model was shown them, each under the label the
    -- prose cites it by - the kinds of evidence no other section is a row for.
    changes_read JSONB NOT NULL DEFAULT '[]'::jsonb,
    log_messages_read JSONB NOT NULL DEFAULT '[]'::jsonb,
    deployment_changes_read JSONB NOT NULL DEFAULT '[]'::jsonb,
    code_read JSONB NOT NULL DEFAULT '[]'::jsonb,
    as_it_ran_read JSONB NOT NULL DEFAULT '[]'::jsonb,
    uses_outside_read JSONB NOT NULL DEFAULT '[]'::jsonb,
    -- What the metrics show of a cause confirmed to be the load, measured by
    -- Argus - empty for any other cause.
    cause_measured JSONB NOT NULL DEFAULT '[]'::jsonb,
    -- The branch Code-Fix read, which the uses outside its patch were read on.
    fix_branch_read TEXT,
    -- What came of reading the deploys, the flags and the logs - read, only
    -- changes made since Argus first acted (the flags alone), not asked, or
    -- asked with no answer.
    -- What an empty list of each cannot say.
    deploys_reading TEXT NOT NULL,
    flags_reading TEXT NOT NULL,
    logs_reading TEXT NOT NULL,
    executive_summary TEXT,
    -- Google's five review criteria, each met, unmet, or left for a person.
    -- Never null: a document is always reviewed against all five.
    review JSONB NOT NULL DEFAULT '[]'::jsonb,
    -- The moment of the event saying it was written, as the incident's own
    -- times are its account's.
    created_at TIMESTAMPTZ NOT NULL
);

-- The executive synopsis: the postmortem said for the people who lead rather
-- than the people who respond, and posted to them alone. A table of its own
-- rather than columns on `postmortem`, because it is written by a step after
-- the postmortem's and changes nothing of it - and because it carries pay,
-- which the postmortem's readers are the people it would price.
CREATE TABLE IF NOT EXISTS executive_synopsis (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    -- One per incident, as the postmortem is.
    incident_id UUID NOT NULL UNIQUE REFERENCES incident(id),
    -- The shape the synopsis's columns were written in, all of them together,
    -- as the postmortem's is.
    shape SMALLINT NOT NULL,
    -- The model's prose with every figure written in. Null where it was given
    -- up, which is the one synopsis that is not sent.
    overview TEXT,
    -- Why the overview was given up, said on the timeline too. Null where it
    -- was not.
    withheld_because TEXT,
    -- Each title's people, minutes and cost at its band's midpoint, minimum
    -- and maximum, priced from the postmortem's minutes by title. A list
    -- rather than a table: it is read whole, by the synopsis that prints it.
    -- Never null: an empty list is a response nobody made, or nobody could
    -- say who made.
    cost_by_title JSONB NOT NULL DEFAULT '[]'::jsonb,
    -- What those minutes cost in all. Three columns rather than one, because
    -- a band is a range: the midpoint is the figure, and the two beside it are
    -- the same minutes at the bottom and top of the same bands. Null where any
    -- title is unpriced - a partial sum would be wrong in the flattering
    -- direction. Stored rather than re-derived, for the reason the loss
    -- estimate is: bands are republished, and a figure recomputed next year
    -- would describe a different incident.
    responder_cost_estimate NUMERIC,
    responder_cost_minimum NUMERIC,
    responder_cost_maximum NUMERIC,
    -- Its own currency rather than the postmortem's `estimate_currency`: the
    -- bands come from a different source than the takings.
    responder_cost_currency TEXT,
    -- How that cost was arrived at: the working year, the band each title was
    -- priced at, or what stopped it - for whoever is shown the cost.
    response_cost_basis JSONB NOT NULL DEFAULT '[]'::jsonb,
    -- The postmortem's own line saying its on-call page also covered other
    -- incidents. Null where it did not.
    response_shared TEXT,
    created_at TIMESTAMPTZ NOT NULL
);

-- The fix Code-Fix decided to propose, written before anything of it reaches
-- the code host: the files, the commit they are written on, the pull request's
-- words, and what Code-Fix said of the code. A Code-Fix step run again pushes
-- this rather than asking the model again, whose new patch the branch the first
-- attempt wrote would refuse.
--
-- Keyed by the incident and by no step of the walk, because the discard a step
-- run again begins with must leave it: it is the one thing that attempt wrote
-- which the next has to read.
CREATE TABLE IF NOT EXISTS fix_claim (
    -- One per incident, as a walk asks Code-Fix once.
    incident_id UUID PRIMARY KEY REFERENCES incident(id),
    -- The shape the claim was written in, as every stored dump says its own.
    shape SMALLINT NOT NULL,
    claim JSONB NOT NULL,
    claimed_at TIMESTAMPTZ NOT NULL
);

-- One row per currency per day, against one base. The rates a document was
-- converted at have to survive the document: a reader checking the arithmetic
-- next month cannot re-fetch them, because the provider publishes today's and
-- an estimate quietly re-derived at today's rate would be a different figure
-- every time anybody looked.
--
-- Not an incident's table. Rates belong to a day and are shared by every
-- postmortem written about it, so this is keyed by what identifies a rate -
-- the base it is quoted against, the currency it prices, and the day the
-- provider published it - and by nothing about who happened to ask first.
--
-- NUMERIC, like the money it converts: a rate held as a float is a rate that
-- rounds differently depending on which figure it is multiplied into.
CREATE TABLE IF NOT EXISTS exchange_rate (
    base TEXT NOT NULL,
    currency TEXT NOT NULL,
    published_on DATE NOT NULL,
    per_unit NUMERIC NOT NULL,
    fetched_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (base, currency, published_on)
);

-- One walk of the graph, waiting to be taken or being taken. The alert
-- endpoint writes the row and answers; a worker claims it and invokes the
-- graph. The row is what makes an investigation outlive the request that
-- asked for it - and what lets a worker that died be told from one that is
-- still working.
--
-- Beside the incident rather than inside it: an incident's status says what
-- Argus knows about the failure, and a run's state says whether anything is
-- currently thinking about it. Folding the second into the first would make
-- "nobody is walking this" and "this is resolved" the same column.
CREATE TABLE IF NOT EXISTS incident_run (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    incident_id UUID NOT NULL REFERENCES incident(id),
    -- queued, running, done or failed. Text like every other state in this
    -- schema: the vocabulary lives in the code that reads it, and a check
    -- constraint here would be a second place to change it.
    state TEXT NOT NULL,
    -- Who holds it and until when. Both null while queued. The lease is what
    -- separates a worker still walking a run from one that stopped mid-walk:
    -- a lock cannot say that, because a dead worker's lock dies with its
    -- connection and leaves the row looking held by nobody.
    claimed_by TEXT,
    leased_until TIMESTAMPTZ,
    -- Which claim of the run this is, moved on by every claim. A lease says
    -- when a holder may be presumed gone; it cannot tell a holder that was only
    -- paused from the one that took the run back. The epoch tells them apart:
    -- whatever the old holder does after the run is taken back carries an
    -- epoch the row no longer has.
    epoch BIGINT NOT NULL DEFAULT 0,
    -- Why a run stopped, where it stopped badly. Recorded against the run
    -- rather than left in a log: an incident whose walk failed is then
    -- distinguishable from one still being worked by asking the database,
    -- which is the question every reader of a run actually asks. Written before
    -- what the walk changed is put back, while the state is still running, so a
    -- worker that takes the run back finds that its walk is over. Whether the run
    -- has settled is the state's to say.
    failure_reason TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    -- How many times the run was requeued to be tried again, and the moment
    -- before which it is not to be taken: none and null for a run nobody has
    -- requeued. A run is requeued where its walk could not get an answer from
    -- the model or the database for now, or met a row a newer Argus wrote, and
    -- taken again only once the wait is over - taken at once, it would meet the
    -- same again. A run given back until a rule's time is over has its moment
    -- here too, and is no retry.
    retries INTEGER NOT NULL DEFAULT 0,
    not_before TIMESTAMPTZ,
    -- Whether the wait is kept though the incident is withdrawn. A withdrawal
    -- ends any other wait at once, so that what the walk changed is put back;
    -- true where the putting back is itself what has to wait.
    waits_though_withdrawn BOOLEAN NOT NULL DEFAULT false,
    -- How many times a claim gave the run back with nothing wrong: its worker was
    -- told to stop, or the incident is over and a rule that had joined it still has
    -- time to stop firing. Kept apart from `retries`, which is counted against the
    -- tries a run is given, and out of the count of claims that ended with nothing
    -- settled: neither a redeployment nor a slow rule is a fault of the incident's.
    handed_back INTEGER NOT NULL DEFAULT 0
);

-- What a worker asks for, every interval, forever: the runs it could take.
CREATE INDEX IF NOT EXISTS incident_run_state_idx ON incident_run (state);
-- An incident's own runs, which its page asks for whenever it is drawn.
CREATE INDEX IF NOT EXISTS incident_run_incident_idx ON incident_run (incident_id);

-- What other tools call an incident. A tool's later word about the incident -
-- a person resolving it in the paging tool that woke them, or replying in the
-- chat thread it is told in - arrives carrying that tool's names for it and
-- none of Argus's, and this is where those names are matched. The thread an
-- incident is told in is one of them: a chat platform may have no thread id -
-- a reply naming the message it replies to - so the first message an incident
-- got is its thread, found again here in another pass, another process,
-- another day.
--
-- Rows rather than columns on `incident`: an incident knows nothing about the
-- tools around it, and a new tool is one more `source` here rather than one
-- more column on the table every part of this system reads. Written and read
-- by `incident_record`.
CREATE TABLE IF NOT EXISTS incident_reference (
    incident_id UUID NOT NULL REFERENCES incident(id),
    -- The tool, which of its names this is, and the name as that tool spells
    -- it - never normalised, because it is matched against what the tool
    -- says later, to the character.
    source TEXT NOT NULL,
    kind TEXT NOT NULL,
    value TEXT NOT NULL,
    recorded_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    -- An incident holds a name once: the same name arriving again for it - a
    -- webhook delivered twice, a reminder of the firing that opened it -
    -- writes nothing.
    PRIMARY KEY (incident_id, source, kind, value)
);
-- One name, one incident, for every kind but three: the tool's word about a
-- thread, a message or an offer must reach exactly one, so a second claim on
-- such a name writes nothing and the incident that had it keeps it. The three
-- are names the tools handing them out cannot tell Argus's incidents apart
-- by - every firing of an alert group pages under the group's one key, one
-- page can stay open across two incidents, and one firing can be reminded of
-- after Argus opened a second incident for it - so each may have several
-- holders, and which of them a tool meant is read from when each was going
-- on. `core.models.reference` names the three.
CREATE UNIQUE INDEX IF NOT EXISTS incident_reference_one_holder_idx
    ON incident_reference (source, kind, value)
    WHERE kind NOT IN (@@NAMES_SHARED_BY_INCIDENTS@@);
CREATE INDEX IF NOT EXISTS incident_reference_name_idx
    ON incident_reference (kind, value);
-- One conversation per incident per channel. A thread is a different name each
-- time one is opened, so the key above cannot stop a second - two relays at
-- once, a pass repeated after a crash - and this is the guard: the second
-- writes nothing, and the thread people are already reading stays the one the
-- rest of the incident goes into. The channel is everything before the first
-- `/` of the value, which is how `core.models.reference` spells a place
-- in a chat.
CREATE UNIQUE INDEX IF NOT EXISTS incident_reference_one_chat_thread_idx
    ON incident_reference (incident_id, source, split_part(value, '/', 1))
    WHERE kind = @@CHAT_THREAD@@;

-- What people wrote in an incident's thread. The one input to an incident Argus
-- did not produce, and so a fact about the incident rather than an account of
-- Argus's work: `incident_event` says it arrived, and everything that decides
-- on it - the wait, the press, the agents a lead reaches - reads it here.
-- Written and read by `incident_record`.
CREATE TABLE IF NOT EXISTS thread_message (
    incident_id UUID NOT NULL REFERENCES incident(id),
    -- The chat platform's own name for the message, spelt as a
    -- `incident_reference` is. Its identity: a delivery the platform repeats
    -- is the same message, and its second write writes nothing.
    source TEXT NOT NULL,
    kind TEXT NOT NULL,
    value TEXT NOT NULL,
    person_id TEXT NOT NULL,
    -- What the chat platform calls the writer: read once, when the message is
    -- understood to want something credited to them - an ending, or a lead the
    -- postmortem reports - and null until then or where the platform could not
    -- say.
    person_name TEXT,
    text TEXT NOT NULL,
    -- On the stack's clock, set by the writer rather than defaulted here: the
    -- wait counts a person's five minutes from it.
    written_at TIMESTAMPTZ NOT NULL,
    -- What the intent reader understood the message to mean, one of
    -- `conversation_contract.Meaning`. Null until it has, which is what the
    -- intent reader finds its work by and what the wait holds a walk for.
    meaning TEXT,
    -- A question understood and not yet answered: set in the write that keeps
    -- the meaning, and cleared in the one that publishes the answer, so a
    -- question is never kept as understood and left unanswered, and never
    -- answered twice. What the intent reader finds its answers to give by;
    -- the walk does not wait on it.
    answer_pending BOOLEAN NOT NULL DEFAULT false,
    -- How the intent reader has failed so far at understanding the message,
    -- and at answering it where it is a question, each apart: the failures
    -- counted against it - never the model's own, nor, against a question, a
    -- row a newer Argus wrote - which the intent reader gives up after a few
    -- of, when the first failure of any kind was, which it gives up a day
    -- after, and when it is to try again, written as each try begins, null
    -- being now. On the row
    -- rather than in the process, so a restart neither forgets them nor
    -- starts the day again.
    understanding_failures INTEGER NOT NULL DEFAULT 0,
    understanding_first_failed_at TIMESTAMPTZ,
    understanding_retry_at TIMESTAMPTZ,
    answer_failures INTEGER NOT NULL DEFAULT 0,
    answer_first_failed_at TIMESTAMPTZ,
    answer_retry_at TIMESTAMPTZ,
    -- The ending offered back to the person, one of the incident statuses.
    -- Null is no offer.
    offered_ending TEXT,
    -- Five minutes passed with the walk waiting on the offer and nobody
    -- pressing it: a press changes nothing, and the walk is held no longer.
    offer_expired BOOLEAN NOT NULL DEFAULT false,
    -- What the Investigator last made of a lead - a message understood as
    -- information - one of `conversation_contract.Standing`, and why. Null until
    -- an investigation has weighed it; a later weighing replaces an earlier,
    -- and the event log keeps every one.
    standing TEXT,
    standing_reason TEXT,
    PRIMARY KEY (source, kind, value)
);
CREATE INDEX IF NOT EXISTS thread_message_incident_idx
    ON thread_message (incident_id, written_at);
CREATE INDEX IF NOT EXISTS thread_message_not_understood_idx
    ON thread_message (incident_id, written_at) WHERE meaning IS NULL;
CREATE INDEX IF NOT EXISTS thread_message_awaiting_an_answer_idx
    ON thread_message (written_at) WHERE answer_pending;

-- How far each reader of `incident_event` has got. A reader - the relay
-- telling the chat platform - asks the log what has happened since it last looked, and
-- this is the whole of its state: lose it and the reader either repeats an
-- incident from the beginning of time or starts from now and silently drops
-- whatever was published while it was down.
--
-- One row per reader rather than one row, because two readers fall behind at
-- different rates and a shared place would let the slower of them decide what
-- the faster has already done. What people wrote is not followed here: the
-- intent reader finds it on `thread_message`, by what it has not yet understood.
--
-- Hangs off no incident, like `exchange_rate`: it is a fact about a reader.
-- Written and read by `incident_record`, beside the log it points into.
CREATE TABLE IF NOT EXISTS event_cursor (
    reader TEXT PRIMARY KEY,
    -- A place in `incident_event.seq`, not a foreign key to it: the row a
    -- reader stopped at can be a row that no longer needs to exist, and a
    -- cursor that could not point past the end of the log could not be set
    -- to where the log ends.
    seq BIGINT NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS repository_index (
    -- `owner/name`, as the API addresses a repository, and the identity a
    -- deployment configures. One row per repository: where the repository is
    -- does not depend on how anybody indexes it.
    repository TEXT PRIMARY KEY,
    -- The commit the last push reported, until a catch-up pass has reached it.
    -- Null where no push is waiting, which is the ordinary state: the pass asks
    -- the provider for the deployed branch's head rather than waiting to be
    -- told, so a push whose delivery was lost costs one interval.
    --
    -- The difference between where the repository is - this commit, or the
    -- branch's head where none is waiting - and a build's `indexed_sha` is the
    -- whole mechanism: the work list, the retry and what a reader is told when
    -- what it searched is not what is running. Nothing counts attempts, because a
    -- pass that failed leaves the difference where it was and the next pass
    -- finds the same work waiting.
    pending_sha TEXT
);

-- Which commit each build of a repository's index describes. One row per
-- repository and recipe, because each recipe - the repository, the embedding
-- model, the bounds a file is cut by, the directories that are the service - is
-- a collection of its own (`core.embedding.collection_for`), and a mark shared
-- between two collections would describe one of them wrongly: going back to a recipe built
-- before would read as never built, and a whole pass over what is there now
-- would leave the passages of every file deleted since in that collection.
-- No row is a recipe never built, which is a backfill; a row is a handful of
-- changed paths. Dropping a recipe's collection deletes its row, or going back
-- to it rebuilds nothing and every search answers empty.
-- Written and read by `repository_index`.
CREATE TABLE IF NOT EXISTS repository_index_build (
    repository TEXT NOT NULL REFERENCES repository_index(repository),
    -- The recipe, as `repository_index.built_with` spells it.
    built_with TEXT NOT NULL,
    -- The commit the collection's passages describe, where no pass is unfinished.
    indexed_sha TEXT NOT NULL,
    -- Whether a pass over the collection began and did not end. Its passages are
    -- rewritten a file at a time, so until one ends they are of two commits, and
    -- comparing `indexed_sha` with another says nothing of which files are which.
    unfinished BOOLEAN NOT NULL DEFAULT false,
    -- When this build last finished, which is a different question from when
    -- the commit it describes was pushed - and the one to ask when an index
    -- looks stale.
    indexed_at TIMESTAMPTZ NOT NULL,
    PRIMARY KEY (repository, built_with)
);

-- What each finished incident tried, filed for long-term memory (spec §11.2) -
-- the walk's one write to it. A row rather than a write to the vector store,
-- because a row is what the fence refuses: a walk whose run was taken back
-- files nothing over the record of the walk that holds it now. The store is
-- filled from these rows by a process of its own, and is a view of them.
-- Written and read by `incident_memory`.
CREATE TABLE IF NOT EXISTS incident_memory (
    incident_id UUID PRIMARY KEY REFERENCES incident(id),
    -- The record whole, as `incident_memory.records` spells it: it is read
    -- whole, by the process that embeds it, and nothing queries inside it.
    record JSONB NOT NULL,
    -- The shape `record` was written in (core.stored). No default, so every
    -- writer says which shape it wrote. A deliverer takes only the shapes it
    -- knows, so one written by a newer release waits for a deliverer that
    -- knows it.
    shape SMALLINT NOT NULL,
    -- Which deliverer found it could not bring the record up, at a shape it
    -- knows; null for every other row, and cleared when the record is filed
    -- again. A parked record is left out of every pass of the deliverer that
    -- parked it, rather than stopping each one - and of that one alone: every
    -- release starts a deliverer of its own, and the one that can read the
    -- record delivers it. When it was parked is the deliverer's error line.
    -- Not marked delivered: it was not.
    parked_by TEXT,
    -- Which filing of the record this is, moved on whenever what was tried
    -- changes. Against what each collection last took
    -- (`incident_memory_delivery`) it is the work list, the retry and the
    -- backlog, so there is no queue to drain: a deliverer that was down, or
    -- memory switched on late, finds every record the store does not hold
    -- still waiting.
    version BIGINT NOT NULL DEFAULT 1,
    -- When it was first filed, which is the order a deliverer that fell behind
    -- catches up in.
    filed_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Which filing of each record each collection holds. One row per record and
-- embedding model, because each model is a collection of its own
-- (`core.embedding.collection_for`): a mark shared between two would have two
-- deliverers on two models - as an upgrade runs them - each re-deliver every
-- record the other had just marked. No row is a record that collection has
-- never taken. Dropping a model's collection deletes its rows, or going back
-- to it delivers nothing and every recall answers empty.
-- Written and read by `incident_memory`.
CREATE TABLE IF NOT EXISTS incident_memory_delivery (
    incident_id UUID NOT NULL REFERENCES incident_memory(incident_id),
    -- The embedding model the collection is built with.
    embedded_with TEXT NOT NULL,
    -- The filing that collection last took; never moved backwards.
    delivered_version BIGINT NOT NULL,
    PRIMARY KEY (incident_id, embedded_with)
);
"""

# Where a walk is kept between its steps, so a run taken up after its worker
# stopped resumes rather than starts again. LangGraph's own tables, as its
# `PostgresSaver.setup()` leaves them after its ten steps: made here rather than
# by the worker, because no service applies DDL - and a worker that did would be
# a process writing outside any run, which the fence refuses.
#
# A constant of its own because the tables are LangGraph's rather than Argus's:
# their columns are written by LangGraph's code, and the orchestrator holds the
# copy to the original, so an upgrade that adds a step fails a test rather than
# a walk. Named as a dependency's in `_OWNED_BY_A_DEPENDENCY` below, which is
# where `guard_written_columns` learns not to look for their writers in Argus.
#
# The indexes are LangGraph's, made plainly where its setup makes them
# concurrently: this runs in a transaction, which a concurrent build cannot, and
# on tables nobody has written to yet it would buy nothing.
_LANGGRAPH_DDL: Final = """
CREATE TABLE IF NOT EXISTS checkpoint_migrations (
    v INTEGER PRIMARY KEY
);
CREATE TABLE IF NOT EXISTS checkpoints (
    thread_id TEXT NOT NULL,
    checkpoint_ns TEXT NOT NULL DEFAULT '',
    checkpoint_id TEXT NOT NULL,
    parent_checkpoint_id TEXT,
    type TEXT,
    checkpoint JSONB NOT NULL,
    metadata JSONB NOT NULL DEFAULT '{}',
    PRIMARY KEY (thread_id, checkpoint_ns, checkpoint_id)
);
CREATE TABLE IF NOT EXISTS checkpoint_blobs (
    thread_id TEXT NOT NULL,
    checkpoint_ns TEXT NOT NULL DEFAULT '',
    channel TEXT NOT NULL,
    version TEXT NOT NULL,
    type TEXT NOT NULL,
    blob BYTEA,
    PRIMARY KEY (thread_id, checkpoint_ns, channel, version)
);
CREATE TABLE IF NOT EXISTS checkpoint_writes (
    thread_id TEXT NOT NULL,
    checkpoint_ns TEXT NOT NULL DEFAULT '',
    checkpoint_id TEXT NOT NULL,
    task_id TEXT NOT NULL,
    idx INTEGER NOT NULL,
    channel TEXT NOT NULL,
    type TEXT,
    blob BYTEA NOT NULL,
    task_path TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (thread_id, checkpoint_ns, checkpoint_id, task_id, idx)
);
CREATE INDEX IF NOT EXISTS checkpoints_thread_id_idx ON checkpoints (thread_id);
CREATE INDEX IF NOT EXISTS checkpoint_blobs_thread_id_idx ON checkpoint_blobs (thread_id);
CREATE INDEX IF NOT EXISTS checkpoint_writes_thread_id_idx ON checkpoint_writes (thread_id);
-- Every step of its setup, recorded as applied - which is what its setup reads
-- to know there is nothing left to do.
INSERT INTO checkpoint_migrations (v) SELECT generate_series(0, 9);
"""

# The tables in this revision that a dependency owns, by the dependency. Stated
# here, where the tables are declared, rather than in whatever checks them.
_OWNED_BY_A_DEPENDENCY: Final = {"langgraph-checkpoint-postgres": _LANGGRAPH_DDL}

# What keeps a walk whose run was taken back from writing as though it still
# held it (`core.fencing`). A worker's connection says which claim it
# writes for in `argus.fence`, as `<run id>:<epoch>`; a write is made only while
# that claim still holds the run, and the run's row is share-locked for the rest
# of the transaction, so a claim passes it over rather than taking it back under
# a write still being made. A worker's connection naming no claim is refused as
# well - a walk writing for no run is a worker that forgot - and anything that
# is not a worker walks no run and writes freely.
#
# A constant of its own because it declares no table, and applied last because
# it fences every table the two before it made.
#
# Our own SQLSTATEs, in a class Postgres leaves unused: AR001 is the run lost,
# spliced from what `postgres.store` matches on, and AR002 the worker that named
# none, which no code reads and so is written here alone. The messages are
# joined rather than formatted, because the migration's SQL passes through a
# driver that reads a percent sign as a parameter.
_FENCING_DDL_AS_WRITTEN: Final = """
CREATE OR REPLACE FUNCTION argus_fence() RETURNS trigger LANGUAGE plpgsql AS $fence$
DECLARE
    -- Null where this session never set it, empty where it was taken down: the
    -- same answer either way.
    held TEXT := coalesce(current_setting(@@THE_FENCE@@, true), '');
BEGIN
    IF held = '' THEN
        IF current_setting('application_name') = @@A_WORKER@@ THEN
            RAISE EXCEPTION USING ERRCODE = 'AR002',
                MESSAGE = 'a worker wrote to ' || TG_TABLE_NAME || ' for no run';
        END IF;

        RETURN NULL;
    END IF;

    PERFORM 1 FROM incident_run
        WHERE id = split_part(held, ':', 1)::uuid
          AND epoch = split_part(held, ':', 2)::bigint
          AND state = @@RUNNING@@
        FOR SHARE;

    IF NOT FOUND THEN
        RAISE EXCEPTION USING ERRCODE = @@RUN_LOST@@,
            MESSAGE = 'run ' || held || ' is no longer held by this claim';
    END IF;

    RETURN NULL;
END
$fence$;

-- On every table but the queue - which says who holds what, and which a worker
-- that lost its run must still be able to lose a renewal on - and Alembic's
-- record of the chain. Once per statement and before it, for every kind of
-- write: a fence a DELETE or a TRUNCATE got round would be no fence.
DO $fencing$
DECLARE
    fenced TEXT;
BEGIN
    FOR fenced IN
        SELECT tablename FROM pg_tables
        WHERE schemaname = current_schema()
          AND tablename NOT IN ('incident_run', 'alembic_version')
    LOOP
        EXECUTE 'CREATE TRIGGER argus_fence BEFORE INSERT OR UPDATE OR DELETE OR TRUNCATE '
                'ON ' || quote_ident(fenced) || ' FOR EACH STATEMENT '
                'EXECUTE FUNCTION argus_fence()';
    END LOOP;
END
$fencing$;
"""


# Each process's role, and what it may do (`postgres.roles`). A role is created
# unable to log in, and only where it is missing: roles belong to the server
# rather than to the schema, so dropping the schema leaves them standing - with
# no grant left, since a grant goes with its table - and this gives them back.
#
# Writes are granted statement by statement, as each process's code makes them,
# and reads by what a process reads: the incident record is read whole by the
# processes that tell its story - the web process, the worker, the relay and
# the Intent Reader - and by nothing else. The read tier reads the index and the
# write tier asks whether a run is still held, and neither writes a row.
#
# The webhook process is granted by the column where a table holds more
# than it reads: whoever takes it over holds what it was granted, so it can read
# neither an alert as it arrived nor what Argus made of one.
#
# The schema itself is granted first: a schema created again by a drop grants
# nobody but its owner the use of it. Advisory locks, the snapshot the relay
# reads and the settings a worker's fence is said in need no grant at all.
_ROLES_DDL_AS_WRITTEN: Final = """
DO $roles$
DECLARE
    role_name TEXT;
BEGIN
    FOREACH role_name IN ARRAY ARRAY[@@EVERY_ROLE@@] LOOP
        IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = role_name) THEN
            EXECUTE 'CREATE ROLE ' || quote_ident(role_name) || ' NOLOGIN';
        END IF;

        EXECUTE 'GRANT USAGE ON SCHEMA ' || quote_ident(current_schema())
                || ' TO ' || quote_ident(role_name);

        -- How far the chain has run, which every process asks as it starts.
        EXECUTE 'GRANT SELECT ON alembic_version TO ' || quote_ident(role_name);
    END LOOP;
END
$roles$;

GRANT SELECT ON incident, hypothesis, action, incident_event, replay_log, postmortem,
                executive_synopsis, fix_claim, exchange_rate, incident_run,
                incident_reference, joined_alert, thread_message, event_cursor
    TO @@WEB@@, @@WORKER@@, @@RELAY@@, @@INTENT_READER@@;

-- Intake, and a person's ending from a page.
GRANT INSERT, UPDATE ON incident, joined_alert TO @@WEB@@;
GRANT INSERT ON incident_reference, incident_run, incident_event TO @@WEB@@;
GRANT UPDATE ON action TO @@WEB@@;

-- Intake; what a person said in a thread, or on call; their ending from either; and
-- the push webhook. Of a run it reads whether the incident has one left, and the events
-- are told and not read.
GRANT SELECT (id, status, created_at, ended_at, alert_rule, alert_service, urgency,
              trace_context),
      INSERT, UPDATE (status, ended_at, urgency) ON incident TO @@WEBHOOKS@@;
GRANT SELECT (id, incident_id, alert_rule, settled_at),
      INSERT, UPDATE (alert_payload, shape, received_at) ON joined_alert TO @@WEBHOOKS@@;
GRANT SELECT, INSERT ON incident_reference, thread_message TO @@WEBHOOKS@@;
GRANT SELECT (id, incident_id, state), INSERT ON incident_run TO @@WEBHOOKS@@;
GRANT INSERT ON incident_event TO @@WEBHOOKS@@;
GRANT SELECT (incident_id, open_until), UPDATE (open_until) ON action TO @@WEBHOOKS@@;
GRANT SELECT, INSERT, UPDATE ON repository_index TO @@WEBHOOKS@@;

-- The walk, its checkpoints and the record it files for long-term memory.
GRANT UPDATE ON incident, incident_run, thread_message TO @@WORKER@@;
-- An alert that joined an incident and still fires once it is over opens its own.
GRANT INSERT ON incident, incident_run TO @@WORKER@@;
GRANT INSERT, UPDATE ON joined_alert TO @@WORKER@@;
GRANT INSERT, UPDATE, DELETE ON hypothesis TO @@WORKER@@;
GRANT INSERT, UPDATE ON action TO @@WORKER@@;
GRANT INSERT, DELETE ON incident_event, postmortem, executive_synopsis TO @@WORKER@@;
GRANT INSERT ON replay_log, fix_claim, exchange_rate, incident_reference TO @@WORKER@@;
GRANT SELECT, INSERT, UPDATE ON incident_memory TO @@WORKER@@;
-- Which models a memory was filled with, asked as the worker starts.
GRANT SELECT (embedded_with) ON incident_memory_delivery TO @@WORKER@@;
GRANT SELECT ON checkpoint_migrations TO @@WORKER@@;
GRANT SELECT, INSERT, UPDATE ON checkpoints, checkpoint_blobs, checkpoint_writes TO @@WORKER@@;

GRANT SELECT ON repository_index, repository_index_build TO @@READ_MCP@@;

GRANT SELECT ON incident_run TO @@WRITE_MCP@@;

-- What the relay posts, where it has got to, and the thread it posted in.
GRANT INSERT ON incident_event, incident_reference TO @@RELAY@@;
GRANT INSERT, UPDATE ON event_cursor TO @@RELAY@@;

-- What a person wrote, read and answered.
GRANT UPDATE ON thread_message TO @@INTENT_READER@@;
GRANT INSERT ON incident_event, replay_log TO @@INTENT_READER@@;

GRANT SELECT, UPDATE ON incident_memory TO @@DELIVERER@@;
GRANT SELECT, INSERT, UPDATE ON incident_memory_delivery TO @@DELIVERER@@;

GRANT SELECT, INSERT, UPDATE (pending_sha) ON repository_index TO @@INDEXER@@;
GRANT SELECT, INSERT, UPDATE ON repository_index_build TO @@INDEXER@@;

-- The numbers an event and a replayed call are filed under.
GRANT USAGE ON SEQUENCE incident_event_seq_seq
    TO @@WEB@@, @@WEBHOOKS@@, @@WORKER@@, @@RELAY@@, @@INTENT_READER@@;
GRANT USAGE ON SEQUENCE replay_log_seq_seq TO @@WORKER@@, @@INTENT_READER@@;
"""


def _as_sql_literal(value: str) -> str:
    """`value` as an SQL string literal, any quote in it doubled."""
    return "'" + value.replace("'", "''") + "'"


def _as_sql_identifier(value: str) -> str:
    """`value` as an SQL identifier, quoted, any quote in it doubled."""
    return '"' + value.replace('"', '""') + '"'


def _as_sql_list(values: Sequence[str]) -> str:
    """`values` as the inside of an SQL `IN (...)`, in the order given."""
    return ", ".join(_as_sql_literal(value) for value in values)


def _spliced(written: str, values: Mapping[str, str]) -> str:
    """`written` with each `@@NAME@@` placeholder replaced by its value.

    Refuses a placeholder `written` does not hold, and one left over after
    every value is in: a misspelt name would otherwise leave a word of the
    code out of the schema - and one left inside a `--` comment would ship
    without the database ever refusing it.
    """
    spliced = written

    for placeholder, value in values.items():
        if placeholder not in spliced:
            raise ValueError(f"the DDL holds no placeholder {placeholder}")

        spliced = spliced.replace(placeholder, value)

    left_over = sorted(set(_A_PLACEHOLDER.findall(spliced)))

    if left_over:
        raise ValueError(f"the DDL still holds the placeholders {left_over}")

    return spliced


# How a placeholder is written: distinctive enough that nothing else in SQL or in
# a comment looks like one.
_A_PLACEHOLDER: Final = re.compile(r"@@[A-Z_]+@@")

# The members each list in the DDL names, spelled member by member and in the
# DDL's order - never by walking the enum. Each is a subset, and its meaning is
# exactly which members are in it: a member added to the enum joins a list only
# by being named here.
#
# The words of an action's progress and of its putting back are
# `mitigation_contract`'s (`ActionProgress`, `Undone`), and spelled out here
# rather than imported, since the schema knows only the kernel. The incident
# record's suite ties each word to its member, through what a claim on the
# subject finds and what the table refuses.
#
# How far an action of a kind with no way back has got while it is still in
# flight, and so open on its subject.
_CHANGE_IN_FLIGHT: Final = ("claimed", "performed")
# What putting a change back did that leaves nothing of Argus's standing on its
# subject. `left-standing` and `not-established` are not among them: a change
# left standing still holds its subject, and so does one nobody could read back.
_NO_LONGER_STANDING: Final = ("restored", "left-as-found", "no-undo-was-owed")
# An attempt that ended before the action itself was done, and a change made
# that owes its put-back.
_NOT_PERFORMED: Final = "not-performed"
_PUTTING_BACK: Final = "putting-back"
# The kinds of name several incidents may hold at once.
_NAMES_SHARED_BY_INCIDENTS: Final = (NOTIFICATION_KEY, ON_CALL_INCIDENT, ALERT_FIRING)
# Where an incident has nowhere left to go. The incident record's questions leave out these
# (`_UNFINISHED`), which is what lets Postgres answer them from the index. One that leaves
# out others besides still uses it, and one that leaves out fewer does not.
_STATUSES_THAT_END_AN_INCIDENT: Final = (
    IncidentStatus.MITIGATED, IncidentStatus.RESOLVED, IncidentStatus.ESCALATED,
    IncidentStatus.RECOMMENDED, IncidentStatus.DISPROVEN, IncidentStatus.WITHDRAWN
)

# What is applied: the DDL as written, with the code's words in it.
_DDL: Final = _spliced(_DDL_AS_WRITTEN, {
    "@@CHANGE_IN_FLIGHT@@": _as_sql_list(_CHANGE_IN_FLIGHT),
    "@@NO_LONGER_STANDING@@": _as_sql_list(_NO_LONGER_STANDING),
    "@@NOT_PERFORMED@@": _as_sql_literal(_NOT_PERFORMED),
    "@@PUTTING_BACK@@": _as_sql_literal(_PUTTING_BACK),
    "@@NAMES_SHARED_BY_INCIDENTS@@": _as_sql_list(_NAMES_SHARED_BY_INCIDENTS),
    "@@STATUSES_THAT_END_AN_INCIDENT@@": _as_sql_list(_STATUSES_THAT_END_AN_INCIDENT),
    "@@CHAT_THREAD@@": _as_sql_literal(CHAT_THREAD)
})
_FENCING_DDL: Final = _spliced(_FENCING_DDL_AS_WRITTEN, {
    "@@THE_FENCE@@": _as_sql_literal(THE_FENCE),
    "@@A_WORKER@@": _as_sql_literal(A_WORKER),
    "@@RUN_LOST@@": _as_sql_literal(RUN_LOST_SQLSTATE),
    "@@RUNNING@@": _as_sql_literal(RunState.RUNNING)
})
_ROLES_DDL: Final = _spliced(_ROLES_DDL_AS_WRITTEN, {
    "@@EVERY_ROLE@@": _as_sql_list(tuple(ProcessRole)),
    **{f"@@{role.name}@@": _as_sql_identifier(role) for role in ProcessRole}
})


def upgrade() -> None:
    """Every table, in one transaction: Argus's, LangGraph's, then the fence
    over all of them, and each process's role granted what it may do.

    `op.execute` of the SQL rather than a run of `op.create_table` calls: the
    comments are the argument for half the columns in this system, and
    Alembic's builders have nowhere to put them.
    """
    op.execute(_DDL)
    op.execute(_LANGGRAPH_DDL)
    op.execute(_FENCING_DDL)
    op.execute(_ROLES_DDL)


def downgrade() -> None:
    """There is no way back, and saying so is more honest than a half of one.

    A database here is replaced rather than migrated backwards - a development
    stack's job drops the schema outright. A `downgrade` that dropped these
    tables would be a second, worse spelling of that, kept in step by hand.
    """
    raise NotImplementedError(
        "the schema is replaced rather than downgraded - apply it again instead"
    )

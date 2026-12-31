"""The sections a postmortem has beyond its figures, each as the value it is.

The template is Google's (SRE book, ch. 15, and the example postmortem it links)
with ClickHouse's root-cause guidance folded into the cause: a chain of steps
that each cite what they rest on, and contributing factors that each name the
action item answering them. A section is a value rather than a paragraph for
the reason the figures are: two places render the document - the page and the
file sent onwards - and two renderers parsing one paragraph are two documents.

Which of these code writes and which the model writes is the agent's business,
not this module's. What is said here is only the shape each section has once
written.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from enum import StrEnum
from typing import Final

from evidence_contract import ChangeEvent, ChangeKind, Quantile, Unit, WorseWhen
from investigation_contract import RetrievalChannel
from mitigation_contract import Refusal, Verdict
from pydantic import BaseModel, ConfigDict, Field, model_validator


class CitedEvidence(BaseModel):
    """One piece of evidence a step of the cause rests on: the label the prompt
    gave it, and what that label named.

    The text travels with the label because the label means nothing outside the
    prompt it was given in, and the stored document has to be readable without
    one.
    """

    label: str
    text: str
    # The other labels the same evidence was shown under - a candidate that is
    # one cause with another goes by both - so a citation of either is known
    # for what it names. Its figures are named by `label` alone.
    also: list[str] = []
    # Where a reader opens it, where it can be opened: a file as it ran, at the
    # revision that ran. `None` for everything else, and on a document written
    # before it was carried.
    address: str | None = None
    # The file's own path, as the text names it, where the evidence is a file as it ran.
    # `None` for everything else.
    path: str | None = None


class CitedChange(BaseModel):
    """A change to production the model was shown, under the label the prose
    cites it by.

    The change itself rather than the line the model read, so whoever shows it
    can lay out its parts - when, what, by whom, and where it can be opened -
    and `short_reference` is its reference as the prose writes it: a revision in
    its short form, and anything else, a flag's name, as given.
    """

    label: str
    change: ChangeEvent
    short_reference: str


class RuledOut(BaseModel):
    """Something else the record ruled out, and what ruled it out."""

    text: str
    cites: list[CitedEvidence]
    # Whether code wrote `text` from the rows it cites - the class of change
    # Argus's own reads found none of, and those reads' own lines - rather than
    # the model. A destination then cites those rows by label alone: their
    # words are the claim already. False on a document written before.
    said_by_the_record: bool = False


class ChainStep(BaseModel):
    """One step from the symptom towards the cause, what it rests on, and what
    else the record ruled out there.

    What was ruled out is the step's own list rather than a step of the chain:
    told twice in words to say it at the step that ties the incident to the
    change, write-ups made it a why of its own. Empty on every step but that
    one, and on a document written before it was carried.
    """

    text: str
    cites: list[CitedEvidence]
    ruled_out: list[RuledOut] = []


class ContributingFactor(BaseModel):
    """A condition that was necessary and not sufficient, and the action items
    that answer it, by number (`AI-2`).

    Plural on purpose: a cause in a system of any size is a set of conditions
    that each had to hold, and a document naming one of them invites a fix to
    that one and leaves the others standing.
    """

    text: str
    addressed_by: list[str]


class ActionItemType(StrEnum):
    """What an action item is for, in Google's four kinds."""

    MITIGATE = "mitigate"
    PREVENT = "prevent"
    DETECT = "detect"
    PROCESS = "process"


class ActionItemStatus(StrEnum):
    DONE = "done"
    OPEN = "open"


class ActionItem(BaseModel):
    """One thing to do, numbered so it can be named in conversation.

    `owner` and `tracking` are `None` where nobody holds the item and nothing
    tracks it: Argus edits no action item after the document is written, so an
    open item is unowned until a person takes it on somewhere else.
    """

    number: str
    text: str
    type: ActionItemType
    owner: str | None
    tracking: str | None
    status: ActionItemStatus


class Lessons(BaseModel):
    """Google's three lists. Any of them may be empty; an incident with nothing
    lucky about it is an answer, not a gap."""

    went_well: list[str] = []
    went_wrong: list[str] = []
    got_lucky: list[str] = []


class DetectionMeasuredFrom(StrEnum):
    """What the time to the alert is weighed from: the onset; the onset where
    what it dates is the metrics stopping; or the first minute the rule's own
    series was past its line, where a fault that grows reached it later."""

    ONSET = "onset"
    METRICS_STOPPED = "metrics stopped"
    LINE_PASSED = "line passed"


class DetectionLesson(BaseModel):
    """How soon the alert came against what the rule spends before it can
    fire - written by code from what was measured, never by the model.

    `gap` runs from `measured_from` to the alert. The parts it is weighed
    against are each carried as read, so the page can say what accounts for
    the time and not only how much: the rule's wait, the look-back its
    condition fills (nothing where the gap runs from the series' own line,
    whose readings already hold it), how often it is evaluated, and the time
    the samples take to be scraped and stored, which Argus does not read. The
    whole minute the start is measured to is the page's to add.
    """

    gap: timedelta
    measured_from: DetectionMeasuredFrom
    rule_waits: timedelta
    rule_looks_back: timedelta
    rule_evaluated_every: timedelta
    scraping_and_storing: timedelta


class DetectionPart(StrEnum):
    """Each span the lesson on detection says - for whoever shows it to say
    each in its own way: the page as a span, the brief by the figure's name."""

    GAP = "gap"
    RULE_WAITS = "rule_waits"
    RULE_LOOKS_BACK = "rule_looks_back"
    RULE_EVALUATED_EVERY = "rule_evaluated_every"
    SCRAPING_AND_STORING = "scraping_and_storing"
    ACCOUNTED_FOR = "accounted_for"
    BEYOND = "beyond"


# The whole minute each start is measured to, which the time from it to the
# alert can hold without the rule having spent any of it.
_A_WHOLE_MINUTE: Final = timedelta(minutes=1)


def accounted_for(lesson: DetectionLesson) -> timedelta:
    """Everything the rule and the reading spend before the alert can come."""
    return (lesson.rule_waits + lesson.rule_looks_back + lesson.rule_evaluated_every
            + lesson.scraping_and_storing + _A_WHOLE_MINUTE)


def within_what_was_accounted_for(lesson: DetectionLesson) -> bool:
    """Whether the alert came within what was accounted for, to the second."""
    return lesson.gap <= accounted_for(lesson)


class TimelineMarker(StrEnum):
    """The four moments a reader looks for first in a timeline - the first of
    them where the metrics stop at the onset said as that, since what the onset
    dates then is the metrics stopping, and the service may never have been
    hurt at all."""

    IMPACT_BEGINS = "impact begins"
    METRICS_STOP = "metrics stop"
    DETECTED = "detected"
    MITIGATION_APPLIED = "mitigation applied"
    IMPACT_ENDS = "impact ends"


class ForCandidate(BaseModel):
    """The candidate a line acted for: its place among the incident's
    candidates as the document lists them, and the words the line names it in
    - so the document can say it by the label its row goes by instead, as it
    says the candidates a line formed."""

    place: int
    said_as: str


class TimelineEntry(BaseModel):
    """One moment of the incident. `who` is `None` on a marker no agent said -
    the onset is a property of the metrics, not a line anybody wrote."""

    at: datetime
    who: str | None
    text: str
    marker: TimelineMarker | None = None
    # Where, among the incident's candidates as the document lists them, the
    # ones this line formed sit - so a reader of both can be pointed from one
    # to the other rather than told the same candidate twice. Empty on every
    # line that formed none.
    candidates: list[int] = []
    # The candidate this line acted for, where it names one - an action taken
    # or reached for, a refusal, a recommendation. `None` on every other line.
    for_candidate: ForCandidate | None = None
    # The other incident this line is about, where it is about one - an earlier
    # one memory found - so the document can lead a reader there as the walk
    # page does. Named by a whole id, which is no name to look up by hand.
    names_incident: str | None = None
    # The label the document's prose cites this line by (`T1`). `None` on a
    # marker: code placed it among the lines, and no prose was shown it to cite.
    label: str | None = None
    # Whether a person's timing, or the relay's, put this line where it is
    # rather than a step of the walk - which is why it is labelled apart from
    # the walk's lines (`XW1`), so a message written a second earlier renames
    # nothing the walk said.
    outside_the_walk: bool = False
    # Whether the line says only that an agent was called in, which the line
    # after it - the agent at work - says already. The postmortem's page leaves
    # it out where nothing cites it; the incident's own page keeps every line.
    an_agent_called_in: bool = False
    # What the line is - the kind of event it was said from - and, on a
    # request for evidence, what it asked for: so the document can pair a read
    # with the request it answered without matching on either's words. `None`
    # on a marker and on a document written before.
    kind: str | None = None
    channel: RetrievalChannel | None = None
    # The class of change a read of Argus's own found none of, in the words a
    # document leads its rule-out with ("A flag change by anyone but Argus") -
    # empty where the line rules nothing out, and on a document written before.
    rules_out: str = ""
    # Whether a rule-out may rest on the line, as the writer decides from the
    # event it was said from - False on the metrics read, the onset and the rest
    # that rule nothing out whatever they say. True on a document written before, as its
    # line with no kind always read: not known never to.
    may_rule_out: bool = True
    # What the undo of an action judged refuted did, in its own words - "monthly-
    # spend-feature was put back ON" - where the line says one, so a document
    # crediting the put-back can say it without the verdict beside it. Empty on
    # every other line, and on a document written before.
    put_back: str = ""


class CandidateConsidered(BaseModel):
    """One of the candidates a row of the hypotheses stands for, in its own
    words, mode and confidence - under the label it is cited by."""

    label: str
    summary: str
    confidence: float | None
    failure_mode: str | None


class NoVerdict(StrEnum):
    """What became of a cause that came to no verdict, in the words its row and
    the brief both say it in."""

    NEVER_TRIED = "never tried"
    # Its action was reached for and ended before its write: never tried as
    # surely as one nobody reached, and said apart from it, since the action's
    # own row is about this cause and "never tried" beside it reads as no
    # attempt at all.
    ACTION_NOT_TAKEN = "action not taken"
    # Its action was performed and never measured - a person's ending during the
    # wait, or a wait whose every look went unanswered: nothing was judged, and
    # the cause was tried all the same.
    TRIED_NOT_JUDGED = "tried, not judged"
    # Its action was performed and carries no verdict: the worker died with the
    # change made, before the wait judged it or before it wrote down what the
    # wait judged - and the row cannot say which.
    TRIED_NO_VERDICT_RECORDED = "tried, no verdict recorded"
    # Its action was claimed and never said more: nobody can tell whether the
    # change was made.
    NOT_KNOWN_WHETHER_TRIED = "not known whether tried"
    # Tested, and the row carries no verdict - and an action whose row carries
    # none, said in the same words.
    NO_VERDICT_RECORDED = "no verdict recorded"


# The kinds that say a cause was never tried, and so may carry why.
_NEVER_TRIED: Final = frozenset({NoVerdict.NEVER_TRIED, NoVerdict.ACTION_NOT_TAKEN})


class WhatBecameBroken(Exception):
    """A `WhatBecame` holding neither a verdict nor the way none was reached.

    Its validator refuses one, but `model_construct` and `model_copy(update=...)`
    skip validators, and an `assert` is gone under `python -O` - where the one
    read next would fail on `None`, saying nothing of why."""


class WhatBecame(BaseModel):
    """What became of a cause: the verdict its test reached, or the way it came
    to none - and, for a cause never tried, why, where its row recorded it.

    `said` is the one spelling of it, which the document's row and the brief
    the model writes from both carry: two spellings of one fact read as two
    facts."""

    model_config = ConfigDict(frozen=True)

    verdict: Verdict | None = None
    no_verdict: NoVerdict | None = None
    why: str | None = None

    @model_validator(mode="after")
    def _one_of_the_two_and_why_only_where_never_tried(self) -> WhatBecame:
        """Exactly one of a verdict and the way none was reached, and a why
        only beside a cause never tried - the gate's or the tier's words for
        why its test was held back."""
        if (self.verdict is None) == (self.no_verdict is None):
            raise ValueError("what became of a cause is a verdict or no verdict, "
                             f"never both or neither: verdict {self.verdict!r}, "
                             f"no verdict {self.no_verdict!r}")
        if self.why is not None and self.no_verdict not in _NEVER_TRIED:
            raise ValueError(f"only a cause never tried says why, and this one came to "
                             f"{self.verdict or self.no_verdict!r} with why {self.why!r}")
        return self

    @property
    def said(self) -> str:
        """In words: the verdict, or the way none was reached - and why, after
        a colon, where a cause never tried recorded it."""
        if self.verdict is not None:
            return self.verdict.value

        if self.no_verdict is None:
            raise WhatBecameBroken("what became of a cause holds neither a verdict nor the "
                                   "way none was reached")

        return (f"{self.no_verdict.value}: {self.why}" if self.why
                else self.no_verdict.value)

    @property
    def was_never_tried(self) -> bool:
        """Whether the cause was never tried - nobody reached it, or its action
        ended before its write. A cause whose action may have changed the
        service, or did, was tried, or may have been."""
        return self.no_verdict in _NEVER_TRIED


class HypothesisConsidered(BaseModel):
    """One candidate the Investigator formed, and what became of it - under
    the label the document's prose cites it by (`C1`).

    `result` is what became of it in words, and `became` the same as a value:
    the words are what the page shows and the brief carries, and the value is
    what anything deciding by it reads. `None` on a document written before it
    was carried; where it is set, `result` is its `said`."""

    summary: str
    confidence: float | None
    result: str
    label: str
    became: WhatBecame | None = None
    # The labels of the candidates this row also stands for: ones that blamed
    # the same move of the same subject and came to the same end, shown once
    # rather than read as causes weighed apart. Each keeps its own label, so a
    # line citing it still has this row to lead to.
    also: list[str] = []
    # Where the row stands for several, each of them as it was ranked, best
    # first, and the label of the one whose test says what became of the row:
    # shown as the row's own, one candidate's figures read as another's. Empty
    # and `None` on a row of one, and on a document written before either was
    # carried.
    members: list[CandidateConsidered] = []
    decided_by: str | None = None

    @model_validator(mode="after")
    def _says_what_became_of_it_as_it_was(self) -> HypothesisConsidered:
        """Its words the value's own, where it carries the value: the two drifting
        apart would have the page say one thing and the review decide by another."""
        if self.became is not None and self.result != self.became.said:
            raise ValueError(f"row {self.label} says {self.result!r} of a cause that came "
                             f"to {self.became.said!r}")
        return self

    def result_of(self, member: CandidateConsidered) -> str:
        """What became of one of the candidates the row stands for: the row's
        result, and whose test it was where that was another's.

        Here rather than with whoever shows it: the page and the brief the model writes
        from both say it (`wording`).
        """
        if self.decided_by and self.decided_by != member.label:
            return f"{self.result}, as tested for {self.decided_by}"

        return self.result


class ResolutionStep(BaseModel):
    """One thing done to end the incident, by whom, and what it came to -
    under the label the document's prose cites it by (`M1`). `None` on a
    refusal to act: nothing was done, and no prose cites it as an action."""

    at: datetime
    action: str
    by: str
    has_a_way_back: bool
    outcome: str
    label: str | None
    # The two halves of `outcome` - what the action came to, and whether it
    # still stands - for the one place that says the second beside a column
    # that may say it already. `None` for a standing on a refusal, which
    # leaves nothing, and for both on a document written before they were
    # carried.
    came_to: str | None = None
    standing: str | None = None
    # Which refusal a step is, on a refusal to act, and `None` on an action -
    # what the review reads to say whether the next step is a person's: a test
    # refused as not Argus's to take is the analysis gone as far as Argus may.
    refused: Refusal | None = None
    # Whether the action stopped the platform syncing the application from its
    # repository, and left it stopped while the change stands. Apart from the
    # outcome, which is cited wherever the action is: said inside it, the sync
    # is said in every place that cites the action. `False` on a document
    # written before it was carried, whose outcome says it already.
    sync_left_off: bool = False
    # Whether what the step left behind is known - false for an action whose
    # change request may have landed with nobody able to say, which is not one
    # with nothing to put back. `True` on a document written before it was
    # carried, which is what such a document claimed.
    left_behind_known: bool = True
    # The label of the candidate the step was for (`C3`) - an action's, or a
    # refusal's, whose words name it already - and `None` on a step for none
    # and on a document written before it was carried. The move to mitigating
    # names no candidate, so a step whose row does not either is read as the
    # leading one's.
    candidate: str | None = None


# What a step came to where it was stopped before its verdict - by a person's
# ending, during the wait. Here because the writer that stores it and the
# synopsis's Resolution list, which says whose verdict was never reached, both
# name it.
NOT_JUDGED: Final = "not judged"


class FirstTold(BaseModel):
    """When Argus first posted about the incident where people could read it,
    and on which chat platform.

    `at` is when the platform accepted that post - the moment the thread it
    opened was written down - and not when the alert came: an opening post the
    platform refused leaves the first line said after it to open the thread.
    `platform` names the platform as a thread's reference does, by the name its
    adapter gives it. Nothing says anybody read it.
    """

    platform: str
    at: datetime


class Detection(BaseModel):
    """How the incident came to be known about.

    `gap` is carried rather than left to each reader's subtraction: two
    renderers of one document subtracting separately are two chances to
    disagree. `None` with `onset_at`, where no onset was measured.

    `said` is what the alert said of its own finding, under the label the
    prose cites it by - so a citation of it leads to a row like any other's.
    `None` where its sender said nothing of its own.

    `rule_waits` is how long the paging rule's condition must hold before it
    fires, which is said beside the gap and never inside it. `None` where no
    rule paged, or where its wait could not be read, which `rule_wait_unread`
    says - a rule nobody could read is not one that fires at once. Both
    default to saying nothing, which a document written before either was
    carried reads as.

    `held_before_the_onset` is whether the series the rule evaluates was past
    its line in every minute its wait reaches back to before the onset - what
    an alert sooner after the onset than the wait claims, and what only the
    writer, holding the series, can check. `None` where no minute there was
    read, or the line, the wait or the onset was not.

    `first_told` is when Argus first posted about the incident where people
    could read it - written by code, because a write-up whose model was told
    only that nobody was paged said nobody was told at all. `None` where no
    post was accepted, and in a document written before it was carried.

    `memory_unread` is whether a minute of the metrics lacked the memory in use, so that
    no minute having departed is said of the rest of what was measured. `False` in a
    document written before it was carried: every minute had it then.
    """

    alerted_at: datetime
    rule: str | None
    onset_at: datetime | None
    gap: timedelta | None
    said: CitedEvidence | None = None
    rule_waits: timedelta | None = None
    rule_wait_unread: bool = False
    held_before_the_onset: bool | None = None
    first_told: FirstTold | None = None
    memory_unread: bool = False

    @model_validator(mode="after")
    def _a_wait_read_is_not_unread(self) -> Detection:
        """Refuse a wait that was read and could not be: the page would say
        both, and a reader could believe neither."""
        if self.rule_waits is not None and self.rule_wait_unread:
            raise ValueError("A rule's wait cannot be both read and unread.")

        return self


class ImpactExtent(StrEnum):
    """What a duration is: a measurement, one ended by a person's report, a
    floor, a stretch the metrics carry nothing of, by the close or until they
    resumed - or none at all, the alarm having been disproven.

    Six rather than a flag, because the two ways a duration falls short of a
    measurement are different facts: a service still failing when the metrics
    ran out, and a service whose metrics stopped at the onset - which says
    nothing of whether it was failing at all. And an end a person reported is
    not one the metrics showed: their report is the fact (spec §16), and said
    as the metrics', it is credited to what never measured it. Metrics that
    stopped and resumed measure how long they were missing, which is no floor,
    and still nothing of whether the service was failing.

    A disproven alarm is the ending for an incident there was none of: no
    minute departed, so there is no stretch to measure, and measured from the
    alert to the close it read as a service broken for seconds and never back.
    """

    MEASURED = "measured"
    REPORTED = "reported"
    AT_LEAST = "at least"
    METRICS_MISSING = "metrics missing"
    METRICS_RESUMED = "metrics resumed"
    DISPROVEN = "disproven"


class ErrorRateLevels(BaseModel):
    """The error rate before the incident began and on average while it ran,
    and whether that was a rise measured beyond what the rate reaches alone.

    Carried where it did not rise as much as where it did: a rate left off the
    page reads as one nobody measured, and a write-up saying the pages kept
    loading rests on this one. `rose` is `None` where the rate went above the
    calm and nobody could say how high it goes alone: "no rise" is a claim, and
    nothing measured it.
    """

    before: float
    while_broken: float
    rose: bool | None


class RuleSeriesHarm(BaseModel):
    """What the series the paging rule evaluates did, where it got worse: before
    the incident began, on average while it ran, and at its worst minute - in
    whatever unit the rule watches, which only the rule knows.

    The direction travels with the levels, because a worst that is the lowest
    of a share and one that is the highest of a latency read alike as numbers.

    `line` is the threshold the rule pages past, in the same unit: what lets a
    reader bridge the levels to the alert's words, which may say "80%" of a
    series read as 0.8, without anything guessing a unit. `None` where it could
    not be read.

    `unit` is the unit the levels and the line are in, and `None` where nothing
    said one - which a document written before the unit was carried reads as.

    `is_the_error_rate` is the series being the very query the error rate is
    read by: then its worst minute is the peak error rate, already said, and is
    not said again beside it.
    """

    before: float
    while_broken: float
    at_its_worst: float
    worse_when: WorseWhen
    line: float | None = None
    unit: Unit | None = None
    is_the_error_rate: bool = False


class LatencyHarm(BaseModel):
    """How long requests took at one quantile, in milliseconds, where that
    departed: before the incident began, on average while it ran, and at its
    worst minute.

    Carried where nothing else the document shows says what the people using
    the service felt - no rise in failed requests was measured, and the rule
    that paged watched no latency. A postmortem of a service whose requests
    took about six and a half times as long at worst gave only the memory its
    alert watched as the harm, which nobody using the service felt.
    """

    quantile: Quantile
    before: float
    while_broken: float
    at_its_worst: float


class RuleSeriesBeforeTheAlert(BaseModel):
    """What the series the paging rule evaluates read over the minutes the rule
    looked at before it fired - its wait, and how far its condition looks
    back: the lowest and the highest, and the first and last minute read.

    The grounds of a disproof, in figures. The alarm claims its condition held,
    and these are the minutes it claims it held in: given only that no minute
    departed, a reader takes the disproof on trust.

    `line`, `unit` and `is_the_error_rate` as on `RuleSeriesHarm`, so the two
    say a level alike.
    """

    lowest: float
    highest: float
    first_minute: datetime
    last_minute: datetime
    line: float | None = None
    unit: Unit | None = None
    is_the_error_rate: bool = False


class LogsInTheGap(BaseModel):
    """What the service's own logs show of a stretch its metrics missed: the
    one account there is of how it was doing there.

    `labels` are the log rows with a line inside the stretch, in the order
    they were first logged, and `reach_until` the last minute any of them was
    logged in - `None` with no rows. `read_until` is where the reading of the
    logs ended, since where the lines stop is as often where the reading did,
    and `read_until_the_alert` whether it ended at the alert, which is where
    it ends unless the investigation asked for more. `read` is whether any
    were read at all: a read that came back empty is a read, and the service
    gone quiet in its logs too is not nobody having looked.

    `serving_as_before` is whether those rows show the service serving as it
    had before the metrics stopped - the model's reading of them, and the one
    thing here it gives. Said by the document from this rather than by the
    model in prose: told to bound the claim, a write-up bounded it in one
    sentence and said it unbounded in the next. `None` where it was not asked,
    which is wherever no row reaches in.

    `narrowed_to` is each text a read of the logs was narrowed to. Where there
    is any, `read_until` is where the whole reads ended, and a line the
    narrowed reads did not return may still have been logged - so the document
    says both.
    """

    read: bool
    labels: list[str]
    reach_until: datetime | None
    read_until: datetime | None
    read_until_the_alert: bool
    serving_as_before: bool | None = None
    narrowed_to: list[str] = []


class Impact(BaseModel):
    """How long the service was broken, what that duration is, and how bad it
    got at its worst.

    The duration is carried rather than left to each reader's subtraction of
    the timeline's markers, for `Detection.gap`'s reason. `peak_error_rate` and
    `requests_failed` are `None` where the metrics could not be read, and so
    is `error_rates`.

    `rule_series_harm` is `None` wherever the series held, or none was read:
    the series is what paged, so where it got worse it is harm whatever the
    failed requests did, and where it did not it is none. Both default to
    `None`, which a document written before either was carried reads as.

    `latency_harm` is how long requests took at each quantile that departed,
    where nothing else says what the people using the service felt - and
    empty anywhere else, which a document written before it was carried reads
    as.

    `logs_in_the_gap` is what the logs show where the metrics stopped, and
    `None` where they never did - or on a document written before it was
    carried.

    `before_the_alert` is the rule's series over the minutes it looked at
    before firing, on a disproven alarm - its grounds in figures - and `None`
    on any other ending, or where no minute there carried the series. A
    disproven alarm's duration is nothing: there was no stretch to measure.

    `metrics_read` is `False` where no minute of the metrics came back for the
    incident window at all, which leaves collecting them to a person; `True`
    otherwise, which a document written before it was carried reads as.
    """

    duration: timedelta
    extent: ImpactExtent
    peak_error_rate: float | None
    requests_failed: int | None = None
    error_rates: ErrorRateLevels | None = None
    rule_series_harm: RuleSeriesHarm | None = None
    latency_harm: list[LatencyHarm] = Field(default_factory=list)
    logs_in_the_gap: LogsInTheGap | None = None
    before_the_alert: RuleSeriesBeforeTheAlert | None = None
    metrics_read: bool = True


class Trigger(BaseModel):
    """The change the confirmed cause blamed. `changed_at` is `None` where no
    retrieved change dated it, `kind` where none said what sort of change it
    was - a subject's name alone does not say whether it is a flag - and
    `actor` where the source named nobody.

    `suspected` where nothing confirmed the cause and nothing refuted it: the
    leading candidate was never tested, and the change it blames was read.
    Said as suspected, because a trigger nothing tested is not one.

    `carried_by` is the label of the change to production that carried it,
    where that is not the trigger itself: a setting that moved in a deploy is
    dated and credited as the deploy is, and the deploy is named by its row.
    `None` wherever the trigger is a change of its own, or nothing says what
    carried it.

    `dated_by` is the label of the change read that is the trigger itself and
    dates it - carried out of where it was chosen, since a second search for
    it, by its instant, finds whichever change of that instant is listed first.
    `None` where it is carried by a deploy, or no change read is it."""

    subject: str
    from_state: str | None
    to_state: str | None
    changed_at: datetime | None
    kind: ChangeKind | None = None
    actor: str | None = None
    suspected: bool = False
    carried_by: str | None = None
    dated_by: str | None = None


class WhyNoTrigger(StrEnum):
    """Why a confirmed cause came to no trigger - each a different fact about
    what was read, and so a different sentence. "No trigger was established"
    beside a confirmed cause reads as the cause in doubt, and is true only
    where nothing was confirmed.

    - `CARRIED_BY_SEVERAL_BY_THE_ONSET`, `CARRIED_BY_SEVERAL`: more than one
      deploy read changed what it blames, by the onset or - with no onset -
      at all, and which set it off a diff cannot say.
    - `CARRIED_AFTER_THE_ONSET`: only deploys after the onset changed it.
    - `ANOTHER_SERVICE_S_DEPLOYS_UNREAD`: it blames a service other than the
      one alerting, and only the alerting service's deploys are read.
    - `NAMES_NOTHING_SPECIFIC`: it names nothing a change could be to.
    - `CHANGES_UNREAD`: the deploys or the flag history were not read, or
      went unanswered - which the document says from its own readings.
    - `THE_SERVICE_ITSELF`: it blames the alerting service as a whole, and a
      deploy's reference is a revision, never the service's name.
    - `NO_DEPLOYS_READ`, `NO_DEPLOY_READ_CHANGED_IT`,
      `NOT_EVERY_DEPLOY_READ_IN_FULL`, `NO_DEPLOY_READ_IN_FULL`: it blames a
      file, and the deploys read came to none, changed it in none of their
      full listings, or were not all read in full.
    - `NOT_TIED`: anything else - nothing read was tied to it, whether or not
      a deploy changed the file it names something in.
    """

    CARRIED_BY_SEVERAL_BY_THE_ONSET = "carried_by_several_by_the_onset"
    CARRIED_BY_SEVERAL = "carried_by_several"
    CARRIED_AFTER_THE_ONSET = "carried_after_the_onset"
    ANOTHER_SERVICE_S_DEPLOYS_UNREAD = "another_service_s_deploys_unread"
    NAMES_NOTHING_SPECIFIC = "names_nothing_specific"
    CHANGES_UNREAD = "changes_unread"
    THE_SERVICE_ITSELF = "the_service_itself"
    NO_DEPLOYS_READ = "no_deploys_read"
    NO_DEPLOY_READ_CHANGED_IT = "no_deploy_read_changed_it"
    NOT_EVERY_DEPLOY_READ_IN_FULL = "not_every_deploy_read_in_full"
    NO_DEPLOY_READ_IN_FULL = "no_deploy_read_in_full"
    NOT_TIED = "not_tied"


class NoTrigger(BaseModel):
    """Why the confirmed cause, `candidate` (`C1`), came to no trigger - and
    what the sentence saying so names: what it blames (`subject`), the service
    (`service`), and the deploys, by the labels the changes read go by
    (`deploys`). Each `None` or empty where the reason says none of it."""

    why: WhyNoTrigger
    candidate: str
    subject: str | None = None
    service: str | None = None
    deploys: list[str] = []


class ReviewCriterion(BaseModel):
    """One of Google's review criteria, and whether the document meets it.

    `met` is `None` for a criterion only people can meet - an item owned, a
    document read - rather than `False`: a box that is always unticked teaches
    its reader to stop looking at the boxes.

    `because` is what a person has to do to meet a criterion left to them,
    where that is not the criterion itself: an analysis resting on a reading
    of the source nothing ran is met once somebody runs it. `None` everywhere
    else, and on a document written before it was carried.
    """

    criterion: str
    met: bool | None
    because: str | None = None

"""The Investigator's work: what it asked to read, what came back, the
minute it called the onset, and what it formed or ruled out from them.

Internal to `incident_events`, which re-exports what a caller outside the
package names.
"""

from __future__ import annotations

from typing import Any, ClassVar, Final, Literal, override

from conversation_contract import Standing
from core import UuidStr
from core.models import Reference
from evidence_contract import (
    ChangeEvent,
    DatedEntry,
    DeploymentComparison,
    FileRead,
    MetricBucket,
    RolloutAccount,
    ServiceDependency,
    Side,
)
from investigation_contract import Evidence, FailureMode, RetrievalChannel
from pydantic import model_validator

from incident_events.event import Event

# What the walk says it asked for when the flag provider would not answer. Named
# here because no request is published before the flags are read, so this is how
# whoever reads the account tells a history asked for and never answered from
# one nobody asked for.
ASKING_THE_FLAG_PROVIDER: Final = "what the flag provider recorded changing"


class RetrievalRequested(Event):
    """A channel was asked about a span of time.

    Both bounds where the request has them, because a bounded window with one
    of them is a window nobody can check an answer against. A metrics read is
    anchored on the alert rather than bounded (spec §16), so it names where it
    was anchored and leaves the end open - which is the truth about that call,
    and better than a second bound invented here to fill the field. A log window
    wider than the ceiling is named by the part of it that is served.
    """

    kind: Literal["retrieval-requested"] = "retrieval-requested"
    # Without its line, a request is not known to support a rule-out: whether
    # it does is what it asked for (`may_rule_out`).
    MAY_RULE_OUT: ClassVar[bool] = False
    channel: RetrievalChannel
    window_start: str | None = None
    window_end: str | None = None
    # The text a log read was narrowed to, where it was - a read that asked
    # for the lines holding it, and nothing about the rest.
    containing: str | None = None

    @property
    @override
    def may_rule_out(self) -> bool:
        """Only a request for changes: it is said with the read that answered
        it, and that read's class is what is ruled out. A request for the logs
        or the metrics asks after what the service did, which rules nothing out
        whatever comes back."""
        return self.channel is RetrievalChannel.CHANGES


class MetricsRetrieved(Event):
    """The buckets a metrics read returned, stored whole.

    The span is the one the buckets actually cover rather than one asked for -
    the read is anchored, not bounded - so it is absent exactly when nothing
    came back, which is a span no answer has.

    `stopped_before_the_alert` is the other thing a reader needs and the span
    cannot say. A window ending well before the alert fired is a service that
    stopped reporting, and a count of the minutes it did report is a true figure
    about the time before the incident - so the count alone reads as a short
    window in the three places this event is narrated to. Carried beside the span
    rather than inferred from it, because the alert's own firing time is not in
    this event and a reader comparing one to the other would need both.
    """

    kind: Literal["metrics-retrieved"] = "metrics-retrieved"
    # What the service did, which rules nothing out whatever it shows.
    MAY_RULE_OUT: ClassVar[bool] = False
    window_start: str | None = None
    window_end: str | None = None
    buckets: list[MetricBucket]
    stopped_before_the_alert: bool = False


class LogsRetrieved(Event):
    """The entries a log window returned, stored whole, over the window that was
    served.

    Whole rather than as a reference to fetch again: the log store moves on,
    and a page that re-asked would show what the service says now instead of
    what Argus read - which is the difference between an account and a guess.

    `containing` is the text the read was narrowed to, where it was: its entries
    are every one holding that text, and say nothing of the ones that do not -
    so what is absent from them is absent only from the narrowing.
    """

    kind: Literal["logs-retrieved"] = "logs-retrieved"
    # What the service said, which rules nothing out whatever it shows.
    MAY_RULE_OUT: ClassVar[bool] = False
    window_start: str
    window_end: str
    entries: list[DatedEntry]
    containing: str | None = None


class ChangesRetrieved(Event):
    """What changed on the service over the window that was asked about."""

    kind: Literal["changes-retrieved"] = "changes-retrieved"
    # A read of what changed: a class it found none of is ruled out.
    MAY_RULE_OUT: ClassVar[bool] = True
    window_start: str
    window_end: str
    changes: list[ChangeEvent]


class DeploymentChangesRead(Event):
    """What one deployment changed, as the Investigator read it.

    The lines whole, as the read tier said them - the revision it was compared
    against among them, in the first. What a deployment carried is the one thing
    that tells a broken configuration from bad code, and the write-up names the
    deploy that carried a change by what its own diff shows: a summary would
    leave it nothing to find that in, and the transcript the model read is not
    something the write-up holds.

    Published only where the read tier answered about the deployment. A
    refusal, a comparison nobody could make and an answer of nothing are none
    of them that.

    `lists_every_file` is whether the lines name every file the deployed
    revision differs in from the one compared against - where they do, a file
    they leave out is as it was there. `False`, claiming nothing, on an event
    written before it was carried.

    `comparison` is whether the lines are a diff at all: an answer that no
    deployment has the revision, or that none came before it, is a fact about
    the history, which every reader but the model says in its own words - of
    `service`, the one whose history was read. Compared, and of no service
    named, on an event written before they were carried, as every one of
    those claimed to be a diff.
    """

    kind: Literal["deployment-changes-read"] = "deployment-changes-read"
    # What a deployment changed, and so what it did not.
    MAY_RULE_OUT: ClassVar[bool] = True
    revision: str
    said: list[str]
    lists_every_file: bool = False
    comparison: DeploymentComparison = DeploymentComparison.COMPARED
    service: str | None = None
    # The comparison as the value the lines were rendered from: what a reader
    # asks which files a deploy changed and what changed inside them. `None` on
    # an event written before it was carried, which names no file to a reader
    # and so claims to list none (`_claims_no_file_without_its_sides`). The lines
    # stay stored beside it: they are what the model read.
    sides: list[Side] | None = None

    @model_validator(mode="before")
    @classmethod
    def _claims_no_file_without_its_sides(cls, data: Any) -> Any:
        """An event stored before its sides were carried says every file is
        named only where a reader can find the files: with no sides, a file it
        names in its lines would read as one no deploy changed."""
        if isinstance(data, dict) and data.get("sides") is None:
            return {**data, "lists_every_file": False}

        return data

    @property
    def files(self) -> list[FileRead]:
        """Every file the comparison named, both sides, in order - none where
        the event carries no sides."""
        return [read for side in self.sides or [] for read in side.files]

    @model_validator(mode="after")
    def _names_its_service_where_nothing_was_compared(self) -> DeploymentChangesRead:
        """In the type rather than in the one caller that publishes it, as
        `SimilarIncidentsRecalled` holds its incidents: a row is read back by every
        reader that says it, and one with no service would say it of nothing."""
        if self.comparison is not DeploymentComparison.COMPARED and self.service is None:
            raise ValueError(f"An answer that is {self.comparison.value}, not a diff, "
                             f"names the service whose history was read.")

        return self


class RolloutRead(Event):
    """How far the deployment had rolled out, as the Investigator read it.

    The read tier's value whole - the counts, the revision going out and the
    one before it - rather than the sentences the model was shown. Those are
    the model's, and every other reader says the rollout in its own words:
    which it can do from the value, and could only do from the sentences by
    searching them for a revision and a moment.

    Published only where the tier answered. A rollout nobody could read says
    nothing about the deployment, and is said as unanswered instead.
    """

    kind: Literal["rollout-read"] = "rollout-read"
    # How far a rollout got: one that converged rules out one under way.
    MAY_RULE_OUT: ClassVar[bool] = True
    account: RolloutAccount


class ServiceRegisterRead(Event):
    """What the service register says the service calls, as the Investigator
    read it.

    The entries whole, because a cause resting on a dependency rests on this
    read: whose the dependency is decided whether anything could be done about
    it, and an account that left the read out would leave a reader with the
    conclusion and not the fact under it.

    Published wherever the register answered, an empty answer among them -
    that the service calls nothing, as far as the register knows, is a finding.
    Not where it could not be read, which is said as unanswered instead.
    """

    kind: Literal["service-register-read"] = "service-register-read"
    # Who owns what, which may rule a service out.
    MAY_RULE_OUT: ClassVar[bool] = True
    dependencies: list[ServiceDependency]


class ChannelsUnread(Event):
    """The channels an investigation never asked about.

    Absence is the one thing an append-only account cannot state by itself. A
    channel nobody asked for and a channel that was read and came back empty
    leave the same silence behind, and they mean opposite things: the first is
    a gap in the investigation, the second is a finding about the service. A
    reader inferring that from what is *missing* would have to know what could
    have been there, and be right about it.

    Published once, when the investigation ends, because that is the first
    moment "never asked" is true of anything - mid-run, every unread channel is
    only unread so far.
    """

    kind: Literal["channels-unread"] = "channels-unread"
    # The reads that went unanswered, which a rule-out is weighed against.
    MAY_RULE_OUT: ClassVar[bool] = True
    channels: list[RetrievalChannel]


class RetrievalUnanswered(Event):
    """Something Argus asked for and could not be told.

    The third silence, and the one `ChannelsUnread` above sets up without
    covering. A channel nobody asked about and a channel that answered with
    nothing already mean opposite things; a channel that was asked and would not
    answer means a third, and without a line of its own it reads as the second -
    as a finding about the service rather than a gap in what Argus knows.

    Published from wherever the asking happens, which is three places that know
    different amounts. So `what_was_asked` is a plain string rather than a tag:
    its publishers speak three vocabularies - a tool the model named, a channel
    the walk read, the shop's own metrics - and a single enumeration over them
    would be a fourth vocabulary that none of them uses.

    `minute` is the one a verdict is being judged on, where there is one. A read
    that failed inside a verification window is not merely a read that failed:
    it is the reason a confirmation took longer than the window it was measured
    over, and a person reading the incident cannot work that out from a line
    that names no minute. `None` everywhere else, for the reason
    `RecoveryChecked` carries its own - the minute belongs to the judgement, not
    to the asking.

    It says nothing about what happens next, and must not: the same fact is a
    pass of a poll that will be tried again, an investigation continuing without
    one channel, and a model recovering on its next turn. Whoever asked decides,
    and this is only the record that they were not answered.

    `because` is what the asking failed with, kept apart from what was asked for
    the reason `RememberingFailed` keeps its refusal apart: a read that timed out
    and one that was refused are fixed by different people, and a subject with
    the reason folded into it reads as neither ("the service's metrics: timed out
    for 10:14" says the timing out lasted a minute).
    """

    kind: Literal["retrieval-unanswered"] = "retrieval-unanswered"
    # A read that did not answer, which a rule-out is weighed against.
    MAY_RULE_OUT: ClassVar[bool] = True
    what_was_asked: str
    because: str | None = None
    minute: str | None = None


class ResultWithheld(Event):
    """Something a tool answered that the model was not shown, because sending
    it would have taken the run past the tokens it may spend.

    In place of the account the answer would otherwise have left - its lines -
    since every reader of those takes them as what the model saw. Without a
    line of its own the answer would leave no trace on the incident's page,
    and a reader could not tell a read that was withheld from one never made.
    Its receipt is kept all the same: it records a call Argus made, and this
    one was made.

    `what_was_asked` is the tool the model called, spelt as `RetrievalUnanswered`
    spells a tool the model named. Not a failure of the channel: it answered,
    and it is the run's room that could not take the answer.
    """

    kind: Literal["result-withheld"] = "result-withheld"
    # An answer nobody read, which a rule-out is weighed against.
    MAY_RULE_OUT: ClassVar[bool] = True
    what_was_asked: str


class OnsetDetected(Event):
    """The minute the incident is judged to have started, named as the bucket
    it was found in."""

    kind: Literal["onset-detected"] = "onset-detected"
    # When the incident began, which rules nothing out.
    MAY_RULE_OUT: ClassVar[bool] = False
    onset: str


class AnchoredOnTheAlarm(Event):
    """The minute an investigation looked from where nothing dated the incident:
    the one the alarm fired in, named as a bucket.

    Its own event rather than an `OnsetDetected` carrying a grade, because it is
    the opposite claim. An onset says when the incident began; this says nobody
    knows, and names the minute every window was anchored on only so that the
    reads after it are not windows around nothing. Said as an onset, a page and
    a postmortem dated the incident from the moment the alarm went off.
    """

    kind: Literal["anchored-on-the-alarm"] = "anchored-on-the-alarm"
    # When the incident began, as the alarm dated it, which rules nothing out.
    MAY_RULE_OUT: ClassVar[bool] = False
    minute: str


class HypothesisFormed(Event):
    """One explanation the Investigator arrived at, as it arrived at it.

    Carries the candidate's own id, so the narration and the walk are the same
    hypothesis seen twice rather than two accounts that have to be reconciled.
    """

    kind: Literal["hypothesis-formed"] = "hypothesis-formed"
    # What Argus made of the evidence, which rules nothing out by being formed.
    MAY_RULE_OUT: ClassVar[bool] = False
    hypothesis_id: UuidStr
    summary: str
    failure_mode: FailureMode | None
    confidence: float | None
    subject: str | None
    # The two ends of the change the candidate blamed, as the Investigator was
    # told them. Values rather than words in `summary`: the narration draws a
    # transition struck-through and picked out, the way the flag table does,
    # and a renderer picking the states out of a sentence cannot tell one from
    # a sentence that merely uses the word.
    from_state: str | None = None
    to_state: str | None = None
    rank: int
    # Which candidate of the incident this is, across every round
    # (`Hypothesis.number`): what the line says it as, here and in the chat,
    # where `rank` restarts with each round and two rounds' first would read
    # as one.
    number: int
    # What the candidate rests on, as the Investigator cited it. A claim
    # published without its evidence is an assertion, and an account of an
    # investigation that shows only conclusions asks its reader to take them on
    # trust - which is the one thing an autonomous agent cannot be given.
    evidence: list[Evidence] = []


class AlarmDisproven(Event):
    """The window held none of what the alarm claimed, and what it was judged on.

    The one event here that reports the absence of an incident. Everything else
    on a timeline says what Argus found or did about something that was
    happening; this says the rule fired about a series the service never moved,
    and that the rule rather than the service is what to look at.

    Its own event rather than a kind of `StatusChanged`, for the reason
    `ActionRecommended` is not a field on `ActionRefused`: a reader given the
    status alone learns that Argus stopped and not why it was entitled to.

    `signals_judged`, the two minutes and `minutes_judged` are the whole of why
    the event exists. A disproof is the only claim in a walk that nothing later
    can check - no recovery confirms it and no next poll contradicts it - so the
    grounds travel with it or they are not recorded anywhere. The count is not
    the span: a window whose readings stop part way through holds fewer minutes
    than its ends suggest, and a reader has to be able to see which they were
    handed.
    """

    kind: Literal["alarm-disproven"] = "alarm-disproven"
    # An alarm found false, which rules its own claim out.
    MAY_RULE_OUT: ClassVar[bool] = True
    condition: str
    signals_judged: tuple[str, ...]
    earliest_minute: str
    latest_minute: str
    minutes_judged: int


class LeadWeighed(Event):
    """The Investigator weighed something a person told it, and found it
    supported, refuted or unverified by what it read - and why.

    Published once the weighing is kept on the incident record, which is what
    a later investigation, Code-Fix and the postmortem read. This is for the
    person who wrote it, who is owed an answer in the thread they wrote in, and
    for the timeline. A lead weighed again is a second event: the record keeps
    the latest, and this keeps every one.
    """

    kind: Literal["lead-weighed"] = "lead-weighed"
    # A lead from the thread, weighed, which a rule-out may rest on.
    MAY_RULE_OUT: ClassVar[bool] = True
    message: Reference
    standing: Standing
    reason: str

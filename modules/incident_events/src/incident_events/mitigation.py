"""The Mitigator's work: the flags it read to act on, the action it chose,
took or was refused, whether the service recovered, and what was undone.

Internal to `incident_events`, which re-exports what a caller outside the
package names.
"""

from __future__ import annotations

from typing import ClassVar, Final, Literal

from core import UuidStr
from evidence_contract import FlagChange, RecordedPlacement, ServiceDependency
from mitigation_contract import (
    ActionType,
    DeployedAgain,
    Platform,
    Refusal,
    Undone,
    Verdict,
)

from incident_events.event import Event, stored_kind_of
from incident_events.investigation import RetrievalUnanswered


class FlagChangesRetrieved(Event):
    """What the flag provider says has changed lately, as the walk read it.

    Its own event rather than a `ChangesRetrieved` with a different kind: this
    is read to *act* on, not to reason with. It carries which flag moved and
    which way, which is what an action is chosen from, where a change event
    carries prose for a model.

    Published only where a history was actually read. A provider that could not
    be reached reports nothing, and nothing is not an empty history - "nobody
    could say what changed" and "nothing changed" are not the same fact.

    The window it was read over rides with it, in wire format as a retrieval's
    does: "none changed" is only true of those minutes. Absent only on an event
    written before it was carried.
    """

    kind: Literal["flag-changes-retrieved"] = "flag-changes-retrieved"
    # The flag provider's history: none by anyone but Argus rules one out.
    MAY_RULE_OUT: ClassVar[bool] = True
    changes: list[FlagChange]
    window_start: str | None = None
    window_end: str | None = None


class PlacementRecorded(Event):
    """Where the alerting service's pods were running, recorded against the
    onset before anything was done.

    Published because it is the basis of an action and the one reading nothing
    else in the record holds: a deployment history says what was deployed, and a
    replica moved to another card with nothing deployed is visible only here. The
    onset travels with it because which pods started at the onset is what the
    placement is read for, and a reader has the event and not the walk.
    """

    kind: Literal["placement-recorded"] = "placement-recorded"
    # Where the replicas ran: none started after the onset rules out a restart.
    MAY_RULE_OUT: ClassVar[bool] = True
    placement: RecordedPlacement


class ActionTaken(Event):
    """A change Argus made to the service, for a candidate.

    Published once the change is made and never before: said ahead of the write,
    an attempt the platform refused was told as done. An attempt that ended
    before its write has no such line; its verdict says what was not done.
    """

    kind: Literal["action-taken"] = "action-taken"
    # What Argus changed and when, which may rule its own change out as the
    # cause of what came before it.
    MAY_RULE_OUT: ClassVar[bool] = True
    hypothesis_id: UuidStr | None
    # The number of the candidate it was for (`Hypothesis.number`), so the line
    # says which: the move to mitigating cannot, and an action read against
    # the wrong candidate is a verdict credited to the wrong cause. `None`
    # where it was for none, and on an event written before it was carried.
    candidate_number: int | None = None
    # The tag, not a free string: every renderer of this event matches on it
    # exhaustively, so a second kind of action is a type error where the words
    # for it are written rather than a row that renders as its own identifier.
    action_type: ActionType
    subject: str | None
    # Which way the subject was moved. Carried because "a flag was changed" is
    # the half of the sentence a reader cannot act on: whether the shop is now
    # serving with the fallback on or off is the whole point of the change, and
    # an account that leaves it out describes a button being pressed. `None`
    # where the action is not a two-state one.
    enabled: bool | None = None
    # The service this action's subject is a dependency of, where it is one -
    # which is to say, where Argus acted on something it was never paged about.
    # `None` is the ordinary incident, in which the subject is the service that
    # alerted and there is nothing to explain.
    #
    # Carried rather than worked out by whoever renders the line. The comparison
    # needs the incident's own alerting service, which an account rendered from
    # events alone does not have, and putting it on every action line so that
    # one kind of line could compare against it would have every publisher
    # restate a fact about the incident on every row it wrote.
    a_dependency_of: str | None = None
    # The card a pin held the deployment to, and `None` for every other kind.
    # Carried beside the subject rather than in it, because the subject of a pin
    # is the service: which card is the half a reader checks against the
    # placement recorded at the onset, and nothing else on the line says it.
    accelerator: str | None = None


class AwaitingRecovery(Event):
    """An action has been taken and the verification wait has begun.

    Published at the moment production has already changed, because that is
    where the account would otherwise go quiet: the flag has moved and nothing
    further is decided until a whole minute has passed and been judged. A
    reader with no line here cannot tell a slow verification from a stuck one.

    `from_minute` is the first minute that began after the change was in force -
    not the one the action fell inside, which is aggregated over seconds either
    side of the change and can only blur the two states together, and not the
    minute after the action where a change takes time to reach the service.

    Published once the service has been read, because `seconds_allowed` is
    measured off its window (§16) rather than configured: said before the first
    reading it would be a guess, and this line is the one a reader takes the
    length of the wait from.

    `until_read_again` is a wait on a blind spot - no minute published from the
    onset to the action - which waits for the minutes to be published again, as
    the look that settles it asks (`RecoveryChecked.read_again`): no level was
    read while they were missing, so none is left to come down from.
    """

    kind: Literal["awaiting-recovery"] = "awaiting-recovery"
    # That a wait on the service began, which rules nothing out -
    # left "may" as before, since False would change which rule-outs are dropped.
    MAY_RULE_OUT: ClassVar[bool] = True
    from_minute: str
    # A float, because it is a span between two instants - how long the clear
    # minutes a recovery must hold run for, from the moment the change arrived.
    seconds_allowed: float
    until_read_again: bool = False


class RecoveryChecked(Event):
    """One look at the service while waiting, and what it saw.

    Carries the judgement rather than the buckets it was made from. A wait
    polls every few seconds over a couple of minutes, and storing the whole
    metrics window each time would record the same numbers a dozen times to
    say one thing that fits in a boolean.

    Two minutes travel here and they are different facts. `minute` is the one
    the verdict is read from - the first whole minute the change was in force
    for, which is about Argus - and `recovered_minute` is the one the metrics
    date the recovery at, which is about the service. Keeping both is what lets
    a reader see that a shop came back at 11:08 and Argus acted at 11:10, and
    the write-up is the only place that difference can currently be seen at all.

    `recovered_minute` is recorded rather than re-derived because it is the one
    measurement nothing downstream can repeat. The postmortem reads a window
    bounded by the incident's close, not the window this wait polled, so a
    second answer computed there would be computed over different minutes - and
    two windows are how one incident comes to carry two recovery times. Read
    from the account, as the onset already is (spec §16).

    Absent on every look that found the service still failing, since those have
    nothing to date, and absent too on a confirmation nothing can date: the
    verdict is reached on a window whose departure need not have persisted.

    `saw_no_minute` is a look that found no minute since the change to judge -
    in the metrics, or in an alert rule's evaluation whose range began before
    it: neither recovered nor still at the incident's level, because nothing
    since the change was measured to say either.

    `read_again` is a look that found the service's minutes published again
    where none had been from the onset to the action - a blind spot's
    recovery, which is its rows returning rather than a level falling. There
    `recovered_minute` is the first minute carrying a row again, and the line
    says that rather than a level the service was never read at.

    `fails_more` is a look that found more of the service's requests failing than
    before the change. Not recovered, and not still at the incident's level either:
    what the change was made for may have ended, and this began with it.
    """

    kind: Literal["recovery-checked"] = "recovery-checked"
    # A look at the service after an action, which may rule out a
    # recovery that came before it.
    MAY_RULE_OUT: ClassVar[bool] = True
    minute: str
    recovered: bool
    recovered_minute: str | None = None
    saw_no_minute: bool = False
    read_again: bool = False
    fails_more: bool = False


class VerdictReached(Event):
    """What the service said about an action once it had been measured.

    The verdict is carried as the value rather than as its spelling: the
    answers already have a name in this system, and an event typed `str` is
    one every reader downstream has to recognise a word in - which is how a
    page and a policy end up matching on different sets of them.

    Which action it was, and whether it was performed at all. An attempt that
    ended before its write is announced by nothing else - the announcement is
    made only once a change is - so this is the one line that says what was
    reached for and not done. Defaulted for an event written before they were
    carried: what it named then was a performed action's verdict.
    """

    kind: Literal["verdict-reached"] = "verdict-reached"
    # What an action came to, which the write-up leaves the model to weigh.
    MAY_RULE_OUT: ClassVar[bool] = True
    hypothesis_id: UuidStr | None
    # The number of the candidate the action was for, as `ActionTaken` carries
    # it: an attempt that ended before its write is said by this line alone.
    candidate_number: int | None = None
    outcome: Verdict
    action_type: ActionType | None = None
    subject: str | None = None
    performed: bool = True
    # Why it was not performed, in the tier's own words, where it was not and a
    # tier said: the one reason a reader of this line has for an explanation
    # passed over untested. `None` for a performed action and a person's stop.
    not_performed_because: str | None = None
    # What putting the change back did, where the attempt was refuted and put
    # it back, and the undo's own words for it - said on this line because
    # nothing else live says it: "monthly-spend-feature was put back ON".
    # `None` where no undo was attempted.
    undone: Undone | None = None
    undone_detail: str | None = None
    # Whether this attempt judged the action: false where the wait never read
    # the service, and for a stop whatever it read before it. A wait whose
    # every look went unanswered escalates with the word a refutation whose
    # undo failed escalates with, and only the second judged anything.
    judged: bool = True


class CandidateSelected(Event):
    """The walk moved on to the next explanation worth testing.

    Which candidate is under test now is not derivable from the ranked list the
    investigation published: the walk skips any it cannot act on, so a reader
    following along has no way to work out which explanation an attempt belongs
    to.

    Not its words: they are the Investigator's claims, said by the candidate's
    own line, which the id finds however much the list has grown since.
    """

    kind: Literal["candidate-selected"] = "candidate-selected"
    # Which candidate is tried next, which rules nothing out.
    MAY_RULE_OUT: ClassVar[bool] = False
    hypothesis_id: UuidStr
    # The number of the candidate (`Hypothesis.number`), so the line names it as
    # every line acting for it does. `None` on an event written before it was
    # carried.
    candidate_number: int | None = None


class ActionRefused(Event):
    """An action was proposed and Argus declined to take it - at the gate, or
    at the claim, where another change to the same subject may still stand.

    The autonomy boundary holding is the most important thing Argus publishes
    about itself (spec §13): every other event says what it did, and this says
    what it declined to do and why. The reason is carried as the value for the
    reason a verdict is - two refusals mean different things to whoever reads
    them, and a page comparing sentences would eventually match neither.
    """

    kind: Literal["action-refused"] = "action-refused"
    # Why the gate declined an action, which rules nothing out -
    # left "may" as before, since False would change which rule-outs are dropped.
    MAY_RULE_OUT: ClassVar[bool] = True
    # Absent where the walk reached the gate with no candidate at all: the
    # proposal answers a hypothesis it does not have with no action, and the
    # gate then refuses an action nobody proposed. Nullable for the reason
    # `ActionTaken` and `VerdictReached` are - a refusal with nothing to pin it
    # to is still a refusal, and skipping it would leave the gap this event
    # exists to close.
    hypothesis_id: UuidStr | None
    # The number of the candidate the refused action was for, as `ActionTaken`
    # carries it: a chat with no candidate panel cannot tell a later round's
    # refusal from the first's otherwise, nor two refused for one reason apart.
    candidate_number: int | None = None
    refusal: Refusal
    # The register's entry for the service whose fault it is, where the refusal
    # is that the failure is another company's and the register lists the
    # service the candidate blames: whom to ask is the one thing anybody can act
    # on. Absent for every other refusal, and for one whose service the register
    # does not list.
    dependency: ServiceDependency | None = None
    # The incident whose change is open on the subject, where the refusal is the
    # claim's (`SUBJECT_ALREADY_OPEN`) and one was found to name - this
    # incident's own included. Absent for every other refusal. The page links
    # it, which is where a reader sees when the subject frees.
    open_in: UuidStr | None = None
    # The revision the candidate blames and the one that runs, where the refusal is that
    # another was deployed since the incident began: whether to go back twice or forward
    # is a person's to choose between the two. Absent for every other refusal.
    deployed_again: DeployedAgain | None = None


class ActionRecommended(Event):
    """An action Argus worked out, declined to take, and is handing on.

    The other half of the refusal beside it. That one says something did not
    happen and why; this is the only thing that says what should. An incident
    that published the refusal alone would report a cause, a reason for
    inaction, and no next step - which is worse than escalating, because
    escalation at least announces that a person is needed.

    Its own event rather than a field on `ActionRefused`, because most
    refusals have nothing to recommend: they reject the action itself, and
    a reader told to go and do the thing Argus was stopped from doing would be
    told to cross the boundary Argus just held.

    `action_type` and `subject` mirror `ActionTaken` for the reason that one
    carries them - the tag is what a renderer matches on, and the subject is
    the half a person can act on. "Revert a feature flag" is not something
    anybody can go and do; the flag's name is.
    """

    kind: Literal["action-recommended"] = "action-recommended"
    # A next step handed to a person, which rules nothing out -
    # left "may" as before, since False would change which rule-outs are dropped.
    MAY_RULE_OUT: ClassVar[bool] = True
    hypothesis_id: UuidStr | None
    # The number of the candidate the recommendation answers, for the reason
    # the refusal beside it carries one.
    candidate_number: int | None = None
    action_type: ActionType
    subject: str | None


class PlatformUnavailable(Event):
    """A platform Argus acts through did not answer, and what went with it.

    The account of a thing that is never about one action. Most generic
    mitigations reach the estate through the deployment platform, so one that
    is not answering has taken all of those away at once - and an incident
    that was then mitigated by an action on a live platform reads, without
    this, as though Argus simply preferred that action. Which is the record
    misstating the reasoning it exists to hold.

    One per incident and not one per candidate passed over. The fact is about the
    platform, and repeated against each candidate it teaches a reader to skim
    exactly the sentence that explains the outcome.

    Named for the platform rather than for the refusal a tool raised. That
    refusal is `ChangeRefusalKind.PLATFORM_UNREACHABLE`, and this is what the
    incident's record says happened; one name for both is one a reader will
    eventually take for the other.

    `actions_unavailable` is carried rather than looked up from the mapping that
    holds it, though the two agree today. An event is read months later without
    the code that published it, and a further mitigation added in between changes
    what the platform carries *now* - it must not change what an incident from
    before it says went away then.
    """

    kind: Literal["platform-unavailable"] = "platform-unavailable"
    # A platform that did not answer, which a rule-out is weighed against.
    MAY_RULE_OUT: ClassVar[bool] = True
    platform: Platform
    actions_unavailable: list[ActionType]


class MitigationResumed(Event):
    """A restarted walk found this candidate's verdict already recorded.

    The account of a gap rather than of a decision. The verdict was reached and
    published by the walk that took the action; this says that a second walk
    picked the incident up and read that answer back rather than acting again -
    which is how a reader tells "Argus tried once" from "Argus tried twice".
    """

    kind: Literal["mitigation-resumed"] = "mitigation-resumed"
    # A resumed walk catching up with its verdict, which rules nothing out -
    # left "may" as before, since False would change which rule-outs are dropped.
    MAY_RULE_OUT: ClassVar[bool] = True
    hypothesis_id: UuidStr
    outcome: Verdict


class ChangeUndone(Event):
    """One change an incident made or may have made, put back - or found to be
    nothing of Argus's to put back.

    Published per change rather than per withdrawal, because an incident that
    changed three flags and restored two of them is not a withdrawal that
    worked. The outcome is carried as the value: "nothing was written" has
    several meanings here, and they are the difference between somebody else
    owning the flag now, nobody being able to read it, and there being nothing
    to put back.
    """

    kind: Literal["change-undone"] = "change-undone"
    # What a put-back did, which may rule out Argus's change as still
    # standing.
    MAY_RULE_OUT: ClassVar[bool] = True
    # What was put back, whatever kind of thing it is. `subject` rather than
    # `flag` because it is the word the rest of the model already uses for
    # this - `ActionIdentity.subject`, `ActionKind.subject` - and a flag was only
    # ever one of the things an action acts on. A rolled-back deployment is
    # put back by service.
    subject: str
    outcome: Undone
    detail: str


# What a step run again keeps of its account: every line up to the last of
# these, or of a look that went unanswered (`the_minute_judged`). An attempt is
# picked up from its claim, so the change it made, the looks it took, answered
# or not, and the verdict it reached are not said a second time, and what led up
# to them stands with them. Only an attempt says any of them, so every other
# step is taken back whole.
KINDS_A_STEP_RUN_AGAIN_KEEPS: Final[tuple[str, ...]] = tuple(
    stored_kind_of(event)
    for event in (ActionTaken, RecoveryChecked, VerdictReached)
)

def the_minute_judged(event: Event) -> str | None:
    """The minute of a verdict an unanswered look was taken for, or `None` for any
    other line.

    What such a look is kept by when its step is run again, as the kinds above are
    kept by what they are: an attempt took it and was not answered. An
    investigation's read that went unanswered names no minute, and is asked again.
    """
    return event.minute if isinstance(event, RetrievalUnanswered) else None

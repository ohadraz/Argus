"""Why an action was not taken, said as a value rather than as a sentence.

A refusal is Argus declining to take an action, wherever it declined it: the
tier gate, judging the action, or the claim, finding another change to the same
subject that may still stand. One word for both, because every reader - the
timeline, Slack, the candidate's row and the postmortem's declined step - reads
them as the same kind of thing: a step the incident ended by, not taken.

The tier gate refuses for several reasons and they are not the same finding: an
investigation that produced nothing to act on has run out of ideas, one that
produced an action nobody has pre-authorised ran into the boundary Argus is built
around, and one that produced an admitted action aimed somewhere Argus may not
touch ran into a different boundary entirely. A reader following an incident needs
to know which of those happened, and so does anything counting how often a
boundary is what stopped a walk.

They are also not equally a reason to change anything. One asks for more
evidence, one asks whether a kind of action should be pre-authorised, and one asks
whether a register entry is right. What is true of each stands in one record beside
it (`WHAT_IS_TRUE_OF`): its sentence, where it leaves the walk, and what a reader is
told besides.

Here rather than beside the gate, for the reason `Verdict` is here: the gate
names it, the published event carries it, and a vocabulary kept inside one of
those is one the other reads by comparing spellings.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import Final

from evidence_contract import AudienceChange
from pydantic import BaseModel, ConfigDict


class Refusal(StrEnum):
    """What stopped Argus taking a proposed action - at the gate, or at the
    claim.

    The prose a reader sees is derived from this rather than stored beside it.
    Two sentences that must agree with one value is one of them eventually
    disagreeing.
    """

    # There was a mitigation for this cause and the evidence did not say what
    # to act on - a candidate naming nothing, a dependency nobody named, a
    # placement that names no one card. Not a failure of the gate: there was
    # never an action for it to judge, and what is missing is evidence.
    NO_MITIGATION_PROPOSED = "no-mitigation-proposed"
    # The candidate named the change it blames, and the record of what changed
    # holds no such change - a flag the provider never recorded moving. Not the
    # silence above, though it too reaches the gate with no action: the
    # candidate said what to undo, and only the record could say which way to
    # put it back. Said as that silence, a write-up read it as Argus having no
    # mitigation for a flag and never told a person to switch the flag off.
    NAMED_CHANGE_NOT_RECORDED = "named-change-not-recorded"
    # The candidate named a change the record does hold, and more than one
    # revision made it by the time the incident began: undoing one leaves the
    # other. Not the first silence, though it reaches the gate as that one does:
    # said as evidence that named nothing, it would send a reader looking for a
    # change the incident already has, where what is owed is choosing.
    CARRIED_BY_SEVERAL_DEPLOYS = "carried-by-several-deploys"
    # A record the mitigation is worked out from could not be read. A value for
    # each answer and not one for all, because a sentence is made from its value
    # alone and has to say which system did not answer. Not the first silence:
    # the candidate may have named everything it had to.
    FLAG_HISTORY_NOT_READ = "flag-history-not-read"
    DEPLOY_HISTORY_NOT_READ = "deploy-history-not-read"
    # Both, for a cause that either kind of change can have. Said as one of the
    # two, a person who read that one would think there was nothing else to read.
    NEITHER_HISTORY_READ = "neither-history-read"
    PLACEMENT_NOT_READ = "placement-not-read"
    # The candidate named a flag the record does hold, and somebody has put it
    # back since the incident began. Nothing is missing and nothing is owed:
    # undoing the newest change would bring the fault back. Said as the first
    # silence, a reader would go looking for evidence the incident already has.
    FLAG_ALREADY_PUT_BACK = "flag-already-put-back"
    # The candidate named a flag the record does hold, and every change of it that was
    # read came after the incident began, so none of them began it. The newest may be a
    # person's repair, and undoing that would bring the fault back. Not
    # `NAMED_CHANGE_NOT_RECORDED`: the record holds the flag, and a reader sent to look
    # for a missing change would find one.
    FLAG_CHANGED_ONLY_SINCE = "flag-changed-only-since"
    # The candidate named a flag the record does hold, and what changed of it was who gets
    # it, with no switch before it to undo. Not `NAMED_CHANGE_NOT_RECORDED`: the record
    # holds the change and what it was before, and only the hand that puts it back is
    # missing, since Argus switches a flag on or off and nothing else.
    FLAG_AUDIENCE_CHANGED = "flag-audience-changed"
    # A rollback answers the candidate, and what runs is a revision deployed since the
    # incident began: the platform goes back from the newest, so it would take that one
    # away, which may hold a repair, and return the service to the one that is blamed.
    DEPLOYED_AGAIN_SINCE = "deployed-again-since"
    # A rollback answers the candidate, and the newest deployment is not the one it
    # blames: what a rollback takes away is somebody's other change, and the blamed one
    # still runs under whatever it returns to. Not the one above, whose sentence says when
    # the newest came and where a rollback lands, and both can be false here.
    NEWEST_DEPLOY_NOT_BLAMED = "newest-deploy-not-blamed"
    # The cause is known and the fault is in a service another company runs, which
    # nothing Argus may do reaches. Another silence that reaches the gate with
    # no action, and a different thing to say to whoever picks the incident up:
    # not "work out what to do" but "this is not ours to do anything about".
    SOMEBODY_ELSES_SERVICE = "somebody-elses-service"
    # The cause is known and an action reaches it - and taking that action would
    # undo a change somebody meant. A rollback of a deliberate rename brings the
    # monitoring's sight back by taking the rename away, and what is owed instead
    # is the monitoring brought up to the change. Not one refusal with the one
    # above, though both reach the gate with no action: said as "nothing Argus
    # can do", this one is false - there is something, and it was declined - and
    # a reader who believed it would write that Argus could not act.
    WOULD_UNDO_A_MEANT_CHANGE = "would-undo-a-meant-change"
    # There is something to do and nobody has pre-authorised doing it. The one
    # refusal that is the autonomy boundary doing its job (spec §13): the set of
    # generic mitigations is closed, and a kind absent from it is one nobody has
    # argued for rather than one that happens not to be listed yet.
    NOT_A_GENERIC_MITIGATION = "not-a-generic-mitigation"
    # There is something to do, its kind is pre-authorised, and the service it
    # is addressed to is not one Argus may touch. The only refusal that is about
    # the *instance* rather than the kind, and it exists because a mitigation
    # can now be aimed at a service the alert never named: an address that came
    # from an investigation can be a third party's, somewhere else in the estate,
    # or prose a model mistook for a hostname.
    #
    # Distinct from NOT_A_GENERIC_MITIGATION, and the distinction is what a
    # reader does next. That one says Argus does not do this kind of thing, and
    # is answered by somebody widening a declared set; this says Argus does not
    # touch that, and is usually answered by somebody correcting an entry in the
    # service register.
    OUTSIDE_WHAT_ARGUS_MAY_TOUCH = "outside-what-argus-may-touch"
    # There is something to do, its kind is pre-authorised, the subject is
    # Argus's to touch - and nothing could tell Argus afterwards whether it
    # worked. This one and the next two are the only refusals about the *evidence
    # after* the action rather than about the action itself, and none is a
    # judgement on the proposal at all: the action may be exactly right, and
    # taking it would still be taking it blind.
    #
    # What makes it necessary is an incident found by something other than a
    # series. Every mitigation Argus takes is watched for in the minutes after
    # it, and where the only thing that would answer is a check somebody else
    # runs on a schedule of their own, those minutes carry nothing and the next
    # answer is days away. An action reported as taken and never judged is worse
    # than one not taken, because the incident looks handled.
    #
    # Distinct from the three above it in where it leaves the walk. Each of those
    # rejects a particular action, so the next candidate is worth reaching for;
    # each of these rejects the possibility of confirming any action on this
    # incident, and a second candidate is no better placed than the first.
    NOTHING_COULD_CONFIRM_IT = "nothing-could-confirm-it"
    # The same action and the same doubt, for another reason: the metrics could
    # not be read, so whether the readings cover the incident is not known. Not
    # the one above, which is a finding about the service. This is one about the
    # read, and a reader goes to the metrics and not to the check.
    METRICS_NOT_READ = "metrics-not-read"
    # The same action again, on a service that came back while its cause was being looked
    # for or an earlier candidate tried. Taken, it would be watched, found to have worked
    # and left in place, for a recovery that somebody else made. Like the two above it, a
    # finding about the incident and not about the action, so the next candidate meets it
    # too.
    THE_SERVICE_CAME_BACK = "the-service-came-back"
    # A scale-out, on a service that already runs as many replicas as its autoscaler may
    # ask for: the autoscaler takes back every one added, so nothing would be measured.
    # The shortfall is real and more capacity answers it, but the ceiling is somebody's
    # limit on what the service may use, and raising it is theirs.
    AT_ITS_AUTOSCALER_S_CEILING = "at-its-autoscaler-s-ceiling"
    # The one refusal the claim makes rather than the gate: another change of
    # Argus's to the same subject is still being made or judged, or may still
    # be in place - another incident's, or this one's own from an earlier
    # candidate. Two changes open on one subject undo each other: one's
    # put-back takes the other's away, and one's wait measures the other's
    # change. Not a judgement on the action, which may be exactly right.
    SUBJECT_ALREADY_OPEN = "subject-already-open"


class AfterARefusal(StrEnum):
    """Where a refusal leaves the walk.

    One answer and not two: a recommendation the trying goes on past, or two endings at
    once, is a move the walk does not have.
    """

    # It was about this action, and the explanations after this one may be answered by
    # another.
    THE_NEXT_CANDIDATE = "the-next-candidate"
    # The trying ends, and something is left for a person to do: the gate recommends the
    # action, or the raising of the ceiling that held it back (`what_is_recommended`), and
    # the review names the item it is done under.
    THE_ACTION_RECOMMENDED = "the-action-recommended"
    # The trying ends with nothing recommended: the diagnosis says Argus takes nothing for
    # this kind of failure, for one reason or the other. What differs is the sentence, and a
    # reader's next call.
    NOTHING_FOR_THE_MODE = "nothing-for-the-mode"


class SaidBeside(StrEnum):
    """What is said after a refusal's sentence that differs from one event to the next.

    The sentence is made from the refusal alone, so what only this incident can fill in
    travels on the published event, in a field for each of these.
    """

    NOTHING = "nothing"
    # The register's entry for the service whose fault it is.
    WHOM_TO_ASK = "whom-to-ask"
    # The incident whose change is open on the subject (`whose_open_change`).
    WHOSE_OPEN_CHANGE = "whose-open-change"
    # The one blamed and the one that runs (`which_revisions`).
    WHICH_REVISIONS = "which-revisions"
    # Who got the flag before the change and who gets it since (`which_audience`).
    BOTH_SETTINGS = "both-settings"
    # The most replicas the autoscaler may ask for (`which_ceiling`).
    THE_CEILING = "the-ceiling"


@dataclass(frozen=True, kw_only=True)
class RefusalFacts:
    """What is true of one refusal, for everybody who asks something of it."""

    # Why Argus refused, as the timeline, a candidate's row and the review all say it. It
    # carries its own subject, so it reads after "Refused to act - ", as a row on its own,
    # and as a review's reason, where no line before it lends a bare "it" or "the action" a
    # meaning.
    sentence: str
    then: AfterARefusal
    # Whether what comes next is a person's to do. Where it is not, the analysis is short of
    # what it needed.
    a_person_s_next: bool = True
    # The records nobody could read, as the walk says them where every candidate was refused
    # for one. The gate goes on past such a refusal: the next candidate may need another
    # record, or none.
    unread: tuple[str, ...] = ()
    beside: SaidBeside = SaidBeside.NOTHING


_THE_FLAGS_HISTORY: Final = "the history of the flags"
_THE_DEPLOYS_HISTORY: Final = "the history of the deploys"

# What is true of each refusal, in one place: a new one is a member above and its record
# here, and whoever reads a refusal asks the record. One with none stops this module's
# import (`refuse_a_refusal_without_its_facts`).
WHAT_IS_TRUE_OF: Final[Mapping[Refusal, RefusalFacts]] = {
    # Said as what was missing rather than as what did not happen. "No
    # mitigation was proposed" reads as Argus having none for the candidate,
    # and a reader who believed it would ask for one to be built.
    Refusal.NO_MITIGATION_PROPOSED: RefusalFacts(
        sentence="nothing in the evidence said what to act on to test the candidate",
        then=AfterARefusal.THE_NEXT_CANDIDATE,
        # Evidence missing. Every other reason is a boundary of Argus's.
        a_person_s_next=False
    ),
    # The person, because the next step is theirs: the candidate says what to
    # undo, and nothing Argus read says which way.
    Refusal.NAMED_CHANGE_NOT_RECORDED: RefusalFacts(
        sentence="the change the candidate names is not in the record of what changed, so "
                 "undoing it is left to a person",
        then=AfterARefusal.THE_NEXT_CANDIDATE
    ),
    # What there is to choose between, so the person choosing starts from the deploys.
    Refusal.CARRIED_BY_SEVERAL_DEPLOYS: RefusalFacts(
        sentence="several recorded deploys made the change the candidate names, and nothing "
                 "says which to undo",
        then=AfterARefusal.THE_NEXT_CANDIDATE
    ),
    # Which system did not answer, because the person's first step is to read it.
    Refusal.FLAG_HISTORY_NOT_READ: RefusalFacts(
        sentence="the history of the flags could not be read, so undoing the change the "
                 "candidate names is left to a person",
        then=AfterARefusal.THE_NEXT_CANDIDATE,
        unread=(_THE_FLAGS_HISTORY,)
    ),
    Refusal.DEPLOY_HISTORY_NOT_READ: RefusalFacts(
        sentence="the history of the deploys could not be read, so undoing the change the "
                 "candidate names is left to a person",
        then=AfterARefusal.THE_NEXT_CANDIDATE,
        unread=(_THE_DEPLOYS_HISTORY,)
    ),
    Refusal.NEITHER_HISTORY_READ: RefusalFacts(
        sentence="neither the history of the flags nor the history of the deploys could be "
                 "read, so undoing the change the candidate names is left to a person",
        then=AfterARefusal.THE_NEXT_CANDIDATE,
        unread=(_THE_FLAGS_HISTORY, _THE_DEPLOYS_HISTORY)
    ),
    Refusal.PLACEMENT_NOT_READ: RefusalFacts(
        sentence="where the service's replicas run could not be read, so holding them to one "
                 "card is left to a person",
        then=AfterARefusal.THE_NEXT_CANDIDATE,
        unread=("where the service's replicas run",)
    ),
    # What somebody else already did, so nobody goes to do it again.
    Refusal.FLAG_ALREADY_PUT_BACK: RefusalFacts(
        sentence="the flag was already put back, so there is nothing to undo",
        then=AfterARefusal.THE_NEXT_CANDIDATE
    ),
    # What was read and when it came, so the person looks further back for the change
    # that began the incident and leaves the later one alone until they have.
    Refusal.FLAG_CHANGED_ONLY_SINCE: RefusalFacts(
        sentence="the flag the candidate names was read as changing only after the incident "
                 "began, so undoing it is left to a person",
        then=AfterARefusal.THE_NEXT_CANDIDATE
    ),
    # What Argus can do to a flag, so the person knows the change is theirs to put back.
    Refusal.FLAG_AUDIENCE_CHANGED: RefusalFacts(
        sentence="the change the candidate names is to who gets the flag, and Argus only "
                 "switches a flag on or off, so putting it back is left to a person",
        then=AfterARefusal.THE_NEXT_CANDIDATE,
        beside=SaidBeside.BOTH_SETTINGS
    ),
    # A person chooses between going back twice and going forward, so which two revisions
    # is said beside it.
    Refusal.DEPLOYED_AGAIN_SINCE: RefusalFacts(
        sentence="another revision was deployed after the incident began, so a rollback would "
                 "return the service to the one the candidate blames",
        then=AfterARefusal.THE_NEXT_CANDIDATE,
        beside=SaidBeside.WHICH_REVISIONS
    ),
    # What a rollback would do, so nobody sent to finish the job by hand rolls back once
    # and thinks it done.
    Refusal.NEWEST_DEPLOY_NOT_BLAMED: RefusalFacts(
        sentence="the newest deployment is not the one the candidate blames, so a rollback "
                 "would take another change away and leave that one in place",
        then=AfterARefusal.THE_NEXT_CANDIDATE,
        beside=SaidBeside.WHICH_REVISIONS
    ),
    # Said as what it is rather than as an absence. These two are Argus having
    # understood the incident and taking nothing for it - a reader who took
    # either for a thin investigation would go looking for evidence instead of
    # for whoever can act. And each says its own reason, because the two send a
    # reader to different people: whoever can call the third party, or whoever
    # owns the monitoring that did not follow a change somebody meant. Said of
    # the second as "nothing Argus can do", it was false - a rollback reaches it
    # and was declined - and a model reading it wrote that Argus could not act.
    Refusal.SOMEBODY_ELSES_SERVICE: RefusalFacts(
        sentence="the failure is in a service another company runs, and nothing Argus can do "
                 "reaches it",
        then=AfterARefusal.NOTHING_FOR_THE_MODE,
        beside=SaidBeside.WHOM_TO_ASK
    ),
    Refusal.WOULD_UNDO_A_MEANT_CHANGE: RefusalFacts(
        sentence="the only action that would test the candidate undoes a change that was made "
                 "on purpose",
        then=AfterARefusal.NOTHING_FOR_THE_MODE
    ),
    # The kind, because the kind is what somebody widens.
    Refusal.NOT_A_GENERIC_MITIGATION: RefusalFacts(
        sentence="the action that would test the candidate is not of a kind Argus may take "
                 "unasked",
        then=AfterARefusal.THE_NEXT_CANDIDATE
    ),
    # Said as the estate rather than as the action, because that is the half
    # somebody can correct. The kind was fine and the address was not, and a
    # reader who read this as "Argus may not do that" would go looking at the
    # declared set instead of at the service register.
    Refusal.OUTSIDE_WHAT_ARGUS_MAY_TOUCH: RefusalFacts(
        sentence="the action that would test the candidate is addressed to a service outside "
                 "the estate Argus may act on",
        then=AfterARefusal.THE_NEXT_CANDIDATE
    ),
    # Said as what nobody could find out rather than as what Argus declined,
    # because the action is not what was wrong with it. A reader who took this
    # for Argus doubting the diagnosis would go looking for better evidence of
    # the cause; what is missing is evidence of the *outcome*, which no amount
    # of investigating supplies. The action still stands, and somebody has to
    # take it.
    Refusal.NOTHING_COULD_CONFIRM_IT: RefusalFacts(
        sentence="nothing would say whether the action that would test the candidate worked "
                 "inside the time Argus waits, so it is recommended rather than taken",
        then=AfterARefusal.THE_ACTION_RECOMMENDED
    ),
    # What went unread, because the person's first step is to read it. Not in `unread`: the
    # records there are what an action is worked out from, and say why the walk had none to
    # try. Here there is one, and it is recommended.
    Refusal.METRICS_NOT_READ: RefusalFacts(
        sentence="the metrics could not be read, so nothing says whether the action that would "
                 "test the candidate could be confirmed, and it is recommended rather than "
                 "taken",
        then=AfterARefusal.THE_ACTION_RECOMMENDED
    ),
    # What ended before the action, so a person asks what brought the service back first.
    Refusal.THE_SERVICE_CAME_BACK: RefusalFacts(
        sentence="the service came back before the action that would test the candidate was "
                 "taken, so nothing would say whether it worked, and it is recommended rather "
                 "than taken",
        then=AfterARefusal.THE_ACTION_RECOMMENDED
    ),
    # What is recommended, because it is not the action: scaled out by hand, the service
    # would lose the replicas the same way.
    Refusal.AT_ITS_AUTOSCALER_S_CEILING: RefusalFacts(
        sentence="the service already runs as many replicas as its autoscaler may ask for, so "
                 "more would be taken back, and raising that ceiling is recommended rather "
                 "than done",
        then=AfterARefusal.THE_ACTION_RECOMMENDED,
        beside=SaidBeside.THE_CEILING
    ),
    # Said with no incident in it, because the review and the candidate's row
    # read it with no event to name one from: whose change it is travels on the
    # event. Nor when the subject frees - for a withdrawn holder, an early
    # put-back and a change still being judged, every wording of that is false
    # somewhere.
    Refusal.SUBJECT_ALREADY_OPEN: RefusalFacts(
        sentence="another change of Argus's to the same thing is in progress or may still be "
                 "in place, so it was left alone",
        then=AfterARefusal.THE_NEXT_CANDIDATE,
        beside=SaidBeside.WHOSE_OPEN_CHANGE
    )
}


def refuse_a_refusal_without_its_facts(with_facts: Iterable[str]) -> None:
    """Raises `TypeError` where the refusals `with_facts` are not every one there is, or
    name one there is not.

    The members say what the refusals are and the table is a second declaration of them. One
    in the first alone would be found out as an incident acts, by a gate that could not say
    why it refused. So this module refuses to import where they differ.
    """
    there_are, have_facts = {refusal.value for refusal in Refusal}, {*map(str, with_facts)}
    if there_are != have_facts:
        raise TypeError(
            f"these refusals have no facts: {sorted(there_are - have_facts)}, and these facts "
            f"are of no refusal: {sorted(have_facts - there_are)}"
        )


refuse_a_refusal_without_its_facts(WHAT_IS_TRUE_OF)

# How a sentence names an incident: the first characters of its id, enough to
# find it by on the page.
_SHORT_INCIDENT_ID: Final = 8


class DeployedAgain(BaseModel):
    """Two revisions of a service: the one an incident is put down to, and the one
    deployed since that runs now."""

    model_config = ConfigDict(frozen=True)

    began_with: str
    running: str


def why_it_was_refused(refusal: Refusal) -> str:
    """The one sentence every reader says a refusal in: three spellings of one reason read
    as three reasons."""
    return WHAT_IS_TRUE_OF[refusal].sentence


def whose_open_change(open_in: str | None, refused_in: str) -> str:
    """What is said after a `SUBJECT_ALREADY_OPEN` refusal's sentence: whose the
    change open on the subject is - another incident's, by its short id; this
    one's own, from an earlier candidate; or nothing, where none was found to
    name.

    Here beside the sentence rather than in narration, because the walk's own
    record of the attempt says the same two parts as the line does.
    """
    if open_in is None:
        return ""

    if open_in == refused_in:
        return " - this incident's own, from earlier"

    return f" - incident {an_incident_said_short(open_in)}'s"


def which_revisions(deployed: DeployedAgain | None) -> str:
    """What is said after the sentence of a refusal about two revisions
    (`SaidBeside.WHICH_REVISIONS`): the one the incident began with and the one that runs, or
    nothing where neither was kept."""
    return ("" if deployed is None else
            f" - [{deployed.began_with}] is blamed, and [{deployed.running}] is running")


def which_ceiling(ceiling: int | None) -> str:
    """What is said after an `AT_ITS_AUTOSCALER_S_CEILING` refusal's sentence: the most
    replicas the autoscaler may ask for, or nothing where it was not kept."""
    return "" if ceiling is None else f" - its ceiling is [{ceiling}]"


def which_audience(changed: AudienceChange | None) -> str:
    """What is said after a `FLAG_AUDIENCE_CHANGED` refusal's sentence: the flag, who got it
    before the change and who gets it since, and by whom where that is known - or nothing
    where the change was not kept."""
    if changed is None:
        return ""

    return (f" - [{changed.flag}] went from {changed.before} to {changed.after}"
            + (f", by {changed.actor}" if changed.actor else ""))


def an_incident_said_short(incident_id: str) -> str:
    """An incident's id as a sentence names it: its first characters, enough
    to find it by on the page, which links the whole id."""
    return incident_id[:_SHORT_INCIDENT_ID]

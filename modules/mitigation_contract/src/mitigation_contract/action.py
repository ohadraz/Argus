"""The kinds of action Argus may take, and what comes of one.

Each kind is a type (`ActionKind`) that says what it changes, through which platform,
and what it leaves to put back, so a reader asks the kind and keeps no table of its own.
Around them are what the tiers answer with once an action is performed or put back, the
verdict an attempt reaches, and what an action is known by when somebody asks whether it
was done before (`ActionIdentity`). Which kinds Argus may take unasked is not here: that
is the Mitigator's policy (`mitigation.autonomy`).
"""

from __future__ import annotations

from abc import abstractmethod
from enum import StrEnum
from typing import Annotated, Any, ClassVar, Final, Literal, get_args, override

from pydantic import BaseModel, Field, GetCoreSchemaHandler, ValidationError, model_validator
from pydantic_core import CoreSchema, core_schema

from mitigation_contract.named_service import KEPT_UNDER_ITS_KEY, TheService
from mitigation_contract.undo_descriptor import FlagUndo, UndoDescriptor
from mitigation_contract.undone import Undone


class Verdict(StrEnum):
    """What an attempted mitigation says about the hypothesis behind it.

    `CONFIRMED` and `REFUTED` are the two answers spec §7.3 asks Mitigation
    for. A confirmed action resolves the incident; a refuted one leaves it
    where it was, in `mitigating`, for the next explanation on the list.
    `ESCALATED` is not a third opinion on the hypothesis - it means no verdict
    was reached at all, because nothing could be done or because the
    environment was left in a state Argus cannot account for.

    `STOPPED` is the other way no verdict is reached: the action was taken and
    then left unjudged, because a person ended the incident - resolved it or took
    it back - while the service was still being watched. Not named for either
    ending, because it is both: the record says the judging stopped, and the
    incident's own status says why. It is not `REFUTED` - nothing was judged, and
    recording evidence against a hypothesis nobody finished testing is the one
    thing a stopped experiment must not leave behind. The change it made is
    still out there, which is why the outcome carries its undo descriptor.

    `NOT_ATTEMPTED` is no verdict either, and the walk goes on. The action was admitted
    and then refused by the tier that performs it, because the action itself is
    exhausted: a deployment already at the most replicas Argus may ask for, an
    autoscaler whose floor already meets its ceiling. Nothing is broken and nothing was
    changed.

    It is neither of the two it would otherwise collapse into, and both
    collapses cost something real. `ESCALATED` stops the walk, so an incident
    whose second candidate is a flag toggle Argus could revert in seconds
    reaches a human because its first candidate had no capacity left to add.
    `REFUTED` would be worse: it means "this explanation was tested and did not
    hold", so recording it for an action that never ran puts a measurement in
    the record that never happened, and the postmortem then says the evidence
    ruled a cause out when nothing ruled it out.

    So it says what is true - the action could not be taken, and the cause is
    still open - and the walk moves to its next candidate on those terms.

    `PLATFORM_UNREACHABLE` is the only one that is not about the action at all. The tier
    was reached and the platform it would have acted through was not, so nothing was
    asked and nothing was changed. It keeps the walk moving like `NOT_ATTEMPTED`, and
    says something `NOT_ATTEMPTED` cannot: that every *other* action through that
    platform is unavailable too, which is what lets a walk pass over three candidates
    and reach for the fourth instead of ending. Folded into `NOT_ATTEMPTED` it would
    make that member cover two reasons - a bound reached, and a platform that never
    answered - and a postmortem reading it would report a bound nothing ever hit.
    """

    CONFIRMED = "confirmed"
    REFUTED = "refuted"
    ESCALATED = "escalated"
    STOPPED = "stopped"
    NOT_ATTEMPTED = "not-attempted"
    PLATFORM_UNREACHABLE = "platform-unreachable"


class UnreadVerdict(str):
    """A verdict on file that no `Verdict` spells.

    A verdict and not an `Outcome`, which is the other thing in this module
    that a stored action produces: an `Outcome` is a verdict with the detail
    and the way back beside it, and this is the one field of it that could not
    be read. Every branch that meets one asks `isinstance(..., Verdict)`, which
    is the question the name has to answer.

    The `action` table stores its outcome as text and goes on storing it as
    text: a row written before a verdict was renamed is history, and history
    still has to come back out of the table. So the column has three states
    rather than two, and this is the third - not the absence of an outcome,
    which means the worker died between acting and recording what it found,
    and is the one case a resuming walk has to ask the provider about.

    A `str`, because `Verdict` is a `StrEnum` and every destination that shows
    an outcome shows this one the same way: the timeline, the dashboard and the
    evidence the postmortem reads all interpolate whichever they were handed
    and print what the column holds. A state carrying no spelling would tell an
    operator less than the row does, and leave an escalation unable to name
    what stopped it.

    Which is also why it refuses a spelling `Verdict` knows. Both are `str`, so
    `UnreadVerdict("confirmed")` would compare equal to `Verdict.CONFIRMED`
    while failing every `isinstance` narrowing decided against it - read as a
    verdict where an outcome is shown, and absent where one is judged. Nothing
    on the read path can produce such a value, since a spelling a verdict has
    becomes that verdict; the invariant is here so that nothing off the read
    path can produce one either.
    """

    def __new__(cls, spelling: str) -> UnreadVerdict:
        if spelling in _THE_SPELLINGS_OF_A_VERDICT:
            raise ValueError(
                f"[{spelling}] is how a `Verdict` is spelled, so it is not a "
                f"verdict nobody can read - `Verdict({spelling!r})` is."
            )

        return super().__new__(cls, spelling)

    @classmethod
    def __get_pydantic_core_schema__(cls,
                                     source: Any,
                                     handler: GetCoreSchemaHandler) -> CoreSchema:
        """Validated as a string and then built through the constructor above.

        Pydantic knows nothing about a bare `str` subclass, and a field
        annotated with one is a schema error rather than a default. Saying so
        here keeps the refusal on the way in: a model handed a spelling a
        verdict has raises where it is built, not somewhere downstream that
        expected the narrowing to hold.
        """
        return core_schema.no_info_after_validator_function(cls,
                                                            core_schema.str_schema())


_THE_SPELLINGS_OF_A_VERDICT: Final = frozenset(verdict.value for verdict in Verdict)


# What an action reaches the estate through. A role rather than a vendor, for
# the reason the read tier's Argo CD adapter is a `deploy` source and not an
# `argocd` one: nothing above the retrieval boundary learns which product
# answered, and a walk that narrowed itself by the word "argo" would have to be
# rewritten by whoever replaces it.
type Platform = Literal["deployment-platform", "flag-provider", "cache"]

DEPLOYMENT_PLATFORM: Final = "deployment-platform"
FLAG_PROVIDER: Final = "flag-provider"
# The store a service keeps its derived copies in, reached over that store's own
# protocol rather than through anything that manages the service. A third role
# because no control plane offers this write: a platform's built-in actions reach
# a workload's lifecycle and its size, and none of them reaches what a cache
# holds. Filing it under the deployment platform for tidiness would mean a walk
# that lost that platform passed over a discard, abandoning it over an outage
# that never touched the store it acts on.
CACHE: Final = "cache"


class Leaves(StrEnum):
    """What an action of a kind leaves behind it, once it has been taken.

    One answer per kind rather than one set per question, because the questions
    asked of it overlap and two literals maintained by hand is exactly how a
    kind gets entered in one and forgotten in the other. Whether a kind leaves
    something to put back, whether it changes anything that outlives it, and
    whether Argus may ever take it unasked are all read off this one word, so a
    kind cannot be reported as both unaccounted for and inert.

    `SOMETHING_TO_PUT_BACK` - a value, a revision, a count, a floor or a
    selector, recorded so a refuted change can be restored. `NOTHING_THAT_OUTLIVES_IT`
    - the restart: a process that came back up carries nothing forward.
    `NOTHING_OWED_BACK` - the discard, the one kind that changes something real
    and owes nothing back: what it removes was derived from records it never
    touches, so writing those figures in again would recreate the incident
    rather than undo it. A row with no descriptor against it means one of three
    things, and only the kind says which.

    Each action's row keeps its kind's answer to whether it leaves something to
    put back, as `has_a_way_back`: written from the kind by the claim alone, and
    read by the database as well as by Python, so every reader asks the column
    and none asks the kind it was written from. A kind whose answer changes
    ships a schema revision that rewrites the column for that kind's rows.

    `IRREVERSIBLE` - a change that cannot be put back and is not recomputed
    either: a stored record rewritten, a fleet rolled forward that cannot be
    returned to half-deployed. No kind Argus has today leaves this, and the
    declared set of generic mitigations (`mitigation.autonomy`) is held by its own
    test to hold none. It is the one place reversibility decides anything about
    autonomy (spec §13): membership admits an action, and a kind like this is
    never a member.
    """

    SOMETHING_TO_PUT_BACK = "something-to-put-back"
    NOTHING_THAT_OUTLIVES_IT = "nothing-that-outlives-it"
    NOTHING_OWED_BACK = "nothing-owed-back"
    IRREVERSIBLE = "irreversible"


class ActionKind(BaseModel):
    """What every kind of action says about itself, said once, on the kind.

    The facts the gate, the walk and the record ask of an action - what it
    acts on, whether that has an address, which platform it reaches the estate
    through, what it leaves behind - live on the class that is the action. A
    kind added later states every one of them in its own body or does not
    build, which is what the `match` each of them used to be answered by gave,
    without a `match` per fact spread across the module.

    Two shapes, for the two ways they are asked. A fact about the kind is asked
    of a tag, before anything has been performed - a row's column, a platform
    that has gone away - so it is a class attribute set by the class's own
    keywords, and a class that leaves one out raises as it is built, which is
    at import. A fact about one action needs the action, so it is a property
    every kind defines: neither mypy nor the runtime will build a kind that
    leaves one out, since a model's metaclass is an `ABCMeta`.

    Nothing else is declared here - no field, no configuration - because
    whatever a base adds to a model it adds to every action's dump and schema,
    and so to the row, the event and what a model is shown.
    """

    platform: ClassVar[Platform]
    leaves: ClassVar[Leaves]
    reports_what_it_changed: ClassVar[bool]

    @override
    def __init_subclass__(cls,
                          *,
                          platform: Platform,
                          leaves: Leaves,
                          reports_what_it_changed: bool,
                          **kwargs: Any) -> None:
        """The kind's facts, from the keywords its class statement names.

        `platform` is what it reaches the estate through: asked of kinds that
        have not been attempted, since a platform that did not answer one action
        has taken every action through it away at once, and a walk has to say
        which of its remaining candidates are still worth reaching for.

        `leaves` is what it leaves behind (`Leaves`): asked of the tag, since
        the walk that reads a row back hours later has the column and not the
        action it came from.

        `reports_what_it_changed` is whether its own answer states what it
        changed, rather than that a request was accepted. It decides which
        confirmation an attempt gets: a count of entries removed is the store
        saying they are gone, while a platform's acknowledgement of a restart
        says a request was taken and whether it helped has to be watched for -
        and where the service's window never departed there is nothing to
        watch, so only a kind that answers for itself can be confirmed at all.
        The gate asks it before anything is performed.
        """
        super().__init_subclass__(**kwargs)
        cls.platform = platform
        cls.leaves = leaves
        cls.reports_what_it_changed = reports_what_it_changed

    @property
    @abstractmethod
    def subject(self) -> str:
        """What the action acts on, whatever kind of thing that is.

        One answer for every reader that asks - the row the claim writes, the
        event a reader sees and the identity - so no reader unpacks the kinds
        itself.
        """

    @property
    def subject_of(self) -> str | None:
        """Whose the subject is, for a kind whose subject is a name inside a service's
        own set of them, or `None` where the name says all there is.

        Two changes are to one thing only where this says so too: a provider keeps
        each service's flags apart, so two services may each have a `new-style`, and
        a change left open on one is no reason to leave the other be.
        """
        return None

    @property
    @abstractmethod
    def service_addressed(self) -> str | None:
        """Which service this action acts on, or `None` where it acts on none.

        Not the subject, and the difference is what this exists for. A subject
        is whatever an action acts on, of whatever kind; this is an *address*,
        and only some of the things Argus acts on have one. A feature flag is a
        switch in Argus's own provider: nobody owns it but Argus, and treating
        its name as an address compares a flag against a list of service names
        and gets a confident wrong answer.

        `None` rather than the alerting service's name, because they are not the
        same claim. One says this action is aimed at nothing anybody owns; the
        other would say it is aimed at the service that alerted - which is
        false, and false in a way that reads correctly in every account of the
        incident afterwards.

        Asked by the gate, whether the address is within the estate Argus may
        touch, and by the walk, whether the action went somewhere the incident
        was not about. Abstract rather than defaulted to `None`, so a new kind
        cannot quietly acquire an address of `None` and the authority that comes
        with it.
        """

    @property
    @abstractmethod
    def direction(self) -> bool | None:
        """Which way a two-state action moved its subject, or `None` for an
        action that has no direction to move in.

        A flag is set on or off, and which of those happened is the half of the
        sentence a reader can act on. A restart has no such half: there is one
        thing it does, and reporting it as having been moved to `true` would be
        a field invented to keep a shape.
        """

    @property
    @abstractmethod
    def pinned_to(self) -> str | None:
        """The card a pin held its deployment to, or `None` for an action that
        pins nothing to a card.

        Asked of the action rather than read off its subject, because the
        subject of a pin is the service: that a deployment was held to a
        card is half of what was done, and which card is the half a reader
        checks against the placement recorded at the onset.
        """


class RevertFeatureFlag(ActionKind,
                        platform=FLAG_PROVIDER,
                        leaves=Leaves.SOMETHING_TO_PUT_BACK,
                        reports_what_it_changed=False):
    """Reverting one feature flag to where it was (spec §7.3, §13).

    Here rather than in `mitigation` for the same reason `Hypothesis` is
    here: it crosses agent boundaries. Mitigation proposes one, the
    Orchestrator's gate node inspects it, the graph's state carries it between
    the two, and the `action` table stores what became of it - so it belongs to
    no single agent.

    `enabled` is the state to leave the flag in, which is whatever undoes the
    change that caused the incident - off for a flag that was switched on, on
    for one that was switched off. Stating the target state rather than "revert
    it" is what lets this one action serve both directions.

    `undo_descriptor` is populated at proposal time, before anything is called,
    and is *required on this action* - not because a way back is what admits an
    action, which it is not (that is membership of the declared set of generic
    mitigations, §13), but because this kind of change genuinely leaves
    something behind. A flag Argus moved is a flag somebody has to be able to
    move back, and an optional field here would reach a withdrawal hours later
    as a `None` nobody can act on.
    """

    action_type: Literal["revert-feature-flag"] = "revert-feature-flag"
    flag: str
    # Whose flag it is: the service whose history the change was found in. Absent
    # from an action recorded before it was, and defaulted because a walk's saved
    # state holds one and no step brings a saved state up.
    service: str | None = None
    enabled: bool
    undo_descriptor: FlagUndo

    @property
    @override
    def subject(self) -> str:
        return self.flag

    @property
    @override
    def subject_of(self) -> str | None:
        return self.service

    @property
    @override
    def service_addressed(self) -> str | None:
        # The service the flag is, and never the flag's own name, which compared
        # against a list of service names gives a confident wrong answer.
        return self.service

    @property
    @override
    def direction(self) -> bool | None:
        return self.enabled

    @property
    @override
    def pinned_to(self) -> str | None:
        return None


class RestartService(ActionKind,
                     platform=DEPLOYMENT_PLATFORM,
                     leaves=Leaves.NOTHING_THAT_OUTLIVES_IT,
                     reports_what_it_changed=False):
    """Restarting the service, as the first mitigation that puts nothing back.

    The industry's most common first response to a resource leak, and a
    *generic mitigation* in Google SRE's sense: applied before the cause is
    known, because what it buys is the service coming back while somebody works
    out why it went.

    It carries **no undo descriptor, and no field for one**. A restart changes
    no persistent state - there is no prior value to record and nothing a
    withdrawal could put back - so a nullable field here would be a hole every
    reader had to interpret, where an absent one cannot be misread. What tells
    that apart from a change nobody accounted for is the `action` row's own
    column, written from the kind.

    The subject is a service rather than a workload, a pod or a deployment.
    What Argus names is what the alert and the metrics name; how that maps onto
    a thing that can be restarted belongs to the write tier's adapter, which is
    the only place that knows whether it is talking to Argo CD, to Kubernetes
    or to something with no orchestrator at all.
    """

    action_type: Literal["restart-service"] = "restart-service"
    service: str

    @property
    @override
    def subject(self) -> str:
        return self.service

    @property
    @override
    def service_addressed(self) -> str | None:
        return self.service

    @property
    @override
    def direction(self) -> bool | None:
        return None

    @property
    @override
    def pinned_to(self) -> str | None:
        return None


class RollBackDeployment(ActionKind,
                         platform=DEPLOYMENT_PLATFORM,
                         leaves=Leaves.SOMETHING_TO_PUT_BACK,
                         reports_what_it_changed=False):
    """Returning a deployment to the revision it ran before.

    Named for the deployment rather than for its configuration, because one
    revision carries the code and the configuration it shipped with, and the
    platform's rollback is one operation over both. So this is the answer to a
    configuration changed into a broken state and to new code that broke it
    alike - what differs between those is the mode Argus diagnosed and the fix
    that remains afterwards, not the action.

    A generic mitigation in the same sense a restart is: applied before the
    cause is fully understood, because what it buys is the service being well
    while somebody works out what to write. It is admissible unasked for one
    specific reason - the revision it applies was reviewed and ran before, so
    Argus is replaying somebody's change rather than authoring one. Writing to
    the repository would be the opposite, and is not this.

    The service, and nothing else. Which revision to return to is not
    named here because nothing that proposes this action could name it
    honestly: a strategy reads a hypothesis, the recorded flag changes and a
    service name, none of which carry a deployment platform's history. The
    platform resolves it - the immediately preceding deployment, which is what
    `argocd app rollback APPNAME` does with its history id omitted - and the
    tier that performed it reports back which entry that was.

    It carries **no undo descriptor, and no field for one**, which is the same
    shape a restart has for the opposite reason. A restart leaves nothing to
    put back; this leaves a great deal, and every fact about it - the entry
    that was running, the revision at it, whether the platform was
    reconciling - is known only to the tier that did the work. A field here
    would have to be filled at proposal time by something that cannot know
    any of it. What tells the two apart is the kind: `leaves_something_to_put_back`
    says this one does, so a row recording it with no descriptor against it is
    a change nobody accounted for.
    """

    model_config = KEPT_UNDER_ITS_KEY

    action_type: Literal["roll-back-deployment"] = "roll-back-deployment"
    service: TheService

    @property
    @override
    def subject(self) -> str:
        return self.service

    @property
    @override
    def service_addressed(self) -> str | None:
        # It has an address, like a restart does.
        return self.service

    @property
    @override
    def direction(self) -> bool | None:
        return None

    @property
    @override
    def pinned_to(self) -> str | None:
        return None


class ScaleOut(ActionKind,
               platform=DEPLOYMENT_PLATFORM,
               leaves=Leaves.SOMETHING_TO_PUT_BACK,
               reports_what_it_changed=False):
    """Giving a deployment more replicas than it was sized for.

    The only generic mitigation that adds something rather than restoring something.
    That is not a weakening of the criterion: what admits an action unasked is
    membership of the declared set (spec §13), never whether the change can be put
    back - and this one happens to be reversible anyway. Google SRE's own list of
    generic mitigations names adding capacity beside draining, rolling back and
    restarting.

    The service, and no count. Which count to scale to is named nowhere here
    for a stronger version of the reason a rollback names no revision: a target
    is meaningless without the count it replaces, that count is live state the
    platform holds, and a strategy asserting "six" would be asserting the
    deployment is running three - a fact no evidence in front of it carries, and
    one that stops being true the moment anybody scales. The tier that performs
    the action reads what is running, derives the target, and reports both.

    It carries **no undo descriptor, and no field for one**, which is the
    rollback's shape and for the rollback's reason: what it leaves behind - the
    count that was running, and whether the platform was reconciling the
    application itself - is known only to the tier that did the work. What says a
    row with no descriptor against it is a change nobody accounted for is the
    kind, through `leaves_something_to_put_back`.

    There is no matching action for reducing capacity, and there should not be.
    Being wrong about adding it costs money; being wrong about removing it costs
    an outage.
    """

    model_config = KEPT_UNDER_ITS_KEY

    action_type: Literal["scale-out"] = "scale-out"
    service: TheService

    @property
    @override
    def subject(self) -> str:
        return self.service

    @property
    @override
    def service_addressed(self) -> str | None:
        return self.service

    @property
    @override
    def direction(self) -> bool | None:
        return None

    @property
    @override
    def pinned_to(self) -> str | None:
        return None


class PinAutoscaler(ActionKind,
                    platform=DEPLOYMENT_PLATFORM,
                    leaves=Leaves.SOMETHING_TO_PUT_BACK,
                    reports_what_it_changed=False):
    """Holding a deployment's size still by raising its autoscaler's floor.

    The generic mitigation that stops something rather than adding or restoring
    something. The criterion is unchanged by that, as it was unchanged by a mitigation
    that adds: what admits an action unasked is membership of the declared set (spec
    §13), never what kind of change it makes.

    It answers a control loop rather than a change or a state, which is what
    separates it from every action above. A flag was moved once, a revision shipped
    once, a heap filled and load arrived; an autoscaler goes on deciding, and the
    count Argus sets through the deployment is re-derived within a sync period. So
    this is aimed at the controller - raising the floor it may fall to until it
    meets the ceiling it was already allowed to reach - and the deployment's own
    replica count is not written at all.

    The service, and no count, for a stronger version of the reason a
    scale-out carries none. A floor is meaningless without the ceiling it is
    raised to meet, that ceiling is on a live resource only the write tier can
    read, and it is a bound somebody declared for this deployment rather than a
    figure an agent could assert. Which also makes the count not Argus's to choose
    even in principle.

    It carries **no undo descriptor, and no field for one**, which is the
    rollback's and the scale-out's shape and for their reason: what it leaves
    behind - the floor the autoscaler had, and whether the platform was
    reconciling the application itself - is known only to the tier that did the
    work.

    There is no matching action for lowering a floor or a ceiling, and there
    should not be. Either reduces capacity, and the judgement there is the one the
    scale-out already rests on: being wrong about adding capacity costs money and
    being wrong about removing it costs an outage.
    """

    model_config = KEPT_UNDER_ITS_KEY

    action_type: Literal["pin-autoscaler"] = "pin-autoscaler"
    service: TheService

    @property
    @override
    def subject(self) -> str:
        return self.service

    @property
    @override
    def service_addressed(self) -> str | None:
        return self.service

    @property
    @override
    def direction(self) -> bool | None:
        return None

    @property
    @override
    def pinned_to(self) -> str | None:
        return None


class DiscardCacheEntries(ActionKind,
                          platform=CACHE,
                          leaves=Leaves.NOTHING_OWED_BACK,
                          reports_what_it_changed=True):
    """Throwing away the copies of something that have stopped agreeing with it.

    The generic mitigation that removes something rather than restoring, adding or
    stopping something. The criterion is unchanged by that too: what admits an action
    unasked is membership of the declared set (spec §13), never the kind of change it
    makes - and this is the member most likely to be mistaken for a weakening, because
    removing data sounds heavier than reverting a value and is not.

    Nothing is lost. What is discarded was derived from a store this never
    touches, the service recomputes from that store on the next read, and what is
    gone cannot be stale. So there is no undo descriptor and no field for one -
    not because the tier knows what to put back, as with a rollback, but because
    writing the stale figures back would be recreating the incident.

    `keys` are addresses and arrive from the evidence that named them. Argus
    composes none: a key's format belongs to whoever wrote the store, so a
    constant here would be this agent holding one service's internals, and
    nothing downstream could tell a derived key from a real one. At least one,
    because an action that would reach a store and remove nothing comes back with
    a count of zero - and a zero is indistinguishable from entries somebody else
    had already discarded, so the attempt would be confirmed by a receipt saying
    nothing happened.

    A tuple, and order is kept, for the reason the alert carries them that way:
    one call names all of them, and a collection that sorted or collapsed them
    would be a different set of entries wearing the same count.

    `service` is what it is addressed to and what its identity is taken from. The
    keys are deliberately not part of that identity - the entries a check finds
    stale differ between one run and the next, so an identity carrying them would
    make every attempt a new one, and one incident would discard again and again.
    """

    action_type: Literal["discard-cache-entries"] = "discard-cache-entries"
    service: str
    keys: tuple[str, ...] = Field(min_length=1)

    @property
    @override
    def subject(self) -> str:
        # The service rather than the keys, and the keys are the reason to say
        # so. A subject is what an action is known by across attempts, and the
        # entries a check finds stale differ between one run and the next - so
        # a subject carrying them would make every discard a different action, and
        # none would be known for one already taken.
        return self.service

    @property
    @override
    def service_addressed(self) -> str | None:
        # An address like a restart's, not a flag's. The store holds one
        # service's derived copies, so the discard is aimed at that service -
        # which is what lets the gate ask whether it is within the estate Argus
        # may touch, and the account say why Argus was allowed to.
        return self.service

    @property
    @override
    def direction(self) -> bool | None:
        return None

    @property
    @override
    def pinned_to(self) -> str | None:
        return None


class PinToAccelerator(ActionKind,
                       platform=DEPLOYMENT_PLATFORM,
                       leaves=Leaves.SOMETHING_TO_PUT_BACK,
                       reports_what_it_changed=False):
    """Holding a deployment's pods to one kind of accelerator.

    A drain, in Google SRE's sense of the generic mitigation: traffic is
    moved off a class of hardware without anything deployed changing. It is
    admitted on that ground, which is the set's own (spec §13), and not because
    it can be put back - though it can.

    It answers a placement rather than a change Argus could return. A replica
    landed on a card whose arithmetic answers differently, with no revision
    behind it, so there is nothing for a rollback to return to; what puts the
    service back is the deployment held to the card its replicas ran on before.

    `accelerator` is that card, worked out from the placement the Investigator
    recorded against the onset and never read at the moment of acting - what a
    platform says once the incident is under way is the very thing in question.
    It is not part of the action's identity, for the reason a discard's keys are
    not: an identity carrying it would let one incident pin one deployment once per
    card, where it takes one action on one subject once.

    Like the scale-out and the autoscaler's pin, it carries **no undo
    descriptor**: what it replaces - the selector the deployment had, and whether
    the platform was reconciling it - is known only to the tier that did the
    work.
    """

    model_config = KEPT_UNDER_ITS_KEY

    action_type: Literal["pin-to-accelerator"] = "pin-to-accelerator"
    service: TheService
    accelerator: str

    @property
    @override
    def subject(self) -> str:
        # The service rather than the card: which card is half of what was
        # done, and not what the action is known by across attempts.
        return self.service

    @property
    @override
    def service_addressed(self) -> str | None:
        return self.service

    @property
    @override
    def direction(self) -> bool | None:
        return None

    @property
    @override
    def pinned_to(self) -> str | None:
        return self.accelerator


# `action_type` is Argus's own word for what was done - it is a column on the
# `action` table and a field on the event a reader sees - so it tags the union.
type Action = Annotated[
    RevertFeatureFlag | RestartService | RollBackDeployment | ScaleOut
    | PinAutoscaler | DiscardCacheEntries | PinToAccelerator,
    Field(discriminator="action_type")
]

# What any action calls itself. Named separately from the union because the
# things that render or store an action carry the tag alone: the event says
# what was done without carrying the proposal, and the row keeps a column.
type ActionType = Literal[
    "revert-feature-flag", "restart-service", "roll-back-deployment", "scale-out",
    "pin-autoscaler", "discard-cache-entries", "pin-to-accelerator"
]

# The tags as values, for the row and the event that carry them without
# carrying the action. Here beside the type rather than in the agent that
# proposes one: the column, the published event and the model would otherwise
# be three spellings of one word, and only two of them would fail to compile if
# they disagreed.
#
# Declared as bare `Final` rather than `Final[ActionType]`, so each infers the
# single `Literal` it is rather than the union. The wider annotation is what a
# reader expects and is the worse one: a comparison against a value typed as
# the whole union narrows nothing, so a match over the kinds cannot be checked
# for exhaustiveness and `assert_never` on its last branch is a type error
# instead of a guarantee.
REVERT_FEATURE_FLAG: Final = "revert-feature-flag"
RESTART_SERVICE: Final = "restart-service"
ROLL_BACK_DEPLOYMENT: Final = "roll-back-deployment"
SCALE_OUT: Final = "scale-out"
PIN_AUTOSCALER: Final = "pin-autoscaler"
DISCARD_CACHE_ENTRIES: Final = "discard-cache-entries"
PIN_TO_ACCELERATOR: Final = "pin-to-accelerator"

# Each kind by its tag, read off the union's own members rather than listed a
# second time: a kind added to the union is here without anybody adding it.
_THE_KINDS: Final[dict[str, type[ActionKind]]] = {
    kind.model_fields["action_type"].default: kind
    for kind in get_args(get_args(Action.__value__)[0])
}

# The union and the tags are two declarations of one set of kinds, and nothing
# else holds them together: a tag with no class would be a kind with no facts,
# and a class with no tag a kind no row could name. So the module refuses to
# import where they differ.
if set(_THE_KINDS) != set(get_args(ActionType.__value__)):
    raise TypeError(
        f"the kinds in Action {sorted(_THE_KINDS)} and the tags in ActionType "
        f"{sorted(get_args(ActionType.__value__))} differ"
    )

# And a kind that leaves a fact about one action unstated would import, and be
# refused only when an action of it was first built - which, for an action
# parsed from a model's proposal, is the walk. Refused here instead, as a kind
# that leaves out a keyword is.
_THE_FACTS_LEFT_UNSTATED: Final = {
    tag: sorted(kind.__abstractmethods__)
    for tag, kind in _THE_KINDS.items() if kind.__abstractmethods__
}
if _THE_FACTS_LEFT_UNSTATED:
    raise TypeError(f"these kinds leave facts unstated: {_THE_FACTS_LEFT_UNSTATED}")


def the_kind(action_type: ActionType) -> type[ActionKind]:
    """The kind an action of this tag is, for a fact asked of the tag.

    The row records a kind, and the walk that reads it back hours later has the
    column and not the action it came from; a platform that has gone away is
    asked about kinds nobody has attempted. Both ask the class, which states
    every fact a kind has (`ActionKind`).
    """
    return _THE_KINDS[action_type]


class RestartedService(BaseModel):
    """What a restart did, as the tier that performed it saw it.

    The new process start time is read back rather than assumed, and it is the
    whole reason this is a value and not a bare acknowledgement: a restart that
    was accepted and never happened is indistinguishable, from the symptoms
    alone, from one that happened and did not help. Only the start time moving
    separates them, and only the tier that performed the restart is in a
    position to wait for it.
    """

    service: str
    process_start_time_seconds: float


class CacheEntriesDiscarded(BaseModel):
    """What a discard removed, as the store itself reported it.

    The one action whose own answer is evidence rather than an acknowledgement.
    Every other result in this module records something the tier had to go and
    look at afterwards - a process's start time, a deployment rolled back - because a
    platform accepting a request says nothing about whether the request took
    effect. A store answering "these many of the keys you named existed and are
    now gone" is a statement about the world, made by the only thing that could
    make it.

    Which is why the figure is carried rather than derived. The number of keys
    asked for is already known to whoever asked, and reporting that instead would
    report a discard that removed nothing as a discard that removed everything -
    then the attempt would be confirmed on the strength of a number this tier
    made up.

    Fewer than were named is not a failure and the figure says so honestly: an
    entry something else had already discarded is an entry absent, which is what
    the incident needed. The count is read out in the account of the incident, so
    it has to be what actually went.
    """

    discarded: int


class DeploymentRestored(BaseModel):
    """Which of the two things a rollback changed were put back.

    Two flags rather than one answer, because a restore can half-succeed and
    the half that fails is the quiet one. A deployment whose revision is back
    looks right from every angle a reader has - and is silently receiving
    nothing anybody ships to it, because the reconciliation Argus suspended is
    still suspended.

    Here beside `RestartedService` rather than inside the agent that reads it,
    for the reason every contract in this package is here: the tier that
    performs the restore answers with it and the agent that asked names it, so
    a copy kept inside either one is a copy the other has to install an agent
    to read.

    Both fields are named for what they claim rather than for what they are
    about. A `bool` called `reconciling` beside a descriptor's
    `was_reconciling_itself` reads as a second opinion on the same state, and the
    two say different things: one is how Argus found the platform, and this is
    whether Argus managed to leave it that way.

    `left_because` is what the restore found in place of Argus's rollback - a
    newer entry somebody else made, or images the revision does not render - and
    is set only where nothing was written: the deployment was somebody else's
    since, so it was left as they set it. `None` where it was still Argus's, or
    already back. `reconciliation_still_suspended` says, in that case alone,
    whether the reconciliation Argus suspended is still suspended: it was not
    resumed, because resuming would re-apply git over whatever that person did.
    """

    revision_put_back: bool
    reconciliation_put_back: bool
    left_because: str | None = None
    reconciliation_still_suspended: bool = False

    @property
    def its_own_half_put_back(self) -> bool:
        """Whether the revision is back, as `PutBack` asks it of every kind."""
        return self.revision_put_back


class CapacityRestored(BaseModel):
    """Which of the two things a scale-out changed were put back.

    Two flags for the reason `DeploymentRestored` has two.

    A type of its own rather than that one reused, because the first field is a
    different claim: a revision put back and a replica count put back are not the
    same fact, and a reader of `revision_put_back` on a resize would be told
    something nobody established.

    `left_because` and `reconciliation_still_suspended` say what they say on the
    rollback's: the count was neither what Argus asked for under this action's
    mark nor what it was, so it was somebody else's since and left as they set
    it, with the reconciliation Argus suspended left suspended where it still was.

    `count_left_to_its_autoscaler` is the other way a count is nobody's to
    write: the deployment has an autoscaler, whose controller owns the count
    once Argus lets go. No count was written and reconciliation was resumed
    where Argus suspended it, and that is the scale-out put back.
    """

    count_put_back: bool
    reconciliation_put_back: bool
    left_because: str | None = None
    reconciliation_still_suspended: bool = False
    count_left_to_its_autoscaler: bool = False

    @property
    def its_own_half_put_back(self) -> bool:
        """Whether the count is back, as `PutBack` asks it of every kind."""
        return self.count_put_back


class AcceleratorPinRestored(BaseModel):
    """Which of the two things a pin to an accelerator changed were put back.

    Two flags for the reason `DeploymentRestored` has two.

    `left_because` and `reconciliation_still_suspended` say what they say on the
    rollback's: the selector held neither the card Argus asked for under this
    action's mark nor the one it found, so it was somebody else's since and left
    as they set it, with the reconciliation Argus suspended left suspended where
    it still was.
    """

    pin_put_back: bool
    reconciliation_put_back: bool
    left_because: str | None = None
    reconciliation_still_suspended: bool = False

    @property
    def its_own_half_put_back(self) -> bool:
        """Whether the pods are held as they were, as `PutBack` asks it of every kind."""
        return self.pin_put_back


class AutoscalingRestored(BaseModel):
    """Which of the two things an autoscaler pin changed were put back.

    Two flags for the reason `DeploymentRestored` has two.

    A type of its own rather than `CapacityRestored` reused, because the first field is
    a different claim - a replica count put back and an autoscaler's floor put back are
    not the same fact, for the reason their descriptors are two descriptors.

    `left_because` and `reconciliation_still_suspended` say what they say on the
    rollback's: the floor was neither what Argus asked for under this action's
    mark nor what it was - or the autoscaler it was set on is gone - so it was
    somebody else's since and left as they set it, with the reconciliation Argus
    suspended left suspended where it still was.
    """

    floor_put_back: bool
    reconciliation_put_back: bool
    left_because: str | None = None
    reconciliation_still_suspended: bool = False

    @property
    def its_own_half_put_back(self) -> bool:
        """Whether the floor is back, as `PutBack` asks it of every kind."""
        return self.floor_put_back


class ActionIdentity(BaseModel, frozen=True):
    """What an action *is*, for the purpose of asking whether it was done before.

    The kind and the thing it was done to, together and as one value. One
    incident asks it of itself: the walk, to bound how often a repeatable
    mitigation may be applied (spec §13). Long-term memory asks it across
    incidents and compares this and more, since two rollbacks of one service may
    take two deployments away, and two reverts of one flag may switch it opposite
    ways (`Experiment`, spec §11.2).

    Both halves, because either alone answers something else. The subject alone
    cannot tell a flag reverted from a service restarted, and those are
    different evidence about the same cause. The kind alone says nothing about
    blast radius: restarting one service is no licence to restart another.

    Frozen, so it can be a key. Whoever asks holds a collection of these and asks
    whether one is in it, and a value that could be edited after it was filed
    under itself would be found under a name it no longer has.

    Said as a class argument rather than in a `model_config`, which is the same
    thing at runtime and not the same thing to a reader's editor: a type checker
    reads `frozen` where the class is declared and synthesises the `__hash__`
    that follows from it, where a configuration assigned in the body is a dict it
    does not interpret. Spelled the other way, every file that uses one of these
    as a key is underlined as using an unhashable key - correct code, reported as
    broken, in the one place the design says to look.

    Its existence is the point as much as its shape. While this was two loose
    strings, memory compared the subject half of a pair the gate compared
    whole, and a model's prose about a symptom was stored where the name of a
    service belonged - both of which type it as `str` and neither of which any
    checker could see.
    """

    action_type: ActionType
    subject: str


class WhatArgusDid(BaseModel):
    """One action Argus took on an incident, what the service's metrics made
    of it, and whether its change still stands.

    Not `WhatWasTried`, which is memory's record of the same action: a later
    incident is told what an action was worth, and whether this incident's
    change is still in production is nothing to it. Code-Fix is told both,
    because the verdict alone leaves a refuted revert reading as a flag still
    off when Mitigation put it back.

    `standing` is said in the words the write-up's own account of the action
    uses, so the two cannot say one action two ways.
    """

    identity: ActionIdentity
    verdict: Verdict
    standing: str


def the_identity_of(action: Action) -> ActionIdentity:
    """The pair this action is known by, wherever one is compared to another.

    Built from the action rather than assembled at each caller: the two fields
    are only an identity together, and a caller free to build one from a
    subject it had lying around is a caller free to build one from the wrong
    subject.
    """
    return ActionIdentity(action_type=action.action_type, subject=action.subject)


def the_identity_recorded(action_type: str, subject: str) -> ActionIdentity | None:
    """The pair a stored row is known by, or `None` where this version cannot
    read it.

    The other way an identity is built, and the one that starts from text. A
    row's kind is a column, so what comes back out of the table is a `str` -
    including, on an incident old enough, a kind some version since removed.
    Such a row is history and still has to come out of the table, so it is
    passed over here rather than refused, exactly as an outcome nobody can
    spell is: a kind this version has no strategy for is a kind no later
    candidate could be matched against anyway.

    Validated rather than matched against a list of spellings. The tag is
    already a `Literal` this model checks on the way in, and a second list of
    the same words is a second place to forget one.
    """
    try:
        return ActionIdentity.model_validate(
            {"action_type": action_type, "subject": subject}
        )
    except ValidationError:
        return None


def leaves_something_to_put_back(action_type: ActionType) -> bool:
    """Whether an action of this kind changes state somebody could restore.

    Not what admits an action - that is membership of the set of generic
    mitigations, declared in `mitigation.autonomy` (spec §13). This is the narrower
    question the record has to answer afterwards: a row with no undo descriptor
    against it means one of two very different things, and only the kind can
    say which. An action of a kind that leaves nothing behind has nothing to put
    back; one of a kind that does, and carries no descriptor, is a change nobody
    has accounted for.
    """
    return the_kind(action_type).leaves is Leaves.SOMETHING_TO_PUT_BACK


def changes_something_persistent(action_type: ActionType) -> bool:
    """Whether an action of this kind leaves the world different afterwards.

    The question `leaves_something_to_put_back` cannot answer, and the one that
    separates the two silences a row with no undo descriptor can mean. A
    restart changed nothing that outlives it, so there is nothing to put back
    and nothing was lost by not trying; a discard changed something real and
    still owes nothing back. Both are false for the older predicate, and told
    apart they want opposite sentences - "there was nothing to put back"
    against "no undo was owed". Said the wrong way round, a reader deciding
    whether to go and look at the store is told Argus was never in it.

    Named for the restart, because the restart is the only kind that makes it
    false. Spelled as owing an undo it would be `leaves_something_to_put_back`
    with the restart's answer flipped - a synonym for the predicate beside it,
    whose one distinguishing answer would be the wrong one.
    """
    return the_kind(action_type).leaves is not Leaves.NOTHING_THAT_OUTLIVES_IT


def the_actions_through(platform: Platform) -> list[ActionType]:
    """Every kind of action that reaches the estate through `platform`.

    A kind's `platform` asked backwards, and it has two askers that must agree:
    the escalation raised when an unreachable platform leaves nothing to try,
    and the line an incident's record is narrated as. Both have to say what the
    platform *took away* rather than only that it is down - a reader told a
    platform's name has to go and look up which of Argus's actions went with
    it, which is the thing saying it at all exists to prevent.

    Derived from the kinds rather than listed here, which is what makes a new
    mitigation safe: the kind has to state its platform or the module fails as
    it is imported, and once stated it appears here without anybody adding it.
    A second list would be a second thing to forget.

    Ordered as `ActionType` declares them, not as a set, because this is read out
    to a person: a sentence whose actions reorder between two runs of the same
    incident reads as two different facts.
    """
    return [
        action_type for action_type in get_args(ActionType.__value__)
        if the_kind(action_type).platform == platform
    ]


class Outcome(BaseModel):
    """What happened when an action was taken.

    `detail` is for the human reading the timeline, and carries what the
    verdict alone cannot - which flag was changed, and, where a restore failed,
    what the provider said about it. `undo_descriptor` is the one the write
    tier returned, which is the record of what was actually changed rather than
    what was intended; it is absent when nothing was changed at all.

    `judged` is the second fact the verdict cannot carry: whether this attempt
    judged the action. False where the wait never read the service, and for a
    stop whatever the wait read before it - a reading is not a judgement until
    the wait reaches one. It exists because `ESCALATED` arrives from two
    opposite places. One is a refutation whose undo could not be established:
    the service was watched, it did not recover, and only putting the change
    back went wrong. The other is an action whose window ran out without the
    service being read once. Both escalate, both end the walk, and only the
    first judged anything - so the candidate's row is decided on this rather
    than on a word that means both.

    A field rather than another `Verdict` member because nothing routes on it.
    The status derived from either is the same, the walk ends either way, and
    the only reader is the `tested` argument on the candidate's row. A member
    would put the distinction into a stored vocabulary and give
    `incident_memory` a value to order by, for a difference nobody branches on.

    `judged`, `performed` and `left_behind_known` are said by every ending and
    default to nothing: one that forgot would claim to have tested a cause
    nobody tested, or to know an estate nobody asked. An outcome judged of an
    action never performed is refused, since nothing was changed to judge.
    """

    verdict: Verdict
    detail: str
    undo_descriptor: UndoDescriptor | None = None
    judged: bool
    # Whether the action was performed at all - false where the attempt ended
    # before the action itself was done, though it may have changed something
    # on the way. What says a candidate was tried where nothing was judged:
    # a person's ending stops a test before the write and during the wait
    # alike, and only the second tried the candidate.
    performed: bool
    # Whether `undo_descriptor` is the whole of what the attempt left behind -
    # nothing, where it is `None`. True for a change made, whose descriptor is
    # the tier's own account of it, and for every ending before any change was
    # asked for; false where a change request may have landed and nobody can
    # say, or where what failed said nothing about the estate at all. What tells
    # a refusal that changed nothing from one nobody can account for, which the
    # verdict cannot: both escalate, and both are not performed.
    left_behind_known: bool
    # What the verification wait judged, apart from the sentence that says it:
    # the rule still firing, the service still at the incident's level, more of
    # its requests failing than before the change, a window that never showed
    # the incident. `detail` is for a reader; this is
    # for a later round of the same incident, which is told why each attempt
    # did not help and nothing else about it. `None` where nothing was watched.
    because: str | None = None
    # Why the action was not performed, in the tier's own words - "[io-shop]
    # has no revision before the one it is running" - apart from the sentence
    # that says it, as `because` is for a watched one. What the candidate's row
    # and the line saying the attempt keep, so an explanation passed over is
    # never left with no reason on it. `None` for a performed action, and for a
    # person's stop, whose own line says why.
    not_performed_because: str | None = None
    # What putting the change back did, and the undo's own words for it -
    # "was put back ON", "was left as found: it has been changed from outside
    # since Argus set it". Carried apart from `detail` because the row and the
    # line both keep it: a refutation put back and one left as found are
    # different states of the estate. `None` where no undo was
    # attempted.
    undone: Undone | None = None
    undone_detail: str | None = None
    # Whether that putting back left the reconciliation Argus suspended as Argus
    # found it - true also where reconciliation was off and left off. Kept on
    # the row beside `undone`, because a put-back with two halves is not
    # established where either fails and the outcome cannot say which half
    # remains. `None` where no undo was attempted, for a kind that suspends no
    # reconciliation, and for an undo that raised.
    reconciliation_put_back: bool | None = None

    @model_validator(mode="after")
    def _judged_only_where_performed(self) -> Outcome:
        """Judged only of an action that was performed."""
        if self.judged and not self.performed:
            raise ValueError("an outcome says its action was judged and never performed, and "
                             "an action never performed changed nothing to judge")
        return self

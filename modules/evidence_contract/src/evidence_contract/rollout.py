"""How far a deployment's rollout has got (spec §16)."""
from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, Field

from evidence_contract.change_event import ChangeEvent


class RolloutStanding(StrEnum):
    """How far a rollout has got, as the one answer its readers say in words of
    their own.

    `NOT_LOOKED_AT` is a change the platform has yet to look at, so that every
    count is of the deployment before it. `NOTHING_RUNNING` is no replica at all,
    whether the deployment was asked to run none or has yet to start any. The
    other three have replicas: every one on the revision being rolled out and
    available (`CONVERGED`), every one on it and some not available
    (`NOT_ALL_AVAILABLE`), or some still to be replaced (`CONVERGING`) - by ones of
    another revision, or by ones alike, which `RolloutAccount` tells apart.

    Whether the platform has stopped is not among them: a rollout can be paused
    at any of the five.
    """

    NOT_LOOKED_AT = "not-looked-at"
    NOTHING_RUNNING = "nothing-running"
    CONVERGED = "converged"
    NOT_ALL_AVAILABLE = "not-all-available"
    CONVERGING = "converging"


class PlatformSync(StrEnum):
    """How the last sync asked of the platform stands, where it has not succeeded.

    A sync is the platform putting a revision's manifests on the cluster: a deploy is
    one, and so is a rollback. `UNDER_WAY` has not finished, so the deployment may still
    be the one before it. `NOT_APPLIED` ended without succeeding, and the deployment may
    be the one before it for good.
    """

    UNDER_WAY = "under-way"
    NOT_APPLIED = "not-applied"


class RolloutProgress(BaseModel):
    """How many of a deployment's replicas have reached the revision being
    rolled out, and whether that is all of them.

    A contract rather than one module's value, because three parties name it: the
    read tier counts the replicas off the live Deployment, the read client carries
    the counts across the wire, and Mitigation waits on them to learn that the
    change it made has actually arrived. A type kept inside any one of those is a
    type the other two install a dependency to read.

    Two arrivals, because two actions arrive differently. A rollback has arrived
    when every replica is on the revision it returned to; a scale-out has arrived
    when there is every replica it asked for. Neither has while any replica is not
    available, because one that only exists serves nobody. One answer would be
    wrong for one of them: a fleet wholly on the new revision and still short of the count it
    was told to run is finished for the rollback and half done for the scale-out.
    Both targets are on the live resource - the count asked for is `spec.replicas`,
    which is the field a scale-out writes - so neither has to be remembered from
    the moment the action was taken.

    Counts rather than a verdict, and the one conclusion drawn is arithmetic.
    §16 places the counting with the channel and the judging with whoever weighs
    causes: a rollout part way through is the ordinary condition of every
    deployment for a minute or two, so a model that called one *stuck* would be
    deciding, on a timing it cannot know, something that is not its to decide.
    Whether every replica has arrived is a count reaching its target, which is a
    different question and the only one answered here.

    What the distinction buys is the thing a verdict would have cost. Mitigation
    needs to know when the minutes it is judging are minutes the change was
    actually in, so that a recovery is not read off a service still running the
    code being rolled back - and it needs that without acquiring an opinion about
    how long a platform may take, which is the opinion §16 keeps out of the write
    tier.
    """

    # Non-negative because nothing a platform reports should be otherwise, and
    # the answer that must never be arrived at by arithmetic on nonsense is that
    # the rollout converged. Refused here so a malformed count is an error the
    # caller handles rather than a confirmation it acts on.
    #
    # Serving and updated are of the replicas there are, ready or not: the platform
    # counts one from the moment it is created. How many of them do not serve yet is
    # `replicas_unavailable`.
    replicas_wanted: int = Field(ge=0)
    replicas_serving: int = Field(ge=0)
    replicas_updated: int = Field(ge=0)
    # How many replicas the platform says are not available: created and not ready
    # yet, or still to be created. So it can be more than there are, and is said on
    # its own rather than out of any count above.
    #
    # Defaulted because none is the ordinary answer, and a platform that does not say
    # has to read as one with nothing to say. Left out of what is written while it is
    # zero, for the reason `is_awaiting_the_platform` is.
    replicas_unavailable: int = Field(default=0, ge=0, exclude_if=lambda count: count == 0)
    # Whether the platform has stopped converging this deployment, which is what
    # ends a caller's wait before the time it is given. A rollout stopped part way
    # satisfies neither count above and never will, so a caller holding only those
    # would spend all of that time. It says nothing about a rollout stopped after it
    # finished, where the counts are already met and the change is in force.
    #
    # A state rather than a duration, and that is why it is readable here at all.
    # "How long is too long for a rollout" is the judgement §16 keeps out of this
    # tier, because it cannot be made from a replica count and a timestamp; "the
    # platform has stopped" is something the platform says, and reading it is the
    # same move as reading the count instead of guessing at convergence.
    #
    # Defaulted, because the read tier answers it off `spec.paused` and that field
    # is absent from a manifest nobody has interrupted. "Not stated" and "running"
    # have to be one answer, or every untouched deployment in the estate would read
    # as stopped.
    is_paused: bool = False
    # Whether the platform reports it cannot finish this change - what
    # Kubernetes calls a failed Deployment: replicas it could not create, or a
    # rollout past the deadline the Deployment declares. The other state that ends
    # a wait without a figure, and the only one a scale-out can be given, because
    # the controller goes on scaling a paused Deployment and so a pause says
    # nothing about whether the replicas asked for are coming.
    #
    # Defaulted for the reason `is_paused` is: a Deployment nothing has gone wrong
    # with carries no condition saying so, and "nothing reported" has to read as
    # "nothing failed".
    has_failed: bool = False
    # Whether the platform has yet to look at the latest change made to this
    # deployment. The counts and the failure above are then of the deployment
    # before that change: reported as the platform gave them, and saying nothing
    # about the change.
    #
    # A fact of its own rather than a count of zero updated, which would say that
    # every replica is on another revision - and a change of size alone puts none
    # of them on one.
    #
    # Defaulted because it is how a change stands for a moment, and a platform that
    # does not say has to read as one that has looked. Left out of what is written
    # while it is false, so that an answer or a row kept before this field and one
    # kept since are the same.
    is_awaiting_the_platform: bool = Field(default=False, exclude_if=lambda awaiting: not awaiting)
    # How the last sync stands, where it is under way or was not applied. A rollback is
    # a sync, and until it is applied every replica is converged on the revision it is to
    # leave, so the counts alone would say it had arrived.
    #
    # Apart from the two above, which are of the Deployment. A change written on the
    # Deployment itself - more replicas, a card - is counted by its generation, and
    # somebody else's sync says nothing of it: so only a caller waiting on a sync may
    # read this, and no count here does.
    #
    # `None` where the last one succeeded, where there was none, and where nobody asked,
    # and then left out of what is written, for the reason above.
    last_sync: PlatformSync | None = Field(default=None, exclude_if=lambda sync: sync is None)

    @property
    def standing(self) -> RolloutStanding:
        """How far the rollout has got, for a reader to say.

        In this order because two can hold at once: before the platform has looked
        at a change every count is of something else, and a deployment asked to run
        nothing has both converged and nothing running.

        A property and not a field, so that a rollout is written as its counts
        alone, and a row kept before this was asked answers it too.
        """
        if self.is_awaiting_the_platform:
            return RolloutStanding.NOT_LOOKED_AT

        if self.replicas_serving == 0:
            return RolloutStanding.NOTHING_RUNNING

        if self.has_converged:
            return RolloutStanding.CONVERGED

        if self.has_every_replica_updated:
            return RolloutStanding.NOT_ALL_AVAILABLE

        return RolloutStanding.CONVERGING

    @property
    def has_every_replica_updated(self) -> bool:
        """Whether every replica there is is on the revision being rolled out,
        available or not.

        Reached rather than matched, and the difference is not pedantry: a
        platform scaling a deployment up reports the new replicas as updated
        before it reports them as serving, so an equality would read a fleet
        wholly on the new revision as still arriving - for as long as the
        scale-up took, which is exactly when a scale-out mitigation is waiting to
        be judged.

        With no replica there is none to be on it, so a deployment asked to run
        some has not got there: one that takes every pod down before starting the
        new ones is there in the middle of each rollout. Asked to run none, it has.

        Never while the platform has yet to look at the change: the counts are of
        before it, and every replica on the revision it replaces would read as
        every replica on the one it brings.
        """
        if self.is_awaiting_the_platform:
            return False

        if self.replicas_serving == 0:
            return self.replicas_wanted == 0

        return self.replicas_updated >= self.replicas_serving

    @property
    def has_converged(self) -> bool:
        """Whether every replica is on the revision being rolled out, and none is
        unavailable.

        Both, because the platform counts a replica as updated from the moment it is
        created. One still starting serves nobody, and a rollback judged by those
        minutes is judged before it could have helped.

        Here rather than at each caller because two spellings of one comparison
        drift apart, and the two callers are a tier that reports and an agent
        that waits - the pair least likely to notice they had come to disagree.
        """
        return self.has_every_replica_updated and self.replicas_unavailable == 0

    @property
    def has_every_replica_it_asked_for(self) -> bool:
        """Whether the deployment has the number of replicas it was told to run,
        and none is unavailable.

        What a scale-out waits on, and a different comparison from
        `has_converged`: that one asks whether the replicas that exist are on the
        right revision, this one whether there are enough of them. Doubling a fleet
        is accepted the moment the count is written, the new replicas are there a
        moment later, and they take as long as they take to start serving - so a
        caller measuring in between is measuring the shortage the action was meant
        to end.

        More than asked for counts, for the reason more updated than serving
        counts: a controller that overshot while settling has still given the
        service its capacity, and an equality would wait out a surge that had
        already answered the question. Never while the platform has yet to look at
        the change, for the reason `has_converged` gives.
        """
        return (not self.is_awaiting_the_platform
                and self.replicas_unavailable == 0
                and self.replicas_serving >= self.replicas_wanted)

    @property
    def has_no_more_than_it_asked_for(self) -> bool:
        """Whether the replicas over the number the deployment was told to run have
        gone.

        What a scale-out put back waits on. `has_every_replica_it_asked_for` is met
        before one of them has: there are enough from the moment fewer are asked for.
        Whether those left are available is not asked, where the other counts ask it:
        asking for fewer creates no replica, so one that is unavailable was so already.
        Never while the platform has yet to look at the change, for the reason
        `has_converged` gives.
        """
        return (not self.is_awaiting_the_platform
                and self.replicas_serving <= self.replicas_wanted)


class RolloutAccount(BaseModel):
    """How far a deployment's rollout has got, and the revisions it is between:
    the read tier's whole answer about a rollout, for a reader to say.

    A value rather than sentences, because two readers say it - the
    Investigator's model, and the account of the incident on the page, in Slack
    and in the postmortem - and each says it in its own words. Sentences written
    in the tier would leave the second searching the first's for a revision and
    a moment, which is the mistake the counts were made a value to avoid.

    `going_out` is the latest deploy in the history - the revision every
    replica runs once the rollout has converged, and the one being rolled out
    while it has not. `before_it` is the deploy before that, which the replicas
    not yet updated are still running. Either is `None` where the history holds
    no such deploy: a reader says that revision is unknown, rather than one
    being guessed here.

    `replicas_replaced_alike` is how many of the replicas not yet updated are being
    replaced by ones with the same images and settings, as a restart and a move to
    another card do. The history says nothing of either, so its two revisions are
    not what those replicas are between.
    """

    progress: RolloutProgress
    going_out: ChangeEvent | None
    before_it: ChangeEvent | None
    # Defaulted because none is the ordinary answer: a rollout replaces every replica
    # by one of another revision. Left out of what is written while it is zero, so
    # that an answer or a row kept before this field and one kept since are the same.
    replicas_replaced_alike: int = Field(default=0, ge=0, exclude_if=lambda count: count == 0)

    @property
    def replicas_on_the_deployment_before(self) -> int:
        """How many replicas are still what the deployment before the latest made
        them, which is what `before_it` names the revision of.

        Fewer than are not updated where some are replaced by ones alike, and none
        where every one of them is: the replicas are then being restarted, and no two
        deployments are serving. None as well where more are updated than serve, as
        `RolloutProgress.has_every_replica_updated` says a scale-out reports.
        """
        return max(0, self.progress.replicas_serving - self.progress.replicas_updated
                   - self.replicas_replaced_alike)

    @property
    def is_between_deployments_of_one_revision(self) -> bool:
        """Whether the two are of the same revision, which a reader has to say:
        naming one revision twice reads as no split at all.

        Two deployments of one revision are told apart by the source they applied
        (`deployment_platform.policy`), so where this holds the source is what
        changed between them. A deployment the history does not hold is of no known
        revision, so it is never the same as another.
        """
        return (self.going_out is not None and self.before_it is not None
                and self.going_out.reference == self.before_it.reference)

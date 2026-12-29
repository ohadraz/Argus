"""The rollout channel: whether the deployment has finished arriving.

Not a window over time. Whether a rollout converged is a fact about the deployment
running now, so there is nothing to date, nothing to widen and no reading to record -
and, like the register, nothing for a model to name: the service is the incident's.

The one channel whose ordinary answer is itself a finding. Every scenario the
fixture stages but one answers that the deployment converged, and that is not a
blank - it rules out two revisions serving at once and leaves the revision itself
as the subject of whatever a reader concludes next.

The read tier answers with a value, and the words the model reads are written
here. They describe and do not judge: every deployment is part way through for a
minute or two, so they say what the platform reports and when the state began,
and whether that is too long is the model's to weigh against an onset this
channel has never seen.

Its silence is not evidence, so it reports rather than raises, as the register
does. A rollout nobody could read supports no conclusion either way, and the
model can still answer - at a lower confidence, or by naming the distinction it
could not draw.
"""

from __future__ import annotations

from typing import Final, assert_never

from agent_runtime import ToolCall
from evidence_contract import ChangeEvent, RolloutAccount, RolloutProgress, RolloutStanding
from incident_events import Narrator, RolloutRead

from investigation_agent.retrieval import RolloutFetcher
from investigation_agent.tools.results import Served, answered, could_not_be_read

ROLLOUT_TOOL: Final = "get_rollout_state"

_PAUSED: Final = (
    "Its rolling update is paused, so the platform is not converging it on its own."
)

# Only what the history shows: that the source applied differs and the revision
# does not. Not who changed it, nor that it is why the replicas differ.
_ONE_REVISION_TWICE: Final = (
    "Both deployments are of the same revision: what changed between them is the "
    "application's own settings on the deployment platform, which no comparison of "
    "revisions can show."
)

# What sets a replica apart from the one replacing it, where the deployment declares
# both alike. Not which of the two it was, which nothing here says.
_ONLY_REPLACED: Final = (
    "what differs is a restart, or which card they are held to."
)


def read_the_rollout(call: ToolCall,
                     service: str,
                     fetch_rollout: RolloutFetcher,
                     narrator: Narrator) -> Served:
    """How far the deployment got, or why that could not be read.

    No reading, for the reason the register channel records none: a reading is
    what tells a later round which minutes are already in front of the model,
    and there are no minutes here. What came back is narrated all the same, as
    the value it is, so the account of the incident can say it in its own words.

    Anything at all going wrong is reported as the same fact, which is why this
    catches broadly. Across the tier boundary the platform's own failure has
    already become a transport error, so there is no useful class left to
    distinguish - and every one of them means one thing to a model: it does not
    get to find out whether the deployment converged.
    """
    try:
        account = fetch_rollout(service)
    except Exception as error:
        return could_not_be_read(
            call,
            (f"the rollout of [{service}] could not be read, so nothing here says "
             f"whether the deployment that landed reached every replica"),
            what_was_asked="how far the deployment had rolled out",
            failure=error
        )

    narrator.say(RolloutRead, incident_id=narrator.incident_id, account=account)

    # Argus's sentences alone, quoting the platform's revision as the brief's
    # sentence covers it - so no fence.
    return answered(call, None, said_first=_as_the_model_reads_it(service, account))


def _as_the_model_reads_it(service: str, account: RolloutAccount) -> list[str]:
    """The rollout said for a model, a line to each fact."""
    progress = account.progress

    match progress.standing:
        case RolloutStanding.NOT_LOOKED_AT:
            return _not_looked_at_yet(service, account)
        case RolloutStanding.NOTHING_RUNNING:
            return _nothing_running(service, account)
        case RolloutStanding.CONVERGED:
            return _converged(service, progress.replicas_serving, account.going_out)
        case RolloutStanding.NOT_ALL_AVAILABLE:
            return _not_all_available(service, progress.replicas_unavailable, account.going_out)
        case RolloutStanding.CONVERGING:
            return _still_converging(service, account)
        case _:
            assert_never(progress.standing)


def _not_looked_at_yet(service: str, account: RolloutAccount) -> list[str]:
    """A deployment changed so lately that the platform has yet to look at it.

    No count is said: each is of the deployment before the change, and beside the
    latest revision it would read as how many replicas run that one. The revision
    is said as the history's latest and not as what is being rolled out, because
    the change may be of the deployment's size alone.
    """
    said = [
        f"How far the latest change to the deployment of {service} has got is not "
        f"known yet: the platform has not looked at the change, and what it reports "
        f"is of the deployment before it."
    ]

    if account.progress.is_paused:
        said.append(_PAUSED)

    return [*said, *_the_latest_deployment(account.going_out)]


def _nothing_running(service: str, account: RolloutAccount) -> list[str]:
    """A deployment with no replica at all, whether it was sized for none or has
    yet to start any.

    Said as that, rather than as a split of nought and nought: with no replica
    there are no two revisions to differ, and no minute they first differed at.
    """
    progress = account.progress
    said = [
        f"No replica of the deployment of {service} is running.",
        _the_size(progress.replicas_wanted)
    ]

    return [*said, *_how_its_replicas_stand(progress),
            *_the_latest_deployment(account.going_out)]


def _how_its_replicas_stand(progress: RolloutProgress) -> list[str]:
    """What the platform says of the replicas themselves, a line to each that is so:
    that some are not available, and that nothing is converging them.

    Not for a deployment the platform has yet to look at, whose counts are of the one
    before it: that says no count.
    """
    return [
        *([_so_many_unavailable(progress.replicas_unavailable)]
          if progress.replicas_unavailable else []),
        *([_PAUSED] if progress.is_paused else [])
    ]


def _the_latest_deployment(going_out: ChangeEvent | None) -> list[str]:
    """The history's latest deployment, where no replica is known to run it - and
    nothing where the history holds none."""
    return [] if going_out is None else [
        f"The latest deployment in the history is of revision "
        f"[{going_out.reference}], deployed at {going_out.occurred_at}."
    ]


def _the_size(wanted: int) -> str:
    return f"The deployment is sized for {wanted} replica{'' if wanted == 1 else 's'}."


def _converged(service: str, serving: int, going_out: ChangeEvent | None) -> list[str]:
    """A deployment that finished arriving, said plainly.

    Said at all, rather than answered with silence, because this is evidence: a
    reader weighing a deploy at the onset has been told it is not half-applied,
    which rules one mode out and leaves the revision itself as the subject.
    """
    if going_out is None:
        return [
            f"Deployment of {service} has converged: {_every_replica(serving)} "
            f"running the same revision. The deployment history holds no "
            f"deployment at all, so nothing here names which."
        ]

    return [
        f"Deployment of {service} has converged: {_every_replica(serving)} "
        f"running revision [{going_out.reference}], deployed at "
        f"{going_out.occurred_at}."
    ]


def _not_all_available(service: str, unavailable: int, going_out: ChangeEvent | None) -> list[str]:
    """A deployment on one revision, with replicas that are not available.

    Not said to have converged, which reads as every replica serving, nor to be
    converging still: a rollout's last replicas starting and a replica that has
    since stopped answering are one state here, and only the second is no rollout.
    """
    on = (
        "The deployment history holds no deployment at all, so nothing here names "
        "which revision it is on." if going_out is None
        else f"The revision it is on is [{going_out.reference}], deployed at "
             f"{going_out.occurred_at}."
    )

    return [
        f"No replica of the deployment of {service} is still running an earlier "
        f"revision, but {_so_many_unavailable(unavailable)}",
        on
    ]


def _so_many_unavailable(unavailable: int) -> str:
    """How many replicas are not available, and what the platform means by it."""
    return (
        f"{unavailable} replica{' is' if unavailable == 1 else 's are'} not available: "
        f"either created and not ready to serve, or not created yet."
    )


def _every_replica(serving: int) -> str:
    """Every replica serving, agreeing in number with how many there are."""
    return "its 1 replica is" if serving == 1 else f"all {serving} replicas are"


def _still_converging(service: str, account: RolloutAccount) -> list[str]:
    """A deployment part way through, and the two revisions that are serving.

    Both named, because a count with one subject is a count a reader cannot use:
    what is being asked is whether two versions are running at once, and one
    revision and a number does not say what the other version is.

    Neither named as serving where every replica left is replaced by one alike: the
    history's last two revisions are then not what the replicas are between.
    """
    behind = account.replicas_on_the_deployment_before

    if behind == 0:
        return _being_restarted(service, account)

    progress = account.progress
    serving = progress.replicas_serving
    on_the_latest = serving - behind
    said = [
        f"Deployment of {service} has not converged: {on_the_latest} of {serving} "
        f"replica{'' if serving == 1 else 's'} {'is' if on_the_latest == 1 else 'are'} "
        f"running {_the_revision_going_out(account.going_out)}, and "
        f"{behind} {'is' if behind == 1 else 'are'} still running "
        f"{_the_revision_before_it(account.before_it)}."
    ]

    if account.is_between_deployments_of_one_revision:
        said.append(_ONE_REVISION_TWICE)

    alike = account.replicas_replaced_alike
    if alike:
        said.append(
            f"Of the {on_the_latest} on the later deployment, {alike} "
            f"{'is' if alike == 1 else 'are'} still to be replaced, by "
            f"{'one' if alike == 1 else 'ones'} declared with the same images and "
            f"settings: {_ONLY_REPLACED}"
        )

    # A rolling update can run more replicas than the deployment is sized for
    # while it surges. The count serving alone reads as the fleet the rollout
    # finishes with, so the size is said wherever the two differ.
    wanted = progress.replicas_wanted
    if serving != wanted:
        said.append(_the_size(wanted))

    said += _how_its_replicas_stand(progress)

    if account.going_out is not None:
        said.append(
            f"The revision it is converging on was deployed at "
            f"{account.going_out.occurred_at}, which is when the replicas first "
            f"differed."
        )

    return said


def _being_restarted(service: str, account: RolloutAccount) -> list[str]:
    """A deployment replacing its replicas by ones alike, part way through.

    Said of what the deployment declares, and no further. A setting it names and
    does not hold may have changed since the older replicas read it, so they are not
    said to run what the new ones do, nor every one of them the latest revision.
    """
    progress = account.progress
    said = [
        f"The replicas of the deployment of {service} are being replaced: "
        f"{progress.replicas_updated} of {progress.replicas_serving} so far. The "
        f"deployment declares the same images and settings for the new ones as for "
        f"the ones they replace: {_ONLY_REPLACED}"
    ]

    if progress.replicas_serving != progress.replicas_wanted:
        said.append(_the_size(progress.replicas_wanted))

    return [*said, *_how_its_replicas_stand(progress),
            *_the_latest_deployment(account.going_out)]


def _the_revision_going_out(going_out: ChangeEvent | None) -> str:
    if going_out is None:
        return "a revision the deployment history does not hold"

    return f"revision [{going_out.reference}]"


def _the_revision_before_it(before_it: ChangeEvent | None) -> str:
    """What the replicas that have not updated are running.

    Said as unknown rather than left out where the history has nothing earlier. A
    reader told only about the new revision reads the split as a count with one
    subject, which is the reading this channel exists to prevent.
    """
    if before_it is None:
        return (
            "whatever preceded it - there is no earlier deployment in the "
            "history to name it by"
        )

    return f"revision [{before_it.reference}]"

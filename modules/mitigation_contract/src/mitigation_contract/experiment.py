"""Which experiment an action is: what two incidents compare to ask whether one of them
ran what the other did or would.

Not the action's identity, which one incident compares within itself. That is the kind and
the subject, and every rollback of a service shares them, whichever deployment it took away,
as every revert of a flag does, whichever way it switched the flag. Within an incident that is
enough, since one rolls a service back once and puts a flag back once. Between incidents
months apart it would hold one deployment's failed rollback against another's, and a flag
switched off against switching it on.
"""

from __future__ import annotations

from dataclasses import dataclass

from mitigation_contract.action import (
    REVERT_FEATURE_FLAG,
    ROLL_BACK_DEPLOYMENT,
    Action,
    ActionIdentity,
    RevertFeatureFlag,
    the_identity_of,
    the_identity_recorded,
)
from mitigation_contract.circumstances import Circumstances
from mitigation_contract.taken_action import TakenAction
from mitigation_contract.undo_descriptor import DeploymentRollbackUndo, FlagUndo


@dataclass(frozen=True)
class Experiment:
    """An action's identity and, for a rollback, the revision it `took_away`, or, for a
    flag's revert, whether the flag was `switched_on` by it or off.

    Two that are equal are the same experiment. So a rollback of no known revision, and a
    revert that switched the flag no known way, raise `ValueError` rather than be one: each
    would equal another that nobody knows either. What makes one answers `None` there, and a
    reader that holds one may compare it.
    """

    identity: ActionIdentity
    took_away: str | None = None
    switched_on: bool | None = None

    def __post_init__(self) -> None:
        if _takes_a_revision_away(self.identity) and not self.took_away:
            raise ValueError(
                f"rolling [{self.identity.subject}] back is an experiment only with the "
                f"revision it took away, and there is no revision here"
            )

        if _switches_a_flag(self.identity) and self.switched_on is None:
            raise ValueError(
                f"reverting [{self.identity.subject}] is an experiment only with the way it "
                f"switched the flag, and there is none here"
            )


def an_experiment(identity: ActionIdentity,
                  *,
                  took_away: str | None,
                  switched_on: bool | None) -> Experiment | None:
    """The experiment of an action known by `identity`, or `None` where it is a rollback
    and which revision it `took_away` is not known, or a flag's revert and whether the flag
    was `switched_on` is not. Each of the two is read of its own kind alone."""
    if _takes_a_revision_away(identity):
        return Experiment(identity, took_away=took_away) if took_away else None

    if _switches_a_flag(identity):
        return Experiment(identity, switched_on=switched_on) if switched_on is not None else None

    return Experiment(identity)


def the_experiment_of(action: Action, circumstances: Circumstances) -> Experiment | None:
    """The experiment `action` would be, taken in `circumstances`.

    The revision a rollback would take away is that of the newest deployment read, which
    is the one the platform goes back from - so `None` for a rollback where none was read,
    or none could be. Which way a flag would be switched the action says itself.
    """
    deployed = circumstances.deployments or ()

    return an_experiment(
        the_identity_of(action),
        took_away=deployed[-1].reference if deployed else None,
        switched_on=action.enabled if isinstance(action, RevertFeatureFlag) else None
    )


def the_experiment_recorded(action: TakenAction) -> Experiment | None:
    """The experiment a stored row was, or `None` where its identity cannot be read
    (`the_identity_recorded`), or it is a rollback whose row does not hold what it found
    running, or a flag's revert whose row does not hold where it found the flag."""
    if not action.subject or \
            (identity := the_identity_recorded(action.type, action.subject)) is None:
        return None

    left = action.undo_descriptor

    return an_experiment(
        identity,
        took_away=left.was_on.revision if isinstance(left, DeploymentRollbackUndo) else None,
        switched_on=not left.was_enabled if isinstance(left, FlagUndo) else None
    )


def _takes_a_revision_away(identity: ActionIdentity) -> bool:
    return identity.action_type == ROLL_BACK_DEPLOYMENT


def _switches_a_flag(identity: ActionIdentity) -> bool:
    return identity.action_type == REVERT_FEATURE_FLAG

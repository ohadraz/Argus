"""Which experiment an action is: what two incidents compare to ask whether one of them
ran what the other did or would.

Not the action's identity, which one incident compares within itself. That is the kind and
the subject, and every rollback of a service shares them, whichever deployment it took away.
Within an incident that is enough, since one rolls a service back once. Between incidents
months apart it would hold one deployment's failed rollback against another's.
"""

from __future__ import annotations

from dataclasses import dataclass

from mitigation_contract.action import (
    ROLL_BACK_DEPLOYMENT,
    Action,
    ActionIdentity,
    the_identity_of,
    the_identity_recorded,
)
from mitigation_contract.circumstances import Circumstances
from mitigation_contract.taken_action import TakenAction
from mitigation_contract.undo_descriptor import DeploymentRollbackUndo


@dataclass(frozen=True)
class Experiment:
    """An action's identity and, for a rollback, the revision it `took_away`.

    Two that are equal are the same experiment. So a rollback of no known revision raises
    `ValueError` rather than be one: it would equal another that nobody knows either. What
    makes one answers `None` there, and a reader that holds one may compare it.
    """

    identity: ActionIdentity
    took_away: str | None = None

    def __post_init__(self) -> None:
        if _takes_a_revision_away(self.identity) and not self.took_away:
            raise ValueError(
                f"rolling [{self.identity.subject}] back is an experiment only with the "
                f"revision it took away, and there is no revision here"
            )


def an_experiment(identity: ActionIdentity, took_away: str | None) -> Experiment | None:
    """The experiment of an action known by `identity`, or `None` where it is a rollback
    and which revision it `took_away` is not known. That is read of a rollback alone."""
    if not _takes_a_revision_away(identity):
        return Experiment(identity)

    return Experiment(identity, took_away) if took_away else None


def the_experiment_of(action: Action, circumstances: Circumstances) -> Experiment | None:
    """The experiment `action` would be, taken in `circumstances`.

    The revision a rollback would take away is that of the newest deployment read, which
    is the one the platform goes back from - so `None` for a rollback where none was read,
    or none could be.
    """
    deployed = circumstances.deployments or ()

    return an_experiment(the_identity_of(action), deployed[-1].reference if deployed else None)


def the_experiment_recorded(action: TakenAction) -> Experiment | None:
    """The experiment a stored row was, or `None` where its identity cannot be read
    (`the_identity_recorded`), or it is a rollback whose row does not hold what it found
    running."""
    if not action.subject or \
            (identity := the_identity_recorded(action.type, action.subject)) is None:
        return None

    left = action.undo_descriptor

    return an_experiment(identity,
                         left.was_on.revision if isinstance(left, DeploymentRollbackUndo) else None)


def _takes_a_revision_away(identity: ActionIdentity) -> bool:
    return identity.action_type == ROLL_BACK_DEPLOYMENT

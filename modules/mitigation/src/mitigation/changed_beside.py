"""What else was changed while a change of Argus's was watched, asked before the
service's recovery is put down to that change."""

from __future__ import annotations

import logging
from collections.abc import Callable, Iterable
from datetime import datetime
from typing import Final, NamedTuple, Protocol

from core import Now, said_in_its_words, to_iso, utc_now
from evidence_contract import ChangeEvent, ChangeKind, Window, as_a_change
from mitigation_contract import RevertFeatureFlag, RollBackDeployment

from mitigation.actions import Action
from mitigation.recent_changes import DeploymentsBetween, FlagChangesSince

logger = logging.getLogger(__name__)

# The two histories, as a sentence names one that could not be read.
_THE_FLAGS: Final = "flag changes"
_THE_DEPLOYMENTS: Final = "deployments"


class WhatElseChanged(NamedTuple):
    """The changes somebody other than Argus made to a service, oldest first, and
    each history nobody could read, with why.

    The two together, because one history that did not answer takes nothing from
    what the other said.
    """

    changes: list[ChangeEvent]
    unread: list[str]


class ReadWhatElseChanged(Protocol):
    """What somebody other than Argus has changed on `service` since a moment. Never
    raises for a history that could not be read: that is part of the answer."""

    def __call__(self, service: str, /, *, since: datetime) -> WhatElseChanged: ...


def what_else_changed(service: str,
                      /,
                      *,
                      since: datetime,
                      flag_changes: FlagChangesSince,
                      deployments: DeploymentsBetween,
                      now: Now = utc_now) -> WhatElseChanged:
    """The changes of `service`'s flags, to who gets one among them, and its deployments
    from `since` to now, with what the provider and the platform say Argus made left out.

    A change nobody can say of is kept, for `fetch_recent_flag_changes`' reason: what
    is lost by leaving a person's change out is worse than what is lost by keeping one
    of Argus's.
    """
    unread: list[str] = []

    toggled = _read(
        lambda: [as_a_change(change)
                 for change in flag_changes(service=service, since=since)
                 if change.made_by_argus is not True],
        _THE_FLAGS, service, unread
    )
    deployed = _read(
        lambda: deployments(service=service, window=Window(start=since, end=now()),
                            excluding_argus_s_own=True),
        _THE_DEPLOYMENTS, service, unread
    )

    return WhatElseChanged(changes=_oldest_first([*toggled, *deployed]), unread=unread)


def what_else_changed_beside(action: Action,
                             read: ReadWhatElseChanged,
                             /,
                             *,
                             watched: str,
                             since: datetime) -> WhatElseChanged:
    """What somebody else changed since `since` that could have brought the `watched`
    service back beside `action`: on that service, and on the one the action was taken
    on where that is another.

    A change to the action's own subject is left out, and a change to who gets its flag is
    not: Argus never makes one. Whether the subject still stands
    as Argus left it was asked by then, and a provider that cannot say whose a change
    is reports Argus's own here.
    """
    answers = [read(service, since=since)
               for service in dict.fromkeys([watched, action.service or watched])]

    return WhatElseChanged(
        changes=_oldest_first(change for answer in answers for change in answer.changes
                              if not _is_the_actions_own(change, action)),
        unread=[why for answer in answers for why in answer.unread]
    )


def in_words(changes: list[ChangeEvent]) -> str:
    """The changes as one phrase, each with when it was made and, where it is known, by
    whom."""
    return ", and ".join(
        f"{change.summary} at {to_iso(change.occurred_at)}"
        + (f" by {change.actor}" if change.actor else "")
        for change in changes
    )


def _is_the_actions_own(change: ChangeEvent, action: Action) -> bool:
    if isinstance(action, RevertFeatureFlag):
        return change.kind is ChangeKind.FLAG_TOGGLE and change.reference == action.flag

    return isinstance(action, RollBackDeployment) and change.kind is ChangeKind.DEPLOY


def _oldest_first(changes: Iterable[ChangeEvent]) -> list[ChangeEvent]:
    return sorted(changes, key=lambda change: change.occurred_at)


def _read(read: Callable[[], list[ChangeEvent]],
          history: str,
          service: str,
          unread: list[str]) -> list[ChangeEvent]:
    """What `read` answers, or nothing, with the history added to `unread`."""
    try:
        return read()
    except Exception as error:
        logger.warning("what else was changed during a wait could not be read",
                       exc_info=True, extra={"history": history, "service": service})
        unread.append(f"the {history} of [{service}] could not be read: "
                      f"{said_in_its_words(error)}")

        return []

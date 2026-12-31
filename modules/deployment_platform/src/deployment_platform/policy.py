"""Argus's own rules for changing a deployment: how much it may ask for, what a plan
made earlier is held to, which deployment it may go back to, when a change is still
its own, and what a put-back does with what it finds.

The port promises them (`port.DeploymentPlatformWrites`) and an adapter applies
them, whichever platform it asks: what a platform says is the adapter's to read,
and what Argus does about it is decided here. Pure functions over the values read,
naming no platform, no object and no words - what is refused is the adapter's to
say, since only it knows what it read. `most`, wherever a rule takes it, is the most
replicas Argus may ask for of the service (`deployed.DeployedAs`).
"""

from __future__ import annotations

from collections.abc import Sequence
from enum import Enum, auto
from itertools import groupby
from typing import Protocol


def the_count_to_ask_for(running: int, *, most: int) -> int:
    """How many replicas a scale-out asks for of a deployment running `running`:
    twice that, up to `most` and never past it."""
    return min(running * 2, most)


def the_largest_count_within(ceiling: int | None, *, most: int) -> int:
    """How large a scale-out may make a deployment whose autoscaler's ceiling is
    `ceiling`: to `most`, or to the ceiling where that is lower - and to `most` where
    it is `None`, for a deployment no autoscaler sizes. Every replica over the ceiling
    is taken back."""
    return most if ceiling is None else min(ceiling, most)


def may_ask_for_the_count(asked_for: int | None, *, found: int, most: int) -> bool:
    """Whether a plan to scale out from `found` may ask for `asked_for`: more than what
    was found, and no more than the rule gives now. Fewer than it gives now is a plan
    made while less was allowed, and is as right as it was. Never a plan that does not
    say what it asks for."""
    return (asked_for is not None
            and found < asked_for <= the_count_to_ask_for(found, most=most))


def is_as_large_as_it_may_be(running: int, *, most: int) -> bool:
    """Whether a deployment running `running` replicas is at `most`, or past it -
    and a scale-out of it exhausted."""
    return running >= most


def the_highest_floor_within(ceiling: int, *, most: int) -> int:
    """How high a pin may raise the floor of an autoscaler whose ceiling is
    `ceiling`: to the ceiling, or to `most` where that is lower."""
    return min(ceiling, most)


def may_ask_for_the_floor(asked_for: int, *,
                          found: int,
                          ceiling: int | None,
                          most: int) -> bool:
    """Whether a plan to raise a floor from `found` may ask for `asked_for`: higher
    than what was found, and no higher than `ceiling` and `most` allow - a `ceiling`
    of `None` where there is no autoscaler to read one off, and nothing to hold the
    plan to but what it found."""
    return asked_for > found and (ceiling is None
                                  or asked_for <= the_highest_floor_within(ceiling, most=most))


def may_ask_for_the_card(asked_for: str, *, found: str | None) -> bool:
    """Whether a plan to hold pods to a card may ask for `asked_for`, where they
    were held to `found` - `None` for no card at all: a pin moves them somewhere
    they were not held."""
    return asked_for != found


class WhatItApplied(Protocol):
    """What a deployment applied, in the two parts it can go back on: the
    revision, and the source it was applied from. Each as the adapter spells it,
    so that two are equal exactly where the platform takes them for one."""

    @property
    def revision(self) -> str: ...

    @property
    def source(self) -> str: ...


class Deployed(Protocol):
    """A deployment the platform recorded, as far as what it applied goes."""

    @property
    def applied(self) -> WhatItApplied: ...


def the_deployment_to_return_to[D: Deployed](history: Sequence[D]) -> D | None:
    """The deployment a rollback from the newest of `history` - oldest first -
    returns to: the last of the stretch applying one source at one revision
    before the stretch running. `None` where there is none, and where the newest
    stretch is itself a return: what ran before that is what somebody took away,
    and going back to it would bring it back."""
    stretches = [stretch[-1] for stretch in _the_stretches(history)]

    if len(stretches) < 2 or _is_a_return(stretches):
        return None

    return stretches[-2]


def the_first_of_each_stretch[D: Deployed](history: Sequence[D]) -> list[D]:
    """Every deployment of `history` - oldest first - by the entry it began with:
    the first of each stretch applying one source at one revision, as a rollback
    tells one deployment from another."""
    return [stretch[0] for stretch in _the_stretches(history)]


class ComparedWithItsPlan(Enum):
    """Where a change of Argus's stands, compared with its plan."""

    # The value Argus asked for, under the mark of the action that asked for it.
    MADE = auto()
    # The value the plan found, under no mark of the action's: still to be made.
    AS_FOUND = auto()
    # Anything else, which is somebody's change since.
    CHANGED_SINCE = auto()


def compared_with_its_plan(*,
                           ours: bool,
                           as_asked: bool,
                           as_found: bool) -> ComparedWithItsPlan:
    """Where a change stands, told by its mark and its value together.

    `ours` is whether the object changed carries this action's mark, `as_asked`
    whether its value is the one asked for, and `as_found` whether it is the one
    the plan found. Neither says it alone: a person can set the very value Argus
    asked for, and a person's edit leaves Argus's mark where it was. Where the
    value says nothing of whose it is - a count a controller moves - both are
    true, and the mark alone decides.
    """
    if ours and as_asked:
        return ComparedWithItsPlan.MADE

    if not ours and as_found:
        return ComparedWithItsPlan.AS_FOUND

    return ComparedWithItsPlan.CHANGED_SINCE


class WhatAPutBackDoes(Enum):
    """What a put-back does about the value a change of Argus's set."""

    # Still Argus's: the value the change found is written back.
    WRITES_IT_BACK = auto()
    # Already where Argus found it: nothing is written, and it counts as put back.
    FINDS_IT_BACK = auto()
    # Somebody's since: nothing is written, and it is said as found.
    LEAVES_IT = auto()


def what_a_put_back_does(*, ours: bool, as_asked: bool, as_found: bool) -> WhatAPutBackDoes:
    """What a put-back does about the value it finds, told as
    `compared_with_its_plan` is told it.

    One answer differs from that comparison, and only one: the value Argus found,
    under Argus's own mark. A write has to call it changed since, because this
    action's change was made and somebody took it away. A put-back asks only
    whether the value is back, and it is, whoever put it there.
    """
    if as_asked:
        return WhatAPutBackDoes.WRITES_IT_BACK if ours else WhatAPutBackDoes.LEAVES_IT

    return WhatAPutBackDoes.FINDS_IT_BACK if as_found else WhatAPutBackDoes.LEAVES_IT


def _is_a_return(stretches: Sequence[Deployed]) -> bool:
    """Whether the newest of `stretches` goes back on something: whether either
    part of what it changed from the stretch before it - the revision, or the
    whole source - is back to a value an earlier stretch held.

    Either part apart, because a deployment goes back on either alone. Whole
    deployments compared would miss a revision reverted while the source has moved
    on, and a rollback from that would re-apply the revision somebody reverted.
    And only what it changed, because a part it left alone holding an earlier
    value is no going back: a source edited at an unchanged revision is a change
    of its own to roll back."""
    newest, before = stretches[-1].applied, stretches[-2].applied
    earlier = [stretch.applied for stretch in stretches[:-1]]

    return ((newest.revision != before.revision
             and newest.revision in {applied.revision for applied in earlier})
            or (newest.source != before.source
                and newest.source in {applied.source for applied in earlier}))


def _the_stretches[D: Deployed](history: Sequence[D]) -> list[list[D]]:
    """The stretches of `history` applying one source at one revision, oldest
    first: consecutive entries applying the same are one deployment synced more
    than once. A revision alone is not one deployment - a source edited at one
    commit is a deployment of its own."""
    return [list(stretch) for _, stretch in groupby(
        history, key=lambda deployed: (deployed.applied.revision, deployed.applied.source)
    )]

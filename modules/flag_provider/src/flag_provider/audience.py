"""Who a flag is given to by one of its strategies, in words, and whether two of them
let the same users through.

A strategy is the provider's rule for a flag that is on: a share of users, and what they
are held to - segments the provider keeps, and conditions on what the service says of
whoever asks. A flag with several is given to whoever any of them lets through, and one
with none to everybody.

The words name the share, the segments and what a condition is about. The values a
condition holds are counted and never said: they are user ids and addresses, and the
words are read by people and by a model.
"""

from __future__ import annotations

import json
import math
from collections.abc import Mapping, Sequence
from typing import Any, Final, NamedTuple

# A strategy, as the provider writes one: in the read of a flag, and in the log's rows.
NAME: Final = "name"
PARAMETERS: Final = "parameters"
CONSTRAINTS: Final = "constraints"
SEGMENTS: Final = "segments"
DISABLED: Final = "disabled"

# The strategies the provider has of its own, and the parameter each says its share, or
# its users, under. Any other name is one a deployment added.
_TO_EVERYBODY: Final = "default"
_GRADUAL_ROLLOUT: Final = "flexibleRollout"
_THE_SHARE_OF: Final[Mapping[str, str]] = {
    _GRADUAL_ROLLOUT: "rollout",
    "gradualRolloutUserId": "percentage",
    "gradualRolloutSessionId": "percentage",
    "gradualRolloutRandom": "percentage"
}
_TO_NAMED_USERS: Final = "userWithId"
_NAMED_USERS: Final = "userIds"

# What a gradual rollout deals its share by, and the two that leave nobody out: any other
# is a field of whoever asks, and one asking without it is let through by no share.
_DEALT_BY: Final = "stickiness"
_DEALT_TO_ANYBODY: Final = frozenset({"default", "random"})

# A constraint, as the provider writes one.
_ABOUT: Final = "contextName"
_OPERATOR: Final = "operator"
_VALUES: Final = "values"
_VALUE: Final = "value"
_INVERTED: Final = "inverted"
_CASE_INSENSITIVE: Final = "caseInsensitive"

# How each operator is said, and how it is where the constraint is turned round.
_AN_OPERATOR_IN_WORDS: Final[Mapping[str, tuple[str, str]]] = {
    "IN": ("is", "is not"),
    "NOT_IN": ("is not", "is"),
    "STR_STARTS_WITH": ("starts with", "does not start with"),
    "STR_ENDS_WITH": ("ends with", "does not end with"),
    "STR_CONTAINS": ("contains", "does not contain"),
    "NUM_EQ": ("is", "is not"),
    "NUM_GT": ("is above", "is not above"),
    "NUM_GTE": ("is at least", "is not at least"),
    "NUM_LT": ("is below", "is not below"),
    "NUM_LTE": ("is at most", "is not at most"),
    "DATE_AFTER": ("is after", "is not after"),
    "DATE_BEFORE": ("is before", "is not before"),
    "SEMVER_EQ": ("is", "is not"),
    "SEMVER_GT": ("is above", "is not above"),
    "SEMVER_LT": ("is below", "is not below")
}
_ANY_OTHER_OPERATOR: Final = ("is held to", "is not held to")

_THE_WHOLE_SHARE: Final = 100


class Who(NamedTuple):
    """Whom a strategy lets through: in words, and as what decides it.

    `decided_by` is everything the provider decides from, the values the words leave out
    among it: two with the same let the same users through. It is compared and never
    said.
    """

    words: str
    decided_by: str


EVERYBODY: Final = Who("everybody", "everybody")
NOBODY: Final = Who("nobody", "nobody")
# Beside another strategy, one that is not there lets nobody through.
NO_SUCH_RULE: Final = Who("no such rule", NOBODY.decided_by)
# The provider kept no record of the strategy, which is not the strategy being gone.
NOT_RECORDED: Final = Who("not recorded", "not recorded")

# What tells two apart where they differ in what the words leave out.
_WITH_OTHER_VALUES: Final = " with other values"


class Segment(NamedTuple):
    """A segment as it was at one moment: the constraints whoever is in it meets."""

    id: int
    constraints: Sequence[Mapping[str, Any]]


def let_through_by(strategy: Mapping[str, Any], segment: Segment | None = None) -> Who:
    """Whom `strategy`, as the provider writes one, lets through.

    `segment` is one it is held to that was looked into: said with how many values it
    holds, and compared by them. Every other is said by its id alone.

    One that says no share, or names no users, lets nobody through: the provider keeps
    such a strategy, and decides it so. Raises what reading a constraint not in the
    provider's shape raises: whom it lets through is then not known, and is not to be
    guessed.
    """
    if strategy.get(DISABLED):
        return NOBODY

    share = _the_share_said(strategy)
    held_to = [_a_segment_said(each, segment) for each in _the_segments_of(strategy)]
    conditions = [_a_constraint_said(each) for each in strategy.get(CONSTRAINTS) or ()]

    if share == NOBODY.words:
        return NOBODY

    if share == EVERYBODY.words and not held_to and not conditions:
        return EVERYBODY

    return Who(
        words=share
        + (f" in {' and '.join(held_to)}" if held_to else "")
        + (f" where {' and '.join(conditions)}" if conditions else ""),
        decided_by=_what_decides(strategy, segment)
    )


def moves_nobody(before: Who, after: Who) -> bool:
    """Whether the two let the same users through. What was not recorded is not known to."""
    return before.decided_by == after.decided_by and before != NOT_RECORDED


def in_words(before: Who, after: Who) -> tuple[str, str]:
    """The two as they are said beside each other. Where they are said alike, the later
    says that what the words leave out is not."""
    if before.words == after.words and before != after:
        return before.words, after.words + _WITH_OTHER_VALUES

    return before.words, after.words


def is_held_to(strategy: Mapping[str, Any], segment: int) -> bool:
    """Whether whoever `strategy` lets through is in the segment of that id."""
    return segment in _the_segments_of(strategy)


def _the_segments_of(strategy: Mapping[str, Any]) -> list[int]:
    return sorted(int(segment) for segment in strategy.get(SEGMENTS) or ())


def _the_share_said(strategy: Mapping[str, Any]) -> str:
    """The users a strategy starts from, before what it holds them to."""
    name = strategy[NAME]
    parameters = strategy.get(PARAMETERS) or {}

    if name == _TO_EVERYBODY:
        return EVERYBODY.words

    if name == _TO_NAMED_USERS:
        named = len(_the_users_named(parameters))

        return f"{named} named user{'' if named == 1 else 's'}" if named else NOBODY.words

    if name not in _THE_SHARE_OF:
        return f"whoever the strategy {name} lets through"

    share = _the_number_in(parameters.get(_THE_SHARE_OF[name]))

    if share <= 0:
        return NOBODY.words

    if share < _THE_WHOLE_SHARE:
        return f"{share:g}% of users"

    dealt_by = parameters.get(_DEALT_BY)

    return (EVERYBODY.words if not dealt_by or dealt_by in _DEALT_TO_ANYBODY
            else f"{EVERYBODY.words} with a {dealt_by}")


def _the_number_in(share: object) -> float:
    """A share as the provider reads one: none where it is not said, or is no number."""
    try:
        said = float(str(share))
    except ValueError:
        return 0

    return 0 if math.isnan(said) else said


def _the_users_named(parameters: Mapping[str, Any]) -> list[str]:
    listed: str = parameters.get(_NAMED_USERS) or ""

    return sorted(user.strip() for user in listed.split(",") if user.strip())


def _a_segment_said(segment: int, looked_into: Segment | None) -> str:
    if looked_into is None or looked_into.id != segment:
        return f"segment {segment}"

    held = sum(len(_the_values_of(each)) for each in looked_into.constraints)

    return f"segment {segment} ({held} value{'' if held == 1 else 's'})"


def _a_constraint_said(constraint: Mapping[str, Any]) -> str:
    plain, turned_round = _AN_OPERATOR_IN_WORDS.get(constraint[_OPERATOR], _ANY_OTHER_OPERATOR)
    held = len(_the_values_of(constraint))

    return (f"{constraint[_ABOUT]} {turned_round if constraint.get(_INVERTED) else plain} "
            f"{'a given value' if held == 1 else f'one of {held} values'}")


def _the_values_of(constraint: Mapping[str, Any]) -> list[str]:
    """The values a constraint holds, in an order of their own: an operator that takes
    one keeps it apart from the list the others keep theirs in."""
    listed = constraint.get(_VALUES) or ()
    one = constraint.get(_VALUE)

    return sorted(str(value) for value in (*listed, *(() if one in (None, "") else (one,))))


def _what_decides(strategy: Mapping[str, Any], segment: Segment | None) -> str:
    """Everything of `strategy` that who it lets through turns on, written one way
    whichever order the provider listed it in. A title and a place among the rest are
    not of it."""
    return json.dumps([
        strategy[NAME],
        {name: str(value) for name, value in (strategy.get(PARAMETERS) or {}).items()},
        _written_one_way(strategy.get(CONSTRAINTS) or ()),
        _the_segments_of(strategy),
        _written_one_way(segment.constraints) if segment is not None else None
    ], sort_keys=True)


def _written_one_way(constraints: Sequence[Mapping[str, Any]]) -> list[str]:
    return sorted(json.dumps([
        constraint[_ABOUT],
        constraint[_OPERATOR],
        _the_values_of(constraint),
        bool(constraint.get(_INVERTED)),
        bool(constraint.get(_CASE_INSENSITIVE))
    ]) for constraint in constraints)

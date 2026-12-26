"""What a stored row is brought up to before it is read, and what a row that
cannot be read is said to be.

Every row holding a model's dump says which shape it was written in - a number
beside the dump, not inside it, so the dump keeps the keys anything reading it
by key reads. A reader brings an older row up to the shape its models have now,
one step at a time, before it validates anything (`up_to_date`).

A row in a shape the reader does not know was written by a newer Argus. It is
not guessed at - read as the shape the reader knows, it would be read with
whatever the newer one moved sitting in the wrong field - and it is said to be
newer (`NewerShape`), because what a reader does with it differs from what it
does with a row it cannot bring up: a row a newer release wrote is waited for,
since the release that knows it will read it, and one nobody can read is passed
over, since waiting would stop everything behind it for good (`Unreadable`).
A reader that does neither raises `RowUnreadable`, which either is, so whoever
asked can tell a row that cannot be read from a database that did not answer.

A column read through `the_word` holds one word of a vocabulary only Argus
writes, and has no shape beside it and needs none: a word the reader does not
know is a newer release's, and is said to be. That holds because no word leaves
such a vocabulary while a row still holds it. An action's type and its outcome
are not read so: a word either no longer knows is history, and comes back out of
the table as that (`mitigation_contract.action`).

The shapes a kind has been through are a value handed to `up_to_date`, not a
registry anybody writes into: the shipped ones by default (`SHIPPED`), and a
test's own where a test needs steps no release has shipped.

A field added to a stored kind takes a step, default or not, and so does a value
one of its fields could not hold before, so an older reader waits rather than
misreads: one that ignored a field it does not know would read a narrowed log
read as a whole one, and say so, and one handed a value it does not know would
pass the row over as one nobody can read. A walk's saved state is no row and is
brought up by no step, and is made mostly of the kernel's models and the
contract packages' (`evidence_contract`, `investigation_contract` and
`mitigation_contract`): a field or a value added to one it holds raises its
number as well (the orchestrator's `WALK_STATE_SHAPE`), and so does moving one
to another module.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from typing import Final, Self

from core.failures import said_with_its_type

# What a row holds as a reader reads it: JSON, and wider than JSON by the
# Decimals and datetimes psycopg reads a document's own columns as.
type Stored = (None | bool | int | float | str | Decimal | datetime
               | list[Stored] | dict[str, Stored])

# One step: what one write stored, in one shape, in, and the same in the next
# shape, out - one JSON value for most kinds, and for the postmortem and the
# synopsis every column of the document by name, as psycopg reads it, since a
# step may move a field from one column to another. Stored values rather than
# a model, because the model is what the row is being brought up to.
type Upcaster = Callable[[Stored], Stored]

# The shape every kind starts at, and the one a row written before shapes were
# recorded is read as.
FIRST_SHAPE: Final = 1


class RowUnreadable(Exception):
    """A row that is there and cannot be read, by this release or by any."""


class NewerShape(RowUnreadable):
    """A row written in a shape the reader does not know - by a newer Argus."""


@dataclass(frozen=True)
class Shapes:
    """Every step each stored kind has taken from its first shape, in order.

    A kind is at its first shape and one shape on for each step it has taken,
    so the shape a kind is at now cannot disagree with the steps that reach it.
    A kind with no steps is at its first shape - every kind is, until a shape
    changes.
    """

    upcasters: Mapping[str, Sequence[Upcaster]] = field(default_factory=dict)

    def current(self, kind: str) -> int:
        """The shape `kind` is written in now."""
        return FIRST_SHAPE + len(self.upcasters.get(kind, ()))


# The kinds of stored dump, by the name `Shapes` knows each one under.
# The alert an incident was opened for.
ALERT: Final = "alert"
# What an earlier incident tried, as long-term memory keeps it.
REMEMBERED_INCIDENT: Final = "remembered-incident"
# The evidence a candidate cause was formed on.
EVIDENCE: Final = "evidence"
# A change an action made or planned, as a put-back reads it - a plan and a
# change made are the one shape.
UNDO_DESCRIPTOR: Final = "undo-descriptor"
# The postmortem, every one of its columns together.
POSTMORTEM: Final = "postmortem"
# The executive synopsis, every one of its columns together.
EXECUTIVE_SYNOPSIS: Final = "executive-synopsis"
# The fix Code-Fix claimed before writing any of it.
FIX_CLAIM: Final = "fix-claim"
# A channel asked about a span of time, as the event log stores it.
RETRIEVAL_REQUESTED: Final = "retrieval-requested"
# The lines a log read returned, as the event log stores them.
LOGS_RETRIEVED: Final = "logs-retrieved"
# How far a deployment had rolled out, as the event log stores the read.
ROLLOUT_READ: Final = "rollout-read"


def read_whole(raw: Stored) -> Stored:
    """A log request or read stored before reads could be narrowed: every one
    of them was a read of the whole window. Anything but a mapping is passed
    on as it stands, for the model it is read as to refuse."""
    if not isinstance(raw, dict):
        return raw

    return {**raw, "containing": None}


def narrowed_to_nothing(raw: Stored) -> Stored:
    """A postmortem stored before log reads could be narrowed: where it says
    what the logs show of a stretch the metrics missed, none of the reads
    behind it was narrowed. Anything it cannot read so is passed on as it
    stands, for the model it is read as to refuse."""
    if not isinstance(raw, dict):
        return raw

    impact = raw.get("impact")
    if not isinstance(impact, dict):
        return raw

    logs_in_the_gap = impact.get("logs_in_the_gap")
    if not isinstance(logs_in_the_gap, dict):
        return raw

    gap: Stored = {**logs_in_the_gap, "narrowed_to": []}

    return {**raw, "impact": {**impact, "logs_in_the_gap": gap}}


def looked_at(raw: Stored) -> Stored:
    """A rollout read stored before one could say the platform had yet to look at
    the latest change. It stands as it was written: saying nothing of that is how
    a rollout the platform has looked at is written still."""
    return raw


def with_none_unavailable(raw: Stored) -> Stored:
    """A rollout read stored before one could say how many replicas were not
    available. It stands as it was written: saying nothing of that is how a rollout
    with none unavailable is written still."""
    return raw


# The shapes this release reads and writes.
SHIPPED: Final = Shapes(upcasters={
    RETRIEVAL_REQUESTED: (read_whole,),
    LOGS_RETRIEVED: (read_whole,),
    ROLLOUT_READ: (looked_at, with_none_unavailable),
    POSTMORTEM: (narrowed_to_nothing,)
})


def up_to_date(kind: str, shape: int, raw: Stored, shapes: Shapes = SHIPPED) -> Stored:
    """`raw`, a row of `kind` written in `shape`, brought up to the shape
    `kind` is at now, through every step after `shape` in order.

    Raises `NewerShape` where `shape` is newer than `shapes` knows, and
    `ValueError` where it is no shape at all.
    """
    current = shapes.current(kind)

    if shape < FIRST_SHAPE:
        raise ValueError(f"shape {shape} of [{kind}] is no shape: the first is {FIRST_SHAPE}")

    if shape > current:
        raise NewerShape(f"shape {shape} of [{kind}], and this reader knows up to {current}")

    for upcast in shapes.upcasters.get(kind, ())[shape - FIRST_SHAPE:]:
        raw = upcast(raw)

    return raw


def the_word[Word: StrEnum](words: type[Word], stored: str, held_as: str) -> Word:
    """The word of `words` a column holds, where only Argus writes the column.

    Raises `NewerShape` at a word that is none of them, saying it was stored as
    `held_as`: no release but a newer one can have written it.
    """
    for word in words:
        if word == stored:
            return word

    raise NewerShape(f"[{stored}] as {held_as}, which this reader does not know")


@dataclass(frozen=True)
class Unreadable:
    """A row a reader could not read, in place of what it would have read.

    `why` is what stopped it, said by the failure's type and its own words -
    a reader fails on whatever the row holds, foreseen or not; `newer` is whether it
    was written in a shape the reader does not know - waited for, where a row
    nobody can read is passed over. Where the row is, each reader says in its
    own terms.
    """

    why: str
    newer: bool

    @classmethod
    def of(cls, failure: Exception) -> Self:
        """A row unreadable for `failure`."""
        return cls(why=said_with_its_type(failure), newer=isinstance(failure, NewerShape))

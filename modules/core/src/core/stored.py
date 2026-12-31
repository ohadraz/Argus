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

How a row is brought up is here, and what a row holds is not. The kinds there
are, and the steps each has taken, belong to the package that reads the rows back
as models, which keeps them as one `Shapes`: the events in `incident_events`, the
record's other rows in `incident_record`, long-term memory's in
`incident_memory`. A row is written in the shape that value gives and read with
the same value. `up_to_date` has no shapes of its own to use where it is handed
none, and a `Shapes` names every kind its package stores, the ones that have
taken no step too: asked about any other, it raises (`KindNotDeclared`) rather
than answer the first shape. It is a value, not a registry anybody writes into,
so a test hands over its own where it needs steps no release has shipped.

A field added to a stored kind takes a step, default or not, and so does a value
one of its fields could not hold before, so an older reader waits rather than
misreads: one that ignored a field it does not know would read a narrowed log
read as a whole one, and say so, and one handed a value it does not know would
pass the row over as one nobody can read. Where the older row cannot say what the
field held, the step writes `NOT_RECORDED`, and the field has no default: one read as
empty would say of the row both that there was none and that nobody recorded it.

A walk's saved state is no row and is brought up by no step, so a field added to a
model it holds has its default. It is made mostly of the kernel's models and the
contract packages' (`evidence_contract`, `investigation_contract` and
`mitigation_contract`): a field or a value added to one it holds raises its
number as well (the orchestrator's `WALK_STATE_SHAPE`), and so does moving one
to another module.
"""

from __future__ import annotations

from collections.abc import Callable, Generator, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any, Final, Literal, Self, override

from pydantic import BaseModel, ConfigDict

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


class KindNotDeclared(LookupError):
    """A kind asked of shapes that do not name it: a mistake in the code that
    asked, never anything a row holds."""


class NotRecorded(BaseModel):
    """What a field holds where the release that wrote the row did not carry it.

    Written by a step alone, never by whoever writes a row today. A value and not a word,
    since a word in a field that holds text would come back as text. Asked whether it is
    so, or walked through, it raises `TypeError`: any object is true, and a model can be
    walked through, so a reader that forgot this answer would be told yes, or handed an
    entry nobody wrote. Both are typed as ordinary answers, so a type checker names that
    reader: typed as never answering, it would take this value for one already ruled out.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    not_recorded: Literal[True]

    def __bool__(self) -> bool:
        raise TypeError("a field that was not recorded is neither so nor not so")

    @override
    def __iter__(self) -> Generator[tuple[str, Any]]:
        raise TypeError("a field that was not recorded holds nothing to walk through")


NOT_RECORDED: Final = NotRecorded(not_recorded=True)


def saying_it_lacks(row: dict[str, Stored], *fields: str) -> dict[str, Stored]:
    """`row`, with each of `fields` that it lacks said to be not recorded.

    A dump writes every field it has, so an absent key is a field that the release which
    wrote the row did not carry, and one that holds `null` is an answer, left as it is.
    """
    return {**row, **{field: NOT_RECORDED.model_dump() for field in fields
                      if field not in row}}


def known[Value](value: Value | NotRecorded) -> Value | None:
    """The value, or `None` where it was not recorded: for a reader that says the same
    of a field nobody recorded as of one that holds nothing."""
    return None if isinstance(value, NotRecorded) else value


def written_now[Value](value: Value | NotRecorded) -> Value:
    """The value, for the one that wrote it and reads it back in the same release.

    Raises `ValueError` where it was not recorded: no writer writes that, so whoever asked
    holds a row from another release.
    """
    if isinstance(value, NotRecorded):
        raise ValueError("a field written by this release says that it was not recorded")

    return value


@dataclass(frozen=True)
class Shapes:
    """The kinds one package stores, and every step each has taken from its
    first shape, in order.

    A kind is at its first shape and one shape on for each step it has taken,
    so the shape a kind is at now cannot disagree with the steps that reach it.
    A kind that has taken none is named with none.
    """

    upcasters: Mapping[str, Sequence[Upcaster]]

    def steps_of(self, kind: str) -> Sequence[Upcaster]:
        """The steps `kind` has taken, in order, none where it has taken none.

        Raises `KindNotDeclared` where these shapes do not name `kind`: read or
        written as one with no steps, a row would be wrong and say nothing.
        """
        if kind not in self.upcasters:
            raise KindNotDeclared(f"[{kind}] is none of the kinds these shapes name: "
                                  f"{sorted(self.upcasters)}")

        return self.upcasters[kind]

    def current(self, kind: str) -> int:
        """The shape `kind` is written in now. Raises as `steps_of` does."""
        return FIRST_SHAPE + len(self.steps_of(kind))


def as_it_stands(because: str) -> Upcaster:
    """A step that leaves the row as it was written, which every kind takes where a row may
    say something new and an older one says nothing false.

    It is there for the reader of the release before, which cannot read what is new: with a
    shape to tell it by, that reader waits instead of passing the row over. `because` says
    which rows take it, as "stored before a row could say so", and is the step's docstring.
    """
    def step(raw: Stored) -> Stored:
        return raw

    step.__doc__ = because

    return step


def up_to_date(kind: str, shape: int, raw: Stored, shapes: Shapes) -> Stored:
    """`raw`, a row of `kind` written in `shape`, brought up to the shape
    `shapes` has `kind` at now, through every step after `shape` in order.

    Raises `NewerShape` where `shape` is newer than `shapes` knows,
    `ValueError` where it is no shape at all, and `KindNotDeclared` where
    `shapes` does not name `kind` - and whatever a step raises, which is not known in
    advance: each was written for what an older release stored, and may be run over a
    row it was not written for. So a reader that says what stopped it catches any
    failure, not a list of them.
    """
    current = shapes.current(kind)

    if shape < FIRST_SHAPE:
        raise ValueError(f"shape {shape} of [{kind}] is no shape: the first is {FIRST_SHAPE}")

    if shape > current:
        raise NewerShape(f"shape {shape} of [{kind}], and this reader knows up to {current}")

    for upcast in shapes.steps_of(kind)[shape - FIRST_SHAPE:]:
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

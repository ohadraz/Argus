"""What a stored value can hold, as one short word that changes when it does.

A row, and a walk's saved state, outlives the release that wrote it, so a release
that changes what one can hold raises a number (`core.stored`). The word is written
down beside the number, and a case compares the two with the models as they are.

A pydantic release that spells schemas differently changes every word at once, though
nothing stored has changed. The words are then written down again, and no number is
raised.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from hashlib import sha256
from typing import Any, Final, NamedTuple

from pydantic import TypeAdapter

from argus_testkit.assertions import Assertion

# Where a schema keeps the models it refers to, and how it refers to one.
_DEFINITIONS: Final = "$defs"
_REFERENCE: Final = "$ref"
_PROPERTIES: Final = "properties"

# What a schema says that is not what a value can hold: words for a reader, what is
# read where nothing was stored, and how a union is told apart - which each member
# says for itself, by the one value its kind can have.
_NOT_WHAT_IS_HELD: Final = frozenset({"title", "description", "default", "examples",
                                      "required", "discriminator", _DEFINITIONS})


class WrittenDown(NamedTuple):
    """The number a stored kind is at, and the word for what it can hold there."""

    shape: int
    holds: str


def what_it_holds(stored: Any, *beside: str) -> str:
    """The word for what `stored`, a model or any other type pydantic knows, can hold
    once dumped, with whatever else a reader needs `beside` it.

    The same word for the same fields and values, whatever order they are declared in
    and whatever the classes among them are called: a renamed class stores what it did.
    Where the names matter to whoever reads it back, they are handed over beside it.
    """
    schema = TypeAdapter(stored).json_schema(mode="serialization")
    held = _held_by(schema, schema.get(_DEFINITIONS, {}), within=())

    return sha256(json.dumps([held, sorted(beside)], sort_keys=True).encode()).hexdigest()[:12]


def the_number_says_what_it_holds(kind: str, now_at: int,
                                  written_down: WrittenDown) -> Assertion[str]:
    """That what `kind` holds, the word handed over, is what was written down for the
    number it is at."""
    def assertion(holds: str) -> bool:
        now = WrittenDown(now_at, holds)

        if now == written_down:
            return True

        if holds == written_down.holds:
            raise AssertionError(
                f"Expected [{kind}] to be at {written_down.shape}, it is at {now_at} and holds "
                f"what it did. Write {now} down for it."
            )

        if now_at == written_down.shape:
            raise AssertionError(
                f"Expected [{kind}] to hold what it did at {now_at}, it holds something else. An "
                f"older release would misread it: raise its number by one, then write down "
                f"what the next run says."
            )

        raise AssertionError(
            f"Expected {written_down} for [{kind}], got {now}. Its number was raised for what "
            f"changed: write the new one down."
        )

    return assertion


def _held_by(schema: Any, definitions: Mapping[str, Any], within: tuple[str, ...]) -> Any:
    """`schema` with each model it refers to in place of the reference, less what is
    not about what a value can hold, every list in one order."""
    if isinstance(schema, list):
        return sorted((_held_by(each, definitions, within) for each in schema),
                      key=lambda each: json.dumps(each, sort_keys=True))

    if not isinstance(schema, dict):
        return schema

    if _REFERENCE in schema:
        name = schema[_REFERENCE].rpartition("/")[2]

        # A model that holds itself: how far up it is found, since its name says nothing.
        if name in within:
            return {_REFERENCE: len(within) - within.index(name)}

        return _held_by(definitions[name], definitions, (*within, name))

    return {
        said: ({field: _held_by(each, definitions, within) for field, each in value.items()}
               if said == _PROPERTIES else _held_by(value, definitions, within))
        for said, value in schema.items() if said not in _NOT_WHAT_IS_HELD
    }

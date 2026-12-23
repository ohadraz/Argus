"""How a walk's saved state is read back, whichever release saved it.

LangGraph saves a model or an enum under the module it was in when it was
saved, and imports that module to rebuild it. Where the module is gone - the
type moved to another package in a later release - a model comes back as its
fields and an enum as nothing at all, which the state then refuses or, where it
may be `None`, holds as though the walk had never found it.

So the serializer rebuilds only the types the state holds today, each by the
module it is in today. Anything saved under another path comes back as the
plain value it was saved as - a model's fields, an enum's word - and the
state's own validation rebuilds it, as it checks every group it is built from.
A type that moves loses no walk in flight.

The list is worked out from `IncidentState` rather than written down: one
written down would be the list somebody adds a field to the state without
adding to, and the walk would still work - reading each type it lacks as a
plain value, with a warning a process says once - so nothing would say it was
short.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import is_dataclass
from enum import Enum
from inspect import isclass
from typing import Any, TypeAliasType, get_args, get_type_hints

from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from pydantic import BaseModel

from orchestrator.walk.state import IncidentState


def the_walks_serializer() -> JsonPlusSerializer:
    """What the walk's checkpointer writes a state with and reads one back
    with: the types the state holds rebuilt by the modules they are in now, and
    everything else handed back as saved for the state to rebuild."""
    return JsonPlusSerializer(allowed_msgpack_modules=the_types_a_walk_saves())


def the_types_a_walk_saves(state: type[BaseModel] = IncidentState) -> frozenset[tuple[str, str]]:
    """Every model and enum `state` holds, itself among them, however deep, as
    the module and the name LangGraph saves each under."""
    return frozenset((held.__module__, held.__name__) for held in _every_type_in(state)
                     if issubclass(held, (BaseModel, Enum)))


def _every_type_in(annotation: object) -> set[type]:
    """Every class `annotation` names, through its aliases, its arguments and
    the fields of each model and dataclass among them."""
    found: set[type] = set()
    unread: list[object] = [annotation]

    while unread:
        named = unread.pop()

        if isclass(named):
            if named in found:
                continue

            found.add(named)

        unread.extend(_what_it_is_made_of(named))

    return found


def _what_it_is_made_of(named: Any) -> Iterator[object]:
    """What one annotation names in turn: an alias's value, a generic's or a
    union's arguments, a model's fields, a dataclass's."""
    if isinstance(named, TypeAliasType):
        yield named.__value__

    yield from get_args(named)

    if isclass(named) and issubclass(named, BaseModel):
        yield from (field.annotation for field in named.model_fields.values())
    elif isclass(named) and is_dataclass(named):
        yield from get_type_hints(named).values()

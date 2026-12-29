"""Whether a tool call's arguments are of the shape its tool was offered with.

The shape and nothing past it: the keys a schema requires and the type of each
value, at every depth, which is what a reader trips over before it can read. How
many a list holds, which words an enum allows and what the values mean are the
agent's that reads them, and so is a key nobody declared.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any, Final

from agent_runtime.tool_definition import ToolDefinition

# JSON Schema's own words, as many of them as say a value's shape.
_TYPE_KEY: Final = "type"
_PROPERTIES_KEY: Final = "properties"
_REQUIRED_KEY: Final = "required"
_ITEMS_KEY: Final = "items"
_ANY_OF_KEY: Final = "anyOf"

_OBJECT_TYPE: Final = "object"
_ARRAY_TYPE: Final = "array"
_STRING_TYPE: Final = "string"
_BOOLEAN_TYPE: Final = "boolean"
_NULL_TYPE: Final = "null"
_INTEGER_TYPE: Final = "integer"
_NUMBER_TYPE: Final = "number"


def _is_a_number(value: object) -> bool:
    """Not a boolean, which Python counts as an integer and JSON does not."""
    return isinstance(value, int | float) and not isinstance(value, bool)


def _is_an_integer(value: object) -> bool:
    """3.0 among them, as JSON Schema has it."""
    return _is_a_number(value) and (isinstance(value, int)
                                    or isinstance(value, float) and value.is_integer())


# What each of JSON Schema's types is, once the JSON has been read.
_IS_OF: Final[Mapping[str, Callable[[object], bool]]] = {
    _OBJECT_TYPE: lambda value: isinstance(value, dict),
    _ARRAY_TYPE: lambda value: isinstance(value, list),
    _STRING_TYPE: lambda value: isinstance(value, str),
    _BOOLEAN_TYPE: lambda value: isinstance(value, bool),
    _NULL_TYPE: lambda value: value is None,
    _INTEGER_TYPE: _is_an_integer,
    _NUMBER_TYPE: _is_a_number
}

# Each type as it is said, in the order a value is named by: a number is said as
# one whether or not it is whole.
_SAID: Final[Mapping[str, str]] = {
    _OBJECT_TYPE: "an object",
    _ARRAY_TYPE: "an array",
    _STRING_TYPE: "a string",
    _BOOLEAN_TYPE: "a boolean",
    _NULL_TYPE: "null",
    _NUMBER_TYPE: "a number",
    _INTEGER_TYPE: "an integer"
}


def what_does_not_fit(arguments: Mapping[str, Any], tool: ToolDefinition) -> list[str]:
    """Each place in `arguments` that is not what `tool` asks for, in words:
    `explanations[0].summary is missing`. Empty where they fit.

    By its place and its type, and never by what the model wrote there: these
    words reach a log and a span, and what was written may be anything.
    """
    return _unfit_keys(arguments, tool.properties, tool.required, within="")


def _unfit_keys(given: Mapping[str, Any], properties: Mapping[str, Any],
                required: list[str], *, within: str) -> list[str]:
    missing = [f"{within}{key} is missing" for key in required if key not in given]

    return missing + [unfit for key, schema in properties.items() if key in given
                      for unfit in _unfit(given[key], schema, f"{within}{key}")]


def _unfit(value: Any, schema: Mapping[str, Any], place: str) -> list[str]:
    """What at `place`, and beneath it, is not what `schema` asks for.

    Where a schema offers several, a value fits by fitting one, and is read
    against the first of its own type where it fits none: an object short of a
    key is that, and not "no null".
    """
    types = _the_types_of(schema)
    if types and not any(_is_of(value, name) for name in types):
        return [f"{place} is {_what_is(value)}, not {' or '.join(map(_as_it_is_said, types))}"]

    offered = schema.get(_ANY_OF_KEY, [])
    unfits = [_unfit(value, one, place) for one in offered
              if any(_is_of(value, name) for name in _the_types_of(one)) or not _the_types_of(one)]
    if unfits and all(unfits):
        return unfits[0]

    if isinstance(value, dict):
        return _unfit_keys(value, schema.get(_PROPERTIES_KEY, {}),
                           schema.get(_REQUIRED_KEY, []), within=f"{place}.")

    if isinstance(value, list):
        return [unfit for position, item in enumerate(value)
                for unfit in _unfit(item, schema.get(_ITEMS_KEY, {}), f"{place}[{position}]")]

    return []


def _the_types_of(schema: Mapping[str, Any]) -> list[str]:
    """Every type a schema allows, whichever way it says them: one, a list of
    them, or those of each schema it offers. None where it does not say."""
    named = schema.get(_TYPE_KEY)
    if isinstance(named, str):
        return [named]
    if named is not None:
        return list(named)

    offered = [_the_types_of(one) for one in schema.get(_ANY_OF_KEY, [])]

    return [name for types in offered for name in types] if all(offered) else []


def _is_of(value: object, name: str) -> bool:
    return _IS_OF[name](value)


def _what_is(value: object) -> str:
    return next(said for name, said in _SAID.items() if _is_of(value, name))


def _as_it_is_said(name: str) -> str:
    return _SAID[name]

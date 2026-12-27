"""A vendor's published schema, closed so that a double's answer can fail it.

A vendor's schema for its own API is written for its clients, and is loose:
fields required nowhere, and every object taking any field it does not
declare. Held to it as written, a double that misspelt a field would pass. Held
here with every object closed instead: each field an answer carries has to be
one the vendor declares there, of the declared type, inside the declared
values, in the declared format. Fields the vendor declares and the answer
leaves out are not looked at, beyond those the schema requires.

OpenAPI 3 and Swagger 2 alike: both point at their parts with `$ref`, fold
parts together with `allOf`, and differ here only in where a response keeps its
schema, which is the caller's to read.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Final

import jsonschema

# OpenAPI's words for a field that is only informative, or only a request's.
NOT_A_RULE: Final = frozenset({"description", "example", "readOnly", "writeOnly", "deprecated",
                               "nullable", "externalDocs", "title", "discriminator", "xml"})

# A moment as RFC 3339 writes one: a full date, a `T`, a time to the second with
# any fraction after a full stop, and `Z` or an offset in hours and minutes.
AN_RFC_3339_MOMENT: Final = re.compile(
    r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(\.\d+)?(Z|[+-]\d\d:\d\d)"
)

# A field of one of the schema's named parts: the part's name, and the field's.
type Field = tuple[str | None, str]


@dataclass(frozen=True)
class PublishedSchema:
    """One vendor's published schema, and what its own words say beyond it.

    `null_where` names the fields whose description says they may be null where
    their type says nothing of it. `left_out_where` names the fields the schema
    requires and the vendor leaves out all the same, as a schema generated from
    code does where the code writes a field only when it is set. `declared_twice`
    names the fields the schema declares twice, in two ways no answer could meet
    at once, with the one the vendor answers with.
    `free_form_said_outright` is for a schema that says an
    object takes any field only by saying so, in `additionalProperties` - as one
    generated from protobuf does - so that an object declaring no field there
    takes none: it is a message with no fields.
    """

    document: Mapping[str, Any]
    null_where: frozenset[Field] = frozenset()
    left_out_where: frozenset[Field] = frozenset()
    declared_twice: Mapping[Field, Mapping[str, Any]] = field(default_factory=dict)
    free_form_said_outright: bool = False

    def resolved(self, node: Mapping[str, Any]) -> Mapping[str, Any]:
        """`node`, or what its reference points at."""
        while "$ref" in node:
            node = self._target_of(node["$ref"])

        return node

    def where_apart(self, published: Mapping[str, Any], answer: Any) -> list[str]:
        """Every place `answer` is not in the shape `published` describes,
        closed: by where in the answer, and what is wrong there."""
        validator = jsonschema.Draft7Validator(self._closed(published), format_checker=FORMATS)

        return [
            f"{'/'.join(map(str, error.absolute_path)) or 'the answer'}: {error.message}"
            for error in sorted(validator.iter_errors(answer),
                                key=lambda error: list(map(str, error.absolute_path)))
        ]

    def _target_of(self, reference: str) -> Mapping[str, Any]:
        target: Any = self.document

        for part in reference.removeprefix("#/").split("/"):
            step = part.replace("~1", "/").replace("~0", "~")
            target = target[int(step)] if isinstance(target, list) else target[step]

        found: Mapping[str, Any] = target

        return found

    def _closed(self, node: Any, *, named: str | None = None,
                through: tuple[str, ...] = ()) -> Any:
        """`node` as a JSON Schema every object of which takes only the fields it
        declares: references followed, `allOf` folded into one object, OpenAPI's
        `nullable` said as a type, and what is only informative dropped.

        `named` is the part a field belongs to, for `null_where`; `through` the
        references followed to get here, so that one naming itself ends rather
        than recurring."""
        if not isinstance(node, Mapping):
            return node

        if "$ref" in node:
            reference = node["$ref"]

            if reference in through:
                return {}

            return self._closed(self._target_of(reference), named=reference.rsplit("/", 1)[-1],
                                through=(*through, reference))

        if "allOf" in node:
            node = self._folded(node, named=named, through=through)

        closed: dict[str, Any] = {}

        for word, said in node.items():
            if word == "properties":
                closed[word] = {
                    name: _maybe_null(self._closed(schema, through=through),
                                      null=(named, name) in self.null_where)
                    for name, schema in said.items()
                }
            elif word in ("items", "additionalProperties", "not") and isinstance(said, Mapping):
                closed[word] = self._closed(said, through=through)
            elif word == "required":
                closed[word] = self._still_required(said, of=named)
            elif word in ("oneOf", "anyOf"):
                closed[word] = [self._closed(branch, through=through) for branch in said]
            elif word not in NOT_A_RULE:
                closed[word] = said

        if node.get("nullable"):
            closed = _maybe_null(closed, null=True)

        declares_fields = "properties" in closed or (self.free_form_said_outright
                                                     and closed.get("type") == "object")

        if declares_fields and "additionalProperties" not in closed:
            closed["additionalProperties"] = False

        return closed

    def _folded(self, node: Mapping[str, Any], *, named: str | None,
                through: tuple[str, ...]) -> dict[str, Any]:
        """An `allOf` as the one object it describes: every part's fields and
        requirements together with the node's own, and nullable where any part
        is. A field the node declares itself is as the node declares it, after
        whatever its parts say of it; one declared twice is as `declared_twice`
        says."""
        folded: dict[str, Any] = {key: said for key, said in node.items() if key != "allOf"}
        properties: dict[str, Any] = {}
        required: list[str] = list(node.get("required", []))

        for part in node["allOf"]:
            reference = part.get("$ref") if isinstance(part, Mapping) else None
            whole = self._resolved_folded(part, through=through)
            part_s_name = reference.rsplit("/", 1)[-1] if reference else named

            for name, schema in whole.get("properties", {}).items():
                properties[name] = self._as_declared(part_s_name, name, schema, also_of=named)

            required += self._still_required(whole.get("required", []), of=part_s_name)

            if whole.get("nullable"):
                folded["nullable"] = True

            for word, said in whole.items():
                if word not in ("properties", "required", "nullable", "type"):
                    folded.setdefault(word, said)

        for name, schema in node.get("properties", {}).items():
            properties[name] = self._as_declared(named, name, schema)

        return {**folded, "type": "object", "properties": properties,
                "required": sorted(set(required))}

    def _still_required(self, required: Sequence[str], *, of: str | None) -> list[str]:
        """The fields `of` requires, but for those the vendor leaves out."""
        return [name for name in required if (of, name) not in self.left_out_where]

    def _as_declared(self, part: str | None, name: str, schema: Mapping[str, Any], *,
                     also_of: str | None = None) -> Mapping[str, Any]:
        """A field of `part` - or of `also_of`, which it is folded into - as the
        vendor answers it: as `declared_twice` says where it names the field,
        and nullable where `null_where` does."""
        if (part, name) in self.declared_twice:
            return self.declared_twice[(part, name)]

        null = (part, name) in self.null_where or (also_of, name) in self.null_where

        return {**schema, **({"nullable": True} if null else {})}

    def _resolved_folded(self, part: Any, *, through: tuple[str, ...]) -> Mapping[str, Any]:
        """One part of an `allOf`, its references followed and its own `allOf`
        folded, still in the vendor's words."""
        if not isinstance(part, Mapping):
            return {}

        if "$ref" in part:
            if part["$ref"] in through:
                return {}

            return self._resolved_folded(self._target_of(part["$ref"]),
                                         through=(*through, part["$ref"]))

        if "allOf" in part:
            return self._folded(part, named=None, through=through)

        return part


def _maybe_null(schema: Any, *, null: bool) -> Any:
    if not null or not isinstance(schema, Mapping):
        return schema

    kind = schema.get("type")
    widened = dict(schema)

    if isinstance(kind, str):
        widened["type"] = [kind, "null"]
    elif isinstance(kind, list) and "null" not in kind:
        widened["type"] = [*kind, "null"]

    if "enum" in widened and None not in widened["enum"]:
        widened["enum"] = [*widened["enum"], None]

    return widened


FORMATS: Final = jsonschema.FormatChecker()


@FORMATS.checks("date-time", raises=ValueError)
def a_moment(text: object) -> bool:
    """A moment as RFC 3339 writes one, and a moment that was: written in that
    form, and a real date and time. `jsonschema` checks this format only where a
    third package is installed, and passes it silently where it is not."""
    if not isinstance(text, str):
        return True

    if not AN_RFC_3339_MOMENT.fullmatch(text):
        return False

    datetime.fromisoformat(text.replace("Z", "+00:00"))

    return True

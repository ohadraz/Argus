"""A tool call's arguments, held to the schema the tool was offered with: a text
that holds JSON of the type asked for is read as it, and what does not fit is
said by its place and never by what the model wrote there."""

from __future__ import annotations

import json
from typing import Any

import pytest
from agent_runtime import ToolDefinition
from agent_runtime.fitting import as_asked_for, what_does_not_fit
from argus_testkit import Assertion, Scenario, all_of, the_answer_was

# A schema of the kind Argus's tools have: a list of objects, one of them
# holding an object that may be null.
AN_EXPLANATION = {
    "type": "object",
    "properties": {
        "summary": {"type": "string"},
        "subject": {"type": ["string", "null"]},
        "seen": {"anyOf": [
            {"type": "object", "properties": {"at": {"type": "string"}}, "required": ["at"]},
            {"type": "null"}
        ]}
    },
    "required": ["summary"]
}

# Past what Python's reader of JSON goes to: how deep it recurses, and how many
# digits it takes for one integer.
DEEPER_THAN_PYTHON_READS = 200_000
MORE_DIGITS_THAN_PYTHON_READS = 5_000


@pytest.mark.unit
@pytest.mark.parametrize("arguments", [
    {"explanations": [{"summary": "some words", "subject": "some-flag", "seen": {"at": "noon"}}]},
    {"explanations": [{"summary": "some words", "subject": None, "seen": None}]},
    {"explanations": [{"summary": "some words"}]},
    {"explanations": []},
    {"explanations": [{"summary": "some words", "a_key_nobody_declared": 5}]}
], ids=["every-key", "nulls-where-allowed", "optional-keys-left-out", "an-empty-list",
        "an-undeclared-key"])
def test_arguments_of_the_schemas_shape_fit(arguments: dict[str, Any]) -> None:
    # How many a list holds and what an enum allows are each agent's to read,
    # and so is a key nobody declared: none of them is what a caller trips over.
    Scenario() \
        .given(
            a_tool := _a_tool(explanations={"type": "array", "items": AN_EXPLANATION})
        ) \
        .when(
            lambda: what_does_not_fit(arguments, a_tool)
        ) \
        .then(
            the_answer_was([]))


@pytest.mark.unit
@pytest.mark.parametrize(("arguments", "said"), [
    ({}, ["explanations is missing"]),
    ({"explanations": "some words"}, ["explanations is a string, not an array"]),
    ({"explanations": {}}, ["explanations is an object, not an array"]),
    ({"explanations": ["some words"]}, ["explanations[0] is a string, not an object"]),
    ({"explanations": [{"summary": "some words"}, {}]}, ["explanations[1].summary is missing"]),
    ({"explanations": [{"summary": None}]}, ["explanations[0].summary is null, not a string"]),
    ({"explanations": [{"summary": "some words", "subject": 5}]},
     ["explanations[0].subject is a number, not a string or null"]),
    ({"explanations": [{"summary": "some words", "seen": {}}]},
     ["explanations[0].seen.at is missing"]),
    ({"explanations": [{"summary": "some words", "seen": "noon"}]},
     ["explanations[0].seen is a string, not an object or null"]),
    ({"explanations": [{}, {"summary": 5}]},
     ["explanations[0].summary is missing", "explanations[1].summary is a number, not a string"])
], ids=["missing", "words-for-a-list", "an-object-for-a-list", "words-for-an-object",
        "missing-inside-a-list", "null-for-words", "neither-of-two-types",
        "missing-inside-either-of-two", "neither-of-two-shapes", "every-one-of-several"])
def test_what_does_not_fit_is_said_by_its_place(arguments: dict[str, Any],
                                                said: list[str]) -> None:
    # Never by what was written there, which is the model's and may be anything.
    Scenario() \
        .given(
            a_tool := _a_tool(explanations={"type": "array", "items": AN_EXPLANATION})
        ) \
        .when(
            lambda: what_does_not_fit(arguments, a_tool)
        ) \
        .then(
            the_answer_was(said))


@pytest.mark.unit
@pytest.mark.parametrize(("wanted", "given", "said"), [
    ("integer", 3, []),
    ("integer", 3.0, []),
    ("integer", 3.5, ["asked is a number, not an integer"]),
    ("integer", True, ["asked is a boolean, not an integer"]),
    ("number", 3, []),
    ("number", 3.5, []),
    ("number", True, ["asked is a boolean, not a number"]),
    ("boolean", False, []),
    ("boolean", 0, ["asked is a number, not a boolean"])
])
def test_a_number_and_a_boolean_are_told_apart(wanted: str, given: Any,
                                               said: list[str]) -> None:
    # Python counts True as 1, and JSON Schema counts 3.0 as an integer.
    Scenario() \
        .given(
            a_tool := _a_tool(asked={"type": wanted})
        ) \
        .when(
            lambda: what_does_not_fit({"asked": given}, a_tool)
        ) \
        .then(
            the_answer_was(said))


@pytest.mark.unit
@pytest.mark.parametrize(("wanted", "given", "held"), [
    ({"type": "array", "items": AN_EXPLANATION}, json.dumps([{"summary": "some words"}]),
     [{"summary": "some words"}]),
    ({"type": "array", "items": AN_EXPLANATION}, [json.dumps({"summary": "some words"})],
     [{"summary": "some words"}]),
    (AN_EXPLANATION, json.dumps({"summary": "some words"}), {"summary": "some words"}),
    ({"type": "boolean"}, "true", True),
    ({"type": "integer"}, "3", 3),
    ({"type": "number"}, "0.5", 0.5),
    ({"type": "array", "items": {"type": "array", "items": {"type": "integer"}}},
     json.dumps(["[1, 2]"]), [[1, 2]]),
    (AN_EXPLANATION, {"summary": "some words", "seen": json.dumps({"at": "noon"})},
     {"summary": "some words", "seen": {"at": "noon"}}),
    (AN_EXPLANATION, {"summary": "some words", "seen": "null"},
     {"summary": "some words", "seen": None})
], ids=["a-list", "an-entry-of-a-list", "an-object", "a-boolean", "an-integer", "a-number",
        "a-text-inside-a-text", "one-of-two-shapes", "the-null-of-two-shapes"])
def test_a_text_holding_what_was_asked_for_is_read_as_it(wanted: dict[str, Any], given: Any,
                                                         held: Any) -> None:
    # The model wrote the value and wrapped it in quote marks: nothing is lost
    # and nothing is guessed at.
    Scenario() \
        .given(
            a_tool := _a_tool(asked=wanted)
        ) \
        .when(
            lambda: as_asked_for({"asked": given}, a_tool)
        ) \
        .then(all_of(
            the_answer_was({"asked": held}),
            _nothing_is_left_unfit(a_tool)
        ))


@pytest.mark.unit
@pytest.mark.parametrize(("wanted", "given"), [
    ("array", "src/io_shop/pricing.py"),
    ("array", json.dumps({"summary": "some words"})),
    ("array", json.dumps(["some words"])[:-1]),
    ("array", "[" * DEEPER_THAN_PYTHON_READS),
    ("boolean", "yes"),
    ("integer", "3.5"),
    ("integer", "9" * MORE_DIGITS_THAN_PYTHON_READS),
    ("number", "NaN"),
    ("number", "-Infinity")
], ids=["a-path", "json-of-another-type", "cut-short", "too-deep", "a-word-for-a-boolean",
        "a-fraction-for-an-integer", "too-many-digits", "not-a-number", "an-infinity"])
def test_a_text_holding_anything_else_is_left_as_it_came(wanted: str, given: str) -> None:
    # Named afterwards as the text it is, and never taken for a value nobody
    # wrote. NaN and the infinities are Python's to read and not JSON's.
    Scenario() \
        .given(
            a_tool := _a_tool(asked={"type": wanted})
        ) \
        .when(
            lambda: as_asked_for({"asked": given}, a_tool)
        ) \
        .then(
            the_answer_was({"asked": given}))


@pytest.mark.unit
@pytest.mark.parametrize("wanted", [
    {"type": "string"},
    {"type": ["string", "null"]},
    {"anyOf": [{"type": "array"}, {"type": "string"}]},
    {}
], ids=["a-string", "a-string-or-null", "either-of-two-shapes", "nothing-said"])
def test_a_text_where_a_string_was_asked_for_is_never_read(wanted: dict[str, Any]) -> None:
    # A file whose whole content is JSON is a file, and not a list. Nor is a
    # text read where a schema does not say what it asks for.
    some_text_that_is_json = "[1, 2]"

    Scenario() \
        .given(
            a_tool := _a_tool(asked=wanted)
        ) \
        .when(
            lambda: as_asked_for({"asked": some_text_that_is_json}, a_tool)
        ) \
        .then(
            the_answer_was({"asked": some_text_that_is_json}))


@pytest.mark.unit
def test_a_key_nobody_declared_is_left_as_it_came() -> None:
    some_arguments = {"asked": 3, "a_key_nobody_declared": "[1, 2]"}

    Scenario() \
        .given(
            a_tool := _a_tool(asked={"type": "integer"})
        ) \
        .when(
            lambda: as_asked_for(some_arguments, a_tool)
        ) \
        .then(
            the_answer_was(some_arguments))


def _nothing_is_left_unfit(tool: ToolDefinition) -> Assertion[dict[str, Any]]:
    def assertion(arguments: dict[str, Any]) -> bool:
        unfit = what_does_not_fit(arguments, tool)
        if unfit:
            raise AssertionError(f"Expected nothing left unfit, got {unfit}")

        return True

    return assertion


def _a_tool(**properties: dict[str, Any]) -> ToolDefinition:
    """A tool requiring every argument it takes."""
    return ToolDefinition(name="some_tool", description="Does something.",
                          properties=properties, required=list(properties))

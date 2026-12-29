"""What in a tool call's arguments does not fit the schema the tool was offered
with, said by its place and never by what the model wrote there."""

from __future__ import annotations

from typing import Any

import pytest
from agent_runtime import ToolDefinition
from agent_runtime.fitting import what_does_not_fit
from argus_testkit import Scenario, the_answer_was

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


def _a_tool(**properties: dict[str, Any]) -> ToolDefinition:
    """A tool requiring every argument it takes."""
    return ToolDefinition(name="some_tool", description="Does something.",
                          properties=properties, required=list(properties))

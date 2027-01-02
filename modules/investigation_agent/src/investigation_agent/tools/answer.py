"""The only exit that produces anything: the model's ranked answer.

Not a retrieval, and never dispatched - the loop ends when this is called and
builds its `Findings` from the call's own arguments. Its schema is what keeps
the seam impossible to satisfy without producing a verdict: a model that stops
calling tools and writes prose instead has not answered, and nothing here
invites it to think it has.

The shape is flat and ranked, and deliberately not a `Hypothesis`: an id, an
incident, a rank among siblings
and a life after the Investigator are none of the model's to invent, and a
schema offering those fields would be inviting it to.
"""

from __future__ import annotations

from typing import Any, Final

from agent_runtime import ToolDefinition
from agent_runtime.json_schema import (
    ADDITIONAL_PROPERTIES_KEY,
    ANY_OF_KEY,
    ARRAY_TYPE,
    DESCRIPTION_KEY,
    ENUM_KEY,
    ITEMS_KEY,
    NULL_TYPE,
    NUMBER_TYPE,
    OBJECT_TYPE,
    PROPERTIES_KEY,
    REQUIRED_KEY,
    STRING_TYPE,
    TYPE_KEY,
)
from investigation_contract import FailureMode

ANSWER_TOOL: Final = "final_answer"

HYPOTHESES_ARG: Final = "hypotheses"

# The taxonomy, rendered once at import rather than per call. An enum reaches a
# schema as a list of names, and a name is all the model gets to tell two modes
# apart by - so what each one means travels with it, in the words
# `investigation_contract` keeps them in.
_WHAT_THE_CAUSES_MEAN: Final = "The causes, and what each one means: " + "; ".join(
    f"{cause.value} - {cause.meaning()}" for cause in FailureMode
) + "."


def answer_tool() -> ToolDefinition:
    """The offer: say what caused it, best explanation first, and stop."""
    return ToolDefinition(
        name=ANSWER_TOOL,
        description=(
            "Give your answer and end the investigation. Every explanation the "
            "evidence supports, best first - something will try the first and fall "
            "through to the rest when it does not help. Naming no cause is a real "
            "answer: say so in one explanation carrying no cause and no confidence, "
            "and say what you would have needed to see."
        ),
        properties={
            HYPOTHESES_ARG: {
                TYPE_KEY: ARRAY_TYPE,
                DESCRIPTION_KEY: (
                    "The competing accounts of this same evidence, most likely "
                    "first. Never empty."
                ),
                ITEMS_KEY: _one_explanation()
            }
        },
        required=[HYPOTHESES_ARG],
        prose=frozenset({HYPOTHESES_ARG})
    )


def _one_thing_it_rests_on() -> dict[str, Any]:
    """One cited fact, and the moment it happened at.

    The instant is asked for rather than read back out of the claim. The model
    is quoting a line it retrieved, so it has the timestamp in front of it;
    anything downstream that wanted the minute would otherwise have to
    pattern-match the sentence, and a match landing on the wrong minute points
    a reader confidently at evidence nobody cited.

    Null is a real answer: an absence of changes across a window happened at no
    instant, and a plausible time invented for it would be worse than none.
    """
    return {
        TYPE_KEY: OBJECT_TYPE,
        PROPERTIES_KEY: {
            "claim": {
                TYPE_KEY: STRING_TYPE,
                DESCRIPTION_KEY: (
                    "The line, bucket or absence this rests on, quoted rather "
                    "than paraphrased."
                )
            },
            "at": {
                ANY_OF_KEY: [
                    {TYPE_KEY: STRING_TYPE},
                    {TYPE_KEY: NULL_TYPE}
                ],
                DESCRIPTION_KEY: (
                    "When it happened, copied from the evidence in the wire "
                    "format the tools speak - 2026-08-30T12:30:00Z. Null when "
                    "the claim names no moment, such as nothing having changed "
                    "in a window."
                )
            }
        },
        REQUIRED_KEY: ["claim", "at"],
        ADDITIONAL_PROPERTIES_KEY: False
    }


def _a_state(description: str) -> dict[str, Any]:
    """One end of a transition, said in whatever vocabulary the evidence used.

    A string rather than an enum of `on` and `off`, for the reason `subject` is
    a string: the two ends of a bad deployment are versions, and a schema that
    only admitted a flag's positions would force every other kind of change to
    answer null. What the words mean is already fixed by `failure_mode`.

    Asked for rather than read back out of the summary. A page recovering the
    transition from the sentence has to decide which of the `on`s and `off`s in
    it were the states, and a sentence that merely uses the word reads as a
    change it never described.
    """
    return {
        ANY_OF_KEY: [
            {TYPE_KEY: STRING_TYPE},
            {TYPE_KEY: NULL_TYPE}
        ],
        DESCRIPTION_KEY: description
    }


def _one_explanation() -> dict[str, Any]:
    """One account of the incident, as the model fills it in.

    Every field is required, including the nullable ones. "I have no
    confidence" is a statement the model should have to make rather than
    something it can arrive at by omitting a field.
    """
    return {
        TYPE_KEY: OBJECT_TYPE,
        PROPERTIES_KEY: {
            "summary": {
                TYPE_KEY: STRING_TYPE,
                DESCRIPTION_KEY: (
                    "One or two sentences: what happened and, if known, why. Never "
                    "what to do about it - no fix, revert, rollback or next step - "
                    "and not as the way an alternative differs: tell an alternative "
                    "apart by what happened. The action is chosen from the failure "
                    "mode, and the fix by an agent that reads the code. A moment it "
                    "names is written in full, date and time, as the evidence's `at` "
                    "gives it - 2026-08-30T12:30:00Z - never a time of day alone."
                )
            },
            "failure_mode": {
                # `anyOf` rather than a union type carrying the enum, which the
                # API rejects: it checks each enum value against the declared
                # type and will not accept a list there. The nullable half is
                # its own branch.
                ANY_OF_KEY: [
                    {TYPE_KEY: STRING_TYPE, ENUM_KEY: [cause.value for cause in FailureMode]},
                    {TYPE_KEY: NULL_TYPE}
                ],
                DESCRIPTION_KEY: (
                    "The cause, if the evidence identifies one. Null when it "
                    "does not, which is a valid answer and not a failure. "
                    + _WHAT_THE_CAUSES_MEAN
                )
            },
            "confidence": {
                # Two branches for the same reason as above, and no `minimum`
                # or `maximum`: a strict tool schema rejects bounds on a
                # number. So the range is asked for in the description rather
                # than declared, and it is the model's to respect.
                ANY_OF_KEY: [
                    {TYPE_KEY: NUMBER_TYPE},
                    {TYPE_KEY: NULL_TYPE}
                ],
                DESCRIPTION_KEY: (
                    "Your probability that this cause is the real one, given this "
                    "evidence, between 0 and 1. Null exactly when failure_mode is null."
                )
            },
            "supporting_evidence": {
                TYPE_KEY: ARRAY_TYPE,
                ITEMS_KEY: _one_thing_it_rests_on(),
                DESCRIPTION_KEY: (
                    "The exact lines or buckets this rests on, quoted rather than "
                    "paraphrased. Empty when no cause was determined."
                )
            },
            "subject": {
                TYPE_KEY: [STRING_TYPE, NULL_TYPE],
                DESCRIPTION_KEY: (
                    "The specific thing the cause names, as one name with no spaces: "
                    "a feature flag, a revision or a service copied verbatim from the "
                    "evidence, a file by its path in the repository, or a key nested "
                    "in a configuration file by its full dotted path, `section.key`. "
                    "An explanation that reads a change another explanation blames "
                    "another way gives that change the same subject, from_state and "
                    "to_state as the other, word for word. Null only when the cause "
                    "names nothing specific at all, and null when you named no cause."
                )
            },
            "from_state": _a_state(
                "The state the subject was in before the change, copied from the "
                "evidence - for a feature flag, `off` or `on`. Null when the cause "
                "is not a change from one state to another, and null when there is "
                "no subject."
            ),
            "to_state": _a_state(
                "The state the subject was in after the change, in the same "
                "vocabulary as from_state. Null exactly when from_state is null: "
                "half a transition describes a position rather than a move."
            ),
            "faulting_service": {
                TYPE_KEY: [STRING_TYPE, NULL_TYPE],
                DESCRIPTION_KEY: (
                    "The name of the service the fault is in, when that is not "
                    "the service the alert is about - copied verbatim from the "
                    "service register, not from a log line or a host name. "
                    "Required whenever the cause is "
                    f"{FailureMode.INTERNAL_DEPENDENCY_FAILURE.value}: something "
                    "will act on this service, and an answer of that cause "
                    "naming none is one nothing can act on. Null for every other "
                    "cause, where the service at fault is the one that alerted."
                )
            }
        },
        REQUIRED_KEY: [
            "summary",
            "failure_mode",
            "confidence",
            "supporting_evidence",
            "subject",
            "from_state",
            "to_state",
            "faulting_service"
        ],
        ADDITIONAL_PROPERTIES_KEY: False
    }

"""The model this suite's judge is: one answering from a list."""

from __future__ import annotations

from typing import Any

from agent_runtime import LLMClient, ToolCall, ToolDefinition, Transcript, Turn
from argus_testkit import Kept

DONT_CARE_CALL_ID = "call_1"
DONT_CARE_TOKENS = 0


def a_model_answering_in_turn(*answers: dict[str, Any],
                              recording_into: Kept[Transcript] | None = None) -> LLMClient:
    """Answers each call from the list in turn, by the tool it is offered,
    keeping what it was asked.

    A model that ran out of answers has been called more times than the test
    allows for, which is itself a failure - so it says so rather than repeating
    its last one, where an extra call would look like a pass.
    """
    class InTurn:
        def __init__(self) -> None:
            self._remaining = list(answers)

        def converse(self,
                     transcript: Transcript,
                     tools: list[ToolDefinition],
                     max_tokens: int | None = None, *,
                     within: float | None = None) -> Turn:
            if not tools:
                raise AssertionError("Expected a tool to answer by, and none was offered.")

            if recording_into is not None:
                recording_into.take(transcript)

            if not self._remaining:
                raise AssertionError(
                    "The model was called more times than the test expected.")

            return a_submission_of(self._remaining.pop(0), tools[0].name)

    return InTurn()


def a_submission_of(arguments: dict[str, Any], tool_name: str) -> Turn:
    return Turn(
        text="",
        tool_calls=[ToolCall(id=DONT_CARE_CALL_ID, name=tool_name, arguments=arguments)],
        input_tokens=DONT_CARE_TOKENS,
        output_tokens=DONT_CARE_TOKENS
    )

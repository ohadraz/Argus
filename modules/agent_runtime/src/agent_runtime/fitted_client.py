"""An `LLMClient` that takes an answer for one only where its tool calls are of
the shape their tools were offered with, or can be read as it.

A decorator, as the recorder and the trace are, so that the promise is the port's
and not one vendor's strictness: an agent reads the keys its tool requires
without looking for them, whoever answered. Around the recorder, so that the
receipt of an answer read or refused here holds what the model wrote - the one
answer worth reading would otherwise be the one nobody kept - and inside
`RetriedLLMClient`, which sends a refused one back.
"""

from __future__ import annotations

import logging
from typing import Any

from agent_runtime.client import AnswerMalformed, LLMClient, Misfit
from agent_runtime.fitting import as_asked_for, what_does_not_fit
from agent_runtime.tool_definition import ToolDefinition
from agent_runtime.transcript import Transcript
from agent_runtime.turn import ToolCall, Turn

logger = logging.getLogger(__name__)


class FittedLLMClient:
    """Wraps an `LLMClient`, handing on each answer `fitted` to the tools it was
    asked with, and raising `AnswerMalformed` where one does not fit."""

    def __init__(self, client: LLMClient) -> None:
        self._client = client

    def converse(self,
                 transcript: Transcript,
                 tools: list[ToolDefinition],
                 *,
                 within: float | None = None) -> Turn:
        """Takes one turn through the wrapped client, and hands it on `fitted`."""
        return fitted(self._client.converse(transcript, tools, within=within), tools)


def fitted(turn: Turn, tools: list[ToolDefinition]) -> Turn:
    """`turn` as an agent is handed it: each call read as its tool asks for it
    (`as_asked_for`), with what the model wrote kept beside a call that was read.
    The same turn, where none needed reading.

    Raises `AnswerMalformed` where a call still does not fit: the whole turn,
    since a turn is answered together or not at all. What does not fit is said by
    its place, and what the turn was billed goes with it, and the turn itself. A
    call naming a tool nobody offered is handed on, since there is no schema to
    hold it to and each agent answers one in words of its own.
    """
    offered = {tool.name: tool for tool in tools}
    calls = [_as_read(call, offered[call.name]) if call.name in offered else call
             for call in turn.tool_calls]
    places = [f"{call.name}: {place}" for call in calls if call.name in offered
              for place in what_does_not_fit(call.arguments, offered[call.name])]

    if places:
        raise AnswerMalformed(
            f"the model's answer does not fit its tool's schema: {'; '.join(places)}",
            turn.model_copy(update={"text": "", "reasoning": "", "tool_calls": [],
                                    "verbatim": None}),
            Misfit(written=turn, places=places))

    if calls == turn.tool_calls:
        return turn

    for call in calls:
        if call.as_written is not None:
            _say_what_was_read(call, call.as_written)

    return turn.model_copy(update={"tool_calls": calls})


def _as_read(call: ToolCall, tool: ToolDefinition) -> ToolCall:
    """`call` with its arguments read as `tool` asks for them, or `call` itself
    where they came that way."""
    read = as_asked_for(call.arguments, tool)
    if read == call.arguments:
        return call

    return call.model_copy(update={"arguments": read, "as_written": call.arguments})


def _say_what_was_read(call: ToolCall, as_written: dict[str, Any]) -> None:
    """By the names of the arguments and never their values, which may be
    anything: a schema a model often answers in text shows here first."""
    logger.warning("tool arguments that came as text were read",
                   extra={"tool": call.name,
                          "arguments": [name for name, value in call.arguments.items()
                                        if value != as_written[name]]})

"""An `LLMClient` that takes an answer for one only where its tool calls are of
the shape their tools were offered with.

A decorator, as the recorder and the trace are, so that the promise is the port's
and not one vendor's strictness: an agent reads the keys its tool requires
without looking for them, whoever answered. Around the recorder, so that the
receipt of an answer refused here holds what the model wrote - the one answer
worth reading would otherwise be the one nobody kept - and inside
`RetriedLLMClient`, which asks for it once more.
"""

from __future__ import annotations

from agent_runtime.client import AnswerMalformed, LLMClient
from agent_runtime.fitting import what_does_not_fit
from agent_runtime.tool_definition import ToolDefinition
from agent_runtime.transcript import Transcript
from agent_runtime.turn import Turn


class FittedLLMClient:
    """Wraps an `LLMClient`, raising `AnswerMalformed` where a call in its
    answer does not fit the tool it names.

    The whole turn, where one of its calls does not: a turn is answered
    together or not at all. A call naming a tool nobody offered is handed on,
    since there is no schema to hold it to and each agent answers one in words
    of its own.
    """

    def __init__(self, client: LLMClient) -> None:
        self._client = client

    def converse(self,
                 transcript: Transcript,
                 tools: list[ToolDefinition],
                 *,
                 within: float | None = None) -> Turn:
        """Takes one turn through the wrapped client, as it came.

        What does not fit is said by its place, and what the turn was billed goes
        with it.
        """
        turn = self._client.converse(transcript, tools, within=within)
        offered = {tool.name: tool for tool in tools}
        unfit = [f"{call.name}: {place}" for call in turn.tool_calls if call.name in offered
                 for place in what_does_not_fit(call.arguments, offered[call.name])]

        if unfit:
            raise AnswerMalformed(
                f"the model's answer does not fit its tool's schema: {'; '.join(unfit)}",
                turn.model_copy(update={"text": "", "reasoning": "", "tool_calls": [],
                                        "verbatim": None}))

        return turn

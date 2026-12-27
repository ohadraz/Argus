"""What a model said, and a client that says it, for the suites of the clients
that carry it."""

from __future__ import annotations

from agent_runtime import ToolDefinition, Transcript, Turn


def a_turn_that_said(said: str) -> Turn:
    """A turn carrying words and nothing else - no tool calls, no real counts.

    The token counts are present but arbitrary: a `Turn` cannot be built
    without them, and no test using this builder is about what anything cost.
    A test that *is* about the counts states them itself.
    """
    dont_care_tokens = 1

    return Turn(
        text=said,
        tool_calls=[],
        input_tokens=dont_care_tokens,
        output_tokens=dont_care_tokens
    )


class AClientThatAnswers:
    """An `LLMClient` returning a prepared turn, remembering what it was asked.

    Hand-written rather than autospecced: `LLMClient` is a Protocol, and
    `create_autospec` does not strip `self` from a Protocol's signature, which
    makes every argument assertion fail while printing identically.
    """

    def __init__(self, turn: Turn) -> None:
        self._turn = turn
        self.asked_about: Transcript | None = None
        self.offered: list[ToolDefinition] | None = None
        self.given: float | None = None

    def converse(self,
                 transcript: Transcript,
                 tools: list[ToolDefinition],
                 max_tokens: int | None = None, *,
                 within: float | None = None) -> Turn:
        self.asked_about = transcript
        self.offered = tools
        self.given = within

        return self._turn


def a_client_that_answers(turn: Turn) -> AClientThatAnswers:
    return AClientThatAnswers(turn)

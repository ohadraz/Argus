"""The model provider's port, answered from memory.

Built from a `ModelState`. Each question takes the next answer, whichever of
the provider's clients asks it: a provider is one account, and the clients it
hands out for different policies share it. Everything it says is what the port
promises and the port's suite pins over both adapters - a turn as the model
gave it, its reasoning apart from its words, a refusal, a truncation and a
pause each raised as the port names it with what it was billed, a rejection in
the provider's words, every question of a provider nothing reaches
unavailable, and a question given no time, or less than its answer takes, out
of time.

What it cannot answer is the case's mistake rather than the port's, and is an
`AssertionError` saying which: a question its seed holds no answer for, two
calls handed to a client allowed one a turn, and a turn longer than the room it
was given.
"""

from __future__ import annotations

from collections import deque

from agent_runtime import (
    AnswerTruncated,
    LLMClient,
    ModelPolicy,
    ModelRefused,
    ModelUnavailable,
    OutOfTime,
    RequestRejected,
    ToolDefinition,
    Transcript,
    Turn,
    TurnPaused,
)

from model_provider_double.state import (
    Answer,
    Asked,
    ModelState,
    Pausing,
    Refusing,
    Rejecting,
    Slow,
    Truncating,
)


class InMemoryModel:
    """A model provider held in memory: `ModelProvider`.

    `unreachable` builds a provider nothing reaches: every question is
    `ModelUnavailable`, and no answer is taken.

    A question given no time at all (`within <= 0`) is `OutOfTime` whatever
    the seed holds: nothing is asked, so no answer is taken and the question
    is not kept - as the Anthropic adapter asks nothing then.

    `asked` is every question put to it, in order, for a suite to read back.

    Refuses, as it is built, a seed no model could answer with: two calls in
    one turn under one id, a call's id given again in a later turn, a failed
    attempt billed for words or calls, a token count below zero, and a slow
    answer that takes no time.
    """

    def __init__(self, state: ModelState, *, unreachable: bool = False) -> None:
        call_ids: list[str] = []

        for seeded in state.answers:
            if isinstance(seeded, Slow) and seeded.seconds <= 0:
                raise ValueError(f"an answer that takes no time is not slow: {seeded!r}")

            answer = seeded.answer if isinstance(seeded, Slow) else seeded

            match answer:
                case Turn():
                    _refuse_a_count_below_zero(answer)
                    call_ids.extend(call.id for call in answer.tool_calls)
                case Refusing(billed=billed) | Truncating(billed=billed) | Pausing(billed=billed):
                    _refuse_what_no_attempt_is_billed(billed)
                case Rejecting():
                    pass

        if len(set(call_ids)) != len(call_ids):
            raise ValueError(f"a call's id is given twice among {call_ids}")

        self._name = state.name
        self._answers: deque[Answer] = deque(state.answers)
        self._unreachable = unreachable
        self.asked: list[Asked] = []

    @property
    def name(self) -> str:
        return self._name

    def client(self, policy: ModelPolicy, /) -> LLMClient:
        return _Client(self, policy)

    def _answer(self,
                policy: ModelPolicy,
                transcript: Transcript,
                tools: list[ToolDefinition],
                max_tokens: int | None,
                within: float | None) -> Turn:
        """The next answer, given or raised - the one place a question is
        answered, whichever client asked it.

        The question is kept as it was asked: a loop goes on appending to the
        list it asked with, and a question kept by reference would come to hold
        the whole conversation after it."""
        if within is not None and within <= 0:
            raise OutOfTime("the agent had no time left to ask the model")

        room = max_tokens if max_tokens is not None else policy.max_output_tokens
        self.asked.append(Asked(policy=policy, transcript=tuple(transcript), tools=tuple(tools),
                                room=room))

        if self._unreachable:
            raise ModelUnavailable("the model provider is not reachable")

        if not self._answers:
            raise AssertionError(
                f"The double was asked a question its seed holds no answer for: "
                f"question [{len(self.asked)}], ending {transcript[-1:]!r}."
            )

        seeded = self._answers.popleft()

        if isinstance(seeded, Slow) and within is not None and within < seeded.seconds:
            raise OutOfTime("the answer took longer than the time it was given")

        answer = seeded.answer if isinstance(seeded, Slow) else seeded

        match answer:
            case Refusing(billed=billed):
                _refuse_more_than_the_room(billed, room)
                raise ModelRefused("the model declined to answer", billed)
            case Truncating(billed=billed):
                _refuse_more_than_the_room(billed, room)
                raise AnswerTruncated("the model ran out of room before it finished", billed)
            case Pausing(billed=billed):
                _refuse_more_than_the_room(billed, room)
                raise TurnPaused("the model paused mid-turn", billed)
            case Rejecting(said=said):
                raise RequestRejected(said)
            case Turn():
                _refuse_more_calls_than_allowed(answer, policy)
                _refuse_more_than_the_room(answer, room)

                return answer


class _Client:
    """One policy's client onto the provider's one queue of answers."""

    def __init__(self, provider: InMemoryModel, policy: ModelPolicy) -> None:
        self._provider = provider
        self._policy = policy

    def converse(self,
                 transcript: Transcript,
                 tools: list[ToolDefinition],
                 max_tokens: int | None = None,
                 *,
                 within: float | None = None) -> Turn:
        return self._provider._answer(self._policy, transcript, tools, max_tokens, within)


def _refuse_more_calls_than_allowed(turn: Turn, policy: ModelPolicy) -> None:
    """A seeded turn this client could not have been given, as the case's
    mistake."""
    if policy.one_tool_call_per_turn and len(turn.tool_calls) > 1:
        raise AssertionError(
            f"The case seeded a turn of [{len(turn.tool_calls)}] calls for a client "
            f"allowed one a turn ({policy.model})."
        )


def _refuse_more_than_the_room(turn: Turn, room: int) -> None:
    """A seeded turn - answered, or billed for not answering - longer than the
    room its question gave, as the case's mistake: no model writes past it."""
    if turn.output_tokens > room:
        raise AssertionError(
            f"The case seeded [{turn.output_tokens}] output tokens for a question "
            f"given room for [{room}]."
        )


def _refuse_what_no_attempt_is_billed(billed: Turn) -> None:
    """A failed attempt is billed for its tokens and carries nothing else: no
    words and no calls, as the port's failures say it."""
    if billed.text or billed.tool_calls:
        raise ValueError("what a failed attempt was billed carries no words and no calls")

    _refuse_a_count_below_zero(billed)


def _refuse_a_count_below_zero(turn: Turn) -> None:
    counts = (turn.input_tokens, turn.output_tokens,
              turn.cache_read_tokens, turn.cache_write_tokens)

    if any(count < 0 for count in counts):
        raise ValueError(f"a token count below zero among {counts}")

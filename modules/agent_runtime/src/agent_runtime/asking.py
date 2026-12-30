"""One question put to a model until it gives a usable answer, or a set number
of times, or its time is up.

What counts as usable is the caller's - it is handed in as `read` - and so are
the question and the tools. What is said once here is the loop: the same
question each time, word for word, since a retry that changed the asking would
be a different question; a turn whose answer cannot be used asked again; a model
that did not answer (a refusal, a truncated answer, a paused turn) not asked
again, since the same question is likely to end the same way; and a provider
that could not be reached, a request it would not take, or time that ran out, let
through, since none is an answer to anything. Why there is no answer is logged here,
because the caller is told only that there is none.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from typing import Protocol

from core import Stopwatch, said_in_its_words

from agent_runtime.client import LLMClient, ModelDidNotAnswer, ModelRefused
from agent_runtime.tool_definition import ToolDefinition
from agent_runtime.transcript import Transcript
from agent_runtime.turn import Turn

logger = logging.getLogger(__name__)


class AsksUntilAnswered[T](Protocol):
    """The asking as a caller is handed it - `ask_until_answered`, or a test's
    stand-in for it - for answers read as `T`."""

    def __call__(self,
                 llm: LLMClient,
                 transcript: Transcript,
                 tools: list[ToolDefinition],
                 read: Callable[[Turn], T | None],
                 /,
                 *,
                 attempts: int,
                 within: float) -> T | None: ...


def ask_until_answered[T](llm: LLMClient,
                          transcript: Transcript,
                          tools: list[ToolDefinition],
                          read: Callable[[Turn], T | None],
                          /,
                          *,
                          attempts: int,
                          within: float,
                          now: Stopwatch = time.monotonic) -> T | None:
    """The first usable answer `read` finds in the model's turn, asking
    `transcript` with `tools` up to `attempts` times - or `None` where no
    attempt gave one, or the model did not answer.

    `within` is how many seconds all the attempts may take together: each is given
    what those before it left. Raises `OutOfTime` once they are up."""
    deadline = now() + within

    for tries_left in reversed(range(attempts)):
        try:
            turn = llm.converse(transcript, tools, within=deadline - now())
        except ModelDidNotAnswer as failure:
            logger.warning("model did not answer", extra={
                "failure": said_in_its_words(failure),
                "category": failure.category if isinstance(failure, ModelRefused) else None
            })

            return None

        answered = read(turn)

        if answered is not None:
            return answered

        logger.warning("model answer could not be used", extra={"tries_left": tries_left})

    return None

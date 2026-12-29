"""An `LLMClient` that asks again, once, where the answer did not fit the schema
it was asked in.

A decorator, as the recorder and the trace beside it are, and around both: each
of the two calls is then a receipt and a span of its own, so the one that came
to nothing is counted. Where its provider refused it, the two say it failed;
where `FittedLLMClient` did, they hold the answer as the model wrote it, as any
other answer is held, and only this warning says it was not used. One place for
every caller, because which of them asked changes nothing about it - the request
was a good one, and the same request sent again can be answered.

Once, and for this failure alone. A model that declined declines again, one that
ran out of room has no more of it, and an answer that failed its schema twice is
more likely the schema's fault than chance's.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable

from agent_runtime.client import AnswerMalformed, LLMClient, ModelDidNotAnswer
from agent_runtime.tool_definition import ToolDefinition
from agent_runtime.transcript import Transcript
from agent_runtime.turn import Turn

logger = logging.getLogger(__name__)


class RetriedLLMClient:
    """Wraps an `LLMClient`, sending a request again where the answer to it was
    malformed.

    An answer, or a second `ModelDidNotAnswer`, says what the first attempt was
    billed (`Turn.failed_attempt_tokens`): a caller keeping a budget charges what
    it is handed, and an attempt it never heard of is one its bound cannot see.
    Beside the turn's own counts rather than added to them, which say how long
    the conversation is and so what the next request will cost. `OutOfTime` and
    `ModelUnavailable` carry no counts, so where the second attempt ends in one
    of those, what the first was billed is in the receipts alone.
    """

    def __init__(self, client: LLMClient, *, now: Callable[[], float] = time.monotonic) -> None:
        self._client = client
        self._now = now

    def converse(self,
                 transcript: Transcript,
                 tools: list[ToolDefinition],
                 *,
                 within: float | None = None) -> Turn:
        """Takes one turn through the wrapped client, or the second of two.

        `within` bounds both together: the second is given what the first left,
        and is not made where it left nothing - the first failure is then the
        answer, as a second one is.
        """
        started_at = self._now()

        try:
            return self._client.converse(transcript, tools, within=within)
        except AnswerMalformed as malformed:
            left = within - (self._now() - started_at) if within is not None else None

            if left is not None and left <= 0:
                raise

            logger.warning("model answer did not fit its schema, asking again",
                           extra={"because": str(malformed)})
            billed = malformed.billed

        try:
            turn = self._client.converse(transcript, tools, within=left)
        except ModelDidNotAnswer as again:
            again.billed = _tried_before(again.billed, billed)
            raise

        return _tried_before(turn, billed)


def _tried_before(turn: Turn, failed: Turn) -> Turn:
    """`turn`, saying what the attempt that `failed` before it was billed."""
    return turn.model_copy(update={
        "failed_attempt_tokens": failed.input_tokens + failed.output_tokens
    })

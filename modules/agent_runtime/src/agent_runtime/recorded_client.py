"""An `LLMClient` that keeps a receipt for every call it passes on.

A decorator rather than instrumentation inside the adapter, for two reasons.
The adapter's job is talking to Anthropic, and a second job in it would be a
second reason to change it. And wrapping the `LLMClient` *Protocol* rather than
the Anthropic class records whatever client this deployment is configured with,
including one that does not exist yet.

What it writes down is Argus's own shapes - a transcript in, a turn out - and
not the wire's. That is the level a replay is wanted at: an eval re-reads what
the model was asked and what it answered, and the JSON the SDK happened to
serialise is neither more truthful nor more useful for that. It is also the
only level available here, which is the same fact from the other side: this
wraps a Protocol, and the Protocol deals in `Transcript` and `Turn`.

Nothing about the call changes. The answer is handed back as it arrived, a
failure is re-raised as it was thrown, and a recorder having a bad day is
invisible to everyone above - `Replay` swallows that, as narration does.
"""

from __future__ import annotations

from typing import Any, Final

from core.replay import ADDED_KEY, CONTINUES_KEY, TRANSCRIPT_KEY, CallType, Replay

from agent_runtime.client import LLMClient, ModelDidNotAnswer, ModelRefused
from agent_runtime.model_policy import ModelPolicy
from agent_runtime.tool_definition import ToolDefinition
from agent_runtime.transcript import Transcript
from agent_runtime.turn import Turn

# Which of a turn's fields a failed call's receipt copies. The counts and not
# the content: a turn that did not answer carries an empty text and no tool
# calls, and writing those down would make an entry that reads like an answer
# nobody can tell apart from one that arrived empty. Named here rather than
# spelled at the call site because `get_tokens_spent` reads its total from
# these, and the two have to agree on which keys a receipt carries.
_WHAT_IT_COST = {
    "input_tokens", "output_tokens", "cache_read_tokens", "cache_write_tokens"
}

# What a refusal's receipt says why it was declined under.
CATEGORY_KEY: Final = "category"

# Where a request says how hard the model was asked to think, on Argus's own
# scale, and which brief it was asked under (`ModelPolicy.brief_digest`). Every
# receipt holds both, a call with no brief a null; one holding neither was
# written before they were kept.
EFFORT_KEY: Final = "effort"
BRIEF_DIGEST_KEY: Final = "brief_digest"


class RecordedLLMClient:
    """Wraps an `LLMClient`, writing down what passed through it.

    `policy` is the one the wrapped client was built under. Supplied rather than
    asked of the client, because the Protocol has no model to ask for, no room,
    no effort and no brief - and it should not grow them. A receipt is worth
    keeping only if it says what the call was actually given, and that is
    deployment knowledge, held where the client is built.
    """

    def __init__(self, client: LLMClient, replay: Replay, policy: ModelPolicy) -> None:
        self._client = client
        self._replay = replay
        self._policy = policy
        # The last request recorded - its entry's id and its conversation as
        # recorded - which a call continuing it names instead of repeating.
        self._last: tuple[str, list[Any]] | None = None

    def converse(self,
                 transcript: Transcript,
                 tools: list[ToolDefinition],
                 max_tokens: int | None = None,
                 *,
                 within: float | None = None) -> Turn:
        """Takes one turn through the wrapped client, and writes down the turn.

        The transcript is recorded as it stood when the call was made, tools
        included. Both are needed to stand in for the call: a turn read back
        without the conversation that produced it is an answer to a question
        nobody kept, and without the tools it is an answer whose options are
        unknown.

        The effort is recorded beside them, and the brief as its digest: two
        calls under different briefs are two different questions, and with
        neither said they read as one asked twice. The digest rather than the
        words, which are code and the same on every call an agent makes.

        `max_tokens` is handed on exactly as it arrived, `None` included. A
        default of this decorator's own would not be a convenience but the last
        word on the subject: the seam a loop holds calls with two arguments,
        every production conversation is recorded, and the client below reads
        any supplied figure as the caller's word. A figure invented here is
        therefore a per-agent policy that can never take effect - and the
        agents whose answers are whole files are the ones it would silence.

        The receipt records the room the call actually got, which is that
        figure where the caller named one and the wrapped client's own where it
        did not. A null would read as a fact about the call rather than as the
        absence of an opinion about it.

        `within` is handed on and not written down: how long the call was given
        is not part of what the model was asked.

        A call that continues the last one recorded - its conversation begins
        with that one's - is written as that entry's id and what it added
        (`core.replay.the_transcript_of` reads it back). Every call resends the
        whole conversation, so writing each whole stored its opening once per
        turn: quadratic, and worst for an agent whose answers are whole files.
        Any other call is written whole: the first, one whose conversation is
        another, and one after a write the recorder refused - a chain pointing
        at a row never written would be a conversation nobody can read back.
        """
        conversation = [exchange.model_dump(mode="json") for exchange in transcript]
        asked = {
            **self._the_conversation_as_recorded(conversation),
            "tools": [tool.model_dump(mode="json") for tool in tools],
            "max_tokens": (max_tokens if max_tokens is not None
                           else self._policy.max_output_tokens),
            EFFORT_KEY: self._policy.effort.value,
            BRIEF_DIGEST_KEY: self._policy.brief_digest
        }

        try:
            turn = self._client.converse(transcript, tools, max_tokens, within=within)
        except Exception as error:
            self._record(conversation, request=asked, response=_what_went_wrong(error))
            raise

        self._record(conversation, request=asked, response=turn.model_dump(mode="json"))

        return turn

    def _the_conversation_as_recorded(self, conversation: list[Any]) -> dict[str, Any]:
        """The conversation whole, or as the last call and what came after it."""
        if self._last is not None:
            last_id, last = self._last

            if conversation[:len(last)] == last:
                return {CONTINUES_KEY: last_id, ADDED_KEY: conversation[len(last):]}

        return {TRANSCRIPT_KEY: conversation}

    def _record(self,
                conversation: list[Any],
                request: dict[str, Any],
                response: dict[str, Any]) -> None:
        """Writes one call down, as a call to the model this client records,
        and keeps it as the call the next may continue - or none, where the
        recorder did not take it."""
        written = self._replay.record(
            call_type=CallType.LLM,
            target=self._policy.model,
            request=request,
            response=response
        )

        self._last = (written, conversation) if written is not None else None


def _what_went_wrong(error: Exception) -> dict[str, Any]:
    """A call that produced no answer, as the record of it.

    The type is named rather than only the message. Which of the ways a model
    can fail to answer this was is what a reader acts on - a refusal and a
    truncated turn call for different things - and the wording belongs to
    whoever raised it and may be reworded tomorrow.

    Recorded at all, rather than skipped, because these are the calls most
    worth a receipt: a refusal is charged for and a truncation generated a
    whole cap of output before it was stopped, and a log holding only the
    answers that arrived leaves exactly the expensive runs unexplained.

    What it cost goes in under the same four names a completed turn uses, so
    that the arithmetic reading them does not have to know which kind of entry
    it is looking at. That matters beyond tidiness: a budget charges a failure
    that carried counts, so a receipt filing them anywhere else - or nowhere -
    would leave what an incident is reported to have spent lower than what was
    enforced against it, which is the disagreement all of this counting exists
    to remove.

    Only a failure the interface defines carries them. Anything else reaching
    here failed before the model answered, so there is no report to copy and
    none is invented.

    A refusal says why the provider declined, where it gave a reason.
    """
    recorded: dict[str, Any] = {"error": type(error).__name__, "detail": str(error)}

    if isinstance(error, ModelDidNotAnswer):
        recorded.update(error.billed.model_dump(mode="json", include=_WHAT_IT_COST))

    if isinstance(error, ModelRefused) and error.category is not None:
        recorded[CATEGORY_KEY] = error.category

    return recorded

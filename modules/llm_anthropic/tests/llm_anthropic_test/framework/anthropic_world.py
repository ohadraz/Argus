"""Anthropic's Messages API as this module's suites write it: the one writer of
its message, and Argus's answers said as the stand-in serves them.

Every message any suite here builds is built by `a_message_as_anthropic_writes`,
on the SDK's own `Message` and `Usage`, so no two suites can spell a response
apart and none can write one the SDK would not parse. The port's suite seeds the
Anthropic stand-in with its JSON (`a_seed_for`), beside the in-memory double
answering the same seed.

Every word of Anthropic's the adapter reads or writes, or declares for the files
outside this module that read and write Anthropic's bodies, is imported from it.
The words only these suites need - a message's id and model, a thinking block's
signature, the request's field names it sets by keyword, the error envelope's
type - are declared here, once.

How an answer is said to the stand-in:
- A `Turn` is a message ending its turn, or asking for tools where it carries
  calls: its reasoning one thinking block, its words one text block, and each
  call a `tool_use` block, in that order.
- A refusal, a truncation and a pause are messages stopping for `refusal`,
  `max_tokens` and `pause_turn`, each with no content and the usage billed.
- A rejection is a 400 carrying Anthropic's error envelope and its words.

A turn's input is the whole prompt, its cache counts parts of it, while
Anthropic's `input_tokens` is only the uncached remainder - so a turn's counts
are said on the wire with the cached parts taken out of its input.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any, Final

from anthropic.types import (
    ContentBlock,
    Message,
    StopReason,
    TextBlock,
    ThinkingBlock,
    ToolUseBlock,
    Usage,
)
from core.models import Turn
from llm_anthropic import (
    ASSISTANT_ROLE,
    END_TURN_STOP_REASON,
    ERROR_KEY,
    MESSAGE_KEY,
    MESSAGE_TYPE,
    PAUSED_STOP_REASON,
    REFUSAL_STOP_REASON,
    TEXT_TYPE,
    THINKING_TYPE,
    TOOL_USE_STOP_REASON,
    TOOL_USE_TYPE,
    TRUNCATED_STOP_REASON,
    TYPE_FIELD,
)
from model_provider_double import Given, Pausing, Refusing, Rejecting, Truncating

# What a message carries that the adapter never reads.
A_MESSAGE_ID: Final = "msg_dont_care"
A_MODEL_THAT_ANSWERED: Final = "dont_care_model"
A_SIGNATURE: Final = "dont_care_signature"

# The request's fields the adapter sets by keyword rather than spells, and that
# only this module's suites read - a word a file outside the module spells too
# is the adapter's, beside the rest.
CACHE_CONTROL_KEY: Final = "cache_control"
OUTPUT_CONFIG_KEY: Final = "output_config"
EFFORT_KEY: Final = "effort"

# Anthropic's error envelope (its errors page): `{"type": "error", "error":
# {"type": ..., "message": ...}}`. The adapter reads the words inside it and
# never the envelope's own type, nor a rejection's.
AN_ERROR: Final = "error"
INVALID_REQUEST_ERROR_TYPE: Final = "invalid_request_error"

# The stand-in's seed: a body to serve, or a status and the body it answers with.
BODY: Final = "body"
STATUS: Final = "status"
REJECTED: Final = 400


def a_message_as_anthropic_writes(content: Sequence[ContentBlock],
                                  *,
                                  stop_reason: StopReason,
                                  input_tokens: int,
                                  output_tokens: int,
                                  cache_read_tokens: int | None = None,
                                  cache_write_tokens: int | None = None) -> Message:
    """One response as the API writes it, on the SDK's own models:
    `input_tokens` the uncached remainder, and the cache counts absent unless
    given, as the API leaves them where nothing was cached."""
    return Message(
        id=A_MESSAGE_ID,
        model=A_MODEL_THAT_ANSWERED,
        role=ASSISTANT_ROLE,
        type=MESSAGE_TYPE,
        stop_reason=stop_reason,
        stop_sequence=None,
        content=list(content),
        usage=Usage(
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            cache_read_input_tokens=cache_read_tokens,
            cache_creation_input_tokens=cache_write_tokens
        )
    )


def a_message_of(*blocks: ContentBlock) -> Message:
    """A response holding exactly these blocks, stopping as the API stops one:
    for tools where any block asks for one, and at the end of its turn where
    none does."""
    dont_care_tokens = 1
    asked_for_something = any(isinstance(block, ToolUseBlock) for block in blocks)
    stop: StopReason = TOOL_USE_STOP_REASON if asked_for_something else END_TURN_STOP_REASON

    return a_message_as_anthropic_writes(list(blocks), stop_reason=stop,
                                         input_tokens=dont_care_tokens,
                                         output_tokens=dont_care_tokens)


def an_error_as_anthropic_writes(error_type: str, said: str) -> dict[str, Any]:
    """An error's body as the API writes it: its envelope, the error's type and
    its words."""
    return {TYPE_FIELD: AN_ERROR, ERROR_KEY: {TYPE_FIELD: error_type, MESSAGE_KEY: said}}


def a_seed_for(answer: Given) -> dict[str, Any]:
    """What the stand-in is seeded with for the adapter to read as `answer`.
    An answer slow to arrive is the stand-in's hold, not its seed, so only one
    given at once is seeded here."""
    match answer:
        case Turn():
            return {BODY: _as_json(_a_message_saying(answer))}
        case Refusing(billed=billed):
            return {BODY: _as_json(_a_message_billed(billed, REFUSAL_STOP_REASON))}
        case Truncating(billed=billed):
            return {BODY: _as_json(_a_message_billed(billed, TRUNCATED_STOP_REASON))}
        case Pausing(billed=billed):
            return {BODY: _as_json(_a_message_billed(billed, PAUSED_STOP_REASON))}
        case Rejecting(said=said):
            return {STATUS: REJECTED, BODY: an_error_as_anthropic_writes(
                INVALID_REQUEST_ERROR_TYPE, said
            )}


def _a_message_saying(turn: Turn) -> Message:
    content: list[ContentBlock] = []

    if turn.reasoning:
        content.append(ThinkingBlock(type=THINKING_TYPE, thinking=turn.reasoning,
                                     signature=A_SIGNATURE))

    if turn.text:
        content.append(TextBlock(type=TEXT_TYPE, text=turn.text))

    content.extend(ToolUseBlock(type=TOOL_USE_TYPE, id=call.id, name=call.name,
                                input=call.arguments)
                   for call in turn.tool_calls)

    return a_message_as_anthropic_writes(
        content,
        stop_reason=TOOL_USE_STOP_REASON if turn.tool_calls else END_TURN_STOP_REASON,
        input_tokens=_the_uncached_remainder_of(turn),
        output_tokens=turn.output_tokens,
        cache_read_tokens=turn.cache_read_tokens,
        cache_write_tokens=turn.cache_write_tokens
    )


def _a_message_billed(billed: Turn, stop_reason: StopReason) -> Message:
    return a_message_as_anthropic_writes(
        [],
        stop_reason=stop_reason,
        input_tokens=_the_uncached_remainder_of(billed),
        output_tokens=billed.output_tokens,
        cache_read_tokens=billed.cache_read_tokens,
        cache_write_tokens=billed.cache_write_tokens
    )


def _the_uncached_remainder_of(turn: Turn) -> int:
    """What Anthropic calls a turn's input: what it read that the cache neither
    served nor was written with."""
    return turn.input_tokens - turn.cache_read_tokens - turn.cache_write_tokens


def _as_json(message: Message) -> dict[str, Any]:
    dumped: dict[str, Any] = message.model_dump(mode="json")

    return dumped

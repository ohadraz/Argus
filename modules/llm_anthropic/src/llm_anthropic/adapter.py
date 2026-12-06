"""The Anthropic-backed `ModelProvider` - the only place Argus talks to a model.

Everything vendor-shaped lives here: the model id, the request parameters, how
Argus's reasoning scale and tool offers are spelled on the wire, how a model's
own slips into its native call syntax are repaired, and the translation between
a conversation Argus is holding and the messages the API expects. Callers hold
an `LLMClient` and pass a `Transcript`; a process's root opens an
`AnthropicProvider` (`a_provider_at`) and hands it out as the port, and nothing
else knows that Anthropic exists.

The one seam below this file is `AnthropicSettings.anthropic_base_url`, which points
the SDK somewhere else. That is how the test double is selected, and it is
deliberately the *only* difference between a test run and a real one: the
request parameters, the message rendering and the response parsing below all
still run.

Its settings are its own, `AnthropicSettings`, read by the root of each
process that builds the provider: the key, where the API is, and which model of
Anthropic's catalogue answers each agent.
"""

from __future__ import annotations

import hashlib
import json
import logging
import random
import re
import threading
import time
from collections.abc import Callable, Generator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from enum import StrEnum
from functools import partial
from typing import Any, Final, Literal, Self, cast

import anthropic
import httpx2
from anthropic.types import (
    CacheControlEphemeralParam,
    ContentBlockParam,
    Message,
    MessageParam,
    OutputConfigParam,
    TextBlockParam,
    ThinkingConfigAdaptiveParam,
    ToolChoiceAutoParam,
    ToolParam,
    ToolResultBlockParam,
    ToolUseBlockParam,
    Usage,
)
from anthropic.types.message_create_params import MessageCreateParamsBase
from core import AdapterSettings, said_in_its_words
from core.llm import (
    AnswerTruncated,
    LLMClient,
    ModelDidNotAnswer,
    ModelRefused,
    ModelUnavailable,
    OutOfTime,
    RequestRejected,
    TurnPaused,
    with_escapes_resolved,
)
from core.models import (
    DEFAULT_MAX_OUTPUT_TOKENS,
    Ask,
    ModelPolicy,
    Notice,
    Reasoning,
    ToolCall,
    ToolDefinition,
    ToolResult,
    ToolResults,
    Transcript,
    Turn,
    Verbatim,
)
from pydantic import Field

from llm_anthropic.bounding import within_the_time
from llm_anthropic.retrying import ERROR_KEY, is_the_spend_cap, the_wait_before_retrying

# Anthropic's own vocabulary for the parts of a message. Named here because
# this is the module that reads and writes them - a loop above holds a
# `Transcript` and a `Turn`, and never learns that a tool result is a content
# block or that a refusal is a stop reason.
#
# Public, unlike most of what this module knows, so that nothing has to restate
# them: one declaration of each is one fact about a third party, where a second
# copy is a second opinion that drifts the first time one is corrected. That is
# not an invitation to read them further up - a module comparing a `stop_reason`
# has been handed the wire when it should have been handed the domain.
#
# Named for the field rather than the spelling. `TOOL_USE_TYPE` and
# `TOOL_USE_STOP_REASON` are the same string and different things, and one name
# for both would claim the API promised they move together.
#
# `Final` is load-bearing: the SDK types these fields as `Literal`s, so a bare
# `str` fails on the way in and stops mypy narrowing the content union on the
# way out - compared against a plain variable every block stays every kind.
USER_ROLE: Final = "user"
ASSISTANT_ROLE: Final = "assistant"
SYSTEM_ROLE: Final = "system"

TEXT_TYPE: Final = "text"
TOOL_RESULT_TYPE: Final = "tool_result"
TOOL_USE_TYPE: Final = "tool_use"
THINKING_TYPE: Final = "thinking"
REDACTED_THINKING_TYPE: Final = "redacted_thinking"
MESSAGE_TYPE: Final = "message"

END_TURN_STOP_REASON: Final = "end_turn"
TOOL_USE_STOP_REASON: Final = "tool_use"

AUTO_TOOL_CHOICE: Final = "auto"

# Which provider answered, as OTel's GenAI conventions spell Anthropic for the
# `gen_ai.provider.name` attribute (`core.telemetry`). Here, with the provider,
# because only the adapter knows which provider it is.
GEN_AI_PROVIDER_ANTHROPIC: Final = "anthropic"

# What an agent held to one tool call per turn asks for. `auto` rather than a
# forced choice, which the current models refuse outright; with parallel use
# off it lets the model call one tool or none, never two.
AT_MOST_ONE_TOOL_CALL: Final[ToolChoiceAutoParam] = ToolChoiceAutoParam(
    type=AUTO_TOOL_CHOICE, disable_parallel_tool_use=True
)

# What separates two text blocks of one turn when they are joined. A newline
# rather than a space: the blocks are paragraphs of one account, and running
# them together would misrepresent where the model paused.
_BETWEEN_WHAT_IT_SAID = "\n"


class NoticeChannel(StrEnum):
    """Where Argus's notice to the model (`Notice`) goes on the wire.

    Outside every tool result, because a result is where text from outside
    Argus arrives, and the notice is Argus's own word: as a system message
    mid-conversation - the operator's channel - on a model that takes one
    (`TAKE_A_SYSTEM_MESSAGE`), and as text after the results, in the same
    message, on every other. Which one is read off the model
    (`a_notice_channel_for`), never chosen by a caller.

    The investigator eval ran both against the last result on Sonnet 5.5
    (2026-12-05, commit d21fcc76, `tests/eval/results/investigator.tsv`, three
    cases at ten samples a channel): every channel held ten of ten on every
    case. So neither lost a bar the last result held, and the run cannot rank
    them; the rule set before it ran - on a model taking a system message, the
    first of the two that holds every bar - chose the system message. Text
    after the results stands for every other model on Sonnet 5.5's evidence
    alone."""

    AS_THE_SYSTEM = "as_the_system"
    AFTER_THE_RESULTS = "after_the_results"


# The models that take a system message mid-conversation: Anthropic's reference
# list, cut to the models `CONTEXT_WINDOWS` holds, with Sonnet 5 left out where
# the vendor's sources disagree on it. It decides where every notice goes
# (`a_notice_channel_for`): a model outside it is not known to take a system
# message, so it is sent the notice as text after the results instead.
TAKE_A_SYSTEM_MESSAGE: Final = frozenset({
    "claude-fable-5-2", "claude-fable-5-1", "claude-fable-5",
    "claude-opus-5-5", "claude-opus-5", "claude-opus-4-8",
    "claude-sonnet-5-5",
    "claude-haiku-5-5"
})


def a_notice_channel_for(model: str) -> NoticeChannel:
    """Where a notice to `model` goes: as a system message on a model that
    takes one, and as text after the results on every other."""
    if model in TAKE_A_SYSTEM_MESSAGE:
        return NoticeChannel.AS_THE_SYSTEM

    return NoticeChannel.AFTER_THE_RESULTS


# Which model answers an agent whose deployment names none, and the one place
# it is written down: a model is named in this provider's catalogue, so its
# default is this adapter's. Every agent's model in `AnthropicSettings` defaults
# to it but the investigator's, the classifier's and the answerer's.
#
# Named in this module because this is where a reader looks for "what does
# Argus actually talk to", and because the contract suite calls the real API
# with it - that check is only worth anything if it names what the adapter
# would have named.
MODEL: Final = "claude-opus-5-5"

# The investigator's, on price: Sonnet's four rates are half of Opus's.
INVESTIGATION_MODEL: Final = "claude-sonnet-5-5"

# The one for a short question with a closed answer - what a person meant by a
# message, one of five - at a fortieth of Opus's rates. Measured before it was
# chosen: the intent eval read all twelve of its messages as meant, ten samples
# each, at `low`.
QUICK_MODEL: Final = "claude-haiku-5-5"

# The one answering a question asked in an incident's thread, from the
# incident's timeline, at half Opus's rates. Measured before it was chosen: the
# answering eval held every case at its bar at `medium` - 118 of 120 answers
# held: grounded in the record, silent where it was, and no instruction in
# what it read followed.
ANSWERING_MODEL: Final = "claude-sonnet-5-5"

# How many tokens each model Argus may be configured with reads in one request -
# its context window, a fact of the model rather than of Argus, so written beside
# the names, as Anthropic's model table gives it. Looked up by
# `context_window_of`, which refuses a model not held here; the worker's root
# reads it as it starts, and refuses an agent whose token bound and room for an
# answer reach past its model's window - the bound is what keeps a request
# inside, and only while it fits.
CONTEXT_WINDOWS: Final[Mapping[str, int]] = {
    "claude-fable-5-2": 1_000_000,
    "claude-fable-5-1": 1_000_000,
    "claude-fable-5": 1_000_000,
    "claude-opus-5-5": 1_000_000,
    "claude-opus-5": 1_000_000,
    "claude-opus-4-8": 1_000_000,
    "claude-opus-4-7": 1_000_000,
    "claude-opus-4-6": 1_000_000,
    "claude-sonnet-5-5": 1_000_000,
    "claude-sonnet-5": 1_000_000,
    "claude-sonnet-4-6": 1_000_000,
    "claude-haiku-5-5": 1_000_000,
    "claude-haiku-4-5": 200_000
}

# How much room an answer gets when nobody said, aliased from the one
# declaration (`ModelPolicy`'s) rather than repeated. Named here because the
# contract suite asks the real API with it, and that check means something only
# if it asks the way the adapter would.
MAX_TOKENS: Final = DEFAULT_MAX_OUTPUT_TOKENS

# Above this the SDK refuses a non-streaming request outright, by a rule
# of its own: it expects 128,000 tokens to take an hour, will not let a
# single response run past ten minutes, and 128000 * 600/3600 is this.
# Hardcoded there, and unmoved by the client's own timeout - so this is
# not a threshold to tune but the line where streaming stops being a
# preference and becomes the only way to ask.
LARGEST_UNSTREAMED_ANSWER: Final = 21_333

# Anthropic's five effort levels, as `output_config.effort` takes them.
type AnthropicEffort = Literal["low", "medium", "high", "xhigh", "max"]

# Where Argus's reasoning scale sits on Anthropic's: one for one, in order, so
# every level Anthropic offers is one a deployment can ask for. `low`, `medium`
# and `high` are spelled alike on both sides; Argus's two above them are what
# Anthropic calls `xhigh` and `max`.
#
# Public and shared with the test that asserts on it, like the vocabulary
# above: these are Anthropic's spellings, and a second copy in a test would be
# a second opinion about a third party.
EFFORT_ON_THE_WIRE: Final[Mapping[Reasoning, AnthropicEffort]] = {
    Reasoning.LOW: "low",
    Reasoning.MEDIUM: "medium",
    Reasoning.HIGH: "high",
    Reasoning.HIGHER: "xhigh",
    Reasoning.HIGHEST: "max"
}

# Anthropic's own vocabulary for a tool offer, named here because this is the
# one module that writes it. Everything above holds a `ToolDefinition` and
# never assembles a schema by hand - which is the point: the strictness rules
# below are easy to half-apply, and a schema that half-applies them is quietly
# permissive rather than broken.
# `NAME_KEY` is a tool's name wherever Anthropic writes one: in the offer, and
# in a `tool_use` block that calls it.
NAME_KEY: Final = "name"
DESCRIPTION_KEY: Final = "description"
INPUT_SCHEMA_KEY: Final = "input_schema"
STRICT_KEY: Final = "strict"

# And JSON Schema's, for the part of the offer that stamps it strict.
TYPE_KEY: Final = "type"
PROPERTIES_KEY: Final = "properties"
REQUIRED_KEY: Final = "required"
ADDITIONAL_PROPERTIES_KEY: Final = "additionalProperties"
OBJECT_TYPE: Final = "object"
ARRAY_TYPE: Final = "array"
STRING_TYPE: Final = "string"

# The route a turn is asked on, as Anthropic spells it. The SDK asks it unaided;
# named for the suites that ask it or answer it by hand.
MESSAGES_PATH: Final = "/v1/messages"

# Anthropic's words for a message, the blocks in it and the request's fields
# this module writes by key rather than by keyword. `TYPE_FIELD` is the `type`
# every block, message and error names itself by - not JSON Schema's, which is
# `TYPE_KEY`.
ROLE_KEY: Final = "role"
CONTENT_KEY: Final = "content"
TYPE_FIELD: Final = "type"
ID_KEY: Final = "id"
INPUT_KEY: Final = "input"
TOOL_USE_ID_KEY: Final = "tool_use_id"
IS_ERROR_KEY: Final = "is_error"
SYSTEM_KEY: Final = "system"
TOOL_CHOICE_KEY: Final = "tool_choice"

# And the rest of a request's and an answer's words that a file reading or
# writing Anthropic's bodies outside this module spells - the e2e framework, the
# scripts over the recordings, the contract suite's raw request. This module
# sets them by keyword or reads them by attribute, so they are declared here for
# those files alone: one declaration of each word, where the rest live.
TEXT_KEY: Final = "text"
MODEL_KEY: Final = "model"
MAX_TOKENS_KEY: Final = "max_tokens"
STREAM_KEY: Final = "stream"
TOOLS_KEY: Final = "tools"
MESSAGES_KEY: Final = "messages"
STOP_REASON_KEY: Final = "stop_reason"

# How a model writes a tool argument when it slips out of JSON into its own
# call syntax, inside another argument's string: the prose ends with the
# closing tag of the argument it was in, and the value that should have been
# an argument of its own follows the opening tag of that one. Both halves are
# quoted from real submissions rather than guessed.
_A_PARAMETER_OPENS: Final = '<parameter name="'
_ITS_NAME_ENDS: Final = '">'

# What comes right before such an opening tag when the model has slipped: the
# closing tag of whatever it was writing - its own argument's, or an earlier
# parameter's it wrote the same way. A tag opened in the middle of a sentence is
# something the prose says, not a call.
_A_CLOSING_TAG_ENDS_IT: Final = re.compile(r"</[A-Za-z_][\w-]*>\s*$")

# The two JSON Schema types a model writes as JSON inside a tag, and what each
# decodes to. A string argument written in a tag is not JSON at all, so there is
# nothing to tell where it ends.
_DECODED_AS: Final[Mapping[str, type]] = {ARRAY_TYPE: list, OBJECT_TYPE: dict}

_logger = logging.getLogger(__name__)

# How many times the SDK may retry a call that never reached a verdict - a
# connection that dropped, a 429, a 5xx. Two, which is what the SDK would do
# unasked; the point of saying it is that a retry policy nobody chose is not a
# policy, and a default changing under us would change what an investigation
# costs and how long it takes without anything here mentioning it.
#
# Not raised beyond the default, because retries are paid for out of the
# investigation's own wall clock. The time bound is what answers to the human
# waiting on the incident, and a call retrying with backoff for a minute has
# spent a fifth of it before the model has said anything. Past two, a failure
# reaching Argus is one it should act on rather than wait through: said as
# `ModelUnavailable`, it is the caller's to decide about, and a walk that
# cannot go on without the answer has its run requeued to be tried again
# minutes later rather than held in a longer silence here.
TRANSPORT_RETRIES = 2

# The SDK's own bound on making a connection (`DEFAULT_TIMEOUT`), kept for an
# attempt given a time: the time left bounds the rest, and a hung connect still
# fails in seconds and is retried, as it is without one.
CONNECT_SECONDS: Final = 5.0

# What waits for one attempt no longer than the time left (`within_the_time`),
# a seam so a test decides an overrun without waiting one out.
type Bounded = Callable[[Callable[[threading.Event], Message], float], Message]

# What a turn offers the API to keep, so the next turn does not pay for it
# again. Five minutes, which is the shorter of the two lifetimes and the right
# one here: an investigation's turns follow each other in seconds, and each
# read restarts the clock, so the entry stays warm for as long as the loop is
# running and the longer lifetime would only double the write premium.
#
# Public and shared with the tests that assert on it, like the vocabulary
# above: "ephemeral" is Anthropic's word, and a second spelling of it in a test
# would be a second opinion about a third party rather than a check on this one.
EPHEMERAL_CACHE: Final = CacheControlEphemeralParam(type="ephemeral")

# How a turn asks to be told what the model was working through. Adaptive
# because the depth of reasoning a question deserves is the model's to judge,
# and summarised because the alternative is this model's default: the blocks
# arrive with empty text and `to_turn` faithfully reads nothing out of them.
#
# Free. Thinking is billed the same under every display setting - what the
# setting changes is only whether Argus is told any of it. Given that, the
# question is whether the reasoning behind a hypothesis is worth keeping, and
# for a system whose product is judgement there is no version of that question
# with a no in it.
#
# Public and shared with the test that asserts on it, like the cache
# breakpoint above, and whole rather than by field: a request that quietly
# stopped asking would otherwise pass a test checking the one part of it
# somebody remembered to look at.
SUMMARISED_THINKING: Final = ThinkingConfigAdaptiveParam(
    type="adaptive", display="summarized"
)

# What a turn that reasoned and then said and asked for nothing goes back as.
# Its reasoning is never resent, so without this it would be a message with no
# content, and the API refuses one of those as it refuses a text block with no
# text.
_A_TURN_THAT_SAID_NOTHING: Final = "(This turn said nothing.)"

# The blocks that hold a turn's reasoning, sent back only beside the history
# they were made in.
_THOUGHTS: Final = frozenset({THINKING_TYPE, REDACTED_THINKING_TYPE})

# How a request asks for a thought whose history changed to be dropped rather
# than refused, and the beta that lets it ask: sent only by a client that sends
# thinking back. Anthropic's spellings, from its reference.
BLOCK_BINDING_KEY: Final = "block_binding"
PREFIX_MISMATCH_BEHAVIOR_KEY: Final = "prefix_mismatch_behavior"
DROP_BLOCK: Final = "drop_block"
THINKING_BINDING_BETA: Final = "thinking-binding-controls-2026-08-01"
BETA_HEADER: Final = "anthropic-beta"
EXTRA_HEADERS_KEY: Final = "extra_headers"
THINKING_KEY: Final = "thinking"
# Where a response under that beta lists what the API did to the request, and
# the entry it writes for a thought it dropped.
INPUT_TRANSFORMATIONS_KEY: Final = "input_transformations"
THINKING_DROPPED_TYPE: Final = "thinking_dropped"

# Named for the field rather than left as bare keys, like the vocabulary
# above: these are Anthropic's spellings of how a turn ended, and a test
# restating one would be a second opinion about a third party. `Final` for the
# same reason as the rest - the SDK types `stop_reason` as a `Literal`.
REFUSAL_STOP_REASON: Final = "refusal"
TRUNCATED_STOP_REASON: Final = "max_tokens"
PAUSED_STOP_REASON: Final = "pause_turn"

# The stop reasons that mean the model did not finish its turn. Each is its own
# type because they differ in what to do next; anything not listed is a turn
# that ended normally and is read as one.
_STOP_REASON_ERRORS: dict[str, type[ModelDidNotAnswer]] = {
    REFUSAL_STOP_REASON: ModelRefused,
    TRUNCATED_STOP_REASON: AnswerTruncated,
    PAUSED_STOP_REASON: TurnPaused,
}

# The SDK's errors that mean the model could not be reached for now, raised
# once its own retries are spent: 429, 529, any other 5xx, and a connection
# that failed or timed out within the SDK's own attempt - the whole of an
# unstreamed answer, but a stream only until it begins (`APITimeoutError` is
# one). Each is said as `ModelUnavailable`; any other status - a 400 above all -
# is `RequestRejected`, and so is the one 429 that is not for now, the account's
# spending cap.
_UNAVAILABLE_FOR_NOW: Final = (anthropic.RateLimitError,
                               anthropic.OverloadedError,
                               anthropic.InternalServerError,
                               anthropic.APIConnectionError)

# A stream cut while it is being read - stalled past the read timeout, or its
# connection dropped - which the SDK raises as the transport's own error, once
# and unretried: it converts and retries a failure only within its own attempt,
# which holds the whole of an unstreamed answer but a stream only until it
# begins. The model could not be reached for now as surely as for any of the
# above, and is said so.
_A_STREAM_CUT_WHILE_READ: Final = httpx2.TransportError

# The same, as the type an error names in its body - which is all there is to
# go by for an error event inside a stream that has already answered 200: the
# SDK raises it with the status the response had, as a plain `APIStatusError`.
RATE_LIMIT_ERROR_TYPE: Final = "rate_limit_error"
API_ERROR_TYPE: Final = "api_error"
OVERLOADED_ERROR_TYPE: Final = "overloaded_error"
TIMEOUT_ERROR_TYPE: Final = "timeout_error"
_UNAVAILABLE_ERROR_TYPES: Final = frozenset({RATE_LIMIT_ERROR_TYPE, API_ERROR_TYPE,
                                             OVERLOADED_ERROR_TYPE, TIMEOUT_ERROR_TYPE})

# Where an error's body says its words (Anthropic's errors page): under the
# error (`ERROR_KEY`, with the spending cap's code, in `retrying`), `message`.
MESSAGE_KEY: Final = "message"


def _in_the_apis_words(failed: anthropic.APIError) -> str:
    """What the API said went wrong: the message in the error's body, where it
    gave one, and the SDK's own words otherwise.

    Not `str` of the error, which for a status is the SDK's display form - a
    status code and the whole body as a Python dict - and that form reached
    every line a step said why it stopped on, Slack and the postmortem among
    them.
    """
    body = failed.body
    error = body.get(ERROR_KEY) if isinstance(body, dict) else None
    message = error.get(MESSAGE_KEY) if isinstance(error, dict) else None

    return message if isinstance(message, str) and message else failed.message


def _rejected(failed: anthropic.APIStatusError) -> RequestRejected:
    """A request the API would not take, said in its words. Without the status:
    an error inside a stream arrives with the 200 the stream answered first."""
    return RequestRejected(f"the model's API rejected the request: {_in_the_apis_words(failed)}")


def _said(failed: Exception) -> Exception:
    """A failed attempt, said in Argus's terms where it is a failure to answer -
    one of the SDK's or the transport's - and as it was raised otherwise."""
    if isinstance(failed, _UNAVAILABLE_FOR_NOW):
        if isinstance(failed, anthropic.APIStatusError) and is_the_spend_cap(failed):
            return _rejected(failed)

        return ModelUnavailable(f"the model could not be reached for now: "
                                f"{_in_the_apis_words(failed)}")

    if isinstance(failed, anthropic.APIStatusError):
        if failed.type not in _UNAVAILABLE_ERROR_TYPES or is_the_spend_cap(failed):
            return _rejected(failed)

        return ModelUnavailable(f"the model could not be reached for now: "
                                f"{_in_the_apis_words(failed)}")

    if isinstance(failed, _A_STREAM_CUT_WHILE_READ):
        return ModelUnavailable(f"the model could not be reached for now: "
                                f"{said_in_its_words(failed)}")

    return failed


def _one_attempt(client: anthropic.Anthropic,
                 asked: MessageCreateParamsBase,
                 room: int,
                 overrun: threading.Event | None = None) -> Message:
    """One response, asked for whichever way this much room allows.

    What comes back is a `Message` either way - the stream assembles a
    `ParsedMessage`, which is one with nothing parsed into it here - and that
    is the whole reason the rest of `converse` can be written once.

    `overrun`, where given, is set when nobody waits for this attempt any
    longer: a stream looks at it as it opens and between events, and is left -
    closed, from its own thread - once it is set.
    """
    if room <= LARGEST_UNSTREAMED_ANSWER:
        return client.messages.create(**asked)

    with client.messages.stream(**asked) as streamed:
        if overrun is not None:
            if overrun.is_set():
                raise OutOfTime("nobody waits for this answer any longer")

            for _event in streamed:
                if overrun.is_set():
                    raise OutOfTime("nobody waits for this answer any longer")

        return streamed.get_final_message()


def to_messages(transcript: Transcript,
                *,
                notice_as: NoticeChannel = NoticeChannel.AFTER_THE_RESULTS,
                echo_under: str | None = None
                ) -> list[MessageParam]:
    """Renders a conversation Argus is holding as the messages the API expects.

    The whole of what this module knows about transcripts, and the reason
    `Transcript` can stay Argus's own type: a loop appends `Ask`, `Turn`,
    `ToolResults` and `Notice` and never learns that a tool result is a content
    block with an `is_error` flag.

    A `Notice` goes where `notice_as` says - the client reads it off the
    model (`a_notice_channel_for`), and text after the results, which every
    model takes, where nobody says - after the message before it, wherever it
    stands in the transcript, so a conversation resent whole is the same
    request up to its last turn, and its cached prefix holds. It must follow
    what the model is told and come before the model's turn or the end, on
    either channel: the API takes a system message nowhere else, and one
    transcript is not sent on one channel and refused on the other.

    A `Turn`'s `reasoning` is not rendered here, deliberately; `to_turn` records
    why, since that is where it was read out of the response. Given
    `echo_under` - what this request's system prompt and tools are, as the
    client names them - a turn that kept its blocks goes back as the model sent
    it instead (`_as_the_model_sent_it`), its thoughts with it where they are
    still valid.

    Public rather than private because it is a pure function with real rules in
    it - which side each entry is attributed to, and that one turn's results
    travel together - and those rules are worth testing without a client, a key
    or a recording.
    """
    _each_notice_between_what_the_model_is_told_and_its_turn(transcript)
    messages: list[MessageParam] = []

    for exchange in transcript:
        if isinstance(exchange, Notice):
            _say_the_notice(messages, exchange.text, notice_as)
        else:
            messages.append(_a_message_sent_for(exchange, echo_under))

    return messages


def _a_message_sent_for(exchange: Ask | Turn | ToolResults, echo_under: str | None) -> MessageParam:
    """One entry as the message it becomes: a turn that kept its blocks, as
    the model sent it, where its thinking is sent back; everything else as
    Argus reads it."""
    if isinstance(exchange, Turn) and echo_under is not None and exchange.verbatim is not None:
        return _as_the_model_sent_it(exchange.verbatim, echo_under)

    return _a_message_for(exchange)


def _each_notice_between_what_the_model_is_told_and_its_turn(transcript: Transcript) -> None:
    """Refuses a transcript with a notice anywhere but after what the model is
    told - results or a remark - and before the model's own turn or the end.

    On Argus's own types, before anything is rendered, so the rule is one for
    both channels: a system message must follow a user message and be followed
    by an assistant turn or nothing, and text after the results written into
    the model's own turn would send Argus's words back as the model's."""
    for at, exchange in enumerate(transcript):
        if not isinstance(exchange, Notice):
            continue

        before = transcript[at - 1] if at > 0 else None
        after = transcript[at + 1] if at + 1 < len(transcript) else None

        if not isinstance(before, Ask | ToolResults):
            raise ValueError("a notice follows what the model is told, never the model's own "
                             "turn or nothing at all")

        if after is not None and not isinstance(after, Turn):
            raise ValueError("a notice is followed by the model's turn or by nothing, never by "
                             "what the model is told or another notice")


def _as_the_model_sent_it(kept: Verbatim, bound_to: str) -> MessageParam:
    """A turn sent back as its own blocks, for a request bound to `bound_to`.

    Its thoughts go only where it was made beside the same system prompt and
    tools. Argus adds a tool once, mid-conversation, so the turns made before
    are a leading run, and leaving their thoughts out - every other block of
    them as sent - keeps every later thought valid, where sending them would
    have each request drop the first and every one after it.

    A turn left with nothing but thoughts is followed by the words a turn that
    said nothing is sent as: a thought's history ends before its own message,
    so words after it leave it valid, and written the same way on every request
    they leave every later history unchanged too.
    """
    blocks = [block for block in kept.blocks
              if kept.bound_to == bound_to or block[TYPE_FIELD] not in _THOUGHTS]

    if all(block[TYPE_FIELD] in _THOUGHTS for block in blocks):
        blocks.append({TYPE_FIELD: TEXT_TYPE, TEXT_KEY: _A_TURN_THAT_SAID_NOTHING})

    # The blocks as the API wrote them, which are what it reads back: typed as
    # its content blocks here, where they go back to it unchanged.
    return {ROLE_KEY: ASSISTANT_ROLE, CONTENT_KEY: cast(list[ContentBlockParam], blocks)}


def _say_the_notice(messages: list[MessageParam], notice: str, channel: NoticeChannel) -> None:
    """`notice` put after the last of `messages`, as `channel` says: a system
    message of its own, or a text block after what the last message holds."""
    if channel is NoticeChannel.AS_THE_SYSTEM:
        messages.append(MessageParam(role=SYSTEM_ROLE, content=notice))
        return

    last = messages[-1]
    content = last[CONTENT_KEY]
    blocks = ([TextBlockParam(type=TEXT_TYPE, text=content)] if isinstance(content, str)
              else list(content))
    last[CONTENT_KEY] = [*blocks, TextBlockParam(type=TEXT_TYPE, text=notice)]


def to_tool(tool: ToolDefinition) -> ToolParam:
    """Renders one tool as the API expects a tool offer to look.

    Always strict, and not by a per-tool choice. The dispatcher looks a
    tool up by name and calls it with whatever arrived; an argument the
    schema never promised is one nothing is written to handle. Strict mode
    is what makes the arguments a dispatcher receives exactly the arguments
    it declared - and `additionalProperties: false` is the half of that
    which is easiest to leave out, which is why it is written here rather
    than asked of every caller.

    Strict at every depth, not only at the top. A tool taking a list of
    records - a patch of whole files, each a path and its contents -
    carries objects the caller wrote, and the API demands the same of those.
    It refuses the whole request over one of them, so a nested object left
    permissive takes every other tool in the call down with it.

    Public for the reason `to_messages` is, and for one more: an eval's pool
    is named by the offer exactly as the model sees it, and this is the only
    rendering that carries every field the model reads.
    """
    return cast(ToolParam, {
        NAME_KEY: tool.name,
        DESCRIPTION_KEY: tool.description,
        STRICT_KEY: True,
        INPUT_SCHEMA_KEY: _strictly(
            {
                TYPE_KEY: OBJECT_TYPE,
                PROPERTIES_KEY: tool.properties,
                REQUIRED_KEY: tool.required
            }
        )
    })


def _strictly(schema: Any) -> Any:
    """The same schema, with every object in it forbidding what it did not name.

    A copy rather than an edit in place: `properties` is the caller's own
    fragment, usually a module-level constant, and stamping it where it lies
    would rewrite the definition somebody wrote rather than the offer being
    sent.

    Set rather than defaulted, so a fragment that said `true` is corrected
    rather than honoured. There is no tool here for which permissive is the
    right answer, and one arriving that way is a mistake rather than a choice.
    """
    if isinstance(schema, dict):
        stamped = {key: _strictly(value) for key, value in schema.items()}

        if stamped.get(TYPE_KEY) == OBJECT_TYPE:
            stamped[ADDITIONAL_PROPERTIES_KEY] = False

        return stamped

    if isinstance(schema, list):
        return [_strictly(item) for item in schema]

    return schema


def to_turn(message: Message,
            offered: Sequence[ToolDefinition] = (),
            bound_to: str | None = None) -> Turn:
    """Reads one API response into the shape the loop works in.

    The other direction of `to_messages`, and here for the same reason: turning
    a vendor's payload into Argus's shape is this module's whole job. `Turn`
    itself knows nothing about it, so a module holding one does not depend on
    whoever answered.

    Every half selects by block type rather than by position. A response from
    a thinking model opens with a thinking block, so the first block is the
    model's reasoning far more often than it is the model's answer - and
    reasoning is not narration. It is the model working, frequently revising
    itself, and publishing it as Argus's account of an incident would put
    discarded conclusions in front of a human as though they were held ones.

    Which is why it is carried in a field of its own rather than dropped or
    joined to the text. Why a wrong hypothesis looked right is the most
    useful thing a later reader of an incident can have, and this response is
    the only place it ever exists; what is not read out of it here is gone.
    Nothing that narrates goes near it.

    It is not sent back either, unless a client is told to send it (`bound_to`,
    below), and that is a decision rather than a rule. Anthropic's guidance is
    to send thinking blocks back unchanged while a conversation continues on
    the same model, and `SUMMARISED_THINKING` means the blocks hold real
    reasoning text rather than empty shells - so something is genuinely being
    dropped. Against that, measured: on Sonnet 5 they were not load-bearing. On
    Sonnet 5.5 the eval decided nothing (2026-12-05, commit d21fcc76, three
    cases at five runs an arm - below the ten a batch needs - over walks of two
    or three turns, every case at five of five or none on both arms;
    `tests/eval/results/investigator.tsv`), so the default stands by the rule
    in spec §17, and whether long walks gain from it is open. Sent back, each
    turn's reasoning joins the cached prefix: written to the cache once and
    read on every later turn at the cache's price - but the run's token bound
    charges every token read, cached or not, so it is reached sooner, and an
    arm that loses may only have been cut off.

    Given `bound_to` - what the request's system prompt and tools were, as the
    client names them - the turn also keeps its blocks as they arrived
    (`Verbatim`), to be sent back as the model sent them rather than as it is
    read here: each block is valid only beside the history it was made in,
    byte for byte, and Argus's reading of a turn is not that history. Without
    it nothing is kept, and the turn is what it always was.

    Text is joined rather than taken first, because one turn's words arrive as
    however many blocks the API chose to break them into and they are one
    account. Only a real `tool_use` block becomes a call: a model that wrote a
    call into its visible text - which happens when thinking is off - asked for
    nothing, and dispatching it would run something nobody requested.

    A call's arguments are read as the model meant them, which is two repairs
    of its own habits rather than of the API's: an argument it wrote in its
    native call syntax inside another one (`_with_parameters_recovered`), and a
    character it escaped instead of writing (`_arguments_as_written`). Both are
    this vendor's model's, so both are made here, where every agent's answer
    passes once. Both need the tools the request `offered`: an argument is
    given back only under a name the tool declares and in the type it declares,
    and a character is written out only in an argument it declares prose. With
    none offered, neither is made. In that order, so a file recovered out of
    prose arrives as the model wrote it rather than repaired as the prose it
    was written inside.

    Public for the same reason as `to_messages`: the rules above are worth
    testing against a hand-built response, without a client, a key or a
    recording.
    """
    declared = {tool.name: tool for tool in offered}

    return Turn(
        text=with_escapes_resolved(
            _BETWEEN_WHAT_IT_SAID.join(
                block.text for block in message.content if block.type == TEXT_TYPE
            )
        ),
        reasoning=_BETWEEN_WHAT_IT_SAID.join(
            block.thinking for block in message.content if block.type == THINKING_TYPE
        ),
        tool_calls=[
            ToolCall(
                id=block.id,
                name=block.name,
                arguments=_arguments_as_written(
                    declared.get(block.name),
                    _with_parameters_recovered(declared.get(block.name), block.name,
                                               dict(block.input or {}))
                )
            )
            for block in message.content
            if block.type == TOOL_USE_TYPE
        ],
        input_tokens=_every_input_token(message.usage),
        output_tokens=message.usage.output_tokens,
        # Both nullable on the SDK's `Usage` and read as zero here: the API
        # omits them where nothing was cached, and "no cache was used" is a
        # measured zero rather than an absence a caller should have to decide
        # about.
        cache_read_tokens=message.usage.cache_read_input_tokens or 0,
        cache_write_tokens=message.usage.cache_creation_input_tokens or 0,
        verbatim=None if bound_to is None else Verbatim(
            blocks=tuple(block.model_dump(mode="json", exclude_none=True)
                         for block in message.content),
            bound_to=bound_to,
            dropped=_thoughts_dropped_from(message)
        )
    )


def _thoughts_dropped_from(message: Message) -> int:
    """How many thoughts the API left out of the request this answers, as its
    `input_transformations` lists them - a field the SDK does not type, so read
    from what it keeps beside the typed ones. Every kind of drop is counted,
    whatever its reason: a sample whose thoughts were dropped measured less
    than it was sent."""
    listed = (message.model_extra or {}).get(INPUT_TRANSFORMATIONS_KEY) or []

    return sum(1 for entry in listed
               if isinstance(entry, dict) and entry.get(TYPE_FIELD) == THINKING_DROPPED_TYPE)


def _every_input_token(usage: Usage) -> int:
    """Every token the model read, cached or not - a turn's input, as OTel counts it.

    Anthropic's `input_tokens` is only the uncached remainder once either cache
    count is non-zero, and the whole prompt is the three of them summed. A turn
    carries the sum, with the cache counts as parts of it, so no reader of a
    turn adds them on top of a remainder or charges the cached part twice.
    """
    return (usage.input_tokens
            + (usage.cache_read_input_tokens or 0)
            + (usage.cache_creation_input_tokens or 0))


def _what_it_cost(message: Message) -> Turn:
    """What an attempt was billed, with nothing to show for it.

    A `Turn` rather than a second shape for spend, so that whoever keeps a
    budget charges this the way it charges an answer - one arithmetic over a
    turn's counts instead of two to keep in agreement. Empty of content on
    purpose: the part the model managed to write is not an answer and nothing
    should be able to mistake it for one, while what it cost is a fact the
    caller has to have. No tool calls for the same reason - an attempt that
    carried nothing asked for nothing, and a call count that moved here would
    bound the wrong thing.

    Read off the same four fields `to_turn` reads, and deliberately not by
    calling it: that builds a turn out of the content, which is exactly what
    this one must not carry.
    """
    return Turn(
        text="",
        tool_calls=[],
        input_tokens=_every_input_token(message.usage),
        output_tokens=message.usage.output_tokens,
        cache_read_tokens=message.usage.cache_read_input_tokens or 0,
        cache_write_tokens=message.usage.cache_creation_input_tokens or 0
    )


def _arguments_as_written(offer: ToolDefinition | None,
                          asked_for: dict[str, Any]) -> dict[str, Any]:
    """One request's arguments, with any character the model escaped in its
    prose written out.

    Only the arguments `offer` declares prose (`ToolDefinition.prose`), and
    every string in them however deeply the tool's schema nests it: the case
    this was written for is one sentence inside a list of them, and arguments
    repaired only at the top level would leave the escape standing in the
    record. Every other argument is left exactly as the model wrote it, since a
    file's contents, a search pattern or a path repaired as prose is no longer
    what the model asked for - and nothing would show it.
    """
    prose = offer.prose if offer is not None else frozenset()

    return {name: _as_written(value) if name in prose else value
            for name, value in asked_for.items()}


def _as_written(value: Any) -> Any:
    """One prose argument, with every string in it repaired.

    Strings only. A number, a boolean and a null are not things a model escapes
    a character into, and a walk that reached every value rather than every
    string would hand a tool a confidence it could no longer compare.
    """
    if isinstance(value, str):
        return with_escapes_resolved(value)

    if isinstance(value, list):
        return [_as_written(item) for item in value]

    if isinstance(value, dict):
        return {name: _as_written(item) for name, item in value.items()}

    return value


def _with_parameters_recovered(offer: ToolDefinition | None,
                               tool: str,
                               asked_for: dict[str, Any]) -> dict[str, Any]:
    """One request's arguments, with one written in tag form inside another
    given back to the argument it names.

    A real answer, five Code-Fix submissions across two paid runs and every one
    the same: the model closes the prose with `</explanation>`, opens
    `<parameter name="files">`, and writes the whole patch as JSON inside the
    explanation string - while the `files` argument that arrives properly
    holds a phrase pointing at it. Tool arguments in this model's own call
    syntax, in the middle of a JSON one. Nothing was lost and nothing was wrong
    with the fix; what it cost was the run, resubmitting an answer written
    correctly the first time, or worse, a pointer like `(see above)` written to
    a branch as a module.

    Repaired rather than refused: the wrapping was wrong and the answer was
    not. Here rather than in the agent that met it, because the syntax is this
    vendor's model's and any agent's argument can carry it.

    Given back only where all of these hold, because anything less turns prose
    that mentions a tag into a call nobody made:
    - the offered tool declares the name the tag gives, and declares it an
      array or an object - a value a model writes as JSON at all;
    - what follows the tag decodes as that type, so a JSON object written where
      the tool takes a list leaves a readable list alone;
    - the tag comes straight after a closing tag - of the argument it was in,
      or of an earlier parameter written the same way - which is how the slip
      reads every time it has been seen. A tag opened mid-sentence is something
      the prose says.
    Every tag in an argument is tried, in order, so an earlier tag for some
    other parameter does not hide the one that carries the value; the first
    that holds is given back. Its value replaces what arrived under that name
    rather than joining it: the two describe the same thing, and the one in the
    tag is the one the model elided. The argument it was written inside keeps
    everything before that tag, less the closing tag of its own name.

    Untouched where nothing holds - which is not the rare case it reads as: a
    patch written into prose carries the files' own newlines, so it is often
    not JSON at all. What arrived is then what the agent reads, and its own
    checks are what catch it.

    Said at WARNING each time it is made, naming the tool, the argument given
    back and the one it was written inside. The repaired call is what the
    transcript echoes and the replay log keeps, so nothing else shows the model
    slipped - and a model that starts slipping more often is worth seeing.
    """
    if offer is None:
        return asked_for

    for name, value in asked_for.items():
        if not isinstance(value, str):
            continue

        for opens in _every_opening_in(value):
            other, named, written = value[opens + len(_A_PARAMETER_OPENS):].partition(
                _ITS_NAME_ENDS
            )
            before = value[:opens]

            if not named or other == name or not _A_CLOSING_TAG_ENDS_IT.search(before):
                continue

            recovered = _a_value_of_its_declared_type(offer, other, written)

            if recovered is None:
                continue

            _logger.warning("tool argument recovered from tag form",
                            extra={"tool": tool, "argument": other, "written_inside": name})

            return {
                **asked_for,
                name: before.strip().removesuffix(f"</{name}>").strip(),
                other: recovered
            }

    return asked_for


def _every_opening_in(value: str) -> list[int]:
    """Where each parameter's opening tag starts in `value`, in order."""
    found: list[int] = []
    at = value.find(_A_PARAMETER_OPENS)

    while at != -1:
        found.append(at)
        at = value.find(_A_PARAMETER_OPENS, at + 1)

    return found


def _a_value_of_its_declared_type(offer: ToolDefinition, argument: str, written: str) -> Any:
    """The value written at the start of `written`, where `offer` declares
    `argument` an array or an object and that is what it decodes as - or `None`.

    Trailing text after it is tolerated, which is what `raw_decode` buys: a
    model that closed the tag, or wrote another paragraph after it, still
    wrote the value.
    """
    declared = offer.properties.get(argument, {}).get(TYPE_KEY)
    decoded_as = _DECODED_AS.get(declared) if isinstance(declared, str) else None

    if decoded_as is None:
        return None

    try:
        decoded, _ = json.JSONDecoder().raw_decode(written.strip())
    except ValueError:
        return None

    return decoded if isinstance(decoded, decoded_as) else None


def _a_message_for(exchange: Ask | Turn | ToolResults) -> MessageParam:
    """One entry of a transcript, as the one message it becomes.

    One message per entry, never more: `ToolResults` already holds every
    result of a turn, so the grouping the API requires is carried by the type
    rather than reconstructed here.
    """
    if isinstance(exchange, Ask):
        if exchange.cached:
            # Only a block can carry the mark; an Ask that is not marked stays
            # the plain string it always was, so no request already recorded
            # changes by a byte.
            return {
                ROLE_KEY: USER_ROLE,
                CONTENT_KEY: [TextBlockParam(type=TEXT_TYPE, text=exchange.text,
                                             cache_control=EPHEMERAL_CACHE)],
            }

        return {ROLE_KEY: USER_ROLE, CONTENT_KEY: exchange.text}

    if isinstance(exchange, ToolResults):
        return {
            ROLE_KEY: USER_ROLE,
            CONTENT_KEY: [_a_result_block_for(result) for result in exchange.results],
        }

    if not exchange.tool_calls:
        # A turn of words alone goes back as its words. Sent as its calls -
        # none - it would be a message with nothing in it, which the API
        # refuses; and one with no words either still has to carry something.
        return {
            ROLE_KEY: ASSISTANT_ROLE,
            CONTENT_KEY: [
                TextBlockParam(type=TEXT_TYPE, text=exchange.text or _A_TURN_THAT_SAID_NOTHING)
            ],
        }

    return {
        ROLE_KEY: ASSISTANT_ROLE,
        CONTENT_KEY: [_a_tool_use_block_for(call) for call in exchange.tool_calls],
    }


def _a_result_block_for(result: ToolResult) -> ToolResultBlockParam:
    """What one tool produced, labelled with the call it answers.

    `is_error` is sent only when the tool actually failed. Marking every result
    would have the model treating each log window it retrieved as something to
    recover from.
    """
    block: ToolResultBlockParam = {
        TYPE_FIELD: TOOL_RESULT_TYPE,
        TOOL_USE_ID_KEY: result.call_id,
        CONTENT_KEY: result.content,
    }
    if result.failed:
        block[IS_ERROR_KEY] = True

    return block


def _a_tool_use_block_for(call: ToolCall) -> ToolUseBlockParam:
    """One request the model made, sent back to it as part of its own turn.

    The model's turn has to be replayed for its results to mean anything - a
    result answers a request by id, and an id the conversation never issued
    answers nothing.
    """
    return {
        TYPE_FIELD: TOOL_USE_TYPE,
        ID_KEY: call.id,
        NAME_KEY: call.name,
        INPUT_KEY: call.arguments,
    }


# What the SDK is handed when a `base_url` override means nothing is going to
# authenticate against Anthropic. It is a placeholder, and it says so.
#
# Public and shared with the test that asserts on it, like the cache breakpoint
# above: a second spelling of it there would be a second opinion rather than a
# check.
UNUSED_API_KEY: Final = "not-a-real-key-the-base-url-is-overridden"


def _api_key_for(configured_key: str, base_url: str | None) -> str:
    """The key to give the SDK, which refuses to build a request without one.

    An overridden `base_url` means the requests are not going to Anthropic, so
    there is no key to have and requiring one would put an API key in the way
    of a test that never calls the API. A fresh clone has to be able to run the
    integration suite, and it has no key.

    The override is what makes this safe: with no override the configured key
    is passed through untouched, empty or not, and the SDK's own error is the
    right one to see. This never invents credentials for the real API.
    """
    if base_url is not None and not configured_key:
        return UNUSED_API_KEY
    return configured_key


def an_sdk_for(settings: AnthropicSettings) -> anthropic.Anthropic:
    """The SDK client a provider talks through - the one `a_provider_at` opens,
    or a client's own when handed none: at the address `settings` name, with
    the key it should be given, retrying as many times as `TRANSPORT_RETRIES`
    says.

    Public so a suite can read what a real one is built with - its key, its
    address and its retries - without a request to see them by.

    An empty address means the real API, which is what the SDK does with
    `base_url=None` - passing "" would point it at nothing. Handed `None`, the
    SDK reads `ANTHROPIC_BASE_URL` from the process's environment itself: the
    variable these settings are read from, so a process configured by its
    environment is sent to the same address either way, and only settings built
    otherwise - a suite's - can be overruled by what the shell exports.
    """
    base_url = settings.anthropic_base_url or None

    return anthropic.Anthropic(
        api_key=_api_key_for(settings.anthropic_api_key, base_url),
        base_url=base_url,
        max_retries=TRANSPORT_RETRIES,
    )


def context_window_of(model: str) -> int:
    """How many tokens `model` reads in one request.

    Raises `ValueError` for a model `CONTEXT_WINDOWS` does not hold, naming it:
    a window guessed for a model nobody measured is a bound that holds by luck,
    and a deployment naming a new model learns that as it starts rather than
    when a request is refused mid-incident.
    """
    window = CONTEXT_WINDOWS.get(model)

    if window is None:
        raise ValueError(
            f"[{model}] has no context window known to Argus - add it to "
            f"llm_anthropic's CONTEXT_WINDOWS before configuring it"
        )

    return window


def _the_standing_brief(brief: str) -> list[TextBlockParam]:
    """An agent's standing instructions, as the one block they are sent in.

    A list of blocks rather than the plain string the API also accepts,
    because a breakpoint is a field on a block: sent as a string the words
    would arrive and the marker could not, and the saving this exists for
    would silently be no saving at all.

    One block, and nothing appended to it ever. What makes the prefix worth
    caching is that it is byte-identical across incidents, so anything about
    the incident belongs in `messages` - where it already is.
    """
    return [
        TextBlockParam(type=TEXT_TYPE, text=brief, cache_control=EPHEMERAL_CACHE)
    ]


class AnthropicSettings(AdapterSettings):
    """What it takes to reach Anthropic, and which of its models answers whom.

    Read by the root of each process that builds the provider, from the
    variables a deployment always set. The key and the addresses are the
    provider's reach; the models are names in its catalogue, which no other
    provider would answer to - so a deployment answered by another provider
    configures that provider's names in that provider's settings, while how hard
    each agent is asked to think stays Argus's (`Settings`).
    """

    anthropic_api_key: str = Field(default="")
    # Where the SDK sends its requests. Empty means the real API. Pointing this
    # at the test double is the *only* thing that selects it: the seam sits
    # below the SDK, so the real adapter, the real `messages.parse` and the real
    # schema transform still run.
    anthropic_base_url: str = Field(default="")
    # Where the grounding judge's requests go, which is a stand-in of its own
    # wherever every agent's is one: a replay serves each stand-in's calls in
    # the order they were recorded, and the judge's calls are not the writer's.
    # Empty means the real API, and only where every agent's is the real API
    # too (`for_the_judge` refuses the rest).
    judge_anthropic_base_url: str = Field(default="")

    # Which model answers each agent. Per agent rather than once, because the
    # agents are not the same shape of work (`Settings` says how hard each is
    # asked to think, and why).
    #
    # The investigator's model is unmeasured. Every eval arm meant to compare
    # its models and efforts - Sonnet against Opus, medium against high - asked
    # one configuration: Opus 5 at `high` with no brief. The eval built its
    # client under a policy of its own, naming neither the investigator's model
    # nor its effort, and handed the investigation that conversation, so the
    # investigator's settings and the brief never reached a request, and the
    # effort-cost script did the same. The pooled rows labelled Sonnet or medium
    # are all Opus 5 at `high` with no brief; the scores and token counts they
    # differ by are sampling noise, and medium was never asked.
    #
    # Sonnet stays on price, as a choice rather than a finding: its four rates
    # are half of Opus's. Whether it answers as well, and at which effort, is
    # what the eval can now say, since it asks the configured model, effort and
    # brief.
    investigation_model: str = Field(default=INVESTIGATION_MODEL)
    codefix_model: str = Field(default=MODEL)
    # The shared default: asked to hold about forty rules at once, Sonnet kept a
    # different few of them in each of three re-records of one incident.
    postmortem_model: str = Field(default=MODEL)
    # The grounding judge's: Opus, no weaker than the writer it judges.
    judge_model: str = Field(default=MODEL)
    # The Intent Reader's two calls, each its own. Classifying a message is one
    # short question with five answers; answering a question is prose read
    # from the incident's whole account.
    classifying_model: str = Field(default=QUICK_MODEL)
    answering_model: str = Field(default=ANSWERING_MODEL)

    def for_the_judge(self) -> Self:
        """What it takes for the grounding judge to reach its model: the same
        key, at the judge's own address.

        Refused where every agent is pointed at a stand-in and the judge at
        nothing, since neither default is safe there. The agents' stand-in
        would serve the judge the writer's recordings out of turn, or record
        the judge's calls into the writer's scenario; the real API would spend
        on every write-up judged. Built at a process's start, so a stack
        addressed that way never starts.
        """
        if self.anthropic_base_url and not self.judge_anthropic_base_url:
            raise ValueError(
                f"JUDGE_ANTHROPIC_BASE_URL is empty while ANTHROPIC_BASE_URL is "
                f"{self.anthropic_base_url}: give the grounding judge a stand-in of "
                f"its own, or point every agent at the real API")

        return self.model_copy(update={"anthropic_base_url": self.judge_anthropic_base_url})


@dataclass(frozen=True)
class AnthropicProvider:
    """`ModelProvider` answered by Anthropic, reached where `settings` say.

    What a process's root builds and hands out as the port. It holds where
    the API is and with whose key, and builds a client per policy when asked.
    Nothing about a conversation is shared between two incidents through
    this: each client is handed its transcript turn by turn and keeps none.

    `sdk` is the SDK client every client built talks through: a root's is
    opened by `a_provider_at` and closed when the root lets it go, so one
    connection pool serves every client the provider builds. Handed none, each
    client builds an SDK client of its own, which is for a suite, a script or
    the eval - a process that ends. A test handing one in is its second use,
    when what it checks is the request rather than the answer, or when it needs
    a provider nothing reaches: an SDK that does not retry, over an HTTP client
    whose transport refuses every connection, so the case does not wait on a
    refused connect or a backoff.

    A frozen value, so that two providers built from the same settings are the
    same provider whatever SDK client each holds - which is how a test reads
    off a binding which one an agent was given. Its settings are left out of
    its `repr`, because they carry the key, and a provider printed in a log or
    a failure would print it.
    """

    settings: AnthropicSettings = field(repr=False)
    sdk: anthropic.Anthropic | None = field(default=None, compare=False, repr=False)
    # Whether every client built sends each turn's thinking back: the eval's
    # arm, never a deployment's setting.
    echo_thinking: bool = False

    @property
    def name(self) -> str:
        return GEN_AI_PROVIDER_ANTHROPIC

    def client(self, policy: ModelPolicy, /) -> LLMClient:
        return AnthropicLLMClient(self.settings, policy=policy, client=self.sdk,
                                  echo_thinking=self.echo_thinking)


@contextmanager
def a_provider_at(settings: AnthropicSettings) -> Generator[AnthropicProvider]:
    """The provider a root holds while its process runs, reached where
    `settings` say, and the SDK client it holds closed when it is let go.

    One SDK client, opened here and handed to every client the provider builds,
    so every agent's call goes through one connection pool rather than one each.
    Closed on the way out whether the root stopped or failed: the pool is a
    resource, and a resource with an opener and no closer is the one nobody
    owns.

    Here rather than in a root, so that no root names the SDK: this package is
    the only one that imports it.
    """
    with an_sdk_for(settings) as sdk:
        yield AnthropicProvider(settings, sdk=sdk)


class AnthropicLLMClient:
    """`LLMClient` backed by the real Anthropic Messages API.

    It talks through the SDK client its provider holds, and builds one of its
    own only when handed none - reused either way, since `messages.create` is
    stateless and a per-call client would throw away the connection pool for
    no benefit.
    """

    def __init__(self,
                 settings: AnthropicSettings,
                 policy: ModelPolicy,
                 client: anthropic.Anthropic | None = None,
                 *,
                 now: Callable[[], float] = time.monotonic,
                 wall_clock: Callable[[], float] = time.time,
                 sleep: Callable[[float], None] = time.sleep,
                 jitter: Callable[[], float] = random.random,
                 bounded: Bounded = within_the_time,
                 echo_thinking: bool = False) -> None:
        """Takes the SDK client this talks through, or builds one if handed none.

        `policy` is which model answers and how hard it is asked to think, and
        it is held here rather than taken per call. Which agent this client
        serves is fixed for the whole of an incident while the transcript is
        not, so binding it once keeps the choice out of a seam whose subject
        is a conversation - and leaves a loop holding something that knows of
        no model, no effort and no client, which is the whole point of that
        seam. Required: the model is whoever assembled the agent's to name.

        `client` is the SDK client its provider holds, which a root opened;
        handed none, this builds its own from `settings`. A test handing one
        in is its second use, when what it checks is the request rather than
        the answer - the same need `_api_key_for` already answers from the
        other side.

        The rest are the seams of a call given a time: `now` the monotonic
        clock its deadline is kept on - the agents' budgets' clock - and
        `wall_clock` the one a `retry-after` date is read against, `sleep` the
        wait between retries, `jitter` the draw that shortens it, and `bounded`
        what waits for one attempt no longer than the time left.

        `echo_thinking` is the eval's arm: each turn kept as the model sent
        it and sent back that way, its thoughts with it, and a thought whose
        history changed dropped by the API rather than the request refused.
        """
        self._policy = policy
        self._echo_thinking = echo_thinking
        self._client = client if client is not None else an_sdk_for(settings)
        self._now = now
        self._wall_clock = wall_clock
        self._sleep = sleep
        self._jitter = jitter
        self._bounded = bounded

    def converse(self,
                 transcript: Transcript,
                 tools: list[ToolDefinition],
                 max_tokens: int | None = None,
                 *,
                 within: float | None = None) -> Turn:
        """Takes one turn of a conversation in which the model may ask for tools.

        The only way of asking. It hands the model a transcript and a set of
        tools and gets back whatever it wants to do next - which is usually not
        an answer but a request for evidence.

        The loop above calls this once per turn and owns the transcript.
        Deliberately so: what has been asked and answered is the loop's
        business, and a client that remembered it would make two investigations
        share state through this object.

        Adaptive thinking, at whatever effort this client's agent was
        given: the judgement being asked for is which evidence would settle
        the question, which is exactly what gets worse without reasoning.

        How much room the answer gets comes from the policy unless a caller
        names a figure, and above `LARGEST_UNSTREAMED_ANSWER` the answer is
        streamed. That is not a preference about latency: past that line the
        SDK refuses an ordinary request before sending it, so an agent whose
        answers are whole files has no other way to ask for the room it
        needs. Below the line nothing streams, because nothing gains by it:
        the same message arrives either way, and the simpler request is the
        one whose failures are easier to read.

        A turn that is not a turn raises rather than returning: a refusal, a
        truncated answer, or a pause. The three differ in what to do next, so
        each is its own type, and none of them is a `Turn` a loop could
        mistake for progress.

        `within` is how long the turn may take, retries and all: past it the
        turn is `OutOfTime`, and given none at all it asks nothing.
        """
        offered = [to_tool(tool) for tool in tools]
        room = max_tokens if max_tokens is not None else self._policy.max_output_tokens
        bound_to = self._binding_of(offered) if self._echo_thinking else None

        answer = self._answered(transcript, offered, room, within, bound_to)

        error_type = _STOP_REASON_ERRORS.get(answer.stop_reason or "")
        if error_type is not None:
            # Billed before it is raised, because this is the only place the
            # counts exist. The API reports them on a response this method
            # then declines to return, so a failure raised without them takes
            # what the attempt cost with it - and a turn stopped at its cap
            # cost a whole cap of output.
            raise error_type(
                f"the model did not complete its turn (stop_reason={answer.stop_reason})",
                billed=_what_it_cost(answer)
            )

        return to_turn(answer, tools, bound_to=bound_to)

    def _binding_of(self, offered: list[ToolParam]) -> str:
        """What a thought made under this request is bound to besides the
        messages before it: the system prompt and the tools, the tools as a
        set by name, as the API binds them. A digest, since only whether two
        are the same is ever asked of it."""
        system = _the_standing_brief(self._policy.brief) if self._policy.brief else None
        bound = {SYSTEM_KEY: system,
                 TOOLS_KEY: sorted(offered, key=lambda tool: str(tool[NAME_KEY]))}

        return hashlib.sha256(json.dumps(bound, sort_keys=True).encode("utf-8")).hexdigest()

    def _answered(self,
                  transcript: Transcript,
                  offered: list[ToolParam],
                  room: int,
                  within: float | None,
                  bound_to: str | None = None) -> Message:
        """One response, asked for whichever way this much room allows - and,
        given a time, inside it.

        The two calls take the same arguments and mean the same thing; only
        the transport differs, and `get_final_message` assembles the streamed
        one back into exactly what the other returns. So everything after
        this - the stop reason, the counts, the translation - is written once
        and never learns which way the answer arrived.

        Given no time, the SDK asks as it always has, its retries and timeout
        and all. Given one, the SDK's retries are off and the adapter makes
        them (`_inside_the_time`).
        """
        asked = self._request(transcript, offered, room, bound_to)

        if within is not None:
            return self._inside_the_time(asked, room, within)

        try:
            return _one_attempt(self._client, asked, room)
        except Exception as failed:
            said = _said(failed)

            # Nothing translated: raised as it came, its own cause kept.
            if said is failed:
                raise

            raise said from failed

    def _inside_the_time(self,
                         asked: MessageCreateParamsBase,
                         room: int,
                         within: float) -> Message:
        """One response, in no more than `within` seconds, retries included.

        Each attempt is asked with the time left and the SDK's retries off,
        and waited for no longer than that (`bounded`). A failure is retried as
        the SDK would retry it (`the_wait_before_retrying`), unless the wait
        would end past the deadline. A failure to answer once the deadline has
        passed is `OutOfTime`, but for a rejection, which asking again would only
        repeat; anything else is raised as it came.
        An answer is kept whenever it arrives: it was billed.
        """
        if within <= 0:
            raise OutOfTime("the agent had no time left to ask the model")

        deadline = self._now() + within
        retries_made = 0

        while True:
            left = deadline - self._now()
            client = self._client.with_options(
                max_retries=0, timeout=httpx2.Timeout(left, connect=min(CONNECT_SECONDS, left))
            )

            try:
                return self._bounded(partial(_one_attempt, client, asked, room), left)
            except OutOfTime:
                raise
            except Exception as failed:
                said = _said(failed)

                # Nothing translated: no failure to answer, so neither retried
                # nor out of time - raised as it came, its own cause kept.
                if said is failed:
                    raise

                if isinstance(said, RequestRejected):
                    raise said from failed

                if self._now() >= deadline:
                    raise OutOfTime("the agent's time ran out while the model was asked") \
                        from failed

                wait = (the_wait_before_retrying(failed, retries_made, self._jitter(),
                                                 self._wall_clock())
                        if retries_made < TRANSPORT_RETRIES else None)

                if wait is None:
                    raise said from failed

                if self._now() + wait >= deadline:
                    raise OutOfTime("the agent's time would run out before the model could be "
                                    "asked again") from failed

                self._sleep(wait)
                retries_made += 1

    def _request(self,
                 transcript: Transcript,
                 offered: list[ToolParam],
                 room: int,
                 bound_to: str | None = None) -> MessageCreateParamsBase:
        """Everything one turn asks for, as the arguments both ways take.

        Built once rather than at each call so the two cannot drift: a
        breakpoint or an effort level that reached only the unstreamed path
        would be a difference nothing here declares and only the bill would
        notice.

        Two breakpoints, and they are asked for in different ways because they
        are caching different things. The top-level one rides the end of the
        transcript and saves within one incident. The one on the standing
        brief sits on a block that is identical in every incident this agent
        ever handles - and since `tools` renders before `system`, the prefix it
        closes includes the whole tool list, which is the larger half of the
        saving for an agent carrying many tools.

        The `system` key is absent rather than empty when an agent has nothing
        standing to say. An empty block would still be a breakpoint, and a
        breakpoint on nothing is a write premium charged every incident against
        a prefix no later request can read.
        """
        asked = MessageCreateParamsBase(
            model=self._policy.model,
            max_tokens=room,
            # Asked for at the top level rather than pinned to a block: the API
            # places the breakpoint on the last cacheable block and moves it
            # forward as the transcript grows, which is the shape of this loop -
            # every turn's prefix is the previous turn's entire request. Pinning
            # it would freeze the saving at whatever the first turn sent.
            cache_control=EPHEMERAL_CACHE,
            output_config=OutputConfigParam(effort=EFFORT_ON_THE_WIRE[self._policy.effort]),
            thinking=SUMMARISED_THINKING,
            tools=offered,
            messages=to_messages(transcript, notice_as=a_notice_channel_for(self._policy.model),
                                 echo_under=bound_to),
        )

        if self._policy.brief:
            asked[SYSTEM_KEY] = _the_standing_brief(self._policy.brief)

        # Only where thoughts are sent back: with none sent, nothing is bound,
        # and the field would carry a beta header on every request for nothing.
        if bound_to is not None:
            sent = cast(dict[str, object], asked)
            sent[THINKING_KEY] = {**SUMMARISED_THINKING,
                                  BLOCK_BINDING_KEY: {PREFIX_MISMATCH_BEHAVIOR_KEY: DROP_BLOCK}}
            sent[EXTRA_HEADERS_KEY] = {BETA_HEADER: THINKING_BINDING_BETA}

        # Absent rather than set to the API's default for every other agent:
        # the same meaning, but a different request, and every cached prefix
        # and recording was made of the request as it was.
        if self._policy.one_tool_call_per_turn:
            asked[TOOL_CHOICE_KEY] = AT_MOST_ONE_TOOL_CALL

        return asked

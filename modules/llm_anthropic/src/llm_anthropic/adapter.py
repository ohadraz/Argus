"""The Anthropic-backed `ModelProvider` - the only place Argus talks to a model.

Everything vendor-shaped lives here or beside it. Here: the model id, the
request parameters, and how Argus's reasoning scale is spelled on the wire. In
`translating`: how tool offers are spelled, how a model's own slips into its
native call syntax are repaired, and the translation between a conversation
Argus is holding and the messages the API expects. Callers hold an
`LLMClient` and pass a `Transcript`; a process's root opens an
`AnthropicProvider` (`a_provider_at`) and hands it out as the port, and nothing
else knows that Anthropic exists.

The one seam below this file is `AnthropicSettings.anthropic_base_url`, which points
the SDK somewhere else. That is how the test double is selected, and it is
deliberately the *only* difference between a test run and a real one: the
request parameters below, and the message rendering and the response parsing in
`translating`, all still run.

Its settings are its own, `AnthropicSettings`, read by the root of each
process that builds the provider: the key, where the API is, and which model of
Anthropic's catalogue answers each agent.
"""

from __future__ import annotations

import hashlib
import json
import logging
import random
import threading
import time
from collections.abc import Callable, Generator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field
from functools import partial
from typing import Final, Literal, Self, cast

import anthropic
import httpx2
from agent_runtime import (
    DEFAULT_MAX_OUTPUT_TOKENS,
    AnswerMalformed,
    AnswerTruncated,
    EndingUnknown,
    LLMClient,
    ModelDidNotAnswer,
    ModelPolicy,
    ModelRefused,
    ModelUnavailable,
    OutOfTime,
    Reasoning,
    RequestRejected,
    ToolDefinition,
    Transcript,
    Turn,
    TurnPaused,
)
from anthropic.types import (
    Message,
    OutputConfigParam,
    TextBlockParam,
    ThinkingConfigAdaptiveParam,
    ToolChoiceAutoParam,
    ToolParam,
)
from anthropic.types.message_create_params import MessageCreateParamsBase
from core import (
    AdapterSettings,
    AddressStr,
    Sleep,
    Stopwatch,
    said_in_its_words,
    without_a_password,
)
from pydantic import Field, field_validator

from llm_anthropic.bounding import within_the_time
from llm_anthropic.retrying import ERROR_KEY, is_the_spend_cap, the_wait_before_retrying
from llm_anthropic.translating import (
    EPHEMERAL_CACHE,
    NAME_KEY,
    TEXT_TYPE,
    a_notice_channel_for,
    to_messages,
    to_tool,
    to_turn,
    what_it_cost,
)

logger = logging.getLogger(__name__)

# Which provider answered, as OTel's GenAI conventions spell Anthropic for the
# `gen_ai.provider.name` attribute (`core.telemetry`). Here, with the provider,
# because only the adapter knows which provider it is.
GEN_AI_PROVIDER_ANTHROPIC: Final = "anthropic"

# What an agent held to one tool call per turn asks for. `auto` rather than a
# forced choice, which the current models refuse outright; with parallel use
# off it lets the model call one tool or none, never two.
AUTO_TOOL_CHOICE: Final = "auto"
AT_MOST_ONE_TOOL_CALL: Final[ToolChoiceAutoParam] = ToolChoiceAutoParam(
    type=AUTO_TOOL_CHOICE, disable_parallel_tool_use=True
)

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
# `context_window_of`, which refuses a model not held here, and which
# `AnthropicSettings` asks of every model it names; the worker's root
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
# `translating` declares: these are Anthropic's spellings, and a second copy in
# a test would be a second opinion about a third party.
EFFORT_ON_THE_WIRE: Final[Mapping[Reasoning, AnthropicEffort]] = {
    Reasoning.LOW: "low",
    Reasoning.MEDIUM: "medium",
    Reasoning.HIGH: "high",
    Reasoning.HIGHER: "xhigh",
    Reasoning.HIGHEST: "max"
}

# The route a turn is asked on, as Anthropic spells it. The SDK asks it unaided;
# named for the suites that ask it or answer it by hand.
MESSAGES_PATH: Final = "/v1/messages"

# The request's fields this module writes by key rather than by keyword.
SYSTEM_KEY: Final = "system"
CACHE_CONTROL_KEY: Final = "cache_control"
TOOL_CHOICE_KEY: Final = "tool_choice"

# And the rest of a request's and an answer's words that a file reading or
# writing Anthropic's bodies outside this module spells - the e2e framework, the
# scripts over the recordings, the contract suite's raw request. This module
# sets them by keyword or reads them by attribute, so they are declared here for
# those files alone: one declaration of each word, beside the request's others;
# a message's and its blocks' are `translating`'s.
MODEL_KEY: Final = "model"
MAX_TOKENS_KEY: Final = "max_tokens"
STREAM_KEY: Final = "stream"
TOOLS_KEY: Final = "tools"
MESSAGES_KEY: Final = "messages"
STOP_REASON_KEY: Final = "stop_reason"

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
TRANSPORT_RETRIES: Final = 2

# The SDK's own bound on making a connection (`DEFAULT_TIMEOUT`), kept for an
# attempt given a time: the time left bounds the rest, and a hung connect still
# fails in seconds and is retried, as it is without one.
CONNECT_SECONDS: Final = 5.0

# What waits for one attempt no longer than the time left (`within_the_time`),
# a seam so a test decides an overrun without waiting one out.
type Bounded = Callable[[Callable[[threading.Event], Message], float], Message]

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
# breakpoint (`EPHEMERAL_CACHE`), and whole rather than by field: a request
# that quietly stopped asking would otherwise pass a test checking the one part
# of it somebody remembered to look at.
SUMMARISED_THINKING: Final = ThinkingConfigAdaptiveParam(
    type="adaptive", display="summarized"
)

# How a request asks for a thought whose history changed to be dropped rather
# than refused, and the beta that lets it ask: sent only by a client that sends
# thinking back. Anthropic's spellings, from its reference - public and shared
# with the tests that assert on them, like `EFFORT_ON_THE_WIRE`: a second copy
# in a test would be a second opinion about a third party.
BLOCK_BINDING_KEY: Final = "block_binding"
PREFIX_MISMATCH_BEHAVIOR_KEY: Final = "prefix_mismatch_behavior"
DROP_BLOCK: Final = "drop_block"
THINKING_BINDING_BETA: Final = "thinking-binding-controls-2026-08-01"
BETA_HEADER: Final = "anthropic-beta"
EXTRA_HEADERS_KEY: Final = "extra_headers"
THINKING_KEY: Final = "thinking"

# Named for the field rather than left as bare keys, like the vocabulary
# `translating` declares: these are Anthropic's spellings of how a turn ended,
# and a test restating one would be a second opinion about a third party.
# `Final` for the same reason as the rest - the SDK types `stop_reason` as a
# `Literal`.
END_TURN_STOP_REASON: Final = "end_turn"
TOOL_USE_STOP_REASON: Final = "tool_use"
REFUSAL_STOP_REASON: Final = "refusal"
TRUNCATED_STOP_REASON: Final = "max_tokens"
PAUSED_STOP_REASON: Final = "pause_turn"
STOP_SEQUENCE_STOP_REASON: Final = "stop_sequence"
CONTEXT_WINDOW_STOP_REASON: Final = "model_context_window_exceeded"
# Only a 5.6 model answers with this one, and the SDK's own type does not list
# it yet: Anthropic's reference for the Messages API does.
SCHEMA_FAILED_STOP_REASON: Final = "schema_enforcement_failed"

# The stop reasons of a turn that finished, and the whole of them: any other is
# no answer, one added by Anthropic after this was written included.
_FINISHED: Final = frozenset({END_TURN_STOP_REASON, TOOL_USE_STOP_REASON,
                              STOP_SEQUENCE_STOP_REASON})

# The stop reasons known to mean the model did not finish its turn. Each is its
# own type because they differ in what to do next; one in neither list is
# `EndingUnknown`. A refusal is not here, since it says more than its reason.
_STOP_REASON_ERRORS: Final[Mapping[str, type[ModelDidNotAnswer]]] = {
    TRUNCATED_STOP_REASON: AnswerTruncated,
    CONTEXT_WINDOW_STOP_REASON: AnswerTruncated,
    SCHEMA_FAILED_STOP_REASON: AnswerMalformed,
    PAUSED_STOP_REASON: TurnPaused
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


def _why_it_is_no_answer(answer: Message) -> ModelDidNotAnswer:
    """The failure a turn that did not finish is raised as.

    Billed as it is built, because this is the only place the counts exist. The
    API reports them on a response that is then never returned, so a failure
    raised without them takes what the attempt cost with it - and a turn stopped
    at its cap cost a whole cap of output."""
    said = f"the model did not complete its turn (stop_reason={answer.stop_reason})"
    billed = what_it_cost(answer)

    if answer.stop_reason == REFUSAL_STOP_REASON:
        return ModelRefused(
            said, billed=billed,
            category=answer.stop_details.category if answer.stop_details is not None else None
        )

    return _STOP_REASON_ERRORS.get(answer.stop_reason or "", EndingUnknown)(said, billed=billed)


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


# What the SDK is handed when a `base_url` override means nothing is going to
# authenticate against Anthropic. It is a placeholder, and it says so.
#
# Public and shared with the test that asserts on it, like the cache breakpoint
# (`EPHEMERAL_CACHE`): a second spelling of it there would be a second opinion
# rather than a check.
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
        max_retries=TRANSPORT_RETRIES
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
    each agent is asked to think stays Argus's, declared by each agent's package
    (`InvestigationSettings`, `FixSettings` and the rest).

    A model `CONTEXT_WINDOWS` does not hold is refused, whichever agent it answers.
    """

    anthropic_api_key: str = Field(default="")
    # Where the SDK sends its requests. Empty means the real API. Pointing this
    # at the test double is the *only* thing that selects it: the seam sits
    # below the SDK, so the real adapter and the SDK's own client still run.
    anthropic_base_url: AddressStr = Field(default="")
    # Where the grounding judge's requests go, which is a stand-in of its own
    # wherever every agent's is one: a replay serves each stand-in's calls in
    # the order they were recorded, and the grounding judge's calls are not the
    # writer's. Empty means the real API, and only where every agent's is the
    # real API too (`for_the_grounding_judge` refuses the rest). The grounding
    # judge's alone: Code-Fix's explanation judge is answered where every agent
    # is, in the incident's own series.
    grounding_judge_anthropic_base_url: AddressStr = Field(default="")

    # Which model answers each agent. Per agent rather than once, because the
    # agents are not the same shape of work (each agent's own settings say how
    # hard it is asked to think, and why).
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
    # Both judges': Opus, no weaker than the writer each judges.
    judge_model: str = Field(default=MODEL)
    # The Intent Reader's two calls, each its own. Classifying a message is one
    # short question with five answers; answering a question is prose read
    # from the incident's whole account.
    classifying_model: str = Field(default=QUICK_MODEL)
    answering_model: str = Field(default=ANSWERING_MODEL)

    @field_validator("investigation_model", "codefix_model", "postmortem_model", "judge_model",
                     "classifying_model", "answering_model")
    @classmethod
    def _a_model_with_a_known_window(cls, model: str) -> str:
        """The model as it was named, where its window is known. A misspelt one is
        refused as the process starts, and not by the first incident that asks it."""
        context_window_of(model)

        return model

    def for_the_grounding_judge(self) -> Self:
        """What it takes for the grounding judge to reach its model: the same
        key, at the grounding judge's own address.

        Refused where every agent is pointed at a stand-in and the grounding
        judge at nothing, since neither default is safe there. The agents'
        stand-in would serve the grounding judge the writer's recordings out of
        turn, or record the grounding judge's calls into the writer's scenario;
        the real API would spend on every write-up judged. Built at a process's
        start, so a stack addressed that way never starts.
        """
        if self.anthropic_base_url and not self.grounding_judge_anthropic_base_url:
            the_agents = without_a_password(self.anthropic_base_url,
                                            configured_in="ANTHROPIC_BASE_URL")

            raise ValueError(
                f"GROUNDING_JUDGE_ANTHROPIC_BASE_URL is empty while ANTHROPIC_BASE_URL is "
                f"{the_agents}: give the grounding judge a stand-in of "
                f"its own, or point every agent at the real API")

        return self.model_copy(update={"anthropic_base_url":
                                       self.grounding_judge_anthropic_base_url})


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
    same provider whatever SDK client each holds - which is how a test tells
    which one a root opened. Its settings are left out of its `repr`, because
    they carry the key, and a provider printed in a log or a failure would
    print it.
    """

    settings: AnthropicSettings = field(repr=False)
    sdk: anthropic.Anthropic | None = field(default=None, compare=False, repr=False)
    # Whether every client built sends each turn's thinking back: the eval's
    # arm, never a deployment's setting. Measured on 2026-12-05 and not adopted:
    # both arms scored the same on every case. The code stays because a longer
    # walk was not measured (spec §17, where the measurement is).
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
                 now: Stopwatch = time.monotonic,
                 wall_clock: Callable[[], float] = time.time,
                 sleep: Sleep = time.sleep,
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

        How much room the answer gets comes from the policy, and above
        `LARGEST_UNSTREAMED_ANSWER` the answer is streamed. That is not a
        preference about latency: past that line the SDK refuses an ordinary
        request before sending it, so an agent whose answers are whole files
        has no other way to ask for the room it needs. Below the line nothing
        streams, because nothing gains by it: the same message arrives either
        way, and the simpler request is the one whose failures are easier to
        read.

        A turn that is not a turn raises rather than returning: a refusal, an
        answer cut short or outside its schema, a pause, or an ending not known
        here. They differ in what to do next, so each is its own type, and none
        of them is a `Turn` a loop could mistake for progress.

        `within` is how long the turn may take, retries and all: past it the
        turn is `OutOfTime`, and given none at all it asks nothing.
        """
        offered = [to_tool(tool) for tool in tools]
        room = self._policy.max_output_tokens
        bound_to = self._binding_of(offered) if self._echo_thinking else None

        answer = self._answered(transcript, offered, room, within, bound_to)

        if answer.stop_reason not in _FINISHED:
            raise _why_it_is_no_answer(answer)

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

                logger.warning("model did not answer, asking again", extra={
                    "model": self._policy.model,
                    "failure": said_in_its_words(said),
                    "wait_seconds": wait,
                    "tries_left": TRANSPORT_RETRIES - retries_made
                })
                self._sleep(wait)
                retries_made += 1

                # Asked again after the pause, which may take longer than it was told to.
                if self._now() >= deadline:
                    raise OutOfTime("the agent's time ran out before the model could be asked "
                                    "again") from failed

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

        An agent asked once sends the second alone. The first is a write at a
        quarter over the input rate for a next turn to read back, and it has
        no next turn.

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
                                 echo_under=bound_to)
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

        # Taken off rather than never put on, so every other agent's request is
        # built as it was.
        if self._policy.asked_once:
            del asked[CACHE_CONTROL_KEY]

        # Absent rather than set to the API's default for every other agent:
        # the same meaning, but a different request, and every cached prefix
        # and recording was made of the request as it was.
        if self._policy.one_tool_call_per_turn:
            asked[TOOL_CHOICE_KEY] = AT_MOST_ONE_TOOL_CALL

        return asked

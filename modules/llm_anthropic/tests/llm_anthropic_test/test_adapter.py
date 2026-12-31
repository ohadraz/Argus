"""The Anthropic adapter: the provider, its settings and the client that asks.

What `adapter.py` holds: the settings, the provider, each model's context
window, and the client - what a request carries (the model, how hard it thinks
and the room it answers in, the standing brief, the cache breakpoints, the
thinking asked for and sent back, a notice and a single tool call) and what a
call that failed, ran out of time or did not answer comes back as. What it
imports has tests of its own: the translations in `test_translating.py`, and
the two pieces of arithmetic a bounded call is made of in `test_retrying.py`
and `test_bounding.py`.

Each section opens with what it guards and why. Nothing here leaves the
machine: the API is a stand-in - a mock of the SDK's client, or a server
listening on this machine - so no case costs a token or needs a key.
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable, Generator, Iterator
from contextlib import AbstractContextManager, contextmanager
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Final, get_args, override
from unittest.mock import MagicMock, Mock, call

import anthropic
import httpx2
import pytest
from agent_runtime import (
    DEFAULT_MAX_OUTPUT_TOKENS,
    AnswerMalformed,
    AnswerTruncated,
    Ask,
    EndingUnknown,
    ModelDidNotAnswer,
    ModelPolicy,
    ModelRefused,
    ModelUnavailable,
    OutOfTime,
    Reasoning,
    RequestRejected,
    ToolDefinition,
    Turn,
    TurnPaused,
    build_llm_client,
)
from anthropic.lib.streaming import MessageStream, MessageStreamManager
from anthropic.resources import Messages
from anthropic.types import Message, RefusalStopDetails, TextBlock, ThinkingBlock
from argus_testkit import (
    Assertion,
    Scenario,
    all_of,
    an_error_was_raised,
    as_handed,
    attempting,
    one_record_was_logged,
    the_answer_was,
    the_error_left_out,
    the_error_mentioned,
)
from llm_anthropic import (
    API_ERROR_TYPE,
    ASSISTANT_ROLE,
    AT_MOST_ONE_TOOL_CALL,
    BETA_HEADER,
    BLOCK_BINDING_KEY,
    CONTENT_KEY,
    CONTEXT_WINDOW_STOP_REASON,
    DETAILS_KEY,
    DROP_BLOCK,
    EFFORT_ON_THE_WIRE,
    END_TURN_STOP_REASON,
    EPHEMERAL_CACHE,
    ERROR_CODE_KEY,
    ERROR_KEY,
    EXTRA_HEADERS_KEY,
    GEN_AI_PROVIDER_ANTHROPIC,
    LARGEST_UNSTREAMED_ANSWER,
    MAX_TOKENS_KEY,
    MESSAGES_KEY,
    MESSAGES_PATH,
    MODEL,
    MODEL_KEY,
    OVERLOADED_ERROR_TYPE,
    PAUSED_STOP_REASON,
    PREFIX_MISMATCH_BEHAVIOR_KEY,
    RATE_LIMIT_ERROR_TYPE,
    REFUSAL_STOP_REASON,
    RETRY_AFTER_HEADER,
    ROLE_KEY,
    SCHEMA_FAILED_STOP_REASON,
    SPEND_CAP_ERROR_CODE,
    STOP_SEQUENCE_STOP_REASON,
    SUMMARISED_THINKING,
    SYSTEM_KEY,
    SYSTEM_ROLE,
    TAKE_A_SYSTEM_MESSAGE,
    TEXT_KEY,
    TEXT_TYPE,
    THINKING_BINDING_BETA,
    THINKING_KEY,
    THINKING_TYPE,
    TIMEOUT_ERROR_TYPE,
    TOOL_CHOICE_KEY,
    TOOL_RESULT_TYPE,
    TOOL_USE_ID_KEY,
    TOOL_USE_STOP_REASON,
    TRANSPORT_RETRIES,
    TRUNCATED_STOP_REASON,
    TYPE_FIELD,
    UNUSED_API_KEY,
    USER_ROLE,
    AnthropicEffort,
    AnthropicLLMClient,
    AnthropicProvider,
    AnthropicSettings,
    a_provider_at,
    an_sdk_for,
    context_window_of,
)

from llm_anthropic_test.framework.anthropic_world import (
    CACHE_CONTROL_KEY,
    EFFORT_KEY,
    INVALID_REQUEST_ERROR_TYPE,
    OUTPUT_CONFIG_KEY,
    a_message_as_anthropic_writes,
    a_message_of,
    an_error_as_anthropic_writes,
)
from llm_anthropic_test.framework.assertions import raised_as_it_came, the_vendor_was_asked_for
from llm_anthropic_test.framework.builders import a_result_then_a_notice, a_tool_on_offer
from llm_anthropic_test.framework.llm import (
    a_policy_naming_the_adapters_model,
    an_api_that_answers,
    settings_that_reach_no_api,
)

# What more than one section below reads. What a turn is asked, and the
# tokens an answer is counted in, where neither is the subject.
DONT_CARE_ASKED: Final = "dont care what was asked"
DONT_CARE_TOKENS: Final = 1
SOME_KEY = "some-key"
# No address: the SDK's own, which is the real API.
THE_REAL_API = ""
# A model that is not the adapter's own `MODEL`, so a request naming it was
# asked for it by the policy and could have had it from nowhere else.
SOME_OTHER_MODEL: Final = "claude-haiku-4-5"
# An effort that is not the policy's default, `Reasoning.HIGH`, so a request
# carrying it was asked for it by the policy and could have had it from nowhere
# else.
SOME_OTHER_EFFORT: Final = Reasoning.HIGHER
DONT_CARE_REQUEST = httpx2.Request("POST", f"https://api.invalid{MESSAGES_PATH}")


def _what_was_raised_by(client: AnthropicLLMClient,
                        *, within: float | None = None) -> Exception | None:
    """Runs the turn and hands back whatever came out of it - returned rather
    than allowed to escape, so what was raised can be read. Given `within`
    seconds where asked."""
    try:
        client.converse([Ask(text=DONT_CARE_ASKED)], [a_tool_on_offer()], within=within)
    except Exception as error:
        return error

    return None


def _raised_as(kind: type[Exception]) -> Assertion[Exception | None]:
    def assertion(raised: Exception | None) -> bool:
        if not isinstance(raised, kind):
            raise AssertionError(f"Expected the call to raise [{kind.__name__}], got "
                                 f"[{raised!r}].")

        return True

    return assertion


def _the_request_named(api: Mock, field: str, expected: object) -> Assertion[Turn]:
    def assertion(_: Turn) -> bool:
        asked = api.messages.create.call_args.kwargs.get(field)

        if asked != expected:
            raise AssertionError(f"Expected the request's [{field}] to be [{expected}], "
                                 f"got [{asked}].")

        return True

    return assertion


# ---------------------------------------------------------------------------
# The settings: what it takes to reach Anthropic
# ---------------------------------------------------------------------------
#
# What it takes to reach Anthropic, as the provider's own settings say it.
#
# The one rule across them is the grounding judge's address. A replay answers each
# stand-in's calls in the order they were recorded, so the judge is reached at a
# stand-in of its own wherever every agent is - and refused one where every agent
# has a stand-in and it has none, since neither default is safe there.


SOME_STAND_IN = "http://every-agent.example"
SOME_STAND_IN_FOR_THE_GROUNDING_JUDGE = "http://the-judge.example"
# The grounding judge's address as an operator sets it, in the environment.
THE_GROUNDING_JUDGE_S_ADDRESS_SETTING: Final = "GROUNDING_JUDGE_ANTHROPIC_BASE_URL"


@pytest.mark.unit
def test_the_grounding_judge_is_reached_at_its_own_address_where_one_is_set() -> None:
    # Its own, so a replay can answer the writer from one stand-in and the
    # judge from another, each in the order its own calls were recorded.
    Scenario() \
        .given(
            some_settings := as_handed(AnthropicSettings)(
                anthropic_api_key=SOME_KEY,
                anthropic_base_url=SOME_STAND_IN,
                grounding_judge_anthropic_base_url=SOME_STAND_IN_FOR_THE_GROUNDING_JUDGE)
        ) \
        .when(
            lambda: some_settings.for_the_grounding_judge()
        ) \
        .then(
            _reaches(SOME_KEY, SOME_STAND_IN_FOR_THE_GROUNDING_JUDGE)
        )


@pytest.mark.unit
def test_the_grounding_judge_reaches_the_real_api_where_every_agent_does() -> None:
    Scenario() \
        .given(
            some_settings := as_handed(AnthropicSettings)(anthropic_api_key=SOME_KEY,
                                                          anthropic_base_url=THE_REAL_API,
                                                          grounding_judge_anthropic_base_url=THE_REAL_API)
        ) \
        .when(
            lambda: some_settings.for_the_grounding_judge()
        ) \
        .then(
            _reaches(SOME_KEY, THE_REAL_API)
        )


@pytest.mark.unit
def test_a_grounding_judge_with_no_address_where_every_agent_has_a_stand_in_is_refused() -> None:
    # Neither default is safe. The writer's stand-in would serve the judge the
    # writer's recordings out of turn, or record the judge's calls into the
    # writer's scenario; the real API would spend on every write-up judged.
    Scenario() \
        .given(
            some_settings := as_handed(AnthropicSettings)(anthropic_api_key=SOME_KEY,
                                                          anthropic_base_url=SOME_STAND_IN,
                                                          grounding_judge_anthropic_base_url=THE_REAL_API)
        ) \
        .when(
            attempting(lambda: some_settings.for_the_grounding_judge())
        ) \
        .then(
            all_of(
                an_error_was_raised(ValueError),
                the_error_mentioned(THE_GROUNDING_JUDGE_S_ADDRESS_SETTING)
            )
        )


@pytest.mark.unit
def test_a_grounding_judge_refused_is_told_of_the_stand_in_without_its_password() -> None:
    some_password = "kuki-password"

    Scenario() \
        .given(
            some_settings := as_handed(AnthropicSettings)(
                anthropic_api_key=SOME_KEY,
                anthropic_base_url=f"http://bobi:{some_password}@every-agent.example",
                grounding_judge_anthropic_base_url=THE_REAL_API)
        ) \
        .when(
            attempting(lambda: some_settings.for_the_grounding_judge())
        ) \
        .then(
            all_of(
                the_error_mentioned("http://every-agent.example"),
                the_error_left_out(some_password)
            )
        )


def _reaches(key: str, address: str) -> Assertion[AnthropicSettings]:
    """That the settings reach the model at `address`, under `key`."""
    def assertion(reached: AnthropicSettings) -> bool:
        if (reached.anthropic_api_key, reached.anthropic_base_url) != (key, address):
            raise AssertionError(
                f"Expected the grounding judge to reach [{address}] with the agents' key [{key}], "
                f"got [{reached.anthropic_base_url}] with [{reached.anthropic_api_key}]."
            )

        return True

    return assertion


# ---------------------------------------------------------------------------
# The provider a process's wiring hands out
# ---------------------------------------------------------------------------
#
# Anthropic, as the provider a process's wiring hands out.
#
# What the port asks of a provider is two things - a name telemetry calls it by,
# and a client per policy - and what this section pins is that the second is built
# the way the factory always built one: under the policy it was asked for, over
# the SDK client the provider holds. And that the provider a root opens holds one
# SDK client, built from its settings, which is closed when the root lets it go.
# The client's own behaviour is the later sections'.


SOME_ADDRESS: Final = "http://127.0.0.1:8091"


@pytest.mark.unit
def test_the_provider_is_named_as_telemetry_names_anthropic() -> None:
    # The span every call is timed under names who answered. A provider that
    # named itself anything else would split one vendor's calls across two
    # names on every dashboard that groups by it.
    Scenario() \
        .given(
            a_provider := AnthropicProvider(settings_that_reach_no_api())
        ) \
        .when(
            lambda: a_provider.name
        ) \
        .then(
            the_answer_was(GEN_AI_PROVIDER_ANTHROPIC)
        )


@pytest.mark.unit
def test_a_client_the_provider_builds_asks_under_the_policy_it_was_given() -> None:
    # One provider serves every agent of a process, and each agent asks for its
    # own model and effort. A client built under any policy but the one asked
    # for would answer as the wrong agent, in the right shape.
    an_api = an_api_that_answers()
    some_policy = ModelPolicy(model=SOME_OTHER_MODEL, effort=SOME_OTHER_EFFORT)
    dont_care_transcript = [Ask(text=DONT_CARE_ASKED)]

    Scenario() \
        .given(
            a_provider := AnthropicProvider(settings_that_reach_no_api(), sdk=an_api)
        ) \
        .when(
            lambda: a_provider.client(some_policy).converse(dont_care_transcript,
                                                            [a_tool_on_offer()])
        ) \
        .then(
            all_of(
                _the_request_named(an_api, MODEL_KEY, some_policy.model),
                _the_request_named(an_api, OUTPUT_CONFIG_KEY,
                                   {EFFORT_KEY: EFFORT_ON_THE_WIRE[some_policy.effort]})
            )
        )


@pytest.mark.unit
def test_two_providers_reached_the_same_way_are_the_same_provider() -> None:
    # A value, so a binding can be read for which provider it was given - the
    # grounding judge's at its own address, the agents' at theirs - without a client
    # ever being built to find out.
    Scenario() \
        .given(
            a_provider := AnthropicProvider(settings_that_reach_no_api())
        ) \
        .when(
            lambda: a_provider == AnthropicProvider(settings_that_reach_no_api())
        ) \
        .then(
            the_answer_was(expected=True)
        )


@pytest.mark.unit
def test_providers_differing_only_in_the_sdk_they_hold_are_the_same_provider() -> None:
    # A root hands its provider an SDK client of its own, so a test asking a
    # binding which provider it was given builds one holding none - and must
    # still find the root's.
    Scenario() \
        .given(
            a_provider := AnthropicProvider(settings_that_reach_no_api(),
                                            sdk=an_api_that_answers())
        ) \
        .when(
            lambda: a_provider == AnthropicProvider(settings_that_reach_no_api())
        ) \
        .then(
            the_answer_was(expected=True)
        )


@pytest.mark.unit
def test_a_provider_a_root_opens_talks_through_an_sdk_built_from_its_settings() -> None:
    # The one SDK client every client of the provider is handed, so the key and
    # the address it was built with are every agent's.
    Scenario() \
        .given(
            a_provider_a_root_opens := a_provider_at(as_handed(AnthropicSettings)(
                anthropic_api_key=SOME_KEY, anthropic_base_url=SOME_ADDRESS))
        ) \
        .when(
            lambda: _the_sdk_held_by(a_provider_a_root_opens)
        ) \
        .then(
            _built_with(api_key=SOME_KEY, base_url=SOME_ADDRESS)
        )


@pytest.mark.unit
@pytest.mark.parametrize("failing", [
    pytest.param(False, id="the-root-stopped"),
    pytest.param(True, id="the-root-failed")
])
def test_the_sdk_a_provider_holds_is_closed_when_the_root_lets_it_go(*, failing: bool) -> None:
    # Its connection pool is a resource the process holds, so it is closed on
    # the way out however the process got there.
    Scenario() \
        .given(
            a_provider_a_root_opens := a_provider_at(settings_that_reach_no_api())
        ) \
        .when(
            lambda: _the_sdk_held_by(a_provider_a_root_opens, failing=failing)
        ) \
        .then(
            _closed()
        )


@pytest.mark.unit
@pytest.mark.parametrize(("configured_key", "expected"), [
    pytest.param("", UNUSED_API_KEY, id="no-key-is-the-placeholder"),
    pytest.param(SOME_KEY, SOME_KEY, id="a-key-is-the-key")
])
def test_an_sdk_sent_elsewhere_than_anthropic_is_built_there_with_a_key_it_can_send(
    configured_key: str, expected: str
) -> None:
    # A fresh clone has no key and runs every suite against a stand-in: the SDK
    # refuses to build a request with none, so it is handed a placeholder that
    # says what it is - and never one for the real API.
    Scenario() \
        .given(some_settings := as_handed(AnthropicSettings)(anthropic_api_key=configured_key,
                                                             anthropic_base_url=SOME_ADDRESS)) \
        .when(lambda: an_sdk_for(some_settings)) \
        .then(_built_with(api_key=expected, base_url=SOME_ADDRESS))


@pytest.mark.unit
@pytest.mark.parametrize("configured_key", [
    pytest.param("", id="no-key"),
    pytest.param(SOME_KEY, id="a-key")
])
def test_an_sdk_sent_to_anthropic_is_handed_the_configured_key_as_it_is(
    configured_key: str
) -> None:
    # Empty included: the SDK's own complaint about a missing key is the right
    # one to see, and an explicit key - "" too - keeps it from reading one out
    # of the environment. The address is not read: handed none, the SDK reads
    # `ANTHROPIC_BASE_URL` from whatever the shell exports.
    Scenario() \
        .given(some_settings := as_handed(AnthropicSettings)(anthropic_api_key=configured_key,
                                                             anthropic_base_url=THE_REAL_API)) \
        .when(lambda: an_sdk_for(some_settings)) \
        .then(_built_with(api_key=configured_key))


@pytest.mark.unit
def test_an_sdk_retries_as_many_times_as_argus_chose() -> None:
    # Two is also the SDK's own default, so this cannot tell the two apart
    # today; it fails when the argument is dropped and the default moves, which
    # is the change `TRANSPORT_RETRIES` is named to keep from passing unseen.
    Scenario() \
        .given(dont_care_settings := settings_that_reach_no_api()) \
        .when(lambda: an_sdk_for(dont_care_settings).max_retries) \
        .then(the_answer_was(TRANSPORT_RETRIES))


class _TheRootFailed(Exception):
    """Raised inside the provider's hold, as a process that dies holding it."""


def _the_sdk_held_by(opened: AbstractContextManager[AnthropicProvider],
                     *, failing: bool = False) -> anthropic.Anthropic | None:
    """The SDK client the provider `opened` held, once it was let go - after a
    failure inside the hold when `failing`."""
    held = None

    try:
        with opened as provider:
            held = provider.sdk

            if failing:
                raise _TheRootFailed()
    except _TheRootFailed:
        pass

    return held


def _closed() -> Assertion[anthropic.Anthropic | None]:
    def assertion(sdk: anthropic.Anthropic | None) -> bool:
        if sdk is None:
            raise AssertionError("Expected the provider to hold an SDK client, and it held "
                                 "none.")

        if not sdk.is_closed():
            raise AssertionError("Expected the SDK client closed once the provider was let "
                                 "go, and it was still open.")

        return True

    return assertion


def _built_with(api_key: str,
                base_url: str | None = None) -> Assertion[anthropic.Anthropic | None]:
    def assertion(sdk: anthropic.Anthropic | None) -> bool:
        if sdk is None:
            raise AssertionError("Expected an SDK client, and there was none.")

        if sdk.api_key != api_key:
            raise AssertionError(f"Expected the SDK built with key [{api_key}], got "
                                 f"[{sdk.api_key}].")

        if base_url is not None and str(sdk.base_url).rstrip("/") != base_url:
            raise AssertionError(f"Expected the SDK built to send to [{base_url}], got "
                                 f"[{sdk.base_url}].")

        return True

    return assertion


# ---------------------------------------------------------------------------
# The provider built into a client by `agent_runtime`'s factory
# ---------------------------------------------------------------------------
#
# The provider, built into a client by `agent_runtime`'s factory, as a process uses
# it.
#
# Built here over a stand-in listening on a port of its own, which the real
# SDK reaches; the recorded assembly, over an SDK stand-in, is
# `component/test_adapter.py`'s. Nothing leaves the machine, so neither costs
# tokens or needs a key.


# Whichever model and policy a client is built under, where the case is about
# something else.
DONT_CARE_MODEL = "dont-care-model"
DONT_CARE_POLICY = ModelPolicy(model=DONT_CARE_MODEL)
DONT_CARE_KEY = "dont-care-key"

# Where the stand-in listens: this machine, on whichever port is free.
LOOPBACK: Final = "127.0.0.1"
ANY_FREE_PORT: Final = 0
# HTTP's own words for the body the stand-in reads and answers with.
CONTENT_TYPE_HEADER: Final = "Content-Type"
CONTENT_LENGTH_HEADER: Final = "Content-Length"
JSON_CONTENT_TYPE: Final = "application/json"
NO_BODY: Final = 0


@pytest.mark.integration
def test_a_provider_handed_settings_of_its_own_reaches_the_model_where_they_say() -> None:
    # The grounding judge is reached at an address of its own, so a replay can
    # serve it from a stand-in of its own. A client that read the process's
    # settings whatever its provider was built with would ask the writer's
    # stand-in, and be served the writer's recordings out of turn.
    with _an_api_listening() as an_api:
        Scenario() \
            .given(
                a_judge := build_llm_client(
                    AnthropicProvider(as_handed(AnthropicSettings)(anthropic_api_key=DONT_CARE_KEY,
                                                                   anthropic_base_url=an_api.address)),
                    None,
                    DONT_CARE_POLICY
                )
            ) \
            .when(
                lambda: a_judge.converse([Ask(text=DONT_CARE_ASKED)], [a_tool_on_offer()])
            ) \
            .then(
                _it_was_asked(an_api)
            )


class _AnApiListening:
    """A stand-in for the Messages API at an address of its own, answering
    every request with one finished turn and keeping the path of each."""

    def __init__(self, address: str) -> None:
        self.address = address
        self.asked: list[str] = []


@contextmanager
def _an_api_listening() -> Generator[_AnApiListening]:
    """The stand-in, listening on a port of its own on this machine for as
    long as the block runs."""
    answered = a_message_as_anthropic_writes(
        [TextBlock(type=TEXT_TYPE, text="dont care what it said")],
        stop_reason=END_TURN_STOP_REASON,
        input_tokens=DONT_CARE_TOKENS,
        output_tokens=DONT_CARE_TOKENS
    ).model_dump_json().encode()
    asked: list[str] = []

    class Answering(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            asked.append(self.path)
            self.rfile.read(int(self.headers.get(CONTENT_LENGTH_HEADER, NO_BODY)))
            self.send_response(HTTPStatus.OK)
            self.send_header(CONTENT_TYPE_HEADER, JSON_CONTENT_TYPE)
            self.send_header(CONTENT_LENGTH_HEADER, str(len(answered)))
            self.end_headers()
            self.wfile.write(answered)

        @override
        def log_message(self, format: str, *args: object) -> None:
            pass

    server = ThreadingHTTPServer((LOOPBACK, ANY_FREE_PORT), Answering)
    serving = threading.Thread(target=server.serve_forever, daemon=True)
    serving.start()
    listening = _AnApiListening(f"http://{LOOPBACK}:{server.server_port}")
    listening.asked = asked
    try:
        yield listening
    finally:
        server.shutdown()
        server.server_close()


def _it_was_asked(api: _AnApiListening) -> Assertion[Turn]:
    def assertion(_: Turn) -> bool:
        if len(api.asked) != 1:
            raise AssertionError(
                f"Expected the model asked once at [{api.address}], and it was asked "
                f"there [{len(api.asked)}] times: [{api.asked}].")

        return True

    return assertion


# ---------------------------------------------------------------------------
# Each model's context window
# ---------------------------------------------------------------------------
#
# How many tokens each model Argus may be configured with reads in one request.
#
# A fact of the model rather than of Argus, held beside the models' names. The
# worker's root looks up the window of each agent whose token bound it checks as
# it starts, so what matters is that each of those models has one by default, and
# that a model nobody measured is refused rather than given a window by guesswork.


@pytest.mark.unit
def test_a_model_with_no_known_window_is_refused_by_name() -> None:
    # A window guessed for a model nobody measured is a bound that holds by
    # luck - so a deployment naming a new model learns it as the process starts.
    Scenario() \
        .given(some_model_nobody_measured := "claude-some-model-0") \
        .when(attempting(lambda: context_window_of(some_model_nobody_measured))) \
        .then(
            all_of(
                an_error_was_raised(ValueError),
                the_error_mentioned(some_model_nobody_measured)
            )
        )


@pytest.mark.unit
@pytest.mark.parametrize("agent", ["investigation_model", "codefix_model"])
def test_each_model_the_worker_checks_a_bound_against_has_a_window_by_default(
    agent: str
) -> None:
    # The worker refuses to start where its window is not known, so a default
    # missing from the table would stop every deployment that never named a
    # model. The declared default, not the settings as read, which a test's
    # environment may set.
    Scenario() \
        .given(the_default := AnthropicSettings.model_fields[agent].default) \
        .when(lambda: context_window_of(the_default)) \
        .then(_a_window())


@pytest.mark.unit
@pytest.mark.parametrize("agent", [
    "investigation_model",
    "codefix_model",
    "postmortem_model",
    "judge_model",
    "classifying_model",
    "answering_model"
])
def test_a_misspelt_model_is_refused_as_the_settings_are_read_whichever_agent_it_answers(
    agent: str
) -> None:
    # Taken as it stands, the postmortem's is found out at the end of the first
    # incident, by the postmortem it does not get.
    Scenario() \
        .given(some_misspelt_model := MODEL.replace("opus", "opsu")) \
        .when(attempting(lambda: as_handed(AnthropicSettings).model_validate(
            {agent: some_misspelt_model}))) \
        .then(
            all_of(
                an_error_was_raised(ValueError),
                the_error_mentioned(agent),
                the_error_mentioned(some_misspelt_model)
            )
        )


def _a_window() -> Assertion[int]:
    """Some tokens to read in, where a figure of none would refuse every bound."""
    def assertion(window: int) -> bool:
        if window <= 0:
            raise AssertionError(f"Expected a window of some tokens, and it was [{window}].")

        return True

    return assertion


# ---------------------------------------------------------------------------
# The standing brief, sent once in `system`
# ---------------------------------------------------------------------------
#
# What an agent is told once, rather than at the top of every incident.
#
# An agent's standing instructions - what it is, what its tools are for, what
# ends the conversation - do not change between incidents. They were being sent
# inside `messages[0]`, glued to the alert and the onset, which cost two things
# at once.
#
# The first is cache. Caching is a prefix match rendered `tools` -> `system` ->
# `messages`, so the first varying byte decides how much of a request can ever be
# read back. With the brief inside the first message, that byte arrived a few
# hundred tokens into `messages[0]` and every incident paid full price for text
# nobody had edited since it was written. Moved into `system` with a breakpoint
# of its own, the prefix up to it is byte-identical for every incident that agent
# will ever handle.
#
# The second is authority. A log line the Investigator fetched and a rule it is
# judged by were arriving in the same role, and `system` is the channel built for
# that difference.
#
# Whether the API *honours* the breakpoint is the third party's half of the
# bargain and cannot be checked against a stand-in - that one lives in
# `tests/contract/`, where it is paid for. What is checked here is that Argus
# asks.


SOME_BRIEF = (
    "You are the Investigator in an autonomous incident-response system. "
    "Find what caused the incident described below."
)


@pytest.mark.unit
def test_an_agents_standing_brief_is_sent_as_its_system_prompt() -> None:
    # Both halves, because either alone passes for the wrong reason: a brief
    # copied into `system` and left in the first message as well would cache
    # nothing and cost more than before, and the request would look right from
    # whichever end the test happened to read.
    an_api = an_api_that_answers()
    investigator = AnthropicLLMClient(
        settings_that_reach_no_api(),
        policy=ModelPolicy(model=MODEL, brief=SOME_BRIEF),
        client=an_api
    )

    Scenario() \
        .given(
            what_this_incident_is_about := Ask(text="Error rate above threshold")
        ) \
        .when(
            lambda: investigator.converse([what_this_incident_is_about], [a_tool_on_offer()])
        ) \
        .then(
            all_of(
                _the_system_prompt_said(an_api, SOME_BRIEF),
                _the_first_message_did_not(an_api, SOME_BRIEF)
            )
        )


@pytest.mark.unit
def test_the_standing_brief_carries_a_breakpoint_of_its_own() -> None:
    # The half that turns a tidy-up into a saving. The top-level breakpoint
    # rides the end of the transcript and so caches nothing between incidents;
    # this one sits on a block that is identical in every incident this agent
    # ever handles, and the prefix up to it includes the tool list.
    an_api = an_api_that_answers()
    investigator = AnthropicLLMClient(
        settings_that_reach_no_api(),
        policy=ModelPolicy(model=MODEL, brief=SOME_BRIEF),
        client=an_api
    )
    dont_care_transcript = [Ask(text=DONT_CARE_ASKED)]

    Scenario() \
        .given(
            a_tool := a_tool_on_offer()
        ) \
        .when(
            lambda: investigator.converse(dont_care_transcript, [a_tool])
        ) \
        .then(
            _the_system_prompt_asked_to_be_cached(an_api)
        )


@pytest.mark.unit
def test_two_incidents_are_told_the_same_thing_to_the_byte() -> None:
    # The property the whole saving rests on, and the one a later edit breaks
    # without noticing: a brief that interpolated anything about the incident
    # would still read correctly, still pass every other test here, and never
    # be read from the cache again.
    an_api = an_api_that_answers()
    investigator = AnthropicLLMClient(
        settings_that_reach_no_api(),
        policy=ModelPolicy(model=MODEL, brief=SOME_BRIEF),
        client=an_api
    )

    Scenario() \
        .given(
            two_unrelated_incidents := (
                [Ask(text="Error rate above threshold on io-shop")],
                [Ask(text="Memory climbing on checkout, no flag touched")]
            )
        ) \
        .when(
            lambda: [
                investigator.converse(about_one, [a_tool_on_offer()])
                for about_one in two_unrelated_incidents
            ]
        ) \
        .then(
            _every_turn_was_told_the_same(an_api, len(two_unrelated_incidents))
        )


@pytest.mark.unit
def test_an_agent_with_nothing_standing_to_say_sends_no_system_prompt() -> None:
    # The postmortem's shape. One call per incident, nothing to reuse, and a
    # `system` block carrying an empty string would be a cache breakpoint on
    # nothing - a write premium paid every incident for a prefix no later
    # request can read.
    an_api = an_api_that_answers()
    a_single_shot_agent = AnthropicLLMClient(
        settings_that_reach_no_api(), policy=ModelPolicy(model=MODEL), client=an_api
    )
    dont_care_transcript = [Ask(text=DONT_CARE_ASKED)]

    Scenario() \
        .given(
            a_tool := a_tool_on_offer()
        ) \
        .when(
            lambda: a_single_shot_agent.converse(dont_care_transcript, [a_tool])
        ) \
        .then(
            _nothing_was_sent_as_a_system_prompt(an_api)
        )


def _the_system_prompt_said(api: Mock, brief: str) -> Assertion[Turn]:
    """That the standing text reached the channel built for it."""
    def assertion(_: Turn) -> bool:
        said = _what_was_sent_as_the_system_prompt(api)

        if not any(block.get(TEXT_KEY) == brief for block in said):
            raise AssertionError(
                f"Expected the brief to be sent as the system prompt, and "
                f"[{said}] was sent instead."
            )

        return True

    return assertion


def _the_first_message_did_not(api: Mock, brief: str) -> Assertion[Turn]:
    """That it was moved rather than copied.

    A brief in both places is worse than a brief in neither: the model reads it
    twice, every incident pays for it twice, and the varying first message
    still decides where the cacheable prefix ends.
    """
    def assertion(_: Turn) -> bool:
        first, *_the_rest = api.messages.create.call_args.kwargs[MESSAGES_KEY]

        if brief in str(first):
            raise AssertionError(
                f"Expected the brief to have left the first message, and it "
                f"still carries it: [{first}]."
            )

        return True

    return assertion


def _the_system_prompt_asked_to_be_cached(api: Mock) -> Assertion[Turn]:
    """That the standing block named a breakpoint, and the right one."""
    def assertion(_: Turn) -> bool:
        said = _what_was_sent_as_the_system_prompt(api)
        marked = [block.get(CACHE_CONTROL_KEY) for block in said]

        if EPHEMERAL_CACHE not in marked:
            raise AssertionError(
                f"Expected the system prompt to ask for [{EPHEMERAL_CACHE}], and "
                f"its blocks carry [{marked}]."
            )

        return True

    return assertion


def _every_turn_was_told_the_same(api: Mock, count: int) -> Assertion[list[Turn]]:
    """That every one of the `count` calls sent one identical system prompt.

    Compared as the whole rendered value rather than field by field, because
    what the cache keys on is the bytes - a block that differed only in its
    `cache_control` would be as much of a miss as one that differed in its
    text.
    """
    def assertion(_: list[Turn]) -> bool:
        each = [asked.kwargs.get(SYSTEM_KEY) for asked in api.messages.create.call_args_list]

        if len(each) != count:
            raise AssertionError(
                f"Expected [{count}] turns to compare, and [{len(each)}] were taken."
            )

        # Before comparing them, because two turns that sent nothing are
        # identical and prove nothing. The claim is that an agent says the same
        # standing thing every time, which a pair of absences does not make.
        if not all(said for said in each):
            raise AssertionError(
                f"Expected every turn to carry a system prompt to compare, and "
                f"they carried [{each}]."
            )

        first, *the_rest = each
        if any(said != first for said in the_rest):
            raise AssertionError(
                f"Expected every incident to be told the same thing, and they "
                f"were told [{each}]."
            )

        return True

    return assertion


def _nothing_was_sent_as_a_system_prompt(api: Mock) -> Assertion[Turn]:
    """That an agent with no standing text sends no `system` at all."""
    def assertion(_: Turn) -> bool:
        said = api.messages.create.call_args.kwargs.get(SYSTEM_KEY)

        if said:
            raise AssertionError(
                f"Expected no system prompt from an agent with no brief, and "
                f"[{said}] was sent."
            )

        return True

    return assertion


def _what_was_sent_as_the_system_prompt(api: Mock,
                                        *, streamed: bool = False) -> list[dict[str, object]]:
    """The system blocks of the turn just taken, or none at all.

    Read as blocks rather than as a string, because the breakpoint is a field
    on a block: a `system` sent as plain text could carry the words and could
    not carry the marker, and the test asserting the words would pass.

    `streamed` picks which way of asking to read, because an agent whose cap
    is above `LARGEST_UNSTREAMED_ANSWER` never touches the other one - and
    Code-Fix, which has the most to gain from the breakpoint, is exactly that
    agent.
    """
    asking = api.messages.stream if streamed else api.messages.create
    said = asking.call_args.kwargs.get(SYSTEM_KEY)

    if not isinstance(said, list):
        raise AssertionError(
            f"Expected the system prompt to be a list of blocks so a "
            f"breakpoint can sit on one, and [{said}] was sent."
        )

    return said


@pytest.mark.unit
def test_an_agent_whose_answers_must_stream_is_told_the_same_thing() -> None:
    # Code-Fix's shape, and the one path the tests above it in this section
    # cannot see. Its cap is above `LARGEST_UNSTREAMED_ANSWER`, so every call it
    # makes goes the streamed way and none of them reaches `messages.create`.
    #
    # The request is built once and handed to whichever way of asking the room
    # allows, so this holds today by construction. It is asserted anyway,
    # because "by construction" is a property of the code as it stands rather
    # than a promise it keeps: two requests built separately would look right,
    # pass everything above, and quietly cost the agent with the largest tool
    # list its cache.
    an_api = an_api_that_answers()
    code_fix = AnthropicLLMClient(
        settings_that_reach_no_api(),
        policy=ModelPolicy(
            model=MODEL,
            brief=SOME_BRIEF, max_output_tokens=LARGEST_UNSTREAMED_ANSWER + 1
        ),
        client=an_api
    )
    dont_care_transcript = [Ask(text=DONT_CARE_ASKED)]

    Scenario() \
        .given(
            a_tool := a_tool_on_offer()
        ) \
        .when(
            lambda: code_fix.converse(dont_care_transcript, [a_tool])
        ) \
        .then(
            all_of(
                _the_streamed_request_said(an_api, SOME_BRIEF),
                _the_streamed_request_asked_to_be_cached(an_api)
            )
        )


def _the_streamed_request_said(api: Mock, brief: str) -> Assertion[Turn]:
    """That the standing text reached the streamed way of asking too."""
    def assertion(_: Turn) -> bool:
        said = _what_was_sent_as_the_system_prompt(api, streamed=True)

        if not any(block.get(TEXT_KEY) == brief for block in said):
            raise AssertionError(
                f"Expected the streamed request to carry the brief, and "
                f"[{said}] was sent instead."
            )

        return True

    return assertion


def _the_streamed_request_asked_to_be_cached(api: Mock) -> Assertion[Turn]:
    """That the breakpoint travelled with it.

    The half worth having separately: an agent reading a large repository is
    the one whose prefix is most expensive to re-send, so a brief that arrived
    without its marker would cost most exactly where it was meant to save most.
    """
    def assertion(_: Turn) -> bool:
        said = _what_was_sent_as_the_system_prompt(api, streamed=True)
        marked = [block.get(CACHE_CONTROL_KEY) for block in said]

        if EPHEMERAL_CACHE not in marked:
            raise AssertionError(
                f"Expected the streamed system prompt to ask for "
                f"[{EPHEMERAL_CACHE}], and its blocks carry [{marked}]."
            )

        return True

    return assertion


# ---------------------------------------------------------------------------
# What every turn asks the API to keep
# ---------------------------------------------------------------------------
#
# What every turn of an investigation asks the API to keep.
#
# A loop re-sends the whole transcript each turn, so by the end of a walk the
# same opening message and the same tool results have been read at full price
# five or six times over. One breakpoint turns all but the newest of that into a
# cache read at a tenth of the price.
#
# The regression this guards is silent by construction: drop the breakpoint and
# every request still succeeds, every suite still passes, and only the bill
# changes. Nothing else here would notice.
#
# Whether the API *honours* the breakpoint is the third party's half of the
# bargain and cannot be checked against a stand-in - that one lives in
# `tests/contract/`, where it is paid for.


@pytest.mark.unit
def test_a_turn_asks_for_what_it_sent_to_be_cached() -> None:
    # The breakpoint is asked for at the top level rather than pinned to a
    # block: the API places it on the last cacheable block and moves it forward
    # as the transcript grows, which is exactly the shape of an investigation -
    # each turn's prefix is the previous turn's whole request.
    an_api = an_api_that_answers()
    investigator = AnthropicLLMClient(settings_that_reach_no_api(),
                                      a_policy_naming_the_adapters_model(),
                                      client=an_api)
    dont_care_transcript = [Ask(text=DONT_CARE_ASKED)]

    Scenario() \
        .given(
            a_tool := a_tool_on_offer()
        ) \
        .when(
            lambda: investigator.converse(dont_care_transcript, [a_tool])
        ) \
        .then(
            _the_request_asked_to_cache(an_api)
        )


@pytest.mark.unit
def test_an_agent_asked_once_asks_for_its_brief_alone_to_be_cached() -> None:
    # Nothing is asked after it that could read the request back, and a cache
    # write costs a quarter more than sending the same tokens. Its brief is
    # another matter: the next incident's request opens with the same one.
    an_api = an_api_that_answers()
    an_agent_asked_once = AnthropicLLMClient(
        settings_that_reach_no_api(),
        policy=ModelPolicy(model=MODEL, brief=SOME_BRIEF, asked_once=True),
        client=an_api
    )
    dont_care_transcript = [Ask(text=DONT_CARE_ASKED)]

    Scenario() \
        .given(
            a_tool := a_tool_on_offer()
        ) \
        .when(
            lambda: an_agent_asked_once.converse(dont_care_transcript, [a_tool])
        ) \
        .then(
            all_of(
                _the_request_did_not_ask_to_cache(an_api),
                _the_system_prompt_asked_to_be_cached(an_api)
            )
        )


def _the_request_asked_to_cache(api: Mock) -> Assertion[Turn]:
    """That the turn just taken offered its prefix to the cache.

    Asserted against the call rather than the answer, because the saving is
    made on the way out. A turn that came back correctly and paid full price
    for it is the failure this exists to catch, and it looks identical from
    the answer's side.
    """
    def assertion(_: Turn) -> bool:
        asked_for = api.messages.create.call_args.kwargs.get(CACHE_CONTROL_KEY)

        if asked_for != EPHEMERAL_CACHE:
            raise AssertionError(
                f"Expected the turn to ask for [{EPHEMERAL_CACHE}], got [{asked_for}]."
            )

        return True

    return assertion


def _the_request_did_not_ask_to_cache(api: Mock) -> Assertion[Turn]:
    """That the turn carried no breakpoint of its own - the field absent, not
    empty."""
    def assertion(_: Turn) -> bool:
        asked = api.messages.create.call_args.kwargs

        if CACHE_CONTROL_KEY in asked:
            raise AssertionError(
                f"Expected the turn to ask for no cache write of its own, and it asked "
                f"for [{asked[CACHE_CONTROL_KEY]}]."
            )

        return True

    return assertion


# ---------------------------------------------------------------------------
# One tool call to a turn, where an agent is held to it
# ---------------------------------------------------------------------------
#
# Whether an agent's turn may hold more than one tool call.
#
# An agent whose turn ends the conversation has no use for a second call beside
# the first, and one arrived anyway: the postmortem sent its write-up and, in the
# same turn, a second submission filled with placeholders. Refusing the pair was
# right and cost a whole turn on every walk. Asked for at the API instead, the
# second call is never made, so it is never paid for.
#
# Only an agent held to it asks. Every other request stays as it was to the byte,
# because a field added to all of them would change what every cached prefix and
# every recording was made of, for agents whose parallel reads are the point.
#
# Whether the API *honours* the request is the third party's half and is not
# checked against a stand-in here. What is checked is that Argus asks.


@pytest.mark.unit
def test_an_agent_held_to_one_tool_call_per_turn_asks_for_at_most_one() -> None:
    an_api = an_api_that_answers()
    a_single_shot_agent = AnthropicLLMClient(
        settings_that_reach_no_api(),
        policy=ModelPolicy(model=MODEL, one_tool_call_per_turn=True),
        client=an_api
    )
    dont_care_transcript = [Ask(text=DONT_CARE_ASKED)]

    Scenario() \
        .given(
            a_tool := a_tool_on_offer()
        ) \
        .when(
            lambda: a_single_shot_agent.converse(dont_care_transcript, [a_tool])
        ) \
        .then(
            _asked_for_at_most_one_tool_call(an_api)
        )


@pytest.mark.unit
def test_an_agent_not_held_to_one_tool_call_asks_nothing_of_how_many() -> None:
    # Absent rather than set to the API's default: the same meaning, a
    # different request, and a different request is a cache miss and a
    # recording that no longer matches what it answered.
    an_api = an_api_that_answers()
    an_investigating_agent = AnthropicLLMClient(
        settings_that_reach_no_api(), policy=ModelPolicy(model=MODEL), client=an_api
    )
    dont_care_transcript = [Ask(text=DONT_CARE_ASKED)]

    Scenario() \
        .given(
            a_tool := a_tool_on_offer()
        ) \
        .when(
            lambda: an_investigating_agent.converse(dont_care_transcript, [a_tool])
        ) \
        .then(
            _asked_nothing_of_how_many_tool_calls(an_api)
        )


@pytest.mark.unit
def test_an_agent_whose_answers_must_stream_is_held_to_one_tool_call_too() -> None:
    # The request is built once for both ways of asking, so this holds by
    # construction - asserted anyway, because two requests built separately
    # would pass everything above.
    an_api = an_api_that_answers()
    a_streaming_agent = AnthropicLLMClient(
        settings_that_reach_no_api(),
        policy=ModelPolicy(model=MODEL, one_tool_call_per_turn=True,
                           max_output_tokens=LARGEST_UNSTREAMED_ANSWER + 1),
        client=an_api
    )
    dont_care_transcript = [Ask(text=DONT_CARE_ASKED)]

    Scenario() \
        .given(
            a_tool := a_tool_on_offer()
        ) \
        .when(
            lambda: a_streaming_agent.converse(dont_care_transcript, [a_tool])
        ) \
        .then(
            _asked_for_at_most_one_tool_call(an_api, streamed=True)
        )


def _asked_for_at_most_one_tool_call(api: Mock, *, streamed: bool = False) -> Assertion[Turn]:
    def assertion(_: Turn) -> bool:
        asking = api.messages.stream if streamed else api.messages.create
        asked = asking.call_args.kwargs.get(TOOL_CHOICE_KEY)

        if asked != AT_MOST_ONE_TOOL_CALL:
            raise AssertionError(
                f"Expected the turn to ask for [{AT_MOST_ONE_TOOL_CALL}], and it "
                f"asked for [{asked}].")

        return True

    return assertion


def _asked_nothing_of_how_many_tool_calls(api: Mock) -> Assertion[Turn]:
    def assertion(_: Turn) -> bool:
        asked = api.messages.create.call_args.kwargs

        if TOOL_CHOICE_KEY in asked:
            raise AssertionError(
                f"Expected no [{TOOL_CHOICE_KEY}] from an agent not held to one tool "
                f"call, and it asked for [{asked[TOOL_CHOICE_KEY]}].")

        return True

    return assertion


# ---------------------------------------------------------------------------
# What a turn asks of the model
# ---------------------------------------------------------------------------
#
# What a turn asks of the model: the model its agent was given, how hard to
# think on a scale of Argus's own, to be told what it was working through, and
# room to answer in - streamed where that room is too large to be asked for in
# one piece, which the default is not.
#
# Being told the thinking is the counterpart to `to_turn` carrying it: on this
# model the thinking blocks arrive with empty text unless the request asks
# otherwise, so a translation that reads them faithfully still reads nothing.
# Both halves are needed and neither is visible from the other's side.
#
# The regression this guards is silent in the worst way. Drop the request and
# every call still succeeds, every turn still parses, the field is simply always
# empty - and an empty reasoning is indistinguishable from a model that happened
# not to reason. Nobody notices until someone goes looking for why a wrong
# hypothesis looked right, months later, and finds the column blank for every
# incident ever recorded.
#
# Free, which is why it is asked for at all. Thinking is billed identically
# under every display setting; what changes is only whether Argus is told.


@pytest.mark.unit
def test_a_turn_asks_to_be_told_what_the_model_was_working_through() -> None:
    # Asserted against the request rather than the answer, because this is
    # made on the way out. A turn that came back with empty reasoning looks
    # identical whether the model reasoned in silence or was never asked to
    # say so, and only the request can tell the two apart.
    an_api = an_api_that_answers()
    investigator = AnthropicLLMClient(settings_that_reach_no_api(),
                                      a_policy_naming_the_adapters_model(),
                                      client=an_api)
    dont_care_transcript = [Ask(text=DONT_CARE_ASKED)]

    Scenario() \
        .given(
            a_tool := a_tool_on_offer()
        ) \
        .when(
            lambda: investigator.converse(dont_care_transcript, [a_tool])
        ) \
        .then(
            _the_request_named(an_api, THINKING_KEY, SUMMARISED_THINKING)
        )


@pytest.mark.unit
def test_a_turn_asks_the_model_its_agent_was_given_to_ask() -> None:
    # Per agent, because the agents are not the same shape of work: prose
    # with every figure pre-measured, a tool loop choosing what to read, and
    # whole files of code. One level across the three is wrong for at least
    # one of them, and which one is a thing to measure rather than assert.
    #
    # Bound to the client rather than passed per turn, so the loop still
    # chooses nothing - it holds a `(transcript, tools) -> Turn` and knows of
    # no model, no effort and no client, exactly as before.
    some_policy = ModelPolicy(model=SOME_OTHER_MODEL, effort=SOME_OTHER_EFFORT)
    an_api = an_api_that_answers()
    an_agents_client = AnthropicLLMClient(
        settings_that_reach_no_api(), policy=some_policy, client=an_api
    )
    dont_care_transcript = [Ask(text=DONT_CARE_ASKED)]

    Scenario() \
        .given(
            a_tool := a_tool_on_offer()
        ) \
        .when(
            lambda: an_agents_client.converse(dont_care_transcript, [a_tool])
        ) \
        .then(
            all_of(
                _the_request_named(an_api, MODEL_KEY, some_policy.model),
                _the_request_asked_for_effort(an_api, EFFORT_ON_THE_WIRE[some_policy.effort])
            )
        )


@pytest.mark.unit
def test_an_answer_too_large_to_arrive_at_once_is_streamed() -> None:
    # Not a preference. Above 21,333 the SDK refuses a non-streaming request
    # before it sends one - it expects 128,000 tokens to take an hour and
    # will not let a single response run past ten minutes - so an agent whose
    # answers are whole files cannot ask for the room it needs any other way.
    # The largest file in the Target Service is 21,484 tokens, which is over
    # that line by 151: the cap is not tight for that class of fix, it is
    # impossible, and no retry can help because the same request overflows
    # the same ceiling every time.
    an_api = an_api_that_answers()
    writing_whole_files = AnthropicLLMClient(
        settings_that_reach_no_api(),
        policy=ModelPolicy(model=MODEL, max_output_tokens=LARGEST_UNSTREAMED_ANSWER + 1),
        client=an_api
    )
    dont_care_transcript = [Ask(text=DONT_CARE_ASKED)]

    Scenario() \
        .given(
            a_tool := a_tool_on_offer()
        ) \
        .when(
            lambda: writing_whole_files.converse(dont_care_transcript, [a_tool])
        ) \
        .then(
            the_vendor_was_asked_for(an_api, LARGEST_UNSTREAMED_ANSWER + 1)
        )


@pytest.mark.unit
def test_an_answer_that_fits_is_asked_for_in_one_piece() -> None:
    # The other side of the threshold. Streaming is what the SDK requires
    # above the line, not what anything prefers below it: the same message
    # arrives either way, so an adapter that streamed unconditionally would
    # take on the harder-to-read failure mode for every agent in order to
    # serve the one that needs it.
    an_api = an_api_that_answers()
    saying_something_short = AnthropicLLMClient(
        settings_that_reach_no_api(),
        policy=ModelPolicy(model=MODEL, max_output_tokens=LARGEST_UNSTREAMED_ANSWER),
        client=an_api
    )
    dont_care_transcript = [Ask(text=DONT_CARE_ASKED)]

    Scenario() \
        .given(
            a_tool := a_tool_on_offer()
        ) \
        .when(
            lambda: saying_something_short.converse(dont_care_transcript, [a_tool])
        ) \
        .then(
            _the_answer_arrived_whole(an_api, LARGEST_UNSTREAMED_ANSWER)
        )


@pytest.mark.unit
def test_every_level_of_argus_s_scale_is_one_anthropic_offers_in_the_same_order() -> None:
    # Five a side, one for one. A level of Argus's that two of its own shared
    # on the wire would be a setting that changed nothing; one that fell
    # between Anthropic's would ask for something nobody configured. Anthropic's
    # five are read off the type the adapter declares them in, lowest first,
    # rather than spelled again here, because the order is the claim: `higher`
    # asks for more than `high`.
    Scenario() \
        .given(
            anthropics_five_in_order := list(get_args(AnthropicEffort.__value__))
        ) \
        .when(
            lambda: [EFFORT_ON_THE_WIRE[level] for level in Reasoning]
        ) \
        .then(
            _the_levels_asked_for_were(anthropics_five_in_order)
        )


@pytest.mark.unit
def test_the_default_answer_fits_in_one_response() -> None:
    # The default has to sit under the line where the SDK refuses to send a
    # non-streaming request, because most agents answer with a short verdict
    # and streaming every one of them would take on the harder-to-read
    # failure mode for nothing. Code-Fix is the exception and says so by
    # configuring its own.
    Scenario() \
        .given(
            where_an_answer_starts_having_to_stream := LARGEST_UNSTREAMED_ANSWER
        ) \
        .when(
            lambda: DEFAULT_MAX_OUTPUT_TOKENS
        ) \
        .then(
            _room_enough_to_stay_under(where_an_answer_starts_having_to_stream)
        )


def _the_levels_asked_for_were(expected: list[AnthropicEffort]
                               ) -> Assertion[list[AnthropicEffort]]:
    def assertion(asked: list[AnthropicEffort]) -> bool:
        if list(asked) != expected:
            raise AssertionError(
                f"Expected Argus's levels, lowest first, to ask for [{expected}], got [{asked}]."
            )

        return True

    return assertion


def _room_enough_to_stay_under(ceiling: int) -> Assertion[int]:
    """That the default cap does not itself require streaming to send."""
    def assertion(room: int) -> bool:
        if room > ceiling:
            raise AssertionError(
                f"Expected the default room to stay under [{ceiling}], got [{room}]."
            )

        return True

    return assertion


def _the_request_asked_for_effort(api: Mock, effort: AnthropicEffort) -> Assertion[Turn]:
    """How hard the model was asked to think, read off the request.

    Off the request rather than the answer, like the breakpoint and the
    thinking display: effort changes what a turn costs and how good it is,
    and both of those look like an ordinary answer from this side. Nothing
    but the call itself records that the wrong one was asked for.
    """
    def assertion(_: Turn) -> bool:
        asked = (api.messages.create.call_args.kwargs.get(OUTPUT_CONFIG_KEY) or {}).get(EFFORT_KEY)

        if asked != effort:
            raise AssertionError(f"Expected the turn to ask for [{effort}] effort, got [{asked}].")

        return True

    return assertion


def _the_answer_arrived_whole(api: Mock, max_output_tokens: int) -> Assertion[Turn]:
    """That an answer which fits is not streamed anyway.

    Not because streaming would fail - the stand-in the offline suites
    replay through serves either shape now - but because nothing is bought
    by it. The same message arrives, and the simpler request is the one
    whose failures are easier to read.
    """
    def assertion(_: Turn) -> bool:
        if api.messages.stream.called:
            raise AssertionError(
                "Expected an answer this size to be asked for in one piece, and it "
                "was streamed."
            )

        asked = api.messages.create.call_args.kwargs.get(MAX_TOKENS_KEY)
        if asked != max_output_tokens:
            raise AssertionError(
                f"Expected room for [{max_output_tokens}] tokens, got [{asked}]."
            )

        return True

    return assertion


# ---------------------------------------------------------------------------
# Sending a turn's thinking back
# ---------------------------------------------------------------------------
#
# Sending a turn's thinking back, as the model sent it.
#
# On the models Argus runs, a thinking block sent back unchanged stays in the
# model's context - but only while everything before it is the same, byte for
# byte, as when it was made: the system prompt, the tools offered and every
# earlier message. Argus resends a turn as it read it - text joined, arguments
# repaired, escapes resolved - and that is not what the model sent, so a block
# sent beside it would be bound to a history that never existed. Sent back at
# all, a turn goes back as its own blocks, in their order and to the byte.
#
# Off unless a client is told otherwise: whether the reasoning carried over is
# worth what it costs is the eval's to measure, and until it has, every request
# is today's. The eval asks a client for it by a constructor's argument, which a
# deployment cannot set.
#
# How a turn is kept as it arrived and sent back that way is the translation's
# (`test_translating.py`). What this section holds is the client's half: which
# thoughts it sends back beside which tools, and what it asks of the API when it
# sends thinking back and when it does not.


SOME_THOUGHT = "The flag switched a minute before the errors began."
SOME_SIGNATURE = "some-signature"

# Three tools to offer, by name alone: what they do does not matter here.
DONT_CARE_DESCRIPTION = "dont care what it does"
SOME_OFFER = ToolDefinition(name="get_logs", description=DONT_CARE_DESCRIPTION, properties={},
                            required=[])
SOME_OTHER_OFFER = ToolDefinition(name="get_metrics", description=DONT_CARE_DESCRIPTION,
                                  properties={}, required=[])
A_THIRD_OFFER = ToolDefinition(name="weigh_lead", description=DONT_CARE_DESCRIPTION,
                               properties={}, required=[])


@pytest.mark.unit
@pytest.mark.parametrize("later_offers, kept", [
    ((SOME_OTHER_OFFER, SOME_OFFER), True),
    ((SOME_OFFER, SOME_OTHER_OFFER, A_THIRD_OFFER), False)
], ids=["the-same-tools-in-another-order", "a-tool-added"])
def test_a_thought_is_sent_back_only_beside_the_tools_it_was_made_beside(
        later_offers: tuple[ToolDefinition, ...], *, kept: bool) -> None:
    # The API binds a thought to the tools as a set by name: the same set in
    # another order keeps it, and one tool more leaves it out.
    an_api = an_api_that_answers()
    an_api.messages.create.return_value = a_message_of(
        ThinkingBlock(type=THINKING_TYPE, thinking=SOME_THOUGHT, signature=SOME_SIGNATURE),
        TextBlock(type=TEXT_TYPE, text="dont care what it said")
    )
    a_client = AnthropicLLMClient(settings_that_reach_no_api(),
                                  policy=a_policy_naming_the_adapters_model(),
                                  client=an_api, echo_thinking=True)
    dont_care_question = Ask(text=DONT_CARE_ASKED)

    Scenario() \
        .given(
            the_first_turn := a_client.converse([dont_care_question],
                                                [SOME_OFFER, SOME_OTHER_OFFER])
        ) \
        .when(
            lambda: a_client.converse([dont_care_question, the_first_turn, dont_care_question],
                                      list(later_offers))
        ) \
        .then(
            _the_thought_was_sent_back(an_api, kept=kept)
        )


@pytest.mark.unit
def test_a_client_sending_thinking_back_asks_for_a_changed_history_s_block_dropped() -> None:
    # The net under the strip: an edit nobody knew Argus made degrades the
    # request rather than failing it, whatever the account's age.
    an_api = an_api_that_answers()
    a_client = AnthropicLLMClient(settings_that_reach_no_api(),
                                  policy=a_policy_naming_the_adapters_model(),
                                  client=an_api, echo_thinking=True)

    Scenario() \
        .given(dont_care_transcript := [Ask(text=DONT_CARE_ASKED)]) \
        .when(lambda: a_client.converse(dont_care_transcript, [])) \
        .then(_the_request_asked_for_drops(an_api, asked=True))


@pytest.mark.unit
def test_a_client_told_nothing_asks_nothing_of_how_blocks_are_bound() -> None:
    # Today's request: no field, and no beta header.
    an_api = an_api_that_answers()
    a_client = AnthropicLLMClient(settings_that_reach_no_api(),
                                  policy=a_policy_naming_the_adapters_model(),
                                  client=an_api)

    Scenario() \
        .given(dont_care_transcript := [Ask(text=DONT_CARE_ASKED)]) \
        .when(lambda: a_client.converse(dont_care_transcript, [])) \
        .then(_the_request_asked_for_drops(an_api, asked=False))


def _the_thought_was_sent_back(api: Mock, *, kept: bool) -> Assertion[Turn]:
    """The last request sent the first turn's thought back, or left it out."""
    def assertion(_: Turn) -> bool:
        messages = api.messages.create.call_args.kwargs[MESSAGES_KEY]
        first, *_later = [message[CONTENT_KEY] for message in messages
                          if message[ROLE_KEY] == ASSISTANT_ROLE]
        sent = any(block[TYPE_FIELD] == THINKING_TYPE for block in first)

        if sent != kept:
            raise AssertionError(f"Expected the first turn's thought "
                                 f"[{'sent back' if kept else 'left out'}], and it was "
                                 f"[{'sent back' if sent else 'left out'}]: [{first}].")

        return True

    return assertion


def _the_request_asked_for_drops(api: Mock, *, asked: bool) -> Assertion[Turn]:
    """The request asked, or did not, for a block whose history changed to be
    dropped - the field and the beta header it needs, together."""
    def assertion(_: Turn) -> bool:
        sent = api.messages.create.call_args.kwargs
        binding = sent[THINKING_KEY].get(BLOCK_BINDING_KEY)
        beta = sent.get(EXTRA_HEADERS_KEY, {}).get(BETA_HEADER) == THINKING_BINDING_BETA

        if (binding == {PREFIX_MISMATCH_BEHAVIOR_KEY: DROP_BLOCK}) != asked or beta != asked:
            raise AssertionError(
                f"Expected the request [{'to' if asked else 'not to'}] ask for drops, with the "
                f"beta header; it sent [{BLOCK_BINDING_KEY}] as [{binding}] and the header "
                f"[{'with' if beta else 'without'}] [{THINKING_BINDING_BETA}].")

        return True

    return assertion


# ---------------------------------------------------------------------------
# A notice, on the channel the model takes
# ---------------------------------------------------------------------------
#
# How Argus's own word to the model between two turns reaches it.
#
# A notice - that this is the last turn, and that a lead shown is to be weighed
# in it - is Argus speaking, not something a tool read, and a result is where
# text from outside Argus arrives. So it goes on the operator's channel: a system
# message mid-conversation, on a model that takes one, and a text block after the
# results in the same message on every other.
#
# Which channel a model gets is the translation's rule, read off the model, and no
# caller's choice. The investigator eval held every channel at ten of ten, so it
# shows no channel losing a bar the last result held and cannot rank them; the
# rule set before it ran is what chose the system message.
#
# How each channel is written, and which one a model takes, is the translation's
# (`test_translating.py`). What this section holds is the client's half: that it
# sends a notice on the channel its model takes.


SOME_NOTICE = "This is your last turn: answer now, with final_answer."
SOME_CONTENT = "22:14 flag switched"
SOME_CALL_ID = "toolu_01"
SOME_MODEL_TAKING_A_SYSTEM_MESSAGE = min(TAKE_A_SYSTEM_MESSAGE)
SOME_MODEL_NOT_TAKING_ONE = "claude-haiku-4-5"

# The one result and the notice, as the API is sent them.
THE_RESULT_SENT: dict[str, object] = {TYPE_FIELD: TOOL_RESULT_TYPE,
                                      TOOL_USE_ID_KEY: SOME_CALL_ID,
                                      CONTENT_KEY: SOME_CONTENT}
THE_NOTICE_SENT_AS_TEXT: dict[str, object] = {TYPE_FIELD: TEXT_TYPE, TEXT_KEY: SOME_NOTICE}
THE_NOTICE_SENT_AS_THE_SYSTEM: dict[str, object] = {ROLE_KEY: SYSTEM_ROLE,
                                                    CONTENT_KEY: SOME_NOTICE}


@pytest.mark.unit
@pytest.mark.parametrize("model, sent", [
    (SOME_MODEL_TAKING_A_SYSTEM_MESSAGE, [
        {ROLE_KEY: USER_ROLE, CONTENT_KEY: [THE_RESULT_SENT]},
        THE_NOTICE_SENT_AS_THE_SYSTEM
    ]),
    (SOME_MODEL_NOT_TAKING_ONE, [
        {ROLE_KEY: USER_ROLE, CONTENT_KEY: [THE_RESULT_SENT, THE_NOTICE_SENT_AS_TEXT]}
    ])
], ids=["takes-a-system-message", "does-not"])
def test_a_client_sends_the_notice_on_the_channel_its_model_takes(
        model: str, sent: list[dict[str, object]]) -> None:
    an_api = an_api_that_answers()
    a_client = AnthropicLLMClient(settings_that_reach_no_api(), policy=ModelPolicy(model=model),
                                  client=an_api)

    Scenario() \
        .given(a_transcript := a_result_then_a_notice(SOME_CALL_ID, SOME_CONTENT, SOME_NOTICE)) \
        .when(lambda: a_client.converse(a_transcript, [])) \
        .then(_the_request_sent(an_api, sent))


def _the_request_sent(api: Mock, expected: list[dict[str, object]]) -> Assertion[Turn]:
    """The request's messages were exactly these."""
    def assertion(_: Turn) -> bool:
        messages = api.messages.create.call_args.kwargs[MESSAGES_KEY]

        if messages != expected:
            raise AssertionError(f"Expected the request to send [{expected}], and it sent "
                                 f"[{messages}].")

        return True

    return assertion


# ---------------------------------------------------------------------------
# A turn that did not answer, and what it cost
# ---------------------------------------------------------------------------
#
# What a turn that did not answer carries back with it.
#
# The counts are the point. A turn stopped at its cap generated every token of
# that cap and was billed for all of them, and a refusal is a complete response
# charged as one - so a failure that came back empty-handed did not come back
# free. The adapter is the only place that ever sees those numbers: the SDK
# reports them on a response the adapter then declines to return, and anything
# not read there is gone.
#
# The regression this guards is the expensive kind of silent. Drop the counts
# and every request still succeeds, every suite still passes, and only a loop
# retrying on a bound that cannot move notices - by not stopping.
#
# And which turns did not answer. The endings that are an answer are the ones
# listed, and every other is a failure, a word the API adds tomorrow included:
# listed the other way round, a new ending passes for an answer.


# What the turn wrote before it stopped, whatever stopped it.
AS_FAR_AS_IT_GOT: Final = "as far as it got before"
# Not one of the API's words, standing for one it may add.
AN_ENDING_NOBODY_KNOWS: Final = "some_ending_added_since"


@pytest.mark.unit
@pytest.mark.parametrize("stop_reason", [
    END_TURN_STOP_REASON, TOOL_USE_STOP_REASON, STOP_SEQUENCE_STOP_REASON
])
def test_a_turn_that_finished_is_an_answer(stop_reason: str) -> None:
    Scenario() \
        .given(
            client := _a_client_of(_an_api_that_stops_at(stop_reason))
        ) \
        .when(
            lambda: _asked(client, within=None)
        ) \
        .then(
            _the_turn_said(AS_FAR_AS_IT_GOT)
        )


@pytest.mark.unit
@pytest.mark.parametrize("stop_reason, failure", [
    (TRUNCATED_STOP_REASON, AnswerTruncated),
    (CONTEXT_WINDOW_STOP_REASON, AnswerTruncated),
    (REFUSAL_STOP_REASON, ModelRefused),
    (PAUSED_STOP_REASON, TurnPaused),
    (SCHEMA_FAILED_STOP_REASON, AnswerMalformed),
    (AN_ENDING_NOBODY_KNOWS, EndingUnknown),
    (None, EndingUnknown)
])
def test_a_turn_that_ended_any_other_way_is_the_failure_its_ending_means(
        stop_reason: str | None, failure: type[ModelDidNotAnswer]) -> None:
    # Every one of these wrote something, which is why the ending has to be
    # read: half an answer looks like a whole one. And every one was billed.
    some_input_tokens = 2_890
    some_output_tokens = 141

    Scenario() \
        .given(
            client := _a_client_of(_an_api_that_stops_at(
                stop_reason, input_tokens=some_input_tokens, output_tokens=some_output_tokens
            ))
        ) \
        .when(
            lambda: _what_was_raised_by(client)
        ) \
        .then(
            all_of(
                _raised_as(failure),
                _the_failure_was_billed(
                    input_tokens=some_input_tokens, output_tokens=some_output_tokens
                )
            )
        )


@pytest.mark.unit
def test_a_refusal_carries_the_apis_word_for_why_and_does_not_say_it() -> None:
    # Beside the failure's own words and never in them: those reach the
    # incident's timeline, and the category is for whoever reads the log.
    some_category: Final = "cyber"

    Scenario() \
        .given(
            client := _a_client_of(_an_api_that_stops_at(
                REFUSAL_STOP_REASON,
                details=RefusalStopDetails(type="refusal", category=some_category)
            ))
        ) \
        .when(
            lambda: _what_was_raised_by(client)
        ) \
        .then(
            all_of(
                _it_was_refused_for(some_category),
                _the_failure_does_not_say(some_category)
            )
        )


@pytest.mark.unit
@pytest.mark.parametrize("details", [
    None, RefusalStopDetails(type="refusal", category=None)
], ids=["no-details", "details-naming-none"])
def test_a_refusal_the_api_gave_no_reason_for_carries_none(
        details: RefusalStopDetails | None) -> None:
    Scenario() \
        .given(
            client := _a_client_of(_an_api_that_stops_at(REFUSAL_STOP_REASON, details=details))
        ) \
        .when(
            lambda: _what_was_raised_by(client)
        ) \
        .then(
            _it_was_refused_for(None)
        )


@pytest.mark.unit
def test_a_turn_stopped_at_its_cap_carries_what_it_was_billed() -> None:
    # Every count, because the prompt is not billed at one rate: the cached
    # parts are most of what a turn of an investigation sends, and a failure
    # carrying only Anthropic's uncached remainder as its input understates
    # itself exactly where the caching worked. Its input is the whole prompt,
    # as a turn's is, with the cache counts parts of it. The output count is
    # the cap itself - that is what running out of room means.
    some_uncached_input_tokens = 3_104
    its_cap = a_policy_naming_the_adapters_model().max_output_tokens
    some_cache_read_tokens = 78_211
    some_cache_write_tokens = 4_096
    every_token_it_read = (
        some_uncached_input_tokens + some_cache_read_tokens + some_cache_write_tokens
    )
    an_api = _an_api_that_stops_at(
        TRUNCATED_STOP_REASON,
        input_tokens=some_uncached_input_tokens,
        output_tokens=its_cap,
        cache_read_tokens=some_cache_read_tokens,
        cache_write_tokens=some_cache_write_tokens
    )

    Scenario() \
        .given(
            client := AnthropicLLMClient(settings_that_reach_no_api(),
                                         a_policy_naming_the_adapters_model(),
                                         client=an_api)
        ) \
        .when(
            lambda: _what_was_raised_by(client)
        ) \
        .then(
            all_of(
                _raised_as(AnswerTruncated),
                _the_failure_was_billed(
                    input_tokens=every_token_it_read,
                    output_tokens=its_cap,
                    cache_read_tokens=some_cache_read_tokens,
                    cache_write_tokens=some_cache_write_tokens
                )
            )
        )


@pytest.mark.unit
def test_a_refusal_carries_what_it_was_billed_too() -> None:
    # A refusal is a finished response that says no, and it is charged like
    # any other. Asserted separately from the turn above because the two are
    # raised as different types and a fix attaching the counts to one of them
    # would leave the other free. Nothing here was cached, and the API leaves
    # both cache counts out, so the input it reports is the whole prompt.
    some_input_tokens = 2_890
    some_output_tokens = 141
    an_api = _an_api_that_stops_at(
        REFUSAL_STOP_REASON,
        input_tokens=some_input_tokens,
        output_tokens=some_output_tokens
    )

    Scenario() \
        .given(
            client := AnthropicLLMClient(settings_that_reach_no_api(),
                                         a_policy_naming_the_adapters_model(),
                                         client=an_api)
        ) \
        .when(
            lambda: _what_was_raised_by(client)
        ) \
        .then(
            all_of(
                _raised_as(ModelRefused),
                _the_failure_was_billed(
                    input_tokens=some_input_tokens, output_tokens=some_output_tokens
                )
            )
        )


def _the_failure_was_billed(input_tokens: int,
                            output_tokens: int,
                            cache_read_tokens: int = 0,
                            cache_write_tokens: int = 0) -> Assertion[Exception | None]:
    """Every count the API reported, on the failure that carried none of it.

    Each count compared on its own rather than summed, so a failure says
    which count went missing. A total would pass a turn that lost its cache
    read and gained the same number of output tokens, which is a thing a
    refactor can do and a bill would notice before this did.
    """
    def assertion(raised: Exception | None) -> bool:
        if not isinstance(raised, ModelDidNotAnswer):
            raise AssertionError(f"Expected a failure carrying counts, got [{raised!r}].")

        expected = dict(input_tokens=input_tokens,
                        output_tokens=output_tokens,
                        cache_read_tokens=cache_read_tokens,
                        cache_write_tokens=cache_write_tokens)
        billed = raised.billed.model_dump(include=set(expected))
        if billed != expected:
            raise AssertionError(
                f"Expected the failure to carry what it was billed, [{expected}], "
                f"and it carried [{billed}]."
            )

        return True

    return assertion


def _it_was_refused_for(category: str | None) -> Assertion[Exception | None]:
    def assertion(raised: Exception | None) -> bool:
        if not isinstance(raised, ModelRefused) or raised.category != category:
            raise AssertionError(
                f"Expected a refusal for [{category}], got [{raised!r}] for "
                f"[{getattr(raised, 'category', None)}]."
            )

        return True

    return assertion


def _the_failure_does_not_say(unwanted: str) -> Assertion[Exception | None]:
    def assertion(raised: Exception | None) -> bool:
        if unwanted in str(raised):
            raise AssertionError(
                f"Expected the failure not to say [{unwanted}], got [{raised}].")

        return True

    return assertion


def _a_policy_that_streams() -> ModelPolicy:
    """The adapter's own model, given more room than an unstreamed answer may have."""
    return ModelPolicy(model=MODEL, max_output_tokens=LARGEST_UNSTREAMED_ANSWER + 1)


def _a_client_of(api: Mock) -> AnthropicLLMClient:
    return AnthropicLLMClient(settings_that_reach_no_api(),
                              a_policy_naming_the_adapters_model(), client=api)


def _an_api_that_stops_at(stop_reason: str | None,
                          input_tokens: int = DONT_CARE_TOKENS,
                          output_tokens: int = DONT_CARE_TOKENS,
                          cache_read_tokens: int | None = None,
                          cache_write_tokens: int | None = None,
                          details: RefusalStopDetails | None = None) -> Mock:
    """An SDK client whose turn ends for this reason, its counts as Anthropic
    writes them: `input_tokens` the uncached remainder, and the cache counts
    absent unless given.

    Any reason at all, one the SDK has no name for included: it reads a response
    without checking it, so a word the API added reaches the adapter as it is.

    Specced against `anthropic.Anthropic` so a rename of the client's own
    surface fails here rather than passing against a mock that would answer to
    anything. The content is a text block rather than empty because a
    truncated turn really does carry the part it managed to write - what makes
    it a failure is the stop reason, not an absence.
    """
    how_it_ended: dict[str, object] = {"stop_reason": stop_reason, "stop_details": details}
    api = Mock(spec=anthropic.Anthropic)
    api.messages.create.return_value = a_message_as_anthropic_writes(
        [TextBlock(type=TEXT_TYPE, text=AS_FAR_AS_IT_GOT)],
        stop_reason=END_TURN_STOP_REASON,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        cache_read_tokens=cache_read_tokens,
        cache_write_tokens=cache_write_tokens
    ).model_copy(update=how_it_ended)

    return api


# ---------------------------------------------------------------------------
# A model that could not be reached for now
# ---------------------------------------------------------------------------
#
# A model that could not be reached for now, said in Argus's terms.
#
# The SDK says it with errors of its own - too many requests, overloaded, a server
# error, a connection that failed or timed out - and retries them itself first.
# What still fails after that reaches a caller that may well be able to go on
# without the answer: an order suggested for a chain already written is worth
# having, and not worth losing the write-up over. A caller can only decide that
# about an error it can name without importing the vendor, so the adapter
# translates these into one.
#
# Only these. A request the API rejected as asked - a 400 - is not the model
# being unavailable: in a replay it is a recording that no longer matches, and it
# has to stay loud. Nor is the account's spending cap, though the API says it as a
# 429 like any rate limit: it answers the same until somebody raises it, and a
# caller told the model is unavailable for now would ask again. Both are said as
# rejected instead, and loud all the same.
#
# Either way in the API's own words: the message its body gave. The SDK's display
# of the error is a status code and the whole body, and that is what reached the
# walk, Slack and the postmortem wherever a step said why it stopped.
#
# A streamed answer can fail after its 200 has arrived, as an error event inside
# the stream, and the SDK raises that with the status the response already had -
# so it is told by the type the event names, not by a status. Or the stream can be
# cut while it is read - stalled, or its connection dropped - which the SDK raises
# as its transport's own error, unretried: the model could not be reached for now
# all the same.


# The status Anthropic answers with when it is overloaded, which HTTP has no
# name for.
OVERLOADED_STATUS: Final = 529

# What the API's body says a spending cap with, as its rate-limits page gives
# it: a rate limit's type, and a code in the details that tells the two apart.
SOME_WORDS_THE_CAP_IS_SAID_IN = "This request would exceed your organization's spend limit."
_A_RATE_LIMIT = an_error_as_anthropic_writes(RATE_LIMIT_ERROR_TYPE, SOME_WORDS_THE_CAP_IS_SAID_IN)
A_SPEND_CAP = {**_A_RATE_LIMIT,
               ERROR_KEY: {**_A_RATE_LIMIT[ERROR_KEY],
                           DETAILS_KEY: {ERROR_CODE_KEY: SPEND_CAP_ERROR_CODE}}}
SOME_WORDS_A_REJECTION_IS_SAID_IN = "messages: at least one message is required"


@pytest.mark.unit
@pytest.mark.parametrize("failure", [
    anthropic.RateLimitError("dont care",
                             response=httpx2.Response(HTTPStatus.TOO_MANY_REQUESTS,
                                                      request=DONT_CARE_REQUEST),
                             body=None),
    anthropic.OverloadedError("dont care",
                              response=httpx2.Response(OVERLOADED_STATUS,
                                                       request=DONT_CARE_REQUEST),
                              body=None),
    anthropic.InternalServerError("dont care",
                                  response=httpx2.Response(HTTPStatus.SERVICE_UNAVAILABLE,
                                                           request=DONT_CARE_REQUEST),
                                  body=None),
    anthropic.APIConnectionError(request=DONT_CARE_REQUEST),
    anthropic.APITimeoutError(request=DONT_CARE_REQUEST)
], ids=["too-many-requests", "overloaded", "a-server-error", "no-connection", "timed-out"])
def test_a_model_that_could_not_be_reached_for_now_is_said_as_unavailable(
        failure: Exception) -> None:
    Scenario() \
        .given(
            client := AnthropicLLMClient(settings_that_reach_no_api(),
                                         a_policy_naming_the_adapters_model(),
                                         client=_an_api_failing_with(failure))
        ) \
        .when(
            lambda: _what_was_raised_by(client)
        ) \
        .then(
            _the_failure_was_unavailable_for(failure)
        )


@pytest.mark.unit
def test_a_request_the_api_rejected_as_asked_is_not_said_as_unavailable() -> None:
    a_bad_request = anthropic.BadRequestError(
        "dont care", response=httpx2.Response(HTTPStatus.BAD_REQUEST, request=DONT_CARE_REQUEST),
        body=an_error_as_anthropic_writes(INVALID_REQUEST_ERROR_TYPE,
                                          SOME_WORDS_A_REJECTION_IS_SAID_IN))

    Scenario() \
        .given(
            client := AnthropicLLMClient(settings_that_reach_no_api(),
                                         a_policy_naming_the_adapters_model(),
                                         client=_an_api_failing_with(a_bad_request))
        ) \
        .when(
            lambda: _what_was_raised_by(client)
        ) \
        .then(
            _the_failure_was_rejected_saying(SOME_WORDS_A_REJECTION_IS_SAID_IN, a_bad_request)
        )


@pytest.mark.unit
def test_a_rejection_the_api_gave_no_words_for_is_said_in_the_sdks() -> None:
    # A body with no message - a proxy's page, say - leaves the SDK's own
    # account of the error as the only one there is.
    some_account_of_it = "some account of a request rejected"
    a_bad_request = anthropic.BadRequestError(
        some_account_of_it,
        response=httpx2.Response(HTTPStatus.BAD_REQUEST, request=DONT_CARE_REQUEST),
        body=None)

    Scenario() \
        .given(
            client := AnthropicLLMClient(settings_that_reach_no_api(),
                                         a_policy_naming_the_adapters_model(),
                                         client=_an_api_failing_with(a_bad_request))
        ) \
        .when(
            lambda: _what_was_raised_by(client)
        ) \
        .then(
            _the_failure_was_rejected_saying(some_account_of_it, a_bad_request)
        )


@pytest.mark.unit
def test_a_model_unavailable_for_now_is_said_in_the_apis_words() -> None:
    some_words = "Overloaded"
    overloaded = anthropic.OverloadedError(
        "dont care", response=httpx2.Response(OVERLOADED_STATUS, request=DONT_CARE_REQUEST),
        body=an_error_as_anthropic_writes(OVERLOADED_ERROR_TYPE, some_words))

    Scenario() \
        .given(
            client := AnthropicLLMClient(settings_that_reach_no_api(),
                                         a_policy_naming_the_adapters_model(),
                                         client=_an_api_failing_with(overloaded))
        ) \
        .when(
            lambda: _what_was_raised_by(client)
        ) \
        .then(
            _the_failure_was_unavailable_saying(some_words)
        )


@pytest.mark.unit
def test_a_spending_cap_is_not_said_as_unavailable() -> None:
    a_spend_cap = anthropic.RateLimitError(
        "dont care",
        response=httpx2.Response(HTTPStatus.TOO_MANY_REQUESTS, request=DONT_CARE_REQUEST),
        body=A_SPEND_CAP)

    Scenario() \
        .given(
            client := AnthropicLLMClient(settings_that_reach_no_api(),
                                         a_policy_naming_the_adapters_model(),
                                         client=_an_api_failing_with(a_spend_cap))
        ) \
        .when(
            lambda: _what_was_raised_by(client)
        ) \
        .then(
            _the_failure_was_rejected_saying(SOME_WORDS_THE_CAP_IS_SAID_IN, a_spend_cap)
        )


@pytest.mark.unit
def test_a_stream_stopped_by_a_spending_cap_after_it_answered_is_not_said_as_unavailable() -> None:
    a_spend_cap = anthropic.APIStatusError(
        "dont care", response=httpx2.Response(HTTPStatus.OK, request=DONT_CARE_REQUEST),
        body=A_SPEND_CAP)

    Scenario() \
        .given(
            client := AnthropicLLMClient(settings_that_reach_no_api(),
                                         _a_policy_that_streams(),
                                         client=_an_api_failing_with(a_spend_cap))
        ) \
        .when(
            lambda: _what_was_raised_by(client)
        ) \
        .then(
            _the_failure_was_rejected_saying(SOME_WORDS_THE_CAP_IS_SAID_IN, a_spend_cap)
        )


@pytest.mark.unit
@pytest.mark.parametrize("error_type", [OVERLOADED_ERROR_TYPE, API_ERROR_TYPE,
                                        RATE_LIMIT_ERROR_TYPE, TIMEOUT_ERROR_TYPE])
def test_a_stream_that_failed_for_now_after_it_answered_is_said_as_unavailable(
        error_type: str) -> None:
    a_failure = _an_error_event_in_a_stream(error_type)

    Scenario() \
        .given(
            client := AnthropicLLMClient(settings_that_reach_no_api(),
                                         _a_policy_that_streams(),
                                         client=_an_api_failing_with(a_failure))
        ) \
        .when(
            lambda: _what_was_raised_by(client)
        ) \
        .then(
            _the_failure_was_unavailable_for(a_failure)
        )


@pytest.mark.unit
def test_a_stream_rejected_as_asked_after_it_answered_is_not_said_as_unavailable() -> None:
    a_failure = _an_error_event_in_a_stream(INVALID_REQUEST_ERROR_TYPE,
                                            SOME_WORDS_A_REJECTION_IS_SAID_IN)

    Scenario() \
        .given(
            client := AnthropicLLMClient(settings_that_reach_no_api(),
                                         _a_policy_that_streams(),
                                         client=_an_api_failing_with(a_failure))
        ) \
        .when(
            lambda: _what_was_raised_by(client)
        ) \
        .then(
            _the_failure_was_rejected_saying(SOME_WORDS_A_REJECTION_IS_SAID_IN, a_failure)
        )


@pytest.mark.unit
@pytest.mark.parametrize("cut", [
    httpx2.ReadTimeout("The read operation timed out", request=DONT_CARE_REQUEST),
    httpx2.RemoteProtocolError("peer closed connection without sending complete message body",
                               request=DONT_CARE_REQUEST),
    httpx2.ReadError("connection reset by peer", request=DONT_CARE_REQUEST)
], ids=["stalled", "closed-mid-body", "reset"])
def test_a_stream_cut_while_it_was_read_is_said_as_unavailable(cut: Exception) -> None:
    # Raised once the stream has begun, as the transport's own error: the SDK
    # converts and retries a failure only within its own attempt - the whole
    # of an unstreamed answer, but a stream only until it begins.
    Scenario() \
        .given(
            client := AnthropicLLMClient(settings_that_reach_no_api(),
                                         _a_policy_that_streams(),
                                         client=_an_api_whose_stream_is_cut_by(cut))
        ) \
        .when(
            lambda: _what_was_raised_by(client)
        ) \
        .then(
            _the_failure_was_unavailable_for(cut)
        )


@pytest.mark.unit
def test_a_stream_cut_is_said_in_the_transports_words() -> None:
    some_words = "peer closed connection without sending complete message body"
    cut = httpx2.RemoteProtocolError(some_words, request=DONT_CARE_REQUEST)

    Scenario() \
        .given(
            client := AnthropicLLMClient(settings_that_reach_no_api(),
                                         _a_policy_that_streams(),
                                         client=_an_api_whose_stream_is_cut_by(cut))
        ) \
        .when(
            lambda: _what_was_raised_by(client)
        ) \
        .then(
            _the_failure_was_unavailable_saying(some_words)
        )


@pytest.mark.unit
def test_a_stream_cut_the_transport_gave_no_words_for_is_said_as_the_kind_of_cut() -> None:
    # A timeout can carry no message at all, and "could not be reached for
    # now: " with nothing after it tells a reader nothing.
    cut = httpx2.ReadTimeout("", request=DONT_CARE_REQUEST)

    Scenario() \
        .given(
            client := AnthropicLLMClient(settings_that_reach_no_api(),
                                         _a_policy_that_streams(),
                                         client=_an_api_whose_stream_is_cut_by(cut))
        ) \
        .when(
            lambda: _what_was_raised_by(client)
        ) \
        .then(
            _the_failure_was_unavailable_saying(type(cut).__name__)
        )


@pytest.mark.unit
def test_a_failure_that_is_no_failure_to_answer_reaches_the_caller_as_raised() -> None:
    # Not the model unavailable nor the request rejected - a response the SDK
    # could not decode, say - so nothing to translate: it arrives as it was
    # raised, and the cause under it is still there for whoever reads the log.
    some_cause = ValueError("some cause")
    some_failure = RuntimeError("some failure")
    some_failure.__cause__ = some_cause

    Scenario() \
        .given(
            client := AnthropicLLMClient(settings_that_reach_no_api(),
                                         a_policy_naming_the_adapters_model(),
                                         client=_an_api_failing_with(some_failure))
        ) \
        .when(
            lambda: _what_was_raised_by(client)
        ) \
        .then(
            raised_as_it_came(some_failure, some_cause)
        )


def _an_error_event_in_a_stream(error_type: str,
                                message: str = "dont care") -> anthropic.APIStatusError:
    """What the SDK raises for an error event in a stream that answered 200: a
    plain status error carrying the event's body."""
    return anthropic.APIStatusError(
        "dont care",
        response=httpx2.Response(HTTPStatus.OK, request=DONT_CARE_REQUEST),
        body=an_error_as_anthropic_writes(error_type, message))


def _the_failure_was_unavailable_for(cause: Exception) -> Assertion[Exception | None]:
    """Unavailable, with the vendor's error kept as its cause for whoever reads
    the log."""
    def assertion(raised: Exception | None) -> bool:
        if not isinstance(raised, ModelUnavailable) or raised.__cause__ is not cause:
            raise AssertionError(
                f"Expected the turn to raise [ModelUnavailable] from [{cause!r}], got "
                f"[{raised!r}] from [{getattr(raised, '__cause__', None)!r}].")

        return True

    return assertion


def _the_failure_was_unavailable_saying(words: str) -> Assertion[Exception | None]:
    """Unavailable, in the words of whoever said it - the API or the transport -
    and not the SDK's display of the error."""
    def assertion(raised: Exception | None) -> bool:
        if not isinstance(raised, ModelUnavailable) or not str(raised).endswith(words):
            raise AssertionError(
                f"Expected the turn to raise [ModelUnavailable] ending [{words}], got "
                f"[{raised!r}].")

        return True

    return assertion


def _the_failure_was_rejected_saying(words: str,
                                     cause: Exception) -> Assertion[Exception | None]:
    """Rejected, in the API's own words, with the vendor's error kept as its
    cause for whoever reads the log."""
    def assertion(raised: Exception | None) -> bool:
        if (not isinstance(raised, RequestRejected) or raised.__cause__ is not cause
                or not str(raised).endswith(words)):
            raise AssertionError(
                f"Expected the turn to raise [RequestRejected] ending [{words}] from "
                f"[{cause!r}], got [{raised!r}] from "
                f"[{getattr(raised, '__cause__', None)!r}].")

        return True

    return assertion


def _an_api_failing_with(failure: Exception) -> Mock:
    """An SDK client whose every request fails as `failure` - specced against
    `anthropic.Anthropic`, so a rename of its surface fails here."""
    api = Mock(spec=anthropic.Anthropic)
    api.messages = Mock(spec=Messages)
    api.messages.create.side_effect = failure
    api.messages.stream.side_effect = failure

    return api


def _an_api_whose_stream_is_cut_by(cut: Exception) -> Mock:
    """An SDK client whose stream opens and is then cut as `cut` while its
    answer is read - the client, the stream's manager and the stream each
    specced against the SDK's own, so a rename of any of them fails here."""
    api = Mock(spec=anthropic.Anthropic)
    api.messages = Mock(spec=Messages)
    streaming = Mock(spec=MessageStream)
    streaming.get_final_message.side_effect = cut
    opened = MagicMock(spec=MessageStreamManager)
    opened.__enter__.return_value = streaming
    api.messages.stream.return_value = opened

    return api


# ---------------------------------------------------------------------------
# A call given a time to answer in
# ---------------------------------------------------------------------------
#
# A call given a time to answer in, and the model asked no longer than that.
#
# The time is what the agent has left of its own bound. The SDK cannot keep to it:
# its timeout bounds each attempt afresh, and it retries twice more on top. So a
# call given a time asks with the SDK's retries off, each attempt given what is
# left, and makes the retries itself - the SDK's own, decided as the SDK decides
# them (`test_retrying.py`) - waiting for each attempt no longer than the time
# left (`test_bounding.py`).
#
# What comes of running out is `OutOfTime`, the agent's own bound, and not the
# model being unavailable, which would put the whole run back to be tried again:
#
# - given no time at all, nothing is asked;
# - a retry whose wait would end past the deadline is not waited for;
# - a failure that arrives once the deadline has passed - a connection lost, a
#   timeout, a server error - is the time having run out. An answer that rejects
#   the request stays a rejection: asking again would get the same one;
# - an attempt still running when the time ends is abandoned, and a stream it
#   opened is closed.
#
# Before the deadline every failure is said as it always was. A call not bounded
# in time is asked as it always was too, the SDK's retries and timeout
# and all: the postmortem, the grounding judge, the synopsis and the Intent Reader ask
# that way.


SOME_SAYING = "some answer"
SOME_SECONDS = 60.0
# The SDK's own bound on making a connection (`anthropic/_constants.py`,
# DEFAULT_TIMEOUT), which an attempt with less time left than it gets the rest.
CONNECT_SECONDS = 5.0
# The SDK's first wait between retries (`anthropic/_constants.py`,
# INITIAL_RETRY_DELAY), doubling after.
FIRST_WAIT = 0.5
NO_JITTER = 0.0
# A stream longer than any attempt here reads, and the events read before the
# time runs out on one.
EVENTS_IN_THE_STREAM = 5
EVENTS_READ_BEFORE_TOLD = 1
# What the adapter says before each wait for another try, and where.
THE_ADAPTER_S_LOGGER: Final = "llm_anthropic.adapter"
ASKED_AGAIN: Final = "model did not answer, asking again"


class _Clock:
    """A monotonic clock that moves only when it is slept on or told to - the
    adapter's `now` and `sleep`, and how long each attempt takes. Each sleep takes
    `oversleeping` seconds more than it was asked for."""

    def __init__(self, oversleeping: float = 0.0) -> None:
        self.reading = 0.0
        self.slept: list[float] = []
        self._oversleeping = oversleeping

    def now(self) -> float:
        return self.reading

    def sleep(self, seconds: float) -> None:
        self.slept.append(seconds)
        self.reading += seconds + self._oversleeping

    def taking(self, seconds: float, then: object) -> Callable[..., object]:
        """An attempt that takes `seconds` and then answers, or raises, `then`."""
        def attempt(*_args: object, **_kwargs: object) -> object:
            self.reading += seconds
            if isinstance(then, BaseException):
                raise then
            return then

        return attempt


@pytest.mark.unit
@pytest.mark.parametrize(("within", "timeout"), [
    (SOME_SECONDS, httpx2.Timeout(SOME_SECONDS, connect=CONNECT_SECONDS)),
    (CONNECT_SECONDS / 2, httpx2.Timeout(CONNECT_SECONDS / 2, connect=CONNECT_SECONDS / 2))
], ids=["more-than-a-connect", "less-than-a-connect"])
def test_a_call_given_a_time_asks_with_no_retries_and_the_time_left(
        within: float, timeout: httpx2.Timeout) -> None:
    Scenario() \
        .given(
            clock := _Clock(),
            an_api := _an_api_answering_each(clock, [(0.0, _an_answer())]),
            a_client := _a_client(an_api, clock)
        ) \
        .when(
            lambda: _asked(a_client, within=within)
        ) \
        .then(
            all_of(_the_turn_said(SOME_SAYING),
                   _asked_with(an_api, [timeout]))
        )


@pytest.mark.unit
def test_a_call_not_bounded_in_time_is_asked_as_it_always_was() -> None:
    Scenario() \
        .given(
            clock := _Clock(),
            an_api := _an_api_answering_each(clock, [(0.0, _an_answer())]),
            a_client := _a_client(an_api, clock)
        ) \
        .when(
            lambda: _asked(a_client, within=None)
        ) \
        .then(
            all_of(_the_turn_said(SOME_SAYING),
                   _asked_with(an_api, []),
                   _attempts_made(an_api, 1))
        )


@pytest.mark.unit
@pytest.mark.parametrize("within", [0.0, -1.0], ids=["none-left", "overdrawn"])
def test_a_call_with_no_time_left_asks_nothing(within: float) -> None:
    Scenario() \
        .given(
            clock := _Clock(),
            an_api := _an_api_answering_each(clock, []),
            a_client := _a_client(an_api, clock)
        ) \
        .when(
            lambda: _what_was_raised_by(a_client, within=within)
        ) \
        .then(
            all_of(_out_of_time(),
                   _attempts_made(an_api, 0))
        )


@pytest.mark.unit
def test_a_retry_inside_the_time_is_made_after_the_wait_asked_with_what_is_left() -> None:
    a_wait = 2.0
    an_attempt_took = 3.0

    Scenario() \
        .given(
            clock := _Clock(),
            an_api := _an_api_answering_each(clock, [
                (an_attempt_took, _unavailable(retry_after=a_wait)),
                (0.0, _an_answer())
            ]),
            a_client := _a_client(an_api, clock)
        ) \
        .when(
            lambda: _asked(a_client, within=SOME_SECONDS)
        ) \
        .then(
            all_of(_the_turn_said(SOME_SAYING),
                   _slept(clock, [a_wait]),
                   _asked_with(an_api, [
                       httpx2.Timeout(SOME_SECONDS, connect=CONNECT_SECONDS),
                       httpx2.Timeout(SOME_SECONDS - an_attempt_took - a_wait,
                                      connect=CONNECT_SECONDS)
                   ]))
        )


@pytest.mark.unit
def test_a_model_asked_again_is_said_before_the_wait(
        caplog: pytest.LogCaptureFixture) -> None:
    # The wait is paid out of the agent's own time, so an investigation that ran
    # out after two of them reads, with nothing said, as a slow model.
    a_wait = 2.0
    some_words = "Overloaded"

    Scenario() \
        .given(
            clock := _Clock(),
            an_api := _an_api_answering_each(clock, [
                (0.0, _unavailable(retry_after=a_wait, saying=some_words)),
                (0.0, _an_answer())
            ]),
            a_client := _a_client(an_api, clock)
        ) \
        .when(
            lambda: _asked(a_client, within=SOME_SECONDS)
        ) \
        .then(
            all_of(_the_turn_said(SOME_SAYING),
                   one_record_was_logged(caplog, THE_ADAPTER_S_LOGGER, logging.WARNING,
                                         ASKED_AGAIN,
                                         {"model": MODEL,
                                          "wait_seconds": a_wait,
                                          "tries_left": TRANSPORT_RETRIES}),
                   _the_failure_logged_ends(caplog, some_words))
        )


@pytest.mark.unit
def test_each_time_a_model_is_asked_again_says_how_many_tries_are_left(
        caplog: pytest.LogCaptureFixture) -> None:
    attempts = TRANSPORT_RETRIES + 1

    Scenario() \
        .given(
            clock := _Clock(),
            an_api := _an_api_answering_each(clock, [(0.0, _unavailable())] * attempts),
            a_client := _a_client(an_api, clock)
        ) \
        .when(
            lambda: _what_was_raised_by(a_client, within=SOME_SECONDS)
        ) \
        .then(
            all_of(_raised_as(ModelUnavailable),
                   # The last attempt is not followed by another, and is not
                   # said to be: what it raised is the caller's to say.
                   _tries_left_were_said(caplog, list(range(TRANSPORT_RETRIES, 0, -1))))
        )


@pytest.mark.unit
def test_a_retry_not_waited_for_is_not_said_to_be_made(
        caplog: pytest.LogCaptureFixture) -> None:
    some_seconds_left = 1.0
    a_longer_wait = some_seconds_left * 2

    Scenario() \
        .given(
            clock := _Clock(),
            an_api := _an_api_answering_each(clock, [
                (0.0, _unavailable(retry_after=a_longer_wait))
            ]),
            a_client := _a_client(an_api, clock)
        ) \
        .when(
            lambda: _what_was_raised_by(a_client, within=some_seconds_left)
        ) \
        .then(
            all_of(_out_of_time(),
                   _tries_left_were_said(caplog, []))
        )


@pytest.mark.unit
def test_a_retry_whose_wait_would_end_past_the_deadline_is_not_waited_for() -> None:
    some_seconds_left = 1.0
    a_longer_wait = some_seconds_left * 2

    Scenario() \
        .given(
            clock := _Clock(),
            an_api := _an_api_answering_each(clock, [
                (0.0, _unavailable(retry_after=a_longer_wait))
            ]),
            a_client := _a_client(an_api, clock)
        ) \
        .when(
            lambda: _what_was_raised_by(a_client, within=some_seconds_left)
        ) \
        .then(
            all_of(_out_of_time(),
                   _slept(clock, []),
                   _attempts_made(an_api, 1))
        )


@pytest.mark.unit
def test_a_pause_that_took_longer_than_the_time_left_is_not_followed_by_another_try() -> None:
    # A machine that was busy, or asleep, comes back late from the pause.
    some_seconds_left = FIRST_WAIT * 2

    Scenario() \
        .given(
            clock := _Clock(oversleeping=some_seconds_left),
            an_api := _an_api_answering_each(clock, [(0.0, _unavailable()), (0.0, _an_answer())]),
            a_client := _a_client(an_api, clock)
        ) \
        .when(
            lambda: _what_was_raised_by(a_client, within=some_seconds_left)
        ) \
        .then(
            all_of(_out_of_time(),
                   _slept(clock, [FIRST_WAIT]),
                   _attempts_made(an_api, 1))
        )


@pytest.mark.unit
def test_retries_that_run_out_inside_the_time_are_said_as_they_always_were() -> None:
    attempts = TRANSPORT_RETRIES + 1

    Scenario() \
        .given(
            clock := _Clock(),
            an_api := _an_api_answering_each(clock, [(0.0, _unavailable())] * attempts),
            a_client := _a_client(an_api, clock)
        ) \
        .when(
            lambda: _what_was_raised_by(a_client, within=SOME_SECONDS)
        ) \
        .then(
            all_of(_raised_as(ModelUnavailable),
                   _attempts_made(an_api, attempts),
                   # The SDK's schedule, each retry counted: half a second, then
                   # one.
                   _slept(clock, [FIRST_WAIT, FIRST_WAIT * 2]))
        )


@pytest.mark.unit
@pytest.mark.parametrize("failure", [
    anthropic.APIConnectionError(request=DONT_CARE_REQUEST),
    anthropic.APITimeoutError(request=DONT_CARE_REQUEST),
    anthropic.InternalServerError("dont care",
                                  response=httpx2.Response(HTTPStatus.SERVICE_UNAVAILABLE,
                                                           request=DONT_CARE_REQUEST),
                                  body=None)
], ids=["no-connection", "timed-out", "a-server-error"])
def test_a_failure_arriving_past_the_deadline_is_the_time_having_run_out(
        failure: Exception) -> None:
    Scenario() \
        .given(
            clock := _Clock(),
            an_api := _an_api_answering_each(clock, [(SOME_SECONDS + 1, failure)]),
            a_client := _a_client(an_api, clock)
        ) \
        .when(
            lambda: _what_was_raised_by(a_client, within=SOME_SECONDS)
        ) \
        .then(
            all_of(_out_of_time(),
                   _attempts_made(an_api, 1))
        )


@pytest.mark.unit
def test_a_rejection_arriving_past_the_deadline_is_still_a_rejection() -> None:
    a_bad_request = anthropic.BadRequestError(
        "dont care", response=httpx2.Response(HTTPStatus.BAD_REQUEST, request=DONT_CARE_REQUEST),
        body=None)

    Scenario() \
        .given(
            clock := _Clock(),
            an_api := _an_api_answering_each(clock, [(SOME_SECONDS + 1, a_bad_request)]),
            a_client := _a_client(an_api, clock)
        ) \
        .when(
            lambda: _what_was_raised_by(a_client, within=SOME_SECONDS)
        ) \
        .then(
            _raised_as(RequestRejected)
        )


@pytest.mark.unit
def test_an_answer_arriving_a_moment_past_the_deadline_is_kept() -> None:
    # It was billed, and the agent's next turn ends on its bound.
    Scenario() \
        .given(
            clock := _Clock(),
            an_api := _an_api_answering_each(clock, [(SOME_SECONDS + 1, _an_answer())]),
            a_client := _a_client(an_api, clock)
        ) \
        .when(
            lambda: _asked(a_client, within=SOME_SECONDS)
        ) \
        .then(
            _the_turn_said(SOME_SAYING)
        )


@pytest.mark.unit
def test_a_failure_that_is_no_failure_to_answer_reaches_a_bounded_caller_as_raised() -> None:
    # Nothing to translate, so neither retried nor out of time: it arrives as it
    # was raised, and the cause under it is still there for whoever reads the log.
    some_cause = ValueError("some cause")
    some_failure = RuntimeError("some failure")
    some_failure.__cause__ = some_cause

    Scenario() \
        .given(
            clock := _Clock(),
            an_api := _an_api_answering_each(clock, [(SOME_SECONDS + 1, some_failure)]),
            a_client := _a_client(an_api, clock)
        ) \
        .when(
            lambda: _what_was_raised_by(a_client, within=SOME_SECONDS)
        ) \
        .then(
            all_of(raised_as_it_came(some_failure, some_cause),
                   _attempts_made(an_api, 1))
        )


@pytest.mark.unit
def test_an_attempt_the_time_ran_out_on_is_out_of_time() -> None:
    Scenario() \
        .given(
            clock := _Clock(),
            an_api := _an_api_answering_each(clock, [(0.0, _an_answer())]),
            a_client := _a_client(an_api, clock, bounded=_waited_for_too_long)
        ) \
        .when(
            lambda: _what_was_raised_by(a_client, within=SOME_SECONDS)
        ) \
        .then(
            _out_of_time()
        )


@pytest.mark.unit
def test_a_stream_the_time_ran_out_on_is_closed_without_its_answer_read() -> None:
    Scenario() \
        .given(
            an_api := _an_api_streaming(),
            a_client := _a_client(an_api, _Clock(), bounded=_waited_for_too_long,
                                  policy=_a_policy_that_streams())
        ) \
        .when(
            lambda: _what_was_raised_by(a_client, within=SOME_SECONDS)
        ) \
        .then(
            all_of(_out_of_time(),
                   _the_stream_was_closed_unread(an_api))
        )


@pytest.mark.unit
def test_a_stream_the_time_runs_out_on_while_it_is_read_is_left_at_the_next_event() -> None:
    # Told between two events, not only as it opens: a stream that keeps
    # sending would otherwise be read to its end by an attempt nobody waits for.
    told: list[threading.Event] = []

    Scenario() \
        .given(
            an_api := _an_api_streaming(told_after_the_first_event=told),
            a_client := _a_client(an_api, _Clock(), bounded=_told_while_read(told),
                                  policy=_a_policy_that_streams())
        ) \
        .when(
            lambda: _what_was_raised_by(a_client, within=SOME_SECONDS)
        ) \
        .then(
            all_of(_out_of_time(),
                   _the_stream_was_closed_unread(an_api),
                   _events_read(an_api, EVENTS_READ_BEFORE_TOLD + 1))
        )


# What the adapter waits for an attempt through: handed the attempt, which is
# handed its flag, and the seconds left.
type _Bounded = Callable[[Callable[[threading.Event], Message], float], Message]


def _a_client(api: Mock,
              clock: _Clock,
              bounded: _Bounded | None = None,
              policy: ModelPolicy | None = None) -> AnthropicLLMClient:
    """The adapter on `api`, keeping time by `clock`, with every attempt run in
    the asking thread and given all the time it takes - unless `bounded` says
    otherwise - and under a policy that names its model alone, unless `policy` says
    more."""
    return AnthropicLLMClient(settings_that_reach_no_api(),
                              policy or a_policy_naming_the_adapters_model(),
                              client=api,
                              now=clock.now,
                              sleep=clock.sleep,
                              jitter=lambda: NO_JITTER,
                              bounded=bounded if bounded is not None else _never_waited_out)


def _never_waited_out(attempt: Callable[[threading.Event], Message], _seconds: float) -> Message:
    return attempt(threading.Event())


def _waited_for_too_long(attempt: Callable[[threading.Event], Message],
                         _seconds: float) -> Message:
    """The wait ending before the attempt does: the attempt finds it was told
    so as soon as it looks, and the agent is out of time."""
    overrun = threading.Event()
    overrun.set()
    attempt(overrun)

    raise OutOfTime("dont care")


def _told_while_read(told: list[threading.Event]) -> _Bounded:
    """The wait ending while the attempt reads its stream: the flag is handed
    over unset, and kept in `told` for the stream to set between two events."""
    def bounded(attempt: Callable[[threading.Event], Message], _seconds: float) -> Message:
        overrun = threading.Event()
        told.append(overrun)
        attempt(overrun)

        raise OutOfTime("dont care")

    return bounded


def _an_answer() -> object:
    return a_message_as_anthropic_writes([TextBlock(type=TEXT_TYPE, text=SOME_SAYING)],
                                         stop_reason=END_TURN_STOP_REASON,
                                         input_tokens=DONT_CARE_TOKENS,
                                         output_tokens=DONT_CARE_TOKENS)


def _tries_left_were_said(captured: pytest.LogCaptureFixture,
                          expected: list[int]) -> Assertion[object]:
    """How many tries were left at each line saying the model is asked again, in
    order - and so how many such lines there were."""
    def assertion(_: object) -> bool:
        said = [getattr(record, "tries_left", None) for record in captured.records
                if record.getMessage() == ASKED_AGAIN]

        if said != expected:
            raise AssertionError(f"Expected the tries left to be said as {expected}, "
                                 f"got {said}")

        return True

    return assertion


def _the_failure_logged_ends(captured: pytest.LogCaptureFixture,
                             words: str) -> Assertion[object]:
    """The failure said in the API's own words, as the caller would be told it."""
    def assertion(_: object) -> bool:
        said = [str(getattr(record, "failure", None)) for record in captured.records
                if record.getMessage() == ASKED_AGAIN]

        if len(said) != 1 or not said[0].endswith(words):
            raise AssertionError(f"Expected one failure logged, ending [{words}], got "
                                 f"{said}")

        return True

    return assertion


def _unavailable(retry_after: float | None = None,
                 saying: str | None = None) -> anthropic.InternalServerError:
    headers = {RETRY_AFTER_HEADER: str(retry_after)} if retry_after is not None else {}

    return anthropic.InternalServerError(
        "dont care",
        response=httpx2.Response(HTTPStatus.SERVICE_UNAVAILABLE, headers=headers,
                                 request=DONT_CARE_REQUEST),
        body=(an_error_as_anthropic_writes(OVERLOADED_ERROR_TYPE, saying)
              if saying is not None else None))


def _an_api_answering_each(clock: _Clock, attempts: list[tuple[float, object]]) -> Mock:
    """An SDK client whose unstreamed attempts each take their time on `clock`
    and then answer or fail, in order - and which hands itself back from
    `with_options`, so every attempt is counted in one place. Specced against
    the SDK's own client and resource, so a rename of either fails here."""
    api = Mock(spec=anthropic.Anthropic)
    api.messages = Mock(spec=Messages)
    api.with_options.return_value = api
    taken = iter([clock.taking(seconds, then) for seconds, then in attempts])
    api.messages.create.side_effect = lambda *args, **kwargs: next(taken)(*args, **kwargs)

    return api


def _an_api_streaming(told_after_the_first_event: list[threading.Event] | None = None) -> Mock:
    """An SDK client whose stream opens and has events to give, counting each
    one read - and, given where the attempt's flag is kept, setting it once the
    first has been read. The client, the stream's manager and the stream each
    specced against the SDK's own."""
    api = Mock(spec=anthropic.Anthropic)
    api.messages = Mock(spec=Messages)
    api.with_options.return_value = api
    streaming = MagicMock(spec=MessageStream)
    streaming.events_read = 0

    def events() -> Iterator[Mock]:
        for read in range(EVENTS_IN_THE_STREAM):
            if told_after_the_first_event and read == EVENTS_READ_BEFORE_TOLD:
                flag, *_others = told_after_the_first_event
                flag.set()
            streaming.events_read += 1
            yield Mock()

    streaming.__iter__.side_effect = events
    opened = MagicMock(spec=MessageStreamManager)
    opened.__enter__.return_value = streaming
    api.messages.stream.return_value = opened

    return api


def _asked(client: AnthropicLLMClient, within: float | None) -> Turn:
    return client.converse([Ask(text=DONT_CARE_ASKED)], [a_tool_on_offer()], within=within)


def _the_turn_said(text: str) -> Assertion[Turn]:
    def assertion(turn: Turn) -> bool:
        if turn.text != text:
            raise AssertionError(f"Expected the turn to say [{text}], it said [{turn.text}].")

        return True

    return assertion


def _out_of_time() -> Assertion[Exception | None]:
    return _raised_as(OutOfTime)


def _asked_with(api: Mock, timeouts: list[httpx2.Timeout]) -> Assertion[object]:
    """Each attempt asked through `with_options`, its retries off and given the
    timeout listed, in order - and none through it where none is listed."""
    def assertion(_: object) -> bool:
        expected = [call(max_retries=0, timeout=timeout) for timeout in timeouts]
        if api.with_options.call_args_list != expected:
            raise AssertionError(f"Expected the attempts asked with [{expected}], got "
                                 f"[{api.with_options.call_args_list}].")

        return True

    return assertion


def _attempts_made(api: Mock, count: int) -> Assertion[object]:
    def assertion(_: object) -> bool:
        if api.messages.create.call_count != count:
            raise AssertionError(f"Expected [{count}] attempts made, got "
                                 f"[{api.messages.create.call_count}].")

        return True

    return assertion


def _slept(clock: _Clock, waits: list[float]) -> Assertion[object]:
    def assertion(_: object) -> bool:
        if clock.slept != waits:
            raise AssertionError(f"Expected waits of [{waits}] seconds, got [{clock.slept}].")

        return True

    return assertion


def _events_read(api: Mock, count: int) -> Assertion[object]:
    def assertion(_: object) -> bool:
        read = api.messages.stream.return_value.__enter__.return_value.events_read
        if read != count:
            raise AssertionError(f"Expected [{count}] events read before the stream was left, "
                                 f"got [{read}].")

        return True

    return assertion


def _the_stream_was_closed_unread(api: Mock) -> Assertion[object]:
    def assertion(_: object) -> bool:
        opened = api.messages.stream.return_value
        stream = opened.__enter__.return_value
        if not opened.__exit__.called or stream.get_final_message.called:
            raise AssertionError(
                f"Expected the stream left, closing it, with its answer never read; left: "
                f"[{opened.__exit__.called}], answer read: "
                f"[{stream.get_final_message.called}].")

        return True

    return assertion

"""That the double still stands for the API it stands in for.

Every case asks the real service. Some ask whether it still behaves as Argus's
adapter assumes - that a model given tools asks for one, that a call that did not
fit its tool may be sent back and is made again, that the schemas the loop offers
are accepted, that a repeated prefix is served from cache. The rest
compare it with the double - the error a refusal raises, and the message a
stream is read into. That the stored answers still parse needs no service, so
`llm_anthropic`'s own suite holds it.

Driven through the SDK rather than through Argus's adapter throughout. The
third party here is Anthropic, and a check routed through Argus's own code
would be checking Argus.
"""
from __future__ import annotations

from collections.abc import Iterator
from typing import Any, Final
from uuid import uuid4

import anthropic
import httpx2
import pytest
from agent_runtime.json_schema import (
    ADDITIONAL_PROPERTIES_KEY,
    OBJECT_TYPE,
    PROPERTIES_KEY,
    REQUIRED_KEY,
    STRING_TYPE,
    TYPE_KEY,
)
from anthropic.types import MessageParam, ToolParam
from anthropic_double.server import DEFAULT_BASE_URL
from anthropic_double.streaming import SSE_MEDIA_TYPE, from_stream
from argus_testkit import Assertion, Scenario, all_of, calling
from investigation_agent import investigator_tools
from llm_anthropic import (
    ASSISTANT_ROLE,
    CONTENT_KEY,
    DESCRIPTION_KEY,
    EPHEMERAL_CACHE,
    ID_KEY,
    INPUT_KEY,
    INPUT_SCHEMA_KEY,
    IS_ERROR_KEY,
    MAX_TOKENS,
    MAX_TOKENS_KEY,
    MESSAGES_KEY,
    MESSAGES_PATH,
    MODEL,
    MODEL_KEY,
    NAME_KEY,
    ROLE_KEY,
    STREAM_KEY,
    STRICT_KEY,
    TOOL_RESULT_TYPE,
    TOOL_USE_ID_KEY,
    TOOL_USE_STOP_REASON,
    TOOL_USE_TYPE,
    TOOLS_KEY,
    USER_ROLE,
    AnthropicSettings,
    to_tool,
)

from tests.framework.investigating import what_the_read_tier_offers_the_investigator

# These spend real tokens on every run. That is the point - a contract test
# that never talks to the third party is not a contract test - but it is why
# they live behind their own marker and not in `test_all`.
needs_the_real_api = pytest.mark.skipif(
    not AnthropicSettings().anthropic_api_key,
    reason="no ANTHROPIC_API_KEY: the real half of the contract cannot be checked"
)

SOME_MODEL_THAT_DOES_NOT_EXIST = "claude-not-a-real-model"

# Anthropic's API version, named rather than spelled inline for the reason the
# adapter names the rest of their vocabulary: it is a third party's string, and
# one declaration of it is one fact about them. Sent by hand only here - the
# SDK supplies its own, and the one request in this file that does not go
# through the SDK is the one whose bytes the SDK must not have touched.
ANTHROPIC_VERSION: Final = "2023-06-01"

# The rest of what that one request carries by hand, for the same reason: where
# Anthropic answers, the headers it reads the key, the version and the body's
# type from, and the type itself.
ANTHROPIC_BASE_URL: Final = "https://api.anthropic.com"
API_KEY_HEADER: Final = "x-api-key"
VERSION_HEADER: Final = "anthropic-version"
CONTENT_TYPE_HEADER: Final = "content-type"
JSON_MEDIA_TYPE: Final = "application/json"

# The id of a call written into a history by hand, in the form the API gives its own.
SOME_CALL_ID: Final = "toolu_01SomeCallShortOfItsEnd"

# Enough room for the model to say anything at all. The request is rejected on
# its schema before a token is generated, so what is being paid for here is the
# validation, not the answer.
ENOUGH_TO_SAY_ANYTHING = 8

# Phrased so that answering without the tool is not available: the model is
# asked for something only the log lines contain, over a window it was not
# given. A question it could answer from its own knowledge would make a
# `tool_use` turn the model's preference rather than the API's contract.
SOME_QUESTION_ONLY_THE_TOOL_ANSWERS = (
    "What did the service log between 2026-08-29T22:10:00Z and 2026-08-29T22:20:00Z? "
    "Use the tool to find out; do not guess."
)

# The two arguments that question's tool requires.
WINDOW_START: Final = "window_start"
WINDOW_END: Final = "window_end"

# A tool definition minimal enough to be free and specific enough that a model
# given it has an obvious reason to call it. The contract being checked is the
# shape of a tool-use turn, not the model's judgement about when to take one,
# so the question above leaves it no other way to answer.
TOOL_THE_MODEL_MUST_USE_TO_ANSWER: ToolParam = {
    NAME_KEY: "get_log_lines",
    DESCRIPTION_KEY: "Return the service's log lines for a time window.",
    STRICT_KEY: True,
    INPUT_SCHEMA_KEY: {
        TYPE_KEY: OBJECT_TYPE,
        PROPERTIES_KEY: {
            WINDOW_START: {TYPE_KEY: STRING_TYPE},
            WINDOW_END: {TYPE_KEY: STRING_TYPE}
        },
        REQUIRED_KEY: [WINDOW_START, WINDOW_END],
        ADDITIONAL_PROPERTIES_KEY: False
    }
}


def _what_the_investigator_offers() -> list[ToolParam]:
    """Every tool the loop offers, rendered by the `to_tool` the adapter sends."""
    return [
        to_tool(tool)
        for tool in investigator_tools(what_the_read_tier_offers_the_investigator())
    ]


@pytest.fixture
def double() -> Iterator[httpx2.Client]:
    with httpx2.Client(base_url=DEFAULT_BASE_URL, timeout=30.0) as control:
        control.post("/double-control/reset").raise_for_status()
        yield control
        control.post("/double-control/reset").raise_for_status()


@pytest.mark.contract
@needs_the_real_api
def test_the_real_api_still_answers_a_tool_call_with_a_tool_use_turn() -> None:
    # The second thing Argus asks of the API, and the one the Investigator's
    # loop is built on: given tools and a question it cannot answer without
    # them, the model asks for one. What is asserted is the turn's shape -
    # the stop reason that means "I am not finished", and a block carrying the
    # tool's name and an input that parses - because that shape is what the
    # loop dispatches on. Which window it asks for is judgement, measured by
    # the eval suite, and asserting it here would fail for the one reason that
    # is not a contract break.
    Scenario() \
        .given(
            real := anthropic.Anthropic(api_key=AnthropicSettings().anthropic_api_key)
        ) \
        .when(
            lambda: real.messages.create(
                model=MODEL,
                max_tokens=MAX_TOKENS,
                tools=[TOOL_THE_MODEL_MUST_USE_TO_ANSWER],
                messages=[{ROLE_KEY: USER_ROLE, CONTENT_KEY: SOME_QUESTION_ONLY_THE_TOOL_ANSWERS}]
            )
        ) \
        .then(all_of(
            _the_turn_stopped_for(TOOL_USE_STOP_REASON),
            _a_tool_was_asked_for(),
            _every_tool_asked_for_was("get_log_lines"),
            _every_tool_call_carried_an_input()
        ))


@pytest.mark.contract
@needs_the_real_api
def test_the_real_api_answers_a_call_sent_back_for_what_it_was_short_of() -> None:
    # What an answer that did not fit is asked for again with: the call as the
    # model wrote it, short of a key its strict tool requires, under a failed
    # result naming the key. Nothing offline can say the API takes such a call
    # back - the double answers whatever it is sent - and one that refused it
    # would turn every second asking into a rejected request.
    #
    # The call is written here rather than waited for, because a model cannot be
    # made to leave a key out. What is asserted is that the next turn makes it
    # again with both keys, which is the reason for sending it back.
    a_call_short_of_its_end: list[MessageParam] = [
        {ROLE_KEY: USER_ROLE, CONTENT_KEY: SOME_QUESTION_ONLY_THE_TOOL_ANSWERS},
        {ROLE_KEY: ASSISTANT_ROLE, CONTENT_KEY: [
            {TYPE_KEY: TOOL_USE_TYPE,
             ID_KEY: SOME_CALL_ID,
             NAME_KEY: TOOL_THE_MODEL_MUST_USE_TO_ANSWER[NAME_KEY],
             INPUT_KEY: {WINDOW_START: "2026-08-29T22:10:00Z"}}
        ]},
        {ROLE_KEY: USER_ROLE, CONTENT_KEY: [
            {TYPE_KEY: TOOL_RESULT_TYPE,
             TOOL_USE_ID_KEY: SOME_CALL_ID,
             IS_ERROR_KEY: True,
             CONTENT_KEY: f"{WINDOW_END} is missing. Answer again, whole."}
        ]}
    ]

    Scenario() \
        .given(
            real := anthropic.Anthropic(api_key=AnthropicSettings().anthropic_api_key)
        ) \
        .when(
            lambda: real.messages.create(
                model=MODEL,
                max_tokens=MAX_TOKENS,
                tools=[TOOL_THE_MODEL_MUST_USE_TO_ANSWER],
                messages=a_call_short_of_its_end
            )
        ) \
        .then(all_of(
            _the_turn_stopped_for(TOOL_USE_STOP_REASON),
            _a_tool_was_asked_for(),
            _every_tool_call_carried(WINDOW_START, WINDOW_END)
        ))


@pytest.mark.contract
@needs_the_real_api
def test_the_real_api_accepts_every_tool_the_investigator_offers() -> None:
    # The one thing about a tool offer that nothing offline can check. The
    # double never inspects a request, so it accepts any schema at all, and
    # `e2e_replay` serves an answer without one having been validated - which
    # means a schema the API rejects passes every free suite and fails only
    # when a real incident is investigated.
    #
    # What is offered is what the loop offers, rendered by the same `to_tool`
    # the adapter sends, because a schema written out by hand here would only
    # be checking this test's idea of the offer. The only assertion is that a
    # turn came back at all: the contract being checked is that the request was
    # accepted, and a rejection arrives as `BadRequestError` naming the tool and
    # the field, which is a better failure than any assertion could word.
    Scenario() \
        .given(
            real := anthropic.Anthropic(api_key=AnthropicSettings().anthropic_api_key)
        ) \
        .when(
            lambda: real.messages.create(
                model=MODEL,
                max_tokens=ENOUGH_TO_SAY_ANYTHING,
                tools=_what_the_investigator_offers(),
                messages=[{ROLE_KEY: USER_ROLE, CONTENT_KEY: "hi"}]
            )
        ) \
        .then(
            _the_request_was_accepted()
        )


@pytest.mark.contract
@needs_the_real_api
def test_the_real_api_still_serves_a_repeated_prefix_from_cache() -> None:
    # The other thing about a request that nothing offline can check. The
    # double neither reads a request nor reports usage, so a breakpoint that
    # the API silently ignores - a prefix under the model's minimum, a
    # parameter the SDK stopped sending - passes every free suite and shows up
    # only as a bill.
    #
    # Two identical requests, because that is the whole claim: the first pays
    # the write premium, the second reads what it wrote. What is offered is
    # what the loop offers, so the prefix under test is the real one - and it
    # is the tool schemas that carry it past the model's minimum cacheable
    # size, which is why they are here rather than a shorter stand-in.
    real = anthropic.Anthropic(api_key=AnthropicSettings().anthropic_api_key)
    offered = _what_the_investigator_offers()
    # A prefix no earlier run can already have cached. Both calls below share
    # it, so the claim is unchanged - but a second run of this suite inside the
    # cache's lifetime would otherwise find the prefix warm, read where it
    # meant to write, and fail as though the API had stopped caching.
    asked_only_this_run = f"{SOME_QUESTION_ONLY_THE_TOOL_ANSWERS} (run {uuid4().hex})"

    def ask() -> anthropic.types.Message:
        return real.messages.create(
            model=MODEL,
            max_tokens=ENOUGH_TO_SAY_ANYTHING,
            cache_control=EPHEMERAL_CACHE,
            tools=offered,
            messages=[{ROLE_KEY: USER_ROLE, CONTENT_KEY: asked_only_this_run}]
        )

    Scenario() \
        .given(
            asked_only_this_run
        ) \
        .when(
            lambda: [ask(), ask()]
        ) \
        .then(
            _the_prefix_was_written_then_read()
        )


@pytest.mark.contract
@needs_the_real_api
def test_a_rejected_request_raises_the_same_error_class_from_both(
    double: httpx2.Client
) -> None:
    # Not the same *request* - the double never inspects one, so it cannot
    # reject a bad model on its own. What is compared is the rejection: given
    # an equivalent refusal, does the SDK raise the same class? That is what
    # a test seeding a status on the double is entitled to assume.
    real = anthropic.Anthropic(api_key=AnthropicSettings().anthropic_api_key, max_retries=0)
    replaying = anthropic.Anthropic(
        api_key="not-used", base_url=DEFAULT_BASE_URL, max_retries=0
    )

    Scenario() \
        .given(
            calling(lambda: double.post("/double-control/seed", json={"status": 404}))
        ) \
        .when(
            lambda: [
                _the_error_from(real, model=SOME_MODEL_THAT_DOES_NOT_EXIST),
                _the_error_from(replaying, model=MODEL)
            ]
        ) \
        .then(
            _both_refusals_were_the_same_class()
        )


@pytest.mark.contract
@needs_the_real_api
def test_the_doubles_reader_assembles_a_real_stream_as_the_sdk_does() -> None:
    # The one piece of Argus that reads a vendor's wire format by hand. The
    # double serves a stored message as events and reads real events back into
    # one, and Code-Fix's every call goes through the second of those - so a
    # stream the SDK understands and `from_stream` does not is an agent that
    # silently stops working, which is exactly how it was found the first time.
    #
    # Both parsers are handed the *same* bytes rather than two calls' worth:
    # the model's wording differs between calls, and a comparison of two
    # answers would report that as a contract break. What is compared is the
    # message each built from one real stream - the blocks, in order, the tool
    # calls with their parsed arguments, the stop reason, and every count -
    # because those are what the adapter reads and what a recording stores.
    Scenario() \
        .given(
            real_events := _a_real_streamed_answer()
        ) \
        .when(
            lambda: (from_stream(real_events), _as_the_sdk_reads(real_events))
        ) \
        .then(_both_readers_agreed())


def _the_turn_stopped_for(reason: str) -> Assertion[anthropic.types.Message]:
    def assertion(answer: anthropic.types.Message) -> bool:
        if answer.stop_reason != reason:
            raise AssertionError(f"Expected [{reason}], got [{answer.stop_reason}].")

        return True

    return assertion


def _a_tool_was_asked_for() -> Assertion[anthropic.types.Message]:
    def assertion(answer: anthropic.types.Message) -> bool:
        if not _the_tool_calls_in(answer):
            raise AssertionError(
                f"Expected at least one tool call, the turn carried "
                f"{[block.type for block in answer.content]}."
            )

        return True

    return assertion


def _every_tool_asked_for_was(name: str) -> Assertion[anthropic.types.Message]:
    def assertion(answer: anthropic.types.Message) -> bool:
        named = [call.name for call in _the_tool_calls_in(answer)]

        if any(called != name for called in named):
            raise AssertionError(f"Expected every call to be [{name}], got {named}.")

        return True

    return assertion


def _every_tool_call_carried_an_input() -> Assertion[anthropic.types.Message]:
    def assertion(answer: anthropic.types.Message) -> bool:
        unparsed = [
            call.name for call in _the_tool_calls_in(answer) if not isinstance(call.input, dict)
        ]

        if unparsed:
            raise AssertionError(f"Expected every input to parse, {unparsed} did not.")

        return True

    return assertion


def _every_tool_call_carried(*keys: str) -> Assertion[anthropic.types.Message]:
    def assertion(answer: anthropic.types.Message) -> bool:
        inputs = [call.input for call in _the_tool_calls_in(answer)]

        if any(sorted(given) != sorted(keys) for given in inputs):
            raise AssertionError(f"Expected every call to carry {sorted(keys)}, got {inputs}.")

        return True

    return assertion


def _the_request_was_accepted() -> Assertion[anthropic.types.Message]:
    """That a turn came back at all.

    The whole claim: a rejected schema arrives as a `BadRequestError` naming
    the tool and the field, which says more than any assertion here could.
    """
    def assertion(answer: anthropic.types.Message) -> bool:
        if answer.stop_reason is None:
            raise AssertionError("Expected a finished turn, got one with no stop reason.")

        return True

    return assertion


def _the_prefix_was_written_then_read() -> Assertion[list[anthropic.types.Message]]:
    def assertion(asked_twice: list[anthropic.types.Message]) -> bool:
        wrote, read = asked_twice

        if not wrote.usage.cache_creation_input_tokens:
            raise AssertionError(
                f"Expected the first request to write the prefix to cache, its usage was "
                f"{wrote.usage}."
            )

        if not read.usage.cache_read_input_tokens:
            raise AssertionError(
                f"Expected the second request to read it back, its usage was {read.usage}."
            )

        return True

    return assertion


def _both_refusals_were_the_same_class() -> Assertion[list[Exception]]:
    def assertion(refusals: list[Exception]) -> bool:
        from_the_real_api, from_the_double = refusals

        if type(from_the_double) is not type(from_the_real_api):
            raise AssertionError(
                f"Expected the double to raise [{type(from_the_real_api).__name__}], "
                f"got [{type(from_the_double).__name__}]."
            )

        return True

    return assertion


def _the_error_from(client: anthropic.Anthropic, model: str) -> Exception:
    try:
        client.messages.create(
            model=model, max_tokens=8, messages=[{ROLE_KEY: USER_ROLE, CONTENT_KEY: "hi"}]
        )
    except Exception as error:
        return error

    raise AssertionError(f"Expected {model} to be rejected, but the call succeeded.")


def _the_tool_calls_in(answer: anthropic.types.Message) -> list[anthropic.types.ToolUseBlock]:
    """The tool-use blocks of one turn, which is what a loop dispatches on.

    A turn carries thinking and text blocks alongside them, so the calls are
    selected by type rather than by position - and a model may ask for several
    tools in one turn, which is why this is a list and not the first match.
    """
    return [block for block in answer.content if block.type == TOOL_USE_TYPE]


def _a_real_streamed_answer() -> str:
    """One streamed tool-use turn from the real API, as bytes off the wire.

    Asked with a plain client rather than through the SDK, because the SDK's
    whole job here is to be the second opinion: a stream it had already
    parsed would make this a test of one parser run twice.

    Tools and a question only they answer, for the reason the unstreamed case
    uses them - a tool-use turn is the shape Code-Fix's loop dispatches on,
    and it carries the block type whose arguments arrive split across deltas,
    which is the part of the assembly with something to get wrong.
    """
    with httpx2.Client(base_url=ANTHROPIC_BASE_URL, timeout=120.0) as client:
        answer = client.post(
            MESSAGES_PATH,
            headers={
                API_KEY_HEADER: AnthropicSettings().anthropic_api_key,
                VERSION_HEADER: ANTHROPIC_VERSION,
                CONTENT_TYPE_HEADER: JSON_MEDIA_TYPE
            },
            json={
                MODEL_KEY: MODEL,
                MAX_TOKENS_KEY: MAX_TOKENS,
                STREAM_KEY: True,
                TOOLS_KEY: [TOOL_THE_MODEL_MUST_USE_TO_ANSWER],
                MESSAGES_KEY: [
                    {ROLE_KEY: USER_ROLE, CONTENT_KEY: SOME_QUESTION_ONLY_THE_TOOL_ANSWERS}
                ]
            }
        )

    answer.raise_for_status()

    return answer.text


def _as_the_sdk_reads(events: str) -> anthropic.types.Message:
    """The same events, assembled by the vendor's own parser.

    Served back to the SDK from memory rather than from a second call, so that
    the two readers are given one stream and can be compared field by field.
    """
    def serve(dont_care_request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(
            200, content=events.encode(), headers={CONTENT_TYPE_HEADER: SSE_MEDIA_TYPE}
        )

    replayed = anthropic.Anthropic(
        api_key=AnthropicSettings().anthropic_api_key,
        http_client=httpx2.Client(transport=httpx2.MockTransport(serve))
    )

    with replayed.messages.stream(
        model=MODEL,
        max_tokens=MAX_TOKENS,
        tools=[TOOL_THE_MODEL_MUST_USE_TO_ANSWER],
        messages=[{ROLE_KEY: USER_ROLE, CONTENT_KEY: SOME_QUESTION_ONLY_THE_TOOL_ANSWERS}]
    ) as streamed:
        return streamed.get_final_message()


def _without_absent_fields(value: Any) -> Any:
    """The same structure, less every key whose value is null.

    A field the wire never sends and the SDK defaults to `None` is not a
    disagreement between two readers - it is one reader having a schema. The
    SDK's dump carries several (`citations`, `parsed_output`, `caller`,
    `toolset_name`, `server_tool_use`), and comparing them would report the
    library's defaults as a contract break on the first run.

    Dropped rather than listed, and dropped recursively, because the point is
    to be indifferent to fields nobody sent. A field the API starts sending
    *with a value* still fails, which is the property worth having: this goes
    quiet about absence and stays loud about difference.
    """
    if isinstance(value, dict):
        return {
            key: _without_absent_fields(held)
            for key, held in value.items() if held is not None
        }

    if isinstance(value, list):
        return [_without_absent_fields(held) for held in value]

    return value


def _both_readers_agreed() -> Assertion[tuple[dict[str, Any], anthropic.types.Message]]:
    """That the double's reader built what the SDK's reader built.

    Compared as whole structures rather than field by field, so a field the
    API adds later is covered the day it appears rather than the day somebody
    remembers to assert it.

    Ours is put through the vendor's own model before being dumped. It is the
    plain mapping a recording holds, and the SDK's is a `Message` - so dumping
    only one of them would compare a parsed object against an unparsed one and
    report every default the library fills in. Validating ours first is also
    the stronger check: a mapping the SDK's model refuses is one no recording
    should hold.
    """
    def assertion(read: tuple[dict[str, Any], anthropic.types.Message]) -> bool:
        ours, theirs = read

        assembled = _without_absent_fields(
            anthropic.types.Message.model_validate(ours).model_dump(mode="json")
        )
        expected = _without_absent_fields(theirs.model_dump(mode="json"))

        differing = sorted(
            field for field in set(assembled) | set(expected)
            if assembled.get(field) != expected.get(field)
        )
        if differing:
            raise AssertionError(
                f"Expected the double's reader to build what the SDK builds, and "
                f"they differ on {differing}. Ours: {assembled}. "
                f"The SDK's: {expected}."
            )

        return True

    return assertion

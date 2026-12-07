"""Sending a turn's thinking back, as the model sent it.

On the models Argus runs, a thinking block sent back unchanged stays in the
model's context - but only while everything before it is the same, byte for
byte, as when it was made: the system prompt, the tools offered and every
earlier message. Argus resends a turn as it read it - text joined, arguments
repaired, escapes resolved - and that is not what the model sent, so a block
sent beside it would be bound to a history that never existed. Sent back at
all, a turn goes back as its own blocks, in their order and to the byte.

Off unless a client is told otherwise: whether the reasoning carried over is
worth what it costs is the eval's to measure, and until it has, every request
is today's. The eval asks a client for it by a constructor's argument, which a
deployment cannot set.
"""

from __future__ import annotations

from unittest.mock import Mock

import pytest
from anthropic.types import (
    ContentBlock,
    Message,
    MessageParam,
    StopReason,
    TextBlock,
    ThinkingBlock,
    ToolUseBlock,
)
from argus_testkit import Assertion, Scenario, all_of, the_answer_was
from core.models import (
    Ask,
    Exchange,
    ModelPolicy,
    ToolCall,
    ToolDefinition,
    ToolResult,
    ToolResults,
    Transcript,
    Turn,
    Verbatim,
)
from llm_anthropic import (
    ASSISTANT_ROLE,
    CONTENT_KEY,
    END_TURN_STOP_REASON,
    ID_KEY,
    INPUT_KEY,
    MESSAGES_KEY,
    NAME_KEY,
    ROLE_KEY,
    TEXT_KEY,
    TEXT_TYPE,
    THINKING_TYPE,
    TOOL_USE_STOP_REASON,
    TOOL_USE_TYPE,
    TYPE_FIELD,
    AnthropicLLMClient,
    to_messages,
    to_turn,
)
from pydantic import JsonValue

from llm_anthropic_test.framework.anthropic_world import a_message_as_anthropic_writes
from llm_anthropic_test.framework.llm import an_api_that_answers, settings_that_reach_no_api

SOME_THOUGHT = "The flag switched a minute before the errors began."
SOME_OTHER_THOUGHT = "The second deploy changed nothing the errors touch."
SOME_SIGNATURE = "some-signature"
SOME_OTHER_SIGNATURE = "some-other-signature"
SOME_CALL_ID = "toolu_01"
SOME_OTHER_CALL_ID = "toolu_02"
SOME_TOOL = "get_logs"
SOME_MODEL = "claude-sonnet-5-5"

# Three tools to offer, by name alone: what they do does not matter here.
DONT_CARE_DESCRIPTION = "dont care what it does"
SOME_OFFER = ToolDefinition(name="get_logs", description=DONT_CARE_DESCRIPTION, properties={},
                            required=[])
SOME_OTHER_OFFER = ToolDefinition(name="get_metrics", description=DONT_CARE_DESCRIPTION,
                                  properties={}, required=[])
A_THIRD_OFFER = ToolDefinition(name="weigh_lead", description=DONT_CARE_DESCRIPTION,
                               properties={}, required=[])
SOME_CONTENT = "22:14 flag switched"

# What two requests' system prompt and tools are bound to, as the adapter names
# it: only whether two are the same matters here, never how it is written.
SOME_BINDING = "some-binding"
SOME_OTHER_BINDING = "some-other-binding"

# The words Argus writes after a turn that said nothing, so that the turn is
# not an empty message. MIRRORED FROM THE ADAPTER - NOT AN ARBITRARY VALUE.
THE_PLACEHOLDER = "(This turn said nothing.)"

# The request field and its value that ask the API to drop a block whose
# history changed, rather than refuse the request. MIRRORED FROM ANTHROPIC'S
# REFERENCE - NOT ARBITRARY VALUES.
BLOCK_BINDING_KEY = "block_binding"
DROP_BLOCK = {"prefix_mismatch_behavior": "drop_block"}
THE_BINDING_BETA = "thinking-binding-controls-2026-08-01"

# Where a response lists what the API did to its request, and the entry for a
# thought it dropped. MIRRORED FROM ANTHROPIC'S REFERENCE - NOT ARBITRARY VALUES.
INPUT_TRANSFORMATIONS = "input_transformations"
THOUGHT_DROPPED = "thinking_dropped"


def _a_thought(thought: str, signature: str) -> dict[str, JsonValue]:
    return {TYPE_FIELD: THINKING_TYPE, "thinking": thought, "signature": signature}


def _a_call(call_id: str, arguments: dict[str, JsonValue]) -> dict[str, JsonValue]:
    return {TYPE_FIELD: TOOL_USE_TYPE, ID_KEY: call_id, NAME_KEY: SOME_TOOL, INPUT_KEY: arguments}


@pytest.mark.unit
def test_a_turn_read_to_be_sent_back_keeps_every_block_as_it_arrived_in_order() -> None:
    # Interleaved: the reasoning between two calls belongs between them.
    some_arguments: dict[str, JsonValue] = {"window_start": "2026-03-02T10:05:00Z"}

    Scenario() \
        .given(
            some_message := _a_message_of(
                ThinkingBlock(type=THINKING_TYPE, thinking=SOME_THOUGHT, signature=SOME_SIGNATURE),
                ToolUseBlock(type=TOOL_USE_TYPE, id=SOME_CALL_ID, name=SOME_TOOL,
                             input={**some_arguments}),
                ThinkingBlock(type=THINKING_TYPE, thinking=SOME_OTHER_THOUGHT,
                              signature=SOME_OTHER_SIGNATURE),
                ToolUseBlock(type=TOOL_USE_TYPE, id=SOME_OTHER_CALL_ID, name=SOME_TOOL,
                             input={**some_arguments})
            )
        ) \
        .when(
            lambda: to_turn(some_message, bound_to=SOME_BINDING)
        ) \
        .then(
            _kept_verbatim(Verbatim(blocks=(
                _a_thought(SOME_THOUGHT, SOME_SIGNATURE),
                _a_call(SOME_CALL_ID, some_arguments),
                _a_thought(SOME_OTHER_THOUGHT, SOME_OTHER_SIGNATURE),
                _a_call(SOME_OTHER_CALL_ID, some_arguments)
            ), bound_to=SOME_BINDING))
        )


@pytest.mark.unit
def test_a_turn_read_to_be_sent_back_counts_the_thoughts_its_request_had_dropped() -> None:
    # A sample whose thoughts were dropped measured less than it was sent: the
    # count travels with the turn, to the trace and the eval's pool.
    some_thoughts_dropped = 2
    the_drops_listed = [{TYPE_FIELD: THOUGHT_DROPPED, "path": f"messages.{at}.content.0",
                         "reason": "prefix_binding_mismatch"}
                        for at in range(some_thoughts_dropped)]
    some_other_transformation = {TYPE_FIELD: "thinking_mismatch_allowed", "path": "messages.5",
                                 "reason": "prefix_binding_mismatch"}
    some_message = _a_message_of(TextBlock(type=TEXT_TYPE, text=SOME_CONTENT))
    a_message_listing_drops = Message.model_validate({
        **some_message.model_dump(),
        INPUT_TRANSFORMATIONS: [*the_drops_listed, some_other_transformation]
    })

    Scenario() \
        .given(a_message_listing_drops) \
        .when(
            lambda: to_turn(a_message_listing_drops, bound_to=SOME_BINDING)
        ) \
        .then(
            _dropped(some_thoughts_dropped)
        )


@pytest.mark.unit
def test_a_turn_not_read_to_be_sent_back_keeps_nothing_of_how_it_arrived() -> None:
    # Today's turn, and today's record of it.
    Scenario() \
        .given(
            some_message := _a_message_of(
                ThinkingBlock(type=THINKING_TYPE, thinking=SOME_THOUGHT, signature=SOME_SIGNATURE),
                TextBlock(type=TEXT_TYPE, text=SOME_CONTENT)
            )
        ) \
        .when(
            lambda: to_turn(some_message)
        ) \
        .then(
            _kept_verbatim(None)
        )


@pytest.mark.unit
def test_a_turn_sent_back_goes_as_its_own_blocks_not_as_argus_read_it() -> None:
    # Argus's reading resolves an escape the model wrote and joins its words;
    # the turn sent back is the one the model wrote.
    some_text_as_written = "the flag is \\u00e9t\\u00e9"
    its_blocks = (_a_thought(SOME_THOUGHT, SOME_SIGNATURE),
                  _a_text(some_text_as_written))

    Scenario() \
        .given(
            some_transcript := [_a_turn_kept_as(its_blocks, SOME_BINDING,
                                                read_as="the flag is été")]
        ) \
        .when(
            lambda: to_messages(some_transcript, echo_under=SOME_BINDING)
        ) \
        .then(
            the_answer_was([{ROLE_KEY: ASSISTANT_ROLE, CONTENT_KEY: list(its_blocks)}])
        )


@pytest.mark.unit
def test_after_the_tools_change_no_thought_from_before_is_sent_and_every_one_after_is() -> None:
    # A block is bound to the tools it was made under. Argus adds one tool
    # mid-investigation, once; the turns before that are a leading run, and
    # leaving their thoughts out, oldest first, keeps every later one valid.
    some_arguments: dict[str, JsonValue] = {}
    the_earlier_call = _a_call(SOME_CALL_ID, some_arguments)
    the_later_call = _a_call(SOME_OTHER_CALL_ID, some_arguments)
    the_later_thought = _a_thought(SOME_OTHER_THOUGHT, SOME_OTHER_SIGNATURE)

    Scenario() \
        .given(
            some_transcript := _a_transcript_of(
                _a_turn_kept_as((_a_thought(SOME_THOUGHT, SOME_SIGNATURE), the_earlier_call),
                                SOME_BINDING),
                _the_results_for(SOME_CALL_ID),
                _a_turn_kept_as((the_later_thought, the_later_call), SOME_OTHER_BINDING),
                _the_results_for(SOME_OTHER_CALL_ID)
            )
        ) \
        .when(
            lambda: to_messages(some_transcript, echo_under=SOME_OTHER_BINDING)
        ) \
        .then(
            all_of(
                _the_assistant_said(0, [the_earlier_call]),
                _the_assistant_said(1, [the_later_thought, the_later_call])
            )
        )


@pytest.mark.unit
def test_a_turn_that_only_thought_is_sent_back_with_its_thought_and_then_the_placeholder(
) -> None:
    # Its block's history ends before its own message, so words after it leave
    # the block valid - and written the same way on every request, every later
    # block's history stays the same too.
    the_thought = _a_thought(SOME_THOUGHT, SOME_SIGNATURE)

    Scenario() \
        .given(
            some_transcript := [_a_turn_kept_as((the_thought,), SOME_BINDING, read_as="")]
        ) \
        .when(
            lambda: to_messages(some_transcript, echo_under=SOME_BINDING)
        ) \
        .then(
            the_answer_was([{ROLE_KEY: ASSISTANT_ROLE, CONTENT_KEY: [
                the_thought, {TYPE_FIELD: TEXT_TYPE, TEXT_KEY: THE_PLACEHOLDER}
            ]}])
        )


@pytest.mark.unit
def test_a_turn_kept_verbatim_goes_back_as_argus_read_it_when_nothing_is_sent_back() -> None:
    # A transcript holding a kept turn, rendered for a client that sends no
    # thinking back, is today's request.
    some_text = "the flag switched"

    Scenario() \
        .given(
            some_transcript := [_a_turn_kept_as(
                (_a_thought(SOME_THOUGHT, SOME_SIGNATURE),
                 _a_text(some_text)),
                SOME_BINDING, read_as=some_text)]
        ) \
        .when(
            lambda: to_messages(some_transcript)
        ) \
        .then(
            the_answer_was([{ROLE_KEY: ASSISTANT_ROLE, CONTENT_KEY: [
                {TYPE_FIELD: TEXT_TYPE, TEXT_KEY: some_text}
            ]}])
        )


@pytest.mark.unit
@pytest.mark.parametrize("later_offers, kept", [
    ((SOME_OTHER_OFFER, SOME_OFFER), True),
    ((SOME_OFFER, SOME_OTHER_OFFER, A_THIRD_OFFER), False)
], ids=["the-same-tools-in-another-order", "a-tool-added"])
def test_a_thought_is_sent_back_only_beside_the_tools_it_was_made_beside(
        later_offers: tuple[ToolDefinition, ...], *, kept: bool) -> None:
    # The API binds a thought to the tools as a set by name: the same set in
    # another order keeps it, and one tool more leaves it out.
    some_api = an_api_that_answers()
    some_api.messages.create.return_value = _a_message_of(
        ThinkingBlock(type=THINKING_TYPE, thinking=SOME_THOUGHT, signature=SOME_SIGNATURE),
        TextBlock(type=TEXT_TYPE, text=SOME_CONTENT)
    )
    a_client = AnthropicLLMClient(settings_that_reach_no_api(),
                                  policy=ModelPolicy(model=SOME_MODEL),
                                  client=some_api, echo_thinking=True)
    some_question = Ask(text=SOME_CONTENT)

    Scenario() \
        .given(
            the_first_turn := a_client.converse([some_question], [SOME_OFFER, SOME_OTHER_OFFER])
        ) \
        .when(
            lambda: a_client.converse([some_question, the_first_turn, some_question],
                                      list(later_offers))
        ) \
        .then(
            _the_thought_was_sent_back(some_api, kept=kept)
        )


@pytest.mark.unit
def test_a_client_sending_thinking_back_asks_for_a_changed_history_s_block_dropped() -> None:
    # The net under the strip: an edit nobody knew Argus made degrades the
    # request rather than failing it, whatever the account's age.
    some_api = an_api_that_answers()
    a_client = AnthropicLLMClient(settings_that_reach_no_api(),
                                  policy=ModelPolicy(model=SOME_MODEL),
                                  client=some_api, echo_thinking=True)

    Scenario() \
        .given(some_transcript := [Ask(text=SOME_CONTENT)]) \
        .when(lambda: a_client.converse(some_transcript, [])) \
        .then(_the_request_asked_for_drops(some_api, asked=True))


@pytest.mark.unit
def test_a_client_told_nothing_asks_nothing_of_how_blocks_are_bound() -> None:
    # Today's request: no field, and no beta header.
    some_api = an_api_that_answers()
    a_client = AnthropicLLMClient(settings_that_reach_no_api(),
                                  policy=ModelPolicy(model=SOME_MODEL),
                                  client=some_api)

    Scenario() \
        .given(some_transcript := [Ask(text=SOME_CONTENT)]) \
        .when(lambda: a_client.converse(some_transcript, [])) \
        .then(_the_request_asked_for_drops(some_api, asked=False))


def _the_thought_was_sent_back(api: Mock, *, kept: bool) -> Assertion[Turn]:
    """The last request sent the first turn's thought back, or left it out."""
    def assertion(_: Turn) -> bool:
        messages = api.messages.create.call_args.kwargs[MESSAGES_KEY]
        said = [message[CONTENT_KEY] for message in messages
                if message[ROLE_KEY] == ASSISTANT_ROLE]
        sent = any(block[TYPE_FIELD] == THINKING_TYPE for block in said[0])

        if sent != kept:
            raise AssertionError(f"Expected the first turn's thought "
                                 f"{'sent back' if kept else 'left out'}, and it was "
                                 f"{'sent back' if sent else 'left out'}: {said[0]}.")

        return True

    return assertion


def _a_text(text: str) -> dict[str, JsonValue]:
    return {TYPE_FIELD: TEXT_TYPE, TEXT_KEY: text}


def _the_call_in(block: dict[str, JsonValue]) -> ToolCall:
    """A call block read back as the call it asked for."""
    call_id, name, arguments = block[ID_KEY], block[NAME_KEY], block[INPUT_KEY]
    if not (isinstance(call_id, str) and isinstance(name, str)
            and isinstance(arguments, dict)):
        raise AssertionError(f"Expected a call block, got {block}.")

    return ToolCall(id=call_id, name=name, arguments=arguments)


def _a_message_of(*blocks: ContentBlock) -> Message:
    dont_care_tokens = 1
    asked_for_something = any(isinstance(block, ToolUseBlock) for block in blocks)
    stop: StopReason = TOOL_USE_STOP_REASON if asked_for_something else END_TURN_STOP_REASON

    return a_message_as_anthropic_writes(list(blocks), stop_reason=stop,
                                         input_tokens=dont_care_tokens,
                                         output_tokens=dont_care_tokens)


def _a_transcript_of(*exchanges: Exchange) -> Transcript:
    return list(exchanges)


def _a_turn_kept_as(blocks: tuple[dict[str, JsonValue], ...],
                    bound_to: str,
                    read_as: str = "dont care what Argus read") -> Turn:
    """A turn as Argus read it, holding the blocks it arrived as. Its calls are
    the blocks' own, so a transcript built of it answers them."""
    dont_care_tokens = 1
    calls = [_the_call_in(block) for block in blocks if block[TYPE_FIELD] == TOOL_USE_TYPE]

    return Turn(text=read_as, tool_calls=calls, input_tokens=dont_care_tokens,
                output_tokens=dont_care_tokens,
                verbatim=Verbatim(blocks=blocks, bound_to=bound_to))


def _the_results_for(call_id: str) -> ToolResults:
    return ToolResults(results=[ToolResult(call_id=call_id, content=SOME_CONTENT)])


def _kept_verbatim(expected: Verbatim | None) -> Assertion[Turn]:
    """The turn kept exactly this of how it arrived."""
    def assertion(turn: Turn) -> bool:
        if turn.verbatim != expected:
            raise AssertionError(f"Expected the turn to keep {expected} of how it arrived, and "
                                 f"it kept {turn.verbatim}.")

        return True

    return assertion


def _dropped(expected: int) -> Assertion[Turn]:
    """The turn counted this many thoughts dropped from its request."""
    def assertion(turn: Turn) -> bool:
        counted = turn.verbatim.dropped if turn.verbatim is not None else None

        if counted != expected:
            raise AssertionError(f"Expected the turn to count {expected} thoughts dropped from "
                                 f"its request, and it counted {counted}.")

        return True

    return assertion


def _the_assistant_said(nth: int,
                        expected: list[dict[str, JsonValue]]) -> Assertion[list[MessageParam]]:
    """The `nth` message from the model was sent back holding exactly these
    blocks."""
    def assertion(messages: list[MessageParam]) -> bool:
        said = [message[CONTENT_KEY] for message in messages
                if message[ROLE_KEY] == ASSISTANT_ROLE]

        if said[nth] != expected:
            raise AssertionError(f"Expected the model's message {nth} to be sent back as "
                                 f"{expected}, and it was sent back as {said[nth]}.")

        return True

    return assertion


def _the_request_asked_for_drops(api: Mock, *, asked: bool) -> Assertion[Turn]:
    """The request asked, or did not, for a block whose history changed to be
    dropped - the field and the beta header it needs, together."""
    def assertion(_: Turn) -> bool:
        sent = api.messages.create.call_args.kwargs
        binding = sent["thinking"].get(BLOCK_BINDING_KEY)
        beta = THE_BINDING_BETA in str(sent.get("extra_headers", {}))

        if (binding == DROP_BLOCK) != asked or beta != asked:
            raise AssertionError(
                f"Expected the request {'to' if asked else 'not to'} ask for drops, with the "
                f"beta header; it sent {BLOCK_BINDING_KEY} {binding} and the header "
                f"{'with' if beta else 'without'} {THE_BINDING_BETA}.")

        return True

    return assertion

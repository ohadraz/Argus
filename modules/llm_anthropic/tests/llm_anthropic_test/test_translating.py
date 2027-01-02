"""How Argus's own types cross to Anthropic's wire and back, with no client.

Three translations, each the only place its side of the boundary is spelled.
A conversation Argus is holding becomes the messages a request carries
(`to_messages`), resent whole on every turn because the API keeps no state; a
tool described in Argus's terms becomes the offer the model reads (`to_tool`);
and an answer becomes the `Turn` the loop dispatches on, counts a budget from
and narrates (`to_turn`). Offline, because what is under test is the
translation, not the call.

The types on Argus's side are its own for a reason. A loop that appended
vendor-shaped dictionaries would put Anthropic one module further up than the
adapter, and the next provider would be a rewrite of the loop rather than of
the adapter; a turn that was the SDK's `Message` passed along would have the
loop, the budget and narration written against a vendor's response shape.

The offer is where the strictness rules live: a schema that forgets
`additionalProperties` silently stops being strict, and nothing downstream
notices until the model sends an argument nobody handles.

A notice - Argus's own word between two turns - goes outside every tool result,
on the channel the model takes (`a_notice_channel_for`). And a turn read to be
sent back keeps its blocks as they arrived, so it goes back as the model sent
it rather than as Argus read it: a thought sent beside anything else would be
bound to a history that never existed.
"""

from __future__ import annotations

import copy
import json
import logging
from typing import Any, Final

import pytest
from agent_runtime import (
    Ask,
    Exchange,
    Notice,
    ToolCall,
    ToolDefinition,
    ToolResult,
    ToolResults,
    Transcript,
    Turn,
    Verbatim,
)
from agent_runtime.json_schema import (
    ADDITIONAL_PROPERTIES_KEY,
    ARRAY_TYPE,
    OBJECT_TYPE,
    PROPERTIES_KEY,
    REQUIRED_KEY,
    STRING_TYPE,
    TYPE_KEY,
)
from anthropic.types import (
    ContentBlock,
    Message,
    MessageParam,
    StopReason,
    TextBlock,
    ThinkingBlock,
    ToolParam,
    ToolUseBlock,
)
from argus_testkit import (
    Assertion,
    Scenario,
    all_of,
    an_error_was_raised,
    attempting,
    calling,
    one_record_was_logged,
    the_answer_was,
    the_error_mentioned,
)
from llm_anthropic import (
    ASSISTANT_ROLE,
    CONTENT_KEY,
    DESCRIPTION_KEY,
    END_TURN_STOP_REASON,
    EPHEMERAL_CACHE,
    ID_KEY,
    INPUT_KEY,
    INPUT_SCHEMA_KEY,
    INPUT_TRANSFORMATIONS_KEY,
    IS_ERROR_KEY,
    NAME_KEY,
    ROLE_KEY,
    STRICT_KEY,
    SYSTEM_ROLE,
    TAKE_A_SYSTEM_MESSAGE,
    TEXT_KEY,
    TEXT_TYPE,
    THINKING_DROPPED_TYPE,
    THINKING_TYPE,
    TOOL_RESULT_TYPE,
    TOOL_USE_ID_KEY,
    TOOL_USE_STOP_REASON,
    TOOL_USE_TYPE,
    TYPE_FIELD,
    USER_ROLE,
    NoticeChannel,
    a_notice_channel_for,
    to_messages,
    to_tool,
    to_turn,
)
from pydantic import JsonValue

from llm_anthropic_test.framework.anthropic_world import (
    CACHE_CONTROL_KEY,
    a_message_as_anthropic_writes,
    a_message_of,
)
from llm_anthropic_test.framework.builders import a_result_then_a_notice

# The logger the translation writes under: its module's name.
THE_TRANSLATION: Final = "llm_anthropic.translating"

# What the translation says when it gives an argument back out of a tag, and
# the fields the line names. MIRRORED FROM THE TRANSLATION - NOT ARBITRARY
# VALUES.
A_RECOVERY_IS_SAID_AS: Final = "tool argument recovered from tag form"
THE_TOOL_IT_NAMES: Final = "tool"
THE_ARGUMENT_GIVEN_BACK: Final = "argument"
THE_ARGUMENT_IT_WAS_INSIDE: Final = "written_inside"

DONT_CARE_DESCRIPTION = "dont care what it does"

# JSON Schema's words the translation has no name of its own for.
ITEMS_KEY: Final = "items"
NUMBER_TYPE: Final = "number"

# The rest of an `input_transformations` entry, of which the translation reads
# only the type: where in the request the API acted and why, and another kind
# of entry it writes there.
TRANSFORMATION_PATH_KEY: Final = "path"
TRANSFORMATION_REASON_KEY: Final = "reason"
A_BINDING_MISMATCH: Final = "prefix_binding_mismatch"
ANOTHER_TRANSFORMATION_TYPE: Final = "thinking_mismatch_allowed"

# The tag the model opens and closes a parameter with in its own call syntax.
THE_PARAMETER_TAG: Final = "parameter"

# A tool shaped like Code-Fix's submission, which is where the tag form was
# met: two prose arguments and a list of whole files. Named once, so every tag
# below is derived from the name it carries.
SUMMARY: Final = "summary"
EXPLANATION: Final = "explanation"
FILES: Final = "files"
# And the two fields of each file in `files`.
FILE_PATH: Final = "path"
FILE_CONTENT: Final = "content"
A_PATCH_TOOL: Final = ToolDefinition(
    name="submit_fix",
    description=DONT_CARE_DESCRIPTION,
    properties={
        SUMMARY: {TYPE_KEY: STRING_TYPE},
        EXPLANATION: {TYPE_KEY: STRING_TYPE},
        FILES: {TYPE_KEY: ARRAY_TYPE, ITEMS_KEY: {
            TYPE_KEY: OBJECT_TYPE,
            PROPERTIES_KEY: {FILE_PATH: {TYPE_KEY: STRING_TYPE},
                             FILE_CONTENT: {TYPE_KEY: STRING_TYPE}},
            REQUIRED_KEY: [FILE_PATH, FILE_CONTENT]
        }}
    },
    required=[SUMMARY, EXPLANATION, FILES],
    prose=frozenset({SUMMARY, EXPLANATION})
)
# The same tool with nothing declared prose: what every tool is until it says.
A_PATCH_TOOL_CALLING_NOTHING_PROSE: Final = A_PATCH_TOOL.model_copy(
    update={"prose": frozenset()}
)
SOME_PATH: Final = "src/io_shop/spend_summary.py"
SOME_OTHER_PATH: Final = "src/io_shop/other.py"
SOME_PATCH: Final = [{FILE_PATH: SOME_PATH, FILE_CONTENT: "return 0\n"}]
# A name the patch tool does not declare.
AN_UNDECLARED_ARGUMENT: Final = "attachments"
# A character the model escaped rather than wrote, as its answer arrives - six
# characters of machinery - and the character it names.
AN_ESCAPE: Final = "\\u00e9"
THE_CHARACTER_IT_NAMES: Final = "é"
# A file whose code names that character by its escape, and prose about it.
A_FILE_NAMING_A_CHARACTER: Final = [{FILE_PATH: "src/io_shop/names.py",
                                     FILE_CONTENT: f'ACUTE = "{AN_ESCAPE}"\n'}]
SOME_PROSE_NAMING_IT: Final = "Name the accent"
# What the model said before it slipped into its call syntax.
SOME_EXPLANATION: Final = "Guard it."
# What arrives in `files` when the patch went into the prose instead.
A_POINTER_TO_THE_PATCH: Final = [{FILE_PATH: SOME_PATH, FILE_CONTENT: "(see explanation)"}]

SOME_NOTICE = "This is your last turn: answer now, with final_answer."
SOME_CALL_ID = "toolu_01"
SOME_CONTENT = "22:14 flag switched"
SOME_REMARK = "That turn asked for nothing."
DONT_CARE_TOKENS = 1
DONT_CARE_WORDS = "dont care what it said"

SOME_MODEL_NOT_TAKING_ONE = "claude-haiku-4-5"

# The one result and the notice, as the API is sent them.
THE_RESULT_SENT: dict[str, object] = {TYPE_FIELD: TOOL_RESULT_TYPE,
                                      TOOL_USE_ID_KEY: SOME_CALL_ID,
                                      CONTENT_KEY: SOME_CONTENT}
THE_NOTICE_SENT_AS_TEXT: dict[str, object] = {TYPE_FIELD: TEXT_TYPE, TEXT_KEY: SOME_NOTICE}
THE_NOTICE_SENT_AS_THE_SYSTEM: dict[str, object] = {ROLE_KEY: SYSTEM_ROLE,
                                                    CONTENT_KEY: SOME_NOTICE}

THE_CHANNELS = [NoticeChannel.AS_THE_SYSTEM, NoticeChannel.AFTER_THE_RESULTS]
THE_CHANNEL_IDS = ["as-the-system", "after-the-results"]

SOME_THOUGHT = "The flag switched a minute before the errors began."
SOME_OTHER_THOUGHT = "The second deploy changed nothing the errors touch."
SOME_SIGNATURE = "some-signature"
SOME_OTHER_SIGNATURE = "some-other-signature"
SOME_OTHER_CALL_ID = "toolu_02"
SOME_TOOL = "get_logs"

# What two requests' system prompt and tools are bound to, as the adapter names
# it: only whether two are the same matters here, never how it is written.
SOME_BINDING = "some-binding"
SOME_OTHER_BINDING = "some-other-binding"

# The words Argus writes after a turn that said nothing, so that the turn is
# not an empty message. MIRRORED FROM THE TRANSLATION - NOT AN ARBITRARY VALUE.
THE_PLACEHOLDER = "(This turn said nothing.)"


@pytest.mark.unit
def test_what_argus_asked_is_a_message_from_the_user() -> None:
    # The opening message, and the only thing in a transcript Argus writes as
    # prose. Everything after it is a record of what the model did and what it
    # got back.
    some_question = "HighErrorRate on io-shop. The onset is 2026-08-29T22:15:00Z."

    Scenario() \
        .given(
            some_transcript := [Ask(text=some_question)]
        ) \
        .when(
            lambda: to_messages(some_transcript)
        ) \
        .then(
            all_of(
                _the_messages_are_from([USER_ROLE]),
                _the_message_at(0, carries=some_question)
            )
        )


@pytest.mark.unit
def test_what_argus_asked_to_be_cached_goes_as_a_block_marked_for_the_cache() -> None:
    # A long text asked again and again with something different after it -
    # the record a write-up's judge reads on every read. Only a block can carry
    # the mark, and the mark is what lets the next request be served the text
    # from the cache rather than paying for it in full.
    some_record = "[T8] Read the flag provider's history - 0 flag changes."

    Scenario() \
        .given(
            some_transcript := [Ask(text=some_record, cached=True)]
        ) \
        .when(
            lambda: to_messages(some_transcript)
        ) \
        .then(
            all_of(
                _the_messages_are_from([USER_ROLE]),
                _the_message_at_is_one_block_marked_for_the_cache(0, carrying=some_record)
            )
        )


@pytest.mark.unit
def test_only_what_argus_asked_to_be_cached_is_marked_for_the_cache() -> None:
    # The mark goes where the text stops being the same from one request to
    # the next: on the record, never on the answer read after it. Marked too,
    # the answer would spend a cache write on every read that nothing reads
    # back - and the API allows a request four marks.
    some_record = "[T8] Read the flag provider's history - 0 flag changes."
    some_answer = "root_cause: older flag changes were not read"

    Scenario() \
        .given(
            some_transcript := [Ask(text=some_record, cached=True), Ask(text=some_answer)]
        ) \
        .when(
            lambda: to_messages(some_transcript)
        ) \
        .then(
            all_of(
                _the_messages_are_from([USER_ROLE, USER_ROLE]),
                _the_message_at_is_one_block_marked_for_the_cache(0, carrying=some_record),
                _the_message_at(1, carries=some_answer)
            )
        )


@pytest.mark.unit
def test_the_results_of_one_turn_go_back_as_a_single_message() -> None:
    # The rule this type exists to make unbreakable. A model may ask for
    # several tools in one turn, and the API expects every result in one user
    # message; splitting them across messages is accepted and quietly teaches
    # the model to stop asking for tools in parallel - a regression nothing
    # fails on and nobody sees.
    #
    # `ToolResults` holds them together for exactly that reason: the grouping
    # is a property of the type rather than a discipline the loop has to keep.
    some_call_id = "toolu_1"
    another_call_id = "toolu_2"
    dont_care_lines = "2026-08-29T22:15:00Z ERROR io-shop: boom"

    Scenario() \
        .given(
            some_transcript := [
                ToolResults(results=[
                    ToolResult(call_id=some_call_id, content=dont_care_lines),
                    ToolResult(call_id=another_call_id, content=dont_care_lines)
                ])
            ]
        ) \
        .when(
            lambda: to_messages(some_transcript)
        ) \
        .then(
            all_of(
                _the_messages_are_from([USER_ROLE]),
                _the_results_answer([some_call_id, another_call_id])
            )
        )


@pytest.mark.unit
def test_a_result_that_failed_is_marked_as_an_error() -> None:
    # A tool that could not be served still has to answer the call it was
    # made for - an unanswered request leaves the model waiting - so the
    # failure travels as a result rather than as a missing one. The flag is
    # what tells the model this is something to recover from rather than
    # evidence about the incident.
    some_call_id = "toolu_1"
    some_complaint = "the window ends before it starts"

    Scenario() \
        .given(
            some_transcript := [
                ToolResults(results=[
                    ToolResult(call_id=some_call_id, content=some_complaint, failed=True)
                ])
            ]
        ) \
        .when(
            lambda: to_messages(some_transcript)
        ) \
        .then(
            _the_result_for(some_call_id, failed=True)
        )


@pytest.mark.unit
def test_a_result_that_was_served_is_not_marked_as_an_error() -> None:
    # The other side of the same flag, and the one that matters more: a
    # translation that marked everything would have the model treating every
    # log window it retrieved as a failure to recover from.
    some_call_id = "toolu_1"
    dont_care_lines = "2026-08-29T22:15:00Z ERROR io-shop: boom"

    Scenario() \
        .given(
            some_transcript := [
                ToolResults(results=[
                    ToolResult(call_id=some_call_id, content=dont_care_lines)
                ])
            ]
        ) \
        .when(
            lambda: to_messages(some_transcript)
        ) \
        .then(
            _the_result_for(some_call_id, failed=False)
        )


@pytest.mark.unit
def test_an_exchange_reaches_the_model_in_the_order_it_happened() -> None:
    # A transcript is a sequence, and the model reads it as one. Reordering it
    # - or dropping the turn between an ask and its results - would leave tool
    # results answering a request the model cannot see it made.
    dont_care_question = "dont care what was asked"
    dont_care_lines = "dont care what came back"
    dont_care_call_id = "toolu_1"
    some_transcript: Transcript = [
        Ask(text=dont_care_question),
        _a_turn_that_asked_for(dont_care_call_id),
        ToolResults(results=[
            ToolResult(call_id=dont_care_call_id, content=dont_care_lines)
        ])
    ]

    Scenario() \
        .given(
            some_transcript
        ) \
        .when(
            lambda: to_messages(some_transcript)
        ) \
        .then(
            _the_messages_are_from([USER_ROLE, ASSISTANT_ROLE, USER_ROLE])
        )


@pytest.mark.unit
def test_a_call_read_from_text_goes_back_as_the_model_wrote_it() -> None:
    # The model is shown its own answer. One it never gave would be a history
    # that did not happen, and the prefix of it cached before would be lost.
    as_the_model_wrote_it: dict[str, JsonValue] = {FILES: "[]"}

    Scenario() \
        .given(
            a_transcript := [Turn(
                text="",
                tool_calls=[ToolCall(id=SOME_CALL_ID, name=SOME_TOOL, arguments={FILES: []},
                                     as_written=as_the_model_wrote_it)],
                input_tokens=DONT_CARE_TOKENS,
                output_tokens=DONT_CARE_TOKENS
            )]
        ) \
        .when(
            lambda: to_messages(a_transcript)
        ) \
        .then(
            the_answer_was([{ROLE_KEY: ASSISTANT_ROLE, CONTENT_KEY: [
                _a_call(SOME_CALL_ID, as_the_model_wrote_it)
            ]}])
        )


@pytest.mark.unit
def test_a_turn_that_only_talked_goes_back_as_what_it_said() -> None:
    # A turn that asked for nothing is the model's words alone, and a loop that
    # carries on after one sends it back. Sent as its calls - none - it is an
    # assistant message with nothing in it, which the API refuses.
    some_words = "The deadline belongs in the pricing call."

    Scenario() \
        .given(
            a_transcript := [_a_turn_that_said(some_words)]
        ) \
        .when(
            lambda: to_messages(a_transcript)
        ) \
        .then(
            _the_turn_at(0, says=[some_words])
        )


@pytest.mark.unit
def test_a_turn_that_said_nothing_still_goes_back_with_something_in_it() -> None:
    # Thinking only: no words and no calls. The API refuses a message with no
    # content and a text block with no text alike, so what goes back has to
    # carry something - and that is the translation's to know, not each loop's.
    Scenario() \
        .given(
            a_transcript := [_a_turn_that_said("")]
        ) \
        .when(
            lambda: to_messages(a_transcript)
        ) \
        .then(
            _the_message_at_is_not_empty(0)
        )


def _the_messages_are_from(roles: list[str]) -> Assertion[list[dict[str, Any]]]:
    """Who each message is attributed to, in order - and how many there are."""
    def assertion(messages: list[dict[str, Any]]) -> bool:
        spoken_by = [message.get(ROLE_KEY) for message in messages]
        if spoken_by != roles:
            raise AssertionError(f"Expected messages from [{roles}], got [{spoken_by}].")

        return True

    return assertion


def _the_message_at(position: int, carries: str) -> Assertion[list[dict[str, Any]]]:
    """What one message says, for the one entry that is prose."""
    def assertion(messages: list[dict[str, Any]]) -> bool:
        content = messages[position].get(CONTENT_KEY)
        if content != carries:
            raise AssertionError(
                f"Expected message [{position}] to carry [{carries}], got [{content}]."
            )

        return True

    return assertion


def _the_message_at_is_one_block_marked_for_the_cache(
        position: int, carrying: str) -> Assertion[list[dict[str, Any]]]:
    """One message carrying one text block, saying `carrying`, marked for the
    cache as the standing brief is."""
    def assertion(messages: list[dict[str, Any]]) -> bool:
        content = messages[position].get(CONTENT_KEY)
        blocks = _the_text_blocks_of(messages[position])
        if (not isinstance(content, list) or len(content) != 1 or len(blocks) != 1
                or blocks[0].get(TEXT_KEY) != carrying
                or blocks[0].get(CACHE_CONTROL_KEY) != EPHEMERAL_CACHE):
            raise AssertionError(
                f"Expected message [{position}] to be one text block saying [{carrying}] "
                f"marked [{EPHEMERAL_CACHE}], got [{content}]."
            )

        return True

    return assertion


def _the_results_answer(call_ids: list[str]) -> Assertion[list[dict[str, Any]]]:
    """The calls one message's results are labelled as answering."""
    def assertion(messages: list[dict[str, Any]]) -> bool:
        answered = [
            block.get(TOOL_USE_ID_KEY)
            for message in messages
            for block in _the_result_blocks_of(message)
        ]
        if answered != call_ids:
            raise AssertionError(f"Expected results answering [{call_ids}], got [{answered}].")

        return True

    return assertion


def _the_result_for(call_id: str, *, failed: bool) -> Assertion[list[dict[str, Any]]]:
    """Whether one result is offered as a failure to recover from."""
    def assertion(messages: list[dict[str, Any]]) -> bool:
        for message in messages:
            for block in _the_result_blocks_of(message):
                if block.get(TOOL_USE_ID_KEY) != call_id:
                    continue

                if bool(block.get(IS_ERROR_KEY, False)) != failed:
                    raise AssertionError(
                        f"Expected the result for [{call_id}] to report failed="
                        f"[{failed}], got [{block.get(IS_ERROR_KEY)}]."
                    )

                return True

        raise AssertionError(f"No result answering [{call_id}] was sent at all.")

    return assertion


def _the_result_blocks_of(message: dict[str, Any]) -> list[dict[str, Any]]:
    content = message.get(CONTENT_KEY)
    if not isinstance(content, list):
        return []

    return [block for block in content if block.get(TYPE_FIELD) == TOOL_RESULT_TYPE]


def _the_turn_at(position: int, says: list[str]) -> Assertion[list[dict[str, Any]]]:
    """The words one assistant message carries, block by block."""
    def assertion(messages: list[dict[str, Any]]) -> bool:
        said = [block.get(TEXT_KEY) for block in _the_text_blocks_of(messages[position])]
        if said != says:
            raise AssertionError(
                f"Expected message [{position}] to say [{says}], got [{said}]."
            )

        return True

    return assertion


def _the_message_at_is_not_empty(position: int) -> Assertion[list[dict[str, Any]]]:
    """Something in one message for the API to accept: content that is not
    empty, and no text block with no text."""
    def assertion(messages: list[dict[str, Any]]) -> bool:
        content = messages[position].get(CONTENT_KEY)
        empty_text = [
            block for block in _the_text_blocks_of(messages[position])
            if not block.get(TEXT_KEY)
        ]
        if not content or empty_text:
            raise AssertionError(
                f"Expected message [{position}] to carry something, got [{content}]."
            )

        return True

    return assertion


def _the_text_blocks_of(message: dict[str, Any]) -> list[dict[str, Any]]:
    content = message.get(CONTENT_KEY)
    if not isinstance(content, list):
        return []

    return [block for block in content if block.get(TYPE_FIELD) == TEXT_TYPE]


def _a_turn_that_said(words: str) -> Turn:
    return Turn(
        text=words,
        tool_calls=[],
        input_tokens=DONT_CARE_TOKENS,
        output_tokens=DONT_CARE_TOKENS
    )


def _a_turn_that_asked_for(call_id: str) -> Turn:
    return Turn(
        text=DONT_CARE_WORDS,
        tool_calls=[ToolCall(id=call_id, name=SOME_TOOL, arguments={})],
        input_tokens=DONT_CARE_TOKENS,
        output_tokens=DONT_CARE_TOKENS
    )


@pytest.mark.unit
def test_a_notice_as_the_system_goes_as_a_system_message_of_its_own() -> None:
    Scenario() \
        .given(
            a_transcript := a_result_then_a_notice(SOME_CALL_ID, SOME_CONTENT, SOME_NOTICE)
        ) \
        .when(
            lambda: to_messages(a_transcript, notice_as=NoticeChannel.AS_THE_SYSTEM)
        ) \
        .then(
            the_answer_was([
                {ROLE_KEY: USER_ROLE, CONTENT_KEY: [THE_RESULT_SENT]},
                THE_NOTICE_SENT_AS_THE_SYSTEM
            ])
        )


@pytest.mark.unit
def test_a_notice_after_the_results_goes_as_text_after_them_in_the_same_message() -> None:
    # The form every model takes: one message from the user, the results and
    # then Argus's words, never inside a result.
    Scenario() \
        .given(
            a_transcript := a_result_then_a_notice(SOME_CALL_ID, SOME_CONTENT, SOME_NOTICE)
        ) \
        .when(
            lambda: to_messages(a_transcript, notice_as=NoticeChannel.AFTER_THE_RESULTS)
        ) \
        .then(
            the_answer_was([
                {ROLE_KEY: USER_ROLE, CONTENT_KEY: [THE_RESULT_SENT, THE_NOTICE_SENT_AS_TEXT]}
            ])
        )


@pytest.mark.unit
@pytest.mark.parametrize("channel, expected", [
    (NoticeChannel.AS_THE_SYSTEM, [
        {ROLE_KEY: USER_ROLE, CONTENT_KEY: SOME_REMARK},
        THE_NOTICE_SENT_AS_THE_SYSTEM
    ]),
    (NoticeChannel.AFTER_THE_RESULTS, [
        {ROLE_KEY: USER_ROLE, CONTENT_KEY: [{TYPE_FIELD: TEXT_TYPE, TEXT_KEY: SOME_REMARK},
                                            THE_NOTICE_SENT_AS_TEXT]}
    ])
], ids=THE_CHANNEL_IDS)
def test_a_notice_after_a_turn_that_asked_for_nothing_follows_the_remark_it_is_told(
        channel: NoticeChannel, expected: list[dict[str, object]]) -> None:
    # The remark stands where results would, and the notice goes after it as it
    # would after them.
    Scenario() \
        .given(
            a_transcript := _a_remark_then_the_notice()
        ) \
        .when(
            lambda: to_messages(a_transcript, notice_as=channel)
        ) \
        .then(
            the_answer_was(expected)
        )


@pytest.mark.unit
def test_a_notice_earlier_in_the_conversation_is_sent_where_it_was_on_every_later_turn() -> None:
    # The transcript is resent whole on every turn and is cached as a prefix: a
    # notice moved or dropped once a turn answered it would change everything
    # after it and be read afresh at full price.
    some_answer = "the flag switched at 22:14"

    Scenario() \
        .given(
            a_transcript := [*a_result_then_a_notice(SOME_CALL_ID, SOME_CONTENT, SOME_NOTICE),
                             _a_turn_that_said(some_answer)]
        ) \
        .when(
            lambda: to_messages(a_transcript, notice_as=NoticeChannel.AS_THE_SYSTEM)
        ) \
        .then(
            the_answer_was([
                {ROLE_KEY: USER_ROLE, CONTENT_KEY: [THE_RESULT_SENT]},
                THE_NOTICE_SENT_AS_THE_SYSTEM,
                {ROLE_KEY: ASSISTANT_ROLE, CONTENT_KEY: [
                    {TYPE_FIELD: TEXT_TYPE, TEXT_KEY: some_answer}
                ]}
            ])
        )


@pytest.mark.unit
@pytest.mark.parametrize("model", sorted(TAKE_A_SYSTEM_MESSAGE))
def test_a_model_taking_a_system_message_is_sent_the_notice_as_one(model: str) -> None:
    Scenario() \
        .given(model) \
        .when(lambda: a_notice_channel_for(model)) \
        .then(the_answer_was(NoticeChannel.AS_THE_SYSTEM))


@pytest.mark.unit
def test_a_model_taking_no_system_message_is_sent_the_notice_as_text_after_the_results() -> None:
    Scenario() \
        .given(SOME_MODEL_NOT_TAKING_ONE) \
        .when(lambda: a_notice_channel_for(SOME_MODEL_NOT_TAKING_ONE)) \
        .then(the_answer_was(NoticeChannel.AFTER_THE_RESULTS))


@pytest.mark.unit
@pytest.mark.parametrize("channel", THE_CHANNELS, ids=THE_CHANNEL_IDS)
@pytest.mark.parametrize("some_transcript", [
    # Written into a turn of the model's own, Argus's words would be sent back
    # as the model's; as a system message, they would follow no user message.
    [Ask(text=SOME_REMARK),
     Turn(text=SOME_CONTENT, tool_calls=[], input_tokens=DONT_CARE_TOKENS,
          output_tokens=DONT_CARE_TOKENS),
     Notice(text=SOME_NOTICE)],
    [Notice(text=SOME_NOTICE)],
    # A system message is followed by the model's turn or by nothing; a user
    # message after one is refused by the API, so it is refused here on both
    # channels rather than drawing a 400 on one of them.
    [Ask(text=SOME_REMARK), Notice(text=SOME_NOTICE), Ask(text=SOME_REMARK)],
    [Ask(text=SOME_REMARK), Notice(text=SOME_NOTICE), Notice(text=SOME_NOTICE)]
], ids=["after-the-model-s-turn", "after-nothing", "followed-by-what-it-is-told",
        "followed-by-another-notice"])
def test_a_notice_anywhere_but_after_what_the_model_is_told_and_before_its_turn_is_refused(
        channel: NoticeChannel, some_transcript: Transcript) -> None:
    Scenario() \
        .given(some_transcript) \
        .when(attempting(lambda: to_messages(some_transcript, notice_as=channel))) \
        .then(
            all_of(
                an_error_was_raised(ValueError),
                the_error_mentioned("notice")
            )
        )


def _a_remark_then_the_notice() -> Transcript:
    return [Ask(text=SOME_REMARK), Notice(text=SOME_NOTICE)]


def _a_thought(thought: str, signature: str) -> dict[str, JsonValue]:
    return {TYPE_FIELD: THINKING_TYPE, "thinking": thought, "signature": signature}


def _a_call(call_id: str, arguments: dict[str, JsonValue]) -> dict[str, JsonValue]:
    return {TYPE_FIELD: TOOL_USE_TYPE, ID_KEY: call_id, NAME_KEY: SOME_TOOL, INPUT_KEY: arguments}


@pytest.mark.unit
def test_a_turn_sent_back_goes_as_its_own_blocks_not_as_argus_read_it() -> None:
    # Argus's reading resolves an escape the model wrote and joins its words;
    # the turn sent back is the one the model wrote.
    some_text_as_written = f"the flag is {AN_ESCAPE}t{AN_ESCAPE}"
    its_blocks = (_a_thought(SOME_THOUGHT, SOME_SIGNATURE),
                  _a_text(some_text_as_written))

    Scenario() \
        .given(
            a_transcript := [_a_turn_kept_as(its_blocks, SOME_BINDING,
                                             read_as=some_text_as_written.replace(
                                                 AN_ESCAPE, THE_CHARACTER_IT_NAMES))]
        ) \
        .when(
            lambda: to_messages(a_transcript, echo_under=SOME_BINDING)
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
            a_transcript := _a_transcript_of(
                _a_turn_kept_as((_a_thought(SOME_THOUGHT, SOME_SIGNATURE), the_earlier_call),
                                SOME_BINDING),
                _the_results_for(SOME_CALL_ID),
                _a_turn_kept_as((the_later_thought, the_later_call), SOME_OTHER_BINDING),
                _the_results_for(SOME_OTHER_CALL_ID)
            )
        ) \
        .when(
            lambda: to_messages(a_transcript, echo_under=SOME_OTHER_BINDING)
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
            a_transcript := [_a_turn_kept_as((the_thought,), SOME_BINDING, read_as="")]
        ) \
        .when(
            lambda: to_messages(a_transcript, echo_under=SOME_BINDING)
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
            a_transcript := [_a_turn_kept_as(
                (_a_thought(SOME_THOUGHT, SOME_SIGNATURE),
                 _a_text(some_text)),
                SOME_BINDING, read_as=some_text)]
        ) \
        .when(
            lambda: to_messages(a_transcript)
        ) \
        .then(
            the_answer_was([{ROLE_KEY: ASSISTANT_ROLE, CONTENT_KEY: [
                {TYPE_FIELD: TEXT_TYPE, TEXT_KEY: some_text}
            ]}])
        )


def _a_text(text: str) -> dict[str, JsonValue]:
    return {TYPE_FIELD: TEXT_TYPE, TEXT_KEY: text}


def _the_call_in(block: dict[str, JsonValue]) -> ToolCall:
    """A call block read back as the call it asked for."""
    call_id, name, arguments = block[ID_KEY], block[NAME_KEY], block[INPUT_KEY]
    if not (isinstance(call_id, str) and isinstance(name, str)
            and isinstance(arguments, dict)):
        raise AssertionError(f"Expected a call block, got [{block}].")

    return ToolCall(id=call_id, name=name, arguments=arguments)


def _a_transcript_of(*exchanges: Exchange) -> Transcript:
    return list(exchanges)


def _a_turn_kept_as(blocks: tuple[dict[str, JsonValue], ...],
                    bound_to: str,
                    read_as: str = "dont care what Argus read") -> Turn:
    """A turn as Argus read it, holding the blocks it arrived as. Its calls are
    the blocks' own, so a transcript built of it answers them."""
    calls = [_the_call_in(block) for block in blocks if block[TYPE_FIELD] == TOOL_USE_TYPE]

    return Turn(text=read_as, tool_calls=calls, input_tokens=DONT_CARE_TOKENS,
                output_tokens=DONT_CARE_TOKENS,
                verbatim=Verbatim(blocks=blocks, bound_to=bound_to))


def _the_results_for(call_id: str) -> ToolResults:
    return ToolResults(results=[ToolResult(call_id=call_id, content=SOME_CONTENT)])


def _kept_verbatim(expected: Verbatim | None) -> Assertion[Turn]:
    """The turn kept exactly this of how it arrived."""
    def assertion(turn: Turn) -> bool:
        if turn.verbatim != expected:
            raise AssertionError(f"Expected the turn to keep [{expected}] of how it arrived, "
                                 f"and it kept [{turn.verbatim}].")

        return True

    return assertion


def _dropped(expected: int) -> Assertion[Turn]:
    """The turn counted this many thoughts dropped from its request."""
    def assertion(turn: Turn) -> bool:
        counted = turn.verbatim.dropped if turn.verbatim is not None else None

        if counted != expected:
            raise AssertionError(f"Expected the turn to count [{expected}] thoughts dropped "
                                 f"from its request, and it counted [{counted}].")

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
            raise AssertionError(f"Expected the model's message [{nth}] to be sent back as "
                                 f"[{expected}], and it was sent back as [{said[nth]}].")

        return True

    return assertion


@pytest.mark.unit
def test_a_turn_read_to_be_sent_back_keeps_every_block_as_it_arrived_in_order() -> None:
    # Interleaved: the reasoning between two calls belongs between them.
    some_arguments: dict[str, JsonValue] = {"window_start": "2026-03-02T10:05:00Z"}

    Scenario() \
        .given(
            a_message := a_message_of(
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
            lambda: to_turn(a_message, bound_to=SOME_BINDING)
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
    the_drops_listed = [{TYPE_FIELD: THINKING_DROPPED_TYPE,
                         TRANSFORMATION_PATH_KEY: f"messages.{at}.content.0",
                         TRANSFORMATION_REASON_KEY: A_BINDING_MISMATCH}
                        for at in range(some_thoughts_dropped)]
    some_other_transformation = {TYPE_FIELD: ANOTHER_TRANSFORMATION_TYPE,
                                 TRANSFORMATION_PATH_KEY: "messages.5",
                                 TRANSFORMATION_REASON_KEY: A_BINDING_MISMATCH}
    a_message = a_message_of(TextBlock(type=TEXT_TYPE, text=SOME_CONTENT))
    a_message_listing_drops = Message.model_validate({
        **a_message.model_dump(),
        INPUT_TRANSFORMATIONS_KEY: [*the_drops_listed, some_other_transformation]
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
            a_message := a_message_of(
                ThinkingBlock(type=THINKING_TYPE, thinking=SOME_THOUGHT, signature=SOME_SIGNATURE),
                TextBlock(type=TEXT_TYPE, text=SOME_CONTENT)
            )
        ) \
        .when(
            lambda: to_turn(a_message)
        ) \
        .then(
            _kept_verbatim(None)
        )


def _opening(argument: str) -> str:
    """The tag the model opens a parameter with in its own call syntax."""
    return f'<{THE_PARAMETER_TAG} name="{argument}">'


def _closing(argument: str) -> str:
    """The tag that closes one."""
    return f"</{argument}>"


@pytest.mark.unit
def test_a_requested_tool_call_reaches_the_turn_whole() -> None:
    # The loop dispatches on all three: the name picks the function, the
    # arguments are its window, and the id is what the result must be sent
    # back under. A turn that dropped any of them could not be answered.
    #
    # Asserted together rather than one at a time, because a translation that
    # lost the arguments should say so even while it is also losing the id.
    some_call_id = "toolu_01ABC"
    some_tool_name = "get_logs"
    some_window = {"window_start": "2026-08-29T22:00:00Z"}

    Scenario() \
        .given(
            a_message := _a_message_asking_for(
                _a_tool_call(
                    call_id=some_call_id, name=some_tool_name, arguments=some_window
                )
            )
        ) \
        .when(
            lambda: to_turn(a_message)
        ) \
        .then(
            all_of(
                _the_calls_are_identified_by(some_call_id),
                _the_calls_name(some_tool_name),
                _the_calls_ask_for(some_window)
            )
        )


@pytest.mark.unit
def test_every_tool_call_of_one_turn_is_carried() -> None:
    # The model may ask for several channels at once, and the API returns them
    # as one turn. Keeping only the first would silently halve the evidence it
    # asked for, and the missing result would be one the model is still
    # waiting on.
    some_tool_name = "get_logs"
    another_tool_name = "get_changes"
    dont_care_call_id = "toolu_1"
    dont_care_another_call_id = "toolu_2"

    Scenario() \
        .given(
            a_message := _a_message_asking_for(
                _a_tool_call(call_id=dont_care_call_id, name=some_tool_name),
                _a_tool_call(call_id=dont_care_another_call_id, name=another_tool_name)
            )
        ) \
        .when(
            lambda: to_turn(a_message)
        ) \
        .then(
            _the_calls_name(some_tool_name, another_tool_name)
        )


@pytest.mark.unit
def test_a_tool_call_written_as_prose_is_not_a_tool_call() -> None:
    # Two things at once, because they are the same check: how the loop tells
    # "I am still working" from "I have stopped", and that only a real request
    # counts as one.
    #
    # A real failure mode, not a hypothetical: with thinking turned off the
    # model sometimes writes a tool call into its visible text instead of
    # emitting a request for one. The turn succeeds, nothing runs, and no
    # error is raised. A translation that read text would dispatch a call the
    # model never made - and worse, would keep the loop going on evidence
    # nobody asked for.
    some_prose_shaped_like_a_request = (
        '{"name": "get_logs", "input": {"window_start": "2026-08-29T22:00:00Z"}}'
    )

    Scenario() \
        .given(
            a_message := _a_message_that_only_spoke(some_prose_shaped_like_a_request)
        ) \
        .when(
            lambda: to_turn(a_message)
        ) \
        .then(
            _nothing_was_asked_for()
        )


@pytest.mark.unit
def test_what_the_model_said_reaches_the_turn() -> None:
    # Narration reads this. The model's own account of what it is doing is the
    # readable half of an investigation's transcript, and a turn that dropped
    # it would leave a human with a list of windows and no reasoning.
    some_narration = "The error rate climbs at 22:15; checking what changed before it."

    Scenario() \
        .given(
            a_message := _a_message_asking_for(_a_tool_call(), said=some_narration)
        ) \
        .when(
            lambda: to_turn(a_message)
        ) \
        .then(
            _the_model_said(some_narration)
        )


@pytest.mark.unit
def test_the_models_thinking_is_not_what_it_said() -> None:
    # Every real answer from a thinking model opens with a thinking block, so
    # this is the shape the translation meets in production and the one it is
    # least likely to have been written against.
    #
    # Reasoning is not narration. It is the model working, often revising
    # itself; publishing it as Argus's account of the incident would put
    # discarded conclusions in front of a human as though they were held ones.
    dont_care_what_it_thought = "Could be the deploy. No - the timing is wrong."
    some_narration = "The error rate climbs at 22:15; checking what changed before it."

    Scenario() \
        .given(
            a_message := _a_message_that_thought_before_saying(
                dont_care_what_it_thought, some_narration
            )
        ) \
        .when(
            lambda: to_turn(a_message)
        ) \
        .then(
            _the_model_said(some_narration)
        )


@pytest.mark.unit
def test_the_models_thinking_is_kept_even_though_it_is_not_what_it_said() -> None:
    # Not narration, and not nothing either. For a system whose product is
    # judgement, why a wrong hypothesis looked right is the most useful thing
    # a later reader can have - and it exists only here: the reasoning is in
    # the response this translation reads, and whatever is not carried out of
    # it is gone the moment the response is discarded.
    #
    # Carried apart from what the model said rather than joined to it, which
    # is what lets both be true at once: the replay log stores a whole turn
    # and so keeps this for free, while nothing that narrates an incident
    # reaches for it.
    some_reasoning = "Could be the deploy. No - the timing is wrong."
    some_narration = "The error rate climbs at 22:15; checking what changed before it."

    Scenario() \
        .given(
            a_message := _a_message_that_thought_before_saying(
                some_reasoning, some_narration
            )
        ) \
        .when(
            lambda: to_turn(a_message)
        ) \
        .then(
            all_of(
                _the_model_reasoned(some_reasoning),
                _the_model_said(some_narration)
            )
        )


def _the_model_reasoned(expected: str) -> Assertion[Turn]:
    """What the model was working through on its way to the turn.

    Asserted alongside what it said, never instead of it: the failure worth
    catching is not that the reasoning went missing but that it arrived in
    the wrong place, and a turn narrating its own discarded conclusions
    passes any assertion that only asks whether the words are present
    somewhere.
    """
    def assertion(turn: Turn) -> bool:
        if turn.reasoning != expected:
            raise AssertionError(
                f"Expected the turn to have reasoned [{expected}], got [{turn.reasoning}]."
            )

        return True

    return assertion


@pytest.mark.unit
def test_everything_the_model_said_reaches_the_turn() -> None:
    # One turn's words can arrive as several blocks - a thinking model splits
    # them routinely - and they are one account, not the first of several. A
    # translation that took the first block would truncate the reasoning at
    # whatever point the API happened to break it.
    some_first_words = "The error rate climbs at 22:15."
    some_later_words = "Checking what changed in the minutes before it."

    Scenario() \
        .given(
            a_message := _a_message_that_spoke_in_parts(
                some_first_words, some_later_words
            )
        ) \
        .when(
            lambda: to_turn(a_message)
        ) \
        .then(
            _the_model_said(f"{some_first_words}\n{some_later_words}")
        )


@pytest.mark.unit
def test_a_character_the_model_escaped_is_said_as_that_character() -> None:
    # The model occasionally escapes a character rather than writing it - an
    # arrow between two flag states, a dash between two times. Accepted as it
    # arrived, six characters of machinery land in the middle of a sentence,
    # and every reader of that sentence sees them: the page, the postmortem,
    # and whoever is paged about it.
    #
    # Resolved on the way in rather than on the way out, which is why the check
    # is here: a repair living in one of those three readers is missing from
    # the other two.
    the_character_it_names = "→"
    some_escape_the_model_wrote = "\\u2192"
    some_narration_before_the_arrow = "The flag moved off"
    some_narration_after_the_arrow = "on at 22:15."

    Scenario() \
        .given(
            a_message := _a_message_that_only_spoke(
                f"{some_narration_before_the_arrow}{some_escape_the_model_wrote}"
                f"{some_narration_after_the_arrow}"
            )
        ) \
        .when(
            lambda: to_turn(a_message)
        ) \
        .then(
            _the_model_said(
                f"{some_narration_before_the_arrow}{the_character_it_names}"
                f"{some_narration_after_the_arrow}"
            )
        )


@pytest.mark.unit
def test_a_character_escaped_inside_a_prose_argument_is_asked_for_as_that_character() -> None:
    # Where it actually happens. The recorded case is a postmortem assumption -
    # one string inside a list inside the arguments - so an answer repaired
    # only at its text, or only at the top level of a prose argument, would
    # leave the escape standing in the record itself.
    #
    # A number rides along because arguments are not all prose: a walk that
    # reached every value rather than every string would hand the tool a
    # confidence it could not compare.
    assumptions = "assumptions"
    confidence = "confidence"
    a_write_up_tool = ToolDefinition(
        name="submit_postmortem",
        description=DONT_CARE_DESCRIPTION,
        properties={assumptions: {TYPE_KEY: ARRAY_TYPE, ITEMS_KEY: {TYPE_KEY: STRING_TYPE}},
                    confidence: {TYPE_KEY: NUMBER_TYPE}},
        required=[assumptions, confidence],
        prose=frozenset({assumptions})
    )
    the_character_it_names = "–"
    some_escape_the_model_wrote = "\\u2013"
    some_span = "18:00"
    some_span_it_ran_to = "21:47"
    some_confidence = 0.68

    Scenario() \
        .given(
            a_message := _a_message_asking_for(
                _a_tool_call(
                    name=a_write_up_tool.name,
                    arguments={
                        assumptions: [
                            f"The change record for {some_span}"
                            f"{some_escape_the_model_wrote}{some_span_it_ran_to} "
                            f"is complete."
                        ],
                        confidence: some_confidence
                    }
                )
            )
        ) \
        .when(
            lambda: to_turn(a_message, [a_write_up_tool])
        ) \
        .then(
            _the_calls_ask_for({
                assumptions: [
                    f"The change record for {some_span}{the_character_it_names}"
                    f"{some_span_it_ran_to} is complete."
                ],
                confidence: some_confidence
            })
        )


@pytest.mark.unit
@pytest.mark.parametrize(("declared", "as_text"), [
    (ARRAY_TYPE, '["The page said \\u0022not found\\u0022 at 18:00."]'),
    (OBJECT_TYPE, '{"said": "The page said \\u0022not found\\u0022 at 18:00."}')
], ids=["an-array", "an-object"])
def test_a_list_given_as_its_text_keeps_the_escapes_that_text_is_read_by(
    declared: str, as_text: str
) -> None:
    # The model sometimes writes a list as one string of JSON, and it is read as JSON
    # later. An escaped quote written out before that ends the string it stands in, and
    # an answer that was right is one nobody can read.
    assumptions = "assumptions"
    a_write_up_tool = ToolDefinition(
        name="submit_postmortem",
        description=DONT_CARE_DESCRIPTION,
        properties={assumptions: {TYPE_KEY: declared}},
        required=[assumptions],
        prose=frozenset({assumptions})
    )

    Scenario() \
        .given(
            a_message := _a_message_asking_for(
                _a_tool_call(name=a_write_up_tool.name, arguments={assumptions: as_text})
            )
        ) \
        .when(
            lambda: to_turn(a_message, [a_write_up_tool])
        ) \
        .then(
            _the_calls_ask_for({assumptions: as_text})
        )


@pytest.mark.unit
def test_an_argument_not_declared_prose_keeps_what_looks_like_an_escape() -> None:
    # A file's contents, a search pattern, a path: arguments whose text is
    # code, where an escape is the code itself - a string literal naming a
    # character, a pattern matching one. Written out, the proposed file is not
    # the one the model wrote, and nothing shows it. Beside it, the prose of
    # the same call is written out as ever.
    Scenario() \
        .given(
            a_message := _a_message_asking_for(
                _a_tool_call(name=A_PATCH_TOOL.name,
                             arguments={EXPLANATION: f"{SOME_PROSE_NAMING_IT} {AN_ESCAPE}.",
                                        FILES: A_FILE_NAMING_A_CHARACTER})
            )
        ) \
        .when(
            lambda: to_turn(a_message, [A_PATCH_TOOL])
        ) \
        .then(
            _the_calls_ask_for({EXPLANATION: f"{SOME_PROSE_NAMING_IT} {THE_CHARACTER_IT_NAMES}.",
                                FILES: A_FILE_NAMING_A_CHARACTER})
        )


@pytest.mark.unit
@pytest.mark.parametrize("offered", [[A_PATCH_TOOL_CALLING_NOTHING_PROSE], []],
                         ids=["declares-none", "none-offered"])
def test_with_nothing_declared_prose_every_argument_keeps_what_looks_like_an_escape(
    offered: list[ToolDefinition]
) -> None:
    # Prose is declared, never assumed. A tool nobody declared, or a reading
    # with no offer to hand, leaves every argument as the model wrote it:
    # prose left so shows a reader the escape, which anybody can see, where
    # code repaired as prose is a change nobody can.
    written = f"{SOME_PROSE_NAMING_IT} {AN_ESCAPE}."

    Scenario() \
        .given(
            a_message := _a_message_asking_for(
                _a_tool_call(name=A_PATCH_TOOL.name, arguments={EXPLANATION: written})
            )
        ) \
        .when(
            lambda: to_turn(a_message, offered)
        ) \
        .then(
            _the_calls_ask_for({EXPLANATION: written})
        )


@pytest.mark.unit
def test_a_patch_given_back_out_of_prose_keeps_what_looks_like_an_escape() -> None:
    # The path Code-Fix's answers actually took: the patch written into the
    # explanation, which is prose. Given back as the files it is, it is read
    # as the files are - as written - and only what is left of the explanation
    # is written out. Repaired before it was given back, the patch would carry
    # the change this exists to stop, on the one path every recorded slip took.
    Scenario() \
        .given(
            a_message := _a_message_asking_for(
                _a_tool_call(
                    name=A_PATCH_TOOL.name,
                    arguments={
                        EXPLANATION: (f"{SOME_PROSE_NAMING_IT} {AN_ESCAPE}."
                                      f"{_closing(EXPLANATION)}\n"
                                      f"{_opening(FILES)}"
                                      f"{json.dumps(A_FILE_NAMING_A_CHARACTER)}"),
                        FILES: A_POINTER_TO_THE_PATCH
                    }
                )
            )
        ) \
        .when(
            lambda: to_turn(a_message, [A_PATCH_TOOL])
        ) \
        .then(
            _the_calls_ask_for({EXPLANATION: f"{SOME_PROSE_NAMING_IT} {THE_CHARACTER_IT_NAMES}.",
                                FILES: A_FILE_NAMING_A_CHARACTER})
        )


@pytest.mark.unit
def test_an_argument_written_as_a_parameter_tag_inside_another_is_given_back() -> None:
    # Measured on two paid runs, five submissions, every one the same. The model
    # closes the prose with `</explanation>`, opens `<parameter name="files">`,
    # and writes the whole patch as JSON inside the explanation string - while
    # the `files` argument that arrives properly holds a phrase pointing at it.
    # This model's own call syntax, in the middle of a JSON argument.
    #
    # Nothing was lost and nothing was wrong with the fix: what it cost was the
    # run, resubmitting an answer written correctly the first time. Repaired
    # rather than refused, here where every agent's answer passes: the syntax is
    # the model's, and any agent's argument can carry it.
    some_summary = "guard the monthly divisor"
    some_prose = "The month with no purchases raises from `max`."

    Scenario() \
        .given(
            a_message := _a_message_asking_for(
                _a_tool_call(
                    name=A_PATCH_TOOL.name,
                    arguments={
                        SUMMARY: some_summary,
                        EXPLANATION: (f"{some_prose}{_closing(EXPLANATION)}\n"
                                      f"{_opening(FILES)}{json.dumps(SOME_PATCH)}"),
                        FILES: A_POINTER_TO_THE_PATCH
                    }
                )
            )
        ) \
        .when(
            lambda: to_turn(a_message, [A_PATCH_TOOL])
        ) \
        .then(
            _the_calls_ask_for({SUMMARY: some_summary, EXPLANATION: some_prose,
                                FILES: SOME_PATCH})
        )


@pytest.mark.unit
def test_an_argument_named_in_a_tag_is_given_back_when_it_never_arrived_at_all() -> None:
    # The value in the tag is the one the model wrote, whether or not anything
    # arrived under that name beside it - a submission that dropped `files`
    # altogether had still written the patch.
    some_prose = "Guard the divisor."

    Scenario() \
        .given(
            a_message := _a_message_asking_for(
                _a_tool_call(
                    name=A_PATCH_TOOL.name,
                    arguments={EXPLANATION: (
                        f"{some_prose}{_closing(EXPLANATION)}"
                        f"{_opening(FILES)}{json.dumps(SOME_PATCH)}{_closing(THE_PARAMETER_TAG)}"
                    )}
                )
            )
        ) \
        .when(
            lambda: to_turn(a_message, [A_PATCH_TOOL])
        ) \
        .then(
            _the_calls_ask_for({EXPLANATION: some_prose, FILES: SOME_PATCH})
        )


@pytest.mark.unit
def test_an_earlier_tag_for_another_parameter_does_not_hide_the_one_carrying_the_value() -> None:
    # The model can slip into its call syntax for more than one parameter in a
    # row. A tag for a prose argument carries no value to give back - prose is
    # not JSON, so nothing says where it ends - and the patch in the tag after it
    # is still the patch.
    some_prose = "Why the month with no purchases raises."
    some_summary = "Fix it"
    a_summary_written_as_a_tag = (f"{_opening(SUMMARY)}{some_summary}"
                                  f"{_closing(THE_PARAMETER_TAG)}")
    written = (f"{some_prose}{_closing(EXPLANATION)}\n{a_summary_written_as_a_tag}\n"
               f"{_opening(FILES)}{json.dumps(SOME_PATCH)}")

    Scenario() \
        .given(
            a_message := _a_message_asking_for(
                _a_tool_call(name=A_PATCH_TOOL.name,
                             arguments={EXPLANATION: written, FILES: A_POINTER_TO_THE_PATCH})
            )
        ) \
        .when(
            lambda: to_turn(a_message, [A_PATCH_TOOL])
        ) \
        .then(
            _the_calls_ask_for({
                EXPLANATION: (f"{some_prose}{_closing(EXPLANATION)}\n"
                              f"{a_summary_written_as_a_tag}"),
                FILES: SOME_PATCH
            })
        )


@pytest.mark.unit
def test_a_value_of_a_type_the_tool_does_not_take_leaves_a_readable_argument_alone() -> None:
    # The tool takes its files as a list. An object written after the tag is
    # not one, and given back it would replace a list the agent could have read
    # with one it reads as no patch at all.
    written = (f"{SOME_EXPLANATION}{_closing(EXPLANATION)}"
               f"{_opening(FILES)}{json.dumps({FILE_PATH: SOME_OTHER_PATH})}")

    Scenario() \
        .given(
            a_message := _a_message_asking_for(
                _a_tool_call(name=A_PATCH_TOOL.name,
                             arguments={EXPLANATION: written, FILES: SOME_PATCH})
            )
        ) \
        .when(
            lambda: to_turn(a_message, [A_PATCH_TOOL])
        ) \
        .then(
            _the_calls_ask_for({EXPLANATION: written, FILES: SOME_PATCH})
        )


@pytest.mark.unit
@pytest.mark.parametrize("named", [FILES, AN_UNDECLARED_ARGUMENT], ids=["declared", "undeclared"])
def test_a_tag_the_prose_mentions_is_not_a_call(named: str) -> None:
    # A root cause can quote the syntax - a write-up about this very slip would -
    # and a tag opened mid-sentence is something the prose says. Read as a call,
    # it would cut the prose short at the quote and empty an argument the model
    # wrote properly; one the tool does not declare would arrive as an argument
    # the dispatcher was never written for.
    written = f"The model wrote {_opening(named)}[] where it meant the list itself."

    Scenario() \
        .given(
            a_message := _a_message_asking_for(
                _a_tool_call(name=A_PATCH_TOOL.name,
                             arguments={EXPLANATION: written, FILES: SOME_PATCH})
            )
        ) \
        .when(
            lambda: to_turn(a_message, [A_PATCH_TOOL])
        ) \
        .then(
            _the_calls_ask_for({EXPLANATION: written, FILES: SOME_PATCH})
        )


@pytest.mark.unit
def test_a_tag_naming_an_argument_the_tool_does_not_declare_is_left_as_written() -> None:
    # Even in the shape of a slip, a name the offer never declared is not an
    # argument: given back, it would reach the dispatcher - and be echoed to the
    # model - as one nothing was written to handle.
    written = (f"{SOME_EXPLANATION}{_closing(EXPLANATION)}"
               f"{_opening(AN_UNDECLARED_ARGUMENT)}{json.dumps(SOME_PATCH)}")

    Scenario() \
        .given(
            a_message := _a_message_asking_for(
                _a_tool_call(name=A_PATCH_TOOL.name, arguments={EXPLANATION: written})
            )
        ) \
        .when(
            lambda: to_turn(a_message, [A_PATCH_TOOL])
        ) \
        .then(
            _the_calls_ask_for({EXPLANATION: written})
        )


@pytest.mark.unit
def test_with_no_tool_offered_nothing_is_given_back() -> None:
    # What an argument may be given back as is the offer's to say. A reading
    # with no offer to hand - a recording read on its own - has nothing to say
    # it with, and leaves the call as it arrived.
    written = (f"{SOME_EXPLANATION}{_closing(EXPLANATION)}"
               f"{_opening(FILES)}{json.dumps(SOME_PATCH)}")

    Scenario() \
        .given(
            a_message := _a_message_asking_for(
                _a_tool_call(name=A_PATCH_TOOL.name,
                             arguments={EXPLANATION: written, FILES: A_POINTER_TO_THE_PATCH})
            )
        ) \
        .when(
            lambda: to_turn(a_message)
        ) \
        .then(
            _the_calls_ask_for({EXPLANATION: written, FILES: A_POINTER_TO_THE_PATCH})
        )


@pytest.mark.unit
def test_an_argument_given_back_out_of_a_tag_is_said_naming_the_tool_and_both_arguments(
    caplog: pytest.LogCaptureFixture
) -> None:
    # The repaired call is what the transcript echoes and the replay log keeps,
    # so after the repair nothing shows the model slipped. The line is the one
    # trace left, and a model that starts slipping more often is seen by it.
    Scenario() \
        .given(
            calling(lambda: caplog.set_level(logging.WARNING)),
            a_message := _a_message_asking_for(
                _a_tool_call(
                    name=A_PATCH_TOOL.name,
                    arguments={EXPLANATION: (f"Guard the divisor.{_closing(EXPLANATION)}"
                                             f"{_opening(FILES)}{json.dumps(SOME_PATCH)}")}
                )
            )
        ) \
        .when(
            lambda: to_turn(a_message, [A_PATCH_TOOL])
        ) \
        .then(
            one_record_was_logged(caplog, THE_TRANSLATION, logging.WARNING,
                                  A_RECOVERY_IS_SAID_AS,
                                  values={THE_TOOL_IT_NAMES: A_PATCH_TOOL.name,
                                          THE_ARGUMENT_GIVEN_BACK: FILES,
                                          THE_ARGUMENT_IT_WAS_INSIDE: EXPLANATION})
        )


@pytest.mark.unit
def test_a_tag_with_nothing_recoverable_after_it_is_not_said_to_be_recovered(
    caplog: pytest.LogCaptureFixture
) -> None:
    # Said only where a value was actually given back: a line for every tag the
    # model wrote would read as repairs that never happened.
    a_pointer_rather_than_a_patch = (
        f"{SOME_EXPLANATION}{_closing(EXPLANATION)}{_opening(FILES)}{SOME_PATH}"
    )

    Scenario() \
        .given(
            calling(lambda: caplog.set_level(logging.WARNING)),
            a_message := _a_message_asking_for(
                _a_tool_call(name=A_PATCH_TOOL.name,
                             arguments={EXPLANATION: a_pointer_rather_than_a_patch})
            )
        ) \
        .when(
            lambda: to_turn(a_message, [A_PATCH_TOOL])
        ) \
        .then(
            _nothing_was_said_by_the_translation(caplog)
        )


@pytest.mark.unit
@pytest.mark.parametrize("written", [
    f"{SOME_EXPLANATION}{_closing(EXPLANATION)}{_opening(FILES)}{SOME_PATH}, rewritten",
    f'{SOME_EXPLANATION}{_closing(EXPLANATION)}{_opening(FILES)}{json.dumps(SOME_PATH)}',
    f'{SOME_EXPLANATION}{_closing(EXPLANATION)}{_opening(EXPLANATION)}{json.dumps([SOME_PATH])}',
    f'{SOME_EXPLANATION}{_closing(EXPLANATION)}<{THE_PARAMETER_TAG} name="{FILES}" with no end'
], ids=["not-json", "json-but-not-a-structure", "names-itself", "tag-never-closed"])
def test_a_tag_with_nothing_recoverable_after_it_is_left_as_written(written: str) -> None:
    # A patch written into prose carries the files' own newlines, so it is
    # often not JSON at all - and a guess at it would invent a value the model
    # did not send. What arrived is what the agent reads, and its own checks
    # are what catch it.
    Scenario() \
        .given(
            a_message := _a_message_asking_for(
                _a_tool_call(name=A_PATCH_TOOL.name,
                             arguments={EXPLANATION: written, FILES: A_POINTER_TO_THE_PATCH})
            )
        ) \
        .when(
            lambda: to_turn(a_message, [A_PATCH_TOOL])
        ) \
        .then(
            _the_calls_ask_for({EXPLANATION: written, FILES: A_POINTER_TO_THE_PATCH})
        )


@pytest.mark.unit
def test_a_turn_that_only_asked_carries_no_words() -> None:
    # A model that has nothing to say and simply asks is answering normally,
    # not failing. The absence has to arrive as an empty account rather than
    # as nothing at all, because narration renders it either way.
    some_tool_name = "get_logs"

    Scenario() \
        .given(
            a_message := _a_message_asking_only_for(
                _a_tool_call(name=some_tool_name)
            )
        ) \
        .when(
            lambda: to_turn(a_message)
        ) \
        .then(
            all_of(
                _the_model_said(""),
                _the_calls_name(some_tool_name)
            )
        )


@pytest.mark.unit
def test_a_turn_carries_what_it_cost() -> None:
    # The budget is enforced between turns, so it can only be enforced from
    # what a turn reports. Tokens are the bound that a wide window blows
    # through while the tool-call count still looks healthy. Nothing here was
    # cached, and the API leaves both cache counts out, so the input it reports
    # is the whole prompt.
    some_input_tokens = 1200
    some_output_tokens = 340

    Scenario() \
        .given(
            a_message := _a_message_asking_for(
                _a_tool_call(),
                input_tokens=some_input_tokens,
                output_tokens=some_output_tokens
            )
        ) \
        .when(
            lambda: to_turn(a_message)
        ) \
        .then(
            _the_turn_cost(some_input_tokens, some_output_tokens)
        )


@pytest.mark.unit
def test_a_turn_carries_what_was_served_from_cache() -> None:
    # Four numbers, not two, because they are billed at three different rates:
    # a cache read is a tenth of an input token and a cache write is a quarter
    # more. A turn without the cache counts could not say a cached turn was
    # cheap, nor which turn paid to fill the cache.
    #
    # Anthropic's `input_tokens` is only the uncached remainder once caching is
    # on, and the whole prompt is the three of them summed. A turn's input is
    # the whole prompt - every token the model read, as OTel counts it - with
    # the cache counts parts of it, so a turn carrying the remainder as its
    # input would have every sum over it charge a fraction of what was read.
    some_uncached_input_tokens = 22
    some_output_tokens = 5551
    some_cache_read_tokens = 90514
    some_cache_write_tokens = 45214
    every_token_it_read = (
        some_uncached_input_tokens + some_cache_read_tokens + some_cache_write_tokens
    )

    Scenario() \
        .given(
            a_message := _a_message_that_read_from_cache(
                input_tokens=some_uncached_input_tokens,
                output_tokens=some_output_tokens,
                cache_read_tokens=some_cache_read_tokens,
                cache_write_tokens=some_cache_write_tokens
            )
        ) \
        .when(
            lambda: to_turn(a_message)
        ) \
        .then(
            all_of(
                _the_turn_cost(every_token_it_read, some_output_tokens),
                _the_turn_read_from_cache(some_cache_read_tokens),
                _the_turn_wrote_to_cache(some_cache_write_tokens)
            )
        )


@pytest.mark.unit
def test_a_turn_that_used_no_cache_reports_none_used() -> None:
    # The first turn of every investigation, and every turn of a run against a
    # model or a double that does not cache. Zero rather than null: nothing was
    # served from cache is a measured quantity, and a reader summing a column
    # of costs should not have to decide what a missing one meant.
    Scenario() \
        .given(
            a_message := _a_message_asking_for(_a_tool_call())
        ) \
        .when(
            lambda: to_turn(a_message)
        ) \
        .then(
            all_of(
                _the_turn_read_from_cache(0),
                _the_turn_wrote_to_cache(0)
            )
        )


def _the_calls_are_identified_by(*call_ids: str) -> Assertion[Turn]:
    """The ids a tool result must be labelled with to answer this turn."""
    def assertion(turn: Turn) -> bool:
        identified_by = [call.id for call in turn.tool_calls]

        if identified_by != list(call_ids):
            raise AssertionError(
                f"Expected tool calls identified by [{list(call_ids)}], got [{identified_by}]."
            )

        return True

    return assertion


def _the_calls_name(*names: str) -> Assertion[Turn]:
    """The functions this turn asks to have run, in the order it asked."""
    def assertion(turn: Turn) -> bool:
        named = [call.name for call in turn.tool_calls]

        if named != list(names):
            raise AssertionError(f"Expected tool calls naming [{list(names)}], got [{named}].")

        return True

    return assertion


def _the_calls_ask_for(*arguments: dict[str, Any]) -> Assertion[Turn]:
    """The arguments each call carries - for a retrieval tool, its window."""
    def assertion(turn: Turn) -> bool:
        asked_for = [call.arguments for call in turn.tool_calls]

        if asked_for != list(arguments):
            raise AssertionError(
                f"Expected tool calls asking for [{list(arguments)}], got [{asked_for}]."
            )

        return True

    return assertion


def _nothing_was_said_by_the_translation(caplog: pytest.LogCaptureFixture) -> Assertion[Turn]:
    def assertion(_: Turn) -> bool:
        said = [record.getMessage() for record in caplog.records
                if record.name == THE_TRANSLATION]

        if said:
            raise AssertionError(
                f"Expected the translation to say nothing, and it said [{said}]."
            )

        return True

    return assertion


def _nothing_was_asked_for() -> Assertion[Turn]:
    """A turn the loop has nothing to dispatch for.

    Its own assertion rather than `_the_calls_name()` with no arguments: the
    absence of a request is the thing being checked, and a reader should not
    have to notice an empty argument list to see that.
    """
    def assertion(turn: Turn) -> bool:
        if turn.tool_calls:
            raise AssertionError(
                f"Expected no tool call, got [{[call.name for call in turn.tool_calls]}]."
            )

        return True

    return assertion


def _the_model_said(said: str) -> Assertion[Turn]:
    """What the model wrote alongside its request, as narration carries it."""
    def assertion(turn: Turn) -> bool:
        if turn.text != said:
            raise AssertionError(f"Expected the model to say [{said}], got [{turn.text}].")

        return True

    return assertion


def _the_turn_cost(input_tokens: int, output_tokens: int) -> Assertion[Turn]:
    """What the budget reads between turns."""
    def assertion(turn: Turn) -> bool:
        if input_tokens != turn.input_tokens:
            raise AssertionError(
                f"Expected the turn to cost [{input_tokens}] input tokens, "
                f"got [{turn.input_tokens}]."
            )

        if output_tokens != turn.output_tokens:
            raise AssertionError(
                f"Expected the turn to cost [{output_tokens}] output tokens, "
                f"got [{turn.output_tokens}]."
            )

        return True

    return assertion


def _a_tool_call(call_id: str = "toolu_dont_care",
                 name: str = SOME_TOOL,
                 arguments: dict[str, Any] | None = None) -> ToolUseBlock:
    return ToolUseBlock(
        type=TOOL_USE_TYPE,
        id=call_id,
        name=name,
        input=arguments if arguments is not None else {}
    )


def _a_message_asking_for(*calls: ToolUseBlock,
                          said: str = DONT_CARE_WORDS,
                          input_tokens: int = DONT_CARE_TOKENS,
                          output_tokens: int = DONT_CARE_TOKENS) -> Message:
    return _a_message(
        content=[TextBlock(type=TEXT_TYPE, text=said), *calls],
        stop_reason=TOOL_USE_STOP_REASON,
        input_tokens=input_tokens,
        output_tokens=output_tokens
    )


def _a_message_asking_only_for(*calls: ToolUseBlock) -> Message:
    """A request with no words around it - no text block at all, not an empty one.

    The distinction is the point: a model with nothing to say omits the block
    rather than sending a blank one, so a translation reaching for `content[0]`
    would find a tool call where it expected prose.
    """
    return _a_message(
        content=list(calls),
        stop_reason=TOOL_USE_STOP_REASON,
        input_tokens=DONT_CARE_TOKENS,
        output_tokens=DONT_CARE_TOKENS
    )


def _a_message_that_only_spoke(said: str) -> Message:
    return _a_message(
        content=[TextBlock(type=TEXT_TYPE, text=said)],
        stop_reason=END_TURN_STOP_REASON,
        input_tokens=DONT_CARE_TOKENS,
        output_tokens=DONT_CARE_TOKENS
    )


def _a_message_that_spoke_in_parts(*parts: str) -> Message:
    """One account of the turn, arriving as several text blocks."""
    return _a_message(
        content=[TextBlock(type=TEXT_TYPE, text=part) for part in parts],
        stop_reason=END_TURN_STOP_REASON,
        input_tokens=DONT_CARE_TOKENS,
        output_tokens=DONT_CARE_TOKENS
    )


def _a_message_that_thought_before_saying(thought: str, said: str) -> Message:
    """The shape every real answer from a thinking model arrives in.

    The thinking block comes first, as the API orders it - which is exactly
    why a translation that reads the first block of the content gets the
    reasoning and calls it the answer.
    """
    signature = "dont-care-signature"

    return _a_message(
        content=[
            ThinkingBlock(
                type=THINKING_TYPE, thinking=thought, signature=signature
            ),
            TextBlock(type=TEXT_TYPE, text=said)
        ],
        stop_reason=END_TURN_STOP_REASON,
        input_tokens=DONT_CARE_TOKENS,
        output_tokens=DONT_CARE_TOKENS
    )


def _a_message(content: list[ContentBlock],
               stop_reason: StopReason,
               input_tokens: int,
               output_tokens: int) -> Message:
    """One API response, with the fields these cases do not care about filled in.

    A real `Message` rather than a stand-in: the translation under test reads
    the SDK's own types, and a hand-rolled shape would let it pass against
    something the API never sends.
    """
    return a_message_as_anthropic_writes(content, stop_reason=stop_reason,
                                         input_tokens=input_tokens, output_tokens=output_tokens)


def _the_turn_read_from_cache(cache_read_tokens: int) -> Assertion[Turn]:
    """What this turn was served from cache, billed at a tenth of an input token."""
    def assertion(turn: Turn) -> bool:
        if turn.cache_read_tokens != cache_read_tokens:
            raise AssertionError(
                f"Expected the turn to have read [{cache_read_tokens}] tokens from "
                f"cache, got [{turn.cache_read_tokens}]."
            )

        return True

    return assertion


def _the_turn_wrote_to_cache(cache_write_tokens: int) -> Assertion[Turn]:
    """What this turn put into the cache, billed at a quarter more than input."""
    def assertion(turn: Turn) -> bool:
        if turn.cache_write_tokens != cache_write_tokens:
            raise AssertionError(
                f"Expected the turn to have written [{cache_write_tokens}] tokens to "
                f"cache, got [{turn.cache_write_tokens}]."
            )

        return True

    return assertion


def _a_message_that_read_from_cache(input_tokens: int,
                                    output_tokens: int,
                                    cache_read_tokens: int,
                                    cache_write_tokens: int) -> Message:
    """A response from a conversation already under way, its `input_tokens` the
    uncached remainder as Anthropic writes it.

    Its own builder rather than more parameters on `_a_message`: every other
    case built on that predates caching and reports neither count, and adding
    two arguments to all of them would make the ordinary shape read like the
    exceptional one.
    """
    return a_message_as_anthropic_writes([_a_tool_call()],
                                         stop_reason=TOOL_USE_STOP_REASON,
                                         input_tokens=input_tokens,
                                         output_tokens=output_tokens,
                                         cache_read_tokens=cache_read_tokens,
                                         cache_write_tokens=cache_write_tokens)


@pytest.mark.unit
def test_a_tool_is_offered_by_name_and_description() -> None:
    # The description is not decoration: it is the only thing telling the model
    # when this tool is the right one to reach for. A rendering that dropped it
    # would leave the model choosing between names alone.
    some_tool_name = "get_logs"
    some_description = "Return the service's log lines for a time window."

    Scenario() \
        .given(
            a_tool := _a_tool_definition(name=some_tool_name,
                                         description=some_description)
        ) \
        .when(
            lambda: to_tool(a_tool)
        ) \
        .then(
            all_of(
                _the_offer_names(some_tool_name),
                _the_offer_describes_it_as(some_description)
            )
        )


@pytest.mark.unit
def test_the_arguments_a_tool_takes_reach_the_model_as_its_schema() -> None:
    # What the model is allowed to ask for. These become the window on a
    # retrieval call, so a property lost here is a question the model cannot
    # ask however clearly it wants to.
    some_properties = {
        "window_start": {TYPE_KEY: STRING_TYPE},
        "window_end": {TYPE_KEY: STRING_TYPE}
    }
    some_required = ["window_start"]

    Scenario() \
        .given(
            a_tool := _a_tool_definition(properties=some_properties,
                                         required=some_required)
        ) \
        .when(
            lambda: to_tool(a_tool)
        ) \
        .then(
            all_of(
                _the_schema_offers(some_properties),
                _the_schema_requires(some_required)
            )
        )


@pytest.mark.unit
def test_every_tool_is_offered_strictly() -> None:
    # Strictness is not a per-tool choice. The dispatcher looks the tool up by
    # name and calls it with what arrived; an argument the schema never
    # promised is one nothing is written to handle. Strict mode is what makes
    # the arguments a dispatcher receives exactly the arguments it declared.
    #
    # `additionalProperties: false` is half of that and easy to omit, which is
    # why it is rendered here rather than left to each caller: a schema missing
    # it is quietly permissive, and no test of that tool would show it.
    Scenario() \
        .given(
            a_tool := _a_tool_definition()
        ) \
        .when(
            lambda: to_tool(a_tool)
        ) \
        .then(
            all_of(
                _the_offer_is_strict(),
                _the_schema_forbids_anything_else(),
                _the_schema_describes_an_object()
            )
        )


@pytest.mark.unit
def test_an_object_nested_inside_a_tools_arguments_is_strict_too() -> None:
    # A tool whose argument is a list of records - a patch of whole files, each
    # a path and its contents - carries an object the caller wrote rather than
    # one this rendering built. The API demands the same strictness of that one,
    # and refuses the entire request when it does not get it: one tool with a
    # permissive nested object takes every other tool in the call down with it.
    #
    # So the rendering stamps it wherever an object appears, for the reason it
    # stamps the outer one - a caller writing `additionalProperties` at every
    # depth is a caller who will one day write it at all but one.
    a_patch_of_whole_files = {
        FILES: {
            TYPE_KEY: ARRAY_TYPE,
            ITEMS_KEY: {
                TYPE_KEY: OBJECT_TYPE,
                PROPERTIES_KEY: {
                    FILE_PATH: {TYPE_KEY: STRING_TYPE},
                    FILE_CONTENT: {TYPE_KEY: STRING_TYPE}
                },
                REQUIRED_KEY: [FILE_PATH, FILE_CONTENT]
            }
        }
    }

    Scenario() \
        .given(
            a_tool := _a_tool_definition(properties=a_patch_of_whole_files,
                                         required=[FILES])
        ) \
        .when(
            lambda: to_tool(a_tool)
        ) \
        .then(
            all_of(
                _the_schema_forbids_anything_else(),
                _every_nested_object_forbids_anything_else()
            )
        )


@pytest.mark.unit
def test_stamping_an_offer_strict_leaves_the_definition_as_it_was_written() -> None:
    # A tool's properties are usually a module-level constant somebody wrote.
    # Stamped where they lie, the first offer would rewrite the definition
    # itself, and every later reader of it would see an offer rather than what
    # was written.
    a_nested_record = {
        FILES: {
            TYPE_KEY: ARRAY_TYPE,
            ITEMS_KEY: {TYPE_KEY: OBJECT_TYPE,
                        PROPERTIES_KEY: {FILE_PATH: {TYPE_KEY: STRING_TYPE}},
                        REQUIRED_KEY: [FILE_PATH]}
        }
    }

    Scenario() \
        .given(
            a_tool := _a_tool_definition(properties=a_nested_record, required=[FILES]),
            as_written := copy.deepcopy(a_nested_record)
        ) \
        .when(
            lambda: to_tool(a_tool)
        ) \
        .then(
            _the_definition_still_reads(a_tool, as_written)
        )


@pytest.mark.unit
def test_a_tool_that_takes_nothing_is_still_offered_as_an_object() -> None:
    # A tool with no arguments is a real case - the answer tool aside, a
    # retrieval call can legitimately take its defaults. Its schema still has
    # to be an object with an empty property set, because a schema that omitted
    # the shape entirely is not one the API accepts.
    no_properties: dict[str, Any] = {}
    nothing_required: list[str] = []

    Scenario() \
        .given(
            a_tool := _a_tool_definition(properties=no_properties,
                                         required=nothing_required)
        ) \
        .when(
            lambda: to_tool(a_tool)
        ) \
        .then(
            all_of(
                _the_schema_describes_an_object(),
                _the_schema_offers(no_properties),
                _the_schema_requires(nothing_required)
            )
        )


@pytest.mark.unit
def test_what_a_tool_calls_prose_is_never_offered() -> None:
    # Which arguments are prose is how a reply is read, not anything the model
    # is told: offered, it would be a field of the schema no API knows, and a
    # request that changed for every tool declaring it.
    some_properties = {EXPLANATION: {TYPE_KEY: STRING_TYPE}, FILES: {TYPE_KEY: ARRAY_TYPE}}
    some_required = [EXPLANATION, FILES]

    Scenario() \
        .given(
            a_tool_calling_nothing_prose := _a_tool_definition(properties=some_properties,
                                                               required=some_required)
        ) \
        .when(
            lambda: to_tool(_a_tool_definition(properties=some_properties,
                                               required=some_required,
                                               prose=frozenset({EXPLANATION})))
        ) \
        .then(
            _the_offer_is(to_tool(a_tool_calling_nothing_prose))
        )


def _the_offer_is(expected: ToolParam) -> Assertion[ToolParam]:
    """The offer whole, as the API is sent it."""
    def assertion(offer: ToolParam) -> bool:
        if offer != expected:
            raise AssertionError(f"Expected the offer [{expected}], got [{offer}].")

        return True

    return assertion


def _the_offer_names(name: str) -> Assertion[ToolParam]:
    """The name the model calls, and the dispatcher looks up."""
    def assertion(offer: ToolParam) -> bool:
        if offer.get(NAME_KEY) != name:
            raise AssertionError(
                f"Expected the offer to name [{name}], got [{offer.get(NAME_KEY)}]."
            )

        return True

    return assertion


def _the_offer_describes_it_as(description: str) -> Assertion[ToolParam]:
    """What tells the model when to reach for this tool rather than another."""
    def assertion(offer: ToolParam) -> bool:
        if offer.get(DESCRIPTION_KEY) != description:
            raise AssertionError(
                f"Expected the offer to describe it as [{description}], "
                f"got [{offer.get(DESCRIPTION_KEY)}]."
            )

        return True

    return assertion


def _the_schema_of(offer: ToolParam) -> dict[str, Any]:
    """The offer's input schema, as the plain mapping it is."""
    schema: Any = offer.get(INPUT_SCHEMA_KEY, {})

    return dict(schema)


def _the_schema_offers(properties: dict[str, Any]) -> Assertion[ToolParam]:
    """The arguments the model may name."""
    def assertion(offer: ToolParam) -> bool:
        offered = _the_schema_of(offer).get(PROPERTIES_KEY)
        if offered != properties:
            raise AssertionError(
                f"Expected the schema to offer [{properties}], got [{offered}]."
            )

        return True

    return assertion


def _the_schema_requires(required: list[str]) -> Assertion[ToolParam]:
    """The arguments the model may not leave out."""
    def assertion(offer: ToolParam) -> bool:
        demanded = _the_schema_of(offer).get(REQUIRED_KEY)
        if demanded != required:
            raise AssertionError(
                f"Expected the schema to require [{required}], got [{demanded}]."
            )

        return True

    return assertion


def _the_offer_is_strict() -> Assertion[ToolParam]:
    """The flag that makes the model's arguments match the schema exactly."""
    def assertion(offer: ToolParam) -> bool:
        if offer.get(STRICT_KEY) is not True:
            raise AssertionError(
                f"Expected the offer to be strict, got [{offer.get(STRICT_KEY)}]."
            )

        return True

    return assertion


def _the_schema_forbids_anything_else() -> Assertion[ToolParam]:
    """The other half of strictness, and the half that is easy to forget."""
    def assertion(offer: ToolParam) -> bool:
        forbids = _the_schema_of(offer).get(ADDITIONAL_PROPERTIES_KEY)
        if forbids is not False:
            raise AssertionError(
                f"Expected the schema to forbid unlisted arguments, got [{forbids}]."
            )

        return True

    return assertion


def _every_nested_object_forbids_anything_else() -> Assertion[ToolParam]:
    """Strictness all the way down, not only at the top.

    The API refuses a schema whose nested objects are permissive, and it refuses
    the whole request rather than the one tool - so a tool carrying a nested
    object takes every other tool down with it, and reports an HTTP status
    rather than the omission.
    """
    def assertion(offer: ToolParam) -> bool:
        permissive = _objects_that_permit_anything(_the_schema_of(offer))
        if permissive:
            raise AssertionError(
                f"Expected every object in the schema to forbid unlisted "
                f"arguments, got [{permissive}] without it."
            )

        return True

    return assertion


def _objects_that_permit_anything(node: Any) -> list[Any]:
    """Every object anywhere in the schema that did not say `false`."""
    if isinstance(node, dict):
        found = [
            permissive
            for value in node.values()
            for permissive in _objects_that_permit_anything(value)
        ]

        if node.get(TYPE_KEY) == OBJECT_TYPE and node.get(
            ADDITIONAL_PROPERTIES_KEY
        ) is not False:
            found.append(node)

        return found

    if isinstance(node, list):
        return [
            permissive
            for value in node
            for permissive in _objects_that_permit_anything(value)
        ]

    return []


def _the_schema_describes_an_object() -> Assertion[ToolParam]:
    """A tool's arguments are always a named set, never a bare value."""
    def assertion(offer: ToolParam) -> bool:
        described = _the_schema_of(offer).get(TYPE_KEY)
        if described != OBJECT_TYPE:
            raise AssertionError(
                f"Expected the schema to describe an [{OBJECT_TYPE}], got [{described}]."
            )

        return True

    return assertion


def _the_definition_still_reads(tool: ToolDefinition,
                                properties: dict[str, Any]) -> Assertion[ToolParam]:
    """That rendering an offer left the definition it was rendered from alone."""
    def assertion(_: ToolParam) -> bool:
        if tool.properties != properties:
            raise AssertionError(
                f"Expected the definition to still read [{properties}], got "
                f"[{tool.properties}]."
            )

        return True

    return assertion


def _a_tool_definition(name: str = SOME_TOOL,
                       description: str = DONT_CARE_DESCRIPTION,
                       properties: dict[str, Any] | None = None,
                       required: list[str] | None = None,
                       prose: frozenset[str] = frozenset()) -> ToolDefinition:
    return ToolDefinition(
        name=name,
        description=description,
        properties=properties if properties is not None else {},
        required=required if required is not None else [],
        prose=prose
    )

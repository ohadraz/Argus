"""How Argus's own word to the model between two turns reaches it.

A notice - that this is the last turn, and that a lead shown is to be weighed
in it - is Argus speaking, not something a tool read, and a result is where
text from outside Argus arrives. So it goes on the operator's channel: a system
message mid-conversation, on a model that takes one, and a text block after the
results in the same message on every other.

Which channel a model gets is the adapter's rule, read off the model, and no
caller's choice. The investigator eval held every channel at ten of ten, so it
shows no channel losing a bar the last result held and cannot rank them; the
rule set before it ran is what chose the system message.
"""

from __future__ import annotations

from unittest.mock import Mock

import pytest
from argus_testkit import (
    Assertion,
    Scenario,
    all_of,
    an_error_was_raised,
    attempting,
    the_answer_was,
    the_error_mentioned,
)
from core.models import Ask, ModelPolicy, Notice, ToolResult, ToolResults, Transcript, Turn
from llm_anthropic import (
    ASSISTANT_ROLE,
    CONTENT_KEY,
    MESSAGES_KEY,
    ROLE_KEY,
    SYSTEM_ROLE,
    TAKE_A_SYSTEM_MESSAGE,
    TEXT_KEY,
    TEXT_TYPE,
    TOOL_RESULT_TYPE,
    TOOL_USE_ID_KEY,
    TYPE_FIELD,
    USER_ROLE,
    AnthropicLLMClient,
    NoticeChannel,
    a_notice_channel_for,
    to_messages,
)

from llm_anthropic_test.framework.llm import an_api_that_answers, settings_that_reach_no_api

SOME_NOTICE = "This is your last turn: answer now, with final_answer."
SOME_CALL_ID = "toolu_01"
SOME_CONTENT = "22:14 flag switched"
SOME_REMARK = "That turn asked for nothing."
DONT_CARE_TOKENS = 1

SOME_MODEL_TAKING_A_SYSTEM_MESSAGE = "claude-sonnet-5-5"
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


@pytest.mark.unit
def test_a_notice_as_the_system_goes_as_a_system_message_of_its_own() -> None:
    Scenario() \
        .given(
            some_transcript := _results_then_the_notice()
        ) \
        .when(
            lambda: to_messages(some_transcript, notice_as=NoticeChannel.AS_THE_SYSTEM)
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
            some_transcript := _results_then_the_notice()
        ) \
        .when(
            lambda: to_messages(some_transcript, notice_as=NoticeChannel.AFTER_THE_RESULTS)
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
            some_transcript := _a_remark_then_the_notice()
        ) \
        .when(
            lambda: to_messages(some_transcript, notice_as=channel)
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
            some_transcript := [*_results_then_the_notice(), _a_turn_that_said(some_answer)]
        ) \
        .when(
            lambda: to_messages(some_transcript, notice_as=NoticeChannel.AS_THE_SYSTEM)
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
    some_api = an_api_that_answers()
    a_client = AnthropicLLMClient(settings_that_reach_no_api(), policy=ModelPolicy(model=model),
                                  client=some_api)

    Scenario() \
        .given(some_transcript := _results_then_the_notice()) \
        .when(lambda: a_client.converse(some_transcript, [])) \
        .then(_the_request_sent(some_api, sent))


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


def _results_then_the_notice() -> Transcript:
    return [ToolResults(results=[ToolResult(call_id=SOME_CALL_ID, content=SOME_CONTENT)]),
            Notice(text=SOME_NOTICE)]


def _a_remark_then_the_notice() -> Transcript:
    return [Ask(text=SOME_REMARK), Notice(text=SOME_NOTICE)]


def _a_turn_that_said(words: str) -> Turn:
    return Turn(text=words, tool_calls=[], input_tokens=DONT_CARE_TOKENS,
                output_tokens=DONT_CARE_TOKENS)


def _the_request_sent(api: Mock, expected: list[dict[str, object]]) -> Assertion[Turn]:
    """The request's messages were exactly these."""
    def assertion(_: Turn) -> bool:
        messages = api.messages.create.call_args.kwargs[MESSAGES_KEY]

        if messages != expected:
            raise AssertionError(f"Expected the request to send {expected}, and it sent "
                                 f"{messages}.")

        return True

    return assertion

"""How Argus's own word to the model between two turns reaches it.

A notice - that this is the last turn, and that a lead shown is to be weighed
in it - is Argus speaking, not something a tool read. Inside a tool result it
arrived where text from outside Argus arrives, and where a model trained against
injected instructions weighs an instruction least. So it goes on the
operator's channel: a system message mid-conversation, on a model that takes
one, or a text block after the results in the same message, which every model
takes.

Whether moving it helps is the eval's to measure, and until it has, every
client sends the notice where it always went: after the last result's content,
to the byte. The eval compares the three channels by asking a client for one -
a constructor's argument, which a deployment cannot set.
"""

from __future__ import annotations

from typing import Any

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
    IS_ERROR_KEY,
    MESSAGES_KEY,
    ROLE_KEY,
    SYSTEM_ROLE,
    TEXT_KEY,
    TEXT_TYPE,
    TOOL_RESULT_TYPE,
    TOOL_USE_ID_KEY,
    TYPE_FIELD,
    USER_ROLE,
    AnthropicLLMClient,
    NoticeChannel,
    to_messages,
)

from llm_anthropic_test.framework.llm import an_api_that_answers, settings_that_reach_no_api

SOME_NOTICE = "This is your last turn: answer now, with final_answer."
SOME_CALL_ID = "toolu_01"
SOME_CONTENT = "22:14 flag switched"
SOME_REMARK = "That turn asked for nothing."

# What Argus said between a result and its notice before the notice moved: the
# arm that keeps it there must send today's request to the byte.
WHAT_SEPARATED_THEM = "\n\n"

SOME_MODEL_TAKING_THE_SYSTEM_ROLE = "claude-sonnet-5-5"
SOME_MODEL_NOT_TAKING_IT = "claude-haiku-4-5"

# The one result and the notice, as the API is sent them.
THE_RESULT_SENT: dict[str, Any] = {TYPE_FIELD: TOOL_RESULT_TYPE, TOOL_USE_ID_KEY: SOME_CALL_ID,
                                   CONTENT_KEY: SOME_CONTENT}
THE_NOTICE_SENT_AS_TEXT: dict[str, Any] = {TYPE_FIELD: TEXT_TYPE, TEXT_KEY: SOME_NOTICE}
THE_NOTICE_SENT_AS_THE_SYSTEM: dict[str, Any] = {ROLE_KEY: SYSTEM_ROLE, CONTENT_KEY: SOME_NOTICE}


@pytest.mark.unit
def test_a_notice_asked_as_the_system_goes_as_a_system_message_of_its_own() -> None:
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
def test_a_notice_asked_after_the_results_goes_as_text_after_them_in_the_same_message(
) -> None:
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
@pytest.mark.parametrize("failed", [True, False], ids=["failed", "answered"])
def test_a_notice_in_the_last_result_is_said_after_its_content_as_argus_said_it_before(
        failed: bool) -> None:
    # The eval's control: what every model was sent before the notice moved,
    # to the byte, so the arms differ in the notice's place alone.
    Scenario() \
        .given(
            some_transcript := _results_then_the_notice(failed=failed)
        ) \
        .when(
            lambda: to_messages(some_transcript, notice_as=NoticeChannel.IN_THE_LAST_RESULT)
        ) \
        .then(
            the_answer_was([
                {ROLE_KEY: USER_ROLE, CONTENT_KEY: [
                    _the_result_sent_saying(SOME_CONTENT + WHAT_SEPARATED_THEM + SOME_NOTICE,
                                            failed=failed)
                ]}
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
    ]),
    (NoticeChannel.IN_THE_LAST_RESULT, [
        {ROLE_KEY: USER_ROLE, CONTENT_KEY: SOME_REMARK + WHAT_SEPARATED_THEM + SOME_NOTICE}
    ])
], ids=["as-the-system", "after-the-results", "in-the-last-result"])
def test_a_notice_after_a_turn_that_asked_for_nothing_follows_the_remark_it_is_told(
        channel: NoticeChannel, expected: list[dict[str, Any]]) -> None:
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
@pytest.mark.parametrize("model", [SOME_MODEL_TAKING_THE_SYSTEM_ROLE, SOME_MODEL_NOT_TAKING_IT],
                         ids=["takes-the-system-role", "does-not"])
def test_a_client_told_nothing_sends_the_notice_in_the_last_result_as_argus_always_has(
        model: str) -> None:
    # Until the eval has measured that another channel holds every bar this one
    # does, no model is sent the notice anywhere else: a move nobody measured
    # is a change to every walk's last turn on a guess.
    some_api = an_api_that_answers()
    a_client = AnthropicLLMClient(settings_that_reach_no_api(), policy=ModelPolicy(model=model),
                                  client=some_api)

    Scenario() \
        .given(some_transcript := _results_then_the_notice()) \
        .when(lambda: a_client.converse(some_transcript, [])) \
        .then(_the_request_sent(some_api, [
            {ROLE_KEY: USER_ROLE, CONTENT_KEY: [
                _the_result_sent_saying(SOME_CONTENT + WHAT_SEPARATED_THEM + SOME_NOTICE)
            ]}
        ]))


@pytest.mark.unit
@pytest.mark.parametrize("channel, sent", [
    (NoticeChannel.AS_THE_SYSTEM, [
        {ROLE_KEY: USER_ROLE, CONTENT_KEY: [THE_RESULT_SENT]},
        THE_NOTICE_SENT_AS_THE_SYSTEM
    ]),
    (NoticeChannel.AFTER_THE_RESULTS, [
        {ROLE_KEY: USER_ROLE, CONTENT_KEY: [THE_RESULT_SENT, THE_NOTICE_SENT_AS_TEXT]}
    ])
], ids=["as-the-system", "after-the-results"])
def test_a_client_told_where_to_send_the_notice_sends_it_there(
        channel: NoticeChannel, sent: list[dict[str, Any]]) -> None:
    # The eval's seam: each arm is asked of the same model, so a difference in
    # the answers is the channel's. A constructor's argument, never a setting.
    some_api = an_api_that_answers()
    a_client = AnthropicLLMClient(settings_that_reach_no_api(),
                                  policy=ModelPolicy(model=SOME_MODEL_TAKING_THE_SYSTEM_ROLE),
                                  client=some_api,
                                  notice_as=channel)

    Scenario() \
        .given(some_transcript := _results_then_the_notice()) \
        .when(lambda: a_client.converse(some_transcript, [])) \
        .then(_the_request_sent(some_api, sent))


@pytest.mark.unit
def test_a_notice_after_the_model_s_own_turn_is_refused_rather_than_written_into_it() -> None:
    # A notice follows what the model is told. Written into a turn of the
    # model's own, Argus's words would be sent back as the model's.
    Scenario() \
        .given(
            some_transcript := _a_turn_then_the_notice()
        ) \
        .when(
            attempting(lambda: to_messages(some_transcript,
                                           notice_as=NoticeChannel.IN_THE_LAST_RESULT))
        ) \
        .then(
            all_of(
                an_error_was_raised(ValueError),
                the_error_mentioned("notice")
            )
        )


def _results_then_the_notice(failed: bool = False) -> Transcript:
    return [ToolResults(results=[ToolResult(call_id=SOME_CALL_ID, content=SOME_CONTENT,
                                            failed=failed)]),
            Notice(text=SOME_NOTICE)]


def _a_turn_then_the_notice() -> Transcript:
    return [_a_turn_that_said(SOME_CONTENT), Notice(text=SOME_NOTICE)]


def _a_remark_then_the_notice() -> Transcript:
    return [Ask(text=SOME_REMARK), Notice(text=SOME_NOTICE)]


def _the_result_sent_saying(content: str, failed: bool = False) -> dict[str, Any]:
    """The one result's block saying `content`, as the API is sent it."""
    block: dict[str, Any] = {**THE_RESULT_SENT, CONTENT_KEY: content}
    if failed:
        block[IS_ERROR_KEY] = True

    return block


def _a_turn_that_said(words: str) -> Turn:
    dont_care_tokens = 1

    return Turn(text=words, tool_calls=[], input_tokens=dont_care_tokens,
                output_tokens=dont_care_tokens)


def _the_request_sent(api: Any, expected: list[dict[str, Any]]) -> Assertion[Turn]:
    """The request's messages were exactly these."""
    def assertion(_: Turn) -> bool:
        messages = api.messages.create.call_args.kwargs[MESSAGES_KEY]

        if messages != expected:
            raise AssertionError(f"Expected the request to send {expected}, and it sent "
                                 f"{messages}.")

        return True

    return assertion

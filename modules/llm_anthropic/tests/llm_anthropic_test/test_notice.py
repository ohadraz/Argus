"""How Argus's own word to the model between two turns reaches it.

A notice - that this is the last turn, and that a lead shown is to be weighed
in it - is Argus speaking, not something a tool read, and a result is where
text from outside Argus arrives. So it goes on the operator's channel: a system
message mid-conversation, on a model that takes one, and a text block after the
results in the same message on every other.

Which channel a model gets is the translation's rule, read off the model, and no
caller's choice. The investigator eval held every channel at ten of ten, so it
shows no channel losing a bar the last result held and cannot rank them; the
rule set before it ran is what chose the system message.

How each channel is written, and which one a model takes, is the translation's
(`test_translating.py`). What this file holds is the client's half: that it
sends a notice on the channel its model takes.
"""

from __future__ import annotations

from unittest.mock import Mock

import pytest
from argus_testkit import Assertion, Scenario
from core.models import ModelPolicy, Turn
from llm_anthropic import (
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
)

from llm_anthropic_test.framework.builders import a_result_then_a_notice
from llm_anthropic_test.framework.llm import an_api_that_answers, settings_that_reach_no_api

SOME_NOTICE = "This is your last turn: answer now, with final_answer."
SOME_CALL_ID = "toolu_01"
SOME_CONTENT = "22:14 flag switched"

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

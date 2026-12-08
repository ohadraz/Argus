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

How a turn is kept as it arrived and sent back that way is the translation's
(`test_translating.py`). What this file holds is the client's half: which
thoughts it sends back beside which tools, and what it asks of the API when it
sends thinking back and when it does not.
"""

from __future__ import annotations

from unittest.mock import Mock

import pytest
from anthropic.types import TextBlock, ThinkingBlock
from argus_testkit import Assertion, Scenario
from core.models import Ask, ModelPolicy, ToolDefinition, Turn
from llm_anthropic import (
    ASSISTANT_ROLE,
    BETA_HEADER,
    BLOCK_BINDING_KEY,
    CONTENT_KEY,
    DROP_BLOCK,
    EXTRA_HEADERS_KEY,
    MESSAGES_KEY,
    PREFIX_MISMATCH_BEHAVIOR_KEY,
    ROLE_KEY,
    TEXT_TYPE,
    THINKING_BINDING_BETA,
    THINKING_KEY,
    THINKING_TYPE,
    TYPE_FIELD,
    AnthropicLLMClient,
)

from llm_anthropic_test.framework.anthropic_world import a_message_of
from llm_anthropic_test.framework.llm import an_api_that_answers, settings_that_reach_no_api

SOME_THOUGHT = "The flag switched a minute before the errors began."
SOME_SIGNATURE = "some-signature"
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
        TextBlock(type=TEXT_TYPE, text=SOME_CONTENT)
    )
    a_client = AnthropicLLMClient(settings_that_reach_no_api(),
                                  policy=ModelPolicy(model=SOME_MODEL),
                                  client=an_api, echo_thinking=True)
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
            _the_thought_was_sent_back(an_api, kept=kept)
        )


@pytest.mark.unit
def test_a_client_sending_thinking_back_asks_for_a_changed_history_s_block_dropped() -> None:
    # The net under the strip: an edit nobody knew Argus made degrades the
    # request rather than failing it, whatever the account's age.
    an_api = an_api_that_answers()
    a_client = AnthropicLLMClient(settings_that_reach_no_api(),
                                  policy=ModelPolicy(model=SOME_MODEL),
                                  client=an_api, echo_thinking=True)

    Scenario() \
        .given(some_transcript := [Ask(text=SOME_CONTENT)]) \
        .when(lambda: a_client.converse(some_transcript, [])) \
        .then(_the_request_asked_for_drops(an_api, asked=True))


@pytest.mark.unit
def test_a_client_told_nothing_asks_nothing_of_how_blocks_are_bound() -> None:
    # Today's request: no field, and no beta header.
    an_api = an_api_that_answers()
    a_client = AnthropicLLMClient(settings_that_reach_no_api(),
                                  policy=ModelPolicy(model=SOME_MODEL),
                                  client=an_api)

    Scenario() \
        .given(some_transcript := [Ask(text=SOME_CONTENT)]) \
        .when(lambda: a_client.converse(some_transcript, [])) \
        .then(_the_request_asked_for_drops(an_api, asked=False))


def _the_thought_was_sent_back(api: Mock, *, kept: bool) -> Assertion[Turn]:
    """The last request sent the first turn's thought back, or left it out."""
    def assertion(_: Turn) -> bool:
        messages = api.messages.create.call_args.kwargs[MESSAGES_KEY]
        said = [message[CONTENT_KEY] for message in messages
                if message[ROLE_KEY] == ASSISTANT_ROLE]
        sent = any(block[TYPE_FIELD] == THINKING_TYPE for block in said[0])

        if sent != kept:
            raise AssertionError(f"Expected the first turn's thought "
                                 f"[{'sent back' if kept else 'left out'}], and it was "
                                 f"[{'sent back' if sent else 'left out'}]: [{said[0]}].")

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

"""Anthropic, as the provider a process's wiring hands out.

What the port asks of a provider is two things - a name telemetry calls it by,
and a client per policy - and what this file pins is that the second is built
the way the factory always built one: under the policy it was asked for, over
the SDK client the provider holds. And that the provider a root opens holds one
SDK client, built from its settings, which is closed when the root lets it go.
The client's own behaviour is the rest of this directory's.
"""

from __future__ import annotations

from contextlib import AbstractContextManager
from typing import Final
from unittest.mock import Mock

import anthropic
import pytest
from argus_testkit import Assertion, Scenario, all_of, the_answer_was
from core.models import Ask, ModelPolicy, Reasoning, ToolDefinition, Turn
from llm_anthropic import (
    EFFORT_ON_THE_WIRE,
    GEN_AI_PROVIDER_ANTHROPIC,
    MODEL_KEY,
    TRANSPORT_RETRIES,
    UNUSED_API_KEY,
    AnthropicProvider,
    AnthropicSettings,
    a_provider_at,
    an_sdk_for,
)

from llm_anthropic_test.framework.anthropic_world import EFFORT_KEY, OUTPUT_CONFIG_KEY
from llm_anthropic_test.framework.llm import an_api_that_answers, settings_that_reach_no_api

SOME_KEY: Final = "some-key"
SOME_ADDRESS: Final = "http://127.0.0.1:8091"


@pytest.mark.unit
def test_the_provider_is_named_as_telemetry_names_anthropic() -> None:
    # The span every call is timed under names who answered. A provider that
    # named itself anything else would split one vendor's calls across two
    # names on every dashboard that groups by it.
    Scenario() \
        .when(
            lambda: AnthropicProvider(settings_that_reach_no_api()).name
        ) \
        .then(
            the_answer_was(GEN_AI_PROVIDER_ANTHROPIC)
        )


@pytest.mark.unit
def test_a_client_the_provider_builds_asks_under_the_policy_it_was_given() -> None:
    # One provider serves every agent of a process, and each agent asks for its
    # own model and effort. A client built under any policy but the one asked
    # for would answer as the wrong agent, in the right shape.
    some_api = an_api_that_answers()
    some_policy = ModelPolicy(model="claude-haiku-4-5", effort=Reasoning.HIGHER)
    a_provider = AnthropicProvider(settings_that_reach_no_api(), sdk=some_api)
    dont_care_transcript = [Ask(text="dont care what was asked")]

    Scenario() \
        .when(
            lambda: a_provider.client(some_policy).converse(dont_care_transcript, [_a_tool()])
        ) \
        .then(
            all_of(
                _the_request_named(some_api, MODEL_KEY, some_policy.model),
                _the_request_named(some_api, OUTPUT_CONFIG_KEY,
                                   {EFFORT_KEY: EFFORT_ON_THE_WIRE[some_policy.effort]})
            )
        )


@pytest.mark.unit
def test_two_providers_reached_the_same_way_are_the_same_provider() -> None:
    # A value, so a binding can be read for which provider it was given - the
    # judge's at its own address, the agents' at theirs - without a client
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
        .when(
            lambda: _the_sdk_held_by(a_provider_at(AnthropicSettings(
                anthropic_api_key=SOME_KEY, anthropic_base_url=SOME_ADDRESS)))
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
        .when(
            lambda: _the_sdk_held_by(a_provider_at(settings_that_reach_no_api()),
                                     failing=failing)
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
        .when(lambda: an_sdk_for(AnthropicSettings(anthropic_api_key=configured_key,
                                                   anthropic_base_url=SOME_ADDRESS))) \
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
        .when(lambda: an_sdk_for(AnthropicSettings(anthropic_api_key=configured_key,
                                                   anthropic_base_url=""))) \
        .then(_built_with(api_key=configured_key))


@pytest.mark.unit
def test_an_sdk_retries_as_many_times_as_argus_chose() -> None:
    # Two is also the SDK's own default, so this cannot tell the two apart
    # today; it fails when the argument is dropped and the default moves, which
    # is the change `TRANSPORT_RETRIES` is named to keep from passing unseen.
    Scenario() \
        .when(lambda: an_sdk_for(settings_that_reach_no_api()).max_retries) \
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


def _the_request_named(api: Mock, field: str, expected: object) -> Assertion[Turn]:
    def assertion(_: Turn) -> bool:
        asked = api.messages.create.call_args.kwargs.get(field)

        if asked != expected:
            raise AssertionError(f"Expected the request's [{field}] to be [{expected}], "
                                 f"got [{asked}].")

        return True

    return assertion


def _a_tool() -> ToolDefinition:
    return ToolDefinition(
        name="get_logs",
        description="Return the service's log lines for a time window.",
        properties={"window_start": {"type": "string"}},
        required=["window_start"]
    )

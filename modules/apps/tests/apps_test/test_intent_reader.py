"""What the Intent Reader's root asks its model provider under, for each of the
process's two calls.

Which vendor that is, is chosen in `apps.adapters.model_provider`. What a message
means is `message_intent`'s, and tested there.
"""

from __future__ import annotations

from typing import cast
from unittest.mock import MagicMock, call, create_autospec

import pytest
from agent_runtime import LLMClient, ModelPolicy, ModelProvider, Reasoning
from apps.adapters.model_provider import ModelSettings
from apps.intent_reader import the_models_for
from argus_testkit import Assertion, Scenario, as_handed
from core.replay import Recorder, Replay
from message_intent import IntentSettings, ModelFor, answering_policy

# Which model and effort each of the Intent Reader's two calls asks - none of
# them the defaults, and no two alike, so a binding that ignored the settings, or
# read one call's for the other's, could not pass by agreeing with them.
SOME_CLASSIFYING_MODEL = "claude-haiku-4-5"
SOME_CLASSIFYING_EFFORT = Reasoning.MEDIUM
SOME_ANSWERING_MODEL = "claude-sonnet-4-6"
SOME_ANSWERING_EFFORT = Reasoning.HIGHER


@pytest.mark.unit
def test_each_call_is_answered_by_the_process_s_provider_under_its_own_policy() -> None:
    # Seen by building a client with each binding, because that is the only place it
    # can be: a client built over another provider or under the wrong model answers
    # in the same shape. Which models are asked is the settings' to say, since a
    # provider names none.
    Scenario() \
        .given(
            the_provider := _a_provider_keeping_what_it_is_asked(),
            the_provider_s_settings := _settings_naming(classifying=SOME_CLASSIFYING_MODEL,
                                                        answering=SOME_ANSWERING_MODEL),
            the_process_settings := _settings_asking_with(SOME_CLASSIFYING_EFFORT,
                                                          SOME_ANSWERING_EFFORT)
        ) \
        .when(
            lambda: _a_client_built_with_each(
                the_models_for(the_process_settings, the_provider_s_settings, the_provider)
            )
        ) \
        .then(
            _it_was_asked_for_a_client_under(
                the_provider,
                [ModelPolicy(model=SOME_CLASSIFYING_MODEL, effort=SOME_CLASSIFYING_EFFORT),
                 answering_policy(SOME_ANSWERING_MODEL, SOME_ANSWERING_EFFORT)]
            )
        )


def _a_provider_keeping_what_it_is_asked() -> ModelProvider:
    """A provider that keeps what each client it is asked for is asked under."""
    provider: ModelProvider = create_autospec(ModelProvider, instance=True)

    return provider


def _settings_naming(*, classifying: str, answering: str) -> ModelSettings:
    """The provider's settings, naming one model to classify with and another to
    answer with."""
    return as_handed(ModelSettings)(classifying_model=classifying, answering_model=answering)


def _settings_asking_with(classifying: Reasoning, answering: Reasoning) -> IntentSettings:
    """The process's settings, classifying with `classifying` and answering
    with `answering`."""
    return as_handed(IntentSettings)(classifying_effort=classifying, answering_effort=answering)


def _a_client_built_with_each(models: tuple[ModelFor, ModelFor]) -> list[LLMClient]:
    """A client for one incident from each binding: the one classifying a message,
    then the one answering a question."""
    dont_care_incident_id = "6f1c2a8e-4b1d-4c6e-9a51-0d2f3b7e8c11"
    receipts = Replay(dont_care_incident_id, create_autospec(Recorder, instance=True))

    return [a_client_for(receipts) for a_client_for in models]


def _it_was_asked_for_a_client_under(provider: ModelProvider,
                                     policies: list[ModelPolicy]) -> Assertion[list[LLMClient]]:
    """That `provider` was asked for one client under each of `policies`, in order,
    and for no other."""
    def assertion(dont_care_clients: list[LLMClient]) -> bool:
        asked = cast(MagicMock, provider).client.call_args_list

        if asked != [call(policy) for policy in policies]:
            raise AssertionError(
                f"Expected the process's provider asked for a client under each of {policies}, "
                f"got {asked}."
            )

        return True

    return assertion

"""Who answers the Intent Reader's model calls, as its root chooses.

The one place that process names a model vendor. What a message means is
`message_intent`'s, and tested there.
"""

from __future__ import annotations

from typing import Any

import pytest
from agent_runtime import ModelPolicy, Reasoning
from apps.intent_reader import the_models_for
from argus_testkit import Assertion, Scenario, all_of, as_handed
from llm_anthropic import AnthropicProvider, AnthropicSettings
from message_intent.answering import answering_policy
from message_intent.settings import IntentSettings

# Where this process's model is reached, and which model and effort each of the
# Intent Reader's two calls asks - none of them the defaults, and no two alike,
# so a binding that ignored the settings, or read one call's for the other's,
# could not pass by agreeing with them.
SOME_ADDRESS = "http://intent-reader.invalid"
SOME_CLASSIFYING_MODEL = "claude-haiku-4-5"
SOME_CLASSIFYING_EFFORT = Reasoning.MEDIUM
SOME_ANSWERING_MODEL = "claude-sonnet-4-6"
SOME_ANSWERING_EFFORT = Reasoning.HIGHER


@pytest.mark.unit
def test_each_call_is_answered_by_the_process_s_provider_under_its_own_policy() -> None:
    # The one place this process chooses who answers. Read off the bindings,
    # because that is the only place it can be seen: a client built over
    # another provider or under the wrong model answers in the same shape.
    the_provider = AnthropicProvider(as_handed(AnthropicSettings)(anthropic_api_key="",
                                                                  anthropic_base_url=SOME_ADDRESS,
                                                                  classifying_model=SOME_CLASSIFYING_MODEL,
                                                                  answering_model=SOME_ANSWERING_MODEL))

    Scenario() \
        .given(
            the_process_settings := _settings_asking_with(SOME_CLASSIFYING_EFFORT,
                                                          SOME_ANSWERING_EFFORT)
        ) \
        .when(lambda: the_models_for(the_process_settings, the_provider)) \
        .then(all_of(
            _the_classifying_one(_built_over(
                the_provider,
                ModelPolicy(model=SOME_CLASSIFYING_MODEL, effort=SOME_CLASSIFYING_EFFORT))),
            _the_answering_one(_built_over(
                the_provider,
                answering_policy(SOME_ANSWERING_MODEL, SOME_ANSWERING_EFFORT)))
        ))


def _settings_asking_with(classifying: Reasoning, answering: Reasoning) -> IntentSettings:
    """The process's settings, classifying with `classifying` and answering
    with `answering`."""
    return as_handed(IntentSettings)(classifying_effort=classifying, answering_effort=answering)


def _the_classifying_one(holds: Assertion[Any]) -> Assertion[tuple[Any, Any]]:
    """That the first binding, the one classifying a message, `holds`."""
    def assertion(bindings: tuple[Any, Any]) -> bool:
        return holds(bindings[0])

    return assertion


def _the_answering_one(holds: Assertion[Any]) -> Assertion[tuple[Any, Any]]:
    """That the second binding, the one answering a question, `holds`."""
    def assertion(bindings: tuple[Any, Any]) -> bool:
        return holds(bindings[1])

    return assertion


def _built_over(provider: AnthropicProvider, policy: ModelPolicy) -> Assertion[Any]:
    """That the binding builds each client over `provider`, under `policy`."""
    def assertion(binding: Any) -> bool:
        reached = next(iter(getattr(binding, "args", ())), None)
        asked_under = getattr(binding, "keywords", {}).get("policy")

        if reached is not provider or asked_under != policy:
            # By address alone: the settings carry the key.
            raise AssertionError(
                f"Expected clients built over the provider at "
                f"[{provider.settings.anthropic_base_url}] under [{policy}], got one at "
                f"[{getattr(getattr(reached, 'settings', None), 'anthropic_base_url', None)}] "
                f"under [{asked_under}]."
            )

        return True

    return assertion

"""What the Intent Reader's root asks its model provider under, for each of the
process's two calls, and what the process waits out and ends of, as it starts and
in its two loops.

Which vendor that is, is chosen in `apps.adapters.model_provider`. What a message
means is `message_intent`'s, and tested there; how often a look is taken is
`background_loop`'s.
"""

from __future__ import annotations

from contextlib import nullcontext
from typing import cast
from unittest.mock import MagicMock, Mock, call, create_autospec, sentinel

import pytest
from agent_runtime import LLMClient, ModelPolicy, ModelProvider, Reasoning
from apps.adapters.model_provider import ModelSettings
from apps.intent_reader import keep_looking, the_models_for, the_pool_once_it_opens
from argus_testkit import (
    Assertion,
    Kept,
    Scenario,
    all_of,
    an_error_was_raised,
    as_handed,
    attempting,
    dont_care_sleep,
    nothing_was_collected,
    the_answer_was,
    these_were_collected,
)
from core.replay import Recorder, Replay
from message_intent import IntentSettings, ModelFor, answering_policy
from postgres import SchemaNotApplied, StoreError

from apps_test.framework.passes import (
    A_REFUSAL,
    MORE_THAN_THE_TRIES,
    THE_DATABASE_OUT_OF_REACH,
    TheCaseIsOver,
    passes_that_fail_with,
)

# Which model and effort each of the Intent Reader's two calls asks - none of
# them the defaults, and no two alike, so a binding that ignored the settings, or
# read one call's for the other's, could not pass by agreeing with them.
SOME_CLASSIFYING_MODEL = "claude-haiku-4-5"
SOME_CLASSIFYING_EFFORT = Reasoning.MEDIUM
SOME_ANSWERING_MODEL = "claude-sonnet-4-6"
SOME_ANSWERING_EFFORT = Reasoning.HIGHER

DONT_CARE_WHICH_LOOK = "understanding"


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


@pytest.mark.unit
def test_the_intent_reader_waits_out_a_database_out_of_reach() -> None:
    # A reader that ended of an outage would leave every message after it not
    # understood until something started it again.
    some_pause = 2.5
    waited = Kept[float]()

    Scenario() \
        .given(the_passes := passes_that_fail_with(THE_DATABASE_OUT_OF_REACH,
                                                   times=MORE_THAN_THE_TRIES)) \
        .when(attempting(lambda: keep_looking(the_passes, called=DONT_CARE_WHICH_LOOK,
                                              pause=some_pause, sleep=waited.take),
                         even=TheCaseIsOver)) \
        .then(all_of(
            an_error_was_raised(TheCaseIsOver),
            these_were_collected(waited, [some_pause] * MORE_THAN_THE_TRIES)
        ))


@pytest.mark.unit
def test_the_intent_reader_ends_of_a_database_that_keeps_refusing_it() -> None:
    # Asked again it refuses again, and a reader that went on would understand
    # nothing and look alive.
    dont_care_pause = 2.5

    Scenario() \
        .given(the_passes := passes_that_fail_with(A_REFUSAL, times=MORE_THAN_THE_TRIES)) \
        .when(attempting(lambda: keep_looking(the_passes, called=DONT_CARE_WHICH_LOOK,
                                              pause=dont_care_pause, sleep=dont_care_sleep),
                         even=TheCaseIsOver)) \
        .then(an_error_was_raised(StoreError))


@pytest.mark.unit
def test_a_database_out_of_reach_as_the_intent_reader_starts_is_waited_for() -> None:
    # Ended instead, the process would be started again only so many times, and an
    # outage would leave it down once the database was back.
    some_pause = 2.5
    a_pool = nullcontext(sentinel.pool)
    waited = Kept[float]()

    Scenario() \
        .given(opens := Mock(side_effect=[THE_DATABASE_OUT_OF_REACH, a_pool])) \
        .when(lambda: the_pool_once_it_opens(opens, pause=some_pause, sleep=waited.take)) \
        .then(all_of(
            the_answer_was(a_pool),
            these_were_collected(waited, [some_pause])
        ))


@pytest.mark.unit
def test_a_database_with_no_schema_ends_the_intent_reader_as_it_starts() -> None:
    # It holds none a minute later, and a reader that waited would look like one
    # sitting out an outage.
    dont_care_pause = 2.5
    dont_care_pool = nullcontext(sentinel.pool)
    waited = Kept[float]()

    Scenario() \
        .given(opens := Mock(side_effect=[SchemaNotApplied(), dont_care_pool])) \
        .when(attempting(lambda: the_pool_once_it_opens(opens, pause=dont_care_pause,
                                                        sleep=waited.take))) \
        .then(all_of(
            an_error_was_raised(SchemaNotApplied),
            nothing_was_collected(waited)
        ))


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

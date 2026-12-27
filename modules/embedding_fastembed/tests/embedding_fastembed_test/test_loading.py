"""The one model a process keeps loaded: loaded once, by its name, by whoever asks
first."""

from __future__ import annotations

import threading
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any
from unittest.mock import Mock, call

import pytest
from argus_testkit import (
    Assertion,
    Scenario,
    all_of,
    attempting,
    calling,
    the_answer_was,
)
from embedding_fastembed.loading import LoadedOnce

SOME_MODEL = "some/model"
ANOTHER_MODEL = "another/model"
WHAT_IT_LOADS_AS = "the weights"
DONT_CARE_FAILURE = "the disk is full"

# How long one question waits for the other to be asked beside it: a
# guard against a hang, never waited out by a case that passes.
LONG_PAST_ANY_ARRIVAL_SECONDS = 30.0
# How long a load takes where a second question has to arrive while it runs.
LONG_ENOUGH_FOR_A_SECOND_TO_ASK_SECONDS = 0.05


@pytest.mark.unit
def test_a_model_asked_for_twice_is_loaded_once() -> None:
    load = _a_load()

    Scenario() \
        .given(model := LoadedOnce(load), calling(lambda: model(SOME_MODEL))) \
        .when(lambda: model(SOME_MODEL)) \
        .then(all_of(the_answer_was(WHAT_IT_LOADS_AS), _it_loaded(load, SOME_MODEL)))


@pytest.mark.unit
def test_two_first_questions_asked_at_once_load_the_model_once() -> None:
    # A server answers on a pool of threads. Loading is seconds of work and
    # hundreds of megabytes, and the second copy is thrown away.
    both_asked = threading.Barrier(2)
    load = _a_load(taking_seconds=LONG_ENOUGH_FOR_A_SECOND_TO_ASK_SECONDS)
    model = LoadedOnce(load)

    def ask() -> object:
        both_asked.wait(LONG_PAST_ANY_ARRIVAL_SECONDS)

        return model(SOME_MODEL)

    Scenario() \
        .given(load) \
        .when(lambda: _asked_side_by_side(ask)) \
        .then(all_of(the_answer_was([WHAT_IT_LOADS_AS] * 2), _it_loaded(load, SOME_MODEL)))


@pytest.mark.unit
def test_another_model_is_loaded_rather_than_the_first_handed_back() -> None:
    load = _a_load()

    Scenario() \
        .given(model := LoadedOnce(load), calling(lambda: model(SOME_MODEL))) \
        .when(lambda: model(ANOTHER_MODEL)) \
        .then(_it_loaded(load, SOME_MODEL, ANOTHER_MODEL))


@pytest.mark.unit
def test_a_model_that_failed_to_load_is_loaded_by_the_next_question() -> None:
    load = _a_load()
    load.side_effect = [RuntimeError(DONT_CARE_FAILURE), WHAT_IT_LOADS_AS]

    Scenario() \
        .given(model := LoadedOnce(load), calling(attempting(lambda: model(SOME_MODEL)))) \
        .when(lambda: model(SOME_MODEL)) \
        .then(the_answer_was(WHAT_IT_LOADS_AS))


def _a_load(taking_seconds: float = 0.0) -> Mock:
    """How a model is loaded, and how long it takes."""
    def load(dont_care_name: str) -> str:
        time.sleep(taking_seconds)

        return WHAT_IT_LOADS_AS

    return Mock(side_effect=load)


def _asked_side_by_side(ask: Any) -> list[object]:
    with ThreadPoolExecutor(max_workers=2) as threads:
        return [asked.result() for asked in [threads.submit(ask), threads.submit(ask)]]


def _it_loaded(load: Mock, *names: str) -> Assertion[Any]:
    def assertion(_: Any) -> bool:
        if load.call_args_list != [call(name) for name in names]:
            raise AssertionError(
                f"Expected the models loaded to be {list(names)}, and they were "
                f"{[each.args[0] for each in load.call_args_list]}."
            )

        return True

    return assertion

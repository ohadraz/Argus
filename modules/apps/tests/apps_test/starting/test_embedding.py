"""What a process that embeds in a loop waits out as it loads its model, and what it
ends of.

How a model is loaded is the embedder's, and which one answers is chosen in
`apps.adapters.embedding`.
"""

from __future__ import annotations

from unittest.mock import Mock, call

import pytest
from apps.adapters.embedding import ModelNotFetched
from apps.starting.embedding import the_model_once_it_loads
from argus_testkit import (
    Assertion,
    Kept,
    Scenario,
    all_of,
    an_error_was_raised,
    attempting,
    nothing_was_collected,
    these_were_collected,
)

LOADED = None


@pytest.mark.unit
def test_a_model_that_could_not_be_downloaded_as_a_process_starts_is_waited_for() -> None:
    # Ended instead, the process would be started again only so many times, and an
    # outage would leave it down once the model could be fetched.
    some_model = "some/embedding-model"
    some_pause = 2.5
    waited = Kept[float]()

    Scenario() \
        .given(load := Mock(side_effect=[ModelNotFetched("no route to host"), LOADED])) \
        .when(lambda: the_model_once_it_loads(some_model, pause=some_pause, load=load,
                                              sleep=waited.take)) \
        .then(all_of(
            these_were_collected(waited, [some_pause]),
            _each_ask_was_for(some_model, load, times=2)
        ))


@pytest.mark.unit
def test_a_model_nobody_knows_ends_a_process_as_it_starts() -> None:
    # A name mistyped in the settings, which no wait mends.
    some_unknown_model = "no/such-model"
    dont_care_pause = 2.5
    waited = Kept[float]()

    Scenario() \
        .given(load := Mock(side_effect=[ValueError(f"no embedding model is named "
                                                    f"[{some_unknown_model}]"), LOADED])) \
        .when(attempting(lambda: the_model_once_it_loads(some_unknown_model,
                                                         pause=dont_care_pause, load=load,
                                                         sleep=waited.take))) \
        .then(all_of(
            an_error_was_raised(ValueError),
            nothing_was_collected(waited)
        ))


def _each_ask_was_for(model: str, load: Mock, *, times: int) -> Assertion[None]:
    """That `load` was asked for `model` `times` times, and for no other."""
    def assertion(_: None) -> bool:
        if load.call_args_list != [call(model)] * times:
            raise AssertionError(
                f"Expected [{model}] to be asked for {times} times, got {load.call_args_list}."
            )

        return True

    return assertion

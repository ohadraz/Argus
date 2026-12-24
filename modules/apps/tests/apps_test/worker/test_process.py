"""What the worker's process waits out, and what it ends of.

How a run is taken, walked and settled is `orchestrator.worker`'s, and tested
there; how often a pass is made is `background_loop`'s.
"""

from __future__ import annotations

import pytest
from apps.worker.process import keep_taking_runs
from argus_testkit import (
    Kept,
    Scenario,
    all_of,
    an_error_was_raised,
    attempting,
    dont_care_sleep,
    these_were_collected,
)
from postgres import StoreError

from apps_test.framework.passes import (
    A_REFUSAL,
    MORE_THAN_THE_TRIES,
    THE_DATABASE_OUT_OF_REACH,
    TheCaseIsOver,
    passes_that_fail_with,
)


@pytest.mark.unit
def test_the_worker_waits_out_a_database_out_of_reach() -> None:
    # A worker that ended of an outage would leave every incident after it in the
    # queue until something started it again.
    some_pause = 2.5
    waited = Kept[float]()

    Scenario() \
        .given(the_passes := passes_that_fail_with(THE_DATABASE_OUT_OF_REACH,
                                                   times=MORE_THAN_THE_TRIES)) \
        .when(attempting(lambda: keep_taking_runs(the_passes, pause=some_pause,
                                                  sleep=waited.take),
                         even=TheCaseIsOver)) \
        .then(all_of(
            an_error_was_raised(TheCaseIsOver),
            these_were_collected(waited, [some_pause] * MORE_THAN_THE_TRIES)
        ))


@pytest.mark.unit
def test_the_worker_ends_of_a_database_that_keeps_refusing_it() -> None:
    # Asked again it refuses again, and a worker that went on would take nothing
    # and look alive.
    dont_care_pause = 2.5

    Scenario() \
        .given(the_passes := passes_that_fail_with(A_REFUSAL, times=MORE_THAN_THE_TRIES)) \
        .when(attempting(lambda: keep_taking_runs(the_passes, pause=dont_care_pause,
                                                  sleep=dont_care_sleep),
                         even=TheCaseIsOver)) \
        .then(an_error_was_raised(StoreError))

"""What the deliverer's process waits out once it is started, and what it ends of.

What a pass delivers is `incident_memory.delivering`'s, and tested there; how
often one is made is `background_loop`'s; what a process waits for as it starts is
`apps.starting`'s.
"""

from __future__ import annotations

import pytest
from apps.deliverer import keep_delivering
from argus_testkit import (
    Kept,
    Scenario,
    all_of,
    an_error_was_raised,
    attempting,
    dont_care_sleep,
    these_were_collected,
)
from core.vector_store import (
    VectorStoreUnavailable,
    VectorStoreUnreachable,
    VectorStoreUnreadable,
)

from apps_test.framework.passes import (
    A_REFUSAL,
    MORE_THAN_THE_TRIES,
    THE_DATABASE_OUT_OF_REACH,
    TheCaseIsOver,
    passes_that_fail_with,
)


@pytest.mark.unit
@pytest.mark.parametrize("transient", [
    pytest.param(THE_DATABASE_OUT_OF_REACH, id="the-database"),
    pytest.param(VectorStoreUnavailable("service unavailable"), id="a-store-failing-for-itself"),
    pytest.param(VectorStoreUnreachable("connection refused"), id="a-store-not-reached")
])
def test_the_deliverer_waits_out_what_it_cannot_reach_for_now(transient: Exception) -> None:
    # What it did not deliver is still waiting, and a deliverer that ended of an
    # outage would leave every incident after it unremembered until something
    # started it again.
    some_pause = 2.5
    waited = Kept[float]()

    Scenario() \
        .given(the_passes := passes_that_fail_with(transient, times=MORE_THAN_THE_TRIES)) \
        .when(attempting(lambda: keep_delivering(the_passes, pause=some_pause,
                                                 sleep=waited.take),
                         even=TheCaseIsOver)) \
        .then(all_of(
            an_error_was_raised(TheCaseIsOver),
            these_were_collected(waited, [some_pause] * MORE_THAN_THE_TRIES)
        ))


@pytest.mark.unit
@pytest.mark.parametrize("lasting", [
    pytest.param(A_REFUSAL, id="the-database-refuses"),
    pytest.param(VectorStoreUnreadable("not an answer of the store's"), id="a-store-not-understood")
])
def test_the_deliverer_ends_of_what_no_wait_mends(lasting: Exception) -> None:
    # The same on every pass, and a deliverer that went on would remember nothing
    # and look alive.
    dont_care_pause = 2.5

    Scenario() \
        .given(the_passes := passes_that_fail_with(lasting, times=MORE_THAN_THE_TRIES)) \
        .when(attempting(lambda: keep_delivering(the_passes, pause=dont_care_pause,
                                                 sleep=dont_care_sleep),
                         even=TheCaseIsOver)) \
        .then(an_error_was_raised(type(lasting)))

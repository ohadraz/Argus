"""What the relay's process waits out once it is started, and what it ends of.

What is said, where and how loudly is `communication`'s, and tested there; how
often a pass is made is `background_loop`'s; what a process waits for as it starts
is `apps.starting`'s.
"""

from __future__ import annotations

import pytest
from apps.relay import keep_relaying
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
def test_the_relay_waits_out_a_database_out_of_reach() -> None:
    # A relay that ended of an outage would leave every incident after it unheard
    # of until something started it again.
    some_pause = 2.5
    waited = Kept[float]()

    Scenario() \
        .given(the_passes := passes_that_fail_with(THE_DATABASE_OUT_OF_REACH,
                                                   times=MORE_THAN_THE_TRIES)) \
        .when(attempting(lambda: keep_relaying(the_passes, pause=some_pause,
                                               sleep=waited.take),
                         even=TheCaseIsOver)) \
        .then(all_of(
            an_error_was_raised(TheCaseIsOver),
            these_were_collected(waited, [some_pause] * MORE_THAN_THE_TRIES)
        ))


@pytest.mark.unit
def test_the_relay_ends_of_a_database_that_keeps_refusing_it() -> None:
    # Asked again it refuses again, and a relay that went on would say nothing and
    # look alive.
    dont_care_pause = 2.5

    Scenario() \
        .given(the_passes := passes_that_fail_with(A_REFUSAL, times=MORE_THAN_THE_TRIES)) \
        .when(attempting(lambda: keep_relaying(the_passes, pause=dont_care_pause,
                                               sleep=dont_care_sleep),
                         even=TheCaseIsOver)) \
        .then(an_error_was_raised(StoreError))

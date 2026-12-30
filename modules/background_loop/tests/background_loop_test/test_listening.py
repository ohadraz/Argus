"""Waiting on the main thread, where a signal is still answered.

Only there is a signal answered, and between two steps of the thread's own. A wait
with no end is one step, so on Windows nothing is answered until what it waits for
comes, which may be never.
"""

from __future__ import annotations

import threading
from queue import SimpleQueue

import pytest
from argus_testkit import Scenario, calling, the_answer_was
from background_loop.listening import the_first_put_on

from background_loop_test.framework.signals import (
    answered_as_it_is_heard,
    it_is_answered_while_the_main_thread_waits,
)


@pytest.mark.unit
def test_a_signal_is_answered_while_nothing_is_put() -> None:
    # What is waited for comes only once the signal was answered, or once it is clear
    # that it never will be: a wait that heard nothing answers `False`.
    whether_it_was: SimpleQueue[bool] = SimpleQueue()

    with answered_as_it_is_heard() as answered:
        signalling = threading.Thread(
            target=lambda: whether_it_was.put(
                it_is_answered_while_the_main_thread_waits(answered)
            ),
            daemon=True
        )

        Scenario() \
            .given(calling(signalling.start)) \
            .when(lambda: the_first_put_on(whether_it_was)) \
            .then(the_answer_was(expected=True))

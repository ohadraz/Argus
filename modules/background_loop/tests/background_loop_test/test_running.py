"""Several loops in one process.

Each runs on a thread of its own, and the first to stop takes the process down
with it - a process doing half its work would leave the other half undone and
say nothing of it.
"""

from __future__ import annotations

import threading
from collections.abc import Iterator
from typing import NoReturn

import pytest
from argus_testkit import Scenario, an_error_was_raised, attempting
from background_loop import side_by_side


@pytest.fixture
def released() -> Iterator[threading.Event]:
    """What lets a loop that never stops of its own accord stop once the test
    is done, so no thread outlives the test that started it."""
    release = threading.Event()

    yield release

    release.set()


@pytest.mark.unit
def test_side_by_side_raises_what_the_first_to_stop_raised(released: threading.Event) -> None:
    # None of them returns, so one that stops has failed - and the process goes
    # down with it rather than understanding without answering, or the other
    # way about.
    def stops_at_once() -> NoReturn:
        raise ConnectionError("the database could not be reached")

    def goes_on_until_the_test_is_done() -> NoReturn:
        released.wait()

        raise _TheTestIsDone

    Scenario() \
        .when(attempting(lambda: side_by_side(goes_on_until_the_test_is_done, stops_at_once))) \
        .then(an_error_was_raised(ConnectionError))


class _TheTestIsDone(Exception):
    """What a loop raises once its test lets it go - read by nobody, since the
    test has its answer by then."""

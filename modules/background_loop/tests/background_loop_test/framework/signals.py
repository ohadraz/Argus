"""The signal these cases send their own process, and whether it was answered."""

from __future__ import annotations

import signal
import threading
import time
from collections.abc import Generator
from contextlib import contextmanager
from types import FrameType
from typing import Final

# A signal every platform has, and one no test runner answers itself. Each case
# answers it while it runs and puts back what answered it before.
SOME_SIGNAL: Final = signal.SIGTERM

# How long, in seconds, a signal is given to be answered, which it is within a
# tenth of one. Only there so that one never answered fails its case, not the suite.
_LONG_ENOUGH_TO_BE_HEARD: Final = 5.0

# How long, in seconds, the main thread is given to have begun its wait. Nothing says
# when it has, and a signal sent before is answered on the way in, whatever the wait
# is. Too short on a slow machine, and the case holds without having asked.
_LONG_ENOUGH_TO_BE_WAITING: Final = 0.05


@contextmanager
def answered_as_it_is_heard() -> Generator[threading.Event]:
    """Set once this process has answered the signal, which it does while the block
    runs."""
    answered = threading.Event()

    def answering(_signal_number: int, _frame: FrameType | None) -> None:
        answered.set()

    before = signal.signal(SOME_SIGNAL, answering)

    try:
        yield answered
    finally:
        signal.signal(SOME_SIGNAL, before)


def it_is_answered_while_the_main_thread_waits(answered: threading.Event) -> bool:
    """Sends the signal from this thread, the main one being in its wait by then, and
    says whether it was `answered`."""
    time.sleep(_LONG_ENOUGH_TO_BE_WAITING)
    signal.raise_signal(SOME_SIGNAL)

    return answered.wait(_LONG_ENOUGH_TO_BE_HEARD)

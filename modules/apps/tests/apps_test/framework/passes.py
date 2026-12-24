"""Passes that fail, for a root's own loop to meet, and what the database fails
them with.

A root says which failures its process waits out, and that is all a case here is
about: what the loop then does is `background_loop`'s.
"""

from __future__ import annotations

from collections.abc import Callable

from background_loop import TRIES
from postgres import StoreError, StoreUnavailable

# More in a row than end a process where they count.
MORE_THAN_THE_TRIES = TRIES + 1

# The database out of reach, as a process's pool says it, and one that answers and
# refuses what it was asked: a table that is not there, a permission not given.
THE_DATABASE_OUT_OF_REACH = StoreUnavailable("the database could not be reached", sqlstate=None)
A_REFUSAL = StoreError("the write was refused", sqlstate=None)


class TheCaseIsOver(BaseException):
    """What the pass after the last failing one raises. No `Exception`, so that no
    loop takes it for a failed pass."""


def passes_that_fail_with(failure: Exception, *, times: int) -> Callable[[], bool]:
    """Passes the first `times` of which fail with `failure`, and then one that
    ends the case."""
    left = iter([failure] * times)

    def pass_once() -> bool:
        raise next(left, TheCaseIsOver())

    return pass_once

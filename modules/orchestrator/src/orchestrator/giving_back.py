"""Giving back the run a worker walks, where its process is told to stop.

The run goes back in line with nothing of its walk undone, and the next claim goes on
from the step this one stopped in. Left alone it would wait for its lease to run out,
and count as the run of a worker that died.
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from typing import Final

from incident_record import Run, run_queue_on
from postgres import Connections, unit_of_work

logger = logging.getLogger(__name__)

# How long, in seconds, a stopping process waits for its run to be given back. A write
# takes milliseconds; this bounds a database out of reach, well inside the ten seconds
# a container and `noxfile.py` give a process before they kill it, since what telemetry
# still holds is written out after this.
LONG_ENOUGH_TO_GIVE_BACK: Final = 5.0


class Claims:
    """The claims one worker makes: one at a time, until no more may be made.

    Shared by the thread that takes runs and the one that hears the process is to stop,
    so that no run is claimed after the last one was asked for."""

    def __init__(self) -> None:
        self._one_at_a_time = threading.Lock()
        self._no_more = False
        self._last: Run | None = None

    def make(self, claim: Callable[[], Run | None]) -> Run | None:
        """What `claim` answers, or `None` without asking it once no more may be made."""
        with self._one_at_a_time:
            if self._no_more:
                return None

            claimed = claim()

            if claimed is not None:
                self._last = claimed

            return claimed

    def make_no_more(self) -> Run | None:
        """Has every later claim answer `None`, and answers the last run claimed, which
        may have settled since. Waits for a claim being made."""
        with self._one_at_a_time:
            self._no_more = True

            return self._last


def give_back(claims: Claims,
              connections: Connections,
              *,
              within: float = LONG_ENOUGH_TO_GIVE_BACK) -> None:
    """Makes no more claims, and gives back the run of the last one where it is still
    being worked and no change is being made for it (`RunQueue.hand_back`).

    Never raises, and returns within `within` seconds whatever the database does: a run
    not given back is taken back once its lease ends, as from a worker that died. On a
    thread of its own for that bound, since neither a claim being made nor a connection
    can be waited for with one.
    """
    giving = threading.Thread(target=_give_back, args=(claims, connections),
                              name="give-back", daemon=True)
    giving.start()
    giving.join(within)

    if giving.is_alive():
        logger.warning("run not given back in time, leaving it to its lease")


def _give_back(claims: Claims, connections: Connections) -> None:
    held = claims.make_no_more()

    if held is None:
        return

    # Outside the run's context, so the run is named here rather than stamped.
    named = {"run_id": held.id, "epoch": held.epoch}

    try:
        with unit_of_work(connections) as giving:
            given_back = run_queue_on(giving).hand_back(held)
    except Exception:
        logger.warning("run could not be given back, leaving it to its lease",
                       exc_info=True, extra=named)

        return

    if given_back:
        logger.info("run given back", extra=named)
    else:
        logger.info("run not given back: settled, another claim's, or held for a change",
                    extra=named)

"""Waiting, a bounded while, for people to have been told about an incident.

A write-up says when people were first told, and it can say only what the relay
has recorded by the time the evidence is read. The relay is a process of its
own, looking at the log every few seconds, so an incident over within seconds
would be read before it was ever told about - and written up as one nobody
heard of, though the channel heard a second later. The write-up waits for the
relay first, and never longer than its bound: past it, the document is
written from what the record holds - no post, where none was accepted, so an
incident nobody was paged for reads as one nobody was told about, which by
then is true.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from typing import Final

from core import Sleep, Stopwatch

logger = logging.getLogger(__name__)

# How often the reader's place is asked again while it is behind. Well under
# the relay's own pace, so a wait ends within a moment of the line landing,
# and a single cheap read each time.
ASKED_EVERY_SECONDS: Final = 0.25


def waiting_to_have_told(passed: Callable[[str], bool],
                         within_seconds: float,
                         *,
                         now: Stopwatch = time.monotonic,
                         sleep: Sleep = time.sleep) -> Callable[[str], None]:
    """A wait, per incident, until `passed` says the reader has dealt with it.

    `passed` is a reader's place asked about one incident
    (`incident_record.has_passed`, bound to the relay). Asked at once, and
    again every `ASKED_EVERY_SECONDS` while it is behind, until it has passed
    or `within_seconds` is spent, which is logged; never slept past the bound.

    A bound of nothing asks nothing: it is how a deployment with no relay says
    so, and a reader that does not exist would otherwise be waited out in full.
    """
    def wait(incident_id: str) -> None:
        if within_seconds <= 0:
            return

        deadline = now() + within_seconds

        while not passed(incident_id):
            left = deadline - now()

            if left <= 0:
                logger.warning("the channel had not been told in time, writing up without it",
                               extra={"waited_seconds": within_seconds})
                return

            sleep(min(ASKED_EVERY_SECONDS, left))

    return wait

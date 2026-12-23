"""Which of an incident's changes a write closes on their subjects."""

from __future__ import annotations

from enum import Enum


class NoLongerOpen(Enum):
    """Which of an incident's changes stop being open on their subjects, and
    when each is written.

    `KINDS_WITH_NO_WAY_BACK` - a restart, a discard - at every settle of the
    incident's run: nothing of them stands, and a settled run finishes none it
    left in flight. `ROWS_OF_A_WITHDRAWN_INCIDENT` at that settle too, where the
    incident is withdrawn - asked of its status in the write itself: a
    withdrawn incident is neither resolved nor withdrawn again, so what its
    unwind left standing would otherwise be open for ever. `EVERY_ROW` where a
    person resolves the incident, and takes what it left standing into their
    hands.
    """

    KINDS_WITH_NO_WAY_BACK = "kinds-with-no-way-back"
    ROWS_OF_A_WITHDRAWN_INCIDENT = "rows-of-a-withdrawn-incident"
    EVERY_ROW = "every-row"

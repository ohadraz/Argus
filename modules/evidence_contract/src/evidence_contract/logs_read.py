"""One read of a service's log, as the read tier hands it to its callers: every
entry with its time, and apart from them what the tier says of the read."""

from __future__ import annotations

from typing import override

from core import Moment, SaidOutside, to_iso
from pydantic import BaseModel, ConfigDict

from evidence_contract.window import Window


class DatedEntry(BaseModel):
    """One thing a service logged, and when: every line it took to say it,
    without the time where the time was read out of the line.

    Said with its time first (`str`), the one way it is written wherever it is
    shown, matched against a text or counted in characters.

    A type apart from the port's `LogEntry`, whose time may be missing: nothing
    past the read tier is handed an entry nothing dates.
    """

    # Frozen, so it can be hashed: a write-up counts entries by themselves.
    model_config = ConfigDict(frozen=True)

    at: Moment
    text: SaidOutside

    @override
    def __str__(self) -> str:
        return f"{to_iso(self.at)} {self.text}"


class LogsRead(BaseModel):
    """What a service logged over one window, and what the read tier says of the
    read.

    `window` is the one that was served, which the ceiling can make narrower than
    the one asked for. `remarks` are the read tier's own sentences, never the
    service's. Entries are in the order they were logged, which is the only order
    between two of the same second.
    """

    window: Window
    entries: list[DatedEntry]
    remarks: list[str]

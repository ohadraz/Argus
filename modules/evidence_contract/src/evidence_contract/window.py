"""One window of time that evidence is read over, as one value."""

from __future__ import annotations

from datetime import datetime
from typing import Self

from core import Moment, to_iso
from pydantic import BaseModel, ConfigDict, model_validator


class Window(BaseModel):
    """A stretch of time to read evidence over, both ends included and in order.

    Raises `ValueError` for one that ends before it starts. One of a single moment
    is allowed, since a window cut at the clock can come to that. To the second, as
    `Moment` is.

    How wide one may be is the read tier's rule (`EvidenceWindows`), and is not here.
    """

    # Frozen, so its two ends stay in the order they were checked in.
    model_config = ConfigDict(frozen=True)

    start: Moment
    end: Moment

    @model_validator(mode="after")
    def _in_order(self) -> Self:
        if self.end < self.start:
            raise ValueError(
                f"a window from {to_iso(self.start)} to {to_iso(self.end)} ends before it starts"
            )

        return self

    def __contains__(self, moment: datetime) -> bool:
        """Whether `moment` is inside, either end counted."""
        return self.start <= moment <= self.end

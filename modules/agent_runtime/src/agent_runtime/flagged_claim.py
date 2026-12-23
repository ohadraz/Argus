from __future__ import annotations

from pydantic import BaseModel


class FlaggedClaim(BaseModel):
    """One claim a judge found its record does not support: its quote and
    reason as the judge wrote them, the record's rows it cites, and the
    fields of the judged text that hold it.

    Rows are checked, and fields filled, only by a caller that checks them:
    the judge's call comes back with fields empty, and a caller that holds a
    flag to its quote alone keeps the rows as the judge wrote them.
    """

    quote: str
    rows: tuple[str, ...]
    why: str
    fields: tuple[str, ...] = ()

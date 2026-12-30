"""How far the log entries read reach into a stretch the metrics did not cover.

Its own module because two readers need it and one of them is read by the
other: the log groups say each message once and name which reach into the
stretch, and the figures name how far they reach - and the log groups already
read the figures to tell a quantity from a name.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime

from core import the_minute
from evidence_contract import DatedEntry


def the_minute_inside(logged_at: datetime,
                      since: datetime,
                      until: datetime | None = None) -> datetime | None:
    """The minute an entry was logged in, where that minute is inside a stretch
    that began at `since` and ended at `until` - or has not ended, where `until`
    is `None` - or `None` for one outside it.

    An entry is taken as the whole of its minute, since a service may stamp
    minutes alone, so one from the minute `since` falls in is inside. Exact for
    the stretch it is asked about, whose start is the first minute the metrics
    did not cover. Its end is the instant they resumed, and an entry is inside
    where it was logged before it: the minute they resumed in holds entries from
    either side.
    """
    if until is not None and logged_at >= until:
        return None

    minute = the_minute(logged_at)

    return minute if minute >= the_minute(since) else None


def the_last_minute_logged_inside(entries: Sequence[DatedEntry],
                                  since: datetime,
                                  until: datetime | None = None) -> datetime | None:
    """The latest minute an entry was logged in, of those logged inside a
    stretch from `since` to `until` - or `None` where none was.

    The latest rather than the last entry's, since the entries of several reads
    are not in the order they were logged. Decided by `the_minute_inside`, as
    which groups reach in is, so a stretch some group reaches into always has a
    last minute to say.
    """
    inside = [minute for entry in entries
              if (minute := the_minute_inside(entry.at, since, until)) is not None]

    return max(inside, default=None)

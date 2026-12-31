"""Wherever a service's log is read from, as the read tier asks for it.

Named for the role, and answered by one adapter named for whose wire it reads.
What is asked is what one service logged over one window, and what crosses is the
entries themselves, as the service wrote them but for the time each opened with - so
a source holding many services' logs, or years of one, is asked for the part an
incident is about. What a reader narrows them to is the read tier's.
"""

from __future__ import annotations

from datetime import datetime
from typing import Protocol

from evidence_contract import LogEntry


class LogSourceUnavailable(Exception):
    """The log source did not give what the service logged, whatever the reason.

    A refusal is among its causes - an error status of any kind, or a service whose
    log this source does not hold - beside a source nothing reaches, an answer that
    is not a log, and one the source says is only part of the window. So it never
    says that asking again would fare better, and no loop may wait it out.

    One failure whatever the source's wire, so nothing above the port knows a
    vendor's client by its errors - and so no failure can be mistaken for a
    service that logged nothing.
    """


class LogSource(Protocol):
    """A service's log, for the one question the read tier asks of it.

    A `Protocol` rather than a `Callable` alias, so a test stands it in with
    `create_autospec`.
    """

    def __call__(self, service: str, started_at: datetime, ended_at: datetime,
                 /) -> list[LogEntry]:
        """What `service` logged from `started_at` to `ended_at`, both included,
        in the order it was logged.

        An adapter that reads an entry's time out of its text hands the text on
        without it, so the time is said once, in `at`.

        The text is handed over whatever characters are in it, one that could not be
        sent on or stored among them: replacing those is the read tier's, so that no
        adapter has to, and an entry is no failure for holding one.

        An entry with no time is handed over whatever the window is, since nobody
        can say it is outside it. Nothing at all means the service logged nothing in
        the window, and is never how a failure arrives.

        Raises `LogSourceUnavailable` on any failure to get them, and where the
        source says that what it gave is only part of the window: a part handed on
        would be read as the whole. The error then says so, and that a narrower
        window may come back whole.
        """
        ...

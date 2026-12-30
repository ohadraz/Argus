"""The service's log, as the demo Target Service serves it: one route, a JSON list
of every line it holds - and the only module that knows the route, the address or
how a line says when it was written.

The route takes no window, so the log is read whole and cut here.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date, datetime
from typing import Any, Final

import httpx2
from core import (
    UNREADABLE,
    AdapterSettings,
    AddressStr,
    parse_iso,
    said_in_its_words,
    said_with_its_type,
    without_a_password,
)
from evidence_contract import LogEntry
from http_applying import REQUEST_FAILED, open_client, raise_for_status, the_status_said
from pydantic import Field

from log_source.port import LogSourceUnavailable

# The route the service serves its log lines at, as the service spells it.
LOGS_PATH: Final = "/logs"

# How long one read of the service's logs may take, as every other read the read
# tier makes of somebody else's API is bounded.
LOGS_REQUEST_TIMEOUT_SECONDS: Final = 10.0

# The variable a deployment declares its services in, named in a refusal because it
# is what whoever reads one has to correct.
THE_SERVICES_DECLARED_IN: Final = "TARGET_REPOSITORIES"


class TargetServiceLogSettings(AdapterSettings):
    """Where the service Argus is watching answers from.

    One field: an address is decided once, where the process starts, and what
    is read from it - over which window - is the read tier's to say per call. The
    log served there is one service's, and nothing on the wire says whose.
    """

    target_service_url: AddressStr = Field(default=..., min_length=1)

    def why_it_tells_no_services_apart(self, services: Sequence[str]) -> str:
        """Why this source reads several services as one, as whoever is refused a
        start by it is told. Said whatever the address and whichever `services`
        there are: no route here names a service."""
        return "the log at TARGET_SERVICE_URL is one service's"


class TargetServiceLogs:
    """The log source, aimed at the service this deployment watches.

    `written_by` is the service whose log is at that address, or `None` where the
    deployment has not said, and then it is read as the log of whichever service is
    asked about. Asked about any other, the source refuses: the lines would come
    back in the shape of a right answer and be another service's. The address is
    bound once, where the server is built; `transport` is where a test puts the service.

    Every failure is said as the port's `LogSourceUnavailable`, from the client's
    own error: an address nobody answers at, an error status, and a body that
    is not JSON or not a list of lines - which, handed on, everything past the
    port would take for what the service logged. This service serves its whole log,
    so nothing it answers is a part of a window.
    """

    def __init__(self,
                 settings: TargetServiceLogSettings,
                 transport: httpx2.BaseTransport | None = None,
                 *,
                 written_by: str | None) -> None:
        self._url = f"{settings.target_service_url}{LOGS_PATH}"
        # Which logs these are, as a failure says them.
        self._the_logs = ("the logs at ["
                          + without_a_password(settings.target_service_url,
                                               configured_in="TARGET_SERVICE_URL")
                          + f"{LOGS_PATH}]")
        self._written_by = written_by
        self._client = open_client(timeout=LOGS_REQUEST_TIMEOUT_SECONDS, transport=transport)

    def close(self) -> None:
        """Closes the client the service is asked through."""
        self._client.close()

    def __call__(self,
                 service: str,
                 started_at: datetime,
                 ended_at: datetime,
                 /) -> list[LogEntry]:
        """The entries `service` wrote between the two moments, and those with no time."""
        if self._written_by is not None and service != self._written_by:
            raise LogSourceUnavailable(
                f"{self._the_logs} are [{self._written_by}]'s, and [{service}] is not in "
                f"{THE_SERVICES_DECLARED_IN}"
            )

        try:
            response = self._client.get(self._url)
            raise_for_status(response)
        except REQUEST_FAILED as failure:
            said = the_status_said(failure, "the Target Service") or said_in_its_words(failure)

            raise LogSourceUnavailable(f"{self._the_logs} could not be read: {said}") from failure

        try:
            body = response.json()
        except UNREADABLE as failure:
            raise LogSourceUnavailable(
                f"{self._the_logs} are not a list of lines: {said_with_its_type(failure)}"
            ) from failure

        return [entry for entry in _the_entries_in(_the_lines_in(body, self._the_logs))
                if entry.at is None or started_at <= entry.at <= ended_at]


def _the_lines_in(body: Any, the_logs: str) -> list[str]:
    """`body` as the lines it is, or the refusal that it is not lines, which begins with
    which logs `the_logs` are."""
    if not isinstance(body, list) or not all(isinstance(line, str) for line in body):
        raise LogSourceUnavailable(f"{the_logs} are not a list of lines: {body!r:.200}")

    lines: list[str] = body

    return lines


def _the_entries_in(lines: Sequence[str]) -> list[LogEntry]:
    """The log as the entries it was written in.

    A service stamps what it logs once, at the start, and an error's traceback
    runs on for as many lines as it needs. So a line with no timestamp belongs
    to the entry above it, whose time is the stamp's and whose text is what
    follows the stamp. Ahead of the first timestamp there is no such entry -
    a log whose oldest lines were rotated away can begin halfway through one -
    and each line is an entry with no time.
    """
    entries: list[tuple[datetime | None, list[str]]] = []

    for line in lines:
        at, said = _when_and_what(line)

        if at is None and entries and entries[-1][0] is not None:
            entries[-1][1].append(line)
        else:
            entries.append((at, [said]))

    return [LogEntry(at, "\n".join(held)) for at, held in entries]


def _when_and_what(line: str) -> tuple[datetime | None, str]:
    """A line's leading ISO-8601 timestamp and what follows it - or `None` and
    the whole line, where it opens with none.

    A date alone is no timestamp: read as one, it puts every line of a log that
    parts its date from its time with a space at midnight.
    """
    head, _, rest = line.partition(" ")

    if _is_a_date_alone(head):
        return None, line

    try:
        return parse_iso(head), rest
    except ValueError:
        return None, line


def _is_a_date_alone(text: str) -> bool:
    """Whether `text` is an ISO-8601 date with no time of day in it."""
    try:
        date.fromisoformat(text)
    except ValueError:
        return False

    return True

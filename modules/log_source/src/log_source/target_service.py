"""The service's log, as the demo Target Service serves it: one route, a JSON list
of every line it holds - and the only module that knows the route, the address or
how a line says when it was written.

The route takes no window, so the log is read whole and cut here.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from datetime import datetime
from typing import Any, Final

import httpx2
from core import AdapterSettings, parse_iso, said_in_its_words, said_with_its_type
from evidence_contract import LogEntry

from log_source.port import LogSource, LogSourceUnavailable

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

    target_service_url: str = "http://localhost:8080"

    @property
    def why_it_tells_no_services_apart(self) -> str:
        """Why this source reads several services as one, as whoever is refused a
        start by it is told. Said whatever the address: no route here names a
        service."""
        return "the log at TARGET_SERVICE_URL is one service's"


HttpGet = Callable[..., httpx2.Response]


def target_service_logs(settings: TargetServiceLogSettings,
                        get: HttpGet = httpx2.get,
                        *,
                        written_by: str | None) -> LogSource:
    """The log source, aimed at the service this deployment watches.

    `written_by` is the service whose log is at that address, or `None` where the
    deployment has not said, and then it is read as the log of whichever service is
    asked about. Asked about any other, the source refuses: the lines would come
    back in the shape of a right answer and be another service's. The address is
    bound once, where the server is built; `get` is where a test puts the service.

    Every failure is said as the port's `LogSourceUnavailable`, from the client's
    own error: an address nobody answers at, an error status, and a body that
    is not JSON or not a list of lines - which, handed on, everything past the
    port would take for what the service logged. This service serves its whole log,
    so nothing it answers is a part of a window.
    """
    def fetch(service: str, started_at: datetime, ended_at: datetime, /) -> list[LogEntry]:
        url = f"{settings.target_service_url}{LOGS_PATH}"

        if written_by is not None and service != written_by:
            raise LogSourceUnavailable(
                f"the logs at [{url}] are [{written_by}]'s, and [{service}] is not in "
                f"{THE_SERVICES_DECLARED_IN}"
            )

        try:
            response = get(url, timeout=LOGS_REQUEST_TIMEOUT_SECONDS)
            response.raise_for_status()
        # `ValueError` too: a host no name can be spelled as fails to encode only
        # as it is dialled.
        except (httpx2.HTTPError, httpx2.InvalidURL, ValueError) as failure:
            raise LogSourceUnavailable(
                f"the logs at [{url}] could not be read: {_said_of(failure)}"
            ) from failure

        try:
            body = response.json()
        except ValueError as failure:
            raise LogSourceUnavailable(
                f"the logs at [{url}] are not a list of lines: {said_with_its_type(failure)}"
            ) from failure

        return [entry for entry in _the_entries_in(_the_lines_in(body, url))
                if entry.at is None or started_at <= entry.at <= ended_at]

    return fetch


def _said_of(error: BaseException) -> str:
    """A request that failed, as the Target Service answered it - the status and the words for
    it - or in the failure's own words where there was no answer.

    The HTTP library's sentence for a status names the address again and sends a
    reader to a page about status codes.
    """
    if isinstance(error, httpx2.HTTPStatusError):
        answered = error.response

        return (f"the Target Service answered {answered.status_code} "
                f"{answered.reason_phrase}").rstrip()

    return said_in_its_words(error)


def _the_lines_in(body: Any, url: str) -> list[str]:
    """`body` as the lines it is, or the refusal that it is not lines."""
    if not isinstance(body, list) or not all(isinstance(line, str) for line in body):
        raise LogSourceUnavailable(f"the logs at [{url}] are not a list of lines: {body!r:.200}")

    lines: list[str] = body

    return lines


def _the_entries_in(lines: Sequence[str]) -> list[LogEntry]:
    """The log as the entries it was written in.

    A service stamps what it logs once, at the start, and an error's traceback
    runs on for as many lines as it needs. So a line with no timestamp belongs
    to the entry above it. Ahead of the first timestamp there is no such entry -
    a log whose oldest lines were rotated away can begin halfway through one -
    and each line is an entry with no time.
    """
    entries: list[tuple[datetime | None, list[str]]] = []

    for line in lines:
        at = _when_it_was_written(line)

        if at is None and entries and entries[-1][0] is not None:
            entries[-1][1].append(line)
        else:
            entries.append((at, [line]))

    return [LogEntry(at, "\n".join(held)) for at, held in entries]


def _when_it_was_written(line: str) -> datetime | None:
    """A line's leading ISO-8601 timestamp, or `None` if it has none."""
    head, _, _rest = line.partition(" ")

    try:
        return parse_iso(head)
    except ValueError:
        return None

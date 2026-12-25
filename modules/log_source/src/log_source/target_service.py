"""The service's logs, as the demo Target Service serves them: one route, a
JSON list of lines - and the only module that knows the route or the address.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, Final

import httpx2
from core import AdapterSettings, said_in_its_words, said_with_its_type

from log_source.port import LogSource, LogSourceUnavailable

# The route the service serves its log lines at, as the service spells it.
LOGS_PATH: Final = "/logs"

# How long one read of the service's logs may take, as every other read the read
# tier makes of somebody else's API is bounded.
LOGS_REQUEST_TIMEOUT_SECONDS: Final = 10.0


class TargetServiceLogSettings(AdapterSettings):
    """Where the service Argus is watching answers from.

    One field: an address is decided once, where the process starts, and what
    is read from it - how much, over which window - is the read tier's to say
    per call.
    """

    target_service_url: str = "http://localhost:8080"


HttpGet = Callable[..., httpx2.Response]


def target_service_logs(settings: TargetServiceLogSettings,
                        get: HttpGet = httpx2.get) -> LogSource:
    """The real log fetcher, aimed at the service this deployment watches.

    A factory rather than a function taking the address, so that what the
    tools are handed stays the no-argument `LogSource` a test can stand in for
    with a lambda. The address is bound once, where the server is built; `get`
    is where a test puts the service.

    Every failure is said as the port's `LogSourceUnavailable`, from the client's
    own error: an address nobody answers at, an error status, and a body that
    is not JSON or not a list of lines - which, handed on, everything past the
    port would take for the lines the service wrote.
    """
    def fetch() -> list[str]:
        url = f"{settings.target_service_url}{LOGS_PATH}"

        try:
            response = get(url, timeout=LOGS_REQUEST_TIMEOUT_SECONDS)
            response.raise_for_status()
        # `ValueError` too: a host no name can be spelled as fails to encode only
        # as it is dialled.
        except (httpx2.HTTPError, httpx2.InvalidURL, ValueError) as failure:
            raise LogSourceUnavailable(
                f"the logs at [{url}] could not be read: {said_in_its_words(failure)}"
            ) from failure

        try:
            body = response.json()
        except ValueError as failure:
            raise LogSourceUnavailable(
                f"the logs at [{url}] are not a list of lines: {said_with_its_type(failure)}"
            ) from failure

        return _the_lines_in(body, url)

    return fetch


def _the_lines_in(body: Any, url: str) -> list[str]:
    """`body` as the lines it is, or the refusal that it is not lines."""
    if not isinstance(body, list) or not all(isinstance(line, str) for line in body):
        raise LogSourceUnavailable(f"the logs at [{url}] are not a list of lines: {body!r:.200}")

    lines: list[str] = body

    return lines

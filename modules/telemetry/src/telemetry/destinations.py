"""Which backends a process sends its telemetry to, besides its own files.

A decision and nothing else: values in, values out. What a destination is sent
over is the wiring's business, and keeping the two apart is what lets the
decision - which signal, which URL, which headers - be pinned down without a
network to send to.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from enum import StrEnum
from typing import Final
from urllib.parse import unquote

from core import TelemetrySettings, without_a_password
from pydantic import BaseModel, ConfigDict

# OTel's format for `OTEL_EXPORTER_OTLP_HEADERS`: pairs separated by commas, a
# key separated from its value by an equals sign, values URL-encoded.
_PAIR_SEPARATOR: Final = ","
_KEY_VALUE_SEPARATOR: Final = "="

# What HTTP lets a header's name be written in. `Authorization:Basic YWJj=` has an equals
# sign too, and what stands before it is a credential and not a name.
_A_HEADER_S_NAME: Final = re.compile(r"[!#$%&'*+.^_`|~0-9A-Za-z-]+")


class Signal(StrEnum):
    """The three kinds of telemetry, spelled as OTLP/HTTP's paths spell them.

    The spelling is load-bearing: a general backend receives each signal at
    `<endpoint>/v1/<signal>`, so the value here is a path segment as well as a
    name.
    """

    TRACES = "traces"
    METRICS = "metrics"
    LOGS = "logs"


class Destination(BaseModel):
    """One signal, sent to one URL with these headers.

    The URL is complete. An OTLP exporter handed an endpoint uses it exactly as
    written, so a destination naming a base and leaving the path to someone
    else is a backend that answers every export with a 404.
    """

    model_config = ConfigDict(frozen=True)

    signal: Signal
    endpoint: str
    headers: dict[str, str]

    @property
    def said(self) -> str:
        """Where the signal goes, as a log may say it: the address without a password,
        and the headers by name, never by what they hold."""
        at = without_a_password(self.endpoint, configured_in="its setting")

        return f"{self.signal} to {at} with {sorted(self.headers) or 'no header'}"


def destinations_for(settings: TelemetrySettings,
                     also: Sequence[Destination]) -> list[Destination]:
    """Every backend this configuration names, one destination per signal sent.

    The general backend first and `also` after it - a vendor's backend, which
    its own module says the destinations of (`telemetry.langfuse`) and a
    process's root hands over. Both may be configured, and then a trace goes to
    each - deliberately, so that each holds a walk's whole trace rather than
    half of one. A process that sends to no vendor's says `()`.
    """
    return _the_general_backend(settings) + list(also)


def _the_general_backend(settings: TelemetrySettings) -> list[Destination]:
    """All three signals, each at the path OTLP/HTTP gives it below the base."""
    if not settings.otel_exporter_otlp_endpoint:
        return []

    base = settings.otel_exporter_otlp_endpoint
    headers = _headers_from(settings.otel_exporter_otlp_headers)

    return [
        Destination(signal=signal, endpoint=f"{base}/v1/{signal}", headers=headers)
        for signal in Signal
    ]


def _headers_from(configured: str) -> dict[str, str]:
    """`key=value,key=value`, as OTel spells headers in its environment variable.

    A pair that is no name and value is skipped rather than refused: the setting is
    read once at startup, and a process that would not start over a header
    typed wrong is telemetry participating in the work. `headers_skipped` says which.
    """
    headers: dict[str, str] = {}

    for pair in configured.split(_PAIR_SEPARATOR):
        if _is_a_name_and_a_value(pair):
            key, _, value = pair.partition(_KEY_VALUE_SEPARATOR)
            headers[key.strip()] = unquote(value.strip())

    return headers


def headers_skipped(configured: str) -> list[int]:
    """Which pairs of `configured` are skipped, by their place from one - never by what
    they say, which may be the credential itself. An empty one is no pair."""
    return [place for place, pair in enumerate(configured.split(_PAIR_SEPARATOR), start=1)
            if pair.strip() and not _is_a_name_and_a_value(pair)]


def _is_a_name_and_a_value(pair: str) -> bool:
    """Whether `pair` may be split, and its name said in a log. Equals signs with nothing
    after them are the padding of a credential pasted alone, and no value."""
    key, _, value = pair.partition(_KEY_VALUE_SEPARATOR)

    return (_A_HEADER_S_NAME.fullmatch(key.strip()) is not None
            and bool(value.strip(f"{_KEY_VALUE_SEPARATOR} ")))

"""A BambooHR, in-process, answering one `PayBandsState` in BambooHR's shapes.

The port's suite runs the BambooHR adapter against this through its `asking`
seam, beside the in-memory double built from the same seed. Every word of
BambooHR's it speaks is imported from the adapter, so the two cannot spell one
differently; whether each means what the adapter takes it to is a contract
question.

How a seed is said: the pay-grades path answers every level, each in a group
of its own and in the seed's order, so the adapter's walk across groups is what
is held; a level's figures as JSON numbers, its currency code upper case as
BambooHR writes it, paid by the year, and its titles under `jobTitles`. Any other
path is a 404.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any, Final

import httpx2
from pay_band_source import PayBand
from pay_band_source.bamboohr_adapter import (
    COMPENSATION_TYPE,
    CURRENCY_CODE,
    GROUPS,
    JOB_TITLE,
    JOB_TITLES,
    LEVELS,
    MAXIMUM,
    MIDPOINT,
    MINIMUM,
    SALARY,
    THE_PAY_BANDS,
    AskHrSource,
)
from pay_band_source_double import HeldLevel, PayBandsState

NOT_FOUND: Final = 404


def bamboohr_holding(state: PayBandsState) -> AskHrSource:
    """An `asking` with `httpx2.get`'s shape, answered from the seed."""
    document = a_document_as_bamboohr_writes(*([_as_bamboohr_writes(level)]
                                               for level in state.levels))

    def asking(url: str, **dont_care: Any) -> httpx2.Response:
        request = httpx2.Request("GET", url)

        if not url.endswith(THE_PAY_BANDS):
            return httpx2.Response(NOT_FOUND, request=request)

        return httpx2.Response(200, request=request, json=document)

    return asking


def bamboohr_nothing_reaches() -> AskHrSource:
    """An `asking` whose every request is refused at the connection."""
    def asking(url: str, **dont_care: Any) -> httpx2.Response:
        raise httpx2.ConnectError("connection refused", request=httpx2.Request("GET", url))

    return asking


def a_document_as_bamboohr_writes(*groups: Sequence[dict[str, Any]]) -> dict[str, Any]:
    """The pay-grades document as BambooHR writes it: each group of levels under
    `groups`, its levels under `levels`. The one writer of the document, which
    the stand-in and the wire suite both build through - the stand-in a level
    to a group, the wire suite several in one."""
    return {GROUPS: [{LEVELS: list(levels)} for levels in groups]}


def a_level_as_bamboohr_writes(band: PayBand, *titles: str,
                               compensation_type: str = SALARY) -> dict[str, Any]:
    """One level as BambooHR writes it: its figures as JSON numbers, cents and
    all, its currency code upper case, what the figures are paid by, and its
    titles under `jobTitles`. The one writer of a level, which the stand-in and
    the wire suite both build through."""
    return {
        MINIMUM: float(band.minimum),
        MIDPOINT: float(band.midpoint),
        MAXIMUM: float(band.maximum),
        CURRENCY_CODE: band.currency.upper(),
        COMPENSATION_TYPE: compensation_type,
        JOB_TITLES: [{JOB_TITLE: title} for title in titles]
    }


def _as_bamboohr_writes(level: HeldLevel) -> dict[str, Any]:
    return a_level_as_bamboohr_writes(level.band, *level.titles)

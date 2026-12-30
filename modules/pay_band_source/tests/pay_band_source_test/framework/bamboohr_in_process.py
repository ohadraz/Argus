"""BambooHR as this module's suites reach it: `bamboohr_double`, served in-process.

A seed of the port's (`PayBandsState`) said as the levels BambooHR would hold,
and the app that answers them asked through Starlette's `TestClient`, each answer
handed to the adapter as the `httpx2.Response` it reads, through its `transport`
seam. The double spells BambooHR's route and fields itself, so an adapter that
spelled one another way finds nothing here.

How a seed is said: each level in a group of its own and in the seed's order, so
the adapter's walk across groups is what is held; its figures as numbers, its
currency upper case as BambooHR writes it, and paid by the year.
"""

from __future__ import annotations

from collections.abc import Callable

import httpx2
from bamboohr_double import (
    SALARY,
    Level,
    a_document_as_bamboohr_writes,
    a_level_as_bamboohr_writes,
    serving,
)
from fastapi.testclient import TestClient
from pay_band_source import PayBand
from pay_band_source_double import PayBandsState

# How the source answers a request, as `httpx2.MockTransport` is handed it.
type Answers = Callable[[httpx2.Request], httpx2.Response]


def bamboohr_holding(state: PayBandsState) -> Answers:
    """A BambooHR of its own, holding the seed."""
    app = TestClient(serving(a_document_as_bamboohr_writes(*(
        [a_level_as_bamboohr_writes(a_level_paying(level.band, *level.titles))]
        for level in state.levels
    ))))

    def answer(request: httpx2.Request) -> httpx2.Response:
        answered = app.get(str(request.url))

        return httpx2.Response(answered.status_code, content=answered.content)

    return answer


def bamboohr_nothing_reaches() -> Answers:
    """A BambooHR no connection reaches."""
    def answer(request: httpx2.Request) -> httpx2.Response:
        raise httpx2.ConnectError("connection refused", request=request)

    return answer


def a_level_paying(band: PayBand, *titles: str, compensation_type: str = SALARY) -> Level:
    """The level BambooHR would hold for a band of Argus's: its figures as
    numbers, cents and all, and its currency upper case."""
    return Level(minimum=float(band.minimum),
                 midpoint=float(band.midpoint),
                 maximum=float(band.maximum),
                 currency_code=band.currency.upper(),
                 job_titles=titles,
                 compensation_type=compensation_type)

"""The rate source's port, as every adapter of it answers.

What the port promises, asked of each adapter over one seed: the Frankfurter
adapter against `frankfurter_world`, answering through its `asking` seam, and
the in-memory double (`exchange_rate_source_double`). A promise one keeps and
the other does not fails here, so the double cannot drift from the port, and
the port names nothing only Frankfurter's wire could answer.

The promises and nothing beyond them. Frankfurter's path and query, the base it
is asked in upper case, and a body in a shape it cannot read are the wire
suite's (`test_frankfurter.py`).
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import date
from decimal import Decimal
from functools import partial

import pytest
from argus_testkit import Scenario, an_error_was_raised, as_handed, attempting, the_answer_was
from exchange_rate_source import ExchangeRateSource, ExchangeRateSourceUnavailable
from exchange_rate_source.frankfurter import FrankfurterSettings, rates_published_for
from exchange_rate_source_double import HeldRate, HeldTable, InMemoryRates, RatesState
from incident_cost import PublishedRates

from exchange_rate_source_test.framework.frankfurter_world import (
    frankfurter_holding,
    frankfurter_nothing_reaches,
)

SOME_DAY = date(2026, 11, 27)
SOME_BASE = "usd"
SOME_CURRENCY = "eur"
SOME_OTHER_CURRENCY = "jpy"
A_BASE_NONE_QUOTES = "xyz"
SOME_RATE = Decimal("0.85")
SOME_OTHER_RATE = Decimal("155.2")
NO_RATE = Decimal(0)

DONT_CARE_URL = "https://rates.invalid"


def _in_memory(state: RatesState, *, unreachable: bool = False) -> ExchangeRateSource:
    return InMemoryRates(state, unreachable=unreachable)


def _frankfurter(state: RatesState, *, unreachable: bool = False) -> ExchangeRateSource:
    return partial(rates_published_for,
                   settings=as_handed(FrankfurterSettings)(exchange_rate_base_url=DONT_CARE_URL),
                   asking=frankfurter_nothing_reaches() if unreachable
                   else frankfurter_holding(state))


type _StandsUp = Callable[..., ExchangeRateSource]

EVERY_ADAPTER = pytest.mark.parametrize("stand_up", [
    pytest.param(_in_memory, id="in-memory"),
    pytest.param(_frankfurter, id="frankfurter")
])


def _a_source(*tables: HeldTable) -> RatesState:
    return RatesState(published_on=SOME_DAY, tables=tables)


def _a_table(base: str = SOME_BASE, *rates: HeldRate) -> HeldTable:
    return HeldTable(base=base, rates=rates)


@pytest.mark.unit
@EVERY_ADAPTER
def test_the_table_is_quoted_against_the_base_asked_on_the_day_it_was_published(
    stand_up: _StandsUp
) -> None:
    Scenario() \
        .given(answers := stand_up(_a_source(_a_table(
            SOME_BASE,
            HeldRate(currency=SOME_CURRENCY, per_unit=SOME_RATE),
            HeldRate(currency=SOME_OTHER_CURRENCY, per_unit=SOME_OTHER_RATE)
        )))) \
        .when(lambda: answers(SOME_BASE)) \
        .then(the_answer_was(PublishedRates(
            base=SOME_BASE,
            on=SOME_DAY,
            per_unit={SOME_CURRENCY: SOME_RATE, SOME_OTHER_CURRENCY: SOME_OTHER_RATE}
        )))


@pytest.mark.unit
@EVERY_ADAPTER
def test_a_base_the_source_does_not_quote_is_unavailable(stand_up: _StandsUp) -> None:
    # Not an empty table: a conversion against it would find no rate for
    # anything, and the caller's fallback - an earlier day's table - is only
    # reached by hearing that none could be had.
    Scenario() \
        .given(answers := stand_up(_a_source(_a_table(
            SOME_BASE, HeldRate(currency=SOME_CURRENCY, per_unit=SOME_RATE)
        )))) \
        .when(attempting(lambda: answers(A_BASE_NONE_QUOTES))) \
        .then(an_error_was_raised(ExchangeRateSourceUnavailable))


@pytest.mark.unit
@EVERY_ADAPTER
def test_a_source_nothing_reaches_is_unavailable(stand_up: _StandsUp) -> None:
    Scenario() \
        .given(answers := stand_up(_a_source(_a_table(
            SOME_BASE, HeldRate(currency=SOME_CURRENCY, per_unit=SOME_RATE)
        )), unreachable=True)) \
        .when(attempting(lambda: answers(SOME_BASE))) \
        .then(an_error_was_raised(ExchangeRateSourceUnavailable))


@pytest.mark.unit
@pytest.mark.parametrize("seed", [
    pytest.param(_a_source(_a_table(SOME_BASE), _a_table(SOME_BASE)),
                 id="two-tables-for-one-base"),
    pytest.param(_a_source(_a_table(SOME_BASE, HeldRate(currency=SOME_BASE, per_unit=SOME_RATE))),
                 id="a-table-quoting-its-own-base"),
    pytest.param(_a_source(_a_table(SOME_BASE,
                                    HeldRate(currency=SOME_CURRENCY, per_unit=NO_RATE))),
                 id="a-rate-that-is-not-positive"),
    pytest.param(_a_source(_a_table(SOME_BASE,
                                    HeldRate(currency=SOME_CURRENCY, per_unit=SOME_RATE),
                                    HeldRate(currency=SOME_CURRENCY, per_unit=SOME_OTHER_RATE))),
                 id="a-currency-quoted-twice"),
    pytest.param(_a_source(_a_table(SOME_BASE.upper())), id="a-base-in-upper-case"),
    pytest.param(_a_source(_a_table(SOME_BASE,
                                    HeldRate(currency=SOME_CURRENCY.upper(), per_unit=SOME_RATE))),
                 id="a-currency-in-upper-case")
])
def test_the_double_refuses_a_seed_no_source_could_publish(seed: RatesState) -> None:
    # One table per base, as a source answers one per base; Frankfurter never
    # quotes a base against itself, and its `rates` is an object, holding each
    # currency once; a rate is a positive amount; and Argus
    # spells a currency in lower case, which the double is told in.
    Scenario() \
        .when(attempting(lambda: InMemoryRates(seed))) \
        .then(an_error_was_raised(ValueError))

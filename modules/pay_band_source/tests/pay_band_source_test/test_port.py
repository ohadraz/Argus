"""The HR source's port, as every adapter of it answers.

What the port promises, asked of each adapter over one seed: the BambooHR
adapter against `bamboohr_double`, served in-process and answering through its
`asking` seam, and the in-memory double (`pay_band_source_double`). A promise
one keeps and the other does not fails here, so the double cannot drift from
the port, and the port names nothing only BambooHR's wire could answer.

The promises and nothing beyond them. BambooHR's path, its basic auth, how it
nests levels in groups, the currency it writes upper case, a level paid by the
hour or not filled in, the deployment holding no credential, and an answer in a
shape it cannot read are the wire suite's (`test_bamboohr_adapter.py`).
"""

from __future__ import annotations

from collections.abc import Callable
from decimal import Decimal
from functools import partial

import pytest
from argus_testkit import Scenario, an_error_was_raised, as_handed, attempting, the_answer_was
from pay_band_source import PayBand, PayBandSource, PayBandSourceUnavailable
from pay_band_source.bamboohr_adapter import pay_bands
from pay_band_source.bamboohr_settings import BambooHrSettings
from pay_band_source_double import HeldLevel, InMemoryPayBands, PayBandsState

from pay_band_source_test.framework.bamboohr_in_process import (
    bamboohr_holding,
    bamboohr_nothing_reaches,
)

SOME_TITLE = "Some Title"
SOME_OTHER_TITLE = "Some Other Title"
SOME_THIRD_TITLE = "Some Third Title"
SOME_CURRENCY = "usd"
SOME_OTHER_CURRENCY = "eur"

SOME_BAND = PayBand(minimum=Decimal(150_000), midpoint=Decimal(175_000),
                    maximum=Decimal(200_000), currency=SOME_CURRENCY)
SOME_OTHER_BAND = PayBand(minimum=Decimal(90_000), midpoint=Decimal(100_000),
                          maximum=Decimal(110_000), currency=SOME_OTHER_CURRENCY)

A_DOLLAR = Decimal(1)

DONT_CARE_URL = "https://hr.invalid"
DONT_CARE_KEY = "dont-care"
DONT_CARE_TIMEOUT_SECONDS = 10.0
DONT_CARE_WORKING_YEAR = 2_080.0


def _in_memory(state: PayBandsState, *, unreachable: bool = False) -> PayBandSource:
    return InMemoryPayBands(state, unreachable=unreachable)


def _bamboohr(state: PayBandsState, *, unreachable: bool = False) -> PayBandSource:
    return partial(pay_bands,
                   as_handed(BambooHrSettings)(hr_api_key=DONT_CARE_KEY,
                                               hr_base_url=DONT_CARE_URL,
                                               hr_timeout_seconds=DONT_CARE_TIMEOUT_SECONDS),
                   working_hours_a_year=DONT_CARE_WORKING_YEAR,
                   asking=bamboohr_nothing_reaches() if unreachable
                   else bamboohr_holding(state))


type _StandsUp = Callable[..., PayBandSource]

EVERY_ADAPTER = pytest.mark.parametrize("stand_up", [
    pytest.param(_in_memory, id="in-memory"),
    pytest.param(_bamboohr, id="bamboohr")
])


def _a_source(*levels: HeldLevel) -> PayBandsState:
    return PayBandsState(levels=levels)


@pytest.mark.integration
@EVERY_ADAPTER
def test_each_title_is_priced_at_the_band_of_the_level_it_sits_on(stand_up: _StandsUp) -> None:
    Scenario() \
        .given(answers := stand_up(_a_source(
            HeldLevel(band=SOME_BAND, titles=(SOME_TITLE, SOME_OTHER_TITLE)),
            HeldLevel(band=SOME_OTHER_BAND, titles=(SOME_THIRD_TITLE,))
        ))) \
        .when(lambda: answers()) \
        .then(the_answer_was({SOME_TITLE: SOME_BAND,
                              SOME_OTHER_TITLE: SOME_BAND,
                              SOME_THIRD_TITLE: SOME_OTHER_BAND}))


@pytest.mark.integration
@EVERY_ADAPTER
def test_a_title_on_two_levels_is_priced_at_the_first_the_source_lists(
    stand_up: _StandsUp
) -> None:
    # A misconfiguration at the source, and one an incident's cost should not
    # fail on - nor be priced differently by however the reading happened to
    # meet the two.
    Scenario() \
        .given(answers := stand_up(_a_source(
            HeldLevel(band=SOME_BAND, titles=(SOME_TITLE,)),
            HeldLevel(band=SOME_OTHER_BAND, titles=(SOME_TITLE,))
        ))) \
        .when(lambda: answers()) \
        .then(the_answer_was({SOME_TITLE: SOME_BAND}))


@pytest.mark.integration
@EVERY_ADAPTER
def test_a_source_pricing_no_level_answers_no_titles(stand_up: _StandsUp) -> None:
    # A fact about the organisation, and not the same answer as a source that
    # could not be read.
    Scenario() \
        .given(answers := stand_up(_a_source())) \
        .when(lambda: answers()) \
        .then(the_answer_was({}))


@pytest.mark.integration
@EVERY_ADAPTER
def test_a_source_nothing_reaches_is_unavailable(stand_up: _StandsUp) -> None:
    Scenario() \
        .given(answers := stand_up(_a_source(HeldLevel(band=SOME_BAND, titles=(SOME_TITLE,))),
                                   unreachable=True)) \
        .when(attempting(lambda: answers())) \
        .then(an_error_was_raised(PayBandSourceUnavailable))


@pytest.mark.unit
@pytest.mark.parametrize("level", [
    pytest.param(HeldLevel(band=SOME_BAND.model_copy(
        update={"midpoint": SOME_BAND.maximum + A_DOLLAR}), titles=(SOME_TITLE,)),
                 id="a-midpoint-above-its-maximum"),
    pytest.param(HeldLevel(band=SOME_BAND.model_copy(
        update={"minimum": SOME_BAND.midpoint + A_DOLLAR}), titles=(SOME_TITLE,)),
                 id="a-minimum-above-its-midpoint"),
    pytest.param(HeldLevel(band=SOME_BAND.model_copy(update={"currency": SOME_CURRENCY.upper()}),
                           titles=(SOME_TITLE,)),
                 id="a-currency-in-upper-case"),
    pytest.param(HeldLevel(band=SOME_BAND, titles=(" ",)), id="a-title-with-no-text")
])
def test_the_double_refuses_a_seed_no_source_could_price(level: HeldLevel) -> None:
    # A band is a range around its midpoint; Argus spells a currency in lower
    # case, which the double is told in; and a title is something a person
    # could hold.
    Scenario() \
        .when(attempting(lambda: InMemoryPayBands(_a_source(level)))) \
        .then(an_error_was_raised(ValueError))

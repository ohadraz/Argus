"""Reading a day's rates from the provider that publishes them.

The provider's body is answered as a real `httpx2.Response`, so the parsing
under test is the same parsing a live call would get - the seam sits at the
request, not at the shape of the answer. What is asserted is only what Argus
depends on: the rates, the day they were published, and the currencies named
the way every other source in Argus names them.

A base currency arrives here lower-cased, because that is how a payment
provider reports what it took. The rate provider spells currencies upper-case.
Somewhere that has to be reconciled, and here is the only place that knows
both spellings.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import date
from decimal import Decimal
from typing import Any

import httpx2
import pytest
from argus_testkit import (
    Assertion,
    Scenario,
    all_of,
    as_handed,
    attempting,
    on_a_small_stack,
    the_error_left_out,
    the_error_mentioned,
    the_logged_error_left_out,
)
from argus_testkit.collecting import Kept
from exchange_rate_source import ExchangeRateSourceUnavailable
from exchange_rate_source.frankfurter import (
    BASE,
    PUBLISHED_ON,
    RATES,
    THE_LATEST_RATES,
    FrankfurterSettings,
    rates_published_for,
)
from incident_cost import PublishedRates

from exchange_rate_source_test.framework.frankfurter_world import a_published_table

SOME_BASE_CURRENCY = "usd"
SOME_OTHER_CURRENCY = "eur"

DONT_CARE_BASE_URL = "http://rates.invalid"
DONT_CARE_RATE = Decimal("0.85")

# An IPv6 host left unclosed: what the client refuses as no URL at all.
A_BASE_URL_THAT_IS_NO_URL = "http://[::1"
# A host with an empty label, which no name can be spelled as: the client takes the
# URL, and fails to encode the host only as it dials.
A_BASE_URL_WHOSE_HOST_CANNOT_BE_SPELLED = "http://rates..invalid"


@pytest.mark.unit
def test_one_call_answers_the_whole_table_for_a_base_currency() -> None:
    # One request, every rate. A shop's takings can arrive in any currency it
    # accepts, and a postmortem written after the fact cannot go back and ask
    # for the one it turned out to need - so the table is fetched whole or the
    # conversion is a second round trip per currency for the same answer.
    some_published_day = date(2026, 9, 3)
    some_rate = Decimal("0.85")
    some_other_rate = Decimal("155.20")
    some_third_currency = "jpy"

    Scenario() \
        .given(
            answered := _the_provider_publishing(
                on=some_published_day,
                rates={SOME_OTHER_CURRENCY: some_rate,
                       some_third_currency: some_other_rate}
            )
        ) \
        .when(
            lambda: rates_published_for(SOME_BASE_CURRENCY,
                                        settings=_pointed_at(DONT_CARE_BASE_URL),
                                        asking=answered)
        ) \
        .then(
            all_of(
                _the_base_was(SOME_BASE_CURRENCY),
                _the_rates_were_published_on(some_published_day),
                _the_rate_for(SOME_OTHER_CURRENCY, was=some_rate),
                _the_rate_for(some_third_currency, was=some_other_rate)
            )
        )


@pytest.mark.unit
def test_the_provider_is_asked_for_the_base_currency_it_spells_upper_case() -> None:
    # The one thing this module exists to reconcile. Argus names currencies as
    # its payment provider does, in lower case; this provider answers a
    # request for "usd" with rates against the euro, silently, because an
    # unrecognised base falls back to its own default. A table converted
    # against the wrong base is wrong by a factor nobody would notice.
    dont_care_published_day = date(2026, 9, 3)

    Scenario() \
        .given(
            asked_for := Kept[dict[str, Any]]()
        ) \
        .when(
            lambda: rates_published_for(
                SOME_BASE_CURRENCY,
                settings=_pointed_at(DONT_CARE_BASE_URL),
                asking=_the_provider_recording_the_request_into(
                    asked_for, on=dont_care_published_day))
        ) \
        .then(
            _the_base_asked_for_was(SOME_BASE_CURRENCY.upper(), asked_for)
        )


@pytest.mark.unit
def test_a_provider_that_cannot_be_reached_says_no_rates_could_be_had() -> None:
    # An unreachable provider is an ordinary event, and the caller has an
    # answer for it - the rates held from an earlier day. It can only reach
    # for them if this says plainly that today's could not be had, so the
    # transport's own error must not escape as itself.
    Scenario() \
        .given(
            refusing := _a_provider_that_refuses
        ) \
        .when(
            attempting(lambda: rates_published_for(
                SOME_BASE_CURRENCY,
                settings=_pointed_at(DONT_CARE_BASE_URL),
                asking=refusing()))
        ) \
        .then(
            _it_was_reported_as_no_rates_at_all()
        )


@pytest.mark.unit
def test_a_request_that_failed_with_no_words_is_said_by_its_type() -> None:
    # As a timeout raised bare is. In its own words alone, the failure would stop at
    # its own colon.
    Scenario() \
        .when(
            attempting(lambda: rates_published_for(
                SOME_BASE_CURRENCY,
                settings=_pointed_at(DONT_CARE_BASE_URL),
                asking=_a_provider_that_refuses(httpx2.ReadTimeout(""))))
        ) \
        .then(all_of(
            _it_was_reported_as_no_rates_at_all(),
            the_error_mentioned("could not be read: ReadTimeout")
        ))


@pytest.mark.unit
def test_an_error_status_is_said_as_frankfurter_answered_it() -> None:
    # The HTTP library's own sentence names an address and sends a reader to a
    # page about status codes.
    Scenario() \
        .when(
            attempting(lambda: rates_published_for(
                SOME_BASE_CURRENCY,
                settings=_pointed_at(DONT_CARE_BASE_URL),
                asking=_a_provider_answering_an_error()))
        ) \
        .then(all_of(
            _it_was_reported_as_no_rates_at_all(),
            the_error_mentioned(
                "could not be read: Frankfurter answered 500 Internal Server Error"),
            the_error_left_out("for url")
        ))


@pytest.mark.unit
def test_an_error_status_is_logged_without_the_password_in_the_provider_s_address() -> None:
    some_password = "kuki-password"

    Scenario() \
        .when(
            attempting(lambda: rates_published_for(
                SOME_BASE_CURRENCY,
                settings=_pointed_at(f"http://bobi:{some_password}@rates.invalid"),
                asking=lambda url, **dont_care: httpx2.Response(
                    401, request=httpx2.Request("GET", url)
                )))
        ) \
        .then(all_of(
            _it_was_reported_as_no_rates_at_all(),
            the_logged_error_left_out(some_password)
        ))


@pytest.mark.unit
@pytest.mark.parametrize("some_base_url", [
    pytest.param(A_BASE_URL_THAT_IS_NO_URL, id="no-url"),
    pytest.param(A_BASE_URL_WHOSE_HOST_CANNOT_BE_SPELLED, id="a-host-that-cannot-be-spelled")
])
def test_a_base_url_that_is_no_url_says_no_rates_could_be_had(some_base_url: str) -> None:
    # A deployment's typo, refused by the client before anything is asked - and
    # still a provider that could not be read, so still the caller's fallback.
    Scenario() \
        .given(settings := _pointed_at(some_base_url)) \
        .when(
            attempting(lambda: rates_published_for(SOME_BASE_CURRENCY, settings=settings))
        ) \
        .then(
            _it_was_reported_as_no_rates_at_all()
        )


@pytest.mark.unit
def test_the_latest_table_is_asked_for_at_the_providers_own_path() -> None:
    # What the seam swallows everywhere else in this file: a wrong path fails
    # only against the real provider, since every answer here is written
    # whatever was asked.
    dont_care_published_day = date(2026, 9, 3)

    Scenario() \
        .given(asked_at := Kept[str]()) \
        .when(
            lambda: rates_published_for(
                SOME_BASE_CURRENCY,
                settings=_pointed_at(DONT_CARE_BASE_URL),
                asking=_the_provider_recording_where_it_was_asked_into(
                    asked_at, on=dont_care_published_day))
        ) \
        .then(
            _it_was_asked_at(f"{DONT_CARE_BASE_URL}{THE_LATEST_RATES}", asked_at)
        )


@pytest.mark.unit
@pytest.mark.parametrize("body", [
    # Each a callable, since the builders it is written with are defined below.
    # A provider answering 200 with something else - a proxy's error page, an
    # API that changed - is as useless as one that did not answer, and the
    # caller has the same fallback either way.
    pytest.param(lambda: _as_json({"detail": "not what you asked for"}),
                 id="a-body-missing-its-fields"),
    pytest.param(lambda: b"not json", id="not-json"),
    # Lists inside lists, past what the parser follows, which it says by no `ValueError`.
    pytest.param(lambda: b"[" * 100_000, id="nested-too-deep-to-parse"),
    pytest.param(lambda: _as_json(["some", "list"]), id="a-list"),
    pytest.param(lambda: _as_json({**_a_table(), RATES: ["some", "list"]}),
                 id="rates-not-an-object"),
    pytest.param(lambda: _as_json({**_a_table(), RATES: {SOME_OTHER_CURRENCY.upper(): "lots"}}),
                 id="a-rate-that-is-no-number"),
    pytest.param(lambda: _as_json({**_a_table(), PUBLISHED_ON: "some day"}),
                 id="a-day-that-is-no-date")
])
def test_every_body_in_a_shape_argus_cannot_read_is_no_rates(body: Callable[[], bytes]) -> None:
    # Not a raw error out of the middle of the reading: the caller falls back
    # to an earlier day's table on `ExchangeRateSourceUnavailable` alone, and
    # anything else fails the write-up the table was wanted for.
    Scenario() \
        .given(answering := _a_provider_answering_bytes(body())) \
        .when(
            attempting(on_a_small_stack(
                lambda: rates_published_for(SOME_BASE_CURRENCY,
                                            settings=_pointed_at(DONT_CARE_BASE_URL),
                                            asking=answering)
            ))
        ) \
        .then(
            _it_was_reported_as_no_rates_at_all()
        )


@pytest.mark.unit
def test_an_answer_that_is_not_utf_8_is_no_rates_and_what_it_held_is_not_said() -> None:
    # By its `repr`, a failed decoding holds every byte it was given, and the
    # failure is logged.
    some_held_words = "kuki-secret"
    some_answer = f'{{"held": "{some_held_words}'.encode() + b'\xff"}'

    Scenario() \
        .given(answering := _a_provider_answering_bytes(some_answer)) \
        .when(
            attempting(lambda: rates_published_for(SOME_BASE_CURRENCY,
                                                   settings=_pointed_at(DONT_CARE_BASE_URL),
                                                   asking=answering))
        ) \
        .then(all_of(
            _it_was_reported_as_no_rates_at_all(),
            the_error_mentioned("UnicodeDecodeError:"),
            the_error_left_out(some_held_words)
        ))


def _a_table() -> dict[str, Any]:
    """A table well formed in every field, for a case to spoil one of."""
    dont_care_day = date(2026, 9, 3)

    return a_published_table(SOME_BASE_CURRENCY, dont_care_day,
                             {SOME_OTHER_CURRENCY: DONT_CARE_RATE})


def _the_provider_recording_where_it_was_asked_into(asked_at: Kept[str], on: date) -> Any:
    def answering(url: str, **dont_care_kwargs: Any) -> httpx2.Response:
        asked_at.take(url)

        return httpx2.Response(
            200,
            request=httpx2.Request("GET", DONT_CARE_BASE_URL),
            json=a_published_table(SOME_BASE_CURRENCY, on, {SOME_OTHER_CURRENCY: DONT_CARE_RATE})
        )

    return answering


def _it_was_asked_at(expected: str, asked_at: Kept[str]) -> Assertion[Any]:
    def assertion(dont_care_result: Any) -> bool:
        if asked_at.only() != expected:
            raise AssertionError(
                f"Expected the table to be asked for at [{expected}], and it was "
                f"asked for at [{asked_at.only()}]."
            )

        return True

    return assertion


def _as_json(document: object) -> bytes:
    return json.dumps(document).encode()


def _a_provider_answering_bytes(content: bytes) -> Any:
    """The provider answering 200 with these bytes, whatever they are."""
    def answering(*dont_care_args: Any, **dont_care_kwargs: Any) -> httpx2.Response:
        return httpx2.Response(200,
                               request=httpx2.Request("GET", DONT_CARE_BASE_URL),
                               content=content)

    return answering


def _pointed_at(base_url: str) -> FrankfurterSettings:
    return as_handed(FrankfurterSettings)(exchange_rate_base_url=base_url)


def _the_provider_publishing(on: date,
                             rates: dict[str, Decimal]) -> Any:
    """The provider answering as it really does - upper-cased currency codes,
    an ISO day, and the base echoed back."""
    def answering(*dont_care_args: Any, **dont_care_kwargs: Any) -> httpx2.Response:
        return httpx2.Response(
            200,
            request=httpx2.Request("GET", DONT_CARE_BASE_URL),
            json=a_published_table(SOME_BASE_CURRENCY, on, rates)
        )

    return answering


def _a_provider_that_refuses(failure: httpx2.TransportError | None = None) -> Any:
    """A provider every request to fails with `failure` - or, where which it was does
    not matter, with a refused connection."""
    dont_care_failure = httpx2.ConnectError("nothing is listening")

    def answering(*dont_care_args: Any, **dont_care_kwargs: Any) -> httpx2.Response:
        raise failure or dont_care_failure

    return answering


def _a_provider_answering_an_error() -> Any:
    def answering(url: str, **dont_care_kwargs: Any) -> httpx2.Response:
        return httpx2.Response(500, request=httpx2.Request("GET", url))

    return answering


def _the_provider_recording_the_request_into(asked_for: Kept[dict[str, Any]],
                                             on: date) -> Any:
    def answering(*dont_care_args: Any, **kwargs: Any) -> httpx2.Response:
        asked_for.take(kwargs.get("params", {}))

        return httpx2.Response(
            200,
            request=httpx2.Request("GET", DONT_CARE_BASE_URL),
            json=a_published_table(SOME_BASE_CURRENCY, on, {SOME_OTHER_CURRENCY: DONT_CARE_RATE})
        )

    return answering


def _the_base_was(expected: str) -> Assertion[PublishedRates]:
    def assertion(published: PublishedRates) -> bool:
        if published.base != expected:
            raise AssertionError(
                f"Expected rates against [{expected}], but they came back "
                f"against [{published.base}].")

        return True

    return assertion


def _the_rates_were_published_on(expected: date) -> Assertion[PublishedRates]:
    def assertion(published: PublishedRates) -> bool:
        if published.on != expected:
            raise AssertionError(
                f"Expected rates published on [{expected}], but they came back "
                f"published on [{published.on}].")

        return True

    return assertion


def _the_rate_for(currency: str, was: Decimal) -> Assertion[PublishedRates]:
    def assertion(published: PublishedRates) -> bool:
        if published.per_unit.get(currency) != was:
            raise AssertionError(
                f"Expected [{was}] {currency} per {published.base}, but the "
                f"table says {published.per_unit}.")

        return True

    return assertion


def _the_base_asked_for_was(expected: str,
                            asked_for: Kept[dict[str, Any]]) -> Assertion[Any]:
    def assertion(dont_care_result: Any) -> bool:
        if asked_for.only().get(BASE) != expected:
            raise AssertionError(
                f"Expected the provider to be asked for base [{expected}], but "
                f"it was asked {asked_for.taken}.")

        return True

    return assertion


def _it_was_reported_as_no_rates_at_all() -> Assertion[Exception | None]:
    def assertion(raised: Exception | None) -> bool:
        if not isinstance(raised, ExchangeRateSourceUnavailable):
            raise AssertionError(
                f"Expected the provider's failure to be reported as "
                f"ExchangeRateSourceUnavailable, but what came back was [{raised!r}].")

        return True

    return assertion

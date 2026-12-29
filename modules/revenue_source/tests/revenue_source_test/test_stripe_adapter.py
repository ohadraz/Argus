"""Reading the provider - what a listing means once it arrives.

Two things belong here. One a stack cannot show: a deployment holding no
credential, which must report that it could not answer rather than sending a
request under a credential nobody chose. The other a stack should not be the
only witness to: the provider's own vocabulary - its status words, its minor
units - read into Argus's object, which is the whole reason anything above
this module never sees either. With them, what the port's suite cannot ask of
a listing it serves whole: a failure part way through it, a charge in a shape
this cannot read, and the HTTP client closed however the listing ends.

What is injected is the client factory, so the SDK's request path stays real
and only its answer is written. Whether that path reaches Stripe correctly -
pagination, the base address, the credential - is the port's suite's, over a
Stripe served on loopback.
"""

from __future__ import annotations

import logging
import traceback
from collections.abc import Callable, Generator, Iterator, Mapping
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace
from typing import Any
from unittest.mock import Mock, create_autospec

import pytest
from argus_testkit import (
    Assertion,
    Kept,
    Scenario,
    a_factory_that_must_not_be_called,
    all_of,
    as_handed,
    attempting,
    calling,
    nothing_was_collected,
    the_error_mentioned,
)
from revenue_source import Charge, RevenueSourceUnavailable
from revenue_source.stripe_adapter import (
    A_FULL_PAGE,
    AMOUNT,
    AMOUNT_REFUNDED,
    AT_OR_AFTER,
    AT_OR_BEFORE,
    CREATED,
    CURRENCY,
    LIMIT,
    METADATA,
    MINOR_UNITS_IN_A_MAJOR_ONE,
    STATUS,
    SUCCEEDED,
    charges_between,
)
from revenue_source.stripe_settings import StripeSettings
from stripe import APIConnectionError, RequestsClient, StripeError

from revenue_source_test.framework.stripe_world import (
    FAILED,
    PENDING,
    a_charge_as_stripe_writes,
)

SOME_CURRENCY = "usd"
DONT_CARE_AMOUNT = 4_000
DONT_CARE_KEY = "dont care"
NOTHING_REFUNDED = 0
SOME_WINDOW_END = datetime(2026, 9, 3, 12, 0, tzinfo=UTC)
SOME_WINDOW_START = SOME_WINDOW_END - timedelta(hours=1)
SOME_SERVICE = "io-shop"
# A metadata key a deployment could have its charges name their service under.
SOME_SERVICE_KEY = "deployed_service"
# The logger Stripe's SDK writes under, by the name the SDK gives it.
THE_SDK_S_LOGGER = "stripe"
# A password a base URL carries.
SOME_PASSWORD = "shuki-password"
# Less than the second Stripe dates a charge to.
HALF_A_SECOND = timedelta(milliseconds=500)


@pytest.mark.unit
def test_without_a_credential_the_provider_is_never_asked() -> None:
    # Two things, and the second is the one that matters. Reporting "could not
    # be read" keeps the estimate absent rather than zero; not building a
    # client at all is what stops an unconfigured deployment authenticating as
    # nobody against whatever address it happens to hold - nor an HTTP client
    # it would then have to close.
    Scenario() \
        .given(
            settings_without_a_key := _settings_with(api_key=""),
            a_client_was_asked_for := Kept[bool](),
            an_http_client_was_asked_for := Kept[bool]()
        ) \
        .when(
            attempting(
                lambda: charges_between(
                    SOME_SERVICE, SOME_WINDOW_START, SOME_WINDOW_END,
                    settings=settings_without_a_key,
                    client_of=a_factory_that_must_not_be_called(a_client_was_asked_for),
                    http_client_of=a_factory_that_must_not_be_called(
                        an_http_client_was_asked_for))
            )
        ) \
        .then(
            all_of(
                _the_source_said_it_could_not_be_read(),
                nothing_was_collected(a_client_was_asked_for),
                nothing_was_collected(an_http_client_was_asked_for)
            )
        )


@pytest.mark.unit
def test_only_money_that_arrived_is_reported_as_having_arrived() -> None:
    # The provider says what happened to a charge in its own words, and only
    # one of them means the shop has the money. Read the other way round - or
    # read as "anything but failed" - a window full of pending charges becomes
    # revenue the shop was never paid, and the incident it is compared against
    # looks cheap in exactly the same proportion.
    Scenario() \
        .given(
            reported := [
                _a_reported_charge(of=DONT_CARE_AMOUNT, status=SUCCEEDED),
                _a_reported_charge(of=DONT_CARE_AMOUNT, status=FAILED),
                _a_reported_charge(of=DONT_CARE_AMOUNT, status=PENDING)
            ]
        ) \
        .when(
            lambda: list(charges_between(
                SOME_SERVICE, SOME_WINDOW_START, SOME_WINDOW_END,
                settings=_settings_with(api_key=DONT_CARE_KEY),
                client_of=_a_provider_reporting(*reported),
                http_client_of=_an_http_client))
        ) \
        .then(
            all_of(
                _the_charge_at(0, went_through=True),
                _the_charge_at(1, went_through=False),
                _the_charge_at(2, went_through=False)
            )
        )


@pytest.mark.unit
def test_what_the_provider_counts_in_minor_units_leaves_here_as_money() -> None:
    # Cents in, money out. A hundredfold is not the kind of error a reader
    # notices in a published figure, and everything downstream - the baseline,
    # the loss, the summary - is stated in whatever this returns.
    Scenario() \
        .given(
            some_amount_in_minor_units := 4_000,
            some_refund_in_minor_units := 250,
            reported := [
                _a_reported_charge(of=some_amount_in_minor_units,
                                   refunded=some_refund_in_minor_units)
            ]
        ) \
        .when(
            lambda: list(charges_between(
                SOME_SERVICE, SOME_WINDOW_START, SOME_WINDOW_END,
                settings=_settings_with(api_key=DONT_CARE_KEY),
                client_of=_a_provider_reporting(*reported),
                http_client_of=_an_http_client))
        ) \
        .then(
            all_of(
                _the_charge_at(0, was_for=_as_money(some_amount_in_minor_units)),
                _the_charge_at(0, had_refunded=_as_money(some_refund_in_minor_units))
            )
        )


@pytest.mark.unit
def test_a_window_is_asked_for_in_whole_seconds_both_ends_included_a_full_page_at_a_time() -> None:
    # Stripe dates a charge to the second and takes `gte`/`lte` as inclusive,
    # which is what a window between two instants means everywhere in Argus;
    # and a page as full as Stripe allows is the fewest round trips a week of
    # takings can be read in.
    Scenario() \
        .given(
            some_start_inside_a_second := SOME_WINDOW_START + HALF_A_SECOND,
            some_end_inside_a_second := SOME_WINDOW_END + HALF_A_SECOND,
            asked := Kept[Mapping[str, Any]]()
        ) \
        .when(
            lambda: list(charges_between(
                SOME_SERVICE, some_start_inside_a_second, some_end_inside_a_second,
                settings=_settings_with(api_key=DONT_CARE_KEY),
                client_of=_a_provider_recording_what_it_is_asked_into(asked),
                http_client_of=_an_http_client))
        ) \
        .then(
            _it_was_asked({
                CREATED: {AT_OR_AFTER: int(SOME_WINDOW_START.timestamp()),
                          AT_OR_BEFORE: int(SOME_WINDOW_END.timestamp())},
                LIMIT: A_FULL_PAGE
            }, asked)
        )


@pytest.mark.unit
def test_a_listing_is_read_only_as_far_as_it_is_drawn() -> None:
    # The window a postmortem asks for is the incident's, and an onset an alert
    # states can be a week old - a whole shop's takings, read into a list and
    # held at once to produce a single per-currency sum. What the provider
    # reports has to arrive as it is drawn, or the size of the window becomes
    # the size of the reader. Three charges say that as well as a million do:
    # what is asserted is that drawing one reads one, which is a property of
    # the reader rather than a figure the fixture happens to produce.
    Scenario() \
        .given(
            some_week_ago := SOME_WINDOW_END - timedelta(days=7),
            drawn := Kept[Mapping[str, Any]](),
            reported := [
                _a_reported_charge(of=DONT_CARE_AMOUNT),
                _a_reported_charge(of=DONT_CARE_AMOUNT),
                _a_reported_charge(of=DONT_CARE_AMOUNT)
            ]
        ) \
        .when(
            lambda: charges_between(
                SOME_SERVICE, some_week_ago, SOME_WINDOW_END,
                settings=_settings_with(api_key=DONT_CARE_KEY),
                client_of=_a_provider_reporting_as_it_is_drawn(*reported, drawn=drawn),
                http_client_of=_an_http_client)
        ) \
        .then(
            _drawing_one_charge_read(1, of=len(reported), from_the_provider=drawn)
        )


@pytest.mark.unit
@pytest.mark.parametrize("reads_before_failing", [
    pytest.param(0, id="on-the-first-page"),
    pytest.param(1, id="part-way-through")
])
def test_a_listing_the_provider_stops_answering_is_a_source_that_could_not_be_read(
    reads_before_failing: int
) -> None:
    # The provider fetches each page as it is drawn, so it can go unreadable
    # after answering some of a window. A part-read window is still no answer,
    # and the caller folding it hears that in Argus's words rather than the
    # SDK's.
    Scenario() \
        .given(
            failing := _a_provider_failing_after(
                *[_a_reported_charge(of=DONT_CARE_AMOUNT)] * reads_before_failing)
        ) \
        .when(
            attempting(lambda: list(charges_between(
                SOME_SERVICE, SOME_WINDOW_START, SOME_WINDOW_END,
                settings=_settings_with(api_key=DONT_CARE_KEY),
                client_of=failing,
                http_client_of=_an_http_client)))
        ) \
        .then(
            _the_source_said_it_could_not_be_read()
        )


@pytest.mark.unit
@pytest.mark.parametrize("reported", [
    # Each a callable, since the builder it is written with is defined below.
    pytest.param(lambda: _without(AMOUNT), id="a-charge-missing-its-amount"),
    pytest.param(lambda: _without(CURRENCY), id="a-charge-missing-its-currency"),
    pytest.param(lambda: _without(STATUS), id="a-charge-missing-its-status"),
    pytest.param(lambda: _without(AMOUNT_REFUNDED), id="a-charge-missing-its-refund-total"),
    pytest.param(lambda: {**_a_reported_charge(of=DONT_CARE_AMOUNT), AMOUNT: "lots"},
                 id="an-amount-that-is-no-number"),
    pytest.param(lambda: {**_a_reported_charge(of=DONT_CARE_AMOUNT), AMOUNT_REFUNDED: None},
                 id="a-refund-that-is-not-an-amount")
])
def test_a_charge_in_a_shape_this_cannot_read_is_a_source_that_could_not_be_read(
    reported: Callable[[], Mapping[str, Any]]
) -> None:
    # Not a raw error out of the middle of the listing: the caller folds on
    # `RevenueSourceUnavailable` alone, and anything else fails the whole
    # write-up over one charge.
    Scenario() \
        .given(provider := _a_provider_reporting(reported())) \
        .when(
            attempting(lambda: list(charges_between(
                SOME_SERVICE, SOME_WINDOW_START, SOME_WINDOW_END,
                settings=_settings_with(api_key=DONT_CARE_KEY),
                client_of=provider,
                http_client_of=_an_http_client)))
        ) \
        .then(
            _the_source_said_it_could_not_be_read()
        )


@pytest.mark.unit
@pytest.mark.parametrize("metadata", [
    pytest.param({}, id="no-metadata-given"),
    pytest.param({"another-key": "kuki"}, id="another-key"),
    pytest.param({SOME_SERVICE_KEY: ""}, id="an-empty-name")
])
def test_a_charge_that_names_no_service_is_said_by_the_setting_and_the_key_it_lacks(
    metadata: Mapping[str, str]
) -> None:
    # Whoever reads why the loss is unknown has a key to put on their charges, and the
    # setting that says which.
    Scenario() \
        .given(provider := _a_provider_reporting(
            {**_a_reported_charge(of=DONT_CARE_AMOUNT), METADATA: metadata})) \
        .when(attempting(lambda: _drawn_whole_telling_services_apart(provider))) \
        .then(all_of(
            _the_source_said_it_could_not_be_read(),
            the_error_mentioned("STRIPE_SERVICE_KEY"),
            the_error_mentioned(f"[{SOME_SERVICE_KEY}]")
        ))


@pytest.mark.unit
@pytest.mark.parametrize("reported", [
    pytest.param(lambda: _without(METADATA), id="no-metadata"),
    pytest.param(lambda: {**_a_reported_charge(of=DONT_CARE_AMOUNT), METADATA: None},
                 id="null-metadata"),
    pytest.param(lambda: {**_a_reported_charge(of=DONT_CARE_AMOUNT), METADATA: "kuki"},
                 id="metadata-that-is-text"),
    pytest.param(lambda: _without(STATUS), id="no-status")
])
def test_a_charge_whose_service_cannot_be_read_leaves_the_takings_unread(
    reported: Callable[[], Mapping[str, Any]]
) -> None:
    Scenario() \
        .given(provider := _a_provider_reporting(reported())) \
        .when(attempting(lambda: _drawn_whole_telling_services_apart(provider))) \
        .then(_the_source_said_it_could_not_be_read())


@pytest.mark.unit
def test_a_charge_in_a_null_currency_is_refused_by_the_providers_own_field() -> None:
    # Turned into text, it is money in a currency called `None`, which no rate
    # converts.
    Scenario() \
        .given(provider := _a_provider_reporting(
            {**_a_reported_charge(of=DONT_CARE_AMOUNT), CURRENCY: None})) \
        .when(
            attempting(lambda: list(charges_between(
                SOME_SERVICE, SOME_WINDOW_START, SOME_WINDOW_END,
                settings=_settings_with(api_key=DONT_CARE_KEY),
                client_of=provider,
                http_client_of=_an_http_client)))
        ) \
        .then(all_of(
            _the_source_said_it_could_not_be_read(),
            the_error_mentioned(f"[{CURRENCY}] is NoneType, not text")
        ))


@pytest.mark.unit
@pytest.mark.parametrize("ending", [
    pytest.param(lambda listing: list(listing), id="drawn-to-its-end"),
    pytest.param(lambda listing: _drop_after_one(listing), id="dropped-after-one")
])
def test_the_http_client_is_closed_however_a_drawn_listing_ends(
    ending: Callable[[Iterator[Charge]], object]
) -> None:
    # The SDK's own HTTP client holds its session open for a next request, and
    # the SDK's client has no close; built per listing and never closed, each
    # listing would leave its connection open until the collector came by.
    # Drawn at least once, since a listing never drawn opens nothing to close.
    Scenario() \
        .given(
            http_client := create_autospec(RequestsClient, instance=True),
            listing := iter(charges_between(
                SOME_SERVICE, SOME_WINDOW_START, SOME_WINDOW_END,
                settings=_settings_with(api_key=DONT_CARE_KEY),
                client_of=_a_provider_reporting(_a_reported_charge(of=DONT_CARE_AMOUNT),
                                                _a_reported_charge(of=DONT_CARE_AMOUNT)),
                http_client_of=lambda: http_client))
        ) \
        .when(lambda: ending(listing)) \
        .then(_it_was_closed(http_client))


@pytest.mark.unit
@pytest.mark.parametrize("some_base_url", [
    pytest.param(f"https://bobi:{SOME_PASSWORD}@[stripe.invalid", id="an-unclosed-bracket"),
    # One character that normalises to three, one of them a slash. Python's refusal of it
    # quotes the user and the password beside it.
    pytest.param(f"https://bobi:{SOME_PASSWORD}@stripe\N{ACCOUNT OF}.invalid",
                 id="a-host-that-holds-a-slash")
])
def test_a_base_url_that_is_no_url_is_a_source_that_could_not_be_read_and_not_repeated(
    some_base_url: str
) -> None:
    # A deployment's typo, which the SDK fails to split before it sends anything, with
    # no error of its own. Whoever reads this has to correct the setting, so it is
    # named; what it holds is not.
    Scenario() \
        .given(
            settings := as_handed(StripeSettings)(stripe_api_key=DONT_CARE_KEY,
                                                  stripe_base_url=some_base_url),
            http_client := _an_http_client_the_sdk_can_name()
        ) \
        .when(
            attempting(lambda: list(charges_between(
                SOME_SERVICE, SOME_WINDOW_START, SOME_WINDOW_END,
                settings=settings,
                http_client_of=lambda: http_client)))
        ) \
        .then(all_of(
            _the_source_said_it_could_not_be_read(),
            the_error_mentioned("STRIPE_BASE_URL"),
            _its_logged_chain_left_out(SOME_PASSWORD),
            _it_was_closed(http_client)
        ))


@pytest.mark.unit
def test_the_http_client_is_closed_when_the_listing_fails() -> None:
    Scenario() \
        .given(
            http_client := create_autospec(RequestsClient, instance=True),
            failing := _a_provider_failing_after(_a_reported_charge(of=DONT_CARE_AMOUNT))
        ) \
        .when(
            attempting(lambda: list(charges_between(
                SOME_SERVICE, SOME_WINDOW_START, SOME_WINDOW_END,
                settings=_settings_with(api_key=DONT_CARE_KEY),
                client_of=failing,
                http_client_of=lambda: http_client)))
        ) \
        .then(_it_was_closed(http_client))


@pytest.mark.unit
def test_the_sdk_is_handed_the_http_client_this_closes() -> None:
    # Closing a client the SDK never sent through would close nothing.
    Scenario() \
        .given(
            http_client := create_autospec(RequestsClient, instance=True),
            handed := Kept[object]()
        ) \
        .when(
            lambda: list(charges_between(
                SOME_SERVICE, SOME_WINDOW_START, SOME_WINDOW_END,
                settings=_settings_with(api_key=DONT_CARE_KEY),
                client_of=_a_provider_recording_its_http_client_into(handed),
                http_client_of=lambda: http_client))
        ) \
        .then(_the_sdk_was_handed(http_client, handed))


@pytest.mark.unit
def test_a_provider_that_does_not_answer_is_waited_for_ten_seconds() -> None:
    # A document being written waits on it, and a figure it can report as absent is
    # not worth the 80 seconds the SDK waits when nobody says otherwise.
    Scenario() \
        .given(
            handed := Kept[object]()
        ) \
        .when(
            lambda: list(charges_between(
                SOME_SERVICE, SOME_WINDOW_START, SOME_WINDOW_END,
                settings=_settings_with(api_key=DONT_CARE_KEY),
                client_of=_a_provider_recording_its_http_client_into(handed)))
        ) \
        .then(_a_request_sent_through_it_waits(handed, seconds=10.0))


@pytest.mark.unit
def test_the_sdk_s_own_lines_per_request_are_held_at_warning(
    caplog: pytest.LogCaptureFixture
) -> None:
    # It logs two at INFO for every request, and nobody reads them.
    # `caplog` puts the level back, whatever the adapter left it at.
    Scenario() \
        .given(
            calling(lambda: caplog.set_level(logging.DEBUG, logger=THE_SDK_S_LOGGER)),
            handed := Kept[object]()
        ) \
        .when(
            lambda: list(charges_between(
                SOME_SERVICE, SOME_WINDOW_START, SOME_WINDOW_END,
                settings=_settings_with(api_key=DONT_CARE_KEY),
                client_of=_a_provider_recording_its_http_client_into(handed)))
        ) \
        .then(_the_sdk_logs_from(logging.WARNING))


def _settings_with(api_key: str) -> StripeSettings:
    """The settings these tests hand the reader, built from values.

    Constructed directly rather than read, so that a unit test of what a
    listing means does not also depend on what the environment happens to
    hold. Where the provider is reached is the one
    field these never care about: the client is injected, so no address is
    ever dialled.
    """
    dont_care_base_url = ""

    return as_handed(StripeSettings)(stripe_api_key=api_key,
                                     stripe_base_url=dont_care_base_url)


def _drawn_whole_telling_services_apart(provider: Any) -> list[Charge]:
    return list(charges_between(
        SOME_SERVICE, SOME_WINDOW_START, SOME_WINDOW_END,
        settings=as_handed(StripeSettings)(stripe_api_key=DONT_CARE_KEY,
                                           stripe_service_key=SOME_SERVICE_KEY),
        client_of=provider,
        http_client_of=_an_http_client
    ))


def _an_http_client() -> Any:
    """An HTTP client nothing sends through: the provider is injected whole."""
    return create_autospec(RequestsClient, instance=True)


def _an_http_client_the_sdk_can_name() -> Any:
    """An HTTP client for the real SDK, which writes its name into a header before it
    looks at the address."""
    http_client = _an_http_client()
    http_client.name = RequestsClient.name

    return http_client


def _drop_after_one(listing: Iterator[Charge]) -> None:
    """One charge drawn, and the rest of the listing let go - as a caller that
    stopped early closes a generator."""
    if not isinstance(listing, Generator):
        raise AssertionError(
            f"Expected the listing to be drawn as it is read, and it came back as "
            f"[{listing!r}]."
        )

    next(listing)
    listing.close()


def _the_source_said_it_could_not_be_read() -> Assertion[Any]:
    def assertion(error: Any) -> bool:
        if not isinstance(error, RevenueSourceUnavailable):
            raise AssertionError(
                f"Expected the source to report that it could not be read, but "
                f"what came back was {error!r}."
            )

        return True

    return assertion


def _its_logged_chain_left_out(held: str) -> Assertion[Any]:
    """Asserts that the failure, logged with everything that caused it, holds no `held`."""
    def assertion(error: Any) -> bool:
        logged = "".join(traceback.format_exception(error)) if error is not None else ""

        if held in logged:
            raise AssertionError(f"Expected the logged failure to leave out [{held}], got {logged}")

        return True

    return assertion


def _it_was_closed(http_client: Any) -> Assertion[Any]:
    def assertion(dont_care: Any) -> bool:
        if http_client.close.call_count != 1:
            raise AssertionError(
                f"Expected the HTTP client to be closed once, and it was closed "
                f"[{http_client.close.call_count}] times."
            )

        return True

    return assertion


def _the_sdk_was_handed(expected: object, handed: Kept[object]) -> Assertion[Any]:
    def assertion(dont_care: Any) -> bool:
        if handed.only() is not expected:
            raise AssertionError(
                f"Expected the SDK's client to be built on the HTTP client this "
                f"closes, and it was built on [{handed.only()!r}]."
            )

        return True

    return assertion


def _the_sdk_logs_from(level: int) -> Assertion[Any]:
    def assertion(_: Any) -> bool:
        actual = logging.getLogger(THE_SDK_S_LOGGER).level

        if actual != level:
            raise AssertionError(
                f"Expected the SDK's logger to be set to [{logging.getLevelName(level)}], "
                f"got [{logging.getLevelName(actual)}]."
            )

        return True

    return assertion


def _a_request_sent_through_it_waits(handed: Kept[object], seconds: float) -> Assertion[Any]:
    """How long the HTTP client the SDK was handed waits for an answer, read off a
    request it sends: the client keeps the figure to itself, and hands it to the
    `requests` library it holds, stood in for here."""
    def assertion(_: Any) -> bool:
        http_client: Any = handed.only()
        session = Mock()
        http_client.requests = Mock(Session=Mock(return_value=session))
        http_client.request("get", "https://dont-care.test", headers={})
        waited = session.request.call_args.kwargs["timeout"]

        if waited != seconds:
            raise AssertionError(
                f"Expected a request to wait [{seconds}] seconds for an answer, and it "
                f"waits [{waited}]."
            )

        return True

    return assertion


def _as_money(minor_units: int) -> Decimal:
    return Decimal(minor_units) / MINOR_UNITS_IN_A_MAJOR_ONE


def _a_reported_charge(of: int,
                       status: str = SUCCEEDED,
                       refunded: int = NOTHING_REFUNDED,
                       currency: str = SOME_CURRENCY) -> Mapping[str, Any]:
    """One charge in the provider's own shape - minor units and a status word -
    written by the stand-in's own writer, so the two cannot spell one apart."""
    return a_charge_as_stripe_writes(status=status, currency=currency, amount=of,
                                     refunded=refunded)


def _a_provider_recording_what_it_is_asked_into(asked: Kept[Mapping[str, Any]]) -> Any:
    """A client factory answering an empty listing, keeping the parameters its
    listing was asked with."""
    def listing(*, params: Mapping[str, Any]) -> Any:
        asked.take(params)

        return Mock(auto_paging_iter=Mock(return_value=iter([])))

    return lambda *dont_care_args, **dont_care_kwargs: SimpleNamespace(
        v1=SimpleNamespace(charges=SimpleNamespace(list=listing))
    )


def _it_was_asked(expected: Mapping[str, Any],
                  asked: Kept[Mapping[str, Any]]) -> Assertion[Any]:
    def assertion(dont_care: Any) -> bool:
        if asked.only() != expected:
            raise AssertionError(
                f"Expected the listing to be asked {expected}, and it was asked "
                f"{asked.only()}."
            )

        return True

    return assertion


def _without(field: str) -> Mapping[str, Any]:
    """A charge otherwise well formed, with `field` left off."""
    return {name: value
            for name, value in _a_reported_charge(of=DONT_CARE_AMOUNT).items()
            if name != field}


def _a_provider_reporting(*reported: Mapping[str, Any]) -> Any:
    """A client factory whose listing answers exactly these charges.

    Stood in by hand rather than by `create_autospec`: what is stood in for is
    three chained attributes of the vendor's client and a page object yielding
    charges that answer `to_dict`, and a spec deep enough to reach that would
    be a second implementation of the SDK's object model. `to_dict` is what
    the SDK's own objects answer, which is why the charges here answer it too.
    """
    def pages() -> Iterator[Any]:
        for charge in reported:
            yield Mock(to_dict=Mock(return_value=dict(charge)))

    listing = Mock(auto_paging_iter=Mock(side_effect=pages))

    return lambda *dont_care_args, **dont_care_kwargs: SimpleNamespace(
        v1=SimpleNamespace(charges=Mock(list=Mock(return_value=listing)))
    )


def _a_provider_failing_after(*reported: Mapping[str, Any]) -> Any:
    """A client factory whose listing answers these charges and then fails, as
    the SDK fails fetching a page it could not reach."""
    def pages() -> Iterator[Any]:
        for charge in reported:
            yield Mock(to_dict=Mock(return_value=dict(charge)))

        raise _NextPageUnreachable("the next page could not be fetched")

    listing = Mock(auto_paging_iter=Mock(side_effect=pages))

    return lambda *dont_care_args, **dont_care_kwargs: SimpleNamespace(
        v1=SimpleNamespace(charges=Mock(list=Mock(return_value=listing)))
    )


class _NextPageUnreachable(APIConnectionError):
    """The vendor's own error for a page it could not reach, raised without its
    untyped constructor.

    `APIConnectionError.__init__` carries no annotations, so calling it from
    typed code is a mypy error rather than a style question. Calling the base's
    typed constructor and setting what this class adds keeps it a real Stripe
    error - which is what the adapter catches - without the untyped call.
    """

    def __init__(self, message: str) -> None:
        StripeError.__init__(self, message)
        self.should_retry = False


def _a_provider_recording_its_http_client_into(handed: Kept[object]) -> Any:
    """A client factory answering an empty listing, keeping the HTTP client it
    was built on."""
    listing = Mock(auto_paging_iter=Mock(return_value=iter([])))

    def client_of(*dont_care_args: Any, http_client: object, **dont_care_kwargs: Any) -> Any:
        handed.take(http_client)

        return SimpleNamespace(v1=SimpleNamespace(charges=Mock(list=Mock(return_value=listing))))

    return client_of


def _the_charge_at(position: int,
                   *, went_through: bool | None = None,
                   was_for: Decimal | None = None,
                   had_refunded: Decimal | None = None) -> Assertion[Any]:
    """One charge out of the listing, checked on whichever facts were named."""
    def assertion(charges: Any) -> bool:
        listing: list[Charge] = list(charges)

        if len(listing) <= position:
            raise AssertionError(
                f"Expected a charge at position [{position}], but the listing "
                f"held {len(listing)}."
            )

        charge = listing[position]

        if went_through is not None and charge.succeeded != went_through:
            raise AssertionError(
                f"Expected the charge at [{position}] to be read as "
                f"{'money that arrived' if went_through else 'money that did not'}, "
                f"but it came back as {charge!r}."
            )

        if was_for is not None and charge.amount != was_for:
            raise AssertionError(
                f"Expected the charge at [{position}] to be for [{was_for}], but "
                f"it came back as [{charge.amount}]."
            )

        if had_refunded is not None and charge.refunded != had_refunded:
            raise AssertionError(
                f"Expected [{had_refunded}] refunded off the charge at "
                f"[{position}], but it came back as [{charge.refunded}]."
            )

        return True

    return assertion


def _a_provider_reporting_as_it_is_drawn(*reported: Mapping[str, Any],
                                         drawn: Kept[Mapping[str, Any]]) -> Any:
    """A client whose listing yields one charge at a time, recording each.

    A generator rather than a list, which is what the SDK's own
    `auto_paging_iter` is: it fetches the next page only when asked. What the
    recording shows is how much of that the reader drew, and a reader that
    materialises the listing draws all of it however little the caller wanted.
    """
    def pages() -> Iterator[Any]:
        for charge in reported:
            drawn.take(charge)
            yield Mock(to_dict=Mock(return_value=dict(charge)))

    listing = Mock(auto_paging_iter=Mock(side_effect=pages))

    return lambda *dont_care_args, **dont_care_kwargs: SimpleNamespace(
        v1=SimpleNamespace(charges=Mock(list=Mock(return_value=listing)))
    )


def _drawing_one_charge_read(expected: int,
                             of: int,
                             from_the_provider: Kept[Mapping[str, Any]]) -> Assertion[Any]:
    """One charge taken off the listing, and what that cost at the provider.

    The listing is drawn here rather than in the `when`, because laziness is
    only observable across the draw: what is asserted is that taking one charge
    read one, and that the rest are still unread behind it.
    """
    def assertion(charges: Any) -> bool:
        if next(iter(charges), None) is None:
            raise AssertionError(
                f"Expected a charge to be drawn off a listing of [{of}], but it "
                f"was empty."
            )

        if len(from_the_provider.taken) != expected:
            raise AssertionError(
                f"Expected drawing one charge to read [{expected}] of [{of}] from "
                f"the provider, but it read [{len(from_the_provider.taken)}] - the "
                f"listing is materialised before the caller asks for any of it."
            )

        return True

    return assertion

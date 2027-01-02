"""The one place Stripe is known by name.

The provider is read through its own SDK rather than a hand-built request, so
what the demo exercises is what a real account would: the library's request
building, its paging, its object model. Aiming it is one setting - the seam
sits *below* the SDK, exactly as it does for the Anthropic client - which is
what makes the shop's own endpoint a stand-in rather than a second
implementation.

Nothing above this module imports `stripe`, and nothing above it sees a
`StripeError`: a provider that cannot be read leaves here as
`RevenueSourceUnavailable`, which is the vocabulary the rest of Argus answers in.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Iterable, Iterator, Mapping
from contextlib import closing
from datetime import datetime
from decimal import Decimal
from typing import Any, Final

from core import UNREADABLE, said_in_its_words, said_with_its_type, text_under
from stripe import HTTPClient, RequestsClient, StripeClient, StripeError

from revenue_source.port import Charge, RevenueSourceUnavailable
from revenue_source.stripe_settings import StripeSettings

# How a client is built. Injected rather than constructed outright so that a
# test can assert the case that matters most here - that a deployment holding
# no credential builds nothing at all - without a network, and without
# monkeypatching a name this module imported.
type ClientOf = Callable[..., StripeClient]

# How the HTTP client the SDK sends through is built: the one the SDK would
# build for itself, built here instead so that this module holds it and can
# close it. The SDK's client has no close of its own, and the HTTP client it
# builds keeps its connections open for a next request nothing here will make.
type HttpClientOf = Callable[[], HTTPClient]

# How long one request waits for an answer. Set because the SDK's own wait is 80
# seconds, while a postmortem is being written: a document that waits that long for
# a figure it can report as absent is worse than one without it.
_REQUEST_TIMEOUT_SECONDS: Final = 10.0

# The logger every module of the SDK writes under, by the SDK's own name for it.
_THE_SDK_S_LOGGER: Final = "stripe"

# Stripe's own query vocabulary. `created` bounds the window, and `gte`/`lte`
# make it inclusive at both ends - what a window between two instants means
# everywhere else in Argus.
CREATED: Final = "created"
AT_OR_AFTER: Final = "gte"
AT_OR_BEFORE: Final = "lte"
LIMIT: Final = "limit"

# How a charge is reported. `status` is the provider's word for whether the
# money arrived, and `succeeded` is the only one of its values that means it
# did - the rest (`failed`, `pending`) are money the shop does not have.
STATUS: Final = "status"
SUCCEEDED: Final = "succeeded"
CURRENCY: Final = "currency"
AMOUNT: Final = "amount"
AMOUNT_REFUNDED: Final = "amount_refunded"
# What whoever took a charge wrote on it, by keys of their own: the only place a
# charge can say which service it was taken by.
METADATA: Final = "metadata"

# Money is reported in the currency's minor unit: a hundredth - a cent, an agora, a
# penny - in every currency but those of the two lists below, which are Stripe's own.
MINOR_UNITS_IN_A_MAJOR_ONE: Final = Decimal(100)

# The currencies Stripe counts whole (docs.stripe.com/currencies, "Zero-decimal
# currencies"). ISK and UGX have no decimals either and are not here: Stripe still
# counts both in hundredths (the same page, "Special cases").
_COUNTED_WHOLE: Final = frozenset({
    "bif", "clp", "djf", "gnf", "jpy", "kmf", "krw", "mga", "pyg", "rwf", "vnd", "vuv",
    "xaf", "xof", "xpf"
})

# The currencies Stripe counts in thousandths. That page lists none of them; the
# amounts of docs.stripe.com/global-payouts/payout-methods show all five.
_COUNTED_IN_THOUSANDTHS: Final = frozenset({"bhd", "jod", "kwd", "omr", "tnd"})
_THOUSANDTHS_IN_A_MAJOR_UNIT: Final = Decimal(1000)

# The most charges to ask for at once. Stripe's own maximum; fewer would mean
# more round trips for the same window and no other difference.
A_FULL_PAGE: Final = 100

# The address the SDK sends API requests to. One of four the client accepts -
# the others are for Connect, file uploads and meter events, none of which this
# reads - and naming it here keeps the vendor's shape out of the settings.
_THE_API_ADDRESS: Final = "api"


def _an_http_client() -> HTTPClient:
    """The SDK's own HTTP client, waiting no longer than this module does.

    The SDK's logger is held at WARNING from here on, for the whole process: it
    logs two lines at INFO for every request, and nobody reads them.
    """
    logging.getLogger(_THE_SDK_S_LOGGER).setLevel(logging.WARNING)

    return RequestsClient(timeout=_REQUEST_TIMEOUT_SECONDS)


class StripeCharges:
    """The revenue port, answered by Stripe.

    `client_of` and `http_client_of` are where a test puts the SDK; left out, a listing is
    asked for over the network, through an HTTP client of its own that it closes.
    """

    def __init__(self,
                 settings: StripeSettings,
                 client_of: ClientOf = StripeClient,
                 http_client_of: HttpClientOf = _an_http_client) -> None:
        self._settings = settings
        self._client_of = client_of
        self._http_client_of = http_client_of

    def __call__(self,
                 service: str,
                 started_at: datetime,
                 ended_at: datetime,
                 /) -> Iterable[Charge]:
        """Every charge of `service`'s the provider recorded in the window, newest first:
        the ones that name it under the metadata key `stripe_service_key`, and every
        charge where that is empty. Told apart here, over the listing: Stripe's takes no
        filter by metadata.

        The provider's own order, not a choice made here: Stripe lists charges with
        the most recent first, and every consumer above sums the whole window, so
        the order is something to state rather than something to rely on. A reader
        that stopped early would be taking the newest and calling it the window.

        Paged to the end rather than to the first hundred: a busy shop's window
        would otherwise be reported as whatever fitted on one page, which is wrong
        in exactly the direction that makes an incident look cheap.

        Drawn rather than collected. The window is the incident's, and an onset an
        alert states can be a week old, so what has to be held at once is a whole
        shop's takings for a week - to produce one per-currency sum. Yielding
        leaves the size of the window a property of the read rather than of the
        reader. It does not reduce the round trips, and nothing here can: the page
        size is already the provider's maximum and the endpoint offers no
        aggregate, so a narrower answer would have to be a narrower question.

        Each charge leaves as a `Charge`, which is Argus's word for one and not
        Stripe's: the vendor's field names, its status vocabulary and its minor
        units all stop here, and what travels on is money with a currency and a
        fact about whether it arrived.

        Raises `RevenueSourceUnavailable` for anything the provider fails to answer, for
        a charge in a shape this cannot read, for a charge that succeeded and names no
        service where the key is set, and for a deployment holding no credential at all.
        The distinction the caller needs is between "there were no charges" and "nobody
        could say", and an exception is the only way a listing can say the second.
        """
        # Eager, both of them, and that is why the paging sits in a function of its
        # own: a generator defers its whole body to the first draw, and a caller
        # that never drew would neither be told the credential is missing nor be
        # stopped from having a client built under one nobody chose.
        if not self._settings.stripe_api_key:
            raise RevenueSourceUnavailable(
                "no payment credential is configured, so what the shop took cannot "
                "be read"
            )

        http_client = self._http_client_of()
        client = self._client_of(
            self._settings.stripe_api_key,
            base_addresses=(
                {_THE_API_ADDRESS: self._settings.stripe_base_url}
                if self._settings.stripe_base_url
                else None
            ),
            http_client=http_client
        )

        return _drawn_from(client, http_client, service, started_at, ended_at,
                           service_key=self._settings.stripe_service_key)


def _drawn_from(client: StripeClient,
                http_client: HTTPClient,
                service: str,
                started_at: datetime,
                ended_at: datetime,
                *,
                service_key: str) -> Iterator[Charge]:
    """The listing itself, one charge at a time, and the HTTP client closed
    once it is drawn to its end, fails, or is dropped.

    A failure mid-listing leaves here in the same vocabulary as one on the
    first page: the provider fetches the next page as it is asked for, so a
    window can be half-read and then unreadable, and the caller that is folding
    it has to hear about that as `RevenueSourceUnavailable` rather than as a vendor's
    error escaping from under a `for`. A charge this cannot read is the same
    predicament, and leaves the same way.

    Closed through `closing` rather than a call of its own: the SDK declares
    the HTTP client's `close` with no annotations. A listing never drawn never
    runs this body, the close included; the HTTP client opens nothing before
    its first request, so there is nothing then to close.
    """
    with closing(http_client):
        try:
            listing = client.v1.charges.list(
                params={
                    CREATED: {
                        AT_OR_AFTER: int(started_at.timestamp()),
                        AT_OR_BEFORE: int(ended_at.timestamp())
                    },
                    LIMIT: A_FULL_PAGE
                }
            )

            for charge in listing.auto_paging_iter():
                reported = charge.to_dict()

                if _is_of(service, reported, service_key):
                    yield _a_charge_read_from(reported)
        except StripeError as error:
            raise RevenueSourceUnavailable(
                f"the payment provider could not be read: {said_in_its_words(error)}"
            ) from error


def _is_of(service: str, reported: Mapping[str, Any], service_key: str) -> bool:
    """Whether a charge is one of `service`'s: every one where no key is set.

    Raises `RevenueSourceUnavailable` for a charge that succeeded and names no service.
    One that did not is money the shop does not have, whoever it was charged by, so
    it is left out and nothing depends on whose it was. Metadata is required as a
    charge's other fields are: Stripe writes it empty where nobody gave any.
    """
    if not service_key:
        return True

    try:
        named = reported[METADATA].get(service_key)
        succeeded = reported[STATUS] == SUCCEEDED
    except UNREADABLE as error:
        raise _unreadable(error) from error

    if not named and succeeded:
        raise RevenueSourceUnavailable(
            f"a charge that succeeded names no service under [{service_key}], the metadata "
            f"key STRIPE_SERVICE_KEY says one is named by, so whose takings it is cannot be "
            f"said"
        )

    return bool(named == service)


def _a_charge_read_from(reported: Mapping[str, Any]) -> Charge:
    """One charge, or `RevenueSourceUnavailable` where it is in a shape this cannot
    read.

    Its own function rather than a clause of the listing's `try`, so that only
    the reading of a charge is caught as a shape - never an error the caller
    throws into the listing while it is suspended at the `yield`.
    """
    try:
        return _as_a_charge(reported)
    except UNREADABLE as error:
        raise _unreadable(error) from error


def _unreadable(error: Exception) -> RevenueSourceUnavailable:
    return RevenueSourceUnavailable(
        f"the payment provider reported a charge in a shape this cannot "
        f"read: {said_with_its_type(error)}"
    )


def _as_a_charge(reported: Mapping[str, Any]) -> Charge:
    """One charge as Stripe reported it, read into Argus's own object.

    Every field required, none defaulted. Stripe reports each on every
    charge - a refund total of zero on a charge nobody refunded - so a listing
    that failed to say what a charge was for, in which currency, whether it
    arrived or what went back off it is not a charge with a gap in it: it is a
    listing nothing should be summed from. Read with a default, a missing
    status would be money that never arrived and a missing refund total
    nothing refunded - the silent zero refusing it here stops reaching the
    estimate.
    """
    currency = text_under(reported, CURRENCY)

    return Charge(
        succeeded=reported[STATUS] == SUCCEEDED,
        currency=currency,
        amount=_in_major_units(reported[AMOUNT], currency),
        refunded=_in_major_units(reported[AMOUNT_REFUNDED], currency)
    )


def _in_major_units(minor_units: Any, currency: str) -> Decimal:
    """What Stripe counts in `currency`'s minor unit, as money: 10500 `jpy` is 10,500
    yen and 1050 `usd` is 10.50 dollars."""
    counted = Decimal(int(minor_units))

    if currency in _COUNTED_WHOLE:
        return counted

    if currency in _COUNTED_IN_THOUSANDTHS:
        return counted / _THOUSANDTHS_IN_A_MAJOR_UNIT

    return counted / MINOR_UNITS_IN_A_MAJOR_ONE

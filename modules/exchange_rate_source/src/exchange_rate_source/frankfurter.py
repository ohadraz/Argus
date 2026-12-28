"""The one place a rate provider is known by name.

Frankfurter publishes the European Central Bank's daily reference rates: no
key, no account, and one request answers the whole table for a base currency -
thirty-odd rates in under a kilobyte. Asking per currency would be thirty
requests for the same answer.

The rates are the ECB's, which means they are published once on a working day
and do not move again. That is exactly the shape a cache wants, and the reason
the day a table was published is part of the table rather than a detail of the
request.

Nothing above this module imports `httpx2`, and nothing above it sees a
transport error: a provider that cannot be read leaves here as
`ExchangeRateSourceUnavailable`.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import date
from decimal import Decimal
from typing import Any, Final

import httpx2
from core import AdapterSettings, said_in_its_words, said_with_its_type
from incident_cost import PublishedRates

from exchange_rate_source.port import ExchangeRateSourceUnavailable


class FrankfurterSettings(AdapterSettings):
    """Where the day's rates are read from.

    One field, and unlike every other provider here it has a working default:
    Frankfurter publishes the European Central Bank's reference rates, needs no
    account and no key, and answers a whole table in one request - so a
    deployment that configures nothing still converts.
    """

    exchange_rate_base_url: str = "https://api.frankfurter.dev"


# How the request is made. Injected rather than called outright so a test can
# answer with a real `httpx2.Response` - the provider's own body, parsed by the
# same code that parses the live one - without a network and without
# monkeypatching a name this module imported.
type Asking = Callable[..., httpx2.Response]

# The provider's own query and response vocabulary.
BASE: Final = "base"
RATES: Final = "rates"
PUBLISHED_ON: Final = "date"

# The path that answers with the most recent working day's rates. Not a date of
# our own: asking for "today" on a Sunday answers nothing, where asking for the
# latest answers Friday's - which is what the ECB means by the current rate.
THE_LATEST_RATES: Final = "/v1/latest"

# What reading a body in a shape other than the one above raises: not JSON, a
# field missing, a value of another kind than the field holds, a rate that is no
# number. Each is `ExchangeRateSourceUnavailable` - never a raw error out of the middle of
# the reading, which every caller lets through to fail the whole write-up.
_A_SHAPE_THIS_CANNOT_READ: Final = (AttributeError, LookupError, TypeError, ValueError,
                                    ArithmeticError)

# Long enough for a provider having a slow morning, short enough that a
# postmortem is not held open by one. A table that does not arrive is not a
# failure to write the document: the rates held from an earlier day stand in.
_A_PATIENT_WAIT: Final = 10.0


def rates_published_for(base: str,
                        settings: FrankfurterSettings,
                        asking: Asking = httpx2.get) -> PublishedRates:
    """The most recent table the provider has, quoted against `base`.

    The whole table, because it is one request either way and a postmortem
    cannot know in advance which currencies a shop was paid in.

    Raises `ExchangeRateSourceUnavailable` for anything the provider fails to answer -
    unreachable, slow, or answering in a shape this does not recognise. The
    caller's fallback is an earlier day's rates, and it can only reach for
    them if this says plainly that today's could not be had.
    """

    try:
        answered = asking(
            f"{settings.exchange_rate_base_url}{THE_LATEST_RATES}",
            params={BASE: base.upper()},
            timeout=_A_PATIENT_WAIT
        )
        answered.raise_for_status()
    # `InvalidURL` too, since it is no `HTTPError`: a base URL the client
    # cannot parse is refused before anything is sent, and is as much a
    # provider that could not be read as one that did not answer. And `ValueError`,
    # for a host no name can be spelled as, which fails to encode only as it is
    # dialled.
    except (httpx2.HTTPError, httpx2.InvalidURL, ValueError) as error:
        raise ExchangeRateSourceUnavailable(
            f"the exchange rate provider could not be read: {_said_of(error)}"
        ) from error

    try:
        return _the_table_in(answered.json(), asked_for=base)
    except _A_SHAPE_THIS_CANNOT_READ as error:
        raise ExchangeRateSourceUnavailable(
            f"the exchange rate provider answered in a shape this cannot "
            f"read: {said_with_its_type(error)}"
        ) from error


def _said_of(error: BaseException) -> str:
    """A request that failed, as Frankfurter answered it - the status and the words for
    it - or in the failure's own words where there was no answer.

    The HTTP library's sentence for a status names the address again and sends a
    reader to a page about status codes.
    """
    if isinstance(error, httpx2.HTTPStatusError):
        answered = error.response

        return f"Frankfurter answered {answered.status_code} {answered.reason_phrase}".rstrip()

    return said_in_its_words(error)


def _the_table_in(answered: Any, asked_for: str) -> PublishedRates:
    """The provider's body, read as a table.

    The base comes back as it was asked for rather than as the provider spells
    it: everything above this reads currencies in the payment provider's
    lower case, and a table keyed one way holding a base named the other is a
    conversion that silently finds no rate.

    Whatever a body in another shape raises here - a field missing, a value of
    another kind, a rate that is no number - is the caller's to say as a
    provider answering what this does not know, which is the same predicament
    as one that did not answer.
    """
    return PublishedRates(
        base=asked_for.lower(),
        on=date.fromisoformat(answered[PUBLISHED_ON]),
        per_unit={
            currency.lower(): Decimal(str(rate))
            for currency, rate in answered[RATES].items()
        }
    )

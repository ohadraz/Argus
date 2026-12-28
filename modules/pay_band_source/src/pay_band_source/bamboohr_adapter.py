"""The one place the HR system is known by name.

Everything the vendor decides lives here: what the endpoint is called, how it
authenticates, what its fields are spelled, and which direction it answers in.
What leaves is Argus's own - a title against a band - so nothing above this
module changes when the HR system does, and nothing above it sees a transport
error: a source that cannot be read leaves as `PayBandSourceUnavailable`.

The provider answers levels carrying their titles - "this rung is worth this
much, and these titles sit on it" - and every caller wants that sentence the
other way round. Inverting it is part of reading the vendor, so it happens
here. So is turning a level paid by the hour into a year's worth, which is what
the port promises of every band.

One fetch, because the endpoint takes no parameters and cannot be asked about a
single title. A lookup per title would be this same call, made once per
responder, answering the same thing every time.

Plain HTTP through `httpx2` rather than the vendor's SDK, unlike the on-call and
revenue adapters. What is read is one unparameterised GET returning one
document, so an SDK would contribute a credential header and nothing else - and
its bindings are not documented anywhere this repo can check them, which is a
poor reason to guess at method names in production code. If this ever reads a
second resource, that trade turns the other way.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from decimal import Decimal
from typing import Any, Final

import httpx2
from core import said_in_its_words, said_with_its_type

from pay_band_source.bamboohr_settings import BambooHrSettings
from pay_band_source.port import (
    PayBand,
    PayBandsByTitle,
    PayBandSourceUnavailable,
)

# How the request is made. Injected rather than called outright so a test can
# answer it without a network, and without monkeypatching a name this module
# imported. The seam sits at the request rather than at the shape of the
# answer: what comes back is a real `httpx2.Response`, so the parsing under test
# is the parsing a live call would get.
type AskHrSource = Callable[..., httpx2.Response]

# The resource this reads. A path rather than a URL: the client joins it to
# whichever base address it was built with, which is the whole point of aiming
# that address at the demo.
#
# The published bands. The provider answers `/job-titles` under this too, and that
# is its setup wizard's: the draft, wherever somebody has one open, with each
# figure wrapped in an object.
THE_PAY_BANDS: Final = "/api/v1/pay-grades-and-bands"

# BambooHR authenticates an API key as the username of a basic-auth pair, with
# any password at all. The password is not a secret and is not read - it is
# there because the scheme requires a second field.
_ANY_PASSWORD: Final = "x"

# The provider's own wire vocabulary. A typo in one of these is a title that
# silently has no band rather than an error, which is why they are named once
# and read nowhere else.
GROUPS: Final = "groups"
LEVELS: Final = "levels"
JOB_TITLES: Final = "jobTitles"
JOB_TITLE: Final = "jobTitle"
MINIMUM: Final = "min"
MIDPOINT: Final = "mid"
MAXIMUM: Final = "max"
CURRENCY_CODE: Final = "currencyCode"
COMPENSATION_TYPE: Final = "compensationType"
# What a level's figures are paid by - the two the provider publishes.
SALARY: Final = "Salary"
HOURLY: Final = "Hourly"

# What reading an answer in a shape other than the one above raises: a body that is
# no JSON, a field missing, a value of another kind than the field holds, a figure that is no
# number. Each is the source answering something this cannot read, which is
# `PayBandSourceUnavailable` - never a raw error out of the middle of the reading,
# which every caller lets through to fail the whole write-up.
_A_SHAPE_THIS_CANNOT_READ: Final = (AttributeError, LookupError, TypeError, ValueError,
                                    ArithmeticError)


def pay_bands(settings: BambooHrSettings,
              *,
              working_hours_a_year: float,
              asking: AskHrSource = httpx2.get) -> PayBandsByTitle:
    """Every job title the HR source prices, against its own level's band.

    Raises `PayBandSourceUnavailable` for anything the source fails to answer, and
    for a deployment holding no credential at all. The distinction the caller
    needs is between "no bands are configured" and "nobody could say", and an
    exception is the only way a reading can say the second.

    `working_hours_a_year` turns a level paid by the hour into a year's worth. It
    has to be the figure the caller divides a band by, and then what an hour of
    such a title costs is exactly what the source says it is.

    A level nobody filled in - a figure or the currency null - has no band, which
    costs its own titles theirs and no other's. A level paid by neither a salary
    nor the hour has one that cannot be read, and that is the source's answer
    unread, as a figure left off a level is: its titles do have a band, so to
    leave them out would say something untrue.

    A title appearing on two levels takes the first that states a band. That is a
    misconfiguration at the source rather than something to resolve here, and
    picking silently beats raising: an incident's cost should not fail on a
    duplicate that does not involve its responders.
    """

    if not settings.hr_api_key:
        raise PayBandSourceUnavailable(
            "no HR credential is configured, so what a title is worth cannot "
            "be read"
        )

    answered = _asked(settings, asking)

    try:
        return _as_bands_by_title(answered.json(), working_hours_a_year)
    except _A_SHAPE_THIS_CANNOT_READ as error:
        raise PayBandSourceUnavailable(
            f"the HR source answered in a shape this cannot read: "
            f"{said_with_its_type(error)}"
        ) from error


def _asked(settings: BambooHrSettings, asking: AskHrSource) -> httpx2.Response:
    """The source's answer, not yet read."""
    try:
        answer = asking(f"{settings.hr_base_url}{THE_PAY_BANDS}",
                        auth=(settings.hr_api_key, _ANY_PASSWORD),
                        timeout=settings.hr_timeout_seconds)

        return answer.raise_for_status()
    # `InvalidURL` too, since it is neither an `HTTPError` nor a `ValueError`:
    # a base URL the client cannot parse is refused before anything is sent. And
    # `ValueError`, for a host no name can be spelled as, which fails to encode
    # only as it is dialled.
    except (httpx2.HTTPError, httpx2.InvalidURL, ValueError) as error:
        raise PayBandSourceUnavailable(
            f"the HR source could not be read: {_said_of(error)}"
        ) from error


def _said_of(error: BaseException) -> str:
    """A request that failed, as BambooHR answered it - the status and the words for
    it - or in the failure's own words where there was no answer.

    The HTTP library's sentence for a status names the address again and sends a
    reader to a page about status codes.
    """
    if isinstance(error, httpx2.HTTPStatusError):
        answered = error.response

        return f"BambooHR answered {answered.status_code} {answered.reason_phrase}".rstrip()

    return said_in_its_words(error)


def _as_bands_by_title(document: Any, working_hours_a_year: float) -> PayBandsByTitle:
    """Each title against the band of the first level that states one for it.

    Kept rather than overwritten: a title met again on a later level is the
    misconfiguration `pay_bands` names, and the first band stands.

    A list the provider left off - the groups, a group's levels, a level's titles -
    raises `KeyError`. The provider says of none of them that it may be left off,
    and a missing one read as empty would say its titles have no band.
    """
    # How many of what each kind of level is paid by there are in a year.
    in_a_year = {SALARY: Decimal(1), HOURLY: Decimal(str(working_hours_a_year))}
    bands: dict[str, PayBand] = {}

    for group in document[GROUPS]:
        for level in group[LEVELS]:
            unpriced = [title for title in _titles_on(level) if title not in bands]
            band = _a_band(level, in_a_year) if unpriced else None

            if band is not None:
                bands.update(dict.fromkeys(unpriced, band))

    return bands


def _titles_on(level: dict[str, Any]) -> list[str]:
    return [
        title[JOB_TITLE]
        for title in level[JOB_TITLES]
        if title.get(JOB_TITLE)
    ]


def _a_band(level: dict[str, Any], in_a_year: Mapping[str, Decimal]) -> PayBand | None:
    """One level's band, for a year, or `None` for a level nobody filled in.
    `in_a_year` is how many of what a level is paid by a year holds, by the
    provider's word for it.

    Its currency is spelled as Argus spells one: lower case, as the reporting
    currency and every rate table are. The provider writes "USD", and compared
    as written, a band in the reporting currency would read as a foreign one
    with no rate to convert it at."""
    minimum, midpoint, maximum = level[MINIMUM], level[MIDPOINT], level[MAXIMUM]
    currency = level[CURRENCY_CODE]

    if None in (minimum, midpoint, maximum, currency):
        return None

    a_year = in_a_year[level[COMPENSATION_TYPE]]

    return PayBand(
        minimum=Decimal(str(minimum)) * a_year,
        midpoint=Decimal(str(midpoint)) * a_year,
        maximum=Decimal(str(maximum)) * a_year,
        currency=currency.lower()
    )

"""Reading the HR source - one fetch of every level, inverted into titles.

The endpoint takes no parameters and answers levels carrying their titles, so
turning that into "what is this title worth" is this module's whole job. It is
also the reason nothing here asks about a person: a band belongs to a level,
and a level is a rung, not a payroll record.

What is injected is the fetch, so the shape being read is the provider's own
and only the answer is written.
"""

from __future__ import annotations

import json
from base64 import b64decode
from collections.abc import Callable
from decimal import Decimal
from typing import Any

import httpx2
import pytest
from argus_testkit import (
    Assertion,
    Scenario,
    a_factory_that_must_not_be_called,
    all_of,
    as_handed,
    attempting,
    nothing_was_collected,
    on_a_small_stack,
    the_error_left_out,
    the_error_mentioned,
    the_logged_error_left_out,
)
from argus_testkit.collecting import Kept
from bamboohr_double import (
    HOURLY,
    SALARY,
    a_document_as_bamboohr_writes,
    a_level_as_bamboohr_writes,
)
from pay_band_source import PayBand
from pay_band_source.bamboohr_adapter import (
    COMPENSATION_TYPE,
    CURRENCY_CODE,
    GROUPS,
    JOB_TITLES,
    MAXIMUM,
    MIDPOINT,
    MINIMUM,
    BambooHr,
)
from pay_band_source.bamboohr_settings import BambooHrSettings
from pay_band_source.port import PayBandsByTitle, PayBandSourceUnavailable

from pay_band_source_test.framework.bamboohr_in_process import Answers, a_level_paying

SOME_TITLE = "Junior Kuki"
SOME_OTHER_TITLE_ON_THE_SAME_LEVEL = "Senior Kuki"
SOME_OTHER_TITLE = "Junior Buki"
SOME_TITLE_NOBODY_ASSIGNED = "Senior Buki"

# A currency as Argus spells one, lower case as the rate source keys its table;
# the provider writes the same code upper case (`_a_level`).
SOME_CURRENCY = "usd"
# A currency as ISO 4217 numbers one, which is not how the provider writes it.
SOME_NUMERIC_CURRENCY_CODE = 840
SOME_UNKNOWN_COMPENSATION_TYPE = "Commission"
SOME_KEY = "some-hr-key"
SOME_BAND = PayBand(minimum=Decimal(150_000), midpoint=Decimal(175_000),
                    maximum=Decimal(200_000), currency=SOME_CURRENCY)

DONT_CARE_URL = "http://hr.example"
DONT_CARE_WORKING_YEAR = 2_080.0

# A host with an empty label, which no name can be spelled as: the client takes the
# URL, and fails to encode the host only as it dials.
A_BASE_URL_WHOSE_HOST_CANNOT_BE_SPELLED = "http://hr..invalid"


@pytest.mark.unit
def test_a_title_carries_the_band_of_the_level_it_is_assigned_to() -> None:
    # The inversion this module exists for. The provider says "this level is
    # worth this much, and these titles sit on it"; everything above wants the
    # sentence the other way round.
    some_minimum_pay_band = Decimal(150_000)
    some_midpoint_pay_band = Decimal(175_000)
    some_maximum_pay_band = Decimal(200_000)
    some_other_minimum_pay_band = Decimal(190_000)
    some_other_midpoint_pay_band = Decimal(220_000)
    some_other_maximum_pay_band = Decimal(250_000)

    Scenario() \
        .given(
            some_band := _a_pay_band(some_minimum_pay_band, some_midpoint_pay_band,
                                     some_maximum_pay_band),
            some_other_band := _a_pay_band(some_other_minimum_pay_band,
                                           some_other_midpoint_pay_band,
                                           some_other_maximum_pay_band),
            a_source_answering := _a_source_answering(_a_group(
                _a_level(some_band, SOME_TITLE, SOME_OTHER_TITLE_ON_THE_SAME_LEVEL),
                _a_level(some_other_band, SOME_OTHER_TITLE)
            ))
        ) \
        .when(
            lambda: BambooHr(
                _settings_with(SOME_KEY),
                transport=httpx2.MockTransport(a_source_answering),
                working_hours_a_year=DONT_CARE_WORKING_YEAR
            )()
        ) \
        .then(all_of(
            _the_band_for(SOME_TITLE, is_=some_band),
            _the_band_for(SOME_OTHER_TITLE, is_=some_other_band)
        ))


@pytest.mark.unit
def test_every_title_on_a_level_carries_that_level_s_band() -> None:
    # A level lists more than one title, and each of them is worth the level.
    # Reading only the first is the bug this exists to catch, because it fails
    # silently: the titles that survive are priced correctly.
    some_minimum_pay_band = Decimal(150_000)
    some_midpoint_pay_band = Decimal(175_000)
    some_maximum_pay_band = Decimal(200_000)

    Scenario() \
        .given(
            some_band := _a_pay_band(some_minimum_pay_band, some_midpoint_pay_band,
                                     some_maximum_pay_band),
            a_source_answering := _a_source_answering(_a_group(
                _a_level(some_band, SOME_TITLE, SOME_OTHER_TITLE_ON_THE_SAME_LEVEL)
            ))
        ) \
        .when(
            lambda: BambooHr(
                _settings_with(SOME_KEY),
                transport=httpx2.MockTransport(a_source_answering),
                working_hours_a_year=DONT_CARE_WORKING_YEAR
            )()
        ) \
        .then(all_of(
            _the_band_for(SOME_TITLE, is_=some_band),
            _the_band_for(SOME_OTHER_TITLE_ON_THE_SAME_LEVEL, is_=some_band)
        ))


@pytest.mark.unit
def test_a_title_on_two_levels_carries_the_band_of_the_first_the_source_lists() -> None:
    # A misconfiguration at the source, and one an incident's cost should not
    # fail on: the level listed first is taken, every time, rather than
    # whichever the inversion happened to meet last.
    some_minimum_pay_band = Decimal(150_000)
    some_midpoint_pay_band = Decimal(175_000)
    some_maximum_pay_band = Decimal(200_000)
    some_other_minimum_pay_band = Decimal(190_000)
    some_other_midpoint_pay_band = Decimal(220_000)
    some_other_maximum_pay_band = Decimal(250_000)

    Scenario() \
        .given(
            the_first_band := _a_pay_band(some_minimum_pay_band, some_midpoint_pay_band,
                                          some_maximum_pay_band),
            the_second_band := _a_pay_band(some_other_minimum_pay_band,
                                           some_other_midpoint_pay_band,
                                           some_other_maximum_pay_band),
            a_source_answering := _a_source_answering(_a_group(
                _a_level(the_first_band, SOME_TITLE),
                _a_level(the_second_band, SOME_TITLE)
            ))
        ) \
        .when(
            lambda: BambooHr(
                _settings_with(SOME_KEY),
                transport=httpx2.MockTransport(a_source_answering),
                working_hours_a_year=DONT_CARE_WORKING_YEAR
            )()
        ) \
        .then(
            _the_band_for(SOME_TITLE, is_=the_first_band)
        )


@pytest.mark.unit
def test_a_band_s_currency_is_spelled_as_argus_spells_one() -> None:
    # The provider writes "USD"; the reporting currency and every rate table
    # Argus holds write "usd". Compared as written, a band in the reporting
    # currency would read as a foreign one, with no rate to convert it at.
    dont_care_minimum_pay_band = Decimal(150_000)
    dont_care_midpoint_pay_band = Decimal(175_000)
    dont_care_maximum_pay_band = Decimal(200_000)

    Scenario() \
        .given(
            some_band := _a_pay_band(dont_care_minimum_pay_band, dont_care_midpoint_pay_band,
                                     dont_care_maximum_pay_band),
            a_source_answering := _a_source_answering(_a_group(_a_level(some_band, SOME_TITLE)))
        ) \
        .when(
            lambda: BambooHr(
                _settings_with(SOME_KEY),
                transport=httpx2.MockTransport(a_source_answering),
                working_hours_a_year=DONT_CARE_WORKING_YEAR
            )()
        ) \
        .then(
            _the_band_for(SOME_TITLE, is_=some_band)
        )


@pytest.mark.unit
def test_a_title_no_level_lists_has_no_band() -> None:
    # Absent, not zero and not somebody else's band. A title nobody assigned to
    # a level is a gap in the HR configuration, and the only honest answer is
    # that this source cannot price it.
    dont_care_minimum_pay_band = Decimal(150_000)
    dont_care_midpoint_pay_band = Decimal(175_000)
    dont_care_maximum_pay_band = Decimal(200_000)

    Scenario() \
        .given(
            a_source_answering := _a_source_answering(_a_group(_a_level(
                _a_pay_band(dont_care_minimum_pay_band, dont_care_midpoint_pay_band,
                            dont_care_maximum_pay_band),
                SOME_TITLE
            )))
        ) \
        .when(
            lambda: BambooHr(
                _settings_with(SOME_KEY),
                transport=httpx2.MockTransport(a_source_answering),
                working_hours_a_year=DONT_CARE_WORKING_YEAR
            )()
        ) \
        .then(all_of(
            _no_band_was_priced_for(SOME_TITLE_NOBODY_ASSIGNED)
        ))


@pytest.mark.unit
@pytest.mark.parametrize("field", [MINIMUM, MIDPOINT, MAXIMUM, CURRENCY_CODE])
def test_a_level_nobody_filled_in_costs_only_its_own_titles(field: str) -> None:
    # The provider answers null for a figure or a currency nobody entered. That
    # is a level with no band, and no reason to price nobody else's time.
    Scenario() \
        .given(
            a_source_answering := _a_source_answering(_a_group(
                {**_a_level(SOME_BAND, SOME_TITLE), field: None},
                _a_level(SOME_BAND, SOME_OTHER_TITLE)
            ))
        ) \
        .when(
            lambda: BambooHr(
                _settings_with(SOME_KEY),
                transport=httpx2.MockTransport(a_source_answering),
                working_hours_a_year=DONT_CARE_WORKING_YEAR
            )()
        ) \
        .then(all_of(
            _no_band_was_priced_for(SOME_TITLE),
            _the_band_for(SOME_OTHER_TITLE, is_=SOME_BAND)
        ))


@pytest.mark.unit
def test_a_title_on_a_level_nobody_filled_in_carries_the_band_of_the_next_one_listing_it() -> None:
    # The first level that states a band for the title, rather than the first
    # to name it: the second level's band is what the source publishes for it.
    Scenario() \
        .given(
            a_source_answering := _a_source_answering(_a_group(
                {**_a_level(SOME_BAND, SOME_TITLE), MIDPOINT: None},
                _a_level(SOME_BAND, SOME_TITLE)
            ))
        ) \
        .when(
            lambda: BambooHr(
                _settings_with(SOME_KEY),
                transport=httpx2.MockTransport(a_source_answering),
                working_hours_a_year=DONT_CARE_WORKING_YEAR
            )()
        ) \
        .then(
            _the_band_for(SOME_TITLE, is_=SOME_BAND)
        )


@pytest.mark.unit
def test_a_level_paid_by_the_hour_is_worth_the_hours_of_a_working_year() -> None:
    # Every band leaves here as what a year is worth, and the provider states
    # this one by the hour. Beside it, a salary is a year's worth already.
    some_working_year = 1_800.0
    some_minimum_an_hour = Decimal(40)
    some_midpoint_an_hour = Decimal("50.25")
    some_maximum_an_hour = Decimal(60)

    Scenario() \
        .given(
            an_hourly_band := _a_pay_band(some_minimum_an_hour, some_midpoint_an_hour,
                                          some_maximum_an_hour),
            a_source_answering := _a_source_answering(_a_group(
                _a_level(an_hourly_band, SOME_TITLE, compensation_type=HOURLY),
                _a_level(SOME_BAND, SOME_OTHER_TITLE, compensation_type=SALARY)
            ))
        ) \
        .when(
            lambda: BambooHr(
                _settings_with(SOME_KEY),
                transport=httpx2.MockTransport(a_source_answering),
                working_hours_a_year=some_working_year
            )()
        ) \
        .then(all_of(
            _the_band_for(SOME_TITLE, is_=_a_pay_band(
                some_minimum_an_hour * Decimal(some_working_year),
                some_midpoint_an_hour * Decimal(some_working_year),
                some_maximum_an_hour * Decimal(some_working_year)
            )),
            _the_band_for(SOME_OTHER_TITLE, is_=SOME_BAND)
        ))


@pytest.mark.unit
def test_without_a_credential_the_source_is_never_asked() -> None:
    # Two things, and the second is the one that matters. Reporting "could not
    # be read" keeps the minutes unpriced rather than free; not asking at all
    # is what stops an unconfigured deployment authenticating as nobody against
    # whatever address it happens to hold.
    Scenario() \
        .given(
            settings_without_a_key := _settings_with(""),
            the_source_was_asked := Kept[bool]()
        ) \
        .when(
            attempting(lambda: BambooHr(
                settings_without_a_key,
                transport=httpx2.MockTransport(a_factory_that_must_not_be_called(the_source_was_asked)),
                working_hours_a_year=DONT_CARE_WORKING_YEAR
            )())
        ) \
        .then(all_of(
            _the_source_said_it_could_not_be_read(),
            nothing_was_collected(the_source_was_asked)
        ))


@pytest.mark.unit
def test_a_source_that_prices_nothing_is_not_a_source_that_could_not_be_read() -> None:
    # The distinction the whole port exists for. An organisation that has
    # configured no bands prices nothing, and that is a fact about it; a source
    # that refused to answer is not a fact about anything, and reporting the
    # two the same way would publish "this response cost nothing" out of an
    # outage in Argus's own dependencies.
    Scenario() \
        .given(a_source_answering_nothing := _a_source_answering(_a_group())) \
        .when(
            lambda: BambooHr(
                _settings_with(SOME_KEY),
                transport=httpx2.MockTransport(a_source_answering_nothing),
                working_hours_a_year=DONT_CARE_WORKING_YEAR
            )()
        ) \
        .then(all_of(
            _nothing_was_priced()
        ))

    Scenario() \
        .when(
            attempting(lambda: BambooHr(
                _settings_with(SOME_KEY),
                transport=httpx2.MockTransport(_a_source_that_cannot_be_read()),
                working_hours_a_year=DONT_CARE_WORKING_YEAR
            )())
        ) \
        .then(all_of(
            _the_source_said_it_could_not_be_read(),
            the_error_mentioned("could not be read: nothing is listening")
        ))


@pytest.mark.unit
def test_an_error_status_is_said_as_bamboohr_answered_it() -> None:
    # The HTTP library's own sentence names an address and sends a reader to a
    # page about status codes.
    Scenario() \
        .given(failing := _a_source_answering_an_error()) \
        .when(
            attempting(lambda: BambooHr(
                _settings_with(SOME_KEY),
                transport=httpx2.MockTransport(failing),
                working_hours_a_year=DONT_CARE_WORKING_YEAR
            )())
        ) \
        .then(all_of(
            _the_source_said_it_could_not_be_read(),
            the_error_mentioned("could not be read: BambooHR answered 500 Internal Server Error"),
            the_error_left_out("for url")
        ))


@pytest.mark.unit
def test_an_error_status_is_logged_without_the_password_in_the_source_s_address() -> None:
    some_password = "kuki-password"

    Scenario() \
        .when(
            attempting(lambda: BambooHr(
                _settings_with(
                    SOME_KEY, base_url=f"http://bobi:{some_password}@people.invalid"
                ),
                transport=httpx2.MockTransport(lambda dont_care: httpx2.Response(401)),
                working_hours_a_year=DONT_CARE_WORKING_YEAR
            )())
        ) \
        .then(all_of(
            _the_source_said_it_could_not_be_read(),
            the_logged_error_left_out(some_password)
        ))


@pytest.mark.unit
def test_a_base_url_whose_host_cannot_be_spelled_is_a_source_that_could_not_be_read() -> None:
    # A deployment's typo, refused by the client before anything is asked - and
    # still a source nothing could be read from, so the minutes stay unpriced
    # rather than the whole write-up failing on it. A key is configured, so the
    # source is really asked.
    Scenario() \
        .given(
            settings := _settings_with(SOME_KEY,
                                       base_url=A_BASE_URL_WHOSE_HOST_CANNOT_BE_SPELLED)
        ) \
        .when(
            attempting(lambda: BambooHr(settings, working_hours_a_year=DONT_CARE_WORKING_YEAR)())
        ) \
        .then(
            _the_source_said_it_could_not_be_read()
        )


@pytest.mark.unit
@pytest.mark.parametrize("answer", [
    # Each a callable, since the builders it is written with are defined below.
    pytest.param(lambda: b"not json", id="not-json"),
    # Lists inside lists, past what the parser follows, which it says by no `ValueError`.
    pytest.param(lambda: b"[" * 100_000, id="nested-too-deep-to-parse"),
    pytest.param(lambda: _as_json(["some", "list"]), id="a-list"),
    pytest.param(lambda: _as_json({GROUPS: "some text"}), id="groups-not-a-list-of-objects"),
    # BambooHR says of none of the three lists that it may be left off. Read as
    # empty, a missing one would say its titles have no band.
    pytest.param(lambda: _as_json({}), id="no-groups"),
    pytest.param(lambda: _as_json({GROUPS: [{}]}), id="a-group-with-no-levels"),
    pytest.param(lambda: _as_json(_a_group(_a_level_with(JOB_TITLES, removed=True))),
                 id="a-level-with-no-titles"),
    pytest.param(lambda: _as_json(_a_group(_a_level_with(MINIMUM, removed=True))),
                 id="a-level-missing-a-figure"),
    pytest.param(lambda: _as_json(_a_group(_a_level_with(MIDPOINT, "some text"))),
                 id="a-figure-that-is-no-number"),
    pytest.param(lambda: _as_json(_a_group(
        _a_level_with(CURRENCY_CODE, SOME_NUMERIC_CURRENCY_CODE))),
                 id="a-currency-that-is-not-text"),
    pytest.param(lambda: _as_json(_a_group(_a_level_with(COMPENSATION_TYPE, removed=True))),
                 id="a-level-not-saying-what-it-is-paid-by"),
    pytest.param(lambda: _as_json(_a_group(
        _a_level_with(COMPENSATION_TYPE, SOME_UNKNOWN_COMPENSATION_TYPE))),
                 id="a-level-paid-by-neither-a-salary-nor-the-hour")
])
def test_an_answer_in_a_shape_this_cannot_read_is_a_source_that_could_not_be_read(
    answer: Callable[[], bytes]
) -> None:
    # Not a raw error out of the middle of the reading: everything above
    # catches `PayBandSourceUnavailable` and writes the document without the
    # figure, and anything else fails the whole write-up over one source's
    # answer.
    Scenario() \
        .given(a_source := _a_source_answering_bytes(answer())) \
        .when(
            attempting(on_a_small_stack(
                lambda: BambooHr(
                    _settings_with(SOME_KEY),
                    transport=httpx2.MockTransport(a_source),
                    working_hours_a_year=DONT_CARE_WORKING_YEAR
                )()
            ))
        ) \
        .then(
            _the_source_said_it_could_not_be_read()
        )


@pytest.mark.unit
def test_an_answer_that_is_not_json_is_said_to_be_in_a_shape_this_cannot_read() -> None:
    # A login page answered 200. The source was reached; what it said is no
    # document of its.
    Scenario() \
        .given(a_source := _a_source_answering_bytes(b"<html>login</html>")) \
        .when(
            attempting(lambda: BambooHr(
                _settings_with(SOME_KEY),
                transport=httpx2.MockTransport(a_source),
                working_hours_a_year=DONT_CARE_WORKING_YEAR
            )())
        ) \
        .then(all_of(
            _the_source_said_it_could_not_be_read(),
            the_error_mentioned("answered in a shape this cannot read: JSONDecodeError:")
        ))


@pytest.mark.unit
def test_an_answer_that_is_not_utf_8_is_unreadable_without_the_bands_it_held() -> None:
    # What people are paid, and the failure is logged. By its `repr`, a failed
    # decoding holds every byte it was given.
    some_held_band = "123456.78"
    some_answer = f'{{"minimum": "{some_held_band}'.encode() + b'\xff"}'

    Scenario() \
        .given(a_source := _a_source_answering_bytes(some_answer)) \
        .when(
            attempting(lambda: BambooHr(
                _settings_with(SOME_KEY),
                transport=httpx2.MockTransport(a_source),
                working_hours_a_year=DONT_CARE_WORKING_YEAR
            )())
        ) \
        .then(all_of(
            _the_source_said_it_could_not_be_read(),
            the_error_mentioned("UnicodeDecodeError:"),
            the_error_left_out(some_held_band)
        ))


@pytest.mark.unit
def test_the_bands_are_asked_for_at_the_providers_own_path_with_the_key() -> None:
    # What the seam swallows everywhere else in this file. A wrong path or a
    # key sent as something other than the basic-auth username fails only
    # against a real account - every test here would pass, because the fake
    # answers whatever it is asked.
    Scenario() \
        .given(
            a_request := Kept[httpx2.Request](),
            a_source := _a_source_recording_the_request_into(a_request)
        ) \
        .when(
            lambda: BambooHr(
                _settings_with(SOME_KEY),
                transport=httpx2.MockTransport(a_source),
                working_hours_a_year=DONT_CARE_WORKING_YEAR
            )()
        ) \
        .then(all_of(
            _the_url_asked_for_was(f"{DONT_CARE_URL}/api/v1/pay-grades-and-bands", a_request),
            _the_key_was_sent_as_the_username(SOME_KEY, a_request)
        ))


@pytest.mark.unit
def test_a_source_that_was_closed_is_asked_nothing_more() -> None:
    # Closed as the process that opened it ends, and its connections with it.
    asked = Kept[httpx2.Request]()
    bands = BambooHr(
        _settings_with(SOME_KEY),
        transport=httpx2.MockTransport(_a_source_recording_the_request_into(asked)),
        working_hours_a_year=DONT_CARE_WORKING_YEAR
    )
    bands.close()

    Scenario() \
        .given(bands) \
        .when(attempting(bands)) \
        .then(nothing_was_collected(asked))


def _a_pay_band(minimum: Decimal,
                midpoint: Decimal,
                maximum: Decimal,
                currency: str = SOME_CURRENCY) -> PayBand:
    """A band as Argus holds it - three figures and what they are in."""
    return PayBand(
        minimum=Decimal(minimum),
        midpoint=Decimal(midpoint),
        maximum=Decimal(maximum),
        currency=currency
    )


def _a_level(band: PayBand, *titles: str, compensation_type: str = SALARY) -> dict[str, Any]:
    """One level in the provider's own shape, written by the double's writer,
    which spells the provider's words itself."""
    return a_level_as_bamboohr_writes(
        a_level_paying(band, *titles, compensation_type=compensation_type))


def _a_group(*levels: dict[str, Any]) -> dict[str, Any]:
    """The provider's document holding one group of these levels, written by the
    double's own writer."""
    return a_document_as_bamboohr_writes(levels)


def _a_level_with(field: str, value: Any = None, *, removed: bool = False) -> dict[str, Any]:
    """A level otherwise well formed, with one field set to `value` - or,
    `removed`, left off."""
    dont_care_minimum_pay_band = Decimal(150_000)
    dont_care_midpoint_pay_band = Decimal(175_000)
    dont_care_maximum_pay_band = Decimal(200_000)
    dont_care_band = _a_pay_band(
        dont_care_minimum_pay_band, dont_care_midpoint_pay_band, dont_care_maximum_pay_band)
    level = _a_level(dont_care_band, SOME_TITLE)

    if removed:
        return {name: held for name, held in level.items() if name != field}

    return {**level, field: value}


def _as_json(document: object) -> bytes:
    return json.dumps(document).encode()


def _a_source_answering(document: dict[str, Any]) -> Answers:
    def answering(_: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(200, json=document)

    return answering


def _a_source_answering_bytes(content: bytes) -> Answers:
    """A source answering 200 with these bytes, whatever they are."""
    def answering(_: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(200, content=content)

    return answering


def _the_band_for(title: str, is_: PayBand) -> Assertion[PayBandsByTitle]:
    def assertion(bands: PayBandsByTitle) -> bool:
        if title not in bands:
            raise AssertionError(
                f"Expected a band for [{title}], but the titles priced were "
                f"{sorted(bands)}.")

        if bands[title] != is_:
            raise AssertionError(
                f"Expected [{title}] to be worth {is_}, got {bands[title]}.")

        return True

    return assertion


def _no_band_was_priced_for(title: str) -> Assertion[PayBandsByTitle]:
    def assertion(bands: PayBandsByTitle) -> bool:
        if title in bands:
            raise AssertionError(
                f"Expected no band for [{title}], but it was priced at "
                f"{bands[title]}.")

        return True

    return assertion


def _a_source_that_cannot_be_read() -> Answers:
    def answering(_: httpx2.Request) -> httpx2.Response:
        raise httpx2.ConnectError("nothing is listening")

    return answering


def _a_source_answering_an_error() -> Answers:
    def answering(_: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(500)

    return answering


def _nothing_was_priced() -> Assertion[PayBandsByTitle]:
    def assertion(bands: PayBandsByTitle) -> bool:
        if bands:
            raise AssertionError(
                f"Expected a source configuring no bands to price nothing, but "
                f"it priced {sorted(bands)}.")

        return True

    return assertion


def _the_source_said_it_could_not_be_read() -> Assertion[Exception | None]:
    def assertion(error: Exception | None) -> bool:
        if not isinstance(error, PayBandSourceUnavailable):
            raise AssertionError(
                f"Expected the source to report that it could not be read, got "
                f"[{error!r}].")

        return True

    return assertion


def _settings_with(api_key: str, base_url: str = DONT_CARE_URL) -> BambooHrSettings:
    """The settings this reader runs under.

    The request is injected, or refused before it is sent, so how long it may
    take is never waited on.
    """
    dont_care_timeout_seconds = 10.0

    return as_handed(BambooHrSettings)(
        hr_api_key=api_key,
        hr_base_url=base_url,
        hr_timeout_seconds=dont_care_timeout_seconds
    )


def _a_source_recording_the_request_into(asked: Kept[httpx2.Request]) -> Answers:
    def answering(request: httpx2.Request) -> httpx2.Response:
        asked.take(request)

        return httpx2.Response(200, json=_a_group())

    return answering


def _the_url_asked_for_was(expected: str,
                           request: Kept[httpx2.Request]) -> Assertion[PayBandsByTitle]:
    def assertion(dont_care_bands: PayBandsByTitle) -> bool:
        if str(request.only().url) != expected:
            raise AssertionError(
                f"Expected the bands to be asked for at [{expected}], got "
                f"[{request.only().url}].")

        return True

    return assertion


def _the_key_was_sent_as_the_username(expected: str,
                                      request: Kept[httpx2.Request]) -> Assertion[PayBandsByTitle]:
    def assertion(dont_care_bands: PayBandsByTitle) -> bool:
        scheme, _, sent = request.only().headers.get("authorization", "").partition(" ")
        username, _, _ = b64decode(sent).decode().partition(":")

        if scheme != "Basic" or username != expected:
            raise AssertionError(
                f"Expected the key [{expected}] to be sent as the basic-auth "
                f"username, got [{username}] sent as [{scheme}].")

        return True

    return assertion

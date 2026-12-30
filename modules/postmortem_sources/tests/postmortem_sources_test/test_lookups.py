"""What the four sources of a write-up are asked for, filed in the replay log.

Each source is stood in for by its port, answering in Argus's own values, and asked
through what files it. That the worker's root asks every one of them through it is
`apps_test/worker/test_assembling.py`'s.
"""

from __future__ import annotations

from collections.abc import Callable, Generator
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any
from unittest.mock import Mock, call, create_autospec

import pytest
from argus_testkit import (
    Assertion,
    Kept,
    Scenario,
    all_of,
    an_error_was_raised,
    as_handed,
    attempting,
    nothing_was_collected,
    the_answer_was,
    the_same_error_reached_the_caller,
)
from core.models import Lifespan
from core.replay import CallType, Recorder, ReplayEntry
from exchange_rate_source import ExchangeRateSource, ExchangeRateSourceUnavailable
from incident_cost import PublishedRates
from oncall_source import (
    Acknowledgement,
    OnCallPlatform,
    OnCallPlatformUnavailable,
    PagedIncident,
    ReportedIncident,
)
from pay_band_source import PayBand, PayBandSource, PayBandSourceUnavailable
from postmortem_sources.lookups import (
    Lookups,
    bands_filed,
    on_call_filed,
    rates_filed,
    takings_filed,
)
from revenue_source import Charge, RevenueSource, RevenueSourceUnavailable
from revenue_source.stripe_adapter import charges_between
from revenue_source.stripe_settings import StripeSettings

SOME_INCIDENT_ID = "6f1c2a8e-4b1d-4c6e-9a51-0d2f3b7e8c11"
SOME_SERVICE = "io-shop"
SOME_START = datetime(2026, 9, 3, 12, 0, tzinfo=UTC)
SOME_END = SOME_START + timedelta(hours=1)
SOME_PLATFORM_INCIDENT = "PT4KHLK"
SOME_KEY = "kuki-alert-group"
SOME_PERSON = "PKUKI01"
SOME_OTHER_PERSON = "PBUKI02"
SOME_TITLE = "Senior Engineer"
SOME_WORKING_YEAR = 2_080.0

# What a vendor says of a request it refused, with part of the key it was made with.
A_VENDOR_S_WORDS = "Invalid API Key provided: sk_test_****kuki"

SOME_BAND = PayBand(minimum=Decimal(150_000), midpoint=Decimal("180000.50"),
                    maximum=Decimal(210_000), currency="usd")
SOME_RATES = PublishedRates(base="usd", on=date(2026, 9, 3), per_unit={"eur": Decimal("0.85")})


@pytest.mark.unit
def test_the_takings_of_a_stretch_are_filed_as_what_was_kept_in_each_currency() -> None:
    # The sums and never the charges: a week of a shop's is thousands of them. What
    # failed and what was refunded are no part of what a loss is worked out from.
    kept: Kept[ReplayEntry] = Kept()
    provider = _a_provider_listing(_a_charge("30.00"),
                                   _a_charge("12.50", refunded="2.50"),
                                   _a_charge("99.00", succeeded=False),
                                   _a_charge("21.00", currency="eur"))

    Scenario() \
        .given(charges := takings_filed(provider, _filing_into(kept))) \
        .when(lambda: list(charges(SOME_SERVICE, SOME_START, SOME_END))) \
        .then(all_of(
            _it_was_asked_once(provider, SOME_SERVICE, SOME_START, SOME_END),
            _one_lookup(kept, "revenue.takings",
                        request={"service": SOME_SERVICE,
                                 "started_at": "2026-09-03T12:00:00Z",
                                 "ended_at": "2026-09-03T13:00:00Z"},
                        response={"answer": {"usd": "40.00", "eur": "21.00"}})
        ))


@pytest.mark.unit
def test_a_stretch_in_which_nothing_sold_is_filed_as_nothing_taken() -> None:
    # A measurement, which a stretch nobody could read is not.
    kept: Kept[ReplayEntry] = Kept()

    Scenario() \
        .given(charges := takings_filed(_a_provider_listing(), _filing_into(kept))) \
        .when(lambda: list(charges(SOME_SERVICE, SOME_START, SOME_END))) \
        .then(_the_response_filed(kept, {"answer": {}}))


@pytest.mark.unit
def test_each_charge_is_handed_on_as_it_is_drawn() -> None:
    # A listing gathered before it is handed on would hold a week of a shop's charges
    # at once, which the provider's adapter is written not to.
    drawn: Kept[Charge] = Kept()
    first, dont_care_second = _a_charge("30.00"), _a_charge("12.50")

    Scenario() \
        .given(
            charges := takings_filed(_a_provider_drawn_into(drawn, first, dont_care_second),
                                     _filing_into(Kept()))
        ) \
        .when(lambda: next(iter(charges(SOME_SERVICE, SOME_START, SOME_END)))) \
        .then(all_of(
            the_answer_was(first),
            _drawn_so_far(drawn, [first])
        ))


@pytest.mark.unit
def test_a_listing_dropped_before_its_end_files_nothing_and_lets_its_provider_go() -> None:
    # A sum of the part that was drawn would read as the stretch's. And what closes the
    # connection is inside the listing the reader no longer holds. Held here, so that
    # only a close reaches it: let go of, it would be closed by whoever collects it.
    kept: Kept[ReplayEntry] = Kept()
    http_client = Mock(spec=["close"])
    from_stripe = _two_charges_read_through(http_client)

    Scenario() \
        .given(
            listing := takings_filed(_a_provider_answering(from_stripe), _filing_into(kept))(
                SOME_SERVICE, SOME_START, SOME_END)
        ) \
        .when(lambda: _drop_after_one(listing)) \
        .then(all_of(
            nothing_was_collected(kept),
            _it_was_closed_once(http_client)
        ))


@pytest.mark.unit
def test_takings_that_could_not_be_drawn_to_the_end_are_filed_as_failed() -> None:
    # The provider answers a page at a time, so it fails where the listing is drawn.
    kept: Kept[ReplayEntry] = Kept()
    the_failure = RevenueSourceUnavailable("a charge names no service under [service]")

    Scenario() \
        .given(
            charges := takings_filed(_a_provider_failing_after(the_failure, _a_charge("30.00")),
                                     _filing_into(kept))
        ) \
        .when(attempting(lambda: list(charges(SOME_SERVICE, SOME_START, SOME_END)))) \
        .then(all_of(
            the_same_error_reached_the_caller(the_failure),
            _the_response_filed(kept, {"error": "RevenueSourceUnavailable",
                                       "detail": "a charge names no service under [service]"})
        ))


@pytest.mark.unit
def test_a_listing_refused_as_it_is_asked_for_is_filed_as_failed_then() -> None:
    # Before anything is drawn, so a caller that never drew would leave no word of it.
    kept: Kept[ReplayEntry] = Kept()
    the_failure = RevenueSourceUnavailable("no payment credential is configured")
    provider = create_autospec(RevenueSource, instance=True, side_effect=the_failure)

    Scenario() \
        .given(charges := takings_filed(provider, _filing_into(kept))) \
        .when(attempting(lambda: charges(SOME_SERVICE, SOME_START, SOME_END))) \
        .then(all_of(
            the_same_error_reached_the_caller(the_failure),
            _the_response_filed(kept, {"error": "RevenueSourceUnavailable",
                                       "detail": "no payment credential is configured"})
        ))


@pytest.mark.unit
def test_published_rates_are_filed_whole_with_their_day() -> None:
    kept: Kept[ReplayEntry] = Kept()
    published = _a_rate_source()

    Scenario() \
        .given(rates := rates_filed(published, _filing_into(kept))) \
        .when(lambda: rates("usd")) \
        .then(all_of(
            the_answer_was(SOME_RATES),
            _it_was_asked_once(published, "usd"),
            _one_lookup(kept, "exchange_rates.latest",
                        request={"base": "usd"},
                        response={"answer": {"base": "usd", "on": "2026-09-03",
                                             "per_unit": {"eur": "0.85"}}})
        ))


@pytest.mark.unit
def test_pay_bands_are_filed_with_the_working_year_they_were_read_under() -> None:
    # A band is a year's pay, so a response is priced by dividing it by this year.
    kept: Kept[ReplayEntry] = Kept()
    source = create_autospec(PayBandSource, instance=True, return_value={SOME_TITLE: SOME_BAND})

    Scenario() \
        .given(
            bands := bands_filed(source, _filing_into(kept),
                                 working_hours_a_year=SOME_WORKING_YEAR)
        ) \
        .when(lambda: bands()) \
        .then(all_of(
            the_answer_was({SOME_TITLE: SOME_BAND}),
            _it_was_asked_once(source),
            _one_lookup(kept, "pay_bands.by_title",
                        request={"working_hours_a_year": SOME_WORKING_YEAR},
                        response={"answer": {SOME_TITLE: {"minimum": "150000",
                                                          "midpoint": "180000.50",
                                                          "maximum": "210000",
                                                          "currency": "usd"}}})
        ))


@pytest.mark.unit
def test_the_pages_under_a_key_are_filed_with_when_each_was_open() -> None:
    kept: Kept[ReplayEntry] = Kept()
    a_page = PagedIncident(id=SOME_PLATFORM_INCIDENT,
                           lifespan=Lifespan(began_at=SOME_START, ended_at=SOME_END))
    platform = create_autospec(OnCallPlatform, instance=True)
    platform.incidents_for.return_value = [a_page]

    Scenario() \
        .given(on_call := _filed(platform, kept)) \
        .when(lambda: on_call.incidents_for([SOME_KEY])) \
        .then(all_of(
            the_answer_was([a_page]),
            _it_was_asked_once(platform.incidents_for, [SOME_KEY]),
            _one_lookup(kept, "on_call.incidents_for",
                        request={"keys": [SOME_KEY]},
                        response={"answer": [{"id": SOME_PLATFORM_INCIDENT,
                                              "lifespan": {"began_at": "2026-09-03T12:00:00Z",
                                                           "ended_at": "2026-09-03T13:00:00Z"}}]})
        ))


@pytest.mark.unit
def test_who_responded_is_filed_by_a_number_and_never_by_the_platform_s_id() -> None:
    # Enough to count the people and each one's minutes again: two of one title stay
    # two, and one who took the incident twice stays one.
    kept: Kept[ReplayEntry] = Kept()
    reported = ReportedIncident(began_at=SOME_START, ended_at=SOME_END, acknowledgements=[
        _taken_by(SOME_PERSON, minutes_in=5),
        _taken_by(SOME_OTHER_PERSON, minutes_in=10),
        _taken_by(SOME_PERSON, minutes_in=15)
    ])
    platform = create_autospec(OnCallPlatform, instance=True)
    platform.reported_incident.return_value = reported

    Scenario() \
        .given(on_call := _filed(platform, kept)) \
        .when(lambda: on_call.reported_incident(SOME_PLATFORM_INCIDENT)) \
        .then(all_of(
            the_answer_was(reported),
            _it_was_asked_once(platform.reported_incident, SOME_PLATFORM_INCIDENT),
            _one_lookup(kept, "on_call.reported_incident",
                        request={"platform_incident": SOME_PLATFORM_INCIDENT},
                        response={"answer": {
                            "began_at": "2026-09-03T12:00:00Z",
                            "ended_at": "2026-09-03T13:00:00Z",
                            "acknowledgements": [
                                {"at": "2026-09-03T12:05:00Z", "responder": 1,
                                 "job_title": SOME_TITLE},
                                {"at": "2026-09-03T12:10:00Z", "responder": 2,
                                 "job_title": SOME_TITLE},
                                {"at": "2026-09-03T12:15:00Z", "responder": 1,
                                 "job_title": SOME_TITLE}
                            ]
                        }})
        ))


@pytest.mark.unit
def test_the_platform_keeps_its_own_name_and_saying_it_files_nothing() -> None:
    kept: Kept[ReplayEntry] = Kept()
    platform = create_autospec(OnCallPlatform, instance=True)
    platform.name = "kuki-platform"

    Scenario() \
        .given(on_call := _filed(platform, kept)) \
        .when(lambda: on_call.name) \
        .then(all_of(the_answer_was("kuki-platform"), nothing_was_collected(kept)))


@pytest.mark.unit
def test_a_deployment_with_no_on_call_platform_still_has_none() -> None:
    # What reads it says that nobody could be asked, and only for a platform that is
    # not there.
    Scenario() \
        .when(lambda: on_call_filed(None, _filing_into(Kept()))) \
        .then(the_answer_was(None))


@pytest.mark.unit
@pytest.mark.parametrize(("asked", "unavailable"), [
    pytest.param(lambda failing, lookups: list(
        takings_filed(failing, lookups)(SOME_SERVICE, SOME_START, SOME_END)),
                 RevenueSourceUnavailable, id="the-takings"),
    pytest.param(lambda failing, lookups: rates_filed(failing, lookups)("usd"),
                 ExchangeRateSourceUnavailable, id="the-rates"),
    pytest.param(lambda failing, lookups: bands_filed(
        failing, lookups, working_hours_a_year=SOME_WORKING_YEAR)(),
                 PayBandSourceUnavailable, id="the-pay-bands"),
    pytest.param(lambda failing, lookups: _a_platform_asked_through(
        failing, lookups).incidents_for([SOME_KEY]),
                 OnCallPlatformUnavailable, id="the-pages"),
    pytest.param(lambda failing, lookups: _a_platform_asked_through(
        failing, lookups).reported_incident(SOME_PLATFORM_INCIDENT),
                 OnCallPlatformUnavailable, id="who-responded")
])
def test_a_failure_a_vendor_s_error_is_behind_is_filed_by_the_type_of_each(
    asked: Callable[[Any, Lookups], object], unavailable: type[Exception]
) -> None:
    # Its words quote the vendor's, which may repeat a key or an address with a password
    # in it. The process's own warning has them.
    kept: Kept[ReplayEntry] = Kept()

    Scenario() \
        .given(
            failing := _failing_from_a_vendor_s_error(unavailable),
            lookups := _filing_into(kept)
        ) \
        .when(attempting(lambda: asked(failing, lookups))) \
        .then(all_of(
            an_error_was_raised(unavailable),
            _the_response_filed(kept, {"error": unavailable.__name__,
                                       "cause": "PermissionError"})
        ))


@pytest.mark.unit
@pytest.mark.parametrize("raising", [
    pytest.param(lambda: _raised_while_handling_a_vendor_s_error(), id="naming-no-cause"),
    pytest.param(lambda: _raised_hiding_a_vendor_s_error(), id="hiding-its-cause")
])
def test_a_failure_raised_while_a_vendor_s_error_was_handled_keeps_its_words_back(
    raising: Callable[[], None]
) -> None:
    # No cause is named, and its words may quote the vendor all the same.
    kept: Kept[ReplayEntry] = Kept()

    def failing(dont_care_base: str) -> Any:
        raising()

    Scenario() \
        .given(rates := rates_filed(failing, _filing_into(kept))) \
        .when(attempting(lambda: rates("usd"))) \
        .then(all_of(
            an_error_was_raised(ExchangeRateSourceUnavailable),
            _the_response_filed(kept, {"error": "ExchangeRateSourceUnavailable",
                                       "cause": "PermissionError"})
        ))


@pytest.mark.unit
def test_a_failure_that_is_not_the_port_s_own_is_filed_by_its_type_alone() -> None:
    # Whose words those are is not known, so neither is what is in them.
    kept: Kept[ReplayEntry] = Kept()
    published = create_autospec(ExchangeRateSource, instance=True,
                                side_effect=ValueError(A_VENDOR_S_WORDS))

    Scenario() \
        .given(rates := rates_filed(published, _filing_into(kept))) \
        .when(attempting(lambda: rates("usd"))) \
        .then(all_of(
            an_error_was_raised(ValueError),
            _the_response_filed(kept, {"error": "ValueError"})
        ))


@pytest.mark.unit
def test_a_lookup_made_while_no_run_is_held_is_filed_under_no_incident() -> None:
    kept: Kept[ReplayEntry] = Kept()

    Scenario() \
        .given(rates := rates_filed(_a_rate_source(), Lookups(lambda: None, kept.take))) \
        .when(lambda: rates("usd")) \
        .then(all_of(the_answer_was(SOME_RATES), nothing_was_collected(kept)))


@pytest.mark.unit
def test_a_log_that_cannot_be_written_costs_the_lookup_nothing() -> None:
    Scenario() \
        .given(rates := rates_filed(_a_rate_source(), _filing_through(
            _a_recorder_failing_with(RuntimeError("the replay log is unreachable"))))) \
        .when(lambda: rates("usd")) \
        .then(the_answer_was(SOME_RATES))


@pytest.mark.unit
def test_a_log_that_cannot_be_written_leaves_a_failed_lookup_s_failure_as_it_was() -> None:
    # The caller answers this one failure by leaving a figure out. The log's, in its
    # place, would fail the write-up.
    the_failure = ExchangeRateSourceUnavailable("the source quotes no such base")
    published = create_autospec(ExchangeRateSource, instance=True, side_effect=the_failure)

    Scenario() \
        .given(rates := rates_filed(published, _filing_through(
            _a_recorder_failing_with(RuntimeError("the replay log is unreachable"))))) \
        .when(attempting(lambda: rates("usd"))) \
        .then(the_same_error_reached_the_caller(the_failure))


def _filing_into(kept: Kept[ReplayEntry]) -> Lookups:
    """What files each lookup for the one incident walked here, into `kept`."""
    return _filing_through(kept.take)


def _filing_through(recorder: Recorder) -> Lookups:
    return Lookups(lambda: SOME_INCIDENT_ID, recorder)


def _filed(platform: Any, kept: Kept[ReplayEntry]) -> Any:
    """`platform`, each question of it filed into `kept`."""
    return on_call_filed(platform, _filing_into(kept))


def _a_platform_asked_through(failing: Callable[..., Any], lookups: Lookups) -> Any:
    """A platform whose every question is answered by `failing`."""
    platform = create_autospec(OnCallPlatform, instance=True)
    platform.incidents_for.side_effect = failing
    platform.reported_incident.side_effect = failing

    return on_call_filed(platform, lookups)


def _failing_from_a_vendor_s_error(unavailable: type[Exception]) -> Callable[..., Any]:
    """A source refused by its vendor, saying so as the adapters do. Handed as an object
    rather than a function, since a function given is one the scenario calls."""
    def failing(*dont_care: object) -> Any:
        try:
            raise PermissionError(A_VENDOR_S_WORDS)
        except PermissionError as error:
            raise unavailable(f"it could not be read: {error}") from error

    return Mock(side_effect=failing)


def _raised_while_handling_a_vendor_s_error() -> None:
    try:
        raise PermissionError(A_VENDOR_S_WORDS)
    except PermissionError as error:
        _say_it_is_unavailable(str(error))


def _say_it_is_unavailable(why: str) -> None:
    raise ExchangeRateSourceUnavailable(why)


def _raised_hiding_a_vendor_s_error() -> None:
    try:
        raise PermissionError(A_VENDOR_S_WORDS)
    except PermissionError as error:
        raise ExchangeRateSourceUnavailable(str(error)) from None


def _a_recorder_failing_with(failure: BaseException) -> Recorder:
    def recorder(dont_care_entry: ReplayEntry) -> None:
        raise failure

    return recorder


def _a_rate_source() -> Any:
    return create_autospec(ExchangeRateSource, instance=True, return_value=SOME_RATES)


def _a_charge(amount: str, *, refunded: str = "0", currency: str = "usd",
              succeeded: bool = True) -> Charge:
    return Charge(succeeded=succeeded, currency=currency, amount=Decimal(amount),
                  refunded=Decimal(refunded))


def _a_provider_listing(*charges: Charge) -> Any:
    return create_autospec(RevenueSource, instance=True, return_value=charges)


def _a_provider_answering(listing: Generator[Charge]) -> Any:
    return create_autospec(RevenueSource, instance=True, return_value=listing)


def _a_provider_drawn_into(drawn: Kept[Charge], *charges: Charge) -> RevenueSource:
    """A provider that keeps each charge in `drawn` as it is asked for."""
    def listing(dont_care_service: str, dont_care_from: datetime,
                dont_care_until: datetime, /) -> Generator[Charge]:
        for charge in charges:
            drawn.take(charge)
            yield charge

    return listing


def _a_provider_failing_after(failure: Exception, *charges: Charge) -> RevenueSource:
    """A provider that lists `charges` and cannot be read past them."""
    def listing(dont_care_service: str, dont_care_from: datetime,
                dont_care_until: datetime, /) -> Generator[Charge]:
        yield from charges
        raise failure

    return listing


def _two_charges_read_through(http_client: Any) -> Generator[Charge]:
    """The payment provider's own adapter listing two charges over `http_client`, which
    it closes when the listing ends."""
    a_charge = {"status": "succeeded", "currency": "usd", "amount": 3000, "amount_refunded": 0}
    client = Mock()
    client.v1.charges.list.return_value.auto_paging_iter.return_value = iter(
        [Mock(to_dict=Mock(return_value=a_charge))] * 2)
    listing = charges_between(SOME_SERVICE, SOME_START, SOME_END,
                              settings=as_handed(StripeSettings)(stripe_api_key="dont-care-key"),
                              client_of=lambda *_, **__: client,
                              http_client_of=lambda: http_client)

    if not isinstance(listing, Generator):
        raise AssertionError(f"Expected the adapter to draw its listing, got [{listing!r}].")

    return listing


def _drop_after_one(listing: Any) -> None:
    """One charge drawn, and the rest let go, as a reader that stopped early does."""
    next(listing)
    listing.close()


def _taken_by(person: str, *, minutes_in: int) -> Acknowledgement:
    return Acknowledgement(at=SOME_START + timedelta(minutes=minutes_in), responder_id=person,
                           job_title=SOME_TITLE)


def _it_was_closed_once(http_client: Any) -> Assertion[object]:
    def assertion(_: object) -> bool:
        if http_client.close.call_count != 1:
            raise AssertionError(f"Expected the HTTP client closed once, and it was closed "
                                 f"{http_client.close.call_count} times.")

        return True

    return assertion


def _drawn_so_far(drawn: Kept[Charge], expected: list[Charge]) -> Assertion[object]:
    def assertion(_: object) -> bool:
        if drawn.taken != expected:
            raise AssertionError(f"Expected {expected} drawn from the provider so far, got "
                                 f"{drawn.taken}.")

        return True

    return assertion


def _it_was_asked_once(source: Any, *expected: object) -> Assertion[object]:
    def assertion(_: object) -> bool:
        if source.call_args_list != [call(*expected)]:
            raise AssertionError(f"Expected the source asked once with {expected}, and it was "
                                 f"asked {source.call_args_list}.")

        return True

    return assertion


def _one_lookup(kept: Kept[ReplayEntry], target: str, *, request: dict[str, object],
                response: dict[str, object]) -> Assertion[object]:
    """That exactly one row was filed: a lookup for this incident, of `target`, with
    `request` and `response`."""
    def assertion(_: object) -> bool:
        filed = kept.only()
        wanted = (SOME_INCIDENT_ID, CallType.LOOKUP, target, request, response)
        got = (filed.incident_id, filed.call_type, filed.target, filed.request, filed.response)
        if got != wanted:
            raise AssertionError(f"Expected the lookup {wanted}, got {got}.")

        return True

    return assertion


def _the_response_filed(kept: Kept[ReplayEntry],
                        expected: dict[str, object]) -> Assertion[object]:
    def assertion(_: object) -> bool:
        if kept.only().response != expected:
            raise AssertionError(f"Expected {expected} filed as what came of the lookup, got "
                                 f"{kept.only().response}.")

        return True

    return assertion

"""The payment provider's port, as every adapter of it answers.

What the port promises, asked of each adapter over one seed: the Stripe adapter
against `stripe_world`, served on loopback for this suite by the conftest and
emptied after each case, and the in-memory double (`revenue_source_double`). A
promise one keeps and the other does not fails here, so the double cannot drift
from the port, and the port names nothing only Stripe's wire could answer.

The promises and nothing beyond them. Stripe's status words, its minor units,
the query a window is asked with, a listing failing part way, a charge in a
shape it cannot read, the HTTP client closed, laziness and the deployment
holding no credential are the wire suite's (`test_stripe_adapter.py`).
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from functools import partial
from typing import Final, Protocol

import pytest
from argus_testkit import (
    Assertion,
    Scenario,
    an_error_was_raised,
    as_handed,
    attempting,
    the_answer_was,
)
from revenue_source import Charge, RevenueSource, RevenueSourceUnavailable
from revenue_source.stripe_adapter import charges_between
from revenue_source.stripe_settings import StripeSettings
from revenue_source_double import HeldCharge, InMemoryRevenue, RevenueState
from stripe import RequestsClient, StripeClient

from revenue_source_test.framework.stripe_world import THE_SERVICE_KEY, StripeWorld

SOME_SERVICE = "io-shop"
SOME_OTHER_SERVICE = "buki-service"

SOME_CURRENCY = "usd"
SOME_OTHER_CURRENCY = "eur"

# Moments as Stripe dates them - UTC, to the second.
SOME_MOMENT = datetime(2026, 11, 28, 9, 30, tzinfo=UTC)
A_SECOND = timedelta(seconds=1)
AN_HOUR = timedelta(hours=1)
THE_WINDOW_STARTS = SOME_MOMENT
THE_WINDOW_ENDS = SOME_MOMENT + AN_HOUR

# One more than the 100 a page of Stripe's charges holds at most, which the
# adapter asks for: mirrored from Stripe's API reference, which the stand-in
# pages by.
MORE_THAN_A_PAGE_OF_CHARGES: Final = 101

# Where nothing listens, by address rather than by name, for the provider
# nothing reaches; and how long a client aimed there waits before it gives up.
A_PORT_NOTHING_LISTENS_ON: Final = "http://127.0.0.1:9"
NOT_LONG: Final = 0.1
DONT_CARE_KEY: Final = "sk_test_dont_care"

# Money as a provider records it: to the minor unit.
SOME_AMOUNT: Final = Decimal("40.50")
SOME_REFUND: Final = Decimal("2.25")
NOTHING: Final = Decimal(0)
A_MINOR_UNIT: Final = Decimal("0.01")
# Half a second, for a window whose ends fall inside a second.
HALF_A_SECOND: Final = timedelta(milliseconds=500)


class _StandsUp(Protocol):
    def __call__(self,
                 state: RevenueState,
                 world: StripeWorld,
                 stripe: str,
                 *,
                 unreachable: bool = ...) -> RevenueSource:
        ...


def _in_memory(state: RevenueState,
               world: StripeWorld,
               stripe: str,
               *,
               unreachable: bool = False) -> RevenueSource:
    return InMemoryRevenue(state, unreachable=unreachable)


def _stripe(state: RevenueState,
            world: StripeWorld,
            stripe: str,
            *,
            unreachable: bool = False) -> RevenueSource:
    """Stripe over the stand-in, with the seed's charges held on it. A provider
    nothing reaches is said at once - no retries, a short wait - so no case
    waits on it; one the stand-in answers keeps the SDK's own patience."""
    world.hold(state)

    return partial(
        charges_between,
        settings=as_handed(StripeSettings)(stripe_api_key=DONT_CARE_KEY,
                                           stripe_base_url=A_PORT_NOTHING_LISTENS_ON if unreachable
                                           else stripe,
                                           stripe_service_key=THE_SERVICE_KEY if state.told_apart
                                           else ""),
        client_of=partial(StripeClient, max_network_retries=0) if unreachable else StripeClient,
        http_client_of=(lambda: RequestsClient(timeout=NOT_LONG)) if unreachable
        else RequestsClient
    )


EVERY_ADAPTER = pytest.mark.parametrize("stand_up", [
    pytest.param(_in_memory, id="in-memory"),
    pytest.param(_stripe, id="stripe")
])


def _a_charge(at: datetime = SOME_MOMENT + AN_HOUR / 2,
              amount: Decimal = SOME_AMOUNT,
              *,
              succeeded: bool = True,
              currency: str = SOME_CURRENCY,
              refunded: Decimal = NOTHING,
              service: str | None = None) -> HeldCharge:
    return HeldCharge(at=at, succeeded=succeeded, currency=currency, amount=amount,
                      refunded=refunded, service=service)


def _the_nth_amount(n: int) -> Decimal:
    """An amount of its own for each charge a case lists, so which came back
    can be told apart."""
    return SOME_AMOUNT * n


def _listed(charges: RevenueSource) -> Callable[[], list[Charge]]:
    """The window's listing, drawn whole - where either adapter fails, if it
    fails at all."""
    return lambda: list(charges(SOME_SERVICE, THE_WINDOW_STARTS, THE_WINDOW_ENDS))


@pytest.mark.integration
@EVERY_ADAPTER
def test_every_charge_created_inside_the_window_is_listed_both_ends_included(
    stand_up: _StandsUp, stripe_world: StripeWorld, stripe: str
) -> None:
    at_the_start = _a_charge(at=THE_WINDOW_STARTS, amount=_the_nth_amount(1))
    inside = _a_charge(amount=_the_nth_amount(2))
    at_the_end = _a_charge(at=THE_WINDOW_ENDS, amount=_the_nth_amount(3))
    just_before = _a_charge(at=THE_WINDOW_STARTS - A_SECOND, amount=_the_nth_amount(4))
    just_after = _a_charge(at=THE_WINDOW_ENDS + A_SECOND, amount=_the_nth_amount(5))

    Scenario() \
        .given(charges := stand_up(
            RevenueState(charges=(just_before, at_the_start, inside, at_the_end, just_after)),
            stripe_world, stripe
        )) \
        .when(_listed(charges)) \
        .then(_exactly(at_the_start, inside, at_the_end))


@pytest.mark.integration
@EVERY_ADAPTER
def test_a_window_whose_ends_fall_inside_a_second_includes_the_charges_of_those_seconds(
    stand_up: _StandsUp, stripe_world: StripeWorld, stripe: str
) -> None:
    # A provider dates a charge to the second, so a window is read to the
    # seconds its ends fall in: a charge in the second the window starts in
    # was charged at its start, as far as anybody can say.
    in_the_starting_second = _a_charge(at=THE_WINDOW_STARTS, amount=_the_nth_amount(1))
    in_the_ending_second = _a_charge(at=THE_WINDOW_ENDS, amount=_the_nth_amount(2))

    Scenario() \
        .given(charges := stand_up(
            RevenueState(charges=(in_the_starting_second, in_the_ending_second)),
            stripe_world, stripe
        )) \
        .when(lambda: list(charges(SOME_SERVICE, THE_WINDOW_STARTS + HALF_A_SECOND,
                                   THE_WINDOW_ENDS + HALF_A_SECOND))) \
        .then(_exactly(in_the_starting_second, in_the_ending_second))


@pytest.mark.integration
@EVERY_ADAPTER
def test_a_charge_is_listed_with_whether_its_money_arrived_its_currency_and_its_money(
    stand_up: _StandsUp, stripe_world: StripeWorld, stripe: str
) -> None:
    refunded_in_part = _a_charge(currency=SOME_OTHER_CURRENCY, refunded=SOME_REFUND)
    that_failed = _a_charge(succeeded=False, amount=_the_nth_amount(2))

    Scenario() \
        .given(charges := stand_up(RevenueState(charges=(refunded_in_part, that_failed)),
                                   stripe_world, stripe)) \
        .when(_listed(charges)) \
        .then(_exactly(refunded_in_part, that_failed))


@pytest.mark.integration
@EVERY_ADAPTER
def test_every_charge_is_listed_however_many_pages_the_window_takes(
    stand_up: _StandsUp, stripe_world: StripeWorld, stripe: str
) -> None:
    # A window read to its first page would be reported as whatever fitted on
    # it - wrong in exactly the direction that makes an incident look cheap.
    many = tuple(_a_charge(at=THE_WINDOW_STARTS + number * A_SECOND,
                           amount=_the_nth_amount(number + 1))
                 for number in range(MORE_THAN_A_PAGE_OF_CHARGES))

    Scenario() \
        .given(charges := stand_up(RevenueState(charges=many), stripe_world, stripe)) \
        .when(_listed(charges)) \
        .then(_exactly(*many))


@pytest.mark.integration
@EVERY_ADAPTER
def test_a_window_nothing_was_charged_in_lists_nothing(
    stand_up: _StandsUp, stripe_world: StripeWorld, stripe: str
) -> None:
    # A quiet window, which is a fact - and not the same answer as a provider
    # that could not be read.
    Scenario() \
        .given(charges := stand_up(RevenueState(charges=()), stripe_world, stripe)) \
        .when(_listed(charges)) \
        .then(the_answer_was([]))


@pytest.mark.integration
@EVERY_ADAPTER
def test_another_service_s_charges_are_left_out_where_services_are_told_apart(
    stand_up: _StandsUp, stripe_world: StripeWorld, stripe: str
) -> None:
    ours = _a_charge(service=SOME_SERVICE, amount=_the_nth_amount(1))
    ours_that_failed = _a_charge(service=SOME_SERVICE, amount=_the_nth_amount(2), succeeded=False)
    another_s = _a_charge(service=SOME_OTHER_SERVICE, amount=_the_nth_amount(3))

    Scenario() \
        .given(charges := stand_up(
            RevenueState(charges=(ours, another_s, ours_that_failed), told_apart=True),
            stripe_world, stripe
        )) \
        .when(_listed(charges)) \
        .then(_exactly(ours, ours_that_failed))


@pytest.mark.integration
@EVERY_ADAPTER
def test_money_that_arrived_and_is_nobody_s_to_say_whose_leaves_the_takings_unknown(
    stand_up: _StandsUp, stripe_world: StripeWorld, stripe: str
) -> None:
    # Left out, the loss would be too small or too large by it, and nothing would say
    # so.
    ours = _a_charge(service=SOME_SERVICE)
    nobody_s = _a_charge(service=None)

    Scenario() \
        .given(charges := stand_up(RevenueState(charges=(ours, nobody_s), told_apart=True),
                                   stripe_world, stripe)) \
        .when(attempting(_listed(charges))) \
        .then(an_error_was_raised(RevenueSourceUnavailable))


@pytest.mark.integration
@EVERY_ADAPTER
def test_a_charge_that_never_arrived_and_names_no_service_costs_the_takings_nothing(
    stand_up: _StandsUp, stripe_world: StripeWorld, stripe: str
) -> None:
    ours = _a_charge(service=SOME_SERVICE)
    nobody_s = _a_charge(service=None, succeeded=False)

    Scenario() \
        .given(charges := stand_up(RevenueState(charges=(ours, nobody_s), told_apart=True),
                                   stripe_world, stripe)) \
        .when(_listed(charges)) \
        .then(_exactly(ours))


@pytest.mark.integration
@EVERY_ADAPTER
def test_every_charge_is_the_one_service_s_where_services_are_not_told_apart(
    stand_up: _StandsUp, stripe_world: StripeWorld, stripe: str
) -> None:
    nobody_s = _a_charge(service=None, amount=_the_nth_amount(1))
    another_s = _a_charge(service=SOME_OTHER_SERVICE, amount=_the_nth_amount(2))

    Scenario() \
        .given(charges := stand_up(RevenueState(charges=(nobody_s, another_s)),
                                   stripe_world, stripe)) \
        .when(_listed(charges)) \
        .then(_exactly(nobody_s, another_s))


@pytest.mark.integration
@EVERY_ADAPTER
def test_a_provider_nothing_reaches_is_unavailable(
    stand_up: _StandsUp, stripe_world: StripeWorld, stripe: str
) -> None:
    Scenario() \
        .given(charges := stand_up(RevenueState(charges=(_a_charge(),)), stripe_world, stripe,
                                   unreachable=True)) \
        .when(attempting(_listed(charges))) \
        .then(an_error_was_raised(RevenueSourceUnavailable))


@pytest.mark.unit
@pytest.mark.parametrize("charge", [
    pytest.param(_a_charge(at=SOME_MOMENT.replace(tzinfo=None)), id="dated-in-no-time-zone"),
    pytest.param(_a_charge(at=SOME_MOMENT.replace(microsecond=1)), id="dated-finer-than-a-second"),
    pytest.param(_a_charge(amount=-SOME_AMOUNT), id="a-negative-amount"),
    pytest.param(_a_charge(amount=SOME_AMOUNT + A_MINOR_UNIT / 10),
                 id="an-amount-finer-than-a-minor-unit"),
    pytest.param(_a_charge(refunded=SOME_REFUND + A_MINOR_UNIT / 10),
                 id="a-refund-finer-than-a-minor-unit"),
    pytest.param(_a_charge(refunded=SOME_AMOUNT + A_MINOR_UNIT),
                 id="a-refund-larger-than-its-charge"),
    pytest.param(_a_charge(succeeded=False, refunded=SOME_REFUND),
                 id="a-refund-off-money-that-never-arrived"),
    pytest.param(_a_charge(currency=SOME_CURRENCY.upper()), id="a-currency-in-upper-case")
])
def test_the_double_refuses_a_seed_no_provider_could_record(charge: HeldCharge) -> None:
    # A provider dates a charge to the second, in UTC; counts money in minor
    # units, none of them negative; refunds no more than it took, and nothing
    # off a charge it never took; and Argus spells a currency in lower case,
    # which the double is told in.
    Scenario() \
        .when(attempting(lambda: InMemoryRevenue(RevenueState(charges=(charge,))))) \
        .then(an_error_was_raised(ValueError))


def _exactly(*expected: HeldCharge) -> Assertion[Iterable[Charge]]:
    """Exactly these charges, each once, in whatever order the provider lists
    them: the port promises every charge in the window, and no order."""
    wanted = sorted(
        (Charge(succeeded=held.succeeded, currency=held.currency,
                amount=held.amount, refunded=held.refunded)
         for held in expected),
        key=_in_order
    )

    def assertion(listed: Iterable[Charge]) -> bool:
        got = sorted(listed, key=_in_order)

        if got != wanted:
            raise AssertionError(f"Expected exactly {wanted} listed, each once; got {got}.")

        return True

    return assertion


def _in_order(charge: Charge) -> tuple[str, Decimal, Decimal, bool]:
    """By value rather than by spelling: Stripe's 40.5 is the seed's 40.50."""
    return charge.currency, charge.amount, charge.refunded, charge.succeeded

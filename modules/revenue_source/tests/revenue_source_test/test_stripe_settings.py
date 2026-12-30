"""What Stripe's settings say of themselves, before anything is read with them."""

from __future__ import annotations

import pytest
from argus_testkit import (
    Assertion,
    Scenario,
    all_of,
    as_handed,
    attempting,
    the_answer_was,
    the_error_mentioned,
    the_logged_error_left_out,
)
from revenue_source.stripe_settings import StripeSettings

DONT_CARE_SERVICE = "dont-care-service"
DONT_CARE_KEY = "sk_test_dont_care"


@pytest.mark.unit
def test_one_account_is_said_to_tell_no_services_apart() -> None:
    # A second service's takings would be counted as the first's. Named by the
    # variables, which are what whoever is refused a start looks for.
    Scenario() \
        .given(settings := as_handed(StripeSettings)(stripe_api_key=DONT_CARE_KEY)) \
        .when(lambda: settings.why_it_tells_no_services_apart((DONT_CARE_SERVICE,))) \
        .then(all_of(_it_says("STRIPE_API_KEY"), _it_says("STRIPE_SERVICE_KEY")))


@pytest.mark.unit
@pytest.mark.parametrize("settings", [
    pytest.param(as_handed(StripeSettings)(stripe_api_key=DONT_CARE_KEY,
                                           stripe_service_key="deployed_service"),
                 id="each-charge-names-its-service"),
    # Nothing is read, so nothing is mixed: the loss is said to be unknown.
    pytest.param(as_handed(StripeSettings)(), id="no-account-to-read")
])
def test_takings_that_mix_no_services_are_said_to_mix_none(settings: StripeSettings) -> None:
    Scenario() \
        .given(settings) \
        .when(lambda: settings.why_it_tells_no_services_apart((DONT_CARE_SERVICE,))) \
        .then(the_answer_was(None))


@pytest.mark.unit
def test_a_password_in_the_address_of_stripe_is_refused_without_being_said() -> None:
    # The SDK would send it in the key's place.
    some_password = "kukibuki"

    Scenario() \
        .given(an_address := f"https://bobi:{some_password}@stripe.invalid") \
        .when(attempting(lambda: as_handed(StripeSettings)(stripe_base_url=an_address))) \
        .then(all_of(
            the_error_mentioned("stripe_base_url"),
            the_logged_error_left_out(some_password)
        ))


def _it_says(expected: str) -> Assertion[str | None]:
    def assertion(said: str | None) -> bool:
        if said is None or expected not in said:
            raise AssertionError(f"Expected [{expected}] said, got [{said}].")

        return True

    return assertion

"""What Stripe's settings say of themselves, before anything is read with them."""

from __future__ import annotations

import pytest
from argus_testkit import Assertion, Scenario, as_handed
from revenue_source.stripe_settings import StripeSettings

DONT_CARE_SERVICE = "dont-care-service"


@pytest.mark.unit
def test_the_one_account_is_said_to_tell_no_services_apart() -> None:
    # A charge names no service, so a second service's takings would be counted as the
    # first's. Named by the variable, which is what whoever is refused a start looks for.
    Scenario() \
        .given(settings := as_handed(StripeSettings)()) \
        .when(lambda: settings.why_it_tells_no_services_apart((DONT_CARE_SERVICE,))) \
        .then(_it_says("STRIPE_API_KEY"))


def _it_says(expected: str) -> Assertion[str]:
    def assertion(said: str) -> bool:
        if expected not in said:
            raise AssertionError(f"Expected [{expected}] said, got [{said}].")

        return True

    return assertion

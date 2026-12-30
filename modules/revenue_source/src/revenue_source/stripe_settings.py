"""What it takes to read Stripe, and nothing else."""

from __future__ import annotations

from collections.abc import Sequence

from core import AdapterSettings, PasswordlessAddressStr


class StripeSettings(AdapterSettings):
    """What it takes to read Stripe, and nothing else.

    Declared in this package rather than in the kernel because this is the only
    package that reads any of them. What travels upwards is money with a
    currency, and a caller that never learns the credential's name cannot leak
    it into a postmortem.

    Beside the adapter rather than in it, because naming what a source needs
    must not cost the SDK that source talks to. A composition root builds these
    settings to decide whether it can read the provider at all, and importing
    them out of `stripe_adapter` would import `stripe` to ask. Nor in the port,
    which names no vendor.
    """

    # Empty by default, and empty means the source reports that it could not
    # answer: a postmortem resting on money nobody can vouch for is worse than
    # one saying the figure is missing, and a default credential would be one
    # nobody chose.
    stripe_api_key: str = ""
    # Where the SDK sends its requests. Empty means the real API. Pointing this
    # at the shop's own Stripe-shaped endpoint is the only thing that selects
    # it: the seam sits below the SDK, so the vendor's request building, paging
    # and object model all still run.
    stripe_base_url: PasswordlessAddressStr = ""
    # The metadata key each charge names its service under, by the name the service's
    # alerts call it. Empty means every charge the account holds is the one service's.
    stripe_service_key: str = ""

    def why_it_tells_no_services_apart(self, services: Sequence[str]) -> str | None:
        """Why this source takes several services for one, as whoever is refused a
        start by it is told, or `None` where each charge says whose it is, and where
        no account is read and so nothing is mixed. Whichever `services` there are:
        they are told apart by a key, and not by a list."""
        if not self.stripe_api_key or self.stripe_service_key:
            return None

        return ("the account STRIPE_API_KEY reads holds every service's charges together, and "
                "STRIPE_SERVICE_KEY names no key to tell them apart by")

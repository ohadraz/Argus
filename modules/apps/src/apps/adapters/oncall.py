"""The on-call platform: what the webhook process hears, and what the worker reads."""

from __future__ import annotations

from oncall_source import OnCallPlatform
from oncall_source.pagerduty_adapter import pagerduty_from
from oncall_source.pagerduty_settings import PagerDutyDeliverySettings as OnCallDeliverySettings
from oncall_source.pagerduty_settings import PagerDutySettings as OnCallSettings

__all__ = [
    "OnCallDeliverySettings",
    "OnCallSettings",
    "the_oncall_platform_heard",
    "the_oncall_platform_read"
]


def the_oncall_platform_read(settings: OnCallSettings) -> OnCallPlatform | None:
    """The on-call platform, for a process that reads it and never hears from it.
    `None` where the deployment has none.

    Such a process holds no secret, and an empty one refuses every delivery - none
    of which ever reaches it to be refused.
    """
    return pagerduty_from(settings, webhook_secret="")


def the_oncall_platform_heard(settings: OnCallDeliverySettings) -> OnCallPlatform | None:
    """The on-call platform, for the process its deliveries reach, believing those
    signed with the secret `settings` hold. `None` where the deployment has none."""
    return pagerduty_from(settings, webhook_secret=settings.pagerduty_webhook_secret)

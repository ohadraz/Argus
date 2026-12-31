"""The on-call platform: what the webhook process hears, and what the worker reads."""

from __future__ import annotations

from oncall_source import OnCallPlatformDeliveries, OnCallPlatformReads
from oncall_source.pagerduty_adapter import PagerDutyDeliveries, pagerduty_from
from oncall_source.pagerduty_settings import PagerDutyDeliverySettings as OnCallDeliverySettings
from oncall_source.pagerduty_settings import PagerDutySettings as OnCallSettings

__all__ = [
    "OnCallDeliverySettings",
    "OnCallSettings",
    "the_oncall_deliveries",
    "the_oncall_platform_read"
]


def the_oncall_platform_read(settings: OnCallSettings) -> OnCallPlatformReads | None:
    """The on-call platform, for a process that asks it anything. `None` where the
    deployment has none."""
    return pagerduty_from(settings)


def the_oncall_deliveries(settings: OnCallDeliverySettings) -> OnCallPlatformDeliveries:
    """What the on-call platform delivers, for the process its deliveries reach,
    believing those signed with the secret `settings` hold."""
    return PagerDutyDeliveries(settings.pagerduty_webhook_secret)

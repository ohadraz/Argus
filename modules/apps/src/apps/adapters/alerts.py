"""The sender of alerts: whom the webhook process hears, and whom the pages' process
does.

A function for each, since what each believes differs. An alert at the first is its
sender's only once its signature is verified. The second believes whoever posts,
because the Target Service's own monitoring, which signs nothing, posts there. It may
be open to the internet all the same: security is knowingly left aside in this course
project (spec §14).
"""

from __future__ import annotations

import logging
from typing import Final

from alert_source import AlertSource
from alert_source.grafana import GrafanaAlerts, SignedGrafanaAlerts
from alert_source.grafana import GrafanaAlertSettings as AlertDeliverySettings

__all__ = [
    "HEARD_AT",
    "AlertDeliverySettings",
    "the_signed_alert_senders",
    "the_unsigned_alert_senders"
]

logger = logging.getLogger(__name__)

# The name the sender is heard under: `/webhooks/alerts/<name>`, beside
# `/webhooks/alerts`, which names nobody. It is in the address somebody configured
# with the vendor, so renaming it leaves every alert sent there unheard until that
# side is edited too.
HEARD_AT: Final = "grafana"


def the_signed_alert_senders(settings: AlertDeliverySettings) -> dict[str, AlertSource]:
    """The sender of alerts, by the name it is heard under, for the webhook
    process: believed once its signature is verified under the secret `settings` hold.

    None where they hold no secret, and the log says so: nothing else would show that
    an alert sent to that process opens no incident.
    """
    if not settings.grafana_webhook_secret:
        logger.warning("the webhooks hear no alert: GRAFANA_WEBHOOK_SECRET is empty")

        return {}

    return {HEARD_AT: SignedGrafanaAlerts(
        settings.grafana_webhook_secret,
        timestamp_header=settings.grafana_webhook_timestamp_header
    )}


def the_unsigned_alert_senders() -> dict[str, AlertSource]:
    """The sender of alerts, by the name it is heard under, for the pages'
    process: whoever posts one there is believed."""
    return {HEARD_AT: GrafanaAlerts()}

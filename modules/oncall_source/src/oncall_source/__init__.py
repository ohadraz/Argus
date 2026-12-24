"""The on-call platform, as Argus needs it: what it says, and who responded.

Two halves. The port, `OnCallPlatform`, which the web application and the
postmortem's sources hold: a delivery read as what a person or an integration did
(`Delivery`, one of five things, or refused as unverified or unreadable), and the
platform's incidents, with when each was open (`PagedIncident`). And what human
attention one incident took (`engagement_with`): minutes, a count of people, and
the titles they held, worked out from what the platform reported.

The adapter is not exported here. It is named for its vendor
(`oncall_source.pagerduty_adapter`), built where a process is wired, and everything
else is handed it typed as the port. It reaches the provider through the
provider's own SDK rather than a hand-built request, aimed by configuration at
whichever host is to answer: the arrangement the Anthropic and Stripe adapters
have with their stand-ins, and for the same reason - an adapter exercised only
against a fake written by the same hand proves the fake.
"""

from oncall_source.engagement import (
    EngagedResponder,
    Engagement,
    ReportedIncidents,
    engagement_with,
)
from oncall_source.port import (
    Acknowledgement,
    Delivery,
    Irrelevant,
    Merged,
    OnCallDeliveryUnreadable,
    OnCallDeliveryUnverified,
    OnCallPlatform,
    OnCallPlatformUnavailable,
    PagedIncident,
    Reopened,
    ReportedIncident,
    ResolvedByAPerson,
    ResolvedWithoutAPerson,
)

__all__ = [
    "Acknowledgement",
    "Delivery",
    "EngagedResponder",
    "Engagement",
    "Irrelevant",
    "Merged",
    "OnCallDeliveryUnreadable",
    "OnCallDeliveryUnverified",
    "OnCallPlatform",
    "OnCallPlatformUnavailable",
    "PagedIncident",
    "Reopened",
    "ReportedIncident",
    "ReportedIncidents",
    "ResolvedByAPerson",
    "ResolvedWithoutAPerson",
    "engagement_with"
]

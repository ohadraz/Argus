"""What PagerDuty delivers, written and signed as PagerDuty sends it.

The one writer of PagerDuty's webhook deliveries in this suite: the wire suite
builds its bodies and signatures here, and the port's suite writes what was
delivered - an Argus `Delivery` - through `as_pagerduty_sends` for the
PagerDuty adapter, beside the double over its own writing of the same thing.
Every word of PagerDuty's it speaks is imported from the adapter, so the two
cannot spell one differently.

How each is written: a person's resolution as `incident.resolved` by a user
reference; one by nobody as the same event by the monitor's integration, or by
no agent at all; a merge as a resolution whose reason is the merge, naming its
target; a reopening as `incident.reopened`; and something Argus does not act on
as PagerDuty's test ping, which names no incident at all.
"""

from __future__ import annotations

import hashlib
import hmac
import json
from typing import Any, Final

from oncall_source.pagerduty_webhooks import (
    AGENT,
    DATA,
    EVENT,
    EVENT_TYPE,
    ID,
    INCIDENT,
    MERGE_RESOLVE_REASON,
    REOPENED_EVENT,
    RESOLVE_REASON,
    RESOLVED_EVENT,
    SIGNATURE_HEADER,
    SIGNATURE_VERSION,
    SUMMARY,
    TYPE,
    USER_AGENT,
)
from oncall_source.platform import (
    Delivery,
    Irrelevant,
    Merged,
    Reopened,
    ResolvedByAPerson,
    ResolvedWithoutAPerson,
)

# What PagerDuty names the integration a monitor resolves through. A value from
# the vendor rather than of Argus's, and read back only as a description.
AN_INTEGRATION_AGENT: Final = "inbound_integration_reference"

# An event PagerDuty sends and the adapter does not read: a note added
# mid-incident.
ANNOTATED_EVENT: Final = "incident.annotated"

# The test event a subscription sends when somebody presses "Send Test Event",
# as PagerDuty's own documentation shows it (docs.pagerduty.com/integrations/
# webhooks): about no incident, so its data names none.
PING_EVENT: Final = "pagey.ping"
PING: Final[dict[str, Any]] = {
    EVENT: {
        "id": "01CH754SM17TWPE2V2H4VPBRO7",
        EVENT_TYPE: PING_EVENT,
        "resource_type": "pagey",
        "occurred_at": "2021-12-08T22:58:53.510Z",
        AGENT: None,
        "client": None,
        DATA: {"message": "Hello from your friend Pagey!", TYPE: "ping"}
    }
}

# Who merged or reopened an incident, which the adapter does not read for
# either.
_SOMEBODY: Final = "dont care"


def a_person(name: str) -> dict[str, Any]:
    """The agent a person is, as PagerDuty names them."""
    return {TYPE: USER_AGENT, SUMMARY: name}


def a_delivery(event_type: str,
               *,
               incident: str,
               agent: dict[str, Any] | None,
               resolve_reason: dict[str, Any] | None = None) -> bytes:
    """One webhook body, as the bytes PagerDuty signs."""
    return json.dumps({
        EVENT: {
            EVENT_TYPE: event_type,
            AGENT: agent,
            DATA: {ID: incident, RESOLVE_REASON: resolve_reason}
        }
    }).encode()


def a_signature(body: bytes, secret: str) -> str:
    """PagerDuty's signature: an HMAC-SHA256 of the raw body, in hex, versioned."""
    digest = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()

    return f"{SIGNATURE_VERSION}{digest}"


def pagerduty_signed(body: bytes, *, secret: str) -> dict[str, str]:
    """The header PagerDuty signs `body` under, with one secret."""
    return {SIGNATURE_HEADER: a_signature(body, secret)}


def as_pagerduty_sends(said: Delivery, *, signed_with: str) -> tuple[bytes, dict[str, str]]:
    """`said` as PagerDuty delivers it, and the header signing exactly those
    bytes."""
    match said:
        case ResolvedByAPerson(platform_incident=incident, by=by):
            body = a_delivery(RESOLVED_EVENT, incident=incident, agent=a_person(by))
        case ResolvedWithoutAPerson(platform_incident=incident, resolved_by=resolved_by):
            body = a_delivery(RESOLVED_EVENT, incident=incident,
                              agent=({TYPE: AN_INTEGRATION_AGENT, SUMMARY: resolved_by}
                                     if resolved_by is not None else None))
        case Merged(platform_incident=incident, into=into):
            body = a_delivery(RESOLVED_EVENT, incident=incident, agent=a_person(_SOMEBODY),
                              resolve_reason={TYPE: MERGE_RESOLVE_REASON, INCIDENT: {ID: into}})
        case Reopened(platform_incident=incident):
            body = a_delivery(REOPENED_EVENT, incident=incident, agent=a_person(_SOMEBODY))
        case Irrelevant():
            body = json.dumps(PING).encode()

    return body, pagerduty_signed(body, secret=signed_with)

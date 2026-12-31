"""Deliveries written as Argus's own model writes an alert, and read back.

Everything it says is what the port promises and its suite pins over both
adapters: an alert sent is the alert read, a delivery of resolutions alone is
`OnlyResolved`, and a delivery not in this sender's shape - bytes that are no
text or no JSON, JSON that is no alert - is `AlertUnreadable`, never another
error. Built to believe signed deliveries alone, a delivery not signed with its
secret as it arrived is `AlertUnverified`, refused before a byte of it is read,
and an empty secret is refused as it is built.

Signed with an HMAC-SHA256 under a header of its own: the double proves nothing
to anybody, but a signature is the one construction worth copying correctly.

A reference is a sender's own name for an incident, so none is written as one: an
alert sent `As` a firing, under a page's key, is written with both beside it and read
back naming them as this double does. An alert that carries references already is
refused, written or read, as a suite's mistake: they are another sender's.
"""

from __future__ import annotations

import hashlib
import hmac
import json
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Final

from alert_source import AlertUnreadable, AlertUnverified, OnlyResolved
from core.models import ALERT_FIRING, NOTIFICATION_KEY, Alert, Reference

# What a delivery saying only that rules stopped firing is written as: a word
# no alert carries, so neither can be read as the other.
ONLY_RESOLVED: Final = "only_resolved"

# Where this double's signature travels: a header no sender sends, so a delivery
# signed for another sender is unsigned here.
SIGNATURE_HEADER: Final = "X-Alert-Double-Signature"

# Who this double says its names are, on every reference it makes.
THE_SENDER: Final = "alert-double"

# Where a delivery sent `As` one firing carries the alert, the firing and the page's
# key.
_THE_ALERT: Final = "alert"
_THE_FIRING: Final = "firing"
_THE_PAGE_S_KEY: Final = "paged_as"


@dataclass(frozen=True)
class As:
    """An alert, sent about one firing of its rule and paged for under one key.

    Sent again with both as they were, it is a reminder, whatever else it says by
    then."""

    alert: Alert
    firing: str
    paged_as: str


# What a sender is sent, in Argus's terms: an alert, one for each of several
# services, one about a firing, or resolutions alone.
type Sent = Alert | tuple[Alert, ...] | As | OnlyResolved


def a_delivery_of(sent: Sent) -> bytes:
    """`sent`, as this sender writes it: the alert's own JSON, a list of them
    for several, or the word for resolutions alone."""
    if isinstance(sent, OnlyResolved):
        return json.dumps({ONLY_RESOLVED: True}).encode()

    if isinstance(sent, tuple):
        return b"[" + b",".join(a_delivery_of(alert) for alert in sent) + b"]"

    if isinstance(sent, As):
        return json.dumps({_THE_ALERT: json.loads(a_delivery_of(sent.alert)),
                           _THE_FIRING: sent.firing,
                           _THE_PAGE_S_KEY: sent.paged_as}).encode()

    _refuse_references_in(sent)

    return sent.model_dump_json().encode()


def headers_signing(body: bytes, secret: str) -> dict[str, str]:
    """The header signing `body` under `secret`, as this double signs."""
    return {SIGNATURE_HEADER: hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()}


class AlertsAsArgusWrites:
    """An `AlertSource` whose deliveries are Argus's own alerts. Holds nothing,
    and reads no header: whoever sends it a delivery is believed."""

    @property
    def verifies(self) -> bool:
        """`False`: whoever sends a delivery is believed."""
        return False

    def parse_delivery(self, body: bytes, headers: Mapping[str, str],
                       /) -> tuple[Alert, ...] | OnlyResolved:
        """What one delivery says, or `AlertUnreadable` saying what was wrong
        as the error that found it."""
        # `ValueError` covers all three ways a delivery is no alert: bytes that
        # are not text or not JSON, and JSON the model refuses (pydantic's
        # `ValidationError` is one).
        try:
            sent = json.loads(body)

            if sent == {ONLY_RESOLVED: True}:
                return OnlyResolved()

            # A list of none is no delivery of this sender's: validated as the
            # one alert it is not, it is refused as any other shape is.
            read = [_the_alert_in(each)
                    for each in (sent if isinstance(sent, list) and sent else [sent])]
        except ValueError as unreadable:
            raise AlertUnreadable(repr(unreadable)) from unreadable

        for alert, _ in read:
            _refuse_references_in(alert)

        return tuple(alert.model_copy(update={"references": names}) for alert, names in read)


class AlertsSignedAsArgusWrites:
    """An `AlertSource` whose deliveries are Argus's own alerts, signed with
    `secret`."""

    def __init__(self, secret: str) -> None:
        # Anybody can sign under an empty secret.
        if not secret:
            raise ValueError("no secret is held, so no delivery can be trusted")

        self._secret = secret
        self._alerts = AlertsAsArgusWrites()

    @property
    def verifies(self) -> bool:
        """`True`: a delivery nobody signed under the secret is never read."""
        return True

    def parse_delivery(self, body: bytes, headers: Mapping[str, str],
                       /) -> tuple[Alert, ...] | OnlyResolved:
        """What a verified delivery says, or `AlertUnreadable` where it is no
        alert of this sender's writing."""
        # Header names are case-insensitive, and a web framework may hand them
        # over lower-cased.
        signature = next((value for name, value in headers.items()
                          if name.lower() == SIGNATURE_HEADER.lower()), None)
        expected = headers_signing(body, self._secret)[SIGNATURE_HEADER]

        # As bytes: compared as text, a signature holding anything but ASCII
        # fails rather than being refused.
        if signature is None or not hmac.compare_digest(signature.encode(), expected.encode()):
            raise AlertUnverified("the delivery is not signed with this double's secret")

        return self._alerts.parse_delivery(body, headers)


def _the_alert_in(delivered: Any) -> tuple[Alert, tuple[Reference, ...]]:
    """One alert as it was delivered, and what this double names it by: its firing and
    its page's key, where it was sent `As` them."""
    if not isinstance(delivered, dict) or _THE_ALERT not in delivered:
        return Alert.model_validate(delivered), ()

    return Alert.model_validate(delivered[_THE_ALERT]), (
        Reference(source=THE_SENDER, kind=ALERT_FIRING, value=delivered[_THE_FIRING]),
        Reference(source=THE_SENDER, kind=NOTIFICATION_KEY, value=delivered[_THE_PAGE_S_KEY])
    )


def _refuse_references_in(alert: Alert) -> None:
    if alert.references:
        raise ValueError(f"the alert names references {alert.references}: they are a "
                         f"sender's own names, which this double does not carry")

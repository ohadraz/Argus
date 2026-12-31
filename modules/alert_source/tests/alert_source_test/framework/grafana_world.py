"""What was sent, written and signed as Grafana sends it.

The port's suite runs the Grafana adapter over these bytes, beside the double
over its own writing of the same thing. One writer of Grafana's envelope serves
both suites: this maps what was sent onto `a_grafana_payload`, which the wire
suite builds from, so the two cannot spell a notification differently.

How an alert is written: one alert in its envelope, each field the alert sets
where the adapter reads it - its rule in a link of the shape Grafana's releases
build - and none it leaves unset. Several alerts are one notification, in the
envelope of the first. The claim is written only where it is not the
one a silence means, so an alert that says nothing about its rule is sent
saying nothing. A delivery of resolutions alone is one resolved alert.

An alert sent `As` one firing carries it as the alert's fingerprint, and the page's key
as the group's, which is where Grafana says each.

A seed this writer cannot say is refused rather than written: references (they are
what the adapter makes of those two fields, never what Grafana sends), and stale keys
without their count or a count without its keys (`a_grafana_payload` writes the count
from the keys, so it says both or neither).

How a delivery is signed (`http/hmac.go` in `grafana/alerting`): an HMAC-SHA256
under the contact point's secret, in lower-case hex with nothing before it, over
the body - or, for a contact point given a timestamp header, over the unix
seconds sent in that header, a colon, and the body.
"""

from __future__ import annotations

import hashlib
import hmac
import json
from datetime import datetime
from typing import Any

from alert_source import OnlyResolved
from alert_source.grafana import ALERTS, RESOLVED, SIGNATURE_HEADER, TIMESTAMP_SEPARATOR
from alert_source_double import As, Sent
from core import to_iso
from core.models import AlarmClaim, Alert

from alert_source_test.framework.builders import a_grafana_payload


def as_grafana_signs(body: bytes, secret: str) -> dict[str, str]:
    """The header Grafana signs `body` in, under `secret`, for a contact point
    given no timestamp header."""
    return {SIGNATURE_HEADER: _an_hmac_over(body, secret)}


def as_grafana_signs_at(moment: datetime,
                        body: bytes,
                        secret: str,
                        *,
                        timestamp_header: str) -> dict[str, str]:
    """The two headers Grafana signs `body` in at `moment`, under `secret`, for
    a contact point told to send its timestamp in `timestamp_header`."""
    timestamp = str(int(moment.timestamp()))
    signed = f"{timestamp}{TIMESTAMP_SEPARATOR}".encode() + body

    return {timestamp_header: timestamp, SIGNATURE_HEADER: _an_hmac_over(signed, secret)}


def _an_hmac_over(signed: bytes, secret: str) -> str:
    return hmac.new(secret.encode(), signed, hashlib.sha256).hexdigest()


def as_grafana_sends(sent: Sent) -> bytes:
    """`sent`, as Grafana's webhook delivers it."""
    if isinstance(sent, OnlyResolved):
        return json.dumps(a_grafana_payload(status=RESOLVED)).encode()

    each = [_a_notification_of(alert) for alert in (sent if isinstance(sent, tuple) else (sent,))]

    return json.dumps({
        **each[0], ALERTS: [alert for notification in each for alert in notification[ALERTS]]
    }).encode()


def _a_notification_of(told: Alert | As) -> dict[str, Any]:
    sent = told.alert if isinstance(told, As) else told

    if sent.references:
        raise ValueError(f"the alert names references {sent.references}: they are made of "
                         f"what Grafana sends, and are not sent")

    if (sent.stale_entry_keys is None) != (sent.stale_entries_found is None):
        raise ValueError("stale keys and their count are written together: the builder "
                         "writes the count from the keys")

    return a_grafana_payload(
        service=sent.service,
        alert_name=sent.alert_name,
        severity=sent.severity,
        summary=sent.summary,
        starts_at=to_iso(sent.started_at) if sent.started_at is not None else None,
        onset=to_iso(sent.stated_onset) if sent.stated_onset is not None else None,
        claim=None if sent.claim is AlarmClaim.A_SERIES_CONDITION else sent.claim,
        stale_entry_keys=sent.stale_entry_keys,
        rule_uid=sent.rule,
        fingerprint=told.firing if isinstance(told, As) else None,
        group_key=told.paged_as if isinstance(told, As) else None
    )

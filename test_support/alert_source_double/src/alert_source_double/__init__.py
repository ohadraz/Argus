"""A sender of alerts that writes Argus's own alerts: a double of the port, for suites.

A second adapter of `alert_source`'s port, and never one a process runs: an
alert read from memory would have Argus open an incident no sender raised, so
it lives where nothing that ships can install it. It is held to the port by
the port's own suite, which runs it beside the vendor's adapter, each sent the
same thing written in its own sender's bytes.

A parser holds nothing but the secret it verifies under, where it has one, so
there is no seed. What two senders differ in is how a delivery is written and
signed: `a_delivery_of` writes what was sent - an `Alert`, several, or
`OnlyResolved` - as this sender sends it, and `headers_signing` signs any bytes. An
alert is sent `As` one firing of it, under the key its page carries, where a suite is
about those names.
`AlertsAsArgusWrites` reads a delivery back whoever sent it, and
`AlertsSignedAsArgusWrites` only once its signature is verified.
"""

from __future__ import annotations

from alert_source_double.argus_written import (
    AlertsAsArgusWrites,
    AlertsSignedAsArgusWrites,
    As,
    Sent,
    a_delivery_of,
    headers_signing,
)

__all__ = [
    "AlertsAsArgusWrites",
    "AlertsSignedAsArgusWrites",
    "As",
    "Sent",
    "a_delivery_of",
    "headers_signing"
]

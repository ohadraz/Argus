"""The on-call platform, held in memory: a double of its port, for suites.

A second adapter of `oncall_source`'s port, and never one a process runs: a
resolution read from memory would have Argus end an incident nobody ended, so
it lives where nothing that ships can install it. It is held to the port by the
port's own suite, which runs it beside the vendor's adapter over one seed and
asks both the same questions.

`OnCallState` is the seed - the platform's name, the incidents it holds as
`HeldIncident`s, each taken by `HeldAcknowledgement`s, and the people who take
them as `Responder`s, each with the title the platform holds for them - and
`InMemoryOnCall` answers the port from it. `a_delivery_of` writes a delivery as
this platform sends one, signed; `headers_signing` signs any bytes.
"""

from __future__ import annotations

from oncall_source_double.deliveries import a_delivery_of, headers_signing
from oncall_source_double.in_memory import InMemoryOnCall
from oncall_source_double.state import (
    HeldAcknowledgement,
    HeldIncident,
    OnCallState,
    Responder,
)

__all__ = [
    "HeldAcknowledgement",
    "HeldIncident",
    "InMemoryOnCall",
    "OnCallState",
    "Responder",
    "a_delivery_of",
    "headers_signing"
]

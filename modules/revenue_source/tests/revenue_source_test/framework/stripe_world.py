"""A Stripe, in-process, answering one `RevenueState` in Stripe's own shapes.

The port's suite runs the Stripe adapter against this over loopback - the SDK
entire, its HTTP client, its paging - beside the in-memory double built from
the same seed. Every word of Stripe's the adapter reads or sends is imported
from it, so the two cannot spell one differently; the words it never reads are
declared here, once.

How a seed is said: `GET /v1/charges` answers the charges created inside
`created[gte]` and `created[lte]`, both inclusive, newest first, `limit` to a
page, the page after `starting_after` where that is asked, in Stripe's list
envelope. A charge's amounts are minor units, its status `succeeded` or
`failed`, its `created` whole seconds, and its `metadata` its service, where it has
one, under `THE_SERVICE_KEY`. Any other path is a 404.

On HTTP/1.0, the handler's default: every answer closes its connection, so the
server's close, which waits on every handler thread, waits on none held open
for a next request.
"""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler
from typing import Any, Final, override
from urllib.parse import parse_qs, urlsplit

from revenue_source.stripe_adapter import (
    AMOUNT,
    AMOUNT_REFUNDED,
    AT_OR_AFTER,
    AT_OR_BEFORE,
    CREATED,
    CURRENCY,
    LIMIT,
    METADATA,
    MINOR_UNITS_IN_A_MAJOR_ONE,
    STATUS,
    SUCCEEDED,
)
from revenue_source_double import HeldCharge, RevenueState

# Stripe's words for a charge whose money did not arrive. The adapter reads
# only `succeeded`; every other status is money the shop does not have.
FAILED: Final = "failed"
PENDING: Final = "pending"

# Words of Stripe's the adapter never reads: the list envelope and a charge's
# identity, which the SDK pages by.
THE_CHARGES: Final = "/v1/charges"
ID: Final = "id"
OBJECT: Final = "object"
A_CHARGE: Final = "charge"
A_LIST: Final = "list"
DATA: Final = "data"
HAS_MORE: Final = "has_more"
URL: Final = "url"
STARTING_AFTER: Final = "starting_after"

# The metadata key a seeded charge names its service under.
THE_SERVICE_KEY: Final = "deployed_service"

NOT_FOUND: Final = 404
OK: Final = 200


class StripeWorld:
    """What the served Stripe holds, which a case sets and the conftest empties.

    `handler` is the request handler class a server is built on; it reads
    whatever is held at the moment each request arrives.
    """

    def __init__(self) -> None:
        self._held = RevenueState(charges=())
        self._lock = threading.Lock()
        self.handler = _a_handler_reading(self)

    def hold(self, state: RevenueState) -> None:
        with self._lock:
            self._held = state

    def empty(self) -> None:
        self.hold(RevenueState(charges=()))

    def held(self) -> RevenueState:
        with self._lock:
            return self._held


def _a_handler_reading(world: StripeWorld) -> type[BaseHTTPRequestHandler]:
    class _Stripe(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            asked = urlsplit(self.path)

            if asked.path != THE_CHARGES:
                self._answer(NOT_FOUND, {})
                return

            self._answer(OK, _a_page(world.held(), parse_qs(asked.query)))

        def _answer(self, status: int, body: dict[str, Any]) -> None:
            written = json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(written)))
            self.end_headers()
            self.wfile.write(written)

        @override
        def log_message(self, format: str, *args: Any) -> None:
            """Quiet: a suite's output is its results."""

    return _Stripe


def _a_page(state: RevenueState, query: dict[str, list[str]]) -> dict[str, Any]:
    """One page of the window asked for, as Stripe's list endpoint answers it."""
    from_second = int(query[f"{CREATED}[{AT_OR_AFTER}]"][0])
    to_second = int(query[f"{CREATED}[{AT_OR_BEFORE}]"][0])
    page_size = int(query[LIMIT][0])

    # Newest first; of two created in one second, the one seeded later first.
    in_window = [
        _as_stripe_writes(f"ch_{position}", charge)
        for position, charge in reversed(list(enumerate(state.charges)))
        if from_second <= int(charge.at.timestamp()) <= to_second
    ]
    in_window.sort(key=lambda charge: charge[CREATED], reverse=True)

    after = query.get(STARTING_AFTER, [None])[0]
    if after is not None:
        ids = [charge[ID] for charge in in_window]
        in_window = in_window[ids.index(after) + 1:]

    return {
        OBJECT: A_LIST,
        DATA: in_window[:page_size],
        HAS_MORE: len(in_window) > page_size,
        URL: THE_CHARGES
    }


def a_charge_as_stripe_writes(*,
                              status: str,
                              currency: str,
                              amount: int,
                              refunded: int,
                              created: int = 0,
                              charge_id: str = "ch_0",
                              metadata: dict[str, str] | None = None) -> dict[str, Any]:
    """One charge as Stripe writes it, in Stripe's own terms: a status word,
    amounts in minor units, a creation in whole seconds, and metadata, which Stripe
    writes empty on a charge nobody gave any. The one writer of a
    charge, which the stand-in and the wire suite both build through."""
    return {
        ID: charge_id,
        OBJECT: A_CHARGE,
        STATUS: status,
        CURRENCY: currency,
        AMOUNT: amount,
        AMOUNT_REFUNDED: refunded,
        CREATED: created,
        METADATA: metadata or {}
    }


def _as_stripe_writes(charge_id: str, charge: HeldCharge) -> dict[str, Any]:
    return a_charge_as_stripe_writes(
        status=SUCCEEDED if charge.succeeded else FAILED,
        currency=charge.currency,
        amount=int(charge.amount * MINOR_UNITS_IN_A_MAJOR_ONE),
        refunded=int(charge.refunded * MINOR_UNITS_IN_A_MAJOR_ONE),
        created=int(charge.at.timestamp()),
        charge_id=charge_id,
        metadata={THE_SERVICE_KEY: charge.service} if charge.service is not None else None
    )

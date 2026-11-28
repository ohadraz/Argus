"""Deliveries as this platform sends them: Argus's own `Delivery`, written as
JSON naming which it is, and signed over its bytes.

Signed with an HMAC-SHA256 under a header of its own: the double proves nothing
to anybody, but a signature is the one construction worth copying correctly.
"""

from __future__ import annotations

import hashlib
import hmac
import json
from typing import Final

from oncall_source.platform import Delivery

# Where this double's signature travels: a header no platform sends, so a
# delivery signed for another platform is unsigned here.
SIGNATURE_HEADER: Final = "X-On-Call-Double-Signature"

# Which of the five a delivery is, beside its own fields.
KIND: Final = "kind"


def headers_signing(body: bytes, secret: str) -> dict[str, str]:
    """The header signing `body` under `secret`, as this double signs."""
    return {SIGNATURE_HEADER: hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()}


def a_delivery_of(said: Delivery, *, signed_with: str) -> tuple[bytes, dict[str, str]]:
    """`said` as this platform delivers it, and the header signing exactly
    those bytes."""
    body = json.dumps({KIND: type(said).__name__, **said.model_dump(mode="json")}).encode()

    return body, headers_signing(body, signed_with)

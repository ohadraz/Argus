"""What a delivery somebody signed is asked before any of it is read: the header it
states its signature in, and whether that signature is the expected one."""

from signed_delivery.headers import the_header
from signed_delivery.signatures import is_the_signature

__all__ = [
    "is_the_signature",
    "the_header"
]

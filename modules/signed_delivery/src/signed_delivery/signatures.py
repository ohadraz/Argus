"""Whether a delivery states the signature it should.

One rule for every sender whose deliveries are signed, because the ways to get it wrong
are the same for each, and each of them lets a stranger in or takes the process down.
What is signed, under which secret, how the signature is spelled and how old is too old
are the sender's own, and its adapter's to say.
"""

from __future__ import annotations

import hmac


def is_the_signature(stated: str | None, *, expected: str) -> bool:
    """Whether `stated`, as it arrived, is the signature `expected`: `False` for a
    delivery stating none, and for one stating anything else at all.

    Compared in constant time: a comparison that stops at the first wrong character
    tells whoever can time the answer how much of a guess was right. And as bytes,
    since compared as text a signature holding anything but ASCII is an error rather
    than a refusal, and whoever found the address chooses what is in it.
    """
    if stated is None:
        return False

    # A server may hand over a byte that is no text as a lone surrogate, which only
    # this encodes.
    return hmac.compare_digest(expected.encode(), stated.encode(errors="surrogatepass"))

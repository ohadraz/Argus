"""An address a deployment configures, and a route under one: which can be read, and how an
address is said in a log or in a failure."""

from __future__ import annotations

import re
from collections.abc import Callable, Collection
from string import Formatter
from typing import Annotated, Final
from urllib.parse import urlsplit

from pydantic import AfterValidator

# What an address begins with: a scheme, in the characters one is written in.
_ITS_SCHEME: Final = re.compile(r"[A-Za-z][A-Za-z0-9+.-]*://")

# What ends the host of an address, and the user and the password before it.
_WHERE_THE_HOST_ENDS: Final = re.compile(r"[/?#]")

# What an address is written in: a scheme, then any visible character of ASCII, a percent
# sign only where it writes another. A client handed anything else refuses the address as
# it dials, and may say the whole of it.
_AN_ADDRESS: Final = re.compile(rf"{_ITS_SCHEME.pattern}(?:[!-$&-~]|%[0-9A-Fa-f]{{2}})*")

# How a host begins whose IP version the standard leaves for later. Python reads one, and
# no client does.
_A_HOST_OF_NO_KNOWN_VERSION: Final = "[v"


def an_address_over(*schemes: str,
                    written_as: str,
                    may_name_no_host: bool = False) -> Callable[[str], str]:
    """What answers an address as it was written, and raises `ValueError` where it is none
    that can be read, or is over none of `schemes`. `written_as` is how one is written, for
    whoever is refused. `may_name_no_host` is for a client that dials a host of its own.

    Never says what it was given: the likeliest reason is a password with a slash or a hash
    in it, which ends the host early and leaves part of the password where the port or the
    path is. A client would find out only as it dialled, and say that part as it did - and
    of a scheme it does not know, the whole address.

    An empty one is handed on. Whether a setting may be left empty is the setting's to say.
    """
    def as_it_was_written(address: str) -> str:
        if address and not _it_can_be_read(address, schemes, may_name_no_host=may_name_no_host):
            raise ValueError(
                f"this is no address that can be read: write it as {written_as}, with "
                f"whatever is no letter or digit in its password percent-encoded"
            )

        return address

    return as_it_was_written


def _it_can_be_read(address: str, schemes: Collection[str], *, may_name_no_host: bool) -> bool:
    if _AN_ADDRESS.fullmatch(address) is None:
        return False

    try:
        read = urlsplit(address)
        host, _ = read.hostname, read.port
    except ValueError:
        return False

    if (read.netloc.rpartition("@")[2].lower().startswith(_A_HOST_OF_NO_KNOWN_VERSION)
            or "@" in f"{read.path}{read.query}{read.fragment}"):
        return False

    return read.scheme in schemes and (host is not None or may_name_no_host)


_AS_AN_HTTP_ADDRESS_IS_WRITTEN: Final = "http://host:port or https://host:port"


def _with_no_slash_at_its_end(address: str) -> str:
    """`address` with no slash at its end, since every path joined to one begins with its
    own."""
    return address.rstrip("/")


# What a setting that holds an address asked over HTTP is declared as.
AddressStr = Annotated[str, AfterValidator(
    an_address_over("http", "https", written_as=_AS_AN_HTTP_ADDRESS_IS_WRITTEN)
), AfterValidator(_with_no_slash_at_its_end)]


def a_route_over(placeholder: str) -> Callable[[str], str]:
    """What answers a route as it was written, and raises `ValueError` where it does
    not begin with a slash, since the address it is joined to ends in none, or where its
    braces do not close, or hold anything but `placeholder`. One that names nothing is
    handed on: it is a route that is the same whatever is asked about."""
    def as_it_was_written(route: str) -> str:
        if not route.startswith("/"):
            raise ValueError(f"a route begins with a slash, and this one is {route!r}")

        try:
            named = [(name, written, converted)
                     for _, name, written, converted in Formatter().parse(route)
                     if name is not None]
        except ValueError as unread:
            raise ValueError(f"this is no route that can be read: {unread}") from unread

        others = sorted(name for name, written, converted in named
                        if name != placeholder or written or converted)

        if others:
            raise ValueError(f"a route may name {{{placeholder}}}, written just so, and "
                             f"nothing else, and this one names {others}")

        return route

    return as_it_was_written


def _carries_a_user(address: str) -> bool:
    """Whether `address` carries a user or a password. A client sends either alone in a
    token's place, as it does the two."""
    return "@" in urlsplit(address).netloc


def _one_with_no_password(address: str) -> str:
    """`address` as it was written, or a refusal where it carries a user or a password.
    Says neither."""
    if _carries_a_user(address):
        raise ValueError(
            "this address carries a user or a password, and what is asked there is asked "
            f"by a key of its own: write it as {_AS_AN_HTTP_ADDRESS_IS_WRITTEN}"
        )

    return address


# What a setting is declared as whose vendor's client asks by a key, and with a user or a
# password in the address sends that in the key's place, or finds no host. Nothing could
# ever be read there, and some of those clients say the whole address in their failures.
PasswordlessAddressStr = Annotated[AddressStr, AfterValidator(_one_with_no_password)]


def refuse_two_credentials(address: str, token: str, *, address_in: str, token_in: str) -> None:
    """Raises `ValueError` where `address` carries a user or a password and there is a
    `token` as well.

    For a vendor asked by either. By both, a client sends the address's and never the
    token, and the vendor's refusal then reads as a token that is wrong. Says the two
    settings they came from, `address_in` and `token_in`, and nothing of what either holds.
    """
    if token and _carries_a_user(address):
        raise ValueError(
            f"{address_in} carries a user or a password, which would be sent in place of "
            f"{token_in}: leave one of them out"
        )


def without_a_password(address: str, *, configured_in: str) -> str:
    """`address` without the user and the password it may carry, and without its query,
    where some clients read a password too. One that carries none of these is answered
    as it was written.

    `configured_in` is the setting the address came from, and is said in its place where
    a password cannot be told from the rest of it: one with a slash in it ends the host
    early, and an address with no scheme has no host at all.
    """
    if "@" not in address and "?" not in address:
        return address

    scheme = _ITS_SCHEME.match(address)

    if scheme is None:
        return f"what {configured_in} says"

    rest = address[scheme.end():]
    ends = _WHERE_THE_HOST_ENDS.search(rest)
    host_ends_at = ends.start() if ends is not None else len(rest)
    host, after = rest[:host_ends_at].rpartition("@")[2], rest[host_ends_at:]

    if "@" in after:
        return f"what {configured_in} says"

    return f"{scheme.group()}{host}{after.partition('?')[0]}"

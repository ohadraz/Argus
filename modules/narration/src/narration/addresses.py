"""Where Argus answers, as somebody outside it reaches it.

What a message in a channel and an executive synopsis link back to. Declared
here because both processes that write such a link - the relay, which posts to
a channel, and the worker, which writes the synopsis - install this package, and
what is said about an incident points at the same page whichever of them says
it.
"""

from __future__ import annotations

from core import DeclaredSettings
from pydantic import Field


class ArgusAddressSettings(DeclaredSettings):
    """The address Argus's own pages are reached at from outside."""

    # Configured rather than observed, as it is for everything that links into
    # itself: the relay never serves a request to learn a host from, and behind
    # a proxy the host a request arrived on is not the one a reader can click
    # anyway. Empty means a message carries no link, which is a demo without
    # one rather than a broken one in a channel.
    argus_base_url: str = Field(default="")

"""Where Argus answers, as somebody outside it reaches it.

What a message in a channel and an executive synopsis link back to. Declared
here because both processes that write such a link - the relay, which posts to
a channel, and the worker, which writes the synopsis - install this package, and
what is said about an incident points at the same page whichever of them says
it.

And the three addresses themselves, which the web process serves and which are
spelled here alone: a link is followed long after it is sent, so one written from
a second spelling is a dead one the day a route is renamed. A case in the web
pages' suite holds each to its route.
"""

from __future__ import annotations

from core import AddressStr, DeclaredSettings
from pydantic import Field


class ArgusAddressSettings(DeclaredSettings):
    """The address Argus's own pages are reached at from outside."""

    # Configured rather than observed, as it is for everything that links into
    # itself: the relay never serves a request to learn a host from, and behind
    # a proxy the host a request arrived on is not the one a reader can click
    # anyway. Empty means a message carries no link, which is a demo without
    # one rather than a broken one in a channel.
    argus_base_url: AddressStr = Field(default="")


def the_incident_page(argus_at: str, incident_id: str) -> str:
    """Where one incident is told as it goes. Under `argus_at`, or - where that is
    empty - as Argus's own pages address it, as the two below are."""
    return f"{argus_at}/incidents/{incident_id}"


def the_postmortem_page(argus_at: str, incident_id: str) -> str:
    """Where one incident's postmortem is read."""
    return f"{the_incident_page(argus_at, incident_id)}/postmortem"


def the_synopsis_file(argus_at: str, incident_id: str) -> str:
    """Where one incident's executive synopsis is downloaded."""
    return f"{the_incident_page(argus_at, incident_id)}/synopsis.pdf"

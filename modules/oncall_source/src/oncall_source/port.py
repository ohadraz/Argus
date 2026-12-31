"""The on-call platform, as Argus needs it: the port, in Argus's own words.

Optional, and behind one seam. A deployment may page through PagerDuty, through
something else, or through nothing - Grafana alone is enough to run Argus - so
everything above this port asks it questions without knowing which platform, if
any, answers. Each platform is one adapter named for its vendor, and only that
adapter knows a route, a header, an event name or a field.

Two ports, split by who begins: what the platform delivers
(`OnCallPlatformDeliveries`) and what it is asked (`OnCallPlatformReads`).

What crosses them is what a platform *said*, already translated: a
delivery is one of the few things Argus acts on or deliberately does not, and
the rule deciding which - only a person's resolution ends an incident - lives in
the adapter that can tell a person from an integration, not above it.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from datetime import datetime
from typing import Protocol

from core.models import Lifespan
from pydantic import BaseModel


class OnCallPlatformUnavailable(Exception):
    """The on-call platform gave no answer, whatever the reason.

    A refusal is among its causes - no credential held, one the platform turns
    away, an incident it does not hold - beside a platform nothing reaches and an
    answer that cannot be read. So it never says that asking again would fare
    better, and no loop may wait it out.

    Raised by whatever fetches the incident, which is where a vendor's failures
    are known by their own names. Everything above the fetch answers in this
    vocabulary instead, so a provider's SDK stops at the one function that
    imports it.

    An exception rather than an empty answer, because the whole purpose of this
    port is that "nobody responded" and "nobody could say" are different
    answers - and an incident with no acknowledgements already means the first.
    """


class OnCallDeliveryUnverified(Exception):
    """A delivery whose signature does not prove the platform sent it.

    Raised before anything in it is read, because what a delivery can say -
    that a person resolved an incident - ends one, and a forged one would end
    an incident nobody ended.
    """


class OnCallDeliveryUnreadable(Exception):
    """A delivery the platform signed, in none of its shapes.

    Apart from `OnCallDeliveryUnverified`, because the two say different things
    to whoever looks: that is the sender's identity, this is its input. Raised
    rather than read as nothing to act on, because a delivery nobody can read
    may be a person's resolution lost - and refused, the platform's own log of
    failed deliveries is where whoever configured the subscription finds out.
    """


class ResolvedByAPerson(BaseModel):
    """A person resolved the platform's incident: the one delivery Argus acts on.

    `by` is the person as the platform names them, which is how the account
    credits them.
    """

    platform_incident: str
    by: str


class ResolvedWithoutAPerson(BaseModel):
    """The platform's incident resolved, and nobody decided it.

    The monitor's integration clearing its alert - a metrics signal, and Argus
    reads recovery from the metrics itself - or automation and timeouts, which
    the platform names nobody for. `resolved_by` is what it did name, kept for
    the log; `None` where it named nothing.
    """

    platform_incident: str
    resolved_by: str | None


class Merged(BaseModel):
    """The platform's incident was merged into another.

    Not an ending: the incident moved. Its alerts went with it, so a person
    later resolving `into` is found through them like any other resolution.
    """

    platform_incident: str
    into: str


class Reopened(BaseModel):
    """The platform's incident was reopened."""

    platform_incident: str


class PagedIncident(BaseModel):
    """One of the platform's incidents, and when it was open.

    The span is what ties it to an Argus incident once a key no longer can:
    every firing of an alert group pages under the group's one key, and the
    platform incident a firing opened is the one open while it was going on.
    """

    id: str
    lifespan: Lifespan


class Acknowledgement(BaseModel):
    """One person taking an incident: when, who, and what they were called.

    Argus's object, not a provider's. An on-call provider publishes the moment
    and the identifier in one place - on the incident, or in its log - and the
    title on the person, and putting all three here is the adapter's work -
    which leaves everything above it with one object to read instead of two to
    join.

    The responder is an identifier and not a name: it is enough to tell two
    responders apart, and a document about an incident has no business naming
    people. `job_title` is absent where the provider holds none for them, or
    would not say - nothing above can price or print either, so the two arrive
    the same way.
    """

    at: datetime
    responder_id: str
    job_title: str | None


class ReportedIncident(BaseModel):
    """One incident as the provider holds it.

    Both instants are the provider's, not Argus's. They are the same incident
    and should agree, but the span `engagement_with` measures is the one the
    acknowledgements sit inside, and mixing two clocks to measure it is how a
    negative duration happens.

    `began_at` is carried and nothing computes from it: what `engagement_with`
    measures starts at an acknowledgement, and the incident's own start is what
    makes the gap between the two visible to anyone reading one of these.
    """

    began_at: datetime
    ended_at: datetime
    acknowledgements: list[Acknowledgement]


class Irrelevant(BaseModel):
    """Anything else the platform said, named by its own event."""

    event: str


# What a delivery turned out to say.
type Delivery = ResolvedByAPerson | ResolvedWithoutAPerson | Merged | Reopened | Irrelevant


class OnCallPlatformDeliveries(Protocol):
    """What the on-call platform delivers, for the one process that hears it.

    Apart from what the platform is asked (`OnCallPlatformReads`): a delivery is
    believed under a secret, and a process that only asks has none.
    """

    def parse_delivery(self, body: bytes, headers: Mapping[str, str]) -> Delivery:
        """What one delivery says, once its signature proves who sent it.

        Raises `OnCallDeliveryUnverified` for a delivery the platform did not
        sign as it arrived - before any of it is read - and
        `OnCallDeliveryUnreadable` for one it did, in none of its shapes."""
        ...


class OnCallPlatformReads(Protocol):
    """The on-call platform, for the questions Argus asks it.

    Every question that reaches the platform's API raises `OnCallPlatformUnavailable`
    when it cannot be answered, so a caller can tell "the platform said no"
    from "the platform could not be asked".
    """

    @property
    def name(self) -> str:
        """The platform's name, as people know it: where a person's report
        through it is said to have come from, and the source the incident's
        references file its incidents under."""
        ...

    def keys_of(self, platform_incident: str) -> list[str]:
        """The keys the incident's senders stamped on it."""
        ...

    def incidents_for(self, keys: Iterable[str]) -> list[PagedIncident]:
        """Every one of the platform's incidents carrying any of these keys,
        however long ago it was open."""
        ...

    def resolution_note(self, platform_incident: str) -> str | None:
        """What the person wrote when they resolved it, or `None`."""
        ...

    def reported_incident(self, platform_incident: str) -> ReportedIncident:
        """The incident as the platform holds it, for engagement."""
        ...

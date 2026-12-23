"""How an event leaves the component that says it: the publisher it goes to,
the default that reaches no one, and the narrator that holds the incident and
the publisher for a function with no other use for them.

Internal to `incident_events`, which re-exports what a caller outside the
package names.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Protocol

from core.telemetry import ARGUS_INCIDENT_ID

from incident_events.stream import IncidentEvent

_logger = logging.getLogger(__name__)


class Publisher(Protocol):
    """Where an event goes. Says nothing about how it travels.

    In-process dispatch today, a broker later: the point of the Protocol is
    that neither the components publishing nor the readers of what was
    recorded can tell the difference.
    """

    # Positional-only: a publisher is called with the event and nothing else,
    # so any single-argument function is one, whatever it happens to have
    # named its parameter.
    def __call__(self, event: IncidentEvent, /) -> None: ...


def nobody(event: IncidentEvent) -> None:
    """The default: publishing that reaches no one.

    A component publishes whether or not anything is listening, and behaves
    identically either way - which is easiest to guarantee when the ordinary
    default is nobody listening at all.
    """


def publish(event: IncidentEvent, publisher: Publisher = nobody) -> None:
    """Hands one event to a publisher, and fails only for a lost run.

    One of the few places in this codebase where an exception is caught and
    not raised again, each with a reason of its own written beside it. This
    one's is that the account of the work is never part of the work. An
    incident that would have resolved must
    resolve even when nobody could write down that it was resolving, so a
    subscriber having a bad day costs the story a line and costs the
    investigation nothing.

    Logged at warning rather than silently, so a stream that has stopped
    recording is discoverable without reading the page and noticing a gap.

    All but a store refusing the write because the run was lost
    (`core.RunLost`), which is no bad day: the walk publishing no longer
    holds its run, and is told so here as every other write would tell it. A
    publisher that writes on a connection somebody else holds writes inside
    `postgres.atomic`, which is what says it so.
    """
    try:
        publisher(event)
    except Exception:
        _say_unpublished(type(event).__name__, event.incident_id)


class Narrator:
    """Everything one incident says about itself, in one place.

    A component that narrates does two things at every step: name the incident
    the event belongs to, and hand it to whoever is listening. Both are the
    same for every event it will ever publish, so both are held once here, and
    a call names the incident by asking this for it - which is what keeps an
    incident id from being threaded through every function that has something
    to report.

    Handed to a function that would be handed the incident only to say
    something. One that has the incident anyway - the walk's state, an
    attempt, a row it is writing - builds its event and publishes it.

    Nothing here can fail, but for a lost run: the event is built here, under
    the promise `publish` makes, and a narrator with no publisher reaches
    nobody by design. A component holding one behaves identically whether or
    not anybody is listening (spec §4 principle 8), and that is easiest to
    guarantee when the ordinary default is that nobody is.
    """

    def __init__(self, incident_id: str, publisher: Publisher = nobody) -> None:
        self._incident_id = incident_id
        self._publisher = publisher

    @property
    def incident_id(self) -> str:
        """The incident this narrates, for the events said through it to name."""
        return self._incident_id

    def say[**P](self, event: Callable[P, IncidentEvent], /,
                 *args: P.args, **about: P.kwargs) -> None:
        """Publishes one event about this incident.

        The event type is passed rather than an instance, so that the event is
        built here: one its own rules refuse costs the story a line, as one the
        publisher refuses does, and not the work it describes. Typed by that
        type's own fields, so a field misspelled, missing or of the wrong kind
        is mypy's to refuse, at the call.

        The incident is one of those fields, named by the call. One that names
        another is published nowhere: the line would stand in the account of
        an incident it is not about, and nothing further down would refuse it.
        """
        try:
            said = event(*args, **about)
        except Exception:
            _say_unpublished(getattr(event, "__name__", repr(event)), self._incident_id)

            return

        if said.incident_id != self._incident_id:
            _logger.warning("event names another incident", extra={
                "event": type(said).__name__, ARGUS_INCIDENT_ID: self._incident_id,
                "incident_named": said.incident_id
            })

            return

        publish(said, self._publisher)

    def holding(self) -> tuple[Narrator, Callable[[], None]]:
        """A narrator for this incident whose events wait, and what publishes
        them where this one would have, in the order they were said.

        For an account that is true only once something later is decided: a
        read the model may yet not be shown says it was read only if it was
        shown. Never published, what waits is never said.
        """
        held: list[IncidentEvent] = []

        def release() -> None:
            for event in held:
                publish(event, self._publisher)

            held.clear()

        return Narrator(self._incident_id, held.append), release


def _say_unpublished(event: str, incident_id: str) -> None:
    """Says at warning, with the failure being handled, that an event was
    not published: refused by its own rules, or by what it was handed to.

    The incident is named here as well as stamped: a publish before any work
    on the incident has begun - its alert acknowledged - has no baggage to
    stamp it from.
    """
    _logger.warning("event could not be published", exc_info=True, extra={
        "event": event, ARGUS_INCIDENT_ID: incident_id
    })

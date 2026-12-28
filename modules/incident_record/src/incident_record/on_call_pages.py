"""Which Argus incidents an on-call platform's page is about, and which of the
platform's pages are about one incident.

The first is asked when a person resolves the page, not when the alert arrived.
Grafana pages the platform and Argus at the same moment, so at intake the
platform's page may not exist yet; by the time somebody resolves it, it does. It
is found through the keys its senders stamped on it - which a merge carries over to the
page merged into - among the incidents going on while the page was open, and
by the platform's own id where an earlier match already linked it.

The second is asked when an incident is written up, for the page whose response
is reported. The two treat a link already recorded differently, and each says
why where it is.

A decision about incidents rather than about a delivery, so it is the record's
and not the web application's: any process that hears from the platform asks
it the same way. Nothing here knows which platform answered, or reads it - the
page's keys arrive as values, and when it was open and what the platform holds
under a key arrive as callables, which installs no on-call port here.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Protocol

from core.models import NOTIFICATION_KEY, ON_CALL_INCIDENT, Lifespan, Reference

from incident_record.incident_names import IncidentNames
from incident_record.incident_reads import IncidentReads


class ReadPagesLife(Protocol):
    """When an on-call platform's page was open, read only when it is asked
    for: the read is a call to the platform, made only where an incident holds
    one of the page's keys."""

    def __call__(self) -> Lifespan: ...


class ReadPagesUnder(Protocol):
    """The on-call platform's pages opened under any of `keys`: each one's id
    against when it was open. A call to the platform, and whatever it raises
    where the platform cannot be read is raised to whoever asked."""

    def __call__(self, keys: Sequence[str], /) -> Mapping[str, Lifespan]: ...


def incidents_a_page_is_about(names: IncidentNames,
                              page: str,
                              keys: Sequence[str],
                              the_pages_life: ReadPagesLife) -> list[str]:
    """The Argus incidents the platform's page `page` is about, each once.

    Those an earlier read already linked to it, and those holding one of its
    `keys` that were going on while it was open. A key alone names no
    incident: every firing of an alert group pages under the group's one key,
    so an alert that stopped and started again leaves an older incident
    holding the key of a page opened long after it ended - and resolving that
    one would leave the incident the page was about still open.

    A link adds to what the keys match and never stands in for it. A page can
    stay open across several incidents, so one linked to it says nothing of the
    others, and a person resolving the page ends every one.

    `the_pages_life` is read at most once, and only where some incident holds
    one of the keys. Most pages are about incidents Argus never opened, and a
    platform that cannot say when its page was open must not fail a resolution
    the link alone settled. Where it is read and fails, the failure is raised:
    a person's word lost to a blip is worse than one asked for again.
    """
    linked = names.incidents_known_as(ON_CALL_INCIDENT, [page])
    keyed = names.incidents_known_as(NOTIFICATION_KEY, keys)

    if keyed:
        open_while = the_pages_life()
        keyed = [incident for incident in keyed if incident.lifespan.overlaps(open_while)]

    return list(dict.fromkeys(incident.id for incident in [*linked, *keyed]))


def pages_about_an_incident(names: IncidentNames,
                            incidents: IncidentReads,
                            incident_id: str,
                            *,
                            platform: str,
                            pages_under: ReadPagesUnder) -> list[str]:
    """The pages of the on-call platform named `platform` that this incident may
    be the one behind: none, one, or - where nothing can tell them apart -
    several.

    Those already linked to it, and then the platform is not asked. Otherwise
    those opened under a key the monitor paged under that were open while this
    incident was going on: a key is an alert group's, and every firing of the
    group opened a page under it, so a page that closed before this incident
    began was another firing's. One found is linked, so the next question goes
    straight to it; several are not, since linking them would be choosing.

    A link stands in for what the keys match, rather than adding to it: it
    already says whose response is this incident's, and another page under the
    same key could only turn that one answer into several nobody can tell apart.
    """
    linked = names.values_for(incident_id, ON_CALL_INCIDENT)

    if linked:
        return linked

    keys = names.values_for(incident_id, NOTIFICATION_KEY)
    incident = incidents.standing(incident_id)

    if not keys or incident is None:
        return []

    found = [page for page, open_while in pages_under(keys).items()
             if open_while.overlaps(incident.lifespan)]

    if len(found) == 1:
        names.give(incident_id, [
            Reference(source=platform, kind=ON_CALL_INCIDENT, value=found[0])
        ])

    return found

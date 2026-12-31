"""The on-call platform's port, answered from memory.

Everything it says is what the port promises and its suite pins over both
adapters:
- a delivery signed with its secret, as it arrived, is what it says; any other
  is `OnCallDeliveryUnverified`, before a byte of it is read, and one so signed
  that is no delivery of its own writing is `OnCallDeliveryUnreadable`. Holding
  no secret, it refuses every delivery;
- an incident it holds answers with its keys, its resolution note and itself as
  reported; one it does not hold, or every one where nothing reaches it, is
  `OnCallPlatformUnavailable`, and so is one still open asked for as reported,
  which has no end to measure a response against;
- incidents are found by any key they carry, each once, with when it was open.
"""

from __future__ import annotations

import hmac
import json
from collections.abc import Iterable, Mapping
from typing import Final

from core.models import Lifespan
from oncall_source import (
    Acknowledgement,
    Delivery,
    Irrelevant,
    Merged,
    OnCallDeliveryUnreadable,
    OnCallDeliveryUnverified,
    OnCallPlatformUnavailable,
    PagedIncident,
    Reopened,
    ReportedIncident,
    ResolvedByAPerson,
    ResolvedWithoutAPerson,
)

from oncall_source_double.deliveries import KIND, SIGNATURE_HEADER, headers_signing
from oncall_source_double.state import HeldIncident, OnCallState

_DELIVERIES: Final[Mapping[str, type[Delivery]]] = {
    kind.__name__: kind
    for kind in (ResolvedByAPerson, ResolvedWithoutAPerson, Merged, Reopened, Irrelevant)
}


class InMemoryOnCall:
    """An on-call platform held in memory, answering `OnCallPlatformDeliveries` and
    `OnCallPlatformReads`.

    `secret` is what a delivery must be signed with to be believed.
    `unreachable` builds a platform nothing reaches: every question of its
    incidents is `OnCallPlatformUnavailable`.

    Refuses, as it is built, a seed no platform could hold: two incidents under
    one id, or two people - the platform would hold one, and which would be a
    guess; an incident ending before it began; and an acknowledgement before
    its incident began or after it ended.
    """

    def __init__(self, state: OnCallState, *, secret: str, unreachable: bool = False) -> None:
        _refuse_what_no_platform_holds(state)

        self._name = state.name
        self._incidents = {incident.id: incident for incident in state.incidents}
        self._titles = {responder.id: responder.job_title for responder in state.responders}
        self._secret = secret
        self._unreachable = unreachable

    @property
    def name(self) -> str:
        return self._name

    def parse_delivery(self, body: bytes, headers: Mapping[str, str]) -> Delivery:
        self._verify(body, headers)

        # `AttributeError` too: a body that is JSON and no object meets `.pop`
        # on something that has none, or one that takes no name.
        try:
            sent = json.loads(body)

            return _DELIVERIES[sent.pop(KIND)].model_validate(sent)
        except (AttributeError, LookupError, TypeError, ValueError) as unreadable:
            raise OnCallDeliveryUnreadable(repr(unreadable)) from unreadable

    def keys_of(self, platform_incident: str) -> list[str]:
        return list(self._held(platform_incident).keys)

    def incidents_for(self, keys: Iterable[str]) -> list[PagedIncident]:
        self._reached()
        asked = set(keys)

        return [
            PagedIncident(id=incident.id,
                          lifespan=Lifespan(began_at=incident.began_at,
                                            ended_at=incident.ended_at))
            for incident in self._incidents.values()
            if asked.intersection(incident.keys)
        ]

    def resolution_note(self, platform_incident: str) -> str | None:
        return self._held(platform_incident).resolution_note

    def reported_incident(self, platform_incident: str) -> ReportedIncident:
        incident = self._held(platform_incident)

        if incident.ended_at is None:
            raise OnCallPlatformUnavailable(
                f"{platform_incident} is still open, so there is no end to measure a "
                f"response against"
            )

        return ReportedIncident(
            began_at=incident.began_at,
            ended_at=incident.ended_at,
            acknowledgements=[
                Acknowledgement(at=taken.at, responder_id=taken.responder_id,
                                job_title=self._titles.get(taken.responder_id))
                for taken in incident.acknowledgements
            ]
        )

    def _held(self, platform_incident: str) -> HeldIncident:
        """The incident, or `OnCallPlatformUnavailable` for one it does not hold."""
        self._reached()
        incident = self._incidents.get(platform_incident)

        if incident is None:
            raise OnCallPlatformUnavailable(f"no incident {platform_incident} is held")

        return incident

    def _reached(self) -> None:
        if self._unreachable:
            raise OnCallPlatformUnavailable("the platform is not reachable")

    def _verify(self, body: bytes, headers: Mapping[str, str]) -> None:
        # An empty secret refuses everything: anybody can sign under it.
        if not self._secret:
            raise OnCallDeliveryUnverified("no secret is held, so no delivery can be trusted")

        # Header names are case-insensitive, and a web framework may hand them
        # over lower-cased.
        signature = next((value for name, value in headers.items()
                          if name.lower() == SIGNATURE_HEADER.lower()), None)
        expected = headers_signing(body, self._secret)[SIGNATURE_HEADER]

        if signature is None or not hmac.compare_digest(signature, expected):
            raise OnCallDeliveryUnverified("the delivery is not signed with this double's secret")


def _refuse_what_no_platform_holds(state: OnCallState) -> None:
    incidents = [incident.id for incident in state.incidents]
    people = [responder.id for responder in state.responders]

    if len(set(incidents)) != len(incidents):
        raise ValueError(f"two incidents are held under one id: {incidents}")

    if len(set(people)) != len(people):
        raise ValueError(f"two people are held under one id: {people}")

    for incident in state.incidents:
        if incident.ended_at is not None and incident.ended_at < incident.began_at:
            raise ValueError(f"{incident.id} ends before it began")

        for taken in incident.acknowledgements:
            if taken.at < incident.began_at or (incident.ended_at is not None
                                                and taken.at > incident.ended_at):
                raise ValueError(
                    f"{incident.id} was acknowledged at {taken.at}, outside the time it was open"
                )

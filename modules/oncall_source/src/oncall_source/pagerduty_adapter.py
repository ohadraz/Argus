"""The one place PagerDuty is known by name.

The provider is read through its own SDK rather than a hand-built request, so
what a suite exercises is what a real account would: the library's request
building, its authentication header, its error vocabulary. Aiming it is one
setting - the seam sits *below* the SDK, exactly as it does for the Anthropic
and Stripe clients - which is what makes `pagerduty_double` a stand-in rather
than a second implementation.

Nothing above this module imports `pagerduty`, and nothing above it sees a
PagerDuty error: a provider that cannot be read leaves here as
`OnCallUnavailable`, which is the vocabulary the rest of Argus answers in.

One thing the SDK will not do is speak plain HTTP - it refuses any base URL
that is not `https://`. That is right for a real account and is why the double
answers TLS, with a certificate it mints at startup; whether that certificate
is checked is a setting, true everywhere but against the double.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Iterable, Iterator, Mapping
from contextlib import contextmanager
from datetime import datetime
from typing import Any, Final

from core import parse_iso, said_with_its_type, where_out_of_shape
from core.models import Lifespan
from pagerduty import Error as PagerDutyError
from pagerduty import RestApiV2Client
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from oncall_source.engagement import (
    Acknowledgement,
    OnCallUnavailable,
    ReportedIncident,
)
from oncall_source.pagerduty_settings import PagerDutySettings
from oncall_source.pagerduty_webhooks import parse_delivery
from oncall_source.platform import Delivery, PagedIncident

logger = logging.getLogger(__name__)

# The platform's name, as people know it: what a reader is told a person's
# resolution came from, and the source its incidents are filed under among an
# incident's references. Changing its spelling orphans every one already filed.
PAGERDUTY: Final = "PagerDuty"

# How a client is built. Injected rather than constructed outright so that a
# test can assert the case that matters most here - that a deployment holding
# no credential builds nothing at all - without a network, and without
# monkeypatching a name this module imported.
type ClientOf = Callable[..., RestApiV2Client]

# The resources this reads. Paths rather than URLs: the client joins them to
# whichever base address it was built with, which is the whole point of aiming
# that address at the double. Two of them, because a title is held on the person
# and not on the acknowledgement they made.
AN_INCIDENT: Final = "/incidents/{incident_id}"
A_USER: Final = "/users/{responder_id}"

# How an incident is reported. `acknowledgements` carries one entry per
# acknowledgement - not per person - each naming when it happened and who made
# it, and PagerDuty publishes no matching moment for letting an incident go.
ACKNOWLEDGEMENTS: Final = "acknowledgements"
ACKNOWLEDGED_AT: Final = "at"
ACKNOWLEDGER: Final = "acknowledger"
ID: Final = "id"

# What a person is called, on the person. Free text an administrator typed:
# nothing here parses it, and whatever comes to price these minutes will have
# to match it rather than assume a taxonomy.
JOB_TITLE: Final = "job_title"

# When the incident began and ended. `resolved_at` is absent from an incident
# that has not resolved, and `last_status_change_at` is the moment it last
# moved - which for a resolved incident is that same resolution, and for an open
# one is not an end at all. `status` says which it is.
STATUS: Final = "status"
RESOLVED: Final = "resolved"
CREATED_AT: Final = "created_at"
RESOLVED_AT: Final = "resolved_at"
LAST_STATUS_CHANGE_AT: Final = "last_status_change_at"

# What a person's resolution needs. The keys an incident carries are its alerts'
# - one per alert, several once incidents were merged into it, since their
# alerts move with them. The incident list is asked by key, which PagerDuty
# matches against those same alert keys, resolved incidents included.
ALERTS_OF_AN_INCIDENT: Final = "/incidents/{incident_id}/alerts"
ALERT_KEY: Final = "alert_key"
INCIDENT_LIST: Final = "/incidents"
INCIDENT_KEY: Final = "incident_key"
# How the list is told to reach past `since`'s default of a month back.
DATE_RANGE: Final = "date_range"
EVERY_DATE: Final = "all"

# Where what a person wrote when they resolved the incident is kept: among the
# incident's notes, as one more note, marked only by the prefix PagerDuty writes
# into it. See `resolution_note` for why that prefix is relied on.
NOTES_ON_AN_INCIDENT: Final = "/incidents/{incident_id}/notes"
CONTENT: Final = "content"
RESOLUTION_NOTE_PREFIX: Final = "Resolution Note: "

# What reading an answer in a shape other than the ones above raises: a field
# missing, a value of another kind than the field holds, a moment that is no
# moment. Where an answer is read, each is `OnCallUnavailable` - never a raw
# error, which no caller catches: reading an incident, it fails the postmortem's
# step and with it the whole write-up, and reading what a person's resolution
# needs, it answers the platform's delivery with a fault of Argus's own. Where
# only a person's title is read, each is a title nobody knows (`_title_held_by`).
_A_SHAPE_THIS_CANNOT_READ: Final = (AttributeError, LookupError, TypeError, ValueError)


class _PagerDutysShape(BaseModel):
    """A slice of one of PagerDuty's answers as its REST API documents it: the
    fields read here, by PagerDuty's own names, and nothing else.

    No union but `X | None` and no mapping, so `where_out_of_shape` names each
    place by PagerDuty's names alone."""

    model_config = ConfigDict(frozen=True, extra="ignore")


class _Dated(_PagerDutysShape):
    """An incident, for when it began and, once resolved, when it ended."""

    created_at: str | None = Field(default=None, alias=CREATED_AT)
    resolved_at: str | None = Field(default=None, alias=RESOLVED_AT)


class _ListedIncident(_Dated):
    """An incident in the list asked by key: which one it is, and when."""

    id: str = Field(alias=ID)


class _Acknowledger(_PagerDutysShape):
    """Who made an acknowledgement - nobody, where the provider did not name
    them."""

    id: str | None = Field(default=None, alias=ID)


class _Acknowledgement(_PagerDutysShape):
    """One acknowledgement: when it was made, and by whom. Its moment is read
    only once its acknowledger is found named."""

    at: str | None = Field(default=None, alias=ACKNOWLEDGED_AT)
    acknowledger: _Acknowledger = Field(default_factory=_Acknowledger, alias=ACKNOWLEDGER)


class _Incident(_Dated):
    """One incident: whether it is resolved, its last move, and every
    acknowledgement made of it."""

    status: str | None = Field(default=None, alias=STATUS)
    last_status_change_at: str | None = Field(default=None, alias=LAST_STATUS_CHANGE_AT)
    acknowledgements: list[_Acknowledgement] = Field(default_factory=list,
                                                     alias=ACKNOWLEDGEMENTS)


class _Alert(_PagerDutysShape):
    """One of an incident's alerts, for the key its sender stamped on it."""

    alert_key: str | None = Field(default=None, alias=ALERT_KEY)


class _Note(_PagerDutysShape):
    """One note on an incident, for what it says."""

    content: str | None = Field(default=None, alias=CONTENT)


class _User(_PagerDutysShape):
    """A person, for what they are called."""

    job_title: str | None = Field(default=None, alias=JOB_TITLE)


class PagerDuty:
    """The on-call platform, when it is PagerDuty.

    Holds what each question needs and asks it through the functions below,
    which are where PagerDuty's API is known. Built only for a deployment that
    holds a key - see `pagerduty_from`.

    The webhook secret is given separately from the reading credential because
    only the process receiving deliveries holds it: the worker reads PagerDuty
    and never hears from it.
    """

    def __init__(self,
                 settings: PagerDutySettings,
                 webhook_secret: str,
                 client_of: ClientOf = RestApiV2Client) -> None:
        self._settings = settings
        self._webhook_secret = webhook_secret
        self._client_of = client_of

    @property
    def name(self) -> str:
        return PAGERDUTY

    def parse_delivery(self, body: bytes, headers: Mapping[str, str]) -> Delivery:
        return parse_delivery(body, headers, self._webhook_secret)

    def keys_of(self, platform_incident: str) -> list[str]:
        return keys_of(platform_incident, self._settings, self._client_of)

    def incidents_for(self, keys: Iterable[str]) -> list[PagedIncident]:
        return incidents_for(keys, self._settings, self._client_of)

    def resolution_note(self, platform_incident: str) -> str | None:
        return resolution_note(platform_incident, self._settings, self._client_of)

    def reported_incident(self, platform_incident: str) -> ReportedIncident:
        return reported_incident(platform_incident, self._settings, self._client_of)


def pagerduty_from(settings: PagerDutySettings,
                   webhook_secret: str,
                   client_of: ClientOf = RestApiV2Client) -> PagerDuty | None:
    """PagerDuty as the on-call platform, or `None` where the deployment has none.

    PagerDuty is optional - Grafana alone is enough to run Argus - and a
    deployment holding no key has no on-call platform at all. `None` is how that
    reaches every caller, and nothing is built on the way to saying it.
    """
    if not settings.pagerduty_api_key:
        return None

    return PagerDuty(settings, webhook_secret, client_of)


def keys_of(incident_id: str,
            settings: PagerDutySettings,
            client_of: ClientOf = RestApiV2Client) -> list[str]:
    """The keys the incident's senders stamped on it: each alert's key.

    Across every page. PagerDuty answers an incident's alerts 25 at a time,
    and an incident others were merged into carries every alert they did - so
    a first page alone would leave off keys, and with them the Argus incidents
    a person's resolution should reach. `list_all` is the SDK's own read of
    every page.

    Raises `OnCallUnavailable` when the alerts cannot be read, which is a
    different answer from an incident carrying none.
    """
    try:
        with (_a_client(settings, client_of) as client,
              _in_a_shape_this_reads("an incident's alerts", "alert")):
            alerts = client.list_all(ALERTS_OF_AN_INCIDENT.format(incident_id=incident_id))

            return [
                key
                for alert in alerts
                if (key := _Alert.model_validate(alert).alert_key)
            ]
    except PagerDutyError as error:
        raise OnCallUnavailable(f"the on-call provider could not be read: {error}") from error


def incidents_for(keys: Iterable[str],
                  settings: PagerDutySettings,
                  client_of: ClientOf = RestApiV2Client) -> list[PagedIncident]:
    """Every incident carrying any of these keys, with when each was open -
    one carrying several of them once.

    Every one rather than the first, because a key is an alert group's and
    every firing of the group opened an incident under it; which of them an
    Argus incident is, is told by when each was open, and that is the caller's
    to weigh. One list per key, since the list takes one at a time.

    Across every date and every page. The list reaches back a month unless told
    otherwise, and an incident is written up whenever it ends; and it answers
    25 at a time, oldest first, so its first page of a busy key is the
    incidents least likely to be the one asked about. `list_all` is the SDK's
    own read of every page.
    """
    found: dict[str, PagedIncident] = {}

    with _a_client(settings, client_of) as client:
        for key in keys:
            try:
                with _in_a_shape_this_reads("the incidents under a key", "incident"):
                    listed = client.list_all(
                        INCIDENT_LIST, params={INCIDENT_KEY: key, DATE_RANGE: EVERY_DATE}
                    )

                    for each in listed:
                        incident = _ListedIncident.model_validate(each)
                        found.setdefault(incident.id, PagedIncident(
                            id=incident.id,
                            lifespan=Lifespan(
                                began_at=_began_at(incident),
                                ended_at=(parse_iso(incident.resolved_at)
                                          if incident.resolved_at else None)
                            )
                        ))
            except PagerDutyError as error:
                raise OnCallUnavailable(
                    f"the on-call provider could not be read: {error}"
                ) from error

    return list(found.values())


def resolution_note(incident_id: str,
                    settings: PagerDutySettings,
                    client_of: ClientOf = RestApiV2Client) -> str | None:
    """What the person wrote when they resolved the incident, or `None`.

    PagerDuty has no field linking a resolution to its note. The resolve log
    entry carries no note; the note is a separate note on the incident, like
    any written while it was going on; and the webhook carries neither. What
    marks it is the prefix PagerDuty writes into it, and that is what this
    relies on - as PagerDuty's own community manager recommends (May 2025),
    calling the missing field a logged bug with no timeline (Feb 2026):
    https://community.pagerduty.com/ask-a-product-question-2/i-am-interested-in-a-report-or-list-of-all-of-my-incident-resolution-notes-624
    https://community.pagerduty.com/ask-a-product-question-2/unable-to-retrieve-resolution-note-for-an-automated-incident-workflow-step-842

    Not "the latest note", the workaround that second thread accepted: resolved
    without a note, it would present something written mid-incident as what the
    person said when they ended it. The prefix is undocumented wording, and if
    PagerDuty changes it this finds no note - never a wrong one.

    The prefix is PagerDuty's, not the person's, so it is not part of what they
    said.
    """
    with _a_client(settings, client_of) as client:
        notes = _read(client, NOTES_ON_AN_INCIDENT.format(incident_id=incident_id))

    with _in_a_shape_this_reads("an incident's notes", "note"):
        for note in notes:
            content = _Note.model_validate(note).content or ""

            if content.startswith(RESOLUTION_NOTE_PREFIX):
                return content.removeprefix(RESOLUTION_NOTE_PREFIX).strip() or None

    return None


@contextmanager
def _in_a_shape_this_reads(what: str, one: str) -> Iterator[None]:
    """Reading `what` from an answer the provider gave, or `OnCallUnavailable`
    where the answer is in a shape this cannot read - said, where one of the
    `_PagerDutysShape` models refused it, by where in the answer, and `one` is
    what each of them reads: "incident", "alert", "note".

    A listing is asked inside it, because the SDK reads each page as it asks
    for the next, and a page in a shape it cannot read fails there raw. Any
    other asking inside it is answered before it reaches here: the provider's
    refusal of a listing passes untouched, as PagerDuty's own error, and is
    said by its caller; a person's title is read where it is asked
    (`_title_held_by`).
    """
    try:
        yield
    except ValidationError as error:
        raise OnCallUnavailable(
            f"the on-call provider reported {what} in a shape this cannot read: at "
            f"{where_out_of_shape(error, one)}"
        ) from error
    except _A_SHAPE_THIS_CANNOT_READ as error:
        raise OnCallUnavailable(
            f"the on-call provider reported {what} in a shape this cannot read: "
            f"{said_with_its_type(error)}"
        ) from error


@contextmanager
def _a_client(settings: PagerDutySettings, client_of: ClientOf) -> Iterator[RestApiV2Client]:
    """A client for one question, closed once it is answered.

    Closed rather than dropped: the SDK's client holds its connections open
    for the next request, and one built per question and never closed leaves
    each question's connection open until the collector happens on it.
    """
    client = _the_client(settings, client_of)

    try:
        yield client
    finally:
        client.close()


def _the_client(settings: PagerDutySettings, client_of: ClientOf) -> RestApiV2Client:
    """A client aimed where the settings say, holding their credential."""
    return client_of(
        settings.pagerduty_api_key,
        verify=settings.pagerduty_verify_tls,
        **({"base_url": settings.pagerduty_base_url}
           if settings.pagerduty_base_url
           else {})
    )


def _read(client: RestApiV2Client, path: str, **request: Any) -> Any:
    """One resource, or `OnCallUnavailable` in Argus's words."""
    try:
        return client.rget(path, **request)
    except PagerDutyError as error:
        raise OnCallUnavailable(f"the on-call provider could not be read: {error}") from error


def reported_incident(incident_id: str,
                      settings: PagerDutySettings,
                      client_of: ClientOf = RestApiV2Client) -> ReportedIncident:
    """One incident as the on-call provider holds it.

    Raises `OnCallUnavailable` for anything the provider fails to answer, and
    for a deployment holding no credential at all. The distinction the caller
    needs is between "nobody acknowledged it" and "nobody could say", and an
    exception is the only way a reading can say the second.
    """

    if not settings.pagerduty_api_key:
        raise OnCallUnavailable(
            "no on-call credential is configured, so who responded cannot be "
            "read"
        )

    with _a_client(settings, client_of) as client:
        reported = _read(client, AN_INCIDENT.format(incident_id=incident_id))

        with _in_a_shape_this_reads("the incident", "incident"):
            return _as_an_incident(_Incident.model_validate(reported), client)


def _as_an_incident(reported: _Incident, client: RestApiV2Client) -> ReportedIncident:
    """One incident as PagerDuty reported it, read into Argus's own object.

    Each acknowledgement costs a second request, for the title of the person
    who made it. One per acknowledgement rather than one per person: an
    incident carries one or two of them, and deduplicating here would put the
    rule about who counts as a responder in two places.

    An acknowledgement whose acknowledger the provider did not name is dropped
    rather than counted: it would be a responder nobody can tell apart from
    another, which is the one thing the count depends on.
    """
    return ReportedIncident(
        began_at=_began_at(reported),
        ended_at=_ended_at(reported),
        acknowledgements=[
            Acknowledgement(
                at=_acknowledged_at(acknowledgement),
                responder_id=responder_id,
                job_title=_title_held_by(responder_id, client)
            )
            for acknowledgement in reported.acknowledgements
            if (responder_id := acknowledgement.acknowledger.id)
        ]
    )


def _acknowledged_at(acknowledgement: _Acknowledgement) -> datetime:
    """When the provider says an acknowledgement was made.

    An acknowledgement it named somebody on but gave no moment is one nobody
    can place against the incident, and the response it is part of cannot be
    measured - which is "nobody could say", not a responder taken at no time.
    """
    if not acknowledgement.at:
        raise OnCallUnavailable(
            "the on-call provider reported an acknowledgement with no moment, so "
            "when its responder took the incident cannot be read"
        )

    return parse_iso(acknowledgement.at)


def _title_held_by(responder_id: str, client: RestApiV2Client) -> str | None:
    """What the provider calls this person, or nothing.

    Nothing covers a person with no title on record, a lookup the provider
    refused and a person it answered in a shape this cannot read, because none
    of them can be printed and none can be priced. Failing the whole reading
    over either of the last two would throw away a measurement already made -
    somebody acknowledged this incident at a known moment - in exchange for a
    description.
    """
    try:
        user = client.rget(A_USER.format(responder_id=responder_id))
        # A `ValidationError` is a `ValueError`, so a person out of shape is
        # among the shapes this cannot read.
        title = _User.model_validate(user).job_title
    except (PagerDutyError, *_A_SHAPE_THIS_CANNOT_READ):
        logger.warning("job title unreadable", exc_info=True,
                       extra={"responder_id": responder_id})
        return None

    return title or None


def _began_at(reported: _Dated) -> datetime:
    """When the provider says the incident began.

    Carried rather than computed from: it is what makes the wait before anyone
    acknowledged legible to whoever reads a reported incident.
    """
    if not reported.created_at:
        raise OnCallUnavailable(
            "the on-call provider reported an incident with no start, so what "
            "it says about the response cannot be placed against it"
        )

    return parse_iso(reported.created_at)


def _ended_at(reported: _Incident) -> datetime:
    """When the provider says the incident ended, which only a resolved one
    has.

    An incident still open has a last move - its last acknowledgement, or its
    creation - and PagerDuty dates it as `last_status_change_at`; taken as an
    end, it would price the last person to acknowledge at no minutes at all.
    An incident Argus resolved can still be open there, so that is a real
    answer, and "nobody could say" is the true one.

    A resolved incident's last move is its resolution, so either field dates
    it. If neither is there, the provider answered something this cannot
    measure a span against, and saying so is better than dating the incident
    from now.
    """
    if reported.status != RESOLVED:
        raise OnCallUnavailable(
            "the on-call provider holds the incident as not yet resolved, so there "
            "is no end to measure a response against"
        )

    ended_at = reported.resolved_at or reported.last_status_change_at

    if not ended_at:
        raise OnCallUnavailable(
            "the on-call provider reported an incident with no end, so how "
            "long anyone was on it cannot be read"
        )

    return parse_iso(ended_at)

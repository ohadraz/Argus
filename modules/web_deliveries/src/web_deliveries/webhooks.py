"""The application other systems deliver to: what the vendors deliver to Argus, and
nothing an incident is read on.

An application of its own, so that it holds only what it serves: no page, and no read of
an incident.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping, Sequence
from typing import Annotated, Literal

from alert_source import AlertSource
from chat_platform import (
    ChatDeliveryUnreadable,
    ChatDeliveryUnverified,
    ChatPlatformUnavailable,
)
from conversation_contract import Report
from core.models import Reference
from fastapi import APIRouter, Depends, FastAPI, HTTPException, Request
from incident_record import (
    Accepted,
    AtAPersonsWord,
    NotAccepted,
    PersonsEnding,
    ReadPagesLife,
    accept_offer,
    incident_conversation_over,
    incident_names_over,
    incidents_a_page_is_about,
    ingest_a_message,
    the_incident_of_thread,
)
from oncall_source import (
    OnCallDeliveryUnreadable,
    OnCallDeliveryUnverified,
    OnCallPlatformUnavailable,
)
from postgres import Connections, DatabaseSettings
from push_source import PushSource, PushUnreadable, PushUnverified
from pydantic import BaseModel, ConfigDict
from repository_index.records import record_pushed
from web_serving import (
    EndingAtAPersonsWord,
    TheBody,
    UsingConnections,
    hear_alerts_from,
    holding_a_pool,
    refuse_a_second,
)

from web_deliveries.chat import HeardChat, receive_chat_delivery
from web_deliveries.oncall import HeardOnCall, receive_delivery
from web_deliveries.pushes import WatchedRepositories, Watermark, receive_push

logger = logging.getLogger(__name__)

webhook_router = APIRouter()


def a_webhook_app(*,
                  database: DatabaseSettings,
                  watched: WatchedRepositories,
                  alert_sources: Mapping[str, AlertSource],
                  push_sources: Mapping[str, PushSource],
                  oncall_platform: HeardOnCall | None,
                  chat_platforms: Mapping[str, HeardChat]) -> FastAPI:
    """The application other systems deliver to, hearing from the senders and platforms
    it is handed, and answering nothing else but whether it is up.

    Each arrives already built, typed as its port - the vendor behind it is chosen
    where the process is assembled (`apps`), and nothing here names one. A platform
    that is also asked is handed as both of its ports (`HeardOnCall`, `HeardChat`). One whose
    address carries a name arrives in a mapping, by that name, and an empty mapping
    is a deployment that has none: `alert_sources` is heard at
    `/webhooks/alerts/<name>` and at `/webhooks/alerts`, `push_sources` at
    `/webhooks/<name>/push`, and `chat_platforms` at `/webhooks/<name>/events` and
    `/webhooks/<name>/interactions`. The on-call platform's address carries no name,
    so it arrives as itself, or as `None`. A webhook of what the deployment does not
    have answers as though it did not exist.

    Raises `ValueError` for a second sender of alerts or of pushes, or a second chat
    platform, since the rest of Argus knows one of each; and for a sender of alerts
    that does not verify what it is sent. The others need no such question: each
    holds its secret, and refuses every delivery where that is empty.

    `database` is where the pool opens, and `watched` what the push webhook watches -
    both read from the environment by the root, as everything this process is
    configured with is.

    FastAPI's own description of the application is left out, with the two pages that
    show it: they would tell a stranger every address there is to try.
    """
    unverified = sorted(name for name, sender in alert_sources.items() if not sender.verifies)

    if unverified:
        raise ValueError(
            f"alerts from {unverified} are believed whoever sends them, and anybody can reach "
            f"this application: it hears only a sender whose signature is verified"
        )

    refuse_a_second("sender of pushes", push_sources,
                    "the repositories watched are on one code host, which alone has the "
                    "commits a push names")
    refuse_a_second("chat platform", chat_platforms,
                    "the relay posts to one, and the Intent Reader asks one who a person is")

    app = FastAPI(lifespan=holding_a_pool(database), openapi_url=None)
    app.state.watched = watched
    app.state.push_sources = push_sources
    app.state.oncall_platform = oncall_platform
    app.state.chat_platforms = chat_platforms
    hear_alerts_from(app, alert_sources)
    app.include_router(webhook_router)

    return app


def watched_of(request: Request) -> WatchedRepositories:
    """What the push webhook watches, read once at startup.

    A dependency for the reason the connections are one: the route says in its
    signature that it is configured, and a test can hand it a different
    deployment without an environment anywhere near it.
    """
    watched: WatchedRepositories = request.app.state.watched

    return watched


def push_sources_of(request: Request) -> Mapping[str, PushSource]:
    """The senders of pushes this deployment hears, by the name each one's
    route carries, each holding the secret its deliveries are signed with.

    A dependency for the reason the alert sources are one.
    """
    sources: Mapping[str, PushSource] = request.app.state.push_sources

    return sources


def oncall_platform_of(request: Request) -> HeardOnCall | None:
    """The on-call platform deliveries come from, or `None` where there is none.

    A dependency for the reason what the push webhook watches is one: the route says in
    its signature what it reads from, and a test stands a platform in without
    anybody's API.
    """
    platform: HeardOnCall | None = request.app.state.oncall_platform

    return platform


def chat_platforms_of(request: Request) -> Mapping[str, HeardChat]:
    """The chat platforms deliveries come from, by the name each one's routes
    carry, and none where the deployment has none.

    A dependency for the reason the on-call platform is one.
    """
    platforms: Mapping[str, HeardChat] = request.app.state.chat_platforms

    return platforms


type Watching = Annotated[WatchedRepositories, Depends(watched_of)]
type UsingPushSources = Annotated[Mapping[str, PushSource], Depends(push_sources_of)]
type UsingOnCallPlatform = Annotated[HeardOnCall | None, Depends(oncall_platform_of)]
type UsingChatPlatforms = Annotated[Mapping[str, HeardChat], Depends(chat_platforms_of)]


class Recorded(BaseModel):
    """What a push is answered with: the commit that was recorded, if one was."""

    model_config = ConfigDict(frozen=True)

    recorded: str | None


class Received(BaseModel):
    """What a delivery is answered with where its sender reads the status alone.

    Its field is given each time, never defaulted: the chat platform's handshake is
    answered with a dictionary of its own, and one that could be read as this would lose
    what it says."""

    model_config = ConfigDict(frozen=True)

    received: Literal[True]


@webhook_router.get("/health")
def health() -> dict[str, str]:
    """Whether this process is serving, for whatever starts it or watches over it.

    Reads nothing. The database is asked for its schema before anything is served,
    so answering at all is the fact asked for - and a probe that queried would hand
    a stranger a query for every request.
    """
    return {"status": "up"}


@webhook_router.post("/webhooks/{source}/push", status_code=202)
def receive_a_push(source: str,
                   request: Request,
                   body: TheBody,
                   connections: UsingConnections,
                   watched: Watching,
                   sources: UsingPushSources) -> Recorded:
    """Where the sender named `source` says that a repository this deployment
    indexes has moved, which is recorded (spec §11).

    The edge of an edge-triggered notification, level-triggered reconciliation
    pair: one row is written and nothing is indexed here. The catch-up pass
    closes the gap, so a delivery that never arrives costs a delay rather than
    a permanently stale index - and indexing in this process would install an
    ONNX runtime to answer a webhook.

    Handed the bytes that arrived, since the signature is over those, and
    synchronous like every route here, so the watermark's write runs in the
    threadpool. Verification is the push source's, and the rest - the ref
    filter, what gets recorded - lives in `pushes.receive_push`; this is
    registration only.

    `202` for a push that was recorded and for one there was nothing to record
    about alike. Both are deliveries that arrived intact, and a webhook that
    answers an error for news it does not need is one somebody disables. One
    that cannot be read is refused with a `422`, as an alert is: it is news
    this does need, and the sender is told. `404` for a name this deployment
    hears no pushes from."""
    sender = sources.get(source)

    if sender is None:
        raise HTTPException(status_code=404, detail=f"no sender of pushes is named {source}")

    try:
        recorded = receive_push(
            body,
            request.headers,
            watched=watched,
            source=sender,
            record_pushed=_the_watermark_kept_by(connections)
        )
    except PushUnverified as refused:
        raise HTTPException(status_code=401, detail=str(refused)) from refused
    except PushUnreadable as unreadable:
        # The sender's input rather than a fault here, as an alert's is: and
        # whoever configured the webhook finds it in the sender's log of
        # failed deliveries.
        logger.warning("push payload rejected", exc_info=True)
        raise HTTPException(
            status_code=422, detail=f"the push could not be read: {unreadable}"
        ) from unreadable

    return Recorded(recorded=recorded)


@webhook_router.post("/webhooks/oncall", status_code=202)
def receive_oncall_delivery(request: Request,
                            body: TheBody,
                            heard: UsingOnCallPlatform,
                            connections: UsingConnections,
                            ending: EndingAtAPersonsWord) -> Received:
    """Where the on-call platform tells Argus what happened to its incidents.

    One delivery is acted on - a person resolving an incident Argus has - and
    what that does lives in `oncall.receive_delivery`; this is registration
    and the answer the platform acts on. Handed the bytes that arrived, for
    the reason the push webhook is - the signature is over them - and
    synchronous like it, so the platform's API reads and the incident record's
    writes run in the threadpool.

    `404` where the deployment has no on-call platform, which is optional.
    `401` for a delivery it did not sign, which the platform drops, and `422`
    for one it signed in none of its shapes, as an alert or a push is refused.
    `503` when its API cannot be read mid-match, which the platform sends
    again, so a blip never loses a person's word. `202` for everything else it
    sends, acted on or not: received intact is received.

    Needs a public URL to be reached at all - an ingress, or a tunnel for a
    demo - which is the deployment's to give it.
    """
    if heard is None:
        raise HTTPException(status_code=404, detail="no on-call platform is configured")

    try:
        receive_delivery(
            body,
            request.headers,
            deliveries=heard.deliveries,
            platform=heard.platform,
            record=_TheOnCallRecord(ending, connections)
        )
    except OnCallDeliveryUnverified as refused:
        # Most often the deployment holding a different secret from the
        # subscription's, and the platform drops a refusal without retrying -
        # so this line is the only trace that a person's word was turned away.
        logger.warning("on-call delivery refused", extra={"reason": str(refused)})
        raise HTTPException(status_code=401, detail=str(refused)) from refused
    except OnCallDeliveryUnreadable as unreadable:
        # The platform's input rather than a fault here, as an alert's is: and
        # whoever configured the subscription finds it in the platform's log of
        # failed deliveries.
        logger.warning("on-call delivery rejected", exc_info=True)
        raise HTTPException(
            status_code=422, detail=f"the delivery could not be read: {unreadable}"
        ) from unreadable
    except OnCallPlatformUnavailable as unavailable:
        logger.warning("on-call platform unreadable", exc_info=True)
        raise HTTPException(status_code=503, detail=str(unavailable)) from unavailable

    return Received(received=True)


@webhook_router.post("/webhooks/{platform}/events")
@webhook_router.post("/webhooks/{platform}/interactions")
def receive_chat_delivery_from(platform: str,
                               request: Request,
                               body: TheBody,
                               platforms: UsingChatPlatforms,
                               connections: UsingConnections,
                               ending: EndingAtAPersonsWord) -> dict[str, str] | Received:
    """Where the chat platform named `platform` tells Argus what a person wrote
    where it can see, and which button on one of its messages they pressed.

    Two are acted on - a person replying in an incident's thread, which is
    ingested on that incident, and a person pressing an offer's button - and
    what each does lives in `chat.receive_chat_delivery`; this is registration
    and the answer the platform acts on.

    One door at two addresses, because a platform may be configured with an
    address for what is posted and another for what is pressed. Which of the two
    a delivery came to decides nothing: its adapter tells a press from a
    message by what arrived, so a platform that has one address uses either.

    Handed the bytes that arrived, for the reason the push webhook is - the
    signature is over them - and synchronous like it, so the incident record's
    writes and the platform's reads run in the threadpool.

    `404` for a name this deployment has no chat platform by, which is every
    name where it has none: a chat platform is optional. `401` for a delivery
    it did not sign, and `422` for one it signed in none of its shapes, as an
    alert or a push is refused. `503` where the platform has to be asked before a
    delivery can be believed and does not answer, so that it sends the delivery
    again. `200` for everything else, acted on or not, and
    inside the platform's three seconds: received intact is received, and a
    delivery answered late is one the platform sends again. Where the
    platform is checking the address, the answer is the one its adapter says it
    reads.

    Needs a public URL to be reached at all - an ingress, or a tunnel for a
    demo - which is the deployment's to give it.
    """
    heard = platforms.get(platform)

    if heard is None:
        raise HTTPException(status_code=404, detail=f"no chat platform is named {platform}")

    try:
        answer = receive_chat_delivery(
            body,
            request.headers,
            deliveries=heard.deliveries,
            platform=heard.platform,
            record=_TheChatRecord(ending, connections)
        )
    except ChatDeliveryUnverified as refused:
        # Most often the deployment holding a different signing secret from the
        # app's, and nothing else would show that a person's words were turned
        # away.
        logger.warning("chat delivery refused", extra={"reason": str(refused)})
        raise HTTPException(status_code=401, detail=str(refused)) from refused
    except ChatDeliveryUnreadable as unreadable:
        # The platform's input rather than a fault here, as an alert's is: and
        # whoever configured the app finds it in the platform's log of failed
        # deliveries.
        logger.warning("chat delivery rejected", exc_info=True)
        raise HTTPException(
            status_code=422, detail=f"the delivery could not be read: {unreadable}"
        ) from unreadable
    except ChatPlatformUnavailable as unavailable:
        logger.warning("chat platform unreadable", exc_info=True)
        raise HTTPException(status_code=503, detail=str(unavailable)) from unavailable

    return answer if answer is not None else Received(received=True)


class _TheChatRecord:
    """The incident record, as a delivery from the chat platform reaches it:
    its decisions about threads and offers, and a person's ending, which is
    made the one way it is made from every door."""

    def __init__(self, ending: AtAPersonsWord, connections: Connections) -> None:
        self._ending = ending
        self._connections = connections

    def incident_of_thread(self, thread: Reference) -> str | None:
        return the_incident_of_thread(incident_names_over(self._connections), thread)

    def ingest(self, incident_id: str, message: Reference, person_id: str, text: str) -> bool:
        return ingest_a_message(incident_id, message, person_id, text, self._connections)

    def accept_offer(self,
                     thread: Reference,
                     message: Reference,
                     presser: str) -> Accepted | NotAccepted:
        return accept_offer(incident_conversation_over(self._connections),
                            incident_names_over(self._connections),
                            thread, message, presser)

    def resolve(self, incident_id: str, reported: Report) -> PersonsEnding:
        return self._ending.resolve(incident_id, reported)

    def withdraw(self, incident_id: str, reported: Report) -> PersonsEnding:
        return self._ending.withdraw(incident_id, reported)


class _TheOnCallRecord:
    """The incident record, as a delivery from the on-call platform reaches
    it: its decision about which incidents a page is about, the names it gives
    them, and a person's ending, made the one way it is made from every
    door."""

    def __init__(self, ending: AtAPersonsWord, connections: Connections) -> None:
        self._ending = ending
        self._connections = connections

    def incidents_a_page_is_about(self,
                                  page: str,
                                  keys: Sequence[str],
                                  the_pages_life: ReadPagesLife) -> list[str]:
        return incidents_a_page_is_about(incident_names_over(self._connections),
                                         page, keys, the_pages_life)

    def know_it_as(self, incident_id: str, reference: Reference) -> None:
        incident_names_over(self._connections).give(incident_id, [reference])

    def resolve(self, incident_id: str, reported: Report) -> PersonsEnding:
        return self._ending.resolve(incident_id, reported)


def _the_watermark_kept_by(connections: Connections) -> Watermark:
    """Where a verified push is written down.

    The only line in this process that names the index at all, and it names
    the row rather than the passages: `repository_index.records` is all of the
    index this process may reach, and a contract holds it to that. It records
    that the repository moved, and neither searches the index nor builds it.
    """
    def record(repository: str, sha: str, /) -> None:
        with connections() as work:
            record_pushed(work, repository, sha)

    return record

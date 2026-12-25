from __future__ import annotations

import logging
from collections.abc import AsyncGenerator, Callable, Iterator, Mapping, Sequence
from contextlib import asynccontextmanager, contextmanager
from http import HTTPStatus
from pathlib import Path
from typing import Annotated, Final, assert_never
from uuid import UUID

from alert_source import AlertSource, AlertUnreadable, OnlyResolved
from chat_platform import ChatDeliveryUnreadable, ChatDeliveryUnverified, ChatPlatformReads
from conversation_contract import Report, ReportChannel
from core import Clock, the_clock
from core.models import IncidentStatus, Reference
from core.stored import NewerShape, RowUnreadable
from core.telemetry import ARGUS_INCIDENT_ID
from fastapi import APIRouter, Depends, FastAPI, Form, HTTPException, Request, Response
from fastapi.exception_handlers import http_exception_handler
from fastapi.responses import HTMLResponse, PlainTextResponse
from fastapi.templating import Jinja2Templates
from incident_record import (
    Accepted,
    AtAPersonsWord,
    CurrentIncidentUnreadable,
    EndedAsSaid,
    NoSuchIncident,
    NotAccepted,
    PersonsEnding,
    ReadPagesLife,
    Refused,
    accept_offer,
    at_a_persons_word_over,
    events_into_connection,
    incident_conversation_over,
    incident_names_over,
    incidents_a_page_is_about,
    ingest_a_message,
    start_incident,
    the_incident_of_thread,
)
from jinja2 import StrictUndefined
from narration import said_as_a_confidence, said_as_a_share, said_as_a_time
from oncall_source import (
    OnCallDeliveryUnreadable,
    OnCallDeliveryUnverified,
    OnCallPlatform,
    OnCallPlatformUnavailable,
)
from opentelemetry import propagate, trace
from opentelemetry.trace import SpanKind, Tracer
from postgres import Connections, DatabaseSettings, UnitOfWork, at_one_moment, open_pool
from postmortem_rendering import (
    a_title,
    as_pdf,
    in_utc,
    on_the_clock,
    synopsis_as_pdf,
    the_person_who_resolved,
)
from push_source import PushSource, PushUnreadable, PushUnverified
from repository_index.records import record_pushed
from starlette.exceptions import HTTPException as AnyHTTPException

from web_app import reads
from web_app.assets_served import FreshAssets
from web_app.chat import receive_chat_delivery
from web_app.formatting import from_markdown, marked_up, with_references
from web_app.oncall import receive_delivery
from web_app.pushes import WatchedRepositories, Watermark, receive_push
from web_app.views import IncidentDetail, LiveIncident, Story, a_version_of, the_rows_held

logger = logging.getLogger(__name__)

# The instrumentation scope this app's spans are reported under, and the one
# request that is a span here: the one an incident's trace begins in. A person
# ending the response is a span too, made by the incident record inside the
# incident's own trace. Every other route renders a page, and the dashboard
# polls, so a span for each would be noise nobody reads.
_SCOPE: Final = __name__
RECEIVE_ALERT_SPAN: Final = "receive alert"

# Who a person ending an incident from this page is recorded as. Argus has no
# users yet, so whoever pressed the button is the one person the demo has - and
# is recorded all the same, because the account must say a person did it and
# through which door, and a real name arrives with the day somebody can sign in.
THE_DEMO_USER: Final = "demo user"

# Every route this application serves, and nothing about whom it hears from:
# `an_app` mounts them on an application handed its senders and platforms.
router = APIRouter()


def an_app(*,
           database: DatabaseSettings,
           watched: WatchedRepositories,
           alert_sources: Mapping[str, AlertSource],
           the_unnamed_senders_name: str,
           push_sources: Mapping[str, PushSource],
           oncall_platform: OnCallPlatform | None,
           chat_platforms: Mapping[str, ChatPlatformReads]) -> FastAPI:
    """The application, hearing from the senders and platforms it is handed.

    Each arrives already built, typed as its port - the vendor behind it is
    chosen where the process is assembled (`apps`), and nothing here names one.
    `alert_sources` are the senders of alerts this deployment hears, each at a
    route of its own, `/webhooks/alerts/<name>`, by the name it is keyed under;
    `the_unnamed_senders_name` names the one of them heard at
    `/webhooks/alerts` too, with no name, where every sender configured before
    senders had routes of their own posts. `push_sources` are the senders of
    pushes, each heard at `/webhooks/<name>/push` and holding the secret the
    deployment was given for it, and nothing that reads a repository.
    `chat_platforms` are heard at `/webhooks/<name>/events` and
    `/webhooks/<name>/interactions`.

    One whose address carries a name arrives in a mapping, by that name, and an
    empty mapping is a deployment that has none. The on-call platform's address
    carries no name, so it arrives as itself, or as `None` where the deployment
    has none. Either way its webhook answers as though it did not exist.

    One sender of pushes and one chat platform at most: the rest of Argus knows
    one of each, so a second is refused here rather than heard and then lost.

    `database` is where the pool opens, and `watched` what the push
    webhook watches - both read from the environment by the root, as everything
    this process is configured with is.

    The pool is opened by the lifespan and closed by it, which is the whole of
    why it is one: a process that serves requests wants connections ready
    before the first one arrives and given back when the last one has been
    answered. What a route needs, it asks for; what it asks for comes from
    here.

    The schema is checked - opening the pool does that - and never applied.
    This process only reads, and a process that only reads is the last one that
    should be defining the tables everything else writes - it was also, while it
    did, the process every other one had to be started after.
    """
    if the_unnamed_senders_name not in alert_sources:
        raise ValueError(
            f"the sender heard with no name, [{the_unnamed_senders_name}], is not among "
            f"the senders heard: {sorted(alert_sources)}"
        )

    _refuse_a_second("sender of pushes", push_sources,
                     "the repositories watched are on one code host, which alone has the "
                     "commits a push names")
    _refuse_a_second("chat platform", chat_platforms,
                     "the relay posts to one, and the Intent Reader asks one who a person is")

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncGenerator[None]:
        """What this process holds for as long as it is up."""
        with open_pool(database, holding=None) as pool:
            app.state.connections = pool.connection
            app.state.watched = watched

            yield

    app = FastAPI(lifespan=lifespan)
    app.state.alert_sources = alert_sources
    app.state.the_unnamed_sender = alert_sources[the_unnamed_senders_name]
    app.state.push_sources = push_sources
    app.state.oncall_platform = oncall_platform
    app.state.chat_platforms = chat_platforms
    # Argus's own mark, the stylesheet and the scripts, all shipped with the
    # module and mounted from a path relative to it, so they resolve the same in
    # the container as in a local checkout.
    app.mount("/assets", FreshAssets(directory=Path(__file__).parent / "assets"), name="assets")
    app.include_router(router)
    # Starlette's, which FastAPI's own is one of: an address no route answers is
    # refused with it too.
    app.exception_handler(AnyHTTPException)(said_as_a_page)
    app.exception_handler(Exception)(said_as_a_failure)

    return app


def _refuse_a_second(what: str, registered: Mapping[str, object], because: str) -> None:
    """Refuses to start hearing two of what the rest of Argus knows one of."""
    if len(registered) > 1:
        raise ValueError(f"more than one {what} is registered, {sorted(registered)}: {because}")


async def said_as_a_page(request: Request, refused: AnyHTTPException) -> Response:
    """A refusal as whoever asked can read it: a page for a browser opening an
    address, and FastAPI's own JSON for everybody else.

    The page's script is among everybody else. It asks for anything rather than
    for HTML, and reads a refused press's reason out of the JSON. So is whoever
    posts a webhook, whatever it says it accepts: some HTTP clients name HTML
    unless told otherwise, and opening an address is a GET.
    """
    if not _is_a_browser_opening_an_address(request):
        return await http_exception_handler(request, refused)

    return templates.TemplateResponse(
        request,
        "refused.html",
        {"refusal": HTTPStatus(refused.status_code).phrase, "detail": refused.detail},
        status_code=refused.status_code,
        headers=refused.headers
    )


async def said_as_a_failure(request: Request, failure: Exception) -> Response:
    """What no route foresaw, as whoever asked can read it: a page for a browser
    opening an address, and for everybody else the bare words the server would
    have answered with.

    It names no cause, since nothing here knows one. The failure is raised again
    once this is sent, so the server logs it as it logs any other.
    """
    phrase = HTTPStatus.INTERNAL_SERVER_ERROR.phrase

    if not _is_a_browser_opening_an_address(request):
        return PlainTextResponse(phrase, status_code=HTTPStatus.INTERNAL_SERVER_ERROR)

    return templates.TemplateResponse(
        request,
        "refused.html",
        {"refusal": "Argus could not show this page",
         "detail": "Something went wrong on its side. Trying again in a moment may help."},
        status_code=HTTPStatus.INTERNAL_SERVER_ERROR
    )


def _is_a_browser_opening_an_address(request: Request) -> bool:
    """Whether what is answered will be looked at as a page."""
    return request.method == "GET" and "text/html" in request.headers.get("accept", "")


def connections_of(request: Request) -> Connections:
    """Where a route gets its connections: from the process that is serving it.

    A dependency rather than a module-level reach, so a route says in its own
    signature that it touches the database and can be handed something else
    entirely by whoever is calling it.
    """
    connections: Connections = request.app.state.connections

    return connections


def a_moment_of(connections: Annotated[Connections, Depends(connections_of)]) -> Connections:
    """Where a page gets its connections: each one holding a moment
    (`postgres.at_one_moment`), so every read a page makes on it sees the
    incident as it was at the first.

    A page reads an incident several ways - its row, its candidates, its
    actions, its account, its write-ups - and at the database's own isolation
    each would see whatever had been committed when it ran: a page torn
    between two moments, an action told of in the story and missing from the
    walk. A polled page shows the next moment at its next poll; the
    postmortem's page, its PDF and the page of an incident that ended a while
    ago are not polled, and a PDF is kept as it was read.

    A dependency of its own, beside the connections the routes that write take,
    since a moment refuses a write.
    """
    return lambda: at_one_moment(connections)


def watched_of(request: Request) -> WatchedRepositories:
    """What the push webhook watches, read once at startup.

    A dependency for the reason the connections are one: the route says in its
    signature that it is configured, and a test can hand it a different
    deployment without an environment anywhere near it.
    """
    watched: WatchedRepositories = request.app.state.watched

    return watched


def alert_sources_of(request: Request) -> Mapping[str, AlertSource]:
    """The senders of alerts this deployment hears, by the name each one's
    route carries.

    A dependency for the reason what the push webhook watches is one: the route says in
    its signature what it reads from, and a test stands a sender in without
    anybody's payload.
    """
    sources: Mapping[str, AlertSource] = request.app.state.alert_sources

    return sources


def the_unnamed_sender_of(request: Request) -> AlertSource:
    """The sender of alerts heard at `/webhooks/alerts`, with no name.

    A dependency for the reason the alert sources are one.
    """
    sender: AlertSource = request.app.state.the_unnamed_sender

    return sender


def push_sources_of(request: Request) -> Mapping[str, PushSource]:
    """The senders of pushes this deployment hears, by the name each one's
    route carries, each holding the secret its deliveries are signed with.

    A dependency for the reason the alert sources are one.
    """
    sources: Mapping[str, PushSource] = request.app.state.push_sources

    return sources


async def body_of(request: Request) -> bytes:
    """The bytes that arrived, as they arrived.

    A dependency so a synchronous route can be handed them: a synchronous
    handler cannot await the body itself, and a sender's signature is over
    these bytes rather than anything parsed out of them. Read here, on the
    event loop, and nothing else is: every webhook route stays synchronous, so
    the database writes and the platforms' API reads after it run in the
    threadpool rather than holding the loop every other request is served on.
    """
    return await request.body()


def oncall_platform_of(request: Request) -> OnCallPlatform | None:
    """The on-call platform deliveries come from, or `None` where there is none.

    A dependency for the reason what the push webhook watches is one: the route says in
    its signature what it reads from, and a test stands a platform in without
    anybody's API.
    """
    platform: OnCallPlatform | None = request.app.state.oncall_platform

    return platform


def chat_platforms_of(request: Request) -> Mapping[str, ChatPlatformReads]:
    """The chat platforms deliveries come from, by the name each one's routes
    carry, and none where the deployment has none.

    A dependency for the reason the on-call platform is one.
    """
    platforms: Mapping[str, ChatPlatformReads] = request.app.state.chat_platforms

    return platforms


def tracer_of() -> Tracer:
    """What a route makes its spans with: the process's own tracer.

    Looked up per request rather than once at import, so an app built before
    telemetry was started still reports to it. A dependency for the reason the
    connections are one: a test hands in a tracer whose spans it can read back.
    """
    return trace.get_tracer(_SCOPE)


def at_a_persons_word_of(connections: Annotated[Connections, Depends(connections_of)],
                         tracer: Annotated[Tracer, Depends(tracer_of)]) -> AtAPersonsWord:
    """How a route ends an incident at a person's word: the incident record's
    one path, whichever door the person said it through.

    Built per request from the two dependencies it stands on, rather than once
    at startup, so a test that hands in a tracer of its own reads the ending's
    span back - and because the connections exist only inside the lifespan.
    """
    return at_a_persons_word_over(connections, tracer)


def the_incident_asked_for(incident_id: str) -> str:
    """The id in an incident's address, or the 404 of an incident there is none of.

    The database refuses text no id could be rather than finding nothing by it,
    so a link cut short - or the eight characters a page shows of an id - would
    answer as a fault of Argus's.
    """
    try:
        return str(UUID(incident_id))
    except ValueError as not_an_id:
        raise HTTPException(status_code=404, detail=f"no incident {incident_id}") from not_an_id


type TheIncidentAskedFor = Annotated[str, Depends(the_incident_asked_for)]
type UsingConnections = Annotated[Connections, Depends(connections_of)]
type ReadingAtOneMoment = Annotated[Connections, Depends(a_moment_of)]
# What everything that polls says the time by, so the page counts on Argus's
# clock and not on the browser's: a stack may run its own faster.
type TheClock = Annotated[Clock, Depends(the_clock)]
type Watching = Annotated[WatchedRepositories, Depends(watched_of)]
type UsingAlertSources = Annotated[Mapping[str, AlertSource], Depends(alert_sources_of)]
type UsingTheUnnamedSender = Annotated[AlertSource, Depends(the_unnamed_sender_of)]
type UsingPushSources = Annotated[Mapping[str, PushSource], Depends(push_sources_of)]
type TheBody = Annotated[bytes, Depends(body_of)]
type UsingOnCallPlatform = Annotated[OnCallPlatform | None, Depends(oncall_platform_of)]
type UsingChatPlatforms = Annotated[Mapping[str, ChatPlatformReads],
                                    Depends(chat_platforms_of)]
type Tracing = Annotated[Tracer, Depends(tracer_of)]
type EndingAtAPersonsWord = Annotated[AtAPersonsWord, Depends(at_a_persons_word_of)]

templates = Jinja2Templates(directory=Path(__file__).parent / "templates")

# A name no route hands over fails the page, rather than printing as nothing
# on one that otherwise looks right.
templates.env.undefined = StrictUndefined

# A time written the way the PDF writes it, so the pages and the file a manager
# is sent never show one moment two ways. Every other figure the postmortem
# shows arrives already written, in `postmortem_rendering`'s values.
templates.env.filters["utc"] = in_utc
templates.env.filters["clock"] = on_the_clock
templates.env.filters["time"] = said_as_a_time
# A share and a ranking's confidence too, said as the postmortem says them.
templates.env.filters["share"] = said_as_a_share
templates.env.filters["confidence"] = said_as_a_confidence
templates.env.filters["references"] = with_references
templates.env.filters["marked_up"] = marked_up
templates.env.filters["from_markdown"] = from_markdown
# What a table's rows say, as one value: the table's id is made from it, so a
# redraw keeps a table whose rows are the same and builds one whose are not.
templates.env.filters["version"] = lambda rows: a_version_of(*rows)


# The alerts' routes are declared before every other webhook's, and the order is
# what decides every address two routes fit: `/webhooks/alerts/events` is a
# sender of alerts named `events` and a chat platform named `alerts` alike, and
# the first route declared answers it. The sender of alerts is the one heard.
@router.post("/webhooks/alerts", status_code=202)
def receive_alert(request: Request,
                  body: TheBody,
                  sender: UsingTheUnnamedSender,
                  connections: UsingConnections,
                  tracer: Tracing) -> dict[str, str | None]:
    """Where a sender configured with no name of its own delivers an alert:
    heard as the one sender the deployment hears unnamed. Everything it does is
    `receive_alert_from`'s."""
    return _an_alert(body, request, sender, connections, tracer)


@router.post("/webhooks/alerts/{source}", status_code=202)
def receive_alert_from(source: str,
                       request: Request,
                       body: TheBody,
                       sources: UsingAlertSources,
                       connections: UsingConnections,
                       tracer: Tracing) -> dict[str, str | None]:
    """Where the sender named `source` delivers an alert - one route per sender,
    so each delivery is read by the adapter that knows its shape.

    `404` for a name this deployment hears from nobody by."""
    sender = sources.get(source)

    if sender is None:
        raise HTTPException(status_code=404, detail=f"no alert source is named {source}")

    return _an_alert(body, request, sender, connections, tracer)


def _an_alert(body: bytes,
              request: Request,
              sender: AlertSource,
              connections: Connections,
              tracer: Tracer) -> dict[str, str | None]:
    """`web_app`'s only incident-domain entrypoint (spec §7.9): the sender's
    adapter reads the delivery into an `Alert` domain object, then the
    incident record's intake is handed that object - never the raw payload -
    and writes the incident with its walk queued for a worker.

    Answers as soon as the incident exists, with its id. The walk belongs to a
    worker: an investigation run here would hold this connection open for its
    whole length, and a caller that gave up would leave it running with nobody
    to answer.

    A webhook saying only that rules stopped firing opens nothing, and is
    answered with no incident. One that cannot be read is refused with a `422`.

    Received inside a span of its own, which is where the incident's trace
    begins: the incident keeps the span's context, and every walk of it
    continues from there."""
    with tracer.start_as_current_span(RECEIVE_ALERT_SPAN, kind=SpanKind.SERVER) as span:
        try:
            delivered = sender.parse_delivery(body, request.headers)
        except AlertUnreadable as unreadable:
            # The sender's input rather than a fault here, so refused rather
            # than failed: a sender sends a failure again, and a payload that
            # could not be read once reads no better the next time.
            logger.warning("alert payload rejected", exc_info=True)
            raise HTTPException(
                status_code=422, detail=f"the alert could not be read: {unreadable}"
            ) from unreadable

        if isinstance(delivered, OnlyResolved):
            return {"incident_id": None}

        received_in: dict[str, str] = {}
        propagate.inject(received_in)
        incident_id = start_incident(delivered, connections, events_into_connection,
                                     trace_context=received_in)
        span.set_attribute(ARGUS_INCIDENT_ID, incident_id)

        return {"incident_id": incident_id}


@router.post("/webhooks/{source}/push", status_code=202)
def receive_a_push(source: str,
                   request: Request,
                   body: TheBody,
                   connections: UsingConnections,
                   watched: Watching,
                   sources: UsingPushSources) -> dict[str, str | None]:
    """Where the sender named `source` says that a repository this deployment
    indexes has moved, which is recorded (spec §11).

    The edge of an edge-triggered notification, level-triggered reconciliation
    pair: one row is written and nothing is indexed here. The catch-up pass
    closes the gap, so a delivery that never arrives costs a delay rather than
    a permanently stale index - and indexing in this process would install an
    ONNX runtime to serve a page.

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

    return {"recorded": recorded}


@router.post("/webhooks/oncall", status_code=202)
def receive_oncall_delivery(request: Request,
                            body: TheBody,
                            platform: UsingOnCallPlatform,
                            connections: UsingConnections,
                            ending: EndingAtAPersonsWord) -> dict[str, str]:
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
    if platform is None:
        raise HTTPException(status_code=404, detail="no on-call platform is configured")

    try:
        receive_delivery(
            body,
            request.headers,
            platform=platform,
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

    return {"received": "true"}


@router.post("/webhooks/{platform}/events")
@router.post("/webhooks/{platform}/interactions")
def receive_chat_delivery_from(platform: str,
                               request: Request,
                               body: TheBody,
                               platforms: UsingChatPlatforms,
                               connections: UsingConnections,
                               ending: EndingAtAPersonsWord) -> dict[str, str]:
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
    alert or a push is refused. `200` for everything else, acted on or not, and
    inside the platform's three seconds: received intact is received, and a
    delivery answered late is one the platform sends again. The challenge is
    the answer where the platform is checking the address.

    Needs a public URL to be reached at all - an ingress, or a tunnel for a
    demo - which is the deployment's to give it.
    """
    the_platform = platforms.get(platform)

    if the_platform is None:
        raise HTTPException(status_code=404, detail=f"no chat platform is named {platform}")

    try:
        challenge = receive_chat_delivery(
            body,
            request.headers,
            platform=the_platform,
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

    return {"challenge": challenge} if challenge is not None else {"received": "true"}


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


@router.post("/incidents/{incident_id}/withdraw")
def withdraw(incident_id: TheIncidentAskedFor, ending: EndingAtAPersonsWord) -> dict[str, str]:
    """Withdraws an incident from Argus, at somebody's say-so.

    The one thing this application exposes that changes an incident, and it is
    one because it is the human's own act rather than Argus's: it stops the
    response and puts back what the response changed. Everything else here
    renders what was recorded.

    It decides nothing all the same. The incident is named and the Orchestrator
    answers; whether a withdrawal is permitted is a fact about the incident, and
    the incident does not live in this process.

    A refusal is a `409` rather than a quiet success. An incident that has
    already ended cannot be stopped, and answering as though it had been would
    have somebody believe they had undone a mitigation that is still
    holding the service up.

    Done by the incident record the one way a person's ending is done from
    every door - inside the incident's own trace, since a person stopping the
    response is part of the incident's story. The route answers what it was
    told, and reads nothing itself.
    """
    _answer(ending.withdraw(incident_id, Report(by=THE_DEMO_USER,
                                                channel=ReportChannel.ARGUS_UI)),
            refused=f"incident {incident_id} has already ended")

    return {"incident_id": incident_id, "status": IncidentStatus.WITHDRAWN}


@router.post("/incidents/{incident_id}/resolve")
def resolve(incident_id: TheIncidentAskedFor,
            response: Response,
            ending: EndingAtAPersonsWord,
            note: Annotated[str, Form()] = "") -> dict[str, str]:
    """Records that a person reports the incident over, at their say-so.

    The withdrawal's sibling, and the same arrangement: the incident is named,
    the person and what they wrote are passed on, and the incident record
    answers. Whether a resolution is accepted is a fact about the incident.

    The note is optional and arrives as a form field, because that is what the
    page's control sends. A box left empty, or holding only spaces, is a person
    who said nothing - recorded as no note rather than as an empty one.

    A refusal is a `409`. An incident withdrawn, disproven or already resolved
    has ended for its own reason, and answering "done" would have somebody
    believe they had closed it.

    The page is told to reload on success. An incident Argus ended a while ago
    has a page that stopped polling, so without it nothing would show the
    person what their press did.
    """
    _answer(ending.resolve(incident_id, Report(by=THE_DEMO_USER,
                                               channel=ReportChannel.ARGUS_UI,
                                               note=note.strip() or None)),
            refused=f"incident {incident_id} cannot be resolved")

    response.headers["HX-Refresh"] = "true"

    return {"incident_id": incident_id, "status": IncidentStatus.RESOLVED}


def _answer(ended: PersonsEnding, *, refused: str) -> None:
    """Answers a person's ending in HTTP's terms: a `404` where there is no such
    incident, a `409` saying `refused` where the incident would not move, and
    nothing - the route's own success - where it ended."""
    match ended:
        case NoSuchIncident(incident_id=incident_id):
            raise HTTPException(status_code=404, detail=f"no incident {incident_id}")
        case Refused():
            raise HTTPException(status_code=409, detail=refused)
        case EndedAsSaid():
            return
        case _:
            assert_never(ended)


@router.get("/", response_class=HTMLResponse)
def live_page(request: Request,
              connections: ReadingAtOneMoment,
              clock: TheClock) -> HTMLResponse:
    """What is happening now: the front door.

    An incident rather than a list of them. Somebody who opens Argus during an
    incident came for the incident, and a list in front of it is one click of
    indirection ahead of the only thing they wanted.
    """
    return templates.TemplateResponse(
        request, "live.html", {**_what_is_happening(connections), "the_clock": clock}
    )


@router.get("/now", response_class=HTMLResponse)
def live_body(request: Request,
              connections: ReadingAtOneMoment,
              clock: TheClock) -> HTMLResponse:
    """The front page's own poll, and the whole of what it swaps in.

    It never stops asking, unlike an incident's walk. Argus finishes with an
    incident; the front page is never done, because the next alert is exactly
    what somebody watching this screen is waiting for - and a page that stopped
    polling when the incident it happened to be showing resolved would never
    show them.
    """
    return templates.TemplateResponse(
        request, "live_body.html", {**_what_is_happening(connections), "the_clock": clock}
    )


def _what_is_happening(connections: Connections) -> dict[str, LiveIncident | str | None]:
    """What the front page shows: the current incident, or which one it is where
    its record cannot be read.

    That failure alone is caught. One bad row would otherwise take the page down
    for as long as its incident is the current one, and any other failure - a
    database that does not answer - is not something the page can say it knows.
    """
    try:
        with connections() as work:
            return {"incident": reads.read_live_incident(work), "unreadable": None}
    except CurrentIncidentUnreadable as failure:
        logger.warning("current incident cannot be shown: its record cannot be read",
                       exc_info=True, extra={ARGUS_INCIDENT_ID: failure.incident_id})

        return {"incident": None, "unreadable": failure.incident_id}


@router.get("/history", response_class=HTMLResponse)
def history_page(request: Request,
                 connections: ReadingAtOneMoment,
                 clock: TheClock) -> HTMLResponse:
    """Every incident Argus has been woken for, newest first.

    The ordering is the repository's. Deciding what "recent" means would be
    this page having an opinion about incidents, which is not its job.
    """
    with connections() as work:
        incidents = reads.read_history(work)

    return templates.TemplateResponse(
        request,
        "history.html",
        {"incidents": incidents, "version": a_version_of(*incidents), "the_clock": clock}
    )


@router.get("/history/list", response_class=HTMLResponse)
def history_list(request: Request,
                 connections: ReadingAtOneMoment,
                 clock: TheClock) -> HTMLResponse:
    """The list on its own, for the history's poll to swap in.

    It never stops asking, unlike an incident's walk: some time after an
    incident ends there is nothing further to say of it, while the next incident
    is exactly what somebody watching this screen is waiting for.
    """
    with connections() as work:
        incidents = reads.read_history(work)

    return templates.TemplateResponse(
        request,
        "history_list.html",
        {"incidents": incidents, "version": a_version_of(*incidents), "the_clock": clock}
    )


@router.get("/incidents/{incident_id}", response_class=HTMLResponse)
def incident_page(request: Request,
                  incident_id: TheIncidentAskedFor,
                  connections: ReadingAtOneMoment,
                  clock: TheClock) -> HTMLResponse:
    """One incident's whole walk: the alert it opened on, every ranked
    candidate with what was tried for it, and the transitions it went through."""
    with connections() as work, _said_where_unreadable(incident_id):
        story = reads.read_story(work, incident_id)
        incident = _an_incident_or_404(work, incident_id, beside=story)

    return templates.TemplateResponse(
        request,
        "incident.html",
        {"incident": incident,
         "story": story,
         "version": a_version_of(incident, story),
         "the_clock": clock}
    )


@router.get("/incidents/{incident_id}/walk", response_class=HTMLResponse)
def incident_walk(request: Request,
                  incident_id: TheIncidentAskedFor,
                  connections: ReadingAtOneMoment,
                  clock: TheClock) -> HTMLResponse:
    """The part of the page that changes while the incident runs.

    Served on its own so a poll swaps exactly what can move. The fragment
    carries its own instruction to poll again, so an incident that ended a while
    ago answers without one and the polling stops - see `walk.html`.
    """
    with connections() as work, _said_where_unreadable(incident_id):
        story = reads.read_story(work, incident_id)
        incident = _an_incident_or_404(work, incident_id, beside=story)

    return templates.TemplateResponse(
        request,
        "walk.html",
        {"incident": incident,
         "story": story,
         "version": a_version_of(incident, story),
         "the_clock": clock}
    )


@router.get("/incidents/{incident_id}/postmortem", response_class=HTMLResponse)
def postmortem_page(request: Request,
                    incident_id: TheIncidentAskedFor,
                    connections: ReadingAtOneMoment) -> HTMLResponse:
    """The postmortem, where one has been written.

    Its own page rather than a section of the incident's: it is the largest
    body Argus writes, and the page beside it is polled every two seconds. An
    incident with none renders the page saying so - absence is an answer here,
    not a failure.

    A person's resolution is shown beside the document, whichever came first:
    one written before the report is not rewritten, and the person who ended
    the incident is part of what a reader of its write-up is owed.
    """
    with connections() as work, _said_where_unreadable(incident_id):
        incident = _an_incident_or_404(work, incident_id)
        postmortem = reads.read_postmortem(work, incident, _the_address_of(request))
        resolution = reads.read_resolution(work, incident_id)

    # Where nothing has been written, the page still names the incident and who
    # ended it, in the words the document would have used.
    return templates.TemplateResponse(
        request,
        "postmortem.html",
        {"incident": incident,
         "postmortem": postmortem,
         "may_come": reads.a_postmortem_may_come(incident),
         "title": postmortem.title if postmortem else a_title(None, incident.alert),
         "resolved": (the_person_who_resolved(resolution)
                      if postmortem is None and resolution else None),
         "resolved_by": resolution.by if resolution else None}
    )


@router.get("/incidents/{incident_id}/postmortem.pdf")
def postmortem_pdf(request: Request,
                   incident_id: TheIncidentAskedFor,
                   connections: ReadingAtOneMoment) -> Response:
    """The postmortem as a file to save: the page's words, printed.

    Made from the row each time it is asked for, never stored - so it carries
    whatever the page would show now, a person's resolution included. A 404
    where nothing has been written, unlike the page: a download of nothing has
    nothing to send.
    """
    with connections() as work, _said_where_unreadable(incident_id):
        incident = _an_incident_or_404(work, incident_id)
        postmortem = reads.read_postmortem(work, incident, _the_address_of(request))

    if postmortem is None:
        raise HTTPException(status_code=404, detail=f"incident {incident_id} has no postmortem")

    return Response(as_pdf(postmortem), media_type="application/pdf",
                    headers={"Content-Disposition":
                             f'attachment; filename="argus-postmortem-{incident_id}.pdf"'})


@router.get("/incidents/{incident_id}/synopsis.pdf")
def synopsis_pdf(request: Request,
                 incident_id: TheIncidentAskedFor,
                 connections: ReadingAtOneMoment) -> Response:
    """The executive synopsis as a file to save - what its Slack message links
    to, so the message carries a link rather than a file.

    The one route that serves pay: the synopsis states what each title's time
    on the incident cost, and is served here by the user's choice of a link
    over a message carrying the whole of it. A 404 where none was written, or
    where it was given up and nothing was sent.
    """
    with connections() as work, _said_where_unreadable(incident_id):
        incident = _an_incident_or_404(work, incident_id)
        synopsis = reads.read_synopsis(
            work, incident, str(request.url_for("postmortem_page", incident_id=incident_id)))

    if synopsis is None:
        raise HTTPException(status_code=404,
                            detail=f"incident {incident_id} has no executive synopsis")

    return Response(synopsis_as_pdf(synopsis), media_type="application/pdf",
                    headers={"Content-Disposition":
                             f'attachment; filename="argus-executive-synopsis-{incident_id}.pdf"'})


@contextmanager
def _said_where_unreadable(incident_id: str) -> Iterator[None]:
    """Answers that the incident's record cannot be read, where the block reading
    it found so, and whether that is because a newer Argus wrote it - which one
    of that release can show, and which mends itself once an upgrade is through.

    A `500` still, since the record is there and Argus is what failed at it, and
    logged as an error either way: the page is refused until somebody upgrades
    this Argus or mends the record. Any other failure - a database that does not
    answer - is raised as it is: it is nothing about this incident.
    """
    try:
        yield
    except RowUnreadable as failure:
        logger.exception("incident cannot be shown: its record cannot be read",
                         extra={ARGUS_INCIDENT_ID: incident_id})

        raise HTTPException(
            status_code=500,
            detail=(f"the record of incident {incident_id} was written by a newer Argus "
                    f"than this one, which cannot read it"
                    if isinstance(failure, NewerShape)
                    else f"the record of incident {incident_id} cannot be read")
        ) from failure


def _an_incident_or_404(work: UnitOfWork,
                        incident_id: str,
                        beside: Story | None = None) -> IncidentDetail:
    """The incident, or the answer that there is no such incident.

    A 404 rather than an empty page: an id that never existed has no walk to be
    empty, and rendering one for it invents a record.

    `beside` is the story shown on the same page, whose minutes and log lines
    the walk's findings lead to, and whose revisions its candidates say alike.
    """
    held = the_rows_held(beside.metrics, beside.logs, beside.flag_changes) if beside else None
    incident = reads.read_incident(work, incident_id,
                                   minutes=held.minutes if held else (),
                                   logged=held.logged if held else (),
                                   revisions=beside.revisions if beside else None)
    if incident is None:
        raise HTTPException(status_code=404, detail=f"no incident {incident_id}")

    return incident


def _the_address_of(request: Request) -> Callable[[str], str]:
    """An incident's page by its full address, as this request reaches the
    server - for a document read away from the page it came from, where an
    address relative to nothing leads nowhere."""
    def address_of(incident_id: str) -> str:
        return str(request.url_for("incident_page", incident_id=incident_id))

    return address_of

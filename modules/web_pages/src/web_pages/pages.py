"""The application an incident is read on: its pages, the files they print as, and
the two ways a person ends one from them.

Whoever reaches it reads every incident and may end any of them, nothing here asks who
that is, and it hears its alerts unsigned. That is knowing: security is left aside in
this course project (spec §14), wherever this application is opened to.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from http import HTTPStatus
from pathlib import Path
from typing import Annotated, Final, NamedTuple, assert_never
from uuid import UUID

from alert_source import AlertSource
from conversation_contract import Report, ReportChannel
from core import Clock, the_clock, to_iso
from core.models import IncidentStatus
from core.stored import NewerShape, RowUnreadable
from core.telemetry import ARGUS_INCIDENT_ID
from fastapi import APIRouter, Depends, FastAPI, Form, HTTPException, Request, Response
from fastapi.exception_handlers import http_exception_handler
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import HTMLResponse, PlainTextResponse
from fastapi.templating import Jinja2Templates
from incident_events import IncidentEvent
from incident_record import (
    CurrentIncidentUnreadable,
    EndedAsSaid,
    NoSuchIncident,
    PersonsEnding,
    Refused,
)
from jinja2 import StrictUndefined
from narration import a_moment, said_as_a_confidence, said_as_a_share
from postgres import Connections, DatabaseSettings, UnitOfWork, at_one_moment
from postmortem_rendering import (
    EvidenceKind,
    Role,
    a_title,
    in_utc,
    on_the_clock,
    the_person_who_resolved,
    the_reported_resolution,
)
from postmortem_rendering.pdf import as_pdf, synopsis_as_pdf
from pydantic import BaseModel, ConfigDict
from starlette.exceptions import HTTPException as AnyHTTPException
from web_serving import EndingAtAPersonsWord, connections_of, hear_alerts_from, holding_a_pool

from web_pages import reads
from web_pages.assets_served import FreshAssets
from web_pages.formatting import from_markdown, marked_up, with_references
from web_pages.views import (
    IncidentDetail,
    IncidentSummary,
    LiveIncident,
    Story,
    a_version_of,
    build_story,
    the_rows_held,
    with_what_waits_to_be_read,
)

logger = logging.getLogger(__name__)


class Ended(BaseModel):
    """What a person who ended an incident is answered with: which, and as what."""

    model_config = ConfigDict(frozen=True)

    incident_id: str
    status: IncidentStatus


# Who a person ending an incident from this page is recorded as. Argus has no
# users yet, so whoever pressed the button is the one person the demo has - and
# is recorded all the same, because the account must say a person did it and
# through which door, and a real name arrives with the day somebody can sign in.
THE_DEMO_USER: Final = "demo user"

page_router = APIRouter()


def a_page_app(*,
               database: DatabaseSettings,
               alert_sources: Mapping[str, AlertSource]) -> FastAPI:
    """The application an incident is read and ended on, hearing alerts from the
    sender it is handed.

    `alert_sources` is that sender, already built and typed as its port, by the name
    its address carries: it is heard at `/webhooks/alerts/<name>` and at
    `/webhooks/alerts`. An empty one hears none, and a second sender is a
    `ValueError`. Whether it verifies what it is sent is knowingly not asked
    (spec §14).

    `database` is where the pool opens.
    """
    app = FastAPI(lifespan=holding_a_pool(database))
    # An open page asks for the whole story every two seconds. It is rows of much
    # the same markup, so little of it is left once compressed.
    app.add_middleware(GZipMiddleware, compresslevel=5)
    hear_alerts_from(app, alert_sources)
    # Argus's own mark, the stylesheet and the scripts, all shipped with the
    # module and mounted from a path relative to it, so they resolve the same in
    # the container as in a local checkout.
    app.mount("/assets", FreshAssets(directory=Path(__file__).parent / "assets"), name="assets")
    app.include_router(page_router)
    # Starlette's, which FastAPI's own is one of: an address no route answers is
    # refused with it too.
    app.exception_handler(AnyHTTPException)(said_as_a_page)
    app.exception_handler(Exception)(said_as_a_failure)

    return app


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


def the_incident_the_page_goes_on_after(before: str | None = None) -> str | None:
    """The id in the address of an older page of the history, held to what an id in an
    incident's own address is - or `None` in that of the newest."""
    return the_incident_asked_for(before) if before is not None else None


type TheIncidentAskedFor = Annotated[str, Depends(the_incident_asked_for)]
type GoingOnAfter = Annotated[str | None, Depends(the_incident_the_page_goes_on_after)]
type ReadingAtOneMoment = Annotated[Connections, Depends(a_moment_of)]
# What everything that polls says the time by, so the page counts on Argus's
# clock and not on the browser's: a stack may run its own faster.
type TheClock = Annotated[Clock, Depends(the_clock)]

templates = Jinja2Templates(directory=Path(__file__).parent / "templates")

# A name no route hands over fails the page, rather than printing as nothing
# on one that otherwise looks right.
templates.env.undefined = StrictUndefined

# A time written the way the PDF writes it, so the pages and the file a manager
# is sent never show one moment two ways. Every other figure the postmortem
# shows arrives already written, in `postmortem_rendering`'s values.
templates.env.filters["utc"] = in_utc
templates.env.filters["clock"] = on_the_clock
# A time of day read beside another moment, with its day where that is not the
# other's.
templates.env.filters["time_beside"] = lambda at, beside: a_moment(to_iso(at),
                                                                   beside=to_iso(beside))
# A share and a ranking's confidence too, said as the postmortem says them.
templates.env.filters["share"] = said_as_a_share
templates.env.filters["confidence"] = said_as_a_confidence
templates.env.filters["references"] = with_references
templates.env.filters["marked_up"] = marked_up
templates.env.filters["from_markdown"] = from_markdown
# What a table's rows say, as one value: the table carries it, so a redraw leaves
# alone a table whose rows are the same.
templates.env.filters["version"] = lambda rows: a_version_of(*rows)
# What a template tells apart by name, so that a member that is renamed or gone fails the
# page as a name nobody hands over does, where its spelling would match nothing in silence.
templates.env.globals["EvidenceKind"] = EvidenceKind
templates.env.globals["IncidentStatus"] = IncidentStatus
templates.env.globals["Role"] = Role


@page_router.post("/incidents/{incident_id}/withdraw")
def withdraw(incident_id: TheIncidentAskedFor, ending: EndingAtAPersonsWord) -> Ended:
    """Withdraws an incident from Argus, at somebody's say-so.

    One of the two things this application exposes that change an incident, with
    `resolve`, and they are here because each is the human's own act rather than
    Argus's: this one stops the response and puts back what the response changed.
    Everything else here renders what was recorded.

    It decides nothing all the same. The incident is named and the incident record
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

    return Ended(incident_id=incident_id, status=IncidentStatus.WITHDRAWN)


@page_router.post("/incidents/{incident_id}/resolve")
def resolve(incident_id: TheIncidentAskedFor,
            response: Response,
            ending: EndingAtAPersonsWord,
            note: Annotated[str, Form()] = "") -> Ended:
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

    return Ended(incident_id=incident_id, status=IncidentStatus.RESOLVED)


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


@page_router.get("/", response_class=HTMLResponse)
def live_page(request: Request,
              connections: ReadingAtOneMoment,
              clock: TheClock) -> HTMLResponse:
    """What is happening now: the front door.

    An incident rather than a list of them. Somebody who opens Argus during an
    incident came for the incident, and a list in front of it is one click of
    indirection ahead of the only thing they wanted.
    """
    return templates.TemplateResponse(
        request, "live.html", {**_what_is_happening(connections)._asdict(), "the_clock": clock}
    )


@page_router.get("/now", response_class=HTMLResponse)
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
        request, "live_body.html", {**_what_is_happening(connections)._asdict(), "the_clock": clock}
    )


class _Happening(NamedTuple):
    """What the front page shows, by the names its template reads."""

    incident: LiveIncident | None
    # Which incident is the current one, where its record cannot be read.
    unreadable: str | None
    also_open: list[IncidentSummary]
    # The others that are over and that Argus is still at work on.
    finishing: list[IncidentSummary]


def _what_is_happening(connections: Connections) -> _Happening:
    """The current incident, or which one it is where its record cannot be read, and
    every other that is open or that Argus is still finishing.

    That failure alone is caught. One bad row would otherwise take the page down
    for as long as its incident is the current one, and any other failure - a
    database that does not answer - is not something the page can say it knows.
    """
    incident, unreadable = None, None

    with connections() as work:
        try:
            incident = reads.read_live_incident(work)
        except CurrentIncidentUnreadable as failure:
            logger.warning("current incident cannot be shown: its record cannot be read",
                           exc_info=True, extra={ARGUS_INCIDENT_ID: failure.incident_id})
            unreadable = failure.incident_id

        shown = incident.id if incident is not None else unreadable
        also_open = reads.read_open_besides(work, shown) if shown is not None else []
        finishing = reads.read_being_finished_besides(work, shown) if shown is not None else []

    return _Happening(incident, unreadable, also_open, finishing)


@page_router.get("/history", response_class=HTMLResponse)
def history_page(request: Request,
                 connections: ReadingAtOneMoment,
                 clock: TheClock,
                 before: GoingOnAfter) -> HTMLResponse:
    """The incidents Argus has been woken for, newest first and a page at a time:
    the newest, or those that go on after `before`.

    The ordering is the repository's. Deciding what "recent" means would be
    this page having an opinion about incidents, which is not its job.
    """
    return _the_history_in("history.html", request, connections, clock, before)


@page_router.get("/history/list", response_class=HTMLResponse)
def history_list(request: Request,
                 connections: ReadingAtOneMoment,
                 clock: TheClock) -> HTMLResponse:
    """The newest page on its own, for the history's poll to swap in.

    It never stops asking, unlike an incident's walk: some time after an
    incident ends there is nothing further to say of it, while the next incident
    is exactly what somebody watching this screen is waiting for.
    """
    return _the_history_in("history_list.html", request, connections, clock)


def _the_history_in(template: str,
                    request: Request,
                    connections: Connections,
                    clock: Clock,
                    before: str | None = None) -> HTMLResponse:
    """The history in the template given: the page, or the list its poll swaps
    in. One context for both, so what the page says its poll says too.

    Only the newest page asks again. An older one gains no incident, and what the
    poll answers with is the newest, which would take its place."""
    with connections() as work:
        history = reads.read_history(work, before)

    return templates.TemplateResponse(
        request,
        template,
        {
            "incidents": history.incidents,
            "older": history.older,
            "asks_again": before is None,
            "version": a_version_of(history),
            "the_clock": clock
        }
    )


@page_router.get("/incidents/{incident_id}", response_class=HTMLResponse)
def incident_page(request: Request,
                  incident_id: TheIncidentAskedFor,
                  connections: ReadingAtOneMoment,
                  clock: TheClock) -> HTMLResponse:
    """One incident's whole walk: the alert it opened on, every ranked
    candidate with what was tried for it, and the transitions it went through."""
    return _the_walk_in("incident.html", request, incident_id, connections, clock)


@page_router.get("/incidents/{incident_id}/walk", response_class=HTMLResponse)
def incident_walk(request: Request,
                  incident_id: TheIncidentAskedFor,
                  connections: ReadingAtOneMoment,
                  clock: TheClock) -> HTMLResponse:
    """The part of the page that changes while the incident runs.

    Served on its own so a poll swaps exactly what can move. The fragment
    carries its own instruction to poll again, so an incident that ended a while
    ago answers without one and the polling stops - see `walk.html`.
    """
    return _the_walk_in("walk.html", request, incident_id, connections, clock)


def _the_walk_in(template: str,
                 request: Request,
                 incident_id: str,
                 connections: Connections,
                 clock: Clock) -> HTMLResponse:
    """One incident's walk in the template given: its page, or the part of it
    the poll swaps in. One context for both, so what the page says its poll says
    too. Answers 404 for an incident Argus does not have."""
    with connections() as work, _said_where_unreadable(incident_id):
        account = reads.read_account(work, incident_id)
        story = with_what_waits_to_be_read(build_story(account), account, clock.now())
        incident = _an_incident_or_404(work, incident_id, account, beside=story)

    return templates.TemplateResponse(
        request,
        template,
        {"incident": incident,
         "story": story,
         "version": a_version_of(incident, story),
         "the_clock": clock}
    )


@page_router.get("/incidents/{incident_id}/postmortem", response_class=HTMLResponse)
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
        account = reads.read_account(work, incident_id)
        incident = _an_incident_or_404(work, incident_id, account)
        postmortem = reads.read_postmortem(work, incident, account, _the_address_of(request))

    resolution = the_reported_resolution(account)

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


@page_router.get("/incidents/{incident_id}/postmortem.pdf")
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
        account = reads.read_account(work, incident_id)
        incident = _an_incident_or_404(work, incident_id, account)
        postmortem = reads.read_postmortem(work, incident, account, _the_address_of(request))

    if postmortem is None:
        raise HTTPException(status_code=404, detail=f"incident {incident_id} has no postmortem")

    return Response(as_pdf(postmortem), media_type="application/pdf",
                    headers={"Content-Disposition":
                             f'attachment; filename="argus-postmortem-{incident_id}.pdf"'})


@page_router.get("/incidents/{incident_id}/synopsis.pdf")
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
        account = reads.read_account(work, incident_id)
        incident = _an_incident_or_404(work, incident_id, account)
        synopsis = reads.read_synopsis(
            work, incident, account,
            str(request.url_for("postmortem_page", incident_id=incident_id)))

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
                        account: Sequence[IncidentEvent],
                        beside: Story | None = None) -> IncidentDetail:
    """The incident, or the answer that there is no such incident.

    A 404 rather than an empty page: an id that never existed has no walk to be
    empty, and rendering one for it invents a record.

    `account` is what the page read of it, and `beside` the story shown on the same
    page, whose minutes and log lines the walk's findings lead to, and whose
    revisions its candidates say alike.
    """
    held = the_rows_held(beside.metrics, beside.logs, beside.flag_changes) if beside else None
    incident = reads.read_incident(work, incident_id, account,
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

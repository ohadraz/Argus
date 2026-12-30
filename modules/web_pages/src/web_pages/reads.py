"""Everything the view is allowed to know about an incident.

One place, because the incident page and the fragment it polls ask the same
question and would otherwise ask it twice, in two slightly different ways. It
reads through the incident record's roles and writes no SQL of its own:
`web_pages` holds no incident-domain logic (spec §7.9), and a query here would be
the beginning of a second opinion about what an incident is.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from typing import Final

from core.models import IncidentStatus
from core.stored import RowUnreadable
from incident_events import IncidentEvent
from incident_record import CurrentIncidentUnreadable, incident_reads_on, incidents_on_show_on
from narration import ShownRevision
from postgres import UnitOfWork
from postmortem_rendering import (
    RenderedPostmortem,
    SynopsisLines,
    render,
    the_reported_resolution,
    the_synopsis,
)

from web_pages.views import (
    IncidentDetail,
    IncidentList,
    IncidentSummary,
    LiveIncident,
    build_incident_detail,
    build_incident_summary,
    build_live_incident,
)

# How many the history shows at once: more than anybody reads down, and few
# enough to send again every two seconds.
INCIDENTS_ON_A_PAGE: Final = 50


def read_history(work: UnitOfWork, before: str | None = None) -> IncidentList:
    """The newest page of incidents, or the one that goes on after `before`, in
    the order the repository returns them."""
    page = incidents_on_show_on(work).recent(INCIDENTS_ON_A_PAGE, before)

    return IncidentList(
        incidents=[build_incident_summary(incident) for incident in page.incidents],
        older=page.older
    )


def read_account(work: UnitOfWork, incident_id: str) -> list[IncidentEvent]:
    """Everything one incident's account says, in the order it was said.

    Read once for a page and handed to each part of it that speaks from it: the
    account is the longest thing a page reads, and its walk's asks again every two
    seconds. Empty for an incident that recorded nothing, which is a real answer,
    and for one there is not.
    """
    return incident_reads_on(work).account(incident_id)


def read_incident(work: UnitOfWork,
                  incident_id: str,
                  account: Sequence[IncidentEvent],
                  minutes: Sequence[str] = (),
                  logged: Sequence[str] = (),
                  revisions: Mapping[str, ShownRevision] | None = None
                  ) -> IncidentDetail | None:
    """One incident's whole walk, or `None` where there is no such incident.

    `None` rather than an empty detail: an id that never existed has no walk to
    be empty, and the caller owes a reader that distinction.

    A read for each rather than one join, because each is a repository's own
    question and the join belongs to the view, which is where the answers are
    arranged for somebody to look at. `account` is the page's one reading of it,
    `minutes` and `logged` the rows the page beside the walk holds, for its
    findings to lead to, and `revisions` the revisions it names short, for its
    candidates to say alike.
    """
    reads = incident_reads_on(work)
    incident = reads.incident(incident_id)
    if incident is None:
        return None

    return build_incident_detail(
        incident,
        candidates=reads.candidates(incident_id),
        attempts=reads.actions(incident_id),
        account=account,
        minutes=minutes,
        logged=logged,
        revisions=revisions or {},
        still_at_work=reads.still_at_work(incident_id)
    )


def read_live_incident(work: UnitOfWork) -> LiveIncident | None:
    """The incident somebody opening Argus is looking for, or `None` when there
    has never been one.

    Which incident that is belongs to the repository - "the newest one being
    worked on, else the newest waiting to be, else the newest there is" is a
    question about the rows, and answering it here would be this page deciding
    what counts as current.

    Raises `CurrentIncidentUnreadable` where that incident's row, any line of
    its account, or how far its run has got cannot be read.
    """
    incident = incidents_on_show_on(work).current()

    if incident is None:
        return None

    reads = incident_reads_on(work)

    try:
        account = reads.account(incident.id)
        still_at_work = reads.still_at_work(incident.id)
    except RowUnreadable as failure:
        raise CurrentIncidentUnreadable(incident.id) from failure

    return build_live_incident(incident, account, still_at_work=still_at_work)


def read_open_besides(work: UnitOfWork, incident_id: str) -> list[IncidentSummary]:
    """Every incident still open but the one the front page shows."""
    return [build_incident_summary(incident)
            for incident in incidents_on_show_on(work).open_besides(incident_id)]


def read_being_finished_besides(work: UnitOfWork, incident_id: str) -> list[IncidentSummary]:
    """Every incident that is over and that Argus is still at work on, but the
    one the front page shows."""
    return [build_incident_summary(incident)
            for incident in incidents_on_show_on(work).being_finished_besides(incident_id)]


def read_postmortem(work: UnitOfWork,
                    incident: IncidentDetail,
                    account: Sequence[IncidentEvent],
                    address_of: Callable[[str], str]) -> RenderedPostmortem | None:
    """The postmortem as it is read, where one has been written.

    Rendered here, from the row and the incident's events, so the page and the
    PDF are handed the same document. `address_of` gives an incident's page by
    its full address, which only the request knows.
    """
    postmortem = incident_reads_on(work).postmortem(incident.id)
    if postmortem is None:
        return None

    return render(postmortem, incident.alert, account, address_of)


def a_postmortem_may_come(incident: IncidentDetail) -> bool:
    """Whether a postmortem not written yet may still be: Argus writes one as
    the last of its work on an incident, and none for one that was withdrawn.

    Asked of the run rather than of how long ago the incident ended. One whose
    run failed will never have one, and one whose run waits for the model may
    have it hours later.
    """
    return incident.status is not IncidentStatus.WITHDRAWN and incident.still_at_work


def read_synopsis(work: UnitOfWork,
                  incident: IncidentDetail,
                  account: Sequence[IncidentEvent],
                  postmortem_at: str) -> SynopsisLines | None:
    """The executive synopsis as it is read, where one was written and not
    given up - and so sent. `postmortem_at` is the full postmortem's address,
    which only the request knows."""
    reads = incident_reads_on(work)
    synopsis = reads.synopsis(incident.id)
    postmortem = reads.postmortem(incident.id)
    if synopsis is None or synopsis.overview is None or postmortem is None:
        return None

    return the_synopsis(synopsis, postmortem, incident.alert,
                        the_reported_resolution(account),
                        postmortem_at)

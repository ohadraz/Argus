"""The executive synopsis's reads of its incident (spec §7.6).

The synopsis's writer holds no connection and reads no rows; what it needs is
the stored postmortem, the incident and its account, and reading them is the
Orchestrator's work. They are read at one moment, so that no part of what the
synopsis is written from is a later incident than another.
"""

from __future__ import annotations

from collections.abc import Callable
from contextlib import AbstractContextManager

from agent_runtime import LLMClient
from core.replay import Recorder, Replay
from core.replay import nobody as records_nothing
from executive_synopsis import the_response_priced, write_executive_synopsis
from incident_cost import MoneySources
from incident_record import incident_reads_on
from postgres import Connections, UnitOfWork, at_one_moment
from postmortem_contract import ExecutiveSynopsisDocument
from postmortem_rendering import (
    as_text,
    render,
    the_reported_resolution,
    the_resolution_list,
    the_synopsis_figures,
    the_synopsis_figures_said,
)

# How the synopsis reads its incident: one connection, every read on it at one
# moment (`postgres.at_one_moment`). A parameter so a suite can see that it was.
type ReadingAt = Callable[[Connections], AbstractContextManager[UnitOfWork]]


def write_synopsis_for(incident_id: str,
                       connections: Connections,
                       money: MoneySources,
                       client_for: Callable[[Replay], LLMClient],
                       judge_for: Callable[[Replay], LLMClient],
                       address_of: Callable[[str], str],
                       recorder: Recorder = records_nothing,
                       last_try: Callable[[], bool] = lambda: False,
                       *,
                       reading_at: ReadingAt = at_one_moment
                       ) -> ExecutiveSynopsisDocument:
    """The executive synopsis for one incident, from its stored postmortem.

    The response is priced first, from the postmortem's minutes by title at
    the bands `money` reads, since its cost is one of the figures. The figures
    and the resolution are worded here, as the postmortem's page words them -
    with a person's resolution read off the account, as the page reads it - and
    handed to the agent: what the page says is not the agent's to work out.
    Read off the row rather than handed from the postmortem's node, which
    stores it and moves on - the postmortem is not changed for the synopsis's
    sake.

    And the whole postmortem as its reader reads it, with every label its rows
    go by, for the grounding judge (`judge_for`) to read the overview against:
    the document a reader of both would hold the overview to. `address_of`
    gives an incident's page by its id, as the page itself links one.

    `last_try` is asked once, as the postmortem's is: on the run's last try a
    model that cannot be reached gives the overview up rather than failing the
    run.

    The incident, its postmortem and its account are read at one moment
    (`reading_at`), as the postmortem's evidence is.
    """
    with reading_at(connections) as work:
        reads = incident_reads_on(work)
        incident = reads.incident(incident_id)
        postmortem = reads.postmortem(incident_id)
        account = reads.account(incident_id)

    if incident is None or postmortem is None:
        raise ValueError(f"no postmortem for incident [{incident_id}] to write a synopsis of")

    alert = incident.alert
    rendered = render(postmortem, alert, account, address_of)
    # Priced before the figures are worded, since the cost is one of them.
    cost = the_response_priced(postmortem.minutes_by_title, money)

    return write_executive_synopsis(
        postmortem,
        incident_id=incident_id,
        service=alert.service,
        cost=cost,
        figures=the_synopsis_figures(postmortem, alert, cost),
        said=the_synopsis_figures_said(postmortem, alert, cost),
        resolution=the_resolution_list(postmortem, the_reported_resolution(account)),
        document=as_text(rendered),
        labels=rendered.labels,
        llm=client_for(Replay(incident_id, recorder)),
        judge=judge_for(Replay(incident_id, recorder)),
        outage_ends_it=last_try())

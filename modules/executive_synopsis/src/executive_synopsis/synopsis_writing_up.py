"""One incident's synopsis, from its record to the document (spec §7.6).

What the walk's synopsis step is handed, built from where the incident is read,
which bands price the response, and which model writes: read the incident
written up, price the response, word the figures and the resolution as the
postmortem's page words them, and write.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Protocol

from agent_runtime import LLMClient
from core.replay import Recorder, Replay
from incident_cost import MoneySources
from postmortem_contract import ExecutiveSynopsisDocument, PostmortemDocument, PricedResponse
from postmortem_rendering import (
    as_text,
    render,
    the_reported_resolution,
    the_resolution_list,
    the_synopsis_figures,
    the_synopsis_figures_said,
)

from executive_synopsis.synopsis_pricing import the_response_priced
from executive_synopsis.synopsis_writing import write_executive_synopsis
from executive_synopsis.written_up import WrittenUpIncidents


class Writing(Protocol):
    """The synopsis written from what is already worded (`write_executive_synopsis`)."""

    def __call__(self,
                 postmortem: PostmortemDocument,
                 /,
                 *,
                 incident_id: str,
                 service: str,
                 cost: PricedResponse,
                 figures: Mapping[str, str],
                 said: Mapping[str, str],
                 resolution: Sequence[str],
                 document: str,
                 labels: frozenset[str],
                 llm: LLMClient,
                 judge: LLMClient,
                 outage_ends_it: bool) -> ExecutiveSynopsisDocument:
        ...


@dataclass(frozen=True, kw_only=True)
class SynopsisWriter:
    """What writes an incident's executive synopsis - built once, by the worker's
    root, from everything it needs, and asked with an incident.

    Every field but the last is required, so that one left out is a type error
    where this is built rather than a collaborator that does nothing; the last
    defaults to the real thing. The incident is no field here: it comes with
    each call of `write`.

    `incidents` is the incident's record as a synopsis reads it, and `money`
    where the bands the response is priced at are read.

    `client_for` and `judge_for` are factories, as the postmortem's are: each
    client files its calls under the incident it is built for, with `recorder` -
    the process's, one for every incident.

    `address_of` gives an incident's page by its id, as the page itself links
    one.

    `last_try` is asked once, as the postmortem's is: on the run's last try a
    model that cannot be reached gives the overview up rather than failing the
    run.

    `writing` writes the synopsis from what `write` has worded, and is a seam for
    what it is handed: a test of this asserts that, where a test of the writing
    asserts the synopsis.
    """

    incidents: WrittenUpIncidents
    money: MoneySources
    client_for: Callable[[Replay], LLMClient]
    judge_for: Callable[[Replay], LLMClient]
    address_of: Callable[[str], str]
    recorder: Recorder
    last_try: Callable[[], bool]
    writing: Writing = write_executive_synopsis

    def write(self, incident_id: str, /) -> ExecutiveSynopsisDocument:
        """The executive synopsis for one incident, from its stored postmortem.

        The incident is read through `incidents`, its postmortem and its account
        at one moment, as the postmortem's evidence is. Read off the record
        rather than handed from the postmortem's node, which stores it and moves
        on - the postmortem is not changed for the synopsis's sake.

        The response is priced first, from the postmortem's minutes by title at
        the bands `money` reads, since its cost is one of the figures. The
        figures and the resolution are worded here, as the postmortem's page
        words them - with a person's resolution read off the account, as the
        page reads it - and handed to the agent: what the page says is not the
        agent's to work out.

        And the whole postmortem as its reader reads it, with every label its
        rows go by, for the grounding judge (`judge_for`) to read the overview
        against: the document a reader of both would hold the overview to.
        """
        incident = self.incidents.written_up(incident_id)

        if incident is None:
            raise ValueError(f"no postmortem for incident [{incident_id}] to write a synopsis of")

        alert, postmortem = incident.alert, incident.postmortem
        rendered = render(postmortem, alert, incident.account, self.address_of)
        # Priced before the figures are worded, since the cost is one of them.
        cost = the_response_priced(postmortem.minutes_by_title, self.money)

        return self.writing(
            postmortem,
            incident_id=incident_id,
            service=alert.service,
            cost=cost,
            figures=the_synopsis_figures(postmortem, alert, cost),
            said=the_synopsis_figures_said(postmortem, alert, cost),
            resolution=the_resolution_list(postmortem, the_reported_resolution(incident.account)),
            document=as_text(rendered),
            labels=rendered.labels,
            llm=self.client_for(Replay(incident_id, self.recorder)),
            judge=self.judge_for(Replay(incident_id, self.recorder)),
            outage_ends_it=self.last_try())

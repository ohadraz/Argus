"""The executive synopsis, written from the stored postmortem.

A step of its own after the postmortem, which it reads and never changes. The
response arrives already priced from the postmortem's minutes by title
(`synopsis_pricing`), since the figures the overview may name include its
cost. The overview is the model's, kept or given up by its own conversation
(`synopsis_conversation`).

The figures and the resolution arrive already worded, as the postmortem's page
words them and as prose says them: the page's words are not the Postmortem Writer's to
work out.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Protocol

from agent_runtime import LLMClient
from grounded_writing import the_pull_request_named
from postmortem_contract import (
    ExecutiveSynopsisDocument,
    PostmortemDocument,
    PricedResponse,
    the_shared_page_said,
)

from executive_synopsis.synopsis_conversation import Overview, the_overview
from executive_synopsis.synopsis_prompting import Paging, paging_of


class Overviewing(Protocol):
    """The conversation that comes to the overview (`the_overview`)."""

    def __call__(self,
                 llm: LLMClient,
                 /,
                 *,
                 service: str,
                 symptom: str | None,
                 cause: str | None,
                 figures: Mapping[str, str],
                 said: Mapping[str, str],
                 paging: Paging,
                 disproven: bool,
                 memory_unread: bool,
                 resolution: Sequence[str],
                 judge: LLMClient,
                 document: str,
                 labels: frozenset[str],
                 outage_ends_it: bool) -> Overview:
        ...


def write_executive_synopsis(postmortem: PostmortemDocument,
                             *,
                             service: str,
                             cost: PricedResponse,
                             figures: Mapping[str, str],
                             said: Mapping[str, str],
                             resolution: Sequence[str],
                             document: str,
                             labels: frozenset[str],
                             llm: LLMClient,
                             judge: LLMClient,
                             outage_ends_it: bool,
                             overview_of: Overviewing = the_overview
                             ) -> ExecutiveSynopsisDocument:
    """The synopsis of one written-up incident: its overview, or why there is
    none, beside what the response cost (`cost`, `the_response_priced`).

    `figures` are as the tiles write them, which the model is shown; `said` the
    same, as prose says them, which the overview kept has written in. Any pull
    request the overview names is the record's, as in the postmortem's prose.

    `document` is the postmortem as its reader reads it, and `labels` every
    label its rows go by: what `judge` reads the overview against.
    `outage_ends_it` is whether a model that cannot be reached gives the
    overview up, as on a run's last try, rather than failing the run.
    """
    overview = overview_of(llm, service=service, symptom=postmortem.symptom,
                           cause=postmortem.cause_in_plain_words, figures=figures, said=said,
                           paging=paging_of(paged=postmortem.paged,
                                            responders=postmortem.responders),
                           disproven=postmortem.disproven_at is not None,
                           memory_unread=(postmortem.detection is not None
                                          and postmortem.detection.memory_unread),
                           resolution=resolution, judge=judge, document=document,
                           labels=labels, outage_ends_it=outage_ends_it)

    return ExecutiveSynopsisDocument(
        **cost.model_dump(),
        overview=(the_pull_request_named(overview.text, postmortem.pull_request)
                  if overview.text is not None else None),
        withheld_because=overview.withheld_because,
        response_shared=the_shared_page_said(postmortem.shared_with)
    )

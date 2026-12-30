"""What the model is asked.

The model is handed the incident and the figures Argus already computed, and
asked only for the parts prose can carry - what went wrong, in what words, for
which audience. It writes no figure itself. Every figure in the document is
measured, and a model's restatement of one - rounded, worked out again, or
spelled out in words - is a second answer nobody can tell apart from the first.
So every figure it is shown carries a name after it, and it writes the name
where the figure goes; code writes the figure in (`figures_written`).

The brief's sections are each a module of their own - the paging
(`paging_told`), the outage (`outage_told`), the harm (`harm_told`), the
evidence (`evidence_told`) and what the record already holds (`record_told`) -
and this one says their order, and the lines that belong to none. The answer
arrives through the tool in `submission`.

What it reads is said the way a reader says it: every instant to the second,
and every span in days, hours and minutes. The record keeps what it measured -
the timeline is sorted on it - but a model told "0.10 hours", or six digits past
the second, either does the arithmetic or repeats the figure.
"""

from __future__ import annotations

from collections.abc import Sequence

from agent_runtime import Ask, Transcript, Turn, fenced, sent_back
from conversation_contract import ThreadMessage, labelled
from core import to_iso
from grounded_writing import Figure

from postmortem_writing.answer import (
    ADDRESSED_BY_FIELD,
    ANSWERS_FIELD,
    CAUSAL_CHAIN_FIELD,
    LEAD_EFFECTS_FIELD,
    SUBMIT_TOOL_NAME,
)
from postmortem_writing.citations import the_cause_measured, the_evidence_listed
from postmortem_writing.evidence import IncidentEvidence
from postmortem_writing.evidence_told import the_evidence_told
from postmortem_writing.figures import (
    ALERT_RAISED_FIGURE,
    ARGUS_STOPPED_FIGURE,
    HELD_FIGURE,
    figure_named,
    figures_of,
    the_day_it_began,
    the_evidence_figures,
    the_finding_named,
    the_log_group_figures,
    the_narration_figures,
)
from postmortem_writing.harm_told import the_harm_told
from postmortem_writing.log_groups import the_groups_of
from postmortem_writing.measuring import Measurements
from postmortem_writing.outage_told import the_outage_told
from postmortem_writing.paging_told import the_paging_told
from postmortem_writing.record_told import the_record_told
from postmortem_writing.sections import labels_of_the_narration, the_alert_labelled


def opening_ask(evidence: IncidentEvidence, measured: Measurements) -> Transcript:
    """The whole incident in one message, with nothing left to go and fetch.

    A single `Ask` rather than a conversation: by the time a postmortem is
    written the evidence is settled, and a model given tools to read more
    would re-open an investigation that has already finished.
    """
    return [Ask(text="\n".join([
        _the_whole_incident(evidence, measured),
        "",
        f"Call {SUBMIT_TOOL_NAME} with your answer."
    ]))]


def _the_whole_incident(evidence: IncidentEvidence, measured: Measurements) -> str:
    """Everything Argus knows, written once and used by both asks.

    Every figure in it is shown with its name after it, which is how the
    answer states one.
    """
    figures = figures_of(evidence, measured)

    return "\n".join([
        "Write the postmortem for the incident below.",
        "",
        f"Alert: {evidence.alert_title}",
        # The sender's own words, where it wrote any: for a check that measured
        # what it paged on - how many totals were wrong, since when - they are
        # the incident's first measurement, and shown the title alone a model
        # credited those figures to the Investigator and hedged them.
        *([f"What the alert said [{cited.label}]: {the_finding_named(cited.text)}"
           for cited in the_alert_labelled(evidence)]),
        f"Alert raised: {figure_named(ALERT_RAISED_FIGURE, figures)}",
        *the_paging_told(evidence, measured),
        *the_outage_told(evidence, measured),
        # Said as nothing but how long it was held: not the end of the response,
        # since a walk that recommends or mitigates goes on to Code-Fix after
        # it; not an ending, since an escalated incident has not ended; and not
        # the last change of status, since a person can resolve it after.
        f"Argus held the incident for {figure_named(HELD_FIGURE, figures)}, "
        f"until {figure_named(ARGUS_STOPPED_FIGURE, figures)}. That is not "
        f"{'' if evidence.disproven else 'how long the fault lasted, nor '}how long Argus "
        f"went on working - leave it out of your answer.",
        *the_harm_told(evidence, measured),
        *the_evidence_told(evidence, measured),
        *the_record_told(evidence, measured),
        "",
        f"Cite evidence in {CAUSAL_CHAIN_FIELD} by its label. In a contributing "
        f"factor's {ADDRESSED_BY_FIELD}, name the record's own action items that answer "
        f"it, by their number; an item you propose names the factors it answers in its "
        f"{ANSWERS_FIELD}, by their labels.",
        *_what_people_told_it(evidence.leads)
    ])


def figures_shown(evidence: IncidentEvidence, measured: Measurements) -> dict[str, Figure]:
    """Every figure the model is shown, by its name: what Argus measured, what
    the alert said, and what each piece of evidence states.

    One list for the asking and the reading of the answer alike - a figure
    shown and not on it is one the check refuses and nothing writes in.

    The walk's own lines apart from the rest: a time of day in one is Argus's,
    on a day it said, and in anything else is in its writer's words.
    """
    listed = the_evidence_listed(evidence, measured)
    walked = _the_walk_s_labels(evidence)
    day = the_day_it_began(evidence, measured)
    groups = the_groups_of(evidence.log_entries, measured.metrics_stopped_at, day,
                           acted_at=evidence.first_acted_at,
                           metrics_resumed_at=measured.metrics_resumed_at)
    in_a_group = {group.cited.label for group in groups}
    cause_measured = the_cause_measured(evidence, measured)
    measured_rows = {cited.label for cited, _ in cause_measured}

    return (figures_of(evidence, measured)
            | the_evidence_figures([cited for cited in listed
                                    if cited.label not in walked | in_a_group | measured_rows],
                                   day)
            | the_narration_figures([cited for cited in listed if cited.label in walked], day)
            | the_log_group_figures(groups, day)
            | {name: figure
               for cited, figures_of_its_kind in cause_measured
               for name, figure in figures_of_its_kind(cited).items()})


def _the_walk_s_labels(evidence: IncidentEvidence) -> set[str]:
    """The labels of the narration's lines the walk said, not those outside it."""
    return {label
            for entry, label in zip(evidence.timeline, labels_of_the_narration(evidence.timeline),
                                    strict=True)
            if not entry.outside_the_walk}


def _what_people_told_it(leads: Sequence[ThreadMessage]) -> list[str]:
    """What people wrote in the incident's thread, each with what the
    investigation made of it - and the ask to say what each changed.

    The standing travels with the words because the two are one fact: the
    words alone read as advice Argus followed, and the standing alone as a
    verdict on nothing. A lead written too late to be weighed is said to be,
    rather than shown bare as one nobody doubted. And when it was weighed is
    said: before anything was tried, so a lead refuted then can name the
    cause an action later confirmed, and a document reporting the standing
    bare would say the person was wrong.

    Only where somebody wrote: a heading over nothing tells the model there is
    something it has failed to see.
    """
    if not leads:
        return []

    return [
        "",
        "What people working the incident wrote in its thread:",
        *(f"  - {_a_lead_as_a_line(label, lead)}" for label, lead in labelled(leads)),
        "Each was weighed on what the investigation had read, before anything was "
        "tried. Where the actions above say otherwise, the actions are the later word.",
        f"For each, say in {LEAD_EFFECTS_FIELD} whether it changed what was done."
    ]


def _a_lead_as_a_line(label: str, lead: ThreadMessage) -> str:
    """One lead: its label, who wrote it and when, and its standing, then its
    words, fenced - after what Argus says of it, so nothing the person wrote
    can pass for that.

    Who by name where the chat platform gave one, and by its id for them where
    it could not: the one name Argus holds, and one a reader can look up.
    """
    who = lead.person_name or lead.person_id
    line = f"{label} ({who}, {to_iso(lead.written_at)})"

    if lead.weighing is None:
        line = f"{line} - never weighed by the investigation"
    else:
        line = (f"{line} - the investigation found it {lead.weighing.standing.value}: "
                f"{lead.weighing.reason}")

    return f"{line}\n{fenced(lead.text)}"


def opening_ask_again(asked: Transcript, faults: list[str]) -> Transcript:
    """The same incident put again, for a model that answered with no call.

    The last resort, and only reachable when there is no submission to refuse
    (see `rejecting`). It repeats what was asked rather than referring back to
    it, because a conversation the model did not take part in the shape of is
    not a conversation to continue.
    """
    return [
        *asked,
        Ask(text="\n".join([
            "Your previous answer could not be used:",
            *(f"  - {fault}" for fault in faults),
            "",
            f"Answer by calling {SUBMIT_TOOL_NAME}, and not in prose."
        ]))
    ]


def rejecting(asked: Transcript, submitted: Turn, faults: list[str]) -> Transcript:
    """The same conversation, with the submission answered and refused.

    Not a second conversation. The model's answer was a tool call, and a call
    is answered by its result - which is exactly where a refusal belongs: the
    model sees what it submitted, is told what was wrong with it, and corrects
    that rather than writing a fresh document from an instruction that arrived
    out of nowhere. It is also the only shape a provider will take, since one
    that has seen a tool call expects its result next.

    The result is marked failed, which is how a tool says "this is something
    to fix" rather than "this is what I found out".

    Every call the turn made is answered, not only the first: a provider
    expects one result per call, together, and a model that submitted twice -
    the second a placeholder - would otherwise be refused in a conversation
    the provider will not continue.
    """
    return sent_back(asked, submitted, "\n".join([
        "Your postmortem was not accepted:",
        *(f"  - {fault}" for fault in faults),
        "",
        f"Call {SUBMIT_TOOL_NAME} again with the whole answer, corrected."
    ]))

"""The whole postmortem as a reader reads it: its title, its head, and every
section under its heading, in the order of Google's example postmortem - what
happened and for how long before why.

What is read off the record rather than the document - a person's resolution -
is read here, once, and handed to every part that says it.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Collection, Iterator, Mapping, Sequence
from datetime import date
from string import digits
from typing import Any, Final

from core.models import Alert
from incident_events import IncidentEvent
from narration import as_shown, the_short_forms
from postmortem_contract import Postmortem
from pydantic import BaseModel, ConfigDict
from wording import said_short

from postmortem_rendering.action_items import ActionItemsSection, the_action_items
from postmortem_rendering.actions_taken import ActionsTakenSection, the_actions_taken
from postmortem_rendering.cause import CauseSection, the_cause
from postmortem_rendering.cost import the_response_effort
from postmortem_rendering.detection import DetectionSection, the_detection
from postmortem_rendering.formatting import on_the_clock_of
from postmortem_rendering.head import Head, a_head, a_title, the_day_it_is_dated_by
from postmortem_rendering.hypotheses import HypothesesSection, the_hypotheses
from postmortem_rendering.impact import (
    Card,
    ImpactSection,
    the_alert_s_own_finding,
    the_impact,
)
from postmortem_rendering.leads import LeadItem, the_leads
from postmortem_rendering.lessons import LessonList, the_lessons
from postmortem_rendering.lines import Line, Role, Run
from postmortem_rendering.resolution import the_escalation, the_reported_resolution
from postmortem_rendering.review import ReviewSection, the_review
from postmortem_rendering.section_keys import SectionKey
from postmortem_rendering.supporting import (
    EvidenceKind,
    EvidenceList,
    EvidenceRow,
    SupportingSection,
    the_supporting_information,
)
from postmortem_rendering.timeline import TimelineRow, TimelineSection, the_timeline
from postmortem_rendering.trigger import TriggerSection, the_trigger

# Every section by the key a destination knows it by, and the heading it is
# shown under - in the keys' own order, which is the order it is read.
_HEADINGS: Final[dict[SectionKey, str]] = {
    SectionKey.SUMMARY: "Summary",
    SectionKey.IMPACT: "Impact",
    SectionKey.CAUSE: "Root cause and contributing factors",
    SectionKey.HYPOTHESES: "Hypotheses considered",
    SectionKey.TRIGGER: "Trigger",
    SectionKey.RESOLUTION: "Resolution",
    SectionKey.DETECTION: "Detection",
    SectionKey.ACTION_ITEMS: "Action items",
    SectionKey.LESSONS: "Lessons learned",
    SectionKey.TIMELINE: "Timeline",
    SectionKey.LEADS: "What people told Argus",
    SectionKey.RESPONSE_EFFORT: "Response effort",
    SectionKey.SUPPORTING: "Supporting information",
    SectionKey.REVIEW: "Review checklist"
}
# A section with no heading is one no destination prints: refused as this
# module is imported, rather than found missing from a document.
if list(_HEADINGS) != list(SectionKey):
    raise TypeError(f"the headings {[str(key) for key in _HEADINGS]} are not every section, "
                    f"in order: {[str(key) for key in SectionKey]}")


class RenderedPostmortem(BaseModel):
    """Everything a postmortem says, worked out once for every destination.

    `headings` names each section shown, in order, by the key a destination
    knows it by (`SectionKey`) - every section but what people told Argus,
    which an incident nobody wrote in has none of.
    """

    model_config = ConfigDict(frozen=True)

    incident_id: str
    title: Line
    head: Head
    headings: dict[SectionKey, str]
    summary: Line | None
    summary_absent: str | None
    impact: ImpactSection
    cause: CauseSection
    hypotheses: HypothesesSection
    trigger: TriggerSection
    actions_taken: ActionsTakenSection
    detection: DetectionSection
    action_items: ActionItemsSection
    lessons: tuple[LessonList, ...]
    timeline: TimelineSection
    leads: tuple[LeadItem, ...]
    cost: tuple[Card, ...]
    supporting: SupportingSection
    review: ReviewSection

    @property
    def labels(self) -> frozenset[str]:
        """Every label a row of the document goes by - a hypothesis, a step
        taken, an action item, a labelled line of the timeline, a piece of
        evidence of any kind, a lead, what the alert said - and so every label
        the prose can cite with a row to lead to."""
        return frozenset({*(label for row in self.hypotheses.rows for label in row.labels),
                          *(step.label for step in self.actions_taken.steps if step.label),
                          *(row.number for row in self.action_items.rows),
                          *(row.label for row in self.timeline.rows if row.label),
                          *(row.label for listed in self.supporting.evidence
                            for row in listed.rows),
                          *(lead.label for lead in self.leads),
                          *((self.detection.said.label,) if self.detection.said else ()),
                          *((self.impact.finding_label,) if self.impact.finding_label else ())})


def render(postmortem: Postmortem,
           alert: Alert,
           events: Sequence[IncidentEvent],
           address_of: Callable[[str], str]) -> RenderedPostmortem:
    """A written postmortem as it is read, with a person's resolution taken
    from the incident's `events` and every link to an incident written from
    `address_of`, which gives an incident's page by its full address - this
    one's, and any earlier one a line of its timeline is about."""
    resolution = the_reported_resolution(events)
    leads = the_leads(postmortem)
    day = the_day_it_is_dated_by(postmortem)
    hypotheses = the_hypotheses(postmortem, day)
    actions_taken = the_actions_taken(postmortem, resolution, day)
    action_items = the_action_items(postmortem)
    timeline = the_timeline(postmortem, address_of)
    supporting = the_supporting_information(postmortem, address_of(postmortem.incident_id))
    detection = the_detection(postmortem, alert)
    impact = the_impact(postmortem, alert)
    rows = _the_rows(hypotheses, actions_taken, action_items, timeline, leads, supporting,
                     detection, _the_lines_cited_at(postmortem, day))
    # What the alert said, where Impact is the one place it is said - whole
    # there, and by its label wherever the chain cites it.
    found = the_alert_s_own_finding(alert)
    said_above: frozenset[str] = frozenset()
    if impact.finding_label and found:
        rows[impact.finding_label] = Line(runs=(Run(text=found),))
        said_above = frozenset({impact.finding_label})

    rendered = RenderedPostmortem(
        incident_id=postmortem.incident_id,
        title=a_title(postmortem, alert),
        head=a_head(postmortem, alert, resolution, the_escalation(events)),
        headings={key: heading for key, heading in _HEADINGS.items()
                  if key is not SectionKey.LEADS or leads},
        summary=_the_summary(postmortem),
        summary_absent=None if postmortem.executive_summary else "No summary was written.",
        impact=impact,
        cause=the_cause(postmortem, rows, said_above),
        hypotheses=hypotheses,
        trigger=the_trigger(postmortem, alert),
        actions_taken=actions_taken,
        detection=detection,
        action_items=action_items,
        lessons=the_lessons(postmortem),
        timeline=timeline,
        leads=leads,
        cost=the_response_effort(postmortem),
        supporting=supporting,
        review=the_review(postmortem))
    rendered = _without_the_lines_the_next_says(rendered, postmortem, address_of)

    if day is None:
        return rendered

    return rendered.model_copy(update={
        name: _said_on(getattr(rendered, name), day)
        for name in RenderedPostmortem.model_fields if name not in _WHERE_THE_DAY_IS_SAID
    })


# What says the incident's day, and so keeps every moment's date: the rest of
# the document says a moment of that day by its time alone.
_WHERE_THE_DAY_IS_SAID: Final = frozenset({"title", "head"})


def _said_on(value: Any, day: date) -> Any:
    """`value` with every moment in it that falls on `day` said by its time
    alone, however deep in a section it sits.

    Here, once, rather than in each section: every section says its moments
    with `Run.a_moment`, and a section that forgot to pass the day on would
    say its moments as though on another one - which is the defect this ends.
    """
    return _with_each_part(value, lambda part: part.said_on(day) if isinstance(part, Run)
                           else part)


def _with_each_part(value: Any, anew: Callable[[Any], Any]) -> Any:
    """`value` with what `anew` answers in place of every part of it, however deep in a
    section the part sits. A run is one part: nothing inside it is asked about."""
    value = anew(value)

    match value:
        case Run():
            return value
        case BaseModel():
            return value.model_copy(update={name: _with_each_part(getattr(value, name), anew)
                                            for name in type(value).model_fields})
        case tuple() | list():
            return type(value)(_with_each_part(each, anew) for each in value)
        case dict():
            return {key: _with_each_part(each, anew) for key, each in value.items()}
        case _:
            return value


def _the_runs_in(value: Any) -> Iterator[Run]:
    """Every run in `value`, however deep in a section it sits."""
    match value:
        case Run():
            yield value
        case BaseModel():
            for name in type(value).model_fields:
                yield from _the_runs_in(getattr(value, name))
        case tuple() | list():
            for each in value:
                yield from _the_runs_in(each)
        case dict():
            for each in value.values():
                yield from _the_runs_in(each)
        case _:
            pass


def _without_the_lines_the_next_says(rendered: RenderedPostmortem,
                                     postmortem: Postmortem,
                                     address_of: Callable[[str], str]) -> RenderedPostmortem:
    """`rendered` without the lines of its timeline that say only that an
    agent was called in - which the line after it, the agent at work, says
    already - and every line it keeps counted again, wherever the page says
    its label: a citation, or a label in the model's prose, which the page
    cuts out as one only once it is shown.

    Only as the page says them: the record keeps every line, under the label
    the model was shown and cited it by, so an answer replays as it was given.
    Counted as the record counts them, the walk's and those outside it apart.
    A line something cites is kept: a citation of a line the page does not
    show leads nowhere.

    Laid out again over what is kept, since a day is said where it changes: the
    line left out may be the one that said it.
    """
    cited = _the_labels_cited_in(rendered, frozenset(entry.label for entry in postmortem.timeline
                                                     if entry.label))
    left_out = {entry.label for entry in postmortem.timeline
                if entry.an_agent_called_in and entry.label and entry.label not in cited}
    if not left_out:
        return rendered

    timeline = the_timeline(
        postmortem.model_copy(update={"timeline": [entry for entry in postmortem.timeline
                                                   if entry.label not in left_out]}),
        address_of
    )
    counted: Counter[str] = Counter()
    labels: dict[str, str] = {}
    for row in timeline.rows:
        if row.label:
            prefix = row.label.rstrip(digits)
            counted[prefix] += 1
            labels[row.label] = f"{prefix}{counted[prefix]}"

    relabelled: RenderedPostmortem = _relabelled(
        rendered.model_copy(update={"timeline": timeline}), labels
    )

    return relabelled


def _the_labels_cited_in(value: Any, lines: frozenset[str]) -> set[str]:
    """Every label a citation anywhere in `value` leads to, and each of the
    timeline's `lines` the model's prose names - as the page finds one to cut
    out: whole, and outside the code it quotes."""
    runs = list(_the_runs_in(value))

    return ({run.address for run in runs if run.role is Role.CITATION and run.address}
            | {piece.text for run in runs if run.role is Role.PROSE
               for piece in _the_prose_cut_at(run, lines) if piece.role is Role.CITATION})


def _the_prose_cut_at(run: Run, labels: Collection[str]) -> tuple[Run, ...]:
    """A run of prose cut at the code it quotes and, outside it, at each of
    `labels` it names - each code with its backticks back on, so the pieces
    say the prose again when joined."""
    return tuple(piece
                 for quoted in run.with_code_set_apart()
                 for piece in ((quoted.model_copy(update={"text": f"`{quoted.text}`"}),)
                               if quoted.role is Role.CODE else quoted.with_citations(labels)))


def _relabelled(value: Any, labels: Mapping[str, str]) -> Any:
    """`value` with every line of the timeline, every citation of one and
    every label of one in the model's prose going by its label in `labels` -
    however deep in a section it sits, as `_said_on` says every moment. Prose
    stays prose, for the page to cut the label it now says out of."""
    def by_its_label(part: Any) -> Any:
        match part:
            case Run(role=Role.PROSE):
                return part.model_copy(update={"text": "".join(
                    labels[piece.text] if piece.role is Role.CITATION else piece.text
                    for piece in _the_prose_cut_at(part, labels))})
            case Run(role=Role.CITATION) if said := labels.get(part.address or ""):
                return part.model_copy(update={"text": said, "address": said})
            case TimelineRow() if counted := labels.get(part.label or ""):
                return part.model_copy(update={"label": counted})
            case _:
                return part

    return _with_each_part(value, by_its_label)


def _the_summary(postmortem: Postmortem) -> Line | None:
    """The summary as prose, every name it quotes in brackets said as code - a
    candidate's result it carries is the walk's words, quoted as the walk
    quotes them - and a revision said short and bare, as the timeline says it.
    `None` where none was written."""
    if not postmortem.executive_summary:
        return None

    shorts = the_short_forms(postmortem.changes_read)
    said = as_shown(said_short(postmortem.executive_summary, shorts),
                    bare=frozenset(shorts.values()))

    return Line(runs=(Run(text=said, role=Role.PROSE),))


def _the_rows(hypotheses: HypothesesSection,
              actions_taken: ActionsTakenSection,
              action_items: ActionItemsSection,
              timeline: TimelineSection,
              leads: Sequence[LeadItem],
              supporting: SupportingSection,
              detection: DetectionSection,
              lines_cited_at: Mapping[str, str]) -> dict[str, Line]:
    """Each label a row of the document goes by, and the line it says itself
    in - so an item the causal chain cites is said the way its own row says
    it, not in the words the model was briefed in. A line of the timeline is
    said at `lines_cited_at`'s time for it rather than its row's, which leaves
    the day to the rows above it.

    A candidate goes by every label it stands for. A step taken has its
    outcome after a colon, the outcome having dashes of its own."""
    rows: dict[str, Line] = {}
    for candidate in hypotheses.rows:
        said = Line(runs=(*candidate.summary.runs, Run(text=" - "), *candidate.result.runs))
        rows |= {label: said for label in (candidate.label, *candidate.also)}

    rows |= {step.label: Line(runs=(Run(text=step.at), Run(text=" "), *step.action.runs,
                                    Run(text=": "), Run(text=step.outcome)))
             for step in actions_taken.steps if step.label}
    rows |= {item.number: item.text for item in action_items.rows}
    rows |= {line.label: Line(runs=(Run(text=lines_cited_at.get(line.label, line.at)),
                                    Run(text=" "),
                                    *((Run(text=line.who), Run(text=": ")) if line.who else ()),
                                    *line.text.runs))
             for line in timeline.rows if line.label}
    rows |= {lead.label: lead.said for lead in leads}
    rows |= {row.label: _as_a_citation_says_it(row, listed)
             for listed in supporting.evidence for row in listed.rows}
    if detection.said is not None:
        rows[detection.said.label] = detection.said.said
    return rows


def _as_a_citation_says_it(row: EvidenceRow, listed: EvidenceList) -> Line:
    """A row of evidence as the chain cites it: in its own words, but a diff
    and a file as it ran by their first line and what Code-Fix read by its
    list's heading - each can run to pages, and the label leads to it."""
    match listed.kind:
        case EvidenceKind.DEPLOYMENT_CHANGES | EvidenceKind.AS_IT_RAN:
            return _its_first_line(row.said)
        case EvidenceKind.CODE_READ:
            return Line(runs=(Run(text=listed.heading),))
        case (EvidenceKind.CHANGES | EvidenceKind.LOG_MESSAGES | EvidenceKind.USES_OUTSIDE
              | EvidenceKind.CAUSE_MEASURED):
            return row.said


def _the_lines_cited_at(postmortem: Postmortem, day: date | None) -> dict[str, str]:
    """Each labelled line of the timeline's time as a citation says it, away
    from the rows above it: alone on `day`, the day the head names, and with
    its day on any other. Empty where the document names no day, and each is
    said as its row says it."""
    if day is None:
        return {}

    return {entry.label: on_the_clock_of(entry.at, day)
            for entry in postmortem.timeline if entry.label}


def _its_first_line(line: Line) -> Line:
    """A line's runs up to its first line break."""
    runs: list[Run] = []
    for run in line.runs:
        before, broken, _ = run.text.partition("\n")
        if before:
            runs.append(run.model_copy(update={"text": before}))
        if broken:
            break

    return Line(runs=tuple(runs))

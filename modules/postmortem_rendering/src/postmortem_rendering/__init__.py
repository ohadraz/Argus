"""The postmortem as a reader reads it: each section said in words, once.

It lives on its own because more than one thing shows a postmortem. The
dashboard's page and the file a manager is sent must say the same things in
the same words, and the page is served by a process that may not install an
agent, while the Communicator that will send the file may not import another.
So the wording is worked out here, from the stored row and the incident's
values, and each destination decides only what to wrap around it.

Nothing in here reaches a database. It takes values and returns values. The PDF
those words are printed into is `postmortem_rendering.pdf`, which is an extra:
offered here, it would be loaded by everybody who reads the words.
"""

from postmortem_rendering.action_items import ActionItemsSection, ItemRow, the_action_items
from postmortem_rendering.actions_taken import (
    ActionsTakenSection,
    StepRow,
    the_actions_taken,
    the_person_who_resolved,
)
from postmortem_rendering.cause import CauseSection, ChainLink, Factor, RuledOutLine, the_cause
from postmortem_rendering.cost import the_response_effort
from postmortem_rendering.detection import DetectionSection, the_detection
from postmortem_rendering.formatting import (
    as_revision,
    as_span,
    in_utc,
    on_the_clock,
)
from postmortem_rendering.head import Head, a_head, a_title
from postmortem_rendering.hypotheses import HypothesesSection, HypothesisRow, the_hypotheses
from postmortem_rendering.impact import Card, ImpactSection, the_impact
from postmortem_rendering.leads import LeadItem, the_leads
from postmortem_rendering.lessons import LessonList, the_lessons
from postmortem_rendering.lines import Line, Role, Run
from postmortem_rendering.markdown import runs_of_markdown, the_item_in
from postmortem_rendering.rendering import RenderedPostmortem, render
from postmortem_rendering.resolution import ReportedResolution, the_reported_resolution
from postmortem_rendering.resolution_list import the_resolution_list
from postmortem_rendering.review import ReviewRow, ReviewSection, the_review
from postmortem_rendering.section_keys import SectionKey, SynopsisPartKey
from postmortem_rendering.supporting import (
    EvidenceKind,
    SupportingSection,
    a_reference,
    the_supporting_information,
    what_a_change_did,
)
from postmortem_rendering.synopsis import SynopsisLines, the_synopsis
from postmortem_rendering.synopsis_figures import the_synopsis_figures, the_synopsis_figures_said
from postmortem_rendering.text import as_text
from postmortem_rendering.timeline import TimelineRow, TimelineSection, the_timeline
from postmortem_rendering.trigger import TriggerSection, the_trigger

__all__ = [
    "ActionItemsSection",
    "ActionsTakenSection",
    "Card",
    "CauseSection",
    "ChainLink",
    "DetectionSection",
    "EvidenceKind",
    "Factor",
    "Head",
    "HypothesesSection",
    "HypothesisRow",
    "ImpactSection",
    "ItemRow",
    "LeadItem",
    "LessonList",
    "Line",
    "RenderedPostmortem",
    "ReportedResolution",
    "ReviewRow",
    "ReviewSection",
    "Role",
    "RuledOutLine",
    "Run",
    "SectionKey",
    "StepRow",
    "SupportingSection",
    "SynopsisLines",
    "SynopsisPartKey",
    "TimelineRow",
    "TimelineSection",
    "TriggerSection",
    "a_head",
    "a_reference",
    "a_title",
    "as_revision",
    "as_span",
    "as_text",
    "in_utc",
    "on_the_clock",
    "render",
    "runs_of_markdown",
    "the_action_items",
    "the_actions_taken",
    "the_cause",
    "the_response_effort",
    "the_detection",
    "the_hypotheses",
    "the_impact",
    "the_item_in",
    "the_leads",
    "the_lessons",
    "the_person_who_resolved",
    "the_reported_resolution",
    "the_resolution_list",
    "the_review",
    "the_supporting_information",
    "the_synopsis",
    "the_synopsis_figures",
    "the_synopsis_figures_said",
    "the_timeline",
    "the_trigger",
    "what_a_change_did"
]

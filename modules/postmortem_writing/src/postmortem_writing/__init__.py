"""The Postmortem Writer (spec §7.6): the last thing said about an incident.

One incident is written up in `writing_up`: read whole through the writer's port
on its record (`history`), made into evidence in `gathering`, and handed to
`writing`. What the incident cost, who it took, what happened and why - assembled
in `writing`, out of figures measured in `estimate`, sections written from the
record in `sections`, disclosures listed in `assumptions`, and the review in
`reviewing`. The model is asked once, in `conversation`, and for nothing but
words - under the standing brief in `briefing`, which travels in the policy its
client is built with.

The executive synopsis is written from the stored document elsewhere
(`executive_synopsis`), with the figure engine and the judge exported here for
it.
"""

from __future__ import annotations

from postmortem_writing.assumptions import (
    ENGAGEMENT_UNAVAILABLE_ASSUMPTION,
    EXCLUDED_CURRENCY_ASSUMPTION_LABEL,
    NORMAL_VARIATION_ASSUMPTION_LABEL,
    NOT_PAGED_ASSUMPTION,
    NOTHING_READ_ASSUMPTION,
    ONSET_UNKNOWN_ASSUMPTION,
    REVENUE_UNAVAILABLE_ASSUMPTION,
    SHARED_PAGE_ASSUMPTION_LABEL,
)
from postmortem_writing.briefing import STANDING_BRIEF, postmortem_policy
from postmortem_writing.conversation import WRITE_UP_TOOLS
from postmortem_writing.evidence import (
    ActionRecord,
    CandidateRecord,
    DeploymentChangesRecord,
    IncidentEvidence,
    RefusalRecord,
    ResolutionRecord,
)
from postmortem_writing.figure_rules import figure_faults
from postmortem_writing.figures import Figure
from postmortem_writing.figures_written import names_in, written_in
from postmortem_writing.gathering import what_became_of
from postmortem_writing.grounding import (
    Flagging,
    Grounding,
    GroundingFor,
    faults_of,
    judge_policy,
)
from postmortem_writing.history import IncidentHistory
from postmortem_writing.pull_requests import the_pull_request_named
from postmortem_writing.reviewing import (
    ANALYSIS_COMPLETE,
    IMPACT_ASSESSED,
    ITEMS_OWNED_AND_DATED,
    KEY_DATA_COLLECTED,
    REVIEWED_AND_SHARED,
)
from postmortem_writing.settings import PostmortemSettings
from postmortem_writing.sources import (
    EngagedResponder,
    Engagement,
    EngagementAnswer,
    NotPaged,
    Sources,
)
from postmortem_writing.summary import said_off_the_page
from postmortem_writing.writing import write_postmortem
from postmortem_writing.writing_up import write_postmortem_for

__all__ = [
    "ANALYSIS_COMPLETE",
    "IMPACT_ASSESSED",
    "ITEMS_OWNED_AND_DATED",
    "KEY_DATA_COLLECTED",
    "REVIEWED_AND_SHARED",
    "ENGAGEMENT_UNAVAILABLE_ASSUMPTION",
    "EXCLUDED_CURRENCY_ASSUMPTION_LABEL",
    "NORMAL_VARIATION_ASSUMPTION_LABEL",
    "NOT_PAGED_ASSUMPTION",
    "NOTHING_READ_ASSUMPTION",
    "ONSET_UNKNOWN_ASSUMPTION",
    "REVENUE_UNAVAILABLE_ASSUMPTION",
    "SHARED_PAGE_ASSUMPTION_LABEL",
    "STANDING_BRIEF",
    "WRITE_UP_TOOLS",
    "ActionRecord",
    "CandidateRecord",
    "DeploymentChangesRecord",
    "EngagedResponder",
    "Engagement",
    "EngagementAnswer",
    "Figure",
    "Flagging",
    "Grounding",
    "GroundingFor",
    "IncidentEvidence",
    "IncidentHistory",
    "NotPaged",
    "PostmortemSettings",
    "RefusalRecord",
    "ResolutionRecord",
    "Sources",
    "faults_of",
    "figure_faults",
    "judge_policy",
    "names_in",
    "postmortem_policy",
    "said_off_the_page",
    "the_pull_request_named",
    "what_became_of",
    "write_postmortem",
    "write_postmortem_for",
    "written_in"
]

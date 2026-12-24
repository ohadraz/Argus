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

`PostmortemWriter` is built once, by the worker's root, from everything it needs:
the record and the sources it reads, the wait for people to have been told, how
its model and its judge are reached, where its receipts go and what it asks of the
run it writes in. None of them is defaulted, so one the root leaves out is a type
error at the root's own line. What it is asked with is the incident.

Offered here are the write-up itself (`PostmortemWriter`, and `write_postmortem`
over evidence in hand), the port and the sources it reads through, its settings
and policies, and the words a finished document says its assumptions and its
review in. Beside them, for whoever measures or records them, the calls it makes
of a model: the names a submitted answer is read by, the grounding judge's
(`flags_on`, under `JUDGE_BRIEF`) and the one that orders the causal chain
(`put_in_order`, asking `ordering_asked`).
"""

from __future__ import annotations

from postmortem_writing.answer import (
    LESSONS_FIELD,
    SUBMIT_TOOL_NAME,
    WENT_WELL_FIELD,
    SubmittedStep,
)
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
    DID_NOT_ANSWER,
    JUDGE_BRIEF,
    Flagging,
    Grounding,
    GroundingFor,
    faults_of,
    flags_on,
    judge_policy,
)
from postmortem_writing.history import IncidentHistory
from postmortem_writing.ordering import ORDER_CHAIN, ordering_asked, put_in_order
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
from postmortem_writing.writing_up import PostmortemWriter

__all__ = [
    "ANALYSIS_COMPLETE",
    "DID_NOT_ANSWER",
    "IMPACT_ASSESSED",
    "ITEMS_OWNED_AND_DATED",
    "JUDGE_BRIEF",
    "KEY_DATA_COLLECTED",
    "LESSONS_FIELD",
    "ORDER_CHAIN",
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
    "SUBMIT_TOOL_NAME",
    "WENT_WELL_FIELD",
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
    "PostmortemWriter",
    "RefusalRecord",
    "ResolutionRecord",
    "Sources",
    "SubmittedStep",
    "faults_of",
    "figure_faults",
    "flags_on",
    "judge_policy",
    "names_in",
    "ordering_asked",
    "postmortem_policy",
    "put_in_order",
    "said_off_the_page",
    "the_pull_request_named",
    "what_became_of",
    "write_postmortem",
    "written_in"
]

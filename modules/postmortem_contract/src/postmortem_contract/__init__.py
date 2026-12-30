"""What a postmortem says once it is written, and the synopsis written from it.

The writer that produces a `PostmortemDocument`, the record that keeps one, the
walk that carries it and the renderers that show it all have to agree about its
shape, and a shape kept inside the writer is one the others install an agent to
read. So it lives here, knowing only the kernel, the events and the contracts its
parts carry values of: the document, its sections, and the executive synopsis,
whose minutes by title are the document's. And what each is written from, for the
same reason: the incident read whole (`IncidentSnapshot`), which the record builds
and the writer reads, and the incident written up (`WrittenUpIncident`), which the
synopsis reads. And the labels the executive summary leads to a row by, with the
summary said where there are no rows (`said_off_the_page`), and the line both
documents say of a response other incidents shared (`the_shared_page_said`). A caller
names this package and nothing under it.
"""

from postmortem_contract.document import (
    Postmortem,
    PostmortemDocument,
    PostmortemLead,
    TitleMinutes,
)
from postmortem_contract.labels import (
    ACTION_ITEM_PREFIX,
    CANDIDATE_PREFIX,
    said_off_the_page,
)
from postmortem_contract.sections import (
    NOT_JUDGED,
    ActionItem,
    ActionItemStatus,
    ActionItemType,
    CandidateConsidered,
    ChainStep,
    CitedChange,
    CitedEvidence,
    ContributingFactor,
    Detection,
    DetectionLesson,
    DetectionMeasuredFrom,
    DetectionPart,
    ErrorRateLevels,
    FirstTold,
    ForCandidate,
    HypothesisConsidered,
    Impact,
    ImpactExtent,
    LatencyHarm,
    Lessons,
    LogsInTheGap,
    NoTrigger,
    NoVerdict,
    ResolutionStep,
    ReviewCriterion,
    RuledOut,
    RuleSeriesBeforeTheAlert,
    RuleSeriesHarm,
    TimelineEntry,
    TimelineMarker,
    Trigger,
    WhatBecame,
    WhatBecameBroken,
    WhyNoTrigger,
    accounted_for,
    within_what_was_accounted_for,
)
from postmortem_contract.shared_page import the_shared_page_said
from postmortem_contract.snapshot import IncidentSnapshot
from postmortem_contract.synopsis import (
    ExecutiveSynopsis,
    ExecutiveSynopsisDocument,
    PricedResponse,
    SynopsisFigure,
    TitleCost,
)
from postmortem_contract.written_up import WrittenUpIncident

__all__ = [
    "ACTION_ITEM_PREFIX",
    "CANDIDATE_PREFIX",
    "NOT_JUDGED",
    "ActionItem",
    "ActionItemStatus",
    "ActionItemType",
    "CandidateConsidered",
    "ChainStep",
    "CitedChange",
    "CitedEvidence",
    "ContributingFactor",
    "Detection",
    "DetectionLesson",
    "DetectionMeasuredFrom",
    "DetectionPart",
    "ErrorRateLevels",
    "ExecutiveSynopsis",
    "ExecutiveSynopsisDocument",
    "FirstTold",
    "ForCandidate",
    "HypothesisConsidered",
    "Impact",
    "ImpactExtent",
    "IncidentSnapshot",
    "LatencyHarm",
    "Lessons",
    "LogsInTheGap",
    "NoTrigger",
    "NoVerdict",
    "Postmortem",
    "PostmortemDocument",
    "PostmortemLead",
    "PricedResponse",
    "ResolutionStep",
    "ReviewCriterion",
    "RuleSeriesBeforeTheAlert",
    "RuleSeriesHarm",
    "RuledOut",
    "SynopsisFigure",
    "TimelineEntry",
    "TimelineMarker",
    "TitleCost",
    "TitleMinutes",
    "Trigger",
    "WhatBecame",
    "WhatBecameBroken",
    "WhyNoTrigger",
    "WrittenUpIncident",
    "accounted_for",
    "said_off_the_page",
    "the_shared_page_said",
    "within_what_was_accounted_for",
]

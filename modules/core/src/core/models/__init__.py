"""The types two modules both name.

A contract lives here rather than inside one of the parties to it: the producer
of a value and every module reading it have to agree about its shape, and a
shape kept inside the producer is one the others install an agent to read.

Nothing here reaches a database, a model or a network. These are values - what
Argus says about an incident, said once, so that every module saying it is
saying the same thing.
"""

from core.models.actor import Actor
from core.models.alert import AlarmClaim, Alert
from core.models.alert_rule import AlertRuleStanding
from core.models.change_event import (
    ChangeEvent,
    ChangeIdentity,
    ChangeKind,
    RevisionSource,
    as_a_change,
    the_identity_of_change,
)
from core.models.circumstances import Circumstances
from core.models.code_search import CodeSearch
from core.models.deployment_changes import (
    HUNK_HEADER,
    PATCH_LINE_INDENT,
    WHAT_ENDS_A_FILE,
    DeploymentChanges,
    DeploymentComparison,
    FileRead,
    NoDiff,
    Side,
    a_changed_file_line,
    the_changed_file_it_names,
)
from core.models.disproof import Disproof
from core.models.evidence import Evidence
from core.models.failure_mode import FailureMode
from core.models.findings import Findings
from core.models.fix import (
    ClaimedFix,
    ClaimFix,
    CodeOutsideThePatch,
    CodeUse,
    FileAsItRan,
    FixClaimed,
    FixOutcome,
    ProposedFix,
    claimed_as_asked,
    nothing_claimed,
)
from core.models.flag_change import FlagChange, FlagHistory, flag_state_name
from core.models.hypothesis import Hypothesis
from core.models.incident import Incident, IncidentStanding
from core.models.incident_status import IncidentStatus
from core.models.lifespan import Lifespan, ReadPagesLife
from core.models.meaning import Meaning
from core.models.metrics import (
    RULE_READING_FIELD,
    MetricBucket,
    Quantile,
    RuleLine,
    RuleReading,
    RuleSeries,
    SeriesQuery,
    WorseWhen,
)
from core.models.model_policy import (
    DEFAULT_EFFORT,
    DEFAULT_MAX_OUTPUT_TOKENS,
    ModelPolicy,
    Reasoning,
)
from core.models.onset import EstablishedOnset, HowTheMinuteIsKnown
from core.models.placement import PodPlacement, RecordedPlacement
from core.models.pull_request import NOTHING_RECORDED_AFTER_IT_WAS_OPENED, OpenedPullRequest
from core.models.rates import PublishedRates, RatesUnavailable
from core.models.reading import (
    ChannelReading,
    Reading,
    RetrievalChannel,
)
from core.models.reference import (
    ALERT_FIRING,
    CHAT_BRIEFING,
    CHAT_MESSAGE,
    CHAT_RESOLUTION_OFFER,
    CHAT_THREAD,
    CHAT_WITHDRAWAL_OFFER,
    NOTIFICATION_KEY,
    ON_CALL_INCIDENT,
    RecordedReference,
    Reference,
    a_chat_briefing,
    a_chat_message,
    a_chat_resolution_offer,
    a_chat_thread,
    a_chat_withdrawal_offer,
    the_place_of,
)
from core.models.report import Report, ReportChannel
from core.models.rollout import RolloutAccount, RolloutProgress
from core.models.run_state import RunState
from core.models.service_dependency import Ownership, ServiceDependency
from core.models.thread_message import (
    FailedSoFar,
    Leads,
    Offer,
    OfferedEnding,
    Standing,
    ThreadMessage,
    Weighing,
    labelled,
    no_leads,
    not_yet_shown,
)
from core.models.unit import Unit

__all__ = [
    "Actor",
    "AlarmClaim",
    "Alert",
    "FailureMode",
    "FailedSoFar",
    "ChangeEvent",
    "ChangeIdentity",
    "ChangeKind",
    "ChannelReading",
    "RevisionSource",
    "as_a_change",
    "the_identity_of_change",
    "Circumstances",
    "DeploymentChanges",
    "DeploymentComparison",
    "FileRead",
    "HUNK_HEADER",
    "NoDiff",
    "PATCH_LINE_INDENT",
    "Side",
    "WHAT_ENDS_A_FILE",
    "a_changed_file_line",
    "the_changed_file_it_names",
    "CodeOutsideThePatch",
    "CodeSearch",
    "CodeUse",
    "Disproof",
    "EstablishedOnset",
    "Evidence",
    "FileAsItRan",
    "Findings",
    "FixOutcome",
    "FlagChange",
    "FlagHistory",
    "flag_state_name",
    "Hypothesis",
    "HowTheMinuteIsKnown",
    "Incident",
    "IncidentStanding",
    "IncidentStatus",
    "Leads",
    "Lifespan",
    "ReadPagesLife",
    "Meaning",
    "MetricBucket",
    "DEFAULT_EFFORT",
    "DEFAULT_MAX_OUTPUT_TOKENS",
    "ModelPolicy",
    "Reasoning",
    "Offer",
    "OfferedEnding",
    "OpenedPullRequest",
    "NOTHING_RECORDED_AFTER_IT_WAS_OPENED",
    "Ownership",
    "ProposedFix",
    "PublishedRates",
    "Quantile",
    "RatesUnavailable",
    "Reading",
    "ALERT_FIRING",
    "NOTIFICATION_KEY",
    "ON_CALL_INCIDENT",
    "CHAT_BRIEFING",
    "CHAT_MESSAGE",
    "CHAT_RESOLUTION_OFFER",
    "CHAT_THREAD",
    "CHAT_WITHDRAWAL_OFFER",
    "RecordedReference",
    "Reference",
    "a_chat_briefing",
    "a_chat_message",
    "a_chat_resolution_offer",
    "a_chat_thread",
    "a_chat_withdrawal_offer",
    "labelled",
    "no_leads",
    "not_yet_shown",
    "the_place_of",
    "Report",
    "ReportChannel",
    "RetrievalChannel",
    "RuleLine",
    "RuleReading",
    "RuleSeries",
    "RULE_READING_FIELD",
    "SeriesQuery",
    "PodPlacement",
    "RecordedPlacement",
    "RolloutAccount",
    "RolloutProgress",
    "RunState",
    "AlertRuleStanding",
    "ServiceDependency",
    "Standing",
    "ClaimedFix",
    "ClaimFix",
    "FixClaimed",
    "claimed_as_asked",
    "nothing_claimed",
    "ThreadMessage",
    "Unit",
    "Weighing",
    "WorseWhen"
]

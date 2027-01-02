"""What the read tier hands its callers.

The ports the evidence is read through, the server that serves it, the client
that asks for it, the agents that weigh it, the walk that carries it and every
reader that tells of it have to agree about its shape, and a shape kept inside
one of them is one the others install it to read. So it lives here, knowing
only the kernel: a thing the service logged, with its time, and what one read of
them came to, a minute of its metrics, and what one read of those
came to, the rule that paged and the series it
watches with what that measures, a level's unit, a change - a deploy or a flag's
toggle - and what a deployment changed, where the pods ran, how a rollout stands and
what scales the service,
what the service depends on, the window one read is over (`Window`), and how wide
one may be (`EvidenceWindows`), which the read tier serves and the Investigator
asks for, and the number the tier and its client compare as a session opens
(`READ_TIER_CONTRACT`).
A caller names this package and nothing under it.

A walk's saved state holds these models, and is brought up by no step: a field
or a value added to one it holds raises the orchestrator's `WALK_STATE_SHAPE`.
"""

from evidence_contract.alert_rule import (
    AlertRuleStanding,
    ServiceUnderRule,
)
from evidence_contract.change_event import (
    A_WHOLE_COMMIT,
    FLAG_KINDS,
    ChangeEvent,
    ChangeIdentity,
    ChangeKind,
    RevisionPages,
    RevisionSource,
    as_a_change,
    the_identity_of_change,
)
from evidence_contract.deployment_changes import (
    HUNK_HEADER,
    ONE_REVISION_TWICE,
    PATCH_LINE_INDENT,
    WHAT_ENDS_A_FILE,
    DeploymentChanges,
    DeploymentComparison,
    FileRead,
    FileStatus,
    NoDiff,
    Side,
    the_changed_file_it_names,
)
from evidence_contract.flag_change import (
    AudienceChange,
    FlagChange,
    FlagHistory,
    RecordedFlagChange,
    flag_state_name,
    the_switches_among,
)
from evidence_contract.log_entry import (
    LogEntry,
)
from evidence_contract.logs_read import (
    DatedEntry,
    LogsRead,
)
from evidence_contract.measure import Measure
from evidence_contract.metrics import (
    LATENCIES,
    MAY_GO_UNREPORTED,
    RULE_READING_FIELD,
    THE_MEMORY,
    THE_MEMORY_WENT_UNREAD,
    MetricBucket,
    Quantile,
    RuleLine,
    RuleReading,
    RuleSeries,
    SeriesQuery,
    WorseWhen,
    memory_was_read_throughout,
    the_figures_unreported_in,
)
from evidence_contract.metrics_read import MetricsRead
from evidence_contract.placement import (
    PodPlacement,
    RecordedPlacement,
)
from evidence_contract.rollout import (
    PlatformSync,
    RolloutAccount,
    RolloutProgress,
    RolloutStanding,
)
from evidence_contract.service_dependency import (
    Ownership,
    ServiceDependency,
    the_entries_named,
)
from evidence_contract.service_scaling import ServiceScaling
from evidence_contract.tier_contract import READ_TIER_CONTRACT
from evidence_contract.unit import (
    Unit,
)
from evidence_contract.window import (
    Window,
)
from evidence_contract.windows import (
    EvidenceWindows,
)

__all__ = [
    "A_WHOLE_COMMIT",
    "FLAG_KINDS",
    "HUNK_HEADER",
    "LATENCIES",
    "MAY_GO_UNREPORTED",
    "ONE_REVISION_TWICE",
    "PATCH_LINE_INDENT",
    "READ_TIER_CONTRACT",
    "RULE_READING_FIELD",
    "THE_MEMORY",
    "THE_MEMORY_WENT_UNREAD",
    "WHAT_ENDS_A_FILE",
    "AlertRuleStanding",
    "AudienceChange",
    "ChangeEvent",
    "ChangeIdentity",
    "ChangeKind",
    "DatedEntry",
    "DeploymentChanges",
    "DeploymentComparison",
    "EvidenceWindows",
    "FileRead",
    "FileStatus",
    "FlagChange",
    "FlagHistory",
    "LogEntry",
    "LogsRead",
    "Measure",
    "MetricBucket",
    "MetricsRead",
    "NoDiff",
    "Ownership",
    "PlatformSync",
    "PodPlacement",
    "Quantile",
    "RecordedFlagChange",
    "RecordedPlacement",
    "RevisionPages",
    "RevisionSource",
    "RolloutAccount",
    "RolloutProgress",
    "RolloutStanding",
    "RuleLine",
    "RuleReading",
    "RuleSeries",
    "SeriesQuery",
    "ServiceDependency",
    "ServiceScaling",
    "ServiceUnderRule",
    "Side",
    "Unit",
    "Window",
    "WorseWhen",
    "as_a_change",
    "flag_state_name",
    "memory_was_read_throughout",
    "the_changed_file_it_names",
    "the_entries_named",
    "the_figures_unreported_in",
    "the_identity_of_change",
    "the_switches_among"
]

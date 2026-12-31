"""What Argus says about its own work as it does it (spec §4 principle 8).

The incident tables record conclusions - which candidate was blamed, what was
done, where the incident ended. These record the work: which window was asked
for, what came back, which minute was called the onset, what was formed from
it. Nothing here is read by anything that decides: an event is an account, and
an account that could change the outcome would be a participant.

Each event is its own type rather than a `kind` with a bag of fields, because a
reader has to be able to hold one and know what it is holding. `kind` is on
each of them all the same - it is what a stored row is read back by. Which part
of Argus did the thing a line accounts for is `Actor`.

The events are kept per context - lifecycle, investigation, mitigation, fix,
write-up, memory, conversation - none knowing another, and assembled into one
union in `stream`. The shape each kind is stored in, and the steps an older row
is brought up through, are `EVENT_SHAPES`, which the log is written and read
with. When an action was taken, as every reader of them says it, is `dating`. A
caller names this package and nothing under it.
"""

from incident_events.actor import Actor
from incident_events.conversation import (
    CommunicationFailed,
    MessageUnderstood,
    Offered,
    OfferExpired,
    PersonWrote,
    QuestionAnswered,
    ResolutionOffered,
    WithdrawalOffered,
)
from incident_events.dating import when_it_was_taken
from incident_events.event import stored_kind_of
from incident_events.fix import FixAttempted
from incident_events.investigation import (
    ASKING_THE_FLAG_PROVIDER,
    AlarmDisproven,
    AnchoredOnTheAlarm,
    ChangesRetrieved,
    ChannelsUnread,
    DeploymentChangesRead,
    HypothesisFormed,
    LeadWeighed,
    LogsRetrieved,
    MetricsRetrieved,
    OnsetDetected,
    ResultWithheld,
    RetrievalRequested,
    RetrievalUnanswered,
    RolloutRead,
    ServiceRegisterRead,
)
from incident_events.lifecycle import (
    THE_CLAIM_WAS_NOT_IN_THE_WINDOW,
    AgentInvoked,
    AlertAcknowledged,
    AlertJoined,
    JoinedAlertOutcome,
    JoinedAlertSettled,
    NobodyHasStarted,
    StatusChanged,
    StepRunAgain,
)
from incident_events.memory import (
    CandidatesReordered,
    IncidentRemembered,
    RecalledIncident,
    RememberingFailed,
    SimilarIncidentsRecalled,
)
from incident_events.mitigation import (
    KINDS_A_STEP_RUN_AGAIN_KEEPS,
    ActionRecommended,
    ActionRefused,
    ActionTaken,
    AwaitingRecovery,
    CandidateSelected,
    ChangeUndone,
    FlagChangesRetrieved,
    MitigationResumed,
    PlacementRecorded,
    PlatformUnavailable,
    RecoveryChecked,
    VerdictReached,
    the_minute_judged,
)
from incident_events.publishing import Narrator, Publisher, publish
from incident_events.shapes import with_its_pages_apart
from incident_events.stream import (
    EVENT_SHAPES,
    IncidentEvent,
    RecordedEvent,
    UnreadableEvent,
    parse_event,
    parse_stored_event,
    the_escalations,
)
from incident_events.write_up import (
    ExecutiveSynopsisWithheld,
    ExecutiveSynopsisWritten,
    PostmortemWritten,
)

__all__ = [
    "ASKING_THE_FLAG_PROVIDER",
    "EVENT_SHAPES",
    "KINDS_A_STEP_RUN_AGAIN_KEEPS",
    "THE_CLAIM_WAS_NOT_IN_THE_WINDOW",
    "ActionRecommended",
    "ActionRefused",
    "ActionTaken",
    "Actor",
    "AgentInvoked",
    "AlarmDisproven",
    "AlertAcknowledged",
    "AlertJoined",
    "AnchoredOnTheAlarm",
    "AwaitingRecovery",
    "CandidateSelected",
    "CandidatesReordered",
    "ChangeUndone",
    "ChangesRetrieved",
    "ChannelsUnread",
    "CommunicationFailed",
    "DeploymentChangesRead",
    "ExecutiveSynopsisWithheld",
    "ExecutiveSynopsisWritten",
    "FixAttempted",
    "FlagChangesRetrieved",
    "HypothesisFormed",
    "IncidentEvent",
    "IncidentRemembered",
    "JoinedAlertOutcome",
    "JoinedAlertSettled",
    "LeadWeighed",
    "LogsRetrieved",
    "MessageUnderstood",
    "MetricsRetrieved",
    "MitigationResumed",
    "NobodyHasStarted",
    "Narrator",
    "OfferExpired",
    "Offered",
    "OnsetDetected",
    "PersonWrote",
    "PlacementRecorded",
    "PlatformUnavailable",
    "PostmortemWritten",
    "Publisher",
    "QuestionAnswered",
    "RecordedEvent",
    "RecoveryChecked",
    "RecalledIncident",
    "RememberingFailed",
    "ResolutionOffered",
    "ResultWithheld",
    "RetrievalRequested",
    "RetrievalUnanswered",
    "RolloutRead",
    "ServiceRegisterRead",
    "SimilarIncidentsRecalled",
    "StatusChanged",
    "StepRunAgain",
    "UnreadableEvent",
    "VerdictReached",
    "WithdrawalOffered",
    "parse_event",
    "parse_stored_event",
    "publish",
    "stored_kind_of",
    "the_minute_judged",
    "the_escalations",
    "when_it_was_taken",
    "with_its_pages_apart"
]

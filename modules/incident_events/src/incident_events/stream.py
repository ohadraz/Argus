"""The events as one stream: their union, assembled here and nowhere else, the
shape each kind is stored in, and how a stored row is read back as the event it
was published as.

Internal to `incident_events`, which re-exports what a caller outside the
package names. The contexts' modules know nothing of one another; this is the
one module that knows them all.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Annotated, Final, get_args

from core.models import IncidentStatus
from core.stored import NewerShape, Shapes, Stored, Unreadable, known, up_to_date
from pydantic import BaseModel, Field, TypeAdapter

from incident_events.conversation import (
    CommunicationFailed,
    MessageUnderstood,
    OfferExpired,
    PersonWrote,
    QuestionAnswered,
    ResolutionOffered,
    WithdrawalOffered,
)
from incident_events.event import stored_kind_of
from incident_events.fix import FixAttempted
from incident_events.investigation import (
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
    AgentInvoked,
    AlertAcknowledged,
    AlertJoined,
    JoinedAlertSettled,
    NobodyHasStarted,
    StatusChanged,
    StepRunAgain,
)
from incident_events.memory import (
    CandidatesReordered,
    IncidentRemembered,
    RememberingFailed,
    SimilarIncidentsRecalled,
)
from incident_events.mitigation import (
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
)
from incident_events.shapes import STEPS_TAKEN
from incident_events.write_up import (
    ExecutiveSynopsisWithheld,
    ExecutiveSynopsisWritten,
    PostmortemWritten,
)

type IncidentEvent = Annotated[
    (
        AlertAcknowledged
        | AgentInvoked
        | AwaitingRecovery
        | RecoveryChecked
        | StatusChanged
        | RetrievalRequested
        | MetricsRetrieved
        | LogsRetrieved
        | ChangesRetrieved
        | DeploymentChangesRead
        | RolloutRead
        | ServiceRegisterRead
        | ChannelsUnread
        | FlagChangesRetrieved
        | PlacementRecorded
        | OnsetDetected
        | AnchoredOnTheAlarm
        | HypothesisFormed
        | CandidateSelected
        | ActionRefused
        | ActionRecommended
        | AlarmDisproven
        | PlatformUnavailable
        | RetrievalUnanswered
        | ResultWithheld
        | ActionTaken
        | VerdictReached
        | MitigationResumed
        | ChangeUndone
        | FixAttempted
        | PostmortemWritten
        | ExecutiveSynopsisWritten
        | ExecutiveSynopsisWithheld
        | SimilarIncidentsRecalled
        | CandidatesReordered
        | IncidentRemembered
        | RememberingFailed
        | StepRunAgain
        | NobodyHasStarted
        | AlertJoined
        | JoinedAlertSettled
        | CommunicationFailed
        | PersonWrote
        | MessageUnderstood
        | ResolutionOffered
        | WithdrawalOffered
        | OfferExpired
        | LeadWeighed
        | QuestionAnswered
    ),
    Field(discriminator="kind")
]


_events = TypeAdapter[IncidentEvent](IncidentEvent)


# Every kind of event this release publishes and the steps it has taken, which
# the log is written and read with. The kinds are read off the union itself, so
# the two cannot disagree and a kind added to it is named here with no steps.
EVENT_SHAPES: Final = Shapes(upcasters={
    stored_kind_of(member): STEPS_TAKEN.get(member, ())
    for member in get_args(get_args(IncidentEvent.__value__)[0])
})


def parse_event(row: Stored) -> IncidentEvent:
    """Reads a stored event back as the type it was published as.

    Discriminated on `kind`, so a reader holds a `LogsRetrieved` rather than a
    dictionary it has to match on strings to interpret. A row that is no
    mapping is refused as one that does not validate.
    """
    return _events.validate_python(row)


def parse_stored_event(kind: str,
                       shape: int,
                       row: Stored,
                       shapes: Shapes = EVENT_SHAPES) -> IncidentEvent:
    """Reads an event as the log stored it - its `kind` and the `shape` it was
    written in beside it - brought up to the shape its kind is at now.

    A kind this release does not publish was written by a newer one, and is
    `NewerShape` rather than a row nobody can read: a release adding a kind of
    event is the commonest way one writes what an older reader cannot read,
    and the release that knows the kind reads it. Told from the `kind` beside
    the row, before anything is parsed.
    """
    if kind not in EVENT_SHAPES.upcasters:
        raise NewerShape(f"event kind [{kind}], which this reader does not know")

    return parse_event(up_to_date(kind, shape, row, shapes))


def the_escalations(recorded: Sequence[IncidentEvent]) -> list[StatusChanged]:
    """Argus's own moves of an incident to escalated, in the order recorded.

    Said once, because the page's head and the postmortem both ask whether
    Argus handed an incident over, and two copies of the rule are two answers.
    A person's report never escalates - it withdraws or resolves - so a
    reported move there is not Argus handing over, and is left out.
    """
    return [event for event in recorded
            if isinstance(event, StatusChanged)
            and event.to_status is IncidentStatus.ESCALATED
            and known(event.reported) is None]


class RecordedEvent(BaseModel):
    """One event as the log holds it: what was published, and where it sits.

    The place travels with the event because a reader following the log has to
    keep it. Where `get_by_incident` answers a question about an incident -
    whose answer is complete the moment it is given - a relay's question is
    "what has happened since", and the only thing that can be asked again is
    the place it got to.

    Here rather than with the table it is read from, because the relay that
    follows the log names it as well, and a type kept inside the repository is
    one a reader has to install the repository to name. It sits beside the
    union it holds.
    """

    seq: int
    event: IncidentEvent


@dataclass(frozen=True)
class UnreadableEvent:
    """An event the log holds that a reader could not read, and where it sits.

    The place travels with it for the reason it travels with a
    `RecordedEvent`: a reader following the log decides whether to move past
    it - past a row nobody can read, but not past one a newer release wrote,
    which the release that knows it will read. And the incident it belongs to,
    which is what a reader says it about.
    """

    seq: int
    incident_id: str
    unreadable: Unreadable

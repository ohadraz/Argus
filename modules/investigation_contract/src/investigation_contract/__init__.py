"""What an investigation concludes, and what it concluded it from.

The Investigator forms these, the walk carries them from round to round, the
Mitigator and Code-Fix act on them, the record and the memory keep them, and
every reader of an incident tells them - and a shape kept inside the agent is
one all of those install an agent to read. So it lives here: the failure modes
a cause is one of, a hypothesis and the evidence for it, what each channel was
read for and what came of it, the minute the incident is dated from and how it
is known, what is known of the minutes since, the window that disproves an alarm,
and everything one round found.
It knows the kernel, and the two contracts a round's findings carry values of:
the evidence's (`evidence_contract`) and the conversation's
(`conversation_contract`), for the leads a person wrote. A caller names this
package and nothing under it.

A walk's saved state holds these models, and is brought up by no step: a field
or a value added to one it holds raises the orchestrator's `WALK_STATE_SHAPE`.
"""

from investigation_contract.disproof import (
    Disproof,
)
from investigation_contract.evidence import (
    Evidence,
)
from investigation_contract.failure_mode import (
    FailureMode,
)
from investigation_contract.findings import (
    Findings,
)
from investigation_contract.hypothesis import (
    Hypothesis,
)
from investigation_contract.minutes import (
    MinutesSinceTheOnset,
)
from investigation_contract.onset import (
    EstablishedOnset,
    HowTheMinuteIsKnown,
)
from investigation_contract.reading import (
    ChannelReading,
    Reading,
    RetrievalChannel,
)

__all__ = [
    "ChannelReading",
    "Disproof",
    "EstablishedOnset",
    "Evidence",
    "FailureMode",
    "Findings",
    "HowTheMinuteIsKnown",
    "Hypothesis",
    "MinutesSinceTheOnset",
    "Reading",
    "RetrievalChannel"
]

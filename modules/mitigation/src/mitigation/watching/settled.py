"""What watching the service concludes, and what a wait says of itself whichever way it is
judged.
"""

from __future__ import annotations

from typing import Final, Literal, NamedTuple

from mitigation.actions import Verdict

# What a wait that measured nothing was missing, in its log line: a minute of the
# service, an evaluation of the rule that paged, or whether the change had arrived. The
# verdict's own sentence says it to a person; this says where to look.
MISSING: Final = "missing"
THE_METRICS: Final = "metrics"
THE_RULE: Final = "rule"
THE_ARRIVAL: Final = "arrival"


class Settled(NamedTuple):
    """What watching the service concluded, and why it concluded it.

    The reason travels with the verdict because one verdict is reached two ways
    that mean different things. `ESCALATED` covers a service that could not be
    read and a change the platform never applied, and an account that described
    both as "could not be read" would tell a person to go looking at a monitoring
    system when what had happened was a held rollout. So the sentence is written
    where the finding is made rather than guessed at by whoever reports it.

    `taken_back` is whether the wait ended on the change having been written over before
    it was in force. It is no longer there, so what Argus stopped for it stands for
    nothing, which is what the caller has to act on.
    """

    verdict: Literal[Verdict.CONFIRMED, Verdict.REFUTED, Verdict.ESCALATED,
                     Verdict.STOPPED]
    because: str
    taken_back: bool = False


# What a wait a person ended - resolved or withdrawn - settles as, wherever in a
# pass it is asked.
ENDED_DURING_THE_WAIT: Final = Settled(
    Verdict.STOPPED,
    "a person ended the incident before the verification wait reached a verdict"
)

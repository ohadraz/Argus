"""Who a reader sees on each line.

Who did it is decided here because it is a fact about which component publishes
which event - a fact about this system rather than about the incident. Putting
an actor field on the events themselves would make every publisher restate its
own name on every line it wrote.
"""

from __future__ import annotations

from typing import Final

# Who a reader sees on each line. The orchestrator narrates as Argus itself,
# because from outside "the orchestrator called in the Investigator" is one
# system talking about its own internals - what happened is that Argus did. Public
# because the postmortem names whoever acted as the timeline names them.
ARGUS: Final = "Argus"
INVESTIGATOR: Final = "Investigator Agent"

MITIGATION: Final = "Mitigator"
# Public because the postmortem dates the fix by the line this one wrote, and
# names it in the fix's own row.
CODEFIX: Final = "Code-Fix Agent"
COMMUNICATOR: Final = "Communicator"
POSTMORTEM: Final = "Postmortem Writer"
INTENT: Final = "Intent Reader"
# Argus's own parts, as a line names whoever said it - the names a clause gives
# "the" to, "the Mitigator restarted io-pricing", where Argus and a person go by
# their names. Public because the postmortem goes on with a line mid-sentence,
# and a name is not a part of Argus by how it happens to end.
THE_PARTS_OF_ARGUS: Final = frozenset({INVESTIGATOR, MITIGATION, CODEFIX, COMMUNICATOR,
                                       POSTMORTEM, INTENT})
# Whoever wrote in the incident's thread, before anybody has looked their name
# up. Not their platform id: an id is a lookup key, and a reader handed one has
# been handed a chore rather than a person. Public because a destination going
# on with a line mid-sentence says it lowered, and must know it from a name.
A_PERSON: Final = "A person"

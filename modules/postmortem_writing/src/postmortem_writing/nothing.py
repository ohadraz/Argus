"""What the model is told a list of things that happened holds when nothing did.

Its own module because two sections of the brief say it, the evidence and the
record's own action items, and neither reads the other.
"""

from __future__ import annotations

from typing import Final

# Said rather than left as a heading over nothing, which tells the model there
# is something it has failed to see - and an empty list is itself what happened.
NOTHING: Final = "none"

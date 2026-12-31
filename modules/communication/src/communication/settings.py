"""How often the relay looks for something new to say, and how long an incident waits
for a worker before it says so.

Declared here because the relay is the one reader, and its process installs this
package. What it says it through, and where, is the chat platform's to name; how
soon a person hears of what happened is Argus's.
"""

from __future__ import annotations

from core import DeclaredSettings
from pydantic import Field


class RelaySettings(DeclaredSettings):
    """The relay's pause between looks for something new, and its patience with a
    worker."""

    # How long the relay waits after finding the log unchanged. Short, because
    # it is the delay between something happening and a person hearing about
    # it - and paid only when there is nothing to say, since a pass that
    # delivered anything looks again at once.
    relay_poll_seconds: float = Field(default=2.0, gt=0.0)

    # How long an incident waits for a worker before the relay says that nobody has
    # started on it. Longer than a worker with nothing in hand takes to pick one up,
    # which is seconds, and short enough for a person to start instead.
    relay_says_nobody_started_after_seconds: float = Field(default=120.0, gt=0.0)

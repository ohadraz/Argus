"""Reading back what the Slack double actually holds, and telling it to ask
Argus to wait.

Through the double's control seam rather than through anything of Argus's: what
these tests claim is that a message arrived, and asking the code under test
whether it sent one would be asking the wrong party.
"""

from __future__ import annotations

from typing import Any

import httpx2

# What Slack answers a call it wants made later, as the double is told to answer
# it.
RATE_LIMITED = "rate_limited"


def messages_posted_to(base_url: str) -> list[dict[str, Any]]:
    """Every message the double accepted, oldest first."""
    answered: dict[str, Any] = httpx2.get(f"{base_url}/double-control/posted").json()
    held: list[dict[str, Any]] = answered["posted"]

    return held


def slack_will_throttle(base_url: str) -> None:
    """Queues a throttle for the next call that writes - a post or an update:
    Slack asking Argus to wait."""
    httpx2.post(f"{base_url}/double-control/seed",
                json={"error": RATE_LIMITED}).raise_for_status()

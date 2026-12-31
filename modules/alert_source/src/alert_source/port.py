"""Whoever sends Argus alerts, as the web application hears them.

Named for the role - a sender of alerts - and answered by one adapter per
sender, each named for its vendor. Senders are open-ended rather than a set
Argus chooses, which is the reason for a port rather than against one: every
one of them is one more adapter behind the same question, and the route that
receives it names which.

What crosses is Argus's own `Alert`, already translated - one for each rule failing on
each service a delivery is about - or the news that the delivery says only that rules stopped
firing; never the sender's payload.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Protocol

from core.models import Alert


@dataclass(frozen=True)
class OnlyResolved:
    """A delivery saying only that rules stopped firing.

    Never the start of an incident, and never read as one ending either:
    whether a rule has stopped firing is read from the rule, not from a
    notification that can be batched or lost.
    """


class AlertSource(Protocol):
    """A sender of alerts, as an application that hears one asks after it."""

    @property
    def verifies(self) -> bool:
        """Whether a delivery is read only once it is proved to be the sender's.

        Asked by an application anybody can reach, before it serves: it hears no
        sender that answers `False`, since there whoever finds the address could
        open an incident.
        """
        ...

    def parse_delivery(self, body: bytes, headers: Mapping[str, str],
                       /) -> tuple[Alert, ...] | OnlyResolved:
        """What one delivery says: an alert for each rule failing on each service,
        in the order the delivery names them and never none, or that only
        resolutions were sent. Two rules failing on one service are two alerts, and
        which incident each goes to is not the sender's to say.

        An alert that cannot be read is said in the log and left out, where another
        can be: a delivery refused is not sent again, so refusing it whole would
        lose the others.

        Each alert names two things among its `references`, both the sender's own:

        - Every firing it is about (`ALERT_FIRING`), spelled alike in every reminder
          of it and otherwise in every other firing. Without one, a reminder about an
          incident Argus has ended opens another, to be investigated and acted on
          again.
        - Where the sender also pages, the key its page carries (`NOTIFICATION_KEY`).
          Without it, a person who resolves the page ends no incident here.

        The bytes that arrived and the headers they came with, so a sender
        that signs its deliveries is verified over what it sent, before any of
        it is read. Raises `AlertUnverified` where the sender is believed only
        once it has signed and this delivery is not signed as it arrived, and
        `AlertUnreadable` for a delivery this sender's shape does not fit, or
        one none of whose alerts can be read.
        """
        ...

"""The chat as a projection of the event log, fed by a relay.

Nothing in the walk calls this, and that is the whole point. A step of an
incident reaches a human because it was published, not because whoever wrote
that step remembered to report it - so an agent added tomorrow is heard from on
the day it publishes its first event, and no investigation has to know that a
chat exists.

The log is already a transactional outbox: every event is written on the
connection its decision is written on, inside a savepoint, so an event exists
if and only if the thing it describes does. This is the publisher over it -
polling, at-least-once, with a durable place of its own.

What that place is kept in, and where the log is read from, are seams. This
module decides what gets said and in what order and knows about no database at
all; `incident_record.following` is where those seams meet postgres.

At-least-once rather than exactly-once, deliberately. A line said twice is a
nuisance a reader forgives; a line nobody ever says is the failure this exists
to prevent, so the place only ever moves past a line that landed.
"""

from __future__ import annotations

import logging
from enum import StrEnum
from typing import Final, Protocol

from chat_platform import Link
from core.events import UnreadableEvent
from core.telemetry import ARGUS_INCIDENT_ID
from incident_record import Backlog, Place
from narration import NarrationLine, a_narration_line

from communication.offers import OfferFacts, the_offers_in
from communication.policy import Register, how_it_is_said

# Which reader this is, in `event_cursor`. Named for the destination rather
# than for the process, so a second relay to a second destination is a second
# row keeping its own pace - not a second deployment fighting over one place.
CHAT_RELAY: Final = "chat"

# How much one look at the log reads. Big enough that catching up after a
# restart takes a few passes rather than hundreds, small enough that a relay an
# hour behind does not read an hour of events into memory at once.
_A_BATCH: Final = 100

logger = logging.getLogger(__name__)


class Outcome(StrEnum):
    """What became of one line at its destination.

    Three rather than two, because "it did not land" is two different facts
    with opposite consequences. A throttle or a workspace that did not answer
    says nothing about the line, so it keeps its place and is tried again; a
    refusal about the line itself - a renamed channel, a revoked token - will
    say the same thing on every pass for as long as the workspace stays the
    way it is, and a relay waiting for it to change would go silent about
    every line behind it too.

    The destination decides which it was and writes a lost line down where a
    reader will find it. All the relay does with that is move, or wait.
    """

    SAID = "said"
    NOT_NOW = "not-now"
    NEVER = "never"


class Destination(Protocol):
    """Where a line goes, what it offers, how loudly it is said, and what
    became of it.

    Answers rather than raises, because "the platform refused" is an ordinary
    outcome of talking to a chat platform and not an error in the relay: the
    adapter already turns a refusal, a throttle and an unreachable workspace
    into an answer.

    The register travels with the line rather than being worked out at the far
    end: how loudly something is said is the policy's decision, and what that
    looks like - a thread reply, a channel message, a digest - is the
    destination's.

    `offers` is what the line's event does to the offers a thread holds - the
    one it posts, and the ones it takes away (`communication.offers`). Beside
    the line rather than on it, because it is a fact about a chat thread and
    the line is the account every destination shares: one that has no buttons
    simply never reads it.

    `link` is a page that holds more than the line does, where there is one.
    The relay never has one; a destination that files write-ups adds it.

    A Protocol rather than a `Callable` alias so a test can build one against
    the contract itself.
    """

    def __call__(self,
                 incident_id: str,
                 line: NarrationLine,
                 offers: OfferFacts,
                 register: Register,
                 link: Link | None = None, /) -> Outcome: ...


def relay_once(backlog: Backlog,
               place: Place,
               say: Destination,
               batch: int = _A_BATCH) -> int:
    """One look at the log: says what is new, and moves on behind itself.

    One look rather than a loop, so that what schedules it - a process, a test,
    a single call in a walkthrough - is somebody else's decision. Returns how
    many lines it said, which is what a caller logs and what a test asks.

    Each line is said before the place moves past it. A relay killed
    between the two says one line twice, which is the direction this is meant
    to fail in.

    A line that could not be said *now* stops the batch where it is. The ones
    behind it wait rather than going out in front of it, because an account
    said with its middle missing reads as a different incident - and the
    gap would never be filled, the place having moved past it.

    A line that will never be said is passed over instead. The destination has
    already written it down where a reader will find it, and waiting for a
    renamed channel to come back is how a relay stays silent about an incident
    that is still running.

    A line nobody needs to hear is passed over and the place moves past it all
    the same: a relay that stopped at the first retrieval would sit there for
    ever, re-reading something it is never going to say.

    An event nobody can read is passed over too, with an error, since no pass
    will read it and every line behind it would wait for good. One a newer
    release wrote stops the batch instead, as a line not said now does, with
    an error on every look: the release that knows it says it, and a line
    silently missed is the failure this exists to prevent. Rolled back to an
    older release, the relay waits there until a person moves its place.
    """
    said = 0

    for recorded in backlog(place.where(), batch):
        if isinstance(recorded, UnreadableEvent):
            unreadable = recorded.unreadable
            told = {ARGUS_INCIDENT_ID: recorded.incident_id, "seq": recorded.seq,
                    "why": unreadable.why}

            if unreadable.newer:
                logger.error("relay waiting: an event was written by a newer release",
                             extra=told)

                break

            logger.error("relay passed over an event it cannot read", extra=told)
            place.move_to(recorded.seq)

            continue

        register = how_it_is_said(recorded.event)

        if register is not Register.UNSAID:
            outcome = say(recorded.event.incident_id,
                          a_narration_line(recorded.event),
                          the_offers_in(recorded.event),
                          register)

            if outcome is Outcome.NOT_NOW:
                logger.warning("relay paused")

                break

            if outcome is Outcome.SAID:
                said += 1

        place.move_to(recorded.seq)

    return said

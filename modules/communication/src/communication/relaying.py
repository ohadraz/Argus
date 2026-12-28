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
to prevent, so the place only ever moves past a line that landed. A process that
ends between the two leaves the line to be said again by the next, however many
do. One that lives posts a message again only where the platform's answer was
lost, since nobody can tell then whether it was taken; what the platform
answered that it took is not posted again, however often the line is tried
(`LineInHand`).
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from enum import StrEnum
from typing import Final, Protocol

from chat_platform import ChatPlatformWrites, Line, Link, Offer, Posted
from core.telemetry import ARGUS_INCIDENT_ID
from incident_events import RecordedEvent, UnreadableEvent
from incident_record import Backlog, Place
from narration import NarrationLine, a_narration_line

from communication.offers import OfferFacts, the_offers_in
from communication.policy import Register, how_it_is_said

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

    A line may be several messages - a write-up and the war room's pointer to
    it, a synopsis sent to each of several people, an ending and the offers it
    takes the button off. It is finished once each of them was taken or refused
    for good, and is `NOT_NOW` until then, whatever of it has landed.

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
    The relay never has one, and says `None`; a destination that files write-ups
    adds it.

    A Protocol rather than a `Callable` alias so a test can build one against
    the contract itself.
    """

    def __call__(self,
                 incident_id: str,
                 line: NarrationLine,
                 offers: OfferFacts,
                 register: Register,
                 link: Link | None, /) -> Outcome: ...


class LineInHand:
    """The chat platform, as whatever says a line is handed it: one that does
    not post again what the platform answered that it took, however often the
    line is tried.

    A line is tried again until the place moves past it, and what stops the
    place moving is often the record refusing a write, or another part of the
    line told to wait - with this message already in its channel. The try after
    it has to run whole, because the thread, or the offer, is what the last one
    failed to keep; what it must not do is post again. So a post to a channel
    this line has reached answers what the platform answered the first time,
    and posts nothing.

    By channel and never by the words. Two lines may say the same, and one
    line's words can change between two tries, as the incident's revisions are
    read. A write-up and the war room's pointer to it are one line in two
    channels, and each gets its own.

    Only what the platform answered that it took is remembered. A post told to
    wait is made again, and so is one whose answer never came back, which the
    platform may have taken all the same. And only for the line in hand, so a
    process that ends forgets, and the next may say that line again.
    """

    def __init__(self, chat: ChatPlatformWrites) -> None:
        self._chat = chat
        self._seq: int | None = None
        self._landed: dict[str, Posted] = {}
        self._became: Outcome | None = None

    def taken_up(self, seq: int) -> Outcome | None:
        """Takes up the line at this place in the log, forgetting any other,
        and answers what became of it where an earlier try got that far.

        Known, because a line said whole, or refused for good and written down
        as a gap, has only its place left to move. Saying it again would write
        the gap on the timeline once a try.
        """
        if seq != self._seq:
            self._seq = seq
            self._landed = {}
            self._became = None

        return self._became

    def dealt_with(self, outcome: Outcome) -> None:
        """Keeps what became of the line in hand, unless it is to be tried
        again."""
        if outcome is not Outcome.NOT_NOW:
            self._became = outcome

    @property
    def name(self) -> str:
        return self._chat.name

    def post(self,
             channel: str,
             line: Line,
             thread: str | None,
             offer: Offer | None) -> Posted:
        landed = self._landed.get(channel)

        if landed is not None:
            return landed

        posted = self._chat.post(channel, line, thread=thread, offer=offer)

        if posted.message is not None:
            self._landed[channel] = posted

        return posted

    def rewrite(self, channel: str, message: str, line: Line) -> Posted:
        """Rewritten as often as it is asked: the message says the same however
        many times it is."""
        return self._chat.rewrite(channel, message, line)


class Relay:
    """The publisher over the log: what it follows, how far it has got, and the
    line it is in the middle of saying.

    One for as long as the process lives, because it remembers that line
    between two looks (`LineInHand`).

    It is handed the chat platform and how to build a destination over one,
    rather than a destination already built, so that a destination posts through
    that memory and cannot be built around it by mistake.
    """

    def __init__(self,
                 *,
                 backlog: Backlog,
                 place: Place,
                 chat: ChatPlatformWrites,
                 saying_through: Callable[[ChatPlatformWrites], Destination]) -> None:
        self._backlog = backlog
        self._place = place
        self._in_hand = LineInHand(chat)
        self._say = saying_through(self._in_hand)

    def say_what_is_new(self, batch: int = _A_BATCH) -> bool:
        """One look at the log: says what is new, and moves on behind itself.

        One look rather than a loop, so that what schedules it - a process, a test,
        a single call in a walkthrough - is somebody else's decision. Answers
        whether it said anything, which is whether to look again at once: a wait
        between two looks at a backlog would be added to every line in it.

        Each line is said before the place moves past it. A relay killed
        between the two leaves that line to be said again, which is the direction
        this is meant to fail in. In one that lives on, where the place could not
        be moved, or what was said could not be kept, the failure is raised, and
        the next look finishes the line without posting again what the platform
        answered that it took.

        A line that could not be said *now*, or not all of it, stops the batch
        where it is. The ones behind it wait rather than going out in front of
        it, because an account said with its middle missing reads as a different
        incident - and the gap would never be filled, the place having moved
        past it.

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
        said = False

        for recorded in self._backlog(self._place.where(), batch):
            if isinstance(recorded, UnreadableEvent):
                unreadable = recorded.unreadable
                told = {ARGUS_INCIDENT_ID: recorded.incident_id, "seq": recorded.seq,
                        "why": unreadable.why}

                if unreadable.newer:
                    logger.error("relay waiting: an event was written by a newer release",
                                 extra=told)

                    break

                logger.error("relay passed over an event it cannot read", extra=told)
                self._place.move_to(recorded.seq)

                continue

            register = how_it_is_said(recorded.event)

            if register is not Register.UNSAID:
                outcome = self._said(recorded, register)

                if outcome is Outcome.NOT_NOW:
                    logger.warning("relay paused", extra={
                        ARGUS_INCIDENT_ID: recorded.event.incident_id, "seq": recorded.seq
                    })

                    break

                if outcome is Outcome.SAID:
                    said = True

            self._place.move_to(recorded.seq)

        return said

    def _said(self, recorded: RecordedEvent, register: Register) -> Outcome:
        """What became of one line: said now, or as an earlier try left it."""
        became = self._in_hand.taken_up(recorded.seq)

        if became is None:
            became = self._say(recorded.event.incident_id,
                               a_narration_line(recorded.event),
                               the_offers_in(recorded.event),
                               register,
                               None)
            self._in_hand.dealt_with(became)

        return became

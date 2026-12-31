"""The chat platform, as Argus needs it: the port, in Argus's own words.

Optional, and behind one seam, as the on-call platform is. A deployment may
talk about its incidents in Slack, somewhere else, or nowhere Argus can receive from,
so everything above this port asks it questions without knowing which platform
answers. Each platform is one adapter named for its vendor, and only that
adapter knows an envelope, a header, a field or a method name.

Split by who begins and by direction. What the platform delivers is
`ChatPlatformDeliveries`, held by the webhook process, which alone has the secret a
delivery is believed under; what Argus asks it - its name, a person's - is
`ChatPlatformReads`, held by the webhook process and the intent reader; what Argus
writes - a message, a rewrite of one - is `ChatPlatformWrites`, held by the
Communicator. One vendor's adapters answer all three, so a button the Communicator
posts and the press the webhook process reads are spelled in one place.

What crosses the port is already translated. Going in: a person writing in an
incident's thread, a person pressing a button Argus posted, or something Argus
does not act on - which is which is decided in the adapter that can tell them
apart, not above it. Going out: a line in its parts, the thread it answers, and
whether it carries an offer to confirm; how the platform marks a word, draws a
link or a button is the adapter's.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import NamedTuple, Protocol

from core.models import Reference
from pydantic import BaseModel, Field


class ChatDeliveryUnverified(Exception):
    """A delivery whose signature does not prove the platform sent it, just now.

    Raised before anything in it is read, because what a delivery can say -
    that a person pressed "resolve" - ends an incident, and a forged or
    replayed one would end an incident nobody ended.
    """


class ChatDeliveryUnreadable(Exception):
    """A delivery the platform signed, just now, in none of its shapes.

    Apart from `ChatDeliveryUnverified`, because the two say different things
    to whoever looks: that is the sender's identity, this is its input. Raised
    rather than read as nothing to act on, because a delivery nobody can read
    may be a person's word lost - and refused, the platform's own log of failed
    deliveries is where whoever configured the app finds out.
    """


class ChatPlatformUnavailable(Exception):
    """The platform could not be asked what reading a delivery needs, so nothing is
    known of the delivery.

    Apart from `ChatDeliveryUnverified`: a platform whose signing keys are read over
    the network, and are out of reach, has refused nobody. Answered as a failure of
    Argus's, it is sent again once the platform can be asked; answered as a forgery, a
    person's word would be lost.
    """


class Handshake(BaseModel):
    """The platform checking that the address answers before it sends anything
    to it. Answered with `answer`, and nothing else is done.

    The whole answer, a JSON object as the platform reads it, because its words
    are the platform's: whoever answers sends it back and spells none of them.
    """

    answer: dict[str, str]


class Written(BaseModel):
    """A person wrote a new reply in a thread.

    `thread` and `message` are the incident's kind of name for each, so the
    thread finds its incident through the lookup every other tool's word goes
    through, and the message is claimed once however often it is delivered.
    `person_id` is the platform's id for whoever wrote it: what a later press
    is checked against, and what their name is looked up by. `text` is plain text, as
    somebody reading the message reads it, but that a person, a channel or a group the
    platform gives no name for is said by its id. How the platform spells a mention, a
    link or a character it keeps for itself is the adapter's, going in as going out.
    """

    thread: Reference
    message: Reference
    person_id: str
    text: str


class Pressed(BaseModel):
    """A person pressed the button on an offer.

    `message` is the message the offer was made about - what the offer is found
    by, and so what decides whose press counts and which ending it confirms.
    """

    thread: Reference
    person_id: str
    message: Reference


class Irrelevant(BaseModel):
    """Anything else the platform said, and why it is not listened to."""

    why: str


# What a delivery turned out to say.
type Delivery = Handshake | Written | Pressed | Irrelevant


class Link(BaseModel):
    """Somewhere a reader of a line can go for more: the address, and what the
    link says."""

    url: str
    label: str


class Line(BaseModel):
    """One line Argus says, in its parts rather than in any platform's markup.

    `who` is the agent saying it. `emphasis` is the one word a reader scanning
    the channel should find without reading the line - the flag, the status,
    the verdict - with what comes before and after it, so the adapter marks it
    in its own platform's way; empty where nothing is set apart, and `text` is
    the line whole. `aside` is Markdown said under the line rather than in
    it, empty where there is none. `link` is a page that holds more than the
    line does; `links` are words of the line that each open somewhere of their
    own - a revision, at its commit - and are linked where they are said.
    `emphasis_is_markdown` says the marked part was written in Markdown, which
    the adapter says in its own platform's markup rather than setting apart.
    """

    who: str
    text: str
    emphasis: str = ""
    before_emphasis: str = ""
    after_emphasis: str = ""
    aside: str = ""
    link: Link | None = None
    links: dict[str, str] = Field(default_factory=dict)
    emphasis_is_markdown: bool = False


class Offer(BaseModel):
    """A message's one button: confirming what a person asked for.

    `about` is the person's message the offer answers - what a press carries
    back, and so what decides whose press counts and what it confirms. `label`
    is what the button says, in the Communicator's words, which is the only
    place the ending offered shows in it.
    """

    about: Reference
    label: str


class Posted(NamedTuple):
    """What came of one post: the message if it landed, and why not if it did
    not.

    Three answers in two fields, because the caller has three things to do with
    them. A message is the incident's thread from then on; a refusal worth
    another go keeps its place in the relay and is tried again; a refusal that
    is not is the end of that line, and the reason is what reaches the
    incident's timeline in its stead.
    """

    # The platform's name for the message, as a reply to it names its thread.
    message: str | None
    # The platform's own word for the refusal, or the transport's. Empty for a
    # message that arrived, because there is nothing to explain about one.
    refusal: str = ""
    # Whether trying the same message again could end differently. A throttle
    # and a workspace that did not answer say nothing about the message; every
    # other refusal is as true on the next pass as on this one.
    worth_another_go: bool = False


class ChatPlatformDeliveries(Protocol):
    """What the chat platform delivers, for the one process that hears it.

    Apart from what the platform is asked (`ChatPlatformReads`): a delivery is
    believed under a secret, and a process that only asks has none.
    """

    def parse_delivery(self, body: bytes, headers: Mapping[str, str]) -> Delivery:
        """What one delivery says, once its signature proves who sent it.

        Raises `ChatDeliveryUnverified` for a delivery the platform did not
        sign, just now, as it arrived - before any of it is read -
        `ChatDeliveryUnreadable` for one it did, in none of its shapes, and
        `ChatPlatformUnavailable` where the platform has to be asked first and does
        not answer. An adapter that asks it nothing never raises the last."""
        ...


class ChatPlatformReads(Protocol):
    """The chat platform, for what Argus asks of it."""

    @property
    def name(self) -> str:
        """The platform's name, as people know it: where a person's report
        through it is said to have come from, and the source the incident's
        references file what it said under."""
        ...

    def person_named(self, person_id: str) -> str | None:
        """What the platform calls this person, or `None` where it cannot say."""
        ...


class ChatPlatformWrites(Protocol):
    """The chat platform, for what Argus says in it.

    Neither call raises. A refusal or an unreachable platform is answered as
    "no message", because communication is how an incident is reported and not
    how it is resolved.
    """

    @property
    def name(self) -> str:
        """Which platform a thread or an offer posted here belongs to, as the
        incident's references name it - and as a reader is told where Argus
        posted."""
        ...

    def post(self,
             channel: str,
             line: Line,
             thread: str | None,
             offer: Offer | None) -> Posted:
        """Posts `line` to `channel` - as a reply in `thread` where one is
        named - carrying `offer`'s button where one is given."""
        ...

    def rewrite(self, channel: str, message: str, line: Line) -> Posted:
        """Rewrites a message Argus posted to say only `line`, with no button."""
        ...

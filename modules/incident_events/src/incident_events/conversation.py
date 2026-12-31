"""What was said with people: what a person wrote and what it was read as,
the offers made to them and their expiry, the questions answered, and a message
that could not be sent.

Internal to `incident_events`, which re-exports what a caller outside the
package names.
"""

from __future__ import annotations

from typing import ClassVar, Literal

from conversation_contract import Meaning
from core import SaidOutside
from core.models import Reference

from incident_events.event import Event


class CommunicationFailed(Event):
    """A line of the account that a destination would not carry, and why.

    The account's own record of its gaps. Everything else here is something
    Argus did to the incident; this is something that failed to reach a person
    about it - and the timeline is the only place left to say so, the place it
    was going to be said being the one that refused.

    Written only where trying again would meet the same answer. A throttle
    waits and is said a moment later, and an event for every one of those
    would be a timeline about the messaging rather than about the incident.

    `about_kind` is the kind of the line that was lost rather than the line
    itself: the sentence is still on the timeline, a few rows up, and copying
    it here would leave two versions of it to disagree.
    """

    kind: Literal["communication-failed"] = "communication-failed"
    # That a message did not reach its channel, which rules nothing out -
    # left "may" as before, since False would change which rule-outs are dropped.
    MAY_RULE_OUT: ClassVar[bool] = True
    channel: str
    refusal: str
    about_kind: str


class PersonWrote(Event):
    """A person wrote about the incident, where the incident is talked about.

    The one input to an incident that Argus did not produce, so it is kept
    whole: who wrote it, which message it was, and exactly what it said. Who is
    the chat platform's id for them rather than their name, because the id is
    what a later press of a button is checked against and the name is looked up
    only when something is offered to them.

    Recorded as ingested, before anything has been made of it. What it meant
    is a separate line, written by whoever classified it, so that a message
    nobody has classified yet is visibly so rather than missing.
    """

    kind: Literal["person-wrote"] = "person-wrote"
    # A person's word, which a rule-out may rest on.
    MAY_RULE_OUT: ClassVar[bool] = True
    message: Reference
    person_id: str
    text: SaidOutside


class MessageUnderstood(Event):
    """What a person's message was classified as.

    Every message gets one, whatever it was classified as, so that the timeline
    says Argus understood it and what it made of it - including that it made nothing of
    it, which is an answer a person who wrote "thanks" is owed as much as one
    who wrote "it's fixed".

    `unclassified` is a message nobody could classify - the model gave no
    usable answer, or the intent reader gave up asking - taken as asking for
    nothing so it holds nothing up, and said as such: one the model read as
    nothing to act on is another thing.
    """

    kind: Literal["message-understood"] = "message-understood"
    # What Argus made of a person's word, cited beside it.
    MAY_RULE_OUT: ClassVar[bool] = True
    message: Reference
    meaning: Meaning
    unclassified: bool = False


class ResolutionOffered(Event):
    """Argus asked the person who said the incident was over to confirm it.

    The account of an offer the incident record keeps (`ThreadMessage.offer`),
    which is what the press reads. This says whose press counts, the name the
    resolution will be credited to, and the words that become its note, so the
    timeline and the thread can say what was offered without reading the
    record. `None` is a person the chat platform could not name, and the offer
    stands all the same.
    """

    kind: Literal["resolution-offered"] = "resolution-offered"
    # An offer to end the incident as resolved, which rules nothing out -
    # left "may" as before, since False would change which rule-outs are dropped.
    MAY_RULE_OUT: ClassVar[bool] = True
    message: Reference
    person_id: str
    person_name: SaidOutside | None
    said: str


class WithdrawalOffered(Event):
    """Argus asked the person who told it to stand down to confirm it.

    The resolution offer's sibling, and carrying the same things for the same
    reason: whose press counts, the name the withdrawal will be credited to,
    and the words that become its note. Kept apart from the resolution offer
    rather than folded into one offer with an ending, because the two are
    confirmed into different endings and said differently, and a reader
    matching on the class is told which without reading a field.
    """

    kind: Literal["withdrawal-offered"] = "withdrawal-offered"
    # An offer to end the incident as withdrawn, which rules nothing out -
    # left "may" as before, since False would change which rule-outs are dropped.
    MAY_RULE_OUT: ClassVar[bool] = True
    message: Reference
    person_id: str
    person_name: SaidOutside | None
    said: str


# An offer a person may confirm, whatever it offers - what the intent reader
# publishes when it offers an ending.
type Offered = ResolutionOffered | WithdrawalOffered


class OfferExpired(Event):
    """An offer was not confirmed in time, and the walk carried on.

    Published by the walk that was waiting on it, once the expiry is kept on
    the incident record, so that the timeline says why Argus went on after a
    person said the incident was over. Names the message the offer was about,
    which is how the relay finds the offer's button to take away.
    """

    kind: Literal["offer-expired"] = "offer-expired"
    # An offer nobody confirmed in time, which rules nothing out -
    # left "may" as before, since False would change which rule-outs are dropped.
    MAY_RULE_OUT: ClassVar[bool] = True
    message: Reference


class QuestionAnswered(Event):
    """Argus answered a question a person asked in the incident's thread, from
    what the incident's record says.

    An account and nothing more: no wait, press or agent decides on an answer,
    so nothing of it is kept on the record. This is how it reaches the thread
    the question was asked in, and the timeline.
    """

    kind: Literal["question-answered"] = "question-answered"
    # The record said again, in answer to a question, which rules nothing out -
    # left "may" as before, since False would change which rule-outs are dropped.
    MAY_RULE_OUT: ClassVar[bool] = True
    message: Reference
    answer: str

"""A walk waiting on a person who said the incident was over, or told Argus to
stand down (spec D11).

Argus asked them to confirm it. Until they answer, or until they have had long
enough to, a step started is work they may be about to make pointless - so the
walk starts none. Asked between steps, never inside one: a step already running
finishes, and a press ends the walk wherever it is, as it always has.

Beside the ending rather than in the graph, for the ending's reason: what is
asked is a question about the incident record, and the walk only asks it. Of
the record, never of the event log: an account that could hold a walk would be
a participant (`incident_events`). So an expiry is kept on the record first
and told after, in one commit that keeps both or neither.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Final, Protocol, assert_never

from conversation_contract import Meaning, ThreadMessage
from core import Now, Sleep, sleep_on_the_clock, utc_now
from core.models import IncidentStatus, Reference
from incident_events import OfferExpired
from postgres import Connections, StoreUnavailable, unit_of_work
from postgres.driver import driver_of

from incident_record.ending import EndedByAPerson, ended_by_a_person_via
from incident_record.publishing import PublisherFor
from incident_record.repository import conversation, incidents

logger = logging.getLogger(__name__)

# How long a person has to confirm, counted from the latest message that asks
# for an ending, or from the first that nobody has read, whichever is later. On
# the stack's clock, as every wait that stands for time passing in the world is.
HOW_LONG_A_PERSON_IS_WAITED_FOR: Final = timedelta(minutes=5)

# How often the incident is looked at again while waiting, in seconds of the
# stack's clock. A press shows up as the incident's ending, so this is how late
# a walk can be to notice one - short against a person's five minutes.
_A_LOOK: Final = 2.0


class WaitForPeople(Protocol):
    """Returns once nobody is left to wait on for this incident, saying whether
    anything happened that the walk has to ask about - somebody waited on, or
    the incident ended. A walk told so asks again how it ended.

    Positional-only: the incident is all it is called with, and a stand-in has
    no use for anything else.
    """

    def __call__(self, incident_id: str, /) -> bool: ...


def accepts_what_was_asked(status: IncidentStatus, meaning: Meaning) -> bool:
    """Whether the ending a person's message asked for could still come of an
    incident at `status`.

    A message read as the incident being over asks `accepts_resolution`'s
    question, one read as a request to stand down asks `accepts_withdrawal`'s,
    and one that asks for no ending is accepted nowhere. Here rather than at
    either caller, because the agent deciding whether to offer and the walk
    deciding whether to wait on the offer must give the same answer: an offer
    made where the walk would not wait is a button pressed after Argus moved on,
    and a wait where nothing was offered is five minutes spent on nobody.
    """
    match meaning:
        case Meaning.RESOLVE:
            return status.accepts_resolution()
        case Meaning.WITHDRAW:
            return status.accepts_withdrawal()
        case Meaning.QUESTION | Meaning.INFORMATION | Meaning.OTHER:
            return False
        case _:
            assert_never(meaning)


def waiting_for_people(messages_of: Callable[[str], list[ThreadMessage]],
                       ended_by_a_person: EndedByAPerson,
                       status_of: Callable[[str], IncidentStatus],
                       expire: Callable[[str, Reference], None],
                       now: Now = utc_now,
                       sleep: Sleep = sleep_on_the_clock) -> WaitForPeople:
    """The wait, over whatever reads what people wrote in an incident's thread,
    its ending and its status, and whatever keeps that an offer made in it has
    expired and says so.

    A message is waited on until it is understood as asking for no ending, or
    for one the incident's status no longer accepts; until its offer has
    expired; or until a person ends the incident - the press, or anybody
    else's ending meanwhile. Waited on from
    the message rather than from the offer, so a walk cannot slip through
    between a message stored and its offer posted.

    The wait ends together for every message, at one deadline: a person saying
    it again is the question asked afresh, and moves it. A message nobody has
    read moves it only where it is the first of those - more of them say nothing
    new, and would hold the walk for as long as people write while nothing reads
    them. At that deadline each offer still standing is said to have expired, and
    the walk carries on. A message never understood in time has no offer to
    expire, and is carried on from all the same.
    """

    def wait(incident_id: str, /) -> bool:
        said_so = False

        while True:
            # Ended - by the press, or by anybody else meanwhile - is an
            # answer the walk has to hear, so it is told to ask.
            if ended_by_a_person(incident_id) is not None:
                return True

            unanswered = _unanswered(messages_of(incident_id), status_of(incident_id))

            if not unanswered:
                return said_so

            if not said_so:
                logger.info("waiting for a person", extra={"messages": len(unanswered)})
                said_so = True

            if now() >= _waited_on_since(unanswered) + HOW_LONG_A_PERSON_IS_WAITED_FOR:
                _expire_the_offers(incident_id, unanswered, expire)
                return True

            sleep(_A_LOOK)

    return wait


def waiting_for_people_via(connections: Connections,
                           publisher_for: PublisherFor,
                           now: Now = utc_now,
                           sleep: Sleep = sleep_on_the_clock) -> WaitForPeople:
    """The real wait, bound to the connections that can answer it.

    Each offer's expiry and the line telling of it are one unit of work: the
    line is what takes the button off the chat message, and an expiry kept
    alone is one no later wait would find to tell. Where either cannot be
    written the offer stands, the walk carries on, and the next wait tries
    both again. A run taken back and a database out of reach are raised.
    """

    def messages_of(incident_id: str) -> list[ThreadMessage]:
        with connections() as work:
            conn = driver_of(work)
            return conversation.get_all_by_incident(conn, incident_id)

    def expire(incident_id: str, message: Reference) -> None:
        try:
            with unit_of_work(connections) as work:
                conversation.expired(driver_of(work), message)
                # Handed over rather than published beside it, which would keep the
                # expiry where the line fails.
                publisher_for(work)(OfferExpired(incident_id=incident_id, message=message))
        except StoreUnavailable:
            raise
        except Exception:
            # A warning: the next wait tries it again.
            logger.warning("an offer's expiry could not be written, so the offer stands",
                           exc_info=True, extra={"chat_message": message.value})

    def status_of(incident_id: str) -> IncidentStatus:
        with connections() as work:
            conn = driver_of(work)
            incident = incidents.get_standing(conn, incident_id)

        # A missing row is withdrawn, as the ending reads it, so a wait never
        # holds a walk for an incident that is not there.
        return incident.status if incident is not None else IncidentStatus.WITHDRAWN

    return waiting_for_people(messages_of, ended_by_a_person_via(connections), status_of,
                              expire, now=now, sleep=sleep)


def _unanswered(written: list[ThreadMessage], status: IncidentStatus) -> list[ThreadMessage]:
    """Every message a person wrote that nothing has answered yet.

    A message is answered once it is understood as asking for no ending, or as
    asking for one the incident no longer accepts - which no press can now
    bring about, offered or not - or once its offer has expired.
    """
    return [message for message in written
            if not (message.meaning is not None
                    and not accepts_what_was_asked(status, message.meaning))
            and not (message.offer is not None and message.offer.expired)]


def _waited_on_since(unanswered: list[ThreadMessage]) -> datetime:
    """When the wait for these messages counts from: the latest that asks for an
    ending, or the first that nobody has read, whichever is later."""
    asked = [written.written_at for written in unanswered if written.meaning is not None]
    unread = [written.written_at for written in unanswered if written.meaning is None]

    return max([*asked, *([min(unread)] if unread else [])])


def _expire_the_offers(incident_id: str,
                       unanswered: list[ThreadMessage],
                       expire: Callable[[str, Reference], None]) -> None:
    """Expires each offer still standing - one for each unanswered message that
    was offered. A message never offered has nothing to expire."""
    expiring = [written.message for written in unanswered if written.offer is not None]

    if expiring:
        logger.info("offers not confirmed in time", extra={"offers": len(expiring)})

    for message in expiring:
        expire(incident_id, message)

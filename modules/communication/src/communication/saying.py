"""How a register becomes a message: the channel itself, a reply in a thread,
or the ids a synopsis is sent to.

The only module that knows what "loudly" means in a chat. A message in the
channel reaches everyone in it; a reply reaches whoever is following that
thread; a briefing reaches only the members and channels configured for it -
so the register decides which a line is, and nothing else here has an opinion
about it. How the platform marks a word, draws a link or a
button is the platform adapter's; this hands it a line in its parts.

An incident's thread is whatever the platform called its first message. That is
remembered against the incident, because the line said twenty minutes later is
said by another pass and usually another process, and a conversation nobody can
find again is a channel of loose sentences.
"""

from __future__ import annotations

import logging
from collections.abc import Collection, Mapping
from typing import Final

from chat_platform import ChatPlatformWrites, Line, Link, Offer, Posted
from core.models import (
    CHAT_BRIEFING,
    CHAT_THREAD,
    IncidentStatus,
    a_chat_briefing,
    a_chat_resolution_offer,
    a_chat_thread,
    a_chat_withdrawal_offer,
    the_place_of,
)
from core.stored import Unreadable
from core.telemetry import ARGUS_INCIDENT_ID
from incident_events import CommunicationFailed
from incident_record import events_into, incident_names_over, incident_reads_over
from narration import (
    NarrationLine,
    ShownRevision,
    a_candidate_cause,
    shown,
    the_pull_requests,
    the_revisions,
)
from postgres import Connections, StoreError

from communication.offers import OfferFacts, nothing_offered
from communication.policy import Register
from communication.relaying import Destination, Outcome

# What the button on an offer says, by the ending its press brings about. The
# question is the line above it, so the button is the answer, in the words of
# the act it performs.
_CONFIRMING: Final = {
    IncidentStatus.RESOLVED: "Mark resolved",
    IncidentStatus.WITHDRAWN: "Stand Argus down"
}

# How a posted offer is remembered, by the ending it offers - apart, because
# the incident's endings retire the two differently.
_REMEMBERED_AS: Final = {
    IncidentStatus.RESOLVED: a_chat_resolution_offer,
    IncidentStatus.WITHDRAWN: a_chat_withdrawal_offer
}

# What the link to a write-up says: under the write-up's own summary, under
# the war room's line saying where it was filed.
_READ_THE_POSTMORTEM: Final = "Read the postmortem"

# What the link to the whole executive synopsis says, under its overview.
_READ_THE_SYNOPSIS: Final = "Read the executive synopsis"

# Why a synopsis was sent to nobody, as the timeline says it. What stopped the
# read is a failure's own words, and is the log's to say.
_SYNOPSIS_UNREADABLE: Final = "the synopsis could not be read"

# Between two of the ids a synopsis is sent to, as they are configured.
_ID_SEPARATOR: Final = ","

logger = logging.getLogger(__name__)


def a_destination_per_register(*,
                               conversation: Destination,
                               archive: Destination,
                               briefing: Destination,
                               argus_at: str,
                               filed_in: str) -> Destination:
    """Three destinations made into one, chosen by how a line is to be said.

    The relay has one destination and no opinion about channels; the policy
    says which register a line belongs to and has no opinion about where that
    is. This is the join between them, and the only place that knows a team
    might keep its write-ups somewhere other than where it works incidents.

    Two destinations rather than two channel names, so that "the archive" can
    be the war room - a team that configured no separate channel gets its
    postmortems where everything else is, through the same code path rather
    than a special case.

    `briefing` is the people a synopsis is for, and is never the war room or
    the archive: what it says is pay, and the responders it prices read both.
    All are given by name, since nothing else tells one destination from another.

    `argus_at` is where Argus answers, as somebody outside it reaches it. A
    process that never serves a request cannot learn that from one, and the
    address a request arrived on is not the address behind a proxy anyway - so
    it is configured, as it is for everything else that links into itself.
    Empty means no link, which is a demo running without one rather than a
    broken link in a channel.

    `filed_in` names the archive, and only where it is not the war room. A
    conversation that ends without mentioning the write-up leaves whoever
    followed the incident to guess that one exists; where both go to the same
    channel the write-up is the next message, and saying so twice is noise.
    """

    def say(incident_id: str,
            line: NarrationLine,
            offers: OfferFacts,
            register: Register,
            link: Link | None) -> Outcome:
        if register is Register.BRIEFED:
            return briefing(incident_id, line, offers, register, link)

        if register is not Register.FILED:
            return conversation(incident_id, line, offers, register, link)

        its_page = _the_postmortem_page(argus_at, incident_id)
        outcome = archive(incident_id, line, offers, register, its_page)

        # Only once the write-up is somewhere. Pointing at an archive that
        # refused the message would send a reader to an empty channel, which
        # is worse than the silence it was meant to fix. A line of this
        # destination's own rather than an event's, so it offers nothing.
        if outcome is Outcome.SAID and filed_in:
            pointed = conversation(incident_id,
                                   _where_to_read_it(line, filed_in),
                                   nothing_offered(),
                                   Register.ANNOUNCED,
                                   its_page)

            # The write-up is said, and the line is not finished until the war
            # room has its pointer or has refused it for good.
            if pointed is Outcome.NOT_NOW:
                return Outcome.NOT_NOW

        return outcome

    return say


def _the_postmortem_page(argus_at: str, incident_id: str) -> Link | None:
    """Where the whole write-up is, for a reader who wants more than a summary,
    or `None` where Argus was given no address of its own."""
    if not argus_at:
        return None

    return Link(url=f"{argus_at.rstrip('/')}/incidents/{incident_id}/postmortem",
                label=_READ_THE_POSTMORTEM)


def _the_synopsis_pdf(argus_at: str, incident_id: str) -> Link | None:
    """Where the whole synopsis is, as a file, or `None` where Argus was given
    no address of its own."""
    if not argus_at:
        return None

    return Link(url=f"{argus_at.rstrip('/')}/incidents/{incident_id}/synopsis.pdf",
                label=_READ_THE_SYNOPSIS)


def _where_to_read_it(line: NarrationLine, filed_in: str) -> NarrationLine:
    """The war room's one line about a write-up that went somewhere else.

    Where to look, not what it says. The postmortem is long, it is already in
    the archive, and repeating it here would make the archive pointless.
    """
    return line.model_copy(update={
        "text": f"Postmortem filed in {filed_in}",
        "emphasis": "",
        "before_emphasis": "",
        "after_emphasis": ""
    })


def a_chat_destination(connections: Connections,
                       channel: str,
                       chat: ChatPlatformWrites) -> Destination:
    """A destination: one channel of the chat platform, and a thread per
    incident inside it.

    The channel is given rather than read here, so that the war room and the
    postmortem channel are the same code twice rather than a branch - and so a
    test can point one at a scratch channel without a configured workspace.

    A line that takes an offer's button away is said once every button is gone
    or refused for good. So this may answer that a line is to wait which the
    channel already has, and is to be given a `chat` that does not post it
    there again: the relay's (`LineInHand`).
    """

    def say(incident_id: str,
            line: NarrationLine,
            offers: OfferFacts,
            register: Register,
            link: Link | None) -> Outcome:
        thread = _the_thread_of(connections, incident_id, channel)
        # An announcement goes to the channel even where a thread exists: how
        # an incident ended is addressed to everyone, including the people who
        # never opened it. A line to be followed goes into the thread when
        # there is one, and to the channel when there is not - the opening
        # message may have been refused, or this relay may have arrived
        # mid-incident, and a line in the wrong shape is worth more than
        # silence about an incident being worked.
        replying_to = thread if register is Register.FOLLOWED else None
        said = _the_chat_line(line, link, *_the_names_read_by(connections, incident_id))
        about = offers.asks_to_confirm
        ending = offers.offers_to_end_as
        offer = (Offer(about=about, label=_CONFIRMING[ending])
                 if about is not None and ending is not None else None)

        posted = chat.post(channel, said, thread=replying_to, offer=offer)

        if posted.message is None:
            # The platform's own answer, read for the only thing the relay can
            # act on. A throttle passes and the line waits where it is; anything
            # else is the end of this line, and what became of it is written
            # down here rather than carried back up - this is where the reason
            # still is, and the relay has no use for it.
            if posted.worth_another_go:
                return Outcome.NOT_NOW

            logger.error("line will never be said",
                         extra={ARGUS_INCIDENT_ID: incident_id, "channel": channel,
                                "refusal": posted.refusal})
            _write_the_gap_down(connections, incident_id, channel, line, posted.refusal)

            return Outcome.NEVER

        # Per message, so DEBUG: what someone tracing one conversation turns on.
        # Everything Argus says is said by another process than the one walking
        # the incident, so short of this the evidence a message was said is the
        # thread it left among the incident's references.
        logger.debug("line said",
                     extra={ARGUS_INCIDENT_ID: incident_id, "channel": channel,
                            "in_thread": replying_to is not None})

        if thread is None:
            # Whatever the platform called the first message is this incident's
            # conversation from now on, however loudly that message was said.
            _remember_the_thread(connections, incident_id, chat, channel, posted.message)

        if offer is not None and ending is not None:
            # A button outlives the question it asked: the incident may end by
            # another channel while it is still on screen, and whoever ends it
            # has to find this message again to take the button away.
            _remember_the_offer(connections, incident_id, chat, channel, posted.message,
                                ending)

        # Once the ending - or Argus carrying on without an answer - has been
        # said, not before: a line held back by a throttle comes round again,
        # and its offers are retired then.
        return _retire_the_offers(connections, incident_id, channel, offers.retires,
                                  line, said, chat)

    return say


def a_briefing(connections: Connections,
               sent_to: str,
               chat: ChatPlatformWrites,
               argus_at: str) -> Destination:
    """A destination: the executive synopsis, sent to each id in `sent_to` - a
    member's as a direct message, a channel's as a post in it. The platform
    takes either as where to post, so one list holds both.

    `sent_to` as it is configured, ids between commas, so that a list written
    the way a person writes one - a space after each comma - is read here once.
    Empty sends it to nobody; nothing was owed, and the relay moves on.

    Each id reached is remembered against the incident, so a pass repeated
    after a throttle sends it only to the ids it has not reached. An id refused
    for good is written down where a reader will find it, and costs the others
    nothing. Written down by the pass that leaves nobody waiting: until then it
    is asked again with the rest, and each pass would write it down once more.

    A synopsis that cannot be read is answered as the relay answers such an
    event, rather than raised, which would stop every line of every incident
    behind it: one a newer release wrote is waited for, and one nobody can read
    will never be sent, written down for each id it was for.
    """
    recipients = [one.strip() for one in sent_to.split(_ID_SEPARATOR) if one.strip()]

    def say(incident_id: str,
            line: NarrationLine,
            offers: OfferFacts,
            register: Register,
            link: Link | None) -> Outcome:
        # `offers` goes unread: a synopsis is sent where no thread is, and it
        # holds no button.
        waiting = [recipient for recipient in recipients
                   if not _the_messages_of(connections, incident_id, CHAT_BRIEFING, recipient)]

        if not waiting:
            return Outcome.SAID

        try:
            said = _the_synopsis_line(connections, incident_id, line, argus_at)
        except StoreError:
            # The database, not the synopsis: the pass fails, as any does.
            raise
        except Exception as failure:
            return _what_becomes_of_one_unread(Unreadable.of(failure), connections,
                                               incident_id, line, waiting)

        answers = {recipient: _sent_to(recipient, connections, incident_id, said, chat)
                   for recipient in waiting}

        # Held for another pass while anybody it is for was only asked to
        # wait; passed over once everybody left was refused for good.
        if any(_told_to_wait(answer) for answer in answers.values()):
            return Outcome.NOT_NOW

        refused = {recipient: answer.refusal for recipient, answer in answers.items()
                   if answer.message is None}

        for recipient, refusal in refused.items():
            logger.error("synopsis will never be sent",
                         extra={ARGUS_INCIDENT_ID: incident_id, "channel": recipient,
                                "refusal": refusal})
            _write_the_gap_down(connections, incident_id, recipient, line, refusal)

        return Outcome.NEVER if len(refused) == len(answers) else Outcome.SAID

    return say


def _what_becomes_of_one_unread(unreadable: Unreadable,
                                connections: Connections,
                                incident_id: str,
                                line: NarrationLine,
                                waiting: list[str]) -> Outcome:
    """What becomes of a synopsis that could not be read, with an error either
    way: held for the release that knows it, or never sent to any id in
    `waiting`, and the timeline says so of each."""
    told = {ARGUS_INCIDENT_ID: incident_id, "why": unreadable.why}

    if unreadable.newer:
        logger.error("synopsis waiting: it was written by a newer release", extra=told)

        return Outcome.NOT_NOW

    logger.error("synopsis will never be sent: it cannot be read", extra=told)

    for recipient in waiting:
        _write_the_gap_down(connections, incident_id, recipient, line, _SYNOPSIS_UNREADABLE)

    return Outcome.NEVER


def _the_synopsis_line(connections: Connections,
                       incident_id: str,
                       line: NarrationLine,
                       argus_at: str) -> Line:
    """The synopsis as one message: its overview as the line - what a
    notification shows before the message is opened - and the whole synopsis
    a click away, in its PDF, as the postmortem is.

    Read from the record, because the event saying it was written carries no
    word of it. The walk stores the synopsis before it publishes that, so a
    record without one is a broken one, and refused.
    """
    synopsis = incident_reads_over(connections).synopsis(incident_id)

    if synopsis is None or synopsis.overview is None:
        raise ValueError(f"incident [{incident_id}] has no synopsis to send")

    return Line(who=line.who,
                text=synopsis.overview,
                link=_the_synopsis_pdf(argus_at, incident_id))


def _sent_to(recipient: str,
             connections: Connections,
             incident_id: str,
             said: Line,
             chat: ChatPlatformWrites) -> Posted:
    """The synopsis posted to one id, and what the platform answered -
    remembered at once where it landed."""
    posted = chat.post(recipient, said, thread=None, offer=None)

    if posted.message is not None:
        incident_names_over(connections).give(
            incident_id, [a_chat_briefing(chat.name, recipient, posted.message)])

    return posted


def _the_chat_line(line: NarrationLine,
                   link: Link | None,
                   revisions: Mapping[str, ShownRevision],
                   pull_requests: Mapping[str, str]) -> Line:
    """One line of the account, as the chat platform is handed it: who said
    it, what they said, the word set apart, where to read more, and the words
    that open somewhere of their own.

    The split is the narration's, made once for every view, so that the page
    and the chat mark the same word - and shown as the page shows it, each name
    the walk quotes in brackets for its model said as code, each revision the
    incident read said by its short form, leading to its commit (`revisions`),
    and each pull request it opened by its name, leading to it
    (`pull_requests`).

    A line carrying candidates says each by its number, as the walk page shows
    it beneath the line, and what it is: a message that has only the sentence
    ended on a colon promising a list that never came, one "Formed 1" message
    per candidate. The number and not the rank: the rank restarts with each
    round of the investigation, and the number counts across them as the
    postmortem's C labels do - #3 here is C3 there.
    """
    said = shown(_with_its_move(_with_its_candidates(line)), revisions, pull_requests)

    return Line(who=said.who,
                text=said.text,
                emphasis=said.emphasis,
                before_emphasis=said.before_emphasis,
                after_emphasis=said.after_emphasis,
                aside=said.aside,
                link=link,
                links=said.links,
                emphasis_is_markdown=said.emphasis_is_markdown)


def _with_its_candidates(line: NarrationLine) -> NarrationLine:
    """The line said as the candidates it carries, each by its number and what
    it is - or the line as it is, where it carries none."""
    if not line.candidates:
        return line

    return line.model_copy(update={
        "text": "; ".join(f"Formed {a_candidate_cause(candidate.number)}: {candidate.summary}"
                          for candidate in line.candidates)})


def _with_its_move(line: NarrationLine) -> NarrationLine:
    """The line ending on what it moved from and to, as `said_in_full` says it
    - or the line as it is, where it moved nothing. The page shows a move as
    two states, one struck through; a message has only the sentence, which
    ended on "moved" with nowhere it moved to."""
    if not line.moved_to:
        return line

    move = f" from {line.moved_from} to {line.moved_to}"
    # The move ends the sentence, so it joins whichever part is said last.
    ending = ({"after_emphasis": line.after_emphasis.rstrip() + move} if line.emphasis
              else {"before_emphasis": line.before_emphasis.rstrip() + move})

    return line.model_copy(update={"text": line.text.rstrip() + move, **ending})


def _retire_the_offers(connections: Connections,
                       incident_id: str,
                       channel: str,
                       kinds: Collection[str],
                       line: NarrationLine,
                       said: Line,
                       chat: ChatPlatformWrites) -> Outcome:
    """Rewrites every offer of these `kinds` this incident has in this channel
    to say how it ended, with nothing left to press - and answers whether that
    is done, or is to be tried again.

    In the ending's own words, because they are the ones that say who ended it
    and through what - or, where Argus ended it, what status it ended in - and
    a sentence written here for the purpose would be the same fact told twice.

    One refusal costs one offer and nothing else. The incident is over either
    way, and a press on the button left behind changes nothing; what is lost is
    a message that still asks, which is written down where a reader will find
    it, as a line that could not be said is.

    An offer only told to wait is tried again, and the others with it: a
    message rewritten twice says what it said. So what was refused is written
    down by the try that leaves nothing waiting, or it would be written down
    once a try. In a fixed order, so the offers of one ending are rewritten in
    the same order on every pass.
    """
    rewritten = [chat.rewrite(channel, offer, said)
                 for kind in sorted(kinds)
                 for offer in _the_messages_of(connections, incident_id, kind, channel)]

    if any(_told_to_wait(answer) for answer in rewritten):
        return Outcome.NOT_NOW

    for answer in rewritten:
        if answer.message is None:
            logger.warning("offer keeps its button",
                           extra={ARGUS_INCIDENT_ID: incident_id, "channel": channel,
                                  "refusal": answer.refusal})
            _write_the_gap_down(connections, incident_id, channel, line, answer.refusal)

    return Outcome.SAID


def _told_to_wait(answer: Posted) -> bool:
    """Whether the platform did not take a message now and may take the same
    one later."""
    return answer.message is None and answer.worth_another_go


def _write_the_gap_down(connections: Connections,
                        incident_id: str,
                        channel: str,
                        line: NarrationLine,
                        refusal: str) -> None:
    """Records on the incident that one line of its account never arrived.

    On its own connection rather than beside a decision, because there is no
    decision here to join: nothing about the incident happened, and what is
    being written down is that something failed to be said about it.
    """
    events_into(connections)(CommunicationFailed(
        incident_id=incident_id,
        channel=channel,
        refusal=refusal,
        about_kind=line.kind
    ))


def _the_names_read_by(connections: Connections,
                       incident_id: str) -> tuple[dict[str, ShownRevision], dict[str, str]]:
    """Each revision the incident has read so far and each pull request it
    has opened, and how a line says each - read from the record each time,
    since the relay may be saying a line long after the event that named it.

    From what of the record can be read. Raised at a row that cannot be, the
    line would stop the relay, and so every incident's account, over a name; a
    name missed is said in full, as the line has it."""
    recorded = incident_reads_over(connections).readable_account(incident_id)

    return the_revisions(recorded), the_pull_requests(recorded)


def _the_thread_of(connections: Connections,
                   incident_id: str,
                   channel: str) -> str | None:
    """The thread the incident is told in in this channel, as the platform
    named its first message - one of the incident's references, found again in
    another pass, another process, another day."""
    return next(iter(_the_messages_of(connections, incident_id, CHAT_THREAD, channel)), None)


def _the_messages_of(connections: Connections,
                     incident_id: str,
                     kind: str,
                     channel: str) -> list[str]:
    """Every message of one kind the incident remembers in this channel, as the
    platform named each - the thread it is told in, or the offers it made."""
    values = incident_names_over(connections).values_for(incident_id, kind)

    places = (the_place_of(value) for value in values)

    return [message for in_channel, message in places if in_channel == channel]


def _remember_the_thread(connections: Connections,
                         incident_id: str,
                         chat: ChatPlatformWrites,
                         channel: str,
                         message: str) -> None:
    """Records the conversation an incident was opened in, once and for good.

    A second opening message - a pass repeated after a crash, or made by a relay
    that lost its lock beside the next one's - writes nothing and leaves the
    first thread standing, because the incident record holds one thread per
    incident per channel. The duplicate message is the price of at-least-once
    delivery; scattering the rest of the incident into a conversation nobody is
    reading is not.
    """
    incident_names_over(connections).give(incident_id,
                                          [a_chat_thread(chat.name, channel, message)])


def _remember_the_offer(connections: Connections,
                        incident_id: str,
                        chat: ChatPlatformWrites,
                        channel: str,
                        message: str,
                        ending: IncidentStatus) -> None:
    """Records an offer Argus posted, as the kind of offer it is, so that the
    incident's endings can find its button again."""
    incident_names_over(connections).give(
        incident_id, [_REMEMBERED_AS[ending](chat.name, channel, message)])

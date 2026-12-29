"""What the record holds once a line was said, and what is said from it.

Over a real record and the Slack double, because each case here is about what a
later pass finds there: the thread an incident is told in, the offer whose button
an ending takes away, the ids a synopsis has reached, the gap written down, the
synopsis itself. Which words are said, where and how loudly is asked with both
stood in for, in `test_saying.py`.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx2
import psycopg
import pytest
from argus_testkit import (
    Assertion,
    Scenario,
    all_of,
    as_handed,
    calling,
    one_record_was_logged,
)
from chat_platform.slack import Slack, SlackSettings
from communication.offers import OfferFacts, the_offers_in
from communication.policy import Register
from communication.relaying import Destination, Outcome
from communication.saying import a_briefing, a_chat_destination
from communication.saying_record import saying_record_over
from conversation_contract import Report, ReportChannel
from core import to_iso, utc_now
from core.models import (
    CHAT_RESOLUTION_OFFER,
    CHAT_THREAD,
    Alert,
    IncidentStatus,
    Reference,
    a_chat_message,
    a_chat_resolution_offer,
    a_chat_withdrawal_offer,
    the_place_of,
)
from evidence_contract import ChangeEvent, ChangeKind, RevisionSource
from incident_events import (
    ChangesRetrieved,
    CommunicationFailed,
    ExecutiveSynopsisWritten,
    IncidentEvent,
    OnsetDetected,
    PostmortemWritten,
    ResolutionOffered,
    StatusChanged,
    WithdrawalOffered,
)
from incident_record.repository import events, incidents, references
from incident_record.repository.shapes import EXECUTIVE_SYNOPSIS, RECORD_SHAPES
from narration import NarrationLine, a_narration_line
from postgres import connect_from_env
from slack_sdk import WebClient

from communication_test.framework.builders import an_incident_with_a_synopsis
from communication_test.framework.slack import messages_posted_to, slack_will_throttle

# The chat platform's name, as its adapter gives it - what a reader is
# told a report came from, and what its references are filed under.
THE_CHAT_PLATFORM = "Slack"
# The on-call platform's name, as its adapter gives it.
THE_ON_CALL_PLATFORM = "PagerDuty"

A_WAR_ROOM = "C-war-room"

# Who an executive synopsis is sent to: a member, as a direct message, and a
# channel. The double takes any id as somewhere to post, as Slack takes either.
A_MEMBER = "U-some-member"
A_BOARD_CHANNEL = "C-board"

# What Slack answers a post to such an id, as the double is told to answer it.
CHANNEL_NOT_FOUND = "channel_not_found"

# Why a synopsis nobody could read reached nobody, as the timeline says it.
SYNOPSIS_UNREADABLE = "the synopsis could not be read"

# Where Argus answers, as somebody outside it would reach it. A test's own
# address rather than the configured one: a link is right or wrong regardless
# of where this run happens to be serving.
ARGUS_AT = "http://argus.example"

# What a line with no page of its own is handed over with, as the relay hands
# over every line.
NO_LINK = None

# The message a person wrote in the war room's thread, as Slack named it - what
# an offer is about, and what its button has to carry back.
SOME_PERSONS_MESSAGE = "1788999999.000001"
ANOTHER_PERSONS_MESSAGE = "1788999999.000002"

# The person who wrote, and who goes on to resolve the incident themselves.
SOME_PERSON_NAME = "some person"

SOME_REPOSITORY = "acme/shop"
SOME_REPOSITORY_ADDRESS = f"https://github.invalid/{SOME_REPOSITORY}"
# What a revision a write-up names did.
SOME_CONSEQUENCE = "made every page slow"

# The logger a line that could not be said, or changed, is logged by.
LOGGED_BY = "communication.saying"

# Nothing these tests assert reads any of these.
DONT_CARE_ALERT = Alert(service="io-shop", alert_name="HighErrorRate")
DONT_CARE_ONSET = datetime(2026, 8, 30, 10, 3, tzinfo=UTC)
DONT_CARE_MOMENT = datetime(2026, 10, 11, 12, 0, tzinfo=UTC)
DONT_CARE_PROSE = "dont care"
DONT_CARE_PERSON_ID = "some-person-id"
DONT_CARE_SAID = "rolled the flag back by hand, we're fine"
DONT_CARE_OTHER_PERSON_ID = "another-person-id"
DONT_CARE_OTHER_PERSON_NAME = "another person"
DONT_CARE_OTHER_SAID = "stop, I've got this"
DONT_CARE_TOKEN = "xoxb-dont-care"
DONT_CARE_SIGNING_SECRET = ""
DONT_CARE_ARGUS_AT = ""
# Where an offer of one kind is remembered, as the incident's references name it.
type OfferPlace = Callable[[str, str, str], Reference]


@pytest.mark.component
def test_the_first_message_becomes_the_conversation_the_incident_is_told_in(
        slack: str, a_clean_database: None) -> None:
    # An incident's thread is whatever Slack called its first message. Not
    # remembering it would leave every later line to start a conversation of
    # its own, which is a channel of loose sentences about several incidents.
    with connect_from_env() as conn:
        an_incident_id = incidents.create(conn, DONT_CARE_ALERT, at=utc_now())
        conn.commit()
        a_destination = _a_destination_pointed_at(slack)

        Scenario() \
            .given(
                calling(lambda: a_destination(an_incident_id,
                                              *_told(_the_onset_of(an_incident_id)),
                                              Register.ANNOUNCED, NO_LINK))
            ) \
            .when(lambda: _the_thread_in(conn, an_incident_id, A_WAR_ROOM)) \
            .then(_it_is_the_thread_slack_opened(slack))


@pytest.mark.component
def test_a_revision_the_incident_read_is_said_short_and_opens_its_commit(
        slack: str, a_clean_database: None) -> None:
    # Said whole in the record; forty characters in a channel read as noise.
    # Short as the postmortem says it, from the changes the incident read -
    # and, short, a name a reader cannot look up by hand, so it opens there.
    some_revision = "26f1d7e2c82ce2abff8f9b6424dc226f4f37fed2"

    with connect_from_env() as conn:
        an_incident_id = incidents.create(conn, DONT_CARE_ALERT, at=utc_now())
        events.record(conn, _a_deploy_read_on(an_incident_id, some_revision))
        conn.commit()

        Scenario() \
            .given(
                a_destination := _a_destination_pointed_at(slack)
            ) \
            .when(lambda: a_destination(an_incident_id,
                                        *_told(_a_postmortem_naming_on(an_incident_id,
                                                                       some_revision)),
                                        Register.ANNOUNCED, NO_LINK)) \
            .then(
                _that_message_marks(slack,
                                    f"<{_the_commit_address(some_revision)}|"
                                    f"{some_revision[:7]}> {SOME_CONSEQUENCE}")
            )


@pytest.mark.component
def test_an_offer_is_remembered_so_that_it_can_be_retired(
        slack: str, a_clean_database: None) -> None:
    # A button outlives the question it asked: the incident may end by another
    # channel while it is still on screen. Whatever Slack called the offer is
    # kept against the incident, so that whoever ends it can find the button
    # again and take it away.
    with connect_from_env() as conn:
        an_incident_id = incidents.create(conn, DONT_CARE_ALERT, at=utc_now())
        conn.commit()

        Scenario() \
            .given(
                a_destination := _a_destination_pointed_at(slack)
            ) \
            .when(lambda: a_destination(an_incident_id,
                                        *_told(_the_offer_on(an_incident_id)),
                                        Register.FOLLOWED, NO_LINK)) \
            .then(_the_offers_remembered_are_the_ones_slack_holds(conn, an_incident_id, slack))


@pytest.mark.component
def test_an_incident_past_resolving_takes_the_button_off_its_offer(
        slack: str, a_clean_database: None) -> None:
    # A button outlives the question it asked. Once the incident is resolved -
    # by this press, by PagerDuty, from the page - the offer says who ended it
    # and through what, and carries nothing left to press: a button that does
    # nothing when pressed reads as Argus not listening.
    with connect_from_env() as conn:
        an_incident_id = incidents.create(conn, DONT_CARE_ALERT, at=utc_now())
        conn.commit()
        a_destination = _a_destination_pointed_at(slack)

        Scenario() \
            .given(
                calling(lambda: a_destination(an_incident_id,
                                              *_told(_the_onset_of(an_incident_id)),
                                              Register.ANNOUNCED, NO_LINK)),
                calling(lambda: a_destination(an_incident_id,
                                              *_told(_the_offer_on(an_incident_id)),
                                              Register.FOLLOWED, NO_LINK))
            ) \
            .when(lambda: a_destination(an_incident_id,
                                        *_told(_resolved_by(
                                            an_incident_id,
                                            SOME_PERSON_NAME,
                                            ReportChannel.ON_CALL_PLATFORM,
                                            THE_ON_CALL_PLATFORM
                                        )),
                                        Register.ANNOUNCED, NO_LINK)) \
            .then(all_of(
                _it_landed(),
                _the_offer_now_says(slack, SOME_PERSON_NAME, "PagerDuty")
            ))


@pytest.mark.component
def test_an_offer_to_withdraw_is_remembered_as_one(
        slack: str, a_clean_database: None) -> None:
    # Remembered by what it offers, because the incident's endings retire the
    # two differently: mitigated takes a withdrawal's button away and leaves a
    # resolution's.
    with connect_from_env() as conn:
        an_incident_id = incidents.create(conn, DONT_CARE_ALERT, at=utc_now())
        conn.commit()

        Scenario() \
            .given(
                a_destination := _a_destination_pointed_at(slack)
            ) \
            .when(lambda: a_destination(an_incident_id,
                                        *_told(
                                            _the_withdrawal_offer_on(an_incident_id)),
                                        Register.FOLLOWED, NO_LINK)) \
            .then(all_of(
                _the_offers_remembered_are_the_ones_slack_holds(conn, an_incident_id, slack,
                                                                a_chat_withdrawal_offer),
                _no_offer_is_remembered(conn, an_incident_id, CHAT_RESOLUTION_OFFER)
            ))


@pytest.mark.component
def test_a_line_refused_for_good_is_written_down_on_the_incident(
        slack: str, a_clean_database: None) -> None:
    # The gap in the account, explained where the account is. Slack is where a
    # human was going to read this and the one place it cannot now be said, so
    # the timeline is what has to carry that Argus tried and was refused - and
    # which refusal it was, because a renamed channel and a revoked token need
    # different people to fix them.
    with connect_from_env() as conn:
        an_incident_id = incidents.create(conn, DONT_CARE_ALERT, at=utc_now())
        conn.commit()
        an_onset = _the_onset_of(an_incident_id)

        Scenario() \
            .given(
                a_destination := _a_destination_pointed_at(slack),
                calling(lambda: _slack_will_refuse(slack))
            ) \
            .when(lambda: a_destination(an_incident_id, *_told(an_onset),
                                        Register.ANNOUNCED, NO_LINK)) \
            .then(
                _that_failure_says(conn, an_incident_id,
                                   refusal=CHANNEL_NOT_FOUND,
                                   channel=A_WAR_ROOM,
                                   about=an_onset.kind)
            )


@pytest.mark.component
def test_a_synopsis_is_its_overview_and_a_link_to_the_whole_of_it(
        slack: str, a_clean_database: None) -> None:
    # The overview is what a notification shows before the message is opened,
    # so it is the message's line, said once. The rest of the synopsis is not
    # in the message: it is a click away, in its PDF, as the postmortem is.
    some_overview = "Checkout failed for 7m 12s after a flag change; Argus turned it off."

    with connect_from_env() as conn:
        an_incident_id = an_incident_with_a_synopsis(conn, overview=some_overview)
        its_pdf = f"{ARGUS_AT}/incidents/{an_incident_id}/synopsis.pdf"

        Scenario() \
            .given(
                a_destination := _a_briefing_pointed_at(slack, sent_to=A_MEMBER,
                                                        argus_at=ARGUS_AT)
            ) \
            .when(lambda: a_destination(an_incident_id,
                                        *_told(_the_synopsis_written_for(an_incident_id)),
                                        Register.BRIEFED, NO_LINK)) \
            .then(all_of(
                _that_message_opens_with(slack, f"Postmortem Writer: {some_overview}"),
                _that_message_says_once(slack, some_overview),
                _that_message_does_not_say(slack, "Human cost"),
                _that_message_says(slack, its_pdf)
            ))


@pytest.mark.component
def test_an_id_slack_asks_to_wait_is_sent_it_on_the_next_pass_and_nobody_twice(
        slack: str, a_clean_database: None) -> None:
    # A throttle says nothing about the message, so the line waits and comes
    # round again. Whoever already has the synopsis is not sent it a second
    # time: each id it reached is remembered against the incident.
    with connect_from_env() as conn:
        an_incident_id = an_incident_with_a_synopsis(conn)
        a_line, its_offers = _told(_the_synopsis_written_for(an_incident_id))

        Scenario() \
            .given(
                a_destination := _a_briefing_pointed_at(slack,
                                                        sent_to=f"{A_MEMBER},{A_BOARD_CHANNEL}",
                                                        argus_at=DONT_CARE_ARGUS_AT),
                calling(lambda: slack_will_throttle(slack))
            ) \
            .when(lambda: [a_destination(an_incident_id, a_line, its_offers, Register.BRIEFED,
                                         NO_LINK),
                           a_destination(an_incident_id, a_line, its_offers, Register.BRIEFED,
                                         NO_LINK)]) \
            .then(all_of(
                _the_outcomes_were([Outcome.NOT_NOW, Outcome.SAID]),
                _the_messages_in(slack, A_MEMBER, count=1),
                _the_messages_in(slack, A_BOARD_CHANNEL, count=1)
            ))


@pytest.mark.component
def test_a_synopsis_nobody_can_read_never_lands_and_is_written_down(
        slack: str, a_clean_database: None, caplog: pytest.LogCaptureFixture) -> None:
    # Raised instead, every start of the relay would end at this line, and no
    # incident's line behind it would be said again.
    with connect_from_env() as conn:
        an_incident_id = an_incident_with_a_synopsis(conn)

        Scenario() \
            .given(
                a_destination := _a_briefing_pointed_at(slack, sent_to=A_MEMBER,
                                                        argus_at=DONT_CARE_ARGUS_AT),
                calling(lambda: _its_synopsis_rewritten(conn, an_incident_id,
                                                        "cost_by_title = '{}'"))
            ) \
            .when(lambda: a_destination(an_incident_id,
                                        *_told(_the_synopsis_written_for(an_incident_id)),
                                        Register.BRIEFED, NO_LINK)) \
            .then(all_of(
                _it_will_never_land(),
                _slack_holds_nothing(slack),
                _that_failure_says(conn, an_incident_id,
                                   refusal=SYNOPSIS_UNREADABLE,
                                   channel=A_MEMBER,
                                   about=_the_synopsis_written_for(an_incident_id).kind),
                one_record_was_logged(caplog, LOGGED_BY, logging.ERROR,
                                      "synopsis will never be sent: it cannot be read")
            ))


@pytest.mark.component
def test_a_synopsis_a_newer_release_wrote_is_waited_for(
        slack: str, a_clean_database: None, caplog: pytest.LogCaptureFixture) -> None:
    # The release that knows its shape will send it, as it will say an event
    # this one cannot read.
    with connect_from_env() as conn:
        an_incident_id = an_incident_with_a_synopsis(conn)
        a_line, its_offers = _told(_the_synopsis_written_for(an_incident_id))

        Scenario() \
            .given(
                a_destination := _a_briefing_pointed_at(slack, sent_to=A_MEMBER,
                                                        argus_at=DONT_CARE_ARGUS_AT),
                calling(lambda: _its_synopsis_rewritten(
                    conn, an_incident_id,
                    f"shape = {RECORD_SHAPES.current(EXECUTIVE_SYNOPSIS) + 1}"))
            ) \
            .when(lambda: [a_destination(an_incident_id, a_line, its_offers,
                                         Register.BRIEFED, NO_LINK)]) \
            .then(all_of(
                _the_outcomes_were([Outcome.NOT_NOW]),
                _slack_holds_nothing(slack),
                one_record_was_logged(caplog, LOGGED_BY, logging.ERROR,
                                      "synopsis waiting: it was written by a newer release")
            ))


def _its_synopsis_rewritten(conn: psycopg.Connection,
                            incident_id: str,
                            assignment: str) -> None:
    """The incident's synopsis with one column set by hand, and committed -
    standing in for a row a newer release or a step gone wrong left behind."""
    conn.execute(f"UPDATE executive_synopsis SET {assignment} WHERE incident_id = %s",
                 (incident_id,))
    conn.commit()


def _told(event: IncidentEvent) -> tuple[NarrationLine, OfferFacts]:
    """An event as the relay hands it to a destination: its line, and what it
    does to the thread's offers."""
    return a_narration_line(event), the_offers_in(event)


def _a_destination_pointed_at(base_url: str, channel: str = A_WAR_ROOM) -> Destination:
    return a_chat_destination(saying_record_over(connect_from_env), channel=channel,
                              chat=_slack_at(base_url))


def _a_briefing_pointed_at(base_url: str, sent_to: str, argus_at: str) -> Destination:
    return a_briefing(saying_record_over(connect_from_env), sent_to=sent_to,
                      chat=_slack_at(base_url), argus_at=argus_at)


def _the_synopsis_written_for(incident_id: str) -> IncidentEvent:
    return ExecutiveSynopsisWritten(incident_id=incident_id)


def _the_onset_of(incident_id: str) -> IncidentEvent:
    return OnsetDetected(incident_id=incident_id, onset=to_iso(DONT_CARE_ONSET))


def _the_offer_on(incident_id: str) -> IncidentEvent:
    return ResolutionOffered(
        incident_id=incident_id,
        message=a_chat_message(THE_CHAT_PLATFORM, A_WAR_ROOM, SOME_PERSONS_MESSAGE),
        person_id=DONT_CARE_PERSON_ID,
        person_name=SOME_PERSON_NAME,
        said=DONT_CARE_SAID
    )


def _resolved_by(incident_id: str,
                 by: str,
                 through: ReportChannel,
                 platform: str) -> IncidentEvent:
    return StatusChanged(incident_id=incident_id,
                         to_status=IncidentStatus.RESOLVED,
                         reported=Report(by=by, channel=through, platform=platform))


def _the_withdrawal_offer_on(incident_id: str) -> IncidentEvent:
    """An offer to stand down, about a different message than `_the_offer_on`'s,
    so that an incident can hold both."""
    return WithdrawalOffered(
        incident_id=incident_id,
        message=a_chat_message(THE_CHAT_PLATFORM, A_WAR_ROOM, ANOTHER_PERSONS_MESSAGE),
        person_id=DONT_CARE_OTHER_PERSON_ID,
        person_name=DONT_CARE_OTHER_PERSON_NAME,
        said=DONT_CARE_OTHER_SAID
    )


def _the_commit_address(revision: str) -> str:
    """Where `revision` opens, in the repository the service's source is kept in."""
    return f"{SOME_REPOSITORY_ADDRESS}/commit/{revision}"


def _a_deploy_read_on(incident_id: str, revision: str) -> IncidentEvent:
    """A deploy of `revision` read, which can be opened where its repository is."""
    return ChangesRetrieved(
        incident_id=incident_id,
        window_start=to_iso(DONT_CARE_MOMENT),
        window_end=to_iso(DONT_CARE_MOMENT + timedelta(minutes=5)),
        changes=[ChangeEvent(kind=ChangeKind.DEPLOY, occurred_at=to_iso(DONT_CARE_MOMENT),
                             reference=revision, summary=DONT_CARE_PROSE,
                             revision_source=RevisionSource(
                                 repository=SOME_REPOSITORY,
                                 repository_address=SOME_REPOSITORY_ADDRESS,
                                 revision_address=_the_commit_address(revision)))])


def _a_postmortem_naming_on(incident_id: str, revision: str) -> IncidentEvent:
    """A write-up whose cause - the part its line marks - names `revision`."""
    some_cause = f"[{revision}] {SOME_CONSEQUENCE}"
    return PostmortemWritten(incident_id=incident_id,
                             executive_summary=some_cause,
                             cause_in_plain_words=some_cause)


def _slack_will_refuse(base_url: str) -> None:
    """Queues the refusal the next post is met with."""
    httpx2.post(f"{base_url}/double-control/seed",
                json={"error": CHANNEL_NOT_FOUND}).raise_for_status()


def _it_landed() -> Assertion[Outcome]:
    def assertion(outcome: Outcome) -> bool:
        if outcome is not Outcome.SAID:
            raise AssertionError(
                f"Expected the line to have landed, it reported [{outcome}]."
            )

        return True

    return assertion


def _it_will_never_land() -> Assertion[Outcome]:
    """A refusal about the message itself, which the next pass would meet too.

    The relay reads this as "pass over it": the line is lost and said so on the
    timeline, and holding the place for it would lose every line behind it too.
    """
    def assertion(outcome: Outcome) -> bool:
        if outcome is not Outcome.NEVER:
            raise AssertionError(
                f"Expected the line never to land, it reported [{outcome}]."
            )

        return True

    return assertion


def _the_outcomes_were(expected: list[Outcome]) -> Assertion[list[Outcome]]:
    def assertion(outcomes: list[Outcome]) -> bool:
        if outcomes != expected:
            raise AssertionError(f"Expected the passes to report {expected}, got {outcomes}.")

        return True

    return assertion


def _slack_holds_nothing(base_url: str) -> Assertion[Any]:
    def assertion(_: Any) -> bool:
        held = messages_posted_to(base_url)
        if held:
            raise AssertionError(f"Expected nothing said, Slack holds {held}")

        return True

    return assertion


def _that_message_says(base_url: str, words: str) -> Assertion[Any]:
    def assertion(_: Any) -> bool:
        said = messages_posted_to(base_url)[-1]["text"]
        if words not in said:
            raise AssertionError(f"Expected [{words}] said in [{said}].")

        return True

    return assertion


def _that_message_marks(base_url: str, word: str) -> Assertion[Any]:
    def assertion(_: Any) -> bool:
        said = messages_posted_to(base_url)[-1]["text"]
        if f"*{word}*" not in said:
            raise AssertionError(f"Expected [*{word}*] marked in [{said}].")

        return True

    return assertion


def _that_message_opens_with(base_url: str, words: str) -> Assertion[Any]:
    def assertion(_: Any) -> bool:
        said = messages_posted_to(base_url)[-1]["text"]
        if not said.startswith(words):
            raise AssertionError(f"Expected [{said}] to open with [{words}].")

        return True

    return assertion


def _that_message_does_not_say(base_url: str, words: str) -> Assertion[Any]:
    def assertion(_: Any) -> bool:
        said = messages_posted_to(base_url)[-1]["text"]
        if words in said:
            raise AssertionError(f"Expected nothing of [{words}] said in [{said}].")

        return True

    return assertion


def _that_message_says_once(base_url: str, words: str) -> Assertion[Any]:
    def assertion(_: Any) -> bool:
        said = messages_posted_to(base_url)[-1]["text"]
        times = said.count(words)
        if times != 1:
            raise AssertionError(f"Expected [{words}] said once, it was said {times} times "
                                 f"in [{said}].")

        return True

    return assertion


def _it_is_the_thread_slack_opened(base_url: str) -> Assertion[str | None]:
    def assertion(remembered: str | None) -> bool:
        held = messages_posted_to(base_url)
        if not held:
            raise AssertionError("Expected a message in Slack to compare the thread against.")

        if remembered != held[0]["ts"]:
            raise AssertionError(
                f"Expected the incident to be in thread [{held[0]['ts']}], "
                f"it is in [{remembered}]."
            )

        return True

    return assertion


def _the_offers_remembered_are_the_ones_slack_holds(
        conn: psycopg.Connection,
        incident_id: str,
        base_url: str,
        an_offer: OfferPlace = a_chat_resolution_offer) -> Assertion[Any]:
    """Every offer of `an_offer`'s kind the incident remembers, against every
    message Slack holds.

    Compared whole rather than counted, because the claim is that the offer can
    be found again: a reference to the wrong message is one the ending would
    rewrite, and that message is somebody else's line.
    """
    def assertion(_: Any) -> bool:
        held = [an_offer(THE_CHAT_PLATFORM, message["channel"], message["ts"])
                for message in messages_posted_to(base_url)]
        kind = held[0].kind if held else "nothing posted"
        remembered = references.get_values_for(conn, incident_id, kind)
        if remembered != [offer.value for offer in held]:
            raise AssertionError(
                f"Expected the offers {held} remembered, got {remembered}."
            )

        return True

    return assertion


def _no_offer_is_remembered(conn: psycopg.Connection,
                            incident_id: str,
                            kind: str = CHAT_RESOLUTION_OFFER) -> Assertion[Any]:
    def assertion(_: Any) -> bool:
        remembered = references.get_values_for(conn, incident_id, kind)
        if remembered:
            raise AssertionError(f"Expected no offer remembered as [{kind}], got {remembered}.")

        return True

    return assertion


def _the_offer_now_says(base_url: str, *words: str, at: int = 1) -> Assertion[Any]:
    """The offer - by default the second message, after the one that opened
    the thread - rewritten to name how the incident ended, with nothing left to
    press."""
    def assertion(_: Any) -> bool:
        offer = messages_posted_to(base_url)[at]
        if not offer["updated"] or offer["blocks"]:
            raise AssertionError(
                f"Expected the offer rewritten with no blocks, it reads {offer}."
            )

        missing = [word for word in words if word not in offer["text"]]
        if missing:
            raise AssertionError(f"Expected {missing} in [{offer['text']}].")

        return True

    return assertion


def _the_thread_in(conn: psycopg.Connection, incident_id: str, channel: str) -> str | None:
    """The thread the incident is told in in this channel, as Slack named its
    first message, or `None`."""
    for value in references.get_values_for(conn, incident_id, CHAT_THREAD):
        in_channel, message = the_place_of(value)

        if in_channel == channel:
            return message

    return None


def _the_failures_on(conn: psycopg.Connection,
                     incident_id: str) -> list[CommunicationFailed]:
    """Every line this incident's timeline says could not be said."""
    return [written for written in events.get_by_incident(conn, incident_id)
            if isinstance(written, CommunicationFailed)]


def _that_failure_says(conn: psycopg.Connection,
                       incident_id: str,
                       refusal: str,
                       channel: str,
                       about: str) -> Assertion[Any]:
    """The gap explained: which line was lost, where it was going, and why.

    All three together, because each alone leaves the reader guessing. Without
    the channel nobody knows which destination went quiet, without the refusal
    nobody knows whether to fix the token or the channel, and without the line
    it was about the timeline says only that something went unsaid.
    """
    def assertion(_: Any) -> bool:
        written = _the_failures_on(conn, incident_id)
        if not written:
            raise AssertionError("Expected a failure on the timeline, there is none.")

        said = written[0]
        if (said.refusal, said.channel, said.about_kind) != (refusal, channel, about):
            raise AssertionError(
                f"Expected [{refusal}] in [{channel}] about [{about}], got "
                f"[{said.refusal}] in [{said.channel}] about [{said.about_kind}]."
            )

        return True

    return assertion


def _the_messages_in(base_url: str, channel: str, count: int) -> Assertion[Any]:
    """How many messages one channel is holding, and only that channel.

    Counted per channel rather than in total, because the claim is about where
    lines went: two messages in the right place and two in the wrong one add
    up to the same total as four correct ones.
    """
    def assertion(_: Any) -> bool:
        held = [
            message for message in messages_posted_to(base_url)
            if message["channel"] == channel
        ]
        if len(held) != count:
            raise AssertionError(
                f"Expected {count} message(s) in [{channel}], got {len(held)}: {held}"
            )

        return True

    return assertion


def _slack_at(base_url: str) -> Slack:
    """The chat platform's adapter, aimed at `base_url` as the relay's process
    would aim it.

    A token because a workspace without one builds no platform, and an empty
    signing secret because nothing here reads a delivery.
    """
    return Slack(
        as_handed(SlackSettings)(slack_bot_token=DONT_CARE_TOKEN, slack_base_url=base_url),
        signing_secret=DONT_CARE_SIGNING_SECRET,
        client_of=WebClient,
        clock=utc_now
    )

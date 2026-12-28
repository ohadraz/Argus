"""Slack as a projection of the event log, rather than calls inside the walk.

The relay follows what was published and says it somewhere a human is: it reads
from the place it got to last time, says what it finds in the order it
happened, and moves its place on behind itself. Nothing in the walk calls it,
which is exactly the point - a step is reported because it was published, not
because somebody remembered to report it.

The log and the place are seams, not a database: what is decided here is what
gets said and in what order, and a test about that has no business waiting for
a container. Where those seams reach postgres is `incident_record`', and the component
test of this module is what says the wiring is real.

Delivery is at-least-once. A line said twice is a nuisance; a line nobody ever
says is the failure this exists to prevent, so the place only ever moves past a
line that landed - or past one nobody was ever going to be told about. The
nuisance is bounded: a line the relay cannot move past is tried again on every
look, and what the platform answered that it took is not posted again.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Sequence
from typing import Any, Protocol
from unittest.mock import Mock, call, create_autospec

import pytest
from argus_testkit import (
    Assertion,
    Scenario,
    all_of,
    attempting,
    calling,
    one_record_was_logged,
)
from chat_platform import ChatPlatformWrites, Line, Link, Posted
from communication.offers import OfferFacts, the_offers_in
from communication.policy import Register
from communication.relaying import Destination, Outcome, Relay
from core import new_id
from core.stored import Unreadable
from core.telemetry import ARGUS_INCIDENT_ID
from incident_events import (
    IncidentEvent,
    RetrievalRequested,
    UnreadableEvent,
)
from incident_record import Place
from incident_record.repository import events
from investigation_contract import RetrievalChannel
from narration import NarrationLine, a_narration_line
from postgres import StoreUnavailable

from communication_test.framework.assertions import (
    it_said_nothing,
    it_said_something,
    the_lines_said_were,
)
from communication_test.framework.builders import (
    ADestination,
    a_destination_that_cannot_say_more_now,
    a_destination_that_takes_everything,
    a_destination_that_will_never_say_more,
    a_relay_saying_everything_to,
    three_steps_of,
)

AN_INCIDENT = new_id()
# What stopped a row being read, as the log hands it over.
SOME_REASON = "some reason the row cannot be read"
A_ROW_NOBODY_CAN_READ = Unreadable(why=SOME_REASON, newer=False)
A_ROW_A_NEWER_RELEASE_WROTE = Unreadable(why=SOME_REASON, newer=True)
# Where the row each of those stands in for sits: second in the log.
ITS_PLACE = 2
# The relay knows of no page that holds more than a line does, and says so.
NO_LINK = None
# What the platform called a message it took, and why it asked for one to wait.
SOME_MESSAGE = "some message"
SOME_THROTTLE = "some throttle"
SOME_CHANNEL = "some-channel"


@pytest.mark.unit
def test_everything_since_the_place_is_said_in_order() -> None:
    # The order is the account: an incident whose mitigation is read before the
    # onset that prompted it is a different story from the one that happened.
    a_destination = a_destination_that_takes_everything()

    Scenario() \
        .given(
            the_place := _a_place_at(0),
            a_relay := a_relay_saying_everything_to(
                a_destination, place=the_place,
                backlog=_a_log_holding(three_steps_of(AN_INCIDENT)))
        ) \
        .when(lambda: a_relay.say_what_is_new()) \
        .then(all_of(
            it_said_something(),
            the_lines_said_were(a_destination, ["onset-detected",
                                                "action-taken",
                                                "status-changed"]),
            _they_were_all_about(a_destination, AN_INCIDENT)
        ))


@pytest.mark.unit
def test_a_line_already_behind_the_place_is_not_said_again() -> None:
    # The place is all a relay just started knows. Reading from the beginning
    # every time would say an incident over from the top on every pass, which
    # is the failure that makes people mute a channel.
    a_destination = a_destination_that_takes_everything()
    the_first_two = 2

    Scenario() \
        .given(
            the_place := _a_place_at(the_first_two),
            a_relay := a_relay_saying_everything_to(
                a_destination, place=the_place,
                backlog=_a_log_holding(three_steps_of(AN_INCIDENT)))
        ) \
        .when(lambda: a_relay.say_what_is_new()) \
        .then(all_of(
            it_said_something(),
            the_lines_said_were(a_destination, ["status-changed"])
        ))


@pytest.mark.unit
def test_the_place_moves_to_the_last_line_that_landed() -> None:
    # Behind each line rather than after the batch: a relay killed mid-pass
    # carries on from the last thing anybody actually saw.
    a_destination = a_destination_that_takes_everything()

    Scenario() \
        .given(
            the_place := _a_place_at(0),
            a_relay := a_relay_saying_everything_to(
                a_destination, place=the_place,
                backlog=_a_log_holding(three_steps_of(AN_INCIDENT)))
        ) \
        .when(lambda: a_relay.say_what_is_new()) \
        .then(_the_place_is_now(the_place, 3))


@pytest.mark.unit
def test_a_line_that_could_not_be_said_now_stops_the_batch_where_it_is() -> None:
    # Slack throttled it, or was not there at all. Neither says anything about
    # the line, so the place must not move past it - and the lines behind it
    # wait, because saying them now would tell the story with its middle
    # missing and never fill the gap in.
    a_destination = a_destination_that_cannot_say_more_now(1)

    Scenario() \
        .given(
            the_place := _a_place_at(0),
            a_relay := a_relay_saying_everything_to(
                a_destination, place=the_place,
                backlog=_a_log_holding(three_steps_of(AN_INCIDENT)))
        ) \
        .when(lambda: a_relay.say_what_is_new()) \
        .then(all_of(
            it_said_something(),
            the_lines_said_were(a_destination, ["onset-detected"]),
            _the_place_is_now(the_place, 1)
        ))


@pytest.mark.unit
def test_a_line_that_will_never_be_said_is_passed_over_rather_than_waited_on() -> None:
    # A renamed channel, a revoked token: as true on the next pass as on this
    # one. The line is lost and the destination writes that down where it will
    # be seen; holding the place for it would lose every line behind it too,
    # for as long as the workspace stays the way it is.
    a_destination = a_destination_that_will_never_say_more(1)

    Scenario() \
        .given(
            the_place := _a_place_at(0),
            a_relay := a_relay_saying_everything_to(
                a_destination, place=the_place,
                backlog=_a_log_holding(three_steps_of(AN_INCIDENT)))
        ) \
        .when(lambda: a_relay.say_what_is_new()) \
        .then(all_of(
            it_said_something(),
            the_lines_said_were(a_destination, ["onset-detected"]),
            _the_place_is_now(the_place, 3)
        ))


@pytest.mark.unit
def test_a_look_with_nothing_new_says_nothing_and_stays_where_it_is() -> None:
    # The state the relay is in almost all the time: caught up, with nothing to
    # add. Nothing is not an error and not a reason to start again.
    a_destination = a_destination_that_takes_everything()
    the_end_of_the_log = 3

    Scenario() \
        .given(
            the_place := _a_place_at(the_end_of_the_log),
            a_relay := a_relay_saying_everything_to(
                a_destination, place=the_place,
                backlog=_a_log_holding(three_steps_of(AN_INCIDENT)))
        ) \
        .when(lambda: a_relay.say_what_is_new()) \
        .then(all_of(
            it_said_nothing(),
            the_lines_said_were(a_destination, []),
            _the_place_is_now(the_place, the_end_of_the_log)
        ))


@pytest.mark.unit
def test_a_line_nobody_needs_to_hear_is_not_said() -> None:
    # The policy's decision, honoured here. Everything is published and
    # everything is on the dashboard; what reaches a person is what it found,
    # changed or concluded, not the reading it did to get there.
    a_destination = a_destination_that_takes_everything()

    Scenario() \
        .given(
            the_place := _a_place_at(0),
            a_relay := a_relay_saying_everything_to(
                a_destination, place=the_place,
                backlog=_a_log_holding(_three_steps_with_a_look_between(AN_INCIDENT)))
        ) \
        .when(lambda: a_relay.say_what_is_new()) \
        .then(all_of(
            it_said_something(),
            the_lines_said_were(a_destination, ["onset-detected",
                                                "action-taken",
                                                "status-changed"])
        ))


@pytest.mark.unit
def test_the_place_moves_past_a_line_nobody_needs_to_hear() -> None:
    # Skipped, not held. A relay whose place stopped at the first retrieval
    # would sit there forever, re-reading a line it is never going to say and
    # never reaching the ones it would.
    a_destination = a_destination_that_takes_everything()
    the_whole_log = 4

    Scenario() \
        .given(
            the_place := _a_place_at(0),
            a_relay := a_relay_saying_everything_to(
                a_destination, place=the_place,
                backlog=_a_log_holding(_three_steps_with_a_look_between(AN_INCIDENT)))
        ) \
        .when(lambda: a_relay.say_what_is_new()) \
        .then(_the_place_is_now(the_place, the_whole_log))


@pytest.mark.unit
def test_how_loudly_each_line_is_said_travels_with_it() -> None:
    # The register is the policy's, and the destination's job is to translate
    # it - a thread reply or a channel message in Slack. A relay that decided
    # that itself would have put Slack's furniture in the one place that is
    # meant to outlast the choice of destination.
    a_destination = a_destination_that_takes_everything()

    Scenario() \
        .given(
            the_place := _a_place_at(0),
            a_relay := a_relay_saying_everything_to(
                a_destination, place=the_place,
                backlog=_a_log_holding(three_steps_of(AN_INCIDENT)))
        ) \
        .when(lambda: a_relay.say_what_is_new()) \
        .then(_they_were_said(a_destination, [Register.FOLLOWED,
                                              Register.FOLLOWED,
                                              Register.ANNOUNCED]))


@pytest.mark.unit
def test_the_words_said_are_the_ones_the_dashboard_shows() -> None:
    # One account, rendered once. A relay that wrote its own sentences would be
    # a second narrator, and the day the two disagreed there would be no way to
    # tell which of them had it right.
    a_destination = a_destination_that_takes_everything()
    the_steps = three_steps_of(AN_INCIDENT)

    Scenario() \
        .given(
            the_place := _a_place_at(0),
            a_relay := a_relay_saying_everything_to(
                a_destination, place=the_place,
                backlog=_a_log_holding(the_steps))
        ) \
        .when(lambda: a_relay.say_what_is_new()) \
        .then(_they_read_as_the_narration_of(a_destination, the_steps))


@pytest.mark.unit
def test_each_line_is_handed_what_its_event_offers() -> None:
    # A thread's buttons are a fact about the thread rather than the account,
    # so the narration says nothing of them: what an event posts or takes away
    # is worked out from the event here, and handed over beside its line. The
    # ending among these takes both kinds of offer away.
    a_destination = create_autospec(Destination, instance=True)
    a_destination.return_value = Outcome.SAID
    onset, action, ending = the_steps = three_steps_of(AN_INCIDENT)

    Scenario() \
        .given(
            the_place := _a_place_at(0),
            a_relay := a_relay_saying_everything_to(
                a_destination, place=the_place,
                backlog=_a_log_holding(the_steps))
        ) \
        .when(lambda: a_relay.say_what_is_new()) \
        .then(_it_was_told(a_destination, [
            call(AN_INCIDENT, a_narration_line(onset), the_offers_in(onset),
                 Register.FOLLOWED, NO_LINK),
            call(AN_INCIDENT, a_narration_line(action), the_offers_in(action),
                 Register.FOLLOWED, NO_LINK),
            call(AN_INCIDENT, a_narration_line(ending), the_offers_in(ending),
                 Register.ANNOUNCED, NO_LINK)
        ]))


@pytest.mark.unit
def test_the_log_is_asked_for_no_more_than_one_batch() -> None:
    # A relay an hour behind catches up a batch at a time rather than reading
    # an hour of events into memory, and what it does not reach this time it
    # reaches next time.
    a_destination = a_destination_that_takes_everything()
    room_for_two = 2

    Scenario() \
        .given(
            the_log := _a_log_holding(three_steps_of(AN_INCIDENT)),
            a_relay := a_relay_saying_everything_to(a_destination, backlog=the_log,
                                                    place=_a_place_at(0)),
            calling(lambda: a_relay.say_what_is_new(batch=room_for_two))
        ) \
        .when(lambda: the_log.asked_for) \
        .then(_it_asked_for(room_for_two))


@pytest.mark.unit
def test_a_relay_held_where_it_is_is_logged_as_a_warning(
    caplog: pytest.LogCaptureFixture
) -> None:
    # Nothing is lost, but nothing more is said either until Slack answers, so
    # an account that went quiet mid-incident has this line to explain it. And it
    # is no look that said something: the next would be made at once, and every one
    # after it, at a platform that has just asked to be left alone.
    a_destination = a_destination_that_cannot_say_more_now(0)
    the_first_line = 1

    Scenario() \
        .given(
            the_place := _a_place_at(0),
            a_relay := a_relay_saying_everything_to(
                a_destination, place=the_place,
                backlog=_a_log_holding(three_steps_of(AN_INCIDENT)))
        ) \
        .when(lambda: a_relay.say_what_is_new()) \
        .then(all_of(
            it_said_nothing(),
            one_record_was_logged(caplog, "communication.relaying", logging.WARNING,
                                  "relay paused",
                                  values={ARGUS_INCIDENT_ID: AN_INCIDENT,
                                          "seq": the_first_line})
        ))


@pytest.mark.unit
def test_an_event_nobody_can_read_is_passed_over_and_the_lines_behind_it_said(
    caplog: pytest.LogCaptureFixture
) -> None:
    # No pass will read it, so waiting for it would silence every line behind
    # it for good. Said as an error, because a line is lost.
    a_destination = a_destination_that_takes_everything()
    onset, action, ending = three_steps_of(AN_INCIDENT)
    the_whole_log = 4

    Scenario() \
        .given(
            the_place := _a_place_at(0),
            a_relay := a_relay_saying_everything_to(
                a_destination, place=the_place,
                backlog=_a_log_holding([onset, A_ROW_NOBODY_CAN_READ, action, ending]))
        ) \
        .when(lambda: a_relay.say_what_is_new()) \
        .then(all_of(
            it_said_something(),
            the_lines_said_were(a_destination, ["onset-detected",
                                                "action-taken",
                                                "status-changed"]),
            _the_place_is_now(the_place, the_whole_log),
            one_record_was_logged(caplog, "communication.relaying", logging.ERROR,
                                  "relay passed over an event it cannot read",
                                  {ARGUS_INCIDENT_ID: AN_INCIDENT, "seq": ITS_PLACE,
                                   "why": SOME_REASON})
        ))


@pytest.mark.unit
def test_an_event_a_newer_release_wrote_stops_the_batch_where_it_is(
    caplog: pytest.LogCaptureFixture
) -> None:
    # The release that knows it will say it, so nothing is lost by waiting -
    # and the lines behind it wait too, as they do behind a line not said now,
    # rather than tell the story with its middle missing.
    a_destination = a_destination_that_takes_everything()
    onset, action, ending = three_steps_of(AN_INCIDENT)

    Scenario() \
        .given(
            the_place := _a_place_at(0),
            a_relay := a_relay_saying_everything_to(
                a_destination, place=the_place,
                backlog=_a_log_holding([onset, A_ROW_A_NEWER_RELEASE_WROTE, action, ending]))
        ) \
        .when(lambda: a_relay.say_what_is_new()) \
        .then(all_of(
            it_said_something(),
            the_lines_said_were(a_destination, ["onset-detected"]),
            _the_place_is_now(the_place, ITS_PLACE - 1),
            one_record_was_logged(caplog, "communication.relaying", logging.ERROR,
                                  "relay waiting: an event was written by a newer release",
                                  {ARGUS_INCIDENT_ID: AN_INCIDENT, "seq": ITS_PLACE,
                                   "why": SOME_REASON})
        ))


@pytest.mark.unit
def test_two_lines_with_the_same_words_are_both_posted() -> None:
    # An incident may move to a status, leave it and come back, and be told the
    # same of itself each time. Known by its words, the second would be taken
    # for the first tried again, and nobody would hear it.
    a_chat = _a_chat_that_answers([Posted(SOME_MESSAGE), Posted(SOME_MESSAGE)])
    dont_care_record = create_autospec(KeepsAMessage, instance=True)
    the_same_step = three_steps_of(AN_INCIDENT)[0]

    Scenario() \
        .given(
            the_place := _a_place_at(0),
            a_relay := Relay(backlog=_a_log_holding([the_same_step, the_same_step]),
                             place=the_place, chat=a_chat,
                             saying_through=_a_destination_that_posts_and_then(dont_care_record))
        ) \
        .when(lambda: a_relay.say_what_is_new()) \
        .then(all_of(
            it_said_something(),
            _the_chat_was_posted_to(a_chat, times=2)
        ))


@pytest.mark.unit
def test_a_post_told_to_wait_is_made_again_on_the_next_look() -> None:
    # Nobody has read it. What is remembered of a line is where it landed, and
    # this one landed nowhere.
    a_chat = _a_chat_that_answers([Posted(None, SOME_THROTTLE, worth_another_go=True),
                                   Posted(SOME_MESSAGE)])
    dont_care_record = create_autospec(KeepsAMessage, instance=True)
    one_step = three_steps_of(AN_INCIDENT)[:1]

    Scenario() \
        .given(
            the_place := _a_place_at(0),
            a_relay := Relay(backlog=_a_log_holding(one_step), place=the_place, chat=a_chat,
                             saying_through=_a_destination_that_posts_and_then(dont_care_record)),
            calling(lambda: a_relay.say_what_is_new())
        ) \
        .when(lambda: a_relay.say_what_is_new()) \
        .then(all_of(
            it_said_something(),
            _the_chat_was_posted_to(a_chat, times=2),
            _the_place_is_now(the_place, 1)
        ))


@pytest.mark.unit
def test_a_line_posted_and_not_kept_is_finished_on_the_next_look_and_posted_once() -> None:
    # The platform took the message and the record refused what was to be
    # written about it: the thread, the offer. The next look owes the record
    # that same message, and owes the channel nothing.
    a_chat = _a_chat_that_answers([Posted(SOME_MESSAGE), Posted("another message")])
    a_record = create_autospec(KeepsAMessage, instance=True,
                               side_effect=[_the_database_failing(), None])
    one_step = three_steps_of(AN_INCIDENT)[:1]

    Scenario() \
        .given(
            the_place := _a_place_at(0),
            a_relay := Relay(backlog=_a_log_holding(one_step), place=the_place, chat=a_chat,
                             saying_through=_a_destination_that_posts_and_then(a_record)),
            calling(attempting(lambda: a_relay.say_what_is_new()))
        ) \
        .when(lambda: a_relay.say_what_is_new()) \
        .then(all_of(
            it_said_something(),
            _the_chat_was_posted_to(a_chat, times=1),
            _it_was_told(a_record, [call(SOME_MESSAGE), call(SOME_MESSAGE)]),
            _the_place_is_now(the_place, 1)
        ))


@pytest.mark.unit
def test_a_line_refused_for_good_is_given_up_on_once_though_the_place_would_not_move() -> None:
    # Giving a line up writes a gap on the incident's timeline. Given up again
    # on every look, for as long as the place will not move, it would fill the
    # timeline with one line's gap.
    a_destination = create_autospec(Destination, instance=True, return_value=Outcome.NEVER)
    the_log = _a_log_holding(three_steps_of(AN_INCIDENT)[:1])

    Scenario() \
        .given(
            a_place := _a_place_that_moves_only_on_a_second_try(),
            a_relay := a_relay_saying_everything_to(a_destination, backlog=the_log,
                                                    place=a_place),
            calling(attempting(lambda: a_relay.say_what_is_new()))
        ) \
        .when(lambda: a_relay.say_what_is_new()) \
        .then(all_of(
            _it_was_told_of(a_destination, lines=1),
            _it_was_told(a_place.move_to, [call(1), call(1)])
        ))


class KeepsAMessage(Protocol):
    """What a destination writes about a message once the platform took it."""

    def __call__(self, message: str, /) -> None: ...


class _ALog:
    """The log, holding what was published and handing back what follows.

    The same arithmetic the repository does - everything after a place, oldest
    first, capped - so that a test can put the relay anywhere in a log without
    a database to put events into. A row that could not be read sits in its
    place as what stopped it, as the repository hands it over - every such row
    here being `AN_INCIDENT`'s.
    """

    def __init__(self, published: Sequence[IncidentEvent | Unreadable]) -> None:
        self._recorded = [
            UnreadableEvent(seq=place, incident_id=AN_INCIDENT, unreadable=entry)
            if isinstance(entry, Unreadable)
            else events.RecordedEvent(seq=place, event=entry)
            for place, entry in enumerate(published, start=1)
        ]
        self.asked_for: int | None = None

    def __call__(self,
                 since: int,
                 batch: int, /) -> list[events.RecordedEvent | UnreadableEvent]:
        self.asked_for = batch
        following = [entry for entry in self._recorded if entry.seq > since]

        return following[:batch]


class _APlace:
    """Where a reader got to, remembered for as long as the test runs."""

    def __init__(self, at: int) -> None:
        self._at = at

    def where(self) -> int:
        return self._at

    def move_to(self, seq: int, /) -> None:
        self._at = seq


def _a_log_holding(published: Sequence[IncidentEvent | Unreadable]) -> _ALog:
    return _ALog(published)


def _a_place_at(seq: int) -> _APlace:
    return _APlace(seq)


def _a_place_that_moves_only_on_a_second_try() -> Mock:
    """At the beginning of the log, and refusing to leave it once."""
    place: Mock = create_autospec(Place, instance=True)
    place.where.return_value = 0
    place.move_to.side_effect = [_the_database_failing(), None]

    return place


def _the_database_failing() -> StoreUnavailable:
    return StoreUnavailable("the database could not be reached", sqlstate=None)


def _a_chat_that_answers(answers: list[Posted]) -> Mock:
    """A chat platform that answers each post with the next of `answers`."""
    chat: Mock = create_autospec(ChatPlatformWrites, instance=True)
    chat.post.side_effect = answers

    return chat


def _a_destination_that_posts_and_then(
        keep: KeepsAMessage) -> Callable[[ChatPlatformWrites], Destination]:
    """How to build a destination that posts each line to one channel and hands
    `keep` what the platform called the message, as a real one keeps a thread -
    or answers that the line is to wait, where the platform took none."""
    def over(chat: ChatPlatformWrites) -> Destination:
        def say(incident_id: str,
                line: NarrationLine,
                offers: OfferFacts,
                register: Register,
                link: Link | None, /) -> Outcome:
            posted = chat.post(SOME_CHANNEL, Line(who=line.who, text=line.text),
                               thread=None, offer=None)

            if posted.message is None:
                return Outcome.NOT_NOW

            keep(posted.message)

            return Outcome.SAID

        return say

    return over


def _three_steps_with_a_look_between(incident_id: str) -> list[IncidentEvent]:
    """The same three, with a retrieval in the middle that nobody hears."""
    onset, action, ending = three_steps_of(incident_id)

    return [
        onset,
        RetrievalRequested(
            incident_id=incident_id,
            channel=RetrievalChannel.LOGS,
            window_start="2026-08-30T10:02:00Z",
            window_end="2026-08-30T10:12:00Z"
        ),
        action,
        ending
    ]


def _it_asked_for(expected: int) -> Assertion[int | None]:
    def assertion(batch: int | None) -> bool:
        if batch != expected:
            raise AssertionError(
                f"Expected the log to be asked for {expected} at a time, "
                f"it was asked for {batch}."
            )

        return True

    return assertion


def _the_place_is_now(place: _APlace, expected: int) -> Assertion[object]:
    def assertion(_: object) -> bool:
        if place.where() != expected:
            raise AssertionError(
                f"Expected the place to be {expected}, it is {place.where()}."
            )

        return True

    return assertion


def _they_were_said(destination: ADestination, expected: list[Register]) -> Assertion[object]:
    def assertion(_: object) -> bool:
        registers = [register for _, _, register in destination.told]
        if registers != expected:
            raise AssertionError(
                f"Expected them said {expected}, they were said {registers}."
            )

        return True

    return assertion


def _they_were_all_about(destination: ADestination, expected: str) -> Assertion[object]:
    def assertion(_: object) -> bool:
        about = {incident_id for incident_id, _, _ in destination.told}
        if about != {expected}:
            raise AssertionError(
                f"Expected every line to be about [{expected}], got {about}."
            )

        return True

    return assertion


def _they_read_as_the_narration_of(destination: ADestination,
                                   published: list[IncidentEvent]) -> Assertion[object]:
    def assertion(_: object) -> bool:
        said = [line.text for _, line, _ in destination.told]
        the_narration = [a_narration_line(event).text for event in published]
        if said != the_narration:
            raise AssertionError(
                f"Expected the narration's own words {the_narration}, got {said}."
            )

        return True

    return assertion


def _the_chat_was_posted_to(chat: Mock, times: int) -> Assertion[object]:
    def assertion(_: object) -> bool:
        if chat.post.call_count != times:
            raise AssertionError(
                f"Expected [{times}] posts to the chat platform, got [{chat.post.call_count}]: "
                f"{chat.post.call_args_list}"
            )

        return True

    return assertion


def _it_was_told_of(destination: Mock, lines: int) -> Assertion[object]:
    def assertion(_: object) -> bool:
        if destination.call_count != lines:
            raise AssertionError(
                f"Expected the destination told of [{lines}] line(s), it was told of "
                f"[{destination.call_count}]."
            )

        return True

    return assertion


def _it_was_told(told: Any, expected: Sequence[object]) -> Assertion[object]:
    def assertion(_: object) -> bool:
        if told.call_args_list != list(expected):
            raise AssertionError(
                f"Expected it to be told {expected}, it was told {told.call_args_list}"
            )

        return True

    return assertion

"""Parsing what Slack tells Argus about an incident's thread, and refusing what
it did not sign.

Two jobs, both of them the adapter's alone. The first is trust: a delivery is
parsed only once its signature and its timestamp say Slack sent it just now,
because what it can say - a person pressed "resolve" - ends an incident, and a
press recorded once can otherwise be replayed for ever. The second is
translation into Argus's words, and the rule this suite exists for: only a
person's new reply in a thread is ingested. Argus's own posts, edits, deletions,
joins and channel chatter are not someone telling Argus something. And what
Slack signed in none of its shapes is unreadable: the sender's input, said as
such, rather than a fault in whoever read it.

The payloads are Slack's Events API and `block_actions` shapes as
docs.slack.dev documents them, trimmed to the fields parsed.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from argus_testkit import (
    Assertion,
    Scenario,
    all_of,
    an_error_was_raised,
    attempting,
    on_a_small_stack,
    the_error_left_out,
    the_error_mentioned,
)
from chat_platform.port import (
    ChatDeliveryUnreadable,
    ChatDeliveryUnverified,
    Delivery,
    Handshake,
    Irrelevant,
    Pressed,
    Written,
)
from chat_platform.slack_deliveries import (
    ACTION_ID,
    ACTIONS,
    BLOCK_ACTIONS,
    BOT_ID,
    CHALLENGE,
    CHANNEL,
    CONFIRM_ACTION,
    EVENT,
    EVENT_CALLBACK,
    FILE_SHARE,
    ID,
    MESSAGE_EVENT,
    PAYLOAD,
    SIGNATURE_HEADER,
    SUBTYPE,
    TEXT,
    THREAD_BROADCAST,
    THREAD_TS,
    TIMESTAMP_HEADER,
    TS,
    TYPE,
    URL_VERIFICATION,
    USER,
    VALUE,
    parse_delivery,
)
from core.models import a_chat_message, a_chat_thread

from chat_platform_test.framework.slack_deliveries import (
    a_form,
    a_press,
    a_press_payload,
    an_event,
    an_interaction,
    slack_signed,
)

# The chat platform's name, as its adapter gives it - what a reader is
# told a report came from, and what its references are filed under.
THE_CHAT_PLATFORM = "Slack"

SOME_SECRET = "some-signing-secret"
NOW = datetime(2026, 10, 10, 3, 30, tzinfo=UTC)

SOME_CHANNEL = "C-some-channel"
SOME_THREAD = "1760000000.000100"
SOME_REPLY = "1760000100.000200"
SOME_PERSON = "U-some-person"


@pytest.mark.unit
def test_a_reply_in_a_thread_is_parsed_as_a_person_writing() -> None:
    some_words = "rolled the flag back by hand, we're fine"
    some_delivery = an_event({TYPE: MESSAGE_EVENT, CHANNEL: SOME_CHANNEL, USER: SOME_PERSON,
                              TEXT: some_words, TS: SOME_REPLY, THREAD_TS: SOME_THREAD})

    Scenario() \
        .given(some_delivery) \
        .when(lambda: parse_delivery(some_delivery, _signed(some_delivery), SOME_SECRET, NOW)) \
        .then(_it_is_parsed_as(Written(
            thread=a_chat_thread(THE_CHAT_PLATFORM, SOME_CHANNEL, SOME_THREAD),
            message=a_chat_message(THE_CHAT_PLATFORM, SOME_CHANNEL, SOME_REPLY),
            person_id=SOME_PERSON,
            text=some_words
        )))


@pytest.mark.unit
@pytest.mark.parametrize("subtype", [
    pytest.param(THREAD_BROADCAST, id="also-sent-to-the-channel"),
    pytest.param(FILE_SHARE, id="with-a-file")
])
def test_a_reply_slack_marks_as_more_than_a_reply_is_still_a_person_writing(
    subtype: str
) -> None:
    # The two subtypes a person's own new words come under. "This is resolved" with
    # the box ticked, or a graph beside it, says it as much as it does alone.
    some_words = "this is resolved"
    some_delivery = an_event({TYPE: MESSAGE_EVENT, SUBTYPE: subtype, CHANNEL: SOME_CHANNEL,
                              USER: SOME_PERSON, TEXT: some_words, TS: SOME_REPLY,
                              THREAD_TS: SOME_THREAD})

    Scenario() \
        .given(some_delivery) \
        .when(lambda: parse_delivery(some_delivery, _signed(some_delivery), SOME_SECRET, NOW)) \
        .then(_it_is_parsed_as(Written(
            thread=a_chat_thread(THE_CHAT_PLATFORM, SOME_CHANNEL, SOME_THREAD),
            message=a_chat_message(THE_CHAT_PLATFORM, SOME_CHANNEL, SOME_REPLY),
            person_id=SOME_PERSON,
            text=some_words
        )))


@pytest.mark.unit
@pytest.mark.parametrize("no_words", ["", "  \n"], ids=["empty", "blank"])
def test_a_file_sent_with_no_words_is_irrelevant(no_words: str) -> None:
    # There is nothing in it to understand, and a model would be paid to try.
    some_delivery = an_event({TYPE: MESSAGE_EVENT, SUBTYPE: FILE_SHARE, CHANNEL: SOME_CHANNEL,
                              USER: SOME_PERSON, TEXT: no_words, TS: SOME_REPLY,
                              THREAD_TS: SOME_THREAD})

    Scenario() \
        .given(some_delivery) \
        .when(lambda: parse_delivery(some_delivery, _signed(some_delivery), SOME_SECRET, NOW)) \
        .then(_it_is_irrelevant())


@pytest.mark.unit
def test_what_a_person_wrote_is_read_out_of_slacks_spelling() -> None:
    # That it is read out here, before the message is kept, shown on a page or read by a
    # model. Every spelling is `test_slack_text.py`'s.
    some_delivery = an_event({TYPE: MESSAGE_EVENT, CHANNEL: SOME_CHANNEL, USER: SOME_PERSON,
                              TEXT: "<@U0DANA|dana>, latency &gt; 2s",
                              TS: SOME_REPLY, THREAD_TS: SOME_THREAD})

    Scenario() \
        .given(some_delivery) \
        .when(lambda: parse_delivery(some_delivery, _signed(some_delivery), SOME_SECRET, NOW)) \
        .then(_it_is_parsed_as(Written(
            thread=a_chat_thread(THE_CHAT_PLATFORM, SOME_CHANNEL, SOME_THREAD),
            message=a_chat_message(THE_CHAT_PLATFORM, SOME_CHANNEL, SOME_REPLY),
            person_id=SOME_PERSON,
            text="@dana, latency > 2s"
        )))


@pytest.mark.unit
def test_a_press_of_the_confirm_button_is_parsed_as_that_person_pressing_it() -> None:
    # The button's value is the message the offer was made about, which is
    # what the press is checked against.
    some_delivery = _a_press(CONFIRM_ACTION, value=SOME_REPLY)

    Scenario() \
        .given(some_delivery) \
        .when(lambda: parse_delivery(some_delivery, _signed(some_delivery, form=True),
                                     SOME_SECRET, NOW)) \
        .then(_it_is_parsed_as(Pressed(
            thread=a_chat_thread(THE_CHAT_PLATFORM, SOME_CHANNEL, SOME_THREAD),
            person_id=SOME_PERSON,
            message=a_chat_message(THE_CHAT_PLATFORM, SOME_CHANNEL, SOME_REPLY)
        )))


@pytest.mark.unit
def test_slack_checking_the_address_is_answered_with_its_challenge() -> None:
    # The whole answer, since Slack reads it: the challenge back, under the word
    # it was sent under (docs.slack.dev, "url_verification").
    some_challenge = "some-challenge"
    some_delivery = json.dumps({TYPE: URL_VERIFICATION, CHALLENGE: some_challenge}).encode()

    Scenario() \
        .given(some_delivery) \
        .when(lambda: parse_delivery(some_delivery, _signed(some_delivery), SOME_SECRET, NOW)) \
        .then(_it_is_parsed_as(Handshake(answer={"challenge": some_challenge})))


@pytest.mark.unit
def test_a_delivery_signed_with_another_secret_is_refused() -> None:
    # What a forged "this person pressed resolve" looks like. Parsed, it would
    # end an incident nobody ended.
    some_delivery = _a_reply()

    Scenario() \
        .given(some_delivery) \
        .when(attempting(lambda: parse_delivery(
            some_delivery, _signed(some_delivery, secret="some-other-secret"), SOME_SECRET, NOW
        ))) \
        .then(an_error_was_raised(ChatDeliveryUnverified))


@pytest.mark.unit
def test_a_delivery_with_no_signature_is_refused() -> None:
    some_delivery = _a_reply()

    Scenario() \
        .given(some_delivery) \
        .when(attempting(lambda: parse_delivery(some_delivery, {}, SOME_SECRET, NOW))) \
        .then(an_error_was_raised(ChatDeliveryUnverified))


@pytest.mark.unit
@pytest.mark.parametrize("left_off", [SIGNATURE_HEADER, TIMESTAMP_HEADER])
def test_a_delivery_carrying_one_of_its_two_headers_is_refused(left_off: str) -> None:
    some_delivery = _a_reply()
    half_signed = {name: value for name, value in _signed(some_delivery).items()
                   if name != left_off}

    Scenario() \
        .given(some_delivery) \
        .when(attempting(lambda: parse_delivery(some_delivery, half_signed, SOME_SECRET, NOW))) \
        .then(an_error_was_raised(ChatDeliveryUnverified))


@pytest.mark.unit
def test_a_signature_that_is_not_ascii_is_refused() -> None:
    # Whoever found the address chooses what is in this header, so whatever it
    # holds is a refusal and never an error of Argus's.
    some_delivery = _a_reply()
    not_ascii = {**_signed(some_delivery), SIGNATURE_HEADER: "v0=d\xe9j\xe0-vu"}

    Scenario() \
        .given(some_delivery) \
        .when(attempting(lambda: parse_delivery(some_delivery, not_ascii, SOME_SECRET, NOW))) \
        .then(an_error_was_raised(ChatDeliveryUnverified))


@pytest.mark.unit
@pytest.mark.parametrize("no_moment", [
    pytest.param("some-moment", id="not-a-number"),
    pytest.param("\xb2", id="a-digit-that-is-no-number"),
    pytest.param("9" * 30, id="past-every-calendar")
])
def test_a_delivery_whose_timestamp_is_no_moment_is_refused(no_moment: str) -> None:
    # Signed correctly over what it says, and still no moment anybody can
    # check its age against.
    some_delivery = _a_reply()

    Scenario() \
        .given(some_delivery) \
        .when(attempting(lambda: parse_delivery(
            some_delivery, _signed(some_delivery, timestamp=no_moment), SOME_SECRET, NOW
        ))) \
        .then(an_error_was_raised(ChatDeliveryUnverified))


@pytest.mark.unit
def test_with_no_secret_configured_every_delivery_is_refused() -> None:
    # An empty secret is a deployment that never set one, not a key anybody
    # holds - and anybody can compute a signature under it.
    no_secret = ""
    some_delivery = _a_reply()

    Scenario() \
        .given(some_delivery) \
        .when(attempting(lambda: parse_delivery(
            some_delivery, _signed(some_delivery, secret=no_secret), no_secret, NOW
        ))) \
        .then(an_error_was_raised(ChatDeliveryUnverified))


@pytest.mark.unit
def test_a_delivery_signed_six_minutes_ago_is_refused() -> None:
    # The signature covers the timestamp, so a recorded press stays correctly
    # signed for ever. Slack's own advice is five minutes either way, and a
    # press replayed after that is refused however well it is signed.
    some_delivery = _a_reply()

    Scenario() \
        .given(some_delivery) \
        .when(attempting(lambda: parse_delivery(
            some_delivery, _signed(some_delivery, at=NOW - timedelta(minutes=6)),
            SOME_SECRET, NOW
        ))) \
        .then(an_error_was_raised(ChatDeliveryUnverified))


@pytest.mark.unit
def test_a_delivery_signed_six_minutes_ahead_is_refused() -> None:
    # Five minutes either way: a timestamp in the future is one somebody chose,
    # and a press signed ahead would be good for as long as it was ahead.
    some_delivery = _a_reply()

    Scenario() \
        .given(some_delivery) \
        .when(attempting(lambda: parse_delivery(
            some_delivery, _signed(some_delivery, at=NOW + timedelta(minutes=6)),
            SOME_SECRET, NOW
        ))) \
        .then(an_error_was_raised(ChatDeliveryUnverified))


@pytest.mark.unit
def test_a_delivery_signed_four_minutes_ago_is_parsed() -> None:
    # Slack retries a delivery that was not answered in time, and the retry
    # carries the first attempt's timestamp - so a delivery a few minutes old
    # is an ordinary one.
    some_delivery = _a_reply()

    Scenario() \
        .given(some_delivery) \
        .when(lambda: parse_delivery(some_delivery,
                                     _signed(some_delivery, at=NOW - timedelta(minutes=4)),
                                     SOME_SECRET, NOW)) \
        .then(_it_is_a_person_writing())


@pytest.mark.unit
def test_a_message_in_the_channel_rather_than_a_thread_is_irrelevant() -> None:
    # An incident is talked about in its own thread. A channel message is not
    # about any one incident, and guessing which would be Argus putting words
    # into an incident nobody addressed.
    some_delivery = an_event({TYPE: MESSAGE_EVENT, CHANNEL: SOME_CHANNEL, USER: SOME_PERSON,
                              TEXT: "anyone around?", TS: SOME_REPLY})

    Scenario() \
        .given(some_delivery) \
        .when(lambda: parse_delivery(some_delivery, _signed(some_delivery), SOME_SECRET, NOW)) \
        .then(_it_is_irrelevant())


@pytest.mark.unit
def test_the_message_that_opened_a_thread_is_not_a_reply_in_it() -> None:
    # Slack marks a thread's first message with its own timestamp as the
    # thread's. That message is Argus opening the war room, not anyone writing
    # in it.
    some_delivery = an_event({TYPE: MESSAGE_EVENT, CHANNEL: SOME_CHANNEL, USER: SOME_PERSON,
                              TEXT: "some words", TS: SOME_THREAD, THREAD_TS: SOME_THREAD})

    Scenario() \
        .given(some_delivery) \
        .when(lambda: parse_delivery(some_delivery, _signed(some_delivery), SOME_SECRET, NOW)) \
        .then(_it_is_irrelevant())


@pytest.mark.unit
def test_a_bots_reply_is_irrelevant() -> None:
    # Argus's own replies arrive here too. Ingested, each one would be
    # classified, and classifying Argus's own offer is Argus talking to itself.
    some_delivery = an_event({TYPE: MESSAGE_EVENT, CHANNEL: SOME_CHANNEL, BOT_ID: "B-some-bot",
                              TEXT: "some words", TS: SOME_REPLY, THREAD_TS: SOME_THREAD})

    Scenario() \
        .given(some_delivery) \
        .when(lambda: parse_delivery(some_delivery, _signed(some_delivery), SOME_SECRET, NOW)) \
        .then(_it_is_irrelevant())


@pytest.mark.unit
def test_a_reply_nobody_is_named_as_writing_is_irrelevant() -> None:
    # No bot's id and no person's either. There is nobody to offer anything to,
    # and nobody to credit a resolution to.
    some_delivery = an_event({TYPE: MESSAGE_EVENT, CHANNEL: SOME_CHANNEL,
                              TEXT: "some words", TS: SOME_REPLY, THREAD_TS: SOME_THREAD})

    Scenario() \
        .given(some_delivery) \
        .when(lambda: parse_delivery(some_delivery, _signed(some_delivery), SOME_SECRET, NOW)) \
        .then(_it_is_irrelevant())


@pytest.mark.unit
@pytest.mark.parametrize("subtype", ["message_changed", "message_deleted", "channel_join"])
def test_anything_other_than_a_new_message_is_irrelevant(subtype: str) -> None:
    # An edit is the same message again, and a deletion is a person taking
    # their words back. Neither is a person telling Argus something new, and
    # ingesting either would offer to resolve an incident twice for one sentence.
    some_delivery = an_event({TYPE: MESSAGE_EVENT, SUBTYPE: subtype, CHANNEL: SOME_CHANNEL,
                              USER: SOME_PERSON, TS: SOME_REPLY, THREAD_TS: SOME_THREAD})

    Scenario() \
        .given(some_delivery) \
        .when(lambda: parse_delivery(some_delivery, _signed(some_delivery), SOME_SECRET, NOW)) \
        .then(_it_is_irrelevant())


@pytest.mark.unit
def test_an_event_that_is_not_a_message_is_irrelevant() -> None:
    some_delivery = an_event({TYPE: "reaction_added", USER: SOME_PERSON})

    Scenario() \
        .given(some_delivery) \
        .when(lambda: parse_delivery(some_delivery, _signed(some_delivery), SOME_SECRET, NOW)) \
        .then(_it_is_irrelevant())


@pytest.mark.unit
def test_a_press_of_a_button_argus_did_not_post_is_irrelevant() -> None:
    some_delivery = _a_press("some-other-action", value=SOME_REPLY)

    Scenario() \
        .given(some_delivery) \
        .when(lambda: parse_delivery(some_delivery, _signed(some_delivery, form=True),
                                     SOME_SECRET, NOW)) \
        .then(_it_is_irrelevant())


@pytest.mark.unit
def test_an_interaction_that_is_not_a_press_is_irrelevant() -> None:
    # A form submitted, a shortcut run: the same form-field shape, and still
    # not somebody answering an offer.
    some_delivery = _a_press(CONFIRM_ACTION, value=SOME_REPLY, kind="view_submission")

    Scenario() \
        .given(some_delivery) \
        .when(lambda: parse_delivery(some_delivery, _signed(some_delivery, form=True),
                                     SOME_SECRET, NOW)) \
        .then(_it_is_irrelevant())


@pytest.mark.unit
def test_a_press_on_a_message_in_no_thread_is_irrelevant() -> None:
    # Argus posts its offers in an incident's thread, so a press on a message
    # in none is about no incident - as a message in none is.
    some_delivery = _a_press(CONFIRM_ACTION, value=SOME_REPLY, thread=None)

    Scenario() \
        .given(some_delivery) \
        .when(lambda: parse_delivery(some_delivery, _signed(some_delivery, form=True),
                                     SOME_SECRET, NOW)) \
        .then(_it_is_irrelevant())


@pytest.mark.unit
@pytest.mark.parametrize("some_delivery", [
    pytest.param(json.dumps({TYPE: URL_VERIFICATION}).encode(),
                 id="an-address-check-with-no-challenge"),
    pytest.param(json.dumps({TYPE: EVENT_CALLBACK}).encode(), id="an-event-callback-with-no-event"),
    pytest.param(json.dumps({TYPE: EVENT_CALLBACK, EVENT: "some event"}).encode(),
                 id="an-event-that-is-no-object"),
    pytest.param(an_event({TYPE: MESSAGE_EVENT, CHANNEL: SOME_CHANNEL, USER: SOME_PERSON,
                           THREAD_TS: SOME_THREAD}), id="a-reply-with-no-id"),
    pytest.param(an_event({TYPE: MESSAGE_EVENT, USER: SOME_PERSON, TS: SOME_REPLY,
                           THREAD_TS: SOME_THREAD}), id="a-reply-in-no-channel"),
    pytest.param(b"[" * 100_000, id="nested-deeper-than-python-reads")
])
def test_an_event_slack_signed_in_none_of_its_shapes_is_unreadable(some_delivery: bytes) -> None:
    # Signed, so Slack's own input and not a forgery; answered as unreadable
    # rather than failing whoever read it.
    Scenario() \
        .when(attempting(on_a_small_stack(
            lambda: parse_delivery(some_delivery, _signed(some_delivery), SOME_SECRET, NOW)
        ))) \
        .then(an_error_was_raised(ChatDeliveryUnreadable))


@pytest.mark.unit
def test_a_delivery_slack_signed_that_is_not_utf_8_is_unreadable_without_what_it_held() -> None:
    # The refusal is logged and answered with. By its `repr`, a failed decoding
    # holds every byte it was given.
    some_held_words = "kuki-secret"
    some_delivery = f'{{"text": "{some_held_words}'.encode() + b'\xff"}'

    Scenario() \
        .given(some_delivery) \
        .when(attempting(lambda: parse_delivery(some_delivery, _signed(some_delivery),
                                                SOME_SECRET, NOW))) \
        .then(all_of(
            an_error_was_raised(ChatDeliveryUnreadable),
            the_error_mentioned("UnicodeDecodeError:"),
            the_error_left_out(some_held_words)
        ))


def _a_confirm() -> dict[str, Any]:
    """What a press of the confirm button by `SOME_PERSON` in `SOME_THREAD`
    says, before it is put in its form. Above the case it is altered in,
    because that case's rows are written as the module loads."""
    return a_press_payload(person_id=SOME_PERSON, channel=SOME_CHANNEL, thread=SOME_THREAD,
                           action_id=CONFIRM_ACTION, value=SOME_REPLY)


def _without(payload: dict[str, Any], field: str) -> dict[str, Any]:
    return {name: value for name, value in payload.items() if name != field}


@pytest.mark.unit
@pytest.mark.parametrize("some_delivery", [
    pytest.param(a_form({"some-field": "some value"}), id="a-form-with-no-payload"),
    pytest.param(a_form({PAYLOAD: "not json"}), id="a-payload-that-is-not-json"),
    pytest.param(an_interaction(["some", "list"]), id="a-payload-that-is-no-object"),
    pytest.param(an_interaction({**_a_confirm(), ACTIONS: "some actions"}),
                 id="actions-that-are-no-list"),
    pytest.param(an_interaction({**_a_confirm(), ACTIONS: [{ACTION_ID: CONFIRM_ACTION}]}),
                 id="a-confirm-with-no-value"),
    pytest.param(an_interaction(_without(_a_confirm(), CHANNEL)), id="a-press-in-no-channel"),
    pytest.param(an_interaction(_without(_a_confirm(), USER)), id="a-press-by-nobody")
])
def test_an_interaction_slack_signed_in_none_of_its_shapes_is_unreadable(
    some_delivery: bytes
) -> None:
    Scenario() \
        .when(attempting(lambda: parse_delivery(some_delivery,
                                                _signed(some_delivery, form=True),
                                                SOME_SECRET, NOW))) \
        .then(an_error_was_raised(ChatDeliveryUnreadable))


def _a_reply_with(field: str, value: object) -> bytes:
    """The reply `_a_reply` is, with one field holding `value`."""
    return an_event({TYPE: MESSAGE_EVENT, CHANNEL: SOME_CHANNEL, USER: SOME_PERSON,
                     TEXT: "some words", TS: SOME_REPLY, THREAD_TS: SOME_THREAD, field: value})


@pytest.mark.unit
@pytest.mark.parametrize("held", [None, ["some-held-value"]], ids=["null", "a-list"])
@pytest.mark.parametrize(("field", "a_delivery_of", "form"), [
    pytest.param(CHALLENGE,
                 lambda held: json.dumps({TYPE: URL_VERIFICATION, CHALLENGE: held}).encode(),
                 False, id="the-challenge"),
    pytest.param(TS, lambda held: _a_reply_with(TS, held), False, id="a-replys-id"),
    pytest.param(CHANNEL, lambda held: _a_reply_with(CHANNEL, held), False,
                 id="a-replys-channel"),
    pytest.param(ID, lambda held: an_interaction({**_a_confirm(), CHANNEL: {ID: held}}), True,
                 id="a-presss-channel"),
    pytest.param(ID, lambda held: an_interaction({**_a_confirm(), USER: {ID: held}}), True,
                 id="who-pressed"),
    pytest.param(VALUE,
                 lambda held: an_interaction({**_a_confirm(), ACTIONS: [
                     {ACTION_ID: CONFIRM_ACTION, VALUE: held}]}),
                 True, id="the-buttons-value")
])
def test_a_field_slack_always_fills_and_did_not_is_unreadable_by_its_name_alone(
        field: str, a_delivery_of: Callable[[object], bytes], held: object, *, form: bool) -> None:
    # Each names a place, a person or a message. Turned into text, a null names
    # one called `None`, and an incident is looked for there. By its name alone:
    # what a delivery held is not for a log.
    some_delivery = a_delivery_of(held)

    Scenario() \
        .given(some_delivery) \
        .when(attempting(lambda: parse_delivery(some_delivery, _signed(some_delivery, form=form),
                                                SOME_SECRET, NOW))) \
        .then(all_of(
            an_error_was_raised(ChatDeliveryUnreadable),
            the_error_mentioned(f"[{field}] is {type(held).__name__}, not text"),
            the_error_left_out("some-held-value")
        ))


@pytest.mark.unit
@pytest.mark.parametrize("some_delivery", [
    pytest.param(_a_reply_with(TEXT, None), id="null"),
    pytest.param(an_event({TYPE: MESSAGE_EVENT, CHANNEL: SOME_CHANNEL, USER: SOME_PERSON,
                           TS: SOME_REPLY, THREAD_TS: SOME_THREAD}), id="missing")
])
def test_a_reply_with_no_text_says_nothing(some_delivery: bytes) -> None:
    # A person wrote, and an image alone has no words: never the word `None`,
    # which would be read as what they meant.
    Scenario() \
        .given(some_delivery) \
        .when(lambda: parse_delivery(some_delivery, _signed(some_delivery), SOME_SECRET, NOW)) \
        .then(_it_is_parsed_as(Written(
            thread=a_chat_thread(THE_CHAT_PLATFORM, SOME_CHANNEL, SOME_THREAD),
            message=a_chat_message(THE_CHAT_PLATFORM, SOME_CHANNEL, SOME_REPLY),
            person_id=SOME_PERSON,
            text=""
        )))


def _a_reply() -> bytes:
    return an_event({TYPE: MESSAGE_EVENT, CHANNEL: SOME_CHANNEL, USER: SOME_PERSON,
                     TEXT: "some words", TS: SOME_REPLY, THREAD_TS: SOME_THREAD})


def _a_press(action_id: str,
             value: str,
             kind: str = BLOCK_ACTIONS,
             thread: str | None = SOME_THREAD) -> bytes:
    """One interaction body by `SOME_PERSON` in `SOME_THREAD`, `block_actions`
    unless told otherwise."""
    return a_press(person_id=SOME_PERSON, channel=SOME_CHANNEL, thread=thread,
                   action_id=action_id, value=value, kind=kind)


def _signed(body: bytes,
            secret: str = SOME_SECRET,
            at: datetime = NOW,
            *, form: bool = False,
            timestamp: str | None = None) -> dict[str, str]:
    """Slack's signature over `body`, under `SOME_SECRET` at `NOW` unless told
    otherwise."""
    return slack_signed(body, secret=secret, at=at, form=form, timestamp=timestamp)


def _it_is_parsed_as(expected: Delivery) -> Assertion[Delivery]:
    def assertion(parsed: Delivery) -> bool:
        if parsed != expected:
            raise AssertionError(
                f"Expected the delivery parsed as {expected!r}, got {parsed!r}."
            )

        return True

    return assertion


def _it_is_a_person_writing() -> Assertion[Delivery]:
    def assertion(parsed: Delivery) -> bool:
        if not isinstance(parsed, Written):
            raise AssertionError(
                f"Expected the delivery parsed as a person writing, got {parsed!r}."
            )

        return True

    return assertion


def _it_is_irrelevant() -> Assertion[Delivery]:
    def assertion(parsed: Delivery) -> bool:
        if not isinstance(parsed, Irrelevant):
            raise AssertionError(f"Expected the delivery to be irrelevant, got {parsed!r}.")

        return True

    return assertion

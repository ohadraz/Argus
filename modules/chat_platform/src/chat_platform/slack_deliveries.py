"""What Slack delivers to Argus, parsed only once Slack is proven to have sent
it, just now.

Two kinds of delivery reach Argus: an Events API body, JSON, for a message
posted where the app can see it; and an interaction, a form field holding JSON,
for a button pressed on a message the app posted. Both are signed the same way
(docs.slack.dev, "Verifying requests from Slack"): an HMAC-SHA256 under the
app's signing secret of `v0:<timestamp>:<raw body>`, with the timestamp sent
beside it. Nothing here reaches Slack's API, so this is pure and takes the
secret and the moment as given; the adapter that does reach it composes this.

Which message counts is decided here, because only this module can tell a
person's new reply from everything else Slack delivers. Each rule below says
why it answers as it does. What the message says is read out of Slack's spelling
(`slack_text`), so nothing past here holds any of it.
"""

from __future__ import annotations

import hashlib
import hmac
import json
from collections.abc import Mapping
from datetime import datetime, timedelta
from typing import Any, Final
from urllib.parse import parse_qs

from core import said_with_its_type, text_under
from core.models import a_chat_message, a_chat_thread
from signed_delivery import is_the_signature, the_header

from chat_platform.port import (
    ChatDeliveryUnreadable,
    ChatDeliveryUnverified,
    Delivery,
    Handshake,
    Irrelevant,
    Pressed,
    Written,
)
from chat_platform.slack_text import as_plain_text

# The platform's name, as people know it. What a reader is told a report came
# from and where Argus posted, and the source every reference to a place in
# Slack is filed under - so it is said once, here, where both the deliveries
# and the adapter built on them read it. Changing its spelling orphans every
# reference already filed.
SLACK: Final = "Slack"

# Where Slack puts its signature and the moment it signed, and how it versions
# the scheme. The version is both the signature's prefix and the first part of
# what is signed.
SIGNATURE_HEADER: Final = "X-Slack-Signature"
TIMESTAMP_HEADER: Final = "X-Slack-Request-Timestamp"
SIGNATURE_VERSION: Final = "v0"

# How an interaction arrives: a form, whose one field is the payload as JSON.
CONTENT_TYPE_HEADER: Final = "Content-Type"
FORM_CONTENT_TYPE: Final = "application/x-www-form-urlencoded"
PAYLOAD: Final = "payload"

# The envelope, and the two kinds of it read: Slack checking the address, and
# an event happening. The challenge it checks an address with is answered under
# the word it came under (docs.slack.dev, "url_verification").
TYPE: Final = "type"
URL_VERIFICATION: Final = "url_verification"
CHALLENGE: Final = "challenge"
EVENT_CALLBACK: Final = "event_callback"
EVENT: Final = "event"

# A message event, and the fields read off it.
MESSAGE_EVENT: Final = "message"
CHANNEL: Final = "channel"
USER: Final = "user"
TEXT: Final = "text"
TS: Final = "ts"
THREAD_TS: Final = "thread_ts"
BOT_ID: Final = "bot_id"
SUBTYPE: Final = "subtype"
# A reply also sent to the channel, and a message with a file: the two subtypes a
# person's own new words come under.
THREAD_BROADCAST: Final = "thread_broadcast"
FILE_SHARE: Final = "file_share"

# A button pressed: who pressed it, where, on which message, and which button.
BLOCK_ACTIONS: Final = "block_actions"
ID: Final = "id"
MESSAGE: Final = "message"
ACTIONS: Final = "actions"
ACTION_ID: Final = "action_id"
VALUE: Final = "value"

# The one button Argus posts: confirming an offer, whatever it offers. Its
# value is the message the offer was made about, and the offer found by that
# message is what says which ending a press confirms - so the button names no
# ending, and an adapter reading it needs to know none.
CONFIRM_ACTION: Final = "confirm-offer"

# How far a delivery's timestamp may be from now, either way, and still be
# believed. Slack's own advice: the signature covers the timestamp, so a
# recorded delivery stays correctly signed for ever, and only its age gives a
# replay away.
_LONGEST_BELIEVED: Final = timedelta(minutes=5)

_A_PERSON_WRITES_UNDER: Final = frozenset({THREAD_BROADCAST, FILE_SHARE})


def parse_delivery(body: bytes,
                   headers: Mapping[str, str],
                   secret: str,
                   now: datetime) -> Delivery:
    """What one delivery says, in Argus's words.

    Raises `ChatDeliveryUnverified` unless the body is signed with `secret` at a
    moment within five minutes of `now`, before any of it is parsed. A verified
    delivery in none of Slack's shapes - no text, no JSON, no object, a form
    with no payload, an event or a press missing a field it is read by - is
    `ChatDeliveryUnreadable`, saying what was wrong as the error that found it.
    """
    _verify(body, headers, secret, now)

    # `AttributeError` too: an envelope, an event or an action that is no
    # object meets `.get` on something that has none.
    try:
        return _what_it_says(body, headers)
    except (AttributeError, LookupError, TypeError, ValueError) as unreadable:
        raise ChatDeliveryUnreadable(said_with_its_type(unreadable)) from unreadable


def _what_it_says(body: bytes, headers: Mapping[str, str]) -> Delivery:
    """A verified delivery, read as whichever of Slack's two kinds it is."""
    if _without_parameters(headers, CONTENT_TYPE_HEADER) == FORM_CONTENT_TYPE:
        return _a_press(json.loads(parse_qs(body.decode())[PAYLOAD][0]))

    envelope = json.loads(body)

    if envelope.get(TYPE) == URL_VERIFICATION:
        return Handshake(answer={CHALLENGE: text_under(envelope, CHALLENGE)})

    if envelope.get(TYPE) != EVENT_CALLBACK:
        return Irrelevant(why=f"an envelope of type [{envelope.get(TYPE)}]")

    return _a_message(envelope[EVENT])


def _a_message(event: Mapping[str, Any]) -> Delivery:
    """A message event, which is a person writing only if it passes every rule
    below, checked in this order:

    1. A message, and not any other event the app is subscribed to.
    2. No subtype but the two a person's own new words come under: a reply also
       sent to the channel, and a message with a file. Every other marks what is
       not a person telling Argus something new - an edit, a deletion, a join, a
       bot's post. An edit taken as new would offer to resolve an incident twice
       for one sentence.
    3. Not a bot's. Argus's own replies arrive here too, and classifying its
       own offer is Argus talking to itself.
    4. A reply in a thread, and not the message that opened it. An incident is
       talked about in its own thread; a channel message is about no incident
       in particular, and the thread's first message is Argus opening it.
    5. Not a file sent with no words: there is nothing in it to understand, and
       a model would be paid to try.
    """
    if event.get(TYPE) != MESSAGE_EVENT:
        return Irrelevant(why=f"an event of type [{event.get(TYPE)}]")

    subtype = event.get(SUBTYPE)

    if subtype and subtype not in _A_PERSON_WRITES_UNDER:
        return Irrelevant(why=f"a message of subtype [{subtype}]")

    if event.get(BOT_ID) or not event.get(USER):
        return Irrelevant(why="a message no person wrote")

    thread = event.get(THREAD_TS)
    ts = text_under(event, TS)

    if not thread or thread == ts:
        return Irrelevant(why="a message in no thread")

    channel = text_under(event, CHANNEL)
    text = as_plain_text(str(event.get(TEXT) or ""))

    if subtype == FILE_SHARE and not text.strip():
        return Irrelevant(why="a file with no words")

    return Written(
        thread=a_chat_thread(SLACK, channel, str(thread)),
        message=a_chat_message(SLACK, channel, ts),
        person_id=str(event[USER]),
        text=text
    )


def _a_press(payload: Mapping[str, Any]) -> Delivery:
    """A button pressed, which is Argus's only if it is the confirm button, on
    a message in a thread - where Argus posts its offers, so a press on a
    message in none is about no incident, as a message in none is."""
    actions = payload.get(ACTIONS) or []

    if payload.get(TYPE) != BLOCK_ACTIONS or not actions:
        return Irrelevant(why=f"an interaction of type [{payload.get(TYPE)}]")

    action = actions[0]

    if action.get(ACTION_ID) != CONFIRM_ACTION:
        return Irrelevant(why=f"a press of [{action.get(ACTION_ID)}]")

    thread = payload[MESSAGE].get(THREAD_TS)

    if not thread:
        return Irrelevant(why="a press on a message in no thread")

    channel = text_under(payload[CHANNEL], ID)

    return Pressed(
        thread=a_chat_thread(SLACK, channel, str(thread)),
        person_id=text_under(payload[USER], ID),
        message=a_chat_message(SLACK, channel, text_under(action, VALUE))
    )


def _verify(body: bytes, headers: Mapping[str, str], secret: str, now: datetime) -> None:
    """Refuses a body no signature of `secret` covers, or one signed too long
    ago or too far ahead.

    An empty secret refuses everything: it is a deployment that never set one,
    and anybody can sign under it.

    Whoever found the address chooses what both headers hold, so a timestamp
    naming no moment is a refusal too.
    """
    if not secret:
        raise ChatDeliveryUnverified(
            "no signing secret is configured, so no delivery can be trusted"
        )

    timestamp = _without_parameters(headers, TIMESTAMP_HEADER)
    stated = _without_parameters(headers, SIGNATURE_HEADER)

    if not timestamp or not stated:
        raise ChatDeliveryUnverified("the delivery carries no signature")

    # Text that is no number is the first; a number past any calendar is either
    # of the others, by the operating system.
    try:
        signed_at = datetime.fromtimestamp(int(timestamp), tz=now.tzinfo)
    except (ValueError, OverflowError, OSError) as no_moment:
        raise ChatDeliveryUnverified("the delivery's timestamp names no moment") from no_moment

    if abs(now - signed_at) > _LONGEST_BELIEVED:
        raise ChatDeliveryUnverified(f"the delivery was signed at {signed_at}, too far from now")

    signed = f"{SIGNATURE_VERSION}:{timestamp}:".encode() + body
    expected = f"{SIGNATURE_VERSION}=" + hmac.new(secret.encode(), signed,
                                                  hashlib.sha256).hexdigest()

    if not is_the_signature(stated, expected=expected):
        raise ChatDeliveryUnverified("the delivery's signature does not match its body")


def _without_parameters(headers: Mapping[str, str], name: str) -> str | None:
    """One header without the parameters a client may add to it, as it may to a
    content type, or `None` where the delivery carries none of that name."""
    value = the_header(headers, name)

    return value.split(";")[0].strip() if value is not None else None

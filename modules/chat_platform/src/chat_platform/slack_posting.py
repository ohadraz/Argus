"""What Argus says in Slack: a message, a reply in a thread, a rewrite of one.

The other direction to `slack_deliveries`, and pure in the same way: each call
takes the client it goes through, so the adapter composes these and nothing
here decides which workspace answers. A client aimed at the real workspace and
one aimed at `slack_double` are the same request path.

Nothing here raises. A refusal or an unreachable workspace is reported back as
"no message" and the caller carries on, because communication is how an
incident is reported and not how it is resolved - an incident that escalated
because Slack rate-limited it would be a worse outcome than one nobody saw.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Mapping
from http.client import HTTPException
from typing import Any, Final

from core import said_in_its_words
from slack_sdk import WebClient
from slack_sdk.errors import SlackApiError

from chat_platform.port import Line, Posted
from chat_platform.slack_deliveries import ACTION_ID, VALUE
from chat_platform.slack_text import escaped

logger = logging.getLogger(__name__)

# How Slack's `mrkdwn` marks a word, and draws a link: a word between two
# asterisks is bold, and `<url|label>` is a link that reads as its label
# (docs.slack.dev, "Formatting message text").
_BOLD: Final = "*"
_ITALIC: Final = "_"
_LINK: Final = "<{url}|{label}>"

# Markdown's bold - two asterisks either side - and its italic - one - each
# around a run that neither starts nor ends with a space, as CommonMark asks.
_MARKDOWN_BOLD: Final = re.compile(r"\*\*(?=\S)(.+?)(?<=\S)\*\*")
_MARKDOWN_ITALIC: Final = re.compile(r"(?<!\*)\*(?=[^\s*])(.+?)(?<=[^\s*])\*(?!\*)")

# An item of a list that opens on a star. Slack draws no list, and its star is bold's,
# so the item is said with the other mark Markdown opens one on.
_A_STARRED_ITEM: Final = re.compile(r"^\*(?= )", re.MULTILINE)
_A_DASH: Final = "-"

# Code, which `mrkdwn` reads as Markdown does: a block between fences, or a span between
# backticks on one line.
_A_CODE_SPAN: Final = re.compile(r"(```.*?```|`[^`\n]+`)", re.DOTALL)

# What stands for a piece of code while the words around it are marked. No text the
# record keeps holds it: postgres refuses one.
_HELD: Final = "\0"

# The field Slack answers a delivered message with - its id, and the name of
# the thread any reply to it belongs to. The arguments going the other way are
# the SDK's own keywords rather than strings this module writes.
_TS_FIELD: Final = "ts"

# The field a refusal Slack understood carries its own word for it in, beside
# an `ok: false`.
_ERROR_FIELD: Final = "error"

# Too many messages too quickly. Slack answers this one with a status rather
# than with a payload, which is why the status is what this module reads.
_THROTTLED_STATUS: Final = 429

# Where Slack's own trouble starts. Anything from here up is a workspace having
# a bad minute rather than an opinion about the message.
_SLACK_HAVING_TROUBLE: Final = 500

# How the transport under the SDK says nothing usable came back. An answer cut
# short, or one that is no HTTP, is `http.client`'s own failure and no `OSError`.
NOT_ANSWERED: Final = (OSError, HTTPException)

# Block Kit, as far as a line with a button needs it: a section that says the
# line, and an actions block holding the one button (docs.slack.dev, "Block
# Kit"). Public where a reader of a posted message reads it in these words. The
# button's `action_id` and `value` are the fields a press carries back, so they
# are named once, where the press is read.
BLOCK_TYPE: Final = "type"
SECTION_BLOCK: Final = "section"
ACTIONS_BLOCK: Final = "actions"
ELEMENTS: Final = "elements"
BUTTON_ELEMENT: Final = "button"
TEXT_FIELD: Final = "text"
_MARKDOWN_TEXT: Final = "mrkdwn"
_PLAIN_TEXT: Final = "plain_text"
_STYLE_FIELD: Final = "style"
_PRIMARY_STYLE: Final = "primary"


def as_slack_says_it(line: Line) -> str:
    """One line, in Slack's own markup.

    Named, because "what did Argus do" is really "which of its agents did
    what": a channel where every sentence has the same silent subject reads as
    one program doing everything, which is the opposite of what Argus is.

    The marked word is marked from the split the line already carries rather
    than by searching the sentence for it, so a word that happens to appear
    twice is not marked in the wrong place. The page that holds more than the
    line goes on a line of its own under the sentence, where it reads as
    somewhere to go rather than as part of what was said; a word that opens
    somewhere of its own is linked where it is said, since the link is that
    word's.

    Every part is said as text before any link is written in: Slack reads &,
    < and > as markup, and escaped afterwards, the links would be escaped too.

    An aside is a paragraph of its own between the sentence and the link, in
    the text rather than in a block: a section block holds 3,000 characters
    and what Code-Fix says of the code runs longer, where a message's text is
    cut only past 40,000 (docs.slack.dev, "Section block", "chat.postMessage").
    No line with a button carries one, so the blocks never repeat it. It is
    said in Slack's own markup, being Code-Fix's Markdown.

    A marked part written in Markdown is said in Slack's own markup rather
    than set apart: it is a model's whole answer, paragraphs and lists, and one
    emphasis around all of it is unreadable.
    """
    def as_said(part: str) -> str:
        return _linked(escaped(part), line.links)

    marked = (_in_slack_markup(as_said(line.emphasis)) if line.emphasis_is_markdown
              else f"{_BOLD}{as_said(line.emphasis)}{_BOLD}")
    said = (f"{as_said(line.before_emphasis)}{marked}{as_said(line.after_emphasis)}"
            if line.emphasis else as_said(line.text))
    aside = f"\n\n{_in_slack_markup(as_said(line.aside))}" if line.aside else ""
    linked = (f"\n{_LINK.format(url=line.link.url, label=line.link.label)}"
              if line.link is not None else "")

    return f"{line.who}: {said}{aside}{linked}"


def _in_slack_markup(markdown: str) -> str:
    """`markdown`'s bold and italics in `mrkdwn`'s - one asterisk for bold, an
    underscore for italics - and each item of a list opened on a dash. The italics
    before the bold, since Slack's bold is Markdown's italic spelled the same way.

    Code is said as it was written. It is held aside rather than cut out, since words
    set apart may have code among them, and a star after it opens no line."""
    code = iter(_A_CODE_SPAN.findall(markdown))
    listed = _A_STARRED_ITEM.sub(_A_DASH, _A_CODE_SPAN.sub(_HELD, markdown))
    italic = _MARKDOWN_ITALIC.sub(rf"{_ITALIC}\1{_ITALIC}", listed)

    marked = _MARKDOWN_BOLD.sub(rf"{_BOLD}\1{_BOLD}", italic)

    return re.sub(_HELD, lambda _: next(code, ""), marked)


def _linked(text: str, links: Mapping[str, str]) -> str:
    """`text` with each word of `links` it says, matched whole, linked to
    where it opens - outside code alone. Slack draws nothing inside code but
    the code, a link included, so one written there is printed as its markup:
    the page leaves the same word unlinked for the same reason."""
    if not links:
        return text

    named = "|".join(re.escape(word) for word in sorted(links, key=len, reverse=True))

    def outside_code(part: str) -> str:
        return re.sub(rf"(?<![\w-])({named})(?![\w-])",
                      lambda found: _LINK.format(url=links[found.group(1)],
                                                 label=found.group(1)),
                      part)

    return "".join(part if _A_CODE_SPAN.fullmatch(part) else outside_code(part)
                   for part in _A_CODE_SPAN.split(text))


def a_line_with_a_button(said: str,
                         label: str,
                         action_id: str,
                         value: str) -> list[dict[str, Any]]:
    """A message's blocks: the line as said, and one button under it.

    The line is in the blocks as well as in the text, because a message with
    blocks shows the blocks and keeps the text for notifications and for
    clients that draw none - the same sentence twice, by Slack's own rule.
    """
    return [
        {BLOCK_TYPE: SECTION_BLOCK,
         TEXT_FIELD: {BLOCK_TYPE: _MARKDOWN_TEXT, TEXT_FIELD: said}},
        {BLOCK_TYPE: ACTIONS_BLOCK,
         ELEMENTS: [{BLOCK_TYPE: BUTTON_ELEMENT,
                     TEXT_FIELD: {BLOCK_TYPE: _PLAIN_TEXT, TEXT_FIELD: label},
                     _STYLE_FIELD: _PRIMARY_STYLE,
                     ACTION_ID: action_id,
                     VALUE: value}]}
    ]


def post_message(channel: str,
                 text: str,
                 thread_ts: str | None,
                 blocks: list[dict[str, Any]] | None,
                 *,
                 slack: WebClient) -> Posted:
    """Posts one message, answering with what came of it.

    The id is what makes an incident's war room a thread: a reply names its
    parent, and a post whose answer was discarded is a war room nothing can
    reply into. No id says the message did not arrive, and the rest of the
    answer says whether that is worth anything on a later pass.

    A `thread_ts` of `None` posts to the channel itself, which is a different act
    rather than a lesser one: a channel message reaches the channel, and a
    reply reaches the people following that thread.

    `blocks` of `None` is a message that is only its text, which is every message
    but one that asks for a press.

    Posted with no previews of what it links. Slack previews every link a
    message carries unless asked not to, so a commit named mid-sentence would
    bring a card into the war room on every line - and the postmortem's link
    would have Slack's servers fetch an internal page. Only a post can ask:
    an update takes no such argument.
    """
    try:
        # `thread_ts=None` is not the same as a thread of `None`: the SDK drops
        # an argument that is None rather than sending it, so this is the call
        # that posts to the channel. Spelled as one call rather than two, since
        # branching here would put the channel-or-thread decision in the one
        # place that has no opinion about it.
        answered = slack.chat_postMessage(channel=channel, text=text, thread_ts=thread_ts,
                                          blocks=blocks, unfurl_links=False,
                                          unfurl_media=False)
    except SlackApiError as refused:
        # A no Slack understood and answered with. Whether it is worth another
        # go is the one thing the caller cannot work out for itself, so it is
        # worked out here, where Slack's own answer is still in hand.
        return _the_refusal_in(refused, channel)
    except NOT_ANSWERED as unreachable:
        # No answer to read - the transport's own error, for a workspace never
        # reached or one whose answer was cut short. It says nothing about the
        # message, so the message is worth sending again.
        logger.warning("slack could not be reached", exc_info=True, extra={"channel": channel})

        return Posted(None, refusal=said_in_its_words(unreachable), worth_another_go=True)

    said: str | None = answered.get(_TS_FIELD)

    return Posted(said)


def update_message(channel: str,
                   ts: str,
                   text: str,
                   *,
                   slack: WebClient) -> Posted:
    """Rewrites a message Argus posted to say only `text`, answering as a post
    does.

    No blocks rather than the old ones: an update is a message's new body, and
    what this is for is taking a button away. Said with an empty list, because
    Slack keeps a message's blocks through an update that names none of its
    own only where the text is left out too - and an argument the SDK drops for
    being `None` would rely on that rule rather than say what is meant.
    """
    try:
        answered = slack.chat_update(channel=channel, ts=ts, text=text, blocks=[])
    except SlackApiError as refused:
        return _the_refusal_in(refused, channel)
    except NOT_ANSWERED as unreachable:
        logger.warning("slack could not be reached", exc_info=True, extra={"channel": channel})

        return Posted(None, refusal=said_in_its_words(unreachable), worth_another_go=True)

    said: str | None = answered.get(_TS_FIELD)

    return Posted(said)


def _the_refusal_in(refused: SlackApiError, channel: str) -> Posted:
    """A refusal read for the one thing the relay has to decide: again, or not.

    On the status rather than on Slack's word for it. A throttle is a 429 and a
    workspace in trouble is a 5xx whichever of them it is called, while every
    refusal about the message itself - a channel renamed, a token revoked, a
    bot never invited - arrives as a 200 carrying `ok: false` and is as true on
    the next pass as on this one.

    Survived is not the same as unnoticed. Nothing downstream is told until a
    failure reaches the incident's own timeline, so this line names the channel
    too: a workspace where one channel was renamed looks, from inside Argus,
    exactly like one where the token expired.
    """
    answered = refused.response
    status: int = answered.status_code
    said = str(answered.get(_ERROR_FIELD) or f"HTTP {status}")

    logger.warning("slack refused the message",
                   extra={"channel": channel, "refusal": said, "status": status})

    return Posted(
        None,
        refusal=said,
        worth_another_go=status == _THROTTLED_STATUS or status >= _SLACK_HAVING_TROUBLE
    )

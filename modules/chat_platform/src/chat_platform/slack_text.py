"""Text as Slack spells it, and the same text plain: what a person wrote read out of
Slack's spelling, and what Argus says put into it.

Slack keeps `&`, `<` and `>` for itself, so where one is only text it is written as an
entity, both ways. What stands between a real `<` and `>` is a reference - a person, a
channel, a group, everybody here, a moment, a link - which Slack draws as its name
(docs.slack.dev, "Formatting message text"). Neither spelling is anybody
else's: a message is kept, shown on a page and read by a model, and none of those draws
Slack's.
"""

from __future__ import annotations

import re
from typing import Final

# The three characters Slack reads as its own, and what each is written as where it is
# only text. The ampersand first going out, or the others' entities would be escaped
# again; and so last coming in, or a person's own `&lt;` would be read as a `<`.
_ESCAPED: Final = (("&", "&amp;"), ("<", "&lt;"), (">", "&gt;"))

# A reference, and what parts what it is to from the words it is drawn as.
_A_REFERENCE: Final = re.compile(r"<([^<>]+)>")
_DRAWN_AS: Final = "|"

# What a reference begins with where it is no link: a person's id, a channel's, or a
# word of Slack's own.
_PERSON: Final = "@"
_CHANNEL: Final = "#"
_COMMAND: Final = "!"

# Slack's own words. The first three each call on everybody they reach. A group's id
# comes after its word, and three parts after a moment's: when it is, how to draw it,
# and where it leads, which may be left out.
_EVERYBODY: Final = frozenset({"here", "channel", "everyone"})
_GROUP: Final = "subteam"
_MOMENT: Final = "date"
_BETWEEN_PARTS: Final = "^"
_PARTS_OF_A_MOMENT: Final = 3

# How an address begins, which is what Slack adds to one a person typed without it.
_A_SCHEME: Final = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*:(?://)?")


def escaped(text: str) -> str:
    """`text` with each character Slack reads as its own written as text."""
    for character, entity in _ESCAPED:
        text = text.replace(character, entity)

    return text


def as_plain_text(text: str) -> str:
    """What `text`, as Slack delivers it, says to somebody reading it.

    A person, a channel and a group by the name Slack gives, else by the id; a call on
    everybody as it is typed; a moment in the words given for a reader who cannot draw
    it; a link as its words with its address after them, or as the one where both say
    the same. A reference in none of those shapes is left as it came. Emphasis and
    emoji are as a person types them, and stay.
    """
    text = _A_REFERENCE.sub(_said, text)

    for character, entity in reversed(_ESCAPED):
        text = text.replace(entity, character)

    return text


def _said(found: re.Match[str]) -> str:
    """One reference as plain text, still escaped: its words are a person's too."""
    to, _, words = found[1].partition(_DRAWN_AS)

    if to.startswith(_COMMAND):
        return _a_command(to.removeprefix(_COMMAND), words) or found[0]

    for sign in (_PERSON, _CHANNEL):
        if to.startswith(sign):
            return _named(sign, words or to.removeprefix(sign)) or found[0]

    return _a_link(to, words)


def _a_command(command: str, words: str) -> str | None:
    """One of Slack's own words as plain text, or `None` for one not read here."""
    word, *parts = command.split(_BETWEEN_PARTS, _PARTS_OF_A_MOMENT)

    if word in _EVERYBODY:
        return _named(_PERSON, word)

    if word == _GROUP and parts:
        return _named(_PERSON, words or parts[0])

    if word == _MOMENT and words:
        return _a_link(parts[-1], words) if len(parts) == _PARTS_OF_A_MOMENT else words

    return None


def _named(sign: str, name: str) -> str | None:
    """`name` under its sign, once: Slack gives some names with it and some without.
    `None` where there is no name."""
    bare = name.removeprefix(sign)

    return f"{sign}{bare}" if bare else None


def _a_link(address: str, words: str) -> str:
    """The words with the address after them, or the words alone where they are the
    address, whole or without its scheme: that is one a person typed, and Slack made a
    link of."""
    if not words:
        return address

    if words in (address, _A_SCHEME.sub("", address)):
        return words

    return f"{words} ({address})"

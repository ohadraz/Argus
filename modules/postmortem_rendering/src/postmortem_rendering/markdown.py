"""A model's Markdown, read once for the page and the paper: what it sets apart, as
runs, and what opens an item of a list.

A mark printed is one nobody reading either was meant to see. No more is read than a
model is asked to write: code, bold, italics and a list. A heading, a link and a tag
stay the text they were written as.
"""

from __future__ import annotations

import re
from collections.abc import Iterator, Sequence
from typing import Final

from postmortem_rendering.lines import Role, Run

# Code quoted inline, between single backticks on one line, and any number of
# asterisks together. The code first, since what is inside it is no mark.
_A_MARK: Final = re.compile(r"`([^`\n]+)`|\*+")

# What each number of asterisks sets apart, either side of it. All three at once are
# bold and italic, and strong says both.
_SET_APART_BY: Final = {1: Role.EMPHASIS, 2: Role.STRONG, 3: Role.STRONG}

# An item of a list: a line opening on a dash or a star, and a space.
_A_LIST_ITEM: Final = re.compile(r"[-*] +(.*)")


def runs_of_markdown(markdown: str) -> tuple[Run, ...]:
    """The words of `markdown` as runs, each playing the part its marks give it, with
    the marks left out: code, strong, emphasis, and plain between them. Emphasis
    inside strong words is strong.

    Asterisks set something apart in pairs, around words that neither start nor end
    with a space, as CommonMark asks: "2 * 3 * 4" is a sum. One that nothing closes
    stays in the words as it came. Italics close on their own line.
    """
    marks = list(_A_MARK.finditer(markdown))
    opening, closing = _the_pairs(markdown, [mark for mark in marks if mark.group(1) is None])
    sets_apart = opening | closing

    runs: list[Run] = []
    around: list[Role] = []
    written = 0
    for mark in marks:
        is_code = mark.group(1) is not None
        if not is_code and mark.start() not in sets_apart:
            continue

        runs += _words(markdown[written:mark.start()], around)
        if is_code:
            runs.append(Run(text=mark.group(1), role=Role.CODE))
        elif mark.start() in closing:
            around.remove(_SET_APART_BY[len(mark.group())])
        else:
            around.append(_SET_APART_BY[len(mark.group())])
        written = mark.end()

    return (*runs, *_words(markdown[written:], around))


def the_item_in(line: str) -> str | None:
    """What a line of `markdown` lists, or `None` where it is no item of a list."""
    found = _A_LIST_ITEM.fullmatch(line)

    return found.group(1) if found is not None else None


def _words(said: str, around: Sequence[Role]) -> Iterator[Run]:
    if not said:
        return

    yield Run(text=said, role=(Role.STRONG if Role.STRONG in around
                               else Role.EMPHASIS if around else Role.PLAIN))


def _the_pairs(markdown: str, stars: Sequence[re.Match[str]]) -> tuple[set[int], set[int]]:
    """Where each pair of asterisks opens, and where each closes. As many close as
    opened: one asterisk never closes two."""
    opening: set[int] = set()
    closing: set[int] = set()

    for width in _SET_APART_BY:
        opened: re.Match[str] | None = None
        for mark in (found for found in stars if len(found.group()) == width):
            if (opened is not None and width == 1
                    and "\n" in markdown[opened.end():mark.start()]):
                opened = None

            before, after = markdown[:mark.start()][-1:], markdown[mark.end():mark.end() + 1]
            if opened is not None and _sits_against(before, beyond=after):
                opening.add(opened.start())
                closing.add(mark.start())
                opened = None
            elif _sits_against(after, beyond=before):
                # The nearest before a close is what it closes: one left open, as the
                # `**` of `**kwargs` is, is text.
                opened = mark

    return opening, closing


def _sits_against(character: str, *, beyond: str) -> bool:
    """Whether an asterisk sets off the words on the side `character` is on, with
    `beyond` on its other: never against a space, and against a bracket or a stop only
    where no word is beyond it. So the asterisks of `g(**kwargs)` close nothing."""
    return bool(character.strip()) and (character.isalnum() or not beyond.isalnum())

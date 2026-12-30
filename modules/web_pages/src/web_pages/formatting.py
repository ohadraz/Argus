"""How the page marks up prose it shows.

The words a value comes out as are `postmortem_rendering`'s, shared with the
PDF, and so is which of them are labels with a row to lead to and which are
names that open somewhere; what is left here is what only a page does -
writing each as an anchor in markup.
"""

from __future__ import annotations

import re
from collections.abc import Collection, Iterable, Mapping
from itertools import groupby
from typing import Final

from markupsafe import Markup, escape
from postmortem_rendering import Role, Run, runs_of_markdown, the_item_in

# What parts one paragraph of a model's Markdown from the next.
_A_BLANK_LINE: Final = re.compile(r"\n[ \t]*\n")


def with_references(prose: str, labels: Collection[str], addresses: Mapping[str, str]) -> Markup:
    """Prose with every label it cites linked to the row of that name - `C1`
    becomes `<a href="#C1">C1</a>` - and every name in `addresses` linked to
    where it opens, in a tab of its own, as every link off the page is.

    Only `labels` are linked - the ones with a row on the page - so a label
    the prose names and the page does not show stays plain text rather than
    a link to nowhere. Which words are a label or a name is
    `Run.with_references`'s to say, the same for the page as for the PDF.
    Everything else is escaped; only the links are markup.
    """
    return marked_up(Run(text=prose, role=Role.PROSE).with_references(labels, addresses))


def marked_up(runs: Iterable[Run]) -> Markup:
    """Runs `postmortem_rendering` already worded, in markup: a citation
    leading to its row, a link off the page in a tab of its own, a name said
    as one, and everything else escaped.

    For what the page shows in the postmortem's own words without being the
    postmortem - the changes the incident read, named as its rows name them."""
    return Markup("").join(_marked_up(run) for run in runs)


def from_markdown(markdown: str) -> Markup:
    """A model's Markdown in markup, through an allowlist: paragraphs, lists,
    bold, italics and code (`runs_of_markdown`) become their tags, and everything else - a link,
    a heading, a tag of the model's own - arrives as the text it was written
    as. The page marks the result safe, so anything let through here would be
    the model writing markup onto it."""
    shown: list[str] = []

    for block in _A_BLANK_LINE.split(markdown.strip()):
        for listed, run in groupby(block.splitlines(), key=_is_an_item):
            if listed:
                items = "".join(f"<li>{_inline(the_item_in(line) or '')}</li>" for line in run)
                shown.append(f"<ul>{items}</ul>")
            else:
                paragraph = "\n".join(_inline(line) for line in run)
                shown.append(f"<p>{paragraph}</p>")

    return Markup("".join(shown))


def _is_an_item(line: str) -> bool:
    """Whether a line is one item of a list."""
    return the_item_in(line) is not None


def _inline(line: str) -> Markup:
    """One line in markup, whatever it sets apart in its tag."""
    return marked_up(runs_of_markdown(line))


def _marked_up(run: Run) -> Markup:
    match run.role:
        case Role.CITATION:
            return Markup('<a href="#{0}">{1}</a>').format(run.address, run.text)
        case Role.LINK:
            off_the_page = Markup('<a href="{0}" target="_blank" rel="noopener noreferrer">{1}</a>')
            return off_the_page.format(run.address, run.text)
        case Role.CODE:
            return Markup("<code>{0}</code>").format(run.text)
        case Role.STRONG:
            return Markup("<strong>{0}</strong>").format(run.text)
        case Role.EMPHASIS:
            return Markup("<em>{0}</em>").format(run.text)
        case _:
            return escape(run.text)

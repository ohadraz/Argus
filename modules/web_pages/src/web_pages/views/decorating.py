"""What a page adds to a line that every other destination does without.

The account is the same wherever it is read. A stylesheet and an anchor are
not: Slack has neither, and a renderer that produced them anyway would make
every destination carry the page's furniture - and would put the page's
vocabulary in the one module meant to outlast the choice of destination.

So this derives both from the line. The class comes off the word the line
already marks, the link off what the line is already about, and nothing here
knows an event from another.
"""

from __future__ import annotations

from typing import Final

from incident_events import (
    ActionTaken,
    AnchoredOnTheAlarm,
    OnsetDetected,
    StatusChanged,
    VerdictReached,
    stored_kind_of,
)
from mitigation_contract import an_incident_said_short
from narration import NarrationLine
from pydantic import BaseModel

# The kinds of line the page adds something to: each the event's own, read off
# its type rather than spelled a second time, so one renamed takes its badge or
# its link with it.
_STATUS_CHANGED: Final[str] = stored_kind_of(StatusChanged)
_VERDICT_REACHED: Final[str] = stored_kind_of(VerdictReached)
_ONSET_DETECTED: Final[str] = stored_kind_of(OnsetDetected)
_ANCHORED_ON_THE_ALARM: Final[str] = stored_kind_of(AnchoredOnTheAlarm)
_ACTION_TAKEN: Final[str] = stored_kind_of(ActionTaken)

# How a marked word is dressed, by the kind of line it appears on. A status
# wears the badge the header gives it and a verdict wears red or green; every
# other marked word is a plain emphasis and wants no class at all.
_DRESSED_AS: Final = {
    _STATUS_CHANGED: "moved-to",
    _VERDICT_REACHED: "verdict"
}

# What a link beside a line says, by the kind of line. A link points at a row
# or it does not exist: "show the metrics" beside a line that just read the
# metrics takes a reader to a table they were going to scroll to anyway.
_POINTS_AT: Final = {
    _ONSET_DETECTED: "show the minute",
    _ANCHORED_ON_THE_ALARM: "show the minute",
    _ACTION_TAKEN: "the change it reverted"
}

# Which table a kind's row lives in, on the page below the account.
_ANCHORS: Final = {
    _ONSET_DETECTED: "minute",
    _ANCHORED_ON_THE_ALARM: "minute",
    _ACTION_TAKEN: "flag"
}


class RowsHeld(BaseModel):
    """What a line or a finding on the page can lead to: the minutes its
    metrics table holds, the minutes its log table holds lines for, and the
    flags its flag history holds a row for."""

    minutes: list[str]
    logged: list[str]
    flags: list[str]


class DecoratedLine(NarrationLine):
    """One line of the account, dressed for the page.

    A line with three more fields rather than a wrapper around one, so the
    template reads `line.who` and `line.emphasis_class` the same way and
    nothing downstream has to know which of the two it is holding.
    """

    # The class on the marked word. Empty where nothing is marked, or where
    # what is marked is a flag rather than a state the page has a colour for.
    emphasis_class: str = ""
    # Where the line points, when what it is about is in one of the tables
    # below it. An account that says "the incident started at 10:03" and leaves
    # a reader to find that minute is only half an account.
    link_target: str = ""
    link_label: str = ""
    # Where the marked word itself goes, when the marked word is an address.
    # Distinct from the link beside a line: that one is furniture the page adds
    # and names ("show the minute"), this one is the word already in the
    # sentence, made usable. A reader asked to select a URL and paste it has
    # been given a reason not to look.
    emphasis_href: str = ""
    # That Argus has not read the message this line tells of, where it is one a
    # person wrote and it has waited longer than reading takes. Empty on every
    # other line.
    not_read_yet: str = ""


def decorated(line: NarrationLine, *, held: RowsHeld) -> DecoratedLine:
    """One line, with the class and the link this page would give it.

    `held` is the rows the page has. A line links to a row only where there is
    one to land on, whatever kind of line it is: the metrics can stop before
    the minute the onset names, the flag history can leave out the flag an
    action moved, and a link that lands nowhere is worse than none.
    """
    target, label = _where_to_look(line, held)

    return DecoratedLine(
        **line.model_dump(exclude={"links"}),
        # No dump of a line carries these, so they are handed over beside the rest.
        tells=line.tells,
        note=line.note,
        links=line.links | _the_incident_it_leads_to(line),
        emphasis_class=_dressed_as(line),
        link_target=target,
        link_label=label,
        emphasis_href=_the_marked_word_goes_to(line)
    )


def _the_incident_it_leads_to(line: NarrationLine) -> dict[str, str]:
    """The other incident a line names, leading to that incident's page - or
    nothing, where it names none.

    Added to the links the shown line carries rather than in their place: a
    revision the same line names still leads to its commit. The word that
    leads there is the id as the line says it - whole, or said short.
    """
    if not line.names_incident:
        return {}

    said = (line.names_incident if line.names_incident in line.text
            else an_incident_said_short(line.names_incident))

    return {said: f"/incidents/{line.names_incident}"}


def _the_marked_word_goes_to(line: NarrationLine) -> str:
    """The address behind the marked word, where the word is that address or
    the name a shown line says it by and leads there with ("PR #7").

    Both conditions, because either alone is wrong. A line naming an address
    but marking something else would put the link around the wrong word, and a
    marked word on a line naming no address is prose - the refusal a failed fix
    reports - which is exactly the thing a reader must not be invited to click.
    """
    if not line.names_url or not line.emphasis or line.names_url not in (
            line.emphasis, line.links.get(line.emphasis)):
        return ""

    return line.names_url


def _dressed_as(line: NarrationLine) -> str:
    """How the marked word is styled, read off the word the line marked.

    From the line rather than from the event it came from, which is what keeps
    the two in step: the page cannot colour a status the account did not mark,
    and cannot mark one it did not colour.
    """
    dressed = _DRESSED_AS.get(line.kind)

    if dressed is None or not line.emphasis:
        return ""

    return f"{dressed} {line.emphasis.lower()}"


def _where_to_look(line: NarrationLine, held: RowsHeld) -> tuple[str, str]:
    """The row a line points at, and what the link says - or nothing, where
    the page holds no such row.

    The onset names one minute out of ninety, and finding that minute by hand
    is the work the link saves. The action names one flag, so it points at that
    flag's own row - while the history line names all of them and points at
    none, because a link that cannot say which of four rows it means is
    furniture.
    """
    label = _POINTS_AT.get(line.kind)
    row = _the_row_named_by(line)

    if label is None or not row or row not in _the_rows_of(_ANCHORS[line.kind], held):
        return "", ""

    return f"#{_ANCHORS[line.kind]}-{row}", label


def _the_rows_of(table: str, held: RowsHeld) -> list[str]:
    """The rows the page holds in the table a link's anchor names - named one
    by one, so an anchor nobody mapped fails rather than reading another's."""
    return {"minute": held.minutes, "flag": held.flags}[table]


def _the_row_named_by(line: NarrationLine) -> str:
    """The value identifying the row this line is about, or nothing.

    The onset carries its minute as a fact about the incident, and the anchor
    the minute the investigation looked from; the action marks its flag as the
    word a reader scans for. Two fields because they are two different things,
    and neither exists to be linked.
    """
    if line.kind in (_ONSET_DETECTED, _ANCHORED_ON_THE_ALARM):
        return line.names_minute

    return line.emphasis

"""What came of reading a channel that left nothing to list, in the words every
place showing it uses."""

from __future__ import annotations

from collections.abc import Collection
from typing import Final

from evidence_contract import FLAG_KINDS, ChangeKind
from investigation_contract import ChannelReading
from wording import as_a_sentence_opens

# Said in place of the log messages, by what came of reading them.
_NO_LOG_MESSAGES: Final[dict[ChannelReading, str]] = {
    ChannelReading.READ: "Read; none came back.",
    ChannelReading.ONLY_SINCE_ARGUS_ACTED: "Read; none came back.",
    ChannelReading.ONLY_NARROWED: ("Read only for the lines holding a text; none came back, and "
                                   "a line holding anything else may still have been logged."),
    ChannelReading.NOT_ASKED: "Not read.",
    ChannelReading.UNANSWERED: "Asked for; no answer came back."
}

# The deploys' one kind, as the flags have theirs (`FLAG_KINDS`).
_THE_DEPLOYS: Final = frozenset({ChangeKind.DEPLOY})

# What came of reading one kind of change, as a clause after its name.
_HOW_A_KIND_WAS_READ: Final[dict[ChannelReading, str]] = {
    ChannelReading.READ: "read, none came back",
    ChannelReading.ONLY_SINCE_ARGUS_ACTED:
        "read, only changes made since Argus first acted came back",
    ChannelReading.NOT_ASKED: "not read",
    ChannelReading.UNANSWERED: "asked for, no answer came back"
}


def changes_not_listed(deploys: ChannelReading,
                       flags: ChannelReading,
                       listed: Collection[ChangeKind]) -> str | None:
    """What is said of each kind of change with no row listed: what came of
    reading it. Nothing where both kinds have rows.

    Each kind said apart, because the walk reads the flags every time and the
    deploys only when the investigation asks, so one word for both would say
    the deploys were read whenever the flags were. And said whatever the other
    kind holds, because a list of flag changes says nothing of the deploys, and
    its reader takes them as read and ruled out when nobody asked for them.

    Here rather than with whoever shows it: the page and the brief the model writes from
    both say it (`wording`).
    """
    unlisted = [f"{name} {_HOW_A_KIND_WAS_READ[reading]}"
                for kinds, name, reading in ((_THE_DEPLOYS, "deploys", deploys),
                                             (FLAG_KINDS, "flags", flags))
                if kinds.isdisjoint(listed)]
    if not unlisted:
        return None

    return f"{as_a_sentence_opens('; '.join(unlisted))}."


def no_logs_listed(reading: ChannelReading) -> str:
    """What is said where no log message is listed: what came of reading the
    logs - here for the reason `changes_not_listed` is."""
    return _NO_LOG_MESSAGES[reading]

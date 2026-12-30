"""Which of the recorded deploys carried what a candidate blamed.

A candidate that blames a setting, or a file, names no change: what carried it is
found in what each deploy changed. The Mitigator asks so as to say which deploy to
return, and the write-up so as to say which began the incident, and both ask here,
so neither can blame a deploy the other does not.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import Final, Protocol

from evidence_contract import (
    WHAT_ENDS_A_FILE,
    ChangeEvent,
    FileRead,
    the_changed_file_it_names,
)

from change_attribution.diffs import it_carries

__all__ = [
    "Blamed",
    "names_the_change",
    "the_deploys_that_carried",
    "the_diffs_that_carry",
    "the_file_and_key"
]


class Blamed(Protocol):
    """What a candidate says did it: the thing it names, and the two states that
    thing moved between where it names them.

    Read-only, so that a candidate as it was formed and one as it was recorded
    each meet it as they stand.
    """

    @property
    def subject(self) -> str | None: ...

    @property
    def from_state(self) -> str | None: ...

    @property
    def to_state(self) -> str | None: ...


def names_the_change(blamed: Blamed, reference: str) -> bool:
    """Whether the candidate names the change `reference` is of: as its subject,
    or as a whole word of the state it moved to - a deployment's subject can be
    the investigation's wording about it, and the revision is then the state.
    Not the state it left, which names the revision before it."""
    return blamed.subject == reference or _a_word_of(blamed.to_state, reference)


def the_deploys_that_carried(blamed: Blamed,
                             deploys: Sequence[ChangeEvent],
                             changed: Mapping[str, Sequence[FileRead]],
                             *,
                             by: datetime | None) -> list[ChangeEvent]:
    """Those of `deploys`, in their order, made by `by`, whose own diff carries
    what the candidate blamed (`the_diffs_that_carry`) - whenever they were made
    where `by` is `None`. `changed` is the files each deploy changed, by its
    revision; one that is not in it was not read, and carried nothing.

    Several can carry one thing, and the diffs cannot then say which did it: what
    to make of that is the caller's.
    """
    carrying = the_diffs_that_carry(blamed, changed)

    return [deploy for deploy in deploys
            if (by is None or deploy.occurred_at <= by) and deploy.reference in carrying]


def the_diffs_that_carry(blamed: Blamed, changed: Mapping[str, Sequence[FileRead]]) -> set[str]:
    """The revisions, of those in `changed`, whose diff carries what the candidate
    blamed. Empty where it blames nothing, or names one of the two states alone.

    A setting is carried by the deploy whose diff moves it from the state the
    candidate left to the one it went to. Named with the file it lives in, it is
    looked for in that file's part of each diff alone: the same key in another
    file is another setting. Named with its file and no states, it is carried by
    the deploy that removes or adds the key's own line - and a function or a class
    named so, by the one that removes or adds a line of its definition.

    A file named alone is carried by the deploy whose diff names it among those it
    changed - or, with two states, by the one that moves exactly one of its keys
    between them. Two states that are words and no values say nothing a diff can
    be asked, and what is named with its file is then carried as with none.
    """
    subject, from_state, to_state = blamed.subject, blamed.from_state, blamed.to_state
    if subject is None or (from_state is None) != (to_state is None):
        return set()

    path, key = the_file_and_key(subject, changed)

    return {revision for revision, files in changed.items()
            if it_carries(files, path, key, from_state, to_state)}


def the_file_and_key(subject: str,
                     changed: Mapping[str, Sequence[FileRead]]) -> tuple[str | None, str]:
    """The file a subject names and the key it names in that file - `None` and
    the whole subject where it names no file.

    The file is the longest start of the subject that a diff read names among
    the files it changed, ending where the subject does or at a colon or a
    space, the rest being the key: `deploy/values-production.yaml:ports.metrics.portName`,
    `deploy/values-production.yaml cache.port`, `deploy/values-production.yaml`.

    Where no diff read names the file, a start set off from the rest by a
    colon, or holding a path's `/`, is still a file: the key is in a file no
    deploy read changed, so nothing read carried it. Read whole instead, its
    words would be found in another file's keys.
    """
    named = the_changed_file_it_names(subject, [read.path for files in changed.values()
                                                for read in files])
    if named is not None:
        return named, subject[len(named):].lstrip(WHAT_ENDS_A_FILE)

    ends = [at for at, character in enumerate(subject) if character in WHAT_ENDS_A_FILE]
    end = min(ends, default=len(subject))
    if subject[end:end + 1] == _A_FILE_S_KEY or _A_PATH_S_SEPARATOR in subject[:end]:
        return subject[:end], subject[end:].lstrip(WHAT_ENDS_A_FILE)
    return None, subject


# What says a start of the subject is a file at all, where no diff read names
# it: a colon after it, as in `deploy/values-production.yaml:ports.metrics.portName`,
# or a path's `/` inside it.
_A_FILE_S_KEY: Final = ":"
_A_PATH_S_SEPARATOR: Final = "/"


def _a_word_of(text: str | None, reference: str) -> bool:
    # Bounded by what a sha or a flag's name can be spelled with, so a short sha
    # is never found inside a long one, nor a flag inside a longer flag's name -
    # while the full stop that ends a sentence still ends the word. An empty
    # reference names nothing, and would otherwise be found between any two.
    return text is not None and reference != "" and re.search(
        rf"(?<![\w-]){re.escape(reference)}(?![\w-])", text
    ) is not None

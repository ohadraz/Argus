"""What changed between two commits, with the change itself (spec §11, §16).

`comparing.py` answers which paths differ, which is all a catch-up pass needs -
everything it names is re-read from the repository anyway. This answers what
differs inside them, for a reader who will not be re-reading anything: an
investigation deciding whether a deployment shipped bad code or bad
configuration, where the whole distinction is inside the diff.

The two part company at the ceiling, deliberately. GitHub lists at most three
hundred files for a comparison and gives no flag saying it stopped, so a pass
that read such a list as complete would index three hundred files and record the
index as current over the rest - which is why `paths_changed_between` refuses to
answer at all. An investigation has no such trap. Three hundred files *is* the
finding, and it is a finding that answers the question being asked: a deployment
that changed a repository entire certainly changed code. So the answer comes back
with the list it got and says that there were more.

No scope, and none to pass. The read tier narrows what it searches and what it
indexes to the directories holding the service's own source, which is right for
reading code and inverting here: the configuration a deployment ships lives
outside the source tree by definition, so a narrowed comparison hides the one file
that answers the question - and hides it as an empty answer, which reads as a
deployment that changed nothing.

Nothing here decides what a path *means*. Which directories hold configuration
belongs to the repository being read and differs between repositories, so a path
labelled "code" or "config" here would be this module deciding something it cannot
know - wrongly, the first time somebody keeps their values beside their source.
"""

from __future__ import annotations

import re
from typing import Final

from evidence_contract import FileStatus

from code_host.failures import RepositoryUnreadable
from code_host.github.api import GitHubApi
from code_host.github.comparing import (
    AHEAD,
    BEHIND,
    DIVERGED,
    IDENTICAL,
    MOST_FILES_A_COMPARISON_LISTS,
    ComparedFile,
    Comparison,
    comparison_of,
    files_listed_in,
)
from code_host.github.settings import GitHubReadSettings
from code_host.port import ChangedFile, Relation, SourceDifference

# GitHub's words for what became of a file, every one it documents.
ADDED_FILE: Final = "added"
REMOVED_FILE: Final = "removed"
MODIFIED_FILE: Final = "modified"
RENAMED_FILE: Final = "renamed"
COPIED_FILE: Final = "copied"
CHANGED_FILE: Final = "changed"
UNCHANGED_FILE: Final = "unchanged"

# How a patch says what it is a patch of: a hunk's header, its lines out and
# in, and git's note that a line ends without one - which belongs to the line
# before it.
_A_HUNK_HEADER: Final = re.compile(r"@@ -(\S+) \+(\S+) @@(.*)")
_A_LINE_TAKEN_OUT: Final = "-"
_A_LINE_PUT_IN: Final = "+"
_NO_NEWLINE: Final = "\\"

COMPARISON_TIMEOUT_SECONDS: Final = 20.0

# GitHub's words for how two commits stand, each as Argus's own. The same four
# words, so nothing said about a comparison changes by passing through here.
_RELATIONS: Final = {
    AHEAD: Relation.AHEAD,
    IDENTICAL: Relation.IDENTICAL,
    BEHIND: Relation.BEHIND,
    DIVERGED: Relation.DIVERGED
}

# And its words for what became of a file, each as Argus's own.
_STATUSES: Final = {
    ADDED_FILE: FileStatus.ADDED,
    REMOVED_FILE: FileStatus.REMOVED,
    MODIFIED_FILE: FileStatus.MODIFIED,
    RENAMED_FILE: FileStatus.RENAMED,
    COPIED_FILE: FileStatus.COPIED,
    CHANGED_FILE: FileStatus.CHANGED,
    UNCHANGED_FILE: FileStatus.UNCHANGED
}

# How a file is turned round, read in the other direction: one side added what the
# other removed. A rename goes back and a copy is removed, which is more than a word
# (`_as_the_deploy_did_it`), and every other status reads the same either way.
_TURNED_ROUND: Final = {
    FileStatus.ADDED: FileStatus.REMOVED,
    FileStatus.REMOVED: FileStatus.ADDED
}


def the_difference_between(base: str,
                           head: str,
                           settings: GitHubReadSettings,
                           github: GitHubApi,
                           *,
                           repository: str) -> SourceDifference:
    """Every file that differs between the two commits, and what changed in each.

    Ordered, and it matters: reversed, the difference describes putting a
    deployment back rather than making it, and a port that moved reads as a port
    that was fixed.

    Raises `RepositoryUnreadable` when the comparison could not be made, for the
    reason every other reader here does. "This deployment changed nothing" rules a
    deployment out as a cause, and a repository nobody could reach supports no such
    conclusion - so it must not arrive looking like one that does.

    A longer timeout than `paths_changed_between`'s, because the answer is larger
    by the size of every patch in it and a comparison that arrives slowly is still
    the answer somebody is waiting for.

    Where `head` is not ahead of `base` - a deploy back to an earlier revision,
    or from a branch cut before the one that ran - asked the other way round as
    well. GitHub lists what the head changed since the two lines parted, and a
    deploy back to an ancestor changed nothing since then: listed alone, it read
    as a deploy that changed no file at all, which rules it out as a cause. So
    would one whose answer never says how the two stand, or has a null where its
    files go: an answer out of the shape GitHub documents is refused. One that
    leaves its files out, as GitHub may, is said to have a side it did not list.
    """
    compared = _compared(base, head, settings, github, repository=repository)
    listed = files_listed_in(compared)
    away = (files_listed_in(_compared(head, base, settings, github, repository=repository))
            if compared.relation in (BEHIND, DIVERGED) else [])

    return SourceDifference(
        base=base,
        head=head,
        files=tuple(_a_changed_file_from(entry) for entry in listed or ()),
        more_files_than_listed=any(len(side or ()) >= MOST_FILES_A_COMPARISON_LISTS
                                   for side in (listed, away)),
        has_an_unlisted_side=listed is None or away is None,
        relation=_RELATIONS.get(compared.relation),
        merge_base=compared.merge_base.sha if compared.merge_base is not None else None,
        taken_away=tuple(_as_the_deploy_did_it(_a_changed_file_from(entry))
                         for entry in away or ())
    )


def _compared(base: str,
              head: str,
              settings: GitHubReadSettings,
              github: GitHubApi,
              *,
              repository: str) -> Comparison:
    """GitHub's comparison of the two commits (`comparison_of`), which this reader
    cannot do without: a repository that holds no such commit is refused too, as a
    deployment whose change nobody can read."""
    reading = f"read what changed between [{base}] and [{head}] in [{repository}]"
    compared = comparison_of(base, head, settings, github, repository=repository,
                             timeout=COMPARISON_TIMEOUT_SECONDS,
                             failing_to=reading)

    if compared is None:
        raise RepositoryUnreadable(
            f"could not {reading}: the repository holds no commit by one of those names"
        )

    return compared


def _as_the_deploy_did_it(changed: ChangedFile) -> ChangedFile:
    """A file the base's side changed, read the other way round: as the
    deploy that does not have that change did it to the file.

    Added becomes removed and removed added, a rename goes back to where it
    came from, and the patch is put the other way round - so a port the base's
    side moved reads as the port the deploy put back, never as one it moved.

    A copy is removed, with no patch: its patch is how the copy differed from
    its source, which turned round is not what removing it took out.
    """
    if changed.status is FileStatus.COPIED:
        return ChangedFile(path=changed.path, status=FileStatus.REMOVED,
                           copied_from=changed.previous_path)

    renamed = changed.status is FileStatus.RENAMED and changed.previous_path is not None

    return ChangedFile(
        path=changed.previous_path if renamed and changed.previous_path else changed.path,
        status=_TURNED_ROUND.get(changed.status, changed.status),
        patch=_the_other_way_round(changed.patch) if changed.patch is not None else None,
        previous_path=changed.path if renamed else changed.previous_path,
        lines_changed=changed.lines_changed
    )


def _the_other_way_round(patch: str) -> str:
    """A patch read in the other direction, as git writes one.

    Each hunk's two ranges change places, and in every run of changes the
    lines put in become the lines taken out and set first, as git sets what a
    change takes out before what it puts in. A "no newline" note stays with
    the line it is about.
    """
    said: list[str] = []
    taken_out: list[list[str]] = []
    put_in: list[list[str]] = []
    last: list[str] | None = None

    for line in patch.split("\n"):
        if line.startswith(_NO_NEWLINE) and last is not None:
            last.append(line)
            continue

        if line.startswith(_A_LINE_TAKEN_OUT):
            last = [f"{_A_LINE_PUT_IN}{line[1:]}"]
            put_in.append(last)
            continue

        if line.startswith(_A_LINE_PUT_IN):
            last = [f"{_A_LINE_TAKEN_OUT}{line[1:]}"]
            taken_out.append(last)
            continue

        said.extend(each for change in (*taken_out, *put_in) for each in change)
        taken_out, put_in, last = [], [], None
        header = _A_HUNK_HEADER.fullmatch(line)
        said.append(f"@@ -{header[2]} +{header[1]} @@{header[3]}" if header else line)

    said.extend(each for change in (*taken_out, *put_in) for each in change)

    return "\n".join(said)


def _a_changed_file_from(listed: ComparedFile) -> ChangedFile:
    """One file GitHub's comparison lists, in the port's own shape.

    Raises `RepositoryUnreadable` for a word of GitHub's that it does not document. Here
    and not in `ComparedFile`, since only this reader reads the word: the index asks for
    the paths alone, and may not stop for one.
    """
    status = _STATUSES.get(listed.status)
    if status is None:
        raise RepositoryUnreadable("could not read what changed: GitHub's answer gives a file "
                                   "a status GitHub does not document")

    return ChangedFile(path=listed.path, status=status, patch=listed.patch,
                       previous_path=listed.previous_path, lines_changed=listed.lines_changed)

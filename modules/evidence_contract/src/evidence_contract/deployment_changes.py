"""What one deployment changed, as the read tier says it.

Here rather than in the read tier because three parties name it: the server that
says it, the client that carries it, and the Investigator that shows the lines
to a model and keeps the rest for the write-up.

A value rather than lines: each file the comparison named, with its status and
its patch, under the sentence saying which side of the comparison it is on. The
lines the model reads are rendered from it (`DeploymentChanges.said`), in a
layout declared once here, and every reader that has to find a file or a hunk
asks the value instead of parsing the lines back.
"""

from __future__ import annotations

from enum import StrEnum
from typing import Final

from core import Moment
from pydantic import BaseModel, ConfigDict, model_validator

# How `DeploymentChanges.said` sets out a diff: every line under the one naming
# its file set in by two spaces - its patch lines, or the notice that it has
# none - and a hunk opened by git's `@@` line. Public because the lines are
# stored whole and read back as words by those that hold no value behind them:
# what a patch line quotes, and which revision the first line names.
PATCH_LINE_INDENT: Final = "  "
HUNK_HEADER: Final = "@@"


# What is said of two deployments of one revision. Only what the history shows: that the
# source applied differs and the revision does not. Not who changed it, nor that anything
# came of it. One spelling, because the read tier says it of a deployment's changes and
# the Investigator of a rollout, and both are of the same two deployments.
ONE_REVISION_TWICE: Final = (
    "Both deployments are of the same revision: what changed between them is the "
    "application's own settings on the deployment platform, which no comparison of "
    "revisions can show."
)


class FileStatus(StrEnum):
    """What became of a file between the two revisions a comparison is of. A code
    host's adapter turns its host's word into one of these, and a model reads it."""

    ADDED = "added"
    REMOVED = "removed"
    MODIFIED = "modified"
    RENAMED = "renamed"
    COPIED = "copied"
    CHANGED = "changed"
    UNCHANGED = "unchanged"


def a_changed_file_line(status: FileStatus, path: str) -> str:
    """The line of `DeploymentChanges.said` naming one file the diff changed:
    what became of it - one word, as `modified` - and then its path."""
    return f"{status} {path}"


class DeploymentComparison(StrEnum):
    """Whether a deployment was compared against the one deployed before it -
    and, where it was not, why: no deployment has the revision asked about, none
    came before it in the history, Argus was given no repository for the service, or
    the two are not known as commits of one repository Argus can read - a chart's
    version is none, and manifests moved to another repository are in two.

    Or the one before it was of the same revision, and what it changed is the
    application's own settings on the deployment platform, which are in no file. A
    comparison that comes with that one is of the change of revision before it."""

    COMPARED = "compared"
    NOT_DEPLOYED = "not-deployed"
    NOTHING_BEFORE_IT = "nothing-before-it"
    NO_REPOSITORY = "no-repository"
    NO_COMMIT = "no-commit"
    SAME_REVISION = "same-revision"


class NoDiff(StrEnum):
    """Why a file the comparison named carries no patch: it was a copy, which
    the comparison shows only against its source, or it is one the deployment made,
    or was moved, and the comparison counts no line of it changed; or the comparison
    carried none - a file that is not text, or a change too large to list."""

    COPY = "copy"
    MOVED = "moved"
    NONE_CARRIED = "none-carried"


class FileRead(BaseModel):
    """One file the comparison named: its status, its path, and its patch's
    lines - or why it has none (`no_diff`), or neither, where the answer's
    budget for patch lines ran out before it and it is named alone. A renamed one says
    where it was as well (`moved_from`), whether or not it was also edited."""

    model_config = ConfigDict(frozen=True)

    path: str
    status: FileStatus
    patch: list[str] | None = None
    no_diff: NoDiff | None = None
    copied_from: str | None = None
    moved_from: str | None = None

    @model_validator(mode="after")
    def _says_one_thing_of_its_patch(self) -> FileRead:
        """A patch, or why there is none, never both; the file it was
        copied from only on a copy, which always names it; and where it was only on a
        file that was renamed, which one with no diff for having been moved always
        says."""
        if self.patch is not None and self.no_diff is not None:
            raise ValueError(f"[{self.path}] carries a patch and says it has none")
        if (self.no_diff is NoDiff.COPY) != (self.copied_from is not None):
            raise ValueError(f"[{self.path}] names the file it was copied from only where it "
                             f"is a copy, and says {self.no_diff!r} with {self.copied_from!r}")
        if self.moved_from is not None and self.status is not FileStatus.RENAMED:
            raise ValueError(f"[{self.path}] was not renamed, and says it was moved from "
                             f"{self.moved_from!r}")
        if self.no_diff is NoDiff.MOVED and self.moved_from is None:
            raise ValueError(f"[{self.path}] has no diff for having been moved, and does not "
                             f"say from where")
        return self

    @property
    def hunks(self) -> list[list[str]]:
        """The patch cut into its hunks: each a run of patch lines with their
        marker, the `@@` line that opens one not among them - its text is git's
        nearest section line before the hunk, and a line inside it can be in
        another. No hunk where there is no patch."""
        hunks: list[list[str]] = []
        current: list[str] | None = None
        for line in self.patch or []:
            if current is None or line.startswith(HUNK_HEADER):
                current = []
                hunks.append(current)
            if not line.startswith(HUNK_HEADER):
                current.append(line)

        return hunks

    @property
    def said(self) -> list[str]:
        """The file as the lines say it: the line naming it, and under it where it
        was, if it was moved, and its patch, or the notice that it has none."""
        named = [a_changed_file_line(self.status, self.path)]

        if self.no_diff is NoDiff.MOVED:
            return [*named, f"{PATCH_LINE_INDENT}(no diff: it was moved from {self.moved_from}, "
                            f"and the comparison counts no line of it changed)"]

        if self.moved_from is not None:
            named.append(f"{PATCH_LINE_INDENT}(it was moved from {self.moved_from})")

        # A copy the deployment made still is one. The one it took away was.
        if self.no_diff is NoDiff.COPY and self.status is FileStatus.COPIED:
            return [*named, f"{PATCH_LINE_INDENT}(no diff: it is a copy of {self.copied_from}, "
                            f"and the comparison counts no line of it changed)"]

        if self.no_diff is NoDiff.COPY:
            return [*named, f"{PATCH_LINE_INDENT}(no diff: it was a copy of {self.copied_from}, "
                            f"and the comparison shows only how the copy differed from it)"]

        if self.no_diff is NoDiff.NONE_CARRIED:
            return [*named, f"{PATCH_LINE_INDENT}(no diff: the comparison carries none for this "
                            "file - it is not text, or its change was too large to list)"]

        return [*named, *(f"{PATCH_LINE_INDENT}{line}" for line in self.patch or [])]


class Side(BaseModel):
    """One side of a comparison: the sentence saying what it is - none for a
    deploy ahead of the one before it, which is said as it always was - and the
    files on it, in the order the comparison named them."""

    model_config = ConfigDict(frozen=True)

    sentence: str | None = None
    files: list[FileRead] = []


class DeploymentChanges(BaseModel):
    """What one deployment changed: the opening lines - the header naming both
    revisions, or the one answer that is no comparison - the sides of the
    comparison, and the notices of what one answer could not carry; whether
    they name every file its revision differs in from the one deployed before
    it; and whether there was a comparison behind them at all.

    `lists_every_file` is what lets a reader say of a file the lines do not
    name that it is as it was at the revision compared against - true only
    where nothing was cut off, on either side of the comparison, and every file
    found was named. An answer of no files is one listing every file there is;
    an answer with no comparison behind it - no such deployment, none before it,
    or no commits of one repository to compare - lists none, and says nothing of any
    file.

    `comparison` is what tells those two apart: only a comparison is a diff,
    and every reader but the model says the others in its own words. Compared
    by default, as every answer carried before it was claimed to be.

    `deployed_at` is when the deployment it answers about landed - the latest of the
    revision, a sync made again with nothing changed being none. What ties the answer
    to one of the changes read, where a revision was deployed more than once. `None`
    where no deployment has the revision, or the answer was given before it was said.

    Every part defaulted, because a walk's saved state holds one and no step brings a
    saved state up: one written before they were carried revives as an answer naming no
    file, which credits no deploy.
    """

    opening: list[str] = []
    sides: list[Side] = []
    notices: list[str] = []
    lists_every_file: bool = False
    comparison: DeploymentComparison = DeploymentComparison.COMPARED
    deployed_at: Moment | None = None

    @property
    def said(self) -> list[str]:
        """The lines a model reads: the opening, each side's sentence and its
        files, and the notices - the one rendering of the value, so the lines
        and what a reader asks of the value never disagree."""
        return [*self.opening,
                *(line for side in self.sides
                  for line in ([side.sentence] if side.sentence is not None else [])
                  + [said for read in side.files for said in read.said]),
                *self.notices]

    @property
    def files(self) -> list[FileRead]:
        """Every file the comparison named, both sides, in order - a file both
        sides changed listed twice, once on each."""
        return [read for side in self.sides for read in side.files]


def the_changed_file_it_names(subject: str, paths: list[str]) -> str | None:
    """The file `subject` names among `paths` - the files a diff changed - or
    `None` where it names none.

    The longest start of the subject that is one of them, ending where the
    subject does or at a colon or a space: a setting is named with the file it
    lives in, and a path can hold a space of its own. Declared once, because
    the walk and the write-up both find the deploy that carried a file by it,
    and a subject read two ways would credit two different deploys."""
    ends = [at for at, character in enumerate(subject) if character in WHAT_ENDS_A_FILE]
    for end in sorted([*ends, len(subject)], reverse=True):
        if subject[:end] in paths:
            return subject[:end]

    return None


# What sets a file off from the key in it, where a setting is named with the
# file it lives in: `deploy/values-production.yaml:cache.port`, or the same
# with a space.
WHAT_ENDS_A_FILE: Final = ": "

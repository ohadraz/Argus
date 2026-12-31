"""What one deployment changed, read as evidence (spec §16).

The only retrieval channel that answers about a change rather than about the service.
Two sources meet here and neither leaves the tier: the deployment history says which
revision was running before the one being asked about, and the repository says what
differs between the two. A caller names one revision and learns what landed.

It exists for one distinction nothing else here can make. A bad deployment and a
broken configuration arrive the same way, move the same signals, and are put right
the same way - and what separates them is whether the commit that landed touched
source code or the values it shipped with. The deploy summary cannot say: an
application syncs from one directory for the life of the application, so every
deployment of the shop reports `deploy`, the ones that rewrote source included.
That was tried, and a paid walk read the path exactly as instructed and reached
the wrong answer.

Nothing here decides what a path *means*. Which directories hold configuration
belongs to the repository being read, so a path labelled "code" or "config" would
be this module deciding something it cannot know - wrongly, the first time
somebody keeps their values beside their source. It says what changed and leaves
the reading to whoever weighs causes.

No scope, and the omission is load-bearing. A repository's `source_paths` narrow what
this tier searches and indexes to the directories holding the service itself,
which is right for reading code and inverting here: the configuration a deployment
ships lives outside the source tree by definition, so a narrowed comparison hides
the one file that answers the question - and hides it as a deployment that changed
nothing, which is not a weaker answer than the truth but its opposite.
"""

from __future__ import annotations

from typing import Final

from code_host import ChangedFile, CodeHostReads, Relation, SourceDifference
from deployment_platform import DeploymentPlatformReads
from evidence_contract import (
    ONE_REVISION_TWICE,
    ChangeEvent,
    DeploymentChanges,
    DeploymentComparison,
    FileRead,
    FileStatus,
    NoDiff,
    Side,
)
from target_repository import TargetRepository

from read_mcp_server.deploy_history import the_revisions_deployed

# How many changed files one answer names. A name is one short line and is what
# tells code from configuration, so this is deliberately generous - and it lands
# where the comparison's own listing ceiling does, because a bound this tier holds
# should not depend on the source happening to hold one.
MOST_FILES_NAMED: Final = 300

# How many lines of diff one answer carries, across every file in it. The bound
# that actually protects a turn: names are cheap and diffs are not, so when this
# is spent the diffs stop and the names go on. A reader still learns which files
# changed, which is the whole of the distinction this channel exists for.
MOST_PATCH_LINES_ALL_TOLD: Final = 200


def what_a_deployment_changed(service: str,
                              revision: str,
                              *,
                              platform: DeploymentPlatformReads,
                              code: CodeHostReads,
                              repository: TargetRepository | None) -> DeploymentChanges:
    """What the deployment of `revision` changed, as lines a model reads - and
    whether they name every file it changed, which only a comparison can say.

    The revision is the only subject. What it is compared against is found here,
    in the deployment history, and not asked of the caller: the revision deployed
    before this one is in that history and in nothing the caller has seen, so a
    caller supplying it would be supplying a guess - and a comparison against a
    guessed base describes the wrong change in exactly the shape the right one has.
    `repository` is the one that holds the service's source, or `None` where Argus
    was given none for it. The two are compared in the one they were deployed from,
    which the history says and which is another where the manifests have their own.

    Six answers come back as prose rather than as a failure, because each is a
    fact rather than a failure to read one, and each
    leaves the caller with a different next move: a revision no deployment has, a
    deployment of the settings alone, a
    deployment with nothing before it, a service Argus has no repository for, two
    revisions not known as commits of one repository, and a deployment that changed
    nothing. The two before the last are said only of a deployment there is
    something to compare with, since the ones before them are true whoever asks. That a
    deployment changed nothing is a conclusion something acts on - it rules the
    deployment out - which is exactly why a repository that could not be compared raises instead.

    The deployment answered about is the latest of the revision, and the answer says
    when it landed.
    """
    deployed = the_revisions_deployed(service, platform=platform, code=code)

    # A feature flag has no revision and no repository behind it, so a flag's name
    # arriving here is a caller having read one channel's answer into the other's
    # argument. Not told which channel to ask: whoever offers a model its tools names them.
    if revision not in {deploy.reference for deploy in deployed}:
        return DeploymentChanges(opening=[
            f"No deployment of {service} has revision [{revision}]. The "
            f"deployment history holds "
            f"{[deploy.reference for deploy in deployed] or 'no deployment at all'}"
            f". If [{revision}] names a feature flag rather than a deployment, "
            f"it has no revision and no diff to read."
        ], lists_every_file=False, comparison=DeploymentComparison.NOT_DEPLOYED)

    latest = _the_latest_of(revision, deployed)
    before, put_there = _the_change_of_revision_to(revision, deployed)
    answer = _what_the_change_of_revision_brought if put_there is latest else _of_the_settings_alone

    return answer(service, before, put_there, code=code, repository=repository) \
        .model_copy(update={"deployed_at": latest.occurred_at})


def _what_the_change_of_revision_brought(service: str,
                                         before: ChangeEvent | None,
                                         put_there: ChangeEvent,
                                         *,
                                         code: CodeHostReads,
                                         repository: TargetRepository | None) -> DeploymentChanges:
    """What `put_there` changed, compared against `before`, which it replaced - or why the
    two were not compared, `before` being `None` where nothing ran before it."""
    revision = put_there.reference

    if before is None:
        return DeploymentChanges(opening=[
            f"Revision [{revision}] is the earliest deployment of {service} the "
            f"history holds, so there is no earlier deployment to compare it "
            f"against. What it changed cannot be read; what it shipped can, by "
            f"reading the repository at that revision."
        ], lists_every_file=False, comparison=DeploymentComparison.NOTHING_BEFORE_IT)

    if repository is None:
        return DeploymentChanges(opening=[
            f"Revision [{revision}] is a deployment of {service}, but Argus was "
            f"given no repository for that service, so what it changed cannot be "
            f"read. That says nothing for or against this deployment as the cause."
        ], lists_every_file=False, comparison=DeploymentComparison.NO_REPOSITORY)

    deployed_from = _the_one_repository_of(before, put_there)

    if deployed_from is None:
        return DeploymentChanges(opening=[
            f"Revision [{revision}] is a deployment of {service}, but it and the "
            f"revision deployed before it, [{before.reference}], are not known as two "
            f"commits of one repository Argus can read, so what it changed cannot be "
            f"compared. That says nothing for or against this deployment as the cause."
        ], lists_every_file=False, comparison=DeploymentComparison.NO_COMMIT)

    difference = code.difference_between(before.reference, revision, repository=deployed_from)

    return _said(service, difference)


def _of_the_settings_alone(service: str,
                           before: ChangeEvent | None,
                           put_there: ChangeEvent,
                           *,
                           code: CodeHostReads,
                           repository: TargetRepository | None) -> DeploymentChanges:
    """What a deployment that replaced another of its own revision changed, which is no
    file - and then what `put_there`, the deployment that brought the revision, changed
    against `before`, or why that was not compared.

    In that order, and with each said to be of its own deployment. Given the diff
    alone, a reader takes the files in it for what the latest deployment changed.

    No answer of it claims to list every file: a reader told so says that a setting no
    file names is as it was, and this one is on the platform. With no advice and no
    brackets, since the write-up shows the lines as they are.
    """
    revision = put_there.reference
    opening = [f"Deployment of revision {revision} to {service}, which replaced another "
               f"deployment there. {ONE_REVISION_TWICE}"]
    sides: list[Side] = []
    notices: list[str] = []

    if before is None:
        opening.append("The history holds no deployment of another revision before them, so "
                       "there is no change of revision to compare.")
    elif (repository is None
          or (deployed_from := _the_one_repository_of(before, put_there)) is None):
        why = (f"Argus was given no repository for {service}." if repository is None
               else "the two are not known as two commits of one repository Argus can read.")
        opening.append(f"The change of revision before it, from {before.reference} to "
                       f"{revision}, was not compared: {why}")
    else:
        brought = _said(service, code.difference_between(before.reference, revision,
                                                         repository=deployed_from))
        opening += [f"What follows is of the deployment that put {revision} in the place of "
                    f"another revision, and not of the latest one.", *brought.opening]
        sides, notices = brought.sides, brought.notices

    return DeploymentChanges(opening=opening,
                             sides=sides,
                             notices=notices,
                             lists_every_file=False,
                             comparison=DeploymentComparison.SAME_REVISION)


def _the_latest_of(revision: str, deployed: list[ChangeEvent]) -> ChangeEvent:
    """The latest deployment of `revision`, which `deployed`, oldest first, holds."""
    return next(deploy for deploy in reversed(deployed) if deploy.reference == revision)


def _the_one_repository_of(before: ChangeEvent, after: ChangeEvent) -> str | None:
    """The repository both were deployed from, by owner and name, or `None` where
    either came from none that is known, or each from another. In whichever case each
    was written, since a code host takes both for one."""
    if before.revision_source is None or after.revision_source is None:
        return None

    deployed_from = after.revision_source.repository

    if before.revision_source.repository.casefold() != deployed_from.casefold():
        return None

    return deployed_from


def _the_change_of_revision_to(revision: str, deployed: list[ChangeEvent]
                               ) -> tuple[ChangeEvent | None, ChangeEvent]:
    """The deployment that put `revision` in the place of another the latest time it
    went out, after the one it replaced - `None` where nothing else ran before it.
    `deployed` is oldest first and holds it.

    Not always the latest deployment of it: a source edited at one revision is a
    deployment of its own, and the one before it is of that very revision - which
    compared with itself changed nothing, and would be ruled out.
    """
    first = max(position for position, deploy in enumerate(deployed)
                if deploy.reference == revision)
    while first and deployed[first - 1].reference == revision:
        first -= 1

    return deployed[first - 1] if first else None, deployed[first]


def _said(service: str, difference: SourceDifference) -> DeploymentChanges:
    """One comparison as lines, bounded, with every bound it hit stated.

    The header names both revisions. What reads this is a model rather than the
    caller that asked, and a diff that does not say what it is a diff of is one the
    reader has to trust it was handed correctly.

    Names first and diffs second, per file, so that a budget running out costs the
    diffs and never the names. Which files a deployment touched is the answer to
    the question this channel is for; what changed inside them is how a reader
    becomes sure of it.

    A deploy that is not ahead of the one before it is said by how it stands to
    it, and what it took away before what it brought (`_the_sides`). The budgets
    count both sides, in that order.

    Said to have changed no file only where the comparison listed everything it
    found: one that came with no list of them rules nothing out.
    """
    opening = [
        f"Deployment of revision {difference.head} to {service}, compared against "
        f"{difference.base} - the revision deployed before it."
    ]

    if (not difference.files and not difference.taken_away
            and not difference.has_an_unlisted_side):
        opening.append(
            "It changed no file at all: the two revisions are identical, so "
            "nothing this deployment carried can account for the symptoms."
        )

        return DeploymentChanges(opening=opening, lists_every_file=True)

    files_left = MOST_FILES_NAMED
    lines_left = MOST_PATCH_LINES_ALL_TOLD
    unnamed = 0
    unshown = 0
    sides = []

    for sentence, files in _the_sides(difference):
        named = []

        for changed in files:
            if not files_left:
                unnamed += 1
                continue

            files_left -= 1

            moved_from = (changed.previous_path if changed.status is FileStatus.RENAMED
                          else None)

            if changed.patch is None:
                no_diff = _why_there_is_no_diff(changed)
                named.append(FileRead(path=changed.path, status=changed.status,
                                      no_diff=no_diff, moved_from=moved_from,
                                      copied_from=(changed.copied_from or changed.previous_path
                                                   if no_diff is NoDiff.COPY else None)))
                continue

            patch = changed.patch.splitlines()

            # Named alone where its diff does not fit: which files a deployment
            # touched is what this channel is for, and the notice below says how
            # many went unshown.
            if len(patch) > lines_left:
                unshown += 1
                named.append(FileRead(path=changed.path, status=changed.status,
                                      moved_from=moved_from))
                continue

            named.append(FileRead(path=changed.path, status=changed.status, patch=patch,
                                  moved_from=moved_from))
            lines_left -= len(patch)

        sides.append(Side(sentence=sentence, files=named))

    return DeploymentChanges(
        opening=opening,
        sides=sides,
        notices=_whatever_was_left_out(difference, unnamed, unshown),
        lists_every_file=(not difference.more_files_than_listed
                          and not difference.has_an_unlisted_side
                          and not unnamed)
    )


def _why_there_is_no_diff(changed: ChangedFile) -> NoDiff:
    """Why a file the comparison carries no patch for has none.

    Moved, or a copy, where the host names the other path and counts no line changed.
    By its count and never by the patch alone: the host leaves the patch out of a file
    whose change is too large as well, and of one that is not text. A count it did not
    give is not a count of none.
    """
    if changed.copied_from is not None:
        return NoDiff.COPY

    if changed.previous_path is not None and changed.lines_changed == 0:
        if changed.status is FileStatus.RENAMED:
            return NoDiff.MOVED
        if changed.status is FileStatus.COPIED:
            return NoDiff.COPY

    return NoDiff.NONE_CARRIED


def _the_sides(difference: SourceDifference) -> list[tuple[str | None, tuple[ChangedFile, ...]]]:
    """The files the comparison found, each side under the sentence saying what
    it is - and one side with nothing to say of it, for a deploy ahead of the
    one before it, which is said as it always was.

    What a deploy took away before what it brought: a file both sides changed
    is listed twice, and its two patches compose only in the deploy's own
    order - back to where the two lines part, then on to what it deployed.
    """
    base, head = difference.base, difference.head

    if difference.relation is Relation.BEHIND:
        return [(f"It went back: {head} is in the history of {base}, so it brought nothing "
                 f"{base} did not have, and took away what {base} had changed since {head}:",
                 difference.taken_away)]

    if difference.relation is not Relation.DIVERGED:
        return [(None, difference.files)]

    # Never "part at None": a model told that goes looking for the commit.
    apart = (f"The two revisions are on lines of history that part at {difference.merge_base}."
             if difference.merge_base is not None
             else "The two revisions are on lines of history that have parted.")
    took_away = f"took away what {base} had changed since then:"
    brought = f"brought what {head} changed since then:"

    if not difference.taken_away:
        return [(f"{apart} It {brought}", difference.files)]

    if not difference.files:
        return [(f"{apart} It {took_away}", difference.taken_away)]

    return [(f"{apart} It {took_away}", difference.taken_away),
            (f"and {brought}", difference.files)]


def _whatever_was_left_out(difference: SourceDifference,
                           unnamed: int,
                           unshown: int) -> list[str]:
    """The notices, which are the half of a bound that makes it honest.

    A short answer and a shortened answer look the same, so every one of these
    says which of the two this is. Without them a deployment that rewrote a
    repository arrives as one that touched the handful of files that happened to
    fit, and a cause gets attributed to the last of them.
    """
    notices = []

    if difference.has_an_unlisted_side:
        # Not that it changed a great deal, which a list that never came does
        # not say.
        notices.append(
            "The comparison does not say which files it found, so what else this "
            "deployment changed is not known."
            if difference.files or difference.taken_away else
            "The comparison does not say which files it found, so what this "
            "deployment changed is not known."
        )

    if difference.more_files_than_listed:
        notices.append(
            "... and more, not listed: the comparison reports more changed files "
            "than it will name, so what is above is not all of it - this "
            "deployment changed a great deal."
        )
    elif unnamed:
        notices.append(
            f"... and {unnamed} more files, not "
            f"named: this deployment changed more files than one answer carries, "
            f"so what is above is not all of it."
        )

    if unshown:
        notices.append(
            f"... and the changes to {unshown} more files, not shown: the diffs "
            f"above reached the {MOST_PATCH_LINES_ALL_TOLD} lines one answer "
            f"carries. Those files are named above; what changed inside them is "
            f"not here."
        )

    return notices

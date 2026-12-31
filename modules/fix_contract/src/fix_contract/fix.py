from __future__ import annotations

from enum import StrEnum
from typing import Protocol, Self

from pydantic import BaseModel, model_validator

from fix_contract.pull_request import OpenedPullRequest


class FixOutcome(StrEnum):
    """How Code-Fix's turn ended (spec §7.4).

    Seven answers rather than a pull request and its absence. Six of these
    carry no proposal and they mean different things: `not-warranted` is a
    verdict on the code - Argus read it and there was nothing there to change -
    where `not-possible` is a repository that refused, or one declared with
    directories that hold no file, which somebody can go and repair, and
    `not-answered` is Argus running out of turns mid-read,
    which is a budget that was too small rather than anything about the
    service. A reader told only that there is no pull request cannot tell those
    apart, and one live incident spent twelve turns exploring and was recorded
    as having found no fix - a statement about the budget dressed as a verdict.

    `declined` is the model itself saying no, and it is none of those
    three. Nothing is broken, so there is nothing to go and repair; the code
    was never judged, so no verdict was reached; and more turns cannot help,
    because the same question over the same code is declined again. It shared
    `not-possible`'s sentence until somebody noticed that "could not propose a
    fix" sends a reader hunting for an outage that never happened.

    A value rather than a sentence, for the reason `Verdict` is one: the page,
    the relay and the postmortem all have to recognise which of them
    happened, and three readers matching on prose are three readers who will
    eventually match on different prose.

    `not-opened` is a fix the model wrote and said helps nobody until code
    outside the repository changes too. It is neither a proposal - merged
    alone it spares no one - nor `not-warranted`, which would close the
    question the fix answers.

    `no-repository` is a service whose repository Argus was never given. Nothing
    refused, as it does under `not-possible`: nothing was asked, no code was read
    and no model was called, and what there is to do is declare the repository.

    This is not a status. A mitigated incident is mitigated whichever of these
    it carries (§10) - what Code-Fix found decides what the incident carries,
    not what state it is in.
    """

    PROPOSED = "proposed"
    NOT_WARRANTED = "not-warranted"
    NOT_POSSIBLE = "not-possible"
    NOT_ANSWERED = "not-answered"
    DECLINED = "declined"
    NOT_OPENED = "not-opened"
    NO_REPOSITORY = "no-repository"


class FileAsItRan(BaseModel):
    """One file Code-Fix's reading names, read again at the revision running
    when the alert fired.

    `as_read` where it is the file the branch read holds, byte for byte - the
    reading then stands for what ran, and `content` is `None`. Otherwise the
    file as it ran, cut where it runs long and saying so: the one thing that
    shows what ran when the branch read is other text, or has no such file.
    """

    path: str
    revision: str
    as_read: bool
    content: str | None


class CodeUse(BaseModel):
    """One line outside a patch that uses something the patch changes, and what
    the line does with it - said by the syntax tree, not by a model.

    `name` is what it uses: a field the patch's changed code now writes, or a
    definition the patch changes - a function, a class's property or field, a module's
    constant. `function` is the function the
    line sits in, `None` at a module's top level.

    The line is read on the branch the patch is against. `revision` is the one
    running when the alert fired that its file was compared at, `None` where
    none is known to have run; `as_read` is whether the file there is the file
    the branch holds, byte for byte - as `FileAsItRan.as_read` says of a file
    Code-Fix's reading names. Only where it is does the line say anything of
    what ran.

    `set_against_a_call` is whether the line compares what it uses with, or
    subtracts it from or by, a call of a function of its own file whose whole
    body is one `return` - what `does` quotes that function returning. A line
    that does reads it to check it, not as the figure it uses; one dividing or
    multiplying by such a call is a reader like any other.
    """

    name: str
    path: str
    line: int
    function: str | None
    does: str
    revision: str | None = None
    as_read: bool = False
    set_against_a_call: bool = False


class CodeOutsideThePatch(BaseModel):
    """What the code a patch does not change does with what it changes, every
    name that code defines, what the files the patch replaces no longer hold,
    and which of them could not be compared.

    The facts a model gets wrong when it speaks of code it did not change - a
    reader that checks a stored figure counted among the ones that trust it -
    so the tree says them instead. `defined` maps each function and class
    defined outside the patch's files to every file defining it: how a
    sentence about code outside the patch is recognised.

    `gone` maps each file the patch replaces to what it defined and no longer
    does: its functions, classes and top-level names, and a class's methods as
    `Class.method`. A patch is whole files, so one sent with part of its code
    left out reads as one that removes that part, and only the file it replaces
    says so. A test file is held to how many tests it has, since a test renamed
    is not a test lost: its tests are here only where it has fewer, the ones no
    longer there. After them, in any file, each function that did something and
    is now a name over nothing, as `name (its body)` - an entry of its own, so
    a function first left out whole and then sent hollow is two losses. Last, each
    function or class with fewer lines than it had where a comment or a bare `...` now
    stands, as `name (part of its body)`, and the file's own lines lost that way said as the
    file's. A file that lost nothing is not here.

    `unread` names each replaced file nobody could compare with the one it
    replaces - one in no language Argus reads, or whose text does not parse as the
    language its name says. Said apart, because of such a file `gone` says nothing,
    which is also what it says of a file that lost nothing. A file the patch adds has
    nothing to lose, and is in neither.
    """

    uses: list[CodeUse]
    defined: dict[str, list[str]]
    gone: dict[str, list[str]]
    unread: list[str]


class SourceSearched(BaseModel):
    """What a search of the service's source found, and what the read tier says of
    the search itself.

    `found` is the repository's own words, a line or a passage each: empty where it
    was searched and holds nothing of the kind, which is a fact about the code, and
    `None` where there was nothing yet to search, which is not. `said` is Argus's: how
    far what was searched stands behind the branch, that more was found than is
    listed, that it was found only another way than asked - `None` where nothing has
    to be said. Apart, because the two are read apart: a line of source can be written
    to look like anything Argus would say of it.
    """

    found: list[str] | None
    said: str | None = None

    @model_validator(mode="after")
    def _nothing_to_search_is_said(self) -> Self:
        """Refuses an answer of nothing to search that does not say why: whoever asked
        would be handed nothing at all, and reads that as a tool that failed."""
        if self.found is None and self.said is None:
            raise ValueError("a search with nothing to search says why")

        return self


class ProposedFix(BaseModel):
    """What Code-Fix answered: the draft pull request it opened, `None` where it
    judged there was nothing in the code to change - and what it said of the
    code either way.

    The explanation travels beside the proposal rather than only inside the
    pull request's body, because the write-up reads it too: it is the one
    account of the mechanism anybody read off the source, and "the fault is
    not in the code, because..." is a finding as much as a fix is. A static
    reading - nothing ran it - and `None` where the model gave none.

    `needs_code_outside` is a fix the model wrote and Argus did not keep,
    because the model said it helps nobody until code outside the repository
    changes too. Neither a proposal nor "nothing to change": the explanation is
    then what would have to change there, in the model's words.

    `holds_what_ran` is whether the branch read contains the revision running
    when the alert fired - `None` where that was not established, because no
    revision was known or the branch could not be asked. The write-up reads it:
    a fix written against a branch that does not hold what ran changes nothing
    that runs once merged, not until a deploy carries it. `branch_read` is that
    branch, by name - the sentence a reader acts on names it.
    """

    pull_request: OpenedPullRequest | None
    explanation: str | None
    needs_code_outside: bool = False
    holds_what_ran: bool | None = None
    branch_read: str | None = None
    # Each file the explanation names, read again at the revision that ran -
    # empty where no revision is known or nothing was said.
    as_it_ran: list[FileAsItRan] = []
    # How the code the patch does not touch uses what it changes, said by the
    # syntax tree - empty where nothing does, or the source could not be read.
    uses_outside: list[CodeUse] = []


class ClaimedFix(BaseModel):
    """The fix Code-Fix decided to propose, recorded before any of it is
    written to the code host (spec §7.4).

    Everything pushing it takes, and everything the answer says, so a Code-Fix
    step run again pushes this and asks the model nothing. Asked again, the
    model may write another patch, which the branch the first run wrote
    would refuse as somebody else's work - and the pull request that run
    opened would be named nowhere.

    `base_commit` is the commit the branch is written on, read once before the
    claim. Written on a commit rather than on whatever `base_branch` points at
    when it is pushed, a second push writes the same tree, and finds the
    branch the first one wrote however far `base_branch` has moved since.
    `base_branch` is what the pull request asks to be merged into.

    `reading` is what Code-Fix said of the code, its `pull_request` `None`: the
    pull request is the push's to answer.
    """

    files: dict[str, str]
    base_branch: str
    base_commit: str
    title: str
    body: str
    brings_a_test: bool
    reading: ProposedFix


class FixClaimed(Protocol):
    """What an earlier run of Code-Fix claimed for the incident it is working on,
    where one did.

    Bound to the incident by the walk, as `Leads` is: the agent asks without
    knowing which incident it is fixing.
    """

    def __call__(self) -> ClaimedFix | None: ...


class ClaimFix(Protocol):
    """Claims a fix for the incident Code-Fix is working on, answered with the
    claim that stands. Bound to the incident for `FixClaimed`'s reason."""

    def __call__(self, fix: ClaimedFix, /) -> ClaimedFix: ...

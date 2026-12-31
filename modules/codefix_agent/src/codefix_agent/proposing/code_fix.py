"""Code-Fix's entry point: the fix asked of the model, claimed, written to a branch and opened
as a draft pull request.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Protocol

from agent_runtime import (
    Ask,
    Conversation,
    Conversations,
    CountsRejections,
    Exchange,
    ModelPolicy,
    TurnPolicy,
    converse_until,
    count_rejections,
)
from conversation_contract import Leads
from core import Stopwatch
from core.replay import Recorder
from core.still_wanted import StillWanted
from fix_contract import (
    ClaimedFix,
    ClaimFix,
    CodeUse,
    FixAnswer,
    FixClaimed,
    NoRepository,
    NotTaken,
    OpenedPullRequest,
    ProposedFix,
    RevisionThatRan,
    Stopped,
)
from investigation_contract import Hypothesis
from mitigation_contract import WhatArgusDid
from target_repository import CodeSearch, RepositoryOf, TargetRepository

from codefix_agent.as_it_ran import the_files_as_they_ran, the_uses_as_they_ran
from codefix_agent.budget import FixSettings, a_budget_for
from codefix_agent.changed_since import how_files_changed_since
from codefix_agent.judging import ExplanationJudge, ExplanationJudgeFor
from codefix_agent.opening import the_opening_message, what_it_concluded, whether_it_holds_what_ran
from codefix_agent.prompting import STANDING_BRIEF, AnswerToTheQuestion, SubmittedFix, brings_a_test
from codefix_agent.proposing.conversation import Ending, HowItEnded, Writing
from codefix_agent.proposing.fitness import a_row
from codefix_agent.proposing.judged_once import Unread
from codefix_agent.repository_at import RepositoryAt, RepositoryReaders
from codefix_agent.retrieval import BranchHead, ReadTierTools
from codefix_agent.tools import READ_TIER_HELD, tools_for

logger = logging.getLogger(__name__)


# What the proposal half asks of the write tier, said as shapes for the reason
# the read channels are, in `retrieval`.

class BranchWriter(Protocol):
    def __call__(self,
                 *,
                 service: str,
                 branch: str,
                 base_commit: str,
                 files: Mapping[str, str],
                 message: str) -> str: ...


class PullRequestOpener(Protocol):
    def __call__(self,
                 *,
                 service: str,
                 head_branch: str,
                 base_branch: str,
                 title: str,
                 body: str) -> OpenedPullRequest: ...


@dataclass(frozen=True, kw_only=True)
class CodeFix:
    """What proposes a permanent fix for the cause an incident was traced to -
    built once, by the worker's root, from everything it needs, and asked with
    an incident.

    Required but for the clock, so that one left out is a type error where this
    is built rather than a collaborator that does nothing. What is known of the
    incident is no field here: it comes with each call of `propose_fix`. The
    collaborators are the real tool calls in production and doubles in a test,
    with no monkeypatching either way.

    `conversations` is how the model is reached: which provider answers is the
    composition root's to choose. A factory rather than a conversation, because
    one that files its receipts has to be built from the incident, the recorder
    and this agent's policy, and the incident is not known until a fix is asked
    for; a test hands over one that returns its script. `model` is the one it
    asks, named in the provider's catalogue, and `code_search` the ways this
    deployment searches code - each the configuration of somebody other than
    Code-Fix.

    `repository_of` answers which repository holds the service an incident is on:
    the branch the fix is read from and proposed onto, and what its test files are
    named by - which says which of a patch's files are tests, and what a patch that
    brought none is told to name one: a patch to code is not proposed without.

    `recorder` is the process's, one for every incident, and where the model's
    calls are filed. It changes nothing about the answer and everything about
    what can be said afterwards. Code-Fix spends more than any other agent here
    and is the hardest to second-guess from outside: a patch it declined to
    write leaves nothing behind at all.

    `judge` builds the explanation judge for an incident and `recorder`, so its
    calls are that incident's spend. It is asked at most once a walk, of the
    first submission every check lets through whose explanation has words to
    quote - one made again after the group check sent it back included - in the
    time Code-Fix has left, and not once the incident is no longer wanted; a
    claim it flags sends the submission back to be made again. Its own tokens
    are recorded through its conversation and never charged to Code-Fix's token
    bound.

    `read_tier_tools` is how the read tier is asked for the repository tools the
    model is offered, as it declares them - once, before the conversation starts,
    with those Code-Fix holds for the ways `code_search` says code is searched
    (`READ_TIER_HELD`).

    `branch_head` is asked once, before anything else is read, where the
    deployed branch is, and everything after is read at that commit: the
    opening, every tool the model calls and the reads after its answer. Read by
    the branch's name, each read would see the branch as it stood at that
    moment, and a commit landing mid-conversation would be undone by a patch
    whose every file was read before it. A head that cannot be read is raised as
    the repository raised it, before the model is asked anything.

    `readers` is how the repository is read at a commit. Its `contains` is asked
    once whether the commit read has the revision that was running (`deployed`):
    the opening says so only where it does not, and the answer comes back on
    whatever is proposed, for the write-up.

    `now` is the clock the time bound is kept on, a seam so a test of it need
    not wait the bound out.

    `rejected` is told of each submission sent back, by the check that sent it.
    """

    settings: FixSettings
    repository_of: RepositoryOf
    code_search: CodeSearch
    model: str
    conversations: Conversations
    recorder: Recorder
    judge: ExplanationJudgeFor
    read_tier_tools: ReadTierTools
    readers: RepositoryReaders
    branch_head: BranchHead
    write_branch: BranchWriter
    open_pull_request: PullRequestOpener
    now: Stopwatch = time.monotonic
    rejected: CountsRejections = count_rejections

    def propose_fix(self,
                    hypothesis: Hypothesis | None,
                    incident_id: str,
                    /,
                    *,
                    service: str,
                    still_wanted: StillWanted,
                    leads: Leads,
                    done: Sequence[WhatArgusDid],
                    deployed: RevisionThatRan | None,
                    claimed: FixClaimed,
                    claim: ClaimFix) -> FixAnswer:
        """Proposes a fix for `hypothesis` as a draft pull request, or nothing -
        with what the model said of the code either way - or answers why neither
        was reached.

        No pull request means the model answered and had nothing to change - "the
        fault is not in the code", which is a real conclusion and the one a human
        acts on. None is opened for it: an empty proposal sends somebody to read a
        diff with nothing in it. Why there was nothing comes back all the same,
        since it is as much a finding about the code as a fix would be.

        No pull request with `needs_code_outside` is a fix the model wrote and
        said helps nobody until code outside the repository changes too. Nothing is
        written for it either: merged alone it spares no one, and what comes back
        is what would have to change there.

        `NotAnswered` where the model never submitted within its budget, or what
        it submitted could not be used, and `Declined` where it said no: neither is
        a verdict on the code.

        `NotTaken` where a fix was written and its claim, its branch or its pull
        request was refused, with the failure and what the model said of the code.
        A failure before there is a reading to keep is raised as it came.

        `service` is the one the incident is on. Every read and both writes are
        asked by it, and each tier finds its repository for itself: what is known
        of it here is its branch and what its tests are named by. The model is told
        neither the service nor the repository.

        `NoRepository` where Argus was given no repository for `service` -
        asked after `claimed`, since a fix the interrupted step claimed was looked
        for and written, and before anything is read.

        Raises `NoFileInScope` where that repository was listed and none of its files
        is in a directory declared as the service's, before any model is asked.

        `still_wanted` is asked before every turn and once more before the branch
        is written, and "no" is answered `Stopped`. A turn in flight comes back
        and is recorded; nothing after it is asked for, and nothing is written.

        `leads` is what people have told the incident in its thread, each with the
        standing the Investigator gave it or none. Asked before the conversation,
        for the opening, and again after every turn: a lead written since rides on
        the next result, and each is shown once.

        `done` is what Argus did about the incident, each action with its verdict
        and whether its change still stands. Said beside the leads in the opening,
        as the later word on what they were weighed as, and nowhere without one.

        `deployed` is the revision running when the alert fired, `None` where none
        is known. Where the commit read has it, each file the model reads that
        differs at `deployed`, or was not there, says so. One deployed from another
        repository is no commit of this one, and is taken for none known.

        A fix is claimed before any of it is written (`claim`): its files, the
        commit every file was read at, the pull request's words and the reading.
        What the claim answers - this one, or one this step claimed when it was
        interrupted - is what is written, on its commit. `claimed` is
        asked before anything else: a fix the interrupted step claimed
        is written again as it was claimed, and nothing is read or asked of the
        model. Asked again, the model may write another patch, which the branch
        the interrupted step wrote would refuse; written again on the same commit,
        the claim finds that branch, and the pull request it opened.
        """
        earlier = claimed()

        if earlier is not None:
            if not still_wanted():
                logger.info("fix not proposed again, incident no longer wanted")
                return Stopped()

            logger.info("fix claimed by the interrupted step, proposed again")
            return _the_claim_proposed(earlier, incident_id,
                                       service=service,
                                       write_branch=self.write_branch,
                                       open_pull_request=self.open_pull_request)

        repository = self.repository_of(service)

        if repository is None:
            logger.warning("fix not looked for, no repository for the service",
                           extra={"service": service})
            return NoRepository(f"Argus was given no repository for {service}")

        # The one commit every read is made at, and the fix is cut from - and the
        # same repository at the revision that ran, where one is known.
        read = RepositoryAt(
            service,
            self.branch_head(repository.deployed_branch, service=service),
            self.readers
        )
        ran = (read.at(deployed.revision)
               if deployed is not None and deployed.is_a_commit_of(repository.name) else None)
        holds_what_ran = whether_it_holds_what_ran(read=read, ran=ran)
        ending = _what_the_model_submitted(
            self,
            _WhatIsAsked(hypothesis=hypothesis, still_wanted=still_wanted, leads=leads, done=done),
            _WhatIsRead(repository=repository, read=read, ran=ran, holds_what_ran=holds_what_ran),
            converse=self.conversations(
                incident_id,
                self.recorder,
                policy=ModelPolicy(
                    model=self.model,
                    effort=self.settings.codefix_effort,
                    max_output_tokens=self.settings.codefix_max_output_tokens,
                    brief=STANDING_BRIEF
                )
            ),
            judge=self.judge(incident_id, self.recorder)
        )

        if not isinstance(ending, Ending):
            return ending

        submitted, read_outside, unread = ending

        # Read once the model has answered, and only read: no request it is sent
        # changes, and the write-up can show what ran.
        as_it_ran = the_files_as_they_ran(submitted.explanation, read=read, ran=ran)
        uses_outside = the_uses_as_they_ran(read_outside.uses if read_outside is not None else [],
                                            read=read, ran=ran)

        if isinstance(submitted, AnswerToTheQuestion):
            # Written and not kept: merged alone it spares nobody. What comes
            # back is what would have to change outside, for whoever takes it
            # there.
            logger.info("fix not kept, it needs code outside the repository")
            return ProposedFix(pull_request=None,
                               explanation=submitted.explanation,
                               needs_code_outside=True,
                               holds_what_ran=holds_what_ran,
                               branch_read=repository.deployed_branch,
                               as_it_ran=as_it_ran,
                               uses_outside=uses_outside)

        patch = submitted.patch()

        if not patch:
            return ProposedFix(pull_request=None, explanation=submitted.explanation,
                               holds_what_ran=holds_what_ran,
                               branch_read=repository.deployed_branch,
                               as_it_ran=as_it_ran)

        # The branch and the pull request are changes to the world, and the turn
        # that produced this patch may have been answered after somebody said stop.
        if not still_wanted():
            logger.info("fix not proposed, incident no longer wanted")
            return Stopped()

        reading = ProposedFix(pull_request=None,
                              explanation=submitted.explanation,
                              holds_what_ran=holds_what_ran,
                              branch_read=repository.deployed_branch,
                              as_it_ran=as_it_ran,
                              uses_outside=uses_outside)

        try:
            standing = claim(ClaimedFix(
                files=patch,
                base_branch=repository.deployed_branch,
                base_commit=read.commit,
                title=submitted.summary or f"fix for incident {incident_id}",
                body=_the_case_for(submitted, hypothesis, incident_id,
                                   uses_outside if read_outside is not None else None,
                                   read_outside.unread if read_outside is not None else [],
                                   unread),
                brings_a_test=brings_a_test(submitted.files, repository.suite_naming),
                reading=reading
            ))
        except Exception as error:
            return NotTaken(failure=error, reading=reading, branch=None)

        return _the_claim_proposed(standing, incident_id,
                                   service=service,
                                   write_branch=self.write_branch,
                                   open_pull_request=self.open_pull_request)


def _the_claim_proposed(fix: ClaimedFix,
                        incident_id: str,
                        *,
                        service: str,
                        write_branch: BranchWriter,
                        open_pull_request: PullRequestOpener) -> ProposedFix | NotTaken:
    """`fix`, written to the incident's branch on its commit, in `service`'s
    repository, and proposed as a draft pull request - with what Code-Fix said of
    the code.

    Both writes are safe to ask again: the branch is found where it holds the
    tree this writes, and the pull request by its head. So a claim written
    again, by a step run again, ends with the branch and the pull request the
    first writing made.

    `NotTaken` where either write failed, with the reading, and the branch where
    that write landed.
    """
    branch = _a_branch_for(incident_id)
    written: str | None = None

    try:
        write_branch(
            service=service,
            branch=branch,
            base_commit=fix.base_commit,
            files=fix.files,
            message=fix.title
        )
        written = branch

        opened = open_pull_request(
            service=service,
            head_branch=branch,
            base_branch=fix.base_branch,
            title=fix.title,
            body=fix.body
        )
    except Exception as error:
        return NotTaken(failure=error, reading=fix.reading, branch=written)

    return fix.reading.model_copy(update={"pull_request": opened.model_copy(
        update={"brings_a_test": fix.brings_a_test}
    )})


@dataclass(frozen=True, kw_only=True)
class _WhatIsAsked:
    """What a fix is asked for with, of one incident: the cause it was traced to, what
    people and Argus have said and done about it, and whether a fix is wanted still - each
    said on `CodeFix.propose_fix`."""

    hypothesis: Hypothesis | None
    still_wanted: StillWanted
    leads: Leads
    done: Sequence[WhatArgusDid]


@dataclass(frozen=True, kw_only=True)
class _WhatIsRead:
    """The repository a fix is worked out over: at the commit it is `read` at, and at the
    revision that `ran`, where one is known - and whether the first has the second
    (`whether_it_holds_what_ran`)."""

    repository: TargetRepository
    read: RepositoryAt
    ran: RepositoryAt | None
    holds_what_ran: bool | None


def _what_the_model_submitted(code_fix: CodeFix,
                              asked: _WhatIsAsked,
                              over: _WhatIsRead,
                              *,
                              converse: Conversation,
                              judge: ExplanationJudge) -> HowItEnded:
    """The conversation, until the model submits and answers for its patch, or
    runs out of budget - with how the code outside that patch uses what it
    changes, and why its judge never read its explanation, where it did not.

    A submission whose files leave out code the files they replace hold - a
    definition, or a function's body - is sent back first of all, saying what,
    since a file sent with part of its code left out reads as one that removes
    it. Sent again without the same code, the removal was meant and the
    submission goes on.

    A submission whose explanation speaks of several pieces of code outside
    its patch at once is sent back before it is asked anything, with what those
    pieces do as the code says it. Every slip of that kind was a sentence about
    a group: each piece said right alone, and the sentence about all of them
    counting among them the one that does something else.

    The first submission every check lets through, its explanation holding
    words to quote, is read by `judge` against the record of what Code-Fix was
    handed and read, and one whose explanation it flags is sent back the same
    way, with each claim and why. Each of the two sends an explanation back at
    most once a walk, the group check first: a submission made again after its
    send-back is not checked for a group again and is read by the judge, and
    one made again after the judge's is checked by neither.

    Every turn that is not a submission is answered and sent back, including the
    ones that failed: a model guessing at a path is doing its job badly for one
    turn, not failing, and ending here would throw away every file it had read
    correctly up to then.

    A submission is not the end. It is asked whether it helps this incident's
    users only once code outside the repository changes too, and the answer
    decides: no, and the submission comes back to be opened; yes, and the answer
    comes back instead, to be held. A patch sent on the last call the budget
    allows gets one more for its answer, and one sent back there one more for
    its rewrite - each is part of the submission, not another read - and a
    report made once asked is a verdict like any other. Each is given once: a
    model resubmitting on the call for its answer is not given another.

    `NotAnswered` says what stopped it where the budget runs out, or the answer
    could not be used: that is the whole of what a reader can act on, and only
    here is it known.

    `converse` and `judge` are built for the incident, so they are handed beside
    what holds for every one.
    """
    tools = tools_for(code_fix.read_tier_tools(READ_TIER_HELD[code_fix.code_search]))
    # Every lead the model has been shown, in the order it was shown them.
    shown = asked.leads()
    opening = the_opening_message(
        asked.hypothesis, code_fix.code_search, shown, asked.done,
        repository=over.repository, read=over.read, ran=over.ran,
        holds_what_ran=over.holds_what_ran
    )
    transcript: list[Exchange] = [Ask(text=opening)]
    spend = a_budget_for(code_fix.settings, now=code_fix.now)

    writing: TurnPolicy[HowItEnded] = Writing(
        tools, shown, spend, suite_naming=over.repository.suite_naming, read=over.read,
        notice=how_files_changed_since(
            read=over.read, ran=over.ran, branch=over.repository.deployed_branch,
            holds_what_ran=over.holds_what_ran
        ),
        leads=asked.leads, opening=opening, judge=judge, still_wanted=asked.still_wanted,
        rejected=code_fix.rejected
    )

    return converse_until(
        writing,
        converse=converse,
        transcript=transcript,
        record=spend.record,
        still_wanted=asked.still_wanted
    )


def _a_branch_for(incident_id: str) -> str:
    """The branch a fix is written to, named for the incident that caused it.

    Two incidents patching the same file would otherwise write over each
    other's proposal, and a branch found weeks later would say nothing about
    where it came from.
    """
    return f"argus/fix-{incident_id}"


def _the_case_for(submitted: SubmittedFix,
                  hypothesis: Hypothesis | None,
                  incident_id: str,
                  uses_outside: list[CodeUse] | None,
                  not_compared: list[str],
                  unread: Unread | None) -> str:
    """What a person reads before deciding whether to merge.

    The model's explanation, and the incident it came from, said plainly. The
    provenance is not decoration: whoever opens this needs to know an agent
    proposed it and which incident it answers, so the change can be judged
    against something rather than taken on trust.

    Under the explanation, that nothing checked it, where nothing did (`unread`):
    it is the one part of a fix nothing runs, and unsaid, a reader takes it for
    one that was read against the code and held.

    Beside the explanation, how the code the patch does not touch uses what it
    changes, said by the code itself - what a model got wrong when it said it,
    and what Code-Fix is told is published here. Where that code could not be
    read (`None`), that is said in its place: unsaid, a reader takes it for code
    nothing else uses, and for a patch that was held to the files it replaces.
    Under it, each file that alone could not be held to the one it replaces
    (`not_compared`), for the same reason.
    """
    unchecked = [
        "",
        f"This explanation was not checked against what Code-Fix read: {unread}."
    ] if unread is not None else []
    outside = [
        "",
        "How the code outside this patch uses what it changes could not be read, and "
        "the patch was not compared with the files it replaces."
    ] if uses_outside is None else [
        "",
        "How the code outside this patch uses what it changes, read by Argus off "
        "the code itself:",
        *(a_row(use) for use in uses_outside)
    ] if uses_outside else []
    not_held_to_what_they_replace = [
        "",
        "Argus could not compare these files with the ones they replace, so nothing "
        f"checked them for lines left out: {', '.join(not_compared)}."
    ] if not_compared else []

    return "\n".join([
        submitted.explanation or "No explanation was given.",
        *unchecked,
        *outside,
        *not_held_to_what_they_replace,
        "",
        "---",
        "",
        f"Proposed by Argus for incident `{incident_id}`.",
        f"The investigation concluded: {what_it_concluded(hypothesis)}",
        "",
        "This is a draft. Argus cannot merge it - review it as you would any "
        "change from somebody who has not run the service."
    ])

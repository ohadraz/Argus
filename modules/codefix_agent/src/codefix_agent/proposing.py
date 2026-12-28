"""Proposing a permanent fix for the cause an incident was traced to (§7.4).

The loop. The model is handed what the investigation concluded, reads as much of
the repository as it needs to find the fault, and submits a patch; this module
writes that patch to a branch and opens a draft pull request. There is no
arrangement of tool calls that gets it further than a proposal - the tools to go
further are not on the server this reaches (§13).

It does not investigate. The cause is settled by the time Code-Fix is called,
and a model asked to find it again would spend its whole reading budget
rediscovering what it was already handed.

Bounded on three axes, like the investigation is, and for the same reason:
they fail differently and none implies the others. This is the agent a call
count alone cannot bound - it reads whole files and carries every one it has
read for the rest of the run, so it can be frugal in calls and ruinous in
tokens. No bound is ever expressed to the model, because one it could ask to
extend would not be one.

What the model is offered is `tools`, what it is first told is `opening`, and what
it may spend is `budget`. What is left here is the conversation between them and
the proposal at the end of it.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import Final, NamedTuple, NoReturn, Protocol

from agent_runtime import (
    AnswerTruncated,
    Ask,
    Bound,
    Budget,
    Conversation,
    Conversations,
    CountsRejections,
    Ended,
    Exchange,
    FlaggedClaim,
    ModelDidNotAnswer,
    ModelPolicy,
    ModelRefused,
    OutOfTime,
    ToolCall,
    ToolDefinition,
    ToolResult,
    Turn,
    converse_until,
    count_rejections,
    has_anything_to_quote,
    the_call,
    the_calls,
    told_next,
    within_room,
)
from conversation_contract import Leads, ThreadMessage, not_yet_shown
from core import said_in_its_words
from core.replay import Recorder, Replay, receipted
from core.still_wanted import StillWanted
from fix_contract import (
    ClaimedFix,
    ClaimFix,
    CodeOutsideThePatch,
    CodeUse,
    FixClaimed,
    OpenedPullRequest,
    ProposedFix,
)
from investigation_contract import Hypothesis
from mitigation_contract import WhatArgusDid
from pydantic import ValidationError
from target_repository import CodeSearch, RepositoryOf, SuiteNaming, TargetRepository

from codefix_agent.as_it_ran import the_files_as_they_ran, the_uses_as_they_ran
from codefix_agent.budget import FixSettings, a_budget_for
from codefix_agent.changed_since import how_files_changed_since
from codefix_agent.grouping import the_group_outside
from codefix_agent.judging import (
    ExplanationJudge,
    ExplanationJudgeFor,
    Read,
    the_explanation_sent_back,
    the_record,
)
from codefix_agent.opening import (
    the_opening_message,
    what_it_concluded,
    what_people_wrote_since,
    whether_it_holds_what_ran,
)
from codefix_agent.prompting import (
    ANSWER_TOOL_NAME,
    EXPLANATION_FIELD,
    EXPLANATION_INSTRUCTION,
    NOT_AN_ANSWER,
    NOT_RUN_WHILE_ASKED,
    NOT_RUN_WHILE_SENT_BACK,
    REPORT_TOOL_NAME,
    STANDING_BRIEF,
    SUBMIT_TOOL_NAME,
    THE_QUESTION_A_SUBMISSION_IS_ASKED,
    AnswerToTheQuestion,
    ProposedFile,
    SubmittedFix,
    brings_a_test,
    changes_only_configuration,
    the_paths_whose_content_is_a_placeholder,
    the_paths_whose_content_is_not_source,
)
from codefix_agent.receipts import (
    BRANCH_ARGUMENT,
    BRANCH_HEAD_TOOL,
    CODE_OUTSIDE_TOOL,
    CONTAINS_TOOL,
    FILES_ARGUMENT,
    INDEX_FRESHNESS_TOOL,
    OPEN_PULL_REQUEST_TOOL,
    REVISION_ARGUMENT,
    WRITE_BRANCH_TOOL,
)
from codefix_agent.retrieval import (
    BranchHead,
    BranchMembership,
    CodeOutsideReader,
    FileLister,
    FileNotice,
    FileReader,
    IndexNotice,
    MeaningSearcher,
    ReadTierTools,
    SourceSearcher,
)
from codefix_agent.tools import (
    DESCRIPTION_ARGUMENT,
    LIST_FILES_TOOL,
    PATH_ARGUMENT,
    QUERY_ARGUMENT,
    READ_FILE_TOOL,
    READ_TIER_HELD,
    REF_ARGUMENT,
    SEARCH_BY_MEANING_TOOL,
    SEARCH_TOOL,
    the_answer_to,
    tools_for,
)

logger = logging.getLogger(__name__)


class FixNotAnswered(Exception):
    """The agent never answered within the budget it had.

    Not a verdict on the code. "I read it and there is nothing to change" is a
    conclusion a human acts on; this is a run that stopped mid-sentence, and the
    two reached the same caller as `None` until a live incident spent twelve
    turns exploring and was recorded as having found no fix - a statement about
    the budget dressed as a statement about the service.

    Which bound ran out is carried in the message rather than assumed. It was
    always turns while turns were the only way to run out; there are three
    now, they are widened in three different places, and a reader told the
    wrong one widens a budget that was never the problem. An answer too large
    to write arrives here too - at the model's whole output ceiling that is a
    fix that cannot be expressed as whole files, which is a different
    afternoon again. So does one that came back in a form nothing can be read
    from.

    Raised rather than returned because the caller's move differs: a verdict
    ends the question, where this is a job that did not get done and may be
    worth a wider bound, a narrower cause, or a person.
    """


class FixDeclined(Exception):
    """The model was asked to write a fix and said no.

    Its own failure rather than one of the others, because none of their next
    moves is this one. More turns will not help - the same question over the
    same code is declined again, which is what separates this from running
    out of turns. Nothing is broken, so there is nothing to go and repair,
    which is what separates it from a repository that refused. And the code
    was never judged, so "there is nothing here to change" would be a verdict
    nobody reached.

    Told apart because it used to reach the walk's broad handler and be
    reported as a fix that could not be proposed - the same sentence a GitHub
    outage produces. A reader seeing no pull request and that reason goes
    looking for an outage that never happened.
    """


class FixNotLookedFor(Exception):
    """Argus was given no repository for the service the incident is on.

    Its own failure rather than a repository's refusal, because none was asked: no
    code was read, no model was called, and what there is to do is declare the
    repository. Said before anything is asked of anybody, so an incident on such a
    service is never searched, or proposed a fix, in another service's repository.
    """


class FixStopped(Exception):
    """The incident stopped being wanted while a fix was being worked out.

    Not a fix the model never answered, and not one it declined: nothing was
    too expensive and nobody said no to the code - somebody said stop. Its own
    exception because the walk's move is its own: report nothing attempted,
    and go no further. Raised rather than returned, because `None` already
    means "the fault is not in the code", which is a conclusion this is not.
    """


class FixNotProposed(Exception):
    """A fix the model wrote that the repository would not take a proposal of.

    Raised carrying what the model said of the code, and the branch the fix
    was written to - `None` where the branch was refused too. GitHub answered
    500 to one pull request, and both went with the failure: the write-up had
    no account of the mechanism, and the fix sat on its branch with nothing
    saying it was there to open.

    The message is the failure's own, as it was before this carried anything:
    what stopped it is the one outcome somebody can act on.
    """

    def __init__(self, reason: str, *, reading: ProposedFix, branch: str | None) -> None:
        super().__init__(reason)
        self.reading = reading
        self.branch = branch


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


# What the model is told when one call is all that is left, ridden in on the
# last result rather than sent as a message of its own: it is not a separate
# thing to weigh, it is the condition the rest of the reply is read under.
#
# Without it a model spends its last call asking for one more file, and
# everything it read is thrown away as no fix proposed - which reads as a
# verdict on code nobody finished looking at. It costs more here than in the
# investigation, because the turns being discarded are whole files.
_ONE_CALL_LEFT: Final = (
    "\n\nThis is your last call: there is no budget for another read. Submit "
    "the fix now, from what you have already seen, or say there is nothing to "
    "change."
)

# What a turn that asked for nothing is answered with, as the investigator's
# loop answers one. Some answer has to go back, because the API refuses an
# empty reply; and the empty one this replaced ended a live walk on a 400
# rather than on anything the model concluded.
_A_TURN_THAT_ASKED_FOR_NOTHING: Final = (
    "That turn asked for nothing. Read what you need, submit the fix with "
    f"{SUBMIT_TOOL_NAME}, or say there is nothing to change with "
    f"{REPORT_TOOL_NAME}."
)

# What a turn that ended the fix more than once is told. Said of the turn rather than
# of a submission, since no one of them was read: with every file asked for in the
# one, because two submissions are how a fix is halved.
_ANSWERED_MORE_THAN_ONCE: Final = (
    "Not taken: that turn answered more than once, and the calls do not say which "
    f"answer is meant. Call {SUBMIT_TOOL_NAME} once, with the whole content of every "
    f"file the fix touches - or {REPORT_TOOL_NAME} alone, if the code needs no change."
)
# What a submission that carried no files is told. The other ending is named
# rather than left to be remembered. Told only that files were missing, a model
# that had in fact found nothing to change would invent a change to satisfy the
# complaint, which is the worse of the two failures this is guarding - so the way
# to say that is put in front of it.
_NO_PATCH_WAS_ATTACHED: Final = (
    "That submission carried no files, so nothing was read from it. "
    "Submit again with the whole content of every file the fix touches. "
    "If what you meant is that the code needs no change, that is a "
    f"complete answer and {REPORT_TOOL_NAME} is how to give it."
)

# What a submission speaking of several pieces of code outside its patch at once
# is told, around the paragraph that does it and what that code does.
_SPOKEN_OF_TOGETHER: Final = (
    "That submission was not opened. A paragraph of its explanation speaks of "
    "several pieces of code outside your patch at once:"
)
_SAY_ONLY_YOUR_OWN: Final = (
    "Submit again with every line of code as it was, and the explanation and the "
    "comments in your files saying what the files your patch changes do - nothing "
    "of what code outside them does or does not do, beyond what the "
    "investigation's evidence names."
)


@dataclass(frozen=True, kw_only=True)
class _RepositoryReaders:
    """How the service's repository is read while a fix is worked out: by the
    model's tools, and by what checks the patch it submits."""

    search: SourceSearcher
    search_by_meaning: MeaningSearcher
    list_files: FileLister
    read_file: FileReader
    code_outside: CodeOutsideReader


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

    `recorder` is the process's, one for every incident. It changes nothing
    about the answer and everything about what can be said afterwards. Code-Fix
    spends more than any other agent here and is the hardest to second-guess
    from outside: a patch it declined to write leaves nothing behind at all.
    Every read of the repository leaves a receipt there, whoever asked for it,
    and so does each of the two writes, on whichever path reached it
    (`receipts`): a run is examined later from what it read and wrote.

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

    `contains` is asked once whether the commit read has the revision that was
    running (`deployed`): the opening says so only where it does not, and the
    answer comes back on whatever is proposed, for the write-up.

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
    search: SourceSearcher
    search_by_meaning: MeaningSearcher
    index_notice: IndexNotice
    list_files: FileLister
    contains: BranchMembership
    read_file: FileReader
    code_outside: CodeOutsideReader
    branch_head: BranchHead
    write_branch: BranchWriter
    open_pull_request: PullRequestOpener
    now: Callable[[], float] = time.monotonic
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
                    deployed: str | None,
                    claimed: FixClaimed,
                    claim: ClaimFix) -> ProposedFix:
        """Proposes a fix for `hypothesis` as a draft pull request, or nothing -
        with what the model said of the code either way.

        No pull request means the model answered and had nothing to change - "the
        fault is not in the code", which is a real conclusion and the one a human
        acts on. None is opened for it: an empty proposal sends somebody to read a
        diff with nothing in it. Why there was nothing comes back all the same,
        since it is as much a finding about the code as a fix would be.

        No pull request with `needs_code_outside` is a fix the model wrote and
        said helps nobody until code outside the repository changes too. Nothing is
        written for it either: merged alone it spares no one, and what comes back
        is what would have to change there.

        Raises `FixNotAnswered` when the model never submitted within its budget,
        which is a different thing entirely and used to arrive looking identical.

        Raises whatever the repository raised. A push that was refused and a fix
        that was not found reach the same human, and only one of them is something
        somebody can go and fix - so the failure is not flattened into no proposal.

        `service` is the one the incident is on. Every read and both writes are
        asked by it, and each tier finds its repository for itself: what is known
        of it here is its branch and what its tests are named by. The model is told
        neither the service nor the repository.

        Raises `FixNotLookedFor` where Argus was given no repository for `service` -
        asked after `claimed`, since a fix the interrupted step claimed was looked
        for and written, and before anything is read.

        Raises `NoFileInScope` where that repository was listed and none of its files
        is in a directory declared as the service's, before any model is asked.

        `still_wanted` is asked before every turn and once more before the branch
        is written, and `FixStopped` is raised on "no". A turn in flight comes back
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
        differs at `deployed`, or was not there, says so.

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
        # Before the claim is asked about, because a fix claimed by the interrupted
        # step is still written - and a write is a call out of the process
        # whichever path reached it.
        replay = Replay(incident_id, self.recorder)
        write_branch = receipted(replay, WRITE_BRANCH_TOOL, self.write_branch)
        open_pull_request = receipted(replay, OPEN_PULL_REQUEST_TOOL, self.open_pull_request)

        earlier = claimed()

        if earlier is not None:
            if not still_wanted():
                logger.info("fix not proposed again, incident no longer wanted")
                raise FixStopped("the incident is no longer wanted; the fix was not proposed")

            logger.info("fix claimed by the interrupted step, proposed again")
            return _the_claim_proposed(earlier, incident_id,
                                       service=service,
                                       write_branch=write_branch,
                                       open_pull_request=open_pull_request)

        repository = self.repository_of(service)

        if repository is None:
            logger.warning("fix not looked for, no repository for the service",
                           extra={"service": service})
            raise FixNotLookedFor(f"Argus was given no repository for {service}")

        readers = _RepositoryReaders(
            search=receipted(replay, SEARCH_TOOL, self.search, QUERY_ARGUMENT, REF_ARGUMENT),
            search_by_meaning=receipted(replay, SEARCH_BY_MEANING_TOOL, self.search_by_meaning,
                                        DESCRIPTION_ARGUMENT, REF_ARGUMENT),
            list_files=receipted(replay, LIST_FILES_TOOL, self.list_files, REF_ARGUMENT),
            read_file=receipted(replay, READ_FILE_TOOL, self.read_file, PATH_ARGUMENT,
                                REF_ARGUMENT),
            code_outside=receipted(replay, CODE_OUTSIDE_TOOL, self.code_outside, FILES_ARGUMENT,
                                   REF_ARGUMENT)
        )
        index_notice = receipted(replay, INDEX_FRESHNESS_TOOL, self.index_notice, REF_ARGUMENT)
        contains = receipted(replay, CONTAINS_TOOL, self.contains, REF_ARGUMENT, REVISION_ARGUMENT)
        branch_head = receipted(replay, BRANCH_HEAD_TOOL, self.branch_head, BRANCH_ARGUMENT)

        # The one commit every read is made at, and the fix is cut from.
        read_at = branch_head(repository.deployed_branch, service=service)
        holds_what_ran = whether_it_holds_what_ran(read_at, deployed, contains, service=service)
        submitted, read_outside, unread = _what_the_model_submitted(
            hypothesis,
            service=service,
            settings=self.settings,
            repository=repository,
            code_search=self.code_search,
            read_tier_tools=self.read_tier_tools,
            readers=readers,
            index_notice=index_notice,
            read_at=read_at,
            holds_what_ran=holds_what_ran,
            deployed=deployed,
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
            still_wanted=still_wanted,
            leads=leads,
            done=done,
            now=self.now,
            judge=self.judge(incident_id, self.recorder),
            rejected=self.rejected
        )

        # Read once the model has answered, and only read: no request it is sent
        # changes, and the write-up can show what ran.
        as_it_ran = the_files_as_they_ran(submitted.explanation,
                                          read_at=read_at,
                                          deployed=deployed,
                                          service=service,
                                          list_files=readers.list_files,
                                          read_file=readers.read_file)
        uses_outside = the_uses_as_they_ran(read_outside or [],
                                            read_at=read_at,
                                            deployed=deployed,
                                            service=service,
                                            read_file=readers.read_file)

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
            raise FixStopped("the incident is no longer wanted; the fix was not proposed")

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
                base_commit=read_at,
                title=submitted.summary or f"fix for incident {incident_id}",
                body=_the_case_for(submitted, hypothesis, incident_id,
                                   uses_outside if read_outside is not None else None,
                                   unread),
                brings_a_test=brings_a_test(submitted.files, repository.suite_naming),
                reading=reading
            ))
        except Exception as error:
            raise FixNotProposed(said_in_its_words(error),
                                 reading=reading, branch=None) from error

        return _the_claim_proposed(standing, incident_id,
                                   service=service,
                                   write_branch=write_branch,
                                   open_pull_request=open_pull_request)


def _the_claim_proposed(fix: ClaimedFix,
                        incident_id: str,
                        *,
                        service: str,
                        write_branch: BranchWriter,
                        open_pull_request: PullRequestOpener) -> ProposedFix:
    """`fix`, written to the incident's branch on its commit, in `service`'s
    repository, and proposed as a draft pull request - with what Code-Fix said of
    the code.

    Both writes are safe to ask again: the branch is found where it holds the
    tree this writes, and the pull request by its head. So a claim written
    again, by a step run again, ends with the branch and the pull request the
    first writing made.

    Raises `FixNotProposed` where the code host refused either, carrying the
    reading and the branch where that write landed.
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
        raise FixNotProposed(said_in_its_words(error),
                             reading=fix.reading, branch=written) from error

    return fix.reading.model_copy(update={"pull_request": opened.model_copy(
        update={"brings_a_test": fix.brings_a_test}
    )})


def _what_the_model_submitted(hypothesis: Hypothesis | None,
                              *,
                              service: str,
                              settings: FixSettings,
                              repository: TargetRepository,
                              code_search: CodeSearch,
                              read_tier_tools: ReadTierTools,
                              readers: _RepositoryReaders,
                              index_notice: IndexNotice,
                              read_at: str,
                              holds_what_ran: bool | None,
                              deployed: str | None,
                              converse: Conversation,
                              still_wanted: StillWanted,
                              leads: Leads,
                              done: Sequence[WhatArgusDid],
                              now: Callable[[], float],
                              judge: ExplanationJudge,
                              rejected: CountsRejections
                              ) -> _Ending:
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
    report made once asked is a verdict like any other. Each stretch is given
    once: a model resubmitting in the room for its answer is not given another.

    Raises rather than returning nothing when the budget runs out. What
    stopped it is the whole of what a reader can act on, and only here is it
    known - a caller handed `None` would have to guess at which of three
    bounds bound, and the old one guessed "turns" because that was the only
    answer there was.
    """
    tools = tools_for(read_tier_tools(READ_TIER_HELD[code_search]))
    # Every lead the model has been shown, in the order it was shown them.
    shown = leads()
    opening = the_opening_message(
        hypothesis, code_search, index_notice, readers.list_files, shown, done,
        service=service, repository=repository, read_at=read_at,
        deployed=deployed, holds_what_ran=holds_what_ran
    )
    transcript: list[Exchange] = [Ask(text=opening)]
    spend = a_budget_for(settings, now=now)

    return converse_until(
        _Writing(tools, shown, spend, suite_naming=repository.suite_naming, service=service,
                 read_at=read_at, readers=readers,
                 notice=how_files_changed_since(
                     read_at=read_at, deployed=deployed, branch=repository.deployed_branch,
                     holds_what_ran=holds_what_ran, service=service,
                     list_files=readers.list_files, read_file=readers.read_file
                 ),
                 leads=leads, opening=opening, judge=judge, still_wanted=still_wanted,
                 rejected=rejected),
        converse=converse,
        transcript=transcript,
        record=spend.record,
        still_wanted=still_wanted
    )


class _Unread(StrEnum):
    """Why the judge did not read the fix in hand, each as the pull request says it
    of the explanation to whoever approves the fix."""

    DID_NOT_ANSWER = "the model that checks it did not answer"
    OUT_OF_TIME = "there was no time left to check it"
    PAST_THE_BUDGET = ("it was submitted in a call past the fix's budget, where a claim found "
                       "wrong could not have been sent back")
    SUBMITTED_AGAIN = "the fix was submitted again after the check, and not read since"


class _Ending(NamedTuple):
    """What the conversation came to: the fix, or the answer that holds it
    back; how the code outside the patch uses what it changes, `None` where that
    could not be read; and why its judge did not read it - `None` where it did,
    where there were no words to read, and where nothing was submitted."""

    submitted: SubmittedFix | AnswerToTheQuestion
    outside: list[CodeUse] | None
    unread: _Unread | None = None


@dataclass(frozen=True)
class _StillWriting:
    """Nothing submitted yet: the model is reading, or has only said things."""


@dataclass(frozen=True)
class _Asked:
    """A submission the question is open about, how the code outside its
    patch uses what it changes, `None` where that could not be read, and why the
    judge did not read it, where it did not. A second submission replaces it, and is
    asked about in turn."""

    fix: SubmittedFix
    outside: list[CodeUse] | None
    unread: _Unread | None


@dataclass(frozen=True)
class _SentBack:
    """The last submission was sent back, for any reason, with nothing
    submitted since. A submission sent back withdraws the one asked before it,
    as a second submission replaces the first: what is awaited now is the
    submission sent again, and no question is open."""


# Where the fix's conversation stands between two turns.
type _Phase = _StillWriting | _Asked | _SentBack


# Which answer a refusal here is counted as one of, and the check each reason to
# send a submission back is counted under.
_THE_ANSWER: Final = "fix"
_GIVEN_MORE_THAN_ONCE: Final = "given_more_than_once"
_NO_PATCH: Final = "no_patch"
_NOT_SOURCE: Final = "not_source"
_PLACEHOLDER: Final = "placeholder"
_NO_TEST: Final = "no_test"
_CODE_LEFT_OUT: Final = "code_left_out"
_SPOKEN_OF_AS_A_GROUP: Final = "spoken_of_as_a_group"
_EXPLANATION_JUDGE: Final = "explanation_judge"


# The calls that end the fix, a patch or the report that none is needed.
_ENDS_THE_FIX: Final = frozenset({SUBMIT_TOOL_NAME, REPORT_TOOL_NAME})


class _Unfit(NamedTuple):
    """Why a patch, read on its own, is not one to propose: the check that found
    so, and what the submission is told."""

    check: str
    why: str


class _Writing:
    """The fix's conversation as the turn loop drives it (`converse_until`):
    what each turn means, what the model is told next, and every way it ends.
    Two endings are returned from their turn - a verdict that there is nothing
    to change, and the answer about the patch in hand - and every other is a
    failure, so it is raised."""

    def __init__(self,
                 tools: list[ToolDefinition],
                 shown: list[ThreadMessage],
                 spend: Budget,
                 *,
                 suite_naming: SuiteNaming,
                 service: str,
                 read_at: str,
                 readers: _RepositoryReaders,
                 notice: FileNotice,
                 leads: Leads,
                 opening: str,
                 judge: ExplanationJudge,
                 still_wanted: StillWanted,
                 rejected: CountsRejections) -> None:
        self._tools = tools
        self._shown = shown
        self._spend = spend
        self._suite_naming = suite_naming
        # Whose repository every read the model asks for is made in, and the
        # commit it is answered at.
        self._service = service
        self._read_at = read_at
        self._readers = readers
        # What is said beside a file read that is not the file that ran.
        self._notice = notice
        self._leads = leads
        self._judge = judge
        self._still_wanted = still_wanted
        self._rejected = rejected
        # What the judge reads an explanation against, kept as it was sent: the
        # opening whole, every read in the order made as the model was sent it,
        # and every lead handed after the opening, in the order handed.
        self._opening = opening
        self._reads: list[Read] = []
        self._handed: list[ThreadMessage] = []
        self._phase: _Phase = _StillWriting()
        # Everything the model has been told its files leave out, by the file it
        # is gone from: told once, what is still gone was meant to go.
        self._told_gone: set[tuple[str, str]] = set()
        # Whether a call past the bounds has been given for a submission sent
        # back for what its files leave out.
        self._room_for_what_is_gone_given = False
        # Whether one has been given for a turn that answered more than once.
        self._room_to_answer_once_given = False
        # Whether a submission has been sent back for its explanation, by the
        # group check or the judge - after which the group check reads no other.
        self._explanation_sent_back = False
        # Whether the judge has been asked: once a walk, whatever came back.
        self._judge_asked = False
        # The submission it read and flagged nothing in, where there was one: any
        # other that is published is one nobody checked.
        self._found_sound: SubmittedFix | None = None
        # Why it read nothing, where it was asked and did not: a later submission
        # is not judged, so what was true of the first is true of the last.
        self._judge_read_nothing: _Unread | None = None
        # Whether the budget is stretched past its bounds by one call, for the
        # rewrite of a submission sent back or for the answer to its question -
        # granted by the turn that sent it back or asked it, and spent by the
        # next - and whether the answer's has been given. Each is given once,
        # and the rewrite's never after the answer's: a rewrite then would be
        # written and never asked about.
        self._one_call_past_the_bounds = False
        self._answer_room_given = False
        # Whether the call `goes_on` last let through is that stretch - which
        # no bound of the budget's applies to, its time included.
        self._stretching = False

    def goes_on(self) -> bool:
        within_bounds = not self._spend.bounds_reached()
        self._stretching = not within_bounds and self._one_call_past_the_bounds
        self._one_call_past_the_bounds = False

        return within_bounds or self._stretching

    def time_left(self) -> float | None:
        # The stretch is given no bound: it is a call granted past every bound,
        # and a deadline already behind it would end a submitted fix unasked -
        # or cut a rewrite of whole files that would have arrived.
        return None if self._stretching else self._spend.seconds_left()

    def stopped(self) -> NoReturn:
        logger.info("fix stopped, incident no longer wanted")
        raise FixStopped("the incident is no longer wanted")

    def tools(self) -> list[ToolDefinition]:
        return self._tools

    def declined(self, declined: ModelRefused, /) -> NoReturn:
        # Final, and final for its own reason: the evidence would be
        # declined again, so the turns left are not worth spending.
        #
        # Without the refusal's own account, which is the adapter's - a stop
        # reason - and nothing the model wrote: a refusal comes with no
        # words, and that one reached the walk, Slack and the postmortem as
        # "(stop_reason=refusal)". Kept as the cause, for the log.
        logger.warning("model declined to write a fix", extra={"category": declined.category})
        raise FixDeclined("the model declined to write a fix") from declined

    def cut_short(self, cut_short: AnswerTruncated, /) -> NoReturn:
        # A bound was too small, which is what `FixNotAnswered` already
        # means - but room rather than turns, and that difference is the
        # whole of what a reader can act on. Code-Fix asks for the
        # model's entire output ceiling, so an answer that still did not
        # fit is a fix too large to write as whole files, and neither a
        # wider budget nor another attempt changes that.
        #
        # Said without the truncation's own account, the adapter's stop
        # reason, for the reason a refusal is. Kept as the cause.
        logger.warning("answer truncated")

        raise FixNotAnswered(
            "the fix did not fit in the room the model had to write it"
        ) from cut_short

    def unusable(self, unusable: ModelDidNotAnswer, /) -> NoReturn:
        # Neither a bound nor a verdict: the answer came and could not be read,
        # after being asked for again where that could help. Said without the
        # adapter's words, for the reason a refusal is, and logged as an error
        # with them, since what is wrong is Argus's to put right.
        logger.error("model answer could not be used", extra={"failure": str(unusable)})

        raise FixNotAnswered(
            "the model's answer came back in a form that could not be used"
        ) from unusable

    def on_turn(self, turn: Turn, /) -> Ended[_Ending] | list[Exchange]:
        if _answers_more_than_once(turn):
            return self._told(turn, self._no_one_of_them_taken(turn))

        verdict = _the_verdict_in(turn)

        if verdict is not None:
            return Ended(_Ending(verdict, []))

        submitted = _the_submission_in(turn)

        if submitted is not None:
            return self._told(turn, self._a_submission_answered(turn, submitted))

        answered = _the_answer_in(turn)

        if answered is not None and isinstance(self._phase, _Asked):
            # The answer about the patch in hand. Yes holds it back; no lets it
            # be opened.
            return Ended(_Ending(answered if answered.answer else self._phase.fix,
                                 self._phase.outside, self._phase.unread))

        return self._told(
            turn, self._reads_answered(turn),
            reads={call.id for call in turn.tool_calls if call.name != ANSWER_TOOL_NAME}
        )

    def _no_one_of_them_taken(self, turn: Turn) -> list[ToolResult]:
        """What each call is told in a turn that submitted twice, or submitted and
        reported that there is nothing to change: that none was taken.

        Refused before any is read, because the calls do not say which is the
        answer, and either reading loses something in silence: the first patch taken
        opens half the fix, and the report taken drops the patch beside it. Given one
        call past the bounds, once, so that a turn answered twice on the last call is
        not the end of a fix already written; a model that keeps doing it runs out."""
        logger.warning("fix answered more than once in a turn")

        if self._given_a_call_past_the_bounds(given_before=self._room_to_answer_once_given):
            self._room_to_answer_once_given = True

        return self._sent_back(turn, _ANSWERED_MORE_THAN_ONCE, by=_GIVEN_MORE_THAN_ONCE)

    def _a_submission_answered(self, turn: Turn, submitted: SubmittedFix) -> list[ToolResult]:
        """What each call in a turn that submitted a fix is told: why it was sent
        back, by the first check that stops it, or the question it is asked.

        A patch that cannot be proposed as it was sent is given no call past the
        budget's bounds, so a model that keeps sending it runs out. Each check
        after that one may give the rewrite it asks for a call past them, where
        they are reached."""
        unfit = _why_it_cannot_be_proposed(submitted.files, self._suite_naming)

        if unfit is not None:
            return self._sent_back(turn, unfit.why, by=unfit.check)

        outside = _the_code_outside(submitted, self._read_at, self._readers,
                                    service=self._service)
        untold = self._not_told_of(outside.read.gone) if outside is not None else {}

        if untold:
            # Sent back ahead of every check on the words, and before the
            # one judging a walk has is spent on a patch that may be half a
            # file. By name rather than once: the same names gone again are
            # meant to be, and another file left out is another mistake -
            # told alone, or a removal already meant is asked about twice.
            # The room for a rewrite past the bounds is given once all the
            # same, so a model leaving out something new each time runs out,
            # and what it left out is never opened.
            logger.warning("patch leaves out what its files define",
                           extra={"paths": sorted(untold)})
            self._told_gone |= {(path, name) for path, names in untold.items()
                                for name in names}

            if self._given_a_call_past_the_bounds(
                given_before=self._room_for_what_is_gone_given
            ):
                self._room_for_what_is_gone_given = True

            return self._sent_back(turn, _that_leaves_code_out(untold), by=_CODE_LEFT_OUT)

        if outside is not None and not self._explanation_sent_back:
            group = the_group_outside(submitted.explanation or "", submitted.patch(),
                                      outside.listing, outside.read.defined)

            if group is not None:
                # Sent back before it is asked anything, with what the code
                # outside the patch does said by the code itself - once, as an
                # empty patch is, before it is believed: a rewrite that still
                # trips the check is asked its question rather than sent back
                # until the budget runs out and the fix with it.
                logger.warning("explanation speaks of code outside the patch as a group")
                self._explanation_sent_back = True
                self._given_a_call_past_the_bounds()

                return self._sent_back(turn, _spoken_of_together(group, outside.read),
                                       by=_SPOKEN_OF_AS_A_GROUP)

        # Judged only where the checks before it let it through, and before
        # the stretch is reckoned, so the room either is given in counts the
        # time the judge took.
        flagged = self._the_claims_flagged(submitted)

        if flagged:
            # Sent back down the group check's path, with each claim the
            # judge flagged and why - the only words here that are the
            # judge's, and they name the tool, so what comes back is a
            # submission, files and all. It is not judged: it may change the
            # patch, and it is the one asked, opened and graded.
            logger.warning("explanation sent back by its judge")
            self._explanation_sent_back = True
            self._given_a_call_past_the_bounds()

            return self._sent_back(turn, the_explanation_sent_back(flagged),
                                   by=_EXPLANATION_JUDGE)

        # Asked about rather than returned. A second submission replaces the
        # first, and is asked about in turn.
        self._phase = _Asked(submitted,
                             outside.read.uses if outside is not None else None,
                             self._why_unread(submitted))

        if self._given_a_call_past_the_bounds():
            self._answer_room_given = True

        return [_the_question_or_not_run(call) for call in turn.tool_calls]

    def _given_a_call_past_the_bounds(self, *, given_before: bool = False) -> bool:
        """Stretches the budget by one call where a bound is already reached, and
        says whether it did: never once the answer's own call has been given, nor
        where this kind of room was `given_before`. Which kind it was is the
        caller's to mark."""
        self._one_call_past_the_bounds = (bool(self._spend.bounds_reached())
                                          and not self._answer_room_given
                                          and not given_before)

        return self._one_call_past_the_bounds

    def _sent_back(self, turn: Turn, why: str, *, by: str) -> list[ToolResult]:
        """What each call in a turn whose submission was sent back is told, the
        submission sent again being what is awaited from here - and the refusal
        counted, under the check that sent it back (`by`).

        One result for every call, as a turn asked its question has: the API
        refuses a request whose calls are not all answered. The submission - each,
        in a turn that answered more than once, and a report beside one - gets
        `why` it was sent back - a failure rather than a remark, because `failed`
        is what tells the model this is something to recover from rather than
        evidence about the incident. Anything sent with it waits for the
        submission sent again - including an answer, which no question is open
        for.
        """
        self._phase = _SentBack()
        self._rejected(_THE_ANSWER, [by])

        return [
            ToolResult(call_id=call.id, content=why, failed=True)
            if call.name in _ENDS_THE_FIX
            else ToolResult(call_id=call.id, content=NOT_AN_ANSWER, failed=True)
            if call.name == ANSWER_TOOL_NAME
            else ToolResult(call_id=call.id, content=NOT_RUN_WHILE_SENT_BACK)
            for call in turn.tool_calls
        ]

    def _reads_answered(self, turn: Turn) -> list[ToolResult]:
        """What each call in a turn that neither submitted nor ended anything is
        told: what the repository answered, or that an answer counted for
        nothing."""
        asked = self._phase.fix if isinstance(self._phase, _Asked) else None

        return [
            _an_answer_that_counts_for_nothing(call, asked)
            if call.name == ANSWER_TOOL_NAME
            else the_answer_to(
                call, self._read_at, self._readers.search, self._readers.search_by_meaning,
                self._readers.list_files, self._readers.read_file, self._notice,
                service=self._service
            )
            for call in turn.tool_calls
        ]

    def _told(self,
              turn: Turn,
              results: list[ToolResult],
              *,
              reads: Collection[str] = frozenset()) -> list[Exchange]:
        """What the model is told next: `results`, with what people wrote since
        the last turn and the warning where it is due. `reads` are the calls that
        read the repository - the only results ever withheld."""
        # Asked after every turn, as `still_wanted` is before one: a person
        # writes while the model reads, and what they wrote rides on this
        # reply rather than waiting for a fix there may never be another of.
        written_since = not_yet_shown(self._leads(), self._shown)
        self._shown = [*self._shown, *written_since]
        self._handed = [*self._handed, *written_since]

        # No warning to submit while a question is open: what is wanted then
        # is the answer, and "submit the fix now" would ask for the patch
        # already sent.
        question_open = isinstance(self._phase, _Asked)

        # Only the reads are weighed: a submission sent back, a question and the
        # warning are the loop's own words and the news is people's, each sent
        # whatever its size, so their room is taken first. Nothing to settle: a read's receipt is
        # kept as it is made, and Code-Fix publishes nothing of its reads.
        #
        # The warning rides on the last result with the news, as it always has,
        # rather than following as a notice: Code-Fix has no live eval to say
        # whether moving it helps, and its samples - whole files, on Opus - are
        # the dear ones. Moving it unmeasured would change every fix's last
        # turn on a guess; the Investigator's moved behind its eval.
        sent = within_room(
            results,
            self._spend.room_after(turn),
            weighed=reads,
            postscript=_the_postscript(
                one_call_left=self._spend.is_on_its_last_call() and not question_open,
                news=what_people_wrote_since(written_since)
            ),
            notice=""
        )
        # Each read as the model was sent it - a withheld answer as withheld -
        # for the judge; what Argus said in reply to anything else is no read.
        calls = {call.id: call for call in turn.tool_calls}
        self._reads = [*self._reads, *(
            Read(calls[result.call_id].name, _the_argument_of(calls[result.call_id]),
                 result.content, result.failed)
            for result in sent.results if result.call_id in reads
        )]

        return told_next(sent, nothing_asked=(THE_QUESTION_A_SUBMISSION_IS_ASKED if question_open
                                              else _A_TURN_THAT_ASKED_FOR_NOTHING))

    def _not_told_of(self, gone: Mapping[str, Sequence[str]]) -> dict[str, list[str]]:
        """What of `gone` the model has not been told of yet, by file - no entry
        for a file it has been told all of."""
        untold = {path: [name for name in names if (path, name) not in self._told_gone]
                  for path, names in gone.items()}

        return {path: names for path, names in untold.items() if names}

    def _the_claims_flagged(self, submitted: SubmittedFix) -> list[FlaggedClaim]:
        """The claims the judge flags in `submitted`'s explanation - or none,
        where it is not asked.

        Asked once a walk, of the first submission every check lets through
        whose explanation has words in it - one made again after the group
        check sent it back included: a revision nobody read said a rollback
        had happened where none had. Once asked it is not asked again, whatever
        came back.

        An explanation with nothing to quote is skipped without spending that
        one ask, since no flag on it could be kept - so the next submission may
        follow its question. One made in a stretch, whether that question or the
        group check's send-back gave it, is never judged: a claim flagged there
        would have no call left to be answered in. So what it judges is never in
        a stretch, and the time Code-Fix has left is always a figure.

        Not asked once the incident is no longer wanted: its call would be
        paid for on a fix nobody wants, and the walk stops before the next
        turn. Out of time, the submission goes unjudged and is asked its
        question, said in a warning; a judge that did not answer leaves it
        unjudged the same way. Why is kept for the pull request
        (`_why_unread`). Anything else reaches the caller."""
        explanation = submitted.explanation or ""

        if (self._judge_asked or self._stretching
                or not has_anything_to_quote(explanation)):
            return []

        self._judge_asked = True

        if not self._still_wanted():
            return []

        record = the_record(self._opening, self._reads, self._handed, submitted.patch(),
                            EXPLANATION_INSTRUCTION)

        try:
            flagged = self._judge(explanation, record=record,
                                  within=self._spend.seconds_left())
        except OutOfTime:
            logger.warning("explanation went unjudged, out of time")
            self._judge_read_nothing = _Unread.OUT_OF_TIME

            return []

        if flagged is None:
            self._judge_read_nothing = _Unread.DID_NOT_ANSWER
        elif not flagged:
            self._found_sound = submitted

        return flagged or []

    def _why_unread(self, submitted: SubmittedFix) -> _Unread | None:
        """Why this fix is not one the judge read and found sound, or `None` where it
        is.

        `None` too where the explanation has no words, which is nothing left
        unchecked. What the judge is handed is an explanation and a patch, so a fix
        that differs in either from the one it found sound is one it did not read. A
        fix sent back for its flags is read by nobody when it comes back, by design,
        and is said to be so even where it came back unchanged.
        A judge never asked by the time a submission with words is asked its
        question was kept from it by the budget alone - a submission inside it
        is judged first - or by the incident no longer wanted, which ends the
        walk before anything is opened."""
        if not has_anything_to_quote(submitted.explanation or ""):
            return None

        if not self._judge_asked:
            return _Unread.PAST_THE_BUDGET

        if self._judge_read_nothing is not None:
            return self._judge_read_nothing

        return None if _reads_as(submitted, self._found_sound) else _Unread.SUBMITTED_AGAIN

    def ran_out(self) -> NoReturn:
        reached = self._spend.bounds_reached()
        logger.warning("fix ran out of budget",
                       extra={"bounds": [bound.value for bound in reached]})

        raise self._not_answered(reached)

    def out_of_time(self, out_of_time: OutOfTime, /) -> NoReturn:
        # The time named whether or not the budget has reached it yet: the call
        # was cut at the deadline, or a retry could not be waited for inside it.
        reached = self._spend.bounds_reached()
        with_time = [bound for bound in Bound if bound in reached or bound is Bound.TIME]
        logger.warning("fix ran out of time while the model was asked",
                       extra={"bounds": [bound.value for bound in with_time]})

        raise self._not_answered(with_time) from out_of_time

    def _not_answered(self, reached: list[Bound]) -> FixNotAnswered:
        """Running out, said for where the conversation stood and which bounds
        ended it."""
        if isinstance(self._phase, _Asked):
            return FixNotAnswered(
                "the agent submitted a fix and never said whether it needs code "
                "outside the repository"
            )

        # Which bound ended it, named for the human who has to act on it. It was
        # "turns" while the call count was the only way to run out; there are
        # three ways now, they are widened in three different places, and
        # widening the one that was never the problem is a wasted afternoon.
        bounds = ", ".join(bound.value for bound in reached)

        # A submission was made and sent back, which is not the same as none made:
        # told none was, a reader looks at an agent that never got as far as a fix.
        if isinstance(self._phase, _SentBack):
            return FixNotAnswered(
                f"the agent's last submission was sent back, and it ran out of {bounds} "
                "before submitting again"
            )

        return FixNotAnswered(
            f"the agent read until it ran out of {bounds} without submitting a fix"
        )


def _the_postscript(*, one_call_left: bool, news: str = "") -> str:
    """What rides on the reply to one turn's requests: the news, and the warning
    if it is due.

    The warning rides on the last result rather than travelling as a message
    of its own, because it is not a separate thing to weigh - it is the
    condition under which everything else in this reply should be read. The
    investigator's loop says it the same way, for the same reason. `news` -
    what people wrote in the thread since the last turn - rides the same way,
    for the reason it arrives at all: between two turns, never inside one.

    A turn that asked for nothing has no result to ride on, so it is answered
    in words of its own and both ride on those instead (`told_next`) - the
    question again while one is open, since what is wanted then is the answer,
    not another read or patch. Dropped there, the news would be counted as
    shown and never sent, and the thread would not be asked about it again.

    Without the warning a model spends its last call asking for one more file
    and everything it read is thrown away as no fix proposed - which reads as a
    verdict on code nobody finished looking at. That costs more here than
    anywhere else: the turns being discarded are whole files.
    """
    return news + (_ONE_CALL_LEFT if one_call_left else "")


def _why_it_cannot_be_proposed(files: Sequence[ProposedFile],
                               suite_naming: SuiteNaming) -> _Unfit | None:
    """What a submission is told where its patch, read on its own, is not one to
    propose - the first of what is wrong with it - or `None` where nothing is."""
    if not files:
        # A patch with nothing in it, which the submission's own schema
        # refuses - so this is one whose every entry was dropped as
        # unreadable rather than one the model sent empty on purpose. It
        # meant to attach a patch, and sent back it gets the turn to.
        #
        # Never read as a verdict, however often it arrives. The verdict is
        # a tool of its own, so a model that wanted it would have called
        # it, and reporting this as "there is nothing to change" would put
        # a conclusion in its mouth - which is what happened, on a live run
        # that submitted one naming the file and the bound it wanted. A
        # model that keeps sending this runs out instead, and running out
        # is what a reader is told.
        logger.warning("patch was empty")

        return _Unfit(_NO_PATCH, _NO_PATCH_WAS_ATTACHED)

    not_source = the_paths_whose_content_is_not_source(files)

    if not_source:
        # A patch that cannot be read as the language it is written in,
        # which is a submission to recover from rather than one to
        # propose. Sent back for the reason an empty one is: the model has
        # decided what to write and is one turn from writing it properly.
        logger.warning("patch is not source", extra={"paths": not_source})

        return _Unfit(_NOT_SOURCE, _that_is_not_source(not_source))

    placeholders = the_paths_whose_content_is_a_placeholder(files)

    if placeholders:
        # A file that parses and stands in for the one it names. Dropped, the
        # rest of the patch was proposed without the file the fix is in, so
        # it is sent back every time, as one that is not source is.
        logger.warning("patch holds a placeholder", extra={"paths": placeholders})

        return _Unfit(_PLACEHOLDER, _that_is_a_placeholder(placeholders))

    if not (brings_a_test(files, suite_naming)
            or changes_only_configuration(proposed.path for proposed in files)):
        # A patch to code that brings no test, which proves nothing however
        # sound it is. Sent back every time, as one that is not source is: a
        # model that keeps sending it runs out, and no pull request is
        # opened on a fix its postmortem would send a reader to test.
        logger.warning("patch brings no test")

        return _Unfit(_NO_TEST, _no_test_was_brought(suite_naming))

    return None


def _that_is_not_source(paths: list[str]) -> str:
    """What a submission is told where a file's content is not the language it is.

    The paths are named. What happened on the run this exists for is that the
    model wrote the whole module into its explanation and pointed `content` at
    it - so a complaint that did not say which file it means would be answered by
    a model re-reading its own prose for the answer it already has.

    Said as "not source" rather than as the parser's message. A `SyntaxError` from
    line one of `(see above)` describes the placeholder rather than the mistake,
    and the mistake is that a pointer was sent where a file belongs.
    """
    return (
        f"The content submitted for {', '.join(paths)} is not source - it "
        f"does not parse as Python, so writing it out would replace the file "
        f"with something nothing can read. Submit again with that file's "
        f"whole new text as the value of its content, and nothing referring "
        f"to text written anywhere else."
    )


def _that_is_a_placeholder(paths: list[str]) -> str:
    """What a submission is told where a file's content stands in for the file -
    naming the paths, for the reasons one that is not source is."""
    return (
        f"The content submitted for {', '.join(paths)} is a placeholder and not "
        f"the file - written out, it would replace the whole file with it. "
        f"Submit again with that file's whole new text as the value of its "
        f"content, beside every other file the fix touches."
    )


def _that_leaves_code_out(gone: Mapping[str, Sequence[str]]) -> str:
    """What a submission is told its files leave out, file by file: `gone`, what
    it was not told of before.

    Both readings are named, and what to do under each: told only that code is
    missing, a model that meant to remove it would put it back.
    """
    rows = "\n".join(f"  {path}: {', '.join(names)}" for path, names in gone.items())

    return (
        "That submission was not opened. Each file you send replaces the whole "
        f"file, and yours leave out code these files hold now:\n{rows}\n\n"
        "If you left it out by mistake, submit again with the whole content of "
        "every file the fix touches. If you meant to remove it, submit the same "
        "files again."
    )


def _no_test_was_brought(suite_naming: SuiteNaming) -> str:
    """What a submission is told where it changes code and none of its files is a
    test.

    The other ending is named, as the empty patch's is: told only that a test is
    missing, a model that had found nothing to change would invent a change to
    test.
    """
    return (
        "That submission changes code and brought no test, so it was not "
        "proposed. Submit again with the test that exposes the fault beside the "
        f"fix, in a file named {suite_naming.a_new_test_is_named}: it fails against "
        "the code as it stands and passes with your change. If what you meant is that "
        f"the code needs no change, that is a complete answer and {REPORT_TOOL_NAME} is "
        "how to give it."
    )


class _OutsideRead(NamedTuple):
    """How the code outside a patch uses what it changes, and every file the
    repository holds - what a sentence about that code is recognised by."""

    read: CodeOutsideThePatch
    listing: list[str]


def _the_code_outside(submitted: SubmittedFix,
                      read_at: str,
                      readers: _RepositoryReaders,
                      *,
                      service: str) -> _OutsideRead | None:
    """How the code outside a submission's patch uses what it changes, at the
    commit the patch was written against - `None` where the read tier could
    not say.

    Checked rather than blocked on: a source that could not be fetched is no
    reason to hold back a fix. The warning says that the check was skipped, and
    the pull request says it to whoever approves the fix."""
    try:
        return _OutsideRead(
            read=readers.code_outside(submitted.patch(), read_at, service=service),
            listing=readers.list_files(read_at, service=service)
        )
    except Exception:
        logger.warning("code outside the patch could not be read", exc_info=True)

        return None


def _spoken_of_together(paragraph: str, outside: CodeOutsideThePatch) -> str:
    """What a submission is told where a paragraph speaks of several pieces of
    code outside its patch at once: the paragraph, with what that code does said
    by the code itself.

    Every file stays as it was - nothing is wrong with the patch - and what is
    asked again is the words: the explanation, and the comments in the files,
    where the same sentence was found living too.
    """
    names = list(dict.fromkeys(use.name for use in outside.uses))
    rows = "\n".join(_a_row(use) for use in outside.uses)
    what_it_does = (
        f"How the code outside your patch uses {_listed(names)}, which your patch "
        f"changes, is published beside the explanation, said by Argus from the code "
        f"itself:\n{rows}\n\nSo the explanation does not say it. "
        if outside.uses else ""
    )

    return f"{_SPOKEN_OF_TOGETHER}\n\n{paragraph}\n\n{what_it_does}{_SAY_ONLY_YOUR_OWN}"


def _the_argument_of(call: ToolCall) -> str:
    """What a read was asked for - the path, the query or the description -
    as the judge's record heads its answer; nothing for a read that takes
    none."""
    for argument in (PATH_ARGUMENT, QUERY_ARGUMENT, DESCRIPTION_ARGUMENT):
        if argument in call.arguments:
            return str(call.arguments[argument])

    return ""


def _a_row(use: CodeUse) -> str:
    """One line outside a patch, where it is and what it does - said the same
    way to the model and to whoever reads the pull request."""
    function = f", in {use.function}" if use.function else ""

    return f"  {use.path}:{use.line}{function}: {use.does}"


def _listed(names: list[str]) -> str:
    """Names as a sentence lists them."""
    return names[0] if len(names) == 1 else f"{', '.join(names[:-1])} and {names[-1]}"


def _reads_as(submitted: SubmittedFix, judged: SubmittedFix | None) -> bool:
    """Whether a fix is, in all its judge is handed of one, the fix `judged`: the
    same explanation over the same files."""
    return judged is not None and (
        (submitted.explanation, submitted.patch()) == (judged.explanation, judged.patch())
    )


def _answers_more_than_once(turn: Turn) -> bool:
    """Whether a turn that submitted a patch also submitted another, or reported
    that there is nothing to change."""
    submitted = len(the_calls(turn, SUBMIT_TOOL_NAME))

    return submitted > 1 or (submitted == 1 and the_call(turn, REPORT_TOOL_NAME) is not None)


def _the_verdict_in(turn: Turn) -> SubmittedFix | None:
    """The judgement that nothing needs changing, if this turn reached one.

    Said as a `SubmittedFix` carrying no files, because that is what it is to
    everything downstream: no branch, no proposal, and an explanation for the
    person who has to accept that no fix is coming. What the second tool buys
    is not a second type - it is that reaching this no longer depends on
    reading a patch that turned out to be empty.

    Believed the first time, unlike an empty patch. Only this tool means this,
    so there is no other reading to rule out.
    """
    reporting = the_call(turn, REPORT_TOOL_NAME)

    if reporting is None:
        return None

    try:
        return SubmittedFix.model_validate(
            {EXPLANATION_FIELD: reporting.arguments.get(EXPLANATION_FIELD)}
        )
    except (ValidationError, TypeError):
        return None


def _the_answer_in(turn: Turn) -> AnswerToTheQuestion | None:
    """The answer to the question a submission is asked, if this turn gave one
    that could be read - and none where it gave both, a yes and a no: which came
    first says nothing of which was meant, and one opens a pull request that the
    other holds back."""
    readable = [answer for call in the_calls(turn, ANSWER_TOOL_NAME)
                if (answer := _the_answer_given_by(call)) is not None]

    return readable[0] if len({answer.answer for answer in readable}) == 1 else None


def _the_answer_given_by(answering: ToolCall) -> AnswerToTheQuestion | None:
    """What one call answered, or `None` where it could not be read."""
    try:
        return AnswerToTheQuestion.model_validate(answering.arguments)
    except (ValidationError, TypeError):
        return None


def _the_question_or_not_run(call: ToolCall) -> ToolResult:
    """What each call in a turn that submitted a patch is told.

    The submission is asked its question. Anything else sent with it waits for
    the answer - including an answer, which was given before anything was
    asked and so is not the answer to it.
    """
    if call.name == SUBMIT_TOOL_NAME:
        return ToolResult(call_id=call.id, content=THE_QUESTION_A_SUBMISSION_IS_ASKED)

    if call.name == ANSWER_TOOL_NAME:
        return ToolResult(call_id=call.id, content=NOT_AN_ANSWER, failed=True)

    return ToolResult(call_id=call.id, content=NOT_RUN_WHILE_ASKED)


def _an_answer_that_counts_for_nothing(call: ToolCall,
                                       asked: SubmittedFix | None) -> ToolResult:
    """An answer with no question open, or one that could not be read.

    With no patch asked about, it is told so. With one, the answer did not
    parse, or the turn answered both ways, so the question is put again.
    """
    if asked is None:
        return ToolResult(call_id=call.id, content=NOT_AN_ANSWER, failed=True)

    return ToolResult(
        call_id=call.id, content=THE_QUESTION_A_SUBMISSION_IS_ASKED, failed=True
    )


def _the_submission_in(turn: Turn) -> SubmittedFix | None:
    """The fix, if this turn carried one that could be read.

    A submission that will not validate is treated as no submission, which
    leaves the loop running and the model free to answer again. Every field of
    `SubmittedFix` is optional and its validators drop rather than refuse, so
    reaching here at all takes an argument payload that is not an object.
    """
    submitting = the_call(turn, SUBMIT_TOOL_NAME)

    if submitting is None:
        return None

    try:
        return SubmittedFix.model_validate(submitting.arguments)
    except (ValidationError, TypeError):
        return None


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
                  unread: _Unread | None) -> str:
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
        *(_a_row(use) for use in uses_outside)
    ] if uses_outside else []

    return "\n".join([
        submitted.explanation or "No explanation was given.",
        *unchecked,
        *outside,
        "",
        "---",
        "",
        f"Proposed by Argus for incident `{incident_id}`.",
        f"The investigation concluded: {what_it_concluded(hypothesis)}",
        "",
        "This is a draft. Argus cannot merge it - review it as you would any "
        "change from somebody who has not run the service."
    ])

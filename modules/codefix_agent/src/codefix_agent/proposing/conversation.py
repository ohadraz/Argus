"""The conversation the model writes a fix in: what each turn means, what it is told next, and
every way it ends.
"""

from __future__ import annotations

import logging
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from typing import Final, NamedTuple

from agent_runtime import (
    AnswerTruncated,
    Bound,
    Budget,
    CountsRejections,
    Ended,
    Exchange,
    ModelDidNotAnswer,
    ModelRefused,
    OutOfTime,
    ToolCall,
    ToolDefinition,
    ToolResult,
    Turn,
    the_call,
    the_calls,
    told_next,
    within_room,
)
from conversation_contract import Leads, ThreadMessage, not_yet_shown
from core.still_wanted import StillWanted
from fix_contract import CodeOutsideThePatch, Declined, NotAnswered, Stopped
from target_repository import SuiteNaming

from codefix_agent.grouping import the_group_outside
from codefix_agent.judging import ExplanationJudge, Read, the_explanation_sent_back, the_record
from codefix_agent.opening import what_people_wrote_since
from codefix_agent.past_the_bounds import CallsPastTheBounds, GivenFor
from codefix_agent.prompting import (
    ANSWER_TOOL_NAME,
    EXPLANATION_FIELD,
    EXPLANATION_INSTRUCTION,
    NOT_AN_ANSWER,
    NOT_RUN_WHILE_ASKED,
    NOT_RUN_WHILE_SENT_BACK,
    REPORT_TOOL_NAME,
    SUBMIT_TOOL_NAME,
    THE_QUESTION_A_SUBMISSION_IS_ASKED,
    AnswerToTheQuestion,
    SubmittedFix,
)
from codefix_agent.proposing.fitness import (
    spoken_of_together,
    that_leaves_code_out,
    the_code_outside,
    why_it_cannot_be_proposed,
)
from codefix_agent.proposing.judged_once import JudgedOnce, Unread
from codefix_agent.repository_at import RepositoryAt
from codefix_agent.retrieval import FileNotice
from codefix_agent.tools import DESCRIPTION_ARGUMENT, PATH_ARGUMENT, QUERY_ARGUMENT, the_answer_to

logger = logging.getLogger(__name__)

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


class Ending(NamedTuple):
    """What the conversation came to: the fix, or the answer that holds it
    back; what the read tier says of the code outside the patch and the files it
    replaces, `None` where that could not be read, and where nothing was
    submitted; and why its judge did not read it - `None` where it did, where
    there were no words to read, and where nothing was submitted."""

    submitted: SubmittedFix | AnswerToTheQuestion
    outside: CodeOutsideThePatch | None
    unread: Unread | None = None


# How the conversation ended: with something to act on, or with why there is none.
type HowItEnded = Ending | NotAnswered | Declined | Stopped


@dataclass(frozen=True)
class _StillWriting:
    """Nothing submitted yet: the model is reading, or has only said things."""


@dataclass(frozen=True)
class _Asked:
    """A submission the question is open about, what the read tier says of the
    code outside its patch and the files it replaces, `None` where that could not
    be read, and why the judge did not read it, where it did not. A second
    submission replaces it, and is asked about in turn."""

    fix: SubmittedFix
    outside: CodeOutsideThePatch | None
    unread: Unread | None


@dataclass(frozen=True)
class _SentBack:
    """The last submission was sent back, for any reason, with nothing
    submitted since. A submission sent back withdraws the one asked before it,
    as a second submission replaces the first: what is awaited now is the
    submission sent again, and no question is open."""


# Where the fix's conversation stands between two turns.
type _Phase = _StillWriting | _Asked | _SentBack

# Which answer a refusal here is counted as one of, and the check each reason to
# send a submission back is counted under, beside those a patch alone is found unfit by
# (`fitness`).
_THE_ANSWER: Final = "fix"
_GIVEN_MORE_THAN_ONCE: Final = "given_more_than_once"

_CODE_LEFT_OUT: Final = "code_left_out"
_SPOKEN_OF_AS_A_GROUP: Final = "spoken_of_as_a_group"
_EXPLANATION_JUDGE: Final = "explanation_judge"


# The calls that end the fix, a patch or the report that none is needed.
_ENDS_THE_FIX: Final = frozenset({SUBMIT_TOOL_NAME, REPORT_TOOL_NAME})


class Writing:
    """The fix's conversation as the turn loop drives it (`converse_until`):
    what each turn means, what the model is told next, and every way it ends.
    Two endings come of a turn - a verdict that there is nothing to change, and
    the answer about the patch in hand. In every other the model came to
    neither, and what is answered says why."""

    def __init__(self,
                 tools: list[ToolDefinition],
                 shown: list[ThreadMessage],
                 spend: Budget,
                 *,
                 suite_naming: SuiteNaming,
                 read: RepositoryAt,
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
        # The repository every read the model asks for is made in, at the commit
        # it is answered at.
        self._read = read
        # What is said beside a file read that is not the file that ran.
        self._notice = notice
        self._leads = leads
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
        # Whether there is another call, the ones given past the bounds included:
        # for the rewrite of a submission sent back, and for the answer to its
        # question.
        self._calls = CallsPastTheBounds(spend)
        # Whether a submission has been sent back for its explanation, by the
        # group check or the judge - after which the group check reads no other.
        self._explanation_sent_back = False
        self._judged = JudgedOnce(judge, still_wanted=still_wanted, spend=spend,
                                  calls=self._calls)

    def goes_on(self) -> bool:
        return self._calls.goes_on()

    def time_left(self) -> float | None:
        return self._calls.time_left()

    def stopped(self) -> Stopped:
        logger.info("fix stopped, incident no longer wanted")
        return Stopped()

    def tools(self) -> list[ToolDefinition]:
        return self._tools

    def declined(self, declined: ModelRefused, /) -> Declined:
        # Final, and final for its own reason: the evidence would be
        # declined again, so the turns left are not worth spending.
        #
        # Without the refusal's own account, which is the adapter's - a stop
        # reason - and nothing the model wrote: a refusal comes with no words.
        logger.warning("model declined to write a fix", extra={"category": declined.category})
        return Declined()

    def cut_short(self, cut_short: AnswerTruncated, /) -> NotAnswered:
        # A bound was too small, which is what `NotAnswered` already
        # means - but room rather than turns, and that difference is the
        # whole of what a reader can act on. Code-Fix asks for the
        # model's entire output ceiling, so an answer that still did not
        # fit is a fix too large to write as whole files, and neither a
        # wider budget nor another attempt changes that.
        #
        # Said without the truncation's own account, the adapter's stop
        # reason, for the reason a refusal is.
        logger.warning("answer truncated")

        return NotAnswered("the fix did not fit in the room the model had to write it")

    def unusable(self, unusable: ModelDidNotAnswer, /) -> NotAnswered:
        # Neither a bound nor a verdict: the answer came and could not be read,
        # after being asked for again where that could help. Said without the
        # adapter's words, for the reason a refusal is, and logged as an error
        # with them, since what is wrong is Argus's to put right.
        logger.error("model answer could not be used", extra={"failure": str(unusable)})

        return NotAnswered("the model's answer came back in a form that could not be used")

    def on_turn(self, turn: Turn, /) -> Ended[Ending] | list[Exchange]:
        if _answers_more_than_once(turn):
            return self._told(turn, self._no_one_of_them_taken(turn))

        verdict = _the_verdict_in(turn)

        if verdict is not None:
            return Ended(Ending(verdict, None))

        submitted = _the_submission_in(turn)

        if submitted is not None:
            return self._told(turn, self._a_submission_answered(turn, submitted))

        answered = _the_answer_in(turn)

        if answered is not None and isinstance(self._phase, _Asked):
            # The answer about the patch in hand. Yes holds it back; no lets it
            # be opened.
            return Ended(Ending(answered if answered.answer else self._phase.fix,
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

        self._calls.give(GivenFor.ANSWERED_MORE_THAN_ONCE)

        return self._sent_back(turn, _ANSWERED_MORE_THAN_ONCE, by=_GIVEN_MORE_THAN_ONCE)

    def _a_submission_answered(self, turn: Turn, submitted: SubmittedFix) -> list[ToolResult]:
        """What each call in a turn that submitted a fix is told: why it was sent
        back, by the first check that stops it, or the question it is asked.

        A patch that cannot be proposed as it was sent is given no call past the
        budget's bounds, so a model that keeps sending it runs out. Each check
        after that one may give the rewrite it asks for a call past them, where
        they are reached."""
        unfit = why_it_cannot_be_proposed(submitted.files, self._suite_naming)

        if unfit is not None:
            return self._sent_back(turn, unfit.why, by=unfit.check)

        outside = the_code_outside(submitted, self._read)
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
            self._calls.give(GivenFor.CODE_LEFT_OUT)

            return self._sent_back(turn, that_leaves_code_out(untold), by=_CODE_LEFT_OUT)

        if outside is not None and not self._explanation_sent_back:
            group = the_group_outside(submitted.explanation or "", submitted.patch(),
                                      outside.listing, outside.read.defined)

            if group is not None:
                # Sent back before it is asked anything, with what the code
                # outside the patch does said by the code itself - and only
                # once, where an empty patch is sent back every time: a rewrite
                # that still trips the check is asked its question rather than
                # sent back until the budget runs out and the fix with it.
                logger.warning("explanation speaks of code outside the patch as a group")
                self._explanation_sent_back = True
                self._calls.give(GivenFor.SPOKEN_OF_AS_A_GROUP)

                return self._sent_back(turn, spoken_of_together(group, outside.read),
                                       by=_SPOKEN_OF_AS_A_GROUP)

        # Judged only where the checks before it let it through, and before
        # the call past the bounds is reckoned, so the one either is given counts
        # the time the judge took.
        flagged = self._judged.claims_flagged(
            submitted, the_record(self._opening, self._reads, self._handed,
                                  submitted.patch(), EXPLANATION_INSTRUCTION)
        )

        if flagged:
            # Sent back down the group check's path, with each claim the
            # judge flagged and why - the only words here that are the
            # judge's, and they name the tool, so what comes back is a
            # submission, files and all. It is not judged: it may change the
            # patch, and it is the one asked, opened and graded.
            logger.warning("explanation sent back by its judge")
            self._explanation_sent_back = True
            self._calls.give(GivenFor.JUDGED_WRONG)

            return self._sent_back(turn, the_explanation_sent_back(flagged),
                                   by=_EXPLANATION_JUDGE)

        # Asked about rather than returned. A second submission replaces the
        # first, and is asked about in turn.
        self._phase = _Asked(submitted,
                             outside.read if outside is not None else None,
                             self._judged.why_unread(submitted))

        self._calls.give(GivenFor.ITS_QUESTION)

        return [_the_question_or_not_run(call) for call in turn.tool_calls]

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
            else the_answer_to(call, self._read, self._notice)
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
        # whatever its size, so their room is taken first. Nothing to settle: Code-Fix
        # publishes nothing of its reads.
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

    def ran_out(self) -> NotAnswered:
        reached = self._spend.bounds_reached()
        logger.warning("fix ran out of budget",
                       extra={"bounds": [bound.value for bound in reached]})

        return self._not_answered(reached)

    def out_of_time(self, out_of_time: OutOfTime, /) -> NotAnswered:
        # The time named whether or not the budget has reached it yet: the call
        # was cut at the deadline, or a retry could not be waited for inside it.
        reached = self._spend.bounds_reached()
        with_time = [bound for bound in Bound if bound in reached or bound is Bound.TIME]
        logger.warning("fix ran out of time while the model was asked",
                       extra={"bounds": [bound.value for bound in with_time]})

        return self._not_answered(with_time)

    def _not_answered(self, reached: list[Bound]) -> NotAnswered:
        """Running out, said for where the conversation stood and which bounds
        ended it."""
        if isinstance(self._phase, _Asked):
            return NotAnswered(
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
            return NotAnswered(
                f"the agent's last submission was sent back, and it ran out of {bounds} "
                "before submitting again"
            )

        return NotAnswered(
            f"the agent read until it ran out of {bounds} without submitting a fix"
        )


def _the_postscript(*, one_call_left: bool, news: str = "") -> str:
    """What rides on the reply to one turn's requests: the news, and the warning
    if it is due.

    The warning rides on the last result, and what its absence costs is why it is there
    at all: `_ONE_CALL_LEFT` says both. The investigator's loop says it the same way,
    for the same reason. `news` - what people wrote in the thread since the last turn -
    rides the same way, for the reason it arrives at all: between two turns, never
    inside one.

    A turn that asked for nothing has no result to ride on, so it is answered
    in words of its own and both ride on those instead (`told_next`) - the
    question again while one is open, since what is wanted then is the answer,
    not another read or patch. Dropped there, the news would be counted as
    shown and never sent, and the thread would not be asked about it again.
    """
    return news + (_ONE_CALL_LEFT if one_call_left else "")


def _the_argument_of(call: ToolCall) -> str:
    """What a read was asked for - the path, the query or the description -
    as the judge's record heads its answer; nothing for a read that takes
    none."""
    for argument in (PATH_ARGUMENT, QUERY_ARGUMENT, DESCRIPTION_ARGUMENT):
        if argument in call.arguments:
            return str(call.arguments[argument])

    return ""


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

    Believed as it arrives, where an empty patch never is. Only this tool means
    this, so there is no other reading to rule out.
    """
    reporting = the_call(turn, REPORT_TOOL_NAME)

    if reporting is None:
        return None

    return SubmittedFix(explanation=reporting.arguments[EXPLANATION_FIELD])


def _the_answer_in(turn: Turn) -> AnswerToTheQuestion | None:
    """The answer to the question a submission is asked, if this turn gave one -
    and none where it gave both, a yes and a no: which came first says nothing of
    which was meant, and one opens a pull request that the other holds back."""
    given = [AnswerToTheQuestion.model_validate(call.arguments)
             for call in the_calls(turn, ANSWER_TOOL_NAME)]

    return given[0] if len({answer.answer for answer in given}) == 1 else None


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
    """An answer with no question open, or one of two that disagree.

    With no patch asked about, it is told so. With one, the turn answered both
    ways, so the question is put again.
    """
    if asked is None:
        return ToolResult(call_id=call.id, content=NOT_AN_ANSWER, failed=True)

    return ToolResult(
        call_id=call.id, content=THE_QUESTION_A_SUBMISSION_IS_ASKED, failed=True
    )


def _the_submission_in(turn: Turn) -> SubmittedFix | None:
    """The fix, if this turn carried one."""
    submitting = the_call(turn, SUBMIT_TOOL_NAME)

    return SubmittedFix.model_validate(submitting.arguments) if submitting is not None else None

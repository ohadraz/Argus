"""The one exchange with the model, and how much of it is worth keeping.

The model is asked for prose and answers with a tool call. Everything here is
about that call arriving in the shape the document needs - asked once, refused
once where it did not, and read for an answer either way.

Nothing here computes a figure, and the prose writes none: it names the figures
the incident gave, and the answer kept has each written in as this run
measured it (`figures_written`).
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Sequence
from datetime import date
from enum import StrEnum
from typing import Final, NamedTuple, assert_never

from agent_runtime import (
    Ask,
    CountsRejections,
    FlaggedClaim,
    LLMClient,
    ModelDidNotAnswer,
    ModelUnavailable,
    RequestRejected,
    ToolDefinition,
    Transcript,
    Turn,
    count_rejections,
    the_call,
)
from conversation_contract import ThreadMessage
from evidence_contract import ChangeKind
from fix_contract import OpenedPullRequest
from grounded_writing import Figure, Flagging, Grounding, GroundingFor, faults_of, names_in
from narration import the_short_forms
from postmortem_contract import CitedChange, TimelineEntry
from wording import A_REVISION

from postmortem_writing.answer import (
    CAUSAL_CHAIN_FIELD,
    CAUSE_IN_PLAIN_WORDS_FIELD,
    ROOT_CAUSE_FIELD,
    RULED_OUT_FIELD,
    STILL_AT_RISK_FIELD,
    SUBMIT_TOOL_NAME,
    WENT_WELL_FIELD,
    WENT_WRONG_FIELD,
    SubmittedPostmortem,
    SubmittedRuledOut,
    the_place_of,
)
from postmortem_writing.checking import (
    Given,
    faults_by_check,
    faults_in_the_turn,
    names_the_flag,
    rates_named_in,
    the_checks_of,
)
from postmortem_writing.citations import (
    the_candidates_labelled,
    the_changes_labelled,
    the_evidence_labelled,
    the_files_as_they_ran_labelled,
    the_uses_outside_labelled,
)
from postmortem_writing.evidence import IncidentEvidence
from postmortem_writing.evidence_told import the_headings_of
from postmortem_writing.figures import the_day_said_off_the_page
from postmortem_writing.figures_written import (
    a_sentence_written_in,
    with_figures_written,
    with_figures_written_with_every_day,
    written_in_with_every_day,
)
from postmortem_writing.labels import (
    ACTION_PREFIX,
    AS_IT_RAN_PREFIX,
    CODE_READING_PREFIX,
    DEPLOYMENT_CHANGES_PREFIX,
    PRODUCTION_CHANGE_PREFIX,
    USES_OUTSIDE_PREFIX,
)
from postmortem_writing.log_groups import LOG_GROUP_PREFIX
from postmortem_writing.measuring import Measurements
from postmortem_writing.ordering import ORDER_TOOL_NAME, put_in_order
from postmortem_writing.prompting import figures_shown, opening_ask, opening_ask_again, rejecting
from postmortem_writing.pull_requests import with_the_pull_request_named
from postmortem_writing.record_told import the_change_that_set_it_off
from postmortem_writing.revisions import revisions_of, with_revisions_corrected
from postmortem_writing.ruling import is_said_by_code, with_what_the_record_rules_out
from postmortem_writing.sections import (
    a_put_back_left_the_harm,
    as_the_timeline_shows_it,
    labels_of_the_narration,
    logs_in_the_gap_of,
    record_action_items_of,
)
from postmortem_writing.submission import submit_postmortem_for
from postmortem_writing.timing import is_said_as_its_row, with_each_moment_timed
from postmortem_writing.undetermined import NOT_DETERMINED, NOT_KNOWN, named_no_cause

logger = logging.getLogger(__name__)

# Every tool the write-up's calls answer with: the answer itself, and the
# order of its chain asked after it. Declared here, where both calls are made,
# so whatever reads a recorded write-up knows all of it by one name - and a
# call the write-up gains is not taken for the walk going on.
WRITE_UP_TOOLS: Final = frozenset({SUBMIT_TOOL_NAME, ORDER_TOOL_NAME})

# The checks that are not one of the code's: the grounding judge's flags are filed
# under the first, a turn that submitted more than one answer under the second, and
# one that submitted none under the third.
_GROUNDING: Final = "grounding"
_GIVEN_MORE_THAN_ONCE: Final = "given_more_than_once"
_NO_CALL: Final = "no_call"

# Which answer a refusal here is counted as one of.
_THE_ANSWER: Final = "postmortem"

# How many answers the model is asked for: one, one that puts right what it was told is
# wrong with that, and one for what the second got wrong that the first had right.
_ANSWERS: Final = 3

# What the grounding judge is told not to judge in a write-up: what code fills
# in, and what is a proposal or a verdict rather than a claim. What supports a
# claim is the judge's own brief, said once there for every answer.
WRITE_UP_SCOPE: Final = (
    "Names in braces, such as {T5.1} or {duration}, are figures code writes in from the "
    "row they name. They are not judged.",
    "Action items propose what to do; they make no claim about the record.",
    "Whether something went well, went wrong or was lucky is a judgement. Only a fact it "
    f"states is judged, and whether a {WENT_WRONG_FIELD} item is one its field excludes."
)

# The prefixes of evidence outside the timeline a rule-out can be of.
_OUTSIDE_THE_TIMELINE: Final = frozenset({
    PRODUCTION_CHANGE_PREFIX, DEPLOYMENT_CHANGES_PREFIX, LOG_GROUP_PREFIX, AS_IT_RAN_PREFIX,
    USES_OUTSIDE_PREFIX, CODE_READING_PREFIX, ACTION_PREFIX})


class AskingStopped(StrEnum):
    """Why the asking ended where it stood rather than on an answer read
    through: none of them a fault the checks found, and the first of them
    before any answer came back at all."""

    DID_NOT_ANSWER = "did_not_answer"
    OUT_OF_REACH = "out_of_reach"
    REJECTED = "rejected"


class NotJudged(StrEnum):
    """Why the grounding judge read nothing of the answer kept: it was asked and did
    not answer, or was not asked, the checks having found faults in the answer already.
    Neither is an answer read with nothing to doubt."""

    DID_NOT_ANSWER = "did_not_answer"
    NOT_ASKED = "not_asked"


class Answered(NamedTuple):
    """The answer kept, what the checks still found wrong with it, why the
    asking stopped where it stopped short, and what the grounding judge still
    doubts in it - each apart from the faults, since the review says each in
    words of its own, and a doubt is for a person to settle, never a fault the
    checks found. `doubts` is a `NotJudged` where no judge read this answer,
    which is not nothing to doubt.
    Where the asking stopped before a claim it flagged could be corrected, the
    claim is a doubt too: it is in the answer kept."""

    answer: SubmittedPostmortem
    faults: list[str]
    stopped: AskingStopped | None
    doubts: Sequence[FlaggedClaim] | NotJudged


def answer_worth_writing(llm: LLMClient,
                         evidence: IncidentEvidence,
                         measured: Measurements,
                         judge: LLMClient,
                         *,
                         grounding_for: GroundingFor = Grounding,
                         rejected: CountsRejections = count_rejections,
                         outage_ends_it: bool) -> Answered:
    """The model's answer, whatever is still wrong with it, and why the asking
    stopped where it did not end on an answer read through.

    Two attempts, and a third only for what the second got wrong that the
    first was never told of (spec §7.6). The second is worth making because the
    faults are nameable - a lead left unanswered, a figure Argus never computed - and
    a model told which is a model that can fix it. A rewrite told to fix one
    thing got another wrong that its first answer had right, and was kept with
    it: it was never told. Each fault is sent back once, so a third answer is
    kept whatever it holds - an answer wrong twice in ways it was told about is
    not one attempt away from right, and the incident is over either way.

    Returns the faults rather than acting on them, because the caller is the
    one writing the document that has to admit to them.

    An answer the checks pass is read by `judge` against the brief it was
    written from (`Grounding`): a claim the record does not support is sent
    back as a fault like any other, once. On the answer kept
    a flag withholds nothing: it is a doubt, said in the log with the judge's
    reason and returned apart from the faults, for the review to leave to a
    person - nothing has measured how often the judge is right. A judge that
    did not answer sends nothing back, and the answer is kept with that said to
    the review (`Answered.doubts`). So is an answer kept with faults, which the judge
    was never asked to read.

    `grounding_for` is how the judge is called on: a seam, so this module's suite
    holds what the judge is handed and when, and leaves the grounding to its own.

    `rejected` is told of each answer sent back, by the checks that found
    something in it. What is still wrong with the answer kept is no part of
    that: its review says it.

    A model that does not answer - it refused, ran out of room, or paused - or
    an API that rejects the request ends the asking rather than the walk: the
    incident is over and its record is worth more than the run it would cost.
    The answer read last is kept, with its faults - or none, where no turn came
    back - with every claim the judge flagged in it as a doubt, since none was
    corrected, and with why the asking stopped, and is not asked again, since
    what was refused or rejected once would be again. A rejection is logged as an
    error all the same: it is a request built wrong, or in a replay a
    recording that no longer matches. A model that cannot be reached for now
    is not caught: the run is tried again from the write-up, which an outage
    can outlast - unless `outage_ends_it`, on the run's last try, where there
    is no later one, and it ends the asking as a refusal does. A run whose tries
    ran out before its write-up has none: that is the walk's to say, not this.
    """
    asked = opening_ask(evidence, measured)
    # The tool for this incident, which asks what each lead changed only where
    # people wrote any, how the logs show the service only where a line reaches
    # into a stretch the metrics did not watch, what the cause was only where
    # the investigation named one, and what stops the harm and why the change
    # did not help only where a change put back left the harm standing.
    cause_asked = not named_no_cause(evidence)
    submit = submit_postmortem_for(
        evidence.leads, logs_in_the_gap_of(evidence, measured),
        cause_asked=cause_asked,
        harm_left_standing=a_put_back_left_the_harm(evidence, measured.back_to_normal_at))
    # Every figure the answer may name, each written in as this run measured it.
    figures = figures_shown(evidence, measured)
    # And as the summary's paragraph says them, which the two sentences it
    # carries are written with.
    off_the_page = the_day_said_off_the_page(evidence, measured)
    given = _what_was_given(evidence, measured, figures, shown=_what_was_shown(asked))
    grounding = _the_grounding(grounding_for, judge, given)
    # The answer read last, its faults and what the judge flagged in it, kept if
    # the asking stops: none before the first turn comes back, which claims nothing and
    # so leaves nothing to doubt.
    nothing_yet = Answered(SubmittedPostmortem(), [], stopped=None, doubts=())
    so_far = nothing_yet
    # Every fault the model was sent back with, by the check that found it.
    told: dict[str, list[str]] = {}
    asking = asked

    try:
        for attempt in range(1, _ANSWERS + 1):
            submitted = llm.converse(asking, [submit])
            read = _reading_of(submitted, submit, evidence.leads, given, figures, off_the_page,
                               evidence.pull_request)
            flags, found = _judged(
                read, grounding,
                may_be_sent_back=attempt < _ANSWERS and _GROUNDING not in told
            )
            # A turn that called nothing is no answer, and takes no earlier one's place.
            if so_far is nothing_yet or _NO_CALL not in read.faults:
                so_far = Answered(read.answer, _every_one_of(read.faults), stopped=None,
                                  doubts=_as_the_page_says(flags, figures, off_the_page))
            # Each kind of fault is sent back once. By the check that found it, since a
            # fault quotes the answer: one the model was told of in other words is new
            # text and the same fault.
            untold = {check: said for check, said in found.items() if check not in told}

            if not untold or attempt == _ANSWERS:
                break

            faults = _every_one_of(untold)
            logger.warning("postmortem answer rejected",
                           extra={"checks": the_checks_of(untold), "faults": faults})
            rejected(_THE_ANSWER, the_checks_of(untold))
            told |= untold
            asking = _asking_again(asked, asking, submitted,
                                   untold=faults, told=_every_one_of(told))
    except (ModelDidNotAnswer, RequestRejected) as stopped:
        return _stopped(so_far, stopped, cause_asked=cause_asked)
    except ModelUnavailable as unreachable:
        if not outage_ends_it:
            raise

        return _stopped(so_far, unreachable, cause_asked=cause_asked)

    return _finished(llm, so_far, cause_asked=cause_asked)


def _judged(read: _Reading,
            grounding: Flagging,
            *,
            may_be_sent_back: bool) -> tuple[list[FlaggedClaim] | NotJudged, dict[str, list[str]]]:
    """What the grounding judge flags in an answer, and every fault the answer is
    found with, by the check that found it.

    Asked only of an answer the checks pass. What it flags is a fault while it may
    still be sent back, and after that a doubt, for the review. Where it read nothing,
    why stands in place of its flags, which is for the review to say."""
    if read.faults:
        return NotJudged.NOT_ASKED, read.faults

    flags = (grounding.flags_on(read.shown) if may_be_sent_back
             else grounding.doubts_on(read.shown, logger=logger,
                                      logged_as="postmortem claim not grounded"))
    if flags is None:
        return NotJudged.DID_NOT_ANSWER, {}

    return flags, _as_faults(flags) if may_be_sent_back else {}


def _as_the_page_says(doubts: list[FlaggedClaim] | NotJudged,
                      figures: dict[str, Figure],
                      off_the_page: date | None) -> list[FlaggedClaim] | NotJudged:
    """Each doubt's quote with the figures it names written in, as the page
    says its sentence: the judge quotes the answer as it reads it, placeholders
    kept, and a reader of the review shown `{Gbac1.7}` cannot find the sentence
    on the page. A quote from the two sentences the summary carries is written
    as the summary says them, each instant dated against `off_the_page`, where
    it needs one. An answer no judge read has none to say, and stays as it is."""
    if isinstance(doubts, NotJudged):
        return doubts

    in_the_summary = {CAUSE_IN_PLAIN_WORDS_FIELD, STILL_AT_RISK_FIELD}

    return [doubt.model_copy(update={"quote": (
                written_in_with_every_day(doubt.quote, figures, off_the_page)
                if off_the_page is not None and in_the_summary.intersection(doubt.fields)
                else a_sentence_written_in(doubt.quote, figures))})
            for doubt in doubts]


def _stopped(so_far: Answered,
             stopped: ModelDidNotAnswer | RequestRejected | ModelUnavailable,
             *,
             cause_asked: bool) -> Answered:
    """The answer read last, with its faults, what the judge flagged in it, and
    why the asking stopped - in the log in the failure's own words, and to the
    review as which of the three it was. What was flagged was sent back and never
    corrected, so the review names it as it does any doubt on an answer kept.

    Its chain is not put in order: that is one more request to a model that
    has just not answered or could not be reached, or to an API that has just
    rejected one, and a chain left as written is what an order not given
    leaves anyway."""
    match stopped:
        case RequestRejected():
            level, why = logging.ERROR, AskingStopped.REJECTED
        case ModelUnavailable():
            level, why = logging.WARNING, AskingStopped.OUT_OF_REACH
        case ModelDidNotAnswer():
            level, why = logging.WARNING, AskingStopped.DID_NOT_ANSWER
        case _:
            assert_never(stopped)

    logger.log(level, "postmortem asking stopped", extra={"failure": str(stopped)})

    return so_far._replace(
        answer=so_far.answer if cause_asked else _with_no_cause_named(so_far.answer),
        stopped=why
    )


class _Reading(NamedTuple):
    """One turn read: the answer as kept, its faults by check, and its
    sentences as the grounding judge reads them."""

    answer: SubmittedPostmortem
    faults: dict[str, list[str]]
    shown: dict[str, str]


def _what_was_shown(asked: Transcript) -> str:
    """The brief as the model reads it, whole: what its answer is judged against,
    and what it may quote."""
    return "\n".join(exchange.text for exchange in asked if isinstance(exchange, Ask))


def _the_grounding(grounding_for: GroundingFor, judge: LLMClient, given: Given) -> Flagging:
    """The grounding judge as the write-up's attempts call on it: once an
    answer the checks passed, with its flags as faults - or, on the answer
    kept, its doubts, for the review."""
    return grounding_for(judge, given.shown, given.labels | given.timeline_rows, WRITE_UP_SCOPE)


def _as_faults(flags: list[FlaggedClaim]) -> dict[str, list[str]]:
    """The judge's flags on an answer, as faults filed under the grounding
    check - or none, where it raised none."""
    return {_GROUNDING: faults_of(flags)} if flags else {}


def _finished(llm: LLMClient, kept: Answered, *, cause_asked: bool) -> Answered:
    """The answer kept: its chain in order, and - where the model was not asked
    what the cause was - the cause fields as the document writes them, with
    what the judge said of it."""
    answer, faults = _with_its_chain_in_order(llm, (kept.answer, kept.faults))

    return kept._replace(answer=answer if cause_asked else _with_no_cause_named(answer),
                         faults=faults)


def _with_no_cause_named(answer: SubmittedPostmortem) -> SubmittedPostmortem:
    """The answer with the cause fields the document writes itself where the
    investigation named no cause (`undetermined`) - the model was not asked for
    them. No chain that reaches a cause and none resting on a reading nothing
    ran, so neither the chain nor the review's box claims a cause the root
    cause denies."""
    return answer.model_copy(update={
        "root_cause": NOT_DETERMINED,
        "cause_in_plain_words": NOT_KNOWN,
        "reaches_a_cause": False,
        "cause_rests_on_an_unrun_reading": False})


def _with_its_chain_in_order(llm: LLMClient,
                             reading: tuple[SubmittedPostmortem, list[str]]
                             ) -> tuple[SubmittedPostmortem, list[str]]:
    """The answer kept, with its causal chain in the order its whys answer each
    other (`ordering`) - after it is read, so the order is asked of the chain
    the document will carry."""
    answer, faults = reading
    if answer.causal_chain is None:
        return reading

    return (answer.model_copy(update={"causal_chain": put_in_order(llm, answer.causal_chain)}),
            faults)


def _what_was_given(evidence: IncidentEvidence,
                    measured: Measurements,
                    figures: dict[str, Figure],
                    *,
                    shown: str) -> Given:
    """What the answer is held to: the labels it could cite and which of them
    are hypotheses, the items already on the record, the revisions the incident
    read and the one the deploy that set it off went to, the figures it may
    name, each file shown as it ran - named by its first line, its path at
    its revision - each line outside Code-Fix's patch, under its label, each
    change only the walk read, under its label with the flag it switched,
    everything it was `shown`, and each word the incident's own text has there in
    braces that names no figure.

    Not a walk-alone change whose flag a candidate blamed - its subject, or a
    flag its words name: the walk turns back only a flag a candidate named, so a
    causing flag switched just past the Investigator's own window is one the
    Investigator did name, and a sentence crediting it with that flag is true."""
    the_evidence = the_evidence_labelled(evidence, measured)
    changes = the_changes_labelled(evidence)
    short_forms = the_short_forms(changes)
    reading = evidence.code_reading
    rows = dict(zip(labels_of_the_narration(evidence.timeline), evidence.timeline, strict=True))

    return Given(
        labels=frozenset(label for cited in the_evidence
                         for label in (cited.label, *cited.also)),
        hypotheses=frozenset(label for cited in the_candidates_labelled(evidence)
                             for label in (cited.label, *cited.also)),
        items_on_record=len(record_action_items_of(evidence, measured.back_to_normal_at)),
        revisions=revisions_of(evidence),
        trigger_revision=_the_deploy_s_revision(the_change_that_set_it_off(evidence, measured)),
        figures=figures,
        as_it_ran={cited.label: cited.text.split("\n", 1)[0]
                   for cited in the_files_as_they_ran_labelled(evidence)},
        uses={cited.label: use
              for cited, use in zip(the_uses_outside_labelled(evidence),
                                    reading.uses_outside if reading is not None else [],
                                    strict=True)},
        read_by_the_walk_alone={
            cited.label: cited.change.reference
            for cited in changes
            if cited.change in evidence.changes_the_walk_alone_read
            and not any(candidate.subject == cited.change.reference
                        or names_the_flag(candidate.summary, cited.change.reference)
                        for candidate in evidence.candidates)},
        rates_the_logs_name=rates_named_in([cited.text for cited in the_evidence
                                            if cited.label.startswith(LOG_GROUP_PREFIX)]),
        speakers=frozenset(entry.who.split(" ", 1)[0] for entry in evidence.timeline
                           if entry.who),
        timeline_rows=frozenset(rows),
        rows=rows,
        rows_as_shown={label: as_the_timeline_shows_it(entry, short_forms, evidence.pull_request)
                       for label, entry in rows.items()},
        headings=the_headings_of(evidence, measured),
        # What the brief names as a figure is one of `figures`: any other name it has
        # in braces is the incident's own text.
        quoted=frozenset(names_in(shown)) - figures.keys(),
        shown=shown
    )


def _the_deploy_s_revision(change: CitedChange | None) -> str | None:
    """The revision a change went to, where it is a deploy - and nothing for a
    flag, whose name is no revision."""
    if change is None or change.change.kind is not ChangeKind.DEPLOY:
        return None

    return change.change.reference if A_REVISION.fullmatch(change.change.reference) else None


def _asking_again(asked: Transcript,
                  asking: Transcript,
                  submitted: Turn,
                  *,
                  untold: list[str],
                  told: list[str]) -> Transcript:
    """How the model is asked again after `submitted`, its answer to `asking`, which
    depends on what that was.

    A submission is refused through the result of the call that made it, so
    the model sees its own answer and what was wrong with it: `untold`, since what it
    was told before is above it in what it is following. A model that
    made no call submitted nothing there is anything to refuse, and following an
    earlier refusal would ask about an answer it can no longer see - so it is
    asked again from the start (`asked`), and `told` everything it ever was, or it
    could write an old fault again and have it kept.
    """
    if not submitted.tool_calls:
        return opening_ask_again(asked, told)

    return rejecting(asking, submitted, untold)


def _reading_of(turn: Turn,
                submit: ToolDefinition,
                leads: Sequence[ThreadMessage],
                given: Given,
                figures: dict[str, Figure],
                off_the_page: date | None,
                pull_request: OpenedPullRequest | None
                ) -> _Reading:
    """What one turn amounts to: its answer and whatever is wrong with it, by
    the check that found it (`faults_by_check`) - and its sentences as the
    grounding judge reads them.

    The leads go with it, because whether every one was answered is a fault of
    the turn too, and what was given, because a citation is checked against it.
    A turn that submitted twice is a fault of its own (`faults_in_the_turn`), and
    one that never submitted has no other: no check reads the answer of nothing it
    stands for, or each would ask for a part of what was never given.
    A revision a few characters off is written as the real one first, since
    code knows which it was; only one starting like none is left to refuse.
    So is any pull request it names, as the one the record holds
    (`pull_request`): a replayed answer names its recording run's.

    The figures are written in last, after the check: it reads the names, and
    a figure written in before it would read as one the model wrote in digits.
    The two sentences the summary carries are written as it says its own
    (`off_the_page`, the day they are dated against where they need one):
    written in with the page's figures, a time in one was bare in a paragraph
    posted where no head dates the incident.
    """
    answer = with_the_pull_request_named(
        with_revisions_corrected(_answer_from(turn, submit), given.revisions), pull_request)
    # What the record rules out said as the record says it, and each moment
    # that went well timed by code off the row the model named and said as that
    # row - both before the figures are written in, since a rule-out names a
    # change by its figure and the time is one. Checked as the model sent it,
    # which is what the check speaks of - less what code says instead
    # (`_as_checked`), whose words no reader sees.
    # Both in the rows as the timeline shows them, which the document says
    # beside them.
    ruled = with_what_the_record_rules_out(answer, given.rows_as_shown,
                                           _named_outside(given.labels))
    written = with_figures_written(with_each_moment_timed(ruled, figures, given.rows_as_shown),
                                   figures)
    in_the_summary = (written if off_the_page is None
                      else with_figures_written_with_every_day(answer, figures, off_the_page))

    return _Reading(answer=written.model_copy(update={
                        "cause_in_plain_words": in_the_summary.cause_in_plain_words,
                        "still_at_risk": in_the_summary.still_at_risk}),
                    faults=_faults_of(turn, _as_checked(answer, figures, given), leads, given),
                    shown=_as_the_judge_reads_it(ruled, figures, given.rows, given.headings))


def _faults_of(turn: Turn, answer: SubmittedPostmortem, leads: Sequence[ThreadMessage],
               given: Given) -> dict[str, list[str]]:
    """What is wrong with the turn and with the answer read from it, by the check
    that found it - or, where the turn made no call, that alone."""
    if the_call(turn, SUBMIT_TOOL_NAME) is None:
        return {_NO_CALL: [f"you answered without calling {SUBMIT_TOOL_NAME}"]}

    of_the_turn = faults_in_the_turn(turn)

    return {**({_GIVEN_MORE_THAN_ONCE: of_the_turn} if of_the_turn else {}),
            **faults_by_check(answer, leads, given=given)}


def _as_checked(answer: SubmittedPostmortem,
                figures: dict[str, Figure],
                given: Given) -> SubmittedPostmortem:
    """The answer as the checks read it: as the model sent it, less each place
    code says in the record's words or drops - an item of what went well said
    as its row, a rule-out said by the record or resting on nothing.

    A rule the model's words there broke is one no reader would see broken:
    "draft pull request 541", in an item code said as its row, sent a write-up
    back for a figure in digits that the document never printed. Each place
    decided on the answer as sent, where the checks count places."""
    named_outside = _named_outside(given.labels)

    return answer.model_copy(update={"said_by_code": _places_said_by_code(
        answer,
        ruled_out=lambda entry: is_said_by_code(entry, given.rows_as_shown, named_outside),
        as_its_row=lambda row: is_said_as_its_row(row, figures, given.rows_as_shown)
    )})


def _as_the_judge_reads_it(ruled: SubmittedPostmortem,
                           figures: dict[str, Figure],
                           rows: dict[str, TimelineEntry],
                           headings: dict[str, str]) -> dict[str, str]:
    """Each sentence of the answer by its place, as the grounding judge reads
    it: ruled, its placeholders kept - code fills those from their rows - and
    less the sentences code says in the record's words, which the model no
    longer says: a rule-out said by the record, and an item said as its row.

    The root cause, each step and each rule-out the model says as the page
    shows them: the root cause with the document's sentence saying it is
    unverified, where it rests on a reading nothing ran, and each step and
    rule-out beside what it cites, each citation under the heading its row is
    listed beneath (`headings`). Shown the model's words alone, the judge
    flagged as said flat a cause the page calls unverified, and a step the
    page shows as Code-Fix's reading - and shown bare labels, the step still."""
    said_by_code = _places_said_by_code(
        ruled,
        ruled_out=lambda entry: entry.by_the_record,
        as_its_row=lambda row: is_said_as_its_row(row, figures, rows)
    )
    as_the_page_shows_it = {
        **({ROOT_CAUSE_FIELD: as_written}
           if (as_written := ruled.root_cause_as_written()) is not None else {}),
        **{the_place_of(CAUSAL_CHAIN_FIELD, position):
           _beside_its_cites(step.step, step.cites, headings)
           for position, step in enumerate(ruled.causal_chain or [], start=1) if step.cites},
        **{the_place_of(CAUSAL_CHAIN_FIELD, position, RULED_OUT_FIELD, ruled_at):
           _beside_its_cites(entry.what, entry.cites, headings)
           for position, step in enumerate(ruled.causal_chain or [], start=1)
           for ruled_at, entry in enumerate(step.ruled_out, start=1) if entry.cites}}

    return {place: as_the_page_shows_it.get(place, prose)
            for place, prose in ruled.placed_sentences() if place not in said_by_code}


def _places_said_by_code(answer: SubmittedPostmortem,
                         *,
                         ruled_out: Callable[[SubmittedRuledOut], bool],
                         as_its_row: Callable[[str | None], bool]) -> frozenset[str]:
    """The places in `answer` whose words are code's rather than the model's:
    each rule-out `ruled_out` holds of, and each item of what went well whose
    row `as_its_row` holds of."""
    return frozenset({
        *(the_place_of(CAUSAL_CHAIN_FIELD, position, RULED_OUT_FIELD, ruled_at)
          for position, step in enumerate(answer.causal_chain or [], start=1)
          for ruled_at, entry in enumerate(step.ruled_out, start=1) if ruled_out(entry)),
        *(the_place_of(WENT_WELL_FIELD, position)
          for position, row in enumerate(answer.went_well_timed_by or [], start=1)
          if as_its_row(row))
    })


def _beside_its_cites(said: str, cites: list[str], headings: dict[str, str]) -> str:
    """A sentence with what it cites after it, as the judge reads it: each
    label under the heading its row is listed beneath, and bare where it has
    none."""
    cited = [f'{label}, under "{headings[label]}"' if label in headings else label
             for label in cites]
    return f"{said} (cites {'; '.join(cited)})"


def _named_outside(labels: frozenset[str]) -> frozenset[str]:
    """The labels of evidence outside the timeline a rule-out may rule out by
    naming it: a change, what a deployment changed, a log group, a file as it
    ran, a use outside the patch, Code-Fix's reading, an action. Not the
    alert, which every rule-out is weighed against, nor a candidate."""
    return frozenset(label for label in labels
                     if label[:1] in _OUTSIDE_THE_TIMELINE and not label[1:2].isupper())


def _every_one_of(faults: dict[str, list[str]]) -> list[str]:
    """Every fault, whichever check found it, in the order they were found."""
    return [fault for found in faults.values() for fault in found]


def _answer_from(turn: Turn, submit: ToolDefinition) -> SubmittedPostmortem:
    """What the model submitted under the keys `submit` declares, or nothing at
    all.

    A turn carrying no call to the tool it was offered is an answer in the
    wrong shape rather than a failure to answer, and it is read as an empty
    one: the document is then written incomplete, which is what its review
    exists to say. A key the tool does not declare is held to nothing, and some
    are code's own to set, so none is read.
    """
    submitting = the_call(turn, SUBMIT_TOOL_NAME)
    if submitting is None:
        return SubmittedPostmortem()

    return SubmittedPostmortem.model_validate(
        {field: given for field, given in submitting.arguments.items()
         if field in submit.properties})

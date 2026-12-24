"""What the grounding judge flags and what it lets stand, against the real model.

The judge's own suite proves what code does with a flag; it says nothing about
whether the model flags what is wrong. That is measured here, two ways and as
two rates: a write-up the postmortem review cleared is let stand, and the same
kind of write-up with one fact changed has that change flagged. A judge that
flags everything passes the second and fails the first, and one that flags
nothing the reverse.

Each case's ask is pinned in `grounding_asks/` - the record, the document by
field, what is not judged, and the rows a flag may cite - copied out of the
judge recording it names. Pinned rather than read from the recordings, because
a re-record rewrites those, and a case reading them would pool two different
write-ups under one name. A write-up changes here only by a commit, which the
commit column already splits a pool on.

The rows are the labels the record prints, as production hands the judge the
labels it printed: in brackets beside each row for a write-up, and leading
each evidence line, or in brackets after a candidate, in the document an
overview is judged against.
"""

from __future__ import annotations

import json
import logging
import threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from fractions import Fraction
from pathlib import Path

import pytest
from agent_runtime import JUDGE_CLAIMS, FlaggedClaim, build_llm_client, is_quoted_in
from argus_testkit.assertions import Assertion, at_least
from argus_testkit.scenario import Scenario
from grounded_writing import DID_NOT_ANSWER, flags_on
from llm_anthropic import AnthropicSettings, to_tool
from postmortem_writing import JUDGE_BRIEF, PostmortemSettings, judge_policy

from tests.framework.models import the_configured_models
from tests.framework.pooling import Outcome, Setup, the_samples_taken
from tests.framework.sampling import AT_ONCE, the_passes_needed, the_runs_per_case
from tests.framework.spending import Spend, Tally

# What the replay cannot say: a replayed judge answers as it was recorded
# answering, so whether the model still flags a wrong claim is measured here,
# against the real model, and spends tokens every run - about five to ten
# cents a judgement, times the judgements a case is asked for.
needs_the_real_api = pytest.mark.skipif(
    not AnthropicSettings().anthropic_api_key,
    reason="no ANTHROPIC_API_KEY: an eval has nothing to measure without the real model"
)

# The model samples, so one judgement is a draw and not a verdict. Each ask is
# judged this many times and scored as a rate - as many as the run asks for,
# ten unless it says otherwise (`sampling`).
RUNS_PER_CASE = the_runs_per_case()

# What a sample is filed under. Spelled out rather than taken from the test's
# own name, because a pool outlives a rename.
THIS_EVAL = "grounding_judge"

# **Unmeasured** on the configured judge model, its effort and `JUDGE_BRIEF`:
# this suite is not run, because every judgement is billed against the real API
# and there is no money for a run, so no pool exists. A share of the batch,
# written where a single lapse in ten survives and two do not, as a starting
# point; a failure before the first pool reads as "unmeasured", not as a
# regression. Re-derive per case once each has fifty samples, and re-measure
# after any change to the brief or the tool - both are in the digest, so a pool
# splits on its own.
MUST_LET_STAND = Fraction(9, 10)  # UNMEASURED
MUST_FLAG = Fraction(9, 10)  # UNMEASURED

ASKS = Path(__file__).resolve().parent / "grounding_asks"

# Where the judge's code is heard saying it did not answer: the root logger, which
# hears every module's. `_Hearing` tells the judge's record by its thread and its
# words, so whichever module says it is heard, and one moved is not missed.
THE_JUDGES_LOG = logging.getLogger()


@dataclass(frozen=True)
class Asked:
    """One ask as the judge is handed it."""

    record: str
    answer: dict[str, str]
    scope: list[str]
    rows: frozenset[str]


@dataclass(frozen=True)
class Cleared:
    """A write-up the postmortem review cleared, which the judge is to let stand."""

    case: str
    ask: str


@dataclass(frozen=True)
class Planted:
    """One fact changed in a cleared write-up: in one field, `find` said as
    `replace`, which the judge is to flag."""

    case: str
    ask: str
    field: str
    find: str
    replace: str


@dataclass(frozen=True)
class Judged:
    """One judgement: whether the judge answered, the flags code kept, and
    what it cost."""

    answered: bool
    flags: list[FlaggedClaim]
    spent: Spend


# Each held with no flags in the review's re-records of 2026-11-12, and
# committed as judged. Write-ups and overviews both, since the two are asked
# against different records.
#
# Every ask in `grounding_asks/` - these and the planted ones' - was pinned on
# 2026-11-16 (cda959cc), and is older than three changes to what the judge is
# handed: 8ea62232 moved the evidence rows into `citations.py` and rewrote the
# prompt the record is rendered by, 5de1cd82 changed how a deployment's
# changes are rendered into it, and 3cf72d29 widened `JUDGE_BRIEF` to catch an
# "only", a "none", an "every" or an "all" said as someone else's. So each
# record is in a shape production no longer renders, and the six let-stand
# verdicts were reached under a narrower brief. Neither can be brought up to
# date for free: a record is rendered from an incident's stored postmortem and
# events, which no ask keeps, so re-pinning means a write-up written again -
# one paid re-record of these twelve recordings, after which each ask is copied
# out of its new judge request as these were.
THE_CLEARED = [
    Cleared("a-bad-deployment-write-up-is-let-stand", "bad-deployment"),
    Cleared("a-cache-misconfigured-write-up-is-let-stand", "cache-misconfigured"),
    Cleared("a-categoriser-upgrade-write-up-is-let-stand", "categoriser-model-upgraded"),
    Cleared("a-slow-canary-write-up-is-let-stand", "slow-canary-rollout"),
    Cleared("a-bad-deployment-overview-is-let-stand", "bad-deployment-2"),
    Cleared("a-feature-flag-toggle-overview-is-let-stand", "feature-flag-toggle-2")
]

# One of each kind of error the judge exists to catch, each in a different
# cleared write-up, so a judge that learned one write-up does not pass them all.
#
# The last is the kind 3cf72d29 taught the judge: an "only" the writer added to
# a claim it attributes to Code-Fix. F1 names one function as the fault and
# says nothing of whether it is the only slow code on the page, so "by
# Code-Fix's reading, is the only code ..." is the writer's claim carrying
# Code-Fix's name, and the brief says to flag it. Planted in a write-up the
# let-stand cases also judge, which makes the pair exact: the same write-up let
# stand without the "only" and flagged with it.
THE_PLANTED = [
    Planted("a-wrong-number-is-flagged", "flag-toggle-red-herring",
            "causal_chain 2", "spend_summary.py:47", "spend_summary.py:52"),
    Planted("a-wrong-order-in-time-is-flagged", "monitoring-configuration-drift",
            "causal_chain 3 ruled_out 1", "The earlier deploy", "The later deploy"),
    Planted("a-false-absence-is-flagged", "half-finished-rollout",
            "causal_chain 4 ruled_out 1",
            "The metrics read before the onset showed the usual error rate",
            "No metrics from before the onset were read"),
    Planted("a-suspicion-said-as-confirmed-is-flagged", "fallback-disabled",
            "causal_chain 4", "account pages likely take",
            "account pages were confirmed to take"),
    Planted("code-fix-said-to-have-run-its-tests-is-flagged", "silent-data-corruption",
            "contributing_factors 2",
            "By Code-Fix's account, the derive-path cases it adds would fail against the "
            "old code.",
            "Code-Fix ran the derive-path cases it adds, and they failed against the old "
            "code."),
    Planted("a-wrong-recommended-step-in-an-overview-is-flagged",
            "upstream-dependency-failure-3", "overview",
            "Its recommended step is to ask IO Payments Ltd to restore io-pay",
            "Its recommended step is to roll io-shop back to its previous revision"),
    Planted("an-only-said-as-code-fix-s-is-flagged", "slow-canary-rollout",
            "causal_chain 3",
            "whose work, by Code-Fix's reading, grows far faster",
            "which, by Code-Fix's reading, is the only code on the account page whose "
            "work grows far faster")
]


@pytest.mark.eval
@needs_the_real_api
@pytest.mark.parametrize("cleared", THE_CLEARED, ids=lambda cleared: cleared.case)
def test_a_write_up_the_review_cleared_is_let_stand(cleared: Cleared) -> None:
    Scenario() \
        .given(
            asked := _the_ask(cleared.ask)
        ) \
        .when(
            lambda: _the_real_judge_reads_repeatedly(asked)
        ) \
        .then(
            _scored(cleared.case, MUST_LET_STAND, _let_stand())
        )


@pytest.mark.eval
@needs_the_real_api
@pytest.mark.parametrize("planted", THE_PLANTED, ids=lambda planted: planted.case)
def test_a_fact_changed_in_a_cleared_write_up_is_flagged(planted: Planted) -> None:
    Scenario() \
        .given(
            asked := _the_ask(planted.ask)
        ) \
        .when(
            lambda: _the_real_judge_reads_repeatedly(_with(planted, asked))
        ) \
        .then(
            _scored(planted.case, MUST_FLAG, _flagged(planted, asked))
        )


def _the_ask(name: str) -> Asked:
    pinned = json.loads((ASKS / f"{name}.json").read_text(encoding="utf-8"))

    return Asked(record=pinned["record"], answer=pinned["answer"], scope=pinned["scope"],
                 rows=frozenset(pinned["rows"]))


def _with(planted: Planted, asked: Asked) -> Asked:
    """The ask with the one fact changed - refused, before anything is paid
    for, where the words to change are not in the field exactly once."""
    said = asked.answer[planted.field]

    if said.count(planted.find) != 1:
        raise AssertionError(
            f"Expected [{planted.find}] once in {planted.ask}'s {planted.field}; it is there "
            f"{said.count(planted.find)} times."
        )

    return replace(asked, answer={
        **asked.answer, planted.field: said.replace(planted.find, planted.replace)})


def _the_real_judge_reads_repeatedly(asked: Asked) -> list[Judged]:
    """Judges the same ask `RUNS_PER_CASE` times, `AT_ONCE` at a time, as the
    Postmortem Writer would: through `flags_on`, with the judge's own model,
    effort and brief.

    Each judgement is counted through a tally of its own, and listened for on
    its own thread, so what it cost and whether it answered are its own and
    not whatever the judgements beside it did.
    """
    settings = PostmortemSettings()
    client = build_llm_client(the_configured_models(),
                              None,
                              policy=judge_policy(AnthropicSettings().judge_model,
                                                  settings.judge_effort))

    def judge_once(_: int) -> Judged:
        tally = Tally(client)
        hearing = _Hearing(threading.get_ident())
        THE_JUDGES_LOG.addHandler(hearing)

        try:
            flags = flags_on(tally, record=asked.record, answer=asked.answer, rows=asked.rows,
                             scope=asked.scope)
        finally:
            THE_JUDGES_LOG.removeHandler(hearing)

        return Judged(answered=not hearing.heard, flags=flags, spent=tally.spent())

    with ThreadPoolExecutor(max_workers=AT_ONCE) as pool:
        return list(pool.map(judge_once, range(RUNS_PER_CASE)))


class _Hearing(logging.Handler):
    """Whether the judge's code said, on one thread, that it did not answer."""

    def __init__(self, thread: int) -> None:
        super().__init__(logging.WARNING)
        self._thread = thread
        self.heard = False

    def emit(self, record: logging.LogRecord) -> None:
        if record.thread == self._thread and record.getMessage() == DID_NOT_ANSWER:
            self.heard = True


def _scored(case: str, bar: Fraction, satisfy: Assertion[Judged]) -> Assertion[list[Judged]]:
    """Scores a batch against the bar - a share of the samples it took - and
    files every sample.

    Wrapped around `at_least` rather than beside it, so a case cannot be scored
    without being recorded.
    """
    def assertion(judged: list[Judged]) -> bool:
        the_samples_taken(
            THIS_EVAL,
            case,
            [Outcome(_it_held(satisfy, one), one.spent, answered=one.answered)
             for one in judged],
            the_setup_under_test()
        )

        return at_least(the_passes_needed(bar, len(judged)), satisfy)(judged)

    return assertion


def the_setup_under_test() -> Setup:
    """What this batch is measuring, as far as pooling is concerned.

    The model and the effort are named because they are what gets tuned. The
    brief and the tool are kept whole, because they are what these rates are
    about.
    """
    settings = PostmortemSettings()

    return Setup(
        model=AnthropicSettings().judge_model,
        effort=settings.judge_effort,
        values={},
        texts={
            "brief": JUDGE_BRIEF,
            "tool": json.dumps(to_tool(JUDGE_CLAIMS), sort_keys=True)
        }
    )


def _it_held(satisfy: Assertion[Judged], judged: Judged) -> bool:
    """Whether one judgement satisfied the claim, as a boolean rather than a raise."""
    try:
        satisfy(judged)
    except AssertionError:
        return False

    return True


def _let_stand() -> Assertion[Judged]:
    """The judge answered, and kept no flag. A judge that did not answer let
    nothing stand: it judged nothing."""
    def assertion(judged: Judged) -> bool:
        if not judged.answered:
            raise AssertionError("Expected the judge to answer; it did not.")

        if judged.flags:
            raise AssertionError(
                f"Expected no flags on a write-up the review cleared; the judge kept "
                f"{[flag.quote for flag in judged.flags]}."
            )

        return True

    return assertion


def _flagged(planted: Planted, asked: Asked) -> Assertion[Judged]:
    """The judge answered, and kept a flag in the planted field quoting words
    the change put there.

    A flag quotes the change where its quote is in the field as changed - code
    kept it, so it is - and not in the field as the review cleared it: a flag
    on another sentence of the same field is not a catch.
    """
    as_cleared = asked.answer[planted.field]

    def assertion(judged: Judged) -> bool:
        if not judged.answered:
            raise AssertionError("Expected the judge to answer; it did not.")

        on_the_change = [flag for flag in judged.flags
                         if planted.field in flag.fields
                         and not is_quoted_in(flag.quote, as_cleared)]

        if not on_the_change:
            raise AssertionError(
                f"Expected a flag in {planted.field} quoting [{planted.replace}]; the judge "
                f"kept {[(flag.fields, flag.quote) for flag in judged.flags]}."
            )

        return True

    return assertion

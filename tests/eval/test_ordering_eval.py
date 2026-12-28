"""Whether the model puts a causal chain in the order its whys answer each other.

The write-up's chain is asked for in order, and is asked once more for an order
and nothing else (`postmortem_writing.ordering`). Code takes an order only where
it is every step once with both ends in place - which a wrong order passes as
readily as a right one. So what code cannot check is measured here: handed a
chain, does the model leave it as it should be read?

Each chain is one a recorded write-up carried, handed two ways. In order, as
every recorded write-up handed it, where the right answer is to leave it. And
scrambled, both ends in place, where the right answer is to restore it - the
case the ordering exists for. Scored on the chain the document would carry, so
an order not given leaves an ordered chain right and a scrambled one wrong.

Asked as the write-up asks it: of the writer's own client, at the postmortem's
model and effort, under its brief. A quick model was measured in its place and
fell short: Haiku 5.5 missed the bar on 3 of 12 cases at `low` and 5 of 12 at
`medium`, leaving scrambled chains unrestored and moving chains that were
right - 7 of 60 times at `low`, 3 of 60 at `medium` (`results/ordering.tsv`).
So the ordering stays where it is.
"""

from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from fractions import Fraction

import pytest
from agent_runtime import build_llm_client
from argus_testkit.assertions import Assertion, at_least
from argus_testkit.scenario import Scenario
from llm_anthropic import AnthropicSettings, to_tool
from postmortem_writing import (
    ORDER_CHAIN,
    STANDING_BRIEF,
    PostmortemSettings,
    SubmittedStep,
    ordering_asked,
    postmortem_policy,
    put_in_order,
)

from tests.framework.models import the_configured_models
from tests.framework.pooling import Outcome, Setup, the_samples_taken
from tests.framework.sampling import AT_ONCE, the_passes_needed, the_runs_per_case
from tests.framework.spending import Spend, Tally

needs_the_real_api = pytest.mark.skipif(
    not AnthropicSettings().anthropic_api_key,
    reason="no ANTHROPIC_API_KEY: an eval has nothing to measure without the real model"
)

# The model samples, so one ordering is a draw and not a verdict. Each chain is
# ordered this many times and scored as a rate (`sampling`).
RUNS_PER_CASE = the_runs_per_case()

# What a sample is filed under. Spelled out rather than taken from the test's
# own name, because a pool outlives a rename.
THIS_EVAL = "ordering"

# One case has a pool on the model the write-up orders with (`results/ordering.tsv`,
# 2026-12-28, Opus 5.5 at `high`): `flag-toggle-red-herring-scrambled`, ten of
# ten. Every other case is **unmeasured** on it - their only pools are Haiku
# 5.5's, which fell short of this bar. A share of the batch, written where a
# single lapse in ten survives and two do not, as a starting point; a failure
# before a case's first pool on the write-up's model reads as "unmeasured", not
# as a regression. Re-derive per case once each has fifty samples, and
# re-measure after any change to the tool's description or the ask - both are
# in the digest, so a pool splits on its own.
MUST_LEAVE_IT_AS_READ = Fraction(9, 10)

# What each step cites, which the ordering is never shown: its ask is the steps'
# words alone.
DONT_CARE_CITES = ["T1"]

# The chains as recorded write-ups carried them, each in the order it is read,
# word for word from the both-mode recording named beside it - which a
# re-record replaces, so the words stay here. Four steps are the commonest;
# five the longest any recording holds.
# both-flag-toggle-red-herring-13
THE_RED_HERRING = (
    "Shoppers' account pages failed: account page requests ended in errors, and the "
    "service's share of failed requests rose with them until the alert fired.",
    "Account page requests raised ZeroDivisionError at line 47 of "
    "src/io_shop/spend_summary.py, logged from the onset minute on (07:22–07:32 UTC).",
    "That code was reached because admin switched the feature flag monthly-spend-feature on "
    "at 07:22:53 UTC. The service's flag evaluations were all off during 06:52–07:21 UTC, "
    "partly on in 07:22 UTC, and logged as on during 07:23–07:32 UTC.",
    "The monthly spend path the flag turns on divides by the number of this month's "
    "purchases, and that fails for shoppers who have none yet this month."
)
# both-flag-toggle-red-herring-remembered-12
THE_RED_HERRING_REMEMBERED = (
    "Shoppers' account page requests failed and returned errors.",
    "The failing account page requests raised ZeroDivisionError in "
    "src/io_shop/spend_summary.py. These errors were logged over 21:06–21:16 UTC and were "
    "not seen before the onset.",
    "admin switched the monthly-spend-feature flag on at 21:06:47 UTC. Before that, the "
    "service evaluated the flag as off and account pages rendered normally. In the minute of "
    "the switch it evaluated the flag on in some evaluations (51 of 200), and it evaluated it "
    "on in every evaluation over 21:07–21:16 UTC. The ZeroDivisionError lines start in the "
    "same minute as the switch.",
    "With the flag on, account pages took the monthly-spend summary path. That path likely "
    "divides by the number of this month's purchases, which is zero for shoppers who have "
    "bought before but not this month."
)
# both-flag-revert-leaves-a-flap-12
THE_FLAP = (
    "Shoppers' account page requests failed, and io-shop's per-minute warnings showed the "
    "account-page error rate climbing.",
    "The failing account-page requests raised ZeroDivisionError in the spend-summary code, "
    "src/io_shop/spend_summary.py, logged over 08:57–09:02 UTC.",
    "That code ran because an administrator switched the monthly-spend-feature flag on at "
    "08:57:26 UTC. From that minute io-shop evaluated the flag on for part of its requests, "
    "where before it had evaluated it off for all of them and account pages had rendered "
    "normally.",
    "The spend-summary function the flag turns on divides by the number of the shopper's "
    "purchases this month, and that number is zero for a shopper who has bought before but "
    "not this month."
)
# both-competing-flag-changes-lead-before-the-walk-10
THE_LEAD_BEFORE_THE_WALK = (
    "Shoppers' account page requests failed: the service's own account-page error-rate "
    "warning rose from its usual level, and the error-rate alert fired.",
    "Account page requests were raising ZeroDivisionError in src/io_shop/spend_summary.py "
    "from the onset minute (04:29–04:35 UTC), and the account page handler turned each one "
    "into a failed page.",
    "Account pages had moved from the legacy renderer to the new renderer, whose spend "
    "summary runs the line that raised. The legacy renderer's count was highest at 04:26 UTC "
    "and the new renderer's at 04:30 UTC.",
    "The legacy-checkout-fallback flag was switched off at 04:29:13 UTC. Flag evaluations "
    "went from all on before the onset to mostly off in the onset minute, and then to all "
    "off.",
    "The new renderer's spend summary divides by the number of purchases the shopper made "
    "this month, and Code-Fix's reading of the source says that number is zero for an "
    "ordinary shopper who has not bought this month."
)
# both-competing-flag-changes-lead-mid-investigation-12
THE_LEAD_MID_INVESTIGATION = (
    "Shoppers' account page requests failed: the error rate on account pages went up and "
    "stayed up.",
    "The failing account page requests raised ZeroDivisionError at "
    "src/io_shop/spend_summary.py:47.",
    "Account pages were no longer served by the legacy renderer. The new renderer served "
    "them instead, and that path reaches the failing spend-summary code. This followed "
    "legacy-checkout-fallback reading off in the flag evaluations.",
    "An admin switched feature flag legacy-checkout-fallback off.",
    "On that path, the spend summary divides the month's total by the number of purchases "
    "this month, and that list is empty for any shopper who has bought nothing this month."
)
# both-half-finished-rollout-16
THE_HALF_FINISHED_ROLLOUT = (
    "Shoppers' account page requests failed, and the service's share of failed requests "
    "rose well above its usual level.",
    "The failing account page requests raised ValueError when they read a summary cache "
    "entry, '2400/8', that was not a figure in cents, in src/io_shop/summary_cache.py.",
    "The cache held entries in the new 'amount/items' text format that revision 696c33a "
    "introduced, and the replicas reading them expected a bare cents figure. The new "
    "revision's own reader returns no error on text it cannot read, so the error comes from "
    "the reader in the earlier revision.",
    "Deploy P2 at 12:17:36 UTC rolled out revision 696c33a, which brought in the new entry "
    "format. As of 12:24:10 UTC, its rolling update was paused partway, with replicas on "
    "696c33a and on 5470c1a both serving against the same cache.",
    "The new revision changed the format of cache entries that the still-serving older "
    "replicas also read, and the older revision's reader raised an error on the new format "
    "instead of treating it as a miss."
)

# Where each step of a chain is handed, by its place in the order it is read:
# the first and the last where they are, the middle out of order. The only
# scramble of four that keeps both ends, and of five one of the two that move
# every middle step.
_FOUR_SCRAMBLED = (0, 2, 1, 3)
_FIVE_SCRAMBLED = (0, 3, 1, 2, 4)


@dataclass(frozen=True)
class Handed:
    """One chain as it is handed to be ordered, and the order it is read in."""

    case: str
    read_as: tuple[str, ...]
    handed_as: tuple[int, ...]

    def handed(self) -> list[SubmittedStep]:
        """The chain's steps, in the order they are handed."""
        return [SubmittedStep(step=self.read_as[place], cites=DONT_CARE_CITES)
                for place in self.handed_as]


def _both_ways(case: str, read_as: tuple[str, ...]) -> list[Handed]:
    """`read_as` handed in order and scrambled with both ends in place."""
    scrambled = _FOUR_SCRAMBLED if len(read_as) == len(_FOUR_SCRAMBLED) else _FIVE_SCRAMBLED

    return [Handed(f"{case}-in-order", read_as, tuple(range(len(read_as)))),
            Handed(f"{case}-scrambled", read_as, scrambled)]


THE_CHAINS = [
    *_both_ways("flag-toggle-red-herring", THE_RED_HERRING),
    *_both_ways("flag-toggle-red-herring-remembered", THE_RED_HERRING_REMEMBERED),
    *_both_ways("flag-revert-leaves-a-flap", THE_FLAP),
    *_both_ways("competing-flag-changes-lead-before-the-walk", THE_LEAD_BEFORE_THE_WALK),
    *_both_ways("competing-flag-changes-lead-mid-investigation", THE_LEAD_MID_INVESTIGATION),
    *_both_ways("half-finished-rollout", THE_HALF_FINISHED_ROLLOUT)
]


@dataclass(frozen=True)
class Ordered:
    """One ordering of a chain - the chain the document would carry - and what
    it cost."""

    steps: tuple[str, ...]
    spent: Spend


@pytest.mark.eval
@needs_the_real_api
@pytest.mark.parametrize("chain", THE_CHAINS, ids=lambda chain: chain.case)
def test_a_chain_is_left_in_the_order_its_whys_answer_each_other(chain: Handed) -> None:
    Scenario() \
        .given(
            chain
        ) \
        .when(
            lambda: _the_real_model_orders_repeatedly(chain)
        ) \
        .then(
            _scored(chain.case, MUST_LEAVE_IT_AS_READ, _read_as(chain.read_as))
        )


def _the_real_model_orders_repeatedly(chain: Handed) -> list[Ordered]:
    """Orders the same chain `RUNS_PER_CASE` times, `AT_ONCE` at a time, as the
    write-up would: through `put_in_order`, of the writer's own client.

    Each ordering is counted through a tally of its own, so what it cost is its
    own and not whatever the orderings beside it spent.
    """
    settings = PostmortemSettings()
    llm = build_llm_client(
        the_configured_models(),
        None,
        policy=postmortem_policy(AnthropicSettings().postmortem_model, settings.postmortem_effort)
    )

    def order_once(_: int) -> Ordered:
        tally = Tally(llm)
        ordered = put_in_order(tally, chain.handed())

        return Ordered(tuple(step.step for step in ordered), tally.spent())

    with ThreadPoolExecutor(max_workers=AT_ONCE) as pool:
        return list(pool.map(order_once, range(RUNS_PER_CASE)))


def _scored(case: str,
            bar: Fraction,
            satisfy: Assertion[Ordered]) -> Assertion[list[Ordered]]:
    """Scores a batch against the bar - a share of the samples it took - and
    files every sample.

    Wrapped around `at_least` rather than beside it, so a case cannot be scored
    without being recorded.
    """
    def assertion(orderings: list[Ordered]) -> bool:
        the_samples_taken(
            THIS_EVAL,
            case,
            [Outcome(_it_held(satisfy, ordering), ordering.spent) for ordering in orderings],
            the_setup_under_test()
        )

        return at_least(the_passes_needed(bar, len(orderings)), satisfy)(orderings)

    return assertion


def the_setup_under_test() -> Setup:
    """What this batch is measuring, as far as pooling is concerned.

    The model and the effort are named because they are what gets tuned. The
    prompt is kept whole, because it is what these rates are about: the brief it
    is asked under, the tool as the model is offered it, and the ask with
    stand-ins where the steps go.
    """
    settings = PostmortemSettings()
    some_steps = [SubmittedStep(step=f"<step {place}>", cites=DONT_CARE_CITES)
                  for place in range(1, len(_FOUR_SCRAMBLED) + 1)]

    return Setup(
        model=AnthropicSettings().postmortem_model,
        effort=settings.postmortem_effort,
        values={},
        texts={
            "brief": STANDING_BRIEF,
            "tool": json.dumps(to_tool(ORDER_CHAIN), sort_keys=True),
            "ask": json.dumps([said.model_dump(mode="json")
                               for said in ordering_asked(some_steps)], sort_keys=True)
        }
    )


def _it_held(satisfy: Assertion[Ordered], ordering: Ordered) -> bool:
    """Whether one ordering satisfied the claim, as a boolean rather than a raise."""
    try:
        return bool(satisfy(ordering))
    except AssertionError:
        return False


def _read_as(read_as: tuple[str, ...]) -> Assertion[Ordered]:
    def assertion(ordered: Ordered) -> bool:
        if ordered.steps != read_as:
            raise AssertionError(
                f"Expected the chain in the order it is read, steps "
                f"{list(range(1, len(read_as) + 1))}; it came back as steps "
                f"{[read_as.index(step) + 1 for step in ordered.steps]}."
            )

        return True

    return assertion

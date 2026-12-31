"""Where a past incident's refutations move this one's candidates.

The only thing memory is allowed to do to a walk. An action that was taken on a
similar incident and did not help sends the candidate that would take it again
behind the others that can still be tried; everything else keeps the order
confidence gave it.

The action, not the candidate. What a model calls a cause is prose, and no two
incidents write the same prose - so every case here builds its candidates with
one indistinguishable summary and tells them apart only by what each would be
answered with. A comparison that had quietly fallen back to the candidate's own
words would order them by nothing at all and fail.

Demoted, never removed - which is the line these cases are mostly about. A past
incident is evidence about a past incident, the same flag can break the service
twice, and a walk that refused to try the only candidate it had on the strength
of a different incident's result would end in an escalation it had the means to
avoid. So nothing moves past a candidate the gate ends the trying at, since
behind that one is out of reach.
"""

from __future__ import annotations

from typing import cast

import pytest
from argus_testkit import Assertion, Scenario, all_of
from incident_memory.ordering import Reordering, demoting_what_was_refuted
from incident_memory.records import RememberedIncident
from mitigation_contract import (
    RESTART_SERVICE,
    REVERT_FEATURE_FLAG,
    ROLL_BACK_DEPLOYMENT,
    ActionIdentity,
    Experiment,
    Verdict,
    WhatWouldBeTried,
)

from incident_memory_test.framework.builders import (
    DONT_CARE_SUBJECT,
    a_hypothesis,
    a_remembered_incident,
    an_identity,
)

SOME_REVISION = "a" * 40
ANOTHER_REVISION = "b" * 40


@pytest.mark.unit
def test_an_action_refuted_before_is_tried_after_one_that_was_not() -> None:
    # The whole point. The model believed this one more, and a past incident
    # says taking that action did not help - which is evidence the model had no
    # way to weigh, because it is not about this incident at all.
    the_flag_that_failed_before = an_identity("new-checkout-flow")
    the_flag_nobody_has_tried = an_identity("payments-fallback")

    Scenario() \
        .given(
            what_happened_before := [
                a_remembered_incident(
                    tried=[(the_flag_that_failed_before, Verdict.REFUTED)]
                )
            ]
        ) \
        .when(lambda: demoting_what_was_refuted(
            [
                _a_candidate_answered_by(the_flag_that_failed_before, 0.9),
                _a_candidate_answered_by(the_flag_nobody_has_tried, 0.4)
            ],
            what_happened_before
        )) \
        .then(_the_order_is([the_flag_nobody_has_tried, the_flag_that_failed_before]))


@pytest.mark.unit
def test_a_restart_refuted_before_demotes_a_candidate_worded_nothing_like_it() -> None:
    # The case the subject alone could never answer. Two incidents describe a
    # leak in two different sets of words, and a restart addressed to the same
    # service is the same experiment in both - which is only visible once what
    # is compared is the action rather than the model's prose about the symptom.
    restarting_the_shop = an_identity("io-shop", RESTART_SERVICE)
    a_flag_nobody_has_tried = an_identity("payments-fallback")

    Scenario() \
        .given(
            what_happened_before := [
                a_remembered_incident(tried=[(restarting_the_shop, Verdict.REFUTED)])
            ]
        ) \
        .when(lambda: demoting_what_was_refuted(
            [
                _a_candidate_answered_by(restarting_the_shop, 0.9),
                _a_candidate_answered_by(a_flag_nobody_has_tried, 0.4)
            ],
            what_happened_before
        )) \
        .then(_the_order_is([a_flag_nobody_has_tried, restarting_the_shop]))


@pytest.mark.unit
def test_the_same_subject_done_a_different_way_keeps_its_place() -> None:
    # Both halves of the identity, or the key answers a question nobody asked.
    # A service restarted and a flag of the same name reverted are different
    # experiments, and a record of one is no evidence at all about the other.
    restarting_the_shop = an_identity("io-shop", RESTART_SERVICE)
    reverting_the_flag = an_identity("io-shop")
    a_flag_nobody_has_tried = an_identity("payments-fallback")

    Scenario() \
        .given(
            what_happened_before := [
                a_remembered_incident(tried=[(restarting_the_shop, Verdict.REFUTED)])
            ]
        ) \
        .when(lambda: demoting_what_was_refuted(
            [
                _a_candidate_answered_by(reverting_the_flag, 0.9),
                _a_candidate_answered_by(a_flag_nobody_has_tried, 0.4)
            ],
            what_happened_before
        )) \
        .then(all_of(
            _the_order_is([reverting_the_flag, a_flag_nobody_has_tried]),
            _nothing_was_reordered()
        ))


@pytest.mark.unit
def test_an_action_confirmed_before_keeps_its_place() -> None:
    # A record says two things and only one of them demotes. That taking an
    # action once fixed an incident is no reason at all to try it later.
    the_flag_that_worked_before = an_identity("new-checkout-flow")
    the_flag_nobody_has_tried = an_identity("payments-fallback")

    Scenario() \
        .given(
            what_happened_before := [
                a_remembered_incident(
                    tried=[(the_flag_that_worked_before, Verdict.CONFIRMED)]
                )
            ]
        ) \
        .when(lambda: demoting_what_was_refuted(
            [
                _a_candidate_answered_by(the_flag_that_worked_before, 0.9),
                _a_candidate_answered_by(the_flag_nobody_has_tried, 0.4)
            ],
            what_happened_before
        )) \
        .then(_the_order_is([the_flag_that_worked_before, the_flag_nobody_has_tried]))


@pytest.mark.unit
def test_candidates_memory_says_nothing_about_keep_confidence_order() -> None:
    # The ordinary case, and the one that has to be exactly what it would have
    # been with no memory at all - otherwise "with memory" and "without" differ
    # in more than the one thing the benchmark is comparing.
    a_flag = an_identity("new-checkout-flow")
    another_flag = an_identity("payments-fallback")
    a_third_flag = an_identity("search-rerank")

    Scenario() \
        .given(nothing_like_this_has_happened := [a_remembered_incident(tried=[])]) \
        .when(lambda: demoting_what_was_refuted(
            [
                _a_candidate_answered_by(a_flag, 0.9),
                _a_candidate_answered_by(another_flag, 0.6),
                _a_candidate_answered_by(a_third_flag, 0.4)
            ],
            nothing_like_this_has_happened
        )) \
        .then(_the_order_is([a_flag, another_flag, a_third_flag]))


@pytest.mark.unit
def test_nothing_remembered_at_all_changes_nothing() -> None:
    # A cold store, a corpus with no match above the floor, and a store that
    # could not be reached all arrive here as the same empty list - and all
    # three have to leave the walk exactly as they found it.
    a_flag = an_identity("new-checkout-flow")
    another_flag = an_identity("payments-fallback")

    Scenario() \
        .given(nothing_was_recalled := cast(list[RememberedIncident], [])) \
        .when(lambda: demoting_what_was_refuted(
            [
                _a_candidate_answered_by(a_flag, 0.9),
                _a_candidate_answered_by(another_flag, 0.4)
            ],
            nothing_was_recalled
        )) \
        .then(all_of(
            _the_order_is([a_flag, another_flag]),
            _nothing_was_reordered()
        ))


@pytest.mark.unit
def test_every_candidate_refuted_before_leaves_the_order_as_it_was() -> None:
    # Demotion is relative, so demoting everything demotes nothing - and the
    # walk still tries them all. The alternative is an escalation Argus had the
    # means to avoid, on the strength of incidents that are not this one.
    a_flag = an_identity("new-checkout-flow")
    another_flag = an_identity("payments-fallback")

    Scenario() \
        .given(
            both_failed_before := [
                a_remembered_incident(tried=[(a_flag, Verdict.REFUTED),
                                             (another_flag, Verdict.REFUTED)])
            ]
        ) \
        .when(lambda: demoting_what_was_refuted(
            [
                _a_candidate_answered_by(a_flag, 0.9),
                _a_candidate_answered_by(another_flag, 0.4)
            ],
            both_failed_before
        )) \
        .then(all_of(
            _the_order_is([a_flag, another_flag]),
            _nothing_was_reordered()
        ))


@pytest.mark.unit
def test_a_reordering_names_the_incident_it_was_made_on_the_strength_of() -> None:
    # A walk that tried its second-best candidate first, with nothing saying
    # why, is a walk a human reading the incident back cannot account for.
    the_incident_that_settled_it = "the-one-last-month"
    the_flag_that_failed_before = an_identity("new-checkout-flow")

    Scenario() \
        .given(
            what_happened_before := [
                a_remembered_incident(
                    incident_id=the_incident_that_settled_it,
                    tried=[(the_flag_that_failed_before, Verdict.REFUTED)]
                )
            ]
        ) \
        .when(lambda: demoting_what_was_refuted(
            [
                _a_candidate_answered_by(the_flag_that_failed_before, 0.9),
                _a_candidate_answered_by(an_identity("payments-fallback"), 0.4)
            ],
            what_happened_before
        )) \
        .then(all_of(
            _it_was_reordered_on(the_incident_that_settled_it),
            _what_moved_was(the_flag_that_failed_before)
        ))


@pytest.mark.unit
def test_a_candidate_nothing_would_be_done_about_is_left_where_it_is() -> None:
    # An explanation no action answers - no strategy for the cause, or one that
    # found nothing to act on. Memory has nothing to match it against, and
    # moving it would be moving it for no reason anybody could read back.
    the_flag_that_failed_before = an_identity("new-checkout-flow")

    Scenario() \
        .given(
            what_happened_before := [
                a_remembered_incident(
                    tried=[(the_flag_that_failed_before, Verdict.REFUTED)]
                )
            ]
        ) \
        .when(lambda: demoting_what_was_refuted(
            [
                _a_candidate_answered_by(None, 0.9),
                _a_candidate_answered_by(the_flag_that_failed_before, 0.6)
            ],
            what_happened_before
        )) \
        .then(_the_order_is([None, the_flag_that_failed_before]))


@pytest.mark.unit
def test_a_refuted_action_stays_ahead_of_a_candidate_that_ends_the_trying() -> None:
    # Moved behind it, the action would be on the list and out of reach: the gate
    # stops there, so what memory called an order would have been a removal.
    the_flag_that_failed_before = an_identity("new-checkout-flow")

    Scenario() \
        .given(
            what_happened_before := [
                a_remembered_incident(
                    tried=[(the_flag_that_failed_before, Verdict.REFUTED)]
                )
            ]
        ) \
        .when(lambda: demoting_what_was_refuted(
            [
                _a_candidate_answered_by(the_flag_that_failed_before, 0.9),
                _a_candidate_the_trying_ends_at(None, 0.4)
            ],
            what_happened_before
        )) \
        .then(all_of(
            _the_order_is([the_flag_that_failed_before, None]),
            _nothing_was_reordered()
        ))


@pytest.mark.unit
def test_a_refuted_action_goes_behind_every_other_that_can_still_be_tried() -> None:
    # Not left where it was, either: what sits between it and the candidate that
    # ends the trying is worth an experiment sooner, and memory still says so.
    the_flag_that_failed_before = an_identity("new-checkout-flow")
    a_flag_within_reach = an_identity("payments-fallback")
    a_flag_out_of_reach = an_identity("search-rerank")

    Scenario() \
        .given(
            what_happened_before := [
                a_remembered_incident(
                    tried=[(the_flag_that_failed_before, Verdict.REFUTED)]
                )
            ]
        ) \
        .when(lambda: demoting_what_was_refuted(
            [
                _a_candidate_answered_by(the_flag_that_failed_before, 0.9),
                _a_candidate_answered_by(a_flag_within_reach, 0.6),
                _a_candidate_the_trying_ends_at(None, 0.5),
                _a_candidate_answered_by(a_flag_out_of_reach, 0.4)
            ],
            what_happened_before
        )) \
        .then(all_of(
            _the_order_is([a_flag_within_reach, the_flag_that_failed_before, None,
                           a_flag_out_of_reach]),
            _what_moved_was(the_flag_that_failed_before)
        ))


@pytest.mark.unit
def test_a_candidate_that_ends_the_trying_keeps_its_place_though_refuted_before() -> None:
    # The ending that has an action, one nothing could confirm. Moved back, it
    # would let the walk reach a candidate it stops short of with no memory.
    the_flag_that_failed_before = an_identity("new-checkout-flow")
    the_flag_nobody_has_tried = an_identity("payments-fallback")

    Scenario() \
        .given(
            what_happened_before := [
                a_remembered_incident(
                    tried=[(the_flag_that_failed_before, Verdict.REFUTED)]
                )
            ]
        ) \
        .when(lambda: demoting_what_was_refuted(
            [
                _a_candidate_the_trying_ends_at(the_flag_that_failed_before, 0.9),
                _a_candidate_answered_by(the_flag_nobody_has_tried, 0.4)
            ],
            what_happened_before
        )) \
        .then(all_of(
            _the_order_is([the_flag_that_failed_before, the_flag_nobody_has_tried]),
            _nothing_was_reordered()
        ))


@pytest.mark.unit
def test_what_moved_is_an_action_whose_place_really_changed() -> None:
    # Two were refuted before, on two incidents, and only one had anywhere to
    # go. Naming the other would send a reader to a list where it has not moved.
    the_flag_with_nowhere_to_go = an_identity("new-checkout-flow")
    the_flag_that_moved = an_identity("payments-fallback")
    a_flag_nobody_has_tried = an_identity("search-rerank")
    the_incident_that_moved_it = "the-one-last-month"

    Scenario() \
        .given(
            what_happened_before := [
                a_remembered_incident(
                    incident_id="the-one-last-week",
                    tried=[(the_flag_with_nowhere_to_go, Verdict.REFUTED)]
                ),
                a_remembered_incident(
                    incident_id=the_incident_that_moved_it,
                    tried=[(the_flag_that_moved, Verdict.REFUTED)]
                )
            ]
        ) \
        .when(lambda: demoting_what_was_refuted(
            [
                _a_candidate_answered_by(the_flag_with_nowhere_to_go, 0.9),
                _a_candidate_the_trying_ends_at(None, 0.7),
                _a_candidate_answered_by(the_flag_that_moved, 0.6),
                _a_candidate_answered_by(a_flag_nobody_has_tried, 0.4)
            ],
            what_happened_before
        )) \
        .then(all_of(
            _the_order_is([the_flag_with_nowhere_to_go, None,
                           a_flag_nobody_has_tried, the_flag_that_moved]),
            _what_moved_was(the_flag_that_moved),
            _it_was_reordered_on(the_incident_that_moved_it)
        ))


@pytest.mark.unit
def test_a_confirmation_on_a_nearer_incident_outweighs_a_refutation() -> None:
    # Two incidents judged one action and disagree. The one more like this one is
    # the better evidence, and what it says is that the action helped.
    the_flag_they_disagree_on = an_identity("new-checkout-flow")
    the_flag_nobody_has_tried = an_identity("payments-fallback")

    Scenario() \
        .given(
            the_nearest_first := [
                a_remembered_incident(
                    tried=[(the_flag_they_disagree_on, Verdict.CONFIRMED)]
                ),
                a_remembered_incident(
                    tried=[(the_flag_they_disagree_on, Verdict.REFUTED)]
                )
            ]
        ) \
        .when(lambda: demoting_what_was_refuted(
            [
                _a_candidate_answered_by(the_flag_they_disagree_on, 0.9),
                _a_candidate_answered_by(the_flag_nobody_has_tried, 0.4)
            ],
            the_nearest_first
        )) \
        .then(all_of(
            _the_order_is([the_flag_they_disagree_on, the_flag_nobody_has_tried]),
            _nothing_was_reordered()
        ))


@pytest.mark.unit
def test_the_nearest_incident_that_judged_an_action_is_the_one_that_moves_it() -> None:
    # The nearest that judged it, not the nearest of all: one that never took the
    # action says nothing about it, and the farther confirmation is outweighed.
    the_flag_that_failed_before = an_identity("new-checkout-flow")
    the_flag_nobody_has_tried = an_identity("payments-fallback")
    the_nearest_that_judged_it = "the-one-last-month"

    Scenario() \
        .given(
            the_nearest_first := [
                a_remembered_incident(
                    tried=[(an_identity("search-rerank"), Verdict.CONFIRMED)]
                ),
                a_remembered_incident(
                    incident_id=the_nearest_that_judged_it,
                    tried=[(the_flag_that_failed_before, Verdict.REFUTED)]
                ),
                a_remembered_incident(
                    tried=[(the_flag_that_failed_before, Verdict.CONFIRMED)]
                )
            ]
        ) \
        .when(lambda: demoting_what_was_refuted(
            [
                _a_candidate_answered_by(the_flag_that_failed_before, 0.9),
                _a_candidate_answered_by(the_flag_nobody_has_tried, 0.4)
            ],
            the_nearest_first
        )) \
        .then(all_of(
            _the_order_is([the_flag_nobody_has_tried, the_flag_that_failed_before]),
            _it_was_reordered_on(the_nearest_that_judged_it)
        ))


@pytest.mark.unit
def test_an_action_that_helped_the_second_time_it_was_taken_keeps_its_place() -> None:
    # One incident, one action taken twice. What it ended up saying about the
    # action is what the last attempt found.
    the_restart_that_helped_in_the_end = an_identity("io-shop", RESTART_SERVICE)
    a_flag_nobody_has_tried = an_identity("payments-fallback")

    Scenario() \
        .given(
            what_happened_before := [
                a_remembered_incident(
                    tried=[(the_restart_that_helped_in_the_end, Verdict.REFUTED),
                           (the_restart_that_helped_in_the_end, Verdict.CONFIRMED)]
                )
            ]
        ) \
        .when(lambda: demoting_what_was_refuted(
            [
                _a_candidate_answered_by(the_restart_that_helped_in_the_end, 0.9),
                _a_candidate_answered_by(a_flag_nobody_has_tried, 0.4)
            ],
            what_happened_before
        )) \
        .then(all_of(
            _the_order_is([the_restart_that_helped_in_the_end, a_flag_nobody_has_tried]),
            _nothing_was_reordered()
        ))


@pytest.mark.unit
def test_a_rollback_refuted_for_one_revision_does_not_move_anothers() -> None:
    # The kind and the subject are the same and the experiment is not: what was
    # returned in September says nothing about what was deployed in December.
    rolling_the_shop_back = an_identity("io-shop", ROLL_BACK_DEPLOYMENT)
    a_flag_nobody_has_tried = an_identity("payments-fallback")

    Scenario() \
        .given(
            what_happened_before := [
                a_remembered_incident(tried=[(rolling_the_shop_back, Verdict.REFUTED)],
                                      took_away=SOME_REVISION)
            ]
        ) \
        .when(lambda: demoting_what_was_refuted(
            [
                _a_candidate_rolled_back_from(ANOTHER_REVISION, 0.9),
                _a_candidate_answered_by(a_flag_nobody_has_tried, 0.4)
            ],
            what_happened_before
        )) \
        .then(all_of(
            _the_order_is([rolling_the_shop_back, a_flag_nobody_has_tried]),
            _nothing_was_reordered()
        ))


@pytest.mark.unit
def test_a_rollback_refuted_for_the_revision_that_runs_again_is_tried_later() -> None:
    # Deployed again after its rollback did not help: the same experiment.
    rolling_the_shop_back = an_identity("io-shop", ROLL_BACK_DEPLOYMENT)
    a_flag_nobody_has_tried = an_identity("payments-fallback")

    Scenario() \
        .given(
            what_happened_before := [
                a_remembered_incident(tried=[(rolling_the_shop_back, Verdict.REFUTED)],
                                      took_away=SOME_REVISION)
            ]
        ) \
        .when(lambda: demoting_what_was_refuted(
            [
                _a_candidate_rolled_back_from(SOME_REVISION, 0.9),
                _a_candidate_answered_by(a_flag_nobody_has_tried, 0.4)
            ],
            what_happened_before
        )) \
        .then(all_of(
            _the_order_is([a_flag_nobody_has_tried, rolling_the_shop_back]),
            _what_moved_was(rolling_the_shop_back, took_away=SOME_REVISION)
        ))


@pytest.mark.unit
@pytest.mark.parametrize(("it_took_away", "it_would_take_away"), [
    (None, SOME_REVISION), (SOME_REVISION, None), (None, None)
], ids=["the record does not say", "the deployments were not read", "neither is known"])
def test_a_rollback_of_a_revision_nobody_knows_moves_nothing(
    it_took_away: str | None,
    it_would_take_away: str | None
) -> None:
    # Nobody can say that it is the same rollback, two that nobody knows included, so
    # it keeps the place confidence gave it.
    rolling_the_shop_back = an_identity("io-shop", ROLL_BACK_DEPLOYMENT)
    a_flag_nobody_has_tried = an_identity("payments-fallback")

    Scenario() \
        .given(
            what_happened_before := [
                a_remembered_incident(tried=[(rolling_the_shop_back, Verdict.REFUTED)],
                                      took_away=it_took_away)
            ]
        ) \
        .when(lambda: demoting_what_was_refuted(
            [
                _a_candidate_rolled_back_from(it_would_take_away, 0.9),
                _a_candidate_answered_by(a_flag_nobody_has_tried, 0.4)
            ],
            what_happened_before
        )) \
        .then(all_of(
            _the_order_is([rolling_the_shop_back, a_flag_nobody_has_tried]),
            _nothing_was_reordered()
        ))


@pytest.mark.unit
def test_a_nearer_incidents_rollback_of_another_revision_does_not_answer_for_this_one() -> None:
    # The nearest that judged this rollback decides, and the nearer one judged another.
    rolling_the_shop_back = an_identity("io-shop", ROLL_BACK_DEPLOYMENT)
    a_flag_nobody_has_tried = an_identity("payments-fallback")
    the_one_that_judged_this_revision = "the-one-last-month"

    Scenario() \
        .given(
            the_nearest_first := [
                a_remembered_incident(tried=[(rolling_the_shop_back, Verdict.CONFIRMED)],
                                      took_away=ANOTHER_REVISION),
                a_remembered_incident(incident_id=the_one_that_judged_this_revision,
                                      tried=[(rolling_the_shop_back, Verdict.REFUTED)],
                                      took_away=SOME_REVISION)
            ]
        ) \
        .when(lambda: demoting_what_was_refuted(
            [
                _a_candidate_rolled_back_from(SOME_REVISION, 0.9),
                _a_candidate_answered_by(a_flag_nobody_has_tried, 0.4)
            ],
            the_nearest_first
        )) \
        .then(all_of(
            _the_order_is([a_flag_nobody_has_tried, rolling_the_shop_back]),
            _it_was_reordered_on(the_one_that_judged_this_revision)
        ))


@pytest.mark.unit
@pytest.mark.parametrize("it_was_switched_on", [True, False],
                         ids=["switching it on failed", "switching it off failed"])
def test_a_flag_switched_one_way_before_does_not_move_switching_it_the_other(
    *, it_was_switched_on: bool
) -> None:
    # The kind and the subject are the same and the two undo each other: what did not help
    # one way is no evidence about the other, which may be the very change to put back.
    reverting_the_flag = an_identity("new-checkout-flow")
    restarting_the_shop = an_identity("io-shop", RESTART_SERVICE)

    Scenario() \
        .given(
            what_happened_before := [
                a_remembered_incident(tried=[(reverting_the_flag, Verdict.REFUTED)],
                                      switched_on=it_was_switched_on)
            ]
        ) \
        .when(lambda: demoting_what_was_refuted(
            [
                _a_candidate_answered_by(reverting_the_flag, 0.9,
                                         switches_on=not it_was_switched_on),
                _a_candidate_answered_by(restarting_the_shop, 0.4)
            ],
            what_happened_before
        )) \
        .then(all_of(
            _the_order_is([reverting_the_flag, restarting_the_shop]),
            _nothing_was_reordered()
        ))


@pytest.mark.unit
@pytest.mark.parametrize("the_same_way", [True, False], ids=["on again", "off again"])
def test_a_flag_switched_the_same_way_before_is_tried_later(*, the_same_way: bool) -> None:
    reverting_the_flag = an_identity("new-checkout-flow")
    restarting_the_shop = an_identity("io-shop", RESTART_SERVICE)

    Scenario() \
        .given(
            what_happened_before := [
                a_remembered_incident(tried=[(reverting_the_flag, Verdict.REFUTED)],
                                      switched_on=the_same_way)
            ]
        ) \
        .when(lambda: demoting_what_was_refuted(
            [
                _a_candidate_answered_by(reverting_the_flag, 0.9, switches_on=the_same_way),
                _a_candidate_answered_by(restarting_the_shop, 0.4)
            ],
            what_happened_before
        )) \
        .then(all_of(
            _the_order_is([restarting_the_shop, reverting_the_flag]),
            _what_moved_was(reverting_the_flag, switched_on=the_same_way)
        ))


@pytest.mark.unit
def test_a_flag_switched_nobody_recorded_which_way_moves_nothing() -> None:
    # As every record filed before the direction was: nobody can say it is the same.
    reverting_the_flag = an_identity("new-checkout-flow")
    restarting_the_shop = an_identity("io-shop", RESTART_SERVICE)

    Scenario() \
        .given(
            what_happened_before := [
                a_remembered_incident(tried=[(reverting_the_flag, Verdict.REFUTED)],
                                      switched_on=None)
            ]
        ) \
        .when(lambda: demoting_what_was_refuted(
            [
                _a_candidate_answered_by(reverting_the_flag, 0.9),
                _a_candidate_answered_by(restarting_the_shop, 0.4)
            ],
            what_happened_before
        )) \
        .then(all_of(
            _the_order_is([reverting_the_flag, restarting_the_shop]),
            _nothing_was_reordered()
        ))


def _a_candidate_answered_by(identity: ActionIdentity | None,
                             confidence: float,
                             *,
                             switches_on: bool = False) -> WhatWouldBeTried:
    """One candidate, beside the action that answers it, which is no rollback. A flag's
    revert switches the flag off unless the case is about the direction.

    Every candidate here carries the same subject, and it is deliberate: what
    the ordering compares is the action, so a builder that let the candidate's
    own words agree with the identity would pass whether or not the right one
    was read.
    """
    return WhatWouldBeTried(
        candidate=a_hypothesis(subject=DONT_CARE_SUBJECT, confidence=confidence),
        identity=identity,
        experiment=(_the_experiment(identity, switched_on=switches_on)
                    if identity is not None else None),
        ends_the_trying=False
    )


def _a_candidate_rolled_back_from(revision: str | None, confidence: float) -> WhatWouldBeTried:
    """One candidate answered by rolling io-shop back from `revision`, or from one that
    nobody knows, where the deployments were not read."""
    rolling_the_shop_back = an_identity("io-shop", ROLL_BACK_DEPLOYMENT)

    return WhatWouldBeTried(
        candidate=a_hypothesis(subject=DONT_CARE_SUBJECT, confidence=confidence),
        identity=rolling_the_shop_back,
        experiment=(Experiment(rolling_the_shop_back, took_away=revision)
                    if revision is not None else None),
        ends_the_trying=False
    )


def _a_candidate_the_trying_ends_at(identity: ActionIdentity | None,
                                    confidence: float) -> WhatWouldBeTried:
    """One candidate the gate goes no further than: one whose action nothing
    could confirm, or, answered by nothing, one of a mode Argus takes no
    mitigation for."""
    return _a_candidate_answered_by(identity, confidence).model_copy(
        update={"ends_the_trying": True}
    )


def _the_order_is(expected: list[ActionIdentity | None]) -> Assertion[Reordering]:
    def assertion(reordered: Reordering) -> bool:
        identities = [entry.identity for entry in reordered.candidates]

        if identities != expected:
            raise AssertionError(f"Expected {expected}, got {identities}")

        return True

    return assertion


def _nothing_was_reordered() -> Assertion[Reordering]:
    def assertion(reordered: Reordering) -> bool:
        if reordered.on_the_strength_of is not None:
            raise AssertionError(
                f"Expected nothing reordered, got [{reordered.on_the_strength_of}]."
            )

        return True

    return assertion


def _it_was_reordered_on(incident_id: str) -> Assertion[Reordering]:
    def assertion(reordered: Reordering) -> bool:
        if reordered.on_the_strength_of != incident_id:
            raise AssertionError(
                f"Expected [{incident_id}], got [{reordered.on_the_strength_of}]."
            )

        return True

    return assertion


def _the_experiment(identity: ActionIdentity,
                    *,
                    took_away: str | None = None,
                    switched_on: bool) -> Experiment:
    """`identity`'s experiment, with the direction where it is a flag's revert."""
    return Experiment(identity, took_away=took_away,
                      switched_on=(switched_on if identity.action_type == REVERT_FEATURE_FLAG
                                   else None))


def _what_moved_was(identity: ActionIdentity,
                    took_away: str | None = None,
                    *,
                    switched_on: bool = False) -> Assertion[Reordering]:
    """`identity`'s experiment is what moved, a flag's revert switching it off unless the
    case is about the direction."""
    expected = _the_experiment(identity, took_away=took_away, switched_on=switched_on)

    def assertion(reordered: Reordering) -> bool:
        if reordered.moved != expected:
            raise AssertionError(f"Expected [{expected}] moved, got [{reordered.moved}].")

        return True

    return assertion

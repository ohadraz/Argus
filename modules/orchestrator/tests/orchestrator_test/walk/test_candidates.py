"""Which explanation on the list is worth an experiment, and what would be done.

The question two nodes share - the investigation choosing where to start, and
the walk choosing where to go after a refutation - so it is asked here once
rather than twice through its callers. What those callers do with the answer is
their own subject; this is only about which candidate comes back.

Two things disqualify one, and neither is confidence. A candidate that named no
cause has nothing to change on its account, and a candidate the walk would
answer with an action it has already taken would be the same
experiment run twice. Everything else on the list is worth trying, however far
down it sits.

What ends the trying is asked here as well, because a candidate behind one the
gate stops at is never tried, however good it is.

The action, not the candidate's own words. What a model calls a leak is prose
about a symptom, so a restart addressed to the alert's service was invisible to
a comparison over subjects - and the cases below say so twice over: once where
two candidates worded nothing alike are the same experiment, and once where one
subject spelled two ways is two different ones.

What an action is worked out from is built here too, once for every node that
asks: the alert's service and keys beside the round's two histories, each `None`
where it could not be read.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime

import pytest
from argus_testkit import Assertion, Scenario, all_of, the_answer_was
from core import parse_iso
from core.models import Alert
from evidence_contract import (
    ChangeEvent,
    DeploymentChanges,
    FileRead,
    FileStatus,
    FlagChange,
    Ownership,
    RecordedPlacement,
    ServiceDependency,
    Side,
)
from investigation_contract import (
    EstablishedOnset,
    FailureMode,
    HowTheMinuteIsKnown,
    Hypothesis,
    MinutesSinceTheOnset,
)
from mitigation_contract import (
    DEPLOYMENT_PLATFORM,
    ActionIdentity,
    Attempt,
    Circumstances,
    Experiment,
    WhatWouldBeTried,
)
from orchestrator.walk.candidates import (
    the_circumstances,
    the_next_worth_trying,
    what_each_would_do,
)

from orchestrator_test.framework.builders import (
    a_candidate_blaming,
    a_corruption_blamed_on,
    a_deployment,
    a_determined_hypothesis,
    a_divergence_blamed_on,
    a_leak_blamed_on,
    a_new_id,
    a_placement,
    an_undetermined_hypothesis,
    discarding,
    restarting,
    reverting,
    rolling_back,
)

SOME_FLAG = "monthly-spend-feature"
ANOTHER_FLAG = "legacy-checkout-fallback"
SOME_SERVICE = "io-shop"
ANOTHER_SERVICE = "io-shop-payments"
DONT_CARE_MOMENT = "2026-09-10T09:12:00+00:00"
DONT_CARE_ALERT_NAME = "HighErrorRate"
# The ordinary incident: dated by its own series, with its minutes read.
DONT_CARE_DATED_BY_THE_ALERT = False
DONT_CARE_MINUTES = MinutesSinceTheOnset.READ
SOME_REVISION = "26f1d7e2c82ce2abff8f9b6424dc226f4f37fed2"

type Chosen = tuple[int, Hypothesis] | None


@pytest.mark.unit
def test_the_first_candidate_worth_an_experiment_is_the_one_taken_up() -> None:
    some_incident_id = a_new_id()
    some_best_answer = a_determined_hypothesis(some_incident_id)

    Scenario() \
        .given(
            some_candidates := _answered_by_a_flag_each(
                [some_best_answer, a_determined_hypothesis(some_incident_id)]
            )
        ) \
        .when(
            lambda: the_next_worth_trying(
                some_candidates, [], start=0, unreachable_platforms=[]
            )
        ) \
        .then(all_of(
            _the_candidate_taken_up_is(some_best_answer),
            _it_sits_at(0))
        )


@pytest.mark.unit
def test_a_candidate_naming_no_cause_is_passed_over() -> None:
    # "I found no cause" names nothing to change, which is a different answer
    # from being unsure which of several it is. Acting on it would mean changing
    # production with no hypothesis behind the change at all.
    some_incident_id = a_new_id()
    some_candidate_that_named_something = a_determined_hypothesis(some_incident_id)

    Scenario() \
        .given(
            some_candidates := _answered_by_a_flag_each(
                [an_undetermined_hypothesis(some_incident_id),
                 some_candidate_that_named_something]
            )
        ) \
        .when(
            lambda: the_next_worth_trying(
                some_candidates, [], start=0, unreachable_platforms=[]
            )
        ) \
        .then(all_of(
            _the_candidate_taken_up_is(some_candidate_that_named_something),
            _it_sits_at(1))
        )


@pytest.mark.unit
def test_an_action_already_taken_disqualifies_the_candidate_that_would_repeat_it() -> None:
    # The same flag was reverted earlier in this incident and the service did
    # not recover. Doing it again would be running the experiment that has
    # already been run, against a world that answered once.
    some_incident_id = a_new_id()
    some_candidate_blaming_something_else = a_candidate_blaming(some_incident_id,
                                                                ANOTHER_FLAG)

    Scenario() \
        .given(
            some_candidates := [
                _a_candidate_answered_by(
                    a_candidate_blaming(some_incident_id, SOME_FLAG),
                    reverting(SOME_FLAG)
                ),
                _a_candidate_answered_by(some_candidate_blaming_something_else,
                                         reverting(ANOTHER_FLAG))
            ]
        ) \
        .when(
            lambda: the_next_worth_trying(some_candidates,
                                          [_an_attempt_to(reverting(SOME_FLAG))],
                                          start=0, unreachable_platforms=[])
        ) \
        .then(all_of(
            _the_candidate_taken_up_is(some_candidate_blaming_something_else),
            _it_sits_at(1))
        )


@pytest.mark.unit
def test_a_restart_already_taken_disqualifies_a_candidate_worded_nothing_like_it() -> None:
    # The gap the identity closed. Two rounds describe one leak in two sets of
    # words - "io-shop process heap" and "unbounded cache growth" - and a
    # restart addressed to the alert's service is the same experiment in both.
    # Compared by the candidate's own subject nothing would match, and the walk
    # would restart one service once per candidate.
    some_incident_id = a_new_id()
    restarting_the_shop = restarting(SOME_SERVICE)

    Scenario() \
        .given(
            some_candidates := [
                _a_candidate_answered_by(
                    a_candidate_blaming(some_incident_id, "unbounded cache growth"),
                    restarting_the_shop
                )
            ]
        ) \
        .when(
            lambda: the_next_worth_trying(some_candidates,
                                          [_an_attempt_to(restarting_the_shop)],
                                          start=0, unreachable_platforms=[])
        ) \
        .then(_nothing_is_worth_trying())


@pytest.mark.unit
def test_the_same_subject_done_a_different_way_is_still_worth_trying() -> None:
    # Both halves of the identity, or a candidate is passed over for another's action.
    # Restarting io-shop says nothing about whether a flag of the same name may
    # be reverted: they are different experiments about the same cause.
    some_incident_id = a_new_id()
    some_only_candidate = a_candidate_blaming(some_incident_id, SOME_SERVICE)

    Scenario() \
        .given(
            some_candidates := [
                _a_candidate_answered_by(some_only_candidate,
                                         reverting(SOME_SERVICE))
            ]
        ) \
        .when(
            lambda: the_next_worth_trying(
                some_candidates, [_an_attempt_to(restarting(SOME_SERVICE))], start=0,
                unreachable_platforms=[]
            )
        ) \
        .then(_the_candidate_taken_up_is(some_only_candidate))


@pytest.mark.unit
def test_an_attempt_on_something_nobody_proposed_disqualifies_nothing() -> None:
    # A later round is told everything this incident tried, and most of it will
    # have nothing to do with the explanations now on the list.
    some_incident_id = a_new_id()
    some_only_candidate = a_candidate_blaming(some_incident_id, SOME_FLAG)

    Scenario() \
        .given(
            some_candidates := [
                _a_candidate_answered_by(some_only_candidate, reverting(SOME_FLAG))
            ]
        ) \
        .when(lambda: the_next_worth_trying(
            some_candidates, [_an_attempt_to(reverting(ANOTHER_FLAG))], start=0,
            unreachable_platforms=[]
        )) \
        .then(_the_candidate_taken_up_is(some_only_candidate))


@pytest.mark.unit
def test_a_candidate_nothing_would_be_done_about_is_still_offered() -> None:
    # No strategy answers the cause, or the one that does found nothing to act
    # on. Nothing was tried that matches it, so nothing disqualifies it - the
    # gate is where an unanswerable proposal has always been refused, and
    # skipping it here would refuse it somewhere nobody records a reason.
    some_incident_id = a_new_id()
    some_only_candidate = a_candidate_blaming(some_incident_id, SOME_FLAG)

    Scenario() \
        .given(some_candidates := [_a_candidate_answered_by(some_only_candidate, None)]) \
        .when(lambda: the_next_worth_trying(
            some_candidates, [_an_attempt_to(reverting(SOME_FLAG))], start=0,
            unreachable_platforms=[]
        )) \
        .then(_the_candidate_taken_up_is(some_only_candidate))


@pytest.mark.unit
def test_a_doubtful_candidate_is_worth_an_experiment_like_any_other() -> None:
    # The list is ordered by confidence, so a candidate this far down is only
    # ever reached once everything the model believed more has been refuted - by
    # which point the ranking has been proved wrong about the ones above it.
    some_incident_id = a_new_id()
    some_barely_believed = 0.05
    some_doubtful_candidate = a_determined_hypothesis(some_incident_id,
                                                      confidence=some_barely_believed)

    Scenario() \
        .given(some_candidates := _answered_by_a_flag_each([some_doubtful_candidate])) \
        .when(lambda: the_next_worth_trying(
            some_candidates, [], start=0, unreachable_platforms=[]
        )) \
        .then(_the_candidate_taken_up_is(some_doubtful_candidate))


@pytest.mark.unit
def test_what_the_walk_has_already_passed_is_not_reconsidered() -> None:
    # `start` is where the walk has got to, not a hint. A candidate behind it
    # was either tried or passed over on its own merits, and reaching back for
    # it would put the walk in a loop over the same list.
    some_incident_id = a_new_id()
    dont_care_determined_candidate = a_determined_hypothesis(some_incident_id)
    some_determined_candidate_after_it = a_determined_hypothesis(some_incident_id)

    Scenario() \
        .given(
            some_candidates := _answered_by_a_flag_each(
                [dont_care_determined_candidate, some_determined_candidate_after_it]
            )
        ) \
        .when(
            lambda: the_next_worth_trying(
                some_candidates, [], start=1, unreachable_platforms=[]
            )
        ) \
        .then(all_of(
            _the_candidate_taken_up_is(some_determined_candidate_after_it),
            _it_sits_at(1))
        )


@pytest.mark.unit
def test_a_list_with_nothing_left_on_it_is_spent() -> None:
    # Which is what buys another investigation, or ends the walk. Distinct from
    # any candidate at all, so the caller can tell "nothing worth trying" from
    # "the first one".
    some_incident_id = a_new_id()

    Scenario() \
        .given(
            every_candidate_tried := [
                _a_candidate_answered_by(
                    a_candidate_blaming(some_incident_id, SOME_FLAG),
                    reverting(SOME_FLAG)
                ),
                _a_candidate_answered_by(
                    an_undetermined_hypothesis(some_incident_id), None
                )
            ]
        ) \
        .when(lambda: the_next_worth_trying(
            every_candidate_tried, [_an_attempt_to(reverting(SOME_FLAG))], start=0,
            unreachable_platforms=[]
        )) \
        .then(_nothing_is_worth_trying())


@pytest.mark.unit
def test_a_candidate_whose_platform_is_unreachable_is_passed_over() -> None:
    # The whole of what a platform failure buys. Five of the seven generic
    # mitigations act through the deployment platform, so a platform that is not
    # answering has taken five candidates away at once - and the walk's right move
    # is to reach for one that acts through something else rather than to end.
    #
    # Passed over rather than refuted: nothing was attempted, so nothing was
    # tested, and a record saying otherwise would have the postmortem report that
    # the evidence ruled a cause out when nothing ruled it out.
    some_incident_id = a_new_id()
    the_flag_is_still_revertible = a_candidate_blaming(some_incident_id, SOME_FLAG)

    Scenario() \
        .given(
            some_candidates := [
                _a_candidate_answered_by(
                    a_candidate_blaming(some_incident_id, SOME_SERVICE),
                    rolling_back(SOME_SERVICE)
                ),
                _a_candidate_answered_by(
                    the_flag_is_still_revertible, reverting(SOME_FLAG)
                )
            ]
        ) \
        .when(
            lambda: the_next_worth_trying(
                some_candidates, [], start=0,
                unreachable_platforms=[DEPLOYMENT_PLATFORM]
            )
        ) \
        .then(all_of(
            _the_candidate_taken_up_is(the_flag_is_still_revertible),
            _it_sits_at(1)
        ))


@pytest.mark.unit
def test_a_list_whose_every_candidate_needs_the_unreachable_platform_is_spent() -> None:
    # The other ending, and the one the walk has to tell from the first. Nothing
    # here is worth trying while the platform is down, and no further
    # investigation would change that - a later round re-reads the same evidence
    # and arrives at candidates on the same dead platform.
    some_incident_id = a_new_id()

    Scenario() \
        .given(
            every_candidate_needs_the_platform := _answered_by_a_rollback_each(
                [SOME_SERVICE, ANOTHER_SERVICE], some_incident_id
            )
        ) \
        .when(
            lambda: the_next_worth_trying(
                every_candidate_needs_the_platform, [], start=0,
                unreachable_platforms=[DEPLOYMENT_PLATFORM]
            )
        ) \
        .then(_nothing_is_worth_trying())


@pytest.mark.unit
def test_a_candidate_is_not_passed_over_while_its_platform_answers() -> None:
    # The half that decides whether the two above are worth having. A walk that
    # passed over the deployment platform's candidates whenever anything had
    # failed would satisfy both and quietly stop rolling anything back.
    some_incident_id = a_new_id()
    the_rollback_is_still_worth_trying = a_candidate_blaming(
        some_incident_id, SOME_SERVICE
    )

    Scenario() \
        .given(
            some_candidates := [
                _a_candidate_answered_by(
                    the_rollback_is_still_worth_trying, rolling_back(SOME_SERVICE)
                ),
                _a_candidate_answered_by(
                    a_candidate_blaming(some_incident_id, SOME_FLAG),
                    reverting(SOME_FLAG)
                )
            ]
        ) \
        .when(
            lambda: the_next_worth_trying(
                some_candidates, [], start=0, unreachable_platforms=[]
            )
        ) \
        .then(all_of(
            _the_candidate_taken_up_is(the_rollback_is_still_worth_trying),
            _it_sits_at(0)
        ))


@pytest.mark.unit
def test_a_candidate_nothing_would_be_done_about_survives_an_unreachable_platform() -> None:
    # It acts through nothing, so no platform can take it away. Worth its own case
    # because the obvious implementation asks an absent action which platform it
    # would act through, and the walk that does it crashes rather than skipping -
    # on the one candidate shape that is already the odd one out everywhere else.
    some_incident_id = a_new_id()
    nothing_would_be_done_about_it = an_undetermined_hypothesis(some_incident_id)

    Scenario() \
        .given(
            some_candidates := [
                _a_candidate_answered_by(nothing_would_be_done_about_it, None)
            ]
        ) \
        .when(
            lambda: the_next_worth_trying(
                some_candidates, [], start=0,
                unreachable_platforms=[DEPLOYMENT_PLATFORM]
            )
        ) \
        .then(_nothing_is_worth_trying())


@pytest.mark.unit
def test_a_walk_past_the_end_of_the_list_is_spent() -> None:
    # The ordinary way the last candidate's refutation arrives here.
    some_incident_id = a_new_id()

    Scenario() \
        .given(
            some_candidates := _answered_by_a_flag_each(
                [a_determined_hypothesis(some_incident_id)]
            )
        ) \
        .when(lambda: the_next_worth_trying(
            some_candidates, [], start=1, unreachable_platforms=[]
        )) \
        .then(_nothing_is_worth_trying())


@pytest.mark.unit
def test_a_flag_candidate_is_answered_by_reverting_that_flag() -> None:
    # Asked of Mitigation rather than guessed at, because which action answers
    # which cause is Mitigation's to say - and the flag has to be one the
    # provider actually recorded moving, not one the model named alone.
    some_incident_id = a_new_id()

    Scenario() \
        .given(the_flag_that_moved := [_a_change_to(SOME_FLAG)]) \
        .when(lambda: what_each_would_do(
            [a_candidate_blaming(some_incident_id, SOME_FLAG)],
            Circumstances(service=SOME_SERVICE, flag_changes=the_flag_that_moved),
            dated_by_the_alert=DONT_CARE_DATED_BY_THE_ALERT,
            minutes_since_the_onset=DONT_CARE_MINUTES
        )) \
        .then(_each_would_do([reverting(SOME_FLAG)]))


@pytest.mark.unit
def test_a_leak_candidate_is_answered_by_restarting_the_alerts_service() -> None:
    # The whole reason this is asked of a strategy. The candidate's subject is
    # the model's prose about what is accumulating - one real one read "io-shop
    # process heap (memory_used_bytes / heap of 2048MiB limit)" - and the
    # action is addressed to the service the alert names.
    some_incident_id = a_new_id()

    Scenario() \
        .given(dont_care_changes := [_a_change_to(SOME_FLAG)]) \
        .when(lambda: what_each_would_do(
            [a_leak_blamed_on(some_incident_id,
                              "io-shop process heap (memory_used_bytes)")],
            Circumstances(service=SOME_SERVICE, flag_changes=dont_care_changes),
            dated_by_the_alert=DONT_CARE_DATED_BY_THE_ALERT,
            minutes_since_the_onset=DONT_CARE_MINUTES
        )) \
        .then(_each_would_do([restarting(SOME_SERVICE)]))


@pytest.mark.unit
def test_a_candidate_no_strategy_answers_would_have_nothing_done_about_it() -> None:
    # A cause nobody registered an action for, and a flag candidate the
    # provider recorded no change to, reach the same answer: there is nothing
    # this walk would do, so there is nothing to match against what it did.
    some_incident_id = a_new_id()

    Scenario() \
        .given(nothing_the_candidate_blames_moved := [_a_change_to(ANOTHER_FLAG)]) \
        .when(lambda: what_each_would_do(
            [a_candidate_blaming(some_incident_id, SOME_FLAG),
             an_undetermined_hypothesis(some_incident_id)],
            Circumstances(service=SOME_SERVICE,
                          flag_changes=nothing_the_candidate_blames_moved),
            dated_by_the_alert=DONT_CARE_DATED_BY_THE_ALERT,
            minutes_since_the_onset=DONT_CARE_MINUTES
        )) \
        .then(_each_would_do([None, None]))


@pytest.mark.unit
def test_a_leak_would_be_restarted_though_the_flags_were_not_read() -> None:
    # Only the candidate that needs the unread record goes without an action, and the
    # walk goes on past it to the one that does not.
    some_incident_id = a_new_id()

    Scenario() \
        .given(
            nothing_read_of_the_flags := Circumstances(service=SOME_SERVICE, flag_changes=None)
        ) \
        .when(lambda: what_each_would_do(
            [a_candidate_blaming(some_incident_id, SOME_FLAG),
             a_leak_blamed_on(some_incident_id, "kuki heap")],
            nothing_read_of_the_flags,
            dated_by_the_alert=DONT_CARE_DATED_BY_THE_ALERT,
            minutes_since_the_onset=DONT_CARE_MINUTES
        )) \
        .then(all_of(_each_would_do([None, restarting(SOME_SERVICE)]),
                     _each_ends_the_trying([False, False])))


@pytest.mark.unit
def test_a_divergence_candidate_is_answered_by_discarding_the_keys_handed_in() -> None:
    # The one candidate whose answer cannot be derived from the candidate. An
    # entry in a store is addressed by a key, a key's format belongs to whoever
    # wrote the store, and so the only thing that can answer this is what the
    # evidence carried - which has to arrive here as an argument or not at all.
    some_incident_id = a_new_id()

    Scenario() \
        .given(the_keys_the_check_named := ["io-shop:summary:2026-09:shopper-4",
                                            "io-shop:summary:2026-09:shopper-9"]) \
        .when(lambda: what_each_would_do(
            [a_divergence_blamed_on(some_incident_id,
                                    "cached monthly totals disagree with the ledger")],
            Circumstances(service=SOME_SERVICE,
                          flag_changes=[_a_change_to(SOME_FLAG)],
                          stale_entry_keys=the_keys_the_check_named),
            dated_by_the_alert=DONT_CARE_DATED_BY_THE_ALERT,
            minutes_since_the_onset=DONT_CARE_MINUTES
        )) \
        .then(_each_would_do([discarding(SOME_SERVICE)]))


@pytest.mark.unit
def test_a_corruption_candidate_is_answered_by_the_deployment_recorded() -> None:
    # The other candidate whose answer is checked against a history. It names
    # the damage and not the change, so what is undone is the revision it
    # blamed, as the platform recorded it - and asked without the deploy
    # history, a corruption a revision caused would come back answered by
    # nothing, and the walk would pass over the one explanation it had.
    some_incident_id = a_new_id()

    Scenario() \
        .given(the_revision_that_went_out := [a_deployment()]) \
        .when(lambda: what_each_would_do(
            [a_corruption_blamed_on(some_incident_id, a_deployment().reference)],
            Circumstances(service=SOME_SERVICE,
                          flag_changes=[],
                          deployments=the_revision_that_went_out),
            dated_by_the_alert=DONT_CARE_DATED_BY_THE_ALERT,
            minutes_since_the_onset=DONT_CARE_MINUTES
        )) \
        .then(_each_would_do([rolling_back(SOME_SERVICE)]))


@pytest.mark.unit
@pytest.mark.parametrize(("deployments", "the_experiment"), [
    ([a_deployment()],
     Experiment(rolling_back(SOME_SERVICE), took_away=a_deployment().reference)),
    (None, None)
], ids=["with the deployments read", "with the deployments unread"])
def test_a_rollback_is_the_experiment_of_the_revision_it_would_take_away(
    deployments: list[ChangeEvent] | None,
    the_experiment: Experiment | None
) -> None:
    # Unread, the service would be rolled back all the same, and what is said of that
    # stands. Which rollback it would be nobody knows, so memory has none to compare.
    some_incident_id = a_new_id()

    Scenario() \
        .given(
            some_circumstances := Circumstances(service=SOME_SERVICE, flag_changes=[],
                                                deployments=deployments)
        ) \
        .when(lambda: what_each_would_do(
            [a_determined_hypothesis(some_incident_id,
                                     failure_mode=FailureMode.BAD_DEPLOYMENT)],
            some_circumstances,
            dated_by_the_alert=DONT_CARE_DATED_BY_THE_ALERT,
            minutes_since_the_onset=DONT_CARE_MINUTES
        )) \
        .then(all_of(_each_would_do([rolling_back(SOME_SERVICE)]),
                     _each_would_be_the_experiment([the_experiment])))


@pytest.mark.unit
def test_a_candidate_no_action_answers_is_no_experiment() -> None:
    # Beside one that is, so that the two are told apart by what answers each.
    some_incident_id = a_new_id()

    Scenario() \
        .given(the_flag_that_moved := [_a_change_to(SOME_FLAG)]) \
        .when(lambda: what_each_would_do(
            [a_candidate_blaming(some_incident_id, ANOTHER_FLAG),
             a_candidate_blaming(some_incident_id, SOME_FLAG)],
            Circumstances(service=SOME_SERVICE, flag_changes=the_flag_that_moved),
            dated_by_the_alert=DONT_CARE_DATED_BY_THE_ALERT,
            minutes_since_the_onset=DONT_CARE_MINUTES
        )) \
        .then(_each_would_be_the_experiment([
            None, Experiment(reverting(SOME_FLAG), switched_on=False)
        ]))


@pytest.mark.unit
@pytest.mark.parametrize("mode", [
    FailureMode.UPSTREAM_DEPENDENCY_FAILURE,
    FailureMode.MONITORING_CONFIGURATION_DRIFT
], ids=["upstream", "drift"])
@pytest.mark.parametrize("circumstances", [
    Circumstances(service=SOME_SERVICE, flag_changes=[]),
    Circumstances(service=SOME_SERVICE, flag_changes=None)
], ids=["a history that was read", "a history nobody could read"])
def test_a_mode_argus_takes_nothing_for_ends_the_trying(
    mode: FailureMode,
    circumstances: Circumstances
) -> None:
    # The gate stops at such a candidate instead of passing on, so whatever sits
    # behind it is never tried. Read off the diagnosis alone, which is why a flag
    # history nobody could read changes nothing about it.
    some_incident_id = a_new_id()

    Scenario() \
        .given(
            a_cause_with_no_mitigation := a_determined_hypothesis(some_incident_id,
                                                                  failure_mode=mode)
        ) \
        .when(lambda: what_each_would_do(
            [a_cause_with_no_mitigation],
            circumstances,
            dated_by_the_alert=DONT_CARE_DATED_BY_THE_ALERT,
            minutes_since_the_onset=DONT_CARE_MINUTES
        )) \
        .then(all_of(_each_would_do([None]),
                     _each_ends_the_trying([True])))


@pytest.mark.unit
def test_an_action_nothing_could_confirm_ends_the_trying() -> None:
    # The ending that has an action. The alert dated the incident and the
    # readings already cover it, so nothing would say whether the revert worked:
    # the gate recommends it to a person and tries nothing after it.
    some_incident_id = a_new_id()

    Scenario() \
        .given(the_flag_that_moved := [_a_change_to(SOME_FLAG)]) \
        .when(lambda: what_each_would_do(
            [a_candidate_blaming(some_incident_id, SOME_FLAG)],
            Circumstances(service=SOME_SERVICE, flag_changes=the_flag_that_moved),
            dated_by_the_alert=True,
            minutes_since_the_onset=MinutesSinceTheOnset.READ
        )) \
        .then(all_of(_each_would_do([reverting(SOME_FLAG)]),
                     _each_ends_the_trying([True])))


@pytest.mark.unit
def test_an_action_on_an_incident_whose_metrics_were_not_read_ends_the_trying() -> None:
    # Nobody knows whether the readings cover the incident, so nobody knows whether
    # the revert could be confirmed: the gate recommends it, as it does one nothing
    # could confirm, and an order putting a candidate behind it would remove that one.
    some_incident_id = a_new_id()

    Scenario() \
        .given(the_flag_that_moved := [_a_change_to(SOME_FLAG)]) \
        .when(lambda: what_each_would_do(
            [a_candidate_blaming(some_incident_id, SOME_FLAG)],
            Circumstances(service=SOME_SERVICE, flag_changes=the_flag_that_moved),
            dated_by_the_alert=True,
            minutes_since_the_onset=MinutesSinceTheOnset.NOT_READ
        )) \
        .then(all_of(_each_would_do([reverting(SOME_FLAG)]),
                     _each_ends_the_trying([True])))


@pytest.mark.unit
@pytest.mark.parametrize(("dated_by_the_alert", "minutes_since_the_onset"), [
    (False, MinutesSinceTheOnset.READ),
    (False, MinutesSinceTheOnset.NOT_READ),
    (True, MinutesSinceTheOnset.NONE_PUBLISHED)
], ids=["a series that departed", "a series that departed, the metrics not read since",
        "readings still to arrive"])
def test_an_action_something_could_confirm_does_not_end_the_trying(
    *,
    dated_by_the_alert: bool,
    minutes_since_the_onset: MinutesSinceTheOnset
) -> None:
    # Either is enough to judge the action by: a level that can be watched coming
    # back down, or a reading that is not there yet and will be.
    some_incident_id = a_new_id()

    Scenario() \
        .given(the_flag_that_moved := [_a_change_to(SOME_FLAG)]) \
        .when(lambda: what_each_would_do(
            [a_candidate_blaming(some_incident_id, SOME_FLAG)],
            Circumstances(service=SOME_SERVICE, flag_changes=the_flag_that_moved),
            dated_by_the_alert=dated_by_the_alert,
            minutes_since_the_onset=minutes_since_the_onset
        )) \
        .then(all_of(_each_would_do([reverting(SOME_FLAG)]),
                     _each_ends_the_trying([False])))


@pytest.mark.unit
def test_an_action_that_answers_for_itself_does_not_end_the_trying() -> None:
    # The incident whose flag revert nothing could confirm, and a discard, which
    # needs no series to confirm it: the store says how many of the entries it
    # was named are gone.
    some_incident_id = a_new_id()

    Scenario() \
        .given(the_keys_the_check_named := ["io-shop:summary:2026-09:shopper-4"]) \
        .when(lambda: what_each_would_do(
            [a_divergence_blamed_on(some_incident_id,
                                    "cached monthly totals disagree with the ledger")],
            Circumstances(service=SOME_SERVICE,
                          flag_changes=[],
                          stale_entry_keys=the_keys_the_check_named),
            dated_by_the_alert=True,
            minutes_since_the_onset=MinutesSinceTheOnset.READ
        )) \
        .then(all_of(_each_would_do([discarding(SOME_SERVICE)]),
                     _each_ends_the_trying([False])))


@pytest.mark.unit
def test_a_candidate_with_nothing_to_act_on_does_not_end_the_trying() -> None:
    # Having no action is not what ends it. A flag the provider never recorded
    # and a candidate that named no cause are gaps in the evidence, not a
    # decision to take nothing, and the walk goes on past both - on the very
    # incident where an action would have ended it.
    some_incident_id = a_new_id()

    Scenario() \
        .given(nothing_the_candidate_blames_moved := [_a_change_to(ANOTHER_FLAG)]) \
        .when(lambda: what_each_would_do(
            [a_candidate_blaming(some_incident_id, SOME_FLAG),
             an_undetermined_hypothesis(some_incident_id)],
            Circumstances(service=SOME_SERVICE,
                          flag_changes=nothing_the_candidate_blames_moved),
            dated_by_the_alert=True,
            minutes_since_the_onset=MinutesSinceTheOnset.READ
        )) \
        .then(all_of(_each_would_do([None, None]),
                     _each_ends_the_trying([False, False])))


@pytest.mark.unit
def test_a_change_several_deploys_carried_does_not_end_the_trying() -> None:
    # A reason of its own, and still a gap in what says which to undo rather than a
    # decision to take nothing: a candidate behind this one is worth its turn.
    some_incident_id = a_new_id()
    some_path = "src/io_shop/purchase_ledger.py"
    the_onset = datetime(2026, 9, 27, 9, 14, tzinfo=UTC)

    Scenario() \
        .given(
            two_deploys_of_one_file := [a_deployment(),
                                        a_deployment().model_copy(
                                            update={"reference": "b" * 40})]
        ) \
        .when(lambda: what_each_would_do(
            [a_corruption_blamed_on(some_incident_id, some_path)],
            Circumstances(
                service=SOME_SERVICE, flag_changes=[], deployments=two_deploys_of_one_file,
                deployment_changes={
                    deploy.reference: DeploymentChanges(
                        sides=[Side(files=[FileRead(path=some_path, status=FileStatus.MODIFIED)])],
                        lists_every_file=True)
                    for deploy in two_deploys_of_one_file
                },
                onset=the_onset),
            dated_by_the_alert=True,
            minutes_since_the_onset=MinutesSinceTheOnset.READ
        )) \
        .then(all_of(_each_would_do([None]),
                     _each_ends_the_trying([False])))


@pytest.mark.unit
def test_the_circumstances_carry_the_alerts_addresses_beside_the_rounds_histories() -> None:
    # Everything an action can be worked out from, gathered once. The service and
    # the keys are the alert's, because those are addresses and only the alert
    # carries them; the histories are what the round read.
    some_keys = ("io-shop:summary:2026-09:shopper-4",)
    some_flag_changes = [_a_change_to(SOME_FLAG)]
    some_deployments = [a_deployment()]

    Scenario() \
        .given(
            an_alert_naming_entries := Alert(
                service=SOME_SERVICE,
                alert_name=DONT_CARE_ALERT_NAME,
                stale_entry_keys=some_keys,
                stale_entries_found=len(some_keys)
            )
        ) \
        .when(lambda: the_circumstances(
            an_alert_naming_entries, some_flag_changes, some_deployments, None,
            deployment_changes={}, onset=None,
            minutes_since_the_onset=MinutesSinceTheOnset.READ, dependencies=[]
        )) \
        .then(_the_circumstances_carry(
            service=SOME_SERVICE,
            flag_changes=some_flag_changes,
            stale_entry_keys=some_keys,
            deployments=some_deployments
        ))


@pytest.mark.unit
def test_a_flag_history_nobody_could_read_is_carried_as_none() -> None:
    # Beside what was read, which stands. Carried as empty it would say that no flag
    # moved, and a candidate blaming one would be told the record lacks its change.
    some_deployments = [a_deployment()]

    Scenario() \
        .given(
            an_alert := Alert(service=SOME_SERVICE, alert_name=DONT_CARE_ALERT_NAME)
        ) \
        .when(lambda: the_circumstances(
            an_alert, None, some_deployments, None, deployment_changes={}, onset=None,
            minutes_since_the_onset=MinutesSinceTheOnset.READ, dependencies=[]
        )) \
        .then(_the_circumstances_carry(
            service=SOME_SERVICE,
            flag_changes=None,
            stale_entry_keys=(),
            deployments=some_deployments
        ))


@pytest.mark.unit
def test_an_alert_naming_no_entries_carries_none_and_an_unread_platform_is_said_unread() -> None:
    # Both arrive as `None` and they are not the same thing. An alert that mentions no
    # cache says nothing about entries, and a platform nobody could read may have
    # deployed what a candidate blames.
    Scenario() \
        .given(
            an_alert_naming_no_entries := Alert(service=SOME_SERVICE,
                                                alert_name=DONT_CARE_ALERT_NAME)
        ) \
        .when(lambda: the_circumstances(
            an_alert_naming_no_entries, [], None, None, deployment_changes={}, onset=None,
            minutes_since_the_onset=MinutesSinceTheOnset.READ, dependencies=[]
        )) \
        .then(_the_circumstances_carry(
            service=SOME_SERVICE,
            flag_changes=[],
            stale_entry_keys=(),
            deployments=None
        ))


@pytest.mark.unit
def test_the_circumstances_carry_the_placement_the_round_recorded() -> None:
    # The one piece of evidence an action is worked out from that neither
    # history holds: a replica moved onto another card with nothing deployed.
    # Carried as the round recorded it, onset and all, because which card to pin
    # to is decided from which pods started at that onset.
    Scenario() \
        .given(
            the_placement_recorded := a_placement()
        ) \
        .when(lambda: the_circumstances(
            Alert(service=SOME_SERVICE, alert_name=DONT_CARE_ALERT_NAME),
            [],
            None,
            the_placement_recorded,
            deployment_changes={},
            onset=None,
            minutes_since_the_onset=MinutesSinceTheOnset.READ, dependencies=[]
        )) \
        .then(_the_circumstances_hold_the_placement(the_placement_recorded))


@pytest.mark.unit
def test_the_circumstances_carry_the_diffs_read_and_when_the_incident_began() -> None:
    # What the deploy that carried a blamed file is found by: the diffs the
    # investigation read, and the minute a change has to come by to have begun
    # the incident.
    some_path = "src/io_shop/purchase_ledger.py"
    some_status = FileStatus.MODIFIED
    what_was_read = {SOME_REVISION: DeploymentChanges(
        sides=[Side(files=[FileRead(path=some_path, status=some_status)])],
        lists_every_file=True)}

    Scenario() \
        .given(
            the_onset := EstablishedOnset(minute=datetime(2026, 9, 10, 9, 12, tzinfo=UTC),
                                          how_known=HowTheMinuteIsKnown.MEASURED)
        ) \
        .when(lambda: the_circumstances(
            Alert(service=SOME_SERVICE, alert_name=DONT_CARE_ALERT_NAME), [], None, None,
            deployment_changes=what_was_read, onset=the_onset,
            minutes_since_the_onset=MinutesSinceTheOnset.READ, dependencies=[]
        )) \
        .then(_the_circumstances_hold(what_was_read, datetime(2026, 9, 10, 9, 12, tzinfo=UTC)))


@pytest.mark.unit
def test_the_circumstances_carry_what_the_register_lists() -> None:
    # What a dependency the investigation blamed is addressed from.
    what_it_lists = [ServiceDependency(name="io-pricing", purpose="dont care",
                                       host="pricing.io-internal.svc", owner="dont-care-team",
                                       ownership=Ownership.INTERNAL)]

    Scenario() \
        .given(what_it_lists) \
        .when(lambda: the_circumstances(
            Alert(service=SOME_SERVICE, alert_name=DONT_CARE_ALERT_NAME), [], None, None,
            deployment_changes={}, onset=None,
            minutes_since_the_onset=MinutesSinceTheOnset.READ, dependencies=what_it_lists
        ).dependencies) \
        .then(the_answer_was(what_it_lists))


@pytest.mark.unit
def test_a_placement_nobody_could_read_is_carried_as_none() -> None:
    # Never as empty, for the histories' reason. An empty placement says the
    # service runs on no pod, and a strategy deciding from it finds no replica
    # that moved - which is an outage read as an all-clear.
    Scenario() \
        .given(
            dont_care_alert := Alert(service=SOME_SERVICE,
                                     alert_name=DONT_CARE_ALERT_NAME)
        ) \
        .when(lambda: the_circumstances(
            dont_care_alert, [], None, None, deployment_changes={}, onset=None,
            minutes_since_the_onset=MinutesSinceTheOnset.READ, dependencies=[]
        )) \
        .then(_the_circumstances_hold_the_placement(None))


@pytest.mark.unit
@pytest.mark.parametrize(("minutes", "they_stop"), [
    (MinutesSinceTheOnset.NONE_PUBLISHED, True),
    (MinutesSinceTheOnset.READ, False),
    (MinutesSinceTheOnset.NOT_READ, False)
], ids=["none-published", "read", "not-read"])
def test_the_circumstances_say_whether_the_readings_stop_at_the_onset(
        *, minutes: MinutesSinceTheOnset, they_stop: bool) -> None:
    # What tells the incident's first minute from the last reading before it. Metrics
    # nobody could read say nothing of where the readings stop.
    Scenario() \
        .given(
            the_onset := EstablishedOnset(minute=datetime(2026, 9, 10, 9, 12, tzinfo=UTC),
                                          how_known=HowTheMinuteIsKnown.STATED_BY_THE_ALERT)
        ) \
        .when(lambda: the_circumstances(
            Alert(service=SOME_SERVICE, alert_name=DONT_CARE_ALERT_NAME), [], None, None,
            deployment_changes={}, onset=the_onset, minutes_since_the_onset=minutes,
            dependencies=[]
        ).readings_stop_at_the_onset) \
        .then(the_answer_was(they_stop))


def _the_circumstances_hold(deployment_changes: dict[str, DeploymentChanges],
                            onset: datetime | None) -> Assertion[Circumstances]:
    def assertion(built: Circumstances) -> bool:
        if (built.deployment_changes, built.onset) != (deployment_changes, onset):
            raise AssertionError(
                f"Expected the circumstances to hold what each deployment changed, "
                f"{deployment_changes!r}, and the onset [{onset}], and they hold "
                f"{built.deployment_changes!r} and [{built.onset}]."
            )

        return True

    return assertion


def _the_circumstances_hold_the_placement(
    expected: RecordedPlacement | None
) -> Assertion[Circumstances]:
    def assertion(built: Circumstances) -> bool:
        if built.placement != expected:
            raise AssertionError(
                f"Expected the circumstances to hold the placement {expected!r}, "
                f"got {built.placement!r}."
            )

        return True

    return assertion


def _a_change_to(flag: str) -> FlagChange:
    """One change the provider recorded, switching a flag on."""
    return FlagChange(flag=flag, enabled=True, occurred_at=parse_iso(DONT_CARE_MOMENT))


def _a_candidate_answered_by(candidate: Hypothesis,
                             identity: ActionIdentity | None) -> WhatWouldBeTried:
    """One candidate, beside the action the walk would take about it. Which experiment
    that is is memory's to compare, and no case built on this asks memory anything."""
    return WhatWouldBeTried(candidate=candidate, identity=identity, experiment=None,
                            ends_the_trying=False)


def _answered_by_a_flag_each(candidates: list[Hypothesis]) -> list[WhatWouldBeTried]:
    """Candidates whose actions are all distinct, for a case about neither.

    Each is answered by reverting a flag named after where it sits, so no
    two of them collide and nothing is skipped for a reason the case is not
    about.
    """
    return [
        _a_candidate_answered_by(candidate, reverting(f"some-flag-{index}"))
        for index, candidate in enumerate(candidates)
    ]


def _an_attempt_to(identity: ActionIdentity) -> Attempt:
    """A mitigation this incident already took, and saw refuted.

    Everything but the identity is arbitrary: only the identity is read here,
    and an attempt exists on the list at all only because it failed.
    """
    return Attempt(identity=identity, enabled=False, occurred_at=DONT_CARE_MOMENT)


def _each_would_do(expected: list[ActionIdentity | None]
                   ) -> Assertion[list[WhatWouldBeTried]]:
    def assertion(answered: list[WhatWouldBeTried]) -> bool:
        identities = [entry.identity for entry in answered]

        if identities != expected:
            raise AssertionError(f"Expected {expected}, got {identities}")

        return True

    return assertion


def _each_would_be_the_experiment(expected: list[Experiment | None]
                                  ) -> Assertion[list[WhatWouldBeTried]]:
    def assertion(answered: list[WhatWouldBeTried]) -> bool:
        experiments = [entry.experiment for entry in answered]

        if experiments != expected:
            raise AssertionError(
                f"Expected the experiment each candidate would be to be {expected}, "
                f"got {experiments}."
            )

        return True

    return assertion


def _each_ends_the_trying(expected: list[bool]) -> Assertion[list[WhatWouldBeTried]]:
    def assertion(answered: list[WhatWouldBeTried]) -> bool:
        endings = [entry.ends_the_trying for entry in answered]

        if endings != expected:
            raise AssertionError(
                f"Expected whether each candidate ends the trying to be {expected}, "
                f"got {endings}."
            )

        return True

    return assertion


def _the_circumstances_carry(service: str,
                             flag_changes: list[FlagChange] | None,
                             stale_entry_keys: tuple[str, ...],
                             deployments: list[ChangeEvent] | None
                             ) -> Assertion[Circumstances]:
    """Every field compared, and every one that differs reported.

    A history is compared as a list, or as the `None` that says nobody could read
    it: what is asserted is which items arrive in which order, not which kind of
    sequence happens to hold them.
    """
    def assertion(built: Circumstances) -> bool:
        wrong = [
            f"{name} expected {expected}, got {got}"
            for name, expected, got in (
                ("service", service, built.service),
                ("flag_changes", flag_changes, _as_a_list(built.flag_changes)),
                ("stale_entry_keys", list(stale_entry_keys),
                 list(built.stale_entry_keys)),
                ("deployments", deployments, _as_a_list(built.deployments))
            )
            if expected != got
        ]

        if wrong:
            raise AssertionError(
                f"The circumstances do not carry what they were built from: "
                f"{'; '.join(wrong)}."
            )

        return True

    return assertion


def _as_a_list[T](history: Sequence[T] | None) -> list[T] | None:
    return None if history is None else list(history)


def _the_candidate_taken_up_is(expected: Hypothesis) -> Assertion[Chosen]:
    def assertion(chosen: Chosen) -> bool:
        if chosen is None:
            raise AssertionError(
                f"Expected the candidate {expected.summary!r} blaming "
                f"{expected.subject!r}, nothing was worth trying."
            )

        _, candidate = chosen

        if candidate != expected:
            raise AssertionError(
                f"Expected the candidate blaming {expected.subject!r}, "
                f"got the one blaming {candidate.subject!r}"
            )

        return True

    return assertion


def _it_sits_at(expected: int) -> Assertion[Chosen]:
    """Where on the list the candidate came from.

    Asserted beside the candidate itself rather than instead of it: the index is
    what the walk carries forward, so a right answer returned with the wrong
    index sends the next round back over ground it has covered.
    """
    def assertion(chosen: Chosen) -> bool:
        if chosen is None:
            raise AssertionError(f"Expected a candidate at {expected}, got none at all.")

        index, _ = chosen

        if index != expected:
            raise AssertionError(f"Expected the candidate at {expected}, got {index}")

        return True

    return assertion


def _nothing_is_worth_trying() -> Assertion[Chosen]:
    def assertion(chosen: Chosen) -> bool:
        if chosen is not None:
            _, candidate = chosen
            raise AssertionError(
                "Expected a spent list, got the candidate blaming "
                f"{candidate.subject!r}"
            )

        return True

    return assertion


def _answered_by_a_rollback_each(applications: list[str],
                                 incident_id: str) -> list[WhatWouldBeTried]:
    """Candidates every one of which acts through the deployment platform.

    For the case about a list with nothing left on a reachable platform. Distinct
    applications, so that nothing is passed over for having been tried - the only
    reason anything is skipped here is the platform.
    """
    return [
        _a_candidate_answered_by(
            a_candidate_blaming(incident_id, service), rolling_back(service)
        )
        for service in applications
    ]

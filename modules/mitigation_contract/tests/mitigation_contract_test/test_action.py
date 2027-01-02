"""The values an action is known by, the outcomes it can come back with, and what
putting one back answers.

Three subjects, each about a shape a reader downstream has to be able to trust.

What an action *is*, for the purpose of asking whether it has been done before:
the kind and the thing it was done to, together. Asked at two timescales - the
gate asks it within one incident, memory asks it across incidents - and those
were two comparisons over loose strings until they were one type. Loose strings
is how memory came to compare half the pair the gate compares whole, and how a
model's prose about a symptom came to be stored where the name of a service
belonged (spec §11.2, §13).

And the spelling of an outcome no `Verdict` knows (spec §7.3, §13). `Verdict` is
a `StrEnum` and `UnreadVerdict` is a `str`, which is what lets the dashboard and
the postmortem interpolate either and show what the column holds. It is also why
one of them must not be able to hold the other's spelling:
`UnreadVerdict("confirmed")` would compare equal to `Verdict.CONFIRMED` and fail
every `isinstance` narrowing decided against it - read as a verdict where an
outcome is displayed, and absent where one is judged.

Nothing on the read path can make one, since a spelling a verdict has becomes
that verdict. A builder can, which is where this sort of value gets born and is
the whole of the defect `subject` was: a shape production cannot produce, green
in a test. So the type refuses it.

What an outcome says of itself: whether its action was judged and whether it was
performed, neither left out and never the first without the second.

And the half of a put-back that is its kind's own - the revision, the count, the
floor, the card - which every answer gives under one name beside its own, so that
a reader need not know which kind it was.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Final, get_args

import pytest
from argus_testkit import (
    Assertion,
    Scenario,
    all_of,
    an_error_was_raised,
    attempting,
    the_answer_was,
)
from argus_testkit.assertions import the_error_mentioned
from mitigation_contract import (
    CACHE,
    DEPLOYMENT_PLATFORM,
    DISCARD_CACHE_ENTRIES,
    FLAG_PROVIDER,
    PIN_AUTOSCALER,
    PIN_TO_ACCELERATOR,
    RESTART_SERVICE,
    REVERT_FEATURE_FLAG,
    ROLL_BACK_DEPLOYMENT,
    SCALE_OUT,
    THE_CHANGE_KINDS,
    AcceleratorPinRestored,
    ActionIdentity,
    ActionKind,
    ActionType,
    AutoscalingRestored,
    CapacityRestored,
    DeploymentRestored,
    DiscardCacheEntries,
    FlagUndo,
    Leaves,
    Outcome,
    PinToAccelerator,
    PlatformChangeKind,
    PutBack,
    RestartService,
    RevertFeatureFlag,
    RollBackDeployment,
    ScaleOut,
    UnreadVerdict,
    Verdict,
    changes_something_persistent,
    leaves_something_to_put_back,
    the_actions_through,
    the_identity_of,
    the_identity_recorded,
    the_kind,
)
from pydantic import ValidationError

SOME_SPELLING_NO_VERDICT_HAS = "dissolved"
A_SPELLING_A_VERDICT_HAS = Verdict.CONFIRMED.value
SOME_OTHER_SERVICE = "io-shop"
SOME_SERVICE = "kuki-service"
DONT_CARE_FLAG = "dont-care-flag"
SOME_ACCELERATOR = "Tesla-V100-SXM2-16GB"

# Written out rather than read off each answer's fields, so that one whose own
# half answered for the platform's reconciliation does not agree with itself.
THE_HALF_THAT_IS_ITS_OWN: Final[Mapping[object, str]] = {
    DeploymentRestored: "revision_put_back",
    CapacityRestored: "count_put_back",
    AutoscalingRestored: "floor_put_back",
    AcceleratorPinRestored: "pin_put_back"
}
EVERY_ANSWER_TO_A_PUT_BACK: Final[list[Any]] = [
    kind.answer for kind in THE_CHANGE_KINDS if isinstance(kind, PlatformChangeKind)
]


@pytest.mark.unit
def test_the_identity_of_a_flag_revert_is_its_kind_and_its_flag() -> None:
    some_flag = "kuki-flag"

    Scenario() \
        .given(
            a_flag_revert := _a_revert_of(some_flag)
        ) \
        .when(lambda: the_identity_of(a_flag_revert)) \
        .then(_it_identifies(REVERT_FEATURE_FLAG, some_flag))


@pytest.mark.unit
def test_the_identity_of_a_restart_is_its_kind_and_its_service() -> None:
    some_service = "kuki-service"

    Scenario() \
        .given(
            a_restart := RestartService(service=some_service)
        ) \
        .when(lambda: the_identity_of(a_restart)) \
        .then(_it_identifies(RESTART_SERVICE, some_service))


@pytest.mark.unit
def test_the_same_thing_done_twice_is_the_same_identity() -> None:
    # What both askers are actually asking. Equality is the whole mechanism -
    # the gate counts how many of an incident's attempts match, and memory looks
    # a candidate up among the identities earlier incidents refuted.
    some_flag = "kuki-flag"

    Scenario() \
        .given(
            two_reverts_of_one_flag := (_a_revert_of(some_flag), _a_revert_of(some_flag))
        ) \
        .when(lambda: [the_identity_of(action) for action in two_reverts_of_one_flag]) \
        .then(_they_are_the_same_identity())


@pytest.mark.unit
def test_two_kinds_of_action_on_one_name_are_different_identities() -> None:
    # A service restarted and a flag reverted are different experiments that
    # happen to share a name in the record. An identity that was the subject
    # alone would let a refuted restart demote a flag revert, and pass one over for
    # the other.
    some_name_both_could_carry = "checkout"

    Scenario() \
        .given(
            a_revert_and_a_restart := (
                _a_revert_of(some_name_both_could_carry),
                RestartService(service=some_name_both_could_carry)
            )
        ) \
        .when(lambda: [the_identity_of(action) for action in a_revert_and_a_restart]) \
        .then(_they_are_different_identities())


@pytest.mark.unit
def test_an_identity_can_be_looked_up_among_others() -> None:
    # Both askers hold a collection of them and ask whether one is in it, so the
    # value has to be hashable. A mutable model would be a runtime error at the
    # one call site that matters and nowhere else.
    some_flag = "kuki-flag"

    Scenario() \
        .given(
            an_identity := the_identity_of(_a_revert_of(some_flag))
        ) \
        .when(lambda: {an_identity: "what came of it"}) \
        .then(_it_is_found_under(the_identity_of(_a_revert_of(some_flag))))


@pytest.mark.unit
def test_an_identity_can_be_read_back_off_a_stored_row() -> None:
    # The other way one is built, and the one that starts from text. A row's
    # kind is a column, so what comes back out of the table is a `str` - and
    # the record long-term memory compares was written from exactly that.
    some_service = "kuki-service"

    Scenario() \
        .given(what_the_row_holds := (RESTART_SERVICE, some_service)) \
        .when(lambda: the_identity_recorded(*what_the_row_holds)) \
        .then(_the_row_identifies(RESTART_SERVICE, some_service))


@pytest.mark.unit
def test_a_row_of_a_kind_this_version_cannot_read_identifies_nothing() -> None:
    # An incident old enough can hand back a kind some version since removed.
    # The row is history and still has to come out of the table, so it is
    # passed over rather than refused - nothing later could match it anyway,
    # because matching it means proposing an action of a kind this Argus no
    # longer has. Refusing it instead would fail the close of an incident
    # somebody is already reading.
    a_kind_nobody_has_any_more = "adjust-the-thermostat"

    Scenario() \
        .given(what_the_row_holds := (a_kind_nobody_has_any_more, "kuki-service")) \
        .when(lambda: the_identity_recorded(*what_the_row_holds)) \
        .then(_the_row_cannot_be_identified())


@pytest.mark.unit
def test_an_outcome_no_verdict_spells_keeps_the_spelling_it_was_read_with() -> None:
    # The raw text, because every destination that shows an outcome shows this
    # one too. A third state that dropped what it could not read would tell an
    # operator less than the column already holds, and leave an escalation
    # unable to say what stopped it.
    Scenario() \
        .given(
            SOME_SPELLING_NO_VERDICT_HAS
        ) \
        .when(
            lambda: UnreadVerdict(SOME_SPELLING_NO_VERDICT_HAS)
        ) \
        .then(all_of(
            _it_is_spelled(SOME_SPELLING_NO_VERDICT_HAS),
            _it_is_no_verdict()
        ))


@pytest.mark.unit
def test_an_outcome_a_verdict_does_spell_is_refused() -> None:
    Scenario() \
        .given(
            A_SPELLING_A_VERDICT_HAS
        ) \
        .when(
            attempting(lambda: UnreadVerdict(A_SPELLING_A_VERDICT_HAS))
        ) \
        .then(all_of(
            an_error_was_raised(ValueError),
            _it_complains_about(A_SPELLING_A_VERDICT_HAS)
        ))


@pytest.mark.unit
@pytest.mark.parametrize("unsaid", ["judged", "performed", "undo_descriptor",
                                    "left_behind_known", "undone", "reconciliation_put_back"])
def test_an_outcome_leaving_out_what_its_attempt_has_to_say_is_refused(unsaid: str) -> None:
    # Left out, each would have to be guessed. A guess that it was judged marks a
    # cause nobody tested as tested - which long-term memory then learns as one
    # ruled out - and a guess of no way back loses a change somebody has to undo.
    everything_but_it = {fact: said for fact, said in _an_outcome_s_facts().items()
                         if fact != unsaid}

    Scenario() \
        .given(everything_but_it) \
        .when(attempting(lambda: Outcome.model_validate(everything_but_it))) \
        .then(all_of(an_error_was_raised(ValidationError), the_error_mentioned(unsaid)))


@pytest.mark.unit
def test_an_outcome_judged_of_an_action_never_performed_is_refused() -> None:
    # Nothing was changed, so there was nothing to judge.
    judged_and_never_performed = _an_outcome_s_facts(judged=True, performed=False)

    Scenario() \
        .given(judged_and_never_performed) \
        .when(attempting(lambda: Outcome.model_validate(judged_and_never_performed))) \
        .then(an_error_was_raised(ValidationError))


@pytest.mark.unit
@pytest.mark.parametrize(("judged", "performed"), [(True, True), (False, True), (False, False)],
                         ids=["judged", "performed-and-not-judged", "never-performed"])
def test_an_outcome_says_whether_it_was_judged_and_performed_as_it_was_told(
        *, judged: bool, performed: bool) -> None:
    Scenario() \
        .given(told := _an_outcome_s_facts(judged=judged, performed=performed)) \
        .when(lambda: Outcome.model_validate(told)) \
        .then(_it_says(judged=judged, performed=performed))


@pytest.mark.unit
def test_the_identity_of_a_rollback_is_its_kind_and_its_application() -> None:
    Scenario() \
        .given(
            a_rollback := _a_rollback_of(SOME_OTHER_SERVICE)
        ) \
        .when(lambda: the_identity_of(a_rollback)) \
        .then(_it_identifies(ROLL_BACK_DEPLOYMENT, SOME_OTHER_SERVICE))


@pytest.mark.unit
def test_a_rollback_and_a_restart_on_one_name_are_different_identities() -> None:
    # Both act on the same deployment and they are not the same evidence: a
    # restart that did not help says nothing about whether the configuration
    # is wrong, and the gate counts them separately for that reason.
    Scenario() \
        .given([
            _a_rollback_of(SOME_OTHER_SERVICE),
            RestartService(service=SOME_OTHER_SERVICE)
        ]) \
        .when(lambda: [
            the_identity_of(_a_rollback_of(SOME_OTHER_SERVICE)),
            the_identity_of(RestartService(service=SOME_OTHER_SERVICE))
        ]) \
        .then(_they_are_different_identities())


@pytest.mark.unit
def test_a_rollback_has_no_direction_to_report() -> None:
    # A flag is set on or off and which of those happened is half the
    # sentence. A rollback has one thing it does, and reporting it as having
    # moved something to `true` would be a field invented to keep a shape.
    Scenario() \
        .given(
            a_rollback := _a_rollback_of(SOME_OTHER_SERVICE)
        ) \
        .when(lambda: a_rollback.direction) \
        .then(_it_has_no_direction())


@pytest.mark.unit
def test_a_rollback_leaves_something_a_withdrawal_has_to_put_back() -> None:
    # Unlike a restart. The row's own column is what tells a descriptor that
    # is missing from a kind that leaves nothing behind - which is fine - from
    # one missing on a kind that does, which is a change nobody accounted for.
    Scenario() \
        .given(ROLL_BACK_DEPLOYMENT) \
        .when(lambda: leaves_something_to_put_back(ROLL_BACK_DEPLOYMENT)) \
        .then(_it_leaves_something_to_put_back(expected=True))


@pytest.mark.unit
def test_a_restart_leaves_nothing_to_put_back() -> None:
    Scenario() \
        .given(RESTART_SERVICE) \
        .when(lambda: leaves_something_to_put_back(RESTART_SERVICE)) \
        .then(_it_leaves_something_to_put_back(expected=False))


@pytest.mark.unit
def test_the_identity_of_a_scale_out_is_its_kind_and_its_application() -> None:
    Scenario() \
        .given(
            a_scale_out := _a_scale_out_of(SOME_OTHER_SERVICE)
        ) \
        .when(lambda: the_identity_of(a_scale_out)) \
        .then(_it_identifies(SCALE_OUT, SOME_OTHER_SERVICE))


@pytest.mark.unit
def test_a_scale_out_carries_the_application_and_no_count() -> None:
    # The count it replaces is live state only the write tier can read, so an
    # action naming an absolute figure would be asserting what the deployment is
    # running now - a fact nothing that proposes one has in front of it.
    Scenario() \
        .given(
            a_scale_out := _a_scale_out_of(SOME_OTHER_SERVICE)
        ) \
        .when(lambda: set(a_scale_out.model_dump())) \
        .then(_it_carries_no_replica_count())


@pytest.mark.unit
def test_a_scale_out_and_a_rollback_on_one_name_are_different_identities() -> None:
    # Both act on the same deployment and neither is evidence about the other: a
    # rollback that did not help says nothing about whether the shop is too small
    # for its traffic, and the gate counts them separately for that reason.
    Scenario() \
        .given([
            _a_scale_out_of(SOME_OTHER_SERVICE),
            _a_rollback_of(SOME_OTHER_SERVICE)
        ]) \
        .when(lambda: [
            the_identity_of(_a_scale_out_of(SOME_OTHER_SERVICE)),
            the_identity_of(_a_rollback_of(SOME_OTHER_SERVICE))
        ]) \
        .then(_they_are_different_identities())


@pytest.mark.unit
def test_a_scale_out_has_no_direction_to_report() -> None:
    Scenario() \
        .given(
            a_scale_out := _a_scale_out_of(SOME_OTHER_SERVICE)
        ) \
        .when(lambda: a_scale_out.direction) \
        .then(_it_has_no_direction())


@pytest.mark.unit
def test_a_scale_out_leaves_something_a_withdrawal_has_to_put_back() -> None:
    # Two things, in fact - the count and the platform's own reconciliation - and
    # the kind is what says a row with no descriptor against it is a change
    # nobody accounted for.
    Scenario() \
        .given(SCALE_OUT) \
        .when(lambda: leaves_something_to_put_back(SCALE_OUT)) \
        .then(_it_leaves_something_to_put_back(expected=True))


@pytest.mark.unit
def test_the_five_actions_that_reach_the_estate_through_the_deploy_platform_share_it() -> None:
    # The fact the walk narrows itself on. A platform that is not answering has
    # taken all five away at once, which is a different thing from one action
    # failing - and it is only knowable in advance because the kind says which
    # platform it would act through, without the action having been tried.
    Scenario() \
        .given([
            RESTART_SERVICE, ROLL_BACK_DEPLOYMENT, SCALE_OUT, PIN_AUTOSCALER,
            PIN_TO_ACCELERATOR
        ]) \
        .when(lambda: [
            the_kind(RESTART_SERVICE).platform,
            the_kind(ROLL_BACK_DEPLOYMENT).platform,
            the_kind(SCALE_OUT).platform,
            the_kind(PIN_AUTOSCALER).platform,
            the_kind(PIN_TO_ACCELERATOR).platform
        ]) \
        .then(_they_all_act_through(DEPLOYMENT_PLATFORM))


@pytest.mark.unit
def test_a_flag_revert_acts_through_something_else() -> None:
    # The half that makes the test above worth having. If every kind named one
    # platform, a platform that went down would take the whole declared set with
    # it and there would be nothing to narrow to - so what this holds is that
    # one action survives it.
    Scenario() \
        .given(REVERT_FEATURE_FLAG) \
        .when(lambda: the_kind(REVERT_FEATURE_FLAG).platform) \
        .then(all_of(
            _it_acts_through(FLAG_PROVIDER),
            _it_does_not_act_through(DEPLOYMENT_PLATFORM)
        ))


@pytest.mark.unit
def test_the_deployment_platform_carries_five_of_the_seven_actions() -> None:
    # What an escalation and a narrated line both have to say: not that a
    # platform is down, but what it took away. A reader told only the platform's
    # name has to go and look up which of Argus's actions went with it, which is
    # the thing saying it at all exists to prevent.
    Scenario() \
        .given(DEPLOYMENT_PLATFORM) \
        .when(lambda: the_actions_through(DEPLOYMENT_PLATFORM)) \
        .then(_they_are([
            RESTART_SERVICE, ROLL_BACK_DEPLOYMENT, SCALE_OUT, PIN_AUTOSCALER,
            PIN_TO_ACCELERATOR
        ]))


@pytest.mark.unit
def test_the_flag_provider_carries_the_one_action_that_survives_it() -> None:
    # The half that makes the other worth having. Five and one, so a walk that
    # loses the deployment platform still has somewhere to go - and a reader of
    # the escalation can see that what is left is the flag revert rather than
    # nothing.
    Scenario() \
        .given(FLAG_PROVIDER) \
        .when(lambda: the_actions_through(FLAG_PROVIDER)) \
        .then(_they_are([REVERT_FEATURE_FLAG]))


@pytest.mark.unit
def test_every_kind_is_accounted_for_by_one_of_the_three_platforms() -> None:
    # The claim that keeps the lists above from drifting apart as kinds are
    # added. A further mitigation appearing in none of them would be an action
    # nothing says is unavailable when its platform goes down, and nothing here
    # would fail - the lists would simply be quietly incomplete.
    #
    # Three rather than two since the cache arrived, and the sum is what is
    # asserted rather than each list's length: what matters is that no kind is
    # unaccounted for, not how they happen to be distributed today.
    Scenario() \
        .given([DEPLOYMENT_PLATFORM, FLAG_PROVIDER, CACHE]) \
        .when(lambda: sorted(
            the_actions_through(DEPLOYMENT_PLATFORM)
            + the_actions_through(FLAG_PROVIDER)
            + the_actions_through(CACHE)
        )) \
        .then(_they_are(sorted([
            REVERT_FEATURE_FLAG, RESTART_SERVICE, ROLL_BACK_DEPLOYMENT,
            SCALE_OUT, PIN_AUTOSCALER, DISCARD_CACHE_ENTRIES, PIN_TO_ACCELERATOR
        ])))


@pytest.mark.unit
def test_the_identity_of_a_discard_is_its_kind_and_its_service() -> None:
    # The keys are deliberately not part of it. Identity answers whether this
    # has been done before, and the entries a check finds stale differ between
    # one run and the next - so an identity carrying them would make every
    # attempt a new one, and nothing would stop Argus discarding over and over.
    Scenario() \
        .given(
            a_discard := _a_discard_of(SOME_OTHER_SERVICE)
        ) \
        .when(lambda: the_identity_of(a_discard)) \
        .then(_it_identifies(DISCARD_CACHE_ENTRIES, SOME_OTHER_SERVICE))


@pytest.mark.unit
def test_a_discard_naming_no_entries_is_refused() -> None:
    # An action that would reach the cache and remove nothing. Refused here
    # rather than tolerated, because its count would come back zero and a zero
    # is indistinguishable from entries somebody else had already discarded -
    # so the attempt would be confirmed by a receipt saying nothing happened.
    Scenario() \
        .given(SOME_OTHER_SERVICE) \
        .when(
            attempting(
                lambda: DiscardCacheEntries(service=SOME_OTHER_SERVICE, keys=())
            )
        ) \
        .then(an_error_was_raised(ValidationError))


@pytest.mark.unit
def test_a_discard_leaves_nothing_to_put_back() -> None:
    # Like a restart and unlike those that restore something. Nothing was
    # lost: the entries were a copy of records that never moved, and whatever
    # reads one next works it out again. An undo descriptor here would promise
    # to write the stale figures back, which is a promise to recreate the
    # incident.
    Scenario() \
        .given(DISCARD_CACHE_ENTRIES) \
        .when(lambda: leaves_something_to_put_back(DISCARD_CACHE_ENTRIES)) \
        .then(_it_leaves_something_to_put_back(expected=False))


@pytest.mark.unit
def test_a_discard_reaches_the_estate_through_neither_platform_above() -> None:
    # The first action that is not a call to a control plane. No control plane
    # offers this one: a platform's built-in actions reach a workload's
    # lifecycle and its size, and none of them reaches what a cache holds.
    #
    # Which is why it needs a platform of its own rather than being filed under
    # the deployment platform for tidiness. A walk that loses the platform
    # passes over every candidate on it, and a discard filed there would be
    # abandoned over an outage that never touched the cache it acts on.
    Scenario() \
        .given(DISCARD_CACHE_ENTRIES) \
        .when(lambda: the_kind(DISCARD_CACHE_ENTRIES).platform) \
        .then(all_of(
            _it_acts_through(CACHE),
            _it_does_not_act_through(DEPLOYMENT_PLATFORM)
        ))


@pytest.mark.unit
def test_a_discard_has_no_direction_to_report() -> None:
    # Like a restart, a rollback and a scale-out, and unlike the flag revert.
    # There is one thing a discard does - the entries are gone - and no second
    # state it could have been moved to instead. A direction invented here would
    # be a field kept to preserve a shape, and it would be read out in the line
    # the incident is narrated as.
    Scenario() \
        .given(
            a_discard := _a_discard_of(SOME_OTHER_SERVICE)
        ) \
        .when(lambda: a_discard.direction) \
        .then(_it_has_no_direction())


@pytest.mark.unit
def test_only_the_discard_answers_with_what_it_changed() -> None:
    # What separates the one action that can be confirmed by its own answer from
    # the six that cannot. A discard returns how many entries it removed, which
    # is the store stating they are gone; the others answer that a request was
    # accepted, and what happened next has to be watched for.
    #
    # Asserted over all seven rather than of the discard alone, because the claim
    # is that it is the only one. A later action that quietly reported something
    # would otherwise gain a confirmation nobody reasoned about.
    Scenario() \
        .given(every_kind := get_args(ActionType.__value__)) \
        .when(lambda: [
            kind for kind in every_kind if the_kind(kind).reports_what_it_changed
        ]) \
        .then(_they_are([DISCARD_CACHE_ENTRIES]))


@pytest.mark.unit
def test_every_action_but_the_restart_changes_something_persistent() -> None:
    # The fact neither predicate beside this one carries, and the one that tells
    # two silences apart. A row with no undo descriptor against it is a restart,
    # which changed nothing and so has nothing to put back, or a discard, which
    # changed something and owes nothing back because the figures were a copy of
    # records it never touched. Those want different sentences, and
    # `leaves_something_to_put_back` is false for both of them.
    #
    # Named for the restart's character rather than the discard's, because the
    # restart is the only member that makes it false. A predicate spelled as
    # owing an undo would be the neighbouring set with the restart flipped - a
    # synonym for the thing beside it whose one distinguishing answer is wrong,
    # and the restart's own case would then read as a change nobody accounted
    # for.
    #
    # Asserted over all seven rather than of the restart alone, because the claim
    # is that it is the only one. A further kind that changed nothing would
    # otherwise inherit the discard's sentence.
    Scenario() \
        .given(every_kind := get_args(ActionType.__value__)) \
        .when(lambda: [
            kind for kind in every_kind if changes_something_persistent(kind)
        ]) \
        .then(_the_kinds_are(
            "change something persistent",
            [
                REVERT_FEATURE_FLAG, ROLL_BACK_DEPLOYMENT, SCALE_OUT,
                PIN_AUTOSCALER, DISCARD_CACHE_ENTRIES, PIN_TO_ACCELERATOR
            ]
        ))


@pytest.mark.unit
@pytest.mark.parametrize(("kind", "leaves"), [
    pytest.param(REVERT_FEATURE_FLAG, Leaves.SOMETHING_TO_PUT_BACK, id="flag"),
    pytest.param(RESTART_SERVICE, Leaves.NOTHING_THAT_OUTLIVES_IT, id="restart"),
    pytest.param(ROLL_BACK_DEPLOYMENT, Leaves.SOMETHING_TO_PUT_BACK, id="rollback"),
    pytest.param(SCALE_OUT, Leaves.SOMETHING_TO_PUT_BACK, id="scale-out"),
    pytest.param(PIN_AUTOSCALER, Leaves.SOMETHING_TO_PUT_BACK, id="autoscaler-pin"),
    pytest.param(DISCARD_CACHE_ENTRIES, Leaves.NOTHING_OWED_BACK, id="discard"),
    pytest.param(PIN_TO_ACCELERATOR, Leaves.SOMETHING_TO_PUT_BACK, id="card-pin")
])
def test_each_kind_says_what_it_leaves_behind(kind: ActionType, leaves: Leaves) -> None:
    # One answer per kind, which the two predicates above are read off and the
    # declared set of generic mitigations is held to. Stated kind by kind rather than
    # read from the code, so a kind whose account changes - a restart said to
    # leave something to put back, a discard said to be irreversible - fails
    # here naming which, rather than quietly moving it across the line between
    # what Argus may take unasked and what a person must approve.
    Scenario() \
        .given(kind) \
        .when(lambda: the_kind(kind).leaves) \
        .then(_it_leaves(leaves))


@pytest.mark.unit
def test_the_identity_of_a_pin_to_an_accelerator_is_its_kind_and_its_application() -> None:
    # The card is deliberately not part of it, for the reason a discard's keys
    # are not: it is what this attempt was worked out to be, from a placement a
    # later round reads again - so a card in the identity would let the same
    # deployment be pinned over and over, once per card.
    Scenario() \
        .given(
            a_pin := PinToAccelerator(
                service=SOME_OTHER_SERVICE, accelerator="Tesla-V100-SXM2-16GB"
            )
        ) \
        .when(lambda: the_identity_of(a_pin)) \
        .then(_it_identifies(PIN_TO_ACCELERATOR, SOME_OTHER_SERVICE))


@pytest.mark.unit
def test_a_pin_to_an_accelerator_leaves_something_to_put_back() -> None:
    # The selector the deployment had, or that it had none - and whether the
    # platform was reconciling it - are what an undo restores.
    Scenario() \
        .given(PIN_TO_ACCELERATOR) \
        .when(lambda: leaves_something_to_put_back(PIN_TO_ACCELERATOR)) \
        .then(_it_leaves_something_to_put_back(expected=True))


@pytest.mark.unit
def test_a_pin_to_an_accelerator_has_no_direction_to_report() -> None:
    # The card it was pinned to is what it did; there is no second state it
    # could have been moved to instead, as a flag has.
    Scenario() \
        .given(
            a_pin := PinToAccelerator(
                service=SOME_OTHER_SERVICE, accelerator="Tesla-V100-SXM2-16GB"
            )
        ) \
        .when(lambda: a_pin.direction) \
        .then(_it_has_no_direction())


@pytest.mark.unit
def test_a_pin_to_an_accelerator_names_the_card_it_pinned_to() -> None:
    # Said on the account, because the application alone says a deployment was
    # held to a card and not to which - and which is the half a reader checks
    # against the placement recorded at the onset.
    Scenario() \
        .given(
            a_pin := PinToAccelerator(
                service=SOME_OTHER_SERVICE, accelerator=SOME_ACCELERATOR
            )
        ) \
        .when(lambda: a_pin.pinned_to) \
        .then(_it_names_the_accelerator(SOME_ACCELERATOR))


@pytest.mark.unit
def test_an_action_that_pins_nothing_to_a_card_names_no_accelerator() -> None:
    Scenario() \
        .given(a_rollback := _a_rollback_of(SOME_OTHER_SERVICE)) \
        .when(lambda: a_rollback.pinned_to) \
        .then(_it_names_the_accelerator(None))


@pytest.mark.unit
def test_every_tag_is_the_kind_that_carries_it() -> None:
    # The union and the tags are two declarations of one set of kinds. A tag
    # with no class would be a kind with no facts, and a class with no tag a
    # kind no row could name - so each tag has to find the class whose own tag
    # it is.
    Scenario() \
        .given(every_kind := get_args(ActionType.__value__)) \
        .when(lambda: [the_kind(kind).model_fields["action_type"].default
                       for kind in every_kind]) \
        .then(_they_are(list(every_kind)))


@pytest.mark.unit
def test_a_kind_that_leaves_a_fact_unstated_is_refused_as_its_class_is_built() -> None:
    # A fact about the kind is asked of a tag before anything is performed, so
    # a kind that never stated one would be found out at walk time, by whoever
    # asked. Refused as the class is built instead, which is as its module is
    # imported.
    Scenario() \
        .given(ActionKind) \
        .when(attempting(_a_kind_stating_no_platform)) \
        .then(an_error_was_raised(TypeError))


@pytest.mark.unit
def test_every_kind_states_every_fact_about_one_action() -> None:
    # A fact about one action is a property every kind defines. A kind leaving
    # one out would be refused only when an action of it was first built - for
    # an action parsed from a model's proposal, at walk time - so none may.
    Scenario() \
        .given(every_kind := get_args(ActionType.__value__)) \
        .when(lambda: {kind: sorted(the_kind(kind).__abstractmethods__)
                       for kind in every_kind
                       if the_kind(kind).__abstractmethods__}) \
        .then(_none_is_left_unstated())


@pytest.mark.unit
@pytest.mark.parametrize("its_own_half", [True, False], ids=["put-back", "not-put-back"])
@pytest.mark.parametrize("answer", EVERY_ANSWER_TO_A_PUT_BACK)
def test_every_put_back_answers_for_the_half_that_is_its_kinds_own(
    answer: Any, *, its_own_half: bool
) -> None:
    # A reader who does not care which kind it was asks all of them by one name.
    # The other half is answered the other way round, so an answer that gave the
    # platform's reconciliation for its own is seen.
    Scenario() \
        .given(
            a_put_back := _a_put_back(answer, its_own_half=its_own_half,
                                      reconciliation=not its_own_half)
        ) \
        .when(lambda: a_put_back.its_own_half_put_back) \
        .then(_its_own_half_is_put_back(expected=its_own_half))


def _a_put_back(answer: Any, *, its_own_half: bool, reconciliation: bool) -> PutBack:
    if answer not in THE_HALF_THAT_IS_ITS_OWN:
        raise AssertionError(
            f"Expected the half of [{answer.__name__}] that is its kind's own to be "
            f"written in this file, and it is not."
        )

    put_back: PutBack = answer(**{
        THE_HALF_THAT_IS_ITS_OWN[answer]: its_own_half,
        "reconciliation_put_back": reconciliation
    })

    return put_back


def _its_own_half_is_put_back(*, expected: bool) -> Assertion[bool]:
    def assertion(put_back: object) -> bool:
        if put_back is not expected:
            raise AssertionError(
                f"Expected the kind's own half being put back to be [{expected}], "
                f"got [{put_back}]."
            )

        return True

    return assertion


def _none_is_left_unstated() -> Assertion[dict[str, list[str]]]:
    def assertion(left_unstated: dict[str, list[str]]) -> bool:
        if left_unstated:
            raise AssertionError(
                f"Expected every kind to state every fact about one action, and "
                f"these leave some unstated: {left_unstated}."
            )

        return True

    return assertion


def _a_kind_stating_no_platform() -> type[ActionKind]:
    """A kind whose class statement names every fact but its platform."""
    class _AKindWithNoPlatform(ActionKind,
                               leaves=Leaves.NOTHING_THAT_OUTLIVES_IT,
                               reports_what_it_changed=False):
        pass

    return _AKindWithNoPlatform


def _the_kinds_are(description: str, expected: list[str]) -> Assertion[list[str]]:
    """Which kinds satisfy a predicate, named in full.

    The description is the predicate in words, because one assertion serves
    several of these and a failure saying only "the kinds" would leave a reader
    comparing two lists with nothing to say what either is a list of.

    Order compared as well as membership, because the filter preserves the
    union's own declaration order: a list that comes back reordered means the
    union was reordered, which is worth being told about rather than passed
    over.
    """
    def assertion(named: list[str]) -> bool:
        if named != expected:
            raise AssertionError(
                f"Expected the kinds that {description} to be {expected}, and "
                f"they are {named}."
            )

        return True

    return assertion


def _it_leaves(expected: Leaves) -> Assertion[Leaves]:
    def assertion(leaves: Leaves) -> bool:
        if leaves is not expected:
            raise AssertionError(
                f"Expected the kind to leave [{expected}] behind it, and it leaves "
                f"[{leaves}]."
            )

        return True

    return assertion


def _it_carries_no_replica_count() -> Assertion[set[str]]:
    def assertion(fields: set[str]) -> bool:
        counts = {field for field in fields if "replica" in field}

        if counts:
            raise AssertionError(
                f"Expected a scale-out to name the service alone, and it "
                f"carries {sorted(counts)} - a figure whatever proposed it "
                f"could not have known."
            )

        return True

    return assertion


@pytest.mark.unit
@pytest.mark.parametrize(("whose", "addressed"), [
    pytest.param(SOME_SERVICE, SOME_SERVICE, id="its-service-recorded"),
    pytest.param(None, None, id="from-before-it-was")
])
def test_a_revert_is_addressed_to_the_service_the_flag_is(
    whose: str | None, addressed: str | None
) -> None:
    # What the gate asks about. Never the flag's own name, which is no service and
    # would be refused as one the register does not know.
    Scenario() \
        .given(a_revert := RevertFeatureFlag(
            flag=DONT_CARE_FLAG, service=whose, enabled=False,
            undo_descriptor=FlagUndo(flag=DONT_CARE_FLAG, service=whose, was_enabled=True)
        )) \
        .when(lambda: a_revert.service_addressed) \
        .then(the_answer_was(addressed))


@pytest.mark.unit
def test_a_revert_stored_before_it_said_whose_the_flag_is_is_still_a_revert() -> None:
    # A walk saved under an earlier release holds one, and is taken up again.
    from_before = {
        "action_type": REVERT_FEATURE_FLAG,
        "flag": DONT_CARE_FLAG,
        "enabled": False,
        "undo_descriptor": {"kind": "feature-flag", "flag": DONT_CARE_FLAG,
                            "was_enabled": True}
    }

    Scenario() \
        .given(from_before) \
        .when(lambda: RevertFeatureFlag.model_validate(from_before)) \
        .then(the_answer_was(_a_revert_of(DONT_CARE_FLAG)))


def _a_revert_of(flag: str) -> RevertFeatureFlag:
    return RevertFeatureFlag(
        flag=flag,
        enabled=False,
        undo_descriptor=FlagUndo(flag=flag, was_enabled=True)
    )


def _it_identifies(action_type: str, subject: str) -> Assertion[ActionIdentity]:
    def assertion(identity: ActionIdentity) -> bool:
        if (identity.action_type, identity.subject) != (action_type, subject):
            raise AssertionError(
                f"Expected an identity of [{action_type}] on [{subject}], got "
                f"[{identity.action_type}] on [{identity.subject}]."
            )

        return True

    return assertion


def _the_row_identifies(action_type: str,
                        subject: str) -> Assertion[ActionIdentity | None]:
    def assertion(identity: ActionIdentity | None) -> bool:
        if identity is None:
            raise AssertionError(
                f"Expected an identity of [{action_type}] on [{subject}], the "
                f"row could not be read at all."
            )

        return _it_identifies(action_type, subject)(identity)

    return assertion


def _the_row_cannot_be_identified() -> Assertion[ActionIdentity | None]:
    def assertion(identity: ActionIdentity | None) -> bool:
        if identity is not None:
            raise AssertionError(
                f"Expected a kind this version cannot read to identify "
                f"nothing, got [{identity}]."
            )

        return True

    return assertion


def _they_are_the_same_identity() -> Assertion[list[ActionIdentity]]:
    def assertion(identities: list[ActionIdentity]) -> bool:
        first, second = identities
        if first != second:
            raise AssertionError(
                f"Expected [{first}] and [{second}] to be one identity."
            )

        return True

    return assertion


def _they_are_different_identities() -> Assertion[list[ActionIdentity]]:
    def assertion(identities: list[ActionIdentity]) -> bool:
        first, second = identities
        if first == second:
            raise AssertionError(
                f"Expected [{first}] and [{second}] to be two identities, and "
                f"they compare equal."
            )

        return True

    return assertion


def _it_is_found_under(identity: ActionIdentity) -> Assertion[dict[ActionIdentity, str]]:
    def assertion(kept: dict[ActionIdentity, str]) -> bool:
        if identity not in kept:
            raise AssertionError(
                f"Expected [{identity}] to be found among {list(kept)}."
            )

        return True

    return assertion


def _it_is_spelled(spelling: str) -> Assertion[UnreadVerdict]:
    def assertion(outcome: UnreadVerdict) -> bool:
        if outcome != spelling or f"{outcome}" != spelling:
            raise AssertionError(
                f"Expected an outcome spelled [{spelling}], got [{outcome}]."
            )

        return True

    return assertion


def _it_is_no_verdict() -> Assertion[UnreadVerdict]:
    def assertion(outcome: UnreadVerdict) -> bool:
        if isinstance(outcome, Verdict):
            raise AssertionError(
                f"Expected [{outcome}] to be no `Verdict`, and it is [{outcome!r}] - "
                f"so every branch narrowing on one would take it."
            )

        return True

    return assertion


def _it_complains_about(spelling: str) -> Assertion[Exception | None]:
    def assertion(error: Exception | None) -> bool:
        if spelling not in str(error):
            raise AssertionError(
                f"Expected the refusal to name [{spelling}], and it said: {error}."
            )

        return True

    return assertion


def _an_outcome_s_facts(*, judged: bool = True, performed: bool = True) -> dict[str, object]:
    """What an outcome is built from, by name, so that a case can leave one out."""
    return {
        "verdict": Verdict.ESCALATED,
        "detail": "dont care",
        "judged": judged,
        "performed": performed,
        "left_behind_known": True,
        "undo_descriptor": None,
        "undone": None,
        "reconciliation_put_back": None
    }


def _it_says(*, judged: bool, performed: bool) -> Assertion[Outcome]:
    def assertion(outcome: Outcome) -> bool:
        if (outcome.judged, outcome.performed) != (judged, performed):
            raise AssertionError(
                f"Expected an outcome saying judged={judged} and performed={performed}, and it "
                f"says judged={outcome.judged} and performed={outcome.performed}."
            )

        return True

    return assertion


def _a_rollback_of(service: str) -> RollBackDeployment:
    return RollBackDeployment(service=service)


def _a_scale_out_of(service: str) -> ScaleOut:
    return ScaleOut(service=service)


def _it_has_no_direction() -> Assertion[bool | None]:
    def assertion(direction: object) -> bool:
        if direction is not None:
            raise AssertionError(
                f"Expected an action with no direction to move in, and it "
                f"reported [{direction}]."
            )

        return True

    return assertion


def _it_names_the_accelerator(expected: str | None) -> Assertion[str | None]:
    def assertion(accelerator: str | None) -> bool:
        if accelerator != expected:
            raise AssertionError(
                f"Expected the action to name the accelerator [{expected}], and "
                f"it named [{accelerator}]."
            )

        return True

    return assertion


def _it_leaves_something_to_put_back(*, expected: bool) -> Assertion[bool]:
    def assertion(leaves: object) -> bool:
        if leaves != expected:
            raise AssertionError(
                f"Expected leaving something to put back to be [{expected}], "
                f"and it was [{leaves}]."
            )

        return True

    return assertion


def _it_acts_through(platform: str) -> Assertion[str]:
    def assertion(named: str) -> bool:
        if named != platform:
            raise AssertionError(
                f"Expected the action to act through [{platform}], and it acts "
                f"through [{named}]."
            )

        return True

    return assertion


def _it_does_not_act_through(platform: str) -> Assertion[str]:
    """Said separately from what it does act through, and not redundant with it.

    The two would be one assertion if there were two platforms for ever. What
    this catches is the day a third is added and the flag revert is quietly
    given the deployment platform's name by a mapping that grew a default.
    """
    def assertion(named: str) -> bool:
        if named == platform:
            raise AssertionError(
                f"Expected the action not to act through [{platform}], and it "
                f"does - so nothing survives that platform going down."
            )

        return True

    return assertion


def _they_all_act_through(platform: str) -> Assertion[list[str]]:
    """Every kind named, and named the same.

    One assertion over them all rather than a test each, because what is claimed
    is not that each has a platform - it is that they share one. A walk passes
    over the rest of a platform's candidates by comparing what it derives for
    each against what failed, and kinds that each named a platform of their own
    would pass separate assertions and narrow nothing.
    """
    def assertion(named: list[str]) -> bool:
        wrong = sorted({one for one in named if one != platform})

        if wrong:
            raise AssertionError(
                f"Expected all of them to act through [{platform}], and "
                f"{wrong} was named instead."
            )

        return True

    return assertion


def _they_are(expected: list[str]) -> Assertion[list[str]]:
    """The kinds named, and named in full.

    Order compared as well as membership, because this list is read out to a
    person in an escalation and in a narrated line: a set would let the sentence
    reorder itself between two runs of the same incident, which reads as two
    different facts.
    """
    def assertion(named: list[str]) -> bool:
        if named != expected:
            raise AssertionError(
                f"Expected the actions through that platform to be {expected}, "
                f"and they are {named}."
            )

        return True

    return assertion


def _a_discard_of(service: str,
                  keys: tuple[str, ...] = ("io-shop:summary:shopper-1",)
                  ) -> DiscardCacheEntries:
    """A discard of named entries, with a key that looks like a real one.

    The key is spelled as the store spells it rather than as something short,
    because every claim about this action is about carrying addresses faithfully
    and a placeholder would make the one mistake that matters invisible.
    """
    return DiscardCacheEntries(service=service, keys=keys)

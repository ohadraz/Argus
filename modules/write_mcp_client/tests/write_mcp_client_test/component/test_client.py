"""The write tier asked through its client, over the real tier and a real MCP session.

What each question is asked of the port with, and what the port answers back to whoever
asked - whole, in the domain's own types, under the claim and the action the call was
made for. The ports are stood in for (`framework.a_served_tier`), so what is held is what
crosses the wire between the client and the tier; what a tool makes of an answer is
`write_mcp_server`'s suite's, and how a platform is asked is its adapter's.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import Mock

import pytest
from argus_testkit.assertions import Assertion, all_of, an_error_was_raised, the_answer_was
from argus_testkit.doubles import returning
from argus_testkit.scenario import Scenario, attempting, calling
from core import RunLost
from evidence_contract import AudienceChange, FlagChange, RecordedFlagChange
from mitigation_contract import (
    ACCELERATOR_PINS,
    AUTOSCALER_PINS,
    FLAG_CHANGES,
    ROLLBACKS,
    SCALE_OUTS,
    THE_CHANGE_KINDS,
    AcceleratorPinRestored,
    AutoscalingRestored,
    CapacityRestored,
    ChangeFound,
    ChangeRefusal,
    ChangeRefused,
    DeploymentRestored,
    FlagState,
    FlagUndo,
    Made,
    NotMade,
    Planned,
    PlatformChangeKind,
    PutBack,
    RestartedService,
    UndoDescriptor,
    a_change_made_since,
    an_exhausted_action,
    an_unreachable_platform,
)
from pydantic import BaseModel

from write_mcp_client_test.framework.a_served_tier import (
    A_CLAIM_THE_RUN_MOVED_PAST,
    SOME_ACTION_ID,
    THE_RUN_HELD,
    AServedTier,
    a_served_tier,
)
from write_mcp_client_test.framework.changes import (
    SOME_FLAG,
    SOME_SERVICE,
    THE_ACCELERATOR_PIN_PLANNED,
    THE_AUTOSCALER_PIN_PLANNED,
    THE_FLAG_CHANGE_PLANNED,
    THE_FLAG_OFF,
    THE_PLATFORM_S_TIME,
    THE_PROVIDER_S_TIME,
    THE_ROLLBACK_PLANNED,
    THE_SCALE_OUT_PLANNED,
    THE_SERVICE,
    THE_SERVICE_ON_SOME_CARD,
    WHOSE_FLAG_IT_IS,
)

SINCE = datetime(2026, 8, 20, 11, tzinfo=UTC)
# When the flag provider recorded a change made after the plan read it.
AFTER_THE_PROVIDER_S_PLAN = THE_PROVIDER_S_TIME + timedelta(minutes=1)
SOME_PERSON = "admin"
THE_FLAG_PLANNED = Planned(descriptor=THE_FLAG_CHANGE_PLANNED, since=THE_PROVIDER_S_TIME)
# The flag's change once the provider recorded it: what a put-back asks the history from.
THE_FLAG_CHANGE_RECORDED = THE_FLAG_CHANGE_PLANNED.model_copy(
    update={"written_at": AFTER_THE_PROVIDER_S_PLAN}
)
WHAT_SOMEBODY_LEFT = "somebody set it since"


@dataclass(frozen=True)
class _Kind:
    """One kind of change to the platform, as a case asks for it: the kind's row, the
    port's member that makes it, what it is planned with, the change it plans and what
    putting it back answers - its own half back and the sync's not, so that one read as
    the other shows. `marked` is whether whose it is is asked under a claim."""

    its: PlatformChangeKind[Any, Any, Any]
    member: str
    asked: BaseModel
    change: UndoDescriptor
    restored: PutBack
    marked: bool

    @property
    def planned(self) -> Planned[Any]:
        return Planned(descriptor=self.change, since=THE_PLATFORM_S_TIME)

    def port(self, tier: AServedTier) -> Mock:
        made_by: Mock = getattr(tier.platform, self.member)

        return made_by


THE_ROLLBACK = _Kind(ROLLBACKS, "rollbacks", THE_SERVICE, THE_ROLLBACK_PLANNED,
                     DeploymentRestored(revision_put_back=True, reconciliation_put_back=False,
                                        reconciliation_still_suspended=True), marked=False)
THE_SCALE_OUT = _Kind(SCALE_OUTS, "scale_outs", THE_SERVICE, THE_SCALE_OUT_PLANNED,
                      CapacityRestored(count_put_back=True, reconciliation_put_back=False,
                                       reconciliation_still_suspended=True), marked=True)
THE_AUTOSCALER_PIN = _Kind(AUTOSCALER_PINS, "autoscaler_pins", THE_SERVICE,
                           THE_AUTOSCALER_PIN_PLANNED,
                           AutoscalingRestored(floor_put_back=True, reconciliation_put_back=False,
                                               reconciliation_still_suspended=True), marked=True)
THE_PIN_TO_A_CARD = _Kind(ACCELERATOR_PINS, "accelerator_pins", THE_SERVICE_ON_SOME_CARD,
                          THE_ACCELERATOR_PIN_PLANNED,
                          AcceleratorPinRestored(pin_put_back=True, reconciliation_put_back=False,
                                                 reconciliation_still_suspended=True), marked=True)
THE_KINDS_HERE = [THE_ROLLBACK, THE_SCALE_OUT, THE_AUTOSCALER_PIN, THE_PIN_TO_A_CARD]

EVERY_KIND = pytest.mark.parametrize(
    "kind", [pytest.param(kind, id=kind.member) for kind in THE_KINDS_HERE]
)

# Each way a refusal can say what became of the estate: what this action's earlier asking
# left and that its change had landed, a platform that would not answer, and nothing left
# to do.
EVERY_REFUSAL = [
    pytest.param(a_change_made_since("somebody deployed over it", THE_ROLLBACK_PLANNED,
                                     performed=True), id="changed-since"),
    pytest.param(an_unreachable_platform("deployment platform", "it did not answer",
                                         THE_ROLLBACK_PLANNED), id="unreachable"),
    pytest.param(an_exhausted_action("there is nothing earlier to return to"), id="exhausted")
]

# What whose a change is can be answered, each with what was found.
EVERY_STANDING = [
    pytest.param(ChangeFound(still_argus_s=True), id="still-argus-s"),
    pytest.param(ChangeFound(still_argus_s=False, found=WHAT_SOMEBODY_LEFT),
                 id="somebody-changed-it"),
    pytest.param(ChangeFound(still_argus_s=None, found="its mark could not be read"),
                 id="nobody-can-say")
]


@pytest.fixture(scope="module")
def a_tier_for_every_test() -> Iterator[AServedTier]:
    """One tier served for the whole module: it keeps nothing between calls, so ports
    forgetting what a test said of them is the whole of putting it back to its start."""
    with a_served_tier() as tier:
        yield tier


@pytest.fixture
def the_tier(a_tier_for_every_test: AServedTier) -> Iterator[AServedTier]:
    """The real write tier, over ports nobody has said the answers of."""
    yield a_tier_for_every_test

    a_tier_for_every_test.forgets()


@pytest.mark.component
def test_every_kind_of_change_to_the_platform_is_asked_for_here() -> None:
    # A kind added to the table and to neither list here would cross the wire untested.
    of_the_platform = {its.action for its in THE_CHANGE_KINDS
                       if isinstance(its, PlatformChangeKind)}

    Scenario() \
        .when(lambda: {kind.its.action for kind in THE_KINDS_HERE}) \
        .then(the_answer_was(of_the_platform))


@pytest.mark.component
@EVERY_KIND
def test_a_plan_is_the_port_s_whole_and_asked_holding_no_run(the_tier: AServedTier,
                                                             kind: _Kind) -> None:
    # The walk plans before it claims. What comes back is the plan whole - a record of
    # the kind's own type, every field of it, and the moment a resumed walk later asks
    # whether anything landed after.
    port = kind.port(the_tier)

    Scenario() \
        .given(calling(returning(port.plan, kind.planned))) \
        .when(the_tier.asked_holding(None, lambda tier: tier.plan(kind.its, kind.asked))) \
        .then(all_of(
            the_answer_was(kind.planned),
            _it_was_asked_once(port.plan, kind.asked)
        ))


@pytest.mark.component
@EVERY_KIND
def test_a_change_is_made_from_its_plan_under_the_action_the_walk_acts_for(
    the_tier: AServedTier, kind: _Kind
) -> None:
    # The whole path the mark travels: the action the walk acts for, into the call's
    # `_meta` by the client, out of it by the tool, and to the port that writes it.
    port = kind.port(the_tier)

    Scenario() \
        .given(calling(returning(port.make, kind.change))) \
        .when(the_tier.asked(lambda tier: tier.make(kind.its, kind.planned))) \
        .then(all_of(
            the_answer_was(kind.change),
            _it_was_handed(port.make, kind.planned, marked_for=SOME_ACTION_ID)
        ))


@pytest.mark.component
@EVERY_KIND
def test_a_change_found_made_says_what_puts_it_back_and_when_it_was(
    the_tier: AServedTier, kind: _Kind
) -> None:
    port = kind.port(the_tier)
    made = Made(descriptor=kind.change, made_at=THE_PLATFORM_S_TIME + timedelta(seconds=9))

    Scenario() \
        .given(calling(returning(port.was_made, made))) \
        .when(the_tier.asked(lambda tier: tier.was_made(kind.its, kind.planned))) \
        .then(all_of(
            the_answer_was(made),
            _it_was_asked_once(port.was_made, kind.planned, SOME_ACTION_ID)
        ))


@pytest.mark.component
@pytest.mark.parametrize("left_behind", [
    pytest.param(None, id="nothing-landed"),
    pytest.param(THE_SCALE_OUT_PLANNED, id="its-suspension-did")
])
def test_a_change_found_not_made_says_what_of_it_is_out_there(
    the_tier: AServedTier, left_behind: UndoDescriptor | None
) -> None:
    # "Nothing landed" crosses the wire as a null, and a suspension of the claim's own as
    # what puts it back: read as each other, one is left stopped and the other is put
    # back over nobody's change.
    not_made = NotMade(left_behind=left_behind)

    Scenario() \
        .given(calling(returning(the_tier.platform.scale_outs.was_made, not_made))) \
        .when(the_tier.asked(lambda tier: tier.was_made(SCALE_OUTS, THE_SCALE_OUT.planned))) \
        .then(the_answer_was(not_made))


@pytest.mark.component
@pytest.mark.parametrize("found", EVERY_STANDING)
@EVERY_KIND
def test_whose_a_change_is_now_is_the_port_s_answer(
    the_tier: AServedTier, kind: _Kind, found: ChangeFound
) -> None:
    # Three answers that stay three: a walk escalates on somebody's change, watches its
    # own, and may do neither where nobody can say.
    port = kind.port(the_tier)
    under_its_claim = (SOME_ACTION_ID,) if kind.marked else ()

    Scenario() \
        .given(calling(returning(port.still_argus_s, found))) \
        .when(the_tier.asked(lambda tier: tier.still_argus_s(kind.its, kind.change))) \
        .then(all_of(
            the_answer_was(found),
            _it_was_asked_once(port.still_argus_s, kind.change, *under_its_claim)
        ))


@pytest.mark.component
@EVERY_KIND
def test_a_change_put_back_says_which_half_of_it_was(the_tier: AServedTier, kind: _Kind) -> None:
    # A deployment whose own half is back while its sync is still stopped looks right from
    # every angle a reader has, and silently receives nothing anybody ships to it.
    port = kind.port(the_tier)

    Scenario() \
        .given(calling(returning(port.put_back, kind.restored))) \
        .when(the_tier.asked(lambda tier: tier.put_back(kind.its, kind.change))) \
        .then(all_of(
            the_answer_was(kind.restored),
            _it_was_handed(port.put_back, kind.change, marked_for=SOME_ACTION_ID)
        ))


@pytest.mark.component
@pytest.mark.parametrize("refusal", EVERY_REFUSAL)
def test_a_refusal_reaches_the_walk_as_the_one_the_port_gave(the_tier: AServedTier,
                                                             refusal: ChangeRefusal) -> None:
    # The refusal's kind is said once, by what refused, and travels whole. A client that
    # read the failure again to classify it would be a second reading of one field.
    Scenario() \
        .given(calling(lambda: the_tier.platform.rollbacks.make.configure_mock(
            side_effect=ChangeRefused(refusal)))) \
        .when(attempting(the_tier.asked(
            lambda tier: tier.make(ROLLBACKS, THE_ROLLBACK.planned)))) \
        .then(_it_was_refused_with(refusal))


@pytest.mark.component
def test_a_change_to_the_platform_for_no_action_is_refused_and_asked_of_nobody(
    the_tier: AServedTier
) -> None:
    # Made, it would be a write on the platform nobody could tell from a person's. The run
    # is still held, so it is an ordinary refusal and not a lost run.
    Scenario() \
        .when(attempting(
            the_tier.asked_holding(THE_RUN_HELD,
                                   lambda tier: tier.make(ROLLBACKS, THE_ROLLBACK.planned)),
            even=RunLost
        )) \
        .then(all_of(
            an_error_was_raised(ChangeRefused),
            _it_was_never_asked(the_tier.platform.rollbacks.make)
        ))


@pytest.mark.component
def test_a_change_for_a_claim_the_run_moved_past_is_a_lost_run_and_asked_of_nobody(
    the_tier: AServedTier
) -> None:
    # The walk that made it stops writing on `RunLost`, so the tier's refusal has to reach
    # it as that and not as a tool that broke.
    Scenario() \
        .when(attempting(
            the_tier.asked_holding(A_CLAIM_THE_RUN_MOVED_PAST,
                                   lambda tier: tier.make(FLAG_CHANGES, THE_FLAG_PLANNED)),
            even=RunLost
        )) \
        .then(all_of(
            an_error_was_raised(RunLost),
            _it_was_never_asked(the_tier.flags.set)
        ))


@pytest.mark.component
def test_a_change_made_while_no_run_is_held_is_refused_and_asked_of_nobody(
    the_tier: AServedTier
) -> None:
    # A caller that forgot to say which claim it acts for is a bug, not a walk that lost
    # its run.
    Scenario() \
        .when(attempting(
            the_tier.asked_holding(None, lambda tier: tier.make(FLAG_CHANGES, THE_FLAG_PLANNED)),
            even=RunLost
        )) \
        .then(all_of(
            an_error_was_raised(ChangeRefused),
            _it_was_never_asked(the_tier.flags.set)
        ))


@pytest.mark.component
def test_a_flag_s_plan_is_what_the_provider_holds_dated_by_its_clock(
    the_tier: AServedTier
) -> None:
    Scenario() \
        .given(calling(returning(the_tier.flags.state_of,
                                 FlagState(enabled=True, read_at=THE_PROVIDER_S_TIME)))) \
        .when(the_tier.asked_holding(None, lambda tier: tier.plan(FLAG_CHANGES, THE_FLAG_OFF))) \
        .then(all_of(
            the_answer_was(THE_FLAG_PLANNED),
            _it_was_asked_once(the_tier.flags.state_of, WHOSE_FLAG_IT_IS, SOME_FLAG)
        ))


@pytest.mark.component
@pytest.mark.parametrize("found_enabled", [
    pytest.param(True, id="switched-off"), pytest.param(False, id="switched-on")
])
def test_a_flag_is_set_the_other_way_from_what_its_plan_found(the_tier: AServedTier,
                                                              *, found_enabled: bool) -> None:
    # Both ways: an incident a flag switched off began is mitigated by switching it on,
    # and a refuted change is undone by the same call the other way.
    planned = _the_flag_planned_from(enabled=found_enabled)
    made = planned.descriptor.model_copy(update={"written_at": AFTER_THE_PROVIDER_S_PLAN})

    Scenario() \
        .given(
            calling(returning(the_tier.flags.changes_since, [])),
            calling(returning(the_tier.flags.set, made))
        ) \
        .when(the_tier.asked(lambda tier: tier.make(FLAG_CHANGES, planned))) \
        .then(all_of(
            the_answer_was(made),
            _the_flag_was_set(the_tier.flags, enabled=not found_enabled)
        ))


@pytest.mark.component
def test_a_flag_somebody_changed_since_its_plan_is_refused_as_that_and_not_set(
    the_tier: AServedTier
) -> None:
    # The refusal is of its own kind, and the walk escalates on it rather than act beside
    # a person.
    refusal = a_change_made_since(
        f"flag [{SOME_FLAG}] was changed by somebody else since it was planned", None,
        performed=False
    )

    Scenario() \
        .given(calling(returning(the_tier.flags.changes_since,
                                 [_the_flag_switched_off(by_argus=False)]))) \
        .when(attempting(the_tier.asked(
            lambda tier: tier.make(FLAG_CHANGES, THE_FLAG_PLANNED)))) \
        .then(all_of(
            _it_was_refused_with(refusal),
            _it_was_never_asked(the_tier.flags.set)
        ))


@pytest.mark.component
@pytest.mark.parametrize(("history", "answer"), [
    pytest.param(lambda: [_the_flag_switched_off(by_argus=True)],
                 Made(descriptor=THE_FLAG_CHANGE_RECORDED, made_at=AFTER_THE_PROVIDER_S_PLAN),
                 id="made"),
    pytest.param(lambda: [], NotMade[FlagUndo](left_behind=None), id="not-made")
])
def test_whether_a_flag_s_change_was_made_is_answered_as_itself(
    the_tier: AServedTier,
    history: Callable[[], list[FlagChange]],
    answer: Made[FlagUndo] | NotMade[FlagUndo]
) -> None:
    Scenario() \
        .given(calling(returning(the_tier.flags.changes_since, history()))) \
        .when(the_tier.asked(lambda tier: tier.was_made(FLAG_CHANGES, THE_FLAG_PLANNED))) \
        .then(the_answer_was(answer))


@pytest.mark.component
@pytest.mark.parametrize(("history", "still_argus_s"), [
    pytest.param(lambda: [_the_flag_switched_off(by_argus=True)], True, id="still-argus-s"),
    pytest.param(lambda: [_the_flag_switched_off(by_argus=False)], False,
                 id="somebody-changed-it"),
    pytest.param(lambda: [], None, id="nobody-can-say")
])
def test_whose_a_flag_s_change_is_now_is_asked_with_its_plan_beside_the_record(
    the_tier: AServedTier,
    history: Callable[[], list[FlagChange]],
    *,
    still_argus_s: bool | None
) -> None:
    Scenario() \
        .given(calling(returning(the_tier.flags.changes_since, history()))) \
        .when(the_tier.asked(lambda tier: tier.flag_still_argus_s(THE_FLAG_PLANNED,
                                                                  THE_FLAG_CHANGE_RECORDED))) \
        .then(all_of(
            _it_was_found(still_argus_s=still_argus_s),
            _it_was_asked_once(the_tier.flags.changes_since, WHOSE_FLAG_IT_IS,
                               THE_PROVIDER_S_TIME)
        ))


@pytest.mark.component
def test_a_flag_s_changes_are_the_provider_s_from_the_moment_asked(the_tier: AServedTier) -> None:
    changes: list[RecordedFlagChange] = [
        _the_flag_switched_off(by_argus=False),
        AudienceChange(flag=SOME_FLAG, before="5% of users", after="everybody",
                       occurred_at=THE_PROVIDER_S_TIME, actor="dana", made_by_argus=False)
    ]

    Scenario() \
        .given(calling(returning(the_tier.flags.changes_since, changes))) \
        .when(the_tier.asked_holding(
            None, lambda tier: tier.get_recent_flag_changes(WHOSE_FLAG_IT_IS, SINCE))) \
        .then(all_of(
            the_answer_was(changes),
            _it_was_asked_once(the_tier.flags.changes_since, WHOSE_FLAG_IT_IS, SINCE)
        ))


@pytest.mark.component
@pytest.mark.parametrize("answer", [
    pytest.param(True, id="somebody-did"), pytest.param(False, id="nobody-did"),
    pytest.param(None, id="nobody-can-say")
])
def test_whether_others_changed_a_flag_is_the_provider_s_answer(
    the_tier: AServedTier, *, answer: bool | None
) -> None:
    # Nobody-can-say read as nobody-did is a person's change written over.
    Scenario() \
        .given(calling(returning(the_tier.flags.others_changed_since, answer))) \
        .when(the_tier.asked_holding(
            None, lambda tier: tier.was_flag_changed_by_others_since(WHOSE_FLAG_IT_IS, SOME_FLAG,
                                                                     SINCE))) \
        .then(all_of(
            the_answer_was(answer),
            _it_was_asked_once(the_tier.flags.others_changed_since, WHOSE_FLAG_IT_IS, SOME_FLAG,
                               SINCE)
        ))


@pytest.mark.component
def test_a_restart_answers_with_the_process_that_came_up_after_it(the_tier: AServedTier) -> None:
    # The start read once the restart was asked for, and not the one serving before.
    was_started_at, started_at = 1787221560.0, 1787225160.0

    Scenario() \
        .given(calling(lambda: the_tier.platform.newest_pod_started_at.configure_mock(
            side_effect=[was_started_at, started_at]))) \
        .when(the_tier.asked(lambda tier: tier.restart_service(SOME_SERVICE))) \
        .then(all_of(
            the_answer_was(RestartedService(service=SOME_SERVICE,
                                            process_start_time_seconds=started_at)),
            _it_was_asked_once(the_tier.platform.restart, SOME_SERVICE)
        ))


def _the_flag_planned_from(*, enabled: bool) -> Planned[FlagUndo]:
    return Planned(descriptor=THE_FLAG_CHANGE_PLANNED.model_copy(update={"was_enabled": enabled}),
                   since=THE_PROVIDER_S_TIME)


def _the_flag_switched_off(*, by_argus: bool) -> FlagChange:
    """`SOME_FLAG` switched off after the plan found it on, as the provider recorded it."""
    return FlagChange(flag=SOME_FLAG, enabled=False, occurred_at=AFTER_THE_PROVIDER_S_PLAN,
                      actor=SOME_PERSON, made_by_argus=by_argus)


def _it_was_asked_once(question: Mock, *expected: object) -> Assertion[object]:
    """Read off `call_args_list` rather than through `assert_called_once_with`, which
    does not survive a spec built from a `Protocol`: `self` is left on the signature."""
    def assertion(_: object) -> bool:
        asked = [each.args for each in question.call_args_list]

        if asked != [expected]:
            raise AssertionError(f"Expected the port asked once with {expected}, got {asked}.")

        return True

    return assertion


def _it_was_handed(change: Mock, expected: BaseModel, *, marked_for: str) -> Assertion[object]:
    """Asked once, with `expected` and a mark naming `marked_for`. The moment the mark
    says is the tier's own clock's, which no test can name."""
    def assertion(_: object) -> bool:
        handed = [(each.args[0], each.args[1].action_id) for each in change.call_args_list]

        if handed != [(expected, marked_for)]:
            raise AssertionError(f"Expected the port handed {expected!r} once, marked for "
                                 f"[{marked_for}], got {handed}.")

        return True

    return assertion


def _it_was_never_asked(change: Mock) -> Assertion[object]:
    def assertion(_: object) -> bool:
        if change.call_args_list:
            raise AssertionError(f"Expected the port never asked, got {change.call_args_list}.")

        return True

    return assertion


def _the_flag_was_set(flags: Mock, *, enabled: bool) -> Assertion[object]:
    def assertion(_: object) -> bool:
        asked = [(each.args, each.kwargs) for each in flags.set.call_args_list]
        expected = [((WHOSE_FLAG_IT_IS, SOME_FLAG), {"enabled": enabled})]

        if asked != expected:
            raise AssertionError(f"Expected the provider asked for {expected}, got {asked}.")

        return True

    return assertion


def _it_was_refused_with(expected: ChangeRefusal) -> Assertion[Exception | None]:
    def assertion(raised: Exception | None) -> bool:
        if not isinstance(raised, ChangeRefused) or raised.refusal != expected:
            raise AssertionError(f"Expected {expected!r} to reach the caller, got {raised!r}.")

        return True

    return assertion


def _it_was_found(*, still_argus_s: bool | None) -> Assertion[ChangeFound]:
    """`is` rather than `==`: `None` and `False` are the whole distinction here."""
    def assertion(found: ChangeFound) -> bool:
        if found.still_argus_s is not still_argus_s:
            raise AssertionError(f"Expected [{still_argus_s}], got {found!r}.")

        return True

    return assertion

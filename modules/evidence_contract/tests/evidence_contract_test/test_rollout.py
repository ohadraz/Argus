"""How far a rollout has got, as the three parties that name it agree to say it.

A contract rather than a value one module keeps to itself: the read tier counts
the replicas off the live Deployment, the read client carries them across, and
Mitigation waits on them to learn that the change it made has actually arrived.
Spec §16 places the counting with the channel and the judging with whoever weighs
causes, and this model is where that line is drawn - it reports how many replicas
there are, how many have reached the revision going out, and how many were asked
for, and the only things it concludes are the two that are arithmetic.

Two questions, because two actions arrive differently. A rollback has arrived when
every replica is on the revision it returned to. A scale-out has arrived when
there is every replica it asked for. Neither has while a replica is not
available. Both are counts reaching targets, and
neither is the question *stuck* - a rollout part way through is the ordinary
condition of every deployment for a minute or two, so how long either may take is
a judgement nothing here makes.
"""
from __future__ import annotations

import pytest
from argus_testkit import (
    Assertion,
    Scenario,
    all_of,
    an_error_was_raised,
    attempting,
    the_answer_was,
)
from core import parse_iso
from evidence_contract import (
    ChangeEvent,
    ChangeKind,
    PlatformSync,
    RolloutAccount,
    RolloutProgress,
    RolloutStanding,
)
from pydantic import ValidationError

SOME_FLEET_SIZE = 6
HALF_OF_IT = 3

SOME_REVISION = "9c1f0ab2d4e6"
ANOTHER_REVISION = "544cef36a8ea"


@pytest.mark.unit
def test_a_fleet_whose_every_replica_arrived_has_converged() -> None:
    # The answer a rollback waits for. Until it comes, a minute the service spent
    # still running the revision being rolled back is a minute the action had not
    # taken effect in, and judging a recovery off it would judge the old code.
    Scenario() \
        .given(
            every_replica_updated := SOME_FLEET_SIZE
        ) \
        .when(
            lambda: RolloutProgress(
                replicas_wanted=SOME_FLEET_SIZE,
                replicas_serving=SOME_FLEET_SIZE,
                replicas_updated=every_replica_updated
            )
        ) \
        .then(_it_reports_converged(expected=True))


@pytest.mark.unit
def test_a_fleet_with_replicas_still_on_the_old_revision_has_not_converged() -> None:
    # The split §16 exists to report, and the state an action is still arriving
    # in. Three of six replicas on the new revision is also the point at which an
    # in-flight incompatibility fails the most requests, so this is the shape a
    # caller must not read as finished.
    Scenario() \
        .given(
            only_half_of_them_updated := HALF_OF_IT
        ) \
        .when(
            lambda: RolloutProgress(
                replicas_wanted=SOME_FLEET_SIZE,
                replicas_serving=SOME_FLEET_SIZE,
                replicas_updated=only_half_of_them_updated
            )
        ) \
        .then(_it_reports_converged(expected=False))


@pytest.mark.unit
def test_more_replicas_updated_than_serving_has_still_converged() -> None:
    # Reached its target rather than matched it, and the difference is not
    # pedantry. A platform scaling a deployment up reports the new replicas as
    # updated before it reports them as serving, so a rule written as equality
    # would read a fleet that is wholly on the new revision as still arriving -
    # and would do so for as long as the scale-up took, which is exactly when a
    # scale-out mitigation is waiting to be judged.
    Scenario() \
        .given(
            more_updated_than_are_serving := SOME_FLEET_SIZE + 2
        ) \
        .when(
            lambda: RolloutProgress(
                replicas_wanted=SOME_FLEET_SIZE,
                replicas_serving=SOME_FLEET_SIZE,
                replicas_updated=more_updated_than_are_serving
            )
        ) \
        .then(_it_reports_converged(expected=True))


@pytest.mark.unit
def test_a_fleet_with_nothing_running_has_not_converged() -> None:
    # None of nothing lagging is not every replica having arrived. A deployment
    # that takes every pod down before starting the new ones is here part way
    # through each rollout, and a rollback read as finished here would be judged
    # by minutes in which the service was not running at all.
    Scenario() \
        .given(nothing_running := 0) \
        .when(
            lambda: RolloutProgress(
                replicas_wanted=SOME_FLEET_SIZE,
                replicas_serving=nothing_running,
                replicas_updated=nothing_running
            )
        ) \
        .then(_it_reports_converged(expected=False))


@pytest.mark.unit
def test_a_fleet_asked_to_run_nothing_has_converged_with_nothing_running() -> None:
    Scenario() \
        .given(nothing := 0) \
        .when(
            lambda: RolloutProgress(
                replicas_wanted=nothing,
                replicas_serving=nothing,
                replicas_updated=nothing
            )
        ) \
        .then(_it_reports_converged(expected=True))


@pytest.mark.unit
def test_a_change_the_platform_has_not_looked_at_has_arrived_by_neither_count() -> None:
    # Every count is met, and every one of them is of before the change: the
    # platform has yet to look at it. Read as an arrival, the change is judged by
    # minutes it was not in force for.
    Scenario() \
        .given(every_replica := SOME_FLEET_SIZE) \
        .when(
            lambda: RolloutProgress(
                replicas_wanted=every_replica,
                replicas_serving=every_replica,
                replicas_updated=every_replica,
                is_awaiting_the_platform=True
            )
        ) \
        .then(all_of(
            _it_reports_converged(expected=False),
            _it_has_every_replica_it_asked_for(expected=False)
        ))


@pytest.mark.unit
def test_replicas_that_only_exist_have_arrived_by_neither_count() -> None:
    # A platform counts a replica from the moment it is created. One still starting
    # serves nobody, so a change judged by those minutes is judged before it could
    # have helped - and a mitigation that works is refuted and put back.
    Scenario() \
        .given(one_still_starting := 1) \
        .when(
            lambda: RolloutProgress(
                replicas_wanted=SOME_FLEET_SIZE,
                replicas_serving=SOME_FLEET_SIZE,
                replicas_updated=SOME_FLEET_SIZE,
                replicas_unavailable=one_still_starting
            )
        ) \
        .then(all_of(
            _it_reports_converged(expected=False),
            _it_has_every_replica_it_asked_for(expected=False),
            _it_has_every_replica_updated(expected=True)
        ))


@pytest.mark.unit
@pytest.mark.parametrize(("serving", "updated", "awaiting"), [
    (SOME_FLEET_SIZE, HALF_OF_IT, False),
    (0, 0, False),
    (SOME_FLEET_SIZE, SOME_FLEET_SIZE, True)
], ids=["split", "nothing-running", "not-looked-at"])
def test_a_fleet_not_all_on_the_new_revision_does_not_have_every_replica_updated(
        serving: int, updated: int, *, awaiting: bool) -> None:
    Scenario() \
        .when(
            lambda: RolloutProgress(
                replicas_wanted=SOME_FLEET_SIZE,
                replicas_serving=serving,
                replicas_updated=updated,
                is_awaiting_the_platform=awaiting
            )
        ) \
        .then(_it_has_every_replica_updated(expected=False))


@pytest.mark.unit
@pytest.mark.parametrize(("progress", "standing"), [
    pytest.param(RolloutProgress(replicas_wanted=SOME_FLEET_SIZE, replicas_serving=SOME_FLEET_SIZE,
                                 replicas_updated=SOME_FLEET_SIZE, is_awaiting_the_platform=True),
                 RolloutStanding.NOT_LOOKED_AT, id="not-looked-at"),
    pytest.param(RolloutProgress(replicas_wanted=SOME_FLEET_SIZE, replicas_serving=0,
                                 replicas_updated=0),
                 RolloutStanding.NOTHING_RUNNING, id="nothing-running"),
    pytest.param(RolloutProgress(replicas_wanted=0, replicas_serving=0, replicas_updated=0),
                 RolloutStanding.NOTHING_RUNNING, id="asked-to-run-nothing"),
    pytest.param(RolloutProgress(replicas_wanted=SOME_FLEET_SIZE, replicas_serving=SOME_FLEET_SIZE,
                                 replicas_updated=SOME_FLEET_SIZE),
                 RolloutStanding.CONVERGED, id="converged"),
    pytest.param(RolloutProgress(replicas_wanted=SOME_FLEET_SIZE, replicas_serving=SOME_FLEET_SIZE,
                                 replicas_updated=SOME_FLEET_SIZE, replicas_unavailable=1),
                 RolloutStanding.NOT_ALL_AVAILABLE, id="not-all-available"),
    pytest.param(RolloutProgress(replicas_wanted=SOME_FLEET_SIZE, replicas_serving=SOME_FLEET_SIZE,
                                 replicas_updated=HALF_OF_IT),
                 RolloutStanding.CONVERGING, id="converging"),
    pytest.param(RolloutProgress(replicas_wanted=SOME_FLEET_SIZE, replicas_serving=SOME_FLEET_SIZE,
                                 replicas_updated=HALF_OF_IT, replicas_unavailable=1),
                 RolloutStanding.CONVERGING, id="converging-with-one-unavailable")
])
def test_how_far_a_rollout_has_got_is_one_of_five_answers(progress: RolloutProgress,
                                                          standing: RolloutStanding) -> None:
    # The model that weighs a rollout and the people who read of it are told in
    # different words, and have to be told the same thing. A change the platform
    # has yet to look at comes before every count, since each count is of before
    # it; and nothing running comes before converged, since a deployment asked to
    # run nothing is both.
    Scenario() \
        .given(progress) \
        .when(lambda: progress.standing) \
        .then(the_answer_was(standing))


@pytest.mark.unit
def test_an_ordinary_rollout_is_written_without_what_there_is_nothing_to_say_of() -> None:
    # Looked at by the platform, with no replica unavailable: what nearly every
    # rollout is, and how one was written before either could be said. A row or an
    # answer kept then and one kept now are alike.
    Scenario() \
        .given(
            some_progress := RolloutProgress(
                replicas_wanted=SOME_FLEET_SIZE,
                replicas_serving=SOME_FLEET_SIZE,
                replicas_updated=HALF_OF_IT
            )
        ) \
        .when(lambda: some_progress.model_dump(mode="json")) \
        .then(the_answer_was({
            "replicas_wanted": SOME_FLEET_SIZE,
            "replicas_serving": SOME_FLEET_SIZE,
            "replicas_updated": HALF_OF_IT,
            "is_paused": False,
            "has_failed": False
        }))


@pytest.mark.unit
@pytest.mark.parametrize("unavailable", [0, HALF_OF_IT], ids=["all-available", "some-unavailable"])
@pytest.mark.parametrize("awaiting", [True, False], ids=["not-looked-at", "looked-at"])
def test_a_rollout_read_back_is_the_one_written(unavailable: int, *, awaiting: bool) -> None:
    # Across the wire and out of a stored row alike. Looked at, and none
    # unavailable, are written by saying nothing, so a row from before either field
    # reads as one that says both.
    some_progress = RolloutProgress(
        replicas_wanted=SOME_FLEET_SIZE,
        replicas_serving=SOME_FLEET_SIZE,
        replicas_updated=HALF_OF_IT,
        replicas_unavailable=unavailable,
        is_awaiting_the_platform=awaiting
    )

    Scenario() \
        .given(written := some_progress.model_dump_json()) \
        .when(lambda: RolloutProgress.model_validate_json(written)) \
        .then(the_answer_was(some_progress))


@pytest.mark.unit
@pytest.mark.parametrize(("last_sync", "written"), [
    pytest.param(PlatformSync.UNDER_WAY, {"last_sync": "under-way"}, id="under-way"),
    pytest.param(PlatformSync.NOT_APPLIED, {"last_sync": "not-applied"}, id="not-applied"),
    pytest.param(None, {}, id="nothing-to-say")
])
def test_a_sync_is_written_only_where_there_is_something_to_say_of_it(
        last_sync: PlatformSync | None, written: dict[str, str]) -> None:
    # A row or an answer kept before this was read, and one kept since, are the same.
    Scenario() \
        .given(progress := RolloutProgress(replicas_wanted=1, replicas_serving=1,
                                           replicas_updated=1, last_sync=last_sync)) \
        .when(lambda: {field: said for field, said in progress.model_dump(mode="json").items()
                       if field == "last_sync"}) \
        .then(the_answer_was(written))


@pytest.mark.unit
def test_a_deployment_still_short_of_the_replicas_it_was_told_to_run() -> None:
    # The other arrival, and the one a scale-out waits for. Doubling a fleet from
    # six to twelve is accepted the moment the count is written, and the six new
    # replicas take as long as they take to start. A caller measuring in between
    # is measuring a service that has not yet been given the capacity - so a
    # recovery read off those minutes is read off the shortage the action was
    # meant to end.
    #
    # Separate from `has_converged`, because they are different comparisons and a
    # single answer would be wrong for one action or the other: every replica here
    # is on the right revision, so a rollback would be finished, and a scale-out
    # is only half done.
    Scenario() \
        .given(
            it_was_told_to_double := SOME_FLEET_SIZE * 2
        ) \
        .when(
            lambda: RolloutProgress(
                replicas_wanted=it_was_told_to_double,
                replicas_serving=SOME_FLEET_SIZE,
                replicas_updated=SOME_FLEET_SIZE
            )
        ) \
        .then(all_of(
            _it_has_every_replica_it_asked_for(expected=False),
            _it_reports_converged(expected=True)
        ))


@pytest.mark.unit
def test_a_deployment_running_every_replica_it_was_told_to_has_them_all() -> None:
    # What a scale-out's clock starts on. More than asked for also counts, for the
    # reason more updated than serving counts: a controller that overshot while
    # settling has still given the service the capacity, and a rule written as
    # equality would wait out a surge that already answered the question.
    Scenario() \
        .given(
            one_more_than_it_asked_for := SOME_FLEET_SIZE + 1
        ) \
        .when(
            lambda: RolloutProgress(
                replicas_wanted=SOME_FLEET_SIZE,
                replicas_serving=one_more_than_it_asked_for,
                replicas_updated=one_more_than_it_asked_for
            )
        ) \
        .then(
            _it_has_every_replica_it_asked_for(expected=True)
        )


@pytest.mark.unit
def test_a_rolling_update_the_platform_has_stopped_says_so() -> None:
    # The third thing a caller needs, and the one that gives the wait an end
    # without anybody naming a length. Waiting for a change to arrive has to stop
    # somewhere: a deployment nobody is converging never satisfies either count
    # above, so a caller holding only those would poll until its lease expired and
    # leave the change applied for another worker to find.
    #
    # Paused is a state and not a duration, which is the whole reason this is the
    # right signal. "How long is too long for a rollout" is a judgement §16 keeps
    # out of the read tier precisely because it cannot be made from a replica
    # count and a timestamp - but "the platform has stopped converging this" is
    # something the platform states, and reading it is the same move as reading
    # the replica count instead of guessing at convergence.
    #
    # Neither count is satisfied here, and that is the point rather than an
    # accident of the fixture: three of six replicas updated and three short of
    # the six asked for. Both answers stay False and the caller still learns that
    # waiting is over.
    Scenario() \
        .given(
            the_platform_has_stopped_converging_it := True
        ) \
        .when(
            lambda: RolloutProgress(
                replicas_wanted=SOME_FLEET_SIZE,
                replicas_serving=HALF_OF_IT,
                replicas_updated=HALF_OF_IT,
                is_paused=the_platform_has_stopped_converging_it
            )
        ) \
        .then(all_of(
            _it_is_paused(expected=True),
            _it_reports_converged(expected=True),
            _it_has_every_replica_it_asked_for(expected=False)
        ))


@pytest.mark.unit
def test_a_rollout_nobody_stopped_is_not_reported_as_paused() -> None:
    # Defaulted rather than required, and the default is the ordinary state. The
    # read tier answers this off `spec.paused`, which is absent from a manifest
    # nobody has interrupted - so "the field was not there" and "the rollout is
    # running" have to be the same answer, or every deployment in the estate would
    # read as stopped.
    Scenario() \
        .given(
            nobody_has_touched_it := SOME_FLEET_SIZE
        ) \
        .when(
            lambda: RolloutProgress(
                replicas_wanted=nobody_has_touched_it,
                replicas_serving=nobody_has_touched_it,
                replicas_updated=nobody_has_touched_it
            )
        ) \
        .then(
            _it_is_paused(expected=False)
        )


@pytest.mark.unit
def test_a_deployment_the_platform_cannot_finish_says_so() -> None:
    # The other state that ends a wait without a figure, and the only one a
    # scale-out can be given. A pause says nothing about the replicas a scale-out
    # asked for - the deployment controller goes on scaling a paused Deployment -
    # but a platform that cannot create them, or has run past the deadline the
    # Deployment declares, says so in its own words. Kubernetes calls that a
    # failed Deployment.
    #
    # Separate from paused rather than folded into it, because the two end
    # different waits: a rollback is held by either, a scale-out only by this.
    Scenario() \
        .given(
            the_platform_cannot_finish_it := True
        ) \
        .when(
            lambda: RolloutProgress(
                replicas_wanted=SOME_FLEET_SIZE,
                replicas_serving=HALF_OF_IT,
                replicas_updated=HALF_OF_IT,
                has_failed=the_platform_cannot_finish_it
            )
        ) \
        .then(all_of(
            _it_has_failed(expected=True),
            _it_is_paused(expected=False)
        ))


@pytest.mark.unit
def test_a_deployment_nobody_reported_failing_has_not_failed() -> None:
    # Defaulted for the reason paused is: the read tier answers this off the
    # Deployment's conditions, and a Deployment nothing has gone wrong with
    # carries none that say so. "Nothing reported" and "nothing failed" have to be
    # one answer, or every deployment in the estate would read as failed.
    Scenario() \
        .given(
            nobody_has_touched_it := SOME_FLEET_SIZE
        ) \
        .when(
            lambda: RolloutProgress(
                replicas_wanted=nobody_has_touched_it,
                replicas_serving=nobody_has_touched_it,
                replicas_updated=nobody_has_touched_it
            )
        ) \
        .then(
            _it_has_failed(expected=False)
        )


@pytest.mark.unit
def test_a_count_the_platform_gave_as_negative_is_refused() -> None:
    # Nothing a platform reports should be negative, and the answer that must
    # never be reached by arithmetic on nonsense is that the change arrived.
    # Refusing here is how a malformed count becomes an error a caller handles
    # rather than a confirmation it acts on.
    Scenario() \
        .given(
            a_count_that_cannot_be := -1
        ) \
        .when(
            attempting(
                lambda: RolloutProgress(
                    replicas_wanted=SOME_FLEET_SIZE,
                    replicas_serving=SOME_FLEET_SIZE,
                    replicas_updated=a_count_that_cannot_be
                )
            )
        ) \
        .then(
            an_error_was_raised(ValidationError)
        )


@pytest.mark.unit
@pytest.mark.parametrize(("going_out", "before_it", "expected"), [
    pytest.param(SOME_REVISION, SOME_REVISION, True, id="one-revision-twice"),
    pytest.param(SOME_REVISION, ANOTHER_REVISION, False, id="two-revisions"),
    pytest.param(SOME_REVISION, None, False, id="nothing-before-it"),
    pytest.param(None, None, False, id="no-deploy-on-record")
])
def test_a_rollout_says_whether_the_two_deployments_it_is_between_are_of_one_revision(
        going_out: str | None, before_it: str | None, *, expected: bool) -> None:
    # What its readers say of the two turns on it: a comparison of a revision
    # with itself shows nothing. A deployment the history does not hold is of no
    # known revision, so two of those are not the same.
    Scenario() \
        .given(
            account := RolloutAccount(progress=a_half_updated_fleet(),
                                      going_out=_a_deploy_of(going_out),
                                      before_it=_a_deploy_of(before_it))
        ) \
        .when(
            lambda: account.is_between_deployments_of_one_revision
        ) \
        .then(
            the_answer_was(expected)
        )


@pytest.mark.unit
@pytest.mark.parametrize(("updated", "replaced_alike", "expected"), [
    pytest.param(HALF_OF_IT, 0, HALF_OF_IT, id="a-new-revision"),
    pytest.param(HALF_OF_IT, HALF_OF_IT, 0, id="a-restart"),
    pytest.param(0, HALF_OF_IT, HALF_OF_IT, id="a-new-revision-restarted-half-way"),
    # A deployment being scaled out reports new replicas as updated before it
    # reports them as serving.
    pytest.param(SOME_FLEET_SIZE + 1, 0, 0, id="more-updated-than-serving")
])
def test_a_replica_replaced_by_one_alike_is_not_on_the_deployment_before(
        updated: int, replaced_alike: int, expected: int) -> None:
    # The count a reader names the older revision beside. A restart's replicas
    # are not on it, however few of them the platform has replaced.
    Scenario() \
        .given(
            account := RolloutAccount(
                progress=RolloutProgress(replicas_wanted=SOME_FLEET_SIZE,
                                         replicas_serving=SOME_FLEET_SIZE,
                                         replicas_updated=updated),
                going_out=_a_deploy_of(SOME_REVISION),
                before_it=_a_deploy_of(ANOTHER_REVISION),
                replicas_replaced_alike=replaced_alike)
        ) \
        .when(
            lambda: account.replicas_on_the_deployment_before
        ) \
        .then(
            the_answer_was(expected)
        )


@pytest.mark.unit
def test_a_rollout_that_replaces_no_replica_by_one_alike_is_written_as_it_always_was() -> None:
    # What a stored account and the tier's ordinary answer are, byte for byte.
    Scenario() \
        .given(
            account := RolloutAccount(progress=a_half_updated_fleet(),
                                      going_out=_a_deploy_of(SOME_REVISION),
                                      before_it=_a_deploy_of(ANOTHER_REVISION))
        ) \
        .when(
            lambda: set(account.model_dump(mode="json"))
        ) \
        .then(
            the_answer_was({"progress", "going_out", "before_it"})
        )


@pytest.mark.unit
def test_an_account_kept_before_a_replica_could_be_replaced_by_one_alike_has_none() -> None:
    Scenario() \
        .given(
            kept := {"progress": a_half_updated_fleet().model_dump(mode="json"),
                     "going_out": None, "before_it": None}
        ) \
        .when(
            lambda: RolloutAccount.model_validate(kept).replicas_replaced_alike
        ) \
        .then(
            the_answer_was(0)
        )


def a_half_updated_fleet() -> RolloutProgress:
    return RolloutProgress(replicas_wanted=SOME_FLEET_SIZE,
                           replicas_serving=SOME_FLEET_SIZE,
                           replicas_updated=HALF_OF_IT)


def _a_deploy_of(revision: str | None) -> ChangeEvent | None:
    """A deploy of `revision`, or none where the history holds none."""
    if revision is None:
        return None

    return ChangeEvent(kind=ChangeKind.DEPLOY, occurred_at=parse_iso("2026-08-20T11:05:00Z"),
                       reference=revision, summary="dont care")


def _it_is_paused(*, expected: bool) -> Assertion[RolloutProgress]:
    """That the model reports whether the platform has stopped converging it."""
    def it_is_paused(progress: RolloutProgress) -> bool:
        if progress.is_paused is not expected:
            raise AssertionError(
                f"Expected paused [{expected}], and it answered "
                f"[{progress.is_paused}]."
            )

        return True

    return it_is_paused


def _it_has_failed(*, expected: bool) -> Assertion[RolloutProgress]:
    """That the model reports whether the platform says it cannot finish."""
    def it_has_failed(progress: RolloutProgress) -> bool:
        if progress.has_failed is not expected:
            raise AssertionError(
                f"Expected failed [{expected}], and it answered "
                f"[{progress.has_failed}]."
            )

        return True

    return it_has_failed


def _it_reports_converged(*, expected: bool) -> Assertion[RolloutProgress]:
    """That the model's answer about the revision arriving came back this way."""
    def it_reports_converged(progress: RolloutProgress) -> bool:
        if progress.has_converged is not expected:
            raise AssertionError(
                f"Expected converged [{expected}] for "
                f"[{progress.replicas_updated}] of [{progress.replicas_serving}] "
                f"replicas updated, and it answered [{progress.has_converged}]."
            )

        return True

    return it_reports_converged


def _it_has_every_replica_updated(*, expected: bool) -> Assertion[RolloutProgress]:
    """That the model's answer about every replica being on the revision, available
    or not, came back this way."""
    def it_has_every_replica_updated(progress: RolloutProgress) -> bool:
        if progress.has_every_replica_updated is not expected:
            raise AssertionError(
                f"Expected every replica updated [{expected}] for "
                f"[{progress.replicas_updated}] of [{progress.replicas_serving}], and it "
                f"answered [{progress.has_every_replica_updated}]."
            )

        return True

    return it_has_every_replica_updated


def _it_has_every_replica_it_asked_for(*, expected: bool) -> Assertion[RolloutProgress]:
    """That the model's answer about the capacity arriving came back this way.

    A different question from `_it_reports_converged` and asserted separately,
    because the two can disagree on one window - a fleet wholly on the new
    revision and still short of the count it was told to run is both finished and
    unfinished, depending on which action is waiting.
    """
    def it_has_every_replica_it_asked_for(progress: RolloutProgress) -> bool:
        if progress.has_every_replica_it_asked_for is not expected:
            raise AssertionError(
                f"Expected [{expected}] for [{progress.replicas_serving}] of "
                f"[{progress.replicas_wanted}] replicas running, and it answered "
                f"[{progress.has_every_replica_it_asked_for}]."
            )

        return True

    return it_has_every_replica_it_asked_for

"""The channel that says whether the deployment finished arriving.

The Investigator's sixth, and the third that is not a window over time. Whether
a rollout converged is a fact about the deployment running now, so there is
nothing to date, nothing to widen and no reading to record - and, like the
register, nothing for a model to name: the service is the incident's.

The read tier answers with a value - the counts, the revision going out and the
one before it - and the words the model reads are this channel's. They describe
and do not judge: a deployment part way through a rollout is the ordinary
condition of every deployment for a minute or two, and whether this one has
been too long is the reader's to weigh against an onset the channel has never
seen.

Its silence is not evidence, so it reports rather than raises, and here that
matters more than anywhere else in the tier. The answer this channel gives most
often is that the deployment converged, which *rules a mode out* - so a failure
that arrived looking like an answer would not merely be a gap, it would be read
as the finding that sends a walk back to blame the revision.

What came back is published too, as the value it is, so the account of the
incident says it in its own words rather than in these.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any
from unittest.mock import create_autospec

import pytest
from agent_runtime import ToolCall
from argus_testkit import Assertion, Scenario, all_of
from core import new_id, parse_iso
from evidence_contract import ChangeEvent, ChangeKind, RolloutAccount, RolloutProgress
from incident_events import IncidentEvent, Narrator, Publisher, RolloutRead
from investigation_agent.retrieval import RolloutFetcher
from investigation_agent.tools.rollouts import ROLLOUT_TOOL, read_the_rollout

from investigation_agent_test.framework.assertions.answers import (
    it_was_served,
    nothing_was_recorded_as_read,
    the_answer_mentions,
)
from investigation_agent_test.framework.failures import ChannelFailed

SOME_SERVICE = "io-shop"
SOME_CALL = ToolCall(id="call-1", name=ROLLOUT_TOOL, arguments={})
DONT_CARE_NARRATOR = Narrator(new_id(), create_autospec(Publisher, instance=True))

THE_REVISION_BEING_ROLLED_OUT = "9c1f0ab2d4e6f8a0b2c4d6e8fa0b2c4d6e8fa0b2"
THE_REVISION_STILL_SERVING = "544cef36a8eaf45c5b030c3d5c21473d8176cef3"

WHEN_IT_LANDED = "2026-08-20T11:05:00Z"
WHEN_THE_ONE_BEFORE_IT_LANDED = "2026-08-20T10:05:00Z"

# Six replicas, three of them updated: the split this channel exists to report,
# and the point at which an in-flight incompatibility fails the most requests.
SOME_FLEET_SIZE = 6
HALF_OF_IT = 3

# Words a channel that had drawn a conclusion would use. Asserted against
# rather than for, because the failure this guards is an answer that reads as a
# verdict - and a verdict here would be one reached from a replica count and a
# timestamp.
VERDICTS_IT_MAY_NOT_REACH = ("fault", "stuck", "wrong", "unhealthy", "dangerous")


@pytest.mark.unit
def test_a_rollout_that_has_not_finished_names_both_revisions_and_the_split() -> None:
    # The answer the mode turns on. A reader holding it can say that neither
    # revision is the subject - both are serving - which no other channel can
    # tell them.
    Scenario() \
        .given(platform := a_platform_reporting(a_split_fleet())) \
        .when(lambda: read_the_rollout(SOME_CALL, SOME_SERVICE, platform, DONT_CARE_NARRATOR)) \
        .then(all_of(
            the_answer_mentions("not converged"),
            the_answer_mentions(THE_REVISION_BEING_ROLLED_OUT),
            the_answer_mentions(THE_REVISION_STILL_SERVING),
            the_answer_mentions(f"{HALF_OF_IT} of {SOME_FLEET_SIZE}"),
            it_was_served()
        ))


@pytest.mark.unit
def test_a_split_between_two_deployments_of_one_revision_says_what_changed_between_them() -> None:
    # An image edited on the platform and not in the repository. "3 are running X
    # and 3 are still running X" is true and reads as no split at all, and a model
    # sent to compare the revisions finds nothing.
    Scenario() \
        .given(platform := a_platform_reporting(RolloutAccount(
            progress=a_half_updated_progress(),
            going_out=a_deploy_being_rolled_out(),
            before_it=a_deploy_being_rolled_out().model_copy(
                update={"occurred_at": parse_iso(WHEN_THE_ONE_BEFORE_IT_LANDED)})))) \
        .when(lambda: read_the_rollout(SOME_CALL, SOME_SERVICE, platform, DONT_CARE_NARRATOR)) \
        .then(the_answer_mentions(
            "Both deployments are of the same revision: what changed between them is the "
            "application's own settings on the deployment platform, which no comparison of "
            "revisions can show."
        ))


@pytest.mark.unit
def test_a_split_between_two_revisions_is_said_as_the_model_has_always_read_it() -> None:
    # Pinned whole: a rewording of what a recorded walk was answered in is a
    # re-record.
    Scenario() \
        .given(platform := a_platform_reporting(a_split_fleet())) \
        .when(lambda: read_the_rollout(SOME_CALL, SOME_SERVICE, platform, DONT_CARE_NARRATOR)) \
        .then(_the_answer_is(
            f"Deployment of {SOME_SERVICE} has not converged: {HALF_OF_IT} of "
            f"{SOME_FLEET_SIZE} replicas are running revision "
            f"[{THE_REVISION_BEING_ROLLED_OUT}], and {SOME_FLEET_SIZE - HALF_OF_IT} are "
            f"still running revision [{THE_REVISION_STILL_SERVING}].\n"
            f"The revision it is converging on was deployed at {WHEN_IT_LANDED}, which is "
            f"when the replicas first differed."
        ))


@pytest.mark.unit
def test_a_split_fleet_larger_than_its_deployment_says_the_deployment_s_size() -> None:
    # A rolling update runs more replicas than the deployment is sized for
    # while it surges. Said as "3 of 6" alone, a reader takes six for the fleet
    # the rollout finishes with, and the fleet is three.
    some_size = 3

    Scenario() \
        .given(platform := a_platform_reporting(RolloutAccount(
            progress=RolloutProgress(replicas_wanted=some_size,
                                     replicas_serving=SOME_FLEET_SIZE,
                                     replicas_updated=HALF_OF_IT),
            going_out=a_deploy_being_rolled_out(), before_it=a_deploy_still_serving()))) \
        .when(lambda: read_the_rollout(SOME_CALL, SOME_SERVICE, platform, DONT_CARE_NARRATOR)) \
        .then(all_of(
            the_answer_mentions(f"{HALF_OF_IT} of {SOME_FLEET_SIZE}"),
            the_answer_mentions(f"The deployment is sized for {some_size} replicas")
        ))


@pytest.mark.unit
def test_a_split_fleet_running_its_deployment_s_size_says_no_size_beside_it() -> None:
    # Where the counts agree, the size is the count already said.
    Scenario() \
        .given(platform := a_platform_reporting(a_split_fleet())) \
        .when(lambda: read_the_rollout(SOME_CALL, SOME_SERVICE, platform, DONT_CARE_NARRATOR)) \
        .then(_the_answer_does_not_mention("sized for"))


@pytest.mark.unit
@pytest.mark.parametrize("on_record", [True, False], ids=["named", "not-on-record"])
def test_a_converged_deployment_of_one_replica_is_said_in_the_singular(*, on_record: bool) -> None:
    # "all 1 replicas are running" is the line a reader stops at.
    Scenario() \
        .given(platform := a_platform_reporting(RolloutAccount(
            progress=RolloutProgress(replicas_wanted=1, replicas_serving=1, replicas_updated=1),
            going_out=a_deploy_being_rolled_out() if on_record else None, before_it=None))) \
        .when(lambda: read_the_rollout(SOME_CALL, SOME_SERVICE, platform, DONT_CARE_NARRATOR)) \
        .then(the_answer_mentions("has converged: its 1 replica is running"))


@pytest.mark.unit
def test_a_split_fleet_with_one_replica_on_each_side_is_said_in_the_singular() -> None:
    # A deployment of one surging to its replacement: one replica on each
    # revision, and a size of one.
    Scenario() \
        .given(platform := a_platform_reporting(RolloutAccount(
            progress=RolloutProgress(replicas_wanted=1, replicas_serving=2, replicas_updated=1),
            going_out=a_deploy_being_rolled_out(), before_it=a_deploy_still_serving()))) \
        .when(lambda: read_the_rollout(SOME_CALL, SOME_SERVICE, platform, DONT_CARE_NARRATOR)) \
        .then(all_of(
            the_answer_mentions("1 of 2 replicas is running"),
            the_answer_mentions("and 1 is still running"),
            the_answer_mentions("The deployment is sized for 1 replica.")
        ))


@pytest.mark.unit
def test_a_converged_deployment_is_said_as_the_model_has_always_read_it() -> None:
    # The ordinary answer, and evidence rather than a blank: a reader weighing a
    # deploy at the onset has been told it is not half-applied, which rules the
    # mode out and leaves the revision itself as the subject. Pinned whole,
    # because these are the words every recorded walk was answered in, and a
    # rewording is a re-record. Unfenced: the whole answer is Argus's sentence,
    # and the platform's revision it quotes is covered by the brief.
    Scenario() \
        .given(platform := a_platform_reporting(a_converged_fleet())) \
        .when(lambda: read_the_rollout(SOME_CALL, SOME_SERVICE, platform, DONT_CARE_NARRATOR)) \
        .then(all_of(
            _the_answer_is(
                f"Deployment of {SOME_SERVICE} has converged: all {SOME_FLEET_SIZE} "
                f"replicas are running revision [{THE_REVISION_BEING_ROLLED_OUT}], "
                f"deployed at {WHEN_IT_LANDED}."),
            it_was_served()
        ))


@pytest.mark.unit
def test_a_converged_deployment_with_no_deploy_on_record_names_no_revision() -> None:
    # Every replica runs the same revision and the history holds none to name
    # it by - said, rather than a revision guessed at.
    Scenario() \
        .given(platform := a_platform_reporting(RolloutAccount(
            progress=a_converged_progress(), going_out=None, before_it=None))) \
        .when(lambda: read_the_rollout(SOME_CALL, SOME_SERVICE, platform, DONT_CARE_NARRATOR)) \
        .then(all_of(
            the_answer_mentions("has converged"),
            the_answer_mentions("nothing here names which")
        ))


@pytest.mark.unit
def test_a_paused_rolling_update_is_reported_as_paused() -> None:
    # Why it is not progressing, which is a different fact from that it has not
    # progressed - and the one that says a person stopped it rather than that
    # the platform is slow.
    Scenario() \
        .given(platform := a_platform_reporting(a_split_fleet(paused=True))) \
        .when(lambda: read_the_rollout(SOME_CALL, SOME_SERVICE, platform, DONT_CARE_NARRATOR)) \
        .then(the_answer_mentions("paused"))


@pytest.mark.unit
def test_the_answer_says_when_the_deployment_landed() -> None:
    # Said rather than counted from: the tier has no clock, and a reader
    # holding an onset can do the arithmetic. Without it a split fleet is a
    # state with no duration, which reads the same two minutes and two hours
    # into a rollout.
    Scenario() \
        .given(platform := a_platform_reporting(a_split_fleet())) \
        .when(lambda: read_the_rollout(SOME_CALL, SOME_SERVICE, platform, DONT_CARE_NARRATOR)) \
        .then(the_answer_mentions(WHEN_IT_LANDED))


@pytest.mark.unit
def test_a_split_fleet_with_nothing_deployed_before_it_says_the_older_revision_is_unknown() -> None:
    # The replicas that have not updated are running *something*. Said rather
    # than left out: a reader told only about the new revision would read the
    # split as a count with no second subject.
    Scenario() \
        .given(platform := a_platform_reporting(RolloutAccount(
            progress=a_half_updated_progress(), going_out=a_deploy_being_rolled_out(),
            before_it=None))) \
        .when(lambda: read_the_rollout(SOME_CALL, SOME_SERVICE, platform, DONT_CARE_NARRATOR)) \
        .then(all_of(
            the_answer_mentions("not converged"),
            the_answer_mentions("no earlier deployment")
        ))


@pytest.mark.unit
def test_a_change_the_platform_has_not_looked_at_is_said_to_be_not_known_yet() -> None:
    # Every count here is of before the change, so none is said: "all 6 replicas"
    # beside a revision none of them may be running is evidence nobody has. The
    # pause is what the change itself asked for, and is said.
    Scenario() \
        .given(platform := a_platform_reporting(RolloutAccount(
            progress=RolloutProgress(replicas_wanted=SOME_FLEET_SIZE,
                                     replicas_serving=SOME_FLEET_SIZE,
                                     replicas_updated=SOME_FLEET_SIZE,
                                     is_paused=True,
                                     is_awaiting_the_platform=True),
            going_out=a_deploy_being_rolled_out(), before_it=a_deploy_still_serving()))) \
        .when(lambda: read_the_rollout(SOME_CALL, SOME_SERVICE, platform, DONT_CARE_NARRATOR)) \
        .then(all_of(
            the_answer_mentions(
                f"How far the latest change to the deployment of {SOME_SERVICE} has got "
                f"is not known yet"),
            the_answer_mentions("paused"),
            the_answer_mentions(
                f"The latest deployment in the history is of revision "
                f"[{THE_REVISION_BEING_ROLLED_OUT}], deployed at {WHEN_IT_LANDED}."),
            _the_answer_does_not_mention("converged:"),
            _the_answer_does_not_mention(f"{SOME_FLEET_SIZE} replicas"),
            _the_answer_reaches_no_verdict(),
            it_was_served()
        ))


@pytest.mark.unit
def test_a_change_not_looked_at_with_no_deploy_on_record_names_no_revision() -> None:
    Scenario() \
        .given(platform := a_platform_reporting(RolloutAccount(
            progress=RolloutProgress(replicas_wanted=SOME_FLEET_SIZE,
                                     replicas_serving=SOME_FLEET_SIZE,
                                     replicas_updated=SOME_FLEET_SIZE,
                                     is_awaiting_the_platform=True),
            going_out=None, before_it=None))) \
        .when(lambda: read_the_rollout(SOME_CALL, SOME_SERVICE, platform, DONT_CARE_NARRATOR)) \
        .then(all_of(
            the_answer_mentions("is not known yet"),
            _the_answer_does_not_mention("revision [")
        ))


@pytest.mark.unit
@pytest.mark.parametrize(("unavailable", "said_as"), [
    (1, "1 replica is not available"),
    (2, "2 replicas are not available")
], ids=["one", "more"])
@pytest.mark.parametrize("on_record", [True, False], ids=["named", "not-on-record"])
def test_a_fleet_on_one_revision_with_replicas_not_available_is_not_said_to_have_converged(
        unavailable: int, said_as: str, *, on_record: bool) -> None:
    # "All 6 replicas are running" of a fleet still starting is evidence nobody has,
    # and "not converged" would name a rollout where one replica may have stopped
    # answering long after it. What is known is said: one revision, and how many of
    # its replicas are not there to serve.
    Scenario() \
        .given(platform := a_platform_reporting(RolloutAccount(
            progress=RolloutProgress(replicas_wanted=SOME_FLEET_SIZE,
                                     replicas_serving=SOME_FLEET_SIZE,
                                     replicas_updated=SOME_FLEET_SIZE,
                                     replicas_unavailable=unavailable),
            going_out=a_deploy_being_rolled_out() if on_record else None, before_it=None))) \
        .when(lambda: read_the_rollout(SOME_CALL, SOME_SERVICE, platform, DONT_CARE_NARRATOR)) \
        .then(all_of(
            the_answer_mentions(f"No replica of the deployment of {SOME_SERVICE} is still "
                                f"running an earlier revision"),
            the_answer_mentions(said_as),
            the_answer_mentions(
                f"The revision it is on is [{THE_REVISION_BEING_ROLLED_OUT}], deployed at "
                f"{WHEN_IT_LANDED}." if on_record else "holds no deployment at all"),
            _the_answer_does_not_mention("converged"),
            _the_answer_does_not_mention(f"all {SOME_FLEET_SIZE}"),
            _the_answer_reaches_no_verdict(),
            it_was_served()
        ))


@pytest.mark.unit
def test_a_deployment_with_nothing_running_is_said_as_that_and_not_as_a_split() -> None:
    # "0 of 0 replicas are running" one revision "and 0" the other, with the minute
    # they first differed, tells of two versions where there is none.
    Scenario() \
        .given(platform := a_platform_reporting(RolloutAccount(
            progress=RolloutProgress(replicas_wanted=SOME_FLEET_SIZE, replicas_serving=0,
                                     replicas_updated=0, replicas_unavailable=SOME_FLEET_SIZE,
                                     is_paused=True),
            going_out=a_deploy_being_rolled_out(), before_it=a_deploy_still_serving()))) \
        .when(lambda: read_the_rollout(SOME_CALL, SOME_SERVICE, platform, DONT_CARE_NARRATOR)) \
        .then(all_of(
            the_answer_mentions(f"No replica of the deployment of {SOME_SERVICE} is running."),
            the_answer_mentions(f"The deployment is sized for {SOME_FLEET_SIZE} replicas."),
            the_answer_mentions(f"{SOME_FLEET_SIZE} replicas are not available"),
            the_answer_mentions("paused"),
            the_answer_mentions(THE_REVISION_BEING_ROLLED_OUT),
            the_answer_mentions(WHEN_IT_LANDED),
            _the_answer_does_not_mention("0 of 0"),
            _the_answer_does_not_mention("differed"),
            _the_answer_does_not_mention(THE_REVISION_STILL_SERVING),
            _the_answer_reaches_no_verdict(),
            it_was_served()
        ))


@pytest.mark.unit
def test_a_deployment_sized_for_nothing_is_not_said_to_run_all_of_none() -> None:
    Scenario() \
        .given(platform := a_platform_reporting(RolloutAccount(
            progress=RolloutProgress(replicas_wanted=0, replicas_serving=0, replicas_updated=0),
            going_out=None, before_it=None))) \
        .when(lambda: read_the_rollout(SOME_CALL, SOME_SERVICE, platform, DONT_CARE_NARRATOR)) \
        .then(all_of(
            the_answer_mentions(f"No replica of the deployment of {SOME_SERVICE} is running."),
            the_answer_mentions("The deployment is sized for 0 replicas."),
            _the_answer_does_not_mention("all 0"),
            _the_answer_does_not_mention("available"),
            _the_answer_does_not_mention("paused")
        ))


@pytest.mark.unit
def test_a_split_fleet_with_replicas_not_available_says_how_many() -> None:
    some_unavailable = 2

    Scenario() \
        .given(platform := a_platform_reporting(RolloutAccount(
            progress=RolloutProgress(replicas_wanted=SOME_FLEET_SIZE,
                                     replicas_serving=SOME_FLEET_SIZE,
                                     replicas_updated=HALF_OF_IT,
                                     replicas_unavailable=some_unavailable),
            going_out=a_deploy_being_rolled_out(), before_it=a_deploy_still_serving()))) \
        .when(lambda: read_the_rollout(SOME_CALL, SOME_SERVICE, platform, DONT_CARE_NARRATOR)) \
        .then(all_of(
            the_answer_mentions(f"{HALF_OF_IT} of {SOME_FLEET_SIZE}"),
            the_answer_mentions(f"{some_unavailable} replicas are not available"),
            _the_answer_reaches_no_verdict()
        ))


@pytest.mark.unit
def test_replicas_only_being_restarted_are_not_said_to_run_two_revisions() -> None:
    # Said as a split, a restart is two versions serving at once, and the rollback
    # that answers to is one nothing calls for. What the pods run is said as far as
    # the deployment declares it: a setting read from elsewhere may have changed.
    some_updated = 1

    Scenario() \
        .given(platform := a_platform_reporting(RolloutAccount(
            progress=RolloutProgress(replicas_wanted=SOME_FLEET_SIZE,
                                     replicas_serving=SOME_FLEET_SIZE,
                                     replicas_updated=some_updated),
            going_out=a_deploy_being_rolled_out(), before_it=a_deploy_still_serving(),
            replicas_replaced_alike=SOME_FLEET_SIZE - some_updated))) \
        .when(lambda: read_the_rollout(SOME_CALL, SOME_SERVICE, platform, DONT_CARE_NARRATOR)) \
        .then(all_of(
            _the_answer_is(
                f"The replicas of the deployment of {SOME_SERVICE} are being replaced: "
                f"{some_updated} of {SOME_FLEET_SIZE} so far. The deployment declares the same "
                f"images and settings for the new ones as for the ones they replace: what "
                f"differs is a restart, or which card they are held to.\n"
                f"The latest deployment in the history is of revision "
                f"[{THE_REVISION_BEING_ROLLED_OUT}], deployed at {WHEN_IT_LANDED}."
            ),
            _the_answer_reaches_no_verdict()
        ))


@pytest.mark.unit
def test_a_restart_part_way_through_says_its_size_its_pause_and_what_is_not_available() -> None:
    some_size = 3
    some_unavailable = 2

    Scenario() \
        .given(platform := a_platform_reporting(RolloutAccount(
            progress=RolloutProgress(replicas_wanted=some_size,
                                     replicas_serving=SOME_FLEET_SIZE,
                                     replicas_updated=HALF_OF_IT,
                                     replicas_unavailable=some_unavailable,
                                     is_paused=True),
            going_out=None, before_it=None,
            replicas_replaced_alike=SOME_FLEET_SIZE - HALF_OF_IT))) \
        .when(lambda: read_the_rollout(SOME_CALL, SOME_SERVICE, platform, DONT_CARE_NARRATOR)) \
        .then(all_of(
            the_answer_mentions(f"{HALF_OF_IT} of {SOME_FLEET_SIZE} so far"),
            the_answer_mentions(f"The deployment is sized for {some_size} replicas"),
            the_answer_mentions(f"{some_unavailable} replicas are not available"),
            the_answer_mentions("Its rolling update is paused"),
            _the_answer_does_not_mention("history")
        ))


@pytest.mark.unit
@pytest.mark.parametrize(("replaced_alike", "said_of_them"), [
    pytest.param(HALF_OF_IT, f"{HALF_OF_IT} are still to be replaced, by ones", id="some"),
    pytest.param(1, "1 is still to be replaced, by one", id="one")
])
def test_a_split_fleet_restarted_half_way_counts_each_replica_on_the_revision_it_runs(
        replaced_alike: int, said_of_them: str) -> None:
    # The platform counts a replica as updated only once it is on the newest
    # template, and after the restart none is: said from that count alone, all six
    # would be on the older revision.
    some_updated = HALF_OF_IT - replaced_alike

    Scenario() \
        .given(platform := a_platform_reporting(RolloutAccount(
            progress=RolloutProgress(replicas_wanted=SOME_FLEET_SIZE,
                                     replicas_serving=SOME_FLEET_SIZE,
                                     replicas_updated=some_updated),
            going_out=a_deploy_being_rolled_out(), before_it=a_deploy_still_serving(),
            replicas_replaced_alike=replaced_alike))) \
        .when(lambda: read_the_rollout(SOME_CALL, SOME_SERVICE, platform, DONT_CARE_NARRATOR)) \
        .then(all_of(
            the_answer_mentions(f"{HALF_OF_IT} of {SOME_FLEET_SIZE} replicas are running revision "
                                f"[{THE_REVISION_BEING_ROLLED_OUT}], and "
                                f"{SOME_FLEET_SIZE - HALF_OF_IT} are still running revision "
                                f"[{THE_REVISION_STILL_SERVING}]."),
            the_answer_mentions(f"Of the {HALF_OF_IT} on the later deployment, {said_of_them} "
                                f"declared with the same images and settings")
        ))


@pytest.mark.unit
@pytest.mark.parametrize("the_account", [
    pytest.param(lambda: a_split_fleet(), id="split"),
    pytest.param(lambda: a_converged_fleet(), id="converged")
])
def test_a_fleet_with_every_replica_available_says_nothing_of_it(
        the_account: Callable[[], RolloutAccount]) -> None:
    Scenario() \
        .given(platform := a_platform_reporting(the_account())) \
        .when(lambda: read_the_rollout(SOME_CALL, SOME_SERVICE, platform, DONT_CARE_NARRATOR)) \
        .then(_the_answer_does_not_mention("available"))


@pytest.mark.unit
def test_a_rollout_in_progress_is_described_and_not_judged() -> None:
    # Every deployment is part way through for a minute or two. Whether this one
    # has been too long is the reader's judgement, made against an onset this
    # channel has never seen.
    Scenario() \
        .given(platform := a_platform_reporting(a_split_fleet(paused=True))) \
        .when(lambda: read_the_rollout(SOME_CALL, SOME_SERVICE, platform, DONT_CARE_NARRATOR)) \
        .then(_the_answer_reaches_no_verdict())


@pytest.mark.unit
def test_a_platform_nobody_can_reach_is_reported_rather_than_ending_the_walk() -> None:
    # The register's case rather than the change channel's: a rollout nobody
    # could read supports no conclusion either way, and the model can still
    # answer - at a lower confidence, or by naming the distinction it could not
    # draw. Ending the investigation over it would throw away everything already
    # retrieved to avoid a gap the model is able to report.
    Scenario() \
        .given(platform := a_platform_nobody_can_reach()) \
        .when(lambda: read_the_rollout(SOME_CALL, SOME_SERVICE, platform, DONT_CARE_NARRATOR)) \
        .then(all_of(
            _it_was_not_served(),
            the_answer_mentions("rollout")
        ))


@pytest.mark.unit
def test_the_channel_records_no_reading() -> None:
    # Every windowed channel records one, and a reading is what says which
    # minutes are already in front of the model. There are no minutes here, so a
    # reading would put a windowed retrieval in the record for a question that
    # has no window.
    Scenario() \
        .given(platform := a_platform_reporting(a_converged_fleet())) \
        .when(lambda: read_the_rollout(SOME_CALL, SOME_SERVICE, platform, DONT_CARE_NARRATOR)) \
        .then(nothing_was_recorded_as_read())


@pytest.mark.unit
def test_what_the_tier_answered_is_published_as_the_value_it_is() -> None:
    # The account of the incident says the rollout too - on the page, in Slack,
    # to the postmortem's writer - and in its own words, which it can only
    # write from the value: these sentences are the model's.
    published: list[IncidentEvent] = []
    the_answer = a_split_fleet()

    Scenario() \
        .given(platform := a_platform_reporting(the_answer)) \
        .when(lambda: read_the_rollout(SOME_CALL, SOME_SERVICE, platform,
                                       Narrator(new_id(), published.append))) \
        .then(_it_published(published, the_answer))


@pytest.mark.unit
def test_a_platform_nobody_can_reach_publishes_nothing_read() -> None:
    # A rollout nobody could read, published as one, would be a deployment the
    # account says something about that nobody found out.
    published: list[IncidentEvent] = []

    Scenario() \
        .given(platform := a_platform_nobody_can_reach()) \
        .when(lambda: read_the_rollout(SOME_CALL, SOME_SERVICE, platform,
                                       Narrator(new_id(), published.append))) \
        .then(_nothing_read_was_published(published))


def a_half_updated_progress(*, paused: bool = False) -> RolloutProgress:
    """Six replicas, three on the revision being rolled out."""
    return RolloutProgress(replicas_wanted=SOME_FLEET_SIZE,
                           replicas_serving=SOME_FLEET_SIZE,
                           replicas_updated=HALF_OF_IT,
                           is_paused=paused)


def a_converged_progress() -> RolloutProgress:
    """Every replica on the revision that was deployed."""
    return RolloutProgress(replicas_wanted=SOME_FLEET_SIZE,
                           replicas_serving=SOME_FLEET_SIZE,
                           replicas_updated=SOME_FLEET_SIZE)


def a_deploy_being_rolled_out() -> ChangeEvent:
    return ChangeEvent(kind=ChangeKind.DEPLOY, occurred_at=parse_iso(WHEN_IT_LANDED),
                       reference=THE_REVISION_BEING_ROLLED_OUT, summary="dont care")


def a_deploy_still_serving() -> ChangeEvent:
    return ChangeEvent(kind=ChangeKind.DEPLOY, occurred_at=parse_iso(WHEN_THE_ONE_BEFORE_IT_LANDED),
                       reference=THE_REVISION_STILL_SERVING, summary="dont care")


def a_split_fleet(*, paused: bool = False) -> RolloutAccount:
    """Half the fleet on the revision going out, half on the one before it."""
    return RolloutAccount(progress=a_half_updated_progress(paused=paused),
                          going_out=a_deploy_being_rolled_out(),
                          before_it=a_deploy_still_serving())


def a_converged_fleet() -> RolloutAccount:
    """Every replica on the revision going out."""
    return RolloutAccount(progress=a_converged_progress(),
                          going_out=a_deploy_being_rolled_out(),
                          before_it=a_deploy_still_serving())


def a_platform_reporting(account: RolloutAccount) -> Any:
    platform = create_autospec(RolloutFetcher, instance=True)
    platform.return_value = account

    return platform


def a_platform_nobody_can_reach() -> Any:
    platform = create_autospec(RolloutFetcher, instance=True)
    platform.side_effect = ChannelFailed("nobody answered")

    return platform


def _the_answer_is(expected: str) -> Assertion[Any]:
    def assertion(answer: Any) -> bool:
        if answer.result.content != expected:
            raise AssertionError(
                f"Expected the model to be shown [{expected}], and it is shown "
                f"[{answer.result.content}]."
            )

        return True

    return assertion


def _the_answer_does_not_mention(unexpected: str) -> Assertion[Any]:
    def assertion(answer: Any) -> bool:
        if unexpected in answer.result.content:
            raise AssertionError(
                f"Expected the answer not to mention [{unexpected}], and what the "
                f"model is shown is: {answer.result.content}"
            )

        return True

    return assertion


def _the_answer_reaches_no_verdict() -> Assertion[Any]:
    """Nothing in the answer calls the rollout anything."""
    def assertion(answer: Any) -> bool:
        said = answer.result.content.lower()
        judged = [verdict for verdict in VERDICTS_IT_MAY_NOT_REACH if verdict in said]

        if judged:
            raise AssertionError(
                f"The answer calls the rollout {sorted(judged)}, which is a "
                f"conclusion drawn from a replica count and a timestamp - and "
                f"it belongs to whoever weighs causes, who has the onset this "
                f"channel has never seen. It says: {answer.result.content}"
            )

        return True

    return assertion


def _it_was_not_served() -> Assertion[Any]:
    def assertion(answer: Any) -> bool:
        if not answer.result.failed:
            raise AssertionError(
                "A rollout that could not be read was served as evidence about "
                "the incident, so the model cannot tell a deployment it has been "
                "told about from one nobody could ask about."
            )

        return True

    return assertion


def _it_published(published: list[IncidentEvent],
                  expected: RolloutAccount) -> Assertion[Any]:
    def assertion(_: Any) -> bool:
        read = [event.account for event in published if isinstance(event, RolloutRead)]

        if read != [expected]:
            raise AssertionError(
                f"Expected the tier's answer published once as it came back, "
                f"[{expected!r}], and what was published is {read!r}."
            )

        return True

    return assertion


def _nothing_read_was_published(published: list[IncidentEvent]) -> Assertion[Any]:
    def assertion(_: Any) -> bool:
        read = [event for event in published if isinstance(event, RolloutRead)]

        if read:
            raise AssertionError(
                f"Expected nothing published as read about a rollout nobody "
                f"could read, and it published {read!r}."
            )

        return True

    return assertion

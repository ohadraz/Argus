"""Which action answers which cause, and nothing about whether it is allowed.

A strategy says what would help. Whether Argus may then do it unasked is a
different question with a different answer, asked of the closed set in
`mitigation.autonomy` - so nothing here has an opinion about autonomy, and a strategy
cannot earn its action a way past the gate by being registered.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest
from argus_testkit import Assertion, Scenario, the_answer_was
from core import parse_iso
from evidence_contract import (
    AudienceChange,
    ChangeEvent,
    ChangeKind,
    DeploymentChanges,
    DeploymentComparison,
    FileRead,
    FileStatus,
    FlagChange,
    Ownership,
    PodPlacement,
    RecordedFlagChange,
    RecordedPlacement,
    ServiceDependency,
    Side,
)
from investigation_contract import FailureMode, Hypothesis
from mitigation import (
    Action,
    MitigationStrategy,
    PinToAcceleratorStrategy,
    RestartDependencyStrategy,
    RestartServiceStrategy,
    ScaleOutStrategy,
    Strategies,
    deployed_after_the_blamed,
    propose_action,
    the_audience_change_it_began_with,
    why_no_mitigation_answers,
)
from mitigation.strategies import DEFAULT_STRATEGIES, NO_MITIGATION_BECAUSE
from mitigation_contract import (
    Circumstances,
    DeployedAgain,
    DiscardCacheEntries,
    FlagUndo,
    PinAutoscaler,
    PinToAccelerator,
    Refusal,
    RestartService,
    RevertFeatureFlag,
    RollBackDeployment,
    ScaleOut,
)

from mitigation_test.framework.assertions import nothing_was_proposed
from mitigation_test.framework.builders import (
    DONT_CARE_FLAG,
    a_change_of_who_gets,
    a_deployment,
    a_disabling_of,
    a_hypothesis_blaming,
    an_action_setting,
    an_enabling_of,
    an_undetermined_hypothesis,
)

# What a model actually wrote in the `subject` of a leak it had diagnosed. Kept
# verbatim because the shape is the point: it is a description of the heap, not
# a name anything can be addressed to, and the slash inside it is what turned a
# restart into a request for a resource nobody has.
SOME_SUBJECT_A_MODEL_WROTE = "kuki heap (memory_used_bytes / heap of 2048MiB limit)"

# The service a test has to name to ask its question, where the question is not
# about which service. Every proposal is addressed to one now, so there is no
# spelling of these calls that leaves it out.
DONT_CARE_SERVICE = "dont-care-service"

NO_FLAGS_CHANGED: Sequence[FlagChange] = []


def _an_entry(name: str, host: str) -> ServiceDependency:
    """What the register says of one service the alerting one calls."""
    return ServiceDependency(name=name, purpose="dont care", host=host, owner="dont-care-team",
                             ownership=Ownership.INTERNAL)


# A record that was read and holds nothing, where what it holds is not the question.
SOME_CIRCUMSTANCES = Circumstances(service=DONT_CARE_SERVICE, flag_changes=NO_FLAGS_CHANGED)

SOME_SERVICE_THE_ALERT_NAMES = "io-shop"

# A neighbour the investigation blamed, and the entries an alert named, for the answers
# worked out from them.
SOME_DEPENDENCY = "kuki-service"
SOME_STALE_ENTRIES = ("io-shop:summary:2026-09:shopper-4",)

# The card the fleet ran on before the incident, which is the one a pin holds
# it to.
THE_FLEETS_CARD = "Tesla-V100-SXM2-16GB"


# A file a candidate can blame in place of a revision, two deploys that could
# have changed it, and the minute the incident is dated from - with a moment
# inside that minute, which counts as before it, and one after it.
SOME_FILE = "src/io_shop/purchase_ledger.py"
# The one word the comparison gives a file it changed.
SOME_STATUS = FileStatus.MODIFIED
SOME_REVISION = "26f1d7e2c82ce2abff8f9b6424dc226f4f37fed2"
ANOTHER_REVISION = "4c810f22894e612ced87f5ee3f3062dfeb785050"
THE_ONSET = datetime(2026, 8, 20, 11, 5, tzinfo=UTC)
BEFORE_THE_ONSET = "2026-08-20T11:03:00Z"
IN_THE_ONSET_S_MINUTE = "2026-08-20T11:05:30Z"
AFTER_THE_ONSET = "2026-08-20T11:07:00Z"
LATER_AFTER_THE_ONSET = "2026-08-20T11:09:00Z"

# A file of settings a candidate can blame one of, that setting moving as it says,
# and another setting of the file moving beside it.
SOME_VALUES_FILE = "deploy/values-production.yaml"
THE_PORT_MOVED = ["@@ -1,3 +1,3 @@", " cache:", "-  port: 6379", "+  port: 6380"]
ANOTHER_SETTING_MOVED = ["@@ -1,3 +1,3 @@", " cache:", "-  ttl: 60", "+  ttl: 90"]


@pytest.mark.unit
def test_the_strategy_registered_for_a_cause_is_the_one_asked() -> None:
    # The lookup is by cause, and it is the registry handed in that decides -
    # not a branch inside the agent. A second kind of cause becomes an entry
    # here rather than another `if` in the function that chooses.
    some_flag_a_strategy_of_its_own_would_name = "kuki-flag"

    Scenario() \
        .given(
            a_registry_answering_for_bad_deployments := {
                FailureMode.BAD_DEPLOYMENT: _a_strategy_proposing(
                    an_action_setting(
                        some_flag_a_strategy_of_its_own_would_name, enabled=False
                    )
                )
            }
        ) \
        .when(
            lambda: propose_action(
                a_hypothesis_blaming(FailureMode.BAD_DEPLOYMENT),
                Circumstances(service=DONT_CARE_SERVICE,
                              flag_changes=[an_enabling_of(DONT_CARE_FLAG)]),
                strategies=a_registry_answering_for_bad_deployments
            )
        ) \
        .then(
            _the_action_proposed_names(some_flag_a_strategy_of_its_own_would_name)
        )


@pytest.mark.unit
def test_a_cause_no_strategy_answers_for_proposes_nothing() -> None:
    # Not an error: a cause Argus has nothing to offer for is an ordinary
    # outcome, as a strategy that looked and found nothing to reverse is. The
    # reason is the mode's own, and it is answered before any strategy is asked.
    some_reason = Refusal.WOULD_UNDO_A_MEANT_CHANGE

    Scenario() \
        .given(
            a_registry_that_answers_for_nothing := _no_strategies()
        ) \
        .when(
            lambda: propose_action(
                a_hypothesis_blaming(FailureMode.FEATURE_FLAG_TOGGLE),
                Circumstances(service=DONT_CARE_SERVICE,
                              flag_changes=[an_enabling_of(DONT_CARE_FLAG)]),
                strategies=a_registry_that_answers_for_nothing,
                because={FailureMode.FEATURE_FLAG_TOGGLE: some_reason}
            )
        ) \
        .then(
            _the_refusal_is(some_reason)
        )


@pytest.mark.unit
def test_a_leak_is_answered_by_restarting_the_service_the_alert_names() -> None:
    # The service comes from the alert and from nowhere else. It is not
    # configured - the alert being answered says which service it is about - and
    # it is not read off the hypothesis, because what the model puts in a
    # subject is a description of the leak rather than the name of anything.
    some_alerting_service = "kuki-service"

    Scenario() \
        .given(
            a_leak := a_hypothesis_blaming(FailureMode.RESOURCE_LEAK,
                                           subject=SOME_SUBJECT_A_MODEL_WROTE)
        ) \
        .when(
            lambda: RestartServiceStrategy().propose(
                a_leak,
                Circumstances(service=some_alerting_service,
                              flag_changes=NO_FLAGS_CHANGED)
            )
        ) \
        .then(_the_service_to_restart_is(some_alerting_service))


@pytest.mark.unit
def test_a_leak_whose_cause_describes_nothing_is_still_answered_with_a_restart() -> None:
    # A candidate that described no subject is not a candidate with nothing to
    # act on. The alert names a service whether or not the model found words
    # for what was accumulating inside it, and that service is the one that
    # gets its process back.
    some_alerting_service = "kuki-service"

    Scenario() \
        .given(
            a_leak_describing_nothing := a_hypothesis_blaming(FailureMode.RESOURCE_LEAK)
        ) \
        .when(
            lambda: RestartServiceStrategy().propose(
                a_leak_describing_nothing,
                Circumstances(service=some_alerting_service,
                              flag_changes=NO_FLAGS_CHANGED)
            )
        ) \
        .then(_the_service_to_restart_is(some_alerting_service))


@pytest.mark.unit
def test_a_flag_that_moved_during_a_leak_does_not_change_what_is_proposed() -> None:
    # No toggle causes a heap to grow. A flag that happened to move during the
    # climb is a coincidence, and an agent that reached for it would revert a
    # change nobody had any reason to suspect and leave the leak running.
    some_alerting_service = "kuki-service"

    Scenario() \
        .given(
            a_leak := a_hypothesis_blaming(FailureMode.RESOURCE_LEAK,
                                           subject=SOME_SUBJECT_A_MODEL_WROTE),
            a_flag_that_moved_meanwhile := [an_enabling_of(DONT_CARE_FLAG)]
        ) \
        .when(
            lambda: RestartServiceStrategy().propose(
                a_leak,
                Circumstances(service=some_alerting_service,
                              flag_changes=a_flag_that_moved_meanwhile)
            )
        ) \
        .then(_the_service_to_restart_is(some_alerting_service))


@pytest.mark.unit
def test_the_registry_argus_ships_answers_a_leak_with_a_restart() -> None:
    # The wiring, asked through the front door. A strategy nothing is
    # registered against is a strategy that never runs, and the tests above
    # would pass just as well with the entry missing.
    some_alerting_service = "kuki-service"

    Scenario() \
        .given(
            a_leak := a_hypothesis_blaming(FailureMode.RESOURCE_LEAK,
                                           subject=SOME_SUBJECT_A_MODEL_WROTE)
        ) \
        .when(
            lambda: propose_action(
                a_leak,
                Circumstances(service=some_alerting_service,
                              flag_changes=NO_FLAGS_CHANGED)
            )
        ) \
        .then(_the_service_to_restart_is(some_alerting_service))


@pytest.mark.unit
def test_nothing_answers_an_upstream_dependency_failure() -> None:
    # The absence is the decision, not an omission. Argus's mitigations reach
    # its own deployment - a flag it can revert, a process it can restart -
    # and another company's service is outside all of them. A strategy
    # registered here would be Argus claiming it could do something about an
    # outage it cannot reach.
    Scenario() \
        .given(
            an_upstream_failure := a_hypothesis_blaming(
                FailureMode.UPSTREAM_DEPENDENCY_FAILURE
            )
        ) \
        .when(
            lambda: propose_action(
                an_upstream_failure,
                Circumstances(service=DONT_CARE_SERVICE, flag_changes=NO_FLAGS_CHANGED)
            )
        ) \
        .then(
            nothing_was_proposed()
        )


@pytest.mark.unit
def test_nothing_answers_monitoring_configuration_drift_though_a_revision_is_there() -> None:
    # The absence is the decision, as it is for the upstream failure above, and
    # here it has something to resist. A revision is recorded at the onset and a
    # rollback would bring the sight back - which is exactly why it must not be
    # proposed: the revision is the work somebody meant, and what is behind is the
    # monitoring's configuration, which no mitigation reaches.
    Scenario() \
        .given(
            drift := a_hypothesis_blaming(FailureMode.MONITORING_CONFIGURATION_DRIFT)
        ) \
        .when(lambda: propose_action(
            drift,
            Circumstances(service=DONT_CARE_SERVICE,
                          flag_changes=NO_FLAGS_CHANGED,
                          deployments=[a_deployment()])
        )) \
        .then(
            nothing_was_proposed()
        )


@pytest.mark.unit
def test_nothing_answers_an_upstream_failure_because_the_service_is_somebody_elses() -> None:
    # Asked of the policy that holds the mapping, because the gate has to tell
    # a mode with no mitigation at all from a mode whose mitigation proposed
    # nothing - and a gate holding its own copy of the set would be a second
    # place for the answer to drift.
    Scenario() \
        .given(
            an_upstream_failure := FailureMode.UPSTREAM_DEPENDENCY_FAILURE
        ) \
        .when(
            lambda: why_no_mitigation_answers(an_upstream_failure)
        ) \
        .then(
            _the_refusal_is(Refusal.SOMEBODY_ELSES_SERVICE)
        )


@pytest.mark.unit
def test_argus_takes_nothing_for_drift_because_the_only_answer_undoes_a_meant_change() -> None:
    # Not the upstream failure's reason, and the difference is what a reader
    # does next. There nothing Argus has reaches the fault; here a rollback
    # reaches it and would bring the sight back, and is declined because the
    # revision it returns is somebody's intended work. Said as "nothing can be
    # done", it sent a model to write that Argus could not act.
    Scenario() \
        .given(
            drift := FailureMode.MONITORING_CONFIGURATION_DRIFT
        ) \
        .when(
            lambda: why_no_mitigation_answers(drift)
        ) \
        .then(
            _the_refusal_is(Refusal.WOULD_UNDO_A_MEANT_CHANGE)
        )


@pytest.mark.unit
def test_a_mode_with_a_strategy_has_no_reason_to_lack_one() -> None:
    Scenario() \
        .given(
            the_mode_a_revert_answers := FailureMode.FEATURE_FLAG_TOGGLE
        ) \
        .when(
            lambda: why_no_mitigation_answers(the_mode_a_revert_answers)
        ) \
        .then(
            _the_refusal_is(None)
        )


@pytest.mark.unit
@pytest.mark.parametrize("mode", [FailureMode.FEATURE_FLAG_TOGGLE,
                                  FailureMode.SILENT_DATA_CORRUPTION],
                         ids=["a-flag-toggle", "damage-a-change-left"])
def test_a_candidate_naming_a_change_nothing_recorded_is_left_to_a_person(
        mode: FailureMode) -> None:
    # The flag the candidate blames is not in the provider's record, so there
    # is nothing to say which way to put it back. Said as "no mitigation was
    # proposed", a write-up read it as Argus having no flag mitigation, asked
    # for one to be built, and never told a person to switch the flag off.
    Scenario() \
        .given(
            a_candidate_naming_an_unrecorded_flag := a_hypothesis_blaming(
                mode, subject="kuki-flag")
        ) \
        .when(
            lambda: propose_action(
                a_candidate_naming_an_unrecorded_flag,
                Circumstances(service=DONT_CARE_SERVICE,
                              flag_changes=[an_enabling_of("another-flag")],
                              deployments=[a_deployment()]))
        ) \
        .then(
            _the_refusal_is(Refusal.NAMED_CHANGE_NOT_RECORDED)
        )


@pytest.mark.unit
@pytest.mark.parametrize(("candidate", "circumstances"), [
    (a_hypothesis_blaming(FailureMode.FEATURE_FLAG_TOGGLE),
     Circumstances(service=DONT_CARE_SERVICE, flag_changes=NO_FLAGS_CHANGED)),
    (a_hypothesis_blaming(FailureMode.INTERNAL_DEPENDENCY_FAILURE, subject="kuki-service"),
     Circumstances(service=DONT_CARE_SERVICE, flag_changes=NO_FLAGS_CHANGED)),
    (None, Circumstances(service=DONT_CARE_SERVICE, flag_changes=NO_FLAGS_CHANGED)),
    (a_hypothesis_blaming(FailureMode.FEATURE_FLAG_TOGGLE,
                          subject=(a_recorded_deployment := a_deployment()).reference),
     Circumstances(service=DONT_CARE_SERVICE, flag_changes=NO_FLAGS_CHANGED,
                   deployments=[a_recorded_deployment]))
], ids=["names-nothing", "a-mitigation-that-undoes-no-change", "no-candidate",
        "a-revision-the-record-holds"])
def test_a_candidate_whose_evidence_said_nothing_to_act_on_is_said_so(
        candidate: Hypothesis | None, circumstances: Circumstances) -> None:
    # Not a change missing from the record. A candidate naming nothing, a
    # mitigation that does not undo a change, and a change the record does hold
    # each leave nothing the record could be said to lack.
    Scenario() \
        .given(candidate) \
        .when(
            lambda: propose_action(candidate, circumstances)
        ) \
        .then(
            _the_refusal_is(Refusal.NO_MITIGATION_PROPOSED)
        )


@pytest.mark.unit
@pytest.mark.parametrize("mode", [FailureMode.FEATURE_FLAG_TOGGLE,
                                  FailureMode.SILENT_DATA_CORRUPTION],
                         ids=["a-flag-toggle", "damage-a-change-left"])
def test_a_candidate_naming_a_flag_already_put_back_leaves_nothing_to_undo(
        mode: FailureMode) -> None:
    # The evidence did say what to act on, and somebody has acted on it. Said as
    # evidence missing, a reader would go looking for a flag that is back as it was.
    Scenario() \
        .given(
            naming_the_flag := a_hypothesis_blaming(mode, subject=DONT_CARE_FLAG)
        ) \
        .when(
            lambda: propose_action(naming_the_flag, _a_flag_put_back_since_the_onset())
        ) \
        .then(
            _the_refusal_is(Refusal.FLAG_ALREADY_PUT_BACK)
        )


@pytest.mark.unit
@pytest.mark.parametrize("subject", [None, "another-flag"], ids=["nothing", "another-flag"])
def test_a_flag_put_back_that_the_candidate_does_not_name_is_not_said_of_it(
        subject: str | None) -> None:
    Scenario() \
        .given(
            naming_something_else := a_hypothesis_blaming(FailureMode.FEATURE_FLAG_TOGGLE,
                                                          subject=subject)
        ) \
        .when(
            lambda: propose_action(naming_something_else,
                                   _a_flag_put_back_since_the_onset())
        ) \
        .then(
            _the_refusal_is_not(Refusal.FLAG_ALREADY_PUT_BACK)
        )


@pytest.mark.unit
def test_a_flag_put_back_is_not_said_of_a_mode_no_flag_is_reverted_for() -> None:
    # What answers this mode is a restart, whatever a flag of that name did.
    Scenario() \
        .given(
            naming_the_flag := a_hypothesis_blaming(FailureMode.INTERNAL_DEPENDENCY_FAILURE,
                                                    subject=DONT_CARE_FLAG)
        ) \
        .when(
            lambda: propose_action(naming_the_flag, _a_flag_put_back_since_the_onset())
        ) \
        .then(
            _the_refusal_is(Refusal.NO_MITIGATION_PROPOSED)
        )


@pytest.mark.unit
@pytest.mark.parametrize(("mode", "deploys"), [
    (FailureMode.FEATURE_FLAG_TOGGLE, [(SOME_REVISION, IN_THE_ONSET_S_MINUTE)]),
    (FailureMode.SILENT_DATA_CORRUPTION, [(SOME_REVISION, AFTER_THE_ONSET)])
], ids=["a-flag-toggle", "damage-only-a-later-deploy-could-have-left"])
def test_a_candidate_naming_a_file_a_deploy_changed_names_no_change_the_record_lacks(
        mode: FailureMode, deploys: list[tuple[str, str]]) -> None:
    # The record holds the change: a deploy's diff names the file among those
    # it changed. Refused as a change nothing recorded, every surface said the
    # change was missing, beside the deploy that made it.
    Scenario() \
        .given(
            naming_a_file := a_hypothesis_blaming(mode, subject=SOME_FILE)
        ) \
        .when(
            lambda: propose_action(
                naming_a_file, _circumstances_where_the_file_was_changed_by(deploys))
        ) \
        .then(
            _the_refusal_is(Refusal.NO_MITIGATION_PROPOSED)
        )


@pytest.mark.unit
@pytest.mark.parametrize(("subject", "from_state", "to_state", "deploys"), [
    ("cache.port", "6379", "6380", [(SOME_REVISION, AFTER_THE_ONSET)]),
    ("cache.port", "6379", "6380",
     [(SOME_REVISION, AFTER_THE_ONSET), (ANOTHER_REVISION, LATER_AFTER_THE_ONSET)]),
    (f"{SOME_VALUES_FILE}:cache.ttl", "60", "90", [(SOME_REVISION, IN_THE_ONSET_S_MINUTE)]),
    ("the month total record_purchase keeps", ANOTHER_REVISION, SOME_REVISION,
     [(SOME_REVISION, AFTER_THE_ONSET)])
], ids=["a-setting-moved-only-after-the-onset", "a-setting-two-moved-only-after-the-onset",
        "a-setting-its-file-s-deploy-left-alone",
        "a-revision-it-moved-to-deployed-after-the-onset"])
def test_a_candidate_naming_what_a_recorded_deploy_did_names_no_change_the_record_lacks(
        subject: str, from_state: str, to_state: str, deploys: list[tuple[str, str]]) -> None:
    # The record holds a change to what it names, and none that could have begun the
    # incident by moving it. Two that came too late are no choice between them.
    naming_it = a_hypothesis_blaming(FailureMode.SILENT_DATA_CORRUPTION, subject=subject,
                                     from_state=from_state, to_state=to_state)

    Scenario() \
        .given(naming_it) \
        .when(lambda: propose_action(
            naming_it, _a_round_whose_deploys_each_moved_the_port(deploys))) \
        .then(_the_refusal_is(Refusal.NO_MITIGATION_PROPOSED))


@pytest.mark.unit
def test_a_setting_a_diff_moved_is_on_record_though_the_deploys_read_hold_no_such_revision(
) -> None:
    # The diff was read, so the change is there to be seen: only no recorded deploy made it.
    naming_the_setting = a_hypothesis_blaming(FailureMode.SILENT_DATA_CORRUPTION,
                                              subject="cache.port",
                                              from_state="6379", to_state="6380")

    Scenario() \
        .given(naming_the_setting) \
        .when(lambda: propose_action(
            naming_the_setting, _a_round_of({SOME_REVISION: THE_PORT_MOVED}, deploys=[]))) \
        .then(_the_refusal_is(Refusal.NO_MITIGATION_PROPOSED))


@pytest.mark.unit
@pytest.mark.parametrize(("subject", "from_state", "to_state"), [
    (SOME_VALUES_FILE, None, None),
    (f"{SOME_VALUES_FILE}:cache.port", "6379", "6380"),
    ("cache.port", "6379", "6380")
], ids=["a-file", "a-setting-in-it", "a-setting-named-with-no-file"])
def test_a_change_several_deploys_carried_is_refused_as_that(
        subject: str, from_state: str | None, to_state: str | None) -> None:
    # The evidence named two things to act on. Said as evidence that named none, the
    # person who takes over looks for what the incident already has.
    naming_it = a_hypothesis_blaming(FailureMode.SILENT_DATA_CORRUPTION, subject=subject,
                                     from_state=from_state, to_state=to_state)

    Scenario() \
        .given(naming_it) \
        .when(lambda: propose_action(
            naming_it, _a_round_whose_deploys_each_moved_the_port(
                [(SOME_REVISION, IN_THE_ONSET_S_MINUTE),
                 (ANOTHER_REVISION, IN_THE_ONSET_S_MINUTE)]))) \
        .then(_the_refusal_is(Refusal.CARRIED_BY_SEVERAL_DEPLOYS))


@pytest.mark.unit
@pytest.mark.parametrize(("subject", "from_state", "to_state"), [
    (f"{SOME_FILE}:record_purchase", None, None),
    (SOME_FILE, "month total kept", "month total dropped"),
    (f"{SOME_FILE}:record_purchase", "month total kept", "month total dropped")
], ids=["the-function", "the-file-and-words", "the-function-and-words"])
def test_the_deploy_that_changed_the_source_code_blamed_is_rolled_back(
        subject: str, from_state: str | None, to_state: str | None) -> None:
    # The write-up is asked the same three, and names the deploy rolled back here.
    blaming_the_code = a_hypothesis_blaming(FailureMode.SILENT_DATA_CORRUPTION, subject=subject,
                                            from_state=from_state, to_state=to_state)
    a_round = Circumstances(
        service=SOME_SERVICE_THE_ALERT_NAMES,
        flag_changes=NO_FLAGS_CHANGED,
        deployments=[_a_deploy_of(SOME_REVISION, IN_THE_ONSET_S_MINUTE)],
        deployment_changes={SOME_REVISION: DeploymentChanges(sides=[Side(files=[FileRead(
            path=SOME_FILE, status=SOME_STATUS,
            patch=["@@ -40,2 +40,1 @@ def record_purchase(account, cents):",
                   "-    account.month += cents"])])])},
        onset=THE_ONSET
    )

    Scenario() \
        .given(a_round) \
        .when(lambda: propose_action(blaming_the_code, a_round)) \
        .then(_it_rolls_back(SOME_SERVICE_THE_ALERT_NAMES))


@pytest.mark.unit
def test_one_revision_deployed_twice_is_one_change_to_roll_back() -> None:
    naming_the_setting = a_hypothesis_blaming(FailureMode.SILENT_DATA_CORRUPTION,
                                              subject="cache.port",
                                              from_state="6379", to_state="6380")

    Scenario() \
        .given(naming_the_setting) \
        .when(lambda: propose_action(
            naming_the_setting, _a_round_whose_deploys_each_moved_the_port(
                [(SOME_REVISION, BEFORE_THE_ONSET), (SOME_REVISION, IN_THE_ONSET_S_MINUTE)]))) \
        .then(_it_rolls_back(SOME_SERVICE_THE_ALERT_NAMES))


@pytest.mark.unit
@pytest.mark.parametrize("mode", [FailureMode.INTERNAL_DEPENDENCY_FAILURE,
                                  FailureMode.STATE_DIVERGENCE],
                         ids=["a-dependency-nobody-named", "no-entries-named"])
def test_a_strategy_with_nothing_to_act_on_says_the_evidence_did_not_say(
        mode: FailureMode) -> None:
    Scenario() \
        .given(a_candidate := a_hypothesis_blaming(mode)) \
        .when(lambda: propose_action(
            a_candidate, Circumstances(service=DONT_CARE_SERVICE,
                                       flag_changes=NO_FLAGS_CHANGED))) \
        .then(_the_refusal_is(Refusal.NO_MITIGATION_PROPOSED))


@pytest.mark.unit
@pytest.mark.parametrize(("candidate", "circumstances", "refusal"), [
    (None, SOME_CIRCUMSTANCES, Refusal.NO_MITIGATION_PROPOSED),
    (an_undetermined_hypothesis(), SOME_CIRCUMSTANCES, Refusal.NO_MITIGATION_PROPOSED),
    (a_hypothesis_blaming(FailureMode.UPSTREAM_DEPENDENCY_FAILURE), SOME_CIRCUMSTANCES,
     Refusal.SOMEBODY_ELSES_SERVICE),
    (a_hypothesis_blaming(FailureMode.UPSTREAM_DEPENDENCY_FAILURE),
     Circumstances(service=DONT_CARE_SERVICE, flag_changes=None, deployments=None),
     Refusal.SOMEBODY_ELSES_SERVICE)
], ids=["no-candidate", "no-mode", "a-mode-with-no-mitigation",
        "a-mode-with-no-mitigation-and-nothing-read"])
def test_what_no_strategy_can_see_is_answered_before_one_is_asked(
        candidate: Hypothesis | None, circumstances: Circumstances, refusal: Refusal) -> None:
    # None of these is a strategy's to know: it is handed a candidate that has a mode.
    Scenario() \
        .given(candidate) \
        .when(lambda: propose_action(candidate, circumstances)) \
        .then(_the_refusal_is(refusal))


@pytest.mark.unit
@pytest.mark.parametrize(("mode", "its_answer"), [
    (FailureMode.BAD_DEPLOYMENT, RollBackDeployment(service=SOME_SERVICE_THE_ALERT_NAMES)),
    (FailureMode.CONFIG_INDUCED_FAILURE,
     RollBackDeployment(service=SOME_SERVICE_THE_ALERT_NAMES)),
    (FailureMode.IN_FLIGHT_COMPATIBILITY_BREAK,
     RollBackDeployment(service=SOME_SERVICE_THE_ALERT_NAMES)),
    (FailureMode.MONITORING_BLIND_SPOT,
     RollBackDeployment(service=SOME_SERVICE_THE_ALERT_NAMES)),
    (FailureMode.OUTPUT_QUALITY_DEGRADATION,
     RollBackDeployment(service=SOME_SERVICE_THE_ALERT_NAMES)),
    (FailureMode.RESOURCE_LEAK, RestartService(service=SOME_SERVICE_THE_ALERT_NAMES)),
    (FailureMode.INTERNAL_DEPENDENCY_FAILURE, RestartService(service=SOME_DEPENDENCY)),
    (FailureMode.DEMAND_SATURATION, ScaleOut(service=SOME_SERVICE_THE_ALERT_NAMES)),
    (FailureMode.AUTOSCALING_PATHOLOGY,
     PinAutoscaler(service=SOME_SERVICE_THE_ALERT_NAMES)),
    (FailureMode.STATE_DIVERGENCE,
     DiscardCacheEntries(service=SOME_SERVICE_THE_ALERT_NAMES, keys=SOME_STALE_ENTRIES)),
    (FailureMode.ACCELERATOR_HETEROGENEITY,
     PinToAccelerator(service=SOME_SERVICE_THE_ALERT_NAMES, accelerator=THE_FLEETS_CARD))
], ids=lambda value: value.value if isinstance(value, FailureMode) else "")
def test_a_mode_that_reads_no_history_is_answered_though_neither_was_read(
        mode: FailureMode, its_answer: Action) -> None:
    # A restart is worked out from the alert alone. Refused because the flag provider was
    # down, a leak went on leaking for the want of a record its answer never reads.
    Scenario() \
        .given(
            a_candidate := a_hypothesis_blaming(mode, faulting_service=SOME_DEPENDENCY)
        ) \
        .when(lambda: propose_action(a_candidate, Circumstances(
            service=SOME_SERVICE_THE_ALERT_NAMES,
            flag_changes=None,
            deployments=None,
            stale_entry_keys=SOME_STALE_ENTRIES,
            placement=_a_replica_moved_onto_another_card()
        ))) \
        .then(the_answer_was(its_answer))


@pytest.mark.unit
@pytest.mark.parametrize("mode", [FailureMode.FEATURE_FLAG_TOGGLE,
                                  FailureMode.SILENT_DATA_CORRUPTION],
                         ids=["a-flag-toggle", "damage-a-change-left"])
def test_a_change_no_deploy_made_is_left_to_a_person_where_the_flags_could_not_be_read(
        mode: FailureMode) -> None:
    # Not a change missing from the record: the record that would hold it was not read.
    Scenario() \
        .given(
            naming_a_flag := a_hypothesis_blaming(mode, subject=DONT_CARE_FLAG)
        ) \
        .when(lambda: propose_action(
            naming_a_flag,
            Circumstances(service=DONT_CARE_SERVICE, flag_changes=None,
                          deployments=[a_deployment()])
        )) \
        .then(_the_refusal_is(Refusal.FLAG_HISTORY_NOT_READ))


@pytest.mark.unit
@pytest.mark.parametrize(("subject", "from_state", "to_state"), [
    (SOME_REVISION, None, None),
    ("cache.port", "6379", "6380"),
    (SOME_VALUES_FILE, None, None)
], ids=["a-revision", "a-setting", "a-file"])
def test_a_corruption_a_recorded_deploy_made_is_rolled_back_though_the_flags_were_not_read(
        subject: str, from_state: str | None, to_state: str | None) -> None:
    # The change is looked for in what was read first, and it is there.
    naming_it = a_hypothesis_blaming(FailureMode.SILENT_DATA_CORRUPTION, subject=subject,
                                     from_state=from_state, to_state=to_state)

    Scenario() \
        .given(naming_it) \
        .when(lambda: propose_action(naming_it, replace(
            _a_round_whose_deploys_each_moved_the_port([(SOME_REVISION, IN_THE_ONSET_S_MINUTE)]),
            flag_changes=None
        ))) \
        .then(_it_rolls_back(SOME_SERVICE_THE_ALERT_NAMES))


@pytest.mark.unit
def test_several_deploys_that_carried_it_are_said_though_the_flags_were_not_read() -> None:
    naming_the_setting = a_hypothesis_blaming(FailureMode.SILENT_DATA_CORRUPTION,
                                              subject="cache.port",
                                              from_state="6379", to_state="6380")

    Scenario() \
        .given(naming_the_setting) \
        .when(lambda: propose_action(naming_the_setting, replace(
            _a_round_whose_deploys_each_moved_the_port(
                [(SOME_REVISION, IN_THE_ONSET_S_MINUTE),
                 (ANOTHER_REVISION, IN_THE_ONSET_S_MINUTE)]),
            flag_changes=None
        ))) \
        .then(_the_refusal_is(Refusal.CARRIED_BY_SEVERAL_DEPLOYS))


@pytest.mark.unit
@pytest.mark.parametrize(("subject", "from_state", "to_state"), [
    (SOME_REVISION, None, None),
    ("cache.port", "6379", "6380"),
    (SOME_VALUES_FILE, None, None)
], ids=["a-revision", "a-setting", "a-file"])
def test_a_corruption_is_left_to_a_person_where_the_deploys_could_not_be_read(
        subject: str, from_state: str | None, to_state: str | None) -> None:
    # The flags were read and hold no such change, so the deploys are what would say.
    naming_it = a_hypothesis_blaming(FailureMode.SILENT_DATA_CORRUPTION, subject=subject,
                                     from_state=from_state, to_state=to_state)

    Scenario() \
        .given(naming_it) \
        .when(lambda: propose_action(naming_it, replace(
            _a_round_whose_deploys_each_moved_the_port([(SOME_REVISION, IN_THE_ONSET_S_MINUTE)]),
            deployments=None
        ))) \
        .then(_the_refusal_is(Refusal.DEPLOY_HISTORY_NOT_READ))


@pytest.mark.unit
@pytest.mark.parametrize(("subject", "refusal"), [
    ("kuki-flag", Refusal.NAMED_CHANGE_NOT_RECORDED),
    (SOME_FILE, Refusal.NO_MITIGATION_PROPOSED)
], ids=["a-flag-the-provider-never-recorded", "a-file-a-deploy-changed"])
def test_a_flag_toggle_is_answered_as_it_would_be_though_the_deploys_were_not_read(
        subject: str, refusal: Refusal) -> None:
    # No deploy is undone for this cause, so what the deploys would have said stops
    # nothing: the walk goes on to Code-Fix, as it does where they were read.
    Scenario() \
        .given(
            a_candidate := a_hypothesis_blaming(FailureMode.FEATURE_FLAG_TOGGLE, subject=subject)
        ) \
        .when(lambda: propose_action(a_candidate, replace(
            _circumstances_where_the_file_was_changed_by([(SOME_REVISION, IN_THE_ONSET_S_MINUTE)]),
            deployments=None
        ))) \
        .then(_the_refusal_is(refusal))


@pytest.mark.unit
@pytest.mark.parametrize(("subject", "deployments"), [
    ((a_recorded_one := a_deployment()).reference, [a_recorded_one]),
    (SOME_FILE, [a_recorded_one]),
    (SOME_FILE, None)
], ids=["a-revision", "a-file", "a-file-and-the-deploys-unread"])
def test_a_flag_toggle_naming_no_flag_is_not_told_the_flags_were_unread(
        subject: str, deployments: list[ChangeEvent] | None) -> None:
    # What was read says what the name is, and the flags would not have held it.
    Scenario() \
        .given(
            naming_no_flag := a_hypothesis_blaming(FailureMode.FEATURE_FLAG_TOGGLE,
                                                   subject=subject)
        ) \
        .when(lambda: propose_action(naming_no_flag, replace(
            _circumstances_where_the_file_was_changed_by([(SOME_REVISION, IN_THE_ONSET_S_MINUTE)]),
            flag_changes=None, deployments=deployments
        ))) \
        .then(_the_refusal_is(Refusal.NO_MITIGATION_PROPOSED))


@pytest.mark.unit
def test_a_setting_a_diff_moves_is_no_flag_though_neither_history_was_read() -> None:
    # The setting named without its file, so only the values it went between find it, and
    # the diff was read whether or not the deploy it is of was.
    Scenario() \
        .given(
            naming_a_setting := a_hypothesis_blaming(FailureMode.FEATURE_FLAG_TOGGLE,
                                                     subject="cache.port",
                                                     from_state="6379", to_state="6380")
        ) \
        .when(lambda: propose_action(naming_a_setting, replace(
            _a_round_whose_deploys_made([THE_PORT_MOVED]),
            flag_changes=None, deployments=None
        ))) \
        .then(_the_refusal_is(Refusal.NO_MITIGATION_PROPOSED))


@pytest.mark.unit
@pytest.mark.parametrize("mode", [FailureMode.FEATURE_FLAG_TOGGLE,
                                  FailureMode.SILENT_DATA_CORRUPTION],
                         ids=["a-flag-toggle", "damage-a-change-left"])
def test_a_recorded_flag_is_reverted_though_the_deploys_were_not_read(mode: FailureMode) -> None:
    Scenario() \
        .given(
            naming_the_flag := a_hypothesis_blaming(mode, subject=DONT_CARE_FLAG)
        ) \
        .when(lambda: propose_action(
            naming_the_flag,
            Circumstances(service=DONT_CARE_SERVICE,
                          flag_changes=[an_enabling_of(DONT_CARE_FLAG)], deployments=None)
        )) \
        .then(_it_switches_off(DONT_CARE_FLAG, of=DONT_CARE_SERVICE))


@pytest.mark.unit
@pytest.mark.parametrize(("mode", "subject", "refusal"), [
    (FailureMode.FEATURE_FLAG_TOGGLE, "kuki-flag", Refusal.FLAG_HISTORY_NOT_READ),
    (FailureMode.SILENT_DATA_CORRUPTION, "kuki-flag", Refusal.NEITHER_HISTORY_READ),
    (FailureMode.SILENT_DATA_CORRUPTION, SOME_FILE, Refusal.DEPLOY_HISTORY_NOT_READ)
], ids=["a-flag-toggle", "damage-a-change-left", "damage-a-named-file-left"])
def test_where_neither_history_was_read_each_one_the_answer_needed_is_said(
        mode: FailureMode, subject: str, refusal: Refusal) -> None:
    # A flag alone answers the first, and either change the second. The third names a file
    # a diff read changed, which is no flag: only which deploy to undo is not known.
    Scenario() \
        .given(a_candidate := a_hypothesis_blaming(mode, subject=subject)) \
        .when(lambda: propose_action(a_candidate, replace(
            _circumstances_where_the_file_was_changed_by([(SOME_REVISION, IN_THE_ONSET_S_MINUTE)]),
            flag_changes=None, deployments=None
        ))) \
        .then(_the_refusal_is(refusal))


@pytest.mark.unit
@pytest.mark.parametrize("mode", [FailureMode.FEATURE_FLAG_TOGGLE,
                                  FailureMode.SILENT_DATA_CORRUPTION],
                         ids=["a-flag-toggle", "damage-a-change-left"])
def test_a_candidate_naming_no_change_is_not_told_a_history_was_unread(mode: FailureMode) -> None:
    # Neither history would have said what it left out.
    Scenario() \
        .given(naming_nothing := a_hypothesis_blaming(mode)) \
        .when(lambda: propose_action(
            naming_nothing,
            Circumstances(service=DONT_CARE_SERVICE, flag_changes=None, deployments=None)
        )) \
        .then(_the_refusal_is(Refusal.NO_MITIGATION_PROPOSED))


@pytest.mark.unit
@pytest.mark.parametrize(("placement", "refusal"), [
    (None, Refusal.PLACEMENT_NOT_READ),
    (RecordedPlacement(onset=THE_ONSET, pods=()), Refusal.NO_MITIGATION_PROPOSED)
], ids=["not-read", "read-and-naming-no-one-card"])
def test_a_placement_nobody_could_read_is_not_said_to_name_no_card(
        placement: RecordedPlacement | None, refusal: Refusal) -> None:
    # The first is read by a person, and the second already was: it says no replica moved.
    Scenario() \
        .given(a_moved_replica := a_hypothesis_blaming(FailureMode.ACCELERATOR_HETEROGENEITY)) \
        .when(lambda: propose_action(
            a_moved_replica,
            Circumstances(service=DONT_CARE_SERVICE, flag_changes=NO_FLAGS_CHANGED,
                          placement=placement)
        )) \
        .then(_the_refusal_is(refusal))


@pytest.mark.unit
def test_a_strategy_s_own_reason_is_the_one_given() -> None:
    # Whatever it is, and with nothing worked out over its head.
    some_reason = Refusal.CARRIED_BY_SEVERAL_DEPLOYS

    Scenario() \
        .given(refusing := {FailureMode.RESOURCE_LEAK: _StandInStrategy(answering=some_reason)}) \
        .when(lambda: propose_action(a_hypothesis_blaming(FailureMode.RESOURCE_LEAK),
                                     SOME_CIRCUMSTANCES, strategies=refusing)) \
        .then(_the_refusal_is(some_reason))


@pytest.mark.unit
def test_a_mode_argus_takes_nothing_for_is_said_as_its_reason_whatever_it_names() -> None:
    # The mode's reason comes first: another company's outage is not Argus's
    # to undo, whether or not its candidate names something the record lacks.
    Scenario() \
        .given(
            an_upstream_failure := a_hypothesis_blaming(
                FailureMode.UPSTREAM_DEPENDENCY_FAILURE, subject="kuki-flag")
        ) \
        .when(
            lambda: propose_action(
                an_upstream_failure,
                Circumstances(service=DONT_CARE_SERVICE, flag_changes=NO_FLAGS_CHANGED))
        ) \
        .then(
            _the_refusal_is(Refusal.SOMEBODY_ELSES_SERVICE)
        )


@pytest.mark.unit
def test_every_mode_has_a_strategy_or_a_reason_it_has_none() -> None:
    # Over the whole set, because a new mode is added to the enum and to
    # whichever table its author remembered. In neither, the gate has no
    # sentence for it and the walk raises; in both, the gate refuses a mode a
    # strategy stands ready to answer.
    Scenario() \
        .given(
            every_mode := list(FailureMode)
        ) \
        .when(
            lambda: [mode for mode in every_mode
                     if (mode in DEFAULT_STRATEGIES) == (mode in NO_MITIGATION_BECAUSE)]
        ) \
        .then(
            _no_mode_is_in_neither_table_or_both()
        )


@pytest.mark.unit
def test_a_config_induced_failure_is_answered_by_rolling_the_configuration_back() -> None:
    Scenario() \
        .given(a_hypothesis_blaming(FailureMode.CONFIG_INDUCED_FAILURE)) \
        .when(lambda: propose_action(
            a_hypothesis_blaming(FailureMode.CONFIG_INDUCED_FAILURE),
            Circumstances(service=SOME_SERVICE_THE_ALERT_NAMES,
                          flag_changes=NO_FLAGS_CHANGED)
        )) \
        .then(_it_rolls_back(SOME_SERVICE_THE_ALERT_NAMES))


@pytest.mark.unit
def test_a_bad_deployment_is_answered_by_rolling_the_deployment_back() -> None:
    # The same action the config-induced failure is answered by, deliberately: a
    # revision carries the code and the configuration it shipped with, so the
    # platform's rollback is one operation over both. Two modes reaching one
    # strategy is the ordinary shape of a lookup rather than a collision - what
    # separates the modes is the account the incident gives and the fix left
    # afterwards, a values file there and the service's source here.
    Scenario() \
        .given(a_hypothesis_blaming(FailureMode.BAD_DEPLOYMENT)) \
        .when(lambda: propose_action(
            a_hypothesis_blaming(FailureMode.BAD_DEPLOYMENT),
            Circumstances(service=SOME_SERVICE_THE_ALERT_NAMES,
                          flag_changes=NO_FLAGS_CHANGED)
        )) \
        .then(_it_rolls_back(SOME_SERVICE_THE_ALERT_NAMES))


@pytest.mark.unit
def test_silent_data_corruption_is_answered_by_reverting_the_flag_that_caused_it() -> None:
    # The fourth mode reaching a strategy it does not own, and the only one that
    # maps to an action Argus will not be allowed to take. That is the gate's
    # judgement and not this lookup's: a mode with no strategy proposes `None`,
    # so the incident would end saying a person is needed and not saying what
    # for.
    #
    # The action is the flag toggle's exactly, because the cause is a flag that
    # moved and reverting it is what stops the drift. What differs is
    # everything after: it repairs nothing already written, and nothing can
    # confirm it inside the time Argus waits.
    naming_a_flag = a_hypothesis_blaming(
        FailureMode.SILENT_DATA_CORRUPTION, subject=DONT_CARE_FLAG
    )

    Scenario() \
        .given(naming_a_flag) \
        .when(lambda: propose_action(
            naming_a_flag,
            Circumstances(service=DONT_CARE_SERVICE,
                          flag_changes=[an_enabling_of(DONT_CARE_FLAG)])
        )) \
        .then(_the_action_proposed_names(DONT_CARE_FLAG))


@pytest.mark.unit
@pytest.mark.parametrize("mode", [FailureMode.FEATURE_FLAG_TOGGLE,
                                  FailureMode.SILENT_DATA_CORRUPTION],
                         ids=["a-flag-toggle", "damage-a-change-left"])
@pytest.mark.parametrize("moves", [
    [an_enabling_of(DONT_CARE_FLAG, at=IN_THE_ONSET_S_MINUTE),
     a_disabling_of(DONT_CARE_FLAG, at=AFTER_THE_ONSET)],
    [a_disabling_of(DONT_CARE_FLAG, at=IN_THE_ONSET_S_MINUTE),
     an_enabling_of(DONT_CARE_FLAG, at=AFTER_THE_ONSET)]
], ids=["switched-on-and-off-again", "switched-off-and-on-again"])
def test_a_flag_somebody_has_put_back_since_the_onset_is_left_as_they_put_it(
        moves: list[FlagChange], mode: FailureMode) -> None:
    # The incident began with the first move, and the second was the fix.
    # Reversing the newest would bring the fault back.
    Scenario() \
        .given(
            naming_the_flag := a_hypothesis_blaming(mode, subject=DONT_CARE_FLAG)
        ) \
        .when(lambda: propose_action(
            naming_the_flag,
            Circumstances(service=DONT_CARE_SERVICE, flag_changes=moves, onset=THE_ONSET)
        )) \
        .then(nothing_was_proposed())


@pytest.mark.unit
@pytest.mark.parametrize(("moves", "onset"), [
    ([an_enabling_of(DONT_CARE_FLAG, at=IN_THE_ONSET_S_MINUTE),
      a_disabling_of(DONT_CARE_FLAG, at=AFTER_THE_ONSET),
      an_enabling_of(DONT_CARE_FLAG, at=LATER_AFTER_THE_ONSET)], THE_ONSET),
    ([a_disabling_of(DONT_CARE_FLAG, at=BEFORE_THE_ONSET),
      an_enabling_of(DONT_CARE_FLAG, at=IN_THE_ONSET_S_MINUTE)], THE_ONSET),
    ([an_enabling_of(DONT_CARE_FLAG, at=IN_THE_ONSET_S_MINUTE),
      a_disabling_of("another-flag", at=AFTER_THE_ONSET)], THE_ONSET),
    ([a_disabling_of(DONT_CARE_FLAG, at=IN_THE_ONSET_S_MINUTE),
      an_enabling_of(DONT_CARE_FLAG, at=AFTER_THE_ONSET)], None)
], ids=["put-back-and-switched-on-again", "both-moves-by-the-onset",
        "another-flag-switched-off-since", "an-incident-dated-from-no-minute"])
def test_a_flag_still_as_the_incident_began_with_it_is_switched_off(
        moves: list[FlagChange], onset: datetime | None) -> None:
    # None of these holds a flag put back since the incident began: it is on
    # now, and it was on when the incident began or nobody can say it was not.
    some_alerting_service = "kukibuki-service"

    Scenario() \
        .given(
            naming_the_flag := a_hypothesis_blaming(FailureMode.FEATURE_FLAG_TOGGLE,
                                                    subject=DONT_CARE_FLAG)
        ) \
        .when(lambda: propose_action(
            naming_the_flag,
            Circumstances(service=some_alerting_service, flag_changes=moves, onset=onset)
        )) \
        .then(_it_switches_off(DONT_CARE_FLAG, of=some_alerting_service))


@pytest.mark.unit
@pytest.mark.parametrize("mode", [FailureMode.FEATURE_FLAG_TOGGLE,
                                  FailureMode.SILENT_DATA_CORRUPTION],
                         ids=["a-flag-toggle", "damage-a-change-left"])
@pytest.mark.parametrize("since_the_onset", [
    [a_disabling_of(DONT_CARE_FLAG, at=AFTER_THE_ONSET)],
    [an_enabling_of(DONT_CARE_FLAG, at=AFTER_THE_ONSET)],
    [an_enabling_of(DONT_CARE_FLAG, at=AFTER_THE_ONSET),
     a_disabling_of(DONT_CARE_FLAG, at=LATER_AFTER_THE_ONSET)]
], ids=["switched-off", "switched-on", "switched-on-and-off-again"])
def test_a_flag_that_changed_only_since_the_incident_began_is_left_as_it_is(
        since_the_onset: list[FlagChange], mode: FailureMode) -> None:
    # None of these changes began the incident. Switched off, it is a person's repair of
    # a change made further back than was read, and undoing it brings the fault back.
    Scenario() \
        .given(
            naming_the_flag := a_hypothesis_blaming(mode, subject=DONT_CARE_FLAG)
        ) \
        .when(lambda: propose_action(
            naming_the_flag,
            Circumstances(service=DONT_CARE_SERVICE, flag_changes=since_the_onset,
                          onset=THE_ONSET)
        )) \
        .then(_the_refusal_is(Refusal.FLAG_CHANGED_ONLY_SINCE))


@pytest.mark.unit
@pytest.mark.parametrize("moves", [
    [an_enabling_of(DONT_CARE_FLAG, at=BEFORE_THE_ONSET),
     a_disabling_of(DONT_CARE_FLAG, at=AFTER_THE_ONSET)],
    [an_enabling_of(DONT_CARE_FLAG, at=AFTER_THE_ONSET),
     a_disabling_of(DONT_CARE_FLAG, at=LATER_AFTER_THE_ONSET)]
], ids=["switched-on-before-they-stopped", "switched-on-as-they-stopped"])
def test_a_flag_put_back_after_the_readings_stopped_is_left_as_it_was_put(
        moves: list[FlagChange]) -> None:
    # The last of them is somebody's answer to the first, whichever side of the first
    # silent minute that one fell on.
    Scenario() \
        .given(
            naming_the_flag := a_hypothesis_blaming(FailureMode.FEATURE_FLAG_TOGGLE,
                                                    subject=DONT_CARE_FLAG)
        ) \
        .when(lambda: propose_action(
            naming_the_flag,
            Circumstances(service=DONT_CARE_SERVICE, flag_changes=moves, onset=THE_ONSET,
                          readings_stop_at_the_onset=True)
        )) \
        .then(_the_refusal_is(Refusal.FLAG_ALREADY_PUT_BACK))


@pytest.mark.unit
def test_a_flag_switched_on_as_the_readings_stopped_is_switched_off() -> None:
    # The onset is then the first minute nothing was heard in, and a series read less
    # often than every minute goes quiet before the change that ended it.
    some_alerting_service = "kukibuki-service"

    Scenario() \
        .given(
            naming_the_flag := a_hypothesis_blaming(FailureMode.FEATURE_FLAG_TOGGLE,
                                                    subject=DONT_CARE_FLAG)
        ) \
        .when(lambda: propose_action(
            naming_the_flag,
            Circumstances(service=some_alerting_service,
                          flag_changes=[an_enabling_of(DONT_CARE_FLAG, at=AFTER_THE_ONSET)],
                          onset=THE_ONSET, readings_stop_at_the_onset=True)
        )) \
        .then(_it_switches_off(DONT_CARE_FLAG, of=some_alerting_service))


@pytest.mark.unit
@pytest.mark.parametrize("mode", [FailureMode.FEATURE_FLAG_TOGGLE,
                                  FailureMode.SILENT_DATA_CORRUPTION],
                         ids=["a-flag-toggle", "damage-a-change-left"])
@pytest.mark.parametrize("deploys", [None, []], ids=["deploys-unread", "no-deploys"])
def test_a_change_of_who_gets_a_flag_is_left_to_a_person(
        mode: FailureMode, deploys: list[ChangeEvent] | None) -> None:
    # Argus switches a flag and nothing else. It is told so whether or not the deploys were
    # read: the change is the one the candidate names.
    Scenario() \
        .given(
            naming_the_flag := a_hypothesis_blaming(mode, subject=DONT_CARE_FLAG)
        ) \
        .when(lambda: propose_action(
            naming_the_flag,
            Circumstances(service=DONT_CARE_SERVICE,
                          flag_changes=[a_change_of_who_gets(DONT_CARE_FLAG,
                                                             at=IN_THE_ONSET_S_MINUTE)],
                          deployments=deploys, onset=THE_ONSET)
        )) \
        .then(_the_refusal_is(Refusal.FLAG_AUDIENCE_CHANGED))


@pytest.mark.unit
@pytest.mark.parametrize("since", [
    [a_disabling_of(DONT_CARE_FLAG, at=AFTER_THE_ONSET)],
    [a_change_of_who_gets(DONT_CARE_FLAG, before="everybody", after="5% of users",
                          at=AFTER_THE_ONSET)],
    [a_change_of_who_gets(DONT_CARE_FLAG, before="everybody", after="50% of users",
                          at=AFTER_THE_ONSET),
     a_change_of_who_gets(DONT_CARE_FLAG, before="50% of users", after="5% of users",
                          at=LATER_AFTER_THE_ONSET)],
    [a_change_of_who_gets(DONT_CARE_FLAG, before="everybody", after="5% of users",
                          at=AFTER_THE_ONSET),
     a_change_of_who_gets(DONT_CARE_FLAG, before="20% of users", after="30% of users",
                          at=LATER_AFTER_THE_ONSET)]
], ids=["switched-off", "put-back", "put-back-in-two-steps",
        "put-back-and-another-rule-changed-since"])
@pytest.mark.parametrize("before_it", [[], [an_enabling_of(DONT_CARE_FLAG, at=BEFORE_THE_ONSET)]],
                         ids=["alone", "after-a-switch-on"])
def test_a_change_of_who_gets_a_flag_that_was_put_back_leaves_nothing_to_undo(
        before_it: list[RecordedFlagChange], since: list[RecordedFlagChange]) -> None:
    # Told to put it back, a person would go to do what somebody has done.
    the_widening = a_change_of_who_gets(DONT_CARE_FLAG, before="5% of users", after="everybody",
                                        at=IN_THE_ONSET_S_MINUTE)

    Scenario() \
        .given(
            naming_the_flag := a_hypothesis_blaming(FailureMode.FEATURE_FLAG_TOGGLE,
                                                    subject=DONT_CARE_FLAG)
        ) \
        .when(lambda: propose_action(
            naming_the_flag,
            Circumstances(service=DONT_CARE_SERVICE,
                          flag_changes=[*before_it, the_widening, *since], onset=THE_ONSET)
        )) \
        .then(_the_refusal_is(Refusal.FLAG_ALREADY_PUT_BACK))


@pytest.mark.unit
@pytest.mark.parametrize(("blamed", "since"), [
    pytest.param(("5% of users", "50% of users"), ("20% of users", "5% of users"),
                 id="narrowed-to-the-share-it-had"),
    pytest.param(("no such rule", "50% of users"), ("20% of users", "no such rule"),
                 id="taken-away-as-it-was-added")
])
def test_another_rule_that_ends_where_the_blamed_one_began_puts_nothing_back(
        blamed: tuple[str, str], since: tuple[str, str]) -> None:
    # A flag is given by several rules, and each is followed by what it was changed from.
    # Taken for a repair, what widened the flag would be left as it is and nobody told.
    some_before, some_after = blamed
    another_before, another_after = since

    Scenario() \
        .given(
            naming_the_flag := a_hypothesis_blaming(FailureMode.FEATURE_FLAG_TOGGLE,
                                                    subject=DONT_CARE_FLAG)
        ) \
        .when(lambda: propose_action(
            naming_the_flag,
            Circumstances(service=DONT_CARE_SERVICE,
                          flag_changes=[
                              a_change_of_who_gets(DONT_CARE_FLAG, before=some_before,
                                                   after=some_after, at=IN_THE_ONSET_S_MINUTE),
                              a_change_of_who_gets(DONT_CARE_FLAG, before=another_before,
                                                   after=another_after, at=AFTER_THE_ONSET)
                          ],
                          onset=THE_ONSET)
        )) \
        .then(_the_refusal_is(Refusal.FLAG_AUDIENCE_CHANGED))


@pytest.mark.unit
@pytest.mark.parametrize("since", [
    [],
    [a_change_of_who_gets(DONT_CARE_FLAG, before="everybody", after="50% of users",
                          at=AFTER_THE_ONSET)],
    [a_disabling_of(DONT_CARE_FLAG, at=AFTER_THE_ONSET),
     an_enabling_of(DONT_CARE_FLAG, at=LATER_AFTER_THE_ONSET)]
], ids=["nothing-since", "narrowed-and-not-put-back", "switched-off-and-on-again"])
def test_a_flag_switched_on_and_then_widened_is_switched_off(
        since: list[RecordedFlagChange]) -> None:
    # The change is not Argus's to put back, and the switch before it is: the flag was on
    # as who gets it changed, and off is a state the service ran in.
    some_alerting_service = "kukibuki-service"

    Scenario() \
        .given(
            naming_the_flag := a_hypothesis_blaming(FailureMode.FEATURE_FLAG_TOGGLE,
                                                    subject=DONT_CARE_FLAG)
        ) \
        .when(lambda: propose_action(
            naming_the_flag,
            Circumstances(service=some_alerting_service,
                          flag_changes=[an_enabling_of(DONT_CARE_FLAG, at=BEFORE_THE_ONSET),
                                        a_change_of_who_gets(DONT_CARE_FLAG,
                                                             at=IN_THE_ONSET_S_MINUTE),
                                        *since],
                          onset=THE_ONSET)
        )) \
        .then(_it_switches_off(DONT_CARE_FLAG, of=some_alerting_service))


@pytest.mark.unit
def test_a_switch_the_incident_began_with_is_undone_whoever_got_the_flag_since() -> None:
    some_alerting_service = "kukibuki-service"

    Scenario() \
        .given(
            naming_the_flag := a_hypothesis_blaming(FailureMode.FEATURE_FLAG_TOGGLE,
                                                    subject=DONT_CARE_FLAG)
        ) \
        .when(lambda: propose_action(
            naming_the_flag,
            Circumstances(service=some_alerting_service,
                          flag_changes=[a_change_of_who_gets(DONT_CARE_FLAG,
                                                             at=BEFORE_THE_ONSET),
                                        an_enabling_of(DONT_CARE_FLAG, at=IN_THE_ONSET_S_MINUTE),
                                        a_change_of_who_gets(DONT_CARE_FLAG, at=AFTER_THE_ONSET)],
                          onset=THE_ONSET)
        )) \
        .then(_it_switches_off(DONT_CARE_FLAG, of=some_alerting_service))


@pytest.mark.unit
def test_who_gets_a_flag_changed_only_since_the_incident_began_is_left_as_it_is() -> None:
    Scenario() \
        .given(
            naming_the_flag := a_hypothesis_blaming(FailureMode.FEATURE_FLAG_TOGGLE,
                                                    subject=DONT_CARE_FLAG)
        ) \
        .when(lambda: propose_action(
            naming_the_flag,
            Circumstances(service=DONT_CARE_SERVICE,
                          flag_changes=[a_change_of_who_gets(DONT_CARE_FLAG,
                                                             at=AFTER_THE_ONSET)],
                          onset=THE_ONSET)
        )) \
        .then(_the_refusal_is(Refusal.FLAG_CHANGED_ONLY_SINCE))


THE_WIDENING = a_change_of_who_gets(DONT_CARE_FLAG, at=IN_THE_ONSET_S_MINUTE)


@pytest.mark.unit
@pytest.mark.parametrize(("changes", "expected"), [
    ([a_change_of_who_gets(DONT_CARE_FLAG, at=BEFORE_THE_ONSET), THE_WIDENING,
      a_change_of_who_gets("another-flag", at=IN_THE_ONSET_S_MINUTE),
      a_disabling_of(DONT_CARE_FLAG, at=AFTER_THE_ONSET)], THE_WIDENING),
    ([a_change_of_who_gets(DONT_CARE_FLAG, at=BEFORE_THE_ONSET),
      an_enabling_of(DONT_CARE_FLAG, at=IN_THE_ONSET_S_MINUTE)], None),
    ([a_change_of_who_gets(DONT_CARE_FLAG, at=AFTER_THE_ONSET)], None),
    ([], None),
    (None, None)
], ids=["the-newest-by-the-onset", "a-switch", "only-since", "none", "unread"])
def test_who_got_the_flag_an_incident_began_with_is_the_change_it_blames(
        changes: list[RecordedFlagChange] | None, expected: AudienceChange | None) -> None:
    Scenario() \
        .given(
            naming_the_flag := a_hypothesis_blaming(FailureMode.FEATURE_FLAG_TOGGLE,
                                                    subject=DONT_CARE_FLAG)
        ) \
        .when(lambda: the_audience_change_it_began_with(
            naming_the_flag,
            Circumstances(service=DONT_CARE_SERVICE, flag_changes=changes, onset=THE_ONSET)
        )) \
        .then(the_answer_was(expected))


@pytest.mark.unit
def test_silent_data_corruption_a_deployment_caused_is_answered_by_rolling_it_back() -> None:
    # The mode names the damage and not the change, so the action follows the
    # change the candidate named rather than the mode. A walk that reached for a
    # flag would have learned the flag scenario rather than the mode, and here
    # it would find no flag to revert and recommend nothing at all.
    the_deployment = a_deployment()
    naming_its_revision = a_hypothesis_blaming(
        FailureMode.SILENT_DATA_CORRUPTION, subject=the_deployment.reference
    )

    Scenario() \
        .given(naming_its_revision) \
        .when(lambda: propose_action(
            naming_its_revision,
            Circumstances(service=SOME_SERVICE_THE_ALERT_NAMES,
                          flag_changes=NO_FLAGS_CHANGED,
                          deployments=[the_deployment])
        )) \
        .then(_it_rolls_back(SOME_SERVICE_THE_ALERT_NAMES))


@pytest.mark.unit
def test_silent_data_corruption_naming_no_change_proposes_nothing_beside_a_deployment() -> None:
    # A deployment in the window is not a candidate blaming it. The walk reads
    # the deploy history over a window of its own, so the revision can be one the
    # Investigator never saw - and a rollback recommended for it sends a person
    # to undo somebody else's work for a fault nobody weighed.
    Scenario() \
        .given(naming_nothing := a_hypothesis_blaming(FailureMode.SILENT_DATA_CORRUPTION)) \
        .when(lambda: propose_action(
            naming_nothing,
            Circumstances(service=SOME_SERVICE_THE_ALERT_NAMES,
                          flag_changes=NO_FLAGS_CHANGED,
                          deployments=[a_deployment()])
        )) \
        .then(nothing_was_proposed())


@pytest.mark.unit
def test_silent_data_corruption_naming_no_change_proposes_nothing_beside_one_flag() -> None:
    # The flag history's half of the case above: one flag that moved is not a
    # candidate blaming it.
    Scenario() \
        .given(naming_nothing := a_hypothesis_blaming(FailureMode.SILENT_DATA_CORRUPTION)) \
        .when(lambda: propose_action(
            naming_nothing,
            Circumstances(service=SOME_SERVICE_THE_ALERT_NAMES,
                          flag_changes=[an_enabling_of(DONT_CARE_FLAG)])
        )) \
        .then(nothing_was_proposed())


@pytest.mark.unit
def test_silent_data_corruption_naming_a_revision_nobody_recorded_proposes_nothing() -> None:
    # The revision named is checked against what the platform recorded, as a
    # named flag is against the flag history: a name in no recorded change may
    # be one the model invented, and a deployment beside it is not the one blamed.
    some_revision_nobody_recorded = "4c810f22894e612ced87f5ee3f3062dfeb785050"
    naming_it = a_hypothesis_blaming(
        FailureMode.SILENT_DATA_CORRUPTION, subject=some_revision_nobody_recorded
    )

    Scenario() \
        .given(naming_it) \
        .when(lambda: propose_action(
            naming_it,
            Circumstances(service=SOME_SERVICE_THE_ALERT_NAMES,
                          flag_changes=NO_FLAGS_CHANGED,
                          deployments=[a_deployment()])
        )) \
        .then(nothing_was_proposed())


@pytest.mark.unit
def test_silent_data_corruption_with_no_change_recorded_proposes_nothing() -> None:
    # Not a rollback by default. A recommendation is still read and acted on by
    # a person, and a rollback with no deployment behind it sends somebody to
    # undo a week of somebody else's work for a fault it did not cause - a
    # migration, a console edit, anything neither history records.
    Scenario() \
        .given(a_hypothesis_blaming(FailureMode.SILENT_DATA_CORRUPTION)) \
        .when(lambda: propose_action(
            a_hypothesis_blaming(FailureMode.SILENT_DATA_CORRUPTION),
            Circumstances(service=SOME_SERVICE_THE_ALERT_NAMES,
                          flag_changes=NO_FLAGS_CHANGED,
                          deployments=[])
        )) \
        .then(nothing_was_proposed())


@pytest.mark.unit
def test_a_flag_the_corruption_names_wins_over_a_deployment_beside_it() -> None:
    # The more specific evidence is asked first. An estate deploys far more often
    # than it toggles, so a deployment in the window is the weaker claim, and a
    # recorded flag the candidate names is the stronger one.
    the_flag_it_names = "kuki-flag"
    naming_a_flag = a_hypothesis_blaming(
        FailureMode.SILENT_DATA_CORRUPTION, subject=the_flag_it_names
    )

    Scenario() \
        .given(naming_a_flag) \
        .when(lambda: propose_action(
            naming_a_flag,
            Circumstances(service=SOME_SERVICE_THE_ALERT_NAMES,
                          flag_changes=[an_enabling_of(the_flag_it_names)],
                          deployments=[a_deployment()])
        )) \
        .then(_the_action_proposed_names(the_flag_it_names))


@pytest.mark.unit
@pytest.mark.parametrize("subject", [SOME_FILE, f"{SOME_FILE}:MONTHS_KEPT"],
                         ids=["the-file", "a-setting-in-it"])
def test_corruption_naming_a_file_one_deploy_changed_is_answered_by_rolling_it_back(
        subject: str) -> None:
    # A candidate can blame the file a deploy changed rather than its revision.
    # What carried it is the deploy whose diff names that file among those it
    # changed, made by the end of the onset - the rule the write-up names it by.
    # Read as no recorded change, the walk refused the candidate as one the
    # record did not hold, beside a page whose own trigger named the deploy.
    naming_its_file = a_hypothesis_blaming(FailureMode.SILENT_DATA_CORRUPTION, subject=subject)

    Scenario() \
        .given(naming_its_file) \
        .when(lambda: propose_action(
            naming_its_file,
            _circumstances_where_the_file_was_changed_by([(SOME_REVISION, IN_THE_ONSET_S_MINUTE)])
        )) \
        .then(_it_rolls_back(SOME_SERVICE_THE_ALERT_NAMES))


@pytest.mark.unit
@pytest.mark.parametrize(("deploys", "recorded"), [
    ([(SOME_REVISION, IN_THE_ONSET_S_MINUTE), (ANOTHER_REVISION, IN_THE_ONSET_S_MINUTE)], True),
    ([(SOME_REVISION, AFTER_THE_ONSET)], True),
    ([(SOME_REVISION, IN_THE_ONSET_S_MINUTE)], False)
], ids=["two-deploys-changed-it", "changed-only-after-the-onset", "a-deploy-nobody-recorded"])
def test_corruption_naming_a_file_no_one_recorded_deploy_carried_proposes_nothing(
        deploys: list[tuple[str, str]], *, recorded: bool) -> None:
    # Two deploys, and the diffs cannot say which to undo; one made after the
    # incident began did not begin it; and one the platform did not record is
    # not the deploy a rollback of the service returns. Each would be a
    # rollback of a change nothing showed carried the damage.
    naming_the_file = a_hypothesis_blaming(FailureMode.SILENT_DATA_CORRUPTION, subject=SOME_FILE)

    Scenario() \
        .given(naming_the_file) \
        .when(lambda: propose_action(
            naming_the_file,
            _circumstances_where_the_file_was_changed_by(deploys, recorded=recorded)
        )) \
        .then(nothing_was_proposed())


@pytest.mark.unit
@pytest.mark.parametrize(("subject", "patches"), [
    (f"{SOME_VALUES_FILE}:cache.port", [ANOTHER_SETTING_MOVED, THE_PORT_MOVED]),
    (f"{SOME_VALUES_FILE}:cache.port", [THE_PORT_MOVED]),
    ("cache.port", [THE_PORT_MOVED])
], ids=["two-touched-the-file-and-one-moved-it", "one-moved-it", "one-moved-it-named-with-no-file"])
def test_corruption_a_moved_setting_left_is_answered_by_rolling_its_one_deploy_back(
        subject: str, patches: list[list[str]]) -> None:
    # What carried a setting is the deploy whose diff moved it, and not every one
    # that touched its file: told by the file, two deploys left nothing to
    # recommend beside a write-up that named the one.
    naming_the_setting = a_hypothesis_blaming(FailureMode.SILENT_DATA_CORRUPTION,
                                              subject=subject,
                                              from_state="6379", to_state="6380")

    Scenario() \
        .given(naming_the_setting) \
        .when(lambda: propose_action(naming_the_setting, _a_round_whose_deploys_made(patches))) \
        .then(_it_rolls_back(SOME_SERVICE_THE_ALERT_NAMES))


@pytest.mark.unit
def test_corruption_naming_a_setting_its_file_s_one_deploy_left_alone_proposes_nothing() -> None:
    # The deploy moved another setting of the same file. A rollback of it would
    # undo a change nothing blamed.
    naming_the_setting = a_hypothesis_blaming(FailureMode.SILENT_DATA_CORRUPTION,
                                              subject=f"{SOME_VALUES_FILE}:cache.port",
                                              from_state="6379", to_state="6380")

    Scenario() \
        .given(naming_the_setting) \
        .when(lambda: propose_action(naming_the_setting,
                                     _a_round_whose_deploys_made([ANOTHER_SETTING_MOVED]))) \
        .then(nothing_was_proposed())


@pytest.mark.unit
@pytest.mark.parametrize("subject", [SOME_FILE, "the month total record_purchase keeps"],
                         ids=["the-file-it-changed", "prose"])
def test_corruption_that_moved_to_a_deployed_revision_is_answered_by_rolling_it_back(
        subject: str) -> None:
    # A candidate can word what went wrong and name the revision as the state it
    # moved to. The write-up dates its trigger by that, and so is the action chosen.
    naming_the_revision_it_moved_to = a_hypothesis_blaming(
        FailureMode.SILENT_DATA_CORRUPTION, subject=subject,
        from_state=ANOTHER_REVISION, to_state=SOME_REVISION
    )

    Scenario() \
        .given(naming_the_revision_it_moved_to) \
        .when(lambda: propose_action(
            naming_the_revision_it_moved_to,
            _circumstances_where_the_file_was_changed_by([(SOME_REVISION, IN_THE_ONSET_S_MINUTE)])
        )) \
        .then(_it_rolls_back(SOME_SERVICE_THE_ALERT_NAMES))


@pytest.mark.unit
def test_corruption_that_moved_to_a_revision_deployed_since_the_onset_proposes_nothing() -> None:
    # It went out after the damage began, so it did not begin it.
    naming_the_revision_it_moved_to = a_hypothesis_blaming(
        FailureMode.SILENT_DATA_CORRUPTION, subject="the month total record_purchase keeps",
        from_state=ANOTHER_REVISION, to_state=SOME_REVISION
    )

    Scenario() \
        .given(naming_the_revision_it_moved_to) \
        .when(lambda: propose_action(
            naming_the_revision_it_moved_to,
            _circumstances_where_the_file_was_changed_by([(SOME_REVISION, AFTER_THE_ONSET)])
        )) \
        .then(nothing_was_proposed())


@pytest.mark.unit
def test_corruption_whose_subject_is_a_revision_is_rolled_back_whenever_it_was_deployed() -> None:
    naming_the_revision = a_hypothesis_blaming(FailureMode.SILENT_DATA_CORRUPTION,
                                               subject=SOME_REVISION)

    Scenario() \
        .given(naming_the_revision) \
        .when(lambda: propose_action(
            naming_the_revision,
            _circumstances_where_the_file_was_changed_by([(SOME_REVISION, AFTER_THE_ONSET)])
        )) \
        .then(_it_rolls_back(SOME_SERVICE_THE_ALERT_NAMES))


@pytest.mark.unit
@pytest.mark.parametrize(("from_state", "to_state"),
                         [("off", "on"), (ANOTHER_REVISION, SOME_REVISION)],
                         ids=["a-key-of-its-name-moved", "a-revision-in-the-state-it-moved-to"])
def test_a_flag_put_back_is_no_reason_to_roll_a_deploy_back(from_state: str,
                                                            to_state: str) -> None:
    # The candidate named the flag, and somebody has undone it. A deploy that
    # moved a key of the same name, or that the candidate's states mention, is
    # not what it blamed.
    naming_the_flag = a_hypothesis_blaming(FailureMode.SILENT_DATA_CORRUPTION,
                                           subject=DONT_CARE_FLAG,
                                           from_state=from_state, to_state=to_state)
    a_key_of_its_name_moved = ["@@ -1,2 +1,2 @@",
                               f"-{DONT_CARE_FLAG}: off", f"+{DONT_CARE_FLAG}: on"]
    put_back = _a_flag_put_back_since_the_onset()
    beside_a_deploy = replace(
        _a_round_whose_deploys_made([a_key_of_its_name_moved]),
        flag_changes=put_back.flag_changes, onset=put_back.onset
    )

    Scenario() \
        .given(naming_the_flag, beside_a_deploy) \
        .when(lambda: propose_action(naming_the_flag, beside_a_deploy)) \
        .then(nothing_was_proposed())


@pytest.mark.unit
def test_a_deployment_recorded_changes_nothing_for_any_other_mode() -> None:
    # One mode reads the deploy history. A leak answered by a restart must not
    # change because a revision happened to go out while the heap climbed.
    Scenario() \
        .given(a_leak := a_hypothesis_blaming(FailureMode.RESOURCE_LEAK)) \
        .when(lambda: propose_action(
            a_leak,
            Circumstances(service=DONT_CARE_SERVICE,
                          flag_changes=NO_FLAGS_CHANGED,
                          deployments=[a_deployment()])
        )) \
        .then(_the_service_to_restart_is(DONT_CARE_SERVICE))


@pytest.mark.unit
def test_a_monitoring_blind_spot_is_answered_by_rolling_the_deployment_back() -> None:
    # The fourth mode reaching this strategy, and the only one where what the
    # rollback restores is the sight of the service rather than its behaviour.
    # Nothing about the shop got worse - what got worse is what can be seen of
    # it - so what says the action worked is the readings existing again rather
    # than a level coming back down.
    #
    # A flag is handed in and must not be acted on. The blind spot is staged by
    # a revision that stopped the rows reaching the scrape, and a flag that
    # happened to move while that revision was running is a coincidence: a
    # revert would reverse something that was never the cause, and would then
    # be judged against readings that are still absent.
    #
    # Registered rather than left out, for the reason silent data corruption is:
    # a mode absent from this mapping answers `None`, which is refused as
    # nothing answering the kind of failure at all - so an incident Argus had
    # diagnosed correctly, and could have ended in seconds by returning one
    # deployment, would escalate to a person with no action named.
    Scenario() \
        .given(a_hypothesis_blaming(FailureMode.MONITORING_BLIND_SPOT)) \
        .when(lambda: propose_action(
            a_hypothesis_blaming(FailureMode.MONITORING_BLIND_SPOT),
            Circumstances(service=SOME_SERVICE_THE_ALERT_NAMES,
                          flag_changes=[an_enabling_of(DONT_CARE_FLAG)])
        )) \
        .then(_it_rolls_back(SOME_SERVICE_THE_ALERT_NAMES))


@pytest.mark.unit
def test_an_in_flight_compatibility_break_is_answered_by_rolling_the_deployment_back() -> None:
    # The third mode reaching this strategy, and the first whose reason is not
    # that the revision carried the fault. Neither revision did - each one alone
    # would work - so what ends the incident is every replica arriving on one of
    # them, and returning the deployment is the call that does it. The account
    # differs and the action does not, which is this mapping being many-to-one
    # on purpose rather than by coincidence.
    Scenario() \
        .given(a_hypothesis_blaming(FailureMode.IN_FLIGHT_COMPATIBILITY_BREAK)) \
        .when(lambda: propose_action(
            a_hypothesis_blaming(FailureMode.IN_FLIGHT_COMPATIBILITY_BREAK),
            Circumstances(service=SOME_SERVICE_THE_ALERT_NAMES,
                          flag_changes=NO_FLAGS_CHANGED)
        )) \
        .then(_it_rolls_back(SOME_SERVICE_THE_ALERT_NAMES))


@pytest.mark.unit
def test_an_output_quality_degradation_is_answered_by_rolling_the_deployment_back() -> None:
    # Another mode reaching this strategy, and the one whose requests never
    # failed. The revision made the answers worse while every request still
    # succeeded as fast as before, so returning the deployment is what puts the
    # answers back - the account differs from a bad deployment's and the action
    # does not.
    #
    # Registered rather than left out, for the reason the blind spot is: a mode
    # absent from this mapping is refused as nothing answering it, and an
    # incident diagnosed correctly would escalate with no action named.
    Scenario() \
        .given(a_hypothesis_blaming(FailureMode.OUTPUT_QUALITY_DEGRADATION)) \
        .when(lambda: propose_action(
            a_hypothesis_blaming(FailureMode.OUTPUT_QUALITY_DEGRADATION),
            Circumstances(service=SOME_SERVICE_THE_ALERT_NAMES,
                          flag_changes=NO_FLAGS_CHANGED)
        )) \
        .then(_it_rolls_back(SOME_SERVICE_THE_ALERT_NAMES))


@pytest.mark.unit
def test_the_deployment_rolled_back_is_the_one_the_alert_names() -> None:
    # Not Argus's configuration, which would hardcode one deployment's answer
    # into the agent, and not the hypothesis, whose subject is the model's
    # description of what went wrong rather than the name of anything that
    # can be addressed.
    describing_a_symptom = a_hypothesis_blaming(
        FailureMode.CONFIG_INDUCED_FAILURE,
        subject="the summary cache (cache_hit_ratio at 0)"
    )

    Scenario() \
        .given(describing_a_symptom) \
        .when(lambda: propose_action(
            describing_a_symptom,
            Circumstances(service=SOME_SERVICE_THE_ALERT_NAMES,
                          flag_changes=NO_FLAGS_CHANGED)
        )) \
        .then(_it_rolls_back(SOME_SERVICE_THE_ALERT_NAMES))


@pytest.mark.unit
def test_a_rollback_names_no_revision_to_return_to() -> None:
    # Nothing at this layer could name one honestly: a deployment history
    # lives with the platform, behind the write tier, and a strategy inventing
    # an entry would be inventing a state to ship.
    Scenario() \
        .given(a_hypothesis_blaming(FailureMode.CONFIG_INDUCED_FAILURE)) \
        .when(lambda: propose_action(
            a_hypothesis_blaming(FailureMode.CONFIG_INDUCED_FAILURE),
            Circumstances(service=SOME_SERVICE_THE_ALERT_NAMES,
                          flag_changes=NO_FLAGS_CHANGED)
        )) \
        .then(_it_carries_nothing_but_the_service())


@pytest.mark.unit
def test_an_internal_dependency_is_answered_by_restarting_the_dependency() -> None:
    # The first mitigation ever addressed to something other than the service
    # that was paged. Every strategy before this one takes its subject from the
    # alert, which was right for as long as the alerting service was always the
    # faulty one - and this is the incident where it is not.
    the_dependency_that_is_slow = "io-pricing"

    Scenario() \
        .given(
            a_slow_neighbour := a_hypothesis_blaming(
                FailureMode.INTERNAL_DEPENDENCY_FAILURE,
                faulting_service=the_dependency_that_is_slow
            )
        ) \
        .when(
            lambda: RestartDependencyStrategy().propose(
                a_slow_neighbour,
                Circumstances(service="io-shop", flag_changes=NO_FLAGS_CHANGED)
            )
        ) \
        .then(_the_service_to_restart_is(the_dependency_that_is_slow))


@pytest.mark.unit
@pytest.mark.parametrize("as_the_model_wrote_it", ["IO-Pricing", "pricing.io-internal.svc"],
                         ids=["in-another-case", "by-its-host"])
def test_the_dependency_to_restart_is_addressed_as_the_register_names_it(
        as_the_model_wrote_it: str) -> None:
    # The name the platform knows it by, and the one an earlier restart of it is
    # remembered under.
    Scenario() \
        .given(
            a_slow_neighbour := a_hypothesis_blaming(FailureMode.INTERNAL_DEPENDENCY_FAILURE,
                                                     faulting_service=as_the_model_wrote_it)
        ) \
        .when(
            lambda: RestartDependencyStrategy().propose(
                a_slow_neighbour,
                Circumstances(service="io-shop", flag_changes=NO_FLAGS_CHANGED,
                              dependencies=[_an_entry("kuki-pay", host="api.kuki.example"),
                                            _an_entry("io-pricing",
                                                      host="pricing.io-internal.svc")])
            )
        ) \
        .then(_the_service_to_restart_is("io-pricing"))


@pytest.mark.unit
@pytest.mark.parametrize("as_the_model_wrote_it", [
    "io-pricing", "IO-Pricing", "pricing.internal", "pricing-batch.internal"
], ids=["by-its-name", "in-another-case", "by-one-host", "by-the-other-host"])
def test_a_dependency_listed_at_two_hosts_is_restarted_by_its_name(
        as_the_model_wrote_it: str) -> None:
    # Two entries and one service, so there is nothing to choose between.
    Scenario() \
        .given(
            a_slow_neighbour := a_hypothesis_blaming(FailureMode.INTERNAL_DEPENDENCY_FAILURE,
                                                     faulting_service=as_the_model_wrote_it)
        ) \
        .when(
            lambda: RestartDependencyStrategy().propose(
                a_slow_neighbour,
                Circumstances(service="io-shop", flag_changes=NO_FLAGS_CHANGED,
                              dependencies=[_an_entry("io-pricing", host="pricing.internal"),
                                            _an_entry("io-pricing",
                                                      host="pricing-batch.internal")])
            )
        ) \
        .then(_the_service_to_restart_is("io-pricing"))


@pytest.mark.unit
def test_a_dependency_listed_twice_at_one_host_is_restarted_by_its_name() -> None:
    # As it is where the register has an entry for each thing it is called for.
    Scenario() \
        .given(
            a_slow_neighbour := a_hypothesis_blaming(FailureMode.INTERNAL_DEPENDENCY_FAILURE,
                                                     faulting_service="pricing.internal")
        ) \
        .when(
            lambda: RestartDependencyStrategy().propose(
                a_slow_neighbour,
                Circumstances(service="io-shop", flag_changes=NO_FLAGS_CHANGED,
                              dependencies=[_an_entry("io-pricing", host="pricing.internal"),
                                            _an_entry("io-pricing", host="pricing.internal")])
            )
        ) \
        .then(_the_service_to_restart_is("io-pricing"))


@pytest.mark.unit
@pytest.mark.parametrize("register", [
    [],
    [_an_entry("kuki-pay", host="api.kuki.example")],
    [_an_entry("io-prices", host="io-pricing"), _an_entry("io-quotes", host="io-pricing")]
], ids=["nothing-listed", "not-listed", "two-it-could-be"])
def test_a_dependency_the_register_does_not_tell_keeps_the_name_it_was_given(
        register: list[ServiceDependency]) -> None:
    # Proposed all the same, for the gate to refuse with the name in its line. Aimed at
    # one of two, the restart would be a guess.
    Scenario() \
        .given(
            a_slow_neighbour := a_hypothesis_blaming(FailureMode.INTERNAL_DEPENDENCY_FAILURE,
                                                     faulting_service="io-pricing")
        ) \
        .when(
            lambda: RestartDependencyStrategy().propose(
                a_slow_neighbour,
                Circumstances(service="io-shop", flag_changes=NO_FLAGS_CHANGED,
                              dependencies=register)
            )
        ) \
        .then(_the_service_to_restart_is("io-pricing"))


@pytest.mark.unit
def test_the_alerting_service_is_not_what_gets_restarted() -> None:
    # Said as its own case rather than left to the one above, because the two
    # can both be satisfied by accident: a strategy that read the alert would
    # pass the test above if the test happened to name the same service. Here
    # they are deliberately different, and what must not come back is the one
    # the alert named.
    Scenario() \
        .given(
            a_slow_neighbour := a_hypothesis_blaming(
                FailureMode.INTERNAL_DEPENDENCY_FAILURE,
                faulting_service="io-pricing"
            )
        ) \
        .when(
            lambda: RestartDependencyStrategy().propose(
                a_slow_neighbour,
                Circumstances(service="io-shop", flag_changes=NO_FLAGS_CHANGED)
            )
        ) \
        .then(_it_is_not_a_restart_of("io-shop"))


@pytest.mark.unit
def test_a_dependency_failure_naming_no_service_proposes_nothing() -> None:
    # Unlike the leak, which always has something to restart. Here the address
    # is the whole of what the strategy has to work from, and an answer that
    # fell back to the alerting service would restart the one process this
    # incident has established is healthy - and would then read the shop's
    # unchanged telemetry as evidence that restarting does not help.
    Scenario() \
        .given(
            a_diagnosis_with_no_address := a_hypothesis_blaming(
                FailureMode.INTERNAL_DEPENDENCY_FAILURE
            )
        ) \
        .when(
            lambda: RestartDependencyStrategy().propose(
                a_diagnosis_with_no_address,
                Circumstances(service="io-shop", flag_changes=NO_FLAGS_CHANGED)
            )
        ) \
        .then(nothing_was_proposed())


@pytest.mark.unit
def test_the_registry_argus_ships_answers_an_internal_dependency_failure() -> None:
    Scenario() \
        .given(
            a_slow_neighbour := a_hypothesis_blaming(
                FailureMode.INTERNAL_DEPENDENCY_FAILURE,
                faulting_service="io-pricing"
            )
        ) \
        .when(
            lambda: propose_action(
                a_slow_neighbour,
                Circumstances(service="io-shop", flag_changes=NO_FLAGS_CHANGED)
            )
        ) \
        .then(_the_service_to_restart_is("io-pricing"))


@pytest.mark.unit
def test_demand_saturation_is_answered_by_scaling_the_deployment_out() -> None:
    # The fourth generic mitigation, and the first that adds something rather
    # than restoring something. What a saturated deployment needs is headroom it
    # never had, which none of the three that revert something can buy.
    Scenario() \
        .given(
            a_deployment_that_outgrew_its_size := a_hypothesis_blaming(
                FailureMode.DEMAND_SATURATION
            )
        ) \
        .when(
            lambda: ScaleOutStrategy().propose(
                a_deployment_that_outgrew_its_size,
                Circumstances(service=SOME_SERVICE_THE_ALERT_NAMES,
                              flag_changes=NO_FLAGS_CHANGED)
            )
        ) \
        .then(_it_scales_out(SOME_SERVICE_THE_ALERT_NAMES))


@pytest.mark.unit
def test_a_leak_and_a_saturated_service_reach_different_mitigations() -> None:
    # The pair, asked of the registry Argus ships, because the pair is the whole
    # claim: these are the two halves of resource exhaustion and they are
    # separated by what is done about them. Either mode asked alone would pass
    # with both of them mapped to the same strategy, which is exactly the
    # mistake the mode exists to prevent - a restart makes a saturated shop
    # briefly better before the load returns it.
    Scenario() \
        .given(
            the_two_halves_of_resource_exhaustion := [
                a_hypothesis_blaming(FailureMode.RESOURCE_LEAK),
                a_hypothesis_blaming(FailureMode.DEMAND_SATURATION)
            ]
        ) \
        .when(
            lambda: [
                propose_action(
                    hypothesis,
                    Circumstances(service=SOME_SERVICE_THE_ALERT_NAMES,
                                  flag_changes=NO_FLAGS_CHANGED)
                )
                for hypothesis in the_two_halves_of_resource_exhaustion
            ]
        ) \
        .then(
            _the_leak_restarts_and_the_saturation_scales(
                SOME_SERVICE_THE_ALERT_NAMES
            )
        )


@pytest.mark.unit
def test_the_deployment_scaled_out_is_the_one_the_alert_names() -> None:
    # Not the hypothesis, whose subject is the model's description of what ran
    # out of room rather than the name of anything a platform can be asked
    # about - and not a flag that happened to move while the load was climbing,
    # because no toggle causes traffic to arrive.
    describing_what_ran_out = a_hypothesis_blaming(
        FailureMode.DEMAND_SATURATION,
        subject="io-shop CPU (cpu_used_cores pinned at a 3.0 core limit)"
    )

    Scenario() \
        .given(
            a_flag_that_moved_meanwhile := [an_enabling_of(DONT_CARE_FLAG)]
        ) \
        .when(
            lambda: ScaleOutStrategy().propose(
                describing_what_ran_out,
                Circumstances(service=SOME_SERVICE_THE_ALERT_NAMES,
                              flag_changes=a_flag_that_moved_meanwhile)
            )
        ) \
        .then(_it_scales_out(SOME_SERVICE_THE_ALERT_NAMES))


@pytest.mark.unit
def test_a_scale_out_names_no_count_to_scale_to() -> None:
    # A stronger version of the reason a rollback names no revision. A target
    # count is meaningless without the count it replaces, that count is live
    # state only the write tier can read, and a strategy asserting six would be
    # asserting the deployment is running three - a fact no evidence in front of
    # it carries, and one that stops being true the moment anybody scales.
    Scenario() \
        .given(a_hypothesis_blaming(FailureMode.DEMAND_SATURATION)) \
        .when(lambda: propose_action(
            a_hypothesis_blaming(FailureMode.DEMAND_SATURATION),
            Circumstances(service=SOME_SERVICE_THE_ALERT_NAMES,
                          flag_changes=NO_FLAGS_CHANGED)
        )) \
        .then(_the_scale_out_carries_nothing_but_the_service())


@pytest.mark.unit
def test_accelerator_heterogeneity_is_answered_by_holding_the_fleet_to_its_card() -> None:
    # A drain: the replica the platform moved onto another card is moved back,
    # and nothing deployed changes. Asked of the registry Argus ships, because
    # the mapping from the mode is half of what is new.
    Scenario() \
        .given(
            a_replica_on_another_card := a_hypothesis_blaming(
                FailureMode.ACCELERATOR_HETEROGENEITY
            )
        ) \
        .when(
            lambda: propose_action(
                a_replica_on_another_card,
                Circumstances(service=SOME_SERVICE_THE_ALERT_NAMES,
                              flag_changes=NO_FLAGS_CHANGED,
                              placement=_a_replica_moved_onto_another_card())
            )
        ) \
        .then(_it_pins(SOME_SERVICE_THE_ALERT_NAMES, THE_FLEETS_CARD))


@pytest.mark.unit
def test_the_card_comes_from_the_placement_and_not_from_the_hypothesis_or_a_flag() -> None:
    # Which card to hold the fleet to is the placement's to say and nobody
    # else's: not the hypothesis's, whose subject is prose and here names the
    # other card, and not a flag that happened to move meanwhile - a replica
    # the platform moved is not something a flag did.
    Scenario() \
        .given(
            a_hypothesis_naming_the_wrong_card := a_hypothesis_blaming(
                FailureMode.ACCELERATOR_HETEROGENEITY,
                subject="NVIDIA-A100-SXM4-40GB"
            )
        ) \
        .when(
            lambda: PinToAcceleratorStrategy().propose(
                a_hypothesis_naming_the_wrong_card,
                Circumstances(service=SOME_SERVICE_THE_ALERT_NAMES,
                              flag_changes=[an_enabling_of(DONT_CARE_FLAG)],
                              placement=_a_replica_moved_onto_another_card())
            )
        ) \
        .then(_it_pins(SOME_SERVICE_THE_ALERT_NAMES, THE_FLEETS_CARD))


def _a_replica_moved_onto_another_card() -> RecordedPlacement:
    """Two pods on the fleet's card since long before the onset, and one
    placed half a minute before it on another."""
    onset = datetime(2026, 10, 7, 21, 41, tzinfo=UTC)

    return RecordedPlacement(
        onset=onset,
        pods=(
            PodPlacement(pod="io-shop-x2kqp", node="gpu-v100-0",
                         accelerator=THE_FLEETS_CARD,
                         started_at=onset - timedelta(hours=2)),
            PodPlacement(pod="io-shop-m4hvn", node="gpu-v100-1",
                         accelerator=THE_FLEETS_CARD,
                         started_at=onset - timedelta(hours=2)),
            PodPlacement(pod="io-shop-r7wzt", node="gpu-a100-0",
                         accelerator="NVIDIA-A100-SXM4-40GB",
                         started_at=onset - timedelta(seconds=30))
        )
    )


def _it_pins(service: str, card: str) -> Assertion[Action | Refusal]:
    def assertion(action: Action | Refusal) -> bool:
        if action != PinToAccelerator(service=service, accelerator=card):
            raise AssertionError(
                f"Expected [{service}] to be held to [{card}], and the "
                f"strategy proposed {action!r}."
            )

        return True

    return assertion


def _no_strategies() -> Strategies:
    """A registry that answers for no cause at all.

    Spelled out rather than written as a bare `{}` at each call, because an
    empty mapping needs its type named for it to be one of these.
    """
    return {}


@pytest.mark.unit
def test_state_divergence_is_answered_by_discarding_the_entries_named() -> None:
    # The sixth generic mitigation, and the first that removes rather than puts
    # back. What makes it a complete fix is that the authority it was derived
    # from never moved: the entries go, and the next read works the figure out
    # again from data nothing touched.
    some_stale_keys = ("io-shop:summary:shopper-3", "io-shop:summary:shopper-7")

    Scenario() \
        .given(
            a_promoted_stale_replica := a_hypothesis_blaming(
                FailureMode.STATE_DIVERGENCE
            )
        ) \
        .when(
            lambda: propose_action(
                a_promoted_stale_replica,
                Circumstances(service=DONT_CARE_SERVICE,
                              flag_changes=NO_FLAGS_CHANGED,
                              stale_entry_keys=some_stale_keys)
            )
        ) \
        .then(
            _the_entries_discarded_are(some_stale_keys)
        )


@pytest.mark.unit
def test_the_entries_discarded_are_the_evidence_s_exactly_and_entirely() -> None:
    # The keys travel as data from the check that found them to the call that
    # removes them, and nothing in between may add one, drop one or reorder
    # them. Duplicates and an unsorted order are both in here on purpose: a
    # strategy that passed them through a set would answer with the same count
    # and a different collection.
    many_stale_keys = tuple(
        f"io-shop:summary:shopper-{index}" for index in (9, 2, 2, 40, 1)
    )

    Scenario() \
        .given(
            a_promoted_stale_replica := a_hypothesis_blaming(
                FailureMode.STATE_DIVERGENCE
            )
        ) \
        .when(
            lambda: propose_action(
                a_promoted_stale_replica,
                Circumstances(service=DONT_CARE_SERVICE,
                              flag_changes=NO_FLAGS_CHANGED,
                              stale_entry_keys=many_stale_keys)
            )
        ) \
        .then(
            _the_entries_discarded_are(many_stale_keys)
        )


@pytest.mark.unit
def test_a_divergence_naming_no_entries_proposes_nothing() -> None:
    # Not an empty discard. An action that reached the store and removed nothing
    # comes back with a count of zero, and a zero is indistinguishable from
    # entries somebody else had already discarded - so the attempt would be
    # confirmed by a receipt saying nothing happened.
    Scenario() \
        .given(
            a_divergence_naming_nothing := a_hypothesis_blaming(
                FailureMode.STATE_DIVERGENCE
            )
        ) \
        .when(
            lambda: propose_action(
                a_divergence_naming_nothing,
                Circumstances(service=DONT_CARE_SERVICE,
                              flag_changes=NO_FLAGS_CHANGED,
                              stale_entry_keys=())
            )
        ) \
        .then(
            nothing_was_proposed()
        )


@pytest.mark.unit
def test_a_mode_carrying_no_entries_is_answered_as_it_always_was() -> None:
    # Every other mode reaches this lookup with nothing to discard, so an
    # absence of keys is the ordinary state of this input rather than a fault. A
    # leak answered by a restart must not change because a different mode
    # acquired a fourth kind of evidence.
    Scenario() \
        .given(
            a_leak := a_hypothesis_blaming(FailureMode.RESOURCE_LEAK)
        ) \
        .when(
            lambda: propose_action(
                a_leak,
                Circumstances(service=DONT_CARE_SERVICE, flag_changes=NO_FLAGS_CHANGED)
            )
        ) \
        .then(
            _the_service_to_restart_is(DONT_CARE_SERVICE)
        )


@pytest.mark.unit
def test_the_registry_argus_ships_answers_state_divergence() -> None:
    Scenario() \
        .given(
            the_mode_a_discard_answers := FailureMode.STATE_DIVERGENCE
        ) \
        .when(
            lambda: why_no_mitigation_answers(the_mode_a_discard_answers)
        ) \
        .then(
            _the_refusal_is(None)
        )


class _StandInStrategy:
    """A strategy built to answer one particular thing.

    A class rather than `create_autospec`, because it is registered as a strategy
    and says its one answer to whatever it is asked.
    """

    def __init__(self, answering: Action | Refusal) -> None:
        self._answering = answering

    def propose(self,
                dont_care_hypothesis: Hypothesis,
                dont_care_circumstances: Circumstances) -> Action | Refusal:
        return self._answering


THE_BLAMED = "2222222"
THE_ONE_RUNNING = "3333333"
_EVERY_MODE_A_ROLLBACK_ANSWERS = pytest.mark.parametrize("mode", [
    FailureMode.BAD_DEPLOYMENT, FailureMode.CONFIG_INDUCED_FAILURE,
    FailureMode.IN_FLIGHT_COMPATIBILITY_BREAK, FailureMode.OUTPUT_QUALITY_DEGRADATION
])


@pytest.mark.unit
@_EVERY_MODE_A_ROLLBACK_ANSWERS
@pytest.mark.parametrize("subject", [THE_BLAMED, "the build that went out before it failed"],
                         ids=["the candidate names it", "only its minute says it"])
def test_nothing_is_rolled_back_where_another_revision_was_deployed_since_the_incident_began(
    subject: str, mode: FailureMode
) -> None:
    # The platform goes back from the newest, so what a person deployed as a repair would
    # be taken away for the very revision that is blamed.
    Scenario() \
        .given(
            blaming_the_first := a_hypothesis_blaming(mode, subject=subject),
            deployed_twice := Circumstances(
                service=SOME_SERVICE_THE_ALERT_NAMES, flag_changes=NO_FLAGS_CHANGED,
                deployments=[_a_deploy_of(THE_BLAMED, BEFORE_THE_ONSET),
                             _a_deploy_of(THE_ONE_RUNNING, AFTER_THE_ONSET)],
                onset=THE_ONSET
            )
        ) \
        .when(lambda: (propose_action(blaming_the_first, deployed_twice),
                       deployed_after_the_blamed(blaming_the_first, deployed_twice))) \
        .then(the_answer_was((
            Refusal.DEPLOYED_AGAIN_SINCE,
            DeployedAgain(began_with=THE_BLAMED, running=THE_ONE_RUNNING)
        )))


@pytest.mark.unit
@pytest.mark.parametrize(("deployed", "subject", "onset", "readings_stop"), [
    pytest.param([(THE_BLAMED, BEFORE_THE_ONSET)], "", THE_ONSET, False,
                 id="the blamed is the newest"),
    pytest.param([(THE_BLAMED, BEFORE_THE_ONSET), (THE_BLAMED, AFTER_THE_ONSET)], "",
                 THE_ONSET, False, id="the same revision again"),
    pytest.param([(THE_ONE_RUNNING, BEFORE_THE_ONSET), (THE_BLAMED, AFTER_THE_ONSET)],
                 THE_BLAMED, THE_ONSET, False, id="the blamed landed after the first bad minute"),
    pytest.param([(THE_BLAMED, AFTER_THE_ONSET)], "", THE_ONSET, False,
                 id="nothing by the onset was read"),
    pytest.param([(THE_ONE_RUNNING, BEFORE_THE_ONSET), (THE_BLAMED, AFTER_THE_ONSET)], "",
                 THE_ONSET, True, id="the readings stop at the onset"),
    pytest.param([(THE_BLAMED, BEFORE_THE_ONSET), (THE_ONE_RUNNING, AFTER_THE_ONSET)], "",
                 None, False, id="nothing dates the incident"),
    pytest.param([], "", THE_ONSET, False, id="no deploy was read")
])
def test_a_rollback_stands_where_nothing_says_a_later_revision_runs(
    deployed: list[tuple[str, str]], subject: str, onset: datetime | None,
    *, readings_stop: bool
) -> None:
    Scenario() \
        .given(
            blaming_a_deploy := a_hypothesis_blaming(FailureMode.BAD_DEPLOYMENT,
                                                     subject=subject or "a build")
        ) \
        .when(lambda: propose_action(blaming_a_deploy, Circumstances(
            service=SOME_SERVICE_THE_ALERT_NAMES, flag_changes=NO_FLAGS_CHANGED,
            deployments=[_a_deploy_of(revision, at) for revision, at in deployed],
            onset=onset, readings_stop_at_the_onset=readings_stop
        ))) \
        .then(_it_rolls_back(SOME_SERVICE_THE_ALERT_NAMES))


# Four deployments in the order they were made, all by the end of the onset. The second
# moved the port in the values file, and the two after it changed another file.
THE_FIRST = "1b0c5d1e9a7f4c3b2d6e8f0a1c3b5d7e9f1a2b4c"
THE_SECOND = SOME_REVISION
THE_THIRD = ANOTHER_REVISION
THE_NEWEST = "9e8d7c6b5a4f3e2d1c0b9a8f7e6d5c4b3a2f1e0d"
A_DAY_BEFORE = "2026-08-19T11:03:00Z"

_HOWEVER_THE_SECOND_IS_BLAMED = pytest.mark.parametrize(("subject", "from_state", "to_state"), [
    (THE_SECOND, None, None),
    (THE_SECOND[:7], None, None),
    ("the build that went out", THE_FIRST, f"{THE_SECOND[:7]} (dont care)"),
    ("cache.port", "6379", "6380"),
    (SOME_VALUES_FILE, None, None)
], ids=["whole", "by-a-short-sha", "in-the-state-it-moved-to", "by-the-setting-it-moved",
        "by-the-file-it-changed"])


@pytest.mark.unit
@pytest.mark.parametrize("mode", [
    FailureMode.BAD_DEPLOYMENT, FailureMode.CONFIG_INDUCED_FAILURE,
    FailureMode.IN_FLIGHT_COMPATIBILITY_BREAK, FailureMode.OUTPUT_QUALITY_DEGRADATION,
    FailureMode.MONITORING_BLIND_SPOT, FailureMode.SILENT_DATA_CORRUPTION
])
@pytest.mark.parametrize("onset", [THE_ONSET, None], ids=["dated", "nothing-dates-it"])
@_HOWEVER_THE_SECOND_IS_BLAMED
def test_nothing_is_rolled_back_where_the_deployment_blamed_is_not_the_newest(
    subject: str, from_state: str | None, to_state: str | None, onset: datetime | None,
    mode: FailureMode
) -> None:
    # The platform goes back from the newest: a harmless change would be taken away, and
    # the fault left in the revision under it.
    Scenario() \
        .given(
            blaming_the_second := a_hypothesis_blaming(mode, subject=subject,
                                                       from_state=from_state, to_state=to_state),
            four_deployed := replace(_a_round_the_second_of_four_broke(), onset=onset)
        ) \
        .when(lambda: (propose_action(blaming_the_second, four_deployed),
                       deployed_after_the_blamed(blaming_the_second, four_deployed))) \
        .then(the_answer_was((
            Refusal.NEWEST_DEPLOY_NOT_BLAMED,
            DeployedAgain(began_with=THE_SECOND, running=THE_NEWEST)
        )))


@pytest.mark.unit
@pytest.mark.parametrize(("deployed", "the_newest_read_as", "refusal"), [
    pytest.param([(THE_SECOND, BEFORE_THE_ONSET), (THE_THIRD, BEFORE_THE_ONSET),
                  (THE_NEWEST, AFTER_THE_ONSET)], None,
                 Refusal.NEWEST_DEPLOY_NOT_BLAMED, id="another between the two"),
    pytest.param([(THE_SECOND, BEFORE_THE_ONSET), (THE_NEWEST, AFTER_THE_ONSET)], None,
                 Refusal.DEPLOYED_AGAIN_SINCE, id="the next one after it"),
    pytest.param([(THE_SECOND, BEFORE_THE_ONSET), (THE_NEWEST, AFTER_THE_ONSET),
                  (THE_NEWEST, LATER_AFTER_THE_ONSET)], DeploymentComparison.COMPARED,
                 Refusal.DEPLOYED_AGAIN_SINCE, id="the next one after it, synced again"),
    pytest.param([(THE_SECOND, BEFORE_THE_ONSET), (THE_NEWEST, AFTER_THE_ONSET),
                  (THE_NEWEST, LATER_AFTER_THE_ONSET)], DeploymentComparison.SAME_REVISION,
                 Refusal.NEWEST_DEPLOY_NOT_BLAMED,
                 id="the next one after it, then its settings changed"),
    pytest.param([(THE_SECOND, BEFORE_THE_ONSET), (THE_NEWEST, AFTER_THE_ONSET),
                  (THE_NEWEST, LATER_AFTER_THE_ONSET)], None,
                 Refusal.NEWEST_DEPLOY_NOT_BLAMED,
                 id="the next one after it, deployed again with nothing saying what changed"),
    pytest.param([(THE_SECOND, BEFORE_THE_ONSET), (THE_NEWEST, BEFORE_THE_ONSET),
                  (THE_NEWEST, AFTER_THE_ONSET)], DeploymentComparison.COMPARED,
                 Refusal.NEWEST_DEPLOY_NOT_BLAMED, id="only synced again since the onset")
])
def test_a_rollback_is_said_to_return_to_the_blamed_only_where_it_would(
    deployed: list[tuple[str, str]], the_newest_read_as: DeploymentComparison | None,
    refusal: Refusal
) -> None:
    # The history keeps every sync, and a change of the platform's settings is one: the
    # platform then goes back to the newest revision itself, under its older settings.
    Scenario() \
        .given(
            blaming_the_second := a_hypothesis_blaming(FailureMode.BAD_DEPLOYMENT,
                                                       subject=THE_SECOND),
            a_round := replace(
                _a_round_of({}, deployed),
                deployment_changes={} if the_newest_read_as is None
                else {THE_NEWEST: DeploymentChanges(comparison=the_newest_read_as)})
        ) \
        .when(lambda: (propose_action(blaming_the_second, a_round),
                       deployed_after_the_blamed(blaming_the_second, a_round))) \
        .then(the_answer_was((
            refusal, DeployedAgain(began_with=THE_SECOND, running=THE_NEWEST)
        )))


@pytest.mark.unit
@pytest.mark.parametrize("onset", [THE_ONSET, None], ids=["dated", "nothing-dates-it"])
def test_a_setting_several_carried_and_the_newest_did_not_is_said_to_be_several_s(
    onset: datetime | None
) -> None:
    # Which of the two it is, nobody can tell, so neither is said to be blamed.
    Scenario() \
        .given(
            blaming_the_port := a_hypothesis_blaming(FailureMode.CONFIG_INDUCED_FAILURE,
                                                     subject="cache.port",
                                                     from_state="6379", to_state="6380"),
            two_moved_it := replace(
                _a_round_of({THE_SECOND: THE_PORT_MOVED, THE_THIRD: THE_PORT_MOVED,
                             THE_NEWEST: ANOTHER_SETTING_MOVED},
                            [(THE_SECOND, BEFORE_THE_ONSET), (THE_THIRD, BEFORE_THE_ONSET),
                             (THE_NEWEST, BEFORE_THE_ONSET)]),
                onset=onset)
        ) \
        .when(lambda: (propose_action(blaming_the_port, two_moved_it),
                       deployed_after_the_blamed(blaming_the_port, two_moved_it))) \
        .then(the_answer_was((Refusal.CARRIED_BY_SEVERAL_DEPLOYS, None)))


@pytest.mark.unit
def test_what_took_the_metrics_away_is_rolled_back_though_an_older_deploy_changed_its_file(
) -> None:
    # The readings end before it was made, so its minute says nothing against it.
    Scenario() \
        .given(
            blaming_the_file := a_hypothesis_blaming(FailureMode.MONITORING_BLIND_SPOT,
                                                     subject=SOME_VALUES_FILE),
            the_newest_changed_it_too := replace(
                _a_round_whose_deploys_each_moved_the_port(
                    [(THE_SECOND, A_DAY_BEFORE), (THE_NEWEST, LATER_AFTER_THE_ONSET)]),
                readings_stop_at_the_onset=True)
        ) \
        .when(lambda: propose_action(blaming_the_file, the_newest_changed_it_too)) \
        .then(_it_rolls_back(SOME_SERVICE_THE_ALERT_NAMES))


@pytest.mark.unit
def test_what_took_the_metrics_away_is_not_the_newest_where_only_an_older_deploy_carried_it(
) -> None:
    Scenario() \
        .given(
            blaming_the_port := a_hypothesis_blaming(FailureMode.MONITORING_BLIND_SPOT,
                                                     subject="cache.port",
                                                     from_state="6379", to_state="6380"),
            the_newest_moved_another := replace(
                _a_round_of({THE_SECOND: THE_PORT_MOVED, THE_NEWEST: ANOTHER_SETTING_MOVED},
                            [(THE_SECOND, BEFORE_THE_ONSET), (THE_NEWEST, AFTER_THE_ONSET)]),
                readings_stop_at_the_onset=True)
        ) \
        .when(lambda: propose_action(blaming_the_port, the_newest_moved_another)) \
        .then(_the_refusal_is(Refusal.DEPLOYED_AGAIN_SINCE))


@pytest.mark.unit
def test_a_corruption_a_deploy_past_the_last_reading_carried_too_is_several_s() -> None:
    # What ended the readings may have come after them, so the later one is not ruled out.
    Scenario() \
        .given(
            blaming_the_file := a_hypothesis_blaming(FailureMode.SILENT_DATA_CORRUPTION,
                                                     subject=SOME_VALUES_FILE),
            both_changed_it := replace(
                _a_round_whose_deploys_each_moved_the_port(
                    [(THE_SECOND, BEFORE_THE_ONSET), (THE_NEWEST, AFTER_THE_ONSET)]),
                readings_stop_at_the_onset=True)
        ) \
        .when(lambda: propose_action(blaming_the_file, both_changed_it)) \
        .then(_the_refusal_is(Refusal.CARRIED_BY_SEVERAL_DEPLOYS))


@pytest.mark.unit
@pytest.mark.parametrize(("subject", "from_state", "to_state", "deployed"), [
    pytest.param("cache.port", "6379", "6380", [THE_FIRST, THE_SECOND],
                 id="the newest is one of those that carried it"),
    pytest.param(THE_SECOND[:7], None, None, [THE_SECOND, f"{THE_SECOND[:7]}{THE_NEWEST[7:]}",
                                              THE_NEWEST],
                 id="a start that two share"),
    pytest.param(THE_SECOND[:6], None, None, [THE_SECOND, THE_NEWEST],
                 id="a start too short to be one"),
    pytest.param("the build that went out", THE_FIRST, f"{THE_NEWEST}, over {THE_SECOND}",
                 [THE_SECOND, THE_NEWEST], id="the newest is one of those it names"),
    pytest.param(None, None, None, [THE_SECOND, THE_NEWEST], id="nothing blamed")
])
def test_the_newest_is_rolled_back_where_nothing_says_an_older_one_is_blamed(
    subject: str | None, from_state: str | None, to_state: str | None, deployed: list[str]
) -> None:
    Scenario() \
        .given(
            a_candidate := a_hypothesis_blaming(FailureMode.BAD_DEPLOYMENT, subject=subject,
                                                from_state=from_state, to_state=to_state)
        ) \
        .when(lambda: propose_action(a_candidate, _a_round_whose_deploys_each_moved_the_port(
            [(revision, BEFORE_THE_ONSET) for revision in deployed]))) \
        .then(_it_rolls_back(SOME_SERVICE_THE_ALERT_NAMES))


@pytest.mark.unit
@pytest.mark.parametrize("mode", [FailureMode.CONFIG_INDUCED_FAILURE,
                                  FailureMode.SILENT_DATA_CORRUPTION])
@pytest.mark.parametrize(("subject", "from_state", "to_state"), [
    ("cache.port", "6379", "6380"),
    (SOME_VALUES_FILE, None, None)
], ids=["by-the-setting-it-moved", "by-the-file-it-changed"])
def test_nothing_is_rolled_back_where_only_the_blamed_revision_s_settings_would_go_back(
    subject: str, from_state: str | None, to_state: str | None, mode: FailureMode
) -> None:
    # The platform returns to the same revision under its older settings, so the settings
    # are taken away and what is blamed stays. No pair: the two would be one revision.
    Scenario() \
        .given(
            blaming_the_change := a_hypothesis_blaming(mode, subject=subject,
                                                       from_state=from_state, to_state=to_state),
            deployed_again := _a_round_whose_newest_changed_the_settings_alone()
        ) \
        .when(lambda: (propose_action(blaming_the_change, deployed_again),
                       deployed_after_the_blamed(blaming_the_change, deployed_again))) \
        .then(the_answer_was((Refusal.NEWEST_DEPLOY_NOT_BLAMED, None)))


@pytest.mark.unit
def test_a_revision_named_as_blamed_is_rolled_back_though_its_newest_changed_the_settings_alone(
) -> None:
    # Deploying it again is then as much what is blamed as deploying it was.
    Scenario() \
        .given(
            naming_the_revision := a_hypothesis_blaming(FailureMode.BAD_DEPLOYMENT,
                                                        subject=THE_SECOND),
            deployed_again := _a_round_whose_newest_changed_the_settings_alone()
        ) \
        .when(lambda: propose_action(naming_the_revision, deployed_again)) \
        .then(_it_rolls_back(SOME_SERVICE_THE_ALERT_NAMES))


def _a_round_whose_newest_changed_the_settings_alone() -> Circumstances:
    """The alerting service's round, where the second deployment moved the port and the
    newest deployed the same revision again, under other settings of the platform's."""
    return replace(
        _a_round_of({THE_SECOND: THE_PORT_MOVED},
                    [(THE_FIRST, A_DAY_BEFORE), (THE_SECOND, BEFORE_THE_ONSET),
                     (THE_SECOND, IN_THE_ONSET_S_MINUTE)]),
        deployment_changes={THE_SECOND: DeploymentChanges(
            comparison=DeploymentComparison.SAME_REVISION,
            sides=[Side(files=[FileRead(path=SOME_VALUES_FILE, status=SOME_STATUS,
                                        patch=THE_PORT_MOVED)])]
        )}
    )


def _a_round_the_second_of_four_broke() -> Circumstances:
    """The alerting service's round, where the second of four deployments moved the port
    and the two after it changed a file the candidate does not name."""
    return replace(
        _a_round_of({THE_SECOND: THE_PORT_MOVED},
                    [(revision, BEFORE_THE_ONSET)
                     for revision in (THE_FIRST, THE_SECOND, THE_THIRD, THE_NEWEST)]),
        deployment_changes={
            THE_SECOND: DeploymentChanges(sides=[Side(files=[
                FileRead(path=SOME_VALUES_FILE, status=SOME_STATUS, patch=THE_PORT_MOVED)])]),
            THE_THIRD: _a_diff_changing(SOME_FILE),
            THE_NEWEST: _a_diff_changing(SOME_FILE)
        }
    )


def _a_deploy_of(revision: str, at: str) -> ChangeEvent:
    return ChangeEvent(kind=ChangeKind.DEPLOY, occurred_at=parse_iso(at), reference=revision,
                       summary="dont-care-summary")


def _a_diff_changing(path: str) -> DeploymentChanges:
    """What a deploy changed, as the read tier reads it: its header, then the
    one file it changed, and the one setting in it that moved."""
    return DeploymentChanges(
        opening=["Deployment of revision dont-care to io-shop, compared against dont-care"],
        sides=[Side(files=[FileRead(path=path, status=SOME_STATUS,
                                    patch=["@@ -1,1 +1,1 @@",
                                           "-MONTHS_KEPT = 12", "+MONTHS_KEPT = 1"])])],
        lists_every_file=True
    )


def _circumstances_where_the_file_was_changed_by(deploys: list[tuple[str, str]],
                                                 *, recorded: bool = True) -> Circumstances:
    """The alerting service's round, where each of `deploys` - a revision, and
    when it went out - changed `SOME_FILE`, and the platform recorded every one
    of them unless `recorded` is false."""
    return Circumstances(
        service=SOME_SERVICE_THE_ALERT_NAMES,
        flag_changes=NO_FLAGS_CHANGED,
        deployments=[_a_deploy_of(revision, at) for revision, at in deploys] if recorded else [],
        deployment_changes={revision: _a_diff_changing(SOME_FILE) for revision, _ in deploys},
        onset=THE_ONSET
    )


def _a_round_whose_deploys_made(patches: list[list[str]]) -> Circumstances:
    """The alerting service's round, where a deploy made each of `patches` to the
    values file, a revision each, by the end of the onset."""
    revisions = [SOME_REVISION, ANOTHER_REVISION][:len(patches)]

    return _a_round_of({revision: patch
                        for revision, patch in zip(revisions, patches, strict=True)},
                       [(revision, IN_THE_ONSET_S_MINUTE) for revision in revisions])


def _a_round_whose_deploys_each_moved_the_port(deploys: list[tuple[str, str]]) -> Circumstances:
    """The alerting service's round, where each of `deploys` - a revision, and when it
    went out - moved the port in the values file."""
    return _a_round_of({revision: THE_PORT_MOVED for revision, _ in deploys}, deploys)


def _a_round_of(patches: dict[str, list[str]], deploys: list[tuple[str, str]]) -> Circumstances:
    return Circumstances(
        service=SOME_SERVICE_THE_ALERT_NAMES,
        flag_changes=NO_FLAGS_CHANGED,
        deployments=[_a_deploy_of(revision, at) for revision, at in deploys],
        deployment_changes={
            revision: DeploymentChanges(sides=[Side(files=[
                FileRead(path=SOME_VALUES_FILE, status=SOME_STATUS, patch=patch)])])
            for revision, patch in patches.items()
        },
        onset=THE_ONSET
    )


def _a_strategy_proposing(action: Action) -> MitigationStrategy:
    return _StandInStrategy(answering=action)


def _the_action_proposed_names(flag: str) -> Assertion[Action | Refusal]:
    def assertion(action: Action | Refusal) -> bool:
        if not isinstance(action, RevertFeatureFlag):
            raise AssertionError(
                f"Expected an action naming flag [{flag}], got [{action}]."
            )

        if action.flag != flag:
            raise AssertionError(
                f"Expected an action naming flag [{flag}], "
                f"got one naming [{action.flag}]."
            )

        return True

    return assertion


def _it_switches_off(flag: str, *, of: str) -> Assertion[Action | Refusal]:
    """`flag`, as `of`'s - in the action, which is what the gate asks
    about, and in what puts it back, which is all a put-back has."""
    expected = RevertFeatureFlag(flag=flag, service=of, enabled=False,
                                 undo_descriptor=FlagUndo(flag=flag, service=of,
                                                          was_enabled=True))

    def assertion(action: Action | Refusal) -> bool:
        if action != expected:
            raise AssertionError(f"Expected [{expected}], got [{action}].")

        return True

    return assertion


def _the_service_to_restart_is(service: str) -> Assertion[Action | Refusal]:
    def assertion(action: Action | Refusal) -> bool:
        if not isinstance(action, RestartService):
            raise AssertionError(
                f"Expected a restart of [{service}], got [{action}]."
            )

        if action.service != service:
            raise AssertionError(
                f"Expected a restart of [{service}], "
                f"got one of [{action.service}]."
            )

        return True

    return assertion


def _a_flag_put_back_since_the_onset() -> Circumstances:
    """The incident began as the flag was switched on, and somebody has switched it off
    since."""
    return Circumstances(
        service=DONT_CARE_SERVICE,
        flag_changes=[an_enabling_of(DONT_CARE_FLAG, at=IN_THE_ONSET_S_MINUTE),
                      a_disabling_of(DONT_CARE_FLAG, at=AFTER_THE_ONSET)],
        onset=THE_ONSET
    )


def _the_refusal_is_not(forbidden: Refusal) -> Assertion[Action | Refusal]:
    def assertion(refusal: Action | Refusal) -> bool:
        if refusal is forbidden:
            raise AssertionError(f"Expected any refusal but [{forbidden}], and it was that.")

        return True

    return assertion


def _the_refusal_is(expected: Refusal | None) -> Assertion[Action | Refusal | None]:
    def assertion(refusal: Action | Refusal | None) -> bool:
        if refusal is not expected:
            raise AssertionError(
                f"Expected the refusal [{expected}], got [{refusal}]."
            )

        return True

    return assertion


def _no_mode_is_in_neither_table_or_both() -> Assertion[list[FailureMode]]:
    def assertion(misplaced: list[FailureMode]) -> bool:
        if misplaced:
            raise AssertionError(
                f"Expected every failure mode to have a strategy or a reason it has "
                f"none, and never both - [{', '.join(misplaced)}] had neither or both."
            )

        return True

    return assertion


def _it_scales_out(service: str) -> Assertion[Action | Refusal]:
    def assertion(action: Action | Refusal) -> bool:
        if not isinstance(action, ScaleOut):
            raise AssertionError(f"Expected a scale-out, got [{action}].")

        if action.service != service:
            raise AssertionError(
                f"Expected [{service}] to be scaled out, and "
                f"[{action.service}] was."
            )

        return True

    return assertion


def _the_leak_restarts_and_the_saturation_scales(
    service: str
) -> Assertion[Sequence[Action | Refusal]]:
    """Both halves reported, whichever of them the registry got wrong."""
    def assertion(proposed: Sequence[Action | Refusal]) -> bool:
        for_the_leak, for_the_saturation = proposed
        wrong: list[str] = []

        if not isinstance(for_the_leak, RestartService):
            wrong.append(
                f"a leak should be answered by a restart of [{service}], and it "
                f"was answered with [{for_the_leak}]"
            )

        if not isinstance(for_the_saturation, ScaleOut):
            wrong.append(
                f"demand saturation should be answered by a scale-out of "
                f"[{service}], and it was answered with [{for_the_saturation}]"
            )

        if wrong:
            raise AssertionError(
                "Expected the two halves of resource exhaustion to reach "
                f"different mitigations: {'; '.join(wrong)}."
            )

        return True

    return assertion


def _the_scale_out_carries_nothing_but_the_service() -> Assertion[Action | Refusal]:
    def assertion(action: Action | Refusal) -> bool:
        if not isinstance(action, ScaleOut):
            raise AssertionError(f"Expected a scale-out, got [{action}].")

        carried = set(action.model_dump()) - {"action_type", "application"}

        if carried:
            raise AssertionError(
                f"Expected a scale-out naming only the service, and it also "
                f"carried {sorted(carried)}."
            )

        return True

    return assertion


def _it_is_not_a_restart_of(service: str) -> Assertion[Action | Refusal]:
    def assertion(action: Action | Refusal) -> bool:
        if isinstance(action, RestartService) and action.service == service:
            raise AssertionError(
                f"The mitigation was addressed to [{service}], which is the "
                f"service the alert named and the one this incident establishes "
                f"is healthy."
            )

        return True

    return assertion


def _it_rolls_back(service: str) -> Assertion[Action | Refusal]:
    def assertion(action: Action | Refusal) -> bool:
        if not isinstance(action, RollBackDeployment):
            raise AssertionError(f"Expected a rollback, got [{action}].")

        if action.service != service:
            raise AssertionError(
                f"Expected [{service}] to be rolled back, and "
                f"[{action.service}] was."
            )

        return True

    return assertion


def _it_carries_nothing_but_the_service() -> Assertion[Action | Refusal]:
    def assertion(action: Action | Refusal) -> bool:
        if not isinstance(action, RollBackDeployment):
            raise AssertionError(f"Expected a rollback, got [{action}].")

        carried = set(action.model_dump()) - {"action_type", "application"}

        if carried:
            raise AssertionError(
                f"Expected a rollback naming only the service, and it also "
                f"carried {sorted(carried)}."
            )

        return True

    return assertion


def _the_entries_discarded_are(expected: tuple[str, ...]) -> Assertion[Action | Refusal]:
    """Exactly the addresses the evidence named, in the order it named them.

    Order and entirety are both asserted because both can be lost silently. A
    set would discard duplicates and a sorted sequence would reorder, and either
    produces a call that removes a different collection of entries while
    reporting the same count - which is the one corruption a receipt cannot
    expose, since the count would still be right.
    """
    def assertion(action: Action | Refusal) -> bool:
        if not isinstance(action, DiscardCacheEntries):
            raise AssertionError(
                f"Expected a discard of the entries the evidence named, and the "
                f"strategy proposed {action!r}."
            )

        if action.keys != expected:
            raise AssertionError(
                f"The entries proposed for discard are not the ones the evidence "
                f"named: expected {expected}, and the action carries "
                f"{action.keys}. Argus composes no key, so anything here the "
                f"alert did not carry was invented, and anything missing was "
                f"dropped on the way."
            )

        return True

    return assertion

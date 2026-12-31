"""What is said of the Investigator's work, as its lines read.

Asked through `build_narration`: what a context answers is not yet a line. The
minute, the address, the aside and what a read rules out are laid beside it
elsewhere, and are the subjects of `test_laying_out` and `test_ruling_out`.
"""

from __future__ import annotations

from datetime import timedelta

import pytest
from anomaly import THE_JUDGED_SIGNALS
from argus_testkit import Scenario, all_of
from conversation_contract import Standing
from core import new_id, to_iso
from core.stored import NOT_RECORDED
from evidence_contract import (
    RULE_READING_FIELD,
    DatedEntry,
    DeploymentComparison,
    Ownership,
    RolloutAccount,
    RolloutProgress,
    ServiceDependency,
)
from incident_events import (
    AlarmDisproven,
    AnchoredOnTheAlarm,
    ChangesRetrieved,
    ChannelsUnread,
    DeploymentChangesRead,
    LogsRetrieved,
    MetricsRetrieved,
    OnsetDetected,
    ResultWithheld,
    RetrievalRequested,
    RetrievalUnanswered,
    RolloutRead,
    ServiceRegisterRead,
)
from investigation_contract import RetrievalChannel
from narration.narrating import build_narration

from narration_test.framework.assertions import (
    ends_with,
    the_lines_are_credited_to,
    the_only,
    the_only_line_does_not_say,
    the_only_line_marks,
    the_only_line_mentions,
    the_only_line_reads,
    the_only_line_says,
)
from narration_test.framework.builders import a_bucket, a_deploy, a_weighing
from narration_test.framework.values import (
    AN_EARLIER_MINUTE,
    AN_EARLIER_REVISION,
    ARGUS,
    BY_THE_CLOCK,
    INVESTIGATOR_AGENT,
    MINUTES_BETWEEN_THEM,
    OPENED_AT,
    SOME_DEPENDENCY,
    SOME_DEPENDENCY_OWNER,
    SOME_FIRST_MINUTE_JUDGED_AT,
    SOME_LAST_MINUTE_JUDGED_AT,
    SOME_MINUTE,
    SOME_MINUTE_A_WEEK_EARLIER_AT,
    SOME_MINUTE_AT,
    SOME_MINUTE_BY_THE_CLOCK,
    SOME_MINUTES_JUDGED,
    SOME_REVISION,
    SOME_SERVICE,
    TO_THE_SECOND,
    WITH_ITS_DAY,
)

# A text a log read may be narrowed to: only the lines containing it.
SOME_TEXT_TO_NARROW_TO = "ZeroDivisionError"
# How a request for the logs is said, up to what it was narrowed to and its
# window.
THE_LOGS_ASKED_FOR = "Asked for the service's log lines"
# How many lines a read came back with: one, said as one line, and more.
ONE_LINE = 1
SOME_LINES = 3
DONT_CARE_LOG_ENTRY = DatedEntry(at=SOME_MINUTE_AT, text="ERROR io-shop: dont care")


@pytest.mark.unit
def test_a_retrieval_line_names_the_channel_and_the_window_it_asked_about() -> None:
    # A retrieval whose window is not shown cannot be checked against what came
    # back, which is the one thing a reader wants from it.
    some_request = RetrievalRequested(
        incident_id=new_id(),
        channel=RetrievalChannel.LOGS,
        window_start=AN_EARLIER_MINUTE,
        window_end=SOME_MINUTE
    )

    Scenario() \
        .given(some_request) \
        .when(lambda: build_narration([some_request])) \
        .then(all_of(the_only_line_mentions("log"),
                     the_only_line_mentions(f"{MINUTES_BETWEEN_THEM} minute"),
                     the_only_line_mentions(SOME_MINUTE_BY_THE_CLOCK)))


@pytest.mark.unit
def test_a_retrieval_line_dates_a_window_from_another_day() -> None:
    # Asked today about a minute a week ago: said as a clock time alone, the
    # reader takes the minute for today's.
    some_request = RetrievalRequested(
        incident_id=new_id(),
        channel=RetrievalChannel.LOGS,
        window_start=AN_EARLIER_MINUTE,
        window_end=SOME_MINUTE,
        at=SOME_MINUTE_AT + timedelta(weeks=1)
    )

    Scenario() \
        .given(some_request) \
        .when(lambda: build_narration([some_request])) \
        .then(the_only_line_mentions(f"{SOME_MINUTE_AT:{WITH_ITS_DAY}}"))


@pytest.mark.unit
def test_a_change_retrieval_line_says_its_flag_changes_are_the_flag_providers_history() -> None:
    # The read takes in the flag provider's history beside deploys and
    # releases. Said as deploys and releases alone, a read that found a flag
    # change reads as one that could not have, and a write-up blames the read
    # for missing what it never claimed to look for. Said as "flag changes"
    # without where they come from, the same history reads as a second source
    # beside Argus's own read of the provider's history, and a write-up blames
    # that read's one hour for an onset the change read did cover.
    some_request = RetrievalRequested(
        incident_id=new_id(),
        channel=RetrievalChannel.CHANGES,
        window_start=AN_EARLIER_MINUTE,
        window_end=SOME_MINUTE
    )

    Scenario() \
        .given(some_request) \
        .when(lambda: build_narration([some_request])) \
        .then(the_only_line_mentions(
            "deploys and releases, and flag changes from the flag provider's history"))


@pytest.mark.unit
def test_a_log_request_narrowed_to_a_text_says_the_text_before_its_window() -> None:
    # A reader told only the window takes the lines that came back for every
    # line the service logged there.
    some_request = RetrievalRequested(
        incident_id=new_id(),
        channel=RetrievalChannel.LOGS,
        window_start=AN_EARLIER_MINUTE,
        window_end=SOME_MINUTE,
        containing=SOME_TEXT_TO_NARROW_TO
    )

    Scenario() \
        .given(some_request) \
        .when(lambda: build_narration([some_request])) \
        .then(all_of(
            the_only_line_mentions(
                f"{THE_LOGS_ASKED_FOR} containing \"{SOME_TEXT_TO_NARROW_TO}\", "),
            the_only_line_mentions(SOME_MINUTE_BY_THE_CLOCK)
        ))


@pytest.mark.unit
def test_a_log_request_for_every_line_names_no_text() -> None:
    some_request = RetrievalRequested(
        incident_id=new_id(),
        channel=RetrievalChannel.LOGS,
        window_start=AN_EARLIER_MINUTE,
        window_end=SOME_MINUTE
    )

    Scenario() \
        .given(some_request) \
        .when(lambda: build_narration([some_request])) \
        .then(the_only_line_mentions(f"{THE_LOGS_ASKED_FOR}, "))


@pytest.mark.unit
@pytest.mark.parametrize(("read", "said_as"), [(ONE_LINE, "line"), (SOME_LINES, "lines")],
                         ids=["one-line", "several-lines"])
def test_a_narrowed_log_read_says_how_many_lines_contained_the_text(read: int,
                                                                    said_as: str) -> None:
    # A count alone reads as every line the window held.
    some_read = LogsRetrieved(
        incident_id=new_id(),
        window_start=AN_EARLIER_MINUTE,
        window_end=SOME_MINUTE,
        entries=[DONT_CARE_LOG_ENTRY] * read,
        containing=SOME_TEXT_TO_NARROW_TO
    )

    Scenario() \
        .given(some_read) \
        .when(lambda: build_narration([some_read])) \
        .then(the_only_line_reads(
            f"Read back {read} log {said_as} containing \"{SOME_TEXT_TO_NARROW_TO}\""))


@pytest.mark.unit
def test_a_log_read_of_every_line_says_how_many_came_back_and_no_text() -> None:
    some_read = LogsRetrieved(
        incident_id=new_id(),
        window_start=AN_EARLIER_MINUTE,
        window_end=SOME_MINUTE,
        entries=[DONT_CARE_LOG_ENTRY] * SOME_LINES
    )

    Scenario() \
        .given(some_read) \
        .when(lambda: build_narration([some_read])) \
        .then(the_only_line_reads(f"Read back {SOME_LINES} log lines"))


@pytest.mark.unit
def test_a_log_read_counts_every_line_of_an_entry_that_runs_over_several() -> None:
    # An error with its traceback comes back as one entry, and "1 log line" of
    # it would be a wrong count.
    some_lines_of_a_traceback = ["Traceback (most recent call last):",
                                 "ZeroDivisionError: division by zero"]
    some_entry = DatedEntry(at=SOME_MINUTE_AT,
                            text="\n".join(["ERROR io-shop: checkout failed",
                                            *some_lines_of_a_traceback]))
    the_lines_it_runs_over = 1 + len(some_lines_of_a_traceback)
    some_read = LogsRetrieved(
        incident_id=new_id(),
        window_start=AN_EARLIER_MINUTE,
        window_end=SOME_MINUTE,
        entries=[some_entry, DONT_CARE_LOG_ENTRY]
    )

    Scenario() \
        .given(some_read) \
        .when(lambda: build_narration([some_read])) \
        .then(the_only_line_reads(f"Read back {the_lines_it_runs_over + ONE_LINE} log lines"))


@pytest.mark.unit
def test_a_metrics_read_whose_rows_stop_is_said_as_an_absence() -> None:
    # The count is true and it is a count of the wrong thing. Six minutes were
    # read back, and all six are from before the incident: what the story has to
    # say is that the rows stop and that nothing covers the minutes since, which
    # is the incident rather than a detail of it.
    #
    # One line, and it reaches the dashboard, Slack and the postmortem together -
    # so a count here is a short window reported in three places.
    some_read = MetricsRetrieved(
        incident_id=new_id(),
        window_start=AN_EARLIER_MINUTE,
        window_end=SOME_MINUTE,
        buckets=[a_bucket(AN_EARLIER_MINUTE), a_bucket(SOME_MINUTE)],
        stopped_before_the_alert=True
    )

    Scenario() \
        .given(some_read) \
        .when(lambda: build_narration([some_read])) \
        .then(all_of(the_only_line_mentions("stop"),
                     the_only_line_mentions(SOME_MINUTE_BY_THE_CLOCK)))


@pytest.mark.unit
def test_a_metrics_read_whose_rows_stop_names_the_last_minute_they_cover_by_the_clock() -> None:
    # The window's end is the start of the last minute read, so "they stop at
    # 00:08" reads as nothing from 00:08 on, when 00:08 was read - and a
    # postmortem retelling it said the metrics stopped at 00:08 in one place
    # and 00:09 in another. Said by the clock, like every other line: the wire
    # format is what the tools speak to each other.
    some_read = MetricsRetrieved(
        incident_id=new_id(),
        window_start=AN_EARLIER_MINUTE,
        window_end=SOME_MINUTE,
        buckets=[a_bucket(AN_EARLIER_MINUTE), a_bucket(SOME_MINUTE)],
        stopped_before_the_alert=True
    )

    Scenario() \
        .given(some_read) \
        .when(lambda: build_narration([some_read])) \
        .then(all_of(the_only_line_mentions("stop after the minute at"),
                     the_only_line_mentions(SOME_MINUTE_BY_THE_CLOCK),
                     the_only_line_does_not_say(SOME_MINUTE)))


@pytest.mark.unit
def test_a_metrics_read_that_ran_to_the_alert_is_said_as_a_count() -> None:
    # The guard on the case above. Every incident before a window could stop is
    # this one, and what its line says has not changed.
    some_read = MetricsRetrieved(
        incident_id=new_id(),
        window_start=AN_EARLIER_MINUTE,
        window_end=SOME_MINUTE,
        buckets=[a_bucket(AN_EARLIER_MINUTE), a_bucket(SOME_MINUTE)]
    )

    Scenario() \
        .given(some_read) \
        .when(lambda: build_narration([some_read])) \
        .then(the_only_line_mentions(f"{len(some_read.buckets)} minutes"))


@pytest.mark.unit
def test_a_read_of_what_a_deployment_changed_names_the_deployment() -> None:
    # The read that tells a configuration change from a code change, and what a
    # reader of the page is given of it is which deployment was looked into.
    dont_care_what_the_diff_said = ["some line of the diff"]
    some_read = DeploymentChangesRead(incident_id=new_id(), revision=SOME_REVISION,
                                      said=dont_care_what_the_diff_said,
                                      lists_every_file=False,
                                      comparison=DeploymentComparison.COMPARED,
                                      service=NOT_RECORDED,
                                      sides=NOT_RECORDED,
                                      deployed_at=None)

    Scenario() \
        .given(some_read) \
        .when(lambda: build_narration([some_read])) \
        .then(the_only_line_says(f"what the deployment of {SOME_REVISION} changed"))


@pytest.mark.unit
@pytest.mark.parametrize(("comparison", "said"), [
    (DeploymentComparison.NOTHING_BEFORE_IT,
     f"it is the earliest deployment of {SOME_SERVICE} the history holds, so there was "
     "nothing before it to compare it against"),
    (DeploymentComparison.NOT_DEPLOYED, f"no deployment of {SOME_SERVICE} has that revision"),
    (DeploymentComparison.NO_REPOSITORY,
     f"Argus was given no repository for {SOME_SERVICE}, so there was nothing to compare"),
    (DeploymentComparison.NO_COMMIT,
     "it and the revision deployed before it are not known as two commits of one repository "
     "Argus can read, so nothing was compared"),
    (DeploymentComparison.SAME_REVISION,
     f"it replaced a deployment of the same revision, so what it changed is {SOME_SERVICE}'s "
     "own settings on the deployment platform")
], ids=["nothing-before-it", "not-deployed", "no-repository", "no-commit", "same-revision"])
def test_a_read_that_is_no_diff_of_that_deployment_says_why_and_claims_no_diff_read(
        comparison: DeploymentComparison, said: str) -> None:
    # What came back is no diff of that deployment, so "read what it changed" would be
    # false: it is a fact about the history, and the line says which.
    dont_care_what_the_diff_said = ["dont care"]
    some_read = DeploymentChangesRead(incident_id=new_id(), revision=SOME_REVISION,
                                      said=dont_care_what_the_diff_said, comparison=comparison,
                                      service=SOME_SERVICE,
                                      lists_every_file=False,
                                      sides=NOT_RECORDED,
                                      deployed_at=None)

    Scenario() \
        .given(some_read) \
        .when(lambda: build_narration([some_read])) \
        .then(all_of(
            the_only_line_says(f"Asked what the deployment of {SOME_REVISION} changed", said),
            the_only_line_does_not_say("Read what the deployment")))


@pytest.mark.unit
def test_a_converged_rollout_names_the_revision_every_replica_runs_and_when_it_landed() -> None:
    # The ordinary answer, and a finding: it rules out two revisions serving at
    # once. Said from the read tier's value - by the clock, like every other
    # line - rather than in the sentences the model was shown. To the second,
    # since the line reaches a model, and what a model is given is exact.
    some_fleet_size = 6
    some_instant_at = SOME_MINUTE_AT + timedelta(seconds=37)
    some_instant = to_iso(some_instant_at)
    some_deploy = a_deploy(SOME_REVISION, some_instant)
    some_read = RolloutRead(incident_id=new_id(), account=RolloutAccount(
        progress=RolloutProgress(replicas_wanted=some_fleet_size,
                                 replicas_serving=some_fleet_size,
                                 replicas_updated=some_fleet_size),
        going_out=some_deploy, before_it=None))

    Scenario() \
        .given(some_read) \
        .when(lambda: build_narration([some_read])) \
        .then(all_of(
            the_only_line_mentions(f"all {some_fleet_size} replicas run revision {SOME_REVISION}"),
            the_only_line_mentions(f"{some_instant_at:{TO_THE_SECOND}}"),
            the_only_line_does_not_say(some_instant),
            the_lines_are_credited_to([INVESTIGATOR_AGENT])))


@pytest.mark.unit
def test_a_converged_rollout_the_history_does_not_name_says_so() -> None:
    some_fleet_size = 6
    some_read = RolloutRead(incident_id=new_id(), account=RolloutAccount(
        progress=RolloutProgress(replicas_wanted=some_fleet_size,
                                 replicas_serving=some_fleet_size,
                                 replicas_updated=some_fleet_size),
        going_out=None, before_it=None))

    Scenario() \
        .given(some_read) \
        .when(lambda: build_narration([some_read])) \
        .then(the_only_line_mentions(f"all {some_fleet_size} replicas run one revision, which "
                                     "the history does not name"))


@pytest.mark.unit
def test_a_split_rollout_names_both_revisions_how_many_run_each_and_a_pause() -> None:
    # The answer the mode turns on: neither revision is the subject while both
    # are serving. The pause is a different fact from the split - a person
    # stopped it, rather than the platform being slow.
    some_fleet_size = 6
    some_updated = 2
    some_instant_at = SOME_MINUTE_AT + timedelta(seconds=37)
    some_read = RolloutRead(incident_id=new_id(), account=RolloutAccount(
        progress=RolloutProgress(replicas_wanted=some_fleet_size,
                                 replicas_serving=some_fleet_size,
                                 replicas_updated=some_updated, is_paused=True),
        going_out=a_deploy(SOME_REVISION, to_iso(some_instant_at)),
        before_it=a_deploy(AN_EARLIER_REVISION, AN_EARLIER_MINUTE)))

    Scenario() \
        .given(some_read) \
        .when(lambda: build_narration([some_read])) \
        .then(all_of(the_only_line_mentions(f"{some_updated} of {some_fleet_size} replicas run "
                                             f"revision {SOME_REVISION}"),
                     the_only_line_mentions(f"{some_instant_at:{TO_THE_SECOND}}"),
                     the_only_line_mentions(f"{some_fleet_size - some_updated} still run "
                                             f"revision {AN_EARLIER_REVISION}"),
                     the_only_line_mentions("paused")))


@pytest.mark.unit
@pytest.mark.parametrize("paused", [True, False], ids=["paused", "not-paused"])
def test_a_change_the_platform_has_not_looked_at_is_said_to_be_not_known_yet(
        *, paused: bool) -> None:
    # Its counts are of before the change, so none is said of it: "all 6 replicas
    # run" the new revision would be a finding nobody made.
    some_fleet_size = 6
    some_read = RolloutRead(incident_id=new_id(), account=RolloutAccount(
        progress=RolloutProgress(replicas_wanted=some_fleet_size,
                                 replicas_serving=some_fleet_size,
                                 replicas_updated=some_fleet_size, is_paused=paused,
                                 is_awaiting_the_platform=True),
        going_out=a_deploy(SOME_REVISION, SOME_MINUTE),
        before_it=a_deploy(AN_EARLIER_REVISION, AN_EARLIER_MINUTE)))
    said_of_a_pause = "its rolling update is paused"

    Scenario() \
        .given(some_read) \
        .when(lambda: build_narration([some_read])) \
        .then(all_of(
            the_only_line_mentions("how far that change has got is not known yet"),
            (the_only_line_mentions(said_of_a_pause) if paused
             else the_only_line_does_not_say(said_of_a_pause)),
            the_only_line_does_not_say(f"{some_fleet_size} replicas"),
            the_only_line_does_not_say(SOME_REVISION)))


@pytest.mark.unit
@pytest.mark.parametrize(("unavailable", "said_as"), [
    (1, "1 replica is not available"),
    (2, "2 replicas are not available")
], ids=["one", "more"])
@pytest.mark.parametrize("on_record", [True, False], ids=["named", "not-on-record"])
def test_a_rollout_on_one_revision_with_replicas_not_available_says_how_many(
        unavailable: int, said_as: str, *, on_record: bool) -> None:
    # "all 6 replicas run" the new revision, of a fleet still starting, says it
    # serves where it does not yet.
    some_fleet_size = 6
    some_read = RolloutRead(incident_id=new_id(), account=RolloutAccount(
        progress=RolloutProgress(replicas_wanted=some_fleet_size,
                                 replicas_serving=some_fleet_size,
                                 replicas_updated=some_fleet_size,
                                 replicas_unavailable=unavailable),
        going_out=a_deploy(SOME_REVISION, SOME_MINUTE) if on_record else None,
        before_it=None))

    Scenario() \
        .given(some_read) \
        .when(lambda: build_narration([some_read])) \
        .then(all_of(
            the_only_line_mentions(f"no replica runs a revision before {SOME_REVISION}"
                                   if on_record else "the history does not name the one they run"),
            the_only_line_mentions(said_as),
            the_only_line_does_not_say(f"all {some_fleet_size}")))


@pytest.mark.unit
@pytest.mark.parametrize(("size", "unavailable", "paused", "said_as"), [
    (3, 3, False, "no replica is running, of a deployment sized for 3; 3 replicas are not "
                  "available"),
    (3, 3, True, "no replica is running, of a deployment sized for 3; 3 replicas are not "
                 "available; its rolling update is paused"),
    (0, 0, False, "no replica is running, of a deployment sized for 0")
], ids=["not-started", "paused", "sized-for-none"])
def test_a_rollout_with_nothing_running_is_said_as_that(
        size: int, unavailable: int, said_as: str, *, paused: bool) -> None:
    # Not as "0 of 0 replicas", nor as "all 0": no revision is running at all.
    some_read = RolloutRead(incident_id=new_id(), account=RolloutAccount(
        progress=RolloutProgress(replicas_wanted=size, replicas_serving=0, replicas_updated=0,
                                 replicas_unavailable=unavailable, is_paused=paused),
        going_out=a_deploy(SOME_REVISION, SOME_MINUTE),
        before_it=a_deploy(AN_EARLIER_REVISION, AN_EARLIER_MINUTE)))

    Scenario() \
        .given(some_read) \
        .when(lambda: build_narration([some_read])) \
        .then(all_of(
            the_only_line_mentions(said_as),
            the_only_line_does_not_say("0 of 0"),
            the_only_line_does_not_say("all 0")))


@pytest.mark.unit
@pytest.mark.parametrize("unavailable", [0, 2], ids=["all-available", "some-unavailable"])
def test_a_split_rollout_says_how_many_replicas_are_not_available_where_any_are(
        unavailable: int) -> None:
    some_fleet_size = 6
    some_updated = 2
    some_read = RolloutRead(incident_id=new_id(), account=RolloutAccount(
        progress=RolloutProgress(replicas_wanted=some_fleet_size,
                                 replicas_serving=some_fleet_size,
                                 replicas_updated=some_updated,
                                 replicas_unavailable=unavailable),
        going_out=a_deploy(SOME_REVISION, SOME_MINUTE),
        before_it=a_deploy(AN_EARLIER_REVISION, AN_EARLIER_MINUTE)))

    Scenario() \
        .given(some_read) \
        .when(lambda: build_narration([some_read])) \
        .then(all_of(
            the_only_line_mentions(f"{some_updated} of {some_fleet_size} replicas run"),
            (the_only_line_mentions(f"{unavailable} replicas are not available") if unavailable
             else the_only_line_does_not_say("available"))))


@pytest.mark.unit
def test_a_split_between_two_deployments_of_one_revision_says_what_changed_between_them() -> None:
    # An image edited on the platform and not in the repository. "3 run X and 3
    # still run X" is true and reads as no split at all.
    some_fleet_size = 6
    some_updated = 2
    some_read = RolloutRead(incident_id=new_id(), account=RolloutAccount(
        progress=RolloutProgress(replicas_wanted=some_fleet_size,
                                 replicas_serving=some_fleet_size,
                                 replicas_updated=some_updated),
        going_out=a_deploy(SOME_REVISION, SOME_MINUTE),
        before_it=a_deploy(SOME_REVISION, AN_EARLIER_MINUTE)))

    Scenario() \
        .given(some_read) \
        .when(lambda: build_narration([some_read])) \
        .then(the_only_line_mentions(
            "; both deployments are of the same revision, and what changed between them is the "
            "application's own settings on the deployment platform, which no comparison of "
            "revisions can show"
        ))


@pytest.mark.unit
def test_a_split_between_two_revisions_says_nothing_of_the_application_s_settings() -> None:
    # The two revisions are what differs, and a comparison of them shows it.
    some_fleet_size = 6
    some_updated = 2
    some_read = RolloutRead(incident_id=new_id(), account=RolloutAccount(
        progress=RolloutProgress(replicas_wanted=some_fleet_size,
                                 replicas_serving=some_fleet_size,
                                 replicas_updated=some_updated),
        going_out=a_deploy(SOME_REVISION, SOME_MINUTE),
        before_it=a_deploy(AN_EARLIER_REVISION, AN_EARLIER_MINUTE)))

    Scenario() \
        .given(some_read) \
        .when(lambda: build_narration([some_read])) \
        .then(the_only_line_does_not_say("same revision", "settings"))


@pytest.mark.unit
def test_a_split_rollout_running_more_replicas_than_its_size_says_the_size() -> None:
    # A rolling update surging past its size: "3 of 6" alone reads as a fleet
    # of six the rollout finishes with, where it finishes with three.
    some_size = 3
    some_serving_past_it = 2 * some_size
    some_updated = some_size
    some_read = RolloutRead(incident_id=new_id(), account=RolloutAccount(
        progress=RolloutProgress(replicas_wanted=some_size,
                                 replicas_serving=some_serving_past_it,
                                 replicas_updated=some_updated),
        going_out=a_deploy(SOME_REVISION, SOME_MINUTE),
        before_it=a_deploy(AN_EARLIER_REVISION, AN_EARLIER_MINUTE)))

    Scenario() \
        .given(some_read) \
        .when(lambda: build_narration([some_read])) \
        .then(all_of(the_only_line_mentions(f"{some_updated} of {some_serving_past_it} replicas "
                                             f"run revision {SOME_REVISION}"),
                     the_only_line_mentions(f"of a deployment sized for {some_size}")))


@pytest.mark.unit
def test_a_split_rollout_running_its_size_says_no_size_beside_it() -> None:
    # Where the counts agree, the size is the count already said.
    the_size = 6
    some_updated = 2
    some_read = RolloutRead(incident_id=new_id(), account=RolloutAccount(
        progress=RolloutProgress(replicas_wanted=the_size, replicas_serving=the_size,
                                 replicas_updated=some_updated),
        going_out=a_deploy(SOME_REVISION, SOME_MINUTE),
        before_it=a_deploy(AN_EARLIER_REVISION, AN_EARLIER_MINUTE)))

    Scenario() \
        .given(some_read) \
        .when(lambda: build_narration([some_read])) \
        .then(the_only_line_does_not_say("sized for"))


@pytest.mark.unit
def test_a_converged_rollout_of_one_replica_is_said_in_the_singular() -> None:
    # "all 1 replicas run" is the line a reader stops at.
    one_replica = 1
    some_read = RolloutRead(incident_id=new_id(), account=RolloutAccount(
        progress=RolloutProgress(replicas_wanted=one_replica, replicas_serving=one_replica,
                                 replicas_updated=one_replica),
        going_out=a_deploy(SOME_REVISION, SOME_MINUTE),
        before_it=None))

    Scenario() \
        .given(some_read) \
        .when(lambda: build_narration([some_read])) \
        .then(the_only_line_mentions(f"its {one_replica} replica runs revision {SOME_REVISION}"))


@pytest.mark.unit
@pytest.mark.parametrize(("serving", "updated", "said_of_the_new", "said_of_the_old"), [
    (2, 1, "{updated} of {serving} replicas runs revision {new}",
     "{not_updated} still runs revision {old}"),
    (1, 0, "{updated} of {serving} replica run revision {new}",
     "{not_updated} still runs revision {old}")
], ids=["one-on-each-side", "one-serving"])
def test_a_split_rollout_with_one_replica_on_a_side_says_that_side_in_the_singular(
        serving: int, updated: int, said_of_the_new: str, said_of_the_old: str) -> None:
    # Each count agrees with what it counts: "1 still run" is the line a
    # reader stops at.
    dont_care_size = 1
    some_read = RolloutRead(incident_id=new_id(), account=RolloutAccount(
        progress=RolloutProgress(replicas_wanted=dont_care_size, replicas_serving=serving,
                                 replicas_updated=updated),
        going_out=a_deploy(SOME_REVISION, SOME_MINUTE),
        before_it=a_deploy(AN_EARLIER_REVISION, AN_EARLIER_MINUTE)))
    the_counts_and_revisions = {"updated": updated, "serving": serving,
                                "not_updated": serving - updated,
                                "new": SOME_REVISION, "old": AN_EARLIER_REVISION}

    Scenario() \
        .given(some_read) \
        .when(lambda: build_narration([some_read])) \
        .then(all_of(
            the_only_line_mentions(said_of_the_new.format(**the_counts_and_revisions)),
            the_only_line_mentions(said_of_the_old.format(**the_counts_and_revisions))))


@pytest.mark.unit
def test_a_split_rollout_with_nothing_before_it_says_the_older_revision_is_not_named() -> None:
    # The replicas not yet updated run *something*, and the history cannot say
    # what - said, rather than left out, or the split reads as one revision.
    some_fleet_size = 6
    some_updated = 2
    some_read = RolloutRead(incident_id=new_id(), account=RolloutAccount(
        progress=RolloutProgress(replicas_wanted=some_fleet_size,
                                 replicas_serving=some_fleet_size,
                                 replicas_updated=some_updated),
        going_out=a_deploy(SOME_REVISION, SOME_MINUTE),
        before_it=None))

    Scenario() \
        .given(some_read) \
        .when(lambda: build_narration([some_read])) \
        .then(the_only_line_mentions(f"{some_fleet_size - some_updated} still run an earlier "
                                      f"revision the history does not name"))


@pytest.mark.unit
@pytest.mark.parametrize("on_record", [True, False], ids=["on-record", "no-deploy-on-record"])
def test_replicas_only_being_restarted_are_said_as_that_and_not_as_a_split(
        *, on_record: bool) -> None:
    # A restart adds nothing to the history, so its last two revisions are not what
    # the replicas are between - and a page saying they were would say Argus's own
    # restart had split the fleet.
    some_size = 3
    some_surge = 1
    some_updated = 2
    some_serving = some_size + some_surge
    some_read = RolloutRead(incident_id=new_id(), account=RolloutAccount(
        progress=RolloutProgress(replicas_wanted=some_size, replicas_serving=some_serving,
                                 replicas_updated=some_updated, replicas_unavailable=1,
                                 is_paused=True),
        going_out=a_deploy(SOME_REVISION, SOME_MINUTE) if on_record else None,
        before_it=a_deploy(AN_EARLIER_REVISION, AN_EARLIER_MINUTE) if on_record else None,
        replicas_replaced_alike=some_serving - some_updated))
    said_of_the_latest = f"the latest deployment is of revision {SOME_REVISION}, deployed at"

    Scenario() \
        .given(some_read) \
        .when(lambda: build_narration([some_read])) \
        .then(all_of(
            the_only_line_mentions(f"{some_updated} of {some_serving} replicas have been replaced "
                                    f"so far, of a deployment sized for {some_size}, by ones "
                                    f"declared with the same images and settings"),
            the_only_line_mentions("1 replica is not available"),
            the_only_line_mentions("paused"),
            (the_only_line_mentions(said_of_the_latest) if on_record
             else the_only_line_does_not_say("latest deployment")),
            the_only_line_does_not_say("still run"),
            the_only_line_does_not_say(AN_EARLIER_REVISION)))


@pytest.mark.unit
def test_a_split_rollout_restarted_half_way_counts_each_replica_on_the_revision_it_runs() -> None:
    # Not one is on the newest template after the restart, and half of them run the
    # revision going out all the same.
    some_fleet_size = 6
    some_replaced_alike = 3
    some_read = RolloutRead(incident_id=new_id(), account=RolloutAccount(
        progress=RolloutProgress(replicas_wanted=some_fleet_size,
                                 replicas_serving=some_fleet_size, replicas_updated=0),
        going_out=a_deploy(SOME_REVISION, SOME_MINUTE),
        before_it=a_deploy(AN_EARLIER_REVISION, AN_EARLIER_MINUTE),
        replicas_replaced_alike=some_replaced_alike))

    Scenario() \
        .given(some_read) \
        .when(lambda: build_narration([some_read])) \
        .then(all_of(
            the_only_line_mentions(f"{some_replaced_alike} of {some_fleet_size} replicas run "
                                    f"revision {SOME_REVISION}"),
            the_only_line_mentions(f"{some_fleet_size - some_replaced_alike} still run revision "
                                    f"{AN_EARLIER_REVISION}"),
            the_only_line_mentions(f"{some_replaced_alike} of those on the later deployment are "
                                    f"still to be replaced, by ones declared with the same images "
                                    f"and settings")))


@pytest.mark.unit
@pytest.mark.parametrize(("serving", "updated", "said"), [
    (2, 1, "1 of 2 replicas has been replaced so far"),
    (3, 0, "1 of those on the later deployment is still to be replaced")
], ids=["replaced", "to-be-replaced"])
def test_one_replica_replaced_or_to_be_replaced_is_said_in_the_singular(
        serving: int, updated: int, said: str) -> None:
    some_read = RolloutRead(incident_id=new_id(), account=RolloutAccount(
        progress=RolloutProgress(replicas_wanted=serving, replicas_serving=serving,
                                 replicas_updated=updated),
        going_out=a_deploy(SOME_REVISION, SOME_MINUTE),
        before_it=a_deploy(AN_EARLIER_REVISION, AN_EARLIER_MINUTE),
        replicas_replaced_alike=1))

    Scenario() \
        .given(some_read) \
        .when(lambda: build_narration([some_read])) \
        .then(the_only_line_mentions(said))


@pytest.mark.unit
def test_a_register_read_names_each_dependency_and_whose_it_is() -> None:
    # A cause resting on a dependency rests on this read: whose it is decided
    # whether anything could be done, and the account is owed the fact under
    # the conclusion.
    dont_care_purpose = "dont care"
    dont_care_host = "dont care"
    some_read = ServiceRegisterRead(incident_id=new_id(), dependencies=[
        ServiceDependency(name=SOME_DEPENDENCY, purpose=dont_care_purpose, host=dont_care_host,
                          owner=SOME_DEPENDENCY_OWNER, ownership=Ownership.INTERNAL)])

    Scenario() \
        .given(some_read) \
        .when(lambda: build_narration([some_read])) \
        .then(all_of(the_only_line_mentions(f"{SOME_DEPENDENCY} (internal, "
                                             f"owned by {SOME_DEPENDENCY_OWNER})"),
                     the_lines_are_credited_to([INVESTIGATOR_AGENT])))


@pytest.mark.unit
def test_an_empty_register_read_says_the_service_calls_nothing_it_knows_of() -> None:
    # Read and empty is a finding, and a line saying nothing of it would read
    # as a register nobody asked.
    some_read = ServiceRegisterRead(incident_id=new_id(), dependencies=[])

    Scenario() \
        .given(some_read) \
        .when(lambda: build_narration([some_read])) \
        .then(the_only_line_mentions("records nothing the service calls"))


@pytest.mark.unit
@pytest.mark.parametrize(("never_asked", "said"), [
    pytest.param([RetrievalChannel.LOGS, RetrievalChannel.CHANGES],
                 "Did not read logs, changes", id="two-never-asked"),
    pytest.param([], "Read every channel available", id="every-one-asked")
])
def test_the_channels_an_investigation_never_asked_about_are_named(
    never_asked: list[RetrievalChannel], said: str
) -> None:
    # A channel nobody asked for leaves the same gap on the page as one read and
    # found empty.
    some_account = ChannelsUnread(incident_id=new_id(), channels=never_asked)

    Scenario() \
        .given(some_account) \
        .when(lambda: build_narration([some_account])) \
        .then(the_only_line_says(said))


@pytest.mark.unit
def test_an_onset_on_another_day_is_placed_with_its_date() -> None:
    # A fault found a week after it began - a total that drifted all week - and
    # its onset as a clock time alone reads as this morning.
    some_onset = OnsetDetected(incident_id=new_id(),
                               onset=to_iso(SOME_MINUTE_A_WEEK_EARLIER_AT),
                               at=OPENED_AT)

    Scenario() \
        .given(some_onset) \
        .when(lambda: build_narration([some_onset])) \
        .then(the_only_line_mentions(f"at {SOME_MINUTE_A_WEEK_EARLIER_AT:{WITH_ITS_DAY}}"))


@pytest.mark.unit
def test_the_alarms_minute_is_said_as_where_the_investigation_looked_from_not_as_a_start(
) -> None:
    # Nothing dated the incident, and the minute is only where every window was
    # anchored. Said as a start, the page and the postmortem dated the incident
    # from the moment the alarm went off.
    some_anchor = AnchoredOnTheAlarm(incident_id=new_id(), minute=SOME_MINUTE)

    Scenario() \
        .given(some_anchor) \
        .when(lambda: build_narration([some_anchor])) \
        .then(all_of(
            the_only_line_says("the minute the alarm fired in"),
            the_only_line_says("nothing dates when the incident began"),
            the_only_line_does_not_say("start")
        ))


@pytest.mark.unit
def test_one_production_change_is_one_change() -> None:
    some_deploy = a_deploy(SOME_REVISION, SOME_MINUTE)
    some_read = ChangesRetrieved(
        incident_id=new_id(),
        window_start=AN_EARLIER_MINUTE,
        window_end=SOME_MINUTE,
        changes=[some_deploy]
    )

    Scenario() \
        .given(
            some_read
        ) \
        .when(
            lambda: the_only(build_narration([some_read])).text
        ) \
        .then(
            ends_with(f"Read back {len(some_read.changes)} production change")
        )


@pytest.mark.unit
def test_a_disproven_alarm_says_what_was_ruled_out_and_over_what() -> None:
    # The only line on any timeline that reports the absence of an incident.
    # Everything else says what Argus found or did about something that was
    # happening, so a reader scanning for this one needs it to say plainly that
    # the rule fired and the service did not fail.
    #
    # The condition is marked rather than the service or the status, because the
    # condition is the thing found not to be there - and which series the rule
    # was about decides what a reader does next.
    #
    # The span and the count are both in the line for the reason they are both
    # on the event: nothing later checks a disproof, so whoever reads the
    # timeline is the last check there is. A window holding fewer minutes than
    # its ends suggest is exactly the one to doubt a disproof over, and that is
    # invisible unless both figures are said.
    #
    # Its ends as every other row says a minute, and its signals as the
    # metrics table beside it heads them: `p95_ms` above a column headed `p95`
    # is one signal said two ways.
    some_condition = "error rate above 5% for 5m"
    some_signals_judged = ("error_rate", "p95_ms")
    some_disproof = AlarmDisproven(
        incident_id=new_id(),
        condition=some_condition,
        signals_judged=some_signals_judged,
        earliest_minute=to_iso(SOME_FIRST_MINUTE_JUDGED_AT),
        latest_minute=to_iso(SOME_LAST_MINUTE_JUDGED_AT),
        minutes_judged=SOME_MINUTES_JUDGED
    )

    Scenario() \
        .given(some_disproof) \
        .when(lambda: build_narration([some_disproof])) \
        .then(all_of(
            the_only_line_marks(some_condition),
            the_only_line_says("in errors or p95,", str(SOME_MINUTES_JUDGED),
                                f"between {SOME_FIRST_MINUTE_JUDGED_AT:{BY_THE_CLOCK}} and "
                                f"{SOME_LAST_MINUTE_JUDGED_AT:{BY_THE_CLOCK}}"),
            the_only_line_does_not_say(*some_signals_judged,
                                        SOME_FIRST_MINUTE_JUDGED_AT.date().isoformat()),
            the_lines_are_credited_to([ARGUS])))


@pytest.mark.unit
def test_every_signal_a_window_is_judged_on_is_said_as_the_metrics_table_heads_it() -> None:
    # Read off `anomaly` rather than listed here: a signal added to the
    # judgement and not to the headings would be said by its field name, beside
    # a table that calls it something else.
    dont_care_condition = "dont care"
    some_disproof = AlarmDisproven(
        incident_id=new_id(),
        condition=dont_care_condition,
        signals_judged=(*THE_JUDGED_SIGNALS, RULE_READING_FIELD),
        earliest_minute=to_iso(SOME_FIRST_MINUTE_JUDGED_AT),
        latest_minute=to_iso(SOME_LAST_MINUTE_JUDGED_AT),
        minutes_judged=SOME_MINUTES_JUDGED
    )

    Scenario() \
        .given(some_disproof) \
        .when(lambda: build_narration([some_disproof])) \
        .then(
            the_only_line_says("in errors, p50, p95, p99, memory or the alert rule's series,")
        )


@pytest.mark.unit
def test_a_disproof_that_does_not_speak_for_the_memory_says_so() -> None:
    # A list one signal shorter is nothing a reader would miss it from.
    some_disproof = AlarmDisproven(
        incident_id=new_id(),
        condition="dont care",
        signals_judged=tuple(name for name in THE_JUDGED_SIGNALS if name != "memory_used_bytes"),
        earliest_minute=to_iso(SOME_FIRST_MINUTE_JUDGED_AT),
        latest_minute=to_iso(SOME_LAST_MINUTE_JUDGED_AT),
        minutes_judged=SOME_MINUTES_JUDGED
    )

    Scenario() \
        .given(some_disproof) \
        .when(lambda: build_narration([some_disproof])) \
        .then(the_only_line_says(
            "The rule fired rather than the service failing. The memory in use was not reported "
            "in every minute, so nothing here says that it did not move"
        ))


@pytest.mark.unit
def test_a_read_that_went_unanswered_names_what_was_asked_and_the_minute() -> None:
    # The stretch of an incident with the least to show for itself is the wait
    # after an action, and a pass that could not read the service leaves no
    # trace in it at all: the looks that succeeded are published, and the one
    # that failed used to be the reason the incident stopped. A reader then sees
    # a confirmation that took longer than the window it was measured over and
    # nothing saying why.
    #
    # The minute is the half that makes it about the verdict rather than about
    # plumbing. "A read failed" is a fact about Argus; "the shop could not be
    # read for the minute this action is being judged on" is a fact about the
    # judgement, and only the second is worth a line on the page.
    some_question = "the service's metrics"
    some_reason = "timed out"
    some_unanswered_read = RetrievalUnanswered(
        incident_id=new_id(),
        what_was_asked=some_question,
        because=some_reason,
        minute=SOME_MINUTE
    )

    Scenario() \
        .given(some_unanswered_read) \
        .when(lambda: build_narration([some_unanswered_read])) \
        .then(all_of(
            the_only_line_says(some_question, SOME_MINUTE_BY_THE_CLOCK, some_reason),
            # Argus's own voice, not Mitigation's, though this one is published
            # from inside a mitigation. `PlatformUnavailable` is credited the
            # same way and for the same reason: the tier reported a call that
            # failed, and what is being said here is the walk's conclusion about
            # what it therefore does not know.
            the_lines_are_credited_to([ARGUS])))


@pytest.mark.unit
def test_an_answer_withheld_from_the_agent_names_the_tool_and_says_why() -> None:
    # In place of the lines the read would have left, which every reader takes
    # as what the agent saw: without this one, a read whose answer was too
    # large to send leaves no trace, and reads as one never made. Argus's voice
    # rather than the agent's - the agent asked and was answered, and it is
    # the run's room, kept by Argus, that would not take the answer.
    some_tool = "get_logs"
    some_withheld_answer = ResultWithheld(incident_id=new_id(), what_was_asked=some_tool)

    Scenario() \
        .given(some_withheld_answer) \
        .when(lambda: build_narration([some_withheld_answer])) \
        .then(all_of(
            the_only_line_says(some_tool, "too large"),
            the_lines_are_credited_to([ARGUS])))


@pytest.mark.unit
@pytest.mark.parametrize("standing", list(Standing))
def test_a_lead_weighed_is_said_by_the_investigator_with_its_standing_and_why(
        standing: Standing) -> None:
    # The answer the person who wrote it is owed, in the thread they wrote it
    # in: what the Investigator made of it, set apart, and why - a standing
    # with no reason is a verdict nobody can check.
    some_reason = "the checkout flag moved at the onset"
    some_weighing = a_weighing(standing, some_reason)

    Scenario() \
        .given(some_weighing) \
        .when(lambda: build_narration([some_weighing])) \
        .then(all_of(the_only_line_marks(standing.value),
                     the_only_line_says(some_reason),
                     the_lines_are_credited_to([INVESTIGATOR_AGENT])))

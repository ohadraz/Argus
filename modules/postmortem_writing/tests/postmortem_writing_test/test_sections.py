"""The sections code writes from the record, never asking the model.

Detection, trigger, resolution, the hypotheses considered, the action items the
record implies and the timeline are each a fact the incident left behind,
arranged. A section here that disagreed with the
record would be a postmortem describing a different incident from the page
beside it, so each case names a record and the section it must come out as.
"""

from __future__ import annotations

from datetime import datetime, timedelta

import pytest
from argus_testkit import Scenario, the_answer_was
from core import parse_iso, to_iso
from evidence_contract import (
    ChangeEvent,
    ChangeKind,
    DeploymentChanges,
    DeploymentComparison,
    FileRead,
    FileStatus,
    Ownership,
    ServiceDependency,
    Side,
    Unit,
)
from fix_contract import FixOutcome, OpenedPullRequest
from incident_events import CandidateSelected
from investigation_contract import ChannelReading
from mitigation_contract import ActionProgress, Refusal, Verdict, why_it_was_refused
from narration import A_PERSON
from postmortem_contract import (
    ActionItem,
    ActionItemStatus,
    ActionItemType,
    CandidateConsidered,
    ErrorRateLevels,
    FirstTold,
    ForCandidate,
    ImpactExtent,
    LatencyHarm,
    LogsInTheGap,
    NoTrigger,
    NoVerdict,
    RuleSeriesBeforeTheAlert,
    TimelineMarker,
    Trigger,
    WhatBecame,
    WhyNoTrigger,
)
from postmortem_writing import (
    ActionRecord,
    CandidateRecord,
    DeploymentChangesRecord,
    RefusalRecord,
)
from postmortem_writing.estimate import (
    ErrorRates,
    LatencyLevels,
    RuleSeriesLevels,
    RuleSeriesSpan,
    Unmeasured,
)
from postmortem_writing.labels import PRODUCTION_CHANGE_PREFIX, label_of
from postmortem_writing.log_groups import labels_reaching_into
from postmortem_writing.sections import (
    a_put_back_left_the_harm,
    as_the_timeline_shows_it,
    detection_of,
    hypotheses_of,
    impact_of,
    logs_in_the_gap_of,
    record_action_items_of,
    resolution_of,
    said_as_a_clause,
    timeline_of,
    trigger_of,
    why_no_trigger,
)

from postmortem_writing_test.framework.builders import (
    A_MINUTE_BEFORE_THE_ONSET,
    ONSET,
    RECOVERED_AT,
    STARTED_AT,
    a_candidate,
    a_change,
    a_code_reading,
    a_log_of,
    a_measured_incident,
    a_resolution,
    a_timeline_entry,
    an_action,
    an_evidence_bundle,
)
from postmortem_writing_test.framework.sections import (
    a_detection,
    a_hypothesis_weighed,
    a_series_harmed,
    a_timed_entry,
    an_action_step,
    an_impact,
    some_evidence,
)
from postmortem_writing_test.framework.telling import lowered

# The chat platform's name, as its adapter gives it - what a reader is
# told a report came from, and what its references are filed under.
THE_CHAT_PLATFORM = "Slack"

SOME_FLAG = "monthly-spend-feature"
SOME_RULE = "kuki-rule"
SOME_REVISION = "5e07d73148d0a704b8fefe5f379bc652bb773655"
SOME_EARLIER_REVISION = "70dbcfde2b549d110a3817d92d60b6dd9786e78b"
SOME_THIRD_REVISION = "9a41c07be3d2f8165c0e7a92d4b8f3e6a1c5d720"
SOME_FILE = "deploy/values-production.yaml"
SOME_OTHER_FILE = "src/io_shop/pricing_service.py"
# A setting of `SOME_FILE` moving, and another of its settings moving beside it.
THE_PORT_MOVED = ["@@ -1,3 +1,3 @@", " cache:", "-  port: 6379", "+  port: 6380"]
ANOTHER_SETTING_MOVED = ["@@ -1,3 +1,3 @@", " cache:", "-  ttl: 60", "+  ttl: 90"]
# A function of `SOME_OTHER_FILE`, and a line of its body taken away.
SOME_FUNCTION = "price_of"
THE_FUNCTION_CHANGED = ["@@ -40,3 +40,2 @@ def price_of(item):", "     item.check()",
                        "-    item.priced = True"]
# The same line in a method, where the hunk's header names its class and nothing the method.
A_METHOD_CHANGED = ["@@ -40,3 +40,2 @@ class Prices:", "         item.check()",
                    "-        item.priced = True"]
SOME_DEPENDENCY = "io-pricing"
SOME_SERVICE = "io-shop"
# The one word the comparison gives a file it changed.
SOME_STATUS = FileStatus.MODIFIED
# The kind of line a move to another candidate is, as the events name it.
CANDIDATE_SELECTED: str = CandidateSelected.model_fields["kind"].default

# Who a line of the narration is said by, as the narration names them, and
# the lines a clause goes on with.
SOME_PART_OF_ARGUS = "Mitigator"
ARGUS = "Argus"
SOME_PERSON_NAMED = "Some Person"
SOME_LINE = "Read back 0 production changes"
SOME_LINE_OPENING_WITH_AN_ACRONYM = "CPU rose past its line"

# What an incident measured to: its metrics read throughout, or stopped at the onset,
# which is then the minute of their last reading.
WATCHED_THROUGHOUT = a_measured_incident()
THE_METRICS_STOPPED = a_measured_incident(metrics_stopped_at=ONSET)


@pytest.mark.unit
def test_detection_states_how_long_the_alert_took_after_the_onset() -> None:
    # The gap is carried rather than left to the reader: the page and the file
    # sent onwards would otherwise each subtract, and two subtractions are two
    # chances to disagree.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(onset_at=ONSET, started_at=STARTED_AT,
                                           rule=SOME_RULE)
        ) \
        .when(
            lambda: detection_of(evidence)
        ) \
        .then(
            the_answer_was(a_detection(alerted_at=STARTED_AT,
                                       rule=SOME_RULE,
                                       onset_at=ONSET,
                                       gap=STARTED_AT - ONSET))
        )


@pytest.mark.unit
def test_detection_without_an_onset_states_no_gap() -> None:
    # The alert's own time is not the onset, and a gap of nothing measured from
    # it would read as an alert that fired the moment the service broke.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(onset_at=None, rule=SOME_RULE)
        ) \
        .when(
            lambda: detection_of(evidence)
        ) \
        .then(
            the_answer_was(a_detection(alerted_at=STARTED_AT,
                                       rule=SOME_RULE,
                                       onset_at=None,
                                       gap=None))
        )


@pytest.mark.unit
def test_detection_is_dated_by_when_the_alert_fired_not_when_argus_heard() -> None:
    # A sender holds an alert back before sending it - Grafana groups and
    # waits - so the incident opens after the alert fired, and a gap measured
    # to the opening would count the delivery as detection.
    some_firing = STARTED_AT - timedelta(minutes=2)

    Scenario() \
        .given(
            evidence := an_evidence_bundle(onset_at=ONSET, started_at=STARTED_AT,
                                           alerted_at=some_firing, rule=SOME_RULE)
        ) \
        .when(
            lambda: detection_of(evidence)
        ) \
        .then(
            the_answer_was(a_detection(alerted_at=some_firing,
                                       rule=SOME_RULE,
                                       onset_at=ONSET,
                                       gap=some_firing - ONSET))
        )


@pytest.mark.unit
def test_detection_carries_what_the_alert_said_under_the_label_it_is_cited_by() -> None:
    # The check that paged measured what it paged on, and a chain's symptom
    # rests on it - so it has a row to lead to, like everything else cited.
    some_finding = "240 of 240 shopper totals do not reconcile with the purchases behind them"

    Scenario() \
        .given(
            evidence := an_evidence_bundle().model_copy(update={"alert_finding": some_finding})
        ) \
        .when(
            lambda: detection_of(evidence).said
        ) \
        .then(
            the_answer_was(some_evidence(label="AL1", text=some_finding))
        )


@pytest.mark.unit
def test_detection_carries_when_argus_first_posted_about_the_incident() -> None:
    # Written by code rather than left to the model: a write-up told only that
    # nobody was paged said nobody was told at all, of an incident Argus had
    # announced in its thread.
    some_post = FirstTold(platform=THE_CHAT_PLATFORM, at=STARTED_AT + timedelta(seconds=2))

    Scenario() \
        .given(
            evidence := an_evidence_bundle().model_copy(update={"first_told": some_post})
        ) \
        .when(
            lambda: detection_of(evidence).first_told
        ) \
        .then(
            the_answer_was(some_post)
        )


@pytest.mark.unit
@pytest.mark.parametrize(("rule_waits", "rule_wait_unread"), [
    (timedelta(minutes=5), False),
    (None, True)
], ids=["read", "unread"])
def test_detection_carries_how_long_the_rule_waits_as_it_was_measured(
        rule_waits: timedelta | None, *, rule_wait_unread: bool) -> None:
    # The wait is part of what a reader weighs the gap against, and a rule
    # nobody could read is carried as unread rather than as one that fires at
    # once.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(onset_at=ONSET, started_at=STARTED_AT,
                                           rule=SOME_RULE)
        ) \
        .when(
            lambda: detection_of(evidence, rule_waits=rule_waits,
                                 rule_wait_unread=rule_wait_unread)
        ) \
        .then(
            the_answer_was(a_detection(alerted_at=STARTED_AT,
                                       rule=SOME_RULE,
                                       onset_at=ONSET,
                                       gap=STARTED_AT - ONSET,
                                       rule_waits=rule_waits,
                                       rule_wait_unread=rule_wait_unread))
        )


@pytest.mark.unit
@pytest.mark.parametrize("held", [True, False, None], ids=["held", "did-not-hold", "unknown"])
def test_detection_carries_whether_the_rule_held_before_the_onset_as_measured(
        *, held: bool | None) -> None:
    # The writer has the series and the page does not, so what the minutes
    # before the onset said travels on the detection.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(onset_at=ONSET, started_at=STARTED_AT,
                                           rule=SOME_RULE)
        ) \
        .when(
            lambda: detection_of(evidence, held_before_the_onset=held).held_before_the_onset
        ) \
        .then(
            the_answer_was(held)
        )


@pytest.mark.unit
def test_the_trigger_is_the_change_the_confirmed_candidate_blamed() -> None:
    # Dated by the change the investigation read, the latest one to that
    # subject - an earlier toggle of the same flag is history, not the trigger.
    the_change = "2026-09-02T11:59:52Z"

    Scenario() \
        .given(
            evidence := an_evidence_bundle(
                candidates=[
                    a_candidate("dont care", subject="some-other-flag",
                                tested=True, result=Verdict.REFUTED),
                    a_candidate("dont care", subject=SOME_FLAG,
                                from_state="off", to_state="on",
                                tested=True, result=Verdict.CONFIRMED)
                ],
                changes=[
                    _a_change_to(SOME_FLAG, at="2026-09-01T09:00:00Z"),
                    _a_change_to(SOME_FLAG, at=the_change),
                    _a_change_to("some-other-flag", at="2026-09-02T11:59:59Z")
                ])
        ) \
        .when(
            lambda: trigger_of(evidence, WATCHED_THROUGHOUT)
        ) \
        .then(
            the_answer_was(Trigger(subject=SOME_FLAG,
                                   from_state="off",
                                   to_state="on",
                                   changed_at=parse_iso(the_change),
                                   kind=ChangeKind.FLAG_TOGGLE,
                                   dated_by="P2"))
        )


@pytest.mark.unit
@pytest.mark.parametrize(("moved", "kind", "dated_by"), [
    pytest.param(("off", "on"), ChangeKind.FLAG_TOGGLE, "P1", id="a-switch"),
    pytest.param(("5% of users", "everybody"), ChangeKind.FLAG_AUDIENCE, "P2", id="who-gets-it"),
    pytest.param((None, None), ChangeKind.FLAG_AUDIENCE, "P2", id="nothing-said")
])
def test_a_flag_switched_on_and_widened_was_triggered_by_the_one_the_cause_names(
    moved: tuple[str | None, str | None], kind: ChangeKind, dated_by: str
) -> None:
    # Dated by the widening, a flag that went from off to on would have gone so at a minute
    # it was on already.
    from_state, to_state = moved

    Scenario() \
        .given(
            evidence := an_evidence_bundle(
                onset_at=ONSET,
                candidates=[a_candidate("dont care", subject=SOME_FLAG,
                                        from_state=from_state, to_state=to_state,
                                        tested=True, result=Verdict.CONFIRMED)],
                changes=[a_change(SOME_FLAG, occurred_at=to_iso(ONSET - timedelta(minutes=9))),
                         a_change(SOME_FLAG).model_copy(
                             update={"kind": ChangeKind.FLAG_AUDIENCE})])
        ) \
        .when(
            lambda: [(trigger.kind, trigger.dated_by)
                     for trigger in [trigger_of(evidence, WATCHED_THROUGHOUT)]
                     if trigger is not None]
        ) \
        .then(
            the_answer_was([(kind, dated_by)])
        )


@pytest.mark.unit
def test_a_widening_the_cause_names_is_not_dated_by_a_later_switch() -> None:
    Scenario() \
        .given(
            evidence := an_evidence_bundle(
                onset_at=ONSET,
                candidates=[a_candidate("dont care", subject=SOME_FLAG,
                                        from_state="5% of users", to_state="everybody",
                                        tested=True, result=Verdict.CONFIRMED)],
                changes=[a_change(SOME_FLAG, occurred_at=to_iso(ONSET - timedelta(minutes=9)))
                         .model_copy(update={"kind": ChangeKind.FLAG_AUDIENCE}),
                         a_change(SOME_FLAG)])
        ) \
        .when(
            lambda: [(trigger.kind, trigger.dated_by)
                     for trigger in [trigger_of(evidence, WATCHED_THROUGHOUT)]
                     if trigger is not None]
        ) \
        .then(
            the_answer_was([(ChangeKind.FLAG_AUDIENCE, "P1")])
        )


@pytest.mark.unit
def test_a_flag_somebody_put_back_after_the_onset_was_triggered_by_whoever_switched_it() -> None:
    # Whoever switched the flag off ended the incident. Taken as the latest
    # change to the flag, the page would name them, and that minute, as what
    # set it off.
    whoever_switched_it_on, whoever_put_it_back = "kuki", "buki"

    Scenario() \
        .given(
            evidence := an_evidence_bundle(
                onset_at=ONSET,
                candidates=[a_candidate("dont care", subject=SOME_FLAG,
                                        from_state="off", to_state="on",
                                        tested=True, result=Verdict.CONFIRMED)],
                changes=[a_change(SOME_FLAG, actor=whoever_switched_it_on),
                         a_change(SOME_FLAG, actor=whoever_put_it_back,
                                  occurred_at=to_iso(ONSET + timedelta(minutes=5)))])
        ) \
        .when(
            lambda: trigger_of(evidence, WATCHED_THROUGHOUT)
        ) \
        .then(
            the_answer_was(Trigger(subject=SOME_FLAG,
                                   from_state="off",
                                   to_state="on",
                                   changed_at=parse_iso(A_MINUTE_BEFORE_THE_ONSET),
                                   kind=ChangeKind.FLAG_TOGGLE,
                                   actor=whoever_switched_it_on,
                                   dated_by="P1"))
        )


@pytest.mark.unit
def test_a_trigger_changed_only_after_the_onset_is_the_latest_change_to_it() -> None:
    # An onset is measured, and a minute early is ordinary. The cause was
    # confirmed, so its change is still the one to show, dated as it was.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(
                onset_at=ONSET,
                candidates=[a_candidate("dont care", subject=SOME_FLAG,
                                        tested=True, result=Verdict.CONFIRMED)],
                changes=[a_change(SOME_FLAG, occurred_at=to_iso(ONSET + timedelta(minutes=2))),
                         a_change(SOME_FLAG, occurred_at=to_iso(ONSET + timedelta(minutes=3)))])
        ) \
        .when(
            lambda: getattr(trigger_of(evidence, WATCHED_THROUGHOUT), "dated_by", None)
        ) \
        .then(
            the_answer_was("P2")
        )


@pytest.mark.unit
def test_the_trigger_names_who_made_the_change() -> None:
    # A change is somebody's - the reader's next question after what changed
    # is who to ask about it.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(
                candidates=[a_candidate("dont care", subject=SOME_FLAG,
                                        tested=True, result=Verdict.CONFIRMED)],
                changes=[ChangeEvent(kind=ChangeKind.FLAG_TOGGLE,
                                     occurred_at=parse_iso("2026-09-02T11:59:52Z"),
                                     reference=SOME_FLAG,
                                     summary="dont care",
                                     actor="kuki")])
        ) \
        .when(
            lambda: getattr(trigger_of(evidence, WATCHED_THROUGHOUT), "actor", None)
        ) \
        .then(
            the_answer_was("kuki")
        )


@pytest.mark.unit
def test_a_trigger_no_change_dates_is_undated() -> None:
    # The candidate was confirmed and says what moved, and the change itself
    # was never read - a trigger with its moment unknown, rather than one dated
    # by a guess.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(
                candidates=[a_candidate("dont care", subject=SOME_FLAG,
                                        from_state="off", to_state="on",
                                        tested=True, result=Verdict.CONFIRMED)],
                changes=[])
        ) \
        .when(
            lambda: trigger_of(evidence, WATCHED_THROUGHOUT)
        ) \
        .then(
            the_answer_was(Trigger(subject=SOME_FLAG,
                                   from_state="off",
                                   to_state="on",
                                   changed_at=None))
        )


@pytest.mark.unit
def test_a_confirmed_candidate_that_names_no_change_is_no_trigger() -> None:
    # Confirmed, but with no state it moved between and no change read to its
    # subject - a dependency that slowed has no change behind it. The subject
    # alone is the candidate again, already in the hypotheses, and under
    # "Trigger" it would read as a change somebody made.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(
                candidates=[a_candidate("dont care", subject="some-dependency",
                                        tested=True, result=Verdict.CONFIRMED)],
                changes=[])
        ) \
        .when(
            lambda: trigger_of(evidence, WATCHED_THROUGHOUT)
        ) \
        .then(
            the_answer_was(None)
        )


@pytest.mark.unit
def test_a_revision_is_dated_by_the_deploy_that_put_it_out() -> None:
    # A deployment's subject is the investigation's own words about it, and the
    # revision it blames is the state it moved to - so that state, not the
    # wording around it, is what the deploy is found by.
    the_deploy = "2026-10-12T02:07:00Z"

    Scenario() \
        .given(
            evidence := an_evidence_bundle(
                candidates=[a_candidate("dont care",
                                        subject=f"revision {SOME_REVISION} (dont care)",
                                        from_state=SOME_EARLIER_REVISION,
                                        to_state=SOME_REVISION,
                                        tested=True, result=Verdict.CONFIRMED)],
                changes=[_a_deploy_of(SOME_EARLIER_REVISION, at="2026-10-11T22:07:00Z"),
                         _a_deploy_of(SOME_REVISION, at=the_deploy)])
        ) \
        .when(
            lambda: getattr(trigger_of(evidence, WATCHED_THROUGHOUT), "changed_at", None)
        ) \
        .then(
            the_answer_was(parse_iso(the_deploy))
        )


@pytest.mark.unit
def test_a_revision_is_found_among_the_words_of_the_state_it_moved_to() -> None:
    # The state is the investigation's wording too, and can carry the revision
    # among other words. The revision moved *from* is named in the subject as
    # well, and deployed later here, so a match on the subject would date the
    # wrong one.
    the_deploy = "2026-10-12T02:33:00Z"

    Scenario() \
        .given(
            evidence := an_evidence_bundle(
                candidates=[a_candidate("dont care",
                                        subject=f"rollout from {SOME_EARLIER_REVISION} "
                                                f"to {SOME_REVISION}",
                                        from_state=SOME_EARLIER_REVISION,
                                        to_state=f"{SOME_REVISION} (dont care)",
                                        tested=True, result=Verdict.CONFIRMED)],
                changes=[_a_deploy_of(SOME_REVISION, at=the_deploy),
                         _a_deploy_of(SOME_EARLIER_REVISION, at="2026-10-12T02:35:00Z")])
        ) \
        .when(
            lambda: getattr(trigger_of(evidence, WATCHED_THROUGHOUT), "changed_at", None)
        ) \
        .then(
            the_answer_was(parse_iso(the_deploy))
        )


@pytest.mark.unit
def test_a_revision_blamed_by_name_moved_from_the_one_deployed_before_it() -> None:
    # The investigation named the revision as its subject and gave no states,
    # so the trigger said a deploy happened and not what it put out. What it
    # replaced is the deploy just before it - the one its diff is compared
    # against - not an older one, and not one that came after.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(
                candidates=[a_candidate("dont care", subject=SOME_REVISION)],
                changes=[_a_deploy_of("some-older-revision", at="2026-10-15T11:41:00Z"),
                         _a_deploy_of(SOME_EARLIER_REVISION, at="2026-10-15T15:41:00Z"),
                         _a_deploy_of(SOME_REVISION, at="2026-10-15T19:41:00Z"),
                         _a_deploy_of("some-later-revision", at="2026-10-15T23:41:00Z")])
        ) \
        .when(
            lambda: _the_move(trigger_of(evidence, WATCHED_THROUGHOUT))
        ) \
        .then(
            the_answer_was((SOME_EARLIER_REVISION, SOME_REVISION))
        )


@pytest.mark.unit
def test_a_revision_blamed_by_a_short_sha_is_dated_and_said_whole() -> None:
    the_deploy = "2026-10-15T19:41:00Z"

    Scenario() \
        .given(
            evidence := an_evidence_bundle(
                candidates=[a_candidate("dont care", subject=SOME_REVISION[:7])],
                changes=[_a_deploy_of(SOME_EARLIER_REVISION, at="2026-10-15T15:41:00Z"),
                         _a_deploy_of(SOME_REVISION, at=the_deploy)])
        ) \
        .when(
            lambda: (_the_move(trigger_of(evidence, WATCHED_THROUGHOUT)),
                     getattr(trigger_of(evidence, WATCHED_THROUGHOUT), "changed_at", None))
        ) \
        .then(
            the_answer_was(((SOME_EARLIER_REVISION, SOME_REVISION), parse_iso(the_deploy)))
        )


@pytest.mark.unit
@pytest.mark.parametrize("subject", [SOME_REVISION, SOME_FILE], ids=["the-revision", "its-file"])
def test_a_revision_synced_again_before_the_onset_is_dated_by_its_first_deploy(
        subject: str) -> None:
    # The second sync changed nothing. Dated by it, the trigger named whoever pressed
    # sync, and blamed by its file it was two deployments' and so nobody's.
    the_deploy = to_iso(ONSET - timedelta(minutes=30))
    whoever_deployed_it, whoever_synced_it = "dana", "lee"

    Scenario() \
        .given(
            evidence := an_evidence_bundle(
                onset_at=ONSET,
                candidates=[a_candidate("dont care", subject=subject,
                                        tested=True, result=Verdict.CONFIRMED)],
                changes=[_a_deploy_of(SOME_EARLIER_REVISION,
                                      at=to_iso(ONSET - timedelta(minutes=60))),
                         _a_deploy_of(SOME_REVISION, at=the_deploy, actor=whoever_deployed_it),
                         _a_deploy_of(SOME_REVISION, at=to_iso(ONSET - timedelta(minutes=5)),
                                      actor=whoever_synced_it)],
                deployment_changes=[_what_the_deploy_of(SOME_REVISION, _A_CHANGE)])
        ) \
        .when(
            lambda: (getattr(trigger_of(evidence, WATCHED_THROUGHOUT), "changed_at", None),
                     getattr(trigger_of(evidence, WATCHED_THROUGHOUT), "actor", None))
        ) \
        .then(
            the_answer_was((parse_iso(the_deploy), whoever_deployed_it))
        )


@pytest.mark.unit
def test_a_revision_deployed_again_over_another_is_dated_by_the_latest_time_by_the_onset() -> None:
    the_return = to_iso(ONSET - timedelta(minutes=5))

    Scenario() \
        .given(
            evidence := an_evidence_bundle(
                onset_at=ONSET,
                candidates=[a_candidate("dont care", subject=SOME_REVISION,
                                        tested=True, result=Verdict.CONFIRMED)],
                changes=[_a_deploy_of(SOME_REVISION, at=to_iso(ONSET - timedelta(minutes=60))),
                         _a_deploy_of(SOME_EARLIER_REVISION,
                                      at=to_iso(ONSET - timedelta(minutes=30))),
                         _a_deploy_of(SOME_REVISION, at=the_return)])
        ) \
        .when(
            lambda: getattr(trigger_of(evidence, WATCHED_THROUGHOUT), "changed_at", None)
        ) \
        .then(
            the_answer_was(parse_iso(the_return))
        )


@pytest.mark.unit
def test_a_flag_switched_between_two_deploys_is_not_what_the_second_replaced() -> None:
    # The change just before a deploy need not be a deploy, and only a deploy puts out
    # a revision that another can replace.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(
                candidates=[a_candidate("dont care", subject=SOME_REVISION)],
                changes=[_a_deploy_of(SOME_EARLIER_REVISION, at="2026-10-15T15:41:00Z"),
                         _a_change_to(SOME_FLAG, at="2026-10-15T17:41:00Z"),
                         _a_deploy_of(SOME_REVISION, at="2026-10-15T19:41:00Z")])
        ) \
        .when(
            lambda: _the_move(trigger_of(evidence, WATCHED_THROUGHOUT))
        ) \
        .then(
            the_answer_was((SOME_EARLIER_REVISION, SOME_REVISION))
        )


@pytest.mark.unit
def test_a_revision_blamed_by_name_with_no_deploy_read_before_it_moved_from_unknown() -> None:
    # What it put out is its own; what it replaced is only known where that
    # deploy was read, and is not guessed.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(
                candidates=[a_candidate("dont care", subject=SOME_REVISION)],
                changes=[_a_deploy_of(SOME_REVISION, at="2026-10-15T19:41:00Z")])
        ) \
        .when(
            lambda: _the_move(trigger_of(evidence, WATCHED_THROUGHOUT))
        ) \
        .then(
            the_answer_was((None, SOME_REVISION))
        )


@pytest.mark.unit
def test_a_revision_blamed_by_name_did_not_replace_itself() -> None:
    # Deployed again with nothing changed - a re-sync - it is still the
    # revision it replaced that the trigger names, not itself.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(
                candidates=[a_candidate("dont care", subject=SOME_REVISION)],
                changes=[_a_deploy_of(SOME_EARLIER_REVISION, at="2026-10-15T15:41:00Z"),
                         _a_deploy_of(SOME_REVISION, at="2026-10-15T19:41:00Z"),
                         _a_deploy_of(SOME_REVISION, at="2026-10-15T19:51:00Z")])
        ) \
        .when(
            lambda: _the_move(trigger_of(evidence, WATCHED_THROUGHOUT))
        ) \
        .then(
            the_answer_was((SOME_EARLIER_REVISION, SOME_REVISION))
        )


@pytest.mark.unit
def test_settings_changed_at_one_revision_moved_from_that_revision_to_itself() -> None:
    # The latest deployment of it replaced the revision with itself, and "from the
    # revision before" would credit it with the deploy that came first.
    the_settings_changed = "2026-10-15T19:51:00Z"

    Scenario() \
        .given(
            evidence := an_evidence_bundle(
                candidates=[a_candidate("dont care", subject=SOME_REVISION)],
                changes=[_a_deploy_of(SOME_EARLIER_REVISION, at="2026-10-15T15:41:00Z"),
                         _a_deploy_of(SOME_REVISION, at="2026-10-15T19:41:00Z"),
                         _a_deploy_of(SOME_REVISION, at=the_settings_changed)],
                deployment_changes=[_the_settings_alone(SOME_REVISION, at=the_settings_changed)])
        ) \
        .when(
            lambda: _the_move(trigger_of(evidence, WATCHED_THROUGHOUT))
        ) \
        .then(
            the_answer_was((SOME_REVISION, SOME_REVISION))
        )


@pytest.mark.unit
def test_settings_changed_and_then_synced_again_are_the_trigger_and_not_the_sync() -> None:
    # Every sync is a change of its own among those read. One made again with nothing
    # changed set nothing off, so neither its time nor who made it is the trigger's.
    the_settings_changed = "2026-10-15T19:51:00Z"
    who_changed_them = "some-person"

    Scenario() \
        .given(
            evidence := an_evidence_bundle(
                candidates=[a_candidate("dont care", subject=SOME_REVISION,
                                        tested=True, result=Verdict.CONFIRMED)],
                changes=[_a_deploy_of(SOME_REVISION, at="2026-10-15T19:41:00Z"),
                         _a_deploy_of(SOME_REVISION, at=the_settings_changed,
                                      actor=who_changed_them),
                         _a_deploy_of(SOME_REVISION, at="2026-10-15T19:55:00Z",
                                      actor="dont-care")],
                deployment_changes=[_the_settings_alone(SOME_REVISION, at=the_settings_changed)])
        ) \
        .when(
            lambda: trigger_of(evidence, WATCHED_THROUGHOUT)
        ) \
        .then(
            the_answer_was(Trigger(subject=SOME_REVISION,
                                   from_state=SOME_REVISION,
                                   to_state=SOME_REVISION,
                                   changed_at=parse_iso(the_settings_changed),
                                   kind=ChangeKind.DEPLOY,
                                   actor=who_changed_them,
                                   dated_by="P2"))
        )


@pytest.mark.unit
def test_settings_changed_after_the_onset_are_not_what_set_it_off() -> None:
    # The revision was broken before anybody changed its settings, so what set it off
    # is the deployment that put it out.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(
                onset_at=parse_iso("2026-10-15T19:45:00Z"),
                candidates=[a_candidate("dont care", subject=SOME_REVISION)],
                changes=[_a_deploy_of(SOME_EARLIER_REVISION, at="2026-10-15T15:41:00Z"),
                         _a_deploy_of(SOME_REVISION, at="2026-10-15T19:41:00Z"),
                         _a_deploy_of(SOME_REVISION, at="2026-10-15T19:51:00Z")],
                deployment_changes=[_the_settings_alone(SOME_REVISION,
                                                        at="2026-10-15T19:51:00Z")])
        ) \
        .when(
            lambda: _the_move(trigger_of(evidence, WATCHED_THROUGHOUT))
        ) \
        .then(
            the_answer_was((SOME_EARLIER_REVISION, SOME_REVISION))
        )


@pytest.mark.unit
def test_a_reference_that_is_only_part_of_a_word_dates_nothing() -> None:
    # A whole word of the state or nothing: a short reference found inside a
    # longer one is a coincidence of spelling, not the same change.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(
                candidates=[a_candidate("dont care",
                                        subject="dont care",
                                        to_state=SOME_REVISION,
                                        tested=True, result=Verdict.CONFIRMED)],
                changes=[_a_deploy_of(SOME_REVISION[:7], at="2026-10-12T02:07:00Z")])
        ) \
        .when(
            lambda: getattr(trigger_of(evidence, WATCHED_THROUGHOUT), "changed_at", None)
        ) \
        .then(
            the_answer_was(None)
        )


@pytest.mark.unit
def test_a_change_that_names_nothing_dates_nothing() -> None:
    # A deploy whose revision came back empty is a change to no revision in
    # particular - not a word of every state there is.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(
                candidates=[a_candidate("dont care",
                                        subject="dont care",
                                        to_state=f"{SOME_REVISION} (dont care)",
                                        tested=True, result=Verdict.CONFIRMED)],
                changes=[_a_deploy_of("", at="2026-10-12T02:07:00Z")])
        ) \
        .when(
            lambda: getattr(trigger_of(evidence, WATCHED_THROUGHOUT), "changed_at", None)
        ) \
        .then(
            the_answer_was(None)
        )


@pytest.mark.unit
def test_no_confirmed_candidate_establishes_no_trigger() -> None:
    # A refuted candidate is not a weaker trigger. It is not one.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(
                candidates=[a_candidate("dont care", subject=SOME_FLAG,
                                        tested=True, result=Verdict.REFUTED),
                            a_candidate("dont care", subject="some-other-flag")],
                changes=[_a_change_to(SOME_FLAG, at="2026-09-02T11:59:52Z")])
        ) \
        .when(
            lambda: trigger_of(evidence, WATCHED_THROUGHOUT)
        ) \
        .then(
            the_answer_was(None)
        )


@pytest.mark.unit
def test_a_leading_candidate_never_tested_names_a_suspected_trigger() -> None:
    # Nothing confirmed it, because the action that would have was only
    # recommended - and nothing refuted it either. Not a trigger, and not
    # nothing: the change it blames, said as suspected.
    the_change = "2026-09-02T11:59:52Z"

    Scenario() \
        .given(
            evidence := an_evidence_bundle(
                candidates=[a_candidate("dont care", subject=SOME_FLAG,
                                        from_state="off", to_state="on"),
                            a_candidate("dont care", subject="some-other-flag")],
                changes=[_a_change_to(SOME_FLAG, at=the_change)])
        ) \
        .when(
            lambda: trigger_of(evidence, WATCHED_THROUGHOUT)
        ) \
        .then(
            the_answer_was(Trigger(subject=SOME_FLAG,
                                   from_state="off",
                                   to_state="on",
                                   changed_at=parse_iso(the_change),
                                   kind=ChangeKind.FLAG_TOGGLE,
                                   suspected=True,
                                   dated_by="P1"))
        )


@pytest.mark.unit
def test_a_trigger_names_its_own_change_where_another_shares_its_instant() -> None:
    # A decoy flag moved at the same instant. Found again by its instant, the
    # trigger's change was whichever of the two was listed first - so the
    # change chosen is carried out under its row's label.
    the_instant = "2026-09-02T11:59:52Z"

    Scenario() \
        .given(
            evidence := an_evidence_bundle(
                candidates=[a_candidate("dont care", subject=SOME_FLAG,
                                        from_state="off", to_state="on",
                                        tested=True, result=Verdict.CONFIRMED)],
                changes=[_a_change_to("some-decoy-flag", at=the_instant),
                         _a_change_to(SOME_FLAG, at=the_instant)])
        ) \
        .when(
            lambda: getattr(trigger_of(evidence, WATCHED_THROUGHOUT), "dated_by", None)
        ) \
        .then(
            the_answer_was("P2")
        )


@pytest.mark.unit
def test_a_suspect_whose_change_was_never_read_is_no_trigger() -> None:
    # Suspected on the investigation's word alone, with no change read to
    # point at: that is the candidate, already in the hypotheses, and a
    # trigger section repeating it would add nothing but the word "trigger".
    Scenario() \
        .given(
            evidence := an_evidence_bundle(
                candidates=[a_candidate("dont care", subject=SOME_FLAG)],
                changes=[])
        ) \
        .when(
            lambda: trigger_of(evidence, WATCHED_THROUGHOUT)
        ) \
        .then(
            the_answer_was(None)
        )


@pytest.mark.unit
def test_a_suspect_named_in_words_is_carried_by_the_deploy_that_moved_its_value() -> None:
    # The investigation names a setting in its own words - "metrics port name"
    # - which no line of a diff spells, and nothing recommended would have
    # tested it. What the diff does spell is the value: a key that shares a
    # word with the setting's name losing the one state and gaining the other
    # in one hunk, in the one deploy made by the onset.
    the_deploy = "2026-09-02T11:58:00Z"

    Scenario() \
        .given(
            evidence := an_evidence_bundle(
                candidates=[a_candidate("dont care", subject="metrics port name",
                                        from_state="metrics", to_state="http-metrics")],
                changes=[_a_deploy_of(SOME_REVISION, at=the_deploy, actor="kuki")],
                deployment_changes=[_what_the_deploy_of(SOME_REVISION, [
                    "@@ -1,10 +1,10 @@ ports:",
                    "   web:",
                    "-    portName: web",
                    "+    portName: http",
                    "   metrics:",
                    "-    portName: metrics",
                    "+    portName: http-metrics"])])
        ) \
        .when(
            lambda: trigger_of(evidence, WATCHED_THROUGHOUT)
        ) \
        .then(
            the_answer_was(Trigger(subject="metrics port name",
                                   from_state="metrics",
                                   to_state="http-metrics",
                                   changed_at=parse_iso(the_deploy),
                                   actor="kuki",
                                   suspected=True,
                                   carried_by="P1"))
        )


@pytest.mark.unit
@pytest.mark.parametrize(("subject", "from_state", "to_state", "moved"), [
    ("metrics port name", "metrics", "http-metrics",
     [" monitoring:", "-  scrapeTarget: metrics", "+  scrapeTarget: http-metrics"]),
    ("the categoriser model version", "1", "2",
     [" fraudScorer:", "-  replicas: 1", "+  replicas: 2"]),
    ("the categoriser model version", "1", "2",
     [" fraudScorer:", "-  version: 1", "+  version: 2"]),
    ("metrics port name", "metrics", "http-metrics",
     [" metrics:", "-  portName: metrics", " web:", "+  portName: http-metrics"])],
    ids=["a-key-sharing-no-word-with-it", "generic-states-on-another-key",
         "one-generic-word-shared", "lost-under-one-parent-gained-under-another"])
def test_a_value_moving_on_a_key_the_setting_s_name_does_not_share_carries_nothing(
        subject: str, from_state: str, to_state: str, moved: list[str]) -> None:
    # Two states alone say little - one to two, v1 to v2 - and any key moving
    # that way would be credited. The key, or the key it sits under, has to
    # share a word with the name the investigation gave the setting.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(
                candidates=[a_candidate("dont care", subject=subject,
                                        from_state=from_state, to_state=to_state)],
                changes=[_a_deploy_of(SOME_REVISION, at="2026-09-02T11:58:00Z")],
                deployment_changes=[_what_the_deploy_of(SOME_REVISION,
                                                        ["@@ -1,3 +1,3 @@", *moved])])
        ) \
        .when(
            lambda: trigger_of(evidence, WATCHED_THROUGHOUT)
        ) \
        .then(
            the_answer_was(None)
        )


@pytest.mark.unit
def test_a_deploy_that_left_the_setting_as_it_was_is_not_credited_for_a_key_like_it() -> None:
    # The setting is `model`, and it did not move. `modelVersion` did.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(
                candidates=[a_candidate("dont care", subject="categoriser.model",
                                        from_state="v1", to_state="v2")],
                changes=[_a_deploy_of(SOME_REVISION, at="2026-09-02T11:58:00Z")],
                deployment_changes=[_what_the_deploy_of(SOME_REVISION, [
                    "@@ -1,3 +1,3 @@",
                    " categoriser:",
                    "   model: v1",
                    "-  modelVersion: v1",
                    "+  modelVersion: v2"])])
        ) \
        .when(
            lambda: trigger_of(evidence, WATCHED_THROUGHOUT)
        ) \
        .then(
            the_answer_was(None)
        )


@pytest.mark.unit
def test_a_setting_a_deploy_carried_is_dated_and_credited_as_that_deploy() -> None:
    # A setting is no change's reference: what carried it is a deploy, and only
    # that deploy's diff shows the setting moving - every part of its name in
    # one hunk, and its last on the lines that moved it from one state to the
    # other. Found there, the trigger is dated and credited as the deploy is,
    # and names its row.
    the_deploy = "2026-09-02T11:58:00Z"

    Scenario() \
        .given(
            evidence := an_evidence_bundle(
                candidates=[a_candidate("dont care", subject="categoriser.model",
                                        from_state="v1", to_state="v2",
                                        tested=True, result=Verdict.CONFIRMED)],
                changes=[_a_deploy_of(SOME_EARLIER_REVISION, at="2026-09-01T09:00:00Z"),
                         _a_deploy_of(SOME_REVISION, at=the_deploy, actor="kuki")],
                deployment_changes=[_what_the_deploy_of(SOME_REVISION, [
                    "@@ -61,4 +61,4 @@ cache:",
                    " categoriser:",
                    "-  model: v1",
                    "+  model: v2"])])
        ) \
        .when(
            lambda: trigger_of(evidence, WATCHED_THROUGHOUT)
        ) \
        .then(
            the_answer_was(Trigger(subject="categoriser.model",
                                   from_state="v1",
                                   to_state="v2",
                                   changed_at=parse_iso(the_deploy),
                                   actor="kuki",
                                   carried_by="P2"))
        )


@pytest.mark.unit
@pytest.mark.parametrize(("subject", "from_state", "to_state"), [
    ("cache.port", "6379", "6380"),
    (f"{SOME_FILE}:cache.port", "6379", "6380"),
    (f"{SOME_FILE}:cache.port", None, None)],
    ids=["the-setting-alone", "with-its-file", "with-its-file-and-no-states"])
def test_a_setting_whose_section_only_the_hunk_s_header_names_is_carried_by_its_deploy(
        subject: str, from_state: str | None, to_state: str | None) -> None:
    # A diff shows three lines around a change, so a setting further down its
    # section is shown without the line that opens it. Git names that line in the
    # hunk's header, and it is the only place the diff says whose port this is.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(
                candidates=[a_candidate("dont care", subject=subject,
                                        from_state=from_state, to_state=to_state)],
                changes=[_a_deploy_of(SOME_REVISION, at="2026-09-02T11:58:00Z")],
                deployment_changes=[_what_the_deploy_of(SOME_REVISION, [
                    "@@ -24,4 +24,4 @@ cache:",
                    "   host: cache.io-shop.svc.cluster.local",
                    "-  port: 6379",
                    "+  port: 6380"])])
        ) \
        .when(
            lambda: getattr(trigger_of(evidence, WATCHED_THROUGHOUT), "carried_by", None)
        ) \
        .then(
            the_answer_was("P1")
        )


@pytest.mark.unit
@pytest.mark.parametrize(("subject", "changed"), [
    ("cache.port",
     ["@@ -24,4 +24,4 @@ queue:", "   host: io-shop", "-  port: 6379", "+  port: 6380"]),
    ("cache.port",
     ["@@ -24,4 +24,4 @@ cache:", " queue:", "-  port: 6379", "+  port: 6380"]),
    ("cache.port",
     ["@@ -24,3 +24,3 @@ cache:", "-port: 6379", "+port: 6380"]),
    ("cache.primary.port",
     ["@@ -24,4 +24,4 @@ cache:", "     host: io-shop", "-    port: 6379", "+    port: 6380"])],
    ids=["the-header-names-another-section", "a-later-section-opens-in-the-hunk",
         "the-key-is-in-no-section", "a-level-between-is-not-shown"])
def test_a_hunk_s_header_that_does_not_settle_the_section_carries_nothing(
        subject: str, changed: list[str]) -> None:
    # The header names the section open where the hunk begins, and nothing
    # nearer. So it stands in for the outermost level alone, and only where the
    # hunk's own lines show no other section above the setting.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(
                candidates=[a_candidate("dont care", subject=subject,
                                        from_state="6379", to_state="6380")],
                changes=[_a_deploy_of(SOME_REVISION, at="2026-09-02T11:58:00Z")],
                deployment_changes=[_what_the_deploy_of(SOME_REVISION, changed)])
        ) \
        .when(
            lambda: getattr(trigger_of(evidence, WATCHED_THROUGHOUT), "carried_by", None)
        ) \
        .then(
            the_answer_was(None)
        )
    
    
@pytest.mark.unit
def test_a_setting_of_the_same_last_name_moving_elsewhere_carries_nothing() -> None:
    # "model" ends the name of many settings. A scorer's model going from v1 to
    # v2 is not the categoriser's - though the categoriser's own block sits in
    # the same hunk, a line above the scorer's.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(
                candidates=[a_candidate("dont care", subject="categoriser.model",
                                        from_state="v1", to_state="v2",
                                        tested=True, result=Verdict.CONFIRMED)],
                changes=[_a_deploy_of(SOME_REVISION, at="2026-09-02T11:58:00Z")],
                deployment_changes=[_what_the_deploy_of(SOME_REVISION, [
                    "@@ -61,7 +61,7 @@ cache:",
                    " categoriser:",
                    "   model: v1",
                    " fraud_scorer:",
                    "-  model: v1",
                    "+  model: v2"])])
        ) \
        .when(
            lambda: getattr(trigger_of(evidence, WATCHED_THROUGHOUT), "carried_by", None)
        ) \
        .then(
            the_answer_was(None)
        )


@pytest.mark.unit
@pytest.mark.parametrize("moved", [["-  timeout: 50", "+  timeout: 500"],
                                   ["-  timeout: 15", "+  timeout: 150"]],
                         ids=["its-values-open-these", "its-values-end-these"])
def test_a_setting_moving_between_longer_values_carries_nothing(moved: list[str]) -> None:
    # The suspect went from 5 to 50. Its key is this one, and each of its states
    # is inside the one here on the same side of the move, and is not that one.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(
                candidates=[a_candidate("dont care", subject="database.timeout",
                                        from_state="5", to_state="50")],
                changes=[_a_deploy_of(SOME_REVISION, at="2026-09-02T11:58:00Z")],
                deployment_changes=[_what_the_deploy_of(SOME_REVISION, [
                    "@@ -61,7 +61,7 @@ cache:", " database:", *moved])])
        ) \
        .when(
            lambda: getattr(trigger_of(evidence, WATCHED_THROUGHOUT), "carried_by", None)
        ) \
        .then(
            the_answer_was(None)
        )


@pytest.mark.unit
def test_a_setting_two_deploys_both_moved_carries_neither() -> None:
    # Which of two carried it is not something a diff can say, and a trigger
    # credited to either would be a guess said as a finding.
    the_move = [" categoriser:", "-  model: v1", "+  model: v2"]

    Scenario() \
        .given(
            evidence := an_evidence_bundle(
                candidates=[a_candidate("dont care", subject="categoriser.model",
                                        from_state="v1", to_state="v2",
                                        tested=True, result=Verdict.CONFIRMED)],
                changes=[_a_deploy_of(SOME_EARLIER_REVISION, at="2026-09-02T11:50:00Z"),
                         _a_deploy_of(SOME_REVISION, at="2026-09-02T11:58:00Z")],
                deployment_changes=[_what_the_deploy_of(SOME_EARLIER_REVISION, the_move),
                                    _what_the_deploy_of(SOME_REVISION, the_move)])
        ) \
        .when(
            lambda: getattr(trigger_of(evidence, WATCHED_THROUGHOUT), "carried_by", None)
        ) \
        .then(
            the_answer_was(None)
        )


@pytest.mark.unit
def test_a_deploy_after_the_onset_carried_nothing_that_began_it() -> None:
    # A change made after the incident began did not begin it.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(
                onset_at=ONSET,
                candidates=[a_candidate("dont care", subject="categoriser.model",
                                        from_state="v1", to_state="v2",
                                        tested=True, result=Verdict.CONFIRMED)],
                changes=[_a_deploy_of(SOME_REVISION, at=to_iso(ONSET + timedelta(minutes=5)))],
                deployment_changes=[_what_the_deploy_of(SOME_REVISION, [
                    " categoriser:", "-  model: v1", "+  model: v2"])])
        ) \
        .when(
            lambda: getattr(trigger_of(evidence, WATCHED_THROUGHOUT), "carried_by", None)
        ) \
        .then(
            the_answer_was(None)
        )


@pytest.mark.unit
def test_a_deploy_inside_the_onset_s_minute_carried_what_began_it() -> None:
    # The onset is dated to its minute, and a deploy a few seconds into the
    # minute it broke is how a real deployment platform dates one: taken as
    # after the onset, the page would say it changed the setting but after the
    # incident began.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(
                onset_at=ONSET,
                candidates=[a_candidate("dont care", subject="categoriser.model",
                                        from_state="v1", to_state="v2",
                                        tested=True, result=Verdict.CONFIRMED)],
                changes=[_a_deploy_of(SOME_REVISION, at=to_iso(ONSET + timedelta(seconds=5)))],
                deployment_changes=[_what_the_deploy_of(SOME_REVISION, [
                    " categoriser:", "-  model: v1", "+  model: v2"])])
        ) \
        .when(
            lambda: getattr(trigger_of(evidence, WATCHED_THROUGHOUT), "carried_by", None)
        ) \
        .then(
            the_answer_was("P1")
        )


@pytest.mark.unit
def test_a_comment_or_a_blank_line_over_a_setting_does_not_hide_its_parent() -> None:
    # Walking up from the setting to its parent, a comment set in less far and
    # a blank line name nothing: the parent is the nearest line that names
    # something.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(
                candidates=[a_candidate("dont care", subject="categoriser.model",
                                        from_state="v1", to_state="v2",
                                        tested=True, result=Verdict.CONFIRMED)],
                changes=[_a_deploy_of(SOME_REVISION, at="2026-09-02T11:58:00Z")],
                deployment_changes=[_what_the_deploy_of(SOME_REVISION, [
                    " categoriser:",
                    "",
                    " # retrained on the grown catalogue",
                    "-  model: v1",
                    "+  model: v2"])])
        ) \
        .when(
            lambda: getattr(trigger_of(evidence, WATCHED_THROUGHOUT), "carried_by", None)
        ) \
        .then(
            the_answer_was("P1")
        )


@pytest.mark.unit
def test_a_setting_written_flat_is_carried_by_the_deploy_that_moved_it() -> None:
    # A flat key names the setting whole on its own line, with no parent above
    # it to walk up to - and "model" inside "categoriser.model" is no word of
    # its own.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(
                candidates=[a_candidate("dont care", subject="categoriser.model",
                                        from_state="v1", to_state="v2",
                                        tested=True, result=Verdict.CONFIRMED)],
                changes=[_a_deploy_of(SOME_REVISION, at="2026-09-02T11:58:00Z")],
                deployment_changes=[_what_the_deploy_of(SOME_REVISION, [
                    "-categoriser.model: v1",
                    "+categoriser.model: v2"])])
        ) \
        .when(
            lambda: getattr(trigger_of(evidence, WATCHED_THROUGHOUT), "carried_by", None)
        ) \
        .then(
            the_answer_was("P1")
        )


@pytest.mark.unit
def test_a_setting_named_with_its_file_is_carried_by_the_deploy_that_moved_it_there() -> None:
    # The investigation names a nested key with the file it lives in -
    # `path:key`. Read as one dotted name, the file became a parent no line
    # names, and the deploy that moved the key carried nothing: the document
    # said no trigger was established beside a root cause naming that deploy.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(
                candidates=[a_candidate("dont care",
                                        subject="deploy/values-production.yaml:"
                                                "ports.metrics.portName",
                                        from_state="metrics", to_state="http-metrics",
                                        tested=True, result=Verdict.CONFIRMED)],
                changes=[_a_deploy_of(SOME_REVISION, at="2026-09-02T11:58:00Z")],
                deployment_changes=[_what_the_deploy_of(SOME_REVISION, [
                    "@@ -1,4 +1,4 @@",
                    " ports:",
                    "   metrics:",
                    "-    portName: metrics",
                    "+    portName: http-metrics"])])
        ) \
        .when(
            lambda: getattr(trigger_of(evidence, WATCHED_THROUGHOUT), "carried_by", None)
        ) \
        .then(
            the_answer_was("P1")
        )


@pytest.mark.unit
@pytest.mark.parametrize(("patches", "carried_by"), [
    ([ANOTHER_SETTING_MOVED, THE_PORT_MOVED], "P2"),
    ([ANOTHER_SETTING_MOVED], None),
    ([THE_PORT_MOVED], "P1")
], ids=["two-touched-the-file-and-one-moved-it", "one-touched-it-and-moved-another",
        "one-moved-it"])
def test_a_setting_is_carried_by_the_deploy_that_moved_it_and_not_by_its_file_s_others(
        patches: list[list[str]], carried_by: str | None) -> None:
    # The Mitigator is asked the same three, and rolls back the deploy named here
    # or none: `mitigation_test.test_strategies`.
    revisions = [SOME_EARLIER_REVISION, SOME_REVISION][:len(patches)]

    Scenario() \
        .given(
            evidence := an_evidence_bundle(
                candidates=[a_candidate("dont care", subject=f"{SOME_FILE}:cache.port",
                                        from_state="6379", to_state="6380")],
                changes=[_a_deploy_of(revision, at="2026-09-02T11:58:00Z")
                         for revision in revisions],
                deployment_changes=[_what_the_deploy_of(revision, patch)
                                    for revision, patch in zip(revisions, patches, strict=True)])
        ) \
        .when(
            lambda: getattr(trigger_of(evidence, WATCHED_THROUGHOUT), "carried_by", None)
        ) \
        .then(
            the_answer_was(carried_by)
        )


@pytest.mark.unit
@pytest.mark.parametrize(("subject", "from_state", "to_state"), [
    (f"{SOME_OTHER_FILE}:{SOME_FUNCTION}", None, None),
    (SOME_OTHER_FILE, "a price kept", "a price dropped"),
    (f"{SOME_OTHER_FILE}:{SOME_FUNCTION}", "a price kept", "a price dropped")
], ids=["the-function", "the-file-and-words", "the-function-and-words"])
@pytest.mark.parametrize("result", [Verdict.CONFIRMED, None], ids=["confirmed", "never-tested"])
def test_the_deploy_that_changed_the_source_code_blamed_is_the_trigger(
        subject: str, from_state: str | None, to_state: str | None,
        result: Verdict | None) -> None:
    # Said without it, a person is told that no deploy read changed the function, or is
    # left to find which did. The Mitigator is asked the same.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(
                candidates=[a_candidate("dont care", subject=subject, from_state=from_state,
                                        to_state=to_state, tested=result is not None,
                                        result=result)],
                changes=[_a_deploy_of(SOME_EARLIER_REVISION, at="2026-09-02T11:50:00Z"),
                         _a_deploy_of(SOME_REVISION, at="2026-09-02T11:58:00Z")],
                deployment_changes=[
                    _everything_the_deploy_of(SOME_EARLIER_REVISION, SOME_FILE),
                    _a_record_of(SOME_REVISION, [FileRead(
                        path=SOME_OTHER_FILE, status=SOME_STATUS, patch=THE_FUNCTION_CHANGED)],
                        lists_every_file=True)],
                deploys_reading=ChannelReading.READ,
                flags_reading=ChannelReading.READ)
        ) \
        .when(
            lambda: (getattr(trigger_of(evidence, WATCHED_THROUGHOUT), "carried_by", None),
                     why_no_trigger(evidence, WATCHED_THROUGHOUT))
        ) \
        .then(
            the_answer_was(("P2", None))
        )


@pytest.mark.unit
def test_two_deploys_that_changed_the_function_blamed_are_both_named() -> None:
    Scenario() \
        .given(
            evidence := an_evidence_bundle(
                candidates=[a_candidate("dont care", subject=f"{SOME_OTHER_FILE}:{SOME_FUNCTION}",
                                        tested=True, result=Verdict.CONFIRMED)],
                changes=[_a_deploy_of(revision, at="2026-09-02T11:58:00Z")
                         for revision in (SOME_EARLIER_REVISION, SOME_REVISION)],
                deployment_changes=[
                    _a_record_of(revision, [FileRead(
                        path=SOME_OTHER_FILE, status=SOME_STATUS, patch=THE_FUNCTION_CHANGED)])
                    for revision in (SOME_EARLIER_REVISION, SOME_REVISION)],
                deploys_reading=ChannelReading.READ,
                flags_reading=ChannelReading.READ)
        ) \
        .when(
            lambda: getattr(why_no_trigger(evidence, WATCHED_THROUGHOUT), "deploys", None)
        ) \
        .then(
            the_answer_was(["P1", "P2"])
        )


@pytest.mark.unit
def test_a_setting_named_with_its_file_moving_in_another_file_carries_nothing() -> None:
    # The file is part of the name: the same key moving in another file is
    # another setting.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(
                candidates=[a_candidate("dont care",
                                        subject="deploy/scrape.yaml:ports.metrics.portName",
                                        from_state="metrics", to_state="http-metrics",
                                        tested=True, result=Verdict.CONFIRMED)],
                changes=[_a_deploy_of(SOME_REVISION, at="2026-09-02T11:58:00Z")],
                deployment_changes=[_what_the_deploy_of(SOME_REVISION, [
                    "@@ -1,4 +1,4 @@",
                    " ports:",
                    "   metrics:",
                    "-    portName: metrics",
                    "+    portName: http-metrics"])])
        ) \
        .when(
            lambda: getattr(trigger_of(evidence, WATCHED_THROUGHOUT), "carried_by", None)
        ) \
        .then(
            the_answer_was(None)
        )


@pytest.mark.unit
def test_a_file_s_setting_with_no_states_is_carried_by_the_deploy_that_changed_it() -> None:
    # The investigation names a key with its file and says no states: what
    # carried it is the deploy whose part of the diff about that file changes
    # the key itself.
    the_deploy = "2026-09-02T11:58:00Z"

    Scenario() \
        .given(
            evidence := an_evidence_bundle(
                candidates=[a_candidate("dont care",
                                        subject="deploy/values-production.yaml:"
                                                "ports.metrics.portName")],
                changes=[_a_deploy_of(SOME_REVISION, at=the_deploy, actor="kuki")],
                deployment_changes=[_what_the_deploy_of(SOME_REVISION, [
                    "@@ -1,4 +1,4 @@",
                    " ports:",
                    "   metrics:",
                    "-    portName: metrics",
                    "+    portName: http-metrics"])])
        ) \
        .when(
            lambda: trigger_of(evidence, WATCHED_THROUGHOUT)
        ) \
        .then(
            the_answer_was(Trigger(subject="deploy/values-production.yaml:ports.metrics.portName",
                                   from_state=None,
                                   to_state=None,
                                   changed_at=parse_iso(the_deploy),
                                   actor="kuki",
                                   suspected=True,
                                   carried_by="P1"))
        )


@pytest.mark.unit
def test_a_file_s_setting_with_no_states_is_not_carried_by_another_change_to_it() -> None:
    # The key is the setting, not the file it lives in: a deploy that changed
    # the file and left the key alone did not carry it.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(
                candidates=[a_candidate("dont care",
                                        subject="deploy/values-production.yaml:"
                                                "ports.metrics.portName")],
                changes=[_a_deploy_of(SOME_REVISION, at="2026-09-02T11:58:00Z")],
                deployment_changes=[_what_the_deploy_of(SOME_REVISION, [
                    "@@ -1,5 +1,5 @@",
                    "-replicas: 2",
                    "+replicas: 3",
                    " ports:",
                    "   metrics:",
                    "     portName: metrics"])])
        ) \
        .when(
            lambda: trigger_of(evidence, WATCHED_THROUGHOUT)
        ) \
        .then(
            the_answer_was(None)
        )


@pytest.mark.unit
def test_a_comment_naming_a_file_s_setting_does_not_carry_it() -> None:
    # A comment that names the key is not the key's line: a deploy that added
    # one and left the setting alone did not carry it.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(
                candidates=[a_candidate("dont care",
                                        subject="deploy/values-production.yaml:"
                                                "ports.metrics.portName")],
                changes=[_a_deploy_of(SOME_REVISION, at="2026-09-02T11:58:00Z")],
                deployment_changes=[_what_the_deploy_of(SOME_REVISION, [
                    "@@ -1,4 +1,5 @@",
                    " ports:",
                    "   metrics:",
                    "+    # portName must match the scrape",
                    "     portName: metrics"])])
        ) \
        .when(
            lambda: trigger_of(evidence, WATCHED_THROUGHOUT)
        ) \
        .then(
            the_answer_was(None)
        )


@pytest.mark.unit
def test_a_comment_moving_between_a_setting_s_states_does_not_carry_it() -> None:
    # A comment can spell a setting and its states without being it: a deploy
    # that rewrote the comment and left the value moved nothing.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(
                candidates=[a_candidate("dont care", subject="categoriser.model",
                                        from_state="v1", to_state="v2",
                                        tested=True, result=Verdict.CONFIRMED)],
                changes=[_a_deploy_of(SOME_REVISION, at="2026-09-02T11:58:00Z")],
                deployment_changes=[_what_the_deploy_of(SOME_REVISION, [
                    " categoriser:",
                    "-  # model: v1 until the catalogue grows",
                    "+  # model: v2 once the catalogue grows",
                    "   model: v1"])])
        ) \
        .when(
            lambda: getattr(trigger_of(evidence, WATCHED_THROUGHOUT), "carried_by", None)
        ) \
        .then(
            the_answer_was(None)
        )


@pytest.mark.unit
def test_a_value_followed_by_a_comment_is_carried_by_the_deploy_that_moved_it() -> None:
    # A comment after the value is no part of it: the key still goes from the
    # one state to the other.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(
                candidates=[a_candidate("dont care", subject="metrics port name",
                                        from_state="metrics", to_state="http-metrics")],
                changes=[_a_deploy_of(SOME_REVISION, at="2026-09-02T11:58:00Z")],
                deployment_changes=[_what_the_deploy_of(SOME_REVISION, [
                    "@@ -1,3 +1,3 @@ ports:",
                    "   metrics:",
                    "-    portName: metrics  # what the scrape selects",
                    "+    portName: http-metrics  # the platform's convention"])])
        ) \
        .when(
            lambda: getattr(trigger_of(evidence, WATCHED_THROUGHOUT), "carried_by", None)
        ) \
        .then(
            the_answer_was("P1")
        )


@pytest.mark.unit
def test_a_comment_naming_a_setting_in_words_does_not_hide_its_value_moving() -> None:
    # A comment that happens to spell the investigation's own words for the
    # setting is not a line naming the setting, so the value is still read.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(
                candidates=[a_candidate("dont care", subject="metrics port name",
                                        from_state="metrics", to_state="http-metrics")],
                changes=[_a_deploy_of(SOME_REVISION, at="2026-09-02T11:58:00Z")],
                deployment_changes=[_what_the_deploy_of(SOME_REVISION, [
                    "@@ -1,3 +1,4 @@ ports:",
                    "   metrics:",
                    "+    # the metrics port name follows the platform's convention",
                    "-    portName: metrics",
                    "+    portName: http-metrics"])])
        ) \
        .when(
            lambda: getattr(trigger_of(evidence, WATCHED_THROUGHOUT), "carried_by", None)
        ) \
        .then(
            the_answer_was("P1")
        )


@pytest.mark.unit
@pytest.mark.parametrize(("from_state", "to_state", "changed"), [
    ("6379", "6380", [" cache:", "-  port: 6379", "+  port: 6380"]),
    (None, None, [" cache:", "-  port: 6379", "+  port: 6380"])],
    ids=["with-its-states", "with-no-states"])
def test_a_file_s_setting_set_off_by_a_space_is_carried_by_the_deploy_that_moved_it(
        from_state: str | None, to_state: str | None, changed: list[str]) -> None:
    # The investigation sets the file before the key with a space between them
    # rather than a colon: the file is still the file the diff names, and the
    # rest is the key in it.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(
                candidates=[a_candidate("dont care",
                                        subject="deploy/values-production.yaml cache.port",
                                        from_state=from_state, to_state=to_state)],
                changes=[_a_deploy_of(SOME_REVISION, at="2026-09-02T11:58:00Z")],
                deployment_changes=[_what_the_deploy_of(SOME_REVISION,
                                                        ["@@ -1,3 +1,3 @@", *changed])])
        ) \
        .when(
            lambda: getattr(trigger_of(evidence, WATCHED_THROUGHOUT), "carried_by", None)
        ) \
        .then(
            the_answer_was("P1")
        )


@pytest.mark.unit
@pytest.mark.parametrize("subject", ["deploy/scrape.yaml ports.metrics.portName",
                                     "deploy/scrape.yaml portName",
                                     "deploy/scrape.yaml metrics port",
                                     "deploy/scrape.yaml"],
                         ids=["a-dotted-key", "a-last-name", "words", "the-file-alone"])
def test_a_setting_in_another_file_carries_nothing(subject: str) -> None:
    # The file is part of the name however it is set off from the key - by a
    # space too, where no diff read names it - and named alone it is the whole
    # of it: the same value moving in another file is another setting, though
    # that file's key shares the words of the one named.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(
                candidates=[a_candidate("dont care", subject=subject,
                                        from_state="metrics", to_state="http-metrics",
                                        tested=True, result=Verdict.CONFIRMED)],
                changes=[_a_deploy_of(SOME_REVISION, at="2026-09-02T11:58:00Z")],
                deployment_changes=[_what_the_deploy_of(SOME_REVISION, [
                    "@@ -1,4 +1,4 @@",
                    " ports:",
                    "   metrics:",
                    "-    portName: metrics",
                    "+    portName: http-metrics"])])
        ) \
        .when(
            lambda: getattr(trigger_of(evidence, WATCHED_THROUGHOUT), "carried_by", None)
        ) \
        .then(
            the_answer_was(None)
        )


@pytest.mark.unit
def test_a_file_named_with_states_is_carried_by_the_deploy_moving_one_key_between_them() -> None:
    # The investigation names the file alone and the two states: the setting is
    # the one key in that file's part of the diff going from the one to the
    # other.
    the_deploy = "2026-09-02T11:58:00Z"

    Scenario() \
        .given(
            evidence := an_evidence_bundle(
                candidates=[a_candidate("dont care", subject="deploy/values-production.yaml",
                                        from_state="metrics", to_state="http-metrics")],
                changes=[_a_deploy_of(SOME_REVISION, at=the_deploy, actor="kuki")],
                deployment_changes=[_what_the_deploy_of(SOME_REVISION, [
                    "@@ -1,7 +1,7 @@ ports:",
                    "   web:",
                    "-    portName: web",
                    "+    portName: http",
                    "   metrics:",
                    "-    portName: metrics",
                    "+    portName: http-metrics"])])
        ) \
        .when(
            lambda: trigger_of(evidence, WATCHED_THROUGHOUT)
        ) \
        .then(
            the_answer_was(Trigger(subject="deploy/values-production.yaml",
                                   from_state="metrics",
                                   to_state="http-metrics",
                                   changed_at=parse_iso(the_deploy),
                                   actor="kuki",
                                   suspected=True,
                                   carried_by="P1"))
        )


@pytest.mark.unit
def test_a_file_named_with_states_two_of_its_keys_moved_between_carries_nothing() -> None:
    # Two keys in the file going between the same two states, and the diff
    # cannot say which of them the investigation meant.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(
                candidates=[a_candidate("dont care", subject="deploy/values-production.yaml",
                                        from_state="metrics", to_state="http-metrics",
                                        tested=True, result=Verdict.CONFIRMED)],
                changes=[_a_deploy_of(SOME_REVISION, at="2026-09-02T11:58:00Z")],
                deployment_changes=[_what_the_deploy_of(SOME_REVISION, [
                    "@@ -1,7 +1,7 @@",
                    " ports:",
                    "   metrics:",
                    "-    portName: metrics",
                    "+    portName: http-metrics",
                    " scrape:",
                    "-  selects: metrics",
                    "+  selects: http-metrics"])])
        ) \
        .when(
            lambda: getattr(trigger_of(evidence, WATCHED_THROUGHOUT), "carried_by", None)
        ) \
        .then(
            the_answer_was(None)
        )


@pytest.mark.unit
def test_a_suspect_naming_a_file_is_carried_by_the_deploy_that_changed_it() -> None:
    # The investigation blames a file, not a setting in it, and says no states:
    # the file is what the diff names a deploy as changing. That deploy, made by
    # the onset, is the change - dated and credited as it is, and suspected.
    the_deploy = "2026-09-02T11:58:00Z"

    Scenario() \
        .given(
            evidence := an_evidence_bundle(
                candidates=[a_candidate("dont care", subject="deploy/values-production.yaml")],
                changes=[_a_deploy_of(SOME_REVISION, at=the_deploy, actor="kuki")],
                deployment_changes=[_what_the_deploy_of(SOME_REVISION, [
                    "@@ -1,1 +1,1 @@ ports:",
                    "-  portName: metrics",
                    "+  portName: http-metrics"])])
        ) \
        .when(
            lambda: trigger_of(evidence, WATCHED_THROUGHOUT)
        ) \
        .then(
            the_answer_was(Trigger(subject="deploy/values-production.yaml",
                                   from_state=None,
                                   to_state=None,
                                   changed_at=parse_iso(the_deploy),
                                   actor="kuki",
                                   suspected=True,
                                   carried_by="P1"))
        )


@pytest.mark.unit
@pytest.mark.parametrize("sentence", [
    None,
    f"It went back: {SOME_REVISION} is in the history of {SOME_EARLIER_REVISION}, so it "
    f"brought nothing {SOME_EARLIER_REVISION} did not have, and took away what "
    f"{SOME_EARLIER_REVISION} had changed since {SOME_REVISION}:"
], ids=["brought", "taken-away"])
def test_a_suspect_naming_a_file_named_alone_is_carried_by_the_deploy_that_named_it(
        sentence: str | None) -> None:
    # Where its patch did not fit what one answer carries, the read tier names
    # the file and shows nothing inside it. The name is what says the deploy
    # touched it, on whichever side of the comparison it was named.
    the_deploy = "2026-09-02T11:58:00Z"
    some_actor = "kuki"
    # The deploy is the only change read, so it is the first.
    its_place = 1

    Scenario() \
        .given(
            evidence := an_evidence_bundle(
                candidates=[a_candidate("dont care", subject=SOME_FILE)],
                changes=[_a_deploy_of(SOME_REVISION, at=the_deploy, actor=some_actor)],
                deployment_changes=[_a_record_of(
                    SOME_REVISION, [FileRead(path=SOME_FILE, status=SOME_STATUS)], sentence)])
        ) \
        .when(
            lambda: trigger_of(evidence, WATCHED_THROUGHOUT)
        ) \
        .then(
            the_answer_was(Trigger(subject=SOME_FILE,
                                   from_state=None,
                                   to_state=None,
                                   changed_at=parse_iso(the_deploy),
                                   actor=some_actor,
                                   suspected=True,
                                   carried_by=label_of(PRODUCTION_CHANGE_PREFIX, its_place)))
        )


@pytest.mark.unit
def test_a_file_named_only_inside_a_deploys_patch_was_not_changed_by_it() -> None:
    # A comment pointing at another file names it without changing it: only
    # the line the diff names a changed file on says the deploy changed it.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(
                candidates=[a_candidate("dont care", subject="deploy/scrape.yaml")],
                changes=[_a_deploy_of(SOME_REVISION, at="2026-09-02T11:58:00Z")],
                deployment_changes=[_what_the_deploy_of(SOME_REVISION, [
                    "@@ -1,1 +1,2 @@ ports:",
                    "+# selected by deploy/scrape.yaml",
                    "   portName: metrics"])])
        ) \
        .when(
            lambda: trigger_of(evidence, WATCHED_THROUGHOUT)
        ) \
        .then(
            the_answer_was(None)
        )


@pytest.mark.unit
def test_a_trigger_established_leaves_nothing_to_say_why_there_is_none() -> None:
    Scenario() \
        .given(
            evidence := an_evidence_bundle(
                candidates=[a_candidate("dont care", subject=SOME_FLAG,
                                        from_state="off", to_state="on",
                                        tested=True, result=Verdict.CONFIRMED)],
                changes=[_a_change_to(SOME_FLAG, at="2026-09-02T11:58:00Z")])
        ) \
        .when(
            lambda: why_no_trigger(evidence, WATCHED_THROUGHOUT)
        ) \
        .then(
            the_answer_was(None)
        )


@pytest.mark.unit
def test_nothing_confirmed_leaves_nothing_to_say_why_there_is_no_trigger() -> None:
    # The document's own "No trigger was established." is true there, and
    # says it.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(
                candidates=[a_candidate("dont care", subject="some-dependency",
                                        tested=True, result=Verdict.REFUTED)])
        ) \
        .when(
            lambda: why_no_trigger(evidence, WATCHED_THROUGHOUT)
        ) \
        .then(
            the_answer_was(None)
        )


@pytest.mark.unit
def test_a_file_two_deploys_changed_by_the_onset_names_both() -> None:
    # Which of two set it off is not something a diff can say, so neither is
    # the trigger - but both are tied to the cause, and "none is" would be
    # false. One at the onset's own minute counts as by then. Each named by
    # its place among every change read, as the page looks it up - a flag
    # toggle before them included.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(
                onset_at=ONSET,
                candidates=[a_candidate("dont care", subject=SOME_FILE,
                                        tested=True, result=Verdict.CONFIRMED)],
                changes=[_a_change_to("some-other-flag",
                                      at=to_iso(ONSET - timedelta(minutes=20))),
                         _a_deploy_of(SOME_EARLIER_REVISION,
                                      at=to_iso(ONSET - timedelta(minutes=10))),
                         _a_deploy_of(SOME_REVISION, at=to_iso(ONSET))],
                deployment_changes=[_what_the_deploy_of(SOME_EARLIER_REVISION, _A_CHANGE),
                                    _what_the_deploy_of(SOME_REVISION, _A_CHANGE)],
                deploys_reading=ChannelReading.READ,
                flags_reading=ChannelReading.READ)
        ) \
        .when(
            lambda: why_no_trigger(evidence, WATCHED_THROUGHOUT)
        ) \
        .then(
            the_answer_was(NoTrigger(why=WhyNoTrigger.CARRIED_BY_SEVERAL_BY_THE_ONSET,
                                     candidate="C1",
                                     subject=SOME_FILE,
                                     deploys=["P2", "P3"]))
        )


@pytest.mark.unit
def test_a_file_two_deploys_changed_with_no_onset_names_both_and_no_moment() -> None:
    # With no onset, every deploy that changed it counts, and there is no
    # moment to say they changed it by.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(
                onset_at=None,
                candidates=[a_candidate("dont care", subject=SOME_FILE,
                                        tested=True, result=Verdict.CONFIRMED)],
                changes=[_a_deploy_of(SOME_EARLIER_REVISION, at="2026-09-02T11:50:00Z"),
                         _a_deploy_of(SOME_REVISION, at="2026-09-02T11:58:00Z")],
                deployment_changes=[_what_the_deploy_of(SOME_EARLIER_REVISION, _A_CHANGE),
                                    _what_the_deploy_of(SOME_REVISION, _A_CHANGE)],
                deploys_reading=ChannelReading.READ,
                flags_reading=ChannelReading.READ)
        ) \
        .when(
            lambda: why_no_trigger(evidence, WATCHED_THROUGHOUT)
        ) \
        .then(
            the_answer_was(NoTrigger(why=WhyNoTrigger.CARRIED_BY_SEVERAL,
                                     candidate="C1",
                                     subject=SOME_FILE,
                                     deploys=["P1", "P2"]))
        )


@pytest.mark.unit
@pytest.mark.parametrize("minutes_from_the_onset", [-1, 4], ids=[
    "by-the-onset", "after-the-metrics-stopped"])
@pytest.mark.parametrize("some_earlier_deploys", [0, 1], ids=[
    "alone", "after-an-earlier-one-to-the-same-file"])
def test_the_deploy_whose_rollback_was_confirmed_is_the_one_that_set_it_off(
        minutes_from_the_onset: int, some_earlier_deploys: int) -> None:
    # The service came back as it was taken away, which no diff and no minute says so
    # well: metrics that a deploy stopped are dated from their last reading, before it.
    Scenario() \
        .given(
            the_deploy := to_iso(ONSET + timedelta(minutes=minutes_from_the_onset)),
            evidence := an_evidence_bundle(
                onset_at=ONSET,
                candidates=[a_candidate("dont care", subject=SOME_FILE, tested=True,
                                        result=Verdict.CONFIRMED, took_away=SOME_REVISION)],
                changes=[*[_a_deploy_of(SOME_EARLIER_REVISION,
                                        at=to_iso(ONSET - timedelta(days=1)))]
                         * some_earlier_deploys,
                         _a_deploy_of(SOME_REVISION, at=the_deploy)],
                deployment_changes=[_what_the_deploy_of(SOME_EARLIER_REVISION, _A_CHANGE),
                                    _what_the_deploy_of(SOME_REVISION, _A_CHANGE)])
        ) \
        .when(
            lambda: (getattr(trigger_of(evidence, WATCHED_THROUGHOUT), "changed_at", None),
                     getattr(trigger_of(evidence, WATCHED_THROUGHOUT), "carried_by", None),
                     why_no_trigger(evidence, WATCHED_THROUGHOUT))
        ) \
        .then(
            the_answer_was((parse_iso(the_deploy), f"P{some_earlier_deploys + 1}", None))
        )


@pytest.mark.unit
def test_of_two_deploys_a_cause_names_the_one_rolled_back_set_it_off() -> None:
    Scenario() \
        .given(
            the_deploy := to_iso(ONSET + timedelta(minutes=4)),
            evidence := an_evidence_bundle(
                onset_at=ONSET,
                candidates=[a_candidate("dont care", subject=SOME_REVISION, tested=True,
                                        result=Verdict.CONFIRMED, took_away=SOME_REVISION)],
                changes=[_a_deploy_of(SOME_REVISION, at=to_iso(ONSET - timedelta(days=2))),
                         _a_deploy_of(SOME_EARLIER_REVISION,
                                      at=to_iso(ONSET - timedelta(days=1))),
                         _a_deploy_of(SOME_REVISION, at=the_deploy)])
        ) \
        .when(
            lambda: (getattr(trigger_of(evidence, WATCHED_THROUGHOUT), "changed_at", None),
                     getattr(trigger_of(evidence, WATCHED_THROUGHOUT), "dated_by", None))
        ) \
        .then(
            the_answer_was((parse_iso(the_deploy), "P3"))
        )


@pytest.mark.unit
def test_a_rollback_never_confirmed_says_nothing_of_which_deploy_set_it_off() -> None:
    Scenario() \
        .given(
            evidence := an_evidence_bundle(
                onset_at=ONSET,
                candidates=[a_candidate("dont care", subject=SOME_FILE,
                                        took_away=SOME_REVISION)],
                changes=[_a_deploy_of(SOME_REVISION, at=to_iso(ONSET + timedelta(minutes=4)))],
                deployment_changes=[_what_the_deploy_of(SOME_REVISION, _A_CHANGE)])
        ) \
        .when(
            lambda: trigger_of(evidence, WATCHED_THROUGHOUT)
        ) \
        .then(
            the_answer_was(None)
        )


@pytest.mark.unit
@pytest.mark.parametrize(("result", "suspected"), [(Verdict.CONFIRMED, False), (None, True)],
                         ids=["confirmed", "never-tested"])
def test_where_the_metrics_stopped_the_one_deploy_that_changed_it_set_it_off_whenever_made(
        result: Verdict | None, *, suspected: bool) -> None:
    # Their last reading is before the deploy that stopped them, so its being made later
    # says nothing against it.
    Scenario() \
        .given(
            the_deploy := to_iso(ONSET + timedelta(minutes=4)),
            evidence := an_evidence_bundle(
                onset_at=ONSET,
                candidates=[a_candidate("dont care", subject=SOME_FILE,
                                        tested=result is not None, result=result)],
                changes=[_a_deploy_of(SOME_REVISION, at=the_deploy)],
                deployment_changes=[_what_the_deploy_of(SOME_REVISION, _A_CHANGE)])
        ) \
        .when(
            lambda: [(trigger.changed_at, trigger.carried_by, trigger.suspected)
                     for trigger in [trigger_of(evidence, THE_METRICS_STOPPED)]
                     if trigger is not None]
        ) \
        .then(
            the_answer_was([(parse_iso(the_deploy), "P1", suspected)])
        )


@pytest.mark.unit
@pytest.mark.parametrize("result", [Verdict.CONFIRMED, None], ids=["confirmed", "never-tested"])
def test_where_the_metrics_stopped_a_deploy_before_and_one_after_set_nothing_off(
        result: Verdict | None) -> None:
    # Either could have stopped them, and the earlier is not it for being earlier.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(
                onset_at=ONSET,
                candidates=[a_candidate("dont care", subject=SOME_FILE,
                                        tested=result is not None, result=result)],
                changes=[_a_deploy_of(SOME_EARLIER_REVISION,
                                      at=to_iso(ONSET - timedelta(days=1))),
                         _a_deploy_of(SOME_REVISION, at=to_iso(ONSET + timedelta(minutes=4)))],
                deployment_changes=[_what_the_deploy_of(SOME_EARLIER_REVISION, _A_CHANGE),
                                    _what_the_deploy_of(SOME_REVISION, _A_CHANGE)])
        ) \
        .when(
            lambda: trigger_of(evidence, THE_METRICS_STOPPED)
        ) \
        .then(
            the_answer_was(None)
        )


@pytest.mark.unit
def test_where_the_metrics_stopped_both_deploys_are_named_and_no_moment() -> None:
    # Said to have changed it by the onset, the later of the two would be misdated.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(
                onset_at=ONSET,
                candidates=[a_candidate("dont care", subject=SOME_FILE,
                                        tested=True, result=Verdict.CONFIRMED)],
                changes=[_a_deploy_of(SOME_EARLIER_REVISION,
                                      at=to_iso(ONSET - timedelta(days=1))),
                         _a_deploy_of(SOME_REVISION, at=to_iso(ONSET + timedelta(minutes=4)))],
                deployment_changes=[_what_the_deploy_of(SOME_EARLIER_REVISION, _A_CHANGE),
                                    _what_the_deploy_of(SOME_REVISION, _A_CHANGE)],
                deploys_reading=ChannelReading.READ,
                flags_reading=ChannelReading.READ)
        ) \
        .when(
            lambda: why_no_trigger(evidence, THE_METRICS_STOPPED)
        ) \
        .then(
            the_answer_was(NoTrigger(why=WhyNoTrigger.CARRIED_BY_SEVERAL,
                                     candidate="C1",
                                     subject=SOME_FILE,
                                     deploys=["P1", "P2"]))
        )


@pytest.mark.unit
@pytest.mark.parametrize(("revisions_read", "carried_by"), [
    ([SOME_REVISION, SOME_EARLIER_REVISION], "P1"), ([SOME_EARLIER_REVISION], None)
], ids=["both-read", "only-the-later-read"])
def test_where_the_metrics_stopped_a_deploy_made_since_the_alert_set_nothing_off(
        revisions_read: list[str], carried_by: str | None) -> None:
    # A person who fixes it deploys too, and changes the same file back. Argus did nothing.
    Scenario() \
        .given(
            the_alert := ONSET + timedelta(minutes=5),
            evidence := an_evidence_bundle(
                onset_at=ONSET,
                alerted_at=the_alert,
                candidates=[a_candidate("dont care", subject=SOME_FILE)],
                actions=[],
                changes=[_a_deploy_of(SOME_REVISION, at=to_iso(the_alert - timedelta(minutes=1))),
                         _a_deploy_of(SOME_EARLIER_REVISION,
                                      at=to_iso(the_alert + timedelta(minutes=10)))],
                deployment_changes=[_what_the_deploy_of(revision, _A_CHANGE)
                                    for revision in revisions_read])
        ) \
        .when(
            lambda: getattr(trigger_of(evidence, THE_METRICS_STOPPED), "carried_by", None)
        ) \
        .then(
            the_answer_was(carried_by)
        )


@pytest.mark.unit
def test_where_the_metrics_stopped_a_flag_switched_since_is_still_not_what_did_it() -> None:
    Scenario() \
        .given(
            the_switch := to_iso(ONSET - timedelta(minutes=2)),
            evidence := an_evidence_bundle(
                onset_at=ONSET,
                candidates=[a_candidate("dont care", subject=SOME_FLAG)],
                changes=[_a_change_to(SOME_FLAG, at=the_switch),
                         _a_change_to(SOME_FLAG, at=to_iso(ONSET + timedelta(minutes=4)))])
        ) \
        .when(
            lambda: getattr(trigger_of(evidence, THE_METRICS_STOPPED), "changed_at", None)
        ) \
        .then(
            the_answer_was(parse_iso(the_switch))
        )


@pytest.mark.unit
def test_a_file_changed_only_after_the_onset_names_the_deploys_that_changed_it() -> None:
    # A change made after the incident began did not begin it - but it is
    # tied to the cause, and the reader is owed which one it was.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(
                onset_at=ONSET,
                candidates=[a_candidate("dont care", subject=SOME_FILE,
                                        tested=True, result=Verdict.CONFIRMED)],
                changes=[_a_deploy_of(SOME_REVISION, at=to_iso(ONSET + timedelta(minutes=5)))],
                deployment_changes=[_what_the_deploy_of(SOME_REVISION, _A_CHANGE)],
                deploys_reading=ChannelReading.READ,
                flags_reading=ChannelReading.READ)
        ) \
        .when(
            lambda: why_no_trigger(evidence, WATCHED_THROUGHOUT)
        ) \
        .then(
            the_answer_was(NoTrigger(why=WhyNoTrigger.CARRIED_AFTER_THE_ONSET,
                                     candidate="C1",
                                     subject=SOME_FILE,
                                     deploys=["P1"]))
        )


@pytest.mark.unit
def test_a_cause_in_another_service_names_the_service_whose_deploys_went_unread() -> None:
    # Only the alerting service's deploys are read: "no change was tied to it"
    # would say Argus looked at the dependency's, and it never did.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(
                service="io-shop",
                candidates=[a_candidate("dont care", subject=SOME_DEPENDENCY,
                                        failure_mode="internal-dependency-failure",
                                        faulting_service=SOME_DEPENDENCY,
                                        tested=True, result=Verdict.CONFIRMED)],
                deploys_reading=ChannelReading.READ,
                flags_reading=ChannelReading.READ)
        ) \
        .when(
            lambda: why_no_trigger(evidence, WATCHED_THROUGHOUT)
        ) \
        .then(
            the_answer_was(NoTrigger(why=WhyNoTrigger.ANOTHER_SERVICE_S_DEPLOYS_UNREAD,
                                     candidate="C1",
                                     service=SOME_DEPENDENCY))
        )


@pytest.mark.unit
def test_another_service_is_named_by_the_service_that_failed_not_by_what_the_cause_names() -> None:
    # A cause naming a setting inside the dependency would otherwise be said
    # to have deploys.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(
                service="io-shop",
                candidates=[a_candidate("dont care", subject="pricing.timeoutMs",
                                        failure_mode="internal-dependency-failure",
                                        faulting_service=SOME_DEPENDENCY,
                                        tested=True, result=Verdict.CONFIRMED)],
                deploys_reading=ChannelReading.READ,
                flags_reading=ChannelReading.READ)
        ) \
        .when(
            lambda: getattr(why_no_trigger(evidence, WATCHED_THROUGHOUT), "service", None)
        ) \
        .then(
            the_answer_was(SOME_DEPENDENCY)
        )


@pytest.mark.unit
def test_a_cause_in_another_service_naming_nothing_specific_is_still_that_service_s() -> None:
    # It names a service, if nothing in it: "names nothing specific" would be
    # false of it.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(
                service="io-shop",
                candidates=[a_candidate("dont care", subject=None,
                                        failure_mode="internal-dependency-failure",
                                        faulting_service=SOME_DEPENDENCY,
                                        tested=True, result=Verdict.CONFIRMED)],
                deploys_reading=ChannelReading.READ,
                flags_reading=ChannelReading.READ)
        ) \
        .when(
            lambda: getattr(why_no_trigger(evidence, WATCHED_THROUGHOUT), "why", None)
        ) \
        .then(
            the_answer_was(WhyNoTrigger.ANOTHER_SERVICE_S_DEPLOYS_UNREAD)
        )


@pytest.mark.unit
def test_a_cause_in_another_service_two_deploys_read_changed_names_both() -> None:
    # The deploys read that changed it are facts about what was read, which
    # "whose deploys Argus did not read" says nothing of.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(
                onset_at=ONSET,
                service="io-shop",
                candidates=[a_candidate("dont care", subject=SOME_FILE,
                                        failure_mode="internal-dependency-failure",
                                        faulting_service=SOME_DEPENDENCY,
                                        tested=True, result=Verdict.CONFIRMED)],
                changes=[_a_deploy_of(SOME_EARLIER_REVISION,
                                      at=to_iso(ONSET - timedelta(minutes=10))),
                         _a_deploy_of(SOME_REVISION, at=to_iso(ONSET - timedelta(minutes=2)))],
                deployment_changes=[_what_the_deploy_of(SOME_EARLIER_REVISION, _A_CHANGE),
                                    _what_the_deploy_of(SOME_REVISION, _A_CHANGE)],
                deploys_reading=ChannelReading.READ,
                flags_reading=ChannelReading.READ)
        ) \
        .when(
            lambda: getattr(why_no_trigger(evidence, WATCHED_THROUGHOUT), "why", None)
        ) \
        .then(
            the_answer_was(WhyNoTrigger.CARRIED_BY_SEVERAL_BY_THE_ONSET)
        )


@pytest.mark.unit
def test_a_cause_that_names_nothing_specific_says_so() -> None:
    Scenario() \
        .given(
            evidence := an_evidence_bundle(
                candidates=[a_candidate("dont care", subject=None,
                                        tested=True, result=Verdict.CONFIRMED)],
                deploys_reading=ChannelReading.READ,
                flags_reading=ChannelReading.READ)
        ) \
        .when(
            lambda: why_no_trigger(evidence, WATCHED_THROUGHOUT)
        ) \
        .then(
            the_answer_was(NoTrigger(why=WhyNoTrigger.NAMES_NOTHING_SPECIFIC,
                                     candidate="C1"))
        )


@pytest.mark.unit
def test_a_cause_whose_deploys_nobody_asked_for_says_what_went_unread() -> None:
    # Which channels went unread, and how, the document already carries: the
    # sentence reads them from there.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(
                candidates=[a_candidate("dont care", subject=SOME_FLAG,
                                        tested=True, result=Verdict.CONFIRMED)],
                deploys_reading=ChannelReading.NOT_ASKED,
                flags_reading=ChannelReading.READ)
        ) \
        .when(
            lambda: why_no_trigger(evidence, WATCHED_THROUGHOUT)
        ) \
        .then(
            the_answer_was(NoTrigger(why=WhyNoTrigger.CHANGES_UNREAD, candidate="C1"))
        )


@pytest.mark.unit
def test_a_file_whose_deploys_nobody_asked_for_is_not_said_to_have_none_in_a_window() -> None:
    # No window was read, so "found no deploys in the window it read" would be
    # false: what went unread is said first.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(
                candidates=[a_candidate("dont care", subject=SOME_FILE,
                                        tested=True, result=Verdict.CONFIRMED)],
                changes=[],
                deploys_reading=ChannelReading.NOT_ASKED,
                flags_reading=ChannelReading.READ)
        ) \
        .when(
            lambda: why_no_trigger(evidence, WATCHED_THROUGHOUT)
        ) \
        .then(
            the_answer_was(NoTrigger(why=WhyNoTrigger.CHANGES_UNREAD, candidate="C1"))
        )


@pytest.mark.unit
def test_a_file_whose_deploys_went_unanswered_is_not_said_to_have_none_in_a_window() -> None:
    # Asked for and never answered is no window read either.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(
                candidates=[a_candidate("dont care", subject=SOME_FILE,
                                        tested=True, result=Verdict.CONFIRMED)],
                changes=[],
                deploys_reading=ChannelReading.UNANSWERED,
                flags_reading=ChannelReading.READ)
        ) \
        .when(
            lambda: why_no_trigger(evidence, WATCHED_THROUGHOUT)
        ) \
        .then(
            the_answer_was(NoTrigger(why=WhyNoTrigger.CHANGES_UNREAD, candidate="C1"))
        )


@pytest.mark.unit
def test_a_cause_whose_flag_history_went_unanswered_says_so() -> None:
    Scenario() \
        .given(
            evidence := an_evidence_bundle(
                candidates=[a_candidate("dont care", subject=SOME_FLAG,
                                        tested=True, result=Verdict.CONFIRMED)],
                deploys_reading=ChannelReading.READ,
                flags_reading=ChannelReading.UNANSWERED)
        ) \
        .when(
            lambda: why_no_trigger(evidence, WATCHED_THROUGHOUT)
        ) \
        .then(
            the_answer_was(NoTrigger(why=WhyNoTrigger.CHANGES_UNREAD, candidate="C1"))
        )


@pytest.mark.unit
def test_a_flag_history_read_only_since_argus_acted_was_read() -> None:
    # The history was read; what came back was only what changed once Argus
    # acted. Not a channel left unread.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(
                candidates=[a_candidate("dont care", subject=SOME_FLAG,
                                        tested=True, result=Verdict.CONFIRMED)],
                deploys_reading=ChannelReading.READ,
                flags_reading=ChannelReading.ONLY_SINCE_ARGUS_ACTED)
        ) \
        .when(
            lambda: getattr(why_no_trigger(evidence, WATCHED_THROUGHOUT), "why", None)
        ) \
        .then(
            the_answer_was(WhyNoTrigger.NOT_TIED)
        )


@pytest.mark.unit
def test_a_cause_blaming_the_service_itself_says_it_names_no_change_to_it() -> None:
    # A deploy of the service is read but never tied to it: its reference is a
    # revision, never the service's name.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(
                service="io-shop",
                candidates=[a_candidate("dont care", subject="io-shop",
                                        tested=True, result=Verdict.CONFIRMED)],
                changes=[_a_deploy_of(SOME_REVISION, at="2026-09-02T11:58:00Z")],
                deploys_reading=ChannelReading.READ,
                flags_reading=ChannelReading.READ)
        ) \
        .when(
            lambda: why_no_trigger(evidence, WATCHED_THROUGHOUT)
        ) \
        .then(
            the_answer_was(NoTrigger(why=WhyNoTrigger.THE_SERVICE_ITSELF,
                                     candidate="C1",
                                     service="io-shop"))
        )


@pytest.mark.unit
def test_a_file_no_deploy_read_in_full_changed_says_none_did() -> None:
    Scenario() \
        .given(
            evidence := an_evidence_bundle(
                candidates=[a_candidate("dont care", subject=SOME_FILE,
                                        tested=True, result=Verdict.CONFIRMED)],
                changes=[_a_deploy_of(SOME_REVISION, at="2026-09-02T11:58:00Z")],
                deployment_changes=[_everything_the_deploy_of(SOME_REVISION, SOME_OTHER_FILE)],
                deploys_reading=ChannelReading.READ,
                flags_reading=ChannelReading.READ)
        ) \
        .when(
            lambda: why_no_trigger(evidence, WATCHED_THROUGHOUT)
        ) \
        .then(
            the_answer_was(NoTrigger(why=WhyNoTrigger.NO_DEPLOY_READ_CHANGED_IT,
                                     candidate="C1",
                                     subject=SOME_FILE))
        )


@pytest.mark.unit
@pytest.mark.parametrize("unread", [[], [SOME_THIRD_REVISION]],
                         ids=["every-deploy-read-in-full", "one-not-read-in-full"])
def test_a_function_whose_file_changed_and_that_nothing_placed_is_said_to_be_untied(
        unread: list[str]) -> None:
    # A method far below its `def`, which neither the hunk nor its header shows. "None of
    # the deploys changed it" can be false of it, and so can "none read in full did".
    Scenario() \
        .given(
            evidence := an_evidence_bundle(
                candidates=[a_candidate("dont care", subject=f"{SOME_OTHER_FILE}:{SOME_FUNCTION}",
                                        tested=True, result=Verdict.CONFIRMED)],
                changes=[_a_deploy_of(revision, at="2026-09-02T11:58:00Z")
                         for revision in (SOME_REVISION, *unread)],
                deployment_changes=[_a_record_of(SOME_REVISION, [FileRead(
                    path=SOME_OTHER_FILE, status=SOME_STATUS, patch=A_METHOD_CHANGED)],
                    lists_every_file=True)],
                deploys_reading=ChannelReading.READ,
                flags_reading=ChannelReading.READ)
        ) \
        .when(
            lambda: why_no_trigger(evidence, WATCHED_THROUGHOUT)
        ) \
        .then(
            the_answer_was(NoTrigger(why=WhyNoTrigger.NOT_TIED,
                                     candidate="C1",
                                     subject=f"{SOME_OTHER_FILE}:{SOME_FUNCTION}"))
        )


@pytest.mark.unit
def test_a_function_whose_file_only_a_deploy_not_read_in_full_changed_names_that_deploy() -> None:
    # What the deploy read in full says of the file is true: it did not change it.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(
                candidates=[a_candidate("dont care", subject=f"{SOME_OTHER_FILE}:{SOME_FUNCTION}",
                                        tested=True, result=Verdict.CONFIRMED)],
                changes=[_a_deploy_of(SOME_EARLIER_REVISION, at="2026-09-02T11:50:00Z"),
                         _a_deploy_of(SOME_REVISION, at="2026-09-02T11:58:00Z")],
                deployment_changes=[
                    _everything_the_deploy_of(SOME_EARLIER_REVISION, SOME_FILE),
                    _a_record_of(SOME_REVISION, [FileRead(
                        path=SOME_OTHER_FILE, status=SOME_STATUS, patch=A_METHOD_CHANGED)])],
                deploys_reading=ChannelReading.READ,
                flags_reading=ChannelReading.READ)
        ) \
        .when(
            lambda: why_no_trigger(evidence, WATCHED_THROUGHOUT)
        ) \
        .then(
            the_answer_was(NoTrigger(why=WhyNoTrigger.NOT_EVERY_DEPLOY_READ_IN_FULL,
                                     candidate="C1",
                                     subject=f"{SOME_OTHER_FILE}:{SOME_FUNCTION}",
                                     deploys=["P2"]))
        )


@pytest.mark.unit
def test_a_file_with_no_deploys_read_says_none_came_back() -> None:
    # "None of the deploys Argus read" is true of none, and says nothing.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(
                candidates=[a_candidate("dont care", subject=SOME_FILE,
                                        tested=True, result=Verdict.CONFIRMED)],
                changes=[],
                deploys_reading=ChannelReading.READ,
                flags_reading=ChannelReading.READ)
        ) \
        .when(
            lambda: why_no_trigger(evidence, WATCHED_THROUGHOUT)
        ) \
        .then(
            the_answer_was(NoTrigger(why=WhyNoTrigger.NO_DEPLOYS_READ, candidate="C1"))
        )


@pytest.mark.unit
def test_a_file_a_deploy_was_not_read_in_full_for_names_that_deploy() -> None:
    # Lines that do not list every file say nothing of a file they leave out,
    # and a deploy whose changes were never asked for says nothing at all.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(
                candidates=[a_candidate("dont care", subject=SOME_FILE,
                                        tested=True, result=Verdict.CONFIRMED)],
                changes=[_a_deploy_of(SOME_EARLIER_REVISION, at="2026-09-02T11:40:00Z"),
                         _a_deploy_of(SOME_REVISION, at="2026-09-02T11:50:00Z"),
                         _a_deploy_of(SOME_THIRD_REVISION, at="2026-09-02T11:58:00Z")],
                deployment_changes=[
                    _everything_the_deploy_of(SOME_EARLIER_REVISION, SOME_OTHER_FILE),
                    _a_record_of(SOME_REVISION,
                                 [FileRead(path=SOME_OTHER_FILE, status=SOME_STATUS)])],
                deploys_reading=ChannelReading.READ,
                flags_reading=ChannelReading.READ)
        ) \
        .when(
            lambda: why_no_trigger(evidence, WATCHED_THROUGHOUT)
        ) \
        .then(
            the_answer_was(NoTrigger(why=WhyNoTrigger.NOT_EVERY_DEPLOY_READ_IN_FULL,
                                     candidate="C1",
                                     subject=SOME_FILE,
                                     deploys=["P2", "P3"]))
        )


@pytest.mark.unit
def test_a_file_no_deploy_was_read_in_full_for_names_each() -> None:
    Scenario() \
        .given(
            evidence := an_evidence_bundle(
                candidates=[a_candidate("dont care", subject=SOME_FILE,
                                        tested=True, result=Verdict.CONFIRMED)],
                changes=[_a_deploy_of(SOME_REVISION, at="2026-09-02T11:58:00Z")],
                deploys_reading=ChannelReading.READ,
                flags_reading=ChannelReading.READ)
        ) \
        .when(
            lambda: why_no_trigger(evidence, WATCHED_THROUGHOUT)
        ) \
        .then(
            the_answer_was(NoTrigger(why=WhyNoTrigger.NO_DEPLOY_READ_IN_FULL,
                                     candidate="C1",
                                     deploys=["P1"]))
        )


@pytest.mark.unit
@pytest.mark.parametrize("subject", [SOME_FLAG, "ports.metrics.portName"])
def test_any_other_cause_could_not_be_tied_to_a_change_read(subject: str) -> None:
    # A flag no change read names, or a key named with no file - whose changes
    # are never looked for in a diff. Either way Argus tied nothing to it.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(
                candidates=[a_candidate("dont care", subject=subject,
                                        tested=True, result=Verdict.CONFIRMED)],
                changes=[_a_change_to("some-other-flag", at="2026-09-02T11:58:00Z")],
                deploys_reading=ChannelReading.READ,
                flags_reading=ChannelReading.READ)
        ) \
        .when(
            lambda: why_no_trigger(evidence, WATCHED_THROUGHOUT)
        ) \
        .then(
            the_answer_was(NoTrigger(why=WhyNoTrigger.NOT_TIED,
                                     candidate="C1",
                                     subject=subject))
        )


@pytest.mark.unit
def test_the_cause_without_a_trigger_is_named_by_its_own_label() -> None:
    # The first confirmed, under the label the Hypotheses table shows it by.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(
                candidates=[a_candidate("dont care", subject=SOME_FLAG,
                                        tested=True, result=Verdict.REFUTED),
                            a_candidate("dont care", subject=None,
                                        tested=True, result=Verdict.CONFIRMED)],
                deploys_reading=ChannelReading.READ,
                flags_reading=ChannelReading.READ)
        ) \
        .when(
            lambda: getattr(why_no_trigger(evidence, WATCHED_THROUGHOUT), "candidate", None)
        ) \
        .then(
            the_answer_was("C2")
        )


@pytest.mark.unit
def test_resolution_lists_each_action_as_argus_took_it() -> None:
    # In the order taken, with what each came to and whether it still stands -
    # one sentence, because the reader of this table wants both at once.
    some_moment = STARTED_AT + timedelta(minutes=2)

    Scenario() \
        .given(
            evidence := an_evidence_bundle(actions=[
                an_action("revert-feature-flag on monthly-spend-feature",
                          verdict=Verdict.CONFIRMED, standing="still in place",
                          has_a_way_back=True, taken_at=some_moment)
            ])
        ) \
        .when(
            lambda: resolution_of(evidence)
        ) \
        .then(
            the_answer_was([an_action_step(
                at=some_moment,
                action="revert-feature-flag on monthly-spend-feature",
                by="Argus",
                has_a_way_back=True,
                outcome="confirmed, still in place",
                came_to="confirmed",
                standing="still in place",
                label="M1"
            )])
        )


@pytest.mark.unit
@pytest.mark.parametrize("left_behind_known", [True, False], ids=["known", "not-known"])
def test_resolution_says_whether_what_each_action_left_is_known(
        *, left_behind_known: bool) -> None:
    # What the page's Kind column is read from: an action nobody can account
    # for is not one with nothing to put back.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(actions=[
                an_action("Did not roll back the deployment of io-shop",
                          verdict=Verdict.ESCALATED,
                          standing="not known whether anything was changed",
                          has_a_way_back=False, left_behind_known=left_behind_known)
            ])
        ) \
        .when(
            lambda: [step.left_behind_known for step in resolution_of(evidence)]
        ) \
        .then(
            the_answer_was([left_behind_known])
        )


@pytest.mark.unit
def test_resolution_lists_a_refusal_to_act_in_its_place_among_the_actions() -> None:
    # Declining an action is how an incident ended as much as taking one is -
    # the one rollback that would answer it undoing a change made on purpose.
    # Said and dated as the timeline's line says it, and under no label:
    # nothing was done, so no prose cites it as an action. And which refusal it
    # was, which is what the review reads to say whose the next step is. What
    # each came to and whether it stands, apart as well as together - a refusal
    # stands as nothing.
    the_refusal = STARTED_AT + timedelta(minutes=1)
    the_action = STARTED_AT + timedelta(minutes=2)

    Scenario() \
        .given(
            evidence := an_evidence_bundle(
                timeline=[a_timeline_entry("Refused to act - some reason", at=the_refusal)],
                actions=[an_action("dont care", verdict=Verdict.CONFIRMED,
                                   standing="still in place", has_a_way_back=True,
                                   taken_at=the_action)]
            ).model_copy(update={"refusals": [
                RefusalRecord(line=0, refusal=Refusal.WOULD_UNDO_A_MEANT_CHANGE)]})
        ) \
        .when(
            lambda: [(step.at, step.action, step.has_a_way_back, step.outcome, step.came_to,
                      step.standing, step.label, step.refused)
                     for step in resolution_of(evidence)]
        ) \
        .then(
            the_answer_was([
                (the_refusal, "Refused to act - some reason", False, "not taken", "not taken",
                 None, None, Refusal.WOULD_UNDO_A_MEANT_CHANGE),
                (the_action, "dont care", True, "confirmed, still in place", "confirmed",
                 "still in place", "M1", None)
            ])
        )


# A claim refused because another incident's change to the same thing is in
# progress or may still be in place, as the timeline's line says it: the
# refusal's own sentence, then whose the other change is.
SOME_OTHER_INCIDENT_SHORT = "7b3d5f1e"
THE_OPEN_SUBJECT_S_LINE = (
    f"Refused to act - {why_it_was_refused(Refusal.SUBJECT_ALREADY_OPEN)} - incident "
    f"{SOME_OTHER_INCIDENT_SHORT}'s"
)


@pytest.mark.unit
def test_resolution_lists_a_claim_refused_for_an_open_subject_as_a_declined_step() -> None:
    # Declined at the claim rather than at the gate, and still a step the
    # incident ended by: listed in its place, said as its own line says it -
    # whose the other change is - and not taken, standing as nothing. Which
    # refusal it was is what the review reads.
    the_refusal = STARTED_AT + timedelta(minutes=1)

    Scenario() \
        .given(
            evidence := an_evidence_bundle(
                timeline=[a_timeline_entry(THE_OPEN_SUBJECT_S_LINE, at=the_refusal)],
                actions=[]
            ).model_copy(update={"refusals": [
                RefusalRecord(line=0, refusal=Refusal.SUBJECT_ALREADY_OPEN)]})
        ) \
        .when(
            lambda: [(step.at, step.action, step.has_a_way_back, step.outcome, step.came_to,
                      step.standing, step.label, step.refused)
                     for step in resolution_of(evidence)]
        ) \
        .then(
            the_answer_was([
                (the_refusal, THE_OPEN_SUBJECT_S_LINE, False, "not taken", "not taken",
                 None, None, Refusal.SUBJECT_ALREADY_OPEN)
            ])
        )


@pytest.mark.unit
def test_an_action_no_verdict_was_reached_on_says_so() -> None:
    Scenario() \
        .given(
            evidence := an_evidence_bundle(actions=[
                an_action("dont care", verdict=None, standing="put back when it did not help")
            ])
        ) \
        .when(
            lambda: [step.outcome for step in resolution_of(evidence)]
        ) \
        .then(
            the_answer_was(["no verdict recorded, put back when it did not help"])
        )


@pytest.mark.unit
def test_an_action_a_person_s_ending_stopped_was_not_judged() -> None:
    # Nothing was measured, so nothing was judged - and "withdrawn" said a
    # person withdrew an incident they may have resolved.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(actions=[
                an_action("dont care", verdict=Verdict.STOPPED, standing="still in place")
            ])
        ) \
        .when(
            lambda: [step.outcome for step in resolution_of(evidence)]
        ) \
        .then(
            the_answer_was(["not judged, still in place"])
        )


@pytest.mark.unit
def test_an_action_a_person_s_ending_stopped_before_it_was_done_was_not_taken() -> None:
    # A person ended the incident between the walk choosing the action and
    # taking it. Nothing was judged because nothing was done - "not judged"
    # would say a test was begun.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(actions=[
                an_action("dont care", verdict=Verdict.STOPPED,
                          standing="nothing was changed").model_copy(
                    update={"progress": ActionProgress.NOT_PERFORMED})
            ])
        ) \
        .when(
            lambda: [step.outcome for step in resolution_of(evidence)]
        ) \
        .then(
            the_answer_was(["not taken, nothing was changed"])
        )


@pytest.mark.unit
def test_an_action_never_performed_keeps_the_verdict_it_came_back_with() -> None:
    # Why it was not done is the verdict's to say - a platform that did not
    # answer is a different finding from a person's ending.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(actions=[
                an_action("dont care", verdict=Verdict.PLATFORM_UNREACHABLE,
                          standing="nothing was changed").model_copy(
                    update={"progress": ActionProgress.NOT_PERFORMED})
            ])
        ) \
        .when(
            lambda: [step.outcome for step in resolution_of(evidence)]
        ) \
        .then(
            the_answer_was(["platform-unreachable, nothing was changed"])
        )


@pytest.mark.unit
def test_an_action_that_left_automatic_sync_off_is_marked_as_having_done_so() -> None:
    # Argus stops the platform syncing an application from its repository to
    # act on it, and leaves it stopped while the change stands - so nothing
    # merged reaches the service until somebody turns it back on. Marked on the
    # row of the action that did it and on no other, and apart from what the
    # action came to: the outcome is cited wherever the action is, and said
    # there the sync is said in every place that cites it.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(actions=[
                an_action("rolled back io-shop", verdict=Verdict.CONFIRMED,
                          standing="still in place", paused_sync_of="io-shop"),
                an_action("scaled io-shop out", verdict=Verdict.REFUTED,
                          standing="put back when it did not help")
            ])
        ) \
        .when(
            lambda: [(step.outcome, step.sync_left_off) for step in resolution_of(evidence)]
        ) \
        .then(
            the_answer_was([("confirmed, still in place", True),
                            ("refuted, put back when it did not help", False)])
        )


@pytest.mark.unit
def test_each_action_is_labelled_as_the_prompt_named_it() -> None:
    # The model cites an action in its prose as M1, M2; the row carries the
    # same label, so the page can point the prose at it.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(actions=[
                an_action("dont care", verdict=Verdict.REFUTED),
                an_action("dont care either", verdict=Verdict.CONFIRMED)
            ])
        ) \
        .when(
            lambda: [step.label for step in resolution_of(evidence)]
        ) \
        .then(
            the_answer_was(["M1", "M2"])
        )


@pytest.mark.unit
def test_every_candidate_is_listed_with_what_became_of_it() -> None:
    # Including the one nobody tried: an investigation that ran out of options
    # and one that was right first time differ in what was left on the list.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(candidates=[
                a_candidate("a flag change", tested=True, result=Verdict.CONFIRMED,
                            confidence=0.8),
                a_candidate("a bad deployment", confidence=0.1)
            ])
        ) \
        .when(
            lambda: hypotheses_of(evidence)
        ) \
        .then(
            the_answer_was([
                a_hypothesis_weighed(summary="a flag change", confidence=0.8,
                                     result="confirmed",
                                     became=WhatBecame(verdict=Verdict.CONFIRMED), label="C1"),
                a_hypothesis_weighed(summary="a bad deployment", confidence=0.1,
                                     result="never tried",
                                     became=WhatBecame(no_verdict=NoVerdict.NEVER_TRIED),
                                     label="C2")
            ])
        )


@pytest.mark.unit
def test_a_candidate_never_tried_says_why_where_its_row_recorded_it() -> None:
    # The gate writes on the row why it held the test back, and "never tried"
    # alone dropped it - so the table, and the brief that says it in the same
    # words, left a reader to guess whether the investigation ran out or Argus
    # declined.
    some_reason = "some reason the gate held its test back"

    Scenario() \
        .given(
            evidence := an_evidence_bundle(candidates=[
                a_candidate("dont care", result=some_reason)])
        ) \
        .when(
            lambda: [hypothesis.result for hypothesis in hypotheses_of(evidence)]
        ) \
        .then(
            the_answer_was([f"never tried: {some_reason}"])
        )


@pytest.mark.unit
def test_a_candidate_acted_on_and_never_judged_was_tried_not_judged() -> None:
    # A person ended the incident while the service was watched, so the row was
    # left untested - nothing was measured. The action was its test all the
    # same, and "never tried" said no test was begun.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(candidates=[
                a_candidate("dont care").model_copy(update={
                    "progress": ActionProgress.PERFORMED, "verdict_recorded": True})])
        ) \
        .when(
            lambda: [hypothesis.result for hypothesis in hypotheses_of(evidence)]
        ) \
        .then(
            the_answer_was(["tried, not judged"])
        )


@pytest.mark.unit
def test_a_candidate_acted_on_with_no_verdict_on_file_was_tried_with_none_recorded() -> None:
    # The worker died with the change made: before the wait judged it, or
    # before it wrote down what the wait judged - and the row cannot say which.
    # "Not judged" would claim the first.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(candidates=[
                a_candidate("dont care").model_copy(update={
                    "progress": ActionProgress.PERFORMED, "verdict_recorded": False})])
        ) \
        .when(
            lambda: [hypothesis.result for hypothesis in hypotheses_of(evidence)]
        ) \
        .then(
            the_answer_was(["tried, no verdict recorded"])
        )


@pytest.mark.unit
@pytest.mark.parametrize("progress", [ActionProgress.CLAIMED, ActionProgress.UNKNOWN],
                         ids=["claimed", "unknown"])
def test_a_candidate_whose_action_nobody_can_account_for_is_not_known_to_be_tried(
        progress: ActionProgress) -> None:
    # The claim never said more. The change may have been made, so "never
    # tried" would tell a reader the service was left alone when nobody knows.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(candidates=[
                a_candidate("dont care").model_copy(update={"progress": progress})])
        ) \
        .when(
            lambda: [hypothesis.result for hypothesis in hypotheses_of(evidence)]
        ) \
        .then(
            the_answer_was(["not known whether tried"])
        )


@pytest.mark.unit
def test_a_candidate_whose_attempt_ended_before_its_action_says_its_action_was_not_taken() -> None:
    # A platform that never answered, an action with nowhere left to go: a row
    # is written, and nothing was done - so the cause was not tried. Said as
    # its action not taken rather than never tried, which beside the action's
    # own row about this cause reads as no attempt at all.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(candidates=[
                a_candidate("dont care").model_copy(update={
                    "progress": ActionProgress.NOT_PERFORMED, "verdict_recorded": True})])
        ) \
        .when(
            lambda: [hypothesis.result for hypothesis in hypotheses_of(evidence)]
        ) \
        .then(
            the_answer_was(["action not taken"])
        )


@pytest.mark.unit
def test_an_action_says_the_candidate_it_was_for_under_that_candidate_s_label() -> None:
    # The label the candidate's row goes by, so the resolution can point at it:
    # nothing else says which cause an action answered, and a reader left to
    # guess takes it for the leading candidate's.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(actions=[
                an_action("Rolled back the deployment of io-shop").model_copy(
                    update={"candidate": 3}),
                an_action("dont care")])
        ) \
        .when(
            lambda: [step.candidate for step in resolution_of(evidence)]
        ) \
        .then(
            the_answer_was(["C3", None])
        )


@pytest.mark.unit
def test_each_candidate_is_labelled_as_the_prompt_named_it() -> None:
    # The model cites a candidate in its prose as C1, C2; the row carries the
    # same label, so the page can point the prose at it.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(candidates=[
                a_candidate("dont care"),
                a_candidate("dont care either")
            ])
        ) \
        .when(
            lambda: [hypothesis.label for hypothesis in hypotheses_of(evidence)]
        ) \
        .then(
            the_answer_was(["C1", "C2"])
        )


@pytest.mark.unit
def test_candidates_blaming_the_same_move_are_one_row_under_each_label() -> None:
    # Two readings of one change are one cause, and listed twice they read as
    # two the investigation weighed. The row goes by the best-ranked one's
    # words and by every label, so a line citing either still lands on it; what
    # became of it is what became of the one tested. Each keeps its own words,
    # mode and confidence, and the row says whose test decided it: shown as the
    # row's own, one candidate's figures read as another's.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(candidates=[
                a_candidate("the model was upgraded", subject="categoriser.model",
                            from_state="v1", to_state="v2", confidence=0.8,
                            failure_mode="output-quality-degradation"),
                a_candidate("an alternative reading", subject="categoriser.model",
                            from_state="v1", to_state="v2", confidence=0.3,
                            failure_mode="config-induced-failure",
                            tested=True, result=Verdict.CONFIRMED),
                a_candidate("a bad deploy", confidence=0.1)])
        ) \
        .when(
            lambda: hypotheses_of(evidence)
        ) \
        .then(
            the_answer_was([
                a_hypothesis_weighed(
                    summary="the model was upgraded", confidence=0.8, result="confirmed",
                    became=WhatBecame(verdict=Verdict.CONFIRMED),
                    label="C1", also=["C2"],
                    members=[CandidateConsidered(label="C1", summary="the model was upgraded",
                                                 confidence=0.8,
                                                 failure_mode="output-quality-degradation"),
                             CandidateConsidered(label="C2", summary="an alternative reading",
                                                 confidence=0.3,
                                                 failure_mode="config-induced-failure")],
                    decided_by="C2"),
                a_hypothesis_weighed(summary="a bad deploy", confidence=0.1,
                                     result="never tried",
                                     became=WhatBecame(no_verdict=NoVerdict.NEVER_TRIED),
                                     label="C3")
            ])
        )


@pytest.mark.unit
def test_candidates_blaming_the_same_move_judged_alike_are_one_row() -> None:
    # Tested twice to the same verdict, what became of each is what became of
    # the one row, and nothing is hidden by showing it once.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(candidates=[
                a_candidate("dont care", subject="categoriser.model", from_state="v1",
                            to_state="v2", tested=True, result=Verdict.REFUTED),
                a_candidate("dont care either", subject="categoriser.model", from_state="v1",
                            to_state="v2", tested=True, result=Verdict.REFUTED)])
        ) \
        .when(
            lambda: [(hypothesis.label, hypothesis.also, hypothesis.result)
                     for hypothesis in hypotheses_of(evidence)]
        ) \
        .then(
            the_answer_was([("C1", ["C2"], "refuted")])
        )


@pytest.mark.unit
def test_candidates_blaming_one_flag_s_move_are_one_row_whatever_case_its_states_are_in() -> None:
    # The model words a flag's states afresh each round, as "off" in one and
    # "OFF" in another. They are one state, so the candidates are one cause.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(candidates=[
                a_candidate("dont care", subject=SOME_FLAG, from_state="off", to_state="on"),
                a_candidate("dont care either", subject=SOME_FLAG, from_state="OFF",
                            to_state="ON")])
        ) \
        .when(
            lambda: [(hypothesis.label, hypothesis.also) for hypothesis in hypotheses_of(evidence)]
        ) \
        .then(
            the_answer_was([("C1", ["C2"])])
        )
    
    
@pytest.mark.unit
@pytest.mark.parametrize("candidates", [
    pytest.param([a_candidate("dont care", subject="categoriser.model", from_state="v1",
                              to_state="v2", tested=True, result=Verdict.REFUTED),
                  a_candidate("dont care either", subject="categoriser.model", from_state="v1",
                              to_state="v2", tested=True, result=Verdict.CONFIRMED)],
                 id="judged-apart"),
    pytest.param([a_candidate("dont care"), a_candidate("dont care either")],
                 id="naming-no-subject")
])
def test_candidates_not_known_to_be_one_cause_are_rows_of_their_own(
    candidates: list[CandidateRecord]
) -> None:
    # Tested to different verdicts, two candidates are not one cause in the
    # record, and one row would show one verdict and hide the other. Naming no
    # subject, nothing says what either blamed.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(candidates=candidates)
        ) \
        .when(
            lambda: [(hypothesis.label, hypothesis.also) for hypothesis in hypotheses_of(evidence)]
        ) \
        .then(
            the_answer_was([("C1", []), ("C2", [])])
        )


@pytest.mark.unit
def test_the_record_implies_its_action_items_and_numbers_them_first() -> None:
    # What brought recovery is done; the fix proposed and the action Argus
    # declined are open, and nobody owns them yet. An action that did not help
    # is in Resolution, and is not something left to do.
    some_fix = OpenedPullRequest(number=7,
                                 url="https://github.invalid/ohadraz/io-shop/pull/7",
                                 branch="argus/fix-abc")

    Scenario() \
        .given(
            evidence := an_evidence_bundle(
                actions=[an_action("revert-feature-flag on some-other-flag",
                                   verdict=Verdict.REFUTED),
                         an_action("revert-feature-flag on monthly-spend-feature",
                                   verdict=Verdict.CONFIRMED)],
                pull_request=some_fix,
                recommended_action="restarting io-shop"),
            the_service_back := STARTED_AT + timedelta(minutes=9)
        ) \
        .when(
            lambda: record_action_items_of(evidence, the_service_back)
        ) \
        .then(
            the_answer_was([
                ActionItem(number="AI-1",
                           text="revert-feature-flag on monthly-spend-feature",
                           type=ActionItemType.MITIGATE,
                           owner="Argus",
                           tracking=None,
                           status=ActionItemStatus.DONE),
                ActionItem(number="AI-2",
                           text="Review and merge the proposed fix",
                           type=ActionItemType.PREVENT,
                           owner=None,
                           tracking=some_fix.url,
                           status=ActionItemStatus.OPEN),
                ActionItem(number="AI-3",
                           text="restarting io-shop",
                           type=ActionItemType.MITIGATE,
                           owner=None,
                           tracking=None,
                           status=ActionItemStatus.OPEN)
            ])
        )


@pytest.mark.unit
def test_a_failure_in_somebody_elses_service_is_an_item_to_ask_whoever_runs_it() -> None:
    # Restoring the provider is what ends the incident, and nobody at the shop
    # can: the item names whom the register says to ask, which service and where
    # it lives, and asks why it failed too. Left to the model, a write-up whose
    # walk asked Code-Fix nothing lost the item altogether.
    some_provider = ServiceDependency(name="kuki-pay", purpose="dont care",
                                      host="api.kuki-pay.example", owner="Kuki Payments Ltd",
                                      ownership=Ownership.THIRD_PARTY)

    Scenario() \
        .given(
            evidence := an_evidence_bundle(actions=[]).model_copy(
                update={"whose_service_failed": some_provider})
        ) \
        .when(
            lambda: [(item.number, item.text, item.type, item.status)
                     for item in record_action_items_of(evidence, None)]
        ) \
        .then(
            the_answer_was([
                ("AI-1", f"Ask {some_provider.owner} to restore {some_provider.name} "
                         f"({some_provider.host}) and to say why it failed",
                 ActionItemType.MITIGATE, ActionItemStatus.OPEN)
            ])
        )


@pytest.mark.unit
def test_a_fix_written_and_not_kept_is_an_item_to_write_it_again_on_both_sides() -> None:
    # Code-Fix kept none of it, so there is nothing to review: what is left is
    # writing it again, the repository's half with the one outside. Left to the
    # model, write-ups asked for the outside half alone.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(
                actions=[an_action("rolled back io-shop", verdict=Verdict.CONFIRMED)],
                code_reading=a_code_reading(outcome=FixOutcome.NOT_OPENED)),
            the_service_back := STARTED_AT + timedelta(minutes=9)
        ) \
        .when(
            lambda: [(item.number, item.text, item.type, item.status)
                     for item in record_action_items_of(evidence, the_service_back)]
        ) \
        .then(
            the_answer_was([
                ("AI-1", "rolled back io-shop", ActionItemType.MITIGATE, ActionItemStatus.DONE),
                ("AI-2", "Write the fix again: its change to the repository and the change "
                         "outside the repository that Code-Fix's reading names, made together "
                         "- Code-Fix kept none of the fix it wrote",
                 ActionItemType.PREVENT, ActionItemStatus.OPEN)
            ])
        )


@pytest.mark.unit
@pytest.mark.parametrize(("branch", "item"), [
    ("argus/fix-abc", "Open a draft pull request from argus/fix-abc - Code-Fix wrote the "
                      "fix there and could not open one"),
    (None, "Write the fix again - Code-Fix wrote one and could not put it on a branch")
], ids=["left-on-a-branch", "on-no-branch"])
@pytest.mark.parametrize(("the_service_back", "kind"), [
    (STARTED_AT + timedelta(minutes=9), ActionItemType.PREVENT),
    (None, ActionItemType.MITIGATE)
], ids=["back", "never-back"])
def test_a_fix_written_and_not_proposed_is_an_item_to_propose_it(
        branch: str | None, item: str, the_service_back: datetime | None,
        kind: ActionItemType) -> None:
    # GitHub refused the pull request, and the fix Code-Fix wrote sat on its
    # branch with no item asking anyone to open it - the write-up's items lost
    # the fix to review. Where the branch failed too, nothing is left to open,
    # and the fix is written again. Typed as every fix item is: what prevents
    # the next incident once the service is back, and what mitigates this one
    # while it is not - the incident this was found on never recovered.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(
                actions=[an_action("rolled back io-shop", verdict=Verdict.CONFIRMED)],
                code_reading=a_code_reading(outcome=FixOutcome.NOT_POSSIBLE, unproposed=True,
                                            branch_written=branch))
        ) \
        .when(
            lambda: [(each.number, each.text, each.type)
                     for each in record_action_items_of(evidence, the_service_back)][1:]
        ) \
        .then(
            the_answer_was([
                ("AI-2", item, kind)
            ])
        )


@pytest.mark.unit
def test_automatic_sync_left_off_is_an_item_left_to_do_after_the_fix() -> None:
    # The resolution says sync was left off; this is somebody turning it back
    # on, without which nothing merged reaches the service. After the fix, since
    # the fix is what should arrive once it is on, and once per application
    # however many actions stopped it.
    some_fix = OpenedPullRequest(number=7,
                                 url="https://github.invalid/ohadraz/io-shop/pull/7",
                                 branch="argus/fix-abc")

    Scenario() \
        .given(
            evidence := an_evidence_bundle(
                actions=[an_action("scaled io-shop out", verdict=Verdict.CONFIRMED,
                                   standing="still in place", paused_sync_of="io-shop"),
                         an_action("rolled back io-shop", verdict=Verdict.CONFIRMED,
                                   standing="still in place", paused_sync_of="io-shop")],
                pull_request=some_fix),
            the_service_back := STARTED_AT + timedelta(minutes=9)
        ) \
        .when(
            lambda: [(item.number, item.text, item.type, item.status)
                     for item in record_action_items_of(evidence, the_service_back)]
        ) \
        .then(
            the_answer_was([
                ("AI-1", "scaled io-shop out", ActionItemType.MITIGATE, ActionItemStatus.DONE),
                ("AI-2", "rolled back io-shop", ActionItemType.MITIGATE, ActionItemStatus.DONE),
                ("AI-3", "Review and merge the proposed fix", ActionItemType.PREVENT,
                 ActionItemStatus.OPEN),
                ("AI-4", "Turn automatic sync of io-shop back on once its repository says "
                         "what should run - until then nothing merged reaches it, and turned "
                         "on sooner it puts back what the repository says, undoing what Argus "
                         "changed by hand", ActionItemType.MITIGATE, ActionItemStatus.OPEN)
            ])
        )


@pytest.mark.unit
def test_automatic_sync_that_may_be_off_is_an_item_to_see_whether_it_is() -> None:
    # Nobody can say whether the action stopped it, so the item sends somebody
    # to look before it asks for anything to be turned on. Once per application,
    # however many actions may have.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(actions=[
                an_action("dont care", may_have_paused_sync_of="io-shop"),
                an_action("dont care either", may_have_paused_sync_of="io-shop")
            ])
        ) \
        .when(
            lambda: [(item.number, item.text, item.type, item.status)
                     for item in record_action_items_of(evidence, None)]
        ) \
        .then(
            the_answer_was([
                ("AI-1", "See whether automatic sync of io-shop is off - Argus may have turned "
                         "it off, and nobody can say - and turn it back on once its repository "
                         "says what should run: until then nothing merged reaches it, and turned "
                         "on sooner it puts back what the repository says, undoing what Argus "
                         "changed by hand", ActionItemType.MITIGATE, ActionItemStatus.OPEN)
            ])
        )


@pytest.mark.unit
def test_sync_known_to_be_off_is_not_also_an_item_to_see_whether_it_is() -> None:
    # Two actions on one application, one known to have left its sync off and
    # one nobody can say of. Somebody is asked to turn it back on, and asking
    # them to find out first whether it is off would contradict that. Another
    # application's is still its own question.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(actions=[
                an_action("dont care", may_have_paused_sync_of="io-shop"),
                an_action("dont care either", paused_sync_of="io-shop"),
                an_action("nor this one", may_have_paused_sync_of="io-pricing")
            ])
        ) \
        .when(
            lambda: [(item.number, item.text.split(" - ")[0])
                     for item in record_action_items_of(evidence, None)]
        ) \
        .then(
            the_answer_was([
                ("AI-1", "Turn automatic sync of io-shop back on once its repository says what "
                         "should run"),
                ("AI-2", "See whether automatic sync of io-pricing is off")
            ])
        )


@pytest.mark.unit
@pytest.mark.parametrize(("actions", "back_to_normal_at", "left_standing"), [
    pytest.param([an_action("dont care", verdict=Verdict.REFUTED, put_back=True)],
                 None, True, id="put-back-with-nothing-ending-the-harm"),
    pytest.param([an_action("dont care", verdict=Verdict.REFUTED, put_back=True)],
                 STARTED_AT + timedelta(minutes=9), False, id="service-back"),
    pytest.param([an_action("dont care", verdict=Verdict.REFUTED, put_back=True),
                  an_action("dont care either", verdict=Verdict.CONFIRMED)],
                 None, False, id="another-action-helped"),
    pytest.param([an_action("dont care", verdict=Verdict.REFUTED,
                            standing="left as found when it did not help")],
                 None, False, id="nothing-put-back")
])
def test_a_change_put_back_leaves_the_harm_standing_only_while_nothing_ended_it(
        actions: list[ActionRecord], back_to_normal_at: datetime | None,
        *, left_standing: bool) -> None:
    # Put back, a change is as it was before the action, doing whatever harm it
    # did. With the service back, or another action confirmed, the harm is over;
    # left as found, nothing of Argus's was put back.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(actions=actions)
        ) \
        .when(
            lambda: a_put_back_left_the_harm(evidence, back_to_normal_at)
        ) \
        .then(
            the_answer_was(left_standing)
        )


@pytest.mark.unit
@pytest.mark.parametrize(("back_to_normal_at", "kind"), [
    (STARTED_AT + timedelta(minutes=9), ActionItemType.PREVENT),
    (None, ActionItemType.MITIGATE)
], ids=["measured-back", "never-measured-back"])
def test_the_fix_is_a_mitigation_until_the_metrics_show_the_service_back(
        back_to_normal_at: datetime | None, kind: ActionItemType) -> None:
    # Typed prevent whatever happened, the fix read as a safeguard for next
    # time on an incident it was the only way out of. Where the metrics show
    # the service back it prevents a recurrence; where they do not, merging it
    # is what ends the incident.
    some_fix = OpenedPullRequest(number=7,
                                 url="https://github.invalid/ohadraz/io-shop/pull/7",
                                 branch="argus/fix-abc")

    Scenario() \
        .given(
            evidence := an_evidence_bundle(pull_request=some_fix)
        ) \
        .when(
            lambda: [item.type for item in record_action_items_of(evidence, back_to_normal_at)
                     if item.tracking == some_fix.url]
        ) \
        .then(
            the_answer_was([kind])
        )


@pytest.mark.unit
def test_the_timeline_carries_its_four_markers_where_they_happened() -> None:
    # The onset and the recovery are properties of the metrics rather than
    # lines anybody said, so they arrive as rows of their own; so does the
    # alert, before the line about it, because the line is the reaction. The
    # mitigation was said - by the line that took the action - so its marker
    # is on that line.
    the_mitigation = STARTED_AT + timedelta(minutes=2)
    some_line_before = a_timeline_entry("received the alert", at=STARTED_AT)
    some_line_after = a_timeline_entry("turned the flag off", at=the_mitigation)

    Scenario() \
        .given(
            evidence := an_evidence_bundle(
                onset_at=ONSET,
                started_at=STARTED_AT,
                alert_title="HighErrorRate on io-shop",
                timeline=[some_line_before, some_line_after],
                actions=[an_action("revert-feature-flag on monthly-spend-feature",
                                   verdict=Verdict.CONFIRMED,
                                   taken_at=the_mitigation,
                                   line=1)]),
            measured := a_measured_incident(back_to_normal_at=RECOVERED_AT + timedelta(minutes=5))
        ) \
        .when(
            lambda: [(entry.at, entry.marker) for entry in timeline_of(evidence, measured)]
        ) \
        .then(
            the_answer_was([
                (ONSET, TimelineMarker.IMPACT_BEGINS),
                (STARTED_AT, TimelineMarker.DETECTED),
                (STARTED_AT, None),
                (the_mitigation, TimelineMarker.MITIGATION_APPLIED),
                (RECOVERED_AT + timedelta(minutes=5), TimelineMarker.IMPACT_ENDS)
            ])
        )


@pytest.mark.unit
def test_the_impact_ends_after_the_action_that_ended_it_at_the_same_moment() -> None:
    # A service back within the minute the action was taken in is back at the
    # action, so the end and the action share an instant. The end is what the
    # action brought about, not something it reacts to, so it follows the line
    # rather than leading it as the onset and the alert do.
    the_mitigation = STARTED_AT + timedelta(minutes=2)

    Scenario() \
        .given(
            evidence := an_evidence_bundle(
                onset_at=ONSET,
                started_at=STARTED_AT,
                timeline=[a_timeline_entry("dont care", at=STARTED_AT),
                          a_timeline_entry("dont care either", at=the_mitigation)],
                actions=[an_action("dont care", verdict=Verdict.CONFIRMED,
                                   taken_at=the_mitigation, line=1)]),
            measured := a_measured_incident(back_to_normal_at=the_mitigation)
        ) \
        .when(
            lambda: [entry.marker for entry in timeline_of(evidence, measured)]
        ) \
        .then(
            the_answer_was([
                TimelineMarker.IMPACT_BEGINS,
                TimelineMarker.DETECTED,
                None,
                TimelineMarker.MITIGATION_APPLIED,
                TimelineMarker.IMPACT_ENDS
            ])
        )


@pytest.mark.unit
def test_an_end_a_person_reported_is_marked_on_the_line_of_their_report() -> None:
    # A row of its own would say the service was back to normal - the metrics'
    # word for an end they never showed - and say the report a second time
    # beside the line that already says it, by whom and when.
    the_report = STARTED_AT + timedelta(minutes=3)
    some_person = "Some Person"

    Scenario() \
        .given(
            evidence := an_evidence_bundle(
                onset_at=ONSET,
                started_at=STARTED_AT,
                timeline=[a_timeline_entry("dont care", at=STARTED_AT),
                          a_timeline_entry("dont care either", at=the_report,
                                           outside_the_walk=True)],
                resolution=a_resolution(the_report, by=some_person, line=1)),
            measured := a_measured_incident(back_to_normal_at=the_report,
                                            reported_by=some_person)
        ) \
        .when(
            lambda: [(entry.marker, entry.label) for entry in timeline_of(evidence, measured)]
        ) \
        .then(
            the_answer_was([
                (TimelineMarker.IMPACT_BEGINS, None),
                (TimelineMarker.DETECTED, None),
                (None, "T1"),
                (TimelineMarker.IMPACT_ENDS, "XW1")
            ])
        )


@pytest.mark.unit
def test_an_end_a_person_reported_with_no_line_of_theirs_is_a_row_saying_their_report() -> None:
    # Where the account holds no line of the report, the end still has a row -
    # said as the report it was, by whom, never as back to normal.
    the_report = STARTED_AT + timedelta(minutes=3)
    the_person = "Some Person"

    Scenario() \
        .given(
            evidence := an_evidence_bundle(
                onset_at=ONSET,
                started_at=STARTED_AT,
                timeline=[a_timeline_entry("dont care", at=STARTED_AT)],
                resolution=a_resolution(the_report, by=the_person)),
            measured := a_measured_incident(back_to_normal_at=the_report,
                                            reported_by=the_person)
        ) \
        .when(
            lambda: [entry.text for entry in timeline_of(evidence, measured)
                     if entry.marker is TimelineMarker.IMPACT_ENDS]
        ) \
        .then(
            the_answer_was([f"{the_person} reported the incident resolved"])
        )


@pytest.mark.unit
def test_each_line_of_the_narration_is_labelled_as_the_prompt_named_it() -> None:
    # The model cites a line of the narration as T1, T2. The markers with rows
    # of their own are placed among those lines by code, were never shown to
    # the model, and so have no label - which is why the label is the line's
    # own, not its row's. A marker on a line keeps the line's label.
    the_mitigation = STARTED_AT + timedelta(minutes=2)

    Scenario() \
        .given(
            evidence := an_evidence_bundle(
                onset_at=ONSET,
                started_at=STARTED_AT,
                timeline=[a_timeline_entry("dont care", at=STARTED_AT),
                          a_timeline_entry("dont care either", at=the_mitigation)],
                actions=[an_action("dont care", verdict=Verdict.CONFIRMED,
                                   taken_at=the_mitigation, line=1)]),
            measured := a_measured_incident(back_to_normal_at=RECOVERED_AT + timedelta(minutes=5))
        ) \
        .when(
            lambda: [(entry.marker, entry.label) for entry in timeline_of(evidence, measured)]
        ) \
        .then(
            the_answer_was([
                (TimelineMarker.IMPACT_BEGINS, None),
                (TimelineMarker.DETECTED, None),
                (None, "T1"),
                (TimelineMarker.MITIGATION_APPLIED, "T2"),
                (TimelineMarker.IMPACT_ENDS, None)
            ])
        )


@pytest.mark.unit
def test_a_line_outside_the_walk_is_labelled_apart_from_the_walks_own() -> None:
    # A person's message lands among the walk's lines where timing puts it, so
    # numbered with them it renumbers every line after it. Numbered apart, a
    # walk's lines are T1, T2 however many people wrote, and wherever.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(
                started_at=STARTED_AT,
                timeline=[a_timeline_entry("dont care", at=STARTED_AT + timedelta(minutes=1)),
                          a_timeline_entry("dont care either",
                                           at=STARTED_AT + timedelta(minutes=2),
                                           outside_the_walk=True),
                          a_timeline_entry("dont care at all",
                                           at=STARTED_AT + timedelta(minutes=3))]),
            measured := a_measured_incident(back_to_normal_at=None)
        ) \
        .when(
            lambda: [entry.label for entry in timeline_of(evidence, measured)
                     if entry.marker is None]
        ) \
        .then(
            the_answer_was(["T1", "XW1", "T2"])
        )


@pytest.mark.unit
def test_a_line_that_formed_candidates_names_them_by_the_labels_their_rows_go_by() -> None:
    # Said in full, it repeats each candidate's paragraph, which the
    # hypotheses considered already show under the same label.
    some_line = a_timeline_entry(
        "Formed 2 candidate causes, best first: dont care; dont care either"
    ).model_copy(update={"candidates": [0, 1]})

    Scenario() \
        .given(
            evidence := an_evidence_bundle(onset_at=None, timeline=[some_line]),
            measured := a_measured_incident(back_to_normal_at=None)
        ) \
        .when(
            lambda: [entry.text for entry in timeline_of(evidence, measured)
                     if entry.marker is None]
        ) \
        .then(
            the_answer_was(["Formed 2 candidate causes, best first: C1, C2"])
        )


@pytest.mark.unit
def test_a_line_acting_for_a_candidate_names_it_by_the_label_its_row_goes_by() -> None:
    # In the narration's words, "candidate cause #3" beside a row, an action
    # and a resolution saying C3 reads as a second candidate.
    some_line = a_timeline_entry(
        "Did not roll back the deployment of io-shop for candidate cause #3 - ESCALATED"
    ).model_copy(update={"for_candidate": ForCandidate(place=2,
                                                       said_as="candidate cause #3")})

    Scenario() \
        .given(
            evidence := an_evidence_bundle(onset_at=None, timeline=[some_line]),
            measured := a_measured_incident(back_to_normal_at=None)
        ) \
        .when(
            lambda: [entry.text for entry in timeline_of(evidence, measured)
                     if entry.marker is None]
        ) \
        .then(
            the_answer_was(["Did not roll back the deployment of io-shop for C3 - ESCALATED"])
        )


@pytest.mark.unit
def test_a_refusal_in_the_resolution_names_its_candidate_as_the_timeline_does() -> None:
    # Said as the document's timeline says its line - by the candidate's
    # label - and not as the narration wrote it, which would give the one
    # candidate two names a section apart.
    some_line = a_timeline_entry(
        "Refused to act on candidate cause #3 - some reason"
    ).model_copy(update={"for_candidate": ForCandidate(place=2,
                                                       said_as="candidate cause #3")})

    Scenario() \
        .given(
            evidence := an_evidence_bundle(timeline=[some_line]).model_copy(update={
                "refusals": [RefusalRecord(line=0, refusal=Refusal.WOULD_UNDO_A_MEANT_CHANGE)]})
        ) \
        .when(
            lambda: [(step.action, step.candidate) for step in resolution_of(evidence)
                     if step.refused]
        ) \
        .then(
            the_answer_was([("Refused to act on C3 - some reason", "C3")])
        )


@pytest.mark.unit
def test_a_marker_whose_moment_is_unknown_is_left_out() -> None:
    # No onset, nothing that brought recovery, no recovery: only the alert is
    # known, and a marker placed anywhere else would be a moment invented.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(
                onset_at=None,
                timeline=[],
                actions=[an_action("dont care", verdict=Verdict.REFUTED)]),
            measured := a_measured_incident(back_to_normal_at=None)
        ) \
        .when(
            lambda: [entry.marker for entry in timeline_of(evidence, measured)]
        ) \
        .then(
            the_answer_was([TimelineMarker.DETECTED])
        )


@pytest.mark.unit
def test_the_mitigation_applied_marker_is_the_line_that_took_the_action() -> None:
    # The line already says what was done, by whom and when. A row of the
    # marker's own would say the same action twice, back to back.
    the_line = a_timeline_entry("Turned the flag off", who="Mitigator",
                                at=STARTED_AT + timedelta(minutes=2))

    Scenario() \
        .given(
            evidence := an_evidence_bundle(
                onset_at=None,
                timeline=[the_line],
                actions=[an_action("dont care", verdict=Verdict.CONFIRMED, line=0)]),
            measured := a_measured_incident(back_to_normal_at=None)
        ) \
        .when(
            lambda: [entry for entry in timeline_of(evidence, measured)
                     if entry.marker is TimelineMarker.MITIGATION_APPLIED]
        ) \
        .then(
            the_answer_was([the_line.model_copy(
                update={"marker": TimelineMarker.MITIGATION_APPLIED, "label": "T1"})])
        )


@pytest.mark.unit
def test_a_marked_line_keeps_its_place_among_lines_said_at_the_same_moment() -> None:
    # The agent is called in and takes the action in one breath, and under a
    # frozen clock the two lines share an instant. Marked, the action's line is
    # still the line after the one that called the agent in.
    the_mitigation = STARTED_AT + timedelta(minutes=2)

    Scenario() \
        .given(
            evidence := an_evidence_bundle(
                onset_at=None,
                timeline=[a_timeline_entry("Called in the Mitigator", at=the_mitigation),
                          a_timeline_entry("Turned the flag off", at=the_mitigation)],
                actions=[an_action("dont care", verdict=Verdict.CONFIRMED, line=1)]),
            measured := a_measured_incident(back_to_normal_at=None)
        ) \
        .when(
            lambda: [entry.text for entry in timeline_of(evidence, measured)
                     if entry.at == the_mitigation]
        ) \
        .then(
            the_answer_was(["Called in the Mitigator", "Turned the flag off"])
        )


@pytest.mark.unit
def test_a_mitigation_no_line_says_is_not_marked() -> None:
    # Without its line, the action's only moment is the row's claim, written
    # before the action was taken - a marker placed there would be a moment
    # invented.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(
                onset_at=None,
                timeline=[a_timeline_entry("dont care", at=STARTED_AT + timedelta(minutes=2))],
                actions=[an_action("dont care", verdict=Verdict.CONFIRMED, line=None)]),
            measured := a_measured_incident(back_to_normal_at=None)
        ) \
        .when(
            lambda: [entry.marker for entry in timeline_of(evidence, measured)
                     if entry.marker is not None]
        ) \
        .then(
            the_answer_was([TimelineMarker.DETECTED])
        )


@pytest.mark.unit
def test_the_detected_marker_names_the_alert() -> None:
    Scenario() \
        .given(
            evidence := an_evidence_bundle(onset_at=None, timeline=[],
                                           alert_title="HighErrorRate on io-shop"),
            measured := a_measured_incident(back_to_normal_at=None)
        ) \
        .when(
            lambda: timeline_of(evidence, measured)
        ) \
        .then(
            the_answer_was([a_timed_entry(at=STARTED_AT,
                                          who=None,
                                          text="HighErrorRate on io-shop fired",
                                          marker=TimelineMarker.DETECTED)])
        )


@pytest.mark.unit
def test_the_detected_marker_is_placed_when_the_alert_fired() -> None:
    some_firing = STARTED_AT - timedelta(minutes=2)

    Scenario() \
        .given(
            evidence := an_evidence_bundle(onset_at=None, timeline=[], started_at=STARTED_AT,
                                           alerted_at=some_firing),
            measured := a_measured_incident(back_to_normal_at=None)
        ) \
        .when(
            lambda: [(entry.at, entry.marker) for entry in timeline_of(evidence, measured)]
        ) \
        .then(
            the_answer_was([(some_firing, TimelineMarker.DETECTED)])
        )


@pytest.mark.unit
def test_the_onset_marker_says_the_incident_began_and_not_how() -> None:
    # The onset is a minute the metrics or the alert dated, whatever went wrong
    # in it. Said as the service failing, it is false of every incident whose
    # service kept answering and answered wrongly.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(onset_at=ONSET, timeline=[]),
            measured := a_measured_incident(back_to_normal_at=None)
        ) \
        .when(
            lambda: [entry.text for entry in timeline_of(evidence, measured)
                     if entry.marker is TimelineMarker.IMPACT_BEGINS]
        ) \
        .then(
            the_answer_was(["the incident began"])
        )


@pytest.mark.unit
def test_an_onset_the_metrics_stopped_at_is_marked_as_where_they_stopped() -> None:
    # Where the metrics carry no minute from the onset on, what the onset dates
    # is the metrics stopping. The service may have gone on serving as before,
    # and "impact begins" would say it was hurt from then.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(onset_at=ONSET, timeline=[]),
            measured := a_measured_incident(back_to_normal_at=None, metrics_stopped_at=ONSET)
        ) \
        .when(
            lambda: [(entry.at, entry.marker, entry.text) for entry in
                     timeline_of(evidence, measured)
                     if entry.marker is not TimelineMarker.DETECTED]
        ) \
        .then(
            the_answer_was([(ONSET, TimelineMarker.METRICS_STOP, "the metrics stopped")])
        )


@pytest.mark.unit
@pytest.mark.parametrize(("back_before_the_action", "said"), [
    (False, "the service was back to normal"),
    (True, "the service was back to normal, before the action credited with it")
], ids=["after-the-action", "before-the-action"])
def test_the_impact_ends_where_the_service_was_back_to_normal(
        *, back_before_the_action: bool, said: str) -> None:
    # The impact ends where the service was back inside the range it keeps when
    # nothing is wrong, not where it fell off the incident's level - and
    # "recovered" is Mitigation's word for that one. Back a whole minute before
    # the action credited with it, the action did not bring it back, and the
    # marker says so rather than leave the order to be noticed.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(onset_at=None, timeline=[]),
            measured := a_measured_incident(back_to_normal_at=RECOVERED_AT,
                                            back_before_the_action=back_before_the_action)
        ) \
        .when(
            lambda: [entry.text for entry in timeline_of(evidence, measured)
                     if entry.marker is TimelineMarker.IMPACT_ENDS]
        ) \
        .then(
            the_answer_was([said])
        )


@pytest.mark.unit
def test_an_end_where_the_metrics_resumed_is_said_as_their_resuming() -> None:
    # What showed the service back to normal was the metrics coming back:
    # "the service was back to normal" alone reads as a level falling, of a
    # stretch no level was read in.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(onset_at=ONSET, timeline=[]),
            measured := a_measured_incident(back_to_normal_at=RECOVERED_AT,
                                            metrics_stopped_at=ONSET,
                                            metrics_resumed_at=RECOVERED_AT)
        ) \
        .when(
            lambda: [entry.text for entry in timeline_of(evidence, measured)
                     if entry.marker is TimelineMarker.IMPACT_ENDS]
        ) \
        .then(
            the_answer_was(["the metrics resumed, showing the service back to normal"])
        )


@pytest.mark.unit
def test_impact_is_measured_where_the_metrics_showed_the_recovery() -> None:
    # Carried rather than left to the page to subtract from the markers, for
    # the gap's reason: two renderers subtracting are two chances to disagree.
    Scenario() \
        .given(
            measured := a_measured_incident(
                duration_in_hours=0.5,
                back_to_normal_at=RECOVERED_AT,
                error_rates=ErrorRates(baseline=0.01, while_broken=0.3, at_its_worst=0.42,
                                       usual_ceiling=0.02, usual_worst=0.04))
        ) \
        .when(
            lambda: impact_of(measured, logs_in_the_gap=None, latency_told=[], disproven=False)
        ) \
        .then(
            the_answer_was(an_impact(duration=timedelta(minutes=30),
                                     extent=ImpactExtent.MEASURED,
                                     peak_error_rate=0.42,
                                     error_rates=ErrorRateLevels(before=0.01, while_broken=0.3,
                                                                 rose=True)))
        )


@pytest.mark.unit
def test_a_disproven_alarm_has_no_impact_but_the_rules_series_it_was_judged_on() -> None:
    # There was no incident: no stretch, no failed requests, no harm - measured
    # from the alert to the close, it read as a service broken for seconds and
    # never back. In place of the figures, what the rule's series read over the
    # minutes the alarm claimed its condition held in, in the unit the rest of
    # the page says the series in.
    some_minute = ONSET - timedelta(minutes=6)

    Scenario() \
        .given(
            measured := a_measured_incident(
                onset_at=None, back_to_normal_at=None, loss=None,
                error_rates=ErrorRates(baseline=0.01, while_broken=0.01, at_its_worst=0.015,
                                       usual_ceiling=0.02, usual_worst=0.04),
                rule_series_unit=Unit.SHARE_OF_ONE, rule_series_is_the_error_rate=True,
                rule_series_before_the_alert=RuleSeriesSpan(lowest=0.0, highest=0.015,
                                                            first_minute=some_minute,
                                                            last_minute=ONSET, line=0.1))
        ) \
        .when(
            lambda: impact_of(measured, logs_in_the_gap=None, latency_told=[], disproven=True)
        ) \
        .then(
            the_answer_was(an_impact(duration=timedelta(0),
                                     extent=ImpactExtent.DISPROVEN,
                                     peak_error_rate=None,
                                     before_the_alert=RuleSeriesBeforeTheAlert(
                                         lowest=0.0, highest=0.015, first_minute=some_minute,
                                         last_minute=ONSET, line=0.1, unit=Unit.SHARE_OF_ONE,
                                         is_the_error_rate=True)))
        )


@pytest.mark.unit
def test_an_impact_a_person_reported_the_end_of_is_said_to_end_at_their_report() -> None:
    # Not a measurement - the metrics showed no end - and not a floor either:
    # the person's report is the end (spec §16), and every figure is counted to
    # it.
    Scenario() \
        .given(
            measured := a_measured_incident(reported_by="Some Person")
        ) \
        .when(
            lambda: impact_of(measured, logs_in_the_gap=None, latency_told=[],
                              disproven=False).extent
        ) \
        .then(
            the_answer_was(ImpactExtent.REPORTED)
        )


@pytest.mark.unit
def test_the_logs_in_a_stretch_the_metrics_missed_are_carried_with_how_far_they_reach() -> None:
    # Impact said the error rate was not measured, and never that the service's
    # own logs measured it through the gap. Which lines reach in and how far,
    # and where the reading of them ended - at the alert, where it ended there,
    # which is where it ends unless the investigation asked for more.
    some_lines = [f"{to_iso(ONSET + timedelta(minutes=4))} WARN io-shop: dont care"]
    the_alert = ONSET + timedelta(minutes=20)

    Scenario() \
        .given(
            evidence := an_evidence_bundle(log_lines=some_lines, alerted_at=the_alert,
                                           log_reading_ended=the_alert),
            measured := a_measured_incident(back_to_normal_at=None, metrics_stopped_at=ONSET)
        ) \
        .when(
            lambda: logs_in_the_gap_of(evidence, measured)
        ) \
        .then(
            the_answer_was(LogsInTheGap(read=True,
                                        labels=labels_reaching_into(a_log_of(*some_lines), ONSET),
                                        reach_until=ONSET + timedelta(minutes=4),
                                        read_until=the_alert,
                                        read_until_the_alert=True))
        )


@pytest.mark.unit
def test_a_line_logged_once_the_metrics_resumed_does_not_reach_into_the_stretch() -> None:
    # The stretch ends where they resumed. A line logged after that is the
    # service measured again, and named as reaching in, it reads as what the
    # service did while nobody measured it.
    the_resumption = ONSET + timedelta(minutes=6)
    some_line_inside = f"{to_iso(the_resumption - timedelta(minutes=2))} WARN io-shop: inside"
    some_line_after = f"{to_iso(the_resumption + timedelta(minutes=2))} INFO io-shop: after"

    Scenario() \
        .given(
            evidence := an_evidence_bundle(log_lines=[some_line_inside, some_line_after],
                                           log_reading_ended=None),
            measured := a_measured_incident(back_to_normal_at=the_resumption,
                                            metrics_stopped_at=ONSET,
                                            metrics_resumed_at=the_resumption)
        ) \
        .when(
            lambda: logs_in_the_gap_of(evidence, measured)
        ) \
        .then(
            the_answer_was(LogsInTheGap(read=True,
                                        labels=labels_reaching_into(a_log_of(some_line_inside),
                                                                    ONSET),
                                        reach_until=the_resumption - timedelta(minutes=2),
                                        read_until=None,
                                        read_until_the_alert=False))
        )


@pytest.mark.unit
def test_whether_the_logs_show_the_service_serving_as_before_is_carried_beside_them() -> None:
    # The model's reading of the lines, and the one thing in the note it gives:
    # the document says it from this, so the model need not say it anywhere.
    some_lines = [f"{to_iso(ONSET + timedelta(minutes=4))} WARN io-shop: dont care"]

    Scenario() \
        .given(
            evidence := an_evidence_bundle(log_lines=some_lines, log_reading_ended=None),
            measured := a_measured_incident(back_to_normal_at=None, metrics_stopped_at=ONSET)
        ) \
        .when(
            lambda: logs_in_the_gap_of(evidence, measured, serving_as_before=False)
        ) \
        .then(
            the_answer_was(LogsInTheGap(read=True,
                                        labels=labels_reaching_into(a_log_of(*some_lines), ONSET),
                                        reach_until=ONSET + timedelta(minutes=4),
                                        read_until=None,
                                        read_until_the_alert=False,
                                        serving_as_before=False))
        )


@pytest.mark.unit
def test_no_line_reaching_in_carries_no_reading_of_how_the_service_was_serving() -> None:
    # Nothing reaches in for it to be a reading of, so it is not asked - and
    # an answer given anyway says nothing the lines can bound.
    some_lines = [f"{to_iso(ONSET - timedelta(minutes=4))} WARN io-shop: dont care"]

    Scenario() \
        .given(
            evidence := an_evidence_bundle(log_lines=some_lines, log_reading_ended=None),
            measured := a_measured_incident(back_to_normal_at=None, metrics_stopped_at=ONSET)
        ) \
        .when(
            lambda: logs_in_the_gap_of(evidence, measured, serving_as_before=True)
        ) \
        .then(
            the_answer_was(LogsInTheGap(read=True, labels=[], reach_until=None,
                                        read_until=None, read_until_the_alert=False,
                                        serving_as_before=None))
        )


@pytest.mark.unit
def test_logs_nobody_read_are_carried_as_unread() -> None:
    # Not as read and empty: where the metrics stopped, the service gone quiet
    # in its logs too is not nobody having looked.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(log_lines=[], log_reading_ended=None),
            measured := a_measured_incident(back_to_normal_at=None, metrics_stopped_at=ONSET)
        ) \
        .when(
            lambda: logs_in_the_gap_of(evidence, measured)
        ) \
        .then(
            the_answer_was(LogsInTheGap(read=False, labels=[], reach_until=None,
                                        read_until=None, read_until_the_alert=False))
        )


@pytest.mark.unit
def test_the_texts_the_logs_were_narrowed_to_are_carried_with_the_logs_in_the_stretch() -> None:
    # Where the reading ended is the whole reads', and a narrowed read's
    # silence is no finding: a line without its text was never asked for. The
    # page says so only knowing what the reads were narrowed to.
    some_lines = [f"{to_iso(ONSET + timedelta(minutes=4))} WARN io-shop: dont care"]
    some_alert = ONSET + timedelta(minutes=10)
    some_whole_reading_end = some_alert + timedelta(minutes=10)
    some_narrowed_to = ["fallback unavailable", "checkout"]

    Scenario() \
        .given(
            evidence := an_evidence_bundle(log_lines=some_lines, alerted_at=some_alert,
                                           log_reading_ended=some_whole_reading_end,
                                           logs_narrowed_to=some_narrowed_to),
            measured := a_measured_incident(back_to_normal_at=None, metrics_stopped_at=ONSET)
        ) \
        .when(
            lambda: logs_in_the_gap_of(evidence, measured)
        ) \
        .then(
            the_answer_was(LogsInTheGap(read=True,
                                        labels=labels_reaching_into(a_log_of(*some_lines), ONSET),
                                        reach_until=ONSET + timedelta(minutes=4),
                                        read_until=some_whole_reading_end,
                                        read_until_the_alert=False,
                                        narrowed_to=some_narrowed_to))
        )


@pytest.mark.unit
def test_logs_read_only_narrowed_are_carried_as_read() -> None:
    # A narrowed read that returned nothing is still a read, and no whole read
    # ended anywhere: carried as unread, the page would say nobody looked at
    # logs the investigation asked for.
    some_narrowed_to = ["fallback unavailable"]

    Scenario() \
        .given(
            evidence := an_evidence_bundle(log_lines=[], log_reading_ended=None,
                                           logs_narrowed_to=some_narrowed_to),
            measured := a_measured_incident(back_to_normal_at=None, metrics_stopped_at=ONSET)
        ) \
        .when(
            lambda: logs_in_the_gap_of(evidence, measured)
        ) \
        .then(
            the_answer_was(LogsInTheGap(read=True, labels=[], reach_until=None,
                                        read_until=None, read_until_the_alert=False,
                                        narrowed_to=some_narrowed_to))
        )


@pytest.mark.unit
def test_metrics_that_never_stopped_leave_no_stretch_for_the_logs_to_reach_into() -> None:
    Scenario() \
        .given(
            evidence := an_evidence_bundle(
                log_lines=[f"{to_iso(ONSET + timedelta(minutes=4))} WARN io-shop: dont care"]),
            measured := a_measured_incident(metrics_stopped_at=None)
        ) \
        .when(
            lambda: logs_in_the_gap_of(evidence, measured)
        ) \
        .then(
            the_answer_was(None)
        )


@pytest.mark.unit
@pytest.mark.parametrize(("unmeasured", "read"), [
    (Unmeasured.NOTHING_READ, False),
    (Unmeasured.NO_MINUTE_WHILE_BROKEN, True),
    (None, True)
], ids=["nothing-came-back", "some-came-back", "measured"])
def test_impact_carries_whether_any_minute_of_the_metrics_came_back(
        unmeasured: Unmeasured | None, *, read: bool) -> None:
    # For the review: a window that came back empty is one Argus can collect
    # no more of, and a window that came back is not, whatever it held.
    Scenario() \
        .given(
            measured := a_measured_incident().model_copy(
                update={"error_rates_unmeasured": unmeasured})
        ) \
        .when(
            lambda: impact_of(measured, logs_in_the_gap=None, latency_told=[],
                              disproven=False).metrics_read
        ) \
        .then(
            the_answer_was(read)
        )


@pytest.mark.unit
def test_impact_carries_how_many_requests_failed() -> None:
    Scenario() \
        .given(
            measured := a_measured_incident(
                error_rates=ErrorRates(baseline=0.01, while_broken=0.3, at_its_worst=0.42,
                                       usual_ceiling=0.02, usual_worst=0.04,
                                       failed_requests=4210))
        ) \
        .when(
            lambda: impact_of(measured, logs_in_the_gap=None, latency_told=[],
                              disproven=False).requests_failed
        ) \
        .then(
            the_answer_was(4210)
        )


@pytest.mark.unit
def test_impact_still_running_when_the_metrics_ran_out_is_a_lower_bound() -> None:
    # Printed alike, a floor reads as a measurement.
    Scenario() \
        .given(
            measured := a_measured_incident(back_to_normal_at=None)
        ) \
        .when(
            lambda: impact_of(measured, logs_in_the_gap=None, latency_told=[],
                              disproven=False).extent
        ) \
        .then(
            the_answer_was(ImpactExtent.AT_LEAST)
        )


@pytest.mark.unit
def test_impact_whose_metrics_stopped_is_metrics_missing() -> None:
    # Not a stretch the service is known to have spent broken - a stretch
    # nobody could see, which a lower bound would misdescribe.
    Scenario() \
        .given(
            measured := a_measured_incident(back_to_normal_at=None, metrics_stopped_at=ONSET)
        ) \
        .when(
            lambda: impact_of(measured, logs_in_the_gap=None, latency_told=[],
                              disproven=False).extent
        ) \
        .then(
            the_answer_was(ImpactExtent.METRICS_MISSING)
        )


@pytest.mark.unit
def test_impact_whose_metrics_stopped_and_resumed_is_metrics_resumed() -> None:
    # How long they were missing, which is no floor - and still nothing of
    # whether the service was failing, which a measurement would say.
    some_resumption = ONSET + timedelta(minutes=6)

    Scenario() \
        .given(
            measured := a_measured_incident(back_to_normal_at=some_resumption,
                                            metrics_stopped_at=ONSET,
                                            metrics_resumed_at=some_resumption)
        ) \
        .when(
            lambda: impact_of(measured, logs_in_the_gap=None, latency_told=[],
                              disproven=False).extent
        ) \
        .then(
            the_answer_was(ImpactExtent.METRICS_RESUMED)
        )


@pytest.mark.unit
def test_impact_states_no_peak_where_the_metrics_could_not_be_read() -> None:
    Scenario() \
        .given(
            measured := a_measured_incident(error_rates=None)
        ) \
        .when(
            lambda: impact_of(measured, logs_in_the_gap=None, latency_told=[],
                              disproven=False).peak_error_rate
        ) \
        .then(
            the_answer_was(None)
        )


@pytest.mark.unit
@pytest.mark.parametrize(("error_rates", "rose"), [
    (ErrorRates(baseline=0.01, while_broken=0.3, at_its_worst=0.42,
                usual_ceiling=0.02, usual_worst=0.04), True),
    (ErrorRates(baseline=0.01, while_broken=0.009, at_its_worst=0.02,
                usual_ceiling=0.02, usual_worst=0.04), False),
    (ErrorRates(baseline=0.01, while_broken=0.3, at_its_worst=0.42,
                usual_ceiling=None, usual_worst=None), None)
], ids=["rose", "did-not-rise", "variation-unknown"])
def test_impact_carries_the_error_rate_before_and_while_broken_and_whether_it_rose(
        error_rates: ErrorRates, *, rose: bool | None) -> None:
    # A rate that did not rise is still shown, as one that did not: left off,
    # a reader cannot tell it from one nobody measured, and a summary saying
    # pages kept loading rests on it.
    Scenario() \
        .given(
            measured := a_measured_incident(error_rates=error_rates)
        ) \
        .when(
            lambda: impact_of(measured, logs_in_the_gap=None, latency_told=[],
                              disproven=False).error_rates
        ) \
        .then(
            the_answer_was(ErrorRateLevels(before=error_rates.baseline,
                                           while_broken=error_rates.while_broken,
                                           rose=rose))
        )


@pytest.mark.unit
def test_impact_carries_no_error_rate_levels_where_the_metrics_could_not_be_read() -> None:
    # Not a rate that did not rise: "no rise" is a claim, and nothing measured
    # it.
    Scenario() \
        .given(
            measured := a_measured_incident(error_rates=None)
        ) \
        .when(
            lambda: impact_of(measured, logs_in_the_gap=None, latency_told=[],
                              disproven=False).error_rates
        ) \
        .then(
            the_answer_was(None)
        )


@pytest.mark.unit
def test_impact_carries_the_rules_series_where_it_got_worse() -> None:
    # The series is what paged, so where it got worse it is harm whatever the
    # failed requests did - and the only harm there is where every request
    # succeeded.
    Scenario() \
        .given(
            measured := a_measured_incident(
                rule_series=RuleSeriesLevels(baseline=0.899, while_broken=0.459,
                                             at_its_worst=0.391, worse_when="below",
                                             line=0.8))
        ) \
        .when(
            lambda: impact_of(measured, logs_in_the_gap=None, latency_told=[],
                              disproven=False).rule_series_harm
        ) \
        .then(
            the_answer_was(a_series_harmed(before=0.899, while_broken=0.459,
                                           at_its_worst=0.391, worse_when="below", line=0.8))
        )


@pytest.mark.unit
def test_impact_carries_the_unit_of_the_rules_series() -> None:
    # The page says the levels in it, as the brief does.
    Scenario() \
        .given(
            measured := a_measured_incident(
                rule_series=RuleSeriesLevels(baseline=120.0, while_broken=640.0,
                                             at_its_worst=910.0, worse_when="above"),
                rule_series_unit=Unit.MILLISECONDS)
        ) \
        .when(
            lambda: impact_of(measured, logs_in_the_gap=None, latency_told=[],
                              disproven=False).rule_series_harm
        ) \
        .then(
            the_answer_was(a_series_harmed(before=120.0, while_broken=640.0,
                                           at_its_worst=910.0, worse_when="above",
                                           unit=Unit.MILLISECONDS))
        )


@pytest.mark.unit
def test_impact_carries_that_the_rules_series_is_the_error_rate() -> None:
    # Then the page already has the error rate's own figures for it, and says
    # only what those do not.
    Scenario() \
        .given(
            measured := a_measured_incident(
                rule_series=RuleSeriesLevels(baseline=0.01, while_broken=0.28,
                                             at_its_worst=0.38, worse_when="above"),
                rule_series_is_the_error_rate=True)
        ) \
        .when(
            lambda: impact_of(measured, logs_in_the_gap=None, latency_told=[],
                              disproven=False).rule_series_harm
        ) \
        .then(
            the_answer_was(a_series_harmed(before=0.01, while_broken=0.28, at_its_worst=0.38,
                                           worse_when="above", is_the_error_rate=True))
        )


@pytest.mark.unit
def test_impact_carries_no_rules_series_that_held() -> None:
    # Nothing is not a harm, and a series no worse than before carried as one
    # would put a card for it on the page.
    Scenario() \
        .given(
            measured := a_measured_incident(
                rule_series=RuleSeriesLevels(baseline=0.899, while_broken=0.95,
                                             at_its_worst=0.91, worse_when="below"))
        ) \
        .when(
            lambda: impact_of(measured, logs_in_the_gap=None, latency_told=[],
                              disproven=False).rule_series_harm
        ) \
        .then(
            the_answer_was(None)
        )


@pytest.mark.unit
def test_impact_carries_how_long_requests_took_at_each_quantile_it_is_told() -> None:
    # What the people using the service felt, where nothing else on the page
    # says it: a postmortem of a service whose requests took about six and a
    # half times as long at worst gave only the memory its alert watched as the
    # harm, which nobody using the service felt. Which quantiles is the brief's
    # to say, so the page shows the ones it tells.
    Scenario() \
        .given(
            measured := a_measured_incident(),
            latency_told := [LatencyLevels(quantile="p95", baseline=215.13, while_broken=586.4,
                                           at_its_worst=1449.0, departed=True)]
        ) \
        .when(
            lambda: impact_of(measured, logs_in_the_gap=None, latency_told=latency_told,
                              disproven=False).latency_harm
        ) \
        .then(
            the_answer_was([LatencyHarm(quantile="p95", before=215.13, while_broken=586.4,
                                        at_its_worst=1449.0)])
        )


def _a_deploy_of(revision: str, at: str, actor: str | None = None) -> ChangeEvent:
    return ChangeEvent(kind=ChangeKind.DEPLOY,
                       occurred_at=parse_iso(at),
                       reference=revision,
                       summary="dont care",
                       actor=actor)


def _the_move(trigger: Trigger | None) -> tuple[str | None, str | None] | None:
    return (trigger.from_state, trigger.to_state) if trigger is not None else None


def _a_change_to(subject: str, at: str) -> ChangeEvent:
    return ChangeEvent(kind=ChangeKind.FLAG_TOGGLE,
                       occurred_at=parse_iso(at),
                       reference=subject,
                       summary="dont care")


# A change to `SOME_FILE`, the file `_what_the_deploy_of` names - any will do,
# since a file named with no key and no states is carried by any change to it.
_A_CHANGE = ["@@ -1,1 +1,1 @@", "-replicas: 2", "+replicas: 3"]


def _the_settings_alone(revision: str, at: str) -> DeploymentChangesRecord:
    """The answer about a revision deployed again with other settings, `at` that
    moment."""
    return DeploymentChangesRecord(revision=revision, said=["dont care"],
                                   comparison=DeploymentComparison.SAME_REVISION,
                                   service=SOME_SERVICE, deployed_at=parse_iso(at))


def _everything_the_deploy_of(revision: str, changed_file: str) -> DeploymentChangesRecord:
    """What the deploy of `revision` changed, read in full: a listing of every
    file it changed, which is `changed_file` alone."""
    return _a_record_of(revision, [FileRead(path=changed_file, status=SOME_STATUS)],
                        lists_every_file=True)


def _what_the_deploy_of(revision: str, changed: list[str]) -> DeploymentChangesRecord:
    """What the deploy of `revision` changed, as the read tier reads it: one
    file, its patch lines as `changed` gives them."""
    return _a_record_of(revision, [FileRead(path=SOME_FILE, status=SOME_STATUS, patch=changed)])


def _a_record_of(revision: str, files: list[FileRead], sentence: str | None = None,
                 *, lists_every_file: bool = False) -> DeploymentChangesRecord:
    """What the deploy of `revision` changed, as the write-up holds it: `files`
    on the one side of the comparison `sentence` says - none for a deploy ahead
    of the one before it - and the lines said from them."""
    changes = DeploymentChanges(
        opening=[f"Deployment of revision {revision} to {SOME_SERVICE}, compared against "
                 f"{SOME_EARLIER_REVISION} - the revision deployed before it."],
        sides=[Side(sentence=sentence, files=files)],
        lists_every_file=lists_every_file)

    return DeploymentChangesRecord(revision=revision, said=changes.said,
                                   lists_every_file=changes.lists_every_file,
                                   files=changes.files)


@pytest.mark.unit
@pytest.mark.parametrize(("who", "said_as"), [
    (SOME_PART_OF_ARGUS, f"the {SOME_PART_OF_ARGUS}"),
    (ARGUS, ARGUS),
    (SOME_PERSON_NAMED, SOME_PERSON_NAMED),
    (A_PERSON, lowered(A_PERSON))
], ids=["a-part-of-argus", "argus", "a-person-named", "a-person-unnamed"])
def test_a_line_said_as_a_clause_opens_with_whoever_said_it_as_a_sentence_goes_on(
        who: str, said_as: str) -> None:
    # Mid-sentence, after a span or what a read ruled out: a part of Argus takes
    # "the", a name stays as written, and the narration's unnamed person is
    # "a person".
    Scenario() \
        .given(
            a_line := a_timeline_entry(SOME_LINE, who=who)
        ) \
        .when(
            lambda: said_as_a_clause(a_line)
        ) \
        .then(
            the_answer_was(f"{said_as} {lowered(SOME_LINE)}")
        )


@pytest.mark.unit
def test_a_line_opening_with_an_acronym_keeps_it_as_written() -> None:
    Scenario() \
        .given(
            a_line := a_timeline_entry(SOME_LINE_OPENING_WITH_AN_ACRONYM, who=ARGUS)
        ) \
        .when(
            lambda: said_as_a_clause(a_line)
        ) \
        .then(
            the_answer_was(f"{ARGUS} {SOME_LINE_OPENING_WITH_AN_ACRONYM}")
        )


@pytest.mark.unit
def test_a_line_said_as_a_clause_leaves_its_full_stop_to_the_sentence() -> None:
    Scenario() \
        .given(
            a_line := a_timeline_entry(f"{SOME_LINE}.", who=ARGUS)
        ) \
        .when(
            lambda: said_as_a_clause(a_line)
        ) \
        .then(
            the_answer_was(f"{ARGUS} {lowered(SOME_LINE)}")
        )


@pytest.mark.unit
def test_a_line_not_written_in_the_past_is_said_as_a_clause_in_the_narration_s_words() -> None:
    # "Argus moving on to C2" is no sentence; the narration knows its own
    # lines, and says what this one did.
    some_candidate = "C2"

    Scenario() \
        .given(
            a_line := a_timeline_entry(f"Moving on to {some_candidate}", who=ARGUS,
                                       kind=CANDIDATE_SELECTED)
        ) \
        .when(
            lambda: said_as_a_clause(a_line)
        ) \
        .then(
            the_answer_was(f"{ARGUS} moved on to {some_candidate}")
        )


@pytest.mark.unit
def test_a_line_of_the_walk_is_said_as_the_timeline_shows_it() -> None:
    # What the document says beside the timeline in a row's words says the
    # row as the timeline does: the revision short, the fix by its name, and a
    # name in brackets as code.
    some_short = SOME_REVISION[:7]
    some_pull_request = OpenedPullRequest(number=1,
                                          url="https://github.invalid/acme/shop/pull/1",
                                          branch="argus/fix-abc")
    some_service = "io-shop"

    Scenario() \
        .given(
            a_line := a_timeline_entry(f"Rolled [{some_service}] back off {SOME_REVISION} - "
                                       f"a draft is open at {some_pull_request.url}")
        ) \
        .when(
            lambda: as_the_timeline_shows_it(a_line, {SOME_REVISION: some_short},
                                             some_pull_request)
        ) \
        .then(
            the_answer_was(a_line.model_copy(update={
                "text": f"Rolled `{some_service}` back off {some_short} - a draft is open at "
                        f"{some_pull_request.name}"}))
        )


@pytest.mark.unit
def test_a_line_from_outside_the_walk_is_said_as_it_was_written() -> None:
    # As the timeline shows it: a person's brackets and revisions are theirs.
    Scenario() \
        .given(
            a_line := a_timeline_entry(f"Wrote in the incident's thread: [io-shop] went to "
                                       f"{SOME_REVISION}", outside_the_walk=True)
        ) \
        .when(
            lambda: as_the_timeline_shows_it(a_line, {SOME_REVISION: SOME_REVISION[:7]}, None)
        ) \
        .then(
            the_answer_was(a_line)
        )


@pytest.mark.unit
def test_a_candidate_whose_change_was_owed_back_when_the_run_was_lost_was_tried_with_none_recorded(
) -> None:
    # The watch refuted the change and the run was lost before the verdict was
    # written: the change was made, so the cause was tried - and nothing on
    # file says what came of it. "Never tried" would say the service was left
    # alone.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(candidates=[
                a_candidate("dont care").model_copy(update={
                    "progress": ActionProgress.PUTTING_BACK, "verdict_recorded": False})])
        ) \
        .when(
            lambda: [hypothesis.result for hypothesis in hypotheses_of(evidence)]
        ) \
        .then(
            the_answer_was(["tried, no verdict recorded"])
        )

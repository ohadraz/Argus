"""What a postmortem says before any section: its title, and the rows a reader
asks about before reading any of it.

Which incident, when it was broken, how finished the document is, who wrote it
and when, when Argus first posted about it, and who ended the incident. Each
case is one postmortem and the words one of these comes out as - read as said,
since the words are what the page and the PDF must agree on, and the parts each
plays only how each shows them.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

import pytest
from argus_testkit import Assertion, Scenario, the_answer_was
from core.stored import NOT_RECORDED
from evidence_contract import ChangeKind
from fix_contract import OpenedPullRequest
from mitigation_contract import Refusal
from postmortem_contract import (
    ActionItem,
    ActionItemStatus,
    ActionItemType,
    Detection,
    FirstTold,
    ImpactExtent,
    TimelineMarker,
    Trigger,
)
from postmortem_rendering.head import Head, a_head, a_title, the_day_it_is_dated_by
from postmortem_rendering.lines import Line, Role, Run
from postmortem_rendering.resolution import Escalation, ReportedResolution
from postmortem_rendering.section_keys import HeadKey

from postmortem_rendering_test.framework.builders import (
    SOME_DEPLOYED_REVISION,
    a_deploy_read,
    a_marker,
    a_postmortem,
    an_alert,
)
from postmortem_rendering_test.framework.sections import (
    a_checked_point,
    a_detection,
    an_action_step,
    an_impact,
)

# The chat platform's name, as its adapter gives it - what a reader is
# told a report came from, and what its references are filed under.
THE_CHAT_PLATFORM = "Slack"

SOME_ONSET = datetime(2026, 10, 11, 14, 3, tzinfo=UTC)

# How long a stretch lasted, wherever nothing reads it.
DONT_CARE_DURATION = timedelta(minutes=6)


@pytest.mark.unit
def test_a_title_is_the_symptom_and_the_flag_change_it_began_with() -> None:
    Scenario() \
        .given(
            some_postmortem := a_postmortem(
                symptom="Account pages failed",
                trigger=Trigger(subject="monthly-spend-feature", from_state="off", to_state="on",
                                changed_at=None, kind=ChangeKind.FLAG_TOGGLE))
        ) \
        .when(
            lambda: a_title(some_postmortem, an_alert())
        ) \
        .then(
            the_answer_was(Line(runs=(Run(text="Account pages failed"),
                                      Run(text=" while "),
                                      Run(text="monthly-spend-feature", role=Role.CODE),
                                      Run(text=" was "),
                                      Run(text="on")))))


@pytest.mark.unit
def test_a_title_names_a_deployment_as_the_service_running_the_revision() -> None:
    # A deployment's subject is the service and its state a revision, so the
    # title says what was running rather than what something "was".
    Scenario() \
        .given(
            some_postmortem := a_postmortem(
                symptom="Checkout failed",
                trigger=Trigger(subject="dont care", from_state=None,
                                to_state="26f1d7e2c82ce2abff8f9b6424dc226f4f37fed2",
                                changed_at=None, kind=ChangeKind.DEPLOY))
        ) \
        .when(
            lambda: a_title(some_postmortem, an_alert(service="io-shop"))
        ) \
        .then(
            the_answer_was(Line(runs=(Run(text="Checkout failed"),
                                      Run(text=" while "),
                                      Run(text="io-shop", role=Role.CODE),
                                      Run(text=" ran "),
                                      Run(text="26f1d7e", role=Role.CODE)))))


@pytest.mark.unit
def test_a_title_names_the_revision_a_deployment_ran_as_the_row_of_its_change_does() -> None:
    # A short form git lengthens past seven characters to tell the revision
    # from another: cut at seven, the title would name a revision the row
    # beneath it does not.
    a_deploy = a_deploy_read()
    some_longer_short_form = SOME_DEPLOYED_REVISION[:len(a_deploy.short_reference) + 2]
    some_symptom = "Checkout failed"
    some_service = "io-shop"
    dont_care_subject = "dont-care"

    Scenario() \
        .given(
            some_postmortem := a_postmortem(
                symptom=some_symptom,
                trigger=Trigger(subject=dont_care_subject, from_state=None,
                                to_state=SOME_DEPLOYED_REVISION,
                                changed_at=None, kind=ChangeKind.DEPLOY),
                changes_read=[a_deploy.model_copy(
                    update={"short_reference": some_longer_short_form})])
        ) \
        .when(
            lambda: a_title(some_postmortem, an_alert(service=some_service))
        ) \
        .then(
            the_answer_was(Line(runs=(Run(text=some_symptom),
                                      Run(text=" while "),
                                      Run(text=some_service, role=Role.CODE),
                                      Run(text=" ran "),
                                      Run(text=some_longer_short_form, role=Role.CODE)))))


@pytest.mark.unit
def test_code_a_symptom_quotes_is_set_as_code_in_the_title() -> None:
    # The symptom is the model's words, and Markdown like the rest of them.
    Scenario() \
        .given(
            some_postmortem := a_postmortem(symptom="The `metrics` port went unscraped")
        ) \
        .when(
            lambda: a_title(some_postmortem, an_alert())
        ) \
        .then(
            the_answer_was(Line(runs=(Run(text="The "),
                                      Run(text="metrics", role=Role.CODE),
                                      Run(text=" port went unscraped")))))


@pytest.mark.unit
def test_a_suspected_trigger_stays_out_of_the_title() -> None:
    # The title is read by everybody who reads nothing else, and there a
    # change nothing tested would read as the change that did it.
    Scenario() \
        .given(
            some_postmortem := a_postmortem(
                symptom="Account pages failed",
                trigger=Trigger(subject="monthly-spend-feature", from_state="off", to_state="on",
                                changed_at=None, suspected=True))
        ) \
        .when(
            lambda: a_title(some_postmortem, an_alert()).said
        ) \
        .then(
            the_answer_was("Account pages failed"))


@pytest.mark.unit
def test_a_postmortem_naming_no_symptom_is_titled_by_its_alert() -> None:
    Scenario() \
        .given(
            some_postmortem := a_postmortem(symptom=None)
        ) \
        .when(
            lambda: a_title(some_postmortem, an_alert("HighErrorRate", "io-shop")).said
        ) \
        .then(
            the_answer_was("HighErrorRate on io-shop"))


@pytest.mark.unit
def test_an_incident_with_no_postmortem_is_titled_by_its_alert() -> None:
    Scenario() \
        .given(
            no_postmortem := None
        ) \
        .when(
            lambda: a_title(no_postmortem, an_alert("HighErrorRate", "io-shop")).said
        ) \
        .then(
            the_answer_was("HighErrorRate on io-shop"))


@pytest.mark.unit
def test_the_head_s_rows_are_labelled_in_the_order_a_reader_asks() -> None:
    Scenario() \
        .given(
            dont_care_postmortem := a_postmortem()
        ) \
        .when(
            lambda: _the_rows_named(a_head(dont_care_postmortem, an_alert(), resolution=None))
        ) \
        .then(
            the_answer_was([(HeadKey.INCIDENT, "Incident"), (HeadKey.DATE, "Date"),
                            (HeadKey.STATUS, "Status"), (HeadKey.WRITTEN_BY, "Written by"),
                            (HeadKey.ENDED_BY, "Ended by")]))


@pytest.mark.unit
def test_each_of_the_head_s_rows_says_the_line_it_is_named_for() -> None:
    Scenario() \
        .given(
            the_head := a_head(a_postmortem(detection=_detected_and_posted_at(SOME_ONSET)),
                               an_alert(), resolution=None)
        ) \
        .when(
            lambda: {row.key: row.line for row in the_head.rows}
        ) \
        .then(
            the_answer_was({HeadKey.INCIDENT: the_head.incident,
                            HeadKey.DATE: the_head.date,
                            HeadKey.STATUS: the_head.status,
                            HeadKey.WRITTEN_BY: the_head.written_by,
                            HeadKey.FIRST_TOLD: the_head.first_told,
                            HeadKey.ENDED_BY: the_head.ended_by}))


@pytest.mark.unit
def test_a_post_argus_made_about_the_incident_is_read_before_who_ended_it() -> None:
    Scenario() \
        .given(
            some_postmortem := a_postmortem(detection=_detected_and_posted_at(SOME_ONSET))
        ) \
        .when(
            lambda: _the_rows_named(a_head(some_postmortem, an_alert(), resolution=None))
        ) \
        .then(
            the_answer_was([(HeadKey.INCIDENT, "Incident"), (HeadKey.DATE, "Date"),
                            (HeadKey.STATUS, "Status"), (HeadKey.WRITTEN_BY, "Written by"),
                            (HeadKey.FIRST_TOLD, "First told"),
                            (HeadKey.ENDED_BY, "Ended by")]))


@pytest.mark.unit
def test_the_head_says_where_and_when_argus_first_posted_about_the_incident() -> None:
    # Said as the post, never as who read it: the record shows the platform
    # took the line, not that anybody saw it.
    Scenario() \
        .given(
            some_postmortem := a_postmortem(
                detection=_detected_and_posted_at(datetime(2026, 10, 11, 14, 5, 2, tzinfo=UTC)))
        ) \
        .when(
            lambda: a_head(some_postmortem, an_alert(), resolution=None).first_told
        ) \
        .then(
            _it_reads("Argus posted in Slack, Oct 11, 2026, 14:05:02 UTC"))


@pytest.mark.unit
def test_an_incident_argus_never_posted_about_has_no_row_for_it() -> None:
    Scenario() \
        .given(
            some_postmortem := a_postmortem(detection=None)
        ) \
        .when(
            lambda: a_head(some_postmortem, an_alert(), resolution=None)
        ) \
        .then(
            _has_no_first_told_row())


@pytest.mark.unit
def test_an_incident_that_never_recorded_whether_argus_posted_has_no_row_for_it() -> None:
    Scenario() \
        .given(
            some_postmortem := a_postmortem(
                detection=a_detection(alerted_at=SOME_ONSET, rule=None, onset_at=None, gap=None,
                                      first_told=NOT_RECORDED))
        ) \
        .when(
            lambda: a_head(some_postmortem, an_alert(), resolution=None)
        ) \
        .then(
            _has_no_first_told_row())


@pytest.mark.unit
def test_the_head_names_the_incident_by_its_alert_and_service() -> None:
    Scenario() \
        .given(
            dont_care_postmortem := a_postmortem()
        ) \
        .when(
            lambda: a_head(dont_care_postmortem, an_alert("HighErrorRate", "io-shop"),
                           resolution=None).incident
        ) \
        .then(
            the_answer_was(Line(runs=(Run(text="HighErrorRate", role=Role.CODE),
                                      Run(text=" on "),
                                      Run(text="io-shop", role=Role.CODE)))))


@pytest.mark.unit
def test_the_head_dates_the_incident_from_onset_to_recovery_saying_the_day_once() -> None:
    Scenario() \
        .given(
            some_postmortem := a_postmortem(timeline=[
                a_marker(TimelineMarker.IMPACT_BEGINS, SOME_ONSET),
                a_marker(TimelineMarker.IMPACT_ENDS, SOME_ONSET + timedelta(minutes=9))])
        ) \
        .when(
            lambda: a_head(some_postmortem, an_alert(), resolution=None).date
        ) \
        .then(
            _it_reads("Oct 11, 2026, 14:03 to 14:12 UTC"))


@pytest.mark.unit
def test_the_head_dates_the_incident_to_the_second_where_its_ends_have_one() -> None:
    # As every other moment on the page is said.
    some_onset_with_seconds = datetime(2026, 10, 11, 14, 3, 7, tzinfo=UTC)

    Scenario() \
        .given(
            some_postmortem := a_postmortem(timeline=[
                a_marker(TimelineMarker.IMPACT_BEGINS, some_onset_with_seconds),
                a_marker(TimelineMarker.IMPACT_ENDS,
                         some_onset_with_seconds + timedelta(minutes=9))])
        ) \
        .when(
            lambda: a_head(some_postmortem, an_alert(), resolution=None).date
        ) \
        .then(
            _it_reads("Oct 11, 2026, 14:03:07 to 14:12:07 UTC"))


@pytest.mark.unit
def test_the_head_carries_both_ends_of_the_incident_for_a_reader_s_own_clock() -> None:
    # The page says the window again on the reader's clock; the words are UTC,
    # and the two instants ride along with them.
    some_recovery = SOME_ONSET + timedelta(minutes=9)

    Scenario() \
        .given(
            some_postmortem := a_postmortem(timeline=[
                a_marker(TimelineMarker.IMPACT_BEGINS, SOME_ONSET),
                a_marker(TimelineMarker.IMPACT_ENDS, some_recovery)])
        ) \
        .when(
            lambda: a_head(some_postmortem, an_alert(), resolution=None).date
        ) \
        .then(
            _it_carries_the_moments(SOME_ONSET, some_recovery))


@pytest.mark.unit
def test_an_incident_ending_on_another_day_says_both_days() -> None:
    some_late_onset = datetime(2026, 10, 11, 23, 58, tzinfo=UTC)

    Scenario() \
        .given(
            some_postmortem := a_postmortem(timeline=[
                a_marker(TimelineMarker.IMPACT_BEGINS, some_late_onset),
                a_marker(TimelineMarker.IMPACT_ENDS, some_late_onset + timedelta(minutes=6))])
        ) \
        .when(
            lambda: a_head(some_postmortem, an_alert(), resolution=None).date
        ) \
        .then(
            _it_reads("Oct 11, 2026, 23:58 to Oct 12, 2026, 00:04 UTC"))


@pytest.mark.unit
def test_an_incident_never_back_to_normal_says_by_when_it_was_not() -> None:
    # An impact nobody saw end is measured to the last minute read, so that is
    # the minute the service was still not back by - a finding with a time on
    # it, not a recovery nobody happened to see.
    Scenario() \
        .given(
            some_postmortem := a_postmortem(
                timeline=[a_marker(TimelineMarker.IMPACT_BEGINS, SOME_ONSET)],
                impact=an_impact(duration=timedelta(minutes=30),
                                 extent=ImpactExtent.AT_LEAST,
                                 peak_error_rate=None))
        ) \
        .when(
            lambda: a_head(some_postmortem, an_alert(), resolution=None).date
        ) \
        .then(
            _it_reads("Oct 11, 2026, 14:03 UTC, not back to normal by 14:33 UTC"))


@pytest.mark.unit
def test_an_incident_with_no_impact_measured_says_it_was_not_seen_back_to_normal() -> None:
    Scenario() \
        .given(
            some_postmortem := a_postmortem(timeline=[
                a_marker(TimelineMarker.IMPACT_BEGINS, SOME_ONSET)])
        ) \
        .when(
            lambda: a_head(some_postmortem, an_alert(), resolution=None).date
        ) \
        .then(
            _it_reads("Oct 11, 2026, 14:03 UTC, not seen back to normal"))


@pytest.mark.unit
def test_an_incident_whose_metrics_stopped_is_dated_from_where_they_stopped() -> None:
    # Not "not seen back to normal": a service nobody measured from there on
    # may never have left normal.
    Scenario() \
        .given(
            some_postmortem := a_postmortem(
                timeline=[a_marker(TimelineMarker.METRICS_STOP, SOME_ONSET)],
                impact=an_impact(duration=DONT_CARE_DURATION, extent=ImpactExtent.METRICS_MISSING,
                                 peak_error_rate=None))
        ) \
        .when(
            lambda: a_head(some_postmortem, an_alert(), resolution=None).date
        ) \
        .then(
            _it_reads("Oct 11, 2026, 14:03 UTC, metrics missing from then"))


@pytest.mark.unit
def test_metrics_that_resumed_without_the_service_back_are_missing_until_they_resumed() -> None:
    # They came back where the duration ends: said as missing from the onset
    # on, the head would deny the minutes they came back for, and still not say
    # the service was seen back.
    some_stretch = timedelta(minutes=6)

    Scenario() \
        .given(
            some_postmortem := a_postmortem(
                timeline=[a_marker(TimelineMarker.METRICS_STOP, SOME_ONSET)],
                impact=an_impact(duration=some_stretch, extent=ImpactExtent.METRICS_RESUMED,
                                 peak_error_rate=None))
        ) \
        .when(
            lambda: a_head(some_postmortem, an_alert(), resolution=None).date
        ) \
        .then(
            _it_reads(f"Oct 11, 2026, 14:03 to {SOME_ONSET + some_stretch:%H:%M} UTC, metrics "
                      f"missing until then, not seen back to normal"))


@pytest.mark.unit
def test_an_incident_with_no_onset_whose_metrics_stopped_says_both() -> None:
    # With no onset there is no marker where they stopped, and the head said
    # nothing of the gap its own Impact card says.
    Scenario() \
        .given(
            some_postmortem := a_postmortem(
                detection=a_detection(alerted_at=SOME_ONSET, rule="dont care", onset_at=None,
                                      gap=None),
                impact=an_impact(duration=DONT_CARE_DURATION, extent=ImpactExtent.METRICS_MISSING,
                                 peak_error_rate=None))
        ) \
        .when(
            lambda: a_head(some_postmortem, an_alert(), resolution=None).date
        ) \
        .then(
            _it_reads("onset unknown, alerted Oct 11, 2026, 14:03 UTC, metrics missing from then"))


@pytest.mark.unit
@pytest.mark.parametrize(("extent", "missing"), [
    (ImpactExtent.METRICS_RESUMED, "metrics missing until then"),
    (ImpactExtent.METRICS_MISSING, "metrics missing throughout")
], ids=["resumed", "never-resumed"])
def test_an_incident_that_ended_with_its_metrics_missing_says_until_then_only_where_they_resumed(
        extent: ImpactExtent, missing: str) -> None:
    # A window alone reads as a stretch the service was broken through, of one
    # nobody measured. "Until then" only of metrics that resumed: an end a
    # person reported beside metrics that never did was not where they came
    # back, so they are said to have been missing throughout.
    some_stretch = timedelta(minutes=6)

    Scenario() \
        .given(
            some_postmortem := a_postmortem(
                timeline=[a_marker(TimelineMarker.METRICS_STOP, SOME_ONSET),
                          a_marker(TimelineMarker.IMPACT_ENDS, SOME_ONSET + some_stretch)],
                impact=an_impact(duration=some_stretch, extent=extent, peak_error_rate=None))
        ) \
        .when(
            lambda: a_head(some_postmortem, an_alert(), resolution=None).date
        ) \
        .then(
            _it_reads(f"Oct 11, 2026, 14:03 to {SOME_ONSET + some_stretch:%H:%M} UTC, {missing}"))


@pytest.mark.unit
def test_an_incident_with_no_onset_says_it_is_unknown() -> None:
    Scenario() \
        .given(
            some_postmortem := a_postmortem(timeline=[])
        ) \
        .when(
            lambda: a_head(some_postmortem, an_alert(), resolution=None).date
        ) \
        .then(
            _it_reads("onset unknown"))


@pytest.mark.unit
def test_an_incident_with_no_onset_is_dated_by_its_alert() -> None:
    # Below the head a moment of the incident's day says its time alone, so
    # with no onset the head still has to say which day that is - the alert's,
    # as the write-up dates the incident.
    Scenario() \
        .given(
            some_postmortem := a_postmortem(timeline=[], detection=a_detection(
                alerted_at=SOME_ONSET, rule="dont care", onset_at=None, gap=None))
        ) \
        .when(
            lambda: a_head(some_postmortem, an_alert(), resolution=None).date
        ) \
        .then(
            _it_reads("onset unknown, alerted Oct 11, 2026, 14:03 UTC"))


@pytest.mark.unit
def test_a_disproven_alarm_is_dated_by_its_alert_and_when_argus_closed_it() -> None:
    # Not "onset unknown": the window was read, and there was no onset to be
    # unknown.
    Scenario() \
        .given(
            some_postmortem := a_postmortem(
                timeline=[], disproven_at=SOME_ONSET + timedelta(seconds=5),
                detection=a_detection(alerted_at=SOME_ONSET, rule="dont care", onset_at=None,
                                      gap=None))
        ) \
        .when(
            lambda: a_head(some_postmortem, an_alert(), resolution=None).date
        ) \
        .then(
            _it_reads("alerted Oct 11, 2026, 14:03 UTC, disproven at 14:03:05 UTC"))


@pytest.mark.unit
def test_an_incident_is_dated_by_its_onset_s_day() -> None:
    # The alert came past midnight; the incident began the day before.
    Scenario() \
        .given(
            some_postmortem := a_postmortem(
                timeline=[a_marker(TimelineMarker.IMPACT_BEGINS, SOME_ONSET)],
                detection=a_detection(alerted_at=SOME_ONSET + timedelta(hours=11),
                                      rule="dont care", onset_at=SOME_ONSET,
                                      gap=timedelta(hours=11)))
        ) \
        .when(
            lambda: the_day_it_is_dated_by(some_postmortem)
        ) \
        .then(
            the_answer_was(date(2026, 10, 11)))


@pytest.mark.unit
def test_an_incident_with_no_onset_is_dated_by_its_alert_s_day() -> None:
    # Every moment below the head of the day named here says its time alone,
    # so with no onset it is the alert's day, which the head then says.
    Scenario() \
        .given(
            some_postmortem := a_postmortem(timeline=[], detection=a_detection(
                alerted_at=SOME_ONSET + timedelta(hours=11), rule="dont care",
                onset_at=None, gap=None))
        ) \
        .when(
            lambda: the_day_it_is_dated_by(some_postmortem)
        ) \
        .then(
            the_answer_was(date(2026, 10, 12)))


@pytest.mark.unit
def test_an_incident_with_neither_onset_nor_alert_is_dated_by_no_day() -> None:
    # With no day named in the head, no moment below may leave its date out.
    Scenario() \
        .given(
            some_postmortem := a_postmortem(timeline=[])
        ) \
        .when(
            lambda: the_day_it_is_dated_by(some_postmortem)
        ) \
        .then(
            the_answer_was(None))


@pytest.mark.unit
def test_a_document_nobody_has_reviewed_is_a_draft_and_counts_its_items_done() -> None:
    Scenario() \
        .given(
            some_postmortem := a_postmortem(
                review=[a_checked_point(criterion="dont care", met=True),
                        a_checked_point(criterion="dont care", met=None)],
                action_items=[_an_action_item("AI-1", ActionItemStatus.DONE),
                              _an_action_item("AI-2", ActionItemStatus.OPEN)])
        ) \
        .when(
            lambda: a_head(some_postmortem, an_alert(), resolution=None).status
        ) \
        .then(
            _it_reads("Draft. 1 of 2 action items are done."))


@pytest.mark.unit
def test_a_document_with_nothing_left_for_a_person_is_final() -> None:
    Scenario() \
        .given(
            some_postmortem := a_postmortem(
                review=[a_checked_point(criterion="dont care", met=True)],
                action_items=[])
        ) \
        .when(
            lambda: a_head(some_postmortem, an_alert(), resolution=None).status
        ) \
        .then(
            _it_reads("Final. No action items."))


@pytest.mark.unit
def test_the_head_says_who_wrote_the_document_when_whether_anybody_reviewed_it_and_as_of_when(
) -> None:
    # A postmortem is a snapshot: each part holds as of the end of the work it
    # reports, which the timeline dates, and read as of the writing, a part a
    # person's later resolution overtook read as false. Who ended it is the
    # one part read afresh each time it is shown.
    Scenario() \
        .given(
            some_postmortem := a_postmortem(
                created_at=datetime(2026, 10, 11, 14, 30, tzinfo=UTC),
                review=[a_checked_point(criterion="dont care", met=None)])
        ) \
        .when(
            lambda: a_head(some_postmortem, an_alert(), resolution=None).written_by
        ) \
        .then(
            _it_reads("Argus Postmortem Writer, Oct 11, 2026, 14:30 UTC. Not reviewed yet. Each "
                      "part is as of when the work it reports ended, which the timeline dates; "
                      "who ended the incident is as of now."))


@pytest.mark.unit
def test_an_incident_a_person_resolved_was_ended_by_them() -> None:
    Scenario() \
        .given(
            some_resolution := ReportedResolution(by="Kuki Buki",
                                                  channel="the Argus UI",
                                                  at=datetime(2026, 10, 11, 14, 20, tzinfo=UTC),
                                                  note="rolled the flag back by hand")
        ) \
        .when(
            lambda: a_head(a_postmortem(), an_alert(), resolution=some_resolution).ended_by
        ) \
        .then(
            _it_reads("Kuki Buki from the Argus UI, Oct 11, 2026, 14:20 UTC"
                      " - rolled the flag back by hand"))


@pytest.mark.unit
def test_an_incident_argus_ended_was_ended_by_its_last_step() -> None:
    Scenario() \
        .given(
            some_postmortem := a_postmortem(resolution=[
                an_action_step(at=SOME_ONSET, action="Turned monthly-spend-feature off",
                               by="Argus", has_a_way_back=True,
                               outcome="recovered, still in place", label="M1")])
        ) \
        .when(
            lambda: a_head(some_postmortem, an_alert(), resolution=None).ended_by
        ) \
        .then(
            _it_reads("Argus: turned monthly-spend-feature off - recovered, still in place"))


@pytest.mark.unit
def test_a_refusal_after_the_last_action_is_not_what_ended_the_incident() -> None:
    # Nothing was done in a refusal, so it ended nothing: the step that did is
    # the last action taken, wherever a refusal falls after it.
    Scenario() \
        .given(
            some_postmortem := a_postmortem(resolution=[
                an_action_step(at=SOME_ONSET, action="Turned monthly-spend-feature off",
                               by="Argus", has_a_way_back=True,
                               outcome="recovered, still in place", label="M1"),
                an_action_step(at=SOME_ONSET + timedelta(minutes=5),
                               action="Refused to act - dont care", by="Argus",
                               has_a_way_back=False, outcome="not taken", label=None,
                               refused=Refusal.WOULD_UNDO_A_MEANT_CHANGE)])
        ) \
        .when(
            lambda: a_head(some_postmortem, an_alert(), resolution=None).ended_by
        ) \
        .then(
            _it_reads("Argus: turned monthly-spend-feature off - recovered, still in place"))


@pytest.mark.unit
def test_whoever_ended_the_incident_is_named_on_its_own() -> None:
    # For a destination that marks who it was: the page tags the row with them.
    Scenario() \
        .given(
            some_resolution := ReportedResolution(by="Kuki Buki", channel="dont care",
                                                  at=SOME_ONSET, note=None)
        ) \
        .when(
            lambda: a_head(a_postmortem(), an_alert(), resolution=some_resolution).ended_by_whom
        ) \
        .then(
            the_answer_was("Kuki Buki"))


@pytest.mark.unit
def test_an_incident_nobody_is_recorded_ending_says_so() -> None:
    Scenario() \
        .given(
            some_postmortem := a_postmortem(resolution=[])
        ) \
        .when(
            lambda: a_head(some_postmortem, an_alert(), resolution=None).ended_by
        ) \
        .then(
            _it_reads("Not recorded."))


@pytest.mark.unit
def test_a_disproven_alarm_was_ended_by_argus_closing_it() -> None:
    # Said "Not recorded.", though the record holds Argus ending it.
    Scenario() \
        .given(
            some_postmortem := a_postmortem(resolution=[], disproven_at=SOME_ONSET)
        ) \
        .when(
            lambda: a_head(some_postmortem, an_alert(), resolution=None).ended_by
        ) \
        .then(
            _it_reads("Argus: closed it as disproven, Oct 11, 2026, 14:03 UTC - the alarm's own "
                      "claim was not in the window"))


@pytest.mark.unit
def test_argus_is_named_as_who_ended_a_disproven_alarm() -> None:
    Scenario() \
        .given(
            some_postmortem := a_postmortem(resolution=[], disproven_at=SOME_ONSET)
        ) \
        .when(
            lambda: a_head(some_postmortem, an_alert(), resolution=None).ended_by_whom
        ) \
        .then(
            the_answer_was("Argus"))


@pytest.mark.unit
def test_an_incident_argus_escalated_with_a_draft_fix_opened_was_ended_by_the_escalation() -> None:
    # Nothing was done to the service and nobody resolved it, but how it ended
    # is on the record: Argus handed it to a person, with a fix to merge.
    some_fix = OpenedPullRequest(number=7, url="https://github.com/acme/shop/pull/7",
                                 branch="dont care")

    Scenario() \
        .given(
            some_postmortem := a_postmortem(resolution=[], pull_request=some_fix)
        ) \
        .when(
            lambda: a_head(some_postmortem, an_alert(), resolution=None,
                           escalation=Escalation(at=SOME_ONSET, detail="dont care")).ended_by
        ) \
        .then(
            the_answer_was(Line(runs=(Run(text="Argus"),
                                      Run(text=": escalated to a person, "),
                                      Run.a_moment(SOME_ONSET),
                                      Run(text=" - "),
                                      Run.a_pull_request(some_fix).linked_to(some_fix.url),
                                      Run(text=", opened as a draft")))))


@pytest.mark.unit
def test_an_escalation_with_no_fix_says_why_argus_handed_it_over() -> None:
    Scenario() \
        .given(
            some_escalation := Escalation(at=SOME_ONSET,
                                          detail="no mitigation Argus can take answers it")
        ) \
        .when(
            lambda: a_head(a_postmortem(resolution=[]), an_alert(), resolution=None,
                           escalation=some_escalation).ended_by
        ) \
        .then(
            _it_reads("Argus: escalated to a person, Oct 11, 2026, 14:03 UTC - no mitigation "
                      "Argus can take answers it"))


@pytest.mark.unit
@pytest.mark.parametrize(("escalated_after", "reads"), [
    (timedelta(minutes=5), "Argus: escalated to a person, Oct 11, 2026, 14:08 UTC"),
    (timedelta(minutes=-5), "Argus: rolled back the deployment - confirmed, still in place")],
    ids=["escalated-after-the-step", "a-step-after-the-escalation"])
def test_whichever_of_an_escalation_and_a_step_came_later_ended_the_incident(
        escalated_after: timedelta, reads: str) -> None:
    # A walk that acted and then gave up ended by giving up; one escalated and
    # then walked again, by a refire or a re-run, ended by what it did then.
    some_postmortem = a_postmortem(resolution=[
        an_action_step(at=SOME_ONSET, action="Rolled back the deployment", by="Argus",
                       has_a_way_back=True, outcome="confirmed, still in place", label="M1")])

    Scenario() \
        .given(
            some_escalation := Escalation(at=SOME_ONSET + escalated_after, detail=None)
        ) \
        .when(
            lambda: a_head(some_postmortem, an_alert(), resolution=None,
                           escalation=some_escalation).ended_by
        ) \
        .then(
            _it_reads(reads))


@pytest.mark.unit
def test_a_person_s_resolution_ends_the_incident_whatever_argus_did() -> None:
    Scenario() \
        .given(
            some_resolution := ReportedResolution(by="Kuki Buki", channel="the Argus UI",
                                                  at=SOME_ONSET, note=None)
        ) \
        .when(
            lambda: a_head(a_postmortem(), an_alert(), resolution=some_resolution,
                           escalation=Escalation(at=SOME_ONSET + timedelta(minutes=5),
                                                 detail=None)).ended_by_whom
        ) \
        .then(
            the_answer_was("Kuki Buki"))


@pytest.mark.unit
def test_an_incident_argus_recommended_a_move_for_was_ended_by_the_recommendation() -> None:
    # The refusal that recommended what it refused hands the incident to a
    # person, as an escalation does: nothing was done to the service, nobody
    # resolved it, and the step taken before it did not end it either.
    Scenario() \
        .given(
            some_postmortem := a_postmortem(
                recommended_action="Revert monthly-spend-feature",
                resolution=[
                    an_action_step(at=SOME_ONSET - timedelta(minutes=5),
                                   action="Restarted io-shop", by="Argus",
                                   has_a_way_back=False, outcome="refuted", label="M1"),
                    an_action_step(at=SOME_ONSET, action="Refused to act - dont care",
                                   by="Argus", has_a_way_back=False, outcome="not taken",
                                   label=None, refused=Refusal.NOTHING_COULD_CONFIRM_IT)])
        ) \
        .when(
            lambda: a_head(some_postmortem, an_alert(), resolution=None).ended_by
        ) \
        .then(
            _it_reads("Argus: recommended to a person, Oct 11, 2026, 14:03 UTC - revert "
                      "monthly-spend-feature"))


@pytest.mark.unit
def test_an_escalation_after_a_recommendation_ended_the_incident() -> None:
    some_postmortem = a_postmortem(
        recommended_action="dont care",
        resolution=[an_action_step(at=SOME_ONSET, action="Refused to act - dont care",
                                   by="Argus", has_a_way_back=False, outcome="not taken",
                                   label=None, refused=Refusal.NOTHING_COULD_CONFIRM_IT)])

    Scenario() \
        .given(
            some_escalation := Escalation(at=SOME_ONSET + timedelta(minutes=5), detail=None)
        ) \
        .when(
            lambda: a_head(some_postmortem, an_alert(), resolution=None,
                           escalation=some_escalation).ended_by
        ) \
        .then(
            _it_reads("Argus: escalated to a person, Oct 11, 2026, 14:08 UTC"))


def _an_action_item(number: str, status: ActionItemStatus) -> ActionItem:
    return ActionItem(number=number, text="dont care", type=ActionItemType.MITIGATE,
                      owner=None, tracking=None, status=status)


def _detected_and_posted_at(at: datetime) -> Detection:
    return a_detection(alerted_at=at, rule=None, onset_at=None, gap=None,
                       first_told=FirstTold(platform=THE_CHAT_PLATFORM, at=at))


def _the_rows_named(head: Head) -> list[tuple[HeadKey, str]]:
    """Each row's key and what it is called, in the order the rows are read."""
    return [(row.key, row.label) for row in head.rows]


def _has_no_first_told_row() -> Assertion[Head]:
    def assertion(head: Head) -> bool:
        keys = [row.key for row in head.rows]
        if head.first_told is not None or HeadKey.FIRST_TOLD in keys:
            raise AssertionError(f"Expected no row saying who was first told, got "
                                 f"{keys} with [{head.first_told}].")

        return True

    return assertion


def _it_reads(expected: str) -> Assertion[Line]:
    def assertion(line: Line) -> bool:
        if line.said != expected:
            raise AssertionError(f"Expected the line to read [{expected}], got [{line.said}].")

        return True

    return assertion


def _it_carries_the_moments(*expected: datetime) -> Assertion[Line]:
    def assertion(line: Line) -> bool:
        carried = tuple(moment for run in line.runs for moment in (run.at, run.until)
                        if moment is not None)

        if carried != expected:
            raise AssertionError(f"Expected the line to carry the moments {expected}, "
                                 f"got {carried}.")

        return True

    return assertion

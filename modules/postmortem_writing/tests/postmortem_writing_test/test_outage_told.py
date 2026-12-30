"""How long the service was broken, as the model is told it, and what is said
of a stretch the metrics did not cover.

Both ends and the span between them, since a reader takes the difference of
whatever two instants stand beside a figure.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import timedelta

import pytest
from argus_testkit import Assertion, Scenario, all_of
from core import parse_iso, to_iso
from evidence_contract import ChangeEvent, ChangeKind
from mitigation_contract import Verdict
from postmortem_writing.figures import (
    DURATION_FIGURE,
    LOG_READING_ENDED_FIGURE,
    METRICS_RESUMED_AT_FIGURE,
)
from postmortem_writing.log_groups import grouped
from postmortem_writing.outage_told import the_outage_told

from postmortem_writing_test.framework.builders import (
    AN_HOUR,
    ONSET,
    RECOVERED_AT,
    a_log_of,
    a_measured_incident,
    a_resolution,
    an_action,
    an_evidence_bundle,
)
from postmortem_writing_test.framework.telling import does_not_say, says, says_on_one_line

# Texts a read of the logs was narrowed to, the lines containing them alone
# returned. Any texts do.
SOME_NARROWING = "fallback unavailable"

ANOTHER_NARROWING = "checkout"

A_THIRD_NARROWING = "monthly-spend-feature"


@pytest.mark.unit
def test_a_change_inside_the_onset_s_minute_is_told_the_onset_is_dated_to_that_minute() -> None:
    # The onset is dated to the minute it fell in. A flag switched on a few
    # seconds into a minute breaks that minute, so the brief said the change
    # came after the onset it caused - told the onset as an instant, a model
    # reads a cause dated after its effect.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(
                changes=[ChangeEvent(kind=ChangeKind.FLAG_TOGGLE,
                                     occurred_at=parse_iso("2026-09-02T12:00:05Z"),
                                     reference="checkout-v2", summary="dont care")])
        ) \
        .when(
            lambda: the_outage_told(evidence, a_measured_incident())
        ) \
        .then(
            says("(the onset, dated to its minute: a change came during that minute)")
        )


@pytest.mark.unit
@pytest.mark.parametrize("occurred_at", ["2026-09-02T11:59:52Z", "2026-09-02T12:00:00Z",
                                         "2026-09-02T12:01:00Z"],
                         ids=["before-the-onset", "at-the-onset", "the-minute-after"])
def test_a_change_outside_the_onset_s_minute_leaves_the_onset_told_as_it_was(
        occurred_at: str) -> None:
    # Before the onset or at it, the change already reads as before what it
    # caused; a minute later, it is outside the minute the onset is dated to.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(
                changes=[ChangeEvent(kind=ChangeKind.FLAG_TOGGLE,
                                     occurred_at=parse_iso(occurred_at),
                                     reference="checkout-v2", summary="dont care")])
        ) \
        .when(
            lambda: the_outage_told(evidence, a_measured_incident())
        ) \
        .then(
            does_not_say("dated to its minute")
        )


@pytest.mark.unit
def test_the_model_is_told_how_long_the_incident_ran() -> None:
    # The duration is context for the prose rather than a figure the model may
    # restate as its own. It is said the way a reader says it, because a summary
    # saying "an hour and a quarter" is the sentence this is for - and "1.25
    # hours" is arithmetic the model would have to do first.
    an_hour_and_a_quarter = timedelta(hours=1, minutes=15)

    Scenario() \
        .given(
            an_incident_of_known_length := a_measured_incident(
                duration_in_hours=an_hour_and_a_quarter / AN_HOUR)
        ) \
        .when(
            lambda: the_outage_told(an_evidence_bundle(), an_incident_of_known_length)
        ) \
        .then(
            says("1 hour 15 minutes")
        )


@pytest.mark.unit
def test_metrics_that_resumed_in_the_minute_argus_acted_in_are_said_to_have_resumed_then() -> None:
    # Told the metrics "had still not resumed" by the close, a model was told of
    # minutes they did cover, and the stretch they missed ran to the close. Dated
    # to the action and said so, since the walk's own look dates the rows back by
    # their minute: two instants for one return, unless each is named.
    the_action = ONSET + timedelta(minutes=5, seconds=52)

    Scenario() \
        .given(
            evidence := an_evidence_bundle(actions=[an_action("dont care", taken_at=the_action)]),
            measured := a_measured_incident(back_to_normal_at=the_action,
                                            metrics_stopped_at=ONSET,
                                            metrics_resumed_at=the_action)
        ) \
        .when(
            lambda: the_outage_told(evidence, measured)
        ) \
        .then(all_of(
            says_on_one_line("No metrics were collected from", "until they resumed at",
                             f"{{{METRICS_RESUMED_AT_FIGURE}}}",
                             "(in the minute Argus acted in, so dated to its action)",
                             "showing the service back to normal",
                             f"{{{DURATION_FIGURE}}} the metrics did not cover"),
            does_not_say("had still not resumed")))


@pytest.mark.unit
def test_metrics_that_resumed_without_the_service_back_to_normal_are_said_so() -> None:
    # The stretch they missed still ends where they resumed, but the rows they
    # resumed with did not show the service back - which the brief says rather
    # than leave the end of the stretch to read as the end of the incident.
    the_action = ONSET + timedelta(minutes=5, seconds=52)
    some_later_minute = ONSET + timedelta(minutes=8)

    Scenario() \
        .given(
            evidence := an_evidence_bundle(actions=[an_action("dont care", taken_at=the_action)]),
            measured := a_measured_incident(back_to_normal_at=None,
                                            metrics_stopped_at=ONSET,
                                            metrics_resumed_at=some_later_minute)
        ) \
        .when(
            lambda: the_outage_told(evidence, measured)
        ) \
        .then(all_of(
            says_on_one_line("until they resumed at", "not showing the service back to normal"),
            does_not_say("so dated to its action")))


@pytest.mark.unit
def test_metrics_still_missing_when_a_person_reported_it_over_end_at_the_report() -> None:
    # The report ended the stretch and every figure runs to it: told the
    # metrics had still not resumed by the close, the model was told of minutes
    # nobody counted.
    the_report = ONSET + timedelta(minutes=20)
    the_reporter = "Kuki Buki"

    Scenario() \
        .given(
            evidence := an_evidence_bundle(resolution=a_resolution(the_report,
                                                                   by=the_reporter)),
            measured := a_measured_incident(back_to_normal_at=the_report,
                                            reported_by=the_reporter,
                                            metrics_stopped_at=ONSET)
        ) \
        .when(
            lambda: the_outage_told(evidence, measured)
        ) \
        .then(all_of(
            says_on_one_line("the metrics still not resumed then",
                             f"when {the_reporter} reported it resolved",
                             f"{{{DURATION_FIGURE}}} the metrics did not cover"),
            does_not_say("had still not resumed")))


@pytest.mark.unit
def test_a_log_line_logged_once_the_metrics_resumed_is_not_named_as_reaching_into_the_gap() -> None:
    # The service measured again is no account of the stretch it was not.
    some_line_inside = f"{to_iso(ONSET + timedelta(minutes=3))} WARN io-shop: some warning"
    some_line_after = f"{to_iso(ONSET + timedelta(minutes=8))} ERROR io-shop: some failure"
    some_resumption = ONSET + timedelta(minutes=5)
    its_label = grouped(a_log_of(some_line_inside), None, ONSET.date())[0].label

    Scenario() \
        .given(
            evidence := an_evidence_bundle(log_lines=[some_line_inside, some_line_after]),
            measured := a_measured_incident(back_to_normal_at=some_resumption,
                                            metrics_stopped_at=ONSET,
                                            metrics_resumed_at=some_resumption)
        ) \
        .when(
            lambda: the_outage_told(evidence, measured)
        ) \
        .then(
            says(f": [{its_label}]. They are the service's own account")
        )


@pytest.mark.unit
def test_a_service_back_before_the_action_credited_with_it_is_given_as_back_before_it() -> None:
    # Back a whole minute before the action said to have brought it back, the
    # service was not brought back by that action. Ending the incident at the
    # action would hide that, and saying nothing leaves the model to credit it.
    # The action as the narration words it - the opening of a sentence - said
    # with Argus as its subject.
    the_action = "Reverted the feature flag monthly-spend-feature"

    Scenario() \
        .given(
            evidence := an_evidence_bundle(actions=[
                an_action(the_action, verdict=Verdict.CONFIRMED)]),
            measured := a_measured_incident(back_before_the_action=True)
        ) \
        .when(
            lambda: the_outage_told(evidence, measured)
        ) \
        .then(says("when Argus reverted the feature flag monthly-spend-feature",
                   "not because of it"))


@pytest.mark.unit
def test_a_service_back_after_the_action_credited_with_it_is_not_given_as_back_before_it() -> None:
    Scenario() \
        .given(
            evidence := an_evidence_bundle(actions=[
                an_action("dont care", verdict=Verdict.CONFIRMED)]),
            measured := a_measured_incident(back_before_the_action=False)
        ) \
        .when(
            lambda: the_outage_told(evidence, measured)
        ) \
        .then(does_not_say("not because of it"))


@pytest.mark.unit
def test_an_incident_whose_metrics_stopped_at_its_onset_is_written_up_as_a_metrics_gap() -> None:
    # The lower bound above is true and not enough. Where the rows stop at the
    # onset, the stretch it bounds is not one the service spent in trouble - it is
    # one the metrics did not cover at all - and a write-up that said only "had not
    # recovered" would describe a broken shop that was never broken, and report
    # the short window before the onset as though it were the incident.
    Scenario() \
        .given(
            an_incident_nobody_could_see := a_measured_incident(
                back_to_normal_at=None, metrics_stopped_at=ONSET)
        ) \
        .when(
            lambda: the_outage_told(an_evidence_bundle(), an_incident_nobody_could_see)
        ) \
        .then(says("had still not resumed", to_iso(ONSET)))


@pytest.mark.unit
def test_a_metrics_gap_no_log_line_reaches_into_is_said_to_have_none() -> None:
    # Said rather than left out, since a list that is absent reads the same as
    # one nobody looked for.
    some_line_before = f"{to_iso(ONSET - timedelta(minutes=10))} WARN io-shop: some warning"

    Scenario() \
        .given(
            evidence := an_evidence_bundle(log_lines=[some_line_before]),
            measured := a_measured_incident(back_to_normal_at=None, metrics_stopped_at=ONSET)
        ) \
        .when(
            lambda: the_outage_told(evidence, measured)
        ) \
        .then(
            says("No log line read reaches into it")
        )


@pytest.mark.unit
def test_a_metrics_gap_of_a_walk_that_read_no_logs_is_said_to_have_read_none() -> None:
    # Told that no line read reaches into the stretch, a model is told logs were
    # looked at and said nothing of it - which a walk that read none never did.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(log_lines=[]),
            measured := a_measured_incident(back_to_normal_at=None, metrics_stopped_at=ONSET)
        ) \
        .when(
            lambda: the_outage_told(evidence, measured)
        ) \
        .then(all_of(
            says("No logs were read"),
            does_not_say("reaches into it")))


@pytest.mark.unit
def test_a_metrics_gap_of_a_walk_whose_log_read_came_back_empty_is_said_to_have_read(
) -> None:
    # A read with no lines is a finding about the service, not a read nobody
    # made: where the metrics stopped, the service gone quiet in its logs too.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(log_lines=[],
                                           log_reading_ended=ONSET + timedelta(minutes=20)),
            measured := a_measured_incident(back_to_normal_at=None, metrics_stopped_at=ONSET)
        ) \
        .when(
            lambda: the_outage_told(evidence, measured)
        ) \
        .then(all_of(
            says("No log line read reaches into it", "The logs were read up to"),
            does_not_say("No logs were read")))


@pytest.mark.unit
def test_the_log_lines_reaching_into_a_metrics_gap_are_the_service_s_account_of_it(
) -> None:
    # Told which lines reach in and how far, a model still wrote that the shop's
    # health could not be seen for the whole stretch - and in the next sentence
    # quoted what those lines said of it. What they report there is what is
    # known of the service, measured by the service rather than the metrics.
    some_line_inside = f"{to_iso(ONSET + timedelta(minutes=5))} WARN io-shop: some warning"

    Scenario() \
        .given(
            evidence := an_evidence_bundle(log_lines=[some_line_inside]),
            measured := a_measured_incident(back_to_normal_at=None, metrics_stopped_at=ONSET)
        ) \
        .when(
            lambda: the_outage_told(evidence, measured)
        ) \
        .then(
            says_on_one_line("reach into it until", "the service's own account of that stretch")
        )


@pytest.mark.unit
@pytest.mark.parametrize("some_text", [
    "2026-09-02 12:0{minute}:00,123 ERROR checkout: fallback unavailable",
    '{{"asctime": "2026-09-02 12:0{minute}:00,123", "level": "ERROR", "message": "unavailable"}}'
], ids=["pythons-default-format", "json"])
def test_logs_reach_into_the_stretch_by_their_entries_times_whatever_their_text(
        some_text: str) -> None:
    # A store that dates its entries hands the text over as the service wrote it.
    # With the time looked for in the text, every one of these was logged at no
    # time, and the document said no log line reached in.
    minutes_into_it = range(1, 9)
    the_last_logged_at = ONSET + timedelta(minutes=minutes_into_it[-1])

    Scenario() \
        .given(
            evidence := an_evidence_bundle(log_lines=[
                f"{to_iso(ONSET + timedelta(minutes=minute))} {some_text.format(minute=minute)}"
                for minute in minutes_into_it]),
            measured := a_measured_incident(back_to_normal_at=None, metrics_stopped_at=ONSET)
        ) \
        .when(
            lambda: the_outage_told(evidence, measured)
        ) \
        .then(all_of(
            says_on_one_line("reach into it until", to_iso(the_last_logged_at)),
            does_not_say("No log line read reaches into it")
        ))


@pytest.mark.unit
def test_the_service_is_said_to_be_seen_through_the_log_lines_reaching_into_a_metrics_gap(
) -> None:
    # Told the lines are the service's own account of the stretch, a write-up
    # still said the shop kept serving "while it went unobserved", citing those
    # very lines. Seen up to where they reach, and no further: where they end
    # before the reading did, the service may have stopped with its metrics.
    some_line_inside = f"{to_iso(ONSET + timedelta(minutes=5))} WARN io-shop: some warning"

    Scenario() \
        .given(
            evidence := an_evidence_bundle(log_lines=[some_line_inside]),
            measured := a_measured_incident(back_to_normal_at=None, metrics_stopped_at=ONSET)
        ) \
        .when(
            lambda: the_outage_told(evidence, measured)
        ) \
        .then(
            says_on_one_line("reach into it until",
                             "up to then the service was seen through them")
        )


@pytest.mark.unit
@pytest.mark.parametrize(("read_past_the_alert", "said"), [
    (timedelta(0), "when the alert was raised - nothing after that was read"),
    (timedelta(minutes=2), " - nothing after that was read")
], ids=["at-the-alert", "past-the-alert"])
def test_a_metrics_gap_says_where_the_reading_of_the_logs_ended(
        read_past_the_alert: timedelta, said: str) -> None:
    # The lines read reached 20:45, and the write-up said the shop's health was
    # not known after that point - as though the shop went quiet, where the
    # reading had ended there, at the alert.
    some_evidence = an_evidence_bundle(
        log_lines=[f"{to_iso(ONSET + timedelta(minutes=5))} WARN io-shop: some warning"])

    Scenario() \
        .given(
            evidence := some_evidence.model_copy(
                update={"log_reading_ended": some_evidence.alerted_at + read_past_the_alert}),
            measured := a_measured_incident(back_to_normal_at=None, metrics_stopped_at=ONSET)
        ) \
        .when(
            lambda: the_outage_told(evidence, measured)
        ) \
        .then(
            says_on_one_line("The logs were read up to", f"{{{LOG_READING_ENDED_FIGURE}}}", said)
        )


@pytest.mark.unit
def test_a_metrics_gap_read_past_the_alert_is_not_said_to_end_at_it() -> None:
    some_evidence = an_evidence_bundle(
        log_lines=[f"{to_iso(ONSET + timedelta(minutes=5))} WARN io-shop: some warning"])

    Scenario() \
        .given(
            evidence := some_evidence.model_copy(
                update={"log_reading_ended": some_evidence.alerted_at + timedelta(minutes=2)}),
            measured := a_measured_incident(back_to_normal_at=None, metrics_stopped_at=ONSET)
        ) \
        .when(
            lambda: the_outage_told(evidence, measured)
        ) \
        .then(
            does_not_say("when the alert was raised")
        )


@pytest.mark.unit
def test_a_metrics_gap_with_no_reading_recorded_says_nothing_of_where_one_ended(
) -> None:
    Scenario() \
        .given(
            evidence := an_evidence_bundle(
                log_lines=[f"{to_iso(ONSET + timedelta(minutes=5))} WARN io-shop: some warning"]),
            measured := a_measured_incident(back_to_normal_at=None, metrics_stopped_at=ONSET)
        ) \
        .when(
            lambda: the_outage_told(evidence, measured)
        ) \
        .then(
            does_not_say("were read up to")
        )


@pytest.mark.unit
def test_a_metrics_gap_of_a_walk_that_read_the_logs_only_narrowed_is_not_said_to_have_read_none(
) -> None:
    # A read narrowed to a text is a read, and what it returned is the
    # service's own account: told no logs were read, a model sets aside lines
    # Argus did see. It returned none that reach in, and no whole read ended
    # anywhere.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(log_lines=[], log_reading_ended=None,
                                           logs_narrowed_to=[SOME_NARROWING]),
            measured := a_measured_incident(back_to_normal_at=None, metrics_stopped_at=ONSET)
        ) \
        .when(
            lambda: the_outage_told(evidence, measured)
        ) \
        .then(all_of(
            says_on_one_line("No log line read reaches into it",
                             f'Some reads asked only for lines containing "{SOME_NARROWING}"'),
            does_not_say("No logs were read"),
            does_not_say("were read up to"),
            does_not_say("were read whole up to")))


@pytest.mark.unit
def test_a_metrics_gap_of_a_walk_that_narrowed_a_read_says_where_the_whole_reading_ended(
) -> None:
    # Only a whole read speaks to what is absent: a line a narrowed read did
    # not return may still have been logged, so the reading said to have ended
    # is the whole reads'.
    some_evidence = an_evidence_bundle(
        log_lines=[f"{to_iso(ONSET + timedelta(minutes=5))} WARN io-shop: some warning"],
        logs_narrowed_to=[SOME_NARROWING])

    Scenario() \
        .given(
            evidence := some_evidence.model_copy(
                update={"log_reading_ended": some_evidence.alerted_at + timedelta(minutes=2)}),
            measured := a_measured_incident(back_to_normal_at=None, metrics_stopped_at=ONSET)
        ) \
        .when(
            lambda: the_outage_told(evidence, measured)
        ) \
        .then(all_of(
            says_on_one_line("The logs were read whole up to",
                             f"{{{LOG_READING_ENDED_FIGURE}}}",
                             " - nothing after that was read whole."),
            does_not_say("The logs were read up to")))


@pytest.mark.unit
def test_a_line_a_narrowed_read_returned_past_the_whole_reading_is_said_beside_it() -> None:
    # A narrowed read reaching past the last whole one returns lines past where
    # the whole reading ended - which "nothing after that was read" would
    # contradict, and a model told both believes one. Said of the whole reads,
    # and the narrowing said beside it.
    some_evidence = an_evidence_bundle(logs_narrowed_to=[SOME_NARROWING])
    some_whole_reading_end = some_evidence.alerted_at + timedelta(minutes=2)
    some_line_past_it = (f"{to_iso(some_whole_reading_end + timedelta(minutes=5))} "
                         f"ERROR io-shop: {SOME_NARROWING}")

    Scenario() \
        .given(
            evidence := some_evidence.model_copy(
                update={"log_entries": a_log_of(some_line_past_it),
                        "log_reading_ended": some_whole_reading_end}),
            measured := a_measured_incident(back_to_normal_at=None, metrics_stopped_at=ONSET)
        ) \
        .when(
            lambda: the_outage_told(evidence, measured)
        ) \
        .then(
            says_on_one_line("reach into it until",
                             "The logs were read whole up to",
                             "nothing after that was read whole",
                             f'Some reads asked only for lines containing "{SOME_NARROWING}"')
        )


@pytest.mark.unit
@pytest.mark.parametrize(("narrowed_to", "said"), [
    ([SOME_NARROWING], f'"{SOME_NARROWING}"'),
    ([SOME_NARROWING, ANOTHER_NARROWING], f'"{SOME_NARROWING}" or "{ANOTHER_NARROWING}"'),
    ([SOME_NARROWING, ANOTHER_NARROWING, A_THIRD_NARROWING],
     f'"{SOME_NARROWING}", "{ANOTHER_NARROWING}" or "{A_THIRD_NARROWING}"')
], ids=["one-text", "two-texts", "three-texts"])
def test_a_metrics_gap_of_a_walk_that_narrowed_reads_says_a_line_they_left_out_may_be_logged(
        narrowed_to: list[str], said: str) -> None:
    # A narrowed read's lines are true, and its silence is not: a line without
    # the text was never asked for. Told only where the reading ended, a model
    # reads the absence of a line as the service not having logged it.
    some_evidence = an_evidence_bundle(
        log_lines=[f"{to_iso(ONSET + timedelta(minutes=5))} WARN io-shop: some warning"],
        logs_narrowed_to=narrowed_to)

    Scenario() \
        .given(
            evidence := some_evidence.model_copy(
                update={"log_reading_ended": some_evidence.alerted_at + timedelta(minutes=2)}),
            measured := a_measured_incident(back_to_normal_at=None, metrics_stopped_at=ONSET)
        ) \
        .when(
            lambda: the_outage_told(evidence, measured)
        ) \
        .then(
            says_on_one_line(f"Some reads asked only for lines containing {said}: a line "
                             f"they did not return may still have been logged.")
        )


@pytest.mark.unit
def test_a_metrics_gap_of_a_walk_that_narrowed_no_read_says_nothing_of_narrowing() -> None:
    some_evidence = an_evidence_bundle(
        log_lines=[f"{to_iso(ONSET + timedelta(minutes=5))} WARN io-shop: some warning"],
        logs_narrowed_to=[])

    Scenario() \
        .given(
            evidence := some_evidence.model_copy(
                update={"log_reading_ended": some_evidence.alerted_at + timedelta(minutes=2)}),
            measured := a_measured_incident(back_to_normal_at=None, metrics_stopped_at=ONSET)
        ) \
        .when(
            lambda: the_outage_told(evidence, measured)
        ) \
        .then(all_of(
            says_on_one_line("The logs were read up to", " - nothing after that was read."),
            does_not_say("read whole"),
            does_not_say("Some reads asked only for lines containing")))


@pytest.mark.unit
def test_the_broken_stretch_is_printed_between_both_of_its_endpoints() -> None:
    # A duration printed beside one of its ends invites the subtraction and
    # loses it. The alert is not the onset - they differ by however long the
    # rule took to trip - so a reader taking the difference between the alert
    # and the recovery gets a number Argus never reported. A stated endpoint
    # disagreeing with a stated value is the defect these measurements were
    # corrected for, one field further on.
    Scenario() \
        .given(
            an_incident_that_recovered := a_measured_incident(
                onset_at=ONSET, back_to_normal_at=RECOVERED_AT)
        ) \
        .when(
            lambda: the_outage_told(an_evidence_bundle(), an_incident_that_recovered)
        ) \
        .then(all_of(
            says(to_iso(ONSET)),
            says(to_iso(RECOVERED_AT)),
            says("the onset")
        ))


@pytest.mark.unit
def test_a_stretch_dated_from_the_alert_says_that_is_where_it_was_dated_from() -> None:
    # No onset was measured, so the stretch begins at the alert - which is the
    # wrong end, late by however long the rule took to trip. Printed without
    # saying so it is indistinguishable from a measured onset, and the reader
    # would take a short outage for a fact rather than for the artefact of a
    # missing measurement.
    Scenario() \
        .given(
            an_incident_with_no_onset := a_measured_incident(onset_at=None)
        ) \
        .when(
            lambda: the_outage_told(an_evidence_bundle(), an_incident_with_no_onset)
        ) \
        .then(says("no onset could be measured"))


@pytest.mark.unit
def test_the_brief_says_the_document_says_how_the_service_did_where_a_log_line_reaches_in(
) -> None:
    # Given the bound as a figure, steps carried it and root causes and lessons
    # still said the shop "kept serving" without it, two to four of five. Told
    # the document says it itself, from an answer of the model's, none did.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(log_lines=[
                f"{to_iso(ONSET + timedelta(minutes=4))} WARN io-shop: dont care"])
        ) \
        .when(
            lambda: the_outage_told(evidence, a_measured_incident(back_to_normal_at=None,
                                                                  metrics_stopped_at=ONSET))
            ) \
            .then(
                says_on_one_line("How the service did over that stretch is said by the document "
                                 "itself, from your answer to logs_show_serving_as_before: say "
                                 "nothing of it anywhere else.")
        )


@pytest.mark.unit
def test_the_brief_says_to_cite_the_log_lines_reaching_in_for_nobody_seeing_anything_wrong(
) -> None:
    # Told to say nothing of how the service did anywhere but the answer, a
    # chain's first step still said what the lines show, four of five: what
    # shows nobody using it saw anything wrong is those lines, and every step
    # cites its evidence. Told to cite them for it without saying what they
    # show, none did.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(log_lines=[
                f"{to_iso(ONSET + timedelta(minutes=4))} WARN io-shop: dont care"])
        ) \
        .when(
            lambda: the_outage_told(evidence, a_measured_incident(back_to_normal_at=None,
                                                                  metrics_stopped_at=ONSET))
            ) \
            .then(
                says_on_one_line("say nothing of it anywhere else.",
                                 "Where the chain's first step says nobody using the service saw "
                                 "anything wrong, cite those log lines for it without saying what "
                                 "they show.")
        )


@pytest.mark.unit
@pytest.mark.parametrize("log_lines", [
    [f"{to_iso(ONSET - timedelta(minutes=4))} WARN io-shop: dont care"],
    []
], ids=["none-reaching-in", "none-read"])
def test_the_brief_says_nothing_is_known_of_the_service_where_no_log_line_reaches_in(
        log_lines: list[str]) -> None:
    # The document says how the service did there only from lines that reach
    # in. With none, a model told nothing of that stretch is free to say the
    # shop kept serving - unbounded, which is what the bound was there to stop.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(log_lines=log_lines, log_reading_ended=None)
        ) \
        .when(
            lambda: the_outage_told(evidence, a_measured_incident(back_to_normal_at=None,
                                                                  metrics_stopped_at=ONSET))
            ) \
            .then(
                says_on_one_line("Nothing is known of how the service did over that stretch: "
                                 "say nothing of it.")
        )


@pytest.mark.unit
@pytest.mark.parametrize(("memory_unread", "says_it"), [(True, says), (False, does_not_say)])
def test_an_alarm_disproven_over_a_memory_nobody_read_is_told_so(
    *, memory_unread: bool, says_it: Callable[[str], Assertion[list[str]]]
) -> None:
    measured = a_measured_incident(onset_at=None).model_copy(
        update={"memory_unread": memory_unread}
    )

    Scenario() \
        .given(evidence := an_evidence_bundle(onset_at=None, disproven=True)) \
        .when(lambda: the_outage_told(evidence, measured)) \
        .then(says_it("The memory in use was not reported in every minute"))

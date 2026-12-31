"""What the model is asked.

The model is handed the incident and the figures Argus already computed, and
asked only for the parts prose can carry. Handed half an incident it will
explain the half it was shown, fluently, and nothing downstream can tell that
from an explanation of the whole. So each section of the brief has its own
suite, and what is held here is the brief they make: that every section is in
it, in order, the lines that belong to none, and what is said nowhere in it.

It writes no figure itself. Every figure in the document is measured, and a
model's restatement of one - rounded, worked out again, or spelled out in words -
is not a second opinion but a second answer nobody can tell apart from the
first. So every figure it is shown carries a name after it, and it writes the
name where the figure goes; code writes the figure in.

Every instant it reads is to the second and every span is in words. The record
keeps what it measured, because the timeline is sorted on it, but a model told
"0.10 hours" or six digits past the second either does the arithmetic or
repeats the figure, and neither is its job.

The three asks are separate functions because they are separate situations. The
opening one states the incident. A refusal rides on the tool call it refuses,
because a provider that has seen a call expects its result next. And where
there was no call to refuse, the incident is put again from the start - the
only shape left, and the one this file exists to keep distinct from the other.
"""

from __future__ import annotations

import re
from datetime import timedelta

import pytest
from agent_runtime import ToolCall, ToolResults, Transcript, Turn, fenced
from argus_testkit import Assertion, Scenario, all_of, the_answer_was
from conversation_contract import Standing, Weighing
from core import parse_iso, to_iso
from evidence_contract import ChangeEvent, ChangeKind
from grounded_writing import Figure, names_in
from investigation_contract import ChannelReading
from mitigation_contract import ActionProgress, Verdict
from postmortem_writing import DeploymentChangesRecord
from postmortem_writing.answer import SUBMIT_TOOL_NAME, SubmittedPostmortem
from postmortem_writing.estimate import (
    DemandLevels,
    ErrorRates,
    LatencyLevels,
    LoadLevels,
    RuleSeriesLevels,
    Unmeasured,
)
from postmortem_writing.evidence import IncidentEvidence
from postmortem_writing.evidence_told import the_evidence_told
from postmortem_writing.figures import (
    ARGUS_STOPPED_FIGURE,
    HELD_FIGURE,
    LOGS_REACH_UNTIL_FIGURE,
    figures_of,
    named,
    the_finding_named,
)
from postmortem_writing.figures_written import with_figures_written
from postmortem_writing.harm_told import the_harm_told
from postmortem_writing.log_groups import grouped
from postmortem_writing.measuring import Measurements
from postmortem_writing.outage_told import the_outage_told
from postmortem_writing.paging_told import the_paging_told
from postmortem_writing.prompting import figures_shown, opening_ask, opening_ask_again, rejecting
from postmortem_writing.record_told import the_record_told

from postmortem_writing_test.framework.builders import (
    AN_HOUR,
    ENDED_AT,
    ONSET,
    RECOVERED_AT,
    STARTED_AT,
    a_candidate,
    a_change,
    a_lead,
    a_log_of,
    a_measured_incident,
    a_resolution,
    a_submission_of,
    a_timeline_entry,
    an_action,
    an_answer,
    an_evidence_bundle,
)
from postmortem_writing_test.framework.telling import (
    HOW_MUCH_LONGER_REQUESTS_TOOK,
    REQUESTS_TOOK_LONGER,
    THE_SERIES_AS_THE_HARM,
    WHAT_AN_UNREAD_METRIC_IS_CALLED,
    does_not_say,
    says,
    says_on_one_line,
    says_once,
    what_was_said,
)

SOME_FAULT = "you answered without calling submit_postmortem"

# What a lead nobody weighed is said to be, and where people wrote - words
# rather than sentences, so the prose around them is free to be improved.
WHAT_AN_UNWEIGHED_LEAD_IS_CALLED = "never weighed"

THE_THREAD = "thread"

WHEN_A_LEAD_WAS_WEIGHED = "before anything was tried"

# What the alert's own words are introduced as, where its sender wrote any.
WHAT_THE_ALERT_SAID = "What the alert said"

# What a shop's integrity check reports, in its own words: two counts and an
# amount.
SOME_FINDING = ("240 of 240 shopper totals do not reconcile with the purchases behind "
                "them. The widest is short by 1,297.31.")

# A clock time carrying a fraction of a second, in either separator ISO allows.
A_TIME_FINER_THAN_THE_SECOND = re.compile(r"\d{2}:\d{2}:\d{2}[.,]\d")

# Error rates in each relation to their baseline that the prompt tells apart.
ERRORS_THAT_STAYED_FLAT = ErrorRates(baseline=0.02, while_broken=0.02, at_its_worst=0.03,
                                     usual_ceiling=0.03, usual_worst=0.05)

ERRORS_THAT_ROSE = ErrorRates(baseline=0.02, while_broken=0.30, at_its_worst=0.34,
                              usual_ceiling=0.03, usual_worst=0.05)

# A series that moved, for the cases about how it is told rather than what it did.
SOME_RULE_SERIES = RuleSeriesLevels(baseline=0.95, while_broken=0.4,
                                    at_its_worst=0.38, worse_when="below")

# How long the slowest request in twenty took, far past anything the calm
# reached: the latency of a service a rule watching its memory paged about.
A_LATENCY_THAT_DEPARTED = LatencyLevels(quantile="p95", baseline=215, while_broken=576,
                                        at_its_worst=1449, departed=True)

# And one that went no slower than the calm went on its own.
A_LATENCY_THAT_HELD = LatencyLevels(quantile="p50", baseline=45, while_broken=46,
                                    at_its_worst=46, departed=False)


@pytest.mark.unit
def test_the_brief_carries_every_section_whole_and_in_order() -> None:
    # Each section has a suite of its own, which passes whether or not the
    # model is ever shown it: left out here, the model would write up an
    # incident with no word of it, and nothing after this would notice.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(),
            measured := a_measured_incident()
        ) \
        .when(
            lambda: opening_ask(evidence, measured)
        ) \
        .then(
            _says_in_order(the_paging_told(evidence, measured),
                           the_outage_told(evidence, measured),
                           the_harm_told(evidence, measured),
                           the_evidence_told(evidence, measured),
                           the_record_told(evidence, measured))
        )


@pytest.mark.unit
def test_the_model_is_told_everything_the_walk_produced() -> None:
    # A model asked to explain an incident it was shown half of will explain
    # the half it was shown, confidently.
    some_alert = "checkout error rate above threshold"
    some_timeline_line = "mitigating at 12:12"
    some_candidate = "flag toggle on checkout-fallback - confirmed"
    some_action = "disabled checkout-fallback restored - confirmed"
    some_log_line = "ERROR checkout: fallback unavailable"
    some_logged_at = to_iso(ONSET)

    Scenario() \
        .given(
            evidence := an_evidence_bundle(alert_title=some_alert,
                                           timeline=[a_timeline_entry(some_timeline_line)],
                                           candidates=[a_candidate(some_candidate)],
                                           actions=[an_action(some_action)],
                                           log_lines=[f"{some_logged_at} {some_log_line}"])
        ) \
        .when(
            lambda: opening_ask(evidence, a_measured_incident())
        ) \
        .then(
            says(some_alert, some_timeline_line, some_candidate, some_action,
                 some_log_line)
        )


@pytest.mark.unit
def test_the_model_is_told_what_the_alert_itself_found() -> None:
    # The alert's own finding is a measurement - how many totals were wrong, by
    # how much, since when - made by the check that paged. Shown the alert's
    # title alone, a model attributed the count and the date to the
    # Investigator's account and hedged them as unconfirmed. Each of its
    # figures carries its name, which is how the write-up states one.
    some_finding = "240 of 240 shopper totals do not reconcile with the purchases behind them"

    Scenario() \
        .given(
            evidence := an_evidence_bundle().model_copy(update={"alert_finding": some_finding})
        ) \
        .when(
            lambda: opening_ask(evidence, a_measured_incident())
        ) \
        .then(
            says_on_one_line(WHAT_THE_ALERT_SAID, the_finding_named(some_finding))
        )


@pytest.mark.unit
def test_an_alert_that_said_nothing_of_its_own_is_told_by_its_title_alone() -> None:
    # A heading over nothing tells the model there is something it has failed
    # to see.
    Scenario() \
        .given(
            evidence := an_evidence_bundle()
        ) \
        .when(
            lambda: opening_ask(evidence, a_measured_incident())
        ) \
        .then(
            does_not_say(WHAT_THE_ALERT_SAID)
        )


@pytest.mark.unit
def test_the_model_is_shown_what_the_alert_said_under_its_label() -> None:
    Scenario() \
        .given(
            evidence := an_evidence_bundle().model_copy(update={"alert_finding": SOME_FINDING})
        ) \
        .when(
            lambda: opening_ask(evidence, a_measured_incident())
        ) \
        .then(
            says_on_one_line(WHAT_THE_ALERT_SAID, "[AL1]")
        )


@pytest.mark.unit
def test_what_the_alert_said_names_its_figures_once() -> None:
    # Its figures already have the names the model writes them by - {A1} - and
    # a second set under its label would be two names for one figure.
    Scenario() \
        .given(
            evidence := an_evidence_bundle().model_copy(update={"alert_finding": SOME_FINDING})
        ) \
        .when(
            lambda: figures_shown(evidence, a_measured_incident())
        ) \
        .then(
            _names_no_figure_starting("AL1")
        )


@pytest.mark.unit
def test_a_time_alone_is_read_on_its_line_s_day_only_in_a_line_the_walk_said() -> None:
    # A line the walk said is Argus's, and says a time alone only on its own
    # day. A message written outside the walk is in its writer's words, and
    # Argus knows neither the day nor the zone of a time said in one.
    day_after_the_onset = ONSET + timedelta(days=1)

    Scenario() \
        .given(
            evidence := an_evidence_bundle(
                timeline=[a_timeline_entry("anchored on 07:44:29", at=day_after_the_onset),
                          a_timeline_entry("back by 07:44:29", at=day_after_the_onset,
                                           outside_the_walk=True)])
        ) \
        .when(
            lambda: {name: figure
                     for name, figure in figures_shown(evidence, a_measured_incident()).items()
                     if name in ("T1.2", "XW1.2")}
        ) \
        .then(
            the_answer_was({"T1.2": Figure(given="07:44:29", written="Sep 03, 07:44:29 UTC"),
                            "XW1.2": Figure(given="07:44:29", written="07:44:29")})
        )


@pytest.mark.unit
def test_a_log_group_s_minute_off_the_day_it_began_is_written_in_with_its_day() -> None:
    # The minute is Argus's, read off the line's stamp in UTC: written in bare,
    # a minute of the next day read as one of the onset's.
    some_line = f"{to_iso(ONSET + timedelta(days=1))} ERROR checkout failed"

    Scenario() \
        .given(
            evidence := an_evidence_bundle(log_lines=[some_line])
        ) \
        .when(
            lambda: figures_shown(evidence, a_measured_incident())[
                f"{grouped(a_log_of(some_line), None, ONSET.date())[0].label}.3"]
        ) \
        .then(
            the_answer_was(Figure(given="12:00", written="Sep 03, 12:00 UTC"))
        )


@pytest.mark.unit
def test_two_messages_whose_digests_start_alike_each_have_their_own_figures() -> None:
    # Under one label the two named their figures alike, and a sentence about
    # the first had a figure of the second written in. The messages, found by
    # search, are two whose digests start with the same four characters.
    some_line = f"{to_iso(ONSET)} WARN io-shop: stock queued twice"
    a_line_whose_digest_starts_alike = (f"{to_iso(ONSET + timedelta(minutes=1))} "
                                        f"WARN io-shop: stock created first")

    Scenario() \
        .given(
            evidence := an_evidence_bundle(
                log_lines=[some_line, a_line_whose_digest_starts_alike])
        ) \
        .when(
            lambda: [figures_shown(evidence, a_measured_incident())[f"{group.label}.3"].given
                     for group in grouped(a_log_of(some_line, a_line_whose_digest_starts_alike),
                                          None, ONSET.date())]
        ) \
        .then(
            the_answer_was([f"{ONSET:%H:%M}", f"{ONSET + timedelta(minutes=1):%H:%M}"])
        )


@pytest.mark.unit
def test_a_change_only_argus_read_is_told_as_not_the_investigator_s() -> None:
    # Listed among the investigation's own reads with nothing to tell them
    # apart, a flag only Argus's own read of the flag history found was
    # credited to the Investigator - as ruled out, set aside, or picked over.
    the_flag_both_read = a_change(reference="monthly-spend-feature",
                                  occurred_at="2026-09-02T11:59:00Z")
    the_flag_only_argus_read = a_change(reference="an-unrelated-feature",
                                        occurred_at="2026-09-02T12:04:00Z")

    Scenario() \
        .given(
            evidence := an_evidence_bundle(
                changes=[the_flag_both_read, the_flag_only_argus_read]
            ).model_copy(update={"changes_the_walk_alone_read": [the_flag_only_argus_read],
                                 "deploys_reading": ChannelReading.READ})
        ) \
        .when(
            lambda: opening_ask(evidence, a_measured_incident())
        ) \
        .then(all_of(
            says_on_one_line("[P2]", "an-unrelated-feature",
                             "found only by Argus's read of the flag provider's history"),
            says_once("found only by Argus's read of the flag provider's history"),
            # Who found it, and no more. Told also that the Investigator's read
            # did not return it - a read that ended at the onset by design - a
            # write-up repeated that as the Investigator's failing, and the
            # check refusing the Investigator named beside such a change
            # refused it.
            does_not_say("did not return it")
        ))


@pytest.mark.unit
def test_a_deployment_whose_diff_lists_every_file_leaves_the_rest_as_they_were() -> None:
    # The write-up called the scrape side Code-Fix's unverified reading three
    # times, though D1 listed every file the deploy changed and the scrape
    # configuration was not among them: under the revision before, the scrape
    # collected, so it selected what it always had. Said where the diff lists
    # every file, and only there - one cut short leaves the rest unknown.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(deployment_changes=[
                DeploymentChangesRecord(revision="7c3ca00", said=["some line"],
                                        lists_every_file=True),
                DeploymentChangesRecord(revision="1a2b3c4", said=["another line"],
                                        lists_every_file=False)])
        ) \
        .when(
            lambda: opening_ask(evidence, a_measured_incident())
        ) \
        .then(all_of(
            says("A file [D1] does not list is as it was at the revision [D1] compares "
                 "against."),
            does_not_say("A file [D2] does not list")
        ))


@pytest.mark.unit
@pytest.mark.parametrize(("working", "said"), [
    ("{R1.3 / R1.1}", "4.5 times"),
    ("{R1.3 - R1.1}", "4200/min"),
    ("{R2.3 - R2.1}", "75.0 percentage points")
], ids=["load-ratio", "load-difference", "cpu-difference"])
def test_a_confirmed_demand_saturation_s_rows_are_worked_with_as_what_they_measure(
        working: str, said: str) -> None:
    # Taken as any evidence's, the rows' figures had no kind: the model's
    # "{R1.3 / R1.1}" - how many times the load rose - was refused, and the
    # root cause said "far above its usual level" instead.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(
                candidates=[a_candidate("dont care", failure_mode="demand-saturation",
                                        tested=True, result="confirmed")]),
            measured := a_measured_incident(demand=DemandLevels(
                requests=LoadLevels(before=1200, while_broken=4200, at_its_highest=5400),
                cpu_share=LoadLevels(before=0.25, while_broken=0.8, at_its_highest=1.0)))
        ) \
        .when(
            lambda: figures_shown(evidence, measured)
        ) \
        .then(
            _writes_in(SubmittedPostmortem(root_cause=f"It rose {working}."),
                       SubmittedPostmortem(root_cause=f"It rose {said}."))
        )


@pytest.mark.unit
def test_a_candidate_tried_without_a_verdict_is_said_to_have_none() -> None:
    # Tried and never judged is not "None": the brief says of it what its row
    # on the page says.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(candidates=[
                a_candidate("the model was upgraded", tested=True, result=None)])
        ) \
        .when(
            lambda: opening_ask(evidence, a_measured_incident())
        ) \
        .then(all_of(
            says_on_one_line("the model was upgraded", "no verdict recorded]"),
            does_not_say("None]")
        ))


@pytest.mark.unit
def test_a_candidate_naming_no_cause_is_said_with_only_what_became_of_it() -> None:
    # It has no failure mode and no confidence, and said as "None" they read as
    # values the Investigator gave it.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(candidates=[
                a_candidate("nothing in the record points at a cause",
                            confidence=None).model_copy(update={"failure_mode": None})])
        ) \
        .when(
            lambda: opening_ask(evidence, a_measured_incident())
        ) \
        .then(all_of(
            says("[C1] nothing in the record points at a cause [never tried]"),
            does_not_say("[None"),
            does_not_say("confidence None")
        ))


@pytest.mark.unit
def test_the_model_is_told_which_change_the_document_states_set_it_off() -> None:
    # Told only that "the document states the trigger itself", write-ups still
    # opened the root cause with the change: nothing they were shown said which
    # change the document names, so the sentence pointed at nothing. Named, and
    # nothing more: a root cause that names the change on its way to the
    # mechanism is right, and "do not open with it" contradicted the brief.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(
                candidates=[a_candidate("dont care", subject="checkout-v2",
                                        from_state="off", to_state="on",
                                        tested=True, result=Verdict.CONFIRMED)],
                changes=[ChangeEvent(kind=ChangeKind.FLAG_TOGGLE,
                                     occurred_at=parse_iso("2026-09-02T11:59:52Z"),
                                     reference="checkout-v2", summary="dont care")])
        ) \
        .when(
            lambda: opening_ask(evidence, a_measured_incident())
        ) \
        .then(
            all_of(
                says_on_one_line("already states what set it off", "[P1]"),
                does_not_say("Do not open")
            )
        )


@pytest.mark.unit
@pytest.mark.parametrize(("span", "in_words"), [
    (timedelta(minutes=6), "6 minutes"),
    (timedelta(hours=2), "2 hours"),
    (timedelta(hours=1, minutes=15), "1 hour 15 minutes"),
    (timedelta(minutes=14, seconds=40), "14 minutes 40 seconds"),
    (timedelta(seconds=20), "20 seconds"),
    (timedelta(microseconds=500), "less than a second"),
    (timedelta(days=1, minutes=1), "1 day 1 minute"),
    (timedelta(days=6, hours=23, minutes=59), "6 days 23 hours 59 minutes"),
    (timedelta(days=7, seconds=40, microseconds=662_789), "7 days 40 seconds")
])
def test_a_span_is_told_in_days_hours_and_minutes(span: timedelta, in_words: str) -> None:
    # Never as a fraction of an hour: "0.10 hours" is six minutes a reader has
    # to work out, and a model handed it works it out or repeats it. Exact to
    # the second, like every instant the model reads, and in whole units only -
    # nothing is "2 hours 0 minutes". The model is given the measurement, not a
    # rounding of it - and its name, to state it by.
    Scenario() \
        .given(
            an_incident_held_that_long := a_measured_incident(
                time_to_close_in_hours=span / AN_HOUR)
        ) \
        .when(
            lambda: opening_ask(an_evidence_bundle(), an_incident_held_that_long)
        ) \
        .then(
            says(f"held the incident for {in_words} {{{HELD_FIGURE}}},")
        )


@pytest.mark.unit
def test_how_long_argus_held_the_incident_is_said_as_nothing_but_that() -> None:
    # Not as the end of the response - a walk that recommends or mitigates
    # goes on to Code-Fix after it - nor as an ending, since an escalated
    # incident has not ended, nor as its last change of status, since a person
    # can resolve it after.
    Scenario() \
        .when(
            lambda: opening_ask(an_evidence_bundle(), a_measured_incident())
        ) \
        .then(all_of(
            says(f"{{{ARGUS_STOPPED_FIGURE}}}. That is not how long the fault lasted"),
            does_not_say("how long the response took"),
            does_not_say("the incident's ending"),
            does_not_say("status last changed")
        ))


@pytest.mark.unit
def test_how_long_argus_held_a_disproven_alarm_is_not_set_against_a_fault() -> None:
    # There was no fault to have lasted.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(onset_at=None, disproven=True)
        ) \
        .when(
            lambda: opening_ask(evidence, a_measured_incident(onset_at=None))
        ) \
        .then(all_of(
            says(f"{{{ARGUS_STOPPED_FIGURE}}}. That is not how long Argus went on working"),
            does_not_say("how long the fault lasted")
        ))


@pytest.mark.unit
def test_a_disproven_alarm_is_told_as_not_broken_and_as_nothing_it_cost() -> None:
    # Told the service was broken from the alert for at least the seconds Argus
    # held it, with its error rate unmeasured, a model was told of a fault the
    # window had just ruled out. Every figure of what a fault cost goes with it,
    # measured or not: there was no fault to cost.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(onset_at=None, disproven=True),
            measured := a_measured_incident(onset_at=None, back_to_normal_at=None,
                                            rule_series=SOME_RULE_SERIES)
        ) \
        .when(
            lambda: opening_ask(evidence, measured)
        ) \
        .then(all_of(
            says("Not broken: the alarm was disproven - no minute of the window Argus read "
                 "departed from the service's baseline, so there is no onset, duration or "
                 "impact to report."),
            does_not_say("Broken from"),
            does_not_say("Error rate:"),
            does_not_say("paging rule"),
            does_not_say("Customer loss:")
        ))


@pytest.mark.unit
def test_a_rule_is_told_as_firing_never_as_paging() -> None:
    # "Paged" is what happens to a person. A brief that said "the paging rule"
    # had a write-up say "the alert paged" in its chain and "nobody was paged"
    # in its assumptions, of the same incident - one word, two meanings.
    Scenario() \
        .given(
            an_incident_a_waiting_rule_fired_for := a_measured_incident(
                rule_waits=timedelta(minutes=5), rule_series=SOME_RULE_SERIES)
        ) \
        .when(
            lambda: opening_ask(an_evidence_bundle(), an_incident_a_waiting_rule_fired_for)
        ) \
        .then(
            all_of(
                says("The alert rule waits", "which its alert rule evaluates"),
                does_not_say("paging"),
                does_not_say("that paged")
            )
        )


@pytest.mark.unit
def test_no_instant_is_told_finer_than_the_second() -> None:
    # The record keeps its microseconds, because the timeline is sorted on
    # them. The model is told none of them: a fraction of a second is precision
    # no postmortem has a use for, and six more digits in every instant it reads.
    some_fraction_of_a_second = timedelta(microseconds=123_456)
    some_change_dated_finer_than_the_second = a_change(
        occurred_at=(ONSET - timedelta(minutes=1) + some_fraction_of_a_second).isoformat())

    Scenario() \
        .given(
            evidence := an_evidence_bundle(started_at=STARTED_AT + some_fraction_of_a_second,
                                           ended_at=ENDED_AT + some_fraction_of_a_second,
                                           changes=[some_change_dated_finer_than_the_second]),
            measured := a_measured_incident(onset_at=ONSET + some_fraction_of_a_second,
                                            back_to_normal_at=(
                                                RECOVERED_AT + some_fraction_of_a_second
                                            ))
        ) \
        .when(
            lambda: opening_ask(evidence, measured)
        ) \
        .then(all_of(
            says(to_iso(STARTED_AT + some_fraction_of_a_second),
                 to_iso(ENDED_AT + some_fraction_of_a_second)),
            _tells_no_instant_finer_than_the_second()
        ))


@pytest.mark.unit
def test_a_rise_nobody_could_measure_is_said_to_be_unmeasured_rather_than_flat() -> None:
    # The prompt has to say which of the two happened. An incident whose
    # metrics could not be read, described to the model as one where nothing
    # rose, gets prose explaining why a service that was fine had an outage -
    # and the prose will be fluent, because it always is.
    #
    # And said as the metrics' gap rather than the record's. Told the error rate
    # was not known, a model that had cited the shop's own warned rate from its
    # logs wrote that no error rate existed, and asked for the logs it had
    # already read to be reviewed.
    Scenario() \
        .given(
            an_incident_whose_metrics_could_not_be_read := a_measured_incident(
                error_rates=None)
        ) \
        .when(
            lambda: opening_ask(an_evidence_bundle(),
                                an_incident_whose_metrics_could_not_be_read)
        ) \
        .then(all_of(
            says("Error rate: not measured by the metrics"),
            does_not_say("not known")))


@pytest.mark.unit
def test_an_incident_none_of_whose_metrics_could_be_read_is_told_its_unread_deploys_are_by_design(
) -> None:
    # Where no minute of the metrics came back and the alert gave no time
    # either, there is nothing to look back from, so the walk read no deploys or
    # logs and escalated. Never told it, a write-up listed the reads it never
    # made as what went wrong - which the document already says.
    #
    # Not told to leave them unsaid: a step of the chain says what it could not
    # rule out, and these are why.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(escalated=True),
            an_incident_whose_metrics_could_not_be_read := a_measured_incident(
                error_rates=None, onset_at=None).model_copy(
                    update={"error_rates_unmeasured": Unmeasured.NOTHING_READ})
        ) \
        .when(
            lambda: opening_ask(evidence, an_incident_whose_metrics_could_not_be_read)
        ) \
        .then(all_of(
            says("no time from the alert, there was nothing to look back from"),
            says("do not list it as something that went wrong"),
            says("belongs in the action items"),
            does_not_say("do not say it again")
        ))


@pytest.mark.unit
@pytest.mark.parametrize("why", [Unmeasured.NO_MINUTE_IN_THE_HOUR_BEFORE_THE_ONSET,
                                 Unmeasured.NO_MINUTE_WHILE_BROKEN])
def test_metrics_that_were_read_are_never_said_to_be_unreadable(why: Unmeasured) -> None:
    # Told as metrics that could not be read, an incident whose read returned
    # six hours of minutes - every one of them after an onset a week earlier -
    # was written up as a monitoring outage.
    Scenario() \
        .given(
            an_incident_whose_metrics_were_read := a_measured_incident(
                error_rates=None).model_copy(update={"error_rates_unmeasured": why})
        ) \
        .when(
            lambda: opening_ask(an_evidence_bundle(), an_incident_whose_metrics_were_read)
        ) \
        .then(
            does_not_say(WHAT_AN_UNREAD_METRIC_IS_CALLED)
        )


@pytest.mark.unit
@pytest.mark.parametrize("why", list(Unmeasured))
def test_no_reason_an_error_rate_went_unmeasured_says_it_is_not_known(why: Unmeasured) -> None:
    # Over every reason there is, so a reason added later cannot bring the
    # phrase back: what is missing is the metrics' figure, and the record may
    # hold the service's own word on its rate elsewhere.
    Scenario() \
        .given(
            an_incident_measured_without_error_rates := a_measured_incident(
                error_rates=None).model_copy(update={"error_rates_unmeasured": why})
        ) \
        .when(
            lambda: opening_ask(an_evidence_bundle(), an_incident_measured_without_error_rates)
        ) \
        .then(
            does_not_say("not known")
        )


@pytest.mark.unit
def test_where_nothing_failed_and_the_rule_watched_no_latency_the_slower_requests_are_told(
) -> None:
    # The rule watched the shop's memory, every request succeeded, and requests
    # took six times as long - which no line of the brief said, so a write-up
    # told only the memory and the failed requests headlined that nobody using
    # the shop saw anything wrong. The latency that departed is what they saw.
    Scenario() \
        .given(
            an_incident_that_only_slowed := a_measured_incident(
                error_rates=ERRORS_THAT_STAYED_FLAT, rule_series=SOME_RULE_SERIES,
                latency=[A_LATENCY_THAT_DEPARTED, A_LATENCY_THAT_HELD])
        ) \
        .when(
            lambda: opening_ask(an_evidence_bundle(), an_incident_that_only_slowed)
        ) \
        .then(all_of(
            says_on_one_line(REQUESTS_TOOK_LONGER, "p95",
                             "{latency_p95_before}", "{latency_p95_while_broken}",
                             "{latency_p95_at_worst}"),
            says_on_one_line(THE_SERIES_AS_THE_HARM, HOW_MUCH_LONGER_REQUESTS_TOOK),
            does_not_say("{latency_p50_before}")
        ))


@pytest.mark.unit
def test_an_incident_with_no_rules_series_is_told_nothing_of_one() -> None:
    # Not a line saying the series sat at nothing: an incident paged by a rule
    # watching no series of its own has none to report.
    Scenario() \
        .given(
            an_incident_paged_on_the_error_rate := a_measured_incident(rule_series=None)
        ) \
        .when(
            lambda: opening_ask(an_evidence_bundle(), an_incident_paged_on_the_error_rate)
        ) \
        .then(
            does_not_say("paging rule")
        )


@pytest.mark.unit
def test_an_incident_never_back_to_normal_is_given_as_a_lower_bound_to_its_close() -> None:
    # A duration cut short by the incident closing and a duration measured to the
    # service back to normal carry the same kind of number and mean different
    # things. Said alike, the model reports a figure nobody measured - which is
    # the unmarked substitution this whole change exists to end.
    Scenario() \
        .given(
            an_incident_still_broken := a_measured_incident(back_to_normal_at=None)
        ) \
        .when(
            lambda: opening_ask(an_evidence_bundle(), an_incident_still_broken)
        ) \
        .then(all_of(
            says("not back to normal by",
                 f"{{{ARGUS_STOPPED_FIGURE}}}, so it was broken for at least"),
            says("at least"),
            does_not_say("when the incident was closed")
        ))


@pytest.mark.unit
def test_an_incident_whose_metrics_are_still_missing_is_not_said_to_have_closed() -> None:
    # Where Argus stopped is not where the incident did. An escalated incident
    # whose blind stretch was still running was told to the model as "still
    # unobserved when the incident closed", and the write-up said the incident
    # had closed - over a period nobody could see that had not ended.
    Scenario() \
        .given(
            an_incident_nobody_could_see := a_measured_incident(
                back_to_normal_at=None, metrics_stopped_at=ONSET)
        ) \
        .when(
            lambda: opening_ask(an_evidence_bundle(), an_incident_nobody_could_see)
        ) \
        .then(all_of(
            says("the metrics had still not resumed by", f"{{{ARGUS_STOPPED_FIGURE}}}. That is"),
            does_not_say("when the incident closed")
        ))


@pytest.mark.unit
def test_an_action_with_a_way_back_is_told_it_can_be_put_back() -> None:
    # The document's Resolution says it of every action, and the brief said
    # nothing. Left to guess, a model called a restart reversible under what went
    # well, a section away from a row calling it irreversible - and both were
    # the wrong word: those two name the autonomy tier, which a restart is on
    # the safe side of. What the record holds is whether there is anything to
    # put back.
    some_action = "restart-service on io-shop"

    Scenario() \
        .given(
            evidence := an_evidence_bundle(actions=[an_action(some_action)])
        ) \
        .when(
            lambda: opening_ask(evidence, a_measured_incident())
        ) \
        .then(all_of(
            says(f"{some_action} (can be put back)"),
            does_not_say("irreversible")))


@pytest.mark.unit
def test_an_action_with_no_way_back_is_told_so_once_by_its_standing() -> None:
    # Its standing is "nothing to put back" whenever it has no way back, so the
    # same words in brackets beside the action said it twice on one line.
    some_action = "restart-service on io-shop"

    Scenario() \
        .given(
            evidence := an_evidence_bundle(actions=[
                an_action(some_action, standing="nothing to put back",
                          has_a_way_back=False)])
        ) \
        .when(
            lambda: opening_ask(evidence, a_measured_incident())
        ) \
        .then(all_of(
            says(f"{some_action} - "),
            does_not_say("(nothing to put back)"),
            does_not_say("irreversible")))


@pytest.mark.unit
@pytest.mark.parametrize(("progress", "came_to"),
                         [(ActionProgress.PERFORMED, "not judged"),
                          (ActionProgress.NOT_PERFORMED, "not taken")],
                         ids=["stopped-while-watched", "stopped-before-the-write"])
def test_an_action_a_person_s_ending_stopped_is_told_in_the_page_s_words(
        progress: ActionProgress, came_to: str) -> None:
    # The Resolution says "not judged", or "not taken" where nothing was done;
    # the brief said the raw "stopped", and the write-up was written from
    # different words than the page it sits on.
    some_action = "dont care"

    Scenario() \
        .given(
            evidence := an_evidence_bundle(actions=[
                an_action(some_action, verdict=Verdict.STOPPED,
                          standing="dont care standing").model_copy(
                    update={"progress": progress})])
        ) \
        .when(
            lambda: opening_ask(evidence, a_measured_incident())
        ) \
        .then(all_of(
            says(f"- {came_to}, dont care standing"),
            does_not_say("- stopped,")))


@pytest.mark.unit
def test_an_incident_back_to_normal_is_given_as_back_to_normal_rather_than_recovered() -> None:
    # Where the impact ends is where the service was back inside its usual range,
    # which is not where Mitigation saw it fall off the incident's level - and
    # "recovered" is Mitigation's word for that one.
    Scenario() \
        .given(
            an_incident_that_came_back := a_measured_incident(back_to_normal_at=RECOVERED_AT)
        ) \
        .when(
            lambda: opening_ask(an_evidence_bundle(), an_incident_that_came_back)
        ) \
        .then(all_of(
            says("when the metrics show it back to normal"),
            does_not_say("show it recovered")
        ))


@pytest.mark.unit
def test_an_end_a_person_reported_is_given_as_their_report_under_its_line() -> None:
    # Told the end only as back to normal, a model credits it to the metrics.
    # Told nothing of how to take a report, one called it unverified and asked
    # for reports like it to be checked. And with the report in before Argus had
    # judged its own action, one said it was marked resolved before that action
    # could be checked - a stop the walk makes by design.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(
                timeline=[a_timeline_entry("dont care"),
                          a_timeline_entry("dont care either", outside_the_walk=True)],
                resolution=a_resolution(RECOVERED_AT, line=1)),
            measured := a_measured_incident(back_to_normal_at=RECOVERED_AT,
                                            reported_by="Some Person")
        ) \
        .when(
            lambda: opening_ask(evidence, measured)
        ) \
        .then(all_of(
            says("when Some Person reported it resolved [XW1] - their report is the end, as "
                 "given. A report is not a hypothesis: do not test it against the rest of the "
                 "record, and do not propose checking reports like it. Argus stopping at the "
                 "report before it judged an action is the design: do not say it went "
                 "wrong."),
            does_not_say("back to normal")
        ))


@pytest.mark.unit
def test_an_incident_its_metrics_covered_says_nothing_of_a_metrics_gap() -> None:
    Scenario() \
        .given(
            an_incident_still_broken := a_measured_incident(back_to_normal_at=None)
        ) \
        .when(
            lambda: opening_ask(an_evidence_bundle(), an_incident_still_broken)
        ) \
        .then(does_not_say("unobserved"))


@pytest.mark.unit
def test_a_metrics_gap_names_the_log_lines_read_that_reach_into_it() -> None:
    # The metrics stopping is not nobody seeing. Told the stretch was one
    # "nobody could see", and the service "unobserved", a model holding the
    # shop's own warned rate through it wrote that the record could not say how
    # the shop was doing. Told only which lines reached in, one wrote that
    # nothing was known after the onset - so how far they reach is said too.
    some_line_inside = f"{to_iso(ONSET + timedelta(minutes=5))} WARN io-shop: some warning"
    its_label = grouped(a_log_of(some_line_inside), None, ONSET.date())[0].label

    Scenario() \
        .given(
            evidence := an_evidence_bundle(log_lines=[some_line_inside]),
            measured := a_measured_incident(back_to_normal_at=None, metrics_stopped_at=ONSET)
        ) \
        .when(
            lambda: opening_ask(evidence, measured)
        ) \
        .then(all_of(
            says_on_one_line("reach into it until", f"{{{LOGS_REACH_UNTIL_FIGURE}}}",
                             f"[{its_label}]"),
            does_not_say("nobody could see"),
            does_not_say("unobserved")))


@pytest.mark.unit
def test_every_figure_a_brief_with_a_split_log_names_is_one_the_answer_may_name() -> None:
    # The brief and the check each read the evidence, and one that split a log
    # where the other summed it would name figures the check refuses - so an
    # answer citing what the shop logged inside the stretch would be sent back.
    some_rate = "WARN io-shop: account page error rate at {}% over the last minute"
    some_lines = [f"{to_iso(ONSET - timedelta(minutes=6))} {some_rate.format('1.00')}",
                  f"{to_iso(ONSET - timedelta(minutes=5))} {some_rate.format('2.00')}",
                  f"{to_iso(ONSET + timedelta(minutes=5))} {some_rate.format('0.50')}"]

    Scenario() \
        .given(
            evidence := an_evidence_bundle(log_lines=some_lines),
            measured := a_measured_incident(back_to_normal_at=None, metrics_stopped_at=ONSET)
        ) \
        .when(
            lambda: (opening_ask(evidence, measured), figures_shown(evidence, measured))
        ) \
        .then(
            _names_only_figures_it_may_name()
        )


@pytest.mark.unit
def test_every_figure_a_brief_listing_minutes_after_the_act_names_may_be_named() -> None:
    # As with the split where the metrics stopped: a brief and a check that
    # read the minutes after the act differently would name figures the check
    # refuses.
    some_rate = "WARN io-shop: account page error rate at {}% over the last minute"
    some_lines = [f"{to_iso(ONSET + timedelta(minutes=1))} {some_rate.format('1.00')}",
                  f"{to_iso(ONSET + timedelta(minutes=2))} {some_rate.format('2.00')}",
                  f"{to_iso(ONSET + timedelta(minutes=5))} {some_rate.format('0.50')}",
                  f"{to_iso(ONSET + timedelta(minutes=7))} {some_rate.format('0.25')}"]

    Scenario() \
        .given(
            evidence := an_evidence_bundle(
                log_lines=some_lines,
                actions=[an_action("some action", taken_at=ONSET + timedelta(minutes=3))]),
            measured := a_measured_incident()
        ) \
        .when(
            lambda: (opening_ask(evidence, measured), figures_shown(evidence, measured))
        ) \
        .then(
            _names_only_figures_it_may_name()
        )


@pytest.mark.unit
@pytest.mark.parametrize(("evidence", "measured"), [
    (an_evidence_bundle(
        alert_title="Checkout failing on {host}",
        recorded_recovery_at=RECOVERED_AT,
        candidates=[a_candidate("the amount became the text '{amount_cents}'", tested=True,
                                result="confirmed", failure_mode="demand-saturation")],
        actions=[an_action("some action", verdict="confirmed")],
        changes=[a_change()],
        leads=[a_lead("look at {shopper_id} first")],
        recommended_action="some action nobody took",
        fix_explanation="line 12 reads {items_counted}"),
     a_measured_incident(
         error_rates=ERRORS_THAT_ROSE,
         rule_series=SOME_RULE_SERIES,
         latency=[A_LATENCY_THAT_DEPARTED, A_LATENCY_THAT_HELD],
         demand=DemandLevels(
             requests=LoadLevels(before=1200, while_broken=4200, at_its_highest=5400),
             cpu_share=LoadLevels(before=0.25, while_broken=0.8, at_its_highest=1.0)),
         rule_waits=timedelta(minutes=5),
         rule_looks_back=timedelta(minutes=5),
         rule_evaluated_every=timedelta(minutes=1))),
    (an_evidence_bundle(alert_title="Checkout failing on {host}", onset_at=None),
     a_measured_incident(onset_at=None, back_to_normal_at=None, loss=None,
                         baseline_revenue=None, engaged=None)),
    (an_evidence_bundle(alert_title="Checkout failing on {host}", disproven=True),
     a_measured_incident(error_rates=ERRORS_THAT_STAYED_FLAT))
], ids=["everything-known", "nothing-measured", "an-alarm-disproven"])
def test_every_name_a_brief_has_in_braces_is_a_figure_s_or_the_incident_s_own(
        evidence: IncidentEvidence, measured: Measurements) -> None:
    # An answer may quote a name in braces that no figure has: were it one the brief
    # wrote itself, a figure this run never measured would go out as text.
    Scenario() \
        .when(
            lambda: (opening_ask(evidence, measured), figures_shown(evidence, measured))
        ) \
        .then(
            _names_beside_its_figures_only_what_is_in(evidence)
        )


@pytest.mark.unit
def test_a_metrics_gap_leaves_each_rate_shown_to_say_what_it_covers() -> None:
    # The metrics' own line already says they measured nothing after they
    # stopped. Said of every rate shown below, it was false of the shop's own
    # logged rate - which covered the stretch - and a model told it wrote that
    # nothing said how the shop was doing.
    Scenario() \
        .given(
            measured := a_measured_incident(back_to_normal_at=None, metrics_stopped_at=ONSET)
        ) \
        .when(
            lambda: opening_ask(an_evidence_bundle(), measured)
        ) \
        .then(
            does_not_say("cover none of it")
        )


@pytest.mark.unit
def test_every_figure_the_model_may_name_is_shown_with_its_name() -> None:
    # A figure shown without its name is one the model can only restate. Every
    # figure Argus measured, and every figure the alert reported.
    Scenario() \
        .given(
            evidence := an_evidence_bundle().model_copy(update={"alert_finding": SOME_FINDING}),
            measured := a_measured_incident(error_rates=ERRORS_THAT_ROSE,
                                            rule_series=SOME_RULE_SERIES)
        ) \
        .when(
            lambda: opening_ask(evidence, measured)
        ) \
        .then(
            says(*(named(name, figure) for name, figure in figures_of(evidence, measured).items()))
        )


@pytest.mark.unit
def test_the_brief_never_names_an_answer_an_incident_whose_logs_reach_nowhere_is_not_asked(
) -> None:
    Scenario() \
        .given(
            evidence := an_evidence_bundle(log_lines=[
                f"{to_iso(ONSET - timedelta(minutes=4))} WARN io-shop: dont care"])
        ) \
        .when(
            lambda: opening_ask(evidence, a_measured_incident(back_to_normal_at=None,
                                                              metrics_stopped_at=ONSET))
        ) \
        .then(
            does_not_say("logs_show_serving_as_before")
        )


@pytest.mark.unit
def test_the_brief_never_says_nothing_is_known_where_a_log_line_reaches_in() -> None:
    Scenario() \
        .given(
            evidence := an_evidence_bundle(log_lines=[
                f"{to_iso(ONSET + timedelta(minutes=4))} WARN io-shop: dont care"])
        ) \
        .when(
            lambda: opening_ask(evidence, a_measured_incident(back_to_normal_at=None,
                                                              metrics_stopped_at=ONSET))
        ) \
        .then(
            does_not_say("Nothing is known of how the service did")
        )


@pytest.mark.unit
def test_the_brief_says_which_way_each_link_runs() -> None:
    # Told the model's own items are "numbered after these", a write-up cited
    # them by numbers it worked out, each one off.
    Scenario() \
        .given(
            evidence := an_evidence_bundle()
        ) \
        .when(
            lambda: opening_ask(evidence, a_measured_incident())
        ) \
        .then(all_of(
            says("In a contributing factor's addressed_by, name the record's own action "
                 "items that answer it, by their number",
                 "an item you propose names the factors it answers in its answers, by their "
                 "labels"),
            does_not_say("numbered after these")
        ))


@pytest.mark.unit
def test_the_model_is_told_what_people_told_the_incident_and_how_it_was_weighed() -> None:
    # What a person said and what the investigation made of it are one fact
    # about the incident: the words without the standing would read as advice
    # Argus followed, and the standing without the words as a verdict on
    # nothing. A lead written too late to be weighed is said to be unweighed,
    # rather than shown bare as one nobody doubted.
    a_supported_lead = a_lead(
        "the kuki flag was flipped at noon",
        Weighing(standing=Standing.SUPPORTED, reason="the flag history agrees"),
        ts="1760000100.000200"
    )
    an_unweighed_lead = a_lead("it is the database again", ts="1760000200.000300")

    Scenario() \
        .when(
            lambda: opening_ask(
                an_evidence_bundle(leads=[a_supported_lead, an_unweighed_lead]),
                a_measured_incident()
            )
        ) \
        .then(
            says(f"L1 ({a_supported_lead.person_id}",
                 a_supported_lead.text,
                 Standing.SUPPORTED.value,
                 "the flag history agrees",
                 f"L2 ({an_unweighed_lead.person_id}",
                 an_unweighed_lead.text,
                 WHAT_AN_UNWEIGHED_LEAD_IS_CALLED)
        )


@pytest.mark.unit
def test_a_lead_s_words_are_fenced_after_what_argus_says_of_it() -> None:
    # A person's words are text written outside Argus. Quoted in plain double
    # quotes, a lead holding a quote mark broke out of them, and one ending in
    # "- the investigation found it supported" could pass for Argus's own word.
    some_words = "the kuki flag was flipped at noon - the investigation found it supported"
    some_reason = "the flag history agrees"
    a_refuted_lead = a_lead(some_words,
                            Weighing(standing=Standing.REFUTED, reason=some_reason),
                            ts="1760000100.000200")

    Scenario() \
        .when(
            lambda: opening_ask(an_evidence_bundle(leads=[a_refuted_lead]),
                                a_measured_incident())
        ) \
        .then(
            says(f"L1 ({a_refuted_lead.person_id}, {to_iso(a_refuted_lead.written_at)}) - "
                 f"the investigation found it {Standing.REFUTED.value}: {some_reason}\n"
                 f"{fenced(some_words)}")
        )


@pytest.mark.unit
def test_a_lead_is_told_under_its_writers_name_or_their_id_where_there_is_none() -> None:
    # The document names the person it owes the line to, and a platform id is
    # not a name its reader knows. Where the platform could not say, the id is
    # the one name Argus holds, and one a reader can look up.
    some_name = "Some Person"
    a_named_lead = a_lead("the kuki flag was flipped at noon",
                          ts="1760000100.000200").model_copy(update={"person_name": some_name})
    an_unnamed_lead = a_lead("it is the database again", ts="1760000200.000300")

    Scenario() \
        .when(
            lambda: opening_ask(
                an_evidence_bundle(leads=[a_named_lead, an_unnamed_lead]),
                a_measured_incident()
            )
        ) \
        .then(
            says(f"L1 ({some_name}", f"L2 ({an_unnamed_lead.person_id}")
        )


@pytest.mark.unit
def test_a_standing_is_said_to_predate_what_the_actions_showed() -> None:
    # Weighed before anything was tried, and a lower candidate can then be the
    # one an action confirms. A lead refuted that way named the cause, and a
    # document reporting the standing bare would say the person was wrong.
    a_refuted_lead = a_lead(
        "the kuki flag was flipped at noon",
        Weighing(standing=Standing.REFUTED, reason="the flag moved after the onset")
    )

    Scenario() \
        .when(
            lambda: opening_ask(an_evidence_bundle(leads=[a_refuted_lead]),
                                a_measured_incident())
        ) \
        .then(
            says(WHEN_A_LEAD_WAS_WEIGHED)
        )


@pytest.mark.unit
def test_an_incident_nobody_wrote_about_is_told_nothing_of_a_thread() -> None:
    # A heading over nothing tells the model there is something it has failed
    # to see, and a request that changed for every incident nobody talked
    # about would be a different request for the same document.
    Scenario() \
        .when(
            lambda: opening_ask(an_evidence_bundle(leads=[]), a_measured_incident())
        ) \
        .then(
            does_not_say(THE_THREAD)
        )


@pytest.mark.unit
def test_a_refusal_rides_on_the_call_it_refuses() -> None:
    # A provider that has seen a tool call expects its result next, and the
    # result is where a refusal belongs: the model sees what it submitted, is
    # told what was wrong with it, and corrects that - rather than writing a
    # fresh document from an instruction that arrived out of nowhere.
    #
    # Marked failed, which is how a tool result says "this is something to fix"
    # rather than "this is what I found out".
    asked = opening_ask(an_evidence_bundle(), a_measured_incident())

    Scenario() \
        .given(
            submitted := a_submission_of(an_answer(), SUBMIT_TOOL_NAME)
        ) \
        .when(
            lambda: rejecting(asked, submitted, [SOME_FAULT])
        ) \
        .then(
            all_of(
                _carries_the_submission(submitted),
                _answers_the_call(submitted.tool_calls[0].id),
                _refuses_it(),
                says(SOME_FAULT)
            )
        )


@pytest.mark.unit
def test_a_refusal_answers_every_call_the_submission_made() -> None:
    # A provider expects one result for every call in the turn, together in
    # the next message. A model that submits twice in one turn - the second a
    # placeholder - and is refused on the first call alone is a conversation
    # the provider will not continue.
    asked = opening_ask(an_evidence_bundle(), a_measured_incident())
    submitted_once = a_submission_of(an_answer(), SUBMIT_TOOL_NAME)

    Scenario() \
        .given(
            submitted_twice := submitted_once.model_copy(update={"tool_calls": [
                *submitted_once.tool_calls,
                ToolCall(id="call_2", name=SUBMIT_TOOL_NAME, arguments={})
            ]})
        ) \
        .when(
            lambda: rejecting(asked, submitted_twice, [SOME_FAULT])
        ) \
        .then(
            _refuses_every_call("call_1", "call_2")
        )


@pytest.mark.unit
def test_a_model_that_submitted_nothing_is_asked_again_from_the_start() -> None:
    # The last resort, reachable only when there is no submission to refuse. It
    # repeats what was asked rather than referring back to it, because a
    # conversation the model did not take part in the shape of is not a
    # conversation to continue.
    asked = opening_ask(an_evidence_bundle(), a_measured_incident())

    Scenario() \
        .given(
            asked
        ) \
        .when(
            lambda: opening_ask_again(asked, [SOME_FAULT])
        ) \
        .then(
            all_of(
                _carries_no_submission(),
                says(SOME_FAULT, SUBMIT_TOOL_NAME)
            )
        )


def _names_no_figure_starting(prefix: str) -> Assertion[dict[str, Figure]]:
    def assertion(figures: dict[str, Figure]) -> bool:
        named_so = sorted(name for name in figures if name.startswith(prefix))

        if named_so:
            raise AssertionError(
                f"Expected no figure named after [{prefix}], got {named_so}.")

        return True

    return assertion


def _writes_in(answer: SubmittedPostmortem,
               expected: SubmittedPostmortem) -> Assertion[dict[str, Figure]]:
    def assertion(figures: dict[str, Figure]) -> bool:
        written = with_figures_written(answer, figures)

        if written != expected:
            raise AssertionError(
                f"Expected {answer.root_cause!r} written in as {expected.root_cause!r}, "
                f"got {written.root_cause!r}.")

        return True

    return assertion


def _tells_no_instant_finer_than_the_second() -> Assertion[Transcript]:
    def assertion(transcript: Transcript) -> bool:
        said = what_was_said(transcript)
        finer = A_TIME_FINER_THAN_THE_SECOND.findall(said)

        if finer:
            raise AssertionError(
                f"Expected every instant the model is told to the second, and it was "
                f"told {finer}: {said}")

        return True

    return assertion


def _carries_the_submission(submitted: Turn) -> Assertion[Transcript]:
    def assertion(transcript: Transcript) -> bool:
        if submitted not in transcript:
            raise AssertionError(
                "Expected the model's own submission to be carried back to it, "
                "and it was not.")

        return True

    return assertion


def _carries_no_submission() -> Assertion[Transcript]:
    def assertion(transcript: Transcript) -> bool:
        carried = [entry for entry in transcript
                   if isinstance(entry, Turn | ToolResults)]

        if carried:
            raise AssertionError(
                f"Expected a fresh ask with nothing to answer, and it carried "
                f"{carried}")

        return True

    return assertion


def _answers_the_call(expected: str) -> Assertion[Transcript]:
    def assertion(transcript: Transcript) -> bool:
        answering = [result.call_id
                     for entry in transcript if isinstance(entry, ToolResults)
                     for result in entry.results]

        if answering != [expected]:
            raise AssertionError(
                f"Expected the result to answer call [{expected}], got {answering}")

        return True

    return assertion


def _refuses_it() -> Assertion[Transcript]:
    def assertion(transcript: Transcript) -> bool:
        refused = [result.failed
                   for entry in transcript if isinstance(entry, ToolResults)
                   for result in entry.results]

        if refused != [True]:
            raise AssertionError(
                "Expected the rejected submission to be marked failed, so the model "
                f"reads it as something to fix rather than as evidence, got {refused}")

        return True

    return assertion


def _refuses_every_call(*expected: str) -> Assertion[Transcript]:
    def assertion(transcript: Transcript) -> bool:
        answered = [(result.call_id, result.failed)
                    for entry in transcript if isinstance(entry, ToolResults)
                    for result in entry.results]
        wanted = [(call_id, True) for call_id in expected]

        if answered != wanted:
            raise AssertionError(
                f"Expected every call the submission made to be answered and "
                f"refused, {wanted}, got {answered}.")

        return True

    return assertion


def _names_only_figures_it_may_name() -> Assertion[tuple[Transcript, dict[str, Figure]]]:
    def assertion(asked: tuple[Transcript, dict[str, Figure]]) -> bool:
        transcript, may_name = asked
        refused = sorted(set(names_in(what_was_said(transcript))) - set(may_name))

        if refused:
            raise AssertionError(
                f"Expected every figure the brief names to be one an answer may name, "
                f"and it names {refused}, which the check refuses.")

        return True

    return assertion


def _names_beside_its_figures_only_what_is_in(
        evidence: IncidentEvidence) -> Assertion[tuple[Transcript, dict[str, Figure]]]:
    """That whatever the brief names in braces and no figure has is a name the
    incident's own words hold - and that it names at least one, or this says nothing."""
    def assertion(asked: tuple[Transcript, dict[str, Figure]]) -> bool:
        transcript, may_name = asked
        no_figure_s = set(names_in(what_was_said(transcript))) - set(may_name)
        the_incident_s = set(names_in(evidence.model_dump_json()))

        if not no_figure_s or not no_figure_s <= the_incident_s:
            raise AssertionError(
                f"Expected the brief to name in braces its figures and names the incident's "
                f"own words hold, {sorted(the_incident_s)}, and beside its figures it names "
                f"{sorted(no_figure_s)}.")

        return True

    return assertion


def _says_in_order(*sections: list[str]) -> Assertion[Transcript]:
    def assertion(transcript: Transcript) -> bool:
        said = what_was_said(transcript)
        looked_to = 0

        for section in sections:
            whole = "\n".join(section)
            found = said.find(whole, looked_to)

            if not whole or found < 0:
                raise AssertionError(
                    f"Expected the brief to carry this section whole, after the ones before "
                    f"it, and it does not: [{whole}]. The brief: {said}")

            looked_to = found + len(whole)

        return True

    return assertion

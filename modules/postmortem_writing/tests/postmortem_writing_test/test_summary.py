"""The executive summary, written by code.

Asked to write it, write-ups left out how long the incident ran, told the
reader what the brief told the model, and said a draft fix "corrects" what
nothing ran. Everything in it but the cause is a fact the record holds - when it
broke and for how long, how bad it got, what customers lost, what Argus did and
what it left to a person - so code says it, in the words the rest of the
document says it in, and the model gives only what code cannot: the cause in
plain words, and what is still at risk.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from decimal import Decimal

import pytest
from argus_testkit import Assertion, Scenario, all_of, the_answer_was
from core import to_iso
from evidence_contract import Quantile, Unit
from fix_contract import FixOutcome, OpenedPullRequest
from incident_events import FixAttempted
from mitigation_contract import ActionProgress, Verdict
from narration import level_said_in, said_as_money
from postmortem_contract import said_off_the_page
from postmortem_writing.estimate import ErrorRates, LatencyLevels, RuleSeriesLevels
from postmortem_writing.summary import the_executive_summary

from postmortem_writing_test.framework.builders import (
    ONSET,
    SOME_CURRENCY,
    STARTED_AT,
    a_candidate,
    a_code_reading,
    a_measured_incident,
    an_action,
    an_evidence_bundle,
)

SOME_CAUSE = "A rename reached one of the two files that name the port."
SOME_RISK = "Any other service renamed the same way loses its metrics too."

# An action as the narration words it, which is how the record holds it: the
# opening of a sentence whose subject is Argus.
SOME_ACTION = "Reverted the feature flag checkout-v2"


def _a_quantile(quantile: Quantile, before: float, at_its_worst: float,
                *, departed: bool = True) -> LatencyLevels:
    """How long requests took at `quantile` - before it began and at its worst,
    which the summary says, and on average between, which it does not. Here
    rather than among the helpers below, since the cases are built from it."""
    return LatencyLevels(quantile=quantile, baseline=before,
                         while_broken=(before + at_its_worst) / 2,
                         at_its_worst=at_its_worst, departed=departed)


@pytest.mark.unit
def test_an_ordinary_incident_is_summed_up_in_the_order_a_reader_asks_about_it() -> None:
    # When and for how long, how bad, the cause, what was done, what is still
    # at risk.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(actions=[an_action(SOME_ACTION,
                                                              verdict=Verdict.CONFIRMED)]),
            measured := a_measured_incident(loss=None)
        ) \
        .when(
            lambda: the_executive_summary(evidence, measured, SOME_CAUSE, SOME_RISK)
        ) \
        .then(
            the_answer_was(
                "The service broke at 12:00 UTC and was back to normal at 12:10 UTC, "
                "10 minutes later. No loss was estimated: the shop's takings could not be "
                f"read. {SOME_CAUSE} What Argus did: reverted the feature flag checkout-v2 "
                f"(can be put back) - confirmed, still in place. {SOME_RISK}")
        )


@pytest.mark.unit
def test_a_service_never_seen_back_is_said_not_back_by_the_incident_s_ending(
) -> None:
    Scenario() \
        .given(
            evidence := an_evidence_bundle(),
            measured := a_measured_incident(back_to_normal_at=None, duration_in_hours=0.5)
        ) \
        .when(
            lambda: the_executive_summary(evidence, measured, SOME_CAUSE, "")
        ) \
        .then(
            _says("The service broke at 12:00 UTC and was not back to normal by 12:30 UTC, "
                  "at least 30 minutes later.")
        )


@pytest.mark.unit
def test_an_end_a_person_reported_is_said_as_their_report_never_as_back_to_normal() -> None:
    # Back to normal is what the metrics showing it means, everywhere else it is
    # said. The metrics showed nothing of this end: a person's word set it.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(),
            measured := a_measured_incident(reported_by="Some Person")
        ) \
        .when(
            lambda: the_executive_summary(evidence, measured, SOME_CAUSE, "")
        ) \
        .then(
            _says("The service broke at 12:00 UTC. Some Person reported the incident resolved "
                  "at 12:10 UTC, 10 minutes later.")
        )


@pytest.mark.unit
def test_an_end_a_person_reported_with_no_onset_is_counted_from_the_alert() -> None:
    Scenario() \
        .given(
            evidence := an_evidence_bundle(onset_at=None),
            measured := a_measured_incident(reported_by="Some Person", onset_at=None)
        ) \
        .when(
            lambda: the_executive_summary(evidence, measured, SOME_CAUSE, "")
        ) \
        .then(
            _says("Some Person reported the incident resolved at 12:10 UTC, 10 minutes after "
                  "the alert.")
        )


@pytest.mark.unit
def test_an_incident_that_spans_days_dates_every_instant_in_its_summary() -> None:
    # The page dates the incident once, in its head, and leaves the day it
    # began unsaid after that. The summary is posted to Slack too, where there
    # is no head: an onset a week before the alert, said as a bare time, reads
    # as that evening.
    a_week_on = ONSET + timedelta(days=7, seconds=49)

    Scenario() \
        .given(
            evidence := an_evidence_bundle(ended_at=a_week_on),
            measured := a_measured_incident(back_to_normal_at=None,
                                            duration_in_hours=(a_week_on - ONSET)
                                            / timedelta(hours=1))
        ) \
        .when(
            lambda: the_executive_summary(evidence, measured, SOME_CAUSE, "")
        ) \
        .then(
            _says("The service broke at Sep 02, 12:00 UTC and was not back to normal by "
                  "Sep 09, 12:00:49 UTC, at least 7 days 49 seconds later.")
        )


@pytest.mark.unit
def test_metrics_that_stopped_are_said_unseen_with_where_the_logs_reach_and_their_reading_ended(
) -> None:
    # Not a stretch the service is known to have spent broken: its own logs
    # show it up to where they reach, and nothing after the reading ended was
    # read - said apart, since where the lines stop is as often where the
    # reading did. In Impact's words for it, so the page says it one way.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(
                log_lines=[f"{to_iso(ONSET + timedelta(minutes=4))} WARN io-shop: dont care"],
                log_reading_ended=ONSET + timedelta(minutes=20)),
            measured := a_measured_incident(back_to_normal_at=None, metrics_stopped_at=ONSET,
                                            duration_in_hours=0.5)
        ) \
        .when(
            lambda: the_executive_summary(evidence, measured, SOME_CAUSE, "")
        ) \
        .then(
            _says("No metrics were collected from 12:00 UTC on, and they had not resumed by "
                  "12:30 UTC, 30 minutes later. The "
                  "service's own logs reach into that stretch until 12:04 UTC, and they were "
                  "read up to 12:20 UTC.")
        )


@pytest.mark.unit
def test_metrics_still_missing_when_a_person_reported_it_over_are_said_unseen_until_the_report(
) -> None:
    # The report ended the stretch and the duration runs to it: "had not resumed
    # by the close" would count minutes after the report that nobody did.
    the_report = ONSET + timedelta(minutes=20)
    the_reporter = "Kuki Buki"
    dont_care_logged_at = ONSET + timedelta(minutes=4)

    Scenario() \
        .given(
            evidence := an_evidence_bundle(
                log_lines=[f"{to_iso(dont_care_logged_at)} WARN io-shop: dont care"],
                log_reading_ended=the_report),
            measured := a_measured_incident(back_to_normal_at=the_report,
                                            reported_by=the_reporter,
                                            metrics_stopped_at=ONSET,
                                            duration_in_hours=(the_report - ONSET)
                                            / timedelta(hours=1))
        ) \
        .when(
            lambda: the_executive_summary(evidence, measured, SOME_CAUSE, "")
        ) \
        .then(
            _says("No metrics were collected from 12:00 UTC on, and they had not resumed when "
                  "Kuki Buki reported the incident resolved at 12:20 UTC, 20 minutes later.")
        )


@pytest.mark.unit
@pytest.mark.parametrize(("back_to_normal", "said"), [
    (True, "No metrics were collected from 12:00 UTC until they resumed at 12:05:52 UTC, "
           "5 minutes 52 seconds later."),
    (False, "No metrics were collected from 12:00 UTC until they resumed at 12:05:52 UTC, "
            "5 minutes 52 seconds later, not showing it back to normal.")
], ids=["back-to-normal", "not-back-to-normal"])
def test_metrics_that_stopped_and_resumed_are_said_unseen_until_they_resumed(
        *, back_to_normal: bool, said: str) -> None:
    # The stretch ends where they resumed, not at the close: "had not resumed"
    # would say of minutes they covered that nobody measured them. And where
    # the rows they resumed with did not show the service back to normal, that
    # too, since the end of the stretch is not then the end of the incident.
    the_resumption = ONSET + timedelta(minutes=5, seconds=52)

    Scenario() \
        .given(
            evidence := an_evidence_bundle(
                log_lines=[f"{to_iso(ONSET + timedelta(minutes=4))} WARN io-shop: dont care"],
                log_reading_ended=ONSET + timedelta(minutes=20)),
            measured := a_measured_incident(
                back_to_normal_at=the_resumption if back_to_normal else None,
                metrics_stopped_at=ONSET,
                metrics_resumed_at=the_resumption,
                duration_in_hours=(the_resumption - ONSET) / timedelta(hours=1))
        ) \
        .when(
            lambda: the_executive_summary(evidence, measured, SOME_CAUSE, "")
        ) \
        .then(all_of(
            _says(said, "The service's own logs reach into that stretch until 12:04 UTC, and "
                        "they were read up to 12:20 UTC."),
            _does_not_say("had not resumed")
        ))


@pytest.mark.unit
def test_logs_reaching_as_far_as_their_reading_ended_say_the_instant_once() -> None:
    # Said twice - "until 08:28 UTC, and they were read up to 08:28 UTC" - one
    # instant reads as two facts, and the Slack line the summary becomes says
    # it twice too.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(
                log_lines=[f"{to_iso(ONSET + timedelta(minutes=4))} WARN io-shop: dont care"],
                log_reading_ended=ONSET + timedelta(minutes=4)),
            measured := a_measured_incident(back_to_normal_at=None, metrics_stopped_at=ONSET,
                                            duration_in_hours=0.5)
        ) \
        .when(
            lambda: the_executive_summary(evidence, measured, SOME_CAUSE, "")
        ) \
        .then(
            _says("The service's own logs reach into that stretch until 12:04 UTC, as far as "
                  "they were read.")
        )


@pytest.mark.unit
@pytest.mark.parametrize(("log_lines", "read_until", "said"), [
    ([], None, "No logs were read."),
    ([], ONSET + timedelta(minutes=20),
     "No log line read reaches into that stretch, and the logs were read up to 12:20 UTC."),
    ([f"{to_iso(ONSET - timedelta(minutes=10))} WARN io-shop: dont care"],
     ONSET + timedelta(minutes=20),
     "No log line read reaches into that stretch, and the logs were read up to 12:20 UTC.")
], ids=["no-logs-read", "read-and-empty", "none-reaching-in"])
def test_logs_that_show_nothing_of_the_unseen_stretch_are_said_to_show_nothing(
        log_lines: list[str], read_until: datetime | None, said: str) -> None:
    # Said rather than left out: a summary silent on the logs reads the same as
    # one whose logs nobody looked at. And a read that came back empty is a
    # read: where the metrics stopped, the service gone quiet in its logs too
    # is not nobody having looked.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(log_lines=log_lines, log_reading_ended=read_until),
            measured := a_measured_incident(back_to_normal_at=None, metrics_stopped_at=ONSET,
                                            duration_in_hours=0.5)
        ) \
        .when(
            lambda: the_executive_summary(evidence, measured, SOME_CAUSE, "")
        ) \
        .then(
            _says(said)
        )


@pytest.mark.unit
def test_logs_read_only_narrowed_to_a_text_are_not_said_unread() -> None:
    # A read narrowed to a text is a read, though it returned nothing and no
    # whole read ended anywhere: said unread, the summary tells a reader nobody
    # looked at logs the investigation asked for.
    some_narrowing = "fallback unavailable"

    Scenario() \
        .given(
            evidence := an_evidence_bundle(log_lines=[], log_reading_ended=None,
                                           logs_narrowed_to=[some_narrowing]),
            measured := a_measured_incident(back_to_normal_at=None, metrics_stopped_at=ONSET,
                                            duration_in_hours=0.5)
        ) \
        .when(
            lambda: the_executive_summary(evidence, measured, SOME_CAUSE, "")
        ) \
        .then(all_of(
            _says("No log line read reaches into that stretch."),
            _does_not_say("No logs were read.")
        ))


@pytest.mark.unit
@pytest.mark.parametrize(("read_until", "said_of_the_reading"), [
    (ONSET + timedelta(minutes=20),
     "The service's own logs reach into that stretch until 12:04 UTC, and they were read whole "
     "up to 12:20 UTC."),
    (ONSET + timedelta(minutes=4),
     "The service's own logs reach into that stretch until 12:04 UTC, as far as they were read "
     "whole."),
    (None, "The service's own logs reach into that stretch until 12:04 UTC.")
], ids=["whole-reading-ended-past-the-reach", "whole-reading-ended-at-the-reach",
        "no-whole-reading-ended"])
def test_logs_some_reads_narrowed_to_a_text_say_the_reading_whole_and_what_the_narrowed_leave_out(
        read_until: datetime | None, said_of_the_reading: str) -> None:
    # Only a whole read ends a reading: "read up to 12:20 UTC" beside reads that
    # asked only for lines holding a text would say nothing else was logged
    # before then. And what a narrowed read cannot say follows, in the words
    # the brief says it in.
    some_narrowing = "fallback unavailable"
    logged_at_the_reach = ONSET + timedelta(minutes=4)

    Scenario() \
        .given(
            evidence := an_evidence_bundle(
                log_lines=[f"{to_iso(logged_at_the_reach)} WARN io-shop: {some_narrowing}"],
                log_reading_ended=read_until,
                logs_narrowed_to=[some_narrowing]),
            measured := a_measured_incident(back_to_normal_at=None, metrics_stopped_at=ONSET,
                                            duration_in_hours=0.5)
        ) \
        .when(
            lambda: the_executive_summary(evidence, measured, SOME_CAUSE, "")
        ) \
        .then(
            _says(f"{said_of_the_reading} Some reads asked only for lines containing "
                  f"\"{some_narrowing}\": a line they did not return may still have been logged.")
        )


@pytest.mark.unit
def test_logs_no_read_narrowed_say_nothing_of_what_a_narrowed_read_leaves_out() -> None:
    # Every read was whole: nothing was asked only for some lines, and saying a
    # line may still have been logged would cast doubt on reads that left none
    # out.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(
                log_lines=[f"{to_iso(ONSET + timedelta(minutes=4))} WARN io-shop: dont care"],
                log_reading_ended=ONSET + timedelta(minutes=20),
                logs_narrowed_to=[]),
            measured := a_measured_incident(back_to_normal_at=None, metrics_stopped_at=ONSET,
                                            duration_in_hours=0.5)
        ) \
        .when(
            lambda: the_executive_summary(evidence, measured, SOME_CAUSE, "")
        ) \
        .then(all_of(
            _says("The service's own logs reach into that stretch until 12:04 UTC, and they "
                  "were read up to 12:20 UTC."),
            _does_not_say("asked only for lines containing")
        ))


@pytest.mark.unit
def test_with_no_onset_measured_the_summary_says_so_and_dates_it_from_the_alert() -> None:
    # Never as when it broke: the alert is when the rule fired.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(onset_at=None,
                                           alerted_at=ONSET + timedelta(minutes=2)),
            measured := a_measured_incident(onset_at=None, duration_in_hours=8 / 60)
        ) \
        .when(
            lambda: the_executive_summary(evidence, measured, SOME_CAUSE, "")
        ) \
        .then(
            _says("No onset was measured; the alert came at 12:02 UTC. The service was back "
                  "to normal at 12:10 UTC, 8 minutes after the alert.")
        )


@pytest.mark.unit
def test_failed_requests_are_said_where_they_rose_beyond_what_the_service_reaches_alone() -> None:
    Scenario() \
        .given(
            evidence := an_evidence_bundle(),
            measured := a_measured_incident(error_rates=ErrorRates(
                baseline=0.02, while_broken=0.3, at_its_worst=0.4, usual_ceiling=0.03,
                usual_worst=0.05))
        ) \
        .when(
            lambda: the_executive_summary(evidence, measured, SOME_CAUSE, "")
        ) \
        .then(
            _says("30.0% of requests failed while it was broken, against 2.0% before it began.")
        )


@pytest.mark.unit
def test_where_no_more_requests_failed_what_the_alert_watches_is_said_where_it_got_worse(
) -> None:
    # A fault in what the service answers fails no request; the series its
    # alert watches is what says what happened.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(),
            measured := a_measured_incident(
                error_rates=ErrorRates(baseline=0.02, while_broken=0.02, at_its_worst=0.03,
                                       usual_ceiling=0.03, usual_worst=0.05),
                rule_series=RuleSeriesLevels(baseline=0.9, while_broken=0.5,
                                             at_its_worst=0.46, worse_when="below"))
        ) \
        .when(
            lambda: the_executive_summary(evidence, measured, SOME_CAUSE, "")
        ) \
        .then(
            _says(f"What its alert watches went from {level_said_in(0.9, None)} before it "
                  f"began to {level_said_in(0.46, None)} at its worst.")
        )


@pytest.mark.unit
def test_where_both_moved_the_failed_requests_and_what_the_alert_watches_are_both_said() -> None:
    # The series its rule pages on is harm whatever the failed requests did: a
    # latency incident with a small rise in failures is not summed up by them.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(),
            measured := a_measured_incident(
                error_rates=ErrorRates(baseline=0.02, while_broken=0.3, at_its_worst=0.4,
                                       usual_ceiling=0.03, usual_worst=0.05),
                rule_series=RuleSeriesLevels(baseline=0.9, while_broken=0.5,
                                             at_its_worst=0.46, worse_when="below"))
        ) \
        .when(
            lambda: the_executive_summary(evidence, measured, SOME_CAUSE, "")
        ) \
        .then(
            _says("30.0% of requests failed while it was broken, against 2.0% before it began. "
                  f"What its alert watches went from {level_said_in(0.9, None)} before it "
                  f"began to {level_said_in(0.46, None)} at its worst.")
        )


@pytest.mark.unit
def test_where_the_alert_watches_the_error_rate_its_worst_is_said_once_as_requests_failing(
) -> None:
    # The rule's series is the error rate itself, so what it watched is the
    # failed requests already said - only how bad the worst minute got is new.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(),
            measured := a_measured_incident(
                error_rates=ErrorRates(baseline=0.02, while_broken=0.3, at_its_worst=0.4,
                                       usual_ceiling=0.03, usual_worst=0.05),
                rule_series=RuleSeriesLevels(baseline=0.02, while_broken=0.3,
                                             at_its_worst=0.4, worse_when="above"),
                rule_series_is_the_error_rate=True)
        ) \
        .when(
            lambda: the_executive_summary(evidence, measured, SOME_CAUSE, "")
        ) \
        .then(all_of(
            _says("30.0% of requests failed while it was broken, against 2.0% before it began. "
                  "At its worst, 40.0% failed."),
            _does_not_say("What its alert watches")
        ))


@pytest.mark.unit
@pytest.mark.parametrize("its_variation_was_read", [True, False],
                         ids=["no-rise", "not-told-apart"])
def test_where_the_alert_watches_the_error_rate_and_no_rise_was_measured_no_level_is_said(
        *, its_variation_was_read: bool) -> None:
    # The series is the error rate, and the rate went no higher than it goes
    # on its own, or nobody can tell: its going from one level to another is no
    # harm, and said as what the alert watches it reads as one. Read, how high
    # it goes on its own is above where it went while broken.
    some_baseline, some_while_broken, some_worst = 0.02, 0.3, 0.4
    usual_ceiling = some_while_broken * 2 if its_variation_was_read else None
    usual_worst = some_worst * 2 if its_variation_was_read else None
    some_rates = ErrorRates(baseline=some_baseline, while_broken=some_while_broken,
                            at_its_worst=some_worst, usual_ceiling=usual_ceiling,
                            usual_worst=usual_worst)

    Scenario() \
        .given(
            evidence := an_evidence_bundle(),
            measured := a_measured_incident(
                error_rates=some_rates,
                # The series is the rate itself, so its levels are the rate's.
                rule_series=RuleSeriesLevels(baseline=some_rates.baseline,
                                             while_broken=some_rates.while_broken,
                                             at_its_worst=some_rates.at_its_worst,
                                             worse_when="above"),
                rule_series_is_the_error_rate=True)
        ) \
        .when(
            lambda: the_executive_summary(evidence, measured, SOME_CAUSE, "")
        ) \
        .then(all_of(
            _does_not_say("What its alert watches"),
            _does_not_say("At its worst")
        ))


@pytest.mark.unit
@pytest.mark.parametrize(("latency", "said"), [
    ([_a_quantile("p50", 41.0, 48.0, departed=False),
      _a_quantile("p95", 215.13, 1449.0),
      _a_quantile("p99", 302.4, 2210.0, departed=False)],
     f"Requests took longer: the slowest one request in twenty went from "
     f"{level_said_in(215.13, Unit.MILLISECONDS)} before it began to "
     f"{level_said_in(1449.0, Unit.MILLISECONDS)} at its worst."),
    ([_a_quantile("p50", 41.0, 118.0),
      _a_quantile("p95", 215.13, 1449.0),
      _a_quantile("p99", 302.4, 2210.0)],
     f"Requests took longer: the median request went from "
     f"{level_said_in(41.0, Unit.MILLISECONDS)} before it began to "
     f"{level_said_in(118.0, Unit.MILLISECONDS)} at its worst, the slowest one request in "
     f"twenty from {level_said_in(215.13, Unit.MILLISECONDS)} to "
     f"{level_said_in(1449.0, Unit.MILLISECONDS)}, and the slowest one request in a hundred "
     f"from {level_said_in(302.4, Unit.MILLISECONDS)} to "
     f"{level_said_in(2210.0, Unit.MILLISECONDS)}.")
], ids=["one-quantile-departed", "every-quantile-departed"])
def test_where_no_more_requests_failed_how_much_longer_they_took_is_said_first(
        latency: list[LatencyLevels], said: str) -> None:
    # What the people using the service felt, where the alert watched something
    # else: a summary giving only the memory its alert watched as the harm said
    # nothing anyone using the shop saw. Each quantile that departed, as the
    # brief tells them, and before the series - what was felt, then what paged.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(),
            measured := a_measured_incident(
                error_rates=ErrorRates(baseline=0.02, while_broken=0.02, at_its_worst=0.03,
                                       usual_ceiling=0.03, usual_worst=0.05),
                rule_series=RuleSeriesLevels(baseline=0.217, while_broken=0.6,
                                             at_its_worst=0.844, worse_when="above"),
                latency=latency)
        ) \
        .when(
            lambda: the_executive_summary(evidence, measured, SOME_CAUSE, "")
        ) \
        .then(
            _says(f"{said} What its alert watches went from {level_said_in(0.217, None)} before "
                  f"it began to {level_said_in(0.844, None)} at its worst.")
        )


@pytest.mark.unit
def test_where_more_requests_failed_how_much_longer_they_took_is_left_to_the_failed_requests(
) -> None:
    # The brief tells no latency there - the failed requests are the harm - so
    # the summary has no figure of it to say.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(),
            measured := a_measured_incident(
                error_rates=ErrorRates(baseline=0.02, while_broken=0.3, at_its_worst=0.4,
                                       usual_ceiling=0.03, usual_worst=0.05),
                latency=[_a_quantile("p95", 215.13, 1449.0)])
        ) \
        .when(
            lambda: the_executive_summary(evidence, measured, SOME_CAUSE, "")
        ) \
        .then(
            _does_not_say("Requests took longer")
        )


@pytest.mark.unit
@pytest.mark.parametrize(("loss", "back", "said"), [
    (Decimal("500"), True,
     f"The shop's takings fell short of the same hours on earlier weeks by "
     f"{said_as_money(Decimal('500'), SOME_CURRENCY)}, beyond how much those hours vary on "
     f"their own."),
    (Decimal("500"), False,
     f"So far, the shop's takings fell short of the same hours on earlier weeks by at least "
     f"{said_as_money(Decimal('500'), SOME_CURRENCY)}, beyond how much those hours vary on "
     f"their own."),
    (Decimal("0"), True,
     "The shop's takings fell short of the same hours on earlier weeks by no more than "
     "those hours vary on their own, if at all."),
    (Decimal("0"), False,
     "So far, the shop's takings fell short of the same hours on earlier weeks by no more "
     "than those hours vary on their own, if at all."),
    (None, True, "No loss was estimated: the shop's takings could not be read.")
], ids=["a-loss", "a-loss-so-far", "none", "none-so-far", "takings-unread"])
def test_what_customers_lost_is_said_as_the_brief_says_it(loss: Decimal | None, *, back: bool,
                                                          said: str) -> None:
    # A floor where the service was not seen back: its takings were counted
    # with it still going. And none as the brief says it: "took no less" reads
    # as at least as much, where it may have taken less within the variation.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(),
            measured := a_measured_incident(loss=loss,
                                            back_to_normal_at=(None if not back
                                                               else ONSET + timedelta(minutes=10)))
        ) \
        .when(
            lambda: the_executive_summary(evidence, measured, SOME_CAUSE, "")
        ) \
        .then(
            _says(said)
        )


@pytest.mark.unit
def test_no_loss_estimated_for_want_of_an_onset_is_said_for_that_reason() -> None:
    # Not the takings: with no onset there is no stretch to count them over.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(onset_at=None),
            measured := a_measured_incident(onset_at=None, loss=None)
        ) \
        .when(
            lambda: the_executive_summary(evidence, measured, SOME_CAUSE, "")
        ) \
        .then(
            _says("No loss was estimated: no onset was measured to count it from.")
        )


@pytest.mark.unit
def test_a_service_back_before_the_action_credited_is_said_back_not_because_of_it() -> None:
    Scenario() \
        .given(
            evidence := an_evidence_bundle(actions=[an_action(
                SOME_ACTION, verdict=Verdict.CONFIRMED,
                taken_at=ONSET + timedelta(minutes=12))]),
            measured := a_measured_incident(back_before_the_action=True)
        ) \
        .when(
            lambda: the_executive_summary(evidence, measured, SOME_CAUSE, "")
        ) \
        .then(
            _says("The service was back to normal at 12:10 UTC, before Argus reverted the "
                  "feature flag checkout-v2 at 12:12 UTC - so not because of it.")
        )


@pytest.mark.unit
def test_each_action_is_said_as_the_narration_words_it_after_the_first() -> None:
    # The narration words an action as the opening of a sentence - "Restarted
    # io-shop" - and set after a semicolon it reads as one. One with no way back
    # says so once: its standing is "nothing to put back" whenever it has none,
    # and the same words in brackets beside it said it twice in one clause.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(actions=[
                an_action(SOME_ACTION, verdict=Verdict.REFUTED, standing="put back"),
                an_action("Restarted io-shop", verdict=Verdict.CONFIRMED,
                          standing="nothing to put back", has_a_way_back=False)])
        ) \
        .when(
            lambda: the_executive_summary(evidence, a_measured_incident(), SOME_CAUSE, "")
        ) \
        .then(
            _says("What Argus did: reverted the feature flag checkout-v2 (can be put back) - "
                  "refuted, put back; restarted io-shop - confirmed, nothing to put back.")
        )


@pytest.mark.unit
def test_an_action_never_performed_that_changed_nothing_is_not_said_as_what_argus_did() -> None:
    # There is nothing Argus did to say, and the cause it was for is said as
    # untested, with why, a sentence later - listed here as well, the one
    # rollback was said twice.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(actions=[
                an_action("Did not roll back the deployment of io-shop",
                          verdict=Verdict.PLATFORM_UNREACHABLE,
                          progress=ActionProgress.NOT_PERFORMED,
                          standing="nothing was changed", has_a_way_back=False),
                an_action(SOME_ACTION, verdict=Verdict.CONFIRMED, standing="still in place")])
        ) \
        .when(
            lambda: the_executive_summary(evidence, a_measured_incident(), SOME_CAUSE, "")
        ) \
        .then(all_of(
            _says("What Argus did: reverted the feature flag checkout-v2 (can be put back) - "
                  "confirmed, still in place."),
            _does_not_say("roll back")
        ))


@pytest.mark.unit
def test_an_incident_whose_one_action_never_performed_changed_nothing_says_nothing_it_did() -> None:
    Scenario() \
        .given(
            evidence := an_evidence_bundle(actions=[
                an_action("Did not roll back the deployment of io-shop",
                          verdict=Verdict.PLATFORM_UNREACHABLE,
                          progress=ActionProgress.NOT_PERFORMED,
                          standing="nothing was changed", has_a_way_back=False)])
        ) \
        .when(
            lambda: the_executive_summary(evidence, a_measured_incident(), SOME_CAUSE, "")
        ) \
        .then(
            _does_not_say("What Argus did")
        )


@pytest.mark.unit
@pytest.mark.parametrize(("left_something", "left_behind_known", "standing"), [
    (True, True, "not made; what it changed on the way is still in place"),
    (False, False, "not known whether anything was changed")
], ids=["left-a-change-on-the-way", "not-known-what-it-left"])
def test_an_action_never_performed_that_may_have_changed_something_is_said(
        *, left_something: bool, left_behind_known: bool, standing: str) -> None:
    # A rollback that suspended the sync before the platform refused it left
    # that change standing, and one whose answer was lost may have: the
    # summary is where a reader learns a change of Argus's is still out there.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(actions=[
                an_action("Did not roll back the deployment of io-shop",
                          verdict=Verdict.PLATFORM_UNREACHABLE,
                          progress=ActionProgress.NOT_PERFORMED,
                          standing=standing, has_a_way_back=left_something,
                          left_behind_known=left_behind_known)])
        ) \
        .when(
            lambda: the_executive_summary(evidence, a_measured_incident(), SOME_CAUSE, "")
        ) \
        .then(
            _says("What Argus did: did not roll back the deployment of io-shop")
        )


@pytest.mark.unit
def test_an_action_an_earlier_incident_had_tried_says_what_it_came_to_there() -> None:
    # Told only what this incident did, a revert reads as a fresh experiment
    # where it repeated one that had already failed - and nothing else a reader
    # sees first says so.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(actions=[
                an_action(SOME_ACTION, verdict=Verdict.REFUTED, standing="put back",
                          tried_before=[Verdict.REFUTED])])
        ) \
        .when(
            lambda: the_executive_summary(evidence, a_measured_incident(), SOME_CAUSE, "")
        ) \
        .then(
            _says("On an earlier incident like this one, Argus had also reverted the feature "
                  "flag checkout-v2, and it was refuted there.")
        )


@pytest.mark.unit
def test_an_action_several_earlier_incidents_had_tried_says_what_it_came_to_on_each() -> None:
    Scenario() \
        .given(
            evidence := an_evidence_bundle(actions=[
                an_action(SOME_ACTION, verdict=Verdict.REFUTED, standing="put back",
                          tried_before=[Verdict.REFUTED, Verdict.REFUTED])])
        ) \
        .when(
            lambda: the_executive_summary(evidence, a_measured_incident(), SOME_CAUSE, "")
        ) \
        .then(
            _says("On 2 earlier incidents like this one, Argus had also reverted the feature "
                  "flag checkout-v2, and it was refuted on each.")
        )


@pytest.mark.unit
def test_an_action_earlier_incidents_judged_differently_says_how_often_each() -> None:
    Scenario() \
        .given(
            evidence := an_evidence_bundle(actions=[
                an_action(SOME_ACTION, verdict=Verdict.REFUTED, standing="put back",
                          tried_before=[Verdict.REFUTED, Verdict.CONFIRMED, Verdict.REFUTED])])
        ) \
        .when(
            lambda: the_executive_summary(evidence, a_measured_incident(), SOME_CAUSE, "")
        ) \
        .then(
            _says("On 3 earlier incidents like this one, Argus had also reverted the feature "
                  "flag checkout-v2: it was refuted on 2 and confirmed on 1.")
        )


@pytest.mark.unit
def test_an_action_never_performed_is_not_said_to_have_been_taken_again() -> None:
    # Its words say it was not done, and "Argus had also did not revert" says
    # nothing a reader can use.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(actions=[
                an_action("Did not revert the feature flag checkout-v2",
                          progress=ActionProgress.NOT_PERFORMED,
                          tried_before=[Verdict.REFUTED])])
        ) \
        .when(
            lambda: the_executive_summary(evidence, a_measured_incident(), SOME_CAUSE, "")
        ) \
        .then(
            _does_not_say("earlier incident")
        )


@pytest.mark.unit
def test_a_cause_argus_held_back_from_testing_is_said_with_why_in_its_own_words() -> None:
    # The candidate's own words for why, not its row's "never tried: ...",
    # which would say it twice. By its place among the candidates formed, not
    # its summary: that is the investigator's own sentences, three of them in
    # one write-up, and set inside this one they run on into the reason. Not
    # its rank either, which restarts with each round. Its label after the
    # place, which leads to its row on the page and to nothing where the
    # summary is said on its own. Called the candidate, as its reason calls it:
    # "the cause it formed first" and then "the candidate" read as two things.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(candidates=[a_candidate(
                "the rename broke the scrape", tested=False,
                result="rolling it back would undo a change somebody meant")])
        ) \
        .when(
            lambda: the_executive_summary(evidence, a_measured_incident(), SOME_CAUSE, "")
        ) \
        .then(
            _says("Argus did not test the first candidate it formed (C1): rolling it back "
                  "would undo a change somebody meant.")
        )


@pytest.mark.unit
def test_a_summary_said_off_the_page_leaves_out_the_labels_that_lead_to_its_rows() -> None:
    # In a channel there is no row for "(C1)" to lead to, so it points nowhere -
    # and the place before it already says which candidate it was.
    Scenario() \
        .given(
            summary := the_executive_summary(
                an_evidence_bundle(candidates=[a_candidate(
                    "the rename broke the scrape", tested=False,
                    result="rolling it back would undo a change somebody meant")]),
                a_measured_incident(), SOME_CAUSE, "")
        ) \
        .when(
            lambda: said_off_the_page(summary)
        ) \
        .then(all_of(
            _says("Argus did not test the first candidate it formed: rolling it back would "
                  "undo a change somebody meant."),
            _does_not_say("(C1)")
        ))


@pytest.mark.unit
def test_a_held_back_cause_is_counted_as_its_label_counts_it() -> None:
    # Candidates blaming one move are one row; the label still counts each
    # candidate, and "the second candidate it formed (C3)" names a place the
    # label contradicts.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(candidates=[
                a_candidate("dont care", subject="checkout-v2", from_state="off",
                            to_state="on"),
                a_candidate("dont care", subject="checkout-v2", from_state="off",
                            to_state="on"),
                a_candidate("dont care", subject="scorer", tested=False,
                            result="nothing could confirm it")])
        ) \
        .when(
            lambda: the_executive_summary(evidence, a_measured_incident(), SOME_CAUSE, "")
        ) \
        .then(
            _says("Argus did not test the third candidate it formed (C3): nothing could "
                  "confirm it.")
        )


@pytest.mark.unit
@pytest.mark.parametrize(("place", "said"), [(11, "11th"), (12, "12th"), (13, "13th"),
                                             (21, "21st"), (22, "22nd"), (23, "23rd"),
                                             (111, "111th"), (112, "112th"),
                                             (113, "113th")])
def test_a_held_back_cause_past_the_tenth_takes_the_ending_its_place_takes(
        place: int, said: str) -> None:
    # Past the tenth the place is said in figures, and a figure takes the
    # ending English gives it - the 21st, never the 21th - with the teens the
    # exception, taking "th" whatever they end in.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(candidates=[
                *[a_candidate("dont care", subject=f"dont-care-{earlier}")
                  for earlier in range(1, place)],
                a_candidate("dont care", subject="scorer", tested=False,
                            result="nothing could confirm it")])
        ) \
        .when(
            lambda: the_executive_summary(evidence, a_measured_incident(), SOME_CAUSE, "")
        ) \
        .then(
            _says(f"Argus did not test the {said} candidate it formed (C{place}): nothing "
                  f"could confirm it.")
        )


@pytest.mark.unit
def test_a_draft_fix_and_a_recommended_action_are_said_as_left_to_a_person() -> None:
    # Never as having fixed anything: nothing ran the fix, and nothing took
    # the recommendation. The fix by the name the rest of the document gives
    # it, which is the name a mention of it leads to the fix by.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(
                pull_request=OpenedPullRequest(number=315, url="https://github.invalid/pull/315",
                                               branch="dont-care"),
                recommended_action="Restart the scorer")
        ) \
        .when(
            lambda: the_executive_summary(evidence, a_measured_incident(), SOME_CAUSE, "")
        ) \
        .then(
            _says("Argus opened a draft fix, PR #315, for a person to review and merge.",
                  "Argus recommends this and did not take it: restart the scorer.")
        )


@pytest.mark.unit
def test_a_draft_fix_written_against_a_branch_without_what_ran_is_said_to_need_a_deploy() -> None:
    # Told it in the brief, write-ups said it in fifteen of fifteen and then in
    # two of five, the rest dropping it - and with it that merging alone changes
    # nothing that runs. Said by the document, no answer can drop it.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(
                pull_request=OpenedPullRequest(number=315, url="https://github.invalid/pull/315",
                                               branch="dont-care"),
                code_reading=a_code_reading(outcome=FixOutcome.PROPOSED, branch_read="main",
                                            holds_what_ran=False))
        ) \
        .when(
            lambda: the_executive_summary(evidence, a_measured_incident(), SOME_CAUSE, "")
        ) \
        .then(
            _says("Argus opened a draft fix, PR #315, for a person to review and merge. It "
                  "was written against main, which does not contain the revision that ran: "
                  "merged, it changes what runs only once a deploy carries it.")
        )


@pytest.mark.unit
def test_a_fix_written_and_not_kept_is_said_with_the_item_that_writes_it_again() -> None:
    # Every open item the record holds is said as left to a person, this one
    # with its label: "did not open it" alone read as a draft waiting somewhere.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(
                actions=[], code_reading=a_code_reading(outcome=FixOutcome.NOT_OPENED))
        ) \
        .when(
            lambda: the_executive_summary(evidence, a_measured_incident(), SOME_CAUSE, "")
        ) \
        .then(
            _says("Code-Fix kept none of the fix it wrote, which helps only once code outside "
                  "the repository changes as well: writing it again is AI-1.")
        )


@pytest.mark.unit
@pytest.mark.parametrize(("branch", "said"), [
    ("argus/fix-abc", "Code-Fix could not propose the fix it wrote: opening its pull request "
                      "from argus/fix-abc is AI-1."),
    (None, "Code-Fix could not put the fix it wrote on a branch: writing it again is AI-1.")
], ids=["left-on-a-branch", "on-no-branch"])
def test_a_fix_written_and_not_proposed_is_said_with_the_item_that_proposes_it(
        branch: str | None, said: str) -> None:
    # Said as left to a person, with its label, as every open item the record
    # holds is.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(
                actions=[], code_reading=a_code_reading(outcome=FixOutcome.NOT_POSSIBLE,
                                                        unproposed=True, branch_written=branch))
        ) \
        .when(
            lambda: the_executive_summary(evidence, a_measured_incident(), SOME_CAUSE, "")
        ) \
        .then(
            _says(said)
        )


@pytest.mark.unit
@pytest.mark.parametrize("holds_what_ran", [True, None], ids=["it-does", "nobody-established"])
def test_a_draft_fix_whose_branch_is_not_known_to_lack_what_ran_needs_no_deploy_said(
        *, holds_what_ran: bool | None) -> None:
    Scenario() \
        .given(
            evidence := an_evidence_bundle(
                pull_request=OpenedPullRequest(number=315, url="https://github.invalid/pull/315",
                                               branch="dont-care"),
                code_reading=a_code_reading(outcome=FixOutcome.PROPOSED, branch_read="main",
                                            holds_what_ran=holds_what_ran))
        ) \
        .when(
            lambda: the_executive_summary(evidence, a_measured_incident(), SOME_CAUSE, "")
        ) \
        .then(
            _does_not_say("once a deploy carries it")
        )


@pytest.mark.unit
def test_automatic_sync_left_off_is_said_between_the_draft_fix_and_the_recommendation() -> None:
    # It decides whether merging the draft does anything, and turning it on too
    # soon is the one move that puts the fault back - which the record's own
    # item says, where whoever turns it on reads it. Said here as well, the page
    # carried the sentence twice, word for word: so with when, and by the item.
    # After the fix, as the action items take it: the fix is what should arrive
    # when it is.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(
                actions=[an_action(SOME_ACTION, paused_sync_of="io-shop")],
                pull_request=OpenedPullRequest(number=315, url="https://github.invalid/pull/315",
                                               branch="dont-care"),
                recommended_action="restart the scorer")
        ) \
        .when(
            lambda: the_executive_summary(evidence, a_measured_incident(), SOME_CAUSE, "")
        ) \
        .then(all_of(
            _says("for a person to review and merge. Argus left automatic sync of io-shop off, "
                  "to be turned back on once its repository says what should run (AI-2). "
                  "Argus recommends this"),
            _does_not_say("undoing what Argus changed by hand")
        ))


@pytest.mark.unit
def test_a_summary_said_off_the_page_leaves_out_the_item_sync_left_off_leads_to() -> None:
    # In a channel there is no row for "(AI-1)" to lead to - and so nothing to
    # say when sync goes back on but the sentence the label followed.
    Scenario() \
        .given(
            summary := the_executive_summary(
                an_evidence_bundle(actions=[an_action(SOME_ACTION, paused_sync_of="io-shop")]),
                a_measured_incident(), SOME_CAUSE, "")
        ) \
        .when(
            lambda: said_off_the_page(summary)
        ) \
        .then(all_of(
            _says("Argus left automatic sync of io-shop off, to be turned back on once its "
                  "repository says what should run."),
            _does_not_say("(AI-")
        ))


@pytest.mark.unit
def test_automatic_sync_that_may_be_off_is_said_as_nobody_s_to_say_with_the_item_to_look() -> None:
    Scenario() \
        .given(
            evidence := an_evidence_bundle(
                actions=[an_action(SOME_ACTION, may_have_paused_sync_of="io-shop")])
        ) \
        .when(
            lambda: the_executive_summary(evidence, a_measured_incident(), SOME_CAUSE, "")
        ) \
        .then(all_of(
            _says("Argus may have left automatic sync of io-shop off, and nobody can say: "
                  "somebody has to look, and turn it back on once its repository says what "
                  "should run (AI-1)."),
            _does_not_say("Argus left automatic sync")
        ))


@pytest.mark.unit
def test_a_summary_said_off_the_page_still_says_somebody_has_to_look_whether_sync_is_off() -> None:
    # In a channel there is no row for "(AI-1)" to lead to, so what is asked for,
    # and when sync goes back on, have to be in the sentence itself.
    Scenario() \
        .given(
            summary := the_executive_summary(
                an_evidence_bundle(
                    actions=[an_action(SOME_ACTION, may_have_paused_sync_of="io-shop")]),
                a_measured_incident(), SOME_CAUSE, "")
        ) \
        .when(
            lambda: said_off_the_page(summary)
        ) \
        .then(all_of(
            _says("Argus may have left automatic sync of io-shop off, and nobody can say: "
                  "somebody has to look, and turn it back on once its repository says what "
                  "should run."),
            _does_not_say("(AI-")
        ))


@pytest.mark.unit
@pytest.mark.parametrize(("the_reading", "said"), [
    pytest.param(a_code_reading(outcome=FixOutcome.NOT_OPENED),
                 "Code-Fix kept none of the fix it wrote, which helps only once code outside "
                 "the repository changes as well: writing it again is left to a person.",
                 id="not-kept"),
    pytest.param(a_code_reading(outcome=FixOutcome.NOT_POSSIBLE, unproposed=True,
                                branch_written="argus/fix-abc"),
                 "Code-Fix could not propose the fix it wrote: opening its pull request from "
                 "argus/fix-abc is left to a person.",
                 id="left-on-a-branch"),
    pytest.param(a_code_reading(outcome=FixOutcome.NOT_POSSIBLE, unproposed=True,
                                branch_written=None),
                 "Code-Fix could not put the fix it wrote on a branch: writing it again is left "
                 "to a person.",
                 id="on-no-branch")
])
def test_a_fix_left_to_do_is_said_off_the_page_as_left_to_a_person_not_as_an_item(
        the_reading: FixAttempted, said: str) -> None:
    # On the page "is AI-1" leads to the item's row. In a channel there is no
    # such row, and a sentence ending on its label asks nobody for anything.
    Scenario() \
        .given(
            summary := the_executive_summary(
                an_evidence_bundle(actions=[], code_reading=the_reading),
                a_measured_incident(), SOME_CAUSE, "")
        ) \
        .when(
            lambda: said_off_the_page(summary)
        ) \
        .then(all_of(
            _says(said),
            _does_not_say("AI-")
        ))


@pytest.mark.unit
def test_an_incident_argus_escalated_is_said_to_have_been_handed_to_a_person() -> None:
    # Saying only what Argus did, the summary of an incident it ran out of
    # moves on reads as one it closed.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(escalated=True)
        ) \
        .when(
            lambda: the_executive_summary(evidence, a_measured_incident(), SOME_CAUSE, "")
        ) \
        .then(
            _says("Argus handed the incident to a person.")
        )


@pytest.mark.unit
def test_a_disproven_alarm_is_summed_up_as_an_alert_argus_closed_never_as_an_incident() -> None:
    # Measured as an incident, it read as a service broken from the alert and
    # never back, with a loss nobody could count. There was no incident: the
    # alert and when Argus closed it, then why in the model's words.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(onset_at=None,
                                           ended_at=STARTED_AT + timedelta(seconds=5),
                                           candidates=[], actions=[], disproven=True),
            measured := a_measured_incident(onset_at=None, back_to_normal_at=None,
                                            duration_in_hours=5 / 3600, loss=None,
                                            baseline_revenue=None, rates=None)
        ) \
        .when(
            lambda: the_executive_summary(evidence, measured, SOME_CAUSE, SOME_RISK)
        ) \
        .then(
            the_answer_was(f"The alert came at 12:10 UTC, and Argus closed it as disproven at "
                           f"12:10:05 UTC. {SOME_CAUSE} {SOME_RISK}")
        )


@pytest.mark.unit
def test_nothing_still_at_risk_is_left_unsaid() -> None:
    Scenario() \
        .given(
            evidence := an_evidence_bundle(actions=[an_action(SOME_ACTION,
                                                              verdict=Verdict.CONFIRMED)]),
            measured := a_measured_incident(loss=None)
        ) \
        .when(
            lambda: the_executive_summary(evidence, measured, SOME_CAUSE, "")
        ) \
        .then(
            the_answer_was(
                "The service broke at 12:00 UTC and was back to normal at 12:10 UTC, "
                "10 minutes later. No loss was estimated: the shop's takings could not be "
                f"read. {SOME_CAUSE} What Argus did: reverted the feature flag checkout-v2 "
                f"(can be put back) - confirmed, still in place.")
        )


def _says(*expected: str) -> Assertion[str]:
    def assertion(summary: str) -> bool:
        missing = [wanted for wanted in expected if wanted not in summary]
        if missing:
            raise AssertionError(f"Expected the summary to say {missing}, and it said: "
                                 f"{summary}")

        return True

    return assertion


def _does_not_say(unwanted: str) -> Assertion[str]:
    def assertion(summary: str) -> bool:
        if unwanted in summary:
            raise AssertionError(f"Expected the summary not to say [{unwanted}], and it said: "
                                 f"{summary}")

        return True

    return assertion


@pytest.mark.unit
def test_an_action_owing_its_put_back_says_what_it_came_to_on_earlier_incidents() -> None:
    # The change was made - the put-back is what never ran - so it repeated
    # an experiment an earlier incident made, and is said to have.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(actions=[
                an_action(SOME_ACTION, verdict=Verdict.REFUTED,
                          standing="did not help, and was not put back",
                          progress=ActionProgress.PUTTING_BACK,
                          tried_before=[Verdict.REFUTED])])
        ) \
        .when(
            lambda: the_executive_summary(evidence, a_measured_incident(), SOME_CAUSE, "")
        ) \
        .then(
            _says("On an earlier incident like this one, Argus had also reverted the feature "
                  "flag checkout-v2, and it was refuted there.")
        )

"""What the incident cost, as the model is told it: the failed requests, the
series the alert rule watches, how long requests took, and what the shop lost.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Final

from evidence_contract import SeriesQuery, Unit
from grounded_writing import Figure
from investigation_contract import ChannelReading
from narration import NOT_TOLD_APART

from postmortem_writing.answer import LOGS_SHOW_SERVING_AS_BEFORE_FIELD
from postmortem_writing.estimate import ErrorRates, LatencyLevels, RuleSeriesLevels, Unmeasured
from postmortem_writing.evidence import IncidentEvidence
from postmortem_writing.figures import (
    CUSTOMER_LOSS_FIGURE,
    ERRORS_AT_WORST_FIGURE,
    ERRORS_BEFORE_FIGURE,
    ERRORS_RISE_FIGURE,
    ERRORS_WHILE_BROKEN_FIGURE,
    LATENCY_AT_WORST,
    LATENCY_BEFORE,
    LATENCY_WHILE_BROKEN,
    QUANTILE_SAID,
    SERIES_AT_WORST_FIGURE,
    SERIES_BEFORE_FIGURE,
    SERIES_WHILE_BROKEN_FIGURE,
    figure_named,
    figures_of,
    latency_figure,
    the_finding_named,
    the_latency_told,
)
from postmortem_writing.log_groups import labels_reaching_into
from postmortem_writing.measuring import Measurements

# Why the error rates went unmeasured, as the model is told it. Three gaps that
# read alike as an absent figure and are not alike: a read that came back empty
# is an outage of the metrics, and the other two are reads that answered - over
# a shorter memory than the fault's, or over none of the stretch it broke.
_WHY_UNMEASURED: Final[dict[Unmeasured, str]] = {
    Unmeasured.NOTHING_READ: "the metrics for the incident could not be read",
    Unmeasured.NO_MINUTE_IN_THE_HOUR_BEFORE_THE_ONSET: (
        "metrics were read, but none from the hour before the onset, so there is "
        "no calm level to measure a rise against"),
    Unmeasured.NO_MINUTE_WHILE_BROKEN: (
        "metrics were read, but none from while the service was broken")
}

# The same gap where the metrics stopped at the onset. Its own sentence, because
# the outage section says that stretch is not known to have been trouble
# (`outage_told`), and "while the service was broken" would say it was.
_NONE_AFTER_THE_METRICS_STOPPED: Final = "none were collected after the metrics stopped"

# And where they resumed, the stretch ends there: "after they stopped" would say
# no minute came back at all, of a read holding the minutes they resumed with.
_NONE_UNTIL_THE_METRICS_RESUMED: Final = (
    "none were collected from when the metrics stopped until they resumed")

# Where no minute of the metrics came back and the alert gave no time either:
# nothing to look back from, so the walk read no deploys or logs and escalated -
# by design. Never told it, a write-up listed the reads it never made as what
# went wrong. The document already says they were not made - Supporting
# information's "Deploys not read" and "Not read." - so the model is told not to
# list them there. Not told to leave them unsaid: a step of the chain says what
# it could not rule out, and these are why.
_NOTHING_TO_LOOK_BACK_FROM: Final = (
    "With no minute of metrics and no time from the alert, there was nothing to look "
    "back from, so Argus read no deploys or logs and escalated, as it is built to - the "
    "document says so already: do not list it as something that went wrong. Reading "
    "them is the next step for the person it escalated to, and belongs in the action "
    "items.")


def the_harm_told(evidence: IncidentEvidence, measured: Measurements) -> list[str]:
    """What the incident cost, by every measure Argus has of it.

    Nothing of it where the alarm was disproven: the line saying it was not
    broken is the whole of it, and an error rate or a loss said beside it as
    unmeasured reads as a fault nobody measured.
    """
    if evidence.disproven:
        return []

    figures = figures_of(evidence, measured)
    latency_told = the_latency_told(evidence, measured)

    return [
        *_what_the_error_rate_did(measured.error_rates, measured.error_rates_unmeasured,
                                  metrics_stopped=measured.metrics_stopped_at is not None,
                                  metrics_resumed=measured.metrics_resumed_at is not None,
                                  logs_reaching_in=_the_logs_reaching_in(evidence, measured),
                                  figures=figures),
        *([_NOTHING_TO_LOOK_BACK_FROM]
          if _nothing_was_looked_back_from(evidence, measured) else []),
        *_what_the_rules_series_did(measured.rule_series, measured.rule_series_query,
                                    measured.rule_series_unit, evidence,
                                    measured.error_rates, figures,
                                    is_the_error_rate=measured.rule_series_is_the_error_rate,
                                    latency_told=bool(latency_told)),
        *_how_long_requests_took(latency_told, figures,
                                 the_series_is_the_harm=_the_series_is_the_harm(measured)),
        _what_customers_lost(measured, figures)
    ]


def _the_logs_reaching_in(evidence: IncidentEvidence, measured: Measurements) -> list[str]:
    """The labels of the log lines read that reach into a stretch the metrics
    did not cover - none where they covered it all."""
    if measured.metrics_stopped_at is None:
        return []

    return labels_reaching_into(evidence.log_lines, measured.metrics_stopped_at,
                                measured.metrics_resumed_at)


def _nothing_was_looked_back_from(evidence: IncidentEvidence, measured: Measurements) -> bool:
    """Whether every part of `_NOTHING_TO_LOOK_BACK_FROM` is true: no minute
    came back and nothing else dated an onset or anchored the walk, no deploys
    or logs were read, and the walk escalated. An alert that dates its own onset
    is investigated over an empty window, one that says when it fired is
    investigated from that minute, and a person can end the walk - of any of
    them, the line would be false. So would it be of a walk anchored on the
    alarm that ran out before reading anything: it had a minute to read from."""
    return (measured.error_rates_unmeasured is Unmeasured.NOTHING_READ
            and measured.onset_at is None
            and evidence.anchored_at is None
            and evidence.escalated
            and evidence.deploys_reading is ChannelReading.NOT_ASKED
            and evidence.logs_reading is ChannelReading.NOT_ASKED)


def _what_the_error_rate_did(rates: ErrorRates | None,
                             unmeasured: Unmeasured | None,
                             *,
                             metrics_stopped: bool,
                             metrics_resumed: bool,
                             logs_reaching_in: Sequence[str],
                             figures: Mapping[str, Figure]) -> list[str]:
    """The error rate at every level worth reporting, each named for itself.

    One line per question. The rise answers attribution - how much of the
    traffic failed that would not have failed anyway - and the levels answer
    severity, which is what a reader means by "how bad was it". A single
    figure labelled as the error rate was being asked both: handed one, a
    model said in its own assumptions that the number was unusable and went to
    the per-minute logs for the severity it actually needed.

    Said to be the whole service's. Labelled only "Error rate", beside logs
    warning of one page's own rate, write-ups called this figure that page's.

    Where it was not measured, why not. Every gap was once told to the model as
    metrics that could not be read, about a read that had returned six hours of
    them - all after an onset a week earlier - and the write-up described a
    monitoring outage.

    Said as the metrics' gap rather than the record's. Told the error rate was
    not known, a model that had cited the shop's own warned rate from its logs
    wrote that no error rate existed, and asked for the logs it had already read
    to be reviewed. And where the metrics had stopped, the stretch after is not
    called the minutes the service was broken in: nothing says it was. The
    log lines reaching into it are pointed to: told only that the metrics did
    not measure it, a model wrote that the error rate over the stretch could
    not be measured, of one the shop's own logged rate covered. And by label:
    told only that they were the service's own account, a write-up still said
    no error rate existed for the stretch, beside a row whose figures there
    were the shop's logged rate. Not called a rate, since what a line's figures
    measure is the line's to say. And what they show is left to the field that
    says it: told here to say it, beside a gap paragraph telling it to say it
    nowhere else, the brief asked both ways.
    """
    if rates is None:
        stopped = metrics_stopped and unmeasured is Unmeasured.NO_MINUTE_WHILE_BROKEN
        reason = (
            _NONE_UNTIL_THE_METRICS_RESUMED if stopped and metrics_resumed
            else _NONE_AFTER_THE_METRICS_STOPPED if stopped
            else _WHY_UNMEASURED[unmeasured] if unmeasured is not None
            else None
        )
        why = f" - {reason}" if reason is not None else ""
        labels = ", ".join(f"[{label}]" for label in logs_reaching_in)
        logged = (f"; the log lines that reach into that stretch, {labels}, are the "
                  f"service's own account of it, so do not say nothing was measured; what "
                  f"they show is said by the document itself, from your answer to "
                  f"{LOGS_SHOW_SERVING_AS_BEFORE_FIELD}" if logs_reaching_in else "")

        return [f"Error rate: not measured by the metrics{why}{logged}."]

    return [
        f"The service's error rate over all its requests, before it began: "
        f"{figure_named(ERRORS_BEFORE_FIGURE, figures)}.",
        f"The same rate while it was broken: {figure_named(ERRORS_WHILE_BROKEN_FIGURE, figures)}, "
        f"peaking at {figure_named(ERRORS_AT_WORST_FIGURE, figures)}{_the_peak_held_to(rates)}.",
        _the_rise(rates, figures)
    ]


def _the_peak_held_to(rates: ErrorRates) -> str:
    """What the peak is beside how high the worst minutes go on their own -
    nothing where it went higher, which is the peak the line already says."""
    match rates.peaked_beyond_its_variation:
        case False:
            return " - no higher than the worst minutes of stretches as long before it began"
        case None:
            return f" - which {NOT_TOLD_APART}"
        case True:
            return ""


def _the_rise(rates: ErrorRates, figures: Mapping[str, Figure]) -> str:
    """How much of the traffic failed that would not have otherwise - or that
    none did, or none anyone can tell from the rate's own variation.

    A rise at or below nothing is no rise. "-0.3% of traffic failed" says the
    opposite of what it means, and a model handed it explains a failure nobody
    measured; the levels beside it already say what the rate was. The figure
    itself stays unclamped where it is measured (`ErrorRates.rise`).

    Nor is a rise that stretches as long before it began reached on their own:
    a service idling between one and two percent goes above its average in
    half its quiet stretches, and a write-up told each one was a rise blames
    the incident for noise. Nor one within two of the steps the rate moves in,
    said as that: one minute a step higher lifted a stretch's mean past the
    calm's ceiling, and "averaged as high on their own" would not be true of it.
    """
    if rates.rise <= 0:
        return ("Rise above baseline: none - no more of the traffic failed while "
                "it was broken than before it began.")

    match rates.rose_beyond_its_variation:
        case False if rates.passed_its_ceiling_within_its_noise:
            return ("Rise above baseline: none beyond its normal variation - no more than "
                    "two of the steps the rate moves in.")
        case False:
            return ("Rise above baseline: none beyond its normal variation - stretches as "
                    "long before it began averaged as high on their own.")
        case None:
            return (f"Rise above baseline: {NOT_TOLD_APART} - the calm before it began was "
                    f"too short to say how high the rate goes on its own.")
        case True:
            return (f"Rise above baseline: {figure_named(ERRORS_RISE_FIGURE, figures)} of traffic "
                    f"failed that otherwise would not have.")


def _what_customers_lost(measured: Measurements, figures: Mapping[str, Figure]) -> str:
    """The customer loss, as the page says it, and how it was measured.

    Argus's one direct measure of who the incident affected: never told it, a
    write-up over a loss of nothing said the shop only "appears to have kept
    serving". How it was measured, so it is weighed as a shortfall in takings
    rather than as a count of shoppers. A floor where the service was not seen
    back to normal, since the takings were counted with it still going.
    """
    if measured.loss is None:
        return "Customer loss: not estimated."

    unended = measured.back_to_normal_at is None
    bound = "; a lower bound, counted with the service not seen back to normal" if unended else ""

    if not measured.loss:
        return (f"Customer loss: none{' so far' if unended else ''} - the shop's takings over "
                f"the incident fell short of the same hours whole weeks earlier by no more "
                f"than those hours vary on their own, if at all{bound}.")

    return (f"Customer loss: {'at least ' if unended else ''}"
            f"{figure_named(CUSTOMER_LOSS_FIGURE, figures)} - how far the shop's takings over the "
            f"incident fell short of the same hours whole weeks earlier, beyond how much "
            f"those hours vary on their own{bound}.")


def _what_the_rules_series_did(levels: RuleSeriesLevels | None,
                               query: SeriesQuery | None,
                               unit: Unit | None,
                               evidence: IncidentEvidence,
                               rates: ErrorRates | None,
                               figures: Mapping[str, Figure],
                               *,
                               is_the_error_rate: bool,
                               latency_told: bool) -> list[str]:
    """The series the alert rule evaluates, at the error rate's levels.

    Nothing at all where the metrics carry no such series - not a line saying it
    sat at nothing, which would describe a service whose answers had gone
    entirely. Its direction is said with it, because its worst is its lowest or
    its highest according to the rule, and the number alone does not say which.

    Named by the rule's query, where its series could be followed to one: the
    alert's words are the rule's condition - its threshold and its wait - and a
    series named by them is named by when it fires. The query goes as written,
    because its numbers are none of the incident's and tagged as figures they
    would be offered as some; and the model is asked to say it in words, since
    a reader does not read PromQL. Beside it, what the alert said - the words it
    was sent with, or its title where it was sent none - said as the alert's:
    a title is the rule's name, and three latency rules share one, where the
    words say which percentile, which share. Their figures carry the names the
    alert's line shows them by, being the same figures.

    In the unit the rule's panel or its metric's name says, which the figures
    carry - a share of one as a percentage. Where neither says one, that is said
    rather than left for the model to fill: a bare number beside an alert in
    percent reads as a second scale, and a unit supplied is one nobody measured.

    A series that got worse is asked what that meant for the people using the
    service, whatever the failed requests did: the failed requests are a share
    of traffic, and say nothing of a purchase filed in the wrong place or a page
    that took a second longer. Where no rise in them was measured, the series is
    said to be the harm as well - every request succeeded, and a write-up
    reading the failed requests alone called the harm "small to none" while its
    series tripled. A series that held is asked neither: nothing is not a harm,
    and a model asked to say what it meant has to make a meaning up. Nor is a
    series that is the error rate itself: what it getting worse meant for the
    people using the service is the symptom, said already, and asked it again
    write-ups said the symptom twice.
    """
    if levels is None:
        return []

    worse = "worse falling" if levels.worse_when == "below" else "worse rising"
    alert_said = (f'its alert said "{the_finding_named(evidence.alert_finding)}"'
                  if evidence.alert_finding
                  else f'its alert is titled "{evidence.alert_title}"')
    named = (f", `{query}` - {alert_said} -" if query is not None
             else f" - {alert_said} -")
    in_words = " Say what it measures in words, not by its query." if query is not None else ""
    no_unit = (" The rule does not say what unit its series is in, so give these as "
               "numbers alone, with no unit." if unit is None else "")

    return [
        f"The series behind the alert{named} which its alert rule evaluates "
        f"and calls {worse}: {figure_named(SERIES_BEFORE_FIGURE, figures)} before it began, "
        f"{figure_named(SERIES_WHILE_BROKEN_FIGURE, figures)} on average while it was "
        f"broken, and {figure_named(SERIES_AT_WORST_FIGURE, figures)} at its worst."
        f"{no_unit}{in_words}",
        *_what_it_meant(levels, rates, is_the_error_rate=is_the_error_rate,
                        latency_told=latency_told)
    ]


def _what_it_meant(levels: RuleSeriesLevels, rates: ErrorRates | None,
                   *,
                   is_the_error_rate: bool, latency_told: bool) -> list[str]:
    """What the model is asked of the series beyond its levels: nothing where it
    held or is the error rate itself, and what it meant for the people using the
    service where it got worse - as the harm itself where the failed requests
    did not rise, beside how much longer requests took where that is told."""
    if not _is_the_harm(levels, rates, is_the_error_rate=is_the_error_rate):
        if levels.got_worse and not is_the_error_rate:
            return ["Failed requests rose as well, as a share of traffic - say also what "
                    "this series getting worse meant for the people using the service."]

        return []

    if latency_told:
        return ["No rise in failed requests was measured, so the harm to report is "
                f"what this series did and {_HOW_MUCH_LONGER_REQUESTS_TOOK}: say what "
                "both meant for the people using the service, not that little or "
                "nothing failed."]

    return ["No rise in failed requests was measured, so the harm to report is "
            "what this series did: say what it meant for the people using the "
            "service, not that little or nothing failed."]


def _the_series_is_the_harm(measured: Measurements) -> bool:
    """Whether the brief reports the rule's series as the harm - which it does
    where the series got worse, is not the error rate, and no rise in failed
    requests was measured."""
    levels = measured.rule_series

    return levels is not None and _is_the_harm(
        levels, measured.error_rates, is_the_error_rate=measured.rule_series_is_the_error_rate)


def _is_the_harm(levels: RuleSeriesLevels, rates: ErrorRates | None,
                 *,
                 is_the_error_rate: bool) -> bool:
    """Whether a series is reported as the harm: got worse, is not the error
    rate, and no rise in failed requests was measured beside it."""
    return (levels.got_worse and not is_the_error_rate
            and not (rates is not None and rates.a_rise_was_measured))


# How the harm the model is asked to report points at the latency it is told.
_HOW_MUCH_LONGER_REQUESTS_TOOK: Final = "how much longer requests took"


def _how_long_requests_took(latency: list[LatencyLevels],
                            figures: Mapping[str, Figure],
                            *,
                            the_series_is_the_harm: bool) -> list[str]:
    """How long requests took at each quantile `the_latency_told` tells, at the
    error rate's levels - and, where the rule's series is not already reported
    as the harm beside it, the harm pointed at it on its own.

    Over all the service's requests, as the error rate is, and so said as
    requests rather than as the pages or calls any one of them was. Nothing at
    all where nothing is told: the brief of an incident whose requests took no
    longer says nothing of them, as it always did.
    """
    if not latency:
        return []

    def shown(levels: LatencyLevels, level: str) -> str:
        return figure_named(latency_figure(levels.quantile, level), figures)

    return [
        *(f"Requests took longer at {levels.quantile}, "
          f"{QUANTILE_SAID[levels.quantile]}: {shown(levels, LATENCY_BEFORE)} before it "
          f"began, {shown(levels, LATENCY_WHILE_BROKEN)} on average while it was broken, "
          f"and {shown(levels, LATENCY_AT_WORST)} at its worst."
          for levels in latency),
        *([] if the_series_is_the_harm else [
            "No rise in failed requests was measured, so the harm to report is "
            f"{_HOW_MUCH_LONGER_REQUESTS_TOOK}: say what that meant for the people "
            "using the service, not that little or nothing failed."])
    ]

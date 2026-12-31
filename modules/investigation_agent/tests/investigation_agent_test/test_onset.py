"""The onset judgement: which minute an investigation works from, said where
it was found - or the investigation's ending, where the window disproves the
alarm.

Called directly, with the window handed in as the loop hands it after reading
the metrics. That the loop reads them, and that what this judges is what the
model is then told, is `test_investigation.py`'s.
"""

from __future__ import annotations

from datetime import timedelta
from unittest.mock import create_autospec

import pytest
from anomaly import THE_JUDGED_SIGNALS
from argus_testkit import Assertion, Scenario, all_of, the_answer_was
from core import new_id, parse_iso, the_minute, the_second, to_iso
from core.models import AlarmClaim, Alert
from evidence_contract import MetricBucket, RuleLine, RuleReading, WorseWhen
from incident_events import IncidentEvent, Narrator, Publisher
from investigation_agent.onset import (
    TheOnset,
    a_flat_window_short_of_the_alarms_minute,
    the_onset_or_an_ending,
    the_window_opens_inside_the_incident,
)
from investigation_contract import EstablishedOnset, Findings, HowTheMinuteIsKnown

from investigation_agent_test.framework.assertions.conclusions import (
    nothing_was_published_as_the_start,
    the_alarm_was_disproven_over,
    the_anchor_published_was,
    the_candidates_are_numbered,
    the_candidates_published_are_numbered,
    the_disproof_spans,
    the_only_candidate_says,
    the_onset_published_was,
)
from investigation_agent_test.framework.builders.configuration import some_thresholds
from investigation_agent_test.framework.builders.incident import (
    A_STATED_ONSET,
    AN_ALERT_TIME,
    CALM_ERROR_RATE,
    CALM_MINUTES,
    MINUTES_BEFORE_THE_ALERT,
    a_steady_window,
    a_window_of,
    a_window_that_starts_calm,
    an_alert,
    the_onset_of,
)

DONT_CARE_INCIDENT_ID = new_id()
DONT_CARE_NARRATOR = Narrator(DONT_CARE_INCIDENT_ID, create_autospec(Publisher, instance=True))
NO_EARLIER_CANDIDATES = 0

# The column the paging rule's own series is carried under, and the name a
# disproof reports it by. Restated rather than imported: it is what the model
# reads, and what a human reads when an alarm is closed.
THE_RULES_SERIES = "rule_reading"

# The share of answers given confidently while nothing is wrong - the series a
# quality rule watches, and one that is worse falling.
SOME_CALM_SHARE = 0.9

# A minute past the line of the rule that paged.
PAST_ITS_LINE = RuleReading(
    value=0.3, worse_when="above", line=RuleLine(at=0.1, fires_on_it=False)
)

# Five hours of a service slowed for the last four, and the alarm going off at the end
# of them: more of the window is the slowdown than the calm before it.
CALM_MINUTES_BEFORE_THE_SLOWDOWN = 60
MINUTES_SLOW = 240
AT_THE_SLOW_WINDOWS_END = AN_ALERT_TIME + timedelta(
    minutes=CALM_MINUTES_BEFORE_THE_SLOWDOWN + MINUTES_SLOW - 1 - MINUTES_BEFORE_THE_ALERT
)
SOME_SLOW_P95_MS = 300
SOME_RULE = "some-rule"

# A rule's series that never comes near its line, and one that passes it.
FAR_UNDER_ITS_LINE = RuleReading(
    value=0.01, worse_when="above", line=RuleLine(at=0.1, fires_on_it=False)
)

# What an undated ending says it was left with, in the words the reader is
# given. Restated rather than imported, for the reason the series name is.
NO_MINUTES_WERE_READ = "no metrics were retrieved"
NO_MINUTE_DEPARTED = "no departure from the service's baseline in the metrics window"


@pytest.mark.unit
def test_a_flat_window_under_a_series_alarm_reports_the_alarm_disproven() -> None:
    # A window that was read and holds no departure, asked the question that
    # separates two findings it used to report as one. "I could not work out what is wrong"
    # sends a responder to the service; "nothing is wrong and the rule was
    # looking at a series that never moved" sends them to the rule, and only the
    # second is true here.
    #
    # The signals and the span ride with it because a disproof is the one claim
    # in a walk that nothing later can check. One made over a window too narrow
    # to contain the condition reads exactly like a sound one.
    a_window = a_steady_window()

    Scenario() \
        .given(
            a_window
        ) \
        .when(
            lambda: the_onset_or_an_ending(
                an_alert(stated_onset=None), DONT_CARE_INCIDENT_ID, NO_EARLIER_CANDIDATES,
                a_window, thresholds=some_thresholds(),
                established_onset=None, narrator=DONT_CARE_NARRATOR
            )
        ) \
        .then(
            _an_ending_where(the_alarm_was_disproven_over(THE_JUDGED_SIGNALS))
        )


@pytest.mark.unit
def test_a_disproof_over_a_memory_nobody_read_says_it_was_not() -> None:
    a_window = [bucket.model_copy(update={"memory_used_bytes": None})
                for bucket in a_steady_window()]

    Scenario() \
        .given(a_window) \
        .when(
            lambda: the_onset_or_an_ending(
                an_alert(stated_onset=None), DONT_CARE_INCIDENT_ID, NO_EARLIER_CANDIDATES,
                a_window, thresholds=some_thresholds(),
                established_onset=None, narrator=DONT_CARE_NARRATOR
            )
        ) \
        .then(all_of(
            _an_ending_where(the_alarm_was_disproven_over(
                tuple(signal for signal in THE_JUDGED_SIGNALS if signal != "memory_used_bytes")
            )),
            _an_ending_where(_the_reason_ends(
                "; the memory in use was not reported in every minute, so nothing here says "
                "that it did not move"
            ))
        ))


def _the_reason_ends(wanted: str) -> Assertion[Findings]:
    def assertion(findings: Findings) -> bool:
        (candidate,) = findings.candidates

        if not candidate.model_dump_json().count(wanted):
            raise AssertionError(f"Expected the reason to say [{wanted}], got [{candidate}].")

        return True

    return assertion


@pytest.mark.unit
def test_a_disproof_spans_the_window_from_its_first_minute_to_its_last() -> None:
    # The span is the other half of what a disproof claims. A reader weighs "no
    # departure" by how long it was looked for, and a disproof naming the wrong
    # ends - a minute in, or the window backwards - claims a span nobody read.
    a_window = a_steady_window()
    the_window_s_first_minute = to_iso(a_window[0].bucket_id)
    the_window_s_last_minute = to_iso(a_window[-1].bucket_id)

    Scenario() \
        .given(
            a_window
        ) \
        .when(
            lambda: the_onset_or_an_ending(
                an_alert(stated_onset=None), DONT_CARE_INCIDENT_ID, NO_EARLIER_CANDIDATES,
                a_window, thresholds=some_thresholds(),
                established_onset=None, narrator=DONT_CARE_NARRATOR
            )
        ) \
        .then(
            _an_ending_where(
                the_disproof_spans(the_window_s_first_minute, the_window_s_last_minute)
            )
        )


@pytest.mark.unit
def test_a_disproof_says_the_minutes_it_was_made_from_as_every_moment_is_written() -> None:
    # The sentence a person picking the incident up is given for why nothing was looked into.
    a_window = a_steady_window()
    first, last = to_iso(a_window[0].bucket_id), to_iso(a_window[-1].bucket_id)

    Scenario() \
        .given(
            a_window
        ) \
        .when(
            lambda: the_onset_or_an_ending(
                an_alert(stated_onset=None), DONT_CARE_INCIDENT_ID, NO_EARLIER_CANDIDATES,
                a_window, thresholds=some_thresholds(),
                established_onset=None, narrator=DONT_CARE_NARRATOR
            )
        ) \
        .then(
            _an_ending_where(the_only_candidate_says(
                f"in the minutes read from {first} to {last} ({len(a_window)} in all)"
            ))
        )


@pytest.mark.unit
def test_a_disproof_names_the_rules_series_among_the_signals_it_judged() -> None:
    # The rule's series was read and stayed where it always is, so the alarm is
    # contradicted on the series it fired on as well as on the five. A disproof
    # leaving it out would claim less than was checked, and one naming it where
    # it was never read would claim more - and either reads exactly like a sound
    # one.
    some_rule = "kuki-rule"
    some_steady_share = RuleReading(value=SOME_CALM_SHARE, worse_when="below")
    a_window = a_steady_window(rule_reading=some_steady_share)

    Scenario() \
        .given(
            a_window
        ) \
        .when(
            lambda: the_onset_or_an_ending(
                an_alert(stated_onset=None, rule=some_rule), DONT_CARE_INCIDENT_ID,
                NO_EARLIER_CANDIDATES, a_window,
                thresholds=some_thresholds(), established_onset=None,
                narrator=DONT_CARE_NARRATOR
            )
        ) \
        .then(
            _an_ending_where(
                the_alarm_was_disproven_over((*THE_JUDGED_SIGNALS, THE_RULES_SERIES))
            )
        )


@pytest.mark.unit
def test_an_undated_finding_is_anchored_on_the_minute_the_alarm_fired_in() -> None:
    # What such an investigation works from, since it has to work from
    # something: every window here is anchored on a minute, and the only minute
    # anybody recorded is the one the alarm went off in.
    #
    # Asserted as the alert's own firing minute rather than as "some minute",
    # because the alternative that would also pass a vaguer check is the one
    # worth refusing: an onset invented from the window's first row, which would
    # date the incident from wherever the metrics source happens to reach back to.
    #
    # Announced as where the investigation looked from, and never as an onset:
    # said as one, the page and the postmortem dated the incident from the
    # moment the alarm went off.
    published: list[IncidentEvent] = []
    a_window = a_steady_window()

    Scenario() \
        .given(
            a_window
        ) \
        .when(
            lambda: the_onset_or_an_ending(
                an_alert(stated_onset=None, claim=AlarmClaim.ITS_OWN_FINDING),
                DONT_CARE_INCIDENT_ID, NO_EARLIER_CANDIDATES, a_window,
                thresholds=some_thresholds(), established_onset=None,
                narrator=Narrator(DONT_CARE_INCIDENT_ID, published.append)
            )
        ) \
        .then(
            all_of(
                the_anchor_published_was(published, to_iso(the_minute(AN_ALERT_TIME))),
                nothing_was_published_as_the_start(published)
            )
        )


@pytest.mark.unit
def test_a_flat_window_of_too_few_requests_does_not_disprove_the_alarm() -> None:
    # One failed request every ten minutes, on a service where that is a tenth of the
    # minute. An incident would stand no higher, so nothing departing is no evidence
    # that nothing is wrong, and the alarm's minute is where to look from.
    a_window = _a_window_of_few_requests()

    Scenario() \
        .given(
            a_window
        ) \
        .when(
            lambda: the_onset_or_an_ending(
                an_alert(stated_onset=None), DONT_CARE_INCIDENT_ID, NO_EARLIER_CANDIDATES,
                a_window, thresholds=some_thresholds(),
                established_onset=None, narrator=DONT_CARE_NARRATOR
            )
        ) \
        .then(
            _the_onset_established_is(EstablishedOnset(
                minute=the_minute(AN_ALERT_TIME),
                how_known=HowTheMinuteIsKnown.NOTHING_DATES_IT
            ))
        )


@pytest.mark.unit
def test_a_flat_window_of_too_few_requests_still_waits_for_the_alarms_minute() -> None:
    # The minute the alarm fired in may be the one that shows it, so a window short of
    # it is read again though it could not have disproved the alarm as it stands.
    a_window_short_of_the_alarm = _a_window_of_few_requests()[:MINUTES_BEFORE_THE_ALERT]

    Scenario() \
        .given(
            a_window_short_of_the_alarm
        ) \
        .when(
            lambda: a_flat_window_short_of_the_alarms_minute(
                an_alert(stated_onset=None), a_window_short_of_the_alarm, some_thresholds(),
                established_onset=None
            )
        ) \
        .then(
            the_answer_was(expected=True)
        )


@pytest.mark.unit
def test_the_onset_it_found_is_published() -> None:
    # A measurement, and the anchor of every window that follows - so it is
    # stated in the account rather than left to be re-derived from the buckets
    # by whoever reads it.
    a_window = a_window_that_starts_calm()
    published: list[IncidentEvent] = []

    Scenario() \
        .given(
            a_window
        ) \
        .when(
            lambda: the_onset_or_an_ending(
                an_alert(), DONT_CARE_INCIDENT_ID, NO_EARLIER_CANDIDATES, a_window,
                thresholds=some_thresholds(), established_onset=None,
                narrator=Narrator(DONT_CARE_INCIDENT_ID, published.append)
            )
        ) \
        .then(
            the_onset_published_was(published, the_onset_of(a_window))
        )


@pytest.mark.unit
def test_a_first_round_carries_the_onset_it_measured_and_how_it_knows() -> None:
    # What a later round is handed, so both halves travel: the minute, and how it
    # was established - the model is told a different thing in each grade.
    a_window = a_window_that_starts_calm()

    Scenario() \
        .given(
            a_window
        ) \
        .when(
            lambda: the_onset_or_an_ending(
                an_alert(), DONT_CARE_INCIDENT_ID, NO_EARLIER_CANDIDATES, a_window,
                thresholds=some_thresholds(), established_onset=None,
                narrator=DONT_CARE_NARRATOR
            )
        ) \
        .then(
            _the_onset_established_is(EstablishedOnset(
                minute=parse_iso(the_onset_of(a_window)), how_known=HowTheMinuteIsKnown.MEASURED
            ))
        )


@pytest.mark.unit
def test_an_incident_that_fills_its_window_is_dated_and_said_to_be_by_the_rules_line() -> None:
    # Broken in every minute read, with nothing calm to depart from. The alarm was
    # called false; the grade is what keeps the model from being told that the
    # minute departs from a baseline the window does not hold.
    a_window = a_steady_window(PAST_ITS_LINE)

    Scenario() \
        .given(
            a_window
        ) \
        .when(
            lambda: the_onset_or_an_ending(
                an_alert(stated_onset=None), DONT_CARE_INCIDENT_ID, NO_EARLIER_CANDIDATES,
                a_window, thresholds=some_thresholds(),
                established_onset=None, narrator=DONT_CARE_NARRATOR
            )
        ) \
        .then(
            _the_onset_established_is(EstablishedOnset(
                minute=a_window[0].bucket_id,
                how_known=HowTheMinuteIsKnown.MEASURED_BY_THE_RULES_LINE
            ))
        )


@pytest.mark.unit
@pytest.mark.parametrize(("calm", "low_for_a_minute", "at_the_alarm", "worse_when"), [
    pytest.param([0.46, 0.48], 0.30, 0.95, "above", id="a CPU that doubled, restarted once before"),
    pytest.param([0.92, 0.92], 0.92, 0.70, "below", id="a confidence that fell less than its bar")
])
def test_an_alarm_whose_rule_passed_its_line_after_a_calm_is_not_called_false(
    calm: list[float], low_for_a_minute: float, at_the_alarm: float, worse_when: WorseWhen
) -> None:
    # Measured, and not by the rule's line: the model is told of that one that the minutes
    # it was read in are the incident, and here most of them are the calm before it.
    calm_minutes, minutes_past_the_line = 120, 60
    readings = calm * (calm_minutes // 2) + [at_the_alarm] * minutes_past_the_line
    readings[calm_minutes // 2] = low_for_a_minute
    a_window = a_window_of(
        [CALM_ERROR_RATE] * len(readings),
        rule_readings=[RuleReading(value=value, worse_when=worse_when,
                                   line=RuleLine(at=0.80, fires_on_it=False))
                       for value in readings]
    )

    Scenario() \
        .given(
            alert := an_alert(started_at=a_window[-1].bucket_id, rule=SOME_RULE)
        ) \
        .when(
            lambda: the_onset_or_an_ending(
                alert, DONT_CARE_INCIDENT_ID, NO_EARLIER_CANDIDATES, a_window,
                thresholds=some_thresholds(), established_onset=None,
                narrator=DONT_CARE_NARRATOR
            )
        ) \
        .then(
            _the_onset_established_is(EstablishedOnset(
                minute=a_window[calm_minutes].bucket_id,
                how_known=HowTheMinuteIsKnown.MEASURED
            ))
        )


@pytest.mark.unit
@pytest.mark.parametrize(("alert", "established"), [
    pytest.param(an_alert(stated_onset=A_STATED_ONSET),
                 EstablishedOnset(minute=the_second(A_STATED_ONSET),
                                  how_known=HowTheMinuteIsKnown.STATED_BY_THE_ALERT),
                 id="an alert that says when it began"),
    pytest.param(an_alert(claim=AlarmClaim.ITS_OWN_FINDING),
                 EstablishedOnset(minute=the_minute(AN_ALERT_TIME),
                                  how_known=HowTheMinuteIsKnown.NOTHING_DATES_IT),
                 id="a finding of its own, undated")
])
def test_the_rules_line_never_dates_what_the_alert_knows_better(
    alert: Alert, established: EstablishedOnset
) -> None:
    # A check's series passes its line when the check notices, which can be a week
    # after what it found began.
    a_window = a_steady_window(PAST_ITS_LINE)

    Scenario() \
        .given(
            a_window
        ) \
        .when(
            lambda: the_onset_or_an_ending(
                alert, DONT_CARE_INCIDENT_ID, NO_EARLIER_CANDIDATES, a_window,
                thresholds=some_thresholds(), established_onset=None,
                narrator=DONT_CARE_NARRATOR
            )
        ) \
        .then(
            _the_onset_established_is(established)
        )


@pytest.mark.unit
@pytest.mark.parametrize(("alert", "calm_reading", "slow_reading"), [
    pytest.param(an_alert(started_at=AT_THE_SLOW_WINDOWS_END), None, None,
                 id="an alert naming no rule"),
    pytest.param(an_alert(started_at=AT_THE_SLOW_WINDOWS_END, rule=SOME_RULE),
                 FAR_UNDER_ITS_LINE, PAST_ITS_LINE, id="ahead of the rule's line")
])
def test_an_alarm_hours_into_its_incident_is_dated_from_where_the_level_was_left(
    alert: Alert, calm_reading: RuleReading | None, slow_reading: RuleReading | None
) -> None:
    # Nothing departs in a window that holds more of the incident than of the calm, so
    # the alarm was closed as false with the start of it still in view.
    a_window = _a_window_slow_for_its_last_hours(calm_reading, slow_reading)

    Scenario() \
        .given(
            a_window
        ) \
        .when(
            lambda: the_onset_or_an_ending(
                alert, DONT_CARE_INCIDENT_ID, NO_EARLIER_CANDIDATES, a_window,
                thresholds=some_thresholds(), established_onset=None,
                narrator=DONT_CARE_NARRATOR
            )
        ) \
        .then(
            _the_onset_established_is(EstablishedOnset(
                minute=a_window[CALM_MINUTES_BEFORE_THE_SLOWDOWN].bucket_id,
                how_known=HowTheMinuteIsKnown.MEASURED
            ))
        )


@pytest.mark.unit
@pytest.mark.parametrize(("alert", "established"), [
    pytest.param(an_alert(started_at=AT_THE_SLOW_WINDOWS_END, stated_onset=A_STATED_ONSET),
                 EstablishedOnset(minute=the_second(A_STATED_ONSET),
                                  how_known=HowTheMinuteIsKnown.STATED_BY_THE_ALERT),
                 id="an alert that says when it began"),
    pytest.param(an_alert(started_at=AT_THE_SLOW_WINDOWS_END, claim=AlarmClaim.ITS_OWN_FINDING),
                 EstablishedOnset(minute=the_minute(AT_THE_SLOW_WINDOWS_END),
                                  how_known=HowTheMinuteIsKnown.NOTHING_DATES_IT),
                 id="a finding of its own"),
    pytest.param(an_alert(started_at=AT_THE_SLOW_WINDOWS_END, rule=SOME_RULE),
                 EstablishedOnset(minute=the_minute(AT_THE_SLOW_WINDOWS_END),
                                  how_known=HowTheMinuteIsKnown.NOTHING_DATES_IT),
                 id="a rule whose series was not read")
])
def test_a_level_left_hours_ago_dates_only_an_alarm_it_answers_for(
    alert: Alert, established: EstablishedOnset
) -> None:
    # A series that moved hours ago says nothing of a check's own finding, nor of a
    # rule whose own series nobody read - and an alert that dates itself knows better.
    a_window = _a_window_slow_for_its_last_hours()

    Scenario() \
        .given(
            a_window
        ) \
        .when(
            lambda: the_onset_or_an_ending(
                alert, DONT_CARE_INCIDENT_ID, NO_EARLIER_CANDIDATES, a_window,
                thresholds=some_thresholds(), established_onset=None,
                narrator=DONT_CARE_NARRATOR
            )
        ) \
        .then(
            _the_onset_established_is(established)
        )


@pytest.mark.unit
def test_a_departure_dates_the_incident_ahead_of_the_rules_line() -> None:
    # The line is the measure for a window no series departs in. Passed later than
    # the departure, or read in no calm minute, it is the worse of the two.
    a_window = a_window_of([CALM_ERROR_RATE] * CALM_MINUTES + [0.09, 0.18],
                           rule_readings=[PAST_ITS_LINE] * (CALM_MINUTES + 2))

    Scenario() \
        .given(
            a_window
        ) \
        .when(
            lambda: the_onset_or_an_ending(
                an_alert(), DONT_CARE_INCIDENT_ID, NO_EARLIER_CANDIDATES, a_window,
                thresholds=some_thresholds(), established_onset=None,
                narrator=DONT_CARE_NARRATOR
            )
        ) \
        .then(
            _the_onset_established_is(EstablishedOnset(
                minute=parse_iso(the_onset_of(a_window)), how_known=HowTheMinuteIsKnown.MEASURED
            ))
        )


@pytest.mark.unit
@pytest.mark.parametrize("established_before", [
    HowTheMinuteIsKnown.MEASURED, HowTheMinuteIsKnown.MEASURED_BY_THE_RULES_LINE,
    HowTheMinuteIsKnown.STATED_BY_THE_ALERT, HowTheMinuteIsKnown.NOTHING_DATES_IT
])
def test_a_minute_an_earlier_round_established_stands_whatever_this_window_shows(
    established_before: HowTheMinuteIsKnown
) -> None:
    # An incident has one beginning. Metrics that answered and dated nothing have said
    # so, and what a later window holds is what Argus's own action left behind.
    published: list[IncidentEvent] = []
    established = EstablishedOnset(minute=the_minute(AN_ALERT_TIME),
                                   how_known=established_before)

    Scenario() \
        .given(a_window := a_window_that_starts_calm()) \
        .when(
            lambda: the_onset_or_an_ending(
                an_alert(), DONT_CARE_INCIDENT_ID, NO_EARLIER_CANDIDATES, a_window,
                thresholds=some_thresholds(), established_onset=established,
                narrator=Narrator(DONT_CARE_INCIDENT_ID, published.append)
            )
        ) \
        .then(all_of(
            _the_onset_established_is(established),
            _nothing_was_published(published)
        ))


@pytest.mark.unit
@pytest.mark.parametrize("minutes_before_the_alarm", [2, 0],
                         ids=["departs-before-the-alarm", "departs-in-the-alarms-minute"])
def test_an_alarms_minute_standing_in_for_metrics_nobody_read_gives_way_to_one_measured(
    minutes_before_the_alarm: int
) -> None:
    # No read of the metrics was answered in the round before, so the alarm's minute
    # dates nothing: it is where that round had to look from.
    published: list[IncidentEvent] = []
    a_window = a_window_of(
        [CALM_ERROR_RATE] * (MINUTES_BEFORE_THE_ALERT - minutes_before_the_alarm) + [0.09] * 3
    )

    Scenario() \
        .given(
            standing_in := EstablishedOnset(
                minute=the_minute(AN_ALERT_TIME),
                how_known=HowTheMinuteIsKnown.THE_METRICS_WENT_UNREAD)
        ) \
        .when(
            lambda: the_onset_or_an_ending(
                an_alert(), DONT_CARE_INCIDENT_ID, NO_EARLIER_CANDIDATES, a_window,
                thresholds=some_thresholds(), established_onset=standing_in,
                narrator=Narrator(DONT_CARE_INCIDENT_ID, published.append)
            )
        ) \
        .then(all_of(
            _the_onset_established_is(EstablishedOnset(
                minute=parse_iso(the_onset_of(a_window)), how_known=HowTheMinuteIsKnown.MEASURED
            )),
            the_onset_published_was(published, the_onset_of(a_window))
        ))


@pytest.mark.unit
@pytest.mark.parametrize("a_window", [
    pytest.param(a_window_of([CALM_ERROR_RATE] * (MINUTES_BEFORE_THE_ALERT + 3) + [0.09] * 6),
                 id="departs-after-the-alarm"),
    pytest.param(a_steady_window(), id="departs-nowhere"),
    pytest.param([], id="no-minutes"),
    pytest.param(None, id="unread-again")
])
def test_an_alarms_minute_standing_in_stands_where_nothing_departed_by_it(
    a_window: list[MetricBucket] | None
) -> None:
    # Argus acts only after the alarm, so what departs after it can be what an action
    # left behind, and is not when the incident began.
    published: list[IncidentEvent] = []
    standing_in = EstablishedOnset(minute=the_minute(AN_ALERT_TIME),
                                   how_known=HowTheMinuteIsKnown.THE_METRICS_WENT_UNREAD)

    Scenario() \
        .given(standing_in) \
        .when(
            lambda: the_onset_or_an_ending(
                an_alert(), DONT_CARE_INCIDENT_ID, NO_EARLIER_CANDIDATES, a_window,
                thresholds=some_thresholds(), established_onset=standing_in,
                narrator=Narrator(DONT_CARE_INCIDENT_ID, published.append)
            )
        ) \
        .then(all_of(
            _the_onset_established_is(standing_in),
            _nothing_was_published(published)
        ))


@pytest.mark.unit
def test_an_alarms_minute_says_whether_the_metrics_dated_nothing_or_went_unread() -> None:
    # Only the second may give way in a later round, so the two are not one grade.
    Scenario() \
        .given(unread := None) \
        .when(
            lambda: the_onset_or_an_ending(
                an_alert(), DONT_CARE_INCIDENT_ID, NO_EARLIER_CANDIDATES, unread,
                thresholds=some_thresholds(), established_onset=None,
                narrator=DONT_CARE_NARRATOR
            )
        ) \
        .then(
            _the_onset_established_is(EstablishedOnset(
                minute=the_minute(AN_ALERT_TIME),
                how_known=HowTheMinuteIsKnown.THE_METRICS_WENT_UNREAD
            ))
        )


def _nothing_was_published(published: list[IncidentEvent]) -> Assertion[TheOnset | Findings]:
    def assertion(dont_care_onset: TheOnset | Findings) -> bool:
        if published:
            raise AssertionError(f"Expected nothing to be published, got {published}.")

        return True

    return assertion


@pytest.mark.unit
@pytest.mark.parametrize(("the_minute", "how_known", "opens_inside_it"), [
    pytest.param(0, HowTheMinuteIsKnown.MEASURED_BY_THE_RULES_LINE, True,
                 id="past the line from its first minute"),
    pytest.param(2, HowTheMinuteIsKnown.MEASURED_BY_THE_RULES_LINE, False,
                 id="past the line from its third"),
    pytest.param(0, HowTheMinuteIsKnown.STATED_BY_THE_ALERT, False,
                 id="an onset the alert stated"),
    pytest.param(0, HowTheMinuteIsKnown.NOTHING_DATES_IT, False, id="an onset nothing dates")
])
def test_a_window_past_its_line_opens_inside_the_incident_only_where_the_line_dated_it(
    the_minute: int, how_known: HowTheMinuteIsKnown, *, opens_inside_it: bool
) -> None:
    # What the model is told of it is that the minute is a lower bound - untrue of
    # one the alert stated, which is when the incident began.
    a_window = a_steady_window(PAST_ITS_LINE)

    Scenario() \
        .given(
            established := EstablishedOnset(minute=a_window[the_minute].bucket_id,
                                            how_known=how_known)
        ) \
        .when(
            lambda: the_window_opens_inside_the_incident(
                established, a_window, some_thresholds()
            )
        ) \
        .then(
            the_answer_was(expected=opens_inside_it)
        )


@pytest.mark.unit
def test_a_window_the_rules_line_dates_is_not_waited_on_for_the_alarms_minute() -> None:
    # Only a window that would call the alarm false waits for the minute it fired
    # in, and this one dates the incident without it.
    a_window_short_of_the_alarm = a_window_of(
        [CALM_ERROR_RATE] * MINUTES_BEFORE_THE_ALERT,
        rule_readings=[PAST_ITS_LINE] * MINUTES_BEFORE_THE_ALERT
    )

    Scenario() \
        .given(
            a_window_short_of_the_alarm
        ) \
        .when(
            lambda: a_flat_window_short_of_the_alarms_minute(
                an_alert(), a_window_short_of_the_alarm, some_thresholds(),
                established_onset=None
            )
        ) \
        .then(
            the_answer_was(expected=False)
        )


@pytest.mark.unit
def test_a_disproven_alarm_numbers_its_candidate_on_and_says_none_was_formed() -> None:
    # The round still carries a candidate naming no cause, numbered on from the
    # rounds before - and does not say it formed one. A candidate is an
    # explanation of a fault, and this round found there was none: the walk
    # records no candidate here, and one said in the chat and on the timeline
    # was a candidate every other account said was never formed.
    published: list[IncidentEvent] = []
    a_window = a_steady_window()
    some_earlier_candidates = 2

    Scenario() \
        .given(
            a_window
        ) \
        .when(
            lambda: the_onset_or_an_ending(
                an_alert(stated_onset=None), DONT_CARE_INCIDENT_ID, some_earlier_candidates,
                a_window, thresholds=some_thresholds(),
                established_onset=None,
                narrator=Narrator(DONT_CARE_INCIDENT_ID, published.append)
            )
        ) \
        .then(
            all_of(
                _an_ending_where(the_alarm_was_disproven_over(THE_JUDGED_SIGNALS)),
                _an_ending_where(the_candidates_are_numbered(some_earlier_candidates + 1)),
                the_candidates_published_are_numbered(published)
            )
        )


@pytest.mark.unit
@pytest.mark.parametrize(("a_window", "the_candidate_says"), [
    pytest.param([], NO_MINUTES_WERE_READ, id="no-minutes"),
    pytest.param(a_steady_window(), NO_MINUTE_DEPARTED, id="minutes-with-no-departure")
])
def test_an_undated_ending_says_whether_it_had_minutes_to_judge(
    a_window: list[MetricBucket],
    the_candidate_says: str
) -> None:
    # Nothing dates the incident and the alert never said when it fired, so the
    # round ends where it began. Why it ended is the one thing its candidate
    # tells a person, and the two reasons send them different ways: a read that
    # answered with no minutes says the metrics are the thing to look at, and
    # minutes that held no departure say the service looked well while a rule
    # no window can contradict went off.
    Scenario() \
        .given(
            a_window
        ) \
        .when(
            lambda: the_onset_or_an_ending(
                an_alert(started_at=None, claim=AlarmClaim.ITS_OWN_FINDING),
                DONT_CARE_INCIDENT_ID, NO_EARLIER_CANDIDATES, a_window,
                thresholds=some_thresholds(),
                established_onset=None, narrator=DONT_CARE_NARRATOR
            )
        ) \
        .then(
            _an_ending_where(the_only_candidate_says(the_candidate_says))
        )


def _a_window_of_few_requests() -> list[MetricBucket]:
    """An hour of a service that answers ten requests a minute and fails one of them
    every ten minutes, past the minute the alert fired in."""
    a_few_requests = 10

    return [
        bucket.model_copy(update={"request_volume": a_few_requests})
        for bucket in a_window_of(([0.0] * 9 + [1 / a_few_requests]) * 6)
    ]


def _a_window_slow_for_its_last_hours(calm_reading: RuleReading | None = None,
                                      slow_reading: RuleReading | None = None
                                      ) -> list[MetricBucket]:
    """A calm hour and then four of a p95 half again as high, with the rule's series
    at the one reading and then the other."""
    a_window = a_window_of(
        [CALM_ERROR_RATE] * (CALM_MINUTES_BEFORE_THE_SLOWDOWN + MINUTES_SLOW),
        rule_readings=[calm_reading] * CALM_MINUTES_BEFORE_THE_SLOWDOWN
        + [slow_reading] * MINUTES_SLOW
    )

    return [
        bucket if minute < CALM_MINUTES_BEFORE_THE_SLOWDOWN
        else bucket.model_copy(update={"p95_ms": SOME_SLOW_P95_MS})
        for minute, bucket in enumerate(a_window)
    ]


def _an_ending_where(expected: Assertion[Findings]) -> Assertion[TheOnset | Findings]:
    """That the judgement ended the investigation, and what the ending says.

    Asked of the findings only once it is known there are some: a judgement that
    found an onset instead fails here with what it found, rather than inside an
    assertion about findings it does not have.
    """
    def assertion(the_onset: TheOnset | Findings) -> bool:
        if not isinstance(the_onset, Findings):
            raise AssertionError(
                f"Expected the judgement to end the investigation, and it found the "
                f"onset [{the_onset.established!r}] instead."
            )

        return expected(the_onset)

    return assertion


def _the_onset_established_is(expected: EstablishedOnset) -> Assertion[TheOnset | Findings]:
    """The minute and grade the judgement established - `TheOnset.established`."""
    def assertion(the_onset: TheOnset | Findings) -> bool:
        if isinstance(the_onset, Findings):
            raise AssertionError(
                f"Expected the round to establish the onset [{expected!r}], and it "
                f"ended instead, with the findings [{the_onset!r}]."
            )

        if the_onset.established != expected:
            raise AssertionError(
                f"Expected the round to establish the onset [{expected!r}], and it "
                f"established [{the_onset.established!r}]."
            )

        return True

    return assertion

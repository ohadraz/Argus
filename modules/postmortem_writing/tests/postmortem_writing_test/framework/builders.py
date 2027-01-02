"""One incident, the sources that describe it, and what measuring it produced.

Every test that drives the agent needs six sources answering before it reaches
anything it is actually about, and every test downstream of the measuring needs
a `Measurements` before it reaches anything it is about. Spelled out per file,
those arrangements get copied and drift: two files disagree about how long the
incident ran, and a reader cannot tell whether the difference is the point.

So the incident is fixed here, and each builder is written to be asked for the
one thing its test cares about. What a test does not name, it does not care
about - which is what makes the thing it does name visible.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping, Sequence
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any, NamedTuple, TypedDict, Unpack

from agent_runtime import (
    FLAGS_FIELD,
    FlaggedClaim,
    LLMClient,
    ToolCall,
    ToolDefinition,
    Transcript,
    Turn,
)
from anomaly import AnomalyThresholds
from argus_testkit import Kept
from conversation_contract import Meaning, ThreadMessage, Weighing
from core import parse_iso, the_minute, to_iso
from core.models import Alert, IncidentStatus, RecordedReference, a_chat_message
from evidence_contract import (
    AlertRuleStanding,
    ChangeEvent,
    ChangeKind,
    DatedEntry,
    Measure,
    MetricBucket,
    RuleReading,
    SeriesQuery,
    ServiceUnderRule,
    Unit,
    Window,
    WorseWhen,
)
from fix_contract import CodeUse, FileAsItRan, FixOutcome, OpenedPullRequest
from grounded_writing import Flagging
from incident_cost import (
    MoneySources,
    PayBand,
    PayBands,
    Rates,
    RateTable,
    Revenue,
)
from incident_events import AlertAcknowledged, FixAttempted, IncidentEvent, StatusChanged
from investigation_contract import ChannelReading, Hypothesis
from mitigation_contract import ActionProgress, TakenAction, Verdict
from postmortem_contract import IncidentSnapshot, PostmortemDocument, TimelineEntry
from postmortem_writing import (
    ActionRecord,
    CandidateRecord,
    DeploymentChangesRecord,
    EngagedResponder,
    IncidentEvidence,
    ResolutionRecord,
    write_postmortem,
)
from postmortem_writing.answer import (
    ACTION_ITEMS_FIELD,
    ASSUMPTIONS_FIELD,
    CAUSAL_CHAIN_FIELD,
    CAUSE_IN_PLAIN_WORDS_FIELD,
    CAUSE_RESTS_ON_AN_UNRUN_READING_FIELD,
    CITES_FIELD,
    CONTRIBUTING_FACTORS_FIELD,
    EFFECT_FIELD,
    GOT_LUCKY_FIELD,
    LEAD_EFFECTS_FIELD,
    LEAD_FIELD,
    LESSONS_FIELD,
    REACHES_A_CAUSE_FIELD,
    ROOT_CAUSE_FIELD,
    STEP_FIELD,
    STILL_AT_RISK_FIELD,
    SYMPTOM_FIELD,
    WENT_WELL_FIELD,
    WENT_WRONG_FIELD,
    SubmittedPostmortem,
)
from postmortem_writing.estimate import (
    DemandLevels,
    ErrorRates,
    LatencyLevels,
    RuleSeriesLevels,
    RuleSeriesSpan,
)
from postmortem_writing.measuring import Measurements, PagingRule, WatchedSeries
from postmortem_writing.sources import (
    AlertRule,
    Engagement,
    EngagementAnswer,
    Metrics,
    Sources,
)

from postmortem_writing_test.framework.sections import a_timed_entry

# The chat platform's name, as its adapter gives it - what a reader is
# told a report came from, and what its references are filed under.
THE_CHAT_PLATFORM = "Slack"

# One incident, dated from its onset. The alert is late by ten minutes, which
# is the ordinary case rather than an edge one: a rule needs a few minutes of
# bad traffic to trip, and those minutes are the ones a baseline must not
# swallow.
ONSET = datetime(2026, 9, 2, 12, 0, tzinfo=UTC)
STARTED_AT = ONSET + timedelta(minutes=10)
ENDED_AT = ONSET + timedelta(minutes=30)
DONT_CARE_LOG_LINE = f"{to_iso(ONSET - timedelta(hours=1))} dont care"

# When the service came back, which is not when the walk closed the incident.
# Twenty minutes of the half hour Argus held this one were healthy: the
# mitigation landed, the metrics recovered, and the verification wait, the
# code-fix attempt and the write-up all ran afterwards. Measuring across them
# is what made a rise in errors come back negative.
RECOVERED_AT = ONSET + timedelta(minutes=10)

# What Mitigation recorded the recovery at, deliberately not what the series
# here would be read to say. The two have to differ or a test cannot tell which
# of them an answer came from - and telling them apart is the whole point, since
# the recorded minute was measured on the window the wait was polling and this
# window is bounded by the incident's close.
RECORDED_RECOVERY_AT = ONSET + timedelta(minutes=6)


# The two clocks, kept apart on purpose. The first is how long the service was
# broken and is what every impact figure is measured over; the second is how
# long Argus held the incident, and measures the responder rather than the
# fault.
TIME_TO_CLOSE_IN_HOURS = 0.5

# Where these cases draw the algorithm's lines - the same numbers the
# environment carries by default, stated here because a builder reading them
# from the configuration the code reads would agree with itself whatever
# either said.
THRESHOLDS = AnomalyThresholds(
    deviations_from_baseline=3.0,
    persistence_minutes=2,
    recovery_fraction_of_the_rise=0.8
)


DONT_CARE_INCIDENT_ID = "e1e1e1e1-0000-4000-8000-000000000001"
DONT_CARE_HOURLY_REVENUE = 4_800
DONT_CARE_REVENUE_DURING_THE_INCIDENT = Decimal("100.00")
DONT_CARE_ENGAGED_MINUTES = 25
DONT_CARE_RESPONDERS = 2
DONT_CARE_WORKING_YEAR = 2080.0
DONT_CARE_REPORTING_LAG_MINUTES = 0
DONT_CARE_EVALUATION_INTERVAL = timedelta(minutes=1)
DONT_CARE_RATE_DATE = date(2026, 9, 2)
DONT_CARE_BASELINE_ERROR_RATE = 0.02
DONT_CARE_ERROR_RATE_DURING_THE_INCIDENT = 0.30

# Derived from the two instants rather than stated beside them. Written as its
# own number this said half an hour while the same builder's onset and
# recovery were ten minutes apart - a duration disagreeing with its own
# endpoints, which is the defect these measurements were corrected for, put
# back in the fixture that tests the correction.
DONT_CARE_DURATION_IN_HOURS = (RECOVERED_AT - ONSET) / timedelta(hours=1)
DONT_CARE_BASELINE_REVENUE = Decimal("4800")
DONT_CARE_LOSS = Decimal("500")

AN_HOUR = timedelta(hours=1)

SOME_CURRENCY = "usd"
SOME_OTHER_CURRENCY = "eur"
SOME_UNPRICED_CURRENCY = "kuki"

DONT_CARE_TABLE = RateTable(base=SOME_CURRENCY, on=DONT_CARE_RATE_DATE, per_unit={})

# An incident Argus handled alone. A real value rather than a `None` default,
# so a test passing `None` is saying "nobody could read this" and gets exactly
# that - which a `None`-means-default cannot express, and which is the one
# distinction these tests are about.
NOBODY_RESPONDED = EngagementAnswer(minutes=0, responders=0)

# How long after a moment is written on the incident's record the account says
# it. The two are written one after the other, so they never share an instant -
# and a case reading the one where it should read the other can be told.
UNTIL_ITS_LINE_IS_SAID = timedelta(milliseconds=5)


def an_alert(service: str = "io-shop",
             alert_name: str = "HighErrorRate",
             rule: str | None = None,
             summary: str | None = None,
             started_at: datetime | None = None,
             stated_onset: datetime | None = None) -> Alert:
    """The alert an incident was opened on - naming no rule, saying nothing it
    found and dating nothing, unless a test says so."""
    return Alert(service=service,
                 alert_name=alert_name,
                 rule=rule,
                 summary=summary,
                 started_at=started_at,
                 stated_onset=stated_onset)


def an_incident_snapshot(alert: Alert | None = None,
                         status: IncidentStatus = IncidentStatus.ACKNOWLEDGED,
                         created_at: datetime = STARTED_AT,
                         ended_at: datetime | None = None,
                         account: list[IncidentEvent] | None = None,
                         candidates: list[Hypothesis] | None = None,
                         actions: list[TakenAction] | None = None,
                         leads: list[ThreadMessage] | None = None,
                         chat_thread: RecordedReference | None = None) -> IncidentSnapshot:
    """One incident as its record is read, still being worked - just opened,
    with nothing on the record but its own row, unless a test says what else is."""
    return IncidentSnapshot(
        alert=alert if alert is not None else an_alert(),
        status=status,
        created_at=created_at,
        ended_at=ended_at,
        account=account if account is not None else [],
        candidates=candidates if candidates is not None else [],
        actions=actions if actions is not None else [],
        leads=leads if leads is not None else [],
        chat_thread=chat_thread
    )


def an_ended_incident(alert: Alert | None = None,
                      status: IncidentStatus = IncidentStatus.RESOLVED,
                      created_at: datetime = STARTED_AT,
                      ended_at: datetime = ENDED_AT,
                      account: list[IncidentEvent] | None = None,
                      candidates: list[Hypothesis] | None = None,
                      actions: list[TakenAction] | None = None,
                      leads: list[ThreadMessage] | None = None,
                      chat_thread: RecordedReference | None = None,
                      *, followed_by: Sequence[IncidentEvent] = ()) -> IncidentSnapshot:
    """One incident as its record is read, ended as `status` - resolved, unless
    a test says otherwise.

    Its account opens on the alert and closes on the move that ended it, unless
    a test gives the whole of it: the document is written from the account, and
    an incident whose story says nothing is one it has nothing to read.
    `followed_by` is what the account says after that, for a test that is about
    one event and not about where it fell among the others.
    """
    opened_on = alert if alert is not None else an_alert()
    told = account if account is not None else [
        AlertAcknowledged(incident_id=DONT_CARE_INCIDENT_ID,
                          alert=opened_on,
                          at=created_at + UNTIL_ITS_LINE_IS_SAID),
        StatusChanged(incident_id=DONT_CARE_INCIDENT_ID,
                      to_status=status,
                      at=ended_at + UNTIL_ITS_LINE_IS_SAID,
                      reported=None)
    ]

    return an_incident_snapshot(alert=opened_on,
                                status=status,
                                created_at=created_at,
                                ended_at=ended_at,
                                account=[*told, *followed_by],
                                candidates=candidates,
                                actions=actions,
                                leads=leads,
                                chat_thread=chat_thread)


def an_evidence_bundle(started_at: datetime = STARTED_AT,
                       ended_at: datetime = ENDED_AT,
                       onset_at: datetime | None = ONSET,
                       recorded_recovery_at: datetime | None = None,
                       resolution: ResolutionRecord | None = None,
                       *, people_wrote: bool = False,
                       alert_title: str = "dont care",
                       timeline: list[TimelineEntry] | None = None,
                       candidates: list[CandidateRecord] | None = None,
                       actions: list[ActionRecord] | None = None,
                       log_lines: list[str] | None = None,
                       changes: list[ChangeEvent] | None = None,
                       deployment_changes: list[DeploymentChangesRecord] | None = None,
                       fix_explanation: str | None = None,
                       code_reading: FixAttempted | None = None,
                       pull_request: OpenedPullRequest | None = None,
                       recommended_action: str | None = None,
                       rule: str | None = None,
                       leads: list[ThreadMessage] | None = None,
                       watched_and_never_recovered: bool = False,
                       alerted_at: datetime | None = None,
                       log_reading_ended: datetime | None = None,
                       logs_narrowed_to: list[str] | None = None,
                       escalated: bool = False,
                       onset_stated_by_the_alert: datetime | None = None,
                       disproven: bool = False,
                       service: str = "io-shop",
                       deploys_reading: ChannelReading = ChannelReading.NOT_ASKED,
                       flags_reading: ChannelReading = ChannelReading.NOT_ASKED
                       ) -> IncidentEvidence:
    """The incident as the Orchestrator hands it over.

    An onset by default, because an incident with one is the ordinary case and
    the only one that can be costed. The tests about its absence say so.

    No pull request by default, because most incidents end without one - a flag
    reverted is the whole fix as often as not, and a bundle that always carried
    a proposal would make the exception look like the rule.

    No reading of the code by default. `fix_explanation` is one Code-Fix said that
    in, for a test about its words alone; `code_reading` is one given whole.

    Nothing recommended by default either, and for the stronger version of that
    reason: a recommendation means Argus reached the end of an incident without
    acting on it, which is the exception the whole of `RECOMMENDED` exists for.
    A bundle carrying one as standard would have every test written against an
    incident that is not over.

    No rule by default: an incident paged by nothing that names one is read for
    the five fixed series alone, which is every bundle written before a rule's
    own series could be read.

    Nobody wrote in the thread by default, which is most incidents - and the
    one whose request must not change because the field exists. No change was
    read by default either: a change is evidence of a cause, and a bundle
    carrying one as standard would hand every test a trigger.

    Not disproven by default: an alarm the window contradicts is the
    exception, and a bundle closed as one would measure no incident at all.

    Neither the deploys nor the flags asked for by default, as the record
    says of a channel it holds nothing about - a test about a reading says
    what came of it.

    One log line by default, logged an hour before the onset: inside no stretch a
    test asks about. A line is given as it is said, with its time first.

    No read of the logs narrowed to a text by default: every read whole, which
    is every incident written before a read could be narrowed.
    """
    return IncidentEvidence(
        incident_id=DONT_CARE_INCIDENT_ID,
        started_at=started_at,
        ended_at=ended_at,
        onset_at=onset_at,
        recorded_recovery_at=recorded_recovery_at,
        resolution=resolution,
        people_wrote=people_wrote,
        alert_title=alert_title,
        timeline=timeline if timeline is not None else [a_timeline_entry("dont care")],
        candidates=candidates if candidates is not None else [a_candidate("dont care")],
        actions=actions if actions is not None else [an_action("dont care")],
        log_entries=a_log_of(*(log_lines if log_lines is not None else [DONT_CARE_LOG_LINE])),
        changes=changes if changes is not None else [],
        deployment_changes=deployment_changes if deployment_changes is not None else [],
        code_reading=(a_code_reading(fix_explanation) if fix_explanation is not None
                      else code_reading),
        pull_request=pull_request,
        recommended_action=recommended_action,
        rule=rule,
        leads=leads if leads is not None else [],
        watched_and_never_recovered=watched_and_never_recovered,
        # When the alert says it fired - when the incident opened, unless a
        # test says the two differ.
        alerted_at=alerted_at if alerted_at is not None else started_at,
        log_reading_ended=log_reading_ended,
        logs_narrowed_to=logs_narrowed_to if logs_narrowed_to is not None else [],
        escalated=escalated,
        onset_stated_by_the_alert=onset_stated_by_the_alert,
        disproven=disproven,
        service=service,
        deploys_reading=deploys_reading,
        flags_reading=flags_reading,
        logs_reading=ChannelReading.NOT_ASKED,
        # What no case asks this builder for: one about any of these sets it on the
        # bundle it gets back.
        anchored_at=None,
        first_told=None,
        disproof_lacked_the_memory=None,
        alert_finding=None,
        changes_the_walk_alone_read=[],
        change_reading_ended=None,
        whose_service_failed=None,
        refusals=[]
    )


def a_code_reading(explanation: str = "dont care",
                   *, outcome: FixOutcome = FixOutcome.NOT_WARRANTED,
                   branch_read: str | None = None,
                   holds_what_ran: bool | None = None,
                   as_it_ran: list[FileAsItRan] | None = None,
                   uses_outside: list[CodeUse] | None = None,
                   unproposed: bool = False,
                   branch_written: str | None = None) -> FixAttempted:
    """Code-Fix's reading of the code, as its event recorded it - one that found
    nothing to change, unless a test says what came of it, on a branch nobody
    established, unless a test names it, naming no file and no use."""
    return FixAttempted(incident_id=DONT_CARE_INCIDENT_ID,
                        outcome=outcome,
                        detail="dont care",
                        explanation=explanation,
                        branch_read=branch_read,
                        holds_what_ran=holds_what_ran,
                        as_it_ran=as_it_ran if as_it_ran is not None else [],
                        uses_outside=uses_outside if uses_outside is not None else [],
                        unproposed=unproposed,
                        branch_written=branch_written)


def a_logged_entry(line: str) -> DatedEntry:
    """What a service logged, from the line it is said as: its time, a space, and
    what it said."""
    when, text = line.split(" ", 1)

    return DatedEntry(at=parse_iso(when), text=text)


def a_log_of(*lines: str) -> list[DatedEntry]:
    """What a service logged, each entry from the line it is said as."""
    return [a_logged_entry(line) for line in lines]


def a_timeline_entry(text: str,
                     at: datetime = STARTED_AT,
                     who: str = "dont care",
                     *, outside_the_walk: bool = False,
                     kind: str | None = None,
                     rules_out: str = "") -> TimelineEntry:
    """One line of the narration, as the page said it - the walk's own, unless
    a test says it was written outside the walk; of no kind and ruling nothing
    out, unless a test says what event it was said from and what it found."""
    return a_timed_entry(at=at, who=who, text=text, outside_the_walk=outside_the_walk,
                         kind=kind, rules_out=rules_out)


# When a change that could have caused the onset was made.
A_MINUTE_BEFORE_THE_ONSET = to_iso(ONSET - timedelta(minutes=1))


def a_change(reference: str = "dont care",
             summary: str = "dont care",
             actor: str | None = "dont care",
             occurred_at: str = A_MINUTE_BEFORE_THE_ONSET) -> ChangeEvent:
    """A flag toggled a minute before the onset, as the investigation read it."""
    return ChangeEvent(kind=ChangeKind.FLAG_TOGGLE,
                       occurred_at=parse_iso(occurred_at),
                       reference=reference,
                       summary=summary,
                       actor=actor)


def a_candidate(summary: str,
                subject: str | None = None,
                from_state: str | None = None,
                to_state: str | None = None,
                *, tested: bool = False,
                result: str | None = None,
                confidence: float | None = 0.8,
                failure_mode: str = "feature-flag-toggle",
                faulting_service: str | None = None,
                took_away: str | None = None) -> CandidateRecord:
    """One candidate the investigation ranked - never tried, unless a test
    says what became of it, blaming no other service, unless a test names the
    one it blames, and with no deployment rolled back for it, unless a test
    names the revision that was."""
    return CandidateRecord(summary=summary,
                           failure_mode=failure_mode,
                           confidence=confidence,
                           subject=subject,
                           from_state=from_state,
                           to_state=to_state,
                           tested=tested,
                           result=result,
                           took_away=took_away,
                           faulting_service=faulting_service)


def an_action(action: str,
              verdict: str | None = None,
              standing: str = "still in place",
              *, has_a_way_back: bool = True,
              taken_at: datetime = STARTED_AT + timedelta(minutes=2),
              paused_sync_of: str | None = None,
              may_have_paused_sync_of: str | None = None,
              line: int | None = None,
              left_behind_known: bool = True,
              progress: ActionProgress = ActionProgress.PERFORMED,
              tried_before: list[Verdict] | None = None,
              put_back: bool = False,
              acted_from: datetime | None = None) -> ActionRecord:
    """One action Argus took - with no verdict, unless a test names one, no
    line of the account saying it, unless a test says where it sits, known
    to have left what it says, unless a test says nobody can tell, performed,
    unless a test says how far it got, tried on no earlier incident, unless
    a test says what it came to on each, not put back, unless a test says
    the walk put it back, and dated from the moment it was taken, unless a
    test says its write was sent from an earlier one."""
    return ActionRecord(taken_at=taken_at,
                        acted_from=acted_from if acted_from is not None else taken_at,
                        action=action,
                        has_a_way_back=has_a_way_back,
                        verdict=verdict,
                        standing=standing,
                        paused_sync_of=paused_sync_of,
                        may_have_paused_sync_of=may_have_paused_sync_of,
                        line=line,
                        left_behind_known=left_behind_known,
                        progress=progress,
                        tried_before=tried_before or [],
                        put_back=put_back)


def an_incident_dated_by_its_alert_alone(alerted_at: datetime | None = None) -> IncidentEvidence:
    """An incident whose onset is the alert's own word and nobody else's.

    The check that raised it found the fault on its own schedule, so the page
    draws no lesson on detection - and what is said of the alert against its
    rule's wait is said without one."""
    return an_evidence_bundle(onset_at=ONSET, onset_stated_by_the_alert=ONSET,
                              alerted_at=alerted_at)


def a_resolution(at: datetime,
                 by: str = "dont care",
                 line: int | None = None) -> ResolutionRecord:
    """A person reporting the incident resolved at `at` - with no line of the
    account saying it, unless a test says where it sits."""
    return ResolutionRecord(at=at, by=by, line=line)


def a_lead(words: str,
           weighing: Weighing | None = None,
           ts: str = "1760000100.000200") -> ThreadMessage:
    """Something a person told the incident, understood as information - the
    message named by `ts`, where a test needs two of them."""
    return ThreadMessage(incident_id=DONT_CARE_INCIDENT_ID,
                         message=a_chat_message(THE_CHAT_PLATFORM, "C-some-channel", ts),
                         person_id="U-some-person",
                         text=words,
                         written_at=datetime(2026, 9, 2, 12, 5, tzinfo=UTC),
                         meaning=Meaning.INFORMATION,
                         weighing=weighing)


def a_measured_incident(duration_in_hours: float = DONT_CARE_DURATION_IN_HOURS,
                        back_to_normal_at: datetime | None = RECOVERED_AT,
                        reported_by: str | None = None,
                        time_to_close_in_hours: float = TIME_TO_CLOSE_IN_HOURS,
                        error_rates: ErrorRates | None = None,
                        loss: Decimal | None = DONT_CARE_LOSS,
                        baseline_revenue: Decimal | None = DONT_CARE_BASELINE_REVENUE,
                        converted: list[str] | None = None,
                        rates: RateTable | None = DONT_CARE_TABLE,
                        left_out: list[str] | None = None,
                        onset_at: datetime | None = ONSET,
                        engaged: EngagementAnswer | None = NOBODY_RESPONDED,
                        metrics_stopped_at: datetime | None = None,
                        metrics_resumed_at: datetime | None = None,
                        rule_series: RuleSeriesLevels | None = None,
                        *, back_before_the_action: bool = False,
                        rule_waits: timedelta | None = None,
                        rule_wait_unread: bool = False,
                        rule_held_before_the_onset: bool | None = None,
                        rule_series_unit: Unit | None = None,
                        rule_series_is_the_error_rate: bool = False,
                        rule_series_is_a_latency: bool = False,
                        latency: list[LatencyLevels] | None = None,
                        demand: DemandLevels | None = None,
                        rule_looks_back: timedelta | None = None,
                        rule_evaluated_every: timedelta | None = None,
                        rule_past_its_line_at: datetime | None = None,
                        rule_line_read: bool = False,
                        rule_series_before_the_alert: RuleSeriesSpan | None = None
                        ) -> Measurements:
    """An incident every figure could be read for, unless a test says otherwise.

    Each default is a question that *was* answered, because every absence has a
    consequence of its own - a default that left one unanswered would put that
    consequence in every result in the file using this.

    An incident Argus handled alone by default: a response nobody gave is
    measured, costs nothing, and apologises for nothing, so a test not about
    people never has to say anything about them.

    `currency` is not settable: it is the table's base, and a measured incident
    whose figure is in a currency its own rate table does not name is not a
    state anything can produce.

    No rule series by default, which is an incident paged by a rule watching
    none of its own - every incident measured before one could be read. Nor
    one before the alert, which only a disproven alarm is measured for. And no
    latency, which is an incident whose metrics carried no quantile. Nor any
    demand, which is an incident with no minute read before it began.
    """
    watches = WatchedSeries(unit=rule_series_unit,
                            is_the_error_rate=rule_series_is_the_error_rate,
                            is_a_latency=rule_series_is_a_latency)
    a_rule_was_read = (watches != WatchedSeries()
                       or any(said is not None for said in (
                           rule_waits, rule_looks_back, rule_evaluated_every)))

    return Measurements(
        duration_in_hours=duration_in_hours,
        back_to_normal_at=back_to_normal_at,
        reported_by=reported_by,
        time_to_close_in_hours=time_to_close_in_hours,
        error_rates=error_rates,
        loss=loss if baseline_revenue is not None else None,
        currency=rates.base if rates is not None else None,
        baseline_revenue=baseline_revenue,
        rates=rates,
        currencies_converted=converted if converted is not None else [],
        currencies_left_out=left_out if left_out is not None else [],
        onset_at=onset_at,
        engaged=engaged,
        metrics_stopped_at=metrics_stopped_at,
        metrics_resumed_at=metrics_resumed_at,
        rule_series=rule_series,
        back_before_the_action=back_before_the_action,
        rule=PagingRule(
            waits=rule_waits if rule_waits is not None else timedelta(0),
            looks_back=rule_looks_back if rule_looks_back is not None else timedelta(0),
            evaluated_every=(rule_evaluated_every if rule_evaluated_every is not None
                             else DONT_CARE_EVALUATION_INTERVAL),
            watches=watches
        ) if a_rule_was_read else None,
        rule_unread=rule_wait_unread,
        rule_held_before_the_onset=rule_held_before_the_onset,
        latency=latency if latency is not None else [],
        demand=demand,
        rule_past_its_line_at=rule_past_its_line_at,
        rule_line_read=rule_line_read,
        rule_series_before_the_alert=rule_series_before_the_alert
    )


def some_sources(revenue: Revenue | None = None,
                 rates: Rates | None = None,
                 engagement: Engagement | None = None,
                 metrics: Metrics | None = None,
                 thresholds: AnomalyThresholds = THRESHOLDS,
                 working_hours_a_year: float = DONT_CARE_WORKING_YEAR,
                 reporting_currency: str = SOME_CURRENCY,
                 metrics_reporting_lag_minutes: int = DONT_CARE_REPORTING_LAG_MINUTES,
                 alert_rule: AlertRule | None = None) -> Sources:
    """Everything the postmortem reads, with each source answering plainly.

    A test names only the source it is about and leaves the other five alone,
    which is what makes the failure it describes attributable to the source it
    named.
    """
    return Sources(
        money=MoneySources(
            revenue=(revenue if revenue is not None
                     else revenue_that_was(
                         per_hour={SOME_CURRENCY: DONT_CARE_HOURLY_REVENUE},
                         until=ONSET,
                         and_then={SOME_CURRENCY: DONT_CARE_REVENUE_DURING_THE_INCIDENT})),
            rates=rates if rates is not None else rates_in(SOME_CURRENCY),
            bands=a_band_source_never_read(),
            working_hours_a_year=working_hours_a_year,
            reporting_currency=reporting_currency
        ),
        engagement=(engagement if engagement is not None
                    else an_engagement_source_reporting(
                        minutes=DONT_CARE_ENGAGED_MINUTES,
                        responders=DONT_CARE_RESPONDERS)),
        metrics=metrics if metrics is not None else metrics_showing_a_rise(),
        thresholds=thresholds,
        metrics_reporting_lag_minutes=metrics_reporting_lag_minutes,
        alert_rule=alert_rule if alert_rule is not None else an_alert_rule(300)
    )


class AskedWith(TypedDict):
    """What an answer is asked for with, beside the incident and the model that
    writes it."""

    judge: LLMClient
    outage_ends_it: bool


class AskedInstead(TypedDict, total=False):
    """Any of `AskedWith`, named by a case that asks with it instead."""

    judge: LLMClient
    outage_ends_it: bool


def asked_as_usual(**instead: Unpack[AskedInstead]) -> AskedWith:
    """What an answer is asked for with, as a case about something else needs
    it: a judge that flags nothing, on a run with tries left. A case names what
    it asks with instead."""
    built = AskedWith(judge=a_judge_flagging_nothing(), outage_ends_it=False)
    built.update(instead)

    return built


def a_postmortem_written_with(evidence: IncidentEvidence,
                              llm: LLMClient,
                              sources: Sources | None = None) -> PostmortemDocument:
    """The agent driven through its front door, with nothing faked but its
    sources, the model and the judge, which flags nothing.

    Every collaborator inside stays real, which is what makes a test using this
    a component test rather than a unit one.
    """
    return write_postmortem(evidence,
                            sources if sources is not None else some_sources(),
                            llm,
                            **asked_as_usual())


def revenue_that_was(per_hour: Mapping[str, float],
                     until: datetime,
                     and_then: Mapping[str, Decimal]) -> Revenue:
    """A service with two different afternoons.

    Before `until` it takes a steady rate, so any window asked for answers in
    proportion to its length - which is what lets the agent choose a baseline
    window no test has to name. From `until` onwards it takes one fixed sum,
    because that window is the incident and the incident happened once.

    Two behaviours in one double because the port is asked twice, and the
    windows are what tell the calls apart.
    """
    def revenue_between(dont_care_service: str,
                        window_start: datetime,
                        window_end: datetime) -> Mapping[str, Decimal] | None:
        if window_start >= until:
            return dict(and_then)

        return {
            currency: Decimal(rate * (window_end - window_start) / AN_HOUR)
            for currency, rate in per_hour.items()
        }

    return revenue_between


def a_revenue_source_that_cannot_answer() -> Revenue:
    """A source that is reachable in the type and not in fact.

    `None` rather than an exception: an unreadable source is an ordinary
    outcome of writing a postmortem, not an error in writing one, and an
    incident does not go unrecorded because a payment API was down.
    """
    def revenue_between(dont_care_service: str,
                        dont_care_start: datetime,
                        dont_care_end: datetime) -> Mapping[str, Decimal] | None:
        return None

    return revenue_between


def rates_in(base: str) -> Rates:
    """A rate table in the currency the revenue is already in.

    No rate for anything else: a test that never takes money abroad has no
    conversion to make, and the table is here only to say which currency the
    document reports in.
    """
    return rates_published(on=DONT_CARE_RATE_DATE, per_unit={}, base=base)


def rates_published(on: date, per_unit: Mapping[str, Decimal], base: str) -> Rates:
    """A rate table as the source would hand one over.

    The base is the currency the document reports in: under this design the
    table is where that is decided, so a test that wants a figure in dollars
    says so here and nowhere else.
    """
    def rates() -> RateTable | None:
        return RateTable(base=base, on=on, per_unit=per_unit)

    return rates


def rates_that_cannot_be_read() -> Rates:
    """No table at all, which is not the same as a table with no rates in it.

    Without one there is no currency to publish a figure in, and naming one
    would be a guess about which money this is.
    """
    def rates() -> RateTable | None:
        return None

    return rates


def an_engagement_source_reporting(minutes: int,
                                   responders: int,
                                   titles: list[str] | None = None) -> Engagement:
    """A source answering how much human attention the incident took."""
    def engagement_for(dont_care_incident_id: str) -> EngagementAnswer | None:
        return EngagementAnswer(minutes=minutes,
                                responders=responders,
                                titles=titles or [])

    return engagement_for


def an_engagement_source_reporting_each(engaged: list[EngagedResponder]) -> Engagement:
    """A source answering the response per person, and the total beside it.

    The total is summed here rather than stated independently, because a source
    whose two answers disagree is a case about that source and not about this
    document.
    """
    def engagement_for(dont_care_incident_id: str) -> EngagementAnswer | None:
        return an_engagement_of(engaged)

    return engagement_for


def an_engagement_source_that_cannot_answer() -> Engagement:
    def engagement_for(dont_care_incident_id: str) -> EngagementAnswer | None:
        return None

    return engagement_for


def an_engagement_of(engaged: list[EngagedResponder]) -> EngagementAnswer:
    """One incident's response, summed from the people who gave it."""
    return EngagementAnswer(
        minutes=sum(responder.minutes for responder in engaged),
        responders=len(engaged),
        titles=[responder.job_title for responder in engaged
                if responder.job_title is not None],
        engaged=engaged
    )


def a_band_source_never_read() -> PayBands:
    """A band source that fails whatever reads it: the postmortem prices
    nobody, so every case in this suite holds that it never asks."""
    def pay_bands() -> Mapping[str, PayBand] | None:
        raise AssertionError("The postmortem read the pay bands, which only the executive "
                             "synopsis prices with.")

    return pay_bands


def metrics_showing_a_rise() -> Metrics:
    """Calm minutes before the incident, departed minutes inside it."""
    return metrics_showing_error_rates(
        baseline=DONT_CARE_BASELINE_ERROR_RATE,
        during=DONT_CARE_ERROR_RATE_DURING_THE_INCIDENT)


def metrics_showing_error_rates(baseline: float, during: float) -> Metrics:
    """A window whose rise is exactly `during - baseline`.

    The window the agent asks for is its own business - what this fixes is what
    it finds there.
    """
    def metrics_between(dont_care_service: str,
                        dont_care_window: Window,
                        dont_care_rule: str | None) -> list[MetricBucket]:
        return [
            a_bucket(at=ONSET - timedelta(minutes=1), error_rate=baseline),
            a_bucket(at=ONSET + timedelta(minutes=5), error_rate=during),
            a_bucket(at=ENDED_AT - timedelta(minutes=1), error_rate=during)
        ]

    return metrics_between


def metrics_that_recovered(
        baseline: float = DONT_CARE_BASELINE_ERROR_RATE,
        during: float = DONT_CARE_ERROR_RATE_DURING_THE_INCIDENT) -> Metrics:
    """A window the service broke in and came back from, minute by minute.

    Every minute, rather than the three `metrics_showing_error_rates` fixes,
    because recovery is a run of minutes and not a value: the detector asks
    whether the level fell away and *stayed* away, and a window of three
    cannot answer that.

    The healthy tail is the point. It is twenty of the thirty minutes Argus
    held this incident, and measuring across it is what made a rise in errors
    come back negative - so a figure that counts it and a figure that stops at
    `RECOVERED_AT` are visibly different numbers.
    """
    def metrics_between(dont_care_service: str,
                        dont_care_window: Window,
                        dont_care_rule: str | None) -> list[MetricBucket]:
        return [
            *(a_bucket(at=ONSET + timedelta(minutes=minute), error_rate=baseline)
              for minute in range(-10, 0)),
            *(a_bucket(at=ONSET + timedelta(minutes=minute), error_rate=during)
              for minute in range(0, 10)),
            *(a_bucket(at=ONSET + timedelta(minutes=minute), error_rate=baseline)
              for minute in range(10, 31))
        ]

    return metrics_between


def metrics_whose_rule_series_went(baseline: float,
                                   while_broken: float,
                                   at_its_worst: float,
                                   worse_when: WorseWhen,
                                   once_recovered: float | None = None) -> Metrics:
    """A window in which only the paging rule's own series moved.

    The error rate is the calm one throughout, because that is the incident the
    series exists for: every request succeeded, and what went wrong was what the
    answers said. One calm minute before the onset, then two broken ones - the
    second of them the worst.

    `once_recovered`, where given, is a reading at `ENDED_AT` itself - the first
    minute that is no longer the incident - for the cases that need one there to
    prove it is left out.
    """
    def metrics_between(dont_care_service: str,
                        dont_care_window: Window,
                        dont_care_rule: str | None) -> list[MetricBucket]:
        return [
            a_bucket(at=ONSET - timedelta(minutes=1),
                     error_rate=DONT_CARE_BASELINE_ERROR_RATE,
                     rule_reading=RuleReading(value=baseline, worse_when=worse_when)),
            a_bucket(at=ONSET + timedelta(minutes=5),
                     error_rate=DONT_CARE_BASELINE_ERROR_RATE,
                     rule_reading=RuleReading(value=while_broken, worse_when=worse_when)),
            a_bucket(at=ENDED_AT - timedelta(minutes=1),
                     error_rate=DONT_CARE_BASELINE_ERROR_RATE,
                     rule_reading=RuleReading(value=at_its_worst, worse_when=worse_when)),
            *([a_bucket(at=ENDED_AT,
                        error_rate=DONT_CARE_BASELINE_ERROR_RATE,
                        rule_reading=RuleReading(value=once_recovered, worse_when=worse_when))]
              if once_recovered is not None else [])
        ]

    return metrics_between


def metrics_that_stop_at_the_onset() -> Metrics:
    """A window whose rows run up to the onset and then stop.

    A blind spot's window: the minutes before it calm and present, and nothing
    at or after it - not zeros, nothing. Unlike `metrics_that_answer_with_nothing`,
    which is a source that could not be read, this one answered.
    """
    def metrics_between(dont_care_service: str,
                        dont_care_window: Window,
                        dont_care_rule: str | None) -> list[MetricBucket]:
        return [
            a_bucket(at=ONSET + timedelta(minutes=minute),
                     error_rate=DONT_CARE_BASELINE_ERROR_RATE)
            for minute in range(-10, 0)
        ]

    return metrics_between


def metrics_that_answer_with_nothing() -> Metrics:
    def metrics_between(dont_care_service: str,
                        dont_care_window: Window,
                        dont_care_rule: str | None) -> list[MetricBucket]:
        return []

    return metrics_between


def metrics_recording_the_window_into(windows: Kept[Window]) -> Metrics:
    def metrics_between(dont_care_service: str,
                        window: Window,
                        dont_care_rule: str | None) -> list[MetricBucket]:
        windows.take(window)

        return []

    return metrics_between


def metrics_recording_the_rule_into(rules: Kept[str | None]) -> Metrics:
    """A metrics source noting which rule each read was made for, and answering
    with nothing - what is asked of it is the question rather than the figures."""
    def metrics_between(dont_care_service: str,
                        dont_care_window: Window,
                        rule: str | None) -> list[MetricBucket]:
        rules.take(rule)

        return []

    return metrics_between


def an_alert_rule(waits_seconds: int | None,
                  series_query: SeriesQuery | None = None,
                  asked: Kept[str] | None = None,
                  series_unit: Unit | None = None,
                  looks_back_seconds: int = 0,
                  evaluated_every_seconds: int = 60,
                  *, series_measures: Measure | None = None) -> AlertRule:
    """A rule source answering for the rule that paged: how long it waits before
    it fires, how far back its condition looks, how often it is evaluated, and
    the query of the series it watches - nothing at all where the rule could not
    be read - and noting each rule it was asked about."""
    def standing(rule: str, /, *, service: str) -> AlertRuleStanding | None:
        if asked is not None:
            asked.take(rule)

        if waits_seconds is None:
            return None

        return AlertRuleStanding(rule=rule, service_is=ServiceUnderRule.NOT_NORMAL,
                                 evaluated_at=ONSET,
                                 range_seconds=looks_back_seconds,
                                 interval_seconds=evaluated_every_seconds,
                                 keep_firing_for_seconds=0, pending_seconds=waits_seconds,
                                 series_query=series_query, series_unit=series_unit,
                                 series_measures=series_measures)

    return standing


def a_bucket(at: datetime,
             error_rate: float,
             rule_reading: RuleReading | None = None,
             p95_ms: int = 40,
             request_volume: int = 1_000,
             cpu_used_cores: float = 0.77) -> MetricBucket:
    return MetricBucket(
        bucket_id=the_minute(at),
        error_rate=error_rate,
        p50_ms=20,
        p95_ms=p95_ms,
        p99_ms=90,
        request_volume=request_volume,
        memory_used_bytes=440 * 1024**2,
        process_start_time_seconds=1_756_000_000.0,
        cpu_used_cores=cpu_used_cores,
        cpu_limit_cores=3.0,
        rule_reading=rule_reading
    )


def an_answer(root_cause: str = "dont care",
              cause_in_plain_words: str = "dont care",
              assumptions: list[str] | None = None,
              lead_effects: Mapping[str, str] | None = None,
              causal_chain: list[dict[str, Any]] | None = None,
              contributing_factors: list[dict[str, Any]] | None = None,
              action_items: list[dict[str, Any]] | None = None,
              lessons: dict[str, Any] | None = None,
              symptom: str = "dont care",
              *, reaches_a_cause: bool = True,
              cause_rests_on_an_unrun_reading: bool = False,
              still_at_risk: str = "") -> dict[str, Any]:
    """The arguments of a submission that would be accepted as it stands.

    Saying what each lead changed only where a test hands it leads to say it
    of, because an incident nobody wrote about is never asked.

    A chain of one step citing the first label by default, because every
    bundle carries at least one line of narration and a chain citing nothing
    is refused. No factors and no proposals, which is an answer: the record's
    own items stand alone. Three empty lessons, and nothing still at risk,
    which are answers too.
    """
    answer: dict[str, Any] = {
        SYMPTOM_FIELD: symptom,
        ROOT_CAUSE_FIELD: root_cause,
        CAUSE_IN_PLAIN_WORDS_FIELD: cause_in_plain_words,
        STILL_AT_RISK_FIELD: still_at_risk,
        ASSUMPTIONS_FIELD: assumptions if assumptions is not None else [],
        CAUSAL_CHAIN_FIELD: (causal_chain if causal_chain is not None
                             else [{STEP_FIELD: "dont care", CITES_FIELD: ["T1"]}]),
        CONTRIBUTING_FACTORS_FIELD: (contributing_factors if contributing_factors is not None
                                     else []),
        ACTION_ITEMS_FIELD: action_items if action_items is not None else [],
        LESSONS_FIELD: (lessons if lessons is not None
                        else {WENT_WELL_FIELD: [], WENT_WRONG_FIELD: [], GOT_LUCKY_FIELD: []}),
        REACHES_A_CAUSE_FIELD: reaches_a_cause,
        CAUSE_RESTS_ON_AN_UNRUN_READING_FIELD: cause_rests_on_an_unrun_reading
    }

    if lead_effects is not None:
        answer[LEAD_EFFECTS_FIELD] = [{LEAD_FIELD: lead, EFFECT_FIELD: effect}
                                      for lead, effect in lead_effects.items()]

    return answer


def an_answer_titled_in_two_sentences() -> dict[str, Any]:
    """An answer in the shape its tool asks for that a check sends back: the
    document's title is one sentence."""
    return an_answer(symptom="Checkout failed. Nobody could pay.")


def a_submitted_answer(root_cause: str = "dont care",
                       cause_in_plain_words: str = "dont care",
                       assumptions: list[str] | None = None,
                       lead_effects: Mapping[str, str] | None = None,
                       *, reaches_a_cause: bool = True,
                       cause_rests_on_an_unrun_reading: bool = False,
                       still_at_risk: str = ""
                       ) -> SubmittedPostmortem:
    """The same submission, once it has been read out of the call.

    Validated from the arguments above rather than built beside them, so a
    field the two spell differently is a field this one loses too - which is
    the whole reason the answer became a model.
    """
    return SubmittedPostmortem.model_validate(
        an_answer(root_cause, cause_in_plain_words, assumptions, lead_effects,
                  reaches_a_cause=reaches_a_cause, still_at_risk=still_at_risk,
                  cause_rests_on_an_unrun_reading=cause_rests_on_an_unrun_reading))


def a_model_answering(root_cause: str = "dont care",
                      cause_in_plain_words: str = "dont care",
                      assumptions: list[str] | None = None) -> LLMClient:
    """A model that answers, once, by calling the tool it was offered.

    It asserts nothing about the prompt - that is `test_prompting`'s subject,
    and the suites' of the brief's sections - but it does insist on being given
    a tool to call, because an agent that asked for a document in prose would
    pass against a double that happily answered in either shape.
    """
    return a_model_answering_in_turn(
        an_answer(root_cause, cause_in_plain_words, assumptions))


def a_model_answering_in_turn(*answers: dict[str, Any] | None,
                              recording_into: Kept[Transcript] | None = None,
                              offered_tools: Kept[list[ToolDefinition]] | None = None
                              ) -> LLMClient:
    """Answers each call from the list in turn, keeping what it was asked -
    `None` being a turn that wrote a paragraph instead of calling the tool.

    A model that ran out of answers has been called more times than the test
    allows for, which is itself a failure - so it says so rather than repeating
    its last one, where an extra call would look like a pass.
    """
    class InTurn:
        def __init__(self) -> None:
            self._remaining = list(answers)

        def converse(self,
                     transcript: Transcript,
                     tools: list[ToolDefinition],
                     *,
                     within: float | None = None) -> Turn:
            assert tools, "the postmortem must ask for a structured answer"

            if recording_into is not None:
                recording_into.take(transcript)
            if offered_tools is not None:
                offered_tools.take(tools)

            if not self._remaining:
                raise AssertionError(
                    "The model was called more times than the test expected.")

            answer = self._remaining.pop(0)
            if answer is None:
                return _prose("The incident was caused by a feature flag.")

            return a_submission_of(answer, tools[0].name)

    return InTurn()


def a_model_answering_in_prose_then(*answers: dict[str, Any],
                                    recording_into: Kept[Transcript] | None = None
                                    ) -> LLMClient:
    """Writes a paragraph first, then whatever it was given - or another one.

    A model that ignored the tool it was offered. It answered, and answered
    uselessly: nothing in a paragraph can be read into a field.
    """
    class ProseFirst:
        def __init__(self) -> None:
            self._still_to_come = list(answers)
            self._has_written_prose = False

        def converse(self,
                     transcript: Transcript,
                     tools: list[ToolDefinition],
                     *,
                     within: float | None = None) -> Turn:
            if recording_into is not None:
                recording_into.take(transcript)

            if not self._has_written_prose:
                self._has_written_prose = True

                return _prose("The incident was caused by a feature flag.")

            if not self._still_to_come:
                return _prose("It was definitely a feature flag.")

            return a_submission_of(self._still_to_come.pop(0), tools[0].name)

    return ProseFirst()


def a_model_calling(tool_name: str,
                    recording_into: Kept[Transcript] | None = None) -> LLMClient:
    """A model that called a tool, and not the one it was offered.

    Its arguments are shaped exactly like a postmortem's on purpose: if the
    call's name were ever ignored, this answer would sail into the document and
    read as a real one.
    """
    class WrongTool:
        def converse(self,
                     transcript: Transcript,
                     tools: list[ToolDefinition],
                     *,
                     within: float | None = None) -> Turn:
            if recording_into is not None:
                recording_into.take(transcript)

            return a_submission_of(
                an_answer(root_cause="a root cause from the wrong call",
                          cause_in_plain_words="a cause from the wrong call"),
                tool_name)

    return WrongTool()


def a_model_submitting_two_answers_at_once(real: dict[str, Any],
                                           placeholder: dict[str, Any],
                                           recording_into: Kept[Transcript] | None = None
                                           ) -> LLMClient:
    """A model that called the tool twice in one turn - its answer, and then a
    placeholder - and does it again however often it is asked."""
    class Twice:
        def converse(self,
                     transcript: Transcript,
                     tools: list[ToolDefinition],
                     *,
                     within: float | None = None) -> Turn:
            if recording_into is not None:
                recording_into.take(transcript)

            return Turn(
                text="",
                tool_calls=[ToolCall(id="call_1", name=tools[0].name, arguments=real),
                            ToolCall(id="call_2", name=tools[0].name, arguments=placeholder)],
                input_tokens=0,
                output_tokens=0
            )

    return Twice()


def a_judge_flagging_nothing() -> LLMClient:
    """A grounding judge that answers, however often it is asked, and flags
    nothing."""
    class FlaggingNothing:
        def converse(self,
                     transcript: Transcript,
                     tools: list[ToolDefinition],
                     *,
                     within: float | None = None) -> Turn:
            return a_submission_of({FLAGS_FIELD: []}, tools[0].name)

    return FlaggingNothing()


def a_submission_of(arguments: dict[str, Any], tool_name: str) -> Turn:
    return Turn(
        text="",
        tool_calls=[ToolCall(id="call_1", name=tool_name, arguments=arguments)],
        input_tokens=0,
        output_tokens=0
    )


def _prose(text: str) -> Turn:
    return Turn(text=text, tool_calls=[], input_tokens=0, output_tokens=0)


class Built(NamedTuple):
    """What a grounding was built with."""

    judge: LLMClient
    record: str
    rows: frozenset[str]
    scope: Sequence[str]


class AGrounding:
    """A grounding that keeps what it was built with, every answer it is asked to
    judge and every answer kept it is asked for its doubts on, flags each answer
    it judges as the next of `flags` says, and doubts every answer kept with
    `doubting` - `None`, in either, a judge that did not answer. Keeps the log each
    answer's doubts are said in, too, and the words."""

    def __init__(self,
                 flags: Sequence[list[FlaggedClaim] | None],
                 doubting: Sequence[FlaggedClaim] | None = ()) -> None:
        self._flags = list(flags)
        self._doubts = None if doubting is None else list(doubting)
        self.built: Kept[Built] = Kept()
        self.judged: Kept[dict[str, str]] = Kept()
        self.doubted: Kept[dict[str, str]] = Kept()
        self.doubts_said_in: Kept[tuple[str, str]] = Kept()

    def __call__(self, judge: LLMClient, record: str, rows: frozenset[str],
                 scope: Sequence[str]) -> Flagging:
        self.built.take(Built(judge, record, rows, scope))
        return self

    def flags_on(self, answer: Mapping[str, str]) -> list[FlaggedClaim] | None:
        self.judged.take(dict(answer))
        if not self._flags:
            raise AssertionError("The grounding was asked to judge more times than the test "
                                 "expected.")
        return self._flags.pop(0)

    def doubts_on(self,
                  answer: Mapping[str, str],
                  *,
                  logger: logging.Logger,
                  logged_as: str) -> list[FlaggedClaim] | None:
        self.doubted.take(dict(answer))
        self.doubts_said_in.take((logger.name, logged_as))
        return None if self._doubts is None else list(self._doubts)


def a_grounding_flagging(*flags: list[FlaggedClaim] | None,
                         doubting: Sequence[FlaggedClaim] | None = ()) -> AGrounding:
    """A grounding flagging the first answer it judges with the first of
    `flags`, the second with the second, and so on - and doubting the answer
    kept with `doubting`, none unless said. `None`, in either, is a judge that
    did not answer."""
    return AGrounding(flags, doubting)


def hours_between(start: datetime, end: datetime) -> float:
    """The span, worked out here rather than asked of the code under test.

    A test computing its expectation the way the code does would agree with it
    however wrong both were.
    """
    return (end - start) / timedelta(hours=1)

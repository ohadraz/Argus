"""A postmortem's sections, each saying there was none of what a case does not ask for.

A field that a section came to carry after its first release has no default in the model,
since whoever writes one has to say which it is: nothing, or not recorded. Here that is
said once, so a case names only what it is about.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime, timedelta

from core.stored import NOT_RECORDED, NotRecorded
from evidence_contract import Unit, WorseWhen
from mitigation_contract import Refusal
from postmortem_contract import (
    CandidateConsidered,
    ChainStep,
    CitedEvidence,
    Detection,
    ErrorRateLevels,
    FirstTold,
    HypothesisConsidered,
    Impact,
    ImpactExtent,
    LatencyHarm,
    LogsInTheGap,
    PostmortemDocument,
    ResolutionStep,
    ReviewCriterion,
    RuledOut,
    RuleSeriesBeforeTheAlert,
    RuleSeriesHarm,
    TimelineEntry,
    TimelineMarker,
)
from pydantic import BaseModel


def some_evidence(*, label: str, text: str,
                  address: str | None | NotRecorded = None,
                  path: str | None = None) -> CitedEvidence:
    """A piece of evidence, with nowhere to open it unless a case says where."""
    return CitedEvidence(label=label, text=text, address=address, path=path)


def a_ruling(*, text: str, cites: list[CitedEvidence],
             said_by_the_record: bool | NotRecorded = False) -> RuledOut:
    """Something ruled out, in the model's own words unless a case says the record's."""
    return RuledOut(text=text, cites=cites, said_by_the_record=said_by_the_record)


def a_chain_step(*, text: str, cites: list[CitedEvidence],
                 ruled_out: Sequence[RuledOut] | NotRecorded = ()) -> ChainStep:
    """A step of the causal chain, with nothing ruled out there."""
    return ChainStep(text=text, cites=cites,
                     ruled_out=(ruled_out if isinstance(ruled_out, NotRecorded)
                                else list(ruled_out)))


def a_timed_entry(*, at: datetime, who: str | None, text: str,
                  marker: TimelineMarker | None = None,
                  label: str | None = None,
                  names_incident: str | None = None,
                  outside_the_walk: bool = False,
                  an_agent_called_in: bool = False) -> TimelineEntry:
    """A line of the timeline, of no kind and ruling nothing out."""
    return TimelineEntry(at=at, who=who, text=text, marker=marker, label=label,
                         names_incident=names_incident, outside_the_walk=outside_the_walk,
                         an_agent_called_in=an_agent_called_in, kind=None, channel=None,
                         rules_out="", may_rule_out=True, put_back="")


def a_hypothesis_weighed(*, summary: str, confidence: float | None, result: str, label: str,
                         also: Sequence[str] = (),
                         members: Sequence[CandidateConsidered] | NotRecorded = (),
                         decided_by: str | None | NotRecorded = None) -> HypothesisConsidered:
    """A row of the hypotheses, standing for one candidate. What became of it is said in
    words alone, since these cases show the words and give them as they please."""
    return HypothesisConsidered(summary=summary, confidence=confidence, result=result,
                                label=label, also=list(also), became=NOT_RECORDED,
                                members=(members if isinstance(members, NotRecorded)
                                         else list(members)),
                                decided_by=decided_by)


def an_action_step(*, at: datetime, action: str, by: str, has_a_way_back: bool, outcome: str,
                   label: str | None,
                   came_to: str | NotRecorded = NOT_RECORDED,
                   standing: str | None | NotRecorded = None,
                   refused: Refusal | None = None,
                   sync_left_off: bool | NotRecorded = False,
                   left_behind_known: bool | NotRecorded = True,
                   candidate: str | None | NotRecorded = None) -> ResolutionStep:
    """A step of the resolution, for no candidate and with nothing about it unknown. Its
    outcome is said whole, unless a case gives the half of it the step came to."""
    return ResolutionStep(at=at, action=action, by=by, has_a_way_back=has_a_way_back,
                          outcome=outcome, label=label, came_to=came_to, standing=standing,
                          refused=refused, sync_left_off=sync_left_off,
                          left_behind_known=left_behind_known, candidate=candidate)


def a_detection(*, alerted_at: datetime, rule: str | None, onset_at: datetime | None,
                gap: timedelta | None,
                said: CitedEvidence | None = None,
                rule_waits: timedelta | None | NotRecorded = None,
                rule_wait_unread: bool | NotRecorded = False,
                held_before_the_onset: bool | None = None,
                first_told: FirstTold | None | NotRecorded = None,
                memory_unread: bool = False) -> Detection:
    """How an incident came to be known about, with nothing said of the rule's wait and
    nobody told."""
    return Detection(alerted_at=alerted_at, rule=rule, onset_at=onset_at, gap=gap, said=said,
                     rule_waits=rule_waits, rule_wait_unread=rule_wait_unread,
                     held_before_the_onset=held_before_the_onset, first_told=first_told,
                     memory_unread=memory_unread)


def a_series_harmed(*, before: float, while_broken: float, at_its_worst: float,
                    worse_when: WorseWhen,
                    line: float | None = None,
                    unit: Unit | None | NotRecorded = None,
                    is_the_error_rate: bool = False) -> RuleSeriesHarm:
    """What the paging rule's series did, in no unit unless a case names one."""
    return RuleSeriesHarm(before=before, while_broken=while_broken, at_its_worst=at_its_worst,
                          worse_when=worse_when, line=line, unit=unit,
                          is_the_error_rate=is_the_error_rate)


def an_impact(*, duration: timedelta, extent: ImpactExtent, peak_error_rate: float | None,
              requests_failed: int | None = None,
              error_rates: ErrorRateLevels | None | NotRecorded = None,
              rule_series_harm: RuleSeriesHarm | None | NotRecorded = None,
              latency_harm: Sequence[LatencyHarm] | NotRecorded = (),
              logs_in_the_gap: LogsInTheGap | None | NotRecorded = None,
              before_the_alert: RuleSeriesBeforeTheAlert | None = None,
              metrics_read: bool | NotRecorded = True) -> Impact:
    """How long the service was broken and how bad it got, with nothing else measured."""
    return Impact(duration=duration, extent=extent, peak_error_rate=peak_error_rate,
                  requests_failed=requests_failed, error_rates=error_rates,
                  rule_series_harm=rule_series_harm,
                  latency_harm=(latency_harm if isinstance(latency_harm, NotRecorded)
                                else list(latency_harm)),
                  logs_in_the_gap=logs_in_the_gap, before_the_alert=before_the_alert,
                  metrics_read=metrics_read)


def a_checked_point(*, criterion: str, met: bool | None,
                    because: str | None | NotRecorded = None) -> ReviewCriterion:
    """A criterion of the review, saying nothing beyond whether it is met."""
    return ReviewCriterion(criterion=criterion, met=met, because=because)


def as_an_earlier_release_left_it[Document: PostmortemDocument](document: Document) -> Document:
    """`document` with every field that a section of it came to carry not recorded, as the
    steps leave a row from before any of them was."""
    return document.model_copy(update={
        "detection": (_lacking(document.detection, "rule_waits", "rule_wait_unread",
                               "first_told") if document.detection is not None else None),
        "impact": (_lacking(document.impact, "error_rates", "rule_series_harm", "latency_harm",
                            "logs_in_the_gap", "metrics_read")
                   if document.impact is not None else None),
        "causal_chain": [_lacking(step, "ruled_out").model_copy(
                             update={"cites": _with_no_address(step.cites)})
                         for step in document.causal_chain],
        "hypotheses": [_lacking(row, "became", "members", "decided_by")
                       for row in document.hypotheses],
        "resolution": [_lacking(step, "came_to", "standing", "sync_left_off",
                                "left_behind_known", "candidate")
                       for step in document.resolution],
        "timeline": [_lacking(entry, "kind", "channel", "rules_out", "may_rule_out", "put_back")
                     for entry in document.timeline],
        "review": [_lacking(check, "because") for check in document.review],
        "log_messages_read": _with_no_address(document.log_messages_read),
        "deployment_changes_read": _with_no_address(document.deployment_changes_read),
        "code_read": _with_no_address(document.code_read),
        "as_it_ran_read": _with_no_address(document.as_it_ran_read),
        "uses_outside_read": _with_no_address(document.uses_outside_read),
        "cause_measured": _with_no_address(document.cause_measured)
    })


def _lacking[Section: BaseModel](section: Section, *fields: str) -> Section:
    return section.model_copy(update=dict.fromkeys(fields, NOT_RECORDED))


def _with_no_address(cited: list[CitedEvidence]) -> list[CitedEvidence]:
    return [_lacking(each, "address") for each in cited]

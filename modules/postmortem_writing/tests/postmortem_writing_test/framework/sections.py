"""A postmortem's sections, each saying there was none of what a case does not ask for.

A field that a section came to carry after its first release has no default in the model,
since whoever writes one has to say which it is: nothing, or not recorded. Here that is
said once, so a case names only what it is about. The writer never writes "not recorded",
so none of these do.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime, timedelta

from core.stored import NotRecorded
from evidence_contract import Unit, WorseWhen
from investigation_contract import RetrievalChannel
from mitigation_contract import Refusal
from postmortem_contract import (
    CandidateConsidered,
    ChainStep,
    CitedEvidence,
    Detection,
    ErrorRateLevels,
    HypothesisConsidered,
    Impact,
    ImpactExtent,
    ResolutionStep,
    ReviewCriterion,
    RuledOut,
    RuleSeriesBeforeTheAlert,
    RuleSeriesHarm,
    TimelineEntry,
    TimelineMarker,
    WhatBecame,
)


def some_evidence(*, label: str, text: str, path: str | None = None) -> CitedEvidence:
    """A piece of evidence with nowhere to open it."""
    return CitedEvidence(label=label, text=text, address=None, path=path)


def a_ruling(*, text: str, cites: list[CitedEvidence],
             said_by_the_record: bool = False) -> RuledOut:
    """Something ruled out, in the model's own words unless a case says the record's."""
    return RuledOut(text=text, cites=cites, said_by_the_record=said_by_the_record)


def a_chain_step(*, text: str, cites: list[CitedEvidence],
                 ruled_out: Sequence[RuledOut] = ()) -> ChainStep:
    """A step of the causal chain, with nothing ruled out there."""
    return ChainStep(text=text, cites=cites, ruled_out=list(ruled_out))


def a_timed_entry(*, at: datetime, who: str | None, text: str,
                  marker: TimelineMarker | None = None,
                  outside_the_walk: bool = False,
                  kind: str | None = None,
                  channel: RetrievalChannel | None = None,
                  rules_out: str = "",
                  may_rule_out: bool = True,
                  put_back: str = "") -> TimelineEntry:
    """A line of the timeline, of no kind and ruling nothing out."""
    return TimelineEntry(at=at, who=who, text=text, marker=marker,
                         outside_the_walk=outside_the_walk, kind=kind, channel=channel,
                         rules_out=rules_out, may_rule_out=may_rule_out, put_back=put_back)


def a_hypothesis_weighed(*, summary: str, confidence: float | None, result: str,
                         became: WhatBecame | NotRecorded, label: str,
                         also: Sequence[str] = (),
                         members: Sequence[CandidateConsidered] = (),
                         decided_by: str | None = None) -> HypothesisConsidered:
    """A row of the hypotheses, standing for one candidate."""
    return HypothesisConsidered(summary=summary, confidence=confidence, result=result,
                                became=became, label=label, also=list(also),
                                members=list(members), decided_by=decided_by)


def an_action_step(*, at: datetime, action: str, by: str, has_a_way_back: bool, outcome: str,
                   label: str | None,
                   came_to: str | None = None,
                   standing: str | None = None,
                   refused: Refusal | None = None) -> ResolutionStep:
    """A step of the resolution, for no candidate and with nothing about it unknown. It
    came to its whole outcome, unless a case gives the half of it that it came to."""
    return ResolutionStep(at=at, action=action, by=by, has_a_way_back=has_a_way_back,
                          outcome=outcome, label=label,
                          came_to=came_to if came_to is not None else outcome,
                          standing=standing, refused=refused, sync_left_off=False,
                          left_behind_known=True, candidate=None)


def a_detection(*, alerted_at: datetime, rule: str | None, onset_at: datetime | None,
                gap: timedelta | None,
                rule_waits: timedelta | None = None,
                rule_wait_unread: bool = False) -> Detection:
    """How an incident came to be known about, with nothing said of the rule's wait and
    nobody told."""
    return Detection(alerted_at=alerted_at, rule=rule, onset_at=onset_at, gap=gap,
                     rule_waits=rule_waits, rule_wait_unread=rule_wait_unread, first_told=None,
                     memory_unread=False)


def a_series_harmed(*, before: float, while_broken: float, at_its_worst: float,
                    worse_when: WorseWhen,
                    line: float | None = None,
                    unit: Unit | None = None,
                    is_the_error_rate: bool = False) -> RuleSeriesHarm:
    """What the paging rule's series did, in no unit unless a case names one."""
    return RuleSeriesHarm(before=before, while_broken=while_broken, at_its_worst=at_its_worst,
                          worse_when=worse_when, line=line, unit=unit,
                          is_the_error_rate=is_the_error_rate)


def an_impact(*, duration: timedelta, extent: ImpactExtent, peak_error_rate: float | None,
              error_rates: ErrorRateLevels | None = None,
              before_the_alert: RuleSeriesBeforeTheAlert | None = None,
              metrics_read: bool = True) -> Impact:
    """How long the service was broken and how bad it got, with nothing else measured."""
    return Impact(duration=duration, extent=extent, peak_error_rate=peak_error_rate,
                  error_rates=error_rates, rule_series_harm=None, latency_harm=[],
                  logs_in_the_gap=None, before_the_alert=before_the_alert,
                  metrics_read=metrics_read)


def a_checked_point(*, criterion: str, met: bool | None) -> ReviewCriterion:
    """A criterion of the review, saying nothing beyond whether it is met."""
    return ReviewCriterion(criterion=criterion, met=met, because=None)

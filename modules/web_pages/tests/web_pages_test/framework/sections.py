"""A postmortem's sections, each saying there was none of what a case does not ask for.

A field that a section came to carry after its first release has no default in the model,
since whoever writes one has to say which it is: nothing, or not recorded. Here that is
said once, so a case names only what it is about.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime, timedelta

from core.stored import NOT_RECORDED
from evidence_contract import WorseWhen
from postmortem_contract import (
    ChainStep,
    CitedEvidence,
    Detection,
    FirstTold,
    HypothesisConsidered,
    Impact,
    ImpactExtent,
    LogsInTheGap,
    PostmortemDocument,
    ResolutionStep,
    ReviewCriterion,
    RuledOut,
    RuleSeriesHarm,
    TimelineEntry,
    TimelineMarker,
)
from pydantic import BaseModel


def some_evidence(*, label: str, text: str,
                  address: str | None = None, path: str | None = None) -> CitedEvidence:
    """A piece of evidence, with nowhere to open it unless a case says where."""
    return CitedEvidence(label=label, text=text, address=address, path=path)


def a_ruling(*, text: str, cites: list[CitedEvidence]) -> RuledOut:
    """Something ruled out, in the model's own words."""
    return RuledOut(text=text, cites=cites, said_by_the_record=False)


def a_chain_step(*, text: str, cites: list[CitedEvidence],
                 ruled_out: Sequence[RuledOut] = ()) -> ChainStep:
    """A step of the causal chain, with nothing ruled out there."""
    return ChainStep(text=text, cites=cites, ruled_out=list(ruled_out))


def a_timed_entry(*, at: datetime, who: str | None, text: str,
                  marker: TimelineMarker | None = None,
                  label: str | None = None,
                  names_incident: str | None = None) -> TimelineEntry:
    """A line of the timeline, of no kind and ruling nothing out."""
    return TimelineEntry(at=at, who=who, text=text, marker=marker, label=label,
                         names_incident=names_incident, kind=None, channel=None,
                         rules_out="", may_rule_out=True, put_back="")


def a_hypothesis_weighed(*, summary: str, confidence: float | None, result: str, label: str,
                         also: Sequence[str] = ()) -> HypothesisConsidered:
    """A row of the hypotheses, standing for one candidate. What became of it is said in
    words alone, since these cases show the words and give them as they please."""
    return HypothesisConsidered(summary=summary, confidence=confidence, result=result,
                                label=label, also=list(also), became=NOT_RECORDED,
                                members=[], decided_by=None)


def an_action_step(*, at: datetime, action: str, by: str, has_a_way_back: bool, outcome: str,
                   label: str | None) -> ResolutionStep:
    """A step of the resolution, for no candidate and with nothing about it unknown, its
    outcome said whole."""
    return ResolutionStep(at=at, action=action, by=by, has_a_way_back=has_a_way_back,
                          outcome=outcome, label=label, came_to=NOT_RECORDED, standing=None,
                          sync_left_off=False, left_behind_known=True, candidate=None)


def a_detection(*, alerted_at: datetime, rule: str | None, onset_at: datetime | None,
                gap: timedelta | None,
                said: CitedEvidence | None = None,
                first_told: FirstTold | None = None) -> Detection:
    """How an incident came to be known about, with nothing said of the rule's wait and
    nobody told."""
    return Detection(alerted_at=alerted_at, rule=rule, onset_at=onset_at, gap=gap, said=said,
                     rule_waits=None, rule_wait_unread=False, first_told=first_told,
                     memory_unread=False)


def a_series_harmed(*, before: float, while_broken: float, at_its_worst: float,
                    worse_when: WorseWhen, line: float | None = None) -> RuleSeriesHarm:
    """What the paging rule's series did, in no unit."""
    return RuleSeriesHarm(before=before, while_broken=while_broken, at_its_worst=at_its_worst,
                          worse_when=worse_when, line=line, unit=None)


def an_impact(*, duration: timedelta, extent: ImpactExtent, peak_error_rate: float | None,
              requests_failed: int | None = None,
              rule_series_harm: RuleSeriesHarm | None = None,
              logs_in_the_gap: LogsInTheGap | None = None) -> Impact:
    """How long the service was broken and how bad it got, with nothing else measured."""
    return Impact(duration=duration, extent=extent, peak_error_rate=peak_error_rate,
                  requests_failed=requests_failed, error_rates=None,
                  rule_series_harm=rule_series_harm, latency_harm=[],
                  logs_in_the_gap=logs_in_the_gap, metrics_read=True)


def a_checked_point(*, criterion: str, met: bool | None,
                    because: str | None = None) -> ReviewCriterion:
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

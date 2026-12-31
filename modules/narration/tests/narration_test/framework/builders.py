"""Events and what they carry, as more than one of narration's suites builds them."""

from __future__ import annotations

from datetime import datetime

from conversation_contract import Meaning, Standing
from core import new_id, parse_iso
from core.models import Alert
from evidence_contract import ChangeEvent, ChangeKind, MetricBucket, PodPlacement
from fix_contract import FixOutcome, OpenedPullRequest
from incident_events import (
    CommunicationFailed,
    FixAttempted,
    HypothesisFormed,
    JoinedAlertOutcome,
    JoinedAlertSettled,
    LeadWeighed,
    MessageUnderstood,
    OfferExpired,
    PersonWrote,
    QuestionAnswered,
    RecalledIncident,
    ResolutionOffered,
    WithdrawalOffered,
)
from investigation_contract import Evidence, FailureMode
from mitigation_contract import ActionIdentity, ActionType, Verdict, WhatWasTried

from narration_test.framework.values import (
    SOME_ALERT_NAME,
    SOME_BRANCH,
    SOME_FLAG,
    SOME_MESSAGE,
    SOME_PERSON,
    SOME_PR_NUMBER,
    SOME_PR_URL,
    SOME_SERVICE,
    THE_LEADING_RANK,
)


def a_person_writing(text: str = "rolled the flag back by hand, we're fine") -> PersonWrote:
    """Somebody writing in the incident's thread, with an id nothing here reads."""
    return PersonWrote(incident_id=new_id(), message=SOME_MESSAGE, person_id="some-person-id",
                       text=text)


def a_reading(meaning: Meaning) -> MessageUnderstood:
    return MessageUnderstood(incident_id=new_id(), message=SOME_MESSAGE, meaning=meaning)


def an_offer(offered: type[ResolutionOffered] | type[WithdrawalOffered],
              person_name: str | None = SOME_PERSON) -> ResolutionOffered | WithdrawalOffered:
    """An offer to end the incident, answering words nothing here reads."""
    return offered(incident_id=new_id(), message=SOME_MESSAGE, person_id="some-person-id",
                   person_name=person_name, said="rolled the flag back by hand, we're fine")


def an_offer_expired() -> OfferExpired:
    return OfferExpired(incident_id=new_id(), message=SOME_MESSAGE)


def an_answer(answer: str = "Argus reverted the checkout flag at 10:16") -> QuestionAnswered:
    return QuestionAnswered(incident_id=new_id(), message=SOME_MESSAGE, answer=answer)


def a_weighing(standing: Standing,
                reason: str = "the checkout flag moved at the onset") -> LeadWeighed:
    return LeadWeighed(incident_id=new_id(), message=SOME_MESSAGE, standing=standing,
                       reason=reason)


def a_post_slack_refused(channel: str = "#some-channel",
                          refusal: str = "some_refusal") -> CommunicationFailed:
    """A line Slack would not take, about a kind of line nothing here reads."""
    return CommunicationFailed(incident_id=new_id(), channel=channel, refusal=refusal,
                               about_kind="verdict-reached")


def an_alert() -> Alert:
    return Alert(service=SOME_SERVICE, alert_name=SOME_ALERT_NAME)


def a_joined_alert_that_goes_on_in(incident_id: str) -> JoinedAlertSettled:
    return JoinedAlertSettled(incident_id=new_id(), rule="some-rule",
                              alert_name=SOME_ALERT_NAME,
                              became=JoinedAlertOutcome.STILL_FIRING, taken_up_by=incident_id)


def a_bucket(minute: str) -> MetricBucket:
    """One minute of metrics, with figures nothing here reads."""
    return MetricBucket(
        bucket_id=parse_iso(minute),
        error_rate=0.31,
        p50_ms=120,
        p95_ms=240,
        p99_ms=420,
        request_volume=200,
        memory_used_bytes=440 * 1024**2,
        process_start_time_seconds=1_756_000_000.0,
        cpu_used_cores=0.77,
        cpu_limit_cores=3.0
    )


def a_deploy(revision: str, occurred_at: str) -> ChangeEvent:
    """A deploy of one revision, with a summary nothing here reads."""
    return ChangeEvent(kind=ChangeKind.DEPLOY, occurred_at=parse_iso(occurred_at),
                       reference=revision, summary="dont care")


def a_pull_request() -> OpenedPullRequest:
    return OpenedPullRequest(number=SOME_PR_NUMBER, url=SOME_PR_URL, branch=SOME_BRANCH)


def a_fix_attempt(outcome: FixOutcome,
                   detail: str = "dont care what the node said",
                   pull_request: OpenedPullRequest | None = None,
                   explanation: str | None = None) -> FixAttempted:
    return FixAttempted(incident_id=new_id(), outcome=outcome, pull_request=pull_request,
                        detail=detail, explanation=explanation)


def a_pod(pod: str, accelerator: str | None, started_at: datetime) -> PodPlacement:
    """One pod, on a node nothing here reads."""
    return PodPlacement(
        pod=pod, node="dont-care-node", accelerator=accelerator, started_at=started_at
    )


def a_hypothesis(summary: str = "dont care",
                  rank: int = THE_LEADING_RANK,
                  evidence: list[str] | None = None,
                  incident_id: str | None = None,
                  from_state: str | None = None,
                  to_state: str | None = None,
                  number: int = 1,
                  confidence: float | None = 0.9) -> HypothesisFormed:
    return HypothesisFormed(
        incident_id=incident_id or new_id(),
        hypothesis_id=new_id(),
        summary=summary,
        failure_mode=FailureMode.FEATURE_FLAG_TOGGLE,
        confidence=confidence,
        subject=SOME_FLAG,
        rank=rank,
        number=number,
        from_state=from_state,
        to_state=to_state,
        evidence=[Evidence(claim=cited, at=None) for cited in evidence or []]
    )


def recalled(incident_id: str,
              *tried: tuple[ActionType, str, Verdict]) -> RecalledIncident:
    """An incident memory found, with each action it tried and what that came to."""
    return RecalledIncident(incident_id=incident_id, tried=[
        WhatWasTried(identity=ActionIdentity(action_type=action_type, subject=subject),
                     verdict=verdict)
        for action_type, subject, verdict in tried])

"""Talking to a running Argus stack, and asserting on what it did.

Shared by every e2e test rather than restated in each: an assertion about
"the incident this webhook call created" is the same assertion whichever
scenario is driving it, and two copies drift the moment one is fixed.

Everything here takes the webhook's `httpx2.Response`, because that is what a
`Scenario`'s `when` produces and the only handle a test has on the incident
Argus created for it.
"""

from __future__ import annotations

import os
import time
from collections.abc import Callable, Mapping
from datetime import datetime, timedelta
from http import HTTPStatus as HttpStatus
from pathlib import Path
from typing import Any, Final

import httpx2
import psycopg
from agent_runtime import JUDGE_TOOL_NAME
from alert_source.grafana import (
    ALERT_NAME_LABEL,
    ALERTS,
    GENERATOR_URL,
    LABELS,
    SERVICE_LABEL,
    STARTS_AT,
)
from anthropic_double.clock import instants_in, moved_in
from anthropic_double.recordings import RECORDINGS_DIR, load, load_arrival
from anthropic_double.server import DEFAULT_BASE_URL as ANTHROPIC_DOUBLE_BASE_URL
from argus_testkit import Assertion, all_of
from codefix_agent import FILES_FIELD, SUBMIT_FIX
from core import parse_iso, to_iso, utc_now
from core.models import IncidentStatus
from core.replay import CallType
from fix_contract import FixOutcome
from incident_events import ActionTaken, ChangesRetrieved, FixAttempted, StatusChanged
from incident_record.repository import (
    events,
    hypotheses,
    incidents,
    postmortems,
    replay,
    runs,
    synopses,
)
from incident_record.repository.runs import RunState
from investigation_agent import (
    ANSWER_TOOL,
    CHANGES_TOOL,
    LOGS_TOOL,
    METRICS_TOOL,
    InvestigationSettings,
)
from investigation_contract import FailureMode
from llm_anthropic import (
    CONTENT_KEY,
    INPUT_KEY,
    NAME_KEY,
    TEXT_KEY,
    TEXT_TYPE,
    TOOL_USE_TYPE,
    TOOLS_KEY,
    TYPE_FIELD,
)
from mitigation import MitigationSettings
from mitigation_contract import ROLL_BACK_DEPLOYMENT
from postgres import DatabaseSettings
from postmortem_writing import SUBMIT_TOOL_NAME
from pydantic import JsonValue
from repository_index import IndexSettings
from target_repository import RepositorySettings

from tests.e2e.framework.builders import a_link_to_the_rule
from tests.framework.assertions import (
    some_confidence_was_given,
    the_cause_was_identified_as,
)

# Where the pages answer, and the shop's monitoring posts its alerts.
ARGUS_WEB_BASE_URL = "http://localhost:8000"
# Where the vendors deliver.
ARGUS_WEBHOOKS_BASE_URL = "http://localhost:8001"
TARGET_SERVICE_BASE_URL = "http://localhost:8080"
DATABASE_URL = DatabaseSettings().database_url

# Set to `1` by the sessions that serve the shop through its stand-in.
THE_SHOP_STANDS_IN: Final = "TARGET_SERVICE_DOUBLE"
# The value those sessions set it to. Its counterpart is the
# `TARGET_SERVICE_DOUBLE` entry of `_THE_SHOP_AT_ITS_STAND_IN` in `noxfile.py`,
# which this cannot import - so the two change together or not at all.
THE_SHOP_STANDS_IN_WHEN_SET_TO: Final = "1"

WEBHOOK_PATH = "/webhooks/alerts"

# Where the shop's Grafana answers a rule's state, under the shop's prefix, and
# the state a rule is in once its condition has held for its wait - Grafana's
# own path and vocabulary.
RULE_STATE_PATH: Final = "/grafana/api/prometheus/grafana/api/v1/rules"
_FIRING_RULE_STATE: Final = "firing"

REQUEST_TIMEOUT_SECONDS = 10.0

# How often a case looks again for something the stack does in its own time.
A_POLL_SECONDS: Final = 0.5

# How many times the double serves each answer seeded into it: once, so a
# replay that asks for more than was recorded runs the queue dry and says so.
_SERVED_ONCE: Final = 1

# Where the grounding judge's model double listens: a double of its own, since
# one queue serving the writer and its judge would hand each the other's
# answers. Kept in step with the noxfile's `_GROUNDING_JUDGE_ANTHROPIC_DOUBLE_PORT`
# by hand, as the other addresses here are - and by address rather than by
# `localhost`, as the noxfile addresses it.
GROUNDING_JUDGE_ANTHROPIC_DOUBLE_BASE_URL: Final = "http://127.0.0.1:8088"
# What a set's grounding-judge answers are stored under, ahead of the set's own name.
_GROUNDING_JUDGED: Final = "grounding-judge-"

# An investigation is bounded by `investigation_max_seconds`, but the budget is
# only consulted between turns - a model call already in flight runs to
# completion past it. So the wall-clock worst case is that bound plus one call,
# each one adaptive thinking at high effort. Argus answers in seconds when it is
# confident on the first pass; this is what "the investigation ran out of time"
# looks like, not the expected duration.
GENEROUS_MODEL_CALL_SECONDS = 90
INVESTIGATION_TIMEOUT_SECONDS = int(
    InvestigationSettings().investigation_max_seconds + GENEROUS_MODEL_CALL_SECONDS
)
MITIGATION_TIMEOUT_SECONDS = (
    INVESTIGATION_TIMEOUT_SECONDS
    + MitigationSettings().mitigation_verification_timeout_seconds
)

# A walk tries its candidates one at a time, and each one waits out the
# verification window before it can be called refuted - so an incident Argus
# does not solve on its first guess costs several of those windows, not one.
#
# Sized for a single round's worth of candidates rather than for the worst case
# the settings permit (every round, every candidate), which would be forty
# minutes of a suite sitting on a failure before reporting it. A run that
# somehow exceeds this is a slow failure either way; a bound nobody waits for is
# not a safety net.
WALK_TIMEOUT_SECONDS = int(
    INVESTIGATION_TIMEOUT_SECONDS
    + InvestigationSettings().investigation_max_candidates
    * MitigationSettings().mitigation_verification_timeout_seconds
)

# How long the catch-up loop is given to notice a gap in the index and close it.
# Several of its own intervals plus room for the pass itself: the loop can go to
# sleep the moment the gap opens - a push arriving, or the row emptied between
# cases - so one interval is the wait before it even looks.
THE_INDEX_CATCHES_UP_SECONDS: Final = int(
    IndexSettings().repository_index_interval_seconds * 3 + 60
)

# The recordings that answer for the model, by the case each one is of. What is
# on disk is this name under the prefix `stored_as` below applies - a recording
# belongs to a mode as much as to a case.
RECORDED_FLAG_TOGGLE = "feature-flag-toggle"
RECORDED_BAD_DEPLOYMENT = "bad-deployment"
RECORDED_FALLBACK_DISABLED = "fallback-disabled"
RECORDED_ABSENCE_OF_EVIDENCE = "no-evidence"
RECORDED_ALARM_DISPROVEN = "alarm-disproven"
# The flag toggle, reported over by a person part of the way through it.
RECORDED_RESOLVED_FROM_THE_PAGE = "flag-toggle-resolved-from-the-page"
RECORDED_RESOLVED_IN_PAGERDUTY = "flag-toggle-resolved-in-pagerduty"
RECORDED_RESOLVED_FROM_SLACK = "flag-toggle-resolved-from-slack"
RECORDED_FLAG_TOGGLE_RED_HERRING = "flag-toggle-red-herring"
# The red herring again, in a world where an earlier incident already tried
# its flag: the record it is walked and written up from holds the recall.
RECORDED_FLAG_TOGGLE_RED_HERRING_REMEMBERED = "flag-toggle-red-herring-remembered"
RECORDED_FLAG_TOGGLE_UNCORROBORATED = "flag-toggle-uncorroborated"
# The flag toggle again, whole, in a world staged around it differently:
# somebody paged for it, or another flag switched on beside it. Each has a
# write-up of its own, since the record each is written from is not the plain
# one's.
RECORDED_FLAG_TOGGLE_PAGED = "flag-toggle-paged"
# The paged world again, with each responder's title published, so the response
# is priced. A world of its own because the synopsis names what the responders'
# time cost only where it was priced, so one answer cannot serve both worlds.
RECORDED_FLAG_TOGGLE_PRICED = "flag-toggle-priced"
RECORDED_FLAG_TOGGLE_BESIDE_ANOTHER = "flag-toggle-beside-another"
RECORDED_RESOURCE_LEAK = "resource-leak"
RECORDED_UPSTREAM_DEPENDENCY_FAILURE = "upstream-dependency-failure"
RECORDED_CACHE_MISCONFIGURED = "cache-misconfigured"
RECORDED_SLOW_CANARY_ROLLOUT = "slow-canary-rollout"
RECORDED_PRICING_SERVICE_DEGRADED = "pricing-service-degraded"
RECORDED_CPU_SATURATION = "cpu-saturation"
RECORDED_AUTOSCALER_FLAPPING = "autoscaler-flapping"
RECORDED_HALF_FINISHED_ROLLOUT = "half-finished-rollout"
RECORDED_SILENT_DATA_CORRUPTION = "silent-data-corruption"
RECORDED_CONTROL_PLANE_UNREACHABLE = "control-plane-unreachable"
RECORDED_MONITORING_BLIND_SPOT = "monitoring-blind-spot"
RECORDED_MONITORING_CONFIGURATION_DRIFT = "monitoring-configuration-drift"
RECORDED_STATE_DIVERGENCE = "cache-failed-over"
RECORDED_UNDATED_STATE_DIVERGENCE = "cache-failed-over-undated"
RECORDED_DEPLOY_CAUSED_CORRUPTION = "monthly-totals-falling-behind"
RECORDED_FLAG_REVERT_LEAVES_A_FLAP = "flag-revert-leaves-a-flap"
RECORDED_OUTPUT_QUALITY_DEGRADATION = "categoriser-model-upgraded"
RECORDED_ACCELERATOR_HETEROGENEITY = "scorer-replica-rescheduled"
# Two flags changed at once, and somebody in the thread saying which one it is:
# before the walk has started, and while the Investigator waits on its first turn.
RECORDED_LEAD_BEFORE_THE_WALK = "competing-flag-changes-lead-before-the-walk"
RECORDED_LEAD_MID_INVESTIGATION = "competing-flag-changes-lead-mid-investigation"

# Which of those walks has to come back with a patch. Declared once, here,
# because two things need it and would otherwise each keep a list: the recorder,
# which refuses to store a walk that was supposed to propose a fix and did not,
# and the grader, which would otherwise report a scenario that quietly stopped
# proposing one as having nothing to grade.
#
# A scenario is absent from this either because its cause is not in the code -
# a misconfigured cache is rolled back, not patched - or because there is no
# cause at all to find. Absence is a statement, not an oversight, which is why
# the set is spelled out rather than derived from what the corpus happens to
# hold today.
THE_RECORDINGS_THAT_MUST_CARRY_A_FIX = frozenset({
    RECORDED_FLAG_TOGGLE,
    RECORDED_FLAG_TOGGLE_PAGED,
    RECORDED_FLAG_TOGGLE_BESIDE_ANOTHER,
    RECORDED_RESOURCE_LEAK,
    RECORDED_FLAG_TOGGLE_PRICED,
    RECORDED_MONITORING_CONFIGURATION_DRIFT,
    RECORDED_OUTPUT_QUALITY_DEGRADATION,
    RECORDED_ACCELERATOR_HETEROGENEITY
})

# Not arbitrary! the Target Service names itself in its own log
THE_SERVICE_NAME = "io-shop"

# The read tier's names for the two reads the write-up makes: a call is filed by
# the name its server serves it under, which for the metrics is not the name a
# model asks for them by (`METRICS_TOOL`).
_METRICS_SUMMARY_TOOL: Final = "get_metrics_summary"
_ALERT_RULE_TOOL: Final = "get_alert_rule"

# The reads that take a window, whose bounds a replay can move by how late
# their question arrived. Named rather than every tool but the answers, so an
# answer tool added tomorrow keeps the world's one shift without anyone
# remembering to list it.
_THE_READS_THAT_TAKE_A_WINDOW: Final = frozenset({
    METRICS_TOOL,
    LOGS_TOOL,
    CHANGES_TOOL
})

# The extension a set's capture instant is stored under, beside the recordings.
ANCHOR_SUFFIX: Final = ".anchor"


def stored_as(recording: str) -> str:
    """The name this run's `CODE_SEARCH` keeps `recording` under.

    A mode is not a label on a recording - it is the world the recording was
    captured in. Under `grep` the read tier registers no retrieval-by-meaning
    tool at all, so a walk captured under `both` asked questions this stack
    cannot be asked, and answers them by calling a tool that was never offered.
    The double is a queue seeded by name and never inspects the request, so it
    would serve every one of those answers and the failure would read as an
    agent bug.

    Read from settings rather than taken as an argument, because nothing in a
    case chooses it: the session that brought this stack up set `CODE_SEARCH`,
    and the index pass, the read tier, the worker and this process all answer
    to that one setting.
    """
    return f"{RepositorySettings().code_search.value}-{recording}"


def grounding_judged_as(stored: str) -> str:
    """The name the grounding judge's answers for the set `stored` are kept
    under - beside the set, served by the grounding judge's own double."""
    return f"{_GROUNDING_JUDGED}{stored}"


def argus_is_triggered_with_alert(
    payload: dict[str, Any],
    *, a_false_alarm: bool = False
) -> Callable[[], httpx2.Response]:
    """Fires the alert, and waits for everything it starts.

    The wait is the whole incident, not a round trip: the webhook runs the graph
    in-process and answers only once it has finished. That used to mean one
    investigation, and it now means the walk - every candidate tried, each with
    its own verification window, and a fresh investigation between rounds. So
    this waits on the walk's budget rather than the investigation's; waiting on
    the shorter one fails the *client* while Argus is still working, which reads
    like a hung stack and is not one.

    The payload goes out naming the rule the staged scenario trips, as Grafana's
    webhook names the rule that fired. Asked of the shop when the alert is sent
    rather than written into the case: which rule a scenario trips is the
    fixture's to say, and a uid copied here would be a second copy of it.

    And stamped with when it was sent, unless the case gave it a moment of its
    own - not when the case built it, which is before the scenario was seeded,
    by as long as the seed waited. Not sent until the staged rule is firing:
    Grafana sends nothing for a rule that has not yet held its condition for
    its wait, and an alert sent sooner carries a firing that never happened,
    which Argus reads as the condition having held before an onset it measured.

    `a_false_alarm` is for the case that sends an alert no rule would, on
    purpose - the alarm Argus is meant to find the metrics contradict. It goes
    out at once, since there is no firing to wait for.
    """
    def step() -> httpx2.Response:
        rule_uid = _the_staged_rule()
        if rule_uid is not None and not a_false_alarm:
            the_rule_is_firing(rule_uid)

        return httpx2.post(
            f"{ARGUS_WEB_BASE_URL}{WEBHOOK_PATH}",
            json=_stamped_now(_linking_to(rule_uid, payload)),
            timeout=WALK_TIMEOUT_SECONDS
        )

    return step


def _the_staged_rule() -> str | None:
    """The uid of the rule the staged scenario trips, or `None` where nothing
    is staged."""
    response = httpx2.get(
        f"{TARGET_SERVICE_BASE_URL}/scenario/status", timeout=REQUEST_TIMEOUT_SECONDS
    )
    response.raise_for_status()
    rule_uid: str | None = response.json()["rule_uid"]
    return rule_uid


def the_rule_is_firing(rule_uid: str) -> None:
    """Waits until the shop's Grafana says `rule_uid` is firing - asked through
    Grafana's own API, as Argus asks it - which is when Grafana would send the
    alert.

    Public because the recording script sends its alerts the same way: a
    recording captured from an alert sent sooner than a replay sends it is a
    walk anchored on a different instant, and every brief built from it differs.

    Firing, not merely "not pending": a rule is also inactive before its first
    evaluation over a departed minute, and between pendings on a rule that
    flaps, and an alert sent from either is a firing that never happened.

    Bounded by the rule's own wait and two evaluations of its group, both read
    off the first answer: one for the first departed minute to close and be
    evaluated, one of slack for the evaluation itself. A rule not firing by
    then is one the scenario did not hold, and the case fails rather than send.
    """
    groups = _the_rule_state(rule_uid)
    deadline = time.monotonic() + max(
        2 * group["interval"] + rule["duration"]
        for group in groups
        for rule in group["rules"]
    )

    while not _is_firing(groups):
        if time.monotonic() >= deadline:
            raise AssertionError(
                f"Expected the staged rule [{rule_uid}] to be firing within its own "
                f"wait and two evaluations, and the shop's Grafana still says it is "
                f"[{_the_states(groups)}]: Grafana would not have sent this alert, "
                f"because the scenario has not held the rule's condition for its wait."
            )

        time.sleep(A_POLL_SECONDS)
        groups = _the_rule_state(rule_uid)


def _the_rule_state(rule_uid: str) -> list[dict[str, Any]]:
    """The rule groups the shop's Grafana answers for `rule_uid`."""
    response = httpx2.get(
        f"{TARGET_SERVICE_BASE_URL}{RULE_STATE_PATH}",
        params={"rule_uid": rule_uid},
        timeout=REQUEST_TIMEOUT_SECONDS
    )
    response.raise_for_status()
    groups: list[dict[str, Any]] = response.json()["data"]["groups"]
    return groups


def _is_firing(groups: list[dict[str, Any]]) -> bool:
    return any(
        rule["state"] == _FIRING_RULE_STATE for group in groups for rule in group["rules"]
    )


def _the_states(groups: list[dict[str, Any]]) -> str:
    return ", ".join(rule["state"] for group in groups for rule in group["rules"])


def _linking_to(rule_uid: str | None, payload: dict[str, Any]) -> dict[str, Any]:
    """The payload with every alert in it linking to `rule_uid`, or the
    payload as it is where nothing is staged.

    In the link, because that is the one place Grafana's webhook names the rule
    that fired - its payload has no field of its own for it.
    """
    if rule_uid is None:
        return payload

    return {
        **payload,
        ALERTS: [
            {**alert, GENERATOR_URL: a_link_to_the_rule(rule_uid)}
            for alert in payload[ALERTS]
        ]
    }


def _stamped_now(payload: dict[str, Any]) -> dict[str, Any]:
    """The payload with every alert the case gave no moment of its own
    stamped as starting now."""
    now = to_iso(utc_now())

    return {
        **payload,
        ALERTS: [{STARTS_AT: now, **alert} for alert in payload[ALERTS]]
    }


def the_shop_raises_its_own_alert() -> Callable[[], httpx2.Response]:
    """Asks the shop's monitoring to page Argus, instead of posting a payload.

    The one case where the alert cannot be built here. Every other alert in
    this directory is a rule firing on a series, and its payload carries
    nothing the test does not already know - so assembling it locally is
    honest. This one's carries a finding: how many stored totals disagree with
    the purchases behind them, by how much, and when the oldest of them was
    written. Only the shop's own check can produce that, and a payload written
    here would be the test telling Argus what the check found.

    Waits on the walk for the reason the webhook call does, and by the same
    route: the shop holds this request open until Argus's webhook answers, so
    the whole incident runs inside it.
    """
    def step() -> httpx2.Response:
        return httpx2.post(
            f"{TARGET_SERVICE_BASE_URL}/monitoring/alert",
            timeout=WALK_TIMEOUT_SECONDS
        )

    return step


def incident_id_from(response: httpx2.Response) -> str:
    incident_id = response.json().get("incident_id")

    if not incident_id:
        raise AssertionError(f"No incident_id in response: [{response.text}].")

    return str(incident_id)


def argus_returns_status(expected_status: int | HttpStatus) -> Assertion[httpx2.Response]:
    def assertion(response: httpx2.Response) -> bool:
        if response.status_code != expected_status:
            raise AssertionError(
                f"Expected status [{expected_status}], but got [{response.status_code}]."
            )

        return True

    return assertion


def cause_identified_as(expected: FailureMode) -> Assertion[httpx2.Response]:
    """The cause Argus settled on, and that it said how sure it was.

    One assertion for what a case asks of the hypothesis. A confidence is how the
    domain says a cause was determined at all - `no_cause_was_determined` holds the
    two absent together - so it is asserted with the mode rather than beside it.
    Both halves are the domain assertions in `tests/framework`, applied to the
    incident's hypothesis, so they stay shared with the eval and integration tiers
    rather than being restated against a database row here.
    """
    def assertion(response: httpx2.Response) -> bool:
        incident_id = incident_id_from(response)

        with psycopg.connect(DATABASE_URL) as conn:
            each_rounds_best = [candidate for candidate
                                in hypotheses.get_all_by_incident(conn, incident_id)
                                if candidate.rank == 1]

        if not each_rounds_best:
            raise AssertionError(f"No hypothesis found for incident [{incident_id}].")

        return all_of(
            the_cause_was_identified_as(expected),
            some_confidence_was_given()
        )(each_rounds_best[-1])

    return assertion


def argus_ended_with_status(expected_status: IncidentStatus) -> Assertion[httpx2.Response]:
    def assertion(response: httpx2.Response) -> bool:
        incident_id = incident_id_from(response)

        _unless_its_walk_failed(incident_id)

        with psycopg.connect(DATABASE_URL) as conn:
            incident = incidents.get(conn, incident_id)

        if incident is None:
            raise AssertionError(f"No incident found with id [{incident_id}].")

        if incident.status != expected_status:
            raise AssertionError(
                f"Expected incident [{incident_id}] to be [{expected_status}], "
                f"got [{incident.status}]."
            )

        return True

    return assertion


class TheWalkFailed(Exception):
    """A case's walk ended in a failed run, so nothing it waits for will come.

    Not an `AssertionError`, deliberately: `eventually` retries those until its
    deadline, and a run the worker marked failed is never taken up again - so a
    case waiting on one sat out the whole walk timeout before saying anything.
    Raised as anything else, it ends the wait at once, with the reason.
    """


def _unless_its_walk_failed(incident_id: str) -> None:
    """Raises `TheWalkFailed`, quoting why, where the incident's run failed."""
    with psycopg.connect(DATABASE_URL) as conn:
        run = runs.get_run_for_incident(conn, incident_id)

    if run is not None and run.state is RunState.FAILED:
        raise TheWalkFailed(
            f"The walk of incident [{incident_id}] failed, so it will never end "
            f"where this case expects: {run.failure_reason}"
        )


def argus_went_through_statuses(*expected: IncidentStatus) -> Assertion[httpx2.Response]:
    """Every status the incident entered, in order, as it published them.

    Read from the account rather than from a table of transitions: the move and
    the sentence about it are one write now, and the acknowledgement is not
    among them - Argus having the alert adds nowhere for the incident to go, so
    it is published as the alert arriving and the first transition is a worker
    picking it up.
    """
    def assertion(response: httpx2.Response) -> bool:
        incident_id = incident_id_from(response)

        with psycopg.connect(DATABASE_URL) as conn:
            recorded = events.get_by_incident(conn, incident_id)

        actual = [event.to_status for event in recorded
                  if isinstance(event, StatusChanged)]

        if actual != list(expected):
            raise AssertionError(
                f"Expected status transitions {[str(status) for status in expected]}, "
                f"got {actual}."
            )

        return True

    return assertion


def investigation_finds_a_deployment_change() -> Assertion[httpx2.Response]:
    """That the change channel answered, and answered with something.

    The one assertion that makes the Argo CD path load-bearing, since a cause
    can be named right without it. A `ChangesRetrieved` carrying an empty list is
    a channel that was asked and found nothing, which is a different fact
    about the world and cannot stand in for the deploy being visible - so what
    is checked is that at least one change reached the incident, never how
    many or which.

    Read from the incident's own events rather than from the hypothesis,
    because a model can name a deploy it inferred from prose. This is the
    record of the adapter having actually fetched one.
    """
    def assertion(response: httpx2.Response) -> bool:
        incident_id = incident_id_from(response)

        with psycopg.connect(DATABASE_URL) as conn:
            recorded = events.get_by_incident(conn, incident_id)

        retrieved = [event for event in recorded if isinstance(event, ChangesRetrieved)]
        if not any(event.changes for event in retrieved):
            raise AssertionError(
                f"Expected the change channel to have answered with at least one "
                f"change, and it published {len(retrieved)} retrieval(s) carrying "
                f"{[len(event.changes) for event in retrieved]}."
            )

        return True

    return assertion


def argus_took_a_rollback_of(application: str) -> Assertion[httpx2.Response]:
    """Read from the incident's own account rather than from the platform.

    What the platform was asked is a fact about the fixture; what Argus decided
    to do is the thing under test. A rollback has no direction - there is no
    switch to have been thrown, and where it went is "the revision before" by
    construction - so the event says so by leaving it absent, and one claiming a
    direction would describe a different action from the one taken.

    Shared by the two cases that end this way, which is the point of it being
    one assertion. A value deployed into a broken state and a revision that made
    every page slower are told apart by the evidence and by the fix left
    afterwards, never by what is done about them now - so a copy per case would
    be two spellings of a single claim.
    """
    def assertion(response: httpx2.Response) -> bool:
        incident_id = incident_id_from(response)
        taken = [
            event for event in _the_incidents_events(incident_id)
            if isinstance(event, ActionTaken)
        ]

        if not taken:
            raise AssertionError(
                f"Incident [{incident_id}] took no action at all, so nothing "
                f"was ever put to the question."
            )

        rollbacks = [
            event for event in taken
            if event.action_type == ROLL_BACK_DEPLOYMENT
            and event.subject == application
        ]

        if not rollbacks:
            raise AssertionError(
                f"Expected a rollback of [{application}], and what was taken "
                f"was {[(event.action_type, event.subject) for event in taken]}."
            )

        if rollbacks[-1].enabled is not None:
            raise AssertionError(
                f"Expected a rollback to carry no direction, and it reported "
                f"[{rollbacks[-1].enabled}] - which tells a later round a "
                f"switch was thrown."
            )

        return True

    return assertion


def argus_proposed_a_fix() -> Assertion[httpx2.Response]:
    """Code-Fix opened something, on any attempt rather than the last.

    For the cases a mitigation ends without resolving: the action bought the
    service back and the cause is still in the code, so the walk carries on to
    Code-Fix. Any attempt rather than the last, since a later round may ask again.
    """
    def assertion(response: httpx2.Response) -> bool:
        incident_id = incident_id_from(response)
        attempts = [
            event for event in _the_incidents_events(incident_id)
            if isinstance(event, FixAttempted)
        ]

        if not any(attempt.outcome is FixOutcome.PROPOSED for attempt in attempts):
            raise AssertionError(
                f"Expected Code-Fix to have proposed a fix for incident "
                f"[{incident_id}], since the cause is still in the code. It "
                f"reported {[(attempt.outcome, attempt.detail) for attempt in attempts]}."
            )

        return True

    return assertion


def argus_proposed_no_fix() -> Assertion[httpx2.Response]:
    """Code-Fix opened nothing, on any attempt.

    For the cases where any pull request is a wrong one: a person may merge
    what Argus proposes, so a wrong proposal costs more than none.
    """
    def assertion(response: httpx2.Response) -> bool:
        incident_id = incident_id_from(response)
        proposed = [
            event for event in _the_incidents_events(incident_id)
            if isinstance(event, FixAttempted) and event.outcome is FixOutcome.PROPOSED
        ]

        if proposed:
            raise AssertionError(
                f"Expected Code-Fix to propose nothing for incident "
                f"[{incident_id}], and it proposed "
                f"{[attempt.pull_request for attempt in proposed]}."
            )

        return True

    return assertion


def _the_incidents_events(incident_id: str) -> list[Any]:
    """Everything the walk published for one incident, in the order it happened.

    A local reading rather than `world.the_incidents_events`, which is the same
    query: that module imports this one, so calling it from here would close the
    cycle.
    """
    with psycopg.connect(DATABASE_URL) as conn:
        return events.get_by_incident(conn, incident_id)


def argus_registered_an_incident_for_the_alert(
    alert_payload: dict[str, Any]
) -> Assertion[httpx2.Response]:
    """The alert reached the database in Argus's own shape.

    The absent `labels` key is the point: a vendor's nesting must not survive
    past the webhook adapter (spec §7.9, §25).
    """
    def assertion(response: httpx2.Response) -> bool:
        incident_id = incident_id_from(response)
        alert = alert_payload[ALERTS][0]

        # The column as it was stored, rather than the model read from it and
        # dumped again: a key the model drops on the way in is the thing looked
        # for, and a read through it would never see one.
        with psycopg.connect(DATABASE_URL) as conn:
            row = conn.execute("SELECT alert_payload FROM incident WHERE id = %s",
                               (incident_id,)).fetchone()

        if row is None:
            raise AssertionError(f"No incident found with id [{incident_id}].")

        alert_in_db = row[0]
        expected_service = alert[LABELS][SERVICE_LABEL]
        actual_service = alert_in_db["service"]
        expected_alert_name = alert[LABELS][ALERT_NAME_LABEL]
        actual_alert_name = alert_in_db["alert_name"]

        if actual_service != expected_service:
            raise AssertionError(
                f"Expected service [{expected_service!r}], got [{actual_service!r}]."
            )

        if actual_alert_name != expected_alert_name:
            raise AssertionError(
                f"Expected alert_name [{expected_alert_name!r}], got [{actual_alert_name!r}]."
            )

        if LABELS in alert_in_db:
            raise AssertionError(
                f"Expected alert_payload to not leak Grafana's raw 'labels' "
                f"nesting: [{alert_in_db!r}]."
            )

        return True

    return assertion


def argus_created_a_postmortem_for_the_incident() -> Assertion[httpx2.Response]:
    def assertion(response: httpx2.Response) -> bool:
        incident_id = incident_id_from(response)
        _unless_its_walk_failed(incident_id)

        with psycopg.connect(DATABASE_URL) as conn:
            postmortem = postmortems.get_by_incident(conn, incident_id)

        if postmortem is None:
            raise AssertionError(f"No postmortem exists for incident [{incident_id}].")

        _its_overview_was_written(incident_id)

        # What separates a real postmortem from the stub that stood here: prose
        # the model wrote about this incident, and a token count only the
        # replay log could have supplied.
        if not postmortem.root_cause or not postmortem.executive_summary:
            raise AssertionError(
                f"Postmortem for [{incident_id}] carries no prose: "
                f"root cause [{postmortem.root_cause!r}], "
                f"summary [{postmortem.executive_summary!r}].")

        if postmortem.tokens_spent is None:
            raise AssertionError(
                f"Postmortem for [{incident_id}] reports no tokens spent, so nothing "
                f"counted what the incident cost.")

        spent_to_the_write_up = _tokens_spent_to_the_write_up(incident_id)

        if postmortem.tokens_spent != spent_to_the_write_up:
            raise AssertionError(
                f"Postmortem for [{incident_id}] reports [{postmortem.tokens_spent}] "
                f"tokens spent, and its replay log adds up to "
                f"[{spent_to_the_write_up}] to the end of its write-up.")

        return True

    return assertion


def argus_wrote_a_postmortem() -> Assertion[httpx2.Response]:
    """The row exists, and nothing about what it says.

    The one thing about a postmortem worth waiting for. It is written in a
    single insert and never updated, so every figure on it is settled the
    instant it appears - polling one that is already there for another ten
    minutes asks a question whose answer cannot change, and turns a case that
    failed in seconds into a shard that takes half an hour.

    So a suite waits on this and asserts the contents once, rather than
    retrying the contents until a deadline that only the absent row deserved.

    And the executive synopsis's overview after it, the walk's last word, for
    the same reason: one insert, and the absent row is what deserves the wait.

    And what the write-up read of the service is in the replay log
    (`_what_the_write_up_read_was_logged`), there before the row is.
    """
    def assertion(response: httpx2.Response) -> bool:
        incident_id = incident_id_from(response)
        _unless_its_walk_failed(incident_id)

        with psycopg.connect(DATABASE_URL) as conn:
            postmortem = postmortems.get_by_incident(conn, incident_id)

        if postmortem is None:
            raise AssertionError(f"No postmortem exists for incident [{incident_id}].")

        _what_the_write_up_read_was_logged(incident_id)
        _its_overview_was_written(incident_id)

        return True

    return assertion


def _what_the_write_up_read_was_logged(incident_id: str) -> None:
    """Raises unless the metrics and the alert rule the postmortem was written
    from are in the incident's replay log.

    Asked of the stack because no suite runs the worker's `main`, where what
    keeps the receipts is built, and a row that could not be written costs a
    warning and nothing else.

    The write-up's own reads, told from everybody else's: it alone asks for the
    metrics between two times it names, where an investigation anchors its read
    on the alert and a mitigation takes the window the tier serves. The rule is
    read after them, where the alert named one.
    """
    with psycopg.connect(DATABASE_URL) as conn:
        incident = incidents.get(conn, incident_id)
        asked = [entry for entry in replay.get_by_incident(conn, incident_id)
                 if entry.call_type == CallType.MCP]

    if incident is None:
        raise AssertionError(f"No incident found with id [{incident_id}].")

    over_a_window = [position for position, entry in enumerate(asked)
                     if entry.target == _METRICS_SUMMARY_TOOL and _names_a_window(entry.request)]

    if not over_a_window:
        raise AssertionError(
            f"Expected the metrics the postmortem for [{incident_id}] was written from to be "
            f"in the replay log, got {[entry.target for entry in asked]} and no "
            f"[{_METRICS_SUMMARY_TOOL}] over a window it named."
        )

    read_after = [entry.target for entry in asked[over_a_window[-1] + 1:]]

    if incident.alert.rule is not None and _ALERT_RULE_TOOL not in read_after:
        raise AssertionError(
            f"Expected the alert rule the postmortem for [{incident_id}] was written from to "
            f"be in the replay log after its metrics, got {read_after}."
        )


def _names_a_window(request: Mapping[str, JsonValue]) -> bool:
    """Whether a recorded call was asked with the time its window begins."""
    arguments = request.get("arguments")

    return isinstance(arguments, dict) and arguments.get("window_start") is not None


def _its_overview_was_written(incident_id: str) -> None:
    """Raises unless the incident's executive overview was written.

    An overview given up leaves a reason and the walk goes on: a replay with no
    answer recorded for it ends like any other. So a recording that no longer
    matches is said here, by the case, rather than by a walk that fails.
    """
    with psycopg.connect(DATABASE_URL) as conn:
        synopsis = synopses.get_by_incident(conn, incident_id)

    if synopsis is None:
        raise AssertionError(f"No executive synopsis exists for incident [{incident_id}].")
    if synopsis.overview is None:
        raise AssertionError(
            f"The executive overview for incident [{incident_id}] was given up, "
            f"because [{synopsis.withheld_because}].")


def the_model_answers_from(recording: str,
                           *,
                           less_code_fix: bool = False,
                           less_postmortem: bool = False) -> Callable[[], bool]:
    """A `given` step naming the stored answers the model gives for this case.

    The counterpart to seeding the Target Service's scenario: one says what the
    service did, the other says what the model said about it. Both are
    stand-ins, so both are arranged in the test rather than one being supplied
    invisibly by a fixture - and a case wanting a mismatched pair (a deploy
    scenario the model finds nothing in) can write one.

    Answers, plural, because one incident is several calls. A walk investigates,
    has its first candidate refuted, and investigates again carrying that
    refutation - and the real model answers those differently, which is the
    whole reason a second candidate is ever reached. A single answer repeated
    made the replayed run re-derive its first verdict, refuse to act twice on
    the same subject, and escalate: the free suite reported a pass on a walk
    that had never walked. Recording already captures the set - `name`,
    `name-2`, `name-3` - so the answers were always there to serve; nothing
    served them in order.

    Every answer is served once, in order. Nothing repeats: the postmortem's
    answer sits behind the verdict, and a seed that answered twice would park
    at the head of the queue and hand the verdict to the call that comes after
    it. A replay that wants more answers than were recorded therefore runs the
    queue dry and fails saying so, rather than quietly re-deriving the walk it
    already took.

    Resets first, because a seed from an earlier case answers until it is
    cleared, and a test whose verdict came from the previous test's recording
    is worse than a failing one.

    Against `nox -s e2e` this seeds a double nothing is pointed at, and is
    harmlessly ignored - which is what lets one set of cases serve both the
    paid path and the replayed one.

    `less_code_fix` leaves Code-Fix's answers out, for a walk that never reaches
    Code-Fix because a person resolved the incident first. The double serves in
    order and never looks at the request, so those answers left in would be
    handed to the postmortem.

    `less_postmortem` leaves the write-up out, for re-recording the postmortem
    alone: everything before it replays, rebased as any replay is, and the
    double forwards the one call nothing answers to the real model.

    The grounding judge's answers too, into its own double, from the set
    beside the walk's (`grounding_judged_as`). Not with `less_postmortem`: a
    write-up recorded afresh is judged afresh, and whoever records it arms the
    grounding judge's double to record.
    """
    def step() -> bool:
        with httpx2.Client(base_url=ANTHROPIC_DOUBLE_BASE_URL,
                           timeout=REQUEST_TIMEOUT_SECONDS) as control:
            control.post("/double-control/reset").raise_for_status()
            _seed_the_answers(control, recording, less_code_fix=less_code_fix,
                              less_postmortem=less_postmortem)
        if not less_postmortem:
            _seed_the_grounding_judge(recording)

        return True

    return step


def the_model_is_held() -> Callable[[], bool]:
    """A `given` step: the walk's first call to the model waits at the double
    until the case answers it with `the_held_model_answers_from`.

    For a case whose order is the point. Seeded up front, the walk runs at its
    own pace, and anything the case has to do first - a person writing in the
    thread - races it; held, the walk cannot take a step the case has not let
    it take, however fast it runs.

    Resets first, for `the_model_answers_from`'s reason.
    """
    def step() -> bool:
        with httpx2.Client(base_url=ANTHROPIC_DOUBLE_BASE_URL,
                           timeout=REQUEST_TIMEOUT_SECONDS) as control:
            control.post("/double-control/reset").raise_for_status()
            control.post("/double-control/hold").raise_for_status()

        return True

    return step


def the_held_model_answers_from(recording: str, *,
                                less_code_fix: bool = False) -> Callable[[], bool]:
    """The answers `the_model_answers_from` would seed, handed to a model that
    `the_model_is_held` - and the held call is the first to take one.

    Without the reset: a reset ends the hold by refusing the call it holds,
    which would fail the walk this exists to let go.
    """
    def step() -> bool:
        _seed_the_grounding_judge(recording)
        with httpx2.Client(base_url=ANTHROPIC_DOUBLE_BASE_URL,
                           timeout=REQUEST_TIMEOUT_SECONDS) as control:
            _seed_the_answers(control, recording, less_code_fix=less_code_fix)
            control.post("/double-control/release").raise_for_status()

        return True

    return step


def the_held_call_arrived() -> None:
    """Waits until the walk's first call to the model is at the double, held.

    For a case that has to act after the walk has asked its first question and
    before it hears the answer: the opening has gone out without what the case
    does next, and whatever the walk reads before its second call - a lead in
    the thread - is there when it reads it.

    Bounded by an investigation, the outside of how long a walk may take to
    ask anything at all.
    """
    deadline = time.monotonic() + INVESTIGATION_TIMEOUT_SECONDS

    while time.monotonic() < deadline:
        answered = httpx2.get(f"{ANTHROPIC_DOUBLE_BASE_URL}/double-control/state",
                              timeout=REQUEST_TIMEOUT_SECONDS)
        answered.raise_for_status()

        if answered.json()["held"]:
            return

        time.sleep(A_POLL_SECONDS)

    raise AssertionError(
        f"The walk asked its model nothing within [{INVESTIGATION_TIMEOUT_SECONDS}s], "
        f"so there was no first turn for the case to come between."
    )


def _seed_the_answers(control: httpx2.Client,
                      recording: str,
                      *, less_code_fix: bool,
                      less_postmortem: bool = False) -> None:
    """Queues every answer recorded for this case, in order, each once."""
    stored = stored_as(recording)
    _unless_the_shop_drew_another_world(stored)
    shift = how_far_the_world_has_moved_since(stored)
    answers = the_answers_recorded_for(stored, control)

    if less_code_fix:
        answers = _less_code_fix(answers)

    if less_postmortem:
        answers = _less_postmortem(answers)

    _queue(control, answers, shift, load_arrival(stored))


def _seed_the_grounding_judge(recording: str) -> None:
    """Queues every answer the grounding judge gave for this case, in order,
    each once - rebased as the walk's are, since a flag quotes the write-up,
    and the write-up the judge reads is the rebased one.

    Resets the grounding judge's double first, for `the_model_answers_from`'s
    reason.
    A set recorded before the judge existed has no answers of its own and is
    seeded none: the judge then answers nothing, and the walk logs that it
    did not.
    """
    stored = stored_as(recording)
    shift = how_far_the_world_has_moved_since(stored)

    with httpx2.Client(base_url=GROUNDING_JUDGE_ANTHROPIC_DOUBLE_BASE_URL,
                       timeout=REQUEST_TIMEOUT_SECONDS) as control:
        control.post("/double-control/reset").raise_for_status()
        state = control.get("/double-control/state")
        state.raise_for_status()
        judged = grounding_judged_as(stored)
        answers = sorted((name for name in state.json().get("available_recordings", [])
                          if name == judged or _is_a_later_answer_of(name, judged)),
                         key=_the_order_it_was_answered_in)
        _queue(control, answers, shift)


def _queue(control: httpx2.Client,
           answers: list[str],
           shift: timedelta | None,
           walk_began: datetime | None = None) -> None:
    """Seeds each answer once, in order - rebased by `shift`, where the world
    has moved since it was recorded.

    `walk_began` is when the set's first question arrived while it was
    recorded, where that was kept. Given, an answer whose own arrival was kept
    is seeded with when its question is expected in this run, and with the
    times in its reads that move by however much later than that it comes -
    see `_the_times_that_move_on_arrival`.
    """
    for answered_once in answers:
        control.post(
            "/double-control/seed",
            json={"recording": answered_once, "repeat": _SERVED_ONCE}
            if shift is None
            else _a_rebased_seed(answered_once, shift, walk_began)
        ).raise_for_status()


def _a_rebased_seed(answered_once: str,
                    shift: timedelta,
                    walk_began: datetime | None) -> dict[str, Any]:
    """One recorded answer as a seed in this run's world - and, where its
    arrival was kept, with what moves when it is served."""
    body = rebased(load(answered_once), shift)
    seed: dict[str, Any] = {"body": body, "recorded_as": answered_once,
                            "repeat": _SERVED_ONCE}
    arrived = load_arrival(answered_once)

    if walk_began is None or arrived is None:
        return seed

    moves = _the_times_that_move_on_arrival(body, walk_began + shift)

    if not moves:
        return seed

    return {**seed, "arrives_at": (arrived + shift).isoformat(), "moves_on_arrival": moves}


def _the_times_that_move_on_arrival(body: dict[str, Any], walk_began: datetime) -> list[str]:
    """The times in a rebased answer's reads that the double moves again as it
    serves the answer, by how late its question arrived.

    The world's times move by the one shift between the two seedings, and that
    is exact: the service hangs everything it stages off its floored seed.
    Argus's own acts do not keep to it. They land when the replay reaches them,
    seconds off the recording - so a read bounded on "now", asked after one of
    them, can end before it in a replay where it ended after it in the
    recording, and the walk misses its own act.

    So a time in the arguments of a read that takes a window, at or after the
    walk began, moves by how late its question arrived. That is right for
    "now". For the instant of an act it is right only where the replay kept
    the recording's pace between the act and the question, since the time
    moves by the question's lateness, not the act's own. Nothing else moves: an
    earlier time is the world's, and every other tool - every answer the model
    gives among them - keeps the world's one shift.

    A world event the shop stages after the walk began, quoted in a read's
    arguments, would move by the walk's lateness too - a flapping world can
    stage one, so look before recording one with arrivals kept.
    """
    return sorted({written
                   for block in body.get(CONTENT_KEY, [])
                   if block.get(TYPE_FIELD) == TOOL_USE_TYPE
                   and block.get(NAME_KEY) in _THE_READS_THAT_TAKE_A_WINDOW
                   for written, instant in instants_in(block.get(INPUT_KEY) or {})
                   if instant >= walk_began})


def the_anchor_file_for(recording: str) -> Path:
    """Where a recorded set keeps the instant the world was seeded at when it
    was captured.

    A sidecar beside the recordings rather than a key inside one, because a
    recording is the raw body the API returned and a field this repo added to
    it would be the one thing in there Anthropic never said. The suffix is not
    `.json`, so the double's own listing of what it holds does not grow a
    recording nobody can replay.
    """
    return RECORDINGS_DIR / f"{recording}{ANCHOR_SUFFIX}"


def the_shop_stands_in() -> bool:
    """Whether the shop this stack serves is `target_service_double`.

    Said by the session that brought the stack up, as `CODE_SEARCH` is: only
    the replay and record sessions serve the stand-in, and only the stand-in
    has an anchor to stage or a seed to report.
    """
    return os.environ.get(THE_SHOP_STANDS_IN) == THE_SHOP_STANDS_IN_WHEN_SET_TO


def _unless_the_shop_drew_another_world(recording: str) -> None:
    """Fails the case where the shop drew a world other than the one
    `recording` was answered about.

    A recorded answer cites log groups, figures and timeline lines by the names
    the shop's draws gave them, and the stand-in draws them again only when it
    seeded from the set's own anchor. A case that seeded without staging it,
    or staged another set's, replays answers about a world that is not there -
    and the walk fails on a refused citation that reads as an agent bug.

    Nothing to check where the shop is the real one, or where the set was
    captured before anchors were written.
    """
    anchor = the_anchor_file_for(recording)

    if not the_shop_stands_in() or not anchor.exists():
        return

    response = httpx2.get(
        f"{TARGET_SERVICE_BASE_URL}/double-control/state", timeout=REQUEST_TIMEOUT_SECONDS
    )
    response.raise_for_status()
    seeded_from = response.json()["last_seeded_from"]
    recorded = parse_iso(anchor.read_text(encoding="utf-8").strip())

    if seeded_from is None or parse_iso(seeded_from) != recorded:
        raise AssertionError(
            f"Expected the shop to have been seeded from set [{recording}]'s anchor "
            f"[{recorded.isoformat()}], and it was last seeded from [{seeded_from}] - "
            f"so its answers cite a world this run did not draw. Seed the scenario "
            f"with `as_recorded_in=` naming this set."
        )


def how_far_the_world_has_moved_since(recording: str) -> timedelta | None:
    """The gap between the world a set was captured in and the world it is
    about to answer about - or `None` where there is no telling.

    A recorded answer can name the window it asked about, and those bounds are
    absolute instants frozen at capture. The scenario they were captured
    against is not frozen: the Target Service hangs its minutes and its deploy
    history off the instant it was seeded, so a set replayed an hour later asks
    about an hour that no longer holds the incident. The channel then answers
    correctly with nothing, and a case asserting on the evidence fails for a
    property of the recording rather than of Argus.

    One delta for the whole set, taken between the two seedings, because that
    is the instant both worlds are built from. Every relative distance inside
    the walk survives a single constant shift: a change fifteen minutes before
    the recorded onset lands fifteen minutes before this one.

    `None` wherever either anchor is missing - a set captured before anchors
    were written, or a case that seeds no scenario at all. Nothing is shifted
    then, which is exactly today's behaviour, rather than a guess at an anchor
    nobody recorded.
    """
    anchor = the_anchor_file_for(recording)

    if not anchor.exists():
        return None

    seeded_now = _the_instant_this_run_was_seeded()

    if seeded_now is None:
        return None

    recorded = parse_iso(anchor.read_text(encoding="utf-8").strip())

    # Between the two seedings' minutes. The service floors its seed instant
    # to the minute before it hangs anything off it, so a shift carrying the
    # seconds too lands every replayed time that many seconds off the record.
    return (seeded_now.replace(second=0, microsecond=0)
            - recorded.replace(second=0, microsecond=0))


def _the_instant_this_run_was_seeded() -> datetime | None:
    """When the Target Service was put into the state this case is about.

    Asked of the service rather than taken as the moment the seeding call
    returned: the service decides what instant its window hangs off, and a
    reading taken here would be a second opinion about it that drifts by
    however long the call took.
    """
    response = httpx2.get(
        f"{TARGET_SERVICE_BASE_URL}/scenario/status",
        timeout=REQUEST_TIMEOUT_SECONDS
    )
    response.raise_for_status()
    seeded_at = response.json().get("seeded_at")

    return parse_iso(seeded_at) if seeded_at else None


def rebased(answer: dict[str, Any], shift: timedelta) -> dict[str, Any]:
    """One recorded answer with every clock time in it moved into this run's world.

    Not the retrieval windows alone. A walk replayed in front of a live model -
    the write-up recorded afresh behind it - hands that model the
    Investigator's summaries and the instants its evidence is dated at, and a
    time left in the world it was captured in reads as a deploy hours before
    the onset it caused. The model believed it, and wrote lessons about it. So
    every string a tool was called with moves, and every block of prose, by the
    one shift the windows move by.

    Never a thinking block: its signature is Anthropic's, over the text as it
    was written, and nothing reads a time from it. Never a fix's files either:
    they are the source a pull request is opened with, and a time inside code
    is part of the code.

    What is read as a clock time, and what is mistaken for one, is
    `moved_in`'s to say.
    """
    content = []

    for block in answer.get(CONTENT_KEY, []):
        if block.get(TYPE_FIELD) == TOOL_USE_TYPE:
            content.append({**block, INPUT_KEY: _the_arguments_moved(block, shift)})
        elif block.get(TYPE_FIELD) == TEXT_TYPE:
            content.append({**block, TEXT_KEY: moved_in(block.get(TEXT_KEY, ""), shift)})
        else:
            content.append(block)

    return {**answer, CONTENT_KEY: content}


def _the_arguments_moved(block: dict[str, Any], shift: timedelta) -> dict[str, Any]:
    return {
        name: value if block.get(NAME_KEY) == SUBMIT_FIX.name and name == FILES_FIELD
        else moved_in(value, shift)
        for name, value in (block.get(INPUT_KEY) or {}).items()
    }


def the_answers_recorded_for(recording: str, control: httpx2.Client) -> list[str]:
    """Every stored answer belonging to one incident, in the order it was given.

    Asked of the double rather than the filesystem: the recordings belong to it,
    and a test reaching into another package's directory to list them would be
    a second opinion about what is available.

    A name with no numbered siblings answers as itself, which is every case that
    resolves on its first verdict - so this changes nothing for them.

    A name with no answers at all is refused here, before the alert is sent. The
    double takes a seed by name without looking for it and fails only when the
    model is first called, which ends the walk in a second - and the case then
    polls an incident that has already ended until its walk timeout, eighteen
    minutes spent reporting a recording nobody made.
    """
    state = control.get("/double-control/state")
    state.raise_for_status()

    belonging = [
        name
        for name in state.json().get("available_recordings", [])
        if name == recording or _is_a_later_answer_of(name, recording)
    ]

    if not belonging:
        raise AssertionError(
            f"No recording named [{recording}] for the double to answer from - "
            f"record it before replaying this case."
        )

    return sorted(belonging, key=_the_order_it_was_answered_in)


def _is_a_later_answer_of(name: str, recording: str) -> bool:
    """Whether `name` is one of `recording`'s numbered continuations.

    The digits are checked, not just the prefix: two recordings can share a
    stem, and a case seeded with somebody else's answer fails in a way nobody
    reads as a naming collision.
    """
    return name.startswith(f"{recording}-") and name[len(recording) + 1:].isdigit()


def _the_order_it_was_answered_in(name: str) -> int:
    """The call this answer came back from - the bare name being the first.

    Numeric, because sorting these as text puts a tenth answer before a second.
    """
    _, _, suffix = name.rpartition("-")

    return int(suffix) if suffix.isdigit() else 1


def _less_code_fix(answers: list[str]) -> list[str]:
    """A walk's answers without the ones Code-Fix gave.

    Told apart by what each answer did rather than by position, because where
    Code-Fix starts differs between recordings and between modes: the
    investigation ends on its last final answer, and the write-up is the answer
    that submits the postmortem. Everything between is Code-Fix's.
    """
    tools = [_the_tools_called_in(load(name)) for name in answers]
    the_investigations_end = max(position for position, called in enumerate(tools)
                                 if ANSWER_TOOL in called)
    the_write_up = next(position for position, called in enumerate(tools)
                        if SUBMIT_TOOL_NAME in called)

    return answers[:the_investigations_end + 1] + answers[the_write_up:]


def _less_postmortem(answers: list[str]) -> list[str]:
    """A walk's answers up to the write-up, and not the write-up itself.

    For re-recording the postmortem alone: everything before it replays, and
    the one call nothing answers goes to the real model.
    """
    tools = [_the_tools_called_in(load(name)) for name in answers]
    the_write_up = next(position for position, called in enumerate(tools)
                        if SUBMIT_TOOL_NAME in called)

    return answers[:the_write_up]


def _the_tools_called_in(answer: dict[str, Any]) -> list[str]:
    return [block[NAME_KEY] for block in answer.get(CONTENT_KEY, [])
            if block.get(TYPE_FIELD) == TOOL_USE_TYPE]


def _tokens_spent_to_the_write_up(incident_id: str) -> int:
    """Every token the incident spent, up to and including its write-up.

    The write-up's own calls are counted, and the grounding judge's readings of
    it: the figure is what the incident cost Argus, writing it up is part of
    that, and the document is stored only once the judge has read it. Nothing
    after them is - a reply in
    the incident's thread can come once the document is stored, and a figure
    fixed when it was written cannot count it. Which calls are the write-up's is
    read from the tools each request offered, and an incident that never
    reached a model adds up to nothing, which is a measurement rather than a
    gap.
    """
    with psycopg.connect(DATABASE_URL) as conn:
        calls = [entry for entry in replay.get_by_incident(conn, incident_id)
                 if entry.call_type == CallType.LLM]

    written_up = [position for position, entry in enumerate(calls)
                  if _asked_for_a_postmortem(entry.request)]
    end = written_up[-1] + 1 if written_up else len(calls)
    while end < len(calls) and _asked_to_judge(calls[end].request):
        end += 1
    counted = calls[:end]

    return sum(
        _the_tokens(entry.response, "input_tokens") + _the_tokens(entry.response, "output_tokens")
        for entry in counted
    )


def _the_tokens(response: dict[str, JsonValue], key: str) -> int:
    """A recorded turn's count under `key`, and none where it holds none."""
    tokens = response.get(key, 0)

    if not isinstance(tokens, int):
        raise TypeError(f"the turn's [{key}] is {tokens!r}, where a count is held")

    return tokens


def _asked_for_a_postmortem(request: dict[str, Any]) -> bool:
    return any(tool.get(NAME_KEY) == SUBMIT_TOOL_NAME
               for tool in request.get(TOOLS_KEY, []))


def _asked_to_judge(request: dict[str, Any]) -> bool:
    return any(tool.get(NAME_KEY) == JUDGE_TOOL_NAME
               for tool in request.get(TOOLS_KEY, []))

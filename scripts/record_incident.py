"""Captures real model answers as replayable recordings.

Recording is a proxy inside the Anthropic double rather than a script that
builds its own request: the double is told to record, then the stack drives one
real incident through it, so the request that gets stored is by construction the
request the adapter sends - prompt, schema transform and all.

This script is the part around that: arm the double, stage the Target Service,
fire the alert, and say what was written. It exists so a recording is one
command rather than four hand-typed curls whose order matters - seeds take
precedence over record mode, so a double that was seeded by a previous run
records nothing and the mistake looks like a working run.

It takes recording *names* and nothing else. What each one stages, and which
alert it fires, is the mapping below rather than something typed at the command
line: a recording is replayed for one specific e2e case, so the world it was
captured in is a property of the recording, not a choice. Getting that wrong is
not a failure - it is a plausible-looking recording of the wrong incident, paid
for and committed.

What it does *not* take is the mode. `CODE_SEARCH` is a property of the stack
around this script - which tools the read tier registers, and so which tools the
walk is offered - so the session that brought that stack up is what decides it,
and every name captured in a run is stored under that mode's prefix.

Several names in one run share one stack, and `all` is every name this mode's
replay reads - the session passes the cases it leaves out, and what only those
read is left out with them. The stack is the slow part - a build, a compose up,
four local services - and it is brought up once by the nox session around this
script whether it captures one recording or five. What is *not* shared is the
world: each recording is captured in the same reset environment the e2e suite
arranges for the case that replays it.

Costs one real investigation per name, which is why it is a session nobody runs
by accident and never part of a suite.
"""

from __future__ import annotations

import argparse
import ast
import json
import shutil
import sys
import time
from collections.abc import Callable
from datetime import timedelta
from enum import Enum, auto
from http import HTTPStatus
from io import TextIOWrapper
from pathlib import Path
from typing import Any, Final, NamedTuple, assert_never

import httpx2
import psycopg
from agent_runtime import FLAGS_FIELD, JUDGE_TOOL_NAME, QUOTE_FIELD, ROWS_FIELD, WHY_FIELD
from alert_source.grafana import (
    ALERT_NAME_LABEL,
    ALERTS,
    ANNOTATIONS,
    FINGERPRINT,
    GENERATOR_URL,
    GROUP_KEY,
    LABELS,
    SERVICE_LABEL,
    SEVERITY_LABEL,
    STARTS_AT,
    STATUS,
    SUMMARY_ANNOTATION,
)
from anthropic_double.recordings import (
    RECORDINGS_DIR,
    arrival_beside,
    load,
    load_arrival,
    load_question,
    question_beside,
    save,
    save_arrival,
)
from codefix_agent import SUBMIT_FIX
from core import to_iso, utc_now
from core.models import IncidentStatus
from executive_synopsis import OVERVIEW_TOOL_NAME
from fix_contract import FixOutcome
from incident_events import (
    ActionRecommended,
    ActionRefused,
    ActionTaken,
    FixAttempted,
    HypothesisFormed,
    LeadWeighed,
    PlatformUnavailable,
    SimilarIncidentsRecalled,
    VerdictReached,
)
from incident_record.repository import runs, synopses
from incident_record.repository.runs import RunState
from investigation_agent import ANSWER_TOOL, InvestigationSettings
from llm_anthropic import CONTENT_KEY, INPUT_KEY, NAME_KEY, TOOL_USE_TYPE, TYPE_FIELD
from mitigation import MitigationSettings
from mitigation_contract import ROLL_BACK_DEPLOYMENT, Verdict
from postgres import DatabaseSettings
from postmortem_writing import (
    LESSONS_FIELD,
    SUBMIT_TOOL_NAME,
    WENT_WELL_FIELD,
    WRITE_UP_TOOLS,
)
from pydantic import BaseModel

import tests.e2e.framework.argus as the_e2e_suites_names
from scripts.hold_the_stack import wait_until_told_to_stop
from tests.e2e.framework.argus import (
    GROUNDING_JUDGE_ANTHROPIC_DOUBLE_BASE_URL,
    MITIGATION_TIMEOUT_SECONDS,
    RECORDED_ABSENCE_OF_EVIDENCE,
    RECORDED_ACCELERATOR_HETEROGENEITY,
    RECORDED_ALARM_DISPROVEN,
    RECORDED_AUTOSCALER_FLAPPING,
    RECORDED_BAD_DEPLOYMENT,
    RECORDED_CACHE_MISCONFIGURED,
    RECORDED_CONTROL_PLANE_UNREACHABLE,
    RECORDED_CPU_SATURATION,
    RECORDED_DEPLOY_CAUSED_CORRUPTION,
    RECORDED_FALLBACK_DISABLED,
    RECORDED_FLAG_REVERT_LEAVES_A_FLAP,
    RECORDED_FLAG_TOGGLE,
    RECORDED_FLAG_TOGGLE_BESIDE_ANOTHER,
    RECORDED_FLAG_TOGGLE_PAGED,
    RECORDED_FLAG_TOGGLE_PRICED,
    RECORDED_FLAG_TOGGLE_RED_HERRING,
    RECORDED_FLAG_TOGGLE_RED_HERRING_REMEMBERED,
    RECORDED_FLAG_TOGGLE_UNCORROBORATED,
    RECORDED_HALF_FINISHED_ROLLOUT,
    RECORDED_LEAD_BEFORE_THE_WALK,
    RECORDED_LEAD_MID_INVESTIGATION,
    RECORDED_MONITORING_BLIND_SPOT,
    RECORDED_MONITORING_CONFIGURATION_DRIFT,
    RECORDED_OUTPUT_QUALITY_DEGRADATION,
    RECORDED_PRICING_SERVICE_DEGRADED,
    RECORDED_RESOLVED_FROM_SLACK,
    RECORDED_RESOLVED_FROM_THE_PAGE,
    RECORDED_RESOLVED_IN_PAGERDUTY,
    RECORDED_RESOURCE_LEAK,
    RECORDED_SILENT_DATA_CORRUPTION,
    RECORDED_SLOW_CANARY_ROLLOUT,
    RECORDED_STATE_DIVERGENCE,
    RECORDED_UNDATED_STATE_DIVERGENCE,
    RECORDED_UPSTREAM_DEPENDENCY_FAILURE,
    THE_RECORDINGS_THAT_MUST_CARRY_A_FIX,
    THE_SERVICE_NAME,
    grounding_judged_as,
    how_far_the_world_has_moved_since,
    rebased,
    stored_as,
    the_anchor_file_for,
    the_held_call_arrived,
    the_model_answers_from,
    the_rule_is_firing,
)
from tests.e2e.framework.builders import (
    A_GRAFANA,
    THE_ERROR_RATE_RULE,
    THE_ERROR_RATE_RULES_WORDS,
    a_link_to_the_rule,
)
from tests.e2e.framework.chat import (
    INTENT_ANTHROPIC_DOUBLE_BASE_URL,
    RECORDED_INTENT_INFORMATION,
    RECORDED_INTENT_RESOLVE,
    THE_WORDS_CLASSIFIED_AS_INFORMATION,
    THE_WORDS_CLASSIFIED_AS_RESOLVED,
    a_person_writes,
    the_chat_platform_knows,
    the_intent_reader_answers_from,
    the_message_became_a_lead,
    the_offer_made_in,
    the_person_presses,
    the_thread_of,
)
from tests.e2e.framework.emptying import (
    every_reader_caught_up,
    every_record_was_delivered,
    every_table_was_emptied,
    long_term_memory_was_forgotten,
    the_index_describes_what_is_deployed,
)
from tests.e2e.framework.flags import (
    THE_DEMO_FLAG,
    THE_UNRELATED_FLAG,
    another_flag_was_toggled_on,
    flags_evaluating_true,
    the_flag_provider_forgot_every_change,
)
from tests.e2e.framework.memory import that_flag_was_tried_before_and_did_not_help
from tests.e2e.framework.oncall import (
    a_resolution_by,
    the_on_call_platform_delivers,
    the_on_call_platform_holds,
)
from tests.e2e.framework.worker import the_worker_is_paused, the_worker_resumes
from tests.e2e.framework.world import (
    A_SEED_SECONDS,
    the_incidents_events,
    the_recorded_anchor_was_staged,
    the_shops_window,
    the_target_environment_was_put_back,
)
from tests.framework.grafana import (
    COMMON_ANNOTATIONS,
    COMMON_LABELS,
    ENDS_AT,
    EXTERNAL_URL,
    FIRING,
    GROUP_LABELS,
    NOT_ENDED,
    RECEIVER,
    VERSION,
)

ARGUS_WEB_BASE_URL = "http://localhost:8000"
TARGET_SERVICE_BASE_URL = "http://localhost:8080"
# By address, which is where a double listens: `localhost` is `[::1]` first, and
# each request would wait two seconds to be refused there.
ANTHROPIC_DOUBLE_BASE_URL = "http://127.0.0.1:8091"
DATABASE_URL = DatabaseSettings().database_url

# Where a model double says what it served, what it was asked that its
# recording was not, and what it was asked at all.
_A_DOUBLE_S_STATE: Final = "/double-control/state"
# Each model double a walk reaches, by the file its state is kept in.
_THE_DOUBLES_KEPT: Final = (
    ("walk_double_state.json", ANTHROPIC_DOUBLE_BASE_URL),
    ("intent_double_state.json", INTENT_ANTHROPIC_DOUBLE_BASE_URL),
    ("grounding_judge_double_state.json", GROUNDING_JUDGE_ANTHROPIC_DOUBLE_BASE_URL)
)

# How long one recording's walk may take before this gives up on it.
#
# A floor rather than a measurement, and knowingly so. At 900 it cut three
# walks of eleven off mid-read - `cache-misconfigured` at 21 answers,
# `slow-canary-rollout` at 25, `monthly-statement-panel` at 21 - each of them
# mitigated, none of them written up, all three still calling
# `read_repository_file` when the clock ran out. What they would have taken is
# exactly what a bound that binds cannot tell you, so this is doubled rather
# than fitted, and the figure worth writing here is the longest walk a run
# under it actually reports.
A_WHOLE_INVESTIGATION_SECONDS = 1800.0
# The webhook only writes the incident down, so this bounds a write rather than
# a walk - the walk is waited out by polling below.
REQUEST_TIMEOUT_SECONDS = 30.0
A_POLL_SECONDS = 5.0


class _Published(NamedTuple):
    """One thing a walk has to have put on the record, and what it has to say.

    `saying` exists because the event alone is not always the claim. Code-Fix
    publishes `fix-attempted` whether it opened a pull request, found nothing
    worth changing, or ran out of turns halfway through reading - five
    outcomes, one event. A check that asked only whether the event was there
    would accept a walk that searched the repository twenty-three times,
    proposed nothing, and stopped; which is not a recording of this incident,
    it is a recording of a budget running out.
    """
    event: type[BaseModel]
    saying: dict[str, object] | None = None

    @property
    def kind(self) -> str:
        """The wire name this event publishes itself under.

        Asked of the type rather than spelled here. These strings are this
        repo's own vocabulary and they are already written down once, on the
        event that carries them - a second copy in this file would be a check
        that passes because both halves were renamed and a check that fails
        because only one half was, and neither is worth the characters saved.
        """
        return str(self.event.model_fields["kind"].default)

    def was_in(self, published: list[Any]) -> bool:
        """Whether the walk published this, saying what it had to say."""
        return any(
            event.kind == self.kind
            and all(getattr(event, field, None) == said
                    for field, said in (self.saying or {}).items())
            for event in published
        )

    def __str__(self) -> str:
        said = ", ".join(f"{field}={said}" for field, said in (self.saying or {}).items())

        return f"{self.kind} ({said})" if said else self.kind


# The stages a walk can be held to having reached. Named for the event rather
# than for what any one scenario uses it to mean: `action-taken` is a flag put
# back in one recording and a service restarted in another, and a constant
# called after either would read as a lie in the other.
_A_HYPOTHESIS_WAS_FORMED: Final = _Published(HypothesisFormed)
_AN_ACTION_WAS_TAKEN: Final = _Published(ActionTaken)
_AN_ACTION_WAS_REFUSED: Final = _Published(ActionRefused)
# The action Argus worked out and declined to take. Beside the refusal rather
# than folded into it, because a walk can refuse and have nothing to hand on:
# five of the six refusals reject the action itself, and only this one leaves
# somebody something to do. A recording held to the refusal alone would accept a
# walk that stopped for one of the other five.
_AN_ACTION_WAS_RECOMMENDED: Final = _Published(ActionRecommended)
# The recommendation, held to its kind. Silent corruption's action follows the
# change recorded at the onset, so a walk that recommended putting a flag back
# recommended an answer to a different incident - one this scenario never staged.
_A_ROLLBACK_WAS_RECOMMENDED: Final = _Published(
    ActionRecommended, {"action_type": ROLL_BACK_DEPLOYMENT}
)
_A_VERDICT_WAS_REACHED: Final = _Published(VerdictReached)
# The verdict, held to its outcome. A revert the rule never agreed with is the
# whole of the flap's recording, and a walk confirmed on it is the defect this
# recording exists to show closed - a recording of that is a recording of the bug.
_A_VERDICT_REFUTED_AN_ACTION: Final = _Published(
    VerdictReached, {"outcome": Verdict.REFUTED}
)
# The walk found out, mid-incident, that a platform it acts through is not
# answering. Held to for the one recording captured against a refusing platform,
# because every other expectation that recording could be held to is satisfied by
# a walk that never touched the platform at all: it would take an action, reach a
# verdict, end mitigated and write a postmortem, having simply reverted the flag
# first. That is a recording of the ordinary flag incident, stored under this
# name, and the case replaying it would fail on the one assertion the corpus was
# bought for.
_A_PLATFORM_WENT_AWAY: Final = _Published(PlatformUnavailable)
# Memory was searched during the walk and came back with something. Which record
# it came back with is not checked here - the event carries a list, and this asks
# only that the list exists, which is all a corpus can promise. The case that
# replays this one names the record it staged.
#
# The search rather than the demotion it may lead to: whether anything moves needs
# a round that offered a candidate to move the flag behind, and how many
# candidates a round offers is the model's to decide - so a recording held to the
# demotion is a recording refused for the model having been concise.
_MEMORY_WAS_READ: Final = _Published(SimilarIncidentsRecalled)
# A lead from the thread, weighed. Any standing: which one the model gives it is
# the model's judgement, and a recording is held to the pipeline having carried
# the lead to a weighing - whether a lead moves the model is the eval's question.
_A_LEAD_WAS_WEIGHED: Final = _Published(LeadWeighed)
# The proposal, not the attempt. See `_Published.saying`.
_A_FIX_WAS_PROPOSED: Final = _Published(
    FixAttempted, {"outcome": FixOutcome.PROPOSED}
)

# What no recording may contain, whichever incident it is of. `not-answered` is
# Code-Fix stopping mid-read with its turns spent - a statement about the bound
# rather than about the code - and the answers it leaves behind are a queue that
# ends in the middle of reading a repository. Replayed, that walk spends the
# whole corpus searching and reaches the postmortem with nothing left, which is
# how two of these came to be committed. Refused for every scenario rather than
# listed per recording: no case asserts a walk that ran out, and the two whose
# cases happened not to check are exactly the two it was found in.
_THE_FIX_RAN_OUT_OF_TURNS: Final = _Published(
    FixAttempted, {"outcome": FixOutcome.NOT_ANSWERED}
)


class _Recording(NamedTuple):
    """One recording, and the incident that has to happen for it to exist.

    `scenario` is `None` for the one recording captured against a shop with
    nothing wrong in its logs - absence of evidence is itself the case under
    test, and it is staged by staging nothing.

    `ends_as` and `must_have` are what the walk has to have *done* for this
    recording to be worth keeping, taken from the case that replays it rather
    than invented here. They exist because a walk can stop cleanly having
    skipped a whole stage: a terminal status and a written postmortem are
    satisfied by an investigation that reached no fix at all, and a corpus
    captured from one looks complete, replays for a while and fails somewhere
    nobody was thinking about. Positive expectations only - "it never took an
    action" reads well and would refuse a real recording of a walk that tried
    something and put it back.

    `and_then` is whatever the replaying case arranges *after* seeding the
    scenario and before the alert. A recording is a queue of answers served in
    order, not a model that reasons afresh, so a walk replayed in a world
    unlike the one it was captured in runs longer than the queue and the double
    runs dry mid-incident. Anything a case stages, this stages too.

    `once_opened` is whatever the replaying case does once the incident exists
    and before the walk is let go - a person writing in its thread, with the
    walk held back until what they wrote is understood. Handed the incident's
    id, because the thread is the incident's.

    `resolved_by` is whatever ends the walk from outside it once the incident
    exists - a person reporting it over. Apart from `once_opened` because the
    write-up is the walk's very next call after it: a write-up recorded afresh
    is held before this runs, where after it the call could already have found
    the queue empty and been refused.

    `walk_from` names the recording whose walk this one's is, for an incident
    that ends early in another's walk. Its answers up to the end of the
    investigation, its write-up and its anchor are what a postmortem-only run
    starts this set from, so only the write-up is paid for - and it is written
    about this incident's own shorter record rather than the longer one's.

    `the_whole_walk` takes Code-Fix's answers from it too, for an incident
    that runs the whole of that walk in a world staged around it differently -
    somebody paged for it, another flag switched on beside it. The walk is the
    same queue of answers; the record it leaves is not, and the write-up is
    written about that record.

    `may_take_seconds` is how long the walk is waited for. One figure serves
    every walk whose waits are minutes - judged by the levels, or by a rule
    looking back a minute or two; a walk judged by a rule with a long range
    waits that range out for every candidate it tries, and is given its own.

    `alert_name` is `None` for an incident the shop pages about itself. Every
    other alert here is a rule firing on a series, and a payload assembled
    locally carries nothing the run does not already know - but an alert that
    carries a *finding* cannot be written here at all. The one that dates a
    silent corruption states its onset, and an onset is what decides whether
    anything could confirm an action taken on it; a payload built from
    `alert_name` alone states none, so the walk would be recorded reaching a
    different ending than the case replaying it arranges.

    `a_false_alarm` is for the recording whose alert no rule would send - the
    alarm the walk is meant to find the metrics contradict. It goes out at once,
    where every other posted alert waits for its rule to fire, as the case
    replaying it does.
    """
    name: str
    scenario: str | None
    alert_name: str | None
    ends_as: IncidentStatus
    must_have: tuple[_Published, ...]
    and_then: Callable[[], None] | None = None
    once_opened: Callable[[str], None] | None = None
    resolved_by: Callable[[str], None] | None = None
    walk_from: str | None = None
    the_whole_walk: bool = False
    may_take_seconds: float = A_WHOLE_INVESTIGATION_SECONDS
    a_false_alarm: bool = False


# How long one candidate is watched under the burn-rate rule the flap pages on:
# its ten-minute range, one evaluation and the source's lag, which is the
# deadline Mitigation reads off the rule itself. Spelled here because a script
# waiting for the walk has no rule in hand until the walk has read it.
_THE_SUSTAINED_RULES_WAIT_SECONDS: Final = (
    10 + 1 + MitigationSettings().metrics_reporting_lag_minutes
) * 60
# The longest walk the settings allow under that rule: every round tries every
# candidate, each watched for that whole deadline - on the real clock, since a
# recording run has no other. Plus the ordinary figure, for everything that is
# not watching: the postmortem, and whatever else the walk is waited for. A
# bound rather than an expectation, so a walk that ends sooner is collected as
# soon as it does; what it buys is that the longer walk is not cut off halfway,
# with its answers paid for and unusable.
_A_WALK_JUDGED_BY_THE_SUSTAINED_RULE_SECONDS: Final = (
    InvestigationSettings().investigation_max_rounds
    * (
        InvestigationSettings().investigation_max_seconds
        + InvestigationSettings().investigation_max_candidates * _THE_SUSTAINED_RULES_WAIT_SECONDS
    )
    + A_WHOLE_INVESTIGATION_SECONDS
)

# Who writes the lead in the two recordings that have one. Nobody the replaying
# cases name: the double serves whatever name it was staged with.
_A_PERSON_ID: Final = "U0SOMEONE"
_A_PERSON: Final = "Some Person"


def _somebody_will_write_before_the_walk() -> None:
    """Readies the thread's side of the conversation, and pauses the worker so
    nothing walks the incident until the lead is understood."""
    the_intent_reader_answers_from(RECORDED_INTENT_INFORMATION)()
    the_chat_platform_knows(_A_PERSON_ID, _A_PERSON)()
    the_worker_is_paused()()


def _the_lead_is_written_before_the_walk(incident_id: str) -> None:
    """Writes the lead, waits for it to be understood, and lets the worker go.

    Resumed whatever happens on the way, because a worker left suspended walks
    no incident after this one either.
    """
    try:
        a_person_writes(_A_PERSON_ID, THE_WORDS_CLASSIFIED_AS_INFORMATION,
                        in_thread=the_thread_of(incident_id))
        the_message_became_a_lead(incident_id)
    finally:
        the_worker_resumes()


def _somebody_will_write_while_the_first_turn_is_held() -> None:
    """Readies the thread's side of the conversation, and has the walk's model
    hold its first call.

    Held here rather than through the e2e framework's `the_model_is_held`,
    which resets the double first: by now it is armed to record, and a reset
    would undo that.
    """
    the_intent_reader_answers_from(RECORDED_INTENT_INFORMATION)()
    the_chat_platform_knows(_A_PERSON_ID, _A_PERSON)()
    httpx2.post(f"{ANTHROPIC_DOUBLE_BASE_URL}/double-control/hold",
                timeout=REQUEST_TIMEOUT_SECONDS).raise_for_status()


def _the_lead_is_written_while_the_first_turn_is_held(incident_id: str) -> None:
    """Waits for the walk's first call to be held, writes the lead, waits for it
    to be understood, and lets the call go upstream.

    Released whatever happens on the way, because a held call is a walk that
    never ends.
    """
    thread = the_thread_of(incident_id)

    try:
        the_held_call_arrived()
        a_person_writes(_A_PERSON_ID, THE_WORDS_CLASSIFIED_AS_INFORMATION, in_thread=thread)
        the_message_became_a_lead(incident_id)
    finally:
        httpx2.post(f"{ANTHROPIC_DOUBLE_BASE_URL}/double-control/release",
                    timeout=REQUEST_TIMEOUT_SECONDS).raise_for_status()


# What the cases resolving an incident say, said here as they say it. The
# write-up quotes who reported the incident over and what they wrote, so a
# recording captured with other words would replay naming somebody nobody in
# the case is.
_THE_NOTE_ON_THE_PAGE: Final = "kept the flag off and told the checkout team"
_THE_ON_CALL_INCIDENT: Final = "PSOMEINCIDENT"
_THE_ON_CALL_PERSON: Final = "Some Person"
_THE_ON_CALL_PERSON_ID: Final = "PSOMEONE"
_THE_ON_CALL_NOTE: Final = "kept the flag off and paged the checkout team"
_THE_ON_CALL_INCIDENT_RESOLVED_AFTER: Final = timedelta(minutes=10)
_THE_ON_CALL_INCIDENT_ACKNOWLEDGED_AFTER: Final = timedelta(minutes=1)
# The second person the paged cases stage, and when they took it up.
_THE_OTHER_ON_CALL_PERSON_ID: Final = "PSOMEONEELSE"
_THE_OTHER_ON_CALL_PERSON_ACKNOWLEDGED_AFTER: Final = timedelta(minutes=2)


def _argus_has_turned_the_flag_off() -> None:
    """Waits until Mitigation has acted, the moment those cases resolve at."""
    deadline = time.monotonic() + MITIGATION_TIMEOUT_SECONDS

    while THE_DEMO_FLAG in flags_evaluating_true():
        if time.monotonic() >= deadline:
            raise RuntimeError(f"Argus never turned [{THE_DEMO_FLAG}] off within "
                               f"[{MITIGATION_TIMEOUT_SECONDS}s]")

        time.sleep(A_POLL_SECONDS)


def _it_was_reported_over(answered: httpx2.Response, where: str) -> None:
    if answered.status_code not in (HTTPStatus.OK, HTTPStatus.ACCEPTED):
        raise RuntimeError(f"resolving from {where} answered [{answered.status_code}]: "
                           f"{answered.text}")


def _resolved_on_the_incident_page(incident_id: str) -> None:
    """Resolves the incident from its page, with the case's note, once the flag
    is off."""
    _argus_has_turned_the_flag_off()
    _it_was_reported_over(
        httpx2.post(f"{ARGUS_WEB_BASE_URL}/incidents/{incident_id}/resolve",
                    data={"note": _THE_NOTE_ON_THE_PAGE},
                    timeout=REQUEST_TIMEOUT_SECONDS),
        "the incident page"
    )


def _the_on_call_platform_paged_somebody() -> None:
    """Stages the PagerDuty incident the case stages, for the alert this script
    sends - the key PagerDuty stamps is read off the alert group, which is the
    alert's name alone."""
    the_on_call_platform_holds(
        _THE_ON_CALL_INCIDENT,
        paged_for=_an_alert_for(THE_SERVICE_NAME, "HighErrorRate", None),
        paged_at=utc_now(),
        resolved_after=_THE_ON_CALL_INCIDENT_RESOLVED_AFTER,
        acknowledged_after={_THE_ON_CALL_PERSON_ID: _THE_ON_CALL_INCIDENT_ACKNOWLEDGED_AFTER},
        resolution_note=_THE_ON_CALL_NOTE
    )()


def _two_people_were_paged() -> None:
    """Stages the PagerDuty incident the paged cases stage: two people, taken
    up a minute apart, and nobody resolving it while the walk runs."""
    the_on_call_platform_holds(
        _THE_ON_CALL_INCIDENT,
        paged_for=_an_alert_for(THE_SERVICE_NAME, "HighErrorRate", None),
        paged_at=utc_now(),
        resolved_after=_THE_ON_CALL_INCIDENT_RESOLVED_AFTER,
        acknowledged_after={
            _THE_ON_CALL_PERSON_ID: _THE_ON_CALL_INCIDENT_ACKNOWLEDGED_AFTER,
            _THE_OTHER_ON_CALL_PERSON_ID: _THE_OTHER_ON_CALL_PERSON_ACKNOWLEDGED_AFTER
        }
    )()


# Two titles the Target Service's HR endpoint publishes, as the priced cases
# give the two people paged. MIRRORED FROM THE DEMO APP - NOT ARBITRARY VALUES.
_THE_ON_CALL_PERSON_S_TITLE: Final = "Senior Software Engineer"
_THE_OTHER_ON_CALL_PERSON_S_TITLE: Final = "Site Reliability Engineer"


def _two_people_with_published_titles_were_paged() -> None:
    """Stages the paged cases' PagerDuty incident with each person's title, so
    the response is priced - the world the priced cases stage."""
    the_on_call_platform_holds(
        _THE_ON_CALL_INCIDENT,
        paged_for=_an_alert_for(THE_SERVICE_NAME, "HighErrorRate", None),
        paged_at=utc_now(),
        resolved_after=_THE_ON_CALL_INCIDENT_RESOLVED_AFTER,
        acknowledged_after={
            _THE_ON_CALL_PERSON_ID: _THE_ON_CALL_INCIDENT_ACKNOWLEDGED_AFTER,
            _THE_OTHER_ON_CALL_PERSON_ID: _THE_OTHER_ON_CALL_PERSON_ACKNOWLEDGED_AFTER
        },
        titles={
            _THE_ON_CALL_PERSON_ID: _THE_ON_CALL_PERSON_S_TITLE,
            _THE_OTHER_ON_CALL_PERSON_ID: _THE_OTHER_ON_CALL_PERSON_S_TITLE
        }
    )()


def _another_flag_was_switched_on() -> None:
    """Switches on the unrelated flag the case stages beside the incident."""
    another_flag_was_toggled_on(THE_UNRELATED_FLAG)()


def _resolved_in_the_on_call_platform(dont_care_incident_id: str) -> None:
    """Resolves the platform's incident once the flag is off, delivered as
    PagerDuty would deliver it."""
    _argus_has_turned_the_flag_off()
    _it_was_reported_over(
        the_on_call_platform_delivers(
            a_resolution_by(_THE_ON_CALL_PERSON, _THE_ON_CALL_PERSON_ID, _THE_ON_CALL_INCIDENT)),
        "the on-call platform"
    )


def _somebody_will_resolve_it_in_the_thread() -> None:
    """Readies the thread's side of a resolution, and has the walk's model hold
    its first call - for `_somebody_will_write_while_the_first_turn_is_held`'s
    reason, without the e2e framework's reset."""
    the_intent_reader_answers_from(RECORDED_INTENT_RESOLVE)()
    the_chat_platform_knows(_A_PERSON_ID, _A_PERSON)()
    httpx2.post(f"{ANTHROPIC_DOUBLE_BASE_URL}/double-control/hold",
                timeout=REQUEST_TIMEOUT_SECONDS).raise_for_status()


def _a_resolution_in_the_thread() -> tuple[Callable[[str], None], Callable[[str], None]]:
    """The words written while the first turn is held, and the press on what
    Argus offers back - two hooks, since the write-up comes straight after the
    press and has to be held before it, where the release before it lets every
    hold go.

    One pair sharing what was written, because the press names the message it
    answers.
    """
    written: list[str] = []

    def while_the_first_turn_is_held(incident_id: str) -> None:
        try:
            the_held_call_arrived()
            written.append(a_person_writes(_A_PERSON_ID, THE_WORDS_CLASSIFIED_AS_RESOLVED,
                                           in_thread=the_thread_of(incident_id)))
        finally:
            httpx2.post(f"{ANTHROPIC_DOUBLE_BASE_URL}/double-control/release",
                        timeout=REQUEST_TIMEOUT_SECONDS).raise_for_status()

    def pressed(incident_id: str) -> None:
        offer = the_offer_made_in(the_thread_of(incident_id))
        _it_was_reported_over(the_person_presses(_A_PERSON_ID, offer, about=written[-1]),
                              "the thread")

    return while_the_first_turn_is_held, pressed


_WRITTEN_IN_THE_THREAD, _PRESSED_IN_THE_THREAD = _a_resolution_in_the_thread()


def _the_shop_is_reporting() -> None:
    """Refuses to fire the alert until the shop serves a window at all.

    A disproof is of a window that was read and found flat; over an empty one
    the walk escalates instead, and the recording would be of the other ending.
    """
    the_shops_window()


# Every recording the offline suites rest on, in the order a full run captures
# them. The names are imported from the e2e framework rather than spelled here:
# a recording this script stores under a name nothing replays is a recording
# that cost money and answers no question.
EVERY_RECORDING: tuple[_Recording, ...] = (
    _Recording(
        RECORDED_FLAG_TOGGLE,
        "feature-flag-toggle",
        "HighErrorRate",
        IncidentStatus.MITIGATED,
        (_AN_ACTION_WAS_TAKEN, _A_FIX_WAS_PROPOSED)
    ),
    # The same incident, reported over by a person part of the way through it:
    # from its page and from the on-call platform once the flag is off, and
    # from its thread before anything was investigated. Each walk is the flag
    # toggle's up to where the person stops it, so only the write-up differs -
    # and it differs, because each is about a shorter record than the flag
    # toggle's and names who ended it.
    _Recording(
        RECORDED_RESOLVED_FROM_THE_PAGE,
        "feature-flag-toggle",
        "HighErrorRate",
        IncidentStatus.RESOLVED,
        (_AN_ACTION_WAS_TAKEN,),
        resolved_by=_resolved_on_the_incident_page,
        walk_from=RECORDED_FLAG_TOGGLE
    ),
    # Captured on a stack of its own, never after another incident of this
    # alert: the platform's resolution finds its incident by the alert group's
    # key, and on a shared stack an earlier incident already holds that key.
    _Recording(
        RECORDED_RESOLVED_IN_PAGERDUTY,
        "feature-flag-toggle",
        "HighErrorRate",
        IncidentStatus.RESOLVED,
        (_AN_ACTION_WAS_TAKEN,),
        and_then=_the_on_call_platform_paged_somebody,
        resolved_by=_resolved_in_the_on_call_platform,
        walk_from=RECORDED_FLAG_TOGGLE
    ),
    # Nothing beyond the ending: the person's press arrives while the walk
    # waits after its first step, before anything was acted on.
    _Recording(
        RECORDED_RESOLVED_FROM_SLACK,
        "feature-flag-toggle",
        "HighErrorRate",
        IncidentStatus.RESOLVED,
        (),
        and_then=_somebody_will_resolve_it_in_the_thread,
        once_opened=_WRITTEN_IN_THE_THREAD,
        resolved_by=_PRESSED_IN_THE_THREAD,
        walk_from=RECORDED_FLAG_TOGGLE
    ),
    # The same incident, walked the whole way in a world staged around it
    # differently. The walk is the flag toggle's; the write-up is about what
    # this world's record holds - somebody paged, or a second flag change.
    _Recording(
        RECORDED_FLAG_TOGGLE_PAGED,
        "feature-flag-toggle",
        "HighErrorRate",
        IncidentStatus.MITIGATED,
        (_AN_ACTION_WAS_TAKEN, _A_FIX_WAS_PROPOSED),
        and_then=_two_people_were_paged,
        walk_from=RECORDED_FLAG_TOGGLE,
        the_whole_walk=True
    ),
    # The paged world with each person's title published, so the response is
    # priced. Its walk and write-up are the paged case's; its synopsis is its
    # own, since only a priced response has a cost for the overview to name.
    _Recording(
        RECORDED_FLAG_TOGGLE_PRICED,
        "feature-flag-toggle",
        "HighErrorRate",
        IncidentStatus.MITIGATED,
        (_AN_ACTION_WAS_TAKEN, _A_FIX_WAS_PROPOSED),
        and_then=_two_people_with_published_titles_were_paged,
        walk_from=RECORDED_FLAG_TOGGLE,
        the_whole_walk=True
    ),
    _Recording(
        RECORDED_FLAG_TOGGLE_BESIDE_ANOTHER,
        "feature-flag-toggle",
        "HighErrorRate",
        IncidentStatus.MITIGATED,
        (_AN_ACTION_WAS_TAKEN, _A_FIX_WAS_PROPOSED),
        and_then=_another_flag_was_switched_on,
        walk_from=RECORDED_FLAG_TOGGLE,
        the_whole_walk=True
    ),
    # The incident whose only evidence is the deploy history. Its alert is
    # latency because nothing here fails - the revision that went out is slower
    # and still correct - and the walk now goes the whole way: the mode is
    # answered by returning the deployment, so what has to be on the record is
    # the action rather than the judgement that stopped short of one.
    _Recording(
        RECORDED_BAD_DEPLOYMENT,
        "bad-deployment",
        "HighLatency",
        IncidentStatus.MITIGATED,
        (_AN_ACTION_WAS_TAKEN,)
    ),
    _Recording(
        RECORDED_FALLBACK_DISABLED,
        "fallback-disabled",
        "HighErrorRate",
        IncidentStatus.MITIGATED,
        (_AN_ACTION_WAS_TAKEN,)
    ),
    _Recording(
        RECORDED_FLAG_TOGGLE_RED_HERRING,
        "flag-toggle-red-herring",
        "HighErrorRate",
        IncidentStatus.ESCALATED,
        # Both halves, because this recording is of the pair: the action is
        # what makes it a red herring, and the verdict against it is what makes
        # it correct. The verdict rather than a `ChangeUndone` - the flag does
        # go back, but a refuted action is put back inside the mitigation loop
        # and recorded as the measurement that refuted it. `ChangeUndone` is
        # what a *withdrawal* publishes, which is a different case entirely.
        (_AN_ACTION_WAS_TAKEN, _A_VERDICT_WAS_REACHED)
    ),
    # The same incident, in a world where an earlier one already tried this
    # flag. Its own recording, because the record the walk and the write-up
    # read is not the plain one's: it holds the recall and what came of it.
    _Recording(
        RECORDED_FLAG_TOGGLE_RED_HERRING_REMEMBERED,
        "flag-toggle-red-herring",
        "HighErrorRate",
        IncidentStatus.ESCALATED,
        # And the memory read, because the case replaying this one stages a
        # record and asserts the walk found it. Held here so that a capture in
        # which the search found nothing is refused at record time rather than
        # replayed for weeks as a walk that never reached memory.
        (_AN_ACTION_WAS_TAKEN, _A_VERDICT_WAS_REACHED, _MEMORY_WAS_READ),
        that_flag_was_tried_before_and_did_not_help
    ),
    # The same scenario as the first, in a world where the provider has no
    # record of the flag having changed - so Mitigation refuses to write to a
    # flag only the model names, and the walk goes back to investigate. That
    # walk is longer than the corroborated one, which is why it cannot share
    # its recording.
    _Recording(
        RECORDED_FLAG_TOGGLE_UNCORROBORATED,
        "feature-flag-toggle",
        "HighErrorRate",
        IncidentStatus.ESCALATED,
        # The refusal is the whole recording. A walk that escalated without one
        # reached the same status by a different road - out of evidence rather
        # than out of authority - and replaying it would prove nothing about
        # the thing this case exists to hold.
        (_AN_ACTION_WAS_REFUSED,),
        the_flag_provider_forgot_every_change
    ),
    # The one incident a mitigation relieves without ending. Its alert is
    # memory rather than errors, because memory is the signal that moves first
    # on a leak - and a walk recorded against an error-rate alert would be
    # answering a question this scenario never asks.
    _Recording(
        RECORDED_RESOURCE_LEAK,
        "resource-leak",
        "HighMemoryUsage",
        IncidentStatus.MITIGATED,
        # A restart and a fix, because relieving a leak is not ending one - the
        # case that replays this asserts both, and a corpus carrying only the
        # restart is a recording of an incident left to climb again.
        (_AN_ACTION_WAS_TAKEN, _A_FIX_WAS_PROPOSED)
    ),
    # The leak's pair, and the only walk whose mitigation adds something rather
    # than putting something back. Its alert is latency: nothing fails here and
    # the heap never stirs, so an error-rate or a memory alert would be answering
    # a question this scenario never asks - and what separates it from the leak
    # is that the consumption moved with the traffic.
    _Recording(
        RECORDED_CPU_SATURATION,
        "cpu-saturation",
        "HighLatency",
        IncidentStatus.MITIGATED,
        # The action and the verdict it earned. The action because the claim is
        # that capacity was added rather than a process restarted, and the verdict
        # because a scale-out the shop never answered for would be a recording of
        # a walk that stopped before finding out whether capacity was the answer.
        # No fix: the shop's source is correct, and a `must_have` demanding one
        # would refuse the walk this recording is of.
        (_AN_ACTION_WAS_TAKEN, _A_VERDICT_WAS_REACHED)
    ),
    # The saturation pair's near neighbour, and the longest walk in this list.
    # Its alert is latency for the reason the surge's is - nothing fails and the
    # heap never stirs - and what separates the two is that the capacity itself
    # keeps moving.
    _Recording(
        RECORDED_AUTOSCALER_FLAPPING,
        "autoscaler-flapping",
        "HighLatency",
        IncidentStatus.MITIGATED,
        # The action and the verdict it earned, exactly as the surge's are, and
        # no more than that. A walk here may reach for capacity first and be
        # refuted by the controller before it pins - that is the near-miss this
        # scenario was built to demonstrate - so a `must_have` naming the pin
        # specifically would refuse a recording of the very behaviour worth
        # capturing, and one demanding a refutation would refuse a walk that read
        # the capacity series correctly first time. What the corpus holds is what
        # happened.
        (_AN_ACTION_WAS_TAKEN, _A_VERDICT_WAS_REACHED)
    ),
    # The one incident nothing Argus may do can touch. Its alert is the error
    # rate, because that is what a dependency's outage does to the shop that
    # depends on it - every account page waits on the provider and then fails.
    _Recording(
        RECORDED_UPSTREAM_DEPENDENCY_FAILURE,
        "upstream-dependency-failure",
        "HighErrorRate",
        IncidentStatus.ESCALATED,
        # A named cause and nothing done about it. Escalating here is the
        # answer rather than the leftover, so what has to be on the record is
        # that the walk got as far as saying what was wrong.
        (_A_HYPOTHESIS_WAS_FORMED,)
    ),
    # The one incident a monitor watching the tail never sees. Its alert is
    # latency, as a bad deployment's is: nothing here fails, so an error-rate
    # alert would be answering a question this scenario never asks, and what the
    # two latency cases are told apart by is the evidence rather than the page.
    _Recording(
        RECORDED_CACHE_MISCONFIGURED,
        "cache-misconfigured",
        "HighLatency",
        IncidentStatus.MITIGATED,
        (_AN_ACTION_WAS_TAKEN,)
    ),
    # The mirror of the one above: that incident hides in the tail, this one
    # behind it. Its alert is latency too, and for the same reason - nothing
    # fails here either - but the summary names the percentile, because a rule
    # written against p95 would never fire on this at all.
    _Recording(
        RECORDED_SLOW_CANARY_ROLLOUT,
        "slow-canary-rollout",
        "HighLatency",
        IncidentStatus.MITIGATED,
        (_AN_ACTION_WAS_TAKEN,)
    ),
    # The third latency incident, and the one whose answer is not the service
    # that was paged. Its alert is latency for the same reason as the two above
    # - nothing fails, the dependency answers every call slowly - and what
    # separates it from them is that the deploy history is empty, so the
    # release its shape suggests is refuted by the one channel that could
    # confirm it.
    _Recording(
        RECORDED_PRICING_SERVICE_DEGRADED,
        "pricing-service-degraded",
        "HighLatency",
        IncidentStatus.MITIGATED,
        # An action, because a recording of this walk that escalated would be a
        # recording of the model declining to name a service it was not paged
        # about - which is the failure this scenario exists to catch, not the
        # answer it exists to store.
        (_AN_ACTION_WAS_TAKEN,)
    ),
    # The one incident where no revision is at fault: a rolling update paused
    # half-way, with two correct revisions serving at once. Its alert is the error
    # rate, because a replica that cannot read an entry a newer one wrote fails the
    # page outright rather than waiting - which is the flag scenarios' page with an
    # empty flag history and a deploy at the onset, and the collision this
    # recording exists to capture the model's answer to.
    _Recording(
        RECORDED_HALF_FINISHED_ROLLOUT,
        "half-finished-rollout",
        "HighErrorRate",
        IncidentStatus.MITIGATED,
        # The action and the verdict it earned, as the capacity walks have them:
        # the action because the claim is that the deployment was returned, and the
        # verdict because a rollback the shop never answered for would be a
        # recording of a walk that stopped before finding out whether converging
        # the fleet was the answer. No fix demanded - both revisions pass the
        # shop's own tests, so what was skipped is a migration step rather than
        # anything a patch could repair, and a `must_have` naming one would refuse
        # the walk this recording is of.
        (_AN_ACTION_WAS_TAKEN, _A_VERDICT_WAS_REACHED)
    ),
    # Nothing beyond the ending. The shop's logs say nothing is wrong, so there
    # is no cause to name and nothing to act on - escalation and a postmortem
    # are the entire claim, and a `must_have` invented to fill the column would
    # refuse the one walk this recording is of.
    _Recording(
        RECORDED_ABSENCE_OF_EVIDENCE,
        None,
        "HighErrorRate",
        IncidentStatus.ESCALATED,
        ()
    ),
    # The same alert over a shop that is reporting and flat. A window read and
    # holding no departure is evidence against the alarm, so the walk closes it
    # without a cause or an action - and makes no model call before the
    # write-up, which is the whole of what this recording holds. Its own rather
    # than the escalated one's: that walk names a candidate this one never
    # stores, and a write-up citing it is refused here.
    _Recording(
        RECORDED_ALARM_DISPROVEN,
        "silent-data-corruption",
        "HighErrorRate",
        IncidentStatus.DISPROVEN,
        (),
        and_then=_the_shop_is_reporting,
        a_false_alarm=True
    ),
    # The one incident whose alert is not written here. The shop's own weekly
    # check finds stored totals that stopped keeping up with the purchases
    # behind them, and pages with the count, the widest gap and the oldest
    # affected purchase - the last of which dates the fault a week back, where
    # no series marks anything at all.
    #
    # Held to the recommendation rather than to the refusal alone. A walk that
    # refused for any of the other five reasons would also publish
    # `action-refused`, and would be a recording of the wrong ending: this one
    # is of Argus naming the cause, working out the move, and declining to make
    # it because only next week's check could say whether it worked.
    _Recording(
        RECORDED_SILENT_DATA_CORRUPTION,
        "silent-data-corruption",
        None,
        IncidentStatus.RECOMMENDED,
        (_A_HYPOTHESIS_WAS_FORMED,
         _AN_ACTION_WAS_REFUSED,
         _AN_ACTION_WAS_RECOMMENDED)
    ),
    # The same damage by the other change. No flag moved; a revision went out at
    # the instant the oldest short total was written, and the deploy history is
    # the only place that says so. Held to the rollback rather than to any
    # recommendation, because the kind is the whole of what separates this walk
    # from the flag one above it.
    _Recording(
        RECORDED_DEPLOY_CAUSED_CORRUPTION,
        "monthly-totals-falling-behind",
        None,
        IncidentStatus.RECOMMENDED,
        (_A_HYPOTHESIS_WAS_FORMED,
         _AN_ACTION_WAS_REFUSED,
         _A_ROLLBACK_WAS_RECOMMENDED)
    ),
    # The one incident staged against a platform that will not act. Two changes
    # moved in the window and the closer of them is the deployment, so the walk
    # is meant to reach for the rollback, be told the platform is unavailable,
    # pass over the three other actions that go through it, and end on the flag
    # revert - the only mitigation left to it.
    #
    # Captured under `both` alone, like the case that replays it: nothing in this
    # claim varies by which tool found a file. The two attempts cost what one
    # does - a platform that refuses an action ends that attempt without the model
    # being asked anything - so what this bills for is the investigation and the
    # fix, like the cheapest walk here.
    _Recording(
        RECORDED_CONTROL_PLANE_UNREACHABLE,
        "control-plane-unreachable",
        "HighErrorRate",
        IncidentStatus.MITIGATED,
        (_A_PLATFORM_WENT_AWAY, _AN_ACTION_WAS_TAKEN, _A_VERDICT_WAS_REACHED)
    ),
    # The other incident the shop pages about itself, and the only one whose
    # evidence is an absence. A revision renames the port the shop's metrics are
    # served on, so `/metrics` carries no row from that minute on and no rule
    # watching a series fires at all - what pages is the rule that notices a
    # series which was reporting has stopped. The alert cannot be written here
    # for the reason the corruption's cannot: it states the last sample as its
    # onset, and that minute is the whole of what dates the incident.
    #
    # Held to the action and the verdict rather than the ending alone. The
    # cause here lies *after* the onset - the change is what ended the
    # readings - so a walk that reached the right hypothesis and still found
    # no change to reverse would escalate, which is the ending this scenario
    # had before the change window learned to reach past a stated onset. A
    # terminal status would not tell those two apart.
    _Recording(
        RECORDED_MONITORING_BLIND_SPOT,
        "monitoring-blind-spot",
        None,
        IncidentStatus.MITIGATED,
        (_A_HYPOTHESIS_WAS_FORMED, _AN_ACTION_WAS_TAKEN, _A_VERDICT_WAS_REACHED)
    ),
    # The blind spot's sibling: the same silence, from a rename that was meant.
    # Held to a refusal and a proposal rather than to an action, because the
    # whole claim is that the walk declines the rollback it could take - a walk
    # that reached `escalated` having rolled back first would carry a different
    # account, and the terminal status alone could not tell the two apart.
    _Recording(
        RECORDED_MONITORING_CONFIGURATION_DRIFT,
        "monitoring-configuration-drift",
        None,
        IncidentStatus.ESCALATED,
        (_A_HYPOTHESIS_WAS_FORMED, _AN_ACTION_WAS_REFUSED, _A_FIX_WAS_PROPOSED)
    ),
    # The third incident the shop pages about itself, and the only one whose
    # alert carries addresses. Replication to the summary cache's standby broke
    # three hours before the primary died; the standby was promoted and has been
    # serving whatever it last managed to copy. The alert cannot be written here
    # for the reason the other two cannot - it states the promotion as the onset,
    # and that minute is the whole of what dates the incident - and it carries one
    # key per stale entry, which only the shop's own check can produce.
    #
    # Held to the action and the verdict rather than the ending alone, as the
    # blind spot is, and here the verdict is the point. No series ever departed,
    # so nothing could come back down: what confirms this attempt is the store's
    # own count of what it removed. A walk that reached `MITIGATED` without one
    # would have closed the incident on a window that was never evidence of
    # anything, which is the hole this mode exists to close.
    _Recording(
        RECORDED_STATE_DIVERGENCE,
        "cache-failed-over",
        None,
        IncidentStatus.MITIGATED,
        (_A_HYPOTHESIS_WAS_FORMED, _AN_ACTION_WAS_TAKEN, _A_VERDICT_WAS_REACHED)
    ),
    # The same failover with nobody recording when it happened, so the shop's
    # alert carries its finding and no onset. Held to the same three as the dated
    # walk: what differs is what the investigation is anchored on, not what it
    # has to reach.
    _Recording(
        RECORDED_UNDATED_STATE_DIVERGENCE,
        "cache-failed-over-undated",
        None,
        IncidentStatus.MITIGATED,
        (_A_HYPOTHESIS_WAS_FORMED, _AN_ACTION_WAS_TAKEN, _A_VERDICT_WAS_REACHED)
    ),
    # The flag incident again, with a revert that does not hold: one clean minute,
    # then single failing minutes at gaps that never repeat. The rule that paged
    # is the burn-rate one, which goes on firing while any minute in ten fails, so
    # it is what judges the revert - and the payload names it, as the case's does.
    #
    # Held to the revert's refutation, which is the whole claim. `ESCALATED` is a
    # guess at the ending rather than the case's demand: what the walk does once
    # the revert is refuted is the model's to choose, and the case asserts only
    # that it did not end mitigated. A capture ending some other way short of
    # that is still kept on disk, as every refused capture is, and replays.
    _Recording(
        RECORDED_FLAG_REVERT_LEAVES_A_FLAP,
        "flag-revert-leaves-a-flap",
        "ErrorRateSustained",
        IncidentStatus.ESCALATED,
        (_AN_ACTION_WAS_TAKEN, _A_VERDICT_REFUTED_AN_ACTION),
        may_take_seconds=_A_WALK_JUDGED_BY_THE_SUSTAINED_RULE_SECONDS
    ),
    # A categoriser upgrade that files purchases worse, and nothing else moves:
    # the one series that departs is the share the shop's rule watches, so the
    # onset, the verdict and the recovery are all read off it. Captured under
    # `both` alone, like the case that replays it.
    #
    # Held to the verdict as well as the action, because the rollback is judged
    # by that rule and nothing else could confirm it - and to the fix, because
    # the upgrade is still on the branch once the earlier model is back.
    _Recording(
        RECORDED_OUTPUT_QUALITY_DEGRADATION,
        "categoriser-model-upgraded",
        "CategorisationConfidenceLow",
        IncidentStatus.MITIGATED,
        (_AN_ACTION_WAS_TAKEN, _A_VERDICT_WAS_REACHED, _A_FIX_WAS_PROPOSED)
    ),
    # A replica rescheduled onto a card that rounds, and nothing deployed: the
    # categoriser's shape with the cause moved off the change channel and into
    # the placement. Captured under `both` alone, like the case that replays it.
    #
    # Held to the verdict and the fix for the categoriser's reasons: the pin is
    # judged by the rule that paged, and the scorer still allows TF32 wherever
    # it runs once every replica is back on V100.
    _Recording(
        RECORDED_ACCELERATOR_HETEROGENEITY,
        "scorer-replica-rescheduled",
        "FraudHoldsHigh",
        IncidentStatus.MITIGATED,
        (_AN_ACTION_WAS_TAKEN, _A_VERDICT_WAS_REACHED, _A_FIX_WAS_PROPOSED)
    ),
    # Two flags changed in one minute, and somebody in the thread saying which
    # is the cause - before the walk has started, so the lead is in the
    # Investigator's opening. Held to the lead being weighed, and not to how:
    # the first capture refuted it twice over on the shop's evidence, which is
    # a judgement, and a recording refused for a judgement is a run paid for and
    # thrown away.
    _Recording(
        RECORDED_LEAD_BEFORE_THE_WALK,
        "competing-flag-changes",
        "HighErrorRate",
        IncidentStatus.MITIGATED,
        (_A_LEAD_WAS_WEIGHED, _AN_ACTION_WAS_TAKEN),
        and_then=_somebody_will_write_before_the_walk,
        once_opened=_the_lead_is_written_before_the_walk
    ),
    # The same, with the lead written while the Investigator's first call is
    # held: after the opening has gone out, so it arrives with the first turn's
    # results rather than in the opening.
    _Recording(
        RECORDED_LEAD_MID_INVESTIGATION,
        "competing-flag-changes",
        "HighErrorRate",
        IncidentStatus.MITIGATED,
        (_A_LEAD_WAS_WEIGHED, _AN_ACTION_WAS_TAKEN),
        and_then=_somebody_will_write_while_the_first_turn_is_held,
        once_opened=_the_lead_is_written_while_the_first_turn_is_held
    )
)

EVERY_RECORDING_KEYWORD = "all"

# Where the cases replaying these recordings are, and how a recording's name is
# spelled in them: a constant of `tests.e2e.framework.argus` named this way.
_THE_CASES: Final = Path(__file__).resolve().parents[1] / "tests" / "e2e"
_A_RECORDINGS_NAME: Final = "RECORDED_"


# The words each scenario's rule pages with, where that rule is not the shop's
# error-rate rule: the shop's own `_WHAT_FIRED` (`monitoring.py` in the demo
# app), word for word, as the e2e case replaying each recording sends them.
# Three latency rules share one alert name, so the words are the only thing in
# the page that says which percentile moved - and Argus names the paging rule's
# series by them.
_WHAT_EACH_SCENARIO_PAGES_WITH: Final[dict[str, str]] = {
    "bad-deployment": "p95 latency above threshold for 5m",
    "cache-misconfigured": "p50 latency above threshold for 5m",
    "slow-canary-rollout": "p99 latency above threshold for 5m",
    "resource-leak": "Memory usage climbing against the container limit for 15m",
    "pricing-service-degraded": "p95 latency above threshold for 5m",
    "cpu-saturation": "p95 latency above threshold for 5m",
    "autoscaler-flapping": "p95 latency above threshold for 5m",
    "flag-revert-leaves-a-flap": "Error rate above 2.5% averaged over 10m",
    "categoriser-model-upgraded": "Share of purchases categorised confidently below 80% for 5m",
    "scorer-replica-rescheduled": "Share of purchases held for review above 10% for 5m"
}


def _an_alert_for(service: str,
                  alert_name: str,
                  rule_uid: str | None,
                  scenario: str | None = None) -> dict[str, Any]:
    """A Grafana webhook payload, as Grafana would send it.

    `startsAt` is now, and that matters: retrieval is anchored on the alert
    time and the Target Service stages a scenario relative to the moment it was
    staged, so a fixed timestamp would point the window at minutes the fixture
    never wrote.

    `summary` is the words the staged scenario's rule pages with. Argus reads
    them as the sender's own account and names the paging rule's series by
    them, so a recording captured under other words is a model answering an
    alert no replay of it sends.

    `generatorURL` links to the rule the staged scenario trips, which is the
    one place Grafana's webhook names the rule that fired, and the e2e suite's
    alerts link to it the same way. It is what decides how a mitigation is
    judged - by the rule where one is named, by the levels where none is - so a
    payload without it records a walk judged one way and replays it judged the
    other. Where nothing is staged the link is the one the suite's builder
    sends: the error-rate rule, whose words the summary then is.
    """
    summary = _WHAT_EACH_SCENARIO_PAGES_WITH.get(scenario or "", THE_ERROR_RATE_RULES_WORDS)
    linked = THE_ERROR_RATE_RULE if rule_uid is None else rule_uid

    return {
        RECEIVER: "argus-webhook",
        STATUS: FIRING,
        ALERTS: [
            {
                STATUS: FIRING,
                LABELS: {
                    ALERT_NAME_LABEL: alert_name,
                    SERVICE_LABEL: service,
                    SEVERITY_LABEL: "critical"
                },
                ANNOTATIONS: {SUMMARY_ANNOTATION: summary},
                STARTS_AT: to_iso(utc_now()),
                ENDS_AT: NOT_ENDED,
                GENERATOR_URL: a_link_to_the_rule(linked),
                FINGERPRINT: "abc123def456"
            }
        ],
        GROUP_LABELS: {ALERT_NAME_LABEL: alert_name},
        COMMON_LABELS: {ALERT_NAME_LABEL: alert_name, SERVICE_LABEL: service},
        COMMON_ANNOTATIONS: {SUMMARY_ANNOTATION: summary},
        EXTERNAL_URL: A_GRAFANA,
        VERSION: "1",
        GROUP_KEY: f'{{}}/{{{ALERT_NAME_LABEL}="{alert_name}"}}'
    }


def _the_timeline_of(published: list[Any]) -> list[str]:
    """What the incident recorded about itself, in order.

    Read while the stack is still up rather than left for someone to query
    afterwards, because it comes down the moment this script returns - and the
    account is the only record of which branch the walk actually took.
    """
    return [
        f"  {event.kind:<22} {_what_it_said(event.model_dump())}"
        for event in published
    ]


def _what_it_said(payload: dict[str, object]) -> str:
    """The part of an event worth reading in a one-line summary.

    Whichever of these the event happens to carry, because the fields that say
    what an event was about differ by kind and a recording is read by a person
    scanning it rather than by anything that parses it.
    """
    said = [f"{field}={payload[field]}"
            for field in ("to_status", "refusal", "outcome", "summary", "flag",
                          "agent", "channel", "minute", "recovered", "detail")
            if payload.get(field) is not None]

    return " ".join(said) or "-"


def _arm_the_double(name: str) -> None:
    """Clears anything a previous run left queued, then enters record mode.

    The reset is not optional: a seeded answer is served ahead of record mode,
    so a double still holding a seed would replay it and store nothing.

    Keeping arrivals, because this is a whole capture: its run is the one the
    set's anchor is taken in, so the instants its questions arrived at are in
    the frame a replay rebases from.
    """
    with httpx2.Client(base_url=ANTHROPIC_DOUBLE_BASE_URL, timeout=10.0) as control:
        control.post("/double-control/reset").raise_for_status()
        control.post("/double-control/record",
                     json={"name": name, "keeps_arrivals": True}).raise_for_status()


def _arm_the_grounding_judge(stored: str) -> None:
    """The grounding judge's double cleared and set to record what the
    grounding judge answers for the set `stored`, under the name beside it
    (`grounding_judged_as`).

    Armed on every capture that is not a plain replay: whatever is written
    afresh is judged afresh, and a grounding judge served the answers it gave
    an earlier write-up would quote words the new one never said. After the
    walk is seeded, since seeding resets the grounding judge's double too.
    """
    with httpx2.Client(base_url=GROUNDING_JUDGE_ANTHROPIC_DOUBLE_BASE_URL, timeout=10.0) as control:
        control.post("/double-control/reset").raise_for_status()
        control.post("/double-control/record",
                     json={"name": grounding_judged_as(stored)}).raise_for_status()


class _AWalkIsStillLive(Exception):
    """A walk that would not stop, which ends the run rather than the case:
    every capture after it would be recorded into a world nobody controls."""


def _no_walk_is_live() -> None:
    """Ends whatever walk is still live, and waits until none is.

    A precondition of every case rather than cleanup after a failed one,
    because a walk outlives its case whatever ended the case - a failure, an
    interrupt, an earlier invocation - and a live one acts on the world the next
    case stages: it answers its calls from that case's queue, has its write-up
    caught by that case's hold, and between calls still reverts the flags that
    case has just set. That is how a flap walk once came to be recorded as the
    categoriser's write-up.

    The worker is resumed so a paused one lets its run go; the walk's double is
    reset so the walk's next call finds nothing queued and fails. The intent's
    and the grounding judge's are reset with it, so every case starts with all three
    empty, as the suite's do: a case that never reads one would otherwise keep
    an earlier case's served and diverged as its own. Then the wait, bounded
    by the longest walk there is, since a walk watching a verification asks
    nothing until the watch ends.
    """
    the_worker_resumes()
    for double in (ANTHROPIC_DOUBLE_BASE_URL, INTENT_ANTHROPIC_DOUBLE_BASE_URL,
                   GROUNDING_JUDGE_ANTHROPIC_DOUBLE_BASE_URL):
        with httpx2.Client(base_url=double, timeout=10.0) as control:
            control.post("/double-control/reset").raise_for_status()

    deadline = time.monotonic() + _A_WALK_JUDGED_BY_THE_SUSTAINED_RULE_SECONDS

    while True:
        with psycopg.connect(DATABASE_URL) as connection:
            live = runs.get_unsettled_runs(connection)

        if not live:
            return

        if time.monotonic() >= deadline:
            raise _AWalkIsStillLive(
                f"incidents {[run.incident_id for run in live]} were still being walked "
                f"after [{_A_WALK_JUDGED_BY_THE_SUSTAINED_RULE_SECONDS:.0f}s]"
            )

        time.sleep(A_POLL_SECONDS)


def _a_world_this_recording_can_be_captured_in() -> None:
    """Puts Argus and the Target Environment back before each incident is driven.

    The e2e suite's own teardown, in its order and by its own functions: the
    worker resumed, in case the last recording paused it and failed before
    letting it go; the readers and the deliverer waited out; every table but
    the rates emptied; what Argus remembers of earlier incidents dropped; the
    Target Environment put back; and the index waited for until it describes
    the deployed commit again, since emptying the tables took its row. Called
    rather than restated, because a recording captured in a world the
    replaying case never arranges is a recording of a different incident - and
    a restated copy here once missed the on-call double, so a page staged for
    one recording linked itself to the next. The walks themselves were waited
    out already, by `_no_walk_is_live`.

    This is what one shared stack costs. Running the session per recording got
    a virgin world from `compose down -v`; here the previous recording's
    mitigations are still on the flags, its toggles still in the history the
    next investigation reads as evidence, and its rows still in Argus's tables.

    The tables are the step left out longest. A change a walk made and left in
    place stays open on its subject until a person ends the incident, and
    Argus never opens a second change on a subject with one open - so the
    feature flag toggle's mitigation, left in its rows, had every later capture
    acting on the same flag refused, escalated, and recorded as a different
    walk from the one its case replays.

    Memory was the one before it, and leaving it out cost a recording. Every
    walk files what it tried, and a later walk demotes any candidate whose
    action a similar incident already refuted - so the red herring's refuted
    flag revert, eleven walks earlier in the same run, demoted the *correct*
    leading candidate of a flag incident recorded after it. That walk then
    acted on a runner-up naming a deployment, asked the platform to roll back
    a scenario that stages no deploy, and escalated. The model had ranked it
    right; what changed the answer was a store neither recording mentions.
    """
    the_worker_resumes()
    every_reader_caught_up()
    every_record_was_delivered()
    every_table_was_emptied()
    long_term_memory_was_forgotten()
    the_target_environment_was_put_back()
    the_index_describes_what_is_deployed()


class _Staged(NamedTuple):
    """What the shop said when a scenario was staged: when, and which rule it trips.

    Both are the shop's to say. The instant is the one its window hangs off, and
    the rule is the series rule a page about the scenario names - the shop's
    default error-rate rule for a scenario whose own page is a finding.
    """
    seeded_at: str | None
    rule_uid: str | None


def _stage(scenario_id: str) -> _Staged:
    """Puts the shop into the state this recording is of, and says when and
    which rule it trips.

    The instant comes back from the service rather than being read off a clock
    here: the shop decides what its window hangs off, and a moment taken on
    this side would differ from it by however long the call took.
    """
    staged = httpx2.post(
        f"{TARGET_SERVICE_BASE_URL}/scenario/seed",
        json={"scenario_id": scenario_id},
        timeout=A_SEED_SECONDS
    )
    staged.raise_for_status()
    said = staged.json()

    return _Staged(seeded_at=said.get("seeded_at"), rule_uid=said.get("rule_uid"))


def _write_the_anchor(stored: str, seeded_at: str | None) -> None:
    """Records the instant the world these answers were given about was seeded.

    Without it a replay has no left-hand side. A recorded answer can name the
    window it asked about, and those bounds are absolute instants frozen here;
    the scenario they were captured against is not frozen, so a set replayed an
    hour later asks about an hour that no longer holds the incident. Whoever
    seeds the double lines the two up by the gap between the two seedings, and
    this is the half only a recording run can know.

    Beside the answers and not inside one: a recording is the raw body the API
    returned, and a field this repo added to it would be the one thing in there
    Anthropic never said.

    A recording of no scenario at all writes nothing, and the absence is the
    honest answer - there was no seeding for anything to be dated against, so
    there is nothing for a later run to line up with.
    """
    anchor = the_anchor_file_for(stored)

    if seeded_at is None:
        anchor.unlink(missing_ok=True)
        return

    anchor.write_text(f"{seeded_at}\n", encoding="utf-8", newline="\n")


def _an_incident_was_opened_by(service: str,
                               alert_name: str | None,
                               rule_uid: str | None,
                               scenario: str | None,
                               *, a_false_alarm: bool) -> str:
    """Fires the alert and returns the incident the webhook wrote down.

    Two ways in, and which one is used is the recording's to say. A named alert
    is assembled here and posted to Argus, as Grafana would; `None` asks the
    shop's own monitoring to page instead, because that alert carries a finding
    only the shop can produce - and the finding is what the walk turns on. Both
    answer with the incident the webhook wrote down.

    Separate from waiting for the walk, because they are two things: the
    webhook writes the incident down and answers at once, and a worker walks it
    afterwards. Waiting on the webhook alone returns two seconds later with an
    incident nobody has investigated yet - and this script would then store the
    answers of a walk that had not happened, which is to say none, and discard
    the answers of the one that had.

    Split from the wait so the caller holds the id *before* the walk can fail.
    A walk that does not finish is the one whose account is worth reading, and
    a wait that owned the id took it down with it.

    A posted alert waits for its rule to fire first, unless it is a false alarm
    on purpose - Grafana sends nothing sooner, and the case replaying it waits
    the same way.
    """
    if alert_name is None:
        # The shop holds this open until Argus's webhook answers, which it does
        # as soon as the incident is written down - so this returns with an id
        # and the walk carries on behind it, exactly as the posted payload does.
        raised = httpx2.post(
            f"{TARGET_SERVICE_BASE_URL}/monitoring/alert",
            timeout=A_WHOLE_INVESTIGATION_SECONDS
        )
        raised.raise_for_status()

        return str(raised.json().get("incident_id") or "unknown")

    if rule_uid is not None and not a_false_alarm:
        the_rule_is_firing(rule_uid)

    response = httpx2.post(
        f"{ARGUS_WEB_BASE_URL}/webhooks/alerts",
        json=_an_alert_for(service, alert_name, rule_uid, scenario),
        timeout=REQUEST_TIMEOUT_SECONDS
    )
    response.raise_for_status()

    return str(response.json().get("incident_id", "unknown"))


def _the_walk_came_to_a_stop(incident_id: str, may_take_seconds: float) -> None:
    """Waits until the incident has stopped moving *and* been written up.

    Both, because a terminal status is not the last model call: the postmortem
    is written after the incident ends, so a wait that stopped at `resolved`
    would store every answer but the last one - and a recording one answer
    short replays as a walk that runs out of answers mid-write, which is how
    this was found.

    Loudly when neither arrives, because the alternative is worse than a slow
    run: a partial answer set replays as a walk stopping halfway, and nothing
    downstream reads that as a recording problem.
    """
    deadline = time.monotonic() + may_take_seconds

    while True:
        status = _the_status_of(incident_id)

        if status is not None and status.is_terminal() and _was_written_up(incident_id):
            return

        # A walk that died writes no postmortem, so waiting out the deadline for
        # one only delays the same answer - by half an hour a walk, which is
        # what a replay of answers a newer check refuses costs per scenario.
        failed_because = _why_the_walk_failed(incident_id)
        if failed_because is not None:
            raise RuntimeError(
                f"incident [{incident_id}] stopped without a postmortem: the walk "
                f"failed with {failed_because} - nothing was recorded from it"
            )

        if time.monotonic() >= deadline:
            raise TimeoutError(
                f"incident [{incident_id}] was [{status}] with "
                f"[{'a' if _was_written_up(incident_id) else 'no'}] postmortem after "
                f"[{may_take_seconds:.0f}s] - nothing was recorded from it"
            )

        time.sleep(A_POLL_SECONDS)


def _the_walk_did_what_this_recording_is_of(
    recording: _Recording, incident_id: str, published: list[Any]
) -> None:
    """Refuses a walk that stopped cleanly without doing what it was driven for.

    The gap this closes is the one that cost two paid runs: a walk can reach a
    terminal status and write its postmortem having skipped a whole stage, and
    the corpus it leaves behind is a plausible file set, a green run and a
    suite that fails weeks later on an agent nobody had touched. A status says
    the walk stopped; only the events say what it did on the way.

    Raised rather than returned, so one bad recording lands in the run's own
    `failed` list beside a scenario that threw - it is the same news, and a
    reader scanning for what to re-run should not have to find it twice.

    Nothing is deleted. A recording that failed this is still the only copy of
    answers that cost real money, and the walk it describes is worth reading
    before anybody decides it was worthless.
    """
    ended_as = _the_status_of(incident_id)
    missing = [
        str(expected) for expected in recording.must_have
        if not expected.was_in(published)
    ]

    if ended_as is not recording.ends_as:
        raise AssertionError(
            f"[{recording.name}] ended as [{ended_as}], and the case that "
            f"replays it expects [{recording.ends_as}] - so this is a "
            f"recording of a different walk"
        )

    if missing:
        raise AssertionError(
            f"[{recording.name}] never published [{', '.join(missing)}], which "
            f"the case that replays it asserts - so a stage did not finish and "
            f"the corpus is short of it"
        )

    if _THE_FIX_RAN_OUT_OF_TURNS.was_in(published):
        raise AssertionError(
            f"[{recording.name}] stopped with [{_THE_FIX_RAN_OUT_OF_TURNS}] - "
            f"Code-Fix spent its turns reading and never answered, so these "
            f"answers end mid-read and replay as a walk that runs dry"
        )


def _was_written_up(incident_id: str) -> bool:
    """Whether the postmortem and the executive synopsis written from it both
    exist - the synopsis being the last thing an incident produces, and its
    answer the last one a recording waits for."""
    with psycopg.connect(DATABASE_URL) as connection, connection.cursor() as cursor:
        cursor.execute(
            "SELECT 1 FROM postmortem JOIN executive_synopsis USING (incident_id) "
            "WHERE incident_id = %s LIMIT 1", (incident_id,)
        )

        return cursor.fetchone() is not None


def _why_the_walk_failed(incident_id: str) -> str | None:
    """What the worker failed the incident's run with, or `None` while it has
    not - asked of the queue, which is where the worker says so."""
    with psycopg.connect(DATABASE_URL) as connection:
        run = runs.get_run_for_incident(connection, incident_id)

    if run is None or run.state is not RunState.FAILED:
        return None

    return run.failure_reason or "no reason given"


def _the_status_of(incident_id: str) -> IncidentStatus | None:
    """Where the incident is now, asked of the record rather than of the walk.

    `None` where no row answers, which is a run whose incident never reached
    the database - reported by the wait above rather than read as an ending.
    """
    with psycopg.connect(DATABASE_URL) as connection, connection.cursor() as cursor:
        cursor.execute("SELECT status FROM incident WHERE id = %s", (incident_id,))
        found = cursor.fetchone()

        return IncidentStatus(found[0]) if found else None


def _the_set_named(name: str) -> list[Path]:
    """Every file one recording's answers are stored across, in answer order.

    A recording is not one file: a walk takes as many turns as it takes, and
    each answer is stored beside the last under a numbered name. The digits
    are checked rather than just the prefix, because two recordings can share
    one - `feature-flag-toggle-red-herring` is not the fourth answer of
    `feature-flag-toggle`.
    """
    belonging = [
        path
        for path in RECORDINGS_DIR.glob(f"{name}*.json")
        if path.stem == name or path.stem[len(name) + 1:].isdigit()
    ]

    # By the number rather than by the name: the first answer carries no digits
    # at all, and sorting the rest as text would put a tenth answer second.
    return sorted(belonging, key=lambda path: int(path.stem[len(name) + 1:] or 1))


def _discard_what_was_not_answered_again(name: str, started_at: float) -> list[Path]:
    """Deletes the answers of the previous recording this run did not replace.

    Not housekeeping - correctness. `save` overwrites one file at a time, so a
    walk that ends in two turns leaves the third through eighth answers of the
    walk before it exactly where they were, and the double serves them: the
    replayed investigation reads six answers to questions this recording never
    asked, and escalates on evidence from another incident. The failure is
    silent both ways round, because a longer new recording overwrites the lot
    and looks fine.

    Done after the run rather than before it, and by what the run actually
    wrote. Clearing up front is the same mistake in the other direction: an
    incident that never reaches the model - one escalated on retrieval alone,
    which is a real path and a tested one - records nothing, and a store
    emptied in advance of it loses a recording that no rerun can put back.

    Returns what it deleted, so a run can say so rather than leaving the
    difference between "this walk was shorter" and "your store just lost six
    files" to be noticed later.
    """
    stale = [
        path
        for path in _the_set_named(name)
        if path.stat().st_mtime < started_at
    ]
    for path in stale:
        _deleted(path)

    return stale


def _beside(answer: Path) -> list[Path]:
    """Every file stored beside one answer: the question it was given to, and
    the instant that question arrived.

    One list for every move a set makes, because an answer moved without one of
    them leaves it behind under the old name - where the answer that takes that
    name next is served with an arrival, or compared with a question, that was
    never its own.
    """
    return [question_beside(answer), arrival_beside(answer)]


def _deleted(answer: Path) -> None:
    """Deletes one answer and whatever is stored beside it."""
    answer.unlink()
    for beside in _beside(answer):
        beside.unlink(missing_ok=True)


def _renamed(answer: Path, to: Path) -> None:
    """Moves one answer to `to`, and whatever is stored beside it with it."""
    for beside, there in zip(_beside(answer), _beside(to), strict=True):
        if beside.exists():
            beside.rename(there)
    answer.rename(to)


def _copied(answer: Path, to: Path) -> None:
    """Copies one answer to `to`, and whatever is stored beside it with it."""
    for beside, there in zip(_beside(answer), _beside(to), strict=True):
        if beside.exists():
            shutil.copyfile(beside, there)
    shutil.copyfile(answer, to)


# Where a postmortem-only run records the write-up before it is put in place.
# Not digits after the name, so nothing reads it as one of the set's answers.
_THE_WRITE_UP_AFRESH: Final = "-write-up-afresh"


def _calls_the_write_up(answer: Path) -> bool:
    """Whether an answer is one of the write-up's - the answer itself, or the
    order of its chain asked after it - by the tools the agent says its
    write-up calls."""
    return any(block.get(TYPE_FIELD) == TOOL_USE_TYPE and block.get(NAME_KEY) in WRITE_UP_TOOLS
               for block in load(answer.stem).get(CONTENT_KEY, []))


def _where_the_write_up_begins(stored: str) -> int:
    """The position of the set's first write-up, refusing a set that answers
    anything else after it.

    The double serves in order and never reads the request, so a postmortem
    recorded afresh is only replayable where nothing comes after it: an answer
    of the walk's own left behind the write-up would be handed to whichever
    call asked next. Checked before anything is spent.
    """
    answers = _the_set_named(stored)
    begins = next((position for position, answer in enumerate(answers)
                   if _calls_the_write_up(answer)), None)

    if begins is None:
        raise RuntimeError(f"[{stored}] holds no write-up to record afresh")

    # The synopsis is the exception: it is written from the stored postmortem,
    # so it comes after the write-up and is recorded afresh with it.
    after = [answer.stem for answer in answers[begins:]
             if not _calls_the_write_up(answer) and not _calls_the_synopsis(answer)
             and any(block.get(TYPE_FIELD) == TOOL_USE_TYPE
                     for block in load(answer.stem).get(CONTENT_KEY, []))]
    if after:
        raise RuntimeError(f"[{stored}] answers the walk again after its write-up: {after}")

    return begins


# Where a synopsis-only run records the synopsis before it is put in place, and
# where the set's old synopsis waits meanwhile. Not digits after the name, so
# neither is read as one of the set's answers - here or by the double.
_THE_SYNOPSIS_AFRESH: Final = "-synopsis-afresh"
_THE_OLD_SYNOPSIS: Final = "-synopsis-set-aside"


def _calls_the_synopsis(answer: Path) -> bool:
    """Whether an answer is one of the executive synopsis's, by the tool its
    overview is submitted through."""
    return any(block.get(TYPE_FIELD) == TOOL_USE_TYPE and block.get(NAME_KEY) == OVERVIEW_TOOL_NAME
               for block in load(answer.stem).get(CONTENT_KEY, []))


def _the_old_synopsis_is_set_aside(stored: str) -> int:
    """Moves the set's synopsis out of it, and says where a synopsis goes - the
    end of what is left.

    Out of the set rather than left out of the seeding, so the walk is seeded
    exactly as the suite seeds it: everything up to and including the write-up
    replays, and the synopsis is the one call nothing answers. A set with no
    synopsis yet has nothing to move. Refused, before anything is spent, where
    there is no write-up to write a synopsis from, or where anything but the
    synopsis follows it.
    """
    answers = _the_set_named(stored)
    begins = next((position for position, answer in enumerate(answers)
                   if _calls_the_synopsis(answer)), len(answers))

    if not any(_calls_the_write_up(answer) for answer in answers[:begins]):
        raise RuntimeError(f"[{stored}] holds no write-up to write a synopsis from")

    after = [answer.stem for answer in answers[begins:] if not _calls_the_synopsis(answer)]
    if after:
        raise RuntimeError(f"[{stored}] answers something else after its synopsis: {after}")

    _moved(answers[begins:], f"{stored}{_THE_OLD_SYNOPSIS}", 0)

    return begins


def _the_old_synopsis_is_put_back(stored: str) -> None:
    """Returns a set-aside synopsis to the end of its set, for a run that
    recorded none - nothing, where none was set aside."""
    _moved(_the_set_named(f"{stored}{_THE_OLD_SYNOPSIS}"), stored, len(_the_set_named(stored)))


def _put_the_synopsis_in_place(stored: str,
                               begins: int,
                               shift: timedelta | None) -> list[str]:
    """Puts the synopsis just recorded at the end of the set, moved back into
    the anchor's world by `shift` where there is one (`_put_the_walk_in_place`'s
    reason), drops the old one, and says what the set now holds."""
    afresh = _the_set_named(f"{stored}{_THE_SYNOPSIS_AFRESH}")

    if not afresh:
        _the_old_synopsis_is_put_back(stored)
        raise RuntimeError(f"[{stored}] recorded no synopsis - the old one is put back")

    if shift is not None:
        for answer in afresh:
            _moved_back(answer.stem, shift)

    for old in _the_set_named(f"{stored}{_THE_OLD_SYNOPSIS}"):
        _deleted(old)

    _moved(afresh, stored, begins)

    return [answer.stem for answer in _the_set_named(stored)]


def _moved(answers: list[Path], into: str, begins: int) -> None:
    """Renames `answers`, with the question beside each, into the set `into`
    from position `begins` on."""
    for offset, answer in enumerate(answers):
        position = begins + offset
        named = into if position == 0 else f"{into}-{position + 1}"
        _renamed(answer, RECORDINGS_DIR / f"{named}.json")


# Where a run recording a walk from one of its answers on keeps the set's old
# answers from there while it runs, and where it records the new ones before
# they are put in place. Not digits after the name, for the write-up's reason.
_THE_OLD_WALK: Final = "-walk-set-aside"
_THE_WALK_AFRESH: Final = "-walk-afresh"

# Every name a run keeps answers under only while it runs.
_THE_NAMES_KEPT_WHILE_RUNNING: Final = (
    _THE_WRITE_UP_AFRESH, _THE_SYNOPSIS_AFRESH, _THE_OLD_SYNOPSIS, _THE_OLD_WALK, _THE_WALK_AFRESH
)


def _what_an_earlier_run_left(stored: str) -> list[Path]:
    """Every file still under a name a run of `stored` keeps answers under only
    while it runs: the answers, and whatever is stored beside them."""
    return sorted(path for name in _THE_NAMES_KEPT_WHILE_RUNNING
                  for path in RECORDINGS_DIR.glob(f"{stored}{name}*"))


def _nothing_is_left_over(*sets: str) -> None:
    """Refuses a capture while an earlier run's answers are still under the
    names this one would use, for any of `sets`.

    A run takes whatever is under those names for its own, and puts it in
    place. Named and left where they are, since some may be answers that were
    paid for and are nowhere else.
    """
    left = [path.name for stored in sets for path in _what_an_earlier_run_left(stored)]

    if left:
        raise RuntimeError(f"an earlier run left {left} in {RECORDINGS_DIR} - some may be answers "
                           f"that were paid for, so nothing is touched. The set itself may be cut "
                           f"short: a set-aside answer was taken out of it. Compare the set with "
                           f"git and put back what is missing, move away anything else worth "
                           f"keeping, delete the rest, and run again")


def _the_walk_is_set_aside_from(stored: str, answer: int) -> int:
    """Moves the set's answers from its `answer`th on out of it, and says where
    the ones recorded afresh go - the position that answer held.

    Out of the set, as the synopsis's is, rather than left out of the seeding
    as the write-up's is: what stays is seeded exactly as the suite seeds a
    set, and the call none of it answers is the one recorded.

    Refused, before anything is spent, where the set holds no answer at that
    position; where an answer before it is the write-up's, since from the
    write-up on is `--postmortem-only`'s and `--synopsis-only`'s to record; and
    where an answer before it kept no question, since nothing could then tell
    whether it was asked what it was recorded to.
    """
    answers = _the_set_named(stored)

    if len(answers) < answer:
        raise RuntimeError(f"[{stored}] holds [{len(answers)}] answers, so none at answer "
                           f"[{answer}] to record from")

    begins = answer - 1

    written_up = [before.stem for before in answers[:begins] if _calls_the_write_up(before)]
    if written_up:
        raise RuntimeError(f"[{stored}] is written up before answer [{answer}], in "
                           f"{written_up} - record the write-up with --postmortem-only")

    unasked = [before.stem for before in answers[:begins]
               if not question_beside(before).exists()]
    if unasked:
        raise RuntimeError(f"[{stored}] kept no question beside {unasked}, so nothing can "
                           f"tell whether they are still asked what they answered")

    _moved(answers[begins:], f"{stored}{_THE_OLD_WALK}", 0)

    return begins


def _the_old_walk_is_put_back(stored: str) -> None:
    """Returns the set-aside answers to the end of their set - nothing, where
    none were set aside."""
    _moved(_the_set_named(f"{stored}{_THE_OLD_WALK}"), stored, len(_the_set_named(stored)))


def _the_held_call_is_the_answer(stored: str,
                                 answer: int,
                                 shift: timedelta | None,
                                 *, dry: bool,
                                 before_the_reset: Callable[[], None]) -> None:
    """Refuses the held call, at no cost, unless every answer before it was
    asked what it was recorded to, as the double compares a question, and it
    is the call the set's `answer`th answer was given to - offered the tools
    that one was.

    The first, because a suffix recorded behind an answer given to a question
    this code no longer asks continues a walk this code would not walk: the
    record has to begin at the first answer that diverged. The second, because
    the walk branches on the live world as well as on its answers: a revert
    that confirms where it once refuted ends the walk, and the call held is
    then the write-up's, paid for as the investigation's. Both are what the
    double reports of the call it holds.

    But for one call, new by design: the explanation judge's, offered its tool
    alone, straight after an answer that submitted a fix. A set recorded before
    the explanation judge existed gave its next answer to the call after the
    submission there, so a cut right after a submission finds the explanation
    judge's call where that answer was - and that answer is recorded over from
    here on anyway, so the held call is the walk this code walks rather than one
    it branched from. It is accepted whether or not that answer kept its question.

    `dry` says what was found and refuses the call whatever it was - with the
    shift the answers recorded afresh would be moved back by, and which of the
    set-aside answers do not come back to themselves moved there and back.

    `before_the_reset` is called before the doubles are reset, so what they
    said of the call refused can still be kept.
    """
    expected = load_question(f"{stored}{_THE_OLD_WALK}")
    expected_tools = (None if expected is None
                      else [tool[NAME_KEY] for tool in expected.get(_THE_TOOLS_OFFERED, [])])

    with httpx2.Client(base_url=ANTHROPIC_DOUBLE_BASE_URL, timeout=10.0) as control:
        state = control.get(_A_DOUBLE_S_STATE)
        state.raise_for_status()
        diverged = state.json()["diverged"]
        offered = state.json()["held_tools"]

    refused: list[str] = []

    if diverged:
        refused.append(f"answers before it were asked something their recordings were "
                       f"not, in {diverged} - record from the first of them")

    judged_in_its_place = (offered != expected_tools and offered == [JUDGE_TOOL_NAME]
                           and _the_answer_before_submitted_a_fix(stored, answer))

    if not judged_in_its_place:
        if expected_tools is None:
            refused.append(f"answer [{answer}] kept no question to tell its call by")
        elif offered != expected_tools:
            refused.append(f"the held call was offered {offered}, where answer [{answer}] "
                           f"was given to a call offered {expected_tools}")

    if dry:
        print(f"shift: {shift}")
        print(f"diverged: {diverged or 'nothing'}")
        print(f"held call offered: {offered}")
        print(f"answer [{answer}] was given to a call offered: {expected_tools}")
        if judged_in_its_place:
            print(f"the held call is the explanation judge's, new by design after answer "
                  f"[{answer - 1}] submitted a fix: a run that is not dry records over "
                  f"answer [{answer}] on")
        unround = _what_does_not_come_back(stored, shift)
        print(f"moved there and back, not itself: {', '.join(unround) or 'none'}")

    if refused or dry:
        before_the_reset()
        for double in (ANTHROPIC_DOUBLE_BASE_URL, GROUNDING_JUDGE_ANTHROPIC_DOUBLE_BASE_URL):
            with httpx2.Client(base_url=double, timeout=10.0) as control:
                control.post("/double-control/reset").raise_for_status()

    if refused:
        raise RuntimeError(f"[{stored}]'s held call refused before it reached the real "
                           f"model: {'; '.join(refused)}")


# The field of a Messages API request listing the tools a call was offered.
_THE_TOOLS_OFFERED: Final = "tools"


def _the_answer_before_submitted_a_fix(stored: str, answer: int) -> bool:
    """Whether the set's answer before its `answer`th called submit_fix - the
    last the set holds once the walk from `answer` on is set aside."""
    kept = _the_set_named(stored)

    return (answer > 1 and len(kept) == answer - 1
            and SUBMIT_FIX.name in _the_tools_called_in(kept[-1]))


def _what_does_not_come_back(stored: str, shift: timedelta | None) -> list[str]:
    """The set-aside answers that are not themselves once moved by `shift` and
    back - which an answer recorded afresh and moved back would not be either.

    A date alone moves as its midnight would, so a shift of part of a day can
    bring one back a day off: the imprecision every replay already has.
    """
    if shift is None:
        return []

    return [answer.stem for answer in _the_set_named(f"{stored}{_THE_OLD_WALK}")
            if rebased(rebased(load(answer.stem), shift), -shift) != load(answer.stem)]


def _the_walk_is_recorded_afresh(stored: str) -> None:
    """Names where the held call and every one after it are recorded, then lets
    it go to the real model.

    Keeping arrivals where the set kept them: a replay moves a read's window by
    how late its question came, and an answer stored with no arrival beside it
    in a set that has them is served with none - or, put where an older answer
    was, with that one's.
    """
    with httpx2.Client(base_url=ANTHROPIC_DOUBLE_BASE_URL, timeout=10.0) as control:
        control.post(
            "/double-control/record",
            json={"name": f"{stored}{_THE_WALK_AFRESH}",
                  "keeps_arrivals": load_arrival(stored) is not None}
        ).raise_for_status()
        control.post("/double-control/release").raise_for_status()


def _put_the_walk_in_place(stored: str,
                           begins: int,
                           shift: timedelta | None) -> list[str]:
    """Puts the answers just recorded where the set-aside ones were, each moved
    into the world the set's anchor names, drops the set-aside ones, and says
    what the set now holds - or, where nothing was recorded, puts the old ones
    back.

    Moved back by the shift this run was seeded with. The answers before them
    are in the anchor's world, and a replay moves the whole set by one shift
    on the way in; an answer left in this run's world would land in every
    replay as many days late as this run came after the anchor - reading
    windows the incident is not in.
    """
    afresh = _the_set_named(f"{stored}{_THE_WALK_AFRESH}")

    if not afresh:
        _the_old_walk_is_put_back(stored)
        raise RuntimeError(f"[{stored}] recorded nothing from answer [{begins + 1}] - the old "
                           f"answers are put back")

    if shift is not None:
        for answer in afresh:
            _moved_back(answer.stem, shift)

    for old in _the_set_named(f"{stored}{_THE_OLD_WALK}"):
        _deleted(old)

    _moved(afresh, stored, begins)

    return [answer.stem for answer in _the_set_named(stored)]


def _the_double_stops_recording() -> None:
    """Takes the walk's double out of record mode before what it recorded is
    moved.

    A walk still recording - the wait for it timed out, or the run was
    interrupted - would otherwise go on forwarding paid calls and saving them
    under the afresh name after its answers had been put in place - where the
    next run's put-in-place finds them, and takes any beyond its own answers
    for its own, into the set after them.
    """
    with httpx2.Client(base_url=ANTHROPIC_DOUBLE_BASE_URL, timeout=10.0) as control:
        control.post("/double-control/reset").raise_for_status()


def _this_run_s_grounding_judging_moved_back(stored: str,
                                             shift: timedelta,
                                             started_at: float) -> None:
    """The grounding judge's answers for `stored` that this run wrote, moved
    back into the anchor's world by `shift`.

    A replay seeds the grounding judge's set by the walk's shift, as though it
    shared the write-up's world, so a grounding-judge answer left in this run's
    world would quote times that miss the replayed write-up by one such shift -
    and a flag on them would never meet the words it names. Only this run's, by
    when each was written: a walk that stopped before its write-up asked the
    grounding judge nothing, and an earlier answer was written in another run's
    world, which this run's shift does not measure."""
    for answer in _the_set_named(grounding_judged_as(stored)):
        if answer.stat().st_mtime >= started_at:
            _moved_back(answer.stem, shift)


def _moved_back(name: str, shift: timedelta) -> None:
    """One answer recorded in this run's world, and the instant its question
    arrived, moved back into the anchor's by `shift`."""
    save(name, rebased(load(name), -shift))

    arrived = load_arrival(name)
    if arrived is not None:
        save_arrival(name, arrived - shift)


def _the_write_up_was_asked_nothing_new(stored: str,
                                        *, before_the_reset: Callable[[], None],
                                        refusing: bool = True) -> None:
    """Refuses, at no cost, a run whose write-up was asked a question other
    than the one its recording answered.

    The synopsis is recorded over a replayed postmortem on the promise that the
    postmortem's input did not move; a write-up asked something new is that
    promise broken, and a synopsis written from its replayed answer would be
    written from a postmortem this code no longer produces. The double says
    which recordings were served a different question.

    Not `refusing` only where the write-up is known to have been asked
    something new before this change - a recording judged and then checked on
    later code by draws, which are never saved. The difference is said, and
    the synopsis recorded over the write-up the replay will serve.

    `before_the_reset` is called before the double is reset, so what it said
    of the write-up refused can still be kept.
    """
    with httpx2.Client(base_url=ANTHROPIC_DOUBLE_BASE_URL, timeout=10.0) as control:
        state = control.get(_A_DOUBLE_S_STATE)
        state.raise_for_status()
        changed = {name: part for name, part in state.json()["diverged"].items()
                   if _calls_the_write_up(RECORDINGS_DIR / f"{name}.json")}

        if not changed:
            return

        if not refusing:
            print(f"[{stored}]'s write-up was asked something its recording was not, in "
                  f"{changed} - recorded over all the same, as asked")
            return

        before_the_reset()
        control.post("/double-control/reset").raise_for_status()

    raise RuntimeError(
        f"[{stored}]'s write-up was asked something its recording was not, in {changed} - "
        f"the postmortem's input moved; refused before the synopsis reached the real model"
    )


def _the_walk_is_taken_from(source: str, stored: str, *, whole: bool = False) -> None:
    """Makes `stored` the walk `source` recorded, less Code-Fix's answers
    unless `whole`, with `source`'s write-up and anchor beside it.

    The write-up is copied to be replaced: a postmortem-only run records one in
    place of the set's own, and refuses a set holding none. The anchor because
    a postmortem-only run writes none, and without it the replayed walk's times
    are the day `source` was captured.

    Copied afresh every time rather than once, so a set taken from a walk that
    was since re-recorded is that walk, not the one before it.
    """
    answers = _the_set_named(source)
    if not answers:
        raise RuntimeError(f"[{source}] holds no walk to take [{stored}] from")

    called = [_the_tools_called_in(answer) for answer in answers]
    the_investigations_end = max(position for position, tools in enumerate(called)
                                 if ANSWER_TOOL in tools)
    the_write_up = next(position for position, tools in enumerate(called)
                        if SUBMIT_TOOL_NAME in tools)
    taken = answers if whole else answers[:the_investigations_end + 1] + answers[the_write_up:]

    for old in _the_set_named(stored):
        _deleted(old)

    for position, answer in enumerate(taken):
        named = stored if position == 0 else f"{stored}-{position + 1}"
        _copied(answer, RECORDINGS_DIR / f"{named}.json")

    anchor = the_anchor_file_for(source)
    if anchor.exists():
        shutil.copyfile(anchor, the_anchor_file_for(stored))
    else:
        the_anchor_file_for(stored).unlink(missing_ok=True)

    print(f"taken from [{source}]: {', '.join(path.stem for path in _the_set_named(stored))}")


def _the_tools_called_in(answer: Path) -> list[str]:
    return [block[NAME_KEY] for block in load(answer.stem).get(CONTENT_KEY, [])
            if block.get(TYPE_FIELD) == TOOL_USE_TYPE]


def _put_the_write_up_in_place(stored: str,
                               begins: int,
                               shift: timedelta | None) -> list[str]:
    """Swaps the set's old write-up for the one just recorded, each answer
    moved back into the anchor's world by `shift`, and says what the set now
    holds - nothing moved where there is no telling the shift, as nothing
    seeded was moved either.

    The old write-up's files go first, every one of them: a model that answers
    in one attempt where the last took two would otherwise leave the second
    behind, served to nothing until it is served to something.

    Moved back for `_put_the_walk_in_place`'s reason: the walk before it is in
    the anchor's world, and a replay moves the whole set by one shift.
    """
    afresh = _the_set_named(f"{stored}{_THE_WRITE_UP_AFRESH}")

    if not afresh:
        raise RuntimeError(f"[{stored}] recorded no write-up - the old one is left in place")

    if shift is not None:
        for answer in afresh:
            _moved_back(answer.stem, shift)

    for old in _the_set_named(stored)[begins:]:
        _deleted(old)

    _moved(afresh, stored, begins)

    return [answer.stem for answer in _the_set_named(stored)]


def _the_write_up_was_asked_for(incident_id: str,
                                may_take_seconds: float,
                                what: str = "write-up") -> None:
    """Waits until the walk's write-up - or `what` else comes last - is at the
    double, held.

    Bounded by the walk's own bound rather than by an investigation's: the
    write-up is among the walk's last calls, and a walk judged by the sustained
    rule reaches it well after an investigation's bound has passed. Sooner where
    the walk failed first, since a walk that failed asks for no write-up at all.
    """
    deadline = time.monotonic() + may_take_seconds

    with httpx2.Client(base_url=ANTHROPIC_DOUBLE_BASE_URL, timeout=10.0) as control:
        while True:
            state = control.get(_A_DOUBLE_S_STATE)
            state.raise_for_status()

            if state.json()["held"]:
                return

            failed_because = _why_the_walk_failed(incident_id)
            if failed_because is not None:
                raise RuntimeError(
                    f"incident [{incident_id}] stopped before its {what}: the walk "
                    f"failed with {failed_because}"
                )

            if time.monotonic() >= deadline:
                raise TimeoutError(
                    f"incident [{incident_id}] asked for no {what} within "
                    f"[{may_take_seconds:.0f}s]"
                )

            time.sleep(A_POLL_SECONDS)


def _the_held_call_is_the_write_up(incident_id: str,
                                   ends_as: IncidentStatus,
                                   tool: str = SUBMIT_TOOL_NAME,
                                   *, before_the_reset: Callable[[], None]) -> None:
    """Refuses the held call, at no cost, unless the incident has already ended
    as the case expects and the call was offered `tool` - the write-up's, or the
    synopsis's for a run recording that.

    The hold catches whichever call first finds the queue empty, and that is
    the write-up only for a walk that went where its replayed answers lead. One
    that went further - a resolution that never took, so the walk carried on
    into Code-Fix - had Code-Fix's first call held, released and paid for as
    though it were the write-up. The write-up is asked for only once the walk
    has ended, so an incident not yet at its ending is holding some other call.

    Its status alone does not tell: a walk that recommends or mitigates is at
    its ending before Code-Fix runs, so a Code-Fix call held after it passed
    as the write-up. So the held call is also the one offered the write-up's
    tool, which the double reports of the call it holds.

    `before_the_reset` is called before the double is reset, so what it said
    of the call refused can still be kept.
    """
    status = _the_status_of(incident_id)

    with httpx2.Client(base_url=ANTHROPIC_DOUBLE_BASE_URL, timeout=10.0) as control:
        state = control.get(_A_DOUBLE_S_STATE)
        state.raise_for_status()
        offered = state.json()["held_tools"]

        if status == ends_as and tool in offered:
            return

        before_the_reset()
        control.post("/double-control/reset").raise_for_status()

    raise RuntimeError(
        f"incident [{incident_id}] held a call offered {offered} while [{status}], "
        f"not one offered [{tool}] at [{ends_as}] - so not the call being recorded; "
        f"refused before it reached the real model"
    )


def _the_write_up_is_recorded_afresh(stored: str, afresh: str = _THE_WRITE_UP_AFRESH) -> None:
    """Names where the held write-up - or the synopsis, under its own `afresh`
    name - is recorded, then lets it go to the real model.

    Held until now so that the name is in place before the call goes out. The
    walk it writes up was replayed into this run's world, and its times are
    this run's only where the shop hangs them off the seeding: two runs act,
    judge and recover in different minutes, as two real ones would. So no time
    the replayed findings quote is checked against this run - the write-up
    states every time by name, and code writes it in from this run's record.
    """
    with httpx2.Client(base_url=ANTHROPIC_DOUBLE_BASE_URL, timeout=10.0) as control:
        control.post(
            "/double-control/record", json={"name": f"{stored}{afresh}"}
        ).raise_for_status()
        control.post("/double-control/release").raise_for_status()


class _CaptureMode(Enum):
    """What one run records afresh, and what it replays - one mode a run, since
    each says where the model's answers come from."""

    # The whole walk, from the real model - or, with `from_answer`, the walk
    # from that answer on.
    WHOLE = auto()
    # Every answer from the stored set, and nothing recorded.
    REPLAY = auto()
    # The write-up, and the synopsis written from it.
    POSTMORTEM_ONLY = auto()
    # The synopsis alone.
    SYNOPSIS_ONLY = auto()
    # The grounding judge alone.
    GROUNDING_JUDGE_ONLY = auto()


def _what_was_recorded_is_put_in_place(stored: str,
                                       mode: _CaptureMode,
                                       *, from_answer: int | None,
                                       asked_for_it: bool,
                                       begins: int,
                                       shift: timedelta | None,
                                       started_at: float) -> None:
    """Ends a capture on disk, and says what the set now holds: what was
    recorded over a stored set put in its place from `begins` on, moved back by
    `shift`, or the old answers kept where nothing was asked for.

    `asked_for_it` is whether the held call may have been let through to the
    real model, and is read only for the captures that hold one. A `WHOLE`
    capture has two endings: one recorded from an answer on holds a call and is
    spliced, and one recorded from its first answer holds none, and has written
    over the old set as it went.

    Every mode is named, so that a mode added is one mypy refuses until it says
    here what becomes of its answers.
    """
    match mode:
        case _CaptureMode.WHOLE if from_answer is not None:
            if asked_for_it:
                try:
                    _the_double_stops_recording()
                except BaseException:
                    # With nothing recorded, the set-aside answers are the only
                    # ones there are. Where something was, both stay where they
                    # are: the double may still be adding to the new ones.
                    if not _the_set_named(f"{stored}{_THE_WALK_AFRESH}"):
                        _the_old_walk_is_put_back(stored)
                    raise
                in_place = _put_the_walk_in_place(stored, begins, shift)
                print(f"recorded: {', '.join(in_place)}")
            else:
                _the_old_walk_is_put_back(stored)
                print(f"recorded: nothing - the walk was not recorded from answer "
                      f"[{from_answer}], and the old answers are put back")
        case _CaptureMode.WHOLE:
            discarded = _discard_what_was_not_answered_again(stored, started_at)
            written = [path.stem for path in _the_set_named(stored)]
            print(f"recorded: {', '.join(written) or 'nothing'}")
            if discarded:
                print(
                    f"discarded: {', '.join(path.stem for path in discarded)} "
                    f"- answers of a longer walk this run did not need"
                )
        case _CaptureMode.POSTMORTEM_ONLY:
            if asked_for_it:
                _the_double_stops_recording()
                in_place = _put_the_write_up_in_place(stored, begins, shift)
                print(f"recorded: {', '.join(in_place)}")
            else:
                print("recorded: nothing - the write-up was never asked for, and the old "
                      "one is left in place")
        case _CaptureMode.SYNOPSIS_ONLY:
            if asked_for_it:
                _the_double_stops_recording()
                in_place = _put_the_synopsis_in_place(stored, begins, shift)
                print(f"recorded: {', '.join(in_place)}")
            else:
                _the_old_synopsis_is_put_back(stored)
                print("recorded: nothing - the synopsis was never asked for, and the old "
                      "one is put back")
        case _CaptureMode.REPLAY | _CaptureMode.GROUNDING_JUDGE_ONLY:
            # The walk's own set was only read.
            pass
        case _:
            assert_never(mode)


def _the_next_unanswered_call_is_held() -> None:
    """Has the walk's double hold the next call none of its answers is left
    for, until it is released or the double is reset. A release lets every hold
    go, so a walk released after this is held again only if this is called
    again."""
    with httpx2.Client(base_url=ANTHROPIC_DOUBLE_BASE_URL, timeout=10.0) as control:
        control.post("/double-control/hold-when-dry").raise_for_status()


def _the_doubles_state_is_kept(into: Path | None) -> None:
    """Writes what each model double says of the walk - what it served, what it
    was asked that its recording was not, what it was asked at all - into
    `into`, one file a double; nothing where `into` is not given. `into` is
    made by `main`, before any case is driven.

    Taken the moment the walk is done with, before anything resets a double:
    the next case's first step resets the walk's, the intent's and the
    grounding judge's (`_no_walk_is_live`), and so does the quiet a `--hold` waits in, so a
    capture read off a held stack afterwards finds them empty and cannot tell
    a replay that asked what was recorded from one that did not.

    Every failure is said rather than raised, and stops only its own double's
    file - a double answering in a shape this does not expect, and a file that
    cannot be written, included: this runs on the way out of a case, and an
    error here would skip what puts the case's answers in place, and stand in
    for whatever ended the walk.
    """
    if into is None:
        return

    for file, double in _THE_DOUBLES_KEPT:
        try:
            with httpx2.Client(base_url=double, timeout=10.0) as control:
                state = control.get(_A_DOUBLE_S_STATE)
                state.raise_for_status()

            (into / file).write_text(json.dumps(state.json(), indent=2), encoding="utf-8")
        except Exception as failure:
            print(f"{file}: not kept - {failure!r}")
            continue

        print(f"{file}: kept in {into}")


def _a_keeper_of_the_doubles_state(into: Path | None) -> Callable[[], None]:
    """`_the_doubles_state_is_kept` into `into`, on the first call and never
    again.

    Once, because the first reset can come from either side: a refusal resets
    the doubles before the case's way out reaches its own keeping, and a state
    kept after that reset would write the emptied doubles over the one that
    says why the call was refused.
    """
    kept = False

    def keep() -> None:
        nonlocal kept
        if not kept:
            kept = True
            _the_doubles_state_is_kept(into)

    return keep


def _where_its_state_is_kept(into: Path | None,
                             recording: _Recording,
                             asked_for: list[_Recording]) -> Path | None:
    """The folder `recording`'s doubles are kept in: `into` itself for a run of
    one recording, and a folder in it named after the recording for a run of
    several, so no walk's state is written over another's."""
    if into is None or len(asked_for) == 1:
        return into

    return into / recording.name


def _capture(recording: _Recording,
             service: str,
             mode: _CaptureMode,
             *, over_a_moved_write_up: bool = False,
             from_answer: int | None = None,
             dry: bool = False,
             state_into: Path | None = None) -> None:
    """Drives the one incident this recording is of, and says what came of it.

    The name asked for on the command line is the *case*; the name on disk is
    that case as this run's `CODE_SEARCH` stores it. Converted here rather than
    in the mapping above, because a run records the world it is in - and the
    same case captured under two modes is two recordings of two different walks.

    `POSTMORTEM_ONLY` records the write-up, and the synopsis written from it,
    and nothing else: the rest of the walk replays its stored answers, rebased
    as the e2e suite rebases them, and the calls left unanswered go to the real
    model. A walk's answers are unchanged by a change to the postmortem alone,
    so paying for all of them again buys nothing but different answers to
    questions already settled.

    `SYNOPSIS_ONLY` records the synopsis alone, over the walk and its write-up
    replayed - and refuses, before anything is spent, a run whose write-up was
    asked anything its recording was not, unless `over_a_moved_write_up`.

    `GROUNDING_JUDGE_ONLY` records the grounding judge alone: the whole walk
    replays, write-up and synopsis included, and only the grounding judge's
    reading of them goes to the real model. Every capture but a plain replay
    records the grounding judge too, since whatever is written afresh is judged
    afresh.

    `from_answer`, a `WHOLE` capture's alone, records the walk from that answer
    of its set on, and everything after it: the answers before it replay, and
    the call none of them answers is held and refused, at no cost, unless each
    of them was asked what it was recorded to, as the double compares a
    question, and the call is the one that answer was given to - or, straight
    after an answer that submitted a fix, the explanation judge's. `dry` stops at
    the held call - says what was found, refuses it, and puts the set back as
    it was.

    Whatever a capture records over a stored set - the walk from an answer on,
    the write-up, the synopsis, or the grounding judge's answers alone - is
    moved back into the world the set's anchor names, the grounding judge's
    this run wrote with it,
    so the set replays as one walk.

    `state_into`, where given, keeps what each model double says of the walk
    there, as the walk is done with and before anything resets them.
    """
    stored = stored_as(recording.name)
    # Whether the walk's own answers come from its stored set.
    walk_replays = mode in (_CaptureMode.REPLAY, _CaptureMode.GROUNDING_JUDGE_ONLY)
    # Handed to every refusal that resets a double, and called first on the
    # way out: whichever comes first keeps the state, and nothing after it
    # writes the emptied doubles over it.
    keep_the_doubles_state = _a_keeper_of_the_doubles_state(state_into)
    print(f"=== {stored} ===")

    # A set that seeds no scenario has no anchor, so its stored answers replay
    # with the dates they were recorded at, and what is recorded over them is
    # asked about an alert of today: a write-up once blamed the Investigator
    # for a window that had ended at its own alert, eight days before.
    if recording.scenario is None and (
            from_answer is not None
            or mode not in (_CaptureMode.WHOLE, _CaptureMode.REPLAY)):
        raise RuntimeError(f"[{stored}] seeds no scenario, so it has no anchor to move its "
                           f"stored answers by - record it whole")

    # First, before the double is armed: arming resets it and enters record
    # mode, which would put a walk still live from earlier on the paid line,
    # under this case's name.
    _no_walk_is_live()

    walk_from = (stored_as(recording.walk_from)
                 if mode is _CaptureMode.POSTMORTEM_ONLY and recording.walk_from else None)

    # Once no walk can still be adding to them, and before anything is moved.
    _nothing_is_left_over(stored, *([walk_from] if walk_from else []))

    if walk_from:
        _the_walk_is_taken_from(walk_from, stored, whole=recording.the_whole_walk)

    # Where in the set what is recorded afresh goes.
    match mode:
        case _CaptureMode.WHOLE if from_answer is not None:
            begins = _the_walk_is_set_aside_from(stored, from_answer)
        case _CaptureMode.POSTMORTEM_ONLY:
            begins = _where_the_write_up_begins(stored)
        case _CaptureMode.SYNOPSIS_ONLY:
            begins = _the_old_synopsis_is_set_aside(stored)
        case _CaptureMode.WHOLE | _CaptureMode.REPLAY | _CaptureMode.GROUNDING_JUDGE_ONLY:
            begins = 0
        case _:
            assert_never(mode)

    afresh_only = mode in (_CaptureMode.POSTMORTEM_ONLY, _CaptureMode.SYNOPSIS_ONLY)
    # Whether part of the set replays and what follows it is recorded over it.
    spliced = afresh_only or from_answer is not None

    if not walk_replays and not spliced:
        _arm_the_double(stored)

    # Read before anything is written, and from the clock the files are stamped
    # by: what makes an answer stale is that this run did not write it, and
    # every comparison after this point is against this moment.
    started_at = time.time()

    # The set-aside answers go back wherever this stops before the walk is
    # under way, so a run that never got as far as the held call changes
    # nothing on disk.
    try:
        _a_world_this_recording_can_be_captured_in()

        # A walk that replays is answered about the world it was recorded in,
        # so the shop is told that world's anchor before it seeds. Not on a
        # fresh capture: its world is the one this run writes the anchor of.
        if walk_replays or spliced:
            the_recorded_anchor_was_staged(recording.name)

        staged = (
            _stage(recording.scenario) if recording.scenario
            else _Staged(seeded_at=None, rule_uid=None)
        )

        if not walk_replays and not spliced:
            _write_the_anchor(stored, staged.seeded_at)

        # After staging, because the rebasing reads when this world was seeded;
        # and record mode after the seeds, because a seed is served ahead of
        # it. A replay is seeded here too, and by the suite's own seeder:
        # answers served as they were stored name instants from the day they
        # were recorded, and the walk replaying them is in a world staged today.
        # The synopsis-only seeding is the whole set, its synopsis already set
        # aside, and so is a walk's recorded from an answer on.
        if mode is _CaptureMode.POSTMORTEM_ONLY:
            the_model_answers_from(recording.name, less_postmortem=True)()
        elif walk_replays or spliced:
            the_model_answers_from(recording.name)()

        # The shift the seeding just moved the set by, taken once and from the
        # suite's own reading, so the answers recorded afresh - the walk's,
        # the write-up's, the synopsis's or the grounding judge's alone - go back into
        # the anchor's world by exactly what brought the others out of it.
        shift = (how_far_the_world_has_moved_since(stored)
                 if spliced or mode is _CaptureMode.GROUNDING_JUDGE_ONLY else None)

        if mode is not _CaptureMode.REPLAY and not dry:
            _arm_the_grounding_judge(stored)

        # After the seeding, never before it: seeding resets the double first,
        # and a reset ends whatever hold a case had already armed - which left a
        # walk answered straight through while its case waited for a held first
        # turn.
        if recording.and_then:
            recording.and_then()

        if from_answer is not None:
            # Before the alert, not once the case is done with the walk as the
            # write-up's is: the call recorded from can come seconds in. A call
            # finding the queue dry before the hold would be refused by the
            # double, not forwarded - a free rerun, never a paid one.
            _the_next_unanswered_call_is_held()

        incident_id = _an_incident_was_opened_by(
            service, recording.alert_name, staged.rule_uid, recording.scenario,
            a_false_alarm=recording.a_false_alarm
        )
    except BaseException:
        if from_answer is not None:
            _the_old_walk_is_put_back(stored)
        raise

    print(f"incident [{incident_id}] drove scenario [{recording.scenario or 'none'}]")

    # Whether the held call may have been let through to the real model. Set
    # before the release is sent: a release whose reply is lost may still have
    # let it go.
    asked_for_it = False

    # The account is printed whatever happened to the walk. A walk that never
    # finished is the one whose timeline is worth reading - it is the only
    # record of how far it got and what it was doing when it stopped - and
    # printing it only on the way out meant the one failure nobody could
    # diagnose was the only one anybody needed to.
    try:
        if recording.once_opened:
            recording.once_opened(incident_id)

            # Armed again, because a release lets every hold go: the lead
            # written mid-investigation releases the first turn it held, which
            # took the hold armed before the alert with it, and the call
            # recorded from then found the queue dry with nothing to catch it -
            # refused, and waited for until the walk's whole bound had passed.
            if from_answer is not None:
                _the_next_unanswered_call_is_held()

        if afresh_only:
            # Held rather than recorded straight away: the write-up is the one
            # call paid for, and where it is recorded is named before it goes
            # out. Armed only once the case is done with the walk, because a
            # release lets every hold go - and the lead written mid-investigation
            # releases the first turn, which took this hold with it and left the
            # write-up asking an empty queue. Arming it this late relies on the
            # walk still having replayed answers to spend, which it spends over
            # minutes; a walk that ran dry first had its write-up refused, failed
            # for it, and is reported as that by the wait below. A case that ends
            # the walk itself does it after this, in `resolved_by`, since the
            # write-up is then the walk's very next call. The synopsis is held
            # the same way, the write-up being replayed ahead of it.
            _the_next_unanswered_call_is_held()

        if recording.resolved_by:
            recording.resolved_by(incident_id)

        match mode:
            case _CaptureMode.WHOLE if from_answer is not None:
                _the_write_up_was_asked_for(incident_id, recording.may_take_seconds,
                                            what=f"answer [{from_answer}]")
                _the_held_call_is_the_answer(stored, from_answer, shift, dry=dry,
                                             before_the_reset=keep_the_doubles_state)

                if dry:
                    return

                asked_for_it = True
                _the_walk_is_recorded_afresh(stored)
            case _CaptureMode.POSTMORTEM_ONLY:
                _the_write_up_was_asked_for(incident_id, recording.may_take_seconds)
                _the_held_call_is_the_write_up(incident_id, recording.ends_as,
                                               before_the_reset=keep_the_doubles_state)
                asked_for_it = True
                _the_write_up_is_recorded_afresh(stored)
            case _CaptureMode.SYNOPSIS_ONLY:
                _the_write_up_was_asked_for(incident_id, recording.may_take_seconds,
                                            what="synopsis")
                _the_held_call_is_the_write_up(incident_id, recording.ends_as,
                                               tool=OVERVIEW_TOOL_NAME,
                                               before_the_reset=keep_the_doubles_state)
                _the_write_up_was_asked_nothing_new(stored,
                                                    before_the_reset=keep_the_doubles_state,
                                                    refusing=not over_a_moved_write_up)
                asked_for_it = True
                _the_write_up_is_recorded_afresh(stored, afresh=_THE_SYNOPSIS_AFRESH)
            case _CaptureMode.WHOLE | _CaptureMode.REPLAY | _CaptureMode.GROUNDING_JUDGE_ONLY:
                # No call of theirs is held.
                pass
            case _:
                assert_never(mode)

        _the_walk_came_to_a_stop(incident_id, recording.may_take_seconds)

        # Once the walk has stopped, and only then: a walk that never got as
        # far as the write-up asked the grounding judge nothing, and the set it
        # had before is still the last one taken.
        if mode is not _CaptureMode.REPLAY:
            _the_grounding_judge_s_set_is_this_run_s(stored, started_at)

        if mode is _CaptureMode.GROUNDING_JUDGE_ONLY:
            _the_replay_held_under_the_grounding_judge(stored, incident_id)
    finally:
        # Each step runs whatever the one before it raised, an interrupt
        # included: a step skipped here leaves the double recording, and paid
        # for, or a set's old answers out of it.
        try:
            # First, before anything below resets the walk's double - and nothing,
            # where a refusal already kept the state before its own reset.
            keep_the_doubles_state()
        finally:
            try:
                # Once, for every mode that records over a stored set, and whatever
                # stopped it: a refusal leaves the grounding judge's answers on disk
                # all the same. After the grounding-judge-only replay printed their
                # flags, so each is printed as it was raised.
                if mode is not _CaptureMode.REPLAY and shift is not None:
                    _this_run_s_grounding_judging_moved_back(stored, shift, started_at)
            finally:
                try:
                    # Put in place before the walk is held to its case, whatever
                    # comes of it: a capture refused is still kept on disk, as every
                    # one is, and git gives the old answers back for nothing where
                    # the paid ones are gone.
                    _what_was_recorded_is_put_in_place(stored, mode, from_answer=from_answer,
                                                       asked_for_it=asked_for_it, begins=begins,
                                                       shift=shift, started_at=started_at)
                finally:
                    print("timeline:")
                    for entry in _the_timeline_of(the_incidents_events(incident_id)):
                        print(entry)

    # Held to its case only once the walk has stopped, and after the timeline is
    # out - so a refusal is read beside the account of what earned it.
    _the_walk_did_what_this_recording_is_of(
        recording, incident_id, the_incidents_events(incident_id)
    )

    if not walk_replays:
        _what_went_well_came_as_items(stored, started_at)


def _the_replay_held_under_the_grounding_judge(stored: str, incident_id: str) -> None:
    """Says every flag the grounding judge raised on the replayed set - none,
    said as such - and refuses the set where the grounding judge moved the
    walk off its recording.

    The grounding judge reads a replayed write-up live, and a flag it keeps on a first
    attempt sends that attempt back. The walk's double, seeded and not
    recording, then serves its next recorded answer to a question that answer
    never met - which the double reports as a divergence - or, where nothing
    was recorded after it, runs dry, and the overview is given up. Either is
    what every replay of the set would do, so the set is one to re-record. A
    raw flag is not: one the judge got wrong is dropped, and one kept on a
    last attempt is only logged, and the replay holds either way. So the
    flags are printed, and the refusal rests on what the walk did. The judge
    answers are kept for the re-record to replace.

    A divergence is the grounding judge's only where it raised a flag. A judge
    moves a walk by sending something back, and it has nothing to send without one -
    so a divergence beside no flag at all was there before the judge read
    anything: every replay of a set whose write-up is asked the number of the
    pull request it opens is asked a number its recording never saw. It is
    said, and the set holds. Counted on the raw flags rather than the kept
    ones, which only the agent works out: a flag it dropped refuses a set
    that would have held, which costs a re-record, where the other way round
    would keep a set every replay walks differently.
    """
    with httpx2.Client(base_url=ANTHROPIC_DOUBLE_BASE_URL, timeout=10.0) as control:
        state = control.get(_A_DOUBLE_S_STATE)
        state.raise_for_status()
        diverged = state.json()["diverged"]

    flagged = False
    for answer in _the_set_named(grounding_judged_as(stored)):
        flags = _the_flags_in(answer)
        flagged = flagged or bool(flags)
        if not flags:
            print(f"{answer.stem}: no flags")
        for flag in flags:
            print(f"{answer.stem}: flagged [{flag.get(QUOTE_FIELD)}] against "
                  f"{flag.get(ROWS_FIELD)} - {flag.get(WHY_FIELD)}")

    if diverged and not flagged:
        print(f"[{stored}] was asked something its recording was not, in {diverged}, "
              f"with no flag raised - there before the grounding judge, and held")

    with psycopg.connect(DATABASE_URL) as connection:
        synopsis = synopses.get_by_incident(connection, incident_id)

    reasons = [*([f"the grounding judge flagged a claim and the walk was asked something "
                  f"its recording was not, in {diverged}"]
                 if diverged and flagged else []),
               *([f"its overview was given up: {synopsis.withheld_because}"]
                 if synopsis is not None and synopsis.overview is None else [])]
    if reasons:
        raise RuntimeError(f"REJECTED: [{stored}] needs a re-record - {'; '.join(reasons)}")


def _the_flags_in(answer: Path) -> list[dict[str, Any]]:
    """Each flag one of the grounding judge's recorded answers raised, as it
    came."""
    return [flag for block in load(answer.stem).get(CONTENT_KEY, [])
            if block.get(TYPE_FIELD) == TOOL_USE_TYPE and block.get(NAME_KEY) == JUDGE_TOOL_NAME
            and isinstance(flags := block.get(INPUT_KEY, {}).get(FLAGS_FIELD), list)
            for flag in flags if isinstance(flag, dict)]


def _the_grounding_judge_s_set_is_this_run_s(stored: str, started_at: float) -> None:
    """Leaves the grounding judge's answers for `stored` as this run recorded
    them, and says what they are - the earlier set's that this run did not
    answer again discarded, for `_discard_what_was_not_answered_again`'s
    reason: a grounding judge served an answer to a reading it never made
    quotes words the write-up does not say."""
    judged = grounding_judged_as(stored)
    discarded = _discard_what_was_not_answered_again(judged, started_at)
    written = [path.stem for path in _the_set_named(judged)]
    print(f"grounding-judged: {', '.join(written) or 'nothing'}")
    if discarded:
        print(f"discarded: {', '.join(path.stem for path in discarded)} - the grounding "
              f"judge's answers to an earlier write-up")


def _what_went_well_came_as_items(stored: str, started_at: float) -> None:
    """Refuses a write-up recorded this run whose what-went-well came as plain
    sentences rather than items that may name their row.

    That is the shape answers came in before rows were asked for, and
    `checking` holds it to none of its rules about timing, so the recordings
    made in it still replay - which lets a live answer in it pass every check
    unread, a span of the model's own and all. Only this run's answers: the
    set's older ones are in the old shape by right. After the walk is held to
    its case, and with nothing deleted, as there.
    """
    plain = [answer.stem for answer in _the_set_named(stored)
             if answer.stat().st_mtime >= started_at
             and any(isinstance(item, str) for item in _what_went_well_in(answer))]

    if plain:
        raise AssertionError(
            f"[{stored}] recorded what went well as plain sentences in {plain} - the "
            f"shape before rows were asked for, which no check holds to its timing"
        )


def _what_went_well_in(answer: Path) -> list[Any]:
    """Each item of what went well a write-up's answer submitted, as it came."""
    return [item for block in load(answer.stem).get(CONTENT_KEY, [])
            if block.get(TYPE_FIELD) == TOOL_USE_TYPE and block.get(NAME_KEY) == SUBMIT_TOOL_NAME
            and isinstance(lessons := block.get(INPUT_KEY, {}).get(LESSONS_FIELD), dict)
            and isinstance(went_well := lessons.get(WENT_WELL_FIELD), list)
            for item in went_well]


def _what_the_cases_read(leaving_out: list[str]) -> set[str]:
    """The recordings the e2e cases replay, less those of the cases left out.

    Read off the cases themselves - every recording's name a case file uses - so
    that `all` is exactly what this mode's replay reads. Which cases a mode runs
    is decided once, by the session that brings its stack up; the replay follows
    that decision, and so does this, rather than a second list of names per mode
    that could come to disagree with it.

    A case left out that is not there is refused: the session naming a file
    that was renamed would otherwise leave nothing out, and `all` would quietly
    record every set the mode does not read, at a real investigation each.
    """
    spelled = {constant: name for constant, name in vars(the_e2e_suites_names).items()
               if constant.startswith(_A_RECORDINGS_NAME) and isinstance(name, str)}
    cases = {case.name: case for case in _THE_CASES.glob("test_*.py")}
    left_out = {Path(case).name for case in leaving_out}

    missing = sorted(left_out - cases.keys())
    if missing:
        raise SystemExit(f"cases to leave out that are not in {_THE_CASES}: "
                         f"{', '.join(missing)}")

    read: set[str] = set()

    for name, case in cases.items():
        if name in left_out:
            continue

        tree = ast.parse(case.read_text(encoding="utf-8"), filename=str(case))
        read |= {spelled[node.id] for node in ast.walk(tree)
                 if isinstance(node, ast.Name) and node.id in spelled}

    return read


def _what_was_asked_for(names: list[str], leaving_out: list[str]) -> list[_Recording]:
    """The recordings named, or every one this mode's replay reads.

    An unknown name is refused rather than recorded under: the mapping is the
    whole point of taking names alone, and a typo would otherwise cost a real
    investigation and store its answer where nothing reads it. `all` is held to
    the same rule - every recording the cases this mode runs read, and none that
    only a case it leaves out does.
    """
    known = {recording.name: recording for recording in EVERY_RECORDING}

    if names == [EVERY_RECORDING_KEYWORD]:
        read = _what_the_cases_read(leaving_out)
        return [recording for recording in EVERY_RECORDING if recording.name in read]

    unknown = [name for name in names if name not in known]
    if unknown:
        raise SystemExit(
            f"unknown recording(s): {', '.join(unknown)} - "
            f"known: {', '.join(known)}, or '{EVERY_RECORDING_KEYWORD}'"
        )

    return [known[name] for name in names]


def _the_two_declarations_of_a_fix_agree() -> None:
    """Refuses to start if the recorder and the grader disagree about fixes.

    Which walks have to come back with a patch is said twice, and has to be: the
    table below carries more than that - actions taken, hypotheses formed - while
    the grader wants only the names. So they are not merged; they are checked
    against each other, here, before a single token is spent.

    Drifting apart is not a loud failure otherwise. A scenario added to one and
    not the other leaves either a paid recording nobody refuses when the fix
    stops arriving, or a grader reporting a case as silent that was never
    supposed to speak.
    """
    recorder_says = {
        recording.name for recording in EVERY_RECORDING
        if _A_FIX_WAS_PROPOSED in recording.must_have
    }

    if recorder_says != set(THE_RECORDINGS_THAT_MUST_CARRY_A_FIX):
        raise SystemExit(
            f"the two declarations of which walks must carry a fix disagree: this "
            f"script expects {sorted(recorder_says)}, and "
            f"THE_RECORDINGS_THAT_MUST_CARRY_A_FIX says "
            f"{sorted(THE_RECORDINGS_THAT_MUST_CARRY_A_FIX)}. Put them back in "
            f"step before recording anything"
        )


def _what_led_to(error: BaseException) -> list[BaseException]:
    """Every error `error` was raised from or over, the nearest first."""
    led_to_it: list[BaseException] = []
    unread = [error]

    while unread:
        later = unread.pop(0)
        for earlier in (later.__cause__, later.__context__):
            if earlier is not None and earlier not in (error, *led_to_it):
                led_to_it.append(earlier)
                unread.append(earlier)

    return led_to_it


def main() -> int:
    # The timeline printed at the end quotes the model, and the model writes
    # arrows and dashes this console cannot encode - a Windows terminal defaults
    # to a legacy codepage, and printing one character outside it raises. That
    # ended a *paid* run in a traceback after the recordings were safely on
    # disk, which reads as a failed recording and invites running it again.
    #
    # Asked whether it is a real stream rather than cast to one. `sys.stdout`
    # is only a `TextIOWrapper` when it is attached to a console or a file -
    # something that captures it hands over an object with no encoding to set,
    # and a cast would turn a check mypy can do into an `AttributeError` at the
    # top of a run that has already been paid for.
    # `line_buffering` for a second reason, and it is the one that shows. A run
    # this long is always started in the background with its output redirected,
    # and Python block-buffers a redirected stream - so the file stays empty of
    # everything this script says while the httpx2 logs, which go through
    # `logging`, fill it. Every line of progress then arrives at once, at the
    # end, which is exactly when nobody needs it: the question a person asks of
    # a run like this is how far it has got, and the answer was in the buffer.
    if isinstance(sys.stdout, TextIOWrapper):
        sys.stdout.reconfigure(
            encoding="utf-8", errors="replace", line_buffering=True
        )

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "names",
        nargs="+",
        help=f"the recordings to capture, or '{EVERY_RECORDING_KEYWORD}' for every one "
             f"this mode's replay reads; each stages the scenario and fires the alert "
             f"it belongs to"
    )
    parser.add_argument(
        "--leaving-out",
        action="append",
        default=[],
        help=f"an e2e case file this mode does not run, so that "
             f"'{EVERY_RECORDING_KEYWORD}' leaves out what only it reads - passed by "
             f"the record session, from the list the replay session runs by"
    )
    parser.add_argument("--service", default=THE_SERVICE_NAME)
    # One mode a run: what it records afresh, and what it replays.
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument(
        "--replay",
        action="store_true",
        help="serve the stored recordings instead of calling the real API"
    )
    modes.add_argument(
        "--postmortem-only",
        action="store_true",
        help="replay each walk's stored answers and record only its write-up, and the "
             "synopsis written from it, afresh"
    )
    modes.add_argument(
        "--synopsis-only",
        action="store_true",
        help="replay each walk and its write-up, and record only its executive synopsis "
             "afresh - refusing, before anything is spent, a walk whose write-up was "
             "asked anything its recording was not"
    )
    parser.add_argument(
        "--over-a-moved-write-up",
        action="store_true",
        help="with --synopsis-only, record the synopsis even where the write-up was asked "
             "something its recording was not - for a write-up known to have moved before "
             "this change - saying so rather than refusing"
    )
    modes.add_argument(
        "--grounding-judge-only",
        action="store_true",
        help="replay each walk, its write-up and its synopsis, and record only what the "
             "grounding judge answers of them"
    )
    modes.add_argument(
        "--from-answer",
        type=int,
        metavar="N",
        help="replay each walk's stored answers before its Nth, and record the walk "
             "afresh from there - refusing, before anything is spent, a walk whose "
             "earlier answers were asked anything their recordings were not, or whose "
             "held call is not the one its Nth answer was given to, unless it is the "
             "explanation judge's straight after an answer that submitted a fix"
    )
    parser.add_argument(
        "--dry",
        action="store_true",
        help="with --from-answer, stop at the call that would be recorded: say whether "
             "it would be, refuse it, and leave every recording as it was"
    )
    parser.add_argument(
        "--state-into",
        type=Path,
        metavar="DIR",
        help="keep what each model double says of a walk - served, diverged, asked - in "
             "DIR as each walk is done with, before anything resets them; in a folder "
             "named after the recording where several are asked for"
    )
    parser.add_argument(
        "--hold",
        action="store_true",
        help="keep the stack up once every capture is done, until Enter - so what "
             "the walks left on the record can be read, or recorded against"
    )
    arguments = parser.parse_args()
    mode = (_CaptureMode.REPLAY if arguments.replay
            else _CaptureMode.POSTMORTEM_ONLY if arguments.postmortem_only
            else _CaptureMode.SYNOPSIS_ONLY if arguments.synopsis_only
            else _CaptureMode.GROUNDING_JUDGE_ONLY if arguments.grounding_judge_only
            else _CaptureMode.WHOLE)

    # The first answer is the whole walk, which a plain capture records.
    if arguments.from_answer is not None and arguments.from_answer < 2:
        parser.error("--from-answer starts at the second answer; the first is a whole "
                     "capture, with no option")

    if arguments.dry and arguments.from_answer is None:
        parser.error("--dry is --from-answer's")

    if arguments.over_a_moved_write_up and mode is not _CaptureMode.SYNOPSIS_ONLY:
        parser.error("--over-a-moved-write-up is --synopsis-only's")

    _the_two_declarations_of_a_fix_agree()

    asked_for = _what_was_asked_for(arguments.names, arguments.leaving_out)

    # Made before any case is driven, so a folder that cannot be made is
    # refused before anything is spent.
    kept_in = {recording.name: _where_its_state_is_kept(arguments.state_into, recording,
                                                        asked_for)
               for recording in asked_for}
    for folder in kept_in.values():
        if folder is not None:
            try:
                folder.mkdir(parents=True, exist_ok=True)
            except OSError as error:
                parser.error(f"--state-into: [{folder}] cannot be made - {error}")

    failed: list[str] = []
    left_quiet = True

    # One failure does not end the run. The stack is up and paid for by the
    # time anything is captured, and a scenario that fails to record is a
    # reason to look at that scenario - not a reason to throw away the four
    # recordings that would have worked. A walk that will not stop does end
    # it: nothing captured after it could be trusted.
    for position, recording in enumerate(asked_for):
        left_before = _what_an_earlier_run_left(stored_as(recording.name))

        try:
            _capture(recording, arguments.service, mode,
                     over_a_moved_write_up=arguments.over_a_moved_write_up,
                     from_answer=arguments.from_answer,
                     dry=arguments.dry,
                     state_into=kept_in[recording.name])
        except _AWalkIsStillLive as error:
            print(f"STOPPED at {recording.name}: {error}")
            failed.extend(left.name for left in asked_for[position:])
            left_quiet = False
            break
        except Exception as error:
            print(f"FAILED {recording.name}: {error!r}")
            failed.append(recording.name)
            led_to_it = _what_led_to(error)
            if led_to_it:
                print(f"  after: {' <- '.join(map(repr, led_to_it))}")

            # An interrupt ends the run, whatever the capture's way out raised
            # over it: the next recording is one more paid for.
            for earlier in led_to_it:
                if isinstance(earlier, KeyboardInterrupt):
                    raise earlier from None
        finally:
            # A synopsis set aside and never recorded over goes back, wherever
            # the capture stopped - nothing, where none was set aside, and never
            # one an earlier run left, which this capture did not set aside.
            if mode is _CaptureMode.SYNOPSIS_ONLY and not left_before:
                _the_old_synopsis_is_put_back(stored_as(recording.name))

    # The stack left quiet, for a `--hold` to be read against and for nothing
    # to be mid-call when it comes down. Not asked again after a walk already
    # would not stop: that is one more whole bound spent learning the same.
    if left_quiet:
        try:
            _no_walk_is_live()
        except _AWalkIsStillLive as error:
            print(f"NOT QUIET at the end: {error}")
            left_quiet = False

    print(f"captured {len(asked_for) - len(failed)} of {len(asked_for)}")
    if failed:
        print(f"failed: {', '.join(failed)}")

    # The stack comes down the moment this returns, and every incident with it.
    if arguments.hold:
        print("holding the stack: press Enter, or interrupt, to bring it down")
        wait_until_told_to_stop()

    return 1 if failed or not left_quiet else 0


if __name__ == "__main__":
    sys.exit(main())

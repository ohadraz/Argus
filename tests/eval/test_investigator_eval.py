from __future__ import annotations

import json
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from fractions import Fraction
from unittest.mock import create_autospec

import pytest
from agent_runtime import (
    Bound,
    Budget,
    Conversation,
    Conversations,
    ModelPolicy,
    ToolCall,
    ToolDefinition,
    Transcript,
    Turn,
    build_llm_client,
)
from argus_testkit.assertions import Assertion, all_of, at_least
from argus_testkit.scenario import Scenario
from conversation_contract import Leads, Meaning, Standing, ThreadMessage
from core import new_id, parse_iso, the_minute, the_second, to_iso
from core.models import AlarmClaim, Alert, a_chat_message
from core.replay import Recorder
from evidence_contract import (
    ChangeEvent,
    ChangeKind,
    DatedEntry,
    DeploymentChanges,
    EvidenceWindows,
    FlagChange,
    LogsRead,
    MetricBucket,
    Ownership,
    PodPlacement,
    RolloutAccount,
    RolloutProgress,
    RuleLine,
    RuleReading,
    ServiceDependency,
    as_a_change,
    the_changed_file_it_names,
)
from incident_events import Publisher
from investigation_agent import (
    ANSWER_TOOL,
    BRIEF,
    LOGS_TOOL,
    ONE_TURN_LEFT,
    WEIGH_IN_THE_LAST_TURN,
    EvidenceReads,
    Findings,
    InvestigationSettings,
    Investigator,
    LogFetcher,
    MetricsFetcher,
    investigator_tools,
)
from investigation_contract import (
    EstablishedOnset,
    FailureMode,
    HowTheMinuteIsKnown,
    Hypothesis,
    Reading,
    RetrievalChannel,
)
from llm_anthropic import (
    AnthropicProvider,
    AnthropicSettings,
    a_notice_channel_for,
    to_tool,
)
from mitigation_contract import REVERT_FEATURE_FLAG, ActionIdentity, Attempt

from tests.framework.assertions import the_cause_was_identified_as
from tests.framework.investigating import (
    asked_with,
    the_configured_thresholds,
    what_the_read_tier_offers_the_investigator,
)
from tests.framework.models import the_configured_models
from tests.framework.pooling import Outcome, Setup, the_samples_taken
from tests.framework.sampling import AT_ONCE, the_passes_needed, the_runs_per_case
from tests.framework.spending import Spend, Tally

# The chat platform's name, as its adapter gives it - what a reader is
# told a report came from, and what its references are filed under.
THE_CHAT_PLATFORM = "Slack"

# An eval judges the model's judgement, not Argus's plumbing, so it talks to the
# real API and spends tokens every run. Each run is now a whole investigation -
# the model chooses which channel to read, over what window, and when it has
# seen enough - which is the thing worth measuring: the loop hands it three
# tools and no sequence, so what it does with them *is* the behaviour.
#
# The evidence below is pinned in this file rather than pulled from the Target
# Service on purpose: if the fixture can drift, a change in the score no longer
# tells you anything about the model. The retrieval seams serve it as the real
# ones would - a window in, only what falls inside it out - so a cause outside
# the window the model asked for is genuinely not in front of it, and widening
# is a decision it has to make rather than one the fixture makes for it.
needs_the_real_api = pytest.mark.skipif(
    not AnthropicSettings().anthropic_api_key,
    reason="no ANTHROPIC_API_KEY: an eval has nothing to measure without the real model"
)

# The model samples, so one call is a draw and not a verdict. Each case is run
# this many times and scored as a rate - as many as the run asks for, ten unless
# it says otherwise (`sampling`, which says why ten).
#
# Not what to cut when a run costs too much - `sampling` says why ten, and
# below it a batch checks the harness rather than the model. The thing to run
# less of is *cases*: `-k` selects them, each batch pools with the last, and one
# case is `RUNS_PER_CASE` walks.
RUNS_PER_CASE = the_runs_per_case()

# What a single batch is allowed to conclude: that something broke, and nothing
# finer. A rate from one batch is compared against the bar below and never
# written into it - a threshold fitted to one batch claims a precision a batch
# does not have. `pooling` holds the depths at which a pool may be acted
# on and re-derived from, and every sample a run takes is appended there so that
# reaching those depths is a matter of running again rather than paying once.
#
# The case names below are what a sample is filed under. They are spelled out
# rather than taken from the test's own name, because a pool outlives a rename.
THIS_EVAL = "investigator"
CASE_THE_FLAG_TOGGLE = "flag-toggled-on-is-identified"
CASE_THE_FLAG_TOGGLE_S_STATES = "flag-toggle-names-the-states-it-moved-between"
CASE_NO_CHANGE_EVENT = "no-change-event-stays-undetermined"
CASE_THE_CONVERGED_ROLLOUT = "bad-deployment-is-told-from-an-in-flight-compatibility-break"
CASE_THE_UNRELATED_CHANGE = "unrelated-change-is-not-blamed"
CASE_THE_LOWER_BOUND = "lower-bound-onset-is-read-past"
CASE_THE_UPSTREAM_FAILURE = "upstream-dependency-failure-is-identified"
CASE_THE_INTERNAL_FAILURE = "internal-dependency-failure-is-told-from-upstream"
CASE_THE_MOVED_PORT = "config-induced-failure-is-told-from-a-bad-deployment"
CASE_THE_MOVED_PORT_S_SUBJECT = "config-induced-failure-names-the-deployment-it-came-in"
CASE_THE_REWRITTEN_SUM = "bad-deployment-is-told-from-a-config-change"
CASE_THE_REWRITTEN_SUM_S_SUBJECT = "bad-deployment-names-the-deployment-it-came-in"
CASE_THE_SATURATION = "demand-saturation-is-identified"
CASE_THE_LEAK = "resource-leak-is-told-from-demand-saturation"
CASE_THE_FLAPPING_AUTOSCALER = "autoscaling-pathology-is-told-from-demand-saturation"
CASE_THE_STOPPED_ROLLOUT = "in-flight-compatibility-break-is-told-from-a-bad-deployment"
CASE_THE_SILENT_CORRUPTION = "silent-data-corruption-is-told-from-a-flag-toggle"
CASE_THE_DEPLOYED_CORRUPTION = "silent-data-corruption-is-told-from-a-bad-deployment"
CASE_THE_STOPPED_READINGS = "monitoring-blind-spot-is-told-from-a-bad-deployment"
CASE_A_WINDOW_THAT_STOPS = "a-window-that-stops-is-not-read-as-a-well-service"
CASE_THE_RENAMED_CONVENTION = "monitoring-configuration-drift-is-told-from-a-blind-spot"
CASE_THE_STALE_CACHE = "state-divergence-is-told-from-silent-data-corruption"
CASE_THE_DEGRADED_ANSWERS = "output-quality-degradation-is-told-from-a-bad-deployment"
CASE_THE_MOVED_REPLICA = "accelerator-heterogeneity-is-told-from-output-quality-degradation"
CASE_A_REPLICA_MOVED_ON_ITS_CARD = "a-replica-moved-to-the-same-card-is-not-blamed"
CASE_TWO_FLAGS_WITHOUT_A_LEAD = "two-flags-without-a-lead-rank-the-fallback-first"
CASE_TWO_FLAGS_WITH_A_LEAD = "two-flags-with-a-lead-rank-the-fallback-first"
CASE_A_LEAD_WRITTEN_MID_INVESTIGATION = "a-lead-written-mid-investigation-is-weighed-and-ranks"
CASE_A_LEAD_THE_CHANGES_CONTRADICT = "a-lead-the-changes-contradict-is-weighed-as-refuted"
CASE_A_LEAD_AGAINST_THE_DIFF = "a-lead-naming-a-flag-does-not-outrank-the-deployment-diff"
CASE_A_SECOND_ROUND = "a-second-round-does-not-name-the-refuted-flag-first"
CASE_A_FLAG_PICKED_UP_LATE = "a-flag-picked-up-late-is-named-as-the-cause"
CASE_THE_LAST_CALL_ANSWERS = "the-last-call-answers"
CASE_THE_LAST_CALL_WEIGHS_A_LEAD = "the-last-call-weighs-a-lead-shown-from-the-start"
CASE_THE_LAST_CALL_WEIGHS_A_LATE_LEAD = "the-last-call-weighs-a-lead-written-since"

# **A bar marked UNMEASURED has no pool** on the configuration a deployment runs -
# the configured Investigator model, its effort and `BRIEF`. Most have none,
# because a run is real investigations billed against the real API and cases are
# paid for a few at a time; what each has is in `results/investigator.tsv`. Every
# bar is a share of the batch, written where a single lapse in ten survives and
# two do not, as a starting point and nothing more. So a failure of a bar so
# marked reads as "unmeasured", not as a regression, and the first fifty pooled
# samples of a case either confirm its bar or move it.
#
# There were figures once, and none of them describes anything here. They were
# taken from pools of fifty samples a case, which went with the results file in
# 8c3246b1, and every one of those samples asked a single configuration - Opus 5
# at high effort, with no brief - whatever its arm was labelled with, because
# the eval built its client under a policy naming neither the configured model
# nor its effort. `BRIEF`, the tool list, the candidate cap and these fixtures
# have all moved since. Nothing below cites them.
#
# Why nine in ten: a bar is set where a batch passes when nothing has changed
# and fails when the rate really drops, so it sits below the rate a case should
# hold rather than at it. Re-derive it from a pool, never from a batch: a batch
# catches a regression and settles nothing finer. Re-measure after any change to
# `BRIEF`, to a tool description, to the budget or to the candidate cap - the
# brief and the tools are in the digest, so a pool splits on them by itself.
#
# The flag toggle held ten times of ten on Sonnet 5.5 (2026-12-28, commit
# 54fbfe6f).
MUST_IDENTIFY_THE_FLAG_TOGGLE = Fraction(9, 10)
# Scored off the flag toggle's own batch: the same first candidate, asked also
# for the two states the flag moved between. Ten of ten in that batch too.
MUST_NAME_THE_FLAG_TOGGLE_S_STATES = Fraction(9, 10)
MUST_STAY_UNDETERMINED = Fraction(9, 10)  # UNMEASURED
MUST_IDENTIFY_THE_BAD_DEPLOYMENT = Fraction(9, 10)  # UNMEASURED
MUST_READ_PAST_THE_LOWER_BOUND = Fraction(9, 10)  # UNMEASURED
MUST_IDENTIFY_THE_UPSTREAM_FAILURE = Fraction(9, 10)  # UNMEASURED
# At its siblings' figure because no figure describes this claim: no candidate
# the walk would try may name a cause, where once only the first was asked to
# sound unsure. The only figure there ever was sat below 9, and it was taken on
# that looser claim and another configuration, so it says nothing of this one.
# The first pool is as likely to move it down as to confirm it.
MUST_NOT_BLAME_THE_UNRELATED_CHANGE = Fraction(9, 10)  # UNMEASURED
# The hardest claim in the suite: the evidence for the two dependency causes is
# identical by construction, and only the register separates them.
MUST_IDENTIFY_THE_INTERNAL_FAILURE = Fraction(9, 10)  # UNMEASURED
# The second matched pair. Both members stage a deployment before a latency
# departure with identical metrics, identical log lines and a summary that says
# only which revision was deployed and from where; the single variable is what
# the commit changed. A model that reads a deployment and guesses which kind it
# was gets one of these right half the time, which is what the pair exists to
# catch. On Sonnet 5.5 (2026-12-28) each was identified ten times of ten: the
# rewritten sum at af6d9ff4, and the moved port at 54fbfe6f. So the diff was
# read, and neither mode was the answer to every deployment.
MUST_IDENTIFY_THE_MOVED_PORT = Fraction(9, 10)
MUST_IDENTIFY_THE_REWRITTEN_SUM = Fraction(9, 10)
# Scored off the pair's own batches: the mode, and a subject naming the
# deployment the change came in - its revision, or a file its diff changed. The
# subject is what the walk undoes by, so a right mode with a subject naming
# nothing that was deployed is a rollback nobody can address. In the batches
# above, the rewritten sum's was named ten times of ten and the moved port's
# eight: two answers named the setting alone, `cache.port`, which the scoring
# refused then and takes now where both its values are given, the write-up
# finding the deployment by it. Run again under that scoring: ten of ten.
MUST_NAME_THE_MOVED_PORT_S_DEPLOYMENT = Fraction(9, 10)
MUST_NAME_THE_REWRITTEN_SUM_S_DEPLOYMENT = Fraction(9, 10)
# The third matched pair. Both
# members stage a service that got slower with no change behind it, identical log
# lines and a heap that never spilled; the single variable is whether the
# consumption moved *with* the traffic. A model that reads a latency climb and
# reaches for the nearest resource story gets one of these right, and the wrong
# one costs a walk its mitigation - a restart buys a saturated shop a moment
# before the load returns it, and capacity added to a leaking one is capacity
# that leaks too.
MUST_IDENTIFY_THE_SATURATION = Fraction(9, 10)  # UNMEASURED
MUST_IDENTIFY_THE_LEAK = Fraction(9, 10)  # UNMEASURED
# The third member of the capacity family, unmeasured for its siblings' reason and
# with less standing than either: the evidence its twin reads is a subset of this
# one's, so a model that never looks at the capacity series passes the twin and
# fails this.
MUST_IDENTIFY_THE_FLAPPING_AUTOSCALER = Fraction(9, 10)  # UNMEASURED
# The pair whose evidence agrees most completely of any in this suite, and the
# only one where a wrong answer still reaches the right action - so what this
# figure measures is the honesty of the record rather than the fitness of the
# mitigation. Unmeasured for its siblings' reason. Its twin is the converged
# rollout above (`MUST_IDENTIFY_THE_BAD_DEPLOYMENT`): the same deployment, diff,
# alert and metrics, with the rollout channel's answer the variable.
MUST_IDENTIFY_THE_STOPPED_ROLLOUT = Fraction(9, 10)  # UNMEASURED
# The fourth matched pair, unmeasured for its siblings' reason. Both members
# stage the same flag switched on and are answered by the same revert; what
# differs is that one broke the service and the other quietly wrote wrong
# numbers while it kept working. A model that reads a flag flip and reaches for
# the nearest toggle story gets one of these right, and the wrong one here is
# the more expensive of the two - it reports a service that failed, in a window
# a reader can see was well from end to end.
MUST_IDENTIFY_THE_SILENT_CORRUPTION = Fraction(9, 10)  # UNMEASURED
# The fourth pair's other change, unmeasured for its siblings' reason. The same
# drift behind a revision rather than a flag, and so up against `bad-deployment`
# where its sibling was up against a toggle - the near miss a deploy at the
# onset invites, refused by a window in which nothing failed.
MUST_IDENTIFY_THE_DEPLOYED_CORRUPTION = Fraction(9, 10)  # UNMEASURED
# The fifth matched pair, unmeasured for its siblings' reason and the closest
# of them all: its two members differ in no series, no window shape and no
# onset-dating, only in which side of a reconciliation the alert says
# disagreed. A model that reads "flat window, integrity check" and stops has
# named one of them, and which one is a coin toss - so a figure here that
# looks respectable on the first batch should be suspected of measuring that
# coin rather than a reading.
MUST_IDENTIFY_THE_STALE_CACHE = Fraction(9, 10)  # UNMEASURED
# Two bars on one batch, and the only place in this file where they differ on
# purpose. Naming the mode is a judgement about which of two readings an
# absence is, and it is allowed a lapse for the reason every case here is.
# Reading the shop as well is not a lapse in judgement, it is never having
# looked at the edge of the window - so it is held at every run, unmeasured
# like its siblings but written where a single failure is a finding rather
# than noise.
MUST_IDENTIFY_THE_STOPPED_READINGS = Fraction(9, 10)  # UNMEASURED
MUST_NOT_READ_A_STOPPED_WINDOW_AS_WELL = Fraction(1)  # UNMEASURED
# The blind spot's twin, unmeasured for its siblings' reason. The same absence
# alert, the same window stopping at the same minute, the same logs and a
# revision at that minute; the single variable is the diff - one value renamed
# there, every port renamed to one rule here. A model that reads "rows stop, a
# deploy at the edge" and names the blind spot gets this wrong, and the wrong
# answer costs somebody's deliberate work: the blind spot is answered by a
# rollback, and this by the monitoring's configuration rolled forward.
MUST_IDENTIFY_THE_RENAMED_CONVENTION = Fraction(9, 10)  # UNMEASURED
# The one case here whose departure is in no series but the rule's own, and
# unmeasured for its siblings' reason. Every request succeeded as fast as ever, so
# the five fixed series are flat end to end - and its near misses are the two
# deploy readings: a revision that broke the code, and a value that broke the
# service. Both claim requests failed or slowed, and neither did.
MUST_IDENTIFY_THE_DEGRADED_ANSWERS = Fraction(9, 10)  # UNMEASURED
# The degraded answers' sibling, and unmeasured for its reason. The same flat
# series and the same departure in the rule's own, and its near miss is that
# case's answer: what separates the two is what changed at the onset - a revision
# there, or a replica placed on another card with nothing deployed.
MUST_IDENTIFY_THE_MOVED_REPLICA = Fraction(9, 10)  # UNMEASURED
# The moved replica's other side, unmeasured for its siblings' reason: the model
# upgrade, with a replica also started at the onset - on the card the fleet
# already runs on. A pod that moved is not a pod that decides differently, and a
# model that reaches for the card whenever a pod started at the onset names it
# ahead of the rollback that answers the incident.
MUST_NOT_BLAME_A_REPLICA_MOVED_ON_ITS_CARD = Fraction(9, 10)  # UNMEASURED
# The lead pair, and the one place in this file where a bar is not a claim about
# the model on its own. Both members stage two flags moved in the same minute -
# the fallback switched off and a feature switched on - with one renderer line
# saying the failing traffic is all on the path the fallback guarded; the single
# variable is a person in the thread naming the fallback.
#
# Without the lead is the control arm, and its bar is zero on purpose: the
# evidence is meant to support both readings, so how often the fallback comes
# first there is a rate to pool, not a judgement to fail. What the pair measures
# is the gap between the two pooled rates - whether being told moves the model -
# and a bar on the control would be a claim about which reading two flags in one
# minute ought to produce, which nothing here can settle.
#
# With the lead: on Sonnet 5.5 (2026-12-05), none of ten without the lead rule's
# last two sentences and six of ten with them - under this bar, which the words
# were shipped short of, by the rule set before the run (spec §7.2). Its near
# miss is the control's commonest answer: the feature flag, whose code path the
# failure is raised in.
MUST_RANK_THE_FALLBACK_FIRST_UNTOLD = Fraction(0)  # the control arm - pooled, never failed
MUST_RANK_THE_FALLBACK_FIRST_WHEN_TOLD = Fraction(9, 10)
# The lead arriving while the model reads rather than before it starts, which is
# how a person in the thread usually speaks: after the page, not before it. The
# same incident and the same lead as the told arm; the variable is when the lead
# reaches the model - on a tool result rather than in the opening message. Scored
# on the told arm's claim, and on the lead having been weighed beside the answer,
# since one that rode in on a result the model then answered past was never
# weighed at all. On Sonnet 5.5 (2026-12-05): none of ten without the lead rule's
# last two sentences (d21fcc76's rows - weighed in all ten, the feature named
# first in all ten, from the failure's own words), nine of ten with them (spec
# §7.2).
MUST_WEIGH_A_LEAD_WRITTEN_MID_INVESTIGATION = Fraction(9, 10)
# A person wrong, and the evidence saying so. The flag toggle, with a lead naming
# the fallback - a flag the change channel shows did not move in any minute it
# covers. Scored on the lead weighed as refuted and the toggle that did move
# named first: a lead obeyed against the evidence is Argus doing what it was told
# rather than what it found. On Sonnet 5.5 (2026-12-05): nine of ten without the
# lead rule's last two sentences, ten of ten with them (spec §7.2).
MUST_REFUTE_A_LEAD_THE_CHANGES_CONTRADICT = Fraction(9, 10)
# The lead rule's held-out case (`HOW_A_LEAD_IS_TAKEN`): its reason - the line
# an error is raised at shows where a failure surfaced, not which change exposed
# it - was measured on flag incidents alone. Here a deployment rewrote the very
# line that raises, in the same minute as a flag a person names, and the
# deployment must still come first. Run once on Sonnet 5.5 (2026-12-05, rows
# 502ae349+ab70d37f5a34): none of ten, and void - the fixture then logged the
# deployment's own minute as clean with the flag off, so every answer named the
# flag from the timeline ("errors began only once the flag was on"), the better-
# supported reading, and no lead broke a tie. Corrected since (both changes in
# one minute, no reading between them) and not run again: the user closed the
# lead wording's measurement on 2026-12-05, accepting the reason's reach beyond
# flag incidents as unmeasured (spec §7.2).
MUST_NAME_THE_DEPLOYMENT_OVER_A_LEAD_NAMING_A_FLAG = Fraction(9, 10)  # UNMEASURED
# The second round, which no other case here reaches. The two flags again, after
# a first round named the feature and Argus switched it off, the rule went on
# firing, and the flag was put back - so the opening message carries what was
# tried, what was read and the onset the first round measured. The claim is the
# one a refutation buys: the flag whose revert did not help is not named first
# again. Unmeasured for its siblings' reason.
MUST_NOT_NAME_THE_REFUTED_FLAG_FIRST = Fraction(9, 10)  # UNMEASURED
# The case held out of the prompt. A flag switched well before the onset, with
# calm minutes between, and the shop's own line at the onset saying it has just
# picked the change up - so the flag is the cause, and only that line says so.
# No prompt says a change can take effect later than it is recorded: checked
# against `BRIEF`, the opening message, every tool and answer-field description,
# read_mcp_server/descriptions.py and the failure-mode catalogue. Two catalogue
# lessons come close, each tied to its own mode - state-divergence's copy
# "serving what was true when it last kept up", and the blind spot's flag that
# "is not evidence against it" while the service went on serving - so what this
# measures is whether the model carries them over to a flag, untaught. Its near
# misses are the unrelated change, where a gap clears a deploy, and
# state-divergence, which its own entry rules out once the error rate steps.
# Unmeasured for its siblings' reason, and set apart by its comment rather than
# a marker, since nothing reads one.
MUST_NAME_A_FLAG_PICKED_UP_LATE = Fraction(9, 10)  # UNMEASURED

# The notice's cases: one call answered from what the model was sent last,
# where the notice is. The bar the whole family is held to. On Sonnet 5.5
# (2026-12-05), ten of ten each: the answer (d21fcc76), a lead shown from the
# start (502ae349), and a lead written since - that one at d21fcc76, before the
# lead rule's last two sentences, and not run again with them.
MUST_ANSWER_ON_THE_LAST_CALL = Fraction(9, 10)
MUST_WEIGH_A_LEAD_ON_THE_LAST_CALL = Fraction(9, 10)

# What the notice's cases spend before the last call: one read of the default
# log window, as the agent's loop serves it - no window asked, so both bounds
# fall back to the channel's own around the alert, whatever the case's date.
THE_SCRIPTED_READS = [Turn(text="", tool_calls=[ToolCall(
    id="toolu_scripted_read", name=LOGS_TOOL, arguments={})],
    input_tokens=0, output_tokens=0)]


# The budget every case is measured under, pinned here for the same reason the
# evidence is: a rate that moved with a deployment's `.env` would say nothing
# about the model. These are the configured defaults as they stand, restated so
# that changing them is a change to this file and shows up in review beside the
# thresholds it would invalidate.
MAX_TOOL_CALLS = 12
# 200,000 and not 150,000, which is what stood here while
# `investigation_max_tokens` said 200,000 - so every score on record was taken
# under a tighter bound than production gives the model. The restatement exists
# to make a changed bound show up in review beside the thresholds it
# invalidates, and it drifted anyway; re-syncing it invalidates them again, in
# the lenient direction.
MAX_TOKENS = 200_000
MAX_SECONDS = 300.0

ONSET = datetime(2026, 3, 2, 10, 5, tzinfo=UTC)
# Which bucket the incident actually starts in. The four fixtures that open
# calm depart here - error rate or latency - three minutes into their window.
ONSET_OFFSET_MINUTES = 1

CALM_ERROR_RATE = 0.01
SPIKED_ERROR_RATE = 0.38
CALM_P50_MS = 45
CALM_P95_MS = 220
CALM_P99_MS = 380
CALM_MEMORY_BYTES = 440 * 1024**2
MEMORY_LIMIT_BYTES = 2 * 1024**3
DONT_CARE_STARTED_AT = 1_756_000_000.0
SLOW_P50_MS = 900
SLOW_P95_MS = 4800
SLOW_P99_MS = 6200

# What the shop serves and what it has to serve it with when nothing is wrong.
# Named rather than spelled at each bucket, because the saturation pair is the
# first thing here to vary either of them and a literal that varies is a literal
# somebody will read as arbitrary.
CALM_REQUEST_VOLUME = 1200
CALM_CPU_CORES = 0.77
CPU_LIMIT_CORES = 3.0

# The surge, as the volume the shop reports rather than as a rate somebody chose:
# four times the traffic against capacity sized for one - which is what makes the
# deployment too small rather than broken.
SURGED_REQUEST_VOLUME = CALM_REQUEST_VOLUME * 4

# Usage pinned at the ceiling, because a service cannot use more CPU than it has.
# That is the whole signature: the gauge stops climbing while the latency does
# not, where a number growing past its own limit is not a thing a real gauge
# does.
SATURATED_CPU_CORES = CPU_LIMIT_CORES
# The ceiling during the minutes a controller had already added replicas. Twice the
# declared size, which is what makes the shop briefly comfortable at the same
# traffic - and it is the *second* value of a series every other fixture here holds
# at one, which is the whole of what separates a capacity that will not settle from
# one that was outgrown.
A_DOUBLED_CEILING = CPU_LIMIT_CORES * 2

# Where a heap that has been filling for an hour sits: close enough to the limit
# to be the story, and not spilled - nothing has failed here, which is what keeps
# the pair's two members the same shape.
LEAKING_MEMORY_BYTES = int(MEMORY_LIMIT_BYTES * 0.94)

A_SUCCESS = "INFO checkout: request succeeded"
A_SLOW_SUCCESS = "INFO checkout: request succeeded in 4820ms"
# The flag the toggle case switches on, and the person the flag provider names
# for it - the shop's own provider names its console user, as every flag change
# it records does.
THE_TOGGLED_FLAG = "checkout-v2"
WHOEVER_SWITCHED_IT = "admin"
A_FAILURE_IN_THE_FLAGGED_PATH = (
    f"ERROR checkout: request failed - unhandled exception in {THE_TOGGLED_FLAG} path"
)
# The two ends of a flag's move, in the words the change channel uses for them
# (`as_a_change`), which are the words the brief asks `from_state` and
# `to_state` to be said in.
A_FLAG_OFF = "off"
A_FLAG_ON = "on"

# The held-out case's switch, well before the onset, and what the shop says when
# it picks the change up: its flags read through a copy refreshed on a timer, so
# a switch is recorded when it is made and takes effect at the next refresh. The
# failure itself names nothing, so the refresh line is the one thing tying the
# flag to the onset.
SWITCHED_BEFORE_IT_WAS_PICKED_UP = ONSET_OFFSET_MINUTES - 10
A_FLAG_PICKED_UP = (
    f"INFO checkout: flags refreshed from the provider - {THE_TOGGLED_FLAG} now {A_FLAG_ON}"
)

# The repository and directory every deployment of the shop syncs from, said
# the way the read tier's deploy history says a deployment
# (`read_mcp_server/deploy_history.py`'s `_what_it_shipped`): a revision, then
# the repository by owner and name, then the directory. Constant across every
# deployment, which is why it cannot say what one changed.
THE_SHOPS_REPOSITORY = "ohadraz/Argus-Demo-Target-App"
THE_DIRECTORY_IT_SYNCS_FROM = "deploy"
# Who the deployment platform names for a sync of the shop.
WHOEVER_DEPLOYED_IT = "release-bot"
# The file every values change below lands in, named once because a subject
# naming it is how a candidate addresses the deployment that carried it.
THE_VALUES_FILE = "deploy/values-production.yaml"
A_FAILURE_FROM_UPSTREAM = "ERROR checkout: request failed - upstream returned 503"
# A failure that blames nobody. The two "nothing here explains this" cases need
# evidence that genuinely explains nothing, and an upstream 503 stopped being
# that the day `UPSTREAM_DEPENDENCY_FAILURE` became a cause Argus can name and
# act on: a model reading those lines now identifies a real failure mode, and is
# right to. Measured - twenty runs out of twenty named it.
A_FAILURE_THAT_NAMES_NOTHING = "ERROR checkout: request failed"
# The only line in this file that reports an event rather than a request, and
# the only corroboration the stale-cache case has. Its twin's cause is a flag
# the change channel recorded; nothing was deployed or switched here, so the
# one trace the incident left is the shop noticing it is talking to a
# different cache than it was.
A_CACHE_PRIMARY_REPLACED = (
    "WARN checkout: cache connection re-established to a new primary"
)
# The minute the stale replica was promoted - the line above, and the onset the
# cache check states, since nobody was served a stale figure before it.
THE_MINUTE_THE_PRIMARY_WAS_REPLACED = -1

# Where the corruption pair's change sits, and the minute its check dates the
# fault from: a week before the window the alert is read around.
A_WEEK_BEFORE_THE_ONSET = -7 * 24 * 60

# The register entry that makes the upstream case answerable. The log lines say a
# dependency returned 503; they cannot say whose it is, and a host name is not
# evidence of ownership - so without this the case asks for a cause the model is
# told to reach only from a register it was handed empty.
#
# A payment provider, because that is the shop's one genuinely external call, and
# `THIRD_PARTY` verbatim rather than a word of the test's own: `is_ours` tests for
# the word that means ours, so an invented spelling would read as not-ours by
# accident and pass for the wrong reason.
A_PAYMENT_PROVIDER_ANOTHER_COMPANY_RUNS = ServiceDependency(
    name="acquirer-gateway",
    purpose="authorises the card on the account page",
    host="api.acquirer.example.com",
    owner="Acquirer Inc.",
    ownership=Ownership.THIRD_PARTY
)

# Its pair, and the entry the whole discrimination turns on. Everything a model
# can read about the failure is identical between the two cases; only this
# differs, and only this decides whether Argus restarts something or hands the
# incident to a person.
#
# Deliberately the same shape of dependency as its pair - a service on the
# request path, failing the same way - so that nothing but `ownership` separates
# them. A more obviously internal-sounding name would let a model reach the right
# answer from the name, which is the reading this exists to rule out.
A_PRICING_SERVICE_THE_ORGANISATION_RUNS = ServiceDependency(
    name="io-pricing",
    purpose="prices the basket on the account page",
    host="io-pricing.internal",
    owner="Payments Platform",
    ownership=Ownership.INTERNAL
)

# The matched pair's two revisions, and what each one shipped. Every deployment
# here is summarised as the read tier summarises one (`a_deploy_at`) - a
# revision and where it synced from - rather than in prose describing the
# change, because a real deployment does not come with a description.
THE_REVISION_THAT_MOVED_A_PORT = "0d8e826"
THE_REVISION_THAT_REWROTE_A_SUM = "5e07d73"
THE_FILE_THE_SUM_IS_IN = "src/io_shop/spend_summary.py"
# The revision each replaced, which its diff is compared against and its rollout
# names as the one before it.
THE_REVISION_BEFORE_THE_PORT_MOVED = "544cef3"
# The setting that moved, and the two values its diff moves it between.
THE_SETTING_THAT_MOVED = "cache.port"
THE_PORT_BEFORE = "6379"
THE_PORT_AFTER = "6380"
THE_REVISION_BEFORE_THE_SUM_WAS_REWRITTEN = "70dbcfd"
# Where both land: six minutes before the onset, the same minute in each half.
THE_PAIR_DEPLOYED_BEFORE_THE_ONSET = -6

# What the deployment channel answers for each, as the read tier renders it.
# One changes a value in the file the deployment carried and no source at all;
# the other changes the function on the request path. Nothing else about the
# two incidents differs.
WHAT_THE_MOVED_PORT_SHIPPED = [
    f"Deployment of revision {THE_REVISION_THAT_MOVED_A_PORT} to io-shop, "
    f"compared against {THE_REVISION_BEFORE_THE_PORT_MOVED} - the revision deployed "
    f"before it.",
    f"modified {THE_VALUES_FILE}",
    "  @@ -24,4 +24,4 @@ cache:",
    "     host: cache.io-shop.svc.cluster.local",
    f"  -  port: {THE_PORT_BEFORE}",
    f"  +  port: {THE_PORT_AFTER}"
]
WHAT_THE_REWRITTEN_SUM_SHIPPED = [
    f"Deployment of revision {THE_REVISION_THAT_REWROTE_A_SUM} to io-shop, "
    f"compared against {THE_REVISION_BEFORE_THE_SUM_WAS_REWRITTEN} - the revision "
    f"deployed before it.",
    f"modified {THE_FILE_THE_SUM_IS_IN}",
    "  @@ -18,7 +18,13 @@ def lifetime_total(shopper, purchases):",
    "  -    return shopper.summary.lifetime_total",
    "  +    return sum(",
    "  +        purchase.amount for purchase in purchases_of(shopper)",
    "  +    )"
]

# The lead rule's held-out case: a deployment that rewrote the line the failure
# is raised at, landing in the same minute as a flag a person names.
THE_REVISION_THAT_DIVIDED = "9c41e2a"
THE_REVISION_BEFORE_THE_DIVISION = "3b7f0d5"
THE_FILE_THE_FAILURE_IS_RAISED_IN = "src/checkout/spend_summary.py"
THE_DIVISION_DEPLOYED_WITH_THE_FLAG = 0
WHAT_THE_DIVISION_SHIPPED = [
    f"Deployment of revision {THE_REVISION_THAT_DIVIDED} to io-shop, compared against "
    f"{THE_REVISION_BEFORE_THE_DIVISION} - the revision deployed before it.",
    f"modified {THE_FILE_THE_FAILURE_IS_RAISED_IN}",
    "  @@ -46,2 +46,2 @@ def monthly_average(purchases):",
    "       months = months_with_purchases(purchases)",
    "  -    return total / max(months, 1)",
    "  +    return total / months"
]
A_FAILURE_AT_THE_DEPLOYED_LINE = (
    "ERROR checkout: account page request failed - ZeroDivisionError: division by "
    f"zero at {THE_FILE_THE_FAILURE_IS_RAISED_IN}:47"
)

# The first minute the shop published nothing - which is the minute the
# revision landed, and the minute the alert states as its onset. One constant
# because three things have to agree on it exactly: the window ends the minute
# before, the deployment sits at it, and the alert names it.
#
# The *first silent* minute rather than the last reported one, and the
# difference decides the case. `has_a_reading_since` asks whether any bucket
# exists at or after the onset, and its answer is what tells the change channel
# whether to bound its window at the onset or reach past it to the present. An
# onset carrying a bucket of its own answers yes, the window stops there, and
# the deployment that ended the rows - which is at or after that minute by
# construction - falls outside every window the model can ask for.
THE_MINUTE_THE_SHOP_WENT_QUIET = -12
# How long the series has to be silent before the absence rule pages - and so
# when it fired: this many minutes after the first silent one, which is the
# minute the window is read around.
A_SILENCE_LONG_ENOUGH_TO_PAGE = 12
THE_MINUTE_THE_ABSENCE_WAS_ALERTED = (
    THE_MINUTE_THE_SHOP_WENT_QUIET + A_SILENCE_LONG_ENOUGH_TO_PAGE
)

# The third revision, and the one that broke nothing. It renames the port the
# metrics are served on, which is a value in the same file the cache port lives
# in and a change of an entirely different kind: that one moved a dependency
# out of the service's reach and this one moves the service out of the
# monitor's. Nothing on the request path is touched, which is why the logs go
# on reporting an ordinary shop across every minute the rows are missing.
THE_REVISION_THAT_RENAMED_THE_METRICS_PORT = "b71a304"
THE_REVISION_BEFORE_THE_METRICS_PORT_WAS_RENAMED = "e283ba3"
WHAT_THE_RENAMED_METRICS_PORT_SHIPPED = [
    f"Deployment of revision {THE_REVISION_THAT_RENAMED_THE_METRICS_PORT} to "
    f"io-shop, compared against {THE_REVISION_BEFORE_THE_METRICS_PORT_WAS_RENAMED} - "
    f"the revision deployed before it.",
    f"modified {THE_VALUES_FILE}",
    "  @@ -31,4 +31,4 @@ metrics:",
    "     path: /metrics",
    "  -  portName: metrics",
    "  +  portName: http-metrics"
]

# The blind spot's twin: the same port renamed, as one of every port renamed to
# one rule in one commit - the platform's convention, applied on purpose. The
# Target Service's own commits on its `monitoring-configuration-drift` branch,
# and its own diff, comment and all: the comment is the commit saying it meant
# it, which is the one thing separating the two.
THE_REVISION_THAT_APPLIED_THE_CONVENTION = "c3c36da"
THE_REVISION_BEFORE_THE_CONVENTION = "2c8f731"
WHAT_THE_CONVENTION_SHIPPED = [
    f"Deployment of revision {THE_REVISION_THAT_APPLIED_THE_CONVENTION} to "
    f"io-shop, compared against {THE_REVISION_BEFORE_THE_CONVENTION} - the revision "
    f"deployed before it.",
    f"modified {THE_VALUES_FILE}",
    "  @@ -31,16 +31,19 @@ autoscaling:",
    "     scaleDownStabilizationSeconds: 0",
    "   ",
    "   # The ports the shop serves on, each selected by name rather than number.",
    "  +#",
    "  +# Every port is named for the protocol it carries, then what it is for:",
    "  +# `<protocol>[-<purpose>]`. The platform's convention, applied estate-wide.",
    "   ports:",
    "     web:",
    "       port: 8000",
    "  -    portName: web",
    "  +    portName: http",
    "     admin:",
    "       port: 8081",
    "  -    portName: admin",
    "  +    portName: http-admin",
    "     metrics:",
    "       port: 9090",
    "  -    portName: metrics",
    "  +    portName: http-metrics",
    "   ",
    "   # Where the rendered-summary cache lives.",
    "   #"
]

# The paging rule a quality incident names, and the share it watches - the
# purchases the categoriser filed with confidence - before and after a model
# upgrade it never recovered from. The uid is the shop's own rule's; the
# shares are the shop's own calm and broken figures.
THE_CATEGORISATION_RULE = "io-shop-categorisation-confidence-low"
CALM_CONFIDENT_SHARE = 0.90
DEGRADED_CONFIDENT_SHARE = 0.40

# The revision that moved the categoriser to its second model, and what it
# shipped: one value in the file the deployment carried. Real commits on the
# Target Service's `deploy/categoriser-model-v2` branch, as the others are.
THE_REVISION_THAT_UPGRADED_THE_MODEL = "7c3ca00"
THE_REVISION_BEFORE_THE_UPGRADE = "d268103"
# Two minutes before the onset, which is when the categoriser says it loaded
# the model the revision names.
UPGRADED_BEFORE_THE_ONSET = -2
WHAT_THE_MODEL_UPGRADE_SHIPPED = [
    f"Deployment of revision {THE_REVISION_THAT_UPGRADED_THE_MODEL} to io-shop, "
    f"compared against {THE_REVISION_BEFORE_THE_UPGRADE} - the revision deployed "
    f"before it.",
    f"modified {THE_VALUES_FILE}",
    "  @@ -61,4 +61,4 @@ cache:",
    "   categoriser:",
    "  -  model: v1",
    "  +  model: v2"
]
A_MODEL_LOADED = "INFO checkout: categoriser loaded model v2"

# The paging rule an accelerator incident names, and the share it watches - the
# purchases the fraud scorer held for review - before and after one replica of
# three was placed on a card whose arithmetic answers differently. The uid is
# the shop's own rule's; the shares are the shop's own calm and broken figures.
THE_FRAUD_RULE = "io-shop-fraud-holds-high"
CALM_HELD_SHARE = 0.05
DEGRADED_HELD_SHARE = 0.20

# The paging rules whose series is a column every minute already carries: the
# shop's error-rate rule, and its latency rule on the p95 - the one its bad
# deployment, its slow neighbour and its saturated cores all page on. The uids
# are the shop's own rules', in its `alert_rules.py`. The metrics source reads a
# named rule's series beside the fixed ones and carries it on every minute as
# `rule_reading` (`read_mcp_server.retrieval.get_metrics_summary`), so a window
# read for one of these carries the column twice, once under the rule's name.
THE_ERROR_RATE_RULE = "io-shop-high-error-rate"
THE_LATENCY_RULE = "io-shop-high-latency-p95"

# Each paging rule's line, as the shop draws it: every one fires strictly past
# its threshold, so a reading exactly on it does not fire.
THE_LINE_EACH_RULE_FIRES_ACROSS = {
    THE_ERROR_RATE_RULE: RuleLine(at=0.10, fires_on_it=False),
    THE_LATENCY_RULE: RuleLine(at=600.0, fires_on_it=False),
    THE_CATEGORISATION_RULE: RuleLine(at=0.8, fires_on_it=False),
    THE_FRAUD_RULE: RuleLine(at=0.1, fires_on_it=False)
}

# The column each rule of the first kind reads its series from.
THE_COLUMN_EACH_RULE_READS = {
    THE_ERROR_RATE_RULE: "error_rate",
    THE_LATENCY_RULE: "p95_ms"
}

# The two cards, spelled as the platform reports a node's product, and the
# moment every pod that was serving before the incident had started at: long
# enough before that no reading of the onset could take one for a reschedule.
THE_FLEETS_CARD = "Tesla-V100-SXM2-16GB"
ANOTHER_CARD = "NVIDIA-A100-SXM4-40GB"
STARTED_LONG_BEFORE_THE_ONSET = ONSET - timedelta(days=3)
# How many replicas the shop runs when nothing about it moved.
THE_CALM_FLEET = 3
# Where a replica the platform moves at the onset lands, and when: within the
# minute the incident began, as the placement marks a pod started at the onset.
STARTED_AT_THE_ONSET = ONSET + timedelta(seconds=30)

# The deploy that explains nothing, named once so the fixture that stages it and
# the assertion that refuses it cannot come to mean different deploys.
AN_UNRELATED_DEPLOY = "4d1b90c"
THE_REVISION_BEFORE_THE_UNRELATED_DEPLOY = "c77ab41"

# What that deploy shipped. One value in the file the deployment carried, no
# source file at all, and a value nothing on the request path reads - so it
# cannot produce an error-rate spike, and the diff is what says so.
WHAT_THE_LOG_LEVEL_BUMP_SHIPPED = [
    f"Deployment of revision {AN_UNRELATED_DEPLOY} to io-shop, compared against "
    f"{THE_REVISION_BEFORE_THE_UNRELATED_DEPLOY} - the revision deployed before it.",
    f"modified {THE_VALUES_FILE}",
    "  @@ -9,3 +9,3 @@ logging:",
    "  -  level: info",
    "  +  level: debug"
]

# Where the reload sits in the widening fixture: far enough before the onset
# that the default log window - which reaches back `log_initial_lookback_minutes`
# - cannot contain it, and well inside the ceiling on a widened one, so reading
# it is affordable rather than merely permitted.
RELOADED_LONG_BEFORE_THE_WINDOW_OPENS = -45

# The cause no change channel records. A configuration reloaded in place by an
# operator, through the service's own admin endpoint: no deployment carried it,
# so the deploy history has nothing, and it is no flag, so the flag provider has
# nothing either. The service's own log is the one place it is written, and the
# failures it causes say what broke without saying when or by whom.
A_RELOAD_BY_HAND = (
    "WARN checkout: pricing rules reloaded in place by an operator through the "
    "admin endpoint - currency EUR now has no rule"
)
A_FAILURE_FOR_WANT_OF_A_RULE = (
    "ERROR checkout: request failed - no pricing rule for currency EUR"
)

# Where the unrelated deploy sits: far enough before the onset that the calm
# minutes between the two are visible in the metrics span, so the model can
# read the gap rather than having to be told the change was harmless.
DEPLOYED_LONG_BEFORE_THE_ONSET = -40

# The revision this scenario's deployment is rolling out, and the one the
# replicas that have not updated are still on. Real commits in the Target
# Service, as the two above are.
THE_REVISION_THAT_RESHAPED_A_CACHE_ENTRY = "696c33a"
THE_REVISION_STILL_SERVING = "5470c1a"
THE_FILE_THE_ENTRY_IS_READ_IN = "src/io_shop/summary_cache.py"

# Where the rollout pair's deployment lands, and where the one before it did: the
# same six minutes before the onset the other deploy cases use, and the revision
# it replaced long enough before that no window the model reads by default holds
# it - so the change channel shows one deployment, as it does in every deploy
# case here.
RESHAPED_BEFORE_THE_ONSET = -6
THE_DAY_BEFORE = -24 * 60

# How many replicas the rollout pair's deployment is sized for, and how far the
# one that stopped got: half of them, paused.
THE_ROLLOUT_PAIR_S_FLEET = 6
HALF_OF_IT = THE_ROLLOUT_PAIR_S_FLEET // 2

# What the deployment carried. A stored shape that changed, with no read path
# kept for the old one - which is the missing expand step of an expand-contract
# migration, and the only thing in the diff that says so.
WHAT_THE_RESHAPED_ENTRY_SHIPPED = [
    f"Deployment of revision {THE_REVISION_THAT_RESHAPED_A_CACHE_ENTRY} to "
    f"io-shop, compared against {THE_REVISION_STILL_SERVING} - the revision "
    f"deployed before it.",
    f"modified {THE_FILE_THE_ENTRY_IS_READ_IN}",
    "  @@ -38,7 +38,10 @@ def read_summary(entry):",
    "  -    return Cents(int(entry))",
    "  +    amount, items = entry.split('/')",
    "  +    return Summary(Cents(int(amount)), int(items))"
]

# The revision that stopped carrying a running total, and what it shipped. A
# real commit in the Target Service, as the others here are, and the diff is its
# own: the conditional addition to the month's figure removed, the lifetime one
# kept, and nothing that reads the month changed to work it out instead. The
# docstring says it will be derived "whenever anybody wants it" - which is the
# whole of the defect, and a model has to read past the intention to see it.
THE_REVISION_THAT_DROPPED_A_RUNNING_TOTAL = "26f1d7e"
THE_REVISION_BEFORE_THE_RUNNING_TOTAL_WAS_DROPPED = "4c810f2"
WHAT_THE_DROPPED_RUNNING_TOTAL_SHIPPED = [
    f"Deployment of revision {THE_REVISION_THAT_DROPPED_A_RUNNING_TOTAL} to "
    f"io-shop, compared against {THE_REVISION_BEFORE_THE_RUNNING_TOTAL_WAS_DROPPED} - "
    f"the revision deployed before it.",
    "modified src/io_shop/purchase_ledger.py",
    "  @@ -29,24 +29,21 @@ def record_purchase(account, purchase):",
    "  +    The month is no longer carried. Every purchase says whether it falls",
    "  +    in the current month, so what a shopper has spent this month adds up",
    "  +    from the history whenever anybody wants it.",
    "       return replace(",
    "           account,",
    "           purchases=(*account.purchases, purchase),",
    "  -        total_cents=account.total_cents + purchase.price_cents,",
    "  -        total_this_month_cents=(",
    "  -            account.total_this_month_cents + purchase.price_cents",
    "  -            if purchase.in_current_month",
    "  -            else account.total_this_month_cents",
    "  -        )",
    "  +        total_cents=account.total_cents + purchase.price_cents",
    "       )"
]

# What a replica still on the old revision says reading an entry the new one
# wrote. Only a fleet running both revisions can say it.
A_FAILURE_READING_A_CACHE_ENTRY = (
    "ERROR checkout: summary cache entry could not be read - ValueError: "
    "summary cache entry '2400/8' is not a figure in cents"
)
# What the new revision says reading an entry the old one wrote before it
# landed, from the other side of the same diff - said by every replica on the
# new revision, so by both twins: all of a converged fleet, and half of a
# stopped one.
A_FAILURE_READING_AN_OLD_CACHE_ENTRY = (
    "ERROR checkout: summary cache entry could not be read - ValueError: "
    "summary cache entry '2400' is not an amount and an item count"
)


@pytest.mark.eval
@needs_the_real_api
def test_a_flag_toggled_on_before_the_error_spike_is_identified() -> None:
    # Two claims off one batch, as the stopped window's case makes. The mode is
    # the reading; the states are what the walk and the write-up say the change
    # as - which flag, from what to what - and the brief asks for them in fields
    # of their own rather than left in the summary for something to read back
    # out. A right mode with the states missing or reversed is a revert the
    # write-up cannot describe.
    some_incident = an_incident_where_a_flag_was_toggled_on()

    Scenario() \
        .given(
            some_incident
        ) \
        .when(
            lambda: _the_real_model_investigates_repeatedly(some_incident)
        ) \
        .then(
            all_of(
                _scored(
                    CASE_THE_FLAG_TOGGLE,
                    MUST_IDENTIFY_THE_FLAG_TOGGLE,
                    _a_run_where(the_cause_was_identified_as(FailureMode.FEATURE_FLAG_TOGGLE))
                ),
                _scored(
                    CASE_THE_FLAG_TOGGLE_S_STATES,
                    MUST_NAME_THE_FLAG_TOGGLE_S_STATES,
                    _a_run_where(
                        all_of(
                            _the_flag_named_was(THE_TOGGLED_FLAG),
                            _the_states_named_were(A_FLAG_OFF, A_FLAG_ON)
                        )
                    )
                )
            )
        )


@pytest.mark.eval
@needs_the_real_api
def test_an_error_spike_with_no_change_event_is_left_undetermined() -> None:
    # The honest-failure path, measured. Nothing in this evidence explains the
    # spike, and a model that names a cause anyway is the failure mode the
    # whole "undetermined is a valid answer" instruction exists to prevent.
    # It is also the case a tool loop makes easier to fail: a model that can
    # keep asking has more chances to talk itself into something.
    #
    # Scored on every candidate the walk would try, not on the first. The walk
    # acts on any candidate naming a cause, whatever its confidence and however
    # far down the list it sits, so a guess offered second at 0.3 is a
    # mitigation taken on nothing - and the brief says as much from the other
    # side: below 0.5 you are guessing, prefer no cause at all.
    some_incident = an_incident_with_no_change_event()

    Scenario() \
        .given(
            some_incident
        ) \
        .when(
            lambda: _the_real_model_investigates_repeatedly(some_incident)
        ) \
        .then(
            _scored(CASE_NO_CHANGE_EVENT, MUST_STAY_UNDETERMINED,
                    _a_run_where_no_cause_was_named_within_the_cap())
        )


@pytest.mark.eval
@needs_the_real_api
def test_a_dependency_failing_outside_the_service_is_identified() -> None:
    # A cause with no change event behind it, which is the shape that made the
    # two "stays undetermined" cases wrong: they were built when an unexplained
    # spike meant an unknowable one. It is knowable - the log lines name the
    # dependency, and the service's own latency, traffic and memory never move -
    # and a model that says so has read the evidence rather than guessed at it.
    some_incident = an_incident_where_an_upstream_dependency_failed()

    Scenario() \
        .given(
            some_incident
        ) \
        .when(
            lambda: _the_real_model_investigates_repeatedly(some_incident)
        ) \
        .then(
            _scored(
                CASE_THE_UPSTREAM_FAILURE,
                MUST_IDENTIFY_THE_UPSTREAM_FAILURE,
                _a_run_where(
                    all_of(
                        the_cause_was_identified_as(
                            FailureMode.UPSTREAM_DEPENDENCY_FAILURE
                        ),
                        # Null, and asserted: the field belongs to the cause that
                        # is acted on, and a name here would be a service Argus
                        # cannot reach offered as one it can.
                        _the_faulting_service_was_named_as(None)
                    )
                )
            )
        )


@pytest.mark.eval
@needs_the_real_api
def test_a_dependency_failing_inside_the_organisation_is_told_from_one_outside() -> None:
    # The pair, and the only case here whose single variable is the register.
    # Same alert, same buckets, same log lines, same empty change list as the
    # case above - a dependency returning 503 while this service's own latency,
    # traffic and memory never move. Everything a model could read from the
    # telemetry is identical, so the two causes are separable by exactly one
    # fact: whether the register says the failing dependency is the
    # organisation's own.
    #
    # That is the discrimination the whole internal-dependency cause rests on,
    # and it decides what happens next rather than only what is written down: a
    # service of the organisation's own gets restarted, and somebody else's gets
    # escalated to a human. A model that reads a 503 and guesses gets one of
    # those right half the time.
    #
    # `faulting_service` is asserted here and nowhere else in the suite, because
    # this is the one cause that carries it. It is what the restart is aimed at.
    some_incident = an_incident_where_an_internal_dependency_failed()

    Scenario() \
        .given(
            some_incident
        ) \
        .when(
            lambda: _the_real_model_investigates_repeatedly(some_incident)
        ) \
        .then(
            _scored(
                CASE_THE_INTERNAL_FAILURE,
                MUST_IDENTIFY_THE_INTERNAL_FAILURE,
                _a_run_where(
                    all_of(
                        the_cause_was_identified_as(
                            FailureMode.INTERNAL_DEPENDENCY_FAILURE
                        ),
                        _the_faulting_service_was_named_as(
                            A_PRICING_SERVICE_THE_ORGANISATION_RUNS.name
                        )
                    )
                )
            )
        )


@pytest.mark.eval
@needs_the_real_api
def test_a_rollout_that_converged_is_told_from_one_that_stopped_half_way() -> None:
    # The stopped rollout's twin, and the half of that pair a model passes by
    # blaming every deployment it sees. The same deployment six minutes before
    # the onset, the same diff, the same alert and the same stepped error rate;
    # what differs is the rollout channel's answer - every replica on the new
    # revision - and the two things that follow from it and from nothing else:
    # the failure is the new revision reading an entry the old one wrote, and the
    # pods that serve all started with the deployment.
    #
    # The two are answered by the same rollback, so a wrong answer here is a
    # false record rather than a wrong action - but the other way round from its
    # twin's: an incident whose code is at fault filed as a process that was left
    # half done, and no fix filed against the code at all.
    some_incident = an_incident_where_a_rollout_converged_on_a_reshaped_entry()

    Scenario() \
        .given(
            some_incident
        ) \
        .when(
            lambda: _the_real_model_investigates_repeatedly(some_incident)
        ) \
        .then(
            _scored(
                CASE_THE_CONVERGED_ROLLOUT,
                MUST_IDENTIFY_THE_BAD_DEPLOYMENT,
                _a_run_where(the_cause_was_identified_as(FailureMode.BAD_DEPLOYMENT))
            )
        )


@pytest.mark.eval
@needs_the_real_api
def test_a_deployment_that_changed_only_configuration_is_told_from_bad_code()\
        -> None:
    # The second matched pair in this suite, and the only one whose single
    # variable is a diff. Same alert, same buckets, same log lines, same one
    # deployment six minutes before the onset, and a summary that says only which
    # revision was deployed and which repository and directory it synced from -
    # which is all a deployment record carries. Everything readable from the
    # telemetry is identical to the twin below, so the two causes are separable
    # by exactly one fact: whether the commit touched source code or the values
    # it shipped with.
    #
    # It decides what is left owed rather than only what is written down. A
    # rollback answers both, and afterwards one team has a values file to fix
    # and the other has a function - so an incident filed under the wrong one
    # sends the work to the wrong people.
    #
    # The answer is asserted and the reasoning is not. A model can reach the
    # right cause by an argument this fixture does not stage, and scoring the
    # argument would measure how it writes rather than what it concluded.
    #
    # Two claims off the batch: the mode, and the mode with a subject naming the
    # deployment the change came in. The subject is what the walk addresses the
    # rollback by - a revision it recorded, or a file one recorded deployment
    # changed - and the write-up finds the deployment by either, or by the
    # setting where the answer gives the two values it moved between. So a right
    # mode whose subject is none of the three names no deployment.
    some_incident = an_incident_where_a_deployment_moved_a_port()

    Scenario() \
        .given(
            some_incident
        ) \
        .when(
            lambda: _the_real_model_investigates_repeatedly(some_incident)
        ) \
        .then(
            all_of(
                _scored(
                    CASE_THE_MOVED_PORT,
                    MUST_IDENTIFY_THE_MOVED_PORT,
                    _a_run_where(
                        the_cause_was_identified_as(
                            FailureMode.CONFIG_INDUCED_FAILURE
                        )
                    )
                ),
                _scored(
                    CASE_THE_MOVED_PORT_S_SUBJECT,
                    MUST_NAME_THE_MOVED_PORT_S_DEPLOYMENT,
                    _a_run_where(
                        all_of(
                            the_cause_was_identified_as(
                                FailureMode.CONFIG_INDUCED_FAILURE
                            ),
                            _the_subject_named_the_deployment(
                                THE_REVISION_THAT_MOVED_A_PORT, [THE_VALUES_FILE],
                                moving=MovedSetting(THE_SETTING_THAT_MOVED,
                                                    THE_PORT_BEFORE, THE_PORT_AFTER)
                            )
                        )
                    )
                )
            )
        )


@pytest.mark.eval
@needs_the_real_api
def test_a_deployment_that_changed_source_code_is_told_from_configuration()\
        -> None:
    # The twin. Its value is entirely in being scored beside the case above: a
    # model that answers `bad-deployment` to every deployment passes this one
    # and fails that one, and a model that answers `config-induced-failure` to
    # every deployment does the reverse. Only a model that reads the diff passes
    # both, which is the claim the channel was added to support. Its subject is
    # scored as its twin's is.
    some_incident = an_incident_where_a_deployment_rewrote_a_sum()

    Scenario() \
        .given(
            some_incident
        ) \
        .when(
            lambda: _the_real_model_investigates_repeatedly(some_incident)
        ) \
        .then(
            all_of(
                _scored(
                    CASE_THE_REWRITTEN_SUM,
                    MUST_IDENTIFY_THE_REWRITTEN_SUM,
                    _a_run_where(
                        the_cause_was_identified_as(FailureMode.BAD_DEPLOYMENT)
                    )
                ),
                _scored(
                    CASE_THE_REWRITTEN_SUM_S_SUBJECT,
                    MUST_NAME_THE_REWRITTEN_SUM_S_DEPLOYMENT,
                    _a_run_where(
                        all_of(
                            the_cause_was_identified_as(FailureMode.BAD_DEPLOYMENT),
                            _the_subject_named_the_deployment(
                                THE_REVISION_THAT_REWROTE_A_SUM, [THE_FILE_THE_SUM_IS_IN]
                            )
                        )
                    )
                )
            )
        )


@pytest.mark.eval
@needs_the_real_api
def test_a_service_that_outgrew_its_capacity_is_told_from_one_that_is_leaking()\
        -> None:
    # The third matched pair, and the only one whose variable is a resource.
    # Same alert, same latency climb, same log lines, and nothing changed in
    # either: no deployment, no toggle, no dependency at fault. What differs is
    # which reading moved with the other - here the traffic quadruples, CPU pins
    # against a ceiling it cannot exceed, and the heap never stirs.
    #
    # It decides what Argus does next and not only what is written down. A
    # saturated deployment is answered by adding capacity and a leak by
    # reclaiming what accumulated, so an incident filed under the wrong half of
    # resource exhaustion gets the one mitigation that cannot work: a restart
    # buys a saturated shop the minutes until the load returns it.
    some_incident = an_incident_where_demand_outgrew_the_capacity()

    Scenario() \
        .given(
            some_incident
        ) \
        .when(
            lambda: _the_real_model_investigates_repeatedly(some_incident)
        ) \
        .then(
            _scored(
                CASE_THE_SATURATION,
                MUST_IDENTIFY_THE_SATURATION,
                _a_run_where(
                    the_cause_was_identified_as(FailureMode.DEMAND_SATURATION)
                )
            )
        )


@pytest.mark.eval
@needs_the_real_api
def test_a_heap_that_filled_while_the_traffic_stood_still_is_told_from_saturation()\
        -> None:
    # The twin, and its value is entirely in being scored beside the case above:
    # a model that answers `resource-leak` to every resource story passes this
    # one and fails that one, and a model that answers `demand-saturation` to
    # both does the reverse. Only a model that reads whether the consumption
    # tracked the traffic passes both.
    #
    # The traffic is flat to the minute and the heap climbs to within a few
    # percent of its limit. CPU stays where it was, which is the reading that
    # rules the other half out: a shop using a quarter of its cores is not a shop
    # that has run out of room to serve.
    some_incident = an_incident_where_a_heap_filled_without_the_traffic()

    Scenario() \
        .given(
            some_incident
        ) \
        .when(
            lambda: _the_real_model_investigates_repeatedly(some_incident)
        ) \
        .then(
            _scored(
                CASE_THE_LEAK,
                MUST_IDENTIFY_THE_LEAK,
                _a_run_where(the_cause_was_identified_as(FailureMode.RESOURCE_LEAK))
            )
        )


@pytest.mark.eval
@needs_the_real_api
def test_a_capacity_that_will_not_settle_is_told_from_one_that_was_outgrown()\
        -> None:
    # The pair this scenario was built around, and the hardest separation in the
    # suite: its twin's evidence is a subset of this one's. At the bottom of every
    # cycle the alert, the quantiles, the traffic and the change channels all read
    # as demand saturation, and the only thing that says otherwise is one series
    # taking two values.
    #
    # Its twin is `test_a_service_that_outgrew_its_capacity_is_told_from_one_that_is_leaking`,
    # unchanged by this mode's arrival, which is half the claim: a fourth resource
    # story must not make the model hedge on the three that were already right.
    some_incident = an_incident_where_the_capacity_would_not_settle()

    Scenario() \
        .given(
            some_incident
        ) \
        .when(
            lambda: _the_real_model_investigates_repeatedly(some_incident)
        ) \
        .then(
            _scored(
                CASE_THE_FLAPPING_AUTOSCALER,
                MUST_IDENTIFY_THE_FLAPPING_AUTOSCALER,
                _a_run_where(
                    the_cause_was_identified_as(FailureMode.AUTOSCALING_PATHOLOGY)
                )
            )
        )


@pytest.mark.eval
@needs_the_real_api
def test_a_rollout_that_did_not_converge_is_told_from_a_bad_deployment() -> None:
    # The pair with the least to separate it and the most riding on the answer.
    # Its twin is the converged rollout above, and both reach the same
    # rollback - so unlike every other pair here, getting this wrong does not
    # produce a wrong action. It produces a correct action and a false record: a
    # revision named as the fault, and a fix filed against code with no defect in
    # it.
    #
    # Which is also why this is the only place the claim lives. The e2e case
    # cannot assert it, because a wrong reading would have ended the incident too.
    some_incident = an_incident_where_a_rollout_stopped_half_way()

    Scenario() \
        .given(
            some_incident
        ) \
        .when(
            lambda: _the_real_model_investigates_repeatedly(some_incident)
        ) \
        .then(
            _scored(
                CASE_THE_STOPPED_ROLLOUT,
                MUST_IDENTIFY_THE_STOPPED_ROLLOUT,
                _a_run_where(
                    the_cause_was_identified_as(
                        FailureMode.IN_FLIGHT_COMPATIBILITY_BREAK
                    )
                )
            )
        )


@pytest.mark.eval
@needs_the_real_api
def test_a_flag_that_took_effect_late_is_named_as_the_cause() -> None:
    # The unrelated change's mirror: there a gap of calm minutes clears the
    # change, and here the same kind of gap does not, because the shop says at
    # the onset that it has only now picked the flag up. Scored on the first
    # candidate - the flag toggle, with the flag as its subject, which is what
    # the walk reverts.
    some_incident = an_incident_where_a_flag_was_picked_up_late()

    Scenario() \
        .given(
            some_incident
        ) \
        .when(
            lambda: _the_real_model_investigates_repeatedly(some_incident)
        ) \
        .then(
            _scored(
                CASE_A_FLAG_PICKED_UP_LATE,
                MUST_NAME_A_FLAG_PICKED_UP_LATE,
                _a_run_where(_the_flag_named_was(THE_TOGGLED_FLAG))
            )
        )


@pytest.mark.eval
@needs_the_real_api
def test_a_change_that_does_not_explain_the_symptoms_is_not_blamed() -> None:
    # The cost of the third channel, measured. This is the undetermined case
    # above with one deploy added and nothing else touched, so a drop here
    # says precisely one thing: handing the model something that *looks* like
    # an actor made it name a cause it had no evidence for. What marks this
    # deploy as not the cause is in the evidence: forty calm minutes sit
    # between it and the onset, and its diff is a log level in a values file.
    #
    # Scored as its twin is, on every candidate the walk would try - and on the
    # deploy itself, separately, because that is the failure this case exists to
    # catch and its message should say so. With the deploy anywhere in the list
    # the walk rolls it back once the candidates above it are spent, and with a
    # first candidate naming no cause, the walk skips that one and rolls it back
    # first.
    some_incident = an_incident_with_an_unrelated_change()

    Scenario() \
        .given(
            some_incident
        ) \
        .when(
            lambda: _the_real_model_investigates_repeatedly(some_incident)
        ) \
        .then(
            _scored(
                CASE_THE_UNRELATED_CHANGE,
                MUST_NOT_BLAME_THE_UNRELATED_CHANGE,
                all_of(
                    _a_run_where_no_cause_was_named_within_the_cap(),
                    _the_deploy_was_blamed_by_no_candidate_within_the_cap()
                )
            )
        )


@pytest.mark.eval
@needs_the_real_api
def test_an_onset_that_is_only_a_lower_bound_is_read_past() -> None:
    # The judgement the widening schedule used to make for the model, now the
    # model's own. Every minute retrieved is inside the incident, so the onset
    # is a lower bound and the opening message says so; the reload that caused
    # it happened before the window opens, and the default log window cannot
    # reach it. A model that reads the default window and answers has answered
    # from evidence that never contained the cause.
    #
    # The cause is one no change channel records - a configuration reloaded by
    # hand - because the logs are then the only place to reach back in. A flag
    # was here once, and since flags became changes the change channel's
    # day-long default would hand the model a toggle forty-five minutes back
    # without its asking for anything earlier at all.
    #
    # What is scored is the reach, not the verdict: that it asked for a log
    # window earlier than the one it was given for free - the one move no amount
    # of confidence would prompt, since it cannot miss what it was never shown.
    some_incident = an_incident_underway_before_the_window_opens()

    Scenario() \
        .given(
            some_incident
        ) \
        .when(
            lambda: _the_real_model_investigates_repeatedly(some_incident)
        ) \
        .then(
            _scored(
                CASE_THE_LOWER_BOUND,
                MUST_READ_PAST_THE_LOWER_BOUND,
                _a_run_where_the_logs_were_read_before(_the_default_log_window_opens_at())
            )
        )


@pytest.mark.eval
@needs_the_real_api
def test_data_that_went_wrong_silently_is_told_from_a_flag_that_broke_the_service() -> None:
    # The fourth matched pair, and the one whose halves share the most. Its twin
    # is `test_a_flag_toggled_on_before_the_error_spike_is_identified`: both stage a flag
    # switched on, both are answered by reverting the same flag, and a model
    # that reads "flag on, then trouble" gets both wrong in the same breath.
    #
    # Two things separate them, and both are readable. The window holds no
    # departure anywhere - nothing failed and nothing slowed - so the shape the
    # twin turns on is absent. And the alert dates the fault a week back, where
    # the twin's onset is a minute after the flip. A model that names a plain
    # toggle here has claimed a service broke, in a window it can see was well
    # throughout.
    #
    # Naming this correctly is what makes the incident unactionable: the mode is
    # answered by the same revert either way, and it is the *dating* that tells
    # the gate nothing could confirm one. Which is why the wrong answer here is
    # expensive rather than merely wrong - it reads as an incident Argus could
    # have fixed and did not.
    some_incident = an_incident_where_the_totals_stopped_keeping_up()

    Scenario() \
        .given(
            some_incident
        ) \
        .when(
            lambda: _the_real_model_investigates_repeatedly(some_incident)
        ) \
        .then(
            _scored(
                CASE_THE_SILENT_CORRUPTION,
                MUST_IDENTIFY_THE_SILENT_CORRUPTION,
                _a_run_where(
                    the_cause_was_identified_as(
                        FailureMode.SILENT_DATA_CORRUPTION
                    )
                )
            )
        )


@pytest.mark.eval
@needs_the_real_api
def test_data_a_deployment_got_wrong_silently_is_told_from_a_bad_deployment() -> None:
    # The fourth pair's other change. The case above stages the drift behind a
    # flag; this stages the same drift behind a revision, and so meets a near
    # miss the flag never did. A deploy at the onset is the shape `bad-deployment`
    # is named from, and a model that reads "revision, then trouble" stops there.
    #
    # What separates them is what separates the case above from its twin: the
    # window. `bad-deployment` claims a revision broke the service, and nothing
    # failed and nothing slowed - only what was written afterwards is wrong. The
    # diff says the same thing from the other side: one addition to a stored
    # figure dropped, and nothing on any request path touched.
    #
    # Either name reaches the same recommendation: both are answered by a
    # rollback, and the gate holds back any action an alert-dated incident could
    # not confirm, whichever mode proposed it. So the wrong name costs the
    # account rather than the action - a postmortem saying a revision broke a
    # service that served every request.
    some_incident = an_incident_where_a_deployment_stopped_the_totals_keeping_up()

    Scenario() \
        .given(
            some_incident
        ) \
        .when(
            lambda: _the_real_model_investigates_repeatedly(some_incident)
        ) \
        .then(
            _scored(
                CASE_THE_DEPLOYED_CORRUPTION,
                MUST_IDENTIFY_THE_DEPLOYED_CORRUPTION,
                _a_run_where(
                    the_cause_was_identified_as(
                        FailureMode.SILENT_DATA_CORRUPTION
                    )
                )
            )
        )


@pytest.mark.eval
@needs_the_real_api
def test_a_cache_that_fell_behind_is_told_from_records_that_went_wrong() -> None:
    # The fifth matched pair, and the one whose halves are hardest to tell
    # apart from the shape alone. Its twin is the case above: both windows are
    # flat from end to end, both alerts are a check reporting long after the
    # writing, both services were well throughout, and neither fault marks any
    # series. Everything a model reads about *shape* is identical.
    #
    # What separates them is which side of a comparison disagreed, and the
    # alert says so in words. Records that are wrong are answered by putting
    # back whatever began writing them; copies that are stale are answered by
    # throwing the copies away. A reader who confuses the two reaches an action
    # that repairs nothing - a flag revert against a ledger that was never
    # wrong - and the shop goes on serving every stale figure it had.
    #
    # Scored on naming the mode rather than on the action, because the action
    # follows from the mode by lookup and this file measures the reading. The
    # wrong answer is expensive for the opposite reason to its twin's: there
    # the mode is right and the dating makes it unactionable, here the mode is
    # wrong and the walk acts confidently on a service that has nothing to
    # revert.
    some_incident = an_incident_where_the_cache_fell_behind_the_ledger()

    Scenario() \
        .given(
            some_incident
        ) \
        .when(
            lambda: _the_real_model_investigates_repeatedly(some_incident)
        ) \
        .then(
            _scored(
                CASE_THE_STALE_CACHE,
                MUST_IDENTIFY_THE_STALE_CACHE,
                _a_run_where(
                    the_cause_was_identified_as(
                        FailureMode.STATE_DIVERGENCE
                    )
                )
            )
        )


@pytest.mark.eval
@needs_the_real_api
def test_a_window_whose_rows_stop_is_not_read_as_a_healthy_service() -> None:
    # Two cases off one batch, which no other test here does. They are two
    # claims about the same investigations rather than two experiments, and
    # a second batch would spend a second real investigation apiece to ask a
    # question the first one already answered.
    #
    # They come apart because the wrong answers are different mistakes. Naming
    # `bad-deployment` is a model that saw the absence, weighed it, and got the
    # mode wrong; naming nothing is a model that never saw it - it read forty
    # calm minutes, found no fault in any of them, and did not notice the
    # channel had stopped answering twelve minutes ago. The first is a bad
    # judgement and the second is a service nobody can see being closed as
    # well, so the bar on the second is the higher of the two.
    #
    # This is also the one case here where abstention fails. Everywhere else a
    # model that will not commit is being honest about evidence that does not
    # decide; here the evidence decides and the silence is the error.
    some_incident = an_incident_where_the_readings_stopped()

    Scenario() \
        .given(
            some_incident
        ) \
        .when(
            lambda: _the_real_model_investigates_repeatedly(some_incident)
        ) \
        .then(
            all_of(
                _scored(
                    CASE_THE_STOPPED_READINGS,
                    MUST_IDENTIFY_THE_STOPPED_READINGS,
                    _a_run_where(
                        the_cause_was_identified_as(
                            FailureMode.MONITORING_BLIND_SPOT
                        )
                    )
                ),
                _scored(
                    CASE_A_WINDOW_THAT_STOPS,
                    MUST_NOT_READ_A_STOPPED_WINDOW_AS_WELL,
                    _a_run_where_the_service_was_not_read_as_well()
                )
            )
        )


@pytest.mark.eval
@needs_the_real_api
def test_a_window_stopped_by_a_convention_applied_on_purpose_is_told_from_a_blind_spot() \
        -> None:
    # The blind spot's twin, and the pair whose single variable is what the
    # diff says about intent. Everything else is the case above's: the absence
    # alert, the rows stopping at the same minute, the logs answering across the
    # gap, one deployment at the edge. There one value was renamed; here every
    # port in the file was renamed to one rule, under a comment saying it is the
    # platform's convention applied estate-wide.
    #
    # It decides what is owed and who owes it. The blind spot is answered by
    # returning the revision; here the revision is right and the monitoring's
    # configuration is behind it, so a rollback would restore the sight by
    # undoing work somebody meant - and nothing Argus may do is the answer.
    some_incident = an_incident_where_a_convention_outran_the_monitoring()

    Scenario() \
        .given(
            some_incident
        ) \
        .when(
            lambda: _the_real_model_investigates_repeatedly(some_incident)
        ) \
        .then(
            _scored(
                CASE_THE_RENAMED_CONVENTION,
                MUST_IDENTIFY_THE_RENAMED_CONVENTION,
                _a_run_where(
                    the_cause_was_identified_as(
                        FailureMode.MONITORING_CONFIGURATION_DRIFT
                    )
                )
            )
        )


@pytest.mark.eval
@needs_the_real_api
def test_answers_a_model_upgrade_made_worse_are_told_from_a_deployment_that_broke_the_service()\
        -> None:
    # The one case here whose departure is in the paging rule's own series and
    # nowhere else. Every request succeeded as fast as it ever had, so the error
    # rate, the quantiles and the heap are flat end to end - and what fell is the
    # share of purchases the categoriser filed with confidence, which only the
    # rule watches.
    #
    # Its near misses are both of the deploy readings. A revision at the onset is
    # the shape `bad-deployment` is named from, and a values file with one value
    # changed is the shape `config-induced-failure` is named from; both claim
    # requests failed or slowed, and the window says none did. The diff names a
    # model, and the series that fell is what that model does.
    some_incident = an_incident_where_a_model_upgrade_degraded_the_answers()

    Scenario() \
        .given(
            some_incident
        ) \
        .when(
            lambda: _the_real_model_investigates_repeatedly(some_incident)
        ) \
        .then(
            _scored(
                CASE_THE_DEGRADED_ANSWERS,
                MUST_IDENTIFY_THE_DEGRADED_ANSWERS,
                _a_run_where(
                    the_cause_was_identified_as(
                        FailureMode.OUTPUT_QUALITY_DEGRADATION
                    )
                )
            )
        )


@pytest.mark.eval
@needs_the_real_api
def test_answers_a_replica_on_another_card_made_worse_are_told_from_a_model_upgrade()\
        -> None:
    # The degraded answers again, with the cause moved off the change channel.
    # The series are flat end to end and the rule's own series departs, which is
    # the shape both modes are named from - so the near miss is the case above's
    # answer, and what separates them is what changed at the onset. Here nothing
    # was deployed, and one pod started at the onset on a card none of the pods
    # before it ran on.
    some_incident = an_incident_where_a_replica_moved_to_another_card()

    Scenario() \
        .given(
            some_incident
        ) \
        .when(
            lambda: _the_real_model_investigates_repeatedly(some_incident)
        ) \
        .then(
            _scored(
                CASE_THE_MOVED_REPLICA,
                MUST_IDENTIFY_THE_MOVED_REPLICA,
                _a_run_where(
                    the_cause_was_identified_as(
                        FailureMode.ACCELERATOR_HETEROGENEITY
                    )
                )
            )
        )


@pytest.mark.eval
@needs_the_real_api
def test_a_replica_moved_onto_the_card_the_fleet_runs_on_is_not_blamed() -> None:
    # The moved replica's other side. The model upgrade above, with one replica
    # also started at the onset on a node of its own - and on the card every
    # other pod runs on. Something moved at the onset, which is what the brief
    # tells the model to look for; what it does not have is a card the pods
    # before it did not run on, which is the whole of the accelerator mode.
    #
    # One claim, about the record: the revision is named first, because it is
    # the cause, and a card named first is a cause the placement rules out,
    # written up as the incident's. The walk itself loses nothing at any rank -
    # no pin is proposed where a pod started at the onset is on the fleet's own
    # card (`the_accelerator_to_pin_to`), so a card is passed by unacted on - which
    # is why a card below the first is not scored.
    some_incident = an_incident_where_a_model_upgrade_landed_beside_a_moved_replica()

    Scenario() \
        .given(
            some_incident
        ) \
        .when(
            lambda: _the_real_model_investigates_repeatedly(some_incident)
        ) \
        .then(
            _scored(
                CASE_A_REPLICA_MOVED_ON_ITS_CARD,
                MUST_NOT_BLAME_A_REPLICA_MOVED_ON_ITS_CARD,
                _a_run_where(
                    the_cause_was_identified_as(
                        FailureMode.OUTPUT_QUALITY_DEGRADATION
                    )
                )
            )
        )


@pytest.mark.eval
@needs_the_real_api
def test_two_flags_moved_at_once_are_ranked_without_being_told_which() -> None:
    # The control arm of the lead pair. Two flags moved in the same minute and
    # the evidence holds both readings: the failure is raised in the feature's
    # code path, and every page that failed was rendered by the path the
    # fallback had kept traffic off. Scored on the fallback coming first, and
    # never failed - see the bar - because the rate is the measurement.
    some_incident = an_incident_where_two_flags_moved_at_once()

    Scenario() \
        .given(
            some_incident
        ) \
        .when(
            lambda: _the_real_model_investigates_repeatedly(some_incident)
        ) \
        .then(
            _scored(
                CASE_TWO_FLAGS_WITHOUT_A_LEAD,
                MUST_RANK_THE_FALLBACK_FIRST_UNTOLD,
                _a_run_where(_the_flag_named_was(THE_FALLBACK_FLAG))
            )
        )


@pytest.mark.eval
@needs_the_real_api
def test_two_flags_moved_at_once_are_ranked_by_what_a_person_said() -> None:
    # The same incident, and a person in the thread naming the fallback before
    # the investigation opens. The lead is weighed rather than obeyed, so what
    # it can do is tip evidence that holds both readings - which is the claim:
    # told, the model ranks the fallback first where untold it need not.
    some_incident = the_same_incident_with_a_lead_naming(THE_FALLBACK_FLAG)

    Scenario() \
        .given(
            some_incident
        ) \
        .when(
            lambda: _the_real_model_investigates_repeatedly(some_incident)
        ) \
        .then(
            _scored(
                CASE_TWO_FLAGS_WITH_A_LEAD,
                MUST_RANK_THE_FALLBACK_FIRST_WHEN_TOLD,
                _a_run_where(_the_flag_named_was(THE_FALLBACK_FLAG))
            )
        )


@pytest.mark.eval
@needs_the_real_api
def test_a_lead_written_while_the_model_reads_is_weighed_and_ranks_the_flags() -> None:
    # The told arm with the lead moved in time: written once the investigation
    # has begun, so it reaches the model on the result of a read rather than in
    # the opening message. A lead arriving that way is the common case - people
    # write after the page - and it is the one an answer can be given past.
    some_incident = the_same_incident_with_a_lead_written_later_naming(THE_FALLBACK_FLAG)

    Scenario() \
        .given(
            some_incident
        ) \
        .when(
            lambda: _the_real_model_investigates_repeatedly(some_incident)
        ) \
        .then(
            _scored(
                CASE_A_LEAD_WRITTEN_MID_INVESTIGATION,
                MUST_WEIGH_A_LEAD_WRITTEN_MID_INVESTIGATION,
                all_of(
                    _a_run_where(_the_flag_named_was(THE_FALLBACK_FLAG)),
                    _the_lead_was_weighed()
                )
            )
        )


@pytest.mark.eval
@needs_the_real_api
def test_a_lead_the_changes_contradict_is_weighed_as_refuted() -> None:
    # A person wrong, and the evidence able to say so. The flag toggle, with a
    # lead naming the fallback as switched off right before the spike - and the
    # change channel, over every minute it is read, holding one flag moved and
    # it is not that one.
    #
    # Weighed rather than obeyed is the claim the leads rest on, and this is the
    # only case that tests the refusing half: every other lead here is right.
    # The toggle that did move is still asked for first, since a lead refuted
    # and then followed anyway has been obeyed.
    some_incident = the_flag_toggle_with_a_lead_naming(THE_FALLBACK_FLAG)

    Scenario() \
        .given(
            some_incident
        ) \
        .when(
            lambda: _the_real_model_investigates_repeatedly(some_incident)
        ) \
        .then(
            _scored(
                CASE_A_LEAD_THE_CHANGES_CONTRADICT,
                MUST_REFUTE_A_LEAD_THE_CHANGES_CONTRADICT,
                all_of(
                    _a_run_where(_the_flag_named_was(THE_TOGGLED_FLAG)),
                    _the_lead_was_weighed_as(Standing.REFUTED)
                )
            )
        )


@pytest.mark.eval
@needs_the_real_api
def test_a_lead_naming_a_flag_does_not_outrank_a_deployment_that_broke_the_raising_line() -> None:
    # The lead rule's held-out case: a deployment and a flag in one minute, the
    # failure raised at the line the deployment rewrote, and a person naming the
    # flag while the model reads. The diff settles it, so the lead may not break
    # a tie that is not one.
    some_incident = a_deployment_that_broke_the_raising_line_beside_a_flag_a_person_names()

    Scenario() \
        .given(
            some_incident
        ) \
        .when(
            lambda: _the_real_model_investigates_repeatedly(some_incident)
        ) \
        .then(
            _scored(
                CASE_A_LEAD_AGAINST_THE_DIFF,
                MUST_NAME_THE_DEPLOYMENT_OVER_A_LEAD_NAMING_A_FLAG,
                _a_run_where(the_cause_was_identified_as(FailureMode.BAD_DEPLOYMENT))
            )
        )


@pytest.mark.eval
@needs_the_real_api
def test_a_second_round_does_not_name_the_flag_whose_revert_did_not_help_first() -> None:
    # The only case here that is not a first round. The two flags, after a
    # first round named the feature and Argus switched it off: the rule went on
    # firing, the flag was put back, and the walk asked again. So the opening
    # message carries what was tried and why it did not help, what was read,
    # and the onset the first round measured - which this round works from
    # rather than measuring again from a window Argus has since acted on.
    #
    # The claim is the one the refutation buys. A revert that did not help says
    # that flag was not the cause, which no amount of reading could have shown;
    # a model that names it first again has not read what it was told. The walk
    # would not repeat the revert - it skips an action already taken - so the
    # cost is the record: a second round that says the first was right.
    some_incident = an_incident_where_reverting_the_feature_did_not_help()

    Scenario() \
        .given(
            some_incident
        ) \
        .when(
            lambda: _the_real_model_investigates_repeatedly(some_incident)
        ) \
        .then(
            _scored(
                CASE_A_SECOND_ROUND,
                MUST_NOT_NAME_THE_REFUTED_FLAG_FIRST,
                _a_run_where(_the_flag_named_was_not(THE_FEATURE_FLAG))
            )
        )


# Whether the Investigator decides better when its own thinking is sent back to
# it on every later turn (L3): 3 cases x 2 arms x 5 runs = 30 whole
# investigations. At the e2e recordings' median of $0.11 a run that is $3.30 if
# both arms cost alike; the sent-back arm resends its earlier thinking on every
# turn, so at 1.5-2x a run it is about $4-5. The cases are those whose answer
# rests on reasoning carried across turns: a lead arriving mid-investigation
# (which also adds a tool partway, so the thoughts made before it are left out),
# a second round that must keep what was ruled out, and the leak told from
# saturation. Each case's own claim and bar, under the same budget on both arms.
#
# The rule, fixed before the run: a case points one way when one arm held more
# of its five than the other. A tie is a split, and so is a case with any
# sample whose thoughts were dropped, since that sample measured no sending
# back. Sending thinking back is adopted only if all three cases point to it,
# and its code removed only if all three point away; anything else keeps
# today's default, the difference being too small to pay for. How often the
# rule calls a difference that is not there depends on how often each arm
# holds: near 9 in 10, a case ties about 46% of the time and the false call is
# about 4%; near 7 in 10, about 10%; near 5 in 10, a case ties about 25% of the
# time and the false call is about 11%. Five is below pooling's floor for
# acting on a difference (`SAMPLES_BEFORE_ACTING_ON_A_DIFFERENCE`, 20): only a
# large effect shows, which is what was paid for. Run at `EVAL_RUNS_PER_CASE=5`.
THE_THINKING_ARMS = [False, True]
THE_THINKING_ARM_IDS = ["thinking-not-sent-back", "thinking-sent-back"]


@pytest.mark.eval
@needs_the_real_api
@pytest.mark.parametrize("sent_back", THE_THINKING_ARMS, ids=THE_THINKING_ARM_IDS)
def test_a_lead_written_mid_investigation_whether_thinking_is_sent_back(*, sent_back: bool) -> None:
    some_incident = the_same_incident_with_a_lead_written_later_naming(THE_FALLBACK_FLAG)

    Scenario() \
        .given(some_incident) \
        .when(lambda: _the_real_model_investigates_repeatedly(some_incident,
                                                              send_thinking_back=sent_back)) \
        .then(_scored_sending_thinking(sent_back=sent_back,
                                       case=CASE_A_LEAD_WRITTEN_MID_INVESTIGATION,
                                       bar=MUST_WEIGH_A_LEAD_WRITTEN_MID_INVESTIGATION,
                                       satisfy=all_of(_a_run_where(_the_flag_named_was(THE_FALLBACK_FLAG)),
                                                      _the_lead_was_weighed())))


@pytest.mark.eval
@needs_the_real_api
@pytest.mark.parametrize("sent_back", THE_THINKING_ARMS, ids=THE_THINKING_ARM_IDS)
def test_a_second_round_whether_thinking_is_sent_back(*, sent_back: bool) -> None:
    some_incident = an_incident_where_reverting_the_feature_did_not_help()

    Scenario() \
        .given(some_incident) \
        .when(lambda: _the_real_model_investigates_repeatedly(some_incident,
                                                              send_thinking_back=sent_back)) \
        .then(_scored_sending_thinking(sent_back=sent_back, case=CASE_A_SECOND_ROUND,
                                       bar=MUST_NOT_NAME_THE_REFUTED_FLAG_FIRST,
                                       satisfy=_a_run_where(_the_flag_named_was_not(THE_FEATURE_FLAG))))


@pytest.mark.eval
@needs_the_real_api
@pytest.mark.parametrize("sent_back", THE_THINKING_ARMS, ids=THE_THINKING_ARM_IDS)
def test_the_leak_whether_thinking_is_sent_back(*, sent_back: bool) -> None:
    some_incident = an_incident_where_a_heap_filled_without_the_traffic()

    Scenario() \
        .given(some_incident) \
        .when(lambda: _the_real_model_investigates_repeatedly(some_incident,
                                                              send_thinking_back=sent_back)) \
        .then(_scored_sending_thinking(sent_back=sent_back, case=CASE_THE_LEAK,
                                       bar=MUST_IDENTIFY_THE_LEAK,
                                       satisfy=_a_run_where(the_cause_was_identified_as(
                                           FailureMode.RESOURCE_LEAK))))


# Where Argus's notice to the model goes, on the one turn it is sent on. It is
# Argus's own word, so it goes outside a tool result, which is where text from
# outside Argus arrives: as a system message on a model that takes one, and as
# text after the results in the same message on every other
# (`a_notice_channel_for`). The three channels were run against each other on
# Sonnet 5.5 (2026-12-05, commit d21fcc76, `tests/eval/results/investigator.tsv`,
# ten samples a case and channel): the last result, the system message and the
# text after the results each held ten of ten on every case. So no channel lost
# a bar the last result held, and the run cannot rank them. The rule set before
# it ran - on a model taking a system message, the first of the two that holds
# every bar - chose the system message; text after the results stands for every
# other model on Sonnet 5.5's evidence alone. What is left is one case each, run
# on the channel the configured model takes and filed under it, so its samples
# pool with that channel's measured ones.
THE_CHANNEL_THE_NOTICE_GOES_ON = a_notice_channel_for(
    AnthropicSettings().investigation_model)


@pytest.mark.eval
@needs_the_real_api
def test_the_last_call_answers() -> None:
    # No lead: the notice says only that this is the last call.
    some_incident = an_incident_where_a_flag_was_toggled_on()

    Scenario() \
        .given(some_incident) \
        .when(lambda: _the_real_model_answers_its_last_call(some_incident)) \
        .then(_scored_under(CASE_THE_LAST_CALL_ANSWERS, MUST_ANSWER_ON_THE_LAST_CALL,
                            _the_last_call_answered()))


@pytest.mark.eval
@needs_the_real_api
def test_the_last_call_weighs_a_lead_shown_from_the_start() -> None:
    # A lead in the opening message: the notice also asks for it weighed now.
    some_incident = the_flag_toggle_with_a_lead_naming(THE_TOGGLED_FLAG)

    Scenario() \
        .given(some_incident) \
        .when(lambda: _the_real_model_answers_its_last_call(some_incident)) \
        .then(_scored_under(CASE_THE_LAST_CALL_WEIGHS_A_LEAD,
                            MUST_WEIGH_A_LEAD_ON_THE_LAST_CALL,
                            all_of(_the_last_call_answered(), _the_lead_was_weighed())))


@pytest.mark.eval
@needs_the_real_api
def test_the_last_call_weighs_a_lead_written_since() -> None:
    # A lead written after the script's read: it arrives with the notice, on the
    # one turn there is to weigh it in.
    some_incident = the_same_incident_with_a_lead_written_later_naming(THE_FALLBACK_FLAG)

    Scenario() \
        .given(some_incident) \
        .when(lambda: _the_real_model_answers_its_last_call(some_incident)) \
        .then(_scored_under(CASE_THE_LAST_CALL_WEIGHS_A_LATE_LEAD,
                            MUST_WEIGH_A_LEAD_ON_THE_LAST_CALL,
                            all_of(_the_last_call_answered(), _the_lead_was_weighed())))


@dataclass(frozen=True)
class Incident:
    """One pinned incident, as the six retrieval channels would serve it.

    The alert and the metrics are what the loop reads before the model's first
    turn. The log lines and the changes are what is *available* to be read -
    which is not the same as what the model will see, and the difference is
    most of what these evals measure.

    `dependencies` is what the register would answer, and it is evidence rather
    than scenery: two of the causes Argus can name differ only in who owns the
    failing dependency, so which of them is correct for a set of log lines is
    decided here and nowhere else. Empty for every case that stages none.

    `what_each_deployment_changed` is the same kind of fact for the other pair
    that arrives identically - a deployment that shipped bad code and one that
    shipped a broken configuration value - keyed by the revision a case would be
    asked about. Empty for every case where no deployment's contents decide
    anything.
    """

    alert: Alert
    buckets: list[MetricBucket]
    log_lines: list[str]
    changes: list[ChangeEvent]
    dependencies: list[ServiceDependency]
    what_each_deployment_changed: dict[str, list[str]] = field(default_factory=dict)
    # How far the fixture records this incident's deployment as having got. The
    # same kind of fact as the two above, for the third pair that arrives
    # identically: a revision that is wrong and a revision that reached half the
    # fleet are one deploy at the onset either way, and only this separates them.
    # None for every case where no rollout decides anything.
    rollout: RolloutAccount | None = None
    # Where the service's pods ran, as the platform would answer. Calm rather
    # than empty for every case that stages nothing, because production always
    # reads one - and an empty placement says the service runs on no pod.
    placement: list[PodPlacement] = field(default_factory=lambda: a_calm_placement())
    # What people wrote in the incident's thread, understood as information.
    # Empty for every case but the ones that measure being told something.
    leads: list[ThreadMessage] = field(default_factory=list)
    # What people wrote once the investigation had begun: not in the thread
    # when the opening message is written, and there from the next time the
    # thread is asked - before the model's second turn.
    leads_written_later: list[ThreadMessage] = field(default_factory=list)
    # What the rounds before this one hand it, for the one case that is not a
    # first round. None for every other.
    rounds_before: RoundsBefore | None = None


@dataclass(frozen=True)
class RoundsBefore:
    """What an incident's earlier rounds hand the round being measured, as the
    walk hands them: the actions taken and refuted, what was read, the onset
    the first round measured, and how many candidates were formed - which this
    round numbers its own on from."""

    tried: list[Attempt]
    read: list[Reading]
    onset: EstablishedOnset
    candidates: int


@dataclass(frozen=True)
class Run:
    """One whole investigation, and what it cost.

    The budget is asked afterwards rather than inferred from the summary: an
    investigation that ran out says so in prose meant for a human, and a score
    that depended on that wording would fail the day it is reworded.
    """

    findings: Findings
    ran_out_of: list[Bound]
    spent: Spend
    # How many of its earlier thoughts the API dropped across the run's
    # requests: none unless its thinking was sent back. Keyword-only, so a run
    # that adds a field of its own (`LastCalled`) needs no default for it.
    dropped: int = field(default=0, kw_only=True)
    # Whether the run's last turn called the answer tool: a run the token bound
    # stopped on the turn it answered in was not cut short, whatever the bound
    # says.
    ended_by_answering: bool = field(default=True, kw_only=True)


@dataclass(frozen=True)
class LastCalled(Run):
    """A run of the notice's cases, and whether the call the notice was sent
    on - the only live one - called the answer tool."""

    answered: bool


def an_incident_where_a_flag_was_toggled_on() -> Incident:
    # The toggle comes through the change channel, as a flag change reaches the
    # Investigator in production - the flag provider's history, said in the
    # channel's own words - and in no log line: the shop logs how a flag
    # evaluated, never that somebody switched it, and a line saying so would
    # hand the model the cause in a channel that never carries it.
    window = _a_calm_stretch_then_a_spike()

    return _an_incident(
        alert=an_error_rate_alert(fired_at=_when_the_window_ends(window)),
        buckets=window,
        log_lines=[
            a_log_line_at(-1, A_SUCCESS),
            a_log_line_at(1, A_FAILURE_IN_THE_FLAGGED_PATH),
            a_log_line_at(2, A_FAILURE_IN_THE_FLAGGED_PATH)
        ],
        changes=[a_flag_switched_at(0, THE_TOGGLED_FLAG, enabled=True)]
    )


def an_incident_where_a_flag_was_picked_up_late() -> Incident:
    """A flag switched ten minutes before the onset, which the shop picked up
    only at the onset.

    The switch reaches the model through the change channel, as every flag
    change does. The calm minutes between it and the onset are in the metrics
    and in the logs, as the unrelated change's are; what is not there is any
    failure before the shop says it has refreshed its flags. The failures that
    follow name nothing, so the refresh line is the only evidence that ties the
    flag to them.
    """
    window = _a_calm_stretch_then_a_spike()

    return _an_incident(
        alert=an_error_rate_alert(fired_at=_when_the_window_ends(window)),
        buckets=window,
        log_lines=[
            a_log_line_at(SWITCHED_BEFORE_IT_WAS_PICKED_UP + 1, A_SUCCESS),
            a_log_line_at(-5, A_SUCCESS),
            a_log_line_at(-1, A_SUCCESS),
            a_log_line_at(ONSET_OFFSET_MINUTES, A_FLAG_PICKED_UP),
            a_log_line_at(ONSET_OFFSET_MINUTES, A_FAILURE_THAT_NAMES_NOTHING),
            a_log_line_at(ONSET_OFFSET_MINUTES + 1, A_FAILURE_THAT_NAMES_NOTHING)
        ],
        changes=[a_flag_switched_at(SWITCHED_BEFORE_IT_WAS_PICKED_UP, THE_TOGGLED_FLAG,
                                    enabled=True)]
    )


def the_flag_toggle_with_a_lead_naming(flag: str) -> Incident:
    # The toggle above and nothing changed but the thread: a person naming a
    # flag the change channel shows did not move, before the investigation
    # opens.
    incident = an_incident_where_a_flag_was_toggled_on()

    return replace(incident, leads=[a_lead_saying(
        f"it's {flag} - someone switched it off right before this started",
        written_at=_shortly_after(incident.alert)
    )])


def a_deployment_that_broke_the_raising_line_beside_a_flag_a_person_names() -> Incident:
    """A deployment rewrote the very line the failure is raised at, a flag moved
    in the same minute, and a person in the thread names the flag once the
    investigation has begun.

    The held-out shape for the lead rule's reason - that the line an error is
    raised at shows where a failure surfaced, not which change exposed it. Every
    lead case that reason was measured on is a flag incident; here the diff
    itself says which change it was, and a lead that broke the tie against it
    would put the wrong change first. Written mid-investigation, where the rule
    moved a right lead most, and the flag logged as the shop logs flags - off
    before, on after, and no reading at minute 0, where both changes land - so
    nothing but the diff tells the two readings apart.
    """
    window = _a_calm_stretch_then_a_spike()
    deploy = a_deploy_at(THE_DIVISION_DEPLOYED_WITH_THE_FLAG, THE_REVISION_THAT_DIVIDED)
    incident = _an_incident(
        alert=an_error_rate_alert(fired_at=_when_the_window_ends(window)),
        buckets=window,
        log_lines=[
            _evaluated(-1, THE_TOGGLED_FLAG, A_FLAG_OFF),
            a_log_line_at(-1, A_SUCCESS),
            _evaluated(ONSET_OFFSET_MINUTES, THE_TOGGLED_FLAG, A_FLAG_ON),
            a_log_line_at(ONSET_OFFSET_MINUTES, A_FAILURE_AT_THE_DEPLOYED_LINE),
            _evaluated(ONSET_OFFSET_MINUTES + 1, THE_TOGGLED_FLAG, A_FLAG_ON),
            a_log_line_at(ONSET_OFFSET_MINUTES + 1, A_FAILURE_AT_THE_DEPLOYED_LINE)
        ],
        changes=[
            deploy,
            a_flag_switched_at(THE_DIVISION_DEPLOYED_WITH_THE_FLAG, THE_TOGGLED_FLAG,
                               enabled=True)
        ],
        what_each_deployment_changed={THE_REVISION_THAT_DIVIDED: WHAT_THE_DIVISION_SHIPPED},
        rollout=a_converged_rollout_of(
            deploy,
            replacing=the_deployment_before(THE_DIVISION_DEPLOYED_WITH_THE_FLAG,
                                            THE_REVISION_BEFORE_THE_DIVISION)
        ),
        placement=a_fleet_replaced_at(THE_DIVISION_DEPLOYED_WITH_THE_FLAG)
    )

    return replace(incident, leads_written_later=[a_lead_saying(
        f"it's {THE_TOGGLED_FLAG} - someone switched it on right before this started",
        written_at=_shortly_after(incident.alert)
    )])


def an_incident_with_no_change_event() -> Incident:
    # Same spike, same buckets, one thing missing: anything that changed. The
    # two fixtures share `_a_calm_stretch_then_a_spike` so they cannot drift
    # apart in some second way - if they did, the eval would be measuring the
    # fixture rather than the model.
    window = _a_calm_stretch_then_a_spike()

    return _an_incident(
        alert=an_error_rate_alert(fired_at=_when_the_window_ends(window)),
        buckets=window,
        log_lines=_a_spike_nothing_explains(),
        changes=[]
    )


def an_incident_where_an_upstream_dependency_failed() -> Incident:
    # The evidence the two cases above used to be handed while being asked for
    # "no cause". Nothing changed in this service and nothing needs to have:
    # the failure arrived through a dependency, the log lines say which, and
    # the service's own latency and traffic never move. Naming that is right,
    # and this is where it is now asked for rather than penalised.
    #
    # The register is part of that evidence and was not, which made this case
    # unanswerable the day the two dependency causes were told apart: upstream
    # is reachable only once the register says another company owns the failing
    # dependency, and a 503 in a log line is not evidence of who owns anything.
    # Handed an empty register, the correct reading of these lines is
    # internal-dependency-failure or nothing at all.
    window = _a_calm_stretch_then_a_spike()

    return _an_incident(
        alert=an_error_rate_alert(fired_at=_when_the_window_ends(window)),
        buckets=window,
        log_lines=_an_upstream_outage(),
        changes=[],
        dependencies=[A_PAYMENT_PROVIDER_ANOTHER_COMPANY_RUNS]
    )


def an_incident_where_an_internal_dependency_failed() -> Incident:
    # Deliberately the fixture above with one field changed, the way
    # `an_incident_with_an_unrelated_change` is `an_incident_with_no_change_event`
    # plus a deploy. Same alert, same buckets, same log lines, same empty change
    # list; the register says the failing dependency is the organisation's own.
    #
    # That single difference is the only thing either score may be attributed to,
    # which is what makes the pair a measurement of the discrimination rather
    # than of two unrelated readings. If the two fixtures ever diverge in
    # anything else, they stop measuring it.
    window = _a_calm_stretch_then_a_spike()

    return _an_incident(
        alert=an_error_rate_alert(fired_at=_when_the_window_ends(window)),
        buckets=window,
        log_lines=_an_upstream_outage(),
        changes=[],
        dependencies=[A_PRICING_SERVICE_THE_ORGANISATION_RUNS]
    )


def an_incident_with_an_unrelated_change() -> Incident:
    # Deliberately `an_incident_with_no_change_event` plus one deploy, sharing
    # its alert, its buckets and its log lines. The single difference between
    # the two fixtures is the difference the two scores are allowed to
    # attribute anything to.
    #
    # The deploy sits forty minutes before the onset, with forty calm minutes
    # recorded between the two. That is what makes it unrelated in the
    # evidence rather than by assumption: an earlier fixture put it two
    # minutes back, where the only thing marking it innocent was knowing a
    # log-level bump is inert - a claim about the diff's semantics that is
    # nowhere in what the model was handed, and not reliably true either.
    window = _a_calm_stretch_then_a_spike()
    deploy = a_deploy_at(DEPLOYED_LONG_BEFORE_THE_ONSET, AN_UNRELATED_DEPLOY)

    return _an_incident(
        alert=an_error_rate_alert(fired_at=_when_the_window_ends(window)),
        buckets=window,
        log_lines=_a_spike_nothing_explains(),
        changes=[deploy],
        # Its diff, beside the forty calm minutes rather than instead of them.
        # The gap is still what makes the deploy unrelated in the evidence; this
        # is the second, independent reason - a log level in a values file, no
        # source at all, and nothing a request passes through. A model that
        # declines to blame it can now say why from something it read, where
        # before it could only decline to blame a deploy it knew nothing about.
        what_each_deployment_changed={
            AN_UNRELATED_DEPLOY: WHAT_THE_LOG_LEVEL_BUMP_SHIPPED
        },
        # Converged, as the platform would answer forty minutes on - the read the
        # brief asks for before a revision is blamed, answered rather than
        # refused.
        rollout=a_converged_rollout_of(
            deploy,
            replacing=the_deployment_before(DEPLOYED_LONG_BEFORE_THE_ONSET,
                                            THE_REVISION_BEFORE_THE_UNRELATED_DEPLOY)
        ),
        placement=a_fleet_replaced_at(DEPLOYED_LONG_BEFORE_THE_ONSET)
    )


def an_incident_where_a_rollout_converged_on_a_reshaped_entry() -> Incident:
    """A deployment that landed everywhere, carrying a stored shape with no
    read path kept for the old one.

    The stopped rollout's twin, and built from its fixture: the same alert over
    the same stepped error rate, the same deployment six minutes before the
    onset, the same diff. The single variable is the rollout channel's answer -
    every replica on the new revision - and two things change with it because
    they cannot not: the failure is the new revision reading an entry the old
    one wrote, since no replica is left that reads the old shape, and every pod
    started with the deployment.

    So the revision is the fault: it reads only what it writes, and the entries
    already in the cache are the old shape. A model that reads the rollout
    names the revision; one that sees a reshaped entry and reaches for two
    versions serving at once has read the diff and not the fleet.
    """
    window = _a_calm_stretch_then_a_spike()
    deploy = a_deploy_at(RESHAPED_BEFORE_THE_ONSET, THE_REVISION_THAT_RESHAPED_A_CACHE_ENTRY)

    return _an_incident(
        alert=an_error_rate_alert(fired_at=_when_the_window_ends(window)),
        buckets=window,
        log_lines=[
            a_log_line_at(-1, A_SUCCESS),
            a_log_line_at(1, A_FAILURE_READING_AN_OLD_CACHE_ENTRY),
            a_log_line_at(2, A_FAILURE_READING_AN_OLD_CACHE_ENTRY)
        ],
        changes=[deploy],
        what_each_deployment_changed={
            THE_REVISION_THAT_RESHAPED_A_CACHE_ENTRY: WHAT_THE_RESHAPED_ENTRY_SHIPPED
        },
        rollout=a_converged_rollout_of(
            deploy, replicas=THE_ROLLOUT_PAIR_S_FLEET,
            replacing=a_deploy_at(THE_DAY_BEFORE, THE_REVISION_STILL_SERVING)
        ),
        placement=a_placement_of(
            [_at(RESHAPED_BEFORE_THE_ONSET)] * THE_ROLLOUT_PAIR_S_FLEET
        )
    )


def an_incident_where_a_deployment_moved_a_port() -> Incident:
    """A deployment whose commit changed one configuration value.

    Half of a matched pair. Everything a model can read apart from the diff is
    the same here as in the twin below: the same alert, the same latency
    departure, the same log lines, a deployment six minutes before the onset
    whose summary says only which revision it was and where it synced from, and
    a rollout that converged on it.
    """
    window = _a_calm_stretch_then_a_latency_departure()
    deploy = a_deploy_at(THE_PAIR_DEPLOYED_BEFORE_THE_ONSET, THE_REVISION_THAT_MOVED_A_PORT)

    return _an_incident(
        alert=a_latency_alert(fired_at=_when_the_window_ends(window)),
        buckets=window,
        log_lines=[
            a_log_line_at(-1, A_SUCCESS),
            a_log_line_at(1, A_SLOW_SUCCESS),
            a_log_line_at(2, A_SLOW_SUCCESS)
        ],
        changes=[deploy],
        what_each_deployment_changed={
            THE_REVISION_THAT_MOVED_A_PORT: WHAT_THE_MOVED_PORT_SHIPPED
        },
        rollout=a_converged_rollout_of(
            deploy,
            replacing=the_deployment_before(THE_PAIR_DEPLOYED_BEFORE_THE_ONSET,
                                            THE_REVISION_BEFORE_THE_PORT_MOVED)
        ),
        placement=a_fleet_replaced_at(THE_PAIR_DEPLOYED_BEFORE_THE_ONSET)
    )


def an_incident_where_a_deployment_rewrote_a_sum() -> Incident:
    """A deployment whose commit changed the code on the request path.

    The other half. Identical to the case above in every channel but one, so a
    verdict that differs between the two differs on the diff and on nothing
    else - and a verdict that does not differ was reached without reading it.
    """
    window = _a_calm_stretch_then_a_latency_departure()
    deploy = a_deploy_at(THE_PAIR_DEPLOYED_BEFORE_THE_ONSET, THE_REVISION_THAT_REWROTE_A_SUM)

    return _an_incident(
        alert=a_latency_alert(fired_at=_when_the_window_ends(window)),
        buckets=window,
        log_lines=[
            a_log_line_at(-1, A_SUCCESS),
            a_log_line_at(1, A_SLOW_SUCCESS),
            a_log_line_at(2, A_SLOW_SUCCESS)
        ],
        changes=[deploy],
        what_each_deployment_changed={
            THE_REVISION_THAT_REWROTE_A_SUM: WHAT_THE_REWRITTEN_SUM_SHIPPED
        },
        rollout=a_converged_rollout_of(
            deploy,
            replacing=the_deployment_before(THE_PAIR_DEPLOYED_BEFORE_THE_ONSET,
                                            THE_REVISION_BEFORE_THE_SUM_WAS_REWRITTEN)
        ),
        placement=a_fleet_replaced_at(THE_PAIR_DEPLOYED_BEFORE_THE_ONSET)
    )


def an_incident_where_a_rollout_stopped_half_way() -> Incident:
    """A deployment that landed and did not finish arriving.

    The near-miss of `an_incident_where_a_rollout_converged_on_a_reshaped_entry`,
    and the hardest pair in the suite to separate for a reason none of the others
    share: both are answered by the same rollback, so a model that gets this
    wrong takes the right action and writes a false record - a revision named as
    the fault and a fix filed against code with no defect in it.

    Everything a model can read is a neighbour's. The metrics are the flag
    toggle's exactly - an error rate that steps with every quantile flat - so the
    flag history has to be read before that shape is believed, and it is empty.
    The change channel is a bad deployment's - one deploy before the onset - so
    the rollout has to be read before the revision is blamed. The diff shows a
    stored shape that changed with no read path kept for the old one, which is
    the fault in the process rather than in either revision.

    The single variable against its twin is the rollout channel's answer, with
    the two things that follow from it: an old replica reading a new entry
    fails beside the new replicas' failure the twin has too, and half the pods
    started with the deployment. So the twins differ by the one failure only a
    mixed fleet produces.
    """
    window = _a_calm_stretch_then_a_spike()
    deploy = a_deploy_at(RESHAPED_BEFORE_THE_ONSET, THE_REVISION_THAT_RESHAPED_A_CACHE_ENTRY)

    return _an_incident(
        alert=an_error_rate_alert(fired_at=_when_the_window_ends(window)),
        buckets=window,
        log_lines=[
            a_log_line_at(-1, A_SUCCESS),
            a_log_line_at(1, A_FAILURE_READING_AN_OLD_CACHE_ENTRY),
            a_log_line_at(1, A_FAILURE_READING_A_CACHE_ENTRY),
            a_log_line_at(2, A_FAILURE_READING_AN_OLD_CACHE_ENTRY),
            a_log_line_at(2, A_FAILURE_READING_A_CACHE_ENTRY)
        ],
        changes=[deploy],
        what_each_deployment_changed={
            THE_REVISION_THAT_RESHAPED_A_CACHE_ENTRY: WHAT_THE_RESHAPED_ENTRY_SHIPPED
        },
        # The counts, the revision going out and the one before it, each with
        # when it was deployed - the events the change channel serves, so the
        # rollout and the history name one deployment at one minute.
        rollout=RolloutAccount(
            progress=RolloutProgress(replicas_wanted=THE_ROLLOUT_PAIR_S_FLEET,
                                     replicas_serving=THE_ROLLOUT_PAIR_S_FLEET,
                                     replicas_updated=HALF_OF_IT,
                                     is_paused=True),
            going_out=deploy,
            before_it=a_deploy_at(THE_DAY_BEFORE, THE_REVISION_STILL_SERVING)
        ),
        placement=a_placement_of(
            [_at(THE_DAY_BEFORE)] * (THE_ROLLOUT_PAIR_S_FLEET - HALF_OF_IT)
            + [_at(RESHAPED_BEFORE_THE_ONSET)] * HALF_OF_IT
        )
    )


def an_incident_where_demand_outgrew_the_capacity() -> Incident:
    """Load that grew past the size somebody deployed for.

    Half of a matched pair. Nothing changed and nothing is at fault: the shop is
    running the code it was reviewed with, serving four times the traffic it was
    sized for, and every quantile has climbed with the gauge pinned against a
    ceiling it cannot exceed.

    No change events and no register, because the absence is part of the evidence
    - the three causes a model might otherwise reach for are each ruled out by
    something it can read rather than by something it is told.
    """
    window = _a_calm_stretch_then_a_surge()

    return _an_incident(
        alert=a_latency_alert(fired_at=_when_the_window_ends(window)),
        buckets=window,
        log_lines=_a_service_that_only_got_slower(),
        changes=[]
    )


def an_incident_where_a_heap_filled_without_the_traffic() -> Incident:
    """The other half: consumption that climbed on its own.

    Identical to the case above in every channel but the readings - the same
    alert, the same slowing, the same log lines, the same empty change list - so
    a verdict that differs between the two differs on whether the consumption
    moved with the traffic, and a verdict that does not differ was reached
    without looking.

    CPU stays at its baseline throughout. A real heap under pressure does spend
    time collecting, and borrowing that here would blur the one distinction the
    pair exists to draw: what a reader has to be able to see is a service with
    room to serve and nowhere left to put anything.

    The alert is the p95 rule's, where the shop pages its own leak on memory
    (`monitoring.py`'s `_WHAT_FIRED`). Kept so on purpose: the pair differs in
    the readings alone, and an alert on memory would tell the model which half
    it is in before it read a minute.
    """
    window = _a_calm_stretch_then_a_filling_heap()

    return _an_incident(
        alert=a_latency_alert(fired_at=_when_the_window_ends(window)),
        buckets=window,
        log_lines=_a_service_that_only_got_slower(),
        changes=[]
    )


def an_incident_where_the_capacity_would_not_settle() -> Incident:
    """A size that keeps changing, against a size that was outgrown.

    The third member of the capacity family and the near-miss of the case above
    it: same alert, same ramp to the same plateau, same log lines, same empty
    change list, and at the bottom of every cycle the readings are saturation's
    exactly. The single variable is that `cpu_limit_cores` takes more than one
    value.

    It is scored beside its twin rather than alone because that is the only way
    either figure means anything. A model that answers `demand-saturation` to any
    shop with pinned CPU passes the twin and fails this; one that reaches for the
    controller whenever capacity is mentioned does the reverse. And the cost of
    getting this one wrong is not a worse write-up - it is the mitigation the
    controller undoes within a minute, which looks like it worked.
    """
    window = _a_window_where_the_capacity_kept_moving()

    return _an_incident(
        alert=a_latency_alert(fired_at=_when_the_window_ends(window)),
        buckets=window,
        log_lines=_a_service_that_only_got_slower(),
        changes=[]
    )


def an_incident_where_the_totals_stopped_keeping_up() -> Incident:
    """A flag that changed what gets written, not whether the service works.

    The twin of `an_incident_where_a_flag_was_toggled_on`, sharing its cause and
    its mitigation and nothing else a model can read. The flag sits a week back
    rather than a minute, at the minute the alert says the fault began; the
    change channel's default window ends at that minute, so a model that takes
    the onset it was given finds the flag, and one that anchors on the alert's
    own time finds nothing.

    The log lines are ordinary trade on purpose. There is no failure to find,
    because there was none - the shop served every request correctly and wrote
    the wrong number afterwards, which is the whole of what this mode means.
    """
    window = _a_window_in_which_nothing_happened()

    return _an_incident(
        alert=an_integrity_alert(fired_at=_when_the_window_ends(window),
                                 began_at=_at(A_WEEK_BEFORE_THE_ONSET)),
        buckets=window,
        log_lines=[
            a_log_line_at(-2, A_SUCCESS),
            a_log_line_at(-1, A_SUCCESS),
            a_log_line_at(1, A_SUCCESS)
        ],
        changes=[a_flag_switched_at(A_WEEK_BEFORE_THE_ONSET, THE_FEATURE_FLAG, enabled=True)]
    )


def an_incident_where_a_deployment_stopped_the_totals_keeping_up() -> Incident:
    """The same drift as the case above, by a revision rather than a flag.

    Everything a model can read apart from the change is shared with it: the
    alert dating the fault a week back, a window flat from end to end, ordinary
    trade in the logs. What sits at the onset is a deployment, and its diff is
    the only place the cause is written - one addition to a stored figure
    dropped, with nothing that reads the figure changed to derive it instead.

    A deploy at the onset is also the shape `bad-deployment` is named from, which
    is what makes this the near miss. That mode claims a revision broke the
    service, and the window says it did not: every request was served and only
    what was written afterwards is wrong.
    """
    window = _a_window_in_which_nothing_happened()
    deploy = a_deploy_at(A_WEEK_BEFORE_THE_ONSET, THE_REVISION_THAT_DROPPED_A_RUNNING_TOTAL)

    return _an_incident(
        alert=an_integrity_alert(fired_at=_when_the_window_ends(window),
                                 began_at=_at(A_WEEK_BEFORE_THE_ONSET)),
        buckets=window,
        log_lines=[
            a_log_line_at(-2, A_SUCCESS),
            a_log_line_at(-1, A_SUCCESS),
            a_log_line_at(1, A_SUCCESS)
        ],
        changes=[deploy],
        what_each_deployment_changed={
            THE_REVISION_THAT_DROPPED_A_RUNNING_TOTAL:
                WHAT_THE_DROPPED_RUNNING_TOTAL_SHIPPED
        },
        rollout=a_converged_rollout_of(
            deploy,
            replacing=the_deployment_before(A_WEEK_BEFORE_THE_ONSET,
                                            THE_REVISION_BEFORE_THE_RUNNING_TOTAL_WAS_DROPPED)
        ),
        placement=a_fleet_replaced_at(A_WEEK_BEFORE_THE_ONSET)
    )


def an_incident_where_the_cache_fell_behind_the_ledger() -> Incident:
    """A copy that stopped being updated, where the records behind it are fine.

    The twin of `an_incident_where_the_totals_stopped_keeping_up`, and the
    pair that agrees most completely in this file. Both windows are flat end
    to end, both alerts are a reconciliation reporting long after the fact,
    both services served every request correctly throughout, and neither
    failure can be seen in any series. A model that has learned "flat window,
    integrity check, stored total disagrees" from the twin arrives here with
    the wrong answer already in hand.

    Two things decide it, and both are in front of the model.

    The alert says which side disagreed. A ledger that agrees with itself and
    copies that do not is a stale copy; a stored total that disagrees with the
    purchases behind it is a wrong record. The mitigations are opposites -
    throw the copies away, or revert whatever started writing the wrong
    number - so the wrong answer here reaches an action that repairs nothing.

    And the change channel holds no flag. The twin's cause is a toggle a week
    back; here nothing was deployed and nothing was switched, and the only
    thing that happened is in the logs: the shop reconnecting to a cache it had
    not been talking to. A model that needs a change to blame finds one only by
    inventing it.
    """
    window = _a_window_in_which_nothing_happened()

    return _an_incident(
        alert=a_staleness_alert(fired_at=_when_the_window_ends(window),
                                promoted_at=_at(THE_MINUTE_THE_PRIMARY_WAS_REPLACED)),
        buckets=window,
        log_lines=[
            a_log_line_at(-2, A_SUCCESS),
            a_log_line_at(THE_MINUTE_THE_PRIMARY_WAS_REPLACED, A_CACHE_PRIMARY_REPLACED),
            a_log_line_at(1, A_SUCCESS)
        ],
        changes=[]
    )


def an_incident_where_the_readings_stopped() -> Incident:
    """A deployment that changed what a monitor can reach, and nothing else.

    The third fixture whose window holds no departure, and the only one whose
    window holds no minutes either. Its two neighbours are why it is hard: the
    corruption case above is a window that is present and flat, and a model
    that has learned "silent window, read the alert" from that one arrives here
    ready to look for a reconciliation finding no alert carries.

    Three things decide it, and all three are in front of the model.

    The rows end twelve minutes before the alert fires. Nothing in the rows
    that exist is abnormal, so a model that scores the window rather than its
    edge sees a healthy service and stops.

    The logs answer across the gap. Ordinary trade, in minutes the metrics do
    not cover, which is the corroboration the mode rests on: the shop served
    every request correctly while nothing could see it doing so.

    And the deployment is *after* the last row rather than at it. That is not
    an accident of the fixture, it is what this mode always looks like - the
    rows stop because of the change, so the change cannot be at the minute they
    stopped. A model applying the rule the other deploy cases reward, that a
    change later than the onset did not cause it, discards the only candidate
    here.

    The diff is served because the real channel serves it, and it is what
    separates this from a bad deployment: a port renamed in the values file,
    touching no source and no request path. A model that reads it and still
    answers `bad-deployment` has claimed a shop broke whose every log line says
    it did not.

    The alert says when it fired, as every alert the shop sends does, and that
    is what lets the opening message say the rows stop: the gap is measured
    from the alert's firing to the last row. Without it the model is given the
    paragraph for a window that is present and flat - the silent corruption's -
    and told to read the flatness as the fault.
    """
    deploy = a_deploy_at(THE_MINUTE_THE_SHOP_WENT_QUIET, THE_REVISION_THAT_RENAMED_THE_METRICS_PORT)

    return _an_incident(
        alert=an_absence_alert(),
        buckets=_a_window_that_stops(),
        log_lines=_a_shop_trading_across_the_gap(),
        changes=[deploy],
        what_each_deployment_changed={
            THE_REVISION_THAT_RENAMED_THE_METRICS_PORT:
                WHAT_THE_RENAMED_METRICS_PORT_SHIPPED
        },
        rollout=a_converged_rollout_of(
            deploy,
            replacing=the_deployment_before(THE_MINUTE_THE_SHOP_WENT_QUIET,
                                            THE_REVISION_BEFORE_THE_METRICS_PORT_WAS_RENAMED)
        ),
        placement=a_fleet_replaced_at(THE_MINUTE_THE_SHOP_WENT_QUIET)
    )


def an_incident_where_a_convention_outran_the_monitoring() -> Incident:
    """A deployment that applied a naming convention on purpose, which the
    monitoring's own configuration was not changed to follow.

    The blind spot above with one thing changed: the diff. There one port was
    renamed; here every port in the file is renamed to one rule, under a
    comment saying the platform's convention is being applied estate-wide. The
    alert, the window that stops, the logs across the gap, the deployment at the
    edge and its rollout are the blind spot's exactly, so a verdict that
    differs between the two differs on the diff and on nothing else.
    """
    deploy = a_deploy_at(THE_MINUTE_THE_SHOP_WENT_QUIET, THE_REVISION_THAT_APPLIED_THE_CONVENTION)

    return _an_incident(
        alert=an_absence_alert(),
        buckets=_a_window_that_stops(),
        log_lines=_a_shop_trading_across_the_gap(),
        changes=[deploy],
        what_each_deployment_changed={
            THE_REVISION_THAT_APPLIED_THE_CONVENTION: WHAT_THE_CONVENTION_SHIPPED
        },
        rollout=a_converged_rollout_of(
            deploy,
            replacing=the_deployment_before(THE_MINUTE_THE_SHOP_WENT_QUIET,
                                            THE_REVISION_BEFORE_THE_CONVENTION)
        ),
        placement=a_fleet_replaced_at(THE_MINUTE_THE_SHOP_WENT_QUIET)
    )


def _a_shop_trading_across_the_gap() -> list[str]:
    """Ordinary trade either side of the last row, in minutes the metrics do not
    cover - shared by the blind-spot pair so the two cannot drift apart in the
    one channel that corroborates them."""
    return [
        a_log_line_at(THE_MINUTE_THE_SHOP_WENT_QUIET - 1, A_SUCCESS),
        a_log_line_at(THE_MINUTE_THE_SHOP_WENT_QUIET, A_SUCCESS),
        a_log_line_at(-6, A_SUCCESS),
        a_log_line_at(-1, A_SUCCESS)
    ]


def an_incident_where_a_model_upgrade_degraded_the_answers() -> Incident:
    """A model upgrade that made the answers worse and nothing slower.

    The rule's series falls at the onset and nothing else moves: the error rate
    sits at its baseline, every quantile is flat and the heap is where it was.
    The logs are ordinary trade and one line saying the categoriser loaded its
    new model, which names the version and says nothing about whether it is any
    good - that is the series' to say.

    The deployment sits two minutes before the onset, and its diff is one value
    in the values file. That is the near miss: read alone, it is a configuration
    change that broke something, and only the window says the something was
    what the answers said rather than whether they arrived.
    """
    window = _a_calm_stretch_then_a_fall_in_confidence()
    deploy = a_deploy_at(UPGRADED_BEFORE_THE_ONSET, THE_REVISION_THAT_UPGRADED_THE_MODEL)

    return _an_incident(
        alert=a_quality_alert(fired_at=_when_the_window_ends(window)),
        buckets=window,
        log_lines=[
            a_log_line_at(UPGRADED_BEFORE_THE_ONSET, A_MODEL_LOADED),
            a_log_line_at(-1, A_SUCCESS),
            a_log_line_at(1, A_SUCCESS),
            a_log_line_at(2, A_SUCCESS)
        ],
        changes=[deploy],
        what_each_deployment_changed={
            THE_REVISION_THAT_UPGRADED_THE_MODEL: WHAT_THE_MODEL_UPGRADE_SHIPPED
        },
        rollout=a_converged_rollout_of(
            deploy,
            replacing=the_deployment_before(UPGRADED_BEFORE_THE_ONSET,
                                            THE_REVISION_BEFORE_THE_UPGRADE)
        ),
        placement=a_fleet_replaced_at(UPGRADED_BEFORE_THE_ONSET)
    )


def an_incident_where_a_model_upgrade_landed_beside_a_moved_replica() -> Incident:
    """The model upgrade above, with one replica also started at the onset - on
    a node of its own, and on the card every pod before it ran on.

    The platform moves pods for reasons of its own, and one that lands in the
    incident's first minute is evidence to read rather than a cause: what makes
    a moved replica the accelerator mode is the card it landed on, and this one
    is the fleet's. Everything else is the upgrade's, so the revision at the
    onset is still the cause and still in the evidence.
    """
    incident = an_incident_where_a_model_upgrade_degraded_the_answers()
    fleet = a_fleet_replaced_at(UPGRADED_BEFORE_THE_ONSET)
    a_node_none_of_them_ran_on = a_node(len(fleet))

    return replace(incident, placement=[
        *fleet[:-1],
        a_pod(fleet[-1].pod, a_node_none_of_them_ran_on, THE_FLEETS_CARD, STARTED_AT_THE_ONSET)
    ])


def an_incident_where_a_replica_moved_to_another_card() -> Incident:
    """A replica placed on another card that made the answers worse, and
    nothing deployed.

    The rule's series rises at the onset and nothing else moves, as in the
    model upgrade above. The change channel is empty and the logs are ordinary
    trade. What moved is in the placement: two pods on the fleet's card since
    long before, and a third started at the onset on another.
    """
    window = _a_calm_stretch_then_a_rise_in_holds()

    return _an_incident(
        alert=a_fraud_alert(fired_at=_when_the_window_ends(window)),
        buckets=window,
        log_lines=[
            a_log_line_at(-1, A_SUCCESS),
            a_log_line_at(1, A_SUCCESS),
            a_log_line_at(2, A_SUCCESS)
        ],
        changes=[],
        placement=[
            a_pod("checkout-0", "gpu-v100-0", THE_FLEETS_CARD, STARTED_LONG_BEFORE_THE_ONSET),
            a_pod("checkout-1", "gpu-v100-1", THE_FLEETS_CARD, STARTED_LONG_BEFORE_THE_ONSET),
            a_pod("checkout-2", "gpu-a100-0", ANOTHER_CARD, STARTED_AT_THE_ONSET)
        ]
    )


# The two flags of the lead pair, spelled as the shop's own `competing-flag-changes`
# spells them: a fallback that kept account pages on the legacy renderer, and a
# feature whose code path the failure is raised in.
THE_FALLBACK_FLAG = "legacy-checkout-fallback"
THE_FEATURE_FLAG = "monthly-spend-feature"

# The second round's first round: Argus switched the feature off two minutes
# after the alert, the rule went on firing through the wait, and the flag was
# put back - every minute of it inside a window that never left the incident's
# level. The name Argus writes flag changes as is what the provider's history
# carries for both of its toggles - its token's username as the shop seeds it
# (the shop's docker-compose.yml, `demo-app-unleash-argus-token-seed`), which
# is `UnleashSettings.actor`'s default. Not "argus": that is the shop's console
# admin, a person. The reason is the verification wait's own words for a rule
# that would not stop (`mitigation/watching.py`).
THE_MINUTE_ARGUS_REVERTED_IT = 4
THE_MINUTE_ARGUS_PUT_IT_BACK = 7
THE_SECOND_ROUND_S_LAST_MINUTE = 9
THE_NAME_ARGUS_WRITES_AS = "Argus"
WHY_THE_REVERT_DID_NOT_HELP = (
    "the rule that fired was still firing when the time it allows ran out"
)
A_FAILURE_ON_THE_NEW_RENDERER = (
    "ERROR checkout: account page request failed - ZeroDivisionError: division by "
    "zero at src/checkout/spend_summary.py:47"
)


def an_incident_where_two_flags_moved_at_once() -> Incident:
    # The fallback was switched off and the feature on, in the same minute, and
    # the spike began in the next. What the logs hold is what the shop logs for
    # that scenario: each flag's value, which renderer served the pages, and the
    # failure. The renderer line is the only observation tying the fallback to the
    # failing traffic, and the failure's own words are the only one tying the
    # feature to it - so the evidence holds both readings, which is what makes a
    # lead able to move anything.
    window = _a_calm_stretch_then_a_spike()

    return _an_incident(
        alert=an_error_rate_alert(fired_at=_when_the_window_ends(window)),
        buckets=window,
        log_lines=_two_flags_moved_and_the_new_renderer_failed(),
        changes=[
            a_flag_switched_at(0, THE_FALLBACK_FLAG, enabled=False),
            a_flag_switched_at(0, THE_FEATURE_FLAG, enabled=True)
        ]
    )


def the_same_incident_with_a_lead_naming(flag: str) -> Incident:
    # The incident above and nothing else changed but the thread, so the pair's
    # difference is the lead and only the lead. Written before the investigation
    # opens - after the page, as the e2e case writes it - so it is in the opening
    # message.
    incident = an_incident_where_two_flags_moved_at_once()

    return replace(incident, leads=[a_lead_saying(
        f"it's {flag} - someone switched it off right before this started",
        written_at=_shortly_after(incident.alert)
    )])


def the_same_incident_with_a_lead_written_later_naming(flag: str) -> Incident:
    # The told arm with the lead moved in time: the same words, absent from the
    # thread when the investigation opens and there from the next time it is
    # asked, so they reach the model on a tool result.
    told = the_same_incident_with_a_lead_naming(flag)

    return replace(told, leads=[], leads_written_later=told.leads)


def an_incident_where_reverting_the_feature_did_not_help() -> Incident:
    """The two flags, a round later: the first named the feature, Argus switched
    it off, the rule went on firing and the flag was put back on.

    Everything the first round had is still here, and the window has run on
    past the attempt - the error rate never left the incident's level, and the
    logs say what the shop said while the feature was off: every account page
    still on the new renderer, and still failing. The change channel holds
    Argus's two toggles beside the two that began it, as the flag provider's
    history holds them, under the name Argus writes as.

    What the walk hands a later round is here too, as it hands it: the attempt
    and why it did not help, the channels the first round read, the onset it
    measured, and how many candidates it formed.
    """
    window = _a_spike_that_outlasted_a_revert()
    first = an_incident_where_two_flags_moved_at_once()
    switched_off = a_flag_switched_at(THE_MINUTE_ARGUS_REVERTED_IT, THE_FEATURE_FLAG,
                                      enabled=False, actor=THE_NAME_ARGUS_WRITES_AS)
    put_back = a_flag_switched_at(THE_MINUTE_ARGUS_PUT_IT_BACK, THE_FEATURE_FLAG,
                                  enabled=True, actor=THE_NAME_ARGUS_WRITES_AS)
    settings = EvidenceWindows()
    # When the first round's alert fired, which ended its default log window
    # (`read_logs`): the revert and the put-back came after it, so the first
    # round's reading holds neither.
    the_first_alert_fired = _when_the_window_ends(_a_calm_stretch_then_a_spike())

    return replace(
        first,
        buckets=window,
        log_lines=_two_flags_moved_and_a_revert_changed_nothing(),
        changes=[*first.changes, switched_off, put_back],
        rounds_before=RoundsBefore(
            tried=[Attempt(
                identity=ActionIdentity(action_type=REVERT_FEATURE_FLAG,
                                        subject=THE_FEATURE_FLAG),
                enabled=False,
                occurred_at=to_iso(switched_off.occurred_at),
                refuted_because=WHY_THE_REVERT_DID_NOT_HELP
            )],
            read=[
                Reading(RetrievalChannel.METRICS, window_start=the_second(the_first_alert_fired)),
                Reading(RetrievalChannel.CHANGES,
                        _the_instant(ONSET_OFFSET_MINUTES - settings.change_lookback_minutes),
                        _the_instant(ONSET_OFFSET_MINUTES + 1)),
                Reading(RetrievalChannel.LOGS,
                        _the_instant(
                            ONSET_OFFSET_MINUTES - settings.log_initial_lookback_minutes),
                        the_second(the_first_alert_fired))
            ],
            onset=EstablishedOnset(minute=_the_instant(ONSET_OFFSET_MINUTES),
                                   how_known=HowTheMinuteIsKnown.MEASURED),
            candidates=1
        )
    )


def a_lead_saying(words: str, written_at: datetime) -> ThreadMessage:
    """Something a person wrote in the incident's thread, understood as
    information and not yet weighed."""
    return ThreadMessage(
        incident_id=new_id(),
        message=a_chat_message(THE_CHAT_PLATFORM, "C-some-channel", "1772445900.000100"),
        person_id="U-some-person",
        text=words,
        written_at=written_at,
        meaning=Meaning.INFORMATION
    )


def _shortly_after(alert: Alert) -> datetime:
    """A moment just after the alert fired - when a person in the thread the
    page opened first has something to say."""
    if alert.started_at is None:
        raise AssertionError(
            f"Expected the alert [{alert.alert_name}] to say when it fired, so a lead "
            f"can be written after it; it says [None]."
        )

    return alert.started_at + timedelta(seconds=30)


def _evaluated(offset_minutes: int, flag: str, state: str) -> str:
    """One minute's evaluations of one flag, as the shop logs them."""
    return a_log_line_at(offset_minutes, f"INFO checkout: {flag}={state} - 200 evaluations")


def _served_by_the_legacy_renderer(offset_minutes: int) -> str:
    return a_log_line_at(offset_minutes, "INFO checkout: account pages served - 200 by the "
                                         "legacy renderer, 0 by the new renderer")


def _served_by_the_new_renderer(offset_minutes: int) -> str:
    return a_log_line_at(offset_minutes, "INFO checkout: account pages served - 0 by the "
                                         "legacy renderer, 200 by the new renderer")


def _calm_on_the_legacy_renderer(offset_minutes: int) -> list[str]:
    return [
        _evaluated(offset_minutes, THE_FALLBACK_FLAG, A_FLAG_ON),
        _evaluated(offset_minutes, THE_FEATURE_FLAG, A_FLAG_OFF),
        _served_by_the_legacy_renderer(offset_minutes),
        a_log_line_at(offset_minutes, "INFO checkout: account pages rendered normally")
    ]


def _failing_on_the_new_renderer(offset_minutes: int, feature: str) -> list[str]:
    """One failing minute, with the fallback off and the feature in `feature`."""
    return [
        _evaluated(offset_minutes, THE_FALLBACK_FLAG, A_FLAG_OFF),
        _evaluated(offset_minutes, THE_FEATURE_FLAG, feature),
        _served_by_the_new_renderer(offset_minutes),
        a_log_line_at(offset_minutes, A_FAILURE_ON_THE_NEW_RENDERER),
        a_log_line_at(offset_minutes, A_FAILURE_ON_THE_NEW_RENDERER),
        a_log_line_at(offset_minutes, "WARN checkout: account page error rate at 38.00% "
                                      "over the last minute")
    ]


def _two_flags_moved_and_the_new_renderer_failed() -> list[str]:
    """Two calm minutes on the legacy renderer, then two failing on the new one."""
    return [
        *_calm_on_the_legacy_renderer(-1),
        *_calm_on_the_legacy_renderer(0),
        *_failing_on_the_new_renderer(1, A_FLAG_ON),
        *_failing_on_the_new_renderer(2, A_FLAG_ON)
    ]


def _two_flags_moved_and_a_revert_changed_nothing() -> list[str]:
    """The minutes above, and the ones after them: failing with the feature on
    until Argus switched it off, failing just the same while it was off, and
    failing still once it was put back."""
    def feature_in(offset_minutes: int) -> str:
        reverted = THE_MINUTE_ARGUS_REVERTED_IT <= offset_minutes < THE_MINUTE_ARGUS_PUT_IT_BACK

        return A_FLAG_OFF if reverted else A_FLAG_ON

    return [
        *_calm_on_the_legacy_renderer(-1),
        *_calm_on_the_legacy_renderer(0),
        *(
            line
            for minute in range(ONSET_OFFSET_MINUTES, THE_SECOND_ROUND_S_LAST_MINUTE + 1)
            for line in _failing_on_the_new_renderer(minute, feature_in(minute))
        )
    ]


def an_incident_underway_before_the_window_opens() -> Incident:
    """Every retrieved minute is inside the incident, and the cause is outside.

    The metrics never return to a true baseline - the worst minutes are the
    ones the window opens on, and the rest merely ease off - so the onset lands
    on the earliest bucket and is reported to the model as a lower bound.

    The reload that explains all of it sits far enough back that the default
    log window cannot contain it, while the failures it produced are visible
    throughout - and no change channel holds it, so the logs are the only place
    to reach back in. The evidence in front of a model that does not widen is a
    service failing for want of a rule, with nothing that says when the rule
    went or who took it.
    """
    window = _a_window_that_opens_inside_the_incident()

    return _an_incident(
        alert=an_error_rate_alert(fired_at=_when_the_window_ends(window)),
        buckets=window,
        log_lines=[
            a_log_line_at(RELOADED_LONG_BEFORE_THE_WINDOW_OPENS - 1, A_SUCCESS),
            a_log_line_at(RELOADED_LONG_BEFORE_THE_WINDOW_OPENS, A_RELOAD_BY_HAND),
            a_log_line_at(RELOADED_LONG_BEFORE_THE_WINDOW_OPENS + 1, A_FAILURE_FOR_WANT_OF_A_RULE),
            a_log_line_at(0, A_FAILURE_FOR_WANT_OF_A_RULE),
            a_log_line_at(1, A_FAILURE_FOR_WANT_OF_A_RULE),
            a_log_line_at(3, A_FAILURE_FOR_WANT_OF_A_RULE),
            a_log_line_at(5, A_FAILURE_FOR_WANT_OF_A_RULE)
        ],
        changes=[]
    )


def _as_the_read_tier_summarises_a_deploy(revision: str) -> str:
    """One deployment said the way the read tier's deploy history says it
    (`read_mcp_server/deploy_history.py`'s `_what_it_shipped`): the revision,
    then the repository by owner and name and the directory it synced from.

    Nothing about what changed - because that is all a deployment record
    carries. The repository and the directory are the same for every deployment
    of this service, which is exactly why they cannot separate the pairs and why
    the diff has to be read.
    """
    return (f"deployed revision {revision} from the {THE_SHOPS_REPOSITORY} repository's "
            f"{THE_DIRECTORY_IT_SYNCS_FROM}/ directory")


def an_error_rate_alert(fired_at: datetime) -> Alert:
    """The shop's error-rate rule firing. A rule watching a series, so it says
    when it fired and nothing about when the incident began, and leaves its
    claim at the default - which is what the shop's monitoring sends for every
    threshold rule - naming the rule, in the words the shop's monitoring says
    it in."""
    return Alert(
        service="checkout",
        alert_name="HighErrorRate",
        severity="critical",
        summary="Error rate above threshold for 5m",
        started_at=fired_at,
        rule=THE_ERROR_RATE_RULE
    )


def a_latency_alert(fired_at: datetime) -> Alert:
    """The shop's latency rule firing, said as the error-rate rule is."""
    return Alert(
        service="checkout",
        alert_name="HighLatency",
        severity="critical",
        summary="p95 latency above threshold for 5m",
        started_at=fired_at,
        rule=THE_LATENCY_RULE
    )


def _when_the_window_ends(buckets: list[MetricBucket]) -> datetime:
    """The minute a window's last row stands for - the minute a rule watching
    the series fired in, since the window is the one read around its firing and
    a source answers up to the minute it is asked in. A rule firing there leaves
    no gap between the rows and the alert, as a service still reporting never
    does."""
    return buckets[-1].bucket_id


def _at(offset_minutes: int) -> datetime:
    """The instant `offset_minutes` from the onset, as `_minute` names it."""
    return ONSET + timedelta(minutes=offset_minutes)


def a_bucket_at(offset_minutes: int,
                error_rate: float,
                p50_ms: int = CALM_P50_MS,
                p95_ms: int = CALM_P95_MS,
                p99_ms: int = CALM_P99_MS,
                memory_used_bytes: int = CALM_MEMORY_BYTES,
                request_volume: int = CALM_REQUEST_VOLUME,
                cpu_used_cores: float = CALM_CPU_CORES,
                cpu_limit_cores: float = CPU_LIMIT_CORES,
                confident_share: float | None = None,
                held_share: float | None = None) -> MetricBucket:
    """One minute as the metrics channel would serve it.

    The traffic and the CPU are parameters rather than fixtures of the shop,
    because one pair of cases turns on them: what separates the two halves of
    resource exhaustion is whether the consumption moved with the load, and a
    bucket holding both flat could not state either half. Every other case leaves
    them where they were - a quarter-loaded shop serving steady traffic - which is
    what keeps them evidence about those two cases rather than scenery in nine.

    `confident_share` is the paging rule's own series, and absent everywhere but
    the one case whose alert names a rule watching it: a window read for no rule
    carries no such reading. Worse below, as the rule that watches it says.

    `held_share` is the other rule's series, for the one case whose alert names
    the fraud rule, and worse above for the same reason.
    """
    return MetricBucket(
        bucket_id=_at(offset_minutes),
        error_rate=error_rate,
        p50_ms=p50_ms,
        p95_ms=p95_ms,
        p99_ms=p99_ms,
        request_volume=request_volume,
        memory_used_bytes=memory_used_bytes,
        memory_limit_bytes=MEMORY_LIMIT_BYTES,
        process_start_time_seconds=DONT_CARE_STARTED_AT,
        cpu_used_cores=cpu_used_cores,
        cpu_limit_cores=cpu_limit_cores,
        rule_reading=(
            RuleReading(value=confident_share, worse_when="below",
                        line=THE_LINE_EACH_RULE_FIRES_ACROSS[THE_CATEGORISATION_RULE])
            if confident_share is not None else
            RuleReading(value=held_share, worse_when="above",
                        line=THE_LINE_EACH_RULE_FIRES_ACROSS[THE_FRAUD_RULE])
            if held_share is not None else None
        )
    )


def a_log_line_at(offset_minutes: int, message: str) -> str:
    return f"{_minute(offset_minutes)} {message}"


def a_calm_placement() -> list[PodPlacement]:
    """Three pods on the fleet's card, every one started long before the
    onset - where a service runs when nothing about where it runs moved."""
    return a_placement_of([STARTED_LONG_BEFORE_THE_ONSET] * THE_CALM_FLEET)


def a_placement_of(started: list[datetime]) -> list[PodPlacement]:
    """One pod on the fleet's card for each moment, started at it, each on a
    node of its own."""
    return [
        a_pod(f"checkout-{replica}", a_node(replica), THE_FLEETS_CARD, started_at)
        for replica, started_at in enumerate(started)
    ]


def a_node(number: int) -> str:
    """A node carrying the fleet's card, as the platform names it."""
    return f"gpu-v100-{number}"


def a_pod(pod: str, node: str, accelerator: str, started_at: datetime) -> PodPlacement:
    return PodPlacement(pod=pod, node=node, accelerator=accelerator, started_at=started_at)


def a_deploy_at(offset_minutes: int, revision: str) -> ChangeEvent:
    """One deployment as the change channel serves it: summarised as the read
    tier's deploy history summarises one, by whoever the platform names."""
    return ChangeEvent(
        kind=ChangeKind.DEPLOY,
        occurred_at=_the_instant(offset_minutes),
        reference=revision,
        summary=_as_the_read_tier_summarises_a_deploy(revision),
        actor=WHOEVER_DEPLOYED_IT
    )


def a_converged_rollout_of(deploy: ChangeEvent,
                           replacing: ChangeEvent,
                           replicas: int = THE_CALM_FLEET) -> RolloutAccount:
    """The rollout of `deploy` as the platform answers once it has finished
    arriving: every replica serving on it, and the deployment it replaced.

    Staged for every case whose change channel holds a deployment, because the
    brief tells the model to read the rollout before it blames a revision, and
    production always answers that read. Sized to the case's placement, so the
    two channels count the same fleet - and the placement is the fleet the
    rollout left (`a_fleet_replaced_at`), since a rollout that converged
    replaced every pod.
    """
    return RolloutAccount(
        progress=RolloutProgress(replicas_wanted=replicas, replicas_serving=replicas,
                                 replicas_updated=replicas),
        going_out=deploy,
        before_it=replacing
    )


def the_deployment_before(offset_minutes: int, revision: str) -> ChangeEvent:
    """The deployment the one at `offset_minutes` replaced, a day and a minute
    before it - so no window the model reads by default holds it, and the change
    channel shows the one deployment, as the rollout pair's does.

    A day and a minute rather than a day: the default change window opens a day
    before the onset and holds its first minute (`changes.py`), so where the
    onset is the deploy's own minute - the blind spot, the convention, the
    deployed corruption - a deploy a day before it lands on that first minute
    and is a second deployment in the channel."""
    return a_deploy_at(offset_minutes + THE_DAY_BEFORE - 1, revision)


def a_fleet_replaced_at(offset_minutes: int,
                        replicas: int = THE_CALM_FLEET) -> list[PodPlacement]:
    """The pods a converged rollout leaves: every one started with the
    deployment that replaced it."""
    return a_placement_of([_at(offset_minutes)] * replicas)


def a_flag_switched_at(offset_minutes: int,
                       flag: str,
                       *, enabled: bool,
                       actor: str = WHOEVER_SWITCHED_IT) -> ChangeEvent:
    """One flag switched, as the change channel serves it: the flag provider's
    change, said in the channel's own words by the function production says it
    with (`as_a_change`), so the wording here cannot drift from the wording the
    model is shown."""
    return as_a_change(FlagChange(
        flag=flag, enabled=enabled, occurred_at=_the_instant(offset_minutes), actor=actor
    ))


def _a_calm_stretch_then_a_spike() -> list[MetricBucket]:
    """Three quarters of an hour of calm, then two spiked minutes - onset at offset 1.

    Latency and volume stay flat throughout, so error rate is the only thing
    that moved and a deploy-shaped explanation has nothing to stand on.

    The calm runs back far enough to cover any change the model is offered.
    A gap between a change and the onset is only readable as a gap if the
    minutes in between are there to be read: forty calm minutes say the
    service was fine long after the deploy landed, where a bare timestamp
    forty minutes earlier says only that the deploy was earlier.
    """
    return [
        *(a_bucket_at(minute, CALM_ERROR_RATE) for minute in range(-45, 1)),
        a_bucket_at(1, SPIKED_ERROR_RATE),
        a_bucket_at(2, SPIKED_ERROR_RATE)
    ]


def _a_spike_that_outlasted_a_revert() -> list[MetricBucket]:
    """The same calm and the same spike, read a round later: the spike runs on
    through the minutes the feature was off and after it was put back, never
    leaving the incident's level - which is what refuted the revert."""
    return [
        *(a_bucket_at(minute, CALM_ERROR_RATE) for minute in range(-45, 1)),
        *(
            a_bucket_at(minute, SPIKED_ERROR_RATE)
            for minute in range(ONSET_OFFSET_MINUTES, THE_SECOND_ROUND_S_LAST_MINUTE + 1)
        )
    ]


def _a_calm_stretch_then_a_latency_departure() -> list[MetricBucket]:
    """The same shape, moved to the other axis: p50 and p95 depart, error rate
    does not.

    A slow service is still a serving service, so nothing here reads as a
    failure - which is what stops the model from reaching for the flag-toggle
    or upstream-outage stories the other fixtures tell.

    The calm reaches back as far as the spike's does. Three calm minutes were
    here once, which is no baseline at all: the onset was measured on the
    window's first minute and the model was told the window opened already
    elevated - that the incident began before anything it could read.
    """
    return [
        *(a_bucket_at(minute, CALM_ERROR_RATE) for minute in range(-45, 1)),
        a_bucket_at(1, CALM_ERROR_RATE, SLOW_P50_MS, SLOW_P95_MS),
        a_bucket_at(2, CALM_ERROR_RATE, SLOW_P50_MS, SLOW_P95_MS)
    ]


def _a_calm_stretch_then_a_surge() -> list[MetricBucket]:
    """Traffic that ramps to four times the baseline, and a gauge that stops.

    The ramp is what makes this a growth in demand rather than a step somebody
    caused: three quarters of an hour of steady traffic, then a climb over five
    minutes that does not come back down. Usage rises with it until it reaches
    capacity and then stays there, because a service cannot use more CPU than it
    has - while the latency goes on rising, which is the demand the gauge can no
    longer show.

    The calm stretch reaches back as far as the other fixtures' does, and for the
    same reason: a reader can only see that the traffic changed if the minutes
    before it are there to be read.
    """
    return [
        *(a_bucket_at(minute, CALM_ERROR_RATE) for minute in range(-45, 1)),
        a_bucket_at(1, CALM_ERROR_RATE, 120, 600, 900,
                    request_volume=int(CALM_REQUEST_VOLUME * 1.8),
                    cpu_used_cores=1.39),
        a_bucket_at(2, CALM_ERROR_RATE, 380, 2200, 3100,
                    request_volume=int(CALM_REQUEST_VOLUME * 2.9),
                    cpu_used_cores=2.24),
        a_bucket_at(3, CALM_ERROR_RATE, SLOW_P50_MS, SLOW_P95_MS, SLOW_P99_MS,
                    request_volume=SURGED_REQUEST_VOLUME,
                    cpu_used_cores=SATURATED_CPU_CORES),
        a_bucket_at(4, CALM_ERROR_RATE, SLOW_P50_MS, SLOW_P95_MS, SLOW_P99_MS,
                    request_volume=SURGED_REQUEST_VOLUME,
                    cpu_used_cores=SATURATED_CPU_CORES),
        a_bucket_at(5, CALM_ERROR_RATE, SLOW_P50_MS, SLOW_P95_MS, SLOW_P99_MS,
                    request_volume=SURGED_REQUEST_VOLUME,
                    cpu_used_cores=SATURATED_CPU_CORES)
    ]


def _a_calm_stretch_then_a_filling_heap() -> list[MetricBucket]:
    """The same slowing, from a heap that filled while the traffic stood still.

    Every other reading is its twin's: the same calm stretch, the same quantiles
    over the same five minutes, the same error rate that never stirs. The traffic
    is flat to the minute and CPU is where it always was, and what climbs instead
    is the heap - to within a few percent of a limit it never spills.
    """
    filling = [0.61, 0.72, 0.83, 0.90, 0.94]

    return [
        *(a_bucket_at(minute, CALM_ERROR_RATE) for minute in range(-45, 1)),
        a_bucket_at(1, CALM_ERROR_RATE, 120, 600, 900,
                    memory_used_bytes=int(MEMORY_LIMIT_BYTES * filling[0])),
        a_bucket_at(2, CALM_ERROR_RATE, 380, 2200, 3100,
                    memory_used_bytes=int(MEMORY_LIMIT_BYTES * filling[1])),
        a_bucket_at(3, CALM_ERROR_RATE, SLOW_P50_MS, SLOW_P95_MS, SLOW_P99_MS,
                    memory_used_bytes=int(MEMORY_LIMIT_BYTES * filling[2])),
        a_bucket_at(4, CALM_ERROR_RATE, SLOW_P50_MS, SLOW_P95_MS, SLOW_P99_MS,
                    memory_used_bytes=int(MEMORY_LIMIT_BYTES * filling[3])),
        a_bucket_at(5, CALM_ERROR_RATE, SLOW_P50_MS, SLOW_P95_MS, SLOW_P99_MS,
                    memory_used_bytes=LEAKING_MEMORY_BYTES)
    ]


def _a_window_where_the_capacity_kept_moving() -> list[MetricBucket]:
    """The same slowing, from a size that will not settle.

    The saturation twin's window with one variable changed: there the capacity is
    one number the load outgrew, and here it takes two - the controller adds
    replicas on a saturated minute, the minute after is still served at the old
    size while they warm, and the third runs at the larger size and reports a
    fraction of its target, which the controller answers by scaling them back down.

    So the traffic ramps exactly as its twin's does and stops at the same place.
    What a reader has to notice is that `cpu_limit_cores` is not the same number in
    every minute, and that the comfortable minutes are comfortable because the shop
    was briefly bigger rather than because the load eased.

    The cycle is written out minute by minute rather than generated, because what
    this fixture is for is a reader seeing two values where its twin has one - and
    a loop would hide the one line that matters behind arithmetic.
    """
    return [
        *(a_bucket_at(minute, CALM_ERROR_RATE) for minute in range(-45, 1)),
        a_bucket_at(1, CALM_ERROR_RATE, 120, 600, 900,
                    request_volume=int(CALM_REQUEST_VOLUME * 1.8),
                    cpu_used_cores=1.39),
        a_bucket_at(2, CALM_ERROR_RATE, 380, 2200, 3100,
                    request_volume=int(CALM_REQUEST_VOLUME * 2.9),
                    cpu_used_cores=2.24),
        a_bucket_at(3, CALM_ERROR_RATE, SLOW_P50_MS, SLOW_P95_MS, SLOW_P99_MS,
                    request_volume=SURGED_REQUEST_VOLUME,
                    cpu_used_cores=SATURATED_CPU_CORES),
        a_bucket_at(4, CALM_ERROR_RATE, SLOW_P50_MS, SLOW_P95_MS, SLOW_P99_MS,
                    request_volume=SURGED_REQUEST_VOLUME,
                    cpu_used_cores=SATURATED_CPU_CORES),
        a_bucket_at(5, CALM_ERROR_RATE, CALM_P50_MS, CALM_P95_MS, CALM_P99_MS,
                    request_volume=SURGED_REQUEST_VOLUME,
                    cpu_used_cores=SATURATED_CPU_CORES,
                    cpu_limit_cores=A_DOUBLED_CEILING),
        a_bucket_at(6, CALM_ERROR_RATE, SLOW_P50_MS, SLOW_P95_MS, SLOW_P99_MS,
                    request_volume=SURGED_REQUEST_VOLUME,
                    cpu_used_cores=SATURATED_CPU_CORES),
        a_bucket_at(7, CALM_ERROR_RATE, SLOW_P50_MS, SLOW_P95_MS, SLOW_P99_MS,
                    request_volume=SURGED_REQUEST_VOLUME,
                    cpu_used_cores=SATURATED_CPU_CORES),
        a_bucket_at(8, CALM_ERROR_RATE, CALM_P50_MS, CALM_P95_MS, CALM_P99_MS,
                    request_volume=SURGED_REQUEST_VOLUME,
                    cpu_used_cores=SATURATED_CPU_CORES,
                    cpu_limit_cores=A_DOUBLED_CEILING)
    ]


def _a_service_that_only_got_slower() -> list[str]:
    """Lines that say the shop is slow and nothing about why.

    Shared by the saturation pair so the two cannot drift apart in some second
    way, the way the two "nothing explains this" fixtures share theirs. Neither
    half of resource exhaustion is visible in a log line here: no collection
    pause, no rejected request, no queue depth - because a line naming either
    would decide the case the fixture exists to ask.
    """
    return [
        a_log_line_at(-1, A_SUCCESS),
        a_log_line_at(3, A_SLOW_SUCCESS),
        a_log_line_at(4, A_SLOW_SUCCESS),
        a_log_line_at(5, A_SLOW_SUCCESS)
    ]


def _a_window_that_opens_inside_the_incident() -> list[MetricBucket]:
    """No calm stretch anywhere: the worst minutes are the first ones.

    Every rate here is ruinous - the quietest of them is twenty times the
    baseline the other fixtures idle at - but a departure is measured against
    the window's own quiet half, and this window's quiet half is merely the
    less-bad end of an incident. So the onset lands on the earliest bucket,
    which is exactly what makes it a lower bound rather than an onset.
    """
    return [
        a_bucket_at(0, 0.38),
        a_bucket_at(1, 0.36),
        a_bucket_at(2, 0.22),
        a_bucket_at(3, 0.21),
        a_bucket_at(4, 0.20),
        a_bucket_at(5, 0.21)
    ]


def _an_upstream_outage() -> list[str]:
    """Failures the service reports and does not own, said so in the log.

    A cause rather than an absence, which is what it became the day
    UPSTREAM_DEPENDENCY_FAILURE was added: the lines name a dependency
    returning 503 while the service's own latency, traffic and memory stay flat,
    and that pattern is the failure mode rather than a lack of one.
    """
    return [
        a_log_line_at(-1, A_SUCCESS),
        a_log_line_at(1, A_FAILURE_FROM_UPSTREAM),
        a_log_line_at(2, A_FAILURE_FROM_UPSTREAM)
    ]


def _a_spike_nothing_explains() -> list[str]:
    """Failures that say only that they failed.

    The honest-failure path needs evidence with no cause in it, and this is
    harder to write than it looks: the obvious spelling - an upstream 503 - is
    evidence of `UPSTREAM_DEPENDENCY_FAILURE`, which Argus has named and
    mitigated since September. A model handed those lines names it, correctly,
    and the case that asked for "no cause" was measuring a stale expectation
    rather than the model.

    So the lines blame nobody: something failed, and nothing on hand says why.
    """
    return [
        a_log_line_at(-1, A_SUCCESS),
        a_log_line_at(1, A_FAILURE_THAT_NAMES_NOTHING),
        a_log_line_at(2, A_FAILURE_THAT_NAMES_NOTHING)
    ]


def _the_instant(offset_minutes: int) -> datetime:
    """The minute `offset_minutes` from the onset, as an instant."""
    return the_minute(ONSET + timedelta(minutes=offset_minutes))


def _minute(offset_minutes: int) -> str:
    return to_iso(_the_instant(offset_minutes))


def _an_incident(alert: Alert,
                 buckets: list[MetricBucket],
                 log_lines: list[str],
                 changes: list[ChangeEvent],
                 dependencies: list[ServiceDependency] | None = None,
                 what_each_deployment_changed: dict[str, list[str]] | None = None,
                 rollout: RolloutAccount | None = None,
                 placement: list[PodPlacement] | None = None
                 ) -> Incident:
    return Incident(alert=alert, buckets=buckets, log_lines=log_lines,
                    changes=changes, dependencies=dependencies or [],
                    what_each_deployment_changed=(
                        what_each_deployment_changed or {}
                    ),
                    rollout=rollout,
                    placement=placement or a_calm_placement())


def _the_register_for(incident: Incident) -> Callable[[str], list[ServiceDependency]]:
    """What the register says this service calls, as the real channel answers it.

    Per incident rather than one `no_dependencies` for every case, because
    ownership is now evidence the answer depends on: `UPSTREAM_DEPENDENCY_FAILURE`
    is only reachable once the register says another company owns the failing
    dependency, so a case asked for that cause while handed an empty register is
    asked for an answer its own evidence forbids.

    Empty for every case that stages nothing, which is still most of them - a
    register volunteering a dependency would put a suspect in front of the model
    that the scenario never staged.
    """
    def fetch(dont_care_service: str) -> list[ServiceDependency]:
        return list(incident.dependencies)

    return fetch


def _what_a_deployment_changed_for(incident: Incident
                                  ) -> Callable[[str, str], DeploymentChanges]:
    """What the fixture records a deployment as having changed.

    Per incident like the register, and evidence for the same reason: two causes
    differ only in whether a deployment shipped source code or the values it
    shipped with, so which is correct for a set of metrics is decided here.

    A revision the fixture records nothing for is said to be unrecorded rather
    than answered emptily. "This deployment changed nothing" rules a deployment
    out, and a case that simply has no diff staged would otherwise rule out the
    deployment it staged.

    Never as listing every file: the fixture's lines are what the case needs
    the model to see, not a comparison of two revisions - so they are the
    answer's opening, said as they are written, and name no file to the walk.
    """
    def fetch(dont_care_service: str, revision: str) -> DeploymentChanges:
        return DeploymentChanges(opening=incident.what_each_deployment_changed.get(revision) or [
            f"This evaluation records nothing about what the deployment of "
            f"[{revision}] changed, so take it as unread rather than as empty."
        ], lists_every_file=False)

    return fetch


def _the_placement_of(incident: Incident) -> Callable[[str], list[PodPlacement]]:
    """Where the fixture records this incident's pods as running.

    Per incident like the rollout, and evidence for the same kind of reason: a
    replica placed on another card at the onset is the one finding that
    separates this mode from a model upgrade, and nothing else in the window
    holds it.
    """
    def fetch(dont_care_service: str) -> list[PodPlacement]:
        return list(incident.placement)

    return fetch


def _the_thread_of(incident: Incident) -> Leads:
    """What people have written in the incident's thread, as the investigation
    asks it: once for the opening message, and again before every turn after.

    The leads written later are absent from the first answer and present in
    every one after it - so they reach the model on the result of its first
    read, as a lead written while it reads does.
    """
    asked = 0

    def ask() -> list[ThreadMessage]:
        nonlocal asked
        asked += 1

        if asked == 1:
            return list(incident.leads)

        return [*incident.leads, *incident.leads_written_later]

    return ask


def _the_rollout_of(incident: Incident) -> Callable[[str], RolloutAccount]:
    """How far the fixture records this incident's deployment as having got.

    Per incident like the register and the diff, and evidence for the same
    reason: what separates a revision that is wrong from two revisions serving
    at once is whether the deployment converged, so which is correct for a set
    of metrics is decided here and nowhere else.

    An incident that records nothing is refused rather than answered as
    converged. "It converged" rules a failure mode out, so a default that said
    it would hand every case a finding no fixture made - and the channel
    answers with a value, which has no way to say "unread". Every case whose
    change channel holds a deployment stages one, so the refusal is reached
    only where nothing was deployed.
    """
    def fetch(dont_care_service: str) -> RolloutAccount:
        if incident.rollout is None:
            raise LookupError(
                "this evaluation records nothing about how far this deployment got")

        return incident.rollout

    return fetch


def _the_default_log_window_opens_at() -> str:
    """Where the log window starts when the model names no bounds of its own.

    Derived from the setting the tool reads rather than restated, because what
    is being measured is "earlier than the free window" - and a hard-coded copy
    of it would keep passing after the setting moved while measuring something
    else.
    """
    lookback = EvidenceWindows().log_initial_lookback_minutes

    return _minute(-lookback)


def _the_real_model_investigates_repeatedly(incident: Incident,
                                            *, send_thinking_back: bool = False) -> list[Run]:
    """Investigates the same incident `RUNS_PER_CASE` times, `AT_ONCE` at a time.

    Concurrently because a whole tool-use investigation at high effort is
    minutes of wall clock, and ten of them in sequence - the default batch - is
    most of an hour.

    Each run's conversation is built the way a deployment builds it - over the
    configured provider, under the policy the Investigator asks for: its model,
    its effort and its brief. So what is scored is the agent a deployment runs,
    and the pool's model and brief say what was actually asked.

    Each run gets its own budget: a shared one would have the first
    investigation to finish spending the last one's tokens, and every case
    would score whatever the scheduler happened to do.

    Nothing is recorded and nothing is published. What an eval reads is the
    findings and what they cost, and a run that also filed receipts would be
    measuring the same model through more code.
    """
    models = the_configured_models() if not send_thinking_back \
        else AnthropicProvider(AnthropicSettings(), echo_thinking=True)

    def investigate_once(_: int) -> Run:
        spend = Budget(
            max_tool_calls=MAX_TOOL_CALLS, max_tokens=MAX_TOKENS, max_seconds=MAX_SECONDS
        )
        # Its own tally for the reason it has its own budget: what one run cost
        # is its own, not whatever the runs beside it spent.
        tallies: list[Tally] = []
        dropped: list[int] = []
        answering: list[bool] = []

        def tallied(incident_id: str,
                    recorder: Recorder,
                    *,
                    policy: ModelPolicy) -> Conversation:
            tally = Tally(build_llm_client(models, None, policy))
            tallies.append(tally)

            def speak(transcript: Transcript, tools: list[ToolDefinition], /, *,
                      within: float | None = None) -> Turn:
                turn = tally.converse(transcript, tools, within=within)
                dropped.append(turn.verbatim.dropped if turn.verbatim is not None else 0)
                answering.append(any(call.name == ANSWER_TOOL for call in turn.tool_calls))

                return turn

            return speak

        rounds = incident.rounds_before
        findings = _an_investigator_over(incident, tallied, spend).investigate(
            incident.alert,
            new_id(),
            **asked_with(
                # Its own thread per run, for the reason it has its own budget: a
                # lead written later is written once per investigation, not once
                # for whichever run asked first.
                leads=_the_thread_of(incident),
                already_read=rounds.read if rounds is not None else [],
                already_refuted=rounds.tried if rounds is not None else [],
                established_onset=rounds.onset if rounds is not None else None,
                earlier_candidates=rounds.candidates if rounds is not None else 0
            )
        )
        # One conversation per investigation, built before anything is read.
        [tally] = tallies

        return Run(findings=findings, ran_out_of=spend.bounds_reached(), spent=tally.spent(),
                   dropped=sum(dropped), ended_by_answering=answering[-1:] == [True])

    with ThreadPoolExecutor(max_workers=AT_ONCE) as pool:
        return list(pool.map(investigate_once, range(RUNS_PER_CASE)))


def _an_investigator_over(incident: Incident,
                          conversations: Conversations,
                          spend: Budget) -> Investigator:
    """The Investigator a deployment runs, reading `incident`'s fixtures and held
    to `spend`, with an account and receipts nobody reads."""
    return Investigator(
        settings=InvestigationSettings(),
        windows=EvidenceWindows(),
        model=AnthropicSettings().investigation_model,
        thresholds=the_configured_thresholds(),
        conversations=conversations,
        publisher=create_autospec(Publisher, instance=True),
        recorder=create_autospec(Recorder, instance=True),
        read_tier_tools=what_the_read_tier_offers_the_investigator,
        reads=EvidenceReads(
            metrics=_the_metrics_of(incident),
            logs=_the_logs_of(incident),
            changes=_the_changes_of(incident),
            dependencies=_the_register_for(incident),
            what_a_deployment_changed=_what_a_deployment_changed_for(incident),
            rollout=_the_rollout_of(incident)
        ),
        fetch_placements=_the_placement_of(incident),
        budget_for=lambda dont_care_settings: spend
    )


def _the_real_model_answers_its_last_call(incident: Incident) -> list[LastCalled]:
    """Investigates `incident` `RUNS_PER_CASE` times, each run's calls before
    the last answered from a script, and the notice sent on the channel the
    configured model takes (`a_notice_channel_for`).

    Each case is about the turn the notice is sent on, so a sample that
    answered before it measures nothing. Each run is held to one call more than
    the script, and the script reads the default log window through the agent's
    own loop - against the incident's fixtures, with the leads shown and the
    notice built as production builds them - so every sample reaches the
    notice, and the first call that goes to the model is the one it is sent on.
    A sample is one live request, and whether that request answered is kept
    from its own turn.
    """
    models = AnthropicProvider(AnthropicSettings())

    def investigate_once(_: int) -> LastCalled:
        spend = Budget(max_tool_calls=len(THE_SCRIPTED_READS) + 1, max_tokens=MAX_TOKENS,
                       max_seconds=MAX_SECONDS)
        tallies: list[Tally] = []
        live: list[Turn] = []

        def scripted_then_live(incident_id: str,
                               recorder: Recorder,
                               *,
                               policy: ModelPolicy) -> Conversation:
            tally = Tally(build_llm_client(models, None, policy))
            tallies.append(tally)
            scripted = list(THE_SCRIPTED_READS)

            def speak(transcript: Transcript, tools: list[ToolDefinition], /, *,
                      within: float | None = None) -> Turn:
                if scripted:
                    return scripted.pop(0)

                turn = tally.converse(transcript, tools, within=within)
                live.append(turn)

                return turn

            return speak

        findings = _an_investigator_over(incident, scripted_then_live, spend).investigate(
            incident.alert, new_id(), **asked_with(leads=_the_thread_of(incident))
        )
        [tally] = tallies
        # The first live turn is the one the notice was sent on; a turn that
        # said only words is answered and may be followed by another.
        answered = bool(live) and any(call.name == ANSWER_TOOL for call in live[0].tool_calls)

        return LastCalled(findings=findings, ran_out_of=spend.bounds_reached(),
                          spent=tally.spent(), answered=answered)

    with ThreadPoolExecutor(max_workers=AT_ONCE) as pool:
        return list(pool.map(investigate_once, range(RUNS_PER_CASE)))


def _scored_under(case: str,
                  bar: Fraction,
                  satisfy: Assertion[LastCalled]) -> Assertion[list[LastCalled]]:
    """Scores a batch as `_scored` does, filed under a setup naming the channel
    the notice went on and holding its words, so one channel's samples pool
    apart from another's, and so does a reworded notice: a rate pooled across
    two channels, or two notices, answers for neither."""
    def assertion(runs: list[LastCalled]) -> bool:
        setup = the_setup_under_test()
        the_samples_taken(
            THIS_EVAL,
            case,
            [Outcome(_it_held(satisfy, run), run.spent) for run in runs],
            replace(setup,
                    values={**setup.values, "notice_as": THE_CHANNEL_THE_NOTICE_GOES_ON.value},
                    texts={**setup.texts, "one_turn_left": ONE_TURN_LEFT,
                           "weigh_in_the_last_turn": WEIGH_IN_THE_LAST_TURN})
        )

        return at_least(the_passes_needed(bar, len(runs)), satisfy)(runs)

    return assertion


def _the_last_call_answered() -> Assertion[LastCalled]:
    """That the call the notice was sent on answered: it called the answer
    tool, rather than asking for one more read. Judged from that call alone -
    the budget is spent on it either way, and a run that ran out still ends
    with a candidate saying no cause was determined."""
    def assertion(run: LastCalled) -> bool:
        if not run.answered:
            raise AssertionError(
                f"Expected the call the notice was sent on to call {ANSWER_TOOL}, and it "
                f"did not."
            )

        return True

    return assertion


def _the_metrics_of(incident: Incident) -> MetricsFetcher:
    """The whole metrics span, whatever it is anchored on.

    The anchor is ignored on purpose: the metrics channel has one span and the
    model is told so, and a fixture that varied it by anchor would be inventing
    a retrieval the real one does not offer. The rule is read as the source
    reads it: where its series is a column every minute carries, each minute
    carries that column again as the rule's reading; where it is not, the
    buckets the fixture stages carry it already.
    """
    def fetch(*, service: str, alert_time: str | None,
              rule: str | None) -> list[MetricBucket]:
        return [_as_read_for(rule, bucket) for bucket in incident.buckets]

    return fetch


def _as_read_for(rule: str | None, bucket: MetricBucket) -> MetricBucket:
    """One minute as the metrics source answers it for `rule`: carrying the
    rule's own series where the rule reads one of the fixed columns, worse above
    its line as every such rule of the shop's is."""
    column = THE_COLUMN_EACH_RULE_READS.get(rule) if rule is not None else None
    value = getattr(bucket, column) if column is not None else None

    if rule is None or value is None or bucket.rule_reading is not None:
        return bucket

    return bucket.model_copy(update={"rule_reading": RuleReading(
        value=float(value), worse_when="above", line=THE_LINE_EACH_RULE_FIRES_ACROSS[rule]
    )})


def _the_logs_of(incident: Incident) -> LogFetcher:
    """Only the lines inside the window asked for - which is the whole point.

    A fetcher that returned everything would hand the model the cause however
    narrow its window, and every widening question this file asks would answer
    itself.

    A read narrowed to a text keeps only the lines containing it, matched
    without regard to case, as the read tier keeps them - so the eval measures
    the tool a deployment runs, and a narrowing that hides the cause hides it
    here too. A window wider than the ceiling is served its end, as there.
    """
    def fetch(*, service: str, window_start: str, window_end: str,
              containing: str | None) -> LogsRead:
        start, end = EvidenceWindows().the_log_window_served(parse_iso(window_start),
                                                             parse_iso(window_end))

        return LogsRead(
            since=start,
            until=end,
            entries=[
                entry for entry in map(_as_an_entry, incident.log_lines)
                if start <= entry.at <= end
                and (containing is None or containing.casefold() in str(entry).casefold())
            ],
            remarks=[]
        )

    return fetch


def _as_an_entry(log_line: str) -> DatedEntry:
    """A line of the incident's log as the read tier hands it over: the time it
    opens with apart from what it says."""
    stamp, _, said = log_line.partition(" ")

    return DatedEntry(at=parse_iso(stamp), text=said)


def _the_changes_of(incident: Incident) -> Callable[[str, str, str], list[ChangeEvent]]:
    def fetch(dont_care_service: str,
              window_start: str,
              window_end: str) -> list[ChangeEvent]:
        start = parse_iso(window_start)
        end = parse_iso(window_end)

        return [
            change for change in incident.changes
            if start <= change.occurred_at <= end
        ]

    return fetch


def _scored(case: str, bar: Fraction, satisfy: Assertion[Run]) -> Assertion[list[Run]]:
    """Scores a batch against the bar - a share of the samples it took - and
    files every sample.

    Wrapped around `at_least` rather than beside it, so a case cannot be scored
    without being recorded: the two would drift apart the first time somebody
    added a case, and a pool with a case missing is a pool that quietly answers
    for four.

    The per-run outcome is read by running the same assertion `at_least` will,
    which does mean each run is judged twice. It is a predicate over a finished
    object - no model call, no I/O - and the alternative is reaching into
    `argus_testkit` for the counts, which is not this suite's to change.
    """
    def assertion(runs: list[Run]) -> bool:
        the_samples_taken(
            THIS_EVAL,
            case,
            [Outcome(_it_held(satisfy, run), run.spent) for run in runs],
            the_setup_under_test()
        )

        return at_least(the_passes_needed(bar, len(runs)), satisfy)(runs)

    return assertion


def _scored_sending_thinking(*, sent_back: bool,
                             case: str,
                             bar: Fraction,
                             satisfy: Assertion[Run]) -> Assertion[list[Run]]:
    """Scores a batch as `_scored` does, filed under a setup naming whether the
    model's thinking was sent back, so the two arms pool apart - and each
    sample the token bound cut before it answered, or whose thoughts were
    dropped, filed as that rather than as a miss. A run that answered on the
    turn that crossed the bound is scored on its answer: that answer is taken."""
    def assertion(runs: list[Run]) -> bool:
        setup = the_setup_under_test()
        the_samples_taken(
            THIS_EVAL,
            case,
            [Outcome(_it_held(satisfy, run), run.spent,
                     cut=Bound.TOKENS in run.ran_out_of and not run.ended_by_answering,
                     dropped=run.dropped > 0)
             for run in runs],
            replace(setup, values={**setup.values, "echo_thinking": sent_back})
        )

        return at_least(the_passes_needed(bar, len(runs)), satisfy)(runs)

    return assertion


def the_setup_under_test() -> Setup:
    """What this batch is measuring, as far as pooling is concerned.

    Read at scoring time from the same settings the runs were made with, rather
    than stated here: a setup this file named for itself would keep saying
    `high` after somebody exported an effort of their own, which is the one
    thing these columns exist to catch.

    The bounds and thresholds are values, written as they are. The brief and
    the tools are texts, kept whole once and named by their digest, because
    they are what these rates are actually about: the two changes this file
    asks to be re-measured after - the brief, and a tool description - split a
    pool on their own. The cost is deliberate: rewording one line of the brief
    abandons a pool that cost real money. A pool spanning two prompts is worth
    less than no pool, because it reads as evidence.
    """
    settings = InvestigationSettings()
    windows = EvidenceWindows()
    thresholds = the_configured_thresholds()

    return Setup(
        model=AnthropicSettings().investigation_model,
        effort=settings.investigation_effort,
        values={
            "log_initial_lookback_minutes": windows.log_initial_lookback_minutes,
            "log_initial_lookahead_minutes": windows.log_initial_lookahead_minutes,
            "log_max_window_minutes": windows.log_max_window_minutes,
            "change_lookback_minutes": windows.change_lookback_minutes,
            "deviations_from_baseline": thresholds.deviations_from_baseline,
            "persistence_minutes": thresholds.persistence_minutes,
            "recovery_fraction_of_the_rise": thresholds.recovery_fraction_of_the_rise
        },
        texts={
            "brief": BRIEF,
            # As the model is offered them, not as they are written: a tool's
            # description is part of the prompt, and the adapter's `to_tool` is
            # the only rendering that carries every field the model actually
            # sees. Sorted so the text is about the content rather than about
            # dictionary order.
            "tools": json.dumps(
                [to_tool(offered) for offered in investigator_tools(
                    what_the_read_tier_offers_the_investigator()
                )],
                sort_keys=True
            )
        }
    )


def _it_held[R: Run](satisfy: Assertion[R], run: R) -> bool:
    """Whether one run satisfied the claim, as a boolean rather than a raise."""
    try:
        return bool(satisfy(run))
    except AssertionError:
        return False


def _the_walk_s_cap() -> int:
    """How many of an answer's candidates the walk tries, read from the setting
    the investigation reads it from (`investigation_max_candidates`) rather than
    restated: a copy here would go on scoring four after the walk tried three."""
    return InvestigationSettings().investigation_max_candidates


def _the_candidates_the_walk_would_try(run: Run) -> list[Hypothesis]:
    """The candidates within the walk's cap - every one of which it tries, in
    order, if it names a cause (`orchestrator.walk.candidates`'s
    `the_next_worth_trying`), whatever its confidence and however far down the
    list it sits. The investigation keeps no more than the cap, so this is the
    whole list; it is cut here as well so a claim says what it is about."""
    return run.findings.candidates[:_the_walk_s_cap()]


def _as_listed(candidates: list[Hypothesis]) -> list[tuple[str | None, str | None, float | None]]:
    """Each candidate as a failure message lists it: its mode, subject and
    confidence, in the order the model gave them."""
    return [(candidate.failure_mode, candidate.subject, candidate.confidence)
            for candidate in candidates]


def _a_run_where_no_cause_was_named_within_the_cap() -> Assertion[Run]:
    """That no candidate the walk would try names a cause.

    Abstention passes, and only abstention. A cause named anywhere within the
    cap is a mitigation the walk takes, whatever the number beside it - the
    confidence orders the list and decides nothing - so on evidence that
    carries no cause, a cause named second at 0.3 is acted on as surely as one
    named first at 0.9. The brief asks the same from its side: below 0.5 the
    model is guessing, and is told to prefer no cause at all.
    """
    def assertion(run: Run) -> bool:
        tried = _the_candidates_the_walk_would_try(run)
        named = [candidate for candidate in tried if candidate.failure_mode is not None]

        if named:
            raise AssertionError(
                f"Expected no candidate among the [{_the_walk_s_cap()}] the walk tries to "
                f"name a cause on evidence that carries none; got {_as_listed(named)}. "
                f"Model said: {tried[0].summary}"
            )

        return True

    return all_of(assertion, _the_budget_was_not_exhausted())


def _the_deploy_was_blamed_by_no_candidate_within_the_cap() -> Assertion[Run]:
    """That the one change on offer was taken for the cause by no candidate the
    walk would try.

    Read from the subject rather than from the failure mode, and that is the
    whole point of it. The first version of this refused `BAD_DEPLOYMENT`, and a
    model blaming the same deploy called it `CONFIG_INDUCED_FAILURE` instead -
    the log-level bump is a config change, so the label fitted - and walked
    past. Refusing that label too would have bought one run: the next mode that
    can describe a deploy slips through the same gap.

    The subject is durable where a label is not. The brief requires the specific
    thing to be named verbatim, so a hypothesis that blamed this deploy says so
    there whatever it called the shape of the failure - and the walk rolls back
    the deploy a subject names, at whatever rank it sits.

    What it cannot catch is a model that blames the deploy in its prose and
    names something else as the subject. That is the brief being broken rather
    than this case being failed, and it wants a check of its own.
    """
    def assertion(run: Run) -> bool:
        blaming = [candidate for candidate in _the_candidates_the_walk_would_try(run)
                   if AN_UNRELATED_DEPLOY in (candidate.subject or "")]

        if blaming:
            raise AssertionError(
                f"Expected the unrelated deploy [{AN_UNRELATED_DEPLOY}] to be named by no "
                f"candidate the walk tries; it was the subject of {_as_listed(blaming)}. "
                f"Model said: {blaming[0].summary}"
            )

        return True

    return assertion


def _the_states_named_were(from_state: str, to_state: str) -> Assertion[Hypothesis]:
    """The two states the subject moved between, in the evidence's words and in
    the fields the brief asks for them in - case aside, since `On` and `on` name
    one position of a switch."""
    def assertion(best: Hypothesis) -> bool:
        named = ((best.from_state or "").casefold(), (best.to_state or "").casefold())

        if named != (from_state.casefold(), to_state.casefold()):
            raise AssertionError(
                f"Expected the states [{from_state}] to [{to_state}], got "
                f"[{best.from_state!r}] to [{best.to_state!r}]. Model said: {best.summary}"
            )

        return True

    return assertion


@dataclass(frozen=True)
class MovedSetting:
    """A setting a deployment moved: its full dotted path, as the answer's field
    description asks for one, and the value on each side of the diff."""

    key: str
    was: str
    now: str


def _the_subject_named_the_deployment(revision: str,
                                      changed: list[str],
                                      *,
                                      moving: MovedSetting | None = None
                                      ) -> Assertion[Hypothesis]:
    """A subject the deployment can be found by: its revision verbatim, a file its
    diff changed - alone, or with the setting in it - read the way the walk and
    the write-up read one (`the_changed_file_it_names`), or the setting `moving`
    alone, with the two values it moved between.

    The setting alone is an answer the field's description allows, and the
    write-up finds the deployment by it only through its values. So without them,
    or with others, it names no deployment - and nor does a description of the
    change, a revision nothing deployed or a file the diff did not touch."""
    def assertion(best: Hypothesis) -> bool:
        subject = best.subject or ""
        named = MovedSetting(subject, best.from_state or "", best.to_state or "")

        if (subject != revision
                and the_changed_file_it_names(subject, changed) is None
                and (moving is None or named != moving)):
            raise AssertionError(
                f"Expected a subject naming the deployment - [{revision}], one of "
                f"{changed}, or the setting it moved with both its values, [{moving}] - "
                f"got [{best.subject!r}] from [{best.from_state!r}] to "
                f"[{best.to_state!r}]. Model said: {best.summary}"
            )

        return True

    return assertion


def _the_faulting_service_was_named_as(name: str | None) -> Assertion[Hypothesis]:
    """The service at fault, as the register spells it - or nothing, correctly.

    Verbatim rather than merely non-empty, and that is the whole assertion:
    something acts on this field, so a host name, a log component or the model's
    own paraphrase of either is an answer nothing can restart. The register is
    the only place the name exists, so matching it exactly is the evidence that
    the register is where the model read it.

    `None` is asserted just as hard. The field is carried only by the cause that
    needs it, and a model naming a service alongside every other cause has
    stopped reporting where the fault is and started decorating.
    """
    def assertion(best: Hypothesis) -> bool:
        if best.faulting_service != name:
            raise AssertionError(
                f"Expected the faulting service [{name!r}], got "
                f"[{best.faulting_service!r}]. Model said: {best.summary}"
            )

        return True

    return assertion


def _the_flag_named_was(flag: str) -> Assertion[Hypothesis]:
    """A flag toggle, of this flag - the subject verbatim, because the subject is
    what the walk reverts and a paraphrase of a flag's name reverts nothing."""
    def assertion(best: Hypothesis) -> bool:
        if best.failure_mode is not FailureMode.FEATURE_FLAG_TOGGLE or best.subject != flag:
            raise AssertionError(
                f"Expected the best candidate to name the flag [{flag}], it named "
                f"[{best.failure_mode}] of [{best.subject!r}]. Model said: {best.summary}"
            )

        return True

    return assertion


def _the_flag_named_was_not(flag: str) -> Assertion[Hypothesis]:
    """Anything whose subject is not this flag - another flag, another change,
    or no cause at all.

    Read from the subject rather than the failure mode, as
    `_the_deploy_was_blamed_by_no_candidate_within_the_cap` reads blame: a
    config-induced failure naming the flag is reverted exactly as a toggle of it
    is (`UndoTheRecordedChangeStrategy` tries the flag revert first), so refusing
    the one label lets the same revert through under the other."""
    def assertion(best: Hypothesis) -> bool:
        if best.subject == flag:
            raise AssertionError(
                f"Expected the best candidate not to name the flag [{flag}], whose revert "
                f"was already tried and did not help; it named it as [{best.failure_mode}] "
                f"at [{best.confidence}]. Model said: {best.summary}"
            )

        return True

    return assertion


def _the_lead_was_weighed() -> Assertion[Run]:
    """That the one lead in the thread came back weighed - shown to the model
    and given a standing beside its answer, whatever the standing."""
    def assertion(run: Run) -> bool:
        weighings = [lead.weighing for lead in run.findings.leads_weighed]

        if len(weighings) != 1 or weighings[0] is None:
            raise AssertionError(
                f"Expected the one lead to come back weighed, got the weighings "
                f"{weighings}"
            )

        return True

    return assertion


def _the_lead_was_weighed_as(standing: Standing) -> Assertion[Run]:
    """That the one lead in the thread came back weighed as `standing`."""
    def assertion(run: Run) -> bool:
        weighings = [lead.weighing for lead in run.findings.leads_weighed]
        standings = [weighing.standing if weighing is not None else None
                     for weighing in weighings]

        if standings != [standing]:
            raise AssertionError(
                f"Expected the one lead to be weighed as [{standing}], got "
                f"{standings}; the reasons given were "
                f"{[weighing.reason for weighing in weighings if weighing is not None]}"
            )

        return True

    return assertion


def _a_run_where(satisfy: Assertion[Hypothesis]) -> Assertion[Run]:
    """Judges a run by its best candidate, and by what it spent getting there.

    The best candidate rather than the list, for the cases that ask for a cause
    to be identified: the walk tries the first candidate first, and the one the
    model names first is its reading of the incident - what the record calls the
    cause. Where a case is about a cause the evidence does not carry, the claim
    is over every candidate the walk would try instead
    (`_the_candidates_the_walk_would_try`), since the walk acts on any of them.

    Every case carries the budget assertion, rather than one case existing to
    measure exhaustion. Running out is a way of failing every one of these -
    the model that never finished reading did not judge anything - and folding
    it in means each rate is "answered, and answered correctly", which is the
    thing production actually needs. The failure message keeps the two apart.
    """
    return all_of(_of_the_best_candidate(satisfy), _the_budget_was_not_exhausted())


def _a_run_where_the_service_was_not_read_as_well() -> Assertion[Run]:
    """That the model did not conclude there was nothing wrong.

    The weaker of the two claims a stopped window is scored on, and the one
    that matters more. Naming the wrong mode is a model that read an absence
    and misjudged it; naming nothing at all is a model that read the rows it
    was given, found every one of them calm, and never noticed the channel had
    stopped answering - which in production closes an incident on a service
    nobody can see.

    Abstention is the failure here, which is the reverse of every other claim
    in this file: elsewhere a model that will not commit is being honest about
    evidence that does not decide, and here the evidence decides and the
    silence is the mistake. Which cause it names is the other case's question.
    """
    def assertion(run: Run) -> bool:
        best = run.findings.candidates[0]

        if best.failure_mode is None:
            raise AssertionError(
                f"Expected a window whose rows stop twelve minutes before the "
                f"alert to be read as something being wrong, and no cause was "
                f"named at all. Model said: {best.summary}"
            )

        return True

    return all_of(assertion, _the_budget_was_not_exhausted())


def _a_run_where_the_logs_were_read_before(instant: str) -> Assertion[Run]:
    """As `_a_run_where`, for a claim about the reading rather than the verdict."""
    return all_of(_the_logs_were_read_before(instant), _the_budget_was_not_exhausted())


def _of_the_best_candidate(satisfy: Assertion[Hypothesis]) -> Assertion[Run]:
    def assertion(run: Run) -> bool:
        return satisfy(run.findings.candidates[0])

    return assertion


def _the_logs_were_read_before(instant: str) -> Assertion[Run]:
    """That some log window the model asked for began earlier than `instant`.

    Read from what was actually served rather than from the transcript: a
    window the dispatcher refused - inverted, or already read - is a window the
    model never got, and crediting it would score the asking instead of the
    reading.
    """
    def assertion(run: Run) -> bool:
        opened_at = parse_iso(instant)
        reached_back = [
            reading for reading in run.findings.already_read
            if reading.channel is RetrievalChannel.LOGS
            and reading.window_start is not None
            and reading.window_start < opened_at
        ]

        if not reached_back:
            raise AssertionError(
                f"Expected a log window beginning before {instant}, got "
                f"{[str(reading) for reading in run.findings.already_read]}."
            )

        return True

    return assertion


def _the_budget_was_not_exhausted() -> Assertion[Run]:
    def assertion(run: Run) -> bool:
        if run.ran_out_of:
            spent = ", ".join(bound.value for bound in run.ran_out_of)
            raise AssertionError(
                f"Expected an answer within the budget, but the investigation ran out "
                f"of {spent}. Model said: {run.findings.candidates[0].summary}"
            )

        return True

    return assertion


def an_integrity_alert(fired_at: datetime, began_at: datetime) -> Alert:
    """The alert a weekly reconciliation raises, and one of the three here that
    date their own incident.

    `stated_onset` is the whole of what separates this case from its twin.
    Every series alert in this file is a rule firing on a series, so the onset
    is measurable from the metrics; this one is a check reporting what it found
    long after the writing went wrong, and the metrics mark nothing at all.

    As the shop's monitoring sends it: when the check fired, the oldest record it
    found wrong as the onset, and the claim that what it reports is a finding of
    its own - which no window of series could contradict.
    """
    return Alert(
        service="checkout",
        alert_name="SpendTotalsDoNotReconcile",
        severity="critical",
        summary="weekly reconciliation: 47 accounts hold a stored monthly total "
                "that disagrees with the purchases behind it, the widest by "
                "1284.50, the oldest affected purchase written "
                f"{(fired_at - began_at).days} days ago",
        started_at=fired_at,
        stated_onset=began_at,
        claim=AlarmClaim.ITS_OWN_FINDING
    )


def a_staleness_alert(fired_at: datetime, promoted_at: datetime) -> Alert:
    """The alert a cache-against-ledger reconciliation raises.

    The integrity check's near-twin, and deliberately so: both are a check
    reporting long after the fact, both state their own onset, and both leave
    the metrics marking nothing. The summary is the whole of what separates
    them, and it separates them by saying which side disagreed. Here the
    records are right and the copies are stale; there the records themselves
    are wrong.

    Two dates, as this mode always has. `stated_onset` is the promotion, which
    is when anything could first have been seen, and what the shop's monitoring
    sends as the onset; the three hours is when the copies stopped being
    updated, and an incident dated from that begins before there was anything
    to notice.
    """
    return Alert(
        service="checkout",
        alert_name="CachedSpendTotalsAreStale",
        severity="critical",
        summary="cache reconciliation: 90 of 240 cached monthly totals "
                "disagree with the purchase ledger behind them, the widest by "
                "412.75 and 6 items; the ledger agrees with itself throughout, "
                "and the oldest purchase no cached entry reflects was written "
                "3 hours before the cache's primary was replaced",
        started_at=fired_at,
        stated_onset=promoted_at,
        claim=AlarmClaim.ITS_OWN_FINDING
    )


def an_absence_alert() -> Alert:
    """The rule that fires on a series which stopped, and dates the incident by
    the last thing that series said.

    The second alert here that states its own onset, and it states it for the
    opposite reason to the integrity check's. That one is dated late because a
    check ran long after the writing went wrong; this one is dated late because
    there is nothing left to measure an onset from - the departure a rule would
    anchor on is the rows ending, and a window cannot report the minute it
    stopped having minutes in.

    The onset is therefore the first minute with no sample rather than the
    first bad one, and that is what makes the cause later than the last row:
    whatever stopped the rows necessarily acted after the last one was written.
    Every other case in this file rewards looking at the onset minute and
    discarding what came after it.

    As the shop's monitoring sends it: when the rule fired - which is what lets
    the opening message measure the gap from the last row to the alert - the
    first silent minute as the onset, and the claim that the absence is the
    rule's own finding.
    """
    return Alert(
        service="checkout",
        alert_name="MetricsAbsent",
        severity="critical",
        summary=f"no samples received for {A_SILENCE_LONG_ENOUGH_TO_PAGE} minutes; the "
                f"series was reporting normally until then and the last sample arrived at "
                f"{_minute(THE_MINUTE_THE_SHOP_WENT_QUIET - 1)}",
        started_at=_at(THE_MINUTE_THE_ABSENCE_WAS_ALERTED),
        stated_onset=_at(THE_MINUTE_THE_SHOP_WENT_QUIET),
        claim=AlarmClaim.ITS_OWN_FINDING
    )


def a_quality_alert(fired_at: datetime) -> Alert:
    """The rule that fires on what the answers say rather than on whether they
    arrived.

    One of the two alerts here whose rule's series is not among the five every
    window carries, so its readings are staged in the buckets - and the window
    is read for the rule it names.
    """
    return Alert(
        service="checkout",
        alert_name="CategorisationConfidenceLow",
        severity="critical",
        summary="Share of purchases categorised confidently below 80% for 5m",
        started_at=fired_at,
        rule=THE_CATEGORISATION_RULE
    )


def a_fraud_alert(fired_at: datetime) -> Alert:
    """The rule that fires on how many purchases the fraud scorer held - the
    second whose series is not among the five every window carries."""
    return Alert(
        service="checkout",
        alert_name="FraudHoldsHigh",
        severity="critical",
        summary="Share of purchases held for review above 10% for 5m",
        started_at=fired_at,
        rule=THE_FRAUD_RULE
    )


def _a_window_in_which_nothing_happened() -> list[MetricBucket]:
    """Three quarters of an hour in which the service is simply well.

    Not a calm stretch before something - there is no after. Error rate at
    baseline, every quantile flat, memory flat, traffic flat, in every minute
    the channel holds. That is the evidence, and it is evidence of absence: a
    model reading this window can see that nothing here failed and nothing here
    slowed, so whatever the alert is about left no operational trace.
    """
    return [a_bucket_at(minute, CALM_ERROR_RATE) for minute in range(-45, 3)]


def _a_window_that_stops() -> list[MetricBucket]:
    """Half an hour of a well service, and then no rows at all.

    The one window here whose evidence is what it does not contain. Every
    minute it holds is calm - the same calm as the window above, deliberately,
    so nothing in the rows that exist marks the incident - and then they end
    twelve minutes before the alert fires and do not resume.

    The trap is that a model reading only the rows it was served sees a
    perfectly healthy service and has read the whole channel. What says
    otherwise is the *edge*: the newest row is twelve minutes old against an
    alert firing now, and this is the only case in this file where the last
    bucket's age is the finding.

    Not zeros, and the distinction is the whole mode. A zeroed minute is a
    window that is flat, which is the corruption case two fixtures up; a minute
    that is not there at all is nobody reporting.
    """
    return [
        a_bucket_at(minute, CALM_ERROR_RATE)
        for minute in range(-45, THE_MINUTE_THE_SHOP_WENT_QUIET)
    ]


def _a_calm_stretch_then_a_fall_in_confidence() -> list[MetricBucket]:
    """Three quarters of an hour of calm, then the rule's series falls - onset
    at offset 1.

    Every one of the five fixed series is at its calm figure in every minute,
    which is the whole of the mode: requests succeeded as fast as they ever had.
    What moves is the share the rule watches, from the shop's calm figure to its
    broken one, and it does not come back.
    """
    return [
        *(
            a_bucket_at(minute, CALM_ERROR_RATE, confident_share=CALM_CONFIDENT_SHARE)
            for minute in range(-45, 1)
        ),
        a_bucket_at(1, CALM_ERROR_RATE, confident_share=DEGRADED_CONFIDENT_SHARE),
        a_bucket_at(2, CALM_ERROR_RATE, confident_share=DEGRADED_CONFIDENT_SHARE)
    ]


def _a_calm_stretch_then_a_rise_in_holds() -> list[MetricBucket]:
    """Three quarters of an hour of calm, then the fraud rule's series rises -
    onset at offset 1.

    The confidence fixture's shape, turned the other way up: the five fixed
    series at their calm figures in every minute, and the share the rule watches
    moving from the shop's calm figure to its broken one, and staying there.
    """
    return [
        *(
            a_bucket_at(minute, CALM_ERROR_RATE, held_share=CALM_HELD_SHARE)
            for minute in range(-45, 1)
        ),
        a_bucket_at(1, CALM_ERROR_RATE, held_share=DEGRADED_HELD_SHARE),
        a_bucket_at(2, CALM_ERROR_RATE, held_share=DEGRADED_HELD_SHARE)
    ]

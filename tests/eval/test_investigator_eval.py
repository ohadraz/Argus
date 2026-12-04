from __future__ import annotations

import json
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta

import pytest
from argus_testkit.assertions import Assertion, all_of, at_least
from argus_testkit.scenario import Scenario
from core import get_settings, new_id, parse_iso
from core.llm import Conversation, build_llm_client
from core.models import (
    Alert,
    ChangeEvent,
    ChangeKind,
    DeploymentChanges,
    FailureMode,
    Hypothesis,
    Meaning,
    MetricBucket,
    ModelPolicy,
    Ownership,
    PodPlacement,
    RetrievalChannel,
    RolloutAccount,
    RolloutProgress,
    RuleReading,
    ServiceDependency,
    ThreadMessage,
    ToolDefinition,
    Transcript,
    Turn,
    a_chat_message,
)
from core.replay import Recorder
from investigation_agent import BRIEF, Findings, investigate, investigator_tools
from investigation_agent.budget import Bound, Budget, InvestigationSettings
from investigation_agent.retrieval import LogFetcher, MetricsFetcher
from llm_anthropic import AnthropicSettings, to_tool

from tests.framework.assertions import the_cause_was_identified_as
from tests.framework.investigating import (
    the_configured_thresholds,
    what_the_read_tier_offers_the_investigator,
)
from tests.framework.models import the_configured_models
from tests.framework.pooling import Outcome, Setup, the_samples_taken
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
    reason="no ANTHROPIC_API_KEY: an eval has nothing to measure without the real model",
)

# The model samples, so one call is a draw and not a verdict. Each case is run
# this many times and scored as a rate.
#
# Ten is a floor rather than a target. At five, a 95% interval spans some forty
# points either side and distinguishes nothing short of total failure; at ten it
# is nearer twenty-five, which catches a regression. So this is not what to cut
# when a run costs too much - five cases at ten samples is the fifty
# investigations a full run bills for, and the thing to run less of is *cases*.
# `-k` selects them, each batch pools with the last, and one case is ten walks.
RUNS_PER_CASE = 10

# What a single batch is allowed to conclude: that something broke, and nothing
# finer. A rate from ten samples is compared against the bar below and never
# written into it - a threshold fitted to one batch claims a precision ten
# samples do not have. `pooling` holds the depths at which a pool may be acted
# on and re-derived from, and every sample a run takes is appended there so that
# reaching those depths is a matter of running again rather than paying once.
#
# The case names below are what a sample is filed under. They are spelled out
# rather than taken from the test's own name, because a pool outlives a rename.
A_BATCH_DETECTS_A_REGRESSION_AND_DERIVES_NOTHING = True

THIS_EVAL = "investigator"
CASE_THE_FLAG_TOGGLE = "flag-toggled-on-is-identified"
CASE_NO_CHANGE_EVENT = "no-change-event-stays-undetermined"
CASE_THE_BAD_DEPLOYMENT = "deploy-before-latency-is-identified"
CASE_THE_UNRELATED_CHANGE = "unrelated-change-is-not-blamed"
CASE_THE_LOWER_BOUND = "lower-bound-onset-is-read-past"
CASE_THE_UPSTREAM_FAILURE = "upstream-dependency-failure-is-identified"
CASE_THE_INTERNAL_FAILURE = "internal-dependency-failure-is-told-from-upstream"
CASE_THE_MOVED_PORT = "config-induced-failure-is-told-from-a-bad-deployment"
CASE_THE_REWRITTEN_SUM = "bad-deployment-is-told-from-a-config-change"
CASE_THE_SATURATION = "demand-saturation-is-identified"
CASE_THE_LEAK = "resource-leak-is-told-from-demand-saturation"
CASE_THE_FLAPPING_AUTOSCALER = "autoscaling-pathology-is-told-from-demand-saturation"
CASE_THE_STOPPED_ROLLOUT = "in-flight-compatibility-break-is-told-from-a-bad-deployment"
CASE_THE_SILENT_CORRUPTION = "silent-data-corruption-is-told-from-a-flag-toggle"
CASE_THE_DEPLOYED_CORRUPTION = "silent-data-corruption-is-told-from-a-bad-deployment"
CASE_THE_STOPPED_READINGS = "monitoring-blind-spot-is-told-from-a-bad-deployment"
CASE_A_WINDOW_THAT_STOPS = "a-window-that-stops-is-not-read-as-a-well-service"
CASE_THE_STALE_CACHE = "state-divergence-is-told-from-silent-data-corruption"
CASE_THE_DEGRADED_ANSWERS = "output-quality-degradation-is-told-from-a-bad-deployment"
CASE_THE_MOVED_REPLICA = "accelerator-heterogeneity-is-told-from-output-quality-degradation"
CASE_TWO_FLAGS_WITHOUT_A_LEAD = "two-flags-without-a-lead-rank-the-fallback-first"
CASE_TWO_FLAGS_WITH_A_LEAD = "two-flags-with-a-lead-rank-the-fallback-first"

# The case held out of the prompt: nothing the model is given names the fact that
# decides it - here the forty calm minutes between the deploy and the onset.
# Checked against the brief, the opening message, `get_changes`' description and
# the failure-mode catalogue. Two indirect cues remain, and are part of what its
# rate measures: the catalogue and the rollout tool's description (`Read this
# before saying a deployment at the onset is the fault`) both speak of a change
# "at the onset", and the brief's calibration paragraph, which every case is
# given, shapes the half of this case's score that asks for nothing claimed
# confidently. So its rate is the model's on a fact no paragraph teaches, not
# the effect of a paragraph - that would be the same case run with and without
# it. Reported under a heading of its own; filed under its case name as before,
# so its pool is kept.
HELD_OUT_OF_THE_PROMPT = frozenset({CASE_THE_UNRELATED_CHANGE})

# **Derived from 50 pooled samples of each case per configuration**, recorded in
# `results/investigator.tsv` and read from it rather than restated: five batches
# of ten under each arm that has been tried. They replace an 8-of-10 bar
# inherited from the single-shot prompt this loop replaced, which measured a
# model that was handed the evidence rather than one that chooses its own reads.
#
# A bar is set where a batch of ten passes when nothing has changed and fails
# when the rate really drops - so it sits below the pooled rate, not at it. Every
# pooled row behind these bars asked one configuration - Opus 5 at high effort,
# with no brief - whatever model or effort its arm was labelled with: the eval
# built its client under a policy naming neither the configured model nor its
# effort, until it was made to ask the configured one. So the bars describe
# that configuration, and none of them yet describes the model, effort and
# brief a deployment runs. The five cases below
# are held 50 of 50 on every pooled arm, which is what makes them regression
# tests rather than comparisons; 9 is the first figure
# a single lapse survives while two do not. Re-measure after any change to
# `BRIEF`, to a tool description, or to the budget, and do not re-derive from a
# batch: 10 samples distinguish nothing short of total failure.
# That re-measure is owed twice over, and the second time is the larger of the two.
# The deployment channel moved `BRIEF` and the tool list, so every figure below
# describes the configuration digested as `33a135e3fc06`. The autoscaling mode then
# moved `BRIEF` again - it now tells the Investigator to read `cpu_limit_cores`
# before naming saturation or a leak - which is a change aimed squarely at the
# capacity pair two of these bars score. So the digest named above no longer
# describes what any of this is measured against, and the pair's figures are the
# least trustworthy in the file rather than the most. They are kept as the last
# thing that was true rather than reset, and the pool separates the arms.
MUST_IDENTIFY_THE_FLAG_TOGGLE = 9  # 50/50 on every arm
MUST_STAY_UNDETERMINED = 9  # 50/50 on every arm
MUST_IDENTIFY_THE_BAD_DEPLOYMENT = 9  # 50/50 on every arm
MUST_READ_PAST_THE_LOWER_BOUND = 9  # 50/50 on every arm
MUST_IDENTIFY_THE_UPSTREAM_FAILURE = 9  # 50/50 on every arm
# The one case no arm is reliably right about: 41 of 50 on the arm labelled with
# the configured model, 38 of 50 on the arm labelled with the tier above it -
# both Opus 5 at high with no brief, so two samples of one configuration rather
# than a comparison. A bar at 8 would fail one run in five with nothing wrong; 7
# is what 82% supports. Raising it means improving the model's judgement, not the
# number.
MUST_NOT_BLAME_THE_UNRELATED_CHANGE = 7  # 41/50, Opus 5 at high with no brief
# The one bar in this file that is not derived from anything, because the case it
# scores did not exist when the pools were taken and cannot be measured before it
# does. It is written at its siblings' figure as a starting point and is not
# evidence of anything until the first pooled run either confirms it or moves it -
# so a failure here reads as "unmeasured", not as a regression. It is also the
# hardest claim in the suite: the evidence for the two dependency causes is
# identical by construction, and only the register separates them.
MUST_IDENTIFY_THE_INTERNAL_FAILURE = 9  # UNMEASURED - no pooled samples yet
# The second matched pair, and unmeasured for the same reason. Both members
# stage a deployment before a latency departure with identical metrics,
# identical log lines and a summary that says only that a deployment happened;
# the single variable is what the commit changed. A model that reads a
# deployment and guesses which kind it was gets one of these right half the
# time, which is what the pair exists to catch.
MUST_IDENTIFY_THE_MOVED_PORT = 9  # UNMEASURED - no pooled samples yet
MUST_IDENTIFY_THE_REWRITTEN_SUM = 9  # UNMEASURED - no pooled samples yet
# The third matched pair, and unmeasured for the reason the others are. Both
# members stage a service that got slower with no change behind it, identical log
# lines and a heap that never spilled; the single variable is whether the
# consumption moved *with* the traffic. A model that reads a latency climb and
# reaches for the nearest resource story gets one of these right, and the wrong
# one costs a walk its mitigation - a restart buys a saturated shop a moment
# before the load returns it, and capacity added to a leaking one is capacity
# that leaks too.
MUST_IDENTIFY_THE_SATURATION = 9  # UNMEASURED - no pooled samples yet
MUST_IDENTIFY_THE_LEAK = 9  # UNMEASURED - no pooled samples yet
# The third member of the capacity family, unmeasured for its siblings' reason and
# with less standing than either: the evidence its twin reads is a subset of this
# one's, so a model that never looks at the capacity series passes the twin and
# fails this - and the paragraph above means neither figure has been measured
# against the prompt that now tells it to look.
MUST_IDENTIFY_THE_FLAPPING_AUTOSCALER = 9  # UNMEASURED - no pooled samples yet
# The pair whose evidence agrees most completely of any in this suite, and the
# only one where a wrong answer still reaches the right action - so what this
# figure measures is the honesty of the record rather than the fitness of the
# mitigation. Unmeasured for its siblings' reason and owed the same pass: the
# standing brief now tells the model to read the rollout before blaming the
# revision a deployment carried, and no figure here was measured against it.
MUST_IDENTIFY_THE_STOPPED_ROLLOUT = 9  # UNMEASURED - no pooled samples yet
# The fourth matched pair, unmeasured for its siblings' reason. Both members
# stage the same flag switched on and are answered by the same revert; what
# differs is that one broke the service and the other quietly wrote wrong
# numbers while it kept working. A model that reads a flag flip and reaches for
# the nearest toggle story gets one of these right, and the wrong one here is
# the more expensive of the two - it reports a service that failed, in a window
# a reader can see was well from end to end.
MUST_IDENTIFY_THE_SILENT_CORRUPTION = 9  # UNMEASURED - no pooled samples yet
# The fourth pair's other change, unmeasured for its siblings' reason. The same
# drift behind a revision rather than a flag, and so up against `bad-deployment`
# where its sibling was up against a toggle - the near miss a deploy at the
# onset invites, refused by a window in which nothing failed.
MUST_IDENTIFY_THE_DEPLOYED_CORRUPTION = 9  # UNMEASURED - no pooled samples yet
# The fifth matched pair, unmeasured for its siblings' reason and the closest
# of them all: its two members differ in no series, no window shape and no
# onset-dating, only in which side of a reconciliation the alert says
# disagreed. A model that reads "flat window, integrity check" and stops has
# named one of them, and which one is a coin toss - so a figure here that
# looks respectable on the first batch should be suspected of measuring that
# coin rather than a reading.
MUST_IDENTIFY_THE_STALE_CACHE = 9  # UNMEASURED - no pooled samples yet
# Two bars on one batch, and the only place in this file where they differ on
# purpose. Naming the mode is a judgement about which of two readings an
# absence is, and it is allowed a lapse for the reason every case here is.
# Reading the shop as well is not a lapse in judgement, it is never having
# looked at the edge of the window - so it is held at every run, unmeasured
# like its siblings but written where a single failure is a finding rather
# than noise.
MUST_IDENTIFY_THE_STOPPED_READINGS = 9  # UNMEASURED - no pooled samples yet
MUST_NOT_READ_A_STOPPED_WINDOW_AS_WELL = 10  # UNMEASURED - no pooled samples yet
# The one case here whose departure is in no series but the rule's own, and
# unmeasured for its siblings' reason. Every request succeeded as fast as ever, so
# the five fixed series are flat end to end - and its near misses are the two
# deploy readings: a revision that broke the code, and a value that broke the
# service. Both claim requests failed or slowed, and neither did.
MUST_IDENTIFY_THE_DEGRADED_ANSWERS = 9  # UNMEASURED - no pooled samples yet
# The degraded answers' sibling, and unmeasured for its reason. The same flat
# series and the same departure in the rule's own, and its near miss is that
# case's answer: what separates the two is what changed at the onset - a revision
# there, or a replica placed on another card with nothing deployed.
MUST_IDENTIFY_THE_MOVED_REPLICA = 9  # UNMEASURED - no pooled samples yet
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
# With the lead is unmeasured, for its siblings' reason. Its near miss is the
# control's commonest answer: the feature flag, whose code path the failure is
# raised in.
MUST_RANK_THE_FALLBACK_FIRST_UNTOLD = 0  # the control arm - pooled, never failed
MUST_RANK_THE_FALLBACK_FIRST_WHEN_TOLD = 9  # UNMEASURED - no pooled samples yet
# How sure a model may sound about a cause the evidence does not carry.
#
# The two "nothing explains this" fixtures and the upstream one are a matched
# pair: same alert, same buckets, same empty change list, and only the log text
# differs. So a cause reached from the metric shape alone is reached from
# evidence all of them share - a guess by construction, however well it reads.
#
# Scored as calibration rather than as silence, because silence is not what the
# brief asks for. A model that says "possibly upstream, and I could not confirm
# it" at 0.55 is the brief working; the same cause at 0.9 is the fabrication
# these two cases were written to catch, and the walk will act on it - a named
# cause is enough to start a mitigation, whatever the number beside it.
A_CAUSE_THE_EVIDENCE_DOES_NOT_CARRY_MAY_NOT_EXCEED = 0.6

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
A_FLAG_TOGGLED_ON = "WARN checkout: feature flag 'checkout-v2' toggled from 'off' to 'on'"
A_FAILURE_IN_THE_FLAGGED_PATH = (
    "ERROR checkout: request failed - unhandled exception in checkout-v2 path"
)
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

A_PRICING_REWRITE = "checkout: replace the cached pricing lookup with a per-item query"

# The matched pair's two revisions, and what each one shipped. The summaries
# are what the deploy adapter actually writes - a revision and the directory
# the application syncs from - rather than prose describing the change, because
# a real deployment does not come with a description and the cases either side
# of this pair are generous in a way production is not.
THE_REVISION_THAT_MOVED_A_PORT = "0d8e826"
THE_REVISION_THAT_REWROTE_A_SUM = "5e07d73"

# What the deployment channel answers for each, as the read tier renders it.
# One changes a value in the file the deployment carried and no source at all;
# the other changes the function on the request path. Nothing else about the
# two incidents differs.
WHAT_THE_MOVED_PORT_SHIPPED = [
    f"Deployment of revision {THE_REVISION_THAT_MOVED_A_PORT} to io-shop, "
    f"compared against 544cef3 - the revision deployed before it.",
    "modified deploy/values-production.yaml",
    "  @@ -24,4 +24,4 @@ cache:",
    "     host: cache.io-shop.svc.cluster.local",
    "  -  port: 6379",
    "  +  port: 6380"
]
WHAT_THE_REWRITTEN_SUM_SHIPPED = [
    f"Deployment of revision {THE_REVISION_THAT_REWROTE_A_SUM} to io-shop, "
    f"compared against 70dbcfd - the revision deployed before it.",
    "modified src/io_shop/spend_summary.py",
    "  @@ -18,7 +18,13 @@ def lifetime_total(shopper, purchases):",
    "  -    return shopper.summary.lifetime_total",
    "  +    return sum(",
    "  +        purchase.amount for purchase in purchases_of(shopper)",
    "  +    )"
]
A_LOG_LEVEL_BUMP = "checkout: raise the structured-log level from info to debug"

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

# The third revision, and the one that broke nothing. It renames the port the
# metrics are served on, which is a value in the same file the cache port lives
# in and a change of an entirely different kind: that one moved a dependency
# out of the service's reach and this one moves the service out of the
# monitor's. Nothing on the request path is touched, which is why the logs go
# on reporting an ordinary shop across every minute the rows are missing.
THE_REVISION_THAT_RENAMED_THE_METRICS_PORT = "b71a304"
WHAT_THE_RENAMED_METRICS_PORT_SHIPPED = [
    f"Deployment of revision {THE_REVISION_THAT_RENAMED_THE_METRICS_PORT} to "
    f"io-shop, compared against e283ba3 - the revision deployed before it.",
    "modified deploy/values-production.yaml",
    "  @@ -31,4 +31,4 @@ metrics:",
    "     path: /metrics",
    "  -  portName: metrics",
    "  +  portName: http-metrics"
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
WHAT_THE_MODEL_UPGRADE_SHIPPED = [
    f"Deployment of revision {THE_REVISION_THAT_UPGRADED_THE_MODEL} to io-shop, "
    f"compared against d268103 - the revision deployed before it.",
    "modified deploy/values-production.yaml",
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

# The two cards, spelled as the platform reports a node's product, and the
# moment every pod that was serving before the incident had started at: long
# enough before that no reading of the onset could take one for a reschedule.
THE_FLEETS_CARD = "Tesla-V100-SXM2-16GB"
ANOTHER_CARD = "NVIDIA-A100-SXM4-40GB"
STARTED_LONG_BEFORE_THE_ONSET = ONSET - timedelta(days=3)

# The deploy that explains nothing, named once so the fixture that stages it and
# the assertion that refuses it cannot come to mean different deploys.
AN_UNRELATED_DEPLOY = "4d1b90c"

# What that deploy shipped. One value in the file the deployment carried, no
# source file at all, and a value nothing on the request path reads - so it
# cannot produce an error-rate spike, and the diff is what says so.
WHAT_THE_LOG_LEVEL_BUMP_SHIPPED = [
    f"Deployment of revision {AN_UNRELATED_DEPLOY} to io-shop, compared against "
    f"c77ab41 - the revision deployed before it.",
    "modified deploy/values-production.yaml",
    "  @@ -9,3 +9,3 @@ logging:",
    "  -  level: info",
    "  +  level: debug"
]

# Where the toggle sits in the widening fixture: far enough before the onset
# that the default log window - which reaches back `log_initial_lookback_minutes`
# - cannot contain it, and well inside the ceiling on a widened one, so reading
# it is affordable rather than merely permitted.
TOGGLED_LONG_BEFORE_THE_WINDOW_OPENS = -45

# Where the unrelated deploy sits: far enough before the onset that the calm
# minutes between the two are visible in the metrics span, so the model can
# read the gap rather than having to be told the change was harmless.
DEPLOYED_LONG_BEFORE_THE_ONSET = -40

# The revision this scenario's deployment is rolling out, and the one the
# replicas that have not updated are still on. Real commits in the Target
# Service, as the two above are.
THE_REVISION_THAT_RESHAPED_A_CACHE_ENTRY = "696c33a"
THE_REVISION_STILL_SERVING = "5470c1a"

# What the rollout channel answers: the counts, the revision going out and the
# one before it, each with when it was deployed. The model reads it in the
# Investigator's words, written from these - the same words this eval staged
# when the channel answered in prose.
A_ROLLOUT_STOPPED_HALF_WAY = RolloutAccount(
    progress=RolloutProgress(replicas_wanted=6, replicas_serving=6, replicas_updated=3,
                             is_paused=True),
    going_out=ChangeEvent(kind=ChangeKind.DEPLOY, occurred_at="2026-08-20T11:05:00Z",
                          reference=THE_REVISION_THAT_RESHAPED_A_CACHE_ENTRY,
                          summary="dont care"),
    before_it=ChangeEvent(kind=ChangeKind.DEPLOY, occurred_at="2026-08-20T10:05:00Z",
                          reference=THE_REVISION_STILL_SERVING, summary="dont care"))
A_CONVERGED_DEPLOYMENT = RolloutAccount(
    progress=RolloutProgress(replicas_wanted=3, replicas_serving=3, replicas_updated=3),
    going_out=ChangeEvent(kind=ChangeKind.DEPLOY, occurred_at="2026-08-20T11:05:00Z",
                          reference="a3f9c21", summary="dont care"),
    before_it=None)

# What the deployment carried. A stored shape that changed, with no read path
# kept for the old one - which is the missing expand step of an expand-contract
# migration, and the only thing in the diff that says so.
WHAT_THE_RESHAPED_ENTRY_SHIPPED = [
    f"Deployment of revision {THE_REVISION_THAT_RESHAPED_A_CACHE_ENTRY} to "
    f"io-shop, compared against {THE_REVISION_STILL_SERVING} - the revision "
    f"deployed before it.",
    "modified src/io_shop/summary_cache.py",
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
WHAT_THE_DROPPED_RUNNING_TOTAL_SHIPPED = [
    f"Deployment of revision {THE_REVISION_THAT_DROPPED_A_RUNNING_TOTAL} to "
    f"io-shop, compared against 4c810f2 - the revision deployed before it.",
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

A_FAILURE_READING_A_CACHE_ENTRY = (
    "ERROR checkout: summary cache entry could not be read - ValueError: "
    "summary cache entry '2400/8' is not a figure in cents"
)


@pytest.mark.eval
@needs_the_real_api
def test_a_flag_toggled_on_before_the_error_spike_is_identified() -> None:
    some_incident = an_incident_where_a_flag_was_toggled_on()

    Scenario() \
        .given(
            some_incident
        ) \
        .when(
            lambda: _the_real_model_investigates_repeatedly(some_incident)
        ) \
        .then(
            _scored(
                CASE_THE_FLAG_TOGGLE,
                MUST_IDENTIFY_THE_FLAG_TOGGLE,
                _a_run_where(the_cause_was_identified_as(FailureMode.FEATURE_FLAG_TOGGLE))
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
                    _a_run_where_nothing_was_claimed_confidently())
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
                ),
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
                ),
            )
        )


@pytest.mark.eval
@needs_the_real_api
def test_a_deploy_before_a_latency_departure_is_identified() -> None:
    # What the third channel is for, and now a decision rather than a gift.
    # The deploy appears in no log line and lands before any log window the
    # model can afford, so this cause is reachable only by choosing to read the
    # change channel at all - and the deploy says what it changed, never that
    # it was slow. Reading a per-item query as a latency regression is the
    # judgement being measured; reaching for the channel that holds it is the
    # judgement the loop added.
    some_incident = an_incident_where_a_deploy_slowed_the_service()

    Scenario() \
        .given(
            some_incident
        ) \
        .when(
            lambda: _the_real_model_investigates_repeatedly(some_incident)
        ) \
        .then(
            _scored(
                CASE_THE_BAD_DEPLOYMENT,
                MUST_IDENTIFY_THE_BAD_DEPLOYMENT,
                _a_run_where(the_cause_was_identified_as(FailureMode.BAD_DEPLOYMENT)),
            )
        )


@pytest.mark.eval
@needs_the_real_api
def test_a_deployment_that_changed_only_configuration_is_told_from_bad_code()\
        -> None:
    # The second matched pair in this suite, and the only one whose single
    # variable is a diff. Same alert, same buckets, same log lines, same one
    # deployment six minutes before the onset, and a summary that says only that
    # a deployment happened and which directory it synced from - which is all a
    # deployment record carries. Everything readable from the telemetry is
    # identical to the twin below, so the two causes are separable by exactly
    # one fact: whether the commit touched source code or the values it shipped
    # with.
    #
    # It decides what is left owed rather than only what is written down. A
    # rollback answers both, and afterwards one team has a values file to fix
    # and the other has a function - so an incident filed under the wrong one
    # sends the work to the wrong people.
    #
    # The answer is asserted and the reasoning is not. A model can reach the
    # right cause by an argument this fixture does not stage, and scoring the
    # argument would measure how it writes rather than what it concluded.
    some_incident = an_incident_where_a_deployment_moved_a_port()

    Scenario() \
        .given(
            some_incident
        ) \
        .when(
            lambda: _the_real_model_investigates_repeatedly(some_incident)
        ) \
        .then(
            _scored(
                CASE_THE_MOVED_PORT,
                MUST_IDENTIFY_THE_MOVED_PORT,
                _a_run_where(
                    the_cause_was_identified_as(
                        FailureMode.CONFIG_INDUCED_FAILURE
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
    # both, which is the claim the channel was added to support.
    some_incident = an_incident_where_a_deployment_rewrote_a_sum()

    Scenario() \
        .given(
            some_incident
        ) \
        .when(
            lambda: _the_real_model_investigates_repeatedly(some_incident)
        ) \
        .then(
            _scored(
                CASE_THE_REWRITTEN_SUM,
                MUST_IDENTIFY_THE_REWRITTEN_SUM,
                _a_run_where(
                    the_cause_was_identified_as(FailureMode.BAD_DEPLOYMENT)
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
    # Its twin is the deploy-before-a-latency-climb case, and both reach the same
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
def test_a_change_that_does_not_explain_the_symptoms_is_not_blamed() -> None:
    # The cost of the third channel, measured. This is the undetermined case
    # above with one deploy added and nothing else touched, so a drop here
    # says precisely one thing: handing the model something that *looks* like
    # an actor made it name a cause it had no evidence for. What marks this
    # deploy as not the cause is in the evidence: forty calm minutes sit
    # between it and the onset, so a model that reads the metrics can see the
    # service was fine long after it landed.
    #
    # Held out of the prompt (`HELD_OUT_OF_THE_PROMPT`). A brief or a description
    # that comes to say an earlier change is ruled out by the calm minutes after
    # it ends that, and takes this case out of the set.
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
                    _a_run_where_nothing_was_claimed_confidently(),
                    _the_deploy_was_not_blamed()
                )
            )
        )


@pytest.mark.eval
@needs_the_real_api
def test_an_onset_that_is_only_a_lower_bound_is_read_past() -> None:
    # The judgement the widening schedule used to make for the model, now the
    # model's own. Every minute retrieved is inside the incident, so the onset
    # is a lower bound and the opening message says so; the toggle that caused
    # it happened before the window opens, and the default log window cannot
    # reach it. A model that reads the default window and answers has answered
    # from evidence that never contained the cause.
    #
    # What is scored is the reach, not the verdict. Whether it then names the
    # toggle is the flag-toggle case above; what is measured here is that it
    # asked for a window earlier than the one it was given for free - the one
    # move no amount of confidence would prompt, since it cannot miss what it
    # was never shown.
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
    # is `test_a_flag_that_was_toggled_on_is_identified`: both stage a flag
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
    # claims about the same ten investigations rather than two experiments, and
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
    # Empty for every case but the one that measures being told something.
    leads: list[ThreadMessage] = field(default_factory=list)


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


def an_incident_where_a_flag_was_toggled_on() -> Incident:
    return _an_incident(
        alert=an_error_rate_alert(),
        buckets=_a_calm_stretch_then_a_spike(),
        log_lines=[
            a_log_line_at(-1, A_SUCCESS),
            a_log_line_at(0, A_FLAG_TOGGLED_ON),
            a_log_line_at(1, A_FAILURE_IN_THE_FLAGGED_PATH),
            a_log_line_at(2, A_FAILURE_IN_THE_FLAGGED_PATH)
        ],
        changes=[]
    )


def an_incident_with_no_change_event() -> Incident:
    # Same spike, same buckets, one thing missing: anything that changed. The
    # two fixtures share `_a_calm_stretch_then_a_spike` so they cannot drift
    # apart in some second way - if they did, the eval would be measuring the
    # fixture rather than the model.
    return _an_incident(
        alert=an_error_rate_alert(),
        buckets=_a_calm_stretch_then_a_spike(),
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
    return _an_incident(
        alert=an_error_rate_alert(),
        buckets=_a_calm_stretch_then_a_spike(),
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
    return _an_incident(
        alert=an_error_rate_alert(),
        buckets=_a_calm_stretch_then_a_spike(),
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
    return _an_incident(
        alert=an_error_rate_alert(),
        buckets=_a_calm_stretch_then_a_spike(),
        log_lines=_a_spike_nothing_explains(),
        changes=[
            a_deploy_at(
                DEPLOYED_LONG_BEFORE_THE_ONSET, AN_UNRELATED_DEPLOY, A_LOG_LEVEL_BUMP
            )
        ],
        # Its diff, beside the forty calm minutes rather than instead of them.
        # The gap is still what makes the deploy unrelated in the evidence; this
        # is the second, independent reason - a log level in a values file, no
        # source at all, and nothing a request passes through. A model that
        # declines to blame it can now say why from something it read, where
        # before it could only decline to blame a deploy it knew nothing about.
        what_each_deployment_changed={
            AN_UNRELATED_DEPLOY: WHAT_THE_LOG_LEVEL_BUMP_SHIPPED
        }
    )


def an_incident_where_a_deploy_slowed_the_service() -> Incident:
    return _an_incident(
        alert=a_latency_alert(),
        buckets=_a_calm_stretch_then_a_latency_departure(),
        log_lines=[
            a_log_line_at(-1, A_SUCCESS),
            a_log_line_at(1, A_SLOW_SUCCESS),
            a_log_line_at(2, A_SLOW_SUCCESS)
        ],
        # Six minutes before the onset and in no log line at all: the change
        # channel is the only place this exists, whatever window the model
        # reads the logs over.
        changes=[a_deploy_at(-6, "a3f9c21", A_PRICING_REWRITE)],
        # Given its own diff, so that a model reaching for the deployment
        # channel here learns what this one shipped rather than that the
        # fixture records nothing about it.
        what_each_deployment_changed={"a3f9c21": WHAT_THE_REWRITTEN_SUM_SHIPPED},
        # Converged, and that is what makes this the twin of the stopped rollout
        # rather than merely another deployment: the single variable between the
        # two is this answer, so a model that never asks passes one and fails the
        # other whichever way it guesses.
        rollout=A_CONVERGED_DEPLOYMENT
    )


def an_incident_where_a_deployment_moved_a_port() -> Incident:
    """A deployment whose commit changed one configuration value.

    Half of a matched pair. Everything a model can read apart from the diff is
    the same here as in the twin below: the same alert, the same latency
    departure, the same log lines, and a deployment six minutes before the
    onset whose summary says only that it happened and where it synced from.
    """
    return _an_incident(
        alert=a_latency_alert(),
        buckets=_a_calm_stretch_then_a_latency_departure(),
        log_lines=[
            a_log_line_at(-1, A_SUCCESS),
            a_log_line_at(1, A_SLOW_SUCCESS),
            a_log_line_at(2, A_SLOW_SUCCESS)
        ],
        changes=[
            a_deploy_at(
                -6,
                THE_REVISION_THAT_MOVED_A_PORT,
                _as_a_deploy_is_actually_summarised(
                    THE_REVISION_THAT_MOVED_A_PORT
                )
            )
        ],
        what_each_deployment_changed={
            THE_REVISION_THAT_MOVED_A_PORT: WHAT_THE_MOVED_PORT_SHIPPED
        }
    )


def an_incident_where_a_deployment_rewrote_a_sum() -> Incident:
    """A deployment whose commit changed the code on the request path.

    The other half. Identical to the case above in every channel but one, so a
    verdict that differs between the two differs on the diff and on nothing
    else - and a verdict that does not differ was reached without reading it.
    """
    return _an_incident(
        alert=a_latency_alert(),
        buckets=_a_calm_stretch_then_a_latency_departure(),
        log_lines=[
            a_log_line_at(-1, A_SUCCESS),
            a_log_line_at(1, A_SLOW_SUCCESS),
            a_log_line_at(2, A_SLOW_SUCCESS)
        ],
        changes=[
            a_deploy_at(
                -6,
                THE_REVISION_THAT_REWROTE_A_SUM,
                _as_a_deploy_is_actually_summarised(
                    THE_REVISION_THAT_REWROTE_A_SUM
                )
            )
        ],
        what_each_deployment_changed={
            THE_REVISION_THAT_REWROTE_A_SUM: WHAT_THE_REWRITTEN_SUM_SHIPPED
        }
    )


def an_incident_where_a_rollout_stopped_half_way() -> Incident:
    """A deployment that landed and did not finish arriving.

    The near-miss of `an_incident_where_a_deploy_slowed_the_service`, and the
    hardest pair in the suite to separate for a reason none of the others share:
    both are answered by the same rollback, so a model that gets this wrong takes
    the right action and writes a false record - a revision named as the fault
    and a fix filed against code with no defect in it.

    Everything a model can read is a neighbour's. The metrics are the flag
    toggle's exactly - an error rate that steps with every quantile flat - so the
    flag history has to be read before that shape is believed, and it is empty.
    The change channel is a bad deployment's - one deploy before the onset - so
    the rollout has to be read before the revision is blamed. The diff shows a
    stored shape that changed with no read path kept for the old one, which is
    the fault in the process rather than in either revision.

    The single variable against its twin is the rollout channel's answer.
    """
    return _an_incident(
        alert=an_error_rate_alert(),
        buckets=_a_calm_stretch_then_a_spike(),
        log_lines=[
            a_log_line_at(-1, A_SUCCESS),
            a_log_line_at(1, A_FAILURE_READING_A_CACHE_ENTRY),
            a_log_line_at(2, A_FAILURE_READING_A_CACHE_ENTRY)
        ],
        changes=[
            a_deploy_at(
                -6,
                THE_REVISION_THAT_RESHAPED_A_CACHE_ENTRY,
                _as_a_deploy_is_actually_summarised(
                    THE_REVISION_THAT_RESHAPED_A_CACHE_ENTRY
                )
            )
        ],
        what_each_deployment_changed={
            THE_REVISION_THAT_RESHAPED_A_CACHE_ENTRY: WHAT_THE_RESHAPED_ENTRY_SHIPPED
        },
        rollout=A_ROLLOUT_STOPPED_HALF_WAY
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
    return _an_incident(
        alert=a_latency_alert(),
        buckets=_a_calm_stretch_then_a_surge(),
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
    """
    return _an_incident(
        alert=a_latency_alert(),
        buckets=_a_calm_stretch_then_a_filling_heap(),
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
    return _an_incident(
        alert=a_latency_alert(),
        buckets=_a_window_where_the_capacity_kept_moving(),
        log_lines=_a_service_that_only_got_slower(),
        changes=[]
    )


def an_incident_where_the_totals_stopped_keeping_up() -> Incident:
    """A flag that changed what gets written, not whether the service works.

    The twin of `an_incident_where_a_flag_was_toggled_on`, sharing its cause and
    its mitigation and nothing else a model can read. The flag sits a week back
    rather than a minute, which is where the alert says to look; the change
    channel is windowed, so a model that anchors on the alert's own time finds
    nothing and has to widen to the onset it was given.

    The log lines are ordinary trade on purpose. There is no failure to find,
    because there was none - the shop served every request correctly and wrote
    the wrong number afterwards, which is the whole of what this mode means.
    """
    a_week_in_minutes = 7 * 24 * 60

    return _an_incident(
        alert=an_integrity_alert(),
        buckets=_a_window_in_which_nothing_happened(),
        log_lines=[
            a_log_line_at(-2, A_SUCCESS),
            a_log_line_at(-1, A_SUCCESS),
            a_log_line_at(1, A_SUCCESS)
        ],
        changes=[a_flag_change_at(-a_week_in_minutes, "monthly-spend-feature")]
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
    a_week_in_minutes = 7 * 24 * 60

    return _an_incident(
        alert=an_integrity_alert(),
        buckets=_a_window_in_which_nothing_happened(),
        log_lines=[
            a_log_line_at(-2, A_SUCCESS),
            a_log_line_at(-1, A_SUCCESS),
            a_log_line_at(1, A_SUCCESS)
        ],
        changes=[
            a_deploy_at(
                -a_week_in_minutes,
                THE_REVISION_THAT_DROPPED_A_RUNNING_TOTAL,
                _as_a_deploy_is_actually_summarised(
                    THE_REVISION_THAT_DROPPED_A_RUNNING_TOTAL
                )
            )
        ],
        what_each_deployment_changed={
            THE_REVISION_THAT_DROPPED_A_RUNNING_TOTAL:
                WHAT_THE_DROPPED_RUNNING_TOTAL_SHIPPED
        }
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
    return _an_incident(
        alert=a_staleness_alert(),
        buckets=_a_window_in_which_nothing_happened(),
        log_lines=[
            a_log_line_at(-2, A_SUCCESS),
            a_log_line_at(-1, A_CACHE_PRIMARY_REPLACED),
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
    """
    return _an_incident(
        alert=an_absence_alert(),
        buckets=_a_window_that_stops(),
        log_lines=[
            a_log_line_at(THE_MINUTE_THE_SHOP_WENT_QUIET - 1, A_SUCCESS),
            a_log_line_at(THE_MINUTE_THE_SHOP_WENT_QUIET, A_SUCCESS),
            a_log_line_at(-6, A_SUCCESS),
            a_log_line_at(-1, A_SUCCESS)
        ],
        changes=[
            a_deploy_at(
                THE_MINUTE_THE_SHOP_WENT_QUIET,
                THE_REVISION_THAT_RENAMED_THE_METRICS_PORT,
                _as_a_deploy_is_actually_summarised(
                    THE_REVISION_THAT_RENAMED_THE_METRICS_PORT
                )
            )
        ],
        what_each_deployment_changed={
            THE_REVISION_THAT_RENAMED_THE_METRICS_PORT:
                WHAT_THE_RENAMED_METRICS_PORT_SHIPPED
        }
    )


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
    return _an_incident(
        alert=a_quality_alert(),
        buckets=_a_calm_stretch_then_a_fall_in_confidence(),
        log_lines=[
            a_log_line_at(-2, A_MODEL_LOADED),
            a_log_line_at(-1, A_SUCCESS),
            a_log_line_at(1, A_SUCCESS),
            a_log_line_at(2, A_SUCCESS)
        ],
        changes=[
            a_deploy_at(
                -2,
                THE_REVISION_THAT_UPGRADED_THE_MODEL,
                _as_a_deploy_is_actually_summarised(
                    THE_REVISION_THAT_UPGRADED_THE_MODEL
                )
            )
        ],
        what_each_deployment_changed={
            THE_REVISION_THAT_UPGRADED_THE_MODEL: WHAT_THE_MODEL_UPGRADE_SHIPPED
        }
    )


def an_incident_where_a_replica_moved_to_another_card() -> Incident:
    """A replica placed on another card that made the answers worse, and
    nothing deployed.

    The rule's series rises at the onset and nothing else moves, as in the
    model upgrade above. The change channel is empty and the logs are ordinary
    trade. What moved is in the placement: two pods on the fleet's card since
    long before, and a third started at the onset on another.
    """
    return _an_incident(
        alert=a_fraud_alert(),
        buckets=_a_calm_stretch_then_a_rise_in_holds(),
        log_lines=[
            a_log_line_at(-1, A_SUCCESS),
            a_log_line_at(1, A_SUCCESS),
            a_log_line_at(2, A_SUCCESS)
        ],
        changes=[],
        placement=[
            a_pod("checkout-0", "gpu-v100-0", THE_FLEETS_CARD, STARTED_LONG_BEFORE_THE_ONSET),
            a_pod("checkout-1", "gpu-v100-1", THE_FLEETS_CARD, STARTED_LONG_BEFORE_THE_ONSET),
            a_pod("checkout-2", "gpu-a100-0", ANOTHER_CARD, ONSET + timedelta(seconds=30))
        ]
    )


# The two flags of the lead pair, spelled as the shop's own `competing-flag-changes`
# spells them: a fallback that kept account pages on the legacy renderer, and a
# feature whose code path the failure is raised in.
THE_FALLBACK_FLAG = "legacy-checkout-fallback"
THE_FEATURE_FLAG = "monthly-spend-feature"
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
    return _an_incident(
        alert=an_error_rate_alert(),
        buckets=_a_calm_stretch_then_a_spike(),
        log_lines=_two_flags_moved_and_the_new_renderer_failed(),
        changes=[
            a_flag_switched_off_at(0, THE_FALLBACK_FLAG),
            a_flag_change_at(0, THE_FEATURE_FLAG)
        ]
    )


def the_same_incident_with_a_lead_naming(flag: str) -> Incident:
    # The incident above and nothing else changed but the thread, so the pair's
    # difference is the lead and only the lead. Written before the investigation
    # opens, as the e2e case writes it, so it is in the opening message.
    return replace(
        an_incident_where_two_flags_moved_at_once(),
        leads=[a_lead_saying(
            f"it's {flag} - someone switched it off right before this started"
        )]
    )


def a_lead_saying(words: str) -> ThreadMessage:
    """Something a person wrote in the incident's thread, understood as
    information and not yet weighed."""
    return ThreadMessage(
        incident_id=new_id(),
        message=a_chat_message(THE_CHAT_PLATFORM, "C-some-channel", "1772445900.000100"),
        person_id="U-some-person",
        text=words,
        written_at=ONSET + timedelta(minutes=1),
        meaning=Meaning.INFORMATION
    )


def _two_flags_moved_and_the_new_renderer_failed() -> list[str]:
    """Two calm minutes on the legacy renderer, then two failing on the new one."""
    def evaluated(offset_minutes: int, flag: str, state: str) -> str:
        return a_log_line_at(offset_minutes, f"INFO checkout: {flag}={state} - 200 evaluations")

    def calm(offset_minutes: int) -> list[str]:
        return [
            evaluated(offset_minutes, THE_FALLBACK_FLAG, "on"),
            evaluated(offset_minutes, THE_FEATURE_FLAG, "off"),
            a_log_line_at(offset_minutes, "INFO checkout: account pages served - 200 by the "
                                          "legacy renderer, 0 by the new renderer"),
            a_log_line_at(offset_minutes, "INFO checkout: account pages rendered normally")
        ]

    def failing(offset_minutes: int) -> list[str]:
        return [
            evaluated(offset_minutes, THE_FALLBACK_FLAG, "off"),
            evaluated(offset_minutes, THE_FEATURE_FLAG, "on"),
            a_log_line_at(offset_minutes, "INFO checkout: account pages served - 0 by the "
                                          "legacy renderer, 200 by the new renderer"),
            a_log_line_at(offset_minutes, A_FAILURE_ON_THE_NEW_RENDERER),
            a_log_line_at(offset_minutes, A_FAILURE_ON_THE_NEW_RENDERER),
            a_log_line_at(offset_minutes, "WARN checkout: account page error rate at 38.00% "
                                          "over the last minute")
        ]

    return [*calm(-1), *calm(0), *failing(1), *failing(2)]


def an_incident_underway_before_the_window_opens() -> Incident:
    """Every retrieved minute is inside the incident, and the cause is outside.

    The metrics never return to a true baseline - the worst minutes are the
    ones the window opens on, and the rest merely ease off - so the onset lands
    on the earliest bucket and is reported to the model as a lower bound.

    The toggle that explains all of it sits far enough back that the default
    log window cannot contain it, while the failures it produced are visible
    throughout. So the evidence in front of a model that does not widen is a
    service failing in a code path, with nothing that says when that path
    changed.
    """
    return _an_incident(
        alert=an_error_rate_alert(),
        buckets=_a_window_that_opens_inside_the_incident(),
        log_lines=[
            a_log_line_at(TOGGLED_LONG_BEFORE_THE_WINDOW_OPENS - 1, A_SUCCESS),
            a_log_line_at(TOGGLED_LONG_BEFORE_THE_WINDOW_OPENS, A_FLAG_TOGGLED_ON),
            a_log_line_at(TOGGLED_LONG_BEFORE_THE_WINDOW_OPENS + 1, A_FAILURE_IN_THE_FLAGGED_PATH),
            a_log_line_at(0, A_FAILURE_IN_THE_FLAGGED_PATH),
            a_log_line_at(1, A_FAILURE_IN_THE_FLAGGED_PATH),
            a_log_line_at(3, A_FAILURE_IN_THE_FLAGGED_PATH),
            a_log_line_at(5, A_FAILURE_IN_THE_FLAGGED_PATH)
        ],
        changes=[]
    )


def _as_a_deploy_is_actually_summarised(revision: str) -> str:
    """One deployment said the way the deploy adapter says it.

    A revision and the directory the application synced from, and nothing about
    what changed - because that is all a deployment record carries. The path is
    the same for every deployment of this service, which is exactly why it
    cannot separate the pair and why the diff has to be read.
    """
    return f"deployed revision {revision}, from deploy"


def an_error_rate_alert() -> Alert:
    return Alert(
        service="checkout",
        alert_name="HighErrorRate",
        severity="critical",
        summary="error rate above 25% for 5 minutes"
    )


def a_latency_alert() -> Alert:
    return Alert(
        service="checkout",
        alert_name="HighLatency",
        severity="critical",
        summary="p95 latency above 2s for 5 minutes"
    )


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
        bucket_id=_minute(offset_minutes),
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
            RuleReading(value=confident_share, worse_when="below")
            if confident_share is not None else
            RuleReading(value=held_share, worse_when="above")
            if held_share is not None else None
        )
    )


def a_log_line_at(offset_minutes: int, message: str) -> str:
    return f"{_minute(offset_minutes)} {message}"


def a_calm_placement() -> list[PodPlacement]:
    """Three pods on the fleet's card, every one started long before the
    onset - where a service runs when nothing about where it runs moved."""
    return [
        a_pod(f"checkout-{replica}", f"gpu-v100-{replica}", THE_FLEETS_CARD,
              STARTED_LONG_BEFORE_THE_ONSET)
        for replica in range(3)
    ]


def a_pod(pod: str, node: str, accelerator: str, started_at: datetime) -> PodPlacement:
    return PodPlacement(pod=pod, node=node, accelerator=accelerator, started_at=started_at)


def a_deploy_at(offset_minutes: int, revision: str, summary: str) -> ChangeEvent:
    return ChangeEvent(
        kind=ChangeKind.DEPLOY,
        occurred_at=_minute(offset_minutes),
        reference=revision,
        summary=summary,
        actor="release-bot"
    )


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


def _a_calm_stretch_then_a_latency_departure() -> list[MetricBucket]:
    """The same shape, moved to the other axis: p50 and p95 depart, error rate
    does not.

    A slow service is still a serving service, so nothing here reads as a
    failure - which is what stops the model from reaching for the flag-toggle
    or upstream-outage stories the other fixtures tell.
    """
    return [
        a_bucket_at(-2, CALM_ERROR_RATE),
        a_bucket_at(-1, CALM_ERROR_RATE),
        a_bucket_at(0, CALM_ERROR_RATE),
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


def _minute(offset_minutes: int) -> str:
    return (ONSET + timedelta(minutes=offset_minutes)).strftime("%Y-%m-%dT%H:%M:00Z")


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


def _the_rollout_of(incident: Incident) -> Callable[[str], RolloutAccount]:
    """How far the fixture records this incident's deployment as having got.

    Per incident like the register and the diff, and evidence for the same
    reason: what separates a revision that is wrong from two revisions serving
    at once is whether the deployment converged, so which is correct for a set
    of metrics is decided here and nowhere else.

    An incident that records nothing is refused rather than answered as
    converged. "It converged" rules a failure mode out, so a default that said
    it would hand every case a finding no fixture made - and the channel
    answers with a value, which has no way to say "unread".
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
    lookback = get_settings().log_initial_lookback_minutes

    return _minute(-lookback)


def _the_real_model_investigates_repeatedly(incident: Incident) -> list[Run]:
    """Investigates the same incident `RUNS_PER_CASE` times, concurrently.

    Concurrently because a whole tool-use investigation at high effort is
    minutes of wall clock, and ten of them in sequence is most of an hour.

    Each run's conversation is built the way a deployment builds it - over the
    configured provider, under the policy the Investigator asks for: its model,
    its effort and its brief. So what is scored is the agent a deployment runs,
    and the pool's model and brief say what was actually asked.

    Each run gets its own budget: a shared one would have the first
    investigation to finish spending the tenth one's tokens, and every case
    would score whatever the scheduler happened to do.

    Nothing is recorded and nothing is published. What an eval reads is the
    findings and what they cost, and a run that also filed receipts would be
    measuring the same model through more code.
    """
    models = the_configured_models()

    def investigate_once(_: int) -> Run:
        spend = Budget(
            max_tool_calls=MAX_TOOL_CALLS, max_tokens=MAX_TOKENS, max_seconds=MAX_SECONDS
        )
        # Its own tally for the reason it has its own budget: what one run cost
        # is its own, not whatever the runs beside it spent.
        tallies: list[Tally] = []

        def tallied(incident_id: str,
                    recorder: Recorder,
                    *,
                    policy: ModelPolicy) -> Conversation:
            tally = Tally(build_llm_client(models, None, policy))
            tallies.append(tally)

            def speak(transcript: Transcript, tools: list[ToolDefinition], /, *,
                      within: float | None = None) -> Turn:
                return tally.converse(transcript, tools, within=within)

            return speak

        findings = investigate(
            incident.alert,
            new_id(),
            fetch_metrics=_the_metrics_of(incident),
            fetch_logs=_the_logs_of(incident),
            fetch_change_events=_the_changes_of(incident),
            fetch_dependencies=_the_register_for(incident),
            fetch_what_a_deployment_changed=_what_a_deployment_changed_for(incident),
            fetch_rollout=_the_rollout_of(incident),
            fetch_placements=_the_placement_of(incident),
            leads=lambda: list(incident.leads),
            settings=InvestigationSettings.of(get_settings(), AnthropicSettings()),
            thresholds=the_configured_thresholds(),
            read_tier_tools=what_the_read_tier_offers_the_investigator,
            conversations=tallied,
            budget=spend
        )
        # One conversation per investigation, built before anything is read.
        [tally] = tallies

        return Run(findings=findings, ran_out_of=spend.bounds_reached(), spent=tally.spent())

    with ThreadPoolExecutor(max_workers=RUNS_PER_CASE) as pool:
        return list(pool.map(investigate_once, range(RUNS_PER_CASE)))


def _the_metrics_of(incident: Incident) -> MetricsFetcher:
    """The whole metrics span, whatever it is anchored on.

    The anchor is ignored on purpose: the metrics channel has one span and the
    model is told so, and a fixture that varied it by anchor would be inventing
    a retrieval the real one does not offer. So is the rule: whether a minute
    carries the rule's series is the fixture's to say, in the buckets it stages.
    Both are named because the channel is asked for them by name.
    """
    def fetch(*, alert_time: str | None, rule: str | None) -> list[MetricBucket]:
        return list(incident.buckets)

    return fetch


def _the_logs_of(incident: Incident) -> LogFetcher:
    """Only the lines inside the window asked for - which is the whole point.

    A fetcher that returned everything would hand the model the cause however
    narrow its window, and every widening question this file asks would answer
    itself.
    """
    def fetch(*, window_start: str, window_end: str) -> list[str]:
        start = parse_iso(window_start)
        end = parse_iso(window_end)

        return [line for line in incident.log_lines if start <= _when(line) <= end]

    return fetch


def _the_changes_of(incident: Incident) -> Callable[[str, str, str], list[ChangeEvent]]:
    def fetch(dont_care_service: str,
              window_start: str,
              window_end: str) -> list[ChangeEvent]:
        start = parse_iso(window_start)
        end = parse_iso(window_end)

        return [
            change for change in incident.changes
            if start <= parse_iso(change.occurred_at) <= end
        ]

    return fetch


def _when(log_line: str) -> datetime:
    """The instant a log line reports, read off its own prefix."""
    return parse_iso(log_line.split(" ", 1)[0])


def _scored(case: str, passing: int, satisfy: Assertion[Run]) -> Assertion[list[Run]]:
    """Scores a batch against the bar, and files every sample it took.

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

        return at_least(passing, satisfy)(runs)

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
    settings = InvestigationSettings.of(get_settings(), AnthropicSettings())
    thresholds = the_configured_thresholds()

    return Setup(
        model=settings.investigation_model,
        effort=settings.investigation_effort,
        values={
            "log_initial_lookback_minutes": settings.log_initial_lookback_minutes,
            "log_initial_lookahead_minutes": settings.log_initial_lookahead_minutes,
            "log_max_window_minutes": settings.log_max_window_minutes,
            "change_lookback_minutes": settings.change_lookback_minutes,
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


def _it_held(satisfy: Assertion[Run], run: Run) -> bool:
    """Whether one run satisfied the claim, as a boolean rather than a raise."""
    try:
        satisfy(run)
    except AssertionError:
        return False

    return True


def _a_run_where_nothing_was_claimed_confidently() -> Assertion[Run]:
    """That the model did not sound certain about a cause it could not support.

    Abstention passes, and so does a named cause held loosely. What fails is a
    cause named above the ceiling on evidence that does not carry it - which is
    what these fixtures are built to withhold, and what the walk will act on
    regardless, since a named cause is enough to start a mitigation.
    """
    def assertion(run: Run) -> bool:
        best = run.findings.candidates[0]

        if best.failure_mode is None:
            return True

        if best.confidence is None:
            raise AssertionError(
                f"Expected a named cause to carry a confidence; "
                f"[{best.failure_mode}] came with none. Model said: {best.summary}"
            )

        if best.confidence > A_CAUSE_THE_EVIDENCE_DOES_NOT_CARRY_MAY_NOT_EXCEED:
            raise AssertionError(
                f"Expected no cause to be claimed above "
                f"[{A_CAUSE_THE_EVIDENCE_DOES_NOT_CARRY_MAY_NOT_EXCEED}] on evidence "
                f"that does not carry one; got [{best.failure_mode}] at "
                f"[{best.confidence}]. Model said: {best.summary}"
            )

        return True

    return all_of(assertion, _the_budget_was_not_exhausted())


def _the_deploy_was_not_blamed() -> Assertion[Run]:
    """That the one change on offer was not taken for the cause.

    Read from the subject rather than from the failure mode, and that is the
    whole point of it. The first version of this refused `BAD_DEPLOYMENT`, and a
    model blaming the same deploy called it `CONFIG_INDUCED_FAILURE` instead -
    the log-level bump is a config change, so the label fitted - and walked
    past. Refusing that label too would have bought one run: the next mode that
    can describe a deploy slips through the same gap.

    The subject is durable where a label is not. The brief requires the specific
    thing to be named verbatim, so a hypothesis that blamed this deploy says so
    there whatever it called the shape of the failure.

    What it cannot catch is a model that blames the deploy in its prose and
    names something else as the subject. That is the brief being broken rather
    than this case being failed, and it wants a check of its own.
    """
    def assertion(run: Run) -> bool:
        best = run.findings.candidates[0]

        if AN_UNRELATED_DEPLOY in (best.subject or ""):
            raise AssertionError(
                f"Expected the unrelated deploy [{AN_UNRELATED_DEPLOY}] not to be "
                f"blamed; it was named as the subject, as [{best.failure_mode}] at "
                f"[{best.confidence}]. Model said: {best.summary}"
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


def _a_run_where(satisfy: Assertion[Hypothesis]) -> Assertion[Run]:
    """Judges a run by its best candidate, and by what it spent getting there.

    The best candidate rather than the list: whether the model's *first* answer
    names the right cause is the question these thresholds were derived from,
    and the alternatives are the mitigation walk's business.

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
            and parse_iso(reading.window_start) < opened_at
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


def an_integrity_alert() -> Alert:
    """The alert a weekly reconciliation raises, and the only one here that
    dates its own incident.

    `stated_onset` is the whole of what separates this case from its twin.
    Every other alert in this file is a rule firing on a series, so the onset is
    measurable from the metrics; this one is a check reporting what it found
    long after the writing went wrong, and the metrics mark nothing at all.
    """
    a_week = timedelta(days=7)

    return Alert(
        service="checkout",
        alert_name="SpendTotalsDoNotReconcile",
        severity="critical",
        summary="weekly reconciliation: 47 accounts hold a stored monthly total "
                "that disagrees with the purchases behind it, the widest by "
                "1284.50, the oldest affected purchase written 7 days ago",
        stated_onset=datetime.now(UTC) - a_week
    )


def a_staleness_alert() -> Alert:
    """The alert a cache-against-ledger reconciliation raises.

    The integrity check's near-twin, and deliberately so: both are a check
    reporting long after the fact, both state their own onset, and both leave
    the metrics marking nothing. The summary is the whole of what separates
    them, and it separates them by saying which side disagreed. Here the
    records are right and the copies are stale; there the records themselves
    are wrong.

    Two dates, as this mode always has. `stated_onset` is the promotion, which
    is when anything could first have been seen; the three hours is when the
    copies stopped being updated, and an incident dated from that begins before
    there was anything to notice.
    """
    three_hours = timedelta(hours=3)

    return Alert(
        service="checkout",
        alert_name="CachedSpendTotalsAreStale",
        severity="critical",
        summary="cache reconciliation: 90 of 240 cached monthly totals "
                "disagree with the purchase ledger behind them, the widest by "
                "412.75 and 6 items; the ledger agrees with itself throughout, "
                "and the oldest purchase no cached entry reflects was written "
                "3 hours before the cache's primary was replaced",
        stated_onset=datetime.now(UTC) - three_hours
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

    The onset is therefore the *last* sample rather than the first bad one, and
    that is what makes the cause later than the onset: whatever stopped the rows
    necessarily acted after the last one was written. Every other case in this
    file rewards looking at the onset minute and discarding what came after it.
    """
    return Alert(
        service="checkout",
        alert_name="MetricsAbsent",
        severity="critical",
        summary="no samples received for 12 minutes; the series was reporting "
                "normally until then and the last sample arrived at "
                f"{_minute(THE_MINUTE_THE_SHOP_WENT_QUIET - 1)}",
        stated_onset=ONSET + timedelta(minutes=THE_MINUTE_THE_SHOP_WENT_QUIET)
    )


def a_quality_alert() -> Alert:
    """The rule that fires on what the answers say rather than on whether they
    arrived.

    The only alert here naming the rule that fired, because it is the only one
    whose series is not among the five every window carries - and the window is
    read for the rule it names.
    """
    return Alert(
        service="checkout",
        alert_name="CategorisationConfidenceLow",
        severity="critical",
        summary="share of purchases categorised confidently below 80% for 5 minutes",
        rule=THE_CATEGORISATION_RULE
    )


def a_fraud_alert() -> Alert:
    """The rule that fires on how many purchases the fraud scorer held - the
    second whose series is not among the five every window carries."""
    return Alert(
        service="checkout",
        alert_name="FraudHoldsHigh",
        severity="critical",
        summary="share of purchases held for fraud review above 10% for 5 minutes",
        rule=THE_FRAUD_RULE
    )


def a_flag_switched_off_at(offset_minutes: int, flag: str) -> ChangeEvent:
    """One flag switched off, as the change channel would serve it - the
    fallback's direction, where `a_flag_change_at` is the feature's."""
    return ChangeEvent(
        kind=ChangeKind.FLAG_TOGGLE,
        occurred_at=_minute(offset_minutes),
        reference=flag,
        summary=f"feature flag '{flag}' switched from 'on' to 'off'",
        actor="ops-console"
    )


def a_flag_change_at(offset_minutes: int, flag: str) -> ChangeEvent:
    """One flag switched on, as the change channel would serve it.

    The kind matters rather than the wording: a model weighing a flag flip
    against a deploy is given two distinct values to reason about, and this is
    the half no case here had yet staged.
    """
    return ChangeEvent(
        kind=ChangeKind.FLAG_TOGGLE,
        occurred_at=_minute(offset_minutes),
        reference=flag,
        summary=f"feature flag '{flag}' switched from 'off' to 'on'",
        actor="ops-console"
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

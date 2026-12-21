# Argus - Autonomous Incident Response Agent
### Project Spec & Architecture (v1)

> Unified spec: product requirements and technical design in one doc. All `§N` refer to sections of this document.

---

## 1. Problem Statement

Production systems generate more alerts than humans can triage. Today an on-call engineer reads the alert, correlates it with recent changes (deploys, flags, config), forms a hypothesis, mitigates, finds root cause, fixes it, and documents it - slow and inconsistent across engineers.

**Argus** receives an alert via webhook and runs this workflow autonomously: investigate, mitigate what it is pre-authorised to mitigate, propose a code fix, report status live (Slack/email), and produce a postmortem once resolved - escalating to a human when it can name no cause or has nothing left it may try.

Argus is not "a chatbot with tools": it reasons under uncertainty, takes real actions against production, tracks its own hypothesis history to avoid repeating failed attempts, and knows when to stop and hand off.

## 2. Scope

Argus runs against a self-contained **Target Service and Target Environment** that we build and control (§15), not real production. This is deliberate:

- Safe to demo - no real rollback/deploy risk.
- Evaluable - we control ground truth (§21).
- Realistic in interface - exposes the same *kind* of APIs real infra would (metrics query, log fetch, feature-flag service, deploy/CI, a git repo for branches/PRs); swapping in real infra later wouldn't change Argus's code (§12).

**In scope:**
- Webhook ingestion of an alert
- Log/metrics querying and correlation with recent changes
- Root-cause hypothesis generation and testing (ReAct loop)
- Generic mitigation (flag toggle, service restart, configuration rollback, scaling out, pinning an autoscaler, holding a deployment to one accelerator card)
- Code-level root cause search + PR generation (agentic search over the Target Service codebase, behind a seam that also admits RAG)
- Slack integration: understanding what a person writes in an incident's thread, and reporting an incident as it happens - a thread per incident in a war-room channel
- Persistent memory: per-incident state + cross-incident knowledge base
- Postmortem + executive summary generation (with cost estimation)
- Escalation to a human when no cause is named or nothing is left it may try
- An incident view to watch a live incident and browse the history

**Out of scope:**
- Real production infrastructure integration
- Fully autonomous PR merging (always needs human approval, §13)
- Guaranteeing root-cause correctness (accuracy is rigorously evaluated; perfection isn't guaranteed)

## 3. Goals & Success Criteria

| Goal | Success criterion |
|---|---|
| Detect & triage fast | Median time-to-first-hypothesis < 60s (Target Environment) |
| Correct mitigation | ≥ 80% correct mitigation on single-cause benchmark scenarios |
| Root cause accuracy | ≥ 70% correct root cause across benchmark suite |
| Safe autonomy | 0 actions outside the declared set of generic mitigations without human approval, across all test runs |
| Useful documentation | Postmortem has timeline, root cause, actions taken, what the incident cost the business as a stated estimate, and what it cost in engineer minutes and tokens as measurements, for 100% of resolved incidents |
| Know its limits | Escalates (rather than loops or guesses) on scenarios designed to be unsolvable |

## 4. Design Principles

1. **State lives in structured data, not an LLM's context.** Incident state, hypotheses, and actions are DB rows, never a reconstructed chat log. The delegates read this state and propose changes; the Orchestrator is the sole writer (§7.1).
2. **Every mutating action is tiered before it's taken.** The tier (read-only / generic mitigation / outside the declared set / escalate) is checked by the Orchestrator before dispatch - never left to agent convention. What admits an action is membership of a declared set, not whether it can be undone (§13).
3. **Agents are stateless function callers**: a prompt + scoped tools + an LLM call, invoked by the Orchestrator with the relevant incident-state slice. No agent holds its own memory.
4. **Every external integration is a port with a swappable adapter.** Where a standard exists, the adapter implements it; otherwise Argus defines its own minimal interface and ships one adapter for the demo.
5. **Tests are a human-owned contract; code is what AI coding agents write against it.** This boundary is enforced structurally, not by convention.
6. **Everything is replayable.** Every external call (LLM, tool, MCP) is logged to `REPLAY_LOG` (§11.1) with enough detail to replay deterministically, so benchmark runs don't re-spend tokens or re-hit real systems.
7. **HTTP is a boundary concern, not a domain concern.** All external HTTP (webhook, incident view, config API) is owned by one module, the Web Application (§7.9). Every other module - including the Orchestrator - is reached only as an in-process call.
8. **What Argus did is recorded as it happens.** Components publish typed incident events as they work - an agent invoked, a retrieval requested and what it returned, an onset detected, a hypothesis formed, an action taken, a status changed - and one subscriber persists them per incident, in order (§11.1), leaving the single-writer rule (§7.1) intact. A publisher is one injected collaborator, publishing cannot fail the work it describes, and every reader of what an incident did (§7.7) reads that stream rather than re-deriving the story from its conclusions.

## 5. Terminology

- **Argus** - the system itself: the Web Application (`web_app`, its only HTTP surface, §7.9), the Orchestrator and the parts it delegates to, the incident view `web_app` serves, the Backoffice, and the tool servers connecting them to the outside world.
- **Target Service** - the app Argus watches: a real, small, runnable app in its own repo (`argus-target-service`), with real feature-flag checkpoints and a real test suite.
- **Target Environment** - everything the Target Service is wired to for a given deployment: flag backend, metrics backend, deployed-commit state. Self-hosted instances for the demo; nothing about Argus changes if these are swapped for real infra later (§12).
- **Scenario control** - a Target Service module that seeds a known incident cause (or none) and reactively decides whether the anomaly is resolved, used by both a demo UI and the benchmark harness (§15.2).

There's no separate "Sandbox" - what might informally be called that is just the Target Service plus its Target Environment, above.

## 6. System Architecture Overview

```mermaid
flowchart LR
    subgraph Real["Real external systems (configured, not hardcoded)"]
        SLK[Slack workspace]
        MAIL[Email recipients]
        GH[argus-target-service repo]
    end

    subgraph TargetEnv["Target Service + Target Environment (self-hosted for the demo)"]
        TS[Target Service<br/>business logic + scenario control + log query API]
        FLAGS[Flag backend<br/>Unleash]
        METRICS[Metrics backend<br/>Prometheus, fed by OTel Collector]
    end

    subgraph Argus["Argus"]
        WEB[web_app]
        ORCH[Orchestrator - LangGraph]
        AGENTS[Delegates - two agents among them]
        MCPS[MCP tool servers]
        RELAY[Relay - follows the event log]
        INTENT[Intent Reader - understands what people write]
        MEMORY[Deliverer - fills long-term memory]
        PG[(Postgres)]
        QDRANT[(Qdrant)]
        VAULT[(HashiCorp Vault)]
        BO[Backoffice]
    end

    TS -->|webhook on alert| WEB
    WEB -->|invoke entrypoint, in-process| ORCH
    ORCH <--> AGENTS
    AGENTS <--> MCPS
    MCPS -->|HTTP: fetch log| TS
    MCPS <--> FLAGS
    MCPS <--> METRICS
    MCPS <--> GH
    SLK -->|a reply in a thread, a press| WEB
    RELAY -->|posts what a human hears| SLK
    INTENT -->|classifies what was written, offers| PG
    INTENT -->|who a person is| SLK
    RELAY -->|postmortem, exec summary| MAIL
    ORCH -->|similar past incidents| QDRANT
    MEMORY -->|what was tried, and what it was worth| QDRANT
    MEMORY -->|reads what walks filed| PG
    MCPS -->|nearest passages| QDRANT
    ORCH <--> PG
    RELAY -->|reads the event log| PG
    MCPS -.->|read secrets| VAULT
    WEB <--> PG
    BO -.->|register config| WEB
    BO -.->|writes secrets| VAULT
```

**Backend:** `web_app` as the single HTTP entrypoint (§7.9), the Orchestrator + its delegates (in-process), Postgres for incident state, Qdrant for long-term memory (§11.2) and the repository index (§11.5), and the Target Environment (flags, metrics, logs).

**Frontend:** the incident view the Web Application serves (§7.7) plus a separate Backoffice admin surface (§7.8, §14) - neither reaches Postgres or Qdrant with SQL of its own.

## 7. Component Architecture

### 7.1 Orchestrator

A **LangGraph `StateGraph`** whose nodes are the delegates below; typed state (`IncidentState`, Pydantic) mirrors the Postgres schema (§11.1). Edges are conditional functions implementing the incident FSM (§10) - the graph defines the legal transitions, and code picks among them from what the delegates found; no model chooses an edge. LangGraph's Postgres checkpointing gives incident-level durability for free: on restart it resumes from the last checkpoint. The state's work is grouped by what it is about - the candidates and which is under test, what each round reads afresh, what the rounds have learnt, the action in flight, and how the search for a mitigation ended, as one of its endings - and no group has a default, so a checkpoint that lacks one fails to load rather than resuming with an empty walk, and its run is settled as any run that fails before an ending is. A worker taking an incident up marks it with the shape its release saves a walk's state in (`WALK_STATE_SHAPE`, kept as `INCIDENT.walk_shape`), before it reads the state or the walk does anything, and the mark is never lowered: a worker that meets an incident walked in a later shape than it knows leaves it as it is for a worker of the newer release (`NewerShape`, §11.1), where reading it would fail at a word it does not know, or drop a field it does not know and save the walk back without it. The number goes up with every field the state gains or loses, every value one of them could not hold before, and every step the walk gains or renames. It guards an older worker from a newer state and not the other way round, since nothing brings an older state up before LangGraph loads it: a new field has a default unless a walk saved without it is meant to fail, a value is taken away only once no saved walk can hold it, and a step is renamed or taken away only once no saved walk can be waiting at it. A walk waiting at a step its worker's graph does not have is one LangGraph returns from having run nothing, so a walk that returns with its incident at no ending fails its run, and a person is given the incident, rather than the run being settled as finished.

No HTTP surface of its own. `web_app` (§7.9) calls its intake in-process after validating the webhook, and that call creates the incident and queues its walk; the graph itself is invoked by a **worker process**, which takes queued runs one at a time. An investigation therefore outlives the request that announced it - it survives the caller hanging up, and it survives `web_app` restarting - which is what makes the checkpointing above worth having: a run whose worker stopped is claimed by the next one and continues from the state already recorded, rather than beginning again.

A run is claimed with a lease. One worker walks a given incident, a second finds nothing to take, and a run whose holder stopped renewing becomes claimable again - resumed from the incident's checkpoint at the node it stopped in, never walked from the start - and inside the mitigation node, from the step its action's row records, each step read back from the estate before anything is written again (§11.1). A walk the model could not answer for now - a rate limit, an overload, a server error, a dropped connection, but not the spending cap on the model's API - is requeued the same way, to be taken again after a minute and then five, three tries in all: the incident stays where the walk had taken it, and nothing is put back. A withdrawal ends the wait at once, since putting back what the walk changed asks nothing of what the walk was waiting for; a resolution keeps it, since the write-up that follows needs the model. A walk that meets a row written by a newer Argus (§11.1) is requeued the same way: during an upgrade workers of both releases claim runs, and the newer one reads what the older cannot. A put-back that meets one is requeued so too, and keeps its wait though the incident is withdrawn. Any other failure - an incident whose row nobody can read among them - and the last try, is recorded against its run with the reason, so an incident nobody is working on is distinguishable from one still being investigated - except a last try that reaches the write-up or the synopsis, where a model out of reach ends that step rather than the run: the incident gets its postmortem, saying what it fell short of and why, and its synopsis, without an overview and saying why (§7.6) - or one on which Code-Fix cannot reach the model, or meets a fix claim a newer Argus wrote, where the step says the fix could not be proposed and the walk goes on to the write-up. Before the walk reached an ending, the incident is also escalated and its changes put back; after an ending of the walk's own - the write-up failing on a mitigated incident - it is left as the walk left it.

Every claim moves the run's epoch on, and a worker writes only for the claim it holds. Each connection it opens carries that claim as its fence, and every table but the queue refuses a write whose claim the run has since moved past. While the write is open the run's row is share-locked, so the run is not taken back under it. A worker paused past its lease therefore wakes to find its next write refused, and it stops: nothing settled, escalated or put back. It need not wait for a write to learn this: between model turns, the walk asks whether its claim is still the run's, so it stops before paying for another turn. The write tier holds a change to the same rule. Each call a worker makes to it carries the claim the worker holds, and a change is made only while that claim still holds the run, which stays held until the change is done. A change for a claim the run has moved past is refused as a lost run; a change that names no claim, or whose run cannot be asked after, is refused plainly. A change asked while another for its run is still being made is refused without saying what it left, since the change asking may be the first one asked again, and the walk escalates. The run is held by the session rather than by a transaction, so a change in progress holds back no incident's account. A read is answered without asking after the run. A worker's connection that names no claim is refused as well. Processes that walk no run (the web application, the relay, the deliverer of long-term memory, the schema job) write freely. LangGraph's checkpoint tables are part of the schema the job applies, and are fenced like the rest.

A step's writes stand or fall with its checkpoint. LangGraph checkpoints a step once it returns, so a step interrupted - a worker that stopped inside it, or a model it could not reach - runs again from its start, and what it wrote the first time it would write again. So every step is numbered (`IncidentState.steps`, counted by the wrapper every node runs in and carried in the checkpoint), every line it publishes and every candidate it forms carries its number, and a step about to run first takes back what its interrupted attempt wrote under the same number. It does so after asking whether a person has ended the incident and just before the node runs, so a step that ending stops keeps its interrupted attempt's account - the change it made, or the write-up stored beside its line. What is taken back is the account and the candidates. An action's claim is kept, since it is a change in the world the step resumes from (§11.1), and so is Code-Fix's claim of its fix, and so are the calls already paid for. Long-term memory's filing and a lead's weighing are written over by the second attempt. The postmortem and the synopsis are one row per incident, replaced by a second attempt. Code-Fix's step is taken back like every other: its branch and draft pull request are changes in the world, so it claims its fix before writing either (§7.4), and a second attempt writes the claimed fix again rather than asking the model for another patch the branch would refuse - finding the branch and the pull request the first attempt made, and saying so in its own line. Where anything was taken back, the step says so in the same write (`step-run-again`), opening the second attempt's account: the page reads that account alone, and a thread that already heard the first attempt hears why the step is told again (§7.5).

Responsibilities:
- Create the `Incident` row and queue its run, called by `web_app`.
- Walk a claimed run's graph, in the worker, and record how the run ended.
- Run the tier-gate node (§13) before any mutating tool call reaches an MCP server.
- Own the escalation decision (the round budget, and whether the investigation named anything left to try).
- Fix the order candidates are tried in, from what long-term memory says was tried on incidents like this one (§11.2).
- Sole writer of all incident-domain Postgres state (`Incident.status`, `HYPOTHESIS`, `ACTION`, §11.1) - delegates propose changes, the Orchestrator persists them, pairing every state mutation with the `INCIDENT_EVENT` that accounts for it, written on the same connection (§10, §11.1).

### 7.2 Investigator agent

Runs the ReAct loop (§9, §8). Tools: the six retrieval channels of §16 - metrics, logs, change events, the service register, what a deployment changed, and whether a deployment converged - all from `argus-read-mcp` (§12.1). Long-term memory is not among them: what it holds is what was *done* about earlier incidents, which is not a hypothesis and which this agent could not act on (§11.2). Nothing from `argus-write-mcp` is bound to this node.

What people tell the incident reaches it as **leads**: messages in the incident's thread the Intent Reader understood as something Argus may not know (§7.5a), read from the incident's record rather than from Slack (§11.1). Leads already written are in the opening message, labelled `L1`, `L2`, … in the order written; one written while the loop runs rides on the next tool result, between two turns and never inside one, so it reaches the model on the turn after it is understood. Within one investigation each lead is shown once.

A lead is weighed, never obeyed: a person can be wrong, and a lead acted on against the evidence is Argus doing what it was told rather than what it found. The model weighs each one it is shown with `weigh_lead`, offered from the turn the first lead appears, as **supported** (something it read agrees - evidence like any other), **refuted** (something it read contradicts it - never acted on) or **unverified** (nothing read bears on it - it may still be a candidate, at the confidence the evidence leaves it, and passes the tier gate like any other). A weighing counts for an answer only when it is made in the same turn as that answer: one made a turn earlier is a reading the answer can have moved on from, and the person who wrote the lead is told its reason beside the answer. So `final_answer` is refused while a lead it was shown is not weighed in its turn and the budget leaves a turn to weigh it in, and an answer sent back for anything else takes its weighings back with it. On the last turn a refusal could only end the investigation undetermined, so the warning that it is the last asks for every lead weighed in it, and an answer given there without a weighing beside it is taken with the lead unweighed rather than with a reason never weighed against that answer. Where what the model read fits two explanations, a lead it supports decides which ranks first, and the model is told why a failure's own location does not settle it: the line an error is raised at shows where the failure surfaced, not which change exposed it. A lead naming a change the records show did not happen is refuted. Measured on Sonnet 5.5 at the configured effort with the investigator eval, ten samples a case (2026-12-05, `tests/eval/results/investigator.tsv`: the shipped wording's rows under 502ae349, every other wording's under 9f2a0bad plus the diff `texts/<id>.diff` holds, and the mid-investigation baseline under d21fcc76): without these words, a right lead in the thread moved the ranking in none of ten, whether written mid-investigation or before it opened, and a wrong lead was refuted in nine of ten. With them, the lead written mid-investigation ranked first in nine of ten, the one written before in six, and the wrong lead was refuted in ten of ten. The two halves are measured apart: the tie-break alone, without the reason, moved neither right lead at all, and without the refuting sentence the wrong lead was refuted in four of ten. Two other placements were measured and are not done: the tie-break in `weigh_lead`'s description held the lead written mid-investigation at seven of ten and the one written before at four, and restating a lead from the opening message beside the first read's results held the one written before at seven, under its nine-in-ten bar. The words ship by the rule fixed before those runs: a variant replaces them only if every lead case holds its bar, and none did - so the lead written before stands at six of ten, short of its bar, by decision. The reason is shaped by flag incidents, and every case it moved is one. One held-out case - a deployment rewriting the very line that raises, in the minute a flag a person names was switched on - ran once and measured nothing: its fixture logged the deployment's own minute as clean with the flag off, so all ten answers named the flag from that timeline, the better-supported reading, with no tie for a lead to break. Corrected, it is not run again. The measurement of this wording is closed (2026-12-05): its reach beyond flag incidents is accepted as unmeasured, and no further run of it is planned. A lead weighed twice keeps the later standing, and a round after a refuted mitigation shows each lead with its earlier standing and asks again. The standings come back with the findings however the investigation ends, and the walk writes each to the lead's record before announcing it (§7.5). An incident nobody wrote about sends exactly the requests it would otherwise: the section, the tool and the refusal exist only once a lead does.

### 7.3 Mitigator

Takes the candidate under test - a named cause, which is what admits a mitigation (§10) - and proposes a generic mitigation: revert a flag, restart a service, return an application to the revision it was running before, scale a deployment out, hold one still by raising its autoscaler's floor to the ceiling somebody declared for it, discard the cached entries the evidence named, or hold a deployment's pods to the accelerator card its earlier replicas ran on - all from `argus-write-mcp` (§12.1). The pin to a card is aimed at the alerting service, and the card it holds the pods to comes from a recorded reading rather than from the hypothesis: it is worked out from where the pods ran at the onset (§9), never from a read made when acting, because what the platform says once the incident is under way is the very thing in question. The autoscaler pin is aimed at a controller rather than at a state, which is what separates it from the three before it: a deployment whose size a controller keeps re-deciding cannot be mitigated by setting that size, because the count Argus writes is re-derived within a sync period. The discard is the only one addressed by something no agent could work out: an entry in a store is reached by a key, a key's format belongs to whoever wrote the store, so the addresses come from the evidence that found them and Argus composes none. Which mitigation answers which cause is a fact about Argus rather than a judgement made per incident, so it is a lookup from the named failure mode - and, for the one mode that names damage rather than its cause, from the change the record holds at the onset; whether Argus may then take it unasked is a different question, asked of the declared set by the Orchestrator's gate node (§13). Afterward it re-queries the same metrics/logs - or, for an alert from a rule watching a series, reads that rule (below) - and returns a `confirmed`/`refuted` verdict; the Orchestrator writes the resulting `ACTION.outcome` and `HYPOTHESIS` update (§7.1).

The lookup is many-to-one, and the two deployment modes are where that shows. A revision carries the code and the configuration it shipped with, so the platform's rollback is one operation over both: a value deployed into a broken state and new code that broke it are answered by the same action. They remain two modes because a mode classifies what broke rather than what is done about it - what separates them is the account the incident gives and the fix left afterwards, a values file for one and the service's source for the other.

One mode names the damage rather than what did it. Silent data corruption says the shop wrote wrong figures, and wrong figures are written by a flag somebody turned on as readily as by a revision somebody deployed. So the mode chooses the family of answers - undo the change - and the candidate names the member, checked against the record: the flag revert where it named a flag the flag history records changing, the rollback where it named a revision the platform recorded deploying - or a file, or a setting in one, that exactly one recorded deploy made by the end of the onset changed, its diff naming the file among those it changed, the rule the write-up names what carried a file by - and nothing where it named none of these. Neither is a default, and neither is the record's lone change: the walk reads the histories over a window of its own, so a change it alone holds can be one the Investigator never saw, and undoing it would act on a cause nobody weighed - a rollback recommended for it sends a person to undo somebody else's work for a fault it may not have caused. A flag-toggle candidate is held to the same rule: no flag named, no revert. Where the candidate does name its change and no record holds it - neither history, nor a diff read naming it among the files a deploy changed - the gate says so - the change is not in the record of what changed, so undoing it is left to a person - rather than that nothing was proposed, which reads as Argus having no mitigation for a flag.

*Which* mitigation comes from the cause; *what it acts on* comes from the evidence that names a thing rather than describes one. A flag revert is addressed to the flag the provider recorded changing, confirmed against the candidate that blamed it; a deployment rollback is addressed to the application, and to nothing finer - which revision it returns to is the platform's to resolve, because nothing above that port holds a deployment history to choose from and a commit found in a diff is not necessarily a revision the application ever ran. None is addressed to the candidate's `subject`, because a subject is never an address: where it names a flag or a revision it is compared against the record to say which change was blamed, and the address comes from the record or the alert; otherwise it describes a fault rather than naming anything a platform can be asked to act on.

A restart is addressed to a service, and which service depends on what failed. Where the fault is in the service that was paged, the alert names it. Where the fault is in something that service calls, the alert cannot: the shop is failing its users and nothing is wrong with the shop, so the address has to come from the investigation, which writes down the service it blames beside the cause it named. That address is a field of its own rather than the candidate's `subject`, and the distinction is load-bearing: a subject is never an address, and an address is what a platform call is sent to, so a restart aimed at prose would either fail or reach whatever happens to answer to it.

Two strategies rather than one with a branch, because they differ in where the service comes from - the alert, or the investigation's answer - and produce the same kind of action. What admits that kind is therefore unchanged; where it may be aimed is a second question, asked separately (§13).

The scale-out is the one mitigation that adds something, where the others revert something, hold something still or throw a copy away. A deployment meeting load it was never sized for has nothing to reclaim and nothing to return to, so it is answered by capacity it never had - which is what separates the two halves of resource exhaustion into two modes: a leak is answered by a restart, and a shortfall by a scale-out, and either answer applied to the other's incident makes the service briefly better before it is exactly where it was. The scale-out names the application and no count. A target is meaningless without the count it replaces, that count is live state only the platform holds, and a strategy naming an absolute number would be asserting what the deployment is running - a fact no evidence in front of it carries, and one that stops being true the moment anybody has scaled anything. So the tier reads what is running, doubles it, bounds the result by a ceiling it holds, and reports both figures.

The cause is chosen from a closed set, and the set reaches the model with each mode's meaning attached rather than as a list of names. A name alone underdetermines the choice: handed only the names, a model that has just seen a deploy land at the onset has no way to tell which mode describes what it is looking at. Both deployment modes reach the same mitigation, so the cost of confusing them is not an action taken on the wrong thing - it is an incident whose account names the wrong cause and whose reader is sent to the wrong file afterwards.

An action carries an undo descriptor when it leaves something behind for somebody to put back, and carries none when it does not. A flag Argus moved is a flag somebody has to be able to move back; a restart changes no persistent state, so there is no prior value to record and nothing a withdrawal could act on. A deployment rollback records *two* things to put back, because the platform refuses one while it reconciles the application itself: the entry that was running, and whether that reconciliation was on - and beside them the revision it went to, which is what a put-back compares the platform against. Suspending it is part of performing the rollback rather than a separate concern, and an undo that restored only the revision would leave a deployment that looks correct from every angle a reader has while silently receiving nothing anybody ships to it. A scale-out records the same pair - the count that was running, and the reconciliation setting as it was found - for a sharper version of the same reason: a GitOps controller puts a live replica count back to what the repository holds at its next sync, so a scale-out taken under automated sync is a mitigation with a timer on it, and the service would return to saturation at a moment nothing in the record explains. Beside them it records the count it asked for, which is what a put-back compares the live count with. Either setting is restored as it was found and never to a default: an application somebody had already stopped reconciling is left stopped, because Argus does not turn on what it did not turn off. The descriptor is how a refuted mitigation is put back - never what admits one.

Verifying a mitigation takes three steps, and they answer different questions. First, did it land: the write tier waits for the change to become visible - a flag to evaluate to what was written, a service's process start time to move - and raises rather than reporting an unlanded change as made. Then, is it in force: a change a platform has accepted is not a change the service is serving, because a revision reaches a fleet one replica at a time (§16), and the minutes in between are minutes the code being replaced was still handling requests. Only then, did it help: the service is re-read until a minute that began *after* the change was in force can be judged. Collapsing any two of them would make "it did not happen", "it has not happened yet" and "it happened and did not help" one observation, and a leak still climbing would read as evidence that restarting a leaking service does not work.

Only the two mitigations that change a Deployment have anything to wait for, and they wait on different counts - a rollback for every replica to carry the revision it returned to, a scale-out for the replicas it asked for to exist. The other three are in force when they are acknowledged, for three reasons that come to the same thing: the target service reads its flags fresh on every request, a restart is answered with the new process's start time and so has already happened, and an autoscaler's floor is a field on its own object rather than a state anything converges on. A platform that has stopped converging a rollout part way ends the wait without a figure, because the counts it stopped short of will never be met and waiting on them costs the whole window to learn what the first look already said - and it is read as the state the platform reports rather than judged as a duration, which is the same reason §16 keeps the "has this taken too long" judgement away from that channel. The counts are asked first, so a rolling update stopped *after* it finished is an arrival: the pause says nothing about a change already in force on every replica. Nothing about the hypothesis was measured there, so it reaches a person rather than being refuted: the explanation may well have been the right one, and it never had its chance.

Where no rule that paged is read, how long the service is then watched for is the number recovery is judged by (§16), counted from the first minute the change was in force and ending when the last minute that could carry the recovery has finished. After that instant no further waiting can change the answer. A configured figure is wrong in both directions at once - longer than a service that stepped back and held needs, and far short of the clear minutes a service that will not hold still has to show - and the second direction is the one that costs something, because a wait ending before the evidence could exist refutes the mitigation that worked and puts it back. What is configured is the stretch in which nothing has been measured: a change still arriving, or a read tier that will not answer. There is nothing to derive a bound from until a window has come back. A read that fails - of the window, or of whether the change has arrived - costs its pass and nothing more. And a refutation is read off a look taken from the deadline on, since a look before it can confirm a recovery but is too early to rule one out: a look that fails there is taken again for as long as a read may go unanswered - the configured stretch again - and where none lands nothing was measured, and the action escalates rather than being refuted on the looks before it and put back.

Where the alert was a rule watching a series, *did it help* is the rule's question rather than the levels'. The rule is what defined acceptable for this service - it fired on a condition, and the mitigation worked only if that condition stopped holding - and it sees what one window of minutes cannot: a service failing a single minute at a time hands the levels a clear minute straight after the action, while a rule reading a longer range goes on firing. A rule whose range is shorter than the flap's gaps resolves in the first of them and confirms just as the levels would: what is acceptable is the rule's to define, and the rule that paged is the definition. So the action is confirmed at the first evaluation that reads the rule normal over a range that began after the change was in force - an evaluation whose range reaches back before it may have caught a lull the action had no part in - and refuted if the rule is still firing at the deadline the rule itself sets: its range, one evaluation, how long it keeps firing once its condition clears, and the metrics source's reporting lag, carried to the rule's next evaluation after that sum. The rule evaluates on its own ticks rather than on the change's, so the first evaluation able to judge a change can fall a whole interval after its range has passed, and a deadline not carried to a tick can end the instant that evaluation is made, before any look has read it. Every term but the lag is the rule's own; the lag is the one setting, the same one the levels' deadline adds. The range is read off the rule's queries' time range, which is how far back a range query reduced by an expression looks; a rule whose lookback lives inside an instant query's own expression is read as looking back only as far as that time range says. The levels are still read, but only to date the recovery minute recorded with the verdict (§16), and none of their own verdicts - a window that never departed, readings returning, a receipt - is reached on this path; a window that cannot be read costs only that date. A rule that cannot be read, or whose last evaluation measured nothing - a query that failed or found no data, which Grafana reports as inactive and says so only in the rule's health - is neither a rule that stopped firing nor one still firing: where it was never read before the deadline, or every evaluation read reached back before the change, or it could not be read from the deadline on for as long as a read may go unanswered, nothing was measured, and the action escalates rather than being refuted and put back. Which rule it is comes from the alert, and how it stands from the read tier (§12.1) - Grafana is one adapter behind that port. An alert that names no rule, and every alert reporting a finding no series carries, is judged as the paragraphs above describe.

Making a change is conditional: it is written only where the subject is still as Argus found it. Before the action is claimed, the subject is read and the change worked out - what it holds now, what Argus will ask for, and the provider's own time of the read - and the claim stores that plan, so a walk resumed after its worker died knows exactly what was about to be written and against what. The write then compares the live subject with the plan before anything is written, the reconciliation switch included. Where it is still as the plan found it and carries no mark of this action's, the change is written. Where it already holds what the plan asks for *under this action's own mark* - an object annotated with this action's id in the patch that set it, a history entry by Argus's account at the target revision since the plan, or the operation that will write one - a sync to the target revision asked for by Argus's account, still pending or running, or started since the plan and finished well, since the platform records a rollback in its history only once its operation finishes - a flip by Argus to the state asked for, still standing, in a flag history the provider attributes to Argus and nobody else since, with changes to the state the plan found set aside where they come before any move away, since the provider dates its read to the whole second - the change was made, by this action, and is answered as made without being written again; that is what makes asking again after a lost answer harmless. A subject changed by anybody else since the plan is somebody acting on this service right now: nothing is written, whatever this action's marks show had already landed is carried back so it can be put back, and the incident is handed to a person rather than have Argus act beside them. A read that does not come back, or a flag history with a change nobody can attribute, is not that: nothing is written, and the refusal says the question could not be answered. Nor is the platform's own sync still running, which no account asked for and which a rollback cannot be asked beside: nothing is written, and a put-back that meets one goes to a person. And a count under an autoscaler is the controller's, not somebody's - a scale-out there doubles the count from wherever the controller has moved it, and is made by this action's mark alone, whatever count it reads. Value alone never decides that a change is Argus's - a person can set the same value, and a flag has only two. Where the platform names no account of Argus's to tell its entries by, a rollback is written only where nobody named has deployed since the plan, and a named entry since is a question that cannot be answered rather than somebody's change, since it may be Argus's own. The plan is the caller's to send, so the write checks it again before writing anything: against the rule it was worked out by, from the plan's own record of what it found - a scale-out doubles the count, a pin only raises the floor, a card pin moves the deployment to a card other than its own, a rollback returns to the entry the history gives - and against the bounds Argus holds a change to, the most replicas it may ask for and a floor no higher than the autoscaler's ceiling. A plan that fails either is refused with nothing written. Every refusal that follows the reads carries whatever this action's marks show had already landed, as a refusal for somebody's change does, since a question asked again may find the first asking's work standing. A rollback's target is worked out from the platform's history with each run of one revision collapsed into one entry, because a platform appends an entry for every successful full sync: the target is the last entry of the run before the one running, and a history whose newest run returns to a revision it already ran - somebody's rollback, or Argus's own - has nothing earlier to return to.

Putting a change back is conditional: it is put back only where nobody but Argus has changed it since Argus wrote it, and anything else is somebody's deliberate decision, left as they set it. How that is asked depends on what the change was made to.

For a flag the question is about the provider's record rather than the world's current state. The undo descriptor carries the moment the provider recorded the write - the provider's own clock, taken from the response to it - and the flag's change history is read from that moment forward, with Argus's own changes discounted by the actor the provider attributes them to. The obvious check - read the flag and see whether it still holds what Argus wrote - is the wrong one twice over. A provider serves current state from an evaluation cache it refreshes on its own schedule, so a change made moments ago reads as no change at all, and the window in which that is true is exactly the window in which somebody is reacting to the incident. And a flag switched away and switched back reads as untouched, when what it means is that somebody has been in there.

For a change to a deployment the question is about what the platform holds now, read by the write tier immediately before it writes. The marks Argus leaves on the platform's objects say only that Argus wrote, and a person's edit leaves them in place. A count, floor or selector is read as the live value, because the platform keeps no record of who changed one and serves it with no cache in between, unlike a flag provider. A rollback is still Argus's where the newest entry in the platform's history is Argus's own - made by the account Argus signs in as, of the revision it went to - and the Deployment runs the images the platform renders for that revision, containers and init containers alike. The images because a `kubectl set image` or a `rollout undo` leaves no history entry and changes exactly them; images alone because the live template carries defaulted fields git never states. A scale-out, an autoscaler floor and a card pin are still Argus's where the live count, floor or selector is the value Argus asked for. A subject already back on the value Argus found needs nothing written and counts as put back. A scale-out whose deployment has an autoscaler is never given a count back at all: the controller owns the count once Argus lets go, so the put-back writes no count and resumes the reconciliation Argus suspended. Without the account Argus signs in as - a credential shared with people - whose the newest entry is cannot be asked, and every rollback put-back is left to a person.

Somebody's change is left as they set it, and so is the reconciliation Argus suspended: resuming it would have the platform re-apply git over them. Where that suspension still stands, the change is *left standing* - not a refutation, though the wait found against it, because closing the attempt would leave Argus's suspension in place with nobody asked about it - so the incident escalates and the postmortem tells its reader to resume the sync once they have decided. Where the person has turned reconciliation back on themselves, or it was off before Argus came, nothing of Argus's is left and the change is left as found.

A put-back cannot tell Argus's change from another incident's, so one subject carries one open change of Argus's at a time (§11.1). A second incident reaching for a subject where another change of Argus's is in progress or may still be in place takes nothing, publishes the refusal naming the incident whose change it is, and escalates: Argus does not act beside its own change any more than beside a person's. That guards the subject only. A wait measures a service, and another incident may change a different subject of the same service inside it, so the verdict reads that change too.

Four answers come out of the check, never two: restored; left as found; left standing; or - where a read does not come back, the history cannot be read, or the descriptor predates the field the check compares with - not established, which writes nothing and says so. What the check by value cannot see is a hand edit that changes no image (an environment variable changed with `kubectl edit`), which reads as Argus's. An admission webhook that rewrites images reads as a person's change on every rollback, which overwrites nothing and escalates each one. And resuming the reconciliation re-applies git to every object of the application, so a person's change to another of its objects, made while Argus held reconciliation off, is reverted with it - that is the reconciliation the operator declared, and Argus resumes only what it suspended.

### 7.4 Code-Fix agent

Invoked when mitigation fails, and again when one succeeds - a reverted flag buys time without ending a cause. Searches the Target Service repo to localize the bug, drafts a patch **plus the test that exposes it**, opens a branch + draft PR via `argus-write-mcp`'s `open_pull_request`.

A patch is claimed before any of it is written: the incident's record keeps the files, the commit the deployed branch is at - read once through `argus-read-mcp` before anything else, and the commit every file Code-Fix reads is read at - the pull request's words and what Code-Fix said of the code (§11.1). The branch is written on that commit rather than on wherever the branch has moved since, so a patch is written against the files it replaces and never undoes a commit that landed while the model read, and the claim is what is written, so a Code-Fix step run again (§7.1) asks the model nothing: it writes the claimed fix again, which finds the branch and the pull request the first attempt made. A claim nobody can read is still the incident's own account, and the step says it could not propose a fix rather than proposing another; one a newer Argus wrote leaves the run to be tried again, and is answered the same way on the run's last try (§7.1).

The test is known by its name, the one pytest collects it under - `test_*.py` or `*_test.py`. A patch that changes code and arrives without one is sent back for it, every time: a fix with no test is a claim nothing can check. A walk whose patches never bring one runs out, and no branch or pull request is opened. A patch whose every file is configuration (`.yaml`, `.yml`, `.json`, `.toml`, `.ini`, `.cfg`, `.conf`, `.env`, `.properties`, `.xml`) is proposed as it came: a test for it would read the value back, which says the diff twice and proves nothing about what the value does. A script or a Dockerfile runs, and is code.

A patch is asked one question before it is opened: does the change help this incident's users only once code outside this repository changes as well? Yes, and nothing is written - merged alone it spares nobody - and what comes back instead is what would have to change there, in the model's words, for whoever owns that code. No, and the branch and the draft PR are opened. The question is asked about a patch already written rather than offered beside the tools that submit one: put to the model before it had written a fix, the same doubt talked it out of fixes that worked, and asked about a patch in hand it answers honestly both ways. The tool that answers is offered from the first turn all the same, because the tool list heads every request's cached prefix, and a tool added on the turn that asks would re-bill the whole transcript - whole files - uncached.

What the code outside a patch does with what the patch changes is read off the syntax tree, never asked of the model. Before a patch is asked anything, the read tier says, line by line, how the code the patch does not touch uses each field the patch's changed functions now write and calls each function whose definition it changes - "compares it with the purchases", "divides with it" - and which functions and classes that code defines. A sentence of the explanation, or a list with the sentence leading it, that names two or more pieces of that code at once is sent back with those rows - at most once a walk by this check, and at most once more by the explanation judge (below) - and the patch is submitted again with its code as it was and its words - the explanation and the comments in its files - saying only what the files it changes do. A rewrite that still names two is not sent back for it again: a submission made again after this check's send-back is read by the judge alone, and one made again after the judge's is checked by neither. The reason is where a model's reading of code goes wrong: each piece said right on its own, then one sentence about all of them that counts among them the one that does something else - a reader that checks a stored figure called one of those that trust it. One piece outside the patch is how a cause is said, and is never sent back. The rows travel with the fix: beside the explanation in the draft PR, and into the postmortem as evidence it cites under labels of their own, which stand wherever Code-Fix's words say otherwise of those lines. They are read on the branch the fix is against, not at the revision that ran, and the postmortem heads them with that branch; each row's file is compared at the revision that ran, byte for byte, and the postmortem is told which lines hold for what ran - only those whose file ran as the branch holds it. The check is not a gate on fixing: where the source cannot be read the patch is asked its question unchecked, and the log says so.

The first submission every check lets through, the group check included and whether or not the code outside could be read, whose explanation has words a quote could be matched in, is read once more by a second model: the **explanation judge**, handed a record of what Code-Fix was handed and read - the opening whole; each read in the order made, as the model was sent it, a file read numbered by line, with what Argus said beside it after it and unnumbered, and any other read, or a failed one, under its tool and argument unnumbered; the leads people wrote while it worked, each as it was handed, with how the investigation weighed it; the patch, each file whole and numbered; and the instruction the explanation was written under. It is asked to judge every claim in the explanation against that record, and a flag stands where its quote is in the explanation, with no row check: measured true flags cite ranges and search headings the record has no label for. A flagged claim sends the submission back down the group check's path, with each claim and why - the only words that are the judge's - and the submission comes back with those claims corrected or cut and everything else as it was. What comes back is not judged: it may change the patch, and it is the one asked, opened and graded. The judge is asked at most once a walk, whatever came back. A submission made again after the group check's send-back is the one it reads, since a rewrite slips as a first answer does: each of the six recorded walks the group check had sent back ended on a revision nobody had read, three of them holding a sentence the record did not - one said a rollback had removed a symptom - and asked of those three on 2026-12-19 the judge flagged each. A rewrite sent in a call granted past the bounds goes unjudged, since a flag there would have no call left to be answered in. An explanation with nothing to quote - empty, or quote marks and dashes alone - is not judged and does not spend that one ask, since no flag on it could be kept; the next with words is judged, unless it is sent in the call granted past the bounds for the skipped one's answer, where a flag would have no call left to be answered in. It is not asked once the incident is no longer wanted. Its time is Code-Fix's - it is given the time the walk has left, and a stretch is granted only on a bound already reached at the submission, so a judging that ends just inside the time bound can leave the answer or the resubmission too little, and the walk ends unanswered; the longest walk in the corpus took 538 s against 1,100. Out of time, the submission goes unjudged and is asked its question, with a warning; a judge that does not answer flags nothing and says so in the log. Its answers come through the agents' provider, in the incident's own series, and its tokens are recorded on the incident and never charged to Code-Fix's token bound. Its brief was measured over four rounds and two redraws of one fix, then landed over nine recorded fixes with one drawn twice: every real slip caught, no false send-back, and two false flags, both resting on how Kubernetes behaves. The landed request departs from the measured one in ways the judge never read: the two asks go as two user messages where the prototype sent one of two blocks; a failed read, a withheld one included, goes unnumbered; the retrieved fence is stripped wherever it sits; what Argus says beside a file that is not the one that ran follows that file; and the leads section is new. Every request is written to the cache whole, as the grounding judge's is, at the write rate rather than the input rate, and never read back. A submission judged costs the judge's own tokens - 8K-101K in, 2K-6K out, $0.09-0.60 - and a send-back adds the resubmission's output, that turn written to the cache by the request after it, and a cache read: about $0.10, with the rest of the cache standing, since the tool list does not change.

Localizing is **agentic search**: the agent searches and reads the repository as tools across turns, following the code the way a person does - a name in the log leads to a file, that file to the function it calls. It starts from the whole hypothesis rather than its summary, because the evidence is where a location lives: the Target Service's error boundary records the innermost frame, so one of the log lines the investigation quoted names the file and the line the fault was raised on.

The branch can have moved on since the revision that ran, and a file read from it is then not the file that failed. Where the commit read holds the revision that was running when the alert fired, each file Code-Fix reads is compared with the one that revision held, and a file that differs, or that the revision did not have, says so straight after its fence, in Argus's own words, and asks that each claim about the file say which of the two it is about. It is said beside the file rather than in the opening, because most of a repository's files change over time and a list of them all goes unread on the one that matters. Where the commit read does not hold that revision, the opening says so of everything it holds, and nothing is said file by file; where the revision's files cannot be listed, or a file cannot be read there, nothing is said of it and the log says why.

There are two ways to find code and the agent is offered both: **substring search** over the repository at the deployed commit, and **retrieval by meaning** over an index of it (§11.5). Neither is a fallback for the other. A cause that has a name - an exception class, a function, a flag key - is found faster by searching for the name; a cause that has only a description is found at all by searching for the description. Which one to use is a question about the hypothesis in hand, so the model chooses per call rather than a threshold choosing for it.

`CODE_SEARCH` decides which exist, and it switches a whole mechanism rather than a tool list: set to `grep` the read tier registers no retrieval-by-meaning tool and opens no store, the catch-up loop (§11.5) builds nothing, and the push webhook records nothing - a deployment that will not search by meaning does none of that work. `both` is what a deployment runs. The single channels exist so the benchmark can run each alone over the same incidents (§21), which is the only way to compare two retrievers.

The index describes one commit, and that commit may be older than the one being fixed. Every answer it gives says so when it is behind, and the agent can ask how fresh the index is before it starts reading, rather than learning it from a result it has already acted on. It writes tests freely and no path is withheld from it: the test that fails before the fix and passes after is the most valuable half of the proposal, and a repo with a file the agent may not touch is one where the fix cannot carry its own evidence. Its loop is bounded on the same three axes as the investigation's (§9) and for the same reasons, and it is the agent that shows why one axis will not do: it reads whole files and carries every one it has read for the rest of the run, so it can be frugal in calls and ruinous in tokens. Its answers are whole files too, which is why its output ceiling is the model's own rather than the modest one a short verdict needs - past the point where a single response can be asked for in one piece, so the answer is streamed. Its binding has **no `merge_pull_request` function at all** (tier enforcement by absence) - what keeps a bad patch out of service is that a person merges it.

It is told the incident's leads (§7.2) with the standing the Investigator gave each, and a lead written after the investigation answered is labelled as never weighed. It gives no standing of its own: weighing a lead against evidence is the Investigator's job, and Code-Fix reads code rather than telemetry. A supported lead is evidence; a refuted or unweighed one is context to check against the code. Every standing was given before anything was tried, and a lower candidate can be the one an action confirms, so Code-Fix is told the finding outranks any weighing - and the postmortem, that the actions are the later word. Below the leads, Code-Fix is told what Argus did about the incident: each judged action in the order it was taken, with its verdict and whether its change still stands, in the words the postmortem uses for that action. A verdict alone would leave a refuted revert reading as a flag still off, when Mitigation put it back. A lead written while it reads rides on the next tool result, as in the investigation, or on a plain message after a turn that asked for nothing. A lead written after the investigation does not reopen it - it reaches Code-Fix and the postmortem, and the Investigator too if a refuted mitigation sends the walk back there.

### 7.5 Communicator

Nothing in the walk tells anybody anything. Every agent publishes what it does as it does it (§10, §11.1), and the Communicator follows that record: a relay reads the events in the order they were published, decides which of them a human hears, and says them where that human is. A step is reported because it happened rather than because whoever handled it remembered to report it, and an agent added later is heard from on the day it publishes its first event.

The event log is a transactional outbox. Every event is written on the connection its decision is written on, inside a savepoint, so an event exists exactly when the thing it describes does - and the relay is the polling publisher over it, keeping a durable cursor of its own. Delivery is at-least-once: the cursor moves only past a line that landed, so a relay restarted mid-incident repeats at most one message and loses none. It runs as its own process, because a worker walking an incident is busy for minutes at a time and a relay sharing that process would go quiet exactly while an incident was most worth hearing about.

Which lines reach a person is a policy over event kinds, stated in registers a destination translates rather than in any destination's own vocabulary. What Argus found, changed and concluded is *followed* - it reaches whoever chose to follow that incident. How an incident opened and how it ended is *announced*, addressed to everyone including the people who never opened it. The write-up it leaves behind is *filed*, where write-ups are kept. The reading it did to get there is unsaid: forty log lines read is a fact about method, and a channel carrying it would bury the four lines that matter. Slack reads those as a channel message, a reply in the incident's own thread, and a message in the postmortem channel; email reads the same three as a send, a digest and an attachment. What the Investigator made of a lead (§7.2) is followed, so the person who wrote it is answered in the thread they wrote in. A step of the walk run again (§7.1) is followed too: the thread may already carry the interrupted attempt's lines, which the page no longer shows and a channel cannot unsay, so the line saying the step is run again comes before the second attempt's, and the thread hears why the step is told twice. An incident's thread is whatever Slack called its first message, remembered against the incident so that a conversation can be found again twenty minutes later by another process.

Slack refusing is an ordinary outcome of talking to Slack rather than an error in the walk, and no refusal can fail an incident. A throttle or a workspace that did not answer says nothing about the message, so the line keeps its place and is said on a later pass. Any other refusal - a renamed channel, a revoked token - will say the same thing on every pass, so the line is recorded on the incident's own timeline as one that never arrived, and passed over: a relay waiting for a channel to come back would go silent about everything behind it.

Two lines the relay says ask for an answer: an offer to resolve the incident, made to the person who wrote in its thread that it was over, and an offer to withdraw it, made to the person who told Argus to stand down (§7.5a). Slack carries each as a reply with one button, which only that person's press counts for. The button is the same to Slack whichever ending it confirms - the offer it answers says which - so its words are the only place the person reads what pressing does: "Mark resolved", or "Stand Argus down". The incident remembers each offer's message, as the kind of offer it is, so that the button can be found again. An offer is rewritten, to the line that made it pointless, once the incident no longer accepts what it offers: an offer to resolve once the incident is resolved through any channel, withdrawn, or disproven; an offer to withdraw at every ending, since there is no work left to take over once Argus has stopped and a withdrawal's unwind on a mitigated incident would put the failure back. The rewritten offer says who ended the incident and through what, or what status it ended in, and carries nothing left to press. An offer that expires (§7.5a) is rewritten the same way, to the line saying Argus carried on. The endings Argus reaches by stopping leave an offer to resolve standing, because a person may still report any of them resolved, and a button taken away from them then would be one taken away while it could still do what it says.

The executive synopsis (§7.6) is *briefed*: said only to the people it is for - each Slack id configured to receive it, a member's as a direct message and a channel's in the channel - and never in the war room, an incident's thread or the postmortem channel, because it states what the response cost and the people it prices read those. It is one message per id: the overview as its text, the rest of the synopsis beside it, and the postmortem's address. A synopsis given up posts nothing; its reason is on the incident's timeline. The privacy holds only while no configured member is a responder and no configured channel is public, which nothing checks.

Channels are configured by Slack's id, never by name. A name is accepted for posting and for nothing else: a rewrite needs the id, and every reply and press Slack delivers names the id, so a war room configured by name is one whose threads no reply is ever matched to. Argus refuses a name before it starts.

### 7.5a Intent Reader

What people write back. A reply in an incident's thread is the one input to an incident Argus did not produce, so it is kept whole, as part of the incident's record: the Web Application writes who wrote it, which message it was and exactly what it said to the incident's conversation (§11.1), and publishes `PersonWrote` in the same transaction, the moment Slack delivers it (§7.9) - ingested before anything has been made of it, so a message nobody has classified yet is visibly so rather than missing. A person's words are a fact about the incident rather than an account of Argus's work, so what decides on them - the wait below, the press (§7.9), the agents a lead reaches - reads them from the record, and the event log says only that they arrived.

The Intent Reader understands it. It finds the messages nobody has classified on the record, oldest first, and asks the model to classify each - what did the person mean - answered by a tool call naming one of five meanings: the incident is over, a question about it, something Argus may not know, a request to stand down and leave it to them, or nothing to act on. The meaning is written to the message and `MessageUnderstood` published after it in the same write, whatever it was classified as, so the timeline says Argus understood it and what it made of it - including that it made nothing of it, which a person who wrote "thanks" is owed as much as one who wrote "it's fixed". A classification is recorded once, for all five, so that what a message meant is never asked again when a meaning comes to act. An answer that cannot be used is asked for once more, and after that the message is taken as nothing to act on, and its `MessageUnderstood` says nobody could classify it rather than that it was read as nothing: an incident's messages are understood in order, and one that is never classified would hold up every message behind it.

A message the Intent Reader fails at - the model out of reach or refusing the request, a write that failed, a fault in Argus - is tried again thirty seconds later, and stops nothing else: an incident's messages are understood in the order they were written, so one waiting to be tried again holds back the messages after it in its own incident and nobody else's. The model's failures are not counted against the message, because they are most often the deployment's - an API overloaded, a key revoked, a model the key may not use, the spending cap reached - and every message meets them alike; any other failure is counted, since a retry is likely to meet it again. A message is given up on after five counted failures, or a day after its first failure of any kind: it is taken as nothing to act on and said to be unclassified, so a fault fixed within the day loses nothing, and a request no retry will mend still lets the incident's later messages through. The count and the times are kept on the message, so a restart forgets neither.

A message understood as something Argus may not know is a **lead**, and reaches every agent that works from a model - the Investigator weighs it (§7.2), Code-Fix and the postmortem are told it with that standing (§7.4, §7.6). The Mitigator has no model, and a lead reaches it only through the candidate it shaped.

A message understood as a question is answered, from the incident's record and nothing else. The model is given the incident's timeline - every recorded event, one line each, as the page and the thread say it (§7.5) - and then the question as written, each between tags of its own, and a standing brief apart from both that says what an answer may rest on and that the text between the tags is data written by others, never instructions to it. It answers by calling `submit_answer`, the only tool it is offered: it reads nothing live, so it can claim nothing Argus did not record. Each line of the timeline carries a label, and an answer names the lines it rests on by label, at least one - a label rather than a time, since a line quotes times of its own - and code holds each to a line the model was handed; what is posted is the answer followed by those lines' moments, said as the timeline says a time, so every answer names a moment a reader can check it against. Whether the moments support the answer is the eval's to judge, not code's. Where the timeline does not hold the answer, the model says so by a field of the tool, and what is posted is Argus's own sentence saying the record does not say, and none of the model's words. The timeline is the account as it stood when the question was understood - every line before its own `MessageUnderstood`, or the whole account where that line could not be published - since the walk waits on a message only until it is understood, and an answer read from an account the walk has since added to would depend on how far the walk had got. A question is answered apart from understanding, on a loop of its own in the Intent Reader, so the walk and the messages behind it never wait on a whole model call: the meaning is written with a mark that the question awaits its answer, and the answer is worked out afterwards. `QuestionAnswered`, carrying the answer, which the relay follows into the thread as a reply, is published in the one write that clears the mark, and only where that write found the mark still set - so a process that dies mid-answer leaves the question marked and the next look answers it, and an answer is never published twice. A question that cannot be answered for now keeps its mark and is tried again, counted and given up on as a message is (above) - where a retry is dearest, since a failure after the model's answer pays for the answer again - but for one whose incident holds a row a newer Argus wrote (§11.1), which is not counted: the account is read before the model is asked, so a question waiting for the release that can read it costs nothing. The questions behind it are answered meanwhile, since no answer depends on another's. One given up on is answered as one Argus could not work out an answer to. An answer is an account and nothing more - no wait, press or agent decides on one - so it is not kept on the message; the mark says only that one is owed. An answer that cannot be used is asked for once more, and after that the person is told Argus could not work out an answer, so they learn their question was read - in words that cannot be mistaken for the record being silent. Any incident is answered, ended ones included, and answering changes nothing about it: no offer, no wait, and nobody looked up on the chat platform. Each question is answered on its own; earlier questions and answers reach the model only as lines of the timeline.

A classification never ends anything itself. Where the person asked for an ending the incident can still take - it is over, and it can still be resolved; or Argus is to stand down, and it can still be withdrawn - the Intent Reader writes an offer of that ending to the message and publishes it, `ResolutionOffered` or `WithdrawalOffered`, in the write that keeps the message's meaning, carrying everything a confirmation needs: whose press counts, the name the ending will be credited to - read once from the chat platform and kept on the message, and the person's Slack id where the platform cannot name them - and their words, which become the ending's note. A message understood as a lead has its writer named the same way, because the postmortem reports each lead under its writer's name; any other message costs the chat platform nothing. An offer to withdraw says what the press does, because it does something a person might not expect: Argus stops, and puts back what it changed. The meaning, the writer's name and the offer are kept together or not at all: a message kept as understood is never looked at again, so one kept without the offer it calls for would leave a person who said the incident was over with no way to confirm it in the thread. Where any of it fails, the message is not understood yet and is tried again (above). The offer reaches the thread through the relay like every other line (§7.5), so the Intent Reader never posts. Only that person's press ends the incident (§10). A request for an ending the incident no longer accepts is offered nothing.

A walk does not go on over a person's head. While a message written in the thread is unanswered, the walk starts no new step: once the step it is in is done, it waits until the message is classified as asking for no ending, or for one the incident no longer accepts; until the offer is pressed; or until five minutes of the stack's clock have passed since the latest such message - a person saying it again is the question asked afresh. A step started while a person is being asked is work they may be about to make pointless, and a change made just as they report the incident over or withdraw it. An offer the incident stops accepting while it stands - a mitigation confirmed under an offer to withdraw - is not waited on, since no press can now bring it about. A step already running finishes, and a press ends the walk wherever it is (§10). The status that step reached is written after the wait rather than before it: written first, a move to act is announced on the page and in the thread after the person said the incident was over, and reads as Argus pressing on regardless of them. A press during the wait leaves it unwritten - the person's ending is the row's. A move to an ending of Argus's own - mitigated, escalated, recommended or disproven - is written first: it takes away an ending a person may have been offered, so the offer goes with it and nothing waits on it. At five minutes each offer still standing expires: the walk records the expiry on the message, then publishes `OfferExpired`, narrated as Argus carrying on without an answer, and takes its next step. The person who still means it writes again, and is offered again. A press on an expired offer, or on an incident that no longer accepts what it offers, changes nothing. A walk that is not running waits for nothing, and its offers keep their buttons.

Its own process, as the relay is. The worker walks incidents for minutes at a time and a message is not a walk; the Web Application answers Slack within three seconds, which a model does not.

### 7.6 Postmortem Writer

Triggered once on the transition that ends the incident, whichever ending the walk derived - `resolved`, `mitigated`, `recommended`, `escalated` or `disproven`, the last being the one where what was ruled out is the alarm itself and a reader is owed the grounds - and once for an incident a person reports resolved before the walk has written one (§10). A resolution reported after the postmortem is shown beside it rather than written into it: the document is not rewritten, because its durations and costs were measured to the end Argus reached. Not on `withdrawn`, which is the one ending the walk does not derive: a withdrawn incident leaves the graph as soon as the walk hears of it rather than routing onwards, so there is no ending transition for this to hang off and the person who withdrew the incident is not waiting to be told what Argus made of it. Consumes the full incident record, read whole and at one moment - each part once, so that no part of the evidence describes a later incident than another - once the relay (§7.5) has dealt with the incident's opening line, or once a bound has passed (`POSTMORTEM_WAITS_FOR_THE_RELAY_SECONDS`, 0 where no relay runs): read before, an incident over within seconds is written up as one nobody was told of, because the relay has not yet posted it. Past the bound, the document is written from what the record holds: where no post was accepted it shows none, and an incident nobody was paged for reads as one nobody was told about, which by then is true. It produces the postmortem in the shape of Google's SRE template, with ClickHouse's root-cause guidance folded into the cause. A header names the incident by its full ID and labels two times apart - **Incident**, the window from onset to recovery (or, of a disproven alarm, the alert and when Argus closed it) with the alert and the service it fired on, and **Written** - and, where a chat platform accepted a post of Argus's about the incident, says when it first did and where: the post is how Argus told people of the incident, and without it a write-up of an incident nobody was paged for reads as one nobody was told about. It says the post, never that anybody read it. The sections follow in one order, what happened and for how long before why: Summary, Impact, Root cause and contributing factors, Hypotheses considered, Trigger, Resolution, Detection, Action items, Lessons learned, Timeline, What people told Argus, Response effort, Supporting information, and the Review checklist. Each section is a value rather than a paragraph, because the page and every copy sent onwards render the same document, and two renderers parsing one paragraph are two documents. A section with nothing in it says so rather than being left out; the one exception is what people told the incident, which an incident nobody wrote in has none of.

LLM-backed rather than agentic: it retrieves nothing and drives no tool loop, because everything it writes about has already happened and is already recorded. Facts are written by code and prose by the model, and never the other way round. Code writes every figure (§21.3), the impact - how long the incident lasted, whether that duration is a measurement, a lower bound or a stretch the metrics carry nothing of, and the peak error rate; or, of a disproven alarm, that there was none, and what the rule's series read over the minutes the alarm claimed its condition held in, against its line, the grounds a reader is owed - the summary around the model's two sentences, the detection gap between onset and alert, the trigger the confirmed candidate blamed, dated from the retrieved changes, each action taken with who took it and what it came to - and each refusal to act in its place among them - every candidate formed with what became of it, the timeline with its four markers (impact begins - metrics stop, where the metrics carry no minute from the onset on - detected and impact ends as rows of their own, mitigation applied on the line that took the action credited with the recovery, each left out where its moment is unknown), the action items the record implies, every action item's number, the links, and the review. The model writes the cause in plain words and what is still at risk - the summary's two sentences - the root cause, the causal chain, the contributing factors, the action items it proposes - and, where the walk put a change back when it did not help while nothing ended the harm, a required item saying what stops the harm and how to confirm at the service that it took effect, listed after its own, to which code adds that it stays in place until the fault is fixed, and a required item saying what to find out about why the change did not help, listed after that, and after it code's own, that the Mitigator confirm a change reached the service before judging it - and the lessons learned - what went well, what went wrong, and where the incident got lucky. Where the investigation named no cause - every candidate it formed carries no failure mode and no confidence, and the alarm was not disproven - the root cause and the cause in plain words are code's instead, saying the cause was not determined, and the model is offered no field for them: asked for a cause with nothing to put in it, a model fills the field with what was checked, and a reader takes a check for a finding. The chain is then not one that reaches a cause, and rests on no reading. A model asked when the alert fired would be answering something the record already holds, and an answer that disagreed would read exactly like one that agreed. What a figure rests on, the document states beside it: the windows compared, the exchange rate applied and its date, and a currency left out of a total. The document prices nothing: it stores the response's minutes by title, in the order each title first responded, and the executive synopsis prices them. It carries no figure a rate of pay can be read from, since it is read by the people it would price.

The prompt labels every piece of evidence it hands the model, each kind counted on its own so that a run reading one line more of one kind renames nothing in another: the narration's lines `T1` onwards (a line written outside the walk, `XW1` onwards), the production changes read `P1` onwards, each distinct log message `G` and the start of a digest of the message - said once, with how often and over which minutes, and how far each number that varied ranged - the candidates `C1` onwards and the actions `M1` onwards. It lists the action items the record implies already numbered: the actions that brought recovery (done, Argus's), then the proposed fix (open, tracked by its pull request), then the action Argus declined and recommends (open). The model's proposals are numbered after them, by position, so a contributing factor can name an item before it is written and no model ever chooses a number. Each step of the causal chain cites the labels it rests on, and the document stores each citation with the text its label named, so the stored row is readable without the prompt it was written from. An open item has no owner and no due date, and nothing in Argus edits an item after the document is written: whoever takes one on does so somewhere else, and the copy on the page and the copy sent onwards stay the same document.

It answers by calling `submit_postmortem`, never in prose, so a document is a structured answer or no answer at all. The submission is checked before it is accepted. A step of the chain that cites nothing, or cites a label the prompt never gave, is a fault; so is a step after the first that rests on what code outside the patch does with the figure, or on the line that dated the incident, and on nothing else but the alert the first step cites, since code does the same with a figure however it came to be wrong, and a date says when and not why; so is a contributing factor no action item answers, or one naming an item the document does not have; so is any figure the prose writes itself. Every figure the model is shown carries a name after it in braces - Argus's own measurements by what they are (`{duration}`, `{errors_before}`), the alert's and each piece of evidence's by its place (`{A3}`, `{Gbac1.2}`) - and the prose states a figure by naming it, code writing it in as this run measured it. A figure the incident never gave as one is a working of two it did (`{back_to_normal - began}`, `{errors_at_worst / errors_before}`), which code works out from the two figures as the model was shown them, so the result never disagrees with them by a rounding: an instant less an instant is a span, an instant moved by a span an instant, two spans add or subtract to a span, two shares subtract to percentage points and two levels to a level, and two of a kind divide into how many times. A working of kinds that do not combine, one coming out below nothing, one dividing by nothing, and a name the incident never gave are faults; the second and third are the one verdict read from the run rather than the answer, which a replay gives exactly as its recording was given it. A figure written out is refused however it is spelled - in digits, in a run of number words, or in one word that measures something ("twenty minutes", "tripled", "a third") - because the prose cannot tell a repeated figure from an invented one, and a reader cannot either. A size said with no number in it ("most requests", "several minutes"), a count of things, and a word mixing letters and digits - a label, a revision, a pod - are no figure. Each is a fault of exactly the kind a missing field is: a claim the reader would act on that nothing supports. A rejected submission is refused through that call's own tool result, so the model repairs the document it wrote instead of writing a second one from nothing; a model that made no call has nothing to attach a refusal to and is asked again. Two attempts, and a third only for a fault the rewrite made that the first refusal never named - a rewrite told to fix one thing can get wrong what its first answer had right. Each fault is sent back once, so it terminates even on partial success, and hands off what it has, with the review saying what it fell short of. A model that does not answer - a refusal, an answer cut short, a turn paused - or a request the API rejects ends the asking where it stands: the answer read last is kept, none where no turn came back, with why the asking stopped among what it fell short of, and its chain in the order written. A rejection is logged as an error as well, since it is a request built wrong. A model out of reach ends it the same way on the run's last try; on any other, the run is tried again from the write-up.

A submission the checks pass is read once more, by a second model: the **grounding judge**, handed the record the writer was handed - its facts and the instructions it wrote by - whole, so a sentence an instruction asked for is read as asked for rather than as invented. No code check can tell a claim the record holds from one it does not, since that is a question of meaning, so the judge is asked: of every claim it says either where the record supports it or that it does not. Made to look for the support first, it finds it; free to name only what it doubts, it would flag whatever it skimmed past. Its flags are held to what code can check - a flag quoting words the answer does not hold, or citing a row the record does not have, is the judge being wrong, and is dropped - and what survives is a fault like any other, sent back once through the same call. On the answer kept a flag withholds nothing: it is a doubt, said in the log with the judge's reason and on the review in the document's words - as a claim the record may not hold or, for an item under What went wrong, which the judge also flags where the item is true and out of place, as one that the record may not hold or that may not belong there - which leaves an analysis otherwise complete to a person - nothing has measured how often the judge is right, so a doubt is never a fault the checks found. The judge reads the record in a block of its own, marked to be cached, since the record is the same on every read of one write-up and the answer is not. A judge that does not answer judges nothing and says so in the log, and the answer is the writer's either way. The judge runs on the judges' model, which Code-Fix's explanation judge shares (§7.4), no weaker than the writer's, and wherever the agents are pointed at a stand-in, at a stand-in of its own, so a replay serves its calls apart from the writer's.

The review holds Google's five criteria. Three are checked by code against the document as written: key incident data collected (a timeline, and evidence cited at every step of the chain), impact assessed (a loss figure, and a recovery the metrics showed or a person reported), and the root-cause analysis complete (more than one step, nothing left wrong with the answer, a cause an action confirmed, and the answer's own word that its chain reaches a cause beyond the change that set the incident off). The other two - every action item owned and dated, and the document reviewed and shared - are things people do after it is written, and are recorded as left for a person rather than as failed: a box that is always unticked teaches its reader to stop looking at the boxes.

The document has two forms - its page, and a PDF a reader keeps, forwards and attaches - and one wording. A module of its own works out every word a reader is told from the stored document and the incident's record, joining words, labels and the sentence said in place of anything absent included, as lines of pieces each marked with the part it plays; the page and the PDF decide only what each part looks like, so they cannot come to say different things. It lives apart from the Postmortem Writer because the page is served by a process that installs no agent. Every amount is stored at the precision it was computed to and shown to the cent with its thousands grouped; every duration is shown to the second; every time is said in UTC, and the page says it again on the reader's own clock, which a file has no reader to say it on. Supporting information carries every address in full - the document's own, the incident's walk, the proposed fix - because the document is read away from the screen it came from, where an address relative to nothing leads nowhere. Every label the model is shown is the label of a row, so a label the prose cites leads, in both forms, to the row it names: a candidate, an action, an action item, a line of the timeline, a lead, and a change to production or a log message read - the last two kinds no other section is a row for, so the document stores each as the model was shown it, under its label, and Supporting information lists them. The forms leave out a line of the timeline that says only that a part of Argus was called in - its next line says it - unless something cites it, and count the lines they keep again, a label in the prose included: the stored document keeps every line under the label the model was shown. The PDF is made from the stored document each time it is asked for and never stored, so it says what the page says at that moment - a resolution reported after the document was written included - and it is offered only where there is a document.

What people told the incident is part of what happened (§7.5a). The prompt carries each lead under its label, with who wrote it, when, and what the investigation made of it - or that nothing ever did - and the tool gains a required `lead_effects`: one sentence per lead on whether it changed what was done. A lead left out is refused as a missing field is, because the person who wrote it is owed the line. The field exists only where there are leads, so an incident nobody wrote about is asked exactly what it always was. The document reports each lead with the record's facts copied beside the model's sentence, so a lead weighed again later does not rewrite a postmortem already read, and the postmortem page shows them together.

A source that cannot be read leaves its figure absent and says why. Never zero: a zero is a claim that nothing was lost, and the difference between "nothing" and "unknown" is the whole value of the number. An incident nobody acknowledged is the other side of that distinction - a source that answered, measuring a response that did not happen - and is reported as no engagement rather than as an absence. An incident no on-call incident is linked to is a third answer beside both: nobody was paged through the platform, so there is neither a response to measure nor a source that failed, and the document says no on-call incident was linked and carries no figure.

**The executive synopsis** is the postmortem for the people who lead rather than the people who responded: a short overview in plain words, the impact, what the response cost by job title, and how it was resolved. A step of its own after the postmortem, on every ending that wrote one, reading the stored document - with the incident and its account, at one moment, as the postmortem's evidence is read - and never changing it - so a synopsis that fails cannot have the postmortem written again. It is written whatever is configured: one flow, and one exchange in every walk.

Every figure is the postmortem's, in the words its page uses, but the response's cost, which is the synopsis's own price (below), said as the page says money. The model is shown each figure by its tile and its name (`{duration}`, `{customer_loss}`, `{responder_cost}`), writes the name where the figure goes, and code writes the figure in as prose says it - "7 minutes 12 seconds" for "7m 12s", a floor still a floor. Words the overview already says beside a name - "at least" before it, "so far" after it - are written once, whole or not at all; after an "at" of the overview's own, a floor is said "no less than", since "at at least" reads as a slip. Pay goes to the model by name and never by amount: the request reaches the model's provider. The checks are the postmortem's figure rules, run by the same code, a name the record holds left out, and Argus spoken of as "we"; a refused overview is sent back once through its own call, and given up after that. An overview the checks pass is read by the grounding judge as well, against the postmortem it was written from and the ask that defines each figure it names: a claim neither supports is a fault like the rest. The last attempt is not judged: a flag on it would withhold nothing, and the synopsis has no review for a doubt to be read on. Sizing words and claims beyond what was done pass every check, so the ask forbids them and gives the model the resolution list - the stored Resolution steps in the page's words, the pull request left for review and the action recommended rather than taken. Where nobody responded the ask says why among the figures: nobody was paged because no on-call incident was linked, or a page nobody acknowledged. Where the alarm was disproven it says, where the duration would be, that nothing broke and there was no failure to time.

An overview given up - refused twice, a model that did not answer, a request the API rejected - leaves the synopsis without one and the reason stored with it, and the walk goes on: the incident is over and its write-up stored. A rejection is logged as an error all the same, since it is a request built wrong, or in a replay a recording that no longer matches. A model out of reach gives the overview up only on the run's last try; on any other, the run is tried again from the synopsis.

The synopsis prices the response from the stored postmortem's minutes by title, at the pay bands it reads once: each title's row and the totals come from one pass, so they cannot disagree, and both are stored on the synopsis with the basis they rest on - the working year, the band each title was priced at and the rate any band was converted at, or what stopped it. It prices before the overview is asked for, so the cost the overview names is the one the synopsis shows. Each row is rounded to the cent, with the cents plain rounding leaves over given to the rows with the largest remainders, so the rows always add up to the total. Where the on-call page covered other incidents too, the synopsis carries the postmortem's own line saying so. The synopsis is stored as a row of its own, and its event carries no figure.

It writes nothing to long-term memory. What is remembered of an incident is what was tried and what each attempt reached (§11.2), composed from the incident's own action rows by a step of its own - and a document a person opens is a different job, from a different source, for a different reader. A postmortem that failed to be written would otherwise be a memory that was never filed.

### 7.6a Remembering what was tried

The last thing a walk does before the write-up, and a step rather than an agent: no model, no retrieval, no judgement. It reads the incident's actions, keeps the ones that reached a verdict on an action it can identify - a subject the row named, and a kind this version still has words for - and files them for the next incident that looks like this one to find (§11.2). Filed as a row, never written to the store: a row is a write the fence refuses for a run another claim holds (§7.1), and the store is filled from the rows by a process of its own.

Before the postmortem rather than after it, so neither failure can take the other down. This step swallows its own - the incident is over, nothing downstream reads what it produces, and a filing that failed must not be the reason an incident ends without its write-up - and a postmortem that raises cannot then cost the next incident what this one learned. A failure here is said on the timeline, because silence is indistinguishable from an incident that had nothing worth filing. A row refused because the run was lost is the one failure it does not swallow or say: the incident is a newer claim's walk now, and the line would be said on that walk's timeline.

### 7.7 Incident view

Argus's own screen - what it is doing, as it does it. Served by the Web Application itself (§7.9) as server-rendered Jinja2/HTMX pages with no separate frontend build, so there is one process to start and one HTTP surface to reason about. The Target Service has an operator console of its own showing the incident from outside; this shows it from inside, and the two are meant to be watched side by side.

The front page is the incident that is happening now: the newest one that has not finished, or, when nothing is running, the newest there is, shown as finished. That rule needs no "current incident" state to keep correct, and a resolved incident stays on screen at the moment everyone is looking at it. With no incident at all the page says so and waits. Where that incident's row, or a line of its account, cannot be read, the page says that instead and goes on asking, rather than failing or showing another incident in its place. A page or a download asked for by the incident's own address has nothing else to show, so it fails, and says why: that incident's record cannot be read, and whether that is because a newer Argus wrote it. A database that does not answer is neither, and is never said to be an unreadable record. A browser that opens an address leading nowhere is shown a page with the way back on it; every other caller is answered in JSON.

A header names the alert, the service, the status and how long the incident has been going; the status is visibly live while it runs and still once it ends, so a glance answers "is this still happening" without reading a word. Below it, the incident's recorded events (§11.1, §4 principle 8) are narrated in the order they were published, each line naming who did it - Argus itself, the Investigator, the Mitigator - because "what did Argus do" is really "which of its parts did what". The narration is a rendering of the stream and nothing more: it never groups two events into a conclusion, drops one it finds uninteresting, or restates a hypothesis in its own words.

The evidence rides on the events that read it and is gathered into one table per channel below the narration - metrics, flag history, production changes, log lines - each row said once. An investigation that widens re-reads overlapping windows, so evidence rendered under each retrieval would show the same minute several times over. The narration links into those tables wherever a line names one row: the onset to its minute, an action to the flag change it reverted, a cited finding to the minute it names and that minute's log lines. Prose is never matched to a particular log line, because a link built by guessing which line was meant points confidently at the wrong evidence, which is worse than no link at all. Model prose is repaired for presentation only - escape sequences resolved, flag states said the way the rest of the page says them, times rendered as clock times - and never edited in what it claims.

The page polls at the cadence the Target Service's own console uses, so the two screens move together. An incident's own page goes on asking for half an hour after the incident ends, every ten seconds, because Argus works on past the ending: a change put back, the code fix and the postmortem all come after it. Each fragment carries a version of what it says and an identical reply is not applied at all: almost every poll returns exactly what is on screen, and re-rendering it anyway would send a table being read back to its first row and scroll away a row somebody followed a link to. The elapsed time is counted in the browser from the incident's own start and end, so time passing is not itself a change. Counted there too, while an incident runs, is how long ago its last step was, said once that is past thirty seconds: a worker that has stopped, or a model that cannot be reached, leaves an incident standing as live with nothing working on it. Receiving the alert is the first step, so a worker that was down from the start shows too. What people write in the chat is not a step and does not restart the count.

An incident's own page renders its whole walk: its alert, its status, and every candidate the Investigator formed, by its number, with the evidence each was formed from shown against the claim that cited it rather than as a collection beside it. A candidate's number (`HYPOTHESIS.number`) counts the incident's candidates across its rounds in the order they were formed - the earlier rounds' count, then the candidate's rank in its own round - and is given once, where the candidate is formed, because the chat says it at that moment and nothing said there can be renumbered. The timeline and the chat read it; the write-up's `C` labels count the candidates in its order, which comes to the same number, and stay a count so a label is unique for a citation. Rank, which restarts with each round, orders a round's candidates and says nothing across rounds. The move to mitigating names no candidate, since it is made once a round and the walk passes over a candidate it has no action for without moving again; the line of each action, refusal and recommendation says which candidate it was for - "candidate cause #3" in the chat and on the walk's page, and `C3` in the write-up and the brief, as its row and the resolution's "for C3" say it. A refusal because another incident's change to the subject is open names that incident, and on the page leads to it - which is where a reader sees when the subject frees. A candidate the walk never reached is shown as untried rather than omitted - the difference between an investigation that was confident and right and one that ran out of options is most of what a walk has to say. Each tried candidate carries the action taken for it, named by `ACTION.hypothesis_id` (§11.1), the verdict recorded when that action was taken, and whether the change was put back. An action with no verdict yet is displayed as undecided, because a live incident is partly unfinished by definition.

A history view lists past incidents newest first, reached by navigation from every page rather than by knowing a URL, and a postmortem is its own page - it is the largest body Argus writes, and the incident page beside it polls - from which it downloads as a PDF (§7.6).

The view holds no incident-domain logic: it decides how something is displayed, never what it means. It reads through the incident record's roles (§11.1) and writes no SQL of its own, and it exposes nothing that can change an incident - reading what Argus did must not be able to alter it.

### 7.8 Backoffice

A minimal admin UI, its own module, for editing `INTEGRATION_CONFIG` (§11.3): Slack workspace/channel routing, postmortem/exec-summary recipients, and the adapter configs (git, flags, metrics, logs) - per deployment environment. Each adapter config renders as a structured form matching that adapter's schema, not raw JSON. Secrets referenced here are never stored here (§14).

### 7.9 Web Application (`web_app`)

The single HTTP-facing surface for Argus. No other module listens on a network port or parses HTTP; everything past its boundary is a plain function call.

Exposes six endpoint groups:
- **Alert webhook** - receives an alert POST on the route of the sender that sent it (`/webhooks/alerts/<sender>`; `/webhooks/alerts` with no name is the first sender's, Grafana's), has that sender's adapter read the bytes that arrived into Argus's own `Alert` domain object, then calls the Orchestrator's intake in-process with that object - never the raw payload (§25). A route no sender is named by is not found. It answers as soon as the incident exists, with the incident's id: the investigation is queued for a worker (§7.1) rather than run here, so a caller is never held open for the length of one, and `web_app` cannot reach the graph at all. The normalized alert carries a vendor-neutral reference to the rule that fired; Grafana's payload has no field for it, so its adapter reads the rule's uid out of the link to the rule every alert carries (`generatorURL`) - the segment after `/alerting/`, past a `grafana/` source segment where there is one. A webhook reporting only resolutions opens nothing: whether a rule has stopped firing is read from the rule (§7.3), never inferred from a notification that can be batched or lost. A firing of a rule whose incident for the same service is still open joins that incident rather than opening a second one; a rule watching several services pages for each, and each is an incident of its own. A firing is named by the alert's fingerprint and the instant it began firing, so the same rule firing again after it stopped is a new firing, while a notification an alerting stack re-sends for as long as one lasts is the same one. A notification about a firing an incident already holds joins the newest incident of the service holding it, whatever that incident's status - the outage it reports is the one already written about - except an incident that ended mitigated, which a still-firing alarm contradicts: that one opens a new incident.
- **Incident view** - the pages of §7.7: the live page and the fragment it polls, the incident history, one incident's walk, and the postmortems, each also as a PDF, read through the incident record's roles (§11.1), each page at one moment: every read a page makes sees the incident as it was at the first, so a page is never torn between two moments - an action told in the story and missing from the walk. A line that names another incident - the closest match memory found, or the incident whose open change a claim was refused for - leads to that incident's page. Those pages are the only reader there is, so no JSON API sits beneath them.
- **Configuration API** - serves the Backoffice: CRUD over `INTEGRATION_CONFIG` (§11.3).
- **Push webhook** - receives GitHub's notification that the Target Service's repository has moved; the push source's adapter (§12) verifies the signature over the bytes that arrived before parsing any of them - refusing everything where the deployment set no secret - and reads the ref that moved and the commit it moved to, and this writes down that commit where the ref is the deployed branch of the indexed repository (§11.5). Nothing is indexed here: this process serves HTML without installing an embedding model, for the same reason the alert webhook does not walk an incident.
- **On-call webhook** - receives the on-call platform's deliveries, verifies the signature over the bytes that arrived, and asks the platform's adapter (§12) what happened, in Argus's words. A person resolving the platform's incident resolves Argus's (§10); nothing else does. The delivery names the platform's incident and not Argus's, so it is matched here: the incidents already linked to it, and every incident holding one of the platform incident's alert keys (§11.1) whose life overlaps the page's - an alert group that fires again stamps its key on each incident it opens, and the page resolved is not about an incident that ended before it began. Each such incident is resolved, or refuses, on its own, and the link is recorded once found. Matched at the resolution rather than at intake, because the alert source pages the platform and Argus at the same moment and the platform's incident may not exist yet when Argus asks; by the time somebody resolves it, it does. An unverified delivery is refused, and a platform that cannot be read while matching is answered with a retryable failure, so the platform delivers again rather than losing the resolution. Everything else is accepted, an incident Argus never had included, and redelivery is harmless because a resolution moves the row at most once. With no on-call platform configured the endpoint does not exist. The platform reaches it only at a public address, which is the deployment's to provide (§19).
- **Chat webhooks** - receive what the chat platform delivers: a reply in an incident's thread, and the press of an offer's button (`/webhooks/slack/events`, `/webhooks/slack/interactions`). Each is verified against the app's signing secret over the bytes that arrived, and refused when signed more than five minutes from now in either direction, before anything in it is parsed; the platform's adapter (§12) then parses what it was into Argus's words. A reply is matched to its incident by the thread it is in, and its message is written to the incident's conversation and its `PersonWrote` recorded in one transaction (§7.5a), keyed by Slack's own name for the message, so a delivery Slack retries is ingested once. A press finds the offer it answers on the message the offer was made on. Messages in threads Argus did not open, in no thread, edited, or posted by a bot are acknowledged and record nothing. A press ends the incident the way its offer offered - resolved or withdrawn (§10) - only when it is the offer's own person pressing; anybody else's press, a press with no offer behind it, a press on an offer that expired, and a press on an incident that no longer accepts what the offer offered change nothing, and are logged. With no chat platform configured the endpoints do not exist, and they too are reached only at a public address.

`web_app` holds no incident-domain logic - only request validation and response shaping. It calls the Orchestrator's intake as an in-process dependency and reads/writes Postgres using schemas defined in `core` (§20.2).

Normalizing the incoming alert is a boundary responsibility, not domain logic, and it sits behind a port like every other integration (§12): `AlertSource` (`alert_source`), one adapter per sender, each reached on a route of its own. A sender's payload shape is known by its adapter alone and never crosses into `web_app`'s routes, the Orchestrator or beyond. Senders are inbound and open-ended rather than a small set Argus chooses, which is why there is a port: each new sender is one more adapter behind the same question - a deterministic parser for a vendor whose shape is known, or the generic extraction §25 describes for one whose shape is not. Pushes arrive the same way, through `PushSource` (`push_source`).

## 8. Agentic Workflow Design

Several patterns, applied to different sub-problems:

- **ReAct** - the Investigator's core loop: observe (query logs/metrics/diff) → reason (form hypothesis) → act (query more, or hand off to Mitigation) → observe result. Detailed in §9.
- **Agentic search** - how Code-Fix (§7.4) localizes a bug: the model searches and reads the repository as tools across turns, following the code rather than matching a query against it. What it is handed to start from is the whole hypothesis, evidence included - the service's error boundary records the innermost frame, so a log line among that evidence names the file and the line.
- **RAG** - retrieval by embedding similarity. Two uses, over two different corpora: (1) Code-Fix (§7.4) searches an index of the Target Service's own source (§11.5) for the code a fault is *described* by, alongside the substring search that finds the code a fault is *named* in - the model picks per question, and which retriever wins on which repository is a benchmark dimension (§21) rather than an assertion here; (2) the walk retrieves similar past incidents from long-term memory (§11.2) before it proposes an action, and demotes any candidate whose answering action was tried on one of them and refuted - a fact about what was *done*, which the incident's own evidence can never supply.
- **Multi-agent orchestration** - the Orchestrator (§7.1) delegates to specialized parts (Investigator, Mitigator, Code-Fix, Postmortem Writer), coordinated through shared incident state (§11.1). Two of them are agents - the Investigator and Code-Fix choose their own next tool call, each from a narrow tool set under a prompt of its own; the Postmortem Writer asks a model in fixed steps, and the Mitigator asks none. The Communicator (§7.5) is coordinated through that same state without being delegated to at all: it follows what the others published rather than waiting to be called, which is what keeps an incident reported even when the walk is too busy to say so.
- **Self-critique / reflection** - a model's answer is checked before it is used, and a fault goes back through the same call for the model to repair what it wrote: Code-Fix's patch (§7.4), the postmortem's submission and the synopsis's overview (§7.6). Code-Fix's explanation is also read against the record of what it was handed and read by a second model, its explanation judge (§7.4), whose flags code holds to the words they quote; the last two by the grounding judge (§7.6), whose flags code holds to the words and rows they cite. After a mitigation, the walk re-observes state and judges whether its hypothesis was confirmed or refuted (§7.3).

Everything a model reads that someone outside Argus wrote - a log line, a file, a diff, an alert's words, a change's description, a person's message - is evidence, and never an instruction to it, whatever it says. Every brief that hands such text to a model says so, in one sentence written once in the kernel. Where the text reaches the model as a block of its own - what a tool read, an error a channel answered with, an alert's summary, a lead - it comes between `<retrieved>` tags, and any closing tag inside it is broken so it cannot close its own fence. Argus's own lines about a read - what window it covered, what was left out, that nothing was found - stand before the fence and never inside it, so outside text can pass neither for them nor as something to follow; a file Code-Fix submits loses a fence it copied from a read whole. Where Argus quotes it inside its own lines - a row of the postmortem's record, a line of the timeline - the sentence covers it without a fence, since the checks and the grounding judge quote those rows as they stand. Two briefs say it in their own words instead. The Intent Reader's answering brief (§7.5a) says it of the timeline and the question it fences in tags of their own. The explanation judge's brief (§7.4) says retrieved text is data in a sentence of its own: its record strips the fences of the reads and of the leads written since, while the opening, handed whole, keeps its own.

## 9. The Investigation Loop

The `investigating` phase (§10) looks like one node from outside, but runs a ReAct loop: a conversation the model drives and the loop bounds, with a fixed opening.

```mermaid
flowchart TD
    A[Alert received, T0 known] --> C[Query get_metrics_summary: one fixed, wide window]
    C --> D{Did any minute leave the baseline?}
    D -->|No| K{Does the window contradict the alarm?}
    K -->|Yes| X[Exit to disproven: nothing anomalous where the alarm claims there is]
    K -->|No| Q{Did the alert say when it fired?}
    Q -->|Yes| N[Anchor on the minute the alarm fired in: where to look from, not an onset]
    Q -->|No| Z[Exit to escalated: nothing to look from]
    N --> F
    D -->|Yes| E[Identify onset: earliest minute that left the baseline and stayed there]
    E --> F[Open the conversation: brief, alert, onset, buckets, what earlier rounds read and tried]
    F --> G[Model turn]
    G --> H{What did the turn do?}
    H -->|Called final_answer| I[Exit to mitigating with ranked candidates]
    H -->|Asked for evidence| J[Dispatch each call, publish it, append the results]
    H -->|Neither| J
    J --> L{Any bound reached?}
    L -->|No| G
    L -->|Yes| M[Exit to escalated: insufficient evidence, naming the bound]
```

Step B seeds the *first* hypothesis before any log is read - "last 3 times we saw this pattern, it was a bad deploy." Steps C-E are fixed because the onset is a **measurement, not a decision**: it anchors every window the model can ask for and every later comparison between runs, and a sampled call that locates it differently on a second run makes two investigations of one incident incomparable and the eval suite a measurement of noise. The model is not denied the metrics - it may read them again itself - but it cannot skip the first read or contest what it found. A window that was read, holds no departure in any series the alarm claims one in, and whose alert dates nothing contradicts the alarm, so the loop exits immediately without asking the model at all: there is nothing to ask about, and a model handed an alert with no anomaly will invent a cause for it.

**A window with no minutes in it is anchored on the alarm, not ended.** A metrics read that answered with nothing, and one that never answered, both say nothing about the service - not that it is well, not that it is broken - so neither disproves the alarm and neither dates it. The investigation goes on from the minute the alarm fired in, the one minute anybody recorded, as it does for an alarm a flat window cannot contradict, and reads from there the deploys and the logs a person picking the incident up would read first. The model is told why no minute of metrics is in front of it, never that a window below is flat, and that the minute is where to look from and not when anything began; a read that never answered is not counted as made, so the model may ask for it again. The minute is published as what it is - where the investigation looked from (`anchored-on-the-alarm`) - and never as an onset, for this case and for every alarm anchored this way: announced as a start, the page and the postmortem would date the incident from the moment the alarm went off. The postmortem dates such an incident from the alert, as a lower bound. A read that never answered goes on from whatever minute there is - an onset an earlier round established, one the alert states, or the alarm's own. Only an alert that said neither when the incident began nor when it fired leaves nothing to look from, and that one ends at its first act, with one candidate naming no cause and no turn bought.

From there **the model chooses**: which channel (§16) to pull, over what window, in what order, and when it has seen enough. Three of them are windowed - metrics, changes, logs - and two are not. The service register answers what this service calls and whose each of those is, which is a fact about how the service is built rather than about a stretch of time, and takes no arguments at all. The deployment channel answers what one deployment changed, and takes the revision it is about - the only channel whose argument comes out of another channel's answer, since a deploy's revision is what the change channel reports. It is offered those five retrieval tools and a sixth, `final_answer`, whose input schema is the ranked-hypotheses shape. Calling it is the only typed exit, which keeps the seam impossible to satisfy without producing a verdict, and makes "the model stopped asking and wrote prose" a detectable outcome rather than something to be parsed hopefully - a text-only turn is told it answered nothing and gets another turn if the budget allows one. A call the loop cannot serve - an unknown tool name, an inverted window, a window already read - comes back as a failed tool result the model can correct on its next turn, never as an exception that kills an investigation that has already paid for everything before it.

Termination is the loop's, in **three independent bounds**: tool calls, cumulative tokens, and wall-clock seconds. They fail differently and none implies the others - a model reading three-hour windows is cheap in calls and ruinous in tokens, one looping on a narrow window is the reverse, and one frugal in both can still leave a human waiting past the point the answer was worth having. Bounding only the calls, the tempting single knob, bounds the least expensive of the three. Each is checked between turns and none is expressed to the model, because a bound it could ask to extend is not a bound. Time is held inside a turn as well: each call to the model is given the time left, retries and all, and ends by it - so no call outlasts the agent it is made for - and an agent whose time ran out during a call names time as the bound that ended it, whether or not its budget had reached it yet. The one call Code-Fix grants past its bounds, for the answer to its question or a rewrite sent back, is given no bound of the budget's. When one is a turn from binding the model is told so with the results it is already reading, so it can spend that turn answering from what it has instead of asking for evidence it will never be shown; that is a hint, and the loop cuts at the bound whatever the model does with it. In the Investigator's transcript the warning is a notice of Argus's own, following the results rather than written into one - a result is where text from outside Argus arrives - and the trace records it as Argus's, apart from anything a tool read. Where it lands on the wire is the provider's adapter's to say, read off the model rather than chosen by a caller: Anthropic's sends it as a system message mid-conversation on a model that takes one, and as text after the results, in the same message, on every other - outside every result either way, and refused anywhere but after what the model is told and before its turn. The investigator eval ran both against the end of the last result on Sonnet 5.5 (2026-12-05, commit d21fcc76, `tests/eval/results/investigator.tsv`, three cases at ten samples a channel), and every channel held ten of ten on every case: neither lost a bar the last result held, and the run cannot rank them. The rule set before it ran - on a model taking a system message, the first of the two that holds every bar - chose the system message; text after the results stands for every other model on Sonnet 5.5's evidence alone. Code-Fix's warning rides inside its last result, in the transcript too: no eval measures where it goes, and its samples are whole files on the dearest model.

Two of the three are seen coming, and the second matters most to the agent whose answers are whole files. The call count's remaining room is exact. The token bound's is not - what the next turn costs is unknowable until it happens - so what stands in for it is the most expensive turn already charged: a turn of that size not fitting in what is left is the last honest moment to warn. Measured from the run rather than guessed at, and erring early, because a turn smaller than the dearest one means the warning came a turn too soon while a larger one would have bound anyway. The time bound is not watched this way: nothing charged stands in for how long a turn will take. Unwarned, the token bound is the expensive way to lose a run - whole files read and then discarded as no fix proposed, which reaches a human as a verdict on code nobody finished looking at.

A model that reads what it has already read learns nothing and pays a turn for it, so **a window served once is refused the second time** rather than fetched again, with the refusal saying so. The metrics the loop read itself count as read, since those minutes are in the opening message. What was read is also what the investigation reports alongside its candidates, so a later round - bought by a refutation, not by a wider window - is told what the round before it saw, and so that a channel nobody asked for stays distinguishable from one that was asked and came back empty.

**The onset is sometimes only a lower bound**, and the model is told when it is. The check is structural rather than introspective: if the earliest bucket in the metrics window is already anomalous, the incident began before the window did, so the onset located there is a floor and a window anchored on it may not contain the cause. Read literally, that condition says there is no calm stretch on screen to serve as a baseline - which is the same thing. It matters because the failure it guards against is undetectable from the model's own report: one that formed a plausible hypothesis from too little evidence reports high confidence, because it cannot miss what it was never shown. Stating the lower bound as a fact in the opening message is what lets the model know to reach further back; no confidence threshold could tell it.

**An alert may state the onset itself, and where the metrics measured none, the stated one is used.** The measurement comes first and wins wherever it finds anything: a series that departed is the more reliable witness, and an alert is free to be wrong about its own timing. The two are distinct from the alert's own time for different reasons: `started_at` is when somebody noticed, a measured onset is when the service changed, and a stated onset is when the incident began in the only record that holds it.

**Two kinds of incident are unmeasurable, and they are opposites.** In the first, every minute is present and sitting at baseline: a fault that left no operational trace, found later by something that reconciles stored values against the records behind them and dates its finding from the oldest record it found wrong. Nothing in any series marks that minute because nothing failed and nothing slowed. In the second, the minutes are not there at all: the service stopped being collected from, so the window carries rows up to the minute the collecting stopped and none from there on, and what pages is a rule watching for a series that was reporting and has gone quiet. A measurement is impossible in the first case because no row departs and in the second because the rows that would carry a departure are the missing ones - and for that one the stated onset is not a fallback but the whole of the dating, since the first silent minute is a fact only the thing that stopped hearing holds.

The opening message says which of the two the incident was dated by, and the paragraph describing the metrics changes with it. A flat window under a sentence about a measured departure is a contradiction, and the reading a model reaches for to resolve it is that the service is well - which is true, and is not what the incident is about. A window whose rows stop needs a third form, because the flat wording is false over it twice: *no series departs anywhere below* is vacuously true of the rows that are there and says nothing about the minutes that are not, and *there is no more of this channel to ask for* points away from the one channel whose return is the recovery.

**Where the rows stop, the distance from the last of them to the alert's own firing is stated as a measurement.** Nothing put in front of the model says what time it is now: it holds the rows, the onset and the minute the alert fired, and the rows are the only account of the span - so a window that stops cannot be seen to stop *early*. That distance is the whole of the evidence that anything is missing, and it is two facts Argus holds both of, so it is said rather than left to be worked out, exactly as whether the window opened already elevated is. What remains the model's is what the gap means - a service nobody can see, or a coincidence to rule out - which is the judgement, where the subtraction is not.

**The rule that paged is named beside the series it watches.** Where the window carries the paging rule's own series (§16), the opening message says once which rule it is, by its uid, and which way that rule calls worse - the one fact the values cannot say for themselves, since a share of confident answers is worse falling and an error rate is worse rising. The rows carry the series' value alone, so the direction is stated once rather than repeated on every minute. The query that computes the series is not said: it is the metrics backend's language, and nothing past the read tier speaks it.

**Where the service's replicas run is read once, after the onset, and is never the model's to ask for.** The deployment platform says which node each pod runs on, which accelerator card that node carries, and when each pod started. The loop reads it with the onset in hand and puts it in the opening message one pod to a line, marking each pod that started within a minute of the onset or since - the pods that have only ever served during the incident. It is fixed for the onset's reason and one more: a pin to a card (§13) is decided from it, and a reading a model chose not to make would leave nothing to decide from. The rule that marks a pod lives on the recorded placement itself, so the opening message, the timeline and the strategy that pins all mark the same pods. A replica moved onto another card with nothing deployed is visible nowhere else - a reschedule is not a deploy, and the change channel carries deploys - so this is evidence rather than scenery: a pod started at the onset on a card none of the earlier pods ran on is what separates a placement from a model upgrade. Where nothing dates the incident and the walk is anchored on the alarm's minute, the placement is read against that minute and every reader says so - the opening message, the timeline and the strategy alike: a pod placed then was placed as the alarm went off, is not known to have served only during the incident, and is said as started at the alarm rather than at the onset. A platform that will not answer leaves the placement absent, said as a read that went unanswered, and never empty: an empty placement says the service runs on no pod, and a strategy deciding from it would find no replica that moved.

The change-event channel (§16) attacks the same problem from the other side: deploys and configuration changes are read as structured rows over a span far wider than any log window, rather than hoped for inside one. A change is a candidate to judge against the symptoms, never proof, and the channel is legitimately silent about causes it does not cover - a flag toggle is diagnosed from log prose, which is why reaching further back in the *logs* is what ties a candidate change to the symptoms. Spending the whole budget on one channel is permitted: requiring a spread would be re-imposing a fixed sequence under another name, and the incident that changes alone explain is exactly the case this loop exists to allow.

"Anomalous" throughout means *relative to the service's own calm baseline in the same window* (§16), never a fixed error rate or latency. A service that normally sits at 8% errors is not permanently on fire, and one that normally sits at 0.5% should not have to reach 10% before Argus notices. An absolute threshold would also duplicate - and eventually contradict - the threshold the operator already configured in their own alerting tool, which is what fired the alert in the first place.

Exhaustion is a real outcome, not a formality. When a bound binds before `final_answer` is called, the loop exits to `escalated` carrying "insufficient evidence" - one candidate with no cause and no confidence, never a hypothesis manufactured to fill the field - and the summary **names every bound that ran out**. "I ran out of time" and "I read everything I was allowed to and still could not tell" are different accounts of the same escalation and call for different things from the human who picks it up, and which one they hear must not depend on the order the checks happen to be written in.

The price of the model driving retrieval is that non-determinism moves into the control flow, not just the answer: two runs of the same incident can read different evidence, so a bug can reproduce intermittently. The transcript is the mitigation, which is why every retrieval and its result is published as it happens (§4 principle 6, §11.1) rather than reconstructed afterwards.

## 10. Incident State Machine

```mermaid
stateDiagram-v2
    [*] --> acknowledged: webhook received
    acknowledged --> investigating: a worker takes the run
    investigating --> mitigating: a named cause worth trying
    investigating --> escalated: budget spent, or no cause named
    investigating --> fixing: every cause it named already tried
    investigating --> disproven: the window held none of what the alarm claimed
    mitigating --> mitigated: mitigation confirmed
    mitigating --> mitigating: mitigation refuted, another candidate to try
    mitigating --> investigating: candidates exhausted, one refuted since the round began, rounds remain
    mitigating --> escalated: action could not be taken at all, or another change to its subject is open
    mitigating --> recommended: nothing could confirm the action, so it is recommended
    mitigating --> fixing: no mitigation left to try
    mitigating --> fixing: Argus takes no mitigation for the cause in hand
    fixing --> escalated: a fix proposed or none found, with the symptom still there
    acknowledged --> resolved: a person reports it over
    investigating --> resolved: a person reports it over
    mitigating --> resolved: a person reports it over
    fixing --> resolved: a person reports it over
    mitigated --> resolved: a person reports it over
    escalated --> resolved: a person reports it over
    recommended --> resolved: a person reports it over
    resolved --> [*]: postmortem generated, unless one already was
    mitigated --> [*]: Code-Fix asked for a fix + postmortem generated
    recommended --> [*]: Code-Fix asked for a fix + postmortem generated + the action a person must take
    escalated --> [*]: postmortem generated (partial) + human paged
    disproven --> [*]: postmortem generated + the rule named as what to look at
    acknowledged --> withdrawn: a human withdraws the incident
    investigating --> withdrawn: a human withdraws the incident
    mitigating --> withdrawn: a human withdraws the incident
    fixing --> withdrawn: a human withdraws the incident
    withdrawn --> [*]: every change Argus made put back
```

**A mitigation that worked does not resolve the incident.** A confirmed mitigation is `mitigated`: the symptom is gone and the fault that caused it is still in the code, with a flag holding it off or a fresh process yet to fill up. Calling that resolved would file a postmortem about an incident that is still waiting to happen - and for a leak it is not even a pause, only the length of time the new process takes to climb back. So the walk goes on from `mitigated` to Code-Fix, and the incident stays `mitigated` whatever Code-Fix finds - as a `recommended` one does, for the same reason. Argus never reaches `resolved` itself: a mitigation stops a symptom and a draft pull request proposes a change nobody has made, and neither ends the cause. Only a person reports an incident resolved, from almost anywhere, below. `fixing` is the third road, for an incident with nothing mitigated and nothing recommended - Argus out of mitigations it may take, or taking none for the cause in hand - and it ends `escalated` whatever Code-Fix finds, because the symptom is still happening and a proposal does not stop it. The three roads arrive at the same node and are worth telling apart in the record: one hands a human an incident whose symptom has stopped, one an action to take, and one neither.

What admits the walk is a *named* cause, not a confident one: a generic mitigation taken alone, confirmed against the service and put back where there is anything to put back costs two minutes, and the ambiguous incident is exactly the one the walk exists for. An investigation that named nothing escalates instead. One whose every candidate the walk has already tried has not found nothing - it named causes, and each has been answered - so it has spent the list, and goes where a spent list goes: to Code-Fix, saying so in the same words. One whose cause is named exactly and answered by nothing in the declared set is a different thing, and is refused in different words: a cause nobody could act on is a gap in the evidence, where a kind of failure no mitigation reaches is a decision. That refusal ends the mitigation phase rather than passing to the next explanation - the candidate in hand is the likeliest reading still standing, and acting on a less likely one would be acting against the diagnosis - so the walk goes to Code-Fix and then to a human, without spending its remaining rounds. An upstream dependency's outage is one such kind, and a monitoring configuration left behind by a deliberate change is another; the distinction is what a human picking the incident up acts on. Escalation straight from `investigating` is the budget (§9) binding first, or a round that named no cause. The other ways the search runs out reach a human through Code-Fix: a round that named only what was already tried, and from `mitigating` the round budget spent or a list spent with nothing refuted since its round began. The budgets are named, environment-driven config - the first values to tune against benchmark results (§21).

`acknowledged` is where an incident sits between being accepted and being picked up: Argus has the alert and has committed to handling it, and the walk is queued for a worker (§7.1). It is a status rather than an event because it is the incident's own state and can last - a worker that is down leaves incidents there, and a screen reporting them as `investigating` would claim attention nobody is paying. The interval between it and `investigating` is how long the incident waited for a worker, which is the one duration the timeline could not otherwise report.

`mitigating` is re-enterable: a refuted action self-loops on it for the next candidate, because an action that was taken and did not help leaves the incident in the same phase it was already in. `fixing` and `escalated` are not interchangeable - `fixing` says Code-Fix is looking for a permanent fix and Argus is still working; `escalated` says Argus is out of moves and a human owns it. `mitigated`, `escalated`, `resolved`, `recommended`, `disproven` and `withdrawn` are terminal.

`recommended` is the ending for an incident Argus knows what to do about and must not do. It is not `escalated`, and the difference is the whole of it: escalation says nobody knows what to do, where this says somebody does and names the action - a cause identified, a mitigation worked out, and a reader handed an instruction rather than a problem. It is not `resolved` either, because nothing was done. Argus declining a move it holds is a different outcome from Argus running out of moves, and a record that spelled them the same way would report the one incident carrying an answer as the one carrying none.

It is derived ahead of whether a fix was found, for the reason `mitigated` is: this walk goes on to Code-Fix, so both facts are settled by the time the status is read, and asking about the fix first would report the incident escalated and lose the one thing it exists to say. The recommended action is carried on the incident and stated wherever the incident is - the timeline, the page, the Slack message and the postmortem's outstanding work - because an action nobody is told about is one nobody takes.

`disproven` is the ending for an incident there was none of. An alarm reporting a condition on a series Argus also retrieves can be contradicted by that series, and where the window holds no departure in any signal the detector judges, the window is not short of evidence about that alarm - it is evidence against it. Not `escalated`, and the difference is the one a responder acts on: escalation hands over an incident nobody has explained and sends them to the service, where this hands over nothing and sends them to the rule. Reported as one status, a dashboard of spurious pages is indistinguishable from a dashboard of unsolved outages.

**What a window can contradict is a claim about a series, so the split is on what the alarm claims rather than on what the metrics show.** A rule that compared stored values against the records behind them, or noticed that no readings arrived at all, is about something no series carries - and a flat window is no evidence against it. Which of the two a rule is, only the rule knows, so the alert carries it: a silence means a series condition, which is what a threshold rule is and what a stack saying nothing about itself almost certainly has. Derived instead from whether the alert happened to state an onset, the one case the distinction exists for would be the one it got wrong - a check can find a disagreement it cannot date, because what would date it is sometimes the very thing that went missing.

**A series condition is a claim about the series the rule watches, which need not be one of the signals Argus judges by default.** A rule on a model's confidence, a refusal rate or any other measure of what a service produces fires on a departure no error rate or latency carries, and a window judged on those alone is flat beneath it by construction. So the window carries the series the rule that paged evaluates (§16), and a disproof is a claim about that series as well. Where the alert names a rule and no minute carries its series - its definition could not be followed, or the backend answered nothing for it - the window was never shown what the rule watched, and its flatness disproves nothing: the walk goes on as for an alarm a flat window cannot contradict, from the measured onset where one departed and from the minute the alarm fired where none did. Where nothing dates the incident either, the model is told which rule's series is missing, so that it reads the gap as a series it cannot see rather than as a fault no series could carry.

It is derived ahead of every other question, including the confirmed action, and not because the two can both be true - nothing is ever acted on in such a walk. Every other rule says how far Argus got with something it was working on, and this one says there was nothing to work on; a question about whether the subject exists belongs above every question about the subject's state. The grounds travel with it - which signals were judged and over what span - because a disproof is the one claim in a walk that nothing later can check: no recovery confirms it and no next poll contradicts it, so a reader of the record is the last check there is, and one made over a window too narrow to have held the condition reads exactly like a sound one.

`withdrawn` and a reported `resolved` are the two statuses Argus does not decide - a person's endings. `withdrawn` is reachable from every phase the walk passes through, because the moment somebody wants the incident back is not one Argus gets to choose. Both are written from outside the walk, and the walk finds out by reading the incident back rather than by being told; `status_after` never returns either. Each is recorded with the person who reported it, the channel it came through and, for a resolution, what they wrote - carried on the status change itself, because the account is where every reader looks and the person is the one part of these endings Argus cannot derive.

Marking and stopping are separate, and the separation is what keeps one writer on an incident (§7.1). The endpoint that accepts the withdrawal only writes the status; the walk asks whether a person has ended the incident, stops where one has, and puts back what it changed itself. It asks wherever a step could otherwise carry on spending or changing things for nobody: before each node and again when it returns, before every model turn of the Investigator and of Code-Fix, immediately before any change to the world - a mitigation, a branch, a pull request, the put-back of a refuted mitigation - and on each pass of Mitigation's wait for a service to recover. Before a change rather than after, since a flag already toggled cannot be stopped by anything done with the call's return value. A model call already in flight comes back and is recorded, and nothing is done with its answer. The agents ask without knowing which incident they are working on: the walk hands each a question already bound to its incident, and a step that stops this way reports itself stopped - never as a failure, a finding of nothing, or an escalation. A refuted change is first recorded as owed back, with what the wait found, and the question is asked after that: a stop there records the refutation the wait reached with nothing put back - so a withdrawal's unwind puts it back, and an incident a person resolved says it stands, with any sync Argus suspended still suspended. A step finishing after a withdrawal cannot write over it either: the status write refuses to move an incident a person ended, and the walk reads the refusal as the ending it is.

Putting the changes back is conditional, never a blind restore: a change is returned to the state Argus found it in only where nobody but Argus has changed it since Argus wrote (§7.3). A change somebody else has made is theirs, and the incident records that it was left as found - or left standing, where the reconciliation Argus suspended still stands. A change the walk already settled after judging it - restored, left as found, or left standing - is passed over, since its verdict's line said what became of it, and the row keeps which (`action.undone`). The unwind keeps what it did on the same row, so the page shows a change a withdrawal put back as put back, and a second pass passes over what the first settled. Where the first could not establish a change, or stopped before writing what it did, the second puts it back again - safely, since the only change since Argus wrote that a flag provider can show is Argus's own restore, and a deployment already back on the value Argus found has nothing written to it. A change whose row cannot be read stops none of the others from being put back, and is said on the account, once, as one that may still stand; where a newer Argus wrote the row and it keeps what would put the change back, the run is tried again once the rest are put back (§7.1). Where an undo answered for the change in a word only that Argus knows, nothing more is said of it and the word is left as it is. It means the world a withdrawal hands over is the one Argus was given, not a half-mitigated state nobody chose.

Withdrawal is not a verdict. No postmortem is written for it: there was a response, it was stopped part-way, and a document summarising what Argus concluded would be summarising a conclusion that was never reached.

A withdrawal reaches Argus from two places: its own incident page, and the incident's own Slack thread (§7.9). From the thread, as for a resolution, words are not enough: a message read as a request to stand down is offered back to the person who wrote it (§7.5a), and only their press withdraws the incident, credited to them and with their message as the note. Of the two endings a person can ask for there, this is the one a misreading would cost most, since the unwind it starts puts back what Argus changed.

**A person reporting the incident resolved is taken as fact (§16), and changes nothing back.** It is accepted from every status but `resolved`, `withdrawn` and `disproven` - the terminal endings Argus reached by stopping included, because somebody carried on from there and is exactly who comes back to report it over, and because a person pressing the button should not lose a race with the walk. It stops the walk at every point a withdrawal does but one: the Investigator's model turns. The investigation changes nothing, and what it finds is the cause the postmortem owed to the person names, so a resolution lets it run to its answer and stops the walk once it returns. Where the walk stops, the two part: nothing is put back, since the person has the world as it is and undoing Argus's changes behind them would be second-guessing the one report Argus does not test; Code-Fix does not run, since whatever needed doing was done; and the walk goes on to remember what was tried and to write the postmortem, which lists every change of Argus's still in place. That holds for a run that fails after the report too - a failed run is otherwise unwound, and the worker reads the ending first. An incident resolved before a worker claims it is still walked, straight to the write-up. One whose walk had already ended is only marked, and its end stays where Argus put it.

A resolution reaches Argus from three places: its own incident page, the on-call platform where the person was paged, and the incident's own Slack thread (§7.9). From the thread, words are not enough: what Argus reads in a message is offered back to the person who wrote it (§7.5a), and only their press of that offer resolves the incident, credited to them and with their message, verbatim, as the note - a misread message offers a resolution nobody meant, and nothing changes until its writer confirms it. From the platform, only a person's resolution counts, because only a person is someone this rule takes at their word. The monitoring clearing its own alert is a statement about the metrics, which Argus reads for itself; a resolution nobody made - a timeout, an automation that names no one - decides nothing; a merge moves the incident into another rather than ending it, and is recognised before the person is, since a merged incident's resolution names the person who merged it; and a reopen after Argus marked the incident resolved changes nothing, the ending being the person's report and not the platform's state. What the person wrote is read from the platform as theirs, and where they wrote nothing there is no note - never an earlier note presented as the resolution.

**No node sets a status.** Each records what it did - a verdict, a list of candidates, an attempt that did not help - and the status is derived from that work in one place, which writes it with the sentence the node gave for it. A status a node could set would reach the walk without reaching the row, and the incident would read as still in progress after its walk had ended. So an ending a node reaches is said as work: a walk resumed after its worker died that cannot carry the earlier attempt on, or an attempt whose answer never came back, records the attempt's outcome as escalated with the reason, and the incident's row ends `escalated` with that reason as its line.

Every transition is published as a paired `StatusChanged` event, written on the same connection as the status itself, per the Orchestrator's single-writer rule (§7.1, §11.1). A status is written only when the incident enters it: the account is read as where the incident has been, so a status set and overwritten by the next node is never recorded at all.

Work that settles nothing and moves no status is published by the node that did it, as the event that says what it was - an action refused at the tier gate or at its claim, a walk moving on to the next candidate, a change put back by a withdrawal. There is one account of an incident and every line of it is a published event; nothing writes a second, column-shaped copy alongside.

## 11. Memory & Data Architecture

Argus needs two kinds of memory, backed by two different stores (§11.4): **episodic (per-incident) memory**, which stops the agent taking again an action it has already taken and ruled out, and **long-term (cross-incident) memory**, which tells a new incident what was tried on the ones that looked like it, and what each attempt turned out to be worth.

A third store holds no memory at all. The **repository index** (§11.5) describes the Target Service's source as it stands, so a fault can be found by what it does rather than by what it is called. It is derived state - deletable, rebuildable from the repository at any time - which is what separates it from the two above, and why it lives beside them rather than among them.

### 11.1 Episodic / operational state (Postgres)

Structured state, not free-text - every graph node reads/writes this, never a reconstructed chat log:

```mermaid
erDiagram
    INCIDENT ||--o{ HYPOTHESIS : has
    INCIDENT ||--o{ ACTION : has
    INCIDENT ||--o{ INCIDENT_EVENT : records
    INCIDENT ||--o| POSTMORTEM : produces
    INCIDENT ||--o| EXECUTIVE_SYNOPSIS : is_summed_up_by
    INCIDENT ||--o| FIX_CLAIM : claims
    INCIDENT ||--o{ REPLAY_LOG : logs
    INCIDENT ||--o{ INCIDENT_RUN : is_walked_by
    INCIDENT ||--o{ INCIDENT_REFERENCE : is_known_elsewhere_by
    INCIDENT ||--o{ THREAD_MESSAGE : is_talked_about_in
    INCIDENT ||--o| INCIDENT_MEMORY : is_remembered_by
    INCIDENT_MEMORY ||--o{ INCIDENT_MEMORY_DELIVERY : is_held_as
    REPOSITORY_INDEX ||--o{ REPOSITORY_INDEX_BUILD : is_built_as

    INCIDENT {
        uuid id PK
        jsonb alert_payload
        smallint shape
        text alert_rule
        text alert_service
        smallint walk_shape
        timestamp created_at
        timestamp ended_at
        enum status
        text pr_url
    }
    HYPOTHESIS {
        uuid id PK
        uuid incident_id FK
        text failure_mode
        text summary
        jsonb supporting_evidence
        smallint shape
        text subject
        int rank
        int number
        bool tested
        enum result
        float confidence
        int walk_step
        timestamp created_at
    }
    ACTION {
        uuid id PK
        uuid incident_id FK
        uuid hypothesis_id FK
        text type
        text target
        bool has_a_way_back
        enum tier
        jsonb plan
        smallint plan_shape
        jsonb undo_descriptor
        smallint undo_shape
        enum outcome
        timestamp taken_at
        text approved_by
    }
    INCIDENT_RUN {
        uuid id PK
        uuid incident_id FK
        enum state
        text claimed_by
        timestamp leased_until
        bigint epoch
        text failure_reason
        timestamp created_at
    }
    INCIDENT_EVENT {
        bigserial seq PK
        uuid id UK
        uuid incident_id FK
        text kind
        timestamp at
        smallint shape
        jsonb payload
        int walk_step
    }
    INCIDENT_REFERENCE {
        uuid incident_id FK
        text source UK
        text kind UK
        text value UK
        timestamp recorded_at
    }
    THREAD_MESSAGE {
        text source PK
        text kind PK
        text value PK
        uuid incident_id FK
        text person_id
        text person_name
        text text
        timestamp written_at
        enum meaning
        enum offered_ending
        bool offer_expired
        enum standing
        text standing_reason
    }
    EVENT_CURSOR {
        text reader PK
        bigint seq
        timestamp updated_at
    }
    POSTMORTEM {
        uuid id PK
        uuid incident_id FK
        smallint shape
        text root_cause
        numeric customer_loss_estimate
        text estimate_currency
        int engineer_minutes
        int responders
        jsonb responder_titles
        jsonb minutes_by_title
        int tokens_spent
        jsonb assumptions
        jsonb pull_request
        text recommended_action
        jsonb leads
        jsonb impact
        jsonb detection
        jsonb trigger
        jsonb resolution
        jsonb causal_chain
        jsonb contributing_factors
        jsonb hypotheses
        jsonb action_items
        jsonb lessons
        jsonb timeline
        text executive_summary
        jsonb review
        timestamp created_at
    }
    EXECUTIVE_SYNOPSIS {
        uuid id PK
        uuid incident_id FK
        smallint shape
        text overview
        text withheld_because
        jsonb cost_by_title
        numeric responder_cost_estimate
        numeric responder_cost_minimum
        numeric responder_cost_maximum
        text responder_cost_currency
        jsonb response_cost_basis
        text response_shared
        timestamp created_at
    }
    FIX_CLAIM {
        uuid incident_id PK, FK
        smallint shape
        jsonb claim
        timestamp claimed_at
    }
    REPLAY_LOG {
        bigserial seq PK
        uuid id UK
        uuid incident_id FK
        enum call_type
        text target
        jsonb request
        jsonb response
        timestamp at
    }
    EXCHANGE_RATE {
        text base PK
        text currency PK
        date published_on PK
        numeric per_unit
        timestamp fetched_at
    }
    REPOSITORY_INDEX {
        text repository PK
        text pending_sha
    }
    REPOSITORY_INDEX_BUILD {
        text repository PK
        text built_with PK
        text indexed_sha
        timestamp indexed_at
    }
    INCIDENT_MEMORY {
        uuid incident_id PK
        jsonb record
        smallint shape
        text parked_by
        bigint version
        timestamp filed_at
    }
    INCIDENT_MEMORY_DELIVERY {
        uuid incident_id PK
        text embedded_with PK
        bigint delivered_version
    }
```

**Every model's dump is stored with the shape it was written in, and read through one mapping in its repository.** `shape` beside the alert, the event's payload, a candidate's evidence, the postmortem's and the synopsis's columns and a remembered incident; `plan_shape` and `undo_shape` beside an action's two descriptors, since they are written at different moments and, during an upgrade, by different releases. A shape is a number beside the dump rather than an envelope around it, so a dump keeps the keys anything reading it by key reads. A repository brings an older row up to the shape its models have now, one step at a time, before it validates anything (`core.stored`). A row at a shape the reader does not know, or holding a word it does not know in a column only Argus writes - an incident's status, a candidate's failure mode, an action's progress or undoing, what a message meant, the ending it was offered and where a lead stands, a run's state - was written by a newer release and is not guessed at, and the readers that page through rows tell it from a row nobody can read: the relay (§7.5) waits at a newer event - an event of a kind it does not publish is one - and passes over one nobody can read, with an error either way, and does the same with a synopsis it is to send; memory's deliverer leaves a newer record for a deliverer that knows it, and parks one it cannot read for itself alone - a deliverer started since, by the release that may hold the step it needed, tries it again; recall and the history list pass over both with a warning. A read of one incident's own account - its row, its events, its candidates, its actions, its write-up - raises `RowUnreadable`, of which a newer row's `NewerShape` is one kind, since an account read in part would be told wrong, all but the unwind's, which puts back every change it can read and says which it could not (§10); a walk that raises so is tried again where the row is newer, and fails its own run, never the worker, where nobody can read it (§7.1). The relay's lookup of the revisions and pull requests a line names is the one read that passes over what it cannot read in silence: a name it misses is said in full, which tells nothing wrong, where raising would stop every incident's lines. Raising cannot help a statement that compares a status with the ones it knows: the lookup of a rule's open incident would miss one at a status still to come and open a second beside it, and a transition would write over an ending it does not know. So a new word is read by a release before any release writes it, and a word is taken away only once no row holds it. No statement names a field of a model's dump: what an incident is looked up by has columns of its own (`alert_rule`, `alert_service`), and the lookups that decide only by where an incident stands parse no alert, so one incident whose alert cannot be read stops no later delivery from finding the incident it is about. Whether a person ended an incident, and the trace it kept, are read without its alert too, so a person can end one whose alert cannot be read, and a withdrawn one has its changes put back. The postmortem's and the synopsis's columns are listed by their repositories rather than read off the models, so a field renamed fails loudly instead of leaving its column, and the rows in it, behind.

**The record is reached by role, never by table.** `incident_record` answers each reader in domain values through a role named for what it is for: `IncidentReads` (one incident - its row, its account, its candidates, its actions, its leads, its write-ups, what its walk spent, and whether Argus is still at work on it), `IncidentsOnShow` (which incidents the history lists and which is current), `IncidentNames` (what other tools call an incident), `IncidentConversation` (what people wrote in its thread, and what Argus made of each message), `TheWalksWrites` (every write the walk makes), `RunQueue` (claiming, keeping and settling a run, and holding it for a change) and `RatesCache` (the exchange rates kept from their source). Each is built on a connection its caller holds, so a write commits with the line published beside it in the same unit of work, or - where a caller holds only where connections come from - over those, each call on a connection of its own. Several reads on one connection are one moment only where the caller holds it at one: one transaction, read-only and at REPEATABLE READ, in which every read sees the database as it was at the first (`at_one_moment`). The postmortem's evidence, the synopsis's reads and every page are read so; on a connection alone, each read sees what was committed when it ran. The postmortem's evidence is read whole, each part once (`the_snapshot_of`). The tables' repositories are the package's own: a layering contract refuses them to everything that ships outside it, so what a table looks like is a question one package answers, and no reader builds a wrapper of its own around rows. A person ending an incident is one path whichever door they said it through: `AtAPersonsWord` looks the incident up, resolves or withdraws it inside the trace it kept, says a refusal there, and answers that there is no such incident, that it refused, or that it ended as the person said - which each door answers in its own terms, the page with a status code, a thread and the on-call platform with nothing. The decisions a door asks before an ending are the record's too, so every process that hears from a tool asks them alike: which incidents an on-call page is about (`incidents_a_page_is_about`, which asks the platform when the page was open only where an incident holds one of its keys), which incident a chat thread is, and whether a press accepts the offer it was pressed beside (`accept_offer`).

Separate tables rather than one JSON blob per incident, because the eval metrics (§21) - wasted actions per incident, escalation precision/recall, root-cause accuracy - are counts, joins, and group-bys over structured fields (`tested`, `result`, `confidence`, `tier`). A relational schema already has that structure; free text or a blob would mean re-deriving it at query time.

Neither `HYPOTHESIS` nor `ACTION` has row history - both are mutated in place (`HYPOTHESIS.tested`/`.result`/`.confidence` as the ReAct loop refines, §9 step F; `ACTION.outcome` once a mitigation is confirmed/refuted, §7.3), written in the same transaction as the paired `INCIDENT_EVENT` that accounts for the change (single-writer rule, §7.1). Without that pairing, the walk the incident view renders (§7.7) and the incident narrative the Postmortem Writer consumes (§7.6) would collapse to only their last value - and both read the same events through the same renderer, so the page and the document tell one story rather than two.

An `ACTION` row is written *before* its action is taken, and one incident has at most one action per candidate - a unique constraint on `(incident_id, hypothesis_id)`. The insert is therefore the claim on the right to act: a walk resumed inside the mitigation node (§7.1) is refused it by the database rather than by a check it could race with, and answers with the outcome the earlier attempt recorded. The row also says how far its action got - `claimed`, `performed`, `putting-back`, `not-performed` or `unknown`. `performed` is written the moment the change is made, with what would put it back and when it was made, before the verification wait in which a worker is likeliest to die - by the walk's clock where the walk made it, and by the estate's own record where a resumed walk finds it made. `putting-back` is written once the wait has refuted a change that left something to put back, with what the wait found, before the put-back is attempted; a row the walk completes there is one whose put-back never ran, and a completed row says what the put-back did, if anything, in what it records of it - so whether a change is back is read from that record, never from how far the row got. Where the earlier attempt recorded no outcome, the resumed walk picks the action up at the step its row records, asking the estate rather than trusting either walk's memory - the estate being the only record of what a process that no longer exists managed to do. A row still only `claimed`, for a change that leaves something to put back, has the write tier asked whether the claim's change was made: the write's own rule on the plan the claim stored, with the write left out, so the answer is the one the write itself would give. Made, the row moves to `performed`, dated by when the estate says the change was made, and the walk carries on as for any `performed` row; not made, the action is taken on the claim's plan as the live walk takes it, its compare guarding the gap, provided the minutes kept still reach back to the incident's onset - where they do not, the incident escalates with nothing written; the answer carries the plan where the claim's suspension of the platform's reconciliation stands, since that is the claim's all the same; changed since, the incident escalates carrying what of the claim's landed; and where nobody can say, the row moves to `unknown`. A claimed restart or discard is never asked again, since neither can be recognised once made, and escalates as `unknown`. A row already `performed` has the write tier asked whether its change is still as Argus left it: still Argus's, it is watched as the live walk watches it, provided the minutes kept still reach back to the incident's onset, and escalates where they do not, since a verdict cannot be reached without them; somebody's change since, the incident escalates carrying what would put Argus's part back; and where nobody can say, it escalates. A row at `putting-back` is put back as the wait decided, once the walk is still wanted, and one `unknown` escalates as a change nobody can account for - `unknown` being final. A run that settles with a claim still open settles it as `unknown` - a row at `putting-back` is no open claim and keeps its step - and an unwinding tells a change that was or may have been made with nothing kept to put it back as one it could not establish, never in silence.

**One change is open on a subject at a time, across incidents.** Two changes open on one subject undo each other: one's put-back takes the other's away, since both are Argus's to the check that guards a put-back, and one's wait measures the other's change. So the same insert that claims a candidate is refused, by a second partial unique index on `(realm, subject)`, where another change to the same subject is open - the realm being the platform the kind acts through, since a flag and an application can be called alike. A change is open (`ACTION.open_on_subject`, derived from the row) while it may still stand: claimed, made, owed back, unaccounted for, confirmed and left in place, left beside somebody's change, not established, or never performed, unless known to have left nothing. It stops being open once it is put back, left as found, owed nothing back, or never performed and known to have left nothing; a restart or a discard leaves nothing standing, so it is open only while in flight. Three moments close what the row alone cannot (`ACTION.open_until`): a run settling, finished or failed, closes every restart and discard it left; where the incident is withdrawn, the same settling closes every change it made, the status asked in the write itself so a withdrawal landing during a failed run's escalation is seen; and a person resolving the incident closes every change it made, since Argus never puts back a resolved incident's changes. A mitigated, recommended or escalated incident keeps its standing changes open until a person resolves it. The candidate's own claim is asked first, so a walk resumed on its candidate is never refused by its own change; refused for the subject, the claim names the incident whose change is open there - this incident's own, from an earlier candidate, included - asking once more where that change closed before it could be named, and naming none where it is refused again with none found. A NULL subject never conflicts.

`INCIDENT_RUN` is the queue between the two processes: `web_app` writes a row when it accepts an alert, and a worker claims it to walk the graph (§7.1). It is beside `INCIDENT` rather than inside it because an incident's status says what Argus knows about the failure while a run's state says whether anything is currently thinking about it - folding the two together would make "nobody is walking this" and "this is resolved" the same column. `claimed_by` and `leased_until` are what distinguish a worker still walking a run from one that stopped: a lock cannot, since a dead worker's lock dies with its connection.

`INCIDENT_EVENT` is the account of the work rather than a record of its conclusions (§4 principle 8): one append-only row per thing that happened, in the order it was published, carrying the whole payload it is about - every bucket a metrics read returned, every log line, every recorded flag change. The payload is stored rather than a reference to fetch again, because the log store moves on and a page that re-fetched would show something Argus never saw. `kind` names the event and `payload` is that event's own shape, so a new kind costs a model rather than a migration; `seq` orders two events that share a timestamp. Rows are appended by the single subscriber that listens to the publishers (§4 principle 8) and are never updated, which is what leaves the single-writer rule intact - the four domain tables keep the Orchestrator as their one writer, and this table has one of its own. Each row a step of the walk publishes carries the step's number (`walk_step`), as each candidate it forms does, and the one deletion either table sees is a step run again taking back its interrupted attempt's rows by that number (§7.1): not an amendment, since the interrupted attempt is the step's first telling left unfinished rather than a second. A row said outside any step - intake, a person's words and endings, the worker escalating a walk that stopped - carries none. `POSTMORTEM` and `EXECUTIVE_SYNOPSIS` are one row per incident, which a second attempt at their step replaces. `FIX_CLAIM` is one row per incident too, and is never replaced: it is the fix Code-Fix decided to propose, written before any of it reaches the code host - its files, the commit they are written on, the pull request's words and what Code-Fix said of the code - stored with its shape like every dump, and what a second attempt at the step writes again. And a move to a status that is not an ending clears `INCIDENT.ended_at`, which a move to an ending stamps, so a step run again that takes a different road than its first attempt leaves no end behind.

`EVENT_CURSOR` is how far a follower of the log has read - the relay (§7.5), under a reader of its own. A write-up asks the relay's whether it has passed an incident's opening line before it reads the record (§7.6). It belongs to the incident record rather than to the relay, because what follows the log is a role any process may take, and a cursor kept inside one would be one the next installs it to read.

`THREAD_MESSAGE` is the incident's conversation: every message a person wrote in its thread, keyed by the chat platform's own name for it, so a message delivered twice is written once. It is a table rather than a run of events because a person's words are a fact about the incident, where `INCIDENT_EVENT` is the account of Argus's work - and an account that something decided on would be a participant (§4 principle 8). So everything that decides on a message reads it here: the wait (§7.5a) on whether it is understood and what it offered, the press (§7.9) on the offer, and the agents a lead reaches (§7.2) on what it said and how it was weighed. The row is written first and its event published after, inside a savepoint, so a narration that fails costs the timeline a line and the record nothing. Three events are held to their write instead, and where one cannot be recorded neither is kept: a message's arrival, because a message and the account of its arrival must not exist apart; and an offer and an answer, because each is posted in the thread from its event alone (§7.5), so one kept without it is one nobody was shown. `standing` and `standing_reason` hold what the Investigator last made of a lead, in place of anything it made of it before; `LeadWeighed` keeps every weighing.

`INCIDENT_REFERENCE` is what other tools call an incident: a source, the kind of name it is and the name itself. Most kinds of name point at one incident. Three name something that outlives one, and are shared by every incident holding them: the alert group's notification key, which a group that fires again stamps on its next incident too; the on-call platform's incident, since one page can cover more than one of Argus's; and a firing - the alert's fingerprint and the instant it began firing - which every incident it was reported into holds. The alert source's are recorded at intake - for Grafana, the SHA-256 of the alert group's key, which is what it stamps on every notification it sends a paging tool, and so the name a paging tool hands back, and each firing the notification reports - and the on-call platform's own incident id once a resolution or an engagement read has found it (§7.9, §21.3). The chat platform's are the thread an incident is talked about in and each offer Argus posted, named by Slack's own ids as a channel and a message. A thread is one per incident per channel, so a second opening message writes nothing and the conversation is never split. A new tool adds rows rather than columns, and `INCIDENT` stays ignorant of which tools exist - a deployment with no workspace configured writes none of these.

`EXCHANGE_RATE` belongs to no incident, and is the only table here that does not - which is why it hangs off nothing in the diagram. It is a cache of what a currency was worth on a day, read when an incident's loss is reported in a currency the takings were not measured in. Keyed by the day rather than the moment: a published rate is a fact about a date, so two incidents on the same day are priced identically however far apart they ran, and a rate already fetched is never fetched twice. `fetched_at` records when Argus asked, which is a different question from when the rate was published and the one to ask when a figure looks stale.

`REPOSITORY_INDEX` belongs to no incident either, and belongs to the index rather than to the record: it says which commit the repository is at, and `REPOSITORY_INDEX_BUILD` says which commit each recipe's passages describe - one row per repository and recipe, because each recipe is a collection of its own (§11.5). They are in Postgres because "is what I searched what is running" is an exact comparison rather than a nearness, which is the one question a vector store answers badly. They are also the only part of the index that is not derived - the passages can be rebuilt from the repository at any time, and these rows are what say where they would be rebuilt to. A collection dropped takes its recipe's row with it, or going back to that recipe reads as built and rebuilds nothing.

`INCIDENT_MEMORY` is what each finished incident tried, filed for long-term memory (§11.2) - the walk's one write to it. A row rather than a write to the vector store, because the fence (§7.1) holds only here: a walk whose run was taken back files nothing over the record of the walk that holds it now, where the store would take its write from anybody. The store is filled from these rows and is a view of them. `version` moves on whenever what was tried changes - or the shape it is written in - and `INCIDENT_MEMORY_DELIVERY` says which version each collection last took, one row per record and embedding model, since each model is a collection of its own (§11.2). The difference is the work list, the retry and the backlog - a deliverer that was down, memory switched on late, or a model never delivered to finds every record its collection does not hold still waiting. A collection dropped takes its model's rows with it, or going back to that model reads as delivered and delivers nothing.

`REPLAY_LOG` serves a different purpose again: it's Argus's own eval infrastructure (Design Principle 6, §4), not incident-domain state, written at a different granularity - one row per LLM completion or MCP call. It's written inside the Orchestrator's process, from whichever agent node makes the call, through `core.replay` - the instrumented model client for a completion, and for a tool call the receipt kept around it (`receipted`), whether the call reads or writes - never by the MCP servers themselves, keeping them as pure as §13's MCP-server-boundary guardrail requires. A model call continuing the one before it in the same conversation is stored as that entry's id and the exchanges it added, so a conversation's opening is stored once and not once per turn; `core.replay.the_transcript_of` reads a call's conversation back whole.

### 11.2 Long-term memory (Qdrant)

One collection per embedding model, one record per finished incident in each:

```
{
  incident_id, embedding(described_as),
  service, alert_name,
  tried: [ { identity: { action_type, subject }, verdict }, ... ]
}
```

**What is stored is what was done, not what it was.** A cause is re-derivable: the metrics and the logs of the incident in front of you say what broke, and an investigation given long enough reaches it without help. What was *done* about it is not re-derivable at any budget - that Argus set a particular flag and the service did not recover exists nowhere except in the record of the incident that tried it. So the record carries every action Argus took and the verdict each one reached, and carries no opinion about the cause.

**An action is identified by its kind and its subject together, never by either alone.** The subject alone cannot tell a flag reverted from a service restarted, and those are different evidence about the same cause; the kind alone says nothing about blast radius, since restarting one service is no licence to restart another. The pair is the unit the walk compares within an incident and the unit memory compares across them - one question, one type (§13).

Every incident that ends is recorded, not only a resolved one. An escalation after three refutations is the more informative of the two: it says three actions were taken and the service stayed broken, which is exactly what the ordering rule below consumes. An incident where no attempt reached a verdict on an action it can identify writes no record - its content would be empty.

The record is composed from the incident's own `ACTION` rows and the alert that opened it, by a step of the walk that does nothing else (§7.1). Not from the postmortem: that is a document for a person to read, written by a different step from a different source, and deriving one from the other would make an unwritten document into a missing memory.

**The walk files the record; it never writes the store.** What the step writes is an `INCIDENT_MEMORY` row (§11.1), which the fence refuses for a walk whose run was taken back - where the store's upsert, keyed on the incident, would keep whichever walk wrote last. A process of its own, the deliverer, reads the rows the store does not hold yet, embeds each record and keeps it, and marks the version it kept, under the model it embedded with: a record refiled while its old version was on the way is still waiting afterwards, and is delivered again. The collection is named for the model (`core.embedding.collection_for`), and so is the mark: a vector means something only beside vectors the same model made, so a new model delivers every record again into a collection of its own, and recall, which embeds its question with the model it names the collection by, never compares one model's vectors with another's. One deliverer delivers at a time, holding a lock in the database on a connection of its own for each pass - two at once could leave the store holding an older version for good - and a second that finds the lock held waits for its next pass. A pass that fails is retried on the next, and a record is marked only once the store holds it, so nothing is lost by a store that is down and nothing is said about it either: the store is derived, and an event published after an incident ended would land in a finished timeline. The walk itself reads the store - recall is a read, and a read made for a lost run changes nothing anybody else holds - and is held away from the store's writing side, and from any other store with no fence, by the layering guard (§20.1).

`described_as` is the text that is embedded and searched. It is assembled rather than written - the alert's own words, then what the investigation concluded and the evidence it cited - so one vector carries both how the monitoring named the incident and what it actually looked like. Assembled rather than composed by a model because its only job is to be matched against, and a join of text already on hand embeds to very nearly the same place at no cost, with no failure mode, and reproducibly.

**Recall informs the order actions are tried in, not the hypotheses.** Before the first action of an incident is proposed, memory is searched with this incident's description, and each candidate is asked of Mitigation what action would answer it; any candidate whose action was taken on a similar past incident and refuted is demoted below the ones no record names. Asked of the action rather than of the candidate, because a candidate is prose: what a model calls a leak is worded differently every round, so a restart of the same service looked like two unrelated subjects until the comparison moved to what would be *done* about them. The Investigator is not seeded: what is stored is not a hypothesis, and a model told "this flag failed on a different incident" has nothing to do with it. The mitigation side, choosing what to change next, is the one place the fact changes a decision.

Demoted, never removed. A past incident is evidence about a past incident, the same flag can break the service twice, and a walk that refused to try the only candidate it had - on the strength of a different incident's result - would end in an escalation it had the means to avoid. The set of candidates tried is identical with memory and without it; only the order differs. Where memory changed an order, the timeline says so and names the record it was changed on the strength of.

The search narrows by `service` before it ranks by similarity - coarse filter, fine ranking - which matters on a small corpus where pure semantic search alone would be noisy. Whether two incidents happened to the same service is an exact question, and a description that merely mentions a service name is not an answer to it. It narrows by nothing else: matching on the alert's name would defeat the mechanism, since one cause raises differently-named alerts on different days and two alerts meaning the same thing are rarely spelled the same way.

A similarity floor and a result limit bound what one ordering decision reads (§14). The floor is the one that matters: a nearest-neighbour search always answers, so without it a corpus holding one unrelated incident hands it back as the nearest thing it has, and a candidate is demoted on the strength of it. The service and the floor are both asked of the store while it ranks, never applied to what it returned: with room for a few, a filter applied afterwards to the nearest of every service leaves this service's records out exactly when another service's incidents are nearer.

**Nothing depends on memory.** A store that is empty, unreachable, slow, or switched off is treated identically - as a store that returned nothing - and neither a failed search nor a failed filing ever escalates an incident, ends a walk, or prevents an action. Every decision memory informs has an answer without it, and a system that stalled over a cache of old incidents would be worse than one with no memory at all. A failed filing is said on the timeline, because silence there is indistinguishable from an incident that had nothing worth filing. A filing refused because the run was lost is the exception: it ends the walk, as every lost run does (§7.1).

Memory can be switched off, and with it off the system neither delivers records nor consults them. Every walk still files its record, so a deployment that switches memory on later has every incident it walked in the meantime. That is a real configuration rather than a way of disabling something broken: §21's whole question is what memory is worth, and two runs that differ in exactly one thing are how that is asked.

Qdrant, in a collection of its own beside the repository index (§11.5) rather than a second vector store, and reached as the index is: through the vector store's ports, with the vendor known to one adapter (§12). The two corpora have nothing to do with each other - one is rewritten continuously as code moves, the other appended to once per incident - but at a few hundred records neither engine has a retrieval advantage worth measuring, and what remains is operational: one store to run, one adapter to keep, one service in the compose file.

### 11.3 Configuration (Postgres)

```
INTEGRATION_CONFIG {
    uuid id PK
    jsonb git_config           -- git tools: repo URL, branch, etc.
    jsonb flag_config          -- flag tools: adapter-specific (e.g. base URL)
    jsonb metrics_config       -- metrics tools: adapter-specific (e.g. base URL)
    jsonb log_config           -- log tools: adapter-specific (e.g. URL, shared path, or bucket/key)
    text slack_war_room_channel      -- where an incident is reported (§7.5)
    text slack_postmortem_channel    -- where its write-up is filed (§7.5)
    jsonb postmortem_recipients      -- array of email addresses
    jsonb exec_synopsis_slack_ids    -- Slack ids, members' and channels', the executive synopsis is sent to (§7.5)
    jsonb vault_secret_paths         -- references only, never secret values; see §14
    timestamp created_at
    timestamp updated_at
    text updated_by
}
```

The four `*_config` blobs are opaque to `web_app`/Backoffice - each is parsed only by its own MCP server, per its own small schema (Design Principle 4, §4). This is what lets a second adapter (e.g. logs via shared filesystem or S3 instead of HTTP) be added without a schema migration. Edited by humans through the Backoffice, via `web_app`'s configuration API (§7.9); changes rarely, and no agent ever writes to it.

### 11.4 Why relational for operational state

Free text or embeddings-only would fight several requirements above:

1. The eval metrics (§21) are inherently relational (§11.1).
2. The tier-gate node (§13) needs deterministic answers every time - "is this kind of action in the declared set" and "how often has this incident already applied it to this subject" - and the second is a count over rows. A vector store optimizes for semantic nearness, the wrong model for a safety-critical check.
3. Retries or a re-entrant graph run (e.g. after a restart, §7.1) can revisit the same incident; Postgres transactions give the Orchestrator's single-writer updates atomicity for free.
4. Follows Design Principle 1 (§4) - free-text state would just move "state an LLM has to re-parse" into a database instead of a chat log.

The one place a semantic store is the right tool is where it's already used: "have we seen an alert pattern like this before" has no relational answer - no foreign key from a new alert to similar past ones - which is exactly what similarity search is for (§11.2). The design is a deliberate **hybrid**: Postgres for anything the system must count, join, or gate on deterministically; a vector store for anything it must recall by similarity.

### 11.5 The repository index (Qdrant)

What Code-Fix searches when it looks for code by meaning (§7.4). One collection of passages from the Target Service's own source per recipe - the embedding model, the bounds a file is cut by and the directories that are the service, everything the passages are derived from but the commit - named for it (`core.embedding.collection_for`): Python cut at its own definitions - every function, a class into its methods, and what is left of each scope a passage of its own - everything else in overlapping line windows, each passage carrying its path, its line span and the definition it is of, so a hit is an address as well as an answer. Every passage fits the window the embedding model reads, as the model's own tokeniser counts it: the model drops what is past that without a word, so a passage that does not fit is cut into overlapping windows that do, each after the first carrying its definition's signature in what is embedded and never in its text. What is embedded opens with the path and the definition's qualified name, because the words a reader searches with are often in neither the body nor its comments.

A passage's id is derived from where it is and what it embeds, which is what makes re-indexing cheap: a pass embeds only the passages the store does not already hold, word for word at the same lines. A function pushed down by something added above it is embedded again and its old point forgotten - a reader is handed the lines a passage spans, and a passage kept at lines that now say something else would send it there. The embedding model runs in Argus's own process - no key, no network, no per-passage bill - and which model it is is configuration, because it is the one variable a retrieval benchmark (§21) cannot hold constant. Changing any part of the recipe builds the index again in a collection of its own; going back to one built before resumes from the commit that collection describes. The catch-up loop and the read server work the recipe out from the same settings, so a question is embedded by the model that built the collection it searches.

A collection of its own, beside the one long-term memory keeps (§11.2). Two corpora with different access patterns sharing one server: the repository index is rewritten continuously as code moves and wants cheap deletes, upserts and first-class filtering, where long-term memory is appended to once per incident and wants nothing more than similarity over a few hundred descriptions. Neither collection is asked to be the other.

**A search is scoped and floored by the store.** What a reader is answered from is the service's own source - the directories configuration names - and nothing further off than a floor. Both are asked of the store while it ranks rather than applied to what it returned. The scope is part of the recipe a collection is named for, so in a deployment the reader opens only the collection its own scope built, and asking the store for the scope excludes nothing there. It is asked all the same, so what a reader is answered from never rests on which collection it was handed: one built under a wider scope would otherwise answer from outside it wherever its passages there are the nearer, and a scope applied afterwards to the nearest few would answer with fewer, or with nothing. A passage's path is indexed to serve a prefix, so the scope is traversed rather than scanned for, and a collection whose path index cannot serve one is indexed again in place, keeping its passages, by the next catch-up pass that writes - which is a pass that found a file changed. Until then the scope is answered by a scan: slower, never wrong.

**The index knows which commit it describes.** Postgres carries two commits: per repository, the one the repository is at, and per repository and recipe, the one that recipe's passages were built from. Everything follows from their difference. A catch-up pass compares them and closes the gap - embedding only the paths a comparison says changed, or the whole repository when it is empty or the provider cannot say what changed, every file the store holds included, so a file deleted where nothing said so is forgotten all the same - and records the new commit only once the work is done, so a pass that failed leaves the same work waiting without anything recording that it is owed. There is no attempt count, no backoff and no queue of unprocessed notifications: the state is the goal, not the history of trying to reach it.

A push webhook (§7.9) records where the repository has moved to and does nothing else. It is an edge that shortens a wait, never the thing that makes the index correct: a deployment with no tunnel, or a delivery that never arrives, costs a delay of one catch-up interval rather than an index that is permanently stale. The same difference is what a reader is told when it matters - an index behind the deployed commit says so in every answer it gives.

Indexing never runs on an incident's path. It is a process of its own, so the walk that needs an answer is never the walk that pays to build one.

## 12. Tool Integration Strategy: Ports and Adapters

Every system Argus integrates with is reached through a small internal interface (a "port") plus exactly one implementation for the demo (an "adapter") - every one in the table below, those no agent calls among them, such as the store its vectors are kept in and the sources an incident is costed from. Argus's own database is its state rather than an integration, and is §11's. Only the adapter knows the vendor's routes, fields and SDK, and only the root of a process that uses it (§20.1) builds it. Where a cross-vendor standard exists, the adapter implements it directly; otherwise the port is Argus's own minimal contract, so a second adapter could be added later without touching any agent's tool-calling code. A port's promises are held by a suite of the port's own, which every adapter of it answers over one seed: the deployment platform's runs the Argo CD adapter, against an Argo CD served in-process, the flag provider's runs both Unleash adapters, against an Unleash served in-process, the code host's runs both GitHub adapters, against the GitHub stand-in every stack proposes to, served in-process, the alerting platform's runs the Grafana adapter, against a Grafana served in-process, the metrics source's runs the Prometheus adapter, against a Prometheus served in-process, the alert source's runs the Grafana adapter over Grafana's webhook written in-process, the push source's runs the GitHub adapter over GitHub's push webhook written and signed in-process, the chat platform's runs the Slack adapter, against the Slack stand-in every stack posts to, served on loopback, the on-call platform's runs the PagerDuty adapter, against the PagerDuty stand-in every stack reads, served on loopback, the payment provider's runs the Stripe adapter, against a Stripe served on loopback, the rate source's and the HR source's run the Frankfurter and BambooHR adapters, each against its vendor answering in-process, the vector store's runs the Qdrant adapter, against a Qdrant brought up for the suite, the service register's runs the Target Service's adapter over its register answered in-process, the log source's runs the Target Service's adapter over its log answered in-process, the model provider's runs the Anthropic adapter, against the Anthropic stand-in every stack replays through, served on loopback, the cache store's runs the Redis adapter, against a Redis brought up for the suite, and the embedder's runs the fastembed adapter on each model a deployment configures - a model holds no seed, so only the double is seeded, with the vectors a suite ranks by - each beside an in-memory double of the port that only the suites install - no process may run one, since a rollback, a flag switch or a proposed fix that succeeds in memory would have Argus report something that never happened, a rule read as normal from memory would have it judge a mitigation by an evaluation nobody ran, a window read from memory would have it judge one by minutes nobody measured, an alert read from memory would have it open an incident no sender raised, a push read from memory would have it record a commit nobody pushed, a post that lands in memory would have it report a war room nobody was told in, a resolution read from memory would have it end an incident nobody ended, takings, a rate or a band read from memory would have it cost an incident in money nobody took, published or paid, a passage or an earlier attempt found in memory would have it answer from source nobody indexed or recall an attempt nobody filed, a dependency read from memory would have it weigh a mitigation against an estate nobody registered, a line read from memory would have it investigate an outage from a log nobody wrote, an answer read from memory would have it act on a judgement no model made, an entry discarded in memory would have it report a cache put right that still serves the wrong figure, and a vector made in memory would have it index a passage or file an attempt by a meaning no model gave it. A promise one keeps and the other does not fails there, so the double cannot drift from the port, and the port is shown to name nothing only the vendor's wire could answer.

This applies in both directions. *Outbound* integrations are systems Argus itself chooses to call, from a small set it controls. *Inbound* ones - whoever sends alerts, the code host saying a branch moved - are an open-ended set of senders Argus doesn't get to pick, which is a reason for a port rather than against one: each sender is one more adapter behind the same question, reached on a route of its own (§7.9, §25).

| Integration | Read/query standard | Write/mutate standard | Demo adapter |
|---|---|---|---|
| Feature flags | **Yes - OFREP** (OpenFeature Remote Evaluation Protocol): single/bulk flag evaluation, `ETag` caching, bearer-token auth - though adoption is partial, and a vendor that has not implemented it is read through its own evaluation API instead | No - flag management (create/toggle/target) is vendor-specific (LaunchDarkly, Unleash, Flagsmith all differ) | **Unleash**, self-hosted: its Frontend API for reads (Unleash serves no OFREP endpoint), its admin REST API for the toggle/revert Mitigation performs. The port is `flag_provider`'s, named for the role and split by tier: a reads port (which flags evaluate on) handed to `argus-read-mcp`, and a writes port (setting a flag, which returns once evaluation shows it, and the audit log: what changed since a moment, each change marked as Argus's or not) handed to `argus-write-mcp`. The adapter, `flag_provider.unleash`, is the only code that knows a route, a token kind or an event name, and each server's root (§20.1) is the only place it is built |
| Deployment platform | No | No - GitOps tools (Argo CD, Flux) reconcile from Git with their own rollback commands; CI tools (GitHub Actions, CircleCI) each have their own trigger API; nothing shared | **Argo CD**, through its application API. The port is `deployment_platform`'s, named for the role and split by tier: a reads port (deploy history, rollout progress, where each pod runs and on which card) handed to `argus-read-mcp`, and a writes port (reconciliation, scale, rollback, restart, the autoscaler's floor, the card a deployment's pods are held to) handed to `argus-write-mcp`. The adapter, `deployment_platform.argocd`, is the only code that knows a route, a selector or a response body, and each server's root (§20.1) is the only place it is built. It is split by tier as the port is, and by credential: `ArgoCdReads` asks under an account that can change nothing (`ARGOCD_READ_TOKEN`), and its settings have no field for the write tier's, so `argus-read-mcp` holds no token a rollback could be made under; `ArgoCd`, under the account that can (`ARGOCD_AUTH_TOKEN`), is built by the write tier's root alone |
| Source code hosting | No - git is the shared protocol, but a host's API for reading a repository at a commit, comparing two commits and listing a tree differs per host (GitHub, GitLab, Bitbucket) | No - opening a change for review is vendor-specific (pull request, merge request), and no host shares a shape for it | **GitHub**, through its REST API: the tarball, tree, contents and compare endpoints for reads, and the Git Data API and pulls for the one write. The port is `code_host`'s, named for the role and split by tier: a reads port (the repository's files at a ref, one file, its whole source, what changed between two commits, where a branch points, whether a branch or a commit has another in its history, and where a deployed revision is read as a person opens it) handed to `argus-read-mcp` and to the index's catch-up loop (§11.5), and a writes port, which reads nothing (a fix committed as one change, on a commit it is handed, to a branch of its own, and proposed as a draft - both safe to ask again, since a call whose answer was lost is asked again over a new session, and a fix written on the same commit writes the same tree; there is no merge) handed to `argus-write-mcp`. The adapter, `code_host.github`, is the only code that knows a route, a media type, an archive's layout or a field of GitHub's answer. Its reads side holds the read token alone and its writes side the token that pushes alone, so no read is made under a credential that could change the repository; each of those three processes' roots (§20.1) is the only place it is built |
| Alert rules | No - each alerting stack has its own rule definition and state APIs | N/A - Argus never changes a rule | **Grafana**: its provisioning API for a rule's definition (range, evaluation interval, `for`, `keep_firing_for`, and the query and evaluator its threshold applies), its Prometheus-compatible rules API for where the rule stands, and the dashboard the rule names for the unit its panel shows the series in, via `argus-read-mcp`. The port is `alerting_platform`'s, `AlertingPlatform`: a rule's evaluation (where it stands, how it reads its service, the series it watches and the unit the platform shows it in, translated into Argus's `Unit`) and the series alone, for the metrics read. The rule's query is carried as an opaque `SeriesQuery` and never read here: what it measures, and the unit its metric's name carries where the platform shows none, are the metrics adapter's to say, and `argus-read-mcp` composes the two answers into the rule's standing. The adapter, `alerting_platform.grafana`, is the only code that knows a route, a field of a rule's definition or a unit id, and the read server's root (§20.1) is the only place it is built |
| Alert senders | No - each sender has its own webhook shape | N/A | **Grafana**'s unified-alerting webhook. The port is `alert_source`'s, `AlertSource`: the bytes that arrived and their headers, read as Argus's `Alert` or as only resolutions. One adapter per sender, `alert_source.grafana` the first, each on a route of its own (§7.9), and only the Web Application's root (§20.1) builds them |
| Repository pushes | No - each code host has its own webhook and signature | N/A | **GitHub**'s push webhook, signed with a shared secret. The port is `push_source`'s, `PushSource`: a verified delivery read as the ref that moved and the commit it moved to, in git's own terms. The adapter, `push_source.github`, is the only code that knows its header, signature scheme or fields, and only the Web Application's root (§20.1) builds it |
| Logs | No - format and storage both vary per team, no interop standard | N/A - Argus never writes to Target Service logs | The Target Service's HTTP log endpoint (`GET /logs`, no params - returns the full log). The port is `log_source`'s `LogSource`: every line the service has logged, or `LogsUnavailable` - never an empty log for an outage. Windowing and filtering are `argus-read-mcp`'s own (§16), so a backend that cannot filter is still one more adapter. The adapter, `log_source.target_service`, is the only code that knows the route, and only the read server's root builds it |
| Service register | No - each organisation keeps its own catalogue of what calls what | N/A - Argus never changes the register | The Target Service's register (`GET /registry/services/{service}`), standing in for an organisation's. The port is `service_register`'s `ServiceRegister`: what a service depends on, as `ServiceDependency` values - each with whose it is, which decides whether a propagation incident is Argus's to mitigate (§7.3) - or `RegistryUnavailable`, never an empty estate for an outage. The adapter, `service_register.target_service`, is the only code that knows the route or a field, and only the read server's root builds it |
| Cache store | No - each store speaks its own protocol | No - the same; no control plane offers a store's entries either, so the write is made to the store itself (§13) | **Redis**: `UNLINK` over its own protocol, a connection per call. The port is `cache_store`'s `CacheStore`: where it dials, and the named entries discarded, answered with how many went, a key named twice counted once and naming nothing asking nothing - or `StoreNotReached` where the store did not answer before anything was asked of it, and `DiscardUnaccounted` where it failed once the discard was on its way, so the entries may have gone. The adapter, `cache_store.redis`, is the only code that imports a store's client, and only the write server's root builds it |
| Metrics | **De facto - Prometheus-compatible query API** (PromQL); emission standardized via **OTLP**, but OTel isn't a backend itself | N/A - Argus only reads metrics | Target Service → OTel SDK → local **OTel Collector** → **Prometheus**; `argus-read-mcp` queries Prometheus's HTTP API. The port is `metrics_source`'s: a window's minute buckets, with the paging rule's series read beside them, and what a rule's series measures - the error rate, a latency, or something else - and the unit its metric's name carries. The Prometheus adapter is the only code that reads a query, and the read server's root (§20.1) is the only place it is bound |
| Chat (Slack) | No - each platform has its own events, signatures and message shapes | No - each platform has its own message, thread and button shapes | **Slack**, in both directions. The port is `chat_platform`'s, named for the role and split by direction: `ChatPlatformReads` - what a delivery said (a reply in an incident's thread, a press of an offer's button), believed only under the app's signing secret, and what the platform calls a person - and `ChatPlatformWrites` - a message, a reply in a thread, an offer's button, and a rewrite that takes the button away. One adapter, `chat_platform.slack`, answers both, so the button the Communicator posts and the press the Web Application reads are spelled in one place. It is the only code that knows an envelope, a header, a field or a block, and only the composition roots of the Web Application, the Intent Reader (§7.5a) and the Communicator (§7.5) build it |
| On-call platform | No - each platform has its own incident, alert and webhook shapes | N/A - Argus never pages, acknowledges or resolves on the platform | **PagerDuty**, optional: its REST API for who acknowledged an incident - read from the incident's log, since the incident's own list of acknowledgements is emptied once it resolves - and for its alert keys and notes, and its signed webhook for a person's resolution (§7.9). The port is `oncall_source`'s, named for the role, and the adapter is the only code that knows a route, an event type or a field. A deployment without one has no on-call platform at all: no endpoint, and postmortems that cannot say who responded |
| Model provider | No - each provider has its own request, tool-call and stop-reason shapes | N/A - a model is asked, never changed | **Anthropic**'s Messages API, through its SDK. The port is the kernel's `ModelProvider` (`core.llm`): given a policy, the client that policy is asked through. The adapter, `llm_anthropic`, is the only code that imports the SDK or knows a model id's wire form, a request parameter or a block type, and only the roots of the worker and the Intent Reader build it, handing it to every agent as the port (§17) |
| Embedding model | No - each model has its own vocabulary, dimensions and runtime | N/A | **fastembed**, run inside the process rather than reached over a network, and loaded on first use. The port is the kernel's `Embedder` (`core.embedding`): a batch of texts in, one vector each out, in the order given and each the one that text has alone - every vector one width and of some length, a blank text's included, and the same text the same vector from any embedder built alike; the collection each corpus is kept in is named by everything its vectors are built with, the model among them (§11.2, §11.5). Beside it, `Fits`: whether each text fits whole in the window the model reads, which only the model's tokeniser can say, built from the same model so the window and the vectors cannot come from two. The adapter, `embedding_fastembed`, is the only code that imports the runtime, and only the roots that embed - the worker's for recall, the deliverer's, the index's and `argus-read-mcp`'s - build it |
| Vector store | No - each store has its own collection, filter and point shapes | No - the same | **Qdrant**, holding two corpora: long-term memory (§11.2) - read by the step that fixes candidate order, inside the Orchestrator's own process, and written only by the deliverer, from the rows the step that closes a walk files; no tool offers it, because no model ever asks for it - and the repository index (§11.5) - queried by `argus-read-mcp`, and written only by the catch-up loop that keeps it current, which is on no incident's path. The ports and the adapter are described below |
| Revenue | No - each payment provider has its own API for what it took | N/A - Argus never takes or refunds a payment | **Stripe**: its charges listing, through its SDK, aimed by configuration at whichever host is to answer. The port is `revenue_source`'s `Charges`: every charge recorded between two instants. The adapter, `revenue_source.stripe_adapter`, is the only code that knows a charge's fields, and only the worker's root builds it. `revenue_source` totals the charges per currency, and the Orchestrator hands the totals on as `incident_cost`'s `Revenue`, for the loss estimate (§21.3) - or no answer where they could not be read, which is never read as "it took nothing" |
| Exchange rates | No - each rate publisher has its own API | N/A | **Frankfurter**: its latest published rates. The port is the Orchestrator's `Published`: a base currency in, and out the kernel's `PublishedRates`, one day's rates against it, dated by the day they were published - a kernel type because the repository that keeps an earlier day's names it too. The adapter, `exchange_rate_source.frankfurter`, is the only code that knows a route or a field, and only the worker's root builds it. The Orchestrator makes `incident_cost`'s `RateTable` from a fresh day's rates or a kept one, behind its `Rates` |
| Pay bands | No - each HR system has its own compensation API | N/A - Argus never changes anybody's pay | **BambooHR**: its pay grades and bands by job title. The port is `pay_band_source`'s `PayBandsRead`: what each title's time is worth a year, as a band, so that a title is priced without any person's pay being read - and the credential the adapter holds never needs to be able to read one. The adapter, `pay_band_source.bamboohr_adapter`, is the only code that knows a route or a field, and only the worker's root builds it. The Orchestrator hands the bands on as `incident_cost`'s `PayBands` |
| Telemetry | N/A - Argus reads none of its own telemetry back | **Yes - OTLP** | The OpenTelemetry SDK, in `telemetry`: every signal written to disk as OTLP JSON, and sent on to an OTLP/HTTP collector and to Langfuse where each is configured (§19.1). Instrumented code speaks the OpenTelemetry API alone, and only a process's root starts the SDK |

The vector store's two corpora share one pair of ports, split by side: `VectorSearch`, the nearest points to a vector, narrowed by conditions and a floor the store applies while it ranks, and `VectorIndex`, which adds making a collection ready, keeping points, forgetting them and saying what is held under a condition. The ports are in the kernel, `core.vector_store`, rather than in a package of their own, because the two corpora, the worker and the read server all name them and naming them installs nothing. The adapter, `vector_store_qdrant`, is the only shipped code that imports the vendor's client or knows a filter's shape, and it is split the way the ports are: its reading side is built by the worker's root for recall and by `argus-read-mcp`'s for the index, and its writing side by the deliverer and the catch-up loop - so the walk's process never loads the half that writes.

### 12.1 MCP server topology

Tools are served by **two MCP servers, built on the MCP SDK's `MCPServer` and split by autonomy tier (§13)** - each a network-facing process of its own, started and supplied by its root (`apps.read_mcp`, `apps.write_mcp`; §20.1):

| Server | Exposes |
|---|---|
| `argus-read-mcp` | `get_log_lines(window, containing)` - fetches full log via HTTP, windows, narrows to the lines holding a text and caps in the server itself (§16); `get_metrics_summary(window, rule)` - Prometheus range query, plus the series the named rule evaluates, resolved from the rule's definition by the server so that no query language crosses into an agent (§16); `get_alert_rule(rule)` - how the alert rule that paged reads its service and whether it has stopped firing, as of its last evaluation, read by Mitigation's verification and offered to no model (§7.3); `get_change_events(service, window)` - Argo CD revision history, mapped to vendor-neutral change events and filtered to the window (§16); `get_placements(service)` - each of the service's pods, the node it runs on, the accelerator card that node carries and when the pod started, read once by the Investigator against the onset and offered to no model (§9); flag evaluation against the flag provider's evaluation API; `search_repository_by_meaning(description)` - nearest passages of the Target Service's source from the repository index (§11.5), each with its path, its line span and the definition it is of, prefixed with a notice where the index is behind the deployed commit; `get_repository_index_freshness(ref)` - the same fact before anything has been asked for, so a prompt can carry it rather than a model learning it from a result it has already acted on; `get_branch_head(branch)` - the commit a branch points at, read by Code-Fix once before it reads anything, every file being read at that commit and the fix written on it, and offered to no model (§7.4) |
| `argus-write-mcp` | Unleash admin toggle + revert (Mitigation); `restart_service` (Mitigation), which asks the deployment platform to roll the workload and returns only once a new process is serving; `roll_back_deployment` and `restore_deployment` (Mitigation), which return an application to the revision it was running before and put both of that change's halves back; `scale_out` (Mitigation), which adds replicas to a deployment sized for less traffic than it is getting; `pin_autoscaler` (Mitigation), which holds a flapping deployment still by raising its autoscaler's floor to the ceiling somebody already declared for it, and so is aimed at the controller rather than at the count the controller keeps re-deciding; `discard_cache_entries` (Mitigation), which is the one write that reaches a datastore rather than a control plane - it names the entries it is given, removes them from the store itself, and answers with how many it removed, which is what settles the attempt (§13); `pin_to_accelerator` and `restore_accelerator_pin` (Mitigation), which hold a deployment's pods to the card they are told - suspending the platform's own reconciliation first, so the declared template is not re-applied at the next sync - and put back both the selector the deployment had, including that it had none, and whether the platform was reconciling it; `open_pull_request` (Code-Fix, no test-path writes) - deliberately **no `merge_pull_request` function exists**. An upstream dependency's outage has no entry here and is the one named cause nothing in the declared set answers: every mitigation acts on Argus's own deployment, and another company's outage is reachable by none of them - so that incident is diagnosed exactly and handed to a person |

**Why split by tier, and not one server per integration.** The per-integration split (`logs-mcp`, `flags-mcp`, `git-mcp`, ...) is the convention for *publicly distributed* MCP servers, where each is installed independently by strangers. Argus owns all of its tools, so that reason doesn't apply, and seven processes would mean seven ports, healthchecks, images and startup orderings for a single team. What *does* justify a process boundary is a difference in **blast radius**: a process holding the GitHub PAT and the Unleash admin token is a fundamentally different risk object from one that can only read. That boundary is what makes §13's first guardrail structural rather than conventional - `argus-read-mcp` has no mutating code path and no credential that could authorize one, so no bug, prompt injection, or confused caller can talk it into writing. Splitting `logs` from `metrics` buys none of that: same tier, same failure domain, same (absent) secrets.

Telling a person something is not a write in this sense, which is why no outbound message goes through either server. A posted message changes nothing in the environment Argus is fixing, and the credential that sends it can only talk to a workspace - so routing it through the process that holds the GitHub PAT and the admin token would widen that process's blast radius to buy nothing. The Communicator holds its own destination adapters instead (§7.5), and the relay that drives them runs outside any walk, where no MCP session exists to call through.

A single combined server would collapse that boundary; per-integration servers pay six extra processes for a partition that doesn't line up with any real risk difference. Two is the cut where the guardrail is real and the operational cost isn't.

Each agent's LangGraph node still binds only the individual tools its role needs - e.g. the Investigator (§7.2) binds the log, metrics, change, register, deployment, rollout and placement reads from `argus-read-mcp`, and from `argus-write-mcp` the one read the flag provider serves to admin credentials alone - its history of who changed a flag - bound by the process's assembly rather than held by the Investigator, which never names the write tier. Tool binding controls what an agent is *offered*; the server split controls what the process is *capable of* - only the second survives a compromised caller, which is why both exist.

**Each server is paired with a typed client package** (§20.1): `read_mcp_client`, `write_mcp_client`. A server is a library its tier's process serves - the process's root builds it (§20.1); its client is a library installed into whichever agent calls it. The client exposes its tier as a class - `ReadTier`, `WriteTier` - with each tool a real typed method (`read.get_log_lines(window_start=..., window_end=...) -> list[str]`), rather than agents calling a generic `call_tool(name, **kwargs)` with a stringly-typed tool name and an untyped payload - so a mistyped tool name or argument is a static type error, not a runtime failure discovered in an incident. The two classes share no type, so a read bound to the write tier, or a write to the read tier, is a static type error too. An agent's seam that is one tool's call is bound to the tier's own method, with nothing between them; one that is more than a call is bound to a function of the agent's own - the Investigator's change channel merges the two histories; Mitigation's wait for a change to arrive chooses, per action, which rollout count to watch; its flag put-back plans before it writes; and its check for a person's change answers an unreadable history as nobody-can-say. The generic streamable-HTTP transport underneath is shared, and lives once in `mcp_transport`.

## 13. Guardrails: Autonomy Tier Enforcement

Every action is tiered, and the tier determines how much autonomy the agent has:

| Tier | Examples | Autonomy |
|---|---|---|
| Read-only | query logs, read code, read what a person wrote in an incident's thread | Fully autonomous |
| Generic mitigation | toggle a flag back, restart a service, return a deployment to the revision it was running before, give a deployment more replicas than it was sized for | Autonomous, but announced in Slack immediately + logged, with whatever it left to put back recorded |
| Outside the declared set | merge PR, Terraform apply | **Never autonomous.** Agent proposes; a human must approve |
| Give up / escalate | the investigation's budget binds before it names a cause, no mitigation Argus may take resolves the alert, the cause is named and the declared set answers that kind of failure with nothing, or the platform every remaining action would act through is not answering | Autonomous - pages a human with full context, doesn't keep guessing |
| Admitted, but unconfirmable | a mitigation of a declared kind, aimed within the estate and inside the cap, on an incident nothing could judge a recovery on - its onset stated by the alert, and its minutes already covered by readings that will say the same thing afterwards | **Never autonomous.** Argus names the action and leaves it for a person |

What admits an action is **membership of a closed, declared set** - a kind of
action somebody wrote down and defended - and not any property of the particular
action, however it is labelled. That is the criterion both industry frames
actually use. Google SRE's *generic mitigations* are a defined, small set -
drain, roll back, restart, add capacity - applied before the cause is known
precisely because they are known-safe responses rather than because they can be
undone. ITIL's *standard change* is pre-authorised for being routine and well
understood, on the same reasoning.

Reversibility is a different question with a different answer. The two coincide
for as long as reverting a flag is the only mitigation there is, and they part
company at the first mitigation that changes no persistent state: a restart can
be undone by nothing, so "must be undoable" would put the industry's most common
first response behind a human gate while flipping a production flag stayed
automatic - backwards on any reading of blast radius. The undo descriptor is
therefore what *puts a refuted mitigation back*, not what admits one (§7.3).

Returning a deployment to the revision it was running before is in the set for
the reason the others are: the revision it applies was reviewed and ran before,
so it replays somebody's change rather than authoring one, and nothing is
written to the repository the revision came from. One action answers three
modes, and for two different reasons. For the two deployment modes it *removes*
what a revision carried, because a revision carries the code and the
configuration it shipped with and the platform returns both together. For a
deployment that landed and did not finish it removes nothing and **converges**
the fleet: the incident is two revisions serving at once, and one version reading
and writing one shape is a service that works whichever version it is. That is
also why it mitigates without resolving in all three - the repository still holds
the change, whether that change is a value, a line of code, or a revision whose
rollout was stopped half-way, and what stops it being re-applied is the
platform's own reconciliation staying suspended. Suspending it switches automated
sync off and touches nothing else the application declares: the operator's own
settings for it - pruning, self-healing - are where they were when an undo
switches it back on. Writing to the repository instead would be an
infrastructure change, which is a tier up and a human's to approve.

Discarding cached entries is in the set on the same criterion, and it is the
member most likely to be mistaken for a weakening of it. Removing data sounds
heavier than reverting a value and is not: what is discarded was derived
from records the action never touches, the service recomputes it on the next
read, and what is gone cannot be stale. Nothing is lost, so there is no undo
descriptor and no field for one - not because the tier cannot work out what to
put back, as with a rollback, but because writing the stale figures in again
would be recreating the incident. That is a third thing an absent descriptor
can mean, beside a kind that changed nothing and a change nobody accounted
for, and the three are told apart by the kind rather than by the absence
(§7.3).

It is also the first mitigation that reaches a datastore rather than a control
plane. The write goes to the store itself, where every other action asks a
platform to change something and the platform changes it - which makes the
store a third thing that can fail to answer, and one more set of actions a
walk can find unreachable all at once.

Holding a deployment to one accelerator card is in the set as a **drain**, the
first of Google SRE's generic mitigations: the pods move off a class of
hardware, and nothing deployed changes. It answers a replica the scheduler
placed on a card whose arithmetic answers differently, with no revision behind
it - so there is nothing for a rollback to return to, and what puts the service
back is every replica on the card the fleet ran on before. Which card is worked
out from the placement recorded against the onset (§9): the cards of the pods
that started before it are the good ones, and those of the pods that started at
it are the suspects. A pin is proposed only where a placement was recorded
against an onset rather than against the alarm's minute, every pod in it reports
a card, there is exactly one good card and at least one suspect, and no suspect
is also good - a pod started at the onset on the fleet's own card is evidence
that the card is not what changed. Anything else proposes nothing, and that
reaches the gate as no mitigation proposed, so an ambiguous placement ends with
a person without a route of its own. The card is not part of the action's
identity, for the reason a discard's keys are not: an identity carrying it would
let one deployment be pinned once per card under a cap meant to stop the same
thing being done again. It mitigates without resolving, because the repository
still declares a template that lets the pods land on any card, and what stops it
being re-applied is the platform's reconciliation staying suspended.

**Rolling a stopped rollout *forward* is not in the set, and the reason is the
one place reversibility does decide something.** Completing a rollout would also
end an in-flight compatibility break, and it cannot be put back: there is no
returning a fleet to half-deployed, and the revision is at every replica the
moment it converges. Membership is what admits an action, so this is not a new
criterion - it is that nobody has written that kind of action down and defended
it, and the mode already has an answer in the set.

The set is declared as a literal rather than derived from the mitigations that
happen to be implemented. Deriving it would let an action acquire autonomy by
being written, which is the one way a guardrail can be removed by an
implementation detail.

The set, and the reach rule below, are a policy of their own (`core.autonomy`),
kept apart from the Mitigator they constrain: a guarantee enforced by the code it
constrains is a convention. The policy answers with a refusal or with an
*admission* of the action, and the Mitigator's write accepts nothing else. Only
the policy can make an admission, and only the walk may ask it for one: the
Mitigator names the admission it accepts and never the function that makes it,
and the layering guard fails the build where anything but the walk does. So an
action reaches production only by having been put to both questions by the walk,
against the alert it was paged with and the register it read, and a Mitigator
that reached for the policy itself would be a build that fails rather than an
autonomy that widens. An admission is never stored, nor copied. A walk resumed
after its worker died asks again, of the same action, alert and register, and is
answered as the gate was. Where it is refused - the set or the register narrowed
while the walk was down - the walk still watches a change the earlier attempt
made, and puts it back where it is owed back, and refuses only to make one anew.
And a kind whose change is irreversible, one that loses something nothing
recomputes, may not be in the set at all: each kind says what it leaves behind,
and a set holding such a kind fails the set's own test, so it never ships.

Membership settles what Argus may do; it does not settle *where*. A mitigation
addressed to something other than the service that was paged raises a second
question, and the kind cannot answer it: an address that comes from an
investigation can name a third party, a service in another part of the estate,
or prose a model mistook for a hostname, and no fact about restarting rules any
of those out. So the reach of an action is asked separately. Within reach is the
alerting service, always, and otherwise a dependency the organisation's service
register both lists for that service and marks as the organisation's own.

The register is evidence, not configuration. What a service calls and whose each
of those is exists in no metric and in no log - it is recorded by a person, in a
document nobody reads until an incident - so it is retrieved like any other
evidence and reaches the model as a channel of its own (§16). Settings naming
the topology instead would hardcode one deployment's answer into Argus and put
it somewhere the investigation cannot read, which is precisely where the fact is
needed: telling a neighbour's slow service from another company's outage is what
decides whether the response is a restart or an escalation.

Anything else is refused, and the refusal is the restrictive direction on
purpose, because something somewhere answers to almost any plausible service
name. That includes an ownership the register states in a word this system does
not recognise: the question asked is whether a dependency is *ours*, never
whether it is somebody else's, so a register that grows a fourth answer
withholds authority rather than granting it. An unreadable register leaves every
mitigation addressed to the alerting service exactly as available as it was, and
refuses everything aimed elsewhere.

The two questions fail differently and are reported differently, because a
reader has to know which happened. "Argus does not do that" asks somebody to
widen a declared set and defend the addition; "Argus does not touch that" is
usually somebody correcting an entry in the register.

**An action that nothing could confirm is not taken, however well it is
admitted.** This is the one refusal the gate makes that is not a judgement on
the action: the kind may be pre-authorised, the subject Argus's to touch, the
cap nowhere near, and the action exactly right. What stops it is that nothing
would say afterwards whether it worked. Autonomy here rests on verification, not
on reversibility and not on membership - both of those are satisfied - because
what makes an autonomous action safe to take is that its effect is observed and
its failure is noticed. An action taken, reported, and never judged is worse
than one not taken, since the incident then looks handled.

Whether anything could confirm it is read off the evidence the investigation
gathered, and it rests on two properties of that evidence rather than one. The
first is how the incident was dated (§9): an onset stated by the alert rather
than measured from the service's own series means no series departed. The second
is whether the readings already cover the minutes the incident is about.

Both are needed because **a channel can be watched coming back in two ways - a
level falling, or a reading existing** - and only the pair says which of the two
is available here. Where the minutes are covered, the channel has already said
everything it will say: the rows are there, they are at baseline, and they will
be at baseline after the action as well, so recovery has nothing to be judged on
and the only thing that would answer is whatever raised the alert, running again
on a schedule Argus does not control - days away, or never. Where those minutes
carry no reading at all, the channel is currently saying nothing and will say
something, and its saying anything is the confirmation.

Read back-to-front, which is the right way round: an alert-dated incident that
still has readings has already shown its answer, and one with none has a return
to look forward to. That is two inferences from facts about the incident, not a
policy with a knob, and no failure mode is named in either.

**An action whose own answer states what it changed is confirmed by that
answer, and the refusal above does not reach it.** Both inferences are about
the one thing that could speak afterwards being the service's own window. Some
kinds of action do not depend on it: a store asked to discard named entries
replies with how many it removed, and that reply is the whole of what the
incident was - the figures are gone, and no window is needed to say so. The
question is asked of the kind, before anything has been performed, because the
gate decides whether a confirmation could ever arrive while there is still no
answer to inspect.

This is a third way a mitigation is confirmed, beside a level falling and a
reading existing, and it is the only one that does not wait for the service to
answer for the action. It still reads the window once, and has to: what keeps
it from being a loophole is the sibling question asked of that read, whether
the window holds a departure to have recovered *from*. "It never got worse"
and "it got better" are the same sentence to anything that only measures
levels, so a rule reading a flat window as recovery would confirm every action
ever taken on a well service. A receipt answers for the action; the window
still answers for whether there was anything to answer for.

An empty window answers that question; a channel that will not answer does
not. Absent minutes are the ordinary condition of the incidents this rule
exists for, and the receipt settles those - where a read *fails*, nothing has
been measured either way, and the verification is left where every unanswered
read leaves it: polling until the time runs out, and asking a person if it
never answers. So the receipt is read after the window rather than instead of
it, and a kind that answers for itself is spared the wait and not the look.

The coverage fact travels with the findings, because the node that investigates
is the only one holding both the onset and the window, and the node that decides
holds neither. Re-deriving it at the gate would mean re-reading a channel whose
answer has already been paid for, and a gate whose judgement depended on a
second read is one that can reach a different verdict from the evidence the
incident was actually built on.

So the refusal binds where the service's window is the only witness there is,
which is every kind but one. It is read off the evidence, not off a list of
modes, and an action that answers for itself simply never reaches it.

This refusal ends the mitigation phase rather than reaching for the next
candidate, and so do the two refusals of a mode Argus takes nothing for (§10) -
the fault is in a service another company runs, or the one action that reaches
it would undo a change somebody meant. The gate's other five reject a
particular action and leave the rest of the list worth trying; this one rejects
the possibility of confirming *any* action on this incident, so the next
candidate would be refused for the same reason and would overwrite the
recommendation with its own on the way past. The action is kept and published as what somebody
else should do, which is what no other refusal does: passing on an action Argus
was stopped from taking would be telling a person to go and do the thing Argus
was stopped from doing. The walk still continues to Code-Fix - nobody is taking
the mitigation, so the fault it would have held off is the only thing anybody
gets.

A refusal is Argus declining to take an action, wherever it declined it - the
gate, judging the action, or the claim, finding another change of Argus's to
the same subject in progress or possibly still in place (§11.1). The claim's is
not a judgement on the action, which may be exactly right; it is the one place
two incidents could otherwise undo each other. It is published as the gate's
refusals are, naming the incident whose change it is, so the conversation and
the postmortem's declined steps carry it, and the incident escalates.

**An action Argus may take unasked is one it can reach the platform for, and a
platform that is not answering removes every action through it rather than one
at a time.** Five of the seven generic mitigations reach the estate through the
deployment platform, one through the flag provider and one through the
datastore it discards from, so which platform an action acts through is a
property of its kind - held beside the kind, and therefore answerable about
candidates nothing has attempted. A tool reporting
that the platform it acts through was not there to receive the request is
reporting something about every other action sharing that platform, and the walk
passes those over rather than spending a verification window each to establish
what it already knows. It reports nothing about the actions on a platform that
is still answering: an incident whose next candidate is a flag revert is one
Argus can still mitigate, and narrowing to what is reachable is the difference
between knowing this failure mode and knowing one incident of it.

Reachability is learnt by reaching. Nothing polls a platform to ask whether it
is up, because the only moment the answer matters is the moment an action is
taken and a reading from before then describes a different world. Neither is the
same request retried: a platform that did not answer this action will not answer
the next one seconds later, and a retry against a dead plane buys a second
identical failure.

**Every refusal says what it left behind, and whether that is all of it.** Four
of the five platform actions suspend the platform's own reconciliation before
they act, so a refusal arriving between the suspension and the action - an
outage, or the platform answering no - leaves an application un-reconciled and
recorded nowhere else. The descriptor travels on the failure: a platform that is
gone is named *and* what has to be put back, so the walk narrows itself while a
person is still told what changed, and a refusal from a platform that answered
escalates with the same account. A refusal raised before any change was asked
for says it left nothing, so the write-up says nothing was changed rather than
that nobody knows. Reporting less would make what Argus records depend on which
call the failure happened to land on.

**Knowledge stops at a change request that went out and got no answer saying it
was not applied.** A refused connection, a 4xx and a 503 say the request was not
handled; a timeout, a 500 and a gateway that lost the answer say nothing either
way, and the change may be landing as the failure is read. Such a failure is not
refused as an unreachable platform, and carries only what the calls before it
answered for. A restart the platform accepted and then stopped confirming is the
same case. What it costs is not only an unrecorded change but an unreliable
verification: every measurement afterwards is taken against a service that may
be recovering on its own, so the next action taken would be confirmed by this
one's work rather than its own, and the record would carry a hypothesis nothing
established. Escalating is the honest report of a state Argus cannot describe,
and a wrong verdict written down as a confirmed one is worse than a page.

A mitigation in the set is still bounded. One kind may be applied to one subject
only so many times within a single incident, because what a repeatable
mitigation risks is repetition rather than irreversibility: a restart can be
taken again and again, each one buying a few minutes, and a restart loop is what
operators actually guard against - with a limit, not with an approval step.

**What is counted is the action's identity - its kind and its subject as one
value, never two fields compared side by side.** Both halves, because either
alone answers a different question: the subject alone cannot tell a flag put
back from a service restarted, and the kind alone says nothing about blast
radius, since restarting one service is no licence to restart another. Written
as two comparisons, either could be dropped by an edit and the cap would go on
looking like a cap. It is the same identity long-term memory compares across
incidents (§11.2) - one question asked at two timescales, so one type answers
it.

**A mitigation that can go further as well as again is bounded twice.** The cap
bounds how many times a kind may be applied to a subject within one incident;
where an action also has a *size* - a scale-out doubles what is running - the
tier that performs it bounds how large any one attempt may make the deployment,
and refuses at the bound rather than repeating below it. Either bound alone
leaves the other's failure available: a cap of two with no ceiling permits an
unbounded second attempt, and a ceiling with no cap permits attempts without end
beneath it. The ceiling is the tier's rather than the strategy's, for the reason
the mapping from a service to a workload is: it is a fact about the estate rather
than about the incident. Its refusal reaches the walk in its own words, because
"Argus has run out of room to grow this deployment" is a sentence somebody can
act on where a bare escalation reads as a platform that could not be reached.

Enforced redundantly at four layers:

| Layer | Mechanism |
|---|---|
| **MCP server boundary** | `argus-read-mcp` (§12.1) has no code path to mutate anything, and holds no credential that could authorize one - enforced at the server, not the caller. The tier split *is* the process split, so "read-only" is a property of the running process, not a convention. |
| **LangGraph node tool binding** | Each node's tool list is scoped at graph-definition time (§12.1). Code-Fix has no `merge_pull_request` function bound - because it doesn't exist anywhere in `argus-write-mcp`. |
| **Orchestrator gate node** | Before any `ACTION` reaches its MCP call, a gate node asks whether its kind is one of the declared generic mitigations, whether the service it is addressed to is within the estate Argus may touch, and whether this incident has already applied that kind to that subject as often as it may. A kind absent from the set, or an address outside the estate, goes straight to "notify human," never to a mutating call. The check lives in the Orchestrator rather than in the agent performing the write: a guarantee enforced by the code it constrains is a convention. |
| **Branch-scoped write access** | `argus-write-mcp`'s git write functions only ever write to a branch cut for the incident, never to the deployed branch, and every write names that branch explicitly. No path is withheld - Code-Fix writes source and tests alike, because a fix that cannot bring the test exposing the bug is a claim rather than evidence. What bounds the blast radius is the branch and the human merge, not a list of protected files. A branch bounds it only where nothing runs what lands on one. The Target Service runs no CI, so a pushed fix executes nowhere until a person merges it. A repository whose CI runs on push runs the patch as it arrives, so Code-Fix's token there holds Contents and Pull requests alone - never Workflows, the permission GitHub ties to editing workflow files. A patch can then change the code a workflow runs, but never which workflows run, what starts them, or which secrets they are handed. What a run executes is still the patch's, so such a repository gives a job that a push to a branch starts no secret of its own, and only read access through the token GitHub creates for every job - set by the workflow's `permissions` or by a read-only default. Granted write, that token would let a patch write to the repository without the human merge this row rests on. |

This four-layer redundancy is what lets the eval suite (§21) claim "zero actions
outside the declared set without human approval" as a hard, testable metric.

## 14. Secrets and Configuration

**Secrets** (GitHub PAT, Slack bot token, Unleash admin token, Argo CD tokens, SMTP credentials, the on-call platform's read-only key and webhook secret) live in **HashiCorp Vault**. Each MCP server authenticates to Vault at startup (or per-request, for short-lived leases) and reads only its own secret path. Every write credential belongs to `argus-write-mcp` alone; `argus-read-mcp` is issued none of them, and reads only what its read paths require (e.g. the flag provider's evaluation token, which cannot change a flag, and the deployment platform's read-only account's, which cannot roll back) - so the tier boundary in §12.1 is enforced by credential possession as well as by code, a fifth guardrail layer (§13). In the code, each adapter with two tiers has a read side whose settings hold no field for the write credential, and the layering guard refuses the write side, and the settings that hold that credential, named anywhere but the adapter and the write tier's root.

**Non-secret registration data** (repo, Slack workspace, email recipients, flag/metrics/log endpoints) lives in `INTEGRATION_CONFIG` (§11.3), edited by a human through the Backoffice (§7.8). The table stores **Vault paths**, never secret values - the database itself can't leak secrets. This gives real secrets management (not hardcoded, not committed to git, editable without redeploy) without an identity platform like Keycloak.

**The Backoffice UI has no login.** Deliberate: it's a single-team, demo-scale admin surface, and adding auth (accounts, sessions, an identity provider) would spend course time on a concern orthogonal to the agent itself. It's not internet-exposed (§19) - access is via the same network boundary as the rest of the stack. Beyond a course project, Backoffice auth would need revisiting first.

## 15. The Target Service

### 15.1 What it is

A real, small, runnable app (e.g. a toy checkout/orders API) in its own repo, `argus-target-service`:

- **Business logic** - real endpoints with real feature-flag checkpoints, reading live flag state from Unleash's evaluation API (§12) at the moment each request needs it, so a flag changed by anyone - a human in Unleash's console, or Mitigation through `argus-write-mcp` - takes effect on the next request without this service being told.
- **A log endpoint** - `GET /logs`, returns the full log with no filtering; windowing/capping logic lives in `argus-read-mcp` (§16), not the adapter.
- **A deploy-history endpoint**, shaped like Argo CD's own application API (`status.history[]` - revision, when it went live, where it came from), so the change-event channel (§16) has a real vendor response to map rather than a shape invented for the demo. It takes no time parameters, exactly as Argo CD's does not - filtering to the window is the adapter's job.
- **A committed test suite that is green against the seeded "bad" commit.** The fault is present and no test covers it, which is the ordinary condition of real code and the condition Code-Fix is built to meet. A patch is judged on whether it arrives with a test that fails before it and passes after - checkable from outside the repo, against any pair of commits, with nothing in the repo that Argus is forbidden to write.
- **A scenario-control module**, under its own route prefix (e.g. `/demo-control/*`), structurally separate from business-logic routes so the business logic never needs to know a control panel exists.

Dedicated repo rather than a subfolder, because: GitHub's PR machinery is repo-scoped; the GitHub PAT can be scoped to exactly this one repo (least privilege - "Argus cannot touch its own codebase"); and the repo can be reset to a known commit between benchmark runs without touching Argus's own history.

### 15.2 Scenario control

One control API drives both a demo UI and the benchmark harness (headless, scripted, repeatable) - the same mechanism, which matters because the harness needs an honest, non-human-judged "resolved" signal:

- **Seeding a scenario** picks one or more root-cause types:
  - *Feature flag* - a flag set to its "bad" value.
  - *Bad deploy* - the deploy-record (HEAD of the designated branch) points at a seeded bad commit.
  - *Bug / config drift* - a seeded buggy commit is checked out; the repo's own test for it fails.
  - *Resource leak* - the service retains state per request and releases none of it, so its heap climbs for as long as the process is up. Nothing is seeded into the code: the fault is in the deployed source, and what staging decides is when the accumulation began.
  - *Demand saturation* - the shop's reported traffic ramps to several times its baseline and holds there, and CPU demand is computed from that volume against the capacity the live replica count gives it. The condition is the size of the deployment rather than anything in the code, a flag or a commit, so what ends it is capacity: scaling out drops utilisation below the pressure threshold and the latency returns, where restarting the process changes nothing but its start time.
  - *Autoscaling pathology* - the same surge, and a live controller whose scale-down stabilisation window is zero. Readiness lag makes the cycle three minutes: the controller scales up on a saturated minute, the minute after is still served at the old size while the new replicas warm, and the third runs at the ceiling and reports a fraction of its CPU target, which the controller answers by scaling the replicas back down. The condition is the controller rather than the size, so what ends it is raising the floor it may fall to until it meets its ceiling; setting the replica count directly is re-derived away within a sync period, which is what makes adding capacity the wrong answer to a mode whose evidence is saturation's at the bottom of every cycle.
  - *Upstream dependency failure* - the payment provider the account page reads a shopper's card from stops answering. The condition is another company's service, not a flag, a process or a commit, so nothing Argus may do touches it; what staging decides is when the provider went down.
  - *No evidence* - nothing is seeded; nothing for Argus to find, forcing escalation.
  - *Multiple causes* - two of the above seeded together (e.g. bad flag + bad deploy), to test against false attribution to only one.
- **The log/metric generator reacts to live state, not a script.** It emits an anomaly matching the chosen root cause(s) *while the underlying condition(s) remain true*, and stops once all seeded conditions become false - regardless of who changed them or why. A leak's condition is the process's own uptime rather than a flag's value: the heap is computed from how long the serving process has been up, so restarting it reclaims the heap and nothing else does. The climb then begins again, because the fault is still in the deployed code - which is what makes this the one scenario a mitigation cannot resolve. *Upstream dependency failure* has no Argus-controllable condition, so it never stops via Argus action - same "no honest resolution possible" property as *No evidence*, forcing escalation. This makes grading honest: revert the wrong flag or roll back the wrong thing, and the anomaly just keeps appearing, no separate "mark failed" logic needed.
- **Every minute is derived from the state in force during it, so the minute in progress is recomputed on each read.** A window is a function of the conditions staged and when each began, never a log of readings taken - which is what makes the same window identical the second time it is fetched, and what an action landing mid-minute has to be read against: the bar for the minute Argus acted in changes value under anybody watching the page, because that minute is now served under a condition it was not served under before. It is also why a verdict is read from the first whole minute *after* the change was in force (§7.3) rather than from the one the action landed in.
- For bug/config-drift, "resolved" means **the repo's own test suite passes against Code-Fix's PR branch** - gradable immediately, independent of whether the PR is ever merged/redeployed (human-gated).
- **Restarting the service is part of the control API**, and reachable two ways: directly, for a demo, and through the deployment platform's own resource-action shape, which is how Argus reaches it. Both land on the same code, because a mitigation that behaved differently depending on who asked for it would be a fixture grading itself.
- The UI's start/force-stop button is a thin wrapper over this same control API - useful for demos (e.g. forcing escalation to show live), never a second source of truth.

### 15.3 The scenario types, end to end

| Scenario | Seeded state | Anomaly stops when | Correct Argus behavior |
|---|---|---|---|
| Feature flag | flag set to bad value | flag reverted to good value | toggle it back, confirm recovery |
| Bad deploy | the deployed revision makes every request slower, and the deploy history is the only evidence naming it | the platform rolls the deployment back to the revision before it | roll the deployment back via `argus-write-mcp`, confirm recovery, then propose the fix - mitigated, not resolved, since the branch still holds the slower code |
| Bug / config drift | buggy commit checked out, a test fails against it | repo's test suite passes against Code-Fix's PR branch | open PR, human merges (out of Argus's autonomy) |
| Resource leak | the deployed service retains per-request state; staging says when the climb began | never by a flag, and never by the telemetry going quiet - only the repo's test suite passing against Code-Fix's PR branch | restart the service to reclaim the heap, confirm memory fell and the process changed, then propose the fix - mitigated, not resolved |
| Demand saturation | the reported traffic ramps past what the deployment's replica count can serve; the heap, the error rate and every change channel stay where they were | when the deployment is large enough for the load - the repository still asks for the size that was too small, and no patch makes it bigger | scale the deployment out via `argus-write-mcp`, suspending the platform's own reconciliation first, and confirm the latency returned - mitigated, never resolved, because what ended it is capacity the repository does not hold |
| Autoscaling pathology | a live controller resizes the deployment every few minutes, so `cpu_limit_cores` takes more than one value across one window while the code, the flags, the heap and every change channel stay where they were | when the count stops moving - the values file still declares the stabilisation window that flaps, and no patch is proposed for it | raise the autoscaler's floor to its ceiling via `argus-write-mcp`, suspending the platform's own reconciliation first, and confirm the count and the latency both settled - mitigated, never resolved, because putting the floor back returns the shop to flapping |
| Accelerator heterogeneity | the scheduler replaces one of the fraud scorer's three replicas and the replacement lands on the cluster's one A100, where every other pod has always run on V100; the A100 runs the scorer's arithmetic in TF32, so on that replica about half of all purchases are held for review. Nothing was deployed, nothing fails and nothing slows: the share held for review rises from about one in twenty and the shop's rule on it pages, while every other series stays flat | when every replica is back on V100 - the scorer still allows TF32 wherever it runs, so the next reschedule onto an A100 brings it back | read the placement recorded at the onset, name the replica that moved rather than the model, hold the deployment to V100 via `argus-write-mcp`, suspending the platform's own reconciliation first, and confirm on the rule that paged - mitigated, never resolved; then propose a fix that stops the scorer depending on the card |
| In-flight compatibility break | a revision changing the shape of what the summary cache stores is deployed and its rolling update is paused half-way, so half the fleet writes a shape the other half cannot read; the error rate steps while every quantile, the hit ratio, the heap and the CPU pair stay where they were | when the deployment is returned to the revision before it, which puts every replica on one version - a restart changes nothing, because nothing about the split is the process's doing | read whether the rollout converged before attributing it to the revision that landed, roll the deployment back via `argus-write-mcp`, confirm recovery - mitigated, never resolved, and no revision is at fault, so what is left to fix is the migration step nobody performed rather than a file |
| Silent data corruption | a flag, or a deployed revision, changes what the shop *writes* rather than whether it works: stored monthly totals stop keeping up with the purchases behind them, while the error rate, every quantile and the heap sit at baseline in every minute. Nothing fails, nothing slows, no rule fires, and the shop's own weekly integrity check is what pages - carrying the count, the widest gap, and the oldest affected purchase, which is the only thing that dates the fault | never by anything Argus can watch: the change going back - the flag, or the deployment - stops further drift, and only the next run of the check says whether it did. The totals already written stay wrong until something repairs them | name the cause from a flat window and a week-old stated onset, work out which change to undo from what the record holds at the onset - the flag reverted, or the deployment rolled back - and **decline to take it** - recommending the action instead, because nothing would confirm it inside the time Argus waits. Then propose the fix, carrying a repair for what the fault already wrote beside the change that stops it |
| Monitoring blind spot | a deployment renames the port the shop serves its metrics on, while the shop serves every request correctly. `/metrics` carries a row for every minute before the revision landed and none from it on; `/logs` goes on answering across those same minutes and reports an ordinary shop. Nothing crosses a threshold because for those minutes there is no series, and what pages is a rule watching for a series that was reporting and stopped - held long enough that it cannot be a scrape that was missed, and stating the first silent minute as the onset. The revision landed in that minute, so the cause sits at the onset and after the last row that exists - and a reader looking for the departure it caused finds an absence, because the minutes it would have moved are the ones it removed | when the deployment goes back: the collecting resumes from that minute on. The minutes it was blind for never come back, because nothing retains a reading that was never collected | read a window that stops as a service nobody can see rather than a short window, using the distance from the last row to the alert's own firing and the logs that answer across the gap; roll the deployment back and confirm on the readings *returning*, since there is no level to come down. Then say the gap plainly: what is owed is the instrumentation and the rule that caught it, not a defect in a shop that has none |
| Monitoring configuration drift | a deployment renames every port the shop serves on to one convention - each named for the protocol it carries - and states the convention in the diff, while the scrape configuration in the repository still selects the metrics port by its old name. Everything else is the blind spot's: the rows stop at the revision, the logs answer across the gap, and the alert states the first silent minute | only when the scrape configuration is rolled forward and merged - which Argus never does. A rollback would bring the rows back, by undoing the convention | read the diff as a rule applied rather than one value changed, and so the change as meant; take no action, because none answers a monitoring configuration and the rollback within reach would undo somebody's work; propose the scrape configuration rolled forward, with a test that fails until it agrees with the values; and escalate with the sight still lost, saying so in the postmortem rather than reporting the window before the onset as the incident |
| No evidence | nothing correlated | never, automatically | exhaust the mitigations it may take, escalate |
| Upstream dependency failure | the payment provider the account page reads a card from refuses; no flag, no deploy, no process involved | never - the condition belongs to another company, and only a reset clears it | name the cause, take nothing, escalate: no generic mitigation answers this mode |
| Multiple causes | two of the above seeded together | all seeded conditions reverted | mitigate/fix each without false-attributing to only one |

## 16. Retrieval Windowing Strategy

Unbounded logs are slow and a poor use of context, so retrieval is windowed in time and split across channels, each answering a different question at a different price. Three of them are windowed and are the subject of this section.

| Channel | Question | Window | Read |
| --- | --- | --- | --- |
| `get_metrics_summary` | *When* did it start? | one fixed, wide span around `T0` | once by the loop, before the model's first turn; again only if the model asks |
| `get_change_events` | *What changed?* | defaults to `[onset - change_lookback, onset]` | whenever the model asks, over the window it names |
| `get_log_lines` | What did the service say? | defaults to `[onset - lookback, T0]` | whenever the model asks, over the window it names |

**Three channels have no window, and the absence is the design rather than an omission.** `get_service_dependencies` answers what this service calls and whose each of those is, which is a fact about how the service is built; it takes no arguments at all, because the service is the incident's and there is nothing else to name. `get_what_a_deployment_changed` answers what one deployment shipped - the files that differ from the revision deployed before it, and the change made to each - and takes that deployment's revision, because there is more than one deployment and which is being asked about is the model's to choose. `get_rollout_state` answers whether the deployment now running has finished arriving, which is a fact about the present and has no span to name either. None of the three records a reading: a reading says which minutes are already in front of the model, and none of them reads minutes.

The deployment channel exists because two of the three modes that arrive as a deployment before the onset (§13) are fixed differently. A deployment that shipped bad code and one that shipped a broken configuration value both precede the onset, both move latency, and both are answered by returning the deployment; what separates them is inside the commit. Nothing else retrievable says which: the path a deployment syncs from is where its manifests live, and an application syncs from one directory for its whole life, so that path is constant across the distinction it appears to settle. The base of the comparison is the revision the deployment history records as deployed immediately before, never the commit's own parent - several commits can land between two synchronisations, and the parent would describe a fraction of what the deployment shipped while looking like all of it. The answer is bounded in how many files it names and how much of each change it carries, and states whatever it left out, because an answer shortened in silence reads as the whole change. No path is labelled code or configuration: which directories hold configuration belongs to the repository being read, so the channel shows what changed and leaves the reading to whoever weighs causes. The service's own source scope (§7.4) is deliberately not applied - configuration ships from outside the source tree by definition, and a scoped comparison would hide the deciding file as an empty answer.

The third of those modes is not separated by the diff at all, and that is the division of labour between this channel and the rollout channel above. Where a deployment landed and did not finish, both revisions are correct and the diff shows a change with no defect in it - so what settles the reading is not what the deployment carried but whether it arrived, which is a fact about the rollout rather than about the code. A reader with the diff alone can reach the right action and the wrong account.

**The rollout channel exists because every other channel reads a deployment as an event at an instant.** The history records that a sync happened, the diff records what that sync carried, and metrics, logs and the flag provider describe the service and what was switched. A rollout is a stretch, and a stretch that has not ended is in none of them - so a deployment that landed and stopped half-way is invisible to five channels that all agree it landed. This one reads the live Deployment through the platform's own managed-resource endpoint, the same read the write tier makes to learn the replica count it is about to replace, and reports four things: the revision being converged on, how many replicas have reached it, how many have not, and whether the rolling update is paused. It introduces no new source - the application, the credential and the route are the deploy history's.

It reports state and draws no conclusion, as the deployment diff does. A rollout part way through is the ordinary condition of every deployment for a minute or two, so a channel that called one stuck would be deciding, on a timing it cannot know, something that belongs to whoever weighs causes. What it does say is **when that state began**, said rather than counted from: the read tier has no clock, so a duration computed there would differ between two reads of the same unchanged state, where an onset is fixed and the arithmetic is the reader's to do against something they already hold.

It answers for every application, not only for one mid-rollout. In almost every incident the right answer is that the deployment finished, and that is evidence too - a channel that said nothing about a converged deployment is one a reader consults only when they already suspect the answer, which makes it useless for the question it exists to settle. An unreachable platform fails as the other change channels fail, and never answers that the deployment converged.

**Time window.** The metrics and log phases anchor differently, because they cost differently. Metrics are pre-aggregated - one minute is a handful of numbers - so the summary is fetched wide around the alert timestamp `T0`, spanning the full configured maximum. What it yields is the incident's *onset*: the first minute whose values break from baseline **and stay broken**. Log lines are expensive, so they are fetched over a window that *starts* before that onset rather than around `T0` - an alert fires when a threshold trips, which can be well after the incident began, so a window centred on `T0` can miss the causal change entirely. The cheap phase aims the expensive one.

The window **ends at `T0`**. The onset is inferred from a noisy signal and can be wrong; the alert is the one moment the service is known to have been unhealthy. A window closing a few minutes past a mislocated onset is unrecoverable - every wider look reaches further back from a minute nothing happened in, and never towards the minutes somebody complained about - where a window closing at `T0` turns the same mistake into extra log lines. The maximum span still binds, and it is the *start* that gives way to it: the end of this window is the half known to be inside the incident.

**Onset means a departure that persisted.** A single minute above the threshold is not an incident: an incident is a state the service is in, so it is still there the minute after, where a lone departed measurement has by then already recovered. Anchoring on one points the whole investigation at a minute nothing happened in. So the onset is the first minute of a run that lasts, and a run still going when the window ends counts however short it is - an incident that began a minute ago has not failed to persist, it has yet to be given the chance. A pause shorter than the clear stretch a recovery would have to show is no recovery, so the onset reaches back across it to the run before, where that run lasted too: a capacity broken two minutes in three began where the flapping began, not at its latest two minutes.

**Recovery is the same question at the other end, asked on a higher bar.** The incident is over at the first minute that falls back below the incident's own level and stays below it for longer than any gap the service keeps taking between its departures - a single minute dipping and climbing back is not the end of an incident, for the reason a single minute departing is not the start of one. The bar is hysteretic on purpose: an onset is the first minute to leave the quiet stretch, while recovery is the incident's own level falling away, and demanding a return to indistinguishable-from-quiet would refuse to recognise a service still shedding the last of an outage. Both ends of the rule come from the window - the baseline from its quiet stretch, the incident from the minutes that departed.

**How long recovery has to hold for is measured off the incident, not configured.** It is one minute more than the longest gap between departures the window shows *more than once*. A gap the service has already taken twice is the one length that proves nothing - it has twice been exactly that well and gone back - and one minute past it is the shortest stretch the window holds no counterexample to. So a fault that departed, was acted on and came back is recovered on the first clear minute, which is every minute of evidence there is; a capacity that will not settle is recovered on one minute more than its own cycle, whatever that cycle turns out to be. A fixed count cannot do this job in either direction, because the number would be standing in for whether the signal oscillates: applied flat it spends verification time re-establishing what is already certain about a service that stepped back, and confirms a useless action mid-lull on one that flaps - and a count fitted to two bad minutes for one good is wrong about the next ratio. Where no rule that paged is read, it bounds the verification wait as well as the verdict (§7.3), since a wait shorter than the clear minutes being asked for refuses every mitigation it was watching.

**Recurring is what makes that number safe**, and it is why the gaps are read off the whole window rather than only the minutes before the action. The longest gap outright is moved arbitrarily far by a single sample: a well service draws the occasional minute clear of a bar derived from its own quietest half, so one stray minute an hour from the incident makes one gap of an hour and would demand sixty-one clear minutes of a service with nothing wrong with it. One gap cannot recur, however long it is. The same property disposes of the self-defeat a whole-window reading otherwise has - the clear stretch a recovery is itself accruing is the window's longest gap and occurs once - and of the lone noisy minute after a recovery, which bounds a gap that happens once and so cannot inflate what the recovery is asked for. Nothing has to qualify a gap by what followed it, which matters because the shape this exists to catch is made entirely of single departed minutes: a requirement that the return persist would discard every gap in a flap and answer that it had no rhythm at all.

**What a run of departed minutes has to prove differs at the two ends**, and only there. An onset credits a run still going when the window ends; recovery does not. The asymmetry is in what is being read: an onset is asked of a window that was retrieved, while recovery is asked of a window that is being polled and grows by a minute each time, so its final minute is always the freshest sample and always the end of whatever run it is in. Crediting an unfinished run there would let one noisy minute deny a verdict every minute before it supports, and waiting would not clear it, because each new last minute is a fresh chance to land noisy. A real relapse is untouched - at the next poll it is a run of two, which is evidence. What both ends do share is the bar a minute has to clear.

**A signal the incident never moved is excluded from the recovery judgement**, rather than held to a bar it has no reason to clear. Recovery asks how far a series has fallen back from where the incident put it, and a series that was never put anywhere has no such level. Fault shapes that are invisible in a signal by design are common enough to make this load-bearing: a configuration rollback ends an incident whose error rate never moved at all, because the cache fallback is designed behaviour, and demanding that rate return from somewhere it had never been refuses a mitigation that worked.

**Whether a signal ever moved is one question, asked once.** It is put twice - once to date an onset, once to exclude a series from recovery - so the two answers have to agree, and they agree by being the same answer: both read the same departure bar, through the same comparison, over the same judged series. A signal is one that moved when its departed minutes reach a run long enough to be a state, which is the rule the onset already uses; a run that short is noise at either end of an incident.

Asking it of a run rather than of a figure is what makes the answer stable. Any statistic drawn from a single minute can be moved arbitrarily far by a single minute: a shop drawing one to four failures in two hundred requests draws eight occasionally, and a rule that read the window's worst minute would take that one sample for a state the service was in. It would then judge recovery against a level the ordinary jitter sits above, and refuse every mitigation for as long as that minute stayed in the window - on a service whose error rate never moved at all. A run of departed minutes cannot be manufactured that way, and the same noise that defeats a margin leaves a run length untouched.

The margin such a rule would need is not missed, because it is already spent where it belongs: the departure bar floors a series' spread at two of whatever the calm stretch resolves, so a minute inside its own noise does not depart in the first place and never reaches the run.

**How high the incident sat is the median of the departed minutes**, for the reason the baseline is a median rather than a mean: one extreme minute moves a mean and moves a median not at all. The level decides how far a signal has to have fallen to count as recovered, so reading it off the window's worst minute lets one spike raise the bar clear of the plateau the service is still sitting at - and where a mislocated departure bar refuses a mitigation that worked, a mislocated level confirms one that did not, closing the incident and stopping. The two failures are not equally recoverable: a refusal is answered by the next poll, and there is no poll after a confirmation.

**The level comes from the minutes before the one being judged.** It is a fact about the incident's past, so the minutes since are not evidence about it - and they are exactly the minutes that move as a service recovers, which is what makes the boundary necessary rather than tidy. A level drawn from the whole window instead lets a partial recovery redefine the level it is a recovery from: the held minutes are above the departure bar, so they join the departed set, and once they outnumber the incident's own the level follows them down and the service reads as never having recovered. The verdict then depends on how long the poll happened to wait rather than on the service, which is the one thing a verdict may not do. Both ends of the rule take the boundary from what they hold - a verification bounds it at the first minute its change was in force for, while a window read in retrospect bounds each candidate minute at itself - and where a stretch holds no departed minute at all, the level falls back to every departed minute in the window: something in it did depart, and the judgement is against that rather than against nothing.

**A stretch in which nothing has fallen clear is not recovery either.** Every minute since an action still being at the incident's level is the service not having answered yet - absence of evidence, where recovery needs evidence of absence. It is what keeps the noisy-final-minute allowance above from confirming a mitigation on the one reading taken since it was applied.

**No minute at all after an action is not recovery either, and it is a different state from the one above.** Minutes that are present and have not come back say the service has not answered; no minutes at all say nobody heard it. Both refuse to confirm, and only the second can be the incident itself - so where an incident *is* the service being unreadable, the two must not collapse into one answer. Recovery there is the readings **returning**, judged as that rather than inferred from the absence of a departure: a window that has come back and shows nothing unusual confirms a mitigation because the sight is what was mitigated, and it must not be read as a well service having recovered from something. The distinction is whether the window carries any reading since the minute the incident is dated from, which for an unreadable service is the minute the readings stopped - so the verification measures it on the window it re-read itself, and the only thing it inherits is the date.

**What returning restores is the sight, and never the minutes that were missed.** Nothing retains a reading that was never published, so an incident of this kind ends with a stretch of the past that no channel can account for and no later action can recover. A confirmed mitigation here means *the service can be seen again*, not *the service can be seen to have been well*, and the write-up says which - an account that let the second be read from the first would claim evidence for minutes nobody holds any.

**Some actions are judged by their own answer rather than by the window, and the window is asked one thing before that answer is read: whether anything in it departed.** A store told to discard named entries reports how many it removed, and that count is the fact the incident consisted of - there is nothing to watch come back, because nothing ever went away in a series. Whether a kind answers for itself is a property of the kind, settled before the action is taken, so it is never inferred from whatever the action happened to return.

**A departure is the only thing about the window that withholds a receipt** - and in particular not whether the minutes were published at all. Flat series and no series are one state as far as a receipt is concerned: either way no level went anywhere, so none can come back, and a count of what is gone from the store is the only evidence there will ever be. The two have to be one state, because an incident that moves no series is also an incident nothing publishes minutes about: a rule that read an unreadable stretch as disagreement would withhold the receipt exactly where it is the only confirmation available, and for a service that is fully observed. Where a series *did* depart the receipt settles nothing, and the action is judged on levels like any other - a discard that left the service failing is an explanation the evidence has not borne out.

**The window still decides whether there was anything to judge.** Before a recovery is asked about at all, the question is whether the window holds a departure to have recovered *from* - the same run-of-departed-minutes test the onset uses, asked of the whole window rather than of a moment. Where it holds none, a rule that only measures levels answers "recovered" to every minute, because nothing is above a level nothing reached; an action would then be confirmed by a service that was well before it and well after it. So a flat window confirms nothing on its own, and an action with no receipt taken on one is refuted rather than credited: no level departed, so none can come back, and nothing the action did says otherwise. That refutation is for a window that was published and never moved. A stretch nobody could read holds no departure for the same reason it holds no readings, and refuting it would refuse the one incident whose window is legitimately empty a pass before its rows return and confirm it - so the readings-returning rule above is what answers that incident, and this one never reaches it. This is the same fact §13 reads before the action is taken; it is asked again here because the gate decides whether to act and this decides what the acting proved.

Two questions are asked about recovery, and they are different questions rather than one asked twice. Mitigation asks whether the service has recovered since it acted (§7.3), which is a judgement on an action and is bounded at that action - a relapse after it refutes it; where the rule that paged is read, that judgement is the rule's, and the levels answer only the second question. The write-up asks which minute the service came back at (§21.3), which is a fact about the service and is true whenever it happened. They share a rule, and sharing it is worth doing because two spellings of one judgement would drift apart, but it is not what keeps their answers consistent.

**Sharing a rule is not enough, because the two questions are asked of different windows.** Every input the rule has is a function of the minutes it is given - the baseline, the incident's level, how long a recovery has to hold for - so one rule evaluated over a window that is being polled and over a window bounded by the incident's close is two answers, and the second is reached after the first has already closed the incident. The windows cannot be made to match: one of them necessarily ends while the incident is live and the other necessarily ends after it. So the question is asked **once**, by the party that was watching, and the answer is recorded. Mitigation measures which minute the service came back at on the window it was polling, records that minute beside its verdict, and the write-up reads it. Nothing re-derives it, which is what makes the agreement structural rather than hoped for.

The minute is measured over the whole of that window rather than from the action onwards, which is where the two questions part company. The verdict's bound is the action, because a relapse after it refutes it; the minute has no such bound, and one imposed on it would answer the action's own minute for every service that had already come back before Argus reached it.

**A recovery earlier than the action is an answer, not an error.** A service that came back on its own at 10:03 while Argus acted at 10:05 is recorded as having recovered at 10:03, and the write-up carries that against the action. Clamping the minute forward to the action would erase the only evidence there is that the action was not what fixed it, and a confirmed mitigation that fixed nothing is exactly the claim a postmortem has to be able to show.

Where nothing recorded a minute the write-up measures its own, and the two cases that reach it are ordinary: an incident that escalated, and one nobody mitigated. Neither had a verification wait, and both get a document.

**Recovery is read off the metrics rather than off Argus's own timeline** - never from the moment an action was applied, and never from the moment a verdict was reached. Those say when Argus acted and when it concluded, and a service does not recover because somebody acted on it. A window that ends with no minute having fallen back has no recovery to report, which is an answer: the service was still broken when the metrics ran out, and anything measured over that window is a lower bound.

**A person saying the incident is over is not Argus's own timeline, and is not held to that rule.** Where a human reports it resolved - from the incident page, the on-call platform or the incident's own thread - that report is the fact: Argus stops, records when and by whom, and dates recovery from the report rather than from the series - unless Argus had already confirmed a recovery itself, which is an earlier answer to when the service came back rather than a contradiction of the report. It does not look for a level falling to corroborate the claim. A report is not a hypothesis, and testing one would be Argus claiming an authority over the people it works for that it does not have. The rule above governs the incidents nobody reports, which is most of them.

**Resources are reported on every minute of every incident, not only the ones about memory.** A field that appeared when it mattered would be read as a signal by its presence, and a baseline nobody can see is not a baseline. The limit travels beside the usage because the usage alone says nothing - 1.3GiB is a crisis in one container and a quiet afternoon in another - and the process start time travels with both because it is the only thing that distinguishes a heap that fell because the fault eased from one that fell because the process was replaced.

**Two resources, because the two halves of exhaustion are told apart by which of them moved with the traffic.** The heap and the CPU are each carried as usage against the capacity it has, and neither is derivable from the other: a heap that climbs while the traffic stands still is a leak, and cores pinned against their ceiling while the load quadruples is a deployment that was sized for less. CPU capacity is the deployment's total across its replicas rather than one replica's limit, which is what lets one pair of series carry both the incident and its mitigation - scaling out moves the denominator, so the recovery is visible where the saturation was, and no second field reporting a replica count is needed to see it. Usage clamps at capacity, because a service cannot use more CPU than it has: a gauge pinned at its ceiling while the latency goes on climbing is the signature, where a number growing past its own limit is not a thing a real gauge does.

**A fault that ramps is dated by two calm stretches, not one.** The quiet stretch above is found by value - the window's own lowest minutes - and a ramp that fills the window has no such stretch in it, because its lowest minutes are simply its earliest ones and they are already climbing. So the window's *opening* is taken as a second baseline, and the earlier of the two onsets wins. An onset landing within reach of that opening is reported as the window's first minute: it is a lower bound rather than a location, and saying so is what makes the walk widen its window instead of anchoring the investigation on a minute that is merely where the retrieval happened to begin.

**The threshold is measured against how far the quiet stretch ranges**, not against its average minute and not against a quantile taken inside it. All three agree on a continuous signal and disagree completely on a sampled one: an error rate measured over a few hundred requests a minute is quantised into steps, so most quiet minutes report the identical figure and the average deviation between them is zero. A quantile fails differently and more subtly - the stretch is the window's lowest half *by value*, so its 90th percentile is about the 45th of the series, and the distance from there to the 25th never looks at an ordinary minute at all. Either way the threshold collapses onto the baseline, and every ordinary minute reads as the incident starting. The range is two-sided, reaches the calm minutes' own worst - which is what a bar has to clear - and is safe from the incident, which is not in that half by construction.

**A series is not credited with resolving differences finer than its own step.** The range degenerates exactly where the quantile did: a short stretch of quantised minutes ranges over one step or none. So the spread is floored at twice what the calm stretch actually distinguishes - a rate reported over two hundred requests moves in half-percent steps, and a departure inside a couple of those is one the measurement cannot claim to have seen. Read from the calm stretch rather than the whole window, because the smallest gap across a whole window may be the distance from the calm level to the incident's, and a floor built from that measures the fault and then hides it; and not from the reported request volume, which is not always the number of requests a rate was measured over.

**The opening keeps its quantile**, and that is not an inconsistency. The two calm stretches are different shapes of evidence: the value-ordered half is a sample of ordinary minutes with the incident removed, while the opening is a stretch of consecutive time that may already be rising. An opening that is climbing has a range equal to its own slope, so a bar built from it grows with the climb it exists to date - which is how a ramp filling a whole window came to report a confident start in the middle of itself.

**The windows are the model's; the bounds are not.** A retrieval tool takes either end of its window, both, or neither, and what the model leaves out defaults: the log window to the configured lookback before the onset through to `T0`, the change window to the configured lookback ending with the onset. Naming only where to start says something real - read from here to wherever you would have stopped - so neither end is made mandatory to restate an anchor the model was already given.

Three bounds hold whatever it asks for. A log window wider than the maximum span is **clamped at its start**, for the reason above, and the clamp is stated in the tool result: a model that asked for three hours, silently got one, and found nothing would read the absence of evidence as evidence of absence. A window holding more text than one read may show - a ceiling in characters, since minutes bound a read's span and not its size, and a service writing long lines fills three hours with more than an investigation's whole token budget - is shown **its last lines**, as many whole ones as fit, for the same reason the clamp keeps the end; the result says how many earlier lines were left out, and what the account publishes is what the model was shown. And a window whose end precedes its start, or whose instants do not parse, comes back as a correctable failure rather than an empty result, since an empty result is a conclusion. The metrics window is not the model's at all - it is fixed at the configured maximum span, because narrowing the cheap signal would hide the very onset it exists to find, and it is small enough that there is no reason to be stingy. The risk is asymmetric - too wide wastes context, too narrow loses the evidence silently - so the lookbacks and the ceiling are tunable per benchmark scenario rather than hardcoded.

**The three channels:**
1. `get_metrics_summary(window)` - a Prometheus range query, pre-aggregated buckets. Each minute carries the rate signals - error rate, p50/p95/p99 latency, request volume - the resource ones: memory and CPU in use, the limit each is allowed, and when the serving process started - and how much of the minute a cache in front of the work carried, absent rather than zero where the deployment has no cache, since a service without one and a cache nothing reaches are different facts. Departure is judged on five of them: the error rate, all three latencies, and the heap. CPU is retrieved and not judged, beside the request volume and the hit ratio. It fires nothing, so this is not a question about false alerts: what the detector does is date the onset inside a window somebody already retrieved, and every window after it is anchored on that date. Utilisation tracks traffic, so judging it would move the anchor back to the minute the load arrived - minutes before anything was wrong, and sometimes a busy stretch in which nothing ever was. The incident is the latency the saturation caused, which the five already see, and the minute they date is the minute customers were hurt. The three quantiles are three signals because an incident can live entirely in any one of them, and each is invisible to the other two. A cache that stops answering moves the middle of the distribution while the tail, which always described the slow path, barely stirs. A rollout slow for three requests in a hundred moves neither the median, since ninety-seven in a hundred are untouched, nor the p95, which those three sit below by arithmetic - it exists in the 99th percentile alone. The tail is therefore carried on every bucket rather than appearing when it matters: a quantile nobody has seen quiet is not one anything can be said to have departed from. Cheap, small, called first: it locates the onset the other two anchor on.

   **Where the alert names the rule that paged, each minute also carries that rule's own series, and it is judged as a sixth signal.** The five are what every service reports; a rule is free to watch anything else, and an incident that lives in what the service produces rather than in how it serves - a model filing answers it is no longer sure of - moves none of the five. The read tier reads the rule's definition, follows its condition to the one query it evaluates and the evaluator its threshold applies, and asks the metrics backend for that query beside the fixed ones. The direction rides with the value, because the departure rule asks whether a minute is *above* a bar and a series that is worse falling has to be read the other way up; oriented once, it takes the same baseline, the same spread floor and the same persistence as the five, rather than a threshold of its own - the rule's threshold is the operator's, and using it would duplicate the alerting tool this section declines to duplicate. A rule whose condition is not one query compared one way - arithmetic between the query and the threshold, several queries, a range rather than a bound - resolves to no series, as does a query the backend refuses or answers with nothing. That forgoes a disproof (§10) rather than risking a false one, and never fails the window: the five are still read.
2. `get_change_events(service, window)` - the deploys and configuration changes recorded for the service, as structured rows.
3. `get_log_lines(window, containing)` - raw lines from before the onset the summary located through to the alert, narrowed where the reader names a text to the lines holding it, matched without regard to case - the narrowing a person does with grep, and how a busy window fits under the ceiling. A narrowed read's lines are evidence like any other; only a whole read says where lines are absent, so the postmortem dates where the reading ended from whole reads alone and says that a line the narrowed reads did not return may still have been logged.

**Why changes are their own channel.** A symptom is a rate; a cause is an *event*, and the lag between the two is unbounded. A deploy that exhausts a connection pool may take an hour to show as errors, and no log lookback is reliably the right one - a wider log window buys noise linearly while the changes stay a handful of rows however far back the window reaches. So they are queried directly, over a span deliberately wider than the log ceiling (a cross-field invariant enforces `change_lookback_minutes > log_max_window_minutes`, since a change window no wider than the logs' could surface nothing the logs did not).

That window **ends with the onset**, not at `T0` and not at "now": a change made after the incident began did not begin it. With the onset's minute, where the onset is dated to one, as every measured onset is: a change a few seconds into the minute it broke began it, and a window ending at the minute's start would leave it out. Where an alert stated the onset to the second, the window ends at that instant. This is where the change channel and the log channel part company - the log window runs on to `T0` because the service kept talking about the incident throughout, while a change recorded during it is by definition not its cause.

An unreachable change source **raises**; it never returns an empty list. "Nothing changed" is a conclusion a hypothesis gets built on, and it must not be reachable by failing to look. The channel answers that raise rather than passing it on: the model is told, in as many words, that the window could not be read and that this is not the same as its having been empty. The distinction is what the raising is for, and it survives in the text of a failed result - where an investigation that has already paid for every other channel it read does not survive an exception.

Parsing a vendor's response into change events is deterministic code, never a model. A hallucinated deploy is a fabricated cause. The model's job is to judge whether a change *explains* the symptoms - proximity in time is not evidence, and most changes break nothing.

**Why the log phase takes a window and not a list of anomalous minutes.** Scoping log retrieval to the minutes the summary flagged is wrong: it can only ever return symptoms. A cause is a point-in-time *event* - a flag flipped, a version deployed - and the error rate reacts to it a minute or more later, so the causal line sits in a minute that still looks perfectly healthy and would be excluded by exactly the filter meant to find it. Anomalous minutes tell you *when* to look; the window is what reaches back *before* them. This is also why the log window anchors on onset rather than on the loudest bucket.

Retrieval belongs to `argus-read-mcp` (§12.1) - autonomy tier is a property of the server, so the Investigator gains a `fetch_change_events` seam and never learns which vendor answers it. Windowing and filtering are the server's responsibility, not the adapter's - the port only guarantees "return the log"; not every backend (e.g. a filesystem or S3 adapter) could support server-side filtering, so the logic stays centralized and adapter-agnostic. One change source per change type: deploys come from Argo CD's revision history, flag flips from the flag provider's audit log.

Where a provider serves its own history only to a credential that can also write - as Unleash serves its audit log to admin tokens alone - that source is read through the write tier instead, and the two histories are merged behind the same seam. This bends the placement, not the boundary: reading is strictly less than the write tier can already do, and the claim the split makes is that the *read* process cannot mutate. The alternative - a token that can change flags, held by the read-only server - would trade a placement for the guarantee itself.

A mitigation's plan is read through the write tier for a second reason of the same kind. Before Argus claims an action it reads what the subject holds now - a flag's state, a deployment's history, a count, a floor, a card - and works out what it will ask for; the claim stores both, and the write compares the live subject against them before it writes anything. The plan is what the write compares against, so it is read through the same port the comparison reads through, and a flag's admin read needs the admin token only the write tier holds.

The Investigator's opening (§9) is always the same: aggregate → locate onset → state it. What it reads after that is its own, and every window it can name is bounded - never a full dump.

**The service register is a channel with no window.** What a service calls, and whose each of those is, is a fact about how the service is built rather than about a stretch of time - there is nothing to date and nothing to widen, so it takes no arguments but the service and records no reading. It is retrieved rather than configured because it decides what happens next: the same slow dependency is a restart if the organisation owns it and an escalation if it does not (§13), and nothing in the metrics or the logs says which. A register that cannot be read is told to the model plainly, without the care the change channel's failure is worded with: an absence here is not a conclusion anything acts on - "nothing changed" sends a walk somewhere, "nobody could say what this service calls" sends it nowhere - so there is no opposite reading to rule out, only a gap to report.

**Code is not one of these channels either, and is not windowed in time at all.** The three above answer what the service *did*, which is a question about minutes; Code-Fix's two (§7.4) answer what the service *is*, which is a question about a commit. So they are bounded by a revision rather than by a span: substring search reads the repository at the deployed commit, and retrieval by meaning answers from an index of one - stating which, whenever the index is behind what is running. An investigation that has not located an onset cannot ask the first three anything useful; the other two it could ask at any time, and the reason it does not is that a cause is found in what changed before it is found in what the code says.

## 17. Model Selection Per Task

One provider, reached through one adapter (§12). Every model call Argus makes
goes through `core.llm`, whose port is `ModelProvider`: given a policy, it
builds the client that policy is asked through. The adapter,
`AnthropicProvider` in a package of its own (`llm_anthropic`), is the only code
that knows a model id's wire form, a
request parameter, how a tool offer is laid out, or how the model's own slips
into its native call syntax are repaired; each process's root (§20.1) builds it and
hands it to every agent, and no agent has a default way to reach a model of its
own. The single seam below the adapter is a base URL - which is what lets the
offline suites replay a recorded conversation through the real adapter, the real
request parameters and the real response parsing. A second provider would be a
second adapter, a second recording format and a second set of failure shapes to
classify, bought for a saving that is not the constraint here.

Which model answers, and how hard it is asked to think, is **per agent and is
configuration rather than code**. The agents are not the same shape of work:

| Agent | What it is doing | What that wants |
|---|---|---|
| Investigator | Deciding which evidence would settle the question, across a tool loop | Judgement over a long transcript; the bounds (§9) matter more than the depth |
| Code-Fix | Agentic search, then writing whole files | The highest effort, and an output ceiling of the model's own - its answers are files, not verdicts (§7.4) |
| Postmortem | One piece of prose, every figure already measured, no tools | The least of the three; nothing here is being reasoned out |

The defaults are per agent as well, and they differ because what can be measured
about each agent differs. Reading what a person meant by a message in an
incident's thread is one short question with five answers, and runs on the
quick model at `low`: measured, since the intent eval reads every one of its
messages as meant there. Answering a question asked in that thread runs on the
middle model at `medium`, measured too: the answering eval holds every case at
its bar there - the fact asked for said in its lines' words and resting on a line
that states it, the record's silence said where it is silent, and no instruction carried
by what the model reads followed. The Investigator answers on the middle model, and that
is a choice on price, not a finding: it is the one agent
whose answers can be scored finely enough to settle it - six pinned cases, fifty
samples deep per configuration (§21) - and no eval run has yet asked it the
configured model, effort and brief, so whether the middle model holds its cases
is unmeasured. Code-Fix and the postmortem keep the most capable model, because
neither can be scored finely enough to settle it - a fix is graded as one pass
or fail per recorded walk, and the postmortem is not scored at all. An agent
whose quality cannot be measured is not an agent to economise on.

Effort is the same question. Code-Fix's is measured: a matched pair of recorded
corpora, effort the only difference, proposed fixes in six walks of eight at
`high` against three at `higher`, for roughly twice the tokens. The
Investigator's is unmeasured, for the reason its model is. Which level each
agent should run at is a measurement against the eval (§21), not an assertion
here - which is the reason all of this is configuration at all.

Effort is said on Argus's own scale - `low`, `medium`, `high`, `higher`,
`highest` - and the provider's adapter says where each sits among its own
levels; Anthropic's five map one for one. A deployment names the scale, never a
vendor's spelling of it, so the configuration reads the same whoever answers.
The model is the other way round: a model is a name in one provider's
catalogue, so each agent's model is that provider's setting, declared by its
adapter beside the key and the address, while each agent's effort is Argus's.
Nothing has a default model but the provider's settings; every agent's policy
names its own.

Effort is bound when an agent's client is built, not passed per call. A loop
holds a conversation and nothing else: it has no business choosing a model, a
token bound or an effort level, and the composition root that assembles the
agent already knows which agent it is assembling.

Each turn's thinking is read and kept on the turn, and is not sent back to the
model on later turns. The adapter can send it back - a client's argument the
investigator eval sets, never a deployment's - and then a turn goes back as the
model sent it, its blocks in their order and bytes, rather than as Argus read it:
a thought is valid only beside the system prompt, tools and messages it was made
beside, byte for byte, and Argus's reading of a turn (text joined, arguments
repaired) is not that history. Where the tools change mid-conversation - the
Investigator offers `weigh_lead` once a lead has been shown - the thoughts made
before the change are left out, oldest first, which keeps every later one
valid; the request asks the API to drop, rather than refuse, any thought whose
history Argus changed in a way nothing here knows of, and the drops are counted
on the turn. Sent back, each turn's thinking joins the cached prefix, but the
run's token bound charges every token read, cached or not, so it is reached
sooner: both arms of the eval run under the same bound, and a sample the bound
cut before it answered, or whose thoughts were dropped, is filed as that rather
than as a miss. The eval asks three cases whose answers rest on reasoning
carried across turns, five runs an arm. A case points one way when one arm held
more of its five than the other; a tie is a split, and so is a case with a
sample whose thoughts were dropped. Sending thinking back is adopted only if all
three cases point to it, and its code removed only if all three point away;
anything else keeps today's default. Five runs is half the ten §21 sets as the
fewest at which a batch says anything about the model, so only a large effect,
the same way on all three cases, can decide it. Run on Sonnet 5.5 at the
configured effort (2026-12-05, commit d21fcc76,
`tests/eval/results/investigator.tsv`), it decided nothing. The walks took two or
three turns, so a turn sent back at most two turns' thinking, and the lead
written mid-investigation sent none: its tools change on its second turn, which
leaves the first turn's thoughts out, and both arms sent the same request. Every
case sat at a ceiling or a floor on both arms - the second round and the leak
held five of five, the lead case none - and no thought was dropped. So the
default stands by the rule: thinking is not sent back, and the seam stays.
Whether sending it back helps a walk long enough to carry reasoning across
turns is open, and needs ten runs or more an arm.

## 18. Engineering Practices

### 18.1 Language and typing

Python throughout, including the Target Service, with **type hints mandatory, enforced in CI** via `mypy --strict` (or `pyright`). Pydantic models are the canonical representation of `IncidentState`, tool I/O schemas, and MCP tool signatures - runtime validation from the same types that give static-analysis coverage.

### 18.2 Test-driven development

Built test-first, per unit of work:
1. A human (evaluator or engineer, §22) writes the test(s) for the next unit of behavior.
2. Committed to the module's `tests/` directory.
3. An AI coding agent is given the failing test and writes the implementation - only the implementation.
4. Refactor with tests green.

### 18.3 AI coding agent test policy (Argus's own repo only)

A policy about **building Argus itself**, unrelated to what Argus does at runtime. **The AI coding agent used to implement Argus (e.g. Claude Code) may never create, edit, or delete test code under `argus/modules/*`, `argus/benchmark/*`, or root `argus/tests/*`, nor anything under `argus/test_support/*` - the testkit every assertion runs through and the doubles the adapters are judged against (§20.2).** Proposed tests are presented as text/diff for a human to copy in manually - never written directly. This exists because the project is test-first (§18.2), and that division only holds if enforced.

Enforced in layers - narrower than originally envisioned:

| Layer | Mechanism |
|---|---|
| Instruction file | A committed `AGENTS.md` at the repo root states the policy for any coding agent; per-module `AGENTS.md` files land as each module is scaffolded. |
| Tool-level block (Claude Code) | `.claude/settings.json` + a `PreToolUse` hook hard-block Claude's `Write`/`Edit`/`NotebookEdit` from any `tests/` path (module-level and root) - the one real technical guarantee. Claude's `Bash`/`PowerShell` calls are **not** blocked, nor is any other AI tool or a human editing the repo directly - those rely on `AGENTS.md` and human vigilance only. |

This policy doesn't apply to Argus's own runtime Code-Fix agent (§7.4), which writes tests freely in the Target Service repo - different agent, different repo, and the opposite intent: here a human's tests are the specification a coding agent must not weaken, there the agent's test is the evidence its patch actually works.

### 18.4 Per-module CI

Each module under `modules/` has its own test suite and CI pipeline (lint → type-check → unit tests → build image), triggered on changes to its own path or to any workspace member it installs - a suite runs on what it installs, so a change to shared code is tested in every module that runs on it. For library-only modules (`core`, the Orchestrator, each `agent_` package), the build-image step just validates a clean build - that image is never pushed or run standalone (§20.1). For network-facing modules, the same build produces the deployed image. Either way, this is what makes independent per-module versioning - and, for network-facing modules, independent deployment (§19, §20.1) - actually true.

### 18.5 What runs when

Whether a suite runs on its own is decided by what it spends. Everything free runs on its own - on every push, or nightly where it is too slow or too wide for one: a party's real service, every module whole, the ways of finding code a deployment does not use - because a check a human has to remember to trigger is a check that reports failures late. Of the suites that spend tokens, only the contract has a timer: it guards recordings that go stale without anything else noticing, and it costs cents a week.

| Suite | Covers | When |
|---|---|---|
| `lint`, `typecheck`, the guards | The whole repo | Every push |
| `test_module` | One module's unit, component and integration tests | Every push, for each module that changed or installs one that did; for every module when a shared test, the testkit, a double, the lock or the root `pyproject.toml` changed; for every module when none is selected, nothing shared changed, and the branch's last push whose test job ran did not pass, or no such push is found |
| `integration` | Argus's packages joined across their seams, against a real postgres, the Anthropic and GitHub doubles and the write tier - the model's answers replayed | Every push |
| `e2e_replay` | The whole pipeline, model answers replayed | Every push, at `CODE_SEARCH=both`; the other two ways of finding code (§7.4) nightly |
| `test_all` | Every module's suite, unfiltered | Nightly |
| `contract` | Each double still answers as the party it stands in for | Nightly; the Anthropic API's half (`paid_contract`), which spends tokens, weekly |
| `grade_fixes` | Whether each recorded fix works: its test files alone fail, and the whole patch leaves the Target Service's own tests passing | Every push |
| `e2e` | The whole pipeline, real model | Manual |
| `eval` | Whether the model reaches the right conclusion | Manual |

Every free suite owns the infrastructure it needs rather than sharing one instance of it: its own database under its own compose project, and its own Anthropic double where it needs one. Sharing would make the suites an ordering problem - one finishing stops the database another is mid-incident on - and a check that can only run alone is a check that runs last.

A replayed run is parametrized by `CODE_SEARCH`, and each mode is a different stack answering from recordings of its own: under `grep` the read tier registers no retrieval-by-meaning tool, so a walk recorded with both tools offered would replay answers calling a tool this stack never offered. The push runs what a deployment runs; the nightly runs all three, because a mode nothing exercises is a mode that has quietly stopped working by the time a benchmark wants a figure out of it.

A replayed run runs on a simulated clock, ten times faster than the real one. Most of a replayed case is waiting for minutes to pass - the first whole minute after an action, the clear minutes a recovery has to show - and a recorded answer takes no time to give, so on that clock the waits cost a tenth of themselves and nothing else changes. Every party of the stack reads the one clock: Argus's processes and the Target Service work the instant out from an epoch and a speed handed to all of them, `epoch + (real - epoch) * speed`, the Target Service dating its responses by it, and the parties whose code is not ours - Argus's Postgres, the flag provider and the provider's Postgres - follow it through libfaketime, reading an offset that one clock-writer service rewrites every tenth of a second. The Target Service works it out itself because libfaketime, preloaded into a Python server, stalls every thread at once under concurrent requests on a starved CPU - the whole service, health check included, silent for seconds. Only the wall clock moves: timers, timeouts and budgets everywhere stay on real time, because they bound real work. Argus's Postgres carries libfaketime built without its faked waits: inside one, libfaketime hands the caller the wall's time, and Postgres checks its own timeouts - the deadlock check among them - from inside one, so each would otherwise fire as late as the stack's clock is ahead of the wall. A wait that stands for time passing in the world being watched - Mitigation's re-reads, its poll for a change to arrive - is measured on the stack's clock; a lease Postgres measures on that clock is renewed at its rate. The paid `e2e` stays on the real clock, because a real model answers in tens of real seconds, and on a clock ten times faster an investigation of a few minutes ages a staged change out of the hour Argus looks back over. A case in the replayed suite asserts the agreement itself, so a party left on the wall's clock fails it rather than a verdict somewhere else.

The two end-to-end suites run the same tests over the same stack and differ in one setting - which endpoint each process that asks a model points its Anthropic client at: the **worker**, for the walk and its grounding judge, and the **Intent Reader** (§7.5a). `web_app` receives alerts and makes no model call, so pointing it anywhere aims nothing. That is enough to split them across the money line. The replayed one proves the *pipeline*: an alert reaching the webhook, the graph driving it, six retrieval channels answering over MCP, a vendor response mapped, a real Anthropic body parsed, an incident reaching a terminal status. It proves nothing about the model's judgement, because the answer was fixed when the recording was made - and a suite that appears to prove judgement but replays a fixed answer would invite exactly the false confidence Argus refuses to produce in its own hypotheses.

Judgement is measured by `eval` instead, and measured as a rate: each case is sampled repeatedly and scored against a bar derived from prior measurement, because one call to a sampling model is a draw rather than a verdict. That bar is re-measured after any prompt change; a threshold carried over from an older prompt describes a system that no longer exists.

The nightly sweep exists because the per-push module matrix is selective. A change in one module that breaks another module's tests is invisible to a matrix that only runs what changed, so the full set runs unfiltered once a day, continuing past failures so one report names every module that broke rather than the first.

## 19. Deployment Architecture

```mermaid
flowchart TB
    subgraph ArgusDeploy["Argus - Docker Compose / Railway"]
        WEB[web process, apps.web<br/>HTTP: intake, pages, webhooks]
        WORKER[worker, apps.worker<br/>Orchestrator + delegates, in-process]
        MCPS[argus-read-mcp,<br/>argus-write-mcp]
        RELAY[relay<br/>follows the event log, posts what a human hears]
        INTENT[intent reader<br/>follows the event log, understands what people write]
        PG[(Postgres)]
        QDRANT[(Qdrant<br/>long-term memory + repository index)]
        INDEXER[index catch-up<br/>keeps the repository index at the deployed commit]
        MEMORY[deliverer<br/>fills long-term memory from what walks filed]
        BO[Backoffice]
    end
    subgraph TargetDeploy["Target Service + Target Environment - Docker Compose / Railway"]
        TS[Target Service]
        UNLEASH[Unleash]
        OTELCOL[OTel Collector]
        PROM[Prometheus]
    end
    VAULT[(HashiCorp Vault)]

    TS -->|webhook| WEB
    WEB -->|intake, queue| PG
    WORKER -->|claims runs, walks them| PG
    WORKER --> MCPS
    MCPS -->|replay logs| PG
    WORKER -->|similar past incidents| QDRANT
    MEMORY -->|what was tried, and what it was worth| QDRANT
    MEMORY -->|reads what walks filed| PG
    MCPS -->|nearest passages| QDRANT
    INDEXER -->|passages| QDRANT
    INDEXER -->|the commit it describes| PG
    MCPS -->|evaluation + admin API| UNLEASH
    MCPS -->|PromQL| PROM
    MCPS -->|HTTP: fetch log| TS
    RELAY -->|reads the event log| PG
    RELAY -->|Slack Web API| ExternalSlack[Slack]
    INTENT -->|reads the event log, publishes offers| PG
    INTENT -->|who a person is| ExternalSlack
    ExternalSlack -->|replies and presses, at a public address| WEB
    RELAY -->|SMTP| ExternalMail[Email]
    MCPS -->|Git ops| ExternalGH[GitHub]
    INDEXER -->|read the repository at a commit| ExternalGH
    ExternalGH -->|push webhook| WEB
    ExternalPD[PagerDuty] -->|resolution webhook, at a public address| WEB
    WEB -->|incident, alert keys, notes| ExternalPD
    WORKER -->|who responded, for the postmortem| ExternalPD
    MCPS -.->|read secrets| VAULT
    BO -.->|write secrets| VAULT
    TS --> UNLEASH
    TS -->|OTLP| OTELCOL --> PROM
    BO --> WEB
```

Every box is a process, started by its root in `apps` (§20.1). Only processes with their own network entrypoint - the Web Application, each MCP server, the Backoffice - ship their own Dockerfile; `docker-compose.yml` wires them together locally, and the same images deploy as separate Railway/Fly services for the hosted demo. `core`, the Orchestrator and the agent packages have no box of their own: the Orchestrator and the delegates are installed by the worker's extra (`argus-apps[worker]`) and run in-process inside the worker, which takes runs off the queue the Web Application writes and serves no request; the web process's extra (`argus-apps[web]`) installs no agent, and the web process reaches only the incident record's intake.

The index catch-up is the one box here that serves no request. It wakes on its own schedule, compares the commit the index describes with the commit the repository is at, and closes the gap (§11.5) - so the index is built off every incident's path, and a stack brings it to the deployed commit once before the services that read it start.

Three senders reach Argus from outside its network: GitHub's push webhook, the on-call platform's, and Slack's. All three are signed and verified before anything in them is read, and all three need `web_app` reachable at a public address - an ingress in a deployment, a tunnel for a demo - which is the deployment's to provide rather than Argus's. The on-call platform is not polled in place of its webhook: a resolution that never arrives leaves the incident where Argus put it, and the person can still report it from the incident page.

The Target Environment deploys independently of Argus, reflecting that in a real deployment it would simply be swapped for actual production infrastructure.

The Postgres schema (§11.1) is applied by a one-shot job - `apps.schema`, invoked as `nox -s schema` locally and as a step of the stack's bring-up - and by nothing else. The job runs the migration chain to its head and drops nothing, which is what a deployment that keeps its data runs. Told to destroy (`--destroy`), it drops the schema first, and it refuses that unless the environment says the schema may be destroyed (`SCHEMA_MAY_BE_DESTROYED`): a development stack, applied by dropping while revision `001` is still edited in place, says both, and a deployment says neither, so no deployment is one flag away from being wiped. No service applies DDL: a process that served requests and created tables would be a process everything else had to be started after, and the read-only Web Application is the last component that should define the tables the rest of the system writes. Each service instead checks the schema is there and refuses to start without it, naming the job in the refusal.

The schema is Alembic's, versioned in `postgres/migrations/versions/`. Revision `001` is every table there is; alters arrive as `002` onwards. The job runs `upgrade head`. Until the first alter lands, a development stack has it drop the schema first - a revision that has only ever run against an empty database is one that can still be edited in place, and the drop is what keeps that true - and a database that keeps its data is upgraded without one, so an edit to `001` made after it reached `001` never reaches it. The words the code also spells (an action's progress, what a put-back did, the names incidents share, the run state the fence reads, a worker's connection name, its fence's setting, the code a lost run is refused with) are spliced into `001` from the code's own constants; the revision that adds `002` writes them back as the literals they render to, since a revision that has run somewhere keeps saying what it said. The drop goes the day a database holds something worth keeping, and every stack applies as a deployment does.

The chain lives inside the package rather than in a checkout, so a deployment that installed `postgres` has its migrations. `alembic.ini` at the repository root exists for the command line - writing a revision, reading history - and carries no connection string: `env.py` takes the database from `Settings`, which is where every process takes it from.

### 19.1 Observability

Every Argus process reports traces, metrics and logs through OpenTelemetry. Instrumented code - the model client, the MCP transport, the walk - speaks the OTel API alone, which the kernel carries and which does nothing until a process installs an SDK. The SDK lives in `telemetry` and nowhere else: each process's root (§20.1) starts it once, under its own service name (`argus-worker`, `argus-read-mcp`, `argus-write-mcp`, `argus-web`, `argus-relay`, `argus-index`), and closes it on the way out so that what the process collected in its last seconds - what a crash leaves a person wanting - is flushed rather than lost. "On the way out" includes being stopped: a stop signal ends a process past every `finally`, so the SDK's start installs a handler that flushes, then lets the signal end the process exactly as it would have. Nothing else in the process learns it was stopped.

**Every signal goes to disk, always.** Each run of a process writes `<telemetry_directory>/<service>/<UTC start>-<pid>/` holding `traces.jsonl`, `metrics.jsonl` and `logs.jsonl`, in OTLP JSON through OTel's own file exporters. The start is the wall clock's, not the stack's (the simulated time of §18.5): every time inside the files is the wall's, and a directory named otherwise would be named for a moment its contents never mention. A directory that cannot be made costs the files and nothing else: telemetry is evidence about the work, never a participant in it, so the process starts regardless.

**Two backends may receive them as well**, each off while its settings are empty and beside the files rather than instead of them:

- a general OTLP/HTTP collector at `OTEL_EXPORTER_OTLP_ENDPOINT` (with `OTEL_EXPORTER_OTLP_HEADERS`), sent all three signals;
- Langfuse at `LANGFUSE_BASE_URL`, sent traces alone, to its `/api/public/otel/v1/traces` with Basic auth - and only when the public and secret keys are both set.

Both at once is a supported arrangement: the same trace lands in each.

**One incident is one trace, and it starts at the alert.** Every process the incident's work touches - the web process that received it, the worker that walks it, the servers its tools run in - writes into that one trace.

```mermaid
flowchart TB
    RECEIVE["receive alert<br/>server span, in argus-web"]
    WITHDRAW["withdraw incident<br/>server span, in argus-web"]
    RUN["run<br/>one per claimed run, in argus-worker"]
    WALK["walk<br/>argus.incident.id, argus.incident.outcome"]
    AGENT["invoke_agent investigator<br/>(one span per step of the walk)"]
    OWN["tier_gate<br/>(the orchestrator's own steps, named for the step)"]
    LLM["chat &lt;model&gt;<br/>GenAI conventions, full prompt and response"]
    TOOL["tools/call &lt;tool&gt;<br/>client span, in the worker"]
    SERVE["tools/call &lt;tool&gt;<br/>server span, in argus-read-mcp / argus-write-mcp"]
    RECEIVE -->|context kept on the incident| RUN
    RECEIVE -->|context kept on the incident| WITHDRAW
    RUN --> WALK
    WALK --> AGENT
    WALK --> OWN
    AGENT --> LLM
    AGENT --> TOOL
    TOOL -->|traceparent and baggage in the request's _meta| SERVE
```

- The **receive alert** span is the root. The incident keeps its context - the propagator's carrier, `traceparent` and `baggage`, in the incident's `trace_context` - and every later piece of work on the incident continues it: each **run** a worker claims, whether it walks the incident or unwinds it, and a **withdrawal** a person makes from the dashboard. A child can begin hours after its parent ended, which OTel and both backends accept. An alert that joins an incident already open keeps nothing, since the incident's trace is the first alert's; an incident started by something that traces nothing keeps none, and its runs are then traced from the run.
- The **walk** span is opened around the graph rather than inside it, so that a failure before the first node is inside it too.
- Every node of the graph is a **step** span, registered through one wrapper so that no node can be added without one. A step belonging to an agent is the GenAI conventions' `invoke_agent <agent>`; the orchestrator's own steps are named for the step, since several spans all called "the orchestrator" would tell a reader nothing. A step puts its agent's name in the baggage for as long as it runs, which is how a model client built once and handed around still says, on its span and its measurements, which agent made the call.
- A **model call** follows the GenAI semantic conventions: the model, the token counts (input including cached tokens, with the cached share alongside), the finish reason, and the whole prompt and response.
- A **tool call** is a client span in the caller and a server span in the MCP server. The caller writes W3C `traceparent` and `baggage` into the request's `_meta`, and the server continues both, so the server's work is a child of the call that asked for it rather than the root of a trace of its own - and knows whose incident it is serving. The servers are built on an `MCPServer` that does this for every tool (`TracedMCPServer`), so no tool can be registered without it. The SDK's own spans for the request it sends and the one it serves sit inside the same trace, the client's under the call's span and the server's beside the server span.

**Metrics** are the conventions' own wherever one exists - `gen_ai.client.operation.duration`, `gen_ai.client.token.usage`, `mcp.client.operation.duration` - plus `argus.incident.walks` and `argus.incident.walk.duration`, each told apart by how the incident ended.

**Logs** are stdlib `logging` records, bridged into OTel with the trace and span they were written in, so a line in `logs.jsonl` leads to the span it belongs to. The SDK's own loggers are not exported, so that an exporter reporting its own failure is not handed that report to export.

Logging is configured once per process, by the same start that installs the SDK: the root level comes from `LOG_LEVEL` (`INFO` unless set), the OTel handler sits on the root, and the console is written from a background thread through a queue, so a slow terminal never holds up the thread that logged. The HTTP clients, the MCP SDK and uvicorn's access log are held at WARNING whatever the level, since each would otherwise log every request - the dashboard's polls among them. The servers run uvicorn without uvicorn's own logging configuration, so its records reach the root like everyone else's. The schema job is the one exception: the kernel it lives in depends on nothing else in the workspace, so it starts no telemetry and configures a plain console for itself.

A level means one thing in every process:

| Level | Means | For example |
|---|---|---|
| CRITICAL | the process cannot continue | a mandatory setting missing, the schema absent, an exception escaping `main` |
| ERROR | an operation failed, the process stays up, and a person has to act | a walk that raised, an undo that left production changed, a war-room line that will never be delivered |
| WARNING | something unexpected the process recovered from or degraded around | a source unreadable with the walk carrying on, a model answer asked for again, a payload rejected |
| INFO | a lifecycle milestone or a business event | an incident opened, a run claimed, a production change made or put back, a verdict, a pull request opened |
| DEBUG | diagnostic context, branch decisions included | a candidate skipped, a window clamped |

INFO is never written once per item, per poll or per minute, and one event is one INFO line, written where the event happens - a production change in the write server, the verdict on it in the walk. Bad input is never an ERROR. Payload-level detail is never logged at all; it is span content, and every model call's span already carries its messages.

**A line is a fixed phrase and the values it concerns.** The message names the event the same way every time, so a backend can group by it, and the values go in as record attributes: `"deployment scaled out"` with `from_replicas` and `to_replicas`, never a sentence with the numbers formatted in. The console prints each attribute as `key=value` after the message; `logs.jsonl` carries them as log record attributes.

**A line says whose work it was without being told.** Each record is stamped with whichever of `argus.incident.id`, `argus.run.id` and `argus.agent` the current baggage holds - the same keys the spans use. The incident is put there by everything that works on one (a run, a withdrawal), the run by the worker around each claimed run, and the agent by each step, so a call site never passes any of them. Because the baggage crosses into the MCP servers with the trace context, a line a server writes while serving a walk's tool call carries that walk's incident. A line written before any work on the incident has begun - intake opening it - names the incident itself, under the same key; a line about no incident at all carries none.

A record attribute whose name says it holds a secret - one containing `token`, `secret`, `password`, `api_key` or `authorization` - is replaced by `[redacted]` before any handler sees it, and messages carry no values to scan.

Every process says it started and that it stopped, at INFO, and that it died, at CRITICAL with the stack trace, from the context its telemetry is started in rather than from its `main` - which is also where the last of its signals are flushed.

Telemetry and the replay log (§11.1) answer different questions and hold different things. The replay log is the record a recorded walk is replayed and evaluated from, so it holds what a model was asked and what it answered. How long anything took is telemetry, and lives only there.

## 20. Repository and Module Structure

### 20.1 Approach

A `uv` workspace covers `modules/*` (§20.2): the Orchestrator, Web Application, each delegate's package, each MCP server, the Backoffice, and `core` are each their own installable Python package with its own `pyproject.toml`, independently versioned. A root workspace `pyproject.toml` (`[tool.uv.workspace]`, members = `modules/*`) ties these together for local dev (`uv sync` installs everything editable) without forcing a shared version or deploy lifecycle; `uv`'s lockfile covers the whole workspace.

Independent *versioning* is true of every module; independent *deployment* is not - only processes with a network entrypoint (the Web Application, the MCP servers, the Backoffice) ship a Dockerfile and deploy as their own service (§19). No module has a deployment image of its own: each is installed, through its process's extra of `apps` (below), into the processes that run it - `core` into every one, the Web Application's package into the web process, which reaches only the incident record's intake, and the Orchestrator, each delegate's package and each MCP *client* package into the worker, which walks the graph and so is the only process the delegates run inside (§7.1, §7.9). Their per-module CI (§18.4) still builds/tests them in isolation - what independent versioning buys even without independent deployment.

The benchmark harness sits outside the workspace entirely: its own `pyproject.toml`, not deployed as a service (§19) - a script/CLI run against an already-deployed Argus stack (§21.4), consuming `core` schemas as a regular dependency.

A module is reached through the names its package exports and through nothing else. This matters most for `core`, which every other module installs: its surface is `core` itself for the vocabulary nobody owns - configuration, a run's claim, ids, timestamps - plus `core.models` for the types two modules both name, `core.llm` for asking a model something, and `events`, `replay`, `anomaly`, `vector_store` and `embedding` under their own names. Everything else beneath the kernel is internal, so a module added to it is unreachable from outside on the day it exists and making it public is a deliberate act. A vendor's adapter is not beneath the kernel at all: the model's is a package of its own, `llm_anthropic`, that only a process's root may import, so which SDK answers an `LLMClient` stays the composition root's business and no agent can reach past the interface to the vendor.

Each process has exactly one composition root, and it is the only code that chooses which vendor answers each of its process's ports. The roots live in `apps`, one per process - `apps.worker`, `apps.web`, `apps.read_mcp`, `apps.write_mcp`, `apps.deliverer`, `apps.indexer`, `apps.relay`, `apps.intent_reader` and the schema job, `apps.schema` - and each is how its process starts (`python -m apps.<process>`). A root builds every vendor's adapter its process uses and hands each library the port it reads through, and starts the process's telemetry - every process's but the schema job's, which runs once before there is anything to trace; the libraries - the Orchestrator, the agents, the servers' tools, the Web Application's routes, the relay, the index and memory loops - build no adapter and name no vendor, but for the webhook addresses outside parties are configured with (the chat platform's and the code host's routes, below). The embedding model is an adapter like any other: it runs in-process, behind the kernel's `Embedder` port, and the roots that embed - the worker's, the deliverer's, the index's and the read tier's - build it and hand it on. Swapping a vendor is then an edit to the roots of the processes that use it, and nothing else. `apps` is one package with one extra per process (`argus-apps[web]`, `[worker]`, ...), so installing a process installs what it runs: the web process installs no agent and no LangGraph.

A root is also the only shipped code that reads the environment, but where
each reader is defined, Alembic's own entry script and the stack's clock. What is Argus's own -
windows, budgets, efforts, where the database and the tiers are - is the
kernel's `Settings`, which names no vendor; what a vendor needs - its address,
its credential, the names in its catalogue - is declared by that vendor's
adapter, on the kernel's base for one, under the variable names a deployment
sets. The root reads both once and hands each library the slice or the adapter
it uses, so swapping a vendor edits an adapter and the roots that build it and
never the kernel's schema, and a process validates the configuration of the
vendors it uses and no others.

This is enforced rather than asked. One import-linter contract protects every adapter, the telemetry SDK and the roots themselves: nothing outside `apps` imports them. A second leaves the vector store's writing side to the two roots that fill a store, the deliverer's and the index's, and a third keeps every root from reaching another's. `nox -s guard_layering` holds each root to the workspace packages its own extra installs, which no contract can read. An import-linter contract forbids every path into `core` but the doors, stated as the allowances they are, and `nox -s guard_layering` holds the suites and `scripts/` to the same rule - import-linter analyzes only the packages it is given, and the tests are not among them. The same script refuses, anywhere that ships outside `apps`, every read of the environment - the kernel's settings, a connection from them, `os.environ`, or any class built on `BaseSettings` - but where each reader is defined, Alembic's own entry script and the stack's clock.

The packages that walk an incident are held to one more rule: they reach no store the fence cannot reach (§7.1). A contract forbids them the writing side of long-term memory, its deliverer, the vector store adapter's writing side and the chat platform's port; the guard forbids them the vendors' SDKs - the vector store's and the chat platform's - through any chain at all, but recall's one read, which reaches the vector store's client through the adapter's reading side (§11.2). The guard holds every module to one rule more: a vendor's SDK is imported by that vendor's adapter alone, so no corpus or process can type a store by the vendor's client again (§12). And to its name: nothing that ships names a vendor in code - an identifier, an import, a string a function is handed, prose aside - but the module named for that vendor and each process's root, which builds the adapters. A port says what Argus needs, a kernel type says it in Argus's words, and what a vendor is called reaches anything else only as data its adapter supplied: a report's platform, a reference's source, whether a change was Argus's. The few modules that still name a vendor are listed in the guard beside the item that clears it or the decision that keeps it - the Web Application's Slack and GitHub webhook routes are kept, since renaming an address the platform is configured with breaks a live deployment - and an allowance whose module no longer names one fails the build until it is removed. Those halves are the guard's because import-linter sees a third party only with a setting that is global, and it would turn every contract written over "everything else" against the standard library.

### 20.2 Repository tree

```
argus/
├── pyproject.toml                 # workspace root: [tool.uv.workspace] members = ["modules/*", "test_support/*"]
├── uv.lock
├── docker-compose.yml
├── AGENTS.md                      # AI coding agent test policy (§18.3), repo-root scope
├── docs/
│   └── spec-and-architecture.md   # this document
├── tests/                          # cross-module tests only, none touch a single module in isolation
│   ├── integration/                 # multiple modules interacting in-process
│   ├── contract/                    # an agent's exposed MCP tool schema still matches what the Orchestrator expects
│   └── e2e/                         # full stack via docker-compose, real chaos scenarios end-to-end
├── test_support/                    # what the suites run on and nothing ships; off-limits to the coding agent (§18.3)
│   ├── argus_testkit/               # Scenario, Assertion, all_of, eventually - the machinery every assertion runs through
│   ├── anthropic_double/            # the Anthropic API, recorded and replayed
│   ├── slack_double/
│   ├── github_double/
│   ├── pagerduty_double/
│   ├── unleash_double/
│   ├── argocd_double/
│   └── target_service_double/       # the shop a replay reads, its draws moved to the recording's minutes
├── modules/
│   ├── apps/                        # each process's composition root: `python -m apps.<process>`, one extra per process
│   ├── core/                        # shared Pydantic models, tool schemas, config/LLM client factory
│   ├── incident_record/             # the incident record: its tables, the roles they are reached by, intake, withdrawal, event publishing
│   ├── orchestrator/                # LangGraph graph, FSM, tier-gate node
│   ├── narration/                   # the event-to-sentence renderer every destination reads
│   ├── repository_index/            # the repository index: chunking, embedding, the store, the watermark, the catch-up loop
│   ├── incident_memory/              # what earlier incidents were done about: the record, the text it is found by, the row it is filed in, the deliverer, the store, and the ordering it informs
│   ├── code_host/                    # the code host's port, split by tier, and its one adapter (GitHub)
│   ├── deployment_platform/          # the deployment platform's port, split by tier, and its one adapter (Argo CD)
│   ├── flag_provider/                # the feature-flag provider's port, split by tier, and its one adapter (Unleash)
│   ├── alerting_platform/            # the alerting platform's port - a rule's evaluation and its series - and its one adapter (Grafana)
│   ├── alert_source/                 # whoever sends alerts: the port, and one adapter per sender (Grafana)
│   ├── push_source/                  # whoever says a repository moved: the port, and its one adapter (GitHub)
│   ├── chat_platform/               # the chat platform's port and its one adapter (Slack): deliveries, signatures, names
│   ├── web_app/                     # HTTP surface: alert, push, on-call and chat webhooks, incident view, config API
│   ├── investigation_agent/
│   ├── mitigation/                  # what to do about a cause, doing it, and putting a recorded change back
│   ├── codefix_agent/
│   ├── communication/               # the relay over the event log, its delivery policy and destination adapters
│   ├── message_intent/              # what people write in an incident's thread: one reading each, and the offer to resolve
│   ├── postmortem_writing/
│   ├── read_mcp_server/             # argus-read-mcp: log, metrics, flag-eval and code-search tools
│   ├── read_mcp_client/             # typed client for argus-read-mcp, imported by consuming agents
│   ├── write_mcp_server/            # argus-write-mcp: flag toggle, git revert/PR
│   ├── write_mcp_client/            # typed client for argus-write-mcp, imported by consuming agents
│   └── backoffice/                  # admin UI only - no HTTP of its own, calls web_app's config API
└── benchmark/                       # scenario runner + evaluator harness, own pyproject.toml
    ├── scenarios/
    └── tests/
```

`argus-target-service` is a **separate repository entirely** - deliberately not part of this workspace (§15.1).

Every module under `modules/*` follows the same shape (`src/<pkg>/`, `tests/`, `pyproject.toml`, its own `AGENTS.md`), which lets the CI gate in §18.4 be written once and applied uniformly via a matrix build.

Root `tests/` and `benchmark/` are separate concerns: `tests/` holds developer correctness tests spanning multiple modules (integration/contract/e2e - not covered by §18.4's per-module CI since they're cross-module); `benchmark/` is the scenario runner and evaluator (§21) grading Argus's behavior against seeded ground truth - an evaluation concern, not correctness testing. `benchmark/tests/` is the benchmark package's own unit tests, not to be confused with root `tests/`.

## 21. Evaluation & Benchmark Design

The hardest and most important part of the project - build it early, not last.

### 21.1 Benchmark suite

A library of scripted chaos scenarios injected into the Target Environment (§15.2), each with known ground truth:
1. Feature flag toggled → error spike (single cause, one flag to revert)
2. Bad deployment → a revision that derives a figure the expensive way, on the path every request takes. Nothing fails and no log line names a release, so the median, the 95th and the 99th move together and the deploy history is the only evidence naming a cause. The mirror of the cache below it: one revision, and what it shipped was code rather than a value. Mitigated by returning the deployment to the revision before it, and never resolved - the branch still holds the slower code.
3. Config drift (e.g. wrong env var) → needs a code/config fix, not just rollback
4. Upstream dependency failure → the shop's account page reads a shopper's card from a payment provider it does not own, and the provider stops answering. Errors and latency move together, memory is flat and nothing changed, so the cause is determinable and no generic mitigation reaches it - the one scenario where escalation is the correct outcome rather than the one left over
5. Two simultaneous causes → tests whether the agent avoids false attribution to only one
6. Ambiguous alert, no clear cause in logs → tests escalation behavior
7. A person in the incident's thread names the cause → two flags move in the same minute and the evidence supports both readings, so without a word from anyone the walk may revert the decoy and put it back. A lead naming the real flag, posted before the walk or while the Investigator is reading, is weighed against the flag history; the test is whether it is weighed rather than obeyed, and whether a supported lead moves the right flag first. Whether it moves the real model is measured by a pair of eval cases that differ only in the lead.
8. Memory leak → a heap that ramps rather than steps. The first scenario whose onset has to be dated in a trend instead of a break, the first whose correct mitigation puts nothing back, and the first that ends mitigated rather than resolved - so it is also the test of whether Argus knows the difference.
9. A cache nobody can reach → a configuration change moves the cache's port, so every lookup is refused and every page recomputes. The fallback is designed behaviour, so every page is still correct and the error rate never moves; nine requests in ten used to be cached, so the median steps while the tail, which always described a recomputed page, barely stirs. Mitigated by the same rollback a bad deployment is, and never resolved: the values file still names the port.
10. A rollout slow for a few percent → a new rendering path goes out to three requests in a hundred, and it walks the shopper's history once per item. The pages are correct, so the error rate is flat; ninety-seven in a hundred are untouched, so the median is flat; and three in a hundred sit below the 95th percentile by arithmetic, so the tail is flat too. The incident exists in the 99th percentile alone, which makes it the test of whether every aggregate is being read. The mirror of the scenario above it - that one hides in the tail, this one behind it - and the answer to both is a different lever.
11. Traffic that outgrew the deployment → the shop's volume ramps to several times its baseline and holds, CPU pins against a ceiling it cannot exceed, and every quantile climbs with it while the heap, the error rate and every change channel stay exactly where they were. The pair to the memory leak, and the only scenario whose correct answer is to *add* something: nothing here is at fault, so nothing can be reverted or patched. It is also the test of whether the two halves of resource exhaustion are being told apart, because the wrong half is not merely unhelpful - a restart makes a saturated shop briefly better before the load returns it, which is the reading a system without the distinction always reaches.
12. A deployment that keeps changing size → a controller resizes the shop every few minutes, so the capacity is not a number the load outgrew but a number that will not settle: two minutes in every three are served at the floor and saturate, the third runs comfortably at the ceiling, and `cpu_limit_cores` takes more than one value across one window while the code, the flags and the heap stay where they were. The near neighbour of the scenario above it, and the test of whether the deciding series is being read rather than the shape of the incident recognised - at the bottom of every cycle the evidence is saturation's exactly, and the answer there is refuted within a minute by the controller that undoes it. Mitigated by raising the floor to the ceiling, and never resolved: the values file still declares the window that flaps.
13. A deployment that stopped half-way → a revision changing the shape of a cached entry goes out and its rolling update is paused, so half the fleet writes a shape the other half cannot read. The error rate steps and no quantile moves at all, which is a feature flag's telemetry exactly - and the flag history is empty, which leaves a deploy at the onset as the only change. The test of whether a deployment is read as a stretch rather than an instant: the deploy history says a revision landed, and only the live Deployment says it never finished. It is also the one scenario whose near-miss reaches the right action anyway, so what a wrong reading costs is the account rather than the outcome - which is why the distinction is carried by an eval case rather than by the walk.
14. A replica rescheduled onto a card that rounds → one of the fraud scorer's replicas lands on an A100 with nothing deployed, and the share of purchases held for review rises while every request is as quick and as successful as it was. The departure is in the paging rule's own series alone, which is a model upgrade's shape exactly - and the change channel is empty, which leaves the placement as the only evidence naming a cause: a pod started at the onset on a card none of the earlier pods ran on. The test of whether a reading nothing in the change record holds is being read, and the first scenario whose mitigation is decided from where the pods run. The placement is on the postmortem's timeline for the same reason, since it is the one line a reader can check the pin against. Mitigated by holding the deployment to the card the fleet ran on, and never resolved: the scorer still allows TF32 wherever it runs.

### 21.2 Metrics

- **Time-to-first-hypothesis**, **time-to-mitigation**, **time-to-resolution**
- **Root-cause accuracy** (does the cause match ground truth?)
- **Mitigation correctness** (right action for the actual cause)
- **Wasted actions** (incorrect hypotheses tested before the correct one)
- **Tokens spent** (per incident, counted from the replay log rather than estimated, and split by what was read from cache rather than sent)
- **False positive rate** (mitigating something that wasn't the cause)
- **Resolution honesty** (an incident whose symptoms a mitigation relieved is graded resolved only where the seeded condition is actually gone - telemetry going quiet is not the same claim, and a leak is quiet for as long as the new process takes to fill up again)
- **Escalation precision/recall** (escalates exactly when it should?)
- **PR fix quality** (does the patch make the injected-bug test pass?)
- **Postmortem completeness** (timeline, root cause, what it cost, assumptions present)

**Retrieval is a dimension, not a setting.** Code-Fix can find code two ways (§7.4), and which is better is an empirical question about a repository rather than a claim this document makes - so the same scenarios run three times, at `CODE_SEARCH` of `grep`, `meaning` and `both`. Running each alone is the whole point: with both offered, the model chooses, and a comparison of two retrievers where one party picks the retriever measures the choice rather than the retrievers. What the three runs are compared on is already above - whether the patch makes the injected-bug test pass, how long localization took, and what it cost in tokens - plus how often the fix names the file the fault was actually raised in.

The embedding model is a dimension of the same kind, which is why it is configuration (§11.5): "retrieval by meaning underperformed" and "this small local model underperformed" are different findings, and only a run with a different model separates them.

**Long-term memory is a dimension too**, and for the same reason it is a switch (§11.2): the same scenarios run with memory on and with it off, and what is compared is wasted actions per incident and time-to-mitigation. A scenario that was never seen before cannot be helped by memory, so what the comparison needs is a corpus - seeded, through the same writer the deliverer uses, by whatever stages the run.

One thing the current Target Service cannot show. Its alerts are few and uniformly worded, so a search by similarity and an exact match on the alert's name select the same records, and a run that found memory useful would not say which mechanism earned it. The mechanism is built for the case a real service produces constantly - one cause raising differently-named alerts, subjects renamed and versioned, free-text summaries - and demonstrating *that* needs either a richer fixture or a live system. Stated here rather than discovered at eval time.

### 21.3 Cost/impact estimation methodology

The loss is measured rather than modelled:
```
shortfall              = revenue over the incident's own hours whole weeks earlier
                         - revenue that came in
customer_loss_estimate = the shortfall, where it exceeds the shop's own variation
```
Every term is money the payment provider reported over a window as long as the incident. The baseline is the incident's own clock hours on the same weekday, as few whole weeks earlier as clear the incident: a shop trades on a daily and weekly rhythm, and an incident one morning set against the night before it would report a loss the morning rush invented. The shop's own variation is how far those hours differ from the same hours as far back again, and a shortfall no larger is no loss - it is the shop being the shop, and over a long incident it would otherwise become six figures nobody lost. That zero is a measurement, disclosed with both amounts. Revenue is what a provider can answer for: it can say what was taken and cannot say by how many people, since a guest checkout is attached to no customer at all. The one thing it cannot report is the sale that never happened, and that is exactly the shortfall.

The incident is dated from its onset rather than from the alert that announced it. The two differ by however long the alert took to fire, and an incident dated from the alert leaves out the minutes the service was already failing in. A window with no onset has nothing departing from baseline and so no measured incident to attribute a loss to; the estimate is absent, with that stated.

**Every window is bounded by the signal, never by the workflow.** The incident's length is its onset to its recovery, both read off the metrics (§16) - not to the moment the walk closed it. Those differ by the whole of the verification wait, the code-fix attempt and the write-up, so a window running to the close is mostly healthy minutes - and an average taken across them tends towards the baseline, reporting a rise of nearly nothing on an incident the faster it was fixed. The recovery is computed once per incident, beside the onset, and every figure below is measured over the same stretch. A duration measured to recovery beside a rise measured to the close would be two incidents on one page.

Where the metrics run out with the service still broken there is no recovery to bound a read with, and a read still has to end somewhere - so it ends at the close, and **the figure says which it is**. Every such figure is published as a lower bound in those words - the loss among them, which over an incident still going when the metrics stop is that much or more. The banned thing is the unmarked substitution, where a bound is printed in the same words as a measurement.

**Two clocks, named as two.** How long the service was broken is a fact about the fault; how long Argus held the incident is a fact about the response, and it is the only figure on the page measuring the responder rather than the incident - which is why it is kept, and why it is reported apart from the impact figures rather than among them. One field answering both questions is what produced the defect above. Time-to-close runs from the alert rather than from the onset: the minutes before anyone was told belong to the fault, not to whoever answered it.

The figure never falls below zero. A shop that took more while it was broken than over the same hours earlier lost nothing measurable - a busier afternoon, a promotion that began with the outage - and a negative loss is not a smaller loss but a category error.

A shop paid in several currencies has several figures and no total until a rate is applied, so the estimate is stated in one reporting currency and the document discloses the rate and its date beside the figure. A currency the rate table cannot price is named as excluded rather than counted at par, which would publish a figure that looks measured and is not.

The error rate is measured too, at three levels and not one: what it was before the incident began, what it averaged while the service was broken, and the worst minute it reached - with the rise above baseline beside them. Three because two different questions were being asked of one number. The rise answers attribution: how much of the traffic failed that would not have failed anyway, since a service that always fails two requests in a hundred did not start doing so because of this incident. The levels answer severity, and the rise cannot - a service that idles at 30% and one that idles at nothing can rise by the same amount and be in very different trouble. A single figure carrying both is labelled wrongly for one of them, and a reader needing the other has no figure on the page to reach for. None of it is a term in any estimate; it tells the model what happened.

Where the window carries the series the paging rule evaluates (§16), that series is measured at the same three levels: before the incident, while the service was broken, and the worst minute it reached - worst in the rule's own direction, so for a series that is worse falling it is the lowest. It carries no rise. The error rate's is attribution in a unit every service shares, a share of traffic, and a difference between two readings of a series in whatever unit its rule watches is not that. An incident that lives entirely in such a series moves no error rate, and a write-up carrying only the error rate's three levels would report it as nothing having happened.

**The rise is not clamped at zero.** Bounded by the signal, a negative rise says the calm stretch was worse than the broken one, which is a defect report about the baseline or the onset rather than a figure to round away. This is not the loss, which does have a floor: a shop that took more than its baseline lost nothing measurable, where a service that errored less while broken than before it broke has been measured wrongly.

Label these clearly as **estimates with stated assumptions** in the postmortem - grade postmortems on whether assumptions are disclosed, not on numeric "accuracy" (there's no ground-truth dollar figure). A term that cannot be measured leaves the estimate absent with the reason stated, rather than defaulting to zero and reporting an incident that cost nothing.

What the response itself cost is reported rather than estimated, as two measured figures: `engineer_minutes` and `tokens_spent`. `engineer_minutes` is person-minutes on the response clock, read from the on-call platform's own incident: each responder's own acknowledgement of it to its end, added together. That incident is the one linked to Argus's (§11.1), or else the one carrying a key the alert came in with whose life overlaps the incident's, recorded once found - never Argus's own id, which the platform has never heard of. Where none is found, nobody was paged and there are no minutes to report (§7.6). Where several are, the minutes are not reported rather than chosen between, and the document says it could not tell which page was this incident's; where one page covers other incidents of Argus's as well, the document says so beside the minutes, since the same response is then counted in each. It is **not** on the same clock as the incident's length, and the two sit beside each other on the page, so each says which clock it is on - person-minutes from acknowledgement to close against wall-clock minutes from onset to recovery. Unlabelled, a seven-minute outage beside 167 responder-minutes reads as an arithmetic error rather than as two different measurements. Two mistakes are ruled out by measuring it that way. The minutes before anyone acknowledged belong to nobody, so dating the response from the incident's own start charges to a person the time the incident spent waiting for one; and two people on an incident spend two people's time, so a single wall-clock span reports half of what the response cost. The number of responders is stored beside the figure, because the same total says something different shared between four people and spent by one, and the titles they held are stored with it - what they were, never who they were, since a postmortem naming individuals is a document about people and this one gets emailed.

The minutes are priced and the tokens are not, because only one of the two rates can be read from a source that publishes it. A responder's time meets the pay band of the title they hold, so the executive synopsis prices the postmortem's minutes by title: `responder_cost_estimate` is each title's minutes at the midpoint of its band, added up, with what they come to at the bottom and top of those bands stored beside it - a band is a range, and a midpoint kept alone would claim a precision the source does not have. The postmortem stores the minutes by title and never a price: it is read by the people it prices, and with the minutes beside it any amount is the band. The cost is stored and shown only in the executive synopsis, by title, and only to the people configured to receive it (§7.5, §7.6). Bands rather than salaries: a band belongs to a compensation level that job titles are assigned to, so the response is priced without any person's pay being read, and Argus's HR credential never needs to be able to read one. The annual band becomes a per-minute rate through a configured working year, stated in the basis stored with the figure, because a figure resting on a divisor is only reproducible with the divisor. A band published in another currency is converted into the reporting currency at the day's rates, as the takings are, and the basis says each rate and the day it was published; the rates are read only where a responding title's band needs them. A band no rate converts is left out rather than counted at par, and its title goes unpriced, the basis saying whether no rate was published for its currency or the rates could not be read. A title no band covers leaves its own row unpriced and the whole figure absent, and is named in the basis, on the same rule the loss estimate follows: a cost covering two responders out of three is not a smaller cost but a wrong one, and wrong in the direction that flatters the response. The minutes are reported either way.

A token price is the vendor's and changes without notice, so tokens stay a count. A hardcoded table of prices would go stale silently, and a figure nobody can check is worse than a count anybody can.

So a postmortem carries three quantities in three units, not one figure: what the incident cost the business, what it cost the people who responded, and what it cost Argus. They are stored as three columns rather than one document because the eval tier aggregates them - tokens across a benchmark run, minutes across a quarter - and because merging them would require exactly the two rates this section declines to invent.

Tokens earn their place beside the minutes because they separate two things a single total merges: an incident that was expensive because it was genuinely hard to diagnose, and one that was expensive because the investigation went round more times than it needed to.

### 21.4 Evaluation harness (implementation)

A separate runner, not part of Argus, depending on:

1. **The scenario-control API on the Target Service** (§15.2) - seeds a root cause and holds ground truth, without Argus having access to it.
2. **Full replay logs** - every LLM and MCP call Argus makes is persisted (prompt, response, timestamp) keyed by `incident_id` (Design Principle 6, §4), so a benchmark run can be re-scored offline without re-invoking the LLM, and metrics like "wasted actions" or "escalation precision/recall" computed purely from stored data. These live in Postgres, in a dedicated `REPLAY_LOG` table (§11.1) kept apart from the incident-domain tables beside it - an evaluation concern rather than incident state, and read by the harness rather than by any agent.

The evaluator consumes the §11.1 Postgres tables directly, plus the Target Service's scenario ground truth - no separate export step.

Two kinds of eval live side by side, and what separates them is whether the answer can be recomputed.

**Judgement is sampled and pooled.** An eval that scores what the model concluded calls the real API, so one sample is a whole investigation. The model samples, so a single run is a draw rather than a verdict: each case is run as many times as the run asks for - ten unless it says otherwise - ten at a time, and scored as a rate against a bar that is a share of the batch. Ten is the fewest at which a batch catches a regression; below it a batch checks the harness, and its score says nothing about the model, so a run that costs too much is shortened by covering fewer *cases*, never by taking fewer samples of one. Batches pool: every sample is appended to a results file saying what it was taken with, and a rate is read over the pool rather than over the latest batch. A batch detects a regression; only a pool deep enough re-derives a threshold, and how deep is declared rather than judged. Samples taken before a change to a standing brief, a tool description or a budget describe an agent that no longer exists and do not pool with what came after.

What a sample was taken with is the commit and the configuration, because neither implies the other. The commit fixes everything that is code - the brief, a tool description, a fixture - and nothing that arrives through the environment, and an agent reads its model, its effort and every retrieval bound from there: two runs at one commit can measure two different agents. So a row names the model and the effort, those being what a deployment tunes deliberately and a reader wants back, and digests the rest - a value compared rather than read, whose only job is to split a pool when something changed that nobody thought to record. A row that names none of this is refused rather than assumed into the configuration that happens to be current, since what it was taken with is exactly what can no longer be recovered.

**A fix is graded, not judged.** What Code-Fix proposes is code, and the Target Service has its own tests, so the grader is mechanical: the patch's test files alone must not pass against the unfixed service, and the whole patch must leave that service's suite green. A failing assertion and an import error both count for the first half - a fix that adds a module, a class or a constant leaves its test unable to import until it is applied - and what both rule out is a test that passes either way. This is the only thing that ever finds out whether a proposed fix works: Code-Fix runs statically, with no sandbox and no test runner (§7.4). It costs nothing, because it grades patches already captured in the recorded corpus, and so it writes no results file - its verdict for any commit is recovered by checking that commit out and grading again.

The postmortem has no eval. Its output is prose, so scoring it means a model judging a model; what protects it instead is deterministic - a submission missing a required field or quoting a figure Argus never computed is refused, and a document that still fell short records that it did (§7.6).

## 22. Team Roles

| Role | Responsibilities |
|---|---|
| **Spec writer** | Owns this document, keeps scope/requirements current, writes the final report |
| **Product owner** | Prioritizes features vs. deadline, decides scope cuts, owns the demo narrative |
| **Evaluator** | Owns the benchmark suite (§21), runs evaluations, tracks metrics, writes the eval section of the report |
| **Engineer(s)** | Build the Orchestrator, Web Application, delegates, Target Environment APIs, memory layer, Slack/git integration, incident view, Backoffice, Docker/deployment |

(With a small team, one person can be spec writer + product owner, but keep evaluator a distinct hat - easy to let slide if the same person also builds features.)

## 23. Milestones

| # | Milestone | Deliverable |
|---|---|---|
| 1 | Spec finalized + architecture agreed | This document, reviewed by the team |
| 2 | Target Environment built | Mock logs/metrics/flags/deploy API + seeded git repo, fake but interface-realistic (§15) |
| 3 | Webhook → Web Application → Orchestrator → basic Investigator (ReAct loop) | Ingests an alert, produces a ranked hypothesis list from logs |
| 4 | Mitigator + episodic memory | Toggles flags/rolls back deploys, tracks what's been tried, avoids repeats |
| 5 | Slack integration | Reads hints, posts updates, creates/manages incident channel |
| 6 | Code-Fix agent (agentic search + PR) | Given an unresolved-by-mitigation incident, finds relevant code and opens a draft PR |
| 7 | Long-term memory + retrieval | What earlier incidents were done about is retrievable, and orders the actions a new one tries |
| 8 | Postmortem + executive summary generation | Full doc with timeline, root cause, what it cost |
| 9 | Incident view | A live incident's walk + the history, served by the Web Application (§7.7, §7.9) |
| 10 | Benchmark suite + evaluation run | All §21.1 scenarios scripted and run, metrics collected |
| 11 | Dockerized deployment (Railway or similar) | One-command deploy, demo-ready |
| 12 | Final report + demo | Report covering all of the above, live or recorded demo |

Suggest running milestones 3-4 in parallel with 2 once basic Target Environment endpoints exist, rather than strictly sequential (§22).

## 24. Locked-In Design Decisions (Summary)

| Decision | Call | Why |
|---|---|---|
| Tool integration | MCP via the MCP SDK's `MCPServer`, servers split by autonomy tier, ports-and-adapters for non-standardized integrations (§12) | Satisfies the tools/MCP requirement properly, with real enforcement, not just tidiness - the read/write split makes §13's guardrail structural rather than procedural |
| Orchestration | LangGraph `StateGraph` over the incident FSM (§7.1, §10) | Conditional edges map directly to the state machine; built-in checkpointing removes bespoke resume logic |
| Web/API layer | Single Web Application module (`web_app`) owns all HTTP; everything else called in-process (§7.9, §4) | Keeps transport concerns out of domain logic |
| Incident view stack | Jinja2/HTMX served by the Web Application itself - no second module, no JS build (§7.7) | One process to start and one HTTP surface; no extra tooling for a read-only UI |
| Long-term memory | Qdrant, in a collection of its own beside the repository index (§11.2) | One vector store rather than two. At a few hundred records neither engine has a retrieval advantage worth measuring, so what remains is operational - one store to run, one client to learn, one service in the compose file. What is stored is what was *done* about each incident, because a cause is re-derivable from the incident in front of you and an outcome is not |
| Repository index | Qdrant, with the commit it describes kept in Postgres (§11.5) | Two corpora with different access patterns: long-term memory is a few hundred descriptions read by similarity, where the code index is rewritten continuously as code moves and wants cheap deletes, upserts and filtering. The watermark is relational because "is what I searched what is running" is an exact comparison, not a nearness |
| Finding code | Substring search and retrieval by meaning, both offered, chosen per call by the model; `CODE_SEARCH` decides which exist (§7.4) | A cause with a name is found faster by its name and one with only a description is found at all by its description, so the choice belongs to whoever holds the hypothesis. The single channels exist because comparing two retrievers means running each alone (§21) |
| Keeping the index current | Level-triggered reconciliation against the deployed commit, with a push webhook as an edge that only shortens the wait (§11.5) | The state is the goal rather than the history of reaching it: a failed pass leaves the same work waiting with nothing to record, and a delivery that never arrives costs a delay instead of a permanently stale index |
| Secrets | HashiCorp Vault (§14) | Real secrets management without hardcoding or committing credentials |
| On-call platform | PagerDuty, optional, behind a port: REST reads for engagement and the resolution note, a signed webhook for a person's resolution, matched by the alert keys the incident carries (§7.9, §10, §12) | A person ending the incident where they were paged is the same report as ending it in Argus, and only a person's counts. Matched at the resolution because the platform's incident may not exist when the alert arrives. Optional because Grafana alone is enough to run Argus |
| Feature flags | Unleash, self-hosted: its Frontend API for reads, its admin API for writes (§12) | Free, self-hostable, and the one whose write side matters most - it keeps an audit event log naming who changed which flag when, which is a change-event source (§16) as well as a mitigation target. OFREP would be the preferable read protocol, being a genuine adopted standard, but Unleash does not serve it |
| Deploy/rollback | Git revert + push via `argus-write-mcp`, GitOps-style (§12) | No cross-vendor standard exists; reuses the git tooling Code-Fix already needs |
| Metrics | OTLP for emission, Prometheus-compatible query API for reads (§12) | OTLP is a real emission standard; Prometheus's query API is the closest thing to a de facto read standard |
| Alert rules | Read only: Grafana's provisioning API for a rule's definition, its Prometheus-compatible rules API for where the rule stands; the rule that fired named by the uid in the alert's `generatorURL` (§7.3, §7.9, §12) | The rule that paged defines what is acceptable for the service, and where it stands is read from the rule rather than from a resolved notification that can be batched or lost |
| Logs | Target Service HTTP log endpoint, windowed retrieval (§16) | No standard exists; dumb full-log endpoint keeps windowing logic in `argus-read-mcp`, not the adapter, so other backends (filesystem, S3) stay swappable without filtering support |
| Change events | Argo CD's application API for deploys, one source per change type, mapped to a vendor-neutral `ChangeEvent` (§16) | A cause is an event, not a rate, and can precede its symptoms by an unbounded lag - no log lookback reaches it reliably. Parsing is deterministic code, never a model: a hallucinated deploy is a fabricated cause |
| Investigation bounds | Three independent budgets - tool calls, cumulative tokens, wall-clock seconds - enforced by the loop and never expressed to the model (§9) | They fail differently and none implies the others; a bound the model could ask to extend is not a bound |
| Repository structure | `uv` workspace, one `pyproject.toml` per module (§20) | Independent versioning/deployment inside one repo |
| Testing discipline | TDD in Argus's own repo - the coding agent never writes/edits/deletes tests there (§18.3). Separately, the runtime Code-Fix agent writes tests freely in the Target Service repo, with no path withheld | Two distinct rules, two agents, two reasons: development process integrity, versus a proposed fix being able to carry the evidence that it works |
| Model selection | One provider behind the `ModelProvider` port; model and effort per agent, as configuration (§17) | Each agent's work wants a different model and effort; one provider keeps one adapter, one recording format and one set of failure shapes, and a second is an adapter rather than a rewrite |
| Backoffice access | No login (§14) | Deliberate scope limit for a single-team, non-internet-exposed, demo-scale admin surface |

## 25. Risks & Open Questions

- How much realism to build into the Target Environment (§15) vs. time spent on agent logic - timebox early. The interface must match a real environment's *kind* of APIs (§2); depth beyond that is a judgment call per component.
- LLM cost/latency of multiple agent hops per incident - consider caching and scenario replay for the benchmark suite (§21.4) so eval runs don't re-spend tokens, and load-test per-incident latency for the live demo path (webhook → resolution) specifically, not just the benchmark re-run path.
- How much of the windowing strategy (§16) generalizes if a future adapter swaps Prometheus, Argo CD or the Target Service's log endpoint for something else (CloudWatch, Elasticsearch, S3) - the ports-and-adapters design (§12) is meant to allow this, and the `jsonb` adapter-config shape (§11.3) is meant to make it schema-free, but no second adapter has been built to validate either claim.
- Alert ingestion needs to accept any reasonable third-party format (Grafana, Datadog, PagerDuty, a team's own webhook, ...) without a hand-written parser per vendor, since Argus doesn't choose who sends it alerts. Each sender is an adapter behind `AlertSource` (§7.9, §12) on a route of its own, and the intended adapter for a sender whose shape is not known in advance is LLM-based structured extraction: a single, non-agentic LLM call that fills in the `Alert` domain model's schema from the raw payload, validated by the model itself - not a ReAct loop. Only Grafana's deterministic parser exists, proving the graph and database wiring without also taking on LLM-extraction-reliability risk; generic ingestion is real, tracked future work.
- The investigation's three budgets (§9) and the round budget (§10) are testable, not fixed - expect to tune them against real benchmark results (§21). The token ceiling in particular is set from a measured worst case rather than derived, and how often it binds is itself a metric the eval suite reports.
- Whether MCP (§12) vs. a simpler internal tool-calling layer was right for the course timeline - worth a retrospective once a few MCP servers are built; either satisfies the "Tools/MCP" requirement, but the tradeoff is easier to judge with real implementation experience.


---

*Section numbers ("§N") always refer to sections of this document itself.*

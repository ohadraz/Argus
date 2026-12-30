"""The Investigator: what caused this incident, and what it read to say so.

The package's front door is `Investigator`, built once by the worker's root,
whose `investigate` runs one investigation as a conversation with the model.
`Findings`, which is what it hands back, and `Reading`, which is what it read to
get there, are named here as well - but both are `investigation_contract`'s,
because the walk that calls this names them too.

None of the retrieval channels is defaulted, and each is a `Protocol`; the six a
model reads by are handed over together, as `EvidenceReads`. Every
one but the change channel is a single tool's call, which the read tier's own
method satisfies, so a composition root binds `read.<tool>` to it. The change
channel is a door, `changes_from`, because it merges the two histories a change
is recorded in - the read tier's deploys and the write tier's flags. Which of the
read tier's tools the model is offered is this package's to say, so a root binds
`read.offered` and the Investigator asks it with its own list. Where a server is
reached is a fact about a deployment, and nothing under this door has any
business reading it. `InvestigationSettings` is a door
for the same caller: how far an investigation may go and how hard its model
thinks are a deployment's to say, and the composition root is what says it -
handing over beside them the windows it reads (`evidence_contract.EvidenceWindows`) and the model
that answers it, which are not this package's to declare.

`BRIEF` and `investigator_tools` are doors for one reason and one caller: what
the eval measures is a *prompt*, so the prompt has to be part of what names the
population a sample belongs to. Held privately, the two changed without the
pool's identity changing, and a re-measure averaged a new prompt's samples with
an old prompt's under one digest - which is a rate for a configuration that never
ran. `ONE_TURN_LEFT` and `WEIGH_IN_THE_LAST_TURN` are doors for the same
reason: the notice's cases measure where those words go, so a rewording is a
new pool. Nothing may read these to reproduce what the loop sends;
`Investigator.investigate` is still the only way to run one.

The names of the tools are doors for whoever reads or stages a call: a recorded
turn is found by the tool it called (`ANSWER_TOOL`, `LOGS_TOOL` and the rest), and
`READ_TIER_HELD`, `REVISION_ARG` and `weigh_lead_tool` are what the suites hold the
offer to the read tier by. `LogFetcher` and `MetricsFetcher` are the channels an
eval scripts, and `a_budget_for` is the budget an investigation is given.
"""

from __future__ import annotations

from investigation_contract import Findings, Reading

from investigation_agent.budget import InvestigationSettings, a_budget_for
from investigation_agent.investigation import (
    BRIEF,
    ONE_TURN_LEFT,
    WEIGH_IN_THE_LAST_TURN,
    Investigator,
)
from investigation_agent.retrieval import (
    EvidenceReads,
    LogFetcher,
    MetricsFetcher,
    changes_from,
)
from investigation_agent.tools import (
    ANSWER_TOOL,
    CHANGES_TOOL,
    DEPENDENCIES_TOOL,
    DEPLOYMENT_DIFF_TOOL,
    LOGS_TOOL,
    METRICS_TOOL,
    READ_TIER_HELD,
    ROLLOUT_TOOL,
    investigator_tools,
)
from investigation_agent.tools.deployments import REVISION_ARG
from investigation_agent.tools.weighing import weigh_lead_tool

__all__ = [
    "ANSWER_TOOL",
    "BRIEF",
    "CHANGES_TOOL",
    "DEPENDENCIES_TOOL",
    "DEPLOYMENT_DIFF_TOOL",
    "LOGS_TOOL",
    "METRICS_TOOL",
    "ONE_TURN_LEFT",
    "READ_TIER_HELD",
    "REVISION_ARG",
    "ROLLOUT_TOOL",
    "WEIGH_IN_THE_LAST_TURN",
    "EvidenceReads",
    "Findings",
    "InvestigationSettings",
    "Investigator",
    "LogFetcher",
    "MetricsFetcher",
    "Reading",
    "a_budget_for",
    "changes_from",
    "investigator_tools",
    "weigh_lead_tool"
]

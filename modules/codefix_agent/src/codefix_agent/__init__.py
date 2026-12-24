"""The Code-Fix agent: a permanent fix for the cause, where there is one.

The last thing tried, and the only one that outlives the incident - a reverted
flag is a change somebody has to come back to, and a fix is the reason they do
not (spec §7.4).

It reads the service's source over the read tier, writes a patch to a branch of
its own over the write tier, and opens a draft pull request. That is as far as
it goes, by construction rather than by restraint: merging is a deploy, and the
tool for it exists nowhere on either server (§13).

`CodeFix` is built once, by the worker's root, which binds each of its reads and
its two writes to the tier that serves it - this package installs neither tier's
client - and hands it everything else it needs: how its model is reached, its settings, the
service's repository, its explanation's judge and where its receipts go. None of
them is defaulted, so one the root leaves out is a type error at the root's own
line. What it is asked with is the incident's.

`SubmittedFix` is a door because one thing outside has to answer the question
"what would be written to the branch?" - the grader that runs each recorded
patch against the Target Service's own tests. It read the recordings itself and
kept its own copy of this leniency, which made it a grade of what the model said
rather than of what a human would review, and the two part company the moment
anything here repairs a malformed answer. `changes_only_configuration` is a door
for the same grader: a patch that may come without a test is one rule, and the
grader holds recorded patches to it rather than to a copy. `SUBMIT_FIX` is a
door for it too: the model adapter gives an argument back out of the model's
tag form only under a name the offered tool declares, so a recorded answer is
read the way the agent is handed it only with the offer it was answering.
`explanation_judge_over` and `explanation_judge_policy` are doors for the
worker's root, which binds the explanation judge over the agents' provider, and
`ExplanationJudgeFor` is what it binds: the root names it where it takes one.

What the model is offered is a door as well: `tools_for`, the read tier's tools it
holds under each way of searching (`READ_TIER_HELD`), and the names of those tools
and of their arguments. The suites hold the offer to what the read tier really
serves, and read a recorded answer by its field (`FILES_FIELD`), by these names
rather than by copies of them.
"""

from __future__ import annotations

from codefix_agent.budget import FixSettings
from codefix_agent.judging import (
    ExplanationJudgeFor,
    explanation_judge_over,
    explanation_judge_policy,
)
from codefix_agent.prompting import (
    FILES_FIELD,
    SUBMIT_FIX,
    SubmittedFix,
    changes_only_configuration,
)
from codefix_agent.proposing import (
    CodeFix,
    FixDeclined,
    FixNotAnswered,
    FixNotLookedFor,
    FixNotProposed,
    FixStopped,
)
from codefix_agent.tools import (
    DESCRIPTION_ARGUMENT,
    LIST_FILES_TOOL,
    PATH_ARGUMENT,
    QUERY_ARGUMENT,
    READ_FILE_TOOL,
    READ_TIER_HELD,
    SEARCH_BY_MEANING_TOOL,
    SEARCH_TOOL,
    tools_for,
)

__all__ = [
    "DESCRIPTION_ARGUMENT",
    "FILES_FIELD",
    "LIST_FILES_TOOL",
    "PATH_ARGUMENT",
    "QUERY_ARGUMENT",
    "READ_FILE_TOOL",
    "READ_TIER_HELD",
    "SEARCH_BY_MEANING_TOOL",
    "SEARCH_TOOL",
    "SUBMIT_FIX",
    "CodeFix",
    "ExplanationJudgeFor",
    "FixDeclined",
    "FixNotAnswered",
    "FixNotLookedFor",
    "FixNotProposed",
    "FixSettings",
    "FixStopped",
    "SubmittedFix",
    "changes_only_configuration",
    "explanation_judge_over",
    "explanation_judge_policy",
    "tools_for"
]

"""Proposing a permanent fix for the cause an incident was traced to (§7.4).

The loop. The model is handed what the investigation concluded, reads as much of
the repository as it needs to find the fault, and submits a patch; this package
writes that patch to a branch and opens a draft pull request. There is no
arrangement of tool calls that gets it further than a proposal - the tools to go
further are not on the server this reaches (§13).

It does not investigate. The cause is settled by the time Code-Fix is called,
and a model asked to find it again would spend its whole reading budget
rediscovering what it was already handed.

Bounded on three axes, like the investigation is, and for the same reason:
they fail differently and none implies the others. This is the agent a call
count alone cannot bound - it reads whole files and carries every one it has
read for the rest of the run, so it can be frugal in calls and ruinous in
tokens. No bound is ever expressed to the model, because one it could ask to
extend would not be one.

What the model is offered is `tools`, what it is first told is `opening`, and what
it may spend is `budget`. What is left here is the conversation between them and
the proposal at the end of it.

`code_fix` is the proposal and `conversation` what leads to it. What keeps a patch from
being proposed is `fitness`, and the judge of its explanation is asked by `judged_once`.
"""

from __future__ import annotations

from codefix_agent.proposing.code_fix import BranchWriter, CodeFix, PullRequestOpener

__all__ = [
    "BranchWriter",
    "CodeFix",
    "PullRequestOpener"
]

"""How hard the write-up and its judges think, and how long a write-up waits for
the relay.

Declared here because the write-up is what all three are for, and the worker -
the one process that writes one - installs this package. The executive
synopsis is written at the postmortem's effort, Code-Fix's explanation is read
at the judges', and the wait is kept by the walk (`orchestrator.first_told`):
each is handed its value by the worker's root.
"""

from __future__ import annotations

from agent_runtime import DEFAULT_EFFORT, Reasoning
from core import DeclaredSettings
from pydantic import Field


class PostmortemSettings(DeclaredSettings):
    """The write-up's effort, the judges' effort, and the wait for the relay."""

    # How hard the model writing the postmortem is asked to think, on Argus's
    # own scale. The cheapest agent to serve and the clearest candidate for a
    # lower effort: one piece of prose, every figure already measured, and no
    # tools to explore with. `high` until the eval says otherwise.
    postmortem_effort: Reasoning = Field(default=DEFAULT_EFFORT)
    # How long a write-up waits, at most, for the relay to have told people
    # about its incident before it reads when they were first told. The relay
    # looks at the log every couple of seconds, so an incident over within
    # seconds is otherwise written up as one nobody heard of; the bound is what
    # a relay that is down or behind costs a write-up. 0 is for a deployment
    # with no relay, where there is nobody to wait for.
    postmortem_waits_for_the_relay_seconds: float = Field(default=30.0, ge=0.0)
    # Both judges - the grounding judge, which reads a write-up and an overview
    # against what they were written from, and Code-Fix's explanation judge,
    # which reads an explanation against what Code-Fix was handed and read -
    # thinking: checking each claim against a record is reasoning, and a judge
    # at low effort, which did not think, flagged claims its own record
    # supported in every write-up of the pilot. The explanation judge was
    # measured at this effort too.
    judge_effort: Reasoning = Field(default=Reasoning.MEDIUM)

from __future__ import annotations

import time
from collections.abc import Callable

from agent_runtime import Bound, Budget
from core import DeclaredSettings
from core.models import DEFAULT_EFFORT, Reasoning
from pydantic import Field


class InvestigationSettings(DeclaredSettings):
    """What one investigation may spend, how hard it thinks, how much of a log
    it shows, and how many times and ways an incident is investigated.

    Declared here because the investigation is the reader - the walk is handed
    the two counts it sizes itself by - and the worker, the one process that
    investigates, installs this package. Declared here rather than beside the
    windows because this is the lower of the two modules that read it -
    `tools.windows` imports from here, never the other way about. The windows a
    channel reaches for when the model names none are the kernel's
    (`core.Settings`), since the read tier serves the same ones; which
    model answers is the provider's. Both arrive as parameters.

    The three bounds fail differently and none implies the others; the
    reasoning is on `Budget` below, which enforces them.
    """

    # What bounds one investigation once the model, rather than a schedule,
    # decides what to read. Three of them, because they fail differently and
    # none implies the others: a model reading three-hour windows is cheap in
    # calls and ruinous in tokens, one looping on a narrow window is the
    # reverse, and one frugal in both can still leave a human waiting past the
    # point the answer was worth having.
    #
    # How many retrievals the model may make in total, across every turn.
    # Counted in calls rather than turns, since a model may ask for several
    # channels at once. Roughly four times what one round of the schedule this
    # replaces would read, because the point of the change is that a model
    # which needs a fourth look may take one.
    investigation_max_tool_calls: int = Field(default=12, ge=1)

    # The ceiling on what one investigation may cost, both directions summed.
    # Input dominates: the API is stateless, so every turn resends the whole
    # transcript, and a conversation's cost grows with the square of its
    # length.
    #
    # Measured rather than reasoned: across a recorded corpus of eleven real
    # incidents the most expensive investigation round spent 98,433, on the
    # red-herring scenario - the walk that genuinely needs its turns. Nothing
    # in that corpus came near the old 150,000, so the figure was never tested
    # by the runs that were supposed to justify it. Doubled, because a bound
    # this one only has to survive a truncation retry, and a bound that binds
    # a walk which would otherwise have finished costs a whole investigation
    # to learn nothing.
    investigation_max_tokens: int = Field(default=200_000, ge=1)

    # How long an investigation may run before it is called off, whatever it
    # has or has not spent. This is the bound that answers to the human
    # waiting on the incident rather than to the accountant.
    investigation_max_seconds: float = Field(default=300.0, gt=0.0)

    # How hard the model answering the investigation is asked to think, on
    # Argus's own scale. Which model answers is the provider's to say - a model
    # is named in that provider's catalogue, and each provider's adapter names
    # its own (`llm_anthropic`, Anthropic's) - but how much effort an agent's
    # kind of work earns is Argus's, and the same five levels whichever
    # provider answers.
    #
    # Per agent rather than once, because the agents are not the same shape of
    # work. The postmortem writes one piece of prose with every figure already
    # measured and no tools to explore; the investigator runs a tool loop whose
    # whole judgement is which evidence would settle the question; Code-Fix is
    # agentic coding. A single level across them is wrong for at least one,
    # and which one is not knowable from here - it is a thing to measure
    # against the eval, which is why each agent's is configuration rather than
    # a constant. `high` is what every agent used when there was one setting
    # for all of them, and is also the API's own default, stated rather than
    # relied on.
    investigation_effort: Reasoning = Field(default=DEFAULT_EFFORT)

    # Ceiling on what one log read shows the Investigator, in characters. The
    # window bounds a read in minutes and not in size, and a service logging
    # long lines in a loop fills three hours with more than an investigation's
    # whole token budget - every character of it billed. A window over it is
    # shown its last lines, the tail being the half certainly inside the
    # incident. The largest read in the recorded corpus is 20,265 characters
    # (207 lines, none longer than 200), so this is about three times it, with
    # twice it to spare: about 28,000 tokens at the densest 2.15 characters a
    # token measured there.
    log_most_characters: int = Field(default=60_000, gt=0)

    # How often the Investigator reads the metrics again when they stop before
    # the minute the alert fired in, and how long it keeps trying. A source that
    # reports a minute only once it is over has nothing yet for that minute, and
    # an alarm is called false only over a window that reaches it. Given up on,
    # the alarm is investigated instead.
    metrics_recheck_interval_seconds: float = Field(default=15.0, gt=0.0)
    metrics_recheck_max_wait_seconds: float = Field(default=120.0, ge=0.0)

    # How many of one verdict's explanations the walk will try, best first.
    # A ceiling rather than a quota: a verdict naming fewer is left alone, and
    # a verdict naming more keeps the first it ranks. How long an answer the
    # model gives is its own business, but what that answer costs is not - each
    # candidate is a real change to production and a wait for the service to
    # answer, and the graph's traversal budget is derived from this number.
    # One is the walk Argus had before it could walk: best explanation, then a
    # human.
    investigation_max_candidates: int = Field(default=4, ge=1)

    # How many times one incident may be investigated. A round after the first
    # is bought by a refuted attempt, not by a wider window: Argus changed
    # production and the service did not answer, which is evidence the model has
    # never seen and cannot infer from any amount of reading. That is why this
    # is its own budget rather than whatever the widening schedule has left -
    # the schedule bounds what there is to *read*, and a hard incident spends it
    # all before answering, exactly when a second opinion is worth most.
    investigation_max_rounds: int = Field(default=3, ge=1)


def a_budget_for(settings: InvestigationSettings,
                 now: Callable[[], float] = time.monotonic) -> Budget:
    """The budget one investigation gets, as this deployment configures it.

    Here rather than on `Budget` itself, which moved to the kernel when
    Code-Fix came to need the same three bounds. What the two agents share is
    the arithmetic; what they do not share is what their numbers are called,
    and a kernel that knew `investigation_max_tool_calls` would be a kernel
    that knew one of its callers by name.

    Read once, here, rather than per check: how far an investigation may reach
    is a property of the deployment, and a budget that re-read its settings
    could change bound mid-incident.
    """
    return Budget(
        max_tool_calls=settings.investigation_max_tool_calls,
        max_tokens=settings.investigation_max_tokens,
        max_seconds=settings.investigation_max_seconds,
        now=now
    )


# Re-exported rather than re-declared. The bounds moved to the kernel when
# Code-Fix needed the same three, and this is still where the investigator's
# own numbers live - so a reader who comes looking for what bounds an
# investigation finds both halves in one place, and every caller that already
# named them here goes on working.
__all__ = ["Bound", "Budget", "InvestigationSettings", "a_budget_for"]

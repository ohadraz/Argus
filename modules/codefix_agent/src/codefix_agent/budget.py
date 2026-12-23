"""What one attempt at a fix is bounded by.

The settings a deployment decides about a fix, and the arithmetic that holds the
loop to them. Which branch is read and which searches are offered are the target
repository's (`target_repository.RepositorySettings`), and which model writes the fix is
the provider's catalogue's: each reaches the loop as a parameter of its own.
"""

from __future__ import annotations

import time
from collections.abc import Callable

from agent_runtime import DEFAULT_EFFORT, Budget, Reasoning
from core import DeclaredSettings
from pydantic import Field


class FixSettings(DeclaredSettings):
    """What one attempt at a fix may spend, how hard it thinks, and how much
    room its answer gets.

    Declared here because Code-Fix is the only reader, and the worker - the one
    process that runs it - installs this package.
    """

    # What one attempt at a fix may spend. Three bounds rather than one, for
    # the reason the investigation has three: they fail differently and none
    # implies the others, and this is the agent a call count alone cannot
    # bound. It reads whole files and writes whole files, so a run can be
    # frugal in calls and ruinous in tokens - a run that reads the three
    # largest files in the Target Service carries 47,950 tokens of source for
    # every remaining turn, which at twelve turns is most of a six-figure
    # bill nothing was counting.
    #
    # Calls rather than turns, because a model may ask for several files at
    # once and a bound counting turns would let it read several times what it
    # was allowed while still looking healthy. Never expressed to the model:
    # one it could ask to extend would not be a bound (spec §9).
    # Forty rather than twelve, because twelve bound every walk of a recorded
    # corpus - all eight that reached Code-Fix stopped on the call count, and
    # the four that did submit did so only on the last-call nudge, which is a
    # fix written under duress rather than one arrived at. A bound that every
    # run reaches is measuring itself; this one is set wide enough that what
    # the next corpus shows is how long the work actually takes.
    codefix_max_tool_calls: int = Field(default=40, gt=0)
    # Larger than the investigation's, because what this agent reads is source
    # rather than windows of metrics, and it carries every file it has read
    # for the rest of the run - so the spend grows with the square of the call
    # count, and widening the call bound above is what made this one bind.
    #
    # Measured across a recorded corpus of eleven real incidents. The largest
    # walk that reached a fix spent 265,054; the two largest overall, 436,604
    # and 421,818, are floors rather than figures - both stopped *because* they
    # hit the old 400,000, so what they would have spent is unknown. Doubled
    # off the larger floor, which makes this a ceiling against a runaway rather
    # than a tight fit, and that is the right direction for a bound whose job
    # is to stop one.
    #
    # In money, at the rates of the model `codefix_model` defaults to - Opus
    # 5.5, $4/$20 per million, cache writes a quarter above input and reads a
    # twentieth of it. A deployment that names another model pays that
    # model's rates, and these figures move with them. The walk this was
    # measured from ran on Opus 5 and cost $1.11, and a walk that ran all the
    # way to this bound at the same mix would have cost about $2.20; Opus 5.5
    # bills every kind of token at four fifths of Opus 5's rate or less, so the
    # same two walks cost at most $0.89 and $1.76. The number to hold in mind
    # is $3.48, which is what it costs at the default if the caching stops
    # working - 870,000 tokens all billed as fresh input. That is the real
    # exposure of widening this, and the reason the figure is written down
    # rather than left to be rediscovered from a bill.
    codefix_max_tokens: int = Field(default=870_000, ge=1)
    # Longer than the investigation's, and for the opposite reason to the
    # bound above: nobody is waiting on this one. The incident is already
    # mitigated by the time Code-Fix runs, so what this protects is the
    # worker's own progress rather than a human's patience.
    #
    # The longest walk in the corpus took 538 seconds and proposed a fix, so
    # ten minutes was within a minute of refusing work that was about to
    # succeed. Doubled off that measurement.
    codefix_max_seconds: float = Field(default=1_100.0, gt=0.0)
    # How hard the model writing the fix is asked to think, on Argus's own
    # scale. `high`, and that is measured rather than argued. It was moved to
    # `higher` on the reasoning that agentic coding is where more effort earns
    # its cost; a matched pair of recorded corpora - same scenarios, same
    # bounds, effort the only difference - said the opposite. At `high` it
    # proposed a fix in six of the eight walks that reached it, in 9 to 31
    # calls; at `higher` in three, in 13 to 29, and with roughly twice the
    # tokens. The case whose answer is a whole large file is among the three it
    # lost. More thinking per call bought more reading and fewer conclusions,
    # which is the shape of an agent exploring rather than deciding.
    codefix_effort: Reasoning = Field(default=DEFAULT_EFFORT)
    # How much room one fix gets to be written in. Alone among the agents
    # Code-Fix answers with whole files, and the largest in the Target
    # Service - `monthly_statement.py` - is 21,593 tokens, 23,735 with the test
    # a fix is asked to bring with it, so the 16,000 every other agent is happy
    # with makes a whole class of fix impossible rather than tight, and no
    # retry helps because the same request overflows the same ceiling every
    # time. That pair alone is past 21,333, where the answer
    # is streamed, which is the only way the SDK will carry one that large;
    # 128,000 is the model's own ceiling and
    # a ceiling is not a reservation, so asking for all of it costs nothing
    # for the fixes that turn out to be small.
    codefix_max_output_tokens: int = Field(default=128_000, gt=0)


def a_budget_for(settings: FixSettings,
                 now: Callable[[], float] = time.monotonic) -> Budget:
    """What one attempt at a fix may spend, as this deployment configures it.

    Beside the settings it reads rather than on `Budget`, which is
    `agent_runtime`'s and knows none of its callers by name. The investigator has one
    of these too, over fields of its own - what the two share is the
    arithmetic, not what their numbers are called.

    `now` is the clock the time bound is kept on: monotonic, as the model's
    adapter keeps the deadline it is handed.
    """
    return Budget(
        max_tool_calls=settings.codefix_max_tool_calls,
        max_tokens=settings.codefix_max_tokens,
        max_seconds=settings.codefix_max_seconds,
        now=now
    )

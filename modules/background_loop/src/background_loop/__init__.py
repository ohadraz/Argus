"""How a process that is asked for nothing goes on working (spec §19).

Such a process makes one pass after another: a look for what is new, a run
taken from the queue, a batch delivered. What a pass does is its context's, and
handed in. Offered here is the one policy for all of them: what is waited out,
what is tried again and when the process ends instead.

`pass_forever` makes the passes. `once_it_answers` waits, as a process starts,
for something it cannot start without. `side_by_side` runs two such loops in
one process. `run_until_told_to_stop` runs a loop its process can be told to stop
in the middle of.
"""

from background_loop.passing import TRIES, pass_forever
from background_loop.running import side_by_side
from background_loop.starting import once_it_answers
from background_loop.stopping import run_until_told_to_stop

__all__ = [
    "TRIES",
    "once_it_answers",
    "pass_forever",
    "run_until_told_to_stop",
    "side_by_side"
]

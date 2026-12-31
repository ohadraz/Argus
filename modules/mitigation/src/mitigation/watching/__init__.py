"""The verification wait: what the service did once a change was in force
(spec §7.3).

`trying.py` performs an action and puts it back where the wait refutes it;
this is the wait between the two, and decides nothing about either. It waits
for the change to reach the service, re-reads the service - or the rule that
paged - until a minute that wholly followed the change can be judged, and
answers with a verdict and the sentence that says why.

What is watched, and with what, is `watched`. `watching` is the wait, `wait` what its judge
is handed of it, and `settled` what it concludes. The judge is one of two, picked once for
a wait: `by_the_rule` or `by_the_window`.
"""

from __future__ import annotations

from mitigation.watching.by_the_rule import LONGEST_WATCHED_BY_A_RULE
from mitigation.watching.settled import Settled
from mitigation.watching.watched import IncidentWaitedOn, Watched, WatchingWith
from mitigation.watching.watching import what_watching_the_service_settled

__all__ = [
    "LONGEST_WATCHED_BY_A_RULE",
    "IncidentWaitedOn",
    "Settled",
    "Watched",
    "WatchingWith",
    "what_watching_the_service_settled"
]

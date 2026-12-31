"""What earlier incidents were done about, kept for the ones that come after.

A cause is re-derivable. The metrics and the logs of the incident in front of
you say what broke, and an investigation given long enough will reach it without
help. What was *done* is not re-derivable at any budget: that Argus set this
flag and the service did not recover exists nowhere except in the record of the
incident that tried it.

So this is not a memory of what incidents were. It is a memory of what was
tried, and what each attempt reached - the one thing a later walk cannot work
out for itself, held where the walk that chooses the next action can read it.

Nothing depends on it. A store that is empty, unreachable or switched off leaves
every decision it informs with the answer it would have had anyway, because a
system that stalled over a cache of old incidents would be worse than one with
no memory at all.

Offered here is the walk's side of it, and what is asked of the filed records.
What an incident tried, made into a record (`a_memory_of`, `what_it_looked_like`,
the `RememberedIncident` itself, and which verdicts judge an action) and filed as
a row (`file_a_memory`); what earlier records say, asked of the store (`recalling_from`,
and `recalled` beneath it), and the one thing they may change, which is an order
(`demoting_what_was_refuted`); the filed rows no store holds yet
(`get_undelivered`, `UnreadableRecord`), and the models the ones that were delivered
were filed under (`models_filed_under`); and the settings.

What writes to the store is named by its own module, `incident_memory.delivering`
and `incident_memory.keeping`, because the walk may import neither and a contract
can say so only of a module.
"""

from __future__ import annotations

from incident_memory.composing import VERDICTS_THAT_JUDGE_AN_ACTION, a_memory_of
from incident_memory.describing import what_it_looked_like
from incident_memory.filing import (
    UnreadableRecord,
    file_a_memory,
    get_undelivered,
    models_filed_under,
)
from incident_memory.ordering import demoting_what_was_refuted
from incident_memory.recalling import recalled, recalling_from, recalling_what_it_can
from incident_memory.records import RememberedIncident
from incident_memory.settings import IncidentMemorySettings

__all__ = [
    "VERDICTS_THAT_JUDGE_AN_ACTION",
    "IncidentMemorySettings",
    "RememberedIncident",
    "UnreadableRecord",
    "a_memory_of",
    "demoting_what_was_refuted",
    "file_a_memory",
    "get_undelivered",
    "models_filed_under",
    "recalled",
    "recalling_from",
    "recalling_what_it_can",
    "what_it_looked_like"
]

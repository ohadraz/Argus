"""The Mitigator: what to do about a cause, and doing it (spec §7.3).

Behind the Mitigator's one public name, `strategies.py` says which action answers which
cause, `actions.py` chooses one without touching anything, `trying.py` performs one and
acts on what the service did (`Mitigator`), `watching.py` waits to see what the service
did, and `kinds.py` holds what differs between kinds of action - what each asks for, the
words, the wait and the way back. The split follows §13's gate: the Orchestrator has to
be able to reach the choice without reaching the write.

Which kinds Argus may take unasked is the Mitigator's policy, kept apart from the
rest of it. It lives in `mitigation.autonomy`, the policy the gate applies, and
`Mitigator.take` accepts only what that policy admitted (`Admitted`). Only the walk
and the worker's root ask the policy for an admission: the layering guard
refuses `admit`, or the key an admission is built with, named anywhere else
here under any spelling, and an import contract holds who may import the policy
at all. Both hold from outside the code they constrain, and the declared set is
pinned by its own test, so nothing changed here can widen what Argus does on its
own authority without failing the build.

`Mitigator` is built once, by the worker's root, from everything it needs: the
tiers' reads and writes, what puts a change back, where its wait is narrated and
the settings it behaves by. None of them is defaulted, so one the root leaves out
is a type error at the root's own line. What it is asked with is the incident's
(`IncidentWaitedOn`).

An attempt is the Mitigator's too: `attempting.py` plans the action the gate
admitted, claims it, takes it and records what came of it, and
`resuming.py` picks up the attempt of a worker that died inside it, at the step
its claim records - the steps the two share in `attempt_steps.py`. A refuted change
put back is waited for before either answers (`putting_back.py`), by the looks the
change itself was waited for with (`arriving.py`). Each writes
its rows only through the ledger it is built with (`AttemptLedger`), a port the
incident record implements over the worker's fenced connections, and asks the
world through the ports in `ports.py`. The walk calls one thing, `Attempts`, and
reads what it answers. Of the ports an attempt is built with, those a caller
outside names are offered here: `TakeAction`, `WhetherItWasMade`, `StillArgusS`,
`WatchWhatWasPerformed` and `SettleTheRefutation`.

`unaccounted.py` puts back a change nobody can account for: it asks the estate
whether the change was made before anything of it is put back.

`accelerators.py` says which card a pin holds a deployment to, for `strategies.py`. How
Argus tells its own changes from everybody else's is not here: each change says, as the
adapter that read it was able to tell.

What a caller running the Mitigator has to supply is behind the same door, each in the
module named for it: the settings it behaves by (`settings.py`), what was changed just
before the incident (`recent_changes.py`), what else was changed while a change was
watched (`changed_beside.py`) and what it asks of the two tiers
(`tier_ports.py`). How long a rule is given to say that its service came back
(`LONGEST_WATCHED_BY_A_RULE`) and how one is read (`RuleReader`) are offered too, for
whoever asks a rule after the walk. Whether the walk is still wanted is the kernel's to name
(`core.still_wanted`).

Every read it makes is a `Protocol` the read or write tier's own method
satisfies, so a composition root binds `read.get_alert_rule` or
`write.get_recent_flag_changes` to it directly. What performs a mitigation
(`PerformingWrites`) and what puts one back (`PuttingBack`) are two ports the
write tier's client satisfies as it stands, so a root hands the client over for
both, and nothing here imports it.
"""

from __future__ import annotations

from core.still_wanted import StillWanted

from mitigation.actions import (
    REVERT_FEATURE_FLAG,
    Action,
    Outcome,
    RevertFeatureFlag,
    UndoAttempt,
    Undone,
    Verdict,
    propose_action,
)
from mitigation.arriving import Arrival
from mitigation.attempt_ledger import AttemptLedger
from mitigation.attempt_steps import AttemptAnswer, AttemptFor, Course, HandedOver, Reached
from mitigation.attempting import Attempts
from mitigation.changed_beside import what_else_changed
from mitigation.coming_back import has_come_back
from mitigation.kinds import (
    Performed,
    arrival_of,
    kind_of_where_a_flag_takes,
    performed_as_recorded,
    put_back_arrival_of,
    undo_change,
    undoing_kind_where_a_flag_takes,
)
from mitigation.ports import (
    Resuming,
    SettleTheRefutation,
    StillArgusS,
    TakeAction,
    WatchWhatWasPerformed,
    WhetherItWasMade,
)
from mitigation.recent_changes import (
    DeploymentsBetween,
    FlagChangesSince,
    fetch_recent_deployments,
    fetch_recent_flag_changes,
)
from mitigation.settings import VERIFICATION_TIMEOUT_SECONDS, MitigationSettings
from mitigation.strategies import (
    MitigationStrategy,
    PinToAcceleratorStrategy,
    Reasons,
    RestartDependencyStrategy,
    RestartServiceStrategy,
    ScaleOutStrategy,
    Strategies,
    deployed_after_the_blamed,
    the_audience_change_it_began_with,
    why_no_mitigation_answers,
)
from mitigation.tier_ports import PerformingWrites, PuttingBack, RuleReader
from mitigation.trying import (
    ChangeMade,
    Mitigator,
    NobodyCanSay,
    PutBackOwed,
    UndoChange,
)
from mitigation.unaccounted import undo_unaccounted_change
from mitigation.waiting import IncidentWaitedOn
from mitigation.watching import LONGEST_WATCHED_BY_A_RULE

__all__ = [
    "LONGEST_WATCHED_BY_A_RULE",
    "REVERT_FEATURE_FLAG",
    "VERIFICATION_TIMEOUT_SECONDS",
    "Action",
    "Arrival",
    "AttemptAnswer",
    "AttemptFor",
    "AttemptLedger",
    "Attempts",
    "ChangeMade",
    "Course",
    "DeploymentsBetween",
    "FlagChangesSince",
    "HandedOver",
    "IncidentWaitedOn",
    "MitigationSettings",
    "MitigationStrategy",
    "Mitigator",
    "NobodyCanSay",
    "Outcome",
    "Performed",
    "PerformingWrites",
    "PinToAcceleratorStrategy",
    "PutBackOwed",
    "PuttingBack",
    "Reached",
    "Reasons",
    "RestartDependencyStrategy",
    "RestartServiceStrategy",
    "Resuming",
    "RevertFeatureFlag",
    "RuleReader",
    "ScaleOutStrategy",
    "SettleTheRefutation",
    "StillArgusS",
    "StillWanted",
    "Strategies",
    "TakeAction",
    "UndoAttempt",
    "UndoChange",
    "Undone",
    "Verdict",
    "WatchWhatWasPerformed",
    "WhetherItWasMade",
    "arrival_of",
    "deployed_after_the_blamed",
    "the_audience_change_it_began_with",
    "fetch_recent_deployments",
    "fetch_recent_flag_changes",
    "has_come_back",
    "kind_of_where_a_flag_takes",
    "performed_as_recorded",
    "propose_action",
    "put_back_arrival_of",
    "undo_change",
    "undo_unaccounted_change",
    "undoing_kind_where_a_flag_takes",
    "what_else_changed",
    "why_no_mitigation_answers"
]

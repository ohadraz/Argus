"""What Mitigation proposes to do (spec §7.3, §13).

The pure half of the Mitigator. Choosing an action is a deterministic function of
the cause the Investigator named and the circumstances the round established -
no model, no I/O. The Investigator already made the judgement; a model standing
between a verdict and a write can only hallucinate, or pick a tool that exists
anyway.

*Which* action answers a given cause is not decided here: that is one thing per
cause, and it lives with the strategy for it in `strategies.py`. What is here is
the lookup, and the one question every caller asks: the action, or why there is none.

Keeping the choice separate from the doing is what makes §13's gate more than a
comment: the Orchestrator can reject an action before anything mutating is
called, where a gate inside the function that also performs the write would
guard nothing.

`Action`, `RevertFeatureFlag`, `Outcome` and `Verdict` themselves live in
`mitigation_contract` - they cross into the Orchestrator's graph state and
into the `action` table, so they belong to no single part of Argus - and are re-exported
here because this is where a caller reasoning about mitigation looks for them.
"""

from __future__ import annotations

from investigation_contract import Hypothesis
from mitigation_contract import (
    REVERT_FEATURE_FLAG,
    Action,
    Circumstances,
    Outcome,
    Refusal,
    RevertFeatureFlag,
    Undone,
    Verdict,
)
from pydantic import BaseModel

from mitigation.strategies import (
    DEFAULT_STRATEGIES,
    NO_MITIGATION_BECAUSE,
    Reasons,
    Strategies,
    why_no_mitigation_answers,
)

__all__ = [
    "REVERT_FEATURE_FLAG",
    "Action",
    "Outcome",
    "RevertFeatureFlag",
    "UndoAttempt",
    "Undone",
    "Verdict",
    "propose_action"
]


class UndoAttempt(BaseModel):
    """What happened to one change somebody tried to put back.

    The subject travels with the answer because the caller unwinding an
    incident holds several of these at once and has to say which is which -
    and reading it back out of the descriptor it passed in would make the
    record depend on the caller having kept it.

    `subject` rather than `flag`, and the word is the one the rest of the
    codebase already uses for this: `ActionIdentity.subject` and
    `ActionKind.subject` name the thing an action acts on across every kind of
    action there is. A flag was only ever one of them - a rolled-back
    deployment is put back by application - and a field named for the first
    kind to arrive is a field that lies about the second.

    `detail` is the sentence a human reads on the timeline. The outcome is what
    anything else branches on.

    `said_as` is how the account of a refutation ends where the change was put
    back other than as its kind usually tells it - a scale-out whose count was
    left to its autoscaler was put back to no count at all, and the kind's own
    ending would name one. `None` where the kind's ending is true.

    `reconciliation_put_back` is whether the reconciliation Argus suspended is
    back as Argus found it - true also where reconciliation was off and left
    off. Carried because a put-back with two halves is not established where
    either fails, and the outcome alone cannot say which half remains. The
    write tier's answer of that name, except where it left the change as
    somebody set it: there it writes nothing and answers `False` whatever the
    platform holds, so `not reconciliation_still_suspended` is the fact. `None`
    for a kind that suspends no reconciliation (a flag) and for an attempt that
    raised, where nobody answered.
    """

    subject: str
    outcome: Undone
    detail: str
    said_as: str | None = None
    reconciliation_put_back: bool | None = None


def propose_action(hypothesis: Hypothesis | None,
                   circumstances: Circumstances | None,
                   strategies: Strategies = DEFAULT_STRATEGIES,
                   because: Reasons = NO_MITIGATION_BECAUSE) -> Action | Refusal:
    """The action that answers `hypothesis`, or why none does (spec §7.3).

    A lookup, and nothing else. What to do about a given cause is the
    strategy's to say, and so is why it would do nothing. What this adds is the
    reason where there is no strategy to ask: no candidate, no cause named, a
    cause Argus takes nothing for (`why_no_mitigation_answers`), or a record
    nobody could read. The cause comes before the record, because another
    company's outage is not Argus's to act on whether or not its own history was
    read.

    Asked by everything that needs either half - the walk ordering its
    candidates, the node that proposes and the gate that refuses - so the reason
    a person reads is the answer the walk went by. A mode in neither table raises:
    nobody has decided about it.

    Pure: the circumstances arrive as a value rather than being fetched here,
    so that choosing an action cannot depend on a provider being reachable, and
    the Orchestrator can gate the choice before any I/O happens on its behalf.

    They arrive whole, whichever parts the strategy reads. This is where the
    incident is still in view: a strategy is registered against a cause and is
    handed everything a cause can be answered with, rather than reaching back
    for the parts it happens to need.

    `strategies` and `because` are parameters so a caller can ask what a
    different set of them would propose. The defaults are the real registry
    rather than nothing, because proposing is policy: a caller that had to
    supply the policy in order to ask the question would be answering it.
    """
    if hypothesis is None or hypothesis.failure_mode is None:
        return Refusal.NO_MITIGATION_PROPOSED

    reason = why_no_mitigation_answers(hypothesis.failure_mode, strategies, because)

    if reason is not None:
        return reason

    if circumstances is None:
        return Refusal.NO_MITIGATION_PROPOSED

    return strategies[hypothesis.failure_mode].propose(hypothesis, circumstances)

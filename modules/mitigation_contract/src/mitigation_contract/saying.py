"""An action in the words every place showing it uses: what was done, what was
not, what is left for a person to do, what the action does and what was tried,
which candidate it was for, and whether it left something to put back.

One phrasebook rather than a spelling per reader, because the account's lines,
the postmortem's resolution and action items, the brief the model writes from
and a later round of the investigation all say the same action, and two
spellings of one fact read as two facts.
"""

from __future__ import annotations

from typing import assert_never

from evidence_contract import flag_state_name

from mitigation_contract.action import ActionType
from mitigation_contract.standing import NOTHING_LEFT_TO_PUT_BACK


def for_the_candidate(label: str) -> str:
    """Which candidate an action was for, in the words every place showing it
    uses - the page's resolution and the brief the model writes from."""
    return f"for {label}"


def whether_it_can_be_put_back(*, has_a_way_back: bool, left_behind_known: bool) -> str:
    """Whether an action left something to put back, in the words every place
    showing it uses.

    Not "reversible" and "irreversible": those two name the autonomy tier
    (spec §13), where irreversible is the kind of action Argus never takes
    unasked. A restart has nothing to put back and is on the safe side of that
    line, and a page calling it irreversible said Argus had broken its own rule.

    Here rather than with whoever shows it: the page and the brief the model writes from
    both say it (`wording`).

    An action nobody can account for is not said to leave nothing: it may have
    changed something nobody recorded. What it does carry can be put back.
    """
    if has_a_way_back:
        return "can be put back"

    return NOTHING_LEFT_TO_PUT_BACK if left_behind_known else (
        "not known whether anything is left to put back"
    )


def what_was_done(action_type: ActionType, subject: str, accelerator: str | None = None) -> str:
    """An action Argus took, said the way the account's own line opens.

    For a document listing what was done - its resolution, its action items -
    long after anybody reads the action's tag: the same words the line about
    it used, so the two read as one fact. With the card a pin held the pods to,
    as the line says it: held without it, an overview that also spoke of
    purchases held for review read the pin as a pause.
    """
    return f"{an_action_said(action_type)} {subject}{to_the_card(accelerator)}"


def to_the_card(accelerator: str | None) -> str:
    """The card a pin held the pods to, as the end of the sentence saying it -
    or nothing, for every other action."""
    return f" to {accelerator}" if accelerator else ""


def what_was_not_done(action_type: ActionType, subject: str) -> str:
    """An action Argus reached for and never performed, said as not done.

    The words `what_was_done` uses, negated, so the attempt and the change it
    would have been read as one action. Never the past tense on its own: an
    attempt that ended before its write - a platform that did not answer, an
    action with nowhere left to go - said as "Rolled back" tells a reader the
    service was changed when nothing was.
    """
    return f"{an_action_not_said(action_type)} {subject}"


def what_to_do(action_type: ActionType, subject: str) -> str:
    """An action left for a person, said as the instruction an action item is.

    The verb `what_the_action_does` uses, so the item and the line that left
    it read as one action; but told rather than named, since the list it sits
    in says everything else as something to do - "Review and merge the
    proposed fix" - and a gerund there reads as a phrase left unfinished.

    Exhaustive on the tag, with no fallback, for the reason that one is.
    """
    match action_type:
        case "revert-feature-flag":
            return f"Revert {subject}"
        case "restart-service":
            return f"Restart {subject}"
        case "roll-back-deployment":
            return f"Roll {subject} back"
        case "scale-out":
            return f"Scale {subject} out"
        case "pin-autoscaler":
            return f"Hold {subject}'s autoscaler still"
        case "discard-cache-entries":
            return f"Discard {subject}'s stale cached figures"
        case "pin-to-accelerator":
            return f"Hold {subject}'s pods to one accelerator card"

    assert_never(action_type)


def what_is_recommended(action_type: ActionType, subject: str, ceiling: int | None) -> str:
    """What a person is left to do about an action Argus declined, said as the instruction
    an action item is.

    The action (`what_to_do`), or, where it was a scale-out held back by the autoscaler's
    `ceiling`, the raising of that: the scale-out by itself would be taken back from the
    person as from Argus.
    """
    if ceiling is None:
        return what_to_do(action_type, subject)

    return f"Raise {subject}'s autoscaler ceiling of {ceiling}"


def what_is_recommended_doing(action_type: ActionType, subject: str,
                              ceiling: int | None) -> str:
    """What `what_is_recommended` tells, named as `what_the_action_does` names an action."""
    if ceiling is None:
        return what_the_action_does(action_type, subject)

    return f"raising {subject}'s autoscaler ceiling of [{ceiling}]"


def an_action_said(action_type: ActionType) -> str:
    """An action type as a sentence opens.

    A `match` rather than the lookup table this was, and with no fallback: an
    action nobody has written words for used to render as its own identifier,
    which read as a bug in the page and compiled perfectly. Matching the tag
    exhaustively puts the error where the words are missing instead.
    """
    match action_type:
        case "revert-feature-flag":
            return "Reverted the feature flag"
        case "restart-service":
            return "Restarted"
        case "roll-back-deployment":
            return "Rolled back the deployment of"
        case "scale-out":
            # Said of the deployment, as the rollback's is. What a reader has to
            # take from the line is that the deployment is now larger than the
            # one anybody declared - which is also what a withdrawal puts back.
            return "Scaled out the deployment of"
        case "pin-autoscaler":
            # A floor raised, never a count set, and the distinction is the whole
            # reason this kind exists. Two actions in this estate now decide how
            # many replicas run: one asks for more of them, and this one stops
            # something else taking them away. A line that called both scaling
            # would leave a reader unable to say which owns the number - and the
            # number is what separates a capacity that was outgrown from one that
            # will not settle.
            return "Raised the autoscaler floor of"
        case "discard-cache-entries":
            # Said of the copies rather than of the store, and "stale" is doing
            # the work. A line reporting that Argus removed entries from a cache
            # tells a reader the alarming half of a harmless act: what went was
            # derived from records nothing touched, and the next read of each one
            # works it out again. "Deleted" would be the wrong verb for the same
            # reason - it is what one says about the thing itself.
            return "Discarded the stale cached figures of"
        case "pin-to-accelerator":
            # Said of the pods rather than of the selector it writes: what a
            # reader has to take from the line is where the replicas may now
            # run, and the card itself follows the subject.
            return "Held the pods of"

    assert_never(action_type)


def an_action_not_said(action_type: ActionType) -> str:
    """An action type as a sentence opens that says it was not done - the
    verbs `an_action_said` uses, and exhaustive on the tag for its reason."""
    match action_type:
        case "revert-feature-flag":
            return "Did not revert the feature flag"
        case "restart-service":
            return "Did not restart"
        case "roll-back-deployment":
            return "Did not roll back the deployment of"
        case "scale-out":
            return "Did not scale out the deployment of"
        case "pin-autoscaler":
            return "Did not raise the autoscaler floor of"
        case "discard-cache-entries":
            return "Did not discard the stale cached figures of"
        case "pin-to-accelerator":
            return "Did not hold the pods of"

    assert_never(action_type)


def what_the_action_does(action_type: ActionType, subject: str) -> str:
    """An action named as the thing it does, whenever it was done.

    A gerund rather than the past tense `an_action_said` opens with, and the
    tense is the reason several lines share this. Among them, one is about an
    action Argus is declining to take again, one about actions it took and
    filed, and one about what an earlier incident memory found had tried: past
    tense would make the first say the restart happened on this incident, and
    the gerund leaves each free to say when in its own words.

    It also keeps them saying an action the same way. The line that files what
    was tried, the line that recalls it on a later incident, the line that
    demotes a candidate on the strength of it and the line that tells a later
    round of the investigation it was already tried (`what_was_tried`) are the
    same fact a record apart, and a reader matching them up - the model among
    them - should not have to read two spellings.

    Exhaustive on the tag, and with no fallback, for the reason that one is:
    a kind nobody has written words for rendering as its own identifier reads
    as a bug in the page and compiles perfectly.
    """
    match action_type:
        case "revert-feature-flag":
            # "Reverting", as the account's own line says "Reverted". "Putting
            # it back" is what undoing a change is called, and a revert beside
            # its own undo would read as two of one thing.
            return f"reverting {subject}"
        case "restart-service":
            return f"restarting {subject}"
        case "roll-back-deployment":
            return f"rolling {subject} back"
        case "scale-out":
            return f"scaling {subject} out"
        case "pin-autoscaler":
            # Named for what it stops rather than for the field it writes. "Raising
            # a floor" is the mechanism and reads, in a line about a candidate being
            # demoted, as though Argus were adding capacity again - which is the
            # other action and the other mode.
            return f"holding {subject}'s autoscaler still"
        case "discard-cache-entries":
            # Named for what is thrown away rather than for the store it is
            # thrown out of. In a line about a candidate being demoted, "clearing
            # the cache" would read as the whole store going - which is the one
            # thing this action deliberately does not do. And copies, never data:
            # told data was cleared, a model reasons about what is missing from
            # the shop, where the records behind those figures never moved. It has
            # to be able to read what a refuted discard argues - stale copies
            # already thrown away and the figures still disagreeing is evidence
            # against a divergence being the cause.
            return f"discarding {subject}'s stale cached figures"
        case "pin-to-accelerator":
            # Without the card. Both lines that say an action this way are about
            # its identity - what memory reorders by and what a platform cost -
            # and the card is not part of it.
            return f"holding {subject}'s pods to one accelerator card"

    assert_never(action_type)


def what_was_tried(action_type: ActionType, subject: str, *, enabled: bool | None) -> str:
    """An action already taken on this incident and refuted, said for a later
    round of the investigation.

    In the words of the kind of thing it was, through `what_the_action_does`.
    Every attempt was once said as "set <subject> on/off", which is true of a
    flag and false of everything else: told that a heap had been set off, a
    real investigation reasoned about the switch - it proposed that a toggle
    had been flipped, found no record of one, and spent a round of its budget
    on a cause that had never existed. A model reasons about the action it is
    told about, so the line has to describe the action that was taken.

    With the state it was left in, where the attempt had one to leave. A flag
    is reverted by switching it off and a withdrawn fallback by switching it
    on, and a model told only that it was reverted cannot say which state is
    now in effect. `enabled` is the state the attempt set, and is absent for
    every kind with no direction to go in - which is every kind but the flag.
    """
    tried = f"tried {what_the_action_does(action_type, subject)}"

    if enabled is None:
        return tried

    return f"{tried}, leaving it {flag_state_name(enabled=enabled)}"

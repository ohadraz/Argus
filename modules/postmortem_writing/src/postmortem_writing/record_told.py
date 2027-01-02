"""What the record already holds, as the model is told it, so that the write-up
neither says it again nor contradicts it: its action items, what became of the
fix, whom to ask, and the change that set the incident off.
"""

from __future__ import annotations

from fix_contract import NOTHING_RECORDED_AFTER_IT_WAS_OPENED, OpenedPullRequest
from investigation_contract import FailureMode
from postmortem_contract import CitedChange

from postmortem_writing.answer import STILL_AT_RISK_FIELD, WENT_WRONG_FIELD
from postmortem_writing.citations import the_changes_labelled
from postmortem_writing.evidence import IncidentEvidence
from postmortem_writing.measuring import Measurements
from postmortem_writing.nothing import NOTHING
from postmortem_writing.sections import (
    WRITE_THE_FIX_AGAIN,
    record_action_items_of,
    the_owner_item,
    the_unproposed_fix_item,
    trigger_of,
)


def the_record_told(evidence: IncidentEvidence, measured: Measurements) -> list[str]:
    """The record's own action items, and beneath them what each thing the
    document says for itself leaves the write-up not to say."""
    return [
        "",
        "Action items the record already holds:",
        *(_the_record_items(evidence, measured) or [f"  - {NOTHING}"]),
        *([note] if (note := _rewriting_is_left_to_a_person(evidence)) else []),
        *_what_the_record_holds_of_the_fix(evidence.pull_request),
        *_what_the_record_holds_of_a_fix_not_kept(evidence, measured),
        *_what_the_record_holds_of_a_fix_not_proposed(evidence, measured),
        *_what_the_record_holds_of_whom_to_ask(evidence, measured),
        *_what_set_it_off(evidence, measured)
    ]


def _rewriting_is_left_to_a_person(evidence: IncidentEvidence) -> str | None:
    """Beneath the record's action items: that rewriting what the incident
    wrote wrong is a person's to do - or nothing, where the leading candidate is
    not that what was written is wrong. Said whether or not Code-Fix read
    anything: an incident with no reading can list the same thing.

    A write-up listed under what went wrong that only Code-Fix's repair script,
    which nothing had run, mends the totals already written short: a person
    running it is the design, and what is left short is still at risk."""
    leading = evidence.candidates[0] if evidence.candidates else None
    if leading is None or leading.failure_mode != FailureMode.SILENT_DATA_CORRUPTION:
        return None

    return (f"Rewriting what the incident wrote wrong is left to a person by design: say it "
            f"in {STILL_AT_RISK_FIELD} and the action items, never under {WENT_WRONG_FIELD}.")


def _the_record_items(evidence: IncidentEvidence, measured: Measurements) -> list[str]:
    return [f"  - {item.number} ({item.type}, {item.status}): {item.text}"
            for item in record_action_items_of(evidence, measured.back_to_normal_at)]


def _what_the_record_holds_of_the_fix(pull_request: OpenedPullRequest | None) -> list[str]:
    """What Argus did with the fix it proposed, and that nothing after is known.

    Told only "Review and merge the proposed fix", write-ups said the fix passed
    review, and that a gap stayed open until a human reviewed it - neither in the
    record. Nor is the opposite: Argus never reads a pull request after opening
    it, and the incident went to a person with it in hand, so the claim it can
    make is what it did. Both directions are refused, since either one is a state
    nobody read. Told that, a summary said it to its reader, which the document
    already does beside the pull request. And that nothing ran the fix: told only
    it was a draft, a write-up praised it for correcting what it changed.
    Nothing where no pull request was opened.
    """
    if pull_request is None:
        return []

    return [f"{pull_request.name} is a draft Argus opened for a person to review "
            f"and merge. {NOTHING_RECORDED_AFTER_IT_WAS_OPENED}: do not say it "
            f"was reviewed, approved or merged, or that it was not - nor that the "
            f"record holds nothing, which the document says itself. Nothing ran its "
            f"test or its fix: say what it proposes, not that it corrects anything."]


def _what_the_record_holds_of_a_fix_not_kept(evidence: IncidentEvidence,
                                             measured: Measurements) -> list[str]:
    """That Code-Fix kept none of the fix it wrote, and which of the record's
    items writes it again - or nothing, where no fix was written and dropped.

    Said beside the item because write-ups proposed the change outside the
    repository as an item of their own in four of four, and an item holding
    half of what the record's item holds reads as the whole fix.
    """
    if not evidence.fix_needs_code_outside:
        return []

    numbered = {item.text: item.number
                for item in record_action_items_of(evidence, measured.back_to_normal_at)}

    return [f"Code-Fix kept none of the fix it wrote: {numbered[WRITE_THE_FIX_AGAIN]} is "
            f"writing it again, both its change to the repository and the change outside "
            f"it - propose neither again."]


def _what_the_record_holds_of_whom_to_ask(evidence: IncidentEvidence,
                                          measured: Measurements) -> list[str]:
    """That the failure is in a service another company runs, so no code fix
    was looked for, and which of the record's items asks them to restore it -
    or nothing, where no refusal named such a service.

    Said beside the item for the reason a fix not kept is: no check refuses an
    item repeating one the record holds, and a walk that asked Code-Fix
    nothing leaves the write-up no fix to point at instead.
    """
    failed = evidence.whose_service_failed
    if failed is None:
        return []

    numbered = {item.text: item.number
                for item in record_action_items_of(evidence, measured.back_to_normal_at)}

    return [f"{failed.owner} runs {failed.name}, so no code fix was "
            f"looked for: {numbered[the_owner_item(failed)]} asks them to "
            f"restore it - propose no item of your own for it."]


def _what_the_record_holds_of_a_fix_not_proposed(evidence: IncidentEvidence,
                                                 measured: Measurements) -> list[str]:
    """That Code-Fix wrote a fix it could propose nowhere, and which of the
    record's items proposes it - or nothing, where no such fix was written.

    Said beside the item for the reason a fix not kept is: no check refuses an
    item repeating one the record holds.
    """
    item = the_unproposed_fix_item(evidence)
    reading = evidence.code_reading

    if item is None or reading is None:
        return []

    numbered = {each.text: each.number
                for each in record_action_items_of(evidence, measured.back_to_normal_at)}

    if reading.branch_written is None:
        return [f"Code-Fix could not put the fix it wrote on a branch: {numbered[item]} is "
                f"writing it again - do not propose it again."]

    return [f"Code-Fix could not propose the fix it wrote: {numbered[item]} is opening its "
            f"pull request from {reading.branch_written} - do not propose it again."]


def _what_set_it_off(evidence: IncidentEvidence, measured: Measurements) -> list[str]:
    """Which change the document states set the incident off - or nothing,
    where it states none.

    Told only that "the document states the trigger itself", write-ups still
    opened the root cause with the change: nothing they were shown said which
    change the document names, so the sentence pointed at nothing. Named, and
    nothing more: a root cause naming the change on its way to the mechanism
    is right, and "do not open with it" contradicted the brief's own account of
    what the root cause is.
    """
    trigger = trigger_of(evidence, measured)
    if trigger is None:
        return []

    change = the_change_that_set_it_off(evidence, measured)
    named = (f"the change [{change.label}]" if change is not None
             else _the_move_of(trigger.subject, trigger.from_state, trigger.to_state))
    suspected = " - suspected, not confirmed" if trigger.suspected else ""

    return [f"The document already states what set it off, in a section of its own: "
            f"{named}{suspected}."]


def _the_move_of(subject: str, from_state: str | None, to_state: str | None) -> str:
    """A trigger no change read dates, said as the move its candidate names -
    as the document's Trigger section says it, an end nobody recorded as
    unknown. It always names one end: a trigger nothing moved and nothing read
    dates is no trigger (`trigger_of`)."""
    return f"{subject} went from {from_state or 'unknown'} to {to_state or 'unknown'}"


def the_change_that_set_it_off(evidence: IncidentEvidence,
                               measured: Measurements) -> CitedChange | None:
    """The change read that the document states set the incident off, under
    the label the model is shown it by - the deploy that carried it where one
    did, and the change dating the trigger otherwise. `None` where no trigger
    was established, or none of the changes read is it.

    Public because the answer is held to it (`conversation`): a root cause
    naming that deploy's revision says the trigger again.
    """
    trigger = trigger_of(evidence, measured)
    if trigger is None:
        return None

    label = trigger.carried_by or trigger.dated_by
    if label is None:
        return None

    return next((cited for cited in the_changes_labelled(evidence) if cited.label == label), None)

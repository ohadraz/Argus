from __future__ import annotations

from datetime import datetime
from typing import Any, cast
from unittest.mock import MagicMock

from argus_testkit import Assertion
from incident_events import ActionTaken, Actor, AgentInvoked, IncidentEvent
from investigation_contract import Hypothesis
from mitigation import Action, AttemptAnswer, Course, HandedOver, Reached, Resuming
from mitigation.autonomy import Admitted
from mitigation_contract import (
    ActionProgress,
    CandidateResult,
    Outcome,
    Planned,
    Refusal,
    UndoDescriptor,
    Verdict,
)


def the_verdict_is(verdict: Verdict) -> Assertion[Outcome]:
    def assertion(outcome: Outcome) -> bool:
        if outcome.verdict is not verdict:
            raise AssertionError(
                f"Expected a verdict of [{verdict}], got [{outcome.verdict}]."
            )

        return True

    return assertion


def nothing_was_proposed() -> Assertion[Action | Refusal]:
    """That the agent found nothing worth doing, rather than something wrong.

    A refusal is a real answer here and not an absence of one: a hypothesis this
    tier has no action for is a hypothesis it declines, and says why. Which reason
    it gives is asked where that is the subject, by name.
    """
    def assertion(answered: Action | Refusal) -> bool:
        if not isinstance(answered, Refusal):
            raise AssertionError(f"Expected no action to be proposed, got [{answered}].")

        return True

    return assertion


def the_verdict_reached_is(expected: Verdict) -> Assertion[AttemptAnswer]:
    """The attempt came to `expected` - a verdict, rather than an incident
    handed over."""
    def assertion(answer: AttemptAnswer) -> bool:
        if not isinstance(answer, Reached):
            raise AssertionError(
                f"Expected the attempt to reach [{expected}], it handed the incident "
                f"over: [{answer}]."
            )

        if answer.verdict != expected:
            raise AssertionError(
                f"Expected the attempt to reach [{expected}], it reached [{answer.verdict}]."
            )

        return True

    return assertion


def the_incident_was_escalated() -> Assertion[AttemptAnswer]:
    """Nothing was measured, or nothing can be: the attempt handed the incident
    over, or reached the verdict that says so - either one the walk escalates
    on - and said why, the one place a reader gets the reason."""
    def assertion(answer: AttemptAnswer) -> bool:
        if isinstance(answer, Reached) and answer.verdict != Verdict.ESCALATED:
            raise AssertionError(
                f"Expected the attempt to hand the incident over, it reached "
                f"[{answer.verdict}]."
            )

        if not answer.detail:
            raise AssertionError("Expected the attempt to say why it escalated, it said "
                                 "nothing.")

        return True

    return assertion


def it_was_handed_over_because(expected: str) -> Assertion[AttemptAnswer]:
    """The attempt handed the incident to a person, saying `expected`."""
    def assertion(answer: AttemptAnswer) -> bool:
        if not isinstance(answer, HandedOver):
            raise AssertionError(
                f"Expected the attempt to hand the incident over saying [{expected}], it "
                f"reached [{answer}]."
            )

        if answer.detail != expected:
            raise AssertionError(
                f"Expected the attempt to hand the incident over saying [{expected}], it "
                f"said [{answer.detail}]."
            )

        return True

    return assertion


def the_answer_says(expected: str) -> Assertion[AttemptAnswer]:
    """What a person reading the incident is told about the attempt."""
    def assertion(answer: AttemptAnswer) -> bool:
        if answer.detail != expected:
            raise AssertionError(
                f"Expected the attempt to say [{expected}], it said [{answer.detail}]."
            )

        return True

    return assertion


def the_course_taken_was(expected: Course) -> Assertion[AttemptAnswer]:
    """Which course the attempt took to its answer - what the walk says it by."""
    def assertion(answer: AttemptAnswer) -> bool:
        if answer.course != expected:
            raise AssertionError(
                f"Expected the attempt to have taken the course [{expected}], it took "
                f"[{answer.course}]."
            )

        return True

    return assertion


def no_moment_of_change_is_reported() -> Assertion[AttemptAnswer]:
    """A verdict telling the walk outright that no change was made: a field
    the walk is told nothing of keeps whatever an earlier round put there, and
    a later round would be told this attempt was made at the moment the last
    one was."""
    def assertion(answer: AttemptAnswer) -> bool:
        if not isinstance(answer, Reached):
            raise AssertionError(
                f"Expected a verdict saying no change was made, the attempt handed the "
                f"incident over: [{answer}]."
            )

        if answer.acted_at is not None:
            raise AssertionError(
                f"Expected the walk told no change was made, it was told [{answer.acted_at}]."
            )

        return True

    return assertion


def happened_in_order[R](happened: list[str], expected: list[str]) -> Assertion[R]:
    def assertion(dont_care_result: R) -> bool:
        if happened != expected:
            raise AssertionError(f"Expected {expected} in that order, got {happened}.")

        return True

    return assertion


def was_asked(port: MagicMock, expected: list[Any]) -> Assertion[object]:
    def check(_: object) -> bool:
        if port.call_args_list != expected:
            raise AssertionError(f"Expected it asked as {expected}, got {port.call_args_list}.")

        return True

    return check


def it_was_taken_as_the_admission_of(action: Action,
                                     take: MagicMock) -> Assertion[AttemptAnswer]:
    def assertion(dont_care_answer: AttemptAnswer) -> bool:
        if not take.called:
            raise AssertionError(f"Expected [{action}] to be taken, nothing was.")

        handed = take.call_args.args[0]

        if not isinstance(handed, Admitted) or handed.action != action:
            raise AssertionError(
                f"Expected the agent to be handed the admission of [{action}], it was "
                f"handed a [{type(handed).__name__}]: [{handed}]."
            )

        return True

    return assertion


def the_action_was_taken_on(plan: Planned[Any] | None,
                            take: MagicMock) -> Assertion[AttemptAnswer]:
    def assertion(dont_care_answer: AttemptAnswer) -> bool:
        if not take.called:
            raise AssertionError(f"Expected the action taken on [{plan}], it was not taken.")

        # Said outright, `None` included: an action with no plan is handed none,
        # rather than left to a default nobody chose.
        if "plan" not in take.call_args.kwargs:
            raise AssertionError(
                f"Expected the action taken on the plan [{plan}], it was handed no plan "
                f"at all: {take.call_args}."
            )

        handed = take.call_args.kwargs["plan"]
        if handed != plan:
            raise AssertionError(
                f"Expected the action taken on the plan [{plan}], it was taken on "
                f"[{handed}]."
            )

        return True

    return assertion


def the_action_was_dated_from(moment: datetime, take: MagicMock) -> Assertion[AttemptAnswer]:
    """The action was taken dated from `moment` - what the wait ends the minutes
    it asks whether the incident was ever watched in at."""
    def assertion(dont_care_answer: AttemptAnswer) -> bool:
        if not take.called:
            raise AssertionError(f"Expected the action dated from [{moment}], it was not taken.")

        handed = take.call_args.kwargs.get("acted_from")
        if handed != moment:
            raise AssertionError(
                f"Expected the action dated from [{moment}], it was dated from [{handed}]."
            )

        return True

    return assertion


def the_action_was_not_taken(take: MagicMock) -> Assertion[object]:
    def assertion(dont_care_result: object) -> bool:
        if take.called:
            raise AssertionError(
                f"Expected the action not to be taken, it was taken with "
                f"{take.call_args}."
            )

        return True

    return assertion


def the_agents_invoked_were(expected: list[Actor],
                            published: list[IncidentEvent]) -> Assertion[object]:
    """Every agent the attempt said it called in, in the order it said so.

    Whole rather than `in`, so an agent announced twice is two lines on the
    incident's timeline and fails here.
    """
    def assertion(dont_care_result: object) -> bool:
        invoked = [event.agent for event in published if isinstance(event, AgentInvoked)]
        if invoked != expected:
            raise AssertionError(
                f"Expected {expected} to have been announced as called in, got {invoked}."
            )

        return True

    return assertion


def the_actions_announced(ledger: MagicMock) -> list[ActionTaken]:
    """Each line saying a change was made, as the ledger was handed it with the
    row it was to be kept with."""
    return [call.kwargs["narrating"] for call in ledger.mark_performed.call_args_list]


def no_action_was_announced(ledger: MagicMock) -> Assertion[AttemptAnswer]:
    """Neither with its row nor as the claim was settled."""
    def assertion(dont_care_answer: AttemptAnswer) -> bool:
        announced = the_actions_announced(ledger)
        announced += [call.kwargs["untold"] for call in ledger.settle.call_args_list
                      if call.kwargs["untold"] is not None]
        if announced:
            raise AssertionError(f"Expected no action announced for an attempt that ended "
                                 f"before its write, got {announced}.")

        return True

    return assertion


def no_verdict_was_written(ledger: MagicMock) -> Assertion[AttemptAnswer]:
    """Neither the claim's verdict nor the candidate's: nothing was judged, and
    nothing is known to have been done."""
    def assertion(dont_care_answer: AttemptAnswer) -> bool:
        written = {"the claim's verdict": ledger.settle.call_args_list,
                   "the candidate's own result": ledger.pass_over.call_args_list}
        written = {what: calls for what, calls in written.items() if calls}

        if written:
            raise AssertionError(f"Expected no verdict written, and it was: {written}.")

        return True

    return assertion


def nothing_was_settled[R](ledger: MagicMock) -> Assertion[R]:
    """No claim was settled - whether the attempt ended before it had a verdict
    to settle on, or its run was lost under it."""
    def assertion(dont_care_result: R) -> bool:
        if ledger.settle.called:
            raise AssertionError(
                f"Expected no claim settled, one was settled with "
                f"{ledger.settle.call_args}."
            )

        return True

    return assertion


def the_claim_was_advanced_to[R](expected: ActionProgress,
                                 incident_id: str,
                                 hypothesis: Hypothesis,
                                 ledger: MagicMock,
                                 undo_descriptor: UndoDescriptor | None = None,
                                 performed_at: datetime | None = None
                                 ) -> Assertion[R]:
    """The claim on this incident's candidate moved on once, to `expected`,
    carrying `undo_descriptor` - and made at `performed_at`, where a case is
    about the moment; a case that is not compares everything else. What the line
    that goes with a change made says is `the_actions_announced`'s.

    Both moves are read, whichever is expected, so a claim moved on twice - or
    once the wrong way - fails here."""
    def assertion(dont_care_result: R) -> bool:
        made = [(ActionProgress.PERFORMED, call.args,
                 {name: value for name, value in call.kwargs.items()
                  if name != "narrating"
                  and (performed_at is not None or name != "performed_at")})
                for call in ledger.mark_performed.call_args_list]
        made += [(ActionProgress.UNKNOWN, call.args, dict(call.kwargs))
                 for call in ledger.mark_unaccounted.call_args_list]
        wanted_keywords: dict[str, object] = {"hypothesis_id": hypothesis.id,
                                              "undo_descriptor": undo_descriptor}
        if performed_at is not None:
            wanted_keywords["performed_at"] = performed_at
        wanted = [(expected, (incident_id,), wanted_keywords)]
        if made != wanted:
            raise AssertionError(f"Expected the claim moved on once, to [{expected}] "
                                 f"carrying [{undo_descriptor}], got {made}.")

        return True

    return assertion


def what_the_claim_was_settled_as(ledger: MagicMock) -> Outcome:
    """What the attempt said came of its action, as the ledger was handed it."""
    return cast(Outcome, the_settlement(ledger)["settled"])


def the_settlement(ledger: MagicMock) -> dict[str, Any]:
    """What the claim was settled with - a failed expectation, rather than an
    `AttributeError` that stops every assertion after it, where it never was."""
    if ledger.settle.call_args is None:
        raise AssertionError("Expected the claim to be settled, it never was.")

    return dict(ledger.settle.call_args.kwargs)


def the_settlement_tells_of_the_change_the_claim_was_not_told_of(
        ledger: MagicMock) -> Assertion[AttemptAnswer]:
    """The very line the ledger could not write with the claim: one saying the
    same under another id would be told twice where the first stood after all."""
    def assertion(dont_care_answer: AttemptAnswer) -> bool:
        not_written, told = the_actions_announced(ledger), the_settlement(ledger)["untold"]

        if [told] != not_written:
            raise AssertionError(f"Expected the settlement told the one line the claim was "
                                 f"not, {not_written}, got [{told}].")

        return True

    return assertion


def the_settlement_tells_of_no_change(ledger: MagicMock) -> Assertion[AttemptAnswer]:
    def assertion(dont_care_answer: AttemptAnswer) -> bool:
        told = the_settlement(ledger)["untold"]

        if told is not None:
            raise AssertionError(f"Expected the settlement to tell of no change, got [{told}].")

        return True

    return assertion


def the_action_row_records_whether_it_was_performed(*, expected: bool,
                                                    ledger: MagicMock
                                                    ) -> Assertion[AttemptAnswer]:
    def assertion(dont_care_answer: AttemptAnswer) -> bool:
        recorded = what_the_claim_was_settled_as(ledger).performed
        if recorded is not expected:
            raise AssertionError(
                f"Expected the action row to record performed as {expected}, it "
                f"recorded {recorded}."
            )

        return True

    return assertion


def the_action_row_records_whether_what_it_left_is_known(*, expected: bool,
                                                         ledger: MagicMock
                                                         ) -> Assertion[AttemptAnswer]:
    def assertion(dont_care_answer: AttemptAnswer) -> bool:
        recorded = what_the_claim_was_settled_as(ledger).left_behind_known
        if recorded is not expected:
            raise AssertionError(
                f"Expected the action row to record what the attempt left behind as "
                f"{'known' if expected else 'not known'}, it recorded "
                f"left_behind_known={recorded}."
            )

        return True

    return assertion


def the_action_row_records_the_way_back(expected: UndoDescriptor | None,
                                        ledger: MagicMock) -> Assertion[AttemptAnswer]:
    def assertion(dont_care_answer: AttemptAnswer) -> bool:
        recorded = what_the_claim_was_settled_as(ledger).undo_descriptor
        if recorded != expected:
            raise AssertionError(
                f"Expected the action row to record {expected}, it recorded "
                f"{recorded}."
            )

        return True

    return assertion


def the_action_row_records_the_outcome(expected: str,
                                       ledger: MagicMock) -> Assertion[AttemptAnswer]:
    def assertion(dont_care_answer: AttemptAnswer) -> bool:
        recorded = what_the_claim_was_settled_as(ledger).verdict
        if recorded != expected:
            raise AssertionError(
                f"Expected the action row to record [{expected}], it recorded "
                f"[{recorded}]."
            )

        return True

    return assertion


def the_verdict_s_line_says_why_it_was_not_performed(reason: str,
                                                     ledger: MagicMock
                                                     ) -> Assertion[AttemptAnswer]:
    def assertion(dont_care_answer: AttemptAnswer) -> bool:
        said = the_settlement(ledger)["narrating"].not_performed_because

        if said != reason:
            raise AssertionError(
                f"Expected the verdict's line to say it was not performed because "
                f"[{reason}], it said [{said}]."
            )

        return True

    return assertion


def _what_candidates_learnt(ledger: MagicMock) -> list[tuple[str, CandidateResult]]:
    """Every result the ledger was handed for a candidate, beside whose it is:
    the ones a settlement carried, then the ones a refusal passed over."""
    settled = [(call.kwargs["hypothesis_id"], call.kwargs["learnt"])
               for call in ledger.settle.call_args_list
               if call.kwargs["learnt"] is not None]
    passed_over = [(call.args[0],
                    CandidateResult(tested=False, result=call.kwargs["because"]))
                   for call in ledger.pass_over.call_args_list]

    return settled + passed_over


def the_candidate_was_left_untested_because(candidate: Hypothesis,
                                            reason: str,
                                            ledger: MagicMock
                                            ) -> Assertion[AttemptAnswer]:
    def assertion(dont_care_answer: AttemptAnswer) -> bool:
        recorded = _what_candidates_learnt(ledger)
        expected = [(candidate.id, CandidateResult(tested=False, result=reason))]

        if recorded != expected:
            raise AssertionError(
                f"Expected the candidate recorded once as untested because [{reason}], "
                f"it was recorded as {recorded}."
            )

        return True

    return assertion


def the_candidate_was_tested_and_settled(candidate: Hypothesis,
                                         verdict: str,
                                         ledger: MagicMock
                                         ) -> Assertion[AttemptAnswer]:
    def assertion(dont_care_answer: AttemptAnswer) -> bool:
        recorded = _what_candidates_learnt(ledger)
        expected = [(candidate.id, CandidateResult(tested=True, result=verdict))]

        if recorded != expected:
            raise AssertionError(
                f"Expected the candidate recorded once as tested, with [{verdict}], it "
                f"was recorded as {recorded}."
            )

        return True

    return assertion


def nothing_was_read_of_the_estate(estate: Resuming) -> Assertion[object]:
    """Neither asked whether the change was made or still stands, nor watched,
    nor put back: the row already says all a resumed attempt can do with it."""
    def assertion(dont_care_result: object) -> bool:
        asked = {name: cast(MagicMock, getattr(estate, name)).call_args_list
                 for name in ("whether_it_was_made", "still_argus_s", "watch", "settle")
                 if cast(MagicMock, getattr(estate, name)).called}

        if asked:
            raise AssertionError(f"Expected nothing read of the estate or done, got {asked}.")

        return True

    return assertion

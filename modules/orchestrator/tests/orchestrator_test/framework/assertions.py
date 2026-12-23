from __future__ import annotations

from datetime import datetime
from typing import Any, cast
from unittest.mock import MagicMock, call

from argus_testkit import Assertion, Kept
from core.models import Actor, Hypothesis
from core.replay import CallType, Replay, ReplayEntry
from incident_events import ActionTaken, AgentInvoked, IncidentEvent
from mitigation.autonomy import Admitted
from mitigation_contract import Action, ActionProgress, Planned, UndoDescriptor
from orchestrator.walk import ports
from orchestrator.walk.deltas import StateDelta
from orchestrator.walk.state import Ending, Escalated, IncidentState
from pydantic import BaseModel

from orchestrator_test.framework.builders import mocked

# What a case files through the receipts a collaborator was handed, to see
# where they lead: a tool, and nothing it asked or was told.
A_PROBE = "a-probe"


def assert_that[A](actual: A) -> _AssertThat[A]:
    return _AssertThat(actual)


class _AssertThat[A]:
    def __init__(self, actual: A) -> None:
        self._actual = actual

    def was_called_with[R](self, *args: object, **kwargs: object) -> Assertion[R]:
        mock = cast(MagicMock, self._actual)

        def assertion(_result: R) -> bool:
            expected = call(*args, **kwargs)

            if mock.call_args is None:
                raise AssertionError(f"Expected a call [{expected}], got none.")

            if mock.call_args != expected:
                raise AssertionError(f"Expected the last call [{expected}], "
                                     f"got [{mock.call_args}].")

            return True

        return assertion


def the_result_is[R](expected: R) -> Assertion[R]:
    """What `when` produced, whole."""
    def assertion(result: R) -> bool:
        if result != expected:
            raise AssertionError(f"Expected the result [{expected}], got [{result}].")

        return True

    return assertion


def the_result_at(field: str, is_: object) -> Assertion[BaseModel]:
    """One field of what `when` produced.

    A field rather than a key: a node answers with a `StateDelta` now, and the
    mapping this used to index is what the graph is handed rather than what a
    node returns. Typed as the model it reads, so the next thing to change
    shape fails here instead of at run time - subscripting a `Mapping[str, Any]`
    is something mypy will believe of anything.
    """
    def assertion(result: BaseModel) -> bool:
        actual = getattr(result, field)

        if actual != is_:
            raise AssertionError(f"Expected the result's [{field}] to be [{is_}], got [{actual}].")

        return True

    return assertion


def the_route_is(expected: str) -> Assertion[str]:
    """Where the walk goes next, named rather than compared.

    A plain string equality, so `the_answer_was` would do the checking - but
    what a reader of `.then(the_route_is("mitigate"))` needs to know is that
    the subject is the route, and that is the half a generic equality drops.
    """
    def assertion(route: str) -> bool:
        if route != expected:
            raise AssertionError(f"Expected the route [{expected}], got [{route}].")

        return True

    return assertion


def the_updates_carry(field: str, expected: object) -> Assertion[StateDelta]:
    """One field of what a node asked the graph to change.

    Whether the field was *set* is asked before what it holds, because a delta
    is partial by design: a node that never mentioned a field and a node that
    set it to its default are different instructions, and only the first leaves
    the graph's existing value alone. Comparing values alone would read them as
    the same.
    """
    def assertion(updates: StateDelta) -> bool:
        if field not in updates.model_fields_set:
            raise AssertionError(
                f"Expected the updates to carry [{field}], they carry "
                f"{sorted(updates.model_fields_set)}."
            )

        if getattr(updates, field) != expected:
            raise AssertionError(
                f"Expected [{field}] to be [{expected}], it was "
                f"[{getattr(updates, field)}]."
            )

        return True

    return assertion


def it_was_handed_the_receipts_of(state: IncidentState,
                                  collaborator: MagicMock,
                                  receipts: Kept[ReplayEntry]) -> Assertion[StateDelta]:
    """That `collaborator` was asked, and every time handed receipts filing
    into the walk's recorder under this incident - seen by filing one through
    each and reading where it went."""
    def assertion(dont_care_result: StateDelta) -> bool:
        handed = [asked.kwargs.get("replay") for asked in collaborator.call_args_list]

        if not handed or not all(isinstance(one, Replay) for one in handed):
            raise AssertionError(f"Expected every call handed receipts, got {handed}.")

        already = len(receipts.taken)
        for one in handed:
            cast(Replay, one).record(call_type=CallType.MCP, target=A_PROBE,
                                     request={}, response={})
        filed = [entry.incident_id for entry in receipts.taken[already:]]

        if filed != [state.incident_id] * len(handed):
            raise AssertionError(
                f"Expected the receipts handed to file under [{state.incident_id}] into "
                f"the walk's recorder, they filed {filed}."
            )

        return True

    return assertion


def happened_in_order[R](happened: list[str], expected: list[str]) -> Assertion[R]:
    def assertion(dont_care_result: R) -> bool:
        if happened != expected:
            raise AssertionError(f"Expected {expected} in that order, got {happened}.")

        return True

    return assertion


def it_was_taken_as_the_admission_of(action: Action, take: MagicMock) -> Assertion[StateDelta]:
    def assertion(dont_care_result: StateDelta) -> bool:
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
                            take: MagicMock) -> Assertion[StateDelta]:
    def assertion(dont_care_result: StateDelta) -> bool:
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


def the_action_was_dated_from(moment: datetime, take: MagicMock) -> Assertion[StateDelta]:
    """The action was taken dated from `moment` - what the wait ends the minutes
    it asks whether the incident was ever watched in at."""
    def assertion(dont_care_result: StateDelta) -> bool:
        if not take.called:
            raise AssertionError(f"Expected the action dated from [{moment}], it was not taken.")

        handed = take.call_args.kwargs.get("acted_from")
        if handed != moment:
            raise AssertionError(
                f"Expected the action dated from [{moment}], it was dated from [{handed}]."
            )

        return True

    return assertion


def the_sentence_said_is(expected: str) -> Assertion[StateDelta]:
    """The sentence the step's account carries - where a reader of an
    escalation gets its reason, the walk keeping none."""
    def assertion(updates: StateDelta) -> bool:
        said = updates.narration.said() if updates.narration is not None else None
        if said != expected:
            raise AssertionError(
                f"Expected the step to say [{expected}], it said [{said}]."
            )

        return True

    return assertion


def the_ending_reported_is(expected: Ending | None) -> Assertion[StateDelta]:
    def assertion(updates: StateDelta) -> bool:
        if updates.ending != expected:
            raise AssertionError(
                f"Expected the walk's ending [{expected!r}], the step reported "
                f"[{updates.ending!r}]."
            )

        return True

    return assertion


def the_walk_goes_on() -> Assertion[StateDelta]:
    """No ending reported: the verdict leaves the walk to its next candidate,
    and the row is what says which verdict it was."""
    return the_ending_reported_is(None)


def the_agents_invoked_were(expected: list[Actor],
                            published: list[IncidentEvent]) -> Assertion[object]:
    """Every agent the walk said it called in, in the order it said so.

    Whole rather than `in`, so an agent announced twice is two lines on the
    incident's timeline and fails here.
    """
    def assertion(dont_care_result: object) -> bool:
        invoked = [event.agent for event in published if isinstance(event, AgentInvoked)]
        if invoked != expected:
            raise AssertionError(
                f"Expected {expected} to have been announced as called in, got {invoked}"
            )

        return True

    return assertion


def no_action_was_announced(published: list[IncidentEvent]) -> Assertion[StateDelta]:
    def assertion(dont_care_result: StateDelta) -> bool:
        announced = [event for event in published if isinstance(event, ActionTaken)]
        if announced:
            raise AssertionError(f"Expected no action announced for an attempt that ended "
                                 f"before its write, got {announced}.")

        return True

    return assertion


def the_walk_carries_no_moment_of_change() -> Assertion[StateDelta]:
    """Told outright, rather than left unset: a field a node leaves unset keeps
    whatever an earlier round put there, and a later round would be told this
    attempt was made at the moment the last one was."""
    def assertion(updates: StateDelta) -> bool:
        told = updates.model_dump(exclude_unset=True)
        if "acted_at" not in told or told["acted_at"] is not None:
            raise AssertionError(f"Expected the walk told no change was made, it was told "
                                 f"[{told.get('acted_at', 'nothing at all')}].")

        return True

    return assertion


def the_incident_was_escalated() -> Assertion[StateDelta]:
    """Nothing was measured and nothing can be: the step reports the ending
    that says so - escalated, which `status_after` derives the status from - and
    says why, the one place a reader gets the reason."""
    def assertion(updates: StateDelta) -> bool:
        said = updates.narration.said() if updates.narration is not None else None

        if not isinstance(updates.ending, Escalated):
            raise AssertionError(
                f"Expected the step to report the walk escalated, it reported "
                f"[{updates.ending!r}]."
            )

        if not said:
            raise AssertionError("Expected the step to say why it escalated, it said nothing.")

        return True

    return assertion


def no_verdict_was_written(complete_action: MagicMock,
                           record_outcome: MagicMock) -> Assertion[StateDelta]:
    """Neither the claim's verdict nor the candidate's: nothing was judged, and
    nothing is known to have been done."""
    def assertion(dont_care_result: StateDelta) -> bool:
        written = {"the claim's verdict": complete_action.call_args_list,
                   "the candidate's outcome": record_outcome.call_args_list}
        written = {what: calls for what, calls in written.items() if calls}

        if written:
            raise AssertionError(f"Expected no verdict written, and it was: {written}")

        return True

    return assertion


def no_action_row_was_completed(complete_action: MagicMock) -> Assertion[Exception | None]:
    def assertion(dont_care_error: Exception | None) -> bool:
        if complete_action.called:
            raise AssertionError(
                f"Expected no action row completed for a lost run, one was completed with "
                f"{complete_action.call_args}."
            )

        return True

    return assertion


def the_walk_says(expected: str) -> Assertion[StateDelta]:
    """What a person reading the incident is told about the attempt."""
    def assertion(updates: StateDelta) -> bool:
        said = updates.narration.detail if updates.narration is not None else None
        if said != expected:
            raise AssertionError(f"Expected the walk to say [{expected}], it said [{said}].")

        return True

    return assertion


def the_claim_was_advanced_to[R](expected: ActionProgress,
                                 state: IncidentState,
                                 advance_action: MagicMock,
                                 undo_descriptor: UndoDescriptor | None = None,
                                 performed_at: datetime | None = None
                                 ) -> Assertion[R]:
    """The claim on this incident's candidate moved on once, to `expected`,
    carrying `undo_descriptor` - and made at `performed_at`, where a case is
    about the moment; a case that is not compares everything else."""
    def assertion(dont_care_result: R) -> bool:
        if state.cursor.hypothesis is None:
            raise AssertionError("Expected the incident's cursor on a hypothesis, got none.")

        made = [(call.args,
                 {name: value for name, value in call.kwargs.items()
                  if performed_at is not None or name != "performed_at"})
                for call in advance_action.call_args_list]
        wanted_keywords: dict[str, object] = {"hypothesis_id": state.cursor.hypothesis.id,
                                              "to": expected,
                                              "undo_descriptor": undo_descriptor}
        if performed_at is not None:
            wanted_keywords["performed_at"] = performed_at
        wanted = [((state.incident_id,), wanted_keywords)]
        if made != wanted:
            raise AssertionError(f"Expected the claim moved on once, to [{expected}] "
                                 f"carrying [{undo_descriptor}], got {made}.")

        return True

    return assertion


def the_action_row_records_whether_it_was_performed(*, expected: bool,
                                                    complete_action: MagicMock
                                                    ) -> Assertion[StateDelta]:
    def assertion(dont_care_result: StateDelta) -> bool:
        recorded = the_completion(complete_action)["performed"]
        if recorded is not expected:
            raise AssertionError(
                f"Expected the action row to record performed as {expected}, it "
                f"recorded {recorded}."
            )

        return True

    return assertion


def the_action_row_records_whether_what_it_left_is_known(*, expected: bool,
                                                         complete_action: MagicMock
                                                         ) -> Assertion[StateDelta]:
    def assertion(dont_care_result: StateDelta) -> bool:
        recorded = the_completion(complete_action)["left_behind_known"]
        if recorded is not expected:
            raise AssertionError(
                f"Expected the action row to record what the attempt left behind as "
                f"{'known' if expected else 'not known'}, it recorded "
                f"left_behind_known={recorded}."
            )

        return True

    return assertion


def the_action_row_records_the_way_back(expected: UndoDescriptor | None,
                                        complete_action: MagicMock
                                        ) -> Assertion[StateDelta]:
    def assertion(dont_care_result: StateDelta) -> bool:
        recorded = the_completion(complete_action)["undo_descriptor"]
        if recorded != expected:
            raise AssertionError(
                f"Expected the action row to record {expected}, it recorded "
                f"{recorded}."
            )

        return True

    return assertion


def the_action_row_records_the_outcome(expected: str,
                                       complete_action: MagicMock
                                       ) -> Assertion[StateDelta]:
    def assertion(dont_care_result: StateDelta) -> bool:
        recorded = the_completion(complete_action)["outcome"]
        if recorded != expected:
            raise AssertionError(
                f"Expected the action row to record [{expected}], it recorded "
                f"[{recorded}]."
            )

        return True

    return assertion


def the_candidate_was_left_untested_because(candidate: Hypothesis,
                                            reason: str,
                                            record_outcome: MagicMock
                                            ) -> Assertion[StateDelta]:
    def assertion(dont_care_result: StateDelta) -> bool:
        recorded = [(call.args[0], call.kwargs) for call in record_outcome.call_args_list]
        expected = [(candidate.id, {"tested": False, "result": reason})]

        if recorded != expected:
            raise AssertionError(
                f"Expected the candidate recorded once as untested because [{reason}], "
                f"it was recorded as {recorded}."
            )

        return True

    return assertion


def the_verdict_s_line_says_why_it_was_not_performed(reason: str,
                                                     complete_action: MagicMock
                                                     ) -> Assertion[StateDelta]:
    def assertion(dont_care_result: StateDelta) -> bool:
        said = the_completion(complete_action)["narrating"].not_performed_because

        if said != reason:
            raise AssertionError(
                f"Expected the verdict's line to say it was not performed because "
                f"[{reason}], it said [{said}]."
            )

        return True

    return assertion


def the_candidate_was_tested_and_settled(candidate: Hypothesis,
                                         verdict: str,
                                         record_outcome: MagicMock
                                         ) -> Assertion[StateDelta]:
    def assertion(dont_care_result: StateDelta) -> bool:
        recorded_about = record_outcome.call_args.args[0]
        if recorded_about != candidate.id:
            raise AssertionError(
                f"Expected the outcome to be about [{candidate.id}], it was "
                f"about [{recorded_about}]."
            )

        recorded = record_outcome.call_args.kwargs
        if recorded["tested"] is not True:
            raise AssertionError(
                "Expected the candidate to be recorded as having been tested."
            )

        if recorded["result"] != verdict:
            raise AssertionError(
                f"Expected the candidate to record [{verdict}], it recorded "
                f"[{recorded['result']}]."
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


def the_completion(complete_action: MagicMock) -> dict[str, Any]:
    """What the action row was completed with - a failed expectation, rather than
    an `AttributeError` that stops every assertion after it, where it never
    was."""
    if complete_action.call_args is None:
        raise AssertionError("Expected the action row to be completed, it never was.")

    return dict(complete_action.call_args.kwargs)


def nothing_was_completed(complete_action: MagicMock) -> Assertion[StateDelta]:
    def assertion(dont_care_result: StateDelta) -> bool:
        if complete_action.called:
            raise AssertionError(
                f"Expected no action row to be completed, one was completed with "
                f"{complete_action.call_args}."
            )

        return True

    return assertion


def nothing_was_read_of_the_estate(resuming: ports.Resuming) -> Assertion[object]:
    """Neither asked whether the change was made or still stands, nor watched,
    nor put back: the row already says all a resumed walk can do with it."""
    def assertion(dont_care_result: object) -> bool:
        asked = {name: mocked(getattr(resuming, name)).call_args_list
                 for name in ("whether_it_was_made", "still_argus_s", "watch", "settle")
                 if mocked(getattr(resuming, name)).called}

        if asked:
            raise AssertionError(f"Expected nothing read of the estate or done, got {asked}.")

        return True

    return assertion

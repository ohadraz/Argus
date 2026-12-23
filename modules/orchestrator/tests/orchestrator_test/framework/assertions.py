from __future__ import annotations

from typing import cast
from unittest.mock import MagicMock, call

from argus_testkit import Assertion, Kept
from core.models import Actor
from core.replay import CallType, Replay, ReplayEntry
from incident_events import AgentInvoked, IncidentEvent
from orchestrator.walk.deltas import StateDelta
from orchestrator.walk.state import Ending, IncidentState
from pydantic import BaseModel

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

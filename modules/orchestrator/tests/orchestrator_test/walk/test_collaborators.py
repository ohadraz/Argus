"""Everything a walk is supplied with, and that none of it supplies itself.

The records are the walk's whole contract with the process running it, so what
they must never do is fill a gap on their own: a collaborator a test forgot to
name would be one a record quietly reached for, and the real one is the
Anthropic-backed investigator.

Nor may two of them hold one collaborator: each could then be bound to
something else, and two steps of one walk would publish to different places.
"""

from __future__ import annotations

import dataclasses
from collections import defaultdict
from dataclasses import MISSING
from typing import Any, get_type_hints

import pytest
from argus_testkit import Assertion, Scenario
from orchestrator.walk.collaborators import Collaborators

# Read off `Collaborators` rather than listed, so a record added later is held
# to the same.
THE_RECORDS_IT_HOLDS: list[type[Any]] = list(get_type_hints(Collaborators).values())


@pytest.mark.unit
@pytest.mark.parametrize("the_record", [Collaborators, *THE_RECORDS_IT_HOLDS],
                         ids=lambda record: record.__name__)
def test_no_collaborator_may_be_left_out(the_record: type[Any]) -> None:
    # A default would be the real Anthropic-backed investigator quietly reached
    # by a test that forgot to name one, and forgetting is what these records
    # exist to make impossible. Asserted against each record whole, so a
    # collaborator added later with a convenient default is caught the day it
    # lands rather than by the run that spends money.
    Scenario() \
        .given(the_record) \
        .when(lambda: [
            field.name for field in dataclasses.fields(the_record)
            if field.default is not MISSING or field.default_factory is not MISSING
        ]) \
        .then(_nothing_is_defaulted())


@pytest.mark.unit
def test_no_collaborator_is_held_by_two_records() -> None:
    # What several steps share is the walk's own. A copy in each of their
    # records would still build and still run, with the two free to differ.
    Scenario() \
        .given(the_records := THE_RECORDS_IT_HOLDS) \
        .when(lambda: _the_records_holding_each_name(the_records)) \
        .then(_each_name_is_held_once())


def _the_records_holding_each_name(records: list[type[Any]]) -> dict[str, list[str]]:
    holding: defaultdict[str, list[str]] = defaultdict(list)

    for record in records:
        for field in dataclasses.fields(record):
            holding[field.name].append(record.__name__)

    return dict(holding)


def _nothing_is_defaulted() -> Assertion[list[str]]:
    def assertion(defaulted: list[str]) -> bool:
        if defaulted:
            raise AssertionError(
                "Every collaborator must be named at the point of assembly, "
                f"but these default themselves: {sorted(defaulted)}"
            )

        return True

    return assertion


def _each_name_is_held_once() -> Assertion[dict[str, list[str]]]:
    def assertion(holding: dict[str, list[str]]) -> bool:
        held_twice = {name: records for name, records in holding.items() if len(records) > 1}

        if held_twice:
            raise AssertionError(
                f"Expected each collaborator in one record, and these are in several: {held_twice}"
            )

        return True

    return assertion

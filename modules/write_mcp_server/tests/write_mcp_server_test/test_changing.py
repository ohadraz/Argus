"""A write tier that does not serve the table of changes as it stands is refused as
it is built.

What each tool made from a row takes, answers and asks of the port is
`test_server.py`'s, over the server whole. What only shows here is a server
registered wrong: a change of the table's that nobody serves, or serves without
the mark its row gives it, is a kind Argus would find it cannot make, or could not
tell from a person's, during an incident.
"""

from __future__ import annotations

from collections.abc import Generator, Iterable
from contextlib import contextmanager
from typing import Final

import pytest
from argus_testkit import (
    Assertion,
    Scenario,
    all_of,
    an_error_was_raised,
    attempting,
    the_answer_was,
)
from core import Fence
from mitigation_contract import THE_CHANGE_KINDS, ChangeTool, the_tools_of
from write_mcp_server.changing import refuse_a_table_not_served
from write_mcp_server.fencing import FencedMCPServer

DONT_CARE_NAME: Final = "argus-write-mcp"
DONT_CARE_HOST: Final = "127.0.0.1"
DONT_CARE_PORT: Final = 8199
DONT_CARE_CONTRACT: Final = 1

EVERY_CHANGE_OF_THE_TABLE: Final = [
    tool for kind in THE_CHANGE_KINDS for tool in the_tools_of(kind)
    if isinstance(tool, ChangeTool)
]
EACH_CHANGE: Final = pytest.mark.parametrize(
    "change", [pytest.param(each, id=each.name) for each in EVERY_CHANGE_OF_THE_TABLE]
)


@pytest.mark.unit
def test_a_tier_serving_every_change_as_its_row_says_is_not_refused() -> None:
    Scenario() \
        .given(a_tier := _a_tier_serving(EVERY_CHANGE_OF_THE_TABLE)) \
        .when(attempting(lambda: refuse_a_table_not_served(a_tier))) \
        .then(the_answer_was(None))


@pytest.mark.unit
@EACH_CHANGE
def test_a_tier_that_leaves_out_a_change_of_the_table_is_refused_naming_it(
    change: ChangeTool
) -> None:
    Scenario() \
        .given(a_tier := _a_tier_serving(
            each for each in EVERY_CHANGE_OF_THE_TABLE if each != change
        )) \
        .when(attempting(lambda: refuse_a_table_not_served(a_tier))) \
        .then(all_of(
            an_error_was_raised(TypeError),
            _it_names_alone(change)
        ))


@pytest.mark.unit
@EACH_CHANGE
def test_a_tier_that_marks_a_change_otherwise_than_its_row_is_refused_naming_it(
    change: ChangeTool
) -> None:
    # Both ways: a write to the platform served unmarked lands as nobody's, and
    # a flag's served as marked would be refused for naming no action.
    marked_otherwise = ChangeTool(name=change.name, marked=not change.marked)

    Scenario() \
        .given(a_tier := _a_tier_serving(
            marked_otherwise if each == change else each for each in EVERY_CHANGE_OF_THE_TABLE
        )) \
        .when(attempting(lambda: refuse_a_table_not_served(a_tier))) \
        .then(all_of(
            an_error_was_raised(TypeError),
            _it_names_alone(change)
        ))


def _a_tier_serving(changes: Iterable[ChangeTool]) -> FencedMCPServer:
    """A write tier serving each of `changes` under its name, marked as it says."""
    tier = FencedMCPServer(DONT_CARE_NAME, _a_hold_never_asked,
                           host=DONT_CARE_HOST, port=DONT_CARE_PORT, anticipated=(),
                           contract=DONT_CARE_CONTRACT, told={})

    for change in changes:
        def made() -> None:
            """Changes nothing: what is asked about is how it is registered."""

        made.__name__ = change.name
        tier.change(marked=change.marked)(made)

    return tier


@contextmanager
def _a_hold_never_asked(dont_care_fence: Fence) -> Generator[bool]:
    raise AssertionError("Expected no change asked for, and the run was asked after.")


def _it_names_alone(change: ChangeTool) -> Assertion[object]:
    """The refusal names `change`, and no other change of the table."""
    def assertion(raised: object) -> bool:
        named = [each.name for each in EVERY_CHANGE_OF_THE_TABLE if f"'{each.name}'" in str(raised)]

        if named != [change.name]:
            raise AssertionError(
                f"Expected the refusal to name [{change.name}] alone, and it names "
                f"[{named}], saying [{raised}]."
            )

        return True

    return assertion

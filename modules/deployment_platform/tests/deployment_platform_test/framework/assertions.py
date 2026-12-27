"""What a change through the platform asked of it, and what its plan is dated by.

Shared because every change the Argo CD adapter makes is made in the same steps:
the platform's own time is read before anything else and dates the plan, sync is
suspended before the change and resumed only once it is put back, and a sync
policy that was off already is left as it was found.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from argus_testkit import Assertion
from mitigation_contract import Planned


def it_was_asked_in_order(platform: Any, *expected: str) -> Assertion[object]:
    """The named operations happened, and in this order relative to each other."""
    def assertion(dont_care_result: object) -> bool:
        asked = [name for name, _args, _kwargs in platform.method_calls]
        relevant = [name for name in asked if name in expected]

        if relevant != list(expected):
            raise AssertionError(
                f"Expected {list(expected)} in that order, and the platform was "
                f"asked {asked}."
            )

        return True

    return assertion


def the_time_was_read_first(platform: Any) -> Assertion[object]:
    def assertion(dont_care_result: object) -> bool:
        asked = [name for name, _args, _kwargs in platform.method_calls]

        if not asked or asked[0] != "now":
            raise AssertionError(
                f"Expected the platform's time read before anything else, and the "
                f"platform was asked {asked}."
            )

        return True

    return assertion


def the_sync_policy_was_not_touched(platform: Any) -> Assertion[object]:
    def assertion(dont_care_result: object) -> bool:
        if platform.suspend_sync.called or platform.resume_sync.called:
            raise AssertionError(
                f"Expected the sync policy to be left as it was found, and the "
                f"platform was asked {platform.method_calls}."
            )

        return True

    return assertion


def the_plan_is_dated(since: datetime) -> Assertion[Planned[Any]]:
    def assertion(plan: Planned[Any]) -> bool:
        if plan.since != since:
            raise AssertionError(
                f"Expected the plan dated [{since}], and it is dated [{plan.since}]."
            )

        return True

    return assertion

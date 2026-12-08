"""Assertions more than one of narration's suites makes."""

from __future__ import annotations

from argus_testkit import Assertion


def ends_with(expected: str) -> Assertion[str]:
    def assertion(said: str) -> bool:
        if not said.endswith(expected):
            raise AssertionError(f"Expected a sentence ending [{expected}], got [{said}].")

        return True

    return assertion

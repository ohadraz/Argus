"""How long an adapter is ready to wait for GitHub to answer."""

from __future__ import annotations

from typing import Any

from argus_testkit.assertions import Assertion


def it_waited_for_an_answer_for(compared: Any, seconds: float) -> Assertion[object]:
    def assertion(_: object) -> bool:
        waited = compared.call_args.kwargs["timeout"]

        if waited != seconds:
            raise AssertionError(
                f"Expected GitHub to be given [{seconds}] seconds to answer, got [{waited}]."
            )

        return True

    return assertion

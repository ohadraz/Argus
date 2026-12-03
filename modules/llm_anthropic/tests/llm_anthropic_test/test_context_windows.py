"""How many tokens each model Argus may be configured with reads in one request.

A fact of the model rather than of Argus, held beside the models' names. The
worker's root looks up the window of each agent whose token bound it checks as
it starts, so what matters is that each of those models has one by default, and
that a model nobody measured is refused rather than given a window by guesswork.
"""

from __future__ import annotations

import pytest
from argus_testkit import (
    Assertion,
    Scenario,
    all_of,
    an_error_was_raised,
    attempting,
    the_error_mentioned,
)
from llm_anthropic import AnthropicSettings, context_window_of


@pytest.mark.unit
def test_a_model_with_no_known_window_is_refused_by_name() -> None:
    # A window guessed for a model nobody measured is a bound that holds by
    # luck - so a deployment naming a new model learns it as the process starts.
    some_model_nobody_measured = "claude-some-model-0"

    Scenario() \
        .when(attempting(lambda: context_window_of(some_model_nobody_measured))) \
        .then(
            all_of(
                an_error_was_raised(ValueError),
                the_error_mentioned(some_model_nobody_measured)
            )
        )


@pytest.mark.unit
@pytest.mark.parametrize("agent", ["investigation_model", "codefix_model"])
def test_each_model_the_worker_checks_a_bound_against_has_a_window_by_default(
    agent: str
) -> None:
    # The worker refuses to start where its window is not known, so a default
    # missing from the table would stop every deployment that never named a
    # model. The declared default, not the settings as read, which a test's
    # environment may set.
    the_default = AnthropicSettings.model_fields[agent].default

    Scenario() \
        .when(lambda: context_window_of(the_default)) \
        .then(_a_window())


def _a_window() -> Assertion[int]:
    """Some tokens to read in, where a figure of none would refuse every bound."""
    def assertion(window: int) -> bool:
        if window <= 0:
            raise AssertionError(f"Expected a window of some tokens, and it was {window}.")

        return True

    return assertion

"""What one investigation may spend, read off what this deployment configured.

The arithmetic is the kernel's and is tested there. What is left here is the
mapping, which sounds too small to be worth a test and is exactly the shape of
thing that fails silently: three numbers going into three parameters of the
same types, in a module whose counterpart in Code-Fix does the same job over
fields with different names. Swap two and everything still builds, every type
checks, and an investigation runs to a bound nobody chose.

The failure has no symptom of its own, either. A budget handed the time bound
as its token bound does not raise - it stops early, or late, and reports
having run out of something, which reads exactly like a deployment that
configured a number badly.

What the settings themselves refuse is here too, since they are declared in
the module under test. Each bound is asked from both sides: a value beyond it
is refused, and the value at its edge - the bound itself where the bound admits
it, the nearest value inside it where it does not - is kept as it was given,
read from what a case hands over alone and never from the environment the suite
runs in or a developer's `.env`.
"""

from __future__ import annotations

import math

import pytest
from agent_runtime import Budget, ToolCall, Turn
from argus_testkit import (
    Assertion,
    Scenario,
    all_of,
    an_error_was_raised,
    attempting,
    the_error_mentioned,
)
from investigation_agent.budget import Bound, InvestigationSettings, a_budget_for
from pydantic import ValidationError
from pydantic_settings import BaseSettings, PydanticBaseSettingsSource

from investigation_agent_test.framework.builders.budget import a_clock_that_reads
from investigation_agent_test.framework.builders.configuration import some_investigation_settings

# Each bound as `InvestigationSettings` declares it, mirrored rather than read
# off the field: where the line is drawn is the claim.
THE_TOOL_CALLS_FLOOR = 1  # investigation_max_tool_calls: ge
THE_TOKENS_FLOOR = 1  # investigation_max_tokens: ge
THE_SECONDS_FLOOR = 0.0  # investigation_max_seconds: gt
THE_LOG_CHARACTERS_FLOOR = 0  # log_most_characters: gt
THE_RECHECK_INTERVAL_FLOOR = 0.0  # metrics_recheck_interval_seconds: gt
THE_RECHECK_WAIT_FLOOR = 0.0  # metrics_recheck_max_wait_seconds: ge
THE_CANDIDATES_FLOOR = 1  # investigation_max_candidates: ge
THE_ROUNDS_FLOOR = 1  # investigation_max_rounds: ge


@pytest.mark.unit
def test_the_call_bound_is_the_one_this_deployment_configured() -> None:
    # Each of the three is asserted on its own, because the failure being
    # guarded is a crossed wire rather than a missing one: a budget built
    # from all three settings in the wrong order satisfies any assertion
    # that only asks whether some bound binds eventually.
    some_call_bound = 2

    Scenario() \
        .given(
            budget := a_budget_for(
                some_investigation_settings(tool_calls=some_call_bound)
            )
        ) \
        .when(
            lambda: _having_charged(budget, _a_turn_costing(calls=some_call_bound))
        ) \
        .then(
            _the_bounds_reached_were(Bound.TOOL_CALLS)
        )


@pytest.mark.unit
def test_the_token_bound_is_the_one_this_deployment_configured() -> None:
    some_token_bound = 500

    Scenario() \
        .given(
            budget := a_budget_for(
                some_investigation_settings(tokens=some_token_bound)
            )
        ) \
        .when(
            lambda: _having_charged(budget, _a_turn_costing(tokens=some_token_bound))
        ) \
        .then(
            _the_bounds_reached_were(Bound.TOKENS)
        )


@pytest.mark.unit
def test_the_time_bound_is_the_one_this_deployment_configured() -> None:
    # The one no amount of spending reaches, which is what makes it the
    # easiest of the three to wire to the wrong field and never notice: a
    # time bound fed a token count runs for as many seconds as the model was
    # allowed tokens, and nothing about that looks wrong until an incident
    # has sat for an afternoon. Spent on a clock rather than configured as
    # nothing, since a deployment may not configure no time at all.
    some_time_bound = 30.0

    Scenario() \
        .given(
            budget := a_budget_for(
                some_investigation_settings(seconds=some_time_bound),
                now=a_clock_that_reads(0.0, some_time_bound)
            )
        ) \
        .when(
            lambda: budget
        ) \
        .then(
            _the_bounds_reached_were(Bound.TIME)
        )


@pytest.mark.unit
@pytest.mark.parametrize(("field", "beyond_its_bound"), [
    # An investigation allowed no retrieval reads nothing, and one allowed no
    # tokens or no time ends before its first turn is answered.
    pytest.param("investigation_max_tool_calls", THE_TOOL_CALLS_FLOOR - 1,
                 id="no-tool-calls"),
    pytest.param("investigation_max_tokens", THE_TOKENS_FLOOR - 1,
                 id="no-tokens"),
    pytest.param("investigation_max_seconds", THE_SECONDS_FLOOR,
                 id="no-time"),
    # A log read allowed no characters shows the Investigator nothing of any
    # window it asks for.
    pytest.param("log_most_characters", THE_LOG_CHARACTERS_FLOOR,
                 id="a-log-read-of-no-characters"),
    # Reading the metrics again without a pause asks the read tier as fast as
    # it answers, for as long as the alert's minute is missing.
    pytest.param("metrics_recheck_interval_seconds", THE_RECHECK_INTERVAL_FLOOR,
                 id="a-recheck-without-a-pause"),
    # A wait that ends before it starts is no bound at all.
    pytest.param("metrics_recheck_max_wait_seconds",
                 math.nextafter(THE_RECHECK_WAIT_FLOOR, -math.inf),
                 id="a-recheck-wait-that-ends-before-it-starts"),
    # A verdict always names at least its best explanation, so a budget of
    # zero describes an investigation whose answer is thrown away - and a walk
    # with nothing to walk, which the graph's traversal budget is derived from.
    pytest.param("investigation_max_candidates", THE_CANDIDATES_FLOOR - 1,
                 id="no-candidates"),
    # An incident investigated no times is never investigated.
    pytest.param("investigation_max_rounds", THE_ROUNDS_FLOOR - 1,
                 id="no-rounds")
])
def test_a_setting_beyond_its_bound_is_refused(field: str, beyond_its_bound: float) -> None:
    Scenario() \
        .given(
            beyond_its_bound
        ) \
        .when(
            attempting(
                lambda: _InvestigationSettingsAsHanded.model_validate({field: beyond_its_bound})
            )
        ) \
        .then(
            all_of(
                an_error_was_raised(ValidationError),
                the_error_mentioned(field)
            )
        )


@pytest.mark.unit
@pytest.mark.parametrize(("field", "at_its_edge"), [
    pytest.param("investigation_max_tool_calls", THE_TOOL_CALLS_FLOOR,
                 id="one-tool-call"),
    pytest.param("investigation_max_tokens", THE_TOKENS_FLOOR,
                 id="one-token"),
    pytest.param("investigation_max_seconds", math.nextafter(THE_SECONDS_FLOOR, math.inf),
                 id="the-shortest-time"),
    pytest.param("log_most_characters", THE_LOG_CHARACTERS_FLOOR + 1,
                 id="a-log-read-of-one-character"),
    pytest.param("metrics_recheck_interval_seconds",
                 math.nextafter(THE_RECHECK_INTERVAL_FLOOR, math.inf),
                 id="the-shortest-pause-between-rechecks"),
    # No wait at all: the metrics read once, and an alert whose minute they
    # do not reach investigated at once.
    pytest.param("metrics_recheck_max_wait_seconds", THE_RECHECK_WAIT_FLOOR,
                 id="no-recheck-wait"),
    # The single-candidate walk: Argus tries its best explanation and stops.
    # It is the behaviour that existed before the walk did, and configuring it
    # back is a legitimate thing to want.
    pytest.param("investigation_max_candidates", THE_CANDIDATES_FLOOR,
                 id="the-best-explanation-only"),
    pytest.param("investigation_max_rounds", THE_ROUNDS_FLOOR,
                 id="one-round")
])
def test_a_setting_at_the_edge_of_its_bound_is_kept(field: str, at_its_edge: float) -> None:
    # The boundary each refusal above is drawn at, from the side a deployment
    # may choose. What is pinned is that the value survived the validator
    # rather than being quietly adjusted into range.
    Scenario() \
        .given(
            at_its_edge
        ) \
        .when(
            lambda: _InvestigationSettingsAsHanded.model_validate({field: at_its_edge})
        ) \
        .then(
            _it_kept(field, at_its_edge)
        )


class _InvestigationSettingsAsHanded(InvestigationSettings):
    """`InvestigationSettings`, reading what a case hands over and nothing else."""

    @classmethod
    def settings_customise_sources(cls,
                                   settings_cls: type[BaseSettings],
                                   init_settings: PydanticBaseSettingsSource,
                                   env_settings: PydanticBaseSettingsSource,
                                   dotenv_settings: PydanticBaseSettingsSource,
                                   file_secret_settings: PydanticBaseSettingsSource
                                   ) -> tuple[PydanticBaseSettingsSource, ...]:
        """What is handed over, and never the process's environment or a
        `.env`: every field a case does not name is its declared default."""
        return (init_settings,)


def _having_charged(budget: Budget, turn: Turn) -> Budget:
    """The budget, with one turn already spent against it.

    A `when` that does the spending rather than a `given` that does, because
    charging is the act under test here: what is being asked is which bound a
    figure was wired to, and that is only visible once something has been
    spent against it.
    """
    budget.record(turn)

    return budget


def _a_turn_costing(calls: int = 0, tokens: int = 0) -> Turn:
    """A turn that spends against exactly one axis.

    Nothing on the axes a test did not name, so a bound reporting itself
    reached is one this turn actually spent against.
    """
    return Turn(
        text="dont care what it said",
        tool_calls=[
            ToolCall(id=f"toolu_{position}", name="get_logs", arguments={})
            for position in range(calls)
        ],
        input_tokens=tokens,
        output_tokens=0
    )


def _the_bounds_reached_were(*bounds: Bound) -> Assertion[Budget]:
    """Exactly these bounds, and no others.

    Exactly, because a crossed wire shows up as the wrong bound rather than
    as no bound: a test satisfied by "at least the one I named" would pass on
    a budget that had reached all three.
    """
    def assertion(budget: Budget) -> bool:
        reached = budget.bounds_reached()

        if reached != list(bounds):
            raise AssertionError(
                f"Expected the bounds {list(bounds)} to be reached, got {reached}."
            )

        return True

    return assertion


def _it_kept(field: str, expected: float) -> Assertion[InvestigationSettings]:
    """That a setting came back as it was given.

    What an acceptance test asserts. "It did not raise" is already what `when`
    returning at all says; what is worth pinning is that the value survived the
    validator rather than being quietly adjusted into range.
    """
    def kept(settings: InvestigationSettings) -> bool:
        actual = getattr(settings, field)
        if actual != expected:
            raise AssertionError(
                f"Expected [{field}] to have been kept as [{expected}], "
                f"and it came back [{actual}]."
            )

        return True

    return kept

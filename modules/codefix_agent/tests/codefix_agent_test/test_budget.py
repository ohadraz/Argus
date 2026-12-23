"""What a deployment may bound one attempt at a fix by.

Each bound is asked from both sides: a value beyond it is refused, and the
value at its edge - the bound itself where the bound admits it, the nearest
value inside it where it does not - is kept as it was given. Read from what a
case hands over alone, never from the environment the suite runs in or a
developer's `.env`, either of which could hold a value for a field the case
does not name.
"""
from __future__ import annotations

import math

import pytest
from argus_testkit import (
    Assertion,
    Scenario,
    all_of,
    an_error_was_raised,
    attempting,
    the_error_mentioned,
)
from codefix_agent.budget import FixSettings
from pydantic import ValidationError
from pydantic_settings import BaseSettings, PydanticBaseSettingsSource

# Each bound as `FixSettings` declares it, mirrored rather than read off the
# field: where the line is drawn is the claim.
THE_TOOL_CALLS_FLOOR = 0  # codefix_max_tool_calls: gt
THE_TOKENS_FLOOR = 1  # codefix_max_tokens: ge
THE_SECONDS_FLOOR = 0.0  # codefix_max_seconds: gt
THE_OUTPUT_TOKENS_FLOOR = 0  # codefix_max_output_tokens: gt


@pytest.mark.unit
@pytest.mark.parametrize(("field", "beyond_its_bound"), [
    # An attempt allowed no call reads nothing and writes nothing: a fix that
    # is never tried.
    pytest.param("codefix_max_tool_calls", THE_TOOL_CALLS_FLOOR,
                 id="no-tool-calls"),
    # Nor one allowed no tokens, which ends on the first turn's prompt.
    pytest.param("codefix_max_tokens", THE_TOKENS_FLOOR - 1,
                 id="no-tokens"),
    # Nor one allowed no time, which is out of it before it starts.
    pytest.param("codefix_max_seconds", THE_SECONDS_FLOOR,
                 id="no-time"),
    # An answer given no room is one the model cannot write a word of.
    pytest.param("codefix_max_output_tokens", THE_OUTPUT_TOKENS_FLOOR,
                 id="no-room-to-answer-in")
])
def test_a_bound_beyond_its_limit_is_refused(field: str, beyond_its_bound: float) -> None:
    Scenario() \
        .given(
            beyond_its_bound
        ) \
        .when(
            attempting(
                lambda: _FixSettingsAsHanded.model_validate({field: beyond_its_bound})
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
    pytest.param("codefix_max_tool_calls", THE_TOOL_CALLS_FLOOR + 1,
                 id="one-tool-call"),
    pytest.param("codefix_max_tokens", THE_TOKENS_FLOOR,
                 id="one-token"),
    pytest.param("codefix_max_seconds", math.nextafter(THE_SECONDS_FLOOR, math.inf),
                 id="the-shortest-time"),
    pytest.param("codefix_max_output_tokens", THE_OUTPUT_TOKENS_FLOOR + 1,
                 id="room-for-one-token")
])
def test_a_bound_at_the_edge_of_its_limit_is_kept(field: str, at_its_edge: float) -> None:
    # The boundary each refusal above is drawn at, from the side a deployment
    # may choose: the bound where it is admitted, the nearest value inside it
    # where it is not.
    Scenario() \
        .given(
            at_its_edge
        ) \
        .when(
            lambda: _FixSettingsAsHanded.model_validate({field: at_its_edge})
        ) \
        .then(
            _it_kept(field, at_its_edge)
        )


class _FixSettingsAsHanded(FixSettings):
    """`FixSettings`, reading what a case hands over and nothing else."""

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


def _it_kept(field: str, expected: float) -> Assertion[FixSettings]:
    """That a bound came back as it was given.

    What an acceptance test asserts. "It did not raise" is already what `when`
    returning at all says; what is worth pinning is that the value survived the
    validator rather than being quietly adjusted into range.
    """
    def kept(settings: FixSettings) -> bool:
        actual = getattr(settings, field)
        if actual != expected:
            raise AssertionError(
                f"Expected [{field}] to have been kept as [{expected}], "
                f"and it came back [{actual}]."
            )

        return True

    return kept

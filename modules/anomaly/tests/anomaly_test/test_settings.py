"""What a deployment may set the lines a window is judged by to.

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
from anomaly import AnomalySettings
from argus_testkit import (
    Assertion,
    Scenario,
    all_of,
    an_error_was_raised,
    attempting,
    the_error_mentioned,
)
from pydantic import ValidationError
from pydantic_settings import BaseSettings, PydanticBaseSettingsSource

# Each bound as `AnomalySettings` declares it, mirrored rather than read off the
# field: where the line is drawn is the claim.
THE_DEVIATIONS_FLOOR = 0.0  # anomaly_deviations_from_baseline: gt
THE_PERSISTENCE_FLOOR = 1  # anomaly_persistence_minutes: ge
THE_RECOVERY_FLOOR = 0.0  # recovery_fraction_of_the_rise: gt
THE_RECOVERY_CEILING = 1.0  # recovery_fraction_of_the_rise: lt


@pytest.mark.unit
@pytest.mark.parametrize(("field", "beyond_its_bound"), [
    # Zero deviations from baseline makes every minute anomalous, including
    # the calm ones the loop needs in order to have a baseline at all.
    pytest.param("anomaly_deviations_from_baseline", THE_DEVIATIONS_FLOOR,
                 id="no-deviations-from-baseline"),
    # No minute held departed is an incident that is a lone noisy minute.
    pytest.param("anomaly_persistence_minutes", THE_PERSISTENCE_FLOOR - 1,
                 id="no-minutes-of-persistence"),
    # Recovery at no fall at all is a mitigation confirmed by the minute it
    # was taken in.
    pytest.param("recovery_fraction_of_the_rise", THE_RECOVERY_FLOOR,
                 id="recovery-at-no-fall"),
    # At the whole rise this is the departure threshold again, and the failure
    # it exists to prevent returns.
    pytest.param("recovery_fraction_of_the_rise", THE_RECOVERY_CEILING,
                 id="recovery-at-the-whole-rise")
])
def test_a_line_beyond_its_bound_is_refused(field: str, beyond_its_bound: float) -> None:
    Scenario() \
        .given(
            beyond_its_bound
        ) \
        .when(
            attempting(
                lambda: _AnomalySettingsAsHanded.model_validate({field: beyond_its_bound})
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
    pytest.param("anomaly_deviations_from_baseline",
                 math.nextafter(THE_DEVIATIONS_FLOOR, math.inf),
                 id="the-fewest-deviations-from-baseline"),
    pytest.param("anomaly_persistence_minutes", THE_PERSISTENCE_FLOOR,
                 id="one-minute-of-persistence"),
    pytest.param("recovery_fraction_of_the_rise",
                 math.nextafter(THE_RECOVERY_FLOOR, math.inf),
                 id="recovery-at-the-least-fall"),
    pytest.param("recovery_fraction_of_the_rise",
                 math.nextafter(THE_RECOVERY_CEILING, -math.inf),
                 id="recovery-just-short-of-the-whole-rise")
])
def test_a_line_at_the_edge_of_its_bound_is_kept(field: str, at_its_edge: float) -> None:
    # The boundary each refusal above is drawn at, from the side a deployment
    # may choose: the bound where it is admitted, the nearest value inside it
    # where it is not.
    Scenario() \
        .given(
            at_its_edge
        ) \
        .when(
            lambda: _AnomalySettingsAsHanded.model_validate({field: at_its_edge})
        ) \
        .then(
            _it_kept(field, at_its_edge)
        )


class _AnomalySettingsAsHanded(AnomalySettings):
    """`AnomalySettings`, reading what a case hands over and nothing else."""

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


def _it_kept(field: str, expected: float) -> Assertion[AnomalySettings]:
    """That a line came back as it was given.

    What an acceptance test asserts. "It did not raise" is already what `when`
    returning at all says; what is worth pinning is that the value survived the
    validator rather than being quietly adjusted into range.
    """
    def kept(settings: AnomalySettings) -> bool:
        actual = getattr(settings, field)
        if actual != expected:
            raise AssertionError(
                f"Expected [{field}] to have been kept as [{expected}], "
                f"and it came back [{actual}]."
            )

        return True

    return kept

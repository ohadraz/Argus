"""What a deployment may set long-term memory's pace and recall to.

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
from incident_memory.settings import IncidentMemorySettings
from pydantic import ValidationError
from pydantic_settings import BaseSettings, PydanticBaseSettingsSource

# Each bound as `IncidentMemorySettings` declares it, mirrored rather than read
# off the field: where the line is drawn is the claim.
THE_DELIVERY_INTERVAL_FLOOR = 0  # incident_memory_delivery_interval_seconds: gt
THE_RECALL_LIMIT_FLOOR = 0  # incident_memory_recall_limit: gt
THE_SIMILARITY_FLOOR_FLOOR = 0.0  # incident_memory_similarity_floor: ge
THE_SIMILARITY_FLOOR_CEILING = 1.0  # incident_memory_similarity_floor: le
THE_RECALL_ATTEMPTS_FLOOR = 0  # incident_memory_recall_attempts: gt
THE_RECALL_RETRY_FLOOR = 0.0  # incident_memory_recall_retry_seconds: ge


@pytest.mark.unit
@pytest.mark.parametrize(("field", "beyond_its_bound"), [
    # A deliverer that never pauses asks the database for undelivered records
    # as fast as it will answer, for as long as nothing is filed.
    pytest.param("incident_memory_delivery_interval_seconds", THE_DELIVERY_INTERVAL_FLOOR,
                 id="a-delivery-interval-of-nothing"),
    # A recall of no incidents is memory switched off by another name, which
    # `incident_memory_enabled` already says.
    pytest.param("incident_memory_recall_limit", THE_RECALL_LIMIT_FLOOR,
                 id="a-recall-of-no-incidents"),
    # A similarity no score can fall below, or none can reach: cosine
    # similarity of these vectors is a fraction.
    pytest.param("incident_memory_similarity_floor",
                 math.nextafter(THE_SIMILARITY_FLOOR_FLOOR, -math.inf),
                 id="a-similarity-floor-below-nothing"),
    pytest.param("incident_memory_similarity_floor",
                 math.nextafter(THE_SIMILARITY_FLOOR_CEILING, math.inf),
                 id="a-similarity-floor-above-identical"),
    # A search asked no times is never asked.
    pytest.param("incident_memory_recall_attempts", THE_RECALL_ATTEMPTS_FLOOR,
                 id="a-search-asked-no-times"),
    # A wait that ends before it starts is no wait at all.
    pytest.param("incident_memory_recall_retry_seconds",
                 math.nextafter(THE_RECALL_RETRY_FLOOR, -math.inf),
                 id="a-retry-wait-that-ends-before-it-starts")
])
def test_a_setting_beyond_its_bound_is_refused(field: str, beyond_its_bound: float) -> None:
    Scenario() \
        .given(
            beyond_its_bound
        ) \
        .when(
            attempting(
                lambda: _IncidentMemorySettingsAsHanded.model_validate({field: beyond_its_bound})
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
    pytest.param("incident_memory_delivery_interval_seconds",
                 math.nextafter(THE_DELIVERY_INTERVAL_FLOOR, math.inf),
                 id="the-shortest-delivery-interval"),
    pytest.param("incident_memory_recall_limit", THE_RECALL_LIMIT_FLOOR + 1,
                 id="a-recall-of-one-incident"),
    pytest.param("incident_memory_similarity_floor", THE_SIMILARITY_FLOOR_FLOOR,
                 id="a-similarity-floor-of-nothing"),
    pytest.param("incident_memory_similarity_floor", THE_SIMILARITY_FLOOR_CEILING,
                 id="a-similarity-floor-of-identical"),
    pytest.param("incident_memory_recall_attempts", THE_RECALL_ATTEMPTS_FLOOR + 1,
                 id="a-search-asked-once"),
    pytest.param("incident_memory_recall_retry_seconds", THE_RECALL_RETRY_FLOOR,
                 id="no-wait-before-asking-again")
])
def test_a_setting_at_the_edge_of_its_bound_is_kept(field: str, at_its_edge: float) -> None:
    # The boundary each refusal above is drawn at, from the side a deployment
    # may choose: the bound where it is admitted, the nearest value inside it
    # where it is not.
    Scenario() \
        .given(
            at_its_edge
        ) \
        .when(
            lambda: _IncidentMemorySettingsAsHanded.model_validate({field: at_its_edge})
        ) \
        .then(
            _it_kept(field, at_its_edge)
        )


class _IncidentMemorySettingsAsHanded(IncidentMemorySettings):
    """`IncidentMemorySettings`, reading what a case hands over and nothing else."""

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


def _it_kept(field: str, expected: float) -> Assertion[IncidentMemorySettings]:
    """That a setting came back as it was given.

    What an acceptance test asserts. "It did not raise" is already what `when`
    returning at all says; what is worth pinning is that the value survived the
    validator rather than being quietly adjusted into range.
    """
    def kept(settings: IncidentMemorySettings) -> bool:
        actual = getattr(settings, field)
        if actual != expected:
            raise AssertionError(
                f"Expected [{field}] to have been kept as [{expected}], "
                f"and it came back [{actual}]."
            )

        return True

    return kept

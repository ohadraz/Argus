"""What a deployment may set the way a worker takes runs to.

How a worker claims, walks and tries a run again is asked of the whole package
in `component/test_worker.py`; what is left here is what `RunSettings` refuse.
Each bound is asked from both sides: a value beyond it is refused, and the
value at its edge - the nearest value inside it, since every bound here is
strict - is kept as it was given. Read from what a case hands over alone, never
from the environment the suite runs in or a developer's `.env`, either of which
could hold a value for a field the case does not name.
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
from orchestrator.worker import RunSettings
from pydantic import ValidationError
from pydantic_settings import BaseSettings, PydanticBaseSettingsSource

# Each bound as `RunSettings` declares it, mirrored rather than read off the
# field: where the line is drawn is the claim.
THE_LEASE_FLOOR = 0.0  # run_lease_seconds: gt
THE_POLL_INTERVAL_FLOOR = 0.0  # run_poll_interval_seconds: gt
THE_ATTEMPTS_FLOOR = 0  # run_attempts: gt
THE_FIRST_RETRY_WAIT_FLOOR = 0.0  # run_first_retry_wait_seconds: gt


@pytest.mark.unit
@pytest.mark.parametrize(("field", "beyond_its_bound"), [
    # A claim that holds for no time is one any other worker may take back
    # the moment it is made.
    pytest.param("run_lease_seconds", THE_LEASE_FLOOR,
                 id="a-lease-of-no-time"),
    # A worker that never pauses on an empty queue asks the database as fast
    # as it will answer, for as long as no alert arrives.
    pytest.param("run_poll_interval_seconds", THE_POLL_INTERVAL_FLOOR,
                 id="a-poll-that-never-pauses"),
    # A run tried no times is never walked.
    pytest.param("run_attempts", THE_ATTEMPTS_FLOOR,
                 id="no-attempts"),
    # A second try at once asks the model that could not answer a moment ago,
    # and every wait after it is a multiple of nothing.
    pytest.param("run_first_retry_wait_seconds", THE_FIRST_RETRY_WAIT_FLOOR,
                 id="a-retry-at-once")
])
def test_a_setting_beyond_its_bound_is_refused(field: str, beyond_its_bound: float) -> None:
    Scenario() \
        .given(
            beyond_its_bound
        ) \
        .when(
            attempting(
                lambda: _RunSettingsAsHanded.model_validate({field: beyond_its_bound})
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
    pytest.param("run_lease_seconds", math.nextafter(THE_LEASE_FLOOR, math.inf),
                 id="the-shortest-lease"),
    pytest.param("run_poll_interval_seconds",
                 math.nextafter(THE_POLL_INTERVAL_FLOOR, math.inf),
                 id="the-shortest-poll"),
    # One try, and none again: a run whose model could not answer is ended.
    pytest.param("run_attempts", THE_ATTEMPTS_FLOOR + 1,
                 id="one-attempt"),
    pytest.param("run_first_retry_wait_seconds",
                 math.nextafter(THE_FIRST_RETRY_WAIT_FLOOR, math.inf),
                 id="the-shortest-retry-wait")
])
def test_a_setting_at_the_edge_of_its_bound_is_kept(field: str, at_its_edge: float) -> None:
    # The boundary each refusal above is drawn at, from the side a deployment
    # may choose: the nearest value inside it.
    Scenario() \
        .given(
            at_its_edge
        ) \
        .when(
            lambda: _RunSettingsAsHanded.model_validate({field: at_its_edge})
        ) \
        .then(
            _it_kept(field, at_its_edge)
        )


class _RunSettingsAsHanded(RunSettings):
    """`RunSettings`, reading what a case hands over and nothing else."""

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


def _it_kept(field: str, expected: float) -> Assertion[RunSettings]:
    """That a setting came back as it was given.

    What an acceptance test asserts. "It did not raise" is already what `when`
    returning at all says; what is worth pinning is that the value survived the
    validator rather than being quietly adjusted into range.
    """
    def kept(settings: RunSettings) -> bool:
        actual = getattr(settings, field)
        if actual != expected:
            raise AssertionError(
                f"Expected [{field}] to have been kept as [{expected}], "
                f"and it came back [{actual}]."
            )

        return True

    return kept

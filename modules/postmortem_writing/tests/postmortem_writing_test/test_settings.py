"""What a deployment may set a write-up's wait for the relay to.

The bound is asked from both sides: a wait below nothing is refused, and a wait
of nothing is kept as it was given. Read from what a case hands over alone,
never from the environment the suite runs in or a developer's `.env`, either of
which could hold a value for a field the case does not name.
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
from postmortem_writing import PostmortemSettings
from pydantic import ValidationError
from pydantic_settings import BaseSettings, PydanticBaseSettingsSource

# The wait's bound as `PostmortemSettings` declares it, mirrored rather than
# read off the field: where the line is drawn is the claim.
THE_WAIT_FLOOR = 0.0  # postmortem_waits_for_the_relay_seconds: ge


@pytest.mark.unit
def test_a_negative_wait_for_the_relay_is_rejected() -> None:
    # A wait that ends before it starts is no bound at all; nothing a
    # deployment could mean by it is not said by a wait of nothing.
    Scenario() \
        .given(
            a_wait_that_ends_before_it_starts := math.nextafter(THE_WAIT_FLOOR, -math.inf)
        ) \
        .when(
            attempting(
                lambda: _PostmortemSettingsAsHanded(
                    postmortem_waits_for_the_relay_seconds=a_wait_that_ends_before_it_starts
                )
            )
        ) \
        .then(
            all_of(
                an_error_was_raised(ValidationError),
                the_error_mentioned("postmortem_waits_for_the_relay_seconds")
            )
        )


@pytest.mark.unit
def test_a_wait_of_nothing_for_the_relay_is_accepted() -> None:
    # The boundary the rejection above is drawn at, and a deployment's own
    # choice: where no relay runs, there is nobody for a write-up to wait for.
    Scenario() \
        .given(
            no_wait_at_all := THE_WAIT_FLOOR
        ) \
        .when(
            lambda: _PostmortemSettingsAsHanded(
                postmortem_waits_for_the_relay_seconds=no_wait_at_all
            )
        ) \
        .then(
            _the_wait_was_kept_as(no_wait_at_all)
        )


class _PostmortemSettingsAsHanded(PostmortemSettings):
    """`PostmortemSettings`, reading what a case hands over and nothing else."""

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


def _the_wait_was_kept_as(expected: float) -> Assertion[PostmortemSettings]:
    """That the wait came back as it was given.

    What an acceptance test asserts. "It did not raise" is already what `when`
    returning at all says; what is worth pinning is that the value survived the
    validator rather than being quietly adjusted into range.
    """
    def kept(settings: PostmortemSettings) -> bool:
        actual = settings.postmortem_waits_for_the_relay_seconds
        if actual != expected:
            raise AssertionError(
                f"Expected [postmortem_waits_for_the_relay_seconds] to have been kept "
                f"as [{expected}], and it came back [{actual}]."
            )

        return True

    return kept

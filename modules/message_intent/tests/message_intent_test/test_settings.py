"""What a deployment may set the Intent Reader's pause to.

The bound is asked from both sides: a pause of nothing is refused, and the
shortest pause above it is kept as it was given. Read from what a case hands
over alone, never from the environment the suite runs in or a developer's
`.env`, either of which could hold a value for a field the case does not name.
"""
from __future__ import annotations

import math

import pytest
from argus_testkit import (
    Scenario,
    all_of,
    an_error_was_raised,
    attempting,
    the_answer_was,
    the_error_mentioned,
)
from message_intent.settings import IntentSettings
from pydantic import ValidationError
from pydantic_settings import BaseSettings, PydanticBaseSettingsSource

# The pause's bound as `IntentSettings` declares it, mirrored rather than read
# off the field: where the line is drawn is the claim.
THE_PAUSE_FLOOR = 0.0  # intent_poll_seconds: gt


@pytest.mark.unit
def test_a_non_positive_intent_reader_pause_is_rejected() -> None:
    # A pause of nothing is an intent reader asking the log for new messages as fast
    # as the database will answer, for as long as nobody writes anything.
    Scenario() \
        .given(
            a_pause_that_never_pauses := THE_PAUSE_FLOOR
        ) \
        .when(
            attempting(
                lambda: _IntentSettingsAsHanded(intent_poll_seconds=a_pause_that_never_pauses)
            )
        ) \
        .then(
            all_of(
                an_error_was_raised(ValidationError),
                the_error_mentioned("intent_poll_seconds")
            )
        )


@pytest.mark.unit
def test_the_shortest_intent_reader_pause_is_kept() -> None:
    # The boundary the refusal above is drawn at, from the side a deployment
    # may choose: the nearest value above it. What is pinned is that the value
    # survived the validator rather than being quietly adjusted into range.
    Scenario() \
        .given(
            the_shortest_pause := math.nextafter(THE_PAUSE_FLOOR, math.inf)
        ) \
        .when(
            lambda: _IntentSettingsAsHanded(intent_poll_seconds=the_shortest_pause
                                            ).intent_poll_seconds
        ) \
        .then(
            the_answer_was(the_shortest_pause)
        )


class _IntentSettingsAsHanded(IntentSettings):
    """`IntentSettings`, reading what a case hands over and nothing else."""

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

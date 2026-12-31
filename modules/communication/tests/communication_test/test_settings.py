"""What a deployment may set the relay's pause to.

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
    as_handed,
    attempting,
    the_answer_was,
    the_error_mentioned,
)
from communication.settings import RelaySettings
from pydantic import ValidationError

# The pause's bound as `RelaySettings` declares it, mirrored rather than read
# off the field: where the line is drawn is the claim.
THE_PAUSE_FLOOR = 0.0  # relay_poll_seconds: gt


@pytest.mark.unit
def test_a_non_positive_relay_pause_is_rejected() -> None:
    # A pause of nothing is a relay reading the log as fast as the database will
    # answer, for as long as there is nothing to say.
    Scenario() \
        .given(
            a_pause_that_never_pauses := THE_PAUSE_FLOOR
        ) \
        .when(
            attempting(
                lambda: as_handed(RelaySettings)(relay_poll_seconds=a_pause_that_never_pauses)
            )
        ) \
        .then(
            all_of(
                an_error_was_raised(ValidationError),
                the_error_mentioned("relay_poll_seconds")
            )
        )


@pytest.mark.unit
def test_the_shortest_relay_pause_is_kept() -> None:
    # The boundary the refusal above is drawn at, from the side a deployment
    # may choose: the nearest value above it. What is pinned is that the value
    # survived the validator rather than being quietly adjusted into range.
    Scenario() \
        .given(
            the_shortest_pause := math.nextafter(THE_PAUSE_FLOOR, math.inf)
        ) \
        .when(
            lambda: as_handed(RelaySettings)(relay_poll_seconds=the_shortest_pause
                                             ).relay_poll_seconds
        ) \
        .then(
            the_answer_was(the_shortest_pause)
        )


@pytest.mark.unit
def test_a_relay_with_no_patience_for_a_worker_is_rejected() -> None:
    # Every incident would be announced as one nobody has started on before a worker that
    # is up had time to take it.
    Scenario() \
        .given(
            no_patience := 0.0
        ) \
        .when(
            attempting(
                lambda: as_handed(RelaySettings)(
                    relay_says_nobody_started_after_seconds=no_patience
                )
            )
        ) \
        .then(
            all_of(
                an_error_was_raised(ValidationError),
                the_error_mentioned("relay_says_nobody_started_after_seconds")
            )
        )

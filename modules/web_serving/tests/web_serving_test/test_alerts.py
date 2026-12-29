"""Whom an application may be handed to hear alerts from.

What it does with a delivery is `component/`'s. This is what it refuses as it is built,
which each of the two applications refuses with it.
"""

from __future__ import annotations

from unittest.mock import create_autospec

import pytest
from alert_source import AlertSource
from argus_testkit import (
    Scenario,
    all_of,
    an_error_was_raised,
    attempting,
    the_error_mentioned,
)
from fastapi import FastAPI
from web_serving.alerts import hear_alerts_from

SOME_SENDER = "some-sender"
SOME_OTHER_SENDER = "some-other-sender"


@pytest.mark.unit
def test_an_application_handed_a_second_sender_of_alerts_is_refused() -> None:
    # Its rules would be looked up on the platform of the first, which has never heard
    # of them - so an alert it sent would be walked against nothing.
    two_senders = {name: create_autospec(AlertSource, instance=True)
                   for name in (SOME_SENDER, SOME_OTHER_SENDER)}

    Scenario() \
        .when(attempting(lambda: hear_alerts_from(FastAPI(), two_senders))) \
        .then(all_of(
            an_error_was_raised(ValueError),
            the_error_mentioned("sender of alerts"),
            the_error_mentioned(f"'{SOME_SENDER}'"),
            the_error_mentioned(f"'{SOME_OTHER_SENDER}'")
        ))

"""The chat platform as each process is given it.

What is posted there, where and how, is `communication`'s, and tested there. That the
webhook process believes what is signed with its secret is asked of its whole
application, in `tests/integration/test_the_addresses_configured_outside.py`.
"""

from __future__ import annotations

import pytest
from apps.adapters.chat import ChatSettings, the_chat_platform_read
from argus_testkit import (
    Scenario,
    all_of,
    an_error_was_raised,
    as_handed,
    attempting,
    the_error_mentioned,
)
from chat_platform import ChatDeliveryUnverified, ChatPlatformReads


@pytest.mark.unit
def test_a_process_that_only_asks_who_somebody_is_believes_no_delivery() -> None:
    # It holds no secret to believe one under. Were a delivery ever routed to it, a
    # person's words nobody vouched for could end an incident - so it refuses, and
    # says that the secret is what it lacks.
    Scenario() \
        .given(platform := _the_platform_of_a_process_that_asks()) \
        .when(attempting(lambda: platform.parse_delivery(b"dont care", headers={}))) \
        .then(all_of(
            an_error_was_raised(ChatDeliveryUnverified),
            the_error_mentioned("no signing secret is configured")
        ))


def _the_platform_of_a_process_that_asks() -> ChatPlatformReads:
    platform = the_chat_platform_read(as_handed(ChatSettings)(slack_bot_token="dont care"))

    if platform is None:
        raise AssertionError("Expected a platform to be built for a deployment holding a token.")

    return platform

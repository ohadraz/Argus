"""The platforms the webhook application hears, stood in for: each a pair of mocks, of what
it delivers and of what it is asked, since each is a vendor's to answer."""

from __future__ import annotations

from typing import Any
from unittest.mock import create_autospec

from argus_testkit import Assertion
from chat_platform import ChatPlatformDeliveries, ChatPlatformReads
from oncall_source import OnCallPlatformDeliveries, OnCallPlatformReads
from web_deliveries import HeardChat, HeardOnCall


def a_chat_platform() -> Any:
    """A chat platform nothing was told of: a case says what its halves answer."""
    return HeardChat(deliveries=create_autospec(ChatPlatformDeliveries, instance=True),
                     platform=create_autospec(ChatPlatformReads, instance=True))


def an_oncall_platform() -> Any:
    """An on-call platform nothing was told of: a case says what its halves answer."""
    return HeardOnCall(deliveries=create_autospec(OnCallPlatformDeliveries, instance=True),
                       platform=create_autospec(OnCallPlatformReads, instance=True))


def it_was_asked_nothing(platform: Any) -> Assertion[object]:
    def assertion(_: object) -> bool:
        if platform.method_calls:
            raise AssertionError(
                f"Expected the platform to be asked nothing, got {platform.method_calls}."
            )

        return True

    return assertion

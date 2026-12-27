"""The chat platform as each process is given it, and where Argus posts, as its
settings say it.

What is posted there, and how, is `communication`'s, and tested there. That the
webhook process believes what is signed with its secret is asked of its whole
application, in `tests/integration/test_the_addresses_configured_outside.py`.
"""

from __future__ import annotations

import pytest
from apps.adapters.chat import (
    ChatSettings,
    WhereArgusPosts,
    the_chat_platform_read,
    where_argus_posts,
)
from argus_testkit import (
    Assertion,
    Scenario,
    all_of,
    an_error_was_raised,
    as_handed,
    attempting,
    the_error_mentioned,
)
from chat_platform import ChatDeliveryUnverified, ChatPlatformReads

SOME_WAR_ROOM = "C0SOMEWARROOM"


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


@pytest.mark.unit
def test_write_ups_filed_in_a_channel_of_their_own_are_named_to_the_war_room() -> None:
    # Whoever followed the incident in the war room is told where its write-up is,
    # since nothing else said there would lead them to it.
    some_archive = "C0SOMEARCHIVE"

    Scenario() \
        .given(settings := _settings_posting_to(SOME_WAR_ROOM, archive=some_archive)) \
        .when(lambda: where_argus_posts(settings)) \
        .then(all_of(
            _the_war_room_is(SOME_WAR_ROOM),
            _write_ups_go_to(some_archive),
            _the_war_room_is_told_they_are_in(some_archive)
        ))


@pytest.mark.unit
def test_write_ups_filed_in_the_war_room_are_named_to_nobody() -> None:
    # With no archive the write-up is the next message in the war room, and a line
    # saying where to find it would point at itself.
    no_archive = ""

    Scenario() \
        .given(settings := _settings_posting_to(SOME_WAR_ROOM, archive=no_archive)) \
        .when(lambda: where_argus_posts(settings)) \
        .then(all_of(
            _the_war_room_is(SOME_WAR_ROOM),
            _write_ups_go_to(SOME_WAR_ROOM),
            _the_war_room_is_told_nothing_of_where_they_are()
        ))


def _the_platform_of_a_process_that_asks() -> ChatPlatformReads:
    platform = the_chat_platform_read(as_handed(ChatSettings)(slack_bot_token="dont care"))

    if platform is None:
        raise AssertionError("Expected a platform to be built for a deployment holding a token.")

    return platform


def _settings_posting_to(war_room: str, *, archive: str) -> ChatSettings:
    """A deployment reporting its incidents in `war_room`, whose write-ups are
    configured to go to `archive`."""
    return as_handed(ChatSettings)(slack_war_room_channel=war_room,
                                   slack_postmortem_channel=archive)


def _the_war_room_is(expected: str) -> Assertion[WhereArgusPosts]:
    """That incidents are reported in `expected`."""
    def assertion(posts: WhereArgusPosts) -> bool:
        if posts.war_room != expected:
            raise AssertionError(
                f"Expected incidents reported in [{expected}], got [{posts.war_room}]."
            )

        return True

    return assertion


def _write_ups_go_to(expected: str) -> Assertion[WhereArgusPosts]:
    """That write-ups are posted in `expected`."""
    def assertion(posts: WhereArgusPosts) -> bool:
        if posts.archive != expected:
            raise AssertionError(
                f"Expected write-ups posted in [{expected}], got [{posts.archive}]."
            )

        return True

    return assertion


def _the_war_room_is_told_they_are_in(expected: str) -> Assertion[WhereArgusPosts]:
    """That the war room is told a write-up was filed in `expected`."""
    def assertion(posts: WhereArgusPosts) -> bool:
        if posts.filed_in != expected:
            raise AssertionError(
                f"Expected the war room told a write-up was filed in [{expected}], "
                f"got [{posts.filed_in}]."
            )

        return True

    return assertion


def _the_war_room_is_told_nothing_of_where_they_are() -> Assertion[WhereArgusPosts]:
    """That the war room is told of no channel a write-up was filed in."""
    def assertion(posts: WhereArgusPosts) -> bool:
        if posts.filed_in:
            raise AssertionError(
                f"Expected the war room told of no channel a write-up was filed in, "
                f"got [{posts.filed_in}]."
            )

        return True

    return assertion

"""Where Argus posts, from the places a deployment names.

What is posted there, and how, is `test_saying.py`'s.
"""

from __future__ import annotations

import pytest
from argus_testkit import (
    Assertion,
    Scenario,
    all_of,
    an_error_was_raised,
    attempting,
    the_error_mentioned,
)
from communication.posting import WhereArgusPosts, where_argus_posts

SOME_WAR_ROOM = "C0SOMEWARROOM"
DONT_CARE_WHO_IS_BRIEFED = ""


@pytest.mark.unit
def test_write_ups_filed_in_a_channel_of_their_own_are_named_to_the_war_room() -> None:
    # Whoever followed the incident in the war room is told where its write-up is,
    # since nothing else said there would lead them to it.
    some_archive = "C0SOMEARCHIVE"

    Scenario() \
        .when(lambda: where_argus_posts(war_room=SOME_WAR_ROOM, archive=some_archive,
                                        briefed=DONT_CARE_WHO_IS_BRIEFED)) \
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
        .when(lambda: where_argus_posts(war_room=SOME_WAR_ROOM, archive=no_archive,
                                        briefed=DONT_CARE_WHO_IS_BRIEFED)) \
        .then(all_of(
            _the_war_room_is(SOME_WAR_ROOM),
            _write_ups_go_to(SOME_WAR_ROOM),
            _the_war_room_is_told_nothing_of_where_they_are()
        ))


@pytest.mark.unit
@pytest.mark.parametrize("place", ["war_room", "archive", "briefed"])
def test_a_place_whose_threads_could_not_be_found_again_is_refused(place: str) -> None:
    # As the process that posts starts, and not once an incident is told and every
    # reply to it goes unheard.
    a_channel_holding_what_a_place_is_split_at = "spaces/AAAA"
    configured = {"war_room": SOME_WAR_ROOM, "archive": "", "briefed": "",
                  place: a_channel_holding_what_a_place_is_split_at}

    Scenario() \
        .given(configured) \
        .when(attempting(lambda: where_argus_posts(**configured))) \
        .then(all_of(
            an_error_was_raised(ValueError),
            the_error_mentioned(a_channel_holding_what_a_place_is_split_at)
        ))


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

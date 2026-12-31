"""Entries discarded from the cache: the write, and the words for it."""

from __future__ import annotations

import pytest
from argus_testkit import Scenario, all_of
from mitigation.kinds import DiscardCacheEntriesKind

from mitigation_test.framework.builders import a_discard_removing, the_writes
from mitigation_test.framework.kinds import (
    SOME_CACHE_KEY,
    SOME_OTHER_SERVICE,
    a_discard_of,
    it_does_not_say,
    it_leaves,
    it_says,
    the_write_was_asked,
)


@pytest.mark.unit
def test_a_discard_reports_the_count_the_store_gave_back() -> None:
    # The figure is the store's, and that is the whole reason this action can be
    # judged by its own answer. Three keys were named and the store found two of
    # them: an entry something else had already discarded is an entry absent,
    # which is what the incident needed - so two is honest and three would be a
    # number Argus made up about a world it had not looked at.
    #
    # Bracketed, as every figure a detail quotes is, so the assertion cannot be
    # satisfied by a digit that happens to fall in some other part of the line.
    some_keys = (
        SOME_CACHE_KEY,
        "io-shop:summary:shopper-7",
        "io-shop:summary:shopper-9"
    )
    fewer_than_were_named = len(some_keys) - 1

    Scenario() \
        .given(the_store_found_fewer := a_discard_removing(fewer_than_were_named)) \
        .when(
            lambda: DiscardCacheEntriesKind().perform(
                a_discard_of(*some_keys), None,
                the_writes(discard_cache_entries=the_store_found_fewer)
            )
        ) \
        .then(all_of(
            it_says(f"[{fewer_than_were_named}]"),
            it_does_not_say(f"[{len(some_keys)}]")
        ))


@pytest.mark.unit
def test_a_discard_is_made_in_the_cache_of_the_service_the_action_names() -> None:
    dont_care_count = 1

    Scenario() \
        .given(discarding := a_discard_removing(dont_care_count)) \
        .when(
            lambda: DiscardCacheEntriesKind().perform(
                a_discard_of(SOME_CACHE_KEY), None, the_writes(discard_cache_entries=discarding)
            )
        ) \
        .then(the_write_was_asked(discarding, SOME_OTHER_SERVICE, (SOME_CACHE_KEY,)))


@pytest.mark.unit
def test_a_discard_leaves_no_way_back() -> None:
    # The only action that changes something persistent and still owes no undo.
    # A restart records no descriptor because it changed nothing to record; this
    # changed something and there is nothing to restore: the entries were a copy
    # of records it never touched, so writing the old figures back would be
    # recreating the incident.
    dont_care_count = 1

    Scenario() \
        .given(the_store_found_it := a_discard_removing(dont_care_count)) \
        .when(
            lambda: DiscardCacheEntriesKind().perform(
                a_discard_of(SOME_CACHE_KEY), None,
                the_writes(discard_cache_entries=the_store_found_it)
            )
        ) \
        .then(it_leaves(None))

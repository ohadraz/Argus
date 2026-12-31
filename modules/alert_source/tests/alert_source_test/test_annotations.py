"""What a rule says to Argus in its annotations, read the same whichever sender
carries them.

That Grafana's adapter hands them over is asked there (`test_grafana`).
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any

import pytest
from alert_source.annotations import (
    CLAIM_ANNOTATION,
    KEYS_ARE_SEPARATED_BY,
    ONSET_ANNOTATION,
    STALE_ENTRIES_FOUND_ANNOTATION,
    STALE_ENTRY_KEYS_ANNOTATION,
    SUMMARY_ANNOTATION,
    WhatTheRuleSays,
    what_the_rule_says,
)
from argus_testkit import (
    Assertion,
    Scenario,
    all_of,
    one_record_was_logged,
    the_answer_was,
)
from core.models import AlarmClaim

A_CLAIM_NO_RULE_OF_ARGUS_S_MAKES = "whatever-some-other-tool-writes"

# What a rule that says nothing is read as.
NOTHING_SAID = WhatTheRuleSays(summary=None, stated_onset=None,
                               claim=AlarmClaim.A_SERIES_CONDITION,
                               stale_entry_keys=None, stale_entries_found=None)

THE_ANNOTATIONS_LOGGER = "alert_source.annotations"
LEFT_OUT_UNREAD = "an annotation could not be read, and is left out"
LEFT_OUT_NOT_AGREEING = "stale entries do not agree with their count, and are left out"

SOME_KEY = "product:7"


@pytest.mark.unit
def test_each_thing_a_rule_says_is_read_from_the_annotation_of_its_name() -> None:
    some_summary = "the error rate is above 5%"
    some_onset = datetime(2026, 8, 30, 10, 12, tzinfo=UTC)
    some_claim = next(each for each in AlarmClaim if each is not AlarmClaim.A_SERIES_CONDITION)
    some_key, another_key = "product:7", "product:8"

    Scenario() \
        .given(annotations := {
            SUMMARY_ANNOTATION: some_summary,
            ONSET_ANNOTATION: "2026-08-30T10:12:00Z",
            CLAIM_ANNOTATION: some_claim.value,
            STALE_ENTRY_KEYS_ANNOTATION: f"{some_key}{KEYS_ARE_SEPARATED_BY}{another_key}",
            STALE_ENTRIES_FOUND_ANNOTATION: "2"
        }) \
        .when(lambda: what_the_rule_says(annotations)) \
        .then(the_answer_was(WhatTheRuleSays(
            summary=some_summary,
            stated_onset=some_onset,
            claim=some_claim,
            stale_entry_keys=(some_key, another_key),
            stale_entries_found=2
        )))


@pytest.mark.unit
@pytest.mark.parametrize("annotations", [
    pytest.param({}, id="no-annotation"),
    pytest.param({"runbook_url": "https://runbooks.example/errors"}, id="somebody-else-s"),
    pytest.param({STALE_ENTRY_KEYS_ANNOTATION: ""}, id="a-template-that-rendered-no-key"),
    pytest.param({CLAIM_ANNOTATION: A_CLAIM_NO_RULE_OF_ARGUS_S_MAKES}, id="a-claim-unknown-here")
])
def test_what_a_rule_leaves_out_is_said_to_be_left_out(annotations: dict[str, str]) -> None:
    # No key and an empty list of them are two claims: the second says a check
    # compared a cache with its records and found everything in order. And a rule
    # whose claim is not one of these was written by somebody else, for a series.
    Scenario() \
        .given(annotations) \
        .when(lambda: what_the_rule_says(annotations)) \
        .then(the_answer_was(NOTHING_SAID))


@pytest.mark.unit
@pytest.mark.parametrize("written", [
    pytest.param("2026-08-30T10:12:00Z", id="in-utc"),
    pytest.param("2026-08-30T13:12:00+03:00", id="in-a-zone-of-its-own"),
    pytest.param("2026-08-30T10:12:00", id="with-no-zone"),
    pytest.param("1788084720", id="in-unix-seconds")
])
def test_an_onset_is_one_moment_however_the_rule_writes_it(written: str) -> None:
    # One with no zone is read as UTC. Left without, it could not be compared with
    # any moment the walk measures.
    Scenario() \
        .given(annotations := {ONSET_ANNOTATION: written}) \
        .when(lambda: what_the_rule_says(annotations).stated_onset) \
        .then(the_answer_was(datetime(2026, 8, 30, 10, 12, tzinfo=UTC)))


@pytest.mark.unit
@pytest.mark.parametrize("written", ["", "kuki-last-week"], ids=["left-empty", "no-moment"])
def test_an_onset_that_cannot_be_read_is_left_out_and_said(
    written: str, caplog: pytest.LogCaptureFixture
) -> None:
    # Refused with the alert, a template that rendered nothing is an incident
    # nobody is told about.
    Scenario() \
        .given(annotations := {ONSET_ANNOTATION: written}) \
        .when(lambda: what_the_rule_says(annotations)) \
        .then(all_of(
            the_answer_was(NOTHING_SAID),
            one_record_was_logged(caplog, THE_ANNOTATIONS_LOGGER, logging.WARNING,
                                  LEFT_OUT_UNREAD, values={"annotation": ONSET_ANNOTATION}),
            _no_record_held("kuki", caplog)
        ))


@pytest.mark.unit
@pytest.mark.parametrize(("annotations", "keys", "found"), [
    pytest.param({STALE_ENTRY_KEYS_ANNOTATION: SOME_KEY}, (SOME_KEY,), None,
                 id="keys-and-no-count"),
    pytest.param({STALE_ENTRIES_FOUND_ANNOTATION: "40"}, None, 40, id="a-count-and-no-keys"),
    pytest.param({STALE_ENTRY_KEYS_ANNOTATION: "", STALE_ENTRIES_FOUND_ANNOTATION: "40"}, None, 40,
                 id="a-count-and-a-template-that-rendered-no-key")
])
def test_keys_and_a_count_are_each_read_where_the_other_is_not_there(
    annotations: Mapping[str, str], keys: tuple[str, ...] | None, found: int | None,
    caplog: pytest.LogCaptureFixture
) -> None:
    # A rule that gives one of the two has said less, and nothing contradictory.
    Scenario() \
        .given(annotations) \
        .when(lambda: what_the_rule_says(annotations)) \
        .then(all_of(
            _the_stale_entries_are(keys, found),
            _nothing_was_logged(caplog)
        ))


@pytest.mark.unit
def test_a_count_written_as_a_decimal_is_the_number_it_is() -> None:
    # What a template renders of a query's value, which is a decimal always.
    forty_keys = tuple(f"product:{each}" for each in range(40))

    Scenario() \
        .given(annotations := {
            STALE_ENTRY_KEYS_ANNOTATION: KEYS_ARE_SEPARATED_BY.join(forty_keys),
            STALE_ENTRIES_FOUND_ANNOTATION: "40.0"
        }) \
        .when(lambda: what_the_rule_says(annotations)) \
        .then(_the_stale_entries_are(forty_keys, len(forty_keys)))


@pytest.mark.unit
@pytest.mark.parametrize(("listed", "counted", "keys", "found"), [
    pytest.param("product:7,product:8,product:9", "40", 3, 40, id="a-list-cut-short"),
    pytest.param("product:7,kuki", "1", 2, 1, id="a-key-with-a-comma-in-it")
])
def test_keys_that_do_not_agree_with_their_count_are_left_out_with_it_and_said(
    listed: str, counted: str, keys: int, found: int, caplog: pytest.LogCaptureFixture
) -> None:
    # Nothing here can say which of the two is wrong, so what would be acted on is
    # not what was found.
    Scenario() \
        .given(annotations := {
            STALE_ENTRY_KEYS_ANNOTATION: listed,
            STALE_ENTRIES_FOUND_ANNOTATION: counted
        }) \
        .when(lambda: what_the_rule_says(annotations)) \
        .then(all_of(
            the_answer_was(NOTHING_SAID),
            one_record_was_logged(caplog, THE_ANNOTATIONS_LOGGER, logging.WARNING,
                                  LEFT_OUT_NOT_AGREEING,
                                  values={"annotation": STALE_ENTRY_KEYS_ANNOTATION,
                                          "keys_listed": keys, "entries_found": found}),
            _no_record_held("product:7", caplog)
        ))


@pytest.mark.unit
@pytest.mark.parametrize("beside_it", [
    pytest.param({STALE_ENTRY_KEYS_ANNOTATION: SOME_KEY}, id="keys-listed"),
    pytest.param({}, id="no-keys")
])
@pytest.mark.parametrize("counted", ["", "kuki-many", "1.5"],
                         ids=["left-empty", "a-word", "a-half"])
def test_a_count_that_cannot_be_read_takes_the_keys_with_it_and_is_said(
    counted: str, beside_it: Mapping[str, str], caplog: pytest.LogCaptureFixture
) -> None:
    # Nothing then says that the list is whole.
    Scenario() \
        .given(annotations := {**beside_it, STALE_ENTRIES_FOUND_ANNOTATION: counted}) \
        .when(lambda: what_the_rule_says(annotations)) \
        .then(all_of(
            the_answer_was(NOTHING_SAID),
            one_record_was_logged(caplog, THE_ANNOTATIONS_LOGGER, logging.WARNING,
                                  LEFT_OUT_UNREAD,
                                  values={"annotation": STALE_ENTRIES_FOUND_ANNOTATION}),
            _no_record_held("kuki", caplog),
            _no_record_held(SOME_KEY, caplog)
        ))


@pytest.mark.unit
def test_a_claim_it_does_not_recognise_is_logged_as_a_warning(
    caplog: pytest.LogCaptureFixture
) -> None:
    # Read conservatively rather than refused - and said, because a rule that
    # meant something by it is being read as meaning something else, and only
    # whoever wrote the rule can say which.
    Scenario() \
        .given(annotations := {CLAIM_ANNOTATION: A_CLAIM_NO_RULE_OF_ARGUS_S_MAKES}) \
        .when(lambda: what_the_rule_says(annotations)) \
        .then(
            one_record_was_logged(caplog, "alert_source.annotations", logging.WARNING,
                                  "unknown claim annotation",
                                  values={"claim": A_CLAIM_NO_RULE_OF_ARGUS_S_MAKES})
        )


def _the_stale_entries_are(keys: tuple[str, ...] | None,
                           found: int | None) -> Assertion[WhatTheRuleSays]:
    def assertion(said: WhatTheRuleSays) -> bool:
        read = (said.stale_entry_keys, said.stale_entries_found)

        if read != (keys, found):
            raise AssertionError(f"Expected the stale entries [{(keys, found)}], got [{read}].")

        return True

    return assertion


def _no_record_held(held: str, caplog: pytest.LogCaptureFixture) -> Assertion[Any]:
    """What a notification holds is the estate's, and is not written to the log."""
    def assertion(_: Any) -> bool:
        whole = [str(vars(record)) for record in caplog.records]

        if any(held in each for each in whole):
            raise AssertionError(f"Expected [{held}] in no record, got {whole}.")

        return True

    return assertion


def _nothing_was_logged(caplog: pytest.LogCaptureFixture) -> Assertion[Any]:
    def assertion(_: Any) -> bool:
        said = [record.getMessage() for record in caplog.records]

        if said:
            raise AssertionError(f"Expected nothing to be logged, got {said}.")

        return True

    return assertion

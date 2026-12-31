"""What a rule says to Argus in its annotations, read the same whichever sender
carries them.

That Grafana's adapter hands them over is asked there (`test_grafana`).
"""

from __future__ import annotations

import logging

import pytest
from alert_source.annotations import (
    CLAIM_ANNOTATION,
    KEYS_ARE_SEPARATED_BY,
    ONSET_ANNOTATION,
    STALE_ENTRIES_FOUND_ANNOTATION,
    STALE_ENTRY_KEYS_ANNOTATION,
    SUMMARY_ANNOTATION,
    what_the_rule_says,
)
from argus_testkit import Scenario, one_record_was_logged, the_answer_was
from core.models import AlarmClaim

A_CLAIM_NO_RULE_OF_ARGUS_S_MAKES = "whatever-some-other-tool-writes"

# What a rule that says nothing is read as.
NOTHING_SAID = dict(summary=None, stated_onset=None, claim=AlarmClaim.A_SERIES_CONDITION,
                    stale_entry_keys=None, stale_entries_found=None)


@pytest.mark.unit
def test_each_thing_a_rule_says_is_read_from_the_annotation_of_its_name() -> None:
    some_summary = "the error rate is above 5%"
    some_onset = "2026-08-30T10:12:00Z"
    some_claim = next(each for each in AlarmClaim if each is not AlarmClaim.A_SERIES_CONDITION)
    some_key, another_key = "product:7", "product:8"

    Scenario() \
        .given(annotations := {
            SUMMARY_ANNOTATION: some_summary,
            ONSET_ANNOTATION: some_onset,
            CLAIM_ANNOTATION: some_claim.value,
            STALE_ENTRY_KEYS_ANNOTATION: f"{some_key}{KEYS_ARE_SEPARATED_BY}{another_key}",
            STALE_ENTRIES_FOUND_ANNOTATION: "2"
        }) \
        .when(lambda: what_the_rule_says(annotations)) \
        .then(the_answer_was(dict(
            summary=some_summary,
            stated_onset=some_onset,
            claim=some_claim,
            stale_entry_keys=(some_key, another_key),
            stale_entries_found="2"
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

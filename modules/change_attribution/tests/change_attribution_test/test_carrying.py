"""Which of the recorded deploys carried what a candidate blamed, asked of the rule
itself: which deploys it credits, by when they were made, and which change a candidate
names outright. How a diff is read is `test_diffs.py`'s, so the diffs here are one key
moving in one file.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import NamedTuple

import pytest
from argus_testkit import Assertion, Scenario
from argus_testkit.assertions import the_answer_was
from change_attribution import (
    names_the_change,
    the_deploys_that_carried,
    the_diffs_that_carry,
    the_file_and_key,
)
from core import parse_iso
from evidence_contract import ChangeEvent, ChangeKind, FileRead

SOME_FILE = "deploy/values-production.yaml"
ANOTHER_FILE = "deploy/values-staging.yaml"
SOME_REVISION = "26f1d7e2c82ce2abff8f9b6424dc226f4f37fed2"
ANOTHER_REVISION = "4c810f22894e612ced87f5ee3f3062dfeb785050"

THE_MOMENT = datetime(2026, 8, 20, 11, 6, tzinfo=UTC)
BEFORE_IT = "2026-08-20T11:03:00Z"
AT_IT = "2026-08-20T11:06:00Z"
AFTER_IT = "2026-08-20T11:07:00Z"

# The setting blamed, moving as the candidate says it did, and one beside it.
THE_SETTING_MOVED = [" cache:", "-  port: 6379", "+  port: 6380"]
ANOTHER_SETTING_MOVED = [" cache:", "-  ttl: 60", "+  ttl: 90"]


class _Candidate(NamedTuple):
    subject: str | None
    from_state: str | None = None
    to_state: str | None = None


THE_SETTING_BLAMED = _Candidate(f"{SOME_FILE}:cache.port", "6379", "6380")


@pytest.mark.unit
def test_a_setting_one_of_two_deploys_moved_was_carried_by_that_one() -> None:
    # Both touched the file. Told by the file alone, neither could be blamed.
    Scenario() \
        .given(
            deploys := [_a_deploy_of(SOME_REVISION), _a_deploy_of(ANOTHER_REVISION)],
            changed := {SOME_REVISION: [_a_file_with(ANOTHER_SETTING_MOVED)],
                        ANOTHER_REVISION: [_a_file_with(THE_SETTING_MOVED)]}
        ) \
        .when(lambda: the_deploys_that_carried(THE_SETTING_BLAMED, deploys, changed, by=None)) \
        .then(_they_are_of(ANOTHER_REVISION))


@pytest.mark.unit
def test_a_deploy_that_moved_another_setting_carried_nothing() -> None:
    # It touched the file the candidate names, and not what the candidate blames.
    Scenario() \
        .given(
            deploys := [_a_deploy_of(SOME_REVISION)],
            changed := {SOME_REVISION: [_a_file_with(ANOTHER_SETTING_MOVED)]}
        ) \
        .when(lambda: the_deploys_that_carried(THE_SETTING_BLAMED, deploys, changed, by=None)) \
        .then(_they_are_of())


@pytest.mark.unit
@pytest.mark.parametrize("subject", [f"{SOME_FILE}:cache.port", "cache.port"],
                         ids=["named-with-its-file", "named-with-no-file"])
def test_a_setting_one_deploy_moved_was_carried_by_it(subject: str) -> None:
    Scenario() \
        .given(
            blamed := _Candidate(subject, "6379", "6380"),
            deploys := [_a_deploy_of(SOME_REVISION)],
            changed := {SOME_REVISION: [_a_file_with(THE_SETTING_MOVED)]}
        ) \
        .when(lambda: the_deploys_that_carried(blamed, deploys, changed, by=None)) \
        .then(_they_are_of(SOME_REVISION))


@pytest.mark.unit
def test_a_setting_two_deploys_moved_was_carried_by_both_in_their_order() -> None:
    # Which of them did it is not the rule's to say.
    Scenario() \
        .given(
            deploys := [_a_deploy_of(ANOTHER_REVISION), _a_deploy_of(SOME_REVISION)],
            changed := {SOME_REVISION: [_a_file_with(THE_SETTING_MOVED)],
                        ANOTHER_REVISION: [_a_file_with(THE_SETTING_MOVED)]}
        ) \
        .when(lambda: the_deploys_that_carried(THE_SETTING_BLAMED, deploys, changed, by=None)) \
        .then(_they_are_of(ANOTHER_REVISION, SOME_REVISION))


@pytest.mark.unit
def test_a_deploy_nobody_read_the_diff_of_carried_nothing() -> None:
    Scenario() \
        .given(
            deploys := [_a_deploy_of(SOME_REVISION)],
            changed := {ANOTHER_REVISION: [_a_file_with(THE_SETTING_MOVED)]}
        ) \
        .when(lambda: the_deploys_that_carried(THE_SETTING_BLAMED, deploys, changed, by=None)) \
        .then(_they_are_of())


@pytest.mark.unit
def test_a_diff_carries_a_setting_whether_or_not_its_deploy_is_known() -> None:
    Scenario() \
        .given(
            changed := {SOME_REVISION: [_a_file_with(THE_SETTING_MOVED)],
                        ANOTHER_REVISION: [_a_file_with(ANOTHER_SETTING_MOVED)]}
        ) \
        .when(lambda: the_diffs_that_carry(THE_SETTING_BLAMED, changed)) \
        .then(the_answer_was({SOME_REVISION}))


@pytest.mark.unit
@pytest.mark.parametrize(("made_at", "by", "carried"), [
    (BEFORE_IT, THE_MOMENT, [SOME_REVISION]),
    (AT_IT, THE_MOMENT, [SOME_REVISION]),
    (AFTER_IT, THE_MOMENT, []),
    (AFTER_IT, None, [SOME_REVISION])
], ids=["before-the-moment", "at-the-moment", "after-the-moment", "no-moment-given"])
def test_a_deploy_carried_it_only_by_the_moment_given(
        made_at: str, by: datetime | None, carried: list[str]) -> None:
    Scenario() \
        .given(
            deploys := [_a_deploy_of(SOME_REVISION, at=made_at)],
            changed := {SOME_REVISION: [_a_file_with(THE_SETTING_MOVED)]}
        ) \
        .when(lambda: the_deploys_that_carried(THE_SETTING_BLAMED, deploys, changed, by=by)) \
        .then(_they_are_of(*carried))


@pytest.mark.unit
@pytest.mark.parametrize("blamed", [
    _Candidate(None),
    _Candidate(SOME_FILE, from_state="6379"),
    _Candidate(SOME_FILE, to_state="6380")
], ids=["naming-nothing", "naming-only-what-it-left", "naming-only-what-it-went-to"])
def test_a_candidate_that_says_too_little_blames_no_deploy(blamed: _Candidate) -> None:
    Scenario() \
        .given(
            deploys := [_a_deploy_of(SOME_REVISION)],
            changed := {SOME_REVISION: [_a_file_with(THE_SETTING_MOVED)]}
        ) \
        .when(lambda: the_deploys_that_carried(blamed, deploys, changed, by=None)) \
        .then(_they_are_of())


@pytest.mark.unit
@pytest.mark.parametrize(("blamed", "named"), [
    (_Candidate(SOME_REVISION), True),
    (_Candidate("the month total", "kept", f"dropped by {SOME_REVISION}."), True),
    (_Candidate("the month total", SOME_REVISION, ANOTHER_REVISION), False),
    (_Candidate("the month total", "kept", f"{SOME_REVISION}0"), False),
    (_Candidate(f"the deploy of {SOME_REVISION}"), False),
    (_Candidate(None), False)
], ids=["as-its-subject", "in-the-state-it-moved-to", "in-the-state-it-left",
        "inside-a-longer-name", "in-the-words-of-its-subject", "naming-nothing"])
def test_a_change_is_named_by_the_subject_or_by_the_state_it_moved_to(
        blamed: _Candidate, *, named: bool) -> None:
    Scenario() \
        .given(blamed) \
        .when(lambda: names_the_change(blamed, SOME_REVISION)) \
        .then(the_answer_was(named))


@pytest.mark.unit
@pytest.mark.parametrize(("subject", "file_and_key"), [
    (SOME_FILE, (SOME_FILE, "")),
    (f"{SOME_FILE}:cache.port", (SOME_FILE, "cache.port")),
    (f"{SOME_FILE} cache.port", (SOME_FILE, "cache.port")),
    (f"{ANOTHER_FILE} cache.port", (ANOTHER_FILE, "cache.port")),
    ("values.yaml:cache.port", ("values.yaml", "cache.port")),
    ("cache.port", (None, "cache.port")),
    ("metrics port name", (None, "metrics port name"))
], ids=["a-file-alone", "a-key-after-a-colon", "a-key-after-a-space",
        "a-file-no-diff-names-told-by-its-path", "a-file-no-diff-names-told-by-its-colon",
        "a-key-alone", "a-setting-in-words"])
def test_a_subject_is_read_as_the_file_it_names_and_the_key_in_it(
        subject: str, file_and_key: tuple[str | None, str]) -> None:
    Scenario() \
        .given(changed := {SOME_REVISION: [_a_file_with(THE_SETTING_MOVED)]}) \
        .when(lambda: the_file_and_key(subject, changed)) \
        .then(the_answer_was(file_and_key))


def _a_deploy_of(revision: str, at: str = BEFORE_IT) -> ChangeEvent:
    return ChangeEvent(kind=ChangeKind.DEPLOY, occurred_at=parse_iso(at), reference=revision,
                       summary="dont-care-summary")


def _a_file_with(moved: list[str]) -> FileRead:
    return FileRead(path=SOME_FILE, status="modified", patch=["@@ -1,3 +1,3 @@", *moved])


def _they_are_of(*revisions: str) -> Assertion[list[ChangeEvent]]:
    def assertion(carried: list[ChangeEvent]) -> bool:
        found = [deploy.reference for deploy in carried]
        if found != list(revisions):
            raise AssertionError(
                f"Expected what was blamed to be carried by the deploys of {list(revisions)}, "
                f"and it was by those of {found}."
            )

        return True

    return assertion

"""What one deploy's diff did to a setting, read off the lines of its patch: whose key a
line sets, which values it went between, and what says nothing - a comment, a key of the
same last name elsewhere, a value inside a longer one.
"""

from __future__ import annotations

import pytest
from argus_testkit import Assertion, Scenario
from change_attribution.diffs import it_carries
from evidence_contract import FileRead

SOME_FILE = "deploy/values-production.yaml"
ANOTHER_FILE = "deploy/values-staging.yaml"
NO_FILE_NAMED = None
NO_KEY_NAMED = ""

A_HEADER = "@@ -1,3 +1,3 @@"
UNDER_THE_CACHE = "@@ -24,4 +24,4 @@ cache:"
THE_PORT_MOVED = ["-  port: 6379", "+  port: 6380"]


@pytest.mark.unit
@pytest.mark.parametrize("patch", [
    [A_HEADER, " cache:", *THE_PORT_MOVED],
    [A_HEADER, "-cache.port: 6379", "+cache.port: 6380"],
    [UNDER_THE_CACHE, "   host: some-host", *THE_PORT_MOVED],
    [A_HEADER, " cache:", " # queue: another section", "", *THE_PORT_MOVED],
    [A_HEADER, " cache:", "-  port: 6379  # the primary", "+  port: 6380  # the replica"]
], ids=["nested", "flat", "its-section-in-the-header", "a-comment-and-a-blank-line-between",
        "its-values-followed-by-comments"])
def test_a_setting_moving_between_its_states_is_carried(patch: list[str]) -> None:
    Scenario() \
        .given(files := [_a_file_with(patch)]) \
        .when(lambda: it_carries(files, NO_FILE_NAMED, "cache.port", "6379", "6380")) \
        .then(_it_was_carried(expected=True))


@pytest.mark.unit
@pytest.mark.parametrize("patch", [
    [A_HEADER, " queue:", *THE_PORT_MOVED],
    ["@@ -24,4 +24,4 @@ queue:", "   host: some-host", *THE_PORT_MOVED],
    [UNDER_THE_CACHE, " queue:", *THE_PORT_MOVED],
    [A_HEADER, " cache:", "-  port: 16379", "+  port: 16380"],
    [A_HEADER, " cache:", "-  port: 6380", "+  port: 6379"],
    [A_HEADER, " cache:", "-  # port: 6379", "+  # port: 6380"],
    [A_HEADER, " cache:", "-  port: 6379", A_HEADER, " cache:", "+  port: 6380"]
], ids=["under-another-section", "another-section-in-the-header", "a-later-section-opens",
        "between-longer-values", "the-other-way", "in-a-comment", "half-in-each-of-two-hunks"])
def test_a_setting_that_did_not_move_between_its_states_is_not_carried(patch: list[str]) -> None:
    Scenario() \
        .given(files := [_a_file_with(patch)]) \
        .when(lambda: it_carries(files, NO_FILE_NAMED, "cache.port", "6379", "6380")) \
        .then(_it_was_carried(expected=False))


@pytest.mark.unit
@pytest.mark.parametrize(("patch", "carried"), [
    ([A_HEADER, " metrics:", "-  portName: metrics", "+  portName: http-metrics"], True),
    ([A_HEADER, " monitoring:", "-  scrapeTarget: metrics", "+  scrapeTarget: http-metrics"],
     False)
], ids=["a-key-of-two-of-its-words", "a-key-of-none-of-them"])
def test_a_setting_named_in_words_is_carried_by_a_key_that_shares_them(
        patch: list[str], *, carried: bool) -> None:
    # The two states alone would credit any key that moved between them.
    Scenario() \
        .given(files := [_a_file_with(patch)]) \
        .when(lambda: it_carries(files, NO_FILE_NAMED, "metrics port name",
                                 "metrics", "http-metrics")) \
        .then(_it_was_carried(expected=carried))


@pytest.mark.unit
@pytest.mark.parametrize(("path", "carried"), [(SOME_FILE, True), (ANOTHER_FILE, False)],
                         ids=["the-file-it-moved-in", "another-file"])
@pytest.mark.parametrize("states", [("6379", "6380"), (None, None)],
                         ids=["between-its-states", "with-no-states"])
def test_a_setting_named_with_its_file_is_looked_for_in_that_file_alone(
        path: str, states: tuple[str | None, str | None], *, carried: bool) -> None:
    from_state, to_state = states

    Scenario() \
        .given(files := [_a_file_with([A_HEADER, " cache:", *THE_PORT_MOVED]),
                         FileRead(path=ANOTHER_FILE, status="modified",
                                  patch=[A_HEADER, " cache:", "-  ttl: 60", "+  ttl: 90"])]) \
        .when(lambda: it_carries(files, path, "cache.port", from_state, to_state)) \
        .then(_it_was_carried(expected=carried))


@pytest.mark.unit
@pytest.mark.parametrize(("moved", "carried"), [
    (THE_PORT_MOVED, True),
    ([*THE_PORT_MOVED, "-  replicaPort: 6379", "+  replicaPort: 6380"], False),
    (["-  ttl: 60", "+  ttl: 90"], False)
], ids=["one-key", "two-keys", "no-key"])
def test_a_file_named_with_states_is_carried_where_one_of_its_keys_moved_between_them(
        moved: list[str], *, carried: bool) -> None:
    # Two such keys, and the diff cannot say which of them was meant.
    Scenario() \
        .given(files := [_a_file_with([A_HEADER, " cache:", *moved])]) \
        .when(lambda: it_carries(files, SOME_FILE, NO_KEY_NAMED, "6379", "6380")) \
        .then(_it_was_carried(expected=carried))


@pytest.mark.unit
@pytest.mark.parametrize(("path", "carried"), [(SOME_FILE, True), (ANOTHER_FILE, False)],
                         ids=["a-file-it-names", "a-file-it-does-not"])
def test_a_file_named_alone_is_carried_by_the_diff_that_names_it(
        path: str, *, carried: bool) -> None:
    # Its patch not shown: the name alone says that the deploy touched it.
    Scenario() \
        .given(files := [FileRead(path=SOME_FILE, status="modified")]) \
        .when(lambda: it_carries(files, path, NO_KEY_NAMED, None, None)) \
        .then(_it_was_carried(expected=carried))


def _a_file_with(patch: list[str]) -> FileRead:
    return FileRead(path=SOME_FILE, status="modified", patch=patch)


def _it_was_carried(*, expected: bool) -> Assertion[bool]:
    def assertion(carried: object) -> bool:
        if carried is not expected:
            raise AssertionError(
                f"Expected the diff {'to carry' if expected else 'not to carry'} what was "
                f"blamed, and it was read as one that {'does' if carried else 'does not'}."
            )

        return True

    return assertion

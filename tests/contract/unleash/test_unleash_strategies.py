"""What the real Unleash records when who gets a flag changes.

A flag that is on serves the users its strategies let through, so changing a
strategy, adding one or removing one changes what a service evaluates while no
switch moves. These cases hold what is read of that: which events it records,
what each says, and which of them are a switch's own - for Unleash gives a flag a
strategy as it is switched on, and switches one off with its last.

About the real one alone: that the double records the same is `test_unleash_double.py`'s,
beside this, and the provider asked is the Target Service's here as there. One case reads
what the shop itself left in its log as it started. Each case makes flags of its
own and archives them at the end, and reads the rows about those flags only: the
log is an audit log and keeps every other case's.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from typing import Any, Final
from uuid import uuid4

import httpx2
import psycopg
import pytest
from argus_testkit import Assertion, Scenario, all_of, calling, the_answer_was

from tests.contract.unleash.the_shops_unleash import (
    EVALUATION,
    EVALUATION_LOOKS,
    EVENT_SEARCH,
    FEATURES,
    REQUEST_TIMEOUT_SECONDS,
    SECONDS_BETWEEN_LOOKS,
    THE_ADMIN_TOKEN,
    THE_ENVIRONMENT,
    THE_FRONTEND_TOKEN,
    THE_PROJECT,
    THE_REAL_ONE,
    THE_REAL_ONE_S_DATABASE,
)

ENABLED: Final = "feature-environment-enabled"
DISABLED: Final = "feature-environment-disabled"
STRATEGY_ADDED: Final = "feature-strategy-add"
STRATEGY_UPDATED: Final = "feature-strategy-update"
STRATEGY_REMOVED: Final = "feature-strategy-remove"
SEGMENT_UPDATED: Final = "segment-updated"

# The two switches and the three changes of a strategy, as one search asks for them.
WHAT_CHANGES_A_FLAG: Final = (
    f"IS_ANY_OF:{ENABLED},{DISABLED},{STRATEGY_ADDED},{STRATEGY_UPDATED},{STRATEGY_REMOVED}"
)

SEGMENTS: Final = "/api/admin/segments"
STRATEGY_TYPES: Final = "/api/admin/strategies"

# The strategy Unleash gives a flag of its own accord, and the shop gives each of its.
GRADUAL_ROLLOUT: Final = "flexibleRollout"
EVERYBODY: Final = "100"
ITS_SHARE: Final = "rollout"
# One from before it: a server set up today has no such type, and one brought up from an
# older release has it still. A custom type of the same name is evaluated by the same code.
AN_OLDER_ROLLOUT: Final = "gradualRolloutUserId"
AN_OLDER_ROLLOUT_S_SHARE: Final = "percentage"

# The flag the shop's compose file writes into the provider's database, on and with
# no strategy, and the shop gives one through the API as it starts.
THE_FLAG_SEEDED_ON: Final = "legacy-checkout-fallback"


@dataclass(frozen=True)
class _Unleash:
    """The real one, and every flag, segment and strategy type a case made there."""

    admin: httpx2.Client
    flags: list[str] = field(default_factory=list)
    segments: list[int] = field(default_factory=list)
    types: list[str] = field(default_factory=list)

    def a_flag(self) -> str:
        """A new flag, off and with no strategy."""
        flag = self._a_name()
        self.admin.post(FEATURES, json={"name": flag}).raise_for_status()
        self.flags.append(flag)

        return flag

    def a_flag_that_is_on(self) -> str:
        """A new flag, switched on: with the one strategy Unleash gives it."""
        flag = self.a_flag()
        self.switch_on(flag)

        return flag

    def a_flag_on_with_no_strategy(self) -> str:
        """A flag written on into the database, which records nothing: no route of
        Unleash's leaves a flag so."""
        flag = self._a_name()

        with psycopg.connect(THE_REAL_ONE_S_DATABASE) as database:
            database.execute("INSERT INTO features (name, description, type, project) "
                             "VALUES (%s, '', 'release', %s)", (flag, THE_PROJECT))
            database.execute("INSERT INTO feature_environments (environment, feature_name, enabled)"
                             " VALUES (%s, %s, true)", (THE_ENVIRONMENT, flag))

        self.flags.append(flag)

        return flag

    def switch_on(self, flag: str) -> None:
        self.admin.post(f"{_here(flag)}/on").raise_for_status()

    def add_strategy(self, flag: str, **of: Any) -> str:
        """Another strategy on `flag`, by its id."""
        added: str = self.admin.post(
            f"{_here(flag)}/strategies", json=_a_strategy(flag, **of)
        ).raise_for_status().json()["id"]

        return added

    def update_strategy(self, flag: str, strategy: str, **to: Any) -> None:
        self.admin.put(f"{_here(flag)}/strategies/{strategy}",
                       json=_a_strategy(flag, **to)).raise_for_status()

    def remove_strategy(self, flag: str, strategy: str) -> None:
        self.admin.delete(f"{_here(flag)}/strategies/{strategy}").raise_for_status()

    def a_segment_of(self, *users: str) -> int:
        """A new segment holding `users`, by its id."""
        segment: int = self.admin.post(
            SEGMENTS, json=_a_segment(self._a_name(), *users)
        ).raise_for_status().json()["id"]
        self.segments.append(segment)

        return segment

    def update_segment(self, segment: int, *users: str) -> None:
        name = self.admin.get(f"{SEGMENTS}/{segment}").raise_for_status().json()["name"]
        self.admin.put(f"{SEGMENTS}/{segment}", json=_a_segment(name, *users)).raise_for_status()

    def delete_segment(self, segment: int) -> None:
        self.admin.delete(f"{SEGMENTS}/{segment}").raise_for_status()
        self.segments.remove(segment)

    def asked_what_uses(self, segment: int) -> int:
        """The status a read of what uses `segment` is answered with."""
        return self.admin.get(f"{SEGMENTS}/{segment}/strategies").status_code

    def archive(self, flag: str) -> None:
        self.admin.delete(f"{FEATURES}/{flag}").raise_for_status()
        self.flags.remove(flag)

    def asked_for(self, flag: str) -> int:
        """The status a read of `flag` is answered with."""
        return self.admin.get(f"{FEATURES}/{flag}").status_code

    def used_by(self, segment: int) -> list[tuple[str, str, str]]:
        """Where Unleash says `segment` is used: each flag, its project and environment."""
        strategies = self.admin.get(
            f"{SEGMENTS}/{segment}/strategies"
        ).raise_for_status().json()["strategies"]

        return sorted((strategy["featureName"], strategy["projectId"], strategy["environment"])
                      for strategy in strategies)

    def read(self, flag: str) -> dict[str, Any]:
        """The flag in this environment, as the admin read tells it."""
        environments = self.admin.get(
            f"{FEATURES}/{flag}"
        ).raise_for_status().json()["environments"]
        found: dict[str, Any] = next(environment for environment in environments
                                     if environment["name"] == THE_ENVIRONMENT)

        return found

    def only_strategy_of(self, flag: str) -> str:
        [strategy] = self.read(flag)["strategies"]
        found: str = strategy["id"]

        return found

    def search(self, **query: str) -> list[dict[str, Any]]:
        """The rows a search finds, oldest first by the order they were recorded in."""
        found = self.admin.get(EVENT_SEARCH, params=query).raise_for_status().json()["events"]

        return sorted(found, key=lambda row: int(row["id"]))

    def recorded_of(self, flag: str) -> list[dict[str, Any]]:
        """Everything that changed what `flag` evaluates to here, oldest first - by
        the search an adapter makes, which filters by the environment."""
        return self.search(type=WHAT_CHANGES_A_FLAG, environment=f"IS:{THE_ENVIRONMENT}",
                           feature=f"IS:{flag}")

    def recorded_by(self, flag: str, change: Callable[[], object]) -> list[dict[str, Any]]:
        """What `change` alone added to that."""
        before = {row["id"] for row in self.recorded_of(flag)}
        change()

        return [row for row in self.recorded_of(flag) if row["id"] not in before]

    def serves_everybody_once_it_is_read(self, flag: str) -> bool:
        """Whether evaluation, asked with no user, lists `flag`, within the wait the
        adapter gives it. Evaluation reads the flags again after an event, and a flag
        written to the database recorded none: another's switch has it read."""
        self.a_flag_that_is_on()

        for _ in range(EVALUATION_LOOKS):
            toggles = self.admin.get(
                EVALUATION, headers={"Authorization": THE_FRONTEND_TOKEN}
            ).raise_for_status().json()["toggles"]

            if flag in {toggle["name"] for toggle in toggles}:
                return True

            time.sleep(SECONDS_BETWEEN_LOOKS)

        return False

    def has_the_type(self, strategy: str, parameter: str) -> None:
        """A type of strategy defined where the server has none of that name."""
        held = self.admin.get(STRATEGY_TYPES).raise_for_status().json()["strategies"]

        if strategy in {each["name"] for each in held}:
            return

        self.admin.post(STRATEGY_TYPES, json={"name": strategy, "parameters": [
            {"name": parameter, "type": "string", "description": "", "required": False}
        ]}).raise_for_status()
        self.types.append(strategy)

    def a_flag_on_by(self, strategy: str, parameters: dict[str, str]) -> str:
        """A new flag, on by that strategy alone."""
        flag = self.a_flag()
        self.admin.post(f"{_here(flag)}/strategies",
                        json={"name": strategy, "parameters": parameters}).raise_for_status()
        self.switch_on(flag)

        return flag

    def lets_through(self, flag: str, user: str) -> bool:
        """Whether evaluation, asked for `user`, lists `flag`, once it lists a flag switched
        on after it: from then on, one it does not list is one it leaves the user out of."""
        a_later_one = self.a_flag_that_is_on()

        for _ in range(EVALUATION_LOOKS):
            toggles = self.admin.get(
                EVALUATION, params={"userId": user},
                headers={"Authorization": THE_FRONTEND_TOKEN}
            ).raise_for_status().json()["toggles"]
            listed = {toggle["name"] for toggle in toggles}

            if a_later_one in listed:
                return flag in listed

            time.sleep(SECONDS_BETWEEN_LOOKS)

        raise AssertionError(f"Expected evaluation to list the flag [{a_later_one}], switched on "
                             f"last, and it never did")

    @staticmethod
    def _a_name() -> str:
        return f"contract-{uuid4().hex[:12]}"


@pytest.fixture
def unleash() -> Iterator[_Unleash]:
    with httpx2.Client(base_url=THE_REAL_ONE, timeout=REQUEST_TIMEOUT_SECONDS,
                       headers={"Authorization": THE_ADMIN_TOKEN}) as admin:
        the_real_one = _Unleash(admin)

        try:
            yield the_real_one
        finally:
            # Archived and not deleted, for the reason `test_unleash_double.py` gives.
            # A segment goes after the flags that use it.
            for flag in the_real_one.flags:
                admin.delete(f"{FEATURES}/{flag}").raise_for_status()

            for segment in the_real_one.segments:
                admin.delete(f"{SEGMENTS}/{segment}").raise_for_status()

            for strategy in the_real_one.types:
                admin.delete(f"{STRATEGY_TYPES}/{strategy}").raise_for_status()


@pytest.mark.contract
def test_a_strategy_updated_is_recorded_with_what_it_was_and_what_it_is(
    unleash: _Unleash
) -> None:
    some_share, another_share = "5", "60"
    flag = unleash.a_flag_that_is_on()
    strategy = unleash.only_strategy_of(flag)

    Scenario() \
        .given(calling(lambda: unleash.update_strategy(flag, strategy, share=some_share))) \
        .when(lambda: unleash.recorded_by(
            flag, lambda: unleash.update_strategy(flag, strategy, share=another_share)
        )) \
        .then(all_of(
            _the_rows_were(_a_row(STRATEGY_UPDATED, before=_held_to(some_share),
                                  after=_held_to(another_share))),
            _every_row_is_of(flag)
        ))


@pytest.mark.contract
def test_a_strategy_added_beside_another_is_recorded_with_what_it_is(unleash: _Unleash) -> None:
    some_share = "50"
    flag = unleash.a_flag_that_is_on()

    Scenario() \
        .when(lambda: unleash.recorded_by(
            flag, lambda: unleash.add_strategy(flag, share=some_share)
        )) \
        .then(all_of(
            _the_rows_were(_a_row(STRATEGY_ADDED, before=None, after=_held_to(some_share))),
            _every_row_is_of(flag)
        ))


@pytest.mark.contract
def test_one_of_two_strategies_removed_is_recorded_with_what_it_was(unleash: _Unleash) -> None:
    some_share = "50"
    flag = unleash.a_flag_that_is_on()
    another = unleash.add_strategy(flag, share=some_share)

    Scenario() \
        .when(lambda: unleash.recorded_by(flag, lambda: unleash.remove_strategy(flag, another))) \
        .then(all_of(
            _the_rows_were(_a_row(STRATEGY_REMOVED, before=_held_to(some_share), after=None)),
            _every_row_is_of(flag)
        ))


@pytest.mark.contract
def test_a_strategy_held_to_a_segment_is_recorded_with_the_segment(unleash: _Unleash) -> None:
    flag = unleash.a_flag_that_is_on()
    strategy = unleash.only_strategy_of(flag)
    a_segment = unleash.a_segment_of("some-user")

    Scenario() \
        .when(lambda: unleash.recorded_by(
            flag, lambda: unleash.update_strategy(flag, strategy, segments=[a_segment])
        )) \
        .then(_the_rows_were(_a_row(STRATEGY_UPDATED, before=_held_to(EVERYBODY),
                                    after=_held_to(EVERYBODY, segments=[a_segment]))))


@pytest.mark.contract
def test_a_title_alone_is_recorded_as_an_update_that_moved_nobody(unleash: _Unleash) -> None:
    flag = unleash.a_flag_that_is_on()
    strategy = unleash.only_strategy_of(flag)

    Scenario() \
        .when(lambda: unleash.recorded_by(
            flag, lambda: unleash.update_strategy(flag, strategy, title="some title")
        )) \
        .then(_the_rows_were(_a_row(STRATEGY_UPDATED, before=_held_to(EVERYBODY),
                                    after=_held_to(EVERYBODY))))


@pytest.mark.contract
def test_an_update_to_what_a_strategy_is_already_is_not_recorded(unleash: _Unleash) -> None:
    flag = unleash.a_flag_that_is_on()
    strategy = unleash.only_strategy_of(flag)

    Scenario() \
        .when(lambda: unleash.recorded_by(
            flag, lambda: unleash.update_strategy(flag, strategy, share=EVERYBODY)
        )) \
        .then(_the_rows_were())


@pytest.mark.contract
def test_a_flag_first_switched_on_is_given_a_strategy_before_the_switch_as_one_act(
    unleash: _Unleash
) -> None:
    flag = unleash.a_flag()

    Scenario() \
        .when(lambda: unleash.recorded_by(flag, lambda: unleash.switch_on(flag))) \
        .then(all_of(
            _the_rows_were(_a_row(STRATEGY_ADDED, before=None, after=_held_to(EVERYBODY)),
                           _a_row(ENABLED)),
            _every_row_is_of(flag),
            _they_were_one_act()
        ))


@pytest.mark.contract
def test_the_last_strategy_removed_switches_the_flag_off_as_one_act(unleash: _Unleash) -> None:
    flag = unleash.a_flag_that_is_on()
    strategy = unleash.only_strategy_of(flag)

    Scenario() \
        .when(lambda: unleash.recorded_by(flag, lambda: unleash.remove_strategy(flag, strategy))) \
        .then(all_of(
            _the_rows_were(_a_row(DISABLED),
                           _a_row(STRATEGY_REMOVED, before=_held_to(EVERYBODY), after=None)),
            _they_were_one_act()
        ))


@pytest.mark.contract
def test_the_only_strategy_disabled_switches_the_flag_off_as_one_act(unleash: _Unleash) -> None:
    flag = unleash.a_flag_that_is_on()
    strategy = unleash.only_strategy_of(flag)

    Scenario() \
        .when(lambda: unleash.recorded_by(
            flag, lambda: unleash.update_strategy(flag, strategy, disabled=True)
        )) \
        .then(all_of(
            _the_rows_were(_a_row(STRATEGY_UPDATED, before=_held_to(EVERYBODY),
                                  after=_held_to(EVERYBODY, disabled=True)),
                           _a_row(DISABLED)),
            _they_were_one_act()
        ))


@pytest.mark.contract
def test_a_strategy_changed_in_an_act_of_its_own_shares_none_with_the_switch(
    unleash: _Unleash
) -> None:
    dont_care_share = "5"
    flag = unleash.a_flag_that_is_on()
    strategy = unleash.only_strategy_of(flag)

    Scenario() \
        .given(calling(lambda: unleash.update_strategy(flag, strategy, share=dont_care_share))) \
        .when(lambda: [row["groupId"] for row in unleash.recorded_of(flag)
                       if row["type"] in (ENABLED, STRATEGY_UPDATED)]) \
        .then(_each_was_an_act_of_its_own(2))


@pytest.mark.contract
@pytest.mark.parametrize(("strategy", "share", "said", "is_let_through"), [
    pytest.param(AN_OLDER_ROLLOUT, AN_OLDER_ROLLOUT_S_SHARE, {}, False, id="older-no-share"),
    pytest.param(AN_OLDER_ROLLOUT, AN_OLDER_ROLLOUT_S_SHARE, {AN_OLDER_ROLLOUT_S_SHARE: ""},
                 False, id="older-an-empty-share"),
    pytest.param(AN_OLDER_ROLLOUT, AN_OLDER_ROLLOUT_S_SHARE,
                 {AN_OLDER_ROLLOUT_S_SHARE: EVERYBODY}, True, id="older-everybody-s"),
    pytest.param(GRADUAL_ROLLOUT, ITS_SHARE, {ITS_SHARE: ""}, False, id="an-empty-share")
])
def test_a_rule_is_kept_with_no_share_where_it_says_none_and_lets_nobody_through(
    unleash: _Unleash, strategy: str, share: str, said: dict[str, str], *, is_let_through: bool
) -> None:
    unleash.has_the_type(strategy, share)
    flag = unleash.a_flag_on_by(strategy, said)

    def the_share_in(parameters: dict[str, str]) -> dict[str, str]:
        return {name: value for name, value in parameters.items() if name == share}

    def kept_and_evaluated() -> dict[str, Any]:
        [kept] = unleash.read(flag)["strategies"]
        [added] = [row for row in unleash.recorded_of(flag) if row["type"] == STRATEGY_ADDED]

        return {
            "read": the_share_in(kept["parameters"]),
            "recorded": the_share_in(added["data"]["parameters"]),
            "lets a user through": unleash.lets_through(flag, "some-user")
        }

    Scenario() \
        .when(kept_and_evaluated) \
        .then(the_answer_was({"read": said, "recorded": said,
                              "lets a user through": is_let_through}))


@pytest.mark.contract
def test_a_flag_that_is_on_with_no_strategy_serves_everybody(unleash: _Unleash) -> None:
    Scenario() \
        .given(flag := unleash.a_flag_on_with_no_strategy()) \
        .when(lambda: (unleash.read(flag)["strategies"],
                       unleash.serves_everybody_once_it_is_read(flag))) \
        .then(the_answer_was(([], True)))


@pytest.mark.contract
def test_a_first_strategy_of_a_flag_that_is_on_is_recorded_as_any_other_added(
    unleash: _Unleash
) -> None:
    some_share = "5"
    flag = unleash.a_flag_on_with_no_strategy()

    Scenario() \
        .when(lambda: unleash.recorded_by(
            flag, lambda: unleash.add_strategy(flag, share=some_share)
        )) \
        .then(all_of(
            _the_rows_were(_a_row(STRATEGY_ADDED, before=None, after=_held_to(some_share))),
            _every_row_is_of(flag)
        ))


@pytest.mark.contract
def test_the_shop_gives_its_flag_seeded_on_a_strategy_that_serves_everybody_still(
    unleash: _Unleash
) -> None:
    Scenario() \
        .when(lambda: [row for row in unleash.recorded_of(THE_FLAG_SEEDED_ON)
                       if row["type"] not in (ENABLED, DISABLED)]) \
        .then(all_of(
            _the_rows_were(_a_row(STRATEGY_ADDED, before=None, after=_held_to(EVERYBODY))),
            _every_row_is_of(THE_FLAG_SEEDED_ON)
        ))


@pytest.mark.contract
def test_a_segment_updated_names_no_flag_no_project_and_no_environment(unleash: _Unleash) -> None:
    flags = sorted([unleash.a_flag_that_is_on(), unleash.a_flag_that_is_on()])
    a_segment = unleash.a_segment_of("some-user")

    for flag in flags:
        unleash.update_strategy(flag, unleash.only_strategy_of(flag), segments=[a_segment])

    def updated_and_searched() -> dict[str, Any]:
        unleash.update_segment(a_segment, "some-user", "another-user")
        updates = f"IS:{SEGMENT_UPDATED}"
        [row] = [row for row in unleash.search(type=updates) if row["data"]["id"] == a_segment]

        return {
            "names": {name: row[name] for name in ("featureName", "project", "environment")},
            "users before": row["preData"]["constraints"][0]["values"],
            "users after": row["data"]["constraints"][0]["values"],
            "found under the environment": unleash.search(
                type=updates, environment=f"IS:{THE_ENVIRONMENT}"
            ),
            "found under the project": unleash.search(type=updates, project=f"IS:{THE_PROJECT}"),
            "used by": unleash.used_by(a_segment)
        }

    Scenario() \
        .when(updated_and_searched) \
        .then(the_answer_was({
            "names": {"featureName": None, "project": None, "environment": None},
            "users before": ["some-user"],
            "users after": ["some-user", "another-user"],
            "found under the environment": [],
            "found under the project": [],
            "used by": [(flag, THE_PROJECT, THE_ENVIRONMENT) for flag in flags]
        }))


@pytest.mark.contract
def test_what_uses_a_deleted_segment_is_refused_as_not_there(unleash: _Unleash) -> None:
    # And not answered as one nothing uses is: the two mean the same to a reader, that no
    # flag is held to it now, and are told apart only here.
    a_segment = unleash.a_segment_of("some-user")

    Scenario() \
        .given(calling(lambda: unleash.delete_segment(a_segment))) \
        .when(lambda: unleash.asked_what_uses(a_segment)) \
        .then(the_answer_was(httpx2.codes.NOT_FOUND))


@pytest.mark.contract
def test_an_archived_flag_is_read_as_gone(unleash: _Unleash) -> None:
    flag = unleash.a_flag_that_is_on()

    Scenario() \
        .given(calling(lambda: unleash.archive(flag))) \
        .when(lambda: unleash.asked_for(flag)) \
        .then(the_answer_was(httpx2.codes.NOT_FOUND))


@pytest.mark.contract
def test_a_row_says_its_strategy_as_the_read_of_the_flag_does(unleash: _Unleash) -> None:
    # What a flag had at a moment is worked out from its strategies now and the rows since,
    # so the two have to name one strategy alike and say the same of whom it lets through.
    flag = unleash.a_flag_that_is_on()
    a_segment = unleash.a_segment_of("some-user")

    def changed_and_read() -> tuple[dict[str, Any], dict[str, Any]]:
        [row] = unleash.recorded_by(flag, lambda: unleash.update_strategy(
            flag, unleash.only_strategy_of(flag), share="5", segments=[a_segment]
        ))
        [strategy] = unleash.read(flag)["strategies"]

        return _what_is_read_of(row["data"]), _what_is_read_of(strategy)

    Scenario() \
        .when(changed_and_read) \
        .then(_they_say_the_same())


def _here(flag: str) -> str:
    return f"{FEATURES}/{flag}/environments/{THE_ENVIRONMENT}"


def _a_strategy(flag: str,
                *,
                share: str = EVERYBODY,
                segments: list[int] | None = None,
                disabled: bool = False,
                title: str | None = None) -> dict[str, Any]:
    """A strategy as Unleash is sent one: `share` of users in a hundred, of those in
    every one of `segments`."""
    return {
        "name": GRADUAL_ROLLOUT,
        "parameters": {"rollout": share, "stickiness": "default", "groupId": flag},
        "segments": segments or [],
        "disabled": disabled,
        **({"title": title} if title is not None else {})
    }


def _a_segment(name: str, *users: str) -> dict[str, Any]:
    return {
        "name": name,
        "constraints": [{"contextName": "userId", "operator": "IN", "values": list(users)}]
    }


def _held_to(share: str,
             *,
             segments: list[int] | None = None,
             disabled: bool = False) -> dict[str, Any]:
    """What a strategy says of who it lets through."""
    return {
        "name": GRADUAL_ROLLOUT,
        "rollout": share,
        "constraints": [],
        "segments": segments or [],
        "disabled": disabled
    }


def _a_row(kind: str,
           *,
           before: dict[str, Any] | None = None,
           after: dict[str, Any] | None = None) -> dict[str, Any]:
    return {"type": kind, "before": before, "after": after}


def _who_it_lets_through(strategy: dict[str, Any] | None) -> dict[str, Any] | None:
    if strategy is None:
        return None

    return {
        "name": strategy["name"],
        "rollout": strategy["parameters"]["rollout"],
        "constraints": strategy["constraints"],
        "segments": strategy["segments"],
        "disabled": strategy["disabled"]
    }


def _what_is_read_of(strategy: dict[str, Any]) -> dict[str, Any]:
    """The fields the adapter reads of a strategy, whichever answer it is in."""
    return {name: strategy[name]
            for name in ("id", "name", "parameters", "constraints", "segments", "disabled")}


def _they_say_the_same() -> Assertion[tuple[dict[str, Any], dict[str, Any]]]:
    def assertion(said: tuple[dict[str, Any], dict[str, Any]]) -> bool:
        in_the_row, in_the_read = said

        if in_the_row != in_the_read:
            raise AssertionError(
                f"Expected the row to say the strategy as the read does, {in_the_read}, got "
                f"{in_the_row}"
            )

        return True

    return assertion


def _the_rows_were(*expected: dict[str, Any]) -> Assertion[list[dict[str, Any]]]:
    """These rows and no other, in the order they were recorded in."""
    def assertion(rows: list[dict[str, Any]]) -> bool:
        recorded = [_a_row(row["type"], before=_who_it_lets_through(row["preData"]),
                           after=_who_it_lets_through(row["data"])) for row in rows]

        if recorded != list(expected):
            raise AssertionError(f"Expected Unleash to record {list(expected)}, got {recorded}")

        return True

    return assertion


def _every_row_is_of(flag: str) -> Assertion[list[dict[str, Any]]]:
    """That each names the flag, where it is, and somebody who made it."""
    def assertion(rows: list[dict[str, Any]]) -> bool:
        expected = {"featureName": flag, "project": THE_PROJECT, "environment": THE_ENVIRONMENT}
        apart = [
            (row["id"], name, row[name])
            for row in rows for name, said in expected.items() if row[name] != said
        ]
        by_nobody = [row["id"] for row in rows if not row["createdBy"]]

        if apart or by_nobody:
            raise AssertionError(
                f"Expected every row to say {expected} and who made it, and these said otherwise "
                f"{apart} and these named nobody {by_nobody}"
            )

        return True

    return assertion


def _they_were_one_act() -> Assertion[list[dict[str, Any]]]:
    """That Unleash recorded the rows under one group, as it does what one request did."""
    def assertion(rows: list[dict[str, Any]]) -> bool:
        groups = {row.get("groupId") for row in rows}

        if len(groups) != 1 or None in groups:
            raise AssertionError(f"Expected the rows to share one group, got {groups}")

        return True

    return assertion


def _each_was_an_act_of_its_own(acts: int) -> Assertion[list[str]]:
    def assertion(groups: list[str]) -> bool:
        if len(groups) != acts or len(set(groups)) != acts:
            raise AssertionError(f"Expected [{acts}] rows, each of a group of its own, "
                                 f"got {groups}")

        return True

    return assertion

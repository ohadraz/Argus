"""What the schema job does to a database, as it is asked and as it is allowed.

Applying drops nothing; destroying drops the schema first, and is done only
where the environment says the schema may be destroyed. The flag says what is
intended and the setting says the database is one nobody minds losing - so a
deployment that keeps its data is never one flag away from being wiped.

Once the schema is there, each process's role is let in with the password the
environment configures for it, and a role with none configured is left unable
to log in. After the schema rather than before, because the schema is what
creates the roles.

What applying, destroying and setting logins are is `postgres`'s, and tested
there. Here they stand in, so which ones the job does, and in what order, is
asserted with no database behind it.
"""

from __future__ import annotations

import logging
from io import StringIO
from unittest.mock import MagicMock, call, create_autospec

import psycopg
import pytest
from apps.schema import (
    DatabaseLogins,
    DestructionRefused,
    SchemaSettings,
    the_console,
    the_schema_applied,
)
from argus_testkit import (
    Assertion,
    Scenario,
    all_of,
    an_error_was_raised,
    as_handed,
    attempting,
    the_answer_was,
    the_error_mentioned,
)
from postgres import ProcessRole, apply_schema, reset_schema, set_logins
from pydantic import SecretStr

# What the job is told on its command line.
APPLYING = False
DESTROYING = True

# What the environment says about the schema it is applied to.
NOBODY_MINDS_LOSING_IT = True
SOMEBODY_MAY_MIND_LOSING_IT = False

# The setting the refusal has to name, as a person sets it.
THE_SETTING = "SCHEMA_MAY_BE_DESTROYED"

# What each way in is called in a failure.
APPLYING_IT = "applying the schema"
DESTROYING_IT = "dropping and applying the schema"
SETTING_THE_LOGINS = "setting the logins"

SOME_PASSWORD = "the web process's password"


@pytest.mark.unit
@pytest.mark.parametrize("may_be_destroyed", [SOMEBODY_MAY_MIND_LOSING_IT, NOBODY_MINDS_LOSING_IT],
                         ids=["kept-data", "development"])
def test_the_schema_is_applied_without_a_drop_unless_destroying_is_asked_for(
        *, may_be_destroyed: bool) -> None:
    # Whatever the environment allows: what a deployment that keeps its data
    # runs is the job with no flag, and a development stack allowed to destroy
    # still destroys nothing it was not asked to.
    applying, resetting, setting_logins = _applying(), _resetting(), _setting_logins()

    Scenario() \
        .given(
            the_connection := _a_connection(),
            settings := _settings_where(may_be_destroyed=may_be_destroyed),
            dont_care_logins := _some_logins()
        ) \
        .when(lambda: the_schema_applied(the_connection, destroy=APPLYING, settings=settings,
                                         logins=dont_care_logins, apply=applying,
                                         reset=resetting, let_in=setting_logins)) \
        .then(all_of(
            _it_was_done_once_to(applying, the_connection, named=APPLYING_IT),
            _it_was_never_done(resetting, named=DESTROYING_IT)
        ))


@pytest.mark.unit
def test_destroying_a_schema_the_environment_keeps_is_refused_and_touches_nothing() -> None:
    # Refused before anything is asked of the database, so a reader of the
    # refusal knows nothing happened - and named for the setting, because the
    # person reading it is deciding whether this database is theirs to lose.
    applying, resetting, setting_logins = _applying(), _resetting(), _setting_logins()

    Scenario() \
        .given(
            dont_care_connection := _a_connection(),
            settings := _settings_where(may_be_destroyed=SOMEBODY_MAY_MIND_LOSING_IT),
            dont_care_logins := _some_logins()
        ) \
        .when(attempting(lambda: the_schema_applied(
            dont_care_connection, destroy=DESTROYING, settings=settings,
            logins=dont_care_logins, apply=applying, reset=resetting, let_in=setting_logins
        ))) \
        .then(all_of(
            an_error_was_raised(DestructionRefused),
            the_error_mentioned(THE_SETTING),
            _it_was_never_done(applying, named=APPLYING_IT),
            _it_was_never_done(resetting, named=DESTROYING_IT),
            _it_was_never_done(setting_logins, named=SETTING_THE_LOGINS)
        ))


@pytest.mark.unit
def test_destroying_a_schema_the_environment_may_lose_drops_it_first() -> None:
    applying, resetting, setting_logins = _applying(), _resetting(), _setting_logins()

    Scenario() \
        .given(
            the_connection := _a_connection(),
            settings := _settings_where(may_be_destroyed=NOBODY_MINDS_LOSING_IT),
            dont_care_logins := _some_logins()
        ) \
        .when(lambda: the_schema_applied(the_connection, destroy=DESTROYING, settings=settings,
                                         logins=dont_care_logins, apply=applying,
                                         reset=resetting, let_in=setting_logins)) \
        .then(all_of(
            _it_was_done_once_to(resetting, the_connection, named=DESTROYING_IT),
            _it_was_never_done(applying, named=APPLYING_IT)
        ))


@pytest.mark.unit
@pytest.mark.parametrize("destroy", [APPLYING, DESTROYING],
                         ids=["applied", "destroyed-and-applied"])
def test_the_logins_are_set_once_the_schema_is_there(*, destroy: bool) -> None:
    # Either way in: the drop takes the tables and leaves the roles, which
    # belong to the server, so a destroyed schema still has logins to set.
    applying, resetting, setting_logins = _applying(), _resetting(), _setting_logins()
    the_order = _the_order_of(applying=applying, resetting=resetting,
                              setting_logins=setting_logins)
    the_way_in = call.reset if destroy else call.apply

    Scenario() \
        .given(
            the_connection := _a_connection(),
            settings := _settings_where(may_be_destroyed=NOBODY_MINDS_LOSING_IT),
            the_logins := _some_logins()
        ) \
        .when(lambda: the_schema_applied(the_connection, destroy=destroy, settings=settings,
                                         logins=the_logins, apply=applying,
                                         reset=resetting, let_in=setting_logins)) \
        .then(
            _it_was_done_in_order(the_order, [the_way_in(the_connection),
                                              call.let_in(the_connection, the_logins)])
        )


@pytest.mark.unit
def test_each_process_password_is_its_own_roles_login() -> None:
    # And only its own: a password configured for one process that opened
    # another's role would be one credential for two processes again.
    Scenario() \
        .given(
            # Constructed rather than read, so neither `.env` nor the suite's own
            # environment can configure a password the case did not.
            logins := DatabaseLogins.model_construct(
                web_database_password=SecretStr(SOME_PASSWORD)
            )
        ) \
        .when(
            lambda: logins.by_role()
        ) \
        .then(
            the_answer_was(expected={role: SOME_PASSWORD if role is ProcessRole.WEB else None
                                     for role in ProcessRole})
        )


@pytest.mark.unit
def test_the_job_s_console_prints_the_values_a_line_was_logged_with() -> None:
    # Which database it applied to, and whether it dropped it first, are values
    # beside a fixed phrase, and this console is the only place they go: the
    # job starts no telemetry.
    written = StringIO()

    Scenario() \
        .given(a_line := _a_line_saying("some phrase", database="some-database",
                                        dropped_first=True)) \
        .when(lambda: the_console(written).handle(a_line)) \
        .then(_it_wrote_a_line_ending(written, "some phrase database=some-database "
                                               "dropped_first=True"))


def _a_line_saying(phrase: str, **values: object) -> logging.LogRecord:
    return logging.getLogger("apps_test.some_logger").makeRecord(
        "apps_test.some_logger", logging.INFO, __file__, 0, phrase, (), None, extra=values
    )


def _it_wrote_a_line_ending(written: StringIO, expected: str) -> Assertion[object]:
    def assertion(_result: object) -> bool:
        line = written.getvalue().rstrip("\n")

        if not line.endswith(expected):
            raise AssertionError(f"Expected the console to write a line ending [{expected}], "
                                 f"and it wrote [{line}].")

        return True

    return assertion


def _a_connection() -> psycopg.Connection:
    """A connection the job hands on and never uses itself."""
    connection: psycopg.Connection = create_autospec(psycopg.Connection, instance=True)

    return connection


def _some_logins() -> dict[ProcessRole, str | None]:
    return {ProcessRole.WEB: SOME_PASSWORD}


def _applying() -> MagicMock:
    """Applying the schema, standing in for `postgres.apply_schema`."""
    applying: MagicMock = create_autospec(apply_schema)

    return applying


def _resetting() -> MagicMock:
    """Destroying and applying it, standing in for `postgres.reset_schema`."""
    resetting: MagicMock = create_autospec(reset_schema)

    return resetting


def _setting_logins() -> MagicMock:
    """Setting each role's login, standing in for `postgres.set_logins`."""
    setting_logins: MagicMock = create_autospec(set_logins)

    return setting_logins


def _the_order_of(*, applying: MagicMock, resetting: MagicMock,
                  setting_logins: MagicMock) -> MagicMock:
    """One record of the three, in the order they were done."""
    order = MagicMock()
    order.attach_mock(applying, "apply")
    order.attach_mock(resetting, "reset")
    order.attach_mock(setting_logins, "let_in")

    return order


def _settings_where(*, may_be_destroyed: bool) -> SchemaSettings:
    return as_handed(SchemaSettings)(schema_may_be_destroyed=may_be_destroyed)


def _it_was_done_once_to(done: MagicMock,
                         connection: psycopg.Connection,
                         *,
                         named: str) -> Assertion[object]:
    def assertion(_result: object) -> bool:
        if done.call_args_list != [call(connection)]:
            raise AssertionError(
                f"Expected {named} to be done once, to the job's connection, and it "
                f"was done {done.call_args_list}."
            )

        return True

    return assertion


def _it_was_never_done(done: MagicMock, *, named: str) -> Assertion[object]:
    def assertion(_result: object) -> bool:
        if done.call_count:
            raise AssertionError(
                f"Expected {named} never to be done, and it was done "
                f"{done.call_args_list}."
            )

        return True

    return assertion


def _it_was_done_in_order(order: MagicMock, expected: list[object]) -> Assertion[object]:
    def assertion(_result: object) -> bool:
        if order.mock_calls != expected:
            raise AssertionError(
                f"Expected the job to do {expected}, in that order, and it did "
                f"{order.mock_calls}."
            )

        return True

    return assertion

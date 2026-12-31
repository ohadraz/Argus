"""Each process's database role: what its process may do to the record, and who
may log in as it.

A role per process, granted only what its code does, is what bounds a
compromised process by its code rather than by the database: the read tier,
which answers whatever an agent asks of it, holds a credential that reads the
index and nothing else, the web process can neither take a run off the queue nor
rewrite a fix somebody claimed, and the webhook process can read
neither an alert as it arrived nor anything Argus wrote of one. The grants are the
schema's, so these cases ask a database it was applied to. That what each role may
do is enough is asked where the process runs: the webhook process's in
`tests/integration/`.

Who logs in as a role is the deployment's. A role is let in with the password
configured for it, and a role with none cannot log in at all - which is also
how a role stands where a secret store issues the logins instead.
"""

from __future__ import annotations

from collections.abc import Iterator

import psycopg
import pytest
from argus_testkit import (
    Assertion,
    Scenario,
    an_error_was_raised,
    attempting,
    calling,
    the_answer_was,
)
from postgres import DatabaseSettings, ProcessRole, connect, connect_from_env, set_logins
from psycopg import sql

# A statement each process's code never makes, refused before a row is read: a
# privilege is checked as the statement starts, so a WHERE matching nothing asks
# the database the same question as one matching everything.
NEVER_MADE_BY_ITS_PROCESS = [
    (ProcessRole.READ_MCP, "DELETE FROM incident WHERE false"),
    (ProcessRole.WEB, "UPDATE incident_run SET epoch = epoch WHERE false"),
    (ProcessRole.WEB, "DELETE FROM fix_claim WHERE false"),
    # What the web process alone would need them for is heard by another.
    (ProcessRole.WEB, "INSERT INTO thread_message SELECT * FROM thread_message WHERE false"),
    (ProcessRole.WEB, "SELECT pending_sha FROM repository_index WHERE false"),
    # What Argus made of an alert, and the account it is told in.
    (ProcessRole.WEBHOOKS, "SELECT 1 FROM hypothesis WHERE false"),
    (ProcessRole.WEBHOOKS, "SELECT 1 FROM postmortem WHERE false"),
    (ProcessRole.WEBHOOKS, "SELECT 1 FROM executive_synopsis WHERE false"),
    (ProcessRole.WEBHOOKS, "SELECT 1 FROM replay_log WHERE false"),
    (ProcessRole.WEBHOOKS, "SELECT 1 FROM incident_event WHERE false"),
    (ProcessRole.WEBHOOKS, "SELECT 1 FROM incident_memory WHERE false"),
    # The columns a table it reads keeps beside the ones it reads.
    (ProcessRole.WEBHOOKS, "SELECT alert_payload FROM incident WHERE false"),
    (ProcessRole.WEBHOOKS, "SELECT alert_payload FROM joined_alert WHERE false"),
    (ProcessRole.WEBHOOKS, "SELECT undo_descriptor FROM action WHERE false"),
    (ProcessRole.WEBHOOKS, "SELECT failure_reason FROM incident_run WHERE false"),
    # What a person's ending and an intake never write.
    (ProcessRole.WEBHOOKS, "UPDATE incident SET alert_rule = alert_rule WHERE false"),
    # What becomes of an alert that joined is the settling's to write.
    (ProcessRole.WEBHOOKS, "UPDATE joined_alert SET settled_at = now() WHERE false"),
    (ProcessRole.WEBHOOKS, "UPDATE action SET outcome = NULL WHERE false"),
    (ProcessRole.WEBHOOKS, "UPDATE incident_run SET epoch = epoch WHERE false"),
    (ProcessRole.WEBHOOKS, "UPDATE thread_message SET person_name = NULL WHERE false"),
    (ProcessRole.WEBHOOKS, "DELETE FROM incident WHERE false"),
    (ProcessRole.WRITE_MCP, "DELETE FROM action WHERE false"),
    (ProcessRole.RELAY, "DELETE FROM hypothesis WHERE false"),
    (ProcessRole.INTENT_READER, "UPDATE incident_run SET epoch = epoch WHERE false"),
    (ProcessRole.DELIVERER, "DELETE FROM incident WHERE false"),
    (ProcessRole.INDEXER, "DELETE FROM incident WHERE false")
]

# What the read tier reads, and all it reads.
READING_THE_INDEX = "SELECT count(*) FROM repository_index"
NOTHING_INDEXED = 0

# What every process asks as it starts, and the one row Alembic keeps of it.
HOW_FAR_THE_SCHEMA_WAS_TAKEN = "SELECT count(*) FROM alembic_version"
ONE_REVISION = 1

SOME_PASSWORD = "a password configured for one process"
SOME_OTHER_PASSWORD = "a password nobody configured"


@pytest.mark.integration
def test_every_process_has_a_role_of_its_own(postgres: None) -> None:
    Scenario() \
        .when(
            lambda: _the_roles_there_are()
        ) \
        .then(
            _every_one_of(set(ProcessRole))
        )


@pytest.mark.integration
@pytest.mark.parametrize(("role", "statement"), NEVER_MADE_BY_ITS_PROCESS,
                         ids=[f"{role.value}: {statement}"
                              for role, statement in NEVER_MADE_BY_ITS_PROCESS])
def test_a_process_is_refused_what_its_code_never_does(postgres: None,
                                                       *,
                                                       role: ProcessRole,
                                                       statement: str) -> None:
    Scenario() \
        .when(
            attempting(lambda: _made_as(role, statement))
        ) \
        .then(
            an_error_was_raised(psycopg.errors.InsufficientPrivilege)
        )


@pytest.mark.integration
@pytest.mark.parametrize("role", list(ProcessRole))
def test_every_process_may_ask_how_far_the_schema_was_taken(postgres: None,
                                                            *,
                                                            role: ProcessRole) -> None:
    # Asked by each as it starts, on the connection it is given: one that may not
    # read the answer never starts, however far the database was taken.
    Scenario() \
        .when(
            lambda: _made_as(role, HOW_FAR_THE_SCHEMA_WAS_TAKEN)
        ) \
        .then(
            the_answer_was(expected=ONE_REVISION)
        )


@pytest.mark.integration
def test_the_read_tier_reads_the_index(a_clean_database: None) -> None:
    # The other half of the refusals: a role refused everything would pass
    # every one of them.
    Scenario() \
        .when(
            lambda: _made_as(ProcessRole.READ_MCP, READING_THE_INDEX)
        ) \
        .then(
            the_answer_was(expected=NOTHING_INDEXED)
        )


@pytest.mark.integration
def test_a_role_given_a_password_logs_in_with_it(a_role_nobody_logs_in_as: ProcessRole) -> None:
    Scenario() \
        .given(
            calling(lambda: _logins_set({a_role_nobody_logs_in_as: SOME_PASSWORD}))
        ) \
        .when(
            lambda: _logged_in_as(a_role_nobody_logs_in_as, SOME_PASSWORD)
        ) \
        .then(
            the_answer_was(expected=a_role_nobody_logs_in_as.value)
        )


@pytest.mark.integration
def test_a_role_given_no_password_cannot_log_in(a_role_nobody_logs_in_as: ProcessRole) -> None:
    # Taken back, rather than only never given: a deployment that stops
    # configuring a password must not leave the last one working.
    Scenario() \
        .given(
            calling(lambda: _logins_set({a_role_nobody_logs_in_as: SOME_PASSWORD})),
            calling(lambda: _logins_set({a_role_nobody_logs_in_as: None}))
        ) \
        .when(
            attempting(lambda: _logged_in_as(a_role_nobody_logs_in_as, SOME_PASSWORD))
        ) \
        .then(
            an_error_was_raised(psycopg.OperationalError)
        )


@pytest.mark.integration
def test_a_role_logs_in_with_its_own_password_and_no_other(
        a_role_nobody_logs_in_as: ProcessRole) -> None:
    Scenario() \
        .given(
            calling(lambda: _logins_set({a_role_nobody_logs_in_as: SOME_PASSWORD}))
        ) \
        .when(
            attempting(lambda: _logged_in_as(a_role_nobody_logs_in_as, SOME_OTHER_PASSWORD))
        ) \
        .then(
            an_error_was_raised(psycopg.OperationalError)
        )


@pytest.fixture
def a_role_nobody_logs_in_as(postgres: None) -> Iterator[ProcessRole]:
    """A process's role, which nobody may log in as before the case or after it.

    Roles belong to the server rather than to the schema, so emptying the tables
    after a case leaves a login standing for the next one: this takes it back.
    """
    role = ProcessRole.READ_MCP
    _logins_set({role: None})

    yield role

    _logins_set({role: None})


def _the_roles_there_are() -> set[str]:
    with connect_from_env() as conn:
        rows = conn.execute("SELECT rolname FROM pg_roles").fetchall()

    return {row[0] for row in rows}


def _made_as(role: ProcessRole, statement: str) -> object:
    """`statement`, made as `role` would make it, and what it answered.

    Through `SET ROLE` on the suite's own connection rather than a login, so the
    grants are asked about with no password in play - the login has cases of
    its own.
    """
    with connect_from_env() as conn:
        conn.execute(sql.SQL("SET ROLE {}").format(sql.Identifier(role.value)))
        cursor = conn.execute(statement)
        row = cursor.fetchone() if cursor.description is not None else None
        conn.rollback()

    return row[0] if row is not None else None


def _logins_set(logins: dict[ProcessRole, str | None]) -> None:
    with connect_from_env() as conn:
        set_logins(conn, logins)


def _logged_in_as(role: ProcessRole, password: str) -> str:
    """Who the database says it is talking to, on a login as `role`."""
    settings = DatabaseSettings(database_user=role.value, database_password=password)

    with connect(settings) as conn:
        row = conn.execute("SELECT current_user").fetchone()

    return str(row[0]) if row is not None else ""


def _every_one_of(expected: set[ProcessRole]) -> Assertion[set[str]]:
    def assertion(roles: set[str]) -> bool:
        missing = sorted(role.value for role in expected if role.value not in roles)

        if missing:
            raise AssertionError(
                f"Expected every process to have a role once the schema was applied, "
                f"and the database has none named {missing}."
            )

        return True

    return assertion

from __future__ import annotations

from typing import Any

import psycopg
import psycopg.sql
import pytest
from argus_testkit.assertions import Assertion
from argus_testkit.scenario import Scenario, calling
from core import get_settings
from langgraph.checkpoint.postgres import PostgresSaver
from postgres import connect_from_env, reset_schema
from psycopg.rows import DictRow, dict_row

# Where the schema job puts every table, LangGraph's among them.
THE_SCHEMA = "public"

# Where LangGraph's own setup is run to be compared against it, and dropped
# after.
A_SCRATCH_SCHEMA = "langgraph_setup"


@pytest.mark.integration
def test_the_schema_holds_the_checkpointers_tables_as_its_own_setup_would_leave_them(
    postgres: None
) -> None:
    # The graph is compiled against tables the schema job made, and never sets
    # them up itself: a worker applying DDL would be a service doing the job's
    # work, and an unfenced one. So the job's copy has to be what LangGraph's
    # own setup makes - and the day an upgrade adds a step, this says so before
    # a walk finds out.
    with connect_from_env() as conn:
        Scenario() \
            .given(
                calling(lambda: reset_schema(conn))
            ) \
            .when(
                lambda: (_the_checkpoint_tables_in(conn, THE_SCHEMA),
                         _the_checkpoint_tables_as_its_own_setup_leaves_them())
            ) \
            .then(
                _the_same_tables()
            )


def _the_checkpoint_tables_as_its_own_setup_leaves_them() -> dict[str, list[Any]]:
    """LangGraph's own setup, run in a schema of its own and described, and the
    schema dropped after."""
    with psycopg.connect(get_settings().database_url, autocommit=True) as conn:
        conn.execute(f"DROP SCHEMA IF EXISTS {A_SCRATCH_SCHEMA} CASCADE")
        conn.execute(f"CREATE SCHEMA {A_SCRATCH_SCHEMA}")

        try:
            with psycopg.Connection[DictRow].connect(
                get_settings().database_url, autocommit=True, prepare_threshold=0,
                row_factory=dict_row, options=f"-c search_path={A_SCRATCH_SCHEMA}"
            ) as its_own:
                PostgresSaver(its_own).setup()

            return _the_checkpoint_tables_in(conn, A_SCRATCH_SCHEMA)
        finally:
            conn.execute(f"DROP SCHEMA {A_SCRATCH_SCHEMA} CASCADE")


def _the_checkpoint_tables_in(conn: psycopg.Connection, schema: str) -> dict[str, list[Any]]:
    """Every column, key and index of the checkpointer's tables in `schema`, and
    the steps of LangGraph's setup the schema says were applied - each spelt
    without the schema's name, so two schemas can be compared."""
    with conn.cursor() as cursor:
        cursor.execute(
            "SELECT table_name, column_name, data_type, is_nullable, column_default "
            "FROM information_schema.columns "
            "WHERE table_schema = %s AND table_name LIKE 'checkpoint%%' "
            "ORDER BY table_name, column_name", (schema,)
        )
        columns = cursor.fetchall()
        cursor.execute(
            "SELECT tablename, indexname, replace(indexdef, %s, '') FROM pg_indexes "
            "WHERE schemaname = %s AND tablename LIKE 'checkpoint%%' "
            "ORDER BY tablename, indexname", (f"{schema}.", schema)
        )
        indexes = cursor.fetchall()
        cursor.execute(
            psycopg.sql.SQL("SELECT v FROM {}.checkpoint_migrations ORDER BY v").format(
                psycopg.sql.Identifier(schema)
            )
        )
        applied = cursor.fetchall()

    return {"columns": columns, "indexes": indexes, "applied": applied}


def _the_same_tables() -> Assertion[Any]:
    def assertion(ours_then_theirs: Any) -> bool:
        ours, theirs = ours_then_theirs
        differing = [part for part in theirs if ours[part] != theirs[part]]

        if differing:
            raise AssertionError(
                f"Expected the schema's checkpoint tables as LangGraph's own setup leaves "
                f"them; they differ in {differing}. Ours: "
                f"{ {part: ours[part] for part in differing} }; LangGraph's: "
                f"{ {part: theirs[part] for part in differing} }."
            )

        return True

    return assertion

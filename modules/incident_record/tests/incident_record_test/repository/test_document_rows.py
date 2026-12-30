"""What a document's field becomes in its row and back, for the kinds of field neither
stored document has today. The rest of `DocumentTable` is asked through the two
documents, in their own suites."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, Final

import psycopg
import pytest
from argus_testkit import Assertion, Scenario
from core import UuidStr
from incident_record.repository.document_rows import DocumentTable
from incident_record.repository.shapes import POSTMORTEM
from postgres import connect_from_env
from psycopg import sql
from pydantic import BaseModel

from incident_record_test.framework.builders import DONT_CARE_ALERT, an_incident_created_for

SOME_TABLE: Final = "some_document"
# Any kind the record has a shape for: this table is no release's.
DONT_CARE_KIND: Final = POSTMORTEM
DONT_CARE_MOMENT: Final = datetime(2026, 1, 1, tzinfo=UTC)


class _APart(BaseModel):
    """A field that is a model, holding what JSON has no word for."""

    decided_at: datetime


class _ADocument(BaseModel):
    part: _APart


class _ARow(_ADocument):
    id: UuidStr
    incident_id: UuidStr
    created_at: datetime


A_TABLE: Final = DocumentTable[_ADocument, _ARow](
    table=SOME_TABLE,
    insert=sql.SQL(
        "INSERT INTO {} (incident_id, created_at, shape, part) VALUES (%s, %s, %s, %s)"
    ).format(sql.Identifier(SOME_TABLE)),
    kind=DONT_CARE_KIND, columns=("part",), read_as=_ARow
)


@pytest.mark.integration
def test_a_field_that_is_a_model_comes_back_as_it_was_written() -> None:
    some_part = _APart(decided_at=datetime(2026, 1, 1, 9, 30, tzinfo=UTC))

    with connect_from_env() as conn:
        incident_id = an_incident_created_for(conn, DONT_CARE_ALERT)
        _its_table_is_created(conn)

        Scenario() \
            .when(
                lambda: A_TABLE.record(conn, incident_id, _ADocument(part=some_part),
                                       at=DONT_CARE_MOMENT)
            ) \
            .then(
                _the_part_stored_is(conn, incident_id, some_part)
            )


def _its_table_is_created(conn: psycopg.Connection) -> None:
    """The document's table, gone with the connection."""
    conn.execute(sql.SQL(
        "CREATE TEMPORARY TABLE {} (id UUID NOT NULL DEFAULT gen_random_uuid(), "
        "incident_id UUID NOT NULL, created_at TIMESTAMPTZ NOT NULL, shape INTEGER NOT NULL, "
        "part JSONB NOT NULL)"
    ).format(sql.Identifier(SOME_TABLE)))


def _the_part_stored_is(conn: psycopg.Connection,
                        incident_id: str,
                        expected: _APart) -> Assertion[Any]:
    def assertion(_: Any) -> bool:
        stored = A_TABLE.get_by_incident(conn, incident_id)

        if stored is None or stored.part != expected:
            raise AssertionError(f"Expected the document stored to hold {expected!r}, and it was "
                                 f"read back as {stored!r}.")

        return True

    return assertion

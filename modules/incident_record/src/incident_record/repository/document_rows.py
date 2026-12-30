"""A document kept as a row: one per incident, a column for each of its fields, and
read back brought up to the shape it is at now.

The postmortem and the executive synopsis are each one of these. What is a document's
own - its table, its columns, its shape - is said in its own module.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any

import psycopg
from core.stored import Shapes, up_to_date
from psycopg import sql
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from pydantic import BaseModel

from incident_record.repository.rows import reading_what_was_stored
from incident_record.repository.shapes import RECORD_SHAPES


@dataclass(frozen=True, kw_only=True)
class DocumentTable[Document: BaseModel, Row: BaseModel]:
    """The `table` a document is kept in, its `columns`, each named for the field it
    holds, the `kind` its shape is declared under, and the model a row of it is
    `read_as`.

    `insert` writes one row of it: the incident, the moment, the shape and then the
    columns. Said by the document's own module, beside its columns, where
    `guard_written_columns` reads which columns have a writer.
    """

    table: str
    insert: sql.Composed
    kind: str
    columns: tuple[str, ...]
    read_as: type[Row]

    def record(self,
               conn: psycopg.Connection,
               incident_id: str,
               document: Document,
               *,
               at: datetime) -> None:
        """Writes the document, in the shape this release writes it in.

        Takes the document rather than a mapping of its fields: a caller has no
        dict key to misspell.

        `at` is the moment of the event that says the document was written, so the
        page's author line and the account's line are one instant on one clock.

        One document per incident. A step run again - it stored the document and was
        interrupted before the walk moved on - replaces the first, moment and all, so
        the row is the one the account's line was published beside. Taken out and
        written again rather than updated in place: an update would name every column
        a second time, in a list kept in step with the insert's by nothing.
        """
        with conn.cursor() as cursor:
            cursor.execute(
                sql.SQL("DELETE FROM {} WHERE incident_id = %s").format(
                    sql.Identifier(self.table)
                ),
                (incident_id,)
            )
            cursor.execute(
                self.insert,
                (incident_id, at, RECORD_SHAPES.current(self.kind),
                 *(_written(getattr(document, column)) for column in self.columns))
            )

    def get_by_incident(self,
                        conn: psycopg.Connection,
                        incident_id: str,
                        shapes: Shapes = RECORD_SHAPES) -> Row | None:
        """Reads back the incident's document, brought up to the shape it is at now,
        or `None` where none was written.

        Every column of the document together, rather than one at a time: a step
        from one shape to the next may move a field from one column to another.
        Raises `RowUnreadable` where it cannot be read - `NewerShape` where a newer
        release wrote it.
        """
        read = ("id", "incident_id", "created_at", "shape", *self.columns)

        with conn.cursor(row_factory=dict_row) as cursor:
            cursor.execute(
                sql.SQL("SELECT {} FROM {} WHERE incident_id = %s").format(
                    sql.SQL(", ").join(map(sql.Identifier, read)),
                    sql.Identifier(self.table)
                ),
                (incident_id,)
            )
            row = cursor.fetchone()

        if row is None:
            return None

        with reading_what_was_stored():
            return self._read(row, shapes)

    def _read(self, row: dict[str, Any], shapes: Shapes) -> Row:
        document = up_to_date(self.kind, row["shape"],
                              {column: row[column] for column in self.columns}, shapes)

        if not isinstance(document, dict):
            raise TypeError(f"the [{self.kind}] was brought up as {type(document).__name__}, "
                            f"where its columns by name are held")

        return self.read_as.model_validate({
            "id": row["id"], "incident_id": row["incident_id"], "created_at": row["created_at"],
            **document
        })


def _written(value: object) -> object:
    """What one field is worth to postgres.

    The list- and model-valued fields are JSONB columns. psycopg sends a bare
    list as a postgres array, and refuses a pydantic model outright - so both
    are wrapped, and both are decided by the value rather than by a list of
    field names.

    Dumped as JSON rather than as Python, so a model carrying a moment, an amount
    or an enum - a lead's `written_at`, its standing - reaches the column as text
    the row model reads back, and a list of models is dumped one by one.
    """
    if isinstance(value, BaseModel):
        return Jsonb(value.model_dump(mode="json"))

    if isinstance(value, list):
        return Jsonb([item.model_dump(mode="json") if isinstance(item, BaseModel) else item
                      for item in value])

    return value

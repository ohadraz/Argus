"""The executive synopsis as a row: its columns, and what it is read back as."""

from __future__ import annotations

from typing import Final

from postmortem_contract import ExecutiveSynopsis, ExecutiveSynopsisDocument
from psycopg import sql

from incident_record.repository.document_rows import DocumentTable
from incident_record.repository.shapes import EXECUTIVE_SYNOPSIS

# Said here rather than read off the model, and held to it by this module's
# suite, for the reasons `postmortems` gives.
DOCUMENT_COLUMNS: Final = (
    "cost_by_title", "responder_cost_estimate", "responder_cost_minimum",
    "responder_cost_maximum", "responder_cost_currency", "response_cost_basis", "overview",
    "withheld_because", "response_shared"
)
_WRITTEN: Final = ("incident_id", "created_at", "shape", *DOCUMENT_COLUMNS)

_INSERT: Final = sql.SQL("INSERT INTO executive_synopsis ({}) VALUES ({})").format(
    sql.SQL(", ").join(map(sql.Identifier, _WRITTEN)),
    sql.SQL(", ").join(sql.Placeholder() * len(_WRITTEN))
)

_TABLE: Final = DocumentTable[ExecutiveSynopsisDocument, ExecutiveSynopsis](
    table="executive_synopsis", insert=_INSERT, kind=EXECUTIVE_SYNOPSIS,
    columns=DOCUMENT_COLUMNS, read_as=ExecutiveSynopsis
)

record = _TABLE.record
get_by_incident = _TABLE.get_by_incident

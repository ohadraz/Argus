"""The postmortem as a row: its columns, and what it is read back as."""

from __future__ import annotations

from typing import Final

from postmortem_contract import Postmortem, PostmortemDocument
from psycopg import sql

from incident_record.repository.document_rows import DocumentTable
from incident_record.repository.shapes import POSTMORTEM

# The document's columns, each named for the field it holds, said here rather
# than read off the model: a list read off the model would follow a field
# renamed and leave its column - and every row already in it - behind. Held to
# the model's fields by this module's suite, so a field renamed, added or
# dropped fails there, where a list nobody checked would leave one unwritten.
DOCUMENT_COLUMNS: Final = (
    "root_cause", "cause_in_plain_words", "executive_summary", "symptom",
    "customer_loss_estimate", "estimate_currency", "engineer_minutes", "responders",
    "paged", "shared_with", "responder_titles", "minutes_by_title", "tokens_spent",
    "assumptions", "pull_request", "recommended_action", "disproven_at", "leads", "impact",
    "detection", "trigger", "no_trigger", "resolution", "causal_chain", "contributing_factors",
    "hypotheses", "action_items", "lessons", "detection_lesson", "timeline",
    "changes_read", "log_messages_read", "deployment_changes_read", "code_read",
    "as_it_ran_read", "uses_outside_read", "cause_measured", "fix_branch_read",
    "deploys_reading", "flags_reading", "logs_reading", "review"
)
_WRITTEN: Final = ("incident_id", "created_at", "shape", *DOCUMENT_COLUMNS)

_INSERT: Final = sql.SQL("INSERT INTO postmortem ({}) VALUES ({})").format(
    sql.SQL(", ").join(map(sql.Identifier, _WRITTEN)),
    sql.SQL(", ").join(sql.Placeholder() * len(_WRITTEN))
)

_TABLE: Final = DocumentTable[PostmortemDocument, Postmortem](
    table="postmortem", insert=_INSERT, kind=POSTMORTEM, columns=DOCUMENT_COLUMNS,
    read_as=Postmortem
)

record = _TABLE.record
get_by_incident = _TABLE.get_by_incident

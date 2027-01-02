"""An incident's recorded events, said in words, once for every destination.

The account a reader follows is a rendering of the event stream and nothing
more: every event becomes exactly one line, and nothing here decides what an
event meant, groups two into a conclusion, or drops one it finds uninteresting.

It lives on its own rather than inside the page because the page is not the
only place an incident is read. The dashboard, Slack, and the postmortem all
say what happened, and they say it in the same words - one account rendered
once, rather than three descriptions of one incident that drift apart.

Nothing in here reaches a database or renders markup. It takes events and
values, and returns values; what puts tags around them belongs to whoever is
doing the showing. The one setting it declares, `ArgusAddressSettings`, is where
Argus's pages are reached from outside - what every destination links back to,
handed to each by its process's root.
"""

from narration.addresses import (
    ArgusAddressSettings,
    the_incident_page,
    the_postmortem_page,
    the_synopsis_file,
)
from narration.candidates import a_candidate_cause
from narration.clauses import as_a_clause
from narration.clock import a_minute, a_moment, a_window, is_a_moment
from narration.conversation import NOT_READ_YET, said_as_meant, the_messages_not_read_yet
from narration.detection import shorter_than_the_rules_wait, the_detection_lesson_said
from narration.findings import Finding, a_finding, pointed_at
from narration.flags import (
    FlagToggleRow,
    a_flag_history,
    said_as_a_state,
)
from narration.levels import (
    NOT_TOLD_APART,
    level_given_in,
    level_said_in,
    said_as_a_confidence,
    said_as_a_share,
)
from narration.lifecycle import where_a_report_came_from
from narration.lines import CandidateLine, CandidateNamed, NarrationLine
from narration.logs import LogLine, a_log_line, the_minutes_logged, what_narrowed_reads_leave_out
from narration.metrics import BucketRow, a_bucket_row, in_minute_order
from narration.money import said_as_money
from narration.narrating import a_narration_line, build_narration, each_wait_told_once, said_in_full
from narration.prose import InstantInProse, said_plainly, the_instants_in
from narration.readings import changes_not_listed, no_logs_listed
from narration.showing import (
    ShownRevision,
    as_shown,
    said_as_shown,
    said_as_the_document_shows,
    shown,
    the_links_in,
    the_pull_requests,
    the_revisions,
    the_short_forms,
)
from narration.voices import A_PERSON, ARGUS, CODEFIX, THE_PARTS_OF_ARGUS

__all__ = [
    "ARGUS",
    "A_PERSON",
    "ArgusAddressSettings",
    "BucketRow",
    "CODEFIX",
    "CandidateLine",
    "CandidateNamed",
    "Finding",
    "FlagToggleRow",
    "InstantInProse",
    "LogLine",
    "NOT_READ_YET",
    "NOT_TOLD_APART",
    "NarrationLine",
    "ShownRevision",
    "THE_PARTS_OF_ARGUS",
    "a_bucket_row",
    "a_candidate_cause",
    "a_finding",
    "a_flag_history",
    "a_log_line",
    "a_minute",
    "a_moment",
    "a_narration_line",
    "a_window",
    "as_a_clause",
    "as_shown",
    "build_narration",
    "changes_not_listed",
    "each_wait_told_once",
    "in_minute_order",
    "is_a_moment",
    "level_given_in",
    "level_said_in",
    "no_logs_listed",
    "pointed_at",
    "said_as_a_confidence",
    "said_as_a_share",
    "said_as_a_state",
    "said_as_meant",
    "said_as_money",
    "said_as_shown",
    "said_as_the_document_shows",
    "said_in_full",
    "said_plainly",
    "shorter_than_the_rules_wait",
    "shown",
    "the_detection_lesson_said",
    "the_incident_page",
    "the_instants_in",
    "the_links_in",
    "the_messages_not_read_yet",
    "the_minutes_logged",
    "the_postmortem_page",
    "the_pull_requests",
    "the_revisions",
    "the_short_forms",
    "the_synopsis_file",
    "what_narrowed_reads_leave_out",
    "where_a_report_came_from"
]

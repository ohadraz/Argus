"""One incident's whole account of itself, arranged for one screen.

The narration is what happened; the metrics, the logs, the changes and the flag
history are what it read - gathered into a table each rather than repeated under
every retrieval that returned them. A widening investigation reads overlapping
windows, so the same minute comes back several times, and four tables that each
say a thing once are readable where a dozen inline fragments saying it again
are not.

Deduplicated by the identity the evidence already has: a bucket is its minute,
a log line is its text, and a change - a flag's move among them - is what was
changed, which way and at which instant. Where a minute comes back twice the
later read wins, because it is the later read that Argus acted on. A line is
kept as many times as any one read holds it, since a line written twice is two
things said.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Iterable, Mapping, Sequence
from datetime import datetime
from hashlib import sha256

from core import UuidStr, to_iso, utc_now
from core.models import Alert, IncidentStatus
from evidence_contract import (
    ChangeEvent,
    ChangeIdentity,
    FlagChange,
    as_a_change,
    the_identity_of_change,
)
from incident_events import ChangesRetrieved, IncidentEvent, StatusChanged
from incident_record import Incident
from narration import (
    BucketRow,
    FlagToggleRow,
    LogLine,
    NarrationLine,
    ShownRevision,
    a_flag_history,
    a_moment,
    a_narration_line,
    build_narration,
    in_minute_order,
    pointed_at,
    shown,
    the_minutes_logged,
    the_pull_requests,
    the_revisions,
)
from postmortem_rendering import Run, a_reference, what_a_change_did
from pydantic import BaseModel, Field

from web_app.views.decorating import DecoratedLine, RowsHeld, decorated
from web_app.views.incidents import build_incident_summary


class ChangeRow(BaseModel):
    """One change the incident read, as its row in the postmortem names it:
    the change, what it is called - short where it is a revision, leading to
    its commit - and what it did, in the postmortem's own words.

    The words come from the postmortem's renderer rather than from a second
    wording here, so the page and the document name one revision one way.

    `when` is the moment it was made, said as the timeline says one - against
    the line that read it, so a change made on another day keeps its date."""

    change: ChangeEvent
    reference: Run
    summary: tuple[Run, ...]
    when: str


class Story(BaseModel):
    """One incident's account of itself, arranged for one screen.

    The narration is what happened; the metrics, the logs, the changes and the
    flag history are what it read, gathered into a table each rather than
    repeated under every retrieval that returned them. A widening investigation
    reads overlapping windows, so the same minute comes back several times - and
    four tables that each say a thing once are readable where a dozen inline
    fragments saying it again are not.
    """

    # Dressed for this page rather than as the renderer handed them over: the
    # class on a marked word and the link beside a line exist because this is a
    # web page, and are worked out here for that reason.
    narration: list[DecoratedLine]
    metrics: list[BucketRow]
    logs: list[LogLine]
    changes: list[ChangeRow]
    flag_changes: list[FlagToggleRow]
    # Whether the change channel was read at all. An empty answer from it is a
    # finding - it is what rules a deploy out - and a table that simply did not
    # appear would leave that finding unsaid.
    read_changes: bool
    # When the incident's last step was, or `None` where none is recorded. The
    # page counts from it, so a run that has stopped does not go on reading as
    # one at work.
    last_step_at: datetime | None
    # Each revision the incident read and how the page says it, for what is
    # shown beside the story - the walk's candidates - to say it alike.
    revisions: dict[str, ShownRevision] = Field(default_factory=dict)


class LiveIncident(BaseModel):
    """The incident somebody watching Argus is looking at.

    Header and story together, because they are one screen and answering "what
    is happening" in two calls invites the two halves to disagree about which
    incident they are describing.
    """

    id: UuidStr
    alert: Alert
    status: IncidentStatus
    created_at: datetime
    # When it stopped, or `None` while it runs. The page counts the elapsed
    # time itself from these two, so that the seconds advance smoothly between
    # polls rather than in the two-second steps the server can supply.
    finished_at: datetime | None
    elapsed_seconds: int
    story: Story
    # What this incident's page currently says, as one value. The page polls
    # every two seconds and almost every poll returns exactly what is already
    # on screen; re-rendering it anyway destroys everything the reader is doing
    # inside it - a scrolled table jumps to its first row, a minute they
    # followed a link to scrolls away, and the status badge's pulse restarts
    # mid-breath. Comparing this says whether there is anything to swap.
    version: str


def build_story(events: Sequence[IncidentEvent]) -> Story:
    """One incident's whole account: what happened, and what it read.

    The evidence is gathered here rather than left under the retrievals that
    returned it, because an investigation that widens reads the same minutes
    several times - and a reader scanning for the minute the errors started
    should find one table with that minute in it, not the fourth of six
    fragments that each contain a copy.

    Deduplicated by the identity the evidence already has: a bucket is its
    minute, a log line is its text, and a change - a flag's move among them -
    is what was changed, which way and at which instant. Where a minute comes
    back twice the later read wins, because it is the later read that Argus
    acted on.

    A line is kept as many times as any one read holds it. Two reads of the
    same minutes return one line twice, and that is one thing the service said;
    a service that wrote one line twice in a minute returns it twice in a
    single read, and that is two. Kept once, the page showed fewer lines than
    the line above it said were read back.
    """
    narration = build_narration(events)
    revisions = the_revisions(events)
    pull_requests = the_pull_requests(events)

    minutes: dict[str, BucketRow] = {}
    lines: dict[str, list[LogLine]] = {}
    # Each change with the moment of the line that read it.
    changed: dict[ChangeIdentity, tuple[ChangeEvent, datetime]] = {}
    toggled: dict[ChangeIdentity, tuple[FlagChange, datetime]] = {}

    for line in narration:
        minutes.update({bucket.bucket_id: bucket for bucket in line.buckets})
        held = Counter(log.text for log in line.log_lines)
        lines.update({log.text: [log] * held[log.text] for log in line.log_lines
                      if held[log.text] > len(lines.get(log.text, []))})
        # Keyed by the identity the postmortem keeps changes by, so the page
        # holds a row for each change the document names. Not by reference
        # alone: a flag toggle's reference is its flag, and one flag switched
        # three times is three changes under one reference.
        changed.update({the_identity_of_change(change): (change, line.at)
                        for change in line.changes})
        # A flag's move keyed alike, as the change it is: one flag moving twice
        # is two changes, and it is exactly the flag that moved twice - tried,
        # then put back - whose second move a reader must not lose.
        toggled.update({the_identity_of_change(as_a_change(toggle)): (toggle, line.at)
                        for toggle in line.flag_changes})

    flag_history = a_flag_history([(toggle, to_iso(read_at)) for toggle, read_at in
                                   sorted(toggled.values(), key=lambda read: read[0].occurred_at)])
    logs = sorted((log for each in lines.values() for log in each),
                  key=lambda log: log.stamp or "")
    rows = the_rows_held(minutes.values(), logs, flag_history)

    return Story(
        narration=[decorated(_pointed_at(shown(line, revisions, pull_requests), rows), held=rows)
                   for line in narration],
        # A restart is found here, once every read's minutes are one table:
        # two reads either side of one each hold a single process.
        metrics=in_minute_order(minutes.values()),
        logs=logs,
        changes=[_a_row(change, revisions, read_at)
                 for change, read_at in sorted(changed.values(),
                                               key=lambda read: read[0].occurred_at)],
        flag_changes=flag_history,
        read_changes=any(isinstance(event, ChangesRetrieved) for event in events),
        last_step_at=_when_the_last_step_was(events),
        revisions=revisions
    )


def build_live_incident(incident: Incident,
                        events: Sequence[IncidentEvent],
                        now: Callable[[], datetime] = utc_now) -> LiveIncident:
    """Arranges one incident into the screen somebody watches it on.

    `now` is injected because the elapsed time is the one value here that does
    not come out of the rows, and a clock reached for internally is a clock no
    test can hold still.
    """
    finished_at = _when_it_finished(incident, events)
    story = build_story(events)

    return LiveIncident(
        id=incident.id,
        alert=incident.alert,
        status=incident.status,
        created_at=incident.created_at,
        finished_at=finished_at,
        elapsed_seconds=int(((finished_at or now()) - incident.created_at).total_seconds()),
        story=story,
        version=a_version_of(build_incident_summary(incident), finished_at, story)
    )


def a_version_of(*shown: BaseModel | datetime | None) -> str:
    """A short value that changes exactly when what a page shows does.

    Everything the page renders goes in except an elapsed time, which is a
    clock rather than a fact about the incident and is counted by the browser
    for that reason. Including it would make every poll a change, which is the
    same as having no version at all.

    A hash rather than a counter: there is no writer to keep a counter, and the
    question being asked - "is this the same page I am already showing?" - is
    answered by the content itself.
    """
    said = "|".join(each.model_dump_json() if isinstance(each, BaseModel) else str(each)
                    for each in shown)

    return sha256(said.encode()).hexdigest()[:16]


def _a_row(change: ChangeEvent, revisions: Mapping[str, ShownRevision],
           read_at: datetime) -> ChangeRow:
    """A change read, named by the short form a line says its revision by -
    and, where it is no revision the incident can open, as it was read - and
    when it was made, against `read_at`, the moment of the line that read it."""
    shown_as = revisions.get(change.reference)
    short = shown_as.short if shown_as is not None else change.reference

    return ChangeRow(change=change,
                     reference=a_reference(change, short),
                     summary=what_a_change_did(change, short),
                     when=a_moment(change.occurred_at, beside=to_iso(read_at)))


def the_rows_held(metrics: Iterable[BucketRow],
                  logs: Iterable[LogLine],
                  flags: Iterable[FlagToggleRow]) -> RowsHeld:
    """The rows a page showing these tables holds, for its lines and findings
    to lead to.

    Answered once, for the timeline and the walk's candidates alike: two
    answers to it are links that can come to land on different rows. A flag is
    held where its history has a row for it - the table's anchor is on the
    flag's latest move, and every flag in the history has one.
    """
    return RowsHeld(minutes=[bucket.bucket_id for bucket in metrics],
                    logged=the_minutes_logged(logs),
                    flags=list(dict.fromkeys(row.flag for row in flags)))


def _pointed_at(line: NarrationLine, held: RowsHeld) -> NarrationLine:
    """One line, with its findings pointed at the minutes the page holds.

    Done here rather than while the line is built, because a finding cited at
    10:14 can only link to 10:14 once it is known that 10:14 is on the page -
    and that is not known until every metrics retrieval has been read.
    """
    if not line.candidates:
        return line

    return line.model_copy(update={"candidates": [
        candidate.model_copy(update={"evidence": [
            pointed_at(cited, held.minutes, held.logged) for cited in candidate.evidence
        ]})
        for candidate in line.candidates
    ]})


def _when_the_last_step_was(events: Sequence[IncidentEvent]) -> datetime | None:
    """The latest moment anything but the chat recorded.

    The alert being received counts, though it is recorded before the walk
    begins: a worker that was down from the start leaves nothing else to count
    from. What people write, and what the chat makes of it, is passed over - it
    goes on arriving while the walk stands still, and counted it would hide
    exactly that.

    Read off the events rather than the lines: repeated looks at the service
    are one line, and it keeps the first look's time. And the latest of them
    rather than the last recorded, because a walk taken up again may record a
    change it made before, dated when it made it.
    """
    return max((event.at for event in events
                if not a_narration_line(event).outside_the_walk), default=None)


def _when_it_finished(incident: Incident,
                      events: Sequence[IncidentEvent]) -> datetime | None:
    """The moment a finished incident stopped, or `None` while it is running.

    An elapsed time that kept climbing after the incident ended would report
    the age of the record rather than the length of the incident.

    Taken from the status change that ended it, falling back to the last thing
    recorded at all: an incident can reach a terminal status without that
    change appearing in its stream - it was resolved before the stream existed,
    or by a path that publishes nothing - and a header that answered "still
    going" for one of those would be wrong in the one way this field exists to
    prevent.
    """
    if not incident.status.is_terminal():
        return None

    ended = [
        event.at
        for event in events
        if isinstance(event, StatusChanged) and event.to_status.is_terminal()
    ]

    if ended:
        return ended[-1]

    return events[-1].at if events else incident.created_at

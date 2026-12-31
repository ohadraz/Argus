"""The incident record: the tables, and what is done to an incident that is
not the walk.

Its operations behind one public name. `intake` takes an alert and makes an
incident of it, or keeps it with one going on for its service, `joined_alerts` is
what becomes of those kept once that incident is over - `JoinedAlert` is one, and
`RuleAnswer` what its rule said - `withdrawal` stops one and answers whether anybody
still wants it walked, `ingesting` records a person's words about one, once, `publishing` is
the one subscriber the event stream has - where an event is written on the
connection its decision is written on - `following` is how a reader of the
event log finds what it has not yet read and keeps its place - the relay's
named `CHAT_RELAY` - and whether it `has_passed` an incident's first line, which
a write-up asks before it reads the record, `waiting` is how
a walk holds off its next step while a person is asked to confirm - and which
ending a message asked for the incident still accepts, which whoever offers it
asks too -
and `tracing` is how any later work on an incident continues the trace its alert
arrived in.

A person ending an incident is one path whichever door they said it through:
`AtAPersonsWord` resolves or withdraws it inside its own trace, and answers
`NoSuchIncident`, `Refused` or `EndedAsSaid` for the door to answer in its own
terms. The decisions a door asks before that are the record's too, so every
process that hears from a tool asks them alike: `incidents_a_page_is_about` is
which incidents an on-call page is about, `the_incident_of_thread` which
incident a chat thread is, and `accept_offer` whether a press of an offer's
button is accepted. `pages_about_an_incident` asks the first the other way
round, for a write-up of who responded.

What the record holds is reached by role, never by table. A reader of one
incident holds `IncidentReads`, the pages choosing which incidents to show hold
`IncidentsOnShow`, whatever hears from another tool holds `IncidentNames`, the
reader of people's messages holds `IncidentConversation`, the walk holds
`TheWalksWrites`, the Mitigator's attempt writes its action's rows through
`AttemptsOnRecord` - the ledger its port asks for, built over the walk's own
fenced connections - and the processes that walk runs and change the world for
them hold `RunQueue`. Each answers in domain values - the incident whole is
`Incident`, and which one it is and where it stands `IncidentStanding` - and each
is built on a unit of work its caller holds (`<role>_on`), so a writer's rows
commit with the line it publishes beside them and a reader's several questions
can be one moment - they are, inside
`postgres.at_one_moment` - or, where a caller holds only where connections come
from, over those (`<role>_over`), each call on a connection of its own. A reader
of the whole incident at once takes `the_snapshot_of` it, every part read once,
and `HistoryOnRecord` answers the Postmortem Writer's port with that and with
what the incident spent, and the executive synopsis's with the incident written
up: its alert, its stored postmortem and its account.

`repository` is this package's own: the tables, one module each, which the
roles read and write. Nothing that ships outside the package imports it - a
layering contract holds that - so what a table looks like is a question only
this package has to answer. A suite arranging rows still reaches it, as a
fixture reaches what it sets up.
"""

from __future__ import annotations

from incident_record.a_persons_word import (
    AtAPersonsWord,
    EndedAsSaid,
    NoSuchIncident,
    PersonsEnding,
    Refused,
    at_a_persons_word_over,
)
from incident_record.attempt_ledger import AttemptsOnRecord
from incident_record.chat_threads import (
    Accepted,
    NotAccepted,
    NotAcceptedBecause,
    accept_offer,
    the_incident_of_thread,
)
from incident_record.ending import (
    EndedByAPerson,
    IsStillWanted,
    StillHeld,
    ended_by_a_person_via,
    still_held_via,
    wanted_until_a_person_ends_it,
)
from incident_record.following import (
    CHAT_RELAY,
    Backlog,
    Place,
    events_since,
    has_passed,
    place_for,
)
from incident_record.history import HistoryOnRecord
from incident_record.incident import (
    CurrentIncidentUnreadable,
    HistoryPage,
    Incident,
    IncidentStanding,
    JoinedAlert,
)
from incident_record.incident_conversation import (
    IncidentConversation,
    incident_conversation_on,
    incident_conversation_over,
)
from incident_record.incident_names import (
    IncidentNames,
    incident_names_on,
    incident_names_over,
)
from incident_record.incident_reads import (
    IncidentReads,
    incident_reads_on,
    incident_reads_over,
)
from incident_record.incidents_on_show import IncidentsOnShow, incidents_on_show_on
from incident_record.ingesting import ingest_a_message
from incident_record.intake import start_incident
from incident_record.joined_alerts import RuleAnswer
from incident_record.no_longer_open import NoLongerOpen
from incident_record.on_call_pages import (
    ReadPagesLife,
    ReadPagesUnder,
    incidents_a_page_is_about,
    pages_about_an_incident,
)
from incident_record.publishing import (
    PublisherFor,
    acknowledge_alert,
    calls_into,
    events_into,
    events_into_connection,
    publish_beside,
)
from incident_record.resolution import resolve_incident
from incident_record.run import ChangeInFlight, Run
from incident_record.run_queue import RunQueue, run_queue_on
from incident_record.snapshot import the_snapshot_of
from incident_record.tracing import NO_TRACE_CONTEXT, inside_the_incidents_trace
from incident_record.unstarted import tell_of_the_unstarted
from incident_record.waiting import (
    WaitForPeople,
    accepts_what_was_asked,
    waiting_for_people_via,
)
from incident_record.walk_step import the_current_step, within_step
from incident_record.walks_writes import TheWalksWrites, the_walks_writes_on
from incident_record.withdrawal import withdraw_incident

__all__ = [
    "CHAT_RELAY",
    "Accepted",
    "AttemptsOnRecord",
    "AtAPersonsWord",
    "Backlog",
    "ChangeInFlight",
    "CurrentIncidentUnreadable",
    "EndedAsSaid",
    "EndedByAPerson",
    "HistoryOnRecord",
    "HistoryPage",
    "Incident",
    "IncidentConversation",
    "IncidentNames",
    "IncidentReads",
    "IncidentStanding",
    "IncidentsOnShow",
    "IsStillWanted",
    "JoinedAlert",
    "NoLongerOpen",
    "NoSuchIncident",
    "NotAccepted",
    "NotAcceptedBecause",
    "PersonsEnding",
    "Place",
    "PublisherFor",
    "ReadPagesLife",
    "ReadPagesUnder",
    "Refused",
    "RuleAnswer",
    "Run",
    "RunQueue",
    "StillHeld",
    "TheWalksWrites",
    "WaitForPeople",
    "accept_offer",
    "accepts_what_was_asked",
    "acknowledge_alert",
    "at_a_persons_word_over",
    "calls_into",
    "ended_by_a_person_via",
    "events_into",
    "events_into_connection",
    "events_since",
    "has_passed",
    "incident_conversation_on",
    "incident_conversation_over",
    "incident_names_on",
    "incident_names_over",
    "incident_reads_on",
    "incident_reads_over",
    "incidents_a_page_is_about",
    "incidents_on_show_on",
    "ingest_a_message",
    "inside_the_incidents_trace",
    "NO_TRACE_CONTEXT",
    "pages_about_an_incident",
    "place_for",
    "publish_beside",
    "resolve_incident",
    "run_queue_on",
    "start_incident",
    "still_held_via",
    "tell_of_the_unstarted",
    "the_current_step",
    "the_incident_of_thread",
    "the_snapshot_of",
    "the_walks_writes_on",
    "waiting_for_people_via",
    "wanted_until_a_person_ends_it",
    "withdraw_incident",
    "within_step"
]

"""Everything a walk is supplied with.

`ports` says what each collaborator's shape is; this says that the list of them
is the Orchestrator's whole contract with the process running it. Five records
rather than an argument for each of them, and `Collaborators` holding the five:
one for each part of a walk, and one for what its steps share. A node names what
it needs, and the graph hands it over.

Which is what makes the walk testable without a database. A test builds its own
records and gets the real nodes, the real state machine and the real routers,
with only the agents and the repositories standing in for themselves. Where a
deployment supplies the real ones is the worker's root,
`apps.worker.assembling`, outside the Orchestrator altogether: it names every
vendor the walk reads.

One field, one record. What several steps are supplied with is the walk's own
(`WalkPorts`) rather than a copy in each of their records, because two copies
can be bound to two things - and two steps of one walk would then publish to
different places.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from incident_events import Publisher
from incident_record import EndedByAPerson, StillHeld, WaitForPeople

from orchestrator.walk.ports import (
    ActionsTaken,
    Admit,
    ClaimFixFor,
    DiscardTheInterruptedStep,
    FetchDependencies,
    FetchDeployments,
    FetchFlagChanges,
    FixClaimedIn,
    HasComeBack,
    Investigate,
    LeadsOf,
    MitigationAttempts,
    ProposeFix,
    ReadWhatScales,
    RecallSimilar,
    RecordHypothesis,
    RecordOutcome,
    RecordPostmortem,
    RecordSynopsis,
    RecordWeighing,
    RememberIncident,
    TransitionIncident,
    WhatArgusDidIn,
    WritePostmortem,
    WriteSynopsis,
)


@dataclass(frozen=True)
class InvestigationPorts:
    """What finding the cause takes: the Investigator, what the walk reads
    beside it, and where what it concluded is kept."""

    investigate: Investigate
    recall_similar: RecallSimilar
    record_hypothesis: RecordHypothesis
    fetch_flag_changes: FetchFlagChanges
    fetch_deployments: FetchDeployments
    fetch_dependencies: FetchDependencies
    # Where what the Investigator made of each lead people gave is kept. The
    # leads themselves are the walk's, since Code-Fix reads them too.
    record_weighing: RecordWeighing


@dataclass(frozen=True)
class MitigationPorts:
    """What judging a proposed action takes, and performing the one admitted.

    One record because they are one decision and its act. The gate is handed the
    first four alone: it judges, and `attempts` is how something is done. The round that
    orders the candidates asks `what_scales` too, so that memory puts none of them behind
    one the gate ends at.
    """

    # The autonomy policy the gate asks. A record field because one of its
    # refusals - a kind nobody declared - cannot be reached with any action
    # Argus has; a stand-in can refuse, and can never admit.
    admit: Admit
    # Whether the service came back before the action the gate is asked about: the
    # read alone, since the gate judges and does nothing.
    has_come_back: HasComeBack
    # Whether a scale-out has room, or would be taken back.
    what_scales: ReadWhatScales
    record_outcome: RecordOutcome
    # The Mitigator's attempt at the action the gate admitted: planned, claimed,
    # taken and recorded through the ledger it was built with, or an earlier
    # worker's attempt picked up where its claim says it stopped.
    attempts: MitigationAttempts


@dataclass(frozen=True)
class FixPorts:
    """What proposing a fix to the code takes: Code-Fix, what it reads of the
    incident, and the claim that keeps its answer."""

    propose_fix: ProposeFix
    # What Argus did about the incident, read back for Code-Fix with whether
    # each change still stands - the later word on what the leads were weighed
    # as.
    what_argus_did: WhatArgusDidIn
    # The incident's fix claim, read and written: what Code-Fix decided to
    # propose, recorded before any of it is written, so a step run again
    # pushes it rather than asking the model again.
    claimed_fix: FixClaimedIn
    claim_fix: ClaimFixFor


@dataclass(frozen=True)
class ClosingPorts:
    """What an incident that is over takes: what was tried is remembered, and
    its postmortem and its synopsis are written and kept."""

    actions_taken: ActionsTaken
    remember_incident: RememberIncident
    write_postmortem: WritePostmortem
    record_postmortem: RecordPostmortem
    write_synopsis: WriteSynopsis
    record_synopsis: RecordSynopsis


@dataclass(frozen=True)
class WalkPorts:
    """What every step runs inside, and what several of them share.

    What says where an incident stands, whether anybody still wants it, whether
    the run is still this process's and whether it is on its last try; and what
    no one step owns: where events go, what people said, and how many rounds
    there are.
    """

    transition_incident: TransitionIncident
    # What a step run again from its checkpoint takes back before it runs - what
    # it will write again - saying so where it had written anything.
    discard_the_interrupted_step: DiscardTheInterruptedStep
    # Whether a person has ended the incident, and how. Asked before and after
    # every node and by the agents between their steps, and the one thing a
    # walk's own state cannot tell it.
    ended_by_a_person: EndedByAPerson
    # Whether the run being walked is still this process's. Asked with the
    # ending by the agents between their steps, so a walk paused past its lease
    # stops at its next turn rather than paying for every turn left.
    still_held: StillHeld
    # Whether this is the run's last try, on which a step that answers its own
    # failures - Code-Fix's, and the filing for long-term memory - says what
    # stopped it rather than leaving it to a later try. The two writers are
    # built with the same question.
    last_try: Callable[[], bool]
    # Holds the walk off its next step while a person Argus asked to confirm
    # the incident is over has yet to answer. Asked after each step.
    wait_for_people: WaitForPeople
    publisher: Publisher
    # What people told the incident in its thread, as leads. The one input to an
    # incident Argus did not produce, read as the walk goes because a person can
    # write while an agent is working.
    leads_of: LeadsOf
    # How many times one incident may be investigated. On the record
    # rather than read by the graph, because it is a fact about the
    # deployment and `build_graph` is where a walk is assembled, not
    # where configuration is discovered.
    max_rounds: int


@dataclass(frozen=True)
class Collaborators:
    """What the graph hands to its nodes, in one value: a record for each part
    of the walk, and the walk's own.

    Nothing here is defaulted, in this record or in the five: a default would be
    the real Anthropic-backed investigator quietly reached by a test that forgot
    to name one, and forgetting is exactly what these records exist to make
    impossible.
    """

    investigation: InvestigationPorts
    mitigation: MitigationPorts
    fix: FixPorts
    closing: ClosingPorts
    walk: WalkPorts

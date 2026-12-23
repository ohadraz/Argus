"""One round of investigation: what it found, and its account of finding it.

The round also reads the flag provider, which the node that proposes an action
used to do. It has to: what memory demotes, and what the walk skips, is the
action a candidate would be answered with - and that question cannot be asked
before the history is in hand. Read once here and carried, so that the round
that chose a candidate and the node that acts on it reason about one account of
the provider rather than two.
"""

from __future__ import annotations

import logging
from datetime import datetime
from functools import partial
from typing import Final

from conversation_contract import ThreadMessage
from core import said_in_its_words, to_iso
from core.models import IncidentStatus

# `records_nothing` is aliased because `events` and `replay` each call their
# no-op sink `nobody`, correctly and for the same reason - and this module
# holds both.
from core.replay import Recorder, Replay, receipted
from core.replay import nobody as records_nothing
from evidence_contract import ChangeEvent, FlagChange, ServiceDependency
from incident_events import (
    Actor,
    AgentInvoked,
    AlarmDisproven,
    CandidatesReordered,
    FlagChangesRetrieved,
    Publisher,
    RecalledIncident,
    RetrievalUnanswered,
    SimilarIncidentsRecalled,
    nobody,
    publish,
)
from incident_memory.describing import what_it_looked_like
from incident_memory.ordering import demoting_what_was_refuted
from incident_record import IsStillWanted
from investigation_contract import Disproof, Hypothesis
from narration import THE_CLAIM_WAS_NOT_IN_THE_WINDOW

from orchestrator.walk.candidates import (
    the_circumstances,
    the_next_worth_trying,
    what_each_would_do,
)
from orchestrator.walk.choosing import nothing_left_to_try
from orchestrator.walk.deltas import Narration, StateDelta
from orchestrator.walk.ports import (
    FetchDependencies,
    FetchDeployments,
    FetchFlagChanges,
    Investigate,
    LeadsOf,
    RecallSimilar,
    RecordHypothesis,
    RecordWeighing,
)
from orchestrator.walk.routes import ESCALATED_ROUTE, FIXING_ROUTE, MITIGATING_ROUTE
from orchestrator.walk.state import Disproven, IncidentState, NothingWorthTrying

_logger = logging.getLogger(__name__)

# What the walk says it asked for when the flag provider would not answer. Public
# because no request is published before the flags are read, so this is how
# whoever reads the account tells a history asked for and never answered from
# one nobody asked for.
ASKING_THE_FLAG_PROVIDER: Final = "what the flag provider recorded changing"

# The read tier's name for the register, and the name it asks the service by -
# what the round's own read of it is filed under (spec §4 principle 6).
GET_SERVICE_DEPENDENCIES_TOOL: Final = "get_service_dependencies"
SERVICE_ARGUMENT: Final = "service"


def _nobody_stops_it(incident_id: str, /) -> bool:
    """The answer for a caller with no walk to stop - a test about something
    else - whose investigation runs to its own end as it always did."""
    return True


def _nobody_wrote(incident_id: str, /) -> list[ThreadMessage]:
    """The thread for a caller with no thread to read - a test about something
    else - whose investigation is told nothing, as it always was."""
    return []


def _keeps_nothing(lead: ThreadMessage, /) -> None:
    """Where a weighing goes for a caller with no record to keep it in."""


def investigator_node(
    state: IncidentState,
    record_hypothesis: RecordHypothesis,
    investigate: Investigate,
    recall_similar: RecallSimilar,
    fetch_flag_changes: FetchFlagChanges,
    fetch_dependencies: FetchDependencies,
    fetch_deployments: FetchDeployments | None = None,
    publisher: Publisher = nobody,
    recorder: Recorder = records_nothing,
    still_wanted: IsStillWanted = _nobody_stops_it,
    leads_of: LeadsOf = _nobody_wrote,
    record_weighing: RecordWeighing = _keeps_nothing
) -> StateDelta:
    """Forms a hypothesis, records every candidate it considered, and reports
    whether any of them is worth acting on (spec §7.2, §10).

    It does not decide the incident's status. What it reports - the candidate
    list, the index of the one to try, and an ending where the round found
    nothing worth trying - is what the status is derived from, one place
    further out.

    `record_hypothesis` defaults to the real recorder, and
    repository write, injectable so this node's logic can be unit tested without
    a live Target Service or database - mirroring the seams
    `investigation_agent.investigate()` establishes for its own retrieval and
    model calls.

    `fetch_deployments` is the one collaborator that may be absent, and absent
    means the history was never read rather than that nothing was deployed: it
    is carried as `None`, which is what an unreadable history is carried as. One
    mode reads it, so a walk without it loses that mode's rollback and nothing
    else.

    `still_wanted` is handed to the agent bound to this incident, so it can stop
    between turns; findings it reports as stopped are not acted on at all -
    nothing recorded, nothing read, no memory searched. The empty delta leaves
    the walk's own check to route out.

    `leads_of` is bound the same way, and asked by the agent before each turn,
    so a lead written mid-investigation reaches the model on the turn after it
    is understood. What the agent made of each lead it was shown comes back
    with its findings and is kept before anything else is done with them: the
    record is where the next round, Code-Fix, the postmortem and the person
    who wrote it read the standing from.

    `recorder` is where the receipts go: the Investigator's own, handed down,
    and the round's three reads of its own - the two change histories, which
    each file theirs where their tier is called, and the register, which is the
    read tier's call itself and so is receipted here (spec §4 principle 6)."""
    publish(AgentInvoked(incident_id=state.incident_id, agent=Actor.INVESTIGATOR), publisher)

    findings = investigate(
        alert=state.alert,
        incident_id=state.incident_id,
        # Handed down rather than left to the agent's own default, so the
        # Investigator's account of what it read and this node's account of
        # what it did are one narration instead of two.
        publisher=publisher,
        # The same handing-down for the receipts. The agent's own default
        # records nowhere, which is right for a unit test and wrong for a run
        # nobody can afford to repeat.
        recorder=recorder,
        # Both empty on a first round. On a later one they are what makes the
        # round worth paying for: what earlier rounds already read, and what has
        # already been tried and did not help.
        already_read=state.history.already_read,
        already_refuted=state.history.attempts,
        still_wanted=partial(still_wanted, state.incident_id),
        leads=partial(leads_of, state.incident_id),
        # `None` on a first round, which measures one. On a later one, the minute
        # the first established: the window this round reads is one Argus has
        # since acted on, and what departs there is what the action left behind.
        established_onset=state.history.onset,
        # What this round numbers its candidates on from, so each is said by
        # the number it keeps for the whole incident.
        earlier_candidates=state.history.candidates_formed
    )
    if findings.stopped:
        return StateDelta()

    for lead in findings.leads_weighed:
        record_weighing(lead)

    if findings.disproof is not None:
        # The window contradicted what the alarm claimed, so there is no incident
        # for the rest of this round to be about. Returned here rather than
        # carried through it: every read below asks what changed around a fault
        # that did not happen, and memory would be searched for incidents
        # resembling a service that was well.
        return _the_alarm_was_disproven(state, findings.disproof, publisher)

    # The flag provider's account of what changed, read here rather than in
    # the node that proposes an action. What memory compares is not a candidate
    # but the action that answers it, and that question cannot be asked before
    # the history is in hand - so it is read at the top of the round, once, and
    # carried to everything in the round that needs it.
    #
    # Each of the three reads below is a call out of the process, and files a
    # receipt under this incident.
    replay = Replay(state.incident_id, recorder)
    flag_changes = _what_the_provider_recorded(
        state, readings_cover_the_incident=findings.readings_cover_the_incident,
        fetch_flag_changes=fetch_flag_changes, publisher=publisher, replay=replay
    )
    # And the platform's account of what was deployed, over the same window: a
    # mode that names the damage rather than the change is answered by undoing
    # whichever of the two sits at the onset, so the two are read as one.
    deployments = _what_the_platform_recorded(
        state, readings_cover_the_incident=findings.readings_cover_the_incident,
        fetch_deployments=fetch_deployments, publisher=publisher, replay=replay
    )
    # The estate this incident is allowed to reach into, read in the same
    # breath. Nothing in this round uses it: it is read here because it is
    # read *once*, and the node that needs it is a gate two steps away that
    # must not have its answer depend on a document store being up at the
    # instant it asks.
    dependencies = _what_the_register_lists(
        state,
        receipted(replay, GET_SERVICE_DEPENDENCIES_TOOL, fetch_dependencies, SERVICE_ARGUMENT),
        publisher
    )
    # What each deployment looked into changed, this round's beside every earlier
    # round's - the first answer about a revision standing, since one deploy
    # changed one thing.
    deployment_changes = {**findings.deployment_changes, **state.history.deployment_changes}
    # What earlier incidents on this service looked like this one. Searched once
    # per round rather than once per candidate: one search, and a deterministic
    # order for everything below to reason from.
    #
    # The description is built from this round's best answer, because that is
    # what this incident looks like as far as anyone knows yet - the alert's own
    # words plus what the investigation just concluded.
    #
    # Held in a local rather than read inside the demotion, because two readers
    # want it: what memory demotes, and the account of the search itself.
    recalled = recall_similar(
        what_it_looked_like(state.alert, findings.candidates[0]),
        state.alert.service
    )

    # Said before anything is done with it, and said whether or not anything is.
    # A reordering needs a candidate to move something behind, and how many
    # candidates a round offers is the model's to decide - so a timeline carrying
    # only the reordering is silent about memory on the walks where memory was
    # read and did find something.
    if recalled:
        publish(
            SimilarIncidentsRecalled(
                incident_id=state.incident_id,
                recalled=[RecalledIncident(incident_id=remembered.incident_id,
                                           tried=remembered.tried)
                          for remembered in recalled]
            ),
            publisher
        )

    # What memory makes of this round's candidates, before anything is chosen from
    # them. The action that answers a candidate is what is matched, not the
    # candidate's own prose - which is why the flag history had to be in hand
    # before this point, and why the alert's keys go with it: the action for a
    # divergence is addressed to entries only the evidence ever named, so a
    # candidate asked without them is a candidate memory has nothing to
    # recognise.
    reordered = demoting_what_was_refuted(
        what_each_would_do(
            findings.candidates,
            # The placement this round's investigation recorded, not the state's:
            # the state still holds the last round's until this node returns.
            the_circumstances(
                state.alert, flag_changes, deployments, findings.placement,
                deployment_changes=deployment_changes, onset=state.history.onset or findings.onset
            )
        ),
        recalled
    )
    candidates = [entry.candidate for entry in reordered.candidates]

    if reordered.moved is not None and reordered.on_the_strength_of is not None:
        publish(
            CandidatesReordered(
                incident_id=state.incident_id,
                action_type=reordered.moved.action_type,
                subject=reordered.moved.subject,
                on_the_strength_of=reordered.on_the_strength_of
            ),
            publisher
        )

    # Routing reads the best answer, as it always has. The rest are what the
    # walk moves on to when this one is refuted.
    # The best answer this round has that the walk has not already disproved.
    # On a first round that is simply the best answer; on a later one it matters,
    # because a re-investigation is free to reach the same conclusion as the one
    # that was just refuted, and acting on it again would take the same action
    # over and over until the round budget ran out - a flag moved back and
    # forth, or a service restarted once per round, which is the same loop
    # wearing a different word.
    next_up = the_next_worth_trying(reordered.candidates, state.history.attempts, start=0)
    hypothesis = next_up[1] if next_up is not None else candidates[0]
    # A named cause is enough to start the walk. Confidence used to gate this,
    # and gating it here was answering the wrong question: a mitigation that is
    # taken alone, confirmed against the service and put back when it does not
    # help costs two minutes, so what admits it is whether there is anything to
    # try - not how sure the model is that this one is right. An ambiguous
    # incident is exactly the case that produced middling confidence and no
    # action at all, which is the case the walk exists for.
    #
    # Reported rather than acted on. That this round found nothing worth trying
    # is what the investigation learned, and it is the one thing that tells an
    # investigation with nothing to offer apart from a walk that has worked
    # through everything it was offered - the two leave the same list behind.
    #
    # Asked with nothing tried, because a round whose every cause the walk has
    # already tried is the second of those and not the first. It named causes;
    # the walk has answered each of them already, so the list is spent - and a
    # spent list goes where the walk sends one out of candidates, to a fix.
    # Counted as finding nothing, it escalated past Code-Fix with "hypothesis
    # formed" as the reason.
    nothing_worth_trying = the_next_worth_trying(reordered.candidates, [], start=0) is None
    the_list_is_spent = next_up is None and not nothing_worth_trying
    # Every candidate, not only the one about to be tried. The incident's
    # record should say what was considered as well as what was acted on - a
    # runner-up that never reached the table is a finding a human picking the
    # incident up cannot see Argus ever having had.
    for candidate in candidates:
        record_hypothesis(candidate)

    return StateDelta(
        hypothesis=hypothesis,
        candidates=candidates,
        # Past the end where the list is spent, which is what says so: no
        # candidate is under test, and nothing this round found is left to try.
        candidate_index=(next_up[0] if next_up is not None
                         else len(candidates) if the_list_is_spent else 0),
        # Carried on, including where it is `None`: the nodes after this one
        # act on the same history this round was reasoned from, and a provider
        # that could not be read has to reach them as that rather than as a
        # history that happens to be empty.
        flag_changes=flag_changes,
        deployments=deployments,
        # This round's placement, `None` included: every round re-reads, and a
        # placement this round could not read must clear the last one rather
        # than leave pods recorded against an earlier onset standing.
        placement=findings.placement,
        deployment_changes=deployment_changes,
        # Carried on for the gate, which is where it is finally asked a
        # question. Empty where the register would not answer, deliberately
        # indistinguishable from a register that listed nothing: both leave
        # every mitigation addressed to the alerting service available and
        # refuse everything aimed elsewhere.
        dependencies=dependencies,
        # Everything read across this incident, not only this round's, so a
        # third round is told about the first as well as the second.
        already_read=[*state.history.already_read, *findings.already_read],
        # This round's reading of the window, not the incident's accumulated one:
        # every round re-reads, and what the gate needs to know is whether the
        # evidence in front of the walk now says anything about the incident's own
        # minutes.
        readings_cover_the_incident=findings.readings_cover_the_incident,
        onset=state.history.onset or findings.onset,
        rounds=state.history.rounds + 1,
        # What this round was told had been tried, so the walk can tell whether
        # anything was refuted after it.
        attempts_handed=len(state.history.attempts),
        candidates_formed=state.history.candidates_formed + len(candidates),
        ending=NothingWorthTrying() if nothing_worth_trying else None,
        # The spent list in the walk's own words for one, since it is the same
        # move for the same reason.
        narration=(nothing_left_to_try(state.history.attempts) if the_list_is_spent
                   else Narration(action=_what_the_investigation_did(hypothesis)))
    )


def _what_the_provider_recorded(state: IncidentState,
                                *,
                                readings_cover_the_incident: bool,
                                fetch_flag_changes: FetchFlagChanges,
                                publisher: Publisher,
                                replay: Replay) -> list[FlagChange] | None:
    """What the flag provider says changed, or `None` where it would not say.

    A provider that cannot be read answers nothing rather than raising. "I
    could not find out what changed" and "nothing changed" lead to the same
    place - no action, and a human - and neither is a reason to fail the
    graph. They are not the same fact, though, which is why the failure is
    `None` and not an empty list: everything downstream that reasons about a
    flag reasons differently about the two.

    Published from here, because this is where it is read. The account carries
    the whole basis of every action this round might propose - which flag
    moved, which way, and when - and by the time an action exists that history
    has already been reduced to one decision about one flag.

    The failure is published as the thing it is, and never as an empty history:
    an empty history on the page would state that nothing had changed, and the
    two look identical there while meaning opposite things. Saying nothing at all
    was the other way of getting it wrong - a channel that was asked and refused
    then reads exactly like one nobody thought to try, which is the distinction
    `ChannelsUnread` exists to draw and cannot draw on its own.
    """
    try:
        history = fetch_flag_changes(
            onset=_where_the_change_window_ends(state,
                                                readings_cover_the_incident=readings_cover_the_incident),
            replay=replay
        )
    except Exception as unanswered:
        _logger.warning("flag history could not be read", exc_info=True)
        # No minute, because there is none to name: this is the window the round
        # asked about rather than a minute being judged, and a field filled in to
        # look complete would put a moment on the page that nothing measured.
        publish(
            RetrievalUnanswered(
                incident_id=state.incident_id,
                what_was_asked=ASKING_THE_FLAG_PROVIDER,
                because=said_in_its_words(unanswered)
            ),
            publisher
        )

        return None

    publish(
        FlagChangesRetrieved(incident_id=state.incident_id,
                             changes=history.changes,
                             window_start=to_iso(history.since),
                             window_end=to_iso(history.until)),
        publisher
    )

    return history.changes


def _what_the_platform_recorded(state: IncidentState,
                                *,
                                readings_cover_the_incident: bool,
                                fetch_deployments: FetchDeployments | None,
                                publisher: Publisher,
                                replay: Replay) -> list[ChangeEvent] | None:
    """What the platform says was deployed to the alerting service, or `None`
    where it would not say or nobody wired it.

    The flag history's twin, over the same window and failing the same way: an
    unreadable history is `None` and is said to have gone unanswered, never an
    empty list, which would state that nothing was deployed.

    Not published when it answers. The Investigator reads the same channel
    itself and its reading is already in the account; this is a second read,
    over the flag history's window rather than the Investigator's, held for the
    one mode whose action it decides.
    """
    if fetch_deployments is None:
        return None

    try:
        return fetch_deployments(
            service=state.alert.service,
            onset=_where_the_change_window_ends(state,
                                                readings_cover_the_incident=readings_cover_the_incident),
            replay=replay
        )
    except Exception as unanswered:
        _logger.warning("deployment history could not be read", exc_info=True,
                        extra={"service": state.alert.service})
        publish(
            RetrievalUnanswered(
                incident_id=state.incident_id,
                what_was_asked="what the platform recorded deploying",
                because=said_in_its_words(unanswered)
            ),
            publisher
        )

        return None


def _where_the_change_window_ends(state: IncidentState,
                                  *,
                                  readings_cover_the_incident: bool
                                  ) -> datetime | None:
    """The onset a change history's window ends with, or `None` for the present.

    The onset the alert stated, or nothing - which is what every alert that
    measured its own says, and what leaves the window ending where it always
    ended.

    Nothing, too, where no reading covers the incident's own minutes. A stated
    onset is ordinarily the minute the incident began; where the readings stop at
    it, it is the last one there was, and what ended them is the change - so the
    change lies at or after that minute and a window ending there holds none of
    it. Asking for the present is then the right question for the reason it is
    the wrong one for a weekly check: this incident is happening now, and the
    change is still in force.
    """
    return state.alert.stated_onset if readings_cover_the_incident else None


def _what_the_register_lists(state: IncidentState,
                             fetch_dependencies: FetchDependencies,
                             publisher: Publisher) -> list[ServiceDependency]:
    """What the register says the alerting service calls, or nothing at all.

    Asked about the service that was paged, because that is the service whose
    dependencies bound where a mitigation for this incident may be aimed.

    A register that cannot be read answers nothing rather than raising, as the
    flag provider does - but unlike the flag provider it answers with an empty
    list rather than with a third value, and the difference is what the two
    absences mean. "Nobody could say what changed" is a fact the walk reasons
    about differently from "nothing changed"; "nobody could say what this
    service calls" is not a fact the walk reasons about at all. It is simply an
    estate Argus cannot vouch for, and an estate it cannot vouch for is one it
    does not touch - which is exactly what an empty list already means here.

    A register that answered is unpublished for the same reason. What a service
    calls is a fact about how it is built rather than about this incident, and a
    line on the timeline saying the register was read would be a line every walk
    carries and nobody reads. What a reader needs to know is the one thing the
    register decided, and the gate says that where it happens: an action
    refused for being addressed outside what Argus may touch.

    One that did not answer is published, as the flag history's failure is,
    because the gate's refusal is then the register's silence and not the
    estate: unsaid, a reader finds a register that seems to have listed
    nothing, and looks for the cause in the wrong place.
    """
    try:
        return fetch_dependencies(state.alert.service)
    except Exception as unanswered:
        _logger.warning("service register could not be read", exc_info=True,
                        extra={"service": state.alert.service})
        publish(
            RetrievalUnanswered(
                incident_id=state.incident_id,
                what_was_asked="what the service register lists the service as calling",
                because=said_in_its_words(unanswered)
            ),
            publisher
        )

        return []


def _the_alarm_was_disproven(state: IncidentState,
                             disproof: Disproof,
                             publisher: Publisher) -> StateDelta:
    """The round that established there was nothing to investigate.

    Nothing is recorded as a hypothesis and no candidate is carried on. A
    candidate is an explanation of a fault, and what this round found is that
    there was no fault - so a row offering an explanation would be the record
    naming something for a reader to doubt instead of something to act on.

    The round is still counted. It happened, it read the metrics, and a count
    that skipped it would make the one thing this walk did invisible to anything
    totalling what Argus spent.
    """
    publish(
        AlarmDisproven(
            incident_id=state.incident_id,
            # The alert's own words for what it reported, rather than Argus's
            # summary of them. The claim that was ruled out has to be the claim
            # as the rule made it, or a reader cannot match the two.
            condition=state.alert.summary or state.alert.alert_name,
            signals_judged=disproof.signals_judged,
            earliest_minute=disproof.earliest_minute,
            latest_minute=disproof.latest_minute,
            minutes_judged=disproof.minutes_judged
        ),
        publisher
    )

    return StateDelta(
        ending=Disproven(disproof=disproof),
        rounds=state.history.rounds + 1,
        narration=Narration(
            # Read in two places and written for the harder one. The
            # timeline shows it beside the disproof event, which carries the
            # grounds; the channel announcement shows it as the whole reason
            # the incident ended, with nothing else beside it. So it says what
            # was found rather than naming the finding - in the words the
            # postmortem's head says the ending in.
            action=THE_CLAIM_WAS_NOT_IN_THE_WINDOW
        )
    )


def _what_the_investigation_did(hypothesis: Hypothesis) -> str:
    """What the timeline records the Investigator as having done (spec §11.2).

    Two different rounds reach this line, and the timeline is where a human
    finds out which. A named cause means a hypothesis was formed and the walk
    goes on to try it; no cause at all means the loop read everything it was
    allowed to and still had nothing - the next step there is more evidence,
    not a second opinion on the first.
    """
    return "hypothesis formed" if hypothesis.failure_mode is not None else "insufficient evidence"


def route_after_investigation(state: IncidentState) -> str:
    if state.status == IncidentStatus.MITIGATING:
        return MITIGATING_ROUTE

    # A round that named only what the walk had already tried, which spends the
    # list as running out of candidates does.
    if state.status == IncidentStatus.FIXING:
        return FIXING_ROUTE

    return ESCALATED_ROUTE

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
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime
from functools import partial

from core import said_in_its_words, to_iso
from core.models import IncidentStatus
from evidence_contract import ChangeEvent, FlagChange, ServiceDependency
from incident_events import (
    ASKING_THE_FLAG_PROVIDER,
    THE_CLAIM_WAS_NOT_IN_THE_WINDOW,
    Actor,
    AgentInvoked,
    AlarmDisproven,
    CandidatesReordered,
    FlagChangesRetrieved,
    Publisher,
    RecalledIncident,
    RetrievalUnanswered,
    SimilarIncidentsRecalled,
    publish,
)
from incident_memory import (
    RememberedIncident,
    demoting_what_was_refuted,
    what_it_looked_like,
)
from incident_record import IsStillWanted
from investigation_contract import Disproof, Findings, Hypothesis, MinutesSinceTheOnset
from mitigation_contract import Circumstances, WhatWouldBeTried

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
from orchestrator.walk.state import (
    Disproven,
    IncidentState,
    NothingWorthTrying,
    RoundEvidence,
    WhatWasLearnt,
)

logger = logging.getLogger(__name__)


@dataclass(frozen=True, kw_only=True)
class _ToTry:
    """Which candidate the walk is handed, and what the round says of choosing it.

    `index` is past the end where the list is spent, which is what says so: no
    candidate is under test, and nothing this round found is left to try. `ending`
    is set only where the round named nothing worth trying, and `hypothesis` is the
    round's best answer in both.
    """

    hypothesis: Hypothesis
    index: int
    narration: Narration
    ending: NothingWorthTrying | None = None


def investigator_node(
    state: IncidentState,
    record_hypothesis: RecordHypothesis,
    investigate: Investigate,
    recall_similar: RecallSimilar,
    fetch_flag_changes: FetchFlagChanges,
    fetch_dependencies: FetchDependencies,
    fetch_deployments: FetchDeployments,
    publisher: Publisher,
    still_wanted: IsStillWanted,
    leads_of: LeadsOf,
    record_weighing: RecordWeighing
) -> StateDelta:
    """Forms a hypothesis, records every candidate it considered, and reports
    whether any of them is worth acting on (spec §7.2, §10).

    It does not decide the incident's status. What it reports - the candidate
    list, the index of the one to try, and an ending where the round found
    nothing worth trying - is what the status is derived from, one place
    further out.

    `record_hypothesis` is the repository write. It is handed in, as every
    collaborator here is, so this node's logic can be unit tested without a live
    Target Service or database.

    `fetch_deployments` reads what was deployed to the service. One that could
    not be read is carried as `None` rather than as nothing deployed, and one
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
    who wrote it read the standing from."""
    publish(AgentInvoked(incident_id=state.incident_id, agent=Actor.INVESTIGATOR), publisher)

    findings = investigate(
        alert=state.alert,
        incident_id=state.incident_id,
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

    read = _what_the_round_reads(state, findings, fetch_flag_changes, fetch_deployments,
                                 fetch_dependencies, publisher)
    recalled = _what_memory_holds(state, findings.candidates[0], recall_similar, publisher)

    # What each deployment looked into changed, this round's beside every earlier
    # round's - the first answer about a revision standing, since one deploy
    # changed one thing. The onset stands from the first round that had one too.
    deployment_changes = {**findings.deployment_changes, **state.history.deployment_changes}
    onset = state.history.onset or findings.onset
    # Built from what this round read and not from the state, which still holds
    # the last round's until this step returns.
    circumstances = the_circumstances(
        state.alert, read.flag_changes, read.deployments, read.placement,
        deployment_changes=deployment_changes, onset=onset,
        minutes_since_the_onset=read.minutes_since_the_onset
    )

    in_order = _the_candidates_in_order(state, findings, circumstances, recalled, publisher)
    to_try = _the_one_to_try(in_order, state.history)

    # Every candidate, not only the one about to be tried. The incident's
    # record should say what was considered as well as what was acted on - a
    # runner-up that never reached the table is a finding a human picking the
    # incident up cannot see Argus ever having had.
    candidates = [entry.candidate for entry in in_order]
    for candidate in candidates:
        record_hypothesis(candidate)

    return StateDelta(
        hypothesis=to_try.hypothesis,
        candidates=candidates,
        candidate_index=to_try.index,
        # What this round read, `None` included: a history or a placement it
        # could not read reaches the nodes after this one as unread, and clears
        # what the last round read rather than leaving it standing.
        flag_changes=read.flag_changes,
        deployments=read.deployments,
        placement=read.placement,
        dependencies=read.dependencies,
        minutes_since_the_onset=read.minutes_since_the_onset,
        deployment_changes=deployment_changes,
        # Everything read across this incident, not only this round's, so a
        # third round is told about the first as well as the second.
        already_read=[*state.history.already_read, *findings.already_read],
        onset=onset,
        rounds=state.history.rounds + 1,
        # What this round was told had been tried, so the walk can tell whether
        # anything was refuted after it.
        attempts_handed=len(state.history.attempts),
        candidates_formed=state.history.candidates_formed + len(candidates),
        ending=to_try.ending,
        narration=to_try.narration
    )


def _what_the_round_reads(state: IncidentState,
                          findings: Findings,
                          fetch_flag_changes: FetchFlagChanges,
                          fetch_deployments: FetchDeployments,
                          fetch_dependencies: FetchDependencies,
                          publisher: Publisher) -> RoundEvidence:
    """What this round has to reason from beside what the investigation concluded:
    both change histories and the register, with what `findings` recorded of the
    pods and of the window.

    Read here, once, and carried to everything that needs it. What memory
    compares is not a candidate but the action that answers it, and that question
    cannot be asked before the histories are in hand. The two are read over one
    window because a mode that names the damage rather than the change is answered
    by undoing whichever of them sits at the onset.

    Nothing in this round uses the register. The gate does, two steps away, and
    its answer must not depend on a document store being up at the instant it asks.
    """
    return RoundEvidence(
        flag_changes=_what_the_provider_recorded(
            state, minutes_since_the_onset=findings.minutes_since_the_onset,
            fetch_flag_changes=fetch_flag_changes, publisher=publisher
        ),
        deployments=_what_the_platform_recorded(
            state, minutes_since_the_onset=findings.minutes_since_the_onset,
            fetch_deployments=fetch_deployments, publisher=publisher
        ),
        dependencies=_what_the_register_lists(state, fetch_dependencies, publisher),
        placement=findings.placement,
        minutes_since_the_onset=findings.minutes_since_the_onset
    )


def _what_the_provider_recorded(state: IncidentState,
                                *,
                                minutes_since_the_onset: MinutesSinceTheOnset,
                                fetch_flag_changes: FetchFlagChanges,
                                publisher: Publisher) -> list[FlagChange] | None:
    """What the flag provider says changed, or `None` where it would not say.

    A provider that cannot be read answers nothing rather than raising, since
    neither "I could not find out what changed" nor "nothing changed" is a reason
    to fail the graph. They are not the same fact, which is why the failure is
    `None` and not an empty list: a candidate that needs the history is left to a
    person on the one and answered from it on the other.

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
    history = _asked(
        lambda: fetch_flag_changes(
            service=state.alert.service,
            onset=_where_the_change_window_ends(
                state, minutes_since_the_onset=minutes_since_the_onset
            )
        ),
        state=state, publisher=publisher, unread="flag history could not be read",
        what_was_asked=ASKING_THE_FLAG_PROVIDER
    )

    if history is None:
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
                                minutes_since_the_onset: MinutesSinceTheOnset,
                                fetch_deployments: FetchDeployments,
                                publisher: Publisher) -> list[ChangeEvent] | None:
    """What the platform says was deployed to the alerting service, or `None`
    where it would not say.

    The flag history's twin, over the same window and failing the same way: an
    unreadable history is `None` and is said to have gone unanswered, never an
    empty list, which would state that nothing was deployed.

    Not published when it answers. The Investigator reads the same channel
    itself and its reading is already in the account; this is a second read,
    over the flag history's window rather than the Investigator's, held for the
    one mode whose action it decides.
    """
    return _asked(
        lambda: fetch_deployments(
            service=state.alert.service,
            onset=_where_the_change_window_ends(
                state, minutes_since_the_onset=minutes_since_the_onset
            )
        ),
        state=state, publisher=publisher, unread="deployment history could not be read",
        what_was_asked="what the platform recorded deploying"
    )


def _asked[T](read: Callable[[], T],
              *,
              state: IncidentState,
              publisher: Publisher,
              unread: str,
              what_was_asked: str) -> T | None:
    """What `read` answers, or `None` where it could not be read: said in the log as
    `unread`, and in the incident's account as `what_was_asked` having gone unanswered.

    Any failure at all. Each of these is asked over the tier boundary, and
    none is a reason to fail the graph.
    """
    try:
        return read()
    except Exception as unanswered:
        logger.warning(unread, exc_info=True, extra={"service": state.alert.service})
        # No minute, because there is none to name: this is what the round asked
        # about rather than a minute being judged, and a field filled in to look
        # complete would put a moment on the page that nothing measured.
        publish(
            RetrievalUnanswered(
                incident_id=state.incident_id,
                what_was_asked=what_was_asked,
                because=said_in_its_words(unanswered)
            ),
            publisher
        )

        return None


def _where_the_change_window_ends(state: IncidentState,
                                  *,
                                  minutes_since_the_onset: MinutesSinceTheOnset
                                  ) -> datetime | None:
    """The onset a change history's window ends with, or `None` for the present.

    The onset the alert stated, or nothing - which is what every alert that
    measured its own says, and what leaves the window ending where it always
    ended.

    Nothing, too, where the service published none of the incident's own minutes. A
    stated onset is ordinarily the minute the incident began; where the
    readings stop at it, it is the last one there was, and what ended them is
    the change - so the change lies at or after that minute and a window ending
    there holds none of it. Asking for the present is then the right question
    for the reason it is the wrong one for a weekly check: this incident is
    happening now, and the change is still in force. Metrics nobody could read
    are not that: the alert's onset stands.
    """
    if minutes_since_the_onset is MinutesSinceTheOnset.NONE_PUBLISHED:
        return None

    return state.alert.stated_onset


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
    listed = _asked(
        lambda: fetch_dependencies(state.alert.service),
        state=state, publisher=publisher, unread="service register could not be read",
        what_was_asked="what the service register lists the service as calling"
    )

    return [] if listed is None else listed


def _what_memory_holds(state: IncidentState,
                       best_answer: Hypothesis,
                       recall_similar: RecallSimilar,
                       publisher: Publisher) -> list[RememberedIncident]:
    """The earlier incidents on this service that looked like this one, most alike
    first, or none.

    Searched once per round rather than once per candidate, and described by the
    alert's own words with `best_answer`: what this incident looks like as far as
    anyone knows yet.

    Said whether or not anything is done with it. A reordering needs a candidate
    to move something behind, and how many a round offers is the model's to decide
    - so a timeline carrying only the reordering is silent about memory on the
    walks where memory was read and did find something.
    """
    recalled = recall_similar(what_it_looked_like(state.alert, best_answer), state.alert.service)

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

    return recalled


def _the_candidates_in_order(state: IncidentState,
                             findings: Findings,
                             circumstances: Circumstances,
                             recalled: Sequence[RememberedIncident],
                             publisher: Publisher) -> list[WhatWouldBeTried]:
    """This round's candidates in the order to try them, each beside the action that
    answers it: the model's order, with what memory saw refuted moved back, which is
    said where it moved anything.

    The action is what is matched and not the candidate's own prose, which is why
    `circumstances` has to be in hand first.
    """
    reordered = demoting_what_was_refuted(
        what_each_would_do(
            findings.candidates,
            circumstances,
            # The two facts the gate will read confirmability off, the second as
            # this round found it.
            dated_by_the_alert=state.alert.stated_onset is not None,
            minutes_since_the_onset=findings.minutes_since_the_onset
        ),
        recalled
    )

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

    return reordered.candidates


def _the_one_to_try(in_order: Sequence[WhatWouldBeTried], history: WhatWasLearnt) -> _ToTry:
    """The best answer this round has that the walk has not already disproved, or
    what the round says where it has none.

    A later round is free to reach the conclusion that was just refuted, and acting
    on it again would take the same action over and over until the round budget ran
    out.

    A named cause is enough, however sure the model is of it. A mitigation taken
    alone, confirmed against the service and put back when it does not help costs
    two minutes, and an ambiguous incident is the case the walk exists for.

    With nothing to try, a round that named no cause and one whose every cause was
    tried before, or needs a platform that is down, are told apart here. The first
    goes to a person. The second has spent the list, and goes where the walk sends
    one out of candidates, to a fix, in the walk's own words for it.
    """
    next_up = the_next_worth_trying(in_order, history.attempts, start=0,
                                    unreachable_platforms=history.unreachable_platforms)
    if next_up is not None:
        index, hypothesis = next_up

        return _ToTry(hypothesis=hypothesis, index=index,
                      narration=Narration(action=_what_the_investigation_did(hypothesis)))

    best_answer = in_order[0].candidate
    # Asked with nothing tried and no platform down, because the question is what
    # the round named and not what is left of it.
    if the_next_worth_trying(in_order, [], start=0, unreachable_platforms=()) is None:
        return _ToTry(hypothesis=best_answer, index=0, ending=NothingWorthTrying(),
                      narration=Narration(action=_what_the_investigation_did(best_answer)))

    return _ToTry(hypothesis=best_answer, index=len(in_order),
                  narration=nothing_left_to_try(history.attempts))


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
            earliest_minute=to_iso(disproof.earliest_minute),
            latest_minute=to_iso(disproof.latest_minute),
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

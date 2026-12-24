"""Turning an incident's record back into one incident (spec §7.6).

The writer holds no connection and reads no rows. What it writes from is the
incident as its record holds it, read whole through a port of its own
(`history.IncidentHistory`), and what each part of it means to a write-up is
worked out here: which lines the timeline tells, which onset stands, what an
action came to. Every part arrives read once and at one moment, so no part of
the evidence is a later incident than another.

Nothing here decides anything. Every line comes from something recorded while
it was happening, rendered for a reader - which is the point, because what
happened was settled then, and a postmortem re-deriving it from conclusions
would be describing a different incident.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping
from datetime import datetime
from typing import Final, NamedTuple, assert_never, get_args

from conversation_contract import Meaning
from core import parse_iso
from core.models import Alert, IncidentStatus, RecordedReference, Reference
from evidence_contract import (
    ChangeEvent,
    ChangeIdentity,
    ServiceDependency,
    as_a_change,
    the_identity_of_change,
)
from fix_contract import FixOutcome, OpenedPullRequest
from incident_events import (
    ASKING_THE_FLAG_PROVIDER,
    ActionRecommended,
    ActionRefused,
    ActionTaken,
    AgentInvoked,
    AnchoredOnTheAlarm,
    ChangesRetrieved,
    DeploymentChangesRead,
    FixAttempted,
    FlagChangesRetrieved,
    IncidentEvent,
    IncidentRemembered,
    LeadWeighed,
    LogsRetrieved,
    MessageUnderstood,
    OnsetDetected,
    PersonWrote,
    QuestionAnswered,
    RecoveryChecked,
    RememberingFailed,
    ResolutionOffered,
    RetrievalRequested,
    RetrievalUnanswered,
    SimilarIncidentsRecalled,
    StatusChanged,
    WithdrawalOffered,
    the_escalations,
    when_it_was_taken,
)
from investigation_contract import ChannelReading, Hypothesis, RetrievalChannel
from mitigation_contract import (
    AcceleratorPinUndo,
    ActionIdentity,
    ActionProgress,
    ActionType,
    AutoscalerUndo,
    DeploymentRollbackUndo,
    FlagUndo,
    ReplicaUndo,
    TakenAction,
    UndoDescriptor,
    Undone,
    Verdict,
    the_identity_recorded,
)
from narration import (
    NarrationLine,
    build_narration,
    each_wait_told_once,
    said_as_meant,
    said_in_full,
    what_the_action_does,
    what_to_do,
    what_was_done,
    what_was_not_done,
    whether_it_can_be_put_back,
)
from postmortem_contract import (
    FirstTold,
    ForCandidate,
    IncidentSnapshot,
    TimelineEntry,
)

from postmortem_writing.evidence import (
    ActionRecord,
    CandidateRecord,
    DeploymentChangesRecord,
    IncidentEvidence,
    RefusalRecord,
    ResolutionRecord,
)

# The kind a line telling an announcement carries: the event's own, read off
# its type rather than spelled a second time.
_ACTION_TAKEN: Final[str] = ActionTaken.model_fields["kind"].default
# And the kind a line telling Argus refusing to act carries, at the gate or at
# the claim.
_ACTION_REFUSED: Final[str] = ActionRefused.model_fields["kind"].default
# The kinds of a line telling a person's message and an incident's move.
_PERSON_WROTE: Final[str] = PersonWrote.model_fields["kind"].default
_STATUS_CHANGED: Final[str] = StatusChanged.model_fields["kind"].default
# And the kind a line saying an agent was called in carries.
_AGENT_INVOKED: Final[str] = AgentInvoked.model_fields["kind"].default
# The moves as the narration sets them apart: a move to act, and a person's
# report that the incident is over.
_TO_ACT: Final = str(IncidentStatus.MITIGATING).upper()
_RESOLVED: Final = str(IncidentStatus.RESOLVED).upper()
# What a person can mean that bears on the incident whatever else came of it:
# it ends, or they take it over.
_AN_ENDING: Final = (Meaning.RESOLVE, Meaning.WITHDRAW)
# What an undo says where nothing of Argus's stands after it: put back, changed
# since, or not there when Argus asked after it.
_NOTHING_OF_ARGUS_S_STANDS: Final = (Undone.RESTORED, Undone.LEFT_AS_FOUND,
                                     Undone.NO_UNDO_WAS_OWED)


def gather_evidence(incident_id: str,
                    snapshot: IncidentSnapshot | None) -> IncidentEvidence:
    """Everything one incident left behind, in the order it left it.

    Refuses an incident that has not ended. A postmortem is written once, when
    the incident is over, and a duration measured to "now" instead would be a
    different number every time anyone asked for one.
    """
    if snapshot is None:
        raise ValueError(f"no incident [{incident_id}] to write a postmortem for")

    if snapshot.ended_at is None:
        raise ValueError(
            f"incident [{incident_id}] has not ended, and an incident still being "
            f"worked has no duration to report"
        )

    # Every part read once, because each is made into several things - the
    # candidates and the lines saying which of them each formed, the timeline
    # and where in it each action's line sits - and two reads could disagree.
    considered = snapshot.candidates
    actions = [_as_it_was_found(taken_action) for taken_action in snapshot.actions]
    account = snapshot.account
    told = _the_account_told(account)
    reading = _the_reading_that_stands(account)
    changed = _what_changed(account)

    return IncidentEvidence(
        incident_id=incident_id,
        service=snapshot.alert.service,
        started_at=snapshot.created_at,
        ended_at=snapshot.ended_at,
        # As its sender dated it, where it did.
        alerted_at=snapshot.alert.started_at or snapshot.created_at,
        onset_at=_when_it_actually_began(account),
        # `None` where it said nothing, as almost every alert does.
        onset_stated_by_the_alert=snapshot.alert.stated_onset,
        anchored_at=_where_it_looked_from(account),
        recorded_recovery_at=_when_it_came_back(account),
        resolution=_the_resolution(account, told),
        people_wrote=any(line.kind == _PERSON_WROTE for line in told),
        first_told=_when_people_were_first_told(snapshot.chat_thread),
        watched_and_never_recovered=_it_was_watched_and_never_came_back(account),
        escalated=_it_was_handed_to_a_person(account),
        # Off the row rather than the account: the status is how the incident
        # ended, and disproven is an ending nothing moves an incident on from.
        disproven=snapshot.status is IncidentStatus.DISPROVEN,
        rule=snapshot.alert.rule,
        alert_title=_what_was_alerted(snapshot.alert),
        alert_finding=snapshot.alert.summary,
        timeline=_what_happened(told, [hypothesis.id for hypothesis in considered]),
        candidates=_what_was_considered(
            considered,
            {taken.hypothesis_id: taken
             for taken in actions
             if taken.hypothesis_id is not None}),
        actions=_what_was_done(actions, account, told,
                               [hypothesis.id for hypothesis in considered]),
        log_lines=_what_was_read(account),
        log_reading_ended=_how_far_the_logs_were_read(account),
        logs_narrowed_to=_what_the_logs_were_narrowed_to(account),
        changes=changed.every,
        changes_the_walk_alone_read=changed.by_the_walk_alone,
        change_reading_ended=_how_far_the_changes_were_read(account),
        deployment_changes=_what_each_deployment_changed(account),
        pull_request=_what_was_proposed(account),
        fix_explanation=reading.explanation if reading is not None else None,
        fix_branch_read=reading.branch_read if reading is not None else None,
        fix_holds_what_ran=reading.holds_what_ran if reading is not None else None,
        fix_needs_code_outside=(reading is not None
                                and reading.outcome is FixOutcome.NOT_OPENED),
        fix_unproposed=reading is not None and reading.unproposed,
        fix_branch_written=reading.branch_written if reading is not None else None,
        files_as_they_ran=reading.as_it_ran if reading is not None else [],
        uses_outside=reading.uses_outside if reading is not None else [],
        recommended_action=_what_is_still_owed(account),
        whose_service_failed=_whose_service_failed(account),
        refusals=_what_was_refused(account, told),
        # Off the record rather than the account: the account says a lead was
        # weighed, and the record is where its words and standing are kept
        # together - the latest standing, which is the one the walk acted on.
        leads=snapshot.leads,
        deploys_reading=_how_the_investigation_read(account, RetrievalChannel.CHANGES,
                                                    ChangesRetrieved),
        flags_reading=_how_the_flags_were_read(account),
        logs_reading=_how_the_investigation_read(account, RetrievalChannel.LOGS,
                                                 LogsRetrieved)
    )


def _when_people_were_first_told(thread: RecordedReference | None) -> FirstTold | None:
    """When the chat platform accepted Argus's first post about the incident,
    and which platform it was - `None` where none was accepted.

    Off the incident's first thread rather than the account: the thread is
    written down once the platform accepted the line that opened it, and is the
    only record a line was said - the account records only a line that never
    will be (`CommunicationFailed`).
    """
    if thread is None:
        return None

    return FirstTold(platform=thread.reference.source, at=thread.recorded_at)


def _what_was_refused(account: list[IncidentEvent],
                      told: list[NarrationLine]) -> list[RefusalRecord]:
    """Each refusal to act, by its line and with which refusal it was.

    By the line, as an action is found: the document says a refusal as the
    timeline does, and `told` is that timeline. By order, as a placement is
    found (`_what_happened`): each refusal published is told as a line of its
    own, in the order published.
    """
    refused = [event.refusal for event in account if isinstance(event, ActionRefused)]
    lines = [position for position, line in enumerate(told) if line.kind == _ACTION_REFUSED]

    return [RefusalRecord(line=line, refusal=refusal)
            for line, refusal in zip(lines, refused, strict=True)]


def _whose_service_failed(account: list[IncidentEvent]) -> ServiceDependency | None:
    """The register's entry for the service another company runs that a
    refusal said the failure was in - the last such, for the reason the last
    recommendation is the one still owed - or `None` where no refusal named one.
    """
    named = [event.dependency for event in account
             if isinstance(event, ActionRefused) and event.dependency is not None]

    return named[-1] if named else None


def _what_is_still_owed(account: list[IncidentEvent]) -> str | None:
    """The action Argus named and declined to take, said as an instruction.

    Off the account rather than off the walk's state, as everything else here
    is: what the document describes is what was recorded, and a postmortem that
    read anything from somewhere the timeline cannot show would describe an
    incident nobody can check it against.

    Said through the narration's own renderer rather than assembled here. The
    dashboard, the Slack message and this document all say what Argus would
    have done, and three verbs for one action is three things a reader has to
    recognise as the same. Told rather than named, because here it becomes an
    action item.

    The last one, for the reason the proposal above takes the last: the walk can
    reach the gate more than once, and what is owed is whatever stands at the
    end rather than whatever was refused first.
    """
    recommended = [
        what_to_do(event.action_type, event.subject or "")
        for event in account
        if isinstance(event, ActionRecommended)
    ]

    return recommended[-1] if recommended else None


def _what_was_proposed(account: list[IncidentEvent]) -> OpenedPullRequest | None:
    """The fix Code-Fix opened, as it published it.

    Off the event's own field rather than off the event's presence: the step
    publishes whether or not it proposed anything, and "Argus read the code and
    found nothing to change" is a finding rather than a missing proposal (§10).
    An incident with a `FixAttempted` and no pull request has to come back with
    none, or the document offers a reader a link to nowhere.

    The last one, for the same reason the walk loops at all: an incident that
    went back to investigate can reach the code twice, and what a reader wants
    is the proposal that stands rather than the one that was superseded.
    """
    proposed = [event.pull_request
                for event in account
                if isinstance(event, FixAttempted) and event.pull_request]

    return proposed[-1] if proposed else None


def _the_reading_that_stands(account: list[IncidentEvent]) -> FixAttempted | None:
    """The attempt whose account of the code stands - the last that said
    anything of it - or `None` where none did.

    The last, for the reason the proposal is: an incident that went back to
    investigate can reach the code twice, and what stands is what was said of
    it last. One attempt for what was said and for the branch it was said of,
    because the branch is a fact about that reading and an earlier attempt's
    would describe a reading the document no longer shows.
    """
    said = [event for event in account
            if isinstance(event, FixAttempted) and event.explanation]

    return said[-1] if said else None


def _when_it_actually_began(account: list[IncidentEvent]) -> datetime | None:
    """The onset the Investigator measured, as it published it.

    Read from the account rather than re-derived: the onset was found by
    walking the metrics for a departure from baseline while the incident was
    live, and a postmortem measuring it again from a wider window would date
    the same incident differently from the page that showed it.

    `None` where no onset was ever published - an incident that never reached
    an investigation, or one whose metrics could not be read. The document
    then falls back to the alert's own time, which is late but real.
    """
    onsets = [event.onset
              for event in account
              if isinstance(event, OnsetDetected)]

    return parse_iso(onsets[0]) if onsets else None


def _where_it_looked_from(account: list[IncidentEvent]) -> datetime | None:
    """The alarm's minute the Investigator anchored on where nothing dated the
    incident, as it published it - the first, for the reason the onset above
    is the first: a walk is anchored once.

    `None` where an onset anchored it, or nothing did - an incident whose alert
    never said when it fired, or one that never reached an investigation.
    """
    anchors = [event.minute
               for event in account
               if isinstance(event, AnchoredOnTheAlarm)]

    return parse_iso(anchors[0]) if anchors else None


def _when_it_came_back(account: list[IncidentEvent]) -> datetime | None:
    """The minute Mitigation recorded the recovery at, as it published it.

    The onset's counterpart, and read the same way for the same reason: the
    minute was measured while the incident was live, on the window the
    verification wait was polling, and the document reads a window bounded by
    the incident's close. One rule evaluated over two different spans of minutes
    can disagree about which minute a service came back at, and then the page and
    the write-up date the same incident differently - which is the whole of why
    neither end of an incident is re-derived here.

    The **last** one, where the onset above takes the first, and the two are not
    inconsistent. An incident has one beginning: a second `OnsetDetected` is a
    re-read of it, and the first is the measurement. An incident can have more
    than one ending offered to it, because a walk that was refuted goes back and
    mitigates again - so what stands is the confirmation the incident actually
    ended on, which is the last.

    Never a person's report, which is carried apart
    (`_when_a_person_said_it_was_over`): the document searches the series from
    this minute for where the service was back to normal, and a report is not
    a minute to search from.

    `None` where no look carried one, which is three ordinary cases rather than
    a failure: an incident that escalated, one nobody mitigated, and a
    confirmation reached on a window with nothing in it to date.
    """
    recoveries = [event.recovered_minute
                  for event in account
                  if isinstance(event, RecoveryChecked)
                  and event.recovered_minute is not None]

    return parse_iso(recoveries[-1]) if recoveries else None


def _the_resolution(account: list[IncidentEvent],
                    told: list[NarrationLine]) -> ResolutionRecord | None:
    """A person reporting the incident resolved - when, who, and where in
    `told` the line saying so sits - or `None` where nobody did.

    Their report is the fact (spec §16), and the document ends the incident at
    it as said - searching the series for a level falling would be Argus
    corroborating a claim it does not test. Which of this and a recovery Argus
    recorded ends the incident is the document's to say, so both are carried.

    The last, as the line is, though an incident is resolved at most once: the
    row refuses a second, so there is one to find or none.
    """
    reports = [(event.at, event.reported) for event in account
               if isinstance(event, StatusChanged)
               and event.to_status is IncidentStatus.RESOLVED
               and event.reported is not None]
    if not reports:
        return None

    lines = [position for position, line in enumerate(told)
             if line.kind == _STATUS_CHANGED and line.outside_the_walk
             and line.emphasis == _RESOLVED]
    at, reported = reports[-1]

    return ResolutionRecord(at=at, by=reported.by, line=lines[-1] if lines else None)


def _it_was_handed_to_a_person(account: list[IncidentEvent]) -> bool:
    """Whether Argus ran out of moves and handed the incident over - its own
    move to escalated, off the account like every other ending here. A
    person's report never escalates; it withdraws or resolves."""
    return bool(the_escalations(account))


def _it_was_watched_and_never_came_back(account: list[IncidentEvent]) -> bool:
    """Whether Mitigation looked for the recovery and never once saw it.

    The negative of the minute above, and read off the account for the same
    reason: the party that was watching at the time answered, and the document
    asking again of its own window would be one rule over different minutes. On
    a service that flaps, that is a lull read as a recovery in one run and not
    in the next.

    Any look that saw the service back makes this false, dated or not - a
    confirmation with nothing to date it by is a recovery the document dates
    from the series. So does no look at all: an incident that escalated before
    it acted, or one nobody mitigated, was never watched, and the series is the
    only answer there is.
    """
    looks = [event.recovered
             for event in account
             if isinstance(event, RecoveryChecked)]

    return bool(looks) and not any(looks)


def _what_was_alerted(alert: Alert) -> str:
    """The alert in a line, for the postmortem's prompt.

    Two fields by name, and the naming is the safeguard rather than the
    brevity. An `Alert` holds `stale_entry_keys` as well - the addresses of
    the cache entries a reconciliation found stale. Those are an address
    rather than a description: the model is told how many entries disagree
    and by how much, which is what it reasons about, and never where they
    live. A line here that rendered more of the alert would put hundreds of
    keys into a prompt without anything complaining, which is why the two are
    picked out by hand and not the ones left over from a loop.
    """
    return f"{alert.alert_name} on {alert.service}"


def _what_happened(told: list[NarrationLine], considered: list[str]) -> list[TimelineEntry]:
    """The narration, as the page shows it: who did what, in order.

    The page's own renderer rather than a second one written here. The
    postmortem and the dashboard tell the same story, and two builders of it
    are two stories - the one a reader was shown while the incident ran, and a
    different one in the document written about it afterwards.

    Each line's moment, speaker and sentence, and nothing of how the page sets
    a word apart: that structure belongs to a page, and the sentence is the
    part that carries the account. Said in full, so what the page shows beside
    a sentence - the move, the candidates - is in the sentence here.

    A line that formed candidates also says where they sit in `considered`,
    the hypotheses in the order the document lists them. By id rather than by
    counting: that list holds every round's candidates, and a line forms only
    its own round's. And a line acting for a candidate says where that one sits,
    and in what words the line names it, so the document can say it by its
    label; a line about another incident names it, so the document can lead
    there. A line saying an agent was called in says so, by its kind, so the
    document's page can leave it out without matching on its words. And every
    line carries its kind, what a request asked for, and what a read ruled
    out, so the document can say a rule-out resting on reads in the record's
    own words - and what a refuted action's undo did, so the document can
    credit the put-back without the verdict beside it.
    """
    return [
        TimelineEntry(at=line.at,
                      who=line.who,
                      text=said_in_full(line),
                      candidates=[considered.index(candidate.hypothesis_id)
                                  for candidate in line.candidates
                                  if candidate.hypothesis_id in considered],
                      for_candidate=_the_candidate_it_acted_for(line, considered),
                      names_incident=line.names_incident or None,
                      outside_the_walk=line.outside_the_walk,
                      an_agent_called_in=line.kind == _AGENT_INVOKED,
                      kind=line.kind,
                      channel=line.channel,
                      rules_out=line.rules_out,
                      may_rule_out=line.may_rule_out,
                      put_back=line.put_back)
        for line in told
    ]


def _the_candidate_it_acted_for(line: NarrationLine,
                                considered: list[str]) -> ForCandidate | None:
    """Where the candidate a line acted for sits in `considered`, and the
    words the line names it in - `None` where it names none the record holds."""
    named = line.names_candidate
    if named is None or named.hypothesis_id not in considered:
        return None

    return ForCandidate(place=considered.index(named.hypothesis_id), said_as=named.said_as)


def _the_account_told(account: list[IncidentEvent]) -> list[NarrationLine]:
    """The incident's account in lines, as the document numbers them.

    Two things the page does not need and a document citing lines by number
    does: each wait told once, by the look that settled it, and every line
    saying whether it is the walk's own. Both are timing - how many looks a
    wait took, and where a person's message fell - and a document numbering
    by either would number one walk differently on every telling.

    And one line the page shows and the document leaves out: what was filed
    for the next incident, or that nothing could be. That is Argus keeping its
    books for an incident that has not happened yet, and says nothing about
    this one.

    A read of what a deployment changed stays a line, though the document gives
    what was read a row of its own (`_what_each_deployment_changed`). The row
    says what changed; only the line says when it was read, among the steps the
    investigation took - and left out, the timeline skipped the one it turned on.

    What people wrote is kept only where it bore on the incident
    (`_what_bore_on_it`), and said as what it meant (`said_as_meant`). And a
    move to act that no act followed is left out: a person ended the incident
    first, and a timeline holding the move after their report reads as Argus
    pressing on regardless of it - where the walk held off from the moment the
    move was written.
    """
    about_this_incident: list[IncidentEvent] = [
        event for event in account
        if not isinstance(event, IncidentRemembered | RememberingFailed)
    ]
    kept = _what_bore_on_it(about_this_incident)
    told = _without_a_move_nothing_came_of(each_wait_told_once(build_narration(kept)))

    return _each_message_as_meant(told, kept, about_this_incident)


def _what_bore_on_it(account: list[IncidentEvent]) -> list[IncidentEvent]:
    """The account less what people wrote that bore on nothing, and less the
    offers back to them.

    A message bore on the incident where it ended it or handed it over - a
    resolution or a withdrawal - or where the investigation weighed it as a
    lead, whatever it found: a lead ruled out is as much of the story as one
    that turned it. A question, a thank-you or anything never weighed did not,
    and goes with what was made of it and any answer to it.

    The offer is how a report is confirmed, and says nothing the report and the
    move it made do not.
    """
    understood = [event for event in account if isinstance(event, MessageUnderstood)]
    weighed = [event.message for event in account if isinstance(event, LeadWeighed)]
    bore = [*(event.message for event in understood if event.meaning in _AN_ENDING), *weighed]

    return [event for event in account
            if not isinstance(event, ResolutionOffered | WithdrawalOffered)
            and not (isinstance(event, PersonWrote | MessageUnderstood | QuestionAnswered)
                     and event.message not in bore)]


def _without_a_move_nothing_came_of(told: list[NarrationLine]) -> list[NarrationLine]:
    """`told` less a move to act after which the walk did nothing."""
    return [line for position, line in enumerate(told)
            if not (line.kind == _STATUS_CHANGED and not line.outside_the_walk
                    and line.emphasis == _TO_ACT
                    and all(later.outside_the_walk for later in told[position + 1:]))]


def _each_message_as_meant(told: list[NarrationLine],
                           kept: list[IncidentEvent],
                           account: list[IncidentEvent]) -> list[NarrationLine]:
    """`told` with each person's message said as what it was understood to
    mean, by the name it was offered back to them under - read off `account`,
    since the offer itself is not among what was `kept`.

    By order, as an action's line is found: each message kept is told as a line
    of its own, in the order published.
    """
    written = iter([event.message for event in kept if isinstance(event, PersonWrote)])

    return [_a_message_as_meant(line, next(written), account)
            if line.kind == _PERSON_WROTE else line
            for line in told]


def _a_message_as_meant(line: NarrationLine,
                        message: Reference,
                        account: list[IncidentEvent]) -> NarrationLine:
    """One message's line said as what it was understood to mean, or as it was
    written where nothing understood it."""
    meaning = next((event.meaning for event in account
                    if isinstance(event, MessageUnderstood) and event.message == message), None)
    name = next((event.person_name for event in account
                 if isinstance(event, ResolutionOffered | WithdrawalOffered)
                 and event.message == message), None)

    return line if meaning is None else said_as_meant(line, meaning, name)


def _what_was_considered(considered: list[Hypothesis],
                         actions: Mapping[str, TakenAction]) -> list[CandidateRecord]:
    """Every candidate formed, tried or not - and how far Argus's action on
    each got, `actions` being the action rows by the candidate they name: a row
    is also written for an attempt that ended before the action itself was
    done, and for one nobody can say the end of.

    The untried ones are half of what a walk has to say: an investigation that
    was confident and right and one that ran out of options are told apart by
    what was left on the list. An action is what tells a test a person's ending
    stopped from one never started: neither measured anything.
    """
    return [_a_candidate(hypothesis, actions.get(hypothesis.id)) for hypothesis in considered]


def _a_candidate(hypothesis: Hypothesis, action: TakenAction | None) -> CandidateRecord:
    """One candidate as recorded, with how far its action got - where it had one."""
    return CandidateRecord(summary=hypothesis.summary,
                           failure_mode=hypothesis.failure_mode,
                           confidence=hypothesis.confidence,
                           subject=hypothesis.subject,
                           from_state=hypothesis.from_state,
                           to_state=hypothesis.to_state,
                           tested=hypothesis.tested,
                           result=hypothesis.result,
                           progress=action.progress if action is not None else None,
                           verdict_recorded=action is not None and action.outcome is not None,
                           faulting_service=hypothesis.faulting_service)


def _what_was_done(actions: list[TakenAction],
                   account: list[IncidentEvent],
                   told: list[NarrationLine],
                   considered: list[str]) -> list[ActionRecord]:
    """Every action, with what it came to and whether it still stands.

    Whether it still stands because a person who resolved the incident left
    every change in place, so a flag Argus turned off is off when this is
    written - and a responder reading the document has to know there is a
    change of Argus's standing in production.

    Dated by the account's line saying the change was made, not by the row:
    the row is a claim written before anything happens, and dated by it the
    action comes before the agent was even called in to take it. Said in the
    account's words for the same reason: the line is the action as a reader
    met it, where the row holds only its tag. An attempt that ended before its
    write has no such line, and is dated by its verdict saying so
    (`when_it_was_taken`). The row stands only where the account holds neither.

    And what it is dated from, which the row does say: its claim, written after
    the plan's read and before the write - the latest moment known to come
    before the write was sent, on the walk's own clock, as the walk dated it.

    And where that line sits in `told`, the timeline the document numbers, so
    the document can mark the line rather than say the action again beside it.
    `told` is `account` told, so the two cannot disagree about how many
    announcements there were. Where an account holds more than one of an
    action, all three are read off the last.

    And which candidate it was for, by its place in `considered`, the
    candidates' ids in the order the document lists them - the place their
    labels count.

    And what the same action came to on each earlier incident this one
    recalled, off what the recall carried (`_what_each_was_before`).
    """
    announced = [event for event in account if isinstance(event, ActionTaken)]
    said = {event.hypothesis_id: event for event in announced if event.hypothesis_id is not None}
    where = _where_each_is_said(announced, told)
    before = _what_each_was_before(account)

    return [
        ActionRecord(taken_at=when_it_was_taken(taken_action, account),
                     acted_from=taken_action.taken_at,
                     action=_what_it_did(taken_action, said),
                     has_a_way_back=_whether_it_left_a_way_back(taken_action),
                     verdict=taken_action.outcome,
                     standing=what_became_of(taken_action),
                     paused_sync_of=_whose_sync_it_left_stopped(taken_action),
                     may_have_paused_sync_of=_whose_sync_it_may_have_left_stopped(taken_action),
                     line=where.get(taken_action.hypothesis_id or ""),
                     progress=taken_action.progress,
                     left_behind_known=_whether_what_it_left_is_known(taken_action),
                     candidate=(considered.index(taken_action.hypothesis_id) + 1
                                if taken_action.hypothesis_id in considered else None),
                     tried_before=_what_it_was_before(taken_action, before),
                     put_back=_whether_it_was_put_back(taken_action))
        for taken_action in actions
    ]


def _what_each_was_before(account: list[IncidentEvent]) -> dict[ActionIdentity, list[Verdict]]:
    """Each action an earlier incident tried, with the verdict it reached on
    each incident that tried it - off the recalls this incident made, which
    carry what each earlier incident had tried when it was read.

    Once per earlier incident, by the last recall naming it: a walk recalls
    again each round, and the same incident found twice is one incident that
    tried the action, not two.
    """
    reached: dict[ActionIdentity, dict[str, Verdict]] = {}
    for event in account:
        if not isinstance(event, SimilarIncidentsRecalled):
            continue
        for earlier in event.recalled:
            for tried in earlier.tried:
                reached.setdefault(tried.identity, {})[earlier.incident_id] = tried.verdict

    return {identity: list(by_incident.values()) for identity, by_incident in reached.items()}


def _what_it_was_before(taken_action: TakenAction,
                        before: Mapping[ActionIdentity, list[Verdict]]) -> list[Verdict]:
    """What this action came to on the earlier incidents that tried it -
    matched on its kind and the thing it was done to together, as memory
    matches it - and nothing for a row this version cannot read the identity
    of."""
    identity = the_identity_recorded(taken_action.type, taken_action.subject or "")
    if identity is None:
        return []

    return before.get(identity, [])


def _where_each_is_said(announced: list[ActionTaken],
                        told: list[NarrationLine]) -> dict[str, int]:
    """Where in `told` each candidate's action is said, by its last
    announcement.

    By order rather than by moment. Every announcement is told as a line of its
    own, in the order it was published, so the k-th line about an action taken
    is the k-th announcement - where two announcements can share a moment under
    a frozen clock.
    """
    lines = [position for position, line in enumerate(told) if line.kind == _ACTION_TAKEN]

    return {event.hypothesis_id: position
            for event, position in zip(announced, lines, strict=True)
            if event.hypothesis_id is not None}


def _as_it_was_found(taken_action: TakenAction) -> TakenAction:
    """The row as it reads once the cleanup has answered for it: a change nobody
    could account for, asked after when its incident was unwound. Every other
    row as it is, one the cleanup never answered for included.

    Not found, what that says of whether it was made is its kind's
    (`_would_show_it_was_undone`). A change to a deployment was never made, and
    left nothing: the row keeps how far its attempt got, which is as much as
    that attempt could say, and read by it alone the document says nobody knows,
    and that there is something to put back. A flag's change may have been made
    and put back by a cleanup that stopped before writing so, and stays in doubt.

    On every other answer it stays in doubt too, and is read as that alone,
    however its attempt ended. A write whose answer was lost says not performed
    on its row, and read by it the document says the change was not made, beside
    what the cleanup did with a change that may have been.

    Only a kind with a way back. A discard owes no undo either, and what it may
    have removed is still in doubt."""
    if (taken_action.undone is None
            or not taken_action.has_a_way_back
            or not taken_action.nobody_can_account_for_it()):
        return taken_action

    if (taken_action.undone is Undone.NO_UNDO_WAS_OWED
            and taken_action.planned is not None
            and _would_show_it_was_undone(taken_action.planned.descriptor)):
        return taken_action.model_copy(update={
            "progress": ActionProgress.NOT_PERFORMED,
            "left_behind_known": True,
            "undo_descriptor": None
        })

    return taken_action.model_copy(update={"progress": ActionProgress.UNKNOWN})


def _would_show_it_was_undone(change: UndoDescriptor) -> bool:
    """Whether the estate, asked after `change` once it was made and put back,
    says so rather than answering as it does for one never made.

    A deployment's change does: what Argus writes to the platform carries the
    claim's mark, which putting it back leaves there, and a rollback is an entry
    in the platform's history besides. A flag's does not. Its
    provider keeps who changed it and to what, and Argus's own changes ending
    where the plan found the flag are answered as no change at all."""
    match change:
        case (DeploymentRollbackUndo() | ReplicaUndo() | AutoscalerUndo()
              | AcceleratorPinUndo()):
            return True
        case FlagUndo():
            return False
        case _:
            assert_never(change)


def _whether_it_left_a_way_back(taken_action: TakenAction) -> bool:
    """Whether there is anything of the action's to put back - what its kind
    leaves, for an action performed, and what it left on the way, for one that
    never was: a rollback the platform refused has nothing to put back, unless
    it suspended reconciliation first. Nothing either for one the cleanup asked
    after and did not find, whether or not it was ever made, and nothing known
    of for one it could not read, or was never asked after
    (`_nobody_can_say_what_is_left`)."""
    if (taken_action.undone is Undone.NO_UNDO_WAS_OWED
            or _nobody_can_say_what_is_left(taken_action)):
        return False

    if taken_action.its_change_was_made() is False:
        return taken_action.undo_descriptor is not None

    return taken_action.has_a_way_back


def _whether_what_it_left_is_known(taken_action: TakenAction) -> bool:
    """Whether what an action left is known, where its row can be in doubt.

    Only for an action never performed, whose way back is what it left on the
    way: one performed has its kind's way back, and how far it got already
    says what is in doubt about it. And for one the cleanup could not read, or
    never asked after (`_nobody_can_say_what_is_left`)."""
    if taken_action.its_change_was_made() is False:
        return taken_action.left_behind_known

    return not _nobody_can_say_what_is_left(taken_action)


def _nobody_can_say_what_is_left(taken_action: TakenAction) -> bool:
    """Whether nobody can say what of a change is out there: whether it was made
    is not known, and the cleanup asked after it and could not establish it, or
    never asked - a person ended the incident first. With nothing kept as left
    behind, and nothing saying that the reconciliation Argus suspended is still
    stopped - which would be something to put back. Only of a kind with a way
    back: any other leaves nothing to put back, established or not."""
    return (taken_action.has_a_way_back
            and taken_action.undone in (None, Undone.NOT_ESTABLISHED)
            and taken_action.its_change_was_made() is None
            and taken_action.undo_descriptor is None
            and taken_action.reconciliation_put_back is not False)


def _whose_sync_it_left_stopped(taken_action: TakenAction) -> str | None:
    """The application whose reconciliation the action stopped, where it is
    still stopped: the change stands, and reconciliation was on when Argus
    found it.

    A change put back puts reconciliation back with it, and so does one left as
    found - changed since, with nothing of Argus's standing - one that
    owed no undo has nothing of Argus's standing either, and an application
    nobody had reconciling was not stopped by Argus: none of them owes anybody
    anything. Read off what putting it back did, never off the verdict: a
    refuted change whose put-back never ran - the incident was ended first -
    still has reconciliation stopped, and so does one left standing or whose
    put-back could not be established - unless what put it back said the
    reconciliation came back: a put-back not established is either half
    failing, and where the change's own half failed with its reconciliation
    resumed, nothing of Argus's stops it. Where nobody said, it is read as
    stopped, the reading that sends somebody to look.

    Whose it is comes from what the row keeps as left behind - and from its
    plan, where it keeps nothing and what put it back said the reconciliation
    did not come back: that is its word that the suspension the plan made still
    stands.
    """
    if (not taken_action.has_a_way_back
            or taken_action.undone in _NOTHING_OF_ARGUS_S_STANDS
            or taken_action.reconciliation_put_back is True):
        return None

    if (taken_action.undo_descriptor is None and taken_action.planned is not None
            and taken_action.reconciliation_put_back is False):
        return _whose_sync_is_stopped_for(taken_action.planned.descriptor)

    return _whose_sync_is_stopped_for(taken_action.undo_descriptor)


def _whose_sync_it_may_have_left_stopped(taken_action: TakenAction) -> str | None:
    """The application whose reconciliation the action may have stopped, where
    nobody can say: its change is one nobody can account for, its plan would
    have stopped it, and nothing that put it back has said whether the
    reconciliation is on. Said either way, it is known: come back, or
    `_whose_sync_it_left_stopped`'s.

    Read off the plan, and only where the row keeps nothing as left behind. A
    descriptor kept is somebody's word that it is out there, which is
    `_whose_sync_it_left_stopped`'s to say; the plan alone is what Argus set out
    to do, and says neither that it did nor that it did not.
    """
    if (taken_action.planned is None
            or taken_action.undo_descriptor is not None
            or not taken_action.nobody_can_account_for_it()
            or taken_action.undone in _NOTHING_OF_ARGUS_S_STANDS
            or taken_action.reconciliation_put_back is not None):
        return None

    return _whose_sync_is_stopped_for(taken_action.planned.descriptor)


def _whose_sync_is_stopped_for(change: UndoDescriptor | None) -> str | None:
    """The application whose reconciliation making `change` stops - `None` for
    one nobody had reconciling, and for a flag, which has none."""
    match change:
        case (DeploymentRollbackUndo() | ReplicaUndo() | AutoscalerUndo()
              | AcceleratorPinUndo()):
            return change.application if change.was_reconciling_itself else None
        case FlagUndo() | None:
            return None
        case _:
            assert_never(change)


def _what_it_did(taken_action: TakenAction, said: Mapping[str, ActionTaken]) -> str:
    """The action in the account's words, read off its line where there is one
    and off the row's tag where the tag is one Argus still knows. A row written
    under a tag since renamed keeps its tag: history is not rewritten.

    An action never performed is said as not done. It has no line - nothing is
    announced until a change is made - and said off its tag in the past tense,
    it would tell a reader the service was changed when nothing was."""
    line = said.get(taken_action.hypothesis_id or "")
    if line is not None:
        return what_was_done(line.action_type, line.subject or "", line.accelerator)

    known = next((tag for tag in get_args(ActionType.__value__) if tag == taken_action.type), None)
    made = taken_action.its_change_was_made()
    if known is not None and made is False:
        return what_was_not_done(known, taken_action.subject or "")

    # A claim that never said more: nobody knows whether it was done, so it is
    # named as the thing it does rather than said in either tense.
    if known is not None and made is None:
        named = what_the_action_does(known, taken_action.subject or "")
        return named[:1].upper() + named[1:]

    if known is not None:
        return what_was_done(known, taken_action.subject or "",
                             _the_card_it_held_to(taken_action))

    return f"{taken_action.type} on {taken_action.subject}"


def _the_card_it_held_to(taken_action: TakenAction) -> str | None:
    """The card a pin held the pods to, off its row's undo descriptor, for an
    action with no line to read it off - `None` for every other action."""
    match taken_action.undo_descriptor:
        case AcceleratorPinUndo() as pin:
            return pin.pinned_to
        case (DeploymentRollbackUndo() | ReplicaUndo() | AutoscalerUndo()
              | FlagUndo() | None):
            return None
        case _:
            assert_never(taken_action.undo_descriptor)


class _ChangesRead(NamedTuple):
    """Every change the walk read, and those of them the walk alone read."""

    every: list[ChangeEvent]
    by_the_walk_alone: list[ChangeEvent]


def _what_changed(recorded: list[IncidentEvent]) -> _ChangesRead:
    """Every change the walk read, in the order they were made: the
    investigation's, and each flag change the walk read for itself that the
    investigation did not - which are told apart, since the Investigator never
    saw those and a write-up not told so credited it with weighing one.

    The flags too, because the walk acts on what it read of them, and a
    write-up has to be able to cite the change Argus acted on. The model's own
    reading of the changes is over a window it chose, and a flag switched a
    moment past that window's end is one it never saw - while the walk, reading
    over a window of its own, did, and turned it back.

    In time rather than in the order they were read, because a change is
    labelled by its place among the rest. A later round re-reads a window that
    can reach further back than the first, and a change carried where it was
    read would move down a place for everything earlier that turned up - so one
    run's write-up would name another run's changes. Changes made at the same
    instant keep the order they were read in.

    Each change once. A change carried once per read takes a label per read, so
    the numbering would turn on whether the first read happened to reach it.

    Only toggles from before the walk first acted. A later round re-reads the
    flag history with its far end open, and from the first action on, what it
    finds is the walk's own doing - already told as an action, and no cause of
    the incident it was acting on.
    """
    read: list[ChangeEvent] = []
    known: set[ChangeIdentity] = set()
    for event in recorded:
        if isinstance(event, ChangesRetrieved):
            for change in event.changes:
                identity = the_identity_of_change(change)
                if identity not in known:
                    known.add(identity)
                    read.append(change)
    first_acted = _when_it_first_acted(recorded)
    walk_alone: list[ChangeEvent] = []

    for event in recorded:
        if isinstance(event, FlagChangesRetrieved):
            for toggle in event.changes:
                if first_acted is not None and parse_iso(toggle.occurred_at) >= first_acted:
                    continue

                change = as_a_change(toggle)
                identity = the_identity_of_change(change)
                if identity not in known:
                    known.add(identity)
                    read.append(change)
                    walk_alone.append(change)

    return _ChangesRead(every=sorted(read, key=_when_it_was_made),
                        by_the_walk_alone=sorted(walk_alone, key=_when_it_was_made))


def _when_it_was_made(change: ChangeEvent) -> datetime:
    """The instant a change was made, which is the order changes are carried in."""
    return parse_iso(change.occurred_at)


def _when_it_first_acted(account: list[IncidentEvent]) -> datetime | None:
    """When the walk first acted - after which a flag history read back holds
    the walk's own doing rather than a cause - or `None` where it never did."""
    return next((event.at for event in account if isinstance(event, ActionTaken)), None)


def _how_the_investigation_read(account: list[IncidentEvent],
                                channel: RetrievalChannel,
                                answered: type[ChangesRetrieved] | type[LogsRetrieved]
                                ) -> ChannelReading:
    """What came of the investigation's reads of `channel`, whose answers are
    `answered`.

    Read where any one was answered, however often it was asked - and only
    narrowed where every answered read of the logs asked for the lines holding
    a text, since none of those coming back says nothing of the rest. Asked with
    no answer where it published a request and no reading followed - a source
    that failed and a walk stopped mid-read leave the same account, so neither
    is said. Otherwise never asked.
    """
    reads = [event for event in account if isinstance(event, answered)]
    if reads and all(isinstance(read, LogsRetrieved) and read.containing is not None
                     for read in reads):
        return ChannelReading.ONLY_NARROWED

    if reads:
        return ChannelReading.READ

    if any(isinstance(event, RetrievalRequested) and event.channel is channel
           for event in account):
        return ChannelReading.UNANSWERED

    return ChannelReading.NOT_ASKED


def _how_the_flags_were_read(account: list[IncidentEvent]) -> ChannelReading:
    """What came of the walk's reads of the flag history.

    Only changes made since Argus first acted where every toggle any read
    returned is from once the walk had acted: a later round reads the history
    again and finds what the walk did, which is not carried - so the read shows
    no rows, though it was not empty. Said by when rather than by whom, as the
    cut it explains is made. The walk publishes no request before it reads, so a read with
    no answer is the one it says went unanswered.
    """
    reads = [event for event in account if isinstance(event, FlagChangesRetrieved)]
    if not reads:
        unanswered = any(isinstance(event, RetrievalUnanswered)
                         and event.what_was_asked == ASKING_THE_FLAG_PROVIDER
                         for event in account)

        return ChannelReading.UNANSWERED if unanswered else ChannelReading.NOT_ASKED

    came_back = [toggle for read in reads for toggle in read.changes]
    first_acted = _when_it_first_acted(account)
    if (came_back and first_acted is not None
            and all(parse_iso(toggle.occurred_at) >= first_acted for toggle in came_back)):
        return ChannelReading.ONLY_SINCE_ARGUS_ACTED

    return ChannelReading.READ


def _what_each_deployment_changed(account: list[IncidentEvent]
                                  ) -> list[DeploymentChangesRecord]:
    """What each deployment the investigation looked into changed, in the order
    it first asked.

    Each deployment once. The model may ask after one deployment twice, and a
    row per read would number the deployments by how often it happened to.
    """
    read: dict[str, DeploymentChangesRecord] = {}
    for event in account:
        if isinstance(event, DeploymentChangesRead) and event.revision not in read:
            read[event.revision] = DeploymentChangesRecord(
                revision=event.revision,
                said=event.said,
                lists_every_file=event.lists_every_file,
                comparison=event.comparison,
                service=event.service,
                files=event.files
            )

    return list(read.values())


def what_became_of(taken_action: TakenAction) -> str:
    """Whether an action's change still stands, as Code-Fix is told it and as
    the document is written.

    Public because the walk tells Code-Fix of it too, and in these words: told
    any others, the fix and the write-up say one action two ways.

    A change is put back by Mitigation itself, having found it did not help, or
    by the cleanup after a run that failed - whose incident a person may still
    report resolved, and so have written up. One that cleanup settled is said as
    it left it, whatever its verdict (`_as_the_cleanup_left_it`), and one it
    asked after and did not find is said to have changed nothing only where that
    is what not finding it means (`_as_it_was_found`). A change with no way back
    - a discard of cached figures - owes nothing, and calling it still in place
    would send somebody looking for something to undo.

    A change made with no verdict on file may already be back: a refuted change
    is put back before its verdict is written, so a worker that died in between
    left it put back and recorded nothing. And a claim that never said more may
    never have been made at all.

    An action never performed changed nothing where its row knows so - a tier
    that refused before asking for any change, a platform that said it did not
    handle one, an action with nowhere left to go, a person's ending before the
    write - unless it left something on the way, which its undo says: a
    suspension before a rollback that was refused. Where a change request's
    answer was lost, or what failed said nothing about the estate, nobody can
    say what was changed beyond what the undo carries.

    A flag revert is the one whose undo is its own write: nothing changes
    before it, so a flag revert carrying one was taken by the provider and
    never seen evaluating - made, not "not made".

    One the cleanup has answered for is said by that answer, and stays in doubt
    where the answer leaves it so (`_as_it_was_found`): never as not made, and
    never as still in place, whatever verdict its attempt ended on.

    Whether a refuted change is back is read off what put it back, never off
    how far the walk got: one the walk's own put-back never ran for - a person
    ended the incident first - is still in place, and says why.
    """
    taken_action = _as_it_was_found(taken_action)
    left = _as_the_cleanup_left_it(taken_action)

    if left is not None:
        return left

    if taken_action.its_change_was_made() is False:
        if isinstance(taken_action.undo_descriptor, FlagUndo):
            return "made at the provider but never seen in effect; still in place"

        if taken_action.undo_descriptor is not None:
            if taken_action.left_behind_known:
                return "not made; what it changed on the way is still in place"

            return "not known whether it was made; what it changed on the way is still in place"

        if taken_action.left_behind_known:
            return "nothing was changed"

        return "not known whether anything was changed"

    if not taken_action.has_a_way_back:
        # In the words the page's Kind column says it, which the table reads
        # to say it once.
        return whether_it_can_be_put_back(has_a_way_back=False, left_behind_known=True)

    # Refuted, and left as it was found: not put back, and a reader told it was
    # would take the subject for Argus's again. Changed since, and not said by
    # whom, which the row does not keep: a rollback whose sync the platform's own
    # timeout stopped is left as found too.
    if taken_action.outcome is Verdict.REFUTED and taken_action.undone is Undone.LEFT_AS_FOUND:
        return "left as found when it did not help: it had been changed since Argus set it"

    # Left as it was found, and the reconciliation Argus suspended with it,
    # whatever the verdict - the walk's own undo or a withdrawal's may have
    # found it so. Said as put back, a reader would take the subject for Argus's
    # again; said as still in place, they would go looking for Argus's change to
    # undo, and miss that sync is still off. Not by whom, as above - and not
    # that it was made, where nobody can say it was.
    if taken_action.undone is Undone.LEFT_STANDING:
        in_doubt = taken_action.nobody_can_account_for_it()

        return (f"{'not known whether it was made; ' if in_doubt else ''}"
                f"left as it was found, changed since Argus "
                f"{'planned its change' if in_doubt else 'set it'}, and the automated "
                f"sync Argus suspended is still suspended: resuming it would "
                f"overwrite what was found")

    if _whether_it_was_put_back(taken_action):
        return "put back when it did not help"

    # Refuted, and nothing ever put it back: a person ended the incident before
    # the walk's own put-back ran, and nothing that ends in a postmortem is
    # unwound.
    if taken_action.outcome is Verdict.REFUTED and taken_action.undone is None:
        return ("did not help, and was not put back: the incident was ended before "
                "it could be, so it is still in place")

    if taken_action.its_change_was_made() is None:
        return "not known whether it was made"

    if taken_action.outcome is None:
        return "may still be in place"

    return "still in place"


def _as_the_cleanup_left_it(taken_action: TakenAction) -> str | None:
    """How a change stands that the cleanup after its run put back, left as it
    found it, or did not find - `None` for every other row.

    Told from Mitigation's own put-back by the verdict: Mitigation puts back
    only a change it refuted, and nothing else settles one either way. Read by
    the verdict or by how far the attempt got, such a row says its change is
    still in place, or may be, and sends a responder to undo what is gone.

    Said after whether the change was made, where the row does not say it was.
    For one nobody can account for, the cleanup may have found the change or
    only the sync stopped for it, and the row does not keep which - so what was
    put back is whatever it changed.

    One left as found is said as changed since and never by whom, which the row
    does not keep and the estate cannot always say: a suspension an earlier
    cleanup lifted, and stopped before writing so, is found made and undone
    since, and was Argus's own doing. One not found is said as that and no
    more, being a flag's: a deployment's has been read as never made by now
    (`_as_it_was_found`)."""
    if taken_action.outcome is Verdict.REFUTED:
        return None

    match taken_action.undone:
        case Undone.RESTORED:
            now, whatever_it_was = "put back", "whatever it changed was put back"
        case Undone.LEFT_AS_FOUND:
            now = "left as found: it had been changed since Argus set it"
            whatever_it_was = "left as found: it had been changed since Argus planned its change"
        case Undone.NO_UNDO_WAS_OWED if (taken_action.has_a_way_back
                                         and taken_action.nobody_can_account_for_it()):
            return ("the change was not there when Argus asked after it, so nothing "
                    "was put back")
        case _:
            return None

    if taken_action.nobody_can_account_for_it():
        return f"not known whether it was made; {whatever_it_was}"

    if taken_action.its_change_was_made() is False:
        if isinstance(taken_action.undo_descriptor, FlagUndo):
            return f"made at the provider but never seen in effect; {now}"

        return f"not made; what it changed on the way was {now}"

    return now


def _whether_it_was_put_back(taken_action: TakenAction) -> bool:
    """Whether the action's change was put back, having been found not to help
    - with a way back, refuted, and restored: what put it back says so, whether
    that was Mitigation itself or the cleanup after a put-back that never ran.
    Never read off how far the walk got."""
    return (taken_action.has_a_way_back
            and taken_action.outcome is Verdict.REFUTED
            and taken_action.undone is Undone.RESTORED)


def _how_far_the_logs_were_read(account: list[IncidentEvent]) -> datetime | None:
    """Where the furthest whole read of the logs ended - nothing after it was
    read whole - or `None` where none was.

    What the lines cannot say of themselves: where they stop is as often where
    the reading stopped as where the service did. Whole reads alone, because
    only a whole read says where lines are not: a read narrowed to a text
    returns nothing of a service that logged right across its window.
    """
    ends = [parse_iso(event.window_end) for event in account
            if isinstance(event, LogsRetrieved) and event.containing is None]

    return max(ends, default=None)


def _what_the_logs_were_narrowed_to(account: list[IncidentEvent]) -> list[str]:
    """Each text a read of the logs was narrowed to, once, in the order first
    asked - none where every read was whole.

    The lines those reads returned are among the lines read, and true; what
    they cannot say is that a line holding something else was never logged."""
    narrowed = [event.containing for event in account
                if isinstance(event, LogsRetrieved) and event.containing is not None]

    return list(dict.fromkeys(narrowed))


def _how_far_the_changes_were_read(account: list[IncidentEvent]) -> datetime | None:
    """Where the furthest of the investigation's reads of the changes ended -
    nothing it was handed was made after it - or `None` where none was.

    What tells a change the walk alone found past that end from one the read
    should have returned: the investigation picks its own windows.
    """
    ends = [parse_iso(event.window_end) for event in account
            if isinstance(event, ChangesRetrieved)]

    return max(ends, default=None)


def _what_was_read(account: list[IncidentEvent]) -> list[str]:
    """The log lines the incident actually saw.

    From the published account rather than from the log store, which has moved
    on since. A postmortem explaining lines Argus never read would be
    explaining a different incident, fluently.

    Each line as often as one read returned it, and no more. An investigation
    that widens its window reads again the minutes it has read, and a line
    kept once per read is a failure counted twice - while two replicas logging
    the same line in one minute are two failures, and one read returns both.
    """
    kept: dict[str, int] = {}
    for event in account:
        if isinstance(event, LogsRetrieved):
            for line, copies in Counter(event.lines).items():
                kept[line] = max(kept.get(line, 0), copies)

    return [line for line, copies in kept.items() for _ in range(copies)]

"""Taking one proposed action, and acting on the verdict the watch reaches
(spec §7.3).

The mutating half of the Mitigator. `actions.py` decides what to do without
touching anything; `Mitigator` performs it, hands the verification wait to
`watching.py`, and puts the change back where the wait refutes the hypothesis
it was taken on.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from functools import partial
from typing import Any, Final, Protocol, TypeIs, assert_never

from anomaly import AnomalyThresholds
from core import Now, Sleep, said_in_its_words, sleep_on_the_clock, utc_now
from core.still_wanted import StillWanted
from evidence_contract import AlertRuleStanding, MetricBucket
from incident_events import Narrator, Publisher
from investigation_contract import EstablishedOnset
from mitigation_contract import (
    ActionType,
    ChangeFound,
    ChangeRefusalKind,
    ChangeRefused,
    Made,
    NotMade,
    OutcomeUnknown,
    Planned,
    RestartService,
    UndoDescriptor,
    WriteTierUnreachable,
    changes_something_persistent,
    whose_sync_is_stopped_for,
)

from mitigation.actions import (
    Action,
    Outcome,
    UndoAttempt,
    Undone,
    Verdict,
)
from mitigation.arriving import ArrivalFor, HasArrived
from mitigation.autonomy import Admitted
from mitigation.changed_beside import (
    ReadWhatElseChanged,
    WhatElseChanged,
    in_words,
    what_else_changed_beside,
)
from mitigation.kinds import (
    KindOf,
    Performed,
    UndoingKindOf,
    kind_of,
    kind_planning,
    kind_undoing,
    still_argus_s,
)
from mitigation.settings import MitigationSettings
from mitigation.still_standing import whether_it_still_stands, why_it_is_a_person_s
from mitigation.tier_ports import MetricsFetcher, PerformingWrites, RuleReader
from mitigation.watching import Settled, what_watching_the_service_settled

__all__ = ["ChangeMade", "IncidentWaitedOn", "Mitigator", "NobodyCanSay", "PutBackOwed",
           "UndoChange", "WatchTheService", "stopped_before_it_was_taken"]

# Told that the action's change was made, with what the tier said would put it
# back - `None` for a change that leaves nothing to restore. Called once, the
# moment the tier answers and before the wait, so a caller can record the
# change while the worker that made it is still alive to say so: the wait is
# the longest stretch of an attempt, and the one a worker is likeliest to die
# in.
type ChangeMade = Callable[[UndoDescriptor | None], None]

# Told that the watch refuted a change that left something to put back, with
# what the watch found - before the put-back is attempted, so a caller can
# record the change as owed back while the worker that owes it is still alive
# to say so. Not told for a refutation with nothing to put back, nor for any
# other verdict.
type PutBackOwed = Callable[[str], None]

# The verdicts that say what the change did, and so may be drawn only on a change
# known to have stood through the wait. The others judged nothing.
_JUDGES_THE_CHANGE: Final = frozenset({Verdict.CONFIRMED, Verdict.REFUTED})

# What a change to be put back says of it where a person ended the incident once the
# watch was over and before it could be.
_NOT_PUT_BACK = "was not put back: a person ended the incident before it could be"

logger = logging.getLogger(__name__)


class UndoChange(Protocol):
    """Puts one recorded change back and says what became of it.

    Declared here rather than beside `undo_change` because it is this module's
    requirement, not that one's promise: what taking an action needs is
    something that puts a change back, and `undo_change` happens to be the
    thing that does. A test supplying its own gets to say so in a type.
    """

    def __call__(self, undo_descriptor: UndoDescriptor, /) -> UndoAttempt:
        ...

    # The descriptor and nothing else. Whoever supplies the undo hands it the
    # tier it puts back through, whole (`PuttingBack`): this module has no
    # business holding what puts a change back, and an undo over part of the
    # tier would work for one kind of change and raise on another.
    #
    # It is also what lets one binding serve both callers. A withdrawal puts
    # back every change an incident made and holds no setter of its own, so a
    # protocol demanding one here would make the walk's undo and the worker's
    # two different things again.


class WatchTheService(Protocol):
    """Watches the service once a change was made, and says what it settled
    and why - `what_watching_the_service_settled`, which is the one there is.

    Declared here for `UndoChange`'s reason: it is what taking an action needs,
    and a test supplying its own says so in a type. Every argument is required,
    because the Mitigator always has an answer for each and a seam that let one
    be left out would let it be lost.
    """

    def __call__(self,
                 fetch_metrics: Callable[[], list[MetricBucket]],
                 has_arrived: HasArrived,
                 /,
                 *,
                 now: Now,
                 sleep: Sleep,
                 still_wanted: StillWanted,
                 settings: MitigationSettings,
                 reporting_lag_minutes: int,
                 thresholds: AnomalyThresholds,
                 action_type: ActionType,
                 a_dependency_was_restarted: bool,
                 acted_from: datetime,
                 narrator: Narrator,
                 onset: datetime | None,
                 read_the_rule: Callable[[], AlertRuleStanding] | None,
                 incident_began: EstablishedOnset | None) -> Settled:
        ...


@dataclass(frozen=True, kw_only=True)
class IncidentWaitedOn:
    """What the verification wait knows of the incident whose change it waits
    on, whoever made the change.

    Nothing here is defaulted: `None` is an answer about the incident, so it is
    said by whoever knows the incident and never by leaving a field out.

    `service` is the one the incident is on, whose metrics the change is judged by.
    Never read off the action: a dependency restarted for this incident is judged by
    whether this service came back.

    `still_wanted` is the walk's question already bound to the incident, and is
    how the wait hears that somebody stopped the walk.

    `onset` is the minute the *alert* stated, and is `None` for every incident
    whose onset was measured. It answers whether the incident's own minutes were
    ever published: one whose minutes were not is judged by whether readings
    come back rather than by whether a level does.

    `incident_began` is the minute the investigation dated the incident from and
    how that minute is known - not to be confused with `onset`. The recovery is
    measured from the calm before it and dated after it, and how it is known says
    whether a level moved in this incident at all.
    A recovery found by re-reading where the incident began from the window
    being polled can be the end of an earlier episode of a service that flaps,
    which would date this incident's end before its start.

    `rule` is the alert rule that paged, for an alert about a series: the action
    is judged by whether it stops firing. `None` leaves it to the judgement it
    has without a rule - the levels, the readings returning, or the action's own
    receipt - which is what a finding and an alert naming no rule get.
    """

    incident_id: str
    service: str
    still_wanted: StillWanted
    onset: datetime | None
    incident_began: EstablishedOnset | None
    rule: str | None


@dataclass(frozen=True)
class NobodyCanSay:
    """What a read of a claim's change answers where nothing could establish
    whether it was made: `because`, the tier's own words for why, and
    `left_behind`, what the refusal carried of the claim's all the same - a
    suspension a refusal found standing - or `None` where it carried nothing.

    Not "nothing landed", which would have the walk act a second time on a
    change the dead worker may have made; and not an `Outcome`, since this walk
    made no attempt for one to be the outcome of. What it carried is kept on
    the claim, so whatever puts the incident's changes back reaches it.
    """

    because: str
    left_behind: UndoDescriptor | None


@dataclass(frozen=True, kw_only=True)
class Mitigator:
    """What takes an action and acts on what the service then did - built once,
    by the worker's root, from everything it needs, and asked with an incident.

    Built once so that what taking an action and watching a change an earlier
    worker made both need is bound in one place, and required so that a binding
    left out is a type error at the root's own line rather than a collaborator
    that does nothing. What is known of the incident is no field here: it comes
    with each call, as `IncidentWaitedOn`.

    `read_rule` is how the standing of the rule that paged is read. An incident
    that names one is judged by it: the rule defines what is acceptable for the
    service, so the action holds when the rule stops firing and fails when it is
    still firing at the deadline the rule itself sets. The metrics are then read
    only to date the recovery, and to see that the service still reports. Without a
    rule the levels decide.

    `metrics_reporting_lag_minutes` is how long after a minute ends the metrics source
    reports it, which the wait is extended by.

    `arrivals` is the choosing of which arrival to wait for, per action and what its
    write left behind.

    `writes` is what *performs* an action, with the plans its writes are made
    from, and `undo` is what puts one back. Two collaborations rather than one,
    though both are the write tier's, because they happen at different moments:
    the put-backs and the check that guards a flag's are on `PuttingBack`, which
    whoever builds this hands to `undo_change`.

    `what_else_changed` is what somebody other than Argus changed on a service since a
    moment, asked before a recovery is put down to Argus's change.

    `publisher` is where the wait is narrated: the process's, one for every
    incident.

    `kinds` says which kind an action is, and so whose write performs it and
    whose words describe it; `undoing_kinds` says the same of a change already
    made - whether it was, whether it still stands, and the words that end the
    sentence for one put back. Both default to the one answer production has,
    and are here so that a case can say what a kind did without performing it.

    `watch_the_service` is the verification wait, handed everything of the above
    that it reads. It decides the verdict; this decides what follows from one.
    """

    settings: MitigationSettings
    metrics_reporting_lag_minutes: int
    thresholds: AnomalyThresholds
    fetch_metrics: MetricsFetcher
    read_rule: RuleReader
    arrivals: ArrivalFor
    writes: PerformingWrites
    undo: UndoChange
    what_else_changed: ReadWhatElseChanged
    publisher: Publisher
    now: Now = utc_now
    sleep: Sleep = sleep_on_the_clock
    kinds: KindOf = kind_of
    undoing_kinds: UndoingKindOf = kind_undoing
    watch_the_service: WatchTheService = what_watching_the_service_settled

    def take(self,
             admitted: Admitted[Action],
             /,
             *,
             plan: Planned[Any] | None,
             acted_from: datetime,
             waiting_on: IncidentWaitedOn,
             change_made: ChangeMade,
             put_back_owed: PutBackOwed) -> Outcome:
        """Performs the admitted action and answers with what the service then
        did (spec §7.3).

        `admitted` rather than an action, and that is the whole of §13's gate as
        far as this method is concerned. Only `mitigation.autonomy.admit` builds
        one, so an action reaching the write here was put to the declared set and
        to the estate's register first - by whoever called, however they came to
        call. A bare `Action` does not type-check, and an `Admitted` nobody
        admitted cannot be built.

        Four things happen in order, and the order is the point. The action is
        performed, which is the only moment production state changes. The change
        is waited for, because a platform that has accepted one is not a service
        that is serving it. The service is then re-read until a minute that began
        *after* the change was in force can be judged - the newest bucket covers
        the minute in progress, aggregated over seconds that are mostly
        pre-change, so a verdict read off it describes the incident rather than
        the mitigation. And a refuted action is put back, where there is anything
        to put back.

        Which action is performed is the only thing that differs between kinds.
        The waiting and the judging are identical, and deliberately so: a restart
        and a flag revert are answered by the same question - did the service
        leave the incident's level - asked of the same numbers by the same rule.

        The verdict rests on the same departure rule that located the onset, so
        Mitigation and the Investigator cannot disagree about whether a given
        minute was healthy - two parts of Argus that could would be two
        incidents.

        An action that could not be taken at all is never `REFUTED`: nothing was
        changed, so there is nothing to judge and nothing to undo, and a verdict
        here would describe an experiment that never ran. Which of the others
        it is depends on *why* it could not be taken, and the difference decides
        whether the walk goes on. A tier that answered that the action has nowhere
        left to go is `NOT_ATTEMPTED`, and one whose platform did not answer is
        `PLATFORM_UNREACHABLE`: after either, the walk moves to its next candidate,
        since neither is a reason to wake somebody. Any other failure, such as a tier
        that refused after it had changed something, is `ESCALATED`: nobody can say
        what state production is in.

        A write tier that was not there raises `WriteTierUnreachable` where there is a
        plan: nothing was sent, and a later try of the run asks after the claim and
        takes the action. With no plan it is `ESCALATED` too, known to have left
        nothing.

        A write sent and never answered, which the transport would not ask again
        (`OutcomeUnknown`), is none of these: nothing can say whether the change
        was made, and every verdict says something about it. It is raised, before
        anything is told as made, for the walk to record that nobody can say.

        Asked once more whether anybody still wants it, immediately before the
        write. The walk asked before its step began, and between that and here
        sit a claim, two publishes and on a resumed run a provider read - long
        enough for a person to have said stop. Applying it anyway would change
        the world after they did, and leave behind something for the withdrawal
        to put back.

        `change_made` is told once the write has landed, before the wait, with the
        descriptor the tier returned. Never where an attempt ends before its write,
        whatever ended it: nothing was made, and told otherwise a caller records a
        candidate as tried that never was. What a caller does with it is the caller's -
        this does not guard it, since whether a failure to record may be survived is the
        recorder's judgement and not the Mitigator's.

        `put_back_owed` is told once the wait has refuted a change that left
        something to put back, with what the wait found, before the put-back -
        see `watch`, which is this from the moment the write landed. Unguarded
        for `change_made`'s reason.

        `plan` is the change the method of that name worked out and the claim
        carries, which the write compares the estate with before it changes
        anything - `None` for an action with nothing to plan, a restart or a
        discard. Required, `None` included, because an action taken on a plan
        nobody chose would be compared against a state nothing wrote down. A
        write that finds somebody else has changed the service since the plan
        escalates without a verdict: somebody is acting on it now, and Argus
        hands it to a person rather than act beside them. Where this claim's own
        change had landed before they did - an earlier asking whose answer was
        lost - it was performed, and is told as made, but neither watched nor put
        back: what the service does now is no longer Argus's change alone to
        answer for.

        `acted_from` is when the action's claim was written - after the plan's
        read and before the write, so the latest moment known to come before the
        write was sent, on the walk's own clock as the arrival and the deadlines
        are - and is where the minutes asked whether the incident was ever
        watched end. Not the moment the write answered: the call can straddle a
        minute, and a service that restores its rows from its own minute of the
        change would have them counted as before it. Required, because a caller
        that forgot it would have the answer's moment stand in for it, and a
        blind spot refuted by the very rows it brought back.
        """
        # The type says so already; this says so to a caller nothing type-checked,
        # before anything is written.
        if not isinstance(admitted, Admitted):
            raise TypeError("only an admitted action is taken - ask mitigation.autonomy.admit")

        action = admitted.action

        if not waiting_on.still_wanted():
            logger.info("action not taken, incident no longer wanted")

            return stopped_before_it_was_taken()

        kind = self.kinds(action)

        try:
            performed = kind.perform(action, plan, self.writes)
        except OutcomeUnknown:
            # Before the broad case, which would read it as a write that failed and
            # so as nothing performed. Nothing can say whether the change was made,
            # and every verdict says something about it: the walk is told, and
            # records the claim as nobody can say.
            raise
        except WriteTierUnreachable as away:
            # Nothing was sent. The claim holds the plan, so a later try asks whether
            # the change was made, and takes it. A claim with no plan has nothing to
            # ask with, so there the attempt ends.
            if plan is not None:
                raise

            return _not_performed(away, kind.intent(action), action.action_type,
                                  could_have_written=False)
        except Exception as error:
            if _overtaken(error):
                # Before the reading below, for the reason the exhausted action is
                # asked after first there: this is a refusal too.
                #
                # Told as made where this claim's own change had landed, and only
                # there - the tier says so outright rather than leaving it to be
                # read off what it carries, since a suspension alone is not the
                # change.
                if error.performed:
                    change_made(error.undo_descriptor)

                return _changed_since(error, kind.intent(action))

            return _not_performed(error, kind.intent(action), action.action_type,
                                  could_have_written=True)

        # Outside the `try` above, so a caller's failure to record is never read as
        # the action's failure to happen - the change is made by now.
        change_made(performed.undo_descriptor)

        return self.watch(action, plan, performed, acted_from=acted_from,
                          waiting_on=waiting_on, put_back_owed=put_back_owed)

    def plan(self, action: Action, /) -> Planned[Any] | Outcome | None:
        """The change `action` will make, worked out by the write tier before the
        action is claimed - or, where the tier refused to work it out, the outcome
        the attempt comes to - or `None` for an action with nothing to plan.

        Before the claim, so that the claim carries it from the moment it is
        written: a resumed walk finding the claim compares the estate with the
        plan, and a plan made after the claim leaves a claim with nothing to
        compare for exactly the stretch it is likeliest to be resumed in. A plan
        changes nothing, and nothing here works it out: what the tier answers is
        what the claim records and what the write is handed back.

        A refusal is answered as the outcome of the attempt rather than raised,
        because the refusals that used to come from the write - an action already
        spent, a platform not answering - come from the plan now, and the walk
        records the attempt with them exactly as it did. Whatever stopped a plan,
        it left nothing behind, so the outcome says what it left is known.

        A write tier that was not there raises `WriteTierUnreachable`: nothing is
        claimed yet and nothing was written, so a later try of the run loses nothing,
        where an outcome would end the incident over some seconds' outage. An action
        with nothing to plan asks only that, since its claim would hold no plan for a
        later try to ask after.
        """
        kind = kind_planning(action)

        try:
            if kind is None:
                self.writes.is_there()

                return None

            return kind.plan(action, self.writes)
        except WriteTierUnreachable:
            raise
        except Exception as error:
            return _not_performed(error, self.kinds(action).intent(action),
                                  action.action_type, could_have_written=False)

    def watch(self,
              action: Action,
              plan: Planned[Any] | None,
              performed: Performed,
              /,
              *,
              acted_from: datetime,
              waiting_on: IncidentWaitedOn,
              put_back_owed: PutBackOwed) -> Outcome:
        """Watches a change already made, judges it, and puts it back where the
        watch refutes it - `take` from the moment its write has landed.

        Its own entry point because a change can be made by one walk and watched
        by another: a walk resumed after the one that made it died holds the
        change, and making it again would be a second write. Every parameter is
        `take`'s, said there; `performed` is what the write produced.
        `acted_from` matters most here: a resumed walk begins watching minutes
        after the write, so the moment it begins is no date for the action at
        all.

        A change that would be judged is asked after first: whether it is still
        as Argus left it, from the `plan` it was made on. One somebody changed
        during the wait, or nobody can say still stands, is handed over with what
        was found, neither judged nor put back - the minutes that were read are
        not that change's alone. An action that left nothing to ask after is
        judged on what the watch found.

        A recovery is put down to the change only where nobody else changed anything on
        the service during the wait. Where somebody did, either may have ended the
        incident: both are named to a person, and the attempt is not judged. A history
        that could not be read is said beside the verdict, which stands. A refutation asks
        nothing of the kind, since a service that did not come back credits nobody.

        A refutation that left something to put back is told to `put_back_owed`
        with what the watch found, *before* anything else is done about it, so a
        worker that dies putting it back leaves a record saying the change is
        owed back and why. Then `settle` puts it back. A refutation that left
        nothing to put back - a restart, a discard - owes nobody anything and is
        said as such, with no question asked.

        A change taken back before it was in force is judged by nobody and ends with a
        person, and what is left of it is put back first
        (`_what_is_left_of_it_put_back`).

        The wait is handed a narrator rather than the incident and the publisher,
        since it is told the incident only to say what it saw.
        """
        rule = waiting_on.rule

        settled = self.watch_the_service(
            # Read for the rule that paged, so the recovery is dated on its series.
            partial(self.fetch_metrics, service=waiting_on.service, rule=rule),
            self.arrivals(action, performed.undo_descriptor),
            now=self.now, sleep=self.sleep, still_wanted=waiting_on.still_wanted,
            settings=self.settings,
            reporting_lag_minutes=self.metrics_reporting_lag_minutes,
            thresholds=self.thresholds,
            action_type=action.action_type,
            # The metrics are the paged service's, and the process they name is its own.
            a_dependency_was_restarted=(isinstance(action, RestartService)
                                        and action.service != waiting_on.service),
            acted_from=acted_from,
            narrator=Narrator(waiting_on.incident_id, self.publisher),
            onset=waiting_on.onset,
            read_the_rule=(partial(self.read_rule, rule, service=waiting_on.service)
                           if rule is not None else None),
            incident_began=waiting_on.incident_began
        )

        verdict = settled.verdict

        if verdict in _JUDGES_THE_CHANGE and performed.undo_descriptor is not None:
            found = whether_it_still_stands(
                self.still_argus_s, plan, performed.undo_descriptor,
                logged_with={"action_type": action.action_type}
            )
            a_person_s_because = why_it_is_a_person_s(found)

            if a_person_s_because is not None:
                return _no_longer_argus_s_alone(
                    performed, settled.because, a_person_s_because,
                    changed_since=found.still_argus_s is False
                )

        # Every verdict the watching reaches by name, so a put-back is reached by a
        # refutation and by a change taken back alone, and a verdict it reaches later is
        # a type error here rather than a change put back on whatever it means.
        match verdict:
            case Verdict.CONFIRMED:
                beside = what_else_changed_beside(action, self.what_else_changed,
                                                  watched=waiting_on.service,
                                                  since=acted_from)

                if beside.changes:
                    return _the_cause_is_not_established(performed, settled.because, beside)

                return Outcome(
                    verdict=Verdict.CONFIRMED,
                    left_behind_known=True,
                    judged=True,
                    performed=True,
                    because=settled.because,
                    # The reason the watching gave, rather than a sentence written
                    # here. One verdict is reached four ways that mean different
                    # things - a rule that stopped firing, a level that came down, a
                    # reading that returned, and an action that reported what it
                    # changed - and a detail hardcoding any one of them would say a
                    # service returned to a baseline it may never have left. That is
                    # also the whole of the record of *which* rule settled it: the
                    # sentence lands in `detail`, where every reader of the incident
                    # meets it.
                    detail=f"{performed.said} and {settled.because}{_what_went_unread(beside)}",
                    undo_descriptor=performed.undo_descriptor
                )

            # The one change that is not there to be left where it is.
            case Verdict.ESCALATED if settled.taken_back:
                return self._what_is_left_of_it_put_back(
                    action.action_type, performed, settled.because,
                    still_wanted=waiting_on.still_wanted
                )

            # Left where it is too, and for a reason of its own: nothing was
            # measured, so there is nothing to act on. Putting the change back is
            # what a refutation does, and doing it on no reading at all would
            # reverse a mitigation that may well have worked - which is the shape
            # this was actually seen in, a shop that had recovered while the tier
            # that would have shown it was timing out. The undo goes with it,
            # because what to do about a service nobody could read is a person's
            # to decide.
            case Verdict.ESCALATED:
                return Outcome(
                    verdict=Verdict.ESCALATED,
                    left_behind_known=True,
                    detail=f"{performed.said}, and {settled.because}",
                    undo_descriptor=performed.undo_descriptor,
                    # Said rather than left to the verdict, which is the same word
                    # here as it is for a refutation whose undo failed. What reads
                    # this is the candidate's row: a hypothesis marked tested by a
                    # wait that took no reading is one a later incident is taught to
                    # try last.
                    judged=False,
                    performed=True
                )

            # Left where it is, carrying what would put it back. Undoing it here
            # would be a second opinion about a decision the withdrawal makes once,
            # for every action the incident took and only where nobody else has
            # been in there since Argus wrote.
            case Verdict.STOPPED:
                return Outcome(
                    verdict=Verdict.STOPPED,
                    left_behind_known=True,
                    detail=f"{performed.said}, and {settled.because}",
                    undo_descriptor=performed.undo_descriptor,
                    # Nothing was judged here either, whatever the wait read before
                    # the stop, and saying so rather than leaving the walk to
                    # recognise the word is what lets one fact decide the
                    # candidate's row instead of a list of verdicts that has to be
                    # kept in step with this one.
                    judged=False,
                    performed=True
                )

            case Verdict.REFUTED:
                # Told before anything is done about it, and before anybody is
                # asked whether it is still wanted: a worker that dies from here on
                # leaves a change owed back, said why, rather than one to watch
                # again.
                if performed.undo_descriptor is not None:
                    put_back_owed(settled.because)

                return self.settle(action.action_type, performed, settled.because,
                                   still_wanted=waiting_on.still_wanted)

            case _:
                assert_never(verdict)

    def settle(self,
               action_type: ActionType,
               performed: Performed,
               because: str,
               /,
               *,
               still_wanted: StillWanted) -> Outcome:
        """Puts back a change the watch refuted, and says what came of it - the
        attempt from the moment its refutation was recorded as owed back.

        Its own entry point because a walk resumed after the one that refuted the
        change died holds a change already judged: it puts it back, and does not
        watch it again. `because` is what the watch found, as the watch said it.
        It waits on nothing, so of the incident it takes `still_wanted` alone.

        Asked once more whether anybody still wants it, immediately before the
        put-back - it is a change to the world, and the walk asks before every
        one. Where a person has ended the incident the verdict the watch reached
        stands, refuted and judged, and nothing is put back: the outcome carries
        the change so a withdrawal's unwinding puts it back, and says it was not.
        A refutation with nothing to put back asks nothing, since nothing follows.
        """
        undo_descriptor = performed.undo_descriptor

        if undo_descriptor is not None and not still_wanted():
            logger.info("refuted change not put back, incident no longer wanted")

            return Outcome(
                verdict=Verdict.REFUTED,
                left_behind_known=True,
                judged=True,
                performed=True,
                because=because,
                # No undo answered, so there is no subject of one to quote: the
                # kind's words for the change already say what it was done to.
                detail=f"{performed.said}, but {because}, and it {_NOT_PUT_BACK}",
                undo_descriptor=undo_descriptor,
                undone=None,
                undone_detail=_NOT_PUT_BACK
            )

        return _undone(performed, self.undo, self.undoing_kinds, action_type, because)

    def _what_is_left_of_it_put_back(self,
                                     action_type: ActionType,
                                     performed: Performed,
                                     because: str,
                                     /,
                                     *,
                                     still_wanted: StillWanted) -> Outcome:
        """What a change taken back before it was in force comes to: escalated without a
        verdict, with whatever Argus stopped for it running again.

        The change itself is gone, so nothing of it is left to judge or to leave standing
        for a person. What it was made under is not gone: an application whose sync was
        stopped for it receives nothing anybody ships. The undo asks before it writes, as
        every undo does, so a count somebody set is left as they set it, with the sync
        still stopped, and is said so.

        Whether anybody still wants it is asked first, as `settle` asks it: where a person
        ended the incident nothing is put back, and the change is carried for a
        withdrawal's unwinding. Nothing is told as owed back. A walk resumed in between
        watches again, finds the change taken back again, and comes here.
        """
        undo_descriptor = performed.undo_descriptor
        detail = f"{performed.said}, and {because}"
        undone_detail = None
        attempt = None

        if undo_descriptor is not None and not still_wanted():
            logger.info("what was left of a change was not put back, incident no longer wanted")
            detail, undone_detail = f"{detail}, and it {_NOT_PUT_BACK}", _NOT_PUT_BACK
        elif undo_descriptor is not None:
            attempt = self.undo(undo_descriptor)
            _what_a_person_has_to_decide_logged(attempt, action_type)
            detail, undone_detail = (f"{detail}; [{attempt.subject}] {attempt.detail}",
                                     attempt.detail)

        return Outcome(
            verdict=Verdict.ESCALATED,
            left_behind_known=True,
            detail=detail,
            undo_descriptor=undo_descriptor,
            judged=False,
            performed=True,
            undone=None if attempt is None else attempt.outcome,
            undone_detail=undone_detail,
            reconciliation_put_back=(None if attempt is None
                                     else attempt.reconciliation_put_back)
        )

    def whether_it_was_made(self,
                            action: Action,
                            planned: Planned[Any],
                            /,
                            *,
                            change_made: ChangeMade
                            ) -> Made[Any] | NotMade[Any] | Outcome | NobodyCanSay:
        """Whether the claim's change on `planned` was made, for a walk resumed
        after the worker that claimed it died - the first question it asks of a
        claimed row, before anything else, so a change found made is never
        recorded as one not taken.

        Made, with when, and not made, with what of the claim's is out there all
        the same, are the tier's answers, and are answered as they came: the walk
        records one as made and carries on, and takes the action on the other as a
        live walk would. Neither is told to `change_made` - a made answer is the
        walk's to record from the answer itself, and told here too it would be
        recorded twice.

        Somebody's change since the plan is the write's own refusal, since the
        read is the write's rule without the write, and is answered as `take`
        answers it - the same outcome, and the change told as made where this
        claim's own change had landed. Anything else the read raised is nobody can
        say, in the tier's own words, carrying what the refusal said it left - a
        suspension of the claim's a refusal found standing - and whether that is
        the whole of it is not read: a read that could not tell whether the change
        was made has not said it was not. A lost run raises, and so does a write tier
        that was not there: the claim keeps its plan, and a later try of the run asks
        again. Writes nothing.
        """
        try:
            return self.undoing_kinds(planned.descriptor).whether_it_was_made(planned,
                                                                              self.writes)
        except WriteTierUnreachable:
            raise
        except Exception as error:
            if _overtaken(error):
                if error.performed:
                    change_made(error.undo_descriptor)

                return _changed_since(error, self.kinds(action).intent(action))

            # Every other way the read can fail to answer means the same thing to the
            # walk: nobody can say. Narrowing this to the transport's own exceptions
            # would let a change in the client's vocabulary turn "could not ask" into
            # a crash inside a resumed walk.
            logger.warning("whether a claim's change was made could not be read",
                           exc_info=error, extra={"action_type": action.action_type})

            return NobodyCanSay(
                because=said_in_its_words(error),
                left_behind=error.undo_descriptor if isinstance(error, ChangeRefused) else None
            )

    def still_argus_s(self,
                      planned: Planned[Any] | None,
                      descriptor: UndoDescriptor,
                      /) -> ChangeFound:
        """Whether the change `descriptor` records, made from `planned`, is still
        as Argus left it (`mitigation.kinds.still_argus_s`) - what is asked before
        a verdict is drawn on it, and by a walk resumed after the worker that made
        the change died before it watches it. Writes nothing."""
        return still_argus_s(planned, descriptor, writes=self.writes,
                             undoing_kinds=self.undoing_kinds)


def stopped_before_it_was_taken() -> Outcome:
    """What an attempt comes to where a person ended the incident before the
    action was taken: stopped, with nothing done, judged or left behind.

    One answer for the two places that ask before anything is taken - the last
    question before the write, and the walk's before it records a plan the
    tier refused - so the incident a person ended reads the same whichever of
    the two noticed.
    """
    return Outcome(
        verdict=Verdict.STOPPED,
        left_behind_known=True,
        detail="a person ended the incident before the action was taken",
        undo_descriptor=None,
        judged=False,
        performed=False
    )


def _no_longer_argus_s_alone(performed: Performed,
                             because: str,
                             why: str,
                             *,
                             changed_since: bool) -> Outcome:
    """What a watched change comes to where it is not known to have stood through the
    wait: escalated without a verdict, `because` being what the watch found and
    `why` what stops it being put down to this change.

    Nothing is put back, and the way back is kept. One changed since is recorded as
    left as found, unless Argus stopped a sync to make it: whether that is still
    stopped was not asked, so it stays open for a withdrawal to ask, as does one
    nobody could say still stands.
    """
    nothing_else_is_left = whose_sync_is_stopped_for(performed.undo_descriptor) is None
    left_as_found = changed_since and nothing_else_is_left

    logger.warning("a watched change is not known to stand as it was left")

    return Outcome(
        verdict=Verdict.ESCALATED,
        left_behind_known=True,
        detail=f"{performed.said}, but {why} - when the wait ended, {because}",
        undo_descriptor=performed.undo_descriptor,
        judged=False,
        performed=True,
        undone=Undone.LEFT_AS_FOUND if left_as_found else None,
        undone_detail=why if left_as_found else None
    )


def _the_cause_is_not_established(performed: Performed,
                                  because: str,
                                  beside: WhatElseChanged) -> Outcome:
    """What a recovery comes to where somebody else changed something on the service
    during the wait: escalated without a verdict, both changes named.

    Argus's change is left in place with its way back, and which of the two to keep is a
    person's to decide. Unjudged, so no fix is asked for the candidate and no later
    incident is told that the change worked.
    """
    logger.warning("a recovery is not put down to a change, another was made beside it")

    return Outcome(
        verdict=Verdict.ESCALATED,
        left_behind_known=True,
        detail=f"{performed.said} and {because}, but what brought the service back is not "
               f"established: during the wait somebody else made another change - "
               f"{in_words(beside.changes)}{_what_went_unread(beside)}",
        undo_descriptor=performed.undo_descriptor,
        judged=False,
        performed=True
    )


def _what_went_unread(beside: WhatElseChanged) -> str:
    """What a sentence about a recovery ends with where a history went unread, and
    nothing where both were read."""
    if not beside.unread:
        return ""

    return (f" - whether anything else was changed during the wait is not known: "
            f"{'; '.join(beside.unread)}")


def _overtaken(error: Exception) -> TypeIs[ChangeRefused]:
    """Whether a failure is the tier's refusal of a change somebody else made
    since the plan."""
    return isinstance(error, ChangeRefused) and error.kind is ChangeRefusalKind.CHANGED_SINCE


def _changed_since(changed: ChangeRefused, intent: str) -> Outcome:
    """What an action refused because somebody else has changed the service since
    it was planned comes to: escalated, without a verdict.

    Somebody is acting on the service now, and Argus hands it to a person rather
    than act beside them. Not `NOT_ATTEMPTED`, which would have the walk try its
    next candidate on a service somebody else is changing; and not `REFUTED`,
    since nothing was tested. Nothing was watched, and nothing is put back -
    whatever is out there is no longer Argus's change alone.

    Two records, told apart by whether this claim's own change had landed before
    somebody overtook it, which the tier says outright. Landed, the action was
    performed and the change is carried as made, with what puts it back. Not
    landed, it was not performed - and what it carries is what this claim's
    marks show an earlier asking of it left, a suspension standing, which the
    row this outcome writes is the only record of.
    """
    words = said_in_its_words(changed)

    logger.warning("the service was changed since the action was planned",
                   extra={"performed": changed.performed})

    if changed.performed:
        return Outcome(
            verdict=Verdict.ESCALATED,
            left_behind_known=True,
            detail=f"the change to {intent} landed, and was overtaken since - {words}",
            undo_descriptor=changed.undo_descriptor,
            judged=False,
            performed=True
        )

    return Outcome(
        verdict=Verdict.ESCALATED,
        left_behind_known=True,
        detail=f"did not {intent} - {words}",
        not_performed_because=words,
        undo_descriptor=changed.undo_descriptor,
        judged=False,
        performed=False
    )


def _not_performed(error: Exception,
                   intent: str,
                   action_type: ActionType,
                   *,
                   could_have_written: bool) -> Outcome:
    """What an action that was refused, or failed, before it was performed
    comes to - at its plan or at its write.

    One reading for both, because the refusals are the same refusals: the
    bounds that refused a write refuse its plan now, and the walk reads them
    exactly as it read the write's. What differs is what the failure can have
    left: `could_have_written` is false at a plan, which changes nothing however
    far it got - so what it left is known, and is nothing, whatever the tier
    said or failed to say.
    """
    words = said_in_its_words(error)

    if isinstance(error, ChangeRefused) and error.kind is ChangeRefusalKind.EXHAUSTED:
        # Asked before the broader cases below, and the order is the whole of
        # it: an exhausted action is a refusal like any other, so a broader
        # case reached first would swallow it into an escalation and this
        # branch would never run.
        #
        # Not `ESCALATED`, because nothing is wrong: the tier was reached, it
        # answered, and its answer is that this action has nowhere left to go - a
        # deployment already at the most replicas Argus may ask for, an
        # autoscaler whose floor already meets its ceiling. Escalating here ends
        # the walk over a bound, and an incident whose next candidate is a flag
        # Argus could revert in seconds reaches a human for no reason.
        #
        # Not `REFUTED` either, which is the trap worth naming: that says the
        # explanation was tested and did not hold, and nothing was tested. A
        # record carrying it would have the postmortem report that the evidence
        # ruled a cause out when nothing ruled it out.
        return Outcome(
            verdict=Verdict.NOT_ATTEMPTED,
            left_behind_known=True,
            detail=f"did not {intent} - {words}",
            not_performed_because=words,
            # The same thing the paragraph above says in words, said where the
            # candidate's row can read it: nothing was tested, so nothing about
            # this explanation may be recorded as having been.
            judged=False,
            performed=False
        )

    if isinstance(error, ChangeRefused) and error.kind is ChangeRefusalKind.PLATFORM_UNREACHABLE:
        # Asked before the broad case for the reason the exhausted action is:
        # this is a refusal too.
        #
        # Not `ESCALATED`, because Argus has not run out of moves - it has run out of
        # *this platform's* moves. Most generic mitigations act through the deployment
        # platform, so one that is not answering has taken all of those away at once and
        # left the rest; escalating here ends a walk whose next candidate is a flag
        # revert on a provider that is still answering.
        #
        # Not `NOT_ATTEMPTED`, which is the distinction worth holding: that says
        # the tier answered and had nowhere left to go - a deployment already at
        # its cap, a floor already at its ceiling - where this says nothing was
        # there to answer. A record carrying it would report a bound that was
        # never reached.
        logger.warning("platform unreachable",
                       extra={"action_type": action_type, "failure": words})

        # Carries what the action left behind, where it left anything. Every
        # action through the deployment platform but a restart suspends its
        # reconciliation before doing what it was asked, so a platform lost
        # after that point leaves an application un-reconciled - and the row
        # this outcome writes is the only record of it. `None` on the ordinary
        # failure, which is the platform going before the first write, and
        # always at a plan.
        return Outcome(
            verdict=Verdict.PLATFORM_UNREACHABLE,
            # Known, as every platform-unreachable refusal is: one that may
            # have changed more than it carries is never refused as this.
            left_behind_known=error.left_behind_known or not could_have_written,
            detail=f"did not {intent} - {words}",
            not_performed_because=words,
            undo_descriptor=error.undo_descriptor if could_have_written else None,
            # The action was not taken, so the service was never watched for it.
            # The candidate is passed over on this walk and the platform is what
            # explains why - and it must be a candidate still worth trying when
            # the platform comes back, not one the record says was ruled out.
            judged=False,
            performed=False
        )

    logger.warning("action could not be performed", exc_info=error,
                   extra={"action_type": action_type})

    # What the tier said it left, where a tier said anything. A refusal can
    # follow a change - a rollback refused after the sync was suspended - and
    # the row this outcome writes is the only record of it. Anything that is not
    # a tool's answer said nothing about the estate, so nothing about it is
    # known - unless nothing could have been written, which is what a plan is.
    told = error if isinstance(error, ChangeRefused) and could_have_written else None

    return Outcome(
        verdict=Verdict.ESCALATED,
        left_behind_known=(
            told.left_behind_known if told is not None else not could_have_written
        ),
        detail=f"could not {intent}: {words}",
        not_performed_because=words,
        undo_descriptor=told.undo_descriptor if told is not None else None,
        # Nothing was performed and so nothing was watched. This is the broadest
        # of the three and the one most likely to be reached by something nobody
        # foresaw, which is the best reason for it to say what it knows rather
        # than let the verdict be read for it.
        judged=False,
        performed=False
    )


def _why_nothing_was_put_back(action_type: ActionType) -> str:
    """Why a refuted action of this kind left nothing behind it.

    Two sentences for one absent descriptor, because the absence means two
    things. A restart changed nothing that outlives it, so there was never
    anything to put back and nothing was given up by not trying. A discard
    changed something real - figures are gone from the store - and still owes
    no undo, because what it removed was a copy of records it never touched
    and writing them back would recreate the incident.

    Said the wrong way round, the second reads as the first: a reader deciding
    whether to go and look at the cache would be told Argus had never been in
    it. That is the one sentence this must not produce.
    """
    if changes_something_persistent(action_type):
        return "no undo was owed"

    return "there was nothing to put back"


def _undone(performed: Performed,
            undo: UndoChange,
            undoing_kinds: UndoingKindOf,
            action_type: ActionType,
            because: str) -> Outcome:
    """Puts a refuted action back, and says so as a verdict.

    A refuted action was taken on a hypothesis the evidence has not borne out,
    so leaving its change in place would mean production state was altered for
    a cause that was not the cause, with nobody told.

    An action that left nothing behind is refuted with nothing to undo, and the
    account says so. Not "the undo failed" and not silence: a restart that did
    not help is a hypothesis refuted cleanly, and a reader has to be able to
    tell that from a flag Argus could not put back.

    `action_type` is here because that is two situations rather than one, and
    the descriptor cannot tell them apart - it is absent in both. A restart
    changed nothing that outlives it; a discard changed something real and owes
    nothing back. Taken as a parameter rather than carried on `Performed`,
    which says deliberately that the kind lives on the row the action was
    written to.

    `undoing_kinds` is which kind ends the sentence for a change that really
    was put back, since a flag is put back *on* and a deployment *to* a revision.

    The undo itself is `undo_change`; what this adds is what a *verdict* is
    made of. A change left as found is still a refutation - the wait found
    against it, which is what the verdict is about - while a change nobody
    could account for escalates, because an environment Argus cannot describe
    is precisely what a human needs paging for. So does a change left
    standing: somebody made the subject theirs while the reconciliation Argus
    suspended still stands, and whether to resume it over them is a person's
    to decide.

    `because` is what the verification wait judged, said as it said it: the
    rule still firing, the service still at the incident's level, more of its
    requests failing than before the change, or a window that never showed the
    incident at all. Four findings that point a reader four different ways, so
    no branch writes one sentence over all of them.
    """
    taken = performed.said
    undo_descriptor = performed.undo_descriptor

    if undo_descriptor is None:
        return Outcome(
            verdict=Verdict.REFUTED,
            left_behind_known=True,
            judged=True,
            performed=True,
            because=because,
            detail=(
                f"{taken}, but {because}, and "
                f"{_why_nothing_was_put_back(action_type)}"
            )
        )

    attempt = undo(undo_descriptor)
    verdict, what_became_of_it = _what_the_put_back_came_to(
        attempt, undo_descriptor, undoing_kinds, action_type
    )

    return Outcome(
        verdict=verdict,
        left_behind_known=True,
        judged=True,
        performed=True,
        because=because,
        detail=f"{taken}, but {because}, {what_became_of_it}",
        undo_descriptor=undo_descriptor,
        undone=attempt.outcome,
        undone_detail=attempt.detail,
        reconciliation_put_back=attempt.reconciliation_put_back
    )


def _what_the_put_back_came_to(attempt: UndoAttempt,
                               undo_descriptor: UndoDescriptor,
                               undoing_kinds: UndoingKindOf,
                               action_type: ActionType) -> tuple[Verdict, str]:
    """The verdict on a refuted action whose change `attempt` tried to put back, and how
    the sentence that says so ends."""
    in_its_own_words = f"and [{attempt.subject}] {attempt.detail}"
    _what_a_person_has_to_decide_logged(attempt, action_type)

    # Matched exhaustively rather than tested two at a time with a fallthrough,
    # and the difference is what the unnamed case meant. "Anything else" here
    # was the restore's sentence - *so it was put back* - so an outcome added later
    # would have been reported as a change that was written back, which is the
    # one claim an account must never make falsely. `assert_never` turns that
    # into a type error against a member nobody has added yet, before anything
    # runs.
    match attempt.outcome:
        case Undone.NOT_ESTABLISHED:
            return Verdict.ESCALATED, in_its_own_words
        case Undone.LEFT_STANDING:
            # Not a refutation, though the wait found against the change.
            # The subject was changed since, while the reconciliation Argus
            # suspended still stands, and resuming it would overwrite that -
            # so a refutation would close the attempt with Argus's suspension
            # in place and nobody asked about it. A person decides it.
            return Verdict.ESCALATED, in_its_own_words
        case Undone.LEFT_AS_FOUND:
            return Verdict.REFUTED, in_its_own_words
        case Undone.RESTORED:
            # The undo's own telling where it gave one: the kind's ending is how
            # a change of its kind is usually put back, and not every put-back
            # is - a count left to an autoscaler was put back to no count.
            told = (
                attempt.said_as
                if attempt.said_as is not None
                else f"it was put back "
                     f"{undoing_kinds(undo_descriptor).put_back_as(undo_descriptor)}"
            )

            return Verdict.REFUTED, f"so {told}"
        case Undone.NO_UNDO_WAS_OWED:
            # Reached by nothing today: this is what an *unwind* reports, for a
            # discard or for a change it asked after and did not find.
            # A discard records no descriptor, so its refutation is said before
            # anything is put back, and a change judged here was made. Answered
            # rather than excluded because the alternative is a narrowing
            # nothing in the types supports - `undo_change` returns an
            # `UndoAttempt`, and every member is a value it may legally carry.
            # The answer is the one the absent-descriptor case gives,
            # so a kind that ever does both says one thing twice.
            return Verdict.REFUTED, f"and {_why_nothing_was_put_back(action_type)}"

    assert_never(attempt.outcome)


def _what_a_person_has_to_decide_logged(attempt: UndoAttempt, action_type: ActionType) -> None:
    """Says as an error an undo that left something of Argus's in place, and nothing of
    any other: what is left is a person's to look at whatever the change came to."""
    match attempt.outcome:
        case Undone.NOT_ESTABLISHED:
            said = "change could not be put back"
        case Undone.LEFT_STANDING:
            said = "change left standing"
        case Undone.LEFT_AS_FOUND | Undone.RESTORED | Undone.NO_UNDO_WAS_OWED:
            return
        case _:
            assert_never(attempt.outcome)

    logger.error(said, extra={"action_type": action_type, "subject": attempt.subject,
                              "detail": attempt.detail})

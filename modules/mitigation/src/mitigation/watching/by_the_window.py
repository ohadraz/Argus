"""A change judged by the service's own minutes: whether they came back to where they stood
before the incident.
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Final

from anomaly import (
    AnomalyThresholds,
    a_new_process_serves_since,
    could_hide_an_incident,
    find_onset,
    find_recovery,
    has_a_departure_in_it,
    has_a_reading_since,
    has_been_clear_since,
    has_recovered_in_part_since,
    has_recovered_since,
    has_too_little_calm_before,
    its_calm_was_read,
    minutes_to_wait_for_a_recovery,
    persists_above_its_calm,
    rises_above_its_calm,
)
from core import the_minute, to_iso
from evidence_contract import THE_MEMORY_WENT_UNREAD, MetricBucket, memory_was_read_throughout
from incident_events import RecoveryChecked
from mitigation_contract import RESTART_SERVICE, the_kind

from mitigation.actions import Verdict
from mitigation.watching.settled import ENDED_DURING_THE_WAIT, MISSING, THE_METRICS, Settled
from mitigation.watching.wait import Wait

logger = logging.getLogger(__name__)

# What a blind spot's confirmation adds where the minutes it came back to depart
# from the service's baseline: a finding of its own, beside a verdict it does not
# change (spec: unreadable-service-recovery).
_THE_RETURNED_MINUTES_DEPART: Final = (
    ", and the minutes it came back with depart from the service's baseline - a "
    "finding of their own, which this verdict does not judge"
)

# What a wait settles as where the service was read before the deadline and
# could not be read from it on, for as long as a read may go unanswered.
# `ESCALATED`, not `REFUTED`: a look that landed before the deadline could have
# confirmed a recovery, but none was late enough to rule one out.
_NOT_READ_SINCE_THE_DEADLINE: Final = Settled(
    Verdict.ESCALATED,
    "the service could not be read once the time allowed had run out, and every "
    "look before then was too early to rule a recovery out - so nothing was "
    "measured either way"
)

# What a wait settles as where the metrics cannot say what the change did, though
# the service was read throughout. `ESCALATED`, not `REFUTED`, in each: refuting
# strikes the explanation off and puts the change back, and none of these windows
# holds the evidence that would take.
#
# Too little of the window is from before the incident to say what is usual, and
# the incident is half of it or more: it has pushed the calm out, or the metrics
# began not long before it did.
_NOTHING_LEFT_TO_COMPARE_WITH: Final = Settled(
    Verdict.ESCALATED,
    "the metrics hold too few minutes from before the incident began to say what "
    "is usual for this service - so whether the change helped could not be told"
)

# The metrics showed the incident when it was dated, and no longer do.
_THE_INCIDENT_IS_LOST_FROM_THE_WINDOW: Final = Settled(
    Verdict.ESCALATED,
    "the metrics showed this incident when it was investigated, and nothing in "
    "the minutes read now stands out from the rest - so whether the change "
    "helped could not be told"
)

# Something moved, and none of it above where the service stood before the
# incident: that stretch was itself unsettled.
_AS_UNSETTLED_BEFORE_THE_INCIDENT: Final = Settled(
    Verdict.ESCALATED,
    "the service was as unsettled in the minutes before the incident as it has "
    "been during it, so there was no usual level to compare with - and whether "
    "the change helped could not be told"
)

# Nothing departed, on a service whose error rate moves so far by itself - for want of
# requests, mostly - that a fault need not have.
_AN_INCIDENT_COULD_BE_HIDDEN: Final = Settled(
    Verdict.ESCALATED,
    "the service's error rate moves too far by itself, from one minute to the next, "
    "to show whether it was failing - so whether the change helped could not be told"
)

# Every minute since the change was clear, and an incident still going on this
# service would show as many by luck.
_CLEAR_FOR_TOO_FEW_MINUTES: Final = Settled(
    Verdict.ESCALATED,
    "every minute since the change was clear, but there were too few of them to "
    "tell a recovery from luck when the verification wait ran out - so whether "
    "the change ended the incident could not be told"
)

# Part of what was wrong went with the change, and part has not. What has not may
# be the incident going on or the level this service now runs at, and the two look
# the same in a window.
_ONLY_PART_CAME_BACK: Final = Settled(
    Verdict.ESCALATED,
    "part of what was wrong cleared once the change was made, and part was still "
    "above its usual level when the verification wait ran out - so whether the "
    "change ended the incident could not be told"
)


@dataclass
class ByTheWindow:
    """Judges a change by the service's own minutes: whether the readings came back, the
    action's receipt answers, or the service left the incident's level."""

    wait: Wait
    # Whether the service was ever actually looked at. What running out of time
    # means depends entirely on it: a window that ran out having read the shop
    # and found it still bad is a refutation, and a window that ran out having
    # read nothing is not a verdict at all.
    anything_was_read: bool = False
    # Whether this incident's own minutes were ever published, which decides whether
    # their coming back is the answer, or the level they came back at. `None` until a
    # read answers, because it is measured from a window rather than declared by a
    # caller.
    the_sight_was_absent: bool | None = None
    # Whether the wait, measured off the first window that answered, is still to
    # be said - which it is before the first verdict read off the minutes it
    # names, and not at all where that look settles on no minute.
    the_wait_is_owed: bool = False

    @property
    def onset(self) -> datetime | None:
        """The minute the alert stated, where it stated one."""
        return self.wait.watched.waiting_on.onset

    @property
    def the_metrics_dated_it(self) -> bool:
        """Whether the incident's minute was measured, and so whether a level
        moved in it: the other grades say no judged series did."""
        incident_began = self.wait.watched.waiting_on.incident_began

        return incident_began is not None and incident_began.how_known.is_from_the_metrics

    def a_look(self,
               asked_at: datetime,
               buckets: list[MetricBucket] | None, /) -> Settled | None:
        """What one look settles where the levels judge - a window that never
        departed, a receipt, readings returning: a verdict, or `None` while a
        look is still owed. `buckets` is `None` where the window could not be
        read."""
        if buckets is None:
            return self._after_an_unanswered_read(asked_at)

        if not self.anything_was_read:
            self._measure_the_first_window(buckets)

        self.anything_was_read = True

        return self._judged_by_the_window(asked_at, buckets)

    def is_read_beside_the_rule(self, buckets: list[MetricBucket]) -> None:
        """Keeps what a window read while the rule judges says once and for all: that the
        service was read, and whether its minutes were. The wait's length and its line
        are the rule's, so neither is measured off it."""
        self.anything_was_read = True
        self._measure_the_sight(buckets)

    def _after_an_unanswered_read(self, asked_at: datetime) -> Settled | None:
        """What a look whose window could not be read settles, where the
        levels judge: no verdict, or `None` while a look is still owed.

        The deadline still decides, and it is held to the moment this look was
        asked, as an answered one is. A failure asked for in time is owed the
        look after it, as a late answer would have been."""
        # What it decides, though, is not `REFUTED` where nothing was ever
        # read. That word means the explanation was tested and did not hold,
        # and acting on it undoes the change and strikes the candidate off -
        # so a mitigation that worked would be reversed, the service broken
        # again, and the cause that was right removed from the list, on a
        # measurement nobody took. Both times this was seen against the real
        # stack the service had in fact recovered. `ESCALATED` is the member
        # that already means no verdict was reached at all, and the one this
        # is: Argus cannot say, so a person is asked.
        if asked_at >= self.wait.deadline and not self.anything_was_read:
            logger.warning("nothing was measured before the deadline",
                           extra={MISSING: THE_METRICS})

            return Settled(
                Verdict.ESCALATED,
                "the service could not be read once before the time "
                "allowed ran out - so nothing was measured either way"
            )

        # Nor where the service was read, but only before the deadline. Each
        # of those looks could have confirmed a recovery, and none that did
        # not was late enough to rule one out - so refuting on the last of
        # them judged the change on minutes it had not had. The look owed is one
        # from the deadline on, and it is asked again until one lands or a
        # read has gone unanswered as long as one may.
        if not self.wait.a_look_is_still_owed_at(asked_at):
            logger.warning("nothing was measured after the deadline",
                           extra={MISSING: THE_METRICS})

            return _NOT_READ_SINCE_THE_DEADLINE

        return None

    def _measure_the_first_window(self, buckets: list[MetricBucket]) -> None:
        """How long the wait lasts, read off the first window to come back,
        and that the wait is owed its line - settling nothing, so the same
        look goes on to be judged."""
        # The first window to come back is what says how long this wait
        # lasts, and it says it once. Re-derived on every pass it would be a
        # moving deadline: a service still flapping extends the rhythm it is
        # being judged by, so the wait would grow for exactly as long as the
        # service kept misbehaving and the verdict would never be reached.
        self.wait.watch_until = _when_a_recovery_would_have_shown(
            self.wait.first_minute_begins, buckets, self.wait.using.thresholds,
            reporting_lag_minutes=self.wait.using.reporting_lag_minutes,
            onset=self.wait.began
        )

        # Measured here rather than before the first read, because the
        # figure is measured off that window: said earlier it would be a
        # guess, and the page and the Slack line both say it aloud. A wait
        # whose reads never answer therefore announces nothing - what the
        # page carries then is a line per unanswered read, which is the same
        # thing this was there to prevent.
        #
        # Owed rather than said, and said before the first verdict read off
        # the minutes it names. The receipt and a window that never departed
        # settle this same pass on no minute at all, and announced before
        # them the page said "Waiting ... up to 104s" and gave the verdict
        # 44 ms later.
        self.the_wait_is_owed = True

    def _say_the_wait_if_owed(self) -> None:
        """The wait's line, said before the first verdict read off the minutes it names,
        and once."""
        if not self.the_wait_is_owed:
            return

        self.wait.say_the_wait(until_read_again=self.the_sight_was_absent is True)
        self.the_wait_is_owed = False

    def _judged_by_the_window(self,
                              asked_at: datetime,
                              buckets: list[MetricBucket]) -> Settled | None:
        """What one look settles where the window judges: a verdict, or
        `None` while the service is still to be read again."""
        self._measure_the_sight(buckets)

        if self.the_sight_was_absent and has_a_reading_since(
            buckets, self.wait.first_minute_begins
        ):
            return self._the_sight_came_back(buckets)

        # Asked ahead of everything the window says of the incident, since none of it
        # is about this: a failure that began with the change has no level the incident
        # held, and a window that lost the incident still holds the failure.
        failing_more_for = self.wait.minutes_failing_more(buckets)

        if failing_more_for:
            self._say_the_wait_if_owed()

            return self.wait.judged_by_what_fails_since(asked_at, buckets, failing_more_for)

        settled = self._settled_without_a_level_to_judge(buckets)

        if settled is not None:
            return settled

        return self._judged_by_the_level(asked_at, buckets)

    def _measure_the_sight(self, buckets: list[MetricBucket]) -> None:
        """Whether this incident's own minutes were published, off the first window that
        answered.

        Measured once and not revisited: the span it asks about ended when the action was
        taken, so a later pass would be answering about a window the action itself has
        already changed. Ended at the minute the action is dated from rather than the one
        it arrived in: a write's answer can come back in the minute after the service
        acted, and the service restores its rows from its own minute."""
        if self.the_sight_was_absent is None:
            self.the_sight_was_absent = _nothing_was_seen_between(
                buckets, self.onset, self.wait.acted_in
            )

    def _the_sight_came_back(self, buckets: list[MetricBucket]) -> Settled:
        """What the look that saw a blind spot's rows return settles."""
        self._say_the_wait_if_owed()

        # The look that saw the rows back, said as every other look is: left
        # unsaid, the page went from "no new minute read yet" straight to the
        # verdict, and nothing recorded which minute came back. Dated by the
        # first row after the onset rather than by the minute the verdict is
        # read from - the rows returning is a fact about the service, and
        # where the action restored them that is the minute it fell inside.
        if self.onset is not None:
            self.wait.narrator.say(
                RecoveryChecked,
                incident_id=self.wait.narrator.incident_id,
                minute=to_iso(self.wait.first_minute_begins),
                recovered=True,
                recovered_minute=to_iso(min(
                    bucket.bucket_id for bucket in buckets
                    if bucket.bucket_id >= the_minute(self.onset)
                )),
                read_again=True
            )

        # Confirmed whatever level the minutes came back at, since what was
        # mitigated was the blindness - but a departure among them is said
        # beside the verdict rather than swallowed. Nobody could see those
        # minutes before, so this walk is the first to, and a verdict silent
        # about them would close the incident on a service still unwell.
        # Asked of the departure's own minute, so a wobble before the
        # incident began is not reported as what the sight came back to.
        departed_at = find_onset(buckets, self.wait.using.thresholds)
        returned_unwell = (departed_at is not None and self.onset is not None
                           and departed_at >= the_minute(self.onset))

        return Settled(
            Verdict.CONFIRMED,
            "the service could be read again"
            + (_THE_RETURNED_MINUTES_DEPART if returned_unwell else "")
        )

    def _settled_without_a_level_to_judge(self,
                                          buckets: list[MetricBucket]) -> Settled | None:
        """What a window settles that holds no level to judge the change by - or `None`
        where it holds one, or where the rows are still to return.

        Too little calm to compare with is asked whether or not a level departed. Where one
        did and none is above its calm, that is "as unsettled before" of a figure whose calm
        was read, and too little of it otherwise. The rest is asked only where none did."""
        # What the rules below are measured against, and asked once because it
        # is one fact about one window. A departure is what makes a recovery
        # measurable at all: `has_recovered_since` reports every minute of a
        # window without one as recovered - true of the minutes, and silent about
        # whether anything was ever wrong - so acting on that alone confirms
        # whatever was just done on the strength of a window that was never
        # evidence of anything.
        #
        # Asked by the onset's rule and of the calm before the incident, since
        # each misses what the other sees: the first takes its calm from the
        # whole window and finds nothing in one the incident fills, and the
        # second counts no run still too short to be a state.
        departed_by_the_onsets_rule = has_a_departure_in_it(buckets, self.wait.using.thresholds)
        departed = (departed_by_the_onsets_rule
                    or persists_above_its_calm(buckets, self.wait.using.thresholds,
                                               self.wait.began))

        # An action that answers with what it changed is settled by its own
        # answer wherever the window holds no departure to judge it by - and it
        # holds none whether the series were flat or nobody published them at
        # all. The two are one state as far as a receipt is concerned: there is
        # no level to come back down, so a count of what is gone from the store
        # is the only evidence there will ever be.
        #
        # Asked without regard to `the_sight_was_absent`, which is what this
        # answers for. That measurement exists to keep a blind spot from being
        # refuted before its rows return, and it is the right question for a kind
        # whose verdict a level has to carry. For a kind carrying its own, it
        # withheld the one confirmation available: an incident moving no series
        # publishes no minutes between its onset and the action, so the sight
        # reads as absent for a fully observed service and the receipt was never
        # reached. Not asked where a series *did* depart, though - a discard that
        # left the service failing is an explanation the evidence has not borne
        # out, like any other. That one goes past the refutation below as well,
        # whose question is also whether anything departed, and is judged on
        # levels by the recovery check and the deadline: confirmed if the level
        # came down, refuted when the time runs out, exactly as every other kind
        # is.
        #
        # Nor for an incident the metrics dated: a level moved in that one, and a
        # receipt says nothing about a level - so a window that no longer shows
        # the move has lost it, which is asked below.
        if (not departed and not self.the_metrics_dated_it
                and the_kind(self.wait.watched.action.action_type).reports_what_it_changed):
            return Settled(
                Verdict.CONFIRMED,
                "the store reported what it removed, which is the whole of "
                "what was wrong"
            )

        # An incident whose sight was absent is asked nothing below: its rows returning
        # are what answer it, and until they do there is no level to compare. A blind spot
        # holds no departure for the same reason it holds no readings, and refuting it on
        # that would refute the one incident whose window is legitimately empty, one pass
        # before the rows return and confirm it.
        if self.the_sight_was_absent:
            return None

        # Whether the window can say anything, asked at every look and not only the
        # first: it slides while the wait goes on, and the calm is what leaves it.
        if (self.wait.began is not None
                and has_too_little_calm_before(buckets, self.wait.began,
                                               self.wait.acted_in)):
            return _NOTHING_LEFT_TO_COMPARE_WITH

        if (departed_by_the_onsets_rule
                and not rises_above_its_calm(buckets, self.wait.using.thresholds, self.wait.began)):
            return (_AS_UNSETTLED_BEFORE_THE_INCIDENT
                    if its_calm_was_read(buckets, self.wait.using.thresholds, self.wait.began)
                    else _NOTHING_LEFT_TO_COMPARE_WITH)

        if departed:
            return None

        if self.the_metrics_dated_it:
            return _THE_INCIDENT_IS_LOST_FROM_THE_WINDOW

        # What reaches this point is an incident whose minutes were published,
        # never moved, and whose action does not answer for itself. For that one
        # there is no evidence left to wait for: no level departed, so none can
        # come back, and nothing the action did says otherwise. Unless the error rate
        # moves so far by itself that a fault need not have departed from it, which is
        # a person's to judge rather than a reason to undo the change.
        if could_hide_an_incident(buckets, self.wait.using.thresholds):
            return _AN_INCIDENT_COULD_BE_HIDDEN

        return Settled(
            Verdict.REFUTED,
            "nothing in this window ever departed, so there was no "
            "improvement for it to show"
            + ("" if memory_was_read_throughout(buckets) else f" - {THE_MEMORY_WENT_UNREAD}")
        )

    def _judged_by_the_level(self,
                             asked_at: datetime,
                             buckets: list[MetricBucket]) -> Settled | None:
        """What one look settles by the levels of a window: that the service came back,
        what the deadline makes of it where it did not, or `None` before that. Asked of
        a window a level departed in, and of a blind spot whose rows are still to return."""
        recovered = has_recovered_since(
            buckets, self.wait.judged_from, self.wait.using.thresholds,
            onset=self.wait.began
        )
        # Which minute the service came back at, asked only where it has come
        # back - and asked of the whole window rather than of the minutes since
        # the action. The two questions are different and only one of them is
        # about Argus: whether this action worked is judged from the action, so
        # a relapse after it refutes the action, where when the service recovered
        # is a fact about the service and is true whenever it happened. Bounding
        # the second question at the action would answer the action's own minute
        # for every service that had already come back before Argus got there,
        # which is the attribution this is recorded to make visible.
        #
        # `None` where nothing can be dated: the verdict is reached on a window
        # whose departure need not have persisted, and a window with no incident
        # in it has no recovery to report. The postmortem computes its own
        # answer where this is absent, so an undatable confirmation costs the
        # document nothing.
        came_back_at = (
            find_recovery(buckets, self.wait.using.thresholds, since=self.wait.began)
            if recovered else None
        )

        self._say_the_wait_if_owed()

        self.wait.narrator.say(
            RecoveryChecked,
            incident_id=self.wait.narrator.incident_id,
            minute=to_iso(self.wait.first_minute_begins),
            recovered=recovered,
            recovered_minute=to_iso(came_back_at) if came_back_at is not None else None,
            # Not recovered, and not still failing either: nothing since the
            # change has been read to say which.
            saw_no_minute=not any(bucket.bucket_id >= self.wait.first_minute_begins
                                  for bucket in buckets)
        )

        # Asked before the recovery is acted on, and it outranks it: an incident
        # somebody withdrew is over whichever way this minute reads, and
        # claiming a confirmation on the pass the walk was stopped would credit
        # Argus with an ending it did not reach.
        if not self.wait.still_wanted():
            return ENDED_DURING_THE_WAIT

        # What the looks judge, in their words: whether the service left the
        # incident's level - never whether it was back at a baseline, which no
        # look measures.
        if recovered:
            return Settled(
                Verdict.CONFIRMED, "the service was no longer at the incident's level"
            )

        return (
            self._settled_at_the_windows_deadline(buckets)
            if asked_at >= self.wait.deadline else None
        )

    def _settled_at_the_windows_deadline(self, buckets: list[MetricBucket]) -> Settled:
        """What a level that had not come back by the deadline says of the change."""
        judged_from = self.wait.judged_from

        if has_been_clear_since(buckets, judged_from, self.wait.using.thresholds,
                                onset=self.wait.began):
            return _CLEAR_FOR_TOO_FEW_MINUTES

        if not self._nothing_was_restarted(buckets) and has_recovered_in_part_since(
            buckets, judged_from, self.wait.using.thresholds,
            onset=self.wait.began, acted_in=self.wait.acted_in
        ):
            return _ONLY_PART_CAME_BACK

        return Settled(
            Verdict.REFUTED,
            "the service was still at the incident's level when the verification "
            "wait ran out"
        )

    def _nothing_was_restarted(self, buckets: list[MetricBucket]) -> bool:
        """Whether the change was a restart of this service and the process from before it
        is known to serve still: what came back since came back by itself. Never of a
        dependency restarted, whose process is not the one these minutes name: that it
        was replaced was seen where it was restarted."""
        return (self.wait.watched.action.action_type == RESTART_SERVICE
                and not self.wait.watched.a_dependency_was_restarted
                and not a_new_process_serves_since(
                    buckets, self.wait.first_minute_begins, self.wait.acted_in
                ))


def _when_a_recovery_would_have_shown(first_minute_begins: datetime,
                                      buckets: Sequence[MetricBucket],
                                      thresholds: AnomalyThresholds,
                                      reporting_lag_minutes: int,
                                      onset: datetime | None) -> datetime:
    """The moment past which there is nothing left to wait for.

    The clear minutes a recovery has to show, counted from the first minute that
    could be one of them, ending when the last of them has finished - and then
    reported. After that instant no further waiting can change the answer: the
    minutes that would have carried the recovery are all in the past and judged.

    Reported is the metrics source's own lag. A source that reports a minute
    only once it has ended hands over the last of them a minute after it
    finished, and a wait that stopped as it finished would refute the action
    that worked for want of a reading still on its way - which is what a
    rollback met the first time the walk read such a source.

    How many is the window's own answer rather than a setting -
    `minutes_to_wait_for_a_recovery`. The figure it replaces was a flat three
    minutes, which is wrong in both directions at once: longer than a step
    incident needs, and far short of the six clear minutes a service failing one
    minute in five has to hold still for. The second direction is the one that
    cost something, because a wait that ends before the evidence could exist
    refutes the mitigation that worked and puts it back.

    From the *beginning* of the first whole minute and not from the arrival, which
    is the one place a minute of arithmetic matters. A change in force at 11:11:00
    exactly has 11:12 as its first whole minute, and a deadline set an arrival
    plus one minute later falls at 11:12:00 - the instant that minute begins, with
    no seconds elapsed in it, which is no reading rather than a quiet one. Every
    action taken on a minute boundary would then be refuted for want of a bucket
    that could not exist yet.

    This module's arithmetic rather than `core`'s, because `core` has
    no clock: it answers in minutes, which is what a window is made of, and
    turning that into an instant needs the moment the wait started from.
    """
    return first_minute_begins + timedelta(
        minutes=(minutes_to_wait_for_a_recovery(buckets, thresholds, onset)
                 + reporting_lag_minutes)
    )


def _nothing_was_seen_between(buckets: Sequence[MetricBucket],
                              onset: datetime | None,
                              acted_in_minute: datetime) -> bool:
    """Whether the incident ran its course with none of it published.

    The minutes from the onset up to the action, asked of the readings that
    describe them. An incident anybody could watch has those minutes - they are
    what its onset was measured from - and one nobody could watch has none of
    them, which is the whole of what a monitoring blind spot is.

    `acted_in_minute` is the minute the action itself fell inside - dated from
    a moment known to come before the write was sent, never from its answer -
    and the slice stops strictly before it. That minute is aggregated over
    seconds either side of the change, so it describes neither the service
    that was failing nor the one that was fixed - and where an action restores
    the sight, it is the first minute the rows come back in. Counted as
    evidence the sight was there, it answers this question with the very thing
    the action did about it, and the incident is then judged on levels whose
    absence was the incident.

    One minute later - the first that wholly followed the change - is the
    watching window's own start, and it is the wrong end of this span for the
    same reason it is the right start of that one.

    False for an undated incident rather than unknown. An onset arrives here only
    where an alert stated one, and a stated onset is the only kind this question
    can be asked about: a measured one was derived from minutes that therefore
    exist.
    """
    if onset is None:
        return False

    return not has_a_reading_since(
        [bucket for bucket in buckets if bucket.bucket_id < acted_in_minute],
        onset
    )

"""A change judged by the rule that paged: whether it stopped firing for what the change did."""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Final, assert_never

from anomaly import find_recovery
from core import said_in_its_words, the_minute, to_iso
from evidence_contract import AlertRuleStanding, MetricBucket, ServiceUnderRule
from incident_events import RecoveryChecked, RetrievalUnanswered

from mitigation.actions import Verdict
from mitigation.watching.by_the_window import ByTheWindow
from mitigation.watching.settled import (
    ENDED_DURING_THE_WAIT,
    MISSING,
    THE_METRICS,
    THE_RULE,
    Settled,
)
from mitigation.watching.wait import Wait

logger = logging.getLogger(__name__)

# What a wait on the rule that paged settles as where the rule was read and every
# evaluation read still spanned minutes from before the change. `ESCALATED`, not
# `REFUTED`: none of them judged anything the change did, so refuting would put
# back a change that may have worked, on a measurement nobody took.
_NO_EVALUATION_SINCE_THE_CHANGE: Final = Settled(
    Verdict.ESCALATED,
    "no evaluation of the rule that fired covered only the time since the change "
    "before the time allowed ran out - so nothing was measured either way"
)

# What it settles as where an evaluation since the change was read before the
# deadline, and the rule could not be read from it on: that one was too early to rule
# the rule's stopping out.
_RULE_NOT_READ_SINCE_THE_DEADLINE: Final = Settled(
    Verdict.ESCALATED,
    "the rule that fired could not be read once the time it allows had run out, "
    "and every evaluation before then was too early to rule its stopping out - "
    "so nothing was measured either way"
)

# The rule was read, and went on answering by an evaluation from before the one its
# deadline waits for: that can confirm the change and never refute it, whatever the rule
# last measured of a service that has gone since.
_NOT_EVALUATED_BY_THE_DEADLINE: Final = Settled(
    Verdict.ESCALATED,
    "the rule that fired was not evaluated again by the end of the time it allows, and "
    "every evaluation before then was too early to rule its stopping out - so nothing "
    "was measured either way"
)

# The rule measured the service normal since the change, on what a minute of the service
# would have made a confirmation, and was firing again by its deadline. `ESCALATED`, not
# `REFUTED`: the change may have worked and something else gone wrong since.
_FIRED_AGAIN_WITH_NO_MINUTE_READ_WHILE_QUIET: Final = Settled(
    Verdict.ESCALATED,
    "the rule that fired stopped firing after the change and then fired again, and no "
    "minute of the service could be read while it was quiet - so whether the change "
    "helped could not be told"
)

# The same of a rule that found no data, where minutes of the service were read and not
# the last it would have reported by then: the change may have taken away what the rule
# counts, or the service may have been away.
_FIRED_AGAIN_AFTER_FINDING_NO_DATA: Final = Settled(
    Verdict.ESCALATED,
    "the rule that fired found no data after the change and then fired again, and "
    "whether the service was still reporting when it found none could not be told - so "
    "neither could whether the change helped"
)

# Where the rule was read and measured nothing of the service, which to say it could not
# be read would deny. The first is of the whole time since the change, whatever the rule
# measured from before it; the second, of a rule that measured the service since.
_NOTHING_MEASURED_BY_THE_RULE: Final = Settled(
    Verdict.ESCALATED,
    "the rule that fired measured nothing of the service since the change before the "
    "time allowed ran out - so nothing was measured either way"
)
_NOTHING_MEASURED_BY_THE_RULE_SINCE_THE_DEADLINE: Final = Settled(
    Verdict.ESCALATED,
    "the rule that fired measured nothing of the service once the time it allows had "
    "run out, and every evaluation before then was too early to rule its stopping out "
    "- so nothing was measured either way"
)

# The rule stopped firing for want of data, or on what it may have measured before the
# change, and no minute of the service was read either: it says the same of a service
# that came back and of one that stopped reporting.
_NO_MINUTE_SINCE_THE_CHANGE: Final = Settled(
    Verdict.ESCALATED,
    "the rule that fired stopped firing, but no minute of the service could be read "
    "since the change - so whether it recovered or only stopped reporting could not "
    "be told"
)

# The same of a rule that found no data, where minutes of the service were read and not
# the last it would have reported by then.
_NOT_KNOWN_TO_BE_REPORTING_WHEN_THE_RULE_FOUND_NO_DATA: Final = Settled(
    Verdict.ESCALATED,
    "the rule that fired found no data after the change, and whether the service was "
    "still reporting when it was last evaluated could not be told - so neither could "
    "whether it had recovered"
)

# The longest a rule that paged is given to say whether a change helped. A rule may look
# back for days, or go on firing for as long once it clears, and a change that did not help
# stays in place, with nothing else tried, until something says so. A choice and not a
# measurement: a rule over a quarter of an hour, evaluated every minute, has its time
# within it, and so has the longest wait the levels ask for.
LONGEST_WATCHED_BY_A_RULE: Final = timedelta(minutes=20)

# What a verdict of the levels adds where they judged in the rule's place.
_THE_RULE_NEEDED_LONGER: Final = (
    f" - judged by the service's own metrics, since the rule that fired could still be "
    f"firing {LONGEST_WATCHED_BY_A_RULE // timedelta(minutes=1)} minutes after a change "
    f"that worked"
)


@dataclass(frozen=True)
class _AnEvaluationOfTheRule:
    """What one evaluation of the rule that paged says of the change."""

    standing: AlertRuleStanding
    stopped_firing: bool
    # Only an evaluation whose whole range followed the change says
    # anything about it; one that began before may have caught a lull the
    # action had no part in. So a look at one that began before has judged
    # nothing yet, firing or quiet. Said as still at the incident's level,
    # a look a second after a revert was read as the verdict.
    followed_the_change: bool
    # Quiet, on what a minute of the service is still needed to confirm.
    a_minute_is_owed: bool

    @property
    def resolved(self) -> bool:
        """The rule stopped firing for what the change did, which confirms it."""
        return self.followed_the_change and self.stopped_firing and not self.a_minute_is_owed

    @property
    def went_unconfirmed(self) -> bool:
        """Quiet since the change, and nothing read to confirm it with."""
        return self.followed_the_change and self.a_minute_is_owed

    @property
    def the_next_is_due_at(self) -> datetime:
        """When the evaluation after this one is due."""
        return self.standing.evaluated_at + timedelta(seconds=self.standing.interval_seconds)


@dataclass
class ByTheRule:
    """Judges a change by whether the rule that paged stopped firing for what the change
    did."""

    wait: Wait
    read_the_rule: Callable[[], AlertRuleStanding]
    # What judges in the rule's place once it has had the longest it may have.
    by_the_window: ByTheWindow
    # Whether a rule still firing at the deadline rules nothing out, because the
    # deadline is that longest and not the rule's own.
    the_rule_needs_longer: bool = False
    # Whether the rule that paged was ever read, and whether any evaluation read
    # covered only the time since the change. The second is what decides what
    # running out of time means: an evaluation over minutes from before the change
    # judged nothing the change did, so a wait that read only those measured nothing.
    the_rule_was_read: bool = False
    an_evaluation_since_the_change_was_read: bool = False
    # The minutes that wholly followed the change, of those any look read. With none, a
    # rule gone quiet on what it may have measured before the change confirms nothing.
    # One quiet for want of data confirms only with the last the service would have
    # reported by its evaluation among them.
    the_minutes_read_since_the_change: set[datetime] = field(default_factory=set)
    # Whether the rule ever measured the service normal over the time since the change
    # with no such minute read, which confirmed nothing then and keeps a rule firing
    # afterwards from refuting the change.
    a_measured_normal_went_unconfirmed: bool = False
    # The same of a rule that found no data, where minutes had been read and not the last
    # the service would have reported by then.
    finding_no_data_went_unconfirmed: bool = False
    # When a look last read the rule and found it measured nothing of the service, which
    # a wait that settles nothing says in place of a rule that could not be read.
    the_rule_measured_nothing_at: datetime | None = None
    # What the rule last answered, and when the look that read it was asked for: what a
    # wait whose last reads of the rule failed settles by.
    the_rule_last_answered: tuple[datetime, AlertRuleStanding] | None = None

    def a_look(self,
               asked_at: datetime,
               buckets: list[MetricBucket] | None, /) -> Settled | None:
        """What one look settles where the rule that paged judges: a verdict,
        or `None` while the rule is still to be read again.

        The window dates the recovery on this path, and says that the service still
        reports where the rule's having stopped firing does not. One that could not be
        read costs what it would have said: the rule is still asked, and its deadline
        still decides.

        A rule that needs longer than it may have is asked until then, and the levels
        after."""
        if buckets is not None:
            self.by_the_window.is_read_beside_the_rule(buckets)

        if self.the_rule_needs_longer and asked_at >= self.wait.deadline:
            return self._judged_in_the_rules_place(asked_at, buckets)

        return self._judged_by_the_rule(asked_at, buckets if buckets is not None else [])

    def _judged_in_the_rules_place(self,
                                   asked_at: datetime,
                                   buckets: list[MetricBucket] | None) -> Settled | None:
        """What the levels settle once the rule has had the longest it may have, saying
        that they did - or `None` while a look is still owed."""
        settled = self.by_the_window.a_look(asked_at, buckets)

        if settled is None or settled.verdict is Verdict.STOPPED:
            return settled

        return settled._replace(because=settled.because + _THE_RULE_NEEDED_LONGER)

    def _judged_by_the_rule(self,
                            asked_at: datetime,
                            buckets: list[MetricBucket]) -> Settled | None:
        """What one look settles where the rule that paged judges: a
        verdict, or `None` while the rule is still to be read again.

        More requests failing since the change outranks the rule, read or not: it
        may watch another series, and says nothing of that."""
        failing_more_for = self.wait.minutes_failing_more(buckets)
        self.the_minutes_read_since_the_change.update(
            bucket.bucket_id for bucket in buckets
            if bucket.bucket_id >= self.wait.first_minute_begins
        )

        try:
            standing = self.read_the_rule()
        except Exception as rule_unanswered:
            logger.warning("alert rule could not be read", exc_info=True)

            return self._after_the_rule_went_unread(
                asked_at, buckets, failing_more_for,
                what_was_asked="the alert rule that fired",
                because=said_in_its_words(rule_unanswered)
            )

        self.the_rule_last_answered = asked_at, standing
        evaluation = self._what_the_rule_says(standing)

        if evaluation is None:
            logger.warning("alert rule measured nothing of the service",
                           extra={"rule": standing.rule})
            self.the_rule_measured_nothing_at = asked_at

            return self._after_the_rule_went_unread(
                asked_at, buckets, failing_more_for,
                what_was_asked="what the alert rule that fired says of the service",
                because=standing.unmeasured_because
            )

        if not self.wait.still_wanted():
            return ENDED_DURING_THE_WAIT

        if not self.the_rule_was_read:
            # Read off the rule once, as the metrics' deadline is read off
            # the first window: how far back it looks, plus one evaluation or
            # as long as it may say what it last measured of a service gone,
            # plus how long it keeps firing, plus the source's lag. And no longer
            # than a rule may have.
            it_would_have_resolved_by = standing.when_it_would_have_resolved(
                self.wait.arrived_at, self.wait.using.reporting_lag_minutes
            )
            the_longest_it_may_have = self.wait.arrived_at + LONGEST_WATCHED_BY_A_RULE
            self.the_rule_needs_longer = it_would_have_resolved_by > the_longest_it_may_have
            self.wait.watch_until = min(it_would_have_resolved_by, the_longest_it_may_have)

            self.wait.say_the_wait(until_read_again=False)

        self._keep_what_the_rule_said(evaluation)

        if failing_more_for:
            return self.wait.judged_by_what_fails_since(asked_at, buckets, failing_more_for)

        came_back_at = (
            find_recovery(buckets, self.wait.using.thresholds, since=self.wait.began)
            if evaluation.resolved else None
        )

        self.wait.narrator.say(
            RecoveryChecked,
            incident_id=self.wait.narrator.incident_id,
            minute=to_iso(self.wait.first_minute_begins),
            recovered=evaluation.resolved,
            recovered_minute=to_iso(came_back_at) if came_back_at is not None else None,
            saw_no_minute=not evaluation.followed_the_change or evaluation.a_minute_is_owed
        )

        if not self.wait.still_wanted():
            return ENDED_DURING_THE_WAIT

        if evaluation.resolved:
            return Settled(Verdict.CONFIRMED, "the rule that fired stopped firing")

        return self._settled_at_the_rules_deadline(asked_at, evaluation)

    def _what_the_rule_says(self, standing: AlertRuleStanding) -> _AnEvaluationOfTheRule | None:
        """What this evaluation says of the change - `None` where the rule measured
        nothing of the service, which is a look that failed."""
        # Matched rather than compared: another answer taken for a rule still firing
        # would put back a change that may have worked.
        match standing.service_is:
            case ServiceUnderRule.NORMAL:
                # Quiet it may have measured before the change is not yet a recovery: the
                # service may have stopped reporting since. Any minute since will do, not
                # the last by its evaluation: a wrong answer here needs a rule already
                # quiet as the change arrived, and such a rule is taken at its word
                # whatever the service does, so asking for that one would not make the
                # verdict reliable.
                stopped_firing = True
                a_minute_is_owed = (
                    not self.the_minutes_read_since_the_change
                    and _may_have_been_measured_before(self.wait.arrived_at, standing)
                )
            case ServiceUnderRule.NORMAL_FOR_WANT_OF_DATA:
                # Quiet over a service not known to be still reporting is not yet a
                # recovery: it may have gone, or have been away and come back as it was.
                stopped_firing = True
                a_minute_is_owed = not self._the_service_still_reported_at(
                    standing.evaluated_at
                )
            case ServiceUnderRule.NOT_NORMAL:
                stopped_firing, a_minute_is_owed = False, False
            case ServiceUnderRule.NOT_MEASURED:
                return None
            case _:
                assert_never(standing.service_is)

        # Where what it looked at began.
        its_range_began = standing.evaluated_at - timedelta(seconds=standing.range_seconds)

        return _AnEvaluationOfTheRule(
            standing=standing,
            stopped_firing=stopped_firing,
            followed_the_change=its_range_began >= self.wait.arrived_at,
            a_minute_is_owed=a_minute_is_owed
        )

    def _keep_what_the_rule_said(self, evaluation: _AnEvaluationOfTheRule) -> None:
        """Moves on what the wait remembers of the rule, which is what its deadline
        settles by where no evaluation confirmed the change."""
        self.the_rule_was_read = True

        if evaluation.followed_the_change:
            self.an_evaluation_since_the_change_was_read = True

        if not evaluation.went_unconfirmed:
            return

        if evaluation.standing.service_is is ServiceUnderRule.NORMAL:
            self.a_measured_normal_went_unconfirmed = True
        elif (evaluation.standing.service_is is ServiceUnderRule.NORMAL_FOR_WANT_OF_DATA
                and self.the_minutes_read_since_the_change):
            self.finding_no_data_went_unconfirmed = True

    def _settled_at_the_rules_deadline(self,
                                       asked_at: datetime,
                                       evaluation: _AnEvaluationOfTheRule) -> Settled | None:
        """What a look that confirmed nothing settles once the rule's time has run
        out - `None` before that, and while the look owed at the deadline still is. And
        `None` of a rule that needs longer than it may have, which rules nothing out."""
        if asked_at < self.wait.deadline or self.the_rule_needs_longer:
            return None

        # The evaluation the deadline waits for may still be on its way as the look at
        # the deadline is taken, and the one before it rules nothing out. Asked first:
        # the one on its way may be the first since the change.
        another_was_due = evaluation.the_next_is_due_at <= self.wait.deadline
        a_look_is_still_owed = self.wait.a_look_is_still_owed_at(asked_at)

        if another_was_due and a_look_is_still_owed:
            return None

        if not self.an_evaluation_since_the_change_was_read:
            logger.warning("nothing was measured before the deadline",
                           extra={MISSING: THE_RULE})
            return _NO_EVALUATION_SINCE_THE_CHANGE

        # The look owed at the deadline, still owed: the minute may be late.
        if evaluation.went_unconfirmed:
            if a_look_is_still_owed:
                return None

            return self._unconfirmed_to_the_end(evaluation)

        if another_was_due:
            return self._not_evaluated_by_the_deadline()

        # Asked first: a minute was read by then, which the other says there was not.
        if self.finding_no_data_went_unconfirmed:
            return _FIRED_AGAIN_AFTER_FINDING_NO_DATA

        if self.a_measured_normal_went_unconfirmed:
            return _FIRED_AGAIN_WITH_NO_MINUTE_READ_WHILE_QUIET

        return Settled(
            Verdict.REFUTED,
            "the rule that fired was still firing when the time it "
            "allows ran out"
        )

    def _unconfirmed_to_the_end(self, evaluation: _AnEvaluationOfTheRule) -> Settled:
        """What a rule that went quiet, last read by `evaluation`, settles where nothing was
        read to confirm it with."""
        # The metrics where no minute since the change was read, or where the rule
        # was evaluated as late as its deadline waits for: what is missing then is
        # a minute of the service.
        another_was_due = evaluation.the_next_is_due_at <= self.wait.deadline
        the_rule_is_missing = another_was_due and bool(self.the_minutes_read_since_the_change)
        logger.warning(
            "nothing was measured after the deadline",
            extra={MISSING: THE_RULE if the_rule_is_missing else THE_METRICS}
        )

        return (
            _NOT_KNOWN_TO_BE_REPORTING_WHEN_THE_RULE_FOUND_NO_DATA
            if self.the_minutes_read_since_the_change else
            _NO_MINUTE_SINCE_THE_CHANGE
        )

    def _not_evaluated_by_the_deadline(self) -> Settled:
        """What a rule still read by an evaluation before the one its deadline waits for
        settles."""
        logger.warning("nothing was measured after the deadline", extra={MISSING: THE_RULE})

        return _NOT_EVALUATED_BY_THE_DEADLINE

    def _settled_by_the_rules_last_answer(self) -> Settled | None:
        """What a wait whose last reads of the rule failed settles by what the rule answered
        since the deadline: a person's to judge, in the words the same answer has where the
        last read is it - or `None` where the rule answered at no such look, or its answer
        does not say what was missing.

        Never the deadline's own judgement: a quiet answer whose minute was read only after
        it would be taken there for a rule still firing, and the change refuted."""
        evaluation = self._the_rule_since_the_deadline()

        if evaluation is None or evaluation.resolved:
            return None

        if evaluation.went_unconfirmed:
            return self._unconfirmed_to_the_end(evaluation)

        if (self.an_evaluation_since_the_change_was_read
                and evaluation.the_next_is_due_at <= self.wait.deadline):
            return self._not_evaluated_by_the_deadline()

        return None

    def _the_rule_since_the_deadline(self) -> _AnEvaluationOfTheRule | None:
        """What the rule last answered at a look from the deadline on, held against every
        minute read by now - `None` where it answered at none, or measured nothing."""
        if self.the_rule_last_answered is None:
            return None

        answered_at, standing = self.the_rule_last_answered

        return self._what_the_rule_says(standing) if answered_at >= self.wait.deadline else None

    def _the_service_still_reported_at(self, evaluated_at: datetime) -> bool:
        """Whether the last minute that was over and reported at `evaluated_at` wholly
        followed the change and is among those any look read.

        An earlier one says only that the service reported once, and a later one may have
        begun before a service that was away came back."""
        # A minute is named by its beginning, so it is over a minute after that.
        the_last_one_began = evaluated_at - timedelta(
            minutes=1 + self.wait.using.reporting_lag_minutes
        )

        return the_minute(the_last_one_began) in self.the_minutes_read_since_the_change

    def _after_the_rule_went_unread(self,
                                    asked_at: datetime,
                                    buckets: list[MetricBucket],
                                    failing_more_for: int,
                                    *,
                                    what_was_asked: str,
                                    because: str) -> Settled | None:
        """What one look settles that learned nothing from the rule of the service -
        the read failed, or the rule measured nothing of it, `what_was_asked` and
        `because` saying which: a verdict, or `None` while a look is still owed."""
        # Asked after the rule's read for the reason it is asked after
        # the window's.
        if not self.wait.still_wanted():
            return ENDED_DURING_THE_WAIT

        self.wait.narrator.say(
            RetrievalUnanswered,
            incident_id=self.wait.narrator.incident_id,
            what_was_asked=what_was_asked,
            because=because,
            minute=to_iso(self.wait.first_minute_begins)
        )

        if failing_more_for:
            return self.wait.judged_by_what_fails_since(asked_at, buckets, failing_more_for)

        # Never refuted on a failed read. An evaluation read before the
        # deadline could have confirmed the change, but one still firing
        # was too early to rule its stopping out - and refuting on it
        # puts the change back on a measurement nobody took.
        # The look owed is one from the deadline on, asked again as the
        # levels' is.
        if asked_at >= self.wait.deadline and not self.the_rule_was_read:
            logger.warning("nothing was measured before the deadline",
                           extra={MISSING: THE_RULE})

            if self.the_rule_measured_nothing_at is not None:
                return _NOTHING_MEASURED_BY_THE_RULE

            return Settled(
                Verdict.ESCALATED,
                "the rule that fired could not be read once before "
                "the time allowed ran out - so nothing was measured "
                "either way"
            )

        if not self.wait.a_look_is_still_owed_at(asked_at):
            # Asked first: a rule that answered since the deadline was read, and the
            # read that failed last is not what was missing.
            settled = self._settled_by_the_rules_last_answer()

            if settled is not None:
                return settled

            logger.warning("nothing was measured after the deadline",
                           extra={MISSING: THE_RULE})

            if not self.an_evaluation_since_the_change_was_read:
                # Asked first: an evaluation that measured nothing may well have
                # covered only the time since the change.
                return (
                    _NOTHING_MEASURED_BY_THE_RULE
                    if self.the_rule_measured_nothing_at is not None else
                    _NO_EVALUATION_SINCE_THE_CHANGE
                )

            return (
                _NOTHING_MEASURED_BY_THE_RULE_SINCE_THE_DEADLINE
                if (self.the_rule_measured_nothing_at is not None
                    and self.the_rule_measured_nothing_at >= self.wait.deadline) else
                _RULE_NOT_READ_SINCE_THE_DEADLINE
            )

        return None


def _may_have_been_measured_before(arrived_at: datetime, standing: AlertRuleStanding) -> bool:
    """Whether what the rule says of the service may be left from an evaluation over minutes
    from before the change arrived: the service went missing since, and the rule has not
    dropped it yet. From the first evaluation this is not true of, it was measured since."""
    measured_at = standing.evaluated_at - timedelta(seconds=standing.held_over_for_seconds)

    return measured_at - timedelta(seconds=standing.range_seconds) < arrived_at

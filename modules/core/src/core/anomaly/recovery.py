"""Whether an incident has ended, and at which minute, read off the window's
own minutes rather than off anything Argus did (spec §7.3, §16).

Internal to `core.anomaly`, which re-exports what a caller outside the package
uses.
"""

from __future__ import annotations

from collections.abc import Sequence
from itertools import groupby
from math import inf
from statistics import median

from core.anomaly.departing import (
    THE_QUIETEST_MINUTES,
    AnomalyThresholds,
    departure_threshold,
    minutes_above,
    minutes_departed,
    persisted_runs,
    run_length_from,
    the_judged_series,
    the_readings_in,
)
from core.models.metrics import MetricBucket
from core.timestamps import parse_iso


def has_recovered_since(buckets: Sequence[MetricBucket],
                        moment: str,
                        thresholds: AnomalyThresholds) -> bool:
    """Whether the incident has subsided over the minutes from `moment` onwards
    (spec §7.3).

    Not the departure rule `find_onset` uses, and deliberately not. Starting an
    incident and ending one are different questions asked of the same numbers:
    an onset is the first minute that leaves the quiet stretch, and recovery is
    the incident's own level falling away. Judging recovery on the onset's
    threshold demands a return to indistinguishable-from-quiet, which a service
    still shedding the last of an outage does not reach inside any time it is
    given - and the mitigation that fixed it is then refuted and put back.

    So a minute has recovered once it has fallen most of the way from the
    incident's own level back towards the baseline. Both ends come from the
    window: the baseline from its quiet half, the incident from the minutes
    that departed. A window with no departure in it has no incident to have
    recovered from, and every minute in it counts as recovered - which is the
    right answer for the only caller, since Mitigation asks this of a window it
    reached by way of an onset.

    A lone departed minute is not a relapse, for the same reason `find_onset`
    refuses to call one an onset: an incident is a state the service stays in,
    and a single minute that departs has, by the next one, already come back.
    Reading one as evidence against recovery would be worse here than there,
    because the window Mitigation reads only grows - a minute that never leaves
    it denies the verdict for as long as anyone waits, and no length of wait
    buys anything.

    No minute at or after `moment` is **not** recovery. Absence of evidence
    would otherwise confirm a mitigation the instant it was taken, before the
    service had any chance to answer. Nor is a stretch in which no minute has
    fallen clear at all, which is the same situation one reading later: the
    service has not answered yet. That is what keeps the paragraph above from
    reading the single minute since an action as the lone noisy one it is
    entitled to disregard.

    The whole window is passed down rather than the minutes since `moment`,
    because how long a recovery has to hold for is read off the incident - see
    `clear_minutes_a_recovery_has_to_show` - and the minutes since an action
    are the one stretch that cannot say.

    `moment` is passed down as well, and for the opposite reason: the level the
    incident is judged against comes from the minutes before the action, while
    the verdict is evaluated over every minute since it. Two spans with two
    jobs, which is already how the quiet stretch and the judged minutes relate.
    See `_the_incidents_own_level` for what the window Mitigation reads does to
    a level computed over the whole of it.
    """
    from_index = _first_index_at_or_after(buckets, moment)

    if from_index is None:
        return False

    still_the_incident = _minutes_still_at_the_incidents_level(
        buckets, thresholds, the_action=from_index
    )

    return _stays_clear_of_the_incident(
        buckets, still_the_incident, from_index, thresholds
    )


def has_a_reading_since(buckets: Sequence[MetricBucket], moment: str) -> bool:
    """Whether any minute at or after `moment` was read at all.

    The other half of the question above, and the half it cannot answer. A `False`
    from `has_recovered_since` covers two states that mean opposite things: the
    service was watched and has not come back, or nobody watched it. Collapsed,
    a service nobody can see reads as a service still failing - and a caller
    acting on that refutes an explanation nothing measured, undoes the change that
    fixed it, and strikes the cause off the list.

    So this is asked first wherever the difference matters, and what it reports is
    about the window rather than about the service: not whether the minutes are
    well, but whether they exist. Inclusive of `moment` itself, matching the
    recovery question asked of the same window, because a reading taken at the
    minute asked about is a reading of it.

    No thresholds, and the absence is the point: nothing here judges a level, so
    there is nothing for a bar to be drawn against. A window either covers those
    minutes or it does not, and that is true whatever anybody's idea of quiet is.
    """
    return _first_index_at_or_after(buckets, moment) is not None


def _first_index_at_or_after(buckets: Sequence[MetricBucket],
                             moment: str) -> int | None:
    """Where in the window `moment` falls, or `None` if the window ends first.

    Shared by the two questions above so that they cannot come to disagree about
    which minutes count as *since* - the whole value of asking them together is
    that one narrows the other's answer, which it cannot do if each does its own
    arithmetic.
    """
    return next(
        (index for index, bucket in enumerate(buckets) if bucket.bucket_id >= moment),
        None
    )


def minutes_a_recovery_must_hold(buckets: Sequence[MetricBucket],
                                 thresholds: AnomalyThresholds) -> int:
    """How many clear minutes in a row this window's recovery has to show, so a
    caller can decide how long to watch for them.

    The same number `has_recovered_since` judges by, asked for rather than
    inferred - because the deadline a verdict is bounded by has to be long enough
    to see the recovery the rule would accept, and a caller that guessed it would
    be refusing actions this module would have confirmed. A configured figure is
    wrong in both directions at once: longer than a step incident needs, and far
    shorter than the six clear minutes a service failing one minute in five has
    to hold still for before anyone may say it recovered. The second direction is
    the one that costs something, since a wait ending before the evidence could
    exist refutes the mitigation that worked and puts it back.

    Minutes, because a window is minutes. Turning that into a deadline is the
    caller's arithmetic and deliberately not done here: this module has no clock -
    the same reason §16 gives for the rollout channel saying when a state began
    rather than how long ago - and a duration computed here would differ between
    two reads of one unchanged window.

    One for any window with no rhythm in it, which is nearly all of them, so
    nothing about the ordinary case gets slower. A verdict is reached the moment
    the clear minutes have been seen; this only says when to stop waiting for
    them. See `clear_minutes_a_recovery_has_to_show` for where the number comes
    from and why it is a recurrence rather than a maximum.
    """
    return clear_minutes_a_recovery_has_to_show(
        _departures_from_the_incident(buckets, thresholds)
    )


def find_recovery(buckets: Sequence[MetricBucket],
                  thresholds: AnomalyThresholds,
                  since: str | None = None) -> str | None:
    """The `bucket_id` of the minute the incident ended, or `None` when the
    window ends with the service still in it (spec §16).

    The other end of `find_onset`, and the moment every measurement of an
    incident has to be bounded by. A window bounded instead by when the walk
    closed the incident is bounded by a fact about Argus: the walk stays open
    through the verification wait, the code-fix attempt and the write-up, so
    the minutes after the mitigation landed are healthy ones, and an average
    taken across them describes a service that was mostly fine. That is how a
    rise in errors came to be reported as *negative*.

    Recovery is read off the metrics rather than off Argus's own timeline - not
    from the moment an action was applied, and not from the moment a verdict was
    reached. Those say when Argus acted and when it concluded, and a service does
    not recover because somebody acted on it; taking them for this would put the
    same defect back at the other boundary. A verdict that carries a recovery
    minute is no exception, because that minute was itself read off the metrics -
    what it is not is the instant the verdict was reached.

    The rule Mitigation's verdict is judged by, stated once here and called from
    both: a minute counts as the incident while it is still up at the incident's
    own level - `_minutes_still_at_the_incidents_level`, the hysteresis bar that
    sits above the departure bar - and the incident is over at the first minute
    that falls below it and stays below it for longer than this incident has ever
    paused. A single minute dipping and climbing back is not the end of an
    incident, for the reason a single minute departing is not the start of one.

    Sharing the rule is worth doing, and it is not what stops the two callers
    disagreeing. Every input the rule has is a function of the minutes handed to
    it, so one rule over a window being polled and over a window bounded by an
    incident's close is two answers. What makes them agree is that the question
    is asked once: Mitigation calls this on the window it holds, records the
    minute, and the write-up reads what was recorded rather than asking again.

    `None` where no minute was ever at the incident's level, because a window
    with no incident in it has no recovery to report and dating one at its
    opening would end an incident before it began. `None` too where the window
    runs out with the service still broken - which is an answer, not a missing
    one: every figure measured over such a window is a lower bound, and the
    caller has to say so rather than quietly bounding it at the last minute
    read.

    Each candidate is judged against the level the incident held *before* that
    minute, which is why the vector is recomputed per candidate rather than read
    once. Mitigation bounds the same history at the first minute its change was
    in force for; here there is no action, and the boundary is the minute being
    judged - one rule evaluated on what each caller holds, rather than the whole
    window at one end and a bounded stretch at the other. A level read off the
    whole window instead lets the minutes *after* a recovery decide how far the
    service had to fall to have recovered, and a service that sheds most of a
    rise and holds there then reads as never having recovered at all. See
    `_the_incidents_own_level`.

    How long a recovery has to hold for is *not* bounded the same way, and the
    asymmetry is deliberate. `clear_minutes_a_recovery_has_to_show` reads its
    gaps off the departures across the whole window, because a rhythm that began
    shortly before the action has repeated only after it and gaps bounded here
    would not see it. What makes that safe is recurrence rather than a boundary:
    the clear stretch a recovery is itself accruing happens once, so it cannot
    inflate the number it is being judged against.

    `since` is the incident's onset, where the caller holds it, and no end is
    dated before it. Where the incident began was decided once, by the
    investigation, and a window re-read for its start finds whichever persisted
    run it opens on - on a service that flaps, an earlier episode, whose end then
    dates a recovery from an incident that had not yet begun. The levels are
    still read off the whole window, that episode included: how far this
    service falls and how long it pauses are about the service, not about where
    the scan starts.

    The minute dated is itself the start of a clear stretch long enough to be a
    recovery. `_stays_clear_of_the_incident` asks whether any such stretch follows
    and forgives a lone departed minute on the way, which is right for a verdict
    on an action and wrong for a date: on a service broken two minutes in three
    whose last bad minute came alone, the pause before that minute was dated the
    end, a minute before a minute still at the incident's level. Only here, where
    a minute is being named; `has_recovered_since` keeps asking for any stretch,
    for the reason its docstring gives.
    """
    began = _where_the_incident_persisted_from(buckets, thresholds)

    if began is None:
        return None

    if since is not None:
        onset = parse_iso(since)
        began = max(
            began,
            next((index for index, bucket in enumerate(buckets)
                  if parse_iso(bucket.bucket_id) >= onset), len(buckets))
        )

    clear_minutes = minutes_a_recovery_must_hold(buckets, thresholds)

    for index in range(began + 1, len(buckets)):
        still_the_incident = _minutes_still_at_the_incidents_level(
            buckets, thresholds, the_action=index
        )

        if still_the_incident[index]:
            continue

        clear = [
            not unwell
            for unwell in _the_unwell_minutes(buckets, still_the_incident, thresholds)
        ]
        if run_length_from(clear, index) < clear_minutes:
            continue

        if _stays_clear_of_the_incident(
            buckets, still_the_incident, index, thresholds
        ):
            return buckets[index].bucket_id

    return None


def find_back_to_normal(buckets: Sequence[MetricBucket],
                        thresholds: AnomalyThresholds,
                        since: str) -> str | None:
    """The `bucket_id` of the first minute, from `since` on, at which every
    series the incident moved is back inside the range it keeps when nothing is
    wrong - and stays there for as long as a recovery has to hold - or `None`
    where the window ends before one is.

    A different question from `find_recovery`'s, and asked beside it rather than
    instead of it. That one asks when the service fell off the incident's own
    level, which is what a verdict on an action needs: an action that brought a
    service most of the way down has done what it was taken to do. This asks when
    the harm was over, which is what an impact's end is. A fix landing half way
    through a minute leaves that minute off the incident's level and still
    outside the service's range - recovered, and not yet normal - and an impact
    ended there leaves out a minute the service was still broken in.

    `since` is where to start looking, and the caller's recovered minute is the
    answer worth starting from: nothing before the service left the incident can
    be it back to normal.

    The incident's series only, judged against the departure bar - the bar an
    onset is found against, so "back inside its range" and "departed" are one
    line read from either side. A series the incident never moved has nothing to
    come back from, and a noisy minute in one is that series being itself. Moved
    means persisted before `since`, for the reason a lone departed minute is not
    an onset. Where nothing persisted there is nothing to come back from, and
    `since` itself is back.

    Held for the clear minutes `clear_minutes_a_recovery_has_to_show` measures,
    because a service flapping across its range is not back at the first minute
    it happens to be inside it.

    And never while the paging rule's own condition holds. The rule defines
    acceptable, and a minute on the firing side of its line is one it would go
    on paging in - however far inside its usual range the bar allows the series
    to be. Both, rather than the line alone: a rule drawn well clear of where a
    service runs would otherwise read a minute still far off as back.
    """
    # As instants, as `find_recovery` reads its own `since`: a minute's id and an
    # instant at that minute are spelled differently and do not order as text.
    looking_from = parse_iso(since)
    start = next((index for index, bucket in enumerate(buckets)
                  if parse_iso(bucket.bucket_id) >= looking_from), None)
    if start is None:
        return None

    moved = [
        departed for departed in (
            minutes_above(values, departure_threshold(the_readings_in(values), thresholds,
                                                      THE_QUIETEST_MINUTES))
            for values in the_judged_series(buckets)
        )
        if any(run < start for run in persisted_runs(departed, thresholds))
    ]
    inside = [
        not any(series[index] for series in moved)
        and not (bucket.rule_reading is not None and bucket.rule_reading.is_past_its_line())
        for index, bucket in enumerate(buckets)
    ]
    hold = minutes_a_recovery_must_hold(buckets, thresholds)

    return next((buckets[index].bucket_id for index in range(start, len(buckets))
                 if run_length_from(inside, index) >= hold), None)


def _where_the_incident_persisted_from(buckets: Sequence[MetricBucket],
                                       thresholds: AnomalyThresholds) -> int | None:
    """Where in the window the first departure run long enough to be a state
    begins, or `None` where the window holds no such run.

    Asked of the departure bar rather than of the incident's level, because
    `find_recovery` derives that level per candidate and where the incident began
    cannot be read off a vector that is about to be recomputed against it.

    The quiet half's bar alone, where `find_onset` asks that stretch and the
    window's opening and takes the earlier answer. So this does not see the one
    departure the opening exists to catch - a climb filling the whole window,
    which has no quiet stretch to be measured against - and it does not need to:
    a window that is still climbing when it ends has no clear stretch after its
    departure, so the candidate scan has nothing to report whichever stretch
    found the start. Reading the ceiling answered the same way, since
    `departure_threshold` is given the quiet half there too.

    The run rather than the first departed minute. `still_the_incident` used to
    carry the persistence test for free, because a series with no persisted run
    is excluded into `inf` and contributes no minute at all, so "did anything
    reach the incident's level" answered "did anything persist" as a side effect.
    Reading the bare bar instead leaves that behind, and a lone departed minute
    then begins an incident, takes a level from its own single sample, and hands
    the calm after it a recovery. Measured on two shapes - a series departing
    every other minute, and one minute departing alone - both of which reported
    a recovery where nothing had persisted.
    """
    return next(persisted_runs(minutes_departed(buckets, thresholds, THE_QUIETEST_MINUTES),
                               thresholds), None)


def _stays_clear_of_the_incident(buckets: Sequence[MetricBucket],
                                 still_the_incident: Sequence[bool],
                                 from_index: int,
                                 thresholds: AnomalyThresholds) -> bool:
    """Whether the window's minutes from `from_index` on are the incident being
    over rather than pausing.

    The one sentence both questions about recovery are asked through -
    Mitigation's "has it recovered since I acted" and "which minute did it come
    back at". Stated once and called twice because two spellings of one judgement
    drift apart, which is reason enough; it is not what keeps the answers
    consistent. Every input here is a function of the minutes handed in, so the
    same sentence over two spans is two answers - and what settles that is the
    minute being measured once and recorded, not this being one function.

    The whole window comes in and the stretch is cut from it here, because the two
    halves of this read different things. What a run of clear minutes has to prove
    is a fact about *this incident* - how long it has been known to pause - and
    only the minutes before the action can say. What the stretch has to show is
    then read off the minutes since it.

    How long is not a number this module owns, and that is the correction. It
    asked for `anomaly_persistence_minutes` clear minutes, on the reasoning that
    an incident takes that many departed minutes to begin so leaving one is
    staying out for as long. The symmetry is decorative: the onset's number is
    there to stop a single noisy minute in a calm window anchoring an
    investigation, and recovery has the hysteresis bar for that job already. What
    the number was actually standing in for is whether the signal oscillates - and
    applied flat it is wrong in both directions. A service that dropped from a
    third of its requests failing to half a percent and stayed there is recovered
    on the first minute, and waiting a second spends a minute of the verification
    window on a question already answered. A service clear four minutes in every
    six is recovered on none of them, and two minutes confirms a mitigation in the
    middle of a lull.

    So the number is measured instead - `clear_minutes_a_recovery_has_to_show`.

    Which minutes count as unwell is the other half, and it turns on whether
    anything in this window persisted. Where something did, the incident has a
    level and the hysteresis bar is what a minute is judged against, exactly as
    before - that is the ordinary case, and it is the one `_subsided_threshold`
    paid six hours to get right, because a service that has shed most of a rise
    and held is still above the *departure* bar and must not be read as unwell.
    Where nothing persisted, there is no level to judge against: every series was
    excluded to `inf`, so the vector is uniformly clear and the longest clear run
    is the whole stretch, and no requirement raised against it can fail. That is
    the window a flapping service produces, and the only vector that can see it is
    the one that says which minutes departed at all.

    So the question is asked of the departures there and of the level everywhere
    else. Not a second rule: it is the same sentence read off whichever vector
    this window has evidence in, and the branch exists because "nothing is at the
    incident's level" means two opposite things - a service genuinely back at its
    baseline, and a service nobody can get a level from because it never holds
    still. See `clear_minutes_a_recovery_has_to_show` for what the second kind is
    then asked for.

    The departed side keeps the allowance it has, and must. A lone departed minute
    is not a relapse, for the reason a lone departed minute is not an onset - and
    the argument is stronger here, because the window Mitigation reads only grows:
    its last minute is always the freshest sample and always the end of whatever
    run it is in, so one noisy minute would deny a verdict for as long as anybody
    waited.
    """
    stretch = _the_unwell_minutes(buckets, still_the_incident, thresholds)[from_index:]

    return (
        _stays_clear_for_long_enough_to_be_a_recovery(
            stretch, minutes_a_recovery_must_hold(buckets, thresholds)
        )
        and not _departs_for_long_enough_to_be_the_incident(stretch, thresholds)
    )


def _the_unwell_minutes(buckets: Sequence[MetricBucket],
                        still_the_incident: Sequence[bool],
                        thresholds: AnomalyThresholds) -> list[bool]:
    """Which minutes count as unwell for a recovery: those at the incident's
    level, or those that departed at all where nothing in the window persisted -
    see `_stays_clear_of_the_incident`, which says why the two are one question.
    """
    if _where_the_incident_persisted_from(buckets, thresholds) is None:
        return minutes_departed(buckets, thresholds, THE_QUIETEST_MINUTES)

    return list(still_the_incident)


def clear_minutes_a_recovery_has_to_show(departures: Sequence[bool]) -> int:
    """How many clear minutes in a row this service has to hold before a
    recovery counts.

    One more than the longest gap between departures that this window shows more
    than once. That is the whole rule, and it is a measurement rather than a
    setting: a gap the service has already taken twice is a length that proves
    nothing, because the service has twice been exactly that well and gone back.
    One minute past it is the shortest stretch the window holds no counterexample
    to.

    So a step - departed, acted on, back - asks for one minute, which is every
    minute of evidence there is. A service departing every other minute asks for
    two and never shows them. One failing minute in five asks for six. No number
    is picked, which is what makes this hold for a cycle nobody staged: a rule
    fitted to two bad minutes for one good confirms a useless action on a service
    clear four minutes in six, and a rule fitted to that one is wrong about the
    next ratio.

    **Recurring** is what makes the rule safe, and it is the correction. The
    longest gap outright is moved arbitrarily far by one sample: a well service
    draws the occasional minute clear of a bar derived from its own quietest half
    - fifty-seven of five hundred windows of the quiet builder carry one - and a
    single stray minute an hour from the incident makes a single gap of an hour.
    Reading that would ask for sixty-one clear minutes of a service with nothing
    wrong with it, and refuse the mitigation that fixed it. One gap cannot recur,
    however long it is. That is the third statistic in this module sunk by one
    sample - `_subsided_threshold` read a ceiling off the worst minute, and
    `_the_incidents_own_level` read a level off the whole window - and the first
    that is structurally immune rather than bounded against it.

    It is also what makes the gaps safe to read off the whole incident rather than
    only the minutes before the action - from where it first persisted, not from
    the calm before it; see `_departures_from_the_incident` for why that cut is
    needed as well. The obvious hazard there is self-defeat:
    the clear stretch a recovery is accruing becomes the window's longest gap and
    inflates the number it is being judged against, so a service doing everything
    right is never believed. Measured on a service that shed its rise and held,
    the longest gap outright asks for 14 clear minutes at thirteen minutes held
    and 22 at twenty-one. Recurrence answers 1 at every hold, because that
    trailing stretch happens once. And reading the whole window is worth having:
    a rhythm that began shortly before the action has repeated only after it, and
    gaps bounded at the action would not see it.

    Off the departures rather than the minutes at the incident's level, because
    where this matters most that second vector is empty - see
    `_stays_clear_of_the_incident`. A gap between departures is a fact about the
    service either way, and the level is what the gap is then judged against.
    """
    return 1 + _the_longest_gap_the_service_keeps_taking(departures)


def _departures_from_the_incident(buckets: Sequence[MetricBucket],
                                  thresholds: AnomalyThresholds) -> list[bool]:
    """Which minutes departed, from where the incident first persisted onwards -
    or across the whole window, where nothing in it persisted.

    What `clear_minutes_a_recovery_has_to_show` reads its rhythm off, and cut
    for the reason recurrence alone does not cover. A well service draws the
    occasional minute clear of its own quietest half's bar, and recurrence makes
    one such minute harmless - but strays that happen to fall at equal spacing
    bound a gap that recurs, and the calm then reads as a rhythm the incident
    after it is asked to hold for. Sampled frozen windows of the Target
    Service's flag scenario do exactly that, asking a step incident for seven
    clear minutes and more than thirty, so the mitigation that ended it was
    refuted. The calm before an incident is not a rhythm the incident has.

    From the first persisted run rather than from `find_onset`'s minute, because
    that is the incident this module measures a recovery against - see
    `_where_the_incident_persisted_from`. And the whole window where nothing
    persisted, because that is the window a flapping service produces: there is
    no calm before it to cut, and every departure in it is the rhythm.
    """
    departures = minutes_departed(buckets, thresholds, THE_QUIETEST_MINUTES)
    persisted_from = _where_the_incident_persisted_from(buckets, thresholds)

    return departures if persisted_from is None else departures[persisted_from:]


def _the_longest_gap_the_service_keeps_taking(departures: Sequence[bool]) -> int:
    """The longest gap between departures whose length this window shows more
    than once, or zero where no length repeats.

    Keeps taking, not took once. A length that occurs twice is a length the
    service has demonstrably returned from at that length, which is what makes it
    a rhythm rather than an incident. A length that occurs once says only that the
    window happened to contain it, and the single occurrence may be the quiet an
    unlucky sample fell either side of.

    Between departures, so the calm the window opens with is not a gap and neither
    is the stretch it ends on. Both are bounded on one side only - the opening is
    followed by the onset and nothing precedes it, the closing stretch is the
    recovery being waited for and nothing follows it - and a one-sided stretch is
    not a length the service has returned from. Counting the opening would have
    every window ask for one more minute than the calm it began with, which is
    most of the window and never available; counting the closing one is the
    self-defeat described above.

    Returned properly, the departed run after the gap reaching
    `anomaly_persistence_minutes`, is deliberately *not* required here - and that
    is the difference from the rule this replaces. The shape this exists to catch
    is made entirely of departed runs of one minute, so a persistence requirement
    on the return would discard every gap in it and answer zero. What that
    requirement was guarding against is now guarded by recurrence instead: a lone
    jittery sample after a recovery used to count as the incident coming back, and
    it cannot now, because a gap it bounds occurs once.

    Zero where nothing repeats, which is the ordinary case and the important one.
    Nothing in such a window says the service bounces, so nothing in it justifies
    waiting to find out, and the caller asks for the one clear minute a step
    incident is entitled to be believed on.
    """
    runs = _the_runs_from_the_first_departure(departures)
    gaps = [
        gap
        for (elevated, gap), (_, _after) in zip(runs, runs[1:], strict=False)
        if not elevated
    ]

    return max((gap for gap in set(gaps) if gaps.count(gap) > 1), default=0)


def _the_runs_from_the_first_departure(
    elevated_minutes: Sequence[bool]
) -> list[tuple[bool, int]]:
    """The window's alternating runs of elevated and clear minutes, with the calm
    it opens with dropped.

    Runs rather than indices because what is being read is a shape - a lull and
    the return after it are adjacent runs, and `zip(runs, runs[1:])` is that
    sentence. Alternating by construction, so the run after a clear one is the
    departed one without having to check.

    Named for a bare vector of elevated minutes rather than for
    `still_the_incident`, because the two callers hand it different ones: the
    minutes at the incident's level, to measure how long this incident pauses
    for, and the minutes that departed at all, to see whether anything is
    oscillating. The shape being read is the same either way, and a parameter
    named after one caller's vector is how the other's gets mistaken for it.
    """
    runs = [
        (elevated, len(list(group)))
        for elevated, group in groupby(elevated_minutes)
    ]

    return runs[1:] if runs and not runs[0][0] else runs


def _stays_clear_for_long_enough_to_be_a_recovery(
    still_the_incident: Sequence[bool],
    clear_minutes_required: int
) -> bool:
    """Whether any run of clear minutes reaches `clear_minutes_required`.

    Takes the number rather than the thresholds, because it is not one of them -
    it is measured from the incident by `clear_minutes_a_recovery_has_to_show`,
    and a function that read it off `AnomalyThresholds` here would be the fixed
    number this stopped being.

    Any run in the stretch rather than the run it ends on. The stretch is
    everything measured since an action, and a service that came back and then
    caught one noisy sample has recovered - what denies recovery is the *departed*
    side reaching persistence, which is the other half of the expression this sits
    in. Requiring the stretch to end clear would hand that decision to whichever
    minute happened to be freshest.

    A stretch with no clear minute at all fails this for the same reason a calm
    window has no onset: there is nothing here to have lasted.
    """
    return any(
        run_length_from([not elevated for elevated in still_the_incident], index)
        >= clear_minutes_required
        for index in range(len(still_the_incident))
    )


def _minutes_still_at_the_incidents_level(
    buckets: Sequence[MetricBucket],
    thresholds: AnomalyThresholds,
    the_action: int | None = None
) -> list[bool]:
    """Whether each minute is still up at the incident's level, rather than
    merely above the quiet stretch.

    A fraction of the rise rather than a figure, for the reason the departure
    rule is in units of the baseline's own spread: a service that fails a third
    of its requests and one that doubles its latency have recovered by the same
    proportion and by wildly different amounts.

    Every signal an onset is found in, and for the same reason each was added
    there. A mitigation judged on the symptoms alone would confirm a restart
    the instant latency eased, with the heap already climbing again behind it -
    and would judge a leak recovered on the strength of the metric that reacts
    to it last. The tail is the sharpest case: an incident found in the tail
    alone left every other series where it was, so asking those whether they
    have returned to their baselines confirms a mitigation the instant it is
    taken.

    `the_action` is where the window stops being the incident's history, or
    `None` for a caller that has no action to divide it at. Only the level is
    read from that stretch; which minutes are judged is the caller's own
    question and every minute of the window is answered here.
    """
    if not buckets:
        return []

    each_series = [
        minutes_above(values, _subsided_threshold(values, thresholds, the_action))
        for values in the_judged_series(buckets)
    ]

    return [any(minute) for minute in zip(*each_series, strict=True)]


def _subsided_threshold(values: Sequence[float | None],
                        thresholds: AnomalyThresholds,
                        the_action: int | None = None) -> float:
    """What a minute has to have fallen below to count as no longer the
    incident, or `inf` where this series never was the incident.

    A signal that never departed in this window has no incident level, and
    asking whether it has fallen back from one is asking a question with no
    answer. The old spelling answered it anyway, by flooring at the bar
    `find_onset` uses - on the reasoning that a minute which never departed has
    certainly subsided. That step is only safe while the departure bar sits
    above ordinary noise, and for a sampled error rate it does not: the bar is
    derived from the window's lowest half by value, whose own upper quantile is
    still below the middle of the series, so on a rate quantised into
    half-percent steps the measured spread is one step or exactly zero. The bar
    then lands a few thousandths above a baseline that ordinary minutes clear
    five times over, and every calm minute reads as still being the incident.

    What that cost was a real mitigation: the deployment rollback ends an
    incident whose error rate never moved at all - the cache fallback is
    designed behaviour - so recovery was being judged on a signal that had no
    incident in it, and a shop back at its baseline on every other measure was
    refused.

    So a series that never reached the incident level is excluded rather than
    floored. `inf` says that plainly: no minute can exceed it, so this signal
    contributes nothing to whether the incident is still going on - which is
    what the reasoning above always meant.

    Whether it reached that level is the onset's question, and it is asked the
    onset's way: a run of departed minutes long enough to be a state. §16 says
    this is the one question the section asks twice - once to date an onset, once
    to exclude a series from recovery - so the two answers have to agree, and
    anything else here is a second spelling of a rule stated elsewhere.

    It was spelled a second way, and the difference is what a maximum is. Asking
    whether the series' worst minute cleared the bar by more than the series can
    resolve made the exclusion turn on one sample, and a maximum is the one
    statistic a single sample moves arbitrarily far. A shop drawing one to four
    failures in two hundred requests draws eight occasionally; that minute lifted
    the maximum past the margin, admitted a series with no incident in it, and
    left recovery judged against a ceiling a fifth of the way up from the bar to
    that outlier - which ordinary jitter sits above. Every rollback was then
    refused for as long as the minute took to leave the window: six hours, on 21%
    of clock positions against the fixture, and on any incident that leaves one
    of the five judged signals flat.

    The margin is not missed. It already lives in the departure bar, whose
    spread `departing` floors at two of whatever the quiet stretch resolves, so a
    minute inside its own noise does not depart in the first place and never
    reaches the run this asks about.

    Deliberately not `find_onset`'s allowance for a run still going when the
    window ends. That allowance credits a final run of any length, so one noisy
    last minute would admit an otherwise-flat series - this same defect at the
    tail instead of the middle. What the strict bar trades for that is named
    rather than hidden: a relapse that is one minute old when the confirming poll
    lands is not credited here. The departed side's own allowance in
    `_stays_clear_of_the_incident` already lets that minute pass, and the
    reassurance offered there - that a real relapse is a run of two by the next
    poll - covers a verdict being denied and not one being granted, because
    `CONFIRMED` leaves the loop and there is no next poll. That is a known limit
    of the recovery end, not of this exclusion.

    A run is compared by length rather than by value, so where a sum of floats
    happens to round decides nothing here. A minute a thousandth of a step above
    the bar departs, and one departed minute is not an incident whatever its
    arithmetic came to.

    The ceiling below was read off the worst minute too, and that was the same
    statistic this exclusion stopped trusting, at the other half of one function.
    There a maximum decided whether a signal had departed at all; here it decided
    how far it had to have fallen back, so a spike raised the ceiling instead of
    lowering it and confirmed early where the other defect refused. The two are
    not equally bad: a refusal can be waited out, and a false `CONFIRMED` closes
    the incident and stops. Measured on a plateau at five times its baseline with
    one minute far above it, the ceiling landed above the plateau itself and a
    service that had not moved read as recovered.

    So the level comes from the departed minutes, as §16 says it does - "the
    incident from the minutes that departed", plural - and it is their median for
    the reason the baseline is a median rather than a mean. One extreme minute
    moves a mean and moves a median not at all. Which way that cuts is worth
    stating: recovery becomes harder to claim on a spiky incident and identical
    on a flat one.
    """
    departed = departure_threshold(the_readings_in(values), thresholds, THE_QUIETEST_MINUTES)
    above = minutes_above(values, departed)

    if not _departs_for_long_enough_to_be_the_incident(above, thresholds):
        return inf

    subsided = thresholds.recovery_fraction_of_the_rise
    level = _the_incidents_own_level(values, above, the_action)

    return max(departed, level - subsided * (level - departed))


def _the_incidents_own_level(values: Sequence[float | None],
                             above: Sequence[bool],
                             the_action: int | None) -> float:
    """How high this series sat while it was the incident, taken from the
    minutes that departed and before the action divided them.

    The history rather than the whole window, and the reason is not that a
    recovered minute would drag the level down - it would not, because a minute
    back at its baseline is below the departure bar and never enters this set at
    all. It is the *partly* recovered minute that does, and what it costs is not
    a wrong answer in one direction but an answer that depends on when the poll
    happened to land.

    Measured on a service that fell from a plateau at 1000ms to 350ms and held
    there, with the bar at 260. Over the whole window the verdict reads recovered
    one, two and three minutes after the action, not recovered at five and eight,
    and recovered again at thirteen and twenty-one. Nothing about the service
    changes across that. What changes is the window Mitigation is holding: first
    the 350ms minutes join the departed set and pull the level down to their own,
    which drops the ceiling below them and reads them as a relapse; later they
    outnumber the incident in the window's quiet half, which lifts the departure
    bar above the plateau until nothing has departed at all. Read from the
    history, every one of those polls answers recovered, which is the right
    answer and - more to the point - the same answer.

    `the_action` is `None` for a caller with no action to divide the window at,
    and then the history is the whole of it. That is one rule evaluated on what
    each caller holds rather than two rules: the level comes from the incident's
    history, and `find_recovery` is reading a window that is entirely history.

    Where the history holds no departed minute the level falls back to every
    departed minute in the window, and that stretch is reached rather than
    hypothetical: the action can land at or before the incident's first departed
    minute - a series that was well until it was acted on, or a window asked
    about its own opening - and a flapping capacity asked from every minute in
    turn does exactly that. The fallback is the answer rather than a degenerate
    one, because something in this window did depart and the judgement should be
    against it. What it must not do is exclude the series: `inf` here would judge
    a signal that is departed *now* against no level at all, which is the false
    `CONFIRMED` this whole function exists to stop.
    """
    its_history_ends_at = len(values) if the_action is None else the_action
    departed_minutes = [
        (minute, value)
        for minute, (value, departed) in enumerate(zip(values, above, strict=True))
        if departed and value is not None
    ]
    its_history = [
        value for minute, value in departed_minutes if minute < its_history_ends_at
    ]

    return median(its_history or [value for _, value in departed_minutes])


def _departs_for_long_enough_to_be_the_incident(departures: Sequence[bool],
                                                thresholds: AnomalyThresholds) -> bool:
    """Whether any run of departed minutes is long enough to be a state rather
    than noise.

    A run that reaches `anomaly_persistence_minutes`, and only that. `find_onset`
    additionally counts a run still going when the window ends - an incident that
    began a minute ago has not failed to persist, it has yet to be given the
    chance - and that allowance is exactly wrong at this end.

    The window Mitigation reads is the window it has just polled, so its final
    minute is always the freshest sample and always the end of whatever run it
    is in. Crediting that run with persistence it has not shown lets one noisy
    minute deny a verdict every minute before it supports, and waiting does not
    clear it: the window only grows, and each new last minute is a fresh chance
    to land noisy. A real relapse is unaffected - it is still departed at the
    next poll, where it is a run of two and evidence rather than a sample.

    What the two ends share is the bar a minute has to clear. What a run of them
    has to prove is asked differently, because starting an incident and ending
    one are different questions.
    """
    return next(persisted_runs(departures, thresholds), None) is not None

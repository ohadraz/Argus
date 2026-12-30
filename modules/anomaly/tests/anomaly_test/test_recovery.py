from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from typing import Literal, NamedTuple

import pytest
from anomaly import (
    a_new_process_serves_since,
    find_back_to_normal,
    find_recovery,
    has_a_reading_since,
    has_been_clear_since,
    has_recovered_in_part_since,
    has_recovered_since,
    has_too_little_calm_before,
    minutes_a_recovery_must_hold,
    minutes_failing_more_since,
    minutes_to_wait_for_a_recovery,
    persists_above_its_calm,
    rises_above_its_calm,
)
from argus_testkit import Assertion, Scenario, the_answer_was
from core import to_iso
from evidence_contract import MetricBucket, RuleLine

from anomaly_test.framework.anomaly import (
    CALM_ERROR_RATE,
    CALM_MEMORY_BYTES,
    CALM_MINUTES,
    CALM_P50_MS,
    CALM_P95_MS,
    CALM_P99_MS,
    DEFAULT_THRESHOLDS,
    a_window_of,
    a_window_paged_on_the_cpu,
    with_no_cpu_read_in,
)
from anomaly_test.framework.windows import (
    a_quiet_window_of,
    with_the_cpu_saturated,
    with_the_error_rate_raised,
)


@pytest.mark.unit
def test_a_signal_whose_worst_minute_lands_on_its_own_bar_is_not_an_incident() -> None:
    # The sibling below excludes a signal that never departed. This is that
    # signal one attounit of arithmetic away from not being excluded, and the
    # gap decides a mitigation.
    #
    # The error rate idles at half a percent and jitters in half-percent steps,
    # so its bar is the baseline plus three times two steps - 0.005 + 3 * 0.01 -
    # which in binary floating point is 0.034999999999999996. Its worst minute
    # reports seven failures in two hundred requests, which is 0.035. The series
    # therefore "departs" by 7e-18, escapes the exclusion written for signals
    # with no incident in them, and is handed a recovery ceiling its own worst
    # minute clears by the same nothing.
    #
    # That minute is the only one after the action, because the fixture freezes
    # its window one settling minute past a revert - so the tolerance for a lone
    # departed minute cannot apply, and polling cannot help a frozen window.
    # Measured: it refuted a flag revert that had worked, and the walk then
    # escalated an incident it had already ended.
    a_jitter_before_the_revert = [
        0.005, 0.005, 0.005, 0.01, 0.005, 0.01, 0.005, 0.01,
        0.01, 0.015, 0.015, 0.015, 0.01, 0.005, 0.01
    ]
    a_minute_that_caught_seven_failures = 7 / 200
    a_settling_minute = 0.01
    an_error_rate_that_only_jitters = (
        a_jitter_before_the_revert + [a_minute_that_caught_seven_failures, a_settling_minute]
    )
    a_tail_until_it_came_back = [CALM_P99_MS] * 8 + [CALM_P99_MS * 10] * 4
    a_tail_back_where_it_was = [CALM_P99_MS] * (
        len(an_error_rate_that_only_jitters) - len(a_tail_until_it_came_back)
    )
    a_window = a_window_of(
        an_error_rate_that_only_jitters,
        p99_ms_values=a_tail_until_it_came_back + a_tail_back_where_it_was
    )

    the_first_minute_since_the_revert = a_window[len(a_jitter_before_the_revert)].bucket_id

    Scenario() \
        .given(a_window) \
        .when(lambda: has_recovered_since(
                a_window, the_first_minute_since_the_revert, DEFAULT_THRESHOLDS, onset=None
        )) \
        .then(the_answer_was(expected=True))


@pytest.mark.unit
def test_a_signal_that_never_departed_does_not_hold_recovery_open() -> None:
    # The median departs and comes back; the error rate only jitters inside its
    # own calm range the whole time. Recovery has to be judged on the signal
    # that was the incident, because the one that never moved has no incident
    # level to have fallen back from - and judging on it anyway refused a
    # configuration rollback that had genuinely ended an incident, in the one
    # scenario whose error rate never moves at all.
    an_error_rate_that_only_jitters = [
        0.005, 0.005, 0.005, 0.015, 0.01, 0.015, 0.015, 0.025,
        0.01, 0.025, 0.005, 0.025, 0.01, 0.02, 0.02, 0.025
    ]
    a_calm_median = [26, 25, 27, 26, 25, 26, 24, 27]
    a_median_until_it_came_back = a_calm_median + [190, 189, 191, 188]
    a_median_back_where_it_was = a_calm_median[
        :len(an_error_rate_that_only_jitters) - len(a_median_until_it_came_back)
    ]
    a_window = a_window_of(
        an_error_rate_that_only_jitters,
        p50_ms_values=a_median_until_it_came_back + a_median_back_where_it_was
    )

    the_minute_the_median_came_back = a_window[len(a_median_until_it_came_back)].bucket_id

    Scenario() \
        .given(a_window) \
        .when(lambda: has_recovered_since(
            a_window, the_minute_the_median_came_back, DEFAULT_THRESHOLDS, onset=None
        )) \
        .then(the_answer_was(expected=True))


@pytest.mark.unit
def test_one_noisy_minute_does_not_hold_recovery_open_for_the_whole_window() -> None:
    # The third of these siblings, and the case the other two let through. The
    # error rate jitters in half-percent steps the whole way and never departs;
    # one minute early in the window catches eight failures in two hundred
    # requests where the shop ordinarily catches one to four. That single sample
    # lifts the series' maximum past the margin the exclusion allows, so a signal
    # with no incident in it is admitted as one that departed - and recovery is
    # then judged against a ceiling the ordinary jitter sits above.
    #
    # The window is long because a six-hour one is: the shop serves 360 minutes,
    # so it holds 360 chances to contain a minute like this, and the refusal
    # stands for as long as that minute takes to slide out of the window. Every
    # rollback in those six hours is refused. Measured against the fixture at 21%
    # of clock positions, on the scenario whose error rate never moves at all.
    a_jitter = [0.005, 0.01, 0.005, 0.015, 0.01, 0.005, 0.02, 0.01, 0.015, 0.005]
    a_minute_that_caught_eight_failures = 8 / 200
    an_error_rate_through_the_calm = (
        a_jitter * 2
        + [a_minute_that_caught_eight_failures]
        + a_jitter[1:]
        + a_jitter
    )
    a_calm_latency = [CALM_P95_MS] * len(an_error_rate_through_the_calm)
    a_latency_that_departed = [CALM_P95_MS * 10] * 4
    a_latency_back_where_it_was = [CALM_P95_MS] * 6
    an_error_rate_that_only_jitters = an_error_rate_through_the_calm + [CALM_ERROR_RATE] * (
        len(a_latency_that_departed) + len(a_latency_back_where_it_was)
    )
    a_window = a_window_of(
        an_error_rate_that_only_jitters,
        p95_ms_values=a_calm_latency + a_latency_that_departed + a_latency_back_where_it_was
    )

    the_minute_the_latency_came_back = a_window[
        len(a_calm_latency) + len(a_latency_that_departed)
    ].bucket_id

    Scenario() \
        .given(a_window) \
        .when(lambda: has_recovered_since(
            a_window, the_minute_the_latency_came_back, DEFAULT_THRESHOLDS, onset=None
        )) \
        .then(the_answer_was(expected=True))


@pytest.mark.unit
def test_a_spike_above_the_incidents_plateau_does_not_confirm_recovery() -> None:
    # The mirror of the three siblings above, at the other half of the same
    # function. There a maximum decided *whether* a series had departed; here it
    # decides how far it has to have fallen back, and the ceiling is read a fifth
    # of the way down from the worst minute - so one minute far above an
    # otherwise flat plateau lifts that bar clear of the plateau itself, and a
    # service still sitting at the incident's own level reads as recovered.
    #
    # Measured on this window: the departure bar is 258.70 and the worst minute
    # 9800, so the ceiling lands at 2166.96 and the only minute above it is the
    # spike - which is before the action. Every plateau minute after the action
    # is therefore clear, and the verdict is a false CONFIRMED. That is the worse
    # direction of the two: it closes the incident and stops, where the sibling
    # defect refused a mitigation that had worked and could be waited out. Read
    # off the departed minutes instead, the ceiling is 407.66 and the plateau
    # sits above it.
    #
    # §16 says both ends of the rule come from the window - "the incident from
    # the minutes that departed". Plural, and a median of them for the reason the
    # baseline is a median: one extreme minute moves a mean and moves a median
    # not at all. Strictly this makes recovery harder to claim on a spiky
    # incident and identical on a plateau.
    a_calm_stretch = [
        198, 201, 204, 199, 202, 196, 203, 200, 197, 202, 199, 201, 203, 198
    ]
    a_plateau = [1000, 1010, 995, 1005]
    a_minute_far_above_it = [9800]
    the_plateau_it_stayed_at = [1002, 998, 1006]
    a_p95_that_spiked_above_its_plateau = (
        a_calm_stretch + a_plateau + a_minute_far_above_it + the_plateau_it_stayed_at
    )
    a_window = a_window_of(
        [CALM_ERROR_RATE] * len(a_p95_that_spiked_above_its_plateau),
        p95_ms_values=a_p95_that_spiked_above_its_plateau
    )

    the_first_minute_since_the_action = a_window[
        len(a_calm_stretch) + len(a_plateau) + len(a_minute_far_above_it)
    ].bucket_id

    Scenario() \
        .given(a_window) \
        .when(lambda: has_recovered_since(
            a_window, the_first_minute_since_the_action, DEFAULT_THRESHOLDS, onset=None
        )) \
        .then(the_answer_was(expected=False))


@pytest.mark.unit
def test_a_verdict_does_not_turn_on_how_long_the_poll_waited() -> None:
    # Green when it was written, and deliberately so: this pins a property the
    # change that read the level off the departed minutes could easily have
    # broken, and it went red under the first design that did. Red-first is for
    # behaviour that does not exist yet; a guard's job starts when somebody
    # reaches for the wrong design.
    #
    # The service sheds most of its rise and holds still. Nothing about it
    # changes from the action onwards, so every poll has to answer the same way -
    # and the window Mitigation reads only grows, so "the same way" is the whole
    # claim. Read off the whole window the answer was measured as True at one,
    # two and three minutes held, False at five and eight, and True again at
    # thirteen and twenty-one: first the held minutes join the departed set and
    # pull the level down to their own, then they outnumber the incident in the
    # window's quiet half and lift the departure bar above the plateau. Neither
    # is a fact about the service, and a verdict that is not a fact about the
    # service is decided by whatever the timeout allowed.
    #
    # Asked at seven lengths rather than one, and asserted together, because what
    # is being claimed is that they agree - separately, each is satisfied by a
    # function that always answers True.
    a_calm_stretch = [
        198, 201, 204, 199, 202, 196, 203, 200, 197, 202, 199, 201, 203, 198
    ]
    a_plateau = [1000, 1010, 995, 1005]
    the_level_it_fell_to = [
        350, 360, 345, 355, 342, 358, 347, 353, 351, 349,
        344, 356, 348, 352, 346, 354, 343, 357, 350, 345, 355
    ]
    the_action_lands_at = len(a_calm_stretch) + len(a_plateau)
    how_long_each_poll_waited = (1, 2, 3, 5, 8, 13, 21)

    def polled_after(minutes: int) -> bool:
        p95s = a_calm_stretch + a_plateau + the_level_it_fell_to[:minutes]
        window = a_window_of([CALM_ERROR_RATE] * len(p95s), p95_ms_values=p95s)

        return has_recovered_since(
            window, window[the_action_lands_at].bucket_id, DEFAULT_THRESHOLDS, onset=None
        )

    Scenario() \
        .given(the_action_lands_at) \
        .when(lambda: {
            minutes: polled_after(minutes) for minutes in how_long_each_poll_waited
        }) \
        .then(_every_poll_agreed_it_had_recovered())


@pytest.mark.unit
def test_a_series_that_only_broke_after_the_action_is_judged_against_itself() -> None:
    # The level is read from the minutes before the action, and this is the
    # window where there are none: the service is well until the moment it is
    # acted on, and every departed minute it has is after. Not a corner - the
    # window Mitigation reads grows from the action, so at the first poll the
    # history is always the shortest it will ever be, and a flapping capacity
    # asked from every minute in turn puts the action at the incident's first
    # departed minute directly.
    #
    # So the level falls back to every departed minute in the window, which is
    # the answer rather than a degenerate one: something here did depart, and the
    # judgement should be against it. The two alternatives are both worse than a
    # wrong number. Excluding the series into `inf` would judge a signal that is
    # departed *now* against no level at all and confirm the mitigation that
    # broke it. Taking the median of nothing raises, which is what this did
    # before the fallback existed.
    a_calm_stretch = [
        198, 201, 204, 199, 202, 196, 203, 200, 197, 202, 199, 201, 203, 198
    ]
    a_plateau_that_began_at_the_action = [1000, 1010, 995, 1005, 1000, 1008]
    a_p95_that_only_broke_afterwards = (
        a_calm_stretch + a_plateau_that_began_at_the_action
    )
    a_window = a_window_of(
        [CALM_ERROR_RATE] * len(a_p95_that_only_broke_afterwards),
        p95_ms_values=a_p95_that_only_broke_afterwards
    )

    the_action = a_window[len(a_calm_stretch)].bucket_id

    Scenario() \
        .given(a_window) \
        .when(lambda: has_recovered_since(a_window, the_action, DEFAULT_THRESHOLDS,
                                          onset=None)) \
        .then(the_answer_was(expected=False))


@pytest.mark.unit
def test_recovery_is_judged_on_the_tail_too() -> None:
    # An incident found in the tail alone can only be confirmed over by the
    # tail coming back down. Asking a p95 that never moved whether it has
    # returned to its baseline confirms a mitigation the instant it is taken.
    a_calm_tail = [CALM_P99_MS] * CALM_MINUTES
    a_tail_five_times_the_baseline = [CALM_P99_MS * 5] * 3
    a_tail_back_where_it_was = [CALM_P99_MS] * 4
    some_tails = a_calm_tail + a_tail_five_times_the_baseline + a_tail_back_where_it_was
    a_window = a_window_of([CALM_ERROR_RATE] * len(some_tails), p99_ms_values=some_tails)

    first_calm_minute_after_it = a_window[
        len(a_calm_tail) + len(a_tail_five_times_the_baseline)
    ]

    Scenario() \
        .given(a_window) \
        .when(lambda: find_recovery(a_window, DEFAULT_THRESHOLDS, since=None)) \
        .then(_the_recovery_is(first_calm_minute_after_it.bucket_id))


@pytest.mark.unit
def test_a_window_that_returned_to_baseline_has_recovered() -> None:
    # The mitigation side of the same judgement: not "when did this start" but
    # "is it still going", asked of the minutes after an action was taken.
    some_steady_rate = 0.01
    some_degradation_rate = some_steady_rate * 30
    a_window = a_window_of(
        [some_steady_rate] * CALM_MINUTES
        + [some_degradation_rate, some_degradation_rate]
        + [some_steady_rate] * 3
    )

    the_minute_after_the_action = a_window[CALM_MINUTES + 2].bucket_id

    Scenario() \
        .given(
            a_window
        ) \
        .when(
            lambda: has_recovered_since(
                a_window, the_minute_after_the_action, DEFAULT_THRESHOLDS, onset=None
            )
        ) \
        .then(
            the_answer_was(expected=True)
        )


@pytest.mark.unit
def test_a_window_still_departing_has_not_recovered() -> None:
    some_steady_rate = 0.01
    some_degradation_rate = some_steady_rate * 30
    a_window = a_window_of(
        [some_steady_rate] * CALM_MINUTES + [some_degradation_rate] * 4
    )

    the_minute_after_the_action = a_window[CALM_MINUTES + 1].bucket_id

    Scenario() \
        .given(
            a_window
        ) \
        .when(
            lambda: has_recovered_since(
                a_window, the_minute_after_the_action, DEFAULT_THRESHOLDS, onset=None
            )
        ) \
        .then(
            the_answer_was(expected=False)
        )


@pytest.mark.unit
def test_recovery_is_not_claimed_before_a_minute_has_been_measured() -> None:
    # No minute has been measured since the action, so there is no evidence of
    # recovery - which is not the same as evidence of recovery. Claiming it here
    # would confirm every mitigation the instant it was taken.
    some_steady_rate = 0.01
    some_degradation_rate = some_steady_rate * 30
    a_window = a_window_of(
        [some_steady_rate] * CALM_MINUTES + [some_degradation_rate] * 2
    )

    a_minute_after_the_window_ends = _the_minute_after(a_window[-1].bucket_id)

    Scenario() \
        .given(
            a_window
        ) \
        .when(
            lambda: has_recovered_since(
                a_window, a_minute_after_the_window_ends, DEFAULT_THRESHOLDS, onset=None
            )
        ) \
        .then(
            the_answer_was(expected=False)
        )


@pytest.mark.unit
def test_one_noisy_minute_after_a_recovery_does_not_take_it_back() -> None:
    # The allowance the module already makes, and which must survive: a lone
    # departed minute is not a relapse, for the reason a lone departed minute is
    # not an onset. The window Mitigation reads only grows, so a minute that
    # denied the verdict would deny it for as long as anybody waited.
    some_steady_rate = 0.01
    some_degradation_rate = some_steady_rate * 30
    a_window = a_window_of(
        [some_steady_rate] * CALM_MINUTES
        + [some_degradation_rate, some_degradation_rate]
        + [some_steady_rate, some_steady_rate,
           some_degradation_rate,
           some_steady_rate]
    )

    the_first_minute_after_the_action = a_window[CALM_MINUTES + 2].bucket_id

    Scenario() \
        .given(a_window) \
        .when(
            lambda: has_recovered_since(
                a_window, the_first_minute_after_the_action, DEFAULT_THRESHOLDS, onset=None
            )
        ) \
        .then(the_answer_was(expected=True))


@pytest.mark.unit
def test_a_service_clear_one_minute_in_three_has_recovered_from_none_of_them() -> None:
    # A capacity that will not settle, which is the shape that found all of this:
    # two minutes at the incident's level, one below it, repeating. Every minute
    # of it is a moment somebody could have acted at, and none of them is a
    # recovery - the service is not better, it is between cycles. Asked from
    # every minute rather than from one, because which minute an action lands on
    # is not something a walk chooses.
    some_steady_rate = 0.01
    some_degradation_rate = some_steady_rate * 30
    a_flapping_stretch = [
        some_degradation_rate, some_degradation_rate, some_steady_rate
    ] * 4
    a_window = a_window_of(
        [some_steady_rate] * CALM_MINUTES + a_flapping_stretch
    )

    Scenario() \
        .given(a_window) \
        .when(lambda: {
            to_iso(bucket.bucket_id): has_recovered_since(
                a_window, bucket.bucket_id, DEFAULT_THRESHOLDS, onset=None
            )
            for bucket in a_window[CALM_MINUTES:]
        }) \
        .then(_no_minute_read_as_a_recovery())


@pytest.mark.unit
def test_a_step_incident_is_recovered_from_on_one_clear_minute() -> None:
    # How long a recovery has to hold for is read off the incident rather than
    # set by a number. Nothing in this window says the service bounces: it
    # departed, it came back, and it never once returned. One minute below the
    # incident's own level is then the whole of the available evidence, and
    # waiting a second one buys nothing - it spends a minute of the verification
    # window on a question already answered.
    some_steady_rate = 0.01
    some_degradation_rate = some_steady_rate * 30
    a_window = a_window_of(
        [some_steady_rate] * CALM_MINUTES
        + [some_degradation_rate, some_degradation_rate]
        + [some_steady_rate]
    )

    the_one_minute_measured_since = a_window[-1].bucket_id

    Scenario() \
        .given(a_window) \
        .when(
            lambda: has_recovered_since(
                a_window, the_one_minute_measured_since, DEFAULT_THRESHOLDS, onset=None
            )
        ) \
        .then(the_answer_was(expected=True))


@pytest.mark.unit
def test_a_cycle_of_four_clear_minutes_is_not_recovered_from_in_four() -> None:
    # The case that defeats any fixed number, and so the reason the number is
    # measured. This service is clear for four minutes of every six, so a rule
    # asking for `persistence_minutes` - or for any figure read off a cycle of two
    # bad minutes to one good - confirms a mitigation in the middle of a lull the
    # incident has already come back from twice.
    #
    # Four clear minutes is exactly what this incident recovered from before, so
    # four is the one length that proves nothing. Asked from the start of the last
    # lull, which is the most favourable minute the window has.
    some_steady_rate = 0.01
    some_degradation_rate = some_steady_rate * 30
    a_lull = [some_steady_rate] * 4
    a_cycle = [some_degradation_rate] * 2 + a_lull
    a_window = a_window_of([some_steady_rate] * CALM_MINUTES + a_cycle * 3)

    the_start_of_the_last_lull = a_window[-len(a_lull)].bucket_id

    Scenario() \
        .given(a_window) \
        .when(
            lambda: has_recovered_since(
                a_window, the_start_of_the_last_lull, DEFAULT_THRESHOLDS, onset=None
            )
        ) \
        .then(the_answer_was(expected=False))


@pytest.mark.unit
def test_a_single_noisy_minute_after_the_action_is_not_a_relapse() -> None:
    # The same rule `find_onset` already applies, asked of the other end: a lone
    # departed minute is sampling noise that had already recovered by the next
    # one. What this stages is the jitter with clean minutes after it, which is
    # the run-length rule alone; a lone minute landing *last* is the arrangement
    # a growing mitigation window actually hits, and it has a test of its own
    # below.
    some_steady_rate = 0.01
    some_degradation_rate = some_steady_rate * 30
    some_jittery_p95 = int(CALM_P95_MS * 1.4)
    some_error_rates = (
        [some_steady_rate] * CALM_MINUTES
        + [some_degradation_rate, some_degradation_rate]
        + [some_steady_rate] * 4
    )
    the_action_lands_at = CALM_MINUTES + 2
    the_jittery_minute = the_action_lands_at + 1
    some_p95s = [CALM_P95_MS] * len(some_error_rates)
    some_p95s[the_jittery_minute] = some_jittery_p95
    a_window = a_window_of(some_error_rates, some_p95s)

    the_minute_after_the_action = a_window[the_action_lands_at].bucket_id

    Scenario() \
        .given(
            a_window
        ) \
        .when(
            lambda: has_recovered_since(
                a_window, the_minute_after_the_action, DEFAULT_THRESHOLDS, onset=None
            )
        ) \
        .then(
            the_answer_was(expected=True)
        )


@pytest.mark.unit
def test_a_departure_that_holds_after_the_action_is_still_a_relapse() -> None:
    # The other side of the same rule, and what stops it being a licence to
    # ignore evidence: a service that departs and stays departed has not
    # recovered, however briefly it looked as though it had.
    some_steady_rate = 0.01
    some_degradation_rate = some_steady_rate * 30
    a_window = a_window_of(
        [some_steady_rate] * CALM_MINUTES
        + [some_degradation_rate, some_degradation_rate]
        + [some_steady_rate, some_degradation_rate, some_degradation_rate]
    )

    the_minute_after_the_action = a_window[CALM_MINUTES + 2].bucket_id

    Scenario() \
        .given(
            a_window
        ) \
        .when(
            lambda: has_recovered_since(
                a_window, the_minute_after_the_action, DEFAULT_THRESHOLDS, onset=None
            )
        ) \
        .then(
            the_answer_was(expected=False)
        )


@pytest.mark.unit
def test_a_noisy_minute_landing_last_is_not_a_relapse_either() -> None:
    # The arrangement the test above states and cannot reach. Its jittery minute
    # has two clean ones after it, and a run of departed minutes that ends inside
    # the window is judged on its length alone. A run still going when the window
    # ends is not - it counts however short it is, which is right for an onset,
    # where an incident a minute old has yet to be given the chance to persist,
    # and inverted here: the window Mitigation reads is the window it has just
    # polled, so its last minute is always the freshest sample and one noisy
    # sample denies the verdict.
    some_incident_rate = 0.30
    some_window_minutes = 12
    some_seed = 3
    some_incident_minutes = range(4, 7)
    the_last_minute = range(some_window_minutes - 1, some_window_minutes)
    a_quiet_window = a_quiet_window_of(some_window_minutes, seed=some_seed)
    an_incident = with_the_error_rate_raised(
        a_quiet_window, to=some_incident_rate, over=some_incident_minutes
    )
    a_window = with_the_error_rate_raised(
        an_incident, to=some_incident_rate, over=the_last_minute
    )

    the_minute_after_the_action = a_window[some_incident_minutes.stop].bucket_id

    Scenario() \
        .given(
            a_window
        ) \
        .when(
            lambda: has_recovered_since(
                a_window, the_minute_after_the_action, DEFAULT_THRESHOLDS, onset=None
            )
        ) \
        .then(
            the_answer_was(expected=True)
        )


@pytest.mark.unit
def test_a_minute_that_has_fallen_back_from_the_incident_is_recovery() -> None:
    # The case that refutes correct mitigations in the real stack: a service
    # that failed a third of its requests and now fails two in a hundred has
    # recovered by any reading. Judging it against the baseline's own noise
    # instead - which is where an onset is judged from - demands a return to
    # indistinguishable-from-quiet, and a service still shedding the last of an
    # incident never gets there inside the time it is given.
    some_steady_rate = 0.005
    some_incident_rate = some_steady_rate * 64
    a_rate_most_of_the_way_back = some_steady_rate * 4
    a_window = a_window_of(
        [some_steady_rate] * CALM_MINUTES
        + [some_incident_rate, some_incident_rate]
        + [a_rate_most_of_the_way_back, a_rate_most_of_the_way_back]
    )

    the_minute_after_the_action = a_window[CALM_MINUTES + 2].bucket_id

    Scenario() \
        .given(
            a_window
        ) \
        .when(
            lambda: has_recovered_since(
                a_window, the_minute_after_the_action, DEFAULT_THRESHOLDS, onset=None
            )
        ) \
        .then(
            the_answer_was(expected=True)
        )


@pytest.mark.unit
def test_a_minute_still_near_the_incidents_own_level_is_not_recovery() -> None:
    # The other side of it, and what stops the rule being "anything below the
    # peak". A service that has come down by half is still having the incident,
    # and calling that recovered would confirm a mitigation on the strength of
    # an outage easing.
    some_steady_rate = 0.005
    some_incident_rate = some_steady_rate * 64
    a_rate_barely_off_the_incident = some_incident_rate / 2
    a_window = a_window_of(
        [some_steady_rate] * CALM_MINUTES
        + [some_incident_rate, some_incident_rate]
        + [a_rate_barely_off_the_incident]
    )

    the_minute_after_the_action = a_window[CALM_MINUTES + 2].bucket_id

    Scenario() \
        .given(
            a_window
        ) \
        .when(
            lambda: has_recovered_since(
                a_window, the_minute_after_the_action, DEFAULT_THRESHOLDS, onset=None
            )
        ) \
        .then(
            the_answer_was(expected=False)
        )


@pytest.mark.unit
def test_find_recovery_reports_the_minute_the_incident_fell_away_and_stayed_away() -> None:
    # The moment every measured window has to end at. Recovery is a fact about
    # the service; when the walk closed the incident is a fact about Argus, and
    # a figure bounded by the second describes neither.
    some_steady_rate = 0.01
    a_window = a_window_of(
        [some_steady_rate] * CALM_MINUTES
        + [some_steady_rate * 9] + [some_steady_rate * 18] * 2
        + [some_steady_rate] * 4
    )

    first_calm_minute_after_it = a_window[CALM_MINUTES + 3]

    Scenario() \
        .given(a_window) \
        .when(lambda: find_recovery(a_window, DEFAULT_THRESHOLDS, since=None)) \
        .then(_the_recovery_is(first_calm_minute_after_it.bucket_id))


@pytest.mark.unit
def test_a_recovery_is_never_dated_before_the_incident_it_ends_began() -> None:
    # On a service that flaps, a window re-read for where the incident began
    # finds the first persisted run it holds - an earlier episode - and that
    # episode's end is a recovery from an incident that had not yet begun. Where
    # the incident began was decided once, by the investigation, and its end is
    # looked for after that.
    some_steady_rate = 0.01
    earlier_episode = [some_steady_rate * 9] + [some_steady_rate * 18] * 2
    a_calm_between_them = [some_steady_rate] * 4
    the_incident = [some_steady_rate * 4] * 3
    a_window = a_window_of(
        [some_steady_rate] * CALM_MINUTES
        + earlier_episode
        + a_calm_between_them
        + the_incident
        + [some_steady_rate] * 6
    )

    where_the_incident_began = CALM_MINUTES + len(earlier_episode) + len(a_calm_between_them)
    the_incident_began = a_window[where_the_incident_began]
    first_calm_minute_after_it = a_window[where_the_incident_began + len(the_incident)]

    Scenario() \
        .given(a_window) \
        .when(lambda: find_recovery(a_window, DEFAULT_THRESHOLDS,
                                    since=the_incident_began.bucket_id)) \
        .then(_the_recovery_is(first_calm_minute_after_it.bucket_id))


@pytest.mark.unit
def test_a_flapping_service_recovers_after_its_last_bad_minute_not_in_its_last_pause() -> None:
    # Two minutes broken and one clear, then one broken minute and calm. The
    # pause before that minute is one the service kept taking, so it was no
    # recovery: dated there, the incident ended a minute before a minute still
    # at its level. A recovery is a clear stretch long enough to be one, and it
    # begins after the last minute the incident was in.
    some_steady_rate = 0.01
    some_degradation_rate = some_steady_rate * 30
    a_flapping_stretch = [
        some_degradation_rate, some_degradation_rate, some_steady_rate
    ] * 3
    a_window = a_window_of(
        [some_steady_rate] * CALM_MINUTES
        + a_flapping_stretch
        + [some_degradation_rate]
        + [some_steady_rate] * 4
    )

    the_incident_began = a_window[CALM_MINUTES]
    first_calm_minute_after_its_last_bad_one = a_window[
        CALM_MINUTES + len(a_flapping_stretch) + 1
    ]

    Scenario() \
        .given(a_window) \
        .when(lambda: find_recovery(a_window, DEFAULT_THRESHOLDS,
                                    since=the_incident_began.bucket_id)) \
        .then(_the_recovery_is(first_calm_minute_after_its_last_bad_one.bucket_id))


@pytest.mark.unit
def test_a_service_is_back_to_normal_inside_its_usual_range_not_merely_off_the_incident() -> None:
    # A fix landing mid-minute leaves that minute half on each side: off the
    # incident's level, which is a recovery, and still outside the range the
    # service keeps when nothing is wrong, which is not normal. The incident's
    # impact is over at the first minute back inside that range.
    some_confident_share = 0.9
    some_shares = (
        [some_confident_share] * CALM_MINUTES + [0.4] * 3 + [0.6] + [some_confident_share] * 4
    )
    a_window = a_window_of(
        [CALM_ERROR_RATE] * len(some_shares),
        rule_readings=some_shares,
        worse_when="below"
    )

    the_minute_half_fixed = a_window[CALM_MINUTES + 3]
    the_first_minute_back = a_window[CALM_MINUTES + 4]

    Scenario() \
        .given(a_window) \
        .when(lambda: find_back_to_normal(a_window, DEFAULT_THRESHOLDS,
                                          since=the_minute_half_fixed.bucket_id,
                                          onset=None)) \
        .then(_back_to_normal_at(the_first_minute_back.bucket_id))


@pytest.mark.unit
def test_a_series_that_never_departed_with_the_incident_does_not_hold_it_open() -> None:
    # Only the series the incident moved have anything to come back from. A
    # noisy minute in one it never moved is that series being itself.
    some_confident_share = 0.9
    some_shares = (
        [some_confident_share] * CALM_MINUTES + [0.4] * 3 + [0.6] + [some_confident_share] * 4
    )
    the_minute_half_fixed_at = CALM_MINUTES + 3
    the_first_minute_back_at = the_minute_half_fixed_at + 1
    some_error_rates = [CALM_ERROR_RATE] * len(some_shares)
    some_error_rates[the_first_minute_back_at] = CALM_ERROR_RATE * 5
    a_window = a_window_of(
        some_error_rates,
        rule_readings=some_shares,
        worse_when="below"
    )

    the_minute_half_fixed = a_window[the_minute_half_fixed_at]
    the_first_minute_back = a_window[the_first_minute_back_at]

    Scenario() \
        .given(a_window) \
        .when(lambda: find_back_to_normal(a_window, DEFAULT_THRESHOLDS,
                                          since=the_minute_half_fixed.bucket_id,
                                          onset=None)) \
        .then(_back_to_normal_at(the_first_minute_back.bucket_id))


@pytest.mark.unit
def test_a_window_ending_short_of_normal_has_no_minute_back_to_normal() -> None:
    # Off the incident's level and never back inside its range by the last
    # minute read: an answer, which the write-up says as such, rather than a
    # missing one it may date at the last minute it has.
    some_shares = [0.9] * CALM_MINUTES + [0.4] * 3 + [0.6] * 3
    a_window = a_window_of(
        [CALM_ERROR_RATE] * len(some_shares),
        rule_readings=some_shares,
        worse_when="below"
    )

    the_minute_half_fixed = a_window[CALM_MINUTES + 3]

    Scenario() \
        .given(a_window) \
        .when(lambda: find_back_to_normal(a_window, DEFAULT_THRESHOLDS,
                                          since=the_minute_half_fixed.bucket_id,
                                          onset=None)) \
        .then(_back_to_normal_at(None))


@pytest.mark.unit
def test_a_minute_on_the_side_of_its_rules_line_that_fires_is_not_back_to_normal() -> None:
    # The rule defines acceptable. A share back inside the range the bar
    # allows, and still under the line the rule pages below, is a minute the
    # rule would go on firing in - the impact is not over while the alert's own
    # condition holds.
    some_confident_share = 0.9
    the_line = 0.8
    a_share_still_under_the_line = the_line - 0.1
    some_shares = (
        [some_confident_share] * CALM_MINUTES + [0.4] * 3
        + [a_share_still_under_the_line] * 2 + [some_confident_share] * 4
    )
    a_window = a_window_of(
        [CALM_ERROR_RATE] * len(some_shares),
        rule_readings=some_shares,
        worse_when="below",
        line=RuleLine(at=the_line, fires_on_it=False)
    )

    the_minute_half_fixed = a_window[CALM_MINUTES + 3]
    the_first_minute_over_the_line = a_window[CALM_MINUTES + 5]

    Scenario() \
        .given(a_window) \
        .when(lambda: find_back_to_normal(a_window, DEFAULT_THRESHOLDS,
                                          since=the_minute_half_fixed.bucket_id,
                                          onset=None)) \
        .then(_back_to_normal_at(the_first_minute_over_the_line.bucket_id))


@pytest.mark.unit
@pytest.mark.parametrize(("fires_on_it", "first_minute_back"), [
    (True, CALM_MINUTES + 5),
    (False, CALM_MINUTES + 3)
])
def test_a_minute_exactly_on_its_rules_line_is_back_only_where_the_rule_does_not_fire_on_it(
        *, fires_on_it: bool, first_minute_back: int) -> None:
    # `lt` and `lte` draw the same line and disagree about the minute on it:
    # under `lte` a reading of exactly the line fires, so that minute is not back.
    the_line = 0.8
    some_confident_share = 0.9
    some_shares = (
        [some_confident_share] * CALM_MINUTES + [0.4] * 3 + [the_line] * 2
        + [some_confident_share] * 4
    )
    a_window = a_window_of(
        [CALM_ERROR_RATE] * len(some_shares),
        rule_readings=some_shares,
        worse_when="below",
        line=RuleLine(at=the_line, fires_on_it=fires_on_it)
    )

    the_minute_half_fixed = a_window[CALM_MINUTES + 3]

    Scenario() \
        .given(a_window) \
        .when(lambda: find_back_to_normal(a_window, DEFAULT_THRESHOLDS,
                                          since=the_minute_half_fixed.bucket_id,
                                          onset=None)) \
        .then(_back_to_normal_at(a_window[first_minute_back].bucket_id))


@pytest.mark.unit
def test_a_signal_departing_every_other_minute_has_no_recovery_to_report() -> None:
    # Where the incident began is asked of the departure bar, and the bar alone
    # does not say whether anything persisted. The vector of minutes at the
    # incident's level used to answer both at once - a series with no persisted
    # run is excluded from the judgement entirely, so "was anything ever at the
    # incident's level" answered "did anything last" as a side effect - and
    # reading the bar directly leaves that behind unless it is asked for.
    #
    # A series alternating departed and clear is the shape that catches it. No
    # run reaches two minutes, so there is no incident here to recover from; take
    # the first departed minute as the start and the clear minute after it looks
    # like a recovery, with a level drawn from the single sample that preceded it.
    # Measured without the persistence requirement: a recovery reported at 11:15,
    # on a service that goes on departing for nine more minutes.
    #
    # The existing cycle case cannot catch this because its runs are exactly as
    # long as persistence asks for, so it is satisfied either way - which is why
    # these runs are one minute and not two.
    a_calm_stretch = [
        198, 201, 204, 199, 202, 196, 203, 200, 197, 202, 199, 201, 203, 198
    ]
    a_departure_that_never_lasts = [
        1000, 205, 1010, 203, 995, 206, 1005, 204, 1000, 205
    ]
    a_p95_that_never_stays_departed = a_calm_stretch + a_departure_that_never_lasts
    a_window = a_window_of(
        [CALM_ERROR_RATE] * len(a_p95_that_never_stays_departed),
        p95_ms_values=a_p95_that_never_stays_departed
    )

    Scenario() \
        .given(a_window) \
        .when(lambda: find_recovery(a_window, DEFAULT_THRESHOLDS, since=None)) \
        .then(_it_never_recovered())


@pytest.mark.unit
def test_a_service_that_flaps_has_recovered_from_none_of_its_clear_minutes() -> None:
    # The defect, asked of the rule that answers it. No departed run here reaches
    # `persistence_minutes`, so every series is excluded to `inf` and no minute
    # sits at the incident's level - and a stretch that is clear by construction
    # satisfies any requirement put to it, so the first poll after a mitigation
    # confirmed a service departing every other minute. The incident then closed
    # as mitigated with the shop still failing, and no further candidate was tried.
    #
    # What the window asks for instead is measured off its own rhythm: one more
    # clear minute than the longest gap between departures *that recurs*. Here
    # every gap is one minute and it recurs nine times, so recovery has to show
    # two clear minutes in a row, and a service clear one minute in two never
    # does. Nothing is named - a cycle of five asks for six, and a shape nobody
    # staged asks for whatever its own shape asks for.
    #
    # Recurrence rather than the longest gap outright, and that is the whole of
    # what keeps it safe. One stray departed minute in an otherwise well window
    # makes a single enormous gap, and a rule reading that would demand more clear
    # minutes than the window holds - which is this module's six-hour outage
    # arriving by the opposite route. One gap cannot recur, however long it is.
    # The test below is the one that pins it.
    #
    # It ends on a clear minute, and that is a choice rather than the length of a
    # list. Measured both ways and the answer does not move: ending departed gives
    # an onset at the final minute where ending clear gives none, so the incident
    # arrives dated or undated, and the recovery question answers False either way.
    a_calm_stretch = [
        198, 201, 204, 199, 202, 196, 203, 200, 197, 202, 199, 201, 203, 198
    ]
    a_departure_that_never_lasts = [
        1000, 205, 1010, 203, 995, 206, 1005, 204, 1000, 205
    ]
    a_p95_that_never_stays_departed = a_calm_stretch + a_departure_that_never_lasts
    a_window = a_window_of(
        [CALM_ERROR_RATE] * len(a_p95_that_never_stays_departed),
        p95_ms_values=a_p95_that_never_stays_departed
    )
    the_first_clear_minute_between_departures = len(a_calm_stretch) + 1
    the_action = a_window[the_first_clear_minute_between_departures].bucket_id

    Scenario() \
        .given(a_window) \
        .when(lambda: has_recovered_since(a_window, the_action, DEFAULT_THRESHOLDS,
                                          onset=None)) \
        .then(the_answer_was(expected=False))


@pytest.mark.unit
def test_two_unlucky_minutes_do_not_hold_a_well_service_open() -> None:
    # The guard on the test above, and the one that decides whether asking about
    # rhythm is safe at all. A service with nothing wrong with it still draws
    # minutes clear of a bar derived from its own quietest half: measured over
    # five hundred windows of the quiet builder, fifty-seven carry at least one.
    #
    # Seed 15 rather than an arbitrary one. Its departures sit with a gap of six
    # minutes between them and twenty-one clear minutes after the second, so a
    # rule reading the longest gap outright would ask for seven clear minutes, or
    # twenty-two if it counted the trailing stretch. Neither gap recurs, so this
    # window asks for one clear minute, which is what a well service is entitled
    # to be believed on.
    #
    # The cost of getting this wrong is not a slow answer. Mitigation would wait
    # out the whole verification period on a window with nothing wrong in it and
    # then refute the action: the change put back, the service broken again, and
    # the cause that was right struck off the list.
    window_minutes = 30
    seed_whose_strays_do_not_recur = 15
    some_minute_acted_at = 20
    a_quiet_window = a_quiet_window_of(window_minutes, seed=seed_whose_strays_do_not_recur)
    the_action = a_quiet_window[some_minute_acted_at].bucket_id

    Scenario() \
        .given(a_quiet_window) \
        .when(lambda: has_recovered_since(
            a_quiet_window, the_action, DEFAULT_THRESHOLDS, onset=None
        )) \
        .then(the_answer_was(expected=True))


@pytest.mark.unit
def test_stray_minutes_before_an_incident_do_not_set_how_long_its_recovery_must_hold() -> None:
    # The guard above, for strays that happen to recur. A well service still draws
    # the occasional minute clear of a bar derived from its own quietest half, and
    # where those minutes fall at equal spacing the gap between them recurs - so
    # the calm reads as a rhythm, and a step incident later in the same window is
    # asked to hold for as long as that gap. Sampled frozen windows of the Target
    # Service's flag scenario carry exactly this, and asked for more clear minutes
    # than a frozen window holds: the mitigation that ended the incident was then
    # refuted and put back.
    #
    # The calm before an incident is not a rhythm the incident has. A step -
    # departed, acted on, back - has one clear minute to show, as this window does
    # with the strays taken out.
    some_calm_minutes = [0.010, 0.005, 0.015, 0.010, 0.005, 0.010]
    a_stray_minute = [0.035]
    some_degradation_rate = 0.35
    some_recovered_minutes = [0.010, 0.015, 0.005]
    a_window = a_window_of(
        (some_calm_minutes + a_stray_minute) * 4 + some_calm_minutes
        + [some_degradation_rate] * 5
        + some_recovered_minutes
    )
    the_first_minute_after_the_action = a_window[-len(some_recovered_minutes)].bucket_id

    Scenario() \
        .given(a_window) \
        .when(lambda: has_recovered_since(
            a_window, the_first_minute_after_the_action, DEFAULT_THRESHOLDS, onset=None
        )) \
        .then(the_answer_was(expected=True))


@pytest.mark.unit
def test_how_long_a_recovery_must_hold_is_read_off_the_services_own_rhythm() -> None:
    # The number the two tests above turn on, asked for in its own right - because
    # a deadline has to derive from it. How long Argus watches after acting was a
    # constant 180 seconds while every threshold around it was measured off the
    # incident, and a constant is wrong in both directions at once: too long for a
    # step that answered in a minute, and far too short to ever see a service
    # clear one minute in five hold still for six.
    #
    # So the wait is this, in minutes, and the shapes below are why it cannot be
    # one number. A service departing every other minute has to show two clear
    # minutes and never does. One failing minute in five has to show six. A step -
    # departed, acted on, back - has to show one, which is every minute of
    # evidence there is, so nothing about the ordinary case gets slower.
    #
    # The still-failing window asks for one too, and that is not a gap: it has
    # shown no rhythm, so there is nothing to wait out, and what refuses it is the
    # absence of any clear minute rather than the length it would have to hold.
    a_calm_stretch = [
        198, 201, 204, 199, 202, 196, 203, 200, 197, 202, 199, 201, 203, 198
    ]
    the_shapes = {
        "departing every other minute":
            a_calm_stretch + [1000, 205, 1010, 203, 995, 206, 1005, 204, 1000, 205],
        "one failing minute in five":
            a_calm_stretch + ([1000] + [203] * 5) * 6,
        "a step, acted on, and back":
            a_calm_stretch + [1000] * 3 + [205] * 4,
        "still failing when the window ends":
            a_calm_stretch + [1000] * 6
    }

    Scenario() \
        .given(the_shapes) \
        .when(lambda: {
            shape: minutes_a_recovery_must_hold(
                a_window_of(
                    [CALM_ERROR_RATE] * len(p95_ms_values),
                    p95_ms_values=p95_ms_values
                ),
                DEFAULT_THRESHOLDS,
                onset=None
            )
            for shape, p95_ms_values in the_shapes.items()
        }) \
        .then(_the_waits_are({
            "departing every other minute": 2,
            "one failing minute in five": 6,
            "a step, acted on, and back": 1,
            "still failing when the window ends": 1
        }))


@pytest.mark.unit
def test_an_incident_that_half_subsided_is_recovered_from_where_it_fell() -> None:
    # The level comes from the minutes before the moment being judged, and this
    # is the case that says so. A service sheds most of a rise and holds there:
    # 1000ms against a baseline near 200 and a departure bar of 260, falling to
    # 350 and staying. 350 is 88% of the way back down and the rule asks for 80%,
    # so the incident ended where it fell - and it stays ended however long the
    # service sits there, because how far it had to fall is a fact about the
    # minutes before it fell rather than about the ones after.
    #
    # Read off the whole window instead, those held minutes are above the
    # departure bar, so they join the departed set, outnumber the four that were
    # the incident and drag the level to their own. The ceiling follows them down
    # and the service reads as never having recovered - measured as `None` on
    # this window. It is the same moving goalpost the mitigation end is bounded
    # at the action to avoid, arriving at the end that has no action to be
    # bounded at.
    #
    # `find_onset` still dates a departure in these minutes, and that is not a
    # contradiction: §16 makes the bar hysteretic on purpose, because demanding a
    # return to indistinguishable-from-quiet would refuse to recognise a service
    # still shedding the last of an outage.
    a_calm_stretch = [
        198, 201, 204, 199, 202, 196, 203, 200, 197, 202, 199, 201, 203, 198
    ]
    a_plateau = [1000, 1010, 995, 1005]
    the_level_it_fell_to_and_held = [350, 360, 345, 355, 342, 358, 347, 353]
    a_p95_that_shed_most_of_its_rise = (
        a_calm_stretch + a_plateau + the_level_it_fell_to_and_held
    )
    a_window = a_window_of(
        [CALM_ERROR_RATE] * len(a_p95_that_shed_most_of_its_rise),
        p95_ms_values=a_p95_that_shed_most_of_its_rise
    )

    the_minute_it_fell = a_window[len(a_calm_stretch) + len(a_plateau)].bucket_id

    Scenario() \
        .given(a_window) \
        .when(lambda: find_recovery(a_window, DEFAULT_THRESHOLDS, since=None)) \
        .then(_the_recovery_is(the_minute_it_fell))


@pytest.mark.unit
def test_a_window_still_at_the_incidents_level_when_it_ends_never_recovered() -> None:
    # Not a recovery at the last minute read, which is what dating it from the
    # end of the window would amount to. The service was still broken when the
    # metrics ran out, and every figure measured over this window is a lower
    # bound that has to say so.
    some_steady_rate = 0.01
    a_window = a_window_of(
        [some_steady_rate] * CALM_MINUTES
        + [some_steady_rate * 9] + [some_steady_rate * 18] * 2
    )

    Scenario() \
        .given(a_window) \
        .when(lambda: find_recovery(a_window, DEFAULT_THRESHOLDS, since=None)) \
        .then(_it_never_recovered())


@pytest.mark.unit
def test_a_window_with_no_incident_in_it_has_no_recovery_to_report() -> None:
    # Every minute here is below the incident's level, and the first of them
    # is not a recovery - there was nothing to recover from. A rule reading
    # this window as recovered at its opening would date the end of an
    # incident before its beginning.
    some_steady_rate = 0.01
    a_window = a_window_of([some_steady_rate] * (CALM_MINUTES + 3))

    Scenario() \
        .given(a_window) \
        .when(lambda: find_recovery(a_window, DEFAULT_THRESHOLDS, since=None)) \
        .then(_it_never_recovered())


@pytest.mark.unit
def test_a_single_minute_falling_back_mid_incident_is_not_the_recovery() -> None:
    # The persistence rule `find_onset` anchors on, applied at the other end.
    # An incident is a state the service stays in, so one minute dipping below
    # the incident's level and climbing straight back is noise - and dating
    # recovery there would end the incident in the middle of it, with the
    # worst minutes counted as aftermath.
    some_steady_rate = 0.01
    some_incident_rate = some_steady_rate * 18
    a_minute_that_dipped = some_steady_rate * 3
    the_incident = (
        [some_incident_rate] * 2 + [a_minute_that_dipped] + [some_incident_rate] * 2
    )
    a_window = a_window_of(
        [some_steady_rate] * CALM_MINUTES
        + the_incident
        + [some_steady_rate] * 4
    )

    first_calm_minute_after_it = a_window[CALM_MINUTES + len(the_incident)]

    Scenario() \
        .given(a_window) \
        .when(lambda: find_recovery(a_window, DEFAULT_THRESHOLDS, since=None)) \
        .then(_the_recovery_is(first_calm_minute_after_it.bucket_id))


@pytest.mark.unit
def test_a_running_cycle_has_no_recovery_to_report() -> None:
    # The postmortem's bound, and the reason the measured rule has to reach this
    # end too. Every figure an incident is described by is averaged over the
    # window recovery closes, so a recovery dated inside a lull describes a
    # service that was mostly well - which is how a rise in errors once came to be
    # reported as negative. A cycle that is still running has not recovered at any
    # of its lulls, and the honest answer is that this window does not contain the
    # end of it.
    some_steady_rate = 0.01
    some_degradation_rate = some_steady_rate * 30
    a_cycle = [some_degradation_rate] * 2 + [some_steady_rate] * 4
    a_window = a_window_of([some_steady_rate] * CALM_MINUTES + a_cycle * 3)

    Scenario() \
        .given(a_window) \
        .when(lambda: find_recovery(a_window, DEFAULT_THRESHOLDS, since=None)) \
        .then(_it_never_recovered())


@pytest.mark.unit
def test_recovery_is_dated_after_a_cycle_stops_and_not_inside_a_lull() -> None:
    # The other side of it: the same cycle, and then something that actually
    # stopped it. The minute recovery is dated at is the first of the run that
    # outlasted every lull before it - not the first of the two four-minute lulls
    # that look identical up to their fifth minute and do not have one.
    some_steady_rate = 0.01
    some_degradation_rate = some_steady_rate * 30
    a_departure = [some_degradation_rate] * 2
    a_cycle = a_departure + [some_steady_rate] * 4
    it_settled = [some_steady_rate] * 8
    a_window = a_window_of(
        [some_steady_rate] * CALM_MINUTES + a_cycle * 2 + a_departure + it_settled
    )

    the_minute_the_cycle_stopped = a_window[-len(it_settled)]

    Scenario() \
        .given(a_window) \
        .when(lambda: find_recovery(a_window, DEFAULT_THRESHOLDS, since=None)) \
        .then(_the_recovery_is(the_minute_the_cycle_stopped.bucket_id))


@pytest.mark.unit
def test_recovery_is_not_held_open_by_utilisation_that_stayed_high() -> None:
    # A scaled-out service can be well while its cores are still busy, and a
    # recovery rule reading this series would refuse to call that recovered.
    some_incident_rate = 0.30
    some_window_minutes = 90
    some_seed = 1
    some_incident_minutes = range(40, 60)
    a_quiet_window = a_quiet_window_of(some_window_minutes, seed=some_seed)
    a_saturated_window = with_the_cpu_saturated(
        a_quiet_window, over=range(some_window_minutes)
    )
    a_window = with_the_error_rate_raised(
        a_saturated_window, to=some_incident_rate, over=some_incident_minutes
    )

    first_calm_minute_after_it = a_window[some_incident_minutes.stop]

    Scenario() \
        .given(a_window) \
        .when(lambda: find_recovery(a_window, DEFAULT_THRESHOLDS, since=None)) \
        .then(_the_recovery_is(first_calm_minute_after_it.bucket_id))


@pytest.mark.unit
def test_a_window_whose_minutes_stop_before_the_moment_has_no_reading_since_it() -> None:
    # The state the recovery question cannot express. A window whose minutes stop
    # before the moment asked about says nothing about what happened after it -
    # not that the service is still bad, and not that it is well. Nobody looked.
    a_window = a_window_of([CALM_ERROR_RATE] * CALM_MINUTES)
    a_minute_after_the_window_ends = _the_minute_after(a_window[-1].bucket_id)

    Scenario() \
        .given(
            a_window
        ) \
        .when(
            lambda: has_a_reading_since(a_window, a_minute_after_the_window_ends)
        ) \
        .then(
            the_answer_was(expected=False)
        )


@pytest.mark.unit
def test_a_window_reaching_the_moment_has_a_reading_since_it() -> None:
    # Inclusive of the minute itself, matching the recovery question asked of the
    # same window: a reading taken *at* the minute asked about is a reading of it.
    a_window = a_window_of([CALM_ERROR_RATE] * CALM_MINUTES)

    Scenario() \
        .given(
            a_window
        ) \
        .when(
            lambda: has_a_reading_since(a_window, a_window[-1].bucket_id)
        ) \
        .then(
            the_answer_was(expected=True)
        )


@pytest.mark.unit
def test_a_window_whose_last_minute_holds_the_moment_has_a_reading_since_it() -> None:
    # An alert dates its onset to the second. The minute that second falls in is
    # the incident's, so an onset at 10:05:30 in a window whose last reading is
    # 10:05 was read.
    a_window = a_window_of([CALM_ERROR_RATE] * CALM_MINUTES)
    half_way_through_the_last_minute = a_window[-1].bucket_id + timedelta(seconds=30)

    Scenario() \
        .given(
            a_window
        ) \
        .when(
            lambda: has_a_reading_since(a_window, half_way_through_the_last_minute)
        ) \
        .then(
            the_answer_was(expected=True)
        )


@pytest.mark.unit
def test_a_window_with_no_minutes_in_it_has_no_reading_since_anything() -> None:
    # The degenerate case, and the one a monitoring blind spot reaches: nothing
    # was published, so there is no minute to be before or after anything.
    dont_care_minute = datetime(2026, 1, 1, tzinfo=UTC)
    no_window: list[MetricBucket] = []

    Scenario() \
        .given(
            no_window
        ) \
        .when(
            lambda: has_a_reading_since(no_window, dont_care_minute)
        ) \
        .then(
            the_answer_was(expected=False)
        )


@pytest.mark.unit
def test_nothing_read_and_nothing_recovered_are_told_apart() -> None:
    # The whole reason the question exists. Both of these answer `False` to
    # "has it recovered", and they are opposite claims about the service: one is a
    # shop still failing where somebody is watching, the other a shop nobody can
    # see. A caller that cannot separate them either refutes a mitigation nobody
    # measured or waits out a service that already answered.
    some_steady_rate = 0.01
    some_degradation_rate = some_steady_rate * 30
    a_window_still_failing = a_window_of(
        [some_steady_rate] * CALM_MINUTES + [some_degradation_rate] * 3
    )
    the_action = a_window_still_failing[CALM_MINUTES + 1].bucket_id

    a_window_nobody_watched = a_window_of([some_steady_rate] * CALM_MINUTES)
    the_same_action_unwatched = _the_minute_after(a_window_nobody_watched[-1].bucket_id)

    Scenario() \
        .given(
            (a_window_still_failing, a_window_nobody_watched)
        ) \
        .when(
            lambda: {
                "recovered while watched": has_recovered_since(
                    a_window_still_failing, the_action, DEFAULT_THRESHOLDS, onset=None
                ),
                "read while watched": has_a_reading_since(a_window_still_failing, the_action),
                "recovered while unwatched": has_recovered_since(
                    a_window_nobody_watched, the_same_action_unwatched, DEFAULT_THRESHOLDS,
                    onset=None
                ),
                "read while unwatched": has_a_reading_since(
                    a_window_nobody_watched, the_same_action_unwatched
                )
            }
        ) \
        .then(
            _the_two_silences_are_not_one()
        )


def _the_two_silences_are_not_one() -> Assertion[dict[str, bool]]:
    """Neither window has recovered, and only one of them was ever read.

    Asserted together rather than as two tests, because what is being claimed is
    a difference: separately, each half is satisfied by a function that always
    answers the same thing.
    """
    def assertion(answers: dict[str, bool]) -> bool:
        if answers["recovered while watched"] or answers["recovered while unwatched"]:
            raise AssertionError(
                f"Both windows were built so that nothing has recovered, and the "
                f"recovery question answered [{answers}] - so this test is no longer "
                f"comparing the two silences it was written to compare."
            )

        if not answers["read while watched"]:
            raise AssertionError(
                f"A window carrying minutes at and after the action was reported as "
                f"having no reading since it, which would leave a service that is "
                f"plainly still failing indistinguishable from one nobody watched: "
                f"[{answers}]."
            )

        if answers["read while unwatched"]:
            raise AssertionError(
                f"A window whose minutes stop before the action was reported as "
                f"having a reading since it, so a mitigation nobody measured would "
                f"be refuted on the evidence of a window that never covered it: "
                f"[{answers}]."
            )

        return True

    return assertion


@pytest.mark.unit
def test_recovery_waits_for_the_rules_series_to_come_back() -> None:
    # An incident only the rule's series showed can only be confirmed over by
    # that series coming back. Asking five series that never moved whether they
    # have returned confirms a mitigation the instant it is taken.
    some_confident_share = 0.9
    a_confident_share = [some_confident_share] * CALM_MINUTES
    a_share_that_fell = [0.4] * 3
    a_share_back_where_it_was = [some_confident_share] * 4
    some_shares = a_confident_share + a_share_that_fell + a_share_back_where_it_was
    a_window = a_window_of(
        [CALM_ERROR_RATE] * len(some_shares),
        rule_readings=some_shares,
        worse_when="below"
    )

    first_confident_minute_after_it = a_window[len(a_confident_share) + len(a_share_that_fell)]

    Scenario() \
        .given(a_window) \
        .when(lambda: find_recovery(a_window, DEFAULT_THRESHOLDS, since=None)) \
        .then(_the_recovery_is(first_confident_minute_after_it.bucket_id))


# As few minutes from before an incident as its calm can be read from, and an
# incident that is most of a window opening with them: its quietest half is then
# minutes of the incident, and only the calm before it says anything is wrong.
_JUST_ENOUGH_CALM = 20
_LONGER_THAN_ITS_CALM = 40
_AN_INCIDENTS_RATE = CALM_ERROR_RATE * 30


@pytest.mark.unit
@pytest.mark.parametrize(("rate_since_the_action", "came_back"), [
    pytest.param(_AN_INCIDENTS_RATE, False, id="an action that did nothing"),
    pytest.param(CALM_ERROR_RATE, True, id="an action that ended it")
])
def test_a_recovery_is_measured_from_the_calm_before_the_incident(
    rate_since_the_action: float, *, came_back: bool
) -> None:
    # An incident that has held for most of its window is most of the window's
    # quietest half, and the bar drawn from that sits above the incident: no
    # minute departs, and every minute reads as recovered whatever was done.
    a_window = a_window_of(
        [CALM_ERROR_RATE] * _JUST_ENOUGH_CALM
        + [_AN_INCIDENTS_RATE] * _LONGER_THAN_ITS_CALM
        + [rate_since_the_action] * 3
    )
    the_onset = a_window[_JUST_ENOUGH_CALM].bucket_id
    the_action = a_window[_JUST_ENOUGH_CALM + _LONGER_THAN_ITS_CALM].bucket_id

    Scenario() \
        .given(a_window) \
        .when(lambda: has_recovered_since(a_window, the_action, DEFAULT_THRESHOLDS,
                                          onset=the_onset)) \
        .then(the_answer_was(expected=came_back))


@pytest.mark.unit
def test_a_long_incidents_end_is_dated_from_the_calm_before_it() -> None:
    # The date is read by the same bar as the verdict: against the window's own
    # quietest half nothing ever departed, so nothing had an end to date.
    a_window = a_window_of(
        [CALM_ERROR_RATE] * _JUST_ENOUGH_CALM
        + [_AN_INCIDENTS_RATE] * _LONGER_THAN_ITS_CALM
        + [CALM_ERROR_RATE] * 3
    )
    the_onset = a_window[_JUST_ENOUGH_CALM].bucket_id
    first_calm_minute_after_it = a_window[_JUST_ENOUGH_CALM + _LONGER_THAN_ITS_CALM]

    Scenario() \
        .given(a_window) \
        .when(lambda: find_recovery(a_window, DEFAULT_THRESHOLDS, since=the_onset)) \
        .then(_the_recovery_is(first_calm_minute_after_it.bucket_id))


@pytest.mark.unit
def test_the_range_a_service_keeps_is_read_from_before_the_incident_not_from_where_it_looks(
) -> None:
    # Two minutes that are not one: where to start looking is the minute the
    # service left the incident, and the calm ends where the incident began. Cut
    # at the first instead, the range would be read from the incident itself and
    # a service half way down would be back inside it.
    half_way_down = _AN_INCIDENTS_RATE / 2
    a_window = a_window_of(
        [CALM_ERROR_RATE] * _JUST_ENOUGH_CALM
        + [_AN_INCIDENTS_RATE] * _LONGER_THAN_ITS_CALM
        + [half_way_down] * 2
        + [CALM_ERROR_RATE] * 3
    )
    the_onset = a_window[_JUST_ENOUGH_CALM].bucket_id
    the_minute_it_left_the_incident = a_window[_JUST_ENOUGH_CALM + _LONGER_THAN_ITS_CALM]
    the_first_minute_back = a_window[_JUST_ENOUGH_CALM + _LONGER_THAN_ITS_CALM + 2]

    Scenario() \
        .given(a_window) \
        .when(lambda: find_back_to_normal(a_window, DEFAULT_THRESHOLDS,
                                          since=the_minute_it_left_the_incident.bucket_id,
                                          onset=the_onset)) \
        .then(_back_to_normal_at(the_first_minute_back.bucket_id))


@pytest.mark.unit
def test_a_long_flaps_rhythm_is_read_against_the_calm_before_it() -> None:
    # Four minutes broken and one clear, for most of the window. Against the
    # window's own quietest half none of them departs, so no pause recurs and one
    # clear minute is taken for a recovery - inside a pause it keeps taking.
    four_broken_and_one_clear = [_AN_INCIDENTS_RATE] * 4 + [CALM_ERROR_RATE]
    a_window = a_window_of(
        [CALM_ERROR_RATE] * _JUST_ENOUGH_CALM + four_broken_and_one_clear * 12
    )
    the_onset = a_window[_JUST_ENOUGH_CALM].bucket_id
    one_more_than_its_pause = 2

    Scenario() \
        .given(a_window) \
        .when(lambda: minutes_a_recovery_must_hold(a_window, DEFAULT_THRESHOLDS,
                                                   onset=the_onset)) \
        .then(the_answer_was(expected=one_more_than_its_pause))


@pytest.mark.unit
@pytest.mark.parametrize(("calm_minutes", "seen"), [
    pytest.param(_JUST_ENOUGH_CALM, True, id="as many as a calm needs"),
    pytest.param(_JUST_ENOUGH_CALM - 1, False, id="one fewer")
])
def test_fewer_minutes_than_a_calm_needs_leave_the_whole_window_to_judge_by(
    calm_minutes: int, *, seen: bool
) -> None:
    # The quietest half of a handful of minutes has not seen how far the service
    # moves when nothing is wrong, so a bar drawn from it sits inside that
    # movement. The window's own half is what is left - and it is blind to an
    # incident this long, which is what tells the two readings apart here.
    a_window = a_window_of(
        [CALM_ERROR_RATE] * calm_minutes + [_AN_INCIDENTS_RATE] * _LONGER_THAN_ITS_CALM
    )
    the_onset = a_window[calm_minutes].bucket_id

    Scenario() \
        .given(a_window) \
        .when(lambda: persists_above_its_calm(a_window, DEFAULT_THRESHOLDS, onset=the_onset)) \
        .then(the_answer_was(expected=seen))


@pytest.mark.unit
def test_an_incident_nobody_dated_is_judged_by_the_whole_window() -> None:
    a_window = a_window_of(
        [CALM_ERROR_RATE] * _JUST_ENOUGH_CALM + [_AN_INCIDENTS_RATE] * _LONGER_THAN_ITS_CALM
    )

    Scenario() \
        .given(a_window) \
        .when(lambda: persists_above_its_calm(a_window, DEFAULT_THRESHOLDS, onset=None)) \
        .then(the_answer_was(expected=False))


@pytest.mark.unit
def test_a_series_missing_from_part_of_the_calm_is_still_cut_at_the_onset() -> None:
    # The rule's series alone moved, and it was first read thirty-five minutes in.
    # Its missing readings dropped before the cut, the calm would run as many
    # minutes past the onset - into the incident, whose own level would then be
    # its calm.
    some_quiet_value = 1.0
    some_minutes_unread = 35
    some_shares: list[float | None] = (
        [None] * some_minutes_unread
        + [some_quiet_value] * _JUST_ENOUGH_CALM
        + [some_quiet_value * 30] * _LONGER_THAN_ITS_CALM
    )
    a_window = a_window_of([CALM_ERROR_RATE] * len(some_shares), rule_readings=some_shares)
    the_onset = a_window[some_minutes_unread + _JUST_ENOUGH_CALM].bucket_id

    Scenario() \
        .given(a_window) \
        .when(lambda: persists_above_its_calm(a_window, DEFAULT_THRESHOLDS, onset=the_onset)) \
        .then(the_answer_was(expected=True))


@pytest.mark.unit
@pytest.mark.parametrize(("rate_during", "rises"), [
    pytest.param(_AN_INCIDENTS_RATE, True, id="above where the service stood"),
    pytest.param(CALM_ERROR_RATE, False, id="no higher than it")
])
def test_whether_anything_rose_above_the_calm_is_told_from_whether_it_came_back(
    rate_during: float, *, rises: bool
) -> None:
    # Where nothing did, every minute reads as recovered, so this is the question
    # that has to be asked before that answer is worth anything. One minute is
    # enough: whether it persisted is another question.
    a_window = a_window_of([CALM_ERROR_RATE] * _JUST_ENOUGH_CALM + [rate_during])
    the_onset = a_window[_JUST_ENOUGH_CALM].bucket_id

    Scenario() \
        .given(a_window) \
        .when(lambda: rises_above_its_calm(a_window, DEFAULT_THRESHOLDS, onset=the_onset)) \
        .then(the_answer_was(expected=rises))


@pytest.mark.unit
@pytest.mark.parametrize(("calm_minutes", "the_incidents", "too_little"), [
    pytest.param(_JUST_ENOUGH_CALM - 1, _JUST_ENOUGH_CALM, True,
                 id="the incident is most of what is left"),
    pytest.param(_JUST_ENOUGH_CALM - 1, _JUST_ENOUGH_CALM - 2, False,
                 id="a short incident leaves the window's own calm"),
    pytest.param(_JUST_ENOUGH_CALM, _LONGER_THAN_ITS_CALM, False,
                 id="enough calm before however long the incident")
])
def test_a_window_has_lost_the_calm_where_little_is_left_and_the_incident_is_half_of_it(
    calm_minutes: int, the_incidents: int, *, too_little: bool
) -> None:
    a_window = a_window_of(
        [CALM_ERROR_RATE] * calm_minutes + [_AN_INCIDENTS_RATE] * (the_incidents + 1)
    )
    # An onset an alert stated is dated to its second, and the minute holding it
    # is the incident's.
    the_onset = a_window[calm_minutes].bucket_id + timedelta(seconds=30)
    the_action = a_window[calm_minutes + the_incidents].bucket_id

    Scenario() \
        .given(a_window) \
        .when(lambda: has_too_little_calm_before(a_window, the_onset, the_action)) \
        .then(the_answer_was(expected=too_little))


@pytest.mark.unit
@pytest.mark.parametrize(("calm_again_for", "rate_since_the_action", "in_part"), [
    pytest.param(0, CALM_ERROR_RATE, True, id="up as the action came, and gone since"),
    pytest.param(0, _AN_INCIDENTS_RATE, False, id="up as the action came, and up since"),
    pytest.param(5, CALM_ERROR_RATE, False, id="gone some minutes before the action")
])
def test_part_of_an_incident_came_back_only_where_it_was_up_until_the_action(
    calm_again_for: int, rate_since_the_action: float, *, in_part: bool
) -> None:
    # The tail settled higher for most of the window, so the window's own
    # quietest half takes that for ordinary and sees the error rate alone.
    some_minutes_failing = 5
    error_rates = (
        [CALM_ERROR_RATE] * (_JUST_ENOUGH_CALM + _LONGER_THAN_ITS_CALM)
        + [_AN_INCIDENTS_RATE] * some_minutes_failing
        + [CALM_ERROR_RATE] * calm_again_for
    )
    a_window = a_window_of(
        error_rates + [rate_since_the_action] * 3,
        p99_ms_values=[CALM_P99_MS] * _JUST_ENOUGH_CALM
        + [CALM_P99_MS * 2] * (len(error_rates) + 3 - _JUST_ENOUGH_CALM)
    )
    the_action = a_window[len(error_rates)].bucket_id

    Scenario() \
        .given(a_window) \
        .when(lambda: has_recovered_in_part_since(
            a_window, the_action, DEFAULT_THRESHOLDS, onset=None, acted_in=the_action
        )) \
        .then(the_answer_was(expected=in_part))


_HIGHER_MEMORY = CALM_MEMORY_BYTES * 9 // 5


class _AMinuteOf(NamedTuple):
    """What one minute reads, calm wherever it does not say."""

    error_rate: float = CALM_ERROR_RATE
    p50_ms: int = CALM_P50_MS
    p95_ms: int = CALM_P95_MS
    p99_ms: int = CALM_P99_MS
    memory_bytes: int = CALM_MEMORY_BYTES


_CALM = _AMinuteOf()
_FAILING = _AMinuteOf(error_rate=_AN_INCIDENTS_RATE)
_SLOW = _AMinuteOf(p50_ms=CALM_P50_MS * 3, p95_ms=CALM_P95_MS * 3, p99_ms=CALM_P99_MS * 3)
_SLOW_BUT_FOR_ITS_TAIL = _SLOW._replace(p99_ms=CALM_P99_MS)
_HEAVY = _AMinuteOf(memory_bytes=_HIGHER_MEMORY)
_FAILING_AND_HEAVY = _FAILING._replace(memory_bytes=_HIGHER_MEMORY)
_SLOW_AND_HEAVY = _SLOW._replace(memory_bytes=_HIGHER_MEMORY)


@pytest.mark.unit
@pytest.mark.parametrize(("before_the_change", "until_in_force", "since", "in_part"), [
    pytest.param([_FAILING_AND_HEAVY] * 15, [_FAILING_AND_HEAVY], [_HEAVY] * 3, True,
                 id="the errors ended, the memory stayed"),
    pytest.param([_HEAVY] * 45 + [_FAILING_AND_HEAVY] * 15, [_FAILING_AND_HEAVY], [_HEAVY] * 3,
                 True, id="the errors ended, the memory was up for an hour and stayed"),
    pytest.param([_SLOW_AND_HEAVY] * 15, [_SLOW_AND_HEAVY], [_HEAVY] * 3, True,
                 id="the slowdown ended, the memory stayed"),
    pytest.param([_FAILING_AND_HEAVY] * 15, [_FAILING_AND_HEAVY], [_FAILING] * 3, True,
                 id="the memory came down, the errors go on"),
    # Five minutes in which the new revision's replicas took over, one by one.
    pytest.param([_FAILING_AND_HEAVY] * 15, [_FAILING_AND_HEAVY] + [_HEAVY] * 5, [_HEAVY] * 3,
                 True, id="the errors ended while the change rolled out"),
    pytest.param([_FAILING_AND_HEAVY] * 15, [_FAILING_AND_HEAVY], [_FAILING_AND_HEAVY] * 3,
                 False, id="nothing came back"),
    pytest.param([_FAILING_AND_HEAVY] * 15, [_FAILING_AND_HEAVY],
                 [_HEAVY] + [_FAILING_AND_HEAVY] * 2, False, id="the errors paused and went on"),
    pytest.param([_FAILING_AND_HEAVY] * 15 + [_HEAVY] * 5, [_HEAVY], [_HEAVY] * 3, False,
                 id="the errors had ended before the change"),
    pytest.param([_HEAVY] * 14 + [_FAILING_AND_HEAVY], [_HEAVY], [_HEAVY] * 3, False,
                 id="one stray minute of errors is nothing to come back from"),
    pytest.param([_SLOW] * 15, [_SLOW], [_SLOW_BUT_FOR_ITS_TAIL] * 3, False,
                 id="the tail reads clear while the rest is slow")
])
def test_part_of_the_incident_came_back_where_one_thing_that_was_up_at_the_change_is_clear(
    before_the_change: list[_AMinuteOf],
    until_in_force: list[_AMinuteOf],
    since: list[_AMinuteOf],
    *, in_part: bool
) -> None:
    # What stayed up had been up too briefly for the window's own quietest half to take it
    # for ordinary, so by that nothing came back, and a change that had ended the rest was
    # put back.
    calm = [_CALM] * 200
    a_window = _a_window_reading(calm + before_the_change + until_in_force + since)
    the_onset = a_window[len(calm)].bucket_id
    the_change = a_window[len(calm) + len(before_the_change)].bucket_id
    in_force_from = a_window[-len(since)].bucket_id

    Scenario() \
        .given(a_window) \
        .when(lambda: has_recovered_in_part_since(
            a_window, in_force_from, DEFAULT_THRESHOLDS, onset=the_onset, acted_in=the_change
        )) \
        .then(the_answer_was(expected=in_part))


@pytest.mark.unit
def test_an_earlier_incident_makes_a_stray_minute_no_part_of_this_one() -> None:
    # The service failed for a while hours before, so its errors have a level to fall
    # from. In this incident one minute failed, just before the change.
    calm_before, an_earlier_incident, calm_after = [_CALM] * 100, [_FAILING] * 5, [_CALM] * 100
    this_one = [_HEAVY] * 14 + [_FAILING_AND_HEAVY]
    a_window = _a_window_reading(
        calm_before + an_earlier_incident + calm_after + this_one + [_HEAVY] * 4
    )
    the_change_at = len(a_window) - 4

    Scenario() \
        .given(a_window) \
        .when(lambda: has_recovered_in_part_since(
            a_window, a_window[the_change_at + 1].bucket_id, DEFAULT_THRESHOLDS,
            onset=a_window[the_change_at - len(this_one)].bucket_id,
            acted_in=a_window[the_change_at].bucket_id
        )) \
        .then(the_answer_was(expected=False))


@pytest.mark.unit
def test_errors_pausing_as_the_change_was_made_are_seen_as_far_back_as_they_pause() -> None:
    # Three clear minutes is a pause this service keeps taking, so four before the change
    # are not yet its errors having ended without it. The onset is dated at the last of
    # them, after which no pause has repeated.
    calm = [_CALM] * 200
    flapping = ([_FAILING_AND_HEAVY] * 2 + [_HEAVY] * 3) * 6
    paused = [_HEAVY] * 4
    a_window = _a_window_reading(
        calm + flapping + [_FAILING_AND_HEAVY] * 2 + paused + [_HEAVY] * 5
    )
    the_onset_at = len(calm) + len(flapping)
    the_change_at = the_onset_at + 2 + len(paused)

    Scenario() \
        .given(a_window) \
        .when(lambda: has_recovered_in_part_since(
            a_window, a_window[the_change_at + 1].bucket_id, DEFAULT_THRESHOLDS,
            onset=a_window[the_onset_at].bucket_id, acted_in=a_window[the_change_at].bucket_id
        )) \
        .then(the_answer_was(expected=True))


@pytest.mark.unit
def test_errors_clear_by_luck_as_the_change_was_made_are_seen_as_far_back_as_luck_goes(
) -> None:
    # One request in ten failed and by luck none did in the three minutes before the
    # change. No pause repeats: it is how few requests there are that says to look back.
    calm, up_before_them, since = 300, 45, 30
    errors = [0.1] * 12 + [0.0] * 3
    the_change_at = calm + up_before_them + len(errors)
    a_window = a_window_of(
        [0.0] * (calm + up_before_them) + errors + [0.0] * since,
        memory_bytes=_memory_settling_higher(calm, up_before_them + len(errors) + since),
        requests_a_minute=_A_FEW_REQUESTS
    )

    Scenario() \
        .given(a_window) \
        .when(lambda: has_recovered_in_part_since(
            a_window, a_window[the_change_at].bucket_id, DEFAULT_THRESHOLDS,
            onset=a_window[calm].bucket_id, acted_in=a_window[the_change_at].bucket_id
        )) \
        .then(the_answer_was(expected=True))


@pytest.mark.unit
@pytest.mark.parametrize("the_first_lasts", [
    pytest.param(1, id="single minutes"),
    pytest.param(2, id="the first of them two minutes long")
])
def test_evenly_spaced_strays_of_the_calm_are_no_pause_the_incident_has_to_outlast(
    the_first_lasts: int
) -> None:
    # A failing minute after every nine, hours before. Taken for this incident's rhythm
    # they would ask its errors to stay away for ten minutes, and three have been read.
    strays = [_FAILING] * (the_first_lasts - 1) + ([_FAILING] + [_CALM] * 9) * 4
    calm = [_CALM] * 160
    a_window = _a_window_reading(
        strays + calm + [_FAILING_AND_HEAVY] * 16 + [_HEAVY] * 3
    )
    the_change_at = len(a_window) - 4

    Scenario() \
        .given(a_window) \
        .when(lambda: has_recovered_in_part_since(
            a_window, a_window[the_change_at + 1].bucket_id, DEFAULT_THRESHOLDS,
            onset=a_window[len(strays) + len(calm)].bucket_id,
            acted_in=a_window[the_change_at].bucket_id
        )) \
        .then(the_answer_was(expected=True))


@pytest.mark.unit
def test_a_heap_a_new_process_emptied_is_no_part_of_the_incident_that_came_back() -> None:
    # Any restart empties it, one that ended nothing included.
    calm, during, since = 200, 15, 3
    as_read = _a_window_reading(
        [_CALM] * calm + [_FAILING_AND_HEAVY] * (during + 1) + [_FAILING] * since
    )
    a_window = as_read[:-since] + [
        bucket.model_copy(update={
            "process_start_time_seconds": bucket.bucket_id.timestamp()
        })
        for bucket in as_read[-since:]
    ]

    Scenario() \
        .given(a_window) \
        .when(lambda: has_recovered_in_part_since(
            a_window, a_window[-since].bucket_id, DEFAULT_THRESHOLDS,
            onset=a_window[calm].bucket_id, acted_in=a_window[calm + during].bucket_id
        )) \
        .then(the_answer_was(expected=False))


@pytest.mark.unit
def test_the_paging_rules_own_series_coming_back_is_part_of_the_incident_that_did() -> None:
    calm, during, since = 200, 16, 3
    a_quiet_queue, a_backed_up_one = 10.0, 90.0
    a_window = a_window_of(
        [CALM_ERROR_RATE] * (calm + during + since),
        memory_bytes=_memory_settling_higher(calm, during + since),
        rule_readings=([a_quiet_queue] * calm + [a_backed_up_one] * during
                       + [a_quiet_queue] * since)
    )

    Scenario() \
        .given(a_window) \
        .when(lambda: has_recovered_in_part_since(
            a_window, a_window[calm + during].bucket_id, DEFAULT_THRESHOLDS,
            onset=a_window[calm].bucket_id, acted_in=a_window[calm + during - 1].bucket_id
        )) \
        .then(the_answer_was(expected=True))


@pytest.mark.unit
def test_a_pause_a_flapping_service_keeps_taking_is_not_part_of_it_coming_back() -> None:
    # Two failing minutes and three clear ones, over and over, and the revert changed
    # nothing. The onset is dated at the last of them, after which no pause has repeated.
    calm = [_CALM] * 200
    flapping = ([_FAILING_AND_HEAVY] * 2 + [_HEAVY] * 3) * 6
    the_last_failing = [_FAILING_AND_HEAVY] * 2
    one_more_pause = [_HEAVY] * 3
    a_window = _a_window_reading(calm + flapping + the_last_failing + one_more_pause)
    the_change_at = len(calm) + len(flapping) + 1

    Scenario() \
        .given(a_window) \
        .when(lambda: has_recovered_in_part_since(
            a_window, a_window[the_change_at + 1].bucket_id, DEFAULT_THRESHOLDS,
            onset=a_window[the_change_at - 1].bucket_id,
            acted_in=a_window[the_change_at].bucket_id
        )) \
        .then(the_answer_was(expected=False))


def _a_window_reading(minutes: list[_AMinuteOf]) -> list[MetricBucket]:
    return a_window_of(
        [minute.error_rate for minute in minutes],
        p50_ms_values=[minute.p50_ms for minute in minutes],
        p95_ms_values=[minute.p95_ms for minute in minutes],
        p99_ms_values=[minute.p99_ms for minute in minutes],
        memory_bytes=[minute.memory_bytes for minute in minutes]
    )


def _no_minute_read_as_a_recovery() -> Assertion[dict[str, bool]]:
    """No minute of a running cycle is one the incident has recovered from.

    Named minutes in the message rather than a count: which of them read as a
    recovery says whether the rule is wrong about the clear minute, about the
    minute after it, or about the whole stretch, and a count says none of that.
    """
    def assertion(answers: dict[str, bool]) -> bool:
        recovered = sorted(minute for minute, yes in answers.items() if yes)

        if recovered:
            raise AssertionError(
                f"Expected no minute of a service that is clear one minute in "
                f"three to read as a recovery, and [{recovered}] did."
            )

        return True

    return assertion


def _every_poll_agreed_it_had_recovered() -> Assertion[dict[int, bool]]:
    """That every window length answered that the incident had recovered.

    Named by how long each poll waited rather than counted, because which
    lengths disagreed says where the level went wrong: the short ones mean it is
    being read off too little, the middle ones that the minutes since the action
    are in it, and the long ones that the baseline has re-learned the plateau.
    """
    def every_poll_agreed_it_had_recovered(answers: dict[int, bool]) -> bool:
        disagreed = sorted(held for held, recovered in answers.items() if not recovered)

        if disagreed:
            raise AssertionError(
                f"A service that shed most of its rise and then held still has "
                f"recovered however long anybody waits to ask, and the polls that "
                f"waited [{disagreed}] minutes answered that it had not: [{answers}]."
            )

        return True

    return every_poll_agreed_it_had_recovered


def _the_minute_after(bucket_id: datetime) -> datetime:
    return bucket_id + timedelta(minutes=1)


def _back_to_normal_at(expected: datetime | None) -> Assertion[datetime | None]:
    """That the service was back inside the range it keeps when nothing is
    wrong from this minute - or, for `None`, at no minute the window holds."""
    def back_to_normal_at(minute: datetime | None) -> bool:
        if minute != expected:
            raise AssertionError(
                f"Expected the service back to normal from [{_said(expected)}], and it was "
                f"[{_said(minute)}]."
            )

        return True

    return back_to_normal_at


# A service that answers so few requests that one failure is a tenth of its minute,
# and one that answers enough for a failure to be lost among them.
_A_FEW_REQUESTS = 10
_MANY_REQUESTS = 200

# A calm in which nothing failed, and an incident failing three requests in ten.
_NOTHING_FAILED = [0.0] * 40
_THREE_IN_TEN = 0.3


@pytest.mark.unit
def test_over_a_calm_of_noughts_a_minute_with_a_failure_in_it_is_not_the_incident_over() -> None:
    # A service that fails a request now and then, so its bar stands above one failure
    # in ten. Measured down to that bar, an incident was over at the first minute that
    # failed once - which an incident still going does as well.
    one_failure = 1 / _A_FEW_REQUESTS
    a_window = a_window_of(
        ([0.0] * 9 + [one_failure]) * 6 + [_THREE_IN_TEN] * 10 + [one_failure] * 10,
        requests_a_minute=_A_FEW_REQUESTS
    )
    the_onset = a_window[60].bucket_id
    the_action = a_window[70].bucket_id

    Scenario() \
        .given(a_window) \
        .when(lambda: has_recovered_since(a_window, the_action, DEFAULT_THRESHOLDS,
                                          onset=the_onset)) \
        .then(the_answer_was(expected=False))


@pytest.mark.unit
@pytest.mark.parametrize(("requests_a_minute", "minutes"), [
    # None of ten requests fails in 28 minutes of a thousand at three in ten: one
    # clear minute is not rare enough to be a recovery, and two running are.
    pytest.param(_A_FEW_REQUESTS, 2, id="few requests"),
    pytest.param(_MANY_REQUESTS, 1, id="many requests")
])
def test_a_recovery_holds_for_as_long_as_the_incident_could_read_clear_by_luck(
    requests_a_minute: int, minutes: int
) -> None:
    a_window = a_window_of(_NOTHING_FAILED + [_THREE_IN_TEN] * 10,
                           requests_a_minute=requests_a_minute)
    the_onset = a_window[len(_NOTHING_FAILED)].bucket_id

    Scenario() \
        .given(a_window) \
        .when(lambda: minutes_a_recovery_must_hold(a_window, DEFAULT_THRESHOLDS,
                                                   onset=the_onset)) \
        .then(the_answer_was(expected=minutes))


@pytest.mark.unit
def test_failures_before_the_incident_do_not_lengthen_the_wait_for_its_end() -> None:
    # The errors are another incident's, long over, and this one is slowness: a
    # reading of it is not a count of requests, and does not read clear by luck.
    another_incident = [_THREE_IN_TEN] * 3
    error_rates = _NOTHING_FAILED + another_incident + _NOTHING_FAILED + [0.0] * 10
    the_slowness = [CALM_P95_MS] * (len(error_rates) - 10) + [CALM_P95_MS * 5] * 10
    a_window = a_window_of(error_rates, p95_ms_values=the_slowness,
                           requests_a_minute=_A_FEW_REQUESTS)
    the_onset = a_window[-10].bucket_id

    Scenario() \
        .given(a_window) \
        .when(lambda: minutes_a_recovery_must_hold(a_window, DEFAULT_THRESHOLDS,
                                                   onset=the_onset)) \
        .then(the_answer_was(expected=1))


@pytest.mark.unit
def test_failing_parted_by_more_clear_minutes_than_an_incident_pauses_for_is_not_one_incident(
) -> None:
    # Bad for two minutes in every thirty, and clear between for longer than the twenty
    # that end an incident. Only the last two were going on as the window ends, and
    # those never read clear by luck: what asks for the wait is the rhythm.
    bad_now_and_then = ([_THREE_IN_TEN] * 2 + [0.0] * 28) * 2 + [_THREE_IN_TEN] * 2
    a_window = a_window_of(_NOTHING_FAILED + bad_now_and_then,
                           requests_a_minute=_A_FEW_REQUESTS)
    the_onset = a_window[len(_NOTHING_FAILED)].bucket_id
    one_more_than_its_pause = 29

    Scenario() \
        .given(a_window) \
        .when(lambda: minutes_a_recovery_must_hold(a_window, DEFAULT_THRESHOLDS,
                                                   onset=the_onset)) \
        .then(the_answer_was(expected=one_more_than_its_pause))


# What follows is written as minutes clear and minutes slow by turns, the first of them clear.
_STRAYS_OF_THE_CALM_THEN_A_STEP = (60, 2, 40, 1, 40, 1, 90, 12, 3)
_A_STRAY_INSIDE_A_CYCLE = (60, 3, 57, 3, 20, 1, 36, 3, 3)
_ONE_PAUSE_OF_THAT_CYCLE = 57


@pytest.mark.unit
@pytest.mark.parametrize(("by_turns", "dated_at_turn", "must_hold"), [
    pytest.param(_STRAYS_OF_THE_CALM_THEN_A_STEP, 7, 1, id="two strays as far apart, hours before"),
    pytest.param(_STRAYS_OF_THE_CALM_THEN_A_STEP, None, 41, id="the same, dated by nothing"),
    pytest.param(_A_STRAY_INSIDE_A_CYCLE, 1, _ONE_PAUSE_OF_THAT_CYCLE + 1,
                 id="a stray inside one pause of a cycle"),
    pytest.param(_A_STRAY_INSIDE_A_CYCLE, 7, _ONE_PAUSE_OF_THAT_CYCLE + 1,
                 id="the same, dated at its last run"),
    pytest.param((60, 3, 6, 1, 6, 1, 6, 1, 2), 1, 7, id="single minutes after a run that lasted"),
    pytest.param((60, 2, 5, 1, 5, 1, 19, 12, 3), 7, 6, id="nineteen clear minutes before the step"),
    pytest.param((60, 2, 5, 1, 5, 1, 20, 12, 3), 7, 1, id="twenty clear minutes before the step"),
    pytest.param((60, 3, 6, 1, 6, 1, 25, 2, 3), 5, 7, id="dated at the last run of its stretch"),
    pytest.param((60, 1, 7, 1, 7, 1, 7, 1, 2), 1, 8, id="single minutes and no run that lasts"),
    pytest.param((60, 1, 9, 1, 9, 12, 3), 5, 1, id="single minutes before the first that lasted"),
    # Seven clear minutes once between two that lasted, and once beside a stray.
    pytest.param((60, 3, 7, 3, 40, 3, 7, 1, 3), 5, 1, id="as long once in each place"),
    pytest.param((60, 2, 5, 1, 5, 1, 60, 1, 3), 7, 1, id="nothing that lasts where it is dated")
])
def test_a_recovery_has_to_outlast_the_pauses_of_the_incident_and_no_others(
    by_turns: tuple[int, ...], dated_at_turn: int | None, must_hold: int
) -> None:
    a_window = _a_window_clear_and_slow_by(by_turns)
    onset = (a_window[sum(by_turns[:dated_at_turn])].bucket_id
             if dated_at_turn is not None else None)

    Scenario() \
        .given(a_window) \
        .when(lambda: minutes_a_recovery_must_hold(a_window, DEFAULT_THRESHOLDS, onset=onset)) \
        .then(the_answer_was(expected=must_hold))


@pytest.mark.unit
@pytest.mark.parametrize(("by_turns", "recovered"), [
    # Asked to hold for the forty minutes between two strays, an action that had ended the
    # incident was refuted and put back.
    pytest.param(_STRAYS_OF_THE_CALM_THEN_A_STEP, True, id="a step, strays hours before it"),
    # The stray made its pauses unequal, so none was taken twice and the first clear minute
    # confirmed an action that had done nothing.
    pytest.param(_A_STRAY_INSIDE_A_CYCLE, False, id="one more pause of a cycle")
])
def test_a_service_has_recovered_where_it_has_outlasted_the_incidents_own_pauses(
    by_turns: tuple[int, ...], *, recovered: bool
) -> None:
    a_window = _a_window_clear_and_slow_by(by_turns)
    clear_since = by_turns[-1]
    the_last_run = clear_since + by_turns[-2]

    Scenario() \
        .given(a_window) \
        .when(lambda: has_recovered_since(
            a_window, a_window[-clear_since].bucket_id, DEFAULT_THRESHOLDS,
            onset=a_window[-the_last_run].bucket_id
        )) \
        .then(the_answer_was(expected=recovered))


def _a_window_clear_and_slow_by(by_turns: Sequence[int]) -> list[MetricBucket]:
    p95_ms_values = [
        CALM_P95_MS * 5 if turn % 2 else CALM_P95_MS
        for turn, minutes in enumerate(by_turns)
        for _ in range(minutes)
    ]

    return a_window_of([0.0] * len(p95_ms_values), p95_ms_values=p95_ms_values)


@pytest.mark.unit
def test_errors_over_long_before_do_not_lengthen_the_wait_for_later_ones_to_end() -> None:
    # Two bad minutes, twenty-five clear, then six bad ones. Taken as one stretch they
    # failed so few of their requests that seven clear minutes would be asked for.
    a_window = a_window_of(
        _NOTHING_FAILED + [_THREE_IN_TEN] * 2 + [0.0] * 25 + [_THREE_IN_TEN] * 6,
        requests_a_minute=_A_FEW_REQUESTS
    )
    the_onset = a_window[len(_NOTHING_FAILED)].bucket_id

    Scenario() \
        .given(a_window) \
        .when(lambda: minutes_a_recovery_must_hold(a_window, DEFAULT_THRESHOLDS,
                                                   onset=the_onset)) \
        .then(the_answer_was(expected=2))


@pytest.mark.unit
def test_errors_from_before_the_onset_do_not_lengthen_the_wait_for_the_incident_to_end(
) -> None:
    # Two bad minutes came and went a quarter of an hour before the incident began. They
    # are none of it, and counted in they make it one that is often clear.
    before_it_began = [_THREE_IN_TEN] * 2 + [0.0] * 15
    a_window = a_window_of(_NOTHING_FAILED + before_it_began + [_THREE_IN_TEN] * 6,
                           requests_a_minute=_A_FEW_REQUESTS)
    the_onset = a_window[len(_NOTHING_FAILED) + len(before_it_began)].bucket_id

    Scenario() \
        .given(a_window) \
        .when(lambda: minutes_a_recovery_must_hold(a_window, DEFAULT_THRESHOLDS,
                                                   onset=the_onset)) \
        .then(the_answer_was(expected=2))


@pytest.mark.unit
@pytest.mark.parametrize("requests_a_minute", [
    pytest.param(_MANY_REQUESTS, id="longer than the window"),
    # Where chance never fails as many as a clear minute may, no wait is long enough.
    pytest.param(100_000, id="for ever")
])
def test_a_recovery_is_asked_to_hold_no_longer_than_past_the_window_s_end(
    requests_a_minute: int
) -> None:
    # Two bad minutes and two stray ones, too far apart to be a rhythm and too near to be
    # another incident: most minutes of such an incident are clear.
    errors = ([_THREE_IN_TEN] * 2 + [CALM_ERROR_RATE] * 19 + [_THREE_IN_TEN]
              + [CALM_ERROR_RATE] * 17 + [_THREE_IN_TEN])
    a_window = a_window_of([CALM_ERROR_RATE] * 40 + errors,
                           requests_a_minute=requests_a_minute)
    the_onset = a_window[40].bucket_id

    Scenario() \
        .given(a_window) \
        .when(lambda: minutes_a_recovery_must_hold(a_window, DEFAULT_THRESHOLDS,
                                                   onset=the_onset)) \
        .then(the_answer_was(expected=len(a_window) + 1))


@pytest.mark.unit
def test_a_stray_failure_long_after_an_incident_does_not_keep_its_end_from_being_dated(
) -> None:
    # Two minutes failed one request of their four, and one more did half an hour on.
    # Taken as one stretch, they are an incident that is clear for most of its length,
    # and no clear stretch inside it would be long enough.
    one_of_four = 1 / 4
    a_window = a_window_of(
        _NOTHING_FAILED + [one_of_four] * 2 + [0.0] * 30 + [one_of_four] + [0.0] * 5,
        requests_a_minute=4
    )
    the_onset = a_window[len(_NOTHING_FAILED)].bucket_id
    the_minute_after_it = a_window[len(_NOTHING_FAILED) + 2].bucket_id

    Scenario() \
        .given(a_window) \
        .when(lambda: find_recovery(a_window, DEFAULT_THRESHOLDS, since=the_onset)) \
        .then(_the_recovery_is(the_minute_after_it))


@pytest.mark.unit
def test_an_incident_that_fails_less_and_less_is_not_over_at_its_first_clear_minutes(
) -> None:
    # Two failing minutes, then one after five clear ones and one after seven. By the first
    # two alone, five clear minutes would end it.
    one_of_four = 1 / 4
    fading = [one_of_four] * 2 + [0.0] * 5 + [one_of_four] + [0.0] * 7 + [one_of_four]
    a_window = a_window_of(_NOTHING_FAILED + fading + [0.0] * 20, requests_a_minute=4)
    the_onset = a_window[len(_NOTHING_FAILED)].bucket_id
    the_minute_after_it = a_window[len(_NOTHING_FAILED) + len(fading)].bucket_id

    Scenario() \
        .given(a_window) \
        .when(lambda: find_recovery(a_window, DEFAULT_THRESHOLDS, since=the_onset)) \
        .then(_the_recovery_is(the_minute_after_it))


@pytest.mark.unit
def test_a_service_is_back_to_normal_only_past_a_minute_clear_by_luck_however_long_ago(
) -> None:
    # What rules out luck is read from the errors going on where the looking starts, and
    # half an hour of calm after them does not make its first clear minute any surer.
    failing = [_THREE_IN_TEN] * 6
    a_window = a_window_of(
        _NOTHING_FAILED + failing + [0.0] + [_THREE_IN_TEN] + [0.0] * 30,
        requests_a_minute=_A_FEW_REQUESTS
    )
    the_onset = a_window[len(_NOTHING_FAILED)].bucket_id
    the_first_clear_minute = a_window[len(_NOTHING_FAILED) + len(failing)].bucket_id
    the_first_that_lasted = a_window[len(_NOTHING_FAILED) + len(failing) + 2].bucket_id

    Scenario() \
        .given(a_window) \
        .when(lambda: find_back_to_normal(a_window, DEFAULT_THRESHOLDS,
                                          since=the_first_clear_minute, onset=the_onset)) \
        .then(_the_recovery_is(the_first_that_lasted))


@pytest.mark.unit
def test_an_incident_that_is_mostly_clear_has_not_ended_for_being_clear_longer_than_it_pauses(
) -> None:
    # Four failures in twenty-four minutes of four requests: such an incident shows
    # twenty-seven clear minutes running once in a hundred times. Twenty-two part it from
    # the next one, and do not yet say the action ended it.
    one_of_four, clear_since = 1 / 4, 22
    errors = ([one_of_four] * 2 + [0.0] * 12 + [one_of_four] + [0.0] * 8 + [one_of_four])
    a_window = a_window_of(_NOTHING_FAILED + errors + [0.0] * clear_since,
                           requests_a_minute=4)
    the_onset = a_window[len(_NOTHING_FAILED)].bucket_id
    the_action = a_window[-clear_since].bucket_id

    Scenario() \
        .given(a_window) \
        .when(lambda: has_recovered_since(a_window, the_action, DEFAULT_THRESHOLDS,
                                          onset=the_onset)) \
        .then(the_answer_was(expected=False))


@pytest.mark.unit
def test_errors_that_opened_a_slowdown_do_not_lengthen_the_wait_for_its_end() -> None:
    # An hour of slowness, opened by three failing minutes and with one stray one in
    # the quiet that followed them. Read as one stretch of failing, they were an incident
    # so mild that no number of clear minutes could end it.
    calm, slow, since = 100, 60, 10
    error_rates = ([CALM_ERROR_RATE] * calm + [0.09, 0.12, 0.06] + [CALM_ERROR_RATE] * 19
                   + [0.045] + [CALM_ERROR_RATE] * 37 + [CALM_ERROR_RATE] * since)
    a_window = a_window_of(
        error_rates,
        p95_ms_values=[CALM_P95_MS] * calm + [CALM_P95_MS * 3] * slow + [CALM_P95_MS] * since,
        requests_a_minute=_MANY_REQUESTS
    )
    the_onset = a_window[calm].bucket_id

    Scenario() \
        .given(a_window) \
        .when(lambda: find_recovery(a_window, DEFAULT_THRESHOLDS, since=the_onset)) \
        .then(_the_recovery_is(a_window[calm + slow].bucket_id))


@pytest.mark.unit
def test_a_clear_minute_before_the_incidents_last_failing_one_is_not_its_end() -> None:
    # Six failing minutes, a clear one, and one more; then a stray one half an hour on.
    # Two clear minutes running are needed where one reads clear by luck, so the end is
    # after the last of them, and the stray one is no part of it.
    a_window = a_window_of(
        _NOTHING_FAILED + [_THREE_IN_TEN] * 6 + [0.0] + [_THREE_IN_TEN]
        + [0.0] * 30 + [_THREE_IN_TEN] + [0.0] * 5,
        requests_a_minute=_A_FEW_REQUESTS
    )
    the_onset = a_window[len(_NOTHING_FAILED)].bucket_id
    the_first_clear_minute_that_lasted = a_window[len(_NOTHING_FAILED) + 8].bucket_id

    Scenario() \
        .given(a_window) \
        .when(lambda: find_recovery(a_window, DEFAULT_THRESHOLDS, since=the_onset)) \
        .then(_the_recovery_is(the_first_clear_minute_that_lasted))


@pytest.mark.unit
@pytest.mark.parametrize(("failing", "slower_by"), [
    pytest.param(_THREE_IN_TEN, 1, id="the action ended errors"),
    pytest.param(CALM_ERROR_RATE, 3, id="the action ended a slowdown")
])
def test_a_blip_hours_before_does_not_hide_that_part_of_the_incident_cleared(
    failing: float, slower_by: int
) -> None:
    # Memory settled higher for good, and what was wrong besides it went with the action.
    # Two failing minutes hours earlier were taken for the start of the errors, and the
    # wait they asked for was longer than the window, so an action that had worked was
    # said to have cleared nothing and put back.
    before, lasted, since = 342, 15, 3
    the_action_at = before + lasted
    a_blip, higher_for = 0.045, 200
    error_rates = [CALM_ERROR_RATE] * before + [failing] * lasted + [CALM_ERROR_RATE] * since
    error_rates[the_action_at - 280:the_action_at - 278] = [a_blip] * 2
    a_window = a_window_of(
        error_rates,
        p95_ms_values=([CALM_P95_MS] * before + [CALM_P95_MS * slower_by] * lasted
                       + [CALM_P95_MS] * since),
        memory_bytes=_memory_settling_higher(the_action_at - higher_for, higher_for + since),
        requests_a_minute=_MANY_REQUESTS
    )

    Scenario() \
        .given(a_window) \
        .when(lambda: has_recovered_in_part_since(
            a_window, a_window[the_action_at].bucket_id, DEFAULT_THRESHOLDS,
            onset=None, acted_in=a_window[the_action_at].bucket_id
        )) \
        .then(the_answer_was(expected=True))


@pytest.mark.unit
def test_part_of_the_incident_that_paused_as_the_action_came_is_still_seen_to_have_ended(
) -> None:
    # One request in ten failed, and by luck none did in the three minutes before the
    # action. How far back to look for it is asked of the errors as the action came, not
    # of the half hour of calm since, which has forgotten them.
    before, higher_for, since = 300, 150, 30
    one_in_ten = 0.1
    errors = [one_in_ten] * 12 + [0.0] * 3
    the_action_at = before + len(errors)
    a_window = a_window_of(
        [0.0] * before + errors + [0.0] * since,
        memory_bytes=_memory_settling_higher(the_action_at - higher_for, higher_for + since),
        requests_a_minute=_A_FEW_REQUESTS
    )

    Scenario() \
        .given(a_window) \
        .when(lambda: has_recovered_in_part_since(
            a_window, a_window[the_action_at].bucket_id, DEFAULT_THRESHOLDS,
            onset=None, acted_in=a_window[the_action_at].bucket_id
        )) \
        .then(the_answer_was(expected=True))


@pytest.mark.unit
@pytest.mark.parametrize("rolled_out_for", [
    pytest.param(0, id="in force at once"),
    pytest.param(5, id="the errors ended while it rolled out")
])
def test_part_of_the_incident_clear_in_every_minute_since_has_cleared_however_few(
    rolled_out_for: int
) -> None:
    # Two clear minutes are needed to rule out luck and one has been read. It is not
    # known to be over, and it has not failed once since: that is a person's to judge.
    before, higher_for = 340, 200
    errors = [_THREE_IN_TEN, _THREE_IN_TEN, 0.0] * 5 + [_THREE_IN_TEN] * 2
    the_action_at = before + len(errors)
    a_window = a_window_of(
        [0.0] * before + errors + [0.0] * (rolled_out_for + 1),
        memory_bytes=_memory_settling_higher(the_action_at - higher_for,
                                             higher_for + rolled_out_for + 1),
        requests_a_minute=_A_FEW_REQUESTS
    )

    Scenario() \
        .given(a_window) \
        .when(lambda: has_recovered_in_part_since(
            a_window, a_window[the_action_at + rolled_out_for].bucket_id, DEFAULT_THRESHOLDS,
            onset=None, acted_in=a_window[the_action_at].bucket_id
        )) \
        .then(the_answer_was(expected=True))


@pytest.mark.unit
@pytest.mark.parametrize(("clear_between", "must_hold", "is_waited_for"), [
    # One request in eleven over the whole of it, at four requests a minute: none fails
    # in two minutes of three, and it takes twelve such running to be rare enough.
    pytest.param(4, 12, 10, id="luck is waited out for ten minutes at most"),
    # Over so much clear time it fails one request in twenty-five, and more than eight
    # minutes in ten read clear: it takes twenty-eight running to rule that out.
    pytest.param(12, 28, 13, id="a rhythm longer than that is waited out")
])
def test_a_recovery_is_waited_for_no_longer_than_ten_minutes_unless_its_rhythm_is_longer(
    clear_between: int, must_hold: int, is_waited_for: int
) -> None:
    four_requests = 4
    a_flap = [1 / four_requests] * 2 + [0.0] * clear_between
    a_window = a_window_of(_NOTHING_FAILED + a_flap * 6 + a_flap[:2],
                           requests_a_minute=four_requests)
    the_onset = a_window[len(_NOTHING_FAILED)].bucket_id

    Scenario() \
        .given(a_window) \
        .when(lambda: (
            minutes_a_recovery_must_hold(a_window, DEFAULT_THRESHOLDS, onset=the_onset),
            minutes_to_wait_for_a_recovery(a_window, DEFAULT_THRESHOLDS, onset=the_onset)
        )) \
        .then(_it_holds_for_and_is_waited_for(must_hold, is_waited_for))


@pytest.mark.unit
@pytest.mark.parametrize(("since_the_action", "clear"), [
    pytest.param([0.0], True, id="one clear minute"),
    pytest.param([0.0, _THREE_IN_TEN], False, id="a clear minute and a failing one"),
    pytest.param([_THREE_IN_TEN, _THREE_IN_TEN], False, id="still failing"),
    pytest.param([], False, id="no minute read")
])
def test_a_service_has_been_clear_since_the_action_only_in_every_minute_read(
    since_the_action: list[float], *, clear: bool
) -> None:
    up_to_the_action = _NOTHING_FAILED + [_THREE_IN_TEN] * 10
    a_window = a_window_of(up_to_the_action + [_THREE_IN_TEN], requests_a_minute=_A_FEW_REQUESTS)
    the_action = a_window[-1].bucket_id
    the_window_read = a_window_of(up_to_the_action + since_the_action,
                                  requests_a_minute=_A_FEW_REQUESTS)
    the_onset = a_window[len(_NOTHING_FAILED)].bucket_id

    Scenario() \
        .given(the_window_read) \
        .when(lambda: has_been_clear_since(the_window_read, the_action, DEFAULT_THRESHOLDS,
                                           onset=the_onset)) \
        .then(the_answer_was(expected=clear))


def _memory_settling_higher(calm_minutes: int, higher_minutes: int) -> list[int]:
    """A heap that steps up once and stays there: the level the service now runs at."""
    return [CALM_MEMORY_BYTES] * calm_minutes + [_HIGHER_MEMORY] * higher_minutes


def _it_holds_for_and_is_waited_for(must_hold: int,
                                    is_waited_for: int) -> Assertion[tuple[int, int]]:
    def it_holds_for_and_is_waited_for(measured: tuple[int, int]) -> bool:
        if measured != (must_hold, is_waited_for):
            raise AssertionError(
                f"Expected a recovery that has to hold for [{must_hold}] minutes and is "
                f"waited for [{is_waited_for}], and it was [{measured[0]}] and "
                f"[{measured[1]}]."
            )

        return True

    return it_holds_for_and_is_waited_for


def _the_recovery_is(expected: datetime) -> Assertion[datetime | None]:
    """That the incident was measured as ending at this minute."""
    def the_recovery_is(recovery: datetime | None) -> bool:
        if recovery != expected:
            raise AssertionError(
                f"Expected recovery at [{_said(expected)}], and it was [{_said(recovery)}]."
            )

        return True

    return the_recovery_is


def _it_never_recovered() -> Assertion[datetime | None]:
    """That no minute in the window reads as the incident ending.

    Separate from `_the_recovery_is`, for the reason `_no_onset_was_found` is
    separate: "it was still broken when the window ran out" is an answer, and
    a measurement bounded by it is a lower bound rather than a figure. A page
    that printed the two the same way is the defect this rule exists to end.
    """
    def it_never_recovered(recovery: datetime | None) -> bool:
        if recovery is not None:
            raise AssertionError(
                f"Expected the window to end still broken, and recovery was "
                f"reported at [{_said(recovery)}]."
            )

        return True

    return it_never_recovered


def _said(minute: datetime | None) -> str | None:
    return to_iso(minute) if minute is not None else None


def _the_waits_are(expected: dict[str, int]) -> Assertion[dict[str, int]]:
    """That each window asks a recovery to hold for exactly this many minutes.

    Every shape in one assertion rather than one test each, because the claim is
    that they *differ* - a function returning the same number for all four would
    satisfy any of them taken alone, and that function is the bug this replaces.
    """
    def the_waits_are(measured: dict[str, int]) -> bool:
        if measured != expected:
            disagreed = [
                f"[{shape}] asked for [{measured.get(shape)}] rather than [{minutes}]"
                for shape, minutes in expected.items()
                if measured.get(shape) != minutes
            ]
            raise AssertionError(
                f"Expected each shape to set its own wait, and [{'; '.join(disagreed)}]."
            )

        return True

    return the_waits_are


# The most requests a service may fail past what it failed before a change without the
# change being blamed: one in twenty.
_ONE_IN_TWENTY = 0.05


@pytest.mark.unit
@pytest.mark.parametrize(("before", "since", "failing_more_for"), [
    pytest.param([CALM_ERROR_RATE] * 5, [0.6, 0.6, 0.6], 3, id="most requests, after a calm"),
    pytest.param([CALM_ERROR_RATE] * 5, [], 0, id="no minute read since"),
    pytest.param([0.30] * 5, [0.33, 0.33], 0, id="as many as before"),
    pytest.param([0.30, 0.0, 0.0] * 2, [0.30, 0.30], 0, id="a flap no worse than its last"),
    pytest.param([0.05, 0.40, 0.05], [0.42, 0.42], 0, id="no more than the worst minute before"),
    pytest.param([0.30] * 5, [0.30 + _ONE_IN_TWENTY] * 2, 0, id="one in twenty more"),
    pytest.param([0.30] * 5, [0.36, 0.36], 2, id="past one in twenty more"),
    pytest.param([CALM_ERROR_RATE] * 5, [0.6, 0.6, CALM_ERROR_RATE], 0, id="over by the last"),
    pytest.param([CALM_ERROR_RATE] * 5, [0.6, CALM_ERROR_RATE, 0.6], 1, id="begun again"),
    # The twenty minutes before the change, all of them, and no further back.
    pytest.param([0.6, *[CALM_ERROR_RATE] * 15], [0.6, 0.6], 0, id="failed as many lately"),
    pytest.param([0.6, *[CALM_ERROR_RATE] * 20], [0.6, 0.6], 2, id="failed as many long before")
])
def test_more_requests_fail_since_a_change_than_in_any_minute_shortly_before_it(
    before: list[float], since: list[float], failing_more_for: int
) -> None:
    calm = [CALM_ERROR_RATE] * 60
    the_changes_minute = [CALM_ERROR_RATE]
    a_window = a_window_of(calm + before + the_changes_minute + since)
    the_change = a_window[len(calm) + len(before)].bucket_id

    Scenario() \
        .given(a_window) \
        .when(lambda: minutes_failing_more_since(
            a_window, _the_minute_after(the_change), DEFAULT_THRESHOLDS,
            onset=a_window[len(calm)].bucket_id, acted_in=the_change
        )) \
        .then(the_answer_was(expected=failing_more_for))


@pytest.mark.unit
def test_what_fails_in_the_changes_own_minute_is_neither_before_it_nor_since() -> None:
    # Part of that minute is before the change and part after, so it is no measure of what
    # the service failed before it, and not one of the minutes that followed it.
    calm = [CALM_ERROR_RATE] * 60
    failing_from_the_changes_minute_on = [0.6, 0.6, 0.6]
    a_window = a_window_of(calm + failing_from_the_changes_minute_on)
    the_change = a_window[len(calm)].bucket_id

    Scenario() \
        .given(a_window) \
        .when(lambda: minutes_failing_more_since(
            a_window, _the_minute_after(the_change), DEFAULT_THRESHOLDS,
            onset=the_change, acted_in=the_change
        )) \
        .then(the_answer_was(expected=len(failing_from_the_changes_minute_on) - 1))


@pytest.mark.unit
def test_failing_more_is_past_what_the_service_does_by_itself() -> None:
    # One failure in ten requests, now and then: two such minutes side by side are as high
    # as this service goes, though the twenty before the change held none.
    one_of_ten = 1 / 10
    calm = ([one_of_ten] + [0.0] * 9) * 6 + [0.0] * 20
    a_window = a_window_of([*calm, 0.0, one_of_ten, one_of_ten], requests_a_minute=10)
    the_change = a_window[len(calm)].bucket_id

    Scenario() \
        .given(a_window) \
        .when(lambda: minutes_failing_more_since(
            a_window, _the_minute_after(the_change), DEFAULT_THRESHOLDS,
            onset=the_change, acted_in=the_change
        )) \
        .then(the_answer_was(expected=0))


@pytest.mark.unit
@pytest.mark.parametrize(("minutes_before", "started_again_after", "serves"), [
    pytest.param(3, None, False, id="the same process"),
    pytest.param(3, -2, False, id="the same, though it started shortly before the change"),
    pytest.param(3, 1, True, id="another, in a minute since the change"),
    pytest.param(3, 0, True, id="another, from the change's own minute"),
    pytest.param(0, None, True, id="no minute read before the change")
])
def test_a_new_process_serves_where_the_start_time_is_not_the_one_from_before(
    minutes_before: int, started_again_after: int | None, *, serves: bool
) -> None:
    a_window = a_window_of([CALM_ERROR_RATE] * (minutes_before + 4))
    the_change = a_window[minutes_before]
    later = a_window[0].bucket_id.timestamp() + 60 * 60
    as_read = [
        bucket.model_copy(update={"process_start_time_seconds": later})
        if started_again_after is not None and index >= minutes_before + started_again_after
        else bucket
        for index, bucket in enumerate(a_window)
    ]

    Scenario() \
        .given(as_read) \
        .when(lambda: a_new_process_serves_since(
            as_read, _the_minute_after(the_change.bucket_id), acted_in=the_change.bucket_id
        )) \
        .then(the_answer_was(expected=serves))


@pytest.mark.unit
def test_a_new_process_seen_only_in_the_minute_holding_the_moment_serves_since_it() -> None:
    # An instant half way through the window's last minute, whose reading is the first
    # under the new process. That minute counts as read since the instant, so it counts
    # as served since it.
    a_window = a_window_of([CALM_ERROR_RATE] * CALM_MINUTES)
    *before, the_last = a_window
    the_change = before[-1]
    started_again = a_window[0].bucket_id.timestamp() + 60 * 60
    as_read = [
        *before, the_last.model_copy(update={"process_start_time_seconds": started_again})
    ]
    half_way_through_the_last_minute = the_last.bucket_id + timedelta(seconds=30)

    Scenario() \
        .given(as_read) \
        .when(lambda: a_new_process_serves_since(
            as_read, half_way_through_the_last_minute, acted_in=the_change.bucket_id
        )) \
        .then(the_answer_was(expected=True))


# Where p95 usually is: it is judged slow above 260 ms, and nine in ten of these minutes
# are at 220 or under.
_USUALLY = [200, 200, 200, 200, 220] * 8
# About as high as that line: two minutes of three pass it, and none is back at 220.
_A_LITTLE_SLOW = [265, 275, 245] * 8
_ONLY_FOUR_MINUTES_OF_IT = [265, 245, 275, 265]
# Back in two minutes of every five, which so short an incident may show by luck.
_BACK_NOW_AND_THEN = [200, 245, 240, 200, 245] * 12
_AS_SLOW_SINCE = [245, 240, 240, 265, 245, 240, 245, 240, 240, 270]
# Slow by far, and back where it usually is in each of its pauses.
_A_FLAP = [600, 600, 210] * 6 + [600, 600]
# The middle and the tail over the forty minutes `_USUALLY` is: the first is judged slow
# above 104 ms and the second above 455.
_USUAL_MEDIANS = [80, 80, 80, 80, 84] * 8
_USUAL_TAILS = [350, 350, 350, 350, 370] * 8
_TAILS_IN_AND_OUT = [470, 480, 350] * 8
_A_MEGABYTE = 1024**2


class _AnAction(NamedTuple):
    """An action taken in the course of an incident, and the window it is judged in."""

    window: list[MetricBucket]
    taken_after: int
    onset: datetime | None

    def the_first_minute_since(self) -> datetime:
        return self.window[self.taken_after].bucket_id

    def the_minute_it_was_taken_in(self) -> datetime:
        return self.window[self.taken_after - 1].bucket_id

    def the_window_as_it_was_taken(self) -> list[MetricBucket]:
        return self.window[:self.taken_after]


def _an_action_after(before: list[int],
                     since: Sequence[int] = (),
                     *,
                     usually: Sequence[int] = _USUALLY,
                     dated_late_by: int = 0,
                     error_rates: list[float] | None = None,
                     medians: list[int] | None = None,
                     tails: list[int] | None = None,
                     memory_bytes: list[int] | None = None) -> _AnAction:
    """An action after an incident whose p95 read `before`, itself after it read `usually`,
    and `since` the action. The incident is dated from the first minute of `before`, or
    `dated_late_by` minutes later. Every other series is given for the whole window."""
    latencies = [*usually, *before, *since]
    window = a_window_of(error_rates or [CALM_ERROR_RATE] * len(latencies),
                         p95_ms_values=latencies, p50_ms_values=medians, p99_ms_values=tails,
                         memory_bytes=memory_bytes)

    return _AnAction(window, len(usually) + len(before),
                     window[len(usually) + dated_late_by].bucket_id)


@pytest.mark.unit
@pytest.mark.parametrize(("action", "recovered"), [
    pytest.param(_an_action_after(_A_LITTLE_SLOW, [245, 240]), False, id="as slow as before"),
    pytest.param(_an_action_after(_A_LITTLE_SLOW, [221, 221]), False, id="nearly back"),
    pytest.param(_an_action_after(_A_LITTLE_SLOW, [220, 220]), True,
                 id="as high as one in ten of its usual minutes"),
    pytest.param(_an_action_after(_A_LITTLE_SLOW, [200, 210]), True, id="back for two minutes"),
    pytest.param(_an_action_after(_A_LITTLE_SLOW, [200, 245]), False, id="back for one of two"),
    pytest.param(_an_action_after(_A_LITTLE_SLOW, [200, 245, 200, 245, 200]), True,
                 id="back for three of five"),
    pytest.param(_an_action_after(_ONLY_FOUR_MINUTES_OF_IT, [245, 200, 200, 200, 200]), True,
                 id="back from the second minute on"),
    # It was back in two of its own twenty by luck, so two since say less.
    pytest.param(
        _an_action_after([265, 275, 245] * 5 + [265, 200, 275, 265, 200, 275, 265, 275],
                         [200, 210]),
        False, id="back for two, as it was twice before the action"
    ),
    pytest.param(
        _an_action_after([270] + [200] * 9 + [265, 275, 245] * 3 + [265], [245, 240]),
        False, id="as slow, after a stray minute of the calm's"
    ),
    pytest.param(_an_action_after([265, 245] * 9 + [265, 275], [245, 240]), False,
                 id="as slow, every other minute before it"),
    pytest.param(_an_action_after(_A_LITTLE_SLOW, [245, 240], dated_late_by=22), False,
                 id="as slow, and dated two minutes before the action"),
    pytest.param(_an_action_after([265, 270, 268, 245, 240, 245], [245, 240]), False,
                 id="as slow, and never over the line in the last three minutes"),
    pytest.param(
        _an_action_after([300, 300, 210] * 8 + [265, 275, 245] * 6 + [265, 275], [245, 240]),
        False, id="as slow, after an hour of flapping"
    ),
    pytest.param(_an_action_after(_A_FLAP, [200, 210]), True, id="a flap that stopped"),
    pytest.param(
        _an_action_after([400, 400, 210, 400, 400, 250, 400, 400, 210, 400, 400, 210, 400, 400],
                         [200, 210]),
        True, id="a flap that stopped, once not quite back in its pauses"
    ),
    pytest.param(
        _an_action_after([600, 600, 212] * 6 + [600, 600], [210, 212],
                         usually=[198, 200, 202] * 13),
        True, id="a flap that stopped, of a service that hardly moves"
    ),
    pytest.param(_an_action_after([400] * 12 + [250], [200]), True,
                 id="twice as slow, and ending as the action came"),
    # The middle rose with the tail and stays just under its own line.
    pytest.param(
        _an_action_after([200] * 24, [200, 210], medians=_USUAL_MEDIANS + [95] * 24 + [95, 96],
                         tails=_USUAL_TAILS + _TAILS_IN_AND_OUT + [350, 350]),
        False, id="the tail back and the middle not"
    ),
    pytest.param(
        _an_action_after(_A_LITTLE_SLOW, [200, 210],
                         medians=_USUAL_MEDIANS + [106, 110, 95] * 8 + [95, 96]),
        False, id="one of two that rose back"
    ),
    pytest.param(
        _an_action_after(_A_FLAP, [200, 210],
                         memory_bytes=([CALM_MEMORY_BYTES] * len(_USUALLY)
                                       + [480 * _A_MEGABYTE] * (len(_A_FLAP) + 2))),
        True, id="a flap that stopped, with memory a little higher and no part of it"
    )
])
def test_a_small_slowdown_is_over_only_where_the_service_is_back_where_it_usually_is(
    action: _AnAction, *, recovered: bool
) -> None:
    # An incident that stands about as high as the line has minutes under it all along,
    # and the first two after an action that did nothing were taken for the recovery.
    Scenario() \
        .given(action) \
        .when(lambda: has_recovered_since(action.window, action.the_first_minute_since(),
                                          DEFAULT_THRESHOLDS, onset=action.onset)) \
        .then(the_answer_was(expected=recovered))


@pytest.mark.unit
@pytest.mark.parametrize(("action", "minutes_after_it"), [
    pytest.param(_an_action_after(_A_LITTLE_SLOW, [200, 210]), 0, id="back at once"),
    pytest.param(_an_action_after(_A_LITTLE_SLOW, [200, 245, 200, 210]), 0,
                 id="back at once, but for one minute"),
    # In the twenty minutes from the first it is back too seldom to be told from luck.
    pytest.param(_an_action_after(_ONLY_FOUR_MINUTES_OF_IT, _BACK_NOW_AND_THEN), 3,
                 id="back now and then, and for more of the minutes from the fourth on"),
    pytest.param(
        _an_action_after([200] * 24, [200, 210], medians=_USUAL_MEDIANS + [95] * 24 + [80, 82],
                         tails=_USUAL_TAILS + _TAILS_IN_AND_OUT + [350, 350]),
        0, id="the middle back a minute after the tail read clear"
    )
])
def test_a_small_slowdown_is_dated_over_from_the_first_minute_the_service_is_back_for(
    action: _AnAction, minutes_after_it: int
) -> None:
    Scenario() \
        .given(action) \
        .when(lambda: find_recovery(action.window, DEFAULT_THRESHOLDS, since=action.onset)) \
        .then(_the_recovery_is(action.window[action.taken_after + minutes_after_it].bucket_id))


@pytest.mark.unit
def test_a_small_slowdown_back_too_seldom_is_not_over_however_long_it_is_watched() -> None:
    # Over a whole hour, being back now and then would come to look like more than luck,
    # so no more than twenty minutes of it are asked.
    action = _an_action_after(_ONLY_FOUR_MINUTES_OF_IT, _BACK_NOW_AND_THEN)

    Scenario() \
        .given(action) \
        .when(lambda: has_recovered_since(action.window, action.the_first_minute_since(),
                                          DEFAULT_THRESHOLDS, onset=action.onset)) \
        .then(the_answer_was(expected=False))


@pytest.mark.unit
@pytest.mark.parametrize(("action", "minutes"), [
    pytest.param(_an_action_after(_A_LITTLE_SLOW), 10, id="a little slow"),
    pytest.param(_an_action_after(_A_LITTLE_SLOW, dated_late_by=22), 10,
                 id="a little slow, and dated two minutes before the action"),
    pytest.param(_an_action_after([265, 275, 245] * 4 + [275], usually=_USUALLY[:20]), 10,
                 id="a little slow, after twenty minutes of calm"),
    pytest.param(_an_action_after([265, 275, 245] * 4 + [275], usually=_USUALLY[:19]), 2,
                 id="a little slow, after too few to say where it usually is"),
    pytest.param(_an_action_after(_A_FLAP), 2, id="a flap"),
    pytest.param(_an_action_after([600, 600, 212] * 6 + [600, 600], usually=[198, 200, 202] * 13),
                 2, id="a flap of a service that hardly moves"),
    pytest.param(_an_action_after([600] * 24), 1, id="three times as slow")
])
def test_a_small_slowdown_is_watched_for_ten_minutes(action: _AnAction, minutes: int) -> None:
    Scenario() \
        .given(action) \
        .when(lambda: minutes_to_wait_for_a_recovery(
            action.the_window_as_it_was_taken(), DEFAULT_THRESHOLDS, onset=action.onset
        )) \
        .then(the_answer_was(expected=minutes))


@pytest.mark.unit
@pytest.mark.parametrize(("action", "clear"), [
    pytest.param(_an_action_after(_A_LITTLE_SLOW, [245, 240]), False, id="as slow as before"),
    pytest.param(
        _an_action_after(_A_LITTLE_SLOW, [245, 240],
                         usually=[200, 200, 200, 200, 220, 200, 200, 200, 200, 250] * 3
                         + [200] * 10),
        False, id="as slow, and one in thirteen of its usual minutes higher"
    ),
    pytest.param(
        _an_action_after(_A_LITTLE_SLOW, [200, 210],
                         medians=_USUAL_MEDIANS + [106, 110, 95] * 8 + [95, 96]),
        False, id="one of two that rose back"
    ),
    # One of them is as high as a well service is now and then, so it may be over.
    pytest.param(_an_action_after(_A_LITTLE_SLOW, [200, 245]), True, id="back for one of two"),
    pytest.param(_an_action_after(_A_LITTLE_SLOW, [200, 245, 200, 245, 200]), False,
                 id="back for three of five, more than a well service is not"),
    # Its usual minutes are then its own, so its own minutes are nothing unusual.
    pytest.param(_an_action_after(_A_LITTLE_SLOW, [245, 240], dated_late_by=22), True,
                 id="as slow, and dated two minutes before the action"),
    pytest.param(
        _an_action_after(_A_FLAP, [200, 210],
                         memory_bytes=([CALM_MEMORY_BYTES] * len(_USUALLY)
                                       + [480 * _A_MEGABYTE] * (len(_A_FLAP) + 2))),
        True, id="a flap that stopped, with memory a little higher and no part of it"
    )
])
def test_a_small_slowdown_that_goes_on_has_not_been_clear_since_the_action(
    action: _AnAction, *, clear: bool
) -> None:
    # Every minute since is under the line, as many were before the action. Said to be
    # clear, a service as slow as ever went to a person as one that may have recovered.
    Scenario() \
        .given(action) \
        .when(lambda: has_been_clear_since(action.window, action.the_first_minute_since(),
                                           DEFAULT_THRESHOLDS, onset=action.onset)) \
        .then(the_answer_was(expected=clear))


@pytest.mark.unit
@pytest.mark.parametrize(("action", "in_part"), [
    pytest.param(_an_action_after(_A_LITTLE_SLOW, _AS_SLOW_SINCE), False, id="as slow as before"),
    pytest.param(_an_action_after(_A_LITTLE_SLOW, [200]), False, id="back for too short a time"),
    pytest.param(_an_action_after(_A_LITTLE_SLOW, [220, 220]), True, id="back"),
    pytest.param(
        _an_action_after(_A_LITTLE_SLOW, _AS_SLOW_SINCE,
                         error_rates=([CALM_ERROR_RATE] * len(_USUALLY)
                                      + [_THREE_IN_TEN, _THREE_IN_TEN, CALM_ERROR_RATE] * 8
                                      + [CALM_ERROR_RATE] * len(_AS_SLOW_SINCE))),
        True, id="as slow, and its errors ended"
    ),
    pytest.param(
        _an_action_after(_A_LITTLE_SLOW, _AS_SLOW_SINCE,
                         memory_bytes=([CALM_MEMORY_BYTES] * len(_USUALLY)
                                       + [_HIGHER_MEMORY, _HIGHER_MEMORY, CALM_MEMORY_BYTES] * 8
                                       + [CALM_MEMORY_BYTES] * len(_AS_SLOW_SINCE))),
        True, id="as slow, and its memory came down"
    ),
    pytest.param(
        _an_action_after([200] * 24, [200] * 10,
                         error_rates=([CALM_ERROR_RATE] * len(_USUALLY)
                                      + [0.018, 0.019, 0.0145] * 8
                                      + [0.0145] * 3 + [0.018] + [0.0145] * 5 + [0.019])),
        False, id="a few more errors than usual, and as many since"
    ),
    pytest.param(
        _an_action_after([200] * 24, [200] * 10,
                         memory_bytes=([CALM_MEMORY_BYTES] * len(_USUALLY)
                                       + [megabytes * _A_MEGABYTE for megabytes in (
                                           [580, 590, 560] * 8
                                           + [560] * 3 + [580] + [560] * 5 + [590]
                                       )])),
        False, id="a little more memory than usual, and as much since"
    )
])
def test_a_small_rise_that_goes_on_is_no_part_of_the_incident_that_came_back(
    action: _AnAction, *, in_part: bool
) -> None:
    Scenario() \
        .given(action) \
        .when(lambda: has_recovered_in_part_since(
            action.window, action.the_first_minute_since(), DEFAULT_THRESHOLDS,
            onset=action.onset, acted_in=action.the_minute_it_was_taken_in()
        )) \
        .then(the_answer_was(expected=in_part))


# The paging rule's own series, where it alone is in the incident: calm, and up. The
# rule is on the CPU, unless a case has the CPU read while its series is not.
_THE_RULES_CALM = 0.1
_THE_RULES_SERIES_UP = 0.9
_MINUTES_IT_WAS_UP = 10


class _ReadAfterwards(NamedTuple):
    """What the rule's series read after ten minutes up, and what is to be made of it."""

    readings: list[float | None]
    # How many minutes after the last of the ten it came back, or `None` where nothing
    # read says it did.
    back_after: int | None
    # Which of the window's minutes the CPU goes unread in: those the rule's series does,
    # none of them, or all.
    no_cpu: Literal["where the rule's is not", "nowhere", "anywhere"] = "where the rule's is not"

    def window(self) -> list[MetricBucket]:
        readings = [*[_THE_RULES_CALM] * _JUST_ENOUGH_CALM,
                    *[_THE_RULES_SERIES_UP] * _MINUTES_IT_WAS_UP, *self.readings]
        no_cpu_in = [
            minute for minute, reading in enumerate(readings)
            if self.no_cpu == "anywhere"
            or (self.no_cpu == "where the rule's is not" and reading is None)
        ]

        return with_no_cpu_read_in(
            no_cpu_in, a_window_of([CALM_ERROR_RATE] * len(readings), rule_readings=readings)
        )


_WHAT_WAS_READ_AFTERWARDS = pytest.mark.parametrize("read", [
    pytest.param(_ReadAfterwards([None], None), id="unread-for-a-minute"),
    pytest.param(_ReadAfterwards([None] * 20, None), id="unread-for-good"),
    pytest.param(_ReadAfterwards([_THE_RULES_SERIES_UP, None], None), id="up-and-then-unread"),
    pytest.param(_ReadAfterwards([None, _THE_RULES_CALM], 1), id="unread-and-then-calm"),
    pytest.param(_ReadAfterwards([_THE_RULES_CALM, None], 0), id="calm-and-then-unread"),
    # A rule that counts failures: new replicas serve, and nothing alive has failed.
    pytest.param(_ReadAfterwards([None] * 20, 0, no_cpu="nowhere"),
                 id="unread-for-good-and-the-cpu-read"),
    pytest.param(_ReadAfterwards([None] * 20, 0, no_cpu="anywhere"),
                 id="unread-for-good-where-nobody-reports-the-cpu")
])


@pytest.mark.unit
@_WHAT_WAS_READ_AFTERWARDS
def test_an_incident_ends_at_a_minute_that_was_read(read: _ReadAfterwards) -> None:
    # Read as calm, the first minute nobody could see the rule's series in ended an
    # incident that was still going on.
    a_window = read.window()
    began = a_window[_JUST_ENOUGH_CALM].bucket_id
    afterwards = _JUST_ENOUGH_CALM + _MINUTES_IT_WAS_UP
    expected = (a_window[afterwards + read.back_after].bucket_id
                if read.back_after is not None else None)

    Scenario() \
        .given(a_window) \
        .when(lambda: find_recovery(a_window, DEFAULT_THRESHOLDS, since=began)) \
        .then(the_answer_was(expected))


@pytest.mark.unit
@pytest.mark.parametrize(("read", "back_after"), [
    pytest.param([None], None, id="unread-for-a-minute"),
    pytest.param([None] * 20, None, id="unread-for-good"),
    pytest.param([None, CALM_MEMORY_BYTES], 1, id="unread-and-then-calm"),
    pytest.param([CALM_MEMORY_BYTES, None], 0, id="calm-and-then-unread")
])
def test_an_incident_seen_in_the_memory_ends_at_a_minute_that_was_read(
    read: list[int | None], back_after: int | None
) -> None:
    memory = [*[CALM_MEMORY_BYTES] * _JUST_ENOUGH_CALM,
              *[CALM_MEMORY_BYTES * 3] * _MINUTES_IT_WAS_UP, *read]
    a_window = [bucket.model_copy(update={"memory_used_bytes": used}) for bucket, used in
                zip(a_window_of([CALM_ERROR_RATE] * len(memory)), memory, strict=True)]
    afterwards = _JUST_ENOUGH_CALM + _MINUTES_IT_WAS_UP
    expected = a_window[afterwards + back_after].bucket_id if back_after is not None else None

    Scenario() \
        .given(a_window) \
        .when(lambda: find_recovery(a_window, DEFAULT_THRESHOLDS,
                                    since=a_window[_JUST_ENOUGH_CALM].bucket_id)) \
        .then(the_answer_was(expected))


# A CPU under the line its rule pages above, and past it by less than its calm's bar
# allows: an incident the rule's line alone dates.
_THE_CPUS_LINE = RuleLine(at=0.70, fires_on_it=False)
_UNDER_ITS_LINE = 0.62
_JUST_PAST_IT = 0.76


@pytest.mark.unit
@pytest.mark.parametrize(("readings", "over_after"), [
    pytest.param([_JUST_PAST_IT] * 10 + [_UNDER_ITS_LINE] * 5, 10, id="over"),
    pytest.param([_JUST_PAST_IT] * 15, None, id="never-over"),
    pytest.param([*[_JUST_PAST_IT] * 3, *[_UNDER_ITS_LINE] * 2] * 3, None,
                 id="in-a-pause-it-keeps-taking"),
    pytest.param([*[_JUST_PAST_IT] * 3, *[_UNDER_ITS_LINE] * 2] * 3 + [_UNDER_ITS_LINE], 13,
                 id="clear-for-longer-than-it-pauses"),
    pytest.param([*[_JUST_PAST_IT] * 10, *[_UNDER_ITS_LINE] * 5, _JUST_PAST_IT,
                  *[_UNDER_ITS_LINE] * 5], 10, id="past-the-line-for-a-lone-minute-after"),
    pytest.param([*[_JUST_PAST_IT] * 10, *[_UNDER_ITS_LINE] * 5, *[_JUST_PAST_IT] * 5], None,
                 id="back-again"),
    pytest.param([*[_JUST_PAST_IT] * 10, *[None] * 3, *[_UNDER_ITS_LINE] * 5], 13,
                 id="unread-and-then-under-it"),
    pytest.param([*[_JUST_PAST_IT] * 10, *[None] * 3], None, id="unread-for-good")
])
@pytest.mark.parametrize("calm_minutes", [
    pytest.param(60, id="a-calm-before-it"), pytest.param(0, id="it-fills-its-window")
])
def test_an_incident_dated_by_the_rules_line_is_over_where_the_line_was_left(
    readings: list[float | None], over_after: int | None, calm_minutes: int
) -> None:
    # Nothing in it departs, so it was never at a level it could be seen to fall from, and
    # had no end however long it had been over.
    a_window = a_window_paged_on_the_cpu([*[_UNDER_ITS_LINE] * calm_minutes, *readings],
                                         line=_THE_CPUS_LINE)
    began = a_window[calm_minutes].bucket_id
    expected = (a_window[calm_minutes + over_after].bucket_id
                if over_after is not None else None)

    Scenario() \
        .given(a_window) \
        .when(lambda: find_recovery(a_window, DEFAULT_THRESHOLDS, since=began)) \
        .then(the_answer_was(expected))


@pytest.mark.unit
def test_an_alarm_dated_from_a_minute_not_past_its_rules_line_has_no_end_by_that_line() -> None:
    # Nothing says it began, so nothing is over.
    a_window = a_window_paged_on_the_cpu(
        [_UNDER_ITS_LINE] * 60 + [_JUST_PAST_IT] * 10 + [_UNDER_ITS_LINE] * 5,
        line=_THE_CPUS_LINE
    )
    a_minute_before_it = a_window[30].bucket_id

    Scenario() \
        .given(a_window) \
        .when(lambda: find_recovery(a_window, DEFAULT_THRESHOLDS, since=a_minute_before_it)) \
        .then(_it_never_recovered())


@pytest.mark.unit
@_WHAT_WAS_READ_AFTERWARDS
def test_a_service_is_back_to_normal_at_a_minute_that_was_read(read: _ReadAfterwards) -> None:
    a_window = read.window()
    began = a_window[_JUST_ENOUGH_CALM].bucket_id
    afterwards = _JUST_ENOUGH_CALM + _MINUTES_IT_WAS_UP
    expected = (a_window[afterwards + read.back_after].bucket_id
                if read.back_after is not None else None)

    Scenario() \
        .given(a_window) \
        .when(lambda: find_back_to_normal(a_window, DEFAULT_THRESHOLDS,
                                          since=a_window[afterwards].bucket_id, onset=began)) \
        .then(_back_to_normal_at(expected))


@pytest.mark.unit
@_WHAT_WAS_READ_AFTERWARDS
def test_an_action_is_judged_on_the_minutes_that_were_read(read: _ReadAfterwards) -> None:
    a_window = read.window()
    began = a_window[_JUST_ENOUGH_CALM].bucket_id
    the_action = a_window[_JUST_ENOUGH_CALM + _MINUTES_IT_WAS_UP].bucket_id

    Scenario() \
        .given(a_window) \
        .when(lambda: {
            "recovered": has_recovered_since(a_window, the_action, DEFAULT_THRESHOLDS,
                                             onset=began),
            "recovered in part": has_recovered_in_part_since(
                a_window, the_action, DEFAULT_THRESHOLDS, onset=began, acted_in=the_action
            ),
            "clear": has_been_clear_since(a_window, the_action, DEFAULT_THRESHOLDS, onset=began)
        }) \
        .then(the_answer_was({
            "recovered": read.back_after is not None,
            "recovered in part": read.back_after is not None,
            "clear": read.back_after is not None
        }))


@pytest.mark.unit
def test_an_incident_unread_in_every_other_minute_is_one_that_goes_on() -> None:
    # Read as calm, those minutes broke it into single ones: no state at all, and a
    # rhythm its recovery had to outlast.
    readings = [*[_THE_RULES_CALM] * _JUST_ENOUGH_CALM,
                *[_THE_RULES_SERIES_UP, None] * _MINUTES_IT_WAS_UP]
    a_window = a_window_paged_on_the_cpu(readings)
    began = a_window[_JUST_ENOUGH_CALM].bucket_id

    Scenario() \
        .given(a_window) \
        .when(lambda: {
            "goes on": persists_above_its_calm(a_window, DEFAULT_THRESHOLDS, onset=began),
            "minutes to hold": minutes_a_recovery_must_hold(a_window, DEFAULT_THRESHOLDS,
                                                            onset=began)
        }) \
        .then(the_answer_was({"goes on": True, "minutes to hold": 1}))


@pytest.mark.unit
def test_a_small_rise_that_went_unread_is_watched_for_as_long_as_one_that_was_read() -> None:
    # The paging rule's series, a little over what it usually reads. Read as calm, the
    # minutes it went unread in made a flap of it, which is watched for less.
    usually = [thousandths / 1000 for thousandths in _USUALLY]
    a_little_over = [thousandths / 1000 for thousandths in _A_LITTLE_SLOW]
    unread = 10
    readings = [*usually, *a_little_over[:-unread], *[None] * unread]
    a_window = with_no_cpu_read_in(
        range(len(readings) - unread, len(readings)),
        a_window_of([CALM_ERROR_RATE] * len(readings), rule_readings=readings)
    )
    the_wait_for_a_small_rise = 10

    Scenario() \
        .given(a_window) \
        .when(lambda: minutes_to_wait_for_a_recovery(
            a_window, DEFAULT_THRESHOLDS, onset=a_window[len(usually)].bucket_id
        )) \
        .then(the_answer_was(the_wait_for_a_small_rise))


@pytest.mark.unit
@pytest.mark.parametrize("minutes_since", [2, 25])
def test_a_flap_nobody_read_since_the_action_has_not_recovered(minutes_since: int) -> None:
    # The last minute before the action was one of its good ones. Taken for the end, two
    # minutes nobody read were a recovery, and the action was confirmed on no reading.
    minutes_of_the_flap = 60
    a_window = a_window_paged_on_the_cpu([
        *[_THE_RULES_CALM] * _LONGER_THAN_ITS_CALM,
        *[_THE_RULES_SERIES_UP, _THE_RULES_SERIES_UP, _THE_RULES_CALM]
        * (minutes_of_the_flap // 3),
        *[None] * minutes_since
    ])
    began = a_window[_LONGER_THAN_ITS_CALM].bucket_id
    the_action = a_window[_LONGER_THAN_ITS_CALM + minutes_of_the_flap].bucket_id

    Scenario() \
        .given(a_window) \
        .when(lambda: {
            "recovered": has_recovered_since(a_window, the_action, DEFAULT_THRESHOLDS,
                                             onset=began),
            "clear": has_been_clear_since(a_window, the_action, DEFAULT_THRESHOLDS, onset=began),
            "over from": find_recovery(a_window, DEFAULT_THRESHOLDS, since=began)
        }) \
        .then(the_answer_was({"recovered": False, "clear": False, "over from": None}))


@pytest.mark.unit
def test_a_service_whose_cpu_was_back_and_then_unread_is_well_once_its_errors_end() -> None:
    minutes_of_the_incident, minutes_the_errors_went_on = 30, 5
    failing = minutes_of_the_incident + 1 + minutes_the_errors_went_on
    minutes_since = 30
    a_window = a_window_paged_on_the_cpu(
        [*[_THE_RULES_CALM] * _LONGER_THAN_ITS_CALM,
         *[_THE_RULES_SERIES_UP] * minutes_of_the_incident,
         _THE_RULES_CALM, *[None] * (minutes_the_errors_went_on + minutes_since)],
        error_rates=[*[CALM_ERROR_RATE] * _LONGER_THAN_ITS_CALM, *[_THREE_IN_TEN] * failing,
                     *[CALM_ERROR_RATE] * minutes_since]
    )
    began = a_window[_LONGER_THAN_ITS_CALM].bucket_id
    the_errors_ended = a_window[_LONGER_THAN_ITS_CALM + failing].bucket_id

    Scenario() \
        .given(a_window) \
        .when(lambda: has_recovered_since(a_window, the_errors_ended, DEFAULT_THRESHOLDS,
                                          onset=began)) \
        .then(the_answer_was(expected=True))


_HALF_AN_HOUR = 30


@pytest.mark.unit
@pytest.mark.parametrize("unreported", [
    pytest.param(range(_HALF_AN_HOUR), id="in-any-minute"),
    pytest.param(range(_HALF_AN_HOUR - 5), id="before-the-change"),
    pytest.param(range(_HALF_AN_HOUR - 5, _HALF_AN_HOUR), id="since-the-change")
])
def test_a_process_whose_start_nobody_reported_may_be_a_new_one(unreported: range) -> None:
    # Taken for the process of before, the restart that ended a leak is one that restarted
    # nothing, and what came back since is put down to the service.
    a_window = _with_no_start_in(unreported, a_window_of([CALM_ERROR_RATE] * _HALF_AN_HOUR))
    the_change = a_window[_HALF_AN_HOUR - 6]

    Scenario() \
        .given(a_window) \
        .when(lambda: a_new_process_serves_since(
            a_window, _the_minute_after(the_change.bucket_id), acted_in=the_change.bucket_id
        )) \
        .then(the_answer_was(expected=True))


@pytest.mark.unit
def test_a_start_unreported_in_some_minutes_is_read_from_the_others() -> None:
    a_window = _with_no_start_in(range(_HALF_AN_HOUR - 8, _HALF_AN_HOUR - 2),
                                 a_window_of([CALM_ERROR_RATE] * _HALF_AN_HOUR))
    the_change = a_window[_HALF_AN_HOUR - 6]

    Scenario() \
        .given(a_window) \
        .when(lambda: a_new_process_serves_since(
            a_window, _the_minute_after(the_change.bucket_id), acted_in=the_change.bucket_id
        )) \
        .then(the_answer_was(expected=False))


def _with_no_start_in(minutes: range, window: Sequence[MetricBucket]) -> list[MetricBucket]:
    return [bucket.model_copy(update={"process_start_time_seconds": None})
            if minute in minutes else bucket for minute, bucket in enumerate(window)]

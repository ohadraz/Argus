"""Reading a window of minutes for an incident: when it began, whether it has
ended, and the signals both are judged on (spec §16).

`departing` says which minutes departed - the series judged, the bar each has
to clear, and how long a run of them has to last to be a state - and
`rare_failures` how high chance takes that bar on a service that fails only now
and then; `chance` says how likely a count of failures is by luck; `levels` finds
where a series left the level it had kept; `onset` dates the start, and `recovery`
the end; `AnomalySettings` is where a deployment draws the lines. A caller names this
package and nothing under it.
"""

from anomaly.departing import (
    THE_JUDGED_SIGNALS,
    AnomalyThresholds,
    could_hide_an_incident,
    failures_are_within_their_noise,
    is_within_its_own_noise,
    signals_judged_in,
)
from anomaly.onset import (
    earliest_bucket_is_anomalous,
    find_onset,
    has_a_departure_in_it,
    its_calm_was_read,
    the_end_of_the_onset,
    where_a_line_seldom_passed_was_passed,
    where_the_level_was_left,
    where_the_rules_line_was_passed,
)
from anomaly.recovery import (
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
from anomaly.settings import AnomalySettings

__all__ = [
    "THE_JUDGED_SIGNALS",
    "AnomalySettings",
    "AnomalyThresholds",
    "a_new_process_serves_since",
    "could_hide_an_incident",
    "earliest_bucket_is_anomalous",
    "failures_are_within_their_noise",
    "find_back_to_normal",
    "find_onset",
    "find_recovery",
    "has_a_departure_in_it",
    "has_a_reading_since",
    "has_been_clear_since",
    "has_recovered_in_part_since",
    "has_recovered_since",
    "has_too_little_calm_before",
    "is_within_its_own_noise",
    "its_calm_was_read",
    "minutes_a_recovery_must_hold",
    "minutes_failing_more_since",
    "minutes_to_wait_for_a_recovery",
    "persists_above_its_calm",
    "rises_above_its_calm",
    "signals_judged_in",
    "the_end_of_the_onset",
    "where_a_line_seldom_passed_was_passed",
    "where_the_level_was_left",
    "where_the_rules_line_was_passed"
]

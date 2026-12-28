"""Whether anybody was paged, and how the alert came against its own rule's
wait, as the model is told both.
"""

from __future__ import annotations

from datetime import timedelta

import pytest
from argus_testkit import Scenario, all_of
from core import to_iso
from postmortem_contract import FirstTold
from postmortem_writing import EngagementAnswer, NotPaged
from postmortem_writing.figures import (
    ACCOUNTED_FOR_FIGURE,
    AFTER_THE_WAIT_FIGURE,
    ALERTED_AFTER_THE_ONSET_FIGURE,
    BEYOND_ACCOUNTED_FOR_FIGURE,
    DETECTION_GAP_FIGURE,
    RULE_EVALUATED_EVERY_FIGURE,
    RULE_LOOKS_BACK_FIGURE,
    RULE_WAITS_FIGURE,
    SCRAPING_ALLOWANCE_FIGURE,
)
from postmortem_writing.paging_told import the_paging_told

from postmortem_writing_test.framework.builders import (
    ONSET,
    STARTED_AT,
    a_measured_incident,
    an_evidence_bundle,
    an_incident_dated_by_its_alert_alone,
)
from postmortem_writing_test.framework.telling import does_not_say, says, says_on_one_line

# The chat platform's name, as its adapter gives it - what a reader is
# told a report came from, and what its references are filed under.
THE_CHAT_PLATFORM = "Slack"

# What the paging rule's wait before firing is told as: how long it is, that
# there is none, and that it could not be read.
A_RULE_S_WAIT = "before it fires"

A_RULE_FIRING_AT_ONCE = "fires as soon as its condition holds"

A_WAIT_NOBODY_COULD_READ = "waits before it fires could not be read"


@pytest.mark.unit
def test_the_model_is_told_how_long_the_paging_rule_waits_before_it_fires() -> None:
    # Part of the time from the onset to the alert. Not told it, a write-up
    # called the rule's own wait slow detection.
    Scenario() \
        .given(
            an_incident_paged_by_a_waiting_rule := a_measured_incident(
                rule_waits=timedelta(minutes=5))
        ) \
        .when(
            lambda: the_paging_told(an_evidence_bundle(), an_incident_paged_by_a_waiting_rule)
        ) \
        .then(
            says(f"waits 5 minutes {{{RULE_WAITS_FIGURE}}} with its condition holding")
        )


@pytest.mark.unit
@pytest.mark.parametrize(("waits", "said"), [
    (timedelta(minutes=5), f"waits 5 minutes {{{RULE_WAITS_FIGURE}}} with its condition holding "
                           f"before it fires. Its condition looks back over 1 minute "
                           f"{{{RULE_LOOKS_BACK_FIGURE}}}."),
    (timedelta(0), f"fires as soon as its condition holds. Its condition looks back over "
                   f"1 minute {{{RULE_LOOKS_BACK_FIGURE}}}.")
], ids=["waits", "fires-at-once"])
def test_a_disproven_alarm_s_rule_is_told_as_the_rule_s_and_not_against_an_onset(
        waits: timedelta, said: str) -> None:
    # There was no onset, and told to count the wait and the look-back into the
    # time from it to the alert, a model was pointed at a span that never was.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(onset_at=None, disproven=True),
            measured := a_measured_incident(onset_at=None, rule_waits=waits,
                                            rule_looks_back=timedelta(minutes=1))
        ) \
        .when(
            lambda: the_paging_told(evidence, measured)
        ) \
        .then(all_of(
            says(said),
            does_not_say("detection slow")
        ))


@pytest.mark.unit
@pytest.mark.parametrize(("waits", "said"), [
    (timedelta(minutes=5), f"waits 5 minutes {{{RULE_WAITS_FIGURE}}} with its condition holding "
                           f"before it fires. Its condition looks back over 1 minute "
                           f"{{{RULE_LOOKS_BACK_FIGURE}}}."),
    (timedelta(0), f"fires as soon as its condition holds. Its condition looks back over "
                   f"1 minute {{{RULE_LOOKS_BACK_FIGURE}}}.")
], ids=["waits", "fires-at-once"])
def test_an_undated_alarm_s_rule_is_told_as_the_rule_s_and_not_against_an_onset(
        waits: timedelta, said: str) -> None:
    # Not disproven, and nothing dated it: a window with no minutes in it,
    # broken from the alert as a lower bound. No onset was measured here either,
    # and the brief that said so two lines below told the model to count the
    # wait and the look-back into the time from it to the alert.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(onset_at=None, disproven=False),
            measured := a_measured_incident(onset_at=None, rule_waits=waits,
                                            rule_looks_back=timedelta(minutes=1))
        ) \
        .when(
            lambda: the_paging_told(evidence, measured)
        ) \
        .then(all_of(
            says(said),
            does_not_say("detection slow")
        ))


@pytest.mark.unit
def test_a_rule_that_waits_for_nothing_is_told_as_firing_at_once() -> None:
    Scenario() \
        .given(
            an_incident_paged_at_once := a_measured_incident(rule_waits=timedelta())
        ) \
        .when(
            lambda: the_paging_told(an_evidence_bundle(), an_incident_paged_at_once)
        ) \
        .then(
            says(A_RULE_FIRING_AT_ONCE)
        )


@pytest.mark.unit
def test_a_rule_that_waits_for_nothing_is_told_how_long_after_the_onset_its_alert_came(
) -> None:
    # Told only that the rule fires as soon as its condition holds, a write-up
    # left 5m 53s from the onset to the alert unweighed.
    Scenario() \
        .given(
            evidence := an_incident_dated_by_its_alert_alone(
                alerted_at=ONSET + timedelta(minutes=5, seconds=53)),
            measured := a_measured_incident(onset_at=ONSET, rule_waits=timedelta())
        ) \
        .when(
            lambda: the_paging_told(evidence, measured)
        ) \
        .then(
            says_on_one_line(A_RULE_FIRING_AT_ONCE, "The alert came",
                             f"{{{ALERTED_AFTER_THE_ONSET_FIGURE}}} after the onset")
        )


@pytest.mark.unit
@pytest.mark.parametrize("rule_waits", [timedelta(), timedelta(minutes=5)],
                         ids=["waits-for-nothing", "waits"])
def test_the_model_is_told_how_far_back_the_rule_s_condition_looks(
        rule_waits: timedelta) -> None:
    # Part of the time from the onset to the alert can be the condition's own
    # window filling - "5m with no sample" holds only once five minutes have
    # passed with none. Told only that it may be, a write-up was left to find
    # how much in the alert's words and subtract it.
    Scenario() \
        .given(
            evidence := an_incident_dated_by_its_alert_alone(),
            measured := a_measured_incident(rule_waits=rule_waits,
                                            rule_looks_back=timedelta(minutes=5))
        ) \
        .when(
            lambda: the_paging_told(evidence, measured)
        ) \
        .then(
            says_on_one_line("Its condition looks back over", f"{{{RULE_LOOKS_BACK_FIGURE}}}",
                             "up to that much of the time from the onset to the alert")
        )


@pytest.mark.unit
def test_a_condition_looking_back_over_nothing_is_told_no_window() -> None:
    Scenario() \
        .given(
            measured := a_measured_incident(rule_waits=timedelta(), rule_looks_back=timedelta())
        ) \
        .when(
            lambda: the_paging_told(an_evidence_bundle(), measured)
        ) \
        .then(
            does_not_say("looks back over")
        )


@pytest.mark.unit
def test_an_alert_under_a_minute_after_the_onset_of_a_rule_that_waits_for_nothing_names_no_lag(
) -> None:
    # A measured onset is a whole minute, so seconds after it are inside what
    # it can tell. Named, they read as a lag.
    Scenario() \
        .given(
            evidence := an_incident_dated_by_its_alert_alone(
                alerted_at=ONSET + timedelta(seconds=40)),
            measured := a_measured_incident(onset_at=ONSET, rule_waits=timedelta())
        ) \
        .when(
            lambda: the_paging_told(evidence, measured)
        ) \
        .then(all_of(
            says("The alert came as soon as its condition held"),
            does_not_say(f"{{{ALERTED_AFTER_THE_ONSET_FIGURE}}}")
        ))


@pytest.mark.unit
def test_a_rule_whose_wait_could_not_be_read_is_told_so() -> None:
    # Unread is not "fires at once", and a model told nothing assumed one.
    Scenario() \
        .given(
            an_incident_whose_rule_was_unread := a_measured_incident(rule_wait_unread=True)
        ) \
        .when(
            lambda: the_paging_told(an_evidence_bundle(), an_incident_whose_rule_was_unread)
        ) \
        .then(
            says(A_WAIT_NOBODY_COULD_READ)
        )


@pytest.mark.unit
def test_the_model_is_told_how_long_the_alert_came_after_its_rule_s_wait() -> None:
    # Told to count the wait before calling detection slow, a write-up counted
    # it and called detection slow anyway: what was left after the wait was
    # never shown.
    Scenario() \
        .given(
            evidence := an_incident_dated_by_its_alert_alone(
                alerted_at=ONSET + timedelta(minutes=6, seconds=30)),
            measured := a_measured_incident(onset_at=ONSET, rule_waits=timedelta(minutes=5))
        ) \
        .when(
            lambda: the_paging_told(evidence, measured)
        ) \
        .then(
            says(f"The alert came 1 minute 30 seconds {{{AFTER_THE_WAIT_FIGURE}}} after that "
                 f"wait ended.")
        )


@pytest.mark.unit
def test_an_alert_under_a_minute_after_its_rule_s_wait_is_told_as_coming_when_it_allowed() -> None:
    # A measured onset is a whole minute, so seconds after the wait are inside
    # what it can tell. Named, they read as a lag.
    Scenario() \
        .given(
            evidence := an_incident_dated_by_its_alert_alone(
                alerted_at=ONSET + timedelta(minutes=5, seconds=16)),
            measured := a_measured_incident(onset_at=ONSET, rule_waits=timedelta(minutes=5))
        ) \
        .when(
            lambda: the_paging_told(evidence, measured)
        ) \
        .then(all_of(
            says("The alert came as soon as that wait allowed"),
            does_not_say(f"{{{AFTER_THE_WAIT_FIGURE}}}")
        ))


@pytest.mark.unit
@pytest.mark.parametrize(("held", "said"), [
    (True, ", so the condition held before the measured onset"),
    (False, ", though not every minute of that wait before the measured onset met it"),
    (None, "")
], ids=["held", "did-not-hold", "unread"])
def test_an_alert_sooner_than_its_rule_s_wait_is_told_as_the_page_says_it(
        *, held: bool | None, said: str) -> None:
    # Told it came "as soon as that wait ended", the model would read an alert
    # sooner than the wait as one on time - when the condition held before the
    # measured onset, which the page says beside the gap.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(alerted_at=ONSET + timedelta(minutes=4, seconds=51)),
            measured := a_measured_incident(onset_at=ONSET, rule_waits=timedelta(minutes=5),
                                            rule_held_before_the_onset=held)
        ) \
        .when(
            lambda: the_paging_told(evidence, measured)
        ) \
        .then(
            says(f"The time from the onset to the alert is shorter than the 5 minutes "
                 f"{{{RULE_WAITS_FIGURE}}} its rule's condition must hold before it fires"
                 f"{said}.")
        )


@pytest.mark.unit
def test_an_alert_dated_before_the_onset_is_told_as_the_page_says_it() -> None:
    # A gap below nothing is no time "shorter than" the wait - it is an alert
    # before the measured onset, which is what the page says beside it.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(alerted_at=ONSET - timedelta(seconds=40)),
            measured := a_measured_incident(onset_at=ONSET, rule_waits=timedelta(minutes=5))
        ) \
        .when(
            lambda: the_paging_told(evidence, measured)
        ) \
        .then(all_of(
            says("The alert came before the measured onset."),
            does_not_say("shorter than")
        ))


@pytest.mark.unit
def test_where_the_page_weighs_detection_the_brief_says_the_page_s_own_lesson() -> None:
    # Counted from the onset, "after that wait ended" named a lag the page
    # counts as the rule's own time: 2 minutes 2 seconds against the page's
    # "within 7 minutes 30 seconds" from where the series passed its line. One
    # working for both, and the look-back not counted twice.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(alerted_at=ONSET + timedelta(minutes=7, seconds=2)),
            measured := a_measured_incident(onset_at=ONSET, rule_waits=timedelta(minutes=5),
                                            rule_looks_back=timedelta(minutes=2),
                                            rule_evaluated_every=timedelta(minutes=1),
                                            rule_past_its_line_at=ONSET + timedelta(minutes=1),
                                            rule_line_read=True)
        ) \
        .when(
            lambda: the_paging_told(evidence, measured)
        ) \
        .then(all_of(
            says(f"The alert rule waits 5 minutes {{{RULE_WAITS_FIGURE}}} with its condition "
                 f"holding before it fires. The alert came 6 minutes 2 seconds "
                 f"{{{DETECTION_GAP_FIGURE}}} after its series passed its line, within the "
                 f"7 minutes 30 seconds {{{ACCOUNTED_FOR_FIGURE}}} accounted for by its rule "
                 f"waiting 5 minutes {{{RULE_WAITS_FIGURE}}} with its condition holding, its "
                 f"evaluation at intervals of 1 minute {{{RULE_EVALUATED_EVERY_FIGURE}}}, an "
                 f"unmeasured allowance of 30 seconds {{{SCRAPING_ALLOWANCE_FIGURE}}} for "
                 f"scraping and storing its samples and the whole minute its series is read "
                 f"in."),
            does_not_say("after that wait ended"),
            does_not_say("count it"),
            does_not_say("looks back over")
        ))


@pytest.mark.unit
def test_a_lesson_from_the_onset_says_how_much_later_than_what_was_accounted_for() -> None:
    # No line read: weighed from the onset, look-back and all - the page's
    # sentence, which says the rest is not known.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(alerted_at=ONSET + timedelta(minutes=20)),
            measured := a_measured_incident(onset_at=ONSET, rule_waits=timedelta(minutes=5),
                                            rule_looks_back=timedelta(minutes=2),
                                            rule_evaluated_every=timedelta(minutes=1))
        ) \
        .when(
            lambda: the_paging_told(evidence, measured)
        ) \
        .then(all_of(
            says(f"The alert came 10 minutes 30 seconds {{{BEYOND_ACCOUNTED_FOR_FIGURE}}} "
                 f"later than the 9 minutes 30 seconds {{{ACCOUNTED_FOR_FIGURE}}} accounted "
                 f"for by its rule waiting 5 minutes {{{RULE_WAITS_FIGURE}}} with its "
                 f"condition holding, its condition looking back over 2 minutes "
                 f"{{{RULE_LOOKS_BACK_FIGURE}}}, its evaluation at intervals of 1 minute "
                 f"{{{RULE_EVALUATED_EVERY_FIGURE}}}, an unmeasured allowance of 30 seconds "
                 f"{{{SCRAPING_ALLOWANCE_FIGURE}}} for scraping and storing its samples and "
                 f"the whole minute the onset is measured to. The record does not show what "
                 f"took the rest."),
            does_not_say("after that wait ended"),
            does_not_say("window filling"),
            does_not_say("count it")
        ))


@pytest.mark.unit
def test_a_series_past_its_line_at_the_onset_is_weighed_from_it_with_no_look_back() -> None:
    # Past it in the onset's own minute: from the onset, but the series is the
    # rule's own query, so the look-back is in its readings - named, it would
    # be counted twice.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(alerted_at=ONSET + timedelta(minutes=7)),
            measured := a_measured_incident(onset_at=ONSET, rule_waits=timedelta(minutes=5),
                                            rule_looks_back=timedelta(minutes=2),
                                            rule_evaluated_every=timedelta(minutes=1),
                                            rule_past_its_line_at=ONSET, rule_line_read=True)
        ) \
        .when(
            lambda: the_paging_told(evidence, measured)
        ) \
        .then(all_of(
            says(f"The alert came within the 7 minutes 30 seconds {{{ACCOUNTED_FOR_FIGURE}}} "
                 f"accounted for by its rule waiting 5 minutes {{{RULE_WAITS_FIGURE}}} with "
                 f"its condition holding, its evaluation at intervals of 1 minute "
                 f"{{{RULE_EVALUATED_EVERY_FIGURE}}}, an unmeasured allowance of 30 seconds "
                 f"{{{SCRAPING_ALLOWANCE_FIGURE}}} for scraping and storing its samples and "
                 f"the whole minute the onset is measured to."),
            does_not_say("looks back over"),
            does_not_say("looking back over")
        ))


@pytest.mark.unit
def test_a_rule_that_waits_for_nothing_says_the_page_s_lesson_where_it_weighs_detection(
) -> None:
    Scenario() \
        .given(
            evidence := an_evidence_bundle(alerted_at=ONSET + timedelta(minutes=2)),
            measured := a_measured_incident(onset_at=ONSET, rule_waits=timedelta(0),
                                            rule_looks_back=timedelta(0),
                                            rule_evaluated_every=timedelta(minutes=1))
        ) \
        .when(
            lambda: the_paging_told(evidence, measured)
        ) \
        .then(all_of(
            says(f"The alert rule fires as soon as its condition holds. The alert came "
                 f"within the 2 minutes 30 seconds {{{ACCOUNTED_FOR_FIGURE}}} accounted for "
                 f"by its evaluation at intervals of 1 minute "
                 f"{{{RULE_EVALUATED_EVERY_FIGURE}}}, an unmeasured allowance of 30 seconds "
                 f"{{{SCRAPING_ALLOWANCE_FIGURE}}} for scraping and storing its samples and "
                 f"the whole minute the onset is measured to."),
            does_not_say(f"{{{ALERTED_AFTER_THE_ONSET_FIGURE}}}")
        ))


@pytest.mark.unit
def test_a_series_never_past_its_line_before_the_alert_names_no_lag_after_the_wait() -> None:
    # Counted from the onset instead, the fault's own growth reads as slow
    # detection.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(alerted_at=ONSET + timedelta(minutes=6, seconds=30)),
            measured := a_measured_incident(onset_at=ONSET, rule_waits=timedelta(minutes=5),
                                            rule_looks_back=timedelta(minutes=2),
                                            rule_evaluated_every=timedelta(minutes=1),
                                            rule_past_its_line_at=None, rule_line_read=True)
        ) \
        .when(
            lambda: the_paging_told(evidence, measured)
        ) \
        .then(all_of(
            says("Its series was past its line in no minute read before the alert, so when "
                 "its rule could first fire is not known."),
            does_not_say("after that wait ended"),
            does_not_say("as soon as that wait allowed")
        ))


@pytest.mark.unit
def test_a_series_first_past_its_line_less_than_the_wait_before_the_alert_names_no_lag(
) -> None:
    # The minute readings can lag the rule's own evaluation, so the rule held
    # before the first minute read past the line - and counted from the onset,
    # what is left after the wait is the fault's growth again.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(alerted_at=ONSET + timedelta(minutes=6, seconds=30)),
            measured := a_measured_incident(onset_at=ONSET, rule_waits=timedelta(minutes=5),
                                            rule_looks_back=timedelta(minutes=2),
                                            rule_evaluated_every=timedelta(minutes=1),
                                            rule_past_its_line_at=ONSET + timedelta(minutes=3),
                                            rule_line_read=True)
        ) \
        .when(
            lambda: the_paging_told(evidence, measured)
        ) \
        .then(all_of(
            says("Its series was first read past its line less than its rule's wait before "
                 "the alert, so when its rule could first fire is not known."),
            does_not_say("after that wait ended"),
            does_not_say("as soon as that wait allowed")
        ))


@pytest.mark.unit
def test_a_series_past_its_line_in_good_time_is_not_said_to_have_passed_it_too_late() -> None:
    Scenario() \
        .given(
            evidence := an_evidence_bundle(alerted_at=ONSET + timedelta(minutes=6, seconds=30),
                                           onset_stated_by_the_alert=ONSET),
            measured := a_measured_incident(onset_at=ONSET, rule_waits=timedelta(minutes=5),
                                            rule_looks_back=timedelta(minutes=2),
                                            rule_evaluated_every=timedelta(minutes=1),
                                            rule_past_its_line_at=ONSET + timedelta(minutes=1),
                                            rule_line_read=True)
        ) \
        .when(
            lambda: the_paging_told(evidence, measured)
        ) \
        .then(all_of(
            says(f"{{{AFTER_THE_WAIT_FIGURE}}} after that wait ended"),
            does_not_say("first read past its line")
        ))


@pytest.mark.unit
def test_an_alert_sooner_than_the_wait_after_the_onset_is_still_shorter_than_the_wait(
) -> None:
    # True from either start, so said as it always was - not as a series read
    # past its line too late.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(alerted_at=ONSET + timedelta(minutes=4, seconds=30)),
            measured := a_measured_incident(onset_at=ONSET, rule_waits=timedelta(minutes=5),
                                            rule_looks_back=timedelta(minutes=2),
                                            rule_evaluated_every=timedelta(minutes=1),
                                            rule_past_its_line_at=ONSET + timedelta(minutes=1),
                                            rule_line_read=True)
        ) \
        .when(
            lambda: the_paging_told(evidence, measured)
        ) \
        .then(all_of(
            says(f"The time from the onset to the alert is shorter than the 5 minutes "
                 f"{{{RULE_WAITS_FIGURE}}} its rule's condition must hold before it fires"),
            does_not_say("first read past its line")
        ))


@pytest.mark.unit
def test_with_no_onset_measured_nothing_is_told_of_the_alert_against_its_wait() -> None:
    # The gap is from the onset; without one there is nothing to weigh.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(alerted_at=ONSET + timedelta(minutes=6, seconds=30)),
            measured := a_measured_incident(onset_at=None, rule_waits=timedelta(minutes=5))
        ) \
        .when(
            lambda: the_paging_told(evidence, measured)
        ) \
        .then(all_of(
            does_not_say("after that wait ended"),
            does_not_say("as soon as that wait allowed"),
            does_not_say("The time from the onset to the alert")
        ))


@pytest.mark.unit
def test_an_incident_no_rule_paged_for_is_told_nothing_of_a_wait() -> None:
    Scenario() \
        .given(
            an_incident_no_rule_paged_for := a_measured_incident()
        ) \
        .when(
            lambda: the_paging_told(an_evidence_bundle(), an_incident_no_rule_paged_for)
        ) \
        .then(
            all_of(
                does_not_say(A_RULE_S_WAIT),
                does_not_say(A_RULE_FIRING_AT_ONCE)
            )
        )


@pytest.mark.unit
@pytest.mark.parametrize(("engaged", "told"), [
    (NotPaged(), "Nobody was paged: no on-call incident was linked to this one."),
    (EngagementAnswer(minutes=0, responders=0),
     "Somebody was paged: an on-call incident was linked to this one."),
    (None, "Whether anybody was paged could not be read.")
], ids=["nobody-paged", "somebody-paged", "unread"])
def test_the_model_is_told_whether_anybody_was_paged(
        engaged: EngagementAnswer | NotPaged | None, told: str) -> None:
    # Never told, a model fills the gap from habit: an alert pages somebody.
    # The document's assumptions then said nobody was, of an incident whose
    # chain said the alert paged. Told the fact, it has nothing to fill - and
    # told that a rule fires and a person is paged, one word for each.
    Scenario() \
        .given(
            some_incident := a_measured_incident().model_copy(update={"engaged": engaged})
        ) \
        .when(
            lambda: the_paging_told(an_evidence_bundle(), some_incident)
        ) \
        .then(
            says(told, "An alert rule fires; a person is paged.")
        )


@pytest.mark.unit
def test_a_post_where_nobody_was_paged_is_told_with_the_one_claim_it_refutes_refused() -> None:
    # Told only that nobody was paged, a write-up said no person was told at all,
    # of an incident Argus had announced in its thread. Told to say nothing of
    # who was told, the next dropped that nobody was paged as well - so the one
    # claim is refused by name, and the finding kept open beside it. Refused
    # only "told", a write-up said no person was engaged: taking part is
    # refused with it.
    some_post = FirstTold(platform=THE_CHAT_PLATFORM, at=STARTED_AT + timedelta(seconds=2))

    Scenario() \
        .given(
            evidence := an_evidence_bundle().model_copy(update={"first_told": some_post}),
            some_incident := a_measured_incident().model_copy(update={"engaged": NotPaged()})
        ) \
        .when(
            lambda: the_paging_told(evidence, some_incident)
        ) \
        .then(
            says("Nobody was paged: no on-call incident was linked to this one. An alert rule "
                 "fires; a person is paged. Argus first posted about the incident in Slack at "
                 f"{to_iso(some_post.at)} {{first_told}}, and the document says so already: "
                 "leave that post out, and do not say that no person was told or took part. "
                 "That nobody was paged is a finding of its own.")
        )


@pytest.mark.unit
@pytest.mark.parametrize("engaged", [EngagementAnswer(minutes=0, responders=0), None],
                         ids=["somebody-paged", "unread"])
def test_a_post_is_not_told_where_nobody_is_known_unpaged(
        engaged: EngagementAnswer | None) -> None:
    # The claim it refutes is made only of an incident nobody was paged for.
    dont_care_post = FirstTold(platform=THE_CHAT_PLATFORM, at=STARTED_AT)

    Scenario() \
        .given(
            evidence := an_evidence_bundle().model_copy(update={"first_told": dont_care_post}),
            some_incident := a_measured_incident().model_copy(update={"engaged": engaged})
        ) \
        .when(
            lambda: the_paging_told(evidence, some_incident)
        ) \
        .then(
            does_not_say("first posted")
        )

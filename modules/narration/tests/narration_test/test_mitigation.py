"""What is said of the Mitigator's work, as its lines read.

Asked through `build_narration`: what a context answers is not yet a line. The
minute, the address, the aside and what a read rules out are laid beside it
elsewhere, and are the subjects of `test_laying_out` and `test_ruling_out`.
"""

from __future__ import annotations

from datetime import timedelta

import pytest
from argus_testkit import Assertion, Scenario, all_of
from core import new_id, parse_iso
from core.stored import NOT_RECORDED
from evidence_contract import AudienceChange, Ownership, RecordedPlacement, ServiceDependency
from incident_events import (
    ActionRecommended,
    ActionRefused,
    ActionTaken,
    AwaitingRecovery,
    CandidateSelected,
    ChangeUndone,
    FlagChangesRetrieved,
    IncidentEvent,
    MitigationResumed,
    PlacementRecorded,
    PlatformUnavailable,
    RecoveryChecked,
    VerdictReached,
)
from mitigation_contract import (
    DEPLOYMENT_PLATFORM,
    DISCARD_CACHE_ENTRIES,
    FLAG_PROVIDER,
    PIN_AUTOSCALER,
    PIN_TO_ACCELERATOR,
    RESTART_SERVICE,
    REVERT_FEATURE_FLAG,
    ROLL_BACK_DEPLOYMENT,
    SCALE_OUT,
    DeployedAgain,
    Refusal,
    Undone,
    Verdict,
    the_actions_through,
    which_audience,
    which_ceiling,
    why_it_was_refused,
)
from narration.lines import CandidateNamed, NarrationLine
from narration.narrating import build_narration

from narration_test.framework.assertions import (
    no_line_mentions,
    the_lines_are_credited_to,
    the_only,
    the_only_line_does_not_mention,
    the_only_line_does_not_say,
    the_only_line_marks,
    the_only_line_mentions,
    the_only_line_names_the_incident,
    the_only_line_names_the_minute,
    the_only_line_reads,
    the_only_line_says,
)
from narration_test.framework.builders import a_pod
from narration_test.framework.values import (
    AN_EARLIER_MINUTE,
    AN_EARLIER_MINUTE_BY_THE_CLOCK,
    ANOTHER_CARD,
    ANOTHER_POD,
    ARGUS,
    DONT_CARE_SECONDS_ALLOWED,
    INVESTIGATOR_AGENT,
    MINUTES_BETWEEN_THEM,
    SAID_OFF,
    SAID_ON,
    SOME_CANDIDATE_NUMBER,
    SOME_CANDIDATE_SAID_AS,
    SOME_CARD,
    SOME_DEPENDENCY,
    SOME_FLAG,
    SOME_MINUTE,
    SOME_MINUTE_AT,
    SOME_MINUTE_BY_THE_CLOCK,
    SOME_ONSET,
    SOME_POD,
    SOME_SERVICE,
    SOME_TIME_LONG_BEFORE_THE_ONSET,
    WITH_ITS_DAY_TO_THE_SECOND,
    YET_ANOTHER_POD,
)

# The incident a claim was refused in, and another incident whose change to the
# same thing is in progress or may still be in place.
THE_REFUSING_INCIDENT = "4a1c2e9f-0000-4000-8000-0000000000a1"
ANOTHER_INCIDENT = "7b3d5f1e-0000-4000-8000-0000000000b2"
NO_INCIDENT_FOUND = None
# What a line naming no other incident carries for one.
NO_OTHER_INCIDENT_NAMED = ""
# How a line names an incident: the first eight characters of its id.
ANOTHER_INCIDENT_SHORT = ANOTHER_INCIDENT[:8]

# The clause a refusal for an open subject is followed by, by whose the other
# change is - and none, where no holder was found.
HELD_BY_ANOTHER_INCIDENT = f" - incident {ANOTHER_INCIDENT_SHORT}'s"
HELD_BY_THIS_INCIDENT = " - this incident's own, from earlier"
HELD_BY_NOBODY_FOUND = ""


@pytest.mark.unit
def test_a_flag_history_read_is_credited_to_argus() -> None:
    # The walk reads the flag history itself, every round, before any agent is
    # called in to act on it. Credited to the Mitigator, the line put a
    # read by an agent ahead of the line calling that agent in - and on an
    # incident that never called it in at all.
    some_read = FlagChangesRetrieved(incident_id=new_id(), changes=[],
                                     window_start=NOT_RECORDED,
                                     window_end=NOT_RECORDED)

    Scenario() \
        .given(some_read) \
        .when(lambda: build_narration([some_read])) \
        .then(the_lines_are_credited_to([ARGUS]))


@pytest.mark.unit
def test_a_flag_history_read_says_the_window_it_covered_and_whose_changes_it_counts() -> None:
    # "Recent" has no span, so a write-up saying no flag moved lately ruled out
    # a stretch nobody could see. And Argus's own toggles are left out of the
    # read: over a window ending now, a count of none says nothing of one Argus
    # made.
    some_read = FlagChangesRetrieved(incident_id=new_id(), changes=[],
                                     window_start=AN_EARLIER_MINUTE, window_end=SOME_MINUTE,
                                     at=SOME_MINUTE_AT + timedelta(seconds=30))

    Scenario() \
        .given(some_read) \
        .when(lambda: build_narration([some_read])) \
        .then(the_only_line_says(
            f"{len(some_read.changes)} flag changes by anyone but Argus",
            f"{MINUTES_BETWEEN_THEM} minute before {SOME_MINUTE_BY_THE_CLOCK}"))


@pytest.mark.unit
def test_a_flag_history_read_recorded_with_no_window_is_said_as_recent() -> None:
    # Recorded before the window was carried: said as it always was, rather
    # than with a span made up for it.
    some_read = FlagChangesRetrieved(incident_id=new_id(), changes=[],
                                     window_start=NOT_RECORDED,
                                     window_end=NOT_RECORDED)

    Scenario() \
        .given(some_read) \
        .when(lambda: build_narration([some_read])) \
        .then(the_only_line_says(f"{len(some_read.changes)} recent flag changes"))


@pytest.mark.unit
def test_an_action_a_person_s_ending_stopped_is_said_as_never_judged() -> None:
    # A person resolved or withdrew the incident while the service was watched,
    # so nothing was judged. "Judged the action WITHDRAWN" read as a verdict
    # reached, and as a withdrawal of an incident a person had resolved.
    a_stopped_judgement = VerdictReached(
        incident_id=new_id(), hypothesis_id=new_id(), outcome=Verdict.STOPPED,
        candidate_number=None,
        action_type=NOT_RECORDED,
        subject=NOT_RECORDED,
        performed=True
    )
    the_stop = "Stopped before judging the action"

    Scenario() \
        .given(a_stopped_judgement) \
        .when(lambda: build_narration([a_stopped_judgement])) \
        .then(all_of(
            the_only_line_reads(f"{the_stop} - a person ended the incident"),
            the_only_line_marks(the_stop)
        ))


@pytest.mark.unit
def test_a_look_that_found_the_service_back_says_which_minute_it_came_back_at() -> None:
    # The two minutes a look holds are different facts and only one is about the
    # service. 10:14 is where the verdict is read from, which is about Argus and
    # is already said by the line above this one; 10:13 is when the shop actually
    # came back, and a reader never told it cannot see that the recovery preceded
    # whatever Argus did about it. So the waited-from minute stays off the line
    # for the reason it always has, and this one goes on.
    some_incident = new_id()

    Scenario() \
        .given(
            a_look_that_found_the_service_back := RecoveryChecked(
                incident_id=some_incident,
                minute=SOME_MINUTE,
                recovered=True,
                recovered_minute=AN_EARLIER_MINUTE
            )
        ) \
        .when(lambda: build_narration([a_look_that_found_the_service_back])) \
        .then(all_of(
            the_only_line_says(AN_EARLIER_MINUTE_BY_THE_CLOCK),
            the_only_line_does_not_say(SOME_MINUTE_BY_THE_CLOCK),
            the_only_line_names_the_minute(AN_EARLIER_MINUTE)
        ))


@pytest.mark.unit
@pytest.mark.parametrize(("look", "said"), [
    (RecoveryChecked(incident_id=new_id(), minute=SOME_MINUTE, recovered=True,
                     recovered_minute=AN_EARLIER_MINUTE),
     f"no longer at the incident's level since {AN_EARLIER_MINUTE_BY_THE_CLOCK}"),
    (RecoveryChecked(incident_id=new_id(), minute=SOME_MINUTE, recovered=True),
     "no longer at the incident's level"),
    (RecoveryChecked(incident_id=new_id(), minute=SOME_MINUTE, recovered=False),
     "still at the incident's level"),
    (RecoveryChecked(incident_id=new_id(), minute=SOME_MINUTE, recovered=False,
                     saw_no_minute=True),
     "no new minute read yet"),
    (RecoveryChecked(incident_id=new_id(), minute=SOME_MINUTE, recovered=False,
                     fails_more=True),
     "more of its requests are failing than before the change")
], ids=["dated", "undated", "not-yet", "nothing-to-judge", "failing-more"])
def test_a_look_says_what_it_judged_rather_than_that_the_service_was_back_to_normal(
        look: RecoveryChecked, said: str) -> None:
    # A look judges whether the service fell off the incident's own level, which
    # is what a verdict on an action needs - not whether it was back inside the
    # range it keeps when nothing is wrong. A fix landing mid-minute leaves that
    # minute off the incident's level and still outside its range, and "back at
    # its baseline" said of it claims what nothing measured.
    Scenario() \
        .given(look) \
        .when(lambda: build_narration([look])) \
        .then(all_of(
            the_only_line_says(said),
            the_only_line_does_not_say("baseline")
        ))


@pytest.mark.unit
@pytest.mark.parametrize(("look", "said"), [
    (RecoveryChecked(incident_id=new_id(), minute=SOME_MINUTE, recovered=True,
                     recovered_minute=AN_EARLIER_MINUTE, read_again=True),
     f"its metrics could be read again from {AN_EARLIER_MINUTE_BY_THE_CLOCK}"),
    (RecoveryChecked(incident_id=new_id(), minute=SOME_MINUTE, recovered=True,
                     read_again=True),
     "its metrics could be read again")
], ids=["dated", "undated"])
def test_a_look_that_finds_a_blind_spot_read_again_says_so_rather_than_a_level(
        look: RecoveryChecked, said: str) -> None:
    # A blind spot had no level read while its minutes were missing, so it has
    # none to leave: what came back is the metrics themselves. Said as a level,
    # the page tells a reader the service was read at one the whole time.
    Scenario() \
        .given(look) \
        .when(lambda: build_narration([look])) \
        .then(all_of(
            the_only_line_says(said),
            the_only_line_does_not_say("level"),
            the_only_line_does_not_say("back to normal")
        ))


@pytest.mark.unit
def test_a_wait_asks_what_its_looks_answer_rather_than_waiting_for_an_answer() -> None:
    # "Waiting for the service to answer" reads as a service that had stopped
    # answering - said of a latency incident in which it answered throughout,
    # only slowly. The wait asks the question the looks after it answer, in
    # their words.
    Scenario() \
        .given(
            some_wait := AwaitingRecovery(incident_id=new_id(), from_minute=SOME_MINUTE,
                                          seconds_allowed=DONT_CARE_SECONDS_ALLOWED)
        ) \
        .when(lambda: build_narration([some_wait])) \
        .then(all_of(
            the_only_line_says("whether the service is still at the incident's level"),
            the_only_line_does_not_say("answer")
        ))


@pytest.mark.unit
def test_a_wait_on_a_blind_spot_asks_whether_its_metrics_can_be_read_again() -> None:
    # No level was read while its minutes were missing, so there is none to be
    # still at: the wait asks what the look after it answers.
    Scenario() \
        .given(
            some_wait := AwaitingRecovery(incident_id=new_id(), from_minute=SOME_MINUTE,
                                          seconds_allowed=DONT_CARE_SECONDS_ALLOWED,
                                          until_read_again=True)
        ) \
        .when(lambda: build_narration([some_wait])) \
        .then(all_of(
            the_only_line_says("Waiting to see whether its metrics can be read again, from "),
            the_only_line_does_not_say("level")
        ))


@pytest.mark.unit
def test_an_action_line_marks_the_flag_and_shows_the_move() -> None:
    # The action names one flag, and the move is shown the way the flag table
    # shows one, so a change reads as a change wherever it appears. Where that
    # flag's row is on a page is the page's business, not the account's.
    some_action = ActionTaken(
        incident_id=new_id(),
        hypothesis_id=new_id(),
        action_type=REVERT_FEATURE_FLAG,
        subject=SOME_FLAG,
        enabled=False,
        candidate_number=None
    )

    Scenario() \
        .given(some_action) \
        .when(lambda: build_narration([some_action])) \
        .then(all_of(
            _the_only_line_moved(SAID_ON, SAID_OFF),
            the_only_line_marks(SOME_FLAG)))


@pytest.mark.unit
def test_a_verdict_on_an_action_never_performed_says_what_was_not_done() -> None:
    # Nothing announced the action - the announcement is made once a change is
    # - so this is the one line saying what was reached for. "Judged the action"
    # would claim a test that never ran.
    some_application = SOME_SERVICE
    a_verdict_on_nothing_done = VerdictReached(
        incident_id=new_id(), hypothesis_id=new_id(), outcome=Verdict.PLATFORM_UNREACHABLE,
        action_type=ROLL_BACK_DEPLOYMENT, subject=some_application, performed=False,
        candidate_number=None
    )
    the_outcome_said = "PLATFORM-UNREACHABLE"

    Scenario() \
        .given(a_verdict_on_nothing_done) \
        .when(lambda: build_narration([a_verdict_on_nothing_done])) \
        .then(all_of(
            the_only_line_reads(f"Did not roll back the deployment of {some_application} "
                                 f"- {the_outcome_said}"),
            the_only_line_marks(the_outcome_said)
        ))


@pytest.mark.unit
def test_a_verdict_on_an_action_never_performed_says_the_candidate_it_was_for() -> None:
    # The one line saying what was reached for, so the one saying for which
    # candidate: nothing else does, and a reader takes it for the leader's.
    some_application = SOME_SERVICE
    a_verdict_on_nothing_done = VerdictReached(
        incident_id=new_id(), hypothesis_id=new_id(), outcome=Verdict.ESCALATED,
        action_type=ROLL_BACK_DEPLOYMENT, subject=some_application, performed=False,
        candidate_number=SOME_CANDIDATE_NUMBER
    )

    Scenario() \
        .given(a_verdict_on_nothing_done) \
        .when(lambda: build_narration([a_verdict_on_nothing_done])) \
        .then(
            the_only_line_reads(f"Did not roll back the deployment of {some_application} "
                                 f"for {SOME_CANDIDATE_SAID_AS} - ESCALATED")
        )


@pytest.mark.unit
def test_a_verdict_on_an_action_never_performed_says_why_in_the_tier_s_words() -> None:
    # The only reason this line has for an explanation passed over untested,
    # and nothing else live says it.
    some_application = SOME_SERVICE
    some_reason = f"[{some_application}] has no revision before the one it is running"
    a_verdict_on_nothing_done = VerdictReached(
        incident_id=new_id(), hypothesis_id=new_id(), outcome=Verdict.NOT_ATTEMPTED,
        action_type=ROLL_BACK_DEPLOYMENT, subject=some_application, performed=False,
        candidate_number=SOME_CANDIDATE_NUMBER, not_performed_because=some_reason
    )
    the_outcome_said = "NOT-ATTEMPTED"

    Scenario() \
        .given(a_verdict_on_nothing_done) \
        .when(lambda: build_narration([a_verdict_on_nothing_done])) \
        .then(all_of(
            the_only_line_reads(f"Did not roll back the deployment of {some_application} "
                                 f"for {SOME_CANDIDATE_SAID_AS} - "
                                 f"{the_outcome_said}: {some_reason}"),
            the_only_line_marks(the_outcome_said)
        ))


@pytest.mark.unit
@pytest.mark.parametrize("undone, said", [
    (Undone.RESTORED, f"was put back {SAID_ON}"),
    (Undone.LEFT_AS_FOUND,
     "was left as found: it has been changed from outside since Argus set it")
], ids=["restored", "left-as-found"])
def test_a_refuted_change_says_what_putting_it_back_did(undone: Undone, said: str) -> None:
    # Nothing else live says it: the cleanup's own line comes only when an
    # incident is unwound, and a thread without it reads as the flag still off.
    a_refutation_put_back = VerdictReached(
        incident_id=new_id(), hypothesis_id=new_id(), outcome=Verdict.REFUTED,
        action_type=REVERT_FEATURE_FLAG, subject=SOME_FLAG,
        undone=undone, undone_detail=said,
        candidate_number=None,
        performed=True
    )
    the_outcome_said = "REFUTED"

    Scenario() \
        .given(a_refutation_put_back) \
        .when(lambda: build_narration([a_refutation_put_back])) \
        .then(all_of(
            the_only_line_reads(f"Judged the action {the_outcome_said} - {SOME_FLAG} {said}"),
            the_only_line_marks(the_outcome_said)
        ))


@pytest.mark.unit
def test_an_escalated_undo_is_not_said_again_on_the_verdict_s_line() -> None:
    # The undo could not be established, and the move to ESCALATED beside this
    # line says it in the same words. Said here too, a reader reads it twice.
    some_detail = ("was not written: whether anybody changed it since Argus "
                   "set it could not be established")
    an_escalated_undo = VerdictReached(
        incident_id=new_id(), hypothesis_id=new_id(), outcome=Verdict.ESCALATED,
        action_type=REVERT_FEATURE_FLAG, subject=SOME_FLAG,
        undone=Undone.NOT_ESTABLISHED,
        undone_detail=some_detail,
        candidate_number=None,
        performed=True
    )

    Scenario() \
        .given(an_escalated_undo) \
        .when(lambda: build_narration([an_escalated_undo])) \
        .then(
            the_only_line_reads("Judged the action ESCALATED")
        )


@pytest.mark.unit
def test_an_action_taken_says_the_candidate_it_was_for() -> None:
    # By the number the line that formed it gave it. The move to mitigating
    # names no candidate, so without this a reader takes every action for the
    # leading candidate's - and an action for the third reads as the first's.
    some_application = SOME_SERVICE
    some_action = ActionTaken(
        incident_id=new_id(),
        hypothesis_id=new_id(),
        candidate_number=SOME_CANDIDATE_NUMBER,
        action_type=ROLL_BACK_DEPLOYMENT,
        subject=some_application,
        enabled=None
    )

    Scenario() \
        .given(some_action) \
        .when(lambda: build_narration([some_action])) \
        .then(
            the_only_line_reads(f"Rolled back the deployment of {some_application} "
                                 f"for {SOME_CANDIDATE_SAID_AS}")
        )


@pytest.mark.unit
def test_an_action_a_person_s_ending_stopped_before_it_was_done_is_said_as_never_taken() -> None:
    # A person ended the incident between the walk choosing the action and
    # taking it. Nothing was judged, and nothing was done either.
    a_stop_before_the_write = VerdictReached(
        incident_id=new_id(), hypothesis_id=new_id(), outcome=Verdict.STOPPED,
        action_type=REVERT_FEATURE_FLAG, subject=SOME_FLAG, performed=False,
        candidate_number=None
    )
    the_stop = "Stopped before taking the action"

    Scenario() \
        .given(a_stop_before_the_write) \
        .when(lambda: build_narration([a_stop_before_the_write])) \
        .then(all_of(
            the_only_line_reads(f"{the_stop} - a person ended the incident"),
            the_only_line_marks(the_stop)
        ))


@pytest.mark.unit
def test_a_verdict_on_a_change_nothing_could_read_says_it_could_not_be_judged() -> None:
    # The change was made and every look at the service went unanswered.
    # "Judged the action ESCALATED" says a judgement was reached, and the same
    # word stands for a refutation whose undo failed - which was judged.
    a_verdict_on_an_unread_wait = VerdictReached(
        incident_id=new_id(), hypothesis_id=new_id(), outcome=Verdict.ESCALATED,
        action_type=REVERT_FEATURE_FLAG, subject=SOME_FLAG, judged=False,
        candidate_number=None,
        performed=True
    )
    the_outcome_said = "ESCALATED"

    Scenario() \
        .given(a_verdict_on_an_unread_wait) \
        .when(lambda: build_narration([a_verdict_on_an_unread_wait])) \
        .then(all_of(
            the_only_line_reads(f"Could not judge the action - {the_outcome_said}"),
            the_only_line_marks(the_outcome_said)
        ))


@pytest.mark.unit
def test_a_verdict_on_a_change_that_was_read_says_it_was_judged() -> None:
    # A refutation whose undo failed escalates too, and it was judged.
    a_judged_escalation = VerdictReached(
        incident_id=new_id(), hypothesis_id=new_id(), outcome=Verdict.ESCALATED,
        action_type=REVERT_FEATURE_FLAG, subject=SOME_FLAG,
        candidate_number=None,
        performed=True
    )

    Scenario() \
        .given(a_judged_escalation) \
        .when(lambda: build_narration([a_judged_escalation])) \
        .then(
            the_only_line_reads("Judged the action ESCALATED")
        )


@pytest.mark.unit
def test_a_verdict_an_older_version_wrote_on_an_action_never_performed_names_no_action() -> None:
    # An event that says nothing was done and names no action: there is no
    # action to name, and the line still says nothing was done.
    an_older_verdict = VerdictReached(
        incident_id=new_id(), hypothesis_id=new_id(), outcome=Verdict.NOT_ATTEMPTED,
        performed=False,
        candidate_number=None,
        action_type=NOT_RECORDED,
        subject=NOT_RECORDED
    )

    Scenario() \
        .given(an_older_verdict) \
        .when(lambda: build_narration([an_older_verdict])) \
        .then(
            the_only_line_reads("Did not take the action - NOT-ATTEMPTED")
        )


@pytest.mark.unit
@pytest.mark.parametrize("refusal", list(Refusal), ids=lambda refusal: refusal.value)
def test_a_refusal_marks_why_the_action_was_not_taken_in_the_sentence_every_reader_says(
    refusal: Refusal
) -> None:
    # The autonomy boundary holding, said as the one thing a reader can act on.
    # Which candidate went untested is on the candidate's own row; what a person
    # scanning the account needs is which refusal this was, since each sends
    # them to somebody different. Marked for the reason a refused message marks
    # its refusal: the reason is the actionable half. And in
    # `mitigation_contract`'s own sentence, which the candidate's row and the
    # review say too - three spellings of one reason read as three reasons.
    #
    # Over the whole enum: a refusal nobody wrote a sentence for raises while
    # the incident is being narrated, in the one path that exists to say what
    # happened.
    some_refusal = ActionRefused(
        incident_id=new_id(),
        hypothesis_id=new_id(),
        refusal=refusal,
        candidate_number=None
    )

    Scenario() \
        .given(some_refusal) \
        .when(lambda: build_narration([some_refusal])) \
        .then(all_of(
            the_only_line_marks(why_it_was_refused(refusal)),
            the_only_line_says(f"Refused to act - {why_it_was_refused(refusal)}"),
            the_lines_are_credited_to([ARGUS])))


@pytest.mark.unit
def test_a_recommendation_names_the_action_somebody_should_take() -> None:
    # The refusal beside it says Argus declined to act and why. That is half an
    # account: a reader of a refusal learns something did not happen, and this
    # is the only line that says what should. Without it the incident reports a
    # cause, a reason for inaction, and no next step - which is worse than
    # escalating, because escalation at least announces that a person is needed.
    #
    # The subject is marked rather than the kind. "Revert a feature flag" is
    # not something anybody can go and do; the flag's name is.
    some_flag = "monthly-spend-summary"
    some_recommendation = ActionRecommended(
        incident_id=new_id(),
        hypothesis_id=new_id(),
        action_type=REVERT_FEATURE_FLAG,
        subject=some_flag,
        candidate_number=None
    )

    Scenario() \
        .given(some_recommendation) \
        .when(lambda: build_narration([some_recommendation])) \
        .then(all_of(
            the_only_line_marks(some_flag),
            the_lines_are_credited_to([ARGUS])))


@pytest.mark.unit
def test_a_refusal_says_the_candidate_whose_action_it_refused() -> None:
    # The move to mitigating names no candidate, and a chat has no candidate
    # panel beside it: a later round's refusal reads as the first round's, and
    # two candidates refused for one reason read as one.
    some_refusal = ActionRefused(
        incident_id=new_id(),
        hypothesis_id=new_id(),
        candidate_number=SOME_CANDIDATE_NUMBER,
        refusal=Refusal.NOTHING_COULD_CONFIRM_IT
    )

    Scenario() \
        .given(some_refusal) \
        .when(lambda: build_narration([some_refusal])) \
        .then(
            the_only_line_says(f"Refused to act on {SOME_CANDIDATE_SAID_AS} - "
                                f"{why_it_was_refused(Refusal.NOTHING_COULD_CONFIRM_IT)}")
        )


@pytest.mark.unit
@pytest.mark.parametrize(("open_in", "appended", "names"), [
    pytest.param(ANOTHER_INCIDENT, HELD_BY_ANOTHER_INCIDENT, ANOTHER_INCIDENT,
                 id="another-incident"),
    pytest.param(THE_REFUSING_INCIDENT, HELD_BY_THIS_INCIDENT, NO_OTHER_INCIDENT_NAMED,
                 id="this-incident"),
    pytest.param(NO_INCIDENT_FOUND, HELD_BY_NOBODY_FOUND, NO_OTHER_INCIDENT_NAMED,
                 id="none-found")
])
def test_a_claim_refused_for_an_open_subject_says_whose_the_other_change_is(
    open_in: str | None, appended: str, names: str
) -> None:
    # Declined at the claim rather than at the gate: the refusal's own sentence,
    # then whose the other change is, as a refusal of somebody else's service is
    # followed by whom to ask. Nothing is said of when it frees - every wording
    # for that is false somewhere. Another incident is named to the line whole,
    # so a destination with a page per incident leads there; this incident, or
    # none found, names no other.
    some_refusal = ActionRefused(
        incident_id=THE_REFUSING_INCIDENT,
        hypothesis_id=new_id(),
        candidate_number=SOME_CANDIDATE_NUMBER,
        refusal=Refusal.SUBJECT_ALREADY_OPEN,
        open_in=open_in
    )

    Scenario() \
        .given(some_refusal) \
        .when(lambda: build_narration([some_refusal])) \
        .then(all_of(
            the_only_line_says(f"Refused to act on {SOME_CANDIDATE_SAID_AS} - "
                                f"{why_it_was_refused(Refusal.SUBJECT_ALREADY_OPEN)}"
                                f"{appended}"),
            the_only_line_names_the_incident(names),
            the_lines_are_credited_to([ARGUS])
        ))


@pytest.mark.unit
@pytest.mark.parametrize(("deployed_again", "appended"), [
    pytest.param(DeployedAgain(began_with="2222222", running="3333333"),
                 " - [2222222] is blamed, and [3333333] is running", id="both-named"),
    pytest.param(None, "", id="neither-kept")
])
@pytest.mark.parametrize("refusal", [Refusal.DEPLOYED_AGAIN_SINCE,
                                     Refusal.NEWEST_DEPLOY_NOT_BLAMED])
def test_a_rollback_refused_for_a_later_deploy_says_which_two_revisions(
    refusal: Refusal, deployed_again: DeployedAgain | None, appended: str
) -> None:
    some_refusal = ActionRefused(
        incident_id=THE_REFUSING_INCIDENT,
        hypothesis_id=new_id(),
        candidate_number=SOME_CANDIDATE_NUMBER,
        refusal=refusal,
        deployed_again=deployed_again
    )

    Scenario() \
        .given(some_refusal) \
        .when(lambda: build_narration([some_refusal])) \
        .then(the_only_line_says(
            f"Refused to act on {SOME_CANDIDATE_SAID_AS} - "
            f"{why_it_was_refused(refusal)}{appended}"
        ))


@pytest.mark.unit
def test_a_refusal_of_somebody_elses_service_says_whom_to_ask_and_that_no_fix_is_looked_for(
) -> None:
    # The refusal is the one line saying the failure is another company's, so
    # it is the line that names whom to ask, from the register, and says why no
    # change to this code follows. The page, the thread and the postmortem all
    # read it; none would otherwise say either.
    some_owner = "Kuki Payments Ltd"
    dont_care_purpose = "dont care"
    dont_care_host = "dont-care.example"
    some_refusal = ActionRefused(
        incident_id=new_id(),
        hypothesis_id=new_id(),
        candidate_number=SOME_CANDIDATE_NUMBER,
        refusal=Refusal.SOMEBODY_ELSES_SERVICE,
        dependency=ServiceDependency(name=SOME_DEPENDENCY, purpose=dont_care_purpose,
                                     host=dont_care_host, owner=some_owner,
                                     ownership=Ownership.THIRD_PARTY)
    )

    Scenario() \
        .given(some_refusal) \
        .when(lambda: build_narration([some_refusal])) \
        .then(
            the_only_line_says(f"Refused to act on {SOME_CANDIDATE_SAID_AS} - "
                                f"{why_it_was_refused(Refusal.SOMEBODY_ELSES_SERVICE)} - ask "
                                f"{some_owner} to restore {SOME_DEPENDENCY}, and no code fix "
                                f"is looked for")
        )


@pytest.mark.unit
def test_a_change_of_who_gets_a_flag_left_to_a_person_says_who_did_and_who_does() -> None:
    some_widening = AudienceChange(flag=SOME_FLAG, before="5% of users", after="everybody",
                                   occurred_at=parse_iso(SOME_MINUTE), actor="dana")
    some_refusal = ActionRefused(
        incident_id=THE_REFUSING_INCIDENT,
        hypothesis_id=new_id(),
        candidate_number=SOME_CANDIDATE_NUMBER,
        refusal=Refusal.FLAG_AUDIENCE_CHANGED,
        audience=some_widening
    )

    Scenario() \
        .given(some_refusal) \
        .when(lambda: build_narration([some_refusal])) \
        .then(the_only_line_says(
            f"Refused to act on {SOME_CANDIDATE_SAID_AS} - "
            f"{why_it_was_refused(Refusal.FLAG_AUDIENCE_CHANGED)}"
            f"{which_audience(some_widening)}"
        ))


@pytest.mark.unit
def test_a_scale_out_refused_at_a_ceiling_says_the_ceiling() -> None:
    some_ceiling = 5
    some_refusal = ActionRefused(
        incident_id=THE_REFUSING_INCIDENT,
        hypothesis_id=new_id(),
        candidate_number=SOME_CANDIDATE_NUMBER,
        refusal=Refusal.AT_ITS_AUTOSCALER_S_CEILING,
        autoscaler_ceiling=some_ceiling
    )

    Scenario() \
        .given(some_refusal) \
        .when(lambda: build_narration([some_refusal])) \
        .then(the_only_line_says(
            f"Refused to act on {SOME_CANDIDATE_SAID_AS} - "
            f"{why_it_was_refused(Refusal.AT_ITS_AUTOSCALER_S_CEILING)}"
            f"{which_ceiling(some_ceiling)}"
        ))


@pytest.mark.unit
def test_a_scale_out_a_ceiling_held_back_is_recommended_as_raising_it() -> None:
    some_ceiling = 5
    some_recommendation = ActionRecommended(
        incident_id=THE_REFUSING_INCIDENT,
        hypothesis_id=new_id(),
        candidate_number=SOME_CANDIDATE_NUMBER,
        action_type=SCALE_OUT,
        subject=SOME_SERVICE,
        autoscaler_ceiling=some_ceiling
    )

    Scenario() \
        .given(some_recommendation) \
        .when(lambda: build_narration([some_recommendation])) \
        .then(the_only_line_says(
            f"Left for a person to do - raising {SOME_SERVICE}'s autoscaler ceiling of "
            f"[{some_ceiling}] for {SOME_CANDIDATE_SAID_AS}"
        ))


@pytest.mark.unit
def test_a_recommendation_says_the_candidate_it_answers() -> None:
    # For the refusal's reason: the action left for a person is one cause's,
    # and which is what tells a reader what it would settle.
    some_recommendation = ActionRecommended(
        incident_id=new_id(),
        hypothesis_id=new_id(),
        candidate_number=SOME_CANDIDATE_NUMBER,
        action_type=ROLL_BACK_DEPLOYMENT,
        subject=SOME_SERVICE
    )

    Scenario() \
        .given(some_recommendation) \
        .when(lambda: build_narration([some_recommendation])) \
        .then(
            the_only_line_says(f"Left for a person to do - rolling {SOME_SERVICE} back "
                                f"for {SOME_CANDIDATE_SAID_AS}")
        )


@pytest.mark.unit
def test_an_unavailable_platform_says_which_actions_went_with_it() -> None:
    # Without this line an incident mitigated by the one action on a live
    # platform reads as though Argus preferred that action - which is the record
    # misstating the reasoning it exists to hold.
    #
    # The actions are said rather than only the platform. A reader told a
    # platform's name has to go and work out which of Argus's five went with it,
    # from a mapping they may not have; and the answer is what they actually
    # want, because it says what Argus could not do about the incident they are
    # now holding.
    some_outage = PlatformUnavailable(
        incident_id=new_id(),
        platform=DEPLOYMENT_PLATFORM,
        actions_unavailable=the_actions_through(DEPLOYMENT_PLATFORM)
    )

    Scenario() \
        .given(some_outage) \
        .when(lambda: build_narration([some_outage])) \
        .then(all_of(
            the_only_line_marks(DEPLOYMENT_PLATFORM),
            the_only_line_says(
                "restarting", "rolling", "scaling", "autoscaler", "accelerator card"
            ),
            the_lines_are_credited_to([ARGUS])))


@pytest.mark.unit
def test_an_unavailable_platform_says_only_the_actions_it_actually_took() -> None:
    # The half that makes the line worth reading. A sentence naming every action
    # Argus has would tell a reader the flag revert was gone too - and the flag
    # revert is the one that ended this incident, so the line would contradict
    # the line after it.
    #
    # Read from the event rather than from the mapping, which is what makes an
    # old incident still legible: the event says what went away then, and the
    # mapping says what would go away now.
    some_outage = PlatformUnavailable(
        incident_id=new_id(),
        platform=DEPLOYMENT_PLATFORM,
        actions_unavailable=the_actions_through(DEPLOYMENT_PLATFORM)
    )

    Scenario() \
        .given(some_outage) \
        .when(lambda: build_narration([some_outage])) \
        .then(the_only_line_does_not_say("reverting"))


@pytest.mark.unit
def test_a_platform_that_took_one_action_says_that_one() -> None:
    # Generated from what the event carries rather than written for the platform
    # that happens to carry four. A line hard-wired to the deployment platform's
    # phrasing would read as four actions lost whenever the flag provider was the
    # one that went - and that is the incident where nothing is left to narrow
    # to, which is the one a reader most needs told accurately.
    some_outage = PlatformUnavailable(
        incident_id=new_id(),
        platform=FLAG_PROVIDER,
        actions_unavailable=the_actions_through(FLAG_PROVIDER)
    )

    Scenario() \
        .given(some_outage) \
        .when(lambda: build_narration([some_outage])) \
        .then(all_of(
            the_only_line_marks(FLAG_PROVIDER),
            the_only_line_says("reverting"),
            the_only_line_does_not_say("restarting", "rolling", "scaling")))


@pytest.mark.unit
def test_moving_to_the_next_candidate_names_it_as_the_lines_acting_for_it_do() -> None:
    # The walk skips any candidate it cannot act on, so which explanation the
    # next few lines are about is not derivable from the ranked list. Named by
    # its number, as every line acting for it is, and never in its own words:
    # a summary is the Investigator's claims, and said on Argus's line they
    # read as what happened.
    some_hypothesis = new_id()
    some_move = CandidateSelected(
        incident_id=new_id(),
        hypothesis_id=some_hypothesis,
        candidate_number=SOME_CANDIDATE_NUMBER
    )

    Scenario() \
        .given(some_move) \
        .when(lambda: build_narration([some_move])) \
        .then(all_of(
            the_only_line_reads(f"Moving on to {SOME_CANDIDATE_SAID_AS}"),
            _the_only_line_names_the_candidate(CandidateNamed(hypothesis_id=some_hypothesis,
                                                              said_as=SOME_CANDIDATE_SAID_AS)),
            the_lines_are_credited_to([ARGUS])))


@pytest.mark.unit
def test_moving_to_a_candidate_whose_number_was_never_carried_names_none() -> None:
    # An event written before the number travelled: the move is still said,
    # and no candidate it cannot name is claimed for it.
    some_move = CandidateSelected(
        incident_id=new_id(),
        hypothesis_id=new_id(),
        candidate_number=NOT_RECORDED
    )

    Scenario() \
        .given(some_move) \
        .when(lambda: build_narration([some_move])) \
        .then(all_of(
            the_only_line_reads("Moving on to the next candidate cause"),
            _the_only_line_names_the_candidate(None)))


@pytest.mark.unit
@pytest.mark.parametrize(("event", "said"), [
    (ActionTaken(incident_id=new_id(), hypothesis_id=new_id(), candidate_number=NOT_RECORDED,
                 action_type=ROLL_BACK_DEPLOYMENT, subject=SOME_SERVICE),
     f"Rolled back the deployment of {SOME_SERVICE}"),
    (VerdictReached(incident_id=new_id(), hypothesis_id=new_id(), candidate_number=NOT_RECORDED,
                    outcome=Verdict.NOT_ATTEMPTED, action_type=NOT_RECORDED,
                    subject=NOT_RECORDED, performed=False),
     "Did not take the action - NOT-ATTEMPTED"),
    (ActionRefused(incident_id=new_id(), hypothesis_id=new_id(), candidate_number=NOT_RECORDED,
                   refusal=Refusal.NO_MITIGATION_PROPOSED),
     f"Refused to act - {why_it_was_refused(Refusal.NO_MITIGATION_PROPOSED)}"),
    (ActionRecommended(incident_id=new_id(), hypothesis_id=new_id(),
                       candidate_number=NOT_RECORDED, action_type=ROLL_BACK_DEPLOYMENT,
                       subject=SOME_SERVICE),
     f"Left for a person to do - rolling {SOME_SERVICE} back")
], ids=["taken", "judged", "refused", "recommended"])
def test_a_line_that_never_recorded_its_candidate_names_none(event: IncidentEvent,
                                                             said: str) -> None:
    Scenario() \
        .given(event) \
        .when(lambda: build_narration([event])) \
        .then(all_of(the_only_line_reads(said), _the_only_line_names_the_candidate(None)))


@pytest.mark.unit
def test_a_refutation_that_never_recorded_what_it_was_of_says_the_verdict_alone() -> None:
    # What the undo did is said of a subject, and there is none to say it of.
    a_refutation = VerdictReached(
        incident_id=new_id(), hypothesis_id=new_id(), candidate_number=NOT_RECORDED,
        outcome=Verdict.REFUTED, action_type=NOT_RECORDED, subject=NOT_RECORDED,
        performed=True, undone=Undone.RESTORED, undone_detail="was put back"
    )

    Scenario() \
        .given(a_refutation) \
        .when(lambda: build_narration([a_refutation])) \
        .then(the_only_line_reads("Judged the action REFUTED"))


@pytest.mark.unit
def test_a_resumed_attempt_says_the_verdict_was_already_on_the_row() -> None:
    # The gap in the account, filled. A walk that restarted after the verdict
    # was written reads it back rather than acting again, and an incident whose
    # story jumps from a taken action to a conclusion reads as one that lost a
    # step - or worse, as one that acted twice. Said here and nowhere else: the
    # thread already heard the verdict from the walk that reached it.
    some_resumption = MitigationResumed(
        incident_id=new_id(),
        hypothesis_id=new_id(),
        outcome=Verdict.REFUTED
    )

    Scenario() \
        .given(some_resumption) \
        .when(lambda: build_narration([some_resumption])) \
        .then(all_of(
            the_only_line_marks(str(Verdict.REFUTED).upper()),
            the_lines_are_credited_to([ARGUS])))


@pytest.mark.unit
def test_a_change_put_back_marks_the_flag_it_was_about() -> None:
    # One line per change rather than one per withdrawal: an incident that
    # moved three flags and restored two of them is not a withdrawal that
    # worked. The flag is marked the way an action marks it, because the
    # restore and the change it reverses are the same subject a page apart.
    dont_care_detail = "put back the way Argus found it"
    some_restore = ChangeUndone(
        incident_id=new_id(),
        subject=SOME_FLAG,
        outcome=Undone.RESTORED,
        detail=dont_care_detail
    )

    Scenario() \
        .given(some_restore) \
        .when(lambda: build_narration([some_restore])) \
        .then(all_of(
            the_only_line_marks(SOME_FLAG),
            the_lines_are_credited_to([ARGUS])))


@pytest.mark.unit
def test_a_change_put_back_is_said_once_as_its_subject_and_what_became_of_it() -> None:
    # The restore's own answer says what became of the change, verb and all, so
    # the line is the subject followed by that answer. A verb of the line's own
    # in front of it said the restore twice: "was put back - flag [X] was put
    # back ON".
    some_detail = f"was put back {SAID_ON}"
    some_restore = ChangeUndone(
        incident_id=new_id(),
        subject=SOME_FLAG,
        outcome=Undone.RESTORED,
        detail=some_detail
    )

    Scenario() \
        .given(some_restore) \
        .when(lambda: build_narration([some_restore])) \
        .then(the_only_line_reads(f"{SOME_FLAG} {some_detail}"))


@pytest.mark.unit
@pytest.mark.parametrize(("outcome", "detail"), [
    (Undone.LEFT_AS_FOUND, "was left as found: somebody else has changed it since Argus did"),
    (Undone.NOT_ESTABLISHED, f"could not be put back {SAID_ON}: the provider would not answer"),
    (Undone.NO_UNDO_WAS_OWED,
     "needed nothing put back: what it removed was a copy of records it never touched")
], ids=["left-as-found", "not-established", "no-undo-owed"])
def test_every_answer_about_a_change_is_said_as_its_subject_and_what_became_of_it(
        outcome: Undone, detail: str) -> None:
    # As a restore is: the answer carries its own verb, because which one fits
    # is the kind of change's to know - a write that failed could not be put
    # back, one half done was only partly put back, a flag nobody could account
    # for was not written. A heading of the line's own over all of them said
    # "could not be read" over writes that were never a read.
    some_answer = ChangeUndone(
        incident_id=new_id(),
        subject=SOME_FLAG,
        outcome=outcome,
        detail=detail
    )

    Scenario() \
        .given(some_answer) \
        .when(lambda: build_narration([some_answer])) \
        .then(the_only_line_reads(f"{SOME_FLAG} {detail}"))


@pytest.mark.unit
def test_a_rollback_is_said_as_a_rollback_when_it_is_taken() -> None:
    # Words for the third kind of action. Without them the line rendered as
    # the tag's own identifier - "roll-back-deployment" - which reads as a
    # bug in the page and compiles perfectly.
    an_application_rolled_back = SOME_SERVICE

    some_action = ActionTaken(
        incident_id=new_id(),
        hypothesis_id=new_id(),
        action_type=ROLL_BACK_DEPLOYMENT,
        subject=an_application_rolled_back,
        enabled=None,
        candidate_number=None
    )

    Scenario() \
        .given(some_action) \
        .when(lambda: build_narration([some_action])) \
        .then(the_only_line_marks(an_application_rolled_back))


@pytest.mark.unit
def test_a_restart_of_a_dependency_says_whose_dependency_it_is() -> None:
    # Argus restarted something it was never paged about, and the account has
    # to carry the reason it was allowed to: the service that alerted calls
    # this one. Without the clause the line names a service that appears
    # nowhere else in the incident, and a reader's only way to find out why it
    # was touched is to go and read the register themselves.
    the_service_that_alerted = SOME_SERVICE
    the_dependency_restarted = SOME_DEPENDENCY

    some_action = ActionTaken(
        incident_id=new_id(),
        hypothesis_id=new_id(),
        action_type=RESTART_SERVICE,
        subject=the_dependency_restarted,
        enabled=None,
        a_dependency_of=the_service_that_alerted,
        candidate_number=None
    )

    Scenario() \
        .given(some_action) \
        .when(lambda: build_narration([some_action])) \
        .then(all_of(
            the_only_line_marks(the_dependency_restarted),
            the_only_line_mentions(f"a dependency of {the_service_that_alerted}")))


@pytest.mark.unit
def test_a_restart_of_the_service_that_alerted_says_nothing_about_dependencies() -> None:
    # The ordinary restart, unchanged. Argus has been restarting the service it
    # was paged about since before there was a register, and a clause on every
    # one of those would be a sentence that explains nothing said on the line
    # that needs no explaining.
    the_service_that_alerted = SOME_SERVICE

    some_action = ActionTaken(
        incident_id=new_id(),
        hypothesis_id=new_id(),
        action_type=RESTART_SERVICE,
        subject=the_service_that_alerted,
        enabled=None,
        candidate_number=None
    )

    Scenario() \
        .given(some_action) \
        .when(lambda: build_narration([some_action])) \
        .then(all_of(
            the_only_line_marks(the_service_that_alerted),
            the_only_line_does_not_mention("dependency")))


@pytest.mark.unit
def test_a_scale_out_is_said_as_a_scale_out_when_it_is_taken() -> None:
    # Words for the fourth kind of action. Without them the line rendered as the
    # tag's own identifier - "scale-out" - which reads as a bug in the page and
    # compiles perfectly. Said as adding capacity rather than as a change to a
    # setting: what a reader has to take from the line is that the deployment is
    # now larger than the one anybody declared.
    an_application_scaled_out = SOME_SERVICE

    some_action = ActionTaken(
        incident_id=new_id(),
        hypothesis_id=new_id(),
        action_type=SCALE_OUT,
        subject=an_application_scaled_out,
        enabled=None,
        candidate_number=None
    )

    Scenario() \
        .given(some_action) \
        .when(lambda: build_narration([some_action])) \
        .then(all_of(
            the_only_line_marks(an_application_scaled_out),
            the_only_line_mentions("Scaled out")
        ))


@pytest.mark.unit
def test_a_pin_is_said_as_a_floor_raised_and_never_as_a_count_set() -> None:
    # Words for the fifth kind of action, and the first that stops something
    # rather than adding or restoring something. Two actions in this estate now
    # decide how many replicas run, so a line that called them both scaling would
    # leave a reader unable to say which of them owns the number - which is the
    # whole distinction between the mode this answers and the one beside it.
    an_application_held_still = SOME_SERVICE

    some_action = ActionTaken(
        incident_id=new_id(),
        hypothesis_id=new_id(),
        action_type=PIN_AUTOSCALER,
        subject=an_application_held_still,
        enabled=None,
        candidate_number=None
    )

    Scenario() \
        .given(some_action) \
        .when(lambda: build_narration([some_action])) \
        .then(all_of(
            the_only_line_marks(an_application_held_still),
            the_only_line_mentions("Raised the autoscaler floor"),
            no_line_mentions("Scaled")
        ))


@pytest.mark.unit
def test_a_discard_is_said_as_copies_thrown_away_and_never_as_data_lost() -> None:
    # Words for the sixth kind, and the first that removes something. The line
    # has to carry the one fact that makes the action unalarming: what went was a
    # copy, and the records it was derived from never moved. A reader told only
    # that Argus deleted something from a store has been told the frightening
    # half of a harmless act.
    a_service_whose_copies_went = SOME_SERVICE

    some_action = ActionTaken(
        incident_id=new_id(),
        hypothesis_id=new_id(),
        action_type=DISCARD_CACHE_ENTRIES,
        subject=a_service_whose_copies_went,
        enabled=None,
        candidate_number=None
    )

    Scenario() \
        .given(some_action) \
        .when(lambda: build_narration([some_action])) \
        .then(all_of(
            the_only_line_marks(a_service_whose_copies_went),
            the_only_line_mentions("Discarded the stale cached figures"),
            no_line_mentions("Deleted")
        ))


@pytest.mark.unit
def test_a_placement_names_each_pods_card_and_marks_the_ones_placed_at_the_onset() -> None:
    # The one record of a replica that moved to another card with nothing
    # deployed, so it is said in full: every pod and the card it ran on. The pods
    # placed at the onset are the ones marked, because a card is a suspect only
    # by being where those pods landed - and a reader scanning the line is
    # looking for which of them did.
    the_card_before_the_onset = SOME_CARD
    the_card_at_the_onset = ANOTHER_CARD

    some_placement = PlacementRecorded(
        incident_id=new_id(),
        placement=RecordedPlacement(
            onset=SOME_ONSET,
            pods=(
                a_pod(SOME_POD, the_card_before_the_onset,
                       SOME_TIME_LONG_BEFORE_THE_ONSET),
                a_pod(ANOTHER_POD, the_card_before_the_onset,
                       SOME_TIME_LONG_BEFORE_THE_ONSET),
                a_pod(YET_ANOTHER_POD, the_card_at_the_onset, SOME_ONSET)
            )
        )
    )

    Scenario() \
        .given(some_placement) \
        .when(lambda: build_narration([some_placement])) \
        .then(all_of(
            the_only_line_says(
                f"{SOME_POD} on {the_card_before_the_onset}",
                f"{ANOTHER_POD} on {the_card_before_the_onset}"
            ),
            the_only_line_marks(f"{YET_ANOTHER_POD} on {the_card_at_the_onset}"),
            the_lines_are_credited_to([INVESTIGATOR_AGENT])
        ))


@pytest.mark.unit
def test_a_placement_read_against_the_alarm_marks_its_pods_as_at_the_alarm_not_the_onset(
) -> None:
    # Nothing dated the incident, and the minute is the alarm's own: a pod placed
    # then was placed as the alarm went off, and said as started at the
    # onset it reads as the cause.
    some_placement = PlacementRecorded(
        incident_id=new_id(),
        placement=RecordedPlacement(
            onset=SOME_ONSET,
            pods=(
                a_pod(SOME_POD, SOME_CARD, SOME_TIME_LONG_BEFORE_THE_ONSET),
                a_pod(ANOTHER_POD, ANOTHER_CARD, SOME_ONSET)
            ),
            against_the_alarm=True
        )
    )

    Scenario() \
        .given(some_placement) \
        .when(lambda: build_narration([some_placement])) \
        .then(all_of(
            the_only_line_says(f"at the alarm: {ANOTHER_POD}"),
            the_only_line_does_not_say("onset")
        ))


@pytest.mark.unit
def test_a_pod_whose_node_reports_no_card_is_said_to_report_none() -> None:
    # Said as what the platform reported rather than as a card nobody named. A
    # pod with no card is the one thing that stops a pin, and a reader shown
    # a blank where the card goes cannot tell that from a line that lost it.
    some_placement = PlacementRecorded(
        incident_id=new_id(),
        placement=RecordedPlacement(
            onset=SOME_ONSET,
            pods=(a_pod(SOME_POD, None, SOME_TIME_LONG_BEFORE_THE_ONSET),)
        )
    )

    Scenario() \
        .given(some_placement) \
        .when(lambda: build_narration([some_placement])) \
        .then(all_of(
            the_only_line_says(SOME_POD, "no accelerator reported"),
            the_only_line_does_not_say("None")
        ))


@pytest.mark.unit
def test_a_placement_with_no_pod_placed_at_the_onset_says_nothing_about_the_onset() -> None:
    # The ordinary incident, in which nothing moved. A clause naming an empty
    # set of pods placed at the onset would read as a finding about the onset,
    # and there is none to make.
    some_placement = PlacementRecorded(
        incident_id=new_id(),
        placement=RecordedPlacement(
            onset=SOME_ONSET,
            pods=(
                a_pod(SOME_POD, SOME_CARD, SOME_TIME_LONG_BEFORE_THE_ONSET),
            )
        )
    )

    Scenario() \
        .given(some_placement) \
        .when(lambda: build_narration([some_placement])) \
        .then(the_only_line_does_not_say("onset"))


@pytest.mark.unit
def test_a_placement_on_one_card_since_long_before_the_onset_is_said_in_a_line() -> None:
    # Several pods, every one on the same card and serving long before the
    # onset: listed pod by pod, the line is a paragraph telling nothing apart,
    # and the brief, the dashboard and the channel all carry it. How many, and
    # the card, is the whole of what it tells - that nothing moved.
    the_card = SOME_CARD
    the_pods = (SOME_POD, ANOTHER_POD, YET_ANOTHER_POD)
    some_placement = PlacementRecorded(
        incident_id=new_id(),
        placement=RecordedPlacement(
            onset=SOME_ONSET,
            pods=tuple(a_pod(pod, the_card, SOME_TIME_LONG_BEFORE_THE_ONSET)
                       for pod in the_pods)
        )
    )

    Scenario() \
        .given(some_placement) \
        .when(lambda: build_narration([some_placement])) \
        .then(all_of(
            the_only_line_says(f"{len(the_pods)} replicas", f"all on {the_card}"),
            the_only_line_does_not_say(*the_pods)
        ))


@pytest.mark.unit
def test_a_placement_on_one_card_all_started_together_after_the_onset_is_said_in_a_line() -> None:
    # Restarted together well after the onset, every pod was said with the
    # same card and the same moment - three times over, in the timeline, the
    # evidence and the brief, telling nothing apart. How many, the card and
    # when, once. The moment beside "started", not beside "the onset": said
    # "started after the onset at Sep 05 10:13:07", it reads as when the onset
    # was.
    the_card = SOME_CARD
    the_pods = (SOME_POD, ANOTHER_POD, YET_ANOTHER_POD)
    some_time_days_after_the_onset = SOME_ONSET + timedelta(days=6, seconds=7)
    some_placement = PlacementRecorded(
        incident_id=new_id(),
        placement=RecordedPlacement(
            onset=SOME_ONSET,
            pods=tuple(a_pod(pod, the_card, some_time_days_after_the_onset)
                       for pod in the_pods)
        )
    )

    Scenario() \
        .given(some_placement) \
        .when(lambda: build_narration([some_placement])) \
        .then(all_of(
            the_only_line_says(f"{len(the_pods)} replicas run - all on {the_card}, started "
                                f"at {some_time_days_after_the_onset:{WITH_ITS_DAY_TO_THE_SECOND}}"
                                f", after the onset"),
            the_only_line_does_not_say(*the_pods)
        ))


@pytest.mark.unit
def test_pods_on_one_card_started_apart_after_the_onset_are_each_said_with_when() -> None:
    # Started apart, each moment is something the line tells, and folded into
    # one the others would be lost.
    some_time_days_after_the_onset = SOME_ONSET + timedelta(days=6, seconds=7)
    some_later_time = some_time_days_after_the_onset + timedelta(seconds=55)
    some_placement = PlacementRecorded(
        incident_id=new_id(),
        placement=RecordedPlacement(
            onset=SOME_ONSET,
            pods=(a_pod(SOME_POD, ANOTHER_CARD, some_time_days_after_the_onset),
                  a_pod(ANOTHER_POD, ANOTHER_CARD, some_later_time))
        )
    )

    Scenario() \
        .given(some_placement) \
        .when(lambda: build_narration([some_placement])) \
        .then(the_only_line_says(
            f"{SOME_POD} on {ANOTHER_CARD} at "
            f"{some_time_days_after_the_onset:{WITH_ITS_DAY_TO_THE_SECOND}}",
            f"{ANOTHER_POD} on {ANOTHER_CARD} at "
            f"{some_later_time:{WITH_ITS_DAY_TO_THE_SECOND}}"
        ))


@pytest.mark.unit
def test_a_placement_whose_every_pod_started_at_the_onset_marks_them_all() -> None:
    # Nothing served before the incident, so there is nothing to list ahead of
    # the mark - and every pod there is still has to be the marked part.
    some_placement = PlacementRecorded(
        incident_id=new_id(),
        placement=RecordedPlacement(
            onset=SOME_ONSET,
            pods=(a_pod(SOME_POD, ANOTHER_CARD, SOME_ONSET),)
        )
    )

    Scenario() \
        .given(some_placement) \
        .when(lambda: build_narration([some_placement])) \
        .then(the_only_line_marks(f"{SOME_POD} on {ANOTHER_CARD}"))


@pytest.mark.unit
def test_a_pod_placed_long_after_the_onset_is_said_to_have_started_after_it() -> None:
    # Placed six days after the onset, on an incident nothing about the pods
    # explains: "started at the onset" would be false, and would mark it as a
    # suspect it is not.
    some_time_days_after_the_onset = SOME_ONSET + timedelta(days=6)
    some_placement = PlacementRecorded(
        incident_id=new_id(),
        placement=RecordedPlacement(
            onset=SOME_ONSET,
            pods=(a_pod(SOME_POD, ANOTHER_CARD, some_time_days_after_the_onset),)
        )
    )

    Scenario() \
        .given(some_placement) \
        .when(lambda: build_narration([some_placement])) \
        .then(all_of(
            the_only_line_says(f"after the onset: {SOME_POD} on {ANOTHER_CARD}"),
            the_only_line_does_not_say("at the onset")
        ))


@pytest.mark.unit
def test_a_pod_placed_after_the_onset_is_said_with_when_it_started() -> None:
    # "After the onset" alone reads as any time after it, and a reader took a
    # pod placed a week later for the rollout that began the incident.
    some_time_days_after_the_onset = SOME_ONSET + timedelta(days=6, seconds=7)
    some_placement = PlacementRecorded(
        incident_id=new_id(),
        placement=RecordedPlacement(
            onset=SOME_ONSET,
            pods=(a_pod(SOME_POD, ANOTHER_CARD, some_time_days_after_the_onset),)
        )
    )

    Scenario() \
        .given(some_placement) \
        .when(lambda: build_narration([some_placement])) \
        .then(the_only_line_says(
            f"{SOME_POD} on {ANOTHER_CARD} at "
            f"{some_time_days_after_the_onset:{WITH_ITS_DAY_TO_THE_SECOND}}"
        ))


@pytest.mark.unit
def test_a_pod_placed_after_the_onset_on_the_onset_s_day_is_said_with_its_day() -> None:
    # Hours after the onset, in a line recorded the day after: said against
    # the onset, its time came out bare, and read as a time of the line's day.
    some_time_hours_after_the_onset = SOME_ONSET + timedelta(hours=9, minutes=3, seconds=7)
    some_placement = PlacementRecorded(
        incident_id=new_id(),
        placement=RecordedPlacement(
            onset=SOME_ONSET,
            pods=(a_pod(SOME_POD, ANOTHER_CARD, some_time_hours_after_the_onset),)
        )
    )

    Scenario() \
        .given(some_placement) \
        .when(lambda: build_narration([some_placement])) \
        .then(the_only_line_says(
            f"{SOME_POD} on {ANOTHER_CARD} at "
            f"{some_time_hours_after_the_onset:{WITH_ITS_DAY_TO_THE_SECOND}}"
        ))


@pytest.mark.unit
def test_a_placement_of_no_pods_says_the_platform_reported_none() -> None:
    # A tree with no pods in it is an answer, and a different one from a
    # platform that would not answer: said as nothing at all, the line ends on
    # a dash and reads as one that lost its list.
    some_placement = PlacementRecorded(
        incident_id=new_id(),
        placement=RecordedPlacement(onset=SOME_ONSET, pods=())
    )

    Scenario() \
        .given(some_placement) \
        .when(lambda: build_narration([some_placement])) \
        .then(all_of(
            the_only_line_says("no pods"),
            the_only_line_does_not_say("onset")
        ))


@pytest.mark.unit
def test_a_pin_to_an_accelerator_names_the_card_it_held_the_pods_to() -> None:
    # The application is marked, as every deployment action marks it, and the
    # card is said: it is the half a reader checks against the placement line
    # above, and the subject alone says only that the pods were held somewhere.
    an_application_held_to_a_card = SOME_SERVICE
    the_card_it_was_held_to = SOME_CARD

    some_action = ActionTaken(
        incident_id=new_id(),
        hypothesis_id=new_id(),
        action_type=PIN_TO_ACCELERATOR,
        subject=an_application_held_to_a_card,
        accelerator=the_card_it_was_held_to,
        candidate_number=None
    )

    Scenario() \
        .given(some_action) \
        .when(lambda: build_narration([some_action])) \
        .then(all_of(
            the_only_line_marks(an_application_held_to_a_card),
            the_only_line_says(the_card_it_was_held_to)
        ))


def _the_only_line_moved(was: str, now: str) -> Assertion[list[NarrationLine]]:
    def assertion(narration: list[NarrationLine]) -> bool:
        line = the_only(narration)

        if (line.moved_from, line.moved_to) != (was, now):
            raise AssertionError(
                f"Expected a move from [{was}] to [{now}], "
                f"got [{line.moved_from}] to [{line.moved_to}]."
            )

        return True

    return assertion


def _the_only_line_names_the_candidate(
        expected: CandidateNamed | None) -> Assertion[list[NarrationLine]]:
    def assertion(narration: list[NarrationLine]) -> bool:
        line = the_only(narration)

        if line.names_candidate != expected:
            raise AssertionError(
                f"Expected the line to name the candidate [{expected}], got "
                f"[{line.names_candidate}].")

        return True

    return assertion

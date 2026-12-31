"""What a line carries beside its words, each read off its event.

A metrics line carries its buckets, but which minutes are marked and how a level
is read belong to `metrics`, and are tested there.

Asked through `build_narration`, since what is laid beside the words is seen in
a finished line alone.
"""

from __future__ import annotations

from collections.abc import Callable

import pytest
from argus_testkit import Assertion, Scenario, the_answer_was
from conversation_contract import Meaning, Report, ReportChannel, Standing
from core import new_id, parse_iso
from core.models import IncidentStatus
from core.stored import NOT_RECORDED
from evidence_contract import ChangeEvent, FlagChange
from fix_contract import FixOutcome
from incident_events import (
    ActionRecommended,
    ActionRefused,
    ActionTaken,
    AlertJoined,
    AnchoredOnTheAlarm,
    ChangesRetrieved,
    ChangeUndone,
    FlagChangesRetrieved,
    IncidentEvent,
    MetricsRetrieved,
    OnsetDetected,
    ResolutionOffered,
    RetrievalRequested,
    SimilarIncidentsRecalled,
    StatusChanged,
    VerdictReached,
    WithdrawalOffered,
)
from investigation_contract import RetrievalChannel
from mitigation_contract import REVERT_FEATURE_FLAG, ROLL_BACK_DEPLOYMENT, Refusal, Undone, Verdict
from narration.lines import CandidateNamed, NarrationLine
from narration.narrating import build_narration

from narration_test.framework.assertions import (
    the_only,
    the_only_line_names_the_incident,
    the_only_line_names_the_minute,
)
from narration_test.framework.builders import (
    a_bucket,
    a_deploy,
    a_fix_attempt,
    a_joined_alert_that_goes_on_in,
    a_person_writing,
    a_post_slack_refused,
    a_pull_request,
    a_reading,
    a_weighing,
    an_alert,
    an_answer,
    an_offer,
    an_offer_expired,
    recalled,
)
from narration_test.framework.values import (
    AN_EARLIER_MINUTE,
    SAID_ON,
    SOME_CANDIDATE_NUMBER,
    SOME_CANDIDATE_SAID_AS,
    SOME_EXPLANATION,
    SOME_FLAG,
    SOME_MINUTE,
    SOME_PERSON,
    SOME_PR_URL,
    SOME_REVISION,
    SOME_SERVICE,
    THE_CHAT_PLATFORM,
)


@pytest.mark.unit
def test_a_metrics_retrieval_carries_the_minutes_it_read_back() -> None:
    # The evidence travels on the line that read it, so the story can gather it
    # into a table afterwards. What is marked in that table is `metrics`' own
    # subject and is tested there.
    some_bucket = a_bucket(SOME_MINUTE)
    some_read = MetricsRetrieved(
        incident_id=new_id(),
        window_start=SOME_MINUTE,
        window_end=SOME_MINUTE,
        buckets=[some_bucket]
    )

    Scenario() \
        .given(some_read) \
        .when(lambda: build_narration([some_read])) \
        .then(_the_only_line_carries_the_minutes([SOME_MINUTE]))


@pytest.mark.unit
def test_a_changes_retrieval_carries_what_changed_on_the_service() -> None:
    # What changed is what a cause actually is, so it travels on the line that
    # read it rather than being summarised away.
    some_deploy = a_deploy(SOME_REVISION, SOME_MINUTE)
    some_read = ChangesRetrieved(
        incident_id=new_id(),
        window_start=AN_EARLIER_MINUTE,
        window_end=SOME_MINUTE,
        changes=[some_deploy]
    )

    Scenario() \
        .given(some_read) \
        .when(lambda: build_narration([some_read])) \
        .then(_the_only_line_carries_the_changes([some_deploy]))


@pytest.mark.unit
def test_a_flag_history_is_carried_as_the_changes_it_reported() -> None:
    # Which flag moved, which way and when: the three facts the action was
    # chosen from, and the ones an audience checks it against.
    dont_care_who_moved_it = "a-human"
    some_toggle = FlagChange(
        flag=SOME_FLAG, enabled=True, occurred_at=parse_iso(SOME_MINUTE),
        actor=dont_care_who_moved_it
    )
    some_read = FlagChangesRetrieved(incident_id=new_id(), changes=[some_toggle],
                                     window_start=NOT_RECORDED,
                                     window_end=NOT_RECORDED)

    Scenario() \
        .given(some_read) \
        .when(lambda: build_narration([some_read])) \
        .then(_the_only_line_carries_the_flag_changes([some_toggle]))


@pytest.mark.unit
def test_the_onset_line_names_the_minute_it_placed() -> None:
    # It names one minute out of ninety, and the account carries which one so
    # that a reader is never left to find it by eye. What a page then does with
    # that - an anchor at the minute's own row - is the page's business.
    some_onset = OnsetDetected(incident_id=new_id(), onset=SOME_MINUTE)

    Scenario() \
        .given(some_onset) \
        .when(lambda: build_narration([some_onset])) \
        .then(the_only_line_names_the_minute(SOME_MINUTE))


@pytest.mark.unit
def test_the_line_saying_where_the_investigation_looked_from_names_that_minute() -> None:
    # One minute out of ninety, as the onset's line names its own: a reader is
    # never left to find it by eye.
    some_anchor = AnchoredOnTheAlarm(incident_id=new_id(), minute=SOME_MINUTE)

    Scenario() \
        .given(some_anchor) \
        .when(lambda: build_narration([some_anchor])) \
        .then(the_only_line_names_the_minute(SOME_MINUTE))


@pytest.mark.unit
def test_a_refuted_change_gives_what_putting_it_back_did_apart_from_the_verdict() -> None:
    # A document crediting the put-back says it alone: said with the verdict,
    # it credited the verdict too, beside a went_wrong item faulting it.
    some_put_back = f"was put back {SAID_ON}"
    a_refutation_put_back = VerdictReached(
        incident_id=new_id(), hypothesis_id=new_id(), outcome=Verdict.REFUTED,
        action_type=REVERT_FEATURE_FLAG, subject=SOME_FLAG,
        undone=Undone.RESTORED, undone_detail=some_put_back,
        candidate_number=None,
        performed=True
    )

    Scenario() \
        .given(a_refutation_put_back) \
        .when(lambda: [line.put_back for line in build_narration([a_refutation_put_back])]) \
        .then(
            the_answer_was([f"{SOME_FLAG} {some_put_back}"])
        )


@pytest.mark.unit
@pytest.mark.parametrize("a_line_acting_for_a_candidate", [
    lambda hypothesis_id: ActionTaken(incident_id=new_id(), hypothesis_id=hypothesis_id,
                                      candidate_number=SOME_CANDIDATE_NUMBER,
                                      action_type=ROLL_BACK_DEPLOYMENT,
                                      subject=SOME_SERVICE),
    lambda hypothesis_id: VerdictReached(incident_id=new_id(), hypothesis_id=hypothesis_id,
                                         candidate_number=SOME_CANDIDATE_NUMBER,
                                         outcome=Verdict.ESCALATED,
                                         action_type=ROLL_BACK_DEPLOYMENT,
                                         subject=SOME_SERVICE, performed=False),
    lambda hypothesis_id: ActionRefused(incident_id=new_id(), hypothesis_id=hypothesis_id,
                                        candidate_number=SOME_CANDIDATE_NUMBER,
                                        refusal=Refusal.NOTHING_COULD_CONFIRM_IT),
    lambda hypothesis_id: ActionRecommended(incident_id=new_id(), hypothesis_id=hypothesis_id,
                                            candidate_number=SOME_CANDIDATE_NUMBER,
                                            action_type=ROLL_BACK_DEPLOYMENT,
                                            subject=SOME_SERVICE)
], ids=["taken", "not-performed", "refused", "recommended"])
def test_a_line_acting_for_a_candidate_says_which_and_in_what_words(
    a_line_acting_for_a_candidate: Callable[[str], IncidentEvent]
) -> None:
    # So a destination with labels of its own for the candidates - the
    # write-up's C3 - can say it by the label: beside a row and a resolution
    # saying C3, "candidate cause #3" reads as a second candidate.
    some_hypothesis = new_id()
    some_event = a_line_acting_for_a_candidate(some_hypothesis)

    Scenario() \
        .given(some_event) \
        .when(lambda: build_narration([some_event])[0].names_candidate) \
        .then(
            the_answer_was(CandidateNamed(hypothesis_id=some_hypothesis,
                                          said_as=SOME_CANDIDATE_SAID_AS))
        )


@pytest.mark.unit
def test_a_verdict_on_an_action_performed_names_no_candidate() -> None:
    # Its action's own line said which; "Judged the action REFUTED" does not
    # name one, and a destination told it did would look for words that are
    # not there.
    some_verdict = VerdictReached(incident_id=new_id(), hypothesis_id=new_id(),
                                  candidate_number=SOME_CANDIDATE_NUMBER,
                                  outcome=Verdict.REFUTED,
                                  action_type=NOT_RECORDED,
                                  subject=NOT_RECORDED,
                                  performed=True)

    Scenario() \
        .given(some_verdict) \
        .when(lambda: build_narration([some_verdict])[0].names_candidate) \
        .then(
            the_answer_was(None)
        )


@pytest.mark.unit
def test_an_answer_is_marked_as_written_in_markdown() -> None:
    # The model answers in Markdown. Said so rather than rendered here: each
    # destination renders it in its own markup, and the record keeps what the
    # model wrote.
    dont_care_answer = "**Investigation (14:15)**\n- Reverted the flag"
    some_answering = an_answer(dont_care_answer)

    Scenario() \
        .given(some_answering) \
        .when(lambda: build_narration([some_answering])) \
        .then(_the_only_line_is_in_markdown(expected=True))


@pytest.mark.unit
def test_a_line_of_the_walk_s_own_is_not_marked_as_markdown() -> None:
    dont_care_detail = f"was put back {SAID_ON}"
    some_restore = ChangeUndone(
        incident_id=new_id(),
        subject=SOME_FLAG,
        outcome=Undone.RESTORED,
        detail=dont_care_detail
    )

    Scenario() \
        .given(some_restore) \
        .when(lambda: build_narration([some_restore])) \
        .then(_the_only_line_is_in_markdown(expected=False))


@pytest.mark.unit
@pytest.mark.parametrize("event", [
    a_person_writing(),
    StatusChanged(incident_id=new_id(), to_status=IncidentStatus.RESOLVED,
                  reported=Report(by=SOME_PERSON, channel=ReportChannel.CHAT_PLATFORM,
                                  platform=THE_CHAT_PLATFORM)),
    a_reading(Meaning.RESOLVE),
    an_offer(ResolutionOffered),
    an_offer(WithdrawalOffered),
    an_offer_expired(),
    an_answer(),
    a_post_slack_refused(),
    AlertJoined(incident_id=new_id(), alert=an_alert()),
    a_joined_alert_that_goes_on_in(new_id())
], ids=["person-wrote", "status-reported", "message-understood", "resolution-offered",
        "withdrawal-offered", "offer-expired", "question-answered", "communication-failed",
        "alert-joined", "joined-alert-settled"])
def test_a_line_written_outside_the_walk_says_so(event: IncidentEvent) -> None:
    # Written because somebody wrote in the thread or pressed on a page, by the
    # relay posting to Slack, or because another rule fired - never by the walk, so
    # where one lands among
    # the walk's lines is a matter of timing. A destination numbering the walk's
    # lines numbers these apart, or a person writing a second earlier renumbers
    # every line of the walk after it.
    Scenario() \
        .given(event) \
        .when(lambda: build_narration([event])) \
        .then(_the_only_line_is_outside_the_walk(expected=True))


@pytest.mark.unit
def test_the_line_of_a_joined_alert_taken_up_names_the_incident_that_goes_on_with_it() -> None:
    # The page leads there, which is where the alarm is followed from now on.
    some_other_incident = new_id()
    settled = a_joined_alert_that_goes_on_in(some_other_incident)

    Scenario() \
        .given(settled) \
        .when(lambda: build_narration([settled])) \
        .then(the_only_line_names_the_incident(some_other_incident))


@pytest.mark.unit
def test_the_line_of_an_ending_a_person_reported_carries_the_note_it_ends_in() -> None:
    # In their own words, which may be in a script that reads the other way: a page
    # lays them out by themselves, and cannot tell them from Argus's own sentence.
    some_note = "rolled the flag back by hand"
    a_report_with_a_note = StatusChanged(
        incident_id=new_id(), to_status=IncidentStatus.RESOLVED,
        reported=Report(by=SOME_PERSON, channel=ReportChannel.ARGUS_UI, note=some_note))

    Scenario() \
        .given(a_report_with_a_note) \
        .when(lambda: build_narration([a_report_with_a_note])) \
        .then(_the_only_line_ends_in_the_note(some_note))


@pytest.mark.unit
@pytest.mark.parametrize("event", [
    StatusChanged(incident_id=new_id(), to_status=IncidentStatus.RESOLVED,
                  reported=Report(by=SOME_PERSON, channel=ReportChannel.ARGUS_UI, note=None)),
    StatusChanged(incident_id=new_id(), to_status=IncidentStatus.MITIGATED, reported=None),
    OnsetDetected(incident_id=new_id(), onset=SOME_MINUTE)
], ids=["reported-with-no-note", "argus-s-own-move", "another-kind"])
def test_a_line_nobody_added_a_note_to_carries_none(event: IncidentEvent) -> None:
    Scenario() \
        .given(event) \
        .when(lambda: [line.note for line in build_narration([event])]) \
        .then(the_answer_was([""]))


@pytest.mark.unit
@pytest.mark.parametrize("event", [
    StatusChanged(incident_id=new_id(), to_status=IncidentStatus.MITIGATED, reported=None),
    OnsetDetected(incident_id=new_id(), onset=SOME_MINUTE),
    a_weighing(Standing.SUPPORTED)
], ids=["status-changed", "onset-detected", "lead-weighed"])
def test_a_line_the_walk_wrote_says_so(event: IncidentEvent) -> None:
    # A lead weighed among them: it answers what a person wrote, and it is still
    # the walk's line, taken at the walk's own step.
    Scenario() \
        .given(event) \
        .when(lambda: build_narration([event])) \
        .then(_the_only_line_is_outside_the_walk(expected=False))


@pytest.mark.unit
def test_a_recalled_line_names_the_nearest_incident_for_a_destination_to_link() -> None:
    # Carried as the value it is rather than as a link, as the minute an onset
    # names is: a destination with a page per incident leads there, and one
    # without simply reads the sentence.
    the_nearest_incident = new_id()
    some_incident_behind_it = new_id()

    a_recall = SimilarIncidentsRecalled(
        incident_id=new_id(),
        recalled=[recalled(the_nearest_incident), recalled(some_incident_behind_it)]
    )

    Scenario() \
        .given(a_recall) \
        .when(lambda: build_narration([a_recall])) \
        .then(the_only_line_names_the_incident(the_nearest_incident))


@pytest.mark.unit
def test_a_proposed_fix_names_the_address_it_can_be_read_at() -> None:
    # Said as a value, not as markup: the page makes it a link, Slack makes it
    # a link of its own, and a destination with neither reads the sentence. The
    # line already spells the URL out for that last reader - this is how the
    # other two know that the word they are marking is somewhere to go.
    a_proposal = a_fix_attempt(FixOutcome.PROPOSED, pull_request=a_pull_request())

    Scenario() \
        .given(a_proposal) \
        .when(lambda: build_narration([a_proposal])) \
        .then(_the_only_line_names_the_address(SOME_PR_URL))


@pytest.mark.unit
def test_a_fix_that_proposed_nothing_names_no_address() -> None:
    # The marked word on a failed attempt is the refusal, which is prose. A
    # destination that took every marked word for an address would turn "could
    # not reach the repository" into a link to nowhere.
    some_detail = "the repository refused the branch"
    no_address = ""
    a_fix_that_could_not_be_proposed = a_fix_attempt(FixOutcome.NOT_POSSIBLE,
                                                      detail=some_detail)

    Scenario() \
        .given(a_fix_that_could_not_be_proposed) \
        .when(lambda: build_narration([a_fix_that_could_not_be_proposed])) \
        .then(_the_only_line_names_the_address(no_address))


@pytest.mark.unit
@pytest.mark.parametrize("outcome", [
    FixOutcome.NOT_WARRANTED, FixOutcome.NOT_OPENED, FixOutcome.DECLINED
])
def test_what_code_fix_said_of_the_code_travels_beside_a_fix_no_pull_request_holds(
        outcome: FixOutcome) -> None:
    # What the model said would have to change somewhere else reached the
    # postmortem alone: the page and the thread said "found no code-level fix"
    # and nothing of where to look instead. Labelled as a reading nothing ran,
    # so it is not taken for a plan of Argus's.
    some_fix = a_fix_attempt(outcome, explanation=SOME_EXPLANATION)

    Scenario() \
        .given(some_fix) \
        .when(lambda: build_narration([some_fix])) \
        .then(_the_only_lines_aside_says(SOME_EXPLANATION, "nothing ran"))


@pytest.mark.unit
def test_a_proposed_fix_carries_no_aside_as_its_pull_request_holds_the_explanation() -> None:
    some_proposal = a_fix_attempt(FixOutcome.PROPOSED, pull_request=a_pull_request(),
                                   explanation=SOME_EXPLANATION)

    Scenario() \
        .given(some_proposal) \
        .when(lambda: build_narration([some_proposal])) \
        .then(_the_only_line_carries_no_aside())


@pytest.mark.unit
def test_a_fix_attempt_that_said_nothing_of_the_code_carries_no_aside() -> None:
    some_detail = "the repository refused the branch"
    a_fix_that_could_not_be_proposed = a_fix_attempt(FixOutcome.NOT_POSSIBLE,
                                                      detail=some_detail)

    Scenario() \
        .given(a_fix_that_could_not_be_proposed) \
        .when(lambda: build_narration([a_fix_that_could_not_be_proposed])) \
        .then(_the_only_line_carries_no_aside())


@pytest.mark.unit
def test_a_retrieval_line_carries_the_channel_it_asked_about() -> None:
    # A request is paired with the read that answered it by what it asked for,
    # and its words are not something to match on.
    some_request = RetrievalRequested(
        incident_id=new_id(),
        channel=RetrievalChannel.CHANGES,
        window_start=AN_EARLIER_MINUTE,
        window_end=SOME_MINUTE
    )

    Scenario() \
        .given(some_request) \
        .when(lambda: build_narration([some_request])) \
        .then(_the_only_line_carries_the_channel(RetrievalChannel.CHANGES))


def _the_only_line_carries_the_minutes(expected: list[str]) -> Assertion[list[NarrationLine]]:
    def assertion(narration: list[NarrationLine]) -> bool:
        carried = [bucket.bucket_id for bucket in the_only(narration).buckets]

        if carried != expected:
            raise AssertionError(f"Expected the minutes {expected}, got {carried}.")

        return True

    return assertion


def _the_only_line_carries_the_changes(
    expected: list[ChangeEvent]
) -> Assertion[list[NarrationLine]]:
    def assertion(narration: list[NarrationLine]) -> bool:
        carried = the_only(narration).changes

        if carried != expected:
            raise AssertionError(f"Expected the changes {expected}, got {carried}.")

        return True

    return assertion


def _the_only_line_carries_the_flag_changes(
    expected: list[FlagChange]
) -> Assertion[list[NarrationLine]]:
    def assertion(narration: list[NarrationLine]) -> bool:
        carried = the_only(narration).flag_changes

        if carried != expected:
            raise AssertionError(f"Expected the toggles {expected}, got {carried}.")

        return True

    return assertion


def _the_only_line_names_the_address(expected: str) -> Assertion[list[NarrationLine]]:
    """Where the line points, carried as the value it is.

    Separate from the marked word on purpose: they are the same string on a
    proposal and different things on every other outcome, and a destination
    linking whatever happens to be marked is the bug this exists to prevent.
    """
    def assertion(narration: list[NarrationLine]) -> bool:
        line = the_only(narration)

        if line.names_url != expected:
            raise AssertionError(
                f"Expected the line to name [{expected}], got [{line.names_url}]."
            )

        return True

    return assertion


def _the_only_lines_aside_says(*expected: str) -> Assertion[list[NarrationLine]]:
    def assertion(narration: list[NarrationLine]) -> bool:
        line = the_only(narration)
        missing = [one for one in expected if one not in line.aside]

        if missing:
            raise AssertionError(
                f"Expected the line's aside to say {missing}, and it said [{line.aside}]."
            )

        return True

    return assertion


def _the_only_line_carries_no_aside() -> Assertion[list[NarrationLine]]:
    def assertion(narration: list[NarrationLine]) -> bool:
        line = the_only(narration)

        if line.aside:
            raise AssertionError(f"Expected the line to carry no aside, and it carried "
                                 f"[{line.aside}].")

        return True

    return assertion


def _the_only_line_ends_in_the_note(expected: str) -> Assertion[list[NarrationLine]]:
    def assertion(narration: list[NarrationLine]) -> bool:
        line = the_only(narration)

        if line.note != expected or not line.after_emphasis.endswith(expected):
            raise AssertionError(f"Expected the line to end in the note [{expected}] and to "
                                 f"carry it, and it carried [{line.note}] and ended in "
                                 f"[{line.after_emphasis}].")

        return True

    return assertion


def _the_only_line_is_outside_the_walk(*, expected: bool) -> Assertion[list[NarrationLine]]:
    def assertion(narration: list[NarrationLine]) -> bool:
        line = the_only(narration)

        if line.outside_the_walk != expected:
            raise AssertionError(
                f"Expected the line {'' if expected else 'not '}to be written outside "
                f"the walk, it says [{line.outside_the_walk}]."
            )

        return True

    return assertion


def _the_only_line_is_in_markdown(*, expected: bool) -> Assertion[list[NarrationLine]]:
    def assertion(narration: list[NarrationLine]) -> bool:
        line = the_only(narration)

        if line.emphasis_is_markdown is not expected:
            raise AssertionError(
                f"Expected the marked part in Markdown to be [{expected}], got "
                f"[{line.emphasis_is_markdown}]."
            )

        return True

    return assertion


def _the_only_line_carries_the_channel(expected: RetrievalChannel
                                       ) -> Assertion[list[NarrationLine]]:
    def assertion(narration: list[NarrationLine]) -> bool:
        channel = the_only(narration).channel

        if channel is not expected:
            raise AssertionError(f"Expected the channel {expected}, got {channel}.")

        return True

    return assertion

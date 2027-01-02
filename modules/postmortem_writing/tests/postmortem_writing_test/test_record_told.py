"""What the record already holds, as the model is told it, so that the write-up
neither says it again nor contradicts it.
"""

from __future__ import annotations

import pytest
from argus_testkit import Scenario
from core import parse_iso
from evidence_contract import ChangeEvent, ChangeKind, Ownership, ServiceDependency
from fix_contract import FixOutcome, OpenedPullRequest
from mitigation_contract import Verdict
from postmortem_writing.record_told import the_record_told

from postmortem_writing_test.framework.builders import (
    a_candidate,
    a_code_reading,
    a_measured_incident,
    an_evidence_bundle,
)
from postmortem_writing_test.framework.telling import does_not_say, says, says_on_one_line


@pytest.mark.unit
def test_a_corruption_s_write_up_is_told_rewriting_what_was_written_is_left_to_a_person() -> None:
    # A write-up listed under what went wrong that only Code-Fix's repair
    # script, which nothing had run, mends the totals already written short. A
    # person running it is the design, and what is left short is still at risk.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(
                fix_explanation="dont care",
                candidates=[a_candidate("dont care", failure_mode="silent-data-corruption")])
        ) \
        .when(
            lambda: the_record_told(evidence, a_measured_incident())
        ) \
        .then(
            says("Rewriting what the incident wrote wrong is left to a person by design: say "
                 "it in still_at_risk and the action items, never under went_wrong.")
        )


@pytest.mark.unit
def test_a_write_up_led_by_another_mode_is_not_told_of_rewriting_what_was_written() -> None:
    Scenario() \
        .given(
            evidence := an_evidence_bundle(
                fix_explanation="dont care",
                candidates=[a_candidate("dont care", failure_mode="feature-flag-toggle"),
                            a_candidate("dont care", failure_mode="silent-data-corruption")])
        ) \
        .when(
            lambda: the_record_told(evidence, a_measured_incident())
        ) \
        .then(
            does_not_say("Rewriting what the incident wrote wrong")
        )


@pytest.mark.unit
def test_a_corruption_s_write_up_is_told_of_rewriting_where_code_fix_read_nothing() -> None:
    # An incident with no reading of the code can list the same thing.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(
                candidates=[a_candidate("dont care", failure_mode="silent-data-corruption")])
        ) \
        .when(
            lambda: the_record_told(evidence, a_measured_incident())
        ) \
        .then(
            says("Rewriting what the incident wrote wrong is left to a person by design")
        )


@pytest.mark.unit
def test_the_model_is_told_the_action_items_the_record_already_holds() -> None:
    # Numbered before it is asked, so a contributing factor can name one and its
    # own proposals follow on rather than repeat them.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(
                actions=[],
                pull_request=OpenedPullRequest(
                    number=7, url="https://github.invalid/ohadraz/io-shop/pull/7",
                    branch="argus/fix-abc"))
        ) \
        .when(
            lambda: the_record_told(evidence, a_measured_incident())
        ) \
        .then(
            says("AI-1", "Review and merge the proposed fix")
        )


@pytest.mark.unit
def test_a_record_holding_no_action_item_is_said_to_hold_none() -> None:
    # Left as a heading over nothing, or as nothing at all, the model is not
    # told that every item is its own to propose.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(actions=[], pull_request=None)
        ) \
        .when(
            lambda: the_record_told(evidence, a_measured_incident())
        ) \
        .then(
            says("Action items the record already holds:\n  - none")
        )


@pytest.mark.unit
def test_the_model_is_told_the_fix_not_kept_is_written_again_by_the_record_s_item() -> None:
    # With no item for it, write-ups proposed the change outside the repository
    # as an item of their own in four of four - half of what this item holds -
    # and no check refuses an item repeating one the record holds.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(
                actions=[], code_reading=a_code_reading(outcome=FixOutcome.NOT_OPENED))
        ) \
        .when(
            lambda: the_record_told(evidence, a_measured_incident())
        ) \
        .then(
            says("Code-Fix kept none of the fix it wrote: AI-1 is writing it again, both its "
                 "change to the repository and the change outside it - propose neither again.")
        )


@pytest.mark.unit
def test_the_model_is_told_asking_whoever_runs_the_failed_service_is_the_record_s_item() -> None:
    # No code fix was looked for, and the item to ask the provider is the
    # record's: said beside it, so the write-up writes no second one - as it
    # wrote half of the fix-not-kept item as one of its own.
    some_provider = ServiceDependency(name="kuki-pay", purpose="dont care",
                                      host="api.kuki-pay.example", owner="Kuki Payments Ltd",
                                      ownership=Ownership.THIRD_PARTY)

    Scenario() \
        .given(
            evidence := an_evidence_bundle(actions=[]).model_copy(
                update={"whose_service_failed": some_provider})
        ) \
        .when(
            lambda: the_record_told(evidence, a_measured_incident())
        ) \
        .then(
            says(f"{some_provider.owner} runs {some_provider.name}, so no code fix was looked "
                 f"for: AI-1 asks them to restore it - propose no item of your own for it.")
        )


@pytest.mark.unit
@pytest.mark.parametrize(("branch", "said"), [
    ("argus/fix-abc", "Code-Fix could not propose the fix it wrote: AI-1 is opening its pull "
                      "request from argus/fix-abc - do not propose it again."),
    (None, "Code-Fix could not put the fix it wrote on a branch: AI-1 is writing it again "
           "- do not propose it again.")
], ids=["left-on-a-branch", "on-no-branch"])
def test_the_model_is_told_the_fix_not_proposed_is_proposed_by_the_record_s_item(
        branch: str | None, said: str) -> None:
    # As with a fix not kept: no check refuses an item repeating one the
    # record holds, so the model is told the record's item has it.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(
                actions=[], code_reading=a_code_reading(outcome=FixOutcome.NOT_POSSIBLE,
                                                        unproposed=True, branch_written=branch))
        ) \
        .when(
            lambda: the_record_told(evidence, a_measured_incident())
        ) \
        .then(
            says(said)
        )


@pytest.mark.unit
def test_the_model_is_told_the_record_holds_nothing_of_the_pull_request_after_it_opened() -> None:
    # Told only "Review and merge the proposed fix", one write-up said the fix
    # "passed through review" and another that a gap "stayed open until a human
    # reviewed the PR" - neither in the record. Argus never reads the pull
    # request after opening it, so it cannot say it is unreviewed either: what it
    # knows is what it did, and that nothing after is recorded. Told that, a
    # write-up's summary told its reader so too, which the document already
    # says beside the pull request.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(
                pull_request=OpenedPullRequest(
                    number=7, url="https://github.invalid/ohadraz/io-shop/pull/7",
                    branch="argus/fix-abc"))
        ) \
        .when(
            lambda: the_record_told(evidence, a_measured_incident())
        ) \
        .then(
            says("PR #7 is a draft Argus opened for a person to review and merge. "
                 "The record holds nothing about it after that: do not say it was "
                 "reviewed, approved or merged, or that it was not - nor that the "
                 "record holds nothing, which the document says itself.")
        )


@pytest.mark.unit
def test_the_model_is_told_nothing_ran_the_fix_it_proposed() -> None:
    # Told the pull request was a draft for a person to review, a write-up
    # praised it for correcting the scrape config - a fix nothing ran.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(
                pull_request=OpenedPullRequest(
                    number=7, url="https://github.invalid/ohadraz/io-shop/pull/7",
                    branch="argus/fix-abc"))
        ) \
        .when(
            lambda: the_record_told(evidence, a_measured_incident())
        ) \
        .then(
            says("Nothing ran its test or its fix: say what it proposes, not that "
                 "it corrects anything.")
        )


@pytest.mark.unit
def test_an_incident_with_no_trigger_is_told_nothing_of_one() -> None:
    # A heading over nothing tells the model there is something it has failed
    # to see.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(candidates=[], changes=[])
        ) \
        .when(
            lambda: the_record_told(evidence, a_measured_incident())
        ) \
        .then(
            does_not_say("already states what set it off")
        )


@pytest.mark.unit
def test_a_trigger_nothing_tested_is_named_as_suspected() -> None:
    # The document's Trigger section says "Suspected, not confirmed" of the
    # change an untested leading candidate blamed. Named bare in the brief, it
    # is a trigger the model is told the document states as fact.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(
                candidates=[a_candidate("dont care", subject="checkout-v2",
                                        from_state="off", to_state="on")],
                changes=[ChangeEvent(kind=ChangeKind.FLAG_TOGGLE,
                                     occurred_at=parse_iso("2026-09-02T11:59:52Z"),
                                     reference="checkout-v2", summary="dont care")])
        ) \
        .when(
            lambda: the_record_told(evidence, a_measured_incident())
        ) \
        .then(
            says_on_one_line("already states what set it off", "[P1]",
                             "suspected, not confirmed")
        )


@pytest.mark.unit
def test_the_brief_names_the_trigger_s_own_change_where_another_shares_its_instant() -> None:
    # The decoy's row is listed first. Matched by instant, the brief told the
    # model the document's trigger was the decoy - in the one case built to
    # test that confusion.
    the_instant = parse_iso("2026-09-02T11:59:52Z")

    Scenario() \
        .given(
            evidence := an_evidence_bundle(
                candidates=[a_candidate("dont care", subject="checkout-v2",
                                        from_state="off", to_state="on",
                                        tested=True, result=Verdict.CONFIRMED)],
                changes=[ChangeEvent(kind=ChangeKind.FLAG_TOGGLE, occurred_at=the_instant,
                                     reference="some-decoy-flag", summary="dont care"),
                         ChangeEvent(kind=ChangeKind.FLAG_TOGGLE, occurred_at=the_instant,
                                     reference="checkout-v2", summary="dont care")])
        ) \
        .when(
            lambda: the_record_told(evidence, a_measured_incident())
        ) \
        .then(
            says_on_one_line("already states what set it off", "the change [P2]")
        )


@pytest.mark.unit
@pytest.mark.parametrize(("from_state", "to_state", "named"), [
    ("off", "on", "checkout-v2 went from off to on"),
    (None, "on", "checkout-v2 went from unknown to on"),
    ("off", None, "checkout-v2 went from off to unknown")
], ids=["both-ends", "to-state-only", "from-state-only"])
def test_a_trigger_no_change_read_dates_is_named_by_its_move_as_the_trigger_section_says_it(
        from_state: str | None, to_state: str | None, named: str) -> None:
    # The change feed read nothing, and the Trigger section still says what
    # moved, an end nobody recorded as unknown. Said nothing of, the model is
    # not told the document states it; said otherwise, the two name one change
    # two ways.
    Scenario() \
        .given(
            evidence := an_evidence_bundle(
                candidates=[a_candidate("dont care", subject="checkout-v2",
                                        from_state=from_state, to_state=to_state,
                                        tested=True, result=Verdict.CONFIRMED)],
                changes=[])
        ) \
        .when(
            lambda: the_record_told(evidence, a_measured_incident())
        ) \
        .then(
            says_on_one_line("already states what set it off", named)
        )


@pytest.mark.unit
def test_an_incident_that_opened_no_pull_request_is_told_nothing_of_one() -> None:
    Scenario() \
        .given(
            evidence := an_evidence_bundle(pull_request=None)
        ) \
        .when(
            lambda: the_record_told(evidence, a_measured_incident())
        ) \
        .then(
            does_not_say("The record holds nothing about it after that")
        )

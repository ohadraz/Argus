"""Why an action was not taken, in the one sentence every reader says it in.

The timeline, a candidate's row and the review all say why the gate refused,
and three spellings of one reason read as three reasons. Each sentence carries
its own subject, so it reads the same after "Refused to act - ", as a row on
its own, and as a review's reason.
"""

from __future__ import annotations

import pytest
from argus_testkit import (
    Assertion,
    Scenario,
    all_of,
    an_error_was_raised,
    attempting,
    the_answer_was,
    the_error_mentioned,
)
from core import parse_iso
from evidence_contract import AudienceChange
from mitigation_contract import (
    WHAT_IS_TRUE_OF,
    AfterARefusal,
    Refusal,
    SaidBeside,
    which_audience,
    which_ceiling,
    why_it_was_refused,
)
from mitigation_contract.refusal import refuse_a_refusal_without_its_facts

THE_FLAGS_HISTORY = "the history of the flags"
THE_DEPLOYS_HISTORY = "the history of the deploys"


@pytest.mark.unit
@pytest.mark.parametrize(("refusal", "said"), [
    (Refusal.NO_MITIGATION_PROPOSED,
     "nothing in the evidence said what to act on to test the candidate"),
    (Refusal.NAMED_CHANGE_NOT_RECORDED,
     "the change the candidate names is not in the record of what changed, so undoing "
     "it is left to a person"),
    (Refusal.CARRIED_BY_SEVERAL_DEPLOYS,
     "several recorded deploys made the change the candidate names, and nothing says "
     "which to undo"),
    (Refusal.FLAG_ALREADY_PUT_BACK,
     "the flag was already put back, so there is nothing to undo"),
    (Refusal.FLAG_CHANGED_ONLY_SINCE,
     "the flag the candidate names was read as changing only after the incident began, "
     "so undoing it is left to a person"),
    (Refusal.FLAG_AUDIENCE_CHANGED,
     "the change the candidate names is to who gets the flag, and Argus only switches a "
     "flag on or off, so putting it back is left to a person"),
    (Refusal.DEPLOYED_AGAIN_SINCE,
     "another revision was deployed after the incident began, so a rollback would return "
     "the service to the one the candidate blames"),
    (Refusal.NEWEST_DEPLOY_NOT_BLAMED,
     "the newest deployment is not the one the candidate blames, so a rollback would take "
     "another change away and leave that one in place"),
    (Refusal.FLAG_HISTORY_NOT_READ,
     "the history of the flags could not be read, so undoing the change the candidate "
     "names is left to a person"),
    (Refusal.DEPLOY_HISTORY_NOT_READ,
     "the history of the deploys could not be read, so undoing the change the candidate "
     "names is left to a person"),
    (Refusal.NEITHER_HISTORY_READ,
     "neither the history of the flags nor the history of the deploys could be read, so "
     "undoing the change the candidate names is left to a person"),
    (Refusal.PLACEMENT_NOT_READ,
     "where the service's replicas run could not be read, so holding them to one card is "
     "left to a person"),
    (Refusal.SOMEBODY_ELSES_SERVICE,
     "the failure is in a service another company runs, and nothing Argus can do "
     "reaches it"),
    (Refusal.WOULD_UNDO_A_MEANT_CHANGE,
     "the only action that would test the candidate undoes a change that was made "
     "on purpose"),
    (Refusal.NOT_A_GENERIC_MITIGATION,
     "the action that would test the candidate is not of a kind Argus may take "
     "unasked"),
    (Refusal.OUTSIDE_WHAT_ARGUS_MAY_TOUCH,
     "the action that would test the candidate is addressed to a service outside "
     "the estate Argus may act on"),
    (Refusal.NOTHING_COULD_CONFIRM_IT,
     "nothing would say whether the action that would test the candidate worked "
     "inside the time Argus waits, so it is recommended rather than taken"),
    (Refusal.METRICS_NOT_READ,
     "the metrics could not be read, so nothing says whether the action that would test "
     "the candidate could be confirmed, and it is recommended rather than taken"),
    (Refusal.THE_SERVICE_CAME_BACK,
     "the service came back before the action that would test the candidate was taken, so "
     "nothing would say whether it worked, and it is recommended rather than taken"),
    (Refusal.AT_ITS_AUTOSCALER_S_CEILING,
     "the service already runs as many replicas as its autoscaler may ask for, so more "
     "would be taken back, and raising that ceiling is recommended rather than done"),
    (Refusal.SUBJECT_ALREADY_OPEN,
     "another change of Argus's to the same thing is in progress or may still be in "
     "place, so it was left alone")
], ids=["no-mitigation-proposed", "named-change-not-recorded",
        "carried-by-several-deploys", "flag-already-put-back",
        "flag-changed-only-since", "flag-audience-changed", "deployed-again-since",
        "newest-deploy-not-blamed",
        "flag-history-not-read", "deploy-history-not-read", "neither-history-read",
        "placement-not-read",
        "somebody-elses-service", "would-undo-a-meant-change", "not-a-generic-mitigation",
        "outside-what-argus-may-touch", "nothing-could-confirm-it",
        "metrics-not-read", "the-service-came-back", "at-its-autoscaler-s-ceiling",
        "subject-already-open"])
def test_each_refusal_is_said_in_its_one_sentence(refusal: Refusal, said: str) -> None:
    # Every one the review can show names what it is about - "the candidate",
    # "the action that would test the candidate" - because a review's reason
    # has no line before it to lend a bare "it" or "the action" a meaning.
    #
    # Those that reach the gate with no action say what was missing, or that
    # nothing is left to undo, rather than that nothing was proposed. Told "no
    # mitigation was proposed for the candidate" of a flag the provider had no
    # record of changing, a write-up said Argus had no mitigation for a flag,
    # asked for one to be built, and never told a person to switch the flag off.
    Scenario() \
        .given(refusal) \
        .when(lambda: why_it_was_refused(refusal)) \
        .then(the_answer_was(said))


@pytest.mark.unit
@pytest.mark.parametrize(("ceiling", "said"), [
    (5, " - its ceiling is [5]"),
    (None, "")
], ids=["kept", "not kept"])
def test_the_ceiling_a_scale_out_was_refused_at_is_said_after_the_sentence(
        ceiling: int | None, said: str) -> None:
    # The person raising it starts from what it is.
    Scenario() \
        .given(ceiling) \
        .when(lambda: which_ceiling(ceiling)) \
        .then(the_answer_was(said))


@pytest.mark.unit
@pytest.mark.parametrize(("actor", "said"), [
    ("dana", " - [new-checkout] went from 5% of users to everybody, by dana"),
    (None, " - [new-checkout] went from 5% of users to everybody")
], ids=["by-somebody", "by-nobody-named"])
def test_who_got_the_flag_and_who_does_is_said_after_the_sentence(actor: str | None,
                                                                  said: str) -> None:
    # The person putting it back starts from what it was.
    Scenario() \
        .given(changed := AudienceChange(flag="new-checkout", before="5% of users",
                                         after="everybody",
                                         occurred_at=parse_iso("2026-09-22T09:15:00Z"),
                                         actor=actor)) \
        .when(lambda: which_audience(changed)) \
        .then(the_answer_was(said))


@pytest.mark.unit
def test_nothing_is_said_after_the_sentence_where_who_got_it_was_not_kept() -> None:
    Scenario() \
        .when(lambda: which_audience(None)) \
        .then(the_answer_was(""))


@pytest.mark.unit
def test_every_refusal_has_a_sentence() -> None:
    # Over the whole enum rather than per member: what must hold is that no
    # refusal reaches a reader as a blank, and a test naming the ones that exist
    # today says nothing about the next.
    Scenario() \
        .given(every_reason_to_refuse := list(Refusal)) \
        .when(lambda: {
            refusal: why_it_was_refused(refusal) for refusal in every_reason_to_refuse
        }) \
        .then(_every_refusal_was_put_into_words())


@pytest.mark.unit
@pytest.mark.parametrize(("then", "the_refusals"), [
    (AfterARefusal.THE_ACTION_RECOMMENDED,
     {Refusal.NOTHING_COULD_CONFIRM_IT, Refusal.METRICS_NOT_READ, Refusal.THE_SERVICE_CAME_BACK,
      Refusal.AT_ITS_AUTOSCALER_S_CEILING}),
    (AfterARefusal.NOTHING_FOR_THE_MODE,
     {Refusal.SOMEBODY_ELSES_SERVICE, Refusal.WOULD_UNDO_A_MEANT_CHANGE}),
    (AfterARefusal.THE_NEXT_CANDIDATE,
     {Refusal.NO_MITIGATION_PROPOSED, Refusal.NAMED_CHANGE_NOT_RECORDED,
      Refusal.CARRIED_BY_SEVERAL_DEPLOYS, Refusal.FLAG_HISTORY_NOT_READ,
      Refusal.DEPLOY_HISTORY_NOT_READ, Refusal.NEITHER_HISTORY_READ, Refusal.PLACEMENT_NOT_READ,
      Refusal.FLAG_ALREADY_PUT_BACK, Refusal.FLAG_CHANGED_ONLY_SINCE,
      Refusal.FLAG_AUDIENCE_CHANGED, Refusal.DEPLOYED_AGAIN_SINCE,
      Refusal.NEWEST_DEPLOY_NOT_BLAMED, Refusal.NOT_A_GENERIC_MITIGATION,
      Refusal.OUTSIDE_WHAT_ARGUS_MAY_TOUCH, Refusal.SUBJECT_ALREADY_OPEN})
], ids=lambda each: each.value if isinstance(each, AfterARefusal) else "")
def test_a_refusal_leaves_the_walk_where_its_kind_does(then: AfterARefusal,
                                                       the_refusals: set[Refusal]) -> None:
    # The whole enum between the three, so a refusal is in one of these lists or the
    # sets differ.
    Scenario() \
        .given(then) \
        .when(lambda: {refusal for refusal, facts in WHAT_IS_TRUE_OF.items()
                       if facts.then is then}) \
        .then(the_answer_was(the_refusals))


@pytest.mark.unit
def test_only_evidence_that_named_nothing_leaves_the_next_step_to_the_analysis() -> None:
    # Every other reason is a boundary of Argus's, and what comes after one is a person's.
    Scenario() \
        .when(lambda: {refusal for refusal, facts in WHAT_IS_TRUE_OF.items()
                       if not facts.a_person_s_next}) \
        .then(the_answer_was({Refusal.NO_MITIGATION_PROPOSED}))


@pytest.mark.unit
def test_a_refusal_for_a_record_nobody_read_says_which_records() -> None:
    # The metrics are none of them: that refusal ends the trying and is a recommendation,
    # while these say why the walk had nothing it could try.
    Scenario() \
        .when(lambda: {refusal: facts.unread for refusal, facts in WHAT_IS_TRUE_OF.items()
                       if facts.unread}) \
        .then(the_answer_was({
            Refusal.FLAG_HISTORY_NOT_READ: (THE_FLAGS_HISTORY,),
            Refusal.DEPLOY_HISTORY_NOT_READ: (THE_DEPLOYS_HISTORY,),
            Refusal.NEITHER_HISTORY_READ: (THE_FLAGS_HISTORY, THE_DEPLOYS_HISTORY),
            Refusal.PLACEMENT_NOT_READ: ("where the service's replicas run",)
        }))


@pytest.mark.unit
def test_a_refusal_whose_line_says_more_than_its_sentence_says_what() -> None:
    Scenario() \
        .when(lambda: {refusal: facts.beside for refusal, facts in WHAT_IS_TRUE_OF.items()
                       if facts.beside is not SaidBeside.NOTHING}) \
        .then(the_answer_was({
            Refusal.SOMEBODY_ELSES_SERVICE: SaidBeside.WHOM_TO_ASK,
            Refusal.SUBJECT_ALREADY_OPEN: SaidBeside.WHOSE_OPEN_CHANGE,
            Refusal.DEPLOYED_AGAIN_SINCE: SaidBeside.WHICH_REVISIONS,
            Refusal.NEWEST_DEPLOY_NOT_BLAMED: SaidBeside.WHICH_REVISIONS,
            Refusal.FLAG_AUDIENCE_CHANGED: SaidBeside.BOTH_SETTINGS,
            Refusal.AT_ITS_AUTOSCALER_S_CEILING: SaidBeside.THE_CEILING
        }))


@pytest.mark.unit
@pytest.mark.parametrize("refusal", list(Refusal), ids=lambda refusal: refusal.value)
def test_a_table_short_of_a_refusal_is_refused_by_its_name(refusal: Refusal) -> None:
    # As this module is imported, and not in the gate as an incident acts.
    Scenario() \
        .given(a_table_without_it := [each for each in WHAT_IS_TRUE_OF if each is not refusal]) \
        .when(attempting(lambda: refuse_a_refusal_without_its_facts(a_table_without_it))) \
        .then(all_of(
            an_error_was_raised(TypeError),
            the_error_mentioned(refusal.value)
        ))


@pytest.mark.unit
def test_a_table_with_the_facts_of_no_refusal_is_refused_by_its_name() -> None:
    some_withdrawn_refusal = "tried-too-often"

    Scenario() \
        .given(a_table_with_one_too_many := [*WHAT_IS_TRUE_OF, some_withdrawn_refusal]) \
        .when(attempting(lambda: refuse_a_refusal_without_its_facts(a_table_with_one_too_many))) \
        .then(all_of(
            an_error_was_raised(TypeError),
            the_error_mentioned(some_withdrawn_refusal)
        ))


def _every_refusal_was_put_into_words() -> Assertion[dict[Refusal, str]]:
    def assertion(said: dict[Refusal, str]) -> bool:
        wordless = [refusal.value for refusal, sentence in said.items() if not sentence]

        if wordless:
            raise AssertionError(
                f"{sorted(wordless)} have no sentence, so a reader told of one of those "
                f"refusals is told nothing."
            )

        return True

    return assertion

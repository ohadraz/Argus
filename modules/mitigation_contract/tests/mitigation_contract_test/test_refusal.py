"""Why an action was not taken, in the one sentence every reader says it in.

The timeline, a candidate's row and the review all say why the gate refused,
and three spellings of one reason read as three reasons. Each sentence carries
its own subject, so it reads the same after "Refused to act - ", as a row on
its own, and as a review's reason.
"""

from __future__ import annotations

import pytest
from argus_testkit import Assertion, Scenario, the_answer_was
from core import parse_iso
from evidence_contract import AudienceChange
from mitigation_contract import (
    Refusal,
    which_audience,
    which_ceiling,
    why_it_was_refused,
)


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
    # The lookup is a subscript, not a `get`, so a value with no sentence does
    # not degrade to a blank - it raises, in the gate before anything is tried
    # and in the narration that exists to say what happened.
    #
    # Over the whole enum rather than per member: what must hold is that no
    # refusal reaches a reader as a value nobody wrote a sentence for, and a
    # test naming the seven that exist today says nothing about the eighth.
    Scenario() \
        .given(every_reason_to_refuse := list(Refusal)) \
        .when(lambda: {
            refusal: _what_a_reader_is_told_about(refusal)
            for refusal in every_reason_to_refuse
        }) \
        .then(_every_refusal_was_put_into_words())


def _what_a_reader_is_told_about(refusal: Refusal) -> str:
    """The sentence for one refusal, or the empty string where there is none.

    Caught rather than allowed to raise, so the assertion below names every
    refusal without a sentence instead of the test ending on the first one.
    """
    try:
        return why_it_was_refused(refusal)
    except KeyError:
        return ""


def _every_refusal_was_put_into_words() -> Assertion[dict[Refusal, str]]:
    def assertion(said: dict[Refusal, str]) -> bool:
        wordless = [refusal.value for refusal, sentence in said.items() if not sentence]

        if wordless:
            raise AssertionError(
                f"{sorted(wordless)} have no sentence, so a walk refused for one of "
                f"those reasons fails at the gate, and its narration fails with it."
            )

        return True

    return assertion

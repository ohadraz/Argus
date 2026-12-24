"""The tool the model answers through: what each field asks for, and which
fields an incident is offered.

Every sentence asserted here is one a write-up went wrong without, said in the
field it is about rather than once for them all.
"""

from __future__ import annotations

from typing import Any

import pytest
from agent_runtime import ToolDefinition
from argus_testkit import Assertion, Scenario, all_of, the_answer_was
from postmortem_contract import LogsInTheGap
from postmortem_writing.answer import (
    ACTION_ITEMS_FIELD,
    ADDRESSED_BY_FIELD,
    ANSWERS_FIELD,
    ASSUMPTIONS_FIELD,
    CAUSAL_CHAIN_FIELD,
    CAUSE_IN_PLAIN_WORDS_FIELD,
    CAUSE_RESTS_ON_AN_UNRUN_READING_FIELD,
    CONTRIBUTING_FACTORS_FIELD,
    GOT_LUCKY_FIELD,
    HAD_IT_BEEN_OTHERWISE_FIELD,
    ITEM_FIELD,
    LABEL_FIELD,
    LEAD_EFFECTS_FIELD,
    LESSONS_FIELD,
    LOGS_SHOW_SERVING_AS_BEFORE_FIELD,
    REACHES_A_CAUSE_FIELD,
    REQUIRED_FIELDS,
    ROOT_CAUSE_FIELD,
    RULED_OUT_FIELD,
    STILL_AT_RISK_FIELD,
    STOPS_THE_HARM_FIELD,
    SYMPTOM_FIELD,
    SYMPTOM_WORDS_AT_MOST,
    TIMED_BY_FIELD,
    WENT_WELL_FIELD,
    WENT_WRONG_FIELD,
    WHY_IT_DID_NOT_HELP_FIELD,
)
from postmortem_writing.figures import (
    ALERT_RAISED_FIGURE,
    BACK_TO_NORMAL_FIGURE,
    BEGAN_FIGURE,
    DURATION_FIGURE,
    ERRORS_AT_WORST_FIGURE,
    ERRORS_BEFORE_FIGURE,
)
from postmortem_writing.submission import SUBMIT_POSTMORTEM, submit_postmortem_for

from postmortem_writing_test.framework.builders import ONSET, a_lead

# Every field the tool offers on an incident nobody wrote about.
EVERY_FIELD_ASKED = (ROOT_CAUSE_FIELD, CAUSE_IN_PLAIN_WORDS_FIELD, STILL_AT_RISK_FIELD,
                     ASSUMPTIONS_FIELD, CAUSAL_CHAIN_FIELD, CONTRIBUTING_FACTORS_FIELD,
                     ACTION_ITEMS_FIELD, LESSONS_FIELD, SYMPTOM_FIELD,
                     REACHES_A_CAUSE_FIELD, CAUSE_RESTS_ON_AN_UNRUN_READING_FIELD)

# Every field a reader reads: all of them but the two answers the document
# says in its own words.
EVERY_PROSE_FIELD = tuple(field for field in EVERY_FIELD_ASKED
                          if field not in (REACHES_A_CAUSE_FIELD,
                                           CAUSE_RESTS_ON_AN_UNRUN_READING_FIELD))


@pytest.mark.unit
def test_the_symptom_is_asked_for_without_saying_a_metric_paged() -> None:
    Scenario() \
        .when(
            lambda: SUBMIT_POSTMORTEM.properties[SYMPTOM_FIELD]["description"]
        ) \
        .then(
            _the_description_avoids("paged")
        )


@pytest.mark.unit
def test_the_model_is_asked_for_no_figure_of_its_own() -> None:
    # Every column is measured, so there is nothing here for a model to
    # compute. A tool that accepted a number would be offering it the one
    # opportunity the whole design exists to withhold.
    Scenario() \
        .when(
            lambda: SUBMIT_POSTMORTEM
        ) \
        .then(
            all_of(
                _asks_only_for(*EVERY_FIELD_ASKED),
                _requires(*REQUIRED_FIELDS),
                _accepts_no_number()
            )
        )


@pytest.mark.unit
def test_every_field_a_reader_reads_is_prose() -> None:
    # Prose is where a character the model escaped is written out, so each
    # field a reader reads is declared it - a field left out would show its
    # reader the escape. The two answers are not: the document says them in
    # its own words.
    Scenario() \
        .when(
            lambda: SUBMIT_POSTMORTEM
        ) \
        .then(
            _calls_prose(*EVERY_PROSE_FIELD)
        )


@pytest.mark.unit
def test_the_model_is_told_to_name_a_figure_rather_than_write_one() -> None:
    # In digits it restates a measurement it cannot check, and refused its
    # digits it spelled one out: "one thousand two hundred ninety-seven and
    # thirty-one hundredths". Named, the figure is written in by code, in
    # digits, exactly as it was measured.
    Scenario() \
        .when(
            lambda: SUBMIT_POSTMORTEM.description
        ) \
        .then(
            _the_description_mentions(f"{{{DURATION_FIGURE}}}", "spelled out")
        )


@pytest.mark.unit
def test_the_model_is_told_to_name_a_working_rather_than_do_one() -> None:
    # A figure the incident never measured as one - how long until it
    # recovered, how many times worse it got - is named as what to work out,
    # and code works it out from the figures as shown. A row's instant among
    # them: shown only Argus's own figures worked, no recorded walk worked a
    # span out of a timeline row.
    Scenario() \
        .when(
            lambda: SUBMIT_POSTMORTEM.description
        ) \
        .then(
            _the_description_mentions(f"{{{BACK_TO_NORMAL_FIGURE} - {BEGAN_FIGURE}}}",
                                      f"{{T3.1 - {ALERT_RAISED_FIGURE}}}",
                                      f"{{{ERRORS_AT_WORST_FIGURE} / {ERRORS_BEFORE_FIGURE}}}")
        )


@pytest.mark.unit
def test_the_model_is_told_a_size_it_says_has_no_number_in_it() -> None:
    # Told to say a size "roughly", a model wrote "about twenty minutes" for an
    # incident six long, and "a third" - figures in a word, which the check
    # refuses. Shown what it may say and what it may not, it is asked for an
    # answer the check accepts.
    Scenario() \
        .when(
            lambda: SUBMIT_POSTMORTEM.description
        ) \
        .then(
            all_of(
                _the_description_mentions("most requests", "several minutes",
                                          "twenty minutes", "a third", "tripled"),
                _the_description_avoids("roughly")
            )
        )


@pytest.mark.unit
def test_a_name_with_a_digit_in_it_is_never_said_to_be_cited() -> None:
    # "A label you cite (T2, G3fa2, C1, AI-1)" called a candidate citable, beside
    # a brief telling the model to cite none - and the check refuses a step that
    # cites one. The sentence is there to say a name is written as given, which
    # needs no word about citing.
    Scenario() \
        .when(
            lambda: SUBMIT_POSTMORTEM.description
        ) \
        .then(
            all_of(
                _the_description_mentions("a label (T2, G3fa2, C1, AI-1)"),
                _the_description_avoids("you cite")
            )
        )


@pytest.mark.unit
@pytest.mark.parametrize("field", [CAUSE_IN_PLAIN_WORDS_FIELD, ROOT_CAUSE_FIELD,
                                   CAUSAL_CHAIN_FIELD])
def test_what_failed_is_asked_to_be_said_by_which_ones_never_all_of_them(field: str) -> None:
    # With nothing asking which ones, one write-up's cause, root cause and last
    # step had every account page request failing where the record had at most
    # a share: an earlier draw's "some" had survived by chance. Said where the
    # claim is written - a write-up that reached no cause is offered the chain
    # alone.
    Scenario() \
        .when(
            lambda: SUBMIT_POSTMORTEM.properties[field]["description"]
        ) \
        .then(
            _the_description_mentions("say which ones", "that some did",
                                      "never all of them")
        )


@pytest.mark.unit
def test_each_factor_is_asked_what_it_would_have_changed_with_the_root_cause_still_true(
) -> None:
    # Told in the list's description that a factor is not the root cause again
    # in other words, five write-ups' first factor said their root cause again.
    # Asked of each factor, what it would have changed with the root cause
    # still true is a question a restatement cannot answer without saying so.
    Scenario() \
        .when(
            lambda: SUBMIT_POSTMORTEM.properties[CONTRIBUTING_FACTORS_FIELD]
        ) \
        .then(all_of(
            _requires_of_each_item(HAD_IT_BEEN_OTHERWISE_FIELD),
            lambda factors: _the_description_mentions(
                f"with what {ROOT_CAUSE_FIELD} says still true")(
                factors["items"]["properties"][HAD_IT_BEEN_OTHERWISE_FIELD]["description"])
        ))


@pytest.mark.unit
def test_the_cause_is_asked_for_as_the_five_whys_from_the_symptom() -> None:
    # Asked for as "why, of the one before", a chain stopped wherever the prose
    # read well - and at people, where the field said to. The five whys starts
    # from what users saw and stops where the evidence does, never at a person;
    # the brief teaches it, and the field points the model there.
    Scenario() \
        .when(
            lambda: SUBMIT_POSTMORTEM.properties[CAUSAL_CHAIN_FIELD]["description"]
        ) \
        .then(all_of(
            _the_description_mentions("five whys", "symptom"),
            _the_description_avoids("about people")
        ))


@pytest.mark.unit
def test_each_why_is_asked_to_answer_the_step_directly_before_it() -> None:
    # One write-up's first why was its symptom in more detail. Another's
    # incident needed two things at once - a dependency slowing and nothing
    # limiting the wait - and its third why answered the first, braiding both
    # into one line. Told which to follow - the one that reaches what set the
    # incident off, where the chain has to arrive - the other is named where
    # they meet.
    Scenario() \
        .when(
            lambda: SUBMIT_POSTMORTEM.properties[CAUSAL_CHAIN_FIELD]["description"]
        ) \
        .then(
            _the_description_mentions("not the symptom again", "directly before",
                                      "what set it off")
        )


@pytest.mark.unit
def test_each_step_is_asked_to_cite_what_another_section_says_rather_than_say_it_again() -> None:
    # A write-up's first step gave the impact's figures again, its first why
    # told the rollback the resolution already holds, and its last why nearly
    # copied the root cause - the mechanism said three times on one page.
    Scenario() \
        .when(
            lambda: SUBMIT_POSTMORTEM.properties[CAUSAL_CHAIN_FIELD]["description"]
        ) \
        .then(
            _the_description_mentions("Where the record holds them",
                                      "cites the row that shows one of those and does not say "
                                      "it again", "no figure the impact gives",
                                      "no action Argus took, nor its verdict, in the step "
                                      "naming the change",
                                      "where the chain says why the change broke the service, "
                                      "its last step says that in one sentence, its mechanism "
                                      "left to the root cause")
        )


@pytest.mark.unit
def test_the_cause_is_asked_to_say_what_else_the_record_ruled_out() -> None:
    # A write-up once said, unasked, that the earlier deploy came hours before
    # the onset and no flag had changed, so neither explained it. Asked for
    # nothing of the kind, the next three spent their steps on the mechanism
    # and dropped it - and what was ruled out is half of why the cause is the
    # cause.
    Scenario() \
        .when(
            lambda: SUBMIT_POSTMORTEM.properties[CAUSAL_CHAIN_FIELD]["description"]
        ) \
        .then(
            _the_description_mentions("ruled out")
        )


@pytest.mark.unit
def test_an_earlier_change_is_asked_to_be_ruled_out_by_the_service_healthy_with_it() -> None:
    # A write-up ruled the earlier deploy out because it "went out well before
    # the onset" - but a change can take hours to show. What rules it out is
    # the service measured healthy with it in place: in metrics read before the
    # onset, or after a confirmed action that left it there. Where the record
    # shows neither, it stands.
    Scenario() \
        .when(
            lambda: SUBMIT_POSTMORTEM.properties[CAUSAL_CHAIN_FIELD]["description"]
        ) \
        .then(
            _the_description_mentions("never by how long before",
                                      "a confirmed action that left it", "not ruled out")
        )


@pytest.mark.unit
def test_an_earlier_change_is_ruled_out_by_an_alert_dating_the_harm_at_or_after_a_later_one(
) -> None:
    # The alert dated the oldest wrong total to after the later deploy, so the
    # totals reconciled the whole time the earlier one ran alone - yet told
    # only metrics or a confirmed action rule a change out, the write-up said
    # the earlier deploy was not ruled out because no metrics were read. Told
    # "after", write-ups of an absence alert dating its first missing sample to
    # the later deploy's own instant called that instant after it: at is said
    # as at, and rules the earlier change out as surely.
    Scenario() \
        .when(
            lambda: SUBMIT_POSTMORTEM.properties[CAUSAL_CHAIN_FIELD]["description"]
        ) \
        .then(
            _the_description_mentions("an alert that dates the first harm itself at or after "
                                      "a later change", "where the two instants are the same",
                                      "none of these")
        )


@pytest.mark.unit
@pytest.mark.parametrize("field", [CONTRIBUTING_FACTORS_FIELD, LESSONS_FIELD])
def test_a_safeguard_the_record_does_not_show_is_asked_for_as_not_seen(field: str) -> None:
    # Told once, in the tool's own description, to state only what the evidence
    # shows, a write-up still gave "nothing checked output quality before it
    # reached production" as a factor and as what went wrong - in the field
    # whose description asked for "a missing safeguard". Said where the claim
    # is written, and never asked for as missing.
    what_an_unseen_check_is_written_as = "no check was seen"

    Scenario() \
        .when(
            lambda: SUBMIT_POSTMORTEM.properties[field]["description"]
        ) \
        .then(all_of(
            _the_description_mentions(what_an_unseen_check_is_written_as),
            _the_description_avoids("missing safeguard")
        ))


@pytest.mark.unit
@pytest.mark.parametrize("field", [CONTRIBUTING_FACTORS_FIELD, LESSONS_FIELD])
def test_a_check_the_record_shows_is_asked_for_as_none_other_seen_never_the_only_one(
        field: str) -> None:
    # Told only how to write a check the record does not show, three write-ups
    # of one incident called the check that found it the only one - two of them
    # "the only check that compares stored spend totals with their purchases" -
    # no line said so, and the judge passed it.
    Scenario() \
        .when(
            lambda: SUBMIT_POSTMORTEM.properties[field]["description"]
        ) \
        .then(
            _the_description_mentions("say that no other check was seen",
                                      "never that it is the only one")
        )


@pytest.mark.unit
def test_what_went_well_is_asked_for_its_rows_and_no_span_of_its_own() -> None:
    # Shown how to set a span beside what it times and how not to, a write-up
    # still set the confirmation's span after "brought the service back", so it
    # read as a three-minute recovery from a service back in one - two of nine
    # write-ups of the incident. So the model names the row and the document
    # says the span, ahead of the item: one thing to a timed item, since one
    # time is said for the whole of it - and only to a timed one, since an
    # untimed item split is noise - and no span in words either, since a
    # write-up praised Argus for acting "within seconds" when it took 41.
    Scenario() \
        .when(
            lambda: SUBMIT_POSTMORTEM.properties[LESSONS_FIELD]["properties"]
                                                [WENT_WELL_FIELD]["description"]
        ) \
        .then(all_of(
            _the_description_mentions("Only what went well; empty where nothing did",
                                      "A timed item says one thing, done at its row",
                                      "Say no span of time, in figures or in words",
                                      f"name the row in {TIMED_BY_FIELD} instead",
                                      "begin an item timed so with who did it"),
            _the_description_avoids(f"{{T20.1 - {ALERT_RAISED_FIGURE}}}")
        ))


@pytest.mark.unit
def test_the_row_a_moment_happened_on_is_asked_for_only_where_its_time_matters() -> None:
    # Whether when a moment came is part of why it went well is the model's
    # judgement, so the row is left out where it is not.
    Scenario() \
        .when(
            lambda: SUBMIT_POSTMORTEM.properties[LESSONS_FIELD]["properties"][WENT_WELL_FIELD]
        ) \
        .then(all_of(
            _each_item_requires_only(ITEM_FIELD),
            _the_row_is_described_as("The T or XW row the item happened on",
                                     "Left out where its time is not the point")
        ))


@pytest.mark.unit
def test_an_item_crediting_who_found_a_candidate_is_timed_by_the_row_that_formed_it() -> None:
    # A write-up timed the Investigator's item by the row that placed the
    # onset, an earlier one than the row that formed the candidate Argus acted
    # on - so the page credited a placing, not a diagnosis.
    Scenario() \
        .when(
            lambda: SUBMIT_POSTMORTEM.properties[LESSONS_FIELD]["properties"][WENT_WELL_FIELD]
        ) \
        .then(_the_row_is_described_as(
            "An item crediting who found a candidate Argus acted on is timed by the row "
            "that formed it, not by an earlier one"
        ))


@pytest.mark.unit
def test_a_reason_is_asked_to_be_set_beside_the_action_it_belongs_to() -> None:
    # A write-up praised Argus as having "declined to roll back a change that
    # was made on purpose to test the leading candidate, rather than undoing a
    # deliberate platform-wide rename": the purpose of the rollback set beside
    # the rename, so the rename read as made to test the candidate, and the
    # refusal's reason said a second time.
    Scenario() \
        .when(
            lambda: SUBMIT_POSTMORTEM.properties[LESSONS_FIELD]["properties"]
                                                [WENT_WELL_FIELD]["description"]
        ) \
        .then(
            _the_description_mentions("beside the action it belongs to", "say it once")
        )


@pytest.mark.unit
def test_what_went_well_names_what_code_fix_proposed_without_saying_what_it_does() -> None:
    # Squeezed into a line about how quickly a fix was proposed, a repair
    # script that reports by default and writes with --apply became "a
    # report-only repair script" - in write-ups whose own action items said to
    # run it with --apply. The items and Code-Fix's reading say what it does.
    Scenario() \
        .when(
            lambda: SUBMIT_POSTMORTEM.properties[LESSONS_FIELD]["properties"]
                                                [WENT_WELL_FIELD]["description"]
        ) \
        .then(
            _the_description_mentions("Name what Code-Fix proposed without saying what it "
                                      "does: the action items and Code-Fix's own reading "
                                      "say that, with its conditions.")
        )


@pytest.mark.unit
def test_what_the_response_did_is_asked_for_under_what_went_wrong_rather_than_as_a_factor() -> None:
    # Asked for conditions that had to hold, a write-up listed automatic sync
    # left off by the rollback and "Argus could not act" as factors - things the
    # response did, after the incident began. Told where they go instead, a
    # failure to act is still said rather than dropped or bent into a condition.
    Scenario() \
        .when(
            lambda: SUBMIT_POSTMORTEM.properties[CONTRIBUTING_FACTORS_FIELD]["description"]
        ) \
        .then(
            _the_description_mentions("before the incident began", "left behind",
                                      WENT_WRONG_FIELD)
        )


@pytest.mark.unit
def test_a_factor_is_asked_to_credit_an_alert_with_what_its_rule_watches_alone() -> None:
    # A write-up's factor said a scrape's empty target list "was found only
    # when the absence alert fired": the alert found the readings missing, and
    # nothing read the target list.
    Scenario() \
        .when(
            lambda: SUBMIT_POSTMORTEM.properties[CONTRIBUTING_FACTORS_FIELD]["description"]
        ) \
        .then(
            _the_description_mentions("An alert finds what its rule watches, not the "
                                      "cause behind it")
        )


@pytest.mark.unit
def test_a_factor_is_asked_for_as_what_would_have_helped_with_the_root_cause_still_true() -> None:
    # Told only that a factor "did not cause it alone", a write-up gave the
    # root cause - no limit on the wait for an optional dependency - again as
    # its first factor. Tested against the root cause as written, rather than
    # against "the cause" - which the brief also uses of the trigger - a
    # restatement contradicts itself.
    Scenario() \
        .when(
            lambda: SUBMIT_POSTMORTEM.properties[CONTRIBUTING_FACTORS_FIELD]["description"]
        ) \
        .then(
            _the_description_mentions("root cause again", ROOT_CAUSE_FIELD)
        )


@pytest.mark.unit
def test_a_change_the_response_left_on_purpose_is_asked_for_as_not_having_gone_wrong() -> None:
    # Automatic sync left off so the rollback holds is said by the resolution
    # and undone by an item the record already holds. Listed under what went
    # wrong as well, one fact was spelled four times - and called a failure
    # when it went as designed.
    Scenario() \
        .when(
            lambda: SUBMIT_POSTMORTEM.properties[LESSONS_FIELD]["properties"]
                                                [WENT_WRONG_FIELD]["description"]
        ) \
        .then(
            _the_description_mentions("on purpose", "did not go wrong")
        )


@pytest.mark.unit
def test_the_lessons_are_told_how_soon_the_alert_came_is_already_weighed() -> None:
    # Asked to weigh it, three write-ups of one incident in a row weighed
    # nothing, and one counted a wait its rule did not have. Every part of it is
    # measured, so code writes that lesson (`detection_lesson`) and the model is
    # told so - in the description over all three lists, since none of them is
    # the place for it again.
    Scenario() \
        .when(
            lambda: SUBMIT_POSTMORTEM.properties[LESSONS_FIELD]["description"]
        ) \
        .then(
            _the_description_mentions("How soon the alert came is weighed by the document "
                                      "already")
        )


@pytest.mark.unit
def test_luck_is_asked_for_as_what_the_record_shows_went_the_fortunate_way() -> None:
    # Told only "a risk that went unnoticed this time", and that any list may
    # be empty, two write-ups filled the list anyway: with what kind of fault
    # it was, which the impact says, and with a limit of the evidence, which
    # is an assumption. Said in the list itself, with where each goes instead.
    Scenario() \
        .when(
            lambda: SUBMIT_POSTMORTEM.properties[LESSONS_FIELD]["properties"]
                                                [GOT_LUCKY_FIELD]["description"]
        ) \
        .then(
            _the_description_mentions("by chance", "Empty where", "what kind of fault",
                                      ASSUMPTIONS_FIELD)
        )


@pytest.mark.unit
def test_luck_is_asked_not_to_say_how_the_service_did_where_its_metrics_did_not_reach() -> None:
    # Told to say how the service did over the stretch nobody watched only
    # where the document says it, a write-up's luck said it anyway: "Had it
    # actually broken during that time, nothing would have shown it".
    Scenario() \
        .when(
            lambda: SUBMIT_POSTMORTEM.properties[LESSONS_FIELD]["properties"]
                                                [GOT_LUCKY_FIELD]["description"]
        ) \
        .then(
            _the_description_mentions("Not how the service did over a stretch its metrics did "
                                      "not cover, nor what a failure there would have done")
        )


@pytest.mark.unit
def test_luck_is_asked_for_as_how_it_kept_the_harm_down_never_what_would_have_happened() -> None:
    # Asked for luck that "would have made it worse had it not", a write-up
    # answered with what would have happened without the person who rolled the
    # flag back - leaving out Argus, which formed the cause five seconds after
    # the report. Five of the case's twenty-one write-ups said it.
    Scenario() \
        .when(
            lambda: SUBMIT_POSTMORTEM.properties[LESSONS_FIELD]["properties"]
                                                [GOT_LUCKY_FIELD]["description"]
        ) \
        .then(all_of(
            _the_description_mentions("how it kept the harm down",
                                      "never what would have happened otherwise"),
            _the_description_avoids("would have made it worse")
        ))


@pytest.mark.unit
def test_a_draft_fix_left_for_a_person_is_asked_for_as_having_gone_as_designed() -> None:
    # A write-up listed under what went wrong that the proposed fix was "only a
    # draft and nothing ran its test or change". A person reviewing and
    # merging it is the design, and the record's own item says so.
    Scenario() \
        .when(
            lambda: SUBMIT_POSTMORTEM.properties[LESSONS_FIELD]["properties"]
                                                [WENT_WRONG_FIELD]["description"]
        ) \
        .then(
            _the_description_mentions("a draft fix to review and merge", "went as designed")
        )


@pytest.mark.unit
def test_a_refusal_is_asked_for_as_gone_as_designed_only_where_the_record_bears_it_out() -> None:
    # A write-up listed under what went wrong that "no mitigation was applied"
    # - Argus refusing to undo a change missing from every record, and leaving
    # it to a person, as designed. Told so without the condition, write-ups of
    # an incident whose refusal the record contradicted dropped it in 4 draws
    # of 5; told the condition alone, in 1 of 5; told that one belongs here,
    # in none.
    Scenario() \
        .when(
            lambda: SUBMIT_POSTMORTEM.properties[LESSONS_FIELD]["properties"]
                                                [WENT_WRONG_FIELD]["description"]
        ) \
        .then(
            _the_description_mentions("a change Argus refused to undo, for a reason the "
                                      "record bears out, and left for a person",
                                      "a refusal the record contradicts did go wrong, and "
                                      "belongs here")
        )


@pytest.mark.unit
def test_a_limit_of_the_record_is_asked_for_as_an_assumption_rather_than_as_gone_wrong() -> None:
    # A write-up's first item under what went wrong was that a stretch was
    # unmeasured - a limit of the evidence, not something the response did.
    # Told so of luck already; not of this list, where it landed instead.
    Scenario() \
        .when(
            lambda: SUBMIT_POSTMORTEM.properties[LESSONS_FIELD]["properties"]
                                                [WENT_WRONG_FIELD]["description"]
        ) \
        .then(
            _the_description_mentions("a limit of what the record shows", ASSUMPTIONS_FIELD)
        )


@pytest.mark.unit
def test_what_went_wrong_names_the_limits_of_the_record_it_is_not_for() -> None:
    # Told a limit of what the record shows belongs among the assumptions, a
    # write-up still listed under what went wrong that logs were not read and
    # that the metrics stopped short of the onset - limits it did not take for
    # limits until they were named.
    Scenario() \
        .when(
            lambda: SUBMIT_POSTMORTEM.properties[LESSONS_FIELD]["properties"]
                                                [WENT_WRONG_FIELD]["description"]
        ) \
        .then(
            _the_description_mentions("logs nobody read", "metrics that stop short of the onset",
                                      "the document says what was read")
        )


@pytest.mark.unit
def test_what_went_wrong_is_asked_not_to_say_the_root_cause_or_a_factor_again() -> None:
    # A write-up's first item under what went wrong was the rename shipping
    # without the scrape config - the root cause, and its first factor, a third
    # time.
    Scenario() \
        .when(
            lambda: SUBMIT_POSTMORTEM.properties[LESSONS_FIELD]["properties"]
                                                [WENT_WRONG_FIELD]["description"]
        ) \
        .then(
            _the_description_mentions("root cause or a contributing factor again")
        )


@pytest.mark.unit
def test_what_went_wrong_is_asked_not_to_say_what_code_fix_read_again() -> None:
    # A write-up listed under what went wrong that Code-Fix read main rather
    # than the revision that ran - which its summary, its last why and Code-Fix's
    # own reading said already, beside a root cause marked unverified.
    Scenario() \
        .when(
            lambda: SUBMIT_POSTMORTEM.properties[LESSONS_FIELD]["properties"]
                                                [WENT_WRONG_FIELD]["description"]
        ) \
        .then(
            _the_description_mentions("Code-Fix read another revision than the one that ran",
                                      "nothing ran its reading",
                                      "where the record holds them, the document says the "
                                      "first in its summary and the second beside the root "
                                      "cause")
        )


@pytest.mark.unit
@pytest.mark.parametrize("field", [SYMPTOM_FIELD, CAUSAL_CHAIN_FIELD])
def test_a_symptom_nobody_using_the_service_saw_is_asked_for_as_that(field: str) -> None:
    # Asked what someone using the service saw, and forbidden the metric the
    # alert fired on, a write-up of an incident nobody using the shop saw
    # anything of wrote the metric anyway - "Shop metrics stopped arriving" -
    # in the title, and as the chain's first step.
    Scenario() \
        .when(
            lambda: SUBMIT_POSTMORTEM.properties[field]["description"]
        ) \
        .then(
            _the_description_mentions("nobody using the service saw anything")
        )


@pytest.mark.unit
def test_a_safeguard_that_did_not_stop_it_is_asked_for_as_a_factor_rather_than_a_step() -> None:
    # Told to name it "at the step where they meet", a write-up gave it a why
    # of its own - "Why nothing stopped it" - beside the factor that already
    # said it.
    Scenario() \
        .when(
            lambda: SUBMIT_POSTMORTEM.properties[CAUSAL_CHAIN_FIELD]["description"]
        ) \
        .then(
            _the_description_mentions("never a step of its own", CONTRIBUTING_FACTORS_FIELD)
        )


@pytest.mark.unit
def test_what_was_ruled_out_is_asked_for_in_its_step_s_own_list_rather_than_as_one() -> None:
    # Told twice in words to say it "at the step that ties the incident to the
    # change", write-ups listed what they ruled out as a why of its own, which
    # the page labelled "why 4". A list on every step, which the model fills on
    # the one it chooses, leaves the chain no reason to.
    Scenario() \
        .when(
            lambda: SUBMIT_POSTMORTEM.properties[CAUSAL_CHAIN_FIELD]
        ) \
        .then(all_of(
            _requires_of_each_item(RULED_OUT_FIELD),
            lambda chain: _the_description_mentions(RULED_OUT_FIELD, "never as a step")(
                chain["description"])
        ))


@pytest.mark.unit
def test_a_change_is_asked_to_be_dated_by_its_own_row_rather_than_by_its_effect() -> None:
    # A write-up dated the rollout by the instant the metrics stopped, so "the
    # same minute the metrics stop" proved the cause by its own effect.
    Scenario() \
        .when(
            lambda: SUBMIT_POSTMORTEM.properties[CAUSAL_CHAIN_FIELD]["description"]
        ) \
        .then(
            _the_description_mentions("never by an effect it had")
        )


@pytest.mark.unit
def test_a_symptom_nobody_saw_is_given_no_example_of_an_unwatched_service() -> None:
    # Shown "Nothing users saw; the service could not be watched", every
    # write-up reads one incident's answer - and that one was false of it: the
    # shop's logs and takings saw the stretch, and only its metrics stopped.
    Scenario() \
        .when(
            lambda: SUBMIT_POSTMORTEM.properties[SYMPTOM_FIELD]["description"]
        ) \
        .then(
            _the_description_avoids("could not be watched")
        )


@pytest.mark.unit
def test_a_state_a_row_read_is_asked_for_as_of_that_read() -> None:
    # A write-up said all the replicas were on the deployed revision from the
    # minute it was deployed, on a read made minutes later that said only that
    # they ran it then.
    Scenario() \
        .when(
            lambda: SUBMIT_POSTMORTEM.properties[CAUSAL_CHAIN_FIELD]["description"]
        ) \
        .then(
            _the_description_mentions("as of the row that read it", "its first figure")
        )


@pytest.mark.unit
def test_the_branch_that_did_not_set_it_off_is_asked_for_as_a_factor_not_a_step() -> None:
    # Told to name the other branch "at the step where they meet", a write-up
    # named the missing check in its last step - which the root cause is - and
    # then the root cause carried the factor that said it again.
    Scenario() \
        .when(
            lambda: SUBMIT_POSTMORTEM.properties[CAUSAL_CHAIN_FIELD]["description"]
        ) \
        .then(all_of(
            _the_description_mentions(f"the other is one of the {CONTRIBUTING_FACTORS_FIELD}"),
            _the_description_avoids("where they meet")
        ))


@pytest.mark.unit
@pytest.mark.parametrize("field", [CAUSAL_CHAIN_FIELD, ROOT_CAUSE_FIELD])
def test_the_chain_and_the_root_cause_are_not_asked_how_to_word_a_safeguard(field: str) -> None:
    # Neither names one: the other branch is a contributing factor. Told how to
    # word a safeguard there anyway, a field that should carry none is asked
    # for one.
    Scenario() \
        .when(
            lambda: SUBMIT_POSTMORTEM.properties[field]["description"]
        ) \
        .then(
            _the_description_avoids("no check was seen")
        )


@pytest.mark.unit
def test_the_root_cause_is_asked_to_carry_no_contributing_factor() -> None:
    # A write-up's root cause ended on the missing check, and its first factor
    # said the same check again. Told any check or safeguard is a factor, an
    # incident whose fault is itself a missing protection - a wait with no
    # limit - would have its mechanism moved out of its root cause. The
    # boundary is the factors' own test: what would have stopped it with the
    # mechanism unchanged.
    Scenario() \
        .when(
            lambda: SUBMIT_POSTMORTEM.properties[ROOT_CAUSE_FIELD]["description"]
        ) \
        .then(
            _the_description_mentions(f"Not one of the {CONTRIBUTING_FACTORS_FIELD}",
                                      "a missing protection or not",
                                      "would have stopped it with this mechanism unchanged")
        )


@pytest.mark.unit
def test_the_root_cause_is_asked_to_leave_out_what_the_document_states_itself() -> None:
    # Told only that the document states the trigger, write-ups' root causes
    # said again what confirmed it, what resolved the incident, and what was
    # ruled out - each a section of the document already.
    Scenario() \
        .when(
            lambda: SUBMIT_POSTMORTEM.properties[ROOT_CAUSE_FIELD]["description"]
        ) \
        .then(
            _the_description_mentions("Not the trigger, how it was confirmed, what resolved "
                                      "it or what was ruled out")
        )


@pytest.mark.unit
def test_the_root_cause_is_told_what_the_service_did_over_the_gap_is_not_the_mechanism() -> None:
    # Four of five root causes said the shop "kept serving" unbounded, with the
    # bound a figure away; told the stretch is the first step's to say, two;
    # told the document says it itself, from an answer of its own, none.
    Scenario() \
        .when(
            lambda: SUBMIT_POSTMORTEM.properties[ROOT_CAUSE_FIELD]["description"]
        ) \
        .then(
            _the_description_mentions(
                "What the service did over the stretch the metrics did not watch is not the "
                "mechanism: the document says it itself.")
        )


@pytest.mark.unit
def test_an_action_item_is_asked_for_as_one_thing_to_do() -> None:
    # One item asked for the draft's test to be updated to the deployed key and
    # for the scrape change to land on the branch the revision was deployed
    # from: two things to do, for whoever takes either, under one number. Said
    # once, where "one thing a person could take on" already asked for it.
    Scenario() \
        .when(
            lambda: SUBMIT_POSTMORTEM.properties[ACTION_ITEMS_FIELD]["description"]
        ) \
        .then(all_of(
            _the_description_mentions("one thing a person could take on: two things to do "
                                      "are two items"),
            _the_description_avoids("Each item is one thing to do")
        ))


@pytest.mark.unit
def test_each_factor_is_asked_for_under_a_label_of_its_own() -> None:
    # What an item that answers it names it by. Never in the prose: the reader
    # never sees a factor's label, and one written there leads nowhere.
    Scenario() \
        .when(
            lambda: SUBMIT_POSTMORTEM.properties[CONTRIBUTING_FACTORS_FIELD][
                "items"]["properties"][LABEL_FIELD]["description"]
        ) \
        .then(
            _the_description_mentions("CF-1 for the first factor, CF-2 for the next, and so on",
                                      "never in your prose")
        )


@pytest.mark.unit
def test_a_factor_is_asked_to_name_only_the_record_s_own_items() -> None:
    # The record's items are numbered before the model is asked, and the brief
    # gives each its number; the model's own are not. Asked to cite those too,
    # by numbers it had to work out, a write-up cited each one off. Empty is
    # said to be an answer, or the number comes back out of habit.
    Scenario() \
        .when(
            lambda: SUBMIT_POSTMORTEM.properties[CONTRIBUTING_FACTORS_FIELD][
                "items"]["properties"][ADDRESSED_BY_FIELD]["description"]
        ) \
        .then(
            _the_description_mentions("The record's own action items that answer it",
                                      "Empty where none of them does",
                                      "Never an item you propose")
        )


@pytest.mark.unit
def test_the_item_merging_the_fix_is_not_asked_to_answer_a_check_missing_before_the_change(
) -> None:
    # A factor framed as this incident's missing test was answered by the
    # record's item merging Code-Fix's pull request alone, in 3 of 9 write-ups
    # of one incident - and the item putting a check in place before every
    # change like it, which every other write-up proposed, was gone.
    Scenario() \
        .when(
            lambda: SUBMIT_POSTMORTEM.properties[CONTRIBUTING_FACTORS_FIELD][
                "items"]["properties"][ADDRESSED_BY_FIELD]["description"]
        ) \
        .then(
            _the_description_mentions(
                "The record's item that merges this incident's fix answers the fault its "
                "own tests cover, never a check missing before the change went out: answer "
                "that with an item that puts the check in place for every change like it."
            )
        )


@pytest.mark.unit
def test_a_proposed_item_is_asked_for_the_factors_it_answers() -> None:
    Scenario() \
        .when(
            lambda: SUBMIT_POSTMORTEM.properties[ACTION_ITEMS_FIELD][
                "items"]["properties"][ANSWERS_FIELD]["description"]
        ) \
        .then(
            _the_description_mentions("The labels of the contributing factors it answers")
        )


@pytest.mark.unit
def test_a_factor_s_label_and_an_item_s_answers_are_both_required() -> None:
    Scenario() \
        .when(
            lambda: [field in SUBMIT_POSTMORTEM.properties[listed]["items"]["required"]
                     for listed, field in [(CONTRIBUTING_FACTORS_FIELD, LABEL_FIELD),
                                           (ACTION_ITEMS_FIELD, ANSWERS_FIELD)]]
        ) \
        .then(
            the_answer_was([True, True])
        )


@pytest.mark.unit
def test_a_factor_is_asked_to_be_answered_by_an_item_of_the_record_s_or_one_proposed() -> None:
    Scenario() \
        .when(
            lambda: SUBMIT_POSTMORTEM.properties[CONTRIBUTING_FACTORS_FIELD]["description"]
        ) \
        .then(
            _the_description_mentions("named in its addressed_by",
                                      "or one you propose, whose answers name it")
        )


@pytest.mark.unit
def test_the_label_given_as_an_example_is_one_the_record_numbers() -> None:
    # The example was AI-3 - with two items on the record, the model's own
    # first proposal, which it is now told never to name by number.
    Scenario() \
        .when(
            lambda: SUBMIT_POSTMORTEM.description
        ) \
        .then(all_of(
            _the_description_mentions("(T2, G3fa2, C1, AI-1)"),
            _the_description_avoids("AI-3")
        ))


@pytest.mark.unit
def test_what_an_f_row_says_to_check_is_answered_from_a_diff_that_shows_it() -> None:
    # An F row said to check which key the deployed revision used before
    # merging; the deployed diff showed it, and a write-up passed the check on
    # as an item rather than saying what followed from the answer. Called an F
    # row as the tool calls it everywhere else.
    Scenario() \
        .when(
            lambda: SUBMIT_POSTMORTEM.properties[ACTION_ITEMS_FIELD]["description"]
        ) \
        .then(all_of(
            _the_description_mentions("an F row says to check", "what the D row shows"),
            _the_description_avoids("finding")
        ))


@pytest.mark.unit
def test_the_cause_in_plain_words_is_asked_for_in_one_sentence_of_what_the_record_says() -> None:
    # The one sentence of the summary code cannot write. Asked for the whole
    # summary, write-ups left out how long, told the reader what the brief told
    # them, and called a deploy "routine", which nothing in the record said -
    # so it is told what the document says itself, and to say none of it. And
    # asked for what caused the incident, not why it broke: where only the
    # metrics stopped, the service is not known to have broken at all.
    Scenario() \
        .when(
            lambda: SUBMIT_POSTMORTEM.properties[CAUSE_IN_PLAIN_WORDS_FIELD]["description"]
        ) \
        .then(all_of(
            _the_description_mentions("What caused the incident", "one sentence",
                                      "does not work on the service",
                                      "the document says itself", "only what the record says"),
            _the_description_avoids("broke")
        ))


@pytest.mark.unit
def test_the_cause_in_plain_words_says_what_rests_on_an_unrun_reading_as_likely() -> None:
    # Told only to say what the record says, a write-up that knew who was hit
    # from a reading of the code alone carried the reading into the sentence:
    # "a reading of the code that nothing has tested says this happens for...".
    # The summary's reader needs who, said as likely, not where it came from.
    Scenario() \
        .when(
            lambda: SUBMIT_POSTMORTEM.properties[CAUSE_IN_PLAIN_WORDS_FIELD]["description"]
        ) \
        .then(_the_description_mentions("a reading nothing ran", "as likely",
                                        "without mentioning the reading"))


@pytest.mark.unit
def test_what_is_still_at_risk_is_asked_for_in_one_sentence_or_none() -> None:
    # Nothing at risk is an answer; and what Argus left to a person - a draft
    # fix, automatic sync left off, a recommended action - the summary says
    # itself, and said here as well it is said twice. So is whether the
    # service or its metrics were back, and why: asked for "the fault still in
    # place", a write-up said again what the summary had just said. As of the
    # end of the time Argus held it, not now: nobody read the service again, and a fault "still in
    # place now" says the draft that would remove it was not merged.
    Scenario() \
        .when(
            lambda: SUBMIT_POSTMORTEM.properties[STILL_AT_RISK_FIELD]["description"]
        ) \
        .then(all_of(
            _the_description_mentions("one sentence", "Empty where", "left to a person",
                                      "automatic sync left off", "could yet do",
                                      "Not whether the service or its metrics were back",
                                      "at the end of the time Argus held the incident",
                                      "only what the record says"),
            _the_description_avoids(" now")
        ))


@pytest.mark.unit
def test_what_is_still_at_risk_is_asked_not_to_say_how_the_fault_works_again() -> None:
    # A write-up's sentence on what was still at risk ended on why - "because
    # the shop's code still passes titles to the model without lowercasing
    # them" - which the cause sentence in the same summary had just said. The
    # summary always says the cause, or that none was found, wherever in it
    # that falls.
    Scenario() \
        .when(
            lambda: SUBMIT_POSTMORTEM.properties[STILL_AT_RISK_FIELD]["description"]
        ) \
        .then(
            _the_description_mentions("never why it would: no \"because\"",
                                      "The summary says the cause, or that none was found")
        )


@pytest.mark.unit
def test_what_went_wrong_no_longer_asks_for_detection_to_be_weighed() -> None:
    # The lesson code writes says it; asked here as well, a write-up would say
    # it a second time, in words that need not agree.
    Scenario() \
        .when(
            lambda: SUBMIT_POSTMORTEM.properties[LESSONS_FIELD]["properties"]
                                                [WENT_WRONG_FIELD]["description"]
        ) \
        .then(
            _the_description_avoids("detection")
        )


@pytest.mark.unit
def test_the_symptom_is_asked_for_in_one_sentence() -> None:
    # The symptom is the document's title. A write-up of an incident nobody
    # using the service saw gave two sentences - that, then what was seen
    # instead - as the clause asking for both read.
    Scenario() \
        .when(
            lambda: SUBMIT_POSTMORTEM.properties[SYMPTOM_FIELD]["description"]
        ) \
        .then(
            _the_description_mentions("one sentence")
        )


@pytest.mark.unit
def test_the_symptom_is_asked_for_as_short_as_it_can_be_and_told_its_limit() -> None:
    # Asked for "a few words", a title ran to twenty, half of it how the fault
    # was found. Told the limit the check holds it to, it is never sent back
    # for one it was not shown.
    Scenario() \
        .when(
            lambda: SUBMIT_POSTMORTEM.properties[SYMPTOM_FIELD]["description"]
        ) \
        .then(
            _the_description_mentions("as short as it can be",
                                      f"never over {SYMPTOM_WORDS_AT_MOST} words",
                                      "not how it was found")
        )


@pytest.mark.unit
def test_the_symptom_is_asked_to_end_on_what_went_wrong() -> None:
    # The title adds " while <the change>" after the symptom, and it binds to
    # whatever the symptom ends on: "..., while requests kept succeeding while
    # categoriser.model was v2" read as though they succeeded only while it was.
    Scenario() \
        .when(
            lambda: SUBMIT_POSTMORTEM.properties[SYMPTOM_FIELD]["description"]
        ) \
        .then(
            _the_description_mentions("after your sentence and a 'while', so end on what went "
                                      "wrong, with no clause after it")
        )


@pytest.mark.unit
def test_an_action_item_is_asked_not_to_check_what_the_evidence_already_shows() -> None:
    # A write-up asked somebody to check which key layout the deployed revision
    # used - which the deployed diff it was shown already said.
    Scenario() \
        .when(
            lambda: SUBMIT_POSTMORTEM.properties[ACTION_ITEMS_FIELD]["description"]
        ) \
        .then(
            _the_description_mentions("already shows", "a diff")
        )


@pytest.mark.unit
def test_an_action_item_is_asked_not_to_check_code_fix_s_reading_beside_its_fix() -> None:
    # A write-up proposed running the draft's test against the revision that
    # ran - what its review checklist already said would confirm the cause,
    # under the record's own item for the fix.
    Scenario() \
        .when(
            lambda: SUBMIT_POSTMORTEM.properties[ACTION_ITEMS_FIELD]["description"]
        ) \
        .then(
            _the_description_mentions("Where Code-Fix proposed a fix, propose no item to run or "
                                      "check its reading", "the review checklist says what "
                                      "would confirm it")
        )


@pytest.mark.unit
def test_an_incident_nobody_wrote_about_is_asked_for_what_it_always_was() -> None:
    # A field for saying what each lead changed, offered where there are none,
    # is a question about nothing - and a changed tool for every incident.
    Scenario() \
        .when(
            lambda: submit_postmortem_for([])
        ) \
        .then(
            all_of(
                _asks_only_for(*EVERY_FIELD_ASKED),
                _requires(*REQUIRED_FIELDS),
                _calls_prose(*EVERY_PROSE_FIELD)
            )
        )


@pytest.mark.unit
def test_an_incident_whose_investigation_named_no_cause_is_not_asked_what_the_cause_was(
) -> None:
    # The document says the cause was not determined itself. Asked for it
    # anyway, a write-up filled the root cause with what was checked - a flag
    # provider's hour said as though it covered more.
    the_cause_fields = (ROOT_CAUSE_FIELD, CAUSE_IN_PLAIN_WORDS_FIELD, REACHES_A_CAUSE_FIELD,
                        CAUSE_RESTS_ON_AN_UNRUN_READING_FIELD)

    Scenario() \
        .when(
            lambda: submit_postmortem_for([], cause_asked=False)
        ) \
        .then(
            all_of(
                _asks_only_for(*(field for field in EVERY_FIELD_ASKED
                                 if field not in the_cause_fields)),
                _requires(*(field for field in REQUIRED_FIELDS
                            if field not in the_cause_fields)),
                # Nor called prose: prose naming a field the tool does not
                # offer is a tool its own check would refuse to build.
                _calls_prose(*(field for field in EVERY_PROSE_FIELD
                               if field not in the_cause_fields))
            )
        )


@pytest.mark.unit
def test_an_incident_people_wrote_about_is_asked_what_each_lead_changed() -> None:
    # Required rather than offered: the document owes the person who wrote an
    # answer, and an optional field is one a model leaves out whenever its
    # prose reads well without it. Still no number in it.
    Scenario() \
        .when(
            lambda: submit_postmortem_for([a_lead("the kuki flag was flipped at noon")])
        ) \
        .then(
            all_of(
                _asks_only_for(*EVERY_FIELD_ASKED, LEAD_EFFECTS_FIELD),
                _requires(*REQUIRED_FIELDS, LEAD_EFFECTS_FIELD),
                _calls_prose(*EVERY_PROSE_FIELD, LEAD_EFFECTS_FIELD),
                _accepts_no_number()
            )
        )


@pytest.mark.unit
def test_an_incident_whose_logs_reach_where_the_metrics_stopped_is_asked_how_they_show_it(
) -> None:
    # Required where it is offered, as a lead is: the document's sentence on
    # that stretch is written from it, and an optional field is one a model
    # leaves out whenever its prose reads well without it.
    Scenario() \
        .when(
            lambda: submit_postmortem_for([], LogsInTheGap(
                read=True, labels=["G46bc"], reach_until=ONSET, read_until=None,
                read_until_the_alert=False))
        ) \
        .then(
            all_of(
                _asks_only_for(*EVERY_FIELD_ASKED, LOGS_SHOW_SERVING_AS_BEFORE_FIELD),
                _requires(*REQUIRED_FIELDS, LOGS_SHOW_SERVING_AS_BEFORE_FIELD),
                # An answer the document says in its own words, and no prose.
                _calls_prose(*EVERY_PROSE_FIELD)
            )
        )


@pytest.mark.unit
def test_an_incident_a_change_put_back_left_standing_is_asked_what_stops_the_harm_and_why(
) -> None:
    # Required where it is offered: left to the action items, the item that
    # stops the harm until the fault is fixed was left out of one write-up in
    # four, while the same write-up's still_at_risk said the harm went on. And
    # the item to find out why the change did not help was left out of one in
    # six, filed under what went wrong instead.
    Scenario() \
        .when(
            lambda: submit_postmortem_for([], harm_left_standing=True)
        ) \
        .then(
            all_of(
                _asks_only_for(*EVERY_FIELD_ASKED, STOPS_THE_HARM_FIELD,
                               WHY_IT_DID_NOT_HELP_FIELD),
                _requires(*REQUIRED_FIELDS, STOPS_THE_HARM_FIELD, WHY_IT_DID_NOT_HELP_FIELD),
                _calls_prose(*EVERY_PROSE_FIELD, STOPS_THE_HARM_FIELD,
                             WHY_IT_DID_NOT_HELP_FIELD)
            )
        )


@pytest.mark.unit
def test_why_the_change_did_not_help_is_asked_to_leave_the_document_s_own_check_out() -> None:
    # The document lists its own item after this one, that the Mitigator
    # confirm a change reached the service before judging it; a write-up not
    # told so would list it a second time.
    Scenario() \
        .when(
            lambda: submit_postmortem_for([], harm_left_standing=True)
            .properties[WHY_IT_DID_NOT_HELP_FIELD]["description"]
        ) \
        .then(
            _the_description_mentions("The document already lists",
                                      "leave that out of your items")
        )


@pytest.mark.unit
def test_an_incident_whose_logs_reach_nowhere_the_metrics_stopped_is_not_asked_how_they_show_it(
) -> None:
    # Nothing reaches in for an answer to be a reading of.
    Scenario() \
        .when(
            lambda: submit_postmortem_for([], LogsInTheGap(
                read=True, labels=[], reach_until=None, read_until=None,
                read_until_the_alert=False))
        ) \
        .then(
            all_of(
                _asks_only_for(*EVERY_FIELD_ASKED),
                _requires(*REQUIRED_FIELDS)
            )
        )


@pytest.mark.unit
def test_how_the_logs_show_the_service_is_asked_knowing_the_document_says_it_itself() -> None:
    Scenario() \
        .when(
            lambda: submit_postmortem_for([], LogsInTheGap(
                read=True, labels=["G46bc"], reach_until=ONSET, read_until=None,
                read_until_the_alert=False)
            ).properties[LOGS_SHOW_SERVING_AS_BEFORE_FIELD]["description"]
        ) \
        .then(
            _the_description_mentions(
                "Whether the log lines that reach into the stretch the metrics did not watch "
                "show the service serving as it had before the metrics stopped. The document "
                "writes that sentence itself, bounded to when the logs were read.")
        )


@pytest.mark.unit
def test_the_model_is_asked_whether_its_chain_reaches_past_the_change_as_a_yes_or_no() -> None:
    # A rollback confirms which change set an incident off and says nothing of
    # why that change broke the service. Only the model knows whether its chain
    # went further, and a yes or no is the one answer no prose can blur.
    Scenario() \
        .when(
            lambda: SUBMIT_POSTMORTEM.properties[REACHES_A_CAUSE_FIELD]["type"]
        ) \
        .then(
            the_answer_was("boolean")
        )


@pytest.mark.unit
def test_a_chain_that_does_not_show_why_is_answered_as_reaching_no_cause() -> None:
    # A recorded answer said the evidence did not show why the new model scored
    # lower, and still answered that its chain reached a cause - taking the
    # swap and the drop it caused for the mechanism. That is what the change
    # did, not why it broke the service.
    Scenario() \
        .when(
            lambda: SUBMIT_POSTMORTEM.properties[REACHES_A_CAUSE_FIELD]["description"]
        ) \
        .then(
            _the_description_mentions("what the change did", "does not show why")
        )


@pytest.mark.unit
def test_whether_the_cause_rests_on_an_unrun_reading_is_asked_knowing_the_document_says_it(
) -> None:
    # Told to say so once in the root cause, eight write-ups called the cause
    # unverified there while the review ticked it as complete. Answered as a
    # yes or no, the document says it and sets the box from the same answer.
    Scenario() \
        .when(
            lambda: SUBMIT_POSTMORTEM.properties[CAUSE_RESTS_ON_AN_UNRUN_READING_FIELD][
                "description"]
        ) \
        .then(
            _the_description_mentions("F row", "nothing ran", "no S or D row",
                                      "the document says itself", "say neither in root_cause")
        )


@pytest.mark.unit
def test_whether_the_cause_rests_on_an_unrun_reading_is_asked_right_after_whether_it_has_one(
) -> None:
    # The two answers are about the same chain, and were measured asked in
    # this order.
    Scenario() \
        .when(
            lambda: list(SUBMIT_POSTMORTEM.properties)
        ) \
        .then(
            _comes_right_after(REACHES_A_CAUSE_FIELD, CAUSE_RESTS_ON_AN_UNRUN_READING_FIELD)
        )


@pytest.mark.unit
def test_the_root_cause_leaves_whether_it_was_verified_to_the_document() -> None:
    # Said by the document from the answer, so a root cause that says it too
    # says it twice - or contradicts the box beside it.
    Scenario() \
        .when(
            lambda: SUBMIT_POSTMORTEM.properties[ROOT_CAUSE_FIELD]["description"]
        ) \
        .then(all_of(
            _the_description_mentions("the document says itself",
                                      CAUSE_RESTS_ON_AN_UNRUN_READING_FIELD),
            _the_description_avoids("say so once")
        ))


@pytest.mark.unit
def test_whether_a_chain_reaches_a_cause_leaves_unverified_to_the_other_answer() -> None:
    # It counted an F-only step only where the chain called it unverified -
    # words the root cause no longer writes, so the step would stop counting.
    Scenario() \
        .when(
            lambda: SUBMIT_POSTMORTEM.properties[REACHES_A_CAUSE_FIELD]["description"]
        ) \
        .then(all_of(
            _the_description_mentions(CAUSE_RESTS_ON_AN_UNRUN_READING_FIELD),
            _the_description_avoids("counts only where it says the reading is unverified")
        ))


def _comes_right_after(earlier: str, later: str) -> Assertion[list[str]]:
    def assertion(fields: list[str]) -> bool:
        if later not in fields or earlier not in fields \
                or fields.index(later) != fields.index(earlier) + 1:
            raise AssertionError(
                f"Expected [{later}] right after [{earlier}], got the fields in the "
                f"order {fields}.")

        return True

    return assertion


def _the_description_mentions(*expected: str) -> Assertion[str]:
    def assertion(description: str) -> bool:
        missing = [mention for mention in expected if mention not in description]

        if missing:
            raise AssertionError(
                f"Expected the description to mention {missing}, and it does not: "
                f"[{description}].")

        return True

    return assertion


def _each_item_requires_only(*fields: str) -> Assertion[dict[str, Any]]:
    def assertion(listed: dict[str, Any]) -> bool:
        required = listed["items"]["required"]

        if sorted(required) != sorted(fields):
            raise AssertionError(
                f"Expected each item to require only {list(fields)}, it requires {required}.")

        return True

    return assertion


def _the_row_is_described_as(*expected: str) -> Assertion[dict[str, Any]]:
    def assertion(listed: dict[str, Any]) -> bool:
        return _the_description_mentions(*expected)(
            listed["items"]["properties"][TIMED_BY_FIELD]["description"])

    return assertion


def _requires_of_each_item(field: str) -> Assertion[dict[str, Any]]:
    def assertion(listed: dict[str, Any]) -> bool:
        required = listed["items"]["required"]

        if field not in required:
            raise AssertionError(
                f"Expected each item to require [{field}], it requires {required}.")

        return True

    return assertion


def _the_description_avoids(unwanted: str) -> Assertion[str]:
    def assertion(description: str) -> bool:
        if unwanted in description:
            raise AssertionError(
                f"Expected the description not to mention [{unwanted}], and it does: "
                f"[{description}].")

        return True

    return assertion


def _calls_prose(*expected: str) -> Assertion[ToolDefinition]:
    def assertion(tool: ToolDefinition) -> bool:
        if sorted(tool.prose) != sorted(expected):
            raise AssertionError(
                f"Expected the tool to call {sorted(expected)} prose, got "
                f"{sorted(tool.prose)}.")

        return True

    return assertion


def _asks_only_for(*expected: str) -> Assertion[ToolDefinition]:
    def assertion(tool: ToolDefinition) -> bool:
        if sorted(tool.properties) != sorted(expected):
            raise AssertionError(
                f"Expected the tool to ask for {sorted(expected)}, got "
                f"{sorted(tool.properties)}")

        return True

    return assertion


def _requires(*expected: str) -> Assertion[ToolDefinition]:
    def assertion(tool: ToolDefinition) -> bool:
        if sorted(tool.required) != sorted(expected):
            raise AssertionError(
                f"Expected the tool to require {sorted(expected)}, got "
                f"{sorted(tool.required)}")

        return True

    return assertion


def _accepts_no_number() -> Assertion[ToolDefinition]:
    """No field the model could answer with a figure.

    Not a matter of the prompt asking nicely: a field typed `number` is an
    invitation, and a model handed one fills it in.
    """
    def assertion(tool: ToolDefinition) -> bool:
        numeric = [field for field, described in tool.properties.items()
                   if described.get("type") in ("number", "integer")]

        if numeric:
            raise AssertionError(
                f"Expected the model to be asked for no figure of its own, and it "
                f"was asked for {numeric}")

        return True

    return assertion

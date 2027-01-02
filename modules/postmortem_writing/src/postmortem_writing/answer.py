"""The one shape the model's answer may take, and its fields' names.

Beneath the prompt and everything that rewrites the answer: the prompt offers
these fields, the conversation reads the call into this shape, and the figures,
the revisions and the checks each take it as it stands. Kept in the prompt, it
made the figures and the revisions - which the prompt reads - import the prompt
back.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Iterable, Iterator
from typing import Any, Final

from postmortem_contract import ActionItemType, Lessons
from pydantic import BaseModel, field_validator, model_validator

from postmortem_writing.labels import is_a_code_reading

logger = logging.getLogger(__name__)

# The tool's name and its fields, named once. Both ends of the exchange read
# them - the definition offered to the model, and the reader taking the call
# apart - and a spelling that differed between the two would leave a field
# quietly always missing.
SUBMIT_TOOL_NAME: Final = "submit_postmortem"
ROOT_CAUSE_FIELD: Final = "root_cause"
# The two sentences of the executive summary only the model can write - the
# cause for a reader outside the service, and what is still at risk. Code
# writes the rest of it from the record (`summary`).
CAUSE_IN_PLAIN_WORDS_FIELD: Final = "cause_in_plain_words"
STILL_AT_RISK_FIELD: Final = "still_at_risk"
# What a reader saw go wrong, as the document's title says it.
SYMPTOM_FIELD: Final = "symptom"
# The longest a title may run, in words as a reader counts them. Told to the
# model as well as held by the check: a limit it is never shown is a turn spent
# sending back an answer it had no way to know was too long.
SYMPTOM_WORDS_AT_MOST: Final = 16
ASSUMPTIONS_FIELD: Final = "assumptions"
# What each lead changed: one entry per lead, naming it by its label.
LEAD_EFFECTS_FIELD: Final = "lead_effects"
LEAD_FIELD: Final = "lead"
EFFECT_FIELD: Final = "effect"
# The cause as steps, each citing evidence by label (`T3`, `G3fa2`).
CAUSAL_CHAIN_FIELD: Final = "causal_chain"
STEP_FIELD: Final = "step"
CITES_FIELD: Final = "cites"
# What else the record ruled out, on the step that ties the incident to the
# change: each what and why, citing what ruled it out.
RULED_OUT_FIELD: Final = "ruled_out"
WHAT_FIELD: Final = "what"
# The conditions that had to hold, each under a label of its own (`CF-1`) and
# naming the record's own action items that answer it.
CONTRIBUTING_FACTORS_FIELD: Final = "contributing_factors"
LABEL_FIELD: Final = "label"
FACTOR_FIELD: Final = "factor"
# What a factor, had it been otherwise, would have changed with the root cause
# still true - the question a restatement of the root cause cannot answer.
HAD_IT_BEEN_OTHERWISE_FIELD: Final = "had_it_been_otherwise"
ADDRESSED_BY_FIELD: Final = "addressed_by"
# What the model proposes be done, each of one of the four kinds and naming the
# factors it answers by their labels.
ACTION_ITEMS_FIELD: Final = "action_items"
ITEM_FIELD: Final = "item"
ITEM_TYPE_FIELD: Final = "type"
ANSWERS_FIELD: Final = "answers"
# Google's three lists.
LESSONS_FIELD: Final = "lessons"
WENT_WELL_FIELD: Final = "went_well"
# The row a moment that went well happened on, by its label - which the
# document times from the alert, so the model writes no span of its own.
TIMED_BY_FIELD: Final = "timed_by"
# Where the answer keeps those rows beside the items - its own, not the wire's.
_TIMED_BY_ATTRIBUTE: Final = "went_well_timed_by"
WENT_WRONG_FIELD: Final = "went_wrong"
GOT_LUCKY_FIELD: Final = "got_lucky"
# Whether the chain says why the change that set the incident off broke the
# service, rather than stopping at that change.
REACHES_A_CAUSE_FIELD: Final = "reaches_a_cause"
# Whether that cause rests on a reading of the source nothing ran, with nothing
# read showing what it rests on - said by the document from the answer, beside
# the root cause and in the review's box, rather than by the model in prose.
CAUSE_RESTS_ON_AN_UNRUN_READING_FIELD: Final = "cause_rests_on_an_unrun_reading"
# Whether the log lines reaching into a stretch the metrics did not watch show
# the service serving as before - asked only where one reaches in, and said by
# the document from the answer rather than by the model in prose.
LOGS_SHOW_SERVING_AS_BEFORE_FIELD: Final = "logs_show_serving_as_before"
# The item that stops the harm still going on where the walk put a change back
# that did not help - asked only where one was put back while nothing ended the
# harm, and listed after the model's own proposals.
STOPS_THE_HARM_FIELD: Final = "stops_the_harm"
# The item to find out why that change did not help - asked wherever the item
# that stops the harm is, and listed after it.
WHY_IT_DID_NOT_HELP_FIELD: Final = "why_it_did_not_help"

REQUIRED_FIELDS: Final = [
    ROOT_CAUSE_FIELD,
    CAUSE_IN_PLAIN_WORDS_FIELD,
    STILL_AT_RISK_FIELD,
    SYMPTOM_FIELD,
    CAUSAL_CHAIN_FIELD,
    CONTRIBUTING_FACTORS_FIELD,
    ACTION_ITEMS_FIELD,
    LESSONS_FIELD,
    REACHES_A_CAUSE_FIELD,
    CAUSE_RESTS_ON_AN_UNRUN_READING_FIELD
]

# The fields that say what the cause was, which the document writes itself and
# the model is not asked for where the investigation named none (`undetermined`).
THE_CAUSE_FIELDS: Final = frozenset({
    ROOT_CAUSE_FIELD,
    CAUSE_IN_PLAIN_WORDS_FIELD,
    REACHES_A_CAUSE_FIELD,
    CAUSE_RESTS_ON_AN_UNRUN_READING_FIELD
})


def the_place_of(field: str, *within: str | int) -> str:
    """Where a sentence of the answer stands: its field, then what finds it in
    there - its position in a list, counted from 1, or the lead it answers, and
    the part of that entry it is.

    The one spelling: the checks, the judge's request and the review find a
    sentence by it, so each has to say it alike. Read by the judge's model.
    """
    return " ".join(str(part) for part in (field, *within))


def the_field_of(place: str) -> str:
    """The field a place is in, as `the_place_of` spelled it."""
    return place.split(" ")[0]


class SubmittedRuledOut(BaseModel):
    """Something else the record ruled out, as the model wrote it, and the
    labels of what ruled it out - or, where it rests on Argus's own reads
    alone, as code said it from them (`ruling`)."""

    what: str
    cites: list[str]
    # Whether code wrote `what` from the rows it cites. Never read from the
    # model: a step reads the call's `what` and `cites` alone (`SubmittedStep`).
    by_the_record: bool = False


class SubmittedStep(BaseModel):
    """One step of the cause as the model wrote it, the labels it cited, and
    what else it ruled out there."""

    step: str
    cites: list[str]
    ruled_out: list[SubmittedRuledOut] = []

    @field_validator(RULED_OUT_FIELD, mode="before")
    @classmethod
    def _by_its_words_and_what_they_cite_alone(cls, value: Any) -> Any:
        """What the step ruled out, less anything else the model wrote beside it:
        whether the record says it is code's to say, and a key no schema declares
        is held to nothing before it gets here."""
        return [entry if isinstance(entry, SubmittedRuledOut)
                else {WHAT_FIELD: entry[WHAT_FIELD], CITES_FIELD: entry[CITES_FIELD]}
                for entry in value]


class SubmittedFactor(BaseModel):
    """One contributing factor as the model wrote it, the label it wrote it
    under, what it would have changed had it been otherwise, and the record's
    items it named. Its tool requires all four."""

    label: str
    factor: str
    had_it_been_otherwise: str
    addressed_by: list[str]


class SubmittedItem(BaseModel):
    """One action item the model proposed, and the labels of the factors it
    answers. Unnumbered: its number is its place after the record's own.

    The item names the factors rather than a factor naming the item: the
    factors are written first, and told to cite items it had not yet written,
    by numbers it had to work out, a write-up cited each one number off."""

    item: str
    type: ActionItemType
    answers: list[str] = []


class SubmittedPostmortem(BaseModel):
    """What the model submitted, said as fields rather than as a mapping.

    The answer is read by four modules on its way to the page - the one that
    takes the call apart, the one that finds faults in it, the one composing the
    disclosures, and the one filling in the columns - and as a mapping each of
    those named its fields in strings. A field renamed here is now a type error
    in all four rather than a key that quietly returns nothing in three.

    Every field is optional, though its tool requires most of them, because a
    turn may carry no call at all and is then read as an answer of nothing, and
    because some fields are asked of some incidents only. `None` means
    unanswered, and reaches the document as an absent column rather than an
    empty one.

    The attribute names are the wire names above, and have to be: the call's
    arguments are validated into this as they stand, each of the type its tool
    asks for, which is the client's to hold (`FittedLLMClient`).
    """

    root_cause: str | None = None
    cause_in_plain_words: str | None = None
    # Empty where nothing is: an answer, unlike `None`, which is none given.
    still_at_risk: str | None = None
    symptom: str | None = None
    assumptions: list[str] = []
    # What each lead changed, by the label the prompt gave it. Empty where
    # there were no leads to ask about, which is what nothing said means then.
    lead_effects: dict[str, str] = {}
    # The template's prose sections. `None` where unanswered, as the prose
    # fields above are; an empty list is an answer of none.
    causal_chain: list[SubmittedStep] | None = None
    contributing_factors: list[SubmittedFactor] | None = None
    action_items: list[SubmittedItem] | None = None
    lessons: Lessons | None = None
    # The row each item of what went well happened on, by its label, in the
    # items' order - `None` for one whose time is not the point of it. The whole
    # list `None` where there are no lessons, and where code handed them over as
    # sentences (`Lessons`). Read off the same list the items are
    # (`_the_rows_each_happened_on`); not a wire name, so set from that.
    went_well_timed_by: list[str | None] | None = None
    # The places, as `placed_sentences` names them, whose words code says
    # instead or drops - an item of what went well said as its row (`timing`),
    # a rule-out said by the record or resting on nothing (`ruling`). None of
    # the model's words there reach a reader, so no rule is held to them. Set
    # by `conversation` on the answer the checks read; never the model's to say.
    said_by_code: frozenset[str] = frozenset()
    # Never `None`: an answer that did not say reads as a chain that stopped at
    # the change, which unticks one box of the review.
    reaches_a_cause: bool = False
    # `None` where unanswered: no call was made, or the investigation named no
    # cause and it was not asked.
    cause_rests_on_an_unrun_reading: bool | None = None
    # Each of these three `None` where the incident gave no reason to ask it.
    logs_show_serving_as_before: bool | None = None
    stops_the_harm: str | None = None
    why_it_did_not_help: str | None = None

    def root_cause_as_written(self) -> str | None:
        """The root cause as the document writes it: the model's, and - where it
        says the cause rests on a reading of the source nothing ran - the
        document's own sentence saying it is unverified, naming the readings
        the chain cites.

        The document's rather than the model's, so the root cause and the
        review's box are written from one answer: told to say it in prose,
        eight write-ups called the cause unverified beside a box ticked
        complete. Here rather than beside the document, because the grounding
        judge reads the root cause as the page says it too.
        """
        if self.root_cause is None or not self.cause_rests_on_an_unrun_reading:
            return self.root_cause

        readings = list(dict.fromkeys(cited for step in self.causal_chain or []
                                      for cited in step.cites if is_a_code_reading(cited)))
        rests = f"It rests on {', '.join(readings)}, a" if readings else "It rests on a"

        return f"{self.root_cause} {rests} reading of the source nothing ran, so it is unverified."

    def sentences(self) -> Iterator[str]:
        """Every sentence the answer would publish in the model's words, as
        `placed_sentences` reads them, without its place."""
        yield from (prose for _, prose in self.placed_sentences())

    def placed_sentences(self) -> Iterator[tuple[str, str]]:
        """Every sentence the answer would publish in the model's words, with
        the place it is in - the field, and its position where the field is a
        list. Not one at a place code says instead or drops (`said_by_code`).

        What a check that finds a fault in one item returns, so a fault moved
        into another item is one the model was never told of (`checking`).
        """
        yield from ((place, prose) for place, prose in self._every_placed_sentence()
                    if place not in self.said_by_code)

    def with_each_sentence(self, rewrite: Callable[[str], str]) -> SubmittedPostmortem:
        """The answer with `rewrite` applied to every sentence it would publish,
        the ones code says instead or drops among them."""
        return self._with_each_placed(lambda _, prose: rewrite(prose))

    def _every_placed_sentence(self) -> list[tuple[str, str]]:
        read: list[tuple[str, str]] = []

        def kept(place: str, prose: str) -> str:
            read.append((place, prose))

            return prose

        self._with_each_placed(kept)

        return read

    def _with_each_placed(self, say: Callable[[str, str], str]) -> SubmittedPostmortem:
        """The answer with each sentence it would publish as `say` answers it,
        handed the place the sentence is in and the sentence.

        The one list of the answer's sentences, for reading them and rewriting
        them alike: a field on one list and not on another was prose a check
        never saw, or a name never written in. `say` is asked in the order the
        fields stand here, which is the order the faults are sent back in and
        the grounding judge reads the answer in.
        """
        def said(place: str, prose: str | None) -> str | None:
            return say(place, prose) if prose is not None else None

        def each_said(field: str, listed: Iterable[str]) -> list[str]:
            return [say(the_place_of(field, position), prose)
                    for position, prose in enumerate(listed, start=1)]

        def step_said(position: int, step: SubmittedStep) -> SubmittedStep:
            return step.model_copy(update={
                STEP_FIELD: say(the_place_of(CAUSAL_CHAIN_FIELD, position), step.step),
                RULED_OUT_FIELD: [
                    ruled.model_copy(update={
                        WHAT_FIELD: say(the_place_of(CAUSAL_CHAIN_FIELD, position,
                                                     RULED_OUT_FIELD, ruled_at), ruled.what)})
                    for ruled_at, ruled in enumerate(step.ruled_out, start=1)]})

        def factor_said(position: int, factor: SubmittedFactor) -> SubmittedFactor:
            return factor.model_copy(update={
                FACTOR_FIELD: say(the_place_of(CONTRIBUTING_FACTORS_FIELD, position),
                                  factor.factor),
                HAD_IT_BEEN_OTHERWISE_FIELD: say(
                    the_place_of(CONTRIBUTING_FACTORS_FIELD, position,
                                 HAD_IT_BEEN_OTHERWISE_FIELD),
                    factor.had_it_been_otherwise)})

        return self.model_copy(update={
            ROOT_CAUSE_FIELD: said(ROOT_CAUSE_FIELD, self.root_cause),
            CAUSE_IN_PLAIN_WORDS_FIELD: said(CAUSE_IN_PLAIN_WORDS_FIELD,
                                             self.cause_in_plain_words),
            STILL_AT_RISK_FIELD: said(STILL_AT_RISK_FIELD, self.still_at_risk),
            SYMPTOM_FIELD: said(SYMPTOM_FIELD, self.symptom),
            STOPS_THE_HARM_FIELD: said(STOPS_THE_HARM_FIELD, self.stops_the_harm),
            WHY_IT_DID_NOT_HELP_FIELD: said(WHY_IT_DID_NOT_HELP_FIELD, self.why_it_did_not_help),
            ASSUMPTIONS_FIELD: each_said(ASSUMPTIONS_FIELD, self.assumptions),
            LEAD_EFFECTS_FIELD: {lead: say(the_place_of(LEAD_EFFECTS_FIELD, lead), effect)
                                 for lead, effect in self.lead_effects.items()},
            CAUSAL_CHAIN_FIELD: (None if self.causal_chain is None else
                                 [step_said(position, step)
                                  for position, step in enumerate(self.causal_chain, start=1)]),
            CONTRIBUTING_FACTORS_FIELD: (
                None if self.contributing_factors is None else
                [factor_said(position, factor)
                 for position, factor in enumerate(self.contributing_factors, start=1)]),
            ACTION_ITEMS_FIELD: (
                None if self.action_items is None else
                [item.model_copy(update={
                    ITEM_FIELD: say(the_place_of(ACTION_ITEMS_FIELD, position), item.item)})
                 for position, item in enumerate(self.action_items, start=1)]),
            LESSONS_FIELD: (None if self.lessons is None else
                            self.lessons.model_copy(update={
                                WENT_WELL_FIELD: each_said(WENT_WELL_FIELD,
                                                           self.lessons.went_well),
                                WENT_WRONG_FIELD: each_said(WENT_WRONG_FIELD,
                                                            self.lessons.went_wrong),
                                GOT_LUCKY_FIELD: each_said(GOT_LUCKY_FIELD,
                                                           self.lessons.got_lucky)
                            }))
        })

    @field_validator(LEAD_EFFECTS_FIELD, mode="before")
    @classmethod
    def _each_effect_by_its_lead(cls, value: Any) -> Any:
        """What each lead changed, keyed by the lead it names. Two entries for one
        lead keep the later.

        Already keyed by lead, it is taken as it stands - which is the shape
        the answer has once read, and the one anything building it directly
        hands over.
        """
        if isinstance(value, dict):
            return value

        return {entry[LEAD_FIELD]: entry[EFFECT_FIELD] for entry in value}

    @field_validator(ACTION_ITEMS_FIELD, mode="before")
    @classmethod
    def _each_item_of_a_declared_kind(cls, value: Any) -> Any:
        """The proposals of one of the four kinds. Any other word is a proposal
        nobody can file, and costs that proposal alone, with a warning: which words a
        schema allows is not held to before the answer gets here."""
        kinds = {kind.value for kind in ActionItemType}
        left_out = [entry[ITEM_TYPE_FIELD] for entry in value
                    if not isinstance(entry, SubmittedItem)
                    and entry[ITEM_TYPE_FIELD] not in kinds]

        if left_out:
            logger.warning("action items left out, of a kind nobody declared",
                           extra={"kinds": left_out})

        return [entry for entry in value
                if isinstance(entry, SubmittedItem) or entry[ITEM_TYPE_FIELD] in kinds]

    @field_validator(LESSONS_FIELD, mode="before")
    @classmethod
    def _what_went_well_in_words(cls, value: Any) -> Any:
        """The three lists, each item of what went well as its sentence - the row
        it happened on is kept beside them (`_the_rows_each_happened_on`).

        Already three lists, it is taken as it stands - the shape anything
        building an answer directly hands over.
        """
        if isinstance(value, Lessons):
            return value

        return {**value, WENT_WELL_FIELD: [item[ITEM_FIELD] for item in value[WENT_WELL_FIELD]]}

    @model_validator(mode="before")
    @classmethod
    def _the_rows_each_happened_on(cls, value: Any) -> Any:
        """The row each item of what went well happened on, beside the items, off
        the same list - so the two cannot fall out of step. `None` for one that
        names none, or names it in nothing but blanks."""
        if (not isinstance(value, dict) or _TIMED_BY_ATTRIBUTE in value
                or not isinstance(lessons := value.get(LESSONS_FIELD), dict)):
            return value

        return {**value, _TIMED_BY_ATTRIBUTE: [item.get(TIMED_BY_FIELD, "").strip() or None
                                               for item in lessons[WENT_WELL_FIELD]]}

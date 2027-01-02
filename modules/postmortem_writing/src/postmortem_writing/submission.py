"""The tool the model answers through.

The answer arrives as a tool call rather than as prose. A document parsed back
out of paragraphs is a document that can be parsed wrongly, and the failure is
silent: a summary that mentions a figure in passing becomes the figure. A tool
call has fields, and the shape they are read into is `answer`'s.

What each field asks for is said here, beside the field, and which fields an
incident is offered. What the model is shown is `prompting`'s.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any, Final

from agent_runtime import ToolDefinition
from agent_runtime.json_schema import (
    ARRAY_TYPE,
    BOOLEAN_TYPE,
    DESCRIPTION_KEY,
    ENUM_KEY,
    ITEMS_KEY,
    OBJECT_TYPE,
    PROPERTIES_KEY,
    REQUIRED_KEY,
    STRING_TYPE,
    TYPE_KEY,
)
from conversation_contract import ThreadMessage
from postmortem_contract import ActionItemType, LogsInTheGap

from postmortem_writing.answer import (
    ACTION_ITEMS_FIELD,
    ADDRESSED_BY_FIELD,
    ANSWERS_FIELD,
    ASSUMPTIONS_FIELD,
    CAUSAL_CHAIN_FIELD,
    CAUSE_IN_PLAIN_WORDS_FIELD,
    CAUSE_RESTS_ON_AN_UNRUN_READING_FIELD,
    CITES_FIELD,
    CONTRIBUTING_FACTORS_FIELD,
    EFFECT_FIELD,
    FACTOR_FIELD,
    GOT_LUCKY_FIELD,
    HAD_IT_BEEN_OTHERWISE_FIELD,
    ITEM_FIELD,
    ITEM_TYPE_FIELD,
    LABEL_FIELD,
    LEAD_EFFECTS_FIELD,
    LEAD_FIELD,
    LESSONS_FIELD,
    LOGS_SHOW_SERVING_AS_BEFORE_FIELD,
    REACHES_A_CAUSE_FIELD,
    REQUIRED_FIELDS,
    ROOT_CAUSE_FIELD,
    RULED_OUT_FIELD,
    STEP_FIELD,
    STILL_AT_RISK_FIELD,
    STOPS_THE_HARM_FIELD,
    SUBMIT_TOOL_NAME,
    SYMPTOM_FIELD,
    SYMPTOM_WORDS_AT_MOST,
    THE_CAUSE_FIELDS,
    TIMED_BY_FIELD,
    WENT_WELL_FIELD,
    WENT_WRONG_FIELD,
    WHAT_FIELD,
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


def _a_list_of(item_properties: dict[str, Any],
               required: list[str],
               description: str) -> dict[str, Any]:
    """An array-of-objects property, each object in the shape given."""
    return {
        TYPE_KEY: ARRAY_TYPE,
        ITEMS_KEY: {TYPE_KEY: OBJECT_TYPE, PROPERTIES_KEY: item_properties, REQUIRED_KEY: required},
        DESCRIPTION_KEY: description
    }


_SENTENCES: Final[dict[str, Any]] = {TYPE_KEY: ARRAY_TYPE, ITEMS_KEY: {TYPE_KEY: STRING_TYPE}}

# What a check the record does not show is written as, said in the two fields a
# missing safeguard is written in. Said once in the tool's description, a
# write-up still gave "nothing checked output quality before it reached
# production" as a factor and as what went wrong. And a check it does show is
# not the only one: told only of the unseen kind, three write-ups of one
# incident called the check that found it the only one - two of them "the only
# check that compares stored spend totals with their purchases" - which no line
# said.
_A_SAFEGUARD_NOBODY_SAW: Final = (
    "A safeguard the record does not show is one not seen, never one absent: "
    "write that no check was seen, not that none ran - and of a check the record "
    "does show, say that no other check was seen, never that it is the only one, "
    "unless a line of the record says so."
)

# What went_wrong is not, named once: the writer's field says it, and the
# grounding judge is handed it word for word to hold an item to. Left off so a
# rollback holds, automatic sync was listed here as well as in the resolution
# and the record's own item - and called a failure when it went as designed. So
# was a draft fix nothing ran, a refusal the record bore out ("no mitigation was
# applied"), a factor said again (nobody paged), and a stretch the metrics did
# not cover, which is a limit of the evidence rather than of the response. A
# refusal the record contradicts is the one kind kept: told only that a refusal
# went as designed, write-ups dropped the one that had not.
WENT_WRONG_DESCRIPTION: Final = (
    "A change the response left in place on purpose, which one of the record's own "
    "action items undoes (automatic sync left off), went as designed and did not go "
    "wrong; so did what the design leaves to a person - a draft fix to review and "
    "merge, a change Argus refused to undo, for a reason the record bears out, and left "
    "for a person - a refusal the record contradicts did go wrong, and belongs here. "
    "Not a limit of what the record shows - logs nobody read, metrics that stop short "
    "of the onset: the document says what was read, and anything assumed is said in "
    f"{ASSUMPTIONS_FIELD}. Not the root cause or a contributing factor again - the "
    "document says those already. Not that Code-Fix read another revision than the "
    "one that ran, or that nothing ran its reading: where the record holds them, the "
    "document says the first in its summary and the second beside the root cause."
)

# Said in each field that says what failed. With nothing asking which ones,
# one write-up's cause, root cause and last step had every account page request
# failing, where the record had at most a share - an earlier draw's "some" had
# survived by chance: three draws of five on that input said every one, and
# none of five once each field asked which (2026-12-12).
_WHICH_ONES_FAILED: Final = (
    "Where you say what failed, say which ones, or that some did, where the "
    "record shows only a share failing: never all of them."
)

SUBMIT_POSTMORTEM: Final = ToolDefinition(
    name=SUBMIT_TOOL_NAME,
    description=(
        "Submit the postmortem for this incident. Every field is required. "
        "Write no figure yourself anywhere in your answer - no time, duration, "
        "percentage, count or amount, not in digits and not spelled out in "
        "words. Every figure you are shown is followed by its name in braces, "
        f"like {{A3}} or {{{DURATION_FIGURE}}}: where your prose states one, write "
        "its name, braces and all, and the document writes the figure in. A "
        "figure you were not shown but could work out from two you were - the "
        "span between two instants, how far one share is above another, how "
        "many times one is the other - is written as that working, braces and "
        f"all: {{{BACK_TO_NORMAL_FIGURE} - {BEGAN_FIGURE}}}, "
        f"{{T3.1 - {ALERT_RAISED_FIGURE}}}, "
        f"{{{ERRORS_AT_WORST_FIGURE} / {ERRORS_BEFORE_FIGURE}}}. The document "
        "works it out from the figures as you were shown them. Say any other "
        "size with no number in it, not even in a word - \"most requests\", "
        "\"for several minutes\", never \"twenty minutes\", \"a third\" or "
        "\"tripled\". A number is a figure even with a unit or a clock's marks "
        "on it (5m, 10ms, 3x, 12:05Z). Any other word with a digit in it is a "
        "name - a label (T2, G3fa2, C1, AI-1), a version (v2), a "
        "revision, a pod - and is written as given. State only what the "
        "evidence you are shown says: where the record does not show something "
        "- a check that was or was not run, how many replicas - leave it out "
        "or say it was not seen."
    ),
    properties={
        ROOT_CAUSE_FIELD: {
            TYPE_KEY: STRING_TYPE,
            DESCRIPTION_KEY: (
                "What caused the incident, in one or two sentences, written "
                "for an engineer who was not on the call: the mechanism - why the "
                "change that set it off broke the service, as far as the evidence "
                "goes, a missing protection or not. Not the trigger, how it was "
                "confirmed, what resolved it or what was ruled out - the document "
                f"states each of those itself. Not one of the {CONTRIBUTING_FACTORS_FIELD}: "
                "a safeguard that would have stopped it with this mechanism unchanged "
                "is said there, not here. What the service did over the stretch the "
                "metrics did not watch is not the mechanism: the document says it itself. "
                "Whether it was verified the document says itself, from your answer to "
                f"{CAUSE_RESTS_ON_AN_UNRUN_READING_FIELD} - do not say it. "
                f"{_WHICH_ONES_FAILED}"
            )
        },
        # Asked for the whole summary, write-ups left out how long, told the
        # reader what the brief told them, and called a draft fix a correction.
        # Code writes the record's part of it now (`summary`); these are the two
        # sentences it cannot.
        CAUSE_IN_PLAIN_WORDS_FIELD: {
            TYPE_KEY: STRING_TYPE,
            DESCRIPTION_KEY: (
                "What caused the incident, in one sentence for a reader who does not "
                "work on the service: no component names unless they are unavoidable. "
                "When it began, for how long, how bad it got, what customers lost and "
                "what was done the document says itself - say none of them. Say only "
                "what the record says - of a change, of the service, of the people - "
                "and nothing it does not. Where part of it rests only on a reading "
                "nothing ran, say that part as likely, in plain words, without "
                f"mentioning the reading. {_WHICH_ONES_FAILED}"
            )
        },
        STILL_AT_RISK_FIELD: {
            TYPE_KEY: STRING_TYPE,
            DESCRIPTION_KEY: (
                "What was still at risk at the end of the time Argus held the incident, "
                "in one sentence for the same reader - what the fault still in place "
                "then could yet do, or the same thing able to happen again. Empty where "
                "nothing was. Not whether the service or its metrics were back, nor "
                "why - the summary says both. Not what Argus left to a person - a "
                "draft fix, automatic sync left off, a recommended action - which the "
                "document says itself. Say what could happen, never why it would: no "
                "\"because\". The summary says the cause, or that none was found. Say "
                "only what the record says: nothing of the service after that was read."
            )
        },
        SYMPTOM_FIELD: {
            TYPE_KEY: STRING_TYPE,
            DESCRIPTION_KEY: (
                "What went wrong as somebody using the service saw it, as short as "
                "it can be: it is the document's title. One sentence with no number "
                f"in it, never over {SYMPTOM_WORDS_AT_MOST} words - the thing that "
                "went wrong and what happened to it, with an active verb: 'Account "
                "pages failed'. Not the metric the alert fired on, not the cause - "
                "the document adds the change it began with itself, after your "
                "sentence and a 'while', so end on what went wrong, with no clause "
                "after it - and not how it "
                "was found, which the document's Detection says. Where nobody using "
                "the service saw anything wrong, say that and what was seen instead, "
                "in that one sentence."
            )
        },
        ASSUMPTIONS_FIELD: {
            TYPE_KEY: ARRAY_TYPE,
            ITEMS_KEY: {TYPE_KEY: STRING_TYPE},
            DESCRIPTION_KEY: (
                "Anything else the reader should know was assumed rather than "
                "measured. Empty is a valid answer."
            )
        },
        CAUSAL_CHAIN_FIELD: _a_list_of(
            {STEP_FIELD: {TYPE_KEY: STRING_TYPE},
             CITES_FIELD: {**_SENTENCES,
                           DESCRIPTION_KEY: ("The labels of the evidence that shows "
                                           "this step: T3, G3fa2. Not rows that "
                                           "merely happened at the same time.")},
             RULED_OUT_FIELD: _a_list_of(
                 {WHAT_FIELD: {TYPE_KEY: STRING_TYPE},
                  CITES_FIELD: {**_SENTENCES,
                                DESCRIPTION_KEY: "The labels of what ruled it out."}},
                 [WHAT_FIELD, CITES_FIELD],
                 "What else the record ruled out at this step, each what it was and "
                 "why. Empty on every step but the one that ties the incident to the "
                 "change that set it off.")},
            [STEP_FIELD, CITES_FIELD, RULED_OUT_FIELD],
            "The cause as the five whys, from the symptom down: the first step is "
            "what users saw - or, where nobody using the service saw anything "
            "wrong, that and what was seen instead - and each step after it answers "
            "why the step directly before it happened. The first why says why the "
            "symptom happened, not the symptom again in more detail. Where the "
            "record holds them, the document says itself how bad it got, which "
            "change set it off, what put the service back and the root cause: a "
            "step cites the row that shows one of those and does not say it again "
            "- no figure the impact gives in the first step, no action Argus took, "
            "nor its verdict, in the step naming the change, and, where the chain "
            "says why the change broke the service, its last step says that in one "
            "sentence, its mechanism left to the root cause. Where the "
            "incident needed two things at once - something going wrong, and "
            "nothing in place to contain it - follow the one that leads to what set "
            f"it off; the other is one of the {CONTRIBUTING_FACTORS_FIELD}, not "
            "named in the chain. A safeguard that did not stop it is never a step "
            f"of its own: it is one of the {CONTRIBUTING_FACTORS_FIELD}. "
            "Every step cites at least one piece of "
            "evidence by its label. Date a change by its own row's instant - the T "
            "or P row that records it - never by an effect it had. A state a row "
            "read - how many replicas run a revision, which way a flag is set - is "
            "known as of the row that read it, by that row's instant, which is its "
            "first figure, as T3.1 is T3's - not from when the change was made. "
            "What else the record ruled out - an earlier change, a flag the "
            "provider showed unchanged, a candidate refuted - goes in the "
            f"{RULED_OUT_FIELD} of the step that ties the incident to the change "
            "that set it off, citing what ruled it out, and never as a step. An "
            "earlier change is ruled out only by the service measured healthy with "
            "it in place - in metrics read between it and the onset, in an alert "
            "that dates the first harm itself at or after a later change (at, where "
            "the two instants are the same), or after a "
            "confirmed action that left it there - never by how long before the "
            "onset it came. Where the record shows none of these, it was not ruled out: "
            "say so in that step itself. Stop where the evidence stops. "
            f"{_WHICH_ONES_FAILED}"
        ),
        CONTRIBUTING_FACTORS_FIELD: _a_list_of(
            {LABEL_FIELD: {
                 TYPE_KEY: STRING_TYPE,
                 DESCRIPTION_KEY: (
                     "CF-1 for the first factor, CF-2 for the next, and so on in the "
                     f"order you give them. Written here and in an item's {ANSWERS_FIELD}, "
                     "never in your prose: the reader never sees it."
                 )
             },
             FACTOR_FIELD: {TYPE_KEY: STRING_TYPE},
             HAD_IT_BEEN_OTHERWISE_FIELD: {
                 TYPE_KEY: STRING_TYPE,
                 DESCRIPTION_KEY: (
                     "What would have gone differently had this been otherwise - "
                     "stopped, shortened or caught sooner - with what "
                     f"{ROOT_CAUSE_FIELD} says still true. A factor that only says the "
                     "root cause again cannot answer this: leave it out of the list."
                 )
             },
             ADDRESSED_BY_FIELD: {
                 **_SENTENCES,
                 DESCRIPTION_KEY: (
                     "The record's own action items that answer it, by the numbers the "
                     "record gives them: AI-1. Empty where none of them does. Never an "
                     "item you propose: that item names, in its own "
                     f"{ANSWERS_FIELD}, the factors it answers. The record's item that "
                     "merges this incident's fix answers the fault its own tests cover, "
                     "never a check missing before the change went out: answer that with "
                     "an item that puts the check in place for every change like it."
                 )
             }},
            [LABEL_FIELD, FACTOR_FIELD, HAD_IT_BEEN_OTHERWISE_FIELD, ADDRESSED_BY_FIELD],
            "Conditions that had to hold for the incident to happen and did not "
            "cause it alone - a safeguard that did not stop it, a gap in detection "
            "or review. A factor held before the incident began: what the response "
            "did, declined or left behind - an action taken or not, automatic sync "
            f"left off - is not one; where it went wrong, say it under {WENT_WRONG_FIELD}. "
            "Not the root cause again in other words: a factor is something that, "
            "had it been otherwise, would have stopped or shortened the incident "
            f"even with what {ROOT_CAUSE_FIELD} says still true. "
            f"{_A_SAFEGUARD_NOBODY_SAW} An alert finds what its rule watches, not the "
            "cause behind it: say a fault was found only by what the record shows "
            "found it. Each is answered by at least one action item: one of the "
            f"record's, named in its {ADDRESSED_BY_FIELD}, or one you propose, whose "
            f"{ANSWERS_FIELD} name it."
        ),
        ACTION_ITEMS_FIELD: _a_list_of(
            {ITEM_FIELD: {TYPE_KEY: STRING_TYPE},
             ITEM_TYPE_FIELD: {TYPE_KEY: STRING_TYPE,
                               ENUM_KEY: [kind.value for kind in ActionItemType]},
             ANSWERS_FIELD: {**_SENTENCES,
                             DESCRIPTION_KEY: (
                                 "The labels of the contributing factors it answers: "
                                 "CF-1. Empty where it answers none."
                             )}},
            [ITEM_FIELD, ITEM_TYPE_FIELD, ANSWERS_FIELD],
            "What should be done that the record does not already hold, each "
            "one thing a person could take on: two things to do are two items. "
            "Empty where the record's own "
            "items answer every factor. Propose nothing to confirm a cause the "
            "record already confirmed - a mitigation that worked, a hypothesis "
            "marked confirmed - and no check of what the evidence you are shown "
            "already shows: a diff states what changed. Where an F row says to "
            "check something a D row shows, say what the D row shows, and the item "
            "is what follows from it. Where Code-Fix proposed a fix, propose no item "
            "to run or check its reading: where the cause rests on it, the review "
            "checklist says what would confirm it, under the record's own item for "
            "the fix."
        ),
        LESSONS_FIELD: {
            TYPE_KEY: OBJECT_TYPE,
            # How soon is said by code (`timing`), off the row the model names:
            # set by the model, a span timed the wrong clause in two of nine
            # write-ups of one incident. In no words either: a write-up praised
            # Argus for acting "within seconds" when it took 41. And one thing
            # per item, since one time is said for the whole of it.
            PROPERTIES_KEY: {WENT_WELL_FIELD: _a_list_of(
                               {ITEM_FIELD: {TYPE_KEY: STRING_TYPE},
                                TIMED_BY_FIELD: {
                                    TYPE_KEY: STRING_TYPE,
                                    DESCRIPTION_KEY: (
                                        "The T or XW row the item happened on (T13), "
                                        "where when it happened is part of why it went "
                                        "well: the document says how long after the "
                                        "alert that was. Left out where its time is not "
                                        "the point. An item crediting who found a "
                                        "candidate Argus acted on is timed by the row "
                                        "that formed it, not by an earlier one."
                                    )
                                }},
                               [ITEM_FIELD],
                               "Only what went well; empty where nothing did. A timed "
                               "item says one thing, done at its row; what came later "
                               "goes in an item of its own. Say no span of time, in "
                               "figures or in words (\"within seconds\"): name the row "
                               f"in {TIMED_BY_FIELD} instead, and begin an item timed so "
                               "with who did it (\"The Investigator Agent ...\", "
                               "\"Argus ...\"), since the document says the time ahead "
                               "of it. Set a purpose or a reason beside the action it "
                               "belongs to, and say it once. Name what Code-Fix proposed "
                               "without saying what it does: the action items and "
                               "Code-Fix's own reading say that, with its conditions."
                           ),
                           WENT_WRONG_FIELD: {
                               **_SENTENCES,
                               DESCRIPTION_KEY: WENT_WRONG_DESCRIPTION
                           },
                           # Told only that any list may be empty, write-ups
                           # filled this one with what kind of fault it was
                           # and with a limit of the evidence - neither luck.
                           GOT_LUCKY_FIELD: {
                               **_SENTENCES,
                               DESCRIPTION_KEY: (
                                   "Something the record shows went the fortunate way "
                                   "by chance, and how it kept the harm down - never "
                                   "what would have happened otherwise. "
                                   "Empty where the record shows none. Not what kind of "
                                   "fault it was, which the impact already says, nor a "
                                   "limit of what the record shows, which is said in "
                                   f"{ASSUMPTIONS_FIELD} as what was assumed. Not how "
                                   "the service did over a stretch its metrics did not "
                                   "cover, nor what a failure there would have done - "
                                   "the document says how it did."
                               )
                           }},
            REQUIRED_KEY: [WENT_WELL_FIELD, WENT_WRONG_FIELD, GOT_LUCKY_FIELD],
            # Asked to weigh it, three write-ups of one incident in a row
            # weighed nothing. Every part of it is measured, so code writes
            # that lesson (`detection_lesson`), and none of the lists is the
            # place to say it again.
            DESCRIPTION_KEY: (
                "What went well, what went wrong, and where the incident got "
                "lucky - a risk that went unnoticed this time. Any list may be "
                f"empty. {_A_SAFEGUARD_NOBODY_SAW} How soon the alert came is "
                "weighed by the document already, from what was measured: say "
                "nothing of it here."
            )
        },
        REACHES_A_CAUSE_FIELD: {
            TYPE_KEY: BOOLEAN_TYPE,
            DESCRIPTION_KEY: (
                "Whether the chain says why the change that set the incident off "
                "broke the service, rather than stopping at that change. A step "
                "resting on F rows - a reading of the code nothing ran - counts: "
                "whether that leaves the cause unverified is "
                f"{CAUSE_RESTS_ON_AN_UNRUN_READING_FIELD}'s to say. That a new "
                "version does worse is what the change did, not why it broke the "
                "service: answer false where the chain says the evidence does not "
                "show why."
            )
        },
        CAUSE_RESTS_ON_AN_UNRUN_READING_FIELD: {
            TYPE_KEY: BOOLEAN_TYPE,
            DESCRIPTION_KEY: (
                f"Whether the mechanism in {ROOT_CAUSE_FIELD} rests on an F row - a "
                "reading of the code nothing ran - with no S or D row showing what it "
                "rests on. Where you answer true, the document says itself, beside the "
                "root cause, that the cause is unverified, and leaves its root-cause "
                f"review box for a person: say neither in {ROOT_CAUSE_FIELD}."
            )
        }
    },
    required=REQUIRED_FIELDS,
    # Every field a reader reads. The two answers, and nothing else, are not.
    prose=frozenset({
        ROOT_CAUSE_FIELD,
        CAUSE_IN_PLAIN_WORDS_FIELD,
        STILL_AT_RISK_FIELD,
        SYMPTOM_FIELD,
        ASSUMPTIONS_FIELD,
        CAUSAL_CHAIN_FIELD,
        CONTRIBUTING_FACTORS_FIELD,
        ACTION_ITEMS_FIELD,
        LESSONS_FIELD
    })
)

# The fields offered only on some incidents that a reader reads - every one of
# them but whether the logs show the service serving as before, which is an
# answer the document says in its own words.
_PROSE_WHERE_OFFERED: Final = frozenset({
    LEAD_EFFECTS_FIELD,
    STOPS_THE_HARM_FIELD,
    WHY_IT_DID_NOT_HELP_FIELD
})


def submit_postmortem_for(leads: Sequence[ThreadMessage],
                          logs_in_the_gap: LogsInTheGap | None = None,
                          *,
                          cause_asked: bool = True,
                          harm_left_standing: bool = False) -> ToolDefinition:
    """The tool for this incident: the one every incident gets, a place to say
    what each lead changed where people wrote any, one to say whether the logs
    show the service serving as before where any reach into a stretch the
    metrics did not watch, and one each for the item that stops the harm and the
    one to find out why the change did not help where a change put back left the
    harm standing (`harm_left_standing`).

    Only where they do. A field offered on an incident it does not fit is a
    question about nothing, and a request that changed for every incident - so
    that one is sent exactly as it always was.

    Required where offered: the document owes the person who wrote a lead an
    answer, and says how the service did over the stretch from the other, and
    an optional field is one a model leaves out whenever its prose reads well
    without it.

    Without the cause fields where `cause_asked` is false - the investigation
    named no cause, and the document says so itself (`undetermined`). Asked
    for them anyway, a write-up filled them with what was checked.
    """
    offered: dict[str, Any] = {}

    if leads:
        offered[LEAD_EFFECTS_FIELD] = _LEAD_EFFECTS

    if logs_in_the_gap is not None and logs_in_the_gap.labels:
        offered[LOGS_SHOW_SERVING_AS_BEFORE_FIELD] = _LOGS_SHOW_SERVING_AS_BEFORE

    if harm_left_standing:
        offered[STOPS_THE_HARM_FIELD] = _STOPS_THE_HARM
        offered[WHY_IT_DID_NOT_HELP_FIELD] = _WHY_IT_DID_NOT_HELP

    if not offered and cause_asked:
        return SUBMIT_POSTMORTEM

    left_out = frozenset() if cause_asked else THE_CAUSE_FIELDS

    return SUBMIT_POSTMORTEM.model_copy(update={
        "properties": {**{name: field for name, field in SUBMIT_POSTMORTEM.properties.items()
                          if name not in left_out},
                       **offered},
        "required": [*(name for name in REQUIRED_FIELDS if name not in left_out), *offered],
        "prose": (SUBMIT_POSTMORTEM.prose - left_out) | (_PROSE_WHERE_OFFERED & offered.keys())
    })


# Where what each lead changed is said, offered only where people wrote any.
_LEAD_EFFECTS: Final[dict[str, Any]] = {
    TYPE_KEY: ARRAY_TYPE,
    ITEMS_KEY: {
        TYPE_KEY: OBJECT_TYPE,
        PROPERTIES_KEY: {
            LEAD_FIELD: {
                TYPE_KEY: STRING_TYPE,
                DESCRIPTION_KEY: "The lead's label, as the incident gives it: L1, L2."
            },
            EFFECT_FIELD: {
                TYPE_KEY: STRING_TYPE,
                DESCRIPTION_KEY: (
                    "One sentence: whether this lead changed what was "
                    "done, and how - or that it did not."
                )
            }
        },
        REQUIRED_KEY: [LEAD_FIELD, EFFECT_FIELD]
    },
    DESCRIPTION_KEY: (
        "One entry for every lead people wrote in the incident's thread, "
        "saying whether it changed what was done."
    )
}

# Whether the logs show the service serving as before, offered only where a
# line reaches into a stretch the metrics did not watch. Told to bound the
# claim, a write-up bounded it in one sentence and said it unbounded in the
# next, two to four times in five; answered here and said by the document, no
# write-up of five said it anywhere else.
_LOGS_SHOW_SERVING_AS_BEFORE: Final[dict[str, Any]] = {
    TYPE_KEY: BOOLEAN_TYPE,
    DESCRIPTION_KEY: (
        "Whether the log lines that reach into the stretch the metrics did not "
        "watch show the service serving as it had before the metrics stopped. The "
        "document writes that sentence itself, bounded to when the logs were read."
    )
}

# The item that stops the harm, offered only where the walk put a change back
# while nothing ended the harm. Left to the action items, it was left out of one
# write-up in four, while the same write-up's still_at_risk said the harm went on.
_STOPS_THE_HARM: Final[dict[str, Any]] = {
    TYPE_KEY: STRING_TYPE,
    DESCRIPTION_KEY: (
        "One action item, said as the one thing to do: what stops the harm the record "
        "shows going on once the action that did not help was put back, and how to "
        "confirm at the service that it took effect. Not how long it is kept: the "
        "document adds that it stays in place until the fault is fixed. Say only what "
        "the record shows. It is listed after your own action items: do not repeat it "
        "among them, nor any of the record's own."
    )
}

# The item to find out why the change put back did not help, offered where the
# item that stops the harm is. Left to the action items, a write-up of a revert
# that never reached the service filed it under what went wrong and asked nobody
# to find out why, which every write-up of the incident before it had.
_WHY_IT_DID_NOT_HELP: Final[dict[str, Any]] = {
    TYPE_KEY: STRING_TYPE,
    DESCRIPTION_KEY: (
        "One action item: what to find out about why the action that was put back did "
        "not help - whether it reached the service, and if it did, why it did not end "
        "the harm. The document already lists that the Mitigator is to confirm a "
        "change reached the service before judging it: leave that out of your items."
    )
}

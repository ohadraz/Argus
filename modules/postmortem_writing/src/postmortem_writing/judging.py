"""The grounding judge as the postmortem has it: the brief it stands under, and
the policy its client is built with.

The judge itself, what it is asked and what is kept of its answer, is
`grounded_writing`'s, and so is the brief but for one field: `went_wrong`, whose
name and whose description are the postmortem's.

The worker's root builds one judge, from this policy, and hands it to both
writers. So an executive overview is judged under this brief too, `went_wrong`
clause and all, though an overview has no such field.
"""

from __future__ import annotations

from typing import Final

from agent_runtime import ModelPolicy, Reasoning
from grounded_writing import the_judge_brief

from postmortem_writing.answer import WENT_WRONG_FIELD
from postmortem_writing.submission import WENT_WRONG_DESCRIPTION

# The judge's standing brief, with what does not belong in went_wrong.
#
# went_wrong is the one field judged for where a sentence sits. Its exclusions
# were the writer's alone, and a true sentence that broke them reached the page
# every time it was written: nobody paged, said again from a contributing
# factor; a refusal the record bore out, called no mitigation. Handed the
# field's own description and told only to flag a breach, the judge caught
# those in 2 draws of 5. Named as a job in the opening and taken out of what is
# not judged, it caught the repeat in every draw and the refusal in 1 of 5, and
# the refusal in every draw once the field named a refusal left to a person.
# Told a repeat is the same point, it flagged a different lesson drawn from the
# same facts in none of 10 draws, against 1 of 5 before.
JUDGE_BRIEF: Final = the_judge_brief(WENT_WRONG_FIELD, WENT_WRONG_DESCRIPTION)


def judge_policy(model: str, effort: Reasoning) -> ModelPolicy:
    """The judge's model at the deployment's choice of model and effort, under
    its standing brief, for one tool call per turn, in a conversation of one
    request: the record and the answer are in its one message, and no later
    request reads them back."""
    return ModelPolicy(model=model, effort=effort, brief=JUDGE_BRIEF,
                       one_tool_call_per_turn=True, asked_once=True)

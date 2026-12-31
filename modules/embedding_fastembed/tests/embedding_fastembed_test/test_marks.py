"""What a model is handed before a passage and before a question.

The library runs a model that needs a mark before each without adding one, and says of
which models that is so. Held to what the library says, so a model it comes to run that
needs them is not one Argus runs badly with nobody told.
"""

from __future__ import annotations

import pytest
from argus_testkit import Assertion, Scenario, as_handed, the_answer_was
from embedding_fastembed.marks import Marks, the_marks_of
from fastembed import TextEmbedding
from incident_memory import IncidentMemorySettings
from repository_index import IndexSettings

# How the library's own list says of a model that it has to be handed its marks. The
# others are "not necessary" and "not so necessary".
THEY_ARE_NEEDED = "queries/documents: necessary"


@pytest.mark.unit
def test_every_model_the_library_says_needs_its_marks_has_them() -> None:
    Scenario() \
        .when(lambda: [str(model["model"]) for model in TextEmbedding.list_supported_models()
                       if THEY_ARE_NEEDED in str(model["description"])]) \
        .then(_each_has_its_marks())


@pytest.mark.unit
@pytest.mark.parametrize("model", sorted({
    as_handed(IndexSettings)().repository_index_embedding_model,
    as_handed(IncidentMemorySettings)().incident_memory_embedding_model
}))
def test_a_model_a_deployment_runs_by_default_is_handed_the_text_alone(model: str) -> None:
    # The floors were measured with it handed the bare text, and every collection there
    # is was filled that way: a mark now would be another model's vectors in them.
    Scenario() \
        .when(lambda: the_marks_of(model)) \
        .then(the_answer_was(Marks(passage="", question="")))


@pytest.mark.unit
def test_a_model_is_known_by_its_name_in_whichever_case() -> None:
    # The library takes a name in any case, and so runs one that would not be found here.
    Scenario() \
        .when(lambda: the_marks_of("Intfloat/Multilingual-E5-Large")) \
        .then(the_answer_was(Marks(passage="passage: ", question="query: ")))


def _each_has_its_marks() -> Assertion[list[str]]:
    def assertion(models: list[str]) -> bool:
        without = [model for model in models if not the_marks_of(model).question]

        if not models or without:
            raise AssertionError(
                f"Expected every one of the [{len(models)}] models that need marks to have "
                f"them here, and these have none: {without}."
            )

        return True

    return assertion

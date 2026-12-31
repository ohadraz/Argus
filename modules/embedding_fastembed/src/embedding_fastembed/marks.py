"""What a model has to be handed before a passage, and before a question.

Many embedding models were trained with a few words before one or before each, and tell
a question from what answers it by them. fastembed says of each model it runs whether
they are "necessary", and adds none itself: `query_embed` and `passage_embed` hand such
a model the bare text. So they are kept here, each as its model's own card gives it
(huggingface.co, read on 2026-12-31), for every model that fastembed says it of. A model
that is not here is handed the text as it is.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import Final


@dataclass(frozen=True)
class Marks:
    """What goes before a passage and before a question, nothing where nothing does."""

    passage: str = ""
    question: str = ""


_NO_MARKS: Final = Marks()
_A_SENTENCE_TO_SEARCH_BY: Final = Marks(
    question="Represent this sentence for searching relevant passages: "
)
_WHAT_IT_IS_FOR: Final = Marks(passage="search_document: ", question="search_query: ")
_WHICH_SIDE_IT_IS: Final = Marks(passage="passage: ", question="query: ")

# By the name fastembed knows each model by, in lower case as `load` compares it.
MARKS: Final[Mapping[str, Marks]] = MappingProxyType({
    "baai/bge-base-en": _A_SENTENCE_TO_SEARCH_BY,
    "baai/bge-small-en": _A_SENTENCE_TO_SEARCH_BY,
    "mixedbread-ai/mxbai-embed-large-v1": _A_SENTENCE_TO_SEARCH_BY,
    "snowflake/snowflake-arctic-embed-xs": _A_SENTENCE_TO_SEARCH_BY,
    "snowflake/snowflake-arctic-embed-s": _A_SENTENCE_TO_SEARCH_BY,
    "snowflake/snowflake-arctic-embed-m": _A_SENTENCE_TO_SEARCH_BY,
    "snowflake/snowflake-arctic-embed-m-long": _A_SENTENCE_TO_SEARCH_BY,
    "snowflake/snowflake-arctic-embed-l": _A_SENTENCE_TO_SEARCH_BY,
    "nomic-ai/nomic-embed-text-v1": _WHAT_IT_IS_FOR,
    "nomic-ai/nomic-embed-text-v1.5": _WHAT_IT_IS_FOR,
    "nomic-ai/nomic-embed-text-v1.5-q": _WHAT_IT_IS_FOR,
    "intfloat/multilingual-e5-large": _WHICH_SIDE_IT_IS
})


def the_marks_of(model_name: str) -> Marks:
    """What the model named has to be handed before a text of either side."""
    return MARKS.get(model_name.casefold(), _NO_MARKS)

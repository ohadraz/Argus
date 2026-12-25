"""How GitHub's answers are read, and how its failure to give one is said.

A failure here is one of two things, and each is said its own way. GitHub, or the
way to it, failed: that is in words written for whoever asked. Or it answered with
something that cannot be read, and what finds that out is Python: a `KeyError`'s
words are only the key it missed, so `'sha'` alone says nothing of what happened.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Final

from core import said_in_its_words, said_with_its_type, text_under, where_out_of_shape
from pydantic import BaseModel, ConfigDict, ValidationError

from code_host.failures import RepositoryUnreadable

# What reading an answer in a shape other than the documented one raises: no JSON,
# a field missing, a value of another kind than the field holds.
_A_SHAPE_THIS_CANNOT_READ: Final = (AttributeError, LookupError, TypeError, ValueError,
                                    ArithmeticError)


class GitHubsShape(BaseModel):
    """A slice of one of GitHub's answers as its REST API documents it: the fields
    read here, by GitHub's own names, and nothing else.

    Out of shape, it says where and never what it held: a failure is logged with
    everything that caused it."""

    model_config = ConfigDict(frozen=True, extra="ignore", hide_input_in_errors=True)


def what_went_wrong(error: BaseException) -> str:
    """Why a request to GitHub came to nothing: where its answer was out of shape,
    for one read through a model; what failed and its type, for one that could not
    be read; and for anything else the failure's own words."""
    if isinstance(error, ValidationError):
        return ("GitHub's answer is not in the shape it documents at "
                f"{where_out_of_shape(error, 'answer')}")

    if isinstance(error, _A_SHAPE_THIS_CANNOT_READ):
        return said_with_its_type(error)

    return said_in_its_words(error)


def text_in(entry: Mapping[str, Any], field: str) -> str:
    """The text an answer, or one entry of a listing, holds under `field`, for one
    GitHub documents as always there.

    Raises `RepositoryUnreadable` where there is none, whether the field is missing,
    a null or anything else. Turned into text, a null is the word `None`: a file of
    that name, which a model is then offered as one it could open.
    """
    try:
        return text_under(entry, field)
    except (LookupError, TypeError) as error:
        raise RepositoryUnreadable(f"GitHub's answer has no text for [{field}]") from error

"""Which language a file is written in, by the ending of its name.

The ending and not a guess at the content: a file whose name says Python is one
whose reader will treat it as Python, whatever it holds. And no setting, since
the ending says it already.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Final

from code_reading.language import Language
from code_reading.python import PYTHON

_BY_ENDING: Final[Mapping[str, Language]] = {".py": PYTHON}


def every_language() -> tuple[Language, ...]:
    """Every language a file can be written in here, each once."""
    return tuple(dict.fromkeys(_BY_ENDING.values()))


def the_language_of(path: str) -> Language | None:
    """The language the file at `path` is written in - `None` where nothing here
    reads it."""
    return next((language for ending, language in _BY_ENDING.items() if path.endswith(ending)),
                None)

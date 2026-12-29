"""Python, read by its own parser.

`PYTHON` is the language, each role a module: `definitions`, `content`, `lost`
and `uses`. `reading` is the one place a text is parsed, and says what cannot be.

`is_one_bare_word` is offered beside it, because it is asked of the files no
language here reads too: a word sent in place of a values file is a word whatever
the file is. `the_lines_of` is too: every file is cut into lines, and one count of
them has to serve them all.
"""

from __future__ import annotations

from code_reading.python.content import is_one_bare_word
from code_reading.python.reading import the_lines_of
from code_reading.python.speaking import PYTHON

__all__ = [
    "PYTHON",
    "is_one_bare_word",
    "the_lines_of"
]

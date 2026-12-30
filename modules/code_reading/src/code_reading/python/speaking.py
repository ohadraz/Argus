"""Python as a `Language`: which function answers each role."""

from __future__ import annotations

from typing import Final

from code_reading.language import Content, Definitions, Language
from code_reading.python.content import is_a_placeholder, is_source
from code_reading.python.definitions import definitions_directly_in, names_defined_in
from code_reading.python.lost import what_it_lost
from code_reading.python.uses import uses_outside

PYTHON: Final = Language(
    name="Python",
    cut=1,
    definitions=Definitions(directly_in=definitions_directly_in, named_in=names_defined_in),
    content=Content(is_source=is_source, is_a_placeholder=is_a_placeholder),
    what_it_lost=what_it_lost,
    uses_outside=uses_outside
)

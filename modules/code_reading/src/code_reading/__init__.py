"""What a source file says, read by the parser of the language it is written in.

Everything in Argus that reads code reads it here: where a file's definitions
begin and end, whether what was written for a file is source at all, what a
replaced file no longer holds, and who outside a patch uses what the patch
changes. `the_language_of` answers with the `Language` a file is written in, by
the ending of its name, and `None` for a file no language here reads. A caller
asks the language and names none; one that keeps what every language answered asks
for all of them (`every_language`), each with the version of where it cuts.
`the_lines_of` cuts any file into its lines, so that a number means one line to
everybody who says one.

No port, and nothing a process's root chooses: every language is answered at
once, by the file. It depends on nothing in the workspace, and answers in values
of its own (`Definition`, `Use`); what a caller makes of them - a passage, a
group, a warning on a pull request - is the caller's.

A language is a package here, `python/`, and one line in `resolving`.
"""

from __future__ import annotations

from code_reading.language import Definition, Language, Use
from code_reading.python import is_one_bare_word, the_lines_of
from code_reading.resolving import every_language, the_language_of

__all__ = [
    "Definition",
    "Language",
    "Use",
    "every_language",
    "is_one_bare_word",
    "the_language_of",
    "the_lines_of"
]

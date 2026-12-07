"""The lines a dry run of a cell wrapped its text into.

The PDF library answers a cell's dry run with one type for every `output` it
can ask for - a flag, the lines, a height, or a tuple of them - and only its
word says that asking for the lines gets the lines. Said once here rather than
asserted at each caller, since an `assert` is gone under `python -O`, and a
tuple counted as lines is a height measured wrong, silently.
"""

from __future__ import annotations


class NotWrappedLines(Exception):
    """A dry run asked for the lines answered with something else."""


def the_lines_wrapped(answered: object) -> list[str]:
    """`answered`, as the lines it is, raising `NotWrappedLines` where it is
    anything but a list of strings."""
    if not isinstance(answered, list) or not all(isinstance(line, str) for line in answered):
        raise NotWrappedLines(f"a dry run asked for the lines answered with [{answered!r}]")

    return answered

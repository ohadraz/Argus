"""The row a statement that always answers with one answered with.

An `INSERT ... RETURNING`, an aggregate, a row just written read back: each
answers with a row whatever the table holds, and psycopg types every fetch as
possibly none. Said once here rather than asserted at each, since an `assert`
is gone under `python -O` and a `None` passed on fails later, saying nothing
of why.
"""

from __future__ import annotations


class RowNotReturned(Exception):
    """A statement that always answers with a row answered with none."""


def the_row_returned[T](row: T | None) -> T:
    """`row`, raising `RowNotReturned` where it is `None`."""
    if row is None:
        raise RowNotReturned("a statement that always answers with a row answered with none")

    return row

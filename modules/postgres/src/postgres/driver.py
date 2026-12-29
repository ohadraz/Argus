"""The driver's connection beneath a unit of work, for the few that make
statements on one.

Not re-exported by the front door, so who reaches it is an import of this
module, and the layering guard holds it as it holds the driver's own packages:
the database's own package, the record behind its facades, and the repositories
of long-term memory's rows, the index and the exchange rates kept
(`SPOKEN_TO_THE_DRIVER_BY`). Everyone else holds a `UnitOfWork` and makes no statement.
"""

from __future__ import annotations

import psycopg

from postgres.store import UnitOfWork


def driver_of(work: UnitOfWork) -> psycopg.Connection:
    """The driver's connection `work` is, for the record to make its
    statements on.

    Refuses anything that is not a connection: a stand-in handed to the record
    would otherwise fail at its first statement, as whatever attribute it
    happened to lack.
    """
    if not isinstance(work, psycopg.Connection):
        raise TypeError(f"the record writes on a database connection, and was handed "
                        f"[{type(work).__name__}]")

    return work

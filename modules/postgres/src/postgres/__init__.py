"""Argus's own database: where a connection comes from, saying on one which run
it writes for, and the schema - applied by one job, and required by the
processes that refuse to start without it.

A package of its own so the kernel installs no database driver, and the one
that hands every other package a unit of work rather than the driver's
connection, saying the database's failures in the store's words. The kernel says
what a run's claim is (`core.Fence`) and what losing one is (`core.RunLost`);
where a run is (`RunState`) is here, since the schema's fence spells it; this is
everything that needs the driver to say it.
"""

from postgres.atomicity import atomic
from postgres.db import (
    CheckpointPool,
    Connections,
    Pool,
    at_one_moment,
    connect,
    connect_from_env,
    open_checkpoint_pool,
    open_pool,
    require_schema_at,
    translating,
    unit_of_work,
)
from postgres.fencing import fence
from postgres.roles import ProcessRole, set_logins
from postgres.run_state import RunState
from postgres.schema import (
    SchemaNotApplied,
    SchemaPresent,
    apply_schema,
    require_schema,
    reset_schema,
)
from postgres.settings import DatabaseSettings
from postgres.store import StoreError, StoreUnavailable, UnitOfWork
from postgres.taking_turns import Alone, alone, alone_in_turn

__all__ = [
    "Alone",
    "CheckpointPool",
    "Connections",
    "DatabaseSettings",
    "Pool",
    "ProcessRole",
    "RunState",
    "SchemaNotApplied",
    "SchemaPresent",
    "StoreError",
    "StoreUnavailable",
    "UnitOfWork",
    "alone",
    "alone_in_turn",
    "apply_schema",
    "at_one_moment",
    "atomic",
    "connect",
    "connect_from_env",
    "fence",
    "open_checkpoint_pool",
    "open_pool",
    "require_schema",
    "require_schema_at",
    "reset_schema",
    "set_logins",
    "translating",
    "unit_of_work"
]

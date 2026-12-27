"""The schema job: Argus's schema, applied to the database `DatabaseSettings` name.

`python -m apps.schema`, which `nox -s schema` and the e2e stack's bring-up
both run. What applying is - the chain run to its head, from wherever the
database is - is `postgres.apply_schema`'s; this is the process around it.

Applying destroys nothing unless asked to, and asking is not enough on its
own. `--destroy` drops the schema before applying it (`postgres.reset_schema`),
which is how a development stack is applied while `001` is still edited in
place - and it is refused unless the environment says it may be destroyed
(`SchemaSettings.schema_may_be_destroyed`). The flag says what is intended; the
setting says the database is one nobody minds losing. A deployment that keeps
its data sets neither, and runs the default.

Once the schema is there, each process's role is let in with the password the
environment configures for it, and a role with none is shut (`postgres.roles`).
The job runs as the database's owner, and no long-running process does.
"""

from __future__ import annotations

import argparse
import logging
import sys
from collections.abc import Callable, Mapping, Sequence
from typing import Final, TextIO

from core import DeclaredSettings, the_clock
from postgres import (
    DatabaseSettings,
    ProcessRole,
    UnitOfWork,
    apply_schema,
    connect,
    reset_schema,
    set_logins,
)
from pydantic import Field, SecretStr
from telemetry import ConsoleFormatter

logger = logging.getLogger(__name__)

type ApplySchema = Callable[[UnitOfWork], None]
type Logins = Mapping[ProcessRole, str | None]
type SetLogins = Callable[[UnitOfWork, Logins], None]


class DestructionRefused(Exception):
    """What the job raises when told to destroy a schema the environment does
    not say may be destroyed."""


class SchemaSettings(DeclaredSettings):
    """Whether this job may drop the schema, every row with it, before applying
    it.

    The job's alone, so declared here: no other process destroys anything, and
    none should be able to name the setting that lets it.
    """

    # Whether the schema job may drop the schema, every row with it, before
    # applying it (`python -m apps.schema --destroy`). A development stack's
    # alone - set where a database is applied by dropping it while `001` is
    # still edited in place, and never where a deployment keeps data. False
    # by default, so a deployment cannot be one flag away from being wiped.
    schema_may_be_destroyed: bool = Field(default=False)


class DatabaseLogins(DeclaredSettings):
    """The password each process logs in to the database with, as the
    environment configures it - `WEB_DATABASE_PASSWORD` and the rest.

    The job's alone, and never `DatabaseSettings`': every other process holds its own
    password as `DATABASE_PASSWORD`, beside its role as `DATABASE_USER`, and a
    process holding all of them could log in as any of them. A password left
    unset shuts its role, which is how a role stands where a secret store
    issues its logins instead.
    """

    web_database_password: SecretStr | None = None
    webhooks_database_password: SecretStr | None = None
    worker_database_password: SecretStr | None = None
    read_mcp_database_password: SecretStr | None = None
    write_mcp_database_password: SecretStr | None = None
    relay_database_password: SecretStr | None = None
    intent_reader_database_password: SecretStr | None = None
    deliverer_database_password: SecretStr | None = None
    indexer_database_password: SecretStr | None = None

    def by_role(self) -> dict[ProcessRole, str | None]:
        """Each process's role, and the password it logs in with or `None`."""
        passwords = {
            ProcessRole.WEB: self.web_database_password,
            ProcessRole.WEBHOOKS: self.webhooks_database_password,
            ProcessRole.WORKER: self.worker_database_password,
            ProcessRole.READ_MCP: self.read_mcp_database_password,
            ProcessRole.WRITE_MCP: self.write_mcp_database_password,
            ProcessRole.RELAY: self.relay_database_password,
            ProcessRole.INTENT_READER: self.intent_reader_database_password,
            ProcessRole.DELIVERER: self.deliverer_database_password,
            ProcessRole.INDEXER: self.indexer_database_password
        }

        return {role: password.get_secret_value() if password is not None else None
                for role, password in passwords.items()}


def the_schema_applied(work: UnitOfWork,
                       *,
                       destroy: bool,
                       settings: SchemaSettings,
                       logins: Logins,
                       apply: ApplySchema = apply_schema,
                       reset: ApplySchema = reset_schema,
                       let_in: SetLogins = set_logins) -> None:
    """Applies the schema to `work`'s database - dropping it first only where
    `destroy` asks and `settings` allow it - then sets each role's login from
    `logins`.

    Refused before anything is asked of the database: a refusal that had
    applied the chain first would have done the one thing a database somebody
    minds losing can survive, and then said no to the rest - and a reader of
    the refusal could not tell which half happened.

    The logins come after the schema, because the schema creates the roles -
    and after a drop as well, which takes the tables and leaves the roles,
    since those belong to the server.

    `apply`, `reset` and `let_in` are what applying, destroying and setting the
    logins are, handed in so which ones are done, and in what order, is asserted
    without a database behind it.
    """
    if destroy and not settings.schema_may_be_destroyed:
        raise DestructionRefused(
            f"`--destroy` drops every table and every row, and this environment does "
            f"not say its schema may be destroyed - set {_THE_SETTING}=true where it "
            f"may, which is a development stack's alone"
        )

    if destroy:
        reset(work)
    else:
        apply(work)

    let_in(work, logins)


def main(argv: Sequence[str] | None = None) -> None:
    """The job: the schema, applied to the database `DatabaseSettings` name.

    A module entry point rather than a nox session's body, because the same act
    is wanted from three places that are not all nox - a local checkout, the e2e
    stack, and whatever brings this up the day the services are containerized.
    `nox -s schema` calls this; it does not reimplement it.

    `argv` is the command line, read from the process's own where not handed
    one.

    Says which database it applied to, and how, and not how it reached it: the
    URL carries a password, and a job whose ordinary output is a credential is a
    job whose output nobody can paste into an issue.

    The one `main` that configures logging for itself (`the_console`). Every
    other process's logging is set up by `telemetry` as its telemetry starts, and
    this job starts none: it runs once, before anything there is to trace.
    """

    the_clock()
    logging.basicConfig(level=logging.INFO, handlers=[the_console(sys.stderr)])

    asked = _the_command_line().parse_args(argv)
    with connect(DatabaseSettings()) as conn:
        the_schema_applied(conn, destroy=asked.destroy, settings=SchemaSettings(),
                           logins=DatabaseLogins().by_role())
        logger.info("schema applied", extra={
            "dropped_first": asked.destroy, "database": conn.info.dbname,
            "host": conn.info.host, "port": conn.info.port
        })


def the_console(written_to: TextIO) -> logging.Handler:
    """Where the job's lines go: `written_to`, each with the values it was
    logged with after its message, as every other process's console has them.

    `telemetry`'s formatter and nothing else of it: no signal is collected and
    none is sent.
    """
    console = logging.StreamHandler(written_to)
    console.setFormatter(ConsoleFormatter())

    return console


def _the_command_line() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m apps.schema",
                                     description="Applies Argus's schema.")
    parser.add_argument(
        "--destroy", action="store_true",
        help=f"drop the schema, every row with it, before applying it - refused "
             f"unless {_THE_SETTING}=true"
    )

    return parser


# The environment variable that lets the job destroy, as `SchemaSettings` reads it.
_THE_SETTING: Final = "SCHEMA_MAY_BE_DESTROYED"


if __name__ == "__main__":
    main()

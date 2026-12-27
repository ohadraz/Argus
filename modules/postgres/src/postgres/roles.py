"""Each process's database role, and who may log in as it.

One role per process, granted by the schema only what that process's code does
to the record (`migrations/versions/rev_001_the_schema.py`). So a process that
is compromised reaches what its code reaches and nothing else: the read tier
reads the index, the web process can neither take a run off the queue nor
rewrite a fix somebody claimed, and the webhook process reads
nothing Argus wrote. The schema job applies the schema as the database's owner,
which no long-running process logs in as.

A role is created unable to log in. Who logs in as it is the deployment's to
say: here the schema job lets each role in with the password the environment
configures for it (`apps.schema`), and a role with none stays shut - which is
also how a role stands where a secret store issues short-lived logins that
inherit it instead.
"""

from __future__ import annotations

from collections.abc import Mapping
from enum import StrEnum

from psycopg import sql

from postgres.driver import driver_of
from postgres.store import UnitOfWork


class ProcessRole(StrEnum):
    """The role each process reaches the database as, named for the process
    (`python -m apps.<process>`)."""

    WEB = "argus_web"
    WEBHOOKS = "argus_webhooks"
    WORKER = "argus_worker"
    READ_MCP = "argus_read_mcp"
    WRITE_MCP = "argus_write_mcp"
    RELAY = "argus_relay"
    INTENT_READER = "argus_intent_reader"
    DELIVERER = "argus_deliverer"
    INDEXER = "argus_indexer"


def set_logins(work: UnitOfWork, logins: Mapping[ProcessRole, str | None]) -> None:
    """Lets each role in `logins` in with its password, and shuts each one whose
    password is `None`.

    Shut rather than left as it was: a deployment that stops configuring a
    password must not leave the last one working. A role `logins` does not name
    is left as it is.

    The password is sent as a literal rather than a parameter, because Postgres
    takes no parameter in `ALTER ROLE`; `sql.Literal` quotes it.
    """
    conn = driver_of(work)

    with conn.cursor() as cursor:
        for role, password in logins.items():
            if password is None:
                cursor.execute(sql.SQL("ALTER ROLE {} NOLOGIN PASSWORD NULL").format(
                    sql.Identifier(role.value)
                ))
            else:
                cursor.execute(sql.SQL("ALTER ROLE {} LOGIN PASSWORD {}").format(
                    sql.Identifier(role.value), sql.Literal(password)
                ))

    conn.commit()

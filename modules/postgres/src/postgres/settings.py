"""Where Argus's database is, and who a process logs in to it as.

Declared here because every process that reaches the database installs this
package, and none reaches it any other way: a connection, a pool and the schema
job all open through `postgres`, and each is handed these settings by its
process's root.
"""

from __future__ import annotations

from urllib.parse import quote

from core import DeclaredSettings
from pydantic import Field


class DatabaseSettings(DeclaredSettings):
    """Where Argus's database is - its server, and the login a process uses.

    What a connection is opened with is the URL these compose into
    (`database_url`): the four are the recipe and the URL the ingredient, so a
    reader takes the one string rather than composing its own. Not a narrower
    credential, to be clear - the URL carries the password, as every
    connection string does.

    Each process logs in as its own role, with its own password: the schema
    job gives every role its login (`apps.schema`), and a process is configured
    with the one it uses here.
    """

    database_user: str = Field(default="argus")
    database_password: str = Field(default="argus")
    database_host: str = Field(default="localhost")
    database_port: int = Field(default=5432)

    @property
    def database_url(self) -> str:
        """The database, as one URL - the login percent-encoded, since a password
        is whatever a deployment or its secret store chose, and an `@`, a `/` or
        a space in it would otherwise be read as part of the address."""
        return (
            f"postgresql://{quote(self.database_user, safe='')}"
            f":{quote(self.database_password, safe='')}"
            f"@{self.database_host}:{self.database_port}/argus"
        )

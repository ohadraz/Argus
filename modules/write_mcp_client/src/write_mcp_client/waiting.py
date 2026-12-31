"""How long a process waits for the write tier's answer, as it is configured."""

from __future__ import annotations

from core import DeclaredSettings
from mitigation_contract import A_CHANGE_IS_WAITED_FOR
from pydantic import Field


class WriteMcpWait(DeclaredSettings):
    """How long a caller of `argus-write-mcp` waits for its answers.

    Declared here and not beside where the tier is reached: only a caller waits, and how
    long is worked out from what a change may take, which is the domain's to say.
    """

    # In seconds. A call that meets it is asked again only where asking again is
    # harmless, so one below the slowest tool hands a restart that is still being made
    # to a person.
    write_mcp_answered_within_seconds: float = Field(
        default=A_CHANGE_IS_WAITED_FOR.total_seconds(), gt=0.0
    )

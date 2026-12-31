"""What is kept of an incident once it is over.

Two fields do the finding and one does the telling. The service is what a search
narrows to before it compares anything, the description is what a later incident
is compared against, and `tried` is the whole reason any of it is stored.

Deliberately not a summary. Nothing here says what the cause turned out to be,
because a later investigation derives that from its own evidence and would be
worse off believing an earlier one's answer about a different incident.
"""

from __future__ import annotations

from typing import Final

from core.stored import Shapes, as_it_stands
from mitigation_contract import WhatWasTried
from pydantic import BaseModel

# A record that names none is of a revision nobody recorded, and is matched with no later
# rollback. The release before would match a new one with every rollback of the service.
from_before_a_rollback_said_its_revision: Final = as_it_stands(
    "stored before a rollback said which revision it took away")

# A record that says none is of a direction nobody recorded, and is matched with no later
# revert. The release before would match a new one with a revert either way.
from_before_a_revert_said_its_direction: Final = as_it_stands(
    "stored before a flag's revert said which way it switched the flag")


# The record as it is stored, in the row it is filed in and in the store alike,
# and the steps it has taken from its first shape (`core.stored`).
REMEMBERED_INCIDENT: Final = "remembered-incident"
MEMORY_SHAPES: Final = Shapes(
    upcasters={REMEMBERED_INCIDENT: (from_before_a_rollback_said_its_revision,
                                     from_before_a_revert_said_its_direction)}
)

# What the record can hold, as one word that changes when that does
# (`argus_testkit.digests`), beside the shape it was written down at. A case compares
# both with the record as it is, so it cannot come to hold something new without a step.
HELD_AT: Final = (3, "4f88a2adc5b3")


class RememberedIncident(BaseModel):
    """One finished incident, as a later one can use it.

    `described_as` is the text that is embedded and searched. It carries the
    alert's own words as well as what Argus observed, so one vector answers both
    how the monitoring named it and what it looked like - two incidents that
    mean the same thing are rarely spelled the same way, and the alert name
    alone is the spelling.

    `service` is kept beside it as itself rather than only inside the
    description, because narrowing to it is an exact question and a vector store
    answers exact questions badly. `alert_name` is kept as itself too and
    narrows nothing: a like incident may have been paged under another name.
    """

    incident_id: str
    described_as: str
    service: str
    alert_name: str
    tried: list[WhatWasTried]

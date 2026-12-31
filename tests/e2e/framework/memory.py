"""What an earlier incident left in memory, staged for the walk that comes next.

Here rather than in the case that asserts on it, because two callers need the
same world. The e2e case seeds this and then asserts what the walk made of it;
`scripts/record_incident.py` has to seed the *same* thing when it captures the
corpus that case replays, or the recorded walk and the replayed one investigate
under different evidence - and a recording is a queue of answers served in order,
not a model reasoning afresh, so the divergence surfaces as the double running dry
somewhere nobody was looking.

The seeding goes through the deliverer's own writer rather than putting a
document in the collection. The shape a record is stored in belongs to
`incident_memory`, and a staging step that invented its own would let the writer
drift from the reader with every case still green.

Into the store directly, rather than filed for the deliverer to carry: the walk
that recalls this starts the moment the case does, and a record still on its
way would race it. An earlier incident's record is in the store long before the
next incident, which is the world being staged.
"""

from __future__ import annotations

from core.embedding import collection_for
from embedding_fastembed import an_embedder
from incident_memory import IncidentMemorySettings, RememberedIncident
from incident_memory.keeping import kept_in
from mitigation_contract import REVERT_FEATURE_FLAG, ActionIdentity, Verdict, WhatWasTried
from vector_store_qdrant import QdrantSettings
from vector_store_qdrant.indexing import the_index_at

from tests.e2e.framework.argus import THE_SERVICE_NAME
from tests.e2e.framework.flags import THE_DEMO_FLAG

# An incident that is over, from long enough ago that nothing else is about it.
# Named rather than arbitrary: the case that stages this asserts the walk recalled
# *this* id, because a walk that searched memory and came back with something else
# has not demonstrated the thing the case is about.
AN_EARLIER_INCIDENT = "9c1d4e7a-0000-4000-8000-00000000fee1"

# What that earlier incident was described as. Close to what a flag incident on
# this service looks like - the same service, the same kind of failure, different
# words - because a search by similarity is exactly what has to bridge the
# difference. Measured against the queries a walk builds from its alert and each
# round's best answer, this sits at 0.77-0.78 against a floor of 0.75 - it is the
# pair the floor is set by, so a re-record whose answers are worded further from
# this can take it under.
#
# The service is interpolated rather than spelled, because a description naming a
# service this module imports a constant for is a second place to change it - and
# the one that would go on matching nothing quietly, since a recall that falls
# below the floor is a case that times out rather than one that says why.
AS_IT_WAS_DESCRIBED = (
    f"HighErrorRate on {THE_SERVICE_NAME}: checkout failures climbed sharply "
    "after a feature flag was switched on, and stayed up"
)


def that_flag_was_tried_before_and_did_not_help() -> None:
    """Files one finished incident whose flag revert was refuted.

    Returns nothing, which is what lets one function serve both callers: `calling`
    takes a step of any return type, and a recording's `and_then` is a plain
    procedure. A step that returned a verdict would have to be adapted at one of
    the two call sites, and the adapter is where the two worlds drift apart again.
    """
    settings = IncidentMemorySettings()

    with the_index_at(QdrantSettings().qdrant_url,
                      collection_for(settings.incident_memory_collection,
                                     settings.incident_memory_embedding_model)) as store:
        kept_in(store, an_embedder(settings.incident_memory_embedding_model))(
            RememberedIncident(
                incident_id=AN_EARLIER_INCIDENT,
                described_as=AS_IT_WAS_DESCRIBED,
                service=THE_SERVICE_NAME,
                alert_name="HighErrorRate",
                tried=[
                    WhatWasTried(
                        identity=ActionIdentity(
                            action_type=REVERT_FEATURE_FLAG, subject=THE_DEMO_FLAG
                        ),
                        verdict=Verdict.REFUTED,
                        # Off, as the case's own revert switches it: the same experiment.
                        switched_on=False
                    )
                ]
            )
        )

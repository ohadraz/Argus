"""Whether earlier incidents are kept and searched, in what, and how forgivingly.

Declared here because both processes that read any of it install this package:
the deliverer, which carries filed records into the store, and the worker,
which searches them. The walk-side modules read none of it - they are handed a
store and an embedder - and each process's root decides what those are from
these settings.
"""

from __future__ import annotations

from core import DeclaredSettings
from pydantic import Field


class IncidentMemorySettings(DeclaredSettings):
    """Long-term memory: what earlier incidents were done about (spec §11.2).

    Which store holds the collection is the store's adapter's; what is here is
    whether memory is kept at all, the collection and the model it is kept by,
    how often the deliverer looks, and how a recall is asked.
    """

    # The same Qdrant as the index, in a collection of its own - two corpora
    # with nothing to do with each other, and one server. The collection is
    # named for this and for the embedding model below
    # (`core.embedding.collection_for`), so a new model is a collection of its
    # own beside the old one, which stays until somebody drops it. Whoever
    # drops one deletes that model's rows in `incident_memory_delivery` with
    # it: a collection gone with its marks left reads as delivered, so going
    # back to that model delivers nothing and every recall answers empty.
    incident_memory_collection: str = Field(default="incidents_remembered")
    # Whether what incidents tried is searchable, and whether it is consulted.
    # Off is a real configuration rather than a way of disabling a broken
    # feature: the §21 benchmark's whole question is what memory is worth, and
    # two runs that differ in exactly one thing are how it is asked. Every walk
    # files its record either way - what is switched off is carrying the records
    # to the store and reading them back - so a deployment that turns memory on
    # later has every incident it walked in the meantime.
    incident_memory_enabled: bool = Field(default=True)
    # How often the deliverer looks for filed records the store does not hold,
    # in seconds. The longest a finished incident is filed and unsearchable
    # while nothing is failing; a look that finds nothing is one query.
    incident_memory_delivery_interval_seconds: float = Field(default=2.0, gt=0)
    # Which model turns an incident's description into the vector a later
    # incident is compared against. A different corpus from the index's, so a
    # setting of its own - and changing it, like changing the index's, delivers
    # every record again into a collection of its own, since everything stored
    # by the old model would answer a new query nonsensically.
    incident_memory_embedding_model: str = Field(default="BAAI/bge-small-en-v1.5")
    # How many past incidents inform one ordering decision, and how unlike this
    # one a record may be and still be consulted.
    #
    # The limit is a starting guess. The floor is the one that matters: a
    # nearest-neighbour search always answers, so without it a corpus holding
    # one unrelated incident hands it back as the nearest thing it has, and a
    # candidate is demoted on the strength of it.
    #
    # The floor is measured (`scripts/measure_what_memory_recalls.py`, rows in
    # `measurements/what_memory_recalls.tsv`): the highest of the sweep's
    # floors, 0.05 apart, that keeps every pair of incidents planted with one
    # cause - the e2e suite's record of one in other words among them, at about
    # 0.77 - and it refuses about half the pairs planted with different
    # causes. No floor refuses them all: two causes described alike score as
    # one, up to 0.99, which is why what memory recalls demotes a candidate and
    # never removes one.
    #
    # Measured for the model above: whoever names another measures it again and
    # sets it beside it, and the worker refuses to start where only the model was
    # named (`apps.starting.floors`).
    incident_memory_recall_limit: int = Field(default=5, gt=0)
    incident_memory_similarity_floor: float = Field(default=0.75, ge=0.0, le=1.0)
    # How many times one search is asked in all when the store fails it for
    # itself (a 5xx), and how many seconds apart. Qdrant failed a search with
    # "Expected at least one response for one query" while the record was there.
    # Both are starting guesses: why it failed is unshown, so nothing yet says
    # how long such a failure lasts.
    incident_memory_recall_attempts: int = Field(default=3, gt=0)
    incident_memory_recall_retry_seconds: float = Field(default=0.5, ge=0.0)

"""The vector store, as Argus needs it: two ports, and the values that cross them.

Two corpora are kept in one: the repository index holds passages of source, and
long-term memory holds what earlier incidents tried. They share nothing but the
store, and what they ask of it is the same few questions - put these, forget
those, what do you hold under this field, and what is nearest this vector among
what matches.

Split where the walk's privilege is split. `VectorSearch` is the one question a
walk may ask, and a walk is handed nothing wider: a write typed in a walk does not
type-check, so "the walk only reads memory" is held by the types as well as by
the layering guard. `VectorIndex` is the whole of it, for the processes that
build a corpus - the deliverer and the index's catch-up loop - and for nobody
who walks an incident.

Every value here is Argus's own. A condition is stated as what it asks rather
than in a vendor's filter grammar, a hit is an id, a score and the payload it was
stored with, and a failure says whether asking again could help. What a payload
holds is each corpus's to say; the kernel holding an opinion about it would be a
kernel edited every time a corpus changes its mind.

The adapter is named for its vendor and lives in a package of its own
(`vector_store_qdrant`), built only where a process is wired. No third party is
imported here, so naming the port installs nothing: a module that types what it
holds as `VectorSearch` does not thereby install a store's client.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Protocol

# What a point carries beside its vector. A mapping of the corpus's own fields,
# each holding a JSON value - text, a number, a boolean, nothing, or a list or
# mapping of them - and read back exactly as it was written. A tuple is not one,
# and comes back a list.
type Payload = Mapping[str, object]


@dataclass(frozen=True)
class Equals:
    """A payload field holding exactly this value.

    Long-term memory narrows every recall by it: whether two incidents happened
    to the same service is an exact question, and nearness is no answer to it.

    A field holding a list meets it where any one of its items does.
    """

    field: str
    value: str


@dataclass(frozen=True)
class StartsWithAnyOf:
    """A payload field starting with one of these prefixes.

    What the repository index's scope is: a deployment says which directories
    of a repository are the service, by prefix, and a passage outside them is
    not answered from (`target_repository`).

    A field holding a list meets it where any one of its items does.

    An empty list of prefixes is refused rather than read either way. "Starts
    with any of none" matches nothing, and an unscoped search means everything -
    a caller with no prefixes states no condition, and one that built this from
    an empty list has read its setting wrong.
    """

    field: str
    prefixes: tuple[str, ...]

    def __post_init__(self) -> None:
        if not self.prefixes:
            raise ValueError(
                f"a condition on [{self.field}] needs at least one prefix; "
                "a search scoped to nothing states no condition"
            )


# One condition a point must meet. Several are all met at once.
type Condition = Equals | StartsWithAnyOf


@dataclass(frozen=True)
class Hit:
    """A point a search offered, how near it was, and what it carried.

    `score` is the cosine of the angle between the two vectors: 1 for the same
    direction, 0 for nothing in common, -1 for the opposite, whatever the length of
    either. Said, because a caller's `floor` is a number on that scale, measured with
    the model it embeds with - and a store that answers in distances, or from 0 to 1,
    would find nothing by it, or everything.
    """

    id: str
    score: float
    payload: Payload


@dataclass(frozen=True)
class Held:
    """A point the store holds, read back without its vector."""

    id: str
    payload: Payload


@dataclass(frozen=True)
class StoredVector:
    """A point to be kept: its id, its vector and its payload.

    The id is a UUID, and the corpus's to derive. Both corpora derive it from
    what the point describes, so the same thing written twice is one point
    rather than two. Any form of a UUID names the same point, and the store
    answers it written canonically - lower case and hyphenated - whatever form it
    was kept under; anything else as an id is refused.
    """

    id: str
    vector: Sequence[float]
    payload: Payload


class VectorStoreUnavailable(Exception):
    """The store failed for itself, so the same question asked again may be
    answered. Raised for a server's own failure, never for a refusal."""


class VectorQueryRefused(Exception):
    """The store refused the question, so asking it again gets the same answer."""


class VectorStoreUnreachable(Exception):
    """No answer could be had from the store: it was not reached, or what came
    back could not be read. Said apart from `VectorStoreUnavailable` because
    nothing here knows whether asking again would fare better, so a caller that
    asks again when the store failed for itself is not made to ask again here."""


class VectorStoreUnreadable(Exception):
    """The store answered, and nothing here can read what it said: a store and a
    client a version apart, or something else answering at its address. The same
    answer comes back however long anyone waits.

    Said by the writing side alone, whose processes ask again for as long as a
    store is out of reach and would otherwise do so without end. A search, being
    asked once, has no use for the difference: it says `VectorStoreUnreachable`
    where the answer had the wrong shape, and where it was in no form the client
    reads at all, lets the client's own error through."""


class VectorSearch(Protocol):
    """The one question a walk may ask of the store: what is near this.

    Narrowed and floored inside the query, never after it. A store answers its
    `limit` nearest, and a filter applied to those afterwards hands back fewer
    than `limit` matches while more exist further down the ranking - the
    nearest passages outside a scope crowd out the ones inside it.
    """

    def nearest(self,
                vector: Sequence[float],
                /,
                *,
                limit: int,
                where: Sequence[Condition],
                floor: float | None) -> list[Hit]:
        """At most `limit` points meeting every one of `where` and scoring at
        least `floor` (`Hit.score`), nearest first. An empty `where` is every point.

        A store that holds nothing yet finds nothing, which is an answer rather
        than a failure. `floor` of `None` admits everything the ranking reaches -
        which is what a measurement of where scores land needs, and what no
        search answering a model should ask for. A vector of no length, asked
        or kept, is near nothing: it scores nothing against anything.

        Raises `VectorStoreUnavailable` when the store failed for itself,
        `VectorQueryRefused` when it refused the question, and
        `VectorStoreUnreachable` when no answer could be had from it at all.
        """
        ...


class VectorIndex(VectorSearch, Protocol):
    """The whole store, for a process that builds a corpus and walks no run.

    `ensure`, `upsert`, `delete` and `held` each raise `VectorStoreUnavailable`
    when the store failed for itself or put the request off over a rate limit,
    `VectorStoreUnreachable` when it was not reached, `VectorQueryRefused` when
    it refused what was asked, and `VectorStoreUnreadable` when what it answered
    could not be read. The first two are transient.
    """

    def ensure(self, *, width: int, indexed_field: str, matched_by_prefix: bool) -> None:
        """Makes the store ready to hold vectors `width` wide, with `indexed_field`
        indexed for the conditions every search narrows by.

        Quiet where it is ready already, which is every write after the first.
        `matched_by_prefix` where the field is asked `StartsWithAnyOf` rather
        than `Equals`.
        """
        ...

    def upsert(self, vectors: Sequence[StoredVector], /) -> None:
        """Keeps these, replacing whatever was kept under the same ids.

        Nothing to keep asks nothing of the store. Refused where the store was
        never made ready, or a vector is not as wide as it was made ready for.
        """
        ...

    def delete(self, ids: Sequence[str], /) -> None:
        """Forgets these ids. An id never kept is forgotten already, and so is
        every id of a store never made ready. Nothing to forget asks nothing of
        the store."""
        ...

    def held(self, where: Sequence[Condition], /, *, with_payload: bool) -> list[Held]:
        """Every point meeting all of `where`, however many there are.

        Without its payload where `with_payload` is false, which is what a
        caller asking only which ids it holds should ask for.
        """
        ...

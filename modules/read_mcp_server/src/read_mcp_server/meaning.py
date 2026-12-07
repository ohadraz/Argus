"""Finding the Target Service's code by describing what it does (spec §7.4, §11).

The repository channel's third tool, and the only one that does not need the
cause to have a name. Substring search turns a named cause into a place to look;
this turns a *description* of one into a place to look, which is what Code-Fix
actually holds when the investigation concluded "the discount is divided by a
count that can be zero" and no file in the repository says `discount` anywhere.

Passages rather than files, because passages are what the index holds: a cut of
source with the lines it spans. Nothing here reads a repository - the passages
were embedded ahead of time by `repository_index`, off any incident's path, and what
this module does is ask which of them are near what was described.

Still a read, and still one this process could not turn into a write: the store
is reached with a query and the watermark with a select, and neither the vector
store nor the repository is touched by anything below (§13).

Three ways to answer nothing, and only one of them is a fact about the code.
Nothing near enough is an answer. An index nobody has built yet finds nothing
whatever the repository contains, and says so. A store that could not be reached
raises, because the alternative teaches a model that the cause is not in the
code - which is the conclusion the whole channel exists to stop being reached by
accident.
"""

from __future__ import annotations

import logging
import re
from typing import Final, Protocol

from core import SettingsSlice
from core.embedding import collection_for
from core.models import CodeSearch
from core.vector_store import (
    VectorSearch,
    VectorStoreUnavailable,
    VectorStoreUnreachable,
)
from postgres import Connections
from repository_index import records
from repository_index.freshness import Freshness
from repository_index.indexing import Embedder
from repository_index.recipe import built_with
from repository_index.store import Found, nearest

from read_mcp_server.repository import RepositoryReadSettings

logger = logging.getLogger(__name__)

# How near a passage has to be to be worth a model's turn. A store always
# answers its k nearest however far away they are - ask an index of a shop about
# kernel scheduling and it offers the checkout - and unfiltered that is a model
# reading three irrelevant files and concluding the retriever found the cause.
#
# Measured rather than picked, and measured on both sides, because a floor that
# never fires and a floor that cannot fire look identical from the admitted side
# alone. Sixteen descriptions Code-Fix really searched with, against six this
# repository has no code for at all, over the whole index as `repository_index`
# cuts it now - a class into its methods, every passage within the embedder's
# window and embedded under its path and name: every real hit scored 0.603 to
# 0.836, every absent one 0.505 to 0.657. Cosine on one small domain is
# compressed high, so the two overlap - what each candidate would do, out of 128
# real hits and 48 from questions nothing here answers
# (`scripts/measure_what_a_description_scores.py`):
#
#     0.55    keeps 128   refuses 15
#     0.57    keeps 128   refuses 16
#     0.58    keeps 128   refuses 19     <- here
#     0.59    keeps 128   refuses 22
#     0.60    keeps 128   refuses 23     0.003 from the lowest real score:
#                                        no margin at all
#     0.61    keeps 124   refuses 32     already dropping real passages
#     0.62    keeps 123   refuses 32
#     0.66    keeps 115   refuses 48
#
# 0.60 is the highest that keeps every real hit and is not the figure to take:
# the lowest real hit sits three thousandths above it, so a re-index, a model
# revision or a differently worded description drops a passage that mattered.
# 0.58 keeps everything with the margin the floor has always kept, and still
# refuses two fifths of the noise. The real hits below 0.62 are one search's
# fourth to eighth places - readings of tests and a module's imports - which is
# where a floor this low costs: a few hundred tokens of passages read and set
# aside.
#
# The two mistakes are not symmetric, which is what settles the trade. A passage
# admitted too many costs a few hundred tokens and is cut again by the top-k
# behind this; a passage refused is code the agent never sees and cannot recover,
# and it may have been the fix. So the figure wanted is the highest one that
# still keeps every real hit, not the one that refuses the most noise.
#
# One embedder's numbers, as the old ones were: this belongs to
# `bge-small-en-v1.5` over one repository, and a different embedder needs the
# pair of measurements taken again rather than this figure carried across.
NEAR_ENOUGH_TO_ANSWER: Final = 0.58

# How many passages one search may answer with. Small on purpose - these are
# read in full rather than skimmed, and a model handed twenty spends its context
# on the tail of a ranking it has no way to judge.
MOST_PASSAGES_WORTH_ANSWERING: Final = 8

# What marks a line as being about the answer rather than part of it. The
# passages that follow are source, and a warning that could be mistaken for one
# is a warning a model may try to read a file for.
NOTICE_PREFIX: Final = "note: "

# Between a passage's lines and the definition they are of, on its location line.
_OF_A_DEFINITION: Final = " in "

# A ref spelled as a whole commit, which is compared as it is. Anything else is a
# branch, and is looked up: the lookup can only be asked about branches.
_A_WHOLE_COMMIT: Final = re.compile(r"[0-9a-f]{40}")

# What is said when nobody could find out which commit a branch is at. Said
# rather than left out, because silence would read as an index known current.
_UNCHECKED: Final = (
    "whether the passages retrievable here describe what [{ref}] is at could not "
    "be checked - code that changed recently may not be findable by meaning yet"
)


class IndexReadSettings(SettingsSlice):
    """Where the passages are kept, what they were built with, and whether this
    deployment keeps any.

    The whole of what this tier may know about the index, and it is a read: a
    collection, named for the recipe the index is built with
    (`repository_index.recipe`) - the same settings the catch-up loop reads, so
    the two arrive at the same collection and the same mark. Which store holds
    it is the store's adapter's, and the model a question is embedded with is
    the embedder's, built by the tier's root from the same setting. Nothing
    here could build an index - indexing is a different process, off any
    incident's path, and this one only asks.

    `code_search` is what decides whether any of it exists. A deployment
    searching by grep alone opens no store and registers no tool: a tool that
    is offered will be called, and one backed by an index nobody builds
    answers nothing for every description - which a model reads as a fact
    about the code.
    """

    repository_index_collection: str
    repository_index_embedding_model: str
    repository_index_max_lines: int
    repository_index_chunk_overlap: int
    service_source_paths: str
    code_search: CodeSearch

    @property
    def searches_by_meaning(self) -> bool:
        """Whether this deployment has an index to search at all."""
        return self.code_search is not CodeSearch.GREP

    @property
    def recipe(self) -> str:
        """What the index this tier searches is built with."""
        return built_with(
            embedding_model=self.repository_index_embedding_model,
            service_source_paths=self.service_source_paths,
            max_lines=self.repository_index_max_lines,
            overlap=self.repository_index_chunk_overlap
        )

    @property
    def collection(self) -> str:
        """The collection that recipe's passages are kept in."""
        return collection_for(self.repository_index_collection, self.recipe)


class IndexUnreachable(Exception):
    """The store could not be asked, so nothing is known about what is near.

    Distinct from finding nothing, which this module answers with. A caller
    that cannot tell the two apart reads an outage as evidence that the cause
    is not in the code.
    """


class NearestPassages(Protocol):
    """How this module asks the store what is near a vector, inside a scope and
    above a floor.

    The seam is the query rather than the store under it: what a store does with
    a vector, a scope and a floor belongs to `repository_index` and the store's
    adapter, and is asserted there against a real one. The collection and the
    connection are bound where the server is built, so what arrives here is the
    question and nothing about where it is asked.

    `floor` of `None` asks for every score the ranking reaches, which a
    measurement of where scores land needs and no answer to a model does.
    """

    def __call__(self,
                 vector: list[float],
                 limit: int,
                 /,
                 *,
                 floor: float | None,
                 source_paths: str) -> list[Found]: ...


class IndexedSha(Protocol):
    """Which commit the stored passages describe, or nothing if none do.

    Bound to a repository at the composition root for the same reason: this
    module has one repository's index to talk about, and a parameter naming it
    would be a parameter every caller passes the same value for.
    """

    def __call__(self) -> str | None: ...


class HeadOf(Protocol):
    """The commit a branch of the served repository points at.

    Bound at the composition root, as the watermark read is. A caller asks
    about the branch it cuts its fix from, by name, and a name compared with
    the indexed commit differs from every commit there is.
    """

    def __call__(self, branch: str, /) -> str: ...


def passages_in(search: VectorSearch) -> NearestPassages:
    """The real query, asked of the store this deployment keeps its index in.

    Handed the store rather than an address: the adapter is built where the
    server is wired, and what reaches this module is the port. A function of
    its own so that what the tool is handed stays the `NearestPassages` a test
    can stand in for.
    """
    def find(vector: list[float],
             limit: int,
             /,
             *,
             floor: float | None,
             source_paths: str) -> list[Found]:
        return nearest(search, vector, limit, floor=floor, source_paths=source_paths)

    return find


def the_commit_indexed_for(repository: str,
                           recipe: str,
                           connections: Connections) -> IndexedSha:
    """The real watermark read, bound to the repository this deployment serves
    and the recipe its index is searched as.

    That recipe's mark alone. Another recipe's describes another collection,
    and read as this one's it would call an index current that has not been
    built - a search answering empty with nothing to say why.

    Asked per call rather than read once at startup, because the catch-up loop
    moves the mark while this process is running: a server that cached it would
    go on warning about a gap that had been closed an hour ago, and a reader
    that stops believing the warning is a reader the true case cannot reach.

    A repository nothing is recorded about answers the same as one whose index
    has never been built, which is what both are.
    """
    def indexed_sha() -> str | None:
        with connections() as conn:
            recorded = records.get(conn, repository, recipe)

        return recorded.indexed_sha if recorded is not None else None

    return indexed_sha


def search_repository_by_meaning(description: str,
                                 ref: str,
                                 *,
                                 settings: RepositoryReadSettings,
                                 embed: Embedder,
                                 find: NearestPassages,
                                 head_of: HeadOf,
                                 indexed_sha: IndexedSha) -> list[str]:
    """The passages nearest `description`, nearest first, as `path:start-end`.

    `ref` is what the caller is working against - a branch or a commit - and
    the commit it is at is what the index's own commit is compared to. When they
    differ the answer opens with a notice naming both, because an index that has
    fallen behind still answers and what it answers may simply be old - and a
    reader that knows both commits can judge whether the gap matters, where one
    told only "possibly stale" cannot.

    Scoped by the same configuration the substring channel is, so a file one
    channel will not answer from is a file the other will not either. The scope
    is part of the recipe the collection searched here is named for, so the
    collection holds nothing outside it and asking excludes nothing. Asked of
    the store all the same, with the floor, rather than applied to what it
    ranked: a collection searched under a scope other than the one that built
    it would otherwise have its nearest passages outside the scope take the
    places the service's own were owed.

    Raises `IndexUnreachable` when the store could not be asked.
    """
    passages = [
        _located(found)
        for found in _the_nearest_to(description, embed, find,
                                     source_paths=settings.service_source_paths)
    ]
    notice = the_index_notice(ref=ref, head_of=head_of, indexed_sha=indexed_sha)

    if not notice:
        return passages

    logger.warning("index is not current", extra={"ref": ref})

    return [f"{NOTICE_PREFIX}{notice}", *passages]


def the_index_notice(*, ref: str, head_of: HeadOf, indexed_sha: IndexedSha) -> str:
    """What has to be said about the index before anything it answers is acted
    on, or nothing when there is nothing to say.

    The same fact `search_repository_by_meaning` opens with, asked for without
    searching. Code-Fix states it before its first call: a model that learns
    the index is behind only from a result it has already acted on has learned
    it a turn too late.

    Empty rather than a reassurance when the index is current. A line saying
    "the index is up to date" costs tokens to say nothing, and teaches a reader
    to skip the place where the warning that matters appears.

    A branch that could not be looked up is said as not checked, never raised:
    Code-Fix builds its opening message with this, where nothing catches, and
    one flaky call to the repository would otherwise cost the whole attempt.
    An index never built is said as that whatever the branch is at, so the
    branch is only looked up once there is a commit to compare it with.
    """
    indexed = indexed_sha()

    if indexed is None:
        return Freshness(indexed_sha=None, deployed_sha=ref).notice or ""

    try:
        deployed = ref if _A_WHOLE_COMMIT.fullmatch(ref) else head_of(ref)
    except Exception:
        logger.warning("deployed commit not looked up", extra={"ref": ref}, exc_info=True)

        return _UNCHECKED.format(ref=ref)

    return Freshness(indexed_sha=indexed, deployed_sha=deployed).notice or ""


def _the_nearest_to(description: str,
                    embed: Embedder,
                    find: NearestPassages,
                    *,
                    source_paths: str) -> list[Found]:
    """What the store offers for this description inside the service's source
    and near enough to answer, ranked as it ranked them.

    The description is embedded outside the attempt, because a model that
    failed to load is this process's own problem and reporting it as an
    unreachable store would send somebody to look at Qdrant. A query the
    store refused is not caught for the same reason: the question is at
    fault, asking again is refused again, and it reaches the caller as
    itself.
    """
    vector = embed([description])[0]

    try:
        return find(vector, MOST_PASSAGES_WORTH_ANSWERING,
                    floor=NEAR_ENOUGH_TO_ANSWER, source_paths=source_paths)
    except (VectorStoreUnreachable, VectorStoreUnavailable) as error:
        raise IndexUnreachable(
            f"could not search the index for [{description}]: {error}"
        ) from error


def _located(found: Found) -> str:
    """One passage, said where a developer's own tools would say it, and of
    which definition where it is of one.

    The location is a line of its own rather than a prefix, because what follows
    is source and a header run into the first line of it changes what that line
    says. The definition is named on it because a method is a passage without
    its class line, and a window of a long function one without its `def`:
    located by lines alone, the reader holds lines of something it cannot name.
    """
    of = f"{_OF_A_DEFINITION}{found.chunk.name}" if found.chunk.name else ""

    return (
        f"{found.chunk.path}:{found.chunk.first_line}-{found.chunk.last_line}{of}\n"
        f"{found.chunk.text}"
    )

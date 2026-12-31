"""Building the index for a repository at a commit.

Where the pieces meet. Read the source at the commit, ask the store what it
already holds, embed only what it does not, put those in, forget what the file
no longer has, and record which commit the passages now describe.

Backfill and incremental are the same call, which is the point. Nothing branches
on "is this the first time": an empty store holds nothing, so everything is
missing and everything is embedded. `paths` narrows which files are considered -
what a push hands you - and without it every file in the repository is, and
every file the store still holds that the repository no longer has.

The commit is recorded last and only on success. A pass that failed must leave
the difference between the two commits exactly where it was, because that
difference is the retry: nothing here counts attempts, and nothing else
remembers the work is owed.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Iterable, Mapping

from code_host import CodeHostReads
from code_reading import every_language
from core import DeclaredSettings
from core.embedding import Embedder, Fits, collection_for
from core.vector_store import VectorIndex
from postgres import UnitOfWork
from pydantic import Field
from target_repository import TargetRepository, belongs_to_the_service

from repository_index.catching_up import whose_index
from repository_index.indexing import Candidate, candidates_for, points_of
from repository_index.recipe import built_with
from repository_index.records import record_begun, record_indexed
from repository_index.store import forget, ids_held_for, paths_held, store_points

logger = logging.getLogger(__name__)


class IndexSettings(DeclaredSettings):
    """Where the repository's passages are kept, what they are embedded by, how
    a file is cut, and how often the catch-up loop looks.

    Declared here because both processes that read them install this package:
    the catch-up loop that builds a collection, and the read tier that searches
    it - and the two arrive at the same collection and the same mark only by
    reading the same declaration. Which repository it is and which of its
    directories are the service are part of the recipe too, and are the target
    repository's (`target_repository.TargetRepository`): handed to `recipe` and
    `collection` by whoever asks. The credential that reads it is the code
    host's adapter's - a read credential alone, since building an index changes
    a repository in no way.
    """

    # Where that repository's source is kept as something searchable by
    # meaning: under what name, in the vector store whose address is its
    # adapter's. A store of its own rather than a table: what it answers is
    # "which passages are nearest this one", and no amount of SQL makes that a
    # cheap question.
    #
    # The corpus the index is kept as, named for what it holds: source, beside
    # the store's other corpora. The collection itself is named for this and for
    # the recipe the index is built with - the repository, the embedding model,
    # the bounds below and the directories that are the service
    # (`core.embedding.collection_for`) - so each repository, and each service
    # within one, has a collection of its own, and changing any of the rest
    # builds another beside the old one, which stays until somebody drops it.
    # Whoever drops one deletes that recipe's row in
    # `repository_index_build` with it: a collection gone with its mark left
    # reads as built, so going back to that recipe rebuilds nothing and every
    # search answers empty, with no notice saying why.
    repository_index_collection: str = Field(default="target_service_source")
    # How often the catch-up loop looks. A bound on how long the index may
    # describe yesterday's code while nobody is telling it otherwise, rather
    # than a performance knob: where a push delivery arrives the gap closes on
    # the next pass anyway, and where none ever arrives - no tunnel, a webhook
    # nobody configured - this interval is the whole of what keeps the index
    # honest.
    repository_index_interval_seconds: float = Field(default=60.0, gt=0.0)
    # Which model turns a passage of code - and a question about it - into the
    # vector whose closeness is the whole of what "found by meaning" means.
    # Configured rather than fixed because it is the one hypothesis the §21
    # benchmark cannot test any other way: if retrieval by meaning
    # underperforms, "the model is small" is answered by naming a different one
    # here and indexing again.
    #
    # Changing it builds the index again, in a collection of its own. The width
    # of the collection and the meaning of every stored vector both follow from
    # the model, so points embedded by the old one answer nothing sensible to a
    # query embedded by the new - which is why the model is part of the
    # collection's name (`repository_index_collection` above).
    repository_index_embedding_model: str = Field(default="BAAI/bge-small-en-v1.5")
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
    # One embedder's numbers: this belongs to `bge-small-en-v1.5` over one
    # repository. Whoever names another model above takes the pair of measurements
    # again and sets this beside it: the read server refuses to start where the
    # model was named and this was left alone (`apps.starting.floors`).
    repository_index_similarity_floor: float = Field(default=0.58, ge=0.0, le=1.0)
    # How a file whose structure nothing here understands is cut into passages,
    # in lines, and how many lines of each window the next one repeats - at
    # most half of it, whatever is set, so no pair of these stalls the cutting.
    # The overlap is what keeps a fault straddling a cut whole inside one
    # passage.
    #
    # The line bound governs the fallback only. A file in a language Argus
    # reads is cut at its own definitions - a class into its methods - and is
    # cut further only where the embedder would stop reading a passage, which
    # its own tokeniser says; the overlap applies there too. Both are part of
    # the recipe the collection is named for, so changing either builds the
    # index again - all of it, those files included, since a collection is
    # never cut two ways.
    repository_index_max_lines: int = Field(default=60, gt=0)
    repository_index_chunk_overlap: int = Field(default=10, ge=0)

    def recipe(self, repository: TargetRepository) -> str:
        """What an index of `repository`, of the directories it names as the
        service's, is built with (`recipe.built_with`)."""
        return built_with(
            repository=repository.name,
            embedding_model=self.repository_index_embedding_model,
            service_source_paths=repository.source_paths,
            max_lines=self.repository_index_max_lines,
            overlap=self.repository_index_chunk_overlap,
            languages=every_language()
        )

    def collection(self, repository: TargetRepository) -> str:
        """The collection that recipe's passages are kept in."""
        return collection_for(self.repository_index_collection, self.recipe(repository))

    def opened_for_each[Store](self,
                               repositories: Iterable[TargetRepository],
                               opens: Callable[[str], Store]) -> dict[TargetRepository, Store]:
        """What `opens` opens onto each repository's collection, by the
        repository.

        The one place a repository is paired with the store its passages are in,
        for the process that fills them and the one that searches them alike: a
        reader handed another collection than the one that was filled finds
        nothing, and nothing would say so.
        """
        return {repository: opens(self.collection(repository)) for repository in repositories}


def index_repository(sha: str,
                     *,
                     settings: IndexSettings,
                     repository: TargetRepository,
                     work: UnitOfWork,
                     store: VectorIndex,
                     embed: Embedder,
                     fits: Fits,
                     code: CodeHostReads,
                     paths: list[str] | None = None) -> None:
    """Brings the index up to `sha`, for the whole repository or named paths,
    and records it under the name of `repository` and the recipe `settings`
    build with over the directories it names as the service's. `store` is that
    recipe's collection; `embed` and `fits` are the one model it names, its
    vectors and the window it reads.

    Raises whatever the code host raised. A repository that could not be
    fetched leaves the mark where it was, so the next pass finds the same work
    waiting - where swallowing it would record an index as current over
    passages nobody updated.

    Marked as begun before the first file is written, and as ended with the commit it
    reached: one that stops in between is known to have, since it leaves passages of
    `sha` under a mark that names another commit.

    Warns, once the commit is recorded, of a directory named as the service's that
    holds no file (`_warn_of_directories_holding_nothing`).
    """
    source = code.source_at(sha, repository=repository.name)
    built_with = settings.recipe(repository)
    record_begun(work, repository.name, built_with)

    for path in paths if paths is not None else _every_path_in(source, store):
        _bring_one_file_up_to_date(path, source, settings, repository.source_paths, store,
                                   embed, fits)

    record_indexed(work, repository.name, sha, built_with)
    _warn_of_directories_holding_nothing(source, repository, sha)


def _warn_of_directories_holding_nothing(source: Mapping[str, str],
                                         repository: TargetRepository,
                                         sha: str) -> None:
    """Says which of the directories named as the service's no file of `source` is in.

    A misspelled directory is one a repository could have, so nothing refuses it
    where the process starts. The index is built without it and recorded as current,
    and every search answers as though the code in it did not exist.

    Each directory is asked about by itself: one misspelled among several leaves an
    index that answers from the others, which looks more like a whole one than an
    empty index does. And on every pass, whichever files it considered: `source` is
    the whole repository either way, and a directory renamed by a push is met by a
    pass told only what changed.

    Said after the commit is recorded, so once for each commit indexed. The next pass
    finds nothing to do and never reaches here, and one that fails is made again
    every interval without saying this each time.
    """
    holding_nothing = tuple(
        directory for directory in repository.source_paths
        if not any(belongs_to_the_service(path, (directory,)) for path in source)
    )

    if holding_nothing:
        logger.warning("no file to index in a directory named as the service's",
                       extra={**whose_index(repository), "holding_nothing": holding_nothing,
                              "to_sha": sha})


def _every_path_in(source: Mapping[str, str], store: VectorIndex) -> list[str]:
    """What a whole pass considers: every file the source has, and every file
    the store holds passages for that it no longer has.

    The second half is the deletions a whole pass was never told about. It is
    told about no path at all - which is what it makes over a comparison the
    code host could not finish, and over a mark that was lost - so a file
    deleted in between is in no source, and nothing else would ever look at it
    again. Considered, it yields no passages, and what the store held for it
    is forgotten.
    """
    return [*source, *sorted(paths_held(store) - set(source))]


def _bring_one_file_up_to_date(path: str,
                               source: Mapping[str, str],
                               settings: IndexSettings,
                               service_source_paths: tuple[str, ...],
                               store: VectorIndex,
                               embed: Embedder,
                               fits: Fits) -> None:
    """One file, brought to what it now says - including saying nothing.

    A path the source does not have is a deletion - one the pass was told
    about, or one the store still held (`_every_path_in`) - and it reaches here
    as a file that yields no passages. Nothing else would ever forget it: the
    file is gone, so no later source names it.
    """
    held = ids_held_for(store, path)
    wanted = _the_passages_of(path, source, settings, service_source_paths, fits)

    _put_in_what_is_missing(wanted, held, store, embed)
    forget(store, [one for one in held if one not in {candidate.id for candidate in wanted}])


def _the_passages_of(path: str,
                     source: Mapping[str, str],
                     settings: IndexSettings,
                     service_source_paths: tuple[str, ...],
                     fits: Fits) -> list[Candidate]:
    """What this file cuts into now, named and not yet embedded.

    Empty where the file is gone, and empty where it is not the service's own -
    which are different reasons for the same right answer, since neither leaves
    anything that ought to be retrievable.
    """
    said = source.get(path)

    if said is None:
        return []

    return candidates_for(
        {path: said},
        service_source_paths,
        max_lines=settings.repository_index_max_lines,
        overlap=settings.repository_index_chunk_overlap,
        fits=fits
    )


def _put_in_what_is_missing(wanted: list[Candidate],
                            held: set[str],
                            store: VectorIndex,
                            embed: Embedder) -> None:
    """Embeds and stores the passages the store does not already hold.

    The vector's width is read off the vectors rather than configured. It is a
    fact about the model, and a configured copy of it is a second statement of
    the same thing - wrong exactly when somebody swaps the model and forgets.
    """
    points = points_of(wanted, embed, held_ids=frozenset(held))

    if not points:
        return

    store_points(store, points, width=len(points[0].vector))

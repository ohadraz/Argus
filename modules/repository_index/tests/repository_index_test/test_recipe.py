"""What an index of the repository is built with.

Everything the stored passages are derived from apart from the commit: the
repository they are cut from, the model that embedded them, the way a file is cut
(each language's own way included) and the bounds it is cut by, and the directories
that are the service. A change to any one makes other passages, so each has to make
another recipe - one left out is a collection built two ways, answering from both,
and a mark calling it current.
"""

from __future__ import annotations

from dataclasses import replace

import pytest
from argus_testkit import Assertion, Scenario, the_answer_was
from code_reading import every_language
from repository_index.recipe import built_with

SOME_REPOSITORY = "owner/some-service"
ANOTHER_REPOSITORY = "owner/another-service"
SOME_MODEL = "BAAI/bge-small-en-v1.5"
ANOTHER_MODEL = "sentence-transformers/all-MiniLM-L6-v2"
SOME_DIRECTORY = "src/shop"
SOME_SCOPE = (SOME_DIRECTORY,)
A_WIDER_SCOPE = (SOME_DIRECTORY, "src/payments")
# The wider scope again, its directories in the other order and one with a slash at
# its end - the same files, read as the index reads them.
THE_WIDER_SCOPE_WRITTEN_ANOTHER_WAY = ("src/payments/", SOME_DIRECTORY)
SOME_MAX_LINES = 60
OTHER_MAX_LINES = 80
SOME_OVERLAP = 10
OTHER_OVERLAP = 20
SOME_LANGUAGES = every_language()
SOME_LANGUAGE = SOME_LANGUAGES[0]


@pytest.mark.unit
def test_the_same_settings_are_always_the_same_recipe() -> None:
    # The catch-up loop and the read server each work the recipe out for
    # themselves, from the same settings, and have to arrive at one collection.
    Scenario() \
        .when(lambda: built_with(repository=SOME_REPOSITORY,
                                 embedding_model=SOME_MODEL,
                                 service_source_paths=SOME_SCOPE,
                                 max_lines=SOME_MAX_LINES,
                                 overlap=SOME_OVERLAP,
                                 languages=SOME_LANGUAGES)) \
        .then(the_answer_was(_the_recipe_of_some_settings()))


@pytest.mark.unit
def test_another_repository_is_another_recipe() -> None:
    # Two services whose source lies in directories of the same name, in
    # repositories of their own.
    Scenario() \
        .when(lambda: built_with(repository=ANOTHER_REPOSITORY,
                                 embedding_model=SOME_MODEL,
                                 service_source_paths=SOME_SCOPE,
                                 max_lines=SOME_MAX_LINES,
                                 overlap=SOME_OVERLAP,
                                 languages=SOME_LANGUAGES)) \
        .then(_not(_the_recipe_of_some_settings()))


@pytest.mark.unit
def test_a_recipe_says_whose_source_it_is_before_anything_else() -> None:
    # A collection's name keeps only the start of the recipe, and a person who
    # lists them is asking whose each one is.
    Scenario() \
        .when(_the_recipe_of_some_settings) \
        .then(_it_opens_with(SOME_REPOSITORY))


@pytest.mark.unit
def test_another_embedding_model_is_another_recipe() -> None:
    Scenario() \
        .when(lambda: built_with(repository=SOME_REPOSITORY,
                                 embedding_model=ANOTHER_MODEL,
                                 service_source_paths=SOME_SCOPE,
                                 max_lines=SOME_MAX_LINES,
                                 overlap=SOME_OVERLAP,
                                 languages=SOME_LANGUAGES)) \
        .then(_not(_the_recipe_of_some_settings()))


@pytest.mark.unit
def test_cutting_a_file_by_more_lines_is_another_recipe() -> None:
    Scenario() \
        .when(lambda: built_with(repository=SOME_REPOSITORY,
                                 embedding_model=SOME_MODEL,
                                 service_source_paths=SOME_SCOPE,
                                 max_lines=OTHER_MAX_LINES,
                                 overlap=SOME_OVERLAP,
                                 languages=SOME_LANGUAGES)) \
        .then(_not(_the_recipe_of_some_settings()))


@pytest.mark.unit
def test_repeating_more_of_each_window_is_another_recipe() -> None:
    Scenario() \
        .when(lambda: built_with(repository=SOME_REPOSITORY,
                                 embedding_model=SOME_MODEL,
                                 service_source_paths=SOME_SCOPE,
                                 max_lines=SOME_MAX_LINES,
                                 overlap=OTHER_OVERLAP,
                                 languages=SOME_LANGUAGES)) \
        .then(_not(_the_recipe_of_some_settings()))


@pytest.mark.unit
def test_a_wider_scope_is_another_recipe() -> None:
    # Left out, a wider scope would find the index current, and the files it
    # brought in would be cut only as each one next changed.
    Scenario() \
        .when(lambda: built_with(repository=SOME_REPOSITORY,
                                 embedding_model=SOME_MODEL,
                                 service_source_paths=A_WIDER_SCOPE,
                                 max_lines=SOME_MAX_LINES,
                                 overlap=SOME_OVERLAP,
                                 languages=SOME_LANGUAGES)) \
        .then(_not(_the_recipe_of_some_settings()))


@pytest.mark.unit
def test_the_same_scope_written_in_another_order_is_the_same_recipe() -> None:
    # Spelled as written, it would be another collection, and a whole index
    # built again for the same files.
    Scenario() \
        .when(lambda: built_with(repository=SOME_REPOSITORY,
                                 embedding_model=SOME_MODEL,
                                 service_source_paths=THE_WIDER_SCOPE_WRITTEN_ANOTHER_WAY,
                                 max_lines=SOME_MAX_LINES,
                                 overlap=SOME_OVERLAP,
                                 languages=SOME_LANGUAGES)) \
        .then(the_answer_was(built_with(repository=SOME_REPOSITORY,
                                        embedding_model=SOME_MODEL,
                                        service_source_paths=A_WIDER_SCOPE,
                                        max_lines=SOME_MAX_LINES,
                                        overlap=SOME_OVERLAP,
                                        languages=SOME_LANGUAGES)))


@pytest.mark.unit
def test_passages_cut_to_the_embedders_window_are_another_recipe_than_classes_cut_whole() -> None:
    # The recipe as it was spelled while a class was one passage and nothing
    # was cut to fit the embedder. Asked of the same settings and matched, an
    # index built that way would read as current, and every class and long
    # function would go on being answered from passages the embedder read only
    # the start of.
    the_recipe_of_a_whole_class_cut = (
        f"{SOME_REPOSITORY} {SOME_MODEL} lines={SOME_MAX_LINES} overlap={SOME_OVERLAP} "
        f"scope={SOME_DIRECTORY}"
    )

    Scenario() \
        .when(lambda: built_with(repository=SOME_REPOSITORY,
                                 embedding_model=SOME_MODEL,
                                 service_source_paths=SOME_SCOPE,
                                 max_lines=SOME_MAX_LINES,
                                 overlap=SOME_OVERLAP,
                                 languages=SOME_LANGUAGES)) \
        .then(_not(the_recipe_of_a_whole_class_cut))


@pytest.mark.unit
def test_a_language_cut_another_way_is_another_recipe() -> None:
    # Where a definition begins and ends is the language's to say, so nothing here would
    # change with it, and the index would answer from passages cut both ways.
    Scenario() \
        .given(cut_another_way := replace(SOME_LANGUAGE, cut=SOME_LANGUAGE.cut + 1)) \
        .when(lambda: built_with(repository=SOME_REPOSITORY,
                                 embedding_model=SOME_MODEL,
                                 service_source_paths=SOME_SCOPE,
                                 max_lines=SOME_MAX_LINES,
                                 overlap=SOME_OVERLAP,
                                 languages=[cut_another_way])) \
        .then(_not(_the_recipe_of_some_settings()))


@pytest.mark.unit
def test_a_language_cut_as_it_was_at_first_is_not_named() -> None:
    # Every index kept today was built before a language said its version. Named, it
    # would be another recipe, and each of them built again for nothing.
    Scenario() \
        .when(_the_recipe_of_some_settings) \
        .then(the_answer_was(
            f"{SOME_REPOSITORY} {SOME_MODEL} cut=3 lines={SOME_MAX_LINES} "
            f"overlap={SOME_OVERLAP} scope={SOME_DIRECTORY}"
        ))


def _the_recipe_of_some_settings() -> str:
    """What the settings every case varies one of from make, to compare with."""
    return built_with(repository=SOME_REPOSITORY,
                      embedding_model=SOME_MODEL,
                      service_source_paths=SOME_SCOPE,
                      max_lines=SOME_MAX_LINES,
                      overlap=SOME_OVERLAP,
                      languages=SOME_LANGUAGES)


def _it_opens_with(opening: str) -> Assertion[str]:
    def assertion(recipe: str) -> bool:
        if not recipe.startswith(f"{opening} "):
            raise AssertionError(f"Expected a recipe that opens with [{opening}], got [{recipe}].")

        return True

    return assertion


def _not(other: str) -> Assertion[str]:
    def assertion(recipe: str) -> bool:
        if recipe == other:
            raise AssertionError(f"Expected a recipe other than [{other}], got the same.")

        return True

    return assertion

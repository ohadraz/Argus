"""A similarity floor is one embedding model's, so a process that would search by
another model's is refused as it starts.

Held to the two settings classes a process searches by, since what is asked of them
is by the names of their fields.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Final

import pytest
from apps.starting.floors import the_floor_is_its_models
from argus_testkit import (
    Scenario,
    all_of,
    an_error_was_raised,
    as_handed,
    attempting,
    the_answer_was,
    the_error_mentioned,
)
from core import DeclaredSettings
from incident_memory import IncidentMemorySettings
from repository_index import IndexSettings

ANOTHER_MODEL = "kuki/another-embedding-model"
THE_INDEXS_FLOOR: Final = as_handed(IndexSettings)().repository_index_similarity_floor
THE_MEMORYS_FLOOR: Final = as_handed(IncidentMemorySettings)().incident_memory_similarity_floor
STARTS = None


def _of_the_index(settings: DeclaredSettings) -> None:
    the_floor_is_its_models(settings, model="repository_index_embedding_model",
                            floor="repository_index_similarity_floor")


def _of_the_memory(settings: DeclaredSettings) -> None:
    the_floor_is_its_models(settings, model="incident_memory_embedding_model",
                            floor="incident_memory_similarity_floor")


@pytest.mark.unit
@pytest.mark.parametrize(("settings", "asked", "the_settings_to_set"), [
    pytest.param(lambda: as_handed(IndexSettings)(repository_index_embedding_model=ANOTHER_MODEL),
                 _of_the_index, "REPOSITORY_INDEX_SIMILARITY_FLOOR", id="the-index"),
    pytest.param(
        lambda: as_handed(IncidentMemorySettings)(incident_memory_embedding_model=ANOTHER_MODEL),
        _of_the_memory, "INCIDENT_MEMORY_SIMILARITY_FLOOR", id="the-memory")
])
def test_another_model_under_a_floor_nobody_set_is_refused_naming_what_to_set(
        settings: Callable[[], DeclaredSettings],
        asked: Callable[[DeclaredSettings], None],
        the_settings_to_set: str) -> None:
    # Started, what the new model really finds may be refused by a figure measured
    # for the old one, and an empty answer looks like nothing being there.
    Scenario() \
        .given(a_deployment := settings()) \
        .when(attempting(lambda: asked(a_deployment))) \
        .then(all_of(
            an_error_was_raised(ValueError),
            the_error_mentioned(f"[{ANOTHER_MODEL}]"),
            the_error_mentioned(the_settings_to_set)
        ))


@pytest.mark.unit
@pytest.mark.parametrize(("settings", "asked"), [
    pytest.param(lambda: as_handed(IndexSettings)(), _of_the_index, id="the-index"),
    pytest.param(lambda: as_handed(IncidentMemorySettings)(), _of_the_memory, id="the-memory")
])
def test_the_model_a_floor_was_measured_for_starts(
        settings: Callable[[], DeclaredSettings],
        asked: Callable[[DeclaredSettings], None]) -> None:
    Scenario() \
        .given(a_deployment := settings()) \
        .when(lambda: asked(a_deployment)) \
        .then(the_answer_was(STARTS))


@pytest.mark.unit
@pytest.mark.parametrize(("settings", "asked"), [
    pytest.param(lambda: as_handed(IndexSettings)(
        repository_index_embedding_model=ANOTHER_MODEL,
        repository_index_similarity_floor=THE_INDEXS_FLOOR
    ), _of_the_index, id="the-index"),
    pytest.param(lambda: as_handed(IncidentMemorySettings)(
        incident_memory_embedding_model=ANOTHER_MODEL,
        incident_memory_similarity_floor=THE_MEMORYS_FLOOR
    ), _of_the_memory, id="the-memory")
])
def test_another_model_beside_a_floor_somebody_set_starts_whatever_the_figure(
        settings: Callable[[], DeclaredSettings],
        asked: Callable[[DeclaredSettings], None]) -> None:
    # The same figure is accepted: whoever set it says it holds for that model.
    Scenario() \
        .given(a_deployment := settings()) \
        .when(lambda: asked(a_deployment)) \
        .then(the_answer_was(STARTS))

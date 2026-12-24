"""Which of a repository's files are the service, and which are around it.

A deployment points Argus at a repository and says which directories of it hold
the service - its source, its tests, and the configuration it is deployed and
observed with. Everything else is scenery - a scenario harness, somebody's
notebook - and reading it is worse than not reading it: the
demo repository ships the shop beside the rig that stages incidents against it,
and an agent that reads the rig is reading how its own incidents are made.

The rule lives beside the declaration because two modules ask it and must agree.
The substring channel skips a file it will not match against, and the index skips
the same file rather than embedding it; the two answering differently would make
what a model can find depend on which tool it happened to reach for.

It takes the directories alone, rather than `TargetRepository` whole: the scope is
the one field a caller of this needs, and the index is handed that field and
nothing else of the repository.
"""

from __future__ import annotations

from typing import Final

from target_repository.paths import SEPARATOR, is_spelled_as_no_path_is

# What a pattern asks for several names with. A directory is matched by its own
# name and not as a pattern, so one holding either names nothing.
_WILDCARDS: Final = ("*", "?")


def belongs_to_the_service(path: str, source_paths: tuple[str, ...]) -> bool:
    """Whether this path is part of the service, as the deployment says.

    A file is the service's where it is in one of the directories, at whatever
    depth. In the directory, and not merely spelled like it: a service in
    `services/pay` is not the one beside it in `services/payments`.

    No directory at all admits everything rather than nothing. A deployment that
    scoped nothing has a repository that is all service, and answering it with
    no files at all would report an empty repository - which is a different
    thing from a repository with nothing in scope, and the wrong one.
    """
    scoped = the_prefixes_of(source_paths)

    return not scoped or path.startswith(scoped)


def the_prefixes_of(source_paths: tuple[str, ...]) -> tuple[str, ...]:
    """What the path of every file in one of these directories begins with, as
    `belongs_to_the_service` matches them.

    For a caller that asks a store to do the matching rather than doing it
    itself: the index is searched inside the scope, and the scope it is searched
    inside has to be read exactly as this module reads it. Empty where nothing is
    scoped, which admits everything.
    """
    return tuple(f"{directory}{SEPARATOR}" for directory in the_directories_of(source_paths))


def the_directories_of(source_paths: tuple[str, ...]) -> tuple[str, ...]:
    """These directories, each spelled one way: with no slash at its end, which a
    directory may be written with and means nothing by.

    For a caller that names something after the scope, and would otherwise name
    one scope twice.
    """
    return tuple(directory.removesuffix(SEPARATOR) for directory in source_paths)


def refuse_a_directory_nothing_is_in(directory: str) -> None:
    """Raises `ValueError` where `directory`, from a repository's root, is one no
    file could be in: blank, with a space at either end, with a part no path has
    (`/src`, `./src`), divided by a backslash, or with a wildcard, which is no part of
    a directory's name here. A slash at its end is fine, and so is a bracket: a
    directory may be named with one (`app/[slug]`)."""
    if (is_spelled_as_no_path_is(directory.removesuffix(SEPARATOR))
            or any(wildcard in directory for wildcard in _WILDCARDS)):
        raise ValueError(f"no file in a repository could be in the directory [{directory}]")

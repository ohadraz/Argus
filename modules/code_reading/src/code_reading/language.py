"""What a language is to whoever reads code here: its name, what it can be asked,
and the values it answers with.

Every role is required, since every language here answers them all. One that
answered only some would make the others optional, and mypy would then name each
caller that has to do without.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class Definition:
    """One definition of a file - a function or a class, what is written above it to
    register it included - and the definitions it is read as holding.

    `name` is qualified by what it is defined in (`SpendSummary.total`). Lines are
    1-based and inclusive at both ends. The signature is `first_line` through
    `signature_last_line`: everything before the body, or the whole of its first line
    where the body shares it. `within` is empty for a definition read as one piece,
    whatever it defines inside itself."""

    name: str
    first_line: int
    last_line: int
    signature_last_line: int
    within: tuple[Definition, ...] = ()


@dataclass(frozen=True)
class Use:
    """One line outside a patch that uses something the patch changes.

    `name` is what it uses: a field the patch's changed code now writes, or a
    definition the patch changes - a function, a class's property or field, a module's
    constant. `function` is the function the line
    sits in, `None` where it sits in none, and `does` what the line does with it.
    `set_against_a_call` is whether the line checks what it uses against a function
    of its own file: compares the two, or subtracts one from the other."""

    name: str
    path: str
    line: int
    function: str | None
    does: str
    set_against_a_call: bool = False


@dataclass(frozen=True)
class Definitions:
    """What a file defines, asked with its text and answered `None` where the text
    cannot be read.

    Two questions, because they mean two things by a definition: `directly_in` those
    a file is cut at, and `named_in` the name of every function and class at whatever
    depth, once each."""

    directly_in: Callable[[str], list[Definition] | None]
    named_in: Callable[[str], list[str] | None]


@dataclass(frozen=True)
class Content:
    """What the text written for a file is: source of the language at all, and a word
    standing in for the file rather than the file. Text that is not source is no
    placeholder."""

    is_source: Callable[[str], bool]
    is_a_placeholder: Callable[[str], bool]


class WhatItLost(Protocol):
    """What the file `held` at `path` no longer holds as `sent`, each as it is said
    to a reader - empty where it lost nothing, `None` where either text cannot be
    read. `is_a_test` is whether the file is one of the repository's tests, which is
    held to how many tests it has."""

    def __call__(self, path: str, *, held: str, sent: str,
                 is_a_test: bool) -> list[str] | None: ...


class UsesOutside(Protocol):
    """Every use, in the files of `source` that `patch` does not touch, of what it
    changes in the ones it replaces.

    Both are the language's own files alone, by path. `is_a_test` says which are the
    repository's tests, whose keywords write no field. A file that cannot be read is
    passed over: it says nothing anybody could be wrong about."""

    def __call__(self, source: Mapping[str, str], patch: Mapping[str, str],
                 is_a_test: Callable[[str], bool], /) -> list[Use]: ...


@dataclass(frozen=True)
class Language:
    """A language code is read in: the name a reader knows it by, and its roles.

    `cut` is the version of where it says a file's definitions begin and end, raised by
    any change to that: passages kept from before are cut elsewhere, and whoever keeps
    them has to cut them again."""

    name: str
    cut: int
    definitions: Definitions
    content: Content
    what_it_lost: WhatItLost
    uses_outside: UsesOutside

"""Cutting a file into the pieces that get embedded.

A chunk is what retrieval hands back, so it has to be a thing a reader
recognises. Forty arbitrary lines starting mid-function is a passage nobody can
act on; one function, whole, with the lines it occupies, is an address and an
answer at once.

Python is cut at its own boundaries because the language already says where
they are - a class into its methods, since one class with all of them is a
passage longer than the embedder reads. Everything else is cut into overlapping
windows, which is a worse answer and the only one available for a file whose
structure this module cannot read - and an unparseable `.py` is exactly that
case wearing a misleading suffix, so it falls back rather than raising.

Every passage fits the embedder's window. One that does not is cut into windows
that do, each after the first carrying its definition's signature in what is
embedded - never in its text, so the lines it says it spans are the lines it
holds. What is embedded opens with the path and the definition's name, because
the words a reader searches with are often in neither the body nor its
comments.

Line numbers are 1-based and inclusive at both ends, matching what
`search_repository` already reports. Two channels that disagree about what line
7 means would send the same model to two different places.
"""

from __future__ import annotations

import logging
from math import ceil

import pytest
from argus_testkit import Assertion, Scenario, all_of, one_record_was_logged, the_answer_was
from repository_index.chunking import Chunk, chunks_of, the_text_embedded

from repository_index_test.framework.builders import everything_fits, fits_in, fits_in_weighing

SOME_PATH = "src/io_shop/spend_summary.py"
SOME_TEXT_PATH = "README.md"


# Required by every call here and asserted by none of them: these cases cut
# Python at its own definitions, which the window bounds do not govern. The
# cases that do assert on them name their own numbers, on the spot.
DONT_CARE_MAX_LINES = 60
DONT_CARE_OVERLAP = 10

# What a heading takes of the embedder's window, in the lines `_fits_in` counts:
# the path and the name, on one line.
THE_HEADING_LINES = 1


@pytest.mark.unit
def test_each_top_level_function_becomes_its_own_chunk() -> None:
    the_first_functions_first_line = 1
    the_first_functions_last_line = 2
    the_second_functions_first_line = 5
    the_second_functions_last_line = 6

    Scenario() \
        .given(
            some_source := "\n".join([
                "def first() -> None:",          # 1 (`the_first_functions_first_line`)
                "    return None",               # 2 (`the_first_functions_last_line`)
                "",                              # 3
                "",                              # 4
                "def second() -> None:",         # 5 (`the_second_functions_first_line`)
                "    return None"                # 6 (`the_second_functions_last_line`)
            ])
        ) \
        .when(lambda: chunks_of(
            SOME_PATH, some_source,
            max_lines=DONT_CARE_MAX_LINES, overlap=DONT_CARE_OVERLAP, fits=everything_fits()
        )) \
        .then(
            all_of(
                _a_chunk_spanning(the_first_functions_first_line,
                                  the_first_functions_last_line),
                _a_chunk_spanning(the_second_functions_first_line,
                                  the_second_functions_last_line),
                _every_chunk_names(SOME_PATH)
            )
        )


@pytest.mark.unit
def test_each_method_of_a_class_becomes_its_own_chunk() -> None:
    # One class with every method in it is a passage longer than the embedder
    # reads, and what it does not read is never found. The class line stays a
    # passage of its own, as a module's remainder does.
    the_class_line = 1
    the_first_methods_first_line = 2
    the_first_methods_last_line = 3
    the_second_methods_first_line = 5
    the_second_methods_last_line = 6

    Scenario() \
        .given(
            some_source := "\n".join([
                "class Summary:",                # 1 (`the_class_line`)
                "    def total(self) -> int:",   # 2 (`the_first_methods_first_line`)
                "        return 0",              # 3 (`the_first_methods_last_line`)
                "",                              # 4
                "    def count(self) -> int:",   # 5 (`the_second_methods_first_line`)
                "        return 0"               # 6 (`the_second_methods_last_line`)
            ])
        ) \
        .when(lambda: chunks_of(
            SOME_PATH, some_source,
            max_lines=DONT_CARE_MAX_LINES, overlap=DONT_CARE_OVERLAP, fits=everything_fits()
        )) \
        .then(
            all_of(
                _a_chunk_named("Summary", the_class_line, the_class_line),
                _a_chunk_named("Summary.total", the_first_methods_first_line,
                               the_first_methods_last_line),
                _a_chunk_named("Summary.count", the_second_methods_first_line,
                               the_second_methods_last_line),
                _exactly_this_many_chunks(3)
            )
        )


@pytest.mark.unit
def test_a_class_inside_a_class_is_cut_into_its_methods_too() -> None:
    the_outer_class_line = 1
    the_inner_class_line = 2
    the_methods_first_line = 3
    the_methods_last_line = 4

    Scenario() \
        .given(
            some_source := "\n".join([
                "class Outer:",                          # 1 (`the_outer_class_line`)
                "    class Inner:",                      # 2 (`the_inner_class_line`)
                "        def method(self) -> None:",     # 3 (`the_methods_first_line`)
                "            return None"                # 4 (`the_methods_last_line`)
            ])
        ) \
        .when(lambda: chunks_of(
            SOME_PATH, some_source,
            max_lines=DONT_CARE_MAX_LINES, overlap=DONT_CARE_OVERLAP, fits=everything_fits()
        )) \
        .then(
            all_of(
                _a_chunk_named("Outer", the_outer_class_line, the_outer_class_line),
                _a_chunk_named("Outer.Inner", the_inner_class_line, the_inner_class_line),
                _a_chunk_named("Outer.Inner.method", the_methods_first_line,
                               the_methods_last_line),
                _exactly_this_many_chunks(3)
            )
        )


@pytest.mark.unit
def test_a_function_defined_inside_a_function_stays_inside_it() -> None:
    # The inner one is part of what the outer one does, and read alone it is
    # a helper with no caller.
    the_outer_functions_first_line = 1
    the_outer_functions_last_line = 4

    Scenario() \
        .given(
            some_source := "\n".join([
                "def outer() -> None:",          # 1 (`the_outer_functions_first_line`)
                "    def inner() -> None:",      # 2
                "        return None",           # 3
                "    return inner()"             # 4 (`the_outer_functions_last_line`)
            ])
        ) \
        .when(lambda: chunks_of(
            SOME_PATH, some_source,
            max_lines=DONT_CARE_MAX_LINES, overlap=DONT_CARE_OVERLAP, fits=everything_fits()
        )) \
        .then(
            all_of(
                _a_chunk_named("outer", the_outer_functions_first_line,
                               the_outer_functions_last_line),
                _exactly_this_many_chunks(1)
            )
        )


@pytest.mark.unit
def test_a_decorated_function_keeps_its_decorators() -> None:
    # `ast` puts a function's `lineno` on the `def`, so the obvious reading
    # silently drops the decorator - and a route or a fixture cut away from
    # what registers it is a passage that no longer says what it is for.
    some_function_decorator_1 = "@app.get(SUMMARY_ROUTE)"
    some_function_decorator_2 = "@traced"
    the_decorators_first_line = 1
    the_functions_last_line = 4

    Scenario() \
        .given(
            some_source := "\n".join([
                some_function_decorator_1,     # 1 (`the_decorators_first_line`)
                some_function_decorator_2,     # 2
                "def summary() -> None:",      # 3
                "    return None"              # 4 (`the_functions_last_line`)
            ])
        ) \
        .when(lambda: chunks_of(
            SOME_PATH, some_source,
            max_lines=DONT_CARE_MAX_LINES, overlap=DONT_CARE_OVERLAP, fits=everything_fits()
        )) \
        .then(
            all_of(
                _a_chunk_spanning(the_decorators_first_line,
                                  the_functions_last_line),
                _a_chunk_containing(some_function_decorator_1)
            )
        )


@pytest.mark.unit
def test_a_decorated_method_keeps_its_decorators() -> None:
    # The same rule one level down: a property cut away from `@property` reads
    # as a method somebody calls.
    some_method_decorator = "    @property"
    the_decorators_line = 2
    the_methods_last_line = 4

    Scenario() \
        .given(
            some_source := "\n".join([
                "class Summary:",                 # 1
                some_method_decorator,            # 2 (`the_decorators_line`)
                "    def total(self) -> int:",    # 3
                "        return 0"                # 4 (`the_methods_last_line`)
            ])
        ) \
        .when(lambda: chunks_of(
            SOME_PATH, some_source,
            max_lines=DONT_CARE_MAX_LINES, overlap=DONT_CARE_OVERLAP, fits=everything_fits()
        )) \
        .then(_a_chunk_named("Summary.total", the_decorators_line, the_methods_last_line))


@pytest.mark.unit
def test_what_is_left_at_module_level_is_a_chunk_of_its_own() -> None:
    # The imports and the constants. Dropping them loses the flag names and the
    # configuration a module is built from, which is often the very thing the
    # investigation named.
    some_import_line = "from io_shop import flags"
    some_module_level_constant = "SPEND_SUMMARY = flags.SPEND"
    the_functions_first_line = 6
    the_functions_last_line = 7

    Scenario() \
        .given(
            some_source := "\n".join([
                some_import_line,                # 1
                "",                              # 2
                some_module_level_constant,      # 3
                "",                              # 4
                "",                              # 5
                "def summary() -> None:",        # 6 (`the_functions_first_line`)
                "    return None"                # 7 (`the_functions_last_line`)
            ])
        ) \
        .when(lambda: chunks_of(
            SOME_PATH, some_source,
            max_lines=DONT_CARE_MAX_LINES, overlap=DONT_CARE_OVERLAP, fits=everything_fits()
        )) \
        .then(
            all_of(
                _a_chunk_containing(some_module_level_constant),
                _a_chunk_spanning(the_functions_first_line, the_functions_last_line)
            )
        )


@pytest.mark.unit
def test_what_is_left_at_module_level_has_no_name() -> None:
    # It is no one definition, and a name borrowed from the nearest one would
    # head the imports with a function they are not part of.
    the_import_line = 1

    Scenario() \
        .given(
            some_source := "\n".join([
                "from io_shop import flags",     # 1 (`the_import_line`)
                "def summary() -> None:",        # 2
                "    return None"                # 3
            ])
        ) \
        .when(lambda: chunks_of(
            SOME_PATH, some_source,
            max_lines=DONT_CARE_MAX_LINES, overlap=DONT_CARE_OVERLAP, fits=everything_fits()
        )) \
        .then(_a_chunk_named("", the_import_line, the_import_line))


@pytest.mark.unit
def test_a_definition_too_long_for_the_embedder_is_cut_into_windows_that_fit() -> None:
    # The embedder reads so far and drops the rest without a word, so the end
    # of a long function - often where it returns the wrong figure - was never
    # findable. Each window after the first carries the signature in what is
    # embedded, so it takes that much less of the body.
    the_signature = [
        "def long_one(",                     # 1
        "        count: int) -> int:"        # 2
    ]
    some_source = "\n".join([
        *the_signature,                      # 1-2
        "    first = count",                 # 3
        "    second = first",                # 4 (`the_first_windows_last_line`)
        "    third = second",                # 5 (`the_second_windows_first_line`)
        "    fourth = third",                # 6 (`the_second_windows_last_line`)
        "    fifth = fourth",                # 7 (`the_third_windows_first_line`)
        "    return fifth"                   # 8 (`the_last_line`)
    ])
    the_first_line = 1
    the_last_line = 8
    some_window_in_lines = 5
    no_overlap = 0
    the_first_windows_room = some_window_in_lines - THE_HEADING_LINES
    a_later_windows_room = some_window_in_lines - THE_HEADING_LINES - len(the_signature)
    the_first_windows_last_line = the_first_line + the_first_windows_room - 1
    the_second_windows_first_line = the_first_windows_last_line + 1
    the_second_windows_last_line = the_second_windows_first_line + a_later_windows_room - 1
    the_third_windows_first_line = the_second_windows_last_line + 1

    Scenario() \
        .given(the_window := fits_in(some_window_in_lines)) \
        .when(lambda: chunks_of(
            SOME_PATH, some_source,
            max_lines=DONT_CARE_MAX_LINES, overlap=no_overlap, fits=the_window
        )) \
        .then(
            all_of(
                _a_chunk_named("long_one", the_first_line, the_first_windows_last_line),
                _a_chunk_named("long_one", the_second_windows_first_line,
                               the_second_windows_last_line),
                _a_chunk_named("long_one", the_third_windows_first_line, the_last_line),
                _no_chunk_spanning(the_first_line, the_last_line),
                _every_chunk_embeds_within(some_window_in_lines),
                _exactly_this_many_chunks(3)
            )
        )


@pytest.mark.unit
def test_a_window_after_the_first_carries_the_signature_in_what_is_embedded_alone() -> None:
    # In what is embedded, so the window is found as part of the function it
    # is; not in its text, so the lines it says it spans are the lines it holds.
    # The signature as the parser bounds it - its decorators through the line
    # before the body - since a signature spread over lines ends at no one
    # spelling a scan could look for.
    the_signature = [
        "@traced",                           # 1
        "def long_one(",                     # 2
        "        count: int) -> int:"        # 3
    ]
    the_second_windows_lines = [
        "    third = second",                # 6 (`the_second_windows_first_line`)
        "    fourth = third"                 # 7 (`the_second_windows_last_line`)
    ]
    some_source = "\n".join([
        *the_signature,                      # 1-3
        "    first = count",                 # 4
        "    second = first",                # 5
        *the_second_windows_lines,           # 6-7
        "    return fourth"                  # 8
    ])
    some_window_in_lines = 6
    no_overlap = 0
    the_first_windows_room = some_window_in_lines - THE_HEADING_LINES
    a_later_windows_room = some_window_in_lines - THE_HEADING_LINES - len(the_signature)
    the_second_windows_first_line = 1 + the_first_windows_room
    the_second_windows_last_line = the_second_windows_first_line + a_later_windows_room - 1

    Scenario() \
        .given(the_window := fits_in(some_window_in_lines)) \
        .when(lambda: chunks_of(
            SOME_PATH, some_source,
            max_lines=DONT_CARE_MAX_LINES, overlap=no_overlap, fits=the_window
        )) \
        .then(
            all_of(
                _the_chunk_spanning_holds(the_second_windows_first_line,
                                          the_second_windows_last_line,
                                          "\n".join(the_second_windows_lines)),
                _the_chunk_spanning_embeds(the_second_windows_first_line,
                                           the_second_windows_last_line,
                                           "\n".join([f"{SOME_PATH} :: long_one",
                                                      *the_signature,
                                                      *the_second_windows_lines]))
            )
        )


@pytest.mark.unit
def test_a_window_after_the_first_of_a_long_class_body_carries_the_class_line() -> None:
    # What is left of a class - its attributes, a table of constants - can be
    # as long as a function, and a window of it is found as part of the class
    # by the class line, which is its signature.
    the_class_line = "class Limits:"
    the_second_windows_lines = [
        "    THIRD = 3",                     # 4 (`the_second_windows_first_line`)
        "    FOURTH = 4"                     # 5 (`the_second_windows_last_line`)
    ]
    some_source = "\n".join([
        the_class_line,                      # 1
        "    FIRST = 1",                     # 2
        "    SECOND = 2",                    # 3
        *the_second_windows_lines            # 4-5
    ])
    some_window_in_lines = 4
    no_overlap = 0
    the_first_windows_room = some_window_in_lines - THE_HEADING_LINES
    the_second_windows_first_line = 1 + the_first_windows_room
    the_second_windows_last_line = len(some_source.splitlines())

    Scenario() \
        .given(the_window := fits_in(some_window_in_lines)) \
        .when(lambda: chunks_of(
            SOME_PATH, some_source,
            max_lines=DONT_CARE_MAX_LINES, overlap=no_overlap, fits=the_window
        )) \
        .then(
            _the_chunk_spanning_embeds(the_second_windows_first_line,
                                       the_second_windows_last_line,
                                       "\n".join([f"{SOME_PATH} :: Limits",
                                                  the_class_line,
                                                  *the_second_windows_lines]))
        )


@pytest.mark.unit
def test_a_class_whose_first_method_is_decorated_carries_its_class_line_alone() -> None:
    # A class's body opens at its first statement's first line, decorators
    # included. Read from the `def` instead, the class's signature would take
    # the `@property` above it, and every later passage of the class would be
    # embedded as though it were that property.
    the_class_line = "class Spend:"
    the_attribute_line = "    LIMIT = 3"
    the_attribute_line_number = 5

    Scenario() \
        .given(
            some_source := "\n".join([
                the_class_line,                  # 1
                "    @property",                 # 2
                "    def total(self) -> int:",   # 3
                "        return 0",              # 4
                the_attribute_line               # 5 (`the_attribute_line_number`)
            ])
        ) \
        .when(lambda: chunks_of(
            SOME_PATH, some_source,
            max_lines=DONT_CARE_MAX_LINES, overlap=DONT_CARE_OVERLAP, fits=everything_fits()
        )) \
        .then(
            _the_chunk_spanning_embeds(the_attribute_line_number, the_attribute_line_number,
                                       "\n".join([f"{SOME_PATH} :: Spend",
                                                  the_class_line,
                                                  the_attribute_line]))
        )


@pytest.mark.unit
def test_a_signature_that_leaves_no_room_for_a_line_is_not_carried() -> None:
    # Carried, it would leave every later window a line the embedder reads only
    # as far as the signature - the body never read. Without it, a later window
    # is headed by the path and the name alone, and read whole.
    the_signature = [
        "def long_one(",                     # 1
        "        first: int,",               # 2
        "        second: int) -> int:"       # 3
    ]
    the_second_windows_lines = [
        "    third = first",                 # 4 (`the_second_windows_first_line`)
        "    fourth = second",               # 5
        "    fifth = third"                  # 6 (`the_second_windows_last_line`)
    ]
    some_source = "\n".join([
        *the_signature,                      # 1-3
        *the_second_windows_lines,           # 4-6
        "    return fifth"                   # 7
    ])
    a_window_the_heading_and_signature_fill = THE_HEADING_LINES + len(the_signature)
    no_overlap = 0
    the_second_windows_first_line = len(the_signature) + 1
    the_second_windows_last_line = len(the_signature) + len(the_second_windows_lines)

    Scenario() \
        .given(the_window := fits_in(a_window_the_heading_and_signature_fill)) \
        .when(lambda: chunks_of(
            SOME_PATH, some_source,
            max_lines=DONT_CARE_MAX_LINES, overlap=no_overlap, fits=the_window
        )) \
        .then(
            _the_chunk_spanning_embeds(the_second_windows_first_line,
                                       the_second_windows_last_line,
                                       "\n".join([f"{SOME_PATH} :: long_one",
                                                  *the_second_windows_lines]))
        )


@pytest.mark.unit
def test_what_is_left_at_module_level_stops_where_a_class_begins() -> None:
    # Once a class is cut into its methods, its own line is no longer covered
    # by any definition - and a run that went on through it would hold the
    # imports and the class line as one passage with two owners.
    the_import_line = 1
    the_class_line = 2

    Scenario() \
        .given(
            some_source := "\n".join([
                "from io_shop import flags",     # 1 (`the_import_line`)
                "class Summary:",                # 2 (`the_class_line`)
                "    def total(self) -> int:",   # 3
                "        return 0"               # 4
            ])
        ) \
        .when(lambda: chunks_of(
            SOME_PATH, some_source,
            max_lines=DONT_CARE_MAX_LINES, overlap=DONT_CARE_OVERLAP, fits=everything_fits()
        )) \
        .then(
            all_of(
                _a_chunk_named("", the_import_line, the_import_line),
                _a_chunk_named("Summary", the_class_line, the_class_line)
            )
        )


@pytest.mark.unit
def test_what_is_left_of_a_class_stops_where_the_class_ends() -> None:
    # The other direction: an attribute after the class's last method and the
    # module's code after the class are two passages, each named for its own
    # scope.
    the_class_line = 1
    the_class_attribute_line = 4
    the_module_constant_line = 5

    Scenario() \
        .given(
            some_source := "\n".join([
                "class Summary:",                # 1 (`the_class_line`)
                "    def total(self) -> int:",   # 2
                "        return 0",              # 3
                "    LIMIT = 3",                 # 4 (`the_class_attribute_line`)
                "SPEND = 1"                      # 5 (`the_module_constant_line`)
            ])
        ) \
        .when(lambda: chunks_of(
            SOME_PATH, some_source,
            max_lines=DONT_CARE_MAX_LINES, overlap=DONT_CARE_OVERLAP, fits=everything_fits()
        )) \
        .then(
            all_of(
                _a_chunk_named("Summary", the_class_line, the_class_line),
                _a_chunk_named("Summary", the_class_attribute_line, the_class_attribute_line),
                _a_chunk_named("", the_module_constant_line, the_module_constant_line)
            )
        )


@pytest.mark.unit
def test_windows_of_a_long_definition_overlap_as_the_fallback_windows_do() -> None:
    # The overlap is what keeps a fault straddling a cut whole inside one
    # passage, and a cut inside a function is no less arbitrary than one
    # inside a file nothing here can read.
    some_source = "\n".join([
        "def long_one(",                     # 1 (`the_first_line`)
        "        count: int) -> int:",       # 2
        "    first = count",                 # 3
        "    second = first",                # 4
        "    third = second",                # 5 (first window's last, second's first)
        "    fourth = third",                # 6
        "    fifth = fourth",                # 7 (second window's last, third's first)
        "    return fifth"                   # 8 (`the_last_line`)
    ])
    the_signature_lines = 2
    the_first_line = 1
    the_last_line = 8
    some_window_in_lines = 6
    some_overlap = 1
    the_first_windows_room = some_window_in_lines - THE_HEADING_LINES
    a_later_windows_room = some_window_in_lines - THE_HEADING_LINES - the_signature_lines
    the_first_windows_last_line = the_first_line + the_first_windows_room - 1
    the_second_windows_first_line = the_first_windows_last_line - some_overlap + 1
    the_second_windows_last_line = the_second_windows_first_line + a_later_windows_room - 1
    the_third_windows_first_line = the_second_windows_last_line - some_overlap + 1

    Scenario() \
        .given(the_window := fits_in(some_window_in_lines)) \
        .when(lambda: chunks_of(
            SOME_PATH, some_source,
            max_lines=DONT_CARE_MAX_LINES, overlap=some_overlap, fits=the_window
        )) \
        .then(
            all_of(
                _a_chunk_spanning(the_first_line, the_first_windows_last_line),
                _a_chunk_spanning(the_second_windows_first_line, the_second_windows_last_line),
                _a_chunk_spanning(the_third_windows_first_line, the_last_line),
                _exactly_this_many_chunks(3)
            )
        )


@pytest.mark.unit
def test_a_window_ends_where_the_embedder_stops_reading_when_that_comes_before_its_lines() -> None:
    # The fallback's bound is lines, and lines say nothing about tokens: sixty
    # lines of a lock file are far past what the embedder reads. One cut, ended
    # by whichever bound comes first - and a file nothing here parses has no
    # signature to carry, so a later window is headed by the path alone.
    the_second_windows_lines = [
        "four",     # 4 (`the_second_windows_first_line`)
        "five",     # 5
        "six"       # 6 (`the_last_line`)
    ]
    some_lines = [
        "one",      # 1 (`the_first_line`)
        "two",      # 2
        "three",    # 3 (`the_first_windows_last_line`)
        *the_second_windows_lines   # 4-6
    ]
    the_first_line = 1
    the_last_line = 6
    a_window_as_long_as_the_file = len(some_lines)
    no_overlap = 0
    some_window_in_lines = 4
    the_room = some_window_in_lines - THE_HEADING_LINES
    the_first_windows_last_line = the_first_line + the_room - 1
    the_second_windows_first_line = the_first_windows_last_line + 1

    Scenario() \
        .given(
            some_source := "\n".join(some_lines),
            the_window := fits_in(some_window_in_lines)
        ) \
        .when(lambda: chunks_of(
            SOME_TEXT_PATH, some_source,
            max_lines=a_window_as_long_as_the_file, overlap=no_overlap, fits=the_window
        )) \
        .then(
            all_of(
                _a_chunk_spanning(the_first_line, the_first_windows_last_line),
                _the_chunk_spanning_embeds(the_second_windows_first_line, the_last_line,
                                           "\n".join([SOME_TEXT_PATH,
                                                      *the_second_windows_lines])),
                _every_chunk_embeds_within(some_window_in_lines),
                _exactly_this_many_chunks(2)
            )
        )


@pytest.mark.unit
def test_each_window_starts_at_least_a_line_after_the_one_before_whatever_the_overlap() -> None:
    # The overlap is counted in lines and the embedder's window in tokens, so a
    # window can hold fewer lines than the overlap repeats. Stepped back by the
    # overlap alone, the next window would start where this one did, and the
    # index would cut the same lines forever.
    some_lines = ["one", "two", "three", "four", "five", "six"]
    a_window_as_long_as_the_file = len(some_lines)
    an_overlap_longer_than_a_window_holds = 5
    some_window_in_lines = 3
    the_lines_a_window_holds = some_window_in_lines - THE_HEADING_LINES
    the_windows = [
        (first_line, first_line + the_lines_a_window_holds - 1)
        for first_line in range(1, len(some_lines) - the_lines_a_window_holds + 2)
    ]

    Scenario() \
        .given(
            some_source := "\n".join(some_lines),
            the_window := fits_in(some_window_in_lines)
        ) \
        .when(lambda: chunks_of(
            SOME_TEXT_PATH, some_source,
            max_lines=a_window_as_long_as_the_file,
            overlap=an_overlap_longer_than_a_window_holds, fits=the_window
        )) \
        .then(
            all_of(
                *(_a_chunk_spanning(first_line, last_line)
                  for first_line, last_line in the_windows),
                _exactly_this_many_chunks(len(the_windows))
            )
        )


@pytest.mark.unit
def test_a_window_repeats_at_most_half_of_itself_whatever_the_overlap() -> None:
    # The overlap is counted in lines and the embedder's window in tokens, so
    # on a file of long lines a window holds few more lines than the overlap
    # repeats. Stepped back by the whole overlap, each window would move on by
    # a line or two, and near-copies of the same lines would fill an answer.
    # Half keeps a fault straddling a cut whole in one of the two windows
    # covering it.
    some_lines = ["one", "two", "three", "four", "five", "six", "seven", "eight"]
    a_window_as_long_as_the_file = len(some_lines)
    an_overlap_longer_than_half_a_window = 5
    some_window_in_lines = 5
    the_lines_a_window_holds = some_window_in_lines - THE_HEADING_LINES
    half_a_window = the_lines_a_window_holds // 2
    stride = the_lines_a_window_holds - half_a_window
    the_windows = [
        (first_line, first_line + the_lines_a_window_holds - 1)
        for first_line in range(1, len(some_lines) - the_lines_a_window_holds + 2, stride)
    ]

    Scenario() \
        .given(
            some_source := "\n".join(some_lines),
            the_window := fits_in(some_window_in_lines)
        ) \
        .when(lambda: chunks_of(
            SOME_TEXT_PATH, some_source,
            max_lines=a_window_as_long_as_the_file,
            overlap=an_overlap_longer_than_half_a_window, fits=the_window
        )) \
        .then(
            all_of(
                *(_a_chunk_spanning(first_line, last_line)
                  for first_line, last_line in the_windows),
                _exactly_this_many_chunks(len(the_windows))
            )
        )


@pytest.mark.unit
def test_a_window_always_holds_a_line_the_one_before_did_not() -> None:
    # Stepped back by half, the next window can meet a line too long to fit
    # beside what it repeats, and stop there: wholly inside the one before, a
    # near-copy of it, halved again and again into smaller ones. So it starts
    # late enough to reach past the window before it.
    a_long_line = "a line long enough to take the room of three"
    some_lines = ["one", "two", "three", "four", a_long_line, "six", "seven", "eight"]
    a_window_as_long_as_the_file = len(some_lines)
    an_overlap_longer_than_half_a_window = 5
    some_window_in_lines = 5
    the_room_the_long_line_takes = 3
    the_long_lines_number = some_lines.index(a_long_line) + 1
    the_room_beside_it = some_window_in_lines - THE_HEADING_LINES - the_room_the_long_line_takes
    the_windows = [
        (1, the_long_lines_number - 1),
        (the_long_lines_number - the_room_beside_it, the_long_lines_number),
        (the_long_lines_number, the_long_lines_number + the_room_beside_it),
        (the_long_lines_number + the_room_beside_it, len(some_lines))
    ]

    Scenario() \
        .given(
            some_source := "\n".join(some_lines),
            the_window := fits_in_weighing(some_window_in_lines, a_long_line,
                                            as_lines=the_room_the_long_line_takes)
        ) \
        .when(lambda: chunks_of(
            SOME_TEXT_PATH, some_source,
            max_lines=a_window_as_long_as_the_file,
            overlap=an_overlap_longer_than_half_a_window, fits=the_window
        )) \
        .then(
            all_of(
                *(_a_chunk_spanning(first_line, last_line)
                  for first_line, last_line in the_windows),
                _exactly_this_many_chunks(len(the_windows))
            )
        )


@pytest.mark.unit
def test_a_line_too_long_for_the_embedder_on_its_own_is_kept_as_a_passage_of_one_line() -> None:
    # Nothing shorter than a line can be cut without cutting a statement, and
    # a line the embedder reads only the start of is still found by that start
    # - where one dropped is found by nothing.
    the_only_line = 1
    a_window_that_holds_only_the_heading = THE_HEADING_LINES

    Scenario() \
        .given(
            some_source := "a line longer than the embedder reads",
            the_window := fits_in(a_window_that_holds_only_the_heading)
        ) \
        .when(lambda: chunks_of(
            SOME_TEXT_PATH, some_source,
            max_lines=DONT_CARE_MAX_LINES, overlap=DONT_CARE_OVERLAP, fits=the_window
        )) \
        .then(
            all_of(
                _a_chunk_spanning(the_only_line, the_only_line),
                _exactly_this_many_chunks(1)
            )
        )


@pytest.mark.unit
def test_a_line_too_long_for_the_embedder_on_its_own_is_logged_as_a_warning(
    caplog: pytest.LogCaptureFixture
) -> None:
    # Indexed all the same, but the embedder reads only its start, and a search
    # for what is past that finds nothing - worth a look on its own.
    a_window_that_holds_only_the_heading = THE_HEADING_LINES

    Scenario() \
        .given(
            some_source := "a line longer than the embedder reads",
            the_window := fits_in(a_window_that_holds_only_the_heading)
        ) \
        .when(lambda: chunks_of(
            SOME_TEXT_PATH, some_source,
            max_lines=DONT_CARE_MAX_LINES, overlap=DONT_CARE_OVERLAP, fits=the_window
        )) \
        .then(
            one_record_was_logged(caplog, "repository_index.chunking", logging.WARNING,
                                  "line too long for the embedder, kept whole",
                                  values={"path": SOME_TEXT_PATH})
        )


@pytest.mark.unit
def test_a_file_that_is_not_python_is_cut_into_overlapping_windows() -> None:
    # Overlapping, so a sentence that straddles a boundary survives whole in
    # one of the two windows that cover it.
    some_lines = [
        "one",      # 1 (`the_first_line`)
        "two",      # 2
        "three",    # 3 (`the_first_windows_last_line` and `the_second_windows_first_line`)
        "four",     # 4
        "five",     # 5 (`the_second_windows_last_line` and `the_third_windows_first_line`)
        "six"       # 6 (`the_last_line`)
    ]
    the_first_line = 1
    the_last_line = 6
    some_window_size = 3
    some_overlap = 1
    stride = some_window_size - some_overlap
    the_first_windows_last_line = the_first_line + some_window_size - 1
    the_second_windows_first_line = the_first_line + stride
    the_second_windows_last_line = the_second_windows_first_line + some_window_size - 1
    the_third_windows_first_line = the_second_windows_first_line + stride
    the_expected_num_of_chunks = _windows_over(the_last_line, some_window_size, stride)

    Scenario() \
        .given(some_source := "\n".join(some_lines)) \
        .when(
            lambda: chunks_of(
                SOME_TEXT_PATH, some_source, max_lines=some_window_size, overlap=some_overlap,
                fits=everything_fits()
            )
        ) \
        .then(
            all_of(
                _a_chunk_spanning(the_first_line, the_first_windows_last_line),
                _a_chunk_spanning(the_second_windows_first_line, the_second_windows_last_line),
                _a_chunk_spanning(the_third_windows_first_line, the_last_line),
                _exactly_this_many_chunks(the_expected_num_of_chunks)
            )
        )


@pytest.mark.unit
def test_a_window_of_nothing_but_blank_lines_is_dropped() -> None:
    # It embeds to nothing and would be retrieved for nothing - the reason a
    # blank run between two Python definitions is dropped, and the same here.
    some_lines = [
        "one",      # 1 (`the_first_line`)
        "two",      # 2
        "three",    # 3 (`the_first_windows_last_line`, `the_second_windows_first_line`)
        "",         # 4
        "",         # 5 (`the_second_windows_last_line`, `the_blank_windows_first_line`)
        "",         # 6
        "",         # 7 (`the_blank_windows_last_line`, `the_last_windows_first_line`)
        "eight"     # 8 (`the_last_line`)
    ]
    the_first_line = 1
    the_last_line = 8
    some_window_size = 3
    some_overlap = 1
    stride = some_window_size - some_overlap
    the_first_windows_last_line = the_first_line + some_window_size - 1
    the_second_windows_first_line = the_first_line + stride
    the_second_windows_last_line = the_second_windows_first_line + some_window_size - 1
    the_blank_windows_first_line = the_second_windows_first_line + stride
    the_blank_windows_last_line = the_blank_windows_first_line + some_window_size - 1
    the_last_windows_first_line = the_blank_windows_first_line + stride
    # Every window there is, less the blank one.
    the_expected_num_of_chunks = _windows_over(the_last_line, some_window_size, stride) - 1

    Scenario() \
        .given(some_source := "\n".join(some_lines)) \
        .when(
            lambda: chunks_of(
                SOME_TEXT_PATH, some_source, max_lines=some_window_size, overlap=some_overlap,
                fits=everything_fits()
            )
        ) \
        .then(
            all_of(
                _a_chunk_spanning(the_first_line, the_first_windows_last_line),
                _a_chunk_spanning(the_second_windows_first_line, the_second_windows_last_line),
                _no_chunk_spanning(the_blank_windows_first_line, the_blank_windows_last_line),
                _a_chunk_spanning(the_last_windows_first_line, the_last_line),
                _exactly_this_many_chunks(the_expected_num_of_chunks)
            )
        )


@pytest.mark.unit
def test_a_last_window_of_nothing_but_blank_lines_is_dropped() -> None:
    # The window a file's trailing blank lines are left in after the last stride
    # - the one place a short file can hold a blank window at all. Blank by
    # holding only spaces, because a file's last empty line is no line at all
    # once it is split.
    some_lines = [
        "one",      # 1 (`the_first_line`)
        "two",      # 2
        "three",    # 3 (`the_first_windows_last_line`, `the_second_windows_first_line`)
        "  ",       # 4
        "  ",       # 5 (`the_second_windows_last_line`, `the_tail_windows_first_line`)
        "  "        # 6 (`the_last_line`)
    ]
    the_first_line = 1
    the_last_line = 6
    some_window_size = 3
    some_overlap = 1
    stride = some_window_size - some_overlap
    the_first_windows_last_line = the_first_line + some_window_size - 1
    the_second_windows_first_line = the_first_line + stride
    the_second_windows_last_line = the_second_windows_first_line + some_window_size - 1
    the_tail_windows_first_line = the_second_windows_first_line + stride
    # Every window there is, less the blank one.
    the_expected_num_of_chunks = _windows_over(the_last_line, some_window_size, stride) - 1

    Scenario() \
        .given(some_source := "\n".join(some_lines)) \
        .when(
            lambda: chunks_of(
                SOME_TEXT_PATH, some_source, max_lines=some_window_size, overlap=some_overlap,
                fits=everything_fits()
            )
        ) \
        .then(
            all_of(
                _a_chunk_spanning(the_first_line, the_first_windows_last_line),
                _a_chunk_spanning(the_second_windows_first_line, the_second_windows_last_line),
                _no_chunk_spanning(the_tail_windows_first_line, the_last_line),
                _exactly_this_many_chunks(the_expected_num_of_chunks)
            )
        )


@pytest.mark.unit
def test_python_that_will_not_parse_falls_back_to_windows() -> None:
    # A repository is allowed to contain a file that does not compile - a
    # template, something half-written, something for another interpreter - and
    # refusing to index the repository over one of them would trade the whole
    # index for a file nobody asked about.
    some_lines = [
        "def (((",                 # 1 (`the_first_line`)
        "    not python at all"    # 2 (`the_last_line`)
    ]
    some_window_size = 3
    some_overlap = 1
    stride = some_window_size - some_overlap
    the_first_line = 1
    the_last_line = min(len(some_lines), some_window_size)
    the_expected_num_of_chunks = _windows_over(len(some_lines), some_window_size, stride)

    Scenario() \
        .given(some_source := "\n".join(some_lines)) \
        .when(
            lambda: chunks_of(
                SOME_PATH, some_source, max_lines=some_window_size, overlap=some_overlap,
                fits=everything_fits()
            )
        ) \
        .then(
            all_of(
                _a_chunk_spanning(the_first_line, the_last_line),
                _exactly_this_many_chunks(the_expected_num_of_chunks)
            )
        )


@pytest.mark.unit
def test_a_file_with_nothing_in_it_yields_nothing() -> None:
    Scenario() \
        .given(nothing_at_all := "") \
        .when(lambda: chunks_of(
            SOME_PATH, nothing_at_all,
            max_lines=DONT_CARE_MAX_LINES, overlap=DONT_CARE_OVERLAP, fits=everything_fits()
        )) \
        .then(_exactly_this_many_chunks(0))


@pytest.mark.unit
def test_python_that_will_not_parse_is_logged_as_a_warning(
    caplog: pytest.LogCaptureFixture
) -> None:
    # Indexed all the same, by lines - but a search landing in it lands in a
    # window rather than a definition, and the file is worth a look on its own.
    Scenario() \
        .given(some_source := "def (((\n    not python at all") \
        .when(
            lambda: chunks_of(
                SOME_PATH, some_source,
                max_lines=DONT_CARE_MAX_LINES, overlap=DONT_CARE_OVERLAP,
                fits=everything_fits()
            )
        ) \
        .then(
            one_record_was_logged(caplog, "repository_index.chunking", logging.WARNING,
                                  "file did not parse, cut by lines",
                                  values={"path": SOME_PATH})
        )


@pytest.mark.unit
def test_what_is_embedded_opens_with_the_path_and_the_name() -> None:
    # The words a reader searches with - the module's name, the method's - are
    # often in neither the body nor its comments.
    some_text = "    def total(self) -> int:\n        return 0"
    dont_care_first_line = 2
    dont_care_last_line = 3

    Scenario() \
        .given(a_method := Chunk(path=SOME_PATH, first_line=dont_care_first_line,
                                 last_line=dont_care_last_line, text=some_text,
                                 name="Summary.total")) \
        .when(lambda: the_text_embedded(a_method)) \
        .then(the_answer_was(f"{SOME_PATH} :: Summary.total\n{some_text}"))


@pytest.mark.unit
def test_what_is_embedded_for_a_passage_with_no_name_opens_with_the_path_alone() -> None:
    some_text = "from io_shop import flags"
    dont_care_line = 1

    Scenario() \
        .given(a_module_remainder := Chunk(path=SOME_PATH, first_line=dont_care_line,
                                           last_line=dont_care_line, text=some_text)) \
        .when(lambda: the_text_embedded(a_module_remainder)) \
        .then(the_answer_was(f"{SOME_PATH}\n{some_text}"))


def _windows_over(lines: int, window: int, stride: int) -> int:
    """How many fallback windows a file of `lines` lines is cut into: one
    every `stride` lines, until the first that reaches the last line."""
    return 1 + max(ceil((lines - window) / stride), 0)


def _the_chunk_spanning(chunks: list[Chunk], first_line: int, last_line: int) -> Chunk:
    found = [chunk for chunk in chunks
             if (chunk.first_line, chunk.last_line) == (first_line, last_line)]

    if not found:
        raise AssertionError(
            f"Expected a chunk spanning lines [{first_line}-{last_line}], and what came "
            f"back spanned {[(chunk.first_line, chunk.last_line) for chunk in chunks]}."
        )

    return found[0]


def _a_chunk_spanning(first_line: int, last_line: int) -> Assertion[list[Chunk]]:
    def a_chunk_spanning(chunks: list[Chunk]) -> bool:
        _the_chunk_spanning(chunks, first_line, last_line)

        return True

    return a_chunk_spanning


def _a_chunk_named(name: str, first_line: int, last_line: int) -> Assertion[list[Chunk]]:
    def a_chunk_named(chunks: list[Chunk]) -> bool:
        chunk = _the_chunk_spanning(chunks, first_line, last_line)

        if chunk.name != name:
            raise AssertionError(
                f"Expected the chunk spanning lines [{first_line}-{last_line}] to be named "
                f"[{name}], and it was named [{chunk.name}]."
            )

        return True

    return a_chunk_named


def _the_chunk_spanning_holds(first_line: int,
                              last_line: int,
                              text: str) -> Assertion[list[Chunk]]:
    def the_chunk_spanning_holds(chunks: list[Chunk]) -> bool:
        chunk = _the_chunk_spanning(chunks, first_line, last_line)

        if chunk.text != text:
            raise AssertionError(
                f"Expected the chunk spanning lines [{first_line}-{last_line}] to hold "
                f"[{text}], and it held [{chunk.text}]."
            )

        return True

    return the_chunk_spanning_holds


def _the_chunk_spanning_embeds(first_line: int,
                               last_line: int,
                               embedded: str) -> Assertion[list[Chunk]]:
    def the_chunk_spanning_embeds(chunks: list[Chunk]) -> bool:
        said = the_text_embedded(_the_chunk_spanning(chunks, first_line, last_line))

        if said != embedded:
            raise AssertionError(
                f"Expected the chunk spanning lines [{first_line}-{last_line}] to embed "
                f"[{embedded}], and it embeds [{said}]."
            )

        return True

    return the_chunk_spanning_embeds


def _every_chunk_embeds_within(lines: int) -> Assertion[list[Chunk]]:
    def every_chunk_embeds_within(chunks: list[Chunk]) -> bool:
        over = [(chunk.first_line, chunk.last_line) for chunk in chunks
                if len(the_text_embedded(chunk).splitlines()) > lines]

        if over:
            raise AssertionError(
                f"Expected every chunk to embed within [{lines}] lines, and these "
                f"did not: {over}."
            )

        return True

    return every_chunk_embeds_within


def _no_chunk_spanning(first_line: int, last_line: int) -> Assertion[list[Chunk]]:
    def no_chunk_spanning(chunks: list[Chunk]) -> bool:
        spans = [(chunk.first_line, chunk.last_line) for chunk in chunks]

        if (first_line, last_line) in spans:
            raise AssertionError(
                f"Expected no chunk spanning lines [{first_line}-{last_line}], "
                f"and one came back among {spans}."
            )

        return True

    return no_chunk_spanning


def _a_chunk_containing(snippet: str) -> Assertion[list[Chunk]]:
    def a_chunk_containing(chunks: list[Chunk]) -> bool:
        if not any(snippet in chunk.text for chunk in chunks):
            raise AssertionError(
                f"Expected some chunk to contain [{snippet}], and none of the "
                f"{len(chunks)} that came back did."
            )

        return True

    return a_chunk_containing


def _every_chunk_names(path: str) -> Assertion[list[Chunk]]:
    def every_chunk_names(chunks: list[Chunk]) -> bool:
        wrong = [chunk.path for chunk in chunks if chunk.path != path]

        if wrong:
            raise AssertionError(
                f"Expected every chunk to name [{path}], and {len(wrong)} of "
                f"them named {wrong}."
            )

        return True

    return every_chunk_names


def _exactly_this_many_chunks(expected: int) -> Assertion[list[Chunk]]:
    def exactly_this_many_chunks(chunks: list[Chunk]) -> bool:
        if len(chunks) != expected:
            raise AssertionError(
                f"Expected [{expected}] chunks, and [{len(chunks)}] came back "
                f"spanning {[(c.first_line, c.last_line) for c in chunks]}."
            )

        return True

    return exactly_this_many_chunks

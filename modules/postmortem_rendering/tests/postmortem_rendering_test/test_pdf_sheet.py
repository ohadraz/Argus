"""The sheet every file Argus prints is set on: a running header from the
second page on naming the document and its incident, a footer on every page
carrying the document's own line and the page's number, and typefaces that
print what they are given.

Each case prints a sheet and reads the file's text back, page by page.
"""

from __future__ import annotations

import io

import pytest
from argus_testkit import Assertion, Scenario, calling
from postmortem_rendering.pdf.pdf_sheet import SIDE, Sheet, a_sheet
from pypdf import PdfReader

from postmortem_rendering_test.framework.assertions import (
    everything_set_inside_the_margins,
    it_says,
    it_says_all,
    on_paper,
)
from postmortem_rendering_test.framework.builders import a_blank_sheet
from postmortem_rendering_test.framework.paper import pages_of

# An incident's id, as the running header sets it at its end.
SOME_INCIDENT_ID = "9c1d4e7a-0b2f-4e5c-8000-00000000fee1"

# As deep as a step of the causal chain is set in from the margin.
SOME_INDENT = 16.0


@pytest.mark.unit
def test_a_page_breaking_inside_an_indented_block_keeps_its_header_and_footer_in_place() -> None:
    # The page breaks while a block's indent is the margin, and the footer
    # closing one page and the header opening the next are set from wherever
    # the margin is then.
    Scenario() \
        .given(
            some_sheet := a_blank_sheet(),
            calling(lambda: some_sheet.set_left_margin(SIDE + SOME_INDENT))
        ) \
        .when(
            lambda: some_sheet.add_page()
        ) \
        .then(
            on_paper(some_sheet, everything_set_inside_the_margins()))


@pytest.mark.unit
def test_an_em_dash_and_a_name_in_cyrillic_are_printed_as_written() -> None:
    some_dashed = "Account pages failed — all of them."
    some_name = "Иван Петров"

    Scenario() \
        .given(
            some_sheet := Sheet("dont care", "dont care", f"{some_dashed} {some_name}")
        ) \
        .when(
            lambda: a_sheet(some_sheet)
        ) \
        .then(
            on_paper(some_sheet, it_says_all(some_dashed, some_name)))


@pytest.mark.unit
def test_a_character_no_font_carries_does_not_stop_the_rest_being_printed() -> None:
    Scenario() \
        .given(
            some_sheet := Sheet("dont care", "dont care", "看 the checkout flag")
        ) \
        .when(
            lambda: a_sheet(some_sheet)
        ) \
        .then(
            on_paper(some_sheet, it_says("the checkout flag")))


@pytest.mark.unit
def test_a_file_says_that_it_is_in_english() -> None:
    # A screen reader set to another language reads it in the wrong voice otherwise.
    Scenario() \
        .given(
            some_sheet := Sheet("dont care", "dont care", "dont care")
        ) \
        .when(
            lambda: a_sheet(some_sheet)
        ) \
        .then(
            on_paper(some_sheet, _it_is_in("en")))


@pytest.mark.unit
def test_every_page_says_which_page_of_how_many_it_is() -> None:
    Scenario() \
        .given(
            some_sheet := a_blank_sheet()
        ) \
        .when(
            lambda: some_sheet.add_page()
        ) \
        .then(
            on_paper(some_sheet, _every_page_numbered()))


@pytest.mark.unit
def test_a_title_too_long_for_the_running_header_is_shortened_there() -> None:
    # The header is one line, and the incident's ID at its end is the part a
    # page separated from the rest is traced by.
    some_title = ("Account pages failed for every shopper in every region while the monthly "
                  "spend summary divided by a total nobody had guarded against being zero")

    Scenario() \
        .given(
            some_sheet := a_sheet(Sheet(some_title, SOME_INCIDENT_ID, "dont care"))
        ) \
        .when(
            lambda: some_sheet.add_page()
        ) \
        .then(
            on_paper(some_sheet, _the_second_page_says("…", SOME_INCIDENT_ID)))


def _it_is_in(language: str) -> Assertion[bytes]:
    def assertion(pdf: bytes) -> bool:
        said = PdfReader(io.BytesIO(pdf)).root_object.get("/Lang")

        if said != language:
            raise AssertionError(f"Expected the file to say it is in [{language}], got [{said}].")

        return True

    return assertion


def _every_page_numbered() -> Assertion[bytes]:
    def assertion(pdf: bytes) -> bool:
        pages = pages_of(pdf)
        unnumbered = [number for number, page in enumerate(pages, start=1)
                      if f"Page {number} of {len(pages)}" not in page]

        if len(pages) < 2 or unnumbered:
            raise AssertionError(f"Expected each of more than one page to say which page of "
                                 f"{len(pages)} it is; pages {unnumbered} do not.")

        return True

    return assertion


def _the_second_page_says(*expected: str) -> Assertion[bytes]:
    def assertion(pdf: bytes) -> bool:
        pages = pages_of(pdf)
        second = pages[1] if len(pages) > 1 else ""
        missing = [said for said in expected if said not in second]

        if missing:
            raise AssertionError(f"Expected the second page to say {missing}, and it reads: "
                                 f"{second or 'no such page'}")

        return True

    return assertion

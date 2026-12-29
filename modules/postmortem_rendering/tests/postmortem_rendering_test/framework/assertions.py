"""What a printed file says, and where: the claims more than one suite of the
printed layout makes, each judged on the file's bytes as `paper` reads them."""

from __future__ import annotations

import io
import re

from argus_testkit import Assertion, all_of
from postmortem_rendering.pdf.pdf_sheet import Sheet
from pypdf import PdfReader

from postmortem_rendering_test.framework.paper import (
    LEEWAY,
    MARGIN,
    Piece,
    baseline,
    landings,
    pages_of,
    set_pieces,
    text_of,
    text_under,
)


def on_paper(sheet: Sheet, *assertions: Assertion[bytes]) -> Assertion[object]:
    """Each of `assertions` judged on the file `sheet` prints, whatever the
    call that set its pages answered - a layout's call sets them, and answers
    nothing."""
    def assertion(dont_care_result: object) -> bool:
        return all_of(*assertions)(bytes(sheet.output()))

    return assertion


def it_says(expected: str) -> Assertion[bytes]:
    def assertion(pdf: bytes) -> bool:
        text = text_of(pdf)

        if expected not in text:
            raise AssertionError(f"Expected the PDF to say [{expected}], and it reads: {text}")

        return True

    return assertion


def it_says_all(*expected: str) -> Assertion[bytes]:
    def assertion(pdf: bytes) -> bool:
        text = text_of(pdf)
        missing = [said for said in expected if said not in text]

        if missing:
            raise AssertionError(f"Expected the PDF to say {missing}, and it reads: {text}")

        return True

    return assertion


def it_reads_in_order(*expected: str) -> Assertion[bytes]:
    """Each in turn, found after the one before - so a heading the title
    happens to contain is not mistaken for the heading itself."""
    def assertion(pdf: bytes) -> bool:
        text = text_of(pdf)
        position = 0

        for said in expected:
            found = text.find(said, position)
            if found < 0:
                raise AssertionError(f"Expected [{said}] after position {position} in the "
                                     f"order {expected}, and the PDF reads: {text}")
            position = found + len(said)

        return True

    return assertion


def a_link_lands_on(expected: str) -> Assertion[bytes]:
    """Some link inside the file lands where `expected` is set: the text in
    the band just under where it lands, whitespace collapsed, says it."""
    def assertion(pdf: bytes) -> bool:
        reader = PdfReader(io.BytesIO(pdf))
        landed_on = [text_under(reader.pages[page], top) for page, top in landings(reader)]

        if not any(expected in text for text in landed_on):
            raise AssertionError(f"Expected a link inside the PDF to land on [{expected}], "
                                 f"and its links land on {landed_on}.")

        return True

    return assertion


def nothing_set_over_other_text() -> Assertion[bytes]:
    """No two pieces of text on a page are set where they cross."""
    def assertion(pdf: bytes) -> bool:
        crossing = [(number, one.text, other.text)
                    for number, page in enumerate(set_pieces(pdf), start=1)
                    for place, one in enumerate(page)
                    for other in page[place + 1:]
                    if _cross(one, other)]

        if crossing:
            raise AssertionError(f"Expected no text set over other text, and on (page, one, "
                                 f"other) {crossing} it is.")

        return True

    return assertion


def everything_set_inside_the_margins() -> Assertion[bytes]:
    """Every piece of text starts and ends between the page's side margins."""
    def assertion(pdf: bytes) -> bool:
        width = float(PdfReader(io.BytesIO(pdf)).pages[0].mediabox.width)
        outside = [(number, round(piece.left, 1), round(piece.right, 1), piece.text)
                   for number, page in enumerate(set_pieces(pdf), start=1)
                   for piece in page
                   if piece.left < MARGIN - LEEWAY or piece.right > width - MARGIN + LEEWAY]

        if outside:
            raise AssertionError(f"Expected all text set between {MARGIN:.1f} and "
                                 f"{width - MARGIN:.1f} points across, and on (page, left, "
                                 f"right, text) {outside} it is not.")

        return True

    return assertion


def _cross(one: Piece, other: Piece) -> bool:
    across = min(one.right, other.right) - max(one.left, other.left)
    up = min(one.top, other.top) - max(one.bottom, other.bottom)
    return across > LEEWAY and up > LEEWAY


def set_on_one_line(expected: str) -> Assertion[bytes]:
    """`expected` is written whole by one piece of the PDF's text - a cell
    that wraps it writes each of its lines apart."""
    def assertion(pdf: bytes) -> bool:
        pieces: list[str] = []
        for page in PdfReader(io.BytesIO(pdf)).pages:

            def visit(text: str, *_: object) -> None:
                pieces.append(text)

            page.extract_text(visitor_text=visit)

        if not any(expected in piece for piece in pieces):
            raise AssertionError(f"Expected [{expected}] set on one line, and no piece of "
                                 f"the PDF's text holds it whole: {pieces}.")

        return True

    return assertion


def a_cell_reads(expected: str) -> Assertion[bytes]:
    """Some piece of the PDF's text is `expected` and nothing else - a cell
    that wraps it writes each of its lines apart, and a sentence quoting it
    holds more."""
    def assertion(pdf: bytes) -> bool:
        pieces: list[str] = []
        for page in PdfReader(io.BytesIO(pdf)).pages:

            def visit(text: str, *_: object) -> None:
                pieces.append(text)

            page.extract_text(visitor_text=visit)

        if not any(piece.strip() == expected for piece in pieces):
            raise AssertionError(f"Expected a cell reading [{expected}] on one line, and no "
                                 f"piece of the PDF's text is it alone: {pieces}.")

        return True

    return assertion


def on_one_page(*expected: str) -> Assertion[bytes]:
    """Every one of `expected` is said on the same page as the others."""
    def assertion(pdf: bytes) -> bool:
        pages = pages_of(pdf)
        found = {said: [number for number, page in enumerate(pages, start=1) if said in page]
                 for said in expected}

        if len({tuple(numbers) for numbers in found.values()}) != 1 or \
                any(len(numbers) != 1 for numbers in found.values()):
            raise AssertionError(f"Expected {list(expected)} all on one page, and they are on "
                                 f"pages {found}.")

        return True

    return assertion


def set_lower_than(later: str, earlier: str) -> Assertion[bytes]:
    """`later` is set on a line under the one `earlier` is set on, on the same
    page - so the words between them broke onto a line of their own."""
    def assertion(pdf: bytes) -> bool:
        heights: dict[str, list[float]] = {later: [], earlier: []}
        for page in PdfReader(io.BytesIO(pdf)).pages:

            def visit(text: str, cm: list[float], tm: list[float], *_: object) -> None:
                for said, found in heights.items():
                    if said in text:
                        found.append(baseline(cm, tm))

            page.extract_text(visitor_text=visit)

        if not heights[later] or not heights[earlier] or \
                not min(heights[later]) < max(heights[earlier]):
            raise AssertionError(f"Expected [{later}] set below [{earlier}], got their "
                                 f"baselines at {heights[later]} and {heights[earlier]} "
                                 f"points up the page.")

        return True

    return assertion


def never_cut_across_lines(word: str) -> Assertion[bytes]:
    """No line of the PDF's text ends partway through `word` with the next
    going on with the rest of it - a non-breaking space in it read as either
    space it can come back as."""
    def assertion(pdf: bytes) -> bool:
        text = "\n".join(page.extract_text() for page in PdfReader(io.BytesIO(pdf)).pages)
        cuts = [f"{word[:at]} / {word[at:]}" for at in range(1, len(word))
                if re.search(_spelled(word[:at]) + "[ \u00a0]*\n[ \u00a0]*" + _spelled(word[at:]),
                             text)]

        if cuts:
            raise AssertionError(f"Expected [{word}] never cut across two lines, and the PDF "
                                 f"cuts it as {cuts}.")

        return True

    return assertion


def _spelled(text: str) -> str:
    """`text` as a pattern, a non-breaking space in it matching either space."""
    return re.escape(text).replace("\u00a0", "[ \u00a0]")


def cut_only_after(word: str, *joints: str, times: int) -> Assertion[bytes]:
    """`word` is set `times` times, and wherever a line of the PDF's text ends
    partway through it, with the next going on with the rest of it, the line
    ends just after one of `joints`."""
    # Whatever the text comes back with between each two of its letters.
    spaced = "".join(f"{re.escape(letter)}(\\s*)" for letter in word[:-1]) + re.escape(word[-1])

    def assertion(pdf: bytes) -> bool:
        text = "\n".join(page.extract_text() for page in PdfReader(io.BytesIO(pdf)).pages)
        found = list(re.finditer(spaced, text))
        cuts = [f"{word[:at + 1]} / {word[at + 1:]}" for each in found
                for at, between in enumerate(each.groups())
                if "\n" in between and word[at] not in joints]

        if len(found) != times or cuts:
            raise AssertionError(f"Expected [{word}] set {times} times and cut across lines only "
                                 f"after one of {list(joints)}, and the PDF sets it "
                                 f"{len(found)} times and cuts it as {cuts}.")

        return True

    return assertion

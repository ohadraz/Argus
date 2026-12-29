"""A printed file read back: its text page by page, where each piece of it is
set, and where its links go and land - for a case asserting what a printed
postmortem or synopsis says, and where, rather than how it looks."""

from __future__ import annotations

import functools
import io
import re
from importlib.resources import files
from typing import Any, NamedTuple

from fpdf import FPDF
from pypdf import PageObject, PdfReader

# The page's side margins, 18 mm each, in the points a PDF measures in.
MARGIN = 18 * 72 / 25.4
# How far, in points, text may stray before it counts - less than any glyph.
LEEWAY = 0.5


class Piece(NamedTuple):
    """A piece of text and where it is set, in points: across, and up from a
    little under its baseline to the top of its capitals."""

    text: str
    left: float
    right: float
    bottom: float
    top: float


def pages_of(pdf: bytes) -> list[str]:
    """Each page's text, its whitespace collapsed to single spaces."""
    return [re.sub(r"\s+", " ", page.extract_text())
            for page in PdfReader(io.BytesIO(pdf)).pages]


def text_of(pdf: bytes) -> str:
    """The whole file's text, page after page, its whitespace collapsed."""
    return " ".join(pages_of(pdf))


def links_out(pdf: bytes) -> list[str]:
    """Where each link out of the file goes, once for every link."""
    return [link.get_object()["/A"]["/URI"]
            for page in PdfReader(io.BytesIO(pdf)).pages
            for link in page.get("/Annots", [])
            if "/A" in link.get_object()]


def landings(reader: PdfReader) -> list[tuple[int, float]]:
    """Where each link inside the file lands: the page, and the height up it
    in points."""
    found: list[tuple[int, float]] = []
    for page in reader.pages:
        for annotation in page.get("/Annots", []):
            link = annotation.get_object()
            if link.get("/Subtype") != "/Link" or "/Dest" not in link:
                continue
            # `[page /XYZ left top zoom]`, as fpdf2 writes a link inside the file.
            destination = link["/Dest"].get_object()
            page_number = reader.get_page_number(destination[0].get_object())
            if page_number is not None:
                found.append((page_number, float(destination[3])))
    return found


def text_under(page: PageObject, top: float, depth: float = 20.0) -> str:
    """The text set between `top` and `depth` points under it - a row of a
    table, where `top` is the row's top edge."""
    pieces: list[str] = []

    def visit(text: str, cm: list[float], tm: list[float], *_: object) -> None:
        if top - depth <= baseline(cm, tm) <= top + 2:
            pieces.append(text)

    page.extract_text(visitor_text=visit)
    return re.sub(r"\s+", " ", " ".join(pieces)).strip()


def set_pieces(pdf: bytes) -> list[list[Piece]]:
    """Each page's pieces of text, in the order they are set."""
    return [pieces_on(page) for page in PdfReader(io.BytesIO(pdf)).pages]


def pieces_on(page: PageObject) -> list[Piece]:
    """pypdf says where a piece starts and in which font at which size; how far
    it runs is measured in the fonts the file was made with, since a PDF says
    nothing of the width of what it sets."""
    pieces: list[Piece] = []

    def visit(text: str, cm: list[float], tm: list[float], font: dict[str, Any] | None,
              size: float) -> None:
        # pypdf puts a space before a piece it reads as following on, which
        # the file never drew.
        said = text.strip()
        if not said or font is None:
            return
        left = tm[4] * cm[0] + tm[5] * cm[2] + cm[4]
        at = baseline(cm, tm)
        pieces.append(Piece(text=said, left=left,
                            right=left + _width(said, str(font["/BaseFont"]), size),
                            bottom=at - 0.2 * size, top=at + 0.7 * size))

    page.extract_text(visitor_text=visit)
    return pieces


def baselines_on(page: PageObject) -> list[tuple[str, float]]:
    """Each piece of text on `page` and the height of its baseline up it, in
    the order they are set."""
    pieces: list[tuple[str, float]] = []

    def visit(text: str, cm: list[float], tm: list[float], *_: object) -> None:
        pieces.append((text, baseline(cm, tm)))

    page.extract_text(visitor_text=visit)
    return pieces


def baseline(cm: list[float], tm: list[float]) -> float:
    """How far up the page a piece of text sits, in points."""
    return tm[4] * cm[1] + tm[5] * cm[3] + cm[5]


def _width(text: str, font: str, size: float) -> float:
    """How far `text` runs at `size` points in `font`, named as the file names
    it: a subset's tag, then the font - `MPDFAA+PublicSans`."""
    measure, families = _measure()
    measure.set_font(families[font.split("+")[-1]], size=size)
    return measure.get_string_width(text)


@functools.cache
def _measure() -> tuple[FPDF, dict[str, str]]:
    """Every font the package ships, loaded to measure in points, and the
    family each is loaded as by the name a PDF gives it."""
    measure = FPDF(unit="pt")
    families: dict[str, str] = {}
    for font in (files("postmortem_rendering.pdf") / "fonts").iterdir():
        if font.name.endswith(".ttf"):
            measure.add_font(font.name, fname=str(font))
            families[measure.fonts[font.name.lower()].name] = font.name
    return measure, families

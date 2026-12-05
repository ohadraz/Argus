"""Cutting a file into the pieces that get embedded.

A chunk is what retrieval hands back, so it has to be something a reader
recognises. Forty arbitrary lines beginning mid-function is a passage nobody can
act on; one function, whole, with the lines it occupies, is an address and an
answer at once.

Python is cut at its own boundaries, because the language already says where
they are: every function, and a class into its methods - one class with all of
them is a passage longer than the embedder reads. What is left of a scope - a
module's imports and constants, a class's line and attributes - is a passage of
its own, cut where a definition begins and ends, so no passage has two owners.
Everything else falls back to overlapping windows - a worse answer, and the only
one available for a file whose structure this module cannot read. An unparseable
`.py` is that case wearing a misleading suffix, so it falls back rather than
raising: a repository is allowed to hold a template or something half-written,
and trading the whole index for one such file would be a poor bargain struck
over a file nobody asked about.

Every passage fits the window the embedder reads (`core.embedding.Fits`). The
model reads so far and drops the rest without a word, so the end of a long
function - often where it returns the wrong figure - would be findable by
nothing. One that does not fit is cut into windows that do, each overlapping
the one before, and each after the first carrying its definition's signature in
what is embedded - never in its text, so the lines it says it spans are the
lines it holds.

What is embedded opens with a heading (`the_text_embedded`): the path, and the
definition's qualified name where there is one. The words a reader searches
with - the module's name, the method's - are often in neither the body nor its
comments.

Line numbers are 1-based and inclusive at both ends, which is what
`search_repository` already reports. Two retrieval channels disagreeing about
what line 7 means would send the same model to two different places.
"""

from __future__ import annotations

import ast
import logging
from dataclasses import dataclass, replace
from typing import Final

from core.embedding import Fits

logger = logging.getLogger(__name__)

PYTHON_SUFFIX: Final = ".py"

# Between the path and the name in a heading.
NAME_SEPARATOR: Final = " :: "

# The definitions a passage is cut at: functions, and classes, which are cut
# further into their own. A function's inner definitions stay inside it - an
# inner helper read alone is a helper with no caller.
_FUNCTIONS: Final = (ast.FunctionDef, ast.AsyncFunctionDef)
_DEFINITIONS: Final = (*_FUNCTIONS, ast.ClassDef)

type _Definition = ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef


@dataclass(frozen=True)
class Chunk:
    """One passage of one file, and where in that file it is.

    The path and the span travel with the text because they are what make a
    retrieved passage actionable: a model that has read one goes on to read the
    whole file, and it cannot do that from the text alone.

    `name` is the definition the passage is of, qualified by the classes around
    it (`SpendSummary.total`), or empty for a passage of no one definition - a
    module's imports, a file nothing here parses. `signature` is that
    definition's opening lines where the passage starts past them - a window
    deep in a long function, or an attribute after a class's methods - so what
    is embedded still says what the lines belong to; empty everywhere else.
    """

    path: str
    first_line: int
    last_line: int
    text: str
    name: str = ""
    signature: str = ""


@dataclass(frozen=True)
class _Piece:
    """A span to be cut into windows that fit, and what it belongs to: its
    name, and the lines of its signature (none where `signature_last` is 0)."""

    first_line: int
    last_line: int
    name: str = ""
    signature_first: int = 0
    signature_last: int = 0


def the_text_embedded(chunk: Chunk) -> str:
    """What the embedder is handed for `chunk`: its heading, its definition's
    signature where it carries one, then its text."""
    heading = f"{chunk.path}{NAME_SEPARATOR}{chunk.name}" if chunk.name else chunk.path

    return "\n".join([heading, *([chunk.signature] if chunk.signature else []), chunk.text])


def chunks_of(path: str,
              source: str,
              *,
              max_lines: int,
              overlap: int,
              fits: Fits) -> list[Chunk]:
    """Cuts `source` into the passages that will be embedded, each within the
    window `fits` says the embedder reads.

    Python at its own boundaries, everything else - and anything that will not
    parse - into overlapping windows. `max_lines` bounds only the fallback: a
    function is as long as it is, and is cut only where the embedder would stop
    reading it. `overlap` is how many lines each window repeats of the one
    before, or half of it where that is less, wherever windows are cut.

    Both numbers are required and neither is read from `Settings` here. Cutting
    a file is a domain rule, and a domain rule has no business knowing how
    Argus is configured: the caller already holds the numbers, importing this
    module should not require an environment, and a default frozen at import is
    one a test cannot vary without monkeypatching. They are keyword-only
    because they are two integers of the same type, and a call that swapped
    them would cut the whole repository wrong while reading perfectly.
    """
    lines = source.splitlines()

    if not lines:
        return []

    if path.endswith(PYTHON_SUFFIX):
        pieces = _the_pieces_of(source, lines)

        if pieces is not None:
            return _cut(path, lines, pieces, None, overlap, fits)

        logger.warning("file did not parse, cut by lines", extra={"path": path})

    return _cut(path, lines, [_Piece(first_line=1, last_line=len(lines))], max_lines, overlap,
                fits)


def _the_pieces_of(source: str, lines: list[str]) -> list[_Piece] | None:
    """Every definition and every run left between them, or nothing.

    `None` rather than an empty list when the source will not parse, because
    the two mean opposite things: a module with no definitions in it has a body
    that is all one passage, where one that will not parse is a file this
    module cannot read at all.
    """
    try:
        parsed = ast.parse(source)
    except SyntaxError:
        return None

    return _pieces_within(parsed.body, _Piece(first_line=1, last_line=len(lines)), "")


def _pieces_within(body: list[ast.stmt], scope: _Piece, qualifier: str) -> list[_Piece]:
    """The definitions directly in `scope`'s body - a class cut further into
    its own - and the runs of `scope` none of them claimed, named for `scope`.
    """
    definitions = [(node, _a_piece_for(node, qualifier)) for node in body
                   if isinstance(node, _DEFINITIONS) and node.end_lineno is not None]
    pieces: list[_Piece] = []

    for node, here in definitions:
        if isinstance(node, ast.ClassDef):
            pieces.extend(_pieces_within(node.body, here, here.name))
        else:
            pieces.append(here)

    pieces.extend(_the_runs_left_in(scope, [here for _, here in definitions]))

    return pieces


def _a_piece_for(node: _Definition, qualifier: str) -> _Piece:
    """A definition's span, decorators included, its qualified name, and its
    signature: from its first decorator through the line before its body - the
    whole of its first line where the body shares it.

    The body begins at its first statement's own first line, decorators
    included: a class opening with `@property` would otherwise carry the
    decorator in its signature, and every later passage of the class would be
    embedded as though it were that property."""
    first_line = _where_it_really_starts(node)
    opening = node.body[0]
    body_starts = (_where_it_really_starts(opening) if isinstance(opening, _DEFINITIONS)
                   else opening.lineno)
    signature_last = max(body_starts - 1, node.lineno)

    return _Piece(first_line=first_line,
                  last_line=node.end_lineno or node.lineno,
                  name=f"{qualifier}.{node.name}" if qualifier else node.name,
                  signature_first=first_line,
                  signature_last=signature_last)


def _where_it_really_starts(node: _Definition) -> int:
    """The first line of a definition, decorators included.

    `ast` puts `lineno` on the `def` or the `class`, so the obvious reading
    silently drops whatever is above it - and a route or a fixture cut away
    from what registers it is a passage that no longer says what it is for.
    """
    return min([node.lineno, *(decorator.lineno for decorator in node.decorator_list)])


def _the_runs_left_in(scope: _Piece, claimed: list[_Piece]) -> list[_Piece]:
    """Every run of `scope`'s lines no definition in it claimed, as a piece of
    `scope` each.

    Runs rather than one piece, because what sits between two definitions is
    not continuous with what sits above the first. The imports and constants
    are where a flag's name and a module's configuration live, which is very
    often the thing the investigation named - and a cut that kept only the
    definitions would drop exactly the line the search was going to match.
    """
    covered = {line for piece in claimed
               for line in range(piece.first_line, piece.last_line + 1)}
    runs: list[_Piece] = []
    run: list[int] = []

    for number in [*range(scope.first_line, scope.last_line + 1), None]:
        if number is not None and number not in covered:
            run.append(number)
            continue

        if run:
            runs.append(_Piece(first_line=run[0], last_line=run[-1], name=scope.name,
                               signature_first=scope.signature_first,
                               signature_last=scope.signature_last))
        run = []

    return runs


def _cut(path: str,
         lines: list[str],
         pieces: list[_Piece],
         max_lines: int | None,
         overlap: int,
         fits: Fits) -> list[Chunk]:
    """Every piece as one chunk where it fits whole, and as windows that fit
    where it does not - less any chunk of nothing but blank lines, which embeds
    to nothing and would be retrieved for nothing.

    Whether each piece fits whole is asked in one call: most do, and a file is
    then one question to the tokeniser rather than one per piece.
    """
    whole = [_a_chunk_of(path, piece, piece.first_line, piece.last_line, lines)
             for piece in pieces]
    fit = fits([the_text_embedded(chunk) for chunk in whole])
    chunks: list[Chunk] = []

    for piece, chunk, fits_whole in zip(pieces, whole, fit, strict=True):
        within_lines = max_lines is None or piece.last_line - piece.first_line < max_lines

        chunks.extend([chunk] if fits_whole and within_lines
                      else _windows_of(path, piece, lines, max_lines, overlap, fits))

    return sorted([chunk for chunk in chunks if chunk.text.strip()],
                  key=lambda chunk: chunk.first_line)


def _windows_of(path: str,
                piece: _Piece,
                lines: list[str],
                max_lines: int | None,
                overlap: int,
                fits: Fits) -> list[Chunk]:
    """The piece in windows, each grown a line at a time while the next line
    still fits and the window is within `max_lines`, each repeating `overlap`
    lines of the one before or half of it, where that is less, until one
    reaches the piece's last line.

    Overlapping so that a fault straddling a cut survives whole in one of the
    two windows covering it - the cut is arbitrary, so something has to make
    it survivable. Half at most, so each starts at least a line after the one
    before: the overlap is counted in lines and the window in tokens, and on a
    file of long lines a window holds few more lines than the overlap - stepped
    back by all of it, windows would move on a line or two and near-copies of
    the same lines would fill an answer. And each starts late enough to take
    the line after the one before, so none lies wholly inside it.

    A line that does not fit even alone is a window of its own, embedded by its
    start: nothing shorter than a line can be cut without cutting a statement,
    and a line found by its start is found, where one dropped is not.
    """
    windows: list[Chunk] = []
    start = piece.first_line
    piece = _with_room_for_its_body(path, piece, lines, fits)

    while True:
        end = start
        widest = (piece.last_line if max_lines is None
                  else min(start + max_lines - 1, piece.last_line))

        # The widest window first: a file cut only by its line bound fits at
        # that width almost everywhere, and is then one question per window
        # rather than one per line.
        if widest > start and _it_fits(_a_chunk_of(path, piece, start, widest, lines), fits):
            end = widest

        while (end < piece.last_line
               and (max_lines is None or end - start + 1 < max_lines)
               and _it_fits(_a_chunk_of(path, piece, start, end + 1, lines), fits)):
            end += 1

        window = _a_chunk_of(path, piece, start, end, lines)

        if end == start and not _it_fits(window, fits):
            logger.warning("line too long for the embedder, kept whole",
                           extra={"path": path, "line": start})

        windows.append(window)

        if end >= piece.last_line:
            return windows

        start = end - min(overlap, (end - start + 1) // 2) + 1

        # Late enough to reach past this window: a start whose window could not
        # take the line after this one would stop inside it, a near-copy.
        while start <= end and not _it_fits(_a_chunk_of(path, piece, start, end + 1, lines),
                                             fits):
            start += 1


def _with_room_for_its_body(path: str, piece: _Piece, lines: list[str], fits: Fits) -> _Piece:
    """The piece, carrying its signature only where the heading and the
    signature leave room for a line of the body beside them.

    A signature that fills the window would leave every later window a line the
    embedder reads only as far as the signature: the body never read, a window
    a line, and the warning blaming the line. Without it, a later window is
    found by its heading alone - less said about it, all of it read.
    """
    if not piece.signature_last or piece.signature_last >= piece.last_line:
        return piece

    the_first_line_after = piece.signature_last + 1

    if _it_fits(_a_chunk_of(path, piece, the_first_line_after, the_first_line_after, lines), fits):
        return piece

    return replace(piece, signature_first=0, signature_last=0)


def _it_fits(chunk: Chunk, fits: Fits) -> bool:
    """Whether what `chunk` embeds fits the embedder's window."""
    [answer] = fits([the_text_embedded(chunk)])

    return answer


def _a_chunk_of(path: str,
                piece: _Piece,
                first_line: int,
                last_line: int,
                lines: list[str]) -> Chunk:
    """One span of one piece, with the span said in the numbers a reader uses,
    carrying the piece's signature where the span starts past it.

    1-based and inclusive at both ends, which is a line off the list's own
    indexing in both directions - hence the one place that conversion happens.
    """
    carries = piece.signature_last and first_line > piece.signature_last

    return Chunk(
        path=path,
        first_line=first_line,
        last_line=last_line,
        text="\n".join(lines[first_line - 1:last_line]),
        name=piece.name,
        signature=("\n".join(lines[piece.signature_first - 1:piece.signature_last])
                   if carries else "")
    )

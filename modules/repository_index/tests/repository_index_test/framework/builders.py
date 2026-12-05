"""What the repository index's suites build to hand the code under test.

Shared because three suites stand in for the same port, and a stand-in written
three times is three answers to how the embedder's window is counted."""

from __future__ import annotations

from unittest.mock import Mock, create_autospec

from core.embedding import Fits


def everything_fits() -> Fits:
    """An embedder's window nothing here reaches: the cases using it are about
    where a file is cut, not about what the embedder reads."""
    fits: Mock = create_autospec(Fits, instance=True)
    fits.side_effect = lambda texts: [True for _ in texts]

    return fits


def fits_in(lines: int) -> Fits:
    """An embedder's window of `lines` lines of what is embedded - heading and
    signature included, as the real one counts them in tokens."""
    fits: Mock = create_autospec(Fits, instance=True)
    fits.side_effect = lambda texts: [len(text.splitlines()) <= lines for text in texts]

    return fits


def fits_in_weighing(lines: int, heavy: str, as_lines: int) -> Fits:
    """An embedder's window of `lines` lines, as `fits_in`, where a line
    saying `heavy` takes the room of `as_lines` - a long line, as the real
    one counts it in tokens."""
    fits: Mock = create_autospec(Fits, instance=True)
    fits.side_effect = lambda texts: [
        sum(as_lines if line == heavy else 1 for line in text.splitlines()) <= lines
        for text in texts
    ]

    return fits

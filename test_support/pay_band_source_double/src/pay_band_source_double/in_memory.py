"""The HR source's port, answered from memory.

Built from a `PayBandsState`, and changed by nothing: the port only reads.
Everything it says is what the port promises and the port's suite pins over
both adapters - each title against the band of the first level listing it, and
`PayBandSourceUnavailable` for a source nothing reaches.
"""

from __future__ import annotations

from pay_band_source import PayBand, PayBandsByTitle, PayBandSourceUnavailable

from pay_band_source_double.state import HeldLevel, PayBandsState


class InMemoryPayBands:
    """An HR source held in memory, called as the port is: with nothing.

    `unreachable` builds a source nothing reaches: every reading is refused.

    Refuses, as it is built, a seed no source could price: a band whose
    figures are out of order, a currency not spelled as Argus spells one, and
    a title with no text.
    """

    def __init__(self, state: PayBandsState, *, unreachable: bool = False) -> None:
        for level in state.levels:
            _refuse_what_no_source_prices(level)

        self._levels = state.levels
        self._unreachable = unreachable

    def __call__(self) -> PayBandsByTitle:
        if self._unreachable:
            raise PayBandSourceUnavailable("the HR source is not reachable")

        bands: dict[str, PayBand] = {}

        for level in self._levels:
            for title in level.titles:
                bands.setdefault(title, level.band)

        return bands


def _refuse_what_no_source_prices(level: HeldLevel) -> None:
    band = level.band

    if not band.minimum <= band.midpoint <= band.maximum:
        raise ValueError(f"the band {band} is not a range around its midpoint")

    if band.currency != band.currency.lower():
        raise ValueError(f"[{band.currency}] is not spelled as Argus spells a currency")

    if not all(title.strip() for title in level.titles):
        raise ValueError(f"a title on the level priced at {band} has no text")

"""Why it happened: the root cause, the chain of whys under it with what each
rests on, and the factors that let it.

The claims are the model's prose and said as prose; what each step rests on is
said the way its own row in the document says it, under the label that leads
to the row - not in the words the model was briefed in, which are the
record's raw instants and whole revisions.
"""

from __future__ import annotations

from collections.abc import Mapping

from core.stored import known
from postmortem_contract import CitedEvidence, PostmortemDocument
from pydantic import BaseModel, ConfigDict

from postmortem_rendering.lines import Line, Role, Run


class RuledOutLine(BaseModel):
    """Something else the record ruled out at a step, and what ruled it out,
    each item a line of its own."""

    model_config = ConfigDict(frozen=True)

    claim: Line
    evidence: tuple[Line, ...]


class ChainLink(BaseModel):
    """One step of the chain beside its place in it - the symptom first, then
    each why asked of the one before - what it rests on, each item a line of
    its own, and what else was ruled out there."""

    model_config = ConfigDict(frozen=True)

    place: str
    claim: Line
    evidence: tuple[Line, ...]
    ruled_out: tuple[RuledOutLine, ...] = ()


class Factor(BaseModel):
    """A contributing factor, and the action items that answer it - `None`
    where it names none."""

    model_config = ConfigDict(frozen=True)

    text: Line
    addressed_by: Line | None


class CauseSection(BaseModel):
    """The root cause, the chain and the factors, each list under its heading
    with the sentence said in its place where it is empty - `None` where it is
    not."""

    model_config = ConfigDict(frozen=True)

    chain_heading: str = "Causal chain"
    factors_heading: str = "Contributing factors"
    evidence_label: str = "Evidence:"
    ruled_out_label: str = "Ruled out:"
    root_cause: Line | None
    chain: tuple[ChainLink, ...]
    chain_absent: str | None
    factors: tuple[Factor, ...]
    factors_absent: str | None


def the_cause(postmortem: PostmortemDocument, rows: Mapping[str, Line],
              said_above: frozenset[str] = frozenset()) -> CauseSection:
    """The section as the model wrote it, in its order - each item a step
    cites said as `rows` says its row does, by label.

    Whole where the chain first cites it, and by its label alone after: a row
    every step rests on, said whole under each, is one paragraph read again
    at every step. By its label alone throughout where it is in `said_above`,
    the rows said whole above the chain. And by its label alone under a
    rule-out code said from its rows: its claim is their words already."""
    said_whole = set(said_above)

    def as_cited(cited: CitedEvidence) -> Line:
        if cited.label in said_whole and cited.label in rows:
            return _by_its_label(cited.label)

        said_whole.add(cited.label)
        return _as_its_row_says_it(cited, rows)

    chain = tuple(ChainLink(place="symptom" if whys == 0 else f"why {whys}",
                            claim=_prose(step.text),
                            evidence=tuple(as_cited(cited) for cited in step.cites),
                            ruled_out=tuple(RuledOutLine(
                                claim=_prose(ruled.text),
                                evidence=tuple(
                                    _by_its_label(cited.label)
                                    if known(ruled.said_by_the_record) and cited.label in rows
                                    else as_cited(cited)
                                    for cited in ruled.cites))
                                for ruled in known(step.ruled_out) or ()))
                  for whys, step in enumerate(postmortem.causal_chain))

    factors = tuple(Factor(text=_prose(factor.text),
                           addressed_by=(_prose(f"({', '.join(factor.addressed_by)})")
                                         if factor.addressed_by else None))
                    for factor in postmortem.contributing_factors)

    return CauseSection(
        root_cause=_prose(postmortem.root_cause) if postmortem.root_cause else None,
        chain=chain,
        chain_absent=None if chain else "No causal chain was written.",
        factors=factors,
        factors_absent=None if factors else "No contributing factors were named.")


def _as_its_row_says_it(cited: CitedEvidence, rows: Mapping[str, Line]) -> Line:
    """A cited item under its label: the label a citation of its row, and the
    row's own words after it. A label with no row keeps the words the model
    was briefed in, and leads nowhere - nothing cited disappears."""
    row = rows.get(cited.label)
    if row is None:
        return Line(runs=(Run(text=cited.label), Run(text=" "), Run(text=cited.text)))

    return Line(runs=(Run(text=cited.label, role=Role.CITATION, address=cited.label),
                      Run(text=" "),
                      *row.runs))


def _by_its_label(label: str) -> Line:
    """A cited item the chain has said whole already: its label alone, leading
    to its row. Only of a label with a row - one leading nowhere keeps its
    words wherever it is cited, they being the only place it is said."""
    return Line(runs=(Run(text=label, role=Role.CITATION, address=label),))


def _prose(text: str) -> Line:
    """The model's words as a line of their own."""
    return Line(runs=(Run(text=text, role=Role.PROSE),))

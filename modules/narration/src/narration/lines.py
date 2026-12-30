"""The lines a reader follows, as the values every destination is handed."""

from __future__ import annotations

from datetime import datetime
from typing import NamedTuple

from core import UuidStr
from evidence_contract import ChangeEvent, FlagChange
from investigation_contract import RetrievalChannel
from pydantic import BaseModel, Field

from narration.findings import Finding
from narration.logs import LogLine
from narration.metrics import BucketRow


class CandidateLine(BaseModel):
    """One explanation, with what it was formed from.

    The findings travel with the claim rather than in a paragraph before it: a
    reader asking "why does it think that" is looking at the claim when they
    ask, and the answer belongs where they are looking.
    """

    # The hypothesis this is, so whatever lays the candidates out elsewhere -
    # the write-up, under labels of its own - can tell which line formed which.
    hypothesis_id: str
    # Which candidate of the incident it is (`HypothesisFormed.number`), which
    # every destination says it by.
    number: int
    summary: str
    subject: str | None
    confidence: str | None
    # The two ends of the change this candidate blamed, said the way the flag
    # table says them - struck through and picked out - so that a change reads
    # as a change wherever on the page it appears.
    moved_from: str = ""
    moved_to: str = ""
    evidence: list[Finding]


class CandidateNamed(BaseModel):
    """The candidate a line acted for, and the words the line names it in."""

    hypothesis_id: str
    said_as: str


class NarrationLine(BaseModel):
    """One thing that happened, as a reader sees it.

    `who` is on every line because "what did Argus do" is really "which of
    Argus's agents did what": a story where every sentence has the same silent
    subject reads as one program doing everything, which is the opposite of
    what this system is.

    The evidence a line read travels on it - the retrieval knows what came back
    - while the page lays those out in tables of their own. `names_minute`
    is how the two are joined: the line naming a minute points at that minute's
    row rather than making a reader find it.

    `kind` is carried through from the event so the page can style a line by
    what it is without matching on its prose.
    """

    at: datetime
    kind: str
    who: str
    text: str
    # The events this line tells, by their ids and in the order published: one,
    # or each of those folded into it. What a destination joins a fact it holds
    # to its line by, rather than by the line's words or its place among others
    # of its kind. Kept out of every dump, because it is an address within Argus
    # and nothing a reader is told. Required, for the reason `may_rule_out` is.
    tells: list[UuidStr] = Field(exclude=True)
    # One word inside `text` that the page sets apart - the flag a line is
    # about, the status an incident moved to. Split here rather than marked up
    # here: a view that returned HTML would be a view that could inject it, and
    # the template can put a tag around three strings perfectly well.
    before_emphasis: str = ""
    emphasis: str = ""
    after_emphasis: str = ""
    # What the person who reported the incident over added, in their own words:
    # the end of `after_emphasis`, and nothing on every other line. Carried so a
    # destination can lay it out in a direction of its own. Kept out of every
    # dump, because the sentence says it already.
    note: str = Field(default="", exclude=True)
    # A state the line's subject left and the state it arrived in, said the way
    # the flag table says them: struck through and picked out, so a change
    # reads as a change wherever it appears on the page.
    moved_from: str = ""
    moved_to: str = ""
    # The minute this line is about, where it is about one - the onset names a
    # single minute out of ninety. Carried as the value it is rather than as a
    # link: a destination with a table of minutes points at the row, and one
    # without simply reads the sentence.
    names_minute: str = ""
    # The address this line is about, where it is about one - so far, the pull
    # request a proposed fix can be read at. Carried for the same reason as the
    # minute, and separate from the marked word for a sharper one: on a failed
    # attempt the marked word is the refusal, so a destination that linked
    # whatever a line happened to mark would offer a reader prose to click on.
    names_url: str = ""
    # The other incident this line is about, where it is about one - so far, the
    # closest match memory found. Carried as the id rather than as a link, as the
    # minute is: a destination with a page per incident leads there, and one
    # without simply reads the sentence.
    names_incident: str = ""
    # The candidate this line acted for, where it names one - which hypothesis,
    # and the words naming it in `text`. Carried so a destination with labels
    # of its own for the candidates - the write-up's `C3` - can say it by the
    # label, rather than beside a row going by one name in words of another.
    names_candidate: CandidateNamed | None = None
    # A sentence to show under the line rather than in it - so far, what
    # Code-Fix said of the code where no pull request holds its explanation,
    # labelled as a reading nothing ran so it is not taken for a plan of
    # Argus's. Markdown, as Code-Fix wrote it for a pull request's body. Left
    # out of `said_in_full`: the postmortem carries it already.
    aside: str = ""
    # Each word of the line as it is shown that opens somewhere, and where - so
    # far, a revision the incident read, said short and leading to its commit.
    # Set where a line is shown (`shown`) and nowhere else: the record and what
    # a model is told name the revision as written, and link nothing.
    links: dict[str, str] = Field(default_factory=dict)
    # Whether this line is outside the walk: there because a person wrote or
    # pressed something, or because the relay could not post, rather than at a
    # step the walk takes whoever is watching. Where such a line lands among the
    # walk's - and whether it is there at all - is a matter of timing, so a
    # destination numbering the walk's lines numbers these apart: counted with
    # them, a message written a second earlier renumbers everything after it.
    # Required, for the reason `may_rule_out` is: a line that forgot to say would
    # be counted as the walk's.
    outside_the_walk: bool
    # Whether the marked part was written in Markdown - so far, a model's answer
    # to a question from the thread. Said rather than rendered here: each
    # destination renders it in its own markup, and one that set it apart as a
    # word would wrap paragraphs and lists in one emphasis.
    emphasis_is_markdown: bool = False
    # How many identical looks this line stands for. The wait polls every few
    # seconds and says the same thing each time; a dozen rows saying it is
    # noise, and none at all is a page that looks stuck.
    repeated: int = 1
    buckets: list[BucketRow] = []
    log_lines: list[LogLine] = []
    changes: list[ChangeEvent] = []
    flag_changes: list[FlagChange] = []
    # The explanations formed in one breath. A list rather than a line each,
    # because an investigation arrives at its candidates together and ranks
    # them against one another - split apart they read as three separate
    # findings, and the ranking loses the comparison it was made in.
    candidates: list[CandidateLine] = []
    # What a request for evidence asked for, where the line is one - so a
    # destination can pair it with the read that answered it without matching
    # on its words, as `kind` lets it style a line.
    channel: RetrievalChannel | None = None
    # The class of change a read of Argus's own found none of, where it found
    # none (`NO_CHANGE_OF_ANY_KIND` and the rest) - what a document that rules
    # it out leads with. Left out of `text`: the line says what came back, and
    # this is what that rules out.
    rules_out: str = ""
    # Whether a document may rest a rule-out on this line, as the event it was
    # said from declares (`may_rule_out`). Required: every line is said from an
    # event, and a default would hide a line that forgot to carry it.
    may_rule_out: bool
    # What the undo of an action judged refuted did, in its own words, where the
    # line says one - "monthly-spend-feature was put back ON" - and nothing on
    # every other line. Said in `text` after the verdict as well: a document
    # crediting the put-back alone says this, since the verdict beside it is the
    # one thing on the line a document may fault.
    put_back: str = ""


class Said(NamedTuple):
    """What one event's line says and who says it - the part of a line
    that differs by the kind of event. Only an action taken moves anything,
    and not every line marks something, so those three default to nothing."""

    who: str
    text: str
    emphasis: str = ""
    moved_from: str = ""
    moved_to: str = ""


def set_apart(text: str, emphasis: str) -> tuple[str, str, str]:
    """`text` split around the one word the page marks, as three plain strings.

    Three strings rather than a marked-up one, because a view that returned
    HTML would be a view that could inject it - and the template can put a tag
    around the middle of three perfectly well.

    A word that is not in the sentence is not marked: the whole line comes back
    as the first part, which renders exactly as it reads now.
    """
    if not emphasis or emphasis not in text:
        return text, "", ""

    before, _, after = text.partition(emphasis)

    return before, emphasis, after

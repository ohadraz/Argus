"""The evidence the model is shown: each kind of it under its heading, and what
is said beneath its rows.

The rows, their labels and the order the kinds come in are `citations`', which
the page lists them from as well. The headings, and what the writer is told of
the rows, are said here alone.
"""

from __future__ import annotations

from typing import Final, NamedTuple

from evidence_contract import DeploymentComparison
from narration import changes_not_listed, no_logs_listed
from postmortem_contract import CitedEvidence
from wording import A_REVISION, said_as_a_list, short_form, the_revision_named

from postmortem_writing.answer import CAUSE_IN_PLAIN_WORDS_FIELD, ROOT_CAUSE_FIELD
from postmortem_writing.citations import (
    EvidenceKind,
    the_deployment_changes_labelled,
    the_evidence_by_kind,
    the_load_confirmed,
)
from postmortem_writing.estimate import DemandLevels
from postmortem_writing.evidence import DeploymentChangesRecord, IncidentEvidence
from postmortem_writing.figures import the_evidence_named
from postmortem_writing.labels import CODE_READING_PREFIX, label_of
from postmortem_writing.measuring import Measurements
from postmortem_writing.nothing import NOTHING
from postmortem_writing.revisions import revisions_of
from postmortem_writing.undetermined import named_no_cause

# What another agent's words are not, said where its rows are shown. The
# candidates' "the shop itself kept serving normally" and Code-Fix's "samples
# stop while the shop keeps serving" came back in thirteen root causes of
# fifteen as what happened.
_NOT_WHAT_HAPPENED: Final = "is not what happened unless a row of the record shows it"

_WHAT_ARGUS_DID: Final = "What Argus did, in order"


class _Heading(NamedTuple):
    """A heading of the record's evidence: what the rows beneath it are, and
    what the writer is told of them after that, joined as the record says
    them - kept apart because only what they are is said beside a citation."""

    what: str
    told: str = ""

    def as_the_record_heads_it(self) -> str:
        return f"{self.what}{self.told}:"


# Said where a person wrote in the thread. Not told how a message is taken in,
# write-ups of an incident a person reported over in its thread read the steps
# after the message as Argus pressing on regardless - that it never took the
# report in, or was preparing to act on the flag the person had turned off.
_A_MESSAGE_NEVER_STOPS_A_STEP: Final = (
    "A person's message never stops a step already running: between steps, Argus "
    "starts no new one while a message waits to be answered."
)

# Said beneath what Code-Fix read. Its reading was restated more absolutely
# than it was given, both ways: "nothing in main does that" became "nothing in
# the running code works it out", and "by default it only reports" became
# "report-only".
_SAY_IT_NO_WIDER_THAN_IT_WAS_READ: Final = (
    "Say what the files Code-Fix read do, with the conditions it gives - a "
    "default as a default, never as all it does - and no wider: 'nothing in the "
    "files it read', never 'nothing in the code'."
)

# Beneath the candidates where none names a cause, whose fields the tool then
# leaves out (`submit_postmortem_for`): the other fields' descriptions still
# speak of the root cause, and a model not told who writes it is left to guess.
_NO_CAUSE_NAMED: Final = (
    f"No candidate names a cause, so the document itself says the cause was not "
    f"determined, in {ROOT_CAUSE_FIELD} and {CAUSE_IN_PLAIN_WORDS_FIELD}, and you are not "
    f"asked for either: where a field speaks of {ROOT_CAUSE_FIELD}, that is what it says.")


def the_evidence_told(evidence: IncidentEvidence, measured: Measurements) -> list[str]:
    """Every piece of evidence as the model is shown it: each kind under its
    heading, each row under its label, and what is said beneath them."""
    return [
        line
        for heading, cited, beneath in _the_evidence_under_its_headings(evidence, measured)
        for line in ["", heading.as_the_record_heads_it(),
                     *(f"  - [{_its_labels(each)}] {_under_its_label(the_evidence_named(each))}"
                       for each in cited),
                     *([] if beneath is None else [f"  - {beneath}"]),
                     # Under the timeline and in no bullet of its own: it
                     # says how every line above it was ordered, and is
                     # none of them.
                     *([_A_MESSAGE_NEVER_STOPS_A_STEP]
                       if heading.what == _WHAT_ARGUS_DID and evidence.people_wrote
                       else [])]]


def _its_labels(cited: CitedEvidence) -> str:
    """The label a piece of evidence is shown under, and every other it goes by:
    `C1, also C2`."""
    return ", also ".join([cited.label, ", ".join(cited.also)] if cited.also else [cited.label])


def _under_its_label(text: str) -> str:
    """A row of several lines - a diff - with each line after the first
    indented under the row's label, so they read as the row's and not as rows
    of their own."""
    return text.replace("\n", "\n      ")


def the_headings_of(evidence: IncidentEvidence, measured: Measurements) -> dict[str, str]:
    """What the heading each piece of evidence is listed beneath says it is,
    by its label - what kind of row it is, and whose words - without what the
    writer is told of it there.

    What the grounding judge reads beside a citation, as the page says a row
    by what it is: shown a bare label, it took a step citing Code-Fix's
    reading for a claim said flat. Not the writer's instruction: beside a
    claim, "not what happened unless a row shows it" argues the very flag
    the heading is there to answer.
    """
    return {cited.label: heading.what
            for heading, cited_of_a_kind, _ in _the_evidence_under_its_headings(evidence, measured)
            for cited in cited_of_a_kind}


def _the_evidence_under_its_headings(
        evidence: IncidentEvidence, measured: Measurements
) -> list[tuple[_Heading, list[CitedEvidence], str | None]]:
    """The evidence under the heading the model reads it beneath, in the order
    it is shown (`the_evidence_by_kind`), with what is said beneath its rows -
    `None` where nothing is.

    The narration, the changes, the logs, the candidates and the actions are
    shown whether or not they hold anything: a heading over nothing tells the
    model there is something it has failed to see. Empty, the narration, the
    candidates and the actions say none - nothing happened, and that is what
    happened. The changes and the logs say what came of reading them instead,
    in the page's words: "none" there reads as asked and nothing there, and a
    model told that of a deploy history nobody asked says no change preceded
    the onset. The changes say it of each kind with no row, beneath the rows
    of the other: a toggle alone says nothing of the deploys, and is read as
    though it did.
    """
    return [(_the_heading_of(kind, evidence), cited,
             _what_is_said_beneath(kind, cited, evidence, measured))
            for kind, cited in the_evidence_by_kind(evidence, measured)]


def _the_heading_of(kind: EvidenceKind, evidence: IncidentEvidence) -> _Heading:
    """The heading a kind of evidence is shown beneath."""
    match kind:
        case EvidenceKind.NARRATION:
            return _Heading(_WHAT_ARGUS_DID)
        case EvidenceKind.CHANGES:
            return _Heading("Changes to production it read")
        case EvidenceKind.LOG_LINES:
            return _Heading("Log lines it read, one per message")
        case EvidenceKind.CANDIDATES:
            # Named and never cited: "cite" is what the chain's steps do with
            # evidence, and the check refuses a step citing a candidate, so a
            # header saying "cite them" was a refusal asked for.
            return _Heading("Candidates it considered, in the Investigator's words",
                            f" - name them by their labels, but cite none; what they claim "
                            f"{_NOT_WHAT_HAPPENED}")
        case EvidenceKind.ACTIONS_TAKEN:
            return _Heading("Actions it took")
        case EvidenceKind.ACTIONS_NOT_TAKEN:
            return _Heading("Actions it reached for and did not take")
        case EvidenceKind.ACTIONS_UNANSWERED:
            return _Heading("Actions it reached for that nobody can say were taken")
        case EvidenceKind.CAUSE_MEASURED:
            # Beside what Argus did about the load, and before Code-Fix's
            # reading, whose weight the line beneath sets.
            return _Heading(f"What the metrics show of the confirmed cause "
                            f"[{the_load_confirmed(evidence)}], measured by Argus")
        case EvidenceKind.DEPLOYMENT_CHANGES:
            return _Heading("What each deployment it looked into changed")
        case EvidenceKind.CODE_READING:
            # Headed by what came of it, as the page heads it: "proposed" and
            # "its test or its fix" were false where nothing was.
            return _Heading("What Code-Fix read in the source and proposed, in Code-Fix's "
                            "words - nothing ran its test or its fix"
                            if evidence.pull_request is not None
                            else "What Code-Fix read in the source, in Code-Fix's words - "
                                 "nothing ran to check it",
                            f", and what it claims {_NOT_WHAT_HAPPENED}")
        case EvidenceKind.FILES_AS_THEY_RAN:
            return _Heading("What ran, read at the revision running when the alert fired")
        case EvidenceKind.USES_OUTSIDE:
            return _Heading(f"How the code outside Code-Fix's patch uses what it changes, "
                            f"{_where_the_uses_were_read(evidence)} by Argus")


def _what_is_said_beneath(kind: EvidenceKind,
                          cited: list[CitedEvidence],
                          evidence: IncidentEvidence,
                          measured: Measurements) -> str | None:
    """What is said beneath a kind's rows - `None` where nothing is."""
    match kind:
        case EvidenceKind.NARRATION | EvidenceKind.ACTIONS_TAKEN:
            return None if cited else NOTHING
        case EvidenceKind.CHANGES:
            return changes_not_listed(evidence.deploys_reading, evidence.flags_reading,
                                      {change.kind for change in evidence.changes})
        case EvidenceKind.LOG_LINES:
            return None if cited else no_logs_listed(evidence.logs_reading)
        case EvidenceKind.CANDIDATES:
            return (_NO_CAUSE_NAMED if named_no_cause(evidence)
                    else None if cited else NOTHING)
        case EvidenceKind.CAUSE_MEASURED:
            # Listed only where a candidate was confirmed as the load.
            confirmed = the_load_confirmed(evidence)
            return (None if confirmed is None
                    else _the_load_is_the_root_cause(confirmed, demand=measured.demand))
        case EvidenceKind.DEPLOYMENT_CHANGES:
            return _what_each_whole_diff_leaves_as_it_was(evidence, cited)
        case EvidenceKind.CODE_READING:
            return " ".join(note for note in (
                _SAY_IT_NO_WIDER_THAN_IT_WAS_READ,
                _what_its_branch_did_not_hold(evidence),
                _what_it_read_as_it_ran(evidence),
                _the_diffs_of_what_it_names(evidence, the_deployment_changes_labelled(evidence)))
                            if note) or None
        case EvidenceKind.USES_OUTSIDE:
            return " ".join(note for note in (
                f"Where [{label_of(CODE_READING_PREFIX, 1)}] says otherwise of these lines, "
                f"they stand.",
                _what_the_uses_say_of_what_ran(evidence)) if note)
        case (EvidenceKind.ACTIONS_NOT_TAKEN | EvidenceKind.ACTIONS_UNANSWERED
              | EvidenceKind.FILES_AS_THEY_RAN):
            return None


def _what_each_whole_diff_leaves_as_it_was(evidence: IncidentEvidence,
                                           looked_into: list[CitedEvidence]) -> str | None:
    """Beneath the deployments: of each whose diff lists every file it
    changed, that a file it does not list is as it was before it - or nothing,
    where none does.

    A write-up called one side of a cause unverified three times, though the
    diff listed every file the deploy changed and the file that side rests on
    was not among them. Said only of a diff that lists them all: one cut short
    leaves the rest unknown.
    """
    said = [f"A file [{diff.label}] does not list is as it was at the revision [{diff.label}] "
            f"compares against."
            for record, diff in zip(evidence.deployment_changes, looked_into, strict=True)
            if record.lists_every_file]

    return " ".join(said) or None


def _what_its_branch_did_not_hold(evidence: IncidentEvidence) -> str | None:
    """Beneath what Code-Fix read: that the branch it read does not contain the
    revision that ran, and what follows - or nothing, where it does or nobody
    established it.

    Production ran a revision deployed from a branch never merged into the one
    Code-Fix read. A write-up's thinking saw it and its answer dropped it:
    nothing it was shown said that merged, the fix changes what runs only once
    a deploy carries it.
    """
    reading = evidence.code_reading
    if reading is None or reading.holds_what_ran is not False or reading.branch_read is None:
        return None

    return (f"[{label_of(CODE_READING_PREFIX, 1)}] was written against "
            f"{reading.branch_read}, which does not contain the revision running "
            f"when the alert fired: merged, its fix changes what runs only once a "
            f"deploy carries it.")


def _the_diffs_of_what_it_names(evidence: IncidentEvidence,
                                looked_into: list[CitedEvidence]) -> str | None:
    """Beneath what Code-Fix read: each revision it names whose own diff was
    read, and the row that diff is - or nothing, where it names none.

    Code-Fix reads a branch, and says when the deployed revision is not one it
    read. A write-up then asked somebody to check what that revision holds,
    beside the diff showing it: the reading and the diff were both in front of
    it, and nothing between them said they were about one revision. Only where a
    comparison was made is there a diff to say: of that deployment, or, where it
    changed the settings alone, of the change of revision before it, whose files the
    answer then names.

    Once per diff, by the spelling the reading uses first: a reading that names
    a revision whole and again by its short form is naming one revision, and a
    sentence for each spelling told the model the same thing twice.
    """
    if evidence.code_reading is None or evidence.code_reading.explanation is None:
        return None

    reading = label_of(CODE_READING_PREFIX, 1)
    named = A_REVISION.findall(evidence.code_reading.explanation)
    tied: dict[str, str] = {}
    for record, diff in zip(evidence.deployment_changes, looked_into, strict=True):
        if not _shows_its_revision_s_diff(record):
            continue
        for short in named:
            if the_revision_named(short, frozenset({record.revision})) == record.revision:
                tied.setdefault(diff.label, f"[{reading}] names revision {short} and "
                                            f"[{diff.label}] is that revision's own diff - say "
                                            f"what it shows rather than ask for it to be "
                                            f"checked.")

    return " ".join(tied.values()) or None


def _shows_its_revision_s_diff(record: DeploymentChangesRecord) -> bool:
    return (record.comparison is DeploymentComparison.COMPARED
            or (record.comparison is DeploymentComparison.SAME_REVISION and bool(record.files)))


def _what_it_read_as_it_ran(evidence: IncidentEvidence) -> str | None:
    """Beneath what Code-Fix read: the files it names that the revision that
    ran holds as the branch read does - or nothing, where there are none.

    Said rather than shown: the reading stands for what ran, and a row would
    repeat the file the reading already describes. For those files alone, and
    said so: told only that it stood for what ran, a write-up carried "nothing
    in main does that" - said of the whole branch - over to the running code.
    Not "of the branch alone" for the rest: told that, write-ups doubted what
    the record shows of other revisions, and proposed checking it.

    Said as the files it names, not ones it read: these are every file its
    reading names, and one it saw only three search lines of was said to have
    been read.
    """
    if evidence.code_reading is None:
        return None

    read = [ran for ran in evidence.code_reading.as_it_ran if ran.as_read]
    if not read:
        return None

    reading = label_of(CODE_READING_PREFIX, 1)
    branch = evidence.code_reading.branch_read or "the branch it read"
    as_it_was = "as it was" if len(read) == 1 else "as they were"
    those = "that file" if len(read) == 1 else "those files"

    return (f"[{reading}] names {', '.join(ran.path for ran in read)} on {branch} "
            f"{as_it_was} at {short_form(read[0].revision, revisions_of(evidence))}, which "
            f"ran. What [{reading}] says of "
            f"{those} holds for what ran; what it says of the rest of {branch} does not.")


def _where_the_uses_were_read(evidence: IncidentEvidence) -> str:
    """Where the lines outside Code-Fix's patch were read: on the branch it
    read, where that is known. Said "read off the code" otherwise, which is all
    there is to say."""
    reading = evidence.code_reading
    if reading is None or reading.branch_read is None:
        return "read off the code"

    return f"read on {reading.branch_read}"


def _what_the_uses_say_of_what_ran(evidence: IncidentEvidence) -> str | None:
    """Beneath the lines outside Code-Fix's patch: which of their files ran as
    the branch holds them, and so which lines hold for what ran - or nothing,
    where no revision is known to have run.

    The lines are read on the branch, and a write-up applied them to the
    revision that ran - true that once only because nothing else had changed.
    Named where they hold, and the rest said not to be known to: a file that
    differs on the branch can still hold the same lines, and said not to hold,
    a line that ran as read was once called false. F1's rest is said not to
    hold all the same - softened, that sentence sent write-ups to read code the
    evidence already showed."""
    if evidence.code_reading is None:
        return None

    compared = [use for use in evidence.code_reading.uses_outside if use.revision is not None]
    if not compared:
        return None

    branch = evidence.code_reading.branch_read or "the branch it read"
    revision = short_form(compared[0].revision or "", revisions_of(evidence))
    holding = list(dict.fromkeys(use.path for use in compared if use.as_read))
    not_holding = [path for path in dict.fromkeys(use.path for use in compared)
                   if path not in holding]

    if not holding:
        return (f"These lines were read on {branch}, not at {revision}, which ran: what they "
                f"say is not known to hold for what ran.")

    one = len(holding) == 1
    said = (f"{said_as_a_list(holding)} {'is' if one else 'are'} on {branch} as "
            f"{'it was' if one else 'they were'} at {revision}, which ran: what these lines "
            f"say of {'it' if one else 'them'} holds for what ran")

    if not not_holding:
        return f"{said}."

    return f"{said}; what they say of {said_as_a_list(not_holding)} is not known to."


def _the_load_is_the_root_cause(confirmed: str, *, demand: DemandLevels | None) -> str:
    """Beneath the load's rows: that the load against what the service had is
    the root cause, and a reading that makes requests cheaper at most
    contributes.

    What it had is the CPU only where the `demand` measured shows the CPU at
    its limit, and its capacity otherwise: adding capacity ends a saturation
    of any kind, a pool of connections as well as a CPU, so the recovery alone
    does not say which ran out.

    Why the load used it up has two answers - the capacity it met, and the
    cost of each request - and a write-up told to follow the one that leads to
    the fault followed Code-Fix's reading, which calls itself the fault. What
    changed was the load, and adding capacity ended it."""
    outgrown = "CPU" if demand is not None and demand.reached_the_cpu_limit else "capacity"

    return (f"The record confirmed [{confirmed}]: the load outgrew the {outgrown} the service "
            f"had, and adding capacity ended it. What changed before it began was the load, not "
            f"the service, so the load against that {outgrown} is the root cause; a reading that "
            f"would make requests cheaper is at most a contributing factor.")

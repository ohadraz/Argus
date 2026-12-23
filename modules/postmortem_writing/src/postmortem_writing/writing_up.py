"""One incident's write-up, from its record to the document (spec §7.6).

What the walk's write-up step is handed, bound to where the incident is read,
who answers the questions Argus cannot, and which model writes: wait until
people were told, read the incident whole, write, and count what the writing
cost.
"""

from __future__ import annotations

from collections.abc import Callable

from agent_runtime import LLMClient
from core.replay import Recorder, Replay
from core.replay import nobody as records_nothing
from postmortem_contract import PostmortemDocument

from postmortem_writing.gathering import gather_evidence
from postmortem_writing.history import IncidentHistory
from postmortem_writing.sources import Sources
from postmortem_writing.writing import write_postmortem


def write_postmortem_for(incident_id: str,
                         history: IncidentHistory,
                         sources: Sources,
                         client_for: Callable[[Replay], LLMClient],
                         judge_for: Callable[[Replay], LLMClient],
                         recorder: Recorder = records_nothing,
                         last_try: Callable[[], bool] = lambda: False,
                         *,
                         told_first: Callable[[str], None] = lambda incident_id: None
                         ) -> PostmortemDocument:
    """The postmortem for one incident: read it whole, then write.

    `history`, `sources` and `client_for` arrive as arguments rather than being
    built here. What this function does is read an incident through its record's
    port and write from it; where the record is kept, which payment provider
    answers the revenue question, and which model writes the prose, are
    decisions belonging to whoever started the process - and building them here
    would make this a path nothing could test without a vendor SDK installed.

    Every port is answered by a source that says so when it cannot answer,
    rather than reporting a zero: "this incident cost nothing" in front of a
    reader looks measured, and the document is built to tell the two apart.

    `client_for` is a factory rather than a client, because the receipt is per
    incident: the wrapper holds the incident it records for, and one client
    shared across a process would file every incident's calls under whichever
    was written up first.

    The tokens spent are read off the replay log once the document is written,
    not before: the log is the one count of every call the incident made, the
    write-up's own among them, and a total read before the writer ran left its
    calls out of a figure that claims to be all of them. Recording is done
    before a client returns, so every call the writer made is there to count.

    `judge_for` builds the grounding judge's client the same way, filing its
    calls under the incident too: they are what the write-up cost as much as
    the writer's are.

    `last_try` is asked once, before the writer is: whether this is the run's
    last try, on which a model that cannot be reached ends the write-up rather
    than the run - no later try is coming to write it up. Never, unless
    whoever started the process says.

    The incident is read whole at one moment (`IncidentHistory.whole`), so that
    every part of the evidence describes the same incident: a line published
    while it was read is in all of it or none.

    `told_first` is waited on before that moment, with the incident: when
    people were first told is read with the rest, and is on record only once
    the relay - a process of its own - has said the incident's first line. An
    incident over within seconds would otherwise be written up as one nobody
    was told about. Nothing, unless whoever started the process says.
    """
    told_first(incident_id)

    evidence = gather_evidence(incident_id, history.whole(incident_id))

    document = write_postmortem(
        evidence, sources, client_for(Replay(incident_id, recorder)),
        judge=judge_for(Replay(incident_id, recorder)),
        outage_ends_it=last_try()
    )

    return document.model_copy(update={"tokens_spent": history.tokens_spent(incident_id)})

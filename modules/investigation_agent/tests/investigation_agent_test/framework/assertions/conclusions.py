"""What an investigation concluded, and what it said as it concluded it.

Asked alike of the loop and of the onset's judgement, which can end an
investigation before the loop asks the model anything: a disproof, a candidate's
number and the minute said to begin the incident are the same claims whichever
of the two made them.
"""

from __future__ import annotations

from argus_testkit import Assertion
from core import to_iso
from incident_events import AnchoredOnTheAlarm, HypothesisFormed, IncidentEvent, OnsetDetected
from investigation_contract import Findings


def the_alarm_was_disproven_over(signals: tuple[str, ...]) -> Assertion[Findings]:
    """That the window was reported as contradicting the alarm, and over what.

    The signals are half the assertion rather than decoration. A disproof is read
    by people and resolved against nothing, so one that named no signals - or
    named a signal nobody judged - is indistinguishable from a sound one, and
    this is the only place the difference is visible.
    """
    def assertion(findings: Findings) -> bool:
        if findings.disproof is None:
            raise AssertionError(
                "Expected the window to have disproven the alarm, and nothing "
                "reported a disproof - so the incident would hand a human a "
                "service that was well throughout."
            )

        if findings.disproof.signals_judged != signals:
            raise AssertionError(
                f"Expected the disproof to have been made over [{signals}], and it "
                f"names [{findings.disproof.signals_judged}]."
            )

        if findings.disproof.minutes_judged < 1:
            raise AssertionError(
                f"Expected a disproof made over minutes that were actually read, "
                f"and it reports [{findings.disproof.minutes_judged}] - an alarm "
                f"closed on an empty window is closed on no evidence."
            )

        return True

    return assertion


def the_disproof_spans(earliest_minute: str, latest_minute: str) -> Assertion[Findings]:
    """That the disproof says it was made from `earliest_minute` to
    `latest_minute` - the ends a reader weighs it by, since nothing later can
    check it."""
    def assertion(findings: Findings) -> bool:
        if findings.disproof is None:
            raise AssertionError(
                f"Expected a disproof from [{earliest_minute}] to [{latest_minute}], "
                f"got none."
            )

        said = (to_iso(findings.disproof.earliest_minute),
                to_iso(findings.disproof.latest_minute))

        if said != (earliest_minute, latest_minute):
            raise AssertionError(
                f"Expected the disproof to span [{earliest_minute}] to "
                f"[{latest_minute}], and it spans [{said[0]}] to [{said[1]}]."
            )

        return True

    return assertion


def the_candidates_are_numbered(*numbers: int) -> Assertion[Findings]:
    def assertion(findings: Findings) -> bool:
        numbered = [candidate.number for candidate in findings.candidates]
        if numbered != list(numbers):
            raise AssertionError(
                f"Expected the candidates numbered [{list(numbers)}], and they were "
                f"numbered [{numbered}]."
            )

        return True

    return assertion


def the_onset_published_was(published: list[IncidentEvent], onset: str) -> Assertion[object]:
    def assertion(dont_care_result: object) -> bool:
        detected = [event for event in published if isinstance(event, OnsetDetected)]
        if not detected:
            raise AssertionError("Expected the onset to be published, and it was not.")

        detected_onset = detected[0].onset
        if detected_onset != onset:
            raise AssertionError(f"Expected the onset [{onset}], got [{detected_onset}].")

        return True

    return assertion


def the_anchor_published_was(published: list[IncidentEvent],
                             minute: str) -> Assertion[object]:
    """The minute the investigation said it looked from."""
    def assertion(dont_care_result: object) -> bool:
        anchored = [event.minute for event in published
                    if isinstance(event, AnchoredOnTheAlarm)]
        if anchored != [minute]:
            raise AssertionError(
                f"Expected the investigation to say it looked from [{minute}], and it "
                f"said [{anchored}]."
            )

        return True

    return assertion


def nothing_was_published_as_the_start(published: list[IncidentEvent]) -> Assertion[object]:
    """No onset, where nothing dated the incident."""
    def assertion(dont_care_result: object) -> bool:
        detected = [event.onset for event in published if isinstance(event, OnsetDetected)]
        if detected:
            raise AssertionError(
                f"Expected nothing to be published as when an incident nothing dated "
                f"began, and [{detected}] was - so the record dates it from the moment "
                f"the alarm went off."
            )

        return True

    return assertion


def the_candidates_published_are_numbered(published: list[IncidentEvent],
                                          *numbers: int) -> Assertion[object]:
    def assertion(dont_care_result: object) -> bool:
        numbered = [event.number for event in published if isinstance(event, HypothesisFormed)]
        if numbered != list(numbers):
            raise AssertionError(
                f"Expected the candidates published numbered [{list(numbers)}], and they "
                f"were numbered [{numbered}]."
            )

        return True

    return assertion


def the_only_candidate_says(expected: str) -> Assertion[Findings]:
    """The one candidate a stopped investigation forms, and what it blames.

    Asserted on the summary because that is the sentence a person picking the
    incident up reads first, and the silences this has to keep apart are a
    phrase apart in it: "no metrics were retrieved" is what an empty answer
    earns, a read nobody could take must not borrow it, and minutes that were
    read and held no departure are neither.
    """
    def assertion(findings: Findings) -> bool:
        summaries = [candidate.summary for candidate in findings.candidates]

        if len(summaries) != 1:
            raise AssertionError(
                f"Expected one candidate from an investigation that stopped, got "
                f"{summaries}."
            )

        if expected not in summaries[0]:
            raise AssertionError(
                f"Expected the candidate to say [{expected}], got [{summaries[0]}]."
            )

        return True

    return assertion

"""How Mitigation behaves: the settings it declares, and the longest it waits with
nothing measured, which the worker's lease is stated by too."""

from __future__ import annotations

from typing import Final, Self

from core import DeclaredSettings
from pydantic import Field, model_validator

# The longest Mitigation stands by with nothing measured: a change still
# arriving, a read tier not answering. Named because two settings are stated in
# terms of it - the wait itself, and the lease a stopped worker's run sits
# unwalked for (`orchestrator.worker.RunSettings`).
VERIFICATION_TIMEOUT_SECONDS: Final = 180.0


class MitigationSettings(DeclaredSettings):
    """How Mitigation behaves against the provider and the service.

    How far back a window of recent changes reaches, how long it waits while
    nothing has been measured, and how often it may act on one subject. Not how
    long the service is watched for: that is measured off the window the service
    answers with, and how late the metrics source reports a minute
    (`evidence_contract.EvidenceWindows`), which the worker's root hands over.

    Not whose a change was. The platform's and the provider's adapters say so on
    each change, since only they know the name Argus goes by there.
    """

    # How far back Mitigation looks for the flag change or the deployment an
    # incident is about - one span for both histories, so that which change is
    # undone never depends on which of them reached further. Far shorter than
    # `change_lookback_minutes`, and deliberately so: that one asks "how far back
    # may a cause plausibly lie" for an investigation, where this asks "what did
    # someone just change" about an incident happening now. Widening it makes an
    # ambiguous environment - two flags changed, so no action - the common case
    # rather than the exception.
    mitigation_change_lookback_minutes: int = Field(default=60, gt=0)

    # How long Mitigation waits while nothing has been measured - a change still
    # arriving, a read tier that will not answer. It is not how long the service
    # is watched for: that is measured off the window the service answers with
    # (§16), because how many clear minutes a recovery has to show is a fact
    # about the incident and a flapping service needs more of them than any
    # figure anybody would pick. What is left here is the stretch with no window
    # to measure anything from, where a configured bound is the only bound there
    # is. Long enough to cover a rolling update reaching every replica.
    mitigation_verification_timeout_seconds: float = Field(
        default=VERIFICATION_TIMEOUT_SECONDS, gt=0.0
    )

    # How often one incident may apply one kind of mitigation to one subject.
    # The control a repeatable mitigation needs: a restart can be taken again
    # and again, each one buying a few minutes, and a restart loop is the
    # failure mode operators actually guard against. One by default, and low on
    # purpose - a second attempt on a subject the first did not fix is a
    # hypothesis the evidence has already answered, and the walk has other
    # candidates to spend its time on.
    mitigation_attempts_per_subject: int = Field(default=1, gt=0)

    # How long after a flag is written it is in force on the service. Nothing for a
    # service that reads its flags on every request; for one that holds what it read,
    # as long as it holds it. The minutes in between are served under the old value,
    # so a verdict read off them would put a right revert back.
    mitigation_flag_in_force_after_seconds: float = Field(default=0.0, ge=0.0)

    @model_validator(mode="after")
    def _a_flag_is_in_force_within_the_wait(self) -> Self:
        """Refuses a flag that takes longer than a change is waited for: every
        revert would be handed to a person as one that never arrived."""
        if (self.mitigation_flag_in_force_after_seconds
                > self.mitigation_verification_timeout_seconds):
            raise ValueError(
                f"mitigation_flag_in_force_after_seconds "
                f"({self.mitigation_flag_in_force_after_seconds:g}) must be no longer than "
                f"mitigation_verification_timeout_seconds "
                f"({self.mitigation_verification_timeout_seconds:g}), which is how long a "
                f"change is waited for"
            )

        return self

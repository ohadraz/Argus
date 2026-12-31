"""The steps of a refusal, wherever one is stored: one for each reason a refusal came to be
able to give since the first shape, and one for a reason that left.

Here once, because a refusal is stored in the event that says it and in the postmortem
that lists it, and each lists these among its own steps in the order it took them
(`core.stored`). Every one leaves the row as it stands: each reason a row gives is one
still, and the step is for the reader of the release before, which cannot read the new one.
"""

from __future__ import annotations

from typing import Final

from core.stored import as_it_stands

with_no_record_unread: Final = as_it_stands(
    "stored before a refusal could be that a record had gone unread")

with_no_metrics_unread: Final = as_it_stands(
    "stored before a refusal could be that the metrics had gone unread")

with_no_flag_changed_only_since: Final = as_it_stands(
    "stored before a refusal could be that a flag had changed only since the incident began")

with_no_service_back_first: Final = as_it_stands(
    "stored before a refusal could be that the service had come back first")

from_before_a_newer_deploy_refused: Final = as_it_stands(
    "stored before a rollback could be refused for a revision deployed since the incident "
    "began")

# The reason that left. No row gives it: a candidate whose action was taken was always
# passed over before anything could refuse it.
with_no_action_tried_too_often: Final = as_it_stands(
    "stored while a refusal could be that an action had been tried often enough")

from_before_a_blamed_deploy_was_compared: Final = as_it_stands(
    "stored before a rollback could be refused because the newest deployment is not the one "
    "blamed")

from_before_a_ceiling_refused: Final = as_it_stands(
    "stored before a scale-out could be refused at its autoscaler's ceiling")

from_before_a_change_of_who_gets_a_flag_refused: Final = as_it_stands(
    "stored before a refusal could be that what changed was who gets the flag")

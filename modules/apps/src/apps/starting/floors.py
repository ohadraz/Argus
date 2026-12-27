"""A similarity floor, refused where it was measured for another embedding model
than the one it would be used with."""

from __future__ import annotations

from core import DeclaredSettings


def the_floor_is_its_models(settings: DeclaredSettings, *, model: str, floor: str) -> None:
    """Refuses to start where a deployment names an embedding model of its own and
    leaves the floor its search is held to as it was: `model` and `floor` are the
    names of the two fields on `settings`.

    How near a passage or a record has to be is measured for one model, and another
    scores the same pair differently. A floor kept from the model before it can
    refuse what the new one really finds, and an empty answer looks like nothing
    being there. Set to the same figure it is accepted: whoever set it has said it
    holds for the model named beside it.

    Asked by a process that searches, where it starts, and never where the settings
    are built: what measures a new model's floor builds them with the model alone.
    """
    measured_for = type(settings).model_fields[model].default
    named = getattr(settings, model)

    if named != measured_for and floor not in settings.model_fields_set:
        raise ValueError(
            f"{model.upper()} is [{named}] and {floor.upper()} is not set: the "
            f"{getattr(settings, floor)} it would be searched with was measured for "
            f"[{measured_for}]. Measure a floor for the model named, and set it beside it"
        )

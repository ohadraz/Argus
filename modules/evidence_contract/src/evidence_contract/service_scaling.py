"""How many replicas a service asks for, and the most its autoscaler may (spec §13)."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict


class ServiceScaling(BaseModel):
    """What sizes a service: the replicas its deployment is asked to run now, and the most
    its autoscaler may ask for, or `None` where no autoscaler sizes it.

    A platform that could not say is raised by whoever reads it, and is never a `None`
    here: a service nothing sizes may be made larger, and one nobody could read may not
    keep what it is given.
    """

    model_config = ConfigDict(frozen=True)

    replicas_wanted: int
    ceiling: int | None

    @property
    def is_at_its_ceiling(self) -> bool:
        """Whether its autoscaler would take back every replica added."""
        return self.ceiling is not None and self.replicas_wanted >= self.ceiling

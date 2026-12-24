"""Each vendor that several processes reach, chosen once for all of them (spec §20.1).

A module per port, named for the port - and one per side where a process may
reach one side and never the other. Each hands out its adapter typed as the port,
under names that say no vendor, so swapping a vendor edits its adapter and the
module here, and a vendor that falls short of its port is a type error here
rather than in every root. A vendor that one root alone builds is chosen in that
root.

What belongs here is which vendor answers, and how it is built from its settings.
The settings are the root's to build and hand over: a process's variables are
found by reading its root. A loop, a pool, or anything that ties one part of Argus
to another, is not a choice of vendor and is not here. What several processes
wait for as they start is `apps.starting`'s.

No process: nothing here is started and nothing here has an extra. A module here
runs in whichever process imports it, and each such process installs what it
imports. So this file imports nothing, or every process would run all of it.
"""

from __future__ import annotations

__all__: list[str] = []

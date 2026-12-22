#!/bin/sh
# Every Argus image starts here. On a simulated clock every party has to agree
# on one epoch, and compose cannot compute a value at `up` - so the free demo's
# `epoch` one-shot writes it to a file on a shared volume, and this exports it
# before the process starts. With no file (the paid demo) nothing is exported,
# and the process reads the real clock.
#
# With no arguments, the image's own process runs; with some, they run instead
# (the janitor's cleanup script, a one-off command).
set -eu

if [ -f "$ARGUS_CLOCK_EPOCH_FILE" ]; then
    SIM_CLOCK_EPOCH=$(cat "$ARGUS_CLOCK_EPOCH_FILE")
    export SIM_CLOCK_EPOCH
fi

if [ "$#" -eq 0 ]; then
    exec python -m "apps.$ARGUS_PROCESS"
fi
exec "$@"

#!/bin/sh
# The compose demos' janitor: closes the pull requests Argus opened and deletes
# its branches (`scripts/clean_the_repository.py`) once on the way up, before
# the write tier may propose anything, and once more on the way down, while the
# network is still there. `down`, and Ctrl+C on a foreground `up`, both stop it
# with SIGTERM, so either way the cleanup runs; a demo killed outright is
# cleaned by the next `up`.
#
# Healthy once the first cleanup is done, which is what the write tier waits on.
set -u

THE_FIRST_CLEANUP_IS_DONE=/tmp/cleaned

clean() {
    python -m scripts.clean_the_repository
}

on_the_way_down() {
    clean
    exit 0
}

trap on_the_way_down TERM INT

clean
touch "$THE_FIRST_CLEANUP_IS_DONE"

# Waits in the background and on `wait`, which a signal interrupts, so the trap
# runs at once rather than after the sleep.
while :; do
    sleep 3600 &
    wait $!
done

# Postgres on the stack's clock. The official image plus libfaketime, which the
# compose file turns on with `LD_PRELOAD` and points at the clock writer's spec -
# see `sim-clock` in the Target Environment's compose file. Argus's own copy
# rather than that repo's: the Target Environment stands up without Argus, and
# Argus's database should not be built from somebody else's directory.
#
# libfaketime is built here rather than installed, to leave out its faked waits
# (`FAKE_SLEEP`). Those wrap every blocking call - `epoll_wait` among them, which
# is where a backend waiting on a lock sits - and hand anything that reads the
# clock inside one the wall's time. Postgres reads it inside one: its alarm for
# `deadlock_timeout`, `lock_timeout` and `statement_timeout` fires there, finds
# the wall behind the simulated deadline it set, and sets itself again for the
# whole difference - so a deadlock went unnoticed for as long as the simulated
# clock was ahead, twenty minutes on a CI shard, measured 2026-12-21. The faked
# waits only matter with a speed factor, which this stack never gives
# libfaketime: its clock moves by the offset the clock writer rewrites.
FROM postgres:16 AS libfaketime

ARG LIBFAKETIME_RELEASE=0.9.14

RUN apt-get update \
    && apt-get install -y --no-install-recommends build-essential ca-certificates curl \
    && curl -fsSL "https://github.com/wolfcw/libfaketime/archive/refs/tags/v${LIBFAKETIME_RELEASE}.tar.gz" \
       | tar -xz -C /tmp \
    && sed -i 's/ -DFAKE_SLEEP//' "/tmp/libfaketime-${LIBFAKETIME_RELEASE}/src/Makefile" \
    && make -C "/tmp/libfaketime-${LIBFAKETIME_RELEASE}/src" libfaketime.so.1 \
    && cp "/tmp/libfaketime-${LIBFAKETIME_RELEASE}/src/libfaketime.so.1" /libfaketime.so.1

FROM postgres:16

# At one path whatever the architecture, which the compose file's preload names:
# a preload naming a path that is not there is ignored with a warning nobody
# reads, and the container would run on the real clock.
COPY --from=libfaketime /libfaketime.so.1 /usr/local/lib/libfaketime.so.1

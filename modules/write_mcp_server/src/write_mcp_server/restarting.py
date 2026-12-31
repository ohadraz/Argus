"""Restarting the service through the deployment platform (spec §7.3, §12.1).

The write tier's second action. Everything above the port sees a service name
going in and a new process start time coming back.

Shaped like Argo CD's own restart, which is not an endpoint but a **resource
action**: a Lua script the server runs against the live resource, stamping
`kubectl.kubernetes.io/restartedAt` on the pod template so that Kubernetes rolls
it - exactly as `argocd app actions run APPNAME restart --kind Deployment` does.
How it is asked for is the platform port's adapter's. A deployment on something
else - the Kubernetes API directly, systemd, a platform of its own - replaces the
adapter and nothing here.

Restarting is deliberately not "ask and return". The action returns as soon as
the platform has patched the template, which is before a single pod has rolled,
so a caller that trusted it would re-query the metrics against the process that
is still leaking, watch memory stay where it was, and refute a hypothesis that
was right. Waiting for the start time to move is what says that the restart landed,
and all that it says: a pod just made serves nobody yet, so whoever judges what the
restart did waits for the rollout first.

The start time is the platform's own answer to "did the restart land", read per
service. One gauge at one address says what the alerting service is doing
whoever the restart was addressed to, so a dependency restarted perfectly well
would report a reading that never moved.
"""

from __future__ import annotations

import logging
import time
from typing import Final

from core import Sleep, Stopwatch
from deployment_platform import (
    DeploymentPlatformError,
    DeploymentPlatformWrites,
    a_platform_refusal,
)
from mitigation_contract import (
    A_CHANGE_TAKES_AT_MOST,
    ChangeRefused,
    RestartedService,
    with_what_it_left,
)

logger = logging.getLogger(__name__)

# How often to look whether the platform has made a new pod, and how long to wait
# between two looks: the bound on "it never landed". What is looked at is when the
# newest pod was made, which moves as soon as the platform makes one however slowly the
# service then starts, so more looks would find nothing more. `A_CHANGE_TAKES_AT_MOST`
# ends them sooner on a platform that is slow to answer.
_LOOKS: Final = 60
_SECONDS_BETWEEN_LOOKS: Final = 1.0


class ServiceNotRestarted(ChangeRefused):
    """The service did not come back under a new process, whatever the reason.

    One exception for an unreachable platform, a rejected credential, a
    refused action and a rollout that never completed, because the caller's
    next move is the same for all four: the restart did not happen, so nothing
    downstream may proceed as though it had. A restart reported optimistically
    would have Mitigation judge a hypothesis against a service nothing was done
    to - and, worse, read the leak still climbing as evidence that restarting
    does not help.
    """


def _not_restarted(said: str, error: DeploymentPlatformError, *,
                   asked_to_change: bool) -> ServiceNotRestarted:
    """This module's failure, of the kind `a_platform_refusal` decides.

    One exception still, because what a caller does about this restart is
    unchanged: it did not happen. What the kind adds is about the estate and
    the other actions - whether anything was changed, and whether the platform
    they share is answering at all.

    Reached only up to the restart request, and never with anything left
    behind: nothing before the restart changes anything. Once the platform has
    taken the action, pods may be rolling this second and nothing here can
    establish whether they are - so a walk that narrowed to another action
    would measure its recovery against a service that may be coming back on
    its own, and confirm a hypothesis the restart had answered. The failures
    after that point raise `ServiceNotRestarted` plainly and escalate, which is
    the honest report of a state Argus cannot describe.
    """
    return ServiceNotRestarted(a_platform_refusal(said, error, asked_to_change=asked_to_change,
                                                  left_behind=None))


def restart_service(service: str,
                    platform: DeploymentPlatformWrites,
                    *,
                    sleep: Sleep = time.sleep,
                    now: Stopwatch = time.monotonic) -> RestartedService:
    """Restarts `service` and waits until the platform has made it a new pod, which
    need not be serving yet.

    Returns the new process start time, which is the only evidence that the
    restart landed: memory falling is ambiguous - the process restarted, or the
    traffic dropped - and without the start time a caller cannot tell a restart
    that did not happen from one that happened and did not help.

    Raises `ServiceNotRestarted` unless the platform accepted the action *and*
    the start time moved within sixty looks, and within `A_CHANGE_TAKES_AT_MOST` of
    being asked for the restart: by `now` as well as by a count, which alone would
    take longer the slower the platform answers. There is no undo descriptor and no
    field for one: a restart changes no persistent state, so there is nothing to
    put back (§13).
    """
    by = now() + A_CHANGE_TAKES_AT_MOST.total_seconds()

    try:
        was_started_at = platform.newest_pod_started_at(service)
    except DeploymentPlatformError as error:
        # The first thing a restart does is ask what is serving, so on a
        # platform that is down this is where it finds out - and an action that
        # never reached the request would otherwise report nothing about the
        # platform at all. Nothing has been asked for yet, so the mark is honest.
        raise _not_restarted(
            f"could not read what is serving [{service}]: {error}", error,
            asked_to_change=False
        ) from error

    try:
        platform.restart(service)
    except DeploymentPlatformError as error:
        raise _not_restarted(f"could not restart [{service}]: {error}", error,
                             asked_to_change=True) from error

    started_at = _wait_until_a_new_pod_is_made(service, was_started_at, platform,
                                               by=by, sleep=sleep, now=now)

    logger.info("service restarted", extra={"service": service})

    return RestartedService(service=service, process_start_time_seconds=started_at)


def _wait_until_a_new_pod_is_made(service: str,
                                  was_started_at: float | None,
                                  platform: DeploymentPlatformWrites,
                                  *,
                                  by: float,
                                  sleep: Sleep,
                                  now: Stopwatch) -> float:
    """The start time of the newest pod, once it differs from that of the newest one
    before the restart: the restart landed, whether or not the pod serves yet. No look
    is begun once `now` reads `by`, or after the last of `_LOOKS`, and one begun before
    `by` is waited for.

    A *change*, not a threshold: the start time is a gauge, and a restart is
    the moment it moves. Waiting for it to exceed some instant would need the
    two clocks to agree, and they do not.

    A service that reported no start time before the restart is one this cannot
    wait for - there is nothing to see a change against - so the first reading
    after the action is taken as the answer rather than compared to nothing.

    A look nobody could answer costs that look alone. Where the last one failed, its
    failure is what is raised: nobody can say then what is serving.
    """
    unread: DeploymentPlatformError | None = None

    for look in range(1, _LOOKS + 1):
        try:
            started_at, unread = platform.newest_pod_started_at(service), None
        except DeploymentPlatformError as error:
            # Costs its look and nothing more: the platform took the restart, and one
            # lost answer says nothing of whether it landed. Said once however many looks
            # in a row it costs.
            if unread is None:
                logger.warning("what is serving could not be read", exc_info=True,
                               extra={"service": service})

            started_at, unread = None, error

        if started_at is not None and started_at != was_started_at:
            return started_at

        if look == _LOOKS or now() + _SECONDS_BETWEEN_LOOKS >= by:
            break

        sleep(_SECONDS_BETWEEN_LOOKS)

    logger.warning("restart not confirmed in time", extra={"service": service})

    if unread is not None:
        raise ServiceNotRestarted(with_what_it_left(
            f"could not confirm [{service}] restarted: {unread}", None
        )) from unread

    raise ServiceNotRestarted(with_what_it_left(
        f"[{service}] was accepted for restart but is still served by the "
        f"process that was running before",
        None
    ))

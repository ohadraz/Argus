"""The alerting platform's port, answered from memory.

Built from an `AlertingState`, and changed by nothing: the port only reads.
Everything it says is what the port promises and the port's suite pins over
both adapters - so it refuses a rule it cannot read rather than answering
normal, says of a service nothing was measured of that nothing was, answers no
series rather than refusing, and says a unit only beside the series it is the
unit of.
"""

from __future__ import annotations

from alerting_platform import AlertRuleUnreadable, RuleEvaluation
from evidence_contract import RuleSeries, ServiceUnderRule

from alerting_platform_double.state import AlertingState, HeldRule


class InMemoryAlertingPlatform:
    """An alerting platform held in memory.

    `unreachable` builds a platform nothing reaches: every evaluation is
    refused, and every series is none.
    """

    def __init__(self, state: AlertingState, *, unreachable: bool = False) -> None:
        self._rules = {held.evaluation.rule: held for held in state.rules}
        self._unreachable = unreachable

    def evaluation_of(self, rule: str, /, *, service: str) -> RuleEvaluation:
        """Refused for a platform nothing reaches and a rule it does not evaluate -
        never answered as normal. An evaluation that measured nothing, or nothing of
        `service`, is answered as not measured, the rule's definition with it."""
        if self._unreachable:
            raise AlertRuleUnreadable("the platform is not reachable")

        held = self._rules.get(rule)

        if held is None:
            raise AlertRuleUnreadable(f"the platform evaluates no rule [{rule}]")

        service_is, unmeasured_because = _what_it_says_of(service, held)
        without_a_series = {"series_unit": None} if held.evaluation.series is None else {}

        return held.evaluation.model_copy(update={"service_is": service_is,
                                                  "unmeasured_because": unmeasured_because,
                                                  **without_a_series})

    def series_of(self, rule: str, /) -> RuleSeries | None:
        """`None` for a platform nothing reaches and a rule it does not
        evaluate: the series is a signal a window can do without."""
        if self._unreachable:
            return None

        held = self._rules.get(rule)

        return held.evaluation.series if held is not None else None


def _what_it_says_of(service: str, held: HeldRule) -> tuple[ServiceUnderRule, str]:
    """What the rule's last evaluation says of `service`, and why nothing where it
    says nothing."""
    rule = held.evaluation.rule

    if not held.measured:
        return ServiceUnderRule.NOT_MEASURED, f"rule [{rule}]'s last evaluation measured nothing"

    if not held.services:
        return held.evaluation.service_is, held.evaluation.unmeasured_because

    for each in held.services:
        if each.service == service:
            return each.service_is, ""

    if any(each.service_is is ServiceUnderRule.NORMAL_FOR_WANT_OF_DATA for each in held.services):
        return ServiceUnderRule.NORMAL_FOR_WANT_OF_DATA, ""

    return ServiceUnderRule.NOT_MEASURED, f"rule [{rule}] found nothing of service [{service}]"

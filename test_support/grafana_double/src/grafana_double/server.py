"""The app that answers for a Grafana holding a few rules, in Grafana's routes.

A rule, a group or a dashboard it does not hold is a 404, with Grafana's error
body. The rules API refuses nothing: asked for a rule there is not, it lists no
group, since the uid is a filter there and not an address (`rule_uid`,
pkg/services/ngalert/api/prometheus/api_prometheus.go).

Left out on purpose: credentials. No token is looked at; that one is sent is
`alerting_platform_test/test_grafana.py`'s.
"""

from __future__ import annotations

from collections.abc import Collection
from typing import Final

from fastapi import FastAPI
from fastapi.responses import JSONResponse

from grafana_double.rules import Rule, its_dashboard, its_definition, its_group, its_standing

# The routes, as Grafana spells them.
_DEFINITION: Final = "/api/v1/provisioning/alert-rules/{uid}"
_GROUP: Final = "/api/v1/provisioning/folder/{folder}/rule-groups/{group}"
_RULES: Final = "/api/prometheus/grafana/api/v1/rules"
_DASHBOARD: Final = "/api/dashboards/uid/{uid}"

_NOT_FOUND: Final = 404


def serving(rules: Collection[Rule]) -> FastAPI:
    """The app answering for `rules`, and for nothing else."""
    app = FastAPI()
    held = {rule.uid: rule for rule in rules}

    @app.get(_DEFINITION)
    def the_definition(uid: str) -> JSONResponse:
        rule = held.get(uid)

        return _none_found() if rule is None else JSONResponse(its_definition(rule))

    @app.get(_GROUP)
    def the_group(folder: str, group: str) -> JSONResponse:
        rule = next((rule for rule in rules if (rule.folder, rule.group) == (folder, group)),
                    None)

        return _none_found() if rule is None else JSONResponse(its_group(rule))

    @app.get(_RULES)
    def where_the_rules_stand(rule_uid: str | None = None) -> JSONResponse:
        return JSONResponse({
            "status": "success",
            "data": {"groups": [its_standing(rule) for rule in rules
                                if rule_uid in (None, rule.uid)]}
        })

    @app.get(_DASHBOARD)
    def the_dashboard(uid: str) -> JSONResponse:
        rule = next((rule for rule in rules
                     if rule.unit is not None and rule.dashboard == uid), None)

        return _none_found() if rule is None else JSONResponse(its_dashboard(rule))

    return app


def _none_found() -> JSONResponse:
    return JSONResponse({"message": "not found"}, status_code=_NOT_FOUND)

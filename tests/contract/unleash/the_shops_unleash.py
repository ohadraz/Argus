"""Where the Target Service's own Unleash is, and how it is asked.

The shop's compose file publishes the provider and its database on fixed ports,
and has it create the two tokens on its first start (`INIT_ADMIN_API_TOKENS`,
`INIT_FRONTEND_API_TOKENS`). The frontend token is bound to `production`, so that
is the environment every case switches in.
"""

from __future__ import annotations

from typing import Final

THE_REAL_ONE: Final = "http://localhost:4242"
THE_ADMIN_TOKEN: Final = "*:*.argus-demo-admin-token"
THE_FRONTEND_TOKEN: Final = "default:production.argus-demo-frontend-token"
THE_PROJECT: Final = "default"
THE_ENVIRONMENT: Final = "production"
THE_REAL_ONE_S_DATABASE: Final = "postgresql://unleash:unleash@localhost:5433/unleash"

# Unleash's routes, as Argus's adapter asks them.
EVALUATION: Final = "/api/frontend"
EVENT_SEARCH: Final = "/api/admin/search/events"
FEATURES: Final = f"/api/admin/projects/{THE_PROJECT}/features"

# The adapter's own bound on waiting for evaluation to follow a write.
EVALUATION_LOOKS: Final = 25
SECONDS_BETWEEN_LOOKS: Final = 0.2

REQUEST_TIMEOUT_SECONDS: Final = 10.0

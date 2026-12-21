"""Optional Chavanni extension capabilities advertised for compatibility checks.

Feature tokens are append-only within a contract major. Add a token only when an extension
would genuinely fail without the new behaviour; additive fields and bug fixes need no token
and no contract bump. Manifest `requires` lists tokens an extension depends on.
"""

from __future__ import annotations

EXTENSION_FEATURES: dict[str, str] = {
    "actions.long_poll": "GET /api/ext/actions/next supports waiting for an owner action.",
    "changes.review": "Change sets can be proposed for owner review and applied after approval.",
    "events.poll": "Extensions can poll scoped extension events.",
    "reports.cards": "Rendered report cards can be published for the owner dashboard.",
    "review.owner_choice": "Review items can present an owner choice with explicit options.",
    "settings.read": "Extensions can read their approved settings values and schema.",
}
SUPPORTED_EXTENSION_FEATURES = frozenset(EXTENSION_FEATURES)

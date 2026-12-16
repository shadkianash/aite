"""Static agent catalog shared by the API, registry and knowledge endpoints."""

from __future__ import annotations

from backend.agents.specialists.profiles import BUILTIN_PROFILES

ORCHESTRATOR_KEY = "orchestrator"
CORTEX_KEY = "cortex_xdr"
GENERIC_KEY = "generic"

BUILTIN_KEYS: frozenset[str] = frozenset(
    {GENERIC_KEY, ORCHESTRATOR_KEY, CORTEX_KEY, *(profile.key for profile in BUILTIN_PROFILES)}
)

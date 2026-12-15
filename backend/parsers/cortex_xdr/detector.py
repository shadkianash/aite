"""Technology detection for Palo Alto Networks Cortex XDR.

Only explicit product markers are accepted. Log content alone is never enough
to claim a vendor format, so a generic parser remains the fallback.
"""

from __future__ import annotations

import re

TECHNOLOGY = "cortex_xdr"
LABEL = "Palo Alto Networks Cortex XDR"

_MARKERS = (
    re.compile(r"\bcortex\s*xdr\b", re.IGNORECASE),
    re.compile(r"\bcortex_xdr\b", re.IGNORECASE),
    re.compile(r"\bcortex[-_]xdr\b", re.IGNORECASE),
    re.compile(r"\bxdr\s+agent\b", re.IGNORECASE),
    re.compile(r"\bcytool\b", re.IGNORECASE),
)


def detect(text: str, filename: str = "") -> bool:
    """Return true when explicit Cortex XDR markers are present."""
    haystack = f"{filename}\n{text[:20000]}"
    return any(marker.search(haystack) for marker in _MARKERS)

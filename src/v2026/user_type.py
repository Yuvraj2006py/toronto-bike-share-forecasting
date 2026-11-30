"""Canonical User_Type normalization across City CSV variants."""

from __future__ import annotations

import re

# ZIP files use Member/Casual; older POC monthlies used "Casual Member", etc.
_CASUAL_RE = re.compile(r"casual", re.IGNORECASE)
_MEMBER_RE = re.compile(r"member", re.IGNORECASE)


def canonicalize_user_type(value: object) -> str | None:
    """Map raw user_type strings to {'Member', 'Casual'} or None if unknown/empty."""
    if value is None:
        return None
    text = str(value).strip()
    if not text or text.lower() in {"nan", "none", "<na>"}:
        return None
    # Casual wins if both words appear (e.g. "Casual Member").
    if _CASUAL_RE.search(text):
        return "Casual"
    if _MEMBER_RE.search(text):
        return "Member"
    return text  # preserve unexpected labels so DQ can surface them

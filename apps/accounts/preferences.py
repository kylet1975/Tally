"""
Thin helpers over `Profile.preferences` (a JSONB blob). Lets views and
services read/write nested keys without juggling dict literals everywhere.
"""
from __future__ import annotations

from typing import Any


def get_pref(user, key: str, default: Any = None) -> Any:
    """
    Dot-separated nested getter: `get_pref(user, "notifications.daily")`.
    Returns `default` if any segment is missing or the user has no profile.
    """
    profile = getattr(user, "profile", None)
    if profile is None:
        return default
    node: Any = profile.preferences or {}
    for part in key.split("."):
        if not isinstance(node, dict) or part not in node:
            return default
        node = node[part]
    return node


def set_pref(user, key: str, value: Any) -> None:
    """
    Dot-separated nested setter. Creates intermediate dicts as needed and
    saves the Profile.
    """
    profile = user.profile
    if profile.preferences is None:
        profile.preferences = {}
    parts = key.split(".")
    node: dict = profile.preferences
    for part in parts[:-1]:
        existing = node.get(part)
        if not isinstance(existing, dict):
            node[part] = {}
        node = node[part]
    node[parts[-1]] = value
    profile.save(update_fields=["preferences"])

"""What the policies' scenario settings mean, for the configuration table. The planner that
loads a policy folder knows (its ``PolicySource``, ``viewer.policies``:
``setting_notes`` and ``describe_settings``); without one, the settings are listed as they are."""

from __future__ import annotations

from ...viewer.policies import PolicySource


def describe_settings(st: dict, source: PolicySource | None = None) -> str:
    """A policy's settings in a few words: the source's ``describe_settings`` if it has one,
    else ``key = value, ...``; "the map scenarios as they are" without any."""
    if not st:
        return "the map scenarios as they are"
    return (source or PolicySource()).describe_settings(st)


def setting_note(key: str, source: PolicySource | None = None) -> str:
    """What the setting ``key`` does (the source's ``setting_notes``), "" if it does not say."""
    return (source or PolicySource()).setting_notes.get(key, "")

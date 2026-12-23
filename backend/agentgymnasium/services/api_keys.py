"""Typed API keys stay in this process's memory: never on disk, never sent back to a browser.

A config that leaves the server carries ``saved:<slot>`` in place of the key, and the provider
swaps the key back in when it makes the request.
"""

from __future__ import annotations

from agentgymnasium.core.schemas.setup import LaunchConfig

PREFIX = "saved:"
_keys: dict[str, str] = {}


def _holders(config: LaunchConfig):
    yield "connection", config.llm_connection
    for agent in config.agents.participants:
        yield f"agent:{agent.id}", agent


def keep(config: LaunchConfig) -> LaunchConfig:
    """Move typed keys into memory and return a copy that only names them."""
    safe = config.model_copy(deep=True)
    for slot, holder in _holders(safe):
        value = holder.api_key
        if not value:
            _keys.pop(slot, None)
        elif not value.startswith(PREFIX):
            _keys[slot] = value
            holder.api_key = PREFIX + slot
        elif value[len(PREFIX):] not in _keys:  # named before a restart: the key is gone
            holder.api_key = None
    return safe


def strip(config: LaunchConfig) -> LaunchConfig:
    """A copy with no key and no reference to one, for files."""
    safe = config.model_copy(deep=True)
    for _, holder in _holders(safe):
        holder.api_key = None
    return safe


def resolve(value: str | None) -> str | None:
    """The key a ``saved:`` reference stands for; any other value is returned as it is."""
    if value and value.startswith(PREFIX):
        return _keys.get(value[len(PREFIX):])
    return value

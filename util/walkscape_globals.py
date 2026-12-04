#!/usr/bin/env python3
"""
Context-local runtime configuration for Walkscape.
Set by Character initialization and isolated per async request / worker thread
using contextvars.ContextVar (unlike threading.local(), ContextVar isolates
concurrent async requests on the single uvicorn event-loop thread and copies
cleanly into asyncio.to_thread / anyio worker threads).
"""

from contextlib import contextmanager
from contextvars import ContextVar
from typing import Optional

# Default values (used when no character is loaded)
DEFAULT_ACHIEVEMENT_POINTS = 0
DEFAULT_TOTAL_SKILL_LEVEL = 0
DEFAULT_TOTAL_COLLECTIBLES = 0
DEFAULT_TOTAL_WEALTH = 0
DEFAULT_CUSTOM_STATS = {}

# Context-local storage for character-specific data
_achievement_points: ContextVar[int] = ContextVar(
    "walkscape_achievement_points", default=DEFAULT_ACHIEVEMENT_POINTS
)
_total_skill_level: ContextVar[int] = ContextVar(
    "walkscape_total_skill_level", default=DEFAULT_TOTAL_SKILL_LEVEL
)
_total_collectibles: ContextVar[int] = ContextVar(
    "walkscape_total_collectibles", default=DEFAULT_TOTAL_COLLECTIBLES
)
_total_wealth: ContextVar[int] = ContextVar(
    "walkscape_total_wealth", default=DEFAULT_TOTAL_WEALTH
)
_custom_stats: ContextVar[Optional[dict]] = ContextVar(
    "walkscape_custom_stats", default=None
)


@contextmanager
def scoped_globals():
    """Reset all Walkscape context globals to clean defaults for one request/job
    and restore the enclosing context on exit."""
    tokens = (
        _achievement_points.set(DEFAULT_ACHIEVEMENT_POINTS),
        _total_skill_level.set(DEFAULT_TOTAL_SKILL_LEVEL),
        _total_collectibles.set(DEFAULT_TOTAL_COLLECTIBLES),
        _total_wealth.set(DEFAULT_TOTAL_WEALTH),
        _custom_stats.set(None),
    )
    try:
        yield
    finally:
        _achievement_points.reset(tokens[0])
        _total_skill_level.reset(tokens[1])
        _total_collectibles.reset(tokens[2])
        _total_wealth.reset(tokens[3])
        _custom_stats.reset(tokens[4])


def set_achievement_points(ap: int):
    """Set achievement points for current context/user"""
    _achievement_points.set(ap)


def get_achievement_points() -> int:
    """Get the current achievement points value for this context/user."""
    return _achievement_points.get()


def set_total_skill_level(level: int):
    """Set total skill level for current context/user"""
    _total_skill_level.set(level)


def get_total_skill_level() -> int:
    """Get the current total skill level value for this context/user."""
    return _total_skill_level.get()


def set_total_collectibles(count: int):
    """Set total obtained-collectibles count for current context/user.

    Used by CollectibleOwned gated stats (e.g. the item collection ring, which
    grants finding bonuses that scale with the number of collectibles owned).
    """
    _total_collectibles.set(count)


def get_total_collectibles() -> int:
    """Get the current total obtained-collectibles count for this context/user."""
    return _total_collectibles.get()


def set_total_wealth(value: int):
    """Set the player's total wealth (value of all items = coins + Σ item value)
    for the current context/user. Used by total_wealth gated stats (e.g. the
    Golden Frog, whose per-stat bonuses unlock at 100k/250k/500k/1M wealth).
    Defaults to 0 when unknown, mirroring the frontend (no wealth -> gate off).
    """
    _total_wealth.set(value)


def get_total_wealth() -> int:
    """Get the current total wealth (value of all items) for this context/user."""
    return _total_wealth.get()


def set_custom_stats(custom_stats: Optional[dict]):
    """
    Set custom stats for current context/user.

    Passing None resets custom stats to default (empty), preventing a prior
    user's toggles from bleeding into a character built without custom_stats.

    Args:
        custom_stats: Dict of custom stat toggles or None
                     e.g., {'screwdriver_underwater_basket_weaving': True, 'skate_skiing': True}
    """
    _custom_stats.set(custom_stats)


def get_custom_stats() -> dict:
    """Get the current custom stats dict for this context/user."""
    val = _custom_stats.get()
    return DEFAULT_CUSTOM_STATS.copy() if val is None else val


# For backward compatibility, provide ACHIEVEMENT_POINTS as a property-like access
# This allows existing code to continue working
class _APGetter:
    """Property-like class that returns context-local AP value"""
    def __int__(self):
        return get_achievement_points()

    def __repr__(self):
        return str(get_achievement_points())

    def __str__(self):
        return str(get_achievement_points())

    def __eq__(self, other):
        return get_achievement_points() == other

    def __lt__(self, other):
        return get_achievement_points() < other

    def __le__(self, other):
        return get_achievement_points() <= other

    def __gt__(self, other):
        return get_achievement_points() > other

    def __ge__(self, other):
        return get_achievement_points() >= other


# Create a singleton instance that acts like an integer
ACHIEVEMENT_POINTS = _APGetter()


class _TSLGetter:
    """Property-like class that returns context-local total skill level value"""
    def __int__(self):
        return get_total_skill_level()

    def __repr__(self):
        return str(get_total_skill_level())

    def __str__(self):
        return str(get_total_skill_level())

    def __eq__(self, other):
        return get_total_skill_level() == other

    def __lt__(self, other):
        return get_total_skill_level() < other

    def __le__(self, other):
        return get_total_skill_level() <= other

    def __gt__(self, other):
        return get_total_skill_level() > other

    def __ge__(self, other):
        return get_total_skill_level() >= other


# Create a singleton instance that acts like an integer
TOTAL_SKILL_LEVEL = _TSLGetter()

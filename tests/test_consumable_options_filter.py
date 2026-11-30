"""Regression tests for the global "Consumable Options" filter helpers.

Covers ``apply_consumable_option_filters`` and ``consumable_option_flags`` in
``ui/optimize_worker.py`` — the single source of truth every optimizer path
uses to honor:

  * "Include Fine Consumables" (default on) — when off, drop ``(Fine)`` variants.
  * "Ignore consumables I own X or less of" — drop variants whose owned quantity
    is <= X. Fine and normal are distinct owned items, counted separately.
"""
import os
import sys

# Repo root on path so `import ui.optimize_worker` resolves.
_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from ui.optimize_worker import (  # noqa: E402
    apply_consumable_option_filters,
    consumable_option_flags,
)


class _Cons:
    """Minimal stand-in for a consumable item (only ``.name`` is read)."""
    def __init__(self, name):
        self.name = name

    def __repr__(self):
        return f"_Cons({self.name!r})"


def _make_pool():
    # Base and Fine variants of two consumables, plus a low-owned one.
    pie = _Cons("Sweet carrot pie")
    pie_fine = _Cons("Sweet carrot pie (Fine)")
    beer = _Cons("Beer")
    beer_fine = _Cons("Beer (Fine)")
    items = pie, pie_fine, beer, beer_fine
    owned = {pie: 100, pie_fine: 10, beer: 3, beer_fine: 50}
    return list(items), owned


def test_defaults_return_all():
    items, owned = _make_pool()
    out = apply_consumable_option_filters(items, owned)
    assert out == items  # fine on + threshold off = no filtering


def test_exclude_fine_drops_only_fine_variants():
    items, owned = _make_pool()
    out = apply_consumable_option_filters(items, owned, include_fine=False)
    names = {c.name for c in out}
    assert names == {"Sweet carrot pie", "Beer"}
    assert not any(c.name.endswith("(Fine)") for c in out)


def test_min_owned_threshold_fewer_than_and_per_variant():
    items, owned = _make_pool()
    # "Ignore consumables I own fewer than 10": keep owned qty >= 10 only.
    # Fine/normal counted separately.
    #   pie=100 keep, pie_fine=10 keep (10 is not < 10), beer=3 drop, beer_fine=50 keep.
    out = apply_consumable_option_filters(
        items, owned, min_owned_enabled=True, min_owned=10)
    names = {c.name for c in out}
    assert names == {"Sweet carrot pie", "Sweet carrot pie (Fine)", "Beer (Fine)"}


def test_combined_fine_off_and_threshold():
    items, owned = _make_pool()
    # Fine excluded AND threshold 10: pie=100 (keep), beer=3 (drop), fines dropped.
    out = apply_consumable_option_filters(
        items, owned, include_fine=False, min_owned_enabled=True, min_owned=10)
    names = {c.name for c in out}
    assert names == {"Sweet carrot pie"}


def test_threshold_missing_from_owned_map_treated_as_zero():
    lonely = _Cons("Unknown snack")
    out = apply_consumable_option_filters(
        [lonely], {}, min_owned_enabled=True, min_owned=1)
    assert out == []  # owned 0 <= 1 -> dropped


def test_min_owned_threshold_lte_operator_drops_boundary():
    items, owned = _make_pool()
    # "fewer than or equal to 10" (lte): keep owned qty > 10 only.
    #   pie=100 keep, pie_fine=10 DROP (10 <= 10), beer=3 drop, beer_fine=50 keep.
    out = apply_consumable_option_filters(
        items, owned, min_owned_enabled=True, min_owned=10, min_owned_op='lte')
    names = {c.name for c in out}
    assert names == {"Sweet carrot pie", "Beer (Fine)"}


def test_flags_defaults_from_empty_request():
    include_fine, min_enabled, min_owned, min_op = consumable_option_flags({})
    assert include_fine is True
    assert min_enabled is False
    assert min_owned == 5
    assert min_op == 'lt'


def test_flags_parse_from_ui_config():
    req = {"ui_config": {
        "include_fine_consumables": False,
        "consumable_min_owned_enabled": True,
        "consumable_min_owned": 25,
        "consumable_min_owned_operator": "lte",
    }}
    include_fine, min_enabled, min_owned, min_op = consumable_option_flags(req)
    assert include_fine is False
    assert min_enabled is True
    assert min_owned == 25
    assert min_op == 'lte'


def test_flags_bad_value_falls_back_to_default():
    req = {"ui_config": {"consumable_min_owned": "not-a-number", "consumable_min_owned_operator": "bogus"}}
    _, _, min_owned, min_op = consumable_option_flags(req)
    assert min_owned == 5
    assert min_op == 'lt'

"""Unit tests for the /plan endpoint's pure target-items pieces:
all_route_gather_keys (static ALL-routes gather walk) and
target_items_missing_count (presence-subtracted, per-activity job count).

all_route_gather_keys is exercised against a SYNTHETIC recipe graph (so the
multi-route behaviour — a plank craftable from logs OR wood scrap — is
deterministic and catalog-independent), with the droppable name index
monkeypatched.
"""
import ui.fastest_craft as fc
from ui.fastest_craft import (all_route_gather_keys, target_items_missing_count,
                              canonical_scope_key, _reset_ti_name_index)


class _MI:
    def __init__(self, name):
        self.name = name


class _Obj:
    def __init__(self, name):
        self.name = name


class _Recipe:
    def __init__(self, output_item, materials, out_name):
        self.output_item = output_item
        self.materials = materials
        self._out = _Obj(out_name)

    def get_output_item_object(self):
        return self._out


# Toolbox <- Plank;  Plank craftable via TWO routes: Logs OR Wood scrap.
_RECIPES = {
    "rToolbox": _Recipe("Item.toolbox", [[(1, _MI("Plank"))]], "Toolbox"),
    "rPlankLogs": _Recipe("Material.plank", [[(1, _MI("Logs"))]], "Plank"),
    "rPlankScrap": _Recipe("Material.plank", [[(1, _MI("Wood scrap"))]], "Plank"),
}

# Droppable name index: Logs (base+fine) and Wood scrap (base only).
_BASE_NAMES = {"Logs": ("log", "logs"), "Wood scrap": ("log", "wood_scrap")}
_FINE_NAMES = {"Logs": ("log", "logs_fine")}

K_LOGS = canonical_scope_key("target_items", "log", "logs", "NONE", "NONE")
K_LOGS_FINE = canonical_scope_key("target_items", "log", "logs_fine", "NONE", "NONE")
K_SCRAP = canonical_scope_key("target_items", "log", "wood_scrap", "NONE", "NONE")


def _with_name_index(monkeypatch):
    fc._TI_NAME_INDEX = (_BASE_NAMES, _FINE_NAMES)


def test_all_routes_walked_logs_and_scrap_and_fine(monkeypatch):
    _with_name_index(monkeypatch)
    try:
        keys = all_route_gather_keys(["Item.toolbox"], recipes_by_name=_RECIPES)
    finally:
        _reset_ti_name_index()
    # Both plank routes are walked (logs AND wood scrap), and the fine logs
    # variant is derived — proving we don't stop at build_crafting_tree's single
    # default route.
    assert keys == {K_LOGS, K_LOGS_FINE, K_SCRAP}


def test_recursion_stops_without_crafted_input(monkeypatch):
    # A raw-only output (no recipe) yields nothing.
    _with_name_index(monkeypatch)
    try:
        keys = all_route_gather_keys(["Material.unobtanium"], recipes_by_name=_RECIPES)
    finally:
        _reset_ti_name_index()
    assert keys == set()


def test_missing_count_subtracts_present_and_counts_per_activity():
    candidate = {K_LOGS, K_LOGS_FINE, K_SCRAP}
    present = {("log", "logs")}            # base logs already stored (cross-run)
    # Per-activity jobs the generator would build: logs x2 sources, logs_fine x2,
    # wood_scrap x3.
    job_pairs = [("log", "logs"), ("log", "logs"),
                 ("log", "logs_fine"), ("log", "logs_fine"),
                 ("log", "wood_scrap"), ("log", "wood_scrap"), ("log", "wood_scrap")]
    # missing (group,item) = {logs_fine, wood_scrap} -> 2 + 3 = 5 jobs.
    assert target_items_missing_count(candidate, present, job_pairs) == 5


def test_missing_count_all_present_is_zero():
    candidate = {K_LOGS, K_SCRAP}
    present = {("log", "logs"), ("log", "wood_scrap")}
    job_pairs = [("log", "logs"), ("log", "wood_scrap")]
    assert target_items_missing_count(candidate, present, job_pairs) == 0


def test_missing_count_case_insensitive_group():
    candidate = {canonical_scope_key("target_items", "Log", "logs", "NONE", "NONE")}
    present = set()
    job_pairs = [("LOG", "logs"), ("log", "logs")]
    # Group case normalised on both sides -> both jobs count.
    assert target_items_missing_count(candidate, present, job_pairs) == 2


def test_missing_count_ignores_jobs_outside_candidate():
    candidate = {K_LOGS}
    present = set()
    job_pairs = [("log", "logs"), ("ore", "iron_ore")]  # iron not a candidate
    assert target_items_missing_count(candidate, present, job_pairs) == 1

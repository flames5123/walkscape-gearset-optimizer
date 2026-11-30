"""Unit tests for representative_recipe_service_location — the single source of
truth for the chests_recipes stale-detection (location, service) key.

These guard against the #1 historical regression in this area: the write side
(stats_report_worker._derive_location/_derive_service) and the read side
(enumerate_applicable_sources) deriving DIFFERENT keys, which ghost-flags every
recipe scope forever. The helper exists so both sides call ONE implementation;
these tests pin its selection rules. See .kiro/RECIPE_LOCATION_STALE_KEY.md.
"""

from util.stats_report.applicable_sources import representative_recipe_service_location


class _FakeState:
    """Minimal CharacterStateSnapshot stand-in for the unlock checks."""
    def __init__(self):
        self.skill_levels = {}
        self.reputation = {}
        self.coins = 10**9
        self.achievement_points = 10**9
        self.character_level = 999


class _FakeService:
    def __init__(self, name, location, valid_for=True, requirements=None):
        self.name = name
        self.location = location
        self._valid_for = valid_for
        self.requirements = requirements or []

    def is_valid_for_recipe(self, recipe):
        return self._valid_for


class _FakeRecipe:
    def __init__(self, name, service):
        self.name = name
        self.service = service


def _svc_map(*services):
    # Preserve insertion order (helper takes the FIRST matching service).
    from collections import OrderedDict
    return OrderedDict((s.name, s) for s in services)


# Regions: a service is location-accessible iff its location's region is in
# unlocked_regions (None => "all accessible", per _service_location_accessible).
# _service_location_accessible reads service.location directly as the region-ish
# name; for these fakes we use the location string as both location and region.

def test_no_service_recipe_is_global():
    recipe = _FakeRecipe("Hand-knit scarf", None)
    loc, svc = representative_recipe_service_location(
        recipe, _FakeState(), None, set(), _svc_map())
    assert (loc, svc) == ("global", "NONE")


def test_string_none_service_is_global():
    recipe = _FakeRecipe("Whittle stick", "None")
    loc, svc = representative_recipe_service_location(
        recipe, _FakeState(), None, set(), _svc_map())
    assert (loc, svc) == ("global", "NONE")


def test_single_service_returns_its_location_and_recipe_service_slug():
    # svc_slug comes from recipe.service display name, NOT the matched service's
    # own name — matches what is already stored in stats_report_results.
    recipe = _FakeRecipe("Oak plank", "Basic Sawmill")
    svc = _FakeService("Basic Sawmill Everhaven", "Everhaven")
    loc, svc_slug = representative_recipe_service_location(
        recipe, _FakeState(), None, set(), _svc_map(svc))
    assert loc == "everhaven"
    assert svc_slug == "basic_sawmill"


def test_first_accessible_service_wins_when_several_unlocked():
    recipe = _FakeRecipe("Oak plank", "Basic Sawmill")
    # Two valid services, neither locked -> the FIRST in iteration order wins.
    jarvonia = _FakeService("Sawmill of Barbantok", "jarvonia")
    everhaven = _FakeService("Basic Sawmill Everhaven", "everhaven")
    loc, _ = representative_recipe_service_location(
        recipe, _FakeState(), None, set(),
        _svc_map(jarvonia, everhaven))
    assert loc == "jarvonia"  # first matching service's location


def test_skips_inaccessible_first_picks_accessible():
    # Inaccessibility is driven via locked_locations (a simple exact-name set
    # membership check in _service_location_accessible) so the test does not
    # depend on the region-resolution internals.
    recipe = _FakeRecipe("Oak plank", "Basic Sawmill")
    locked_svc = _FakeService("Underwater Sawmill", "underwater")     # location is locked
    open_svc = _FakeService("Basic Sawmill Everhaven", "everhaven")   # not locked
    loc, _ = representative_recipe_service_location(
        recipe, _FakeState(), None, {"underwater"},
        _svc_map(locked_svc, open_svc))
    assert loc == "everhaven"  # underwater skipped (location locked)


def test_no_accessible_service_returns_none_location():
    # Recipe HAS a service but its only service's location is locked -> loc_slug
    # None, caller must skip the scope (mirrors enumerator `if matched is None:
    # continue`).
    recipe = _FakeRecipe("Oak plank", "Basic Sawmill")
    only = _FakeService("Underwater Sawmill", "underwater")
    loc, svc_slug = representative_recipe_service_location(
        recipe, _FakeState(), None, {"underwater"}, _svc_map(only))
    assert loc is None
    assert svc_slug == "basic_sawmill"


def test_invalid_for_recipe_is_skipped():
    recipe = _FakeRecipe("Oak plank", "Basic Sawmill")
    wrong = _FakeService("Cursed Workshop", "ghostly", valid_for=False)
    right = _FakeService("Basic Sawmill Everhaven", "everhaven", valid_for=True)
    loc, _ = representative_recipe_service_location(
        recipe, _FakeState(), None, set(), _svc_map(wrong, right))
    assert loc == "everhaven"  # invalid service skipped even though region accessible


def test_apostrophe_and_space_slugified():
    recipe = _FakeRecipe("Test", "Fancy Mill")
    svc = _FakeService("X", "Casbrant's Grave")
    loc, _ = representative_recipe_service_location(
        recipe, _FakeState(), None, set(), _svc_map(svc))
    assert loc == "casbrants_grave"


def test_worker_derive_location_delegates_to_helper():
    """Key-parity guard: the worker's _derive_location for a chests_recipes job
    must return exactly what the shared helper returns for the same inputs (so
    the write-side key matches the enumerator's read-side key), and must fall
    back to 'global' when no recipe_ctx is supplied (legacy callers)."""
    from ui import stats_report_worker as w
    import util.walkscape_constants  # noqa: F401  (init first — avoids recipes circular import)
    from util.autogenerated.recipes import RECIPES_BY_NAME
    from util.autogenerated.services import SERVICES_BY_NAME

    # Pick a real recipe that has a service (the interesting, location-bearing case).
    recipe = next(
        (r for r in RECIPES_BY_NAME.values()
         if getattr(r, "service", None) and r.service not in ("None", "NONE", "")),
        None,
    )
    assert recipe is not None, "expected at least one recipe with a service"

    class _Shim:
        __slots__ = ("name", "primary_skill")
        def __init__(self, n, s):
            self.name = n
            self.primary_skill = s

    job = w.ReportJob(
        job_id="t", run_id="t", session_uuid="t", category="chests_recipes",
        activity=_Shim(recipe.name, getattr(recipe, "skill", None)),
        recipe_name=recipe.name,
    )
    state = _FakeState()  # everything unlocked
    ctx = (state, None, set(), SERVICES_BY_NAME)

    expected_loc, _svc = representative_recipe_service_location(
        recipe, state, None, set(), SERVICES_BY_NAME)
    got = w._derive_location(job, recipe_ctx=ctx)
    assert got == (expected_loc or "global")

    # Backward compat: no ctx -> "global" (legacy behavior, no ghost risk).
    assert w._derive_location(job) == "global"

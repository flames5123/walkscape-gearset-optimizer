"""FAC exact_seed: which column-3 sort entries get an exact starting gearset."""
from types import SimpleNamespace

from util import exact_seed as es
from util.walkscape_constants import Sorting, SortingEntry


def _e(sort, target=None, weight=100):
    return SortingEntry(sort=sort, target=target, weight=weight)


def test_pick_first_100_entry():
    a = _e(Sorting.XP_PER_STEP, weight=50)
    b = _e(Sorting.TOTAL_XP, weight=100)
    assert es.pick_seed_entry([a, b]) == (b, False)
    assert es.pick_seed_entry([b, a]) == (b, True)
    assert es.pick_seed_entry([a]) == (None, False)


def test_activity_plans():
    spr = Sorting.STEPS_PER_REWARD_ROLL
    assert es.activity_seed_plan(_e(Sorting.XP_PER_STEP)) == ('xp', None)
    assert es.activity_seed_plan(_e(Sorting.PRIMARY_XP)) == ('xp', None)
    assert es.activity_seed_plan(_e(spr, 'cat:coins')) == ('coins', None)
    assert es.activity_seed_plan(_e(spr, 'cat:coins_no_chests')) == ('coins_no_chests', None)
    assert es.activity_seed_plan(_e(spr, 'cat:sea_shells')) == ('currency', 'cat:sea_shells')
    assert es.activity_seed_plan(_e(spr, 'cat:if:bird_nest')) == ('finding', 'cat:if:bird_nest')
    assert es.activity_seed_plan(_e(spr, 'Pine logs (Fine)')) == ('fine', 'Pine logs (Fine)')
    assert es.activity_seed_plan(_e(spr, 'Woodcutting chest')) == ('rate', 'Woodcutting chest')
    for t in (None, 'raw_rewards', 'cat:if:skill_chest', 'cat:if:random_gem_fine', 'fine_item'):
        assert es.activity_seed_plan(_e(spr, t)) is None
    assert es.activity_seed_plan(_e(Sorting.WELL_ROUNDED)) is None


def test_recipe_chest_name():
    recipe = SimpleNamespace(drop_table=[
        {'item_name': 'Iron bar', 'item_ref': 'Material.IRON_BAR'},
        {'item_name': 'Smithing chest', 'item_ref': 'Container.SMITHING_CHEST'},
    ])
    assert es.recipe_chest_name(_e(Sorting.STEPS_PER_CHEST_RECIPE, 'cat:chests'), recipe) == 'Smithing chest'
    assert es.recipe_chest_name(_e(Sorting.MATERIALS_PER_CHEST, 'Smithing chest'), recipe) == 'Smithing chest'
    assert es.recipe_chest_name(_e(Sorting.MATERIALS_PER_CHEST, 'Iron bar'), recipe) is None
    assert es.recipe_chest_name(_e(Sorting.XP_PER_STEP), recipe) is None


def test_apply_locks_moves_item_and_clears_duplicate():
    a, b = object(), object()
    gs, changed = es.apply_locks({'tool0': a, 'tool1': b}, {'tool1': a})
    assert changed and gs == {'tool0': None, 'tool1': a}
    gs, changed = es.apply_locks({'head': a}, {'head': a})
    assert not changed


def test_apply_locks_places_pinned_ring_and_free_tools():
    r_lock, r_free, t_lock, t_a, t_b = (object() for _ in range(5))
    # Pinned solve: locked ring in ring1, only the free tools in tool0..
    solved = {'ring1': r_lock, 'ring2': r_free, 'tool0': t_a, 'tool1': t_b, 'tool2': None}
    gs, changed = es.apply_locks(solved, {'ring2': r_lock, 'tool1': t_lock}, 3)
    assert changed
    assert gs['ring1'] is r_free and gs['ring2'] is r_lock
    assert (gs['tool0'], gs['tool1'], gs['tool2']) == (t_a, t_lock, t_b)

"""Fine-material gather keys: a fine-target gather leaf must emit the
'X (Fine)' target_items scope key (so the Fastest Target Items section gets a
'Bamboo logs (Fine)' row), not just the base 'Bamboo logs' key.
"""
from ui.fastest_craft import gather_scope_keys_from_leaf_memo

# leaf_memo key: (ut, aid, item_ref, tgt, skill, loc, use_fine, is_fine_target, input)
_BASE_IDX = {'Material.BAMBOO_LOGS': ('log', 'bamboo_logs')}
_FINE_IDX = {'Material.BAMBOO_LOGS': ('log', 'bamboo_logs_fine')}


def _k(ref, is_fine_target):
    return ('activity', 'a1', ref, 'tgt', None, 'loc', is_fine_target, is_fine_target, 'None')


def test_normal_and_fine_gathers_emit_both_keys():
    memo = {_k('Material.BAMBOO_LOGS', False): 1, _k('Material.BAMBOO_LOGS', True): 1}
    keys = gather_scope_keys_from_leaf_memo(memo, _BASE_IDX, _FINE_IDX)
    assert 'target_items::log::bamboo_logs::NONE::NONE' in keys
    assert 'target_items::log::bamboo_logs_fine::NONE::NONE' in keys


def test_fine_gather_alone_emits_fine_key():
    keys = gather_scope_keys_from_leaf_memo({_k('Material.BAMBOO_LOGS', True): 1},
                                            _BASE_IDX, _FINE_IDX)
    assert keys == {'target_items::log::bamboo_logs_fine::NONE::NONE'}


def test_fine_falls_back_to_base_when_no_fine_entry():
    keys = gather_scope_keys_from_leaf_memo({_k('Material.X', True): 1},
                                            {'Material.X': ('g', 'x')}, {})
    assert keys == {'target_items::g::x::NONE::NONE'}


def test_empty_and_malformed_memo_safe():
    assert gather_scope_keys_from_leaf_memo({}, _BASE_IDX, _FINE_IDX) == set()
    assert gather_scope_keys_from_leaf_memo({('too', 'short'): 1}, _BASE_IDX, _FINE_IDX) == set()

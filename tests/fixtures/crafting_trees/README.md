# Crafting Tree Fixtures

Fixture trees for smoke testing and performance validation of the
crafting tree calculator and holistic LP solver.

## Files

- `small_sickle.json` — ~5 nodes, a simple recipe tree (Iron Sickle-like).
- `medium_gearset.json` — ~25 nodes, a multi-layer crafted equipment tree.
- `large_deep.json` — ~100 nodes (best-effort; depth-capped by MAX_TREE_DEPTH).

## Regenerating

Fixtures are generated programmatically by
`scripts/smoke_test_crafting_tree_lp.py` on demand — you can delete any
JSON file here and it will be rebuilt on next run.

To capture a tree from a real session, export it via the UI (Crafting
Tree page → ⋮ menu → Export Tree) and save the JSON body here.

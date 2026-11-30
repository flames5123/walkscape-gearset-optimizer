"""Step-3 Python tests: generator cross-run copy-forward + run_fastest_craft
todo allowlist (only_refs)."""
from ui.database import DatabaseManager
from ui.stats_report_worker import generate_missing_target_items_rows
from ui.fastest_craft import canonical_scope_key, run_fastest_craft


def _fresh_db(tmp_path):
    """Temp DB with a stats_report_gearsets table whose columns match
    create_stats_report_gearset's INSERT (id is the string result_id, not an
    autoincrement int)."""
    db_path = str(tmp_path / "t.db")
    db = DatabaseManager(db_path)
    conn = db._get_connection()
    conn.execute(
        "CREATE TABLE IF NOT EXISTS stats_report_gearsets ("
        "id TEXT PRIMARY KEY, run_id TEXT, session_uuid TEXT, category TEXT, "
        "activity_name TEXT, skill_name TEXT, chest_name TEXT, metric_value REAL, "
        "metric_name TEXT, gearset_export TEXT, job_status TEXT, "
        "error_message TEXT, metrics_json TEXT, created_at TEXT)")
    conn.commit()
    return db, db_path


def test_cross_run_copy_forward_reuses_without_solving(tmp_path):
    """A (group,item) computed in an EARLIER run is copied forward into the new
    run (all its activity rows), free — no optimizer, no catalog load. Because
    the only needed material is already present cross-run, `missing` is empty and
    the function returns before load_character, so this is a pure copy path."""
    db, db_path = _fresh_db(tmp_path)
    sess = "s1"
    # Prior run 'old' computed (log, logs) from two sources.
    db.create_stats_report_gearset(
        result_id="r1", run_id="old", session_uuid=sess, category="target_items",
        activity_name="Cut bamboo trees", skill_name="log", chest_name="logs",
        metric_value=1.0, metric_name="Steps/item", gearset_export=None,
        metrics_json=None)
    db.create_stats_report_gearset(
        result_id="r2", run_id="old", session_uuid=sess, category="target_items",
        activity_name="Cut pine trees", skill_name="log", chest_name="logs",
        metric_value=2.0, metric_name="Steps/item", gearset_export=None,
        metrics_json=None)

    needed = {canonical_scope_key("target_items", "log", "logs", "NONE", "NONE")}
    copied = generate_missing_target_items_rows(sess, db_path, needed, run_id="new")

    assert copied == 2  # both activity rows copied forward, nothing solved
    conn = db._get_connection()
    rows = conn.execute(
        "SELECT activity_name FROM stats_report_gearsets WHERE run_id='new' "
        "AND category='target_items' AND skill_name='log' AND chest_name='logs'"
    ).fetchall()
    assert sorted(r[0] for r in rows) == ["Cut bamboo trees", "Cut pine trees"]


def test_cross_run_skips_pairs_already_in_this_run(tmp_path):
    """If the pair is already present in THIS run, no copy-forward happens
    (no duplicate), and nothing to solve -> returns 0."""
    db, db_path = _fresh_db(tmp_path)
    sess = "s1"
    db.create_stats_report_gearset(
        result_id="old1", run_id="old", session_uuid=sess, category="target_items",
        activity_name="Cut pine trees", skill_name="log", chest_name="logs",
        metric_value=2.0, metric_name="Steps/item", gearset_export=None, metrics_json=None)
    db.create_stats_report_gearset(
        result_id="new1", run_id="new", session_uuid=sess, category="target_items",
        activity_name="Cut pine trees", skill_name="log", chest_name="logs",
        metric_value=2.0, metric_name="Steps/item", gearset_export=None, metrics_json=None)
    needed = {canonical_scope_key("target_items", "log", "logs", "NONE", "NONE")}
    copied = generate_missing_target_items_rows(sess, db_path, needed, run_id="new")
    assert copied == 0
    conn = db._get_connection()
    n = conn.execute(
        "SELECT COUNT(*) FROM stats_report_gearsets WHERE run_id='new' "
        "AND category='target_items' AND skill_name='log' AND chest_name='logs'"
    ).fetchone()[0]
    assert n == 1  # no duplicate created


def test_only_refs_empty_solves_nothing():
    """only_refs=set() (every selected cell was fresh) -> no items solved."""
    res = run_fastest_craft("s1", None, {}, {}, only_refs=set(),
                            log=lambda *a, **k: None)
    assert res["count"] == 0
    assert res["items"] == []

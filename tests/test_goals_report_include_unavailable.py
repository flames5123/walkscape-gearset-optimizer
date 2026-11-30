"""Unit tests for the goals-report "Include unavailable" worker helpers.

Covers the pure flag-normalization + per-dimension gate predicate in
ui/stats_report_worker.py:

- _normalize_incl_unavail: fills the 5-key shape, defaulting inputs=True and
  every other dimension False (the legacy / no-flags behavior) and coercing
  provided values to bool.
- _incl: reads the run-scoped _INCL_UNAVAIL global, with the same inputs=True /
  others=False defaults when the global is unset or omits a key.

These are DB-free pure functions, so no sqlite fixture is needed.
"""
import importlib

srw = importlib.import_module("ui.stats_report_worker")


def test_normalize_none_is_legacy_default():
    # No flags -> inputs included-with-warning, everything else hidden.
    assert srw._normalize_incl_unavail(None) == {
        "level": False, "location": False, "gear": False,
        "inputs": True, "other": False,
    }


def test_normalize_empty_dict_is_legacy_default():
    assert srw._normalize_incl_unavail({}) == {
        "level": False, "location": False, "gear": False,
        "inputs": True, "other": False,
    }


def test_normalize_partial_dict_fills_missing_keys():
    out = srw._normalize_incl_unavail({"gear": True})
    assert out == {
        "level": False, "location": False, "gear": True,
        "inputs": True, "other": False,
    }


def test_normalize_can_turn_inputs_off():
    out = srw._normalize_incl_unavail({"inputs": False})
    assert out["inputs"] is False


def test_normalize_coerces_truthy_values_to_bool():
    out = srw._normalize_incl_unavail({"level": 1, "other": "yes", "gear": 0})
    assert out["level"] is True
    assert out["other"] is True
    assert out["gear"] is False


def test_incl_defaults_when_global_unset():
    saved = srw.__dict__.get("_INCL_UNAVAIL")
    try:
        srw._INCL_UNAVAIL = None
        assert srw._incl("inputs") is True
        assert srw._incl("level") is False
        assert srw._incl("location") is False
        assert srw._incl("gear") is False
        assert srw._incl("other") is False
    finally:
        srw._INCL_UNAVAIL = saved


def test_incl_reads_global_when_set():
    saved = srw.__dict__.get("_INCL_UNAVAIL")
    try:
        srw._INCL_UNAVAIL = srw._normalize_incl_unavail(
            {"level": True, "gear": True, "inputs": False}
        )
        assert srw._incl("level") is True
        assert srw._incl("gear") is True
        assert srw._incl("inputs") is False
        assert srw._incl("location") is False
        assert srw._incl("other") is False
    finally:
        srw._INCL_UNAVAIL = saved


def test_incl_missing_key_falls_back_to_dim_default():
    # A global dict missing a key -> inputs defaults True, others False.
    saved = srw.__dict__.get("_INCL_UNAVAIL")
    try:
        srw._INCL_UNAVAIL = {"level": True}  # deliberately partial
        assert srw._incl("level") is True
        assert srw._incl("inputs") is True   # default
        assert srw._incl("gear") is False    # default
    finally:
        srw._INCL_UNAVAIL = saved

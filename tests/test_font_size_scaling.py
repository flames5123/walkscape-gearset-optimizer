"""
Guard test: every px/rem font-size in the app's CSS and JS must be wrapped in
the text-scaling expression

    max(var(--min-text, 5px), calc(<orig> * var(--text-scale, 1)))

so the Settings → UI → Misc "Minimum text size" and "Augment text size"
controls apply everywhere. If an agent adds a raw `font-size: 13px` (in CSS or
an inline JS style) and forgets to run the codemod, this test FAILS and points
them at util/scripts/scale_font_sizes.py.

The test reuses the codemod itself as the single source of truth: it runs the
transform in-memory and asserts nothing WOULD change.
"""
import importlib.util
import os

_REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
_CODEMOD = os.path.join(_REPO_ROOT, "util", "scripts", "scale_font_sizes.py")


def _load_codemod():
    spec = importlib.util.spec_from_file_location("scale_font_sizes", _CODEMOD)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_all_font_sizes_are_scale_wrapped():
    mod = _load_codemod()
    offenders = []
    for path, is_css in mod.iter_files(_REPO_ROOT):
        with open(path, "r", encoding="utf-8") as f:
            text = f.read()
        new, count = mod.transform_text(text, is_css)
        if new != text:
            offenders.append((os.path.relpath(path, _REPO_ROOT), count))

    assert not offenders, (
        "Raw px/rem font-size(s) are not scale-wrapped. Run:\n"
        "  python3 util/scripts/scale_font_sizes.py\n"
        "Offending files (unwrapped count):\n"
        + "\n".join(f"  {rel}: {n}" for rel, n in offenders)
    )

#!/usr/bin/env python3
"""Locks util/scrapers/png_to_svg.py to shshaw's 'Pixels to Svg' pen format.

The committed gecko icons (assets/icons/items/pets/gecko_*_new.svg) were produced
by that pen. Our encoder must reproduce them byte-for-byte from their pixel grid,
which validates colour ordering, horizontal run-length merging, hex casing,
viewBox, and metadata — i.e. that we run "the exact same code" as the pen.
"""
import glob
from util.scrapers.png_to_svg import encode_svg, svg_to_grid, image_to_grid


def test_encoder_reproduces_committed_gecko_svgs_byte_for_byte():
    files = sorted(glob.glob('assets/icons/items/pets/gecko_*_new.svg'))
    assert files, "expected committed gecko _new.svg ground-truth icons"
    for f in files:
        orig = open(f).read()
        grid, w, h = svg_to_grid(orig)
        assert encode_svg(grid, w, h).rstrip('\n') == orig.rstrip('\n'), f"mismatch: {f}"


def test_encoder_output_shape():
    # 2x1: red pixel then transparent -> single 1-wide run, pen header/footer.
    grid = {(0, 0): '#ff0000'}
    svg = encode_svg(grid, 2, 1)
    assert svg.splitlines()[0] == '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 -0.5 2 1" shape-rendering="crispEdges">'
    assert 'https://codepen.io/shshaw/pen/XbxvNj' in svg
    assert '<path stroke="#ff0000" d="M0 0h1" />' in svg
    assert svg.rstrip().endswith('</svg>')


def test_first_seen_colour_order_and_run_merging():
    # Row 0: AAB  Row 1: BBB  -> A first (0,0), then B; A run len2, B runs merge.
    grid = {(0, 0): '#111111', (1, 0): '#111111', (2, 0): '#222222',
            (0, 1): '#222222', (1, 1): '#222222', (2, 1): '#222222'}
    svg = encode_svg(grid, 3, 2)
    paths = [l for l in svg.splitlines() if l.startswith('<path')]
    assert paths[0].startswith('<path stroke="#111111"')  # first seen
    assert 'M0 0h2' in paths[0]                            # merged horizontal run
    assert paths[1].startswith('<path stroke="#222222"')
    assert 'M2 0h1' in paths[1] and 'M0 1h3' in paths[1]


def test_alpha_zero_skipped():
    from PIL import Image
    img = Image.new('RGBA', (2, 1), (0, 0, 0, 0))
    img.putpixel((0, 0), (10, 20, 30, 255))
    grid, w, h = image_to_grid(img)
    assert grid == {(0, 0): '#0a141e'}  # only the opaque pixel, lowercase hex

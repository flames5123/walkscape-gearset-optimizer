#!/usr/bin/env python3
"""
Property-based tests for RouteGearset color derivation.

Property 14: RouteGearset colors are distinct within a page.

These tests exercise a Python port of the JS deriveGearsetColors(),
hexToHsl(), and hslToHex() functions from travel-route-gearset.js.
The color derivation is pure arithmetic, so we can test without a browser.

Validates: Requirements 11.1
"""

import re
import math
import pytest
from hypothesis import given, settings, assume
import hypothesis.strategies as st

# ============================================================================
# Pure-Python port of JS color functions from travel-route-gearset.js
# ============================================================================

HEX_COLOR_RE = re.compile(r'^#[0-9a-f]{6}$')

FACTION_COLORS = {
    'jarvonia': '#bbdefa',
    'gdte': '#a0e870',
    'trellin': '#a0e870',
    'erdwise': '#fec08d',
    'halfling_rebels': '#b8c375',
    'syrenthia': '#c7b6fc',
    'wallisia': '#e8a060',
    'wrentmark': '#f0d080',
}


def hex_to_hsl(hex_color: str) -> tuple:
    """Port of hexToHsl() from travel-route-gearset.js."""
    hex_color = hex_color.lstrip('#')
    if len(hex_color) == 3:
        hex_color = hex_color[0]*2 + hex_color[1]*2 + hex_color[2]*2

    r = int(hex_color[0:2], 16) / 255
    g = int(hex_color[2:4], 16) / 255
    b = int(hex_color[4:6], 16) / 255

    mx = max(r, g, b)
    mn = min(r, g, b)
    l = (mx + mn) / 2
    h = 0.0
    s = 0.0

    if mx != mn:
        d = mx - mn
        s = d / (2 - mx - mn) if l > 0.5 else d / (mx + mn)
        if mx == r:
            h = ((g - b) / d + (6 if g < b else 0)) / 6
        elif mx == g:
            h = ((b - r) / d + 2) / 6
        else:
            h = ((r - g) / d + 4) / 6

    return (round(h * 360), round(s * 100), round(l * 100))


def hsl_to_hex(h: int, s: int, l: int) -> str:
    """Port of hslToHex() from travel-route-gearset.js."""
    h = ((h % 360) + 360) % 360
    s = max(0, min(100, s)) / 100
    l = max(0, min(100, l)) / 100

    c = (1 - abs(2 * l - 1)) * s
    x = c * (1 - abs((h / 60) % 2 - 1))
    m = l - c / 2
    r, g, b = 0.0, 0.0, 0.0

    if h < 60:
        r, g = c, x
    elif h < 120:
        r, g = x, c
    elif h < 180:
        g, b = c, x
    elif h < 240:
        g, b = x, c
    elif h < 300:
        r, b = x, c
    else:
        r, b = c, x

    def to_hex(v):
        return format(round((v + m) * 255), '02x')

    return f'#{to_hex(r)}{to_hex(g)}{to_hex(b)}'


def derive_gearset_colors(faction_color: str, count: int) -> list:
    """Port of deriveGearsetColors() from travel-route-gearset.js."""
    if count <= 1:
        return [faction_color]

    h, s, l = hex_to_hsl(faction_color)
    min_l = 20
    max_l = 85
    range_l = min(l, max_l) - min_l
    needs_hue_rotation = range_l < (count - 1) * 3

    colors = []
    for i in range(count):
        if needs_hue_rotation:
            hue_step = 360 / count
            new_h = (h + i * hue_step) % 360
            l_step = range_l / (count - 1) if range_l > 0 else 0
            new_l = round(min(l, max_l) - i * l_step)
            colors.append(hsl_to_hex(round(new_h), max(s, 40), max(new_l, min_l)))
        else:
            step = range_l / (count - 1)
            lightness = round(l - i * step)
            colors.append(hsl_to_hex(h, s, lightness))
    return colors


# ============================================================================
# Strategies
# ============================================================================

faction_color_strategy = st.sampled_from(list(FACTION_COLORS.values()))

# Random valid hex colors for broader coverage
random_hex_strategy = st.tuples(
    st.integers(min_value=0, max_value=255),
    st.integers(min_value=0, max_value=255),
    st.integers(min_value=0, max_value=255),
).map(lambda rgb: f'#{rgb[0]:02x}{rgb[1]:02x}{rgb[2]:02x}')

count_strategy = st.integers(min_value=1, max_value=10)


# ============================================================================
# Property 14: RouteGearset colors are distinct within a page
# ============================================================================

class TestGearsetColorUniqueness:
    """Property 14: RouteGearset colors are distinct within a page.

    **Validates: Requirements 11.1**
    """

    @given(count=count_strategy)
    @settings(max_examples=200)
    def test_faction_colors_are_distinct(self, count):
        """Derived colors from any faction color are all distinct."""
        for faction_color in FACTION_COLORS.values():
            colors = derive_gearset_colors(faction_color, count)
            assert len(colors) == count
            assert len(set(colors)) == len(colors), (
                f"Duplicate colors for {faction_color} count={count}: {colors}"
            )

    @given(color=faction_color_strategy, count=count_strategy)
    @settings(max_examples=200)
    def test_correct_count_returned(self, color, count):
        """The number of returned colors always equals the requested count."""
        colors = derive_gearset_colors(color, count)
        assert len(colors) == count

    @given(color=faction_color_strategy, count=count_strategy)
    @settings(max_examples=200)
    def test_all_colors_are_valid_hex(self, color, count):
        """All derived colors are valid 6-digit hex strings."""
        colors = derive_gearset_colors(color, count)
        for c in colors:
            assert HEX_COLOR_RE.match(c), f"Invalid hex color: {c}"

    @given(color=faction_color_strategy)
    @settings(max_examples=200)
    def test_single_count_returns_faction_color(self, color):
        """For count=1, the output is just the faction color unchanged."""
        colors = derive_gearset_colors(color, 1)
        assert colors == [color]

    @given(color=random_hex_strategy, count=st.integers(min_value=2, max_value=5))
    @settings(max_examples=200)
    def test_random_colors_are_distinct(self, color, count):
        """Derived colors from random hex colors are all distinct."""
        colors = derive_gearset_colors(color, count)
        assert len(colors) == count
        assert len(set(colors)) == len(colors), (
            f"Duplicate colors for {color} count={count}: {colors}"
        )

    @given(color=faction_color_strategy, count=st.integers(min_value=2, max_value=10))
    @settings(max_examples=200)
    def test_colors_get_darker(self, color, count):
        """Each successive color has equal or lower lightness (gets darker)."""
        colors = derive_gearset_colors(color, count)
        lightnesses = [hex_to_hsl(c)[2] for c in colors]
        for i in range(1, len(lightnesses)):
            assert lightnesses[i] <= lightnesses[i - 1], (
                f"Color {i} is lighter than {i-1}: {lightnesses}"
            )

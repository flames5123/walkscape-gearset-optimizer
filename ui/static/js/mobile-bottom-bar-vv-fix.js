/*
 * Mobile bottom-bar visual-viewport pin.
 *
 * Bug: on iOS, a `position: fixed; bottom: 0` bar is anchored to the LAYOUT
 * viewport. When the app is resumed (home-screen PWA or Safari tab brought back),
 * the layout viewport height is briefly wrong, so the bottom bar floats above the
 * real screen bottom with a gap under it until a scroll makes Safari recompute.
 *
 * Fix: translate the bottom bar by the difference between the layout-viewport
 * bottom and the visual-viewport bottom, so it hugs the visible bottom. The value
 * is ~0 in the settled state, so we clear the transform entirely then — normal use
 * never holds a transform (avoids the iOS fixed+transform touch-desync).
 *
 * Only runs <=768px. Pins .header-bar in swap mode, else .mobile-tabs.
 */
(function () {
    'use strict';

    const mql = window.matchMedia('(max-width: 768px)');
    const EPS = 1; // px: ignore sub-pixel noise, keep the resting state transform-free

    function bottomBar() {
        if (!mql.matches) return null;
        const swapped = document.body.classList.contains('swap-mobile-bars');
        return document.querySelector(swapped ? '.header-bar' : '.mobile-tabs');
    }

    function clear(el) {
        if (el && el.style.transform) el.style.transform = '';
    }

    function sync() {
        const bar = bottomBar();
        // Clear the bar we are no longer pinning (mode/breakpoint changed).
        const other = document.querySelector('.header-bar') === bar
            ? document.querySelector('.mobile-tabs')
            : document.querySelector('.header-bar');
        clear(other);

        const vv = window.visualViewport;
        if (!bar || !vv) { clear(bar); return; }

        // Leave pinch-zoom alone — transforms misbehave while scaled.
        if (Math.abs(vv.scale - 1) > 0.01) { clear(bar); return; }

        const layoutBottom = document.documentElement.clientHeight;
        const visibleBottom = vv.offsetTop + vv.height;
        const delta = visibleBottom - layoutBottom;

        if (Math.abs(delta) <= EPS) { clear(bar); return; }
        bar.style.transform = `translateY(${delta}px)`;
    }

    function syncSoon() {
        requestAnimationFrame(sync);
        // iOS settles the viewport a beat after resume; re-check once more.
        setTimeout(sync, 250);
    }

    const vv = window.visualViewport;
    if (vv) {
        vv.addEventListener('resize', sync);
        vv.addEventListener('scroll', sync);
    }
    window.addEventListener('pageshow', syncSoon);
    window.addEventListener('focus', syncSoon);
    window.addEventListener('orientationchange', syncSoon);
    window.addEventListener('resize', sync);
    document.addEventListener('visibilitychange', function () {
        if (!document.hidden) syncSoon();
    });
    if (mql.addEventListener) mql.addEventListener('change', syncSoon);

    // Re-pin when the "move icon bar to the bottom" setting is toggled at runtime
    // (main.js flips body.swap-mobile-bars without a reload).
    new MutationObserver(sync).observe(document.body, {
        attributes: true,
        attributeFilter: ['class'],
    });

    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', syncSoon);
    } else {
        syncSoon();
    }
})();

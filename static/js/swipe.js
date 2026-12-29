/*
 * Phase M.1 — swipe-right-to-focus gesture on habit rows.
 *
 * Attaches to any element with `data-swipe-focus="<url>"`. On a horizontal
 * right swipe past the threshold, navigates to that URL. A tap on the same
 * element still fires its normal handler (HTMX log-entry) because we only
 * preventDefault the click when a real swipe happened.
 *
 * Guards:
 *   - Left-edge swipes (start < 24px from screen left) are ignored so iOS
 *     Safari's back-swipe still works inside the installed PWA.
 *   - Vertical movement > 60px aborts tracking so a scroll never
 *     accidentally registers as a swipe.
 *   - Only primary mouse button / touch pointerType triggers.
 *
 * Re-initialises on `htmx:afterSwap` so swapped-in habit rows inherit the
 * gesture without a page reload.
 */
(function () {
  const THRESHOLD_X = 80;   // px of horizontal travel to trigger
  const MAX_Y = 60;         // vertical travel that aborts the gesture
  const EDGE_GUARD = 24;    // ignore swipes that start in the back-gesture zone
  const INIT_KEY = "__tallySwipeBound";

  function initSwipe(root) {
    if (!root || root[INIT_KEY]) return;
    root[INIT_KEY] = true;

    let startX = 0;
    let startY = 0;
    let tracking = false;
    let swiped = false;

    root.addEventListener("pointerdown", (e) => {
      if (e.pointerType === "mouse" && e.button !== 0) return;
      if (e.clientX < EDGE_GUARD) { tracking = false; return; }
      startX = e.clientX;
      startY = e.clientY;
      tracking = true;
      swiped = false;
    });

    root.addEventListener("pointermove", (e) => {
      if (!tracking) return;
      const dx = e.clientX - startX;
      const dy = Math.abs(e.clientY - startY);
      if (dy > MAX_Y) { tracking = false; return; }
      if (dx > THRESHOLD_X) {
        swiped = true;
        tracking = false;
        const url = root.dataset.swipeFocus;
        if (url) window.location.assign(url);
      }
    });

    root.addEventListener("pointerup", () => { tracking = false; });
    root.addEventListener("pointercancel", () => { tracking = false; });

    // Swallow the trailing click so the row's tap action (log) doesn't fire
    // after a swipe. Capture phase so we beat HTMX's own click handler.
    root.addEventListener("click", (e) => {
      if (swiped) {
        e.preventDefault();
        e.stopImmediatePropagation();
        swiped = false;
      }
    }, true);
  }

  function initAll(scope) {
    const root = scope || document;
    if (root.matches && root.matches("[data-swipe-focus]")) initSwipe(root);
    if (root.querySelectorAll) {
      root.querySelectorAll("[data-swipe-focus]").forEach(initSwipe);
    }
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", () => initAll());
  } else {
    initAll();
  }

  // HTMX swaps a replaced habit row into place; attach the gesture again.
  document.body.addEventListener("htmx:afterSwap", (evt) => initAll(evt.target));
})();

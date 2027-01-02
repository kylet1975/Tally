/*
 * Night Glass behaviours that CSS can't do alone:
 *
 *   1. Collapse the large title into a frosted bar once the page scrolls.
 *   2. Keep Today's progress ring + "N of M done" in sync after each HTMX
 *      row swap (the server only re-renders the tapped row).
 */
(function () {
  "use strict";

  // Collapsing the title shortens the page, so use separate thresholds to
  // stop short pages from flickering between the two states.
  function onScroll() {
    var y = window.scrollY;
    var body = document.body;
    if (y > 40) body.classList.add("is-scrolled");
    else if (y < 8) body.classList.remove("is-scrolled");
  }

  function syncTodayProgress() {
    var strip = document.querySelector("[data-today-progress]");
    if (!strip) return;
    var checks = document.querySelectorAll("#today-habits .habit-row__check");
    var done = document.querySelectorAll('#today-habits .habit-row__check[aria-pressed="true"]');
    var total = checks.length;
    var doneEl = strip.querySelector("[data-done]");
    var totalEl = strip.querySelector("[data-total]");
    var fill = strip.querySelector(".progress-ring__fill");
    if (doneEl) doneEl.textContent = done.length;
    if (totalEl) totalEl.textContent = total;
    if (fill) {
      var pct = total ? Math.round((done.length / total) * 100) : 0;
      fill.style.strokeDasharray = pct + " 100";
      fill.style.opacity = pct ? "1" : "0"; // a round cap would draw a dot at 0%
    }
  }

  document.addEventListener("DOMContentLoaded", function () {
    onScroll();
    syncTodayProgress();
  });
  window.addEventListener("scroll", onScroll, { passive: true });
  document.body.addEventListener("htmx:afterSwap", syncTodayProgress);
})();

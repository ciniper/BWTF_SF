// A second request does the slow work after the page is visible. The server
// decides whether to contact SFPUC, even for tabs left open past three minutes.
(() => {
  "use strict";
  const {feedRefresh, feedExpiry} = document.body.dataset;
  const board = document.querySelector(".board");
  const dialog = document.getElementById("city-email-dialog");
  // Measure from the first byte. The wall clock also advances while a device sleeps.
  const loaded = performance.getEntriesByType("navigation")[0]?.responseStart || 0;
  const origin = Date.now() - performance.now();
  const elapsed = () => Math.max(performance.now(), Date.now() - origin) - loaded;
  const expiresAt = Number(feedExpiry) > 0 ? Number(feedExpiry) * 1000 : Infinity;
  const key = "today-last-feed-reload";
  let reloadAt = 300000, idleUntil = 0, timer, reloading = false;
  const reading = () => dialog?.open || document.querySelector(".sp-modal.open");

  // Capture real input before Leaflet handles it. Automatic zooms, hovering and
  // closing a reader do not start another quiet period.
  function mapInput(event) {
    if (!event.isTrusted || (event.type === "pointermove" && !event.buttons)) return;
    // Keyboard focus can stay on the marker while arrows and Escape operate the sample.
    if (event.type === "keydown" && (event.key === "Escape" || reading())) return;
    if (event.target.closest(".map-col, #zones, .board-toggles, #day-strip, #zone-sites")) {
      idleUntil = elapsed() + 30000;
    }
  }
  for (const type of ["pointerdown", "pointermove", "pointerup", "click", "keydown"]) {
    board.addEventListener(type, mapInput, {capture:true, passive:true});
  }

  // One timer for the ordinary reload, successful recovery, map use and hard
  // expiry. Closing either reader only rechecks the existing deadlines.
  function schedule() {
    if (reloading) return;
    clearTimeout(timer);
    const now = elapsed();
    const due = Math.min(expiresAt, Math.max(reloadAt, idleUntil));
    if (now < due) {
      timer = setTimeout(schedule, Math.ceil(due - now));
      return;
    }
    if (now >= expiresAt) {
      board.hidden = true;
      document.getElementById("status-expired").hidden = false;
    }
    if (document.hidden || reading()) {
      if (now < expiresAt && Number.isFinite(expiresAt)) {
        timer = setTimeout(schedule, Math.ceil(expiresAt - now));
      }
      return;
    }
    reloading = true;
    if (reloadAt === 0) {
      try { sessionStorage.setItem(key, String(Date.now())); } catch { /* Storage may be blocked. */ }
    }
    location.reload();
  }
  dialog?.addEventListener("close", schedule);
  document.addEventListener("sample-popover-close", schedule);
  document.addEventListener("visibilitychange", schedule);
  window.addEventListener("pageshow", schedule);
  schedule();

  // A reload can land on a different instance which has no live copy.
  // Limit automatic recovery reloads to one per tab per minute.
  async function refresh() {
    if (reloading) return;
    try {
      const r = await fetch("/api/today/refresh", {method:"POST", cache:"no-store"});
      if (r.ok && (await r.json()).fresh) {
        if (Date.now() - Number(sessionStorage.getItem(key)) >= 60000) {
          reloadAt = 0;
          return schedule();
        }
      }
    } catch { /* Leave the board intact until expiry. */ }
    setTimeout(refresh, 60000);
  }
  if (feedRefresh !== undefined) setTimeout(refresh, Math.max(0, Number(feedRefresh) * 1000 - elapsed()));
})();

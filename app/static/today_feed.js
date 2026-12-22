// A second request does the slow work after the page is visible. The server
// decides whether to contact SFPUC, even for tabs left open past three minutes.
(() => {
  "use strict";
  const {feedRefresh, feedExpiry} = document.body.dataset;
  if (feedRefresh === undefined) return;
  const dialog = document.getElementById("city-email-dialog");
  let reloading = false;
  function reload() {
    if (reloading) return;
    reloading = true;
    if (dialog?.open) dialog.addEventListener("close", () => location.reload(), {once:true});
    else location.reload();
  }

  // A page opened just before expiry cannot wait for its five-minute reload.
  // Include time spent loading scripts without depending on the device's clock.
  const loaded = performance.getEntriesByType("navigation")[0]?.responseStart || 0;
  const delay = seconds => Math.max(0, Number(seconds) * 1000 + loaded - performance.now());
  if (Number(feedExpiry) > 0) {
    setTimeout(reload, delay(feedExpiry));
    const checkExpiry = () => { if (!document.hidden && delay(feedExpiry) === 0) reload(); };
    window.addEventListener("pageshow", checkExpiry);
    document.addEventListener("visibilitychange", checkExpiry);
  }

  // A reload can land on a different instance which has no live copy.
  // Limit automatic recovery reloads to one per tab per minute.
  const key = "today-last-feed-reload";
  async function refresh() {
    if (reloading) return;
    try {
      const r = await fetch("/api/today/refresh", {method:"POST", cache:"no-store"});
      if (r.ok && (await r.json()).fresh) {
        const now = Date.now();
        if (now - Number(sessionStorage.getItem(key)) >= 60000) {
          sessionStorage.setItem(key, String(now));
          return reload();
        }
      }
    } catch { /* Leave the board intact until expiry. */ }
    setTimeout(refresh, 60000);
  }
  setTimeout(refresh, delay(feedRefresh));
})();

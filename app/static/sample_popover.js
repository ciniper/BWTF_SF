/* Sample popover — the "latest sample" chips on the alerts and forecast pages
 * open this instead of the raw DataSF rows: one mini bar graph per indicator
 * (Enterococcus, fecal coliform, total coliform), styled like the Source
 * Comparison's head-to-head bars, with the raw rows still one click away.
 * Data: /api/sample-day?station=<DataSF source id>[&date=YYYY-MM-DD] for the
 * city, /api/sample-day?bwtf=<Surfrider site name or site key>[&date=…] for a Surfrider
 * collection (one Enterococcus bar plus the volunteer's field notes)
 * (features/comparison/samples.py). Chart.js loads on first open only, so the
 * pages that include this script pay nothing until a chip is clicked.
 * Any element with data-sample-station or data-sample-bwtf opens it;
 * data-sample-name, data-sample-date and data-sample-feed-date are optional. */
(function () {
  /* Charts are drawn by /static/charts.js (BWTFCharts); it is loaded on demand if the page did not include it. */
  function ensureCharts() {
    var need = window.BWTFCharts ? Promise.resolve() : new Promise(function (res, rej) {
      var t = document.createElement("script"); t.src = "/static/charts.js"; t.onload = res; t.onerror = function () { rej(new Error("charts module did not load")); }; document.head.appendChild(t); });
    return need.then(function () { return window.BWTFCharts.ensureChart(); });
  }
  var CSS = ".sp-modal{position:fixed;inset:0;background:rgba(38,39,42,.55);display:none;align-items:center;justify-content:center;padding:20px;z-index:5000;font-family:'Roboto','Segoe UI',Arial,sans-serif;color:#26272a}" +
    ".sp-modal.open{display:flex}.sp-box{position:relative;background:#fff;border-radius:0;max-width:860px;width:100%;padding:20px 56px;box-shadow:0 24px 60px rgba(0,0,0,.3);max-height:92vh;overflow:auto}" +
    ".sp-arrow{position:absolute;top:0;bottom:0;width:44px;border:0;background:transparent;color:#54576F;font-size:34px;line-height:1;cursor:pointer;font-family:inherit;display:flex;align-items:center;justify-content:center;padding:0}" +
    ".sp-arrow.prev{left:0;border-radius:20px 0 0 20px}.sp-arrow.next{right:0;border-radius:0 20px 20px 0}.sp-arrow:hover:not(:disabled){background:#eef2f4;color:#0072BC}.sp-arrow:disabled{opacity:.2;cursor:default}.sp-arrow[hidden]{display:none}" +
    ".sp-latest{display:inline-block;vertical-align:2px;margin-left:8px;padding:1px 8px;border-radius:0;background:#0072BC;color:#fff;font-size:11px;font-weight:700;letter-spacing:.06em;text-transform:uppercase}" +
    "@media (max-width:600px){.sp-box{padding:16px 40px}.sp-arrow{width:34px;font-size:28px}}" +
    ".sp-head{display:flex;justify-content:space-between;align-items:center;gap:12px}.sp-head h2{margin:0;font-size:19px;color:#26272a}" +
    ".sp-close{border:none;background:#eef2f4;border-radius:0;padding:8px 12px;cursor:pointer;font-weight:700;color:#26272a;font-size:14px;font-family:inherit}" +

    ".sp-stale{background:#fdf3e6;border:1px solid #f0c9a0;color:#7a3e10;border-radius:0;padding:10px 14px;margin:10px 0 2px;font-size:13.5px;line-height:1.5}.sp-stale[hidden]{display:none}.sp-stale b{display:block;font-size:15px;margin-bottom:2px}" +
    ".sp-date{margin:4px 0 0;font-size:16px;font-weight:700;color:#0072BC}.sp-date:empty{display:none}" +
    ".sp-note{color:#54576F;font-size:12.5px;margin:6px 0 12px;line-height:1.5}.sp-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(200px,1fr));gap:14px}.sp-grid.one{grid-template-columns:minmax(200px,340px)}" +
    ".sp-field{color:#54576F;font-size:12.5px;margin:12px 0 0;line-height:1.5}.sp-field:empty{display:none}" +
    ".sp-cell{border:1px solid #d9e4e8;border-radius:0;padding:10px 12px}.sp-label{font-family:'Roboto Condensed','Roboto',sans-serif;font-size:14px;text-transform:none;letter-spacing:0;color:#26272A;font-weight:700;margin:0 0 4px}" +
    ".sp-chart{position:relative;height:170px}.sp-vals{margin-top:6px;font-size:13px;font-weight:700}.sp-val{display:inline-block;padding:1px 7px;border-radius:0;background:#eef2f4;margin-right:4px}" +
    ".sp-val.over{background:#d15c5c;color:#fff}.sp-val.caution{background:#fbeccd;color:#7a5200}.sp-val.none{background:transparent;color:#98a3ab;font-weight:600}" +
    ".sp-links{display:flex;flex-wrap:wrap;gap:8px;margin:14px 0 0;font-size:12.5px}" +
    ".sp-links a{display:inline-block;padding:6px 13px;border-radius:0;border:2px solid #c9dcea;background:#fff;color:#0072BC;font-weight:700;text-decoration:none;line-height:normal}.sp-links a:hover{border-color:#0072BC}";   // pills, like the pages' cross-links (Chase, 2026-10-20)
  var el = null, charts = [];
  var esc = function (s) { return String(s == null ? "" : s).replace(/[&<>"]/g, function (c) { return {"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]; }); };
  var fmt = function (n) { return n == null ? "—" : Number(n).toLocaleString(); };
  function modal() {
    if (el) return el;
    var st = document.createElement("style"); st.textContent = CSS; document.head.appendChild(st);
    if (!document.getElementById("sp-font")) { var f = document.createElement("link"); f.id = "sp-font"; f.rel = "stylesheet"; f.href = "https://fonts.googleapis.com/css2?family=Roboto+Condensed:wght@700&display=swap"; document.head.appendChild(f); }   // the chart labels in Roboto Condensed Bold (2026-11-23)
    el = document.createElement("div"); el.className = "sp-modal"; el.setAttribute("role", "dialog"); el.setAttribute("aria-modal", "true");
    el.innerHTML = '<div class="sp-box"><button type="button" class="sp-arrow prev" id="sp-prev" title="Older sample (←)" aria-label="Older sample">&lsaquo;</button><button type="button" class="sp-arrow next" id="sp-next" title="Newer sample (→)" aria-label="Newer sample">&rsaquo;</button><div class="sp-head"><h2 id="sp-title"></h2><button class="sp-close" type="button">Close &times;</button></div>' +
      '<p class="sp-date" id="sp-date"></p><div class="sp-stale" id="sp-stale" role="status" hidden></div><p class="sp-note" id="sp-note"></p><div class="sp-grid" id="sp-grid"></div><p class="sp-field" id="sp-field"></p><p class="sp-links" id="sp-links"></p></div>';
    document.body.appendChild(el);
    el.querySelector(".sp-close").addEventListener("click", close);
    el.addEventListener("click", function (e) { if (e.target === el) close(); });
    document.addEventListener("keydown", function (e) {
      if (!el.classList.contains("open")) return;
      if (e.key === "Escape") close();
      else if (e.key === "ArrowLeft") step(-1);
      else if (e.key === "ArrowRight") step(1);
    });
    el.querySelector("#sp-prev").addEventListener("click", function () { step(-1); });
    el.querySelector("#sp-next").addEventListener("click", function () { step(1); });
    return el;
  }
  function close() {
    if (!el || !el.classList.contains("open")) return;
    clearTimeout(REFRESH); REQUEST++; el.classList.remove("open");
    el.querySelector(".sp-box").style.minHeight = "";
    charts.forEach(function (c) { c.destroy(); }); charts = [];
    // A caller can replace the sample in the same turn. Only signal a settled close.
    queueMicrotask(function () {
      if (!el.classList.contains("open")) document.dispatchEvent(new Event("sample-popover-close"));
    });
  }
  /* ‹ › step through every day the site was sampled (/api/sample-dates, fetched once per site).
     Chase, 2026-09-29: "select a left arrow to go to the previous sample and right arrow to go to the next (if you're not on the latest)". */
  var CUR = null, DATES = {}, DATES_AT = {}, PENDING = {}, REQUEST = 0, REFRESH = null;
  function navKey(opts) { return opts.bwtf ? "bwtf:" + opts.bwtf : "station:" + opts.station; }
  /* The arrows show at once: older is assumed to exist, newer is off while on the latest. The list of
     sampled days (/api/sample-dates) arrives in the background and only tightens the two ends. */
  function updateNav() {
    var prev = el.querySelector("#sp-prev"), next = el.querySelector("#sp-next");
    if (!CUR) { prev.hidden = next.hidden = true; return; }
    prev.hidden = next.hidden = false;
    var list = DATES[navKey(CUR.opts)], onLatest = !CUR.opts.date;
    if (!list) { prev.disabled = false; next.disabled = onLatest; prev.title = "Older sample (←)"; next.title = onLatest ? "This is the newest sample" : "Newer sample (→)"; return; }
    var i = list.indexOf(CUR.date);
    prev.disabled = i <= 0; next.disabled = onLatest || i < 0 || i >= list.length - 1;
    prev.title = i > 0 ? "Older sample: " + list[i - 1] + " (←)" : "This is the oldest sample";
    next.title = next.disabled ? "This is the newest sample" : "Newer sample: " + list[i + 1] + " (→)";
  }
  function datesFor(opts) {
    var key = navKey(opts);
    if (DATES[key] && Date.now() - (DATES_AT[key] || 0) < 30000) return Promise.resolve(DATES[key]);
    if (!PENDING[key]) {
      var q = new URLSearchParams(opts.bwtf ? { bwtf: opts.bwtf } : { station: opts.station });
      PENDING[key] = fetch("/api/sample-dates?" + q).then(function (r) { return r.json(); }).then(function (j) {
        DATES[key] = (j && j.ok && Array.isArray(j.dates)) ? j.dates : []; DATES_AT[key] = Date.now(); delete PENDING[key];
        if (CUR && navKey(CUR.opts) === key) {
          if (CUR.date && DATES[key].indexOf(CUR.date) < 0) { DATES[key].push(CUR.date); DATES[key].sort(); }
          updateNav();
        }
        return DATES[key];
      }).catch(function () { delete PENDING[key]; return []; });
    }
    return PENDING[key];
  }
  function step(dir) {
    if (!CUR || !CUR.date) return;
    var cur = CUR;
    el.querySelector("#sp-note").textContent = "Loading…";
    datesFor(cur.opts).then(function (list) {
      if (CUR !== cur) return;
      var i = list.indexOf(cur.date), j = i + dir;
      if (i < 0 || j < 0 || j >= list.length) { updateNav(); if (el.querySelector("#sp-note").textContent === "Loading…") el.querySelector("#sp-note").textContent = ""; return; }
      var next = Object.assign({}, cur.opts, { date: list[j] });
      if (j === list.length - 1) next.date = "";          // back on the newest: the plain view, with the Latest stamp and the unpublished-sample banner if it applies
      open(next);
    });
  }
  function loadNav(d, opts) {
    var key = navKey(opts);
    if (d.date && DATES[key] && DATES[key].indexOf(d.date) < 0) { DATES[key].push(d.date); DATES[key].sort(); }
    CUR = { opts: opts, date: d.date || "" }; updateNav(); datesFor(opts);
  }
  function refreshWhileWaiting(d, opts) {
    clearTimeout(REFRESH);
    if (opts.bwtf || opts.date || !(d.early || d.pending_sample || (d.pending_codes || []).length)) return;
    var requestId = REQUEST;
    REFRESH = setTimeout(function () {
      if (requestId !== REQUEST || !el.classList.contains("open")) return;
      var q = new URLSearchParams({station: opts.station});
      if (opts.feedDate) q.set("feed_date", opts.feedDate);
      fetch("/api/sample-day?" + q).then(function(r){ return r.json(); }).then(function(next){
        if (requestId !== REQUEST) return;
        if (next.ok === false) throw new Error("refresh unavailable");
        render(next, opts);
      }).catch(function(){
        if (requestId !== REQUEST) return;
        el.querySelector("#sp-note").textContent = "Could not refresh. This shows the last loaded results. We will try again soon.";
        refreshWhileWaiting(d, opts);
      });
    }, 60000);
  }
  function open(opts) {
    clearTimeout(REFRESH);
    var requestId = ++REQUEST;
    var m = modal(), box = m.querySelector(".sp-box");
    if (m.classList.contains("open") && box.offsetHeight) box.style.minHeight = box.offsetHeight + "px";   // the box keeps its size while the next sample loads
    m.querySelector("#sp-title").textContent = opts.name || opts.station || opts.bwtf;
    m.querySelector("#sp-note").textContent = "Loading the lab results…"; m.querySelector("#sp-date").textContent = "";
    m.querySelector("#sp-grid").innerHTML = ""; m.querySelector("#sp-links").innerHTML = ""; m.querySelector("#sp-field").textContent = ""; m.querySelector("#sp-stale").hidden = true;
    CUR = { opts: opts, date: opts.date || "" }; updateNav();
    m.classList.add("open");
    var q = new URLSearchParams(opts.bwtf ? { bwtf: opts.bwtf } : { station: opts.station }); if (opts.date) q.set("date", opts.date); if (opts.feedDate && !opts.bwtf) q.set("feed_date", opts.feedDate);
    Promise.all([fetch("/api/sample-day?" + q).then(function (r) { return r.json(); }), ensureCharts()])
      .then(function (res) { if (requestId === REQUEST) render(res[0], opts); })
      .catch(function (e) { if (requestId === REQUEST) m.querySelector("#sp-note").textContent = "Could not load the results: " + e; });
  }
  function render(d, opts) {
    var m = modal(), note = m.querySelector("#sp-note"), grid = m.querySelector("#sp-grid"), links = m.querySelector("#sp-links"), fieldEl = m.querySelector("#sp-field");
    if (d.ok === false) { note.textContent = d.error || "No Data"; return; }
    refreshWhileWaiting(d, opts);
    var surf = d.source === "bwtf";
    m.querySelector("#sp-title").textContent = d.name || opts.name || opts.station || opts.bwtf;
    charts.forEach(function (c) { c.destroy(); }); charts = [];
    var newest = !surf && !opts.date;   // the banner belongs to the newest view only
    var stale = m.querySelector("#sp-stale"), newer = newest && d.pending_sample;
    loadNav(d, opts);
    var day = function (iso) { return new Date(iso + "T12:00:00").toLocaleDateString(undefined, { weekday: "long", month: "short", day: "numeric" }); };
    var older = d.found ? "The sample below is the latest sample in this view, " + esc(day(d.date)) + "." : "This view also has no older results.";
    if (newer) {
      stale.innerHTML = "<b>There is a newer sample, but its results are not available here</b>The city collected a sample " + esc(day(d.pending_sample.sample_date)) + ". Its numbers are not available in this view yet. " + older;
      stale.hidden = false;
    }
    if (!d.found) { note.textContent = (surf ? "No Surfrider sample at this site" : "This station has no lab results") + (opts.date ? " on " + opts.date : "") + "."; return; }
    var dt = new Date(d.date + "T12:00:00");
    m.querySelector("#sp-date").innerHTML = "Sampled " + esc(dt.toLocaleDateString(undefined, { weekday: "long", month: "long", day: "numeric", year: "numeric" })) + (surf && d.times && d.times.length ? " at " + esc(d.times.join(" and ")) : "")
      + (opts.date || newer ? "" : '<span class="sp-latest">Latest</span>');   // a newer sample exists: this one is not the latest
    var parts = [];
    if (surf) parts.push("Surfrider Blue Water Task Force volunteer lab");
    if (d.early) parts.push("Early SFPUC lab results, before DataSF publishes them");
    if (d.note) parts.push(d.note);
    if (d.n_samples > 1) parts.push(surf ? d.n_samples + " collections that day" : d.n_samples + " samples that day (the city dataset has the date but not the time)");
    parts.push(d.units + " · dashed line = state single-sample limit" + (d.caution ? ", dotted = caution range (" + d.caution + ")" : ""));
    note.textContent = parts.join(" · ");
    var f = d.field || {};
    fieldEl.textContent = [f.tested_by ? "Tested by " + f.tested_by : "", f.air ? "air " + f.air : "", f.water ? "water " + f.water : "", f.sky ? "sky " + f.sky : "", f.wind ? "wind " + f.wind : "",
                           f.tide ? "tide " + f.tide : "", f.waves ? "waves " + f.waves : "", f.rain ? "rain " + f.rain : ""].filter(Boolean).join(" · ") + (f.comments ? " — " + f.comments : "");
    var shown = d.analytes.filter(function (a) { return (d.cells[a.code] || []).length || (d.pending_codes || []).indexOf(a.code) >= 0; });   // an indicator the lab did not run is left out, not shown as "not reported"
    if (!shown.length) shown = d.analytes.slice(0, 1);
    grid.className = "sp-grid" + (shown.length === 1 ? " one" : "");
    grid.innerHTML = shown.map(function (a) {
      var vals = d.cells[a.code] || [];
      var pending = (d.pending_codes || []).indexOf(a.code) >= 0;
      var chips = vals.length ? vals.map(function (v) { return '<span class="sp-val' + (v.over ? " over" : v.caution ? " caution" : "") + '">' + esc(v.raw) + "</span>"; }).join("") : '<span class="sp-val none">' + (pending ? 'pending' : 'not reported') + '</span>';
      var seen = (d.indicator_seen || {})[a.code], provenance = "";
      if ((d.indicator_sources || {})[a.code] === "getcsv") {
        provenance = "Early SFPUC lab result";
        if (seen) provenance += (seen.censored ? " · seen by " : " · first seen ") + new Date(seen.at).toLocaleString(undefined, { month: "short", day: "numeric", hour: "numeric", minute: "2-digit", timeZone: "America/Los_Angeles" }) + " PT";
      }
      var why = (a.code === "COLI_TOTAL" && d.ratio_applied) ? ' <span title="' + esc(d.ratio_note) + '">(ratio rule)</span>' : "";
      return '<div class="sp-cell"><div class="sp-label">' + esc(String(a.label).replace(/\bcoliform\b/g, "Coliform")) + " · Limit " + fmt(d.limits[a.code]) + why.replace("(ratio rule)", "(Ratio Rule)") + '</div><div class="sp-chart"><canvas data-code="' + esc(a.code) + '"></canvas></div><div class="sp-vals">' + chips + "</div>" + (provenance ? '<p class="sp-note">' + esc(provenance) + "</p>" : "") + "</div>";
    }).join("");
    shown.forEach(function (a) {
      var vals = d.cells[a.code] || [], limit = d.limits[a.code], canvas = grid.querySelector('canvas[data-code="' + a.code + '"]');
      if (!vals.length) { canvas.parentElement.innerHTML = '<div style="height:100%;display:flex;align-items:center;justify-content:center;color:#98a3ab;font-size:12.5px">' + ((d.pending_codes || []).indexOf(a.code) >= 0 ? 'Result pending' : 'no result') + '</div>'; return; }
      var labels = vals.length > 1 ? vals.map(function (_, i) { return "sample " + (i + 1); }) : ["result"];
      var ys = vals.map(function (v) { return v.value; }), ymax = Math.max(limit * 1.15, Math.max.apply(null, ys.map(function (y) { return y || 0; })) * 1.1);
      charts.push(window.BWTFCharts.miniBars(canvas, { label: a.label, values: vals, limit: limit, caution: a.code === "ENTERO" ? d.caution : 0 }));
    });
    links.innerHTML = (d.early ? '<a href="https://infrastructure.sfwater.org/lims.asmx/getCSV" target="_blank" rel="noopener noreferrer">SFPUC lab feed</a>' : '') + (d.results_url ? '<a href="' + esc(d.results_url) + '" target="_blank" rel="noopener noreferrer">' + (surf ? "Site report on bwtf.surfrider.org" : "Raw results on SF Gov Open Data") + "</a>" : "") +
      '<a href="' + esc(d.viewer_url) + '">All Samples for This Site</a><a href="' + esc(d.graph_url) + '">Graphs for This Site</a>';
  }
  function fromEl(a) { return { station: a.dataset.sampleStation, bwtf: a.dataset.sampleBwtf, name: a.dataset.sampleName, date: a.dataset.sampleDate || "", feedDate: a.dataset.sampleFeedDate || "", changed: a.dataset.sampleChanged || "", changedAt: a.dataset.sampleChangedAt || "" }; }
  document.addEventListener("click", function (e) {
    var a = e.target.closest("[data-sample-station],[data-sample-bwtf]");
    if (!a) return;
    if (e.target.closest("a[href]") && (e.metaKey || e.ctrlKey || e.shiftKey)) return;   // modifier-click a real link: let the raw rows open
    e.preventDefault();
    open(fromEl(a));
  });
  document.addEventListener("keydown", function (e) {
    if (e.key !== "Enter" && e.key !== " ") return;
    var a = e.target.closest ? e.target.closest("[data-sample-station][role=button],[data-sample-bwtf][role=button]") : null;
    if (!a) return;
    e.preventDefault();
    open(fromEl(a));
  });
  window.SamplePopover = { open: open, close: close, charts: function () { return charts.slice(); } };
})();

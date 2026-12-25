"""The Today board's builder and the site's page directory.

``today_board`` / ``board_context`` build the board the home page (/, also /today) opens on;
``HUBS`` is the page directory, behind the hub cards that sat under Today's board (``hubs_with_facts`` with live facts from
``_live_facts``); ``NAV_SECTIONS`` is the shared top bar (``nav_model``). The module name is historical: it rendered the Main page at ``/``,
deleted 2026-09-30 (Chase: "wholesale delete the main page"); Today has served ``/`` since
2026-10-01 and keeps answering at /today too (``PAGE_ALIASES``).
Everything is wrapped defensively so a flaky upstream never blanks the board.
"""
import re
from datetime import date, datetime, timedelta

from html import escape as _esc
from flask import render_template

from shared.zones import ZONES, ZONE_GRID_ORDER
from shared.clock import PACIFIC, days_ago_text, now_pacific, now_utc
from features.today.feed import EXPIRE, REFRESH, RETRY, feed
from shared.risk_levels import LEVELS, level_of, level_of_percent, whole_percent

SURFRIDER_LOGO_URL = "https://f.hubspotusercontent20.net/hubfs/20811975/SF-Horizontal-Logo_RGB_Black_crop_small.png"

# The feature pages, grouped into hubs by the question a visitor is
# asking (Chase, 2026-09-28): is it safe today · what did the labs find · what
# did the city report · how it all works (Learn, 2026-10-18). Each row is (href, title, blurb, static fact); the fact
# is replaced by a live one from _live_facts when a source answers in time.
# Icon keys map to the inline SVG sprite in _icons.html.
HUBS = [
    {
        "key": "today", "icon": "bell", "title": "Today & alerts",
        "sub": "Is the water safe, and tell me when it isn't",
        "primary": ("/signup", "Get beach alerts",
                    "Pick your beach areas and get an email when the city posts one for bacteria or a sewage discharge. No digest, no marketing."),
        "rows": [
            ("/", "Today",
             "Every beach's status on the city map, by zone, with layers for rain, outfalls, overflow risk, Surfrider's results and a replay of past days.",
             "the board · layers"),
            ("/forecast", "Water Quality Forecast",
             "Modeled beach risk from combined sewer discharges and lingering effects, plus SewerCast same-day discharge impact risk by beach zone. Not a lab measurement or an all-causes forecast.",
             "discharge-linked beach risk · next 5 days"),
            # Admin (/alerts, the Sewage Alert System until 2026-11-04) left this row for a footer link the same day
            # (app/templates/_frame.html), so beta testers never meet a passphrase page in the tabs
        ],
    },
    {
        "key": "water", "icon": "flask", "title": "The water record",
        "sub": "What the labs found",
        "primary": None,
        "rows": [
            ("/analysis", "Site Report Card",
             "How often each shoreline site fails the state bacteria standard — rankings, storm-season effect, and year-by-year trends from the city's lab data.",
             "rankings · trends"),
            ("/samples", "Samples",
             "Every published result from the city's lab and Surfrider's volunteers, one row per sample, with the volunteers' field notes.",
             "every result · both programs"),
            ("/graphs", "Graphs",
             "Any site over time: all three indicators on one plot with the state limits drawn in, or the city against Surfrider head to head.",
             "any site · all indicators"),
            ("/compare", "Source Comparison",
             "The six beaches both programs sample, head to head: Surfrider's volunteer lab against the city's, latest result and agreement per site.",
             "six dual beaches · head to head"),   # a row like the others, not a sub-row under Graphs (Chase, 2026-09-29)
        ],
    },
    {
        "key": "record", "icon": "clipboard", "title": "Discharges & postings",   # discharges first (Chase, 2026-11-04)
        "sub": "What the city reported, and when",
        "primary": None,
        "rows": [
            ("/discharges", "Discharge Ledger",
             "Every combined-sewer discharge SFPUC reported to regulators since 2011 — outfall, duration, and gallons — by location and year.",
             "filed with regulators · since 2011"),
            ("/postings", "Beach Postings",
             "Every beach advisory San Francisco filed with the State since 1999 — when each beach was posted, for how long, and why — from the State Water Board's BeachWatch record.",
             "filed with the State · since 1999"),
            ("/cso-history", "Online Postings Timeline",
             "Every posting and sewage-overflow flag the city's online map showed, as our real-time watcher saw it, plotted per station.",
             "as the feed showed them · since Aug 2026"),
        ],
    },
    {
        "key": "learn", "icon": "microscope", "title": "Learn",
        "sub": "How the sewers, the labs and the record work",
        "primary": None, "card": False,   # its own top tab (Chase, 2026-10-18); Today links it with the Learn bar, not a hub card
        "rows": [
            ("/learn", "Learn",
             "How San Francisco's sewers meet the shore, how the lab counts bacteria, and a century and a half of the system.",
             "the system · the lab · the record"),
            ("/learn/collect", "Collect", "Where we sample, how to take a sample, and the sheet's conditions.", "four sites · the sheet"),
            ("/learn/record", "Record", "Document a site with photos, access tips, and notes.", "site photos · volunteer notes"),
        ],
    },
]

# The top bar (design/nav, 2026-11-06): one row of four destinations, each a real page. Today and Forecast
# stand alone; Data and Learn hold several pages, listed in ``groups`` and drawn as a switcher in the page head
# (_frame.html page_head), so sibling pages stay one click apart without a second bar under the first. Signup is
# the bar's own button and About its own link, so neither is a section. Each page is (href, short nav label,
# other addresses that light it: a page's own subpages). HUBS stays the page directory behind the cards.
NAV_SECTIONS = [
    {"key": "today", "title": "Today", "icon": "waves", "href": "/", "groups": []},
    {"key": "forecast", "title": "Forecast", "icon": "cloud-rain", "href": "/forecast", "groups": []},
    {"key": "data", "title": "Data", "icon": "chart", "href": "/data", "groups": [
        {"key": "water", "label": "Lab results", "sub": "What the labs found", "icon": "flask", "pages": [
            ("/analysis", "Report card", ("/analysis/testing",)),
            ("/samples", "Samples", ()),
            ("/graphs", "Graphs", ()),
            ("/compare", "Compare", ()),
        ]},
        {"key": "record", "label": "City records", "sub": "What the city reported, and when", "icon": "clipboard", "pages": [
            ("/discharges", "Discharges", ("/discharges/reporting",)),
            ("/postings", "Postings", ()),
            ("/cso-history", "Online timeline", ()),
        ]},
    ]},
    {"key": "learn", "title": "Learn", "icon": "microscope", "href": "/learn", "groups": [
        {"key": "learn", "label": "", "sub": "", "icon": "microscope", "pages": [
            ("/learn", "How it works", ()),
            ("/learn/collect", "Collect a sample", ()),
            ("/learn/record", "Record", ()),
        ]},
    ]},
]


def nav_model() -> list[dict]:
    """The sections for the shared top bar and the phone tab bar (app/templates/_frame.html), from
    NAV_SECTIONS. ``paths`` are every address that lights the section; ``switcher`` says whether its
    pages get the in-page switcher (more than one page). Each page carries ``paths`` too: its own
    address and its subpages'. Set as the Jinja global ``NAV`` in app/wsgi.py."""
    out = []
    for s in NAV_SECTIONS:
        groups = [{"key": g["key"], "label": g["label"], "sub": g["sub"], "icon": g["icon"],
                   "pages": [{"href": href, "title": title, "paths": [href, *also]} for href, title, also in g["pages"]]}
                  for g in s["groups"]]
        pages = [p for g in groups for p in g["pages"]]
        paths = list(dict.fromkeys([s["href"]] + [u for p in pages for u in p["paths"]]))
        out.append({"key": s["key"], "title": s["title"], "icon": s["icon"], "href": s["href"],
                    "groups": groups, "paths": paths, "switcher": len(pages) > 1})
    return out


# The two Data pages the index leads with (2026-11-06): the Report Card answers a beachgoer's next question after
# "is it safe today" (how often is my beach a problem), and the Ledger is the accountability record. Each gets
# a large card with a headline number; the group's other pages are listed under it.
DATA_FEATURED = ("/analysis", "/discharges")


def data_index() -> list[dict]:
    """The Data page's cards (/data, features/data_index): the Data section's groups, each page with the
    full title and blurb its HUBS row carries. ``featured`` is the group's page in DATA_FEATURED, ``more``
    the rest in the bar's order."""
    rows = {r[0]: r for h in HUBS for r in h["rows"]}
    data = next(s for s in nav_model() if s["key"] == "data")
    out = []
    for g in data["groups"]:
        pages = [{"href": p["href"], "title": rows[p["href"]][1], "blurb": rows[p["href"]][2]} for p in g["pages"]]
        out.append({**g, "pages": pages, "featured": next(p for p in pages if p["href"] in DATA_FEATURED),
                    "more": [p for p in pages if p["href"] not in DATA_FEATURED]})
    return out


# Model pages and reports — for the curious, out of the public cards.
# Under the hood (How it's built, How we get the records, Model check) left Today on 2026-10-20 (Chase); all three are
# linked from About's "Go deeper" row, How it's built as a section of About itself.

# The home page answers at two addresses: "/" is its name (tabs, logo, links, the canonical tag),
# "/today" serves the same page for every alert email and text since migration 021 links there.
# Never make one redirect to the other: whichever side redirects pays a round trip on every visit.
HOME_URL = "https://bwtf-sf.vercel.app/"
# Admin and its tabs (/alerts, /alerts/costs, /alerts/lab-sop, /alerts/ui-overflow) sit in no hub since 2026-11-04,
# so nothing in the tabs lights for them; their own tab row (alerts/_tabs.html) does
PAGE_ALIASES = {"/today": "/", "/index.html": "/"}


def canonical_path(path: str) -> str:
    """The name a request's page goes by in the tabs: /today and /index.html are the home page."""
    return PAGE_ALIASES.get(path, path)


# Pages behind the coordinators' passphrase: a lock icon in the tabs and the hub rows, and last in their row.
GATED = {"/alerts"}   # Admin, reached from the footer (no hub row since 2026-11-04); its tabs are gated with it in app/wsgi.py

# Flat (href, icon, title, blurb) view of the same pages, kept for anything
# that wants the list (tests, the sitemap of this repo's docs).
PAGES = [(h["primary"][0], "mail", h["primary"][1], h["primary"][2]) for h in HUBS if h["primary"]] + [
    (r[0], {"today": "cloud-rain", "water": "chart", "record": "receipt", "learn": "microscope"}[h["key"]], r[1], r[2])
    for h in HUBS for r in h["rows"]
]

FACTS_BUDGET_SECONDS = 2.5   # the landing page must stay quick; a slow source just keeps its static fact


def _fact_forecast() -> str:
    from features.forecast import page as fp
    row = fp._read_row()
    snap = fp.cached_forecast(row)
    days = [d for d in snap.get("predictions", {}).values() if isinstance(d, dict)]
    today = next((d for d in days if d.get("is_today")), None)
    if not today:
        return ""
    risk = max((float(v) for v in (today.get("zones") or {}).values()), default=None)
    if risk is None:
        return ""
    ahead = [max((float(v) for v in (d.get("zones") or {}).values()), default=0.0)
             for d in days if (d.get("day_offset") or 0) > 0]
    rank = lambda p: LEVELS.index(level_of(p))  # noqa: E731
    tail = " · rising" if ahead and rank(max(ahead)) > rank(risk) else ""   # rising = the risk level goes up ahead (Chase, 2026-10-01)
    return f"today {whole_percent(risk)}% risk{tail}"


def _fact_samples() -> str:
    """Newest city sample day (and sites over) from the mirror, newest Surfrider sample from BWTF."""
    parts = []
    try:
        from shared import supabase as sb
        rows = sb.select("samples", {"select": "sample_date,station_id,exceeds", "order": "sample_date.desc", "limit": 200}) if sb.is_configured() else []
        if rows:
            newest = rows[0]["sample_date"]
            over = len({r["station_id"] for r in rows if r["sample_date"] == newest and r.get("exceeds")})
            d = datetime.strptime(newest[:10], "%Y-%m-%d")
            parts.append(f"city {d:%-m/%-d}" + (f" · {over} over" if over else ""))
    except Exception:
        pass
    try:
        from features.comparison.bwtf_api import SFBWTFClient
        lab = SFBWTFClient(timeout=3).fetch_lab()
        times = [s.latest_time for s in (lab.sites if lab else []) if s.latest_time]
        if times:
            parts.append(f"Surfrider {max(times):%-m/%-d}")
    except Exception:
        pass
    return " · ".join(parts)


def _fact_discharges() -> str:
    import csv
    from features.discharges.page import _CSV
    with open(_CSV, newline="") as fh:
        last = max((r["event_date"] for r in csv.DictReader(fh) if r.get("event_date")), default="")
    if not last:
        return ""
    d = datetime.strptime(last[:10], "%Y-%m-%d")
    return f"filed with regulators · last {d:%b %Y}"


def _fact_timeline() -> str:
    from shared import supabase as sb
    if not sb.is_configured():
        return ""
    rows = sb.select("alert_log", {"select": "created_at,event_type", "event_type": "in.(posted,cso)",
                                   "simulated": "eq.false", "order": "created_at.desc", "limit": 1}) or []
    if not rows:
        return ""
    d = datetime.fromisoformat(str(rows[0]["created_at"]).replace("Z", "+00:00"))
    return f"last posting seen {d:%b %-d}"


def _forecast_risks() -> dict:
    """Today's overflow risk per zone (0–100) and the days ahead, from the forecast cache row —
    what the Today board's zone tiles show, rounded as the Forecast page rounds (halves up), so
    both pages show the same number and level. Empty dict when there is no snapshot."""
    from features.forecast import page as fp
    row = fp._read_row()
    snap = fp.cached_forecast(row)
    days = sorted((d for d in snap.get("predictions", {}).values() if isinstance(d, dict)), key=lambda d: d.get("day_offset") or 0)
    today = next((d for d in days if d.get("is_today")), None)
    if not today or not isinstance(today.get("zones"), dict):
        return {}
    zones = {k: whole_percent(v) for k, v in today["zones"].items() if isinstance(v, (int, float))}
    ahead = [(d.get("label") or d.get("date") or "", whole_percent(max((float(v) for v in (d.get("zones") or {}).values()), default=0.0)))
             for d in days if (d.get("day_offset") or 0) > 0]
    result = {"zones": zones, "ahead": ahead}
    if today.get("water_quality_advisories"):
        result["advisories"] = {z: ("New discharge advisory" if today["date"] in note["dates"]
                                    else "Lingering advisory effect")
                                for z, note in today["water_quality_advisories"].items()}
    return result


_FACT_SOURCES = {
    "_forecast": _forecast_risks,
    "/forecast": _fact_forecast,
    "/samples": _fact_samples,
    "/discharges": _fact_discharges,
    "/cso-history": _fact_timeline,
}


def _live_facts(budget: float = FACTS_BUDGET_SECONDS, sources: dict | None = None) -> dict:
    """{href: fact} for every source that answered within the budget. Each
    source runs in its own thread and any failure or timeout just means the
    row keeps its static fact — the hub page never waits on a slow upstream."""
    from concurrent.futures import ThreadPoolExecutor, wait
    sources = _FACT_SOURCES if sources is None else sources
    if not sources:
        return {}
    out: dict = {}
    pool = ThreadPoolExecutor(max_workers=len(sources), thread_name_prefix="landing-fact")
    futures = {pool.submit(fn): href for href, fn in sources.items()}
    done, _pending = wait(futures, timeout=budget)
    for fut in done:
        try:
            text = fut.result()
            if text:
                out[futures[fut]] = text
        except Exception:
            pass
    pool.shutdown(wait=False, cancel_futures=True)
    return out


def hubs_with_facts(facts: dict | None, skip: tuple = ()) -> list[dict]:
    """HUBS with each row as a dict, the live fact substituted where one came back. ``skip``
    leaves out rows by href — the page the cards sit on, so it never links to itself."""
    facts = facts or {}
    rendered = []
    for h in HUBS:
        if h.get("card") is False:
            continue
        rows = [{"href": r[0], "title": r[1], "blurb": r[2], "gated": r[0] in GATED,
                 "fact": facts.get(r[0], r[3]), "live": r[0] in facts,
                 "sub": r[4] if len(r) > 4 else None}   # optional (href, label): a subpage under this row
                for r in h["rows"] if r[0] not in skip]
        rendered.append({**h, "rows": rows})
    return rendered


# The zone tiles' 2×2 grid, read like a mini map of the city (Chase, 2026-11-08): Baker & China top left (the northwest
# corner), North Beaches top right (the north shore), Ocean Beach bottom left (the west coast), East Beaches bottom right
# (the bay). Display only: board["zones"] keeps registry order, which the map, its labels, the layers and the lead's
# "Discharge advisory: …" list all read. The DOM follows this order, so a screen reader or Tab meets the tiles row by row.
TILE_GRID = ZONE_GRID_ORDER
assert set(TILE_GRID) == set(ZONES) and len(TILE_GRID) == len(ZONES), "the tile grid must place every zone once"

_SHORT = (("Ocean Beach at ", "OB "), ("Baker Beach at Lobos Creek", "Baker Lobos"), ("Baker Beach ", "Baker "), ("Crissy Field ", "Crissy "), (" Street Pier", " St Pier"))


def _short(name: str) -> str:
    for a, b in _SHORT:
        name = name.replace(a, b)
    return name


def _station_status(st) -> str:
    """safe / posted / discharge / unknown from an SFPUC station object (status enum or string)."""
    if getattr(st, "has_cso", False):
        return "discharge"
    v = getattr(getattr(st, "status", None), "value", getattr(st, "status", None))
    return {"safe": "safe", "posted": "posted"}.get(str(v), "unknown")


def _join(names: list[str]) -> str:
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


def today_board(stations: list, risks: dict | None = None, samples_fact: str = "", now: datetime | None = None,
                pending: dict | None = None, lab_dates: dict | None = None) -> dict:
    """Pure: the Today board, the home page's first screen. ``stations`` are SFPUC station
    objects (station_id = SFPUC id, station_name, status, has_cso, sample_date);
    ``risks`` is _forecast_risks(); ``samples_fact`` the samples row's live fact;
    ``lab_dates`` is the latest validated getCSV collection date per source.
    Posting transitions never imply a sample. The legacy ``pending`` argument
    is ignored; kept temporarily for older callers and cached payloads.
    Returns the headline (plain + HTML), the lead sentence, a tone, and one tile
    per zone with every registry station's status, coordinates and DataSF id —
    the tiles' dots and the city map's markers (Chase, 2026-09-29: lead with the
    answer; the map like SFPUC's, zone tiles zoom it)."""
    now = now or now_pacific()
    risks = risks or {}
    by_id = {str(getattr(st, "station_id", "")): st for st in stations}   # SFPUC id → live feed row
    # The city's colours say what SFPUC has posted, so the words do too (2026-11-08: "safe" was the one word on the board that
    # claimed the water, and the feed knows only whether a sign is up). "posted" is SFPUC's status word; the cause is not in the feed.
    status_text = {"safe": "no warning", "posted": "warning posted", "discharge": "discharge advisory", "unknown": "not sampled"}
    tiles, posted, discharging, n_safe, n_graded = [], [], [], 0, 0
    posted_by_zone: dict[str, list] = {}
    cso_by_zone: dict[str, list] = {}
    for zk, z in ZONES.items():
        sts = []
        for source, reg in zip(z.source_ids, z.stations):    # every registry station, so the map and the dots stay complete when the feed is short
            st = by_id.get(reg.sfpuc_id)
            status = _station_status(st) if st is not None else "unknown"
            d = getattr(st, "sample_date", None) if st is not None else None
            feed_date = d.strftime("%Y-%m-%d") if d else ""
            lab_date = (lab_dates or {}).get(source, "")
            if lab_date and lab_date > feed_date:
                d = datetime.strptime(lab_date, "%Y-%m-%d")
            age = (now.date() - d.date()).days if d else None   # how old the city's latest result is, in words wherever the date shows (2026-11-06)
            sts.append({"name": _short(reg.name), "full_name": reg.name, "status": status, "status_text": status_text[status],
                        "cso_note": getattr(st, "cso_note", "") if status == "discharge" else "",
                        "source": source, "lat": reg.lat, "lon": reg.lon, "sampled": d.strftime("%Y-%m-%d") if d else "", "sampled_age_days": age,
                        "sampled_text": f"sampled {days_ago_text(d.date(), now.date())}" if d else "no sample date",
                        "map_sampled": feed_date, "pending": None})
        z_posted = [x["name"] for x in sts if x["status"] == "posted"]
        z_cso = [x["name"] for x in sts if x["status"] == "discharge"]
        z_safe = sum(1 for x in sts if x["status"] == "safe")
        posted += z_posted; discharging += z_cso; n_safe += z_safe; n_graded += z_safe + len(z_posted) + len(z_cso)
        if z_posted:
            posted_by_zone[zk] = z_posted
        if z_cso:
            cso_by_zone[zk] = z_cso
        status = "discharge" if z_cso else "posted" if z_posted else "safe" if z_safe else "unknown"
        text = ("Discharge advisory" if status == "discharge" else f"{len(z_posted)} beach{'es' if len(z_posted) > 1 else ''} posted" if status == "posted"
                else "No warning" if status == "safe" else "Not sampled")   # "All clear" until 2026-11-08: the tile reports the city's posting, not the water
        dates = [x["sampled"] for x in sts if x["status"] != "unknown" and x["sampled"]]
        n_pending = sum(1 for x in sts if x["pending"])   # counted, so one waiting station doesn't read as the whole zone
        published_age = f"sampled {days_ago_text(datetime.strptime(max(dates), '%Y-%m-%d').date(), now.date())}" if dates else "no sample date"
        sampled = (f"{n_pending} sample{'s' if n_pending > 1 else ''} unpublished" if n_pending
                   else published_age)
        meta = (" · ".join(z_cso + z_posted) + f" · {sampled}") if (z_cso or z_posted) else f"{len(sts)} stations · {sampled}"
        risk = (risks.get("zones") or {}).get(zk)
        tiles.append({"key": zk, "label": z.label, "status": status, "status_text": text, "risk": risk,
                      "risk_note": (risks.get("advisories") or {}).get(zk),
                      "level": level_of_percent(risk).key if risk is not None else None,   # the tile's number colour (shared/risk_levels.py)
                      "stations": sts, "meta": meta})
    # The headline reads like a public notice and keeps one shape at any severity: counts only
    # (Chase, 2026-09-29: "beaches" and "posted"). The names go first in the subhead, where a whole
    # zone collapses to "all of <Zone>" and the list stops at three items ("… and N more").
    def describe(names_by_zone: dict) -> str:
        items = []
        for zk, names in names_by_zone.items():
            if len(names) > 1 and len(names) == len(ZONES[zk].stations):
                items.append(f"all of {ZONES[zk].label}")
            else:
                items.extend(names)
        return _join(items) if len(items) <= 3 else ", ".join(items[:3]) + f" and {len(items) - 3} more"
    n_cso, n_posted = len(discharging), len(posted)
    plural = lambda n, one, many: one if n == 1 else many  # noqa: E731
    # Colour carries the grade: the discharge sentence red, the posted sentence orange, the all-clear green,
    # the safe count plain (Chase, 2026-09-29). The headline says what the feed knows today — whether a
    # warning is posted; what the samples showed, and how old they are, goes in the subhead (2026-11-06: "meet
    # state standards today" claimed today's water from a sample up to a week old).
    if n_cso:
        tone = "danger"
        parts = [("discharge", f"Discharge advisory at {n_cso} {plural(n_cso, 'beach', 'beaches')}.")]
        if n_posted:
            parts.append(("posted", f"Posted at {n_posted} {plural(n_posted, 'beach', 'beaches')}."))   # parallel to the discharge phrase, so two counts never sit side by side (Chase, 2026-09-30)
        if n_safe:
            parts.append(("", f"{n_safe} {plural(n_safe, 'has', 'have')} no warning." if n_posted
                          else f"{n_safe} other {plural(n_safe, 'beach has', 'beaches have')} no warning."))
    elif n_graded == 0:
        tone, parts = "warn", [("warn", "Beach status is unavailable right now.")]
    elif n_posted:
        tone = "warn"
        parts = [("posted", f"Posted at {n_posted} {plural(n_posted, 'beach', 'beaches')}.")]
        if n_safe:
            parts.append(("", f"{n_safe} {plural(n_safe, 'other has', 'others have')} no warning."))
    else:
        tone, parts = "ok", [("", f"<good>No warnings posted</good> at {'the' if n_graded == 1 else 'any of the'} {n_graded} monitored {plural(n_graded, 'beach', 'beaches')}.")]
    headline = " ".join(t for _, t in parts).replace("<good>", "").replace("</good>", "")
    headline_html = " ".join(f'<em class="{cls}">{_esc(t)}</em>' if cls else _esc(t).replace("&lt;good&gt;", '<em class="good">').replace("&lt;/good&gt;", "</em>")
                             for cls, t in parts)
    # The subhead stays low: facts only, no advice (Chase, 2026-09-29).
    lead = []
    status_details = []
    if n_cso:
        status_details.append({"label": "Discharge advisory", "tone": "discharge", "text": describe(cso_by_zone)})
        lead.append("Discharge advisory: " + describe(cso_by_zone) + ".")
    if n_posted:   # the status word is SFPUC's; the reason, in their terms, follows — the feed does not say which applies
        status_details.append({"label": "Posted", "tone": "posted", "text": describe(posted_by_zone)})
        lead.append("Posted: " + describe(posted_by_zone) + ". SFPUC posts a beach when samples show bacteria above State standards, and sometimes as a precaution.")
    zr = risks.get("zones") or {}
    risk_lead = ""   # the forecast's sentence: inside the board's collapsed "Sewer-overflow forecast · Beta" line since 2026-11-08 (in the subhead 2026-11-06; behind the Risk view chip before that, Chase, 2026-10-18)
    if zr:
        worst = max(zr.values())
        where = "in every zone" if len(set(zr.values())) == 1 else f"at most ({ZONES[max(zr, key=zr.get)].label})"
        ahead = risks.get("ahead") or []
        rank = lambda w: LEVELS.index(level_of_percent(w))  # noqa: E731
        if ahead and rank(max([worst] + [p for _, p in ahead])) == 0:     # Low today and every day ahead
            trend = f", staying low through {ahead[-1][0]}"
        elif ahead and rank(max(p for _, p in ahead)) > rank(worst):     # rising = the level goes up (Chase, 2026-10-01), not a 10-point jump
            lbl, pk = max(ahead, key=lambda t: t[1]); trend = f", rising to {pk}% by {lbl}"
        else:
            trend = ""
        if risks.get("advisories"):
            highest = " and ".join(ZONES[z].label for z, risk in zr.items() if risk == worst)
            risk_lead = f"Today’s highest beach-risk score is {worst}% in {highest}{trend}."
        else:
            risk_lead = f"Modeled beach-risk score today: {worst}% {where}{trend}."
    # Collection summaries exclude gray sites; their individual sample dates remain available.
    facts = []
    ages = sorted({s["sampled_age_days"] for tile in tiles for s in tile["stations"]
                   if s["status"] != "unknown" and s["sampled_age_days"] is not None and s["sampled_age_days"] >= 0})
    newest_d = now.date() - timedelta(days=ages[0]) if ages else None
    unpublished = sum(s["pending"] is not None for tile in tiles for s in tile["stations"])
    if unpublished:
        facts.append({"label": "City samples", "text": f"{unpublished} new {plural(unpublished, 'sample', 'samples')} not published yet"})
    elif ages and n_graded:
        oldest_d = now.date() - timedelta(days=ages[-1])
        if len(ages) == 1:
            age_text = days_ago_text(newest_d, now.date())
            date_text = f"{newest_d:%b %-d}"
        else:
            if oldest_d.year != newest_d.year:
                date_text = f"{oldest_d:%b %-d, %Y}–{newest_d:%b %-d, %Y}"
            elif oldest_d.month != newest_d.month:
                date_text = f"{oldest_d:%b %-d}–{newest_d:%b %-d}"
            else:
                date_text = f"{oldest_d:%b %-d}–{newest_d:%-d}"
            age_text = f"{ages[0]}–{ages[-1]} days ago"
        facts.append({"label": "City samples", "text": f"Collected {age_text} ({date_text})"})
    newest_collection = ""
    bw = re.search(r"Surfrider (\d{1,2})/(\d{1,2})", samples_fact or "")   # the volunteers' newest sample, by age too
    if bw:
        d = date(now.year, int(bw.group(1)), int(bw.group(2)))
        if d > now.date():
            d = d.replace(year=now.year - 1)
        # Compare collection dates only when both displayed summaries have dates.
        if newest_d and not unpublished:
            newest_collection = "City samples" if newest_d > d else "Surfrider samples" if d > newest_d else "same"
        facts.append({"label": "Surfrider samples", "text": f"Collected {days_ago_text(d, now.date())} ({d:%b %-d})"})
    return {"tone": tone, "headline": headline, "headline_html": headline_html, "lead": " ".join(lead), "status_details": status_details, "risk_lead": risk_lead, "facts": facts, "newest_collection": newest_collection, "zones": tiles, "feed_ok": bool(stations),
            "tiles": sorted(tiles, key=lambda t: TILE_GRID.index(t["key"])),   # the same tiles, in the grid's map order
            "posted": posted, "discharging": discharging, "n_safe": n_safe, "n_graded": n_graded,
            "date": now.strftime("%a %b %-d"), "checked": now.strftime("%-I:%M %p")}


def _status_banner(summary: dict) -> tuple[str, str]:
    cso = summary.get("cso_active_count", 0)
    posted = summary.get("posted_count", 0)
    safe = summary.get("safe_count", 0)
    cso_locs = summary.get("cso_locations", [])
    if cso:
        sites = _esc(", ".join(cso_locs)) if cso_locs else f"{cso} site(s)"
        return ("danger", f'<svg class="ic"><use href="#i-octagon-alert"/></svg> Active combined-sewer-overflow discharge at: {sites}. Avoid water contact.')
    if posted:
        return ("warn", f'<svg class="ic"><use href="#i-triangle-alert"/></svg> {posted} site(s) posted for elevated bacteria. {safe} site(s) currently meeting standards.')
    if safe:
        return ("ok", f'<svg class="ic"><use href="#i-circle-check"/></svg> No active CSO discharge. {safe} site(s) meeting California water-quality standards.')
    return ("warn", "Status is loading or temporarily unavailable — open the alert page for details.")


def _rain_line(env_context) -> list[str]:
    """The board's rain chip (NWS), or nothing when the lookup fails."""
    lines = []
    if not env_context:
        return lines
    try:
        rain = env_context.weather.get_rain_advisory()
        if rain.is_active:
            lines.append(f'<svg class="ic"><use href="#i-cloud-rain"/></svg> Rain advisory active — CSO risk {rain.cso_risk.upper()} '
                         f"({rain.total_recent_inches:.2f}\" recent)")
        elif rain.upcoming_rain:
            lines.append('<svg class="ic"><use href="#i-cloud-sun-rain"/></svg> Rain in the forecast — watch for elevated CSO risk')
        else:
            lines.append('<svg class="ic"><use href="#i-circle-check"/></svg> No recent or forecast rain — conditions favorable')
    except Exception:
        pass
    return lines


def _tide_line(env_context) -> list[str]:
    """The board's tide chip (NOAA), or nothing when the lookup fails."""
    lines = []
    if not env_context:
        return lines
    try:
        tide = env_context.tides.get_tide_info()
        if tide:
            arrow = '<svg class="ic"><use href="#i-trending-up"/></svg> rising' if tide.current_trend == "rising" else '<svg class="ic"><use href="#i-trending-down"/></svg> falling'
            nxt = ""
            if tide.next_high:
                nxt = f" · next high {_esc(tide.next_high.time.strftime('%-I:%M %p'))}"
            lines.append(f'<svg class="ic"><use href="#i-waves"/></svg> Tide {arrow}{nxt}')
    except Exception:
        pass
    return lines


def _conditions_lines(env_context) -> list[str]:
    return _rain_line(env_context) + _tide_line(env_context)


def _stations(sfpuc_api) -> list:
    try:
        return list(sfpuc_api.fetch_stations()) if hasattr(sfpuc_api, "fetch_stations") else []
    except Exception:
        return []


# The live facts the board itself reads: each zone's forecast risk and the samples line. The hub cards' facts left Today
# with the cards (2026-11-04, Admin's UI overflow tab), so Today reads only these.
BOARD_FACTS = ("_forecast", "/samples")


def board_context(sfpuc_api=None, env_context=None, live_facts: bool = True, fact_keys: tuple | None = None) -> dict:
    """Everything the Today page needs: the board, the conditions chips, the live facts
    (``fact_keys`` of them, every one when None), a timestamp.

    The four slow lookups — SFPUC's beach feed, the live facts, NWS rain, NOAA tides — run at the
    same time, so the page waits for the slowest one instead of all four in a row (2026-10-01:
    ~2.5 s in a row, ~1 s together). Each job catches its own failures, so one slow or broken
    source still never blanks the page; the facts keep their own 2.5 s budget."""
    from concurrent.futures import ThreadPoolExecutor
    from shared import sfpuc_live
    lab_pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="board-labs")
    f_labs = lab_pool.submit(sfpuc_live.read_snapshot)
    with ThreadPoolExecutor(max_workers=4, thread_name_prefix="board") as pool:
        f_stations = pool.submit(feed.read) if sfpuc_api is None else pool.submit(_stations, sfpuc_api)
        sources = None if fact_keys is None else {k: _FACT_SOURCES[k] for k in fact_keys}
        f_facts = pool.submit(_live_facts, FACTS_BUDGET_SECONDS, sources) if live_facts else None
        f_rain = pool.submit(_rain_line, env_context)
        f_tide = pool.submit(_tide_line, env_context)
        result = f_stations.result()
        usable = sfpuc_api is None and result and now_utc() - result.checked_at < EXPIRE
        facts = f_facts.result() if f_facts else {}
        conditions = f_rain.result() + f_tide.result()   # rain first, then tide, as before
    try:
        lab_rows, _ = f_labs.result(timeout=FACTS_BUDGET_SECONDS)
        lab_dates = sfpuc_live.latest_dates(lab_rows)
    except Exception:
        lab_dates = {}
    finally:
        lab_pool.shutdown(wait=False, cancel_futures=True)
    # Gate at render time, after the other independent lookups have finished.
    snapshot = result if sfpuc_api is None else None
    age = now_utc() - snapshot.checked_at if snapshot else None
    if usable and age >= EXPIRE:
        # The last second of a valid check can elapse while loading facts.
        snapshot = feed.read()
        age = now_utc() - snapshot.checked_at if snapshot else None
    if sfpuc_api is None:
        stations = snapshot.stations if snapshot and timedelta(0) <= age < EXPIRE else []
    else:
        stations = result
    board = today_board(stations, facts.get("_forecast"), facts.get("/samples", ""), lab_dates=lab_dates)
    if sfpuc_api is None:
        if snapshot:
            checked = snapshot.checked_at.astimezone(PACIFIC)
            board["checked"] = checked.strftime("%-I:%M %p %Z" if checked.date() == now_pacific().date()
                                               else "%b %-d, %-I:%M %p %Z")
        else:
            board["checked"] = None
        board["refresh_in"] = max(0, (REFRESH - age).total_seconds()) if stations else RETRY.total_seconds()
        board["expires_in"] = (EXPIRE - age).total_seconds() if stations else None
        if not stations:
            for zone in board["zones"]:
                zone["status_text"] = "Unavailable"
                for station in zone["stations"]:
                    station["status_text"] = "status unavailable"
    # Older injected summary-only clients are never used by the Today feed.
    summary = {}
    if sfpuc_api is not None and not stations:
        try:
            summary = sfpuc_api.get_status_summary()
        except Exception:
            pass
    if summary:
        board["tone"], message = _status_banner(summary)
        board["headline"] = board["headline_html"] = message.split("</svg> ", 1)[-1]
    return {"board": board, "conditions": conditions, "facts": facts,
            "generated": now_pacific().strftime("%B %-d, %Y at %-I:%M %p %Z")}


def directory_context(env_context=None) -> dict:
    """Admin's UI overflow tab (2026-11-04): what came off Today for the beta, as Today drew it — the hub cards with
    their live facts (no row for Today itself), and the rain and tide pills. The facts and the two lookups run at once."""
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=3, thread_name_prefix="directory") as pool:
        f_facts = pool.submit(_live_facts)
        f_rain = pool.submit(_rain_line, env_context)
        f_tide = pool.submit(_tide_line, env_context)
        facts, conditions = f_facts.result(), f_rain.result() + f_tide.result()
    return {"hubs": hubs_with_facts(facts, skip=("/",)), "conditions": conditions,
            "generated": now_pacific().strftime("%B %-d, %Y at %-I:%M %p %Z")}


"""V3 Grouped alerts. The PostgreSQL dispatcher passes new and ongoing sites
to bwtf_render_grouped_alert. The bwtf_render_alert RPC preserves the legacy
signature for Python senders with only new transitions.

The admin simulator and RPC fallback use the local equivalent. Run
db/scripts/test_alerts_frequency.mjs for offline SQL/Python parity and
db/scripts/test_render_parity.py for the installed RPC.

Transitions shape (same as the pg dispatcher's): a list of
``{"station_id", "station_name", "to"}`` dicts ("to" is 'cso' or 'posted').
``zone`` is the subscriber's signup zone label ('East Beaches', ...) or None;
the pg dispatcher looks it up from subscribers.region_zone — the legacy
Python paths don't and pass None (the email just omits the zone line).
"""
from __future__ import annotations

import os
import re
from html import escape

from features.alerts import email_markup as mail
from shared import supabase as sb
from shared.clock import now_pacific
from shared.zones import ZONE_OF_STATION

# The migration whose bwtf_render_alert wrote the message; stored on every
# alert_deliveries row (015) so an old message is never mistaken for a
# re-render with a newer template. Bump with the SQL (015's renderer_ver and
# tests/test_alert_deliveries.py hold it to the latest renderer migration).
RENDERER_VERSION = "20261225025430"
SITE_URL = os.environ.get("SITE_URL", "https://bwtf-sf.vercel.app").rstrip("/")


def unsubscribe_url(token: str | None) -> str | None:
    """The per-subscriber one-click link (017). None when there is no token
    (phone-only rows, or a row read before 017 was applied). The renderer
    derives the "Change Your Zones" link (/manage?t=…) from it."""
    return f"{SITE_URL}/unsubscribe?t={token}" if token else None


STAMP_FORMAT = "%a %b %-d, %-I:%M %p %Z"   # "Tue Sep 30, 7:12 AM PDT" — the same shape the dispatcher's to_char produces


def alert_stamp() -> str:
    return now_pacific().strftime(STAMP_FORMAT)


def render_alert(transitions: list[dict], simulated: bool, zone: str | None = None,
                 unsubscribe_url: str | None = None, when: str | None = None) -> dict:
    """{"subject","sms_text","text_body","html_body"} for one recipient's events.
    ``unsubscribe_url`` (017) puts the one-click link in the footer; without it
    the footer keeps the older 'reply to unsubscribe' sentence."""
    when = when or alert_stamp()
    if sb.is_configured():
        try:
            out = sb.rpc("bwtf_render_alert",
                         {"p_transitions": transitions, "p_simulated": simulated,
                          "p_zone": zone, "p_unsubscribe_url": unsubscribe_url, "p_when": when})
            if isinstance(out, dict) and out.get("subject"):
                return out
        except Exception:
            pass  # fall through to the local port
    return _fallback(transitions, simulated, zone, unsubscribe_url, when)


# Discharges lead the email, retaining input order within each group. SMS keeps input order.
_GROUPS = (("cso", "Sewage Discharge", "#c3092c", "#d21132"),
           ("posted", "Posted", "#b85800", "#ff8100"))


def _spot(name: str) -> str:
    name = re.sub(r"[\r\n]+", " ", name)
    if name.startswith("Ocean Beach at "):
        return re.sub(r" (Street|Way|Boulevard)$", "", name.removeprefix("Ocean Beach at "))
    return name.removeprefix("Baker Beach at ")


def _cell(i, total, site, sid, href, name):
    right = i % 2 == 1
    return mail.CELL.format(
        classes=(" right" if right else "") + (" later" if i else ""),
        size='colspan="2"' if not right and i == total - 1 else 'width="50%"',
        line="border-top:1px solid #dbe3eb;" if i >= 2 else "",
        inset="padding-left:12px;border-left:1px solid #dbe3eb;" if right else "padding-left:4px;",
        site=site, sid=escape(sid), href=escape(href), name=escape(name))


def _fallback(transitions: list[dict], simulated: bool, zone: str | None = None,
              unsubscribe_url: str | None = None, when: str | None = None,
              still: list[dict] | None = None, all_zones: bool = False) -> dict:
    """Offline equivalent of bwtf_render_grouped_alert. Both lists are recipient-filtered."""
    still = still or []
    prefix = "TEST " if simulated else ""
    unsub = (unsubscribe_url or "").strip()
    manage = unsub.replace("/unsubscribe?t=", "/manage?t=")
    site = unsub.split("/unsubscribe?t=", 1)[0] or "https://bwtf-sf.vercel.app"
    stamp = (when or "").strip()
    zones = "All Zones" if all_zones else (zone or "").strip()
    n = len(transitions)
    ordered = sorted(transitions, key=lambda t: t["to"] != "cso")
    subject = prefix + "Beach Alert: " + ", ".join(_spot(t["station_name"]) for t in ordered[:5])
    if n > 5:
        subject += f" + {n - 5} more"

    sms = (prefix + "Beach alert: " + "; ".join(
        t["station_name"] + (" — sewage discharge" if t["to"] == "cso" else " — posted")
        for t in transitions) + f". Live status: {site}/today")[:320]
    if still:
        heading = "Still in effect" + (f" — {zone}" if zone and not all_zones else "")
        brief = "; ".join(t["station_name"] + (" (discharge)" if t["to"] == "cso" else " (posted)") for t in still)
        sms = sms.replace(". Live status:", f". {heading}: {brief}. Live status:")[:320]

    headline = f"{n} New Alert" + ("s" if n != 1 else "")
    spots, ongoing, lines, counts = [], [], [], []
    for active, items in ((False, transitions), (True, still)):
        if active:
            lines.append(f"\nLive Status: {site}/today")
            if items:
                lines.append("\nAlerts Still in Effect")
        for status, label, color, border in _GROUPS:
            group = [t for t in items if t["to"] == status]
            if not group:
                continue
            badge = mail.BADGE.format(color=color, label=label)
            cells = []
            for i, t in enumerate(group):
                sid, name = str(t["station_id"]), t["station_name"]
                href = site + "/today"
                if sid in ZONE_OF_STATION:
                    href += "?zone=" + ZONE_OF_STATION[sid]
                lines.append(f"- {name}: {label} {href}")
                if active:
                    cells.append(mail.LINK.format(href=escape(href), name=escape(name)))
                else:
                    cells.append(_cell(i, len(group), escape(site), sid, href, name))
            if active:
                ongoing.append(mail.STILL.format(badge=badge, links=", ".join(cells)))
            else:
                noun = "sewage discharge" if status == "cso" else "posting"
                counts.append(f"{len(group)} {noun}" + ("s" if len(group) != 1 else ""))
                rows = "".join("<tr>" + "".join(cells[i:i+2]) + "</tr>" for i in range(0, len(cells), 2))
                spots.append(mail.GROUP.format(border=border, badge=badge, rows=rows))

    preview = headline.lower() + " · " + " and ".join(counts) + "."
    if still:
        preview += f" {len(still)} still in effect."
    html = mail.HEAD.format(
        preview=preview, pad="&zwnj;&nbsp;" * 80, prefix=prefix, site=escape(site),
        stamp=escape(stamp) + " &nbsp;·&nbsp; " if stamp else "", headline=headline,
        count=mail.COUNT.format(ongoing=len(still)) if still else "")
    html += "".join(spots) + mail.LIVE.format(site=escape(site))
    if ongoing:
        html += mail.STILL_TITLE + "".join(ongoing)
    html += mail.FOOT.format(
        zones=f"<b>Your Alert Zones</b> · {escape(zones)} &nbsp; " if zones else "",
        controls=mail.CONTROLS.format(manage=escape(manage), unsub=escape(unsub)) if unsub else mail.REPLY)
    text = subject + ("\n" + stamp if stamp else "") + "\n\n" + preview + "\n" + "\n".join(lines)
    text += "\n\n" + mail.INFO + "\n" + (f"Your Alert Zones · {zones}\n" if zones else "")
    text += (f"Change Your Zones: {manage}\nUnsubscribe: {unsub}" if unsub
             else 'Reply to this email with "unsubscribe" to stop alerts.')
    return {"subject": subject, "sms_text": sms, "text_body": text, "html_body": html}

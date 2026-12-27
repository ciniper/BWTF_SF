"""Offline V3 Grouped email contract. SQL parity runs in test_alerts_frequency.mjs."""
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from features.alerts import render  # noqa: E402
import re  # noqa: E402

UNSUB = "https://bwtf-sf.vercel.app/unsubscribe?t=abc"
WHEN = "Tue Sep 30, 7:12 AM PDT"
POSTED = {"station_id": "4602", "station_name": "Ocean Beach at Sloat Boulevard", "to": "posted"}
CSO = {"station_id": "4619", "station_name": "Islais Creek", "to": "cso"}


def test_subject_leads_with_up_to_five_specific_new_spots():
    one = render._fallback([POSTED], False, "Ocean Beach", UNSUB)
    assert one["subject"] == "Beach Alert: Sloat"
    assert "1 New Alert<" in one["html_body"] and "1 posting." in one["html_body"]
    assert "Still in Effect" not in one["html_body"]
    mixed = render._fallback([POSTED, CSO], True, None, UNSUB)
    assert mixed["subject"] == "TEST Beach Alert: Islais Creek, Sloat"
    assert "TEST SF Beach Water Quality Alert" in mixed["html_body"]
    assert "1 sewage discharge and 1 posting." in mixed["html_body"]
    sites = [CSO, dict(CSO, station_id="4610", station_name="Baker Beach at Lobos Creek"),
             dict(POSTED, station_id="4605", station_name="Ocean Beach at Lincoln Way"),
             POSTED, dict(POSTED, station_id="4616", station_name="Windsurfer Circle")]
    expected = "Beach Alert: Islais Creek, Lobos Creek, Lincoln, Sloat, Windsurfer Circle"
    assert render._fallback(sites, False)["subject"] == expected
    sites.append(dict(POSTED, station_id="4620", station_name="Crane Cove Park"))
    assert render._fallback(sites, False)["subject"] == expected + " + 1 more"


def test_v3_grouped_links_layout_and_ongoing_context():
    other = dict(CSO, station_id="4613", station_name="Aquatic Park")
    msg = render._fallback([POSTED, CSO], False, None, UNSUB, WHEN, [other], True)
    html, text = msg["html_body"], msg["text_body"]
    assert "2 New Alerts" in html and "1 Still in Effect" in html
    assert html.index("Islais Creek") < html.index("Ocean Beach at Sloat Boulevard")
    assert html.index("Alerts Still in Effect") < html.index("Aquatic Park") < html.index("What the Alerts Mean")
    assert "Aquatic Park" not in msg["subject"] and "Aquatic Park: Sewage Discharge" in text
    assert html.count("/static/emailmaps/") == 2 and "/static/brand/bwtf_144x144.png" in html
    for zone in ("north", "east", "ocean"):
        assert html.count(f'/today?zone={zone}"') == 1
    assert html.count('colspan="2"') == 2
    assert 'class="desktop"' in html and 'class="mobile"' in html and html.count(">Live Status</a>") == 2
    assert "linear-gradient(#c3092c,#c3092c)" in html and "linear-gradient(#b85800,#b85800)" in html
    assert "All Zones" in html and "Follow official notices and posted signs." in text
    assert WHEN in html and text.splitlines()[1] == WHEN
    assert re.fullmatch(r"[A-Z][a-z]{2} [A-Z][a-z]{2} \d{1,2}, \d{1,2}:\d{2} [AP]M P[DS]T", render.alert_stamp())
    assert msg["sms_text"] == ("Beach alert: Ocean Beach at Sloat Boulevard — posted; Islais Creek — sewage discharge. "
                               "Still in effect: Aquatic Park (discharge). Live status: https://bwtf-sf.vercel.app/today")


def test_full_registry_fits_and_each_station_uses_its_today_zone():
    from shared.zones import ZONE_OF_STATION
    from shared.stations import STATIONS
    sites = [dict(station_id=s.sfpuc_id, station_name=s.sfpuc_name, to="posted") for s in STATIONS.values()]
    msg = render._fallback(sites, False)
    html = msg["html_body"]
    assert len(html.encode()) < 100_000 and len(msg["sms_text"]) <= 320
    assert msg["subject"].endswith(" + 15 more") and html.count('class="cell right later"') == 10
    assert 'colspan="2"' not in html and html.count(">Posted</span>") == 1
    for sid, zone in ZONE_OF_STATION.items():
        assert re.search(f'/today[?]zone={zone}"[^>]*><img src="[^"]*/emailmaps/{sid}.jpg"', html)
    odd = render._fallback(sites[:3], False)["html_body"]
    assert odd.count('colspan="2"') == 1 and odd.index('colspan="2"') > odd.index("4602.jpg")


def test_untrusted_station_names_and_zone_are_escaped():
    msg = render._fallback([dict(POSTED, station_name='A <b> & B\nX')], False, "Baker & China Beach")
    assert "A &lt;b&gt; &amp; B" in msg["html_body"] and "Baker &amp; China Beach" in msg["html_body"]
    assert "\n" not in msg["subject"]
    assert "Reply to this email with &quot;unsubscribe&quot;" in msg["html_body"]


if __name__ == "__main__":
    failures = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn(); print(f"PASS {name}")
            except Exception as exc:  # noqa: BLE001
                failures += 1; print(f"FAIL {name}: {type(exc).__name__}: {exc}")
    print("ALL PASS" if not failures else f"{failures} FAILED"); sys.exit(1 if failures else 0)

"""V3 Grouped email markup. Keep in sync with the SQL renderer (test_alerts_frequency.mjs)."""

COUNT = """ <span style="font:14px Arial;color:#48637b;white-space:nowrap;border-left:1px solid #b6cad8;padding-left:9px">{ongoing} Still in Effect</span>"""

HEAD = """<!doctype html><html lang="en"><head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<style>@media only screen and (max-width:599px){{.desktop{{display:none!important}}.mobile{{display:block!important}}.cell{{display:block!important;width:auto!important}}.right a{{border-left:0!important;padding-left:4px!important}}.later{{border-top:1px solid #dbe3eb!important}}.sheet{{padding:14px 10px!important}}.wrap{{padding:12px 8px!important}}}}</style></head><body style="margin:0">
<div style="background:#e6eff5;color:#203447;font-family:Arial,sans-serif;margin:0">
<div style="display:none;max-height:0;overflow:hidden;opacity:0">{preview} {pad}</div>
<div class="wrap" style="max-width:640px;margin:auto;padding:18px 12px">
<table role="presentation" cellpadding="0" cellspacing="0" width="100%">
<tr>
<td width="50" style="padding:0 0 14px">
<a href="{site}/" style="text-decoration:none;color:#203447;">
<img src="{site}/static/brand/bwtf_144x144.png" alt="BWTF" width="39" height="39" style="border:0;display:block"></a></td>
<td style="padding-bottom:14px;font:bold 16px/21px Arial">{prefix}SF Beach Water Quality Alert<br>
<span style="font:bold 11px/16px Arial;color:#48637b">Surfrider SF · Blue Water Task Force</span></td></tr></table>
<div class="sheet" style="background:#fff;border-radius:15px;padding:18px">
<div style="font:bold 12px/18px Arial;color:#48637b">{stamp}Source: SFPUC</div>
<table width="100%" role="presentation" cellspacing="0" cellpadding="0">
<tr>
<td>
<div style="margin:8px 0 10px;font:bold 22px/29px Arial">{headline}{count}</div></td>
<td class="desktop" width="128" align="right">
<a href="{site}/today" style="text-decoration:none;color:#203447;display:block;text-align:center;background-color:#006fab;color:#ffffff;border-radius:25px;margin:4px 0 10px;padding:10px 14px;font:bold 16px/20px Arial">Live Status</a></td></tr></table>"""

BADGE = """<span style="display:inline-block;vertical-align:middle;background:{color};background-image:linear-gradient({color},{color});border-radius:6px;overflow:hidden;isolation:isolate;padding:4px 8px;color:#ffffff;font:bold 12px/16px Arial,sans-serif"><span style="display:block;background:#000000;mix-blend-mode:screen"><span style="display:block;background:#000000;mix-blend-mode:difference;color:#ffffff">{label}</span></span></span>"""

GROUP = """<div style="border-radius:10px;padding:2px;margin:8px 0;background:{border};background-image:linear-gradient({border},{border})">
<div style="border-radius:8px;background:#fff;padding:8px">{badge}
<table width="100%" role="presentation" cellspacing="0" cellpadding="0">{rows}</table></div></div>"""

CELL = """<td class="cell{classes}" {size} style="{line}padding:9px 0"><a href="{href}" style="display:block;font-size:0;line-height:0;text-decoration:none;color:#203447;{inset}"><img src="{site}/static/emailmaps/{sid}.jpg" width="68" height="52" alt="" style="vertical-align:middle;border-radius:6px"><span style="display:inline-block;vertical-align:middle;padding-left:10px;width:63%;width:calc(100% - 85px);font:bold 15px/19px Arial,sans-serif">{name}</span></a></td>"""

LIVE = """<a class="mobile" href="{site}/today" style="text-decoration:none;color:#203447;display:none;text-align:center;background-color:#006fab;color:#ffffff;border-radius:25px;margin:14px 0 20px;padding:13px;font:bold 16px/20px Arial">Live Status</a>"""

STILL_TITLE = """<div style="font:bold 17px/24px Arial;margin-bottom:6px">Alerts Still in Effect</div>"""

STILL = """<div style="padding:10px 0;border-top:1px solid #dbe3eb;font:14px/22px Arial">{badge} &nbsp;{links}</div>"""

LINK = """<a href="{href}" style="text-decoration:none;color:#203447">{name}</a>"""

FOOT = """<div style="margin-top:16px;padding:14px;border-radius:10px;background:#edf3f7;font:14px/20px Arial;color:#31495f">
<strong style="font-size:15px">What the Alerts Mean</strong>
<div style="margin:8px 0"><b>Sewage Discharge</b> — Sewage mixed with stormwater was released.</div>
<div><b>Posted</b> — SFPUC issued a warning because of high bacteria levels or as a precaution.</div>
<div style="border-top:1px solid #cbd9e2;padding-top:9px;font:13px/19px Arial;margin-top:10px;color:#43586c">Bacteria levels may rise during and after rainfall, even without a discharge.</div></div></div>
<div style="padding:14px 6px;color:#43586c;font:13px/19px Arial">Surfrider SF shares water quality updates from SFPUC. Follow official notices and posted signs.
<div style="margin:9px 0">{zones}{controls}</div></div></div></div></body></html>"""

CONTROLS = """<span style="white-space:nowrap"><a href="{manage}" style="color:#026298;font-weight:bold">Change Your Zones</a> &nbsp; <a href="{unsub}" style="color:#026298;font-weight:bold">Unsubscribe</a></span>"""

REPLY = """Reply to this email with &quot;unsubscribe&quot; to stop them."""

INFO = """What the Alerts Mean
Sewage Discharge — Sewage mixed with stormwater was released.
Posted — SFPUC issued a warning because of high bacteria levels or as a precaution.
Bacteria levels may rise during and after rainfall, even without a discharge.

Surfrider SF shares water quality updates from SFPUC. Follow official notices and posted signs."""

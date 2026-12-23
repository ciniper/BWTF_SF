"""Record: a site inventory and photo report form.

Drive/Sheets writes live in record_routes and record_store. Existing pins retain
their source, while new pins are volunteer suggestions for review.
"""
from flask import render_template
from features.learn.collect import SITES, pin_to_decimal
from shared.stations import STATIONS
from shared.outfalls import OUTFALLS
from shared.clock import now_pacific
from shared.zones import ZONES, ZONE_OF_STATION, ZONE_GRID_ORDER
from shared.basemap import basemap


def record_sites():
    collect = {s['station']: s for s in SITES}
    sites = []
    for station in STATIONS.values():
        volunteer = collect.get(station.sfpuc_id)
        lat, lon = pin_to_decimal(volunteer['pin']) if volunteer else (station.lat, station.lon)
        sites.append({
            'id': 'sample-' + station.sfpuc_id,
            'name': volunteer['name'] if volunteer else station.name,
            'kind': 'sample', 'lat': lat, 'lon': lon, 'zone': ZONE_OF_STATION[station.sfpuc_id],
            'source': 'Collect sampling pin' if volunteer else 'SFPUC monitoring station',
            'reference': station.sfpuc_id,
        })
    for outfall in OUTFALLS.values():
        sites.append({
            'id': outfall.id, 'name': outfall.name + ' · ' + outfall.id,
            'kind': 'outfall', 'lat': outfall.lat, 'lon': outfall.lon,
            'zone': min(((st.lat-outfall.lat)**2+(st.lon-outfall.lon)**2, z.key) for z in ZONES.values() for st in z.stations)[1],
            'source': 'Existing outfall registry; field verification needed',
            'reference': outfall.id, 'note': outfall.note,
        })
    return sorted(sites, key=lambda s: (s['kind'] != 'sample', s['name']))


def handle_page(query, body):
    key = (query.get('collect') or [''])[0]
    site = next((s for s in SITES if s['key'] == key), None)
    collect = None
    if site:
        collect = {'id': 'sample-' + site['station'],
                   'type': 'access' if query.get('type') == ['access'] else 'site'}
    html = render_template('learn/record.html', sites=record_sites(), collect=collect,
                           record_zones=[ZONES[key] for key in ZONE_GRID_ORDER], today=now_pacific().date().isoformat(), record_basemap=basemap('esri_imagery'))
    return 200, 'text/html; charset=utf-8', html.encode()


def handle_privacy(query, body):
    html = render_template('learn/record_privacy.html')
    return 200, 'text/html; charset=utf-8', html.encode()


GET_ROUTES = {'/learn/record': handle_page, '/learn/record/privacy': handle_privacy}

"""Render a bilingual aircraft alert card from observed ADS-B fields."""
from __future__ import annotations
from datetime import datetime
from math import asinh, cos, floor, pi, radians, sin, tan
from pathlib import Path
import time
import unicodedata
import requests
from PIL import Image, ImageDraw, ImageFont, ImageOps

TILE = 256
WIDTH, MAP_HEIGHT, HEIGHT = 1200, 690, 1570
ZOOM = 8
USER_AGENT = 'SquawkAlerts/1.0 (+https://github.com/micheleberardi/ads-exchange-squawk)'


def world_xy(lat: float, lon: float, zoom: int = ZOOM) -> tuple[float, float]:
    lat = max(-85.0511, min(85.0511, lat))
    scale = TILE * 2**zoom
    return (lon + 180) / 360 * scale, (1 - asinh(tan(radians(lat))) / pi) / 2 * scale


def render_map(aircraft: dict, code: str, now: datetime, output: Path,
               cache: Path, session: requests.Session | None = None,
               trace: list[tuple[float, float]] | None = None) -> Path:
    lat, lon = aircraft.get('lat'), aircraft.get('lon')
    if not isinstance(lat, (int, float)) or not isinstance(lon, (int, float)):
        raise ValueError('No aircraft position available for map')
    if not -90 <= lat <= 90 or not -180 <= lon <= 180:
        raise ValueError('Invalid aircraft position')
    route = aircraft.get('_route') or {}
    origin, destination = route.get('origin') or {}, route.get('destination') or {}
    airports = []
    for airport in (origin, destination):
        airport_lat, airport_lon = airport.get('latitude'), airport.get('longitude')
        if isinstance(airport_lat, (int, float)) and isinstance(airport_lon, (int, float)):
            airports.append((airport_lat, airport_lon, airport))
    zoom = ZOOM
    if len(airports) == 2:
        for candidate_zoom in range(ZOOM, 1, -1):
            points = [world_xy(y, x, candidate_zoom) for y, x, _ in airports] + [world_xy(lat, lon, candidate_zoom)]
            if max(p[0] for p in points) - min(p[0] for p in points) < 950 and max(p[1] for p in points) - min(p[1] for p in points) < 430:
                zoom = candidate_zoom
                break
    cx, cy = world_xy(lat, lon, zoom)
    if len(airports) == 2:
        points = [world_xy(y, x, zoom) for y, x, _ in airports] + [(cx, cy)]
        cx = (min(p[0] for p in points) + max(p[0] for p in points)) / 2
        cy = (min(p[1] for p in points) + max(p[1] for p in points)) / 2
    left, top = cx - WIDTH / 2, cy - MAP_HEIGHT / 2
    result = Image.new('RGB', (WIDTH, HEIGHT), '#101d2e')
    session = session or requests.Session()
    cache.mkdir(parents=True, exist_ok=True)
    for tx in range(floor(left / TILE), floor((left + WIDTH - 1) / TILE) + 1):
        for ty in range(floor(top / TILE), floor((top + MAP_HEIGHT - 1) / TILE) + 1):
            if not 0 <= ty < 2**zoom:
                continue
            wrapped_tx = tx % 2**zoom
            tile = cache / f'{zoom}-{wrapped_tx}-{ty}.png'
            if not tile.exists() or time.time() - tile.stat().st_mtime > 7 * 86400:
                response = session.get(f'https://tile.openstreetmap.org/{zoom}/{wrapped_tx}/{ty}.png',
                                       headers={'User-Agent': USER_AGENT}, timeout=20)
                response.raise_for_status()
                tile.write_bytes(response.content)
            with Image.open(tile) as src:
                result.paste(src.convert('RGB'), (round(tx * TILE - left), round(ty * TILE - top)))
    draw = ImageDraw.Draw(result)
    if len(airports) == 2:
        airport_pixels = []
        for airport_lat, airport_lon, airport in airports:
            ax, ay = world_xy(airport_lat, airport_lon, zoom)
            airport_pixels.append((round(ax - left), round(ay - top), airport))
        draw.line([(p[0], p[1]) for p in airport_pixels], fill='#ef4444', width=7)
        for ax, ay, airport in airport_pixels:
            draw.ellipse((ax-13, ay-13, ax+13, ay+13), fill='#0f172a', outline='white', width=3)
            draw.text((ax+18, ay-12), str(airport.get('iata_code') or airport.get('icao_code') or '')[:5],
                      fill='#0f172a', stroke_width=3, stroke_fill='white', font=ImageFont.load_default(size=24))
    if trace and len(trace) > 1:
        path = []
        for point_lat, point_lon in trace:
            tx, ty = world_xy(point_lat, point_lon, zoom)
            path.append((round(tx - left), round(ty - top)))
        draw.line(path, fill='#6d32b8', width=7, joint='curve')
        for point in path[:-1]:
            draw.ellipse((point[0]-4, point[1]-4, point[0]+4, point[1]+4), fill='#6d32b8', outline='white')
    px_world, py_world = world_xy(lat, lon, zoom)
    px, py = round(px_world - left), round(py_world - top)
    # Draw the aircraft directly, so the marker does not depend on emoji fonts.
    # ADS-B track is clockwise from north; absent track leaves the icon facing up.
    angle = radians(float(aircraft.get('track') or 0))
    def rotate(shape):
        return [(round(px + x * cos(angle) - y * sin(angle)),
                 round(py + x * sin(angle) + y * cos(angle))) for x, y in shape]
    fuselage = [(0, -24), (5, -9), (5, 18), (0, 25), (-5, 18), (-5, -9)]
    wings = [(-5, -2), (-23, 9), (-23, 14), (-5, 8), (5, 8),
             (23, 14), (23, 9), (5, -2)]
    tail = [(-5, 15), (-13, 22), (-13, 26), (0, 22),
            (13, 26), (13, 22), (5, 15)]
    for part in (wings, tail, fuselage):
        draw.polygon(rotate(part), fill='#ffd84d', outline='#142536', width=1)
    draw.rectangle((0, 0, WIDTH, 120), fill='#101d2e')
    flight = str(aircraft.get('flight') or aircraft.get('r') or aircraft.get('hex') or '').strip()
    titles = {'7500': ('UNLAWFUL INTERFERENCE SIGNAL', 'SEGNALE DI INTERFERENZA ILLECITA'),
              '7600': ('RADIO COMMUNICATION FAILURE', 'GUASTO ALLE COMUNICAZIONI RADIO'),
              '7700': ('GENERAL EMERGENCY SIGNAL', 'SEGNALE DI EMERGENZA GENERALE')}
    title_en, title_it = titles.get(code, ('ADS-B ALERT', 'AVVISO ADS-B'))
    heading = f'SQUAWK RADAR  /  {flight.upper()}'
    if aircraft.get('_archive_test'):
        heading += '  /  ARCHIVE TEST'
    elif aircraft.get('_demo'):
        heading += '  /  DEMO'
    draw.text((34, 22), heading, fill='white', font=ImageFont.load_default(size=38))
    draw.text((36, 77), f'OBSERVED {now:%d %b %Y  %H:%M} UTC  |  SQUAWK {code}',
              fill='#a9c1d5', font=ImageFont.load_default(size=22))
    from geo_place import ascii_place
    place_label = ascii_place(aircraft.get('_place'), 'en')
    if place_label:
        place_label = f'NEAR {place_label.upper()}'
        if len(place_label) > 58:
            place_label = place_label[:55] + '...'
        draw.rounded_rectangle((25, 580, 760, 671), radius=16, fill='#101d2e')
        draw.text((45, 594), place_label, fill='white', font=ImageFont.load_default(size=23))
        draw.text((45, 632), f'OBSERVED POSITION  {lat:.3f}, {lon:.3f}  (approx. area)',
                  fill='#a9c1d5', font=ImageFont.load_default(size=19))
    else:
        draw.rounded_rectangle((25, 615, 570, 671), radius=16, fill='#101d2e')
        draw.text((45, 630), f'OBSERVED POSITION  {lat:.3f}, {lon:.3f}', fill='white',
                  font=ImageFont.load_default(size=21))
    draw.rectangle((0, MAP_HEIGHT, WIDTH, HEIGHT), fill='#101d2e')
    draw.text((35, 715), title_en, fill='#fb7185', font=ImageFont.load_default(size=34))
    draw.text((35, 760), title_it, fill='#fb7185', font=ImageFont.load_default(size=27))
    airline = route.get('airline') or aircraft.get('_airline')
    def airport_label(airport):
        return airport.get('iata_code') or airport.get('icao_code') or airport.get('name') or 'UNKNOWN'
    draw.rounded_rectangle((35, 810, 1165, 951), radius=18, fill='#1b3047')
    if origin and destination:
        draw.text((55, 825), 'ORIGIN / PARTENZA', fill='#9bb9d0', font=ImageFont.load_default(size=17))
        draw.text((55, 851), airport_label(origin)[:18], fill='white', font=ImageFont.load_default(size=31))
        draw.text((685, 825), 'DESTINATION / DESTINAZIONE', fill='#9bb9d0', font=ImageFont.load_default(size=17))
        draw.text((685, 851), airport_label(destination)[:18], fill='white', font=ImageFont.load_default(size=31))
        draw.line((345, 867, 650, 867), fill='#fb7185', width=5)
        draw.polygon([(650, 867), (629, 856), (629, 878)], fill='#fb7185')
        route_note = 'Scheduled route / Rotta programmata; current destination unconfirmed'
    else:
        draw.text((55, 842), 'Route unavailable / Rotta non disponibile', fill='white',
                  font=ImageFont.load_default(size=29))
        route_note = 'ADS-B position and heading do not prove departure or destination'
    draw.text((55, 895), f'Airline / Compagnia: {airline}' if airline else 'Airline / Compagnia: not verified',
              fill='white', font=ImageFont.load_default(size=18))
    draw.text((55, 923), route_note, fill='#9bb9d0', font=ImageFont.load_default(size=16))
    photo = aircraft.get('_photo') or {}
    photo_path = photo.get('path')
    if photo_path and Path(photo_path).is_file():
        with Image.open(photo_path) as source:
            result.paste(ImageOps.fit(source.convert('RGB'), (415, 265)), (35, 960))
        draw.text((468, 972), 'MODEL PHOTO / FOTO DEL MODELLO', fill='#9bb9d0',
                  font=ImageFont.load_default(size=18))
        draw.text((468, 1009), str(aircraft.get('_model_name') or aircraft.get('t') or 'Aircraft')[:35],
                  fill='white', font=ImageFont.load_default(size=29))
        draw.text((468, 1055), 'Representative image; not necessarily this aircraft',
                  fill='#d6e4ed', font=ImageFont.load_default(size=18))
        draw.text((468, 1085), 'Foto illustrativa del modello, non dell\'aereo specifico',
                  fill='#d6e4ed', font=ImageFont.load_default(size=18))
        artist = unicodedata.normalize('NFKD', str(photo.get('artist') or 'Wikimedia Commons'))
        artist = artist.encode('ascii', 'ignore').decode('ascii')
        draw.text((468, 1143), f"Photo: {artist} / {photo.get('license', '')}"[:65],
                  fill='#9bb9d0', font=ImageFont.load_default(size=17))
    else:
        draw.rounded_rectangle((35, 960, 1165, 1225), radius=18, fill='#1b3047')
        draw.text((66, 1060), 'Model photo unavailable / Foto del modello non disponibile',
                  fill='#d6e4ed', font=ImageFont.load_default(size=24))
    def shown(value, suffix=''):
        return f'{value}{suffix}' if value is not None and str(value).strip() else 'Not reported / non disponibile'
    altitude = aircraft.get('alt_baro')
    if isinstance(altitude, (int, float)):
        altitude = f'{altitude} ft'
    values = [
        ('FLIGHT / VOLO', shown(aircraft.get('flight'))),
        ('REGISTRATION / MATRICOLA', shown(aircraft.get('r'))),
        ('AIRCRAFT TYPE / TIPO', shown(aircraft.get('t'))),
        ('ALTITUDE / QUOTA', shown(altitude)),
        ('GROUND SPEED / VELOCITA', shown(aircraft.get('gs'), ' kt')),
        ('TRACK / DIREZIONE', shown(aircraft.get('track'), '°')),
        ('ICAO HEX', shown(aircraft.get('hex')).upper()),
        ('TRANSPONDER / CODICE', code),
    ]
    for index, (label, value) in enumerate(values):
        col, row = index % 2, index // 2
        x, y = 35 + col * 580, 1245 + row * 68
        draw.rounded_rectangle((x, y, x + 550, y + 60), radius=12, fill='#1b3047')
        draw.text((x + 18, y + 7), label, fill='#9bb9d0', font=ImageFont.load_default(size=15))
        draw.text((x + 18, y + 29), str(value)[:34], fill='white', font=ImageFont.load_default(size=23))
    draw.text((35, 1525), 'ADS-B signal does not confirm an incident / Il segnale ADS-B non conferma un incidente',
              fill='#d6e4ed', font=ImageFont.load_default(size=17))
    source = str(aircraft.get('_data_source') or 'adsb.lol')
    draw.text((35, 1550), f'Data: {source}   |   Map: © OpenStreetMap contributors',
              fill='#9bb9d0', font=ImageFont.load_default(size=15))
    output.parent.mkdir(parents=True, exist_ok=True)
    result.save(output, optimize=True)
    return output

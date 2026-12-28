"""Render the Squawk Radar alert card (1080x1350, 4:5) from observed ADS-B fields.

The 4:5 size is accepted as-is by both Instagram and Facebook. All text is English.
"""
from __future__ import annotations
from datetime import datetime
from math import asinh, cos, floor, pi, radians, sin, tan
from pathlib import Path
import time
import unicodedata
import requests
from PIL import Image, ImageDraw, ImageFont, ImageOps

TILE = 256
WIDTH, HEIGHT = 1080, 1350
MAP_TOP, MAP_HEIGHT = 200, 560
ZOOM = 8
USER_AGENT = 'SquawkAlerts/1.0 (+https://github.com/micheleberardi/ads-exchange-squawk)'

FONT_DIR = Path(__file__).resolve().parent / 'fonts'
NAVY, PANEL, RADAR = '#07111F', '#0F2033', '#3DF5A0'
MUTED, TEXT = '#8FA6BC', '#FFFFFF'
CODE_STYLE = {
    '7700': ('GENERAL EMERGENCY', '#FF4D4D'),
    '7600': ('RADIO COMMUNICATION FAILURE', '#FFC233'),
    '7500': ('UNLAWFUL INTERFERENCE SIGNAL', '#FF7A1A'),
}
DISCLAIMER = 'Transponder signal only. It does not confirm an incident.'
DISCLAIMER_TOP = HEIGHT - 52


def font(name: str, size: int) -> ImageFont.FreeTypeFont:
    path = FONT_DIR / name
    try:
        return ImageFont.truetype(str(path), size)
    except OSError:
        return ImageFont.load_default(size=size)


def bold(size): return font('SpaceGrotesk-Bold.ttf', size)
def medium(size): return font('SpaceGrotesk-Medium.ttf', size)
def mono(size): return font('JetBrainsMono-Bold.ttf', size)


def ascii_text(value: object) -> str:
    # The bundled fonts cover basic Latin plus a few symbols; strip accents and drop
    # anything else so place names never show empty boxes.
    keep = set('·°…©')
    text = unicodedata.normalize('NFKD', str(value))
    return ''.join(c for c in text if not unicodedata.combining(c) and (ord(c) < 128 or c in keep))


def fit(draw: ImageDraw.ImageDraw, text: str, maker, size: int, max_width: int, min_size: int = 14):
    """Largest font from `maker` (down to min_size) that fits; truncates as a last resort."""
    while size > min_size and draw.textlength(text, font=maker(size)) > max_width:
        size -= 2
    f = maker(size)
    while text and draw.textlength(text, font=f) > max_width:
        text = text[:-2] + '…' if len(text) > 2 else ''
    return text, f


def world_xy(lat: float, lon: float, zoom: int = ZOOM) -> tuple[float, float]:
    lat = max(-85.0511, min(85.0511, lat))
    scale = TILE * 2**zoom
    return (lon + 180) / 360 * scale, (1 - asinh(tan(radians(lat))) / pi) / 2 * scale


def street_map(left: float, top: float, zoom: int, width: int, height: int,
               session: requests.Session, cache: Path) -> Image.Image:
    """OpenStreetMap tiles for a pixel area at `zoom`, cached for a week."""
    layer = Image.new('RGB', (width, height), PANEL)
    cache.mkdir(parents=True, exist_ok=True)
    for tx in range(floor(left / TILE), floor((left + width - 1) / TILE) + 1):
        for ty in range(floor(top / TILE), floor((top + height - 1) / TILE) + 1):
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
                layer.paste(src.convert('RGB'), (round(tx * TILE - left), round(ty * TILE - top)))
    return layer


def _map_layer(lat, lon, airports, trace, track, color, session, cache, map_height) -> Image.Image:
    MAP_HEIGHT = map_height
    # Zoom out until the airports and the flight path (if any) fit around the aircraft.
    fit_points = [(y, x) for y, x, _ in airports] if len(airports) == 2 else []
    fit_points += list(trace or [])
    zoom = ZOOM
    cx, cy = world_xy(lat, lon, zoom)
    if fit_points:
        for candidate_zoom in range(ZOOM, 1, -1):
            pts = [world_xy(y, x, candidate_zoom) for y, x in fit_points] + [world_xy(lat, lon, candidate_zoom)]
            if max(p[0] for p in pts) - min(p[0] for p in pts) < WIDTH - 160 and \
               max(p[1] for p in pts) - min(p[1] for p in pts) < MAP_HEIGHT - 200:
                zoom = candidate_zoom
                break
        else:
            zoom = 2
        pts = [world_xy(y, x, zoom) for y, x in fit_points] + [world_xy(lat, lon, zoom)]
        cx = (min(p[0] for p in pts) + max(p[0] for p in pts)) / 2
        cy = (min(p[1] for p in pts) + max(p[1] for p in pts)) / 2 + 30  # room for the place label
    left, top = cx - WIDTH / 2, cy - MAP_HEIGHT / 2
    layer = street_map(left, top, zoom, WIDTH, MAP_HEIGHT, session, cache)
    # Slightly darken the street map so the overlays read clearly.
    layer = Image.blend(layer, Image.new('RGB', layer.size, NAVY), 0.18)
    draw = ImageDraw.Draw(layer)
    if len(airports) == 2:
        pix = []
        for a_lat, a_lon, airport in airports:
            ax, ay = world_xy(a_lat, a_lon, zoom)
            pix.append((round(ax - left), round(ay - top), airport))
        draw.line([(p[0], p[1]) for p in pix], fill=NAVY, width=6)
        for ax, ay, airport in pix:
            draw.ellipse((ax-11, ay-11, ax+11, ay+11), fill=NAVY, outline=TEXT, width=3)
            label = ascii_text(airport.get('iata_code') or airport.get('icao_code') or '')[:5]
            draw.text((ax+16, ay-14), label, fill=NAVY, font=mono(24), stroke_width=3, stroke_fill=TEXT)
    if trace and len(trace) > 1:
        path = [(round(world_xy(y, x, zoom)[0] - left), round(world_xy(y, x, zoom)[1] - top)) for y, x in trace]
        draw.line(path, fill=NAVY, width=9, joint='curve')
        draw.line(path, fill=RADAR, width=5, joint='curve')
    px_w, py_w = world_xy(lat, lon, zoom)
    px, py = round(px_w - left), round(py_w - top)
    for r, w in ((70, 3), (46, 4)):
        draw.ellipse((px-r, py-r, px+r, py+r), outline=color, width=w)
    angle = radians(float(track or 0))
    def rotate(shape):
        return [(round(px + x * cos(angle) - y * sin(angle)),
                 round(py + x * sin(angle) + y * cos(angle))) for x, y in shape]
    fuselage = [(0, -24), (5, -9), (5, 18), (0, 25), (-5, 18), (-5, -9)]
    wings = [(-5, -2), (-23, 9), (-23, 14), (-5, 8), (5, 8), (23, 14), (23, 9), (5, -2)]
    tail = [(-5, 15), (-13, 22), (-13, 26), (0, 22), (13, 26), (13, 22), (5, 15)]
    for part in (wings, tail, fuselage):
        draw.polygon(rotate(part), fill=color, outline=NAVY, width=2)
    return layer


def card_stats(aircraft: dict) -> list[tuple[str, object]]:
    altitude = aircraft.get('alt_baro')
    altitude = f'{altitude:,} ft' if isinstance(altitude, (int, float)) else (altitude or None)
    gs, track = aircraft.get('gs'), aircraft.get('track')
    stats = [
        ('REGISTRATION', aircraft.get('r')),
        ('AIRCRAFT', aircraft.get('_model_name') or aircraft.get('t')),
        ('ALTITUDE', altitude),
        ('GROUND SPEED', f'{gs:.0f} kt' if isinstance(gs, (int, float)) else gs),
        ('TRACK', f'{track:.0f}°' if isinstance(track, (int, float)) else track),
        ('ICAO HEX', str(aircraft.get('hex') or '').upper() or None),
    ]
    if aircraft.get('_duration_min'):
        stats.append(('CODE HELD', f"{aircraft['_duration_min']} min"))
    return stats


def render_map(aircraft: dict, code: str, now: datetime, output: Path,
               cache: Path, session: requests.Session | None = None,
               trace: list[tuple[float, float]] | None = None) -> Path:
    lat, lon = aircraft.get('lat'), aircraft.get('lon')
    if not isinstance(lat, (int, float)) or not isinstance(lon, (int, float)):
        raise ValueError('No aircraft position available for map')
    if not -90 <= lat <= 90 or not -180 <= lon <= 180:
        raise ValueError('Invalid aircraft position')
    title, color = CODE_STYLE.get(code, ('ADS-B ALERT', RADAR))
    route = aircraft.get('_route') or {}
    origin, destination = route.get('origin') or {}, route.get('destination') or {}
    airports = []
    for airport in (origin, destination):
        a_lat, a_lon = airport.get('latitude'), airport.get('longitude')
        if isinstance(a_lat, (int, float)) and isinstance(a_lon, (int, float)):
            airports.append((a_lat, a_lon, airport))

    photo = aircraft.get('_photo') or {}
    photo_path = photo.get('path')
    has_photo = bool(photo_path and Path(photo_path).is_file())
    airline = route.get('airline') or aircraft.get('_airline')
    stats = card_stats(aircraft)
    cols = 2 if has_photo else 3
    rows = -(-len(stats) // cols) + (1 if (origin and destination) or airline else 0)
    # Without a photo the details need less room, so the map grows to fill it.
    MAP_HEIGHT = 640 if has_photo else (780 if rows < 4 else 740)
    card = Image.new('RGB', (WIDTH, HEIGHT), NAVY)
    card.paste(_map_layer(lat, lon, airports, trace, aircraft.get('track'), color,
                          session or requests.Session(), cache, MAP_HEIGHT), (0, MAP_TOP))
    draw = ImageDraw.Draw(card)

    # Header
    draw.ellipse((48, 44, 68, 64), outline=RADAR, width=3)
    draw.ellipse((54, 50, 62, 58), fill=RADAR)
    draw.text((80, 38), 'SQUAWK RADAR', fill=RADAR, font=mono(24))
    pill = f'SQUAWK {code}'
    pill_w = draw.textlength(pill, font=mono(28)) + 40
    draw.rounded_rectangle((WIDTH - 48 - pill_w, 30, WIDTH - 48, 76), radius=23, fill=color)
    draw.text((WIDTH - 48 - pill_w + 20, 36), pill, fill=NAVY, font=mono(28))
    text, f = fit(draw, title, bold, 56, WIDTH - 96, 34)
    draw.text((48, 86), text, fill=color, font=f)
    flight = ascii_text(str(aircraft.get('flight') or aircraft.get('r') or aircraft.get('hex') or '').strip().upper())
    sub = '  ·  '.join(p for p in (flight, ascii_text(aircraft.get('t') or ''), f'{now:%d %b %Y  %H:%M} UTC') if p)
    if aircraft.get('_archive_test'):
        sub += '  ·  ARCHIVE TEST'
    elif aircraft.get('_demo'):
        sub += '  ·  DEMO'
    text, f = fit(draw, sub, medium, 28, WIDTH - 96, 18)
    draw.text((48, 152), text, fill=MUTED, font=f)

    # Place label over the map
    place = aircraft.get('_place') or {}
    place_line = f"NEAR {ascii_text(place['en']).upper()}" if place.get('en') else 'OBSERVED POSITION'
    coords = f'{lat:.3f}, {lon:.3f}' + ('  ·  approx. area below aircraft' if place.get('en') else '')
    box_top = MAP_TOP + MAP_HEIGHT - 112
    place_text, place_font = fit(draw, place_line, bold, 30, WIDTH - 140, 18)
    box_w = max(draw.textlength(place_text, font=place_font), draw.textlength(coords, font=medium(20))) + 48
    draw.rounded_rectangle((24, box_top, 24 + box_w, box_top + 88), radius=16, fill=NAVY)
    draw.text((48, box_top + 12), place_text, fill=TEXT, font=place_font)
    draw.text((48, box_top + 54), coords, fill=MUTED, font=medium(20))
    draw.rectangle((0, MAP_TOP + MAP_HEIGHT, WIDTH, MAP_TOP + MAP_HEIGHT + 4), fill=color)

    # Details
    top = MAP_TOP + MAP_HEIGHT + 34
    # Share the space above the disclaimer between the rows, so none falls off the card.
    row_h = min(110 if has_photo else 100, (DISCLAIMER_TOP - 10 - top) // rows)
    if has_photo:
        with Image.open(photo_path) as source:
            pic = ImageOps.fit(source.convert('RGB'), (420, 300))
        mask = Image.new('L', pic.size, 0)
        ImageDraw.Draw(mask).rounded_rectangle((0, 0, *pic.size), radius=18, fill=255)
        card.paste(pic, (48, top), mask)
        licence = str(photo.get('license', ''))
        credit = ascii_text(f"Model photo: {photo.get('artist') or 'Wikimedia Commons'} / {licence}")
        text, f = fit(draw, credit, medium, 17, 420, 12)
        draw.text((48, top + 312), text, fill=MUTED, font=f)
        note = 'Same model, not this aircraft' + ('  ·  card under the same licence' if 'SA' in licence else '')
        text, f = fit(draw, note, medium, 15, 420, 11)
        draw.text((48, top + 336), text, fill=MUTED, font=f)
        x0, col_w = 500, 266
    else:
        x0, col_w = 48, 328
    for i, (label, value) in enumerate(stats):
        col, row = i % cols, i // cols
        x, y = x0 + col * col_w, top + row * row_h
        draw.text((x, y), label, fill=MUTED, font=mono(17))
        shown = ascii_text(value) if value not in (None, '') else 'n/a'
        text, f = fit(draw, shown, bold, 34, col_w - 20, 20)
        draw.text((x, y + 26), text, fill=TEXT if shown != 'n/a' else MUTED, font=f)

    lower = top + -(-len(stats) // cols) * row_h
    if origin and destination:
        def label(a): return ascii_text(a.get('iata_code') or a.get('icao_code') or a.get('name') or '?')
        line = f'{label(origin)} to {label(destination)}' + (f'  ·  {ascii_text(airline)}' if airline else '')
        draw.text((x0, lower), 'SCHEDULED ROUTE (UNCONFIRMED)', fill=MUTED, font=mono(17))
        text, f = fit(draw, line, bold, 30, WIDTH - 48 - x0, 18)
        draw.text((x0, lower + 26), text, fill=TEXT, font=f)
    elif airline:
        draw.text((x0, lower), 'OPERATOR', fill=MUTED, font=mono(17))
        text, f = fit(draw, ascii_text(airline), bold, 30, WIDTH - 48 - x0, 18)
        draw.text((x0, lower + 26), text, fill=TEXT, font=f)

    text, f = fit(draw, DISCLAIMER, medium, 24, WIDTH - 96, 18)
    draw.text((48, DISCLAIMER_TOP), text, fill=TEXT, font=f)

    # Data credits, required by the OpenStreetMap and adsb.lol (ODbL) licences: kept small,
    # in the map's bottom-right corner like any web map.
    source = ascii_text(aircraft.get('_data_source') or 'adsb.lol')
    credit = f'© OpenStreetMap contributors  ·  Data: {source}'
    credit_font = medium(15)
    credit_w = draw.textlength(credit, font=credit_font)
    cx0, cy0 = WIDTH - 16 - credit_w - 16, MAP_TOP + MAP_HEIGHT - 34
    draw.rounded_rectangle((cx0, cy0, WIDTH - 16, cy0 + 24), radius=8, fill=NAVY)
    draw.text((cx0 + 8, cy0 + 3), credit, fill=MUTED, font=credit_font)

    output.parent.mkdir(parents=True, exist_ok=True)
    card.save(output)
    return output

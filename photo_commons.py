"""Find a reusable representative model photo on Wikimedia Commons.

Licences that allow reuse with attribution are accepted, share-alike (CC BY-SA)
included: most aircraft photos on Commons use it. A card that contains a CC BY-SA
photo is shared under the same licence, which the credit line on the card states.
Found photos are cached per type code for a week; a miss is retried after a day.

Check a model by hand:  python photo_commons.py CRJ9
"""
from __future__ import annotations

from html import unescape
import json
import os
from pathlib import Path
import re
import time
import requests

COMMONS_API = 'https://commons.wikimedia.org/w/api.php'
USER_AGENT = 'SquawkRadar/0.2 (https://github.com/micheleberardi/ads-exchange-squawk)'
LICENSES = {'CC BY 4.0', 'CC BY 3.0', 'CC BY 2.5', 'CC BY 2.0', 'CC0', 'Public domain',
            'CC BY-SA 4.0', 'CC BY-SA 3.0', 'CC BY-SA 2.5', 'CC BY-SA 2.0'}
DEBUG = bool(os.getenv('PHOTO_DEBUG'))

# ICAO type code -> (display name, search text, key that must appear in the file title).
# The key is compared with letters and digits only, lower case ("CRJ-700" -> "crj700").
MODELS = {
    'A19N': ('Airbus A319neo', 'Airbus A319neo', 'a319'), 'A319': ('Airbus A319', 'Airbus A319', 'a319'),
    'A20N': ('Airbus A320neo', 'Airbus A320neo', 'a320'), 'A320': ('Airbus A320', 'Airbus A320', 'a320'),
    'A21N': ('Airbus A321neo', 'Airbus A321neo', 'a321'), 'A321': ('Airbus A321', 'Airbus A321', 'a321'),
    'A332': ('Airbus A330-200', 'Airbus A330-200', 'a330'), 'A333': ('Airbus A330-300', 'Airbus A330-300', 'a330'),
    'A339': ('Airbus A330-900neo', 'Airbus A330neo', 'a330'), 'A343': ('Airbus A340-300', 'Airbus A340', 'a340'),
    'A359': ('Airbus A350-900', 'Airbus A350-900', 'a350'), 'A35K': ('Airbus A350-1000', 'Airbus A350-1000', 'a350'),
    'A388': ('Airbus A380', 'Airbus A380', 'a380'), 'BCS1': ('Airbus A220-100', 'Airbus A220-100', 'a220'),
    'BCS3': ('Airbus A220-300', 'Airbus A220-300', 'a220'),
    'B712': ('Boeing 717', 'Boeing 717', '717'), 'B737': ('Boeing 737-700', 'Boeing 737-700', '7377'),
    'B738': ('Boeing 737-800', 'Boeing 737-800', '7378'), 'B739': ('Boeing 737-900', 'Boeing 737-900', '7379'),
    'B38M': ('Boeing 737 MAX 8', 'Boeing 737 MAX 8', '737max'), 'B39M': ('Boeing 737 MAX 9', 'Boeing 737 MAX 9', '737max'),
    'B744': ('Boeing 747-400', 'Boeing 747-400', '7474'), 'B748': ('Boeing 747-8', 'Boeing 747-8', '7478'),
    'B752': ('Boeing 757-200', 'Boeing 757-200', '757'), 'B753': ('Boeing 757-300', 'Boeing 757-300', '757'),
    'B763': ('Boeing 767-300', 'Boeing 767-300', '767'), 'B764': ('Boeing 767-400', 'Boeing 767-400', '767'),
    'B772': ('Boeing 777-200', 'Boeing 777-200', '777'), 'B77L': ('Boeing 777-200LR', 'Boeing 777-200LR', '777'),
    'B77W': ('Boeing 777-300ER', 'Boeing 777-300ER', '777'), 'B788': ('Boeing 787-8', 'Boeing 787-8', '787'),
    'B789': ('Boeing 787-9', 'Boeing 787-9', '787'), 'B78X': ('Boeing 787-10', 'Boeing 787-10', '787'),
    'CRJ2': ('Bombardier CRJ200', 'Bombardier CRJ200', 'crj'), 'CRJ7': ('Bombardier CRJ700', 'Bombardier CRJ700', 'crj7'),
    'CRJ9': ('Bombardier CRJ900', 'Bombardier CRJ900', 'crj9'), 'CRJX': ('Bombardier CRJ1000', 'CRJ1000', 'crj1000'),
    'E135': ('Embraer ERJ 135', 'Embraer ERJ 135', '135'), 'E145': ('Embraer ERJ 145', 'Embraer ERJ 145', '145'),
    'E170': ('Embraer 170', 'Embraer 170', '170'), 'E75L': ('Embraer 175', 'Embraer 175', '175'),
    'E75S': ('Embraer 175', 'Embraer 175', '175'), 'E190': ('Embraer 190', 'Embraer 190', '190'),
    'E195': ('Embraer 195', 'Embraer 195', '195'), 'E290': ('Embraer E190-E2', 'Embraer E190-E2', 'e2'),
    'E295': ('Embraer E195-E2', 'Embraer E195-E2', 'e2'),
    'AT72': ('ATR 72', 'ATR 72', 'atr72'), 'AT76': ('ATR 72-600', 'ATR 72-600', 'atr72'),
    'AT45': ('ATR 42-500', 'ATR 42', 'atr42'), 'DH8D': ('De Havilland Dash 8-400', 'Dash 8 Q400', 'q400'),
    'DH8C': ('De Havilland Dash 8-300', 'Dash 8-300', 'dash8'),
    'MD11': ('McDonnell Douglas MD-11', 'McDonnell Douglas MD-11', 'md11'),
    'MD88': ('McDonnell Douglas MD-88', 'McDonnell Douglas MD-88', 'md88'),
    'C130': ('Lockheed C-130 Hercules', 'C-130 Hercules', 'c130'), 'C17': ('Boeing C-17 Globemaster III', 'C-17 Globemaster', 'c17'),
    'K35R': ('Boeing KC-135 Stratotanker', 'KC-135 Stratotanker', 'kc135'),
    'F900': ('Dassault Falcon 900', 'Dassault Falcon 900', 'falcon900'), 'FA7X': ('Dassault Falcon 7X', 'Falcon 7X', 'falcon7x'),
    'GLF4': ('Gulfstream IV', 'Gulfstream IV', 'gulfstream'), 'GLF5': ('Gulfstream V', 'Gulfstream V', 'gulfstream'),
    'GLF6': ('Gulfstream G650', 'Gulfstream G650', 'g650'), 'GLEX': ('Bombardier Global Express', 'Bombardier Global Express', 'global'),
    'CL60': ('Bombardier Challenger 600', 'Bombardier Challenger', 'challenger'),
    'C56X': ('Cessna Citation Excel', 'Cessna Citation Excel', 'citation'), 'C68A': ('Cessna Citation Latitude', 'Citation Latitude', 'latitude'),
    'PC12': ('Pilatus PC-12', 'Pilatus PC-12', 'pc12'), 'B350': ('Beechcraft King Air 350', 'King Air 350', 'kingair'),
    'BE9L': ('Beechcraft King Air 90', 'King Air C90', 'kingair'), 'BE20': ('Beechcraft King Air 200', 'King Air 200', 'kingair'), 'C208': ('Cessna 208 Caravan', 'Cessna 208 Caravan', 'caravan'),
    'C172': ('Cessna 172', 'Cessna 172', '172'), 'C182': ('Cessna 182', 'Cessna 182', '182'),
    'PA28': ('Piper PA-28 Cherokee', 'Piper PA-28', 'pa28'), 'P28A': ('Piper PA-28 Cherokee', 'Piper PA-28', 'pa28'),
    'P28B': ('Piper PA-28 Cherokee', 'Piper PA-28', 'pa28'), 'P28R': ('Piper PA-28R Arrow', 'Piper PA-28R Arrow', 'pa28'),
    'C150': ('Cessna 150', 'Cessna 150', '150'), 'C152': ('Cessna 152', 'Cessna 152', '152'),
    'A210': ('Aquila A210', 'Aquila A210', 'a210'), 'AEST': ('Piper Aerostar', 'Piper Aerostar', 'aerostar'),
    'GLAS': ('Glasair', 'Glasair aircraft', 'glasair'), 'P46T': ('Piper PA-46 Meridian', 'Piper PA-46', 'pa46'),
    'BE36': ('Beechcraft Bonanza', 'Beechcraft Bonanza', 'bonanza'), 'M20P': ('Mooney M20', 'Mooney M20', 'm20'), 'SR20': ('Cirrus SR20', 'Cirrus SR20', 'sr20'), 'SR22': ('Cirrus SR22', 'Cirrus SR22', 'sr22'),
    'DA40': ('Diamond DA40', 'Diamond DA40', 'da40'), 'R44': ('Robinson R44', 'Robinson R44', 'r44'),
    'EC35': ('Airbus Helicopters H135', 'Eurocopter EC135', '135'), 'EC45': ('Airbus Helicopters H145', 'Eurocopter EC145', '145'),
    'A139': ('AgustaWestland AW139', 'AgustaWestland AW139', 'aw139'), 'S76': ('Sikorsky S-76', 'Sikorsky S-76', 's76'),
    'ANKA': ('TAI Anka', 'TAI Anka', 'anka'),
}


def model_name(type_code: str | None, description: str | None = None) -> str | None:
    """Display name; `description` (e.g. "BEECH 90 King Air") is used for types not in MODELS."""
    entry = MODELS.get((type_code or '').strip().upper())
    if entry:
        return entry[0]
    return re.sub(r'\b[A-Z]{4,}\b', lambda m: m.group().capitalize(), (description or '').strip()) or None


def _plain(text: str) -> str:
    return re.sub(r'[^a-z0-9]', '', text.lower())


def _search(session: requests.Session, query: str) -> dict:
    response = session.get(COMMONS_API, params={
        'action': 'query', 'generator': 'search', 'gsrsearch': f'{query} filetype:bitmap',
        'gsrnamespace': 6, 'gsrlimit': 40, 'prop': 'imageinfo',
        'iiprop': 'url|extmetadata', 'iiurlwidth': 800, 'format': 'json',
    }, headers={'User-Agent': USER_AGENT}, timeout=15)
    response.raise_for_status()
    return response.json().get('query', {}).get('pages', {})


def model_photo(type_code: str | None, cache: Path, session: requests.Session) -> dict | None:
    code = (type_code or '').strip().upper()
    entry = MODELS.get(code)
    if not entry:
        return None
    name, query, key = entry
    cache.mkdir(parents=True, exist_ok=True)
    meta_file = cache / f'{code}.json'
    if meta_file.exists():
        try:
            saved = json.loads(meta_file.read_text())
        except ValueError:
            saved = None
        age = time.time() - meta_file.stat().st_mtime
        if saved and age < 7 * 86400 and Path(saved.get('path', '')).is_file():
            return saved
        if saved is None and age < 86400:
            return None  # recent miss: don't ask Commons again today
    pages = _search(session, query)
    # Best search rank first.
    for page in sorted(pages.values(), key=lambda p: p.get('index', 999)):
        title = page.get('title', '')
        if key not in _plain(title):
            if DEBUG:
                print(f'  skip (title lacks "{key}"): {title}')
            continue
        info = (page.get('imageinfo') or [{}])[0]
        meta = info.get('extmetadata') or {}
        license_name = meta.get('LicenseShortName', {}).get('value', '')
        width, height = info.get('thumbwidth') or 0, info.get('thumbheight') or 0
        if license_name not in LICENSES or not info.get('thumburl') or (height and width / height < 1.1):
            if DEBUG:
                print(f'  skip (licence "{license_name}", {width}x{height}): {title}')
            continue  # wrong licence, or a portrait shot that crops badly
        artist = re.sub(r'<[^>]*>', '', unescape(meta.get('Artist', {}).get('value', ''))).strip()
        output = cache / f'{code}.jpg'
        image = session.get(info['thumburl'], headers={'User-Agent': USER_AGENT}, timeout=20)
        image.raise_for_status()
        if len(image.content) > 5_000_000:
            continue
        output.write_bytes(image.content)
        result = {'path': str(output), 'artist': artist or 'Wikimedia Commons',
                  'license': license_name, 'source': info.get('descriptionurl', '')}
        meta_file.write_text(json.dumps(result))
        return result
    meta_file.write_text('null')  # remember the miss for a week
    return None


if __name__ == '__main__':
    import sys
    DEBUG = True
    for code in sys.argv[1:] or ['B738']:
        print(f'{code}: {model_name(code) or "type code not in MODELS"}')
        cache_dir = Path('data/photo-cache')
        (cache_dir / f'{code.upper()}.json').unlink(missing_ok=True)  # force a fresh search
        print('  ->', model_photo(code, cache_dir, requests.Session()))

"""Find a reusable representative model photo on Wikimedia Commons."""
from __future__ import annotations

from html import unescape
from pathlib import Path
import re
import requests

COMMONS_API = 'https://commons.wikimedia.org/w/api.php'
USER_AGENT = 'SquawkRadar/0.1 (https://github.com/micheleberardi/ads-exchange-squawk)'
MODEL_NAMES = {
    'F900': 'Dassault Falcon 900', 'A320': 'Airbus A320', 'A321': 'Airbus A321',
    'B738': 'Boeing 737-800', 'B737': 'Boeing 737', 'B744': 'Boeing 747-400',
    'B77W': 'Boeing 777-300ER', 'B789': 'Boeing 787-9', 'E190': 'Embraer 190',
}
LICENSES = {'CC BY 4.0', 'CC BY 3.0', 'CC BY 2.5', 'CC BY-SA 4.0', 'CC0', 'Public domain'}


def model_name(type_code: str | None) -> str | None:
    if not type_code:
        return None
    return MODEL_NAMES.get(type_code.strip().upper())


def model_photo(type_code: str | None, cache: Path, session: requests.Session) -> dict | None:
    name = model_name(type_code)
    if not name:
        return None
    response = session.get(COMMONS_API, params={
        'action': 'query', 'generator': 'search', 'gsrsearch': name + ' aircraft',
        'gsrnamespace': 6, 'gsrlimit': 20, 'prop': 'imageinfo',
        'iiprop': 'url|extmetadata', 'iiurlwidth': 650, 'format': 'json',
    }, headers={'User-Agent': USER_AGENT}, timeout=15)
    response.raise_for_status()
    pages = response.json().get('query', {}).get('pages', {})
    for page in pages.values():
        title = page.get('title', '')
        if name.lower() not in title.lower():
            continue
        info = (page.get('imageinfo') or [{}])[0]
        meta = info.get('extmetadata') or {}
        license_name = meta.get('LicenseShortName', {}).get('value', '')
        if license_name not in LICENSES or not info.get('thumburl'):
            continue
        artist = re.sub(r'<[^>]*>', '', unescape(meta.get('Artist', {}).get('value', ''))).strip()
        cache.mkdir(parents=True, exist_ok=True)
        output = cache / (re.sub(r'[^a-zA-Z0-9_-]', '-', name.lower()) + '.jpg')
        if not output.exists():
            image = session.get(info['thumburl'], headers={'User-Agent': USER_AGENT}, timeout=20)
            image.raise_for_status()
            if len(image.content) > 5_000_000:
                return None
            output.write_bytes(image.content)
        return {'path': str(output), 'artist': artist or 'Wikimedia Commons',
                'license': license_name, 'source': info.get('descriptionurl', '')}
    return None

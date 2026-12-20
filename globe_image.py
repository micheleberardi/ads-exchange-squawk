"""Capture the selected aircraft in the adsb.lol globe."""
from __future__ import annotations
import os
import re
from pathlib import Path
from urllib.parse import quote


def capture_globe(icao: str, code: str, output: Path, *, date: str | None = None,
                  timestamp: int | None = None) -> Path:
    from playwright.sync_api import sync_playwright
    url = f"https://adsb.lol/?icao={quote(icao, safe='')}"
    if date and timestamp:
        url += f"&showTrace={quote(date, safe='')}&timestamp={timestamp}"
    chrome = os.getenv('CHROME_PATH', '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome')
    if not Path(chrome).exists():
        raise FileNotFoundError(f'Chrome not found: {chrome}')
    output.parent.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=chrome, headless=True)
        try:
            page = browser.new_page(viewport={'width': 1000, 'height': 800}, device_scale_factor=1)
            page.goto(url, wait_until='domcontentloaded', timeout=30000)
            page.wait_for_timeout(6500)
            body = page.locator('body').inner_text(timeout=10000)
            if (icao.upper() not in body.upper() or 'Verify you are human' in body
                    or not re.search(r'Squawk:\s*' + re.escape(code) + r'\b', body, re.IGNORECASE)):
                raise RuntimeError('Globe did not show the selected aircraft')
            page.screenshot(path=str(output))
        finally:
            browser.close()
    return output

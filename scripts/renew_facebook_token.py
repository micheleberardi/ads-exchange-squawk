"""Exchange a fresh Meta user token for a durable Squawk Radar Page token."""
from __future__ import annotations
from pathlib import Path
import os
import requests
from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parents[1]
ENV = ROOT / '.env'
values = dict(dotenv_values(ENV))
for name in ('META_APP_ID', 'META_APP_SECRET', 'META_USER_ACCESS_TOKEN', 'FACEBOOK_PAGE_ID'):
    if not values.get(name):
        raise SystemExit(f'Missing {name} in {ENV}')
session = requests.Session()
exchange = session.get('https://graph.facebook.com/v27.0/oauth/access_token', params={
    'grant_type': 'fb_exchange_token',
    'client_id': values['META_APP_ID'],
    'client_secret': values['META_APP_SECRET'],
    'fb_exchange_token': values['META_USER_ACCESS_TOKEN'],
}, timeout=20)
if not exchange.ok:
    raise SystemExit(f'Token exchange failed: HTTP {exchange.status_code} (check app credentials and fresh user token)')
long_user = exchange.json().get('access_token')
if not long_user:
    raise SystemExit('Meta did not return a long-lived user token')
accounts = session.get('https://graph.facebook.com/v27.0/me/accounts', params={
    'fields': 'id,name,tasks,access_token',
    'access_token': long_user,
}, timeout=20)
if not accounts.ok:
    raise SystemExit(f'Page lookup failed: HTTP {accounts.status_code}')
matching = [page for page in accounts.json().get('data', [])
            if page.get('id') == values['FACEBOOK_PAGE_ID'] and page.get('access_token')
            and 'CREATE_CONTENT' in page.get('tasks', [])]
if len(matching) != 1:
    raise SystemExit('Could not find one writable Squawk Radar Page; check permissions')
page = matching[0]
check = session.get('https://graph.facebook.com/v27.0/me', params={
    'fields': 'id,name', 'access_token': page['access_token'],
}, timeout=20)
if not check.ok or check.json().get('id') != page['id']:
    raise SystemExit('New Page token could not be verified')
values['FACEBOOK_PAGE_ACCESS_TOKEN'] = page['access_token']
for name in ('META_APP_ID', 'META_APP_SECRET', 'META_USER_ACCESS_TOKEN'):
    values.pop(name, None)
ENV.write_text(''.join(f'{name}={value}\n' for name, value in values.items() if value is not None))
ENV.chmod(0o600)
print('Verified durable Page token for:', page['name'])
print('Saved Page ID:', page['id'])
print('Temporary app and user credentials removed from .env')

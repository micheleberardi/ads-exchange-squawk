# Squawk Radar

Every ten minutes the program checks adsb.lol for aircraft transmitting emergency squawk codes 7500, 7600, or 7700. A post includes a map and available flight details, in English first and Italian second. Transponder data does not confirm an incident.

## Setup

Requires Python 3.10+ and Google Chrome for globe screenshots.

```sh
python3 -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```

Set `FACEBOOK_PAGE_ID` and `FACEBOOK_PAGE_ACCESS_TOKEN` in `.env` for Facebook. The token must belong to the Squawk Radar Page and be able to create content. X requires four OAuth 1.0a credentials listed in `.env.example`; X API access has not been enabled for this project. Never commit credentials.

A short-lived token from Graph API Explorer expires quickly. To obtain a longer-lived Page token, get a **fresh User Access Token** with `pages_show_list`, `pages_read_engagement`, and `pages_manage_posts`. Add `META_APP_ID`, `META_APP_SECRET`, and `META_USER_ACCESS_TOKEN` temporarily to `.env`, then run `.venv/bin/python scripts/renew_facebook_token.py`. The script verifies the Page token, saves it, and removes those temporary values. Meta may still invalidate a token after account or permission changes.

```sh
python squawk.py                 # preview current alerts
python squawk.py --map-preview   # preview and save current map images
python squawk.py --publish-facebook  # publish new alerts on Facebook
python squawk.py --publish       # publish new alerts on X (when available)
```

`data/sent.sqlite3` records successful posts by aircraft, code, and platform to prevent reposting on each check. It is a delivery log, not an aircraft history. If an aircraft later reuses the same code, remove its row to permit a new alert.

## Ten-minute macOS job

The installed LaunchAgent currently runs in **preview mode**. It executes from `~/Library/Application Support/ads-exchange-squawk` because macOS blocks LaunchAgents from reading the project in Documents. Its log is `~/Library/Application Support/ads-exchange-squawk/preview.log`. The Mac must be awake and signed in. Automatic Facebook publication can be enabled after a durable Page token has been verified.

The post image is a bilingual map card with the aircraft's observed position, flight, registration, type, altitude, ground speed, track, ICAO hex and squawk. It can display an airline and a scheduled origin/destination only when supplied by a separately verified, publication-licensed flight data source. It does not infer a destination or an incident from ADS-B position or squawk. Missing receiver fields are marked as unavailable.

For supported aircraft type codes, the renderer looks for a representative model photo on Wikimedia Commons, displays the photographer and license on the card, and links the photo source in the Facebook caption. The photo may depict a different aircraft of the same model. The map uses OpenStreetMap tiles and attributes their contributors. Photos from Planespotters.net are not copied into social posts.

## Images and data

The program captures the adsb.lol globe when the displayed aircraft and squawk match the API result. If that view is unavailable, it renders a custom OpenStreetMap image with an aircraft detail panel. Available fields include flight, registration, aircraft type, altitude, ground speed, direction, position, and emergency status. Missing fields are omitted. A route is shown only when the source itself has a trace. Map tiles are cached for at least seven days and attribution is included in the image.

The free adsb.lol no-key limit is currently 500 requests per day per IP. Three queries per ten-minute cycle use 432 per day, leaving limited room for other requests from the same IP.

## Daily archive (yesterday's emergencies)

Live checks see only the squawks active at each check. `history.py` catches the rest: it streams
adsb.lol's daily open-data archive (ODbL, about 3-4 GB, never written to disk) from
`github.com/adsblol/globe_history_<year>`, keeps every aircraft that squawked 7500, 7600 or 7700
for at least a minute, and drops fixed ground transmitters (type TWR, GND) and aircraft that never
left the ground. Results are saved in `data/history/<date>.json`, so publishing never downloads twice.

```sh
python history.py                 # scan yesterday (UTC) and list its events
python history.py --map-preview   # also render the cards (data/maps/history/)
python history.py --publish-facebook --publish-instagram   # post up to 10, longest first
```

Events already posted live within 12 hours are skipped. Cards from the archive show the flight path
around the emergency and how long the code was held. The archive for a day is usually uploaded the
following day; until then the script says so and exits, so it can run hourly from cron.

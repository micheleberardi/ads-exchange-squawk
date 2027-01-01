# Squawk Radar

Every ten minutes the program checks adsb.lol for aircraft transmitting emergency squawk codes 7500, 7600, or 7700. A post includes a map and available flight details, in English. Transponder data does not confirm an incident.

## Setup

Requires Python 3.10+ and Google Chrome for globe screenshots.

```sh
python3 -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```

Set `FACEBOOK_PAGE_ID` and `FACEBOOK_PAGE_ACCESS_TOKEN` in `.env` for Facebook. The token must belong to the Squawk Radar Page and be able to create content. X requires the four OAuth 1.0a credentials listed in `.env.example` (the access token must be created with Read and write permission) and prepaid API credits; `python squawk.py --check-x` says which account they belong to without posting. To post from another account with the same app and credits, run `python scripts/connect_x_account.py NAME`: it asks for a sign-in on X and changes the two access tokens in `.env` (`--undo` goes back). `python scripts/repost_x.py` then lists today's posts of the earlier account, and with `--publish` posts them on the new one. Add `--publish-x` to `history.py`, or `--publish` to `squawk.py`, to post there. Never commit credentials.

A short-lived token from Graph API Explorer expires quickly. To obtain a longer-lived Page token, get a **fresh User Access Token** with `pages_show_list`, `pages_read_engagement`, and `pages_manage_posts`. Add `META_APP_ID`, `META_APP_SECRET`, and `META_USER_ACCESS_TOKEN` temporarily to `.env`, then run `.venv/bin/python scripts/renew_facebook_token.py`. The script verifies the Page token, saves it, and removes those temporary values. Meta may still invalidate a token after account or permission changes.

```sh
python squawk.py                 # preview current alerts
python squawk.py --map-preview   # preview and save current map images
python squawk.py --publish-facebook  # publish new alerts on Facebook
python squawk.py --publish-instagram # publish new alerts on Instagram
python squawk.py --publish       # publish new alerts on X (when available)
python -m unittest discover tests    # offline tests, nothing is published
```

Before posting, the program waits 60 seconds and checks again: a code that has gone is not published. Only codes that stay on for at least 5 minutes are published, live and from the archive (`--min-minutes` changes it): shorter ones are mostly typing mistakes. Fixed transmitters and aircraft on the ground are ignored. 7500 alerts are never posted by themselves. With `SLACK_WEBHOOK_URL` in `.env` each one goes to that Slack channel, first live and then from the archive with how long it lasted and the command that publishes it. `history.py --only HEX --allow-7500` posts one that proved real, no sooner than 24 hours after it ended.

`JETS` in `.env` (`name:ICAO hex`, separated by commas) lists aircraft whose finished flights go to the same Slack channel, with route, times and duration. They come from the daily archive, so the day after, and are never published (`jets.py`; airports from OurAirports, public domain).

`data/sent.sqlite3` records successful posts by aircraft, code, and platform to prevent reposting on each check. It is a delivery log, not an aircraft history. An alert is not repeated while the code stays active; the same aircraft and code can be posted again after 12 hours without it.

## Ten-minute macOS job

The installed LaunchAgent currently runs in **preview mode**. It executes from `~/Library/Application Support/ads-exchange-squawk` because macOS blocks LaunchAgents from reading the project in Documents. Its log is `~/Library/Application Support/ads-exchange-squawk/preview.log`. The Mac must be awake and signed in. Automatic Facebook publication can be enabled after a durable Page token has been verified.

The post image is a bilingual map card with the aircraft's observed position, flight, registration, type, altitude, ground speed, track, ICAO hex and squawk. It can display an airline and a scheduled origin/destination only when supplied by a separately verified, publication-licensed flight data source. It does not infer a destination or an incident from ADS-B position or squawk. Missing receiver fields are marked as unavailable.

For supported aircraft type codes, the renderer looks for a representative model photo on Wikimedia Commons, displays the photographer and license on the card, and links the photo source in the Facebook caption. The photo may depict a different aircraft of the same model. The map uses OpenStreetMap tiles and attributes their contributors. Photos from Planespotters.net are not copied into social posts.

## Updating the server

`scripts/update-server.sh`, run on the server, tests the new version from GitHub in a temporary
folder and changes nothing; with `--apply` it also saves the delivery log and switches to it. Cron
and `.env` are left alone. Reels need `ffmpeg`, and Piper for the narration.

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
python history.py --reel-preview  # also render 10-second vertical videos (data/reels/, needs ffmpeg)
python history.py --publish-facebook --publish-instagram   # post up to 10, longest first
```

To publish reels instead of cards, add `--as-reels`; add `--dry-run` first to see the videos and
captions without publishing anything:

```sh
python squawk.py --check-meta    # read-only check of the Facebook and Instagram credentials
python history.py --publish-instagram --publish-facebook --as-reels --dry-run
python history.py --publish-instagram --publish-facebook --as-reels   # one event per run
python history.py --publish-instagram --as-reels --only RUK31TD       # a flight you choose
```

Aircraft that never moved are skipped. An event already posted live as a video gets one more post,
"How it ended", if the archive shows the aircraft landing at an airport; it does not count towards `--max-posts`.
Other events say it in their only post. Reels carry a synthetic
narration (`--silent` turns it off), labelled on screen and declared to
Instagram as AI-generated. `sh scripts/install-voice.sh` installs the voice below and sets it in `.env`; on a server install
`ffmpeg` and `python3-venv` first. Set `PIPER_MODEL` by hand to use another free [Piper](https://github.com/OHF-Voice/piper1-gpl)
voice such as `en_US-norman-medium` (public-domain recordings; needs `piper-tts`). Without it, a macOS
system voice is used, which as far as we know is licensed for personal use only. The aircraft moves only along
received positions, and the path turns to the alert colour while the code was on. Try the look
with `python reel.py --demo data/reels/demo.mp4`, a made-up flight labelled DEMO.

### Other posts from the archive

While it reads the archive, `history.py` also saves in `data/extras` what `extras.py` publishes:

```sh
python extras.py returns    # an airliner that landed back where it had left: one a day, the one that went farthest
python extras.py special    # NOAA, NASA, firefighting tankers, Beluga, Dreamlifter: one a day, each at most once a week
python extras.py weekly     # the squawks of Saturday to Friday in one card; 7500 is counted, never named
```

They only prepare the post and show it; `--publish-facebook`, `--publish-instagram` and `--publish-x` publish it, once,
so cron can run them every hour. The reason of a return and the mission of a flight are never guessed.

### Reels with 3D scenes

Live alerts (`squawk.py`) are published as videos of this kind, with the aircraft where it was last received. If the
video cannot be made, the still map card is published instead; `--cards` always publishes the card.

With `--reels-3d` a reel opens with the full-screen map, then shows the aircraft in flight, its pilots, the
transponder and the map. The scenes are short clips made once with Blender (`sh scripts/scene3d/make.sh`, on a
desktop computer) and kept in `data/scene3d`, which is part of this repository; the machine that
makes the reels only needs `ffmpeg`. High-wing Cessnas are shown as a Cessna 172 and
every other aircraft as a Boeing 737-800, the default; the screen names the model shown. There are clips for
7700 and 7600 only, so a 7500 gets the usual reel. The scenes are illustrations and say so on screen: no airline livery, generic pilots who only sit at the controls,
nothing about what happened on board.

The 3D models are FlightGear's [737-800YV](https://github.com/YV3399/737-800YV) and
[c172p](https://github.com/c172p-team/c172p); the pilots are the figures in FlightGear's
[fgdata](https://gitlab.com/flightgear/fgdata). All are by their respective authors, under GPL-2.0. They are
downloaded by the script and are not part of this repository.

Events already posted live within 12 hours are skipped. Cards from the archive show the flight path
around the emergency and how long the code was held. The archive for a day is usually uploaded the
following day; until then the script says so and exits, so it can run hourly from cron.

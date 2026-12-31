# TowerTalk

A cockpit simulator for practicing pilot and controller radio calls in English (FAA phraseology).

**Educational simulation only.** Not for real navigation, flight planning or radio communication.

## Run

```sh
npm install
npm run dev       # http://localhost:5183
npm test          # engine, full sessions, aircraft movement
npm run build && npm run preview   # production build on http://localhost:5184
```

Speech recognition needs Chrome, Edge or Safari. Everything also works by typing.

## How it is built

| Part | Where |
| --- | --- |
| State machine (the only place that decides what happens next) | `src/engine/machine.ts` |
| Meaning-based checking: normalizer, elements, concepts | `src/engine/normalize.ts`, `evaluate.ts`, `lexicon.json` |
| Scenarios | `src/scenarios/*.json` |
| Score and debrief data | `src/engine/scoring.ts` |
| Voice adapters | `src/speech/` |
| AI coach adapter (text only, cannot send events) | `src/ai/coach.ts` |
| Weather, airports | `src/weather/`, `src/airports/` |
| Go/no-go, runway choice, aircraft movement | `src/sim/` |
| Screens and 3D view | `src/ui/` |

A movement such as `takeoff` declares the clearance it needs (`legNeeds` in the scenario). The machine
refuses to start it without that clearance, so no other module can skip a phase.

### Add a scenario

Copy `vfr-full.json` and add it to `SCENARIOS` in `src/engine/scenario.ts`. Each step has the controller's
words (`atc`), a model answer (`pilot`), the elements to check (`requires`), contradictions (`forbids`) and
the clearance it `grants`. `"required": false` marks good practice: it is pointed out, never blocking. The
tests validate every scenario file. `ifr-clearance.json` is a draft of the IFR extension: it is tested but
not offered in the app.

## Data: what is real and what is simulated

- Real, from AviationWeather.gov: METAR, TAF, runways, Tower and ATIS frequencies, elevation, variation.
- Simulated, and labelled so: Ground, Departure and Approach frequencies, taxi routes, ATIS letters,
  squawk codes, traffic, every clearance. The runway in use is chosen from the wind.
- `public/airports.json` is the search index. Refresh it with `npm run airports`.

FAA references shown in the app are paragraphs of the AIM and of Order JO 7110.65. The scenarios were
checked against them, not reviewed by an instructor or a controller.

## Publishing

AviationWeather.gov does not allow direct browser calls, so the host must forward `/wx/*` to
`https://aviationweather.gov/*`. The dev and preview servers already do. Without it, only the fictional
airports work. Microphone access needs HTTPS.

## Privacy

No account and no backend. Preferences, scores and the flight in progress stay in `localStorage`. Audio is never
recorded by the app, but the browser may send it to its own speech service (Google in Chrome, Apple in Safari).

Cloud voice or AI providers must go through your own backend: never put a key in this client.
Mobile plans are in [ROADMAP.md](ROADMAP.md).

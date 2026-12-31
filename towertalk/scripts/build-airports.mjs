// Builds public/airports.json, the search index: every station with an ICAO code and a METAR
// from AviationWeather.gov, with friendlier names from OurAirports (public domain) when the
// IATA/FAA code and the position agree.
// Usage: node scripts/build-airports.mjs [path/to/airports.csv]
import { existsSync, readFileSync, writeFileSync } from 'node:fs'
import { gunzipSync } from 'node:zlib'
const csv = process.argv[2] ?? new URL('../../airports.csv', import.meta.url)
const res = await fetch('https://aviationweather.gov/data/cache/stations.cache.json.gz')
if (!res.ok) throw new Error(`stations: HTTP ${res.status}`)
let buf = Buffer.from(await res.arrayBuffer())
if (buf[0] === 0x1f) buf = gunzipSync(buf)
const parse = (l) => [...l.matchAll(/("(?:[^"]|"")*"|[^,]*)(?:,|$)/g)].map((m) => m[1].replace(/^"|"$/g, '').replace(/""/g, '"'))
const names = new Map()
if (existsSync(csv)) for (const l of readFileSync(csv, 'utf8').split(/\r?\n/).slice(1)) { const r = parse(l); if (r[6]) names.set(r[6], r) }
const out = []
for (const s of JSON.parse(buf)) {
  if (!/^[A-Z][A-Z0-9]{3}$/.test(s.icaoId ?? '') || !s.siteType?.includes('METAR')) continue
  const near = (r) => r && Math.abs(r[3] - s.lat) < 0.2 && Math.abs(r[4] - s.lon) < 0.3
  const hit = [s.icaoId, s.iataId, s.faaId].map((c) => names.get(c)).find(near)
  const iata = /^[A-Z]{3}$/.test(s.iataId ?? '') ? s.iataId : ''
  out.push([s.icaoId, iata, hit?.[0] ?? s.site, hit?.[1] ?? '', [s.state, s.country].filter((x) => x && x !== '-').join(', '), +s.lat.toFixed(4), +s.lon.toFixed(4)])
}
out.sort((a, b) => (a[0] < b[0] ? -1 : 1))
writeFileSync(new URL('../public/airports.json', import.meta.url), JSON.stringify(out))
console.log(`${out.length} airports`)

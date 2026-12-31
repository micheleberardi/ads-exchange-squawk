import type { Airport, Freq, RunwayEnd } from './types'

export const METRO: Airport = {
  icao: 'METRO', iata: '', name: 'Metro Airport (fictional)', radioName: 'Metro', place: 'Training area', lat: 40, lon: -90,
  elevFt: 610, magVar: 0, fictional: true, towered: true, runwayOrigin: 'simulated', crossing: '31',
  runways: [
    { id: '22', headingTrue: 220, lengthFt: 6200 }, { id: '4', headingTrue: 40, lengthFt: 6200 },
  ],
  freqs: {
    atis: { mhz: '127.25', origin: 'simulated' }, ground: { mhz: '121.9', origin: 'simulated' }, tower: { mhz: '118.3', origin: 'simulated' },
    departure: { mhz: '124.35', origin: 'simulated' }, approach: { mhz: '119.2', origin: 'simulated' },
  },
  notes: ['Fictional airport, runways and frequencies.'],
}
export const LAKESIDE: Airport = {
  icao: 'LAKESIDE', iata: '', name: 'Lakeside Airport (fictional)', radioName: 'Lakeside', place: 'Training area', lat: 40.55, lon: -89.35,
  elevFt: 480, magVar: 0, fictional: true, towered: true, runwayOrigin: 'simulated',
  runways: [
    { id: '17', headingTrue: 170, lengthFt: 5400 }, { id: '35', headingTrue: 350, lengthFt: 5400 },
  ],
  freqs: {
    atis: { mhz: '126.4', origin: 'simulated' }, ground: { mhz: '121.7', origin: 'simulated' }, tower: { mhz: '120.6', origin: 'simulated' },
    departure: { mhz: '125.45', origin: 'simulated' }, approach: { mhz: '125.8', origin: 'simulated' },
  },
  notes: ['Fictional airport, runways and frequencies.'],
}
export const FICTIONAL = [METRO, LAKESIDE]

export type IndexRow = [icao: string, iata: string, name: string, city: string, region: string, lat: number, lon: number]
let index: Promise<IndexRow[]> | null = null
export const loadIndex = () => (index ??= fetch(`${import.meta.env.BASE_URL}airports.json`).then((r) => {
  if (!r.ok) throw new Error('airport list not available')
  return r.json()
}).catch((e) => { index = null; throw e }))

const fold = (s: string) => s.normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase()

/** Codes first (exact, then prefix), then names and cities. */
export function searchIndex(rows: IndexRow[], query: string, limit = 8): IndexRow[] {
  const q = fold(query.trim())
  if (q.length < 2) return []
  const words = q.split(/\s+/)
  const scored: [number, IndexRow][] = []
  for (const r of rows) {
    const icao = r[0].toLowerCase(), iata = r[1].toLowerCase()
    let s = 0
    if (icao === q) s = 100
    else if (iata === q) s = 95
    else if (icao.startsWith(q) && q.length >= 3) s = 60
    else {
      const text = fold(`${r[2]} ${r[3]} ${r[4]}`)
      if (words.every((w) => text.includes(w))) s = 30 + (fold(r[2]).startsWith(q) ? 15 : 0) + (fold(r[3]).startsWith(q) ? 12 : 0) + (iata ? 6 : 0)
    }
    if (s) scored.push([s, r])
  }
  return scored.sort((a, b) => b[0] - a[0] || a[1][2].length - b[1][2].length).slice(0, limit).map((x) => x[1])
}

const title = (s: string) => s.toLowerCase().replace(/(^|[\s\-/])([a-z])/g, (_, a, b) => a + b.toUpperCase())
/** "TETERBORO/TETERBORO" -> "Teterboro", "NEW YORK/JOHN F KENNEDY INTL" -> "John F Kennedy". */
export const radioNameOf = (apiName: string) => {
  const part = (apiName.split('/')[1] || apiName).trim()
  const clean = part.replace(/\b(INTERNATIONAL|INTL|MUNICIPAL|MUNI|REGIONAL|RGNL|COUNTY|CO|AIRPORT|ARPT|FLD|FIELD|EXEC|EXECUTIVE|METROPOLITAN|METRO)\b\.?/gi, ' ').replace(/\s+/g, ' ').trim()
  return title(clean || part)
}

/** Where the name on the radio differs from the official one. */
const RADIO_NAMES: Record<string, string> = { KJFK: 'Kennedy', KBOS: 'Boston' }

const validMhz = (s: string) => { const n = +s; return n >= 118 && n < 137 }

/** Stable, clearly simulated frequency: the same airport always gets the same one. */
const simFreq = (icao: string, salt: number, base: number, taken: string[]): Freq => {
  let h = salt * 97
  for (const c of icao) h = (h * 31 + c.charCodeAt(0)) >>> 0
  let mhz = ''
  do { mhz = (base + (h++ % 60) * 0.05).toFixed(2).replace(/0$/, '') } while (taken.includes(mhz))
  return { mhz, origin: 'simulated' }
}

export function parseAirport(a: any): Airport {
  const us = a.country === 'US'
  const notes: string[] = []
  const v = /^(\d+)([EW])$/.exec(a.magdec ?? '')
  if (!v && a.magdec !== '0') notes.push('Magnetic variation is missing in the source: 0° is used.')
  const magVar = v ? +v[1] * (v[2] === 'E' ? 1 : -1) : 0
  let runways: RunwayEnd[] = (a.runways ?? []).flatMap((r: any) => {
    const m = /^(\d{2})([LRC]?)\/(\d{2})([LRC]?)$/.exec(r.id)
    const len = parseInt(r.dimension)
    if (!m || !(len >= 1500)) return []
    const low = typeof r.alignment === 'number' ? r.alignment : (+m[1] * 10 + magVar + 360) % 360
    // FAA runway numbers below 10 are said with one digit in the United States.
    const id = (n: string, s: string) => (us ? n.replace(/^0/, '') : n) + s
    return [{ id: id(m[1], m[2]), headingTrue: low, lengthFt: len }, { id: id(m[3], m[4]), headingTrue: (low + 180) % 360, lengthFt: len }]
  })
  let runwayOrigin: Airport['runwayOrigin'] = 'official'
  if (!runways.length) {
    runwayOrigin = 'simulated'
    runways = [{ id: '18', headingTrue: 180, lengthFt: 5000 }, { id: '36', headingTrue: 0, lengthFt: 5000 }]
    notes.push('No runway data in the source: runway 18/36 is simulated.')
  }
  const list = String(a.freqs ?? '').split(';').map((x) => x.split(','))
  const pick = (re: RegExp) => list.find(([k, f]) => re.test(k ?? '') && validMhz(f))?.[1]
  const official = (f?: string): Freq | null => (f ? { mhz: f.replace(/(\.\d+?)0+$/, '$1'), origin: 'official' } : null)
  const tower = official(pick(/^(LCL|TWR)/)), atis = official(pick(/ATIS/))
  const taken = [tower?.mhz, atis?.mhz].filter(Boolean) as string[]
  const icao: string = a.icaoId
  const add = (f: Freq) => { taken.push(f.mhz); return f }
  const freqs = {
    tower: tower ?? add(simFreq(icao, 1, 118.1, taken)),
    atis: atis ?? add(simFreq(icao, 2, 126, taken)),
    ground: add({ mhz: ['121.7', '121.8', '121.9'][icao.charCodeAt(3) % 3], origin: 'simulated' }),
    departure: add(simFreq(icao, 3, 123.7, taken)),
    approach: add(simFreq(icao, 4, 119, taken)),
  }
  const towered = a.tower === 'T'
  if (!towered) notes.push('This airport has no control tower in the source: Tower and Ground are simulated.')
  if (!us) notes.push('Outside the United States: the simulator still uses FAA phraseology, not local rules.')
  notes.push('Ground, Departure and Approach frequencies and all taxi routes are simulated.')
  return {
    icao, iata: /^[A-Z]{3}$/.test(a.iataId ?? '') ? a.iataId : '', name: title(String(a.name).split('/').pop()!.trim()), radioName: RADIO_NAMES[icao] ?? radioNameOf(a.name),
    place: [title(String(a.name).split('/')[0]), a.state, a.country].filter((x) => x && x !== '-').join(', '),
    lat: a.lat, lon: a.lon, elevFt: Math.round((a.elev ?? 0) * 3.28084), magVar, fictional: false, towered, runways, runwayOrigin, freqs, notes,
  }
}

export interface AirportProvider { readonly name: string; get(icao: string): Promise<Airport | null> }
const cache = new Map<string, Airport>()
export const aviationWeatherAirports: AirportProvider = {
  name: 'AviationWeather.gov (FAA data)',
  async get(icao) {
    const f = FICTIONAL.find((x) => x.icao === icao) ?? cache.get(icao)
    if (f) return f
    const r = await fetch(`/wx/api/data/airport?ids=${encodeURIComponent(icao)}&format=json`, { signal: AbortSignal.timeout(20_000) })
    if (r.status === 204) return null
    if (!r.ok) throw new Error(`Airport data: HTTP ${r.status}`)
    const j = await r.json()
    if (!j?.[0]) return null
    const a = parseAirport(j[0])
    cache.set(icao, a)
    return a
  },
}

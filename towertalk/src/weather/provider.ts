import { categoryOf, type Cloud, type TafPeriod, type Weather } from './types'

/** Swap this for another source (own backend, other agency) without touching the UI. */
export interface WeatherProvider {
  readonly name: string
  fetch(icaos: string[], signal?: AbortSignal): Promise<Record<string, Weather | null>>
}

const COVERS = ['FEW', 'SCT', 'BKN', 'OVC', 'OVX']
/** The API sends numbers, "10+" or "6+". */
export const parseVis = (v: unknown): number => {
  const n = parseFloat(String(v))
  return Number.isFinite(n) ? n : 10
}
const parseClouds = (cs: any[] = [], vertVis?: number | null): Cloud[] => {
  const out = cs.filter((c) => COVERS.includes(c.cover) && c.base != null).map((c) => ({ cover: c.cover, base: c.base }) as Cloud)
  if (!out.length && vertVis != null) out.push({ cover: 'OVX', base: vertVis * (vertVis < 50 ? 100 : 1) })
  return out
}
const wind = (d: unknown) => (typeof d === 'number' ? d : null)

export function parseMetar(m: any, taf?: any): Weather {
  const clouds = parseClouds(m.clouds, m.vertVis)
  const visSm = parseVis(m.visib)
  const a = /\bA(\d{4})\b/.exec(m.rawOb ?? '')
  const periods: TafPeriod[] | undefined = taf?.fcsts?.map((f: any) => {
    const c = parseClouds(f.clouds, f.vertVis)
    const v = parseVis(f.visib)
    return { from: f.timeFrom * 1000, to: f.timeTo * 1000, change: f.fcstChange ?? undefined, windDir: wind(f.wdir), windKt: f.wspd ?? 0, gustKt: f.wgst ?? undefined, visSm: v, clouds: c, wx: f.wxString ?? '', category: categoryOf(v, c) }
  })
  return {
    source: 'real', station: m.icaoId,
    windDir: wind(m.wdir), windKt: m.wspd ?? 0, gustKt: m.wgst ?? undefined,
    visSm, clouds, tempC: m.temp ?? 15, dewC: m.dewp ?? 5,
    altimInHg: a ? +a[1] / 100 : Math.round(((m.altim ?? 1013.25) / 33.8639) * 100) / 100,
    wx: m.wxString ?? '', category: categoryOf(visSm, clouds),
    observed: new Date(m.obsTime * 1000).toISOString(),
    rawMetar: m.rawOb, rawTaf: taf?.rawTAF, taf: periods,
  }
}

async function getJson(path: string, signal?: AbortSignal): Promise<any[]> {
  const r = await fetch(`/wx/api/data/${path}`, { signal: signal ?? AbortSignal.timeout(20_000) })
  if (r.status === 204) return []
  if (!r.ok) throw new Error(`AviationWeather.gov answered HTTP ${r.status}`)
  const j = await r.json()
  return Array.isArray(j) ? j : []
}

export const aviationWeather: WeatherProvider = {
  name: 'AviationWeather.gov (NOAA/NWS)',
  async fetch(icaos, signal) {
    const ids = [...new Set(icaos)].join(',')
    // A missing TAF is normal (small airports): the METAR alone is enough.
    const [metars, tafs] = await Promise.all([getJson(`metar?ids=${ids}&format=json`, signal), getJson(`taf?ids=${ids}&format=json`, signal).catch(() => [])])
    return Object.fromEntries(icaos.map((i) => {
      const m = metars.find((x) => x.icaoId === i)
      return [i, m ? parseMetar(m, tafs.find((x) => x.icaoId === i)) : null]
    }))
  },
}

/** The period in force at a given time; the worst one wins when several overlap (TEMPO, PROB). */
export function tafAt(w: Weather, at: number): TafPeriod | null {
  const order = ['VFR', 'MVFR', 'IFR', 'LIFR']
  const now = (w.taf ?? []).filter((p) => p.from <= at && at < p.to)
  return now.length ? now.reduce((a, b) => (order.indexOf(b.category) > order.indexOf(a.category) ? b : a)) : null
}

export const customWeather = (station: string, p: Partial<Weather> = {}): Weather => {
  const w = { windDir: 200, windKt: 8, visSm: 10, clouds: [{ cover: 'SCT', base: 4500 }] as Cloud[], tempC: 18, dewC: 9, altimInHg: 29.92, wx: '', ...p }
  return { source: 'custom', station, observed: new Date().toISOString(), ...w, category: categoryOf(w.visSm, w.clouds) }
}

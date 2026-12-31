import type { Airport, RunwayEnd } from '../airports/types'
import { tafAt } from '../weather/provider'
import { ceilingOf, type Weather } from '../weather/types'
import type { Aircraft } from './aircraft'
import { angleDiff, bearing, distanceNm, norm360 } from './geo'

export interface FlightPlan {
  dep: Airport
  arr: Airport
  aircraft: Aircraft
  callsign: string
  rules: 'VFR'
  depWx: Weather
  arrWx: Weather
  /** 'real' follows the sun at the airport. */
  light: 'real' | 'day' | 'dusk' | 'night'
}

export const windOn = (w: Pick<Weather, 'windDir' | 'windKt' | 'gustKt'>, r: RunwayEnd) => {
  const a = w.windDir == null ? 90 : angleDiff(r.headingTrue, w.windDir)
  const kt = Math.max(w.windKt, w.gustKt ?? 0)
  return { head: Math.round(w.windKt * Math.cos((a * Math.PI) / 180)), cross: Math.round(Math.abs(kt * Math.sin((a * Math.PI) / 180))) }
}

/** Into the wind; when wind is light or variable, the longest runway. */
export function pickRunway(a: Airport, w: Weather): RunwayEnd {
  const light = w.windKt < 4 || w.windDir == null
  return [...a.runways].sort((x, y) => (light ? 0 : windOn(w, y).head - windOn(w, x).head) || y.lengthFt - x.lengthFt)[0]
}

export const LOCAL_NM = 30
export const LOCAL_COURSE = 180
export const routeOf = (dep: Airport, arr: Airport) => {
  const local = dep.icao === arr.icao
  return { local, nm: local ? LOCAL_NM : distanceNm(dep, arr), courseTrue: local ? LOCAL_COURSE : bearing(dep, arr) }
}

/**
 * Cruise altitude (feet MSL): above 3,000 ft AGL VFR flights use odd/even thousands + 500 by
 * magnetic course (14 CFR 91.159), and at least 500 ft stay clear below a ceiling (91.155).
 */
export function cruiseAltitude(dep: Airport, arr: Airport, depWx: Weather, arrWx: Weather) {
  const { nm, courseTrue } = routeOf(dep, arr)
  const ground = Math.max(dep.elevFt, arr.elevFt)
  const caps = [[dep, depWx], [arr, arrWx]].flatMap(([a, w]) => { const c = ceilingOf((w as Weather).clouds); return c == null ? [] : [(a as Airport).elevFt + c - 500] })
  const cap = Math.min(...caps, ground + (nm < 40 ? 4000 : nm < 120 ? 6500 : 9000))
  const east = norm360(courseTrue - dep.magVar) < 180
  let alt = 0
  for (let a = 1500; a <= cap; a += 1000) if (a - ground > 3000 && (Math.floor(a / 1000) % 2 === 1) === east) alt = a
  return alt || Math.max(Math.floor(Math.min(cap, ground + 2900) / 500) * 500, Math.ceil((ground + 500) / 100) * 100)
}

export interface Assessment { level: 'go' | 'caution' | 'nogo'; reasons: string[]; etaMin: number }

/** The go / no-go picture before departure. */
export function assess(p: FlightPlan, now = Date.now()): Assessment {
  const { nm, local } = routeOf(p.dep, p.arr)
  const etaMin = Math.round((nm / p.aircraft.cruiseKt) * 60 + 12)
  const stop: string[] = []
  const warn: string[] = []
  if (!local && nm < 8) stop.push('The airports are less than 8 NM apart: too close for a complete session with Departure and Approach.')
  if (nm > p.aircraft.rangeNm) stop.push(`The route is ${Math.round(nm)} NM, longer than the simulated range of the ${p.aircraft.name} (${p.aircraft.rangeNm} NM).`)
  else if (nm > p.aircraft.rangeNm * 0.8) warn.push('The route uses more than 80% of the range: a fuel stop would be wise.')
  const each: [string, Airport, Weather][] = [['Departure', p.dep, p.depWx], ...(local ? [] : [['Destination', p.arr, p.arrWx] as [string, Airport, Weather]])]
  for (const [what, a, w] of each) {
    const c = ceilingOf(w.clouds)
    const facts = `ceiling ${c == null ? 'none' : `${c} ft`}, visibility ${w.visSm} SM`
    if (w.category === 'IFR' || w.category === 'LIFR') stop.push(`${what} ${a.icao} is ${w.category} (${facts}): below basic VFR minimums of 1,000 ft and 3 SM at a controlled airport (14 CFR 91.155).`)
    else if (w.category === 'MVFR') warn.push(`${what} ${a.icao} is marginal VFR (${facts}).`)
    if (/TS/.test(w.wx)) stop.push(`Thunderstorms reported at ${a.icao}.`)
    if (/FZ|(^|\s)[+-]?(PL|IC)/.test(w.wx)) stop.push(`Freezing precipitation reported at ${a.icao}: not for a light aircraft.`)
    const x = windOn(w, pickRunway(a, w)).cross
    if (x > p.aircraft.maxCrosswindKt) stop.push(`Crosswind at ${a.icao} is about ${x} kt, above the simulated limit of ${p.aircraft.maxCrosswindKt} kt.`)
    else if ((w.gustKt ?? 0) >= 20 || x > p.aircraft.maxCrosswindKt * 0.7) warn.push(`Gusty or crosswind conditions at ${a.icao} (crosswind about ${x} kt).`)
    const age = (now - Date.parse(w.observed)) / 6e4
    if (w.source === 'real' && age > 90) warn.push(`The ${a.icao} METAR is ${Math.round(age)} minutes old.`)
  }
  const f = tafAt(p.arrWx, now + etaMin * 6e4)
  if (f && (f.category === 'IFR' || f.category === 'LIFR')) stop.push(`The ${p.arr.icao} TAF forecasts ${f.category} around your arrival.`)
  else if (f?.category === 'MVFR' && p.arrWx.category === 'VFR') warn.push(`The ${p.arr.icao} TAF forecasts marginal VFR around your arrival.`)
  return { level: stop.length ? 'nogo' : warn.length ? 'caution' : 'go', reasons: [...stop, ...warn], etaMin }
}

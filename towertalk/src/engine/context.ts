import { compass, DIR_IT, norm360, angleDiff } from '../sim/geo'
import { cruiseAltitude, pickRunway, routeOf, type FlightPlan } from '../sim/planning'
import type { Airport, RunwayEnd } from '../airports/types'
import { ceilingOf, type Weather } from '../weather/types'
import { LETTERS, sayAltitude, sayCallsign, sayDigits, sayFreq, sayLetters, sayRunway } from './phonetics'
import type { SimContext } from './types'

/** Small seeded generator: the same seed always gives the same session. */
export function rng(seed: number) {
  let a = seed >>> 0
  return () => {
    a = (a + 0x6d2b79f5) >>> 0
    let t = Math.imul(a ^ (a >>> 15), 1 | a)
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296
  }
}

const pad = (n: number, l = 2) => String(n).padStart(l, '0')

/** Reports give true wind; ATIS and Tower speak it in magnetic. */
export function sayWind(w: Weather, a: Airport) {
  if (w.windKt < 3) return 'calm'
  const gust = w.gustKt ? `, gusts ${sayDigits(w.gustKt)}` : ''
  if (w.windDir == null) return `variable at ${sayDigits(w.windKt)}${gust}`
  const mag = Math.round(norm360(w.windDir - a.magVar) / 10) * 10 || 360
  return `${sayDigits(pad(mag, 3))} at ${sayDigits(w.windKt)}${gust}`
}

const COVER = { FEW: 'few clouds at', SCT: 'scattered', BKN: 'broken', OVC: 'overcast', OVX: 'indefinite ceiling' }
function saySky(w: Weather) {
  if (!w.clouds.length) return 'sky clear'
  const ceil = ceilingOf(w.clouds)
  return w.clouds.map((c) => {
    const h = sayAltitude(Math.max(100, c.base))
    if (c.cover === 'FEW') return `few clouds at ${h}`
    return `${c.base === ceil ? 'ceiling ' : ''}${h} ${COVER[c.cover]}`
  }).join(', ')
}
const WX: [RegExp, string][] = [[/TS/, 'thunderstorm'], [/FZ/, 'freezing precipitation'], [/SN/, 'snow'], [/SH/, 'showers'], [/RA/, 'rain'], [/DZ/, 'drizzle'], [/FG/, 'fog'], [/BR/, 'mist'], [/HZ/, 'haze'], [/FU/, 'smoke']]
export const sayWx = (wx: string) => WX.filter(([r]) => r.test(wx)).map(([, s]) => s).join(', ')
const sayVis = (v: number) => (v >= 10 ? 'one zero' : v < 1 ? 'less than one' : sayDigits(Math.floor(v)))

export function atisText(a: Airport, w: Weather, rwy: RunwayEnd, letter: string) {
  const t = new Date(w.observed)
  const wx = sayWx(w.wx)
  return [
    `${a.radioName} airport information ${LETTERS[letter]}`,
    `${sayDigits(pad(t.getUTCHours()) + pad(t.getUTCMinutes()))} Zulu`,
    `Wind ${sayWind(w, a)}`, `Visibility ${sayVis(w.visSm)}`, wx, saySky(w),
    `Temperature ${sayDigits(Math.round(w.tempC))}, dew point ${sayDigits(Math.round(w.dewC))}`,
    `Altimeter ${sayDigits(altim(w))}`,
    `Landing and departing runway ${sayRunway(rwy.id)}`,
    `Advise on initial contact you have information ${LETTERS[letter]}`,
  ].filter(Boolean).map((s) => s[0].toUpperCase() + s.slice(1)).join('. ') + '.'
}
const altim = (w: Weather) => w.altimInHg.toFixed(2).replace('.', '')

export interface SessionData {
  ctx: SimContext
  depRunway: RunwayEnd
  arrRunway: RunwayEnd
  routeNm: number
  courseTrue: number
  local: boolean
  outNm: number
  arrNm: number
  twrNm: number
  cruiseFt: number
  passFt: number
}

export function buildSession(p: FlightPlan, seed: number): SessionData {
  const rand = rng(seed)
  const { local, nm, courseTrue } = routeOf(p.dep, p.arr)
  const depRunway = pickRunway(p.dep, p.depWx)
  const arrRunway = pickRunway(p.arr, p.arrWx)
  const total = Math.round(nm)
  const outNm = Math.max(1, Math.min(4, Math.round(total * 0.25)))
  const arrNm = Math.max(3, Math.min(10, Math.round(total * 0.6)))
  const twrNm = Math.max(2, Math.min(5, arrNm - 1))
  const cruiseFt = cruiseAltitude(p.dep, p.arr, p.depWx, p.arrWx)
  const base = Math.ceil(p.dep.elevFt / 100) * 100
  const passFt = cruiseFt - base >= 1500 ? base + 1000 : base + Math.max(200, Math.floor((cruiseFt - base) / 200) * 100)
  // In a local flight you come back from the side you left to.
  const posIn = compass(local ? courseTrue : norm360(courseTrue + 180))
  const dirOut = compass(courseTrue)
  const fromBearing = local ? courseTrue : norm360(courseTrue + 180)
  const side = angleDiff(arrRunway.headingTrue, fromBearing)
  // The pattern is on the side you come from: left of the runway heading means left traffic.
  const leftPattern = side <= 0
  const letters = 'ABCDEFGHKLMNPRSTUVWY'
  const depAtis = p.dep.fictional ? 'A' : letters[Math.floor(rand() * letters.length)]
  const arrAtis = local || p.arr.fictional ? letters[(letters.indexOf(depAtis) + 1) % letters.length] : letters[Math.floor(rand() * letters.length)]
  let squawk = ''
  do squawk = Array.from({ length: 4 }, () => Math.floor(rand() * 8)).join('')
  while (/^(7[567]00|1200|0000|7777|.*00)$/.test(squawk))
  const trafficAlt = Math.max(Math.round((cruiseFt - 700) / 100) * 100, base + 500)
  const hasCross = !!p.dep.crossing
  const luaw = rand() < 0.35

  const v: Record<string, string> = {
    cs: p.callsign.toUpperCase(), depName: p.dep.radioName, arrName: p.arr.radioName,
    depRwy: depRunway.id, arrRwy: arrRunway.id, crossRwy: p.dep.crossing ?? '',
    depAtis, arrAtis, depAltim: altim(p.depWx), arrAltim: altim(p.arrWx),
    atisFreq: p.dep.freqs.atis.mhz, gndFreq: p.dep.freqs.ground.mhz, twrFreq: p.dep.freqs.tower.mhz, depFreq: p.dep.freqs.departure.mhz,
    arrAtisFreq: p.arr.freqs.atis.mhz, appFreq: p.arr.freqs.approach.mhz, arrTwrFreq: p.arr.freqs.tower.mhz, arrGndFreq: p.arr.freqs.ground.mhz,
    taxiRoute: 'A', exitTwy: 'C', arrRoute: 'C A', squawk,
    passAlt: String(passFt), cruiseAlt: String(cruiseFt), trafficAlt: String(trafficAlt),
    outNm: String(outNm), arrNm: String(arrNm), twrNm: String(twrNm), dirOut, posIn,
  }
  const s: Record<string, string> = {
    csFull: sayCallsign(v.cs, p.aircraft.telephony), csShort: sayCallsign(v.cs, p.aircraft.telephony, true),
    depRwy: sayRunway(v.depRwy), arrRwy: sayRunway(v.arrRwy), crossRwy: sayRunway(v.crossRwy),
    depAtis: LETTERS[depAtis], arrAtis: LETTERS[arrAtis], depAltim: sayDigits(v.depAltim), arrAltim: sayDigits(v.arrAltim),
    depWind: sayWind(p.depWx, p.dep), arrWind: sayWind(p.arrWx, p.arr),
    depAtisText: atisText(p.dep, p.depWx, depRunway, depAtis), arrAtisText: atisText(p.arr, p.arrWx, arrRunway, arrAtis),
    taxiRoute: sayLetters('A'), exitTwy: LETTERS.C, arrRoute: sayLetters('CA'), squawk: sayDigits(squawk),
    passAlt: sayAltitude(passFt), cruiseAlt: sayAltitude(cruiseFt), trafficAlt: sayAltitude(trafficAlt),
    outNm: sayDigits(outNm), arrNm: sayDigits(arrNm), twrNm: sayDigits(twrNm),
    dirOutIt: DIR_IT[dirOut], posInIt: DIR_IT[posIn], side: leftPattern ? 'left' : 'right', sideIt: leftPattern ? 'sinistro' : 'destro',
    destSay: local ? 'the practice area' : p.arr.radioName,
  }
  for (const k of ['depFreq', 'appFreq', 'arrTwrFreq', 'arrGndFreq', 'gndFreq', 'twrFreq']) s[k] = sayFreq(v[k])
  return {
    ctx: { v, s, flags: { hasCross, luaw, leftPattern, local } },
    depRunway, arrRunway, routeNm: nm, courseTrue, local, outNm, arrNm, twrNm, cruiseFt, passFt,
  }
}

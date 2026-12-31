import { describe, expect, it } from 'vitest'
import { parseAirport, searchIndex, type IndexRow } from '../src/airports/provider'
import { buildSession } from '../src/engine/context'
import { isValidCallsign, sayAltitude, sayCallsign, sayFreq } from '../src/engine/phonetics'
import { current, isTuned, pilotLine, reduce, stationFreq, type SimState } from '../src/engine/machine'
import { getScenario, SCENARIOS, validateScenario } from '../src/engine/scenario'
import { buildReport } from '../src/engine/scoring'
import { AIRCRAFT } from '../src/sim/aircraft'
import { assess, cruiseAltitude, pickRunway } from '../src/sim/planning'
import { customWeather } from '../src/weather/provider'
import { categoryOf } from '../src/weather/types'
import { advance, FICT, fixtures, goTo, plan, realPlan, say, settle, start, tune } from './helpers'
import rows from '../public/airports.json'

const fly = (s: SimState) => {
  const phases: number[] = []
  s = settle(s)
  for (let i = 0; s.status !== 'complete'; i++) {
    if (i > 60) throw new Error(`stuck at ${current(s).id}`)
    phases.push(current(s).phase)
    const id = current(s).id
    const line = pilotLine(s)
    s = settle(say(s, line))
    if (!s.last!.ok) throw new Error(`${id}: "${line}" -> ${JSON.stringify(s.last!.elements.filter((e) => e.status !== 'ok'))}`)
  }
  return { s, phases }
}

describe('complete sessions', () => {
  const routes: [string, () => ReturnType<typeof plan>][] = [
    ['Metro local', () => plan()], ['KTEB to KACY', realPlan],
    ['Metro to Lakeside', () => plan({ arr: FICT[1] })], ['Lakeside to Metro', () => plan({ dep: FICT[1], callsign: 'N7AB', aircraft: AIRCRAFT[2] })],
  ]
  it.each(routes)('%s: every model phrase is accepted, 40 seeds', (_, p) => {
    for (let seed = 0; seed < 40; seed++) {
      const { s, phases } = fly(start(p(), seed))
      expect([...new Set(phases)]).toEqual([1, 2, 3, 4, 5, 6, 7, 8, 9])
      expect(phases).toEqual([...phases].sort((a, b) => a - b))
      expect(buildReport(s).score).toBe(100)
    }
  })
  it('works for every wind direction and many call signs', () => {
    for (let d = 0; d < 360; d += 30) for (const cs of ['N1A', 'N12345', 'N22RB', 'N999LF', 'N4C', 'N31AA']) {
      if (!isValidCallsign(cs)) continue
      const w = customWeather('X', { windDir: d, windKt: 12, gustKt: 18 })
      fly(start({ ...realPlan(), depWx: w, arrWx: w, callsign: cs }, d))
      fly(start(plan({ depWx: w, arrWx: w, callsign: cs, arr: FICT[1] }), d))
    }
  })
  it('the first HUD phrase is the one in the brief', () => {
    const s = settle(say(settle(start()), pilotLine(settle(start()))))
    expect(pilotLine(s)).toBe('Metro Ground, Cessna One Two Three Mike Bravo, at the general aviation ramp, with information Alpha, ready to taxi for VFR departure.')
  })
  it('errors keep you in the step, then a correct answer moves on', () => {
    let s = settle(start())
    s = settle(say(s, pilotLine(s)))
    const i = s.index
    s = settle(say(s, 'hello')); s = settle(say(s, 'Metro Ground, ready to taxi'))
    expect(s.index).toBe(i); expect(s.failures).toBe(2)
    s = say(s, pilotLine(s))
    expect(s.index).toBe(i + 1)
    expect(s.results.at(-1)).toMatchObject({ attempts: 3, score: 50 })
    expect(buildReport(s).review[0].errors.length).toBeGreaterThan(0)
  })
  it('wrong frequency: nobody answers', () => {
    let s = settle(start())
    while (current(s).station !== 'tower') s = settle(say(s, pilotLine(s)))
    expect(isTuned(s)).toBe(false)
    const r = reduce(s, { type: 'TRANSMIT', alternatives: [pilotLine(s)] })
    expect(r.index).toBe(s.index); expect(r.last!.wrongFreq).toBe('121.9'); expect(r.log.at(-1)!.who).toBe('system')
    expect(s.standby).toBe(stationFreq(s))
    expect(say(tune(r), pilotLine(r)).index).toBe(s.index + 1)
  })
  it('advanced does not preset the frequency', () => {
    let s = settle(start(plan(), 1, 'advanced'))
    while (current(s).station !== 'departure') s = settle(say(s, pilotLine(s)))
    expect(s.standby).not.toBe(stationFreq(s))
  })
  it('reset gives the same clean session', () => expect(start(plan(), 9)).toEqual(start(plan(), 9)))
  it('a movement without its clearance is impossible', () => {
    const sc = structuredClone(getScenario('vfr-full'))
    sc.steps = sc.steps.filter((x) => x.id !== 'land')
    expect(validateScenario(sc, buildSession(plan(), 1).ctx).join()).toContain('needs clearance "land"')
  })
  it.each(SCENARIOS.map((s) => [s.id, s] as const))('scenario file %s is valid', (_, sc) => {
    for (let seed = 0; seed < 12; seed++) for (const p of [plan(), realPlan()]) expect(validateScenario(sc, buildSession(p, seed).ctx)).toEqual([])
  })
})

describe('planning', () => {
  it('reads official data and marks simulated values', () => {
    const { dep, arr } = realPlan()
    expect(dep).toMatchObject({ radioName: 'Teterboro', magVar: -12, freqs: { tower: { mhz: '119.5', origin: 'official' }, atis: { mhz: '132.85', origin: 'official' }, ground: { origin: 'simulated' } } })
    expect(arr).toMatchObject({ radioName: 'Atlantic City', freqs: { tower: { mhz: '120.3', origin: 'official' } } })
    expect(dep.runways.map((r) => r.id)).toEqual(['1', '19', '6', '24'])
    for (const a of [dep, arr]) expect(new Set(Object.values(a.freqs).map((f) => f.mhz)).size).toBe(5)
  })
  it('lands into the wind', () => expect(pickRunway(realPlan().dep, customWeather('X', { windDir: 190, windKt: 15 })).id).toBe('19'))
  it('stops a VFR departure in IFR weather', () => {
    const low = customWeather('METRO', { visSm: 2, clouds: [{ cover: 'OVC', base: 600 }] })
    expect(assess(plan({ depWx: low })).level).toBe('nogo')
    expect(assess(plan({ depWx: customWeather('M', { windDir: 310, windKt: 28 }) })).reasons.join()).toContain('Crosswind')
    expect(assess(plan()).level).toBe('go')
  })
  it('uses the TAF at arrival time', () => {
    const p = realPlan(), t = p.arrWx.taf!.find((x) => x.category !== 'VFR')!
    expect(t).toBeTruthy()
    const a = assess(p, t.from - 30 * 6e4)
    expect(a.reasons.join()).toContain('TAF')
  })
  it('refuses a route beyond range', () => expect(assess(plan({ dep: realPlan().dep, arr: { ...realPlan().arr, lat: 41.8, lon: 12.2 } })).level).toBe('nogo'))
  it('cruise altitude follows course and ceiling', () => {
    const p = realPlan(), clear = customWeather('X', { clouds: [] })
    expect(cruiseAltitude(p.dep, p.arr, clear, clear) % 2000).toBe(500)
    const low = customWeather('X', { clouds: [{ cover: 'BKN', base: 3700 }] })
    expect(cruiseAltitude(p.dep, p.arr, clear, low)).toBeLessThanOrEqual(3200)
  })
  it('categories', () => {
    expect(categoryOf(10, [])).toBe('VFR'); expect(categoryOf(5, [])).toBe('MVFR'); expect(categoryOf(2, [])).toBe('IFR')
    expect(categoryOf(10, [{ cover: 'OVC', base: 400 }])).toBe('LIFR'); expect(categoryOf(10, [{ cover: 'SCT', base: 400 }])).toBe('VFR')
  })
  it('search by ICAO, IATA and name', () => {
    const r = rows as unknown as IndexRow[]
    for (const [q, w] of [['KTEB', 'KTEB'], ['acy', 'KACY'], ['teterboro', 'KTEB'], ['atlantic city', 'KACY'], ['fco', 'LIRF'], ['fiumicino', 'LIRF']]) expect(searchIndex(r, q)[0][0]).toBe(w)
  })
  it('phonetics', () => {
    expect(sayAltitude(10500)).toBe('one zero thousand five hundred'); expect(sayFreq('121.90')).toBe('one two one point niner')
    expect(sayCallsign('N123MB', 'Cessna', true)).toBe('Cessna Three Mike Bravo')
    expect(['N123MB', 'N1', 'N0AB', 'N12IO', 'N123456', 'N12345'].map(isValidCallsign)).toEqual([true, false, false, false, false, true])
  })
  it('fixtures are real', () => expect(fixtures.airports.length).toBe(7))
})

it('TUNE goes to the right station even when standby holds something else', () => {
  let s = goTo(start(), 'tower-call-x')
  s = reduce({ ...s, tuned: '121.7', standby: '134.0' }, { type: 'TUNE' })
  expect([+s.tuned, +s.standby]).toEqual([+stationFreq(s), 121.7])
  expect(reduce(s, { type: 'TUNE' })).toBe(s)
})

it('the model phrase is accepted on every call at every side runway (31L "left at Alpha")', () => {
  const dep = parseAirport((fixtures.airports as any[]).find((a) => a.icaoId === 'KJFK'))
  for (const r of dep.runways) for (let seed = 0; seed < 12; seed++) {
    for (const p of [{ dep: { ...dep, runways: [r] } }, { arr: { ...dep, runways: [r] } }]) {
      let s = settle(start({ ...realPlan(), ...p }, seed))
      while (s.status !== 'complete') s = advance(s)
    }
  }
})

import { describe, expect, it } from 'vitest'
import { safeVariants } from '../src/ai/coach'
import { buildSession } from '../src/engine/context'
import { current, currentLeg, pilotLine, reduce } from '../src/engine/machine'
import { Flight, RAMP } from '../src/sim/flight'
import { customWeather } from '../src/weather/provider'
import { rankVoice } from '../src/speech/webTts'
import { FICT, goTo, plan, realPlan, say, start } from './helpers'

const flyAll = (p: ReturnType<typeof plan>, seed: number) => {
  const d = buildSession(p, seed), f = new Flight(p, d)
  let s = start(p, seed), total = 0
  const seen: Record<string, typeof f.p> = {}
  while (s.status !== 'complete') {
    if (s.status === 'leg') {
      const leg = currentLeg(s)!
      let ok = false, t = 0
      f.start(leg, () => (ok = true))
      while (!ok) {
        f.step(1 / 30); t += 1 / 30
        if (t > 120) throw new Error(`${leg} never ends: ${JSON.stringify(f.p)}`)
        expect(Number.isFinite(f.p.x + f.p.y + f.p.msl + f.p.hdg)).toBe(true)
      }
      total += t
      expect(t, leg).toBeLessThan(65)
      for (let i = 0; i < 60; i++) f.step(1 / 30)
      seen[leg] = { ...f.p }
      s = reduce(s, { type: 'LEG_DONE' })
    } else if (s.status === 'atc') s = reduce(s, { type: 'ATC_DONE' })
    else { for (let i = 0; i < 300; i++) f.step(1 / 30); s = say(s, pilotLine(s)) }
  }
  return { f, seen, total }
}

describe('aircraft movement', () => {
  const winds = [0, 45, 90, 135, 180, 225, 270, 315]
  it.each(winds)('ramp to ramp with wind from %i, pilot thinking 10 s each time', (d) => {
    const w = customWeather('X', { windDir: d, windKt: 10 })
    for (const p of [plan({ depWx: w, arrWx: w }), { ...realPlan(), depWx: w, arrWx: w }, plan({ depWx: w, arrWx: w, dep: FICT[1] })]) {
      const { f, seen, total } = flyAll(p, d)
      const hold = seen.taxiToHold ?? seen.crossToHold
      expect(hold.x).toBeGreaterThan(58); expect(hold.agl).toBe(0) // stopped before the runway
      if (seen.taxiToCross) expect(seen.taxiToCross.y).toBeGreaterThan(RAMP.y * 0.5)
      expect(seen.takeoff.agl).toBeGreaterThan(150)
      expect(Math.abs(seen.landing.x)).toBeLessThan(8); expect(seen.landing.agl).toBe(0)
      expect(seen.exit.x).toBeGreaterThan(60)
      expect(Math.hypot(f.p.x - RAMP.x, f.p.y - RAMP.y)).toBeLessThan(25)
      expect(f.p.kt).toBeLessThan(1)
      expect(total).toBeLessThan(300)
    }
  })
  it('a saved flight can be restored', () => {
    const f = new Flight(plan(), buildSession(plan(), 1))
    f.restore(['taxiToCross', 'crossToHold', 'takeoff'])
    expect(f.p.agl).toBeGreaterThan(300)
  })
})
describe('adapters', () => {
  it('suggestions that break the clearance are dropped', () => {
    const s = goTo(start(), 'taxi-cross')
    expect(current(s).id).toBe('taxi-cross')
    expect(safeVariants(s, ['Hold short of runway 31, runway 22 via Alpha, N123MB', 'Crossing runway 31, N123MB'])).toHaveLength(1)
  })
  it('prefers natural American voices', () => {
    const v = (name: string, lang = 'en-US') => rankVoice({ name, lang })
    expect(v('Samantha')).toBeGreaterThan(v('Zarvox')); expect(v('Alice', 'it-IT')).toBe(-1)
  })
})

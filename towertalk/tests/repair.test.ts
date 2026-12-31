import { describe, expect, it } from 'vitest'
import { parseAirport } from '../src/airports/provider'
import { current, pilotLine } from '../src/engine/machine'
import { repair } from '../src/engine/repair'
import { advance, fixtures, goTo, plan, realPlan, say, settle, start } from './helpers'

const jfk = () => {
  const dep = parseAirport((fixtures.airports as any[]).find((a) => a.icaoId === 'KJFK'))
  return { ...realPlan(), dep: { ...dep, runways: dep.runways.filter((r) => r.id === '31L') } }
}
const at = (id: string, text: string, p = plan()) => { const s = goTo(start(p), id); expect(current(s).id).toBe(id); return say(s, text).last! }

describe('recognition noise', () => {
  it('the real transcript from Chrome is accepted', () => {
    const e = at('taxi-direct', 'Runway three in one left taxi B Alpha all the short of Runway three one left the chestnut one two three Mike problem', jfk())
    expect(e.elements.filter((x) => x.status !== 'ok')).toEqual([]); expect(e.ok).toBe(true)
  })
  it.each([
    ['taxi-cross', 'runway to to taxi via alpha whole short of runway tree one says now one two three mike bravo'],
    ['land', 'runway 22 clear to land system 3 mic bravo'],
    ['ground-call', 'Metro ground Tessna one two free Mike Bravo at the general aviation ramp with information alpha ready to taxi for VFR departure'],
  ])('%s: %s', (id, t) => expect(at(id, t).ok).toBe(true))
})
describe('real mistakes are still caught', () => {
  it.each([
    ['Runway three one right taxi via Alpha hold short of runway three one left Cessna one two three Mike Bravo', 'runway'],
    ['Runway one three left taxi via Alpha hold short of runway three one left Cessna one two three Mike Bravo', 'runway'],
    ['Runway three one left taxi via Bravo hold short of runway three one left Cessna one two three Mike Bravo', 'taxiRoute'],
    ['Runway three one left taxi via Alpha Cessna one two three Mike Bravo', 'holdShort'],
    ['Runway three one left taxi via Alpha cross runway three one left Cessna one two three Mike Bravo', 'holdShort'],
    ['Runway three one left taxi via Alpha hold short of runway three one left the chestnut one two four Mike problem', 'callsign'],
    ['Runway three one left taxi via Alpha hold short of runway three one left Cessna one two three Mike Delta', 'callsign'],
    ['Runway three one left taxi via Alpha hold short of runway three one left', 'callsign'],
  ])('%s', (t, type) => {
    const e = at('taxi-direct', t, jfk())
    expect(e.ok).toBe(false); expect(e.elements.find((x) => x.type === type && x.status !== 'ok')).toBeTruthy()
  })
  it('changing any single number, letter or side in any call is never repaired', () => {
    let s = settle(start(jfk())), tried = 0
    const swap: Record<string, string> = { one: 'four', two: 'five', three: 'six', four: 'one', five: 'two', six: 'three', seven: 'eight', eight: 'seven', niner: 'zero', zero: 'niner', left: 'right', right: 'left', alpha: 'delta', bravo: 'echo', charlie: 'golf', mike: 'tango' }
    while (s.status !== 'complete') {
      const line = pilotLine(s), w = line.toLowerCase().replace(/[^a-z ]/g, '').split(' ')
      w.forEach((x, i) => { if (swap[x]) { tried++; const bad = w.map((y, k) => (k === i ? swap[x] : y)).join(' '); expect(repair(bad, line).split(' ')).toContain(swap[x]) } })
      s = advance(s)
    }
    expect(tried).toBeGreaterThan(60)
  })
  it('never adds what was not said', () => {
    expect(repair('roger', 'Runway two two, cleared to land')).toBe('roger')
    expect(repair('', 'Runway two two')).toBe('')
  })
})

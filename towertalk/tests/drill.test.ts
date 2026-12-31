import { expect, it } from 'vitest'
import { checkDrill, drillFacts, mergeDrills, missedCalls, withoutDrill } from '../src/engine/drill'
import { pilotLine } from '../src/engine/machine'
import { realPlan, say, settle, start } from './helpers'

it('every call of a flight can be practiced later, from saved data', () => {
  for (let seed = 0; seed < 10; seed++) {
    let s = settle(start(realPlan(), seed))
    while (s.status !== 'complete') { s = settle(say(s, 'wrong answer')); s = settle(say(s, pilotLine(s))) }
    const list = JSON.parse(JSON.stringify(missedCalls(s)))
    expect(list).toHaveLength(s.steps.length)
    for (const d of list) {
      expect(checkDrill(d, [d.expected]).ok, d.expected).toBe(true)
      expect(checkDrill(d, ['roger']).ok).toBe(false)
    }
    const call = list.find((d: { stepId: string }) => d.stepId === 'approach-call')
    expect(drillFacts(call).map((f) => f.value).join()).toMatch(/Atlantic City Approach.*miles north.*thousand.*information/)
    expect(mergeDrills(list, list)).toHaveLength(list.length)
    expect(withoutDrill(list, list[0])).toHaveLength(list.length - 1)
    expect(mergeDrills([{ ...list[0], scenario: 'gone' }], [])).toEqual([])
  }
})
it('keeps the controller words before your mistake, and nothing after a clean flight', () => {
  let s = settle(start())
  while (s.status !== 'complete') { if (s.steps[s.index].id === 'land') s = settle(say(s, 'roger')); s = settle(say(s, pilotLine(s))) }
  const m = missedCalls(s)
  expect(m.map((d) => d.stepId)).toEqual(['land'])
  expect(m[0].atc).toContain('cleared to land'); expect(m[0].short).toBe(true)
})

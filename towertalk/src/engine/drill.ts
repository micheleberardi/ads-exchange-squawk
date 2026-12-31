import { evaluate } from './evaluate'
import type { SimState } from './machine'
import { getScenario } from './scenario'
import type { Evaluation, SimContext } from './types'

/** One missed call, with everything needed to practice it outside the flight. */
export interface DrillItem { scenario: string; stepId: string; ctx: SimContext; short: boolean; atc: string; expected: string }

export const drillStep = (d: DrillItem) => getScenario(d.scenario).steps.find((s) => s.id === d.stepId)
const same = (a: DrillItem, b: DrillItem) => a.stepId === b.stepId && a.expected === b.expected

/** The calls of a finished flight that did not score 100. */
export const missedCalls = (s: SimState): DrillItem[] =>
  s.results.filter((r) => r.score < 100).map((r) => ({
    scenario: s.scenario.id, stepId: r.stepId, ctx: s.ctx, expected: r.expected,
    // The short call sign is right only if the controller had already used it.
    short: r.expected.includes(s.ctx.s.csShort) && !r.expected.includes(s.ctx.s.csFull),
    atc: s.steps.find((x) => x.id === r.stepId)?.atc ? s.log.find((l) => l.who === 'atc' && l.stepId === r.stepId)?.text ?? '' : '',
  }))

/** Newest first, no repeats, at most 40; drops calls whose scenario no longer exists. */
export const mergeDrills = (add: DrillItem[], old: DrillItem[]) =>
  [...add, ...old].filter((d, i, all) => all.findIndex((x) => same(x, d)) === i)
    .filter((d) => { try { return !!drillStep(d) } catch { return false } }).slice(0, 40)
export const withoutDrill = (list: DrillItem[], d: DrillItem) => list.filter((x) => !same(x, d))

export function checkDrill(d: DrillItem, said: string[]): Evaluation {
  const step = drillStep(d)!
  return evaluate(said, d.ctx, { requires: step.requires, forbids: step.forbids, shortCallsignAllowed: d.short, onAir: false, model: d.expected })
}

/** The flight details a call needs (who, where, how high), without giving away the wording. */
export const drillFacts = (d: DrillItem) =>
  checkDrill(d, ['-- none --']).elements
    .filter((e) => ['station', 'callsign', 'runway', 'holdShort', 'information', 'altitude', 'position'].includes(e.type))
    .map((e) => ({ label: e.label, value: e.type === 'holdShort' ? e.expected.replace('hold short of ', 'before ') : e.expected }))

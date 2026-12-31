import vfr from '../scenarios/vfr-full.json'
import ifr from '../scenarios/ifr-clearance.json'
import { lexicon } from './evaluate'
import type { Scenario, SimContext, StationId, StepSpec } from './types'

export const SCENARIOS = [vfr, ifr] as unknown as Scenario[]
export const getScenario = (id: string) => {
  const s = SCENARIOS.find((x) => x.id === id)
  if (!s) throw new Error(`Unknown scenario ${id}`)
  return s
}

export const FREQ_KEY: Record<StationId, string> = {
  atis: 'atisFreq', ground: 'gndFreq', tower: 'twrFreq', departure: 'depFreq', clearance: 'gndFreq',
  arrAtis: 'arrAtisFreq', approach: 'appFreq', arrTower: 'arrTwrFreq', arrGround: 'arrGndFreq',
}

export const applies = (s: StepSpec, ctx: SimContext) => (s.when ?? []).every((w) => (w[0] === '!' ? !ctx.flags[w.slice(1)] : ctx.flags[w]))

export function render(tpl: string, ctx: SimContext, extra: Record<string, string> = {}): string {
  const out = tpl.replace(/\{(\w+)\}/g, (_, k) => {
    const x = extra[k] ?? ctx.s[k] ?? ctx.v[k]
    if (x == null) throw new Error(`Scenario uses unknown value {${k}}`)
    return x
  })
  return out[0].toUpperCase() + out.slice(1)
}

/** Catches mistakes in scenario files: unknown keys, concepts, or a movement nobody cleared. */
export function validateScenario(sc: Scenario, ctx: SimContext): string[] {
  const errs: string[] = []
  const granted = new Set<string>()
  const steps = sc.steps.filter((s) => applies(s, ctx))
  for (const s of steps) {
    const at = `${sc.id}/${s.id}`
    for (const t of [...(s.atc ?? []), s.pilot, s.pilotIt]) {
      try { render(t, ctx, { csAtc: 'x', csPilot: 'x' }) } catch (e) { errs.push(`${at}: ${(e as Error).message}`) }
    }
    if (s.kind !== 'call' && !s.atc?.length) errs.push(`${at}: nothing to read back`)
    if (!sc.phases[s.phase - 1]) errs.push(`${at}: phase ${s.phase} is not defined`)
    for (const r of s.requires) {
      if (r.type === 'concept' ? !lexicon[r.key!] : r.type !== 'callsign' && !ctx.v[r.key!]) errs.push(`${at}: ${r.type} "${r.key}" is unknown`)
      if (r.key2 && r.type === 'position' && !ctx.v[r.key2]) errs.push(`${at}: "${r.key2}" is unknown`)
    }
    for (const f of s.forbids ?? []) if (!lexicon[f]) errs.push(`${at}: concept "${f}" is unknown`)
    for (const need of s.leg ? sc.legNeeds[s.leg] ?? [] : []) if (!clearedFor(need, granted)) errs.push(`${at}: movement "${s.leg}" needs clearance "${need}"`)
    if (s.grants) granted.add(s.grants)
  }
  if (new Set(steps.map((s) => s.id)).size !== steps.length) errs.push(`${sc.id}: duplicate step ids`)
  return errs
}
/** A takeoff clearance also lets you enter the runway. */
export const clearedFor = (need: string, granted: Set<string> | string[]) => {
  const g = new Set(granted)
  return g.has(need) || (need === 'lineup' && g.has('takeoff'))
}

import { rng } from './context'
import { evaluate } from './evaluate'
import { applies, clearedFor, FREQ_KEY, render } from './scenario'
import { stepScore } from './scoring'
import type { Evaluation, Level, Scenario, SimContext, StepSpec } from './types'

/**
 * The only place that decides what happens next. Pure: (state, event) -> state.
 * The order of phases comes from the scenario, and an aircraft movement cannot start without the
 * clearance it needs, so no other module (including a future AI) can skip or contradict a phase.
 *
 *   leg (aircraft moves) -> atc (controller speaks) -> await (pilot's turn) -> next step
 */
export type Status = 'leg' | 'atc' | 'await' | 'complete'
export interface LogEntry { who: 'atc' | 'pilot' | 'system'; station: string; freq: string; text: string; ok?: boolean; stepId: string; at: number }
export interface StepResult { stepId: string; phase: number; score: number; attempts: number; revealed: boolean; replays: number; advice: string[]; errors: string[]; expected: string; answer: string }

export interface SimState {
  scenario: Scenario
  ctx: SimContext
  level: Level
  steps: StepSpec[]
  /** Controller text chosen for each step. */
  variants: number[]
  index: number
  status: Status
  /** What the controller is saying now, or said last. */
  atcText: string
  clearances: string[]
  tuned: string
  standby: string
  squawk: string
  /** Stations that already used our short call sign, or answered us once. */
  answered: string[]
  abbreviated: string[]
  failures: number
  replays: number
  revealed: boolean
  errors: string[]
  last: (Evaluation & { stepId: string; wrongFreq?: string }) | null
  log: LogEntry[]
  results: StepResult[]
}

export type SimEvent =
  | { type: 'LEG_DONE' }
  | { type: 'ATC_DONE' }
  | { type: 'TRANSMIT'; alternatives: string[]; at?: number }
  | { type: 'STANDBY'; mhz: string }
  | { type: 'SWAP' }
  | { type: 'TUNE' } // straight to the station of this call, whatever is in standby
  | { type: 'REPLAY' }
  | { type: 'REVEAL' }

export const current = (s: SimState): StepSpec => s.steps[Math.min(s.index, s.steps.length - 1)]
export const stationFreq = (s: SimState, step = current(s)) => s.ctx.v[FREQ_KEY[step.station]]
export const stationName = (s: SimState, step = current(s)) => {
  const arr = step.station.startsWith('arr') || step.station === 'approach'
  const word = { atis: 'ATIS', arrAtis: 'ATIS', ground: 'Ground', arrGround: 'Ground', tower: 'Tower', arrTower: 'Tower', departure: 'Departure', approach: 'Approach', clearance: 'Clearance' }[step.station]
  return `${s.ctx.v[arr ? 'arrName' : 'depName']} ${word}`
}
export const isTuned = (s: SimState) => current(s).kind === 'copy' || +s.tuned === +stationFreq(s)

const names = (s: SimState, step: StepSpec) => ({
  csAtc: s.answered.includes(step.station) ? s.ctx.s.csShort : s.ctx.s.csFull,
  csPilot: s.abbreviated.includes(step.station) ? s.ctx.s.csShort : s.ctx.s.csFull,
})
/** The model answer for the current step. */
export const pilotLine = (s: SimState) => render(current(s).pilot, s.ctx, names(s, current(s)))
export const pilotLineIt = (s: SimState) => render(current(s).pilotIt, s.ctx, names(s, current(s)))
const atcLine = (s: SimState) => {
  const step = current(s)
  return step.atc?.length ? render(step.atc[s.variants[s.index] % step.atc.length], s.ctx, names(s, step)) : ''
}
const log = (s: SimState, who: LogEntry['who'], text: string, ok?: boolean, at = Date.now()): LogEntry =>
  ({ who, text, ok, station: stationName(s), freq: current(s).kind === 'copy' ? stationFreq(s) : who === 'pilot' ? s.tuned : stationFreq(s), stepId: current(s).id, at })

export function createSim(scenario: Scenario, ctx: SimContext, level: Level, seed: number): SimState {
  const steps = scenario.steps.filter((x) => applies(x, ctx))
  const r = rng(seed + 1)
  const s: SimState = {
    scenario, ctx, level, steps, variants: steps.map(() => Math.floor(r() * 8)), index: -1, status: 'leg', atcText: '', clearances: [],
    tuned: ctx.v.gndFreq, standby: ctx.v.twrFreq, squawk: '1200', answered: [], abbreviated: [],
    failures: 0, replays: 0, revealed: false, errors: [], last: null, log: [], results: [],
  }
  return enter(s, 0)
}

function enter(s: SimState, index: number): SimState {
  if (index >= s.steps.length) return { ...s, index, status: finalLeg(s) ? 'leg' : 'complete' }
  const n: SimState = { ...s, index, failures: 0, replays: 0, revealed: false, errors: [], atcText: '' }
  const step = current(n)
  if (step.leg) {
    for (const need of s.scenario.legNeeds[step.leg] ?? [])
      if (!clearedFor(need, s.clearances)) throw new Error(`Movement "${step.leg}" without clearance "${need}"`)
    return { ...n, status: 'leg' }
  }
  return arrive(n)
}
/** After the last exchange the aircraft still has to reach the parking. */
const finalLeg = (s: SimState) => s.clearances.includes('taxiIn') && 'taxiPark' in s.scenario.legNeeds
export const currentLeg = (s: SimState) => (s.status !== 'leg' ? undefined : s.index >= s.steps.length ? 'taxiPark' : current(s).leg)

function arrive(s: SimState): SimState {
  if (!current(s).atc?.length) return { ...s, status: 'await' }
  return speak(s, atcLine(s))
}
function speak(s: SimState, text: string): SimState {
  const step = current(s)
  const seen = (list: string[]) => (list.includes(step.station) ? list : [...list, step.station])
  return {
    ...s, status: 'atc', atcText: text, log: [...s.log, log(s, 'atc', text)],
    abbreviated: step.kind !== 'copy' && text.includes(s.ctx.s.csShort) && !text.includes(s.ctx.s.csFull) ? seen(s.abbreviated) : s.abbreviated,
  }
}

const shortCs = (s: SimState) => (s.answered.includes(current(s).station) ? s.ctx.s.csShort : s.ctx.s.csFull)

/** What a controller says after a wrong or incomplete answer. */
function correction(s: SimState, e: Evaluation): string {
  const step = current(s)
  const bad = (t: string) => e.elements.find((x) => x.type === t && (x.status === 'wrong' || x.status === 'missing'))
  if (step.kind === 'readback') {
    if (e.elements.some((x) => x.status === 'wrong')) return `${shortCs(s)}, negative. ${stripCall(s, atcLine(s))}`
    if (bad('holdShort')) return `${shortCs(s)}, read back hold instructions.`
    if (bad('callsign')) return `Station calling ${stationName(s)}, say again your call sign.`
    return `${shortCs(s)}, say again. ${stripCall(s, atcLine(s))}`
  }
  if (bad('callsign')) return `Station calling ${stationName(s)}, say again your call sign.`
  const miss = e.elements.find((x) => x.status !== 'ok' && x.status !== 'advice')
  const ask: Partial<Record<string, string>> = { information: 'verify you have the current information', altitude: 'say altitude', position: 'say position', holdShort: 'say position' }
  return `${shortCs(s)}, ${stationName(s)}, ${ask[miss?.type ?? ''] ?? 'say again your request'}.`
}
const stripCall = (s: SimState, t: string) => {
  let x = t
  for (const p of [s.ctx.s.csFull, s.ctx.s.csShort, stationName(s)]) if (x.startsWith(`${p}, `)) x = x.slice(p.length + 2)
  return x[0].toUpperCase() + x.slice(1)
}

const validMhz = (m: string) => /^1[123]\d\.\d{1,3}$/.test(m) && +m >= 118 && +m < 137

export function reduce(s: SimState, ev: SimEvent): SimState {
  switch (ev.type) {
    case 'LEG_DONE':
      if (s.status !== 'leg') return s
      return s.index >= s.steps.length ? { ...s, status: 'complete' } : arrive(s)
    case 'ATC_DONE':
      return s.status === 'atc' ? { ...s, status: 'await' } : s
    case 'STANDBY':
      return validMhz(ev.mhz) ? { ...s, standby: ev.mhz } : s
    case 'TUNE':
      return isTuned(s) ? s : { ...s, tuned: stationFreq(s), standby: s.tuned }
    case 'SWAP':
      return { ...s, tuned: s.standby, standby: s.tuned }
    case 'REPLAY':
      return s.status === 'await' && s.atcText ? { ...s, status: 'atc', replays: s.replays + 1 } : s
    case 'REVEAL':
      return s.status === 'await' ? { ...s, revealed: true } : s
    case 'TRANSMIT':
      return s.status === 'await' ? transmit(s, ev.alternatives, ev.at) : s
  }
}

function transmit(s: SimState, alternatives: string[], at?: number): SimState {
  const step = current(s)
  const onAir = step.kind !== 'copy'
  const e = evaluate(alternatives.filter((a) => a.trim()), s.ctx, {
    requires: step.requires, forbids: step.forbids, onAir, model: pilotLine(s),
    // Only the controller may start using the short form (AIM 4-2-4).
    shortCallsignAllowed: s.abbreviated.includes(step.station),
  })
  const last = { ...e, stepId: step.id }
  if (e.intent === 'empty') return { ...s, last }
  const heard = { ...s, log: [...s.log, log(s, 'pilot', e.transcript, e.ok || e.intent !== 'answer', at)] }

  if (!isTuned(s)) {
    return {
      ...heard, last: { ...last, ok: false, wrongFreq: s.tuned }, failures: s.failures + 1, errors: [...s.errors, `Wrong frequency ${s.tuned}`],
      log: [...heard.log, log(s, 'system', `No answer on ${s.tuned}. ${stationName(s)} is on ${stationFreq(s)}.`)],
    }
  }
  if (e.intent === 'sayAgain') return speak({ ...heard, last }, s.atcText || `${shortCs(s)}, ${stationName(s)}, go ahead.`)
  if (e.intent === 'unable') return speak({ ...heard, last }, `${shortCs(s)}, roger, advise when able. ${stripCall(s, atcLine(s) || 'Go ahead.')}`)

  if (!e.ok) {
    const errors = e.elements.filter((x) => x.status === 'missing' || x.status === 'wrong')
      .map((x) => (x.status === 'wrong' ? `${x.label.en}: said "${x.heard}", expected "${x.expected}"` : `${x.label.en} missing: "${x.expected}"`))
    const f = { ...heard, last, failures: s.failures + 1, errors: [...s.errors, ...errors] }
    return onAir ? speak(f, correction(s, e)) : f
  }

  const advice = e.elements.filter((x) => x.status === 'advice').map((x) => `${x.label.en}: "${x.expected}"`)
  const result: StepResult = {
    stepId: step.id, phase: step.phase, attempts: s.failures + 1, revealed: s.revealed, replays: s.replays, advice, errors: s.errors,
    score: stepScore({ failures: s.failures, advice: advice.length, revealed: s.revealed }), expected: pilotLine(s), answer: e.transcript,
  }
  const done: SimState = {
    ...heard, last, results: [...s.results, result],
    clearances: step.grants ? [...s.clearances, step.grants] : s.clearances,
    squawk: step.grants === 'squawk' ? s.ctx.v.squawk : s.squawk,
    // Once we have exchanged a call and an answer the controller may shorten the call sign.
    answered: step.kind === 'readback' && !s.answered.includes(step.station) ? [...s.answered, step.station] : s.answered,
  }
  const next = enter(done, s.index + 1)
  // Beginner and Intermediate find the next frequency ready in standby; Advanced dials it.
  const upcoming = next.index < next.steps.length && current(next).kind !== 'copy' ? stationFreq(next) : null
  return upcoming && next.level !== 'advanced' && +upcoming !== +next.tuned ? { ...next, standby: upcoming } : next
}

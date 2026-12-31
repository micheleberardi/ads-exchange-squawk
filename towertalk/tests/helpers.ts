import { FICTIONAL, METRO, parseAirport } from '../src/airports/provider'
import { buildSession } from '../src/engine/context'
import { createSim, current, isTuned, pilotLine, reduce, stationFreq, type SimState } from '../src/engine/machine'
import { getScenario } from '../src/engine/scenario'
import type { Level } from '../src/engine/types'
import { AIRCRAFT } from '../src/sim/aircraft'
import type { FlightPlan } from '../src/sim/planning'
import { customWeather, parseMetar } from '../src/weather/provider'
import fixtures from './fixtures.json'

export { fixtures }
const apt = (i: string) => parseAirport((fixtures.airports as any[]).find((a) => a.icaoId === i))
const wx = (i: string) => parseMetar((fixtures.metars as any[]).find((m) => m.icaoId === i), (fixtures.tafs as any[]).find((m) => m.icaoId === i))
export const plan = (o: Partial<FlightPlan> = {}): FlightPlan => ({
  dep: METRO, arr: METRO, aircraft: AIRCRAFT[0], callsign: 'N123MB', rules: 'VFR', depWx: customWeather('METRO'), arrWx: customWeather('METRO'), light: 'day', ...o,
})
export const realPlan = () => plan({ dep: apt('KTEB'), arr: apt('KACY'), depWx: wx('KTEB'), arrWx: wx('KACY') })
export const FICT = FICTIONAL
export const start = (p = plan(), seed = 1, level: Level = 'beginner') => createSim(getScenario('vfr-full'), buildSession(p, seed).ctx, level, seed)

/** Runs movements and controller speech until it is the pilot's turn. */
export function settle(s: SimState): SimState {
  while (s.status === 'leg' || s.status === 'atc') s = reduce(s, { type: s.status === 'leg' ? 'LEG_DONE' : 'ATC_DONE' })
  return s
}
export function tune(s: SimState): SimState {
  return isTuned(s) ? s : reduce(reduce(s, { type: 'STANDBY', mhz: stationFreq(s) }), { type: 'SWAP' })
}
export const say = (s: SimState, ...t: string[]) => reduce(tune(s), { type: 'TRANSMIT', alternatives: t })
/** Says the model phrase; throws (instead of looping) if it is not accepted. */
export function advance(s: SimState): SimState {
  const n = settle(say(s, pilotLine(s)))
  if (n.status !== 'complete' && n.index === s.index) throw new Error(`rejected: ${pilotLine(s)} ${JSON.stringify(n.last?.elements.filter((e) => e.status !== 'ok'))}`)
  return n
}
export function goTo(s: SimState, id: string): SimState {
  s = settle(s)
  while (s.status !== 'complete' && current(s).id !== id) s = advance(s)
  if (s.status === 'complete') throw new Error(`no step "${id}" in this flight`)
  return tune(s)
}

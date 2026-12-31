import { mergeDrills, type DrillItem } from './engine/drill'
import type { SimState } from './engine/machine'
import type { Level } from './engine/types'
import type { FlightPlan } from './sim/planning'

export interface Prefs {
  level: Level
  italian: boolean
  subtitles: 'auto' | 'on' | 'off'
  volume: number
  radio: number
  rate: number
  microphone: boolean
  callsign: string
  aircraft: string
  dep: string
  arr: string
}
export interface PastSession { date: string; route: string; level: Level; score: number; firstTry: number; total: number; review: string[] }
export interface SavedFlight { plan: FlightPlan; seed: number; state: SimState }

export const DEFAULTS: Prefs = { level: 'beginner', italian: false, subtitles: 'auto', volume: 0.9, radio: 0.5, rate: 1, microphone: true, callsign: 'N123MB', aircraft: 'C172', dep: 'METRO', arr: 'METRO' }

const KEY = 'towertalk.v1.'
const read = <T,>(k: string, fallback: T): T => {
  try { const x = localStorage.getItem(KEY + k); return x ? JSON.parse(x) : fallback } catch { return fallback }
}
const write = (k: string, v: unknown) => { try { v == null ? localStorage.removeItem(KEY + k) : localStorage.setItem(KEY + k, JSON.stringify(v)) } catch { /* private mode: nothing is kept */ } }

export const store = {
  prefs: () => ({ ...DEFAULTS, ...read<Partial<Prefs>>('prefs', {}) }),
  savePrefs: (p: Prefs) => write('prefs', p),
  sessions: () => read<PastSession[]>('sessions', []),
  addSession: (s: PastSession) => write('sessions', [s, ...store.sessions()].slice(0, 30)),
  flight: () => read<SavedFlight | null>('flight', null),
  saveFlight: (f: SavedFlight | null) => write('flight', f),
  drills: () => mergeDrills([], read<DrillItem[]>('drills', [])),
  saveDrills: (d: DrillItem[]) => write('drills', d),
  addDrills: (d: DrillItem[]) => write('drills', mergeDrills(d, store.drills())),
  clear: () => ['prefs', 'sessions', 'flight', 'drills'].forEach((k) => write(k, null)),
}

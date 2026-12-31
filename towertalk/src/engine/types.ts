export type Level = 'beginner' | 'intermediate' | 'advanced'
export type Lang2 = { en: string; it: string }

/** One thing the pilot's transmission must (or should) contain. */
export interface ElementSpec {
  type:
    | 'callsign' | 'station' | 'runway' | 'holdShort' | 'cross' | 'taxiRoute' | 'taxiway'
    | 'information' | 'frequency' | 'squawk' | 'altitude' | 'altimeter' | 'position' | 'concept'
  /** Context key holding the expected value, or the concept id in lexicon.json. */
  key?: string
  /** Second context key: the direction for `position`, the facility word for `station`. */
  key2?: string
  /** false = good practice only: it is pointed out but never blocks the flight. */
  required?: boolean
}

export interface StepSpec {
  id: string
  phase: number
  /** copy = note taken in the cockpit, never transmitted. */
  kind: 'copy' | 'call' | 'readback'
  station: StationId
  /** All must be true in the context; prefix with ! to negate. */
  when?: string[]
  leg?: string
  /** Controller transmission, one variant is drawn per session. */
  atc?: string[]
  pilot: string
  pilotIt: string
  keywords: string[]
  hint: Lang2
  requires: ElementSpec[]
  /** Concepts that contradict the clearance: saying them is always an error. */
  forbids?: string[]
  /** Clearance this exchange grants once it has been read back correctly. */
  grants?: string
  why: Lang2
  ref: string
}

export type StationId = 'atis' | 'ground' | 'tower' | 'departure' | 'arrAtis' | 'approach' | 'arrTower' | 'arrGround' | 'clearance'

export interface Scenario {
  id: string
  version: number
  rules: 'VFR' | 'IFR'
  status: 'ready' | 'draft'
  title: Lang2
  phases: Lang2[]
  /** Aircraft movements that are impossible without a given clearance. */
  legNeeds: Record<string, string[]>
  steps: StepSpec[]
}

export interface SimContext {
  /** Exact values used for checking (runway "22", frequency "124.35"...). */
  v: Record<string, string>
  /** The same values as they are said on the radio. */
  s: Record<string, string>
  flags: Record<string, boolean>
}

export type ElementStatus = 'ok' | 'missing' | 'wrong' | 'advice'
export interface ElementResult {
  type: ElementSpec['type']
  label: Lang2
  status: ElementStatus
  expected: string
  heard?: string
}
export interface Evaluation {
  ok: boolean
  intent: 'answer' | 'sayAgain' | 'unable' | 'empty'
  transcript: string
  elements: ElementResult[]
}

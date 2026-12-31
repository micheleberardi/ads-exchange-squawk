import { evaluate } from '../engine/evaluate'
import { current, type SimState } from '../engine/machine'
import type { Lang2 } from '../engine/types'

/**
 * Explains and suggests; it never drives the simulation. It receives a read-only state and returns
 * text, and it has no way to send events. A future AI coach implements this through a backend.
 */
export interface Coach {
  readonly name: string
  explain(s: Readonly<SimState>): Promise<Lang2>
  /** Other correct ways to say the current call. */
  variants(s: Readonly<SimState>): Promise<string[]>
}

export const localCoach: Coach = {
  name: 'Built-in notes',
  async explain(s) { return current(s).why },
  async variants() { return [] },
}

/** Only suggestions the engine itself would accept may reach the pilot. */
export const safeVariants = (s: SimState, list: string[]) =>
  list.filter((t) => evaluate([t], s.ctx, {
    requires: current(s).requires, forbids: current(s).forbids, onAir: current(s).kind !== 'copy',
    shortCallsignAllowed: s.abbreviated.includes(current(s).station),
  }).ok)

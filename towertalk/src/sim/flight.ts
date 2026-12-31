import type { SessionData } from '../engine/context'
import { angleDiff, norm360 } from './geo'
import type { FlightPlan } from './planning'

/**
 * Moves the aircraft. Coordinates are metres in the frame of the active runway: y along the runway
 * from the landing threshold, x to the right. Time is compressed so that a flight fits a lesson.
 */
export type Place = 'dep' | 'cruise' | 'arr'
type Act =
  | { k: 'wp'; x: number; y: number; agl: number; kt: number; nm?: number }
  | { k: 'line'; y: number; agl: number; kt: number; nm?: number }
  | { k: 'fly'; hdg: number; msl: number; kt: number; sec: number; nm?: number }
  | { k: 'warp'; place: Place; x: number; y: number; hdg: number; msl: number; kt: number; nm: number; min: number; caption: string }

export interface Pose { x: number; y: number; msl: number; agl: number; hdg: number; hdgMag: number; pitch: number; bank: number; kt: number; vs: number; turn: number; place: Place; nmToGo: number; minutes: number; fade: number; caption: string; moving: boolean }

export const RUNWAY_M = 1600
export const RAMP = { x: 235, y: RUNWAY_M * 0.35 }
export const TAXI_X = 130
export const CROSS_Y = RUNWAY_M * 0.18
export const EXIT_Y = RUNWAY_M * 0.52
export const PATTERN_X = 1250

export class Flight {
  p: Pose
  private acts: Act[] = []
  private t = 0
  private done: (() => void) | null = null
  private fadeDir = 0
  private pending: Extract<Act, { k: 'warp' }> | null = null
  private legs: Record<string, Act[]>
  /** Heading to keep while waiting for the pilot to talk. */
  private keep: number | null = null

  constructor(private plan: FlightPlan, private d: SessionData) {
    const elev = plan.dep.elevFt
    this.p = { x: RAMP.x, y: RAMP.y, msl: elev, agl: 0, hdg: 270, hdgMag: 0, pitch: 0, bank: 0, kt: 0, vs: 0, turn: 0, place: 'dep', nmToGo: d.routeNm, minutes: 0, fade: 0, caption: '', moving: false }
    this.legs = this.build()
    this.sync()
  }

  private elev(place = this.p.place) { return place === 'arr' ? this.plan.arr.elevFt : this.plan.dep.elevFt }
  private frame(place = this.p.place) { return place === 'arr' ? this.d.arrRunway.headingTrue : this.d.depRunway.headingTrue }

  private build(): Record<string, Act[]> {
    const { d, plan } = this
    const a = plan.aircraft
    const out = norm360(d.courseTrue - this.frame('dep'))
    const total = d.routeNm
    const taxi = 20
    // Seen from the destination, where do we come from (in the frame of its runway)?
    const from = norm360((d.local ? d.courseTrue : d.courseTrue + 180) - this.frame('arr'))
    const rad = (from * Math.PI) / 180
    const inbound = norm360(from + 180)
    const side = d.ctx.flags.leftPattern ? -1 : 1
    const at = (m: number) => ({ x: Math.sin(rad) * m, y: Math.cos(rad) * m + RUNWAY_M / 2 })
    const patMsl = Math.min(plan.arr.elevFt + 1000, d.cruiseFt)
    const pat = patMsl - plan.arr.elevFt
    const start = at(6500)
    const minutes = (nm: number) => Math.max(1, Math.round((nm / a.cruiseKt) * 60))
    const lineup: Act[] = [{ k: 'wp', x: 14, y: 12, agl: 0, kt: 10 }, { k: 'line', y: 45, agl: 0, kt: 8 }]
    return {
      taxiToCross: [{ k: 'wp', x: TAXI_X, y: RAMP.y, agl: 0, kt: taxi }, { k: 'wp', x: TAXI_X, y: CROSS_Y + 72, agl: 0, kt: taxi }],
      taxiToHold: [{ k: 'wp', x: TAXI_X, y: RAMP.y, agl: 0, kt: taxi }, { k: 'wp', x: TAXI_X, y: 12, agl: 0, kt: taxi }, { k: 'wp', x: 72, y: 12, agl: 0, kt: 10 }],
      crossToHold: [{ k: 'wp', x: TAXI_X, y: 12, agl: 0, kt: taxi }, { k: 'wp', x: 72, y: 12, agl: 0, kt: 10 }],
      lineup,
      takeoff: [...lineup, { k: 'line', y: 520, agl: 0, kt: a.rotateKt }, { k: 'line', y: RUNWAY_M + 900, agl: Math.min(600, d.passFt - plan.dep.elevFt), kt: a.climbKt, nm: total - 0.5 }],
      turnOut: [{ k: 'fly', hdg: out, msl: d.passFt, kt: a.climbKt, sec: 9, nm: total - Math.min(d.outNm, 2) }],
      climb: [{ k: 'fly', hdg: out, msl: d.passFt + (d.cruiseFt - d.passFt) * 0.5, kt: a.climbKt + 5, sec: 7, nm: total - d.outNm }],
      cruiseTraffic: [
        { k: 'warp', place: 'cruise', x: 0, y: 0, hdg: out, msl: d.cruiseFt, kt: a.cruiseKt, nm: Math.max(d.arrNm + 1, total * 0.7), min: minutes(total * 0.3), caption: 'Level at cruise altitude' },
        { k: 'fly', hdg: out, msl: d.cruiseFt, kt: a.cruiseKt, sec: 4 },
      ],
      enroute: [
        { k: 'fly', hdg: out, msl: d.cruiseFt, kt: a.cruiseKt, sec: 4 },
        { k: 'warp', place: 'cruise', x: 0, y: 0, hdg: d.local ? norm360(out + 180) : out, msl: d.cruiseFt, kt: a.cruiseKt, nm: d.arrNm + 1, min: minutes(total * 0.6), caption: d.local ? 'Practice area complete, heading back' : `Approaching ${plan.arr.radioName}` },
        { k: 'fly', hdg: d.local ? norm360(out + 180) : out, msl: d.cruiseFt, kt: a.cruiseKt, sec: 3, nm: d.arrNm },
      ],
      descend: [
        { k: 'warp', place: 'arr', ...start, hdg: inbound, msl: patMsl + (d.cruiseFt - patMsl) * 0.5, kt: a.cruiseKt - 8, nm: d.twrNm + 0.6, min: minutes(d.arrNm - d.twrNm), caption: 'Descending' },
        { k: 'wp', ...at(5400), agl: pat + (d.cruiseFt - patMsl) * 0.25, kt: a.cruiseKt - 12, nm: d.twrNm },
      ],
      downwind: [
        // Coming from behind the runway you first pass wide, then join at 45 degrees.
        ...(start.y < 900 ? [{ k: 'wp', x: side * 3000, y: 700, agl: pat, kt: 100, nm: 2.4 } as Act] : []),
        { k: 'wp', x: side * (PATTERN_X + 1000), y: RUNWAY_M * 0.62 + 1000, agl: pat, kt: 95, nm: 1.8 },
        { k: 'wp', x: side * PATTERN_X, y: RUNWAY_M * 0.62, agl: pat, kt: 90, nm: 1.2 },
        { k: 'wp', x: side * PATTERN_X, y: RUNWAY_M * 0.5, agl: pat, kt: 90, nm: 1 },
      ],
      landing: [
        { k: 'wp', x: side * PATTERN_X, y: -650, agl: pat * 0.8, kt: 85, nm: 0.9 },
        { k: 'wp', x: side * 520, y: -1400, agl: pat * 0.55, kt: 75, nm: 0.7 },
        { k: 'line', y: -500, agl: 170, kt: a.approachKt, nm: 0.3 },
        { k: 'line', y: 60, agl: 22, kt: a.approachKt, nm: 0.05 },
        { k: 'line', y: 230, agl: 0, kt: a.approachKt - 12, nm: 0 },
        { k: 'line', y: EXIT_Y - 190, agl: 0, kt: 42, nm: 0 },
        { k: 'line', y: EXIT_Y - 60, agl: 0, kt: 14, nm: 0 },
      ],
      exit: [{ k: 'line', y: EXIT_Y - 12, agl: 0, kt: 12 }, { k: 'wp', x: 45, y: EXIT_Y, agl: 0, kt: 12 }, { k: 'wp', x: 98, y: EXIT_Y, agl: 0, kt: 12 }],
      taxiPark: [{ k: 'wp', x: TAXI_X, y: EXIT_Y, agl: 0, kt: 12 }, { k: 'wp', x: TAXI_X, y: RAMP.y, agl: 0, kt: taxi }, { k: 'wp', x: RAMP.x, y: RAMP.y, agl: 0, kt: 10 }],
    }
  }

  start(leg: string, done: () => void) {
    this.acts = [...(this.legs[leg] ?? [])]
    // Already lined up: do not go back to the taxiway.
    if (leg === 'takeoff' && this.p.y > 30 && Math.abs(this.p.x) < 12) this.acts.splice(0, 2)
    this.t = 0
    this.keep = leg === 'downwind' ? 180 : null
    this.done = done
    if (!this.acts.length) this.finish()
  }
  cancel() { this.acts = []; this.done = null; this.pending = null; this.fadeDir = 0; this.p.fade = 0 }
  get busy() { return this.acts.length > 0 }

  /** Jump to the end of the current movement. */
  skip() {
    for (let i = 0; i < 40_000 && this.acts.length; i++) this.step(0.05, true)
    this.p.fade = 0; this.fadeDir = 0
  }
  /** Rebuild the position of a saved flight. */
  restore(legs: string[]) { for (const l of legs) { this.start(l, () => {}); this.skip() } }

  private finish() { const f = this.done; this.done = null; f?.() }
  private next() { this.acts.shift(); this.t = 0; if (!this.acts.length) this.finish() }

  private sync() {
    const p = this.p
    p.agl = Math.max(0, p.msl - this.elev())
    const v = p.place === 'arr' ? this.plan.arr.magVar : this.plan.dep.magVar
    p.hdgMag = norm360(p.hdg + this.frame() - v)
    p.moving = p.kt > 1
  }

  step(dt: number, instant = false) {
    const p = this.p
    p.minutes += dt / 60
    // Time jumps are hidden behind a short fade.
    if (this.pending) {
      p.fade = Math.min(1, p.fade + dt * 1.6)
      if (p.fade >= 1 || instant) {
        const w = this.pending
        Object.assign(p, { place: w.place, x: w.x, y: w.y, hdg: w.hdg, msl: w.msl, kt: w.kt, nmToGo: w.nm, bank: 0 })
        p.minutes += w.min
        this.pending = null
        this.fadeDir = 1.8
        this.next()
      }
      return this.sync()
    }
    if (this.fadeDir) {
      this.fadeDir -= dt
      if (this.fadeDir < 0.9) p.fade = Math.max(0, this.fadeDir / 0.9)
      if (this.fadeDir <= 0) { this.fadeDir = 0; p.fade = 0; p.caption = '' }
    }

    const act = this.acts[0]
    const air = p.agl > 5
    if (act?.k === 'warp') { this.pending = act; p.caption = act.caption; return this.sync() }

    const wantKt = act ? act.kt : air ? p.kt : 0
    const rate = (air ? 7 : wantKt < p.kt ? 13 : 9) * dt
    p.kt += Math.max(-rate, Math.min(rate, wantKt - p.kt))
    let v = p.kt * 0.514 * (1.5 + Math.min(1, p.agl / 400) * 1.7)
    if (!act && air) v *= 0.22 // the world slows down while you talk

    let want = p.hdg
    let left = Infinity
    let reached = false
    if (act?.k === 'wp') {
      const dx = act.x - p.x, dy = act.y - p.y
      left = Math.hypot(dx, dy)
      want = norm360((Math.atan2(dx, dy) * 180) / Math.PI)
      const off = Math.abs(angleDiff(p.hdg, want))
      reached = left < (air ? 170 : 7) || (left < (air ? 700 : 26) && off > 85)
      if (reached) want = p.hdg
    } else if (act?.k === 'line') {
      want = norm360(Math.max(-40, Math.min(40, -p.x * (air ? 0.09 : 1.6))))
      left = Math.max(1, act.y - p.y)
      reached = p.y >= act.y
    } else if (act?.k === 'fly') {
      want = act.hdg
      this.t += dt
      left = Math.max(0.01, act.sec - this.t) * v
      reached = this.t >= act.sec
    }
    const maxTurn = (air ? 15 : 55) * Math.min(1, p.kt / 8 + 0.15)
    const diff = act || (air && this.keep != null) ? angleDiff(p.hdg, act ? want : this.keep!) : 0
    const turn = Math.max(-maxTurn, Math.min(maxTurn, diff * (air ? 1.1 : 3)))
    p.hdg = norm360(p.hdg + turn * dt)
    p.turn = turn
    const k = Math.min(1, dt * 2.5)
    p.bank += ((air ? turn * 1.5 : 0) - p.bank) * k

    const h = (p.hdg * Math.PI) / 180
    const run = v * dt
    p.x += Math.sin(h) * run
    p.y += Math.cos(h) * run
    const goal = act ? (act.k === 'fly' ? act.msl : this.elev() + act.agl) : p.msl
    const frac = act && left < Infinity ? Math.min(1, run / Math.max(run, left)) : 0
    const dAlt = (goal - p.msl) * frac
    p.msl = Math.max(this.elev(), p.msl + dAlt)
    const vs = dt ? Math.max(-900, Math.min(900, (dAlt / dt) * 14)) : 0
    p.vs += (vs - p.vs) * k
    p.pitch += ((air ? Math.max(-5, Math.min(8, p.vs / 110)) + (act && p.y < 230 && p.agl < 40 && p.place === 'arr' ? 3 : 0) : 0) - p.pitch) * k
    if (act?.nm != null) p.nmToGo += (act.nm - p.nmToGo) * frac
    if (reached) this.next()
    this.sync()
  }
}

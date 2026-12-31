import { describe, expect, it } from 'vitest'
import { normalize, showTokens } from '../src/engine/normalize'
import { current, reduce } from '../src/engine/machine'
import { goTo, plan, realPlan, say, start } from './helpers'

const n = (t: string) => normalize(t).join(' ')
describe('normalize', () => {
  it.each([
    ['runway two two', 'runway 2 2'], ['runway twenty-two', 'runway 2 2'], ['Runway 22.', 'runway 2 2'],
    ['one two four point three five', '1 2 4 . 3 5'], ['124.35', '1 2 4 . 3 5'], ['one twenty four point three five', '1 2 4 . 3 5'],
    ['three thousand five hundred', '3 5 0 0'], ['3,500', '3 5 0 0'], ['3 thousand 5 hundred', '3 5 0 0'], ['one zero thousand', '1 0 0 0 0'],
    ['N123MB', '#N 1 2 3 #M #B'], ['one two three mike bravo', '1 2 3 #M #B'], ['123 MB', '1 2 3 #M #B'],
    ['two niner niner two', '2 9 9 2'], ['take off', 'takeoff'], ['via A, hold', 'via #A hold'], ['south west', 'southwest'],
  ])('%s', (a, b) => expect(n(a)).toBe(b))
  it('shows tokens', () => expect(showTokens(normalize('cessna 124 mike bravo'))).toBe('cessna 124 M B'))
})

const okAt = (id: string, text: string, p = plan(), seed = 1) => {
  const s = goTo(start(p, seed), id)
  expect(current(s).id).toBe(id)
  const r = say(s, text)
  return { ok: r.last!.ok, bad: r.last!.elements.filter((e) => e.status === 'wrong' || e.status === 'missing').map((e) => `${e.type}:${e.status}`), advice: r.last!.elements.filter((e) => e.status === 'advice').map((e) => e.type), r }
}

describe('correct variants are accepted', () => {
  it.each([
    ['ground-call', 'Metro Ground, Cessna One Two Three Mike Bravo, at the general aviation ramp, with information Alpha, ready to taxi for VFR departure.'],
    ['ground-call', 'metro ground cessna 123 mike bravo at the ga ramp information alpha request taxi vfr'],
    ['ground-call', 'Metro Ground, N123MB, general aviation parking with alfa, ready to taxi, VFR departure'],
    ['taxi-cross', 'Runway 22 via Alpha, hold short of runway 31, N123MB'],
    ['taxi-cross', 'Cessna 123MB, taxi via A, hold short runway three one, runway two two'],
    ['taxi-cross', 'runway two two taxi via alpha holding short of three one cessna one two three mike bravo'],
    ['cross', 'crossing runway 31 at alpha, hold short runway 22, Cessna 3MB'],
    ['tower-call-x', 'Metro tower Cessna 123MB holding short runway 22 ready for takeoff southbound VFR'],
    ['to-departure', 'one two four point three five, three mike bravo'],
    ['to-departure', 'over to departure 124.35, Cessna 3 mike bravo, good day'],
    ['departure-call', 'Metro departure Cessna 123MB 1700 climbing 4500 VFR request traffic advisories'],
    ['traffic', 'negative contact, looking, 3 mike bravo'],
    ['traffic', 'Traffic in sight, Cessna Three Mike Bravo'],
    ['land', 'cleared to land runway 22, 3MB'],
    ['exit', 'right on Charlie, ground point niner, 3 mike bravo'],
  ])('%s: %s', (id, text) => {
    const s = goTo(start(), id)
    const alt = s.ctx.v.cruiseAlt, pass = s.ctx.v.passAlt
    const x = okAt(id, text.replace('4500', alt).replace('1700', pass))
    expect(x.bad).toEqual([])
    expect(x.ok).toBe(true)
  })
})

describe('mistakes are caught', () => {
  it.each([
    ['ground-call', 'Metro Ground, Cessna 124MB, at the general aviation ramp, information Alpha, ready to taxi', 'callsign:wrong'],
    ['ground-call', 'Metro Ground, Cessna 3MB, at the general aviation ramp, information Alpha, ready to taxi', 'callsign:wrong'],
    ['ground-call', 'Metro Ground, Cessna 123MB, at the general aviation ramp, information Bravo, ready to taxi', 'information:wrong'],
    ['ground-call', 'Metro Tower, Cessna 123MB, at the general aviation ramp, information Alpha, ready to taxi', 'station:wrong'],
    ['ground-call', 'Metro Ground, Cessna 123MB, information Alpha, ready to taxi', 'concept:missing'],
    ['taxi-cross', 'Runway 22 via Alpha, N123MB', 'holdShort:missing'],
    ['taxi-cross', 'Runway 22 via Alpha, hold short of runway 13, N123MB', 'holdShort:wrong'],
    ['taxi-cross', 'Runway 31 via Alpha, hold short of runway 22, N123MB', 'runway:wrong'],
    ['taxi-cross', 'Runway 22 via Bravo, hold short of runway 31, N123MB', 'taxiRoute:wrong'],
    ['taxi-cross', 'Runway 22 via Alpha, cross runway 31, N123MB', 'concept:wrong'],
    ['taxi-cross', 'Roger, N123MB', 'holdShort:missing'],
    ['taxi-cross', 'Runway 22 via Alpha, hold short of runway 31', 'callsign:missing'],
    ['to-departure', '124.55, Cessna 3MB', 'frequency:wrong'],
    ['land', 'cleared to land runway 4, 3MB', 'runway:wrong'],
    ['land', 'cleared to land runway 22, Cessna 93MB', 'callsign:wrong'],
    ['traffic', 'looking for traffic, 93MB', 'callsign:wrong'],
    ['ground-call', 'Metro Ground, Cessna 9123MB, at the general aviation ramp, information Alpha, ready to taxi', 'callsign:wrong'],
    ['land', 'not cleared to land runway 22, 3MB', 'concept:missing'],
    ['land', 'cleared to land, 3MB', 'runway:missing'],
    ['pattern-left', 'enter right downwind runway 22, will report midfield, 3MB', 'concept:wrong'],
  ])('%s: %s', (id, text, want) => {
    const x = okAt(id, text)
    expect(x.ok).toBe(false)
    expect(x.bad).toContain(want)
  })
  it('squawk must match digit by digit', () => {
    const s = goTo(start(), 'squawk'), q = s.ctx.v.squawk
    const wrong = q.slice(0, 3) + ((+q[3] + 1) % 8)
    expect(say(s, `squawk ${wrong}, Cessna 123MB`).last!.ok).toBe(false)
    expect(say(s, `squawk ${q.split('').join(' ')}, Cessna 123MB`).last!.ok).toBe(true)
  })
  it('line up and wait is never a takeoff clearance', () => {
    let seed = 1
    while (!start(plan(), seed).ctx.flags.luaw) seed++
    const x = okAt('luaw', 'runway 22 cleared for takeoff Cessna 123MB', plan(), seed)
    expect(x.bad).toContain('concept:wrong')
    expect(x.r.clearances).not.toContain('takeoff')
  })
})

describe('radio habits', () => {
  it('good practice is advice, not an error', () => expect(okAt('taxi-cross', 'Runway 22, hold short runway 31, N123MB')).toMatchObject({ ok: true, advice: ['taxiRoute'] }))
  it('CORRECTION replaces the wrong value', () => expect(okAt('land', 'runway 4, correction, runway 22, cleared to land, 3MB').ok).toBe(true))
  it('best recognition alternative wins', () => {
    const s = goTo(start(), 'land')
    expect(say(s, 'runway to to clear to lend tree mic', 'runway 22 cleared to land 3 mike bravo').last!.ok).toBe(true)
  })
  it('homophones from the recognizer', () => expect(okAt('land', 'runway to to cleared to land 3 mike bravo').ok).toBe(true))
  it('say again repeats the call and costs nothing', () => {
    const s = goTo(start(), 'taxi-cross'), t = s.atcText
    const r = say(s, 'say again, Cessna 123MB')
    expect(r).toMatchObject({ status: 'atc', atcText: t, failures: 0 })
  })
  it('unable is accepted without moving on', () => {
    const s = goTo(start(), 'taxi-cross'), r = say(s, 'unable, Cessna 123MB')
    expect(r.index).toBe(s.index)
    expect(r.failures).toBe(0)
  })
  it('parallel runways need left or right', () => {
    const p = realPlan()
    p.dep = { ...p.dep, runways: [{ id: '22L', headingTrue: 200, lengthFt: 9000 }] }
    expect(okAt('taxi-direct', 'runway 22 via alpha hold short runway 22, N123MB', p).bad).toContain('runway:wrong')
    expect(okAt('taxi-direct', 'runway 22 left via alpha hold short runway two two left, N123MB', p).ok).toBe(true)
  })
  it('ignores speech while the controller talks', () => {
    const s = start()
    expect(s.status).toBe('atc')
    expect(reduce(s, { type: 'TRANSMIT', alternatives: ['hello'] })).toBe(s)
  })
})

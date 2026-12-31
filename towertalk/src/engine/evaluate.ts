import lexiconJson from './lexicon.json'
import { normalize, showTokens } from './normalize'
import { LETTERS } from './phonetics'
import { repair } from './repair'
import type { ElementResult, ElementSpec, ElementStatus, Evaluation, Lang2, SimContext } from './types'

export const lexicon = lexiconJson as Record<string, { label: Lang2; say: string; match: string[] }>

const LABELS: Record<Exclude<ElementSpec['type'], 'concept'>, Lang2> = {
  callsign: { en: 'Call sign', it: 'Nominativo' },
  station: { en: 'Station called', it: 'Ente chiamato' },
  runway: { en: 'Runway', it: 'Pista' },
  holdShort: { en: 'Hold short instruction', it: 'Istruzione hold short' },
  cross: { en: 'Runway crossing', it: 'Attraversamento pista' },
  taxiRoute: { en: 'Taxi route', it: 'Percorso di rullaggio' },
  taxiway: { en: 'Taxiway', it: 'Taxiway' },
  information: { en: 'ATIS information letter', it: 'Lettera ATIS' },
  frequency: { en: 'Frequency', it: 'Frequenza' },
  squawk: { en: 'Squawk code', it: 'Codice transponder' },
  altitude: { en: 'Altitude', it: 'Quota' },
  altimeter: { en: 'Altimeter setting', it: 'Regolaggio altimetrico' },
  position: { en: 'Position (distance and direction)', it: 'Posizione (distanza e direzione)' },
}

interface Run { digits: string; side: string; /** "31 left at Alpha": the side may belong to the runway or be a turn. */ maybeTurn: boolean; ctx: 'hold' | 'cross' | 'none'; strong: boolean; prev: string; next: string }
type Check = { status: ElementStatus; heard?: string }

const isD = (t?: string) => !!t && /^\d$/.test(t)
const SIDES: Record<string, string> = { left: 'L', right: 'R', center: 'C', '#L': 'L', '#R': 'R', '#C': 'C' }

function runs(t: string[]): Run[] {
  const out: Run[] = []
  for (let i = 0; i < t.length; i++) {
    if (!isD(t[i]) && !(t[i] === '.' && isD(t[i + 1]))) continue
    let j = i
    let digits = ''
    while (isD(t[j]) || (t[j] === '.' && isD(t[j + 1]))) digits += t[j++]
    let ctx: Run['ctx'] = 'none'
    for (let k = i - 1; k >= Math.max(0, i - 4) && !isD(t[k]) && t[k] !== '|'; k--) {
      if (t[k] === 'short') ctx = 'hold'
      else if (t[k] === 'cross' || t[k] === 'crossing') ctx = 'cross'
      if (ctx !== 'none') break
    }
    const sideWord = SIDES[t[j]] ?? ''
    const isTurn = /^(turn|downwind|hand|traffic|base|at|on)$/.test(t[j + 1] ?? '')
    out.push({ digits, side: sideWord, maybeTurn: !!sideWord && isTurn, ctx, strong: t[i - 1] === 'runway', prev: t[i - 1] ?? '', next: t[j] ?? '' })
    i = j - 1
  }
  return out
}

const find = (t: string[], pat: string[], from = 0) => {
  for (let i = from; i + pat.length <= t.length; i++) if (pat.every((p, k) => t[i + k] === p)) return i
  return -1
}

const TYPES = /^(cessna|cherokee|cirrus|diamond|star|november|skyhawk|piper|#N)$/

/** Finds the call sign, removes every occurrence from the tokens, and says whether it was right. */
function takeCallsign(tokens: string[], ctx: SimContext, shortAllowed: boolean, numbers: string[]): { rest: string[]; check: Check } {
  const body = normalize(ctx.v.cs.replace(/^N/, '').split('').join(' ').replace(/\bA\b/g, 'alpha'))
  const short = body.slice(-3)
  let rest = [...tokens]
  const cut = (at: number, len: number) => {
    let a = at
    while (a > 0 && TYPES.test(rest[a - 1])) a--
    rest = [...rest.slice(0, a), '|', ...rest.slice(at + len)]
  }
  // Speech has no commas: "124.35, 3MB" arrives as one run. The call sign starts there only if
  // the digits before it are exactly a number this answer needs; otherwise it is someone else's.
  const startsAt = (i: number) => {
    if (i < 0) return false
    if (/^#[A-MO-Z]$/.test(rest[i - 1] ?? '')) return isD(rest[i])
    if (!isD(rest[i - 1])) return true
    let k = i
    while (k > 0 && (isD(rest[k - 1]) || rest[k - 1] === '.')) k--
    const before = rest.slice(k, i).join('')
    return numbers.some((n) => n === before || n.replace('.', '') === before || (before.startsWith('.') && n.endsWith(before)))
  }
  let check: Check = { status: 'missing' }
  for (let i; startsAt((i = find(rest, body))); ) { cut(i, body.length); check = { status: 'ok' } }
  if (check.status === 'ok') return { rest, check }

  const s = find(rest, short)
  if (startsAt(s)) {
    cut(s, 3)
    return { rest, check: shortAllowed ? { status: 'ok' } : { status: 'wrong', heard: `${showTokens(short)} (abbreviated)` } }
  }
  // Something that looks like a call sign but is not ours.
  for (let i = 0; i < rest.length; i++) {
    const afterType = i > 0 && TYPES.test(rest[i - 1])
    let j = i
    while (isD(rest[j])) j++
    const nd = j - i
    while (/^#[A-Z]$/.test(rest[j] ?? '')) j++
    const nl = j - i - nd
    if ((afterType && nd + nl >= 2) || (nd >= 1 && nd <= 5 && nl >= 1 && nl <= 3 && !(rest[i - 1] === 'runway'))) {
      const heard = showTokens(rest.slice(i, j))
      cut(i, j - i)
      return { rest, check: { status: 'wrong', heard } }
    }
    if (nd) i = j - 1
  }
  return { rest, check }
}

export function hasConcept(tokens: string[], id: string): boolean {
  const text = tokens.join(' ')
  return lexicon[id].match.some((m) => {
    for (const hit of text.matchAll(new RegExp(m, 'g'))) {
      const before = text.slice(0, hit.index).trim().split(' ').slice(-2)
      if (!before.some((w) => /^(not|negative|unable|without|never|dont)$/.test(w))) return true
    }
    return false
  })
}

const freqKey = (f: string) => f.replace(/^\./, '121.').replace(/(\.\d*?)0+$/, '$1').replace(/\.$/, '')
const letterOf = (t: string) => t.slice(1)

function check(spec: ElementSpec, t: string[], ctx: SimContext, all: ElementSpec[]): Check {
  const want = ctx.v[spec.key ?? ''] ?? ''
  const rs = runs(t)
  const sameRwy = (r: Run, w: string) => r.digits.replace(/^0(?=\d)/, '') === w.replace(/[LRC]$/, '').replace(/^0(?=\d)/, '') && (r.side === (/[LRC]$/.exec(w)?.[0] ?? '') || (r.maybeTurn && !/[LRC]$/.test(w)))
  const showRun = (r?: Run) => (r ? r.digits + r.side : undefined)
  const verdict = (good: unknown, bad?: string): Check => (good ? { status: 'ok' } : bad ? { status: 'wrong', heard: bad } : { status: 'missing' })

  switch (spec.type) {
    case 'runway': {
      const others = all.filter((e) => e.type === 'holdShort' || e.type === 'cross').map((e) => ctx.v[e.key!])
      const pool = rs.filter((r) => r.ctx === 'none' || !others.some((o) => o !== want))
      const strong = pool.filter((r) => r.strong)
      const wrong = strong.find((r) => !sameRwy(r, want))
      if (wrong) return { status: 'wrong', heard: showRun(wrong) }
      if (pool.some((r) => sameRwy(r, want))) return { status: 'ok' }
      return verdict(false, showRun(pool.find((r) => r.digits.length <= 2 && !/^(miles?|mile)$/.test(r.next) && !r.digits.includes('.'))))
    }
    case 'holdShort':
    case 'cross': {
      const mode = spec.type === 'cross' ? 'cross' : 'hold'
      const pool = rs.filter((r) => r.ctx === mode)
      const wrong = pool.find((r) => !sameRwy(r, want))
      if (wrong) return { status: 'wrong', heard: `${mode === 'hold' ? 'hold short' : 'cross'} ${showRun(wrong)}` }
      return verdict(pool.length && !t.join(' ').match(mode === 'hold' ? /\b(not|no) hold/ : /\b(not|negative) cross/))
    }
    case 'taxiRoute': {
      const route = want.split(' ')
      const via = t.findIndex((w) => w === 'via')
      const letters = (via >= 0 ? t.slice(via) : t).filter((w) => /^#[A-Z]$/.test(w)).map(letterOf)
      const seq = letters.filter((l, i) => l !== letters[i - 1])
      if (!seq.length) return { status: 'missing' }
      return verdict(seq.join(' ') === want || (route.every((r) => seq.includes(r)) && seq.every((l) => route.includes(l))), seq.map((l) => LETTERS[l]).join(', '))
    }
    case 'taxiway': {
      const letters = t.filter((w) => /^#[A-Z]$/.test(w)).map(letterOf)
      return verdict(letters.length && letters.every((l) => l === want), letters.map((l) => LETTERS[l]).join(', '))
    }
    case 'information': {
      const strong = t.filter((w, i) => /^#[A-Z]$/.test(w) && /^(information|info|atis|with|have)$/.test(t[i - 1] ?? '')).map(letterOf)
      if (strong.length) return verdict(strong.every((l) => l === want), LETTERS[strong.find((l) => l !== want)!])
      const any = t.filter((w) => /^#[A-Z]$/.test(w)).map(letterOf)
      return verdict(any.includes(want), any[0] && LETTERS[any[0]])
    }
    case 'frequency': {
      const pool = rs.filter((r) => r.digits.includes('.') || r.digits.length >= 4)
      const k = freqKey(want)
      const match = (d: string) => {
        const g = d.includes('.') ? freqKey(d) : d.replace(/0+$/, '')
        return g === k || (/\.\d{3}$/.test(k) && g === k.slice(0, -1)) || g === k.replace('.', '')
      }
      const wrong = pool.find((r) => !match(r.digits))
      return verdict(pool.length && !wrong, wrong?.digits ?? rs[0]?.digits)
    }
    case 'squawk': {
      const pool = rs.filter((r) => r.digits.length >= 3 || r.prev === 'squawk' || r.prev === 'squawking')
      const wrong = pool.find((r) => r.digits !== want)
      return verdict(pool.length && !wrong, wrong?.digits)
    }
    case 'altitude': {
      const allowed = all.filter((e) => e.type === 'altitude').map((e) => ctx.v[e.key!])
      if (rs.some((r) => r.digits === want)) return { status: 'ok' }
      return verdict(false, rs.find((r) => /^\d{1,3}00$/.test(r.digits) && !allowed.includes(r.digits))?.digits)
    }
    case 'altimeter': {
      const pool = rs.filter((r) => /^(\d{4}|\d\d\.\d\d|\d{3})$/.test(r.digits))
      const same = (d: string) => d.replace('.', '') === want.replace('.', '')
      return verdict(pool.some((r) => same(r.digits)), pool[0]?.digits)
    }
    case 'position': {
      const dir = ctx.v[spec.key2!]
      const heardDir = t.find((w) => /^(north|south|east|west|northeast|northwest|southeast|southwest)$/.test(w))
      const dist = rs.find((r) => /^(miles?|mile|nautical)$/.test(r.next)) ?? rs.find((r) => r.digits === want)
      if (dist?.digits === want && heardDir === dir) return { status: 'ok' }
      const heard = [dist && `${dist.digits} miles`, heardDir].filter(Boolean).join(' ')
      return dist && heardDir ? { status: 'wrong', heard } : { status: 'missing', heard: heard || undefined }
    }
    case 'station': {
      const facility = spec.key2!
      const said = t.find((w) => /^(ground|tower|departure|approach|clearance)$/.test(w))
      const names = normalize(want).filter((w) => w.length > 2 || /^#/.test(w))
      const nameOk = !names.length || names.some((n) => t.includes(n))
      const facOk = t.includes(facility)
      if (facOk && nameOk) return { status: 'ok' }
      if (facOk) return { status: 'missing', heard: facility }
      return verdict(false, said)
    }
    case 'concept': {
      if (hasConcept(t, spec.key!)) return { status: 'ok' }
      const opposite = { leftDownwind: 'rightDownwind', rightDownwind: 'leftDownwind', turnRight: 'turnLeft', turnLeft: 'turnRight' }[spec.key!]
      return verdict(false, opposite && hasConcept(t, opposite) ? lexicon[opposite].say : undefined)
    }
    case 'callsign':
      return { status: 'missing' }
  }
}

function expectedText(spec: ElementSpec, ctx: SimContext, shortAllowed: boolean): string {
  const s = ctx.s[spec.key ?? ''] ?? ctx.v[spec.key ?? ''] ?? ''
  switch (spec.type) {
    case 'callsign': return shortAllowed ? ctx.s.csShort : ctx.s.csFull
    case 'station': return `${s} ${spec.key2![0].toUpperCase()}${spec.key2!.slice(1)}`
    case 'runway': return `runway ${s}`
    case 'holdShort': return `hold short of runway ${s}`
    case 'cross': return `cross runway ${s}`
    case 'taxiRoute': return `via ${s}`
    case 'information': return `information ${s}`
    case 'altimeter': return `altimeter ${s}`
    case 'squawk': return `squawk ${s}`
    case 'position': return `${s} miles ${ctx.v[spec.key2!]}`
    case 'concept': return lexicon[spec.key!].say
    default: return s
  }
}

export interface EvalOptions { requires: ElementSpec[]; forbids?: string[]; shortCallsignAllowed: boolean; onAir: boolean; /** Model phrase, used to undo recognition noise. */ model?: string }

function evaluateTokens(transcript: string, tokens: string[], ctx: SimContext, o: EvalOptions): Evaluation {
  const text = tokens.join(' ')
  if (!tokens.length) return { ok: false, intent: 'empty', transcript, elements: [] }
  if (o.onAir && /\b(say again|repeat|i did not understand|didnt understand)\b/.test(text)) return { ok: false, intent: 'sayAgain', transcript, elements: [] }
  if (o.onAir && /\bunable\b/.test(text)) return { ok: false, intent: 'unable', transcript, elements: [] }

  const cs = takeCallsign(tokens, ctx, o.shortCallsignAllowed, o.requires.map((r) => (ctx.v[r.key ?? ''] ?? '').replace(/[LRC]$/, '')).filter((n) => /^\d/.test(n)))
  // "CORRECTION" replaces what was said before it (AIM 4-2-1).
  const at = cs.rest.lastIndexOf('correction')
  const after = at >= 0 ? cs.rest.slice(at + 1) : null
  const before = at >= 0 ? cs.rest.slice(0, at) : cs.rest

  const elements: ElementResult[] = o.requires.map((spec) => {
    let r = spec.type === 'callsign' ? cs.check : check(spec, after ?? before, ctx, o.requires)
    if (after && spec.type !== 'callsign' && r.status === 'missing') r = check(spec, before, ctx, o.requires)
    // Good practice that was left out is only pointed out, but a wrong value is still an error.
    const status: ElementStatus = r.status === 'missing' && spec.required === false ? 'advice' : r.status
    return {
      type: spec.type,
      label: spec.type === 'concept' ? lexicon[spec.key!].label : LABELS[spec.type],
      status,
      expected: expectedText(spec, ctx, o.shortCallsignAllowed),
      heard: r.heard,
    }
  })
  for (const f of o.forbids ?? []) {
    if (hasConcept(after ?? before, f))
      elements.push({ type: 'concept', label: lexicon[f].label, status: 'wrong', expected: `not "${lexicon[f].say}"`, heard: lexicon[f].say })
  }
  return { ok: elements.every((e) => e.status === 'ok' || e.status === 'advice'), intent: 'answer', transcript, elements }
}

const rank = (e: Evaluation) =>
  (e.ok ? 1000 : 0) + (e.intent !== 'answer' ? (e.intent === 'empty' ? -100 : 500) : 0) +
  e.elements.reduce((n, x) => n + (x.status === 'ok' ? 10 : x.status === 'advice' ? 4 : x.status === 'wrong' ? -3 : 0), 0)

/**
 * Checks meaning, not wording. `alternatives` are the recognizer's guesses for one transmission;
 * the best one counts, since most differences between them are recognition noise.
 */
export function evaluate(alternatives: string[], ctx: SimContext, o: EvalOptions): Evaluation {
  const all = alternatives.flatMap((a) => {
    const raw = [evaluateTokens(a, normalize(a), ctx, o), evaluateTokens(a, normalize(a, true), ctx, o)]
    // Repair must never hide a forbidden phrase, "unable" or "say again".
    const plain = raw[0].intent === 'answer' && !o.forbids?.some((f) => hasConcept(normalize(a), f))
    return o.model && plain ? [...raw, evaluateTokens(a, normalize(repair(a, o.model)), ctx, o)] : raw
  })
  if (!all.length) return { ok: false, intent: 'empty', transcript: '', elements: [] }
  return all.reduce((best, e) => (rank(e) > rank(best) ? e : best))
}

import { LETTERS } from './phonetics'

/**
 * Undoes speech recognition noise ("chestnut" -> "Cessna", "Mike problem" -> "Mike Bravo").
 *
 * It compares the transcript with the model phrase, but only changes words that mean nothing on the
 * radio, and only into something that sounds alike. Numbers, letters, left/right and instruction words
 * that were really heard are never changed, and nothing missing is ever added: real errors stay errors.
 */
const DIGITS = ['zero', 'one', 'two', 'three', 'four', 'five', 'six', 'seven', 'eight', 'niner']
const NUMBER = new Set([...DIGITS, 'nine', 'ten', 'eleven', 'twelve', 'thirteen', 'fourteen', 'fifteen', 'sixteen', 'seventeen', 'eighteen', 'nineteen',
  'twenty', 'thirty', 'forty', 'fifty', 'sixty', 'seventy', 'eighty', 'ninety', 'hundred', 'thousand', 'point', 'decimal'])
const LETTER = new Set([...Object.values(LETTERS).map((w) => w.toLowerCase().replace('-', '')), 'alfa', 'juliet', 'whisky'])
const RADIO = new Set(('runway taxi via hold holding short cross crossing cleared clear takeoff land landing line up wait left right north south east west northeast northwest ' +
  'southeast southwest ground tower departure approach clearance information squawk altimeter contact report midfield downwind base final ready request requesting not no ' +
  'negative unable correction disregard say again traffic looking sight miles vfr ifr climbing parking ramp').split(' '))
/** Digits are repaired only from this list of known confusions. */
const DIGIT_SOUNDS: Record<string, string> = {
  zero: 'hero xero', one: 'won wan when juan want', two: 'to too tu do', three: 'tree free threw through trees', four: 'for fore far fort',
  five: 'fife hive', six: 'sex seeks sixth', seven: 'heaven', eight: 'ate hate', niner: 'liner minor nina mine diner',
}
const FILLER = /^(a|an|the|in|and|uh|um|eh|er|so|okay|ok|is|it)$/

const meaningful = (w: string) => NUMBER.has(w) || LETTER.has(w) || RADIO.has(w) || /\d/.test(w)

/** Consonant skeleton with similar sounds merged: b p v f / s c z / t d th / m n. */
export const skeleton = (s: string) =>
  s.toLowerCase().replace(/[^a-z]/g, '').replace(/ch|sh/g, 's').replace(/th/g, 't').replace(/ph/g, 'f').replace(/c(?=[eiy])/g, 's').replace(/(.)\1/g, '$1')
    .replace(/[aeiouhwy]/g, '').replace(/[bpvf]/g, 'P').replace(/[szxj]/g, 'S').replace(/[ckqg]/g, 'K').replace(/[td]/g, 'T').replace(/[mn]/g, 'N')

export function soundsLike(heard: string, want: string): number {
  if (DIGIT_SOUNDS[want]) return DIGIT_SOUNDS[want].split(' ').includes(heard) ? 1 : 0
  if (NUMBER.has(want)) return 0
  if (heard.length === 1 && LETTER.has(want)) return heard === want[0] ? 1 : 0
  const a = skeleton(heard), b = skeleton(want)
  if (!a || !b) return 0
  const row = new Array(b.length + 1).fill(0)
  for (const x of a) { let diag = 0; for (let j = 1; j <= b.length; j++) { const up = row[j]; row[j] = x === b[j - 1] ? diag + 1 : Math.max(up, row[j - 1]); diag = up } }
  return (2 * row[b.length]) / (a.length + b.length)
}

const words = (s: string) =>
  s.toLowerCase().replace(/x[- ]ray/g, 'xray').replace(/take off/g, 'takeoff').replace(/down wind/g, 'downwind').replace(/mid field/g, 'midfield').replace(/(\d)[.](\d)/g, '$1 point $2').replace(/(\d),(\d{3})\b/g, '$1$2')
    .replace(/\bnine\b/g, 'niner').replace(/[^a-z0-9]+/g, ' ').trim().split(' ').filter(Boolean)
    .flatMap((w) => (/^\d+$/.test(w) ? w.split('').map((d) => DIGITS[+d]) : [w]))

export function repair(heard: string, model: string): string {
  const h = words(heard), m = words(model)
  const n = h.length, k = m.length
  // Best alignment of the two phrases, from the end.
  const score = Array.from({ length: n + 1 }, () => new Float64Array(k + 1))
  const step = Array.from({ length: n + 1 }, () => new Int8Array(k + 1)) // 0 skip heard, -1 skip model, 1-2 words used
  for (let i = n; i >= 0; i--) for (let j = k; j >= 0; j--) {
    if (i === n && j === k) continue
    let best = -1, how = 0
    const take = (v: number, s: number) => { if (v > best) { best = v; how = s } }
    if (i < n && j < k) {
      if (h[i] === m[j]) take(2 + score[i + 1][j + 1], 1)
      for (const len of [1, 2]) {
        if (i + len > n || h.slice(i, i + len).some(meaningful)) continue
        const s = soundsLike(h.slice(i, i + len).join(''), m[j])
        if (s >= 0.6) take(s + score[i + len][j + 1], len)
      }
    }
    if (i < n) take(score[i + 1][j], 0)
    if (j < k) take(score[i][j + 1], -1)
    score[i][j] = best; step[i][j] = how
  }
  const out: string[] = []
  let last = -2 // model position of the previous matched word
  let extra: string[] = []
  for (let i = 0, j = 0; i < n || j < k; ) {
    const s = step[i][j]
    if (s > 0) {
      // Small words between two neighbours of the phrase ("three in one") are noise.
      if (!(j === last + 1 && extra.every((w) => FILLER.test(w)))) out.push(...extra)
      extra = []; out.push(m[j]); last = j; i += s; j++
    } else if (s === 0) extra.push(h[i++])
    else j++
  }
  return [...out, ...extra].join(' ')
}

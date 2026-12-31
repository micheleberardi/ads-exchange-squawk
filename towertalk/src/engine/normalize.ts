import { LETTERS } from './phonetics'

/**
 * Turns speech or typed text into comparable tokens:
 *   digits one by one ("twenty two", "22", "two two" -> 2 2), "." for a decimal point,
 *   #X for letters ("Mike", "M" -> #M) and lower-case words.
 */
const UNIT: Record<string, string> = {
  zero: '0', oh: '0', one: '1', two: '2', three: '3', tree: '3', four: '4', fower: '4', five: '5', fife: '5',
  six: '6', seven: '7', eight: '8', nine: '9', niner: '9', ten: '10', eleven: '11', twelve: '12', thirteen: '13',
  fourteen: '14', fifteen: '15', sixteen: '16', seventeen: '17', eighteen: '18', nineteen: '19',
}
const TENS: Record<string, string> = {
  twenty: '2', thirty: '3', forty: '4', fifty: '5', sixty: '6', seventy: '7', eighty: '8', ninety: '9',
}
/** Speech recognizers often write digits as these words. Only used on a second, lenient pass. */
const HOMOPHONES: Record<string, string> = { to: '2', too: '2', for: '4', fore: '4', ate: '8', won: '1' }

const PHONETIC = new Map(Object.entries(LETTERS).map(([k, w]) => [w.toLowerCase().replace('-', ''), `#${k}`]))
for (const [w, k] of [['alfa', 'A'], ['juliet', 'J'], ['whisky', 'W'], ['foxtrott', 'F'], ['quebeck', 'Q'], ['uniforms', 'U']]) PHONETIC.set(w, `#${k}`)

const isNum = (t?: string) => !!t && /^\d+$/.test(t)

export function normalize(text: string, lenient = false): string[] {
  const clean = text
    .toLowerCase()
    .replace(/(\d),(\d{3})\b/g, '$1$2')
    .replace(/(\d)\.(\d)/g, '$1 point $2')
    .replace(/(^|\s)\.(\d)/g, '$1 point $2')
    .replace(/x[- ]ray/g, 'xray')
    .replace(/o['’ ]?clock/g, 'oclock')
    .replace(/['’]/g, '')
    .replace(/[^a-z0-9]+/g, ' ')
    .replace(/\btake off\b/g, 'takeoff')
    .replace(/\bline ?up\b/g, 'line up')
    .replace(/\b(down|up|cross) wind\b/g, '$1wind')
    .replace(/\bmid field\b/g, 'midfield')
    .replace(/\bread ?back\b/g, 'readback')
    .replace(/\b(north|south) (east|west)\b/g, '$1$2')
    .replace(/\brun way\b/g, 'runway')
    .trim()
  if (!clean) return []

  const raw: string[] = []
  for (const w of clean.split(' ')) {
    const mixed = /\d/.test(w) && /[a-z]/.test(w)
    if (mixed && !/^\d+(st|nd|rd|th|ft|nm|sm|kt|mhz)$/.test(w)) {
      for (const p of w.match(/\d+|[a-z]/g)!) raw.push(/\d/.test(p) ? p : `#${p.toUpperCase()}`)
    } else if (mixed) raw.push(w.match(/\d+/)![0])
    else raw.push(w)
  }

  const t: string[] = []
  raw.forEach((w, i) => {
    const prev = t[t.length - 1]
    const next = raw[i + 1]
    if (w.startsWith('#') || isNum(w)) t.push(w)
    else if (UNIT[w]) {
      // "twenty two" -> 22
      if (prev?.startsWith('~') && UNIT[w].length === 1 && w !== 'zero') t[t.length - 1] = prev[1] + UNIT[w]
      else t.push(UNIT[w])
    } else if (TENS[w]) t.push(`~${TENS[w]}`)
    else if (w === 'point' || w === 'decimal') t.push('.')
    else if (PHONETIC.has(w)) t.push(PHONETIC.get(w)!)
    else if (/^[b-hj-z]$/.test(w)) t.push(`#${w.toUpperCase()}`)
    else if (w === 'a' && (/^(via|information|info|taxiway|with|atis|on|at|and)$/.test(prev ?? '') || prev?.startsWith('#'))) t.push('#A')
    else if (/^[a-z]{2}$/.test(w) && (isNum(prev) || isNum(prev?.slice(1))) && !/^(at|to|of|on|in|is|we|ft|nm|by|or|my|am|vf)$/.test(w))
      t.push(...w.toUpperCase().split('').map((c) => `#${c}`)) // "123 MB"
    else if (lenient && HOMOPHONES[w] && (isNum(prev) || /^(runway|cessna|squawk|short)$/.test(prev ?? '')) && (isNum(next) || UNIT[next] || HOMOPHONES[next] || PHONETIC.has(next) || !next || (isNum(prev) && t[t.length - 2] === 'runway')))
      t.push(HOMOPHONES[w])
    else t.push(w)
  })
  const nums = t.map((x) => (/^~\d$/.test(x) ? `${x[1]}0` : x))

  // thousands and hundreds
  const out: string[] = []
  const takeRun = () => {
    let s = ''
    while (out.length && isNum(out[out.length - 1])) s = out.pop() + s
    return s
  }
  for (let i = 0; i < nums.length; i++) {
    const w = nums[i]
    if (w === 'thousand' && isNum(out[out.length - 1])) {
      let val = +takeRun() * 1000
      let j = i + 1
      let run = ''
      while (isNum(nums[j])) run += nums[j++]
      if (run && nums[j] === 'hundred') { val += +run * 100; i = j }
      else if (run.length === 3) { val += +run; i = j - 1 }
      out.push(String(val))
    } else if (w === 'hundred' && isNum(out[out.length - 1])) out.push(String(+takeRun() * 100))
    else out.push(w)
  }
  return out.flatMap((w) => (isNum(w) ? w.split('') : [w]))
}

/** Human-readable version of tokens, used in feedback. */
export const showTokens = (t: string[]) =>
  t.map((x) => (x.startsWith('#') ? x.slice(1) : x)).join(' ').replace(/(?<=\d) (?=[\d.])|(?<=\.) (?=\d)/g, '')

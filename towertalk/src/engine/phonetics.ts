export const LETTERS: Record<string, string> = {
  A: 'Alpha', B: 'Bravo', C: 'Charlie', D: 'Delta', E: 'Echo', F: 'Foxtrot', G: 'Golf', H: 'Hotel',
  I: 'India', J: 'Juliett', K: 'Kilo', L: 'Lima', M: 'Mike', N: 'November', O: 'Oscar', P: 'Papa',
  Q: 'Quebec', R: 'Romeo', S: 'Sierra', T: 'Tango', U: 'Uniform', V: 'Victor', W: 'Whiskey',
  X: 'X-ray', Y: 'Yankee', Z: 'Zulu',
}
const DIGITS = ['zero', 'one', 'two', 'three', 'four', 'five', 'six', 'seven', 'eight', 'niner']
const cap = (s: string) => s[0].toUpperCase() + s.slice(1)

export const sayDigits = (s: string | number) =>
  String(s).split('').map((c) => (c === '.' ? 'point' : c === '-' ? 'minus' : DIGITS[+c])).join(' ')

export const sayRunway = (r: string) => {
  const m = /^(\d+)([LRC]?)$/.exec(r)
  if (!m) return r
  const side = { L: ' left', R: ' right', C: ' center' }[m[2]] ?? ''
  return sayDigits(m[1]) + side
}

export const sayFreq = (f: string) => sayDigits(f.replace(/(\.\d+?)0+$/, '$1'))

export const sayAltitude = (ft: number) => {
  const th = Math.floor(ft / 1000)
  const hu = Math.round((ft % 1000) / 100)
  return [th && `${sayDigits(th)} thousand`, hu && `${sayDigits(hu)} hundred`].filter(Boolean).join(' ') || 'zero'
}

export const sayLetters = (s: string) => s.split(/[\s-]*/).map((c) => LETTERS[c] ?? c).join(', ')

/** "N123MB" -> "One Two Three Mike Bravo"; short = last three characters only. */
export const sayCallsign = (reg: string, telephony: string, short = false) => {
  const body = reg.toUpperCase().replace(/^N/, '')
  const part = short ? body.slice(-3) : body
  return `${telephony} ${part.split('').map((c) => (/\d/.test(c) ? cap(DIGITS[+c]) : LETTERS[c])).join(' ')}`
}

/** FAA N-number: N, 1-5 characters, first not zero, at most two trailing letters, no I or O. */
export const isValidCallsign = (reg: string) =>
  /^N[1-9](\d{0,4}|\d{0,3}[A-HJ-NP-Z]|\d{0,2}[A-HJ-NP-Z]{2})$/.test(reg.toUpperCase()) && reg.length >= 4

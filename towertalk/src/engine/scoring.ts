import type { SimState } from './machine'

/** 100, minus 25 for each failed try, 5 for each good-practice item left out, 15 if the phrase was shown. */
export const stepScore = (r: { failures: number; advice: number; revealed: boolean }) =>
  Math.max(10, 100 - 25 * r.failures - 5 * r.advice - (r.revealed ? 15 : 0))

export interface Report {
  score: number
  firstTry: number
  total: number
  phases: { phase: number; score: number }[]
  review: { stepId: string; expected: string; answer: string; errors: string[]; advice: string[]; score: number }[]
}

export function buildReport(s: SimState): Report {
  const r = s.results
  const mean = (x: number[]) => (x.length ? Math.round(x.reduce((a, b) => a + b, 0) / x.length) : 0)
  return {
    score: mean(r.map((x) => x.score)),
    firstTry: r.filter((x) => x.attempts === 1).length,
    total: r.length,
    phases: [...new Set(r.map((x) => x.phase))].map((p) => ({ phase: p, score: mean(r.filter((x) => x.phase === p).map((x) => x.score)) })),
    review: r.filter((x) => x.score < 100).sort((a, b) => a.score - b.score).map(({ stepId, expected, answer, errors, advice, score }) => ({ stepId, expected, answer, errors, advice, score })),
  }
}

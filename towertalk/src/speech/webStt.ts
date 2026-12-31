import type { SpeechRecognizer, SttError } from './types'

const ERR: Record<string, SttError> = { 'not-allowed': 'denied', 'service-not-allowed': 'denied', 'audio-capture': 'no-mic', network: 'network', 'no-speech': 'no-speech' }

export function createWebRecognizer(): SpeechRecognizer {
  const Ctor = () => (window as any).SpeechRecognition ?? (window as any).webkitSpeechRecognition
  let rec: any = null
  let alts: string[][] = []
  let interim = ''
  let ended: Promise<void> = Promise.resolve()
  const result = () => {
    // Phrase k of each segment: the best guess first, then the other readings.
    const n = Math.max(0, ...alts.map((a) => a.length))
    const out = Array.from({ length: n }, (_, k) => alts.map((a) => a[k] ?? a[0]).join(' ').trim())
    if (interim.trim()) return (out.length ? out : ['']).map((t) => `${t} ${interim}`.trim())
    return [...new Set(out)].filter(Boolean)
  }
  return {
    name: 'Browser speech recognition',
    get supported() { return typeof window !== 'undefined' && !!Ctor() },
    start(cb) {
      const C = Ctor()
      if (!C) return cb.onError('unavailable')
      rec?.abort()
      const r = (rec = new C())
      alts = []; interim = ''
      r.lang = 'en-US'; r.continuous = true; r.interimResults = true; r.maxAlternatives = 4
      let done = () => {}
      ended = new Promise((res) => (done = res))
      r.onresult = (e: any) => {
        if (r !== rec) return
        alts = []; interim = ''
        for (const seg of e.results) {
          if (seg.isFinal) alts.push(Array.from(seg as ArrayLike<any>, (a) => a.transcript.trim()))
          else interim += ` ${seg[0].transcript}`
        }
        cb.onInterim([alts.map((a) => a[0]).join(' '), interim].join(' ').trim())
      }
      r.onaudiostart = () => { if (r === rec) cb.onHearing?.('open') }
      r.onspeechstart = () => { if (r === rec) cb.onHearing?.('voice') }
      r.onerror = (e: any) => { if (r === rec && e.error !== 'aborted') cb.onError(ERR[e.error] ?? 'unavailable') }
      r.onend = () => done()
      try { r.start() } catch { done(); cb.onError('unavailable') }
    },
    async stop() {
      if (!rec) return []
      const r = rec
      try { r.stop() } catch { /* already stopped */ }
      // The last words arrive after stop(); do not wait for ever if the service hangs.
      await Promise.race([ended, new Promise((x) => setTimeout(x, 3000))])
      const out = result()
      if (rec === r) rec = null
      return out
    },
    abort() { const r = rec; rec = null; try { r?.abort() } catch { /* nothing to stop */ } },
  }
}

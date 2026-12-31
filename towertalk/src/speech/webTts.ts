import type { SpeechSynthesizer } from './types'

const GOOD = /natural|premium|enhanced|google us|samantha|ava|allison|evan|nathan|zoe|joelle|aria|guy|jenny|davis|alex/i
const BAD = /albert|bad news|bahh|bells|boing|bubbles|cellos|good news|jester|organ|superstar|trinoids|whisper|wobble|zarvox|fred|ralph|junior|kathy|grandma|grandpa|eddy|flo|reed|rocko|sandy|shelley/i
export const rankVoice = (v: { name: string; lang: string }) =>
  !/^en[-_]/i.test(v.lang) ? -1 : (BAD.test(v.name) ? 0 : 10) + (/US/i.test(v.lang) ? 5 : 0) + (GOOD.test(v.name) ? 10 : 0)

const hash = (s: string) => [...s].reduce((h, c) => (h * 31 + c.charCodeAt(0)) >>> 0, 7)

export function createWebSynthesizer(): SpeechSynthesizer {
  const synth = typeof window !== 'undefined' ? window.speechSynthesis : undefined
  let finish: (() => void) | null = null
  // Keep a reference: Chrome loses the end event of a collected utterance.
  const live: { u: SpeechSynthesisUtterance | null } = { u: null }
  synth?.getVoices()
  return {
    name: 'Browser voices',
    get supported() { return !!synth },
    speak(text, o) {
      finish?.()
      return new Promise((resolve) => {
        // Reading time, used when there is no voice or its end event never comes.
        const estimate = (text.split(/\s+/).length / 2.6 / o.rate) * 1000 + 700
        let timer = 0
        const end = () => { clearTimeout(timer); if (finish === end) { finish = null; live.u = null } resolve() }
        finish = end
        const ranked = (synth?.getVoices() ?? []).map((v) => [rankVoice(v), v] as const).filter(([r]) => r > 0).sort((a, b) => b[0] - a[0])
        if (!synth || !ranked.length || o.volume <= 0) { timer = window.setTimeout(end, estimate); return }
        const best = ranked.filter(([r]) => r >= ranked[0][0] - 5).slice(0, 5)
        const u = (live.u = new SpeechSynthesisUtterance(text))
        const h = hash(o.voiceSeed)
        u.voice = best[h % best.length][1]; u.lang = u.voice.lang
        u.rate = o.rate; u.volume = o.volume; u.pitch = 0.92 + (h % 5) * 0.04
        u.onend = end
        // A voice that fails must not cut the turn short: leave the time to read the text.
        const t0 = performance.now()
        u.onerror = () => { if (finish !== end) return; clearTimeout(timer); timer = window.setTimeout(end, Math.max(0, estimate - (performance.now() - t0))) }
        synth.cancel()
        synth.speak(u)
        timer = window.setTimeout(() => { synth.cancel(); end() }, estimate * 2 + 6000)
      })
    },
    cancel() { live.u = null; synth?.cancel(); finish?.() },
  }
}

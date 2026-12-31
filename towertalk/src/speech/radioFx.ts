/**
 * Radio atmosphere. Browser voices cannot be routed through Web Audio, so the effect is made of
 * squelch clicks and static around the voice. A provider that returns audio data can use
 * playThroughRadio(), which applies the real 300-3000 Hz radio band.
 */
export class RadioFx {
  private ctx: AudioContext | null = null
  private noise: AudioBuffer | null = null
  private bed: { src: AudioBufferSourceNode; gain: GainNode } | null = null
  level = 0.5
  volume = 0.9

  /** Call from a click: browsers block sound before the first user action. */
  unlock() {
    try {
      this.ctx ??= new AudioContext()
      void this.ctx.resume()
    } catch { /* no audio device: the simulation works silently */ }
  }
  private band(out: AudioNode) {
    const c = this.ctx!
    const hp = c.createBiquadFilter(); hp.type = 'highpass'; hp.frequency.value = 350
    const lp = c.createBiquadFilter(); lp.type = 'lowpass'; lp.frequency.value = 2900
    hp.connect(lp).connect(out)
    return hp
  }
  private buffer() {
    const c = this.ctx!
    if (!this.noise) {
      this.noise = c.createBuffer(1, c.sampleRate * 2, c.sampleRate)
      const d = this.noise.getChannelData(0)
      for (let i = 0; i < d.length; i++) d[i] = Math.random() * 2 - 1
    }
    return this.noise
  }
  click(kind: 'open' | 'close') {
    if (!this.ctx || !this.level || !this.volume) return
    const c = this.ctx, g = c.createGain(), s = c.createBufferSource()
    const len = kind === 'open' ? 0.05 : 0.14
    s.buffer = this.buffer()
    g.gain.setValueAtTime(0.28 * this.level * this.volume, c.currentTime)
    g.gain.exponentialRampToValueAtTime(0.001, c.currentTime + len)
    s.connect(this.band(g)); g.connect(c.destination)
    s.start(); s.stop(c.currentTime + len)
  }
  startBed() {
    this.stopBed()
    if (!this.ctx || !this.level || !this.volume) return
    const src = this.ctx.createBufferSource(), gain = this.ctx.createGain()
    src.buffer = this.buffer(); src.loop = true
    gain.gain.value = 0.05 * this.level * this.volume
    src.connect(this.band(gain)); gain.connect(this.ctx.destination)
    src.start()
    this.bed = { src, gain }
  }
  stopBed() { try { this.bed?.src.stop() } catch { /* already stopped */ } this.bed = null }
  async playThroughRadio(audio: ArrayBuffer) {
    if (!this.ctx) return
    const src = this.ctx.createBufferSource(), g = this.ctx.createGain()
    src.buffer = await this.ctx.decodeAudioData(audio)
    g.gain.value = this.volume
    src.connect(this.level ? this.band(g) : g); g.connect(this.ctx.destination)
    await new Promise<void>((r) => { src.onended = () => r(); src.start() })
  }
}

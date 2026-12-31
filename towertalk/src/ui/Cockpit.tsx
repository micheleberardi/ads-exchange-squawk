import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { localCoach } from '../ai/coach'
import { buildSession } from '../engine/context'
import { CopyButton } from './CopyButton'
import { current, currentLeg, isTuned, pilotLine, pilotLineIt, reduce, stationFreq, stationName, type SimEvent, type SimState } from '../engine/machine'
import type { Lang2 } from '../engine/types'
import { Flight } from '../sim/flight'
import type { FlightPlan } from '../sim/planning'
import { RadioFx } from '../speech/radioFx'
import type { SttError } from '../speech/types'
import { createWebRecognizer } from '../speech/webStt'
import { createWebSynthesizer } from '../speech/webTts'
import { store, type Prefs } from '../storage'
import { Instruments, type InstrumentsHandle } from './Instruments'
import { World } from './World'

const LEG_TEXT: Record<string, string> = {
  taxiToCross: 'Taxiing on Alpha', taxiToHold: 'Taxiing on Alpha', crossToHold: 'Crossing the runway', lineup: 'Lining up on the runway', takeoff: 'Taking off', turnOut: 'Turning on course',
  climb: 'Climbing', cruiseTraffic: 'En route', enroute: 'En route', descend: 'Descending', downwind: 'Joining the traffic pattern', landing: 'Approach and landing', exit: 'Leaving the runway', taxiPark: 'Taxiing to parking',
}
const STT_TEXT: Record<SttError, string> = {
  denied: 'The microphone is blocked. Allow it in the browser, or type your call.', 'no-mic': 'No microphone was found. Type your call instead.',
  network: 'Speech recognition cannot reach its service. Type your call instead.', 'no-speech': 'Nothing was heard. Hold the button while you speak.', unavailable: 'This browser has no speech recognition. Type your call instead.',
}
/** The space bar still talks from the call field while it is empty. */
const typing = (e: KeyboardEvent) => {
  const t = e.target as HTMLInputElement
  return /^(INPUT|TEXTAREA|SELECT)$/.test(t?.tagName) && !(e.code === 'Space' && t.name === 'call' && !t.value)
}

export function Cockpit({ plan, seed, initial, prefs, setPrefs, onRestart, onQuit, onComplete }: {
  plan: FlightPlan; seed: number; initial: SimState; prefs: Prefs; setPrefs: (p: Partial<Prefs>) => void
  onRestart: () => void; onQuit: () => void; onComplete: (s: SimState) => void
}) {
  const [s, setS] = useState(initial)
  const send = useCallback((e: SimEvent) => setS((x) => reduce(x, e)), [])
  const [tx, setTx] = useState<'off' | 'on' | 'wait'>('off')
  const [interim, setInterim] = useState('')
  const [hearing, setHearing] = useState<'' | 'open' | 'voice'>('')
  const [notice, setNotice] = useState('')
  const [text, setText] = useState('')
  const [panel, setPanel] = useState<'' | 'log' | 'settings' | 'help'>('')
  const [speed, setSpeed] = useState(1)
  const [why, setWhy] = useState<Lang2 | null>(null)
  const [speaking, setSpeaking] = useState(false)
  const [gl, setGl] = useState(true)
  const [dial, setDial] = useState(initial.standby)

  const stt = useMemo(createWebRecognizer, [])
  const tts = useMemo(createWebSynthesizer, [])
  const fx = useMemo(() => new RadioFx(), [])
  const data = useMemo(() => buildSession(plan, seed), [plan, seed])
  const flight = useMemo(() => {
    const f = new Flight(plan, data)
    f.restore(initial.steps.slice(0, initial.status === 'leg' ? initial.index : initial.index + 1).flatMap((x) => (x.leg ? [x.leg] : [])))
    return f
  }, [plan, data, initial])
  const canvas = useRef<HTMLCanvasElement>(null), gauges = useRef<InstrumentsHandle>(null), root = useRef<HTMLDivElement>(null)
  const readout = useRef<HTMLDivElement>(null), fade = useRef<HTMLDivElement>(null), track = useRef<HTMLDivElement>(null), glass = useRef<HTMLDivElement>(null)
  const live = useRef({ s, speed, prefs, tx }); live.current = { s, speed, prefs, tx }
  const world = useRef<World | null>(null)
  const startAt = useMemo(() => Date.now(), [])

  const step = current(s)
  const over = s.index >= s.steps.length
  const myTurn = s.status === 'await'
  const tuned = isTuned(s)
  const level = s.level
  const subtitles = prefs.subtitles === 'on' || (prefs.subtitles === 'auto' && (level === 'beginner' || (level === 'intermediate' && s.failures > 0)))
  fx.level = prefs.radio; fx.volume = prefs.volume

  // --- simulation loop -------------------------------------------------------------------------
  useEffect(() => {
    let raf = 0, last = performance.now(), n = 0
    try { world.current = new World(canvas.current!, plan, data, startAt) } catch { setGl(false) }
    const size = () => { const r = root.current!.getBoundingClientRect(); world.current?.resize(r.width, r.height) }
    const ro = new ResizeObserver(size); ro.observe(root.current!); size()
    const loop = (now: number) => {
      raf = requestAnimationFrame(loop)
      const dt = Math.min(0.1, (now - last) / 1000); last = now
      const { s, speed } = live.current
      const k = s.status === 'leg' ? speed : 1
      for (let i = 0; i < k * 2; i++) flight.step(dt / 2)
      const p = flight.p
      const w = world.current
      if (w) {
        w.trafficOn = current(s).id === 'traffic' && s.status !== 'leg'
        // Horizon at 55% of the glass, whatever the panel height.
        const H = root.current!.clientHeight, g = glass.current!.clientHeight
        w.render(p, dt, Math.min(0.5, (g * 0.6) / H))
      }
      if (n++ % 2 === 0) {
        gauges.current?.update(p)
        const t = new Date(startAt + p.minutes * 6e4)
        if (readout.current) readout.current.innerHTML = `<span>HDG <b>${String(Math.round(p.hdgMag) || 360).padStart(3, '0')}</b></span><span>ALT <b>${(Math.round(p.msl / 10) * 10).toLocaleString('en-US')}</b></span><span>IAS <b>${p.kt < 20 ? 0 : Math.round(p.kt)}</b></span><span>UTC <b>${t.toISOString().slice(11, 16)}</b></span><span>TO GO <b>${Math.max(0, p.nmToGo).toFixed(p.nmToGo < 10 ? 1 : 0)} NM</b></span>`
        if (track.current) track.current.style.setProperty('--at', `${Math.max(0, Math.min(1, 1 - p.nmToGo / data.routeNm)) * 100}%`)
        if (fade.current) { fade.current.style.opacity = String(p.fade); fade.current.textContent = p.caption }
      }
    }
    raf = requestAnimationFrame(loop)
    return () => { cancelAnimationFrame(raf); ro.disconnect(); world.current?.dispose(); world.current = null }
  }, [plan, data, flight, startAt])

  // --- state machine effects -------------------------------------------------------------------
  const leg = currentLeg(s)
  useEffect(() => {
    if (!leg) return
    let on = true
    flight.start(leg, () => { if (on) send({ type: 'LEG_DONE' }) })
    return () => { on = false; flight.cancel() }
  }, [leg, s.index, flight, send])

  useEffect(() => {
    if (s.status !== 'atc') return
    let on = true
    const run = async () => {
      await new Promise((r) => setTimeout(r, 450))
      if (!on) return
      const pr = live.current.prefs
      fx.click('open'); fx.startBed()
      await tts.speak(s.atcText, { voiceSeed: stationName(s), volume: pr.volume, rate: pr.rate * 1.04 })
      fx.stopBed()
      if (!on) return
      fx.click('close')
      send({ type: 'ATC_DONE' })
    }
    void run()
    return () => { on = false; fx.stopBed(); tts.cancel() }
    // One run for each controller transmission: a new log entry or a replay.
  }, [s.status, s.log.length, s.replays, s.index]) // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => { setWhy(null); setNotice(''); setText('') }, [s.index])
  useEffect(() => { setDial(s.standby) }, [s.standby])
  useEffect(() => { if (s.status === 'complete') onComplete(s); else store.saveFlight({ plan, seed, state: s }) }, [s]) // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => () => { stt.abort(); tts.cancel(); fx.stopBed() }, [stt, tts, fx])

  // --- pilot actions ---------------------------------------------------------------------------
  const transmit = useCallback((alternatives: string[]) => {
    setInterim('')
    if (!alternatives.some((a) => a.trim())) { setNotice(STT_TEXT['no-speech']); return }
    setNotice('')
    send({ type: 'TRANSMIT', alternatives })
  }, [send])

  const press = useCallback(() => {
    fx.unlock()
    const { s, tx, prefs } = live.current
    if (tx !== 'off') return
    if (s.status === 'atc') { setNotice('The frequency is busy. Wait for the controller to finish.'); return }
    if (s.status !== 'await') { setNotice('It is not time to call yet.'); return }
    if (!prefs.microphone) { setNotice('The microphone is off in Settings. Type your call instead.'); return }
    if (!stt.supported) { setNotice(STT_TEXT.unavailable); return }
    tts.cancel(); setNotice(''); setInterim(''); setHearing(''); setTx('on'); fx.click('open')
    stt.start({ onInterim: setInterim, onHearing: setHearing, onError: (e) => { setNotice(STT_TEXT[e]); if (e !== 'no-speech') { stt.abort(); setTx('off') } } })
  }, [stt, tts, fx])
  const release = useCallback(async () => {
    if (live.current.tx !== 'on') return
    setTx('wait'); fx.click('close')
    const said = await stt.stop()
    setTx('off')
    transmit(said)
  }, [stt, fx, transmit])

  const hearPhrase = async () => { if (speaking || !myTurn) return; setSpeaking(true); if (level !== 'beginner') send({ type: 'REVEAL' }); await tts.speak(pilotLine(s), { voiceSeed: 'pilot', volume: prefs.volume || 0.9, rate: prefs.rate * 0.88 }); setSpeaking(false) }
  const replay = () => send({ type: 'REPLAY' })
  const swap = () => { fx.click('open'); send({ type: 'SWAP' }) }
  // Advanced pilots tune by themselves, until the first failed call shows the frequency.
  const canTune = !tuned && (level !== 'advanced' || s.failures > 0)
  const tune = () => { fx.click('open'); send({ type: 'TUNE' }) }
  const tuneStandby = (v: string) => { setDial(v); send({ type: 'STANDBY', mhz: v }) }
  const nudge = (d: number) => { let v = +s.standby + d; if (v >= 137) v = 118; if (v < 118) v = 136.975; tuneStandby(v.toFixed(3).replace(/0{1,2}$/, '')) }
  const skip = () => flight.skip()
  const full = () => { document.fullscreenElement ? void document.exitFullscreen() : void root.current?.requestFullscreen?.().catch(() => setNotice('Full screen is not available in this browser.')) }

  useEffect(() => {
    const down = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setPanel('')
      if (typing(e) || e.metaKey || e.ctrlKey || e.altKey) return
      if (e.code === 'Space') { e.preventDefault(); if (!e.repeat) press() }
      else if (e.repeat) return
      else if (e.key === 'f') canTune ? tune() : swap()
      else if (e.key === 'r') replay()
      else if (e.key === 's') skip()
    }
    const up = (e: KeyboardEvent) => { if (e.code === 'Space' && live.current.tx === 'on') { e.preventDefault(); void release() } }
    const lost = () => void release()
    window.addEventListener('keydown', down); window.addEventListener('keyup', up); window.addEventListener('blur', lost)
    return () => { window.removeEventListener('keydown', down); window.removeEventListener('keyup', up); window.removeEventListener('blur', lost) }
  }, [press, release]) // eslint-disable-line react-hooks/exhaustive-deps

  // --- HUD -------------------------------------------------------------------------------------
  const fail = s.last && s.last.stepId === step.id && !s.last.ok && s.last.intent === 'answer' && !over ? s.last : null
  const showPhrase = level === 'beginner' || s.revealed
  const passed = s.results.at(-1)
  const prev = s.last?.ok && passed && s.status !== 'await' ? passed : null
  const rx = s.status === 'atc', light = tx !== 'off' ? 'tx' : rx ? 'rx' : ''
  // While the aircraft moves, the phase shown is the one that movement belongs to.
  const phase = over ? s.scenario.phases.length : s.status === 'leg' && s.index > 0 ? s.steps[s.index - 1].phase : step.phase

  return (
    <div className={`cockpit ${gl ? '' : 'nogl'}`} ref={root} style={{ '--accent': plan.aircraft.accent } as React.CSSProperties}>
      <canvas ref={canvas} aria-hidden />
      {!gl && <p className="glnote">3D graphics are not available here. The radio exercise still works.</p>}
      <div className="fade" ref={fade} style={{ opacity: 0 }} />

      <div className="glass" ref={glass}>
        <header className="top">
          <ol className="phases" aria-label="Flight phases">{s.scenario.phases.map((p, i) => <li key={p.en} className={i + 1 < phase ? 'done' : i + 1 === phase ? 'now' : ''} title={p.en}><span>{p.en}</span></li>)}</ol>
          <div className="tools">
            {s.status === 'leg' && <><button onClick={() => setSpeed(speed === 4 ? 1 : speed * 2)} aria-label={`Simulation speed ${speed} times`}>{speed}×</button><button onClick={skip}>Skip ahead</button></>}
            <button onClick={() => setPanel(panel === 'log' ? '' : 'log')} aria-pressed={panel === 'log'}>Radio log</button>
            <button onClick={() => setPanel(panel === 'settings' ? '' : 'settings')} aria-pressed={panel === 'settings'}>Settings</button>
            <button onClick={full}>Full screen</button>
            <button onClick={() => { if (confirm('Restart this flight from the beginning?')) onRestart() }}>Restart</button>
            <button onClick={onQuit}>Leave</button>
          </div>
        </header>

        <section className={`hud ${light}`} aria-live="polite">
          <p className="phase">{s.scenario.phases[phase - 1].en}</p>
          {s.status === 'leg' && <>{prev && <p className="good">Correct{prev.advice.length ? `. Next time add: ${prev.advice.join('; ')}` : ''}</p>}<p className="big dim">{LEG_TEXT[leg ?? ''] ?? 'Stand by'}</p></>}
          {rx && <>{prev && <p className="good">Correct{prev.advice.length ? `. Next time add: ${prev.advice.join('; ')}` : ''}</p>}<p className="who">{stationName(s)}</p><p className={`big atc ${s.atcText.length > 150 ? 'long' : ''}`}>{subtitles ? s.atcText : 'Listen to the controller'}</p></>}
          {myTurn && (
            <>
              {fail && (
                <div className="errors" role="alert">
                  {fail.wrongFreq ? <p><b>No answer on {fail.wrongFreq}.</b> {stationName(s)} is on another frequency.</p>
                    : <><p>I heard: “{fail.transcript}”</p><ul>{fail.elements.filter((e) => e.status === 'wrong' || e.status === 'missing').map((e, i) => <li key={i}><b>{e.label.en}</b>{prefs.italian && <i> ({e.label.it})</i>}: {e.status === 'wrong' ? `I heard “${e.heard}”` : 'missing'}{(level === 'beginner' || s.failures > 1) && <> → <em>{e.expected}</em></>}</li>)}</ul></>}
                </div>
              )}
              {!tuned && <p className="tune">{canTune ? 'Change frequency first' : `Tune ${stationName(s)}`} {canTune && <button onClick={tune}>Tune {stationFreq(s)} (F)</button>}</p>}
              {/* The phrase stays visible while you talk: you are reading it. */}
                <>
                  <p className="who">{step.kind === 'copy' ? 'Copy the ATIS (cockpit note, not transmitted)' : step.kind === 'call' ? `Call ${stationName(s)}` : `Read back to ${stationName(s)}`}</p>
                  {showPhrase ? <><p className="big">“{pilotLine(s)}”</p>{prefs.italian && <p className="it" lang="it">{pilotLineIt(s)}</p>}</>
                    : level === 'intermediate' ? <><ul className="keys">{step.keywords.map((k) => <li key={k}>{k}</li>)}</ul><p className="it">{step.hint.en}{prefs.italian && <span lang="it"> {step.hint.it}</span>}</p></>
                      : <p className="big dim">Your turn</p>}
                </>
              {tx !== 'off' && <div className="heard"><small>{tx === 'wait' ? 'Checking your call…' : interim ? 'You are saying' : hearing === 'voice' ? 'I can hear you…' : hearing === 'open' ? 'Microphone on: speak now' : 'Opening the microphone…'}</small>{interim && <p>{interim}</p>}</div>}
              {tx === 'off' && <div className="hudtools">
                {s.atcText && <button onClick={replay}>Hear {step.kind === 'copy' ? 'ATIS' : 'controller'} again (R)</button>}
                <button onClick={hearPhrase} disabled={speaking}>{speaking ? 'Playing…' : `Hear the phrase${showPhrase ? '' : ' (−15)'}`}</button>
                {showPhrase && <CopyButton text={pilotLine(s)} />}
                {!showPhrase && <button onClick={() => send({ type: 'REVEAL' })}>Show the phrase (−15)</button>}
                <button onClick={async () => setWhy(why ? null : await localCoach.explain(s))}>Why?</button>
              </div>}
              {why && <p className="why">{prefs.italian ? why.it : why.en} <small>{step.ref}</small></p>}
            </>
          )}
          {notice && <p className="notice" role="alert">{notice}</p>}
        </section>
      </div>

      <div className="frame" aria-hidden><i className="pl" /><i className="pr" /></div>
      <section className="panel" aria-label="Instrument panel">
        <div className="shield" aria-hidden />
        <Instruments ref={gauges} />
        <div className="stack">
          <div className="route" ref={track}><span>{plan.dep.icao}</span><i /><span>{plan.arr.icao}</span></div>
          <div className="readout" ref={readout} />
          <div className="com">
            <div className={`lamps`}><span className={light === 'rx' ? 'rx on' : 'rx'}>RX</span><span className={light === 'tx' ? 'tx on' : 'tx'}>TX</span></div>
            <div className="fr"><small>COM1 active</small><b>{(+s.tuned).toFixed(3)}</b></div>
            <button className="swap" onClick={swap} aria-label="Swap active and standby frequency">⇄</button>
            <div className="fr sb"><small>Standby</small><input aria-label="Standby frequency" inputMode="decimal" value={dial} onChange={(e) => tuneStandby(e.target.value)} onBlur={() => setDial(s.standby)} /></div>
            <div className="knob"><button onClick={() => nudge(1)} aria-label="Standby plus 1 megahertz">MHz +</button><button onClick={() => nudge(-1)} aria-label="Standby minus 1 megahertz">MHz −</button><button onClick={() => nudge(0.025)} aria-label="Standby plus 25 kilohertz">kHz +</button><button onClick={() => nudge(-0.025)} aria-label="Standby minus 25 kilohertz">kHz −</button></div>
          </div>
          <div className="xpdr"><span>XPDR <b>{s.squawk}</b> ALT</span><span>{plan.callsign}</span></div>
        </div>
        <div className="talk">
          <button className={`ptt ${tx}`} onPointerDown={(e) => { e.preventDefault(); e.currentTarget.setPointerCapture(e.pointerId); press() }} onPointerUp={() => void release()} onPointerCancel={() => void release()} onContextMenu={(e) => e.preventDefault()} aria-label="Push to talk: hold and speak">
            <b>{tx === 'on' ? 'On air' : 'PTT'}</b><span>{tx === 'on' ? 'Release to send' : 'Hold, or space bar'}</span>
          </button>
          <form onSubmit={(e) => { e.preventDefault(); fx.unlock(); if (s.status !== 'await') { setNotice(s.status === 'atc' ? 'The frequency is busy. Wait for the controller to finish.' : 'It is not time to call yet.'); return } if (text.trim()) { transmit([text]); setText('') } }}>
            <input value={text} onChange={(e) => setText(e.target.value)} name="call" placeholder="Or type your call" aria-label="Type your call" autoComplete="off" autoCapitalize="off" spellCheck={false} />
            <button type="submit" disabled={!text.trim()}>Send</button>
          </form>
          <p className="disc">Educational simulation. Not for real flight or radio use.</p>
        </div>
      </section>

      {panel === 'log' && (
        <aside className="drawer" aria-label="Radio log"><h2>Radio log <button onClick={() => setPanel('')}>Close</button></h2>
          <ol className="log">{s.log.map((l, i) => <li key={i} className={`${l.who} ${l.ok === false ? 'no' : ''}`}><small>{l.who === 'atc' ? l.station : l.who === 'pilot' ? 'You' : 'Radio'} · {l.freq}</small>{l.who === 'atc' && !subtitles && s.status !== 'complete' && i === s.log.length - 1 ? '(listen)' : l.text}</li>)}</ol></aside>
      )}
      {panel === 'settings' && (
        <aside className="drawer" aria-label="Settings"><h2>Settings <button onClick={() => setPanel('')}>Close</button></h2>
          <label className="row"><span>Italian translation</span><input type="checkbox" checked={prefs.italian} onChange={(e) => setPrefs({ italian: e.target.checked })} /></label>
          <label className="row"><span>Controller text</span><select value={prefs.subtitles} onChange={(e) => setPrefs({ subtitles: e.target.value as 'auto' })}><option value="auto">By level</option><option value="on">Always</option><option value="off">Never</option></select></label>
          {([['volume', 'Voice volume', 0, 1], ['radio', 'Radio effect', 0, 1], ['rate', 'Speech speed', 0.7, 1.3]] as const).map(([k, l, a, b]) => <label className="row" key={k}><span>{l}</span><input type="range" min={a} max={b} step={0.05} value={prefs[k]} onChange={(e) => setPrefs({ [k]: +e.target.value })} /></label>)}
          <label className="row"><span>Microphone</span><input type="checkbox" checked={prefs.microphone} onChange={(e) => setPrefs({ microphone: e.target.checked })} /></label>
          <p>TowerTalk never records or stores your voice. While you hold PTT, your browser turns speech into text; Chrome and Safari may send that audio to Google or Apple to do it. Turn the microphone off to use typing only.</p>
          <p>Keys: hold Space to talk, F to change frequency, R to hear again, S to skip ahead. On the radio you can also say “say again”.</p></aside>
      )}
    </div>
  )
}

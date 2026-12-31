import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { checkDrill, drillFacts, drillStep, withoutDrill, type DrillItem } from '../engine/drill'
import type { Evaluation } from '../engine/types'
import { createWebRecognizer } from '../speech/webStt'
import { createWebSynthesizer } from '../speech/webTts'
import { CopyButton } from './CopyButton'
import { store, type Prefs } from '../storage'

export function Drill({ prefs, onDone }: { prefs: Prefs; onDone: () => void }) {
  const [items] = useState<DrillItem[]>(store.drills)
  const [i, setI] = useState(0)
  const [shown, setShown] = useState(false)
  const [tries, setTries] = useState(0)
  const [res, setRes] = useState<Evaluation | null>(null)
  const [talk, setTalk] = useState(false)
  const [words, setWords] = useState('')
  const [note, setNote] = useState('')
  const [text, setText] = useState('')
  const [learned, setLearned] = useState(0)
  const stt = useMemo(createWebRecognizer, [])
  const tts = useMemo(createWebSynthesizer, [])
  const talking = useRef(false)
  const d = items[i]
  const step = d && drillStep(d)!
  const say = useCallback((t: string, who: string) => void tts.speak(t, { voiceSeed: who, volume: prefs.volume || 0.9, rate: prefs.rate * 0.92 }), [tts, prefs.volume, prefs.rate])

  useEffect(() => { if (d?.atc) say(d.atc, 'controller') }, [d]) // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => () => { stt.abort(); tts.cancel() }, [stt, tts])

  const answer = (said: string[]) => {
    if (!said.some((x) => x.trim())) { setNote('Nothing was heard. Hold the button while you speak.'); return }
    const e = checkDrill(d, said)
    setRes(e); setNote(''); setText('')
    if (!e.ok) { setTries(tries + 1); return }
    // Learned only if it was right at once and without looking.
    if (!shown && tries === 0) { store.saveDrills(withoutDrill(store.drills(), d)); setLearned(learned + 1) }
  }
  const press = () => {
    if (talking.current || res?.ok || !d) return
    if (!prefs.microphone || !stt.supported) { setNote('The microphone is not available. Type your call instead.'); return }
    tts.cancel(); talking.current = true; setTalk(true); setWords(''); setNote(''); setRes(null)
    stt.start({ onInterim: setWords, onError: (e) => { if (e === 'no-speech') return; talking.current = false; setTalk(false); stt.abort(); setNote('The microphone does not work here. Type your call instead.') } })
  }
  const release = async () => {
    if (!talking.current) return
    talking.current = false
    const said = await stt.stop()
    setTalk(false); setWords(''); answer(said)
  }
  const next = () => { tts.cancel(); setI(i + 1); setShown(false); setTries(0); setRes(null); setNote(''); setText('') }

  const keys = useRef({ press, release }); keys.current = { press, release }
  useEffect(() => {
    const busy = (e: KeyboardEvent) => { const t = e.target as HTMLInputElement; return t.tagName === 'BUTTON' || (t.tagName === 'INPUT' && !!t.value) }
    const down = (e: KeyboardEvent) => { if (e.code === 'Space' && !busy(e)) { e.preventDefault(); if (!e.repeat) keys.current.press() } }
    const up = (e: KeyboardEvent) => { if (e.code === 'Space' && talking.current) { e.preventDefault(); void keys.current.release() } }
    const lost = () => void keys.current.release()
    window.addEventListener('keydown', down); window.addEventListener('keyup', up); window.addEventListener('blur', lost)
    return () => { window.removeEventListener('keydown', down); window.removeEventListener('keyup', up); window.removeEventListener('blur', lost) }
  }, [])

  if (!d) return (
    <main className="planner drill"><h1>Practice finished</h1>
      <p>{learned} of {items.length} calls learned. {learned < items.length ? 'The others stay in your list for next time.' : 'Your list is empty.'}</p>
      <div className="actions"><button className="primary" onClick={onDone}>Back to flights</button></div></main>
  )
  const bad = res && !res.ok ? res.elements.filter((e) => e.status === 'wrong' || e.status === 'missing') : []
  return (
    <main className="planner drill">
      <div className="bar"><span>Call {i + 1} of {items.length}</span><button onClick={onDone}>Stop practice</button></div>
      <h1>{step.kind === 'call' ? 'Make this call' : step.kind === 'copy' ? 'Note the ATIS' : 'Read this back'}</h1>
      {d.atc ? <p className="heardatc">{d.atc} <button onClick={() => say(d.atc, 'controller')}>Hear again</button></p>
        : <p className="heardatc">{step.hint.en}{prefs.italian && <span lang="it"> {step.hint.it}</span>}</p>}
      <ul className="keys">{step.keywords.map((k) => <li key={k}>{k}</li>)}</ul>
      {step.kind === 'call' && !shown && !res?.ok && <dl className="facts">{drillFacts(d).map((f, k) => <div key={k}><dt>{prefs.italian ? f.label.it : f.label.en}</dt><dd>{f.value}</dd></div>)}</dl>}
      {(shown || res?.ok) && <p className="phrase">“{d.expected}” <button onClick={() => say(d.expected, 'pilot')}>Listen</button> <CopyButton text={d.expected} /></p>}
      <div aria-live="polite">
        {talk && <div className="heard"><small>{words ? 'You are saying' : 'Speak now'}</small>{words && <p>{words}</p>}</div>}
        {res?.ok && <p className="answer ok"><b>Correct.</b> {!shown && tries === 0 ? 'This call leaves your list.' : 'It stays in your list until you say it right the first time, without looking.'}</p>}
        {bad.length > 0 && <div className="answer"><p>I heard: “{res!.transcript}”</p><ul>{bad.map((e, k) => <li key={k}><b>{e.label.en}</b>{prefs.italian && ` (${e.label.it})`}: {e.status === 'wrong' ? `I heard “${e.heard}”, ` : 'missing, '}expected “{e.expected}”</li>)}</ul></div>}
        {note && <p className="warn">{note}</p>}
      </div>
      {res?.ok ? <button className="primary" autoFocus onClick={next}>{i + 1 < items.length ? 'Next call' : 'Finish'}</button> : (
        <>
          <div className="talkrow">
            <button className={`ptt ${talk ? 'on' : ''}`} onPointerDown={(e) => { e.preventDefault(); e.currentTarget.setPointerCapture(e.pointerId); press() }} onPointerUp={() => void release()} onPointerCancel={() => void release()} onContextMenu={(e) => e.preventDefault()} aria-label="Push to talk: hold and speak"><b>{talk ? 'On air' : 'PTT'}</b><span>{talk ? 'Release to send' : 'Hold, or space bar'}</span></button>
            <form onSubmit={(e) => { e.preventDefault(); if (text.trim()) answer([text]) }}><input value={text} onChange={(e) => setText(e.target.value)} placeholder="Or type your call" aria-label="Type your call" autoComplete="off" spellCheck={false} /><button disabled={!text.trim()}>Send</button></form>
          </div>
          <div className="actions">{!shown && <button onClick={() => setShown(true)}>Show the phrase</button>}<button onClick={next}>Skip</button></div>
        </>
      )}
      <footer><p><b>Educational simulation only.</b> Nothing here is a real clearance.</p></footer>
    </main>
  )
}

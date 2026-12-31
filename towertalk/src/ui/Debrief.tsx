import { useState } from 'react'
import type { SimState } from '../engine/machine'
import { buildReport } from '../engine/scoring'
import type { FlightPlan } from '../sim/planning'
import { createWebSynthesizer } from '../speech/webTts'
import type { Prefs } from '../storage'

export function Debrief({ state, plan, prefs, onAgain, onPlan, onDrill }: { state: SimState; plan: FlightPlan; prefs: Prefs; onAgain: () => void; onPlan: () => void; onDrill: () => void }) {
  const r = buildReport(state)
  const [tts] = useState(createWebSynthesizer)
  const step = (id: string) => state.steps.find((x) => x.id === id)!
  return (
    <main className="planner debrief">
      <div className="intro">
        <p className="muted">{plan.dep.icao} → {plan.arr.icao}, {plan.callsign}, {state.level}</p>
        <h1>{r.score}<small>/100</small></h1>
        <p>{r.firstTry} of {r.total} calls were right the first time. {r.review.length ? 'Repeat the phrases below before your next flight.' : 'No mistakes: try the next level.'}</p>
        <div className="actions">{r.review.length > 0 && <button className="primary" onClick={onDrill}>Practice missed calls</button>}<button className={r.review.length ? '' : 'primary'} onClick={onAgain}>Fly it again</button><button onClick={onPlan}>Plan another flight</button></div>
      </div>
      <h2>Score by phase</h2>
      <ul className="bars">{r.phases.map((p) => <li key={p.phase}><span>{state.scenario.phases[p.phase - 1].en}</span><i><b style={{ width: `${p.score}%` }} className={p.score < 60 ? 'low' : p.score < 90 ? 'mid' : ''} /></i><em>{p.score}</em></li>)}</ul>
      {r.review.length > 0 && <><h2>Phrases to review</h2>
        <ul className="review">{r.review.map((x) => (
          <li key={x.stepId}>
            <p className="phrase">“{x.expected}” <button onClick={() => void tts.speak(x.expected, { voiceSeed: 'pilot', volume: prefs.volume || 0.9, rate: 0.88 })}>Listen</button></p>
            {[...new Set(x.errors)].map((e) => <p key={e} className="bad">{e}</p>)}
            {x.advice.map((e) => <p key={e} className="tip">Good practice, left out: {e}</p>)}
            {!x.errors.length && !x.advice.length && <p className="tip">You asked to see the phrase.</p>}
            <p className="muted">{prefs.italian ? step(x.stepId).why.it : step(x.stepId).why.en} <small>{step(x.stepId).ref}</small></p>
          </li>))}</ul></>}
      <h2>Conversation</h2>
      <ol className="log">{state.log.map((l, i) => <li key={i} className={`${l.who} ${l.ok === false ? 'no' : ''}`}><small>{l.who === 'atc' ? l.station : l.who === 'pilot' ? 'You' : 'Radio'} · {l.freq}</small>{l.text}</li>)}</ol>
      <footer><p><b>Educational simulation only.</b> Nothing here is a real clearance.</p></footer>
    </main>
  )
}

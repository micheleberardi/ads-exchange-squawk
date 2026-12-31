import { lazy, Suspense, useState } from 'react'
import { createSim, type SimState } from '../engine/machine'
import { buildSession } from '../engine/context'
import { missedCalls } from '../engine/drill'
import { getScenario } from '../engine/scenario'
import { buildReport } from '../engine/scoring'
import type { FlightPlan } from '../sim/planning'
import { store, type Prefs } from '../storage'
import { Debrief } from './Debrief'
import { Drill } from './Drill'
import { Planner } from './Planner'

// The 3D engine is loaded only when a flight starts.
const Cockpit = lazy(() => import('./Cockpit').then((m) => ({ default: m.Cockpit })))

type Screen = { at: 'plan' } | { at: 'drill' } | { at: 'fly'; plan: FlightPlan; seed: number; state: SimState; key: number } | { at: 'debrief'; plan: FlightPlan; seed: number; state: SimState }

export function App() {
  const [prefs, setP] = useState(store.prefs)
  const [screen, setScreen] = useState<Screen>({ at: 'plan' })
  const setPrefs = (p: Partial<Prefs>) => setP((o) => { const n = { ...o, ...p }; store.savePrefs(n); return n })

  const fly = (plan: FlightPlan, seed = Math.floor(Math.random() * 1e9)) =>
    setScreen({ at: 'fly', plan, seed, key: Date.now(), state: createSim(getScenario('vfr-full'), buildSession(plan, seed).ctx, store.prefs().level, seed) })

  if (screen.at === 'fly')
    return (
      <Suspense fallback={<main className="planner"><p role="status">Preparing the cockpit…</p></main>}><Cockpit key={screen.key} plan={screen.plan} seed={screen.seed} initial={screen.state} prefs={prefs} setPrefs={setPrefs}
        onRestart={() => fly(screen.plan, screen.seed)}
        onQuit={() => setScreen({ at: 'plan' })}
        onComplete={(state) => {
          const r = buildReport(state)
          store.addSession({ date: new Date().toISOString(), route: `${screen.plan.dep.icao} → ${screen.plan.arr.icao}`, level: state.level, score: r.score, firstTry: r.firstTry, total: r.total, review: r.review.map((x) => x.expected) })
          store.addDrills(missedCalls(state))
          store.saveFlight(null)
          setScreen({ at: 'debrief', plan: screen.plan, seed: screen.seed, state })
        }} /></Suspense>
    )
  if (screen.at === 'debrief')
    return <Debrief state={screen.state} plan={screen.plan} prefs={prefs} onAgain={() => fly(screen.plan, screen.seed)} onPlan={() => setScreen({ at: 'plan' })} onDrill={() => setScreen({ at: 'drill' })} />
  if (screen.at === 'drill') return <Drill prefs={prefs} onDone={() => setScreen({ at: 'plan' })} />
  return <Planner prefs={prefs} setPrefs={setPrefs} onFly={fly} onDrill={() => setScreen({ at: 'drill' })} onResume={() => { const f = store.flight(); if (f) setScreen({ at: 'fly', plan: f.plan, seed: f.seed, state: { ...f.state, scenario: getScenario(f.state.scenario.id) }, key: Date.now() }) }} />
}

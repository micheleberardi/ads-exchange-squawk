import { useEffect, useMemo, useRef, useState } from 'react'
import { aviationWeatherAirports, FICTIONAL, loadIndex, searchIndex, type IndexRow } from '../airports/provider'
import type { Airport, Freq } from '../airports/types'
import { sayWx } from '../engine/context'
import { isValidCallsign, sayCallsign } from '../engine/phonetics'
import type { Level } from '../engine/types'
import { AIRCRAFT } from '../sim/aircraft'
import { assess, cruiseAltitude, pickRunway, routeOf, windOn, type FlightPlan } from '../sim/planning'
import { store, type Prefs } from '../storage'
import { aviationWeather, customWeather } from '../weather/provider'
import { ceilingOf, type Cloud, type Weather } from '../weather/types'

const LEVELS: { id: Level; name: string; text: string }[] = [
  { id: 'beginner', name: 'Beginner', text: 'The full phrase is on the windshield.' },
  { id: 'intermediate', name: 'Intermediate', text: 'Only key words and a hint.' },
  { id: 'advanced', name: 'Advanced', text: 'Nothing shown. Listen, tune and answer.' },
]

function AirportField({ label, value, onPick }: { label: string; value: string; onPick: (icao: string) => void }) {
  const [q, setQ] = useState('')
  const [open, setOpen] = useState(false)
  const [rows, setRows] = useState<IndexRow[] | null>(null)
  const [err, setErr] = useState(false)
  const [sel, setSel] = useState(0)
  const box = useRef<HTMLDivElement>(null)
  useEffect(() => { loadIndex().then(setRows, () => setErr(true)) }, [])
  const list: IndexRow[] = useMemo(() => {
    const f = FICTIONAL.map((a) => [a.icao, '', a.name, a.place, '', a.lat, a.lon] as IndexRow)
    return q.trim().length < 2 ? f : [...searchIndex(f, q), ...(rows ? searchIndex(rows, q) : [])]
  }, [q, rows])
  const current = FICTIONAL.find((a) => a.icao === value)?.name ?? rows?.find((r) => r[0] === value)?.[2] ?? value
  const pick = (r?: IndexRow) => { if (r) onPick(r[0]); setOpen(false); setQ('') }
  return (
    <div className="field airport" ref={box} onBlur={(e) => { if (!box.current?.contains(e.relatedTarget)) setOpen(false) }}>
      <label htmlFor={`apt-${label}`}>{label}</label>
      <input id={`apt-${label}`} role="combobox" aria-expanded={open} aria-controls={`list-${label}`} autoComplete="off" spellCheck={false}
        placeholder="Name, ICAO or IATA" value={open ? q : FICTIONAL.some((a) => a.icao === value) ? current : `${value} · ${current}`}
        onFocus={() => { setOpen(true); setSel(0) }} onChange={(e) => { setQ(e.target.value); setOpen(true); setSel(0) }}
        onKeyDown={(e) => {
          if (e.key === 'ArrowDown') { e.preventDefault(); setSel((s) => Math.min(list.length - 1, s + 1)) }
          if (e.key === 'ArrowUp') { e.preventDefault(); setSel((s) => Math.max(0, s - 1)) }
          if (e.key === 'Enter') { e.preventDefault(); pick(list[sel]); e.currentTarget.blur() }
          if (e.key === 'Escape') { setOpen(false); e.currentTarget.blur() }
        }} />
      {open && (
        <ul id={`list-${label}`} role="listbox">
          {list.map((r, i) => (
            <li key={r[0]} role="option" aria-selected={i === sel}>
              <button type="button" onMouseDown={(e) => e.preventDefault()} onClick={() => pick(r)}>
                <b>{r[4] ? r[0] : 'SIM'}{r[1] && ` / ${r[1]}`}</b><span>{r[2]}<small>{[r[3], r[4]].filter(Boolean).join(', ')}</small></span>
              </button>
            </li>
          ))}
          {!list.length && <li className="none">{err ? 'Airport list not available. Fictional airports still work.' : rows ? 'No airport found. Try the ICAO code.' : 'Loading airports…'}</li>}
        </ul>
      )}
    </div>
  )
}

const Tag = ({ f }: { f: Freq }) => <span className={`tag ${f.origin}`}>{f.origin === 'official' ? 'FAA/ICAO data' : 'simulated'}</span>

function AirportCard({ title, a, w }: { title: string; a: Airport; w: Weather | null }) {
  const rwy = w && pickRunway(a, w)
  const wd = rwy && w ? windOn(w, rwy) : null
  const ceil = w && ceilingOf(w.clouds)
  return (
    <section className="card">
      <header><small>{title}</small><h3>{a.fictional ? a.radioName : `${a.icao} · ${a.radioName}`}</h3><p>{a.fictional ? 'Fictional training airport' : a.place}, elevation {a.elevFt} ft</p></header>
      {w ? (
        <>
          <div className="wxhead">
            <span className={`cat ${w.category}`}>{w.category}</span>
            <span>{w.source === 'real' ? 'Real weather' : w.source === 'custom' ? 'Custom weather' : 'Simulated weather'}</span>
            {w.source === 'real' && <time dateTime={w.observed}>Observed {new Date(w.observed).toISOString().slice(11, 16)}Z ({Math.max(0, Math.round((Date.now() - Date.parse(w.observed)) / 6e4))} min ago)</time>}
          </div>
          <dl className="wx">
            <div><dt>Wind</dt><dd>{w.windKt < 1 ? 'Calm' : `${w.windDir == null ? 'Variable' : `${String(w.windDir || 360).padStart(3, '0')}°`} ${w.windKt} kt`}{w.gustKt ? `, gusts ${w.gustKt}` : ''}</dd></div>
            <div><dt>Visibility</dt><dd>{w.visSm >= 10 ? '10+ SM' : `${w.visSm} SM`}{w.wx && sayWx(w.wx) ? `, ${sayWx(w.wx)}` : ''}</dd></div>
            <div><dt>Clouds</dt><dd>{w.clouds.length ? w.clouds.map((c) => `${c.cover} ${c.base.toLocaleString('en-US')} ft`).join(', ') : 'Clear'}{ceil != null ? ' (ceiling)' : ''}</dd></div>
            <div><dt>Temperature</dt><dd>{Math.round(w.tempC)}°C, dew point {Math.round(w.dewC)}°C</dd></div>
            <div><dt>Altimeter</dt><dd>{w.altimInHg.toFixed(2)} inHg / QNH {Math.round(w.altimInHg * 33.8639)}</dd></div>
            <div><dt>Runway in use</dt><dd>{rwy!.id} <span className={`tag ${a.runwayOrigin}`}>{a.runwayOrigin === 'official' ? 'FAA/ICAO data' : 'simulated'}</span><small>chosen by the simulator from the wind, crosswind {wd!.cross} kt</small></dd></div>
          </dl>
          {w.rawMetar && <details><summary>METAR and TAF</summary><code>{w.rawMetar}</code>{w.rawTaf ? <code>{w.rawTaf}</code> : <p>No TAF is issued for this airport.</p>}</details>}
        </>
      ) : <p className="warn">No METAR is available for this airport. Choose custom weather to continue.</p>}
      <details><summary>Frequencies and data sources</summary>
        <ul className="freqs">{(['atis', 'ground', 'tower', 'departure', 'approach'] as const).map((k) => <li key={k}><span>{k === 'atis' ? 'ATIS' : k[0].toUpperCase() + k.slice(1)}</span><b>{a.freqs[k].mhz}</b><Tag f={a.freqs[k]} /></li>)}</ul>
        {a.notes.map((n) => <p key={n}>{n}</p>)}
      </details>
    </section>
  )
}

interface Custom { dir: number; kt: number; gust: number; vis: number; cover: '' | Cloud['cover']; base: number; temp: number; alt: number; wx: string }
const CUSTOM: Custom = { dir: 200, kt: 8, gust: 0, vis: 10, cover: 'SCT', base: 4500, temp: 18, alt: 29.92, wx: '' }
const toWx = (id: string, c: Custom) => customWeather(id, { windDir: c.dir % 360, windKt: c.kt, gustKt: c.gust > c.kt ? c.gust : undefined, visSm: c.vis, clouds: c.cover ? [{ cover: c.cover, base: c.base }] : [], tempC: c.temp, dewC: c.temp - 6, altimInHg: c.alt, wx: c.wx })

export function Planner({ prefs, setPrefs, onFly, onResume, onDrill }: { prefs: Prefs; setPrefs: (p: Partial<Prefs>) => void; onFly: (p: FlightPlan) => void; onResume: () => void; onDrill: () => void }) {
  const [mode, setMode] = useState<'real' | 'custom'>('real')
  const [custom, setCustom] = useState(CUSTOM)
  const [light, setLight] = useState<FlightPlan['light']>('real')
  const [apts, setApts] = useState<{ dep: Airport; arr: Airport } | null>(null)
  const [wx, setWx] = useState<Record<string, Weather | null>>({})
  const [state, setState] = useState<'loading' | 'ready' | 'error'>('loading')
  const [error, setError] = useState('')
  const [reload, setReload] = useState(0)
  const [answer, setAnswer] = useState('')
  const [cs, setCs] = useState(prefs.callsign)
  const saved = useMemo(() => store.flight(), [])
  const drills = useMemo(() => store.drills().length, [])
  const past = useMemo(() => store.sessions(), [])
  const aircraft = AIRCRAFT.find((a) => a.id === prefs.aircraft) ?? AIRCRAFT[0]
  const fictional = (i: string) => FICTIONAL.some((f) => f.icao === i)
  const mixed = fictional(prefs.dep) !== fictional(prefs.arr)
  const bothFictional = fictional(prefs.dep) && fictional(prefs.arr)

  useEffect(() => {
    let off = false
    setState('loading'); setAnswer('')
    const run = async () => {
      const [dep, arr] = await Promise.all([aviationWeatherAirports.get(prefs.dep), aviationWeatherAirports.get(prefs.arr)])
      if (!dep || !arr) throw new Error(`No airport data was found for ${!dep ? prefs.dep : prefs.arr}. Choose another airport or a fictional one.`)
      const real = [dep, arr].filter((a) => !a.fictional).map((a) => a.icao)
      const w = real.length ? await aviationWeather.fetch(real) : {}
      if (!off) { setApts({ dep, arr }); setWx(w); setState('ready') }
    }
    run().catch((e) => { if (!off) { setState('error'); setError(e?.name === 'TimeoutError' ? 'AviationWeather.gov did not answer in time.' : e.message === 'Failed to fetch' ? 'AviationWeather.gov cannot be reached. Check your connection.' : e.message) } })
    return () => { off = true }
  }, [prefs.dep, prefs.arr, reload])

  const useCustom = mode === 'custom' || bothFictional
  const weatherFor = (a: Airport) => (useCustom || a.fictional ? toWx(a.icao, custom) : wx[a.icao] ?? null)
  const depWx = apts && weatherFor(apts.dep), arrWx = apts && weatherFor(apts.arr)
  const validCs = isValidCallsign(cs)
  const plan: FlightPlan | null = apts && depWx && arrWx && !mixed ? { ...apts, aircraft, callsign: cs.toUpperCase(), rules: 'VFR', depWx, arrWx, light } : null
  const check = plan && assess(plan)
  const route = apts && routeOf(apts.dep, apts.arr)
  const go = () => plan && validCs && onFly(plan)
  const lesson = () => {
    setPrefs({ dep: 'METRO', arr: 'METRO', callsign: 'N123MB', aircraft: 'C172' })
    const m = FICTIONAL[0]
    onFly({ dep: m, arr: m, aircraft: AIRCRAFT[0], callsign: 'N123MB', rules: 'VFR', depWx: customWeather(m.icao), arrWx: customWeather(m.icao), light: 'day' })
  }
  const num = (k: keyof Custom, label: string, min: number, max: number, step = 1) => (
    <div className="field"><label htmlFor={`c-${k}`}>{label}</label><input id={`c-${k}`} type="number" min={min} max={max} step={step} value={custom[k]} onChange={(e) => { setAnswer(''); setCustom({ ...custom, [k]: Math.max(min, Math.min(max, +e.target.value || 0)) }) }} /></div>
  )

  return (
    <main className="planner">
      <div className="intro">
        <h1>TowerTalk</h1>
        <p>Practice radio calls with air traffic control, from the first ATIS to the parking spot.</p>
        <div className="actions">
          <button className="primary" onClick={lesson}>Start the first lesson</button>
          {saved && <button onClick={onResume}>Resume {saved.plan.dep.icao} → {saved.plan.arr.icao}, call {saved.state.index + 1} of {saved.state.steps.length}</button>}
          {drills > 0 && <button onClick={onDrill}>Practice {drills} missed {drills === 1 ? 'call' : 'calls'}</button>}
        </div>
        <p className="muted">First lesson: Cessna 172, N123MB, VFR from the fictional Metro airport.</p>
      </div>

      <fieldset className="levels"><legend>Level</legend>
        {LEVELS.map((l) => <label key={l.id} className={prefs.level === l.id ? 'on' : ''}><input type="radio" name="level" checked={prefs.level === l.id} onChange={() => setPrefs({ level: l.id })} /><b>{l.name}</b><span>{l.text}</span></label>)}
      </fieldset>

      <h2>Plan your own flight</h2>
      <div className="form">
        <AirportField label="Departure" value={prefs.dep} onPick={(i) => setPrefs({ dep: i, ...(fictional(i) !== fictional(prefs.arr) ? { arr: i } : {}) })} />
        <AirportField label="Destination" value={prefs.arr} onPick={(i) => setPrefs({ arr: i })} />
        <div className="field"><label htmlFor="ac">Aircraft</label><select id="ac" value={prefs.aircraft} onChange={(e) => setPrefs({ aircraft: e.target.value })}>{AIRCRAFT.map((a) => <option key={a.id} value={a.id}>{a.name}</option>)}</select></div>
        <div className="field"><label htmlFor="cs">Call sign (N-number)</label>
          <input id="cs" value={cs} maxLength={6} spellCheck={false} aria-invalid={!validCs} onChange={(e) => { const v = e.target.value.toUpperCase().trim(); setCs(v); if (isValidCallsign(v)) setPrefs({ callsign: v }) }} />
          <small className={validCs ? '' : 'bad'}>{validCs ? sayCallsign(cs, aircraft.telephony) : 'Use N, then 3 to 5 characters, for example N123MB. No letters I or O.'}</small></div>
        <div className="field"><label htmlFor="rules">Flight rules</label><select id="rules" defaultValue="VFR"><option>VFR</option><option disabled>IFR (planned)</option></select></div>
        <div className="field"><label htmlFor="wxm">Weather</label><select id="wxm" value={useCustom ? 'custom' : 'real'} disabled={bothFictional} onChange={(e) => { setAnswer(''); setMode(e.target.value as 'real') }}><option value="real">Real (METAR and TAF)</option><option value="custom">Custom</option></select></div>
        <div className="field"><label htmlFor="light">Time of day</label><select id="light" value={light} onChange={(e) => setLight(e.target.value as 'day')}><option value="real">Now at the airport</option><option value="day">Day</option><option value="dusk">Dusk</option><option value="night">Night</option></select></div>
      </div>
      {useCustom && (
        <div className="form custom" aria-label="Custom weather">
          {num('dir', 'Wind from (° true)', 0, 360, 10)}{num('kt', 'Wind (kt)', 0, 60)}{num('gust', 'Gusts (kt)', 0, 80)}{num('vis', 'Visibility (SM)', 0.25, 10, 0.25)}
          <div className="field"><label htmlFor="cov">Clouds</label><select id="cov" value={custom.cover} onChange={(e) => { setAnswer(''); setCustom({ ...custom, cover: e.target.value as 'SCT' }) }}><option value="">Clear</option><option value="FEW">Few</option><option value="SCT">Scattered</option><option value="BKN">Broken</option><option value="OVC">Overcast</option></select></div>
          {num('base', 'Cloud base (ft above ground)', 100, 12000, 100)}{num('temp', 'Temperature (°C)', -30, 45)}{num('alt', 'Altimeter (inHg)', 28, 31, 0.01)}
          <div className="field"><label htmlFor="cwx">Precipitation</label><select id="cwx" value={custom.wx} onChange={(e) => setCustom({ ...custom, wx: e.target.value })}><option value="">None</option><option value="-RA">Light rain</option><option value="RA">Rain</option><option value="SN">Snow</option><option value="BR">Mist</option></select></div>
        </div>
      )}

      {mixed && <p className="warn" role="alert">Choose two real airports or two fictional ones: they cannot be mixed in one flight.</p>}
      {state === 'loading' && <p className="muted" role="status">Getting airport data and weather…</p>}
      {state === 'error' && <div className="warn" role="alert"><p>{error}</p><button onClick={() => setReload((x) => x + 1)}>Try again</button></div>}

      {state === 'ready' && apts && !mixed && (
        <>
          <div className="cards"><AirportCard title="Departure" a={apts.dep} w={depWx} />{!route!.local && <AirportCard title="Destination" a={apts.arr} w={arrWx} />}</div>
          {plan && check && (
            <section className={`decision ${check.level}`} aria-live="polite">
              <h3>{{ go: 'Weather and route are suitable for VFR', caution: 'You can go, with caution', nogo: 'This flight should not depart VFR now' }[check.level]}</h3>
              <p>{route!.local ? 'Local flight, about 30 NM in total' : `${Math.round(route!.nm)} NM, true course ${String(Math.round(route!.courseTrue)).padStart(3, '0')}°`}, about {check.etaMin} minutes{check.level !== 'nogo' && `, cruise at ${cruiseAltitude(plan.dep, plan.arr, plan.depWx, plan.arrWx).toLocaleString('en-US')} ft. The simulation shortens the time`}.</p>
              {check.reasons.length > 0 && <ul>{check.reasons.map((r) => <li key={r}>{r}</li>)}</ul>}
              {check.level === 'nogo' ? (
                <>
                  <p><b>You are the pilot. What do you do?</b></p>
                  <div className="actions">
                    <button onClick={() => setAnswer('Good decision. Waiting is always allowed: check the TAF for a better window, then get the weather again.')}>Delay the flight</button>
                    <button onClick={() => { setAnswer('Good decision. Choose another airport above.'); document.getElementById('apt-Destination')?.focus() }}>Change the route</button>
                    <button onClick={() => setAnswer('Not a safe choice. A VFR flight into these conditions is one of the most common causes of fatal accidents in light aircraft. The simulator does not start this flight.')}>Depart VFR anyway</button>
                    <button onClick={() => { setMode('custom'); setCustom(CUSTOM) }}>Practice this route in good simulated weather</button>
                  </div>
                  {answer && <p className="answer" role="status">{answer} {answer.startsWith('Good decision. W') && <button onClick={() => setReload((x) => x + 1)}>Get the weather again</button>}</p>}
                </>
              ) : <button className="primary" disabled={!validCs} onClick={go}>{check.level === 'go' ? 'Enter the cockpit' : 'Accept and enter the cockpit'}</button>}
            </section>
          )}
        </>
      )}

      {past.length > 0 && (
        <section className="past"><h2>Your flights</h2>
          <table><thead><tr><th>Date</th><th>Route</th><th>Level</th><th>Score</th><th>Right first time</th></tr></thead>
            <tbody>{past.slice(0, 8).map((s) => <tr key={s.date}><td>{new Date(s.date).toLocaleDateString('en-GB', { day: 'numeric', month: 'short' })}</td><td>{s.route}</td><td>{s.level}</td><td>{s.score}</td><td>{s.firstTry}/{s.total}</td></tr>)}</tbody></table>
        </section>
      )}
      <footer>
        <p><b>Educational simulation only.</b> Do not use TowerTalk for real navigation, flight planning or radio communication. Clearances, taxi routes and any value marked "simulated" are invented. Weather and airport data: AviationWeather.gov (NOAA/NWS). Airport names: OurAirports.</p>
      </footer>
    </main>
  )
}

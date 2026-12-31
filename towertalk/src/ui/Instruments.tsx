import { useImperativeHandle, useRef, type Ref } from 'react'
import type { Pose } from '../sim/flight'

export interface InstrumentsHandle { update(p: Pose): void }
const pol = (r: number, deg: number) => { const a = ((deg - 90) * Math.PI) / 180; return [50 + r * Math.cos(a), 50 + r * Math.sin(a)] }
const Tick = ({ a, r1 = 38, r2 = 44, w = 1.2, c = '#e9ecee' }: { a: number; r1?: number; r2?: number; w?: number; c?: string }) => { const [x1, y1] = pol(r1, a), [x2, y2] = pol(r2, a); return <line x1={x1} y1={y1} x2={x2} y2={y2} stroke={c} strokeWidth={w} /> }
const Num = ({ a, r = 30, t, s = 8 }: { a: number; r?: number; t: string | number; s?: number }) => { const [x, y] = pol(r, a); return <text x={x} y={y + s * 0.36} fontSize={s} textAnchor="middle" fill="#f1f3f4">{t}</text> }
const arc = (r: number, a: number, b: number) => { const [x1, y1] = pol(r, a), [x2, y2] = pol(r, b); return `M${x1} ${y1}A${r} ${r} 0 ${b - a > 180 ? 1 : 0} 1 ${x2} ${y2}` }
const Dial = ({ name, children }: { name: string; children: React.ReactNode }) => (
  <svg viewBox="0 0 100 100" className="dial" role="img" aria-label={name}>
    <circle cx="50" cy="50" r="49" fill="url(#bezel)" /><circle cx="50" cy="50" r="45.5" fill="#0b0d0f" />{children}<path d="M12 34A42 42 0 0 1 88 34A60 60 0 0 0 12 34Z" fill="#fff" opacity=".05" />
  </svg>
)
const Needle = ({ id, d = 'M48.6 52L49.4 12L50.6 12L51.4 52Z', c = '#f7f7f5' }: { id: string; d?: string; c?: string }) => <g data-n={id}><path d={d} fill={c} /></g>
const asi = (kt: number) => Math.max(0, kt - 20) * 1.72
const ASI_MARKS = [40, 60, 80, 100, 120, 140, 160, 180, 200]

export function Instruments({ ref }: { ref: Ref<InstrumentsHandle> }) {
  const root = useRef<HTMLDivElement>(null)
  const el = useRef<Record<string, SVGElement>>({})
  useImperativeHandle(ref, () => ({
    update(p) {
      if (!root.current) return
      if (!el.current.asi) root.current.querySelectorAll<SVGElement>('[data-n]').forEach((e) => (el.current[e.dataset.n!] = e))
      const rot = (n: string, a: number) => el.current[n]?.setAttribute('transform', `rotate(${a.toFixed(2)} 50 50)`)
      rot('asi', asi(p.kt)); rot('alt100', (p.msl % 1000) * 0.36); rot('alt1000', (p.msl % 10000) * 0.036)
      rot('vsi', -90 + Math.max(-170, Math.min(170, p.vs * 0.085))); rot('card', -p.hdgMag); rot('tc', Math.max(-35, Math.min(35, p.agl > 5 ? p.turn * 3 : 0)))
      el.current.horizon?.setAttribute('transform', `rotate(${(-p.bank).toFixed(2)} 50 50) translate(0 ${(p.pitch * 1.3).toFixed(2)})`)
      rot('bankptr', -p.bank)
    },
  }))
  return (
    <div className="six" ref={root}>
      <svg width="0" height="0" aria-hidden className="defs"><defs><linearGradient id="bezel" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stopColor="#4a4f54" /><stop offset=".5" stopColor="#1c1f22" /><stop offset="1" stopColor="#33373b" /></linearGradient><clipPath id="face"><circle cx="50" cy="50" r="36" /></clipPath></defs></svg>
      <Dial name="Airspeed indicator, knots">
        <path d={arc(42.5, asi(48), asi(129))} stroke="#3fae5a" strokeWidth="3" fill="none" /><path d={arc(42.5, asi(129), asi(163))} stroke="#e3b52b" strokeWidth="3" fill="none" /><path d={arc(39.5, asi(40), asi(85))} stroke="#eee" strokeWidth="2" fill="none" />
        {ASI_MARKS.map((k) => <g key={k}><Tick a={asi(k)} /><Num a={asi(k)} t={k} s={7} r={31} /></g>)}<Tick a={asi(163)} c="#e2413a" w={2} />
        <text x="50" y="70" className="cap">KNOTS</text><Needle id="asi" /><circle cx="50" cy="50" r="4" fill="#2b2f33" />
      </Dial>
      <Dial name="Attitude indicator">
        <g clipPath="url(#face)"><g data-n="horizon"><rect x="-50" y="-100" width="200" height="150" fill="#3d86c6" /><rect x="-50" y="50" width="200" height="150" fill="#7a5230" /><line x1="-50" x2="150" y1="50" y2="50" stroke="#fff" strokeWidth="1" />
          {[-20, -10, 10, 20].map((d) => <line key={d} x1={Math.abs(d) === 20 ? 38 : 42} x2={Math.abs(d) === 20 ? 62 : 58} y1={50 + d * 1.3} y2={50 + d * 1.3} stroke="#fff" strokeWidth=".8" />)}</g></g>
        {[-60, -30, -20, -10, 0, 10, 20, 30, 60].map((a) => <Tick key={a} a={a} r1={a % 30 ? 40 : 38} />)}<g data-n="bankptr"><path d="M50 15L47.6 20L52.4 20Z" fill="#ff9d2e" /></g>
        <path d="M26 50H42L46 54M74 50H58L54 54" stroke="#ff9d2e" strokeWidth="2.4" fill="none" /><circle cx="50" cy="50" r="1.6" fill="#ff9d2e" />
      </Dial>
      <Dial name="Altimeter, feet">
        {Array.from({ length: 50 }, (_, i) => <Tick key={i} a={i * 7.2} r1={i % 5 ? 41 : 38} w={i % 5 ? 0.6 : 1.3} />)}{Array.from({ length: 10 }, (_, i) => <Num key={i} a={i * 36} t={i} s={9} />)}
        <text x="50" y="38" className="cap">ALT</text><Needle id="alt1000" d="M47.6 52L48 30L50 25L52 30L52.4 52Z" /><Needle id="alt100" /><circle cx="50" cy="50" r="4" fill="#2b2f33" />
      </Dial>
      <Dial name="Turn coordinator">
        {[-90, 90, -70, 70].map((a) => <Tick key={a} a={a} w={1.8} />)}<text x="28" y="68" className="cap">L</text><text x="72" y="68" className="cap">R</text>
        <g data-n="tc"><path d="M14 49H44L46 46H54L56 49H86V51H56L54 54H46L44 51H14Z" fill="#f4f4f2" /><rect x="49" y="40" width="2" height="8" fill="#f4f4f2" /></g>
        <rect x="34" y="72" width="32" height="7" rx="3.5" fill="#d9ddd0" /><circle cx="50" cy="75.5" r="3" fill="#111" /><path d="M46 72V79M54 72V79" stroke="#111" strokeWidth=".8" /><text x="50" y="88" className="cap">2 MIN</text>
      </Dial>
      <Dial name="Heading indicator">
        <g data-n="card">{Array.from({ length: 72 }, (_, i) => <Tick key={i} a={i * 5} r1={i % 2 ? 41 : 39} w={0.7} />)}{Array.from({ length: 12 }, (_, i) => { const [x, y] = pol(32, i * 30); return <text key={i} x={x} y={y} transform={`rotate(${i * 30} ${x} ${y})`} fontSize="8" dy="2.8" textAnchor="middle" fill="#f1f3f4">{['N', 3, 6, 'E', 12, 15, 'S', 21, 24, 'W', 30, 33][i]}</text> })}</g>
        <path d="M50 4L47 11H53Z" fill="#ff9d2e" /><path d="M50 32L52 44L64 51V54L52 51L51.4 62L55 65V67L50 66L45 67V65L48.6 62L48 51L36 54V51L48 44Z" fill="none" stroke="#ff9d2e" strokeWidth="1.3" />
      </Dial>
      <Dial name="Vertical speed indicator">
        {[-20, -15, -10, -5, 0, 5, 10, 15, 20].map((v) => <g key={v}><Tick a={-90 + v * 8.5} /><Num a={-90 + v * 8.5} t={Math.abs(v)} s={7} r={31} /></g>)}
        <text x="60" y="42" className="cap">UP</text><text x="60" y="63" className="cap">DN</text><Needle id="vsi" /><circle cx="50" cy="50" r="4" fill="#2b2f33" />
      </Dial>
    </div>
  )
}

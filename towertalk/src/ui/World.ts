import * as THREE from 'three'
import type { SessionData } from '../engine/context'
import { CROSS_Y, EXIT_Y, RAMP, RUNWAY_M, TAXI_X, type Pose } from '../sim/flight'
import { sunElevation } from '../sim/geo'
import type { FlightPlan } from '../sim/planning'
import { ceilingOf, type Weather } from '../weather/types'

/** Everything outside the windshield. Local frame: +x right of the runway, -z along the runway. */
const FT = 0.3048
const mix = (a: number, b: number, t: number) => a + (b - a) * t
const col = (h: string) => new THREE.Color(h)
const SKY = {
  day: { top: col('#2f6fb5'), hor: col('#b9d3e6'), sun: 2.6, amb: 1.5, ground: 1 },
  dusk: { top: col('#26365f'), hor: col('#e59a6a'), sun: 1.1, amb: 0.75, ground: 0.5 },
  night: { top: col('#03060f'), hor: col('#111c30'), sun: 0.12, amb: 0.22, ground: 0.12 },
}

function rand(seed: number) { let s = seed; return () => ((s = (s * 16807) % 2147483647) - 1) / 2147483646 }
function canvas(w: number, h: number, draw: (c: CanvasRenderingContext2D) => void) {
  const c = document.createElement('canvas'); c.width = w; c.height = h
  draw(c.getContext('2d')!)
  const t = new THREE.CanvasTexture(c); t.colorSpace = THREE.SRGBColorSpace
  return t
}
function groundTexture() {
  const r = rand(77)
  const greens = ['#5d7a3d', '#6b8746', '#7d8f4f', '#4f6d38', '#8f9258', '#9a9560', '#587541', '#66803f']
  return canvas(1024, 1024, (c) => {
    c.fillStyle = '#5f7b40'; c.fillRect(0, 0, 1024, 1024)
    const cut = (x: number, y: number, w: number, h: number, d: number) => {
      if (d === 0 || (d < 3 && r() < 0.2)) {
        c.fillStyle = greens[Math.floor(r() * greens.length)]; c.fillRect(x, y, w, h)
        c.globalAlpha = 0.12; c.strokeStyle = '#2f401f'
        const v = r() < 0.5
        for (let i = 4; i < (v ? w : h); i += 6) { c.beginPath(); v ? (c.moveTo(x + i, y), c.lineTo(x + i, y + h)) : (c.moveTo(x, y + i), c.lineTo(x + w, y + i)); c.stroke() }
        c.globalAlpha = 1; c.strokeStyle = '#3f5729'; c.lineWidth = 2; c.strokeRect(x, y, w, h); c.lineWidth = 1
        return
      }
      const k = 0.35 + r() * 0.3
      if (w > h) { cut(x, y, w * k, h, d - 1); cut(x + w * k, y, w * (1 - k), h, d - 1) } else { cut(x, y, w, h * k, d - 1); cut(x, y + h * k, w, h * (1 - k), d - 1) }
    }
    cut(0, 0, 1024, 1024, 5)
    c.fillStyle = '#2f4a26'
    for (let i = 0; i < 9; i++) { const x = r() * 1024, y = r() * 1024; for (let k = 0; k < 60; k++) { c.beginPath(); c.arc(x + (r() - 0.5) * 150, y + (r() - 0.5) * 110, 5 + r() * 8, 0, 7); c.fill() } }
    c.strokeStyle = '#a9a48f'; c.lineWidth = 4
    c.beginPath(); c.moveTo(0, 300); c.bezierCurveTo(300, 260, 650, 360, 1024, 300); c.stroke()
    c.beginPath(); c.moveTo(640, 0); c.lineTo(640, 1024); c.stroke()
  })
}
const label = (text: string, bg: string, fg: string, w = 256, h = 128) =>
  canvas(w, h, (c) => { c.fillStyle = bg; c.fillRect(0, 0, w, h); c.fillStyle = fg; c.font = `bold ${h * 0.7}px Arial, sans-serif`; c.textAlign = 'center'; c.textBaseline = 'middle'; c.fillText(text, w / 2, h / 2 + 6, w - 20) })

export class World {
  private r: THREE.WebGLRenderer
  private scene = new THREE.Scene()
  private cam = new THREE.PerspectiveCamera(62, 1, 0.4, 90_000)
  private hemi = new THREE.HemisphereLight('#dfeaff', '#6b7350', 1)
  private sun = new THREE.DirectionalLight('#fff2dd', 2)
  private sky: THREE.Mesh<THREE.SphereGeometry, THREE.ShaderMaterial>
  private stars: THREE.Points
  private ground: THREE.Mesh<THREE.PlaneGeometry, THREE.MeshLambertMaterial>
  private hills: THREE.Mesh
  private airport = new THREE.Group()
  private town: THREE.Points
  private clouds: THREE.InstancedMesh
  private deck: THREE.Mesh<THREE.PlaneGeometry, THREE.MeshBasicMaterial>
  private rain: THREE.LineSegments
  private snow: THREE.Points
  private prop = new THREE.Group()
  private blades: THREE.Mesh
  private traffic: THREE.Group
  private sock = new THREE.Group()
  private papi: THREE.Mesh<THREE.SphereGeometry, THREE.MeshBasicMaterial>[] = []
  private lights: THREE.PointsMaterial[] = []
  private place = ''
  private clock = 0
  trafficOn = false

  constructor(el: HTMLCanvasElement, private plan: FlightPlan, private d: SessionData, private startAt: number) {
    this.r = new THREE.WebGLRenderer({ canvas: el, antialias: true, logarithmicDepthBuffer: true })
    this.r.setPixelRatio(Math.min(devicePixelRatio, 2))
    this.r.toneMapping = THREE.ACESFilmicToneMapping
    this.cam.rotation.order = 'YXZ'
    this.scene.fog = new THREE.Fog('#b9d3e6', 100, 20_000)
    this.scene.add(this.hemi, this.sun, this.sun.target, this.cam)

    this.sky = new THREE.Mesh(new THREE.SphereGeometry(60_000, 32, 20), new THREE.ShaderMaterial({
      side: THREE.BackSide, depthWrite: false, fog: false,
      uniforms: { top: { value: new THREE.Color() }, hor: { value: new THREE.Color() }, sunDir: { value: new THREE.Vector3() }, glow: { value: 1 }, cover: { value: 0 } },
      vertexShader: 'varying vec3 d;void main(){d=normalize(position);gl_Position=projectionMatrix*modelViewMatrix*vec4(position,1.);gl_Position.z=gl_Position.w*.99999;}',
      fragmentShader: `varying vec3 d;uniform vec3 top,hor,sunDir;uniform float glow,cover;void main(){float h=max(d.y,0.);
        vec3 c=mix(hor,top,pow(h,.55)*(1.-cover*.8));float s=max(dot(normalize(d),sunDir),0.);
        c+=vec3(1.,.82,.55)*(pow(s,900.)*3.+pow(s,8.)*.22)*glow*(1.-cover);gl_FragColor=vec4(c,1.);
        #include <colorspace_fragment>
      }`,
    }))
    this.sky.frustumCulled = false; this.sky.renderOrder = -10
    this.scene.add(this.sky)

    const r = rand(5)
    const starPos = Array.from({ length: 900 }, () => { const a = r() * 6.283, e = Math.asin(r() * 0.95 + 0.04); return [Math.cos(a) * Math.cos(e), Math.sin(e), Math.sin(a) * Math.cos(e)].map((v) => v * 50_000) }).flat()
    this.stars = this.points(starPos, '#dfe8ff', 1.6, false); (this.stars.material as THREE.PointsMaterial).fog = false

    const gt = groundTexture(); gt.wrapS = gt.wrapT = THREE.RepeatWrapping; gt.repeat.set(40, 40); gt.anisotropy = 16
    this.ground = new THREE.Mesh(new THREE.PlaneGeometry(120_000, 120_000), new THREE.MeshLambertMaterial({ map: gt }))
    this.ground.rotation.x = -Math.PI / 2; this.scene.add(this.ground)

    const hg = new THREE.CylinderGeometry(27_000, 29_000, 1, 180, 1, true), hp = hg.attributes.position
    for (let i = 0; i < hp.count; i++) { const a = Math.atan2(hp.getX(i), hp.getZ(i)); hp.setY(i, hp.getY(i) > 0 ? 260 + 210 * Math.sin(a * 5) * Math.sin(a * 11 + 1) + 130 * Math.sin(a * 23) + 60 * Math.sin(a * 47) : -40) }
    this.hills = new THREE.Mesh(hg, new THREE.MeshBasicMaterial({ color: '#7c93a0', side: THREE.BackSide }))
    this.scene.add(this.hills)

    const tp: number[] = []
    for (let k = 0; k < 26; k++) { const cx = (r() - 0.5) * 26_000, cz = (r() - 0.5) * 26_000; for (let i = 0; i < 60; i++) tp.push(cx + (r() - 0.5) * 1800, 4, cz + (r() - 0.5) * 1800) }
    this.town = this.points(tp, '#ffcf8a', 2.2, false)

    const puff = canvas(256, 256, (c) => {
      const q = rand(9)
      for (let i = 0; i < 34; i++) { const x = 128 + (q() - 0.5) * 130, y = 142 + (q() - 0.5) * 70, s = 26 + q() * 38; const g = c.createRadialGradient(x, y, 0, x, y, s); g.addColorStop(0, 'rgba(255,255,255,.34)'); g.addColorStop(1, 'rgba(255,255,255,0)'); c.fillStyle = g; c.fillRect(0, 0, 256, 256) }
    })
    this.clouds = new THREE.InstancedMesh(new THREE.PlaneGeometry(1, 1), new THREE.MeshBasicMaterial({ map: puff, transparent: true, depthWrite: false }), 220)
    this.clouds.frustumCulled = false; this.scene.add(this.clouds)
    const dt = canvas(512, 512, (c) => {
      const q = rand(3); c.fillStyle = '#c9ced4'; c.fillRect(0, 0, 512, 512)
      for (let i = 0; i < 260; i++) { const x = q() * 512, y = q() * 512, s = 30 + q() * 70; for (const [ox, oy] of [[0, 0], [512, 0], [-512, 0], [0, 512], [0, -512]]) { const g = c.createRadialGradient(x + ox, y + oy, 0, x + ox, y + oy, s); const v = q() < 0.5 ? '120,128,138' : '240,243,246'; g.addColorStop(0, `rgba(${v},.18)`); g.addColorStop(1, `rgba(${v},0)`); c.fillStyle = g; c.fillRect(0, 0, 512, 512) } }
    }); dt.wrapS = dt.wrapT = THREE.RepeatWrapping; dt.repeat.set(16, 16)
    this.deck = new THREE.Mesh(new THREE.PlaneGeometry(100_000, 100_000), new THREE.MeshBasicMaterial({ map: dt, transparent: true, side: THREE.DoubleSide, depthWrite: false }))
    this.deck.rotation.x = Math.PI / 2; this.scene.add(this.deck)

    const rp: number[] = [], sp: number[] = []
    for (let i = 0; i < 900; i++) { const x = (r() - 0.5) * 40, y = (r() - 0.5) * 26, z = -2 - r() * 34; rp.push(x, y, z, x + 0.05, y + 0.9, z - 0.5); sp.push(x, y, z) }
    const rg = new THREE.BufferGeometry(); rg.setAttribute('position', new THREE.Float32BufferAttribute(rp, 3))
    this.rain = new THREE.LineSegments(rg, new THREE.LineBasicMaterial({ color: '#c8d6e2', transparent: true, opacity: 0.35, fog: false }))
    const sg = new THREE.BufferGeometry(); sg.setAttribute('position', new THREE.Float32BufferAttribute(sp, 3))
    this.snow = new THREE.Points(sg, new THREE.PointsMaterial({ color: '#fff', size: 0.07, transparent: true, opacity: 0.85, fog: false }))
    this.rain.frustumCulled = this.snow.frustumCulled = false
    this.cam.add(this.rain, this.snow)

    // Engine cowling and propeller, fixed to the pilot's view.
    const cowl = new THREE.Mesh(new THREE.SphereGeometry(1, 40, 20, 0, Math.PI * 2, 0, Math.PI / 2), new THREE.MeshStandardMaterial({ color: '#e9ebec', roughness: 0.35, metalness: 0.15 }))
    cowl.scale.set(0.78, 0.34, 1.75); cowl.position.set(0.12, -0.88, -2.1)
    const stripe = new THREE.Mesh(new THREE.SphereGeometry(1.004, 20, 20, Math.PI * 0.44, Math.PI * 0.12, 0, Math.PI / 2), new THREE.MeshStandardMaterial({ color: plan.aircraft.accent, roughness: 0.4, side: THREE.DoubleSide }))
    stripe.scale.copy(cowl.scale); stripe.position.copy(cowl.position); stripe.rotation.y = 0
    this.blades = new THREE.Mesh(new THREE.PlaneGeometry(1.9, 0.12), new THREE.MeshBasicMaterial({ color: '#1b1d20', transparent: true, opacity: 0.13, side: THREE.DoubleSide, depthWrite: false }))
    const disc = new THREE.Mesh(new THREE.RingGeometry(0.1, 0.97, 48), new THREE.MeshBasicMaterial({ color: '#30363c', transparent: true, opacity: 0.07, side: THREE.DoubleSide, depthWrite: false }))
    this.prop.add(this.blades, disc); this.prop.position.set(0.12, -0.8, -3.95)
    this.cam.add(cowl, stripe, this.prop)

    this.traffic = this.plane('#f4f4f0', '#a33'); this.traffic.scale.setScalar(5); this.traffic.visible = false
    this.scene.add(this.traffic, this.airport)
  }

  private points(pos: number[], color: string, size: number, attenuate: boolean) {
    const g = new THREE.BufferGeometry(); g.setAttribute('position', new THREE.Float32BufferAttribute(pos, 3))
    const p = new THREE.Points(g, new THREE.PointsMaterial({ color, size: size * (attenuate ? 1 : Math.min(devicePixelRatio, 2)), sizeAttenuation: attenuate, transparent: true, depthWrite: false }))
    p.frustumCulled = false; this.scene.add(p)
    return p
  }

  private plane(body: string, trim: string) {
    const g = new THREE.Group(), m = new THREE.MeshLambertMaterial({ color: body }), t = new THREE.MeshLambertMaterial({ color: trim }), dark = new THREE.MeshLambertMaterial({ color: '#26303a' })
    const box = (w: number, h: number, l: number, x: number, y: number, z: number, mat: THREE.Material) => { const b = new THREE.Mesh(new THREE.BoxGeometry(w, h, l), mat); b.position.set(x, y, z); g.add(b); return b }
    box(1.1, 1.1, 3.2, 0, 1.5, 0, m); box(1.0, 0.75, 1.5, 0, 1.35, -2.1, t)
    const tail = new THREE.Mesh(new THREE.ConeGeometry(0.6, 4, 8), m); tail.rotation.x = Math.PI / 2; tail.position.set(0, 1.5, 3.4); g.add(tail)
    box(1.0, 0.5, 1.6, 0, 1.95, -0.3, dark); box(10.8, 0.14, 1.5, 0, 2.25, -0.2, m); box(3.4, 0.1, 0.9, 0, 1.6, 4.9, m); box(0.12, 1.6, 1, 0, 2.3, 5, t)
    for (const [x, z] of [[-1.1, 0.5], [1.1, 0.5], [0, -2.1]]) { const w = new THREE.Mesh(new THREE.CylinderGeometry(0.24, 0.24, 0.16, 12), dark); w.rotation.z = Math.PI / 2; w.position.set(x, 0.25, z); g.add(w); box(0.08, 0.9, 0.08, x * 0.8, 0.7, z, dark) }
    return g
  }

  private buildAirport(arr: boolean) {
    this.airport.traverse((o) => { const m = o as THREE.Mesh; m.geometry?.dispose() })
    this.airport.clear(); this.lights = []; this.papi = []
    const A = arr ? this.plan.arr : this.plan.dep, rwy = arr ? this.d.arrRunway : this.d.depRunway
    const other = A.runways.find((r) => Math.abs(((r.headingTrue - rwy.headingTrue + 540) % 360) - 180) > 170 && r.lengthFt === rwy.lengthFt)?.id ?? ''
    const g = this.airport, L = RUNWAY_M
    const mat = (c: string, o: THREE.MeshLambertMaterialParameters = {}) => new THREE.MeshLambertMaterial({ color: c, ...o })
    const tar = mat('#3b3e42'), taxi = mat('#54575a'), white = mat('#eceeea'), yellow = mat('#e2b52c')
    const flat = (w: number, h: number, x: number, y: number, z: number, m: THREE.Material, rot = 0) => { const p = new THREE.Mesh(new THREE.PlaneGeometry(w, h), m); p.rotation.set(-Math.PI / 2, 0, rot); p.position.set(x, z, -y); g.add(p); return p }
    flat(900, L + 700, 40, L / 2, 0.02, mat('#66803f'))
    flat(18, L + 30, TAXI_X, L / 2, 0.06, taxi)
    for (const y of [12, EXIT_Y, L - 12]) flat(TAXI_X, 18, TAXI_X / 2, y, 0.05, taxi)
    flat(RAMP.x - TAXI_X, 18, (RAMP.x + TAXI_X) / 2, RAMP.y, 0.06, taxi)
    flat(130, 330, RAMP.x + 55, RAMP.y + 30, 0.07, mat('#6d6f70'))
    flat(42, L, 0, L / 2, 0.1, tar)
    // Runway markings.
    for (let y = 130; y < L - 130; y += 60) flat(0.9, 36, 0, y, 0.14, white)
    for (const s of [-1, 1]) flat(0.9, L, s * 19.5, L / 2, 0.14, white)
    for (const e of [0, 1]) {
      const y = (v: number) => (e ? L - v : v)
      for (let i = 0; i < 4; i++) for (const s of [-1, 1]) flat(2.4, 34, s * (3.6 + i * 3.9), y(26), 0.14, white)
      for (const s of [-1, 1]) flat(5, 40, s * 9, y(330), 0.14, white)
      const id = e ? other : rwy.id
      if (id) flat(16, 20, 0, y(68), 0.15, new THREE.MeshLambertMaterial({ map: label(id.replace(/[LRC]/, ''), '#3b3e42', '#eceeea', 128, 128) }), e ? Math.PI : 0)
      if (/[LRC]/.test(id)) flat(8, 12, 0, y(90), 0.15, new THREE.MeshLambertMaterial({ map: label(id.slice(-1), '#3b3e42', '#eceeea', 96, 128) }), e ? Math.PI : 0)
    }
    // Taxiway centre lines and hold lines.
    flat(0.35, L, TAXI_X, L / 2, 0.12, yellow)
    for (const y of [12, EXIT_Y, L - 12]) flat(TAXI_X - 21, 0.35, (TAXI_X + 21) / 2, y, 0.12, yellow)
    flat(RAMP.x - TAXI_X, 0.35, (RAMP.x + TAXI_X) / 2, RAMP.y, 0.12, yellow)
    const hold = (x: number, y: number, along: boolean) => { for (let i = 0; i < 4; i++) { const o = i * 0.9; if (i < 2) flat(along ? 18 : 0.4, along ? 0.4 : 18, along ? x : x + o, along ? y + o : y, 0.13, yellow); else for (let k = -8; k <= 8; k += 2.6) flat(along ? 1.4 : 0.4, along ? 0.4 : 1.4, along ? x + k : x + o, along ? y + o : y + k, 0.13, yellow) } }
    for (const y of [12, EXIT_Y, L - 12]) hold(58, y, false)
    const sign = (t: string, x: number, y: number, ry: number, red: boolean, w = 4) => { const s = new THREE.Mesh(new THREE.BoxGeometry(w, 1.5, 0.25), new THREE.MeshBasicMaterial({ map: label(t, red ? '#a3161a' : '#141414', red ? '#fff' : '#ffd23c') })); s.position.set(x, 1.1, -y); s.rotation.y = ry; g.add(s) }
    const pair = [rwy.id, other].filter(Boolean).join('-')
    sign(pair, 58, 27, Math.PI / 2, true, 5); sign('A', TAXI_X + 13, 34, Math.PI, false, 2.2)
    sign(pair, 60, EXIT_Y - 15, Math.PI / 2, true, 5); sign('C', 30, EXIT_Y - 14, 0, false, 2.2)
    if (A.crossing && !arr) {
      const c = A.crossing, o = String(((+c + 18 - 1) % 36) + 1)
      flat(1500, 32, 60, CROSS_Y, 0.11, tar)
      for (let x = -660; x < 780; x += 60) if (Math.abs(x) > 40 && Math.abs(x - TAXI_X) > 30) flat(34, 0.8, x, CROSS_Y, 0.14, white)
      hold(TAXI_X, CROSS_Y + 44, true); hold(TAXI_X, CROSS_Y - 46, true)
      sign([o, c].join('-'), TAXI_X - 14, CROSS_Y + 47, 0, true, 5)
    }
    // Buildings, parked aircraft, trees.
    const r = rand(arr ? 31 : 13)
    const box = (w: number, h: number, l: number, x: number, y: number, m: THREE.Material | THREE.Material[], z = 0) => { const b = new THREE.Mesh(new THREE.BoxGeometry(w, h, l), m); b.position.set(x, z + h / 2, -y); g.add(b); return b }
    for (let i = 0; i < 5; i++) { const y = RAMP.y - 110 + i * 62; box(34, 10, 46, 380, y, mat(['#9aa6ad', '#b9b3a3', '#8d9aa5', '#a7aeb0', '#b0a89a'][i])); box(0.5, 7.5, 32, 362.6, y, mat('#59636b')) }
    box(26, 8, 60, 372, RAMP.y + 250, mat('#c9c5b9')); box(9, 26, 9, 350, RAMP.y + 320, mat('#d5d3cb')); box(14, 5, 14, 350, RAMP.y + 320, new THREE.MeshLambertMaterial({ color: '#1f3b46', emissive: '#e8c888', emissiveIntensity: 0.25 }), 26); box(15, 1, 15, 350, RAMP.y + 320, mat('#e4e2da'), 31)
    for (let i = 0; i < 8; i++) { if (i === 2) continue; const p = this.plane(['#f3f3ee', '#e8edf2', '#f6efe0'][i % 3], ['#2f5fb8', '#b8462f', '#3b7a4b'][i % 3]); p.position.set(RAMP.x + 62, 0, -(RAMP.y - 100 + i * 32)); p.rotation.y = Math.PI / 2; g.add(p) }
    const N = 1500, trees = new THREE.InstancedMesh(new THREE.ConeGeometry(4, 11, 6), mat('#3b5a2c'), N), o3 = new THREE.Object3D()
    for (let i = 0; i < N; i++) {
      let x = 0, y = 0
      do { x = (r() - 0.5) * 5200; y = (r() - 0.5) * 7000 + L / 2 } while ((x > -420 && x < 480 && y > -300 && y < L + 300) || (Math.abs(x) < 160 && y > -2600 && y < L + 2600) || (Math.abs(y - CROSS_Y) < 90 && Math.abs(x) < 1000))
      const s = 0.6 + r() * 0.9; o3.position.set(x, 5 * s, -y); o3.scale.set(s, s * (0.8 + r() * 0.5), s); o3.updateMatrix(); trees.setMatrixAt(i, o3.matrix)
      trees.setColorAt(i, new THREE.Color().setHSL(0.27 + r() * 0.05, 0.3, 0.2 + r() * 0.1))
    }
    g.add(trees)
    const H = 260, homes = new THREE.InstancedMesh(new THREE.BoxGeometry(12, 7, 15), mat('#c2b8a5'), H)
    for (let i = 0; i < H; i++) { const s = r() < 0.5 ? -1 : 1; o3.position.set(s * (650 + r() * 2600), 3.5, -((r() - 0.5) * 6000 + L / 2)); o3.rotation.y = r() * 3; o3.scale.setScalar(0.8 + r() * 0.8); o3.updateMatrix(); homes.setMatrixAt(i, o3.matrix); homes.setColorAt(i, new THREE.Color().setHSL(0.03 + r() * 0.08, 0.2, 0.45 + r() * 0.25)) }
    g.add(homes)
    // Lights.
    const lamp = (pos: number[], c: string, s: number) => { const p = this.points(pos, c, s, false); this.scene.remove(p); g.add(p); this.lights.push(p.material as THREE.PointsMaterial) }
    const edge: number[] = [], green: number[] = [], red: number[] = [], blue: number[] = []
    for (let y = 0; y <= L; y += 60) edge.push(-22, 0.7, -y, 22, 0.7, -y)
    for (let x = -20; x <= 20; x += 4) { green.push(x, 0.6, 3); red.push(x, 0.6, -L - 3) }
    for (let y = 0; y <= L; y += 45) if (!(A.crossing && !arr && Math.abs(y - CROSS_Y) < 30)) blue.push(TAXI_X + 10, 0.5, -y, ...(Math.abs(y - EXIT_Y) > 20 && y > 30 ? [TAXI_X - 10, 0.5, -y] : []))
    lamp(edge, '#fff3d0', 3.2); lamp(green, '#3dff7c', 3.4); lamp(red, '#ff3b30', 3.2); lamp(blue, '#4d86ff', 3)
    for (let i = 0; i < 4; i++) { const p = new THREE.Mesh(new THREE.SphereGeometry(1.3, 10, 8), new THREE.MeshBasicMaterial({ fog: false })); p.position.set(-36 - i * 9, 1, -320); g.add(p); this.papi.push(p) }
    // Windsock.
    this.sock = new THREE.Group()
    const pole = new THREE.Mesh(new THREE.CylinderGeometry(0.12, 0.16, 8), mat('#ddd')); pole.position.set(48, 4, -150); g.add(pole)
    const cone = new THREE.Mesh(new THREE.CylinderGeometry(0.35, 0.9, 5, 12, 1, true), mat('#ff7a1a', { side: THREE.DoubleSide })); cone.rotation.x = -Math.PI / 2; cone.position.z = -2.5; this.sock.add(cone)
    this.sock.position.set(48, 8, -150); g.add(this.sock)
  }

  resize(w: number, h: number) {
    this.r.setSize(w, h, false)
    this.cam.aspect = w / h
    this.cam.fov = w < h ? 74 : 58
    // The panel hides the lower part: keep the horizon in the visible windshield.
    this.cam.updateProjectionMatrix()
  }

  /** `blend` 0 = departure weather, 1 = arrival weather. */
  render(p: Pose, dt: number, horizon: number) {
    this.clock += dt
    const place = p.place === 'arr' ? 'arr' : 'dep'
    if (place !== this.place) { this.place = place; this.buildAirport(place === 'arr') }
    this.airport.visible = p.place !== 'cruise'
    const near = p.place === 'arr' ? this.plan.arr : this.plan.dep
    const w: Weather = p.place === 'arr' || (p.place === 'cruise' && p.nmToGo < this.d.routeNm / 2) ? this.plan.arrWx : this.plan.depWx
    const alt = p.msl * FT, agl = Math.max(0, p.agl * FT)
    const eye = agl + 2.2

    // Light.
    const L = this.plan.light
    const el = L === 'day' ? 42 : L === 'dusk' ? 1 : L === 'night' ? -25 : sunElevation(near, new Date(this.startAt + p.minutes * 6e4))
    const toDay = Math.max(0, Math.min(1, (el - 1) / 9)), toDusk = Math.max(0, Math.min(1, (el + 9) / 9))
    const ceil = ceilingOf(w.clouds), over = w.clouds.some((c) => c.cover === 'OVC' || c.cover === 'OVX'), broken = w.clouds.some((c) => c.cover === 'BKN')
    const under = ceil != null && agl < ceil * FT
    const cover = under ? (over ? 1 : broken ? 0.55 : 0) : 0
    const A = SKY.night, B = SKY.dusk, C = SKY.day
    const lerpC = (k: 'top' | 'hor') => A[k].clone().lerp(B[k], toDusk).lerp(C[k], toDay)
    const lerpN = (k: 'sun' | 'amb' | 'ground') => mix(mix(A[k], B[k], toDusk), C[k], toDay)
    const top = lerpC('top'), hor = lerpC('hor'), grey = new THREE.Color('#9aa5ae').multiplyScalar(mix(0.05, 1, Math.max(toDay, toDusk * 0.35)))
    top.lerp(grey, cover * 0.85); hor.lerp(grey, Math.max(cover * 0.75, w.visSm < 5 ? 0.6 : 0))
    const u = this.sky.material.uniforms
    u.top.value.copy(top); u.hor.value.copy(hor); u.cover.value = cover; u.glow.value = Math.max(toDusk, 0.05)
    const frame = (p.place === 'arr' ? this.d.arrRunway : this.d.depRunway).headingTrue
    const sa = ((205 - frame) * Math.PI) / 180, se = (Math.max(4, Math.abs(el)) * Math.PI) / 180
    const sd = new THREE.Vector3(Math.sin(sa) * Math.cos(se), Math.sin(se), -Math.cos(sa) * Math.cos(se))
    u.sunDir.value.copy(sd)
    this.sun.position.copy(sd).multiplyScalar(1000).add(new THREE.Vector3(p.x, 0, -p.y)); this.sun.target.position.set(p.x, 0, -p.y)
    this.sun.intensity = lerpN('sun') * (1 - cover * 0.75); this.sun.color.set(toDay > 0.8 ? '#fff2dd' : toDusk > 0.3 ? '#ffb27a' : '#9fb6ff')
    this.hemi.intensity = lerpN('amb') * (1 - cover * 0.15)
    ;(this.stars.material as THREE.PointsMaterial).opacity = (1 - toDusk) * (1 - cover)
    this.stars.visible = toDusk < 1
    ;(this.town.material as THREE.PointsMaterial).opacity = 1 - toDay
    this.town.visible = toDay < 0.95
    for (const m of this.lights) m.opacity = mix(1, 0.35, toDay)
    const fog = this.scene.fog as THREE.Fog
    const vis = Math.max(500, Math.min(w.visSm >= 10 ? 32_000 : w.visSm * 1609, 32_000))
    const inCloud = this.inCloud(w, agl)
    fog.color.copy(hor); fog.near = inCloud ? 5 : vis * 0.12; fog.far = inCloud ? 350 : vis
    this.hills.visible = w.visSm >= 9
    ;(this.hills.material as THREE.MeshBasicMaterial).color.copy(hor).multiplyScalar(0.8).lerp(new THREE.Color('#53707a').multiplyScalar(lerpN('ground')), 0.35)
    ;(this.hills.material as THREE.MeshBasicMaterial).fog = false

    // Camera.
    const gust = (w.gustKt ?? w.windKt) / 30, bump = p.agl > 20 ? gust : p.moving ? 0.12 : 0.02, t = this.clock
    const shake = (f: number, s: number) => (Math.sin(t * f + s) + Math.sin(t * f * 1.7 + s * 2) * 0.6) * bump
    this.cam.position.set(p.x + shake(1.3, 1) * 0.05, eye + shake(p.agl > 20 ? 1.1 : 14, 2) * 0.03, -p.y)
    this.cam.rotation.set((p.pitch * Math.PI) / 180 + shake(0.9, 3) * 0.004, (-p.hdg * Math.PI) / 180 + shake(0.6, 5) * 0.004, (-(p.bank + shake(0.8, 4) * 1.1) * Math.PI) / 180)
    // Shift the picture up so that the horizon sits in the windshield, not behind the panel.
    const el2 = this.r.domElement, W = el2.clientWidth || 1, H = el2.clientHeight || 1
    this.cam.setViewOffset(W, H, 0, H * (0.5 - horizon), W, H)
    this.sky.position.copy(this.cam.position); this.stars.position.copy(this.cam.position); this.hills.position.set(this.cam.position.x, 0, this.cam.position.z)
    const tile = 3000
    this.ground.position.set(Math.round(p.x / tile) * tile, 0, Math.round(-p.y / tile) * tile)
    this.town.position.set(p.place === 'cruise' ? Math.round(p.x / 13_000) * 13_000 : 0, 0, p.place === 'cruise' ? Math.round(-p.y / 13_000) * 13_000 : 0)

    this.updateClouds(w, p, eye, lerpN('ground'), cover)
    const wet = /RA|DZ|SH/.test(w.wx) && !/SN/.test(w.wx), white = /SN/.test(w.wx)
    this.rain.visible = wet; this.snow.visible = white
    if (wet) this.rain.position.set(0, -((t * 16) % 6), ((t * (4 + p.kt / 4)) % 5))
    if (white) this.snow.position.set(Math.sin(t) * 0.6, -((t * 2.2) % 5), ((t * (2 + p.kt / 5)) % 5))

    this.blades.rotation.z = t * 47
    const wd = w.windDir ?? 0
    this.sock.rotation.y = (-(wd + 180 - frame) * Math.PI) / 180
    this.sock.rotation.x = -Math.max(0, 1 - w.windKt / 15) * 1.2
    if (this.papi.length) {
      const ang = (Math.atan2(eye, Math.max(1, 320 - p.y)) * 180) / Math.PI
      this.papi.forEach((m, i) => { m.material.color.set(ang > [3.5, 3.17, 2.83, 2.5][i] ? '#ffffff' : '#ff2a1f'); m.visible = p.y < 320 })
    }
    this.traffic.visible = this.trafficOn
    if (this.trafficOn) {
      const h = ((p.hdg + 52) * Math.PI) / 180, k = Math.min(1, (this.trafficT += dt) / 60)
      this.traffic.position.set(p.x + Math.sin(h) * mix(620, 420, k), eye - 25, -p.y - Math.cos(h) * mix(620, 420, k))
      this.traffic.rotation.y = (frame * Math.PI) / 180
    } else this.trafficT = 0
    void alt
    this.r.render(this.scene, this.cam)
  }
  private trafficT = 0

  private inCloud(w: Weather, agl: number) { return w.clouds.some((c) => (c.cover === 'OVC' || c.cover === 'OVX') && agl > c.base * FT && agl < c.base * FT + 250) }

  private updateClouds(w: Weather, p: Pose, eye: number, light: number, cover: number) {
    const c = w.clouds[0], deck = w.clouds.find((x) => x.cover === 'OVC' || x.cover === 'OVX' || x.cover === 'BKN')
    this.deck.visible = !!deck
    if (deck) {
      this.deck.position.set(this.cam.position.x, deck.base * FT + 40, this.cam.position.z)
      const m = this.deck.material; m.opacity = deck.cover === 'BKN' ? 0.5 : 0.95; m.color.setScalar(mix(0.06, 0.95, light)); m.map!.offset.set(p.x / 6250, p.y / 6250)
    }
    const n = !c ? 0 : { FEW: 24, SCT: 70, BKN: 150, OVC: 120, OVX: 60 }[c.cover]
    this.clouds.count = n
    if (!n) return
    const o = new THREE.Object3D(), B = 22_000, q = rand(11)
    for (let i = 0; i < n; i++) {
      const wrap = (v: number, at: number) => ((((v - at + B / 2) % B) + B) % B) - B / 2 + at
      const x = wrap(q() * B, p.x), z = wrap(q() * B, -p.y), s = 900 + q() * 1500, y = (c!.base * FT) + 120 + q() * 200
      o.position.set(x, y, z); o.lookAt(this.cam.position.x, mix(y, eye, 0.35), this.cam.position.z); o.scale.set(s, s * 0.5, 1); o.updateMatrix()
      this.clouds.setMatrixAt(i, o.matrix)
    }
    this.clouds.instanceMatrix.needsUpdate = true
    ;(this.clouds.material as THREE.MeshBasicMaterial).color.setScalar(mix(0.08, 1, light) * (1 - cover * 0.2))
  }

  dispose() {
    this.scene.traverse((o) => { const m = o as THREE.Mesh; m.geometry?.dispose(); for (const x of [m.material].flat()) (x as THREE.Material | undefined)?.dispose?.() })
    this.r.dispose()
  }
}
